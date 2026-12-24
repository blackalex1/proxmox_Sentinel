import asyncio
import datetime
import json
import shlex
import shutil
import subprocess
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message


# ---------------------------------------------------------------------------
# 1. Remote traffic process kill: no NameError & strict ss column port match
# ---------------------------------------------------------------------------

def test_match_ss_local_port_strict_column():
    from modules.proxmox.monitor.remote.traffic import _match_ss_local_port

    line = 'tcp ESTAB 0 0 10.0.0.2:443 198.51.100.9:51234 users:(("xray",pid=42,fd=3))'
    assert _match_ss_local_port(line, 443) is True
    assert _match_ss_local_port(line, 51234) is False
    assert _match_ss_local_port(line, 44) is False
    assert _match_ss_local_port(line, 1443) is False

    ipv6_zone_line = 'tcp ESTAB 0 0 fe80::1:443%eth0 2001:db8::2:9000 users:(("curl",pid=77,fd=4))'
    assert _match_ss_local_port(ipv6_zone_line, 443) is True
    assert _match_ss_local_port(ipv6_zone_line, 80) is False


@pytest.mark.asyncio
async def test_get_and_kill_remote_process_success_and_whitelist():
    from modules.proxmox.monitor.remote.traffic import get_and_kill_remote_process

    server = {"ip": "203.0.113.10"}
    ss_out = 'tcp ESTAB 0 0 10.0.0.5:55555 198.51.100.1:8080 users:(("badproc",pid=912,fd=5))\n'

    with patch(
        "modules.proxmox.monitor.remote.traffic.run_remote_ssh_cmd",
        new=AsyncMock(side_effect=[(True, ss_out, ""), (True, "", "")]),
    ) as mock_ssh, patch(
        "modules.proxmox.monitor.remote.traffic.is_whitelisted",
        new=AsyncMock(return_value=False),
    ):
        proc_name, pid = await get_and_kill_remote_process(server, 55555)

    assert proc_name == "badproc"
    assert pid == "912"
    assert mock_ssh.call_count == 2
    assert mock_ssh.call_args_list[1].args[1] == ["kill -9 912"]

    ss_crit = 'tcp ESTAB 0 0 10.0.0.5:55556 198.51.100.1:443 users:(("xray",pid=101,fd=5))\n'
    with patch(
        "modules.proxmox.monitor.remote.traffic.run_remote_ssh_cmd",
        new=AsyncMock(return_value=(True, ss_crit, "")),
    ) as mock_ssh_crit, patch(
        "modules.proxmox.monitor.remote.traffic.is_whitelisted",
        new=AsyncMock(return_value=False),
    ):
        proc_name, status = await get_and_kill_remote_process(server, 55556)

    assert proc_name == "xray"
    assert status == "WHITELISTED"
    mock_ssh_crit.assert_called_once()


# ---------------------------------------------------------------------------
# 2. Frozen CallbackQuery compatibility & no double callback.answer
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_frozen_callback_query_in_vms_and_spectre_panel():
    from core.spectre_client import spectre_manager
    from core.spectre_client.client import SpectrePanelInstance
    from modules.proxmox.handlers.vms import process_vm_control
    from handlers.spectre.panel import cb_spectre_client_act

    vm_status_data = {"status": "running", "cpu": 0.1, "mem": 1024**3, "maxmem": 2 * 1024**3, "uptime": 60, "name": "test"}

    with patch("modules.proxmox.handlers.vms.asyncio.sleep", new=AsyncMock()), \
         patch("modules.proxmox.handlers.vms.proxmox.start_vm"), \
         patch("modules.proxmox.handlers.vms.proxmox.get_vm_status", return_value=vm_status_data):
        frozen_vm_cb = MagicMock()
        frozen_vm_cb.answer = AsyncMock()
        frozen_vm_cb.message = AsyncMock()
        type(frozen_vm_cb).data = property(
            fget=lambda self: "cmd_start_pve1_101_lxc",
            fset=lambda self, v: (_ for _ in ()).throw(TypeError("Instance is frozen")),
        )
        await process_vm_control(frozen_vm_cb)
        frozen_vm_cb.answer.assert_called_once()
        frozen_vm_cb.message.edit_text.assert_awaited()

    panel_key = "test_frozen_panel"
    mock_panel = MagicMock(spec=SpectrePanelInstance)
    mock_panel.name = "FrozenPanel"
    mock_panel.request = AsyncMock(side_effect=[
        (True, {"success": True}),
        (True, {"success": True, "clients": [{"client": {"email": "u1", "up": 0, "down": 0, "total": 0, "enable": 0, "expiry_time": 0}}]}),
    ])
    spectre_manager.set_panel(panel_key, mock_panel)
    try:
        frozen_sp_cb = MagicMock()
        frozen_sp_cb.answer = AsyncMock()
        frozen_sp_cb.message = AsyncMock()
        frozen_sp_cb.message.chat.id = 777
        frozen_sp_cb.message.message_id = 888
        type(frozen_sp_cb).data = property(
            fget=lambda self: f"spectre_client_act:{panel_key}:u1:ban",
            fset=lambda self, v: (_ for _ in ()).throw(TypeError("Instance is frozen")),
        )
        with patch("core.sender.edit_rich_message", new=AsyncMock()):
            await cb_spectre_client_act(frozen_sp_cb)
        # Must answer only once (answer_callback=False passed down to view) and never assign .data
        assert frozen_sp_cb.answer.call_count == 1
    finally:
        spectre_manager.remove_panel(panel_key)


# ---------------------------------------------------------------------------
# 3. Proxmox router ordering & Spectre approve_ip / block_ip error handling
# ---------------------------------------------------------------------------

def test_proxmox_clone_router_precedes_vms_router():
    from modules.proxmox.handlers import router as proxmox_router
    from modules.proxmox.handlers.clone import router as clone_router
    from modules.proxmox.handlers.vms import router as vms_router

    sub_routers = list(proxmox_router.sub_routers)
    assert clone_router in sub_routers
    assert vms_router in sub_routers
    assert sub_routers.index(clone_router) < sub_routers.index(vms_router)


@pytest.mark.asyncio
async def test_approve_ip_and_block_ip_handle_failures_cleanly():
    from core.spectre_client import spectre_manager
    from core.spectre_client.client import SpectrePanelInstance
    from handlers.spectre.clients import cb_approve_ip, cb_block_ip

    cb = AsyncMock()
    cb.data = "approve_ip:alice<script>:198.51.100.5"
    cb.message = AsyncMock()

    with patch("services.panel_sync.approve_and_sync_ip", new=AsyncMock(return_value=False)):
        await cb_approve_ip(cb)
    cb.message.edit_text.assert_not_called()
    cb.answer.assert_awaited_once()
    assert cb.answer.call_args.kwargs.get("show_alert") is True

    cb.reset_mock()
    with patch("services.panel_sync.approve_and_sync_ip", new=AsyncMock(return_value=True)):
        await cb_approve_ip(cb)
    cb.message.edit_text.assert_awaited_once()
    edited_html = cb.message.edit_text.call_args.args[0]
    assert "&lt;script&gt;" in edited_html
    assert "<script>" not in edited_html

    mock_panel = MagicMock(spec=SpectrePanelInstance)
    mock_panel.name = "p1"
    mock_panel.request = AsyncMock(return_value=(False, {"msg": "panel unreachable"}))
    spectre_manager.set_panel("p1", mock_panel)
    try:
        cb_blk = AsyncMock()
        cb_blk.data = "block_ip:p1:bob:203.0.113.99"
        cb_blk.message = AsyncMock()
        await cb_block_ip(cb_blk)
        cb_blk.message.edit_text.assert_not_called()
        assert "panel unreachable" in cb_blk.answer.call_args.args[0]
    finally:
        spectre_manager.remove_panel("p1")


# ---------------------------------------------------------------------------
# 4. SSH alert key-tree shell quoting safety
# ---------------------------------------------------------------------------

def test_get_ban_key_tree_cmd_quotes_untrusted_fingerprint():
    from handlers.ssh_alerts import get_ban_key_tree_cmd

    payload = "SHA256:abc'; touch /tmp/pwned; echo 'x"
    cmd = get_ban_key_tree_cmd(payload)
    assert shlex.quote(payload) in cmd

    bash_bin = shutil.which("bash") or r"C:\Program Files\Git\bin\bash.exe"
    try:
        proc = subprocess.run([bash_bin, "-n", "-c", cmd], capture_output=True, text=True, timeout=5)
        assert proc.returncode == 0, proc.stderr
    except FileNotFoundError:
        pass


# ---------------------------------------------------------------------------
# 5. IPv6 zone-ID rejection & Ansible path/limit traversal prevention
# ---------------------------------------------------------------------------

def test_validate_ip_no_zone_rejects_scope_id_and_garbage():
    from modules.proxmox.monitor.firewall_common import validate_ip_no_zone

    assert validate_ip_no_zone("192.168.1.50") == "192.168.1.50"
    assert validate_ip_no_zone("2001:0db8::1") == "2001:db8::1"

    for bad in ("fe80::1%eth0", "1.2.3.4; id", "not-an-ip", ""):
        with pytest.raises(ValueError):
            validate_ip_no_zone(bad)


@pytest.mark.asyncio
async def test_ansible_executor_rejects_bad_limit_and_traversal(tmp_path):
    from core.config import Settings
    from modules.ansible.executor import execute_ansible_playbook

    storage = MemoryStorage()
    key = StorageKey(bot_id=1, chat_id=1, user_id=1)

    with patch.object(Settings, "get_ansible_playbooks_dir", return_value=str(tmp_path)), \
         patch("modules.ansible.executor.asyncio.create_subprocess_exec", new=AsyncMock()) as mock_exec:
        state1 = FSMContext(storage=storage, key=key)
        await state1.set_data({"playbook_path": str(tmp_path / ".." / "etc" / "passwd"), "real_filename": "passwd"})
        cb1 = AsyncMock(spec=CallbackQuery)
        cb1.answer = AsyncMock()
        await execute_ansible_playbook(cb1, state1, limit_host="all")
        cb1.answer.assert_awaited_once()
        assert cb1.answer.call_args.kwargs.get("show_alert") is True
        mock_exec.assert_not_called()

        pb = tmp_path / "site.yml"
        pb.write_text("- hosts: all\n", encoding="utf-8")
        state2 = FSMContext(storage=storage, key=key)
        await state2.set_data({"playbook_path": str(pb), "real_filename": "site.yml"})
        cb2 = AsyncMock(spec=CallbackQuery)
        cb2.answer = AsyncMock()
        await execute_ansible_playbook(cb2, state2, limit_host="web; rm -rf /")
        cb2.answer.assert_awaited_once()
        assert cb2.answer.call_args.kwargs.get("show_alert") is True
        mock_exec.assert_not_called()


# ---------------------------------------------------------------------------
# 6. Router unban preserves temp_bans DB record on SSH failure
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_unban_router_ip_retains_db_row_on_ssh_failure():
    from core.db import execute_read_one, execute_write
    from core.config import settings
    from modules.router.router import unban_router_ip

    test_ip = "10.99.99.99"
    expire = (datetime.datetime.now() + datetime.timedelta(minutes=5)).isoformat()
    await execute_write(
        "INSERT OR REPLACE INTO temp_bans (server_ip, dst_ip, expire_time, reason) VALUES (?, ?, ?, ?)",
        ("router", test_ip, expire, "test"),
    )
    try:
        with settings.override(router_monitor_enable=True, router_type="openwrt"):
            with patch("modules.router.router.run_router_ssh_cmd", new=AsyncMock(return_value=(False, "", "timeout"))):
                ok, err = await unban_router_ip(test_ip)
            assert ok is False
            assert "timeout" in err
            assert await execute_read_one("SELECT 1 FROM temp_bans WHERE server_ip='router' AND dst_ip=?", (test_ip,)) is not None

            with patch("modules.router.router.run_router_ssh_cmd", new=AsyncMock(return_value=(True, "", ""))):
                ok2, _ = await unban_router_ip(test_ip)
            assert ok2 is True
            assert await execute_read_one("SELECT 1 FROM temp_bans WHERE server_ip='router' AND dst_ip=?", (test_ip,)) is None
    finally:
        await execute_write("DELETE FROM temp_bans WHERE server_ip='router' AND dst_ip=?", (test_ip,))


# ---------------------------------------------------------------------------
# 7. Router helpers is_local_source gate prevents external bypass
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_check_is_bot_or_admin_requires_local_source_for_dst_match():
    from core.config import settings
    from modules.router.monitor.helpers import check_is_bot_or_admin

    with settings.override(router_ssh_host="192.168.1.1", router_ssh_port=22, proxmox_host="192.168.1.10"):
        with patch("modules.router.monitor.helpers.get_host_local_ips", return_value=["192.168.1.50"]), \
             patch("modules.router.monitor.helpers._sys_utils.get_bot_public_ip", new=AsyncMock(return_value="198.51.100.2")), \
             patch("modules.router.monitor.helpers.is_local_bot_process", new=AsyncMock(return_value=False)):
            # External source trying to talk to router SSH port MUST NOT be trusted
            assert await check_is_bot_or_admin("203.0.113.88", 55000, dst_host="192.168.1.1", dst_port=22) is False
            # Local host source targeting router SSH port IS trusted
            assert await check_is_bot_or_admin("192.168.1.50", 55000, dst_host="192.168.1.1", dst_port=22) is True


# ---------------------------------------------------------------------------
# 8. Router handlers _active_banning_ips concurrency & exception cleanup
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_router_active_banning_ips_deduplicates_and_cleans_up():
    from core.config import settings
    from modules.router.monitor import router_handlers

    event = {
        "src_ip": "192.168.50.77",
        "src_port": 44444,
        "dst_host": "198.51.100.1",
        "dst_port": 22,
        "proto": "TCP",
        "is_threat": True,
        "should_autoban": True,
        "reason": "Port scan",
    }
    started = asyncio.Event()
    release = asyncio.Event()
    ban_calls = 0

    async def slow_ban(ip, reason=None):
        nonlocal ban_calls
        ban_calls += 1
        started.set()
        await release.wait()
        raise RuntimeError("transient router error")

    router_handlers._active_banning_ips.clear()
    router_handlers._recent_autobans.clear()
    with settings.override(router_monitor_enable=True, router_auto_ban=True), \
         patch("core.db.is_router_port_allowed", new=AsyncMock(return_value=False)), \
         patch("core.db.is_whitelisted", new=AsyncMock(return_value=False)), \
         patch("core.db.execute_read_one", new=AsyncMock(return_value=None)), \
         patch("modules.router.monitor.router_handlers.check_is_bot_or_admin", new=AsyncMock(return_value=False)), \
         patch("modules.router.monitor.router_handlers.ban_router_ip", side_effect=slow_ban):
        t1 = asyncio.create_task(router_handlers._process_router_event("Conntrack", event))
        await started.wait()
        # Second concurrent event for same src_ip must bail out immediately
        await router_handlers._process_router_event("Conntrack", event)
        release.set()
        with pytest.raises(RuntimeError):
            await t1

    assert ban_calls == 1
    assert "192.168.50.77" not in router_handlers._active_banning_ips


# ---------------------------------------------------------------------------
# 9. sentinel_core_bridge direct C-FFI execution (no CLI or Python fallback)
# ---------------------------------------------------------------------------

def test_sentinel_core_bridge_direct_ffi_without_fallbacks():
    from core import sentinel_core_bridge

    fake_lib = object()
    with patch.object(sentinel_core_bridge, "get_sentinel_lib", return_value=fake_lib), \
         patch.object(sentinel_core_bridge, "_ffi_call_json", return_value={}):
        assert sentinel_core_bridge.parse_iptables_line("non matching log") is None
        assert sentinel_core_bridge.find_xray_client_email(["line1"], "1.1.1.1", 443) == (None, None, None)
        assert sentinel_core_bridge.find_hysteria_client_email(["line1"], "1.1.1.1", 443) is None
        assert sentinel_core_bridge.parse_subscription("vless://invalid") == []
        assert sentinel_core_bridge.find_fastest_proxy(["vless://invalid"]) is None

    # No CLI subprocess fallback when native shared library is unavailable
    with patch.object(sentinel_core_bridge, "get_sentinel_lib", return_value=None), \
         patch("subprocess.Popen") as mock_popen:
        assert sentinel_core_bridge.find_hysteria_client_email(["line1"], "[2001:db8::1]", 443) is None
        assert sentinel_core_bridge.ping_host("1.2.3.4", 22) == {"success": False, "error": "failed to ping"}
        mock_popen.assert_not_called()


# ---------------------------------------------------------------------------
# 10. Outbox direct delivery queueing & _drop_requested reset on new enqueue
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_outbox_resilient_send_queues_on_network_failure_and_drop_resets(tmp_path):
    from core.outbox import ResilientOutbox

    ob = ResilientOutbox(outbox_file=str(tmp_path / "outbox_queue.json"), load_disk=False)
    ob.save_to_disk = MagicMock()
    ob.load_from_disk = MagicMock()
    mock_bot = MagicMock()
    mock_bot.send_message = AsyncMock(side_effect=ConnectionError("network down"))
    ob.patch_bot(mock_bot)

    res = await mock_bot.send_message(12345, "<b>Alert</b>", parse_mode="HTML")
    assert res is None
    assert len(ob._queue) == 1

    ob.clear_queue()
    assert ob._drop_requested is True
    assert len(ob._queue) == 0

    await ob.add_message(12345, "After clear")
    assert ob._drop_requested is False
    assert len(ob._queue) == 1

    mock_bot._original_send_message = AsyncMock(return_value=SimpleNamespace(message_id=99))
    await ob.flush_queue(mock_bot)
    mock_bot._original_send_message.assert_awaited()
    assert len(ob._queue) == 0


@pytest.mark.asyncio
async def test_direct_sentinel_core_delegates_no_python_fallback(tmp_path):
    from modules.deck_api.crypto import ensure_self_signed_cert
    from modules.proxmox.monitor.remote.watcher import is_ssh_port_open
    from modules.proxmox.monitor.utils import get_geoip_info

    with patch("core.sentinel_core_bridge.lookup_geoip", return_value=None):
        assert await get_geoip_info("8.8.8.8") == "Неизвестно"

    with patch("core.sentinel_core_bridge.ensure_self_signed_cert", return_value=None):
        with pytest.raises(RuntimeError):
            ensure_self_signed_cert(str(tmp_path / "c.pem"), str(tmp_path / "k.pem"))

    with patch("core.sentinel_core_bridge.ping_host", return_value={"success": True, "latencyMs": 3.2}) as mock_ping:
        assert await is_ssh_port_open("203.0.113.5", port=2222, timeout=1.5) is True
        mock_ping.assert_called_once_with("203.0.113.5", 2222, 1500)


# ---------------------------------------------------------------------------
# 11. SpectrePanelInstance blocks HTTPS -> HTTP downgrade & closes session
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_spectre_client_blocks_https_to_http_downgrade_and_closes():
    from core.spectre_client.client import SpectrePanelInstance

    panel = SpectrePanelInstance(
        name="TLS Panel",
        url="https://127.0.0.1:8443/panel",
        token="secret-bearer",
        secret_path="/secret",
        source_type="manual",
        identifier="tls_1",
    )
    requested_urls = []

    class FakeSession:
        closed = False

        def request(self, method, url, **kwargs):
            requested_urls.append(url)
            raise aiohttp.ClientConnectorError(MagicMock(), OSError("tls handshake failed"))

        async def close(self):
            self.closed = True

    fake_session = FakeSession()
    with patch.object(panel, "_get_session", new=AsyncMock(return_value=fake_session)):
        ok, data = await panel.request("GET", "/api/status")

    assert ok is False
    assert "Cannot connect to host" in data.get("error", "")
    assert requested_urls and all(u.startswith("https://") for u in requested_urls)
    assert not any(u.startswith("http://") for u in requested_urls)

    panel._session = fake_session
    await panel.close()
    assert fake_session.closed is True
    assert panel._session is None


# ---------------------------------------------------------------------------
# 12. proxy_rotator.test_proxy_alive(None) uses direct ping
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_proxy_rotator_test_proxy_alive_none_uses_ping_host():
    from core.proxy_rotator import SocksProxyRotator

    rot = SocksProxyRotator()
    with patch("core.proxy_rotator.sentinel_core_bridge.ping_host", return_value={"success": True, "latencyMs": 18.5}) as mock_ping, \
         patch("core.proxy_rotator.sentinel_core_bridge.rotator_probe_proxy") as mock_probe:
        alive, lat = await rot.test_proxy_alive(None, target_host="api.telegram.org", target_port=443, timeout=3.0)
    assert alive is True
    assert lat == pytest.approx(18.5)
    mock_ping.assert_called_once_with("api.telegram.org", 443, 3000)
    mock_probe.assert_not_called()

    with patch("core.proxy_rotator.sentinel_core_bridge.ping_host", return_value={"success": False}):
        alive2, lat2 = await rot.test_proxy_alive(None)
    assert alive2 is False
    assert lat2 == 999999.0


# ---------------------------------------------------------------------------
# 13. Config defaults, i18n dynamic locale, HTML/escaping, >64B history & chunking
# ---------------------------------------------------------------------------

def test_config_sensitive_ports_fallback_and_lowercase_whitelist():
    from core.config import DEFAULT_SENSITIVE_PORTS, Settings, settings

    assert Settings.parse_int_list("", SimpleNamespace(field_name="monitor_lxc_ports_sensitive")) == DEFAULT_SENSITIVE_PORTS
    assert Settings.parse_str_list([" XRay ", "Curl"], SimpleNamespace(field_name="ips_process_whitelist")) == ["xray", "curl"]

    with settings.override(ips_process_whitelist=["MyDaemon", "SSH"]):
        assert settings.is_process_whitelisted("mydaemon") is True
        assert settings.is_process_whitelisted("SSH") is True


def test_i18n_translator_tracks_settings_bot_language_dynamically():
    from core.config import settings
    from core.messages.i18n import _

    with settings.override(bot_language="ru"):
        ru_txt = _("history", "btn_prev")
    with settings.override(bot_language="en"):
        en_txt = _("history", "btn_prev")
    assert ru_txt != en_txt


def test_messages_tables_no_nested_tr_and_escape_html():
    from core.messages.ban_center import get_ban_center_table
    from core.messages.router import get_router_active_bans_text
    from core.messages.spectre import get_new_ip_alert
    from core.messages.whitelist import get_whitelist_view_table

    wl_empty = get_whitelist_view_table("node<1>", [], [])
    assert "&lt;1&gt;" in wl_empty
    assert "<tr><td><tr><td>" not in wl_empty

    bc_empty = get_ban_center_table([], [])
    assert "<tr><td><tr><td>" not in bc_empty

    alert = get_new_ip_alert(
        protocol="vless",
        panel_name="panel<b>1</b>",
        username="bad<user>",
        client_ip="1.2.3.4<script>",
        timestamp_str="12:00:00",
        history_list=[],
    )
    assert "<user>" not in alert
    assert "<script>" not in alert
    assert "&lt;user&gt;" in alert

    router_bans = get_router_active_bans_text(
        ip="10.0.0.5<evil>",
        full_ban={"reason": "scan<b>", "expire_time": "2026-12-15<x>"},
        port_bans=[{"port": 22, "protocol": "tcp", "reason": "brute<a>"}],
        allowed_ports=[{"port": 443, "protocol": "tcp<p>", "reason": "admin<r>"}],
    )
    assert "<evil>" not in router_bans
    assert "<r>" not in router_bans
    assert "&lt;evil&gt;" in router_bans
    assert "&lt;r&gt;" in router_bans


@pytest.mark.asyncio
async def test_history_long_username_callback_within_64_bytes_and_resolvable():
    from core.db import execute_write
    from handlers.history import _encode_history_cb, _resolve_history_username

    long_user = "very_long_vpn_username_" * 5 + "@example.com"
    cb_data = _encode_history_cb(long_user, 3)
    assert len(cb_data.encode("utf-8")) <= 64
    assert cb_data.startswith("vpn_hist:")
    token_part = cb_data.removeprefix("vpn_hist:").rsplit(":", 1)[0]
    assert await _resolve_history_username(token_part) == long_user

    # Simulate restart cache loss and verify DB fallback recovery
    from handlers.history import _HISTORY_USER_ALIASES
    _HISTORY_USER_ALIASES.clear()
    await execute_write(
        "INSERT INTO vpn_sessions (username, ip, connect_time) VALUES (?, ?, ?)",
        (long_user, "198.51.100.7", "2026-12-15 10:00:00"),
    )
    try:
        assert await _resolve_history_username(token_part) == long_user
    finally:
        await execute_write("DELETE FROM vpn_sessions WHERE username = ?", (long_user,))


@pytest.mark.asyncio
async def test_spectre_audit_report_chunks_long_output_and_handles_non_dict():
    from core.spectre_client import spectre_manager
    from core.spectre_client.client import SpectrePanelInstance
    from handlers.spectre.system import _send_html_chunks, run_audit_for_panel

    msg = AsyncMock(spec=Message)
    msg.answer = AsyncMock()
    kb = InlineKeyboardMarkup(inline_keyboard=[])
    long_lines = "\n".join(f"Line {i}: " + ("x" * 180) for i in range(40))
    await _send_html_chunks(msg, long_lines, kb, max_len=1000)
    assert msg.answer.call_count > 1
    assert msg.answer.call_args_list[0].kwargs.get("reply_markup") is None
    assert msg.answer.call_args_list[-1].kwargs.get("reply_markup") is kb

    panel_key = "audit_non_dict_panel"
    mock_panel = MagicMock(spec=SpectrePanelInstance)
    mock_panel.name = "NonDictPanel"
    mock_panel.get_audit_logs = AsyncMock(return_value=(True, "unexpected-string"))
    spectre_manager.set_panel(panel_key, mock_panel)
    try:
        msg.answer.reset_mock()
        await run_audit_for_panel(msg, panel_key)
        msg.answer.assert_awaited_once()
    finally:
        spectre_manager.remove_panel(panel_key)
