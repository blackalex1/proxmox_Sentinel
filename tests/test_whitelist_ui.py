import copy
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardMarkup,
    InputRichBlockButtons,
    InputRichBlockFooter,
    InputRichBlockSectionHeading,
    InputRichBlockTable,
    InputRichMessage,
    RichTextButton,
)

from core import rich as rich_mod
from core.config import settings
from core.messages.i18n import translator
from core.messages.whitelist import (
    build_whitelist_all_fallback_keyboard,
    build_whitelist_all_rich_message,
    build_whitelist_main_rich_message,
    make_whitelist_rule_token,
)
from core.spectre_client import SpectrePanelInstance, spectre_manager
from handlers.whitelist import (
    _clean_unit_display_name,
    _collect_whitelist_nodes,
    cb_whitelist_all_delete,
    cb_whitelist_all_page,
    cb_whitelist_all_undo,
    cb_whitelist_list_tab,
    cb_whitelist_main,
    cb_whitelist_view_all,
    cmd_whitelist,
    get_node_label,
    get_node_selection_keyboard,
)
from modules.proxmox.api import proxmox_manager


@pytest.fixture(autouse=True)
def _restore_locale_and_emoji():
    orig_lang = translator.get_lang()
    orig_emoji = rich_mod._runtime_custom_emoji_enabled
    yield
    translator.set_lang(orig_lang)
    translator.clear_cache()
    rich_mod._runtime_custom_emoji_enabled = orig_emoji


def _extract_callbacks(rich_msg: InputRichMessage) -> list[str]:
    cbs: list[str] = []
    for blk in rich_msg.blocks:
        if isinstance(blk, InputRichBlockTable):
            for row in blk.cells:
                for cell in row:
                    nodes = cell.text if isinstance(cell.text, list) else [cell.text]
                    for node in nodes:
                        if isinstance(node, RichTextButton) and node.button.callback_data:
                            cbs.append(node.button.callback_data)
        elif isinstance(blk, InputRichBlockButtons):
            for btn in blk.buttons:
                if btn.callback_data:
                    cbs.append(btn.callback_data)
    return cbs


def test_clean_unit_display_name_deduplicates_spectre_panel_label():
    assert _clean_unit_display_name("[PVE-Main] LXC 104 (Panel)", 104) == "[PVE-Main] Panel"
    assert _clean_unit_display_name("LXC 102 (sentinel-panel)", 102) == "sentinel-panel"
    assert _clean_unit_display_name("[PVE-Main] trinity", 101) == "[PVE-Main] trinity"


def test_whitelist_main_rich_dashboard_tabs_and_pagination():
    translator.set_lang("ru")
    translator.clear_cache()

    nodes = [
        {"key": "global", "group": "system", "kind": "global", "label": "🌍 Глобально", "table_label": "🌍 Глобально", "ip_count": 2, "proc_count": 0, "rules_count": 2},
        {"key": "router", "group": "system", "kind": "router", "label": "🔌 Роутер", "table_label": "🔌 Роутер", "ip_count": 0, "proc_count": 0, "rules_count": 0},
    ]
    for i in range(100, 110):
        rules = 1 if i in (101, 104, 107) else 0
        nodes.append({
            "key": f"lxc_{i}",
            "group": "workload",
            "kind": "lxc",
            "label": f"📦 LXC {i}",
            "table_label": f"🟢 📦 {i} · svc{i}",
            "ip_count": rules,
            "proc_count": 0,
            "rules_count": rules,
        })

    # tab=all has 2 compact tables (system + page 0 of 6 workloads) and pagination
    msg_all = build_whitelist_main_rich_message(nodes, tab="all", page=0, trusted_count=2)
    assert isinstance(msg_all, InputRichMessage)
    assert isinstance(msg_all.blocks[1], InputRichBlockSectionHeading)
    tables = [b for b in msg_all.blocks if isinstance(b, InputRichBlockTable)]
    assert len(tables) == 2
    assert all(t.is_compact is True for t in tables)
    assert len(tables[0].cells) == 3  # header + 2 system nodes
    assert len(tables[1].cells) == 7  # header + 6 paginated workloads
    cbs_all = _extract_callbacks(msg_all)
    assert "wl_list:all:1" in cbs_all
    assert "wl_all:0" in cbs_all
    assert "wl_trusted_vmids" in cbs_all
    assert "main_menu" in cbs_all

    # Pagination labels must resolve without untranslated namespace prefixes
    pag_blocks = [b for b in msg_all.blocks if isinstance(b, InputRichBlockButtons) and any(btn.callback_data == "wl_list:all:1" for btn in b.buttons)]
    assert len(pag_blocks) == 1
    assert [btn.text for btn in pag_blocks[0].buttons] == ["◀️ Назад", "1 / 2", "Вперёд ▶️"]
    for b in msg_all.blocks:
        if isinstance(b, InputRichBlockButtons):
            for btn in b.buttons:
                assert "keyboards:" not in str(btn.text)
                assert "whitelist:" not in str(btn.text)

    # tab=active shows only the 4 nodes that have rules (global + 101, 104, 107)
    msg_active = build_whitelist_main_rich_message(nodes, tab="active", page=0, trusted_count=2)
    active_tables = [b for b in msg_active.blocks if isinstance(b, InputRichBlockTable)]
    assert len(active_tables) == 1
    assert len(active_tables[0].cells) == 5  # header + 4 active nodes
    cbs_active = _extract_callbacks(msg_active)
    assert "wl_view:router" not in cbs_active
    assert "wl_view:lxc_100" not in cbs_active
    assert "wl_view:lxc_101" in cbs_active
    assert isinstance(msg_active.blocks[-1], InputRichBlockFooter)

    # tab=workloads shows only containers (10 -> 2 pages of 8)
    msg_wl_p1 = build_whitelist_main_rich_message(nodes, tab="workloads", page=1, trusted_count=2)
    wl_tables = [b for b in msg_wl_p1.blocks if isinstance(b, InputRichBlockTable)]
    assert len(wl_tables) == 1
    assert len(wl_tables[0].cells) == 3  # header + remaining 2 of 10


def test_whitelist_all_rich_and_fallback_delete_and_undo():
    translator.set_lang("ru")
    translator.clear_cache()

    whitelists = {
        "global": {"ip_ports": ["192.168.1.187", "192.168.1.100:22"], "processes": ["sshd"]},
        "vps_2001:0db8:85a3::8a2e:0370:7334": {
            "ip_ports": ["[2001:0db8:85a3::8a2e:0370:7334]:8443"],
            "processes": [],
        },
    }
    msg = build_whitelist_all_rich_message(
        whitelists,
        lambda k: k,
        page=0,
        undo_entry={"token": "deadbeef1234", "item": "192.168.1.5"},
    )
    assert isinstance(msg, InputRichMessage)
    cbs = _extract_callbacks(msg)
    for cb in cbs:
        assert len(cb.encode("utf-8")) <= 64

    tok_v6 = make_whitelist_rule_token(
        "vps_2001:0db8:85a3::8a2e:0370:7334",
        "ip_ports",
        "[2001:0db8:85a3::8a2e:0370:7334]:8443",
    )
    assert f"wl_adel:0:{tok_v6}" in cbs
    assert "wl_aundo:0:deadbeef1234" in cbs
    assert "whitelist_main" in cbs

    fb_kb = build_whitelist_all_fallback_keyboard(whitelists, lambda k: k, page=0)
    assert isinstance(fb_kb, InlineKeyboardMarkup)
    fb_cbs = [btn.callback_data for row in fb_kb.inline_keyboard for btn in row if btn.callback_data]
    assert f"wl_adel:0:{tok_v6}" in fb_cbs
    assert "whitelist_main" in fb_cbs


@pytest.mark.asyncio
async def test_whitelist_all_delete_and_undo_handlers_e2e():
    translator.set_lang("ru")
    translator.clear_cache()

    store = {
        "global": {"ip_ports": ["192.168.1.187"], "processes": []},
        "lxc_101": {"ip_ports": ["194.87.29.14:6978"], "processes": ["caddy"]},
    }

    async def fake_get():
        return copy.deepcopy(store)

    async def fake_save(new_data):
        store.clear()
        store.update(copy.deepcopy(new_data))
        return True

    tok = make_whitelist_rule_token("lxc_101", "ip_ports", "194.87.29.14:6978")
    cb = AsyncMock(spec=CallbackQuery)
    cb.message = MagicMock()
    cb.message.chat.id = 1001
    cb.message.message_id = 2002
    cb.answer = AsyncMock()
    state = AsyncMock(spec=FSMContext)

    with patch("handlers.whitelist.get_node_whitelists", side_effect=fake_get), \
         patch("handlers.whitelist.save_node_whitelists", side_effect=fake_save), \
         patch("handlers.whitelist.sync_whitelists_to_panels", AsyncMock()) as mock_sync, \
         patch("handlers.whitelist.edit_rich_message", AsyncMock()) as mock_edit:

        # 1. Open all rules
        cb.data = "wl_view_all"
        await cb_whitelist_view_all(cb)
        mock_edit.assert_awaited_once()
        rich_msg = mock_edit.call_args.kwargs["text"]
        assert isinstance(rich_msg, InputRichMessage)
        assert f"wl_adel:0:{tok}" in _extract_callbacks(rich_msg)

        # 2. Delete one rule directly from all rules view
        mock_edit.reset_mock()
        cb.answer.reset_mock()
        cb.data = f"wl_adel:0:{tok}"
        await cb_whitelist_all_delete(cb)
        assert store["lxc_101"]["ip_ports"] == []
        assert store["lxc_101"]["processes"] == ["caddy"]
        mock_sync.assert_awaited_once()
        cb.answer.assert_awaited_once()
        assert "194.87.29.14:6978" in cb.answer.call_args.args[0]

        rich_after_del = mock_edit.call_args.kwargs["text"]
        cbs_after_del = _extract_callbacks(rich_after_del)
        assert f"wl_adel:0:{tok}" not in cbs_after_del
        undo_cbs = [c for c in cbs_after_del if c.startswith("wl_aundo:0:")]
        assert len(undo_cbs) == 1

        # 3. Undo deletion restores rule back
        mock_edit.reset_mock()
        cb.answer.reset_mock()
        cb.data = undo_cbs[0]
        await cb_whitelist_all_undo(cb)
        assert "194.87.29.14:6978" in store["lxc_101"]["ip_ports"]
        assert "✅ Восстановлено" in cb.answer.call_args.args[0]
        rich_after_undo = mock_edit.call_args.kwargs["text"]
        assert f"wl_adel:0:{tok}" in _extract_callbacks(rich_after_undo)

        # 4. Page callback & main menu tab callback
        mock_edit.reset_mock()
        cb.data = "wl_all:0"
        await cb_whitelist_all_page(cb)
        assert isinstance(mock_edit.call_args.kwargs["text"], InputRichMessage)

        mock_edit.reset_mock()
        with spectre_manager.override_panels({}):
            cb.data = "wl_list:active:0"
            await cb_whitelist_list_tab(cb, state)
        state.clear.assert_awaited_once()
        assert isinstance(mock_edit.call_args.kwargs["text"], InputRichMessage)

        # 5. Main command /whitelist sends Rich Dashboard
        mock_send = AsyncMock()
        msg = MagicMock()
        msg.chat.id = 1001
        with patch("handlers.whitelist.send_rich_message", mock_send), spectre_manager.override_panels({}):
            await cmd_whitelist(msg, state)
        mock_send.assert_awaited_once()
        assert isinstance(mock_send.call_args.kwargs["text"], InputRichMessage)

        # 6. Fallback when edit_rich_message fails on Rich payload (both whitelist_main and wl_view_all)
        fallback_edit = AsyncMock(side_effect=[RuntimeError("Rich unsupported"), None])
        with patch("handlers.whitelist.edit_rich_message", fallback_edit), spectre_manager.override_panels({}):
            cb.data = "whitelist_main"
            await cb_whitelist_main(cb, state)
        assert fallback_edit.await_count == 2
        assert isinstance(fallback_edit.call_args_list[1].kwargs["reply_markup"], InlineKeyboardMarkup)

        fallback_all_edit = AsyncMock(side_effect=[RuntimeError("Rich unsupported"), None])
        with patch("handlers.whitelist.edit_rich_message", fallback_all_edit):
            cb.data = "wl_view_all"
            await cb_whitelist_view_all(cb)
        assert fallback_all_edit.await_count == 2
        fb_markup = fallback_all_edit.call_args_list[1].kwargs["reply_markup"]
        assert isinstance(fb_markup, InlineKeyboardMarkup)
        fb_cbs = [btn.callback_data for row in fb_markup.inline_keyboard for btn in row]
        assert f"wl_adel:0:{tok}" in fb_cbs


@pytest.mark.asyncio
async def test_no_double_emojis_or_spectre_proxmox_duplicates():
    translator.set_lang("ru")
    translator.clear_cache()

    rich_mod._runtime_custom_emoji_enabled = False
    panel = SpectrePanelInstance("[PVE-Main] LXC 104 (Panel)", "https://10.0.0.4:8443", "tok", "sec", "lxc", "104", pve_host_id="pve-main")

    with settings.override(proxmox_hosts_json='[{"id":"pve-main","name":"PVE-Main","host":"127.0.0.1:8006","user":"u","token_id":"t","token_secret":"s","is_local":true}]'):
        proxmox_manager.sync_clients()
        try:
            c_main = proxmox_manager.get_client("pve-main")
            c_main.proxmox = MagicMock()
            c_main.get_all_vms = MagicMock(return_value=[
                {"vmid": 104, "name": "sentinel-panel", "node": "pve-main", "status": "running", "type": "lxc"}
            ])
            with spectre_manager.override_panels({"lxc_104": panel}), \
                 patch("handlers.whitelist.get_node_whitelists", AsyncMock(return_value={"lxc_104": {"ip_ports": ["1.2.3.4"], "processes": []}})):
                nodes = await _collect_whitelist_nodes()
                kb = await get_node_selection_keyboard()

            lxc104_nodes = [n for n in nodes if n["key"] == "lxc_104"]
            assert len(lxc104_nodes) == 1
            assert lxc104_nodes[0]["table_label"].startswith("🟢")

            all_btn_texts = [b.text for row in kb.inline_keyboard for b in row]
            for txt in all_btn_texts:
                assert not txt.startswith("🌐 🌍")
                assert not txt.startswith("🖥 🌐")
                assert not txt.startswith("📊 📋")

            assert "LXC 104 (Panel))" not in get_node_label("lxc_104")
        finally:
            proxmox_manager.sync_clients()
