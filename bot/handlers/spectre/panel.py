from collections import OrderedDict
import logging
import datetime
import hashlib
import html
import asyncio
import os
import json
from typing import Any, Optional, Tuple
from aiogram import Router, types, F
from aiogram.filters.command import Command
from aiogram.types import InlineKeyboardMarkup, CallbackQuery, WebAppInfo

from core.spectre_client import spectre_manager
from core.env_utils import atomic_write_json
from core.messages.keyboards import get_button_text
from core.messages.spectre import (
    build_spectre_client_profile_rich_message,
    build_spectre_clients_rich_message,
    build_spectre_panel_menu_rich_message,
    build_spectre_panels_rich_message,
    get_spectre_client_profile_card,
    get_spectre_text,
)
from core.navigation import build_inline_nav_rows, build_inline_pagination_row
from core.rich import build_inline_button
import core.sender as _sender
from core.sender import safe_callback_answer, safe_edit_text

router = Router(name="spectre_panel_router")

_SPECTRE_LIST_PAGE_SIZE = 8
_SPECTRE_CLIENTS_PAGE_SIZE = 8
_MAX_CB_TOKEN_CACHE = 1024
_CLIENT_VIEW_TOKENS: "OrderedDict[str, Tuple[str, str, Optional[str]]]" = OrderedDict()
_CLIENT_ACT_TOKENS: "OrderedDict[str, Tuple[str, str, str]]" = OrderedDict()
_CLIENT_LIST_TOKENS: "OrderedDict[str, Tuple[str, str]]" = OrderedDict()
_PANEL_MENU_TOKENS: "OrderedDict[str, str]" = OrderedDict()


def _store_cb_token(cache: OrderedDict, raw_key: str, value: Any) -> str:
    """Сохраняет полезную нагрузку короткого callback-токена в ограниченном кэше."""
    tok = hashlib.sha1(raw_key.encode("utf-8")).hexdigest()[:12]
    cache[tok] = value
    cache.move_to_end(tok)
    while len(cache) > _MAX_CB_TOKEN_CACHE:
        cache.popitem(last=False)
    return tok


def _encode_panel_menu_cb(panel_key: str) -> str:
    cb = f"spectre_menu:{panel_key}"
    if len(cb.encode("utf-8")) <= 64:
        return cb
    tok = _store_cb_token(_PANEL_MENU_TOKENS, cb, panel_key)
    return f"spm:{tok}"


def _encode_client_list_cb(panel_key: str, tab: str, page: int) -> str:
    norm_tab = tab if tab in ("all", "online", "blocked") else "all"
    if norm_tab == "all":
        cb = f"spectre_clients:{panel_key}:{page}"
    else:
        cb = f"scl:{norm_tab[0]}:{page}:{panel_key}"
    if len(cb.encode("utf-8")) <= 64:
        return cb
    tok = _store_cb_token(_CLIENT_LIST_TOKENS, f"{norm_tab}:{panel_key}", (panel_key, norm_tab))
    return f"sclt:{tok}:{page}"


def _encode_client_view_cb(panel_key: str, email: str, *, back_cb: Optional[str] = None) -> str:
    cb = f"spectre_client_view:{panel_key}:{email}"
    if back_cb is None and len(cb.encode("utf-8")) <= 64:
        return cb
    tok = _store_cb_token(_CLIENT_VIEW_TOKENS, f"{panel_key}:{email}:{back_cb or ''}", (panel_key, email, back_cb))
    return f"scv:{tok}"


def _encode_client_act_cb(panel_key: str, email: str, action: str) -> str:
    cb = f"spectre_client_act:{panel_key}:{email}:{action}"
    if len(cb.encode("utf-8")) <= 64:
        return cb
    tok = _store_cb_token(_CLIENT_ACT_TOKENS, cb, (panel_key, email, action))
    return f"sca:{tok}"


async def _resolve_panel_menu_urls(panel: Any) -> Tuple[str, str]:
    """Запрашивает настройки панели и возвращает (display_url, webapp_url)."""
    from handlers.spectre.system import _resolve_panel_urls

    settings_data = None
    try:
        success, res = await panel.request("GET", "/api/settings")
        if success and isinstance(res, dict):
            settings_data = res
    except Exception as e:
        logging.debug("spectre_panel_settings_fetch_skip: %s", e)
    return _resolve_panel_urls(panel, settings_data)


def _build_panels_list_fallback(
    items: list[tuple[str, Any]],
    *,
    page: int = 0,
    include_nav: bool = True,
) -> tuple[str, InlineKeyboardMarkup]:
    total_pages = max(1, (len(items) + _SPECTRE_LIST_PAGE_SIZE - 1) // _SPECTRE_LIST_PAGE_SIZE)
    cur_page = max(0, min(total_pages - 1, page))
    start = cur_page * _SPECTRE_LIST_PAGE_SIZE
    page_items = items[start:start + _SPECTRE_LIST_PAGE_SIZE]

    buttons = [
        [build_inline_button(f"📱 {p.name}", callback_data=_encode_panel_menu_cb(p_key))]
        for p_key, p in page_items
    ]
    pag_row = build_inline_pagination_row(
        cur_page,
        total_pages,
        lambda p: f"spectre_list_page:{p}",
        page_label=f"{cur_page + 1}/{total_pages}",
        prev_label=get_button_text("nav_btn_back_short"),
        next_label=get_button_text("nav_btn_forward_short"),
    )
    if pag_row:
        buttons.append(pag_row)
    buttons.append([build_inline_button(get_spectre_text("add_master_node_btn"), callback_data="spectre_add_master", style="success")])
    if include_nav:
        buttons.extend(build_inline_nav_rows())
    return get_spectre_text("select_panel_title"), InlineKeyboardMarkup(inline_keyboard=buttons)


def _build_panel_menu_fallback(
    panel_key: str,
    panel: Any,
    webapp_url: str,
    *,
    has_multiple_panels: bool,
    from_command: bool = False,
) -> tuple[str, InlineKeyboardMarkup]:
    if from_command and not has_multiple_panels:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [build_inline_button(get_spectre_text("open_panel_btn", name=panel.name), web_app=WebAppInfo(url=webapp_url), style="primary")],
            [
                build_inline_button(get_spectre_text("clients_list_btn"), callback_data=_encode_client_list_cb(panel_key, "all", 0), style="primary"),
                build_inline_button(get_spectre_text("status_btn"), callback_data=f"spectre_status:{panel_key}", emoji_key="gear"),
            ],
            [
                build_inline_button(get_spectre_text("add_slave_btn"), callback_data=f"spectre_add_slave:{panel_key}", style="success"),
                build_inline_button(get_spectre_text("add_master_btn"), callback_data="spectre_add_master", style="success"),
            ],
        ])
        return get_spectre_text("spectre_panel_title", name=panel.name), kb

    menu_buttons = [
        [build_inline_button(get_spectre_text("open_webapp_btn"), web_app=WebAppInfo(url=webapp_url), style="primary")],
        [
            build_inline_button(get_spectre_text("status_btn"), callback_data=f"spectre_status:{panel_key}", emoji_key="gear"),
            build_inline_button(get_spectre_text("audit_logs_btn"), callback_data=f"spectre_audit:{panel_key}"),
        ],
        [
            build_inline_button(get_spectre_text("clients_list_btn"), callback_data=_encode_client_list_cb(panel_key, "all", 0), style="primary"),
            build_inline_button(get_spectre_text("backup_btn"), callback_data=f"spectre_backup:{panel_key}"),
        ],
    ]
    if getattr(panel, "source_type", None) == "vps":
        menu_buttons.append([
            build_inline_button(get_spectre_text("vps_logs_btn"), callback_data=f"vps_auth_{panel.identifier}", emoji_key="lock")
        ])
    menu_buttons.append([
        build_inline_button(get_spectre_text("add_slave_btn"), callback_data=f"spectre_add_slave:{panel_key}", style="success"),
        build_inline_button(get_spectre_text("back_to_list_btn"), callback_data="spectre_list"),
    ])
    return get_spectre_text("manage_panel_title", name=panel.name), InlineKeyboardMarkup(inline_keyboard=menu_buttons)


async def _deliver_rich_edit_or_fallback(
    target_message: types.Message,
    rich_msg: Any,
    fallback_text: str,
    fallback_kb: Optional[InlineKeyboardMarkup],
) -> None:
    """Пытается обновить сообщение через Rich Dashboard, при ошибке откатывается на HTML+кнопки."""
    if rich_msg is not None:
        try:
            await _sender.edit_rich_message(
                chat_id=target_message.chat.id,
                message_id=target_message.message_id,
                text=rich_msg,
            )
            return
        except Exception as e:
            logging.warning("spectre_rich_edit_fallback: %s", e)
    await safe_edit_text(target_message, fallback_text, reply_markup=fallback_kb)


async def _render_spectre_panels_screen(
    target_message: types.Message,
    *,
    page: int = 0,
    is_edit: bool,
) -> None:
    items = spectre_manager.iter_panel_items()
    rich_msg = build_spectre_panels_rich_message(
        items,
        page=page,
        page_size=_SPECTRE_LIST_PAGE_SIZE,
        include_nav=is_edit,
        make_open_cb=_encode_panel_menu_cb,
    )
    fallback_text, fallback_kb = _build_panels_list_fallback(items, page=page, include_nav=is_edit)
    if is_edit:
        await _deliver_rich_edit_or_fallback(target_message, rich_msg, fallback_text, fallback_kb)
        return
    if rich_msg is not None:
        try:
            await _sender.send_rich_message(chat_id=target_message.chat.id, text=rich_msg)
            return
        except Exception as e:
            logging.warning("spectre_rich_send_fallback: %s", e)
    await target_message.reply(fallback_text, reply_markup=fallback_kb, parse_mode="HTML")


async def _render_spectre_panel_menu_screen(
    target_message: types.Message,
    panel_key: str,
    panel: Any,
    *,
    has_multiple_panels: bool,
    is_edit: bool,
) -> None:
    display_url, webapp_url = await _resolve_panel_menu_urls(panel)
    rich_msg = build_spectre_panel_menu_rich_message(
        panel_key,
        panel,
        display_url=display_url,
        webapp_url=webapp_url,
        has_multiple_panels=has_multiple_panels,
    )
    fallback_text, fallback_kb = _build_panel_menu_fallback(
        panel_key,
        panel,
        webapp_url,
        has_multiple_panels=has_multiple_panels,
        from_command=not is_edit,
    )
    if is_edit:
        await _deliver_rich_edit_or_fallback(target_message, rich_msg, fallback_text, fallback_kb)
        return
    if rich_msg is not None:
        try:
            await _sender.send_rich_message(chat_id=target_message.chat.id, text=rich_msg)
            return
        except Exception as e:
            logging.warning("spectre_rich_send_fallback: %s", e)
    await target_message.reply(fallback_text, reply_markup=fallback_kb, parse_mode="HTML")


@router.message(Command("panel"))
async def cmd_panel(message: types.Message):
    """
    Открывает меню управления Spectre Panel.
    """
    items = spectre_manager.iter_panel_items()
    if not items:
        await message.reply(get_spectre_text("panel_not_found_err"))
        return

    if len(items) == 1:
        panel_key, panel = items[0]
        await _render_spectre_panel_menu_screen(
            message,
            panel_key,
            panel,
            has_multiple_panels=False,
            is_edit=False,
        )
    else:
        await _render_spectre_panels_screen(message, page=0, is_edit=False)


@router.callback_query(F.data.startswith("spectre_menu:"))
async def cb_spectre_menu(callback: CallbackQuery):
    panel_key = callback.data.split(":", 1)[1]
    panel = spectre_manager.get_panel(panel_key)
    if not panel:
        await safe_callback_answer(callback, get_spectre_text("panel_not_found"), show_alert=True)
        return

    await _render_spectre_panel_menu_screen(
        callback.message,
        panel_key,
        panel,
        has_multiple_panels=spectre_manager.panel_count() > 1,
        is_edit=True,
    )
    await safe_callback_answer(callback)


@router.callback_query(F.data.startswith("spm:"))
async def cb_spectre_menu_token(callback: CallbackQuery):
    tok = callback.data.split(":", 1)[1]
    panel_key = _PANEL_MENU_TOKENS.get(tok)
    panel = spectre_manager.get_panel(panel_key) if panel_key else None
    if not panel:
        await safe_callback_answer(callback, get_spectre_text("panel_not_found"), show_alert=True)
        return
    await _render_spectre_panel_menu_screen(
        callback.message,
        panel_key,
        panel,
        has_multiple_panels=spectre_manager.panel_count() > 1,
        is_edit=True,
    )
    await safe_callback_answer(callback)


@router.callback_query(F.data == "spectre_list")
async def cb_spectre_list(callback: CallbackQuery):
    await _render_spectre_panels_screen(callback.message, page=0, is_edit=True)
    await safe_callback_answer(callback)


@router.callback_query(F.data.startswith("spectre_list_page:"))
async def cb_spectre_list_page(callback: CallbackQuery):
    try:
        page = int(callback.data.split(":", 1)[1])
    except ValueError:
        page = 0
    await _render_spectre_panels_screen(callback.message, page=page, is_edit=True)
    await safe_callback_answer(callback)

@router.callback_query(F.data.startswith("spectre_add_slave:"))
async def cb_add_slave(callback: CallbackQuery):
    panel_key = callback.data.split(":", 1)[1]
    panel = spectre_manager.get_panel(panel_key)
    if not panel:
        await safe_callback_answer(callback, get_spectre_text("panel_not_found"), show_alert=True)
        return
        
    await safe_edit_text(
        callback.message,
        get_spectre_text("generating_join_code", name=panel.name),
    )
    
    # Запрос join-code с Мастер-панели
    success, res = await panel.request("POST", "/api/nodes/join-code")
    if success and "code" in res:
        join_code = res["code"]
        expires_at = res["expires_at"]
        dt = datetime.datetime.fromtimestamp(expires_at)
        expiry_str = dt.strftime("%d.%m %H:%M:%S")
        
        master_url = res.get("master_url")
        if not master_url:
            master_url = f"{panel.url}"
            if panel.secret_path:
                master_url += f"/{panel.secret_path}"
            
        msg = get_spectre_text(
            "add_slave_title",
            name=panel.name,
            join_code=join_code,
            expiry_str=expiry_str,
            master_url=master_url
        )
        
        back_data = f"spectre_menu:{panel_key}" if spectre_manager.panel_count() > 1 else "spectre_list"
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [build_inline_button(get_spectre_text("back_btn"), callback_data=back_data)]
        ])
        await safe_edit_text(callback.message, msg, reply_markup=kb)
    else:
        error_info = res.get("msg") or res.get("error") or get_spectre_text("unknown_error")
        back_data = f"spectre_menu:{panel_key}" if spectre_manager.panel_count() > 1 else "spectre_list"
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [build_inline_button(get_spectre_text("back_btn"), callback_data=back_data)]
        ])
        await safe_edit_text(
            callback.message,
            get_spectre_text("generating_error", name=panel.name, error_info=error_info),
            reply_markup=kb,
        )
        
    await safe_callback_answer(callback)

@router.callback_query(F.data == "spectre_add_master")
async def cb_add_master(callback: CallbackQuery):
    msg = get_spectre_text("add_master_title")
    back_data = "spectre_list"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [build_inline_button(get_spectre_text("back_btn"), callback_data=back_data)]
    ])
    await safe_edit_text(callback.message, msg, reply_markup=kb)
    await safe_callback_answer(callback)

@router.message(Command("setup_slave"))
async def cmd_setup_slave(message: types.Message):
    """
    Команда для автоматической настройки текущего сервера в качестве слейв-ноды.
    Формат: /setup_slave <master_url> <join_code>
    """
    args = message.text.split(maxsplit=2)
    if len(args) < 3:
        await message.reply(
            get_spectre_text("setup_slave_help"),
            parse_mode="HTML"
        )
        return
        
    master_url = args[1].strip()
    join_code = args[2].strip()
    
    status_msg = await message.reply(get_spectre_text("setup_slave_init"))
    
    try:
        from cryptography.hazmat.primitives.asymmetric import ed25519
        import aiohttp
        
        # 1. Генерируем ключи Ed25519
        private_key = ed25519.Ed25519PrivateKey.generate()
        priv_hex = private_key.private_bytes_raw().hex()
        pub_hex = private_key.public_key().public_bytes_raw().hex()
        
        # 2. Выполняем запрос регистрации к Мастеру
        register_url = f"{master_url.rstrip('/')}/api/nodes/register"
        payload = {
            "join_code": join_code,
            "public_key": pub_hex
        }
        
        connector = aiohttp.TCPConnector(ssl=False)
        async with aiohttp.ClientSession(connector=connector) as session:
            async with session.post(register_url, json=payload, timeout=15) as response:
                if response.status != 200:
                    text = await response.text()
                    await status_msg.edit_text(
                        get_spectre_text("setup_slave_rejected", status=response.status, error_info=text[:200])
                    )
                    return
                    
                data = await response.json()
                
        # 3. Находим путь к установленной локальной панели
        candidate_paths = [
            "/opt/spectre-panel",
            "/root/Spectre-panel",
            "/home/spectre-panel",
            "/app",
            "/opt/Spectre-panel"
        ]
        
        # fallback to adjacent directory for development/Windows
        base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))) # PycharmProjects
        panel_dev_dir = os.path.join(base_dir, "panel")
        if os.path.exists(panel_dev_dir):
            candidate_paths.insert(0, panel_dev_dir)
            
        target_dir = None
        for path in candidate_paths:
            if os.path.exists(path):
                target_dir = path
                break
                
        if not target_dir:
            target_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            
        config_path = os.path.join(target_dir, "node_config.json")
        
        # Сохраняем конфиг ноды
        config = {
            "node_id": data["node_id"],
            "node_api_token": data["node_api_token"],
            "master_public_key": data["master_public_key"],
            "master_url": master_url,
            "private_key": priv_hex,
            "public_key": pub_hex
        }
        
        atomic_write_json(config_path, config, indent=4, ensure_ascii=True, mode=0o600)
            
        await safe_edit_text(
            status_msg,
            get_spectre_text("setup_slave_success", node_id=data["node_id"], config_path=config_path),
            parse_mode=None,
        )
    except Exception as e:
        logging.error(f"Error in setup_slave handler: {e}")
        await safe_edit_text(status_msg, get_spectre_text("setup_slave_error", error_info=str(e)), parse_mode=None)


@router.callback_query(F.data.startswith("ctrl_term_sess:"))
async def cb_ctrl_term_sess(callback: CallbackQuery):
    # Format: ctrl_term_sess:<p_key>:<username>:<ip>
    raw = callback.data.removeprefix("ctrl_term_sess:")
    p_key, rem = spectre_manager.find_panel_by_prefix(raw)

    if not p_key:
        parts = raw.split(":", 2)
        if len(parts) >= 3:
            p_key, username, ip = parts[0], parts[1], parts[2]
        else:
            await safe_callback_answer(callback, get_spectre_text("data_format_err"), show_alert=True)
            return
    else:
        if ":" in rem:
            username, ip = rem.split(":", 1)
        else:
            await safe_callback_answer(callback, get_spectre_text("data_format_err"), show_alert=True)
            return

    panel = spectre_manager.get_panel(p_key)
    if not panel:
        await safe_callback_answer(callback, get_spectre_text("panel_not_found_or_disabled"), show_alert=True)
        return

    try:
        # 1. Получаем список сессий
        success, res = await panel.request("GET", "/api/security/sessions")
        if not success or not res.get("success"):
            await safe_callback_answer(callback, get_spectre_text("sessions_fetch_err"), show_alert=True)
            return

        sessions = res.get("sessions", [])
        terminated = 0
        for s in sessions:
            if s["username"] == username and (s["ip_address"] == ip or ip == "unknown" or not ip):
                # 2. Терминируем сессию
                term_success, term_res = await panel.request("POST", "/api/security/sessions/terminate", json={"session_id": s["session_id"]})
                if term_success and term_res.get("success"):
                    terminated += 1

        if terminated > 0:
            await safe_edit_text(
                callback.message,
                callback.message.html_text + get_spectre_text("sessions_terminated", username=username, ip=ip, terminated=terminated),
            )
            await safe_callback_answer(callback, get_spectre_text("sessions_terminated_alert"), show_alert=False)
        else:
            await safe_callback_answer(callback, get_spectre_text("no_active_sessions_err"), show_alert=True)
    except Exception as e:
        logging.error(f"Error terminating session via controller callback: {e}")
        await safe_callback_answer(callback, get_spectre_text("error_alert", error=str(e)), show_alert=True)


@router.callback_query(F.data.startswith("ctrl_reset_pwd:"))
async def cb_ctrl_reset_pwd(callback: CallbackQuery):
    # Format: ctrl_reset_pwd:<p_key>:<username>
    raw = callback.data.removeprefix("ctrl_reset_pwd:")
    p_key, username = spectre_manager.find_panel_by_prefix(raw)

    if not p_key:
        if ":" in raw:
            p_key, username = raw.rsplit(":", 1)
        else:
            await safe_callback_answer(callback, get_spectre_text("data_format_err"), show_alert=True)
            return

    panel = spectre_manager.get_panel(p_key)
    if not panel:
        await safe_callback_answer(callback, get_spectre_text("panel_not_found_or_disabled"), show_alert=True)
        return

    try:
        status, new_pwd, error_msg = await spectre_manager.reset_panel_admin_password(panel, username)
        if status == "not_found":
            await safe_callback_answer(callback, get_spectre_text("panel_not_found_or_disabled"), show_alert=True)
            return
        if status == "unsupported":
            await safe_callback_answer(callback, get_spectre_text("reset_pwd_manual_unsupported"), show_alert=True)
            return
        if status == "ok" and new_pwd:
            await safe_edit_text(
                callback.message,
                callback.message.html_text + get_spectre_text("reset_pwd_success", username=username, new_pwd=new_pwd),
            )
            await safe_callback_answer(callback, get_spectre_text("reset_pwd_success_alert"), show_alert=False)
        else:
            await safe_callback_answer(callback, get_spectre_text("reset_pwd_failed", error_info=error_msg), show_alert=True)
    except Exception as e:
        logging.error(f"Error resetting password via controller callback: {e}")
        await safe_callback_answer(callback, get_spectre_text("error_alert", error=str(e)), show_alert=True)


# --- Управление клиентами и просмотр статистики ---

async def _render_spectre_clients_screen(
    callback: CallbackQuery,
    panel_key: str,
    *,
    tab: str = "all",
    page: int = 0,
) -> None:
    """Рендерит список клиентов Sentinel Panel через Rich Dashboard с фоллбэком на кнопки."""
    panel = spectre_manager.get_panel(panel_key)
    if not panel:
        await safe_callback_answer(callback, get_spectre_text("panel_not_found"), show_alert=True)
        return

    success, res = await panel.request("GET", "/api/security/search-client", params={"key": ""})
    if not success or not isinstance(res, dict) or not res.get("success"):
        await safe_edit_text(
            callback.message,
            get_spectre_text("load_clients_err", name=panel.name),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [build_inline_button(get_spectre_text("back_btn"), callback_data=_encode_panel_menu_cb(panel_key))]
            ]),
        )
        await safe_callback_answer(callback)
        return

    clients = res.get("clients", [])
    if not clients:
        await safe_edit_text(
            callback.message,
            get_spectre_text("clients_list_empty", name=panel.name),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [build_inline_button(get_spectre_text("back_btn"), callback_data=_encode_panel_menu_cb(panel_key))]
            ]),
        )
        await safe_callback_answer(callback)
        return

    clients = sorted(
        clients,
        key=lambda x: (
            x.get("client", {}).get("email")
            if isinstance(x, dict) and isinstance(x.get("client"), dict)
            else x.get("email", "")
        ).lower(),
    )

    online_list: list[str] = []
    try:
        success_online, online_res = await panel.request("POST", "/panel/api/clients/onlines")
        if success_online and isinstance(online_res, dict) and online_res.get("success"):
            online_list = online_res.get("obj", []) or []
    except Exception as e:
        logging.error(f"Error getting online list in cb_spectre_clients: {e}")

    norm_tab = tab if tab in ("all", "online", "blocked") else "all"
    online_set = {str(x) for x in online_list}

    if norm_tab == "online":
        filtered_clients = [
            c for c in clients
            if ((c.get("client") if isinstance(c, dict) and isinstance(c.get("client"), dict) else c).get("enable") == 1)
            and ((c.get("client") if isinstance(c, dict) and isinstance(c.get("client"), dict) else c).get("email", "unknown") in online_set)
        ]
    elif norm_tab == "blocked":
        filtered_clients = [
            c for c in clients
            if ((c.get("client") if isinstance(c, dict) and isinstance(c.get("client"), dict) else c).get("enable") != 1)
        ]
    else:
        filtered_clients = clients

    total_filtered = len(filtered_clients)
    total_pages = max(1, (total_filtered + _SPECTRE_CLIENTS_PAGE_SIZE - 1) // _SPECTRE_CLIENTS_PAGE_SIZE)
    cur_page = max(0, min(total_pages - 1, int(page)))

    back_to_list_cb = _encode_client_list_cb(panel_key, norm_tab, cur_page)
    rich_msg = build_spectre_clients_rich_message(
        panel_key,
        panel.name,
        clients,
        online_list,
        tab=norm_tab,
        page=cur_page,
        page_size=_SPECTRE_CLIENTS_PAGE_SIZE,
        make_view_cb=lambda email: _encode_client_view_cb(panel_key, email, back_cb=back_to_list_cb if (norm_tab != "all" or cur_page > 0) else None),
        make_page_cb=lambda t, p: _encode_client_list_cb(panel_key, t, p),
    )

    offset = cur_page * _SPECTRE_CLIENTS_PAGE_SIZE
    page_clients = filtered_clients[offset:offset + _SPECTRE_CLIENTS_PAGE_SIZE]
    buttons = []
    for c in page_clients:
        client_info = c.get("client") if isinstance(c, dict) and isinstance(c.get("client"), dict) else c
        email = client_info.get("email", "unknown")
        if client_info.get("enable") != 1:
            status_icon = "🔴"
            status_emoji_key = "red"
        elif email in online_set:
            status_icon = "🟢"
            status_emoji_key = "green"
        else:
            status_icon = "⚪"
            status_emoji_key = None

        buttons.append([build_inline_button(
            f"{status_icon} {email}",
            callback_data=_encode_client_view_cb(panel_key, email),
            emoji_key=status_emoji_key,
        )])

    nav_row = build_inline_pagination_row(
        cur_page,
        total_pages,
        lambda p: _encode_client_list_cb(panel_key, norm_tab, p),
        page_label=f"{cur_page + 1}/{total_pages}",
        prev_label=get_spectre_text("nav_back"),
        next_label=get_spectre_text("nav_forward"),
    )
    if nav_row:
        buttons.append(nav_row)
    buttons.append([build_inline_button(get_spectre_text("back_to_menu_btn"), callback_data=_encode_panel_menu_cb(panel_key))])

    fallback_kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    fallback_text = get_spectre_text("clients_list_title", name=panel.name, total_clients=len(clients))
    await _deliver_rich_edit_or_fallback(callback.message, rich_msg, fallback_text, fallback_kb)
    await safe_callback_answer(callback)


@router.callback_query(F.data.startswith("spectre_clients:"))
async def cb_spectre_clients(callback: CallbackQuery):
    raw = callback.data.removeprefix("spectre_clients:")
    if ":" in raw:
        panel_key, page_str = raw.rsplit(":", 1)
        try:
            page = int(page_str)
        except ValueError:
            page = 0
    else:
        panel_key = raw
        page = 0
    await _render_spectre_clients_screen(callback, panel_key, tab="all", page=page)


@router.callback_query(F.data.startswith("scl:"))
async def cb_spectre_clients_filtered(callback: CallbackQuery):
    raw = callback.data.removeprefix("scl:")
    parts = raw.split(":", 2)
    if len(parts) != 3:
        await safe_callback_answer(callback, get_spectre_text("data_format_err"), show_alert=True)
        return
    tab_code, page_str, panel_key = parts
    tab_map = {"a": "all", "o": "online", "b": "blocked"}
    tab = tab_map.get(tab_code, "all")
    try:
        page = int(page_str)
    except ValueError:
        page = 0
    await _render_spectre_clients_screen(callback, panel_key, tab=tab, page=page)


@router.callback_query(F.data.startswith("sclt:"))
async def cb_spectre_clients_tokenized(callback: CallbackQuery):
    raw = callback.data.removeprefix("sclt:")
    parts = raw.split(":", 1)
    tok = parts[0]
    try:
        page = int(parts[1]) if len(parts) > 1 else 0
    except ValueError:
        page = 0
    entry = _CLIENT_LIST_TOKENS.get(tok)
    if not entry:
        await safe_callback_answer(callback, get_spectre_text("panel_not_found"), show_alert=True)
        return
    panel_key, tab = entry
    await _render_spectre_clients_screen(callback, panel_key, tab=tab, page=page)


async def render_spectre_client_view(
    chat_id: int,
    message_id: int,
    panel_key: str,
    email: str,
    *,
    back_cb: Optional[str] = None,
) -> tuple[bool, str | None]:
    """Отрисовывает карточку клиента Spectre без мутации CallbackQuery."""
    panel = spectre_manager.get_panel(panel_key)
    if not panel:
        return False, get_spectre_text("panel_not_found")

    clients_back = back_cb or _encode_client_list_cb(panel_key, "all", 0)
    success, res = await panel.request("GET", "/api/security/search-client", params={"key": email})
    if not success or not isinstance(res, dict) or not res.get("success") or not res.get("clients"):
        await _sender.edit_rich_message(
            chat_id=chat_id,
            message_id=message_id,
            text=get_spectre_text("client_not_found_err", email=html.escape(email)),
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [build_inline_button(get_spectre_text("back_to_list_btn"), callback_data=clients_back)]
            ]),
        )
        return True, None

    item = res["clients"][0]
    c = item.get("client") if isinstance(item, dict) and "client" in item else item

    is_online = False
    try:
        success_online, online_res = await panel.request("POST", "/panel/api/clients/onlines")
        if success_online and isinstance(online_res, dict) and online_res.get("success"):
            online_list = online_res.get("obj", [])
            if email in online_list:
                is_online = True
    except Exception as e:
        logging.error(f"Error checking online status for {email}: {e}")

    act_name = "ban" if c.get("enable") == 1 else "unban"
    action_cb = _encode_client_act_cb(panel_key, email, act_name)
    if c.get("enable") == 1:
        action_btn = build_inline_button(
            get_spectre_text("btn_ban_client"),
            callback_data=action_cb,
            style="danger",
        )
    else:
        action_btn = build_inline_button(
            get_spectre_text("btn_unban_client"),
            callback_data=action_cb,
            emoji_key="green",
            style="success",
        )

    from handlers.history import _encode_history_cb
    history_cb = _encode_history_cb(email, 0)
    refresh_cb = _encode_client_view_cb(panel_key, email)

    rich_msg = build_spectre_client_profile_rich_message(
        panel_key,
        panel.name,
        email,
        c,
        is_online=is_online,
        history_cb=history_cb,
        action_cb=action_cb,
        back_cb=clients_back,
        refresh_cb=refresh_cb,
    )
    if rich_msg is not None:
        try:
            await _sender.edit_rich_message(
                chat_id=chat_id,
                message_id=message_id,
                text=rich_msg,
            )
            return True, None
        except Exception as e:
            logging.warning("spectre_rich_client_view_fallback: %s", e)

    msg = get_spectre_client_profile_card(panel.name, email, c, is_online=is_online)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [build_inline_button(get_spectre_text("btn_conn_history"), callback_data=history_cb, emoji_key="chart", style="primary")],
        [action_btn],
        [build_inline_button(get_spectre_text("back_to_list_btn"), callback_data=clients_back)],
    ])
    await _sender.edit_rich_message(
        chat_id=chat_id,
        message_id=message_id,
        text=msg,
        parse_mode="HTML",
        reply_markup=kb,
    )
    return True, None


@router.callback_query(F.data.startswith("scv:"))
async def cb_spectre_client_view_token(callback: CallbackQuery):
    tok = callback.data.split(":", 1)[1]
    entry = _CLIENT_VIEW_TOKENS.get(tok)
    if not entry:
        await safe_callback_answer(callback, get_spectre_text("panel_not_found"), show_alert=True)
        return
    panel_key, email, back_cb = entry
    await cb_spectre_client_view(callback, panel_key=panel_key, email=email, back_cb=back_cb)


@router.callback_query(F.data.startswith("spectre_client_view:"))
async def cb_spectre_client_view(
    callback: CallbackQuery,
    panel_key: Optional[str] = None,
    email: Optional[str] = None,
    answer_callback: bool = True,
    back_cb: Optional[str] = None,
):
    if panel_key is None or email is None:
        raw = callback.data.removeprefix("spectre_client_view:")
        panel_key, email = spectre_manager.find_panel_by_prefix(raw)
        if not panel_key:
            if ":" in raw:
                panel_key, email = raw.rsplit(":", 1)
            else:
                panel_key, email = raw, ""

    ok, err_msg = await render_spectre_client_view(
        callback.message.chat.id,
        callback.message.message_id,
        panel_key,
        email,
        back_cb=back_cb,
    )
    if answer_callback:
        if not ok and err_msg:
            await safe_callback_answer(callback, err_msg, show_alert=True)
        else:
            await safe_callback_answer(callback)


async def _execute_client_action(callback: CallbackQuery, panel_key: str, email: str, action: str) -> None:
    panel = spectre_manager.get_panel(panel_key)
    if not panel:
        await safe_callback_answer(callback, get_spectre_text("panel_not_found"), show_alert=True)
        return

    if action == "ban":
        success, res = await panel.request("POST", "/api/security/disable-client", data={"email": email})
        success_msg = get_spectre_text("act_banned_success")
    else:
        success, res = await panel.request("POST", "/api/security/enable-client", data={"email": email})
        success_msg = get_spectre_text("act_unbanned_success")

    ok = success and isinstance(res, dict) and res.get("success", False)
    desc = (res.get("msg") if isinstance(res, dict) else None) or (get_spectre_text("act_panel_error") if not ok else "OK")

    if ok:
        await safe_callback_answer(callback, get_spectre_text("act_success_alert", success_msg=success_msg), show_alert=True)
    else:
        await safe_callback_answer(callback, get_spectre_text("act_failed_alert", desc=desc), show_alert=True)

    await cb_spectre_client_view(callback, panel_key=panel_key, email=email, answer_callback=False)


@router.callback_query(F.data.startswith("sca:"))
async def cb_spectre_client_act_token(callback: CallbackQuery):
    tok = callback.data.split(":", 1)[1]
    entry = _CLIENT_ACT_TOKENS.get(tok)
    if not entry:
        await safe_callback_answer(callback, get_spectre_text("data_format_err"), show_alert=True)
        return
    panel_key, email, action = entry
    await _execute_client_action(callback, panel_key, email, action)


@router.callback_query(F.data.startswith("spectre_client_act:"))
async def cb_spectre_client_act(callback: CallbackQuery):
    raw = callback.data.removeprefix("spectre_client_act:")
    if ":" not in raw:
        await safe_callback_answer(callback, get_spectre_text("data_format_err"), show_alert=True)
        return
    rest, action = raw.rsplit(":", 1)
    panel_key, email = spectre_manager.find_panel_by_prefix(rest)
    if not panel_key:
        if ":" in rest:
            panel_key, email = rest.rsplit(":", 1)
        else:
            panel_key, email = rest, ""

    await _execute_client_action(callback, panel_key, email, action)
