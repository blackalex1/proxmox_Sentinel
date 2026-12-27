import logging
import datetime
import html
import asyncio
import time
from typing import Any, Optional, Tuple
from urllib.parse import urlparse
from aiogram import Router, types, F
from aiogram.filters.command import Command
from aiogram.types import InlineKeyboardMarkup, CallbackQuery, BufferedInputFile

from core.rich import build_inline_button
from core.sender import edit_rich_message, safe_callback_answer, safe_edit_text, send_rich_message
from core.spectre_client import spectre_manager
from core.messages.keyboards import get_button_text
from core.navigation import build_inline_nav_markup, build_inline_nav_rows
from core.messages.spectre import (
    build_panel_status_fallback_keyboard,
    build_panel_status_rich_message,
    get_panel_status_message,
    get_spectre_all_locale_values,
    get_spectre_audit_logs_text,
    get_spectre_text,
    get_top_traffic_table,
)

router = Router(name="spectre_system_router")

async def _dispatch_panel_command(
    message: types.Message,
    *,
    callback_prefix: str,
    prompt_key: str,
    handler_fn,
    warn_if_empty: bool = True,
) -> None:
    """Runs handler_fn directly for single-panel setups or shows a selector keyboard."""
    items = spectre_manager.iter_panel_items()
    if not items:
        if warn_if_empty:
            await message.reply(get_spectre_text("no_panels_err"))
        return

    if len(items) == 1:
        await handler_fn(message, items[0][0])
        return

    buttons = [
        [build_inline_button(p.name, callback_data=f"{callback_prefix}:{p_key}", emoji_key="server")]
        for p_key, p in items
    ]
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await message.reply(get_spectre_text(prompt_key), reply_markup=kb, parse_mode="HTML")


async def _handle_panel_select_cb(callback: CallbackQuery, handler_fn) -> None:
    """Deletes selector prompt, runs handler_fn for selected panel, and answers callback."""
    panel_key = callback.data.split(":", 1)[1]
    await callback.message.delete()
    await handler_fn(callback.message, panel_key)
    await safe_callback_answer(callback)


@router.message(Command("backup"))
async def cmd_backup(message: types.Message):
    """
    Создает бэкап базы данных.
    """
    await _dispatch_panel_command(
        message,
        callback_prefix="spectre_backup",
        prompt_key="select_panel_backup",
        handler_fn=run_backup_for_panel,
    )

@router.callback_query(F.data.startswith("spectre_backup:"))
async def cb_backup(callback: CallbackQuery):
    await _handle_panel_select_cb(callback, run_backup_for_panel)

async def run_backup_for_panel(message: types.Message, panel_key: str):
    panel = spectre_manager.get_panel(panel_key)
    if not panel:
        await message.answer(get_spectre_text("panel_not_found"))
        return
        
    status_msg = await message.answer(get_spectre_text("backup_in_progress", name=panel.name))
    success, res = await panel.request("GET", "/api/security/backup")
    
    kb = build_inline_nav_markup(
        back_cb=f"spectre_menu:{panel_key}",
        back_text=get_spectre_text("back_to_menu_btn"),
    )
    
    if success and isinstance(res, dict) and res.get("success") and "dump" in res:
        try:
            dump_data = res["dump"]
            file_bytes = dump_data.encode("utf-8")
            timestamp = int(datetime.datetime.now().timestamp())
            document = BufferedInputFile(file_bytes, filename=f"spectre_backup_{panel.identifier}_{timestamp}.json")
            
            await status_msg.delete()
            await message.answer_document(
                document,
                caption=get_spectre_text("backup_success", name=html.escape(str(panel.name))),
                reply_markup=kb
            )
        except Exception as e:
            await safe_edit_text(status_msg, get_spectre_text("backup_send_err", error=html.escape(str(e))), parse_mode=None, reply_markup=kb)
    else:
        error_info = res.get("msg") or res.get("error") if isinstance(res, dict) else str(res or get_spectre_text("unknown_error"))
        await safe_edit_text(status_msg, get_spectre_text("backup_failed", name=html.escape(str(panel.name)), error=html.escape(str(error_info))), parse_mode=None, reply_markup=kb)

@router.message(Command("spectre_status", "panel_status"))
async def cmd_status_spectre(message: types.Message):
    """
    Выводит системный статус панели.
    """
    await _dispatch_panel_command(
        message,
        callback_prefix="spectre_status",
        prompt_key="select_panel_status",
        handler_fn=run_status_for_panel,
        warn_if_empty=False,
    )

@router.callback_query(F.data.startswith("spectre_status:"))
async def cb_status(callback: CallbackQuery):
    panel_key = callback.data.split(":", 1)[1]
    await _render_status_from_callback(callback, panel_key, refresh_toast=False)


@router.callback_query(F.data.startswith("spectre_status_refresh:"))
async def cb_status_refresh(callback: CallbackQuery):
    panel_key = callback.data.split(":", 1)[1]
    await _render_status_from_callback(callback, panel_key, refresh_toast=True)


def _resolve_panel_urls(panel: Any, settings_res: Any) -> Tuple[str, str]:
    """Возвращает (display_url, webapp_url) панели с учётом настроенного SSL-домена."""
    secret = f"/{panel.secret_path}" if getattr(panel, "secret_path", "") else ""
    display_url = str(getattr(panel, "url", "") or "").rstrip("/")
    webapp_url = f"{display_url}{secret}/" if display_url else ""
    if isinstance(settings_res, dict) and settings_res.get("ssl_domain"):
        parsed = urlparse(display_url)
        domain = settings_res["ssl_domain"]
        port_str = f":{parsed.port}" if parsed.port and parsed.port not in (80, 443) else ""
        webapp_url = f"https://{domain}{port_str}{secret}/"
    return display_url, webapp_url


async def _fetch_panel_status_telemetry(panel: Any) -> Tuple[bool, Any, Optional[dict], str, str]:
    """Параллельно запрашивает system-status и опциональные server/status + settings."""
    sys_res, srv_res, cfg_res = await asyncio.gather(
        panel.request("GET", "/api/security/system-status"),
        panel.request("GET", "/api/server/status"),
        panel.request("GET", "/api/settings"),
        return_exceptions=True,
    )

    if isinstance(sys_res, Exception) or not isinstance(sys_res, tuple) or len(sys_res) != 2:
        err_str = str(sys_res) if isinstance(sys_res, Exception) else get_spectre_text("unknown_error")
        return False, {"error": err_str}, None, str(getattr(panel, "url", "") or ""), ""

    success, res = sys_res
    server_info = None
    if not isinstance(srv_res, Exception) and isinstance(srv_res, tuple) and len(srv_res) == 2:
        srv_ok, srv_data = srv_res
        if srv_ok and isinstance(srv_data, dict) and srv_data.get("success") and isinstance(srv_data.get("obj"), dict):
            server_info = srv_data["obj"]

    settings_data = None
    if not isinstance(cfg_res, Exception) and isinstance(cfg_res, tuple) and len(cfg_res) == 2:
        cfg_ok, cfg_json = cfg_res
        if cfg_ok and isinstance(cfg_json, dict):
            settings_data = cfg_json

    display_url, webapp_url = _resolve_panel_urls(panel, settings_data)
    return success, res, server_info, display_url, webapp_url


def _extract_panel_status_args(panel_key: str, panel: Any, res: dict, server_info: Optional[dict], display_url: str, webapp_url: str) -> dict:
    """Извлекает нормализованные метрики для Rich- и HTML-шаблонов статуса."""
    stats = res.get("stats", {}) if isinstance(res, dict) else {}
    counts = res.get("counts", {}) if isinstance(res, dict) else {}

    mem = stats.get("mem", {}) or {}
    mem_curr = float(mem.get("current", 0) or 0) / (1024**3)
    mem_tot = float(mem.get("total", 0) or 0) / (1024**3)
    mem_pct = (mem_curr / mem_tot) * 100.0 if mem_tot else 0.0

    swap = stats.get("swap", {}) or {}
    swap_curr = float(swap.get("current", 0) or 0) / (1024**3)
    swap_tot = float(swap.get("total", 0) or 0) / (1024**3)
    swap_pct = float(swap.get("percent", 0.0) or ((swap_curr / swap_tot) * 100.0 if swap_tot else 0.0))

    net_io = stats.get("netIO", {}) or {}
    net_down = float(net_io.get("down", 0) or 0)
    net_up = float(net_io.get("up", 0) or 0)

    return {
        "panel_key": panel_key,
        "panel_name": panel.name,
        "cpu": float(stats.get("cpu", 0.0) or 0.0),
        "mem_curr": mem_curr,
        "mem_tot": mem_tot,
        "mem_pct": mem_pct,
        "uptime": stats.get("uptime", 0) or 0,
        "total_inbounds": int(counts.get("total_inbounds", 0) or 0),
        "total_clients": int(counts.get("total_clients", 0) or 0),
        "active_clients": int(counts.get("active_clients", 0) or 0),
        "online_clients": int(counts.get("online_clients", 0) or 0),
        "blocked_clients": int(counts.get("blocked_clients", 0) or 0),
        "swap_curr": swap_curr,
        "swap_tot": swap_tot,
        "swap_pct": swap_pct,
        "net_down": net_down,
        "net_up": net_up,
        "server_info": server_info,
        "panel_url": display_url or None,
        "webapp_url": webapp_url or None,
        "updated_ts": int(time.time()),
    }


async def _send_or_edit_status_card(
    chat_id: int,
    params: dict,
    *,
    edit_message_id: Optional[int] = None,
) -> None:
    """Отправляет или обновляет карточку статуса Вариант A с fallback на HTML-таблицу."""
    panel_key = params["panel_key"]
    rich_msg = build_panel_status_rich_message(**params)
    fallback_kb = build_panel_status_fallback_keyboard(
        panel_key,
        total_clients=params["total_clients"],
        webapp_url=params.get("webapp_url"),
    )
    fallback_html = get_panel_status_message(
        panel_name=params["panel_name"],
        cpu=params["cpu"],
        mem_curr=params["mem_curr"],
        mem_tot=params["mem_tot"],
        mem_pct=params["mem_pct"],
        uptime=params["uptime"],
        total_inbounds=params["total_inbounds"],
        total_clients=params["total_clients"],
        active_clients=params["active_clients"],
        online_clients=params["online_clients"],
        blocked_clients=params["blocked_clients"],
        swap_curr=params["swap_curr"],
        swap_tot=params["swap_tot"],
        swap_pct=params["swap_pct"],
        net_down=params["net_down"],
        net_up=params["net_up"],
    )

    if rich_msg is not None:
        try:
            if edit_message_id is not None:
                await edit_rich_message(chat_id=chat_id, message_id=edit_message_id, text=rich_msg)
            else:
                await send_rich_message(chat_id=chat_id, text=rich_msg)
            return
        except Exception as e:
            logging.warning("spectre_rich_status_fallback: %s", e)

    if edit_message_id is not None:
        await edit_rich_message(
            chat_id=chat_id,
            message_id=edit_message_id,
            text=fallback_html,
            parse_mode="HTML",
            reply_markup=fallback_kb,
        )
    else:
        await send_rich_message(
            chat_id=chat_id,
            text=fallback_html,
            parse_mode="HTML",
            reply_markup=fallback_kb,
        )


async def _render_status_from_callback(callback: CallbackQuery, panel_key: str, *, refresh_toast: bool) -> None:
    panel = spectre_manager.get_panel(panel_key)
    if not panel:
        await safe_callback_answer(callback, get_spectre_text("panel_not_found"), show_alert=True)
        return

    success, res, server_info, display_url, webapp_url = await _fetch_panel_status_telemetry(panel)
    if success and isinstance(res, dict) and res.get("success"):
        params = _extract_panel_status_args(panel_key, panel, res, server_info, display_url, webapp_url)
        await _send_or_edit_status_card(
            callback.message.chat.id,
            params,
            edit_message_id=callback.message.message_id,
        )
        toast = get_spectre_text("status_refreshed_toast") if refresh_toast else None
        await safe_callback_answer(callback, toast)
    else:
        error_info = (res.get("msg") or res.get("error")) if isinstance(res, dict) else str(res or get_spectre_text("unknown_error"))
        kb = build_inline_nav_markup(
            refresh_cb=f"spectre_status_refresh:{panel_key}",
            back_cb=f"spectre_menu:{panel_key}",
            back_text=get_spectre_text("back_to_menu_btn"),
        )
        await safe_edit_text(
            callback.message,
            get_spectre_text("status_failed", name=html.escape(str(panel.name)), error=html.escape(str(error_info or get_spectre_text("unknown_error")))),
            parse_mode=None,
            reply_markup=kb,
        )
        await safe_callback_answer(callback)


async def run_status_for_panel(message: types.Message, panel_key: str):
    panel = spectre_manager.get_panel(panel_key)
    if not panel:
        await message.answer(get_spectre_text("panel_not_found"))
        return

    status_msg = await message.answer(get_spectre_text("status_fetching", name=panel.name))
    success, res, server_info, display_url, webapp_url = await _fetch_panel_status_telemetry(panel)

    if success and isinstance(res, dict) and res.get("success"):
        params = _extract_panel_status_args(panel_key, panel, res, server_info, display_url, webapp_url)
        try:
            await _send_or_edit_status_card(
                message.chat.id,
                params,
                edit_message_id=getattr(status_msg, "message_id", None),
            )
        except Exception:
            await status_msg.delete()
            await _send_or_edit_status_card(message.chat.id, params)
    else:
        kb = build_inline_nav_markup(
            refresh_cb=f"spectre_status_refresh:{panel_key}",
            back_cb=f"spectre_menu:{panel_key}",
            back_text=get_spectre_text("back_to_menu_btn"),
        )
        error_info = (res.get("msg") or res.get("error")) if isinstance(res, dict) else str(res or get_spectre_text("unknown_error"))
        await safe_edit_text(
            status_msg,
            get_spectre_text("status_failed", name=html.escape(str(panel.name)), error=html.escape(str(error_info or get_spectre_text("unknown_error")))),
            parse_mode=None,
            reply_markup=kb,
        )

@router.callback_query(F.data.startswith("spectre_top:"))
async def cb_top_spectre(callback: CallbackQuery):
    """Отображает топ потребителей трафика выбранной панели (из карточки статуса)."""
    raw = callback.data.removeprefix("spectre_top:")
    if ":" in raw:
        panel_key, period = raw.rsplit(":", 1)
    else:
        panel_key, period = raw, "today"
    if period not in ("today", "month"):
        period = "today"

    panel = spectre_manager.get_panel(panel_key)
    if not panel:
        await safe_callback_answer(callback, get_spectre_text("panel_not_found"), show_alert=True)
        return

    success, res = await panel.request("GET", "/api/security/top-traffic", params={"period": period})
    msg = get_top_traffic_table([(panel, success, res)], period)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            build_inline_button(
                get_spectre_text("top_btn_today"),
                callback_data=f"spectre_top:{panel_key}:today",
                style="primary" if period == "today" else None,
            ),
            build_inline_button(
                get_spectre_text("top_btn_month"),
                callback_data=f"spectre_top:{panel_key}:month",
                style="primary" if period == "month" else None,
            ),
        ],
        [
            build_inline_button(get_spectre_text("top_btn_back_status"), callback_data=f"spectre_status:{panel_key}"),
            build_inline_button(get_button_text("nav_btn_menu_short"), callback_data="main_menu"),
        ],
    ])
    await edit_rich_message(
        chat_id=callback.message.chat.id,
        message_id=callback.message.message_id,
        text=msg,
        parse_mode="HTML",
        reply_markup=kb,
    )
    await safe_callback_answer(callback)


@router.message(Command("top"))
async def cmd_top_spectre(message: types.Message):
    """
    Выводит суммарные топы трафика по всем панелям, сгруппированные по нодам.
    """
    args = message.text.split(maxsplit=1)
    period = "today"
    if len(args) > 1 and args[1].strip().lower() in get_spectre_all_locale_values("top_period_month_keyword"):
        period = "month"
        
    panels_list = spectre_manager.iter_panels()
    if not panels_list:
        await message.reply(get_spectre_text("no_panels_err"))
        return
        
    status_msg = await message.reply(get_spectre_text("traffic_stats_fetching"))
    
    async def fetch_top(panel):
        success, res = await panel.request("GET", "/api/security/top-traffic", params={"period": period})
        return panel, success, res
        
    tasks = [fetch_top(p) for p in panels_list]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    
    from core.sender import edit_rich_message
    
    msg = get_top_traffic_table(results, period)
    
    await edit_rich_message(
        chat_id=message.chat.id,
        message_id=status_msg.message_id,
        text=msg,
        parse_mode="HTML"
    )

@router.message(Command("audit", "logs"))
async def cmd_audit(message: types.Message):
    """
    Выводит последние 10 действий администраторов из лога аудита.
    """
    await _dispatch_panel_command(
        message,
        callback_prefix="spectre_audit",
        prompt_key="select_panel_audit",
        handler_fn=show_audit_categories,
    )


@router.callback_query(F.data.startswith("spectre_audit:"))
async def cb_audit(callback: CallbackQuery):
    await _handle_panel_select_cb(callback, show_audit_categories)


async def show_audit_categories(message: types.Message, panel_key: str):
    panel = spectre_manager.get_panel(panel_key)
    if not panel:
        await message.answer(get_spectre_text("panel_not_found"))
        return
        
    buttons = [
        [build_inline_button(get_spectre_text("audit_cat_all"), callback_data=f"spectre_audit_cat:{panel_key}:")],
        [build_inline_button(get_spectre_text("audit_cat_logins"), callback_data=f"spectre_audit_cat:{panel_key}:login")],
        [build_inline_button(get_spectre_text("audit_cat_clients"), callback_data=f"spectre_audit_cat:{panel_key}:client")],
        [build_inline_button(get_spectre_text("audit_cat_inbounds"), callback_data=f"spectre_audit_cat:{panel_key}:inbound")],
        [build_inline_button(get_spectre_text("audit_cat_security"), callback_data=f"spectre_audit_cat:{panel_key}:block")],
        [build_inline_button(get_spectre_text("audit_cat_settings"), callback_data=f"spectre_audit_cat:{panel_key}:setting", emoji_key="gear")],
        *build_inline_nav_rows(
            back_cb=f"spectre_menu:{panel_key}",
            back_text=get_spectre_text("back_to_menu_btn"),
        ),
    ]
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await message.answer(
        get_spectre_text("select_audit_category", name=panel.name),
        parse_mode="HTML",
        reply_markup=kb
    )


@router.callback_query(F.data.startswith("spectre_audit_cat:"))
async def cb_audit_category(callback: CallbackQuery):
    raw = callback.data.removeprefix("spectre_audit_cat:")
    if ":" in raw:
        panel_key, search = raw.rsplit(":", 1)
    else:
        panel_key, search = raw, ""
    
    await callback.message.delete()
    await run_audit_for_panel(callback.message, panel_key, search=search)
    await safe_callback_answer(callback)


async def _send_html_chunks(
    message: types.Message,
    text: str,
    reply_markup: InlineKeyboardMarkup,
    max_len: int = 4000,
) -> None:
    """Отправляет длинный HTML-текст безопасными частями по границам строк (<=4000 символов)."""
    if len(text) <= max_len:
        await message.answer(text, parse_mode="HTML", reply_markup=reply_markup)
        return

    chunks = []
    current = ""
    for line in text.splitlines(keepends=True):
        if len(line) > max_len:
            if current:
                chunks.append(current)
                current = ""
            for i in range(0, len(line), max_len):
                chunks.append(line[i:i + max_len])
            continue
        if len(current) + len(line) > max_len:
            chunks.append(current)
            current = line
        else:
            current += line
    if current:
        chunks.append(current)

    for idx, chunk in enumerate(chunks):
        kb_arg = reply_markup if idx == len(chunks) - 1 else None
        await message.answer(chunk, parse_mode="HTML", reply_markup=kb_arg)


async def run_audit_for_panel(message: types.Message, panel_key: str, search: str = ""):
    panel = spectre_manager.get_panel(panel_key)
    if not panel:
        await message.answer(get_spectre_text("panel_not_found"))
        return

    escaped_panel = html.escape(str(panel.name))
    status_msg = await message.answer(get_spectre_text("audit_logs_fetching", name=escaped_panel), parse_mode="HTML")
    success, res = await panel.get_audit_logs(limit=10, search=search)

    kb_rows = [
        [build_inline_button(get_spectre_text("btn_back_to_categories"), callback_data=f"spectre_audit:{panel_key}")],
    ]
    kb_rows.extend(
        build_inline_nav_rows(
            back_cb=f"spectre_menu:{panel_key}",
            back_text=get_spectre_text("back_to_menu_btn"),
        )
    )
    kb = InlineKeyboardMarkup(inline_keyboard=kb_rows)

    if success and isinstance(res, dict) and res.get("success"):
        logs = res.get("logs", [])
        if not logs:
            await safe_edit_text(status_msg, get_spectre_text("audit_logs_empty", name=escaped_panel), reply_markup=kb)
            return

        msg = get_spectre_audit_logs_text(panel.name, logs)

        await status_msg.delete()
        await _send_html_chunks(message, msg, kb)
    else:
        error_info = (res.get("msg") or res.get("error")) if isinstance(res, dict) else str(res or get_spectre_text("unknown_error"))
        await safe_edit_text(
            status_msg,
            get_spectre_text("audit_logs_failed", name=escaped_panel, error=html.escape(str(error_info or get_spectre_text("unknown_error")))),
            reply_markup=kb,
        )
