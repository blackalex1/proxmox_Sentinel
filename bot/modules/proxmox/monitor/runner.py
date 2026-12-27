import asyncio
import logging
import posixpath

from core.config import settings
from core.task_registry import spawn_background_task
from core.messages.spectre import (
    get_ips_autoblock_alert_audit,
    get_login_success_alert,
    get_spectre_2fa_alert,
    get_spectre_auto_backup_caption,
    get_spectre_text,
)
from .utils import send_alert_to_admins
from .resources import monitor_lxc_resources
from .auth import monitor_lxc_auth
from .traffic import monitor_lxc_traffic
from .traffic.garbage import monitor_expired_bans
from .remote import monitor_remote_server

async def start_all_lxc_monitors():
    """Инициализация и запуск всех фоновых асинхронных задач мониторинга LXC и удаленных серверов."""
    # 0. Запускаем фоновый Garbage Collector для очистки просроченных временных блокировок
    spawn_background_task(monitor_expired_bans(), name="monitor_expired_bans")
    
    # 1. Запускаем опрос ресурсов
    spawn_background_task(monitor_lxc_resources(), name="monitor_lxc_resources")
    
    # 2. Запускаем tailer-watcher авторизаций
    spawn_background_task(monitor_lxc_auth(), name="monitor_lxc_auth")
    
    # 3. Запускаем перехват трафика через iptables LOG
    spawn_background_task(monitor_lxc_traffic(), name="monitor_lxc_traffic")
    
    # 4. Запускаем автообнаружение панелей Spectre Panel (по всем настроенным Proxmox-хостам и VPS)
    from core.spectre_client import spectre_manager
    from modules.proxmox.api import proxmox_manager
    spectre_manager.configure(lxc_provider=proxmox_manager)
    try:
        await spectre_manager.discover_panels()
    except Exception as e:
        logging.error("error_starting_spectre_panel_autodiscovery", e)
    spawn_background_task(spectre_manager.start_discovery_loop(), name="spectre_discovery_loop")
    
    # 5. Запускаем мониторинг удаленного сервера, если включен в конфиге
    if settings.remote_monitor_enable:
        spawn_background_task(monitor_remote_server(), name="monitor_remote_server")
        from .remote.resources import monitor_remote_resources
        spawn_background_task(monitor_remote_resources(), name="monitor_remote_resources")
        logging.info("remote_server_monitoring_started")
        
    # 7. Запускаем фоновый планировщик автоматических бэкапов
    spawn_background_task(start_auto_backup_scheduler(), name="auto_backup_scheduler")
    
    # 8. Запускаем фоновый опрос аудит-логов панелей для перехвата и оповещения об IPS авто-блокировках
    spawn_background_task(monitor_panel_audit_logs(), name="monitor_panel_audit_logs")
    
    # 9. Запускаем фоновый мониторинг файлов 2fa.log панелей для мгновенного подтверждения 2FA
    spawn_background_task(monitor_panel_2fa_logs(), name="monitor_panel_2fa_logs")
    
    logging.info("all_lxc_monitoring_services_successfully_started_in")


async def start_auto_backup_scheduler():
    """
    Фоновый планировщик ежедневных автоматических бэкапов в 3:00 AM.
    """
    import datetime
    from core.spectre_client import spectre_manager
    from aiogram.types import BufferedInputFile
    from core.bot import bot
    
    logging.info("backup_scheduler_background_backup_scheduler_started")
    last_backup_date = None
    
    err_streak = 0
    while True:
        try:
            now = datetime.datetime.now()
            # Запускаем ежедневный бэкап начиная с 3:00 AM один раз в день
            if now.hour >= 3:
                current_date = now.date()
                if last_backup_date != current_date:
                    logging.info("backup_scheduler_time_is_3_00_am")
                    
                    panels = spectre_manager.iter_panels()
                    if not panels:
                        logging.warning("backup_scheduler_no_panels_detected_for_backup")
                    else:
                        import html
                        for panel in panels:
                            try:
                                logging.info("backup_scheduler_creating_backup_for_panel", panel.name)
                                success, res = await panel.request("GET", "/api/security/backup")
                                if success and isinstance(res, dict) and res.get("success") and "dump" in res:
                                    dump_data = res["dump"]
                                    file_bytes = dump_data.encode("utf-8")
                                    timestamp = int(datetime.datetime.now().timestamp())
                                    
                                    # Отправляем файл администраторам
                                    for admin_id in settings.get_admin_ids():
                                        try:
                                            document = BufferedInputFile(
                                                file_bytes, 
                                                filename=f"auto_backup_{panel.identifier}_{timestamp}.json"
                                            )
                                            await bot.send_document(
                                                admin_id,
                                                document,
                                                caption=get_spectre_auto_backup_caption(panel.name),
                                                parse_mode="HTML"
                                            )
                                        except Exception as e:
                                            logging.error("failed_to_send_backup_to_admin", admin_id, e)
                                else:
                                    error_info = (res.get("msg") or res.get("error")) if isinstance(res, dict) else get_spectre_text("unknown_error")
                                    logging.error("backup_scheduler_failed_to_create_auto-backup_for", panel.name, error_info or get_spectre_text("unknown_error"))
                            except Exception as panel_err:
                                logging.error("backup_scheduler_error_backing_up_panel", panel.name, panel_err)
                                
                    last_backup_date = current_date
            err_streak = 0
        except asyncio.CancelledError:
            raise
        except Exception as e:
            err_streak += 1
            logging.error("backup_scheduler_exception_in_backup_scheduler", e)
            
        await asyncio.sleep(60 if err_streak == 0 else min(60 * (2 ** min(err_streak - 1, 3)), 300))


def _build_2fa_log_path(env_path: str) -> str:
    """Derives the sibling 2fa.log path from a panel's .env path without fragile string replacement."""
    clean = str(env_path or "").strip()
    if not clean:
        return ""
    parent = posixpath.dirname(clean.rstrip("/"))
    return posixpath.join(parent, "2fa.log") if parent else "2fa.log"


def _prune_stale_audit_log_ids(last_log_ids: dict, manager, settings_obj) -> bool:
    """Prunes decommissioned panel checkpoints from audit_log_last_ids safely."""
    if not isinstance(last_log_ids, dict) or not last_log_ids:
        return False

    active_keys = set(manager.iter_panel_keys())
    configured_vps_ips = {str(ip).strip() for ip in settings_obj.get_remote_server_ips() if str(ip).strip()}
    discovery_complete = getattr(manager, "_last_discovery_complete", False) is True

    stale_keys = []
    for key in list(last_log_ids.keys()):
        if key in active_keys:
            continue
        if discovery_complete:
            stale_keys.append(key)
        elif isinstance(key, str) and key.startswith("vps_"):
            vps_ip = key[4:].strip()
            if vps_ip not in configured_vps_ips:
                stale_keys.append(key)

    for key in stale_keys:
        last_log_ids.pop(key, None)

    return bool(stale_keys)


async def monitor_panel_audit_logs():
    """
    Фоновый мониторинг логов аудита всех подключенных панелей Spectre Panel.
    Опрашивает эндпоинт /api/security/audit-logs каждые 10 секунд и отправляет
    уведомления об IPS-блокировках и успешных авторизациях.
    """
    from core.spectre_client import spectre_manager
    from core.bot import bot
    from core.db import get_state, set_state
    
    # Загружаем сохраненные чекпоинты из базы данных, чтобы не пропускать логи после перезапуска бота
    last_log_ids = await get_state("audit_log_last_ids", {})
    if not isinstance(last_log_ids, dict):
        last_log_ids = {}
    else:
        last_log_ids = {k: int(v) for k, v in last_log_ids.items() if v is not None}
        
    logging.info("audit_monitor_background_monitoring_of_panels_audit")
    traffic_update_counter = 0
    err_streak = 0
    
    while True:
        try:
            if _prune_stale_audit_log_ids(last_log_ids, spectre_manager, settings):
                await set_state("audit_log_last_ids", last_log_ids)

            for p_key, panel in spectre_manager.iter_panel_items():
                
                # При первом запуске инициализируем ID последнего лога, не пропуская свежие (за последние 120с)
                if p_key not in last_log_ids:
                    success, res = await panel.get_audit_logs(limit=100)
                    if success and isinstance(res, dict) and res.get("success") and res.get("logs"):
                        init_logs = res["logs"]
                        init_logs.sort(key=lambda x: x["id"])
                        import time
                        now_ts = int(time.time())
                        first_fresh_id = None
                        for l in init_logs:
                            if l.get("timestamp", 0) >= now_ts - 120:
                                first_fresh_id = l["id"]
                                break
                        if first_fresh_id is not None:
                            last_log_ids[p_key] = max(0, first_fresh_id - 1)
                        else:
                            last_log_ids[p_key] = init_logs[-1]["id"]
                    else:
                        last_log_ids[p_key] = 0
                    await set_state("audit_log_last_ids", last_log_ids)

                    
                # Запрашиваем новые логи
                try:
                    success, res = await panel.get_audit_logs(limit=100)
                    if not success or not isinstance(res, dict) or not res.get("success"):
                        continue
                        
                    logs = res.get("logs", [])
                    if not logs:
                        continue
                        
                    # Сортируем логи по возрастанию ID (от старых к новым)
                    logs.sort(key=lambda x: x["id"])
                    
                    prev_max_id = last_log_ids.get(p_key, 0)
                    
                    # Детекция сброса/очистки логов на панели (когда текущие ID в панели меньше сохраненного чекпоинта)
                    max_available_id = logs[-1]["id"]
                    min_available_id = logs[0]["id"]
                    if prev_max_id > max_available_id:
                        logging.warning(f"[Audit Monitor] Log ID reset detected on panel {panel.name} (prev_max={prev_max_id}, max_in_panel={max_available_id}). Resetting checkpoint.")
                        prev_max_id = max(0, min_available_id - 1)
                    elif prev_max_id < min_available_id - 1 and len(logs) >= 100:
                        # Пропуск большого гэпа логов при длинном простое, подтягиваемся к первой доступной записи
                        logging.warning(f"[Audit Monitor] Large gap detected for panel {panel.name} (prev_max={prev_max_id}, min_in_panel={min_available_id}). Catching up.")
                        prev_max_id = min_available_id - 1

                    new_max_id = prev_max_id
                    
                    for log in logs:
                        log_id = log["id"]
                        if log_id <= prev_max_id:
                            continue
                            
                        new_max_id = max(new_max_id, log_id)
                        
                        # Фильтруем события авто-блокировки и успешных авторизаций
                        is_ips_block = (
                            log.get("username") == "IPS-Sentinel" or
                            "IPS-Sentinel" in str(log.get("details")) or
                            "IPS Auto-blocked" in str(log.get("details"))
                        )
                        is_login_success = log.get("action") in ["login_success", "login_telegram_success"]
                        is_client_event = log.get("action") in (
                            "xray_connect", "xray_disconnect",
                            "hysteria_connect", "hysteria_disconnect",
                            "hysteria2_connect", "hysteria2_disconnect",
                            "singbox_connect", "singbox_disconnect",
                            "sing-box_connect", "sing-box_disconnect"
                        )
                        
                        if is_ips_block:
                            email = log.get("target") or "unknown"
                            details = log.get("details") or ""
                            timestamp_val = log.get("timestamp")
                            try:
                                import datetime
                                time_str = datetime.datetime.fromtimestamp(timestamp_val).strftime("%H:%M:%S")
                            except Exception:
                                time_str = datetime.datetime.now().strftime("%H:%M:%S")
                                
                            msg = get_ips_autoblock_alert_audit(panel.name, email, details, time_str)
                            
                            from aiogram.types import InlineKeyboardMarkup
                            from core.rich import build_inline_button
                            keyboard = InlineKeyboardMarkup(inline_keyboard=[
                                [build_inline_button(get_spectre_text("btn_unban_audit"), callback_data=f"unban_tunnel:{email}", style="success")]
                            ])
                                   
                            # Отправляем алерт всем администраторам контроллера
                            try:
                                await send_alert_to_admins(msg, parse_mode="markdown", reply_markup=keyboard)
                            except Exception as e:
                                logging.error("audit_monitor_failed_to_send_alert", e)
                                    
                        elif is_login_success:
                            username = log.get("username") or "unknown"
                            ip = log.get("target") or "unknown"
                            details = log.get("details") or ""
                            timestamp_val = log.get("timestamp")
                            try:
                                import datetime
                                time_str = datetime.datetime.fromtimestamp(timestamp_val).strftime("%H:%M:%S")
                            except Exception:
                                time_str = datetime.datetime.now().strftime("%H:%M:%S")
                                
                            from modules.proxmox.monitor.utils import get_geoip_info
                            geoip_info = await get_geoip_info(ip)
                            msg = get_login_success_alert(panel.name, username, ip, details, time_str, geoip_info=geoip_info)
                                   
                            # Отправляем алерт всем администраторам контроллера
                            from aiogram.types import InlineKeyboardMarkup
                            from core.rich import build_inline_button
                            kb = InlineKeyboardMarkup(inline_keyboard=[
                                [
                                    build_inline_button(get_spectre_text("btn_ctrl_term_sess"), callback_data=f"ctrl_term_sess:{p_key}:{username}:{ip}", style="danger", emoji_key="cross"),
                                    build_inline_button(get_spectre_text("btn_ctrl_reset_pwd"), callback_data=f"ctrl_reset_pwd:{p_key}:{username}", style="primary")
                                ]
                            ])
                            try:
                                await send_alert_to_admins(msg, parse_mode="markdown", reply_markup=kb)
                            except Exception as e:
                                logging.error("audit_monitor_failed_to_send_alert", e)
                        
                        elif is_client_event:
                            try:
                                from .hysteria_alerts import process_hysteria_audit_event
                                await process_hysteria_audit_event(
                                    panel=panel,
                                    action=log.get("action"),
                                    client_ip=log.get("target"),
                                    log_timestamp=log.get("timestamp"),
                                    details_str=log.get("details")
                                )
                            except Exception as ex:
                                logging.error("audit_monitor_error_processing_client_event", ex)
                                    
                    if new_max_id > prev_max_id:
                        last_log_ids[p_key] = new_max_id
                        await set_state("audit_log_last_ids", last_log_ids)
                except asyncio.CancelledError:
                    raise
                except Exception as panel_err:
                    logging.debug("audit_monitor_error_polling_panel", panel.name, panel_err)
            err_streak = 0
        except asyncio.CancelledError:
            raise
        except Exception as e:
            err_streak += 1
            logging.error("audit_monitor_error_audit_logs_monitoring", e)
            
        traffic_update_counter += 1
        if traffic_update_counter >= 3:
            traffic_update_counter = 0
            try:
                from .hysteria_alerts import update_controller_active_cards_traffic
                await update_controller_active_cards_traffic()
            except asyncio.CancelledError:
                raise
            except Exception as ex:
                logging.error("audit_monitor_error_updating_traffic_of_active", ex)
                
        await asyncio.sleep(10 if err_streak == 0 else min(10 * (2 ** min(err_streak - 1, 3)), 120))


async def monitor_panel_2fa_logs():
    """
    Фоновый мониторинг файлов 2fa.log всех панелей Spectre Panel.
    Стримит события создания 2FA-запросов и отправляет алерты администраторам.
    """
    from core.spectre_client import spectre_manager
    from core.bot import bot
    from modules.proxmox.monitor.utils import LogTailer
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
    import time
    import datetime
    
    active_tailers = {}
    
    logging.info("2fa_monitor_background_monitoring_of_panels_2fa")
    
    async def handle_2fa_line(line, panel=None):
        if not panel:
            return
        import json
        try:
            data = json.loads(line.strip())
        except Exception:
            return
            
        if data.get("status") != "PENDING":
            return
            
        username = data.get("username")
        client_ip = data.get("client_ip")
        tg_token = data.get("token")
        timestamp = data.get("timestamp")
        
        try:
            log_time = float(timestamp)
            if time.time() - log_time > 120:
                return
            time_str = datetime.datetime.fromtimestamp(log_time).strftime("%H:%M:%S")
        except (ValueError, TypeError, Exception):
            time_str = datetime.datetime.now().strftime("%H:%M:%S")
            
        from modules.proxmox.monitor.utils import get_geoip_info
        geoip_info = await get_geoip_info(client_ip)
        msg_text = get_spectre_2fa_alert(panel.name, username, client_ip, time_str, geoip_info=geoip_info)
            
        from core.rich import build_inline_button
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [
                build_inline_button(get_spectre_text("tg_2fa_approve_btn"), callback_data=f"tg_2fa_approve:{tg_token}", style="success"),
                build_inline_button(get_spectre_text("tg_2fa_block_btn"), callback_data=f"tg_2fa_block:{tg_token}", style="danger", emoji_key="cross")
            ]
        ])
        
        try:
            await send_alert_to_admins(msg_text, parse_mode="markdown", reply_markup=kb)
        except Exception as e:
            logging.error("2fa_monitor_failed_to_send_2fa_alert", e)

    err_streak = 0
    tailer_failures: dict = {}
    tailer_retry_after: dict = {}
    backoff_steps = (30.0, 60.0, 120.0, 300.0)
    try:
        while True:
            try:
                now_mono = time.monotonic()
                panels = spectre_manager.iter_panel_items()
                current_keys = set()
                
                for p_key, panel in panels:
                    if not panel.env_path:
                        continue
                    current_keys.add(p_key)
                    
                    # Check if tailer task has ended/crashed, and clean it up to allow restart
                    if p_key in active_tailers:
                        tailer = active_tailers[p_key]
                        if tailer.task and tailer.task.done():
                            end_ts = float(getattr(tailer, "finished_at", 0.0) or 0.0) or now_mono
                            uptime = end_ts - float(getattr(tailer, "started_at", 0.0) or 0.0)
                            active_tailers.pop(p_key)
                            if uptime < 5.0:
                                streak = min(tailer_failures.get(p_key, 0) + 1, len(backoff_steps))
                                tailer_failures[p_key] = streak
                                delay = backoff_steps[streak - 1]
                                tailer_retry_after[p_key] = now_mono + delay
                                logging.warning(f"[2FA Monitor] Tailer task for {p_key} exited rapidly; backing off {int(delay)}s.")
                            else:
                                tailer_failures.pop(p_key, None)
                                tailer_retry_after.pop(p_key, None)
                                logging.warning(f"[2FA Monitor] Tailer task for {p_key} was terminated. Removing from active tailers to restart.")
                    
                    if p_key not in active_tailers and now_mono >= tailer_retry_after.get(p_key, 0.0):
                        log_path = _build_2fa_log_path(getattr(panel, "env_path", ""))
                        if not log_path:
                            continue
                        
                        if panel.source_type == "lxc":
                            from modules.proxmox.api import proxmox_manager
                            pve_client = proxmox_manager.get_client(getattr(panel, "pve_host_id", None))
                            base_cmd = ["pct", "exec", str(panel.identifier), "--", "tail", "-F", "-n", "0", log_path]
                            if pve_client and not pve_client.is_local and pve_client.ssh_server:
                                from core.remote_ssh import build_ssh_tailer_cmd
                                cmd = build_ssh_tailer_cmd(pve_client.ssh_server, base_cmd)
                                tailer = LogTailer(cmd, handle_2fa_line, panel, server=pve_client.ssh_server)
                            else:
                                tailer = LogTailer(base_cmd, handle_2fa_line, panel)
                            active_tailers[p_key] = tailer
                            await tailer.start()
                        elif panel.source_type == "vps":
                            from modules.proxmox.monitor.remote.ssh import build_ssh_tailer_cmd
                            server = settings.find_remote_server(panel.identifier)
                            if server:
                                cmd = build_ssh_tailer_cmd(server, ["tail", "-F", "-n", "0", log_path])
                                tailer = LogTailer(cmd, handle_2fa_line, panel)
                                active_tailers[p_key] = tailer
                                await tailer.start()
                                
                for p_key in list(active_tailers.keys()):
                    if p_key not in current_keys:
                        tailer = active_tailers.pop(p_key)
                        await tailer.stop()
                err_streak = 0
            except asyncio.CancelledError:
                raise
            except Exception as e:
                err_streak += 1
                logging.error("2fa_monitor_error_2fa_log_monitoring", e)
                
            await asyncio.sleep(15 if err_streak == 0 else min(15 * (2 ** min(err_streak - 1, 3)), 120))
    finally:
        for p_key in list(active_tailers.keys()):
            tailer = active_tailers.pop(p_key, None)
            if tailer:
                try:
                    await tailer.stop()
                except Exception:
                    pass




