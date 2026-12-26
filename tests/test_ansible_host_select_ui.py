import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, DisabledButton, InlineKeyboardMarkup

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "bot")))

import core.rich as rich_mod
from core.config import settings
from core.messages.i18n import translator
from core.rich import (
    InputRichBlockButtons,
    InputRichBlockSectionHeading,
    InputRichBlockTable,
    InputRichMessage,
    RichTextButton,
    strip_custom_emojis_from_markup,
    strip_custom_emojis_from_rich_message,
)


@pytest.fixture(autouse=True)
def _restore_ui_and_lang():
    orig_emoji = rich_mod._runtime_custom_emoji_enabled
    orig_lang = translator.get_lang()
    yield
    rich_mod._runtime_custom_emoji_enabled = orig_emoji
    translator.set_lang(orig_lang)
    translator.clear_cache()


def _flatten_inline_buttons(kb: InlineKeyboardMarkup):
    return [btn for row in kb.inline_keyboard for btn in row]


def _extract_rich_buttons(rich_msg: InputRichMessage):
    buttons = []
    for blk in rich_msg.blocks:
        if isinstance(blk, InputRichBlockTable):
            for row in blk.cells:
                for cell in row:
                    nodes = cell.text if isinstance(cell.text, list) else [cell.text]
                    for node in nodes:
                        if isinstance(node, RichTextButton):
                            buttons.append(node.button)
        elif isinstance(blk, InputRichBlockButtons):
            buttons.extend(blk.buttons)
    return buttons


def test_dynamic_host_keyboard_modern_buttons_and_states(tmp_path):
    from modules.ansible.keyboards import (
        encode_ansible_toggle_cb,
        get_ansible_dynamic_host_keyboard,
        resolve_ansible_toggle_target,
    )

    translator.set_lang("ru")
    translator.clear_cache()
    rich_mod._runtime_custom_emoji_enabled = True

    long_host = "very_long_ansible_managed_host_name_exceeding_telegram_callback_bytes_limit"
    hosts_ini = tmp_path / "hosts.ini"
    hosts_ini.write_text(
        "[services]\n"
        "xui ansible_host=192.168.1.69\n"
        "torrent ansible_host=192.168.1.109\n"
        "nextcloud ansible_host=192.168.1.101\n"
        "music ansible_host=192.168.1.96\n"
        f"[all_extra]\n{long_host} ansible_host=10.0.0.99\n",
        encoding="utf-8",
    )

    with settings.override(ansible_playbooks_dir=str(tmp_path)):
        kb_empty = get_ansible_dynamic_host_keyboard([], refresh_inventory=False)

    assert isinstance(kb_empty, InlineKeyboardMarkup)
    btns = _flatten_inline_buttons(kb_empty)
    assert all("⬛" not in btn.text for btn in btns)

    cb_map = {b.callback_data: b for b in btns if b.callback_data}
    assert "ansible_toggle_h:services" in cb_map
    assert "ansible_toggle_h:xui" in cb_map
    assert cb_map["ansible_toggle_h:xui"].icon_custom_emoji_id is not None
    assert cb_map["ansible_toggle_h:xui"].style is None

    # Long host uses hashed callback <= 64 UTF-8 bytes and resolves back cleanly
    long_cb = encode_ansible_toggle_cb(long_host)
    assert len(long_cb.encode("utf-8")) <= 64
    assert long_cb in cb_map
    inv = {"groups": {"services": ["xui"]}, "hosts": ["xui", long_host]}
    assert resolve_ansible_toggle_target(long_cb.removeprefix("ansible_toggle_h:"), inv) == long_host

    # 2-column packing for short hosts and full-width row for long hostnames
    xui_row = next(r for r in kb_empty.inline_keyboard if any(b.callback_data == "ansible_toggle_h:xui" for b in r))
    assert len(xui_row) == 2
    long_row = next(r for r in kb_empty.inline_keyboard if any(b.callback_data == long_cb for b in r))
    assert len(long_row) == 1

    # Run selected button is visible but disabled when 0 selected
    disabled_btns = [b for b in btns if isinstance(b.disabled, DisabledButton)]
    assert len(disabled_btns) == 1
    assert disabled_btns[0].callback_data is None

    # Quick select all present; clear selection absent
    assert "ansible_select_all" in cb_map
    assert "ansible_clear_sel" not in cb_map
    assert "ansible_do_all" in cb_map
    assert cb_map["ansible_do_all"].style == "danger"
    assert "ansible_refresh_hosts" in cb_map
    assert "ansible_main" in cb_map
    assert "main_menu" in cb_map

    # With selected targets
    with settings.override(ansible_playbooks_dir=str(tmp_path)):
        kb_sel = get_ansible_dynamic_host_keyboard(["services", "xui"], refresh_inventory=False)

    sel_btns = _flatten_inline_buttons(kb_sel)
    sel_map = {b.callback_data: b for b in sel_btns if b.callback_data}
    assert sel_map["ansible_toggle_h:services"].style == "primary"
    assert sel_map["ansible_toggle_h:xui"].style == "primary"
    assert sel_map["ansible_toggle_h:xui"].icon_custom_emoji_id == rich_mod.BUTTON_EMOJIS["checkbox"][1]
    assert "ansible_clear_sel" in sel_map
    assert "ansible_run_selected" in sel_map
    assert sel_map["ansible_run_selected"].style == "success"

    # Stripping custom emojis produces clean fallback text without double globe
    stripped = strip_custom_emojis_from_markup(kb_sel)
    stripped_map = {b.callback_data: b for b in _flatten_inline_buttons(stripped) if b.callback_data}
    assert stripped_map["ansible_toggle_h:xui"].text.startswith("☑️")
    assert stripped_map["ansible_do_all"].text.count("🌐") == 1
    assert "🌍" not in stripped_map["ansible_do_all"].text


def test_dynamic_host_keyboard_pagination(tmp_path):
    from modules.ansible.keyboards import get_ansible_dynamic_host_keyboard

    lines = [f"srv_{i:02d} ansible_host=10.0.0.{i + 1}" for i in range(18)]
    (tmp_path / "hosts.ini").write_text("\n".join(lines), encoding="utf-8")

    with settings.override(ansible_playbooks_dir=str(tmp_path)):
        kb_p0 = get_ansible_dynamic_host_keyboard([], refresh_inventory=False, page=0)
        kb_p1 = get_ansible_dynamic_host_keyboard([], refresh_inventory=False, page=1)

    cbs_p0 = [b.callback_data for b in _flatten_inline_buttons(kb_p0) if b.callback_data]
    cbs_p1 = [b.callback_data for b in _flatten_inline_buttons(kb_p1) if b.callback_data]
    assert "ansible_toggle_h:srv_00" in cbs_p0
    assert "ansible_toggle_h:srv_12" not in cbs_p0
    assert "ansible_host_page:1" in cbs_p0
    assert "ansible_toggle_h:srv_12" in cbs_p1
    assert "ansible_host_page:0" in cbs_p1


def test_build_ansible_host_select_rich_message_tables_and_buttons(tmp_path):
    from modules.ansible.keyboards import build_ansible_host_select_rich_message

    translator.set_lang("ru")
    translator.clear_cache()
    rich_mod._runtime_custom_emoji_enabled = True

    (tmp_path / "hosts.ini").write_text(
        "[services]\n"
        "xui\n"
        "torrent\n\n"
        "proxmox ansible_host=192.168.1.120\n"
        "xui ansible_host=192.168.1.69\n"
        "torrent ansible_host=192.168.1.109\n",
        encoding="utf-8",
    )

    with settings.override(ansible_playbooks_dir=str(tmp_path)):
        msg_none = build_ansible_host_select_rich_message("update_servers.yml", [], use_custom_emoji=True)
        msg_sel = build_ansible_host_select_rich_message("update_servers.yml", ["services", "proxmox"], use_custom_emoji=True)

    assert isinstance(msg_none, InputRichMessage)
    assert any(isinstance(b, InputRichBlockSectionHeading) for b in msg_none.blocks)
    tables = [b for b in msg_none.blocks if isinstance(b, InputRichBlockTable)]
    assert len(tables) == 2  # groups table + hosts table

    btns_none = _extract_rich_buttons(msg_none)
    assert any(isinstance(b.disabled, DisabledButton) and b.callback_data is None for b in btns_none)
    cbs_none = {b.callback_data: b for b in btns_none if b.callback_data}
    assert cbs_none["ansible_toggle_h:proxmox"].style == "link"
    assert cbs_none["ansible_select_all"].callback_data == "ansible_select_all"
    assert "ansible_clear_sel" not in cbs_none
    assert cbs_none["ansible_do_all"].style == "danger"
    assert "ansible_refresh_hosts" in cbs_none
    assert "ansible_main" in cbs_none
    assert "main_menu" in cbs_none

    btns_sel = _extract_rich_buttons(msg_sel)
    cbs_sel = {b.callback_data: b for b in btns_sel if b.callback_data}
    assert cbs_sel["ansible_toggle_h:services"].style == "success"
    assert cbs_sel["ansible_toggle_h:proxmox"].style == "success"
    assert cbs_sel["ansible_toggle_h:xui"].style == "link"
    assert cbs_sel["ansible_run_selected"].style == "success"
    assert "ansible_clear_sel" in cbs_sel

    stripped = strip_custom_emojis_from_rich_message(msg_sel)
    stripped_cbs = {b.callback_data: b for b in _extract_rich_buttons(stripped) if b.callback_data}
    assert isinstance(stripped_cbs["ansible_toggle_h:proxmox"].text, str)
    assert stripped_cbs["ansible_toggle_h:proxmox"].text.startswith("✔️")

    # Empty inventory case
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    with settings.override(ansible_playbooks_dir=str(empty_dir)):
        msg_empty = build_ansible_host_select_rich_message("update_servers.yml", [])
    assert isinstance(msg_empty, InputRichMessage)
    assert not any(isinstance(b, InputRichBlockTable) for b in msg_empty.blocks)


@pytest.mark.asyncio
async def test_host_selection_handlers_rich_and_fallback_flow(tmp_path):
    from handlers.base import process_main_menu
    from modules.ansible.handlers.playbooks import (
        AnsibleState,
        ask_for_host,
        process_ansible_clear_sel,
        process_ansible_refresh_hosts,
        process_ansible_run_selected,
        process_ansible_select_all,
        process_ansible_toggle_host,
    )

    translator.set_lang("ru")
    translator.clear_cache()

    pb = tmp_path / "update_servers.yml"
    pb.write_text("- hosts: all\n", encoding="utf-8")
    (tmp_path / "hosts.ini").write_text(
        "[vpn]\nfrankfurt\nyandex\n\n"
        "frankfurt ansible_host=198.51.100.10\n"
        "yandex ansible_host=198.51.100.11\n",
        encoding="utf-8",
    )

    storage = MemoryStorage()
    state = FSMContext(storage=storage, key=StorageKey(bot_id=1, chat_id=101, user_id=101))

    def _make_cb(data_val: str, *, with_doc: bool = False):
        cb = MagicMock(spec=CallbackQuery)
        cb.data = data_val
        cb.answer = AsyncMock()
        msg = MagicMock()
        msg.chat.id = 101
        msg.message_id = 55
        msg.document = MagicMock() if with_doc else None
        msg.photo = None
        msg.video = None
        msg.delete = AsyncMock()
        msg.edit_text = AsyncMock()
        msg.answer = AsyncMock()
        cb.message = msg
        return cb

    mock_edit_rich = AsyncMock()
    mock_send_rich = AsyncMock()

    with settings.override(ansible_playbooks_dir=str(tmp_path)), \
         patch("modules.ansible.handlers.playbooks.generate_ansible_hosts_ini", return_value=True), \
         patch("modules.ansible.keyboards.generate_ansible_hosts_ini", return_value=True), \
         patch("modules.ansible.handlers.playbooks.edit_rich_message", mock_edit_rich), \
         patch("modules.ansible.handlers.playbooks.send_rich_message", mock_send_rich):
        # 1. Open playbook from document message -> deletes document and calls send_rich_message
        cb_open = _make_cb("ansible_run_update_servers.yml", with_doc=True)
        await ask_for_host(cb_open, state)
        cb_open.message.delete.assert_awaited_once()
        mock_send_rich.assert_awaited_once()
        assert isinstance(mock_send_rich.call_args.args[1], InputRichMessage)
        assert await state.get_state() == AnsibleState.waiting_for_host.state
        cb_open.answer.assert_awaited_once()

        # 2. Toggle host & group
        await process_ansible_toggle_host(_make_cb("ansible_toggle_h:frankfurt"), state)
        assert (await state.get_data())["selected_hosts"] == ["frankfurt"]
        assert mock_edit_rich.await_count == 1

        # 3. Select all
        await process_ansible_select_all(_make_cb("ansible_select_all"), state)
        assert set((await state.get_data())["selected_hosts"]) == {"frankfurt", "yandex"}

        # 4. Clear selection
        await process_ansible_clear_sel(_make_cb("ansible_clear_sel"), state)
        assert (await state.get_data())["selected_hosts"] == []

        # 5. Toggle group + refresh keeps valid target
        await process_ansible_toggle_host(_make_cb("ansible_toggle_h:vpn"), state)
        await process_ansible_refresh_hosts(_make_cb("ansible_refresh_hosts"), state)
        assert (await state.get_data())["selected_hosts"] == ["vpn"]

        # 6. Run selected when empty shows alert; when non-empty passes limit_host
        with patch("modules.ansible.handlers.playbooks.execute_ansible_playbook", AsyncMock()) as exec_mock:
            await process_ansible_clear_sel(_make_cb("ansible_clear_sel"), state)
            cb_empty_run = _make_cb("ansible_run_selected")
            await process_ansible_run_selected(cb_empty_run, state)
            exec_mock.assert_not_awaited()
            cb_empty_run.answer.assert_awaited_once()
            assert cb_empty_run.answer.call_args.kwargs.get("show_alert") is True

            await process_ansible_toggle_host(_make_cb("ansible_toggle_h:vpn"), state)
            await process_ansible_run_selected(_make_cb("ansible_run_selected"), state)
            exec_mock.assert_awaited_once()
            assert exec_mock.call_args.kwargs["limit_host"] == "vpn"

        # 6b. Page handler updates host_page in state
        from modules.ansible.handlers.playbooks import process_ansible_host_page
        await process_ansible_host_page(_make_cb("ansible_host_page:2"), state)
        assert (await state.get_data())["host_page"] == 2

    # 7. English locale & fallback to InlineKeyboardMarkup when Rich edit fails
    translator.set_lang("en")
    translator.clear_cache()
    state2 = FSMContext(storage=storage, key=StorageKey(bot_id=1, chat_id=202, user_id=202))
    cb_fb = _make_cb("ansible_run_update_servers.yml")
    with settings.override(ansible_playbooks_dir=str(tmp_path)), \
         patch("modules.ansible.handlers.playbooks.generate_ansible_hosts_ini", return_value=True), \
         patch("modules.ansible.keyboards.generate_ansible_hosts_ini", return_value=True), \
         patch("modules.ansible.handlers.playbooks.edit_rich_message", AsyncMock(side_effect=RuntimeError("RichMessageButton unsupported"))):
        await ask_for_host(cb_fb, state2)
        assert (await state2.get_data())["use_rich_host_selector"] is False
        cb_fb.message.edit_text.assert_awaited_once()
        kb_sent = cb_fb.message.edit_text.call_args.kwargs["reply_markup"]
        assert isinstance(kb_sent, InlineKeyboardMarkup)
        assert "Which hosts" in cb_fb.message.edit_text.call_args.args[0]

        # Returning to main menu clears FSM state cleanly
        with patch("handlers.base._edit_main_menu_panel", AsyncMock()):
            await process_main_menu(_make_cb("main_menu"), state=state2)
        assert await state2.get_state() is None
