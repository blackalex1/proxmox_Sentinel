import asyncio
import html
import logging
from typing import Optional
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
    get_whitelist_rule_added_text,
    get_whitelist_text,
    get_whitelist_view_all_table,
    get_whitelist_view_table,
)
from core.navigation import build_inline_nav_markup, build_inline_nav_rows
from core.rich import build_inline_button
from core.sender import edit_rich_message, safe_callback_answer, safe_edit_text

router = Router(name="core_whitelist_router")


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

def _format_proxmox_unit_label(hid: str, vmid: int, unit_type: str) -> str:
    from modules.proxmox.api import proxmox_manager
    from modules.proxmox.monitor.state import lxc_name_cache

    client = proxmox_manager.get_client(hid)
    is_qemu = unit_type == "qemu"
    default_name = f"VM {vmid}" if is_qemu else f"LXC {vmid}"
    locale_key = "vm_node" if is_qemu else "lxc_node"
    try:
        c_name = proxmox_manager.resolve_lxc_display_name(
            hid,
            vmid,
            default=default_name,
            prefer_spectre=(not is_qemu),
            name_cache=lxc_name_cache,
        )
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

async def get_node_selection_keyboard() -> InlineKeyboardMarkup:
    from modules.proxmox.api import proxmox_manager
    from modules.proxmox.monitor.state import lxc_name_cache, vm_type_cache

    clients = proxmox_manager.iter_clients()
    multi = len(clients) > 1

    buttons = [
        [build_inline_button(get_whitelist_text("global_node"), callback_data="wl_view:global", emoji_key="globe")],
        [build_inline_button(get_whitelist_text("router_node"), callback_data="wl_view:router")],
    ]

    # Получаем все правила из БД, чтобы отобразить даже выключенные/офлайн ноды
    whitelists = await get_node_whitelists()
    nodes_with_rules = set()
    for k, v in whitelists.items():
        if v.get("ip_ports") or v.get("processes"):
            nodes_with_rules.add(k)

    active_nodes = {'global', 'router'}
    if clients:
        for client in clients:
            h_key = proxmox_manager.storage_host_key(client.host_id)
            active_nodes.add(h_key)
            h_text = f"{get_whitelist_text('pve_node')} ({client.display_name})" if multi else get_whitelist_text("pve_node")
            buttons.append([build_inline_button(h_text, callback_data=f"wl_view:{h_key}", emoji_key="server")])
    else:
        active_nodes.add('local')
        buttons.append([build_inline_button(get_whitelist_text("pve_node"), callback_data="wl_view:local", emoji_key="server")])

    # Добавляем обнаруженные панели Spectre / VPS
    for p_key, p in spectre_manager.iter_panel_items():
        if p.source_type == 'lxc':
            hid = p.pve_host_id or "local"
            node_key = proxmox_manager.lxc_node_key(hid, int(p.identifier))
            active_nodes.add(node_key)
            lbl = get_whitelist_text("lxc_node", vmid=p.identifier, name=p.name)
            if multi and not str(p.name).startswith("["):
                client = proxmox_manager.get_client(hid)
                h_lbl = client.display_name if client else hid
                lbl = f"[{h_lbl}] {lbl}"
            buttons.append([build_inline_button(lbl, callback_data=f"wl_view:{node_key}")])
        elif p.source_type == 'vps':
            node_key = f"vps_{p.identifier}"
            active_nodes.add(node_key)
            buttons.append([build_inline_button(get_whitelist_text("vps_node", ip=p.identifier), callback_data=f"wl_view:{node_key}", emoji_key="globe")])

    # Добавляем все LXC-контейнеры и QEMU ВМ со всех настроенных хостов Proxmox
    for client in clients:
        if not client.proxmox:
            continue
        try:
            all_vms = await asyncio.to_thread(client.get_all_vms)
            if not all_vms:
                all_vms = list(await asyncio.to_thread(client.get_all_lxcs) or [])
                all_vms.extend(await asyncio.to_thread(client.get_all_qemu_vms) or [])

            for res in sorted((all_vms or []), key=lambda x: int(x.get('vmid', 0))):
                vmid = int(res.get('vmid'))
                vm_type = 'qemu' if res.get('type') == 'qemu' else 'lxc'
                if vm_type == 'qemu':
                    node_key = proxmox_manager.vm_node_key(client.host_id, vmid)
                    default_lbl = f"VM {vmid}"
                    type_tag = "VM"
                else:
                    node_key = proxmox_manager.lxc_node_key(client.host_id, vmid)
                    default_lbl = f"LXC {vmid}"
                    type_tag = "LXC"

                if node_key not in active_nodes:
                    active_nodes.add(node_key)
                    c_name = res.get('name') or proxmox_manager.resolve_lxc_display_name(
                        client.host_id,
                        vmid,
                        default=default_lbl,
                        name_cache=lxc_name_cache,
                    )
                    status_emoji = "🟢" if res.get('status') == 'running' else "⚪️"
                    type_icon = "🖥" if vm_type == 'qemu' else "📦"
                    prefix = f"[{client.display_name}] " if multi and not str(c_name).startswith("[") else ""
                    buttons.append([
                        build_inline_button(
                            f"{status_emoji} {prefix}{type_icon} {type_tag} {vmid} ({c_name})",
                            callback_data=f"wl_view:{node_key}",
                        )
                    ])
        except Exception as e:
            logging.debug("Error fetching all LXCs/VMs for whitelist keyboard (%s): %s", client.host_id, e)

    for cache_key, c_name in list(lxc_name_cache.items()):
        if isinstance(cache_key, tuple) and len(cache_key) == 2:
            hid, vmid = cache_key[0], int(cache_key[1])
        else:
            hid, vmid = "local", int(cache_key)
        if vmid != 0:
            unit_type = vm_type_cache.get(cache_key, "lxc")
            if unit_type == "qemu":
                node_key = proxmox_manager.vm_node_key(hid, vmid)
                type_icon, type_tag = "🖥️", "VM"
            else:
                node_key = proxmox_manager.lxc_node_key(hid, vmid)
                type_icon, type_tag = "📦", "LXC"
            if node_key not in active_nodes:
                active_nodes.add(node_key)
                client = proxmox_manager.get_client(hid)
                prefix = f"[{client.display_name}] " if (multi and client and not str(c_name).startswith("[")) else ""
                buttons.append([
                    build_inline_button(
                        f"{type_icon} {prefix}{type_tag} {vmid} ({c_name})",
                        callback_data=f"wl_view:{node_key}",
                    )
                ])

    # Добавляем неактивные ноды, у которых есть правила в БД
    for node in sorted(nodes_with_rules):
        if node in active_nodes:
            continue
            
        # Узел не в сети/неактивен, но имеет сохраненные правила в БД
        label = get_node_label(node)
        buttons.append([build_inline_button(get_whitelist_text("offline_label", label=label), callback_data=f"wl_view:{node}")])
            
    # Добавляем кнопку просмотра всех правил и навигацию
    buttons.append([build_inline_button(get_whitelist_text("btn_trusted_containers"), callback_data="wl_trusted_vmids", emoji_key="server")])
    buttons.append([build_inline_button(get_whitelist_text("btn_show_all"), callback_data="wl_view_all", emoji_key="chart")])
    buttons.extend(build_inline_nav_rows())
    return InlineKeyboardMarkup(inline_keyboard=buttons)

@router.message(Command("whitelist"))
async def cmd_whitelist(message: types.Message, state: FSMContext):
    await state.clear()
    kb = await get_node_selection_keyboard()
    await message.answer(get_whitelist_text("manage_title"), parse_mode="HTML", reply_markup=kb)

@router.callback_query(F.data == "whitelist_main")
async def cb_whitelist_main(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    kb = await get_node_selection_keyboard()
    try:
        await safe_edit_text(callback.message, get_whitelist_text("manage_title"), reply_markup=kb)
    except Exception:
        pass
    await safe_callback_answer(callback)

@router.callback_query(F.data == "wl_view_all")
async def cb_whitelist_view_all(callback: CallbackQuery):
    whitelists = await get_node_whitelists()
    msg_text = get_whitelist_view_all_table(whitelists, get_node_label)
    
    kb = build_inline_nav_markup(
        back_cb="whitelist_main",
        back_text=get_whitelist_text("btn_back_to_nodes"),
    )
    
    await edit_rich_message(
        chat_id=callback.message.chat.id,
        message_id=callback.message.message_id,
        text=msg_text,
        parse_mode="HTML",
        reply_markup=kb
    )
    await safe_callback_answer(callback)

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
