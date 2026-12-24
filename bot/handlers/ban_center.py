import html
import logging
import datetime
from aiogram import Router, F, types
from aiogram.filters.command import Command
from aiogram.types import InlineKeyboardMarkup, CallbackQuery

from core.db import execute_read_all, execute_write
from core.config import settings
from modules.router.router import unban_router_ip
from modules.proxmox.monitor.traffic.firewall import unban_local_ip
from modules.proxmox.monitor.remote.traffic.firewall import unban_remote_ip
from core.messages.ban_center import get_ban_center_table, get_ban_center_text, get_target_label
from core.messages.keyboards import get_button_text
from core.rich import build_inline_button
from core.sender import edit_rich_message, safe_callback_answer, safe_edit_text, send_rich_message

router = Router(name="core_ban_center_router")


async def render_ban_center(message_or_query) -> tuple[str, InlineKeyboardMarkup]:
    """Генерирует HTML-текст и клавиатуру для Центра блокировок."""
    # Получаем все временные блокировки из БД
    bans = await execute_read_all("SELECT * FROM temp_bans")
    
    # Фильтруем устаревшие баны и форматируют активные
    active_bans = []
    now = datetime.datetime.now()
    
    for row in bans:
        try:
            expire_dt = datetime.datetime.fromisoformat(row['expire_time'])
            if now >= expire_dt:
                # Баны, срок действия которых уже истек, удаляем из БД
                await execute_write(
                    "DELETE FROM temp_bans WHERE server_ip = ? AND dst_ip = ?",
                    (row['server_ip'], row['dst_ip'])
                )
                continue
            
            diff = expire_dt - now
            seconds = int(diff.total_seconds())
            hours = seconds // 3600
            minutes = (seconds % 3600) // 60
            secs = seconds % 60
            
            if hours > 0:
                remaining = get_ban_center_text("remaining_hours", hours=hours, minutes=minutes)
            else:
                remaining = get_ban_center_text("remaining_minutes", minutes=minutes, seconds=secs)
                
            reason = get_ban_center_text("reason_manual")
            try:
                if 'reason' in row.keys():
                    reason = row['reason'] or get_ban_center_text("reason_manual")
            except Exception:
                pass
                
            active_bans.append({
                'server_ip': row['server_ip'],
                'dst_ip': row['dst_ip'],
                'remaining': remaining,
                'label': get_target_label(row['server_ip']),
                'reason': reason
            })
        except Exception as e:
            logging.error("ban_center_error_processing_ban_record", e)
            active_bans.append({
                'server_ip': row['server_ip'],
                'dst_ip': row['dst_ip'],
                'remaining': get_ban_center_text("remaining_unknown"),
                'label': get_target_label(row['server_ip']),
                'reason': get_ban_center_text("reason_manual")
            })

    # Получаем временные блокировки портов из БД
    try:
        port_bans = await execute_read_all("SELECT * FROM temp_port_bans")
        for pb in port_bans:
            try:
                expire_time = pb['expire_time']
                if expire_time == "never":
                    remaining = get_ban_center_text("duration_forever")
                else:
                    expire_dt = datetime.datetime.fromisoformat(expire_time)
                    if now >= expire_dt:
                        await execute_write(
                            "DELETE FROM temp_port_bans WHERE server_ip = ? AND client_ip = ? AND port = ? AND protocol = ?",
                            (pb['server_ip'], pb['client_ip'], pb['port'], pb['protocol'])
                        )
                        continue
                    diff = expire_dt - now
                    seconds = int(diff.total_seconds())
                    hours = seconds // 3600
                    minutes = (seconds % 3600) // 60
                    secs = seconds % 60
                    if hours > 0:
                        remaining = get_ban_center_text("remaining_hours", hours=hours, minutes=minutes)
                    else:
                        remaining = get_ban_center_text("remaining_minutes", minutes=minutes, seconds=secs)
                        
                port = pb['port']
                proto = pb['protocol']
                client_ip = pb['client_ip']
                
                active_bans.append({
                    'server_ip': pb['server_ip'],
                    'dst_ip': f"{client_ip} ({port}/{proto})",
                    'remaining': remaining,
                    'label': get_target_label(pb['server_ip']),
                    'reason': (pb['reason'] if 'reason' in pb.keys() and pb['reason'] else get_ban_center_text("reason_port_ban")),
                    'is_port_ban': True,
                    'client_ip': client_ip,
                    'port': port,
                    'protocol': proto
                })
            except Exception as pe:
                logging.error("ban_center_error_processing_port_ban", pe)
    except Exception as e_pb:
        logging.error("ban_center_error_fetching_port_bans", e_pb)

    # Получаем заблокированные ключи из БД
    from core.db import get_state
    banned_keys = await get_state("banned_ssh_keys", [])

    # Получаем заблокированные IP входа с панелей
    import asyncio
    from core.spectre_client import spectre_manager
    banned_login_ips = []
    
    async def fetch_panel_bans(p_key, panel):
        try:
            success, res = await panel.request("GET", "api/security/banned-ips")
            if success and isinstance(res, dict) and res.get("success"):
                ips = res.get("banned_ips", [])
                result = []
                for item in ips:
                    if isinstance(item, dict):
                        ip = item.get("ip")
                        reason = item.get("reason", get_ban_center_text("reason_2fa_or_settings"))
                    else:
                        ip = item
                        reason = get_ban_center_text("reason_2fa_or_settings")
                    result.append({
                        "ip": ip,
                        "reason": reason,
                        "panel_name": panel.name,
                        "panel_key": p_key
                    })
                return result
        except Exception as e:
            logging.error(f"Error fetching banned login IPs from panel {panel.name}: {e}")
        return []

    banned_panel_clients = []
    
    async def fetch_panel_banned_clients(p_key, panel):
        try:
            success, res = await panel.request("GET", "api/security/banned-clients")
            if success and isinstance(res, dict) and res.get("success"):
                clients = res.get("banned_clients", [])
                result = []
                for item in clients:
                    result.append({
                        "email": item.get("email"),
                        "inbound_id": item.get("inbound_id"),
                        "inbound_remark": item.get("inbound_remark", "Inbound"),
                        "reason": item.get("reason", get_ban_center_text("status_blocked")),
                        "panel_name": panel.name,
                        "panel_key": p_key
                    })
                return result
        except Exception as e:
            logging.error(f"Error fetching banned clients from panel {panel.name}: {e}")
        return []

    if spectre_manager.has_panels():
        items = spectre_manager.iter_panel_items()
        tasks = [fetch_panel_bans(p_key, p) for p_key, p in items]
        tasks_c = [fetch_panel_banned_clients(p_key, p) for p_key, p in items]
        results = await asyncio.gather(*tasks)
        results_c = await asyncio.gather(*tasks_c)
        for r in results:
            banned_login_ips.extend(r)
        for r in results_c:
            banned_panel_clients.extend(r)

    text = get_ban_center_table(active_bans, banned_keys, banned_login_ips, banned_panel_clients)
    
    kb_buttons = []
    
    if active_bans:
        for ban in active_bans:
            if ban.get('is_port_ban'):
                kb_buttons.append([
                    build_inline_button(
                        get_ban_center_text("btn_unban_ip", ip=ban['dst_ip']),
                        callback_data=f"ban_center_unban_port:{ban['server_ip']}:{ban['client_ip']}:{ban['port']}:{ban['protocol']}",
                        style="success",
                    )
                ])
            else:
                kb_buttons.append([
                    build_inline_button(
                        get_ban_center_text("btn_unban_ip", ip=ban['dst_ip']),
                        callback_data=f"ban_center_unban:{ban['server_ip']}:{ban['dst_ip']}",
                        style="success",
                    )
                ])
            
    if banned_keys:
        for key in banned_keys:
            short_fp = key['fingerprint'][-12:] if len(key['fingerprint']) > 12 else key['fingerprint']
            # Кнопка разблокировки ключа
            kb_buttons.append([
                build_inline_button(
                    get_ban_center_text("btn_unban_key", fp=short_fp),
                    callback_data=f"ban_center_unbankey:{key['id']}",
                    style="success",
                )
            ])

    if banned_panel_clients:
        for c in banned_panel_clients:
            kb_buttons.append([
                build_inline_button(
                    get_ban_center_text("btn_unban_pclient", email=c['email']),
                    callback_data=f"ban_center_unban_pclient:{c['panel_key']}:{c['email']}",
                    style="success",
                )
            ])
            
    if banned_login_ips:
        for item in banned_login_ips:
            kb_buttons.append([
                build_inline_button(
                    get_ban_center_text("btn_unban_ip", ip=item['ip']) + f" ({item['panel_name']})",
                    callback_data=f"unban_login_ip_cb:{item['panel_key']}:{item['ip']}",
                    style="success",
                )
            ])
            
    # Добавляем кнопку возврата в главное меню (сохраняем 1 строку подвала)
    kb_buttons.append([
        build_inline_button(get_button_text("btn_back_to_menu"), callback_data="main_menu")
    ])
    
    reply_markup = InlineKeyboardMarkup(inline_keyboard=kb_buttons)
    return text, reply_markup

@router.message(Command("bans"))
async def cmd_bans(message: types.Message):
    """Команда /bans для открытия Центра блокировок."""
    try:
        text, reply_markup = await render_ban_center(message)
        await send_rich_message(chat_id=message.chat.id, text=text, parse_mode="HTML", reply_markup=reply_markup)
    except Exception as e:
        logging.error("ban_center_error_in_bans_handler", e)
        await message.answer(get_ban_center_text("load_err"))

@router.callback_query(F.data == "ban_center_main")
async def process_ban_center_main(callback: CallbackQuery):
    """Переход в Центр блокировок по кнопке из главного меню."""
    try:
        text, reply_markup = await render_ban_center(callback)
        await edit_rich_message(
            chat_id=callback.message.chat.id,
            message_id=callback.message.message_id,
            text=text,
            parse_mode="HTML",
            reply_markup=reply_markup
        )
    except Exception as e:
        logging.error("ban_center_error_navigating_to_ban_center", e)
        await safe_callback_answer(callback, get_ban_center_text("open_err"), show_alert=True)

@router.callback_query(F.data.startswith("ban_center_unban:") | F.data.startswith("ban_center_unban_port:"))
async def process_ban_center_unban(callback: CallbackQuery):
    """Снятие блокировки IP вручную из Центра блокировок."""
    try:
        is_port_ban = callback.data.startswith("ban_center_unban_port:")
        if is_port_ban:
            parts = callback.data.split(":", 4)
            if len(parts) < 5:
                await safe_callback_answer(callback, get_ban_center_text("invalid_callback_err"), show_alert=True)
                return
            server_ip = parts[1]
            dst_ip = parts[2]
            port = int(parts[3])
            proto = parts[4]
        else:
            parts = callback.data.split(":", 2)
            if len(parts) < 3:
                await safe_callback_answer(callback, get_ban_center_text("invalid_callback_err"), show_alert=True)
                return
            server_ip = parts[1]
            dst_ip = parts[2]
            port = None
            proto = None
            
        success = False
        desc = ""
        
        if server_ip == 'router':
            if is_port_ban:
                from modules.router.router import unban_router_port
                success, desc = await unban_router_port(dst_ip, port, proto)
            else:
                success, desc = await unban_router_ip(dst_ip)
        elif server_ip == 'local':
            success, desc = await unban_local_ip(dst_ip)
        elif isinstance(server_ip, str) and server_ip.startswith('pve@'):
            success, desc = await unban_local_ip(dst_ip, host_id=server_ip[4:])
        else:
            # Поиск VPS сервера в конфигурации
            server = settings.find_remote_server(server_ip)
            if server:
                success, desc = await unban_remote_ip(server, dst_ip)
            else:
                success = False
                desc = get_ban_center_text("vps_not_found_err", ip=server_ip)
                
        if success:
            await safe_callback_answer(callback, get_ban_center_text("unban_success_alert", ip=dst_ip), show_alert=True)
        else:
            await safe_callback_answer(callback, get_ban_center_text("unban_failed_alert", desc=desc), show_alert=True)
            
        # Обновляем сообщение Центра блокировок
        text, reply_markup = await render_ban_center(callback)
        try:
                await edit_rich_message(
                chat_id=callback.message.chat.id,
                message_id=callback.message.message_id,
                text=text,
                parse_mode="HTML",
                reply_markup=reply_markup
            )
        except Exception:
            pass # Если текст не поменялся
            
    except Exception as e:
        logging.error("ban_center_exception_during_manual_unban", e)
        await safe_callback_answer(callback, get_ban_center_text("unban_failed_alert", desc=str(e)), show_alert=True)

@router.callback_query(F.data.startswith("ban_center_unban_pclient:"))
async def process_unban_panel_client(callback: CallbackQuery):
    try:
        parts = callback.data.split(":", 2)
        if len(parts) < 3:
            await safe_callback_answer(callback, get_ban_center_text("invalid_callback_err"), show_alert=True)
            return
            
        p_key = parts[1]
        email = parts[2]
        
        from core.spectre_client import spectre_manager
        panel = spectre_manager.get_panel(p_key)
        if not panel:
            await safe_callback_answer(callback, get_ban_center_text("panel_not_found_named", panel_key=p_key), show_alert=True)
            return
            
        success, res = await panel.request("POST", "api/security/unban-client", json={"email": email})
        if success and isinstance(res, dict) and res.get("success"):
            await safe_callback_answer(callback, get_ban_center_text("pclient_unban_success_alert", email=email, panel_name=panel.name), show_alert=True)
        else:
            err_desc = res.get("msg", "Unknown error") if isinstance(res, dict) else str(res)
            await safe_callback_answer(callback, get_ban_center_text("pclient_unban_failed_alert", email=email, desc=err_desc), show_alert=True)
            
        text, reply_markup = await render_ban_center(callback)
        try:
                await edit_rich_message(
                chat_id=callback.message.chat.id,
                message_id=callback.message.message_id,
                text=text,
                parse_mode="HTML",
                reply_markup=reply_markup
            )
        except Exception:
            pass
    except Exception as e:
        logging.error(f"ban_center_exception_during_pclient_unban: {e}")
        await safe_callback_answer(callback, get_ban_center_text("pclient_unban_failed_alert", email="", desc=str(e)), show_alert=True)

def get_unban_key_cmd(keys_path: str, key_body: str) -> str:
    import shlex
    path_q = shlex.quote(keys_path)
    body_q = shlex.quote(key_body.strip() + "\n")
    return (
        f"path={path_q}; "
        f"dir=\"${{path%/*}}\"; "
        f"pdir=\"${{dir%/*}}\"; "
        f"mkdir -p \"$dir\" && "
        f"printf %s {body_q} >> \"$path\" && "
        f"owner=$(stat -c '%U:%G' \"$pdir\" 2>/dev/null || echo 'root:root') && "
        f"chown \"$owner\" \"$path\" \"$dir\" 2>/dev/null && "
        f"chmod 700 \"$dir\" 2>/dev/null && "
        f"chmod 600 \"$path\" 2>/dev/null"
    )

@router.callback_query(F.data.startswith("ban_center_unbankey:"))
async def process_ban_center_unbankey(callback: CallbackQuery):
    """Восстановление (разблокировка) SSH-ключа из Центра блокировок."""
    try:
        key_id = callback.data.removeprefix("ban_center_unbankey:")
        if not key_id:
            await safe_callback_answer(callback, get_ban_center_text("invalid_callback_err"), show_alert=True)
            return
        
        from core.db import get_state, set_state
        banned_keys = await get_state("banned_ssh_keys", [])
        
        # Находим запись ключа
        key = next((k for k in banned_keys if k['id'] == key_id), None)
        if not key:
            await safe_callback_answer(callback, get_ban_center_text("key_not_found_err"), show_alert=True)
            return
            
        success = False
        desc = ""
        
        target = key['target']
        username = key['username']
        keys_path = key['keys_path']
        key_body = key['key_body']
        
        cmd_unban = get_unban_key_cmd(keys_path, key_body)
        
        from modules.proxmox.api import proxmox_manager
        parsed_lxc = proxmox_manager.parse_lxc_node_key(target)

        if target == "local":
            success, _out, err_h = await proxmox_manager.exec_host("local", ["sh", "-c", cmd_unban], timeout=15.0)
            if not success:
                desc = err_h or "Failed to restore SSH key on local host"

        elif target.startswith("pve@"):
            success, _out, err_h = await proxmox_manager.exec_host(target[4:], [cmd_unban], timeout=15.0)
            if not success:
                desc = err_h or "Failed to restore SSH key on remote PVE host"

        elif parsed_lxc:
            hid, vmid = parsed_lxc
            success, _out, err_l = await proxmox_manager.exec_lxc(hid, vmid, ["sh", "-c", cmd_unban], timeout=15.0)
            if not success:
                desc = err_l or "Failed to restore SSH key in LXC"

        elif target.startswith("lxc_") or target.startswith("lxc@"):
            await safe_callback_answer(callback, get_ban_center_text("invalid_lxc_id_err"), show_alert=True)
            return
        else:
            # Remote VPS
            from core.config import settings
            server = settings.find_remote_server(target)
            if not server:
                success = False
                desc = get_ban_center_text("vps_not_found_err", ip=target)
            else:
                from core.remote_ssh import run_remote_ssh_cmd
                success, stdout, stderr = await run_remote_ssh_cmd(
                    server,
                    [cmd_unban]
                )
                if not success:
                    desc = stderr or stdout
                    
        if success:
            # Удаляем запись из БД
            new_banned_keys = [k for k in banned_keys if k['id'] != key_id]
            await set_state("banned_ssh_keys", new_banned_keys)
            await safe_callback_answer(callback, get_ban_center_text("restore_key_success_alert"), show_alert=True)
        else:
            await safe_callback_answer(callback, get_ban_center_text("restore_key_failed_alert", desc=desc), show_alert=True)
            
        # Обновляем сообщение Центра блокировок
        text, reply_markup = await render_ban_center(callback)
        try:
                await edit_rich_message(
                chat_id=callback.message.chat.id,
                message_id=callback.message.message_id,
                text=text,
                parse_mode="HTML",
                reply_markup=reply_markup
            )
        except Exception:
            pass
            
    except Exception as e:
        logging.error("ban_center_exception_during_manual_key_unban", e)
        await safe_callback_answer(callback, get_ban_center_text("restore_key_failed_alert", desc=str(e)), show_alert=True)


@router.message(Command("unban_login_ip"))
async def cmd_unban_login_ip(message: types.Message):
    """
    Разблокирует IP-адрес, заблокированный через 2FA-оповещения, на всех панелях.
    """
    args = message.text.split(maxsplit=1)
    if len(args) < 2:
        await message.reply(
            get_ban_center_text("unban_login_ip_help"),
            parse_mode="HTML"
        )
        return
        
    ip_to_unban = args[1].strip()
    status_msg = await message.reply(get_ban_center_text("unban_login_ip_in_progress", ip=html.escape(ip_to_unban)), parse_mode="HTML")
    
    from core.spectre_client import spectre_manager
    
    results = []
    any_success = False
    
    for panel in spectre_manager.iter_panels():
        p_name = html.escape(panel.name)
        try:
            success, res = await panel.request("POST", "api/security/unban-ip", data={"ip": ip_to_unban})
            if success and isinstance(res, dict) and res.get("success"):
                any_success = True
                results.append(get_ban_center_text("unban_login_ip_success_item", name=p_name))
            else:
                msg = html.escape(str((res.get("msg") if isinstance(res, dict) else None) or "Unknown error"))
                results.append(get_ban_center_text("unban_login_ip_failed_item", name=p_name, error=msg))
        except Exception as e:
            results.append(get_ban_center_text("unban_login_ip_failed_item", name=p_name, error=html.escape(str(e))))
            
    details_str = "\n".join(results)
    if any_success:
        await safe_edit_text(
            status_msg,
            get_ban_center_text("unban_login_ip_success", ip=html.escape(ip_to_unban), details=details_str),
        )
    else:
        await safe_edit_text(
            status_msg,
            get_ban_center_text("unban_login_ip_failed", ip=html.escape(ip_to_unban), details=details_str),
        )


@router.callback_query(F.data.startswith("unban_login_ip_cb:"))
async def cb_unban_login_ip(callback: CallbackQuery):
    parts = callback.data.split(":", 2)
    if len(parts) < 3 or not parts[1].strip() or not parts[2].strip():
        await safe_callback_answer(callback, get_ban_center_text("invalid_callback_err"), show_alert=True)
        return
    panel_key = parts[1].strip()
    ip = parts[2].strip()
    
    from core.spectre_client import spectre_manager
    panel = spectre_manager.get_panel(panel_key)
    if not panel:
        await safe_callback_answer(callback, get_ban_center_text("vps_not_found_err", ip=""), show_alert=True)
        return
        
    await safe_edit_text(
        callback.message,
        get_ban_center_text("unban_login_ip_in_progress", ip=html.escape(ip)),
    )
    
    try:
        success, res = await panel.request("POST", "api/security/unban-ip", data={"ip": ip})
        if success and isinstance(res, dict) and res.get("success"):
            await safe_callback_answer(callback, get_ban_center_text("unban_success_alert", ip=ip), show_alert=True)
        else:
            msg = (res.get("msg") if isinstance(res, dict) else None) or "Unknown error"
            await safe_callback_answer(callback, get_ban_center_text("unban_failed_alert", desc=msg), show_alert=True)
    except Exception as e:
        await safe_callback_answer(callback, get_ban_center_text("unban_failed_alert", desc=str(e)), show_alert=True)
        
    # Re-render the ban center
    text, kb = await render_ban_center(callback.message)
    try:
        await edit_rich_message(
            chat_id=callback.message.chat.id,
            message_id=callback.message.message_id,
            text=text,
            parse_mode="HTML",
            reply_markup=kb
        )
    except Exception:
        pass

