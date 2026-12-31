import asyncio
import logging
import aiohttp
import json
from typing import Any, Dict, Optional, Tuple

from core.env_utils import parse_env_content

logger = logging.getLogger(__name__)


async def probe_panel_url(ip: str, port: str) -> str:
    """
    Проверяет доступность панели по HTTPS и HTTP, возвращает рабочий URL.
    """
    connector = aiohttp.TCPConnector(ssl=False)
    try:
        async with aiohttp.ClientSession(connector=connector) as session:
            for proto in ["https", "http"]:
                url = f"{proto}://{ip}:{port}"
                try:
                    async with session.get(url, timeout=2) as response:
                        logging.info("spectre_discovery_panel_responded_via_protocol_status", proto, url, response.status)
                        return url
                except (aiohttp.ClientConnectorError, aiohttp.ServerDisconnectedError, asyncio.TimeoutError):
                    continue
                except Exception:
                    continue
    except Exception:
        pass
    return f"https://{ip}:{port}"


def normalize_url(url: str) -> Optional[Tuple[str, int]]:
    """
    Извлекает нормализованный хост/IP и порт из URL для надежного сравнения дубликатов.
    """
    try:
        from urllib.parse import urlparse
        if not url.startswith("http://") and not url.startswith("https://"):
            parsed = urlparse("http://" + url)
        else:
            parsed = urlparse(url)
        host = parsed.hostname
        port = parsed.port or (443 if parsed.scheme == 'https' else 80)
        if host:
            return host.lower().strip(), port
    except Exception:
        pass
    return None


class SpectrePanelInstance:
    """
    Представляет инстанс Spectre Panel (локальный LXC или удаленный VPS).
    """
    def __init__(
        self,
        name: str,
        url: str,
        token: str,
        secret_path: str,
        source_type: str,
        identifier: str,
        env_path: str = None,
        verify_ssl: bool = False,
        pve_host_id: Optional[str] = None,
    ):
        self.name = name
        self.url = url.rstrip('/')
        self.token = token
        self.secret_path = secret_path.strip('/')
        self.source_type = source_type  # 'lxc' или 'vps'
        self.identifier = identifier    # VMID для LXC, IP для VPS
        self.env_path = env_path
        self.verify_ssl = verify_ssl
        self.pve_host_id = pve_host_id
        self._session: Optional[aiohttp.ClientSession] = None
        self._session_loop = None
        self._closed: bool = False
        self._inflight: int = 0
        self._inflight_zero: Optional[asyncio.Event] = None
        self._inflight_loop = None
        self._runtime_cache: Dict[str, Any] = {}

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._closed:
            raise RuntimeError("Panel instance is closed")
        loop = asyncio.get_running_loop()
        if (
            self._session is None
            or self._session.closed
            or self._session_loop is not loop
        ):
            if self._session is not None and not self._session.closed:
                try:
                    await self._session.close()
                except Exception:
                    pass
            ssl_opt = None if self.verify_ssl else False
            connector = aiohttp.TCPConnector(ssl=ssl_opt)
            self._session = aiohttp.ClientSession(connector=connector)
            self._session_loop = loop
        return self._session

    async def close(self) -> None:
        """Закрывает переиспользуемую HTTP-сессию экземпляра панели после завершения активных запросов."""
        self._closed = True
        if self._inflight > 0 and self._inflight_zero is not None:
            try:
                if self._inflight_loop is asyncio.get_running_loop():
                    await asyncio.wait_for(self._inflight_zero.wait(), timeout=5.0)
            except (asyncio.TimeoutError, RuntimeError):
                pass
        if self._session is not None and not self._session.closed:
            try:
                await self._session.close()
            except Exception:
                pass
        self._session = None
        self._session_loop = None

    async def _parse_json_or_raw(self, response: aiohttp.ClientResponse) -> dict:
        try:
            data = await response.json()
            return data if isinstance(data, dict) else {"raw_content": data}
        except Exception:
            text = await response.text()
            try:
                parsed = json.loads(text)
                return parsed if isinstance(parsed, dict) else {"raw_content": parsed}
            except Exception:
                return {"raw_content": text}

    async def request(self, method: str, path: str, **kwargs) -> Tuple[bool, dict]:
        """
        Выполняет авторизованный запрос к API панели.
        """
        if self._closed:
            return False, {"error": "Panel instance is closed"}

        url = f"{self.url}/{path.lstrip('/')}"
        headers = dict(kwargs.pop('headers', {}) or {})
        headers['Authorization'] = f"Bearer {self.token}"
        timeout = kwargs.pop('timeout', 5)

        loop = asyncio.get_running_loop()
        if self._inflight_zero is None or self._inflight_loop is not loop:
            self._inflight_zero = asyncio.Event()
            self._inflight_loop = loop
        self._inflight_zero.clear()
        self._inflight += 1
        try:
            if self._closed:
                return False, {"error": "Panel instance is closed"}
            session = await self._get_session()
            async with session.request(method, url, headers=headers, timeout=timeout, **kwargs) as response:
                if response.status == 200:
                    return True, await self._parse_json_or_raw(response)
                text = await response.text()
                logging.warning("spectre_api_error", self.name, response.status, text[:200])
                return False, {"error": f"HTTP {response.status}", "details": text}
        except Exception as e:
            err_text = str(e).strip()
            err_desc = f"{type(e).__name__}: {err_text}" if err_text else type(e).__name__
            logging.error("spectre_api_exception_during_request", self.name, err_desc)
            return False, {"error": err_desc}
        finally:
            self._inflight = max(0, self._inflight - 1)
            if self._inflight == 0 and self._inflight_zero is not None:
                self._inflight_zero.set()

    async def get_audit_logs(self, limit: int = 10, search: str = "") -> Tuple[bool, dict]:
        """Запрашивает последние записи логов аудита с панели."""
        params = {"limit": limit}
        if search:
            params["search"] = search
        return await self.request("GET", "/api/security/audit-logs", params=params)

    async def get_outbounds(self) -> list:
        """Запрашивает список настроенных outbounds с панели."""
        success, res = await self.request("GET", "/api/routing/outbounds")
        if success and isinstance(res, dict) and res.get("success"):
            return res.get("obj", [])
        return []

