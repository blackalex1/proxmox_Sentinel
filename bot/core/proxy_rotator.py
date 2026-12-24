import asyncio
import logging
import os
import sys
from typing import Optional, Tuple

_bot_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _bot_root not in sys.path:
    sys.path.insert(0, _bot_root)

from core import sentinel_core_bridge

logger = logging.getLogger(__name__)


class SocksProxyRotator:
    """Thin Telegram bot failover proxy adapter backed natively by Go sentinel-core."""

    def __init__(self):
        self._bin_dir = os.path.join(_bot_root, "bin")
        self._cache_file = os.path.join(_bot_root, "config", "cached_vpn_nodes.json")
        self._last_working_source_tier: str = ""

    def _exclude_proxy_uri(self) -> str:
        try:
            from core.config import settings
            if getattr(settings, "proxy_url", None):
                return str(settings.proxy_url).strip()
        except Exception:
            pass
        for env_key in ("TELEGRAM_PROXY", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
            val = os.environ.get(env_key, "").strip()
            if val:
                return val
        return ""

    def stop_tunnel(self):
        sentinel_core_bridge.rotator_stop()

    async def refresh_disk_cache(self) -> int:
        loop = asyncio.get_running_loop()
        excl = self._exclude_proxy_uri()
        return await loop.run_in_executor(
            None,
            lambda: sentinel_core_bridge.rotator_refresh_cache(self._cache_file, excl),
        )

    async def periodic_cache_refresh_loop(self, interval_seconds: int = 3600):
        safe_interval = max(10, int(interval_seconds or 3600))
        err_streak = 0
        while True:
            try:
                await asyncio.sleep(safe_interval if err_streak == 0 else min(safe_interval, 60 * (2 ** min(err_streak - 1, 3))))
                count = await self.refresh_disk_cache()
                err_streak = 0
                logger.info("[Proxy Rotator] Background cache refresh completed (%d nodes in cache)", count)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                err_streak += 1
                logger.error("[Proxy Rotator] Error in periodic_cache_refresh_loop: %s", e)

    async def get_working_proxy(self, target_host: str = "objects.githubusercontent.com") -> Optional[str]:
        from core.runtime_state import proxy_selection_scope
        loop = asyncio.get_running_loop()
        excl = self._exclude_proxy_uri()
        async with proxy_selection_scope(duration=60.0):
            res = await loop.run_in_executor(
                None,
                lambda: sentinel_core_bridge.rotator_start(
                    self._bin_dir,
                    cache_file=self._cache_file,
                    target_host=target_host,
                    exclude_proxy_uri=excl,
                ),
            )
        if isinstance(res, dict) and res.get("success") and res.get("running"):
            self._last_working_source_tier = str(res.get("tier") or "Tier 1")
            return res.get("proxyUrl")
        return None

    async def start_tunnel_for_node(
        self,
        node_uri: str,
        port: int = 10818,
        target_host: str = "objects.githubusercontent.com",
    ) -> bool:
        from core.runtime_state import proxy_selection_scope
        loop = asyncio.get_running_loop()
        excl = self._exclude_proxy_uri()
        async with proxy_selection_scope(duration=60.0):
            res = await loop.run_in_executor(
                None,
                lambda: sentinel_core_bridge.rotator_start_node(
                    node_uri,
                    self._bin_dir,
                    cache_file=self._cache_file,
                    port=port,
                    target_host=target_host,
                    exclude_proxy_uri=excl,
                ),
            )
        return bool(isinstance(res, dict) and res.get("success") and res.get("running"))

    async def test_proxy_alive(
        self,
        proxy_url: Optional[str],
        target_host: str = "objects.githubusercontent.com",
        target_port: int = 443,
        timeout: float = 4.0,
    ) -> Tuple[bool, float]:
        loop = asyncio.get_running_loop()
        timeout_ms = max(500, int(timeout * 1000))
        if not proxy_url:
            res = await loop.run_in_executor(
                None,
                lambda: sentinel_core_bridge.ping_host(target_host, int(target_port), timeout_ms),
            )
            if isinstance(res, dict) and res.get("success"):
                return True, float(res.get("latencyMs", 0.0))
            return False, 999999.0

        res = await loop.run_in_executor(
            None,
            lambda: sentinel_core_bridge.rotator_probe_proxy(
                proxy_url,
                target_host=target_host,
                target_port=int(target_port),
                timeout_ms=timeout_ms,
            ),
        )
        if isinstance(res, dict) and res.get("success"):
            return True, float(res.get("latencyMs", 0.0))
        return False, 999999.0


proxy_rotator = SocksProxyRotator()


def _mask_proxy_display(proxy_url: Optional[str]) -> str:
    if not proxy_url:
        return "direct"
    if "@" in proxy_url and "://" in proxy_url:
        proto, rest = proxy_url.split("://", 1)
        _, host_part = rest.rsplit("@", 1)
        return f"{proto}://***@{host_part}"
    return proxy_url


def safe_swap_bot_session(bot, new_session):
    """Safely swaps bot.session and schedules asynchronous closure of the previous session."""
    old_session = bot.session
    bot.session = new_session
    if old_session and old_session is not new_session:
        try:
            asyncio.create_task(old_session.close())
        except Exception:
            pass


_rotation_lock = asyncio.Lock()
_is_rotating = False
_using_fallback = False
_active_fallback_proxy = None
_recovery_task = None


async def _probe_or_restore_primary(primary_proxy: Optional[str]) -> Tuple[bool, float]:
    """Check if primary channel (direct, external proxy, or VPN node) is reachable again."""
    from core.config import settings
    if primary_proxy == "socks5://127.0.0.1:10808" and getattr(settings, "proxy_url", None):
        node_uri = settings.proxy_url
        if "://" in node_uri and not node_uri.lower().startswith(("socks", "http")):
            parsed = sentinel_core_bridge.parse_proxy_uri(node_uri)
            if isinstance(parsed, dict) and parsed.get("server") and parsed.get("port"):
                ping_res = await asyncio.to_thread(
                    sentinel_core_bridge.ping_host,
                    str(parsed["server"]),
                    int(parsed["port"]),
                    4000,
                )
                if not (isinstance(ping_res, dict) and ping_res.get("success")):
                    return False, 999999.0
                return True, float(ping_res.get("latencyMs", 0.0))
    return await proxy_rotator.test_proxy_alive(primary_proxy, target_host="api.telegram.org", timeout=4.0)


async def handle_telegram_connection_failure(bot, primary_proxy, session_kwargs):
    """Re-checks primary channel after network failure and rotates via Go sentinel-core if unreachable."""
    global _is_rotating, _using_fallback, _active_fallback_proxy, _recovery_task
    if _rotation_lock.locked() or _is_rotating:
        return

    async with _rotation_lock:
        _is_rotating = True
        try:
            from aiogram.client.session.aiohttp import AiohttpSession
            from core.messages.proxy import get_proxy_switch_alert
            from core.sender import send_alert_to_admins
            from core.config import settings

            logger.warning("[Proxy Rotator] Lost connection to Telegram. Waiting 5s before re-checking primary channel...")
            await asyncio.sleep(5)

            is_primary_alive, lat = await _probe_or_restore_primary(primary_proxy)
            if is_primary_alive:
                logger.info("[Proxy Rotator] Primary channel (%s) confirmed alive (%.1f ms).", _mask_proxy_display(primary_proxy), lat)
                if _using_fallback:
                    if primary_proxy == "socks5://127.0.0.1:10808" and getattr(settings, "proxy_url", None):
                        await proxy_rotator.start_tunnel_for_node(settings.proxy_url, port=10808, target_host="api.telegram.org")
                    else:
                        await asyncio.to_thread(proxy_rotator.stop_tunnel)
                    sess = AiohttpSession(proxy=primary_proxy, **session_kwargs) if primary_proxy else AiohttpSession(**session_kwargs)
                    safe_swap_bot_session(bot, sess)
                    _using_fallback = False
                    _active_fallback_proxy = None
                return

            logger.warning("[Proxy Rotator] Primary channel (%s) unresponsive. Selecting Go failover proxy...", _mask_proxy_display(primary_proxy))
            new_proxy = await proxy_rotator.get_working_proxy(target_host="api.telegram.org")
            if new_proxy:
                safe_swap_bot_session(bot, AiohttpSession(proxy=new_proxy, **session_kwargs))
                _using_fallback = True
                _active_fallback_proxy = new_proxy
                logger.info("[Proxy Rotator] Switched bot session to fallback proxy: %s", new_proxy)

                tier_info = proxy_rotator._last_working_source_tier or "Tier 1"
                asyncio.create_task(send_alert_to_admins(
                    get_proxy_switch_alert(_mask_proxy_display(primary_proxy), new_proxy, tier_info=tier_info)
                ))

                if _recovery_task is None or _recovery_task.done():
                    _recovery_task = asyncio.create_task(
                        _primary_proxy_recovery_loop(bot, primary_proxy, session_kwargs),
                        name="primary_proxy_recovery_loop",
                    )
            else:
                logger.error("[Proxy Rotator] Failed to find working fallback proxy.")
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.error("[Proxy Rotator] Error handling connection failure: %s", e)
        finally:
            _is_rotating = False


async def _primary_proxy_recovery_loop(bot, primary_proxy, session_kwargs):
    """Periodically checks primary channel recovery every 60s and restores stable session."""
    global _using_fallback, _active_fallback_proxy
    import html
    from aiogram.client.session.aiohttp import AiohttpSession
    from core.config import settings
    from core.messages.proxy import get_proxy_restored_alert
    from core.sender import send_alert_to_admins

    display_primary = _mask_proxy_display(primary_proxy)
    logger.info("[Proxy Rotator] Started background recovery monitor for primary channel (%s)...", display_primary)
    while _using_fallback:
        try:
            await asyncio.sleep(60)
            if not _using_fallback:
                break
            async with _rotation_lock:
                if not _using_fallback:
                    break
                is_alive, _ = await _probe_or_restore_primary(primary_proxy)
                if is_alive:
                    if primary_proxy == "socks5://127.0.0.1:10808" and getattr(settings, "proxy_url", None):
                        ok = await proxy_rotator.start_tunnel_for_node(settings.proxy_url, port=10808, target_host="api.telegram.org")
                        if not ok:
                            continue
                    else:
                        await asyncio.to_thread(proxy_rotator.stop_tunnel)

                    logger.info("[Proxy Rotator] Primary channel (%s) recovered. Restoring session.", display_primary)
                    sess = AiohttpSession(proxy=primary_proxy, **session_kwargs) if primary_proxy else AiohttpSession(**session_kwargs)
                    safe_swap_bot_session(bot, sess)
                    _using_fallback = False
                    _active_fallback_proxy = None
                    asyncio.create_task(send_alert_to_admins(
                        get_proxy_restored_alert(html.escape(display_primary)),
                        parse_mode="markdown",
                    ))
                    break
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.error("[Proxy Rotator] Error in primary proxy recovery loop: %s", e)
