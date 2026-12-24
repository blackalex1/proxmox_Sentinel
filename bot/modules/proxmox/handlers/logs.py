import logging
from aiogram import Router, types, F
from aiogram.types import CallbackQuery
from core.messages.keyboards import get_button_text
from core.messages.proxmox import (
    get_proxmox_auth_logs_page_text,
    get_proxmox_auth_logs_title,
    get_proxmox_btn_text,
    get_proxmox_error_text,
    get_proxmox_toast_text,
    get_proxmox_traffic_page_text,
)
from core.navigation import build_inline_nav_markup
from core.sender import safe_callback_answer, safe_edit_text

router = Router(name="proxmox_logs_router")

async def _render_auth_logs_page(
    callback: CallbackQuery,
    history,
    title_text: str,
    kb,
    error_key: str,
) -> None:
    """Формирует и отображает страницу истории авторизаций LXC или VPS."""
    try:
        text = get_proxmox_auth_logs_page_text(title_text, history)
        _, modified = await safe_edit_text(callback.message, text, reply_markup=kb)
        if modified:
            await safe_callback_answer(callback)
        else:
            await safe_callback_answer(callback, get_proxmox_toast_text("log_actual"))
    except Exception as e:
        await safe_callback_answer(callback, get_proxmox_error_text(error_key, e), show_alert=True)


@router.callback_query(F.data.startswith("lxc_auth_"))
async def process_lxc_auth_logs(callback: CallbackQuery):
    try:
        data = callback.data[len("lxc_auth_"):]
        node_ref, vmid_str = data.rsplit("_", 1)
        vmid = int(vmid_str)
    except Exception as e:
        try:
            await callback.answer(get_proxmox_error_text("log_error", e), show_alert=True)
        except Exception:
            pass
        return

    from modules.proxmox.api import proxmox_manager
    from modules.proxmox.monitor.state import lxc_auth_history, lxc_name_cache
    client, real_node = proxmox_manager.parse_node_ref(node_ref)
    hid = client.host_id if client else None
    s_key = proxmox_manager.state_key(hid, vmid)
    display_node = f"{client.display_name} / {real_node}" if (client and proxmox_manager.has_multiple_hosts()) else real_node
    name = proxmox_manager.resolve_lxc_display_name(
        hid,
        vmid,
        default=get_proxmox_btn_text("host_label_default") if vmid == 0 else "Unknown",
        name_cache=lxc_name_cache,
    )
    history = lxc_auth_history.get(s_key, [])
    if vmid == 0:
        title_text = get_proxmox_auth_logs_title("host", node_name=display_node)
    else:
        title_text = get_proxmox_auth_logs_title("lxc", vmid=vmid, name=name)

    back_type = 'host' if vmid == 0 else 'lxc'
    kb = build_inline_nav_markup(
        refresh_cb=f"lxc_auth_{node_ref}_{vmid}",
        refresh_text=get_proxmox_btn_text("refresh_log_btn"),
        back_cb=f"vm_{node_ref}_{vmid}_{back_type}",
        back_text=get_proxmox_btn_text("back_to_vm_btn"),
        include_menu=False,
    )
    await _render_auth_logs_page(callback, history, title_text, kb, error_key="log_error")

@router.callback_query(F.data.startswith("lxc_ports_"))
async def process_lxc_port_traffic(callback: CallbackQuery):
    try:
        # callback.data looks like "lxc_ports_{node_ref}_{vmid}"
        data = callback.data[len("lxc_ports_"):]
        node_ref, vmid_str = data.rsplit("_", 1)
        vmid = int(vmid_str)

        from modules.proxmox.api import proxmox_manager
        from modules.proxmox.monitor.state import lxc_traffic_history, lxc_name_cache
        client, real_node = proxmox_manager.parse_node_ref(node_ref)
        hid = client.host_id if client else None
        s_key = proxmox_manager.state_key(hid, vmid)
        display_node = f"{client.display_name} / {real_node}" if (client and proxmox_manager.has_multiple_hosts()) else real_node
        name = proxmox_manager.resolve_lxc_display_name(
            hid,
            vmid,
            default=get_proxmox_btn_text("host_label_default") if vmid == 0 else "Unknown",
            name_cache=lxc_name_cache,
        )
        history = lxc_traffic_history.get(s_key, [])

        text = get_proxmox_traffic_page_text(vmid, display_node, name, history)

        back_type = 'host' if vmid == 0 else 'lxc'
        kb = build_inline_nav_markup(
            refresh_cb=f"lxc_ports_{node_ref}_{vmid}",
            refresh_text=get_proxmox_btn_text("refresh_traffic_btn"),
            back_cb=f"vm_{node_ref}_{vmid}_{back_type}",
            back_text=get_proxmox_btn_text("back_to_vm_btn"),
            include_menu=False,
        )
        
        _, modified = await safe_edit_text(callback.message, text, reply_markup=kb)
        if modified:
            await safe_callback_answer(callback)
        else:
            await safe_callback_answer(callback, get_proxmox_toast_text("traffic_actual"))
    except Exception as e:
        await safe_callback_answer(callback, get_proxmox_error_text("traffic_error", e), show_alert=True)

@router.callback_query(F.data.startswith("vps_auth_"))
async def process_vps_auth_logs(callback: CallbackQuery):
    server_ip = callback.data[len("vps_auth_"):]

    from modules.proxmox.monitor.state import lxc_auth_history
    from core.spectre_client.manager import spectre_manager

    history = lxc_auth_history.get(server_ip, [])
    title_text = get_proxmox_auth_logs_title("vps", server_ip=server_ip)

    panel_key = None
    for p_key, p in spectre_manager.iter_panel_items():
        if p.source_type == 'vps' and p.identifier == server_ip:
            panel_key = p_key
            break

    kb = build_inline_nav_markup(
        refresh_cb=f"vps_auth_{server_ip}",
        refresh_text=get_proxmox_btn_text("refresh_log_btn"),
        back_cb=f"spectre_menu:{panel_key}" if panel_key else None,
        back_text=get_proxmox_btn_text("back_to_panel_btn") if panel_key else None,
        include_menu=not bool(panel_key),
    )
    await _render_auth_logs_page(callback, history, title_text, kb, error_key="log_vps_error")
