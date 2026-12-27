import pytest
from unittest.mock import AsyncMock, patch

from aiogram.types import InlineKeyboardMarkup

from core.config import settings
from core.messages.i18n import translator
from core.messages.router import (
    build_router_active_bans_rich_message,
    build_router_client_details_rich_message,
    build_router_clients_rich_message,
    get_router_client_details_card,
)
import core.rich as rich_mod
from core.rich import (
    CopyTextButton,
    InputRichBlockButtons,
    InputRichBlockFooter,
    InputRichBlockParagraph,
    InputRichBlockSectionHeading,
    InputRichBlockTable,
    InputRichMessage,
    RichTextButton,
)
from modules.router import handlers as router_handlers


@pytest.fixture(autouse=True)
def _restore_ui_locale():
    orig_emoji = rich_mod._runtime_custom_emoji_enabled
    orig_lang = translator.get_lang()
    rich_mod._runtime_custom_emoji_enabled = True
    translator.set_lang("ru")
    translator.clear_cache()
    yield
    rich_mod._runtime_custom_emoji_enabled = orig_emoji
    translator.set_lang(orig_lang)
    translator.clear_cache()


def _extract_buttons_and_links(rich_msg: InputRichMessage):
    block_buttons = []
    inline_buttons = []
    copy_buttons = []
    for blk in rich_msg.blocks:
        if isinstance(blk, InputRichBlockButtons):
            block_buttons.extend(blk.buttons)
        elif isinstance(blk, InputRichBlockTable):
            for row in blk.cells:
                for cell in row:
                    nodes = cell.text if isinstance(cell.text, list) else [cell.text]
                    for node in nodes:
                        if isinstance(node, RichTextButton):
                            inline_buttons.append(node.button)
                            if node.button.copy_text is not None:
                                copy_buttons.append(node.button.copy_text)
    return block_buttons, inline_buttons, copy_buttons


def test_router_clients_rich_table_ru_en_tabs_and_pagination():
    clients = [
        {
            "ip": f"192.168.1.{10 + i}",
            "mac": f"aa:bb:cc:dd:ee:{i:02x}",
            "hostname": f"device-{i}",
            "active": i < 4,
        }
        for i in range(10)
    ]

    for lang, expected_heading, expected_all in (
        ("ru", "Устройства в сети роутера", "Все (10)"),
        ("en", "Router Network Devices", "All (10)"),
    ):
        translator.set_lang(lang)
        translator.clear_cache()

        rich_p0 = build_router_clients_rich_message(
            clients,
            full_banned_ips={"192.168.1.15"},
            port_bans_by_ip={"192.168.1.11": 2},
            allowed_ports_by_ip={"192.168.1.12": 1},
            trusted_all_ips={"192.168.1.12"},
            tab="all",
            page=0,
            page_size=8,
            router_type_label="opnsense",
        )
        assert isinstance(rich_p0, InputRichMessage)
        headings = [b for b in rich_p0.blocks if isinstance(b, InputRichBlockSectionHeading)]
        assert any(expected_heading in str(h.text) for h in headings)
        tables = [b for b in rich_p0.blocks if isinstance(b, InputRichBlockTable)]
        assert len(tables) == 1
        assert len(tables[0].cells) == 9  # header + 8 devices

        blk_btns, inline_btns, _ = _extract_buttons_and_links(rich_p0)
        assert any(expected_all in b.text and b.style == "primary" for b in blk_btns)
        assert len(inline_btns) == 8
        assert all(b.style == "link" and (b.callback_data or "").startswith("r_cl:") for b in inline_btns)
        cbs = [b.callback_data for b in blk_btns if b.callback_data]
        assert "r_clp:a:1" in cbs
        assert "r_clp:o:0" in cbs
        assert "r_clp:r:0" in cbs
        assert "main_menu" in cbs
        footers = [b.text for b in rich_p0.blocks if isinstance(b, InputRichBlockFooter)]
        assert footers and "OPNsense" in footers[0]

        rich_active = build_router_clients_rich_message(
            clients,
            full_banned_ips={"192.168.1.15"},
            tab="active",
            page=0,
            page_size=8,
        )
        t_active = [b for b in rich_active.blocks if isinstance(b, InputRichBlockTable)]
        assert len(t_active[0].cells) == 5  # header + 4 active

        rich_rules = build_router_clients_rich_message(
            clients,
            full_banned_ips={"192.168.1.15"},
            port_bans_by_ip={"192.168.1.11": 2},
            allowed_ports_by_ip={"192.168.1.12": 1},
            tab="rules",
            page=0,
            page_size=8,
        )
        t_rules = [b for b in rich_rules.blocks if isinstance(b, InputRichBlockTable)]
        assert len(t_rules[0].cells) == 4  # header + 3 rule-bearing devices

    empty_msg = build_router_clients_rich_message([])
    assert any(isinstance(b, InputRichBlockParagraph) for b in empty_msg.blocks)

    filter_empty_msg = build_router_clients_rich_message(clients[:2], tab="rules")
    assert any(isinstance(b, InputRichBlockParagraph) for b in filter_empty_msg.blocks)


def test_router_client_details_and_active_bans_rich_ru_en():
    with settings.override(router_type="opnsense"):
        rich_card = build_router_client_details_rich_message(
            "Workstation",
            "192.168.1.50",
            "de:ad:be:ef:00:01",
            active=True,
            full_ban=None,
            port_bans=[{"port": 22, "protocol": "tcp", "expire_time": "2026-12-30T10:00:00"}],
            allowed_ports=[{"port": 8006, "protocol": "tcp", "reason": "Trusted"}],
        )
    assert isinstance(rich_card, InputRichMessage)
    tables = [b for b in rich_card.blocks if isinstance(b, InputRichBlockTable)]
    assert len(tables) == 1
    assert len(tables[0].cells) == 6
    blk_btns, _, copy_btns = _extract_buttons_and_links(rich_card)
    assert any(isinstance(c, CopyTextButton) and c.text == "192.168.1.50" for c in copy_btns)
    cbs = {b.callback_data: b.style for b in blk_btns if b.callback_data}
    assert cbs["r_ban_all_menu:192.168.1.50"] == "danger"
    assert cbs["r_bans:192.168.1.50"] == "primary"
    assert cbs["r_allow_port_menu:192.168.1.50"] == "success"
    assert cbs["r_ban_port_menu:192.168.1.50"] == "danger"

    rich_banned = build_router_client_details_rich_message(
        "Workstation",
        "192.168.1.50",
        "de:ad:be:ef:00:01",
        active=False,
        full_ban={"dst_ip": "192.168.1.50"},
        port_bans=[],
        allowed_ports=[],
    )
    blk_b, _, _ = _extract_buttons_and_links(rich_banned)
    assert any(b.callback_data == "r_unban_all:192.168.1.50" and b.style == "success" for b in blk_b)

    rules_rich = build_router_active_bans_rich_message(
        "192.168.1.50",
        full_ban={"expire_time": "never"},
        port_bans=[{"port": 22, "protocol": "tcp", "expire_time": "2026-12-30T10:00:00"}],
        allowed_ports=[{"port": 443, "protocol": "tcp", "reason": "Web"}],
        is_opnsense=True,
    )
    assert isinstance(rules_rich, InputRichMessage)
    _, rule_links, _ = _extract_buttons_and_links(rules_rich)
    link_cbs = [b.callback_data for b in rule_links]
    assert link_cbs == [
        "r_unban_all:192.168.1.50",
        "r_unban_port:192.168.1.50:22:tcp",
        "r_disallow_port:192.168.1.50:443:tcp",
    ]

    html_card = get_router_client_details_card("Workstation", "192.168.1.50", "aa:bb", True, None, [], [])
    assert "<table bordered striped compact>" in html_card


@pytest.mark.asyncio
async def test_router_handlers_e2e_rich_tokens_and_fallbacks():
    clients_payload = [
        {"ip": f"10.0.0.{i}", "hostname": f"host-{i}", "mac": f"00:11:22:33:44:{i:02x}", "active": (i % 2 == 0)}
        for i in range(1, 11)
    ]

    async def fake_read_all(query, *args, **kwargs):
        if "temp_bans" in query:
            return [{"dst_ip": "10.0.0.2", "expire_time": "2026-12-31T00:00:00"}]
        if "temp_port_bans" in query:
            return [{"client_ip": "10.0.0.2", "port": 22, "protocol": "tcp", "expire_time": "2026-12-31T00:00:00"}]
        if "router_allowed_ports" in query:
            return []
        return []

    async def fake_read_one(query, *args, **kwargs):
        if "temp_bans" in query and args and args[0][0] == "10.0.0.2":
            return {"dst_ip": "10.0.0.2", "expire_time": "2026-12-31T00:00:00"}
        return None

    state = AsyncMock()
    mock_send = AsyncMock()
    mock_edit = AsyncMock()

    with (
        patch.object(router_handlers, "get_router_clients", AsyncMock(return_value=clients_payload)),
        patch.object(router_handlers, "execute_read_all", side_effect=fake_read_all),
        patch.object(router_handlers, "execute_read_one", side_effect=fake_read_one),
        patch.object(router_handlers, "get_router_allowed_ports", AsyncMock(return_value=[])),
        patch.object(router_handlers, "send_rich_message", mock_send),
        patch.object(router_handlers, "edit_rich_message", mock_edit),
    ):
        # 1. /router sends Rich Clients Table
        msg = AsyncMock()
        msg.chat.id = 555
        await router_handlers.cmd_router_clients(msg, state)
        mock_send.assert_awaited_once()
        rich_sent = mock_send.call_args.kwargs["text"]
        assert isinstance(rich_sent, InputRichMessage)

        # 2. Switch to filtered Online tab via r_clp:o:0, then open device via r_clv token
        cb = AsyncMock()
        cb.message = AsyncMock()
        cb.message.chat.id = 555
        cb.message.message_id = 666
        cb.answer = AsyncMock()

        cb.data = "r_clp:o:0"
        await router_handlers.cb_router_clients_page(cb, state)
        filtered_rich = mock_edit.call_args.kwargs["text"]
        assert isinstance(filtered_rich, InputRichMessage)
        _, filter_links, _ = _extract_buttons_and_links(filtered_rich)
        assert filter_links
        tok_cb = filter_links[0].callback_data
        assert tok_cb.startswith("r_clv:")

        cb.data = tok_cb
        await router_handlers.cb_router_client_details_token(cb, state)
        detail_rich = mock_edit.call_args.kwargs["text"]
        assert isinstance(detail_rich, InputRichMessage)
        d_btns, _, _ = _extract_buttons_and_links(detail_rich)
        assert any(b.callback_data == "r_clp:o:0" for b in d_btns)

        # 3. Direct r_cl: and r_bans: deliver Rich cards
        cb.data = "r_cl:10.0.0.2"
        await router_handlers.cb_router_client_details(cb, state)
        assert isinstance(mock_edit.call_args.kwargs["text"], InputRichMessage)

        cb.data = "r_bans:10.0.0.2"
        await router_handlers.cb_router_active_bans_list(cb)
        bans_rich = mock_edit.call_args.kwargs["text"]
        assert isinstance(bans_rich, InputRichMessage)
        _, ban_links, _ = _extract_buttons_and_links(bans_rich)
        assert any(b.callback_data == "r_unban_all:10.0.0.2" for b in ban_links)

    # 4. Fallback on Rich failure -> InlineKeyboardMarkup + HTML
    fallback_edit = AsyncMock(side_effect=[RuntimeError("Rich off"), None])
    with (
        patch.object(router_handlers, "get_router_clients", AsyncMock(return_value=clients_payload)),
        patch.object(router_handlers, "execute_read_all", side_effect=fake_read_all),
        patch.object(router_handlers, "execute_read_one", side_effect=fake_read_one),
        patch.object(router_handlers, "get_router_allowed_ports", AsyncMock(return_value=[])),
        patch.object(router_handlers, "edit_rich_message", fallback_edit),
    ):
        cb = AsyncMock()
        cb.message = AsyncMock()
        cb.message.chat.id = 555
        cb.message.message_id = 666
        cb.answer = AsyncMock()
        cb.data = "r_list"
        await router_handlers.cb_router_list(cb, state)
        assert fallback_edit.await_count == 2
        assert isinstance(fallback_edit.call_args_list[1].kwargs["reply_markup"], InlineKeyboardMarkup)
