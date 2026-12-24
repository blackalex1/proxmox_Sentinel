import hashlib
import logging
from typing import Dict
from aiogram import Router, F
from aiogram.types import InlineKeyboardMarkup, CallbackQuery
from core.db import execute_read_all, execute_read_one
from core.messages.history import (
    get_history_btn_text,
    get_history_clear_confirm_text,
    get_history_clear_success_text,
    get_history_empty_user_text,
    get_history_select_empty_text,
    get_history_select_text,
    get_history_user_btn_text,
    get_history_user_page_text,
)
from core.messages.keyboards import get_button_text
from core.navigation import build_inline_nav_markup, build_inline_nav_rows, build_inline_pagination_row
from core.rich import build_inline_button
from core.sender import safe_callback_answer, safe_edit_text

router = Router(name="core_history_router")

_HISTORY_USER_ALIASES: Dict[str, str] = {}


def _history_alias_token(username: str) -> str:
    return "~" + hashlib.sha256(username.encode("utf-8")).hexdigest()[:16]


def _encode_history_cb(username: str, page: int = 0) -> str:
    """Encodes a vpn_hist callback within Telegram's 64-byte UTF-8 limit."""
    direct = f"vpn_hist:{username}:{page}"
    if len(direct.encode("utf-8")) <= 64:
        return direct
    token = _history_alias_token(username)
    if len(_HISTORY_USER_ALIASES) > 5000 and token not in _HISTORY_USER_ALIASES:
        _HISTORY_USER_ALIASES.pop(next(iter(_HISTORY_USER_ALIASES)), None)
    _HISTORY_USER_ALIASES[token] = username
    return f"vpn_hist:{token}:{page}"


async def _resolve_history_username(token_or_user: str) -> str:
    """Resolves a hashed callback alias back to the full username."""
    cached = _HISTORY_USER_ALIASES.get(token_or_user)
    if cached is not None:
        return cached
    if token_or_user.startswith("~") and len(token_or_user) == 17:
        rows = await execute_read_all("SELECT DISTINCT username FROM vpn_sessions")
        for row in rows or []:
            uname = row.get("username")
            if uname:
                tok = _history_alias_token(uname)
                _HISTORY_USER_ALIASES[tok] = uname
                if tok == token_or_user:
                    return uname
    return token_or_user


@router.callback_query(F.data == "vpn_history_select")
async def callback_vpn_history_select(callback: CallbackQuery):
    # Получаем уникальных пользователей и общее число их сессий из SQLite
    users_rows = await execute_read_all(
        "SELECT username, COUNT(*) as cnt FROM vpn_sessions GROUP BY username ORDER BY username ASC"
    )
    
    if not users_rows:
        kb = build_inline_nav_markup()
        await safe_edit_text(callback.message, get_history_select_empty_text(), reply_markup=kb)
        await safe_callback_answer(callback)
        return
        
    # Формируем список кнопок пользователей
    buttons = []
    for row in users_rows:
        username = row['username']
        total_sessions = row['cnt']
        buttons.append([build_inline_button(
            get_history_user_btn_text(username=username, total_sessions=total_sessions),
            callback_data=_encode_history_cb(username, 0),
            style="primary",
        )])
        
    buttons.append([build_inline_button(get_history_btn_text("btn_clear_db"), callback_data="vpn_history_clear", style="danger", emoji_key="trash")])
    buttons.extend(build_inline_nav_rows())
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    
    await safe_edit_text(callback.message, get_history_select_text(), reply_markup=kb)
    await safe_callback_answer(callback)

@router.callback_query(F.data.startswith("vpn_hist:"))
async def callback_vpn_history_view(callback: CallbackQuery):
    raw = callback.data.removeprefix("vpn_hist:")
    if ":" in raw:
        raw_user, page_str = raw.rsplit(":", 1)
        try:
            page = int(page_str)
        except ValueError:
            page = 0
    else:
        raw_user = raw
        page = 0
    username = await _resolve_history_username(raw_user)
        
    # 1. Получаем общее число сессий пользователя
    count_row = await execute_read_one(
        "SELECT COUNT(*) as cnt FROM vpn_sessions WHERE username = ?",
        (username,)
    )
    total_sessions = count_row['cnt'] if count_row else 0
    
    if total_sessions == 0:
        kb = build_inline_nav_markup(
            back_cb="vpn_history_select",
            back_text=get_history_btn_text("btn_back_to_select"),
        )
        await safe_edit_text(callback.message, get_history_empty_user_text(username), reply_markup=kb)
        await safe_callback_answer(callback)
        return
        
    PAGE_SIZE = 4
    total_pages = (total_sessions + PAGE_SIZE - 1) // PAGE_SIZE
    
    if page < 0:
        page = 0
    if page >= total_pages:
        page = total_pages - 1
        
    # 2. Выгружаем сессии для текущей страницы (новые в начале -> ORDER BY connect_time DESC)
    offset = page * PAGE_SIZE
    page_sessions = await execute_read_all(
        "SELECT * FROM vpn_sessions WHERE username = ? ORDER BY connect_time DESC LIMIT ? OFFSET ?",
        (username, PAGE_SIZE, offset)
    )
    
    # 3. Анализируем используемые IP-адреса и частоту их использования из SQLite
    ip_rows = await execute_read_all(
        "SELECT ip, COUNT(*) as cnt FROM vpn_sessions WHERE username = ? GROUP BY ip ORDER BY cnt DESC",
        (username,)
    )
    
    msg_text = get_history_user_page_text(
        username=username,
        ip_rows=ip_rows,
        page_sessions=page_sessions,
        page=page,
        total_pages=total_pages,
        total_sessions=total_sessions,
        offset=offset,
    )
    
    # Кнопки навигации (листание влево/вправо)
    nav_buttons = []
    
    # Кнопки навигации (листание влево/вправо с DisabledButton на границах)
    nav_row = build_inline_pagination_row(
        page,
        total_pages,
        lambda p: _encode_history_cb(username, p),
        page_label=get_history_btn_text("btn_page_info", current=page + 1, total=total_pages),
        prev_label=get_history_btn_text("btn_prev"),
        next_label=get_history_btn_text("btn_next"),
    )
    nav_buttons.append(nav_row)

    # Компактный ряд возврата к выбору пользователя и в главное меню
    nav_buttons.extend(
        build_inline_nav_rows(
            back_cb="vpn_history_select",
            back_text=get_history_btn_text("btn_back_to_select"),
        )
    )
    
    kb = InlineKeyboardMarkup(inline_keyboard=nav_buttons)
    
    try:
        await safe_edit_text(callback.message, msg_text, reply_markup=kb)
    except Exception as e:
        logging.error("error_viewing_session_history", e)
    finally:
        await safe_callback_answer(callback)


@router.callback_query(F.data == "vpn_history_clear")
async def callback_vpn_history_clear(callback: CallbackQuery):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            build_inline_button(get_history_btn_text("btn_clear_confirm_yes"), callback_data="vpn_history_clear_confirm", style="danger", emoji_key="check"),
            build_inline_button(get_history_btn_text("btn_clear_confirm_no"), callback_data="vpn_history_select", emoji_key="cross"),
        ]
    ])
    await safe_edit_text(callback.message, get_history_clear_confirm_text(), reply_markup=kb)
    await safe_callback_answer(callback)


@router.callback_query(F.data == "vpn_history_clear_confirm")
async def callback_vpn_history_clear_confirm(callback: CallbackQuery):
    from core.db import execute_write
    # Сбрасываем всю таблицу сессий
    await execute_write("DELETE FROM vpn_sessions")
    
    kb = build_inline_nav_markup(
        back_cb="vpn_history_select",
        back_text=get_history_btn_text("btn_back_to_select"),
    )
    await safe_edit_text(callback.message, get_history_clear_success_text(), reply_markup=kb)
    await safe_callback_answer(callback)
