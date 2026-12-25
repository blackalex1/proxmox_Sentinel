import asyncio
import socket
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.config import Settings, settings
from core.env_verifier import verify_env_configuration
from core.messages import _
from modules.router.backends.opnsense import OPNsenseRouterBackend
from modules.router.monitor import core as router_monitor_core
from modules.router.monitor import opnsense_syslog
from setup_modules import router_opnsense_check


def test_settings_opnsense_syslog_defaults_and_allowed_ips():
    s = Settings(
        _env_file=None,
        BOT_TOKEN="123456:ABCDEF",
        ROUTER_TYPE="opnsense",
        ROUTER_MONITOR_MODE="syslog_udp",
        OPNSENSE_API_URL="https://10.10.0.1:8443",
        OPNSENSE_SYSLOG_ALLOWED_IPS="",
    )
    assert s.opnsense_syslog_host == "0.0.0.0"
    assert s.opnsense_syslog_port == 5514
    assert s.get_opnsense_syslog_allowed_ips() == ["10.10.0.1"]
    assert "10.10.0.1" in s.get_router_gateway_ips()

    s_stale_ssh = Settings(
        _env_file=None,
        BOT_TOKEN="123456:ABCDEF",
        ROUTER_TYPE="opnsense",
        ROUTER_MONITOR_MODE="syslog_udp",
        ROUTER_SSH_HOST="192.168.1.1",
        OPNSENSE_API_URL="https://10.10.0.1:8443",
    )
    assert s_stale_ssh.get_opnsense_syslog_allowed_ips() == ["10.10.0.1"]

    s_explicit = Settings(
        _env_file=None,
        BOT_TOKEN="123456:ABCDEF",
        OPNSENSE_SYSLOG_ALLOWED_IPS="192.168.50.1, 10.0.0.0/24",
    )
    assert s_explicit.get_opnsense_syslog_allowed_ips() == ["192.168.50.1", "10.0.0.0/24"]

    s_fallback = Settings(_env_file=None, BOT_TOKEN="123456:ABCDEF")
    assert s_fallback.get_opnsense_syslog_allowed_ips() == ["192.168.1.1"]


def test_allowed_source_filter_and_candidate_lines():
    flt = opnsense_syslog.AllowedSourceFilter(["192.168.1.1", "10.20.0.0/24"])
    assert flt.allows("192.168.1.1") is True
    assert flt.allows("::ffff:192.168.1.1") is True
    assert flt.allows("10.20.0.42") is True
    assert flt.allows("192.168.1.2") is False
    assert flt.allows("not-an-ip") is False

    assert opnsense_syslog.AllowedSourceFilter(["*"]).allows("203.0.113.5") is True
    assert opnsense_syslog.AllowedSourceFilter([]).allows("127.0.0.1") is False

    assert opnsense_syslog.is_candidate_filterlog_line(
        "<134>1 2026-12-25T10:00:00+03:00 gw.local filterlog 123 - - 14,,,1000,igb0,match,block,in,4,0x0,,64,1,0,0,6,tcp,60,1.2.3.4,5.6.7.8,1234,22,0,S"
    )
    assert opnsense_syslog.is_candidate_filterlog_line(
        "<134>Dec 25 10:00:00 gw filterlog[99]: 14,,,1000,igb0,match,pass,out,4,0x0,,64,1,0,0,6,tcp,60,1.2.3.4,5.6.7.8,1234,443,0,S"
    )
    assert opnsense_syslog.is_candidate_filterlog_line(
        "14,,,1000,igb0,match,pass,in,4,0x0,,64,1,0,0,6,tcp,60,192.168.1.10,93.184.216.34,55555,443,0,S"
    )
    assert not opnsense_syslog.is_candidate_filterlog_line(
        "<30>1 2026-12-25T10:00:00+03:00 gw.local unbound 111 - - info: query example.com"
    )


def test_monitor_router_opnsense_syslog_receives_and_filters(monkeypatch):
    async def run():
        received = []
        done = asyncio.Event()
        ready = asyncio.Event()
        bound_addr = {}

        async def fake_handle(line: str) -> None:
            received.append(line)
            if len(received) >= 2:
                done.set()

        def on_ready(addr):
            bound_addr["host"], bound_addr["port"] = addr
            ready.set()

        monkeypatch.setattr(settings, "router_monitor_enable", True)
        monkeypatch.setattr(opnsense_syslog, "setup_router_logging_rules", AsyncMock(return_value=True))
        monkeypatch.setattr(opnsense_syslog, "handle_router_filterlog_line", fake_handle)

        task = asyncio.create_task(
            opnsense_syslog.monitor_router_opnsense_syslog(
                bind_host="127.0.0.1",
                bind_port=0,
                allowed_ips=["127.0.0.1"],
                ready_callback=on_ready,
            )
        )
        try:
            await asyncio.wait_for(ready.wait(), timeout=2.0)
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                payload = "\n".join(
                    [
                        "<30>1 2026-12-25T10:00:00Z gw unbound 1 - - info: ignored",
                        "<134>1 2026-12-25T10:00:01Z gw filterlog 12 - - 14,,,1000,igb0,match,pass,in,4,0x0,,64,1,0,0,6,tcp,60,192.168.1.50,8.8.8.8,50000,22,0,S",
                        "<134>Dec 25 10:00:02 gw filterlog[12]: 15,,,1001,igb0,match,block,in,4,0x0,,64,1,0,0,6,tcp,60,203.0.113.10,192.168.1.1,44444,8006,0,S",
                    ]
                ).encode("utf-8")
                sock.sendto(payload, (bound_addr["host"], bound_addr["port"]))
            finally:
                sock.close()

            await asyncio.wait_for(done.wait(), timeout=2.0)
            assert len(received) == 2
            assert "filterlog 12" in received[0]
            assert "filterlog[12]" in received[1]
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(run())


def test_monitor_router_opnsense_syslog_drops_untrusted_source(monkeypatch):
    async def run():
        received = []
        ready = asyncio.Event()
        bound_addr = {}

        async def fake_handle(line: str) -> None:
            received.append(line)

        def on_ready(addr):
            bound_addr["host"], bound_addr["port"] = addr
            ready.set()

        monkeypatch.setattr(settings, "router_monitor_enable", True)
        monkeypatch.setattr(opnsense_syslog, "setup_router_logging_rules", AsyncMock(return_value=True))
        monkeypatch.setattr(opnsense_syslog, "handle_router_filterlog_line", fake_handle)

        task = asyncio.create_task(
            opnsense_syslog.monitor_router_opnsense_syslog(
                bind_host="127.0.0.1",
                bind_port=0,
                allowed_ips=["192.0.2.99"],
                ready_callback=on_ready,
            )
        )
        try:
            await asyncio.wait_for(ready.wait(), timeout=2.0)
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                msg = b"<134>1 2026-12-25T10:00:01Z gw filterlog 12 - - 14,,,1000,igb0,match,pass,in,4,0x0,,64,1,0,0,6,tcp,60,192.168.1.50,8.8.8.8,50000,22,0,S"
                sock.sendto(msg, (bound_addr["host"], bound_addr["port"]))
            finally:
                sock.close()
            await asyncio.sleep(0.1)
            assert received == []
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(run())


def test_monitor_core_dispatches_syslog_udp(monkeypatch):
    async def run():
        monkeypatch.setattr(settings, "router_monitor_enable", True)
        monkeypatch.setattr(settings, "router_type", "opnsense")
        monkeypatch.setattr(settings, "router_monitor_mode", "syslog_udp")
        monkeypatch.setattr(router_monitor_core, "apply_runtime_core_config", lambda *_: None)
        syslog_mock = AsyncMock()
        ssh_mock = AsyncMock()
        monkeypatch.setattr(router_monitor_core, "monitor_router_opnsense_syslog", syslog_mock)
        monkeypatch.setattr(router_monitor_core, "monitor_router_opnsense", ssh_mock)

        await router_monitor_core.monitor_router_connections()
        syslog_mock.assert_awaited_once()
        ssh_mock.assert_not_awaited()

    asyncio.run(run())


def test_opnsense_backend_ssh_free_setup_and_ban(monkeypatch, tmp_path):
    async def run():
        backend = OPNsenseRouterBackend()
        monkeypatch.setattr(settings, "router_monitor_enable", True)
        monkeypatch.setattr(settings, "router_type", "opnsense")
        monkeypatch.setattr(settings, "router_monitor_mode", "syslog_udp")
        monkeypatch.setattr(settings, "router_ssh_host", "192.168.1.1")
        monkeypatch.setattr(settings, "router_ssh_user", "root")
        monkeypatch.setattr(settings, "router_ssh_password", "")
        monkeypatch.setattr(settings, "router_ssh_key", "config/nonexistent_id_rsa_router")

        assert backend._has_ssh_credentials() is False

        key_file = tmp_path / "id_rsa_opnsense"
        key_file.write_text("dummy", encoding="utf-8")
        monkeypatch.setattr(settings, "router_ssh_key", str(key_file))
        assert backend._has_ssh_credentials() is True

        monkeypatch.setattr(settings, "router_ssh_key", "")
        assert backend._has_ssh_credentials() is False

        fake_api = MagicMock()
        fake_api.is_configured = True
        fake_api.ensure_ban_alias_and_rule = AsyncMock(return_value=(True, "ok"))
        fake_api.add_to_alias = AsyncMock(return_value=(True, "ok"))
        fake_api.kill_states = AsyncMock(return_value=(True, "ok"))
        monkeypatch.setattr(backend, "_get_api", lambda: fake_api)

        ssh_runner = AsyncMock(return_value=(True, "", ""))
        ok_rules = await backend.setup_logging_rules(ssh_cmd=ssh_runner)
        assert ok_rules is True
        ssh_runner.assert_not_awaited()

        # IPv6 ban works cleanly via API without crashing or calling SSH when no SSH creds exist
        ok_v6, _msg = await backend.ban_ip("2001:db8::55", ssh_cmd=ssh_runner)
        assert ok_v6 is True
        fake_api.add_to_alias.assert_awaited_once_with(settings.opnsense_ban_alias, "2001:db8::55")
        ssh_runner.assert_not_awaited()

    asyncio.run(run())


def test_env_verifier_opnsense_syslog_udp_no_ssh_required(monkeypatch):
    monkeypatch.setenv("ENV_NON_INTERACTIVE", "1")
    monkeypatch.setattr(settings, "router_monitor_enable", True)
    monkeypatch.setattr(settings, "router_type", "opnsense")
    monkeypatch.setattr(settings, "router_monitor_mode", "syslog_udp")
    monkeypatch.setattr(settings, "router_ssh_host", "")
    monkeypatch.setattr(settings, "router_ssh_user", "")
    monkeypatch.setattr(settings, "opnsense_api_url", "https://192.168.10.1")
    monkeypatch.setattr(settings, "opnsense_api_key", "key")
    monkeypatch.setattr(settings, "opnsense_api_secret", "secret")
    monkeypatch.setattr(settings, "remote_monitor_enable", True)
    monkeypatch.setattr(settings, "remote_server_ip", "198.51.100.50")
    monkeypatch.setattr(settings, "remote_server_user", "root")
    monkeypatch.setattr(settings, "ansible_playbooks_dir", "./ansible")

    warnings = []
    with patch("logging.warning", side_effect=lambda msg, *a: warnings.append(msg)), patch(
        "logging.info"
    ):
        verify_env_configuration()

    assert _("logs", "env_verifier_router_ssh") not in str(warnings)
    assert _("logs", "env_verifier_opnsense_api") not in str(warnings)
    assert _("logs", "env_verifier_opnsense_url") not in str(warnings)

    monkeypatch.setattr(settings, "opnsense_api_url", "")
    warnings.clear()
    with patch("logging.warning", side_effect=lambda msg, *a: warnings.append(msg)), patch(
        "logging.info"
    ):
        verify_env_configuration()

    expected_url_msg = _("logs", "env_verifier_opnsense_url")
    assert any(expected_url_msg in str(w) for w in warnings)


def test_verify_opnsense_router_syslog_udp_skips_ssh(monkeypatch):
    async def run():
        monkeypatch.setattr(settings, "router_type", "opnsense")
        monkeypatch.setattr(settings, "router_monitor_mode", "syslog_udp")
        monkeypatch.setattr(settings, "opnsense_syslog_host", "127.0.0.1")
        monkeypatch.setattr(settings, "opnsense_syslog_port", 0)
        monkeypatch.setattr(settings, "opnsense_api_key", "k")
        monkeypatch.setattr(settings, "opnsense_api_secret", "s")
        monkeypatch.setattr(settings, "opnsense_api_url", "https://127.0.0.1")

        fake_api = MagicMock()
        fake_api.is_configured = True
        fake_api.base_url = "https://127.0.0.1"
        fake_api.list_aliases = AsyncMock(return_value=(True, {}, ""))
        fake_api.ensure_ban_alias_and_rule = AsyncMock(return_value=(True, ""))

        ssh_mock = AsyncMock()
        monkeypatch.setattr(router_opnsense_check, "OPNsenseAPIClient", lambda: fake_api)
        monkeypatch.setattr(router_opnsense_check, "run_router_ssh_cmd", ssh_mock)

        ok = await router_opnsense_check.verify_opnsense_router(update_mode_env=False)
        assert ok is True
        ssh_mock.assert_not_awaited()

    asyncio.run(run())
