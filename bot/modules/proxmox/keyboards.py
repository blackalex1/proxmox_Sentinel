import asyncio
from aiogram.types import InlineKeyboardMarkup
from modules.proxmox.api import proxmox, proxmox_manager
from core.messages.proxmox import get_proxmox_btn_text
from core.rich import build_inline_button


def _build_node_keyboard(nodes_or_pairs) -> InlineKeyboardMarkup:
    buttons = []
    multi = proxmox_manager.has_multiple_hosts()
    for item in (nodes_or_pairs or []):
        if isinstance(item, tuple) and len(item) == 2:
            client, node = item
            host_id = client.host_id
            host_label = client.display_name
        else:
            node = item
            primary = proxmox_manager.get_primary_client()
            host_id = primary.host_id if primary else "local"
            host_label = primary.display_name if primary else "Proxmox VE"
        node_name = node['node']
        is_online = node.get('status') == "online"
        status = "🟢" if is_online else "🔴"
        label = f"{status} [{host_label}] {node_name}" if multi else f"{status} {node_name}"
        node_ref = proxmox_manager.make_node_ref(host_id, node_name)
        buttons.append([build_inline_button(label, callback_data=f"node_{node_ref}")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_node_keyboard() -> InlineKeyboardMarkup:
    """Главная клавиатура: список нод со всех хостов Proxmox."""
    pairs = []
    for client in proxmox_manager.iter_clients():
        for node in (client.get_nodes() or []):
            pairs.append((client, node))
    return _build_node_keyboard(pairs)


async def get_node_keyboard_async() -> InlineKeyboardMarkup:
    """Асинхронная главная клавиатура: параллельный опрос нод со всех Proxmox-хостов."""
    clients = proxmox_manager.iter_clients()
    results = await asyncio.gather(
        *(asyncio.to_thread(c.get_nodes) for c in clients),
        return_exceptions=True,
    )
    pairs = []
    for client, res in zip(clients, results):
        if isinstance(res, list):
            for node in res:
                pairs.append((client, node))
    return _build_node_keyboard(pairs)


def _build_vms_keyboard(node_ref: str, vms) -> InlineKeyboardMarkup:
    buttons = []

    buttons.append([build_inline_button(
        get_proxmox_btn_text("host_label"),
        callback_data=f"vm_{node_ref}_0_host",
        style="primary",
    )])

    for vm in sorted((vms or []), key=lambda x: x.get('vmid', 0)):
        status = "🟢" if vm.get('status') == "running" else "🔴"
        vmid = vm.get('vmid')
        name = vm.get('name', 'Unknown')
        vm_type = 'lxc' if vm.get('type') == 'lxc' else 'qemu'
        type_icon = "📦" if vm_type == 'lxc' else "🖥"

        buttons.append([build_inline_button(
            f"{status} {type_icon} {vmid}: {name}",
            callback_data=f"vm_{node_ref}_{vmid}_{vm_type}",
        )])

    buttons.append([build_inline_button(get_proxmox_btn_text("back_to_nodes"), callback_data="back_to_nodes")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_vms_keyboard(node_ref: str) -> InlineKeyboardMarkup:
    """Клавиатура: список ВМ на выбранной ноде."""
    client, real_node = proxmox_manager.parse_node_ref(node_ref)
    vms = client.get_vms(real_node) if client else proxmox.get_vms(real_node)
    return _build_vms_keyboard(node_ref, vms)


async def get_vms_keyboard_async(node_ref: str) -> InlineKeyboardMarkup:
    """Асинхронная клавиатура: список ВМ на выбранной ноде без блокировки event loop."""
    client, real_node = proxmox_manager.parse_node_ref(node_ref)
    vms = await asyncio.to_thread(client.get_vms, real_node) if client else []
    return _build_vms_keyboard(node_ref, vms)


def get_vm_control_keyboard(node_ref: str, vmid: str, vm_type: str, is_running: bool) -> InlineKeyboardMarkup:
    """Клавиатура: Управление конкретной ВМ / LXC / Хостом."""
    buttons = []
    client, _real_node = proxmox_manager.parse_node_ref(node_ref)
    host_id = client.host_id if client else "local"

    if vm_type == 'host' or str(vmid) == '0':
        wl_node_key = proxmox_manager.storage_host_key(host_id)
        buttons.append([
            build_inline_button(get_proxmox_btn_text("host_logs_btn"), callback_data=f"lxc_auth_{node_ref}_{vmid}", emoji_key="lock"),
            build_inline_button(get_proxmox_btn_text("host_traffic_btn"), callback_data=f"lxc_ports_{node_ref}_{vmid}", emoji_key="globe"),
        ])
        buttons.append([
            build_inline_button(get_proxmox_btn_text("wl_ips_btn"), callback_data=f"wl_view:{wl_node_key}", emoji_key="gear")
        ])
        buttons.append([build_inline_button(get_proxmox_btn_text("reboot_host_btn"), callback_data=f"cmd_reboot_host_confirm_{node_ref}", emoji_key="refresh", style="danger")])
        buttons.append([build_inline_button(get_proxmox_btn_text("refresh_status_btn"), callback_data=f"vm_{node_ref}_{vmid}_host", emoji_key="refresh", style="primary")])
        buttons.append([build_inline_button(get_proxmox_btn_text("back_to_vms_btn"), callback_data=f"node_{node_ref}")])
        return InlineKeyboardMarkup(inline_keyboard=buttons)

    if is_running:
        buttons.append([
            build_inline_button(get_proxmox_btn_text("shutdown_btn"), callback_data=f"cmd_shutdown_{node_ref}_{vmid}_{vm_type}", style="danger"),
            build_inline_button(get_proxmox_btn_text("stop_btn"), callback_data=f"cmd_stop_{node_ref}_{vmid}_{vm_type}", style="danger"),
        ])
        buttons.append([build_inline_button(get_proxmox_btn_text("reboot_btn"), callback_data=f"cmd_reboot_{node_ref}_{vmid}_{vm_type}", emoji_key="refresh", style="danger")])
    else:
        buttons.append([build_inline_button(get_proxmox_btn_text("start_btn"), callback_data=f"cmd_start_{node_ref}_{vmid}_{vm_type}", emoji_key="play", style="success")])

    if vm_type == 'lxc' and is_running:
        buttons.append([
            build_inline_button(get_proxmox_btn_text("auth_logs_btn"), callback_data=f"lxc_auth_{node_ref}_{vmid}", emoji_key="lock"),
            build_inline_button(get_proxmox_btn_text("ports_traffic_btn"), callback_data=f"lxc_ports_{node_ref}_{vmid}", emoji_key="globe"),
        ])

    if vm_type in ('lxc', 'qemu'):
        if vm_type == 'lxc':
            wl_key = proxmox_manager.lxc_node_key(host_id, int(vmid)) if str(vmid).isdigit() else f"lxc_{vmid}"
        else:
            wl_key = proxmox_manager.vm_node_key(host_id, int(vmid)) if str(vmid).isdigit() else f"vm_{vmid}"
        buttons.append([
            build_inline_button(get_proxmox_btn_text("wl_ips_btn"), callback_data=f"wl_view:{wl_key}", emoji_key="gear")
        ])

    buttons.append([build_inline_button(get_proxmox_btn_text("refresh_status_btn"), callback_data=f"vm_{node_ref}_{vmid}_{vm_type}", emoji_key="refresh", style="primary")])
    buttons.append([build_inline_button(get_proxmox_btn_text("clone_btn"), callback_data=f"cmd_clone_{node_ref}_{vmid}_{vm_type}")])
    buttons.append([build_inline_button(get_proxmox_btn_text("back_to_vms_btn"), callback_data=f"node_{node_ref}")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)
