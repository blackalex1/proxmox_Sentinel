import pytest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from aiogram.types import InlineKeyboardMarkup

import core.rich as rich_mod
from core.messages.i18n import translator
from core.messages.spectre import (
    build_spectre_client_profile_rich_message,
    build_spectre_clients_rich_message,
    build_spectre_panel_menu_rich_message,
    build_spectre_panels_rich_message,
    get_spectre_client_profile_card,
)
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
from core.spectre_client import spectre_manager
from handlers.spectre.panel import (
    cb_spectre_client_act_token,
    cb_spectre_client_view_token,
    cb_spectre_clients,
    cb_spectre_clients_filtered,
    cb_spectre_clients_tokenized,
    cb_spectre_list,
    cb_spectre_list_page,
    cb_spectre_menu,
    cmd_panel,
)


@pytest.fixture(autouse=True)
def _restore_locale_and_emoji():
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


def test_spectre_panels_list_rich_ru_en_and_pagination():
    panels = [
        (
            f"lxc_{100 + i}",
            SimpleNamespace(
                name=f"Node {i}",
                source_type="vps" if i % 2 else "lxc",
                identifier=f"srv{i}" if i % 2 else str(100 + i),
                url=f"https://panel{i}.example.com:8443",
            ),
        )
        for i in range(10)
    ]

    for lang, expected_heading in (("ru", "Панели Sentinel Panel"), ("en", "Sentinel Panels")):
        translator.set_lang(lang)
        translator.clear_cache()

        rich_p0 = build_spectre_panels_rich_message(panels, page=0, page_size=8)
        assert isinstance(rich_p0, InputRichMessage)
        tables = [b for b in rich_p0.blocks if isinstance(b, InputRichBlockTable)]
        headings = [b for b in rich_p0.blocks if isinstance(b, InputRichBlockSectionHeading)]
        assert any(expected_heading in str(h.text) for h in headings)
        assert len(tables) == 1
        # 1 header row + 8 data rows
        assert len(tables[0].cells) == 9

        blk_btns, inline_btns, _ = _extract_buttons_and_links(rich_p0)
        assert len(inline_btns) == 8
        assert all(b.style == "link" and b.callback_data.startswith("spectre_menu:lxc_") for b in inline_btns)
        cbs = [b.callback_data for b in blk_btns if b.callback_data]
        assert "spectre_list_page:1" in cbs
        assert "spectre_add_master" in cbs
        assert "main_menu" in cbs
        assert any(isinstance(b, InputRichBlockFooter) for b in rich_p0.blocks)

        rich_p1 = build_spectre_panels_rich_message(panels, page=1, page_size=8)
        tables_p1 = [b for b in rich_p1.blocks if isinstance(b, InputRichBlockTable)]
        assert len(tables_p1[0].cells) == 3  # 1 header + 2 items
        blk_btns_p1, _, _ = _extract_buttons_and_links(rich_p1)
        assert "spectre_list_page:0" in [b.callback_data for b in blk_btns_p1 if b.callback_data]

    empty_msg = build_spectre_panels_rich_message([])
    assert any(isinstance(b, InputRichBlockParagraph) for b in empty_msg.blocks)


def test_spectre_panel_menu_rich_https_vs_http_and_vps_logs():
    vps_panel = SimpleNamespace(
        name="EU Edge",
        source_type="vps",
        identifier="eu-1",
        url="http://192.0.2.10:8080",
        secret_path="sec",
    )
    rich_https = build_spectre_panel_menu_rich_message(
        "vps_eu-1",
        vps_panel,
        display_url="http://192.0.2.10:8080",
        webapp_url="https://edge.example.com/sec/",
        has_multiple_panels=True,
    )
    assert isinstance(rich_https, InputRichMessage)
    blk_btns, _, copy_btns = _extract_buttons_and_links(rich_https)
    assert any(b.web_app is not None and b.web_app.url == "https://edge.example.com/sec/" for b in blk_btns)
    assert any(isinstance(c, CopyTextButton) and c.text == "https://edge.example.com/sec/" for c in copy_btns)
    cbs = [b.callback_data for b in blk_btns if b.callback_data]
    for expected in (
        "spectre_status:vps_eu-1",
        "spectre_clients:vps_eu-1:0",
        "spectre_audit:vps_eu-1",
        "spectre_backup:vps_eu-1",
        "vps_auth_eu-1",
        "spectre_add_slave:vps_eu-1",
        "spectre_add_master",
        "spectre_list",
        "main_menu",
    ):
        assert expected in cbs

    lxc_panel = SimpleNamespace(
        name="Local LXC",
        source_type="lxc",
        identifier="104",
        url="http://10.0.0.4:5000",
        secret_path="sec",
    )
    rich_http = build_spectre_panel_menu_rich_message(
        "lxc_104",
        lxc_panel,
        display_url="http://10.0.0.4:5000",
        webapp_url="http://10.0.0.4:5000/sec/",
        has_multiple_panels=False,
    )
    blk_http, _, copy_http = _extract_buttons_and_links(rich_http)
    assert not any(b.web_app is not None for b in blk_http)
    assert any(c.text == "http://10.0.0.4:5000" for c in copy_http)
    cbs_http = [b.callback_data for b in blk_http if b.callback_data]
    assert "spectre_list" not in cbs_http
    assert not any(cb.startswith("vps_auth_") for cb in cbs_http)


def test_spectre_clients_list_rich_filters_and_profile_ru_en():
    clients = []
    for i in range(10):
        clients.append({
            "client": {
                "email": f"u{i:02d}@example.com",
                "enable": 0 if i == 9 else 1,
                "up": 100 * 1024**2,
                "down": 200 * 1024**2,
                "total": 10 * 1024**3,
                "expiry_time": 0,
            }
        })
    online = ["u00@example.com", "u01@example.com"]

    for lang, expect_tab_prefix in (("ru", "Все (10)"), ("en", "All (10)")):
        translator.set_lang(lang)
        translator.clear_cache()

        rich_all = build_spectre_clients_rich_message(
            "lxc_104",
            "Main Node",
            clients,
            online,
            tab="all",
            page=0,
            page_size=8,
        )
        assert isinstance(rich_all, InputRichMessage)
        tables = [b for b in rich_all.blocks if isinstance(b, InputRichBlockTable)]
        assert len(tables) == 1
        assert len(tables[0].cells) == 9  # header + 8
        blk_btns, inline_btns, _ = _extract_buttons_and_links(rich_all)
        assert any(expect_tab_prefix in b.text and b.style == "primary" for b in blk_btns)
        assert len(inline_btns) == 8
        assert all(len(b.callback_data.encode("utf-8")) <= 64 for b in inline_btns if b.callback_data)

        rich_online = build_spectre_clients_rich_message(
            "lxc_104",
            "Main Node",
            clients,
            online,
            tab="online",
            page=0,
            page_size=8,
        )
        tables_online = [b for b in rich_online.blocks if isinstance(b, InputRichBlockTable)]
        assert len(tables_online[0].cells) == 3  # header + 2 online

        rich_empty = build_spectre_clients_rich_message(
            "lxc_104",
            "Main Node",
            clients[:2],
            online,
            tab="blocked",
            page=0,
            page_size=8,
        )
        assert any(isinstance(b, InputRichBlockParagraph) for b in rich_empty.blocks)

    translator.set_lang("ru")
    translator.clear_cache()
    profile_rich = build_spectre_client_profile_rich_message(
        "lxc_104",
        "Main Node",
        "u00@example.com",
        clients[0]["client"],
        is_online=True,
        history_cb="hist:tok",
        action_cb="spectre_client_act:lxc_104:u00@example.com:ban",
        back_cb="spectre_clients:lxc_104:0",
        refresh_cb="spectre_client_view:lxc_104:u00@example.com",
    )
    assert isinstance(profile_rich, InputRichMessage)
    p_tables = [b for b in profile_rich.blocks if isinstance(b, InputRichBlockTable)]
    assert len(p_tables) == 1
    assert len(p_tables[0].cells) == 6
    p_btns, _, _ = _extract_buttons_and_links(profile_rich)
    assert any(b.style == "primary" and b.callback_data == "hist:tok" for b in p_btns)
    assert any(b.style == "danger" and "ban" in (b.callback_data or "") for b in p_btns)

    html_fallback = get_spectre_client_profile_card("Main Node", "u00@example.com", clients[0]["client"], is_online=True)
    assert "<table bordered striped compact>" in html_fallback
    assert "u00@example.com" in html_fallback


@pytest.mark.asyncio
async def test_spectre_panel_handlers_e2e_rich_filters_long_tokens_and_fallbacks():
    long_email = "very.long.enterprise.vpn.client.address.for.testing@subdomain.example.com"
    ipv6_key = "vps_2001:0db8:85a3:0000:0000:8a2e:0370:7334"

    p1 = MagicMock()
    p1.name = "Alpha Node"
    p1.source_type = "vps"
    p1.identifier = "alpha-vps"
    p1.url = "http://10.10.0.1:8080"
    p1.secret_path = "sec"

    p2 = MagicMock()
    p2.name = "Beta Node"
    p2.source_type = "lxc"
    p2.identifier = "105"
    p2.url = "https://beta.example.com:8443"
    p2.secret_path = "sec"

    clients_data = [
        {"client": {"email": "alice@test.io", "enable": 1, "up": 1024**2, "down": 2 * 1024**2, "total": 0, "expiry_time": 0}},
        {"client": {"email": "bob@test.io", "enable": 0, "up": 0, "down": 0, "total": 0, "expiry_time": 0}},
        {"client": {"email": long_email, "enable": 1, "up": 512, "down": 1024, "total": 0, "expiry_time": 0}},
    ]

    async def fake_request(method, path, **kwargs):
        if path == "/api/settings":
            return True, {"ssl_domain": "alpha.example.com"}
        if path == "/api/security/search-client":
            key = (kwargs.get("params") or {}).get("key", "")
            if key:
                matches = [c for c in clients_data if c["client"]["email"] == key]
                return True, {"success": True, "clients": matches}
            return True, {"success": True, "clients": clients_data}
        if path == "/panel/api/clients/onlines":
            return True, {"success": True, "obj": ["alice@test.io"]}
        if path in ("/api/security/disable-client", "/api/security/enable-client"):
            return True, {"success": True}
        return True, {}

    p1.request = AsyncMock(side_effect=fake_request)
    p2.request = AsyncMock(side_effect=fake_request)

    with spectre_manager.override_panels({ipv6_key: p1, "lxc_105": p2}):
        # 1. /panel multi -> Rich panels table
        msg = AsyncMock()
        msg.chat.id = 777
        mock_send = AsyncMock()
        with patch("handlers.spectre.panel._sender.send_rich_message", mock_send):
            await cmd_panel(msg)
        mock_send.assert_awaited_once()
        sent_rich = mock_send.call_args.kwargs["text"]
        assert isinstance(sent_rich, InputRichMessage)
        assert any(isinstance(b, InputRichBlockTable) for b in sent_rich.blocks)

        # 2. spectre_list & pagination -> edit_rich_message
        cb = AsyncMock()
        cb.message = AsyncMock()
        cb.message.chat.id = 777
        cb.message.message_id = 888
        cb.answer = AsyncMock()
        mock_edit = AsyncMock()
        with patch("handlers.spectre.panel._sender.edit_rich_message", mock_edit):
            cb.data = "spectre_list"
            await cb_spectre_list(cb)
            assert isinstance(mock_edit.call_args.kwargs["text"], InputRichMessage)

            cb.data = "spectre_list_page:0"
            await cb_spectre_list_page(cb)

            # 3. spectre_menu for VPS panel -> Rich menu card with vps_auth button
            cb.data = f"spectre_menu:{ipv6_key}"
            await cb_spectre_menu(cb)
            menu_rich = mock_edit.call_args.kwargs["text"]
            assert isinstance(menu_rich, InputRichMessage)
            menu_btns, _, _ = _extract_buttons_and_links(menu_rich)
            assert any(b.callback_data == "vps_auth_alpha-vps" for b in menu_btns)

            # 4. spectre_clients on long IPv6 panel -> Rich clients table with <= 64B callbacks & scv token
            cb.data = f"spectre_clients:{ipv6_key}:0"
            await cb_spectre_clients(cb)
            clients_rich = mock_edit.call_args.kwargs["text"]
            assert isinstance(clients_rich, InputRichMessage)
            c_btns, c_links, _ = _extract_buttons_and_links(clients_rich)
            assert all(len(b.callback_data.encode("utf-8")) <= 64 for b in c_btns if b.callback_data)
            assert all(len(b.callback_data.encode("utf-8")) <= 64 for b in c_links if b.callback_data)

            token_link = c_links[2].callback_data  # alice, bob, very.long... sorted alphabetically
            assert (token_link or "").startswith("scv:")
            tab_online_cb = next(b.callback_data for b in c_btns if (b.callback_data or "").startswith("scl"))

            # 5. Trigger filtered online tab (scl: or sclt:)
            cb.data = tab_online_cb
            if tab_online_cb.startswith("sclt:"):
                await cb_spectre_clients_tokenized(cb)
            else:
                await cb_spectre_clients_filtered(cb)
            filtered_rich = mock_edit.call_args.kwargs["text"]
            f_tables = [b for b in filtered_rich.blocks if isinstance(b, InputRichBlockTable)]
            assert len(f_tables[0].cells) == 2  # header + alice only

            # 6. Trigger long client profile via scv: token, then ban via sca: token
            cb.data = token_link
            await cb_spectre_client_view_token(cb)
            prof_rich = mock_edit.call_args.kwargs["text"]
            assert isinstance(prof_rich, InputRichMessage)
            prof_btns, _, _ = _extract_buttons_and_links(prof_rich)
            act_cb = next(b.callback_data for b in prof_btns if (b.callback_data or "").startswith("sca:"))
            assert len(act_cb.encode("utf-8")) <= 64

            cb.data = act_cb
            await cb_spectre_client_act_token(cb)
            p1.request.assert_any_call("POST", "/api/security/disable-client", data={"email": long_email})

        # 7. Fallback when edit_rich_message raises -> InlineKeyboardMarkup with HTML text
        with patch("handlers.spectre.panel._sender.edit_rich_message", AsyncMock(side_effect=RuntimeError("Rich off"))):
            cb.message.edit_text = AsyncMock()
            cb.data = f"spectre_menu:{ipv6_key}"
            await cb_spectre_menu(cb)
            assert cb.message.edit_text.await_count >= 1
            assert isinstance(cb.message.edit_text.call_args.kwargs["reply_markup"], InlineKeyboardMarkup)

    # 8. Single panel /panel opens Rich Panel Menu card and supports HTML fallback
    with spectre_manager.override_panels({"lxc_105": p2}):
        single_msg = AsyncMock()
        single_msg.chat.id = 777
        mock_single_send = AsyncMock()
        with patch("handlers.spectre.panel._sender.send_rich_message", mock_single_send):
            await cmd_panel(single_msg)
        single_rich = mock_single_send.call_args.kwargs["text"]
        assert isinstance(single_rich, InputRichMessage)
        s_btns, _, _ = _extract_buttons_and_links(single_rich)
        assert any(b.callback_data == "spectre_clients:lxc_105:0" for b in s_btns)
        assert not any(b.callback_data == "spectre_list" for b in s_btns)

        with patch("handlers.spectre.panel._sender.send_rich_message", AsyncMock(side_effect=RuntimeError("Rich off"))):
            single_msg.reply = AsyncMock()
            await cmd_panel(single_msg)
            single_msg.reply.assert_awaited_once()
            assert "Beta Node" in single_msg.reply.call_args.args[0]
            assert isinstance(single_msg.reply.call_args.kwargs["reply_markup"], InlineKeyboardMarkup)
