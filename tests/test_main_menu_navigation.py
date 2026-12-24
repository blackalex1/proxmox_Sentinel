import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from aiogram.types import (
    CallbackQuery,
    DisabledButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from core.config import settings
from core.messages.i18n import translator
from core.messages.keyboards import get_main_menu_hosts_summary, get_reply_button_triggers
from core.navigation import (
    build_inline_nav_markup,
    build_inline_nav_rows,
    build_inline_pagination_row,
    build_rich_breadcrumbs,
    build_rich_nav_row,
    build_rich_pagination_block,
)
import core.rich as rich_mod
from core.rich import (
    InputRichBlockButtons,
    InputRichBlockParagraph,
    InputRichBlockSectionHeading,
    InputRichBlockTable,
    InputRichMessage,
    RichTextButton,
    build_rich_button,
    strip_custom_emojis_from_markup,
)
from handlers.base import callback_help_info, cmd_start, process_main_menu
from handlers.keyboards import (
    build_help_rich_message,
    build_main_menu_rich_message,
    get_main_menu_keyboard,
    get_persistent_reply_keyboard,
)


@pytest.fixture(autouse=True)
def _restore_ui_state():
    orig_emoji = rich_mod._runtime_custom_emoji_enabled
    orig_lang = translator.get_lang()
    yield
    rich_mod._runtime_custom_emoji_enabled = orig_emoji
    translator.set_lang(orig_lang)
    translator.clear_cache()


def _extract_rich_callbacks(rich_msg: InputRichMessage) -> list[str]:
    callbacks: list[str] = []
    for blk in rich_msg.blocks:
        if isinstance(blk, InputRichBlockTable):
            for row in blk.cells:
                for cell in row:
                    nodes = cell.text if isinstance(cell.text, list) else [cell.text]
                    for node in nodes:
                        if isinstance(node, RichTextButton) and node.button.callback_data:
                            callbacks.append(node.button.callback_data)
        elif isinstance(blk, InputRichBlockButtons):
            for btn in blk.buttons:
                if btn.callback_data:
                    callbacks.append(btn.callback_data)
    return callbacks


def test_main_menu_rich_dashboard_variant2_ru_en():
    rich_mod._runtime_custom_emoji_enabled = True
    for lang, expected_heading in (("ru", "Панель управления"), ("en", "Control Panel")):
        translator.set_lang(lang)
        translator.clear_cache()

        with settings.override(router_monitor_enable=True):
            msg = build_main_menu_rich_message()
            assert isinstance(msg, InputRichMessage)
            assert isinstance(msg.blocks[0], InputRichBlockSectionHeading)
            assert expected_heading in msg.blocks[0].text
            assert isinstance(msg.blocks[1], InputRichBlockTable)
            assert isinstance(msg.blocks[2], InputRichBlockTable)
            assert isinstance(msg.blocks[3], InputRichBlockButtons)
            dumped = msg.model_dump(exclude_none=True)
            assert len(dumped["blocks"]) == 4

            callbacks = _extract_rich_callbacks(msg)
            for required_cb in (
                "proxmox_main",
                "ansible_main",
                "spectre_list",
                "ban_center_main",
                "whitelist_main",
                "r_list",
                "vpn_history_select",
                "status_check",
                "help_info",
                "main_menu",
            ):
                assert required_cb in callbacks

        with settings.override(router_monitor_enable=False):
            msg_no_router = build_main_menu_rich_message()
            assert "r_list" not in _extract_rich_callbacks(msg_no_router)
            assert "vpn_history_select" in _extract_rich_callbacks(msg_no_router)

    summary = get_main_menu_hosts_summary()
    assert "PVE:" in summary and "VPS:" in summary


def test_fallback_inline_menu_and_styled_reply_keyboard():
    rich_mod._runtime_custom_emoji_enabled = True
    translator.set_lang("ru")
    translator.clear_cache()

    with settings.override(router_monitor_enable=True):
        kb = get_main_menu_keyboard()
        assert isinstance(kb, InlineKeyboardMarkup)
        assert len(kb.inline_keyboard[0]) == 2
        assert kb.inline_keyboard[0][0].style == "primary"
        assert kb.inline_keyboard[0][0].icon_custom_emoji_id is not None

    rkb = get_persistent_reply_keyboard(styled=True)
    assert isinstance(rkb, ReplyKeyboardMarkup)
    first_btn = rkb.keyboard[0][0]
    assert isinstance(first_btn, KeyboardButton)
    assert first_btn.style == "primary"
    assert first_btn.icon_custom_emoji_id is not None
    assert first_btn.text == "Панель управления"

    stripped_rkb = strip_custom_emojis_from_markup(rkb)
    assert stripped_rkb.keyboard[0][0].icon_custom_emoji_id is None
    assert stripped_rkb.keyboard[0][0].text.startswith("🛡")

    triggers = get_reply_button_triggers("reply_control_panel")
    assert "🛡️ Панель управления" in triggers
    assert "Панель управления" in triggers
    assert "Control Panel" in triggers


def test_navigation_primitives_and_disabled_buttons():
    translator.set_lang("ru")
    translator.clear_cache()

    crumbs = build_rich_breadcrumbs([("🏠 Меню", "main_menu"), ("⚙️ Списки", None)])
    assert isinstance(crumbs, InputRichBlockButtons)
    assert crumbs.buttons[0].style == "link"
    assert crumbs.buttons[0].callback_data == "main_menu"
    assert isinstance(crumbs.buttons[1].disabled, DisabledButton)
    assert crumbs.buttons[1].callback_data is None

    plain_crumbs = build_rich_breadcrumbs([("A", None), ("B", None)], clickable=False)
    assert isinstance(plain_crumbs, InputRichBlockParagraph)

    rich_btn_disabled_link = build_rich_button("Cur", callback_data="x", style="link", disabled=True)
    assert rich_btn_disabled_link.style is None
    assert isinstance(rich_btn_disabled_link.disabled, DisabledButton)

    nav_block = build_rich_nav_row(refresh_cb="status_check", back_cb="whitelist_main")
    assert [b.callback_data for b in nav_block.buttons] == ["status_check", "whitelist_main", "main_menu"]
    assert nav_block.buttons[-1].style == "primary"

    rich_page = build_rich_pagination_block(0, 3, lambda p: f"page:{p}", page_label="1/3")
    assert isinstance(rich_page.buttons[0].disabled, DisabledButton)
    assert isinstance(rich_page.buttons[1].disabled, DisabledButton)
    assert rich_page.buttons[2].callback_data == "page:1"

    inline_rows = build_inline_nav_rows(refresh_cb="r_list", back_cb="parent")
    assert len(inline_rows) == 1
    assert [b.callback_data for b in inline_rows[0]] == ["r_list", "parent", "main_menu"]

    p_row = build_inline_pagination_row(2, 3, lambda p: f"h:{p}", page_label="3/3", prev_label="◀️", next_label="▶️")
    assert p_row[0].callback_data == "h:1"
    assert isinstance(p_row[1].disabled, DisabledButton)
    assert isinstance(p_row[2].disabled, DisabledButton)

    markup = build_inline_nav_markup(refresh_cb="x")
    assert len(markup.inline_keyboard) == 1


@pytest.mark.asyncio
async def test_cmd_start_process_main_menu_and_help_with_fallback():
    translator.set_lang("ru")
    translator.clear_cache()

    msg = MagicMock()
    msg.chat.id = 42
    msg.text = "/start"
    msg.answer = AsyncMock()

    mock_send_rich = AsyncMock()
    with patch("handlers.base.send_rich_message", mock_send_rich):
        await cmd_start(msg)

    msg.answer.assert_awaited_once()
    assert isinstance(msg.answer.call_args.kwargs["reply_markup"], ReplyKeyboardMarkup)
    mock_send_rich.assert_awaited_once()
    assert isinstance(mock_send_rich.call_args.args[1], InputRichMessage)

    # Fallback on Rich Dashboard rejection
    fallback_send = AsyncMock(side_effect=[RuntimeError("RichMessageButton unsupported"), None])
    msg2 = MagicMock()
    msg2.chat.id = 42
    msg2.text = "Панель управления"
    msg2.answer = AsyncMock()
    with patch("handlers.base.send_rich_message", fallback_send):
        await cmd_start(msg2)
    msg2.answer.assert_not_awaited()
    assert fallback_send.await_count == 2
    assert isinstance(fallback_send.call_args_list[1].kwargs["reply_markup"], InlineKeyboardMarkup)

    # process_main_menu + fallback
    cb = AsyncMock(spec=CallbackQuery)
    cb.message = MagicMock()
    cb.message.chat.id = 42
    cb.message.message_id = 77
    cb.answer = AsyncMock()
    fallback_edit = AsyncMock(side_effect=[RuntimeError("Rich unsupported"), None])
    with patch("handlers.base.edit_rich_message", fallback_edit):
        await process_main_menu(cb)
    assert fallback_edit.await_count == 2
    assert isinstance(fallback_edit.call_args_list[1].kwargs["reply_markup"], InlineKeyboardMarkup)
    cb.answer.assert_awaited_once()

    # callback_help_info Rich + fallback
    help_rich = build_help_rich_message()
    assert isinstance(help_rich, InputRichMessage)
    assert "main_menu" in _extract_rich_callbacks(help_rich)

    help_edit_fallback = AsyncMock(side_effect=[RuntimeError("Rich help unsupported"), None])
    with patch("handlers.base.edit_rich_message", help_edit_fallback):
        await callback_help_info(cb)
    assert help_edit_fallback.await_count == 2
    assert help_edit_fallback.call_args_list[1].kwargs["reply_markup"].inline_keyboard[-1][0].callback_data == "main_menu"


@pytest.mark.asyncio
async def test_history_pagination_uses_disabled_buttons():
    from handlers.history import callback_vpn_history_view

    cb = AsyncMock(spec=CallbackQuery)
    cb.data = "vpn_hist:alice:0"
    cb.message = MagicMock()
    cb.message.edit_text = AsyncMock()
    cb.answer = AsyncMock()

    sessions = [
        {
            "ip": "1.1.1.1",
            "connect_time": "2026-12-20 12:00:00",
            "disconnect_time": None,
            "duration": "10s",
            "is_new_ip": False,
            "download_bytes": 1024,
            "upload_bytes": 2048,
        }
    ]
    with patch("handlers.history.execute_read_one", AsyncMock(return_value={"cnt": 9})), \
         patch("handlers.history.execute_read_all", AsyncMock(side_effect=[sessions, [{"ip": "1.1.1.1", "cnt": 9}]])):
        await callback_vpn_history_view(cb)

    cb.message.edit_text.assert_awaited_once()
    kb = cb.message.edit_text.call_args.kwargs["reply_markup"]
    pag_row = kb.inline_keyboard[0]
    assert isinstance(pag_row[0].disabled, DisabledButton)
    assert isinstance(pag_row[1].disabled, DisabledButton)
    assert pag_row[2].callback_data == "vpn_hist:alice:1"
    nav_row = kb.inline_keyboard[1]
    assert [b.callback_data for b in nav_row] == ["vpn_history_select", "main_menu"]
