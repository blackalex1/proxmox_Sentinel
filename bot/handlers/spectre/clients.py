import logging
import datetime
import html
from aiogram import Router, types, F
from aiogram.filters.command import Command
from aiogram.types import InlineKeyboardMarkup, CallbackQuery, BufferedInputFile, InputMediaPhoto

from core.rich import build_inline_button
from core.sender import safe_callback_answer, safe_edit_text
from core.spectre_client import spectre_manager
from core.messages.spectre import (
    get_spectre_all_locale_values,
    get_spectre_allow_ip_result,
    get_spectre_ip_approved_message,
    get_spectre_ip_blocked_message,
    get_spectre_my_client_card,
    get_spectre_text,
)


router = Router(name="spectre_clients_router")

def generate_qr_code_png(data: str) -> bytes:
    import io
    import qrcode
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
        box_size=10,
        border=4,
    )
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()

@router.message(Command("my"))
async def cmd_my_spectre(message: types.Message):
    """
    Ищет информацию о подписке клиента по всем панелям.
    """
    args = message.text.split(maxsplit=1)
    if len(args) < 2:
        await message.reply(
            get_spectre_text("my_subscription_title"),
            parse_mode="HTML"
        )
        return
        
    search_key = args[1].strip()
    status_msg = await message.reply(get_spectre_text("lookup_in_progress"))
    
    try:
        found_clients = await spectre_manager.search_client_all(search_key)
        
        if not found_clients:
            await safe_edit_text(status_msg, get_spectre_text("client_not_found_everywhere"), parse_mode=None)
            return
            
        await status_msg.delete()
        
        for item in found_clients:
            c = item["client"]
            links = item["links"]
            msg = get_spectre_my_client_card(item)
            
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [build_inline_button(get_spectre_text("btn_conn_history_and_ip"), callback_data=f"vpn_hist:{c['email']}:0", emoji_key="chart", style="primary")]
            ])
            await message.answer(msg, parse_mode="HTML", reply_markup=kb)
            
            # Генерируем и отправляем QR-коды медиагруппой
            media_group = []
            for idx, link in enumerate(links):
                try:
                    qr_bytes = generate_qr_code_png(link)
                    photo_file = BufferedInputFile(qr_bytes, filename=f"qr_{idx}.png")
                    proto_name = link.split("://")[0].upper() if "://" in link else "VPN"
                    caption = get_spectre_text("qr_code_caption", protocol=proto_name, index=idx+1)
                    media_group.append(InputMediaPhoto(media=photo_file, caption=caption))
                except Exception as qr_err:
                    logging.error(f"Error generating QR code in Sentinel bot: {qr_err}")
            
            if media_group:
                try:
                    await message.answer_media_group(media=media_group)
                except Exception as send_err:
                    logging.error(f"Error sending QR media group in Sentinel bot: {send_err}")
            
    except Exception as e:
        logging.error(f"Error executing search all in bot: {e}")
        await safe_edit_text(status_msg, get_spectre_text("lookup_error", error=e), parse_mode=None)

@router.callback_query(F.data.startswith("unban_tunnel:"))
async def cb_unban_tunnel(callback: CallbackQuery):
    await safe_callback_answer(callback)
        
    tunnel_email = callback.data.split(":", 1)[1]
    
    original_text = callback.message.html_text if callback.message else ""
    # Удаляем часть с кнопкой ручной разблокировки
    for hint_text in get_spectre_all_locale_values("unbanning_tunnel_hint"):
        if hint_text in original_text:
            original_text = original_text.split(hint_text)[0].strip()
            break
        
    try:
        await safe_edit_text(
            callback.message,
            f"{original_text}\n\n" + get_spectre_text("unbanning_tunnel_progress"),
        )
    except Exception as e:
        logging.debug(f"Failed to edit unban progress message: {e}")
    
    try:
        unblock_res = await spectre_manager.enable_client_everywhere(tunnel_email)
        
        all_success, detail_lines = spectre_manager.parse_action_results(unblock_res, action="unban")
        unblock_details_str = "\n".join(detail_lines)
        
        timestamp = datetime.datetime.now().strftime("%H:%M:%S")
        if all_success:
            await safe_edit_text(
                callback.message,
                get_spectre_text("manual_unban_success_details", original_text=original_text, details=unblock_details_str, timestamp=timestamp),
            )
        else:
            await safe_edit_text(
                callback.message,
                get_spectre_text("manual_unban_failed_details", original_text=original_text, details=unblock_details_str, timestamp=timestamp),
                reply_markup=callback.message.reply_markup,
            )
    except Exception as e:
        logging.error(f"Error unbanning tunnel manually: {e}")
        await safe_edit_text(
            callback.message,
            get_spectre_text("manual_unban_error", original_text=original_text, error=e),
            reply_markup=callback.message.reply_markup,
        )

 
async def _handle_global_client_action(message: types.Message, action: str) -> None:
    """Общий обработчик команд /ban и /unban для всех подключённых панелей."""
    args = message.text.split(maxsplit=1)
    if len(args) < 2:
        await message.reply(
            get_spectre_text(f"{action}_help"),
            parse_mode="HTML"
        )
        return

    email = args[1].strip()
    status_msg = await message.reply(get_spectre_text(f"{action}_progress", email=email))

    try:
        if action == "ban":
            results = await spectre_manager.disable_client_everywhere(email)
        else:
            results = await spectre_manager.enable_client_everywhere(email)

        any_success, detail_lines = spectre_manager.parse_action_results(results, action=action)
        details_str = "\n".join(detail_lines)
        result_key = f"{action}_success_results" if any_success else f"{action}_failed_results"
        await safe_edit_text(
            status_msg,
            get_spectre_text(result_key, email=email, details=details_str),
        )
    except Exception as e:
        logging.error(f"Error executing manual {action} in Sentinel bot: {e}")
        await safe_edit_text(status_msg, get_spectre_text(f"{action}_error", error=e), parse_mode=None)


@router.message(Command("ban"))
async def cmd_ban_client(message: types.Message):
    """
    Блокирует VPN-клиента на всех панелях.
    """
    await _handle_global_client_action(message, action="ban")


@router.message(Command("unban"))
async def cmd_unban_client(message: types.Message):
    """
    Разблокирует VPN-клиента на всех панелях.
    """
    await _handle_global_client_action(message, action="unban")

@router.callback_query(F.data.startswith("tg_2fa_approve:"))
async def cb_tg_2fa_approve(callback: CallbackQuery):
    token = callback.data.split(":", 1)[1]
    
    # Ищем панель, которая примет этот токен
    success_found = False
    error_msg = None
    for _, panel in spectre_manager.iter_panel_items():
        success, res = await panel.request("POST", "/api/auth/tg-2fa/action", json={"token": token, "action": "approve"})
        if success and res.get("success"):
            success_found = True
            break
        elif success:
            error_msg = res.get("msg")
            
    if success_found:
        await safe_callback_answer(callback)
        await safe_edit_text(callback.message, get_spectre_text("tg_2fa_approved"))
    else:
        await safe_callback_answer(
            callback,
            get_spectre_text("tg_2fa_error", error=error_msg or get_spectre_text("tg_2fa_approve_failed")),
            show_alert=True,
        )

@router.callback_query(F.data.startswith("tg_2fa_block:"))
async def cb_tg_2fa_block(callback: CallbackQuery):
    parts = callback.data.split(":")
    token = parts[1]
    
    if len(parts) > 2 and parts[2] == "confirm":
        success_found = False
        error_msg = None
        for _, panel in spectre_manager.iter_panel_items():
            success, res = await panel.request("POST", "/api/auth/tg-2fa/action", json={"token": token, "action": "block"})
            if success and res.get("success"):
                success_found = True
                break
            elif success:
                error_msg = res.get("msg")
                
        if success_found:
            await safe_callback_answer(callback)
            await safe_edit_text(callback.message, get_spectre_text("tg_2fa_blocked"))
        else:
            await safe_callback_answer(
                callback,
                get_spectre_text("tg_2fa_error", error=error_msg or get_spectre_text("tg_2fa_unblock_failed")),
                show_alert=True,
            )
        return
        
    # Запрос подтверждения
    original_text = callback.message.html_text if callback.message else ""
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            build_inline_button(get_spectre_text("tg_2fa_block_confirm_btn"), callback_data=f"tg_2fa_block:{token}:confirm", emoji_key="fire", style="danger"),
            build_inline_button(get_spectre_text("tg_2fa_block_cancel_btn"), callback_data=f"tg_2fa_cancel_block:{token}")
        ]
    ])
    
    await safe_edit_text(
        callback.message,
        get_spectre_text("tg_2fa_block_confirm_text", original_text=original_text),
        reply_markup=kb,
    )
    await safe_callback_answer(callback)


@router.callback_query(F.data.startswith("tg_2fa_cancel_block:"))
async def cb_tg_2fa_cancel_block(callback: CallbackQuery):
    token = callback.data.split(":", 1)[1]
    
    original_text = callback.message.html_text if callback.message else ""
    for warning_marker in get_spectre_all_locale_values("tg_2fa_warning_marker"):
        if warning_marker in original_text:
            original_text = original_text.split(warning_marker, 1)[0]
            break
        
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            build_inline_button(get_spectre_text("tg_2fa_approve_btn"), callback_data=f"tg_2fa_approve:{token}", style="success"),
            build_inline_button(get_spectre_text("tg_2fa_block_btn"), callback_data=f"tg_2fa_block:{token}", emoji_key="cross", style="danger")
        ]
    ])
    
    await safe_edit_text(callback.message, original_text, reply_markup=kb)
    await safe_callback_answer(callback, get_spectre_text("tg_2fa_block_cancelled_alert"))


@router.callback_query(F.data.startswith("block_ip:"))
async def cb_block_ip(callback: CallbackQuery):
    """
    Handles block_ip callback:
    Format: block_ip:<panel_name>:<username>:<ip>
    """
    raw = callback.data.removeprefix("block_ip:")
    panel = None
    rem = ""
    for p in spectre_manager.iter_panels():
        if raw.startswith(f"{p.name}:"):
            panel = p
            rem = raw[len(p.name) + 1:]
            break
            
    if panel and ":" in rem:
        username, ip = rem.split(":", 1)
    else:
        parts = raw.split(":", 2)
        if len(parts) < 3:
            await safe_callback_answer(callback, get_spectre_text("invalid_data_format_alert"), show_alert=True)
            return
        panel_name = parts[0]
        username = parts[1]
        ip = parts[2]
        if not panel:
            for p in spectre_manager.iter_panels():
                if p.name == panel_name:
                    panel = p
                    break
            
    if not panel:
        await safe_callback_answer(callback, get_spectre_text("panel_not_found_alert"), show_alert=True)
        return
        
    success, res = await panel.request("POST", "/api/security/block-ip", json={"ip": ip, "email": username})
    
    if success and isinstance(res, dict) and res.get("success"):
        new_text = get_spectre_ip_blocked_message(username, ip)
        await safe_edit_text(callback.message, new_text)
        await safe_callback_answer(callback, get_spectre_text("ip_blocked_toast"), show_alert=True)
    else:
        err = res.get("msg") if isinstance(res, dict) else get_spectre_text("request_error_fallback")
        await safe_callback_answer(callback, get_spectre_text("ip_block_failed_toast", err=err), show_alert=True)


@router.callback_query(F.data.startswith("approve_ip:") | F.data.startswith("tg_allow_ip:"))
async def cb_approve_ip(callback: CallbackQuery):
    """
    Handles approve_ip / tg_allow_ip callback:
    Format: approve_ip:<username>:<ip> or tg_allow_ip:<username>:<ip>
    """
    parts = callback.data.split(":", 2)
    if len(parts) < 3 or not parts[1].strip() or not parts[2].strip():
        await safe_callback_answer(callback, get_spectre_text("invalid_data_format_alert"), show_alert=True)
        return
        
    username = parts[1].strip()
    ip = parts[2].strip()
    
    # Save to controller DB approved_ips table and sync to panels
    from services.panel_sync import approve_and_sync_ip
    success = await approve_and_sync_ip(username, ip)
    if not success:
        await safe_callback_answer(callback, get_spectre_text("ip_approve_failed"), show_alert=True)
        return

    new_text = get_spectre_ip_approved_message(username, ip)
    await safe_edit_text(callback.message, new_text)
    await safe_callback_answer(callback, get_spectre_text("ip_approved_success_toast", ip=ip), show_alert=True)



@router.message(Command("allow_ip"))
async def cmd_allow_ip_controller(message: types.Message):
    """
    Command /allow_ip <email> <ip> to approve an IP for a client via controller bot.
    """
    args = message.text.split(maxsplit=2)
    if len(args) < 2:
        await message.reply(
            get_spectre_text("allow_ip_usage"),
            parse_mode="HTML"
        )
        return
        
    username = args[1].strip()
    ip = args[2].strip() if len(args) > 2 else ""
    
    if not spectre_manager.has_panels():
        await message.reply(get_spectre_text("no_panels_connected"))
        return
        
    from services.panel_sync import approve_and_sync_ip
    ok = await approve_and_sync_ip(username, ip)

    ok_sync = bool(ok and spectre_manager.panel_count() > 0)
    await message.reply(
        get_spectre_allow_ip_result(username, ip, ok=ok_sync),
        parse_mode="HTML"
    )


