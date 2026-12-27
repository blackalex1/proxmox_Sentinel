import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiogram.types import (
    CallbackQuery,
    DisabledButton,
    InlineKeyboardMarkup,
    InputRichBlockButtons,
    InputRichBlockDetails,
    InputRichBlockFooter,
    InputRichBlockParagraph,
    InputRichBlockSectionHeading,
    InputRichBlockTable,
    InputRichMessage,
    RichTextButton,
)

from core import rich as rich_mod
from core.config import settings
from core.messages.i18n import translator
from core.messages.proxmox import (
    build_proxmox_host_status_rich_message,
    build_proxmox_nodes_rich_message,
    build_proxmox_vm_status_rich_message,
    build_proxmox_vms_rich_message,
    get_proxmox_host_status_text,
    get_proxmox_vm_status_text,
)
from core.rich import strip_custom_emojis_from_rich_message
from modules.proxmox.api import proxmox_manager
from modules.proxmox.handlers.nodes import (
    process_back_to_nodes,
    process_node_select,
    process_node_vms_view,
    process_nodes_page,
    process_proxmox_main,
)
from modules.proxmox.handlers.vms import process_vm_select
from modules.proxmox.keyboards import (
    decode_proxmox_vms_cb,
    encode_proxmox_vms_cb,
)


@pytest.fixture(autouse=True)
def _restore_locale_and_emoji():
    orig_lang = translator.get_lang()
    orig_emoji = rich_mod._runtime_custom_emoji_enabled
    yield
    translator.set_lang(orig_lang)
    translator.clear_cache()
    rich_mod._runtime_custom_emoji_enabled = orig_emoji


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


def _extract_callbacks(rich_msg: InputRichMessage) -> list[str]:
    return [b.callback_data for b in _extract_rich_buttons(rich_msg) if b.callback_data]


def test_proxmox_nodes_rich_dashboard_ru_en_and_pagination():
    rich_mod._runtime_custom_emoji_enabled = True
    nodes = [
        {
            "host_id": "pve1",
            "host_label": "PVE-Main",
            "host_addr": "10.0.0.10",
            "node_name": "pve",
            "node_ref": "pve1:pve",
            "multi": True,
            "is_online": True,
            "cpu_pct": 14.5,
            "mem_gb": 4.2,
            "maxmem_gb": 16.0,
            "mem_pct": 26.25,
            "uptime": 7200,
        },
        {
            "host_id": "pve2",
            "host_label": "PVE-Router",
            "host_addr": "10.0.0.20",
            "node_name": "pve2",
            "node_ref": "pve2:pve2",
            "multi": True,
            "is_online": False,
            "cpu_pct": None,
            "mem_gb": None,
            "maxmem_gb": None,
            "mem_pct": None,
            "uptime": None,
        },
    ]

    for lang in ("ru", "en"):
        translator.set_lang(lang)
        translator.clear_cache()

        msg = build_proxmox_nodes_rich_message(nodes)
        assert isinstance(msg, InputRichMessage)
        assert isinstance(msg.blocks[0], InputRichBlockButtons)  # breadcrumbs
        assert isinstance(msg.blocks[1], InputRichBlockSectionHeading)
        tables = [b for b in msg.blocks if isinstance(b, InputRichBlockTable)]
        assert len(tables) == 1
        assert tables[0].is_compact is True
        assert len(tables[0].cells) == 3  # header + 2 nodes
        assert isinstance(msg.blocks[-1], InputRichBlockFooter)

        cbs = {b.callback_data: b for b in _extract_rich_buttons(msg) if b.callback_data}
        assert "main_menu" in cbs
        assert "proxmox_main" in cbs
        assert cbs["node_pve1:pve"].style == "link"
        assert cbs["node_pve2:pve2"].style == "link"

        stripped = strip_custom_emojis_from_rich_message(msg)
        assert isinstance(stripped, InputRichMessage)

    # Pagination when > 10 nodes
    many_nodes = [
        {
            "host_id": f"h{i}",
            "host_label": f"PVE-{i:02d}",
            "host_addr": f"10.0.0.{i + 1}",
            "node_name": f"node{i:02d}",
            "node_ref": f"h{i}:node{i:02d}",
            "multi": True,
            "is_online": True,
            "cpu_pct": None,
            "mem_gb": None,
            "maxmem_gb": None,
            "mem_pct": None,
            "uptime": None,
        }
        for i in range(12)
    ]
    msg_p1 = build_proxmox_nodes_rich_message(many_nodes, page=1, page_size=10)
    tables_p1 = [b for b in msg_p1.blocks if isinstance(b, InputRichBlockTable)]
    assert len(tables_p1[0].cells) == 3  # header + 2 nodes on page 1
    assert "pnodes:0" in _extract_callbacks(msg_p1)

    # Empty nodes state
    msg_empty = build_proxmox_nodes_rich_message([])
    assert not any(isinstance(b, InputRichBlockTable) for b in msg_empty.blocks)
    assert any(isinstance(b, InputRichBlockParagraph) for b in msg_empty.blocks)


def test_proxmox_vms_rich_dashboard_tabs_pagination_and_callback_encoding():
    translator.set_lang("ru")
    translator.clear_cache()

    vms = [
        {"vmid": 100, "name": "vpn-eu", "type": "lxc", "status": "running", "cpu": 0.04, "mem": 512 * 1024**2, "maxmem": 2 * 1024**3},
        {"vmid": 101, "name": "opnsense-router-very-long-vm-name", "type": "qemu", "status": "running", "cpu": 0.18, "mem": 3 * 1024**3, "maxmem": 4 * 1024**3},
        {"vmid": 102, "name": "media-stopped", "type": "lxc", "status": "stopped"},
    ]

    msg_all = build_proxmox_vms_rich_message(
        "pve1:pve",
        "PVE-Main / pve",
        vms,
        tab="all",
        page=0,
        make_view_cb=encode_proxmox_vms_cb,
    )
    assert isinstance(msg_all, InputRichMessage)
    tables = [b for b in msg_all.blocks if isinstance(b, InputRichBlockTable)]
    assert len(tables) == 2  # host summary table + VMs table
    assert len(tables[0].cells) == 1  # host row
    assert len(tables[1].cells) == 4  # header + 3 VMs

    cbs = {b.callback_data: b for b in _extract_rich_buttons(msg_all) if b.callback_data}
    assert "main_menu" in cbs
    assert "back_to_nodes" in cbs
    assert cbs["vm_pve1:pve_0_host"].style == "link"
    assert cbs["vm_pve1:pve_100_lxc"].style == "link"
    assert cbs["vm_pve1:pve_101_qemu"].style == "link"
    assert cbs["vm_pve1:pve_102_lxc"].style == "link"
    tab_blocks = [b for b in msg_all.blocks if isinstance(b, InputRichBlockButtons) and len(b.buttons) == 4]
    assert len(tab_blocks) == 1
    assert tab_blocks[0].buttons[0].callback_data == encode_proxmox_vms_cb("pve1:pve", "all", 0)
    assert tab_blocks[0].buttons[0].style == "primary"
    assert tab_blocks[0].buttons[1].style is None

    # Filter tabs: running -> 2 VMs, qemu -> 1 VM
    msg_run = build_proxmox_vms_rich_message("pve1:pve", "PVE-Main / pve", vms, tab="run", make_view_cb=encode_proxmox_vms_cb)
    run_tables = [b for b in msg_run.blocks if isinstance(b, InputRichBlockTable)]
    assert len(run_tables[1].cells) == 3  # header + 2 running
    assert "vm_pve1:pve_102_lxc" not in _extract_callbacks(msg_run)

    msg_qemu = build_proxmox_vms_rich_message("pve1:pve", "PVE-Main / pve", vms, tab="qemu", make_view_cb=encode_proxmox_vms_cb)
    qemu_tables = [b for b in msg_qemu.blocks if isinstance(b, InputRichBlockTable)]
    assert len(qemu_tables[1].cells) == 2  # header + 1 qemu
    assert "vm_pve1:pve_101_qemu" in _extract_callbacks(msg_qemu)
    assert "vm_pve1:pve_100_lxc" not in _extract_callbacks(msg_qemu)

    # Pagination when > 8 VMs
    many_vms = [{"vmid": 200 + i, "name": f"svc-{i}", "type": "lxc", "status": "running"} for i in range(10)]
    msg_pag = build_proxmox_vms_rich_message("pve1:pve", "pve", many_vms, tab="all", page=1, page_size=8, make_view_cb=encode_proxmox_vms_cb)
    pag_tables = [b for b in msg_pag.blocks if isinstance(b, InputRichBlockTable)]
    assert len(pag_tables[1].cells) == 3  # header + 2 remaining on page 1
    assert encode_proxmox_vms_cb("pve1:pve", "all", 0) in _extract_callbacks(msg_pag)

    # Long node_ref callback encoding stays <= 64 UTF-8 bytes and decodes cleanly
    long_ref = "very_long_proxmox_host_identifier:very_long_cluster_node_hostname_01"
    encoded = encode_proxmox_vms_cb(long_ref, "lxc", 2)
    assert len(encoded.encode("utf-8")) <= 64
    assert decode_proxmox_vms_cb(encoded) == (long_ref, "lxc", 2)
    assert decode_proxmox_vms_cb("pvms:r:1:pve2:pve") == ("pve2:pve", "run", 1)
    assert decode_proxmox_vms_cb("pvms:a:0:#missingtoken") is None


def test_proxmox_host_and_vm_status_rich_cards_and_html_fallbacks():
    translator.set_lang("ru")
    translator.clear_cache()

    host_status = {
        "cpuinfo": {"cpus": 8, "model": "AMD Ryzen 7 5800X"},
        "cpu": 0.25,
        "memory": {"used": 4 * 1024**3, "total": 16 * 1024**3},
        "rootfs": {"used": 20 * 1024**3, "total": 100 * 1024**3},
        "swap": {"used": 0, "total": 2 * 1024**3},
        "uptime": 90061,
        "pveversion": "8.2.2",
        "kversion": "Linux 6.8.4-2-pve",
        "loadavg": ["0.42", "0.38", "0.31"],
    }
    host_rich = build_proxmox_host_status_rich_message("pve1:pve", "PVE-Main / pve", host_status, wl_node_key="local")
    assert isinstance(host_rich, InputRichMessage)
    assert any(isinstance(b, InputRichBlockDetails) for b in host_rich.blocks)
    host_cbs = _extract_callbacks(host_rich)
    assert "lxc_auth_pve1:pve_0" in host_cbs
    assert "lxc_ports_pve1:pve_0" in host_cbs
    assert "wl_view:local" in host_cbs
    assert "cmd_reboot_host_confirm_pve1:pve" in host_cbs
    assert "node_pve1:pve" in host_cbs
    assert "<table bordered striped compact>" in get_proxmox_host_status_text("PVE-Main / pve", host_status)

    vm_status = {
        "status": "running",
        "name": "sentinel-panel",
        "cpus": 2,
        "cpu": 0.12,
        "mem": 512 * 1024**2,
        "maxmem": 2 * 1024**3,
        "disk": 3 * 1024**3,
        "maxdisk": 16 * 1024**3,
        "netin": 1024 * 1024,
        "netout": 2048 * 1024,
        "uptime": 3665,
    }
    lxc_rich = build_proxmox_vm_status_rich_message("pve1:pve", "PVE-Main / pve", "104", "lxc", vm_status, wl_key="lxc_104")
    assert isinstance(lxc_rich, InputRichMessage)
    lxc_cbs = _extract_callbacks(lxc_rich)
    assert "cmd_shutdown_pve1:pve_104_lxc" in lxc_cbs
    assert "cmd_stop_pve1:pve_104_lxc" in lxc_cbs
    assert "cmd_reboot_pve1:pve_104_lxc" in lxc_cbs
    assert "lxc_auth_pve1:pve_104" in lxc_cbs
    assert "lxc_ports_pve1:pve_104" in lxc_cbs
    assert "wl_view:lxc_104" in lxc_cbs
    assert "cmd_clone_pve1:pve_104_lxc" in lxc_cbs

    qemu_stopped = build_proxmox_vm_status_rich_message("pve1:pve", "pve", "105", "qemu", {"status": "stopped", "name": "win11"}, wl_key="vm_105")
    qemu_cbs = _extract_callbacks(qemu_stopped)
    assert "cmd_start_pve1:pve_105_qemu" in qemu_cbs
    assert "lxc_auth_pve1:pve_105" not in qemu_cbs
    assert "<table bordered striped compact>" in get_proxmox_vm_status_text("104", "lxc", vm_status)


@pytest.mark.asyncio
async def test_proxmox_handlers_rich_flow_and_fallback():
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

    def _make_cb(data: str):
        cb = AsyncMock(spec=CallbackQuery)
        cb.data = data
        cb.message = MagicMock()
        cb.message.chat.id = 1001
        cb.message.message_id = 2002
        cb.message.edit_text = AsyncMock()
        cb.answer = AsyncMock()
        return cb

    with settings.override(proxmox_hosts_json=hosts_json):
        proxmox_manager.sync_clients()
        try:
            c1 = proxmox_manager.get_client("pve1")
            c2 = proxmox_manager.get_client("pve2")
            c1.get_nodes = MagicMock(return_value=[{"node": "pve", "status": "online", "cpu": 0.1, "mem": 2 * 1024**3, "maxmem": 8 * 1024**3}])
            c2.get_nodes = MagicMock(return_value=[{"node": "pve", "status": "online", "cpu": 0.2, "mem": 4 * 1024**3, "maxmem": 16 * 1024**3}])
            c2.get_vms = MagicMock(return_value=[
                {"vmid": 100, "name": "vpn-us", "status": "running", "type": "lxc", "cpu": 0.05, "mem": 512 * 1024**2, "maxmem": 2 * 1024**3},
                {"vmid": 101, "name": "win-vm", "status": "stopped", "type": "qemu"},
            ])
            c2.get_vm_status = MagicMock(return_value={"status": "running", "name": "vpn-us", "cpu": 0.05, "mem": 512 * 1024**2, "maxmem": 2 * 1024**3, "uptime": 300})

            # 1. proxmox_main -> Rich nodes table
            mock_edit = AsyncMock()
            with patch("modules.proxmox.handlers.nodes.edit_rich_message", mock_edit):
                await process_proxmox_main(_make_cb("proxmox_main"))
                mock_edit.assert_awaited_once()
                nodes_rich = mock_edit.call_args.kwargs["text"]
                assert isinstance(nodes_rich, InputRichMessage)
                assert "node_pve1:pve" in _extract_callbacks(nodes_rich)
                assert "node_pve2:pve" in _extract_callbacks(nodes_rich)

                mock_edit.reset_mock()
                await process_back_to_nodes(_make_cb("back_to_nodes"))
                assert isinstance(mock_edit.call_args.kwargs["text"], InputRichMessage)

                mock_edit.reset_mock()
                await process_nodes_page(_make_cb("pnodes:0"))
                assert isinstance(mock_edit.call_args.kwargs["text"], InputRichMessage)

                # 2. node_pve2:pve -> Rich VMs table
                mock_edit.reset_mock()
                await process_node_select(_make_cb("node_pve2:pve"))
                vms_rich = mock_edit.call_args.kwargs["text"]
                assert isinstance(vms_rich, InputRichMessage)
                vms_cbs = _extract_callbacks(vms_rich)
                assert "vm_pve2:pve_0_host" in vms_cbs
                assert "vm_pve2:pve_100_lxc" in vms_cbs
                assert "vm_pve2:pve_101_qemu" in vms_cbs

                # 3. pvms filter tab -> only running VMs
                mock_edit.reset_mock()
                await process_node_vms_view(_make_cb("pvms:r:0:pve2:pve"))
                run_rich = mock_edit.call_args.kwargs["text"]
                assert "vm_pve2:pve_100_lxc" in _extract_callbacks(run_rich)
                assert "vm_pve2:pve_101_qemu" not in _extract_callbacks(run_rich)

                # Expired token shows alert
                cb_exp = _make_cb("pvms:a:0:#deadbeef0000")
                await process_node_vms_view(cb_exp)
                cb_exp.answer.assert_awaited_once()
                assert cb_exp.answer.call_args.kwargs.get("show_alert") is True

            # 4. vm_pve2:pve_100_lxc -> Rich VM status card
            mock_vm_edit = AsyncMock()
            with patch("modules.proxmox.handlers.vms.edit_rich_message", mock_vm_edit):
                await process_vm_select(_make_cb("vm_pve2:pve_100_lxc"))
                mock_vm_edit.assert_awaited_once()
                assert isinstance(mock_vm_edit.call_args.kwargs["text"], InputRichMessage)

            # 5. Fallback to InlineKeyboardMarkup when edit_rich_message raises
            cb_fb_nodes = _make_cb("proxmox_main")
            with patch("modules.proxmox.handlers.nodes.edit_rich_message", AsyncMock(side_effect=RuntimeError("Rich unsupported"))):
                await process_proxmox_main(cb_fb_nodes)
            cb_fb_nodes.message.edit_text.assert_awaited_once()
            fb_nodes_kb = cb_fb_nodes.message.edit_text.call_args.kwargs["reply_markup"]
            assert isinstance(fb_nodes_kb, InlineKeyboardMarkup)
            assert any(b.callback_data == "node_pve2:pve" for row in fb_nodes_kb.inline_keyboard for b in row)

            cb_fb_vms = _make_cb("node_pve2:pve")
            with patch("modules.proxmox.handlers.nodes.edit_rich_message", AsyncMock(side_effect=RuntimeError("Rich unsupported"))):
                await process_node_select(cb_fb_vms)
            cb_fb_vms.message.edit_text.assert_awaited_once()
            fb_vms_kb = cb_fb_vms.message.edit_text.call_args.kwargs["reply_markup"]
            assert isinstance(fb_vms_kb, InlineKeyboardMarkup)
            assert any(b.callback_data == "vm_pve2:pve_100_lxc" for row in fb_vms_kb.inline_keyboard for b in row)
        finally:
            proxmox_manager.sync_clients()
