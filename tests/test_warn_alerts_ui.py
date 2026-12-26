import types
from unittest.mock import AsyncMock, MagicMock

import pytest

from core import rich as rich_mod
from core.config import settings
from core.messages.proxmox import get_proxmox_host_reboot_confirm_text
from core.messages.resources import get_resource_text, get_vps_cpu_alert
from core.messages.router import get_router_autoblock_alert, get_router_port_alert
from core.messages.traffic import (
    get_ips_process_warning_alert,
    get_ips_sensitive_access_alert,
    get_local_storm_alert,
    get_local_traffic_alert,
    get_traffic_text,
)
from core.outbox import _rich_message_to_plain_text


def _flatten_buttons(kb):
    return [btn for row in kb.inline_keyboard for btn in row]


def test_build_rich_message_blockquote_markdown_and_footer():
    src = (
        "<h3>⚠️ Warning Title</h3>\n"
        "<blockquote>HTML quote line 1\nHTML quote line 2</blockquote>\n"
        "> Markdown quote line 1\n"
        "> Markdown quote line 2\n"
        "*Sentinel Monitoring System*"
    )
    rich_msg = rich_mod.build_rich_message(src)
    if not rich_mod.HAS_RICH_API or rich_msg is None:
        pytest.skip("InputRichMessage not available in installed aiogram")

    block_types = [type(b).__name__ for b in rich_msg.blocks]
    if rich_mod.InputRichBlockBlockQuotation is not None:
        assert block_types.count("InputRichBlockBlockQuotation") == 2
    if rich_mod.InputRichBlockFooter is not None:
        assert "InputRichBlockFooter" in block_types

    plain = _rich_message_to_plain_text(rich_msg)
    assert "HTML quote line 1" in plain
    assert "Markdown quote line 2" in plain
    assert "Sentinel Monitoring System" in plain


def test_build_copy_inline_button_native_and_fallback(monkeypatch):
    btn_native = rich_mod.build_copy_inline_button(
        "📋 Copy IP",
        "198.51.100.42",
        fallback_callback="copy:ip:198.51.100.42",
    )
    if rich_mod.CopyTextButton is not None:
        assert btn_native.copy_text is not None
        assert btn_native.copy_text.text == "198.51.100.42"
    else:
        assert btn_native.callback_data == "copy:ip:198.51.100.42"

    monkeypatch.setattr(rich_mod, "CopyTextButton", None)
    btn_fb = rich_mod.build_copy_inline_button(
        "📋 Copy IP",
        "198.51.100.42",
        fallback_callback="copy:ip:198.51.100.42",
    )
    assert btn_fb.callback_data == "copy:ip:198.51.100.42"


@pytest.mark.parametrize("lang", ["ru", "en"])
def test_warn_locale_templates_ru_and_en(lang, monkeypatch):
    monkeypatch.setattr(settings, "bot_language", lang)
    storm = get_local_storm_alert(101, "vpn-node")
    assert "<blockquote>" in storm
    assert "*Sentinel" in storm
    assert "\n---\n\n###" not in storm

    proc_warn = get_ips_process_warning_alert(
        "198.51.100.50",
        None,
        "TCP",
        "10.0.0.2",
        54321,
        "8.8.8.8",
        443,
        "12:00:00",
    )
    assert get_traffic_text("proc_unknown") in proc_warn
    assert "<blockquote>" in proc_warn
    assert "*Sentinel" in proc_warn

    local_traffic = get_local_traffic_alert(
        "⚠️ Suspicious Traffic",
        "Description line 1",
        101,
        "vpn-node",
        "SSH Probe",
        "TCP",
        "OUT",
        "10.0.0.2",
        54321,
        "198.51.100.88",
        22,
        None,
        None,
        [],
        "12:00:00",
    )
    assert "<blockquote>Description line 1</blockquote>" in local_traffic
    assert "*Sentinel" in local_traffic

    assert "<blockquote>" in get_ips_sensitive_access_alert(
        "198.51.100.50", "TCP", "198.51.100.88", 40000, "10.0.0.1", 22, "12:00:00"
    )
    assert "<blockquote>" in get_router_autoblock_alert(
        "192.168.1.50", "1.1.1.1", 22, "TCP", "12:00:00"
    )
    assert "<blockquote>" in get_router_port_alert(
        "IPTables", "TCP", "192.168.1.50", 40000, "1.1.1.1", 22, "12:00:00"
    )
    assert "<blockquote>" in get_vps_cpu_alert("198.51.100.50", 95.0)
    assert "<blockquote>" in get_proxmox_host_reboot_confirm_text("pve1")

    for key in ("proc_unknown", "btn_open_bans", "btn_open_whitelist", "btn_open_lxc_wl", "btn_open_status"):
        assert get_traffic_text(key)
    for key in ("btn_open_proxmox", "btn_open_status"):
        assert get_resource_text(key)


@pytest.mark.asyncio
async def test_build_ssh_alert_keyboard_and_auth_handlers(monkeypatch):
    from modules.proxmox.monitor import auth as local_auth
    from modules.proxmox.monitor.remote import auth as remote_auth
    from modules.proxmox.monitor.utils import build_ssh_alert_keyboard

    kb = build_ssh_alert_keyboard(
        "local",
        4321,
        ip="198.51.100.90",
        fingerprint="SHA256:abcd",
    )
    btns = _flatten_buttons(kb)
    cb_map = {b.callback_data: b for b in btns if b.callback_data}
    assert "termssh:local:4321" in cb_map
    assert "bankey:local:4321" in cb_map
    if "style" in type(btns[0]).model_fields:
        assert cb_map["termssh:local:4321"].style == "danger"
        assert cb_map["bankey:local:4321"].style == "danger"

    cache_store = {}

    async def fake_get_state(key, default=None):
        return dict(cache_store.get(key, default or {}))

    async def fake_set_state(key, val):
        cache_store[key] = dict(val)

    import core.db as db_mod
    monkeypatch.setattr(db_mod, "get_state", fake_get_state)
    monkeypatch.setattr(db_mod, "set_state", fake_set_state)

    sent = []

    async def fake_send(msg, parse_mode=None, reply_markup=None):
        sent.append((msg, parse_mode, reply_markup))

    # Test local auth handler
    import modules.proxmox.monitor.auth_parser as auth_parser_mod
    monkeypatch.setattr(
        auth_parser_mod,
        "parse_auth_line",
        AsyncMock(
            return_value=(
                {
                    "type": "SUCCESS",
                    "pid": 7777,
                    "ip": "198.51.100.77",
                    "user": "root",
                    "fingerprint": "SHA256:testkey",
                },
                "SSH Login Alert",
            )
        ),
    )
    monkeypatch.setattr(local_auth, "send_alert_to_admins", fake_send)
    local_auth.lxc_name_cache["local:101"] = "web-lxc"

    await local_auth.handle_auth_log_line("dummy ssh line", 101, host_id="local")
    assert len(sent) == 1
    assert "lxc_101:7777" in cache_store["ssh_key_cache"]
    local_cbs = [b.callback_data for b in _flatten_buttons(sent[0][2]) if b.callback_data]
    assert "termssh:lxc_101:7777" in local_cbs
    assert "bankey:lxc_101:7777" in local_cbs

    # Test remote auth handler
    sent.clear()
    import core.sentinel_core_bridge as bridge_mod
    import modules.proxmox.monitor.utils as mon_utils

    monkeypatch.setattr(
        bridge_mod,
        "parse_auth_line",
        lambda line: {
            "type": "SSH_LOGIN",
            "user": "root",
            "source_ip": "198.51.100.88",
            "port": 55555,
            "auth_method": "publickey",
            "pid": 8888,
            "key_fingerprint": "SHA256:remotekey",
        },
    )
    monkeypatch.setitem(
        remote_auth.remote_key_caches,
        "198.51.100.50",
        {"SHA256:remotekey": "admin"},
    )
    monkeypatch.setattr(remote_auth, "get_bot_public_ip", AsyncMock(return_value="203.0.113.10"))
    monkeypatch.setattr(remote_auth, "get_active_ssh_ports_for_vps", lambda ip: set())
    monkeypatch.setattr(remote_auth, "send_alert_to_admins", fake_send)
    monkeypatch.setattr(mon_utils, "get_geoip_info", AsyncMock(return_value="Testland"))

    await remote_auth.handle_remote_ssh_auth_line("dummy remote line", server={"ip": "198.51.100.50"})
    assert len(sent) == 1
    assert "198.51.100.50:8888" in cache_store["ssh_key_cache"]
    remote_cbs = [b.callback_data for b in _flatten_buttons(sent[0][2]) if b.callback_data]
    assert "termssh:198.51.100.50:8888" in remote_cbs
    assert "bankey:198.51.100.50:8888" in remote_cbs


def test_router_warn_keyboards():
    from modules.router.monitor.router_handlers import _build_router_alert_keyboard

    kb_blocked = _build_router_alert_keyboard("192.168.1.40", 8006, "TCP", blocked=True)
    btns_blocked = _flatten_buttons(kb_blocked)
    cb_blocked = {b.callback_data: b for b in btns_blocked if b.callback_data}
    assert "router_unblock:192.168.1.40" in cb_blocked
    assert "r_al_alert:192.168.1.40:8006:tcp" in cb_blocked
    assert "r_al_alert:192.168.1.40:0:all" in cb_blocked
    if "style" in type(btns_blocked[0]).model_fields:
        assert cb_blocked["router_unblock:192.168.1.40"].style == "success"
        assert cb_blocked["r_al_alert:192.168.1.40:8006:tcp"].style == "primary"
        assert cb_blocked["r_al_alert:192.168.1.40:0:all"].style == "primary"

    kb_warn = _build_router_alert_keyboard("192.168.1.40", 8006, "TCP", blocked=False)
    btns_warn = _flatten_buttons(kb_warn)
    cb_warn = {b.callback_data: b for b in btns_warn if b.callback_data}
    assert "router_block:192.168.1.40" in cb_warn
    assert "r_bl_alert:192.168.1.40:8006:tcp" in cb_warn
    assert "r_al_alert:192.168.1.40:8006:tcp" in cb_warn
    assert "r_al_alert:192.168.1.40:0:all" in cb_warn
    if "style" in type(btns_warn[0]).model_fields:
        assert cb_warn["router_block:192.168.1.40"].style == "danger"
        assert cb_warn["r_bl_alert:192.168.1.40:8006:tcp"].style == "danger"
        assert cb_warn["r_al_alert:192.168.1.40:8006:tcp"].style == "success"
        assert cb_warn["r_al_alert:192.168.1.40:0:all"].style == "primary"


@pytest.mark.asyncio
async def test_resource_warn_keyboards_and_utils_forward():
    from modules.proxmox.monitor.resources import _build_resource_alert_keyboard
    from modules.proxmox.monitor.remote.resources import _build_vps_resource_alert_keyboard
    from modules.proxmox.monitor.utils import handle_sustained_resource_alert, handle_throttled_resource_alert

    res_kb = _build_resource_alert_keyboard()
    res_btns = {b.callback_data: b for b in _flatten_buttons(res_kb)}
    assert set(res_btns) == {"proxmox_main", "status_check"}
    if "style" in type(next(iter(res_btns.values()))).model_fields:
        assert res_btns["proxmox_main"].style == "primary"

    vps_kb = _build_vps_resource_alert_keyboard()
    vps_btns = {b.callback_data: b for b in _flatten_buttons(vps_kb)}
    assert set(vps_btns) == {"status_check"}
    if "style" in type(next(iter(vps_btns.values()))).model_fields:
        assert vps_btns["status_check"].style == "primary"

    sent_sustained = []
    sent_throttled = []

    async def cap_sustained(msg, parse_mode=None, reply_markup=None):
        sent_sustained.append((msg, reply_markup))

    async def cap_throttled(msg, parse_mode=None, reply_markup=None):
        sent_throttled.append((msg, reply_markup))

    high_load_start = {}
    throttle_map = {}
    await handle_sustained_resource_alert(
        True, ("local:100", "cpu"), 1000.0, high_load_start, throttle_map,
        lambda: "CPU Alert", sustained_seconds=10, send_fn=cap_sustained, reply_markup=res_kb,
    )
    assert sent_sustained == []
    await handle_sustained_resource_alert(
        True, ("local:100", "cpu"), 1015.0, high_load_start, throttle_map,
        lambda: "CPU Alert", sustained_seconds=10, send_fn=cap_sustained, reply_markup=res_kb,
    )
    assert len(sent_sustained) == 1
    assert sent_sustained[0][1] is res_kb

    await handle_throttled_resource_alert(
        True, ("198.51.100.50", "disk"), 2000.0, {}, lambda: "Disk Alert",
        send_fn=cap_throttled, reply_markup=vps_kb,
    )
    assert len(sent_throttled) == 1
    assert sent_throttled[0][1] is vps_kb


@pytest.mark.asyncio
async def test_host_reboot_confirm_keyboard(monkeypatch):
    from modules.proxmox.handlers import vms as vms_mod

    monkeypatch.setattr(
        vms_mod.proxmox_manager,
        "parse_node_ref",
        lambda ref: (types.SimpleNamespace(display_name="pve1"), "pve1"),
    )
    monkeypatch.setattr(vms_mod.proxmox_manager, "has_multiple_hosts", lambda: False)
    monkeypatch.setattr(vms_mod, "safe_callback_answer", AsyncMock())

    cb = MagicMock()
    cb.data = "cmd_reboot_host_confirm_local:pve1"
    cb.message = MagicMock()
    cb.message.edit_text = AsyncMock()

    await vms_mod.process_host_reboot_confirm(cb)
    cb.message.edit_text.assert_awaited_once()
    kb = cb.message.edit_text.call_args.kwargs["reply_markup"]
    btns = {b.callback_data: b for b in _flatten_buttons(kb)}
    assert "cmd_reboot_host_exec_local:pve1" in btns
    assert "vm_local:pve1_0_host" in btns
    if "style" in type(btns["cmd_reboot_host_exec_local:pve1"]).model_fields:
        assert btns["cmd_reboot_host_exec_local:pve1"].style == "danger"


@pytest.mark.asyncio
async def test_watcher_storm_and_traffic_warn_keyboards(monkeypatch):
    import time
    import core.ansible_inventory as inv_mod
    import core.db as db_mod
    import core.spectre_client as sc_mod
    from modules.proxmox.api import proxmox_manager
    from modules.proxmox.monitor.traffic import watcher

    sent = []

    async def fake_send(msg, parse_mode=None, reply_markup=None):
        sent.append((msg, parse_mode, reply_markup))

    monkeypatch.setattr(watcher, "send_alert_to_admins", fake_send)
    monkeypatch.setattr(
        watcher,
        "parse_iptables_line",
        lambda line, host_id="local": {
            "vmid": 105,
            "direction": "OUT",
            "proto": "TCP",
            "src": "10.0.0.105",
            "spt": 40001,
            "dst": "198.51.100.88",
            "dpt": 8443,
        },
    )
    monkeypatch.setattr(watcher, "is_vpn_vmid", lambda vmid, host_id="local": False)
    monkeypatch.setattr(
        watcher,
        "classify_connection",
        lambda event, host_id="local": ("WARNING", "Suspicious Port", "Unusual outbound port"),
    )
    monkeypatch.setattr(watcher, "is_unusual_port_label", lambda label: False)
    monkeypatch.setattr(watcher, "get_geoip_info", AsyncMock(return_value="NL"), raising=False)
    monkeypatch.setattr(
        watcher,
        "find_real_vpn_client_ip",
        AsyncMock(return_value=None),
        raising=False,
    )
    monkeypatch.setattr(
        watcher,
        "find_real_vpn_client_ip_for_host",
        AsyncMock(return_value=None),
        raising=False,
    )
    monkeypatch.setattr(
        watcher,
        "find_xray_client_email",
        AsyncMock(return_value=(None, None)),
        raising=False,
    )
    monkeypatch.setattr(db_mod, "is_whitelisted", AsyncMock(return_value=False))
    monkeypatch.setattr(db_mod, "log_ips_incident", AsyncMock())
    monkeypatch.setattr(inv_mod, "get_ansible_inventory_ips", lambda *a, **kw: set())
    monkeypatch.setattr(
        watcher,
        "get_and_kill_local_or_lxc_process",
        AsyncMock(return_value=(None, None)),
    )
    monkeypatch.setattr(
        sc_mod,
        "spectre_manager",
        types.SimpleNamespace(
            get_panel_by_vmid=lambda *a, **kw: None,
            disable_client_everywhere=AsyncMock(return_value=[]),
        ),
    )
    import modules.proxmox.monitor.utils as mon_utils
    monkeypatch.setattr(mon_utils, "get_geoip_info", AsyncMock(return_value="NL"))

    s_key = proxmox_manager.state_key("local", 105)
    lxc_ref = proxmox_manager.lxc_node_key("local", 105)
    block_scope = "ip" if proxmox_manager.is_local_host("local") else proxmox_manager.storage_host_key("local")
    trust_ref = proxmox_manager.trusted_cb_ref("local", 105)

    watcher.lxc_name_cache[s_key] = "app-lxc"
    watcher.lxc_alert_throttle.clear()

    # 1. Normal OUT WARN traffic alert
    await watcher.handle_traffic_log_line("dummy_line", host_id="local")
    assert len(sent) == 1
    traffic_btns = _flatten_buttons(sent[0][2])
    cb_map = {b.callback_data: b for b in traffic_btns if b.callback_data}
    assert f"qwl:{lxc_ref}:ip:198.51.100.88" in cb_map
    assert f"qblock:{block_scope}:198.51.100.88" in cb_map
    assert f"trust_lxc:{trust_ref}" in cb_map
    if "style" in type(traffic_btns[0]).model_fields:
        assert cb_map[f"qwl:{lxc_ref}:ip:198.51.100.88"].style == "success"
        assert cb_map[f"qblock:{block_scope}:198.51.100.88"].style == "danger"
        assert cb_map[f"trust_lxc:{trust_ref}"].style == "primary"

    # 2. Storm warning alert (4th unusual outbound event within 30s)
    sent.clear()
    watcher.lxc_alert_throttle.clear()
    watcher.lxc_traffic_history.clear()
    watcher.lxc_alert_throttle[(s_key, "outbound_unusual_storm")] = [3, time.time()]
    monkeypatch.setattr(watcher, "is_unusual_port_label", lambda label: True)
    monkeypatch.setattr(
        watcher,
        "parse_iptables_line",
        lambda line, host_id="local": {
            "vmid": 105,
            "direction": "OUT",
            "proto": "TCP",
            "src": "10.0.0.105",
            "spt": 40002,
            "dst": "198.51.100.89",
            "dpt": 8444,
        },
    )
    await watcher.handle_traffic_log_line("dummy_line_2", host_id="local")
    assert len(sent) >= 1
    storm_kb = sent[0][2]
    storm_btns = {b.callback_data: b for b in _flatten_buttons(storm_kb) if b.callback_data}
    assert f"trust_lxc:{trust_ref}" in storm_btns
    assert f"wl_view:{lxc_ref}" in storm_btns
    if "style" in type(storm_btns[f"trust_lxc:{trust_ref}"]).model_fields:
        assert storm_btns[f"trust_lxc:{trust_ref}"].style == "primary"


@pytest.mark.asyncio
async def test_remote_traffic_process_warning_keyboard(monkeypatch):
    import core.db as db_mod
    import core.spectre_client as sc_mod
    from modules.proxmox.monitor.remote import traffic as remote_traffic

    sent = []

    async def fake_send(msg, parse_mode=None, reply_markup=None):
        sent.append((msg, parse_mode, reply_markup))

    monkeypatch.setattr(remote_traffic, "send_alert_to_admins", fake_send)
    monkeypatch.setattr(
        remote_traffic,
        "parse_remote_iptables_line",
        lambda line: {
            "direction": "OUT",
            "proto": "TCP",
            "src": "198.51.100.50",
            "spt": 51111,
            "dst": "203.0.113.77",
            "dpt": 22,
        },
    )
    monkeypatch.setattr(type(settings), "is_sensitive_lxc_port", lambda self, port: True)
    monkeypatch.setattr(remote_traffic, "is_whitelisted", AsyncMock(return_value=False))
    monkeypatch.setattr(db_mod, "log_ips_incident", AsyncMock())
    monkeypatch.setattr(
        remote_traffic,
        "get_and_kill_remote_process",
        AsyncMock(return_value=(None, None)),
    )

    fake_manager = types.SimpleNamespace(
        get_panel=lambda name: None,
        get_lxc_panels=lambda: [],
        find_client_by_connection=AsyncMock(return_value=None),
    )
    monkeypatch.setattr(sc_mod, "spectre_manager", fake_manager)

    remote_traffic.recent_remote_traffic_alerts.clear()
    await remote_traffic.handle_remote_traffic_line("dummy", server={"ip": "198.51.100.50"})

    assert len(sent) == 1
    kb = sent[0][2]
    assert kb is not None
    btns = _flatten_buttons(kb)
    cb_map = {b.callback_data: b for b in btns if b.callback_data}
    assert "qwl:global:ip:203.0.113.77" in cb_map
    assert "ban_center_main" in cb_map
    assert "status_check" in cb_map
    if "style" in type(btns[0]).model_fields:
        assert cb_map["qwl:global:ip:203.0.113.77"].style == "success"
