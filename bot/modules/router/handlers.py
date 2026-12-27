from collections import OrderedDict
import hashlib
import logging
import re
from typing import Any, Optional

from aiogram import Router, F, types
from aiogram.types import CallbackQuery, InlineKeyboardMarkup
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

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
from core.navigation import build_inline_nav_rows, build_inline_pagination_row
from core.messages.router import (
    build_router_active_bans_rich_message,
    build_router_client_details_rich_message,
    build_router_clients_rich_message,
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

_ROUTER_CLIENTS_PAGE_SIZE = 8
_MAX_ROUTER_TOKENS = 512
_ROUTER_CLIENT_VIEW_TOKENS: "OrderedDict[str, tuple[str, str]]" = OrderedDict()


_ROUTER_TAB_CODES = {"all": "a", "active": "o", "rules": "r"}


def _encode_router_clients_page_cb(tab: str, page: int) -> str:
    norm_tab = tab if tab in _ROUTER_TAB_CODES else "all"
    if norm_tab == "all" and page == 0:
        return "r_list"
    return f"r_clp:{_ROUTER_TAB_CODES[norm_tab]}:{max(0, int(page))}"


def _encode_router_client_view_cb(ip: str, tab: str = "all", page: int = 0) -> str:
    if tab == "all" and page == 0:
        direct = f"r_cl:{ip}"
        if len(direct.encode("utf-8")) <= 64:
            return direct
    back_cb = _encode_router_clients_page_cb(tab, page)
    tok = hashlib.sha1(f"{ip}:{back_cb}".encode("utf-8")).hexdigest()[:12]
    _ROUTER_CLIENT_VIEW_TOKENS[tok] = (ip, back_cb)
    _ROUTER_CLIENT_VIEW_TOKENS.move_to_end(tok)
    while len(_ROUTER_CLIENT_VIEW_TOKENS) > _MAX_ROUTER_TOKENS:
        _ROUTER_CLIENT_VIEW_TOKENS.popitem(last=False)
    return f"r_clv:{tok}"


class RouterPortControlState(StatesGroup):
    waiting_for_custom_port = State()
    waiting_for_custom_allow_port = State()

# --- Вспомогательные функции рендеринга интерфейса ---

async def _fetch_router_client_rules_summary() -> tuple[set[str], dict[str, int], dict[str, int], set[str]]:
    """Читает сводку активных банов и разрешённых портов по IP клиентов роутера."""
    full_banned_ips: set[str] = set()
    port_bans_by_ip: dict[str, int] = {}
    allowed_ports_by_ip: dict[str, int] = {}
    trusted_all_ips: set[str] = set()

    try:
        full_rows = await execute_read_all("SELECT dst_ip FROM temp_bans WHERE server_ip = 'router'") or []
        for row in full_rows:
            dst = row.get("dst_ip") if isinstance(row, dict) else None
            if dst:
                full_banned_ips.add(str(dst))

        port_rows = await execute_read_all("SELECT client_ip FROM temp_port_bans WHERE server_ip = 'router'") or []
        for row in port_rows:
            cip = row.get("client_ip") if isinstance(row, dict) else None
            if cip:
                key = str(cip)
                port_bans_by_ip[key] = port_bans_by_ip.get(key, 0) + 1

        allow_rows = await execute_read_all(
            "SELECT client_ip, port, protocol FROM router_allowed_ports WHERE server_ip = 'router'"
        ) or []
        for row in allow_rows:
            if not isinstance(row, dict) or not row.get("client_ip"):
                continue
            key = str(row["client_ip"])
            allowed_ports_by_ip[key] = allowed_ports_by_ip.get(key, 0) + 1
            if str(row.get("port")) == "0" or str(row.get("protocol") or "").lower() == "all":
                trusted_all_ips.add(key)
    except Exception as exc:
        logging.debug("router_rules_summary_skip: %s", exc)

    return full_banned_ips, port_bans_by_ip, allowed_ports_by_ip, trusted_all_ips


async def _fetch_client_details_context(ip: str) -> dict[str, Any]:
    """Собирает профиль клиента роутера и связанные правила из БД."""
    clients = await get_router_clients()
    client = next((c for c in clients if c.get("ip") == ip), None)
    hostname = client["hostname"] if client else "Unknown"
    mac = client["mac"] if client else "Unknown"
    active = bool(client["active"]) if client else False

    full_ban = await execute_read_one("SELECT * FROM temp_bans WHERE server_ip = 'router' AND dst_ip = ?", (ip,))
    port_bans = await execute_read_all("SELECT * FROM temp_port_bans WHERE server_ip = 'router' AND client_ip = ?", (ip,))
    allowed_ports = await get_router_allowed_ports(ip)
    return {
        "hostname": hostname,
        "mac": mac,
        "active": active,
        "full_ban": full_ban,
        "port_bans": port_bans,
        "allowed_ports": allowed_ports,
    }


def _build_clients_list_fallback(
    clients: list[dict[str, Any]],
    *,
    tab: str = "all",
    page: int = 0,
    banned_ips: Optional[set[str]] = None,
) -> tuple[str, InlineKeyboardMarkup]:
    """Формирует компактную HTML+кнопочную клавиатуру списка клиентов для fallback-режима."""
    text = get_router_clients_list_text(bool(clients))
    banned_set = banned_ips or set()
    sorted_clients = sorted(clients or [], key=lambda c: (not bool(c.get("active")), str(c.get("ip") or "")))
    total_pages = max(1, (len(sorted_clients) + _ROUTER_CLIENTS_PAGE_SIZE - 1) // _ROUTER_CLIENTS_PAGE_SIZE)
    cur_page = max(0, min(total_pages - 1, int(page)))
    start = cur_page * _ROUTER_CLIENTS_PAGE_SIZE
    page_clients = sorted_clients[start:start + _ROUTER_CLIENTS_PAGE_SIZE]

    kb_buttons = []
    for c in page_clients:
        ip = c.get("ip")
        is_banned = str(ip) in banned_set
        status_emoji = "🔴" if is_banned else ("🟢" if c.get("active") else "⚪")
        hostname = c.get("hostname", "Unknown")
        kb_buttons.append([
            build_inline_button(
                f"{status_emoji} {hostname} ({ip})",
                callback_data=_encode_router_client_view_cb(str(ip), tab, cur_page),
                emoji_key="red" if is_banned else ("green" if c.get("active") else None),
            )
        ])

    pag_row = build_inline_pagination_row(
        cur_page,
        total_pages,
        lambda p: _encode_router_clients_page_cb(tab, p),
        page_label=f"{cur_page + 1}/{total_pages}",
        prev_label=get_button_text("nav_btn_back_short"),
        next_label=get_button_text("nav_btn_forward_short"),
    )
    if pag_row:
        kb_buttons.append(pag_row)

    kb_buttons.extend(
        build_inline_nav_rows(
            refresh_cb=_encode_router_clients_page_cb(tab, cur_page),
            refresh_text=get_button_text("btn_refresh"),
        )
    )
    return text, InlineKeyboardMarkup(inline_keyboard=kb_buttons)


async def render_clients_list(tab: str = "all", page: int = 0):
    clients = await get_router_clients()
    banned_ips, _, _, _ = await _fetch_router_client_rules_summary()
    return _build_clients_list_fallback(clients, tab=tab, page=page, banned_ips=banned_ips)


_ORIG_RENDER_CLIENTS_LIST = render_clients_list


async def _deliver_clients_list(
    chat_id: Any,
    *,
    message_id: Optional[Any] = None,
    tab: str = "all",
    page: int = 0,
) -> None:
    """Рендерит таблицу клиентов роутера через Rich Dashboard с откатом на HTML+кнопки."""
    if render_clients_list is not _ORIG_RENDER_CLIENTS_LIST:
        text, kb = await render_clients_list()
        if message_id is not None:
            await edit_rich_message(chat_id=chat_id, message_id=message_id, text=text, reply_markup=kb, parse_mode="HTML")
        else:
            await send_rich_message(chat_id=chat_id, text=text, reply_markup=kb, parse_mode="HTML")
        return

    clients = await get_router_clients()
    banned_ips, port_bans_by_ip, allowed_ports_by_ip, trusted_all_ips = await _fetch_router_client_rules_summary()
    rich_msg = build_router_clients_rich_message(
        clients,
        full_banned_ips=banned_ips,
        port_bans_by_ip=port_bans_by_ip,
        allowed_ports_by_ip=allowed_ports_by_ip,
        trusted_all_ips=trusted_all_ips,
        tab=tab,
        page=page,
        page_size=_ROUTER_CLIENTS_PAGE_SIZE,
        include_nav=True,
        make_client_cb=lambda ip, t, p: _encode_router_client_view_cb(ip, t, p),
        make_page_cb=_encode_router_clients_page_cb,
    )
    if rich_msg is not None:
        try:
            if message_id is not None:
                await edit_rich_message(chat_id=chat_id, message_id=message_id, text=rich_msg)
            else:
                await send_rich_message(chat_id=chat_id, text=rich_msg)
            return
        except Exception as rich_err:
            logging.warning("router_rich_clients_fallback: %s", rich_err)

    text, kb = _build_clients_list_fallback(clients, tab=tab, page=page, banned_ips=banned_ips)
    if message_id is not None:
        await edit_rich_message(chat_id=chat_id, message_id=message_id, text=text, reply_markup=kb, parse_mode="HTML")
    else:
        await send_rich_message(chat_id=chat_id, text=text, reply_markup=kb, parse_mode="HTML")


async def render_client_details(ip: str):
    ctx = await _fetch_client_details_context(ip)
    full_ban = ctx["full_ban"]
    port_bans = ctx["port_bans"]
    allowed_ports = ctx["allowed_ports"]
    rules_count = (1 if full_ban else 0) + len(port_bans) + len(allowed_ports)
    text = get_router_client_details_card(
        ctx["hostname"], ip, ctx["mac"], ctx["active"], full_ban, port_bans, allowed_ports
    )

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


_ORIG_RENDER_CLIENT_DETAILS = render_client_details


async def _deliver_client_details(
    ip: str,
    *,
    chat_id: Any,
    message_id: Optional[Any] = None,
    back_cb: str = "r_list",
) -> None:
    """Рендерит карточку клиента роутера через Rich Dashboard с откатом на HTML+кнопки."""
    if render_client_details is not _ORIG_RENDER_CLIENT_DETAILS:
        text, kb = await render_client_details(ip)
        if message_id is not None:
            await edit_rich_message(chat_id=chat_id, message_id=message_id, text=text, reply_markup=kb, parse_mode="HTML")
        else:
            await send_rich_message(chat_id=chat_id, text=text, reply_markup=kb, parse_mode="HTML")
        return

    ctx = await _fetch_client_details_context(ip)
    rich_msg = build_router_client_details_rich_message(
        ctx["hostname"],
        ip,
        ctx["mac"],
        ctx["active"],
        ctx["full_ban"],
        ctx["port_bans"],
        ctx["allowed_ports"],
        back_cb=back_cb,
    )
    if rich_msg is not None:
        try:
            if message_id is not None:
                await edit_rich_message(chat_id=chat_id, message_id=message_id, text=rich_msg)
            else:
                await send_rich_message(chat_id=chat_id, text=rich_msg)
            return
        except Exception as rich_err:
            logging.warning("router_rich_client_details_fallback: %s", rich_err)

    text, kb = await render_client_details(ip)
    if message_id is not None:
        await edit_rich_message(chat_id=chat_id, message_id=message_id, text=text, reply_markup=kb, parse_mode="HTML")
    else:
        await send_rich_message(chat_id=chat_id, text=text, reply_markup=kb, parse_mode="HTML")


# --- Стандартные команды и хэндлеры ---

@router.message(Command("router"))
async def cmd_router_clients(message: types.Message, state: FSMContext):
    """Выводит интерактивный список клиентов роутера."""
    await state.clear()
    await _deliver_clients_list(message.chat.id, message_id=None, tab="all", page=0)


@router.callback_query(F.data == "r_list")
async def cb_router_list(callback: CallbackQuery, state: FSMContext):
    """Обновляет или открывает список клиентов."""
    await state.clear()
    await _deliver_clients_list(callback.message.chat.id, message_id=callback.message.message_id, tab="all", page=0)
    await safe_callback_answer(callback)


@router.callback_query(F.data.startswith("r_clp:"))
async def cb_router_clients_page(callback: CallbackQuery, state: FSMContext):
    """Переключает вкладку фильтрации и страницу списка клиентов роутера."""
    await state.clear()
    raw = callback.data.removeprefix("r_clp:")
    parts = raw.split(":", 1)
    tab_map = {"a": "all", "o": "active", "r": "rules"}
    tab = tab_map.get(parts[0], "all")
    try:
        page = int(parts[1]) if len(parts) > 1 else 0
    except ValueError:
        page = 0
    await _deliver_clients_list(callback.message.chat.id, message_id=callback.message.message_id, tab=tab, page=page)
    await safe_callback_answer(callback)


@router.callback_query(F.data.startswith("r_clv:"))
async def cb_router_client_details_token(callback: CallbackQuery, state: FSMContext):
    """Открывает карточку клиента по короткому токену с сохранением контекста списка."""
    await state.clear()
    tok = callback.data.removeprefix("r_clv:")
    entry = _ROUTER_CLIENT_VIEW_TOKENS.get(tok)
    if not entry:
        await _deliver_clients_list(callback.message.chat.id, message_id=callback.message.message_id, tab="all", page=0)
        await safe_callback_answer(callback)
        return
    ip, back_cb = entry
    await _deliver_client_details(ip, chat_id=callback.message.chat.id, message_id=callback.message.message_id, back_cb=back_cb)
    await safe_callback_answer(callback)


@router.callback_query(F.data.startswith("r_cl:"))
async def cb_router_client_details(callback: CallbackQuery, state: FSMContext):
    """Открывает детальное меню управления клиентом."""
    await state.clear()
    ip = callback.data.removeprefix("r_cl:")
    await _deliver_client_details(ip, chat_id=callback.message.chat.id, message_id=callback.message.message_id)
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
        
    await _deliver_client_details(ip, chat_id=callback.message.chat.id, message_id=callback.message.message_id)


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
        
    await _deliver_client_details(ip, chat_id=callback.message.chat.id, message_id=callback.message.message_id)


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
        
    await _deliver_client_details(ip, chat_id=callback.message.chat.id, message_id=callback.message.message_id)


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
        
    await _deliver_client_details(ip, chat_id=message.chat.id, message_id=None)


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

    rich_msg = build_router_active_bans_rich_message(ip, full_ban, port_bans, allowed_ports)
    if rich_msg is not None:
        try:
            await edit_rich_message(
                chat_id=callback.message.chat.id,
                message_id=callback.message.message_id,
                text=rich_msg,
            )
            await safe_callback_answer(callback)
            return
        except Exception as rich_err:
            logging.warning("router_rich_active_bans_fallback: %s", rich_err)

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
        await _deliver_client_details(ip, chat_id=callback.message.chat.id, message_id=callback.message.message_id)


@router.callback_query(F.data.startswith("r_unban_all:"))
async def cb_router_unban_all_action(callback: CallbackQuery):
    ip = callback.data.removeprefix("r_unban_all:")

    await safe_callback_answer(callback, get_router_text("action_unbanning_ssh"), show_alert=False)
    success, desc = await unban_router_ip(ip)
    if success:
        await safe_callback_answer(callback, get_router_text("ip_unblocked_successfully", ip=ip), show_alert=True)
    else:
        await safe_callback_answer(callback, get_router_text("ip_unblock_failed", desc=desc), show_alert=True)

    await _deliver_client_details(ip, chat_id=callback.message.chat.id, message_id=callback.message.message_id)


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
