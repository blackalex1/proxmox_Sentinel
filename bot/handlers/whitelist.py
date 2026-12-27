import asyncio
import hashlib
import html
import logging
import re
from typing import Any, Dict, List, Optional, Tuple
from aiogram import Router, types, F
from aiogram.filters.command import Command
from aiogram.types import InlineKeyboardMarkup, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

from core.db import get_node_whitelists, get_state_lock, save_node_whitelists
from core.firewall_common import validate_ip_or_port_rule
from core.spectre_client import spectre_manager
from core.messages.keyboards import get_button_text
from core.messages.whitelist import (
    build_whitelist_all_fallback_keyboard,
    build_whitelist_all_rich_message,
    build_whitelist_main_rich_message,
    flatten_whitelist_rules,
    get_whitelist_rule_added_text,
    get_whitelist_text,
    get_whitelist_view_all_table,
    get_whitelist_view_table,
    make_whitelist_rule_token,
)
from core.navigation import build_inline_nav_markup, build_inline_nav_rows
from core.rich import build_inline_button
from core.sender import edit_rich_message, safe_callback_answer, safe_edit_text, send_rich_message

router = Router(name="core_whitelist_router")

_UNDO_MAX_ENTRIES = 50
_RECENT_DELETED_WHITELIST_RULES: Dict[str, Tuple[str, str, str]] = {}


def _remember_deleted_rule(node: str, item_type: str, item: str) -> str:
    token = hashlib.sha256(f"{node}\0{item_type}\0{item}".encode("utf-8")).hexdigest()[:12]
    if len(_RECENT_DELETED_WHITELIST_RULES) >= _UNDO_MAX_ENTRIES:
        oldest_key = next(iter(_RECENT_DELETED_WHITELIST_RULES))
        _RECENT_DELETED_WHITELIST_RULES.pop(oldest_key, None)
    _RECENT_DELETED_WHITELIST_RULES[token] = (node, item_type, item)
    return token


def _build_whitelist_node_keyboard(node: str) -> InlineKeyboardMarkup:
    """Формирует клавиатуру управления правилами узла с единым рядом навигации."""
    rows = [
        [
            build_inline_button(get_whitelist_text("btn_add_ip_port"), callback_data=f"wl_add_ip_port:{node}", style="success"),
            build_inline_button(get_whitelist_text("btn_add_proc"), callback_data=f"wl_add_proc:{node}", style="success"),
        ],
        [
            build_inline_button(get_whitelist_text("btn_delete_rule"), callback_data=f"wl_del_select:{node}", emoji_key="trash", style="danger"),
        ],
    ]
    rows.extend(
        build_inline_nav_rows(
            back_cb="whitelist_main",
            back_text=get_whitelist_text("btn_back_to_nodes_list"),
        )
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def sync_whitelists_to_panels():
    """
    Синхронизирует белые списки с базами данных всех Spectre Panels.
    Отправляет для каждой панели объединение её правил и глобальных правил.
    """
    try:
        whitelists = await get_node_whitelists()
        global_ips = whitelists.get("global", {}).get("ip_ports", [])
        
        for p_key, panel in spectre_manager.iter_panel_items():
            node_ips = whitelists.get(p_key, {}).get("ip_ports", [])
            merged_ips = list(set(global_ips + node_ips))
            
            logging.info("whitelist_sync_sinkhronizatsiya_ip_s_panelyu", len(merged_ips), panel.name)
            success, res = await panel.request("POST", "/api/security/whitelist/sync", json={"ips": merged_ips})
            if success and res.get("success"):
                logging.info("whitelist_sync_panel_successfully_synchronized", panel.name)
            else:
                logging.warning("whitelist_sync_synchronization_error", panel.name, res.get('msg') or res.get('error'))
    except Exception as e:
        logging.error("whitelist_sync_error_during_synchronization", e)

class WhitelistState(StatesGroup):
    waiting_for_ip_port = State()
    waiting_for_process = State()

def _clean_unit_display_name(raw_name: Any, vmid: int) -> str:
    """Убирает дублирующийся префикс 'LXC <vmid> (...)' из отображаемого имени юнита."""
    name_str = str(raw_name or "").strip()
    if not name_str:
        return ""
    m = re.match(rf'^(\[[^\]]+\]\s*)?(?:LXC|VM)\s+{int(vmid)}\s*\((.+)\)$', name_str, flags=re.IGNORECASE)
    if m:
        host_part = (m.group(1) or "").strip()
        inner = m.group(2).strip()
        return f"{host_part} {inner}".strip()
    return name_str


def _format_proxmox_unit_label(hid: str, vmid: int, unit_type: str) -> str:
    from modules.proxmox.api import proxmox_manager
    from modules.proxmox.monitor.state import lxc_name_cache

    client = proxmox_manager.get_client(hid)
    is_qemu = unit_type == "qemu"
    default_name = f"VM {vmid}" if is_qemu else f"LXC {vmid}"
    locale_key = "vm_node" if is_qemu else "lxc_node"
    try:
        raw_name = proxmox_manager.resolve_lxc_display_name(
            hid,
            vmid,
            default=default_name,
            prefer_spectre=(not is_qemu),
            name_cache=lxc_name_cache,
        )
        c_name = _clean_unit_display_name(raw_name, vmid) or default_name
        base = get_whitelist_text(locale_key, vmid=vmid, name=c_name)
        if proxmox_manager.has_multiple_hosts() and client and not str(c_name).startswith("["):
            return f"[{client.display_name}] {base}"
        return base
    except Exception:
        return get_whitelist_text(locale_key, vmid=vmid, name=default_name)


def get_node_label(node: str) -> str:
    from modules.proxmox.api import proxmox_manager

    if node == 'global':
        return get_whitelist_text("global_node")
    elif node == 'router':
        return get_whitelist_text("router_node")
    parsed_host = proxmox_manager.parse_host_node_key(node)
    if parsed_host:
        if not proxmox_manager.has_multiple_hosts() and proxmox_manager.is_local_host(parsed_host):
            return get_whitelist_text("pve_node")
        client = proxmox_manager.get_client(parsed_host)
        h_label = client.display_name if client else parsed_host
        return f"{get_whitelist_text('pve_node')} ({h_label})"
    parsed_unit = proxmox_manager.parse_proxmox_unit_key(node)
    if parsed_unit:
        unit_type, hid, vmid = parsed_unit
        return _format_proxmox_unit_label(hid, vmid, unit_type)
    elif node.startswith("vps_"):
        ip = node.split("_", 1)[1]
        return get_whitelist_text("vps_node", ip=ip)
    return node


async def _collect_whitelist_nodes() -> List[Dict[str, Any]]:
    """Собирает дедуплицированный список узлов для Rich Dashboard и fallback-клавиатуры."""
    from modules.proxmox.api import proxmox_manager
    from modules.proxmox.monitor.state import lxc_name_cache, vm_type_cache

    whitelists = await get_node_whitelists()

    def _make_entry(
        key: str,
        *,
        group: str,
        kind: str,
        label: str,
        table_label: Optional[str] = None,
        emoji_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        wl = whitelists.get(key) or {}
        ip_cnt = len(wl.get("ip_ports") or [])
        proc_cnt = len(wl.get("processes") or [])
        return {
            "key": key,
            "group": group,
            "kind": kind,
            "label": label,
            "table_label": table_label or label,
            "emoji_key": emoji_key,
            "ip_count": ip_cnt,
            "proc_count": proc_cnt,
            "rules_count": ip_cnt + proc_cnt,
        }

    entries: List[Dict[str, Any]] = [
        _make_entry("global", group="system", kind="global", label=get_whitelist_text("global_node")),
        _make_entry("router", group="system", kind="router", label=get_whitelist_text("router_node")),
    ]
    active_nodes = {"global", "router"}

    clients = proxmox_manager.iter_clients()
    multi = len(clients) > 1

    if clients:
        for client in clients:
            h_key = proxmox_manager.storage_host_key(client.host_id)
            active_nodes.add(h_key)
            h_text = f"{get_whitelist_text('pve_node')} ({client.display_name})" if multi else get_whitelist_text("pve_node")
            entries.append(
                _make_entry(h_key, group="system", kind="pve", label=h_text, emoji_key="server")
            )
    else:
        active_nodes.add("local")
        entries.append(
            _make_entry("local", group="system", kind="pve", label=get_whitelist_text("pve_node"), emoji_key="server")
        )

    spectre_lxc_by_key: Dict[str, Tuple[str, Any]] = {}
    for _, p in spectre_manager.iter_panel_items():
        if p.source_type == "vps":
            node_key = f"vps_{p.identifier}"
            active_nodes.add(node_key)
            entries.append(
                _make_entry(
                    node_key,
                    group="system",
                    kind="vps",
                    label=get_whitelist_text("vps_node", ip=p.identifier),
                    emoji_key="globe",
                )
            )
        elif p.source_type == "lxc" and str(p.identifier).isdigit():
            hid = p.pve_host_id or "local"
            node_key = proxmox_manager.lxc_node_key(hid, int(p.identifier))
            spectre_lxc_by_key[node_key] = (hid, p)

    async def _fetch_client_vms(client):
        if not client.proxmox:
            return client, []
        try:
            all_vms = await asyncio.to_thread(client.get_all_vms)
            if not all_vms:
                all_vms = list(await asyncio.to_thread(client.get_all_lxcs) or [])
                all_vms.extend(await asyncio.to_thread(client.get_all_qemu_vms) or [])
            return client, list(all_vms or [])
        except Exception as e:
            logging.debug("Error fetching all LXCs/VMs for whitelist menu (%s): %s", client.host_id, e)
            return client, []

    vm_batches = await asyncio.gather(*(_fetch_client_vms(c) for c in clients)) if clients else []
    for client, all_vms in vm_batches:
        for res in sorted(all_vms, key=lambda x: int(x.get("vmid", 0))):
            vmid = int(res.get("vmid"))
            vm_type = "qemu" if res.get("type") == "qemu" else "lxc"
            if vm_type == "qemu":
                node_key = proxmox_manager.vm_node_key(client.host_id, vmid)
                default_lbl = f"VM {vmid}"
                type_icon, type_tag = "🖥️", "VM"
            else:
                node_key = proxmox_manager.lxc_node_key(client.host_id, vmid)
                default_lbl = f"LXC {vmid}"
                type_icon, type_tag = "📦", "LXC"

            if node_key in active_nodes:
                continue
            active_nodes.add(node_key)

            raw_name = res.get("name") or proxmox_manager.resolve_lxc_display_name(
                client.host_id,
                vmid,
                default=default_lbl,
                name_cache=lxc_name_cache,
            )
            c_name = _clean_unit_display_name(raw_name, vmid) or default_lbl
            panel_badge = " 🛡️" if node_key in spectre_lxc_by_key and "panel" not in c_name.lower() else ""
            status_emoji = "🟢" if res.get("status") == "running" else "⚪️"
            prefix = f"[{client.display_name}] " if multi and not c_name.startswith("[") else ""
            fallback_label = f"{status_emoji} {prefix}{type_icon} {type_tag} {vmid} ({c_name})"
            short_table = f"{status_emoji} {prefix}{type_icon} {vmid} · {c_name}{panel_badge}"
            entries.append(
                _make_entry(
                    node_key,
                    group="workload",
                    kind=vm_type,
                    label=fallback_label,
                    table_label=short_table,
                )
            )

    for node_key, (hid, p) in spectre_lxc_by_key.items():
        if node_key in active_nodes:
            continue
        active_nodes.add(node_key)
        vmid = int(p.identifier)
        clean_p = _clean_unit_display_name(p.name, vmid)
        client = proxmox_manager.get_client(hid)
        h_lbl = client.display_name if client else hid
        prefix = f"[{h_lbl}] " if (multi and not clean_p.startswith("[")) else ""
        lbl = f"📦 {prefix}LXC {vmid} ({clean_p})"
        tbl_lbl = f"🛡️ {prefix}📦 {vmid} · {clean_p}"
        entries.append(
            _make_entry(node_key, group="workload", kind="lxc", label=lbl, table_label=tbl_lbl)
        )

    for cache_key, raw_name in list(lxc_name_cache.items()):
        try:
            hid, vmid = proxmox_manager.parse_trusted_ref(cache_key)
        except (TypeError, ValueError):
            continue
        if vmid == 0:
            continue
        unit_type = vm_type_cache.get(cache_key, "lxc")
        if unit_type == "qemu":
            node_key = proxmox_manager.vm_node_key(hid, vmid)
            type_icon, type_tag = "🖥️", "VM"
        else:
            node_key = proxmox_manager.lxc_node_key(hid, vmid)
            type_icon, type_tag = "📦", "LXC"
        if node_key in active_nodes:
            continue
        active_nodes.add(node_key)
        c_name = _clean_unit_display_name(raw_name, vmid) or f"{type_tag} {vmid}"
        client = proxmox_manager.get_client(hid)
        prefix = f"[{client.display_name}] " if (multi and client and not c_name.startswith("[")) else ""
        entries.append(
            _make_entry(
                node_key,
                group="workload",
                kind=unit_type,
                label=f"{type_icon} {prefix}{type_tag} {vmid} ({c_name})",
                table_label=f"{type_icon} {prefix}{vmid} · {c_name}",
            )
        )

    for node in sorted(whitelists.keys()):
        wl = whitelists.get(node) or {}
        if not (wl.get("ip_ports") or wl.get("processes")) or node in active_nodes:
            continue
        active_nodes.add(node)
        label = get_whitelist_text("offline_label", label=get_node_label(node))
        entries.append(
            _make_entry(node, group="offline", kind="offline", label=label, table_label=label)
        )

    return entries


async def get_node_selection_keyboard() -> InlineKeyboardMarkup:
    entries = await _collect_whitelist_nodes()
    buttons = []
    for entry in entries:
        cb_data = f"wl_view:{entry['key']}"
        if len(cb_data.encode("utf-8")) > 64:
            continue
        buttons.append([
            build_inline_button(entry["label"], callback_data=cb_data, emoji_key=entry.get("emoji_key"))
        ])

    buttons.append([build_inline_button(get_whitelist_text("btn_trusted_containers"), callback_data="wl_trusted_vmids", emoji_key="globe")])
    buttons.append([build_inline_button(get_whitelist_text("btn_show_all"), callback_data="wl_view_all")])
    buttons.extend(build_inline_nav_rows())
    return InlineKeyboardMarkup(inline_keyboard=buttons)


async def _render_whitelist_main(
    chat_id: int,
    *,
    tab: str = "all",
    page: int = 0,
    edit_message_id: Optional[int] = None,
) -> None:
    """Отправляет или редактирует главное меню управления белыми списками (Rich Dashboard + fallback)."""
    from modules.proxmox.monitor.trusted_vmids import get_trusted_vpn_refs_sync

    nodes = await _collect_whitelist_nodes()
    trusted_count = len(get_trusted_vpn_refs_sync())
    rich_msg = build_whitelist_main_rich_message(
        nodes,
        tab=tab,
        page=page,
        trusted_count=trusted_count,
    )
    if rich_msg is not None:
        try:
            if edit_message_id is not None:
                await edit_rich_message(chat_id=chat_id, message_id=edit_message_id, text=rich_msg)
            else:
                await send_rich_message(chat_id=chat_id, text=rich_msg)
            return
        except Exception as e:
            logging.warning("whitelist_rich_main_fallback: %s", e)

    kb = await get_node_selection_keyboard()
    fallback_text = get_whitelist_text("manage_title")
    if edit_message_id is not None:
        await edit_rich_message(
            chat_id=chat_id,
            message_id=edit_message_id,
            text=fallback_text,
            parse_mode="HTML",
            reply_markup=kb,
        )
    else:
        await send_rich_message(
            chat_id=chat_id,
            text=fallback_text,
            parse_mode="HTML",
            reply_markup=kb,
        )


async def _render_whitelist_view_all(
    chat_id: int,
    message_id: int,
    *,
    page: int = 0,
    undo_entry: Optional[Dict[str, str]] = None,
) -> None:
    """Рендерит экран всех правил с удалением (Rich + HTML fallback)."""
    whitelists = await get_node_whitelists()
    rich_msg = build_whitelist_all_rich_message(
        whitelists,
        get_node_label,
        page=page,
        undo_entry=undo_entry,
    )
    if rich_msg is not None:
        try:
            await edit_rich_message(chat_id=chat_id, message_id=message_id, text=rich_msg)
            return
        except Exception as e:
            logging.warning("whitelist_rich_view_all_fallback: %s", e)

    msg_text = get_whitelist_view_all_table(whitelists, get_node_label)
    fallback_kb = build_whitelist_all_fallback_keyboard(
        whitelists,
        get_node_label,
        page=page,
        undo_entry=undo_entry,
    )
    await edit_rich_message(
        chat_id=chat_id,
        message_id=message_id,
        text=msg_text,
        parse_mode="HTML",
        reply_markup=fallback_kb,
    )


@router.message(Command("whitelist"))
async def cmd_whitelist(message: types.Message, state: FSMContext):
    await state.clear()
    await _render_whitelist_main(message.chat.id, tab="all", page=0)


@router.callback_query(F.data == "whitelist_main")
async def cb_whitelist_main(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    if callback.message:
        await _render_whitelist_main(
            callback.message.chat.id,
            tab="all",
            page=0,
            edit_message_id=callback.message.message_id,
        )
    await safe_callback_answer(callback)


@router.callback_query(F.data.startswith("wl_list:"))
async def cb_whitelist_list_tab(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    parts = callback.data.split(":", 2)
    tab = parts[1] if len(parts) > 1 else "all"
    try:
        page = int(parts[2]) if len(parts) > 2 else 0
    except ValueError:
        page = 0

    if callback.message:
        await _render_whitelist_main(
            callback.message.chat.id,
            tab=tab,
            page=page,
            edit_message_id=callback.message.message_id,
        )
    await safe_callback_answer(callback)


@router.callback_query(F.data == "wl_view_all")
async def cb_whitelist_view_all(callback: CallbackQuery):
    if callback.message:
        await _render_whitelist_view_all(
            callback.message.chat.id,
            callback.message.message_id,
            page=0,
        )
    await safe_callback_answer(callback)


@router.callback_query(F.data.startswith("wl_all:"))
async def cb_whitelist_all_page(callback: CallbackQuery):
    try:
        page = int(callback.data.split(":", 1)[1])
    except ValueError:
        page = 0
    if callback.message:
        await _render_whitelist_view_all(
            callback.message.chat.id,
            callback.message.message_id,
            page=page,
        )
    await safe_callback_answer(callback)


@router.callback_query(F.data.startswith("wl_adel:"))
async def cb_whitelist_all_delete(callback: CallbackQuery):
    raw = callback.data.removeprefix("wl_adel:")
    if ":" not in raw:
        await safe_callback_answer(callback, get_whitelist_text("qwl_invalid_callback"), show_alert=True)
        return
    page_str, token = raw.split(":", 1)
    try:
        page = int(page_str)
    except ValueError:
        page = 0

    deleted: Optional[Tuple[str, str, str]] = None
    async with get_state_lock():
        whitelists = await get_node_whitelists()
        for node, wl in whitelists.items():
            if not isinstance(wl, dict):
                continue
            for item_type in ("ip_ports", "processes"):
                items = wl.get(item_type)
                if not isinstance(items, list):
                    continue
                for candidate in list(items):
                    if make_whitelist_rule_token(node, item_type, str(candidate)) == token:
                        items.remove(candidate)
                        deleted = (node, item_type, str(candidate))
                        break
                if deleted:
                    break
            if deleted:
                break
        if deleted:
            await save_node_whitelists(whitelists)
            await sync_whitelists_to_panels()

    if deleted is None:
        await safe_callback_answer(callback, get_whitelist_text("wl_all_not_found_toast"), show_alert=True)
        if callback.message:
            await _render_whitelist_view_all(callback.message.chat.id, callback.message.message_id, page=page)
        return

    node, item_type, item = deleted
    undo_token = _remember_deleted_rule(node, item_type, item)
    node_label = get_node_label(node)
    await safe_callback_answer(
        callback,
        get_whitelist_text("wl_all_deleted_toast", item=item, node=node_label),
    )
    if callback.message:
        await _render_whitelist_view_all(
            callback.message.chat.id,
            callback.message.message_id,
            page=page,
            undo_entry={"token": undo_token, "item": item},
        )


@router.callback_query(F.data.startswith("wl_aundo:"))
async def cb_whitelist_all_undo(callback: CallbackQuery):
    raw = callback.data.removeprefix("wl_aundo:")
    if ":" not in raw:
        await safe_callback_answer(callback, get_whitelist_text("qwl_invalid_callback"), show_alert=True)
        return
    page_str, undo_token = raw.split(":", 1)
    try:
        page = int(page_str)
    except ValueError:
        page = 0

    entry = _RECENT_DELETED_WHITELIST_RULES.pop(undo_token, None)
    if not entry:
        await safe_callback_answer(callback, get_whitelist_text("wl_all_undo_expired_toast"), show_alert=True)
        return

    node, item_type, item = entry
    async with get_state_lock():
        whitelists = await get_node_whitelists()
        if node not in whitelists or not isinstance(whitelists[node], dict):
            whitelists[node] = {"ip_ports": [], "processes": []}
        whitelists[node].setdefault(item_type, [])
        if item not in whitelists[node][item_type]:
            whitelists[node][item_type].append(item)
            await save_node_whitelists(whitelists)
            await sync_whitelists_to_panels()

    await safe_callback_answer(callback, get_whitelist_text("wl_all_undo_success_toast", item=item))
    if callback.message:
        await _render_whitelist_view_all(
            callback.message.chat.id,
            callback.message.message_id,
            page=page,
        )

async def _render_whitelist_node_view(message: Optional[types.Message], node: str) -> None:
    """Обновляет сообщение до карточки просмотра правил выбранного узла."""
    if not message:
        return
    whitelists = await get_node_whitelists()
    wl = whitelists.get(node, {"ip_ports": [], "processes": []})
    text = get_whitelist_view_table(get_node_label(node), wl.get("ip_ports", []), wl.get("processes", []))
    kb = _build_whitelist_node_keyboard(node)
    try:
        await edit_rich_message(
            chat_id=message.chat.id,
            message_id=message.message_id,
            text=text,
            parse_mode="HTML",
            reply_markup=kb,
        )
    except Exception:
        pass


@router.callback_query(F.data.startswith("wl_view:"))
async def cb_whitelist_view(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    node = callback.data.split(":", 1)[1]
    await _render_whitelist_node_view(callback.message, node)
    await safe_callback_answer(callback)


async def _prompt_whitelist_rule_input(
    callback: CallbackQuery,
    state: FSMContext,
    *,
    fsm_state: State,
    title_key: str,
) -> None:
    node = callback.data.split(":", 1)[1]
    await state.update_data(node=node)
    await state.set_state(fsm_state)
    await safe_edit_text(
        callback.message,
        get_whitelist_text(title_key, node_label=get_node_label(node)),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [build_inline_button(get_whitelist_text("btn_cancel"), callback_data=f"wl_view:{node}", emoji_key="cross")]
        ]),
    )
    await safe_callback_answer(callback)


@router.callback_query(F.data.startswith("wl_add_ip_port:"))
async def cb_whitelist_add_ip_port(callback: CallbackQuery, state: FSMContext):
    await _prompt_whitelist_rule_input(
        callback,
        state,
        fsm_state=WhitelistState.waiting_for_ip_port,
        title_key="add_ip_port_title",
    )

@router.message(WhitelistState.waiting_for_ip_port)
async def process_ip_port_input(message: types.Message, state: FSMContext):
    val = message.text.strip()
    data = await state.get_data()
    node = data.get("node")
    
    if not val:
        await message.reply(get_whitelist_text("invalid_input"))
        return

    try:
        val = validate_ip_or_port_rule(val)
    except ValueError:
        await message.reply(get_whitelist_text("invalid_ip_port_format"), parse_mode="HTML")
        return

    async with get_state_lock():
        whitelists = await get_node_whitelists()
        if node not in whitelists:
            whitelists[node] = {"ip_ports": [], "processes": []}

        if val not in whitelists[node]["ip_ports"]:
            whitelists[node]["ip_ports"].append(val)
            await save_node_whitelists(whitelists)
            await sync_whitelists_to_panels()
        
    await state.clear()
    
    # Возвращаемся к просмотру ноды
    wl = whitelists[node]
    text = get_whitelist_rule_added_text(get_node_label(node), wl, is_process=False)
    kb = _build_whitelist_node_keyboard(node)
    await message.answer(text, parse_mode="HTML", reply_markup=kb)

@router.callback_query(F.data.startswith("wl_add_proc:"))
async def cb_whitelist_add_proc(callback: CallbackQuery, state: FSMContext):
    await _prompt_whitelist_rule_input(
        callback,
        state,
        fsm_state=WhitelistState.waiting_for_process,
        title_key="add_proc_title",
    )

@router.message(WhitelistState.waiting_for_process)
async def process_process_input(message: types.Message, state: FSMContext):
    val = message.text.strip().lower()
    data = await state.get_data()
    node = data.get("node")
    
    if not val or not val.isalnum():
        await message.reply(get_whitelist_text("invalid_proc_name"))
        return

    async with get_state_lock():
        whitelists = await get_node_whitelists()
        if node not in whitelists:
            whitelists[node] = {"ip_ports": [], "processes": []}

        if val not in whitelists[node]["processes"]:
            whitelists[node]["processes"].append(val)
            await save_node_whitelists(whitelists)
            await sync_whitelists_to_panels()
        
    await state.clear()
    
    wl = whitelists[node]
    text = get_whitelist_rule_added_text(get_node_label(node), wl, is_process=True)
    kb = _build_whitelist_node_keyboard(node)
    await message.answer(text, parse_mode="HTML", reply_markup=kb)

@router.callback_query(F.data.startswith("wl_del_select:"))
async def cb_whitelist_del_select(
    callback: CallbackQuery,
    answer_callback: bool = True,
    node: Optional[str] = None,
    after_delete: bool = False,
):
    if node is None:
        node = callback.data.split(":", 1)[1]

    whitelists = await get_node_whitelists()
    wl = whitelists.get(node, {"ip_ports": [], "processes": []})

    ip_ports = wl.get("ip_ports", [])
    processes = wl.get("processes", [])

    if not ip_ports and not processes:
        if after_delete:
            await _render_whitelist_node_view(callback.message, node)
        if answer_callback:
            await safe_callback_answer(callback, get_whitelist_text("empty_whitelist_err"), show_alert=True)
        return

    buttons = []

    for item in ip_ports:
        buttons.append([build_inline_button(get_whitelist_text("btn_del_ip", item=item), callback_data=f"wl_del_item:{node}:ip_ports:{item}", emoji_key="trash", style="danger")])
    for item in processes:
        buttons.append([build_inline_button(get_whitelist_text("btn_del_proc", item=item), callback_data=f"wl_del_item:{node}:processes:{item}", emoji_key="trash", style="danger")])

    buttons.extend(
        build_inline_nav_rows(
            back_cb=f"wl_view:{node}",
            back_text=get_whitelist_text("btn_back_to_view"),
        )
    )
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)

    try:
        await safe_edit_text(
            callback.message,
            get_whitelist_text("del_rule_title", node_label=html.escape(get_node_label(node))),
            reply_markup=kb,
            recreate_on_no_text=True,
        )
    except Exception:
        pass
    if answer_callback:
        await safe_callback_answer(callback)

@router.callback_query(F.data.startswith("wl_del_item:"))
async def cb_whitelist_del_item(callback: CallbackQuery):
    raw = callback.data.removeprefix("wl_del_item:")
    if ":ip_ports:" in raw:
        node, item = raw.split(":ip_ports:", 1)
        item_type = "ip_ports"
    elif ":processes:" in raw:
        node, item = raw.split(":processes:", 1)
        item_type = "processes"
    else:
        parts = raw.split(":", 2)
        if len(parts) >= 3:
            node, item_type, item = parts[0], parts[1], parts[2]
        else:
            return

    answered = False
    async with get_state_lock():
        whitelists = await get_node_whitelists()
        if node in whitelists and item_type in whitelists[node]:
            if item in whitelists[node][item_type]:
                whitelists[node][item_type].remove(item)
                await save_node_whitelists(whitelists)
                await sync_whitelists_to_panels()
                await safe_callback_answer(callback, get_whitelist_text("del_success_alert", item=item), show_alert=True)
                answered = True

    # Обновляем меню выбора удаления с явным node (т.к. callback.data содержит wl_del_item:...)
    await cb_whitelist_del_select(callback, answer_callback=not answered, node=node, after_delete=True)


# --- SLASH COMMANDS HANDLERS ---

@router.message(Command("whitelist_add"))
async def cmd_whitelist_add_cli(message: types.Message):
    args = message.text.split(maxsplit=2)
    if len(args) < 2:
        await message.reply(get_whitelist_text("cli_add_help"), parse_mode="HTML")
        return
        
    val = args[1].strip()
    node = args[2].strip() if len(args) > 2 else "global"

    try:
        val = validate_ip_or_port_rule(val)
    except ValueError:
        await message.reply(get_whitelist_text("cli_invalid_ip_port"))
        return

    added = False
    async with get_state_lock():
        whitelists = await get_node_whitelists()
        if node not in whitelists:
            whitelists[node] = {"ip_ports": [], "processes": []}

        if val not in whitelists[node]["ip_ports"]:
            whitelists[node]["ip_ports"].append(val)
            await save_node_whitelists(whitelists)
            await sync_whitelists_to_panels()
            added = True
    if added:
        await message.reply(get_whitelist_text("cli_added_ip_port", val=val, label=get_node_label(node)), parse_mode="HTML")
    else:
        await message.reply(get_whitelist_text("cli_rule_exists", val=val, label=get_node_label(node)), parse_mode="HTML")

@router.message(Command("whitelist_process"))
async def cmd_whitelist_process_cli(message: types.Message):
    args = message.text.split(maxsplit=2)
    if len(args) < 2:
        await message.reply(get_whitelist_text("cli_proc_help"), parse_mode="HTML")
        return
        
    val = args[1].strip().lower()
    node = args[2].strip() if len(args) > 2 else "global"
    
    if not val or not val.isalnum():
        await message.reply(get_whitelist_text("cli_invalid_proc"))
        return
        
    added = False
    async with get_state_lock():
        whitelists = await get_node_whitelists()
        if node not in whitelists:
            whitelists[node] = {"ip_ports": [], "processes": []}

        if val not in whitelists[node]["processes"]:
            whitelists[node]["processes"].append(val)
            await save_node_whitelists(whitelists)
            await sync_whitelists_to_panels()
            added = True
    if added:
        await message.reply(get_whitelist_text("cli_added_proc", val=val, label=get_node_label(node)), parse_mode="HTML")
    else:
        await message.reply(get_whitelist_text("cli_proc_exists", val=val, label=get_node_label(node)), parse_mode="HTML")


@router.callback_query(F.data.startswith("qwl:"))
async def cb_quick_whitelist(callback: CallbackQuery):
    try:
        raw = callback.data.removeprefix("qwl:")
        if ":ip:" in raw:
            node, val = raw.split(":ip:", 1)
            wl_type = "ip"
        elif ":ipport:" in raw:
            node, val = raw.split(":ipport:", 1)
            wl_type = "ipport"
        else:
            parts = raw.split(":", 2)
            if len(parts) >= 3:
                node, wl_type, val = parts[0], parts[1], parts[2]
            else:
                await safe_callback_answer(callback, get_whitelist_text("qwl_invalid_callback"), show_alert=True)
                return
        
        # Если тип ipport, val содержит ip:port. Если тип ip, val содержит ip.
        added = False
        async with get_state_lock():
            whitelists = await get_node_whitelists()
            if node not in whitelists:
                whitelists[node] = {"ip_ports": [], "processes": []}

            if val not in whitelists[node]["ip_ports"]:
                whitelists[node]["ip_ports"].append(val)
                await save_node_whitelists(whitelists)
                await sync_whitelists_to_panels()
                added = True

        if added:
            await safe_callback_answer(callback, get_whitelist_text("qwl_added_success", label=get_node_label(node), val=val), show_alert=True)
            
            orig_text = callback.message.html_text or callback.message.text or ""
            new_text = f"{orig_text}" + get_whitelist_text("qwl_added_msg", label=get_node_label(node), val=val)
            try:
                await safe_edit_text(callback.message, new_text, reply_markup=None, text_as_kwarg=True)
            except Exception:
                pass
        else:
            await safe_callback_answer(callback, get_whitelist_text("qwl_already_whitelisted", label=get_node_label(node)), show_alert=True)
            try:
                await callback.message.edit_reply_markup(reply_markup=None)
            except Exception:
                pass
    except Exception as e:
        logging.error("error_during_quick_white-listing", e)
        await safe_callback_answer(callback, get_whitelist_text("qwl_save_error"), show_alert=True)


from handlers.trusted_lxc import (  # noqa: E402, F401
    cb_add_trusted_vmid_manual,
    cb_add_trusted_vmid_select,
    cb_copy_ip,
    cb_quick_block_ip,
    cb_trust_lxc,
    cb_trust_lxc_menu,
    cb_untrust_lxc,
    cb_whitelist_trusted_vmids,
    process_trusted_vmid_input,
)
