import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiogram.types import InlineKeyboardMarkup, InputRichBlockButtons, InputRichBlockTable, InputRichMessage

from core import db as db_mod
from core.config import settings
from core.messages.i18n import translator
from core.messages.proxmox import (
    build_proxmox_vm_status_rich_message,
    get_proxmox_vm_status_text,
)
from modules.proxmox.api import proxmox_manager
from modules.proxmox.handlers import vms as vms_mod
from modules.proxmox.keyboards import get_vm_control_keyboard
from modules.proxmox.monitor import muted_ram as muted_ram_mod
from modules.proxmox.monitor import resources as res_mod
from modules.proxmox.monitor.state import (
    lxc_alert_throttle,
    lxc_name_cache,
    lxc_state_cache,
    vm_type_cache,
)


def _extract_rich_callbacks(rich_msg: InputRichMessage) -> list[str]:
    cbs: list[str] = []
    for blk in rich_msg.blocks:
        if isinstance(blk, InputRichBlockButtons):
            for btn in blk.buttons:
                if btn.callback_data:
                    cbs.append(btn.callback_data)
    return cbs


def _extract_rich_table_texts(rich_msg: InputRichMessage) -> str:
    parts: list[str] = []
    for blk in rich_msg.blocks:
        if isinstance(blk, InputRichBlockTable):
            for row in blk.cells:
                for cell in row:
                    parts.append(str(cell.text))
    return "\n".join(parts)


def _flatten_kb_callbacks(kb: InlineKeyboardMarkup) -> list[str]:
    return [btn.callback_data for row in kb.inline_keyboard for btn in row if btn.callback_data]


@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    test_db = str(tmp_path / "ram_mute_test.db")
    monkeypatch.setattr(db_mod, "DB_FILE", test_db)
    db_mod._initialized_db_files.clear()
    db_mod.init_db()
    muted_ram_mod._muted_ram_cache.clear()
    muted_ram_mod._cache_initialized = False
    muted_ram_mod._cached_db_file = None
    yield test_db
    muted_ram_mod._muted_ram_cache.clear()
    muted_ram_mod._cache_initialized = False
    muted_ram_mod._cached_db_file = None


@pytest.fixture(autouse=True)
def _restore_lang_and_caches():
    orig_lang = translator.get_lang()
    orig_names = dict(lxc_name_cache)
    orig_states = dict(lxc_state_cache)
    orig_types = dict(vm_type_cache)
    orig_high = dict(res_mod.lxc_high_load_start)
    orig_throttle = dict(res_mod.lxc_alert_throttle)
    yield
    translator.set_lang(orig_lang)
    translator.clear_cache()
    lxc_name_cache.clear()
    lxc_name_cache.update(orig_names)
    lxc_state_cache.clear()
    lxc_state_cache.update(orig_states)
    vm_type_cache.clear()
    vm_type_cache.update(orig_types)
    res_mod.lxc_high_load_start.clear()
    res_mod.lxc_high_load_start.update(orig_high)
    res_mod.lxc_alert_throttle.clear()
    res_mod.lxc_alert_throttle.update(orig_throttle)


@pytest.mark.asyncio
async def test_muted_ram_db_and_multi_pve_isolation(isolated_db):
    hosts_json = json.dumps([
        {
            "id": "pve1",
            "name": "PVE-1",
            "host": "10.0.0.10:8006",
            "user": "root@pam",
            "token_id": "root@pam!Bot1",
            "token_secret": "sec1",
            "verify_ssl": False,
            "is_local": True,
        },
        {
            "id": "pve2",
            "name": "PVE-2",
            "host": "10.0.0.20:8006",
            "user": "root@pam",
            "token_id": "root@pam!Bot2",
            "token_secret": "sec2",
            "verify_ssl": False,
            "is_local": False,
        },
    ])

    with settings.override(proxmox_hosts_json=hosts_json):
        proxmox_manager.sync_clients()
        try:
            assert await muted_ram_mod.is_ram_warn_muted(100, host_id="pve1") is False
            assert await muted_ram_mod.is_ram_warn_muted(100, host_id="pve2") is False

            # Mute remote pve2:100 — local pve1:100 stays active
            assert await muted_ram_mod.set_ram_warn_muted(100, True, host_id="pve2") is True
            assert await muted_ram_mod.is_ram_warn_muted(100, host_id="pve2") is True
            assert await muted_ram_mod.is_ram_warn_muted(100, host_id="pve1") is False
            assert muted_ram_mod.is_ram_warn_muted_sync(100, host_id="pve2") is True
            assert muted_ram_mod.is_ram_warn_muted_sync(100, host_id="pve1") is False

            # Mute local pve1:100 (normalized to "local") and verify sync reload from SQLite
            assert await muted_ram_mod.set_ram_warn_muted(100, True, host_id="pve1") is True
            muted_ram_mod._muted_ram_cache.clear()
            muted_ram_mod._cache_initialized = False
            assert muted_ram_mod.is_ram_warn_muted_sync(100, host_id="local") is True
            assert muted_ram_mod.is_ram_warn_muted_sync(100, host_id="pve1") is True
            assert muted_ram_mod.is_ram_warn_muted_sync(100, host_id="pve2") is True

            # Unmute pve1:100 leaves pve2:100 muted
            assert await muted_ram_mod.set_ram_warn_muted(100, False, host_id="pve1") is True
            assert await muted_ram_mod.is_ram_warn_muted(100, host_id="pve1") is False
            assert await muted_ram_mod.is_ram_warn_muted(100, host_id="pve2") is True

            # Trusted VPN list in db.py stays independent
            await db_mod.add_trusted_vpn_vmid(100, host_id="pve2")
            assert await db_mod.get_trusted_vpn_vmids(host_id="pve2") == [100]
            await db_mod.remove_trusted_vpn_vmid(100, host_id="pve2")
        finally:
            proxmox_manager.sync_clients()


@pytest.mark.asyncio
async def test_poll_resources_attaches_mute_button_and_suppresses_muted_lxc(isolated_db, monkeypatch):
    translator.set_lang("ru")
    translator.clear_cache()

    fake_now = [1000.0]
    monkeypatch.setattr(res_mod.time, "time", lambda: fake_now[0])

    hosts_json = json.dumps([
        {
            "id": "pve1",
            "name": "PVE-1",
            "host": "10.0.0.10:8006",
            "user": "root@pam",
            "token_id": "root@pam!Bot1",
            "token_secret": "sec1",
            "verify_ssl": False,
            "is_local": True,
        },
        {
            "id": "pve2",
            "name": "PVE-2",
            "host": "10.0.0.20:8006",
            "user": "root@pam",
            "token_id": "root@pam!Bot2",
            "token_secret": "sec2",
            "verify_ssl": False,
            "is_local": False,
        },
    ])

    with settings.override(proxmox_hosts_json=hosts_json, monitor_lxc_ram=90, monitor_lxc_cpu=90, monitor_lxc_disk=90):
        proxmox_manager.sync_clients()
        try:
            c1 = proxmox_manager.get_client("pve1")
            c2 = proxmox_manager.get_client("pve2")
            c1.proxmox = MagicMock()
            c2.proxmox = MagicMock()
            c1.get_nodes = MagicMock(return_value=[{"node": "pve", "status": "online"}])
            c2.get_nodes = MagicMock(return_value=[{"node": "pve", "status": "online"}])
            c1.get_vms = MagicMock(return_value=[
                {"vmid": 101, "name": "redis-cache", "type": "lxc", "status": "running"},
                {"vmid": 102, "name": "web-app", "type": "lxc", "status": "running"},
            ])
            c2.get_vms = MagicMock(return_value=[
                {"vmid": 101, "name": "win-builder", "type": "qemu", "status": "running"},
            ])

            # LXC 101 has high RAM + high CPU; LXC 102 has high RAM; remote QEMU 101 has high RAM
            def _c1_status(_node, vmid, is_lxc=True):
                if int(vmid) == 101:
                    return {"cpu": 0.95, "mem": 950, "maxmem": 1000, "disk": 100, "maxdisk": 1000}
                return {"cpu": 0.10, "mem": 940, "maxmem": 1000, "disk": 100, "maxdisk": 1000}

            c1.get_vm_status = MagicMock(side_effect=_c1_status)
            c2.get_vm_status = MagicMock(
                return_value={"cpu": 0.10, "mem": 960, "maxmem": 1000, "disk": 0, "maxdisk": 0}
            )

            lxc_name_cache.clear()
            lxc_state_cache.clear()
            vm_type_cache.clear()
            res_mod.lxc_high_load_start.clear()
            res_mod.lxc_alert_throttle.clear()

            sent_alerts: list[tuple[str, InlineKeyboardMarkup | None]] = []

            async def _capture(msg, parse_mode=None, reply_markup=None):
                sent_alerts.append((msg, reply_markup))

            monkeypatch.setattr(res_mod, "send_alert_to_admins", _capture)

            # Poll 1 at t=1000s starts sustained window (no alerts yet)
            await res_mod.poll_proxmox_resources_once()
            assert sent_alerts == []

            # Poll 2 at t=1305s (> 5 min) fires: CPU(101), RAM(101), RAM(102), RAM(pve2:101)
            fake_now[0] = 1305.0
            await res_mod.poll_proxmox_resources_once()
            assert len(sent_alerts) == 4

            ram_alerts = [item for item in sent_alerts if "RAM" in item[0]]
            cpu_alerts = [item for item in sent_alerts if "CPU" in item[0]]
            assert len(ram_alerts) == 3
            assert len(cpu_alerts) == 1

            # CPU alert keeps only standard navigation buttons
            assert set(_flatten_kb_callbacks(cpu_alerts[0][1])) == {"proxmox_main", "status_check"}

            # Local LXC 101 RAM alert includes mute callback
            local_101_ram = [item for item in ram_alerts if "101 (`[PVE-1] redis-cache`)" in item[0]]
            assert len(local_101_ram) == 1
            local_101_cbs = _flatten_kb_callbacks(local_101_ram[0][1])
            assert "ramw:off:l:101" in local_101_cbs
            assert "proxmox_main" in local_101_cbs
            assert "status_check" in local_101_cbs

            # Remote QEMU 101 RAM alert encodes pve2@101 and 'q'
            remote_101_ram = [item for item in ram_alerts if "101 (`[PVE-2] win-builder`)" in item[0]]
            assert len(remote_101_ram) == 1
            assert "ramw:off:q:pve2@101" in _flatten_kb_callbacks(remote_101_ram[0][1])

            # Click "Disable RAM alerts" button on LXC 101 notification
            cb = MagicMock()
            cb.data = "ramw:off:l:101"
            cb.answer = AsyncMock()
            cb.message = MagicMock()
            cb.message.edit_reply_markup = AsyncMock()
            await vms_mod.process_ram_warn_alert_toggle(cb)

            cb.answer.assert_awaited_once()
            assert cb.answer.call_args.kwargs.get("show_alert") is True
            assert "101" in cb.answer.call_args.args[0]
            assert "redis-cache" in cb.answer.call_args.args[0]
            cb.message.edit_reply_markup.assert_awaited_once()
            updated_cbs = _flatten_kb_callbacks(cb.message.edit_reply_markup.call_args.kwargs["reply_markup"])
            assert "ramw:on:l:101" in updated_cbs
            assert "ramw:off:l:101" not in updated_cbs
            assert (101, "ram") not in res_mod.lxc_high_load_start
            assert (101, "ram") not in lxc_alert_throttle

            # Poll 3 at t=2000s (> 10 min throttle): LXC 101 RAM stays silent,
            # while LXC 101 CPU, LXC 102 RAM, and remote pve2:101 RAM still alert!
            sent_alerts.clear()
            fake_now[0] = 2000.0
            await res_mod.poll_proxmox_resources_once()
            assert len(sent_alerts) == 3
            assert not any("RAM" in msg and "redis-cache" in msg for msg, _ in sent_alerts)
            assert any("CPU" in msg and "redis-cache" in msg for msg, _ in sent_alerts)
            assert any("RAM" in msg and "web-app" in msg for msg, _ in sent_alerts)
            assert any("RAM" in msg and "win-builder" in msg for msg, _ in sent_alerts)

            # Re-enable LXC 101 RAM alerts from the alert button -> starts a fresh 5-min window
            cb.data = "ramw:on:l:101"
            cb.answer.reset_mock()
            cb.message.edit_reply_markup.reset_mock()
            await vms_mod.process_ram_warn_alert_toggle(cb)
            assert await muted_ram_mod.is_ram_warn_muted(101, host_id="pve1") is False
            re_cbs = _flatten_kb_callbacks(cb.message.edit_reply_markup.call_args.kwargs["reply_markup"])
            assert "ramw:off:l:101" in re_cbs

            # First poll after unmuting does not fire immediately (needs 5 min sustained)
            sent_alerts.clear()
            fake_now[0] = 2700.0
            await res_mod.poll_proxmox_resources_once()
            assert not any("RAM" in msg and "redis-cache" in msg for msg, _ in sent_alerts)

            # 305s later it fires again
            sent_alerts.clear()
            fake_now[0] = 3005.0
            await res_mod.poll_proxmox_resources_once()
            assert any("RAM" in msg and "redis-cache" in msg for msg, _ in sent_alerts)
        finally:
            proxmox_manager.sync_clients()


@pytest.mark.asyncio
async def test_proxmox_card_ram_warn_toggle_rich_and_fallback(isolated_db, monkeypatch):
    translator.set_lang("ru")
    translator.clear_cache()

    hosts_json = json.dumps([
        {
            "id": "pve1",
            "name": "PVE-1",
            "host": "10.0.0.10:8006",
            "user": "root@pam",
            "token_id": "root@pam!Bot1",
            "token_secret": "sec1",
            "verify_ssl": False,
            "is_local": True,
        }
    ])

    with settings.override(proxmox_hosts_json=hosts_json):
        proxmox_manager.sync_clients()
        try:
            c1 = proxmox_manager.get_client("pve1")
            c1.get_vm_status = MagicMock(return_value={
                "status": "running",
                "name": "db-lxc",
                "cpus": 2,
                "cpu": 0.1,
                "mem": 950 * 1024**2,
                "maxmem": 1000 * 1024**2,
                "uptime": 1200,
            })

            def _make_cb(data: str):
                cb = MagicMock()
                cb.data = data
                cb.message = MagicMock()
                cb.message.chat.id = 42
                cb.message.message_id = 77
                cb.message.edit_text = AsyncMock()
                cb.answer = AsyncMock()
                return cb

            mock_edit_rich = AsyncMock()
            with patch("modules.proxmox.handlers.vms.edit_rich_message", mock_edit_rich):
                # Open card initially (unmuted)
                await vms_mod.process_vm_select(_make_cb("vm_pve1:pve_105_lxc"))
                rich1 = mock_edit_rich.call_args.kwargs["text"]
                assert isinstance(rich1, InputRichMessage)
                assert "rwcard_pve1:pve_105_lxc" in _extract_rich_callbacks(rich1)
                assert "Отключены" not in _extract_rich_table_texts(rich1)

                # Toggle to muted via card button
                mock_edit_rich.reset_mock()
                cb_toggle = _make_cb("rwcard_pve1:pve_105_lxc")
                await vms_mod.process_vm_ram_warn_toggle(cb_toggle)
                assert await muted_ram_mod.is_ram_warn_muted(105, host_id="pve1") is True
                cb_toggle.answer.assert_awaited_once()
                rich2 = mock_edit_rich.call_args.kwargs["text"]
                assert "rwcard_pve1:pve_105_lxc" in _extract_rich_callbacks(rich2)
                assert "Отключены" in _extract_rich_table_texts(rich2)

                # Toggle back to enabled
                mock_edit_rich.reset_mock()
                await vms_mod.process_vm_ram_warn_toggle(_make_cb("rwcard_pve1:pve_105_lxc"))
                assert await muted_ram_mod.is_ram_warn_muted(105, host_id="pve1") is False

            # HTML fallback card & keyboard reflect muted state
            html_muted = get_proxmox_vm_status_text("105", "lxc", {"status": "running", "name": "db-lxc"}, ram_warn_muted=True)
            assert "Отключены" in html_muted
            kb_muted = get_vm_control_keyboard("pve1:pve", "105", "lxc", True, ram_warn_muted=True)
            assert "rwcard_pve1:pve_105_lxc" in _flatten_kb_callbacks(kb_muted)
            rich_vm = build_proxmox_vm_status_rich_message("pve1:pve", "pve", "105", "lxc", {"status": "running", "name": "db-lxc"}, wl_key="lxc_105", ram_warn_muted=True)
            assert "Отключены" in _extract_rich_table_texts(rich_vm)
        finally:
            proxmox_manager.sync_clients()


@pytest.mark.asyncio
async def test_ram_warn_invalid_callbacks_handled_safely(isolated_db):
    for bad_data in ("ramw:invalid", "ramw:off:x:101", "ramw:off:l:abc", "rwcard_bad", "rwcard_pve_abc_lxc", "rwcard_pve_101_bad"):
        cb = MagicMock()
        cb.data = bad_data
        cb.answer = AsyncMock()
        cb.message = MagicMock()
        if bad_data.startswith("ramw:"):
            await vms_mod.process_ram_warn_alert_toggle(cb)
        else:
            await vms_mod.process_vm_ram_warn_toggle(cb)
        cb.answer.assert_awaited_once()
        assert cb.answer.call_args.kwargs.get("show_alert") is True
