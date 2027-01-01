import pytest
from unittest.mock import AsyncMock, MagicMock
from core.db import add_trusted_vpn_vmid, remove_trusted_vpn_vmid, get_trusted_vpn_vmids
from modules.proxmox.monitor.traffic.parser import (
    is_vpn_vmid,
    classify_connection,
    init_trusted_vpn_vmids_cache,
    update_trusted_vpn_vmids_cache,
)

@pytest.mark.asyncio
async def test_trusted_vpn_vmid_db_and_cache():
    # Изначально очищаем
    await remove_trusted_vpn_vmid(110)
    await update_trusted_vpn_vmids_cache()
    assert not is_vpn_vmid(110)

    # Добавляем 110
    await add_trusted_vpn_vmid(110)
    await update_trusted_vpn_vmids_cache()
    assert is_vpn_vmid(110)
    vmids = await get_trusted_vpn_vmids()
    assert 110 in vmids

    # Удаляем 110
    await remove_trusted_vpn_vmid(110)
    await update_trusted_vpn_vmids_cache()
    assert not is_vpn_vmid(110)
    vmids = await get_trusted_vpn_vmids()
    assert 110 not in vmids

@pytest.mark.asyncio
async def test_trusted_lxc_traffic_classification():
    # 1. Когда 110 НЕ в доверенных:
    await remove_trusted_vpn_vmid(110)
    await update_trusted_vpn_vmids_cache()

    event_p2p = {
        'vmid': 110,
        'direction': 'OUT',
        'proto': 'TCP',
        'src': '192.168.1.110',
        'dst': '198.51.100.55',
        'spt': 41234,
        'dpt': 52777
    }
    risk, label, desc = classify_connection(event_p2p)
    # Для обычного контейнера нетипичный исходящий порт — WARNING
    assert risk == 'WARNING'
    assert 'Нетипичный исходящий порт' in label

    # 2. Добавляем 110 в доверенные узлы (VPN/P2P режим):
    await add_trusted_vpn_vmid(110)
    await update_trusted_vpn_vmids_cache()

    # Тот же P2P запрос на 52777 теперь классифицируется как безопасный INFO (нет алертов)
    risk_trusted, label_trusted, _ = classify_connection(event_p2p)
    assert risk_trusted == 'INFO'

    # 3. Но если из 110 пойдет запрос на sensitive порт (22 SSH):
    event_sensitive = {
        'vmid': 110,
        'direction': 'OUT',
        'proto': 'TCP',
        'src': '192.168.1.110',
        'dst': '198.51.100.55',
        'spt': 41234,
        'dpt': 22
    }
    risk_sensitive, label_sensitive, _ = classify_connection(event_sensitive)
    # Чувствительные порты по-прежнему строго защищены (CRITICAL)
    assert risk_sensitive == 'CRITICAL'
    assert 'sensitive' in label_sensitive.lower()

    # Очистка
    await remove_trusted_vpn_vmid(110)
    await update_trusted_vpn_vmids_cache()

@pytest.mark.asyncio
async def test_alert_callbacks():
    from handlers.whitelist import cb_trust_lxc, cb_untrust_lxc, cb_quick_block_ip, cb_copy_ip
    
    # Тест trust_lxc
    cb_mock = MagicMock()
    cb_mock.data = "trust_lxc:110"
    cb_mock.message = MagicMock()
    cb_mock.message.html_text = "Alert"
    cb_mock.message.text = "Alert"
    cb_mock.message.edit_text = AsyncMock()
    cb_mock.answer = AsyncMock()

    await cb_trust_lxc(cb_mock)
    assert is_vpn_vmid(110)
    cb_mock.answer.assert_called_once()
    assert "добавлен в доверенные" in cb_mock.answer.call_args[0][0]

    # Тест untrust_lxc
    cb_mock.data = "untrust_lxc:110"
    cb_mock.answer.reset_mock()
    await cb_untrust_lxc(cb_mock)
    assert not is_vpn_vmid(110)
    cb_mock.answer.assert_called_once()
    assert "удален из доверенных" in cb_mock.answer.call_args[0][0]

    # Тест copy:ip
    cb_mock.data = "copy:ip:198.51.100.55"
    cb_mock.answer.reset_mock()
    await cb_copy_ip(cb_mock)
    cb_mock.answer.assert_called_once_with("198.51.100.55", show_alert=True)


def test_find_kernel_log_path():
    from modules.proxmox.monitor.traffic.parser import find_kernel_log_path
    from unittest.mock import patch

    with patch("os.path.exists", side_effect=lambda p: p == "/var/log/syslog"):
        assert find_kernel_log_path() == "/var/log/syslog"

    with patch("os.path.exists", return_value=False):
        assert find_kernel_log_path() is None


def _build_random_host_ctx() -> dict:
    import json
    import random
    import uuid

    local_hid = f"node-{uuid.uuid4().hex[:6]}"
    remote_hid = f"peer-{uuid.uuid4().hex[:6]}"
    local_label = f"Node-{uuid.uuid4().hex[:4]}"
    remote_label = f"Peer-{uuid.uuid4().hex[:4]}"
    v_legacy, v_manual, v_panel, v_extra = random.sample(range(120, 950), 4)

    octets = random.sample(range(2, 240), 4)
    sub_a, sub_b = random.sample(range(10, 200), 2)
    local_ip = f"10.{sub_a}.1.{octets[0]}"
    remote_ip = f"10.{sub_b}.2.{octets[1]}"
    panel_ip = f"10.{sub_a}.3.{octets[2]}"
    dst_ip = f"203.0.113.{octets[3]}"

    api_port = random.randint(8000, 8999)
    panel_port = random.randint(2000, 9999)
    hosts_json = json.dumps(
        [
            {
                "id": local_hid,
                "name": local_label,
                "host": f"{local_ip}:{api_port}",
                "user": f"svc_{uuid.uuid4().hex[:4]}@pam",
                "token_id": f"bot_{uuid.uuid4().hex[:4]}",
                "token_secret": uuid.uuid4().hex,
                "verify_ssl": False,
                "is_local": True,
            },
            {
                "id": remote_hid,
                "name": remote_label,
                "host": f"{remote_ip}:{api_port}",
                "user": f"svc_{uuid.uuid4().hex[:4]}@pam",
                "token_id": f"bot_{uuid.uuid4().hex[:4]}",
                "token_secret": uuid.uuid4().hex,
                "verify_ssl": False,
                "is_local": False,
            },
        ]
    )
    return {
        "hosts_json": hosts_json,
        "local_hid": local_hid,
        "remote_hid": remote_hid,
        "local_label": local_label,
        "remote_label": remote_label,
        "v_legacy": v_legacy,
        "v_manual": v_manual,
        "v_panel": v_panel,
        "v_extra": v_extra,
        "panel_ip": panel_ip,
        "panel_port": panel_port,
        "dst_ip": dst_ip,
        "spt": random.randint(30000, 60000),
        "panel_name": f"panel-{uuid.uuid4().hex[:5]}",
        "svc_names": [f"svc-{uuid.uuid4().hex[:5]}" for _ in range(3)],
        "panel_token": uuid.uuid4().hex,
        "panel_secret": uuid.uuid4().hex,
    }


@pytest.fixture
def isolated_trusted_db(tmp_path, monkeypatch):
    from core import db as db_mod
    from core.messages.i18n import translator
    from modules.proxmox.monitor import trusted_vmids as trusted_mod

    test_db = str(tmp_path / "trusted_lxc_test.db")
    monkeypatch.setattr(db_mod, "DB_FILE", test_db)
    db_mod._initialized_db_files.clear()
    db_mod.init_db()

    trusted_mod._trusted_vpn_cache.clear()
    trusted_mod._cache_initialized = False
    trusted_mod._cached_db_file = None
    orig_lang = translator.get_lang()
    yield db_mod, trusted_mod
    trusted_mod._trusted_vpn_cache.clear()
    trusted_mod._cache_initialized = False
    trusted_mod._cached_db_file = None
    translator.set_lang(orig_lang)
    translator.clear_cache()


@pytest.mark.asyncio
@pytest.mark.parametrize("entry_kind", ["int", "str", "local_prefix", "host_prefix"])
async def test_untrust_local_lxc_with_custom_local_host_id_clears_legacy_entries(
    isolated_trusted_db, entry_kind
):
    from unittest.mock import patch
    from core.config import settings
    from core.messages.i18n import translator
    from core.spectre_client import spectre_manager
    from handlers.trusted_lxc import cb_untrust_lxc, cb_whitelist_trusted_vmids
    from modules.proxmox.api import proxmox_manager

    db_mod, trusted_mod = isolated_trusted_db
    translator.set_lang("ru")
    translator.clear_cache()
    ctx = _build_random_host_ctx()
    vmid = ctx["v_legacy"]
    local_hid = ctx["local_hid"]
    remote_hid = ctx["remote_hid"]
    legacy_entry = {
        "int": vmid,
        "str": str(vmid),
        "local_prefix": f"local:{vmid}",
        "host_prefix": f"{local_hid}:{vmid}",
    }[entry_kind]
    remote_entry = f"{remote_hid}:{vmid}"

    with settings.override(proxmox_hosts_json=ctx["hosts_json"]):
        proxmox_manager.sync_clients()
        try:
            # Legacy local entry + remote entry with the same VMID
            await db_mod.set_state("trusted_vpn_vmids", [legacy_entry, remote_entry])
            await trusted_mod.update_trusted_vpn_vmids_cache()

            assert trusted_mod.is_vpn_vmid(vmid, host_id=local_hid) is True
            assert trusted_mod.is_vpn_vmid(vmid, host_id="local") is True
            assert trusted_mod.is_vpn_vmid(vmid, host_id=remote_hid) is True

            # Open menu
            cb_menu = MagicMock()
            cb_menu.answer = AsyncMock()
            cb_menu.message = MagicMock()
            cb_menu.message.edit_text = AsyncMock()
            with spectre_manager.override_panels({}):
                await cb_whitelist_trusted_vmids(cb_menu)

            menu_text = cb_menu.message.edit_text.call_args.kwargs["text"]
            menu_kb = cb_menu.message.edit_text.call_args.kwargs["reply_markup"]
            menu_cbs = [btn.callback_data for row in menu_kb.inline_keyboard for btn in row]
            assert f"untrust_lxc:{vmid}" in menu_cbs
            assert f"untrust_lxc:{remote_hid}@{vmid}" in menu_cbs

            # Click "Remove LXC <vmid> from trusted" from the menu
            cb_untrust = MagicMock()
            cb_untrust.data = f"untrust_lxc:{vmid}"
            cb_untrust.answer = AsyncMock()
            cb_untrust.message = MagicMock()
            cb_untrust.message.text = menu_text
            cb_untrust.message.html_text = menu_text
            cb_untrust.message.edit_text = AsyncMock()

            with spectre_manager.override_panels({}), \
                 patch("modules.proxmox.monitor.firewall.ensure_vpn_container_rules_async", AsyncMock(return_value=True)) as mock_fw:
                await cb_untrust_lxc(cb_untrust)

            mock_fw.assert_awaited_once_with(host_id="local", target_vmid=vmid, remove=True)
            cb_untrust.answer.assert_awaited_once()
            assert "удален из доверенных" in cb_untrust.answer.call_args[0][0]

            # DB entry for local host removed, remote host preserved
            raw_state = await db_mod.get_state("trusted_vpn_vmids", [])
            assert raw_state == [remote_entry]
            assert trusted_mod.is_vpn_vmid(vmid, host_id=local_hid) is False
            assert trusted_mod.is_vpn_vmid(vmid, host_id="local") is False
            assert trusted_mod.is_vpn_vmid(vmid, host_id=remote_hid) is True

            # Redrawn menu no longer lists local LXC
            redrawn_kb = cb_untrust.message.edit_text.call_args.kwargs["reply_markup"]
            redrawn_cbs = [btn.callback_data for row in redrawn_kb.inline_keyboard for btn in row]
            assert f"untrust_lxc:{vmid}" not in redrawn_cbs
            assert f"untrust_lxc:{remote_hid}@{vmid}" in redrawn_cbs
        finally:
            proxmox_manager.sync_clients()


@pytest.mark.asyncio
async def test_trust_local_lxc_normalizes_host_id_and_excludes_from_add_menu(isolated_trusted_db):
    from unittest.mock import patch
    from core.config import settings
    from core.messages.i18n import translator
    from core.spectre_client import spectre_manager
    from handlers.trusted_lxc import (
        cb_add_trusted_vmid_select,
        cb_trust_lxc_menu,
        process_trusted_vmid_input,
    )
    from modules.proxmox.api import proxmox_manager

    db_mod, trusted_mod = isolated_trusted_db
    translator.set_lang("ru")
    translator.clear_cache()
    ctx = _build_random_host_ctx()
    local_hid = ctx["local_hid"]
    remote_hid = ctx["remote_hid"]
    v_legacy = ctx["v_legacy"]
    v_manual = ctx["v_manual"]
    v_extra = ctx["v_extra"]

    with settings.override(proxmox_hosts_json=ctx["hosts_json"]):
        proxmox_manager.sync_clients()
        try:
            # Start with legacy non-canonical "<local_hid>:<v_legacy>" in DB
            await db_mod.set_state("trusted_vpn_vmids", [f"{local_hid}:{v_legacy}"])
            await trusted_mod.update_trusted_vpn_vmids_cache()

            # Re-adding via menu normalizes to canonical int without duplicating
            cb_trust = MagicMock()
            cb_trust.data = f"trust_lxc_menu:{v_legacy}"
            cb_trust.answer = AsyncMock()
            cb_trust.message = MagicMock()
            cb_trust.message.edit_text = AsyncMock()

            with spectre_manager.override_panels({}), \
                 patch("modules.proxmox.monitor.firewall.ensure_vpn_container_rules_async", AsyncMock(return_value=True)), \
                 patch("core.outbox.outbox.drop_alerts_for_vmid", return_value=0):
                await cb_trust_lxc_menu(cb_trust)

            assert await db_mod.get_state("trusted_vpn_vmids", []) == [v_legacy]

            # Manual entry of "<local_hid>:<v_manual>" and "local:<v_manual>" also stores canonical int once
            for text_input in (f"{local_hid}:{v_manual}", f"local:{v_manual}", str(v_manual)):
                msg = MagicMock()
                msg.text = text_input
                msg.answer = AsyncMock()
                state = AsyncMock()
                with patch("modules.proxmox.monitor.firewall.ensure_vpn_container_rules_async", AsyncMock(return_value=True)), \
                     patch("core.outbox.outbox.drop_alerts_for_vmid", return_value=0):
                    await process_trusted_vmid_input(msg, state)

            assert await db_mod.get_state("trusted_vpn_vmids", []) == [v_legacy, v_manual]

            # Add-trusted selection list must exclude already-trusted local containers
            c_main = proxmox_manager.get_client(local_hid)
            c_router = proxmox_manager.get_client(remote_hid)
            c_main.proxmox = MagicMock()
            c_router.proxmox = MagicMock()
            c_main.get_all_lxcs = MagicMock(return_value=[
                {"vmid": v_legacy, "name": ctx["svc_names"][0], "status": "running"},
                {"vmid": v_extra, "name": ctx["svc_names"][1], "status": "running"},
            ])
            c_router.get_all_lxcs = MagicMock(return_value=[
                {"vmid": v_legacy, "name": ctx["svc_names"][2], "status": "running"},
            ])

            cb_add = MagicMock()
            cb_add.answer = AsyncMock()
            cb_add.message = MagicMock()
            cb_add.message.edit_text = AsyncMock()
            with spectre_manager.override_panels({}):
                await cb_add_trusted_vmid_select(cb_add)

            add_kb = cb_add.message.edit_text.call_args.kwargs["reply_markup"]
            add_cbs = [btn.callback_data for row in add_kb.inline_keyboard for btn in row]
            assert f"trust_lxc_menu:{v_legacy}" not in add_cbs
            assert f"trust_lxc_menu:{v_extra}" in add_cbs
            assert f"trust_lxc_menu:{remote_hid}@{v_legacy}" in add_cbs
        finally:
            proxmox_manager.sync_clients()


@pytest.mark.asyncio
async def test_untrust_db_failure_reports_error_and_skips_firewall(isolated_trusted_db):
    from unittest.mock import patch
    from core.config import settings
    from core.messages.i18n import translator
    from core.spectre_client import spectre_manager
    from handlers.trusted_lxc import cb_untrust_lxc
    from modules.proxmox.api import proxmox_manager

    _, trusted_mod = isolated_trusted_db
    translator.set_lang("ru")
    translator.clear_cache()
    ctx = _build_random_host_ctx()
    vmid = ctx["v_legacy"]

    with settings.override(proxmox_hosts_json=ctx["hosts_json"]):
        proxmox_manager.sync_clients()
        try:
            cb = MagicMock()
            cb.data = f"untrust_lxc:{vmid}"
            cb.answer = AsyncMock()
            cb.message = MagicMock()
            cb.message.text = "plain alert"
            cb.message.html_text = "plain alert"
            cb.message.edit_text = AsyncMock()

            with spectre_manager.override_panels({}), \
                 patch("handlers.trusted_lxc.remove_trusted_vpn_vmid", AsyncMock(return_value=False)), \
                 patch("modules.proxmox.monitor.firewall.ensure_vpn_container_rules_async", AsyncMock()) as mock_fw:
                await cb_untrust_lxc(cb)

            mock_fw.assert_not_awaited()
            cb.answer.assert_awaited_once()
            assert "Ошибка при удалении" in cb.answer.call_args[0][0]
            assert trusted_mod.is_vpn_vmid(vmid, host_id=ctx["local_hid"]) is False
        finally:
            proxmox_manager.sync_clients()


@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["ru", "en"])
async def test_spectre_panel_marked_system_trusted_without_remove_button(isolated_trusted_db, lang):
    from unittest.mock import patch
    from core.config import settings
    from core.messages.i18n import translator
    from core.spectre_client import SpectrePanelInstance, spectre_manager
    from handlers.trusted_lxc import cb_untrust_lxc, cb_whitelist_trusted_vmids
    from modules.proxmox.api import proxmox_manager

    db_mod, trusted_mod = isolated_trusted_db
    translator.set_lang(lang)
    translator.clear_cache()
    ctx = _build_random_host_ctx()
    v_manual = ctx["v_legacy"]
    v_panel = ctx["v_panel"]

    panel = SpectrePanelInstance(
        f"[{ctx['local_label']}] LXC {v_panel} ({ctx['panel_name']})",
        f"https://{ctx['panel_ip']}:{ctx['panel_port']}",
        ctx["panel_token"],
        ctx["panel_secret"],
        "lxc",
        str(v_panel),
        pve_host_id=ctx["local_hid"],
    )

    with settings.override(proxmox_hosts_json=ctx["hosts_json"]):
        proxmox_manager.sync_clients()
        try:
            await db_mod.set_state("trusted_vpn_vmids", [v_manual])
            await trusted_mod.update_trusted_vpn_vmids_cache()

            cb_menu = MagicMock()
            cb_menu.answer = AsyncMock()
            cb_menu.message = MagicMock()
            cb_menu.message.edit_text = AsyncMock()

            with spectre_manager.override_panels({f"lxc_{v_panel}": panel}):
                await cb_whitelist_trusted_vmids(cb_menu)

            text = cb_menu.message.edit_text.call_args.kwargs["text"]
            kb = cb_menu.message.edit_text.call_args.kwargs["reply_markup"]
            cbs = [btn.callback_data for row in kb.inline_keyboard for btn in row]

            assert f"untrust_lxc:{v_manual}" in cbs
            assert f"untrust_lxc:{v_panel}" not in cbs
            assert f"LXC {v_panel}" in text
            if lang == "ru":
                assert "системно-доверенный" in text
                assert "нельзя убрать из доверенных" in text
            else:
                assert "system-trusted" in text
                assert "cannot be removed" in text

            # Stale untrust_lxc callback for active Spectre panel is blocked safely
            cb_stale = MagicMock()
            cb_stale.data = f"untrust_lxc:{v_panel}"
            cb_stale.answer = AsyncMock()
            cb_stale.message = MagicMock()
            cb_stale.message.text = text
            cb_stale.message.html_text = text
            cb_stale.message.edit_text = AsyncMock()

            with spectre_manager.override_panels({f"lxc_{v_panel}": panel}), \
                 patch("modules.proxmox.monitor.firewall.ensure_vpn_container_rules_async", AsyncMock()) as mock_fw:
                await cb_untrust_lxc(cb_stale)

            mock_fw.assert_not_awaited()
            cb_stale.answer.assert_awaited_once()
            assert cb_stale.answer.call_args.kwargs.get("show_alert") is True
            assert "Sentinel" in cb_stale.answer.call_args[0][0]
            refreshed_cbs = [
                btn.callback_data
                for row in cb_stale.message.edit_text.call_args.kwargs["reply_markup"].inline_keyboard
                for btn in row
            ]
            assert f"untrust_lxc:{v_panel}" not in refreshed_cbs
        finally:
            proxmox_manager.sync_clients()


@pytest.mark.asyncio
async def test_traffic_alert_omits_untrust_button_for_spectre_panel(isolated_trusted_db, monkeypatch):
    from unittest.mock import patch
    from core import db as db_mod
    from core.config import settings
    from core.spectre_client import SpectrePanelInstance, spectre_manager
    from modules.proxmox.api import proxmox_manager
    from modules.proxmox.monitor.state import lxc_alert_throttle, lxc_name_cache, lxc_traffic_history
    from modules.proxmox.monitor.traffic import watcher

    _, trusted_mod = isolated_trusted_db
    ctx = _build_random_host_ctx()
    v_panel = ctx["v_panel"]
    local_hid = ctx["local_hid"]

    panel = SpectrePanelInstance(
        f"[{ctx['local_label']}] LXC {v_panel} ({ctx['panel_name']})",
        f"https://{ctx['panel_ip']}:{ctx['panel_port']}",
        ctx["panel_token"],
        ctx["panel_secret"],
        "lxc",
        str(v_panel),
        pve_host_id=local_hid,
    )

    sent = []

    async def fake_send(msg, parse_mode=None, reply_markup=None):
        sent.append(reply_markup)

    monkeypatch.setattr(watcher, "send_alert_to_admins", fake_send)
    monkeypatch.setattr(
        watcher,
        "parse_iptables_line",
        lambda line, host_id="local": {
            "vmid": v_panel,
            "direction": "OUT",
            "proto": "TCP",
            "src": ctx["panel_ip"],
            "spt": ctx["spt"],
            "dst": ctx["dst_ip"],
            "dpt": 22,
        },
    )
    monkeypatch.setattr(watcher, "classify_connection", lambda ev, host_id="local": ("CRITICAL", "Sensitive", "Test"))
    monkeypatch.setattr(watcher, "find_real_vpn_client_ip", lambda *a, **kw: None)
    monkeypatch.setattr(watcher, "find_xray_client_email", AsyncMock(return_value=(None, None)))
    monkeypatch.setattr(watcher, "get_and_kill_local_or_lxc_process", AsyncMock(return_value=(None, None)))
    monkeypatch.setattr(db_mod, "is_whitelisted", AsyncMock(return_value=False))
    monkeypatch.setattr(db_mod, "log_ips_incident", AsyncMock())

    with settings.override(proxmox_hosts_json=ctx["hosts_json"]):
        proxmox_manager.sync_clients()
        lxc_alert_throttle.clear()
        lxc_traffic_history.clear()
        lxc_name_cache[v_panel] = ctx["panel_name"]
        try:
            with spectre_manager.override_panels({f"lxc_{v_panel}": panel}), \
                 patch("modules.proxmox.monitor.utils.get_geoip_info", AsyncMock(return_value=None)):
                assert trusted_mod.is_vpn_vmid(v_panel, host_id=local_hid) is True
                await watcher.handle_traffic_log_line("dummy", host_id=local_hid)

            assert len(sent) == 1
            cbs = [btn.callback_data for row in sent[0].inline_keyboard for btn in row if btn.callback_data]
            assert f"untrust_lxc:{v_panel}" not in cbs
            assert f"trust_lxc:{v_panel}" not in cbs
        finally:
            lxc_name_cache.pop(v_panel, None)
            lxc_alert_throttle.clear()
            lxc_traffic_history.clear()
            proxmox_manager.sync_clients()
