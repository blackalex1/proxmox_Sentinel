import asyncio
import hashlib
from typing import Any, Dict, List, Optional, Tuple
from aiogram.types import InlineKeyboardMarkup
from modules.proxmox.api import proxmox, proxmox_manager
from core.messages.proxmox import get_proxmox_btn_text
from core.navigation import build_inline_nav_rows
from core.rich import build_inline_button

_TAB_TO_CODE = {"all": "a", "run": "r", "lxc": "l", "qemu": "q"}
_CODE_TO_TAB = {v: k for k, v in _TAB_TO_CODE.items()}
_NODE_REF_TOKENS: Dict[str, str] = {}
_MAX_NODE_REF_TOKENS = 128


def _is_real_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _extract_host_addr(raw_host: Optional[str]) -> str:
    """Извлекает хост/IP без порта для компактного отображения."""
    raw = str(raw_host or "").strip()
    if not raw:
        return ""
    if raw.startswith("[") and "]" in raw:
        return raw[1:].split("]", 1)[0]
    if raw.count(":") == 1:
        return raw.split(":", 1)[0]
    return raw


def encode_proxmox_vms_cb(node_ref: str, tab: str = "all", page: int = 0) -> str:
    """Кодирует callback_data для фильтрации и пагинации списка ВМ (<= 64 байт UTF-8)."""
    tab_code = _TAB_TO_CODE.get(tab, "a")
    eff_page = max(0, int(page))
    candidate = f"pvms:{tab_code}:{eff_page}:{node_ref}"
    if len(candidate.encode("utf-8")) <= 64:
        return candidate

    token = hashlib.sha256(str(node_ref).encode("utf-8")).hexdigest()[:12]
    if len(_NODE_REF_TOKENS) >= _MAX_NODE_REF_TOKENS and token not in _NODE_REF_TOKENS:
        _NODE_REF_TOKENS.pop(next(iter(_NODE_REF_TOKENS)), None)
    _NODE_REF_TOKENS[token] = node_ref
    return f"pvms:{tab_code}:{eff_page}:#{token}"


def decode_proxmox_vms_cb(data: str) -> Optional[Tuple[str, str, int]]:
    """Декодирует callback_data вида `pvms:<tab>:<page>:<node_ref|#token>`."""
    if not isinstance(data, str) or not data.startswith("pvms:"):
        return None
    payload = data.removeprefix("pvms:")
    parts = payload.split(":", 2)
    if len(parts) != 3:
        return None
    tab_code, page_str, raw_ref = parts
    tab = _CODE_TO_TAB.get(tab_code)
    if tab is None:
        return None
    try:
        page = max(0, int(page_str))
    except ValueError:
        page = 0

    if raw_ref.startswith("#"):
        resolved = _NODE_REF_TOKENS.get(raw_ref[1:])
        if not resolved:
            return None
        return resolved, tab, page

    if not raw_ref:
        return None
    return raw_ref, tab, page


def _build_node_entry(client: Any, node: Dict[str, Any], multi: bool) -> Dict[str, Any]:
    """Нормализует данные ноды Proxmox для Rich Dashboard и fallback-клавиатуры."""
    if client is not None:
        host_id = client.host_id
        host_label = client.display_name
        host_addr = _extract_host_addr(getattr(client, "host", ""))
    else:
        primary = proxmox_manager.get_primary_client()
        host_id = primary.host_id if primary else "local"
        host_label = primary.display_name if primary else "Proxmox VE"
        host_addr = _extract_host_addr(getattr(primary, "host", "")) if primary else ""

    node_name = str(node.get("node") or "unknown")
    is_online = node.get("status") == "online"
    node_ref = proxmox_manager.make_node_ref(host_id, node_name)

    cpu_raw = node.get("cpu")
    mem_raw = node.get("mem")
    maxmem_raw = node.get("maxmem")
    uptime_raw = node.get("uptime")

    cpu_pct = max(0.0, float(cpu_raw) * 100.0) if _is_real_number(cpu_raw) else None
    has_mem = _is_real_number(maxmem_raw) and float(maxmem_raw) > 0
    mem_gb = max(0.0, float(mem_raw) / (1024**3)) if (has_mem and _is_real_number(mem_raw)) else None
    maxmem_gb = float(maxmem_raw) / (1024**3) if has_mem else None
    mem_pct = ((float(mem_raw) / float(maxmem_raw)) * 100.0) if (has_mem and _is_real_number(mem_raw)) else None
    uptime = int(uptime_raw) if _is_real_number(uptime_raw) else None

    return {
        "host_id": host_id,
        "host_label": host_label,
        "host_addr": host_addr,
        "node_name": node_name,
        "node_ref": node_ref,
        "multi": multi,
        "is_online": is_online,
        "cpu_pct": cpu_pct,
        "mem_gb": mem_gb,
        "maxmem_gb": maxmem_gb,
        "mem_pct": mem_pct,
        "uptime": uptime,
    }


async def collect_proxmox_nodes_async() -> List[Dict[str, Any]]:
    """Параллельно опрашивает ноды со всех Proxmox-хостов и возвращает нормализованный список."""
    clients = proxmox_manager.iter_clients()
    multi = proxmox_manager.has_multiple_hosts()
    results = await asyncio.gather(
        *(asyncio.to_thread(c.get_nodes) for c in clients),
        return_exceptions=True,
    )
    entries: List[Dict[str, Any]] = []
    for client, res in zip(clients, results):
        if isinstance(res, list):
            for node in res:
                if isinstance(node, dict) and node.get("node"):
                    entries.append(_build_node_entry(client, node, multi))
    return entries


async def collect_node_vms_async(node_ref: str) -> Tuple[Any, str, str, List[Dict[str, Any]]]:
    """Возвращает (client, real_node, display_node, vms) для выбранной ноды Proxmox."""
    client, real_node = proxmox_manager.parse_node_ref(node_ref)
    display_node = (
        f"{client.display_name} / {real_node}"
        if (client and proxmox_manager.has_multiple_hosts())
        else real_node
    )
    api_client = client or proxmox
    vms = await asyncio.to_thread(api_client.get_vms, real_node)
    return client, real_node, display_node, list(vms or [])


def _build_node_keyboard(nodes_or_pairs) -> InlineKeyboardMarkup:
    buttons = []
    multi = proxmox_manager.has_multiple_hosts()
    for item in (nodes_or_pairs or []):
        if isinstance(item, dict) and "node_ref" in item:
            entry = item
        elif isinstance(item, tuple) and len(item) == 2:
            entry = _build_node_entry(item[0], item[1], multi)
        else:
            entry = _build_node_entry(None, item, multi)
        status = "🟢" if entry["is_online"] else "🔴"
        label = (
            f"{status} [{entry['host_label']}] {entry['node_name']}"
            if entry["multi"]
            else f"{status} {entry['node_name']}"
        )
        buttons.append([build_inline_button(label, callback_data=f"node_{entry['node_ref']}")])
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
    entries = await collect_proxmox_nodes_async()
    return _build_node_keyboard(entries)


def _build_vms_keyboard(node_ref: str, vms) -> InlineKeyboardMarkup:
    buttons = []

    buttons.append([build_inline_button(
        get_proxmox_btn_text("host_label"),
        callback_data=f"vm_{node_ref}_0_host",
        style="primary",
    )])

    for vm in sorted((vms or []), key=lambda x: int(x.get("vmid", 0) or 0)):
        status = "🟢" if vm.get('status') == "running" else "🔴"
        vmid = vm.get('vmid')
        name = vm.get('name', 'Unknown')
        vm_type = 'lxc' if vm.get('type') == 'lxc' else 'qemu'
        type_icon = "📦" if vm_type == 'lxc' else "🖥"

        buttons.append([build_inline_button(
            f"{status} {type_icon} {vmid}: {name}",
            callback_data=f"vm_{node_ref}_{vmid}_{vm_type}",
        )])

    buttons.extend(
        build_inline_nav_rows(
            refresh_cb=f"node_{node_ref}",
            back_cb="back_to_nodes",
            back_text=get_proxmox_btn_text("back_to_nodes_short"),
        )
    )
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


def get_vm_control_keyboard(
    node_ref: str,
    vmid: str,
    vm_type: str,
    is_running: bool,
    *,
    ram_warn_muted: bool = False,
) -> InlineKeyboardMarkup:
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
    if vm_type in ('lxc', 'qemu'):
        ram_warn_cb = f"rwcard_{node_ref}_{vmid}_{vm_type}"
        if len(ram_warn_cb.encode("utf-8")) <= 64:
            buttons.append([build_inline_button(
                get_proxmox_btn_text("ram_warn_btn_off" if ram_warn_muted else "ram_warn_btn_on"),
                callback_data=ram_warn_cb,
                style="primary" if ram_warn_muted else None,
            )])
    buttons.append([build_inline_button(get_proxmox_btn_text("back_to_vms_btn"), callback_data=f"node_{node_ref}")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)
