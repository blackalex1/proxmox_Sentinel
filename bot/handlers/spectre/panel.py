import logging
import datetime
import html
import asyncio
import os
import json
from typing import Optional
from urllib.parse import urlparse
from aiogram import Router, types, F
from aiogram.filters.command import Command
from aiogram.types import InlineKeyboardMarkup, CallbackQuery, WebAppInfo

from core.spectre_client import spectre_manager
from core.env_utils import atomic_write_json
from core.messages.keyboards import get_button_text
from core.messages.spectre import get_spectre_client_profile_card, get_spectre_text
from core.navigation import build_inline_nav_rows, build_inline_pagination_row
from core.rich import build_inline_button
from core.sender import safe_callback_answer, safe_edit_text

router = Router(name="spectre_panel_router")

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
        webapp_url = f"{panel.url}/{panel.secret_path}/"
        success, settings_data = await panel.request("GET", "/api/settings")
        if success and settings_data.get("ssl_domain"):
            parsed = urlparse(panel.url)
            domain = settings_data["ssl_domain"]
            port_str = f":{parsed.port}" if parsed.port and parsed.port not in (80, 443) else ""
            webapp_url = f"https://{domain}{port_str}/{panel.secret_path}/"
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [build_inline_button(get_spectre_text("open_panel_btn", name=panel.name), web_app=WebAppInfo(url=webapp_url), style="primary")],
            [
                build_inline_button(get_spectre_text("clients_list_btn"), callback_data=f"spectre_clients:{panel_key}:0", style="primary"),
                build_inline_button(get_spectre_text("status_btn"), callback_data=f"spectre_status:{panel_key}", emoji_key="gear"),
            ],
            [
                build_inline_button(get_spectre_text("add_slave_btn"), callback_data=f"spectre_add_slave:{panel_key}", style="success"),
                build_inline_button(get_spectre_text("add_master_btn"), callback_data="spectre_add_master", style="success"),
            ],
        ])
        await message.reply(
            get_spectre_text("spectre_panel_title", name=panel.name),
            reply_markup=kb,
            parse_mode="HTML"
        )
    else:
        buttons = []
        for p_key, p in items:
            buttons.append([build_inline_button(f"📱 {p.name}", callback_data=f"spectre_menu:{p_key}")])
        buttons.append([build_inline_button(get_spectre_text("add_master_node_btn"), callback_data="spectre_add_master", style="success")])
        kb = InlineKeyboardMarkup(inline_keyboard=buttons)
        await message.reply(
            get_spectre_text("select_panel_title"),
            reply_markup=kb,
            parse_mode="HTML"
        )

@router.callback_query(F.data.startswith("spectre_menu:"))
async def cb_spectre_menu(callback: CallbackQuery):
    panel_key = callback.data.split(":", 1)[1]
    panel = spectre_manager.get_panel(panel_key)
    if not panel:
        await safe_callback_answer(callback, get_spectre_text("panel_not_found"), show_alert=True)
        return
        
    webapp_url = f"{panel.url}/{panel.secret_path}/"
    success, settings_data = await panel.request("GET", "/api/settings")
    if success and settings_data.get("ssl_domain"):
        parsed = urlparse(panel.url)
        domain = settings_data["ssl_domain"]
        port_str = f":{parsed.port}" if parsed.port and parsed.port not in (80, 443) else ""
        webapp_url = f"https://{domain}{port_str}/{panel.secret_path}/"
    menu_buttons = [
        [build_inline_button(get_spectre_text("open_webapp_btn"), web_app=WebAppInfo(url=webapp_url), style="primary")],
        [
            build_inline_button(get_spectre_text("status_btn"), callback_data=f"spectre_status:{panel_key}", emoji_key="gear"),
            build_inline_button(get_spectre_text("audit_logs_btn"), callback_data=f"spectre_audit:{panel_key}"),
        ],
        [
            build_inline_button(get_spectre_text("clients_list_btn"), callback_data=f"spectre_clients:{panel_key}:0", style="primary"),
            build_inline_button(get_spectre_text("backup_btn"), callback_data=f"spectre_backup:{panel_key}"),
        ],
    ]
    
    if panel.source_type == 'vps':
        menu_buttons.append([
            build_inline_button(get_spectre_text("vps_logs_btn"), callback_data=f"vps_auth_{panel.identifier}", emoji_key="lock")
        ])
        
    menu_buttons.append([
        build_inline_button(get_spectre_text("add_slave_btn"), callback_data=f"spectre_add_slave:{panel_key}", style="success"),
        build_inline_button(get_spectre_text("back_to_list_btn"), callback_data="spectre_list"),
    ])
    
    kb = InlineKeyboardMarkup(inline_keyboard=menu_buttons)
    await safe_edit_text(
        callback.message,
        get_spectre_text("manage_panel_title", name=panel.name),
        reply_markup=kb,
    )
    await safe_callback_answer(callback)

@router.callback_query(F.data == "spectre_list")
async def cb_spectre_list(callback: CallbackQuery):
    buttons = []
    for p_key, p in spectre_manager.iter_panel_items():
        buttons.append([build_inline_button(f"📱 {p.name}", callback_data=f"spectre_menu:{p_key}")])
    buttons.append([build_inline_button(get_spectre_text("add_master_node_btn"), callback_data="spectre_add_master", style="success")])
    buttons.extend(build_inline_nav_rows())
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await safe_edit_text(
        callback.message,
        get_spectre_text("select_panel_title"),
        reply_markup=kb,
    )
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
        
    panel = spectre_manager.get_panel(panel_key)
    if not panel:
        await safe_callback_answer(callback, get_spectre_text("panel_not_found"), show_alert=True)
        return
        
    await safe_edit_text(callback.message, get_spectre_text("loading_clients", name=panel.name))
    
    success, res = await panel.request("GET", "/api/security/search-client", params={"key": ""})
    if not success or not res.get("success"):
        await safe_edit_text(
            callback.message,
            get_spectre_text("load_clients_err", name=panel.name),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [build_inline_button(get_spectre_text("back_btn"), callback_data=f"spectre_menu:{panel_key}")]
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
                [build_inline_button(get_spectre_text("back_btn"), callback_data=f"spectre_menu:{panel_key}")]
            ]),
        )
        await safe_callback_answer(callback)
        return
        
    # Сортируем клиентов по email для удобства
    clients = sorted(clients, key=lambda x: (x.get("client", {}).get("email") if isinstance(x, dict) and "client" in x else x.get("email", "")).lower())
    
    PAGE_SIZE = 8
    total_clients = len(clients)
    total_pages = (total_clients + PAGE_SIZE - 1) // PAGE_SIZE
    
    if page < 0:
        page = 0
    if page >= total_pages:
        page = total_pages - 1
        
    offset = page * PAGE_SIZE
    page_clients = clients[offset:offset + PAGE_SIZE]
    
    # Запрашиваем список онлайн-клиентов для отображения статусов
    online_list = []
    try:
        success_online, online_res = await panel.request("POST", "/panel/api/clients/onlines")
        if success_online and online_res.get("success"):
            online_list = online_res.get("obj", [])
    except Exception as e:
        logging.error(f"Error getting online list in cb_spectre_clients: {e}")
    
    buttons = []
    for c in page_clients:
        client_info = c.get("client") if isinstance(c, dict) and "client" in c else c
        email = client_info.get("email", "unknown")
        
        # Определяем статус-иконку для кнопки
        if client_info.get("enable") != 1:
            status_icon = "🔴"
            status_emoji_key = "red"
        elif email in online_list:
            status_icon = "🟢"
            status_emoji_key = "green"
        else:
            status_icon = "⚪"
            status_emoji_key = None

        buttons.append([build_inline_button(
            f"{status_icon} {email}",
            callback_data=f"spectre_client_view:{panel_key}:{email}",
            emoji_key=status_emoji_key,
        )])

    nav_row = build_inline_pagination_row(
        page,
        total_pages,
        lambda p: f"spectre_clients:{panel_key}:{p}",
        page_label=f"{page + 1}/{total_pages}",
        prev_label=get_spectre_text("nav_back"),
        next_label=get_spectre_text("nav_forward"),
    )
    if nav_row:
        buttons.append(nav_row)
    buttons.append([build_inline_button(get_spectre_text("back_to_menu_btn"), callback_data=f"spectre_menu:{panel_key}")])
    
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await safe_edit_text(
        callback.message,
        get_spectre_text("clients_list_title", name=panel.name, total_clients=total_clients),
        reply_markup=kb,
    )
    await safe_callback_answer(callback)

async def render_spectre_client_view(chat_id: int, message_id: int, panel_key: str, email: str) -> tuple[bool, str | None]:
    """Отрисовывает карточку клиента Spectre без мутации CallbackQuery."""
    panel = spectre_manager.get_panel(panel_key)
    if not panel:
        return False, get_spectre_text("panel_not_found")

    success, res = await panel.request("GET", "/api/security/search-client", params={"key": email})
    if not success or not isinstance(res, dict) or not res.get("success") or not res.get("clients"):
        from core.sender import edit_rich_message
        await edit_rich_message(
            chat_id=chat_id,
            message_id=message_id,
            text=get_spectre_text("client_not_found_err", email=html.escape(email)),
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [build_inline_button(get_spectre_text("back_to_list_btn"), callback_data=f"spectre_clients:{panel_key}:0")]
            ])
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

    if c.get("enable") == 1:
        action_btn = build_inline_button(
            get_spectre_text("btn_ban_client"),
            callback_data=f"spectre_client_act:{panel_key}:{email}:ban",
            style="danger",
        )
    else:
        action_btn = build_inline_button(
            get_spectre_text("btn_unban_client"),
            callback_data=f"spectre_client_act:{panel_key}:{email}:unban",
            emoji_key="green",
            style="success",
        )

    msg = get_spectre_client_profile_card(panel.name, email, c, is_online=is_online)

    from handlers.history import _encode_history_cb
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [build_inline_button(get_spectre_text("btn_conn_history"), callback_data=_encode_history_cb(email, 0), emoji_key="chart", style="primary")],
        [action_btn],
        [build_inline_button(get_spectre_text("back_to_list_btn"), callback_data=f"spectre_clients:{panel_key}:0")],
    ])

    from core.sender import edit_rich_message
    await edit_rich_message(
        chat_id=chat_id,
        message_id=message_id,
        text=msg,
        parse_mode="HTML",
        reply_markup=kb
    )
    return True, None


@router.callback_query(F.data.startswith("spectre_client_view:"))
async def cb_spectre_client_view(
    callback: CallbackQuery,
    panel_key: Optional[str] = None,
    email: Optional[str] = None,
    answer_callback: bool = True,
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
    )
    if answer_callback:
        if not ok and err_msg:
            await safe_callback_answer(callback, err_msg, show_alert=True)
        else:
            await safe_callback_answer(callback)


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

    # Обновляем карточку клиента без мутации callback.data и без второго callback.answer()
    await cb_spectre_client_view(callback, panel_key=panel_key, email=email, answer_callback=False)
