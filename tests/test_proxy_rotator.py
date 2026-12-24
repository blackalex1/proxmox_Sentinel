from unittest.mock import AsyncMock, patch

import pytest

from core.config import settings
from core.proxy_rotator import SocksProxyRotator


def test_proxy_rotation_config():
    """Verifies proxy rotation config flag exists on settings."""
    assert hasattr(settings, "enable_free_proxy_rotation")
    assert isinstance(settings.enable_free_proxy_rotation, bool)


@pytest.mark.asyncio
async def test_proxy_alive_delegates_to_go():
    """Verifies test_proxy_alive delegates cleanly to Go SentinelRotatorProbeProxy."""
    rotator = SocksProxyRotator()

    with patch(
        "core.sentinel_core_bridge.rotator_probe_proxy",
        return_value={"success": True, "proxyUrl": "socks5://127.0.0.1:10808", "latencyMs": 18.4},
    ):
        is_alive, latency = await rotator.test_proxy_alive("socks5://127.0.0.1:10808", timeout=1.0)
        assert is_alive is True
        assert latency == pytest.approx(18.4)

    with patch(
        "core.sentinel_core_bridge.rotator_probe_proxy",
        return_value={"success": False, "error": "connection refused"},
    ):
        is_alive, latency = await rotator.test_proxy_alive("socks5://127.0.0.1:10808", timeout=1.0)
        assert is_alive is False
        assert latency >= 999999


@pytest.mark.asyncio
async def test_rotator_start_node_refresh_and_stop():
    """Verifies get_working_proxy, start_tunnel_for_node, refresh_disk_cache, and stop_tunnel delegate to Go."""
    rotator = SocksProxyRotator()

    with patch(
        "core.sentinel_core_bridge.rotator_start",
        return_value={"success": True, "running": True, "proxyUrl": "socks5://127.0.0.1:10818", "tier": "Tier 1"},
    ) as mock_start:
        proxy = await rotator.get_working_proxy(target_host="api.telegram.org")
        assert proxy == "socks5://127.0.0.1:10818"
        assert rotator._last_working_source_tier == "Tier 1"
        mock_start.assert_called_once()

    with patch(
        "core.sentinel_core_bridge.rotator_start_node",
        return_value={"success": True, "running": True, "proxyUrl": "socks5://127.0.0.1:10808"},
    ) as mock_node:
        ok = await rotator.start_tunnel_for_node("vless://u@198.51.100.1:443#N1", port=10808)
        assert ok is True
        mock_node.assert_called_once()

    with patch("core.sentinel_core_bridge.rotator_refresh_cache", return_value=14) as mock_ref:
        count = await rotator.refresh_disk_cache()
        assert count == 14
        mock_ref.assert_called_once()

    with patch("core.sentinel_core_bridge.rotator_stop", return_value={"success": True}) as mock_stop:
        rotator.stop_tunnel()
        mock_stop.assert_called_once()


@pytest.mark.asyncio
async def test_proxy_selection_scope_and_router_bypass():
    """Verifies proxy_selection_scope allows host probe traffic while selecting proxies."""
    from modules.proxmox.monitor.state import is_proxy_selection_in_progress, proxy_selection_scope
    from modules.router.monitor.helpers import check_is_bot_or_admin

    assert is_proxy_selection_in_progress() is False

    with patch("core.sys_utils.get_bot_public_ip", AsyncMock(return_value="127.0.0.1")):
        async with proxy_selection_scope(duration=10.0):
            assert is_proxy_selection_in_progress() is True
            is_trusted = await check_is_bot_or_admin("127.0.0.1", 54321, "198.51.100.1", 443)
            assert is_trusted is True
