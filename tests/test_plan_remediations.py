"""Regression and unit tests covering the architectural remediation plan."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError


CONTROLLER_DIR = Path(__file__).resolve().parent.parent
BOT_DIR = CONTROLLER_DIR / "bot"


@pytest.mark.parametrize(
    "import_stmt",
    [
        "import main",
        "import handlers",
        "import handlers.ban_center",
        "import handlers.base",
        "import handlers.keyboards",
        "import handlers.whitelist",
        "import handlers.trusted_lxc",
        "import modules.router.router",
        "import modules.router.handlers",
        "import modules.proxmox.monitor",
    ],
)
def test_cold_subprocess_imports_no_circular_errors(import_stmt: str):
    env = os.environ.copy()
    env.update(
        {
            "PYTHONPATH": str(BOT_DIR),
            "BOT_TOKEN": "123456789:AABBCCDDEEFFgg",
            "ADMIN_IDS": "111111,222222",
            "PROXMOX_HOST": "192.168.1.100:8006",
            "PROXMOX_USER": "root@pam",
            "PROXMOX_TOKEN_ID": "bot-token",
            "PROXMOX_TOKEN_SECRET": "secret",
            "REMOTE_SERVER_IP": "198.51.100.50",
            "BOT_LANGUAGE": "ru",
        }
    )
    proc = subprocess.run(
        [sys.executable, "-c", import_stmt],
        cwd=str(BOT_DIR),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, (
        f"Cold import failed for `{import_stmt}`:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    )


@pytest.mark.asyncio
async def test_proxmox_nodes_callback_answer_and_error_alert():
    from modules.proxmox.handlers import nodes as nodes_mod

    callback = MagicMock()
    callback.data = "proxmox_main"
    callback.message = MagicMock()
    callback.message.edit_text = AsyncMock()
    callback.answer = AsyncMock()

    fake_kb = MagicMock(inline_keyboard=[])
    with patch.object(nodes_mod, "get_node_keyboard_async", AsyncMock(return_value=fake_kb)):
        await nodes_mod.process_proxmox_main(callback)

    callback.message.edit_text.assert_awaited_once()
    callback.answer.assert_awaited_once()

    # Verify Proxmox error inside node_select displays an alert instead of swallowing or spinning
    err_cb = MagicMock()
    err_cb.data = "node_local:pve1"
    err_cb.message = MagicMock()
    err_cb.message.edit_text = AsyncMock()
    err_cb.answer = AsyncMock()

    with patch(
        "modules.proxmox.api.proxmox_manager.parse_node_ref",
        side_effect=RuntimeError("PVE offline"),
    ):
        await nodes_mod.process_node_select(err_cb)

    err_cb.answer.assert_awaited_once()
    _, kwargs = err_cb.answer.call_args
    assert kwargs.get("show_alert") is True


@pytest.mark.asyncio
async def test_proxmox_vms_callback_answer_and_error_alert():
    from modules.proxmox.handlers import vms as vms_mod

    # 1. Successful VM command: answers toast once and passes answer_callback=False to _render_vm_status
    ok_cb = MagicMock()
    ok_cb.data = "cmd_start_local:pve1_101_lxc"
    ok_cb.message = MagicMock()
    ok_cb.message.edit_text = AsyncMock()
    ok_cb.message.answer = AsyncMock()
    ok_cb.answer = AsyncMock()

    fake_client = MagicMock()
    fake_client.display_name = "PVE1"
    fake_client.start_vm = MagicMock()
    fake_client.get_vm_status = MagicMock(return_value={"status": "running", "name": "test-lxc"})

    with (
        patch.object(vms_mod.proxmox_manager, "parse_node_ref", return_value=(fake_client, "pve1")),
        patch.object(vms_mod.proxmox_manager, "has_multiple_hosts", return_value=False),
        patch.object(vms_mod, "get_vm_control_keyboard", return_value=MagicMock()),
        patch.object(vms_mod.asyncio, "sleep", AsyncMock()),
    ):
        await vms_mod.process_vm_control(ok_cb)

    fake_client.start_vm.assert_called_once_with("pve1", "101", True)
    ok_cb.answer.assert_awaited_once()
    ok_cb.message.edit_text.assert_awaited_once()

    # 2. Failed VM command: answer() shows error alert instead of closing silently beforehand
    fail_cb = MagicMock()
    fail_cb.data = "cmd_start_local:pve1_101_lxc"
    fail_cb.message = MagicMock()
    fail_cb.message.answer = AsyncMock()
    fail_cb.answer = AsyncMock()

    fake_client.start_vm = MagicMock(side_effect=RuntimeError("Lock timeout"))
    with patch.object(vms_mod.proxmox_manager, "parse_node_ref", return_value=(fake_client, "pve1")):
        await vms_mod.process_vm_control(fail_cb)

    fail_cb.answer.assert_awaited_once()
    assert fail_cb.answer.call_args.kwargs.get("show_alert") is True
    assert "Lock timeout" in fail_cb.answer.call_args.args[0]

    # 3. Host reboot failure & success alerts
    reboot_fail_cb = MagicMock()
    reboot_fail_cb.data = "cmd_reboot_host_exec_local:pve1"
    reboot_fail_cb.answer = AsyncMock()
    fake_client.reboot_node = MagicMock(side_effect=RuntimeError("Permission denied"))
    with patch.object(vms_mod.proxmox_manager, "parse_node_ref", return_value=(fake_client, "pve1")):
        await vms_mod.process_host_reboot_exec(reboot_fail_cb)
    assert reboot_fail_cb.answer.call_args.kwargs.get("show_alert") is True

    reboot_ok_cb = MagicMock()
    reboot_ok_cb.data = "cmd_reboot_host_exec_local:pve1"
    reboot_ok_cb.answer = AsyncMock()
    fake_client.reboot_node = MagicMock()
    with patch.object(vms_mod.proxmox_manager, "parse_node_ref", return_value=(fake_client, "pve1")):
        await vms_mod.process_host_reboot_exec(reboot_ok_cb)
    assert reboot_ok_cb.answer.call_args.kwargs.get("show_alert") is True


def test_validate_ip_or_port_rule_validation():
    from core.firewall_common import validate_ip_or_port_rule

    assert validate_ip_or_port_rule("198.51.100.77") == "198.51.100.77"
    assert validate_ip_or_port_rule("198.51.100.77:443") == "198.51.100.77:443"
    assert validate_ip_or_port_rule("198.51.100.77:*") == "198.51.100.77:*"
    assert validate_ip_or_port_rule("2001:0db8::1") == "2001:db8::1"
    assert validate_ip_or_port_rule("[2001:0db8::1]:8443") == "[2001:db8::1]:8443"
    assert validate_ip_or_port_rule("[2001:0db8::1]:*") == "[2001:db8::1]:*"

    for bad in (
        "",
        "999.999.999.999",
        "999.999.999.999:80",
        "198.51.100.77:0",
        "198.51.100.77:65536",
        "198.51.100.77:abc",
        "2001:db8::1%eth0",
        "[2001:db8::1",
        "198.51.100.0/24",
    ):
        with pytest.raises(ValueError):
            validate_ip_or_port_rule(bad)


@pytest.mark.asyncio
async def test_whitelist_add_cli_and_is_whitelisted_ipv4_ipv6(tmp_path, monkeypatch):
    import core.db as db_mod
    from handlers import whitelist as wl_mod

    monkeypatch.setattr(db_mod, "DB_FILE", str(tmp_path / "wl_test.db"))
    db_mod.init_db()
    monkeypatch.setattr(wl_mod, "sync_whitelists_to_panels", AsyncMock())

    # Reject invalid IP 999.999.999.999
    bad_msg = MagicMock()
    bad_msg.text = "/whitelist_add 999.999.999.999"
    bad_msg.reply = AsyncMock()
    await wl_mod.cmd_whitelist_add_cli(bad_msg)
    bad_msg.reply.assert_awaited_once()
    assert await db_mod.get_node_whitelists() == {}

    # Accept IPv4:port and [IPv6]:port
    ok_v4 = MagicMock()
    ok_v4.text = "/whitelist_add 198.51.100.77:8443 pve1"
    ok_v4.reply = AsyncMock()
    await wl_mod.cmd_whitelist_add_cli(ok_v4)

    ok_v6 = MagicMock()
    ok_v6.text = "/whitelist_add [2001:0db8::1]:443 pve1"
    ok_v6.reply = AsyncMock()
    await wl_mod.cmd_whitelist_add_cli(ok_v6)

    saved = await db_mod.get_node_whitelists()
    assert "198.51.100.77:8443" in saved["pve1"]["ip_ports"]
    assert "[2001:db8::1]:443" in saved["pve1"]["ip_ports"]

    assert await db_mod.is_whitelisted("pve1", ip="198.51.100.77", port=8443) is True
    assert await db_mod.is_whitelisted("pve1", ip="198.51.100.77", port=80) is False
    assert await db_mod.is_whitelisted("pve1", ip="2001:0db8:0000:0000:0000:0000:0000:0001", port=443) is True
    assert await db_mod.is_whitelisted("pve1", ip="2001:db8::1", port=8080) is False

    # Wildcard match
    await db_mod.save_node_whitelists({"global": {"ip_ports": ["*:53"], "processes": []}})
    assert await db_mod.is_whitelisted("pve1", ip="2001:db8::99", port=53) is True


@pytest.mark.asyncio
async def test_admin_filter():
    from core.config import settings
    from core.middlewares import AdminFilter

    flt = AdminFilter()

    no_user = SimpleNamespace(from_user=None)
    assert await flt(no_user) is False

    non_admin = SimpleNamespace(from_user=SimpleNamespace(id=999999))
    admin = SimpleNamespace(from_user=SimpleNamespace(id=111111))

    with settings.override(admin_ids=[111111]):
        assert await flt(admin) is True
        assert await flt(non_admin) is False

    with settings.override(admin_ids=[]):
        assert await flt(admin) is False


@pytest.mark.asyncio
async def test_runtime_state_and_proxy_scope():
    from core import runtime_state

    runtime_state.recent_bot_ports.clear()
    runtime_state.recent_bot_ports.append(10808)
    assert 10808 in runtime_state.recent_bot_ports

    assert runtime_state.is_proxy_selection_in_progress() is False
    async with runtime_state.proxy_selection_scope(duration=15.0):
        assert runtime_state.is_proxy_selection_in_progress() is True
    assert runtime_state.is_proxy_selection_in_progress() is False


def test_env_utils_cp1251_and_roundtrip(tmp_path):
    from core.env_utils import ensure_utf8_env, parse_env_content, read_env_file, set_env_value

    env_file = tmp_path / ".env"
    env_file.write_bytes('BOT_NAME="Привет"\nPROXMOX_HOST=10.0.0.1\n'.encode("cp1251"))

    ensure_utf8_env(str(env_file))
    parsed = read_env_file(str(env_file))
    assert parsed["BOT_NAME"] == "Привет"
    assert parsed["PROXMOX_HOST"] == "10.0.0.1"

    assert set_env_value(str(env_file), "PROXMOX_HOST", "10.0.0.2") is True
    assert set_env_value(str(env_file), "NEW_KEY", "abc") is True
    updated = parse_env_content(env_file.read_text(encoding="utf-8"))
    assert updated == {"BOT_NAME": "Привет", "PROXMOX_HOST": "10.0.0.2", "NEW_KEY": "abc"}


def test_safe_log_record_unmatched_key():
    from core.logging_setup import SafeLogRecord, install_safe_log_record_factory

    prev_factory = logging.getLogRecordFactory()
    try:
        install_safe_log_record_factory()
        rec_key = logging.makeLogRecord(
            {
                "name": "test",
                "levelno": logging.INFO,
                "levelname": "INFO",
                "msg": "untranslated_event_key",
                "args": ("10.0.0.5", 22),
            }
        )
        assert isinstance(rec_key, SafeLogRecord)
        assert rec_key.getMessage() == "untranslated_event_key (10.0.0.5, 22)"

        rec_fmt = SafeLogRecord("test", logging.INFO, __file__, 1, "host=%s port=%d", ("pve1", 8006), None)
        assert rec_fmt.getMessage() == "host=pve1 port=8006"
    finally:
        logging.setLogRecordFactory(prev_factory)


def test_ssh_known_hosts_and_security_warnings(tmp_path, caplog):
    from core.config import ensure_runtime_environment, settings
    from core.remote_ssh import get_ssh_base_cmd

    server = {"ip": "198.51.100.10", "user": "root", "key": "/tmp/id_rsa"}

    with settings.override(
        ssh_known_hosts="",
        proxmox_host="192.168.1.100:8006",
        proxmox_verify_ssl=False,
        remote_monitor_enable=True,
        spectre_panels_json='[{"name":"Panel","url":"https://panel.local"}]',
        spectre_verify_ssl=False,
    ):
        assert settings.get_ssh_known_hosts() is None
        cmd = get_ssh_base_cmd(server)
        assert "StrictHostKeyChecking=no" in cmd
        assert not any(arg.startswith("UserKnownHostsFile=") for arg in cmd)

        with caplog.at_level(logging.WARNING):
            ensure_runtime_environment(settings)
        joined = "\n".join(rec.getMessage() for rec in caplog.records)
        assert "PROXMOX_VERIFY_SSL" in joined
        assert "SSH_KNOWN_HOSTS" in joined
        assert "SPECTRE_VERIFY_SSL" in joined

    kh_file = tmp_path / "known_hosts"
    kh_file.write_text("198.51.100.10 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAtest\n", encoding="utf-8")
    with settings.override(ssh_known_hosts=str(kh_file)):
        resolved = settings.get_ssh_known_hosts()
        assert resolved == str(kh_file)
        cmd_strict = get_ssh_base_cmd(server)
        assert "StrictHostKeyChecking=yes" in cmd_strict
        assert f"UserKnownHostsFile={kh_file}" in cmd_strict


@pytest.mark.asyncio
async def test_spectre_reset_panel_admin_password(monkeypatch):
    from core.config import settings
    from core.spectre_client.client import SpectrePanelInstance
    from core.spectre_client.manager import SpectreClientManager

    mgr = SpectreClientManager()

    manual_panel = SpectrePanelInstance(
        name="Manual",
        url="http://127.0.0.1:8000",
        token="tok",
        secret_path="/sec",
        source_type="manual",
        identifier="manual-1",
    )
    status, pwd, _ = await mgr.reset_panel_admin_password(manual_panel, "admin")
    assert status == "unsupported"
    assert pwd is None

    lxc_panel = SpectrePanelInstance(
        name="LXC",
        url="http://10.0.0.5:8000",
        token="tok",
        secret_path="/sec",
        source_type="lxc",
        identifier="105",
        pve_host_id="local",
    )
    monkeypatch.setattr(mgr, "_resolve_lxc_provider", lambda hid: object())
    lxc_mock = AsyncMock(return_value=(True, "ok"))
    monkeypatch.setattr(mgr, "_run_lxc_provider_cmd", lxc_mock)
    status, pwd, err = await mgr.reset_panel_admin_password(lxc_panel, "admin")
    assert status == "ok"
    assert pwd and len(pwd) == 16
    assert err == ""
    assert lxc_mock.await_args.args[2][:3] == ["docker", "exec", "spectre-panel"]

    vps_missing = SpectrePanelInstance(
        name="VPS",
        url="http://203.0.113.9:8000",
        token="tok",
        secret_path="/sec",
        source_type="vps",
        identifier="203.0.113.9",
    )
    status, pwd, _ = await mgr.reset_panel_admin_password(vps_missing, "admin")
    assert status == "not_found"
    assert pwd is None

    vps_ok = SpectrePanelInstance(
        name="VPS2",
        url="http://198.51.100.50:8000",
        token="tok",
        secret_path="/sec",
        source_type="vps",
        identifier="198.51.100.50",
    )
    ssh_mock = AsyncMock(return_value=(True, "", ""))
    monkeypatch.setattr(mgr, "_get_ssh_runner", lambda: ssh_mock)
    with settings.override(remote_servers=[{"ip": "198.51.100.50", "user": "root", "key": "/tmp/k"}]):
        status, pwd, err = await mgr.reset_panel_admin_password(vps_ok, "admin")
    assert status == "ok"
    assert pwd and len(pwd) == 16
    assert err == ""


@pytest.mark.asyncio
async def test_sender_queues_to_outbox_on_network_error(tmp_path, monkeypatch):
    import aiogram.methods as aiogram_methods
    import core.outbox as outbox_mod
    from core import sender as sender_mod

    isolated_outbox = outbox_mod.ResilientOutbox(
        outbox_file=str(tmp_path / "outbox_queue.json"),
        load_disk=False,
    )
    monkeypatch.setattr(outbox_mod, "outbox", isolated_outbox)
    sender_mod._last_send_time.clear()
    sender_mod._flood_cooldown_send.clear()
    sender_mod._flood_cooldown_edit.clear()

    net_err = TelegramNetworkError(method=MagicMock(), message="ClientConnectorError: timeout")

    # 1. Non-rich HTML path
    monkeypatch.setattr(sender_mod, "HAS_RICH_API", False)
    fake_bot_html = MagicMock()
    fake_bot_html.send_message = AsyncMock(side_effect=net_err)
    fake_bot_html.edit_message_text = AsyncMock(side_effect=net_err)
    monkeypatch.setattr(sender_mod, "bot", fake_bot_html)

    assert await sender_mod.send_rich_message(990001, "<b>Alert HTML</b>") is None
    assert await sender_mod.edit_rich_message(990002, 41, "<b>Edit HTML</b>") is None

    # 2. HAS_RICH_API=True path
    monkeypatch.setattr(sender_mod, "HAS_RICH_API", True)
    monkeypatch.setattr(sender_mod, "build_rich_message", MagicMock(return_value={}))
    monkeypatch.setattr(aiogram_methods, "SendRichMessage", MagicMock(return_value="rich_send"), raising=False)
    monkeypatch.setattr(aiogram_methods, "EditMessageText", MagicMock(return_value="rich_edit"), raising=False)
    fake_bot_rich = AsyncMock(side_effect=net_err)
    monkeypatch.setattr(sender_mod, "bot", fake_bot_rich)

    assert await sender_mod.send_rich_message(990003, "<b>Alert Rich</b>") is None
    assert await sender_mod.edit_rich_message(990004, 42, "<b>Edit Rich</b>") is None

    assert isolated_outbox.pending_count() == 4
    snap = isolated_outbox.get_pending_snapshot()
    assert len(snap) == 4
    assert snap[0]["chat_id"] == 990001 and not snap[0].get("is_edit")
    assert snap[1]["is_edit"] is True and snap[1]["message_id"] == 41
    assert snap[2]["chat_id"] == 990003 and not snap[2].get("is_edit")
    assert snap[3]["is_edit"] is True and snap[3]["message_id"] == 42
    assert (tmp_path / "outbox_queue.json").exists()
