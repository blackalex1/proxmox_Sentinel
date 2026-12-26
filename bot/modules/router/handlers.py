from aiogram import Router, F, types
from aiogram.types import CallbackQuery, InlineKeyboardMarkup
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
import logging
import re

from .router import (
    ban_router_ip,
    unban_router_ip,
    get_router_clients,
    ban_router_port,
    unban_router_port,
    allow_router_port,
    disallow_router_port
)
from core.db import execute_read_all, execute_read_one, get_router_allowed_ports, remove_router_allowed_port
from core.messages.i18n import get_all_locale_values
from core.messages.keyboards import get_button_text
from core.navigation import build_inline_nav_rows
from core.messages.router import (
    get_router_clients_list_text,
    get_router_client_details_card,
    get_router_ban_all_menu_text,
    get_router_ban_port_menu_text,
    get_router_ban_port_duration_text,
    get_router_custom_port_prompt_text,
    get_router_allow_port_menu_text,
    get_router_custom_allow_port_prompt_text,
    get_router_active_bans_text,
    get_router_text,
)
from core.rich import build_copy_inline_button, build_inline_button
from core.sender import edit_rich_message, send_rich_message, safe_callback_answer, safe_edit_text

router = Router()

class RouterPortControlState(StatesGroup):
    waiting_for_custom_port = State()
    waiting_for_custom_allow_port = State()

# --- Вспомогательные функции рендеринга интерфейса ---

async def render_clients_list():
    clients = await get_router_clients()
    text = get_router_clients_list_text(bool(clients))
    
    kb_buttons = []
    if clients:
        for c in clients:
            status_emoji = "🟢" if c.get('active') else "⚪"
            hostname = c.get('hostname', 'Unknown')
            ip = c.get('ip')
            kb_buttons.append([
                build_inline_button(
                    f"{status_emoji} {hostname} ({ip})",
                    callback_data=f"r_cl:{ip}",
                    emoji_key="green" if c.get("active") else None,
                )
            ])
            
    kb_buttons.extend(
        build_inline_nav_rows(
            refresh_cb="r_list",
            refresh_text=get_button_text("btn_refresh"),
        )
    )
    
    return text, InlineKeyboardMarkup(inline_keyboard=kb_buttons)


async def render_client_details(ip: str):
    clients = await get_router_clients()
    client = next((c for c in clients if c['ip'] == ip), None)
    
    hostname = client['hostname'] if client else 'Unknown'
    mac = client['mac'] if client else 'Unknown'
    active = client['active'] if client else False
    
    # Проверяем наличие полной блокировки
    full_ban = await execute_read_one("SELECT * FROM temp_bans WHERE server_ip = 'router' AND dst_ip = ?", (ip,))
    # Проверяем наличие блокировок портов
    port_bans = await execute_read_all("SELECT * FROM temp_port_bans WHERE server_ip = 'router' AND client_ip = ?", (ip,))
    # Проверяем разрешенные порты
    allowed_ports = await get_router_allowed_ports(ip)
    
    rules_count = (1 if full_ban else 0) + len(port_bans) + len(allowed_ports)
    text = get_router_client_details_card(hostname, ip, mac, active, full_ban, port_bans, allowed_ports)
    
    kb_buttons = []
    
    if not full_ban:
        kb_buttons.append([
            build_inline_button(get_router_text("btn_ban_all_full"), callback_data=f"r_ban_all_menu:{ip}", style="danger")
        ])
    else:
        kb_buttons.append([
            build_inline_button(get_router_text("btn_unban_all_full"), callback_data=f"r_unban_all:{ip}", emoji_key="green", style="success")
        ])
        
    kb_buttons.append([
        build_inline_button(get_router_text("btn_allow_port_menu"), callback_data=f"r_allow_port_menu:{ip}", emoji_key="green", style="success"),
        build_inline_button(get_router_text("btn_ban_port_menu"), callback_data=f"r_ban_port_menu:{ip}", emoji_key="lock", style="danger"),
    ])
    
    if rules_count > 0:
        kb_buttons.append([
            build_inline_button(get_router_text("btn_manage_rules", count=rules_count), callback_data=f"r_bans:{ip}", style="primary")
        ])
        
    kb_buttons.append([
        build_inline_button(get_router_text("btn_back_to_clients"), callback_data="r_list")
    ])
    
    return text, InlineKeyboardMarkup(inline_keyboard=kb_buttons)


# --- Стандартные команды и хэндлеры ---

@router.message(Command("router"))
async def cmd_router_clients(message: types.Message, state: FSMContext):
    """Выводит интерактивный список клиентов роутера."""
    await state.clear()
    text, kb = await render_clients_list()
    await send_rich_message(chat_id=message.chat.id, text=text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data == "r_list")
async def cb_router_list(callback: CallbackQuery, state: FSMContext):
    """Обновляет или открывает список клиентов."""
    await state.clear()
    text, kb = await render_clients_list()
    await edit_rich_message(chat_id=callback.message.chat.id, message_id=callback.message.message_id, text=text, reply_markup=kb, parse_mode="HTML")
    await safe_callback_answer(callback)


@router.callback_query(F.data.startswith("r_cl:"))
async def cb_router_client_details(callback: CallbackQuery, state: FSMContext):
    """Открывает детальное меню управления клиентом."""
    await state.clear()
    ip = callback.data.removeprefix("r_cl:")
    text, kb = await render_client_details(ip)
    await edit_rich_message(chat_id=callback.message.chat.id, message_id=callback.message.message_id, text=text, reply_markup=kb, parse_mode="HTML")
    await safe_callback_answer(callback)


def _build_duration_keyboard(action_prefix: str, back_cb: str, *, back_text_key: str = "btn_back") -> InlineKeyboardMarkup:
    """Builds standard 1h/1d/1w/forever ban duration inline keyboard."""
    durations = (
        ("dur_1_hour", 3600),
        ("dur_1_day", 86400),
        ("dur_1_week", 604800),
        ("dur_forever", 315360000),
    )
    rows = [
        [build_inline_button(get_router_text(key), callback_data=f"{action_prefix}:{secs}", style="danger")]
        for key, secs in durations
    ]
    rows.append([
        build_inline_button(
            get_button_text(back_text_key),
            callback_data=back_cb,
            emoji_key="cross" if back_text_key == "btn_cancel" else None,
        )
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# --- Управление полными блокировками (выбор времени) ---

@router.callback_query(F.data.startswith("r_ban_all_menu:"))
async def cb_router_ban_all_menu(callback: CallbackQuery):
    ip = callback.data.removeprefix("r_ban_all_menu:")
    text = get_router_ban_all_menu_text(ip)
    kb = _build_duration_keyboard(f"r_ban_all:{ip}", f"r_cl:{ip}")
    await edit_rich_message(chat_id=callback.message.chat.id, message_id=callback.message.message_id, text=text, reply_markup=kb, parse_mode="HTML")
    await safe_callback_answer(callback)


@router.callback_query(F.data.startswith("r_ban_all:"))
async def cb_router_ban_all_action(callback: CallbackQuery):
    raw = callback.data.removeprefix("r_ban_all:")
    ip, seconds_str = raw.rsplit(":", 1)
    seconds = int(seconds_str)
    
    await safe_callback_answer(callback, get_router_text("action_applying_ssh"), show_alert=False)
    success, desc = await ban_router_ip(ip, delay=seconds, reason=get_router_text("reason_manual_tg"))
    if success:
        await safe_callback_answer(callback, get_router_text("ip_blocked_successfully", ip=ip), show_alert=True)
    else:
        await safe_callback_answer(callback, get_router_text("ip_block_failed", desc=desc), show_alert=True)
        
    text, kb = await render_client_details(ip)
    await edit_rich_message(chat_id=callback.message.chat.id, message_id=callback.message.message_id, text=text, reply_markup=kb, parse_mode="HTML")


# --- Управление точечными блокировками портов ---

@router.callback_query(F.data.startswith("r_ban_port_menu:"))
async def cb_router_ban_port_menu(callback: CallbackQuery):
    ip = callback.data.removeprefix("r_ban_port_menu:")
    text = get_router_ban_port_menu_text(ip)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            build_inline_button(get_router_text("btn_web_service"), callback_data=f"r_ban_port_dur:{ip}:80_443:tcp", emoji_key="globe", style="danger"),
        ],
        [
            build_inline_button(get_router_text("btn_ssh_service"), callback_data=f"r_ban_port_dur:{ip}:22:tcp", style="danger"),
        ],
        [
            build_inline_button(get_router_text("btn_dns_service"), callback_data=f"r_ban_port_dur:{ip}:53:udp", style="danger"),
        ],
        [
            build_inline_button(get_router_text("btn_custom_port"), callback_data=f"r_custom_port:{ip}", style="primary"),
        ],
        [
            build_inline_button(get_button_text("btn_back"), callback_data=f"r_cl:{ip}"),
        ],
    ])
    await edit_rich_message(chat_id=callback.message.chat.id, message_id=callback.message.message_id, text=text, reply_markup=kb, parse_mode="HTML")
    await safe_callback_answer(callback)


@router.callback_query(F.data.startswith("r_ban_port_dur:"))
async def cb_router_ban_port_duration_menu(callback: CallbackQuery):
    raw = callback.data.removeprefix("r_ban_port_dur:")
    ip, port, proto = raw.rsplit(":", 2)
    
    port_label = port.replace("_", ", ")
    text = get_router_ban_port_duration_text(ip, port_label, proto)
    kb = _build_duration_keyboard(f"r_ban_port:{ip}:{port}:{proto}", f"r_ban_port_menu:{ip}")
    await edit_rich_message(chat_id=callback.message.chat.id, message_id=callback.message.message_id, text=text, reply_markup=kb, parse_mode="HTML")
    await safe_callback_answer(callback)


@router.callback_query(F.data.startswith("r_ban_port:"))
async def cb_router_ban_port_action(callback: CallbackQuery):
    raw = callback.data.removeprefix("r_ban_port:")
    ip, port_raw, proto, seconds_str = raw.rsplit(":", 3)
    seconds = int(seconds_str)
    
    await safe_callback_answer(callback, get_router_text("action_banning_port_ssh"), show_alert=False)
    
    ports = port_raw.split("_")
    success_all = True
    errors = []
    
    for p in ports:
        success, desc = await ban_router_port(ip, int(p), proto=proto, delay=seconds, reason=get_router_text("reason_manual_tg"))
        if not success:
            success_all = False
            errors.append(desc)
            
    port_label = port_raw.replace("_", ", ")
    if success_all:
        await safe_callback_answer(callback, get_router_text("port_blocked_success", port=port_label, proto=proto), show_alert=True)
    else:
        err_msg = ", ".join(errors)
        await safe_callback_answer(callback, get_router_text("ip_block_failed", desc=err_msg), show_alert=True)
        
    text, kb = await render_client_details(ip)
    await edit_rich_message(chat_id=callback.message.chat.id, message_id=callback.message.message_id, text=text, reply_markup=kb, parse_mode="HTML")


# --- Ввод пользовательского порта вручную (FSM) ---

@router.callback_query(F.data.startswith("r_custom_port:"))
async def cb_router_custom_port_prompt(callback: CallbackQuery, state: FSMContext):
    ip = callback.data.removeprefix("r_custom_port:")
    await state.update_data(ip=ip)
    await state.set_state(RouterPortControlState.waiting_for_custom_port)
    
    text = get_router_custom_port_prompt_text(ip)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [build_inline_button(get_button_text("btn_cancel"), callback_data=f"r_ban_port_menu:{ip}", emoji_key="cross")]
    ])
    await edit_rich_message(chat_id=callback.message.chat.id, message_id=callback.message.message_id, text=text, reply_markup=kb, parse_mode="HTML")
    await safe_callback_answer(callback)


@router.message(RouterPortControlState.waiting_for_custom_port)
async def process_custom_port_input(message: types.Message, state: FSMContext):
    data = await state.get_data()
    ip = data.get("ip")
    if not ip:
        await send_rich_message(chat_id=message.chat.id, text=get_router_text("err_session_lost"))
        await state.clear()
        return
        
    text_input = message.text.strip().lower()
    proto = 'tcp'
    port_str = text_input
    
    if '/' in text_input:
        parts = text_input.split('/')
        port_str = parts[0].strip()
        proto = parts[1].strip()
        
    if proto not in ('tcp', 'udp'):
        await send_rich_message(chat_id=message.chat.id, text=get_router_text("err_invalid_proto"))
        return
        
    if not port_str.isdigit():
        await send_rich_message(chat_id=message.chat.id, text=get_router_text("err_invalid_port"))
        return
        
    port = int(port_str)
    if not (1 <= port <= 65535):
        await send_rich_message(chat_id=message.chat.id, text=get_router_text("err_invalid_port"))
        return
        
    await state.clear()
    
    text = get_router_ban_port_duration_text(ip, str(port), proto)

    kb = _build_duration_keyboard(
        f"r_ban_port:{ip}:{port}:{proto}",
        f"r_cl:{ip}",
        back_text_key="btn_cancel",
    )

    await send_rich_message(chat_id=message.chat.id, text=text, reply_markup=kb, parse_mode="HTML")


# --- Управление точечными разрешениями портов ---

@router.callback_query(F.data.startswith("r_allow_port_menu:"))
async def cb_router_allow_port_menu(callback: CallbackQuery):
    ip = callback.data.removeprefix("r_allow_port_menu:")
    text = get_router_allow_port_menu_text(ip)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            build_inline_button(get_router_text("btn_allow_all_ports"), callback_data=f"r_allow_act:{ip}:0:all", emoji_key="globe", style="success"),
        ],
        [
            build_inline_button(get_router_text("btn_ssh_service"), callback_data=f"r_allow_act:{ip}:22:tcp", style="success"),
        ],
        [
            build_inline_button(get_router_text("btn_web_service"), callback_data=f"r_allow_act:{ip}:80_443:tcp", emoji_key="globe", style="success"),
        ],
        [
            build_inline_button(get_router_text("btn_dns_service"), callback_data=f"r_allow_act:{ip}:53:udp", style="success"),
        ],
        [
            build_inline_button(get_router_text("btn_db_service"), callback_data=f"r_allow_act:{ip}:3306_5432:tcp", style="success"),
        ],
        [
            build_inline_button(get_router_text("btn_proxmox_rdp_service"), callback_data=f"r_allow_act:{ip}:8006_3389:tcp", emoji_key="server", style="success"),
        ],
        [
            build_inline_button(get_router_text("btn_custom_port"), callback_data=f"r_custom_allow_port:{ip}", style="primary"),
        ],
        [
            build_inline_button(get_button_text("btn_back"), callback_data=f"r_cl:{ip}"),
        ],
    ])
    await edit_rich_message(chat_id=callback.message.chat.id, message_id=callback.message.message_id, text=text, reply_markup=kb, parse_mode="HTML")
    await safe_callback_answer(callback)


@router.callback_query(F.data.startswith("r_allow_act:"))
async def cb_router_allow_port_action(callback: CallbackQuery):
    raw = callback.data.removeprefix("r_allow_act:")
    ip, port_raw, proto = raw.rsplit(":", 2)
    
    await safe_callback_answer(callback, get_router_text("action_allowing_port_ssh"), show_alert=False)
    
    ports = port_raw.split("_")
    success_all = True
    errors = []
    
    for p in ports:
        port_num = int(p)
        success, desc = await allow_router_port(ip, port_num, proto=proto, reason=get_router_text("reason_manual_tg"))
        if not success:
            success_all = False
            errors.append(desc)
            
    port_label = get_router_text("all_ports_label") if port_raw == "0" else port_raw.replace("_", ", ")
    if success_all:
        await safe_callback_answer(callback, get_router_text("port_allowed_success", port=port_label, proto=proto, ip=ip), show_alert=True)
    else:
        err_msg = ", ".join(errors)
        await safe_callback_answer(callback, get_router_text("ip_block_failed", desc=err_msg), show_alert=True)
        
    text, kb = await render_client_details(ip)
    await edit_rich_message(chat_id=callback.message.chat.id, message_id=callback.message.message_id, text=text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("r_custom_allow_port:"))
async def cb_router_custom_allow_port_prompt(callback: CallbackQuery, state: FSMContext):
    ip = callback.data.removeprefix("r_custom_allow_port:")
    await state.update_data(ip=ip)
    await state.set_state(RouterPortControlState.waiting_for_custom_allow_port)
    
    text = get_router_custom_allow_port_prompt_text(ip)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [build_inline_button(get_button_text("btn_cancel"), callback_data=f"r_allow_port_menu:{ip}", emoji_key="cross")]
    ])
    await edit_rich_message(chat_id=callback.message.chat.id, message_id=callback.message.message_id, text=text, reply_markup=kb, parse_mode="HTML")
    await safe_callback_answer(callback)


@router.message(RouterPortControlState.waiting_for_custom_allow_port)
async def process_custom_allow_port_input(message: types.Message, state: FSMContext):
    data = await state.get_data()
    ip = data.get("ip")
    if not ip:
        await send_rich_message(chat_id=message.chat.id, text=get_router_text("err_session_lost"))
        await state.clear()
        return
        
    text_input = message.text.strip().lower()
    proto = 'tcp'
    port_str = text_input
    
    if '/' in text_input:
        parts = text_input.split('/')
        port_str = parts[0].strip()
        proto = parts[1].strip()
        
    if proto not in ('tcp', 'udp', 'all'):
        await send_rich_message(chat_id=message.chat.id, text=get_router_text("err_invalid_proto"))
        return
        
    if not port_str.isdigit():
        await send_rich_message(chat_id=message.chat.id, text=get_router_text("err_invalid_port"))
        return
        
    port = int(port_str)
    if not (0 <= port <= 65535):
        await send_rich_message(chat_id=message.chat.id, text=get_router_text("err_invalid_port"))
        return
        
    await state.clear()
    
    success, desc = await allow_router_port(ip, port, proto=proto, reason=get_router_text("reason_manual_tg"))
    p_label = get_router_text("all_ports_label") if port == 0 else str(port)
    if success:
        await send_rich_message(chat_id=message.chat.id, text=get_router_text("port_allowed_success", port=p_label, proto=proto, ip=ip))
    else:
        await send_rich_message(chat_id=message.chat.id, text=get_router_text("ip_block_failed", desc=desc))
        
    text, kb = await render_client_details(ip)
    await send_rich_message(chat_id=message.chat.id, text=text, reply_markup=kb, parse_mode="HTML")


# --- Быстрое разрешение из алертов безопасности роутера ---

@router.callback_query(F.data.startswith("r_al_alert:"))
async def cb_router_allow_alert_action(callback: CallbackQuery):
    raw = callback.data.removeprefix("r_al_alert:")
    ip, port_str, proto = raw.rsplit(":", 2)
    port = int(port_str)
    
    success, desc = await allow_router_port(ip, port, proto=proto, reason=get_router_text("reason_from_alert_tg"))
    p_label = get_router_text("all_ports_label") if port == 0 else str(port)
    if success:
        await safe_callback_answer(callback, get_router_text("port_allowed_success", port=p_label, proto=proto, ip=ip), show_alert=True)
        # Обновляем клавиатуру или текст сообщения, подтверждая разрешение
        text = callback.message.text
        if text:
            new_text = text + get_router_text("port_allowed_footer", port=p_label, proto=proto, ip=ip)
            try:
                await safe_edit_text(callback.message, new_text)
            except Exception:
                pass
    else:
        await safe_callback_answer(callback, get_router_text("ip_block_failed", desc=desc), show_alert=True)


@router.callback_query(F.data.startswith("r_bl_alert:"))
async def cb_router_block_port_alert_action(callback: CallbackQuery):
    raw = callback.data.removeprefix("r_bl_alert:")
    try:
        ip, port_str, proto = raw.rsplit(":", 2)
        port = int(port_str)
    except ValueError:
        await safe_callback_answer(callback, get_router_text("invalid_data_format"), show_alert=True)
        return

    proto_norm = proto.lower()
    success, desc = await ban_router_port(ip, port, proto=proto_norm, reason=get_router_text("reason_from_alert_tg"))
    if not success:
        await safe_callback_answer(callback, get_router_text("ip_block_failed", desc=desc), show_alert=True)
        return

    await remove_router_allowed_port(ip, port, protocol=proto_norm)
    await safe_callback_answer(
        callback,
        get_router_text("port_blocked_alert_success", port=port, proto=proto_norm, ip=ip),
        show_alert=True,
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            build_inline_button(
                get_router_text("btn_unblock_port_alert", port=port, proto=proto_norm),
                callback_data=f"r_ub_alert:{ip}:{port}:{proto_norm}",
                emoji_key="green",
                style="success",
            )
        ],
        [
            build_inline_button(
                get_router_text("btn_block_ip_router"),
                callback_data=f"router_block:{ip}",
                style="danger",
            ),
            build_copy_inline_button(
                get_router_text("btn_copy_ip"),
                ip,
                fallback_callback=f"copy:ip:{ip}",
            ),
        ],
    ])
    text = callback.message.text if callback.message else None
    if text:
        already_marked = any(
            re.sub(r"<[^>]+>", "", tmpl.format(port=port, proto=proto_norm, ip=ip)).strip() in text
            for tmpl in get_all_locale_values("router", "port_blocked_footer")
        )
        new_text = text if already_marked else text + get_router_text("port_blocked_footer", port=port, proto=proto_norm, ip=ip)
        try:
            await edit_rich_message(
                chat_id=callback.message.chat.id,
                message_id=callback.message.message_id,
                text=new_text,
                reply_markup=kb,
                parse_mode="HTML",
            )
        except Exception as e:
            logging.error("failed_to_edit_message_on_ban", e)
    elif callback.message:
        try:
            await callback.message.edit_reply_markup(reply_markup=kb)
        except Exception as e:
            logging.error("failed_to_change_keyboard_on_ban", e)


@router.callback_query(F.data.startswith("r_ub_alert:"))
async def cb_router_unblock_port_alert_action(callback: CallbackQuery):
    raw = callback.data.removeprefix("r_ub_alert:")
    try:
        ip, port_str, proto = raw.rsplit(":", 2)
        port = int(port_str)
    except ValueError:
        await safe_callback_answer(callback, get_router_text("invalid_data_format"), show_alert=True)
        return

    proto_norm = proto.lower()
    success, desc = await unban_router_port(ip, port, proto=proto_norm)
    if not success:
        await safe_callback_answer(callback, get_router_text("ip_unblock_failed", desc=desc), show_alert=True)
        return

    await safe_callback_answer(
        callback,
        get_router_text("port_unblocked_success", port=port, proto=proto_norm),
        show_alert=True,
    )
    from .monitor.router_handlers import _build_router_alert_keyboard

    kb = _build_router_alert_keyboard(ip, port, proto_norm, blocked=False)
    text = callback.message.text if callback.message else None
    if text:
        new_text = text
        for tmpl in get_all_locale_values("router", "port_blocked_footer"):
            formatted = tmpl.format(port=port, proto=proto_norm, ip=ip)
            new_text = new_text.replace(formatted, "")
            plain_marker = re.sub(r"<[^>]+>", "", formatted)
            new_text = new_text.replace(plain_marker, "")
        try:
            await edit_rich_message(
                chat_id=callback.message.chat.id,
                message_id=callback.message.message_id,
                text=new_text,
                reply_markup=kb,
                parse_mode="HTML",
            )
        except Exception as e:
            logging.error("failed_to_edit_message_on_unban", e)
    elif callback.message:
        try:
            await callback.message.edit_reply_markup(reply_markup=kb)
        except Exception as e:
            logging.error("failed_to_change_keyboard_on_unban", e)


# --- Управление активными правилами устройства ---

@router.callback_query(F.data.startswith("r_bans:"))
async def cb_router_active_bans_list(callback: CallbackQuery):
    ip = callback.data.removeprefix("r_bans:")
    
    full_ban = await execute_read_one("SELECT * FROM temp_bans WHERE server_ip = 'router' AND dst_ip = ?", (ip,))
    port_bans = await execute_read_all("SELECT * FROM temp_port_bans WHERE server_ip = 'router' AND client_ip = ?", (ip,))
    allowed_ports = await get_router_allowed_ports(ip)
    
    text = get_router_active_bans_text(ip, full_ban, port_bans, allowed_ports)
    
    kb_buttons = []
    if full_ban:
        kb_buttons.append([
            build_inline_button(get_router_text("btn_unban_all_action"), callback_data=f"r_unban_all:{ip}", emoji_key="green", style="success")
        ])
        
    for pb in port_bans:
        p = pb['port']
        proto = pb['protocol']
        kb_buttons.append([
            build_inline_button(get_router_text("btn_unban_port_action", port=p, proto=proto), callback_data=f"r_unban_port:{ip}:{p}:{proto}", emoji_key="cross", style="success")
        ])
        
    for ap in allowed_ports:
        p = ap['port']
        proto = ap['protocol']
        p_label = get_router_text("all_short_label") if p == 0 else str(p)
        kb_buttons.append([
            build_inline_button(get_router_text("btn_disallow_port_action", port=p_label, proto=proto), callback_data=f"r_disallow_port:{ip}:{p}:{proto}", emoji_key="cross", style="danger")
        ])
        
    kb_buttons.append([
        build_inline_button(get_button_text("btn_back"), callback_data=f"r_cl:{ip}")
    ])
    
    await edit_rich_message(chat_id=callback.message.chat.id, message_id=callback.message.message_id, text=text, reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_buttons), parse_mode="HTML")
    await safe_callback_answer(callback)


async def _refresh_router_after_rule_removal(callback: CallbackQuery, ip: str) -> None:
    """Refreshes active-bans view if rules remain, otherwise returns to client details."""
    full_ban = await execute_read_one("SELECT * FROM temp_bans WHERE server_ip = 'router' AND dst_ip = ?", (ip,))
    port_bans = await execute_read_all("SELECT * FROM temp_port_bans WHERE server_ip = 'router' AND client_ip = ?", (ip,))
    allowed_ports = await get_router_allowed_ports(ip)

    if full_ban or port_bans or allowed_ports:
        await cb_router_active_bans_list(callback)
    else:
        text, kb = await render_client_details(ip)
        await edit_rich_message(chat_id=callback.message.chat.id, message_id=callback.message.message_id, text=text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("r_unban_all:"))
async def cb_router_unban_all_action(callback: CallbackQuery):
    ip = callback.data.removeprefix("r_unban_all:")
    
    await safe_callback_answer(callback, get_router_text("action_unbanning_ssh"), show_alert=False)
    success, desc = await unban_router_ip(ip)
    if success:
        await safe_callback_answer(callback, get_router_text("ip_unblocked_successfully", ip=ip), show_alert=True)
    else:
        await safe_callback_answer(callback, get_router_text("ip_unblock_failed", desc=desc), show_alert=True)
        
    text, kb = await render_client_details(ip)
    await edit_rich_message(chat_id=callback.message.chat.id, message_id=callback.message.message_id, text=text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("r_unban_port:"))
async def cb_router_unban_port_action(callback: CallbackQuery):
    raw = callback.data.removeprefix("r_unban_port:")
    ip, port_str, proto = raw.rsplit(":", 2)
    port = int(port_str)
    
    await safe_callback_answer(callback, get_router_text("action_unbanning_port_ssh", port=port, proto=proto), show_alert=False)
    success, desc = await unban_router_port(ip, port, proto)
    if success:
        await safe_callback_answer(callback, get_router_text("port_unblocked_success", port=port, proto=proto), show_alert=True)
    else:
        await safe_callback_answer(callback, get_router_text("ip_unblock_failed", desc=desc), show_alert=True)
        
    await _refresh_router_after_rule_removal(callback, ip)


@router.callback_query(F.data.startswith("r_disallow_port:"))
async def cb_router_disallow_port_action(callback: CallbackQuery):
    raw = callback.data.removeprefix("r_disallow_port:")
    ip, port_str, proto = raw.rsplit(":", 2)
    port = int(port_str)
    
    await safe_callback_answer(callback, get_router_text("action_disallowing_port_ssh"), show_alert=False)
    success, desc = await disallow_router_port(ip, port, proto)
    p_label = get_router_text("all_ports_label") if port == 0 else str(port)
    if success:
        await safe_callback_answer(callback, get_router_text("port_disallowed_success", port=p_label, proto=proto), show_alert=True)
    else:
        await safe_callback_answer(callback, get_router_text("ip_block_failed", desc=desc), show_alert=True)
        
    await _refresh_router_after_rule_removal(callback, ip)


# --- Сохраняем обратную совместимость для системных алертов ---

@router.callback_query(F.data.startswith("router_block:"))
async def handle_router_block_ip(callback: CallbackQuery):
    try:
        ip = callback.data.removeprefix("router_block:")
        if not ip:
            await safe_callback_answer(callback, get_router_text("invalid_data_format"), show_alert=True)
            return
            
        success, desc = await ban_router_ip(ip)
        if success:
            await safe_callback_answer(callback, get_router_text("ip_blocked_successfully", ip=ip), show_alert=True)
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [build_inline_button(get_router_text("btn_unblock_ip_router"), callback_data=f"router_unblock:{ip}", emoji_key="green", style="success")]
            ])
            text = callback.message.text
            if text:
                if not any(tmpl.format(ip=ip).strip() in text for tmpl in get_all_locale_values("router", "device_blocked_text")):
                    new_text = text + get_router_text("device_blocked_text", ip=ip)
                    try:
                        await edit_rich_message(chat_id=callback.message.chat.id, message_id=callback.message.message_id, text=new_text, reply_markup=kb, parse_mode="HTML")
                    except Exception as e:
                        logging.error("failed_to_edit_message_on_ban", e)
            else:
                try:
                    await callback.message.edit_reply_markup(reply_markup=kb)
                except Exception as e:
                    logging.error("failed_to_change_keyboard_on_ban", e)
        else:
            await safe_callback_answer(callback, get_router_text("ip_block_failed", desc=desc), show_alert=True)
    except Exception as e:
        logging.error("error_in_router_block_callback_handler", e)
        await safe_callback_answer(callback, get_router_text("ip_block_error", e=e), show_alert=True)


@router.callback_query(F.data.startswith("router_unblock:"))
async def handle_router_unblock_ip(callback: CallbackQuery):
    try:
        ip = callback.data.removeprefix("router_unblock:")
        if not ip:
            await safe_callback_answer(callback, get_router_text("invalid_data_format"), show_alert=True)
            return
            
        success, desc = await unban_router_ip(ip)
        if success:
            await safe_callback_answer(callback, get_router_text("ip_unblocked_successfully", ip=ip), show_alert=True)
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [build_inline_button(get_router_text("btn_block_ip_router"), callback_data=f"router_block:{ip}", style="danger")]
            ])
            text = callback.message.text
            if text:
                new_text = text
                for tmpl in get_all_locale_values("router", "device_blocked_text"):
                    new_text = new_text.replace(tmpl.format(ip=ip), "")
                    plain_marker = re.sub(r"<[^>]+>", "", tmpl.format(ip=ip))
                    new_text = new_text.replace(plain_marker, "")
                try:
                    await edit_rich_message(chat_id=callback.message.chat.id, message_id=callback.message.message_id, text=new_text, reply_markup=kb, parse_mode="HTML")
                except Exception as e:
                    logging.error("failed_to_edit_message_on_unban", e)
            else:
                try:
                    await callback.message.edit_reply_markup(reply_markup=kb)
                except Exception as e:
                    logging.error("failed_to_change_keyboard_on_unban", e)
        else:
            await safe_callback_answer(callback, get_router_text("ip_unblock_failed", desc=desc), show_alert=True)
    except Exception as e:
        logging.error("error_in_router_unblock_callback_handler", e)
        await safe_callback_answer(callback, get_router_text("ip_unblock_error", e=e), show_alert=True)
