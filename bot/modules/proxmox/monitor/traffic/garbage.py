import asyncio
import logging
import datetime
from core.config import settings
from core.db import execute_read_all, execute_write
from modules.proxmox.monitor.remote.ssh import run_remote_ssh_cmd
from modules.router.router import run_router_ssh_cmd, unban_router_ip
from modules.proxmox.monitor.utils import send_alert_to_admins
from core.messages.router import get_router_recovery_alert, get_router_unknown_block_alert

async def reconcile_router_bans():
    """
    Выполняет сверку активных правил блокировки на роутере с базой данных бота.
    Если на роутере найдены правила блокировок, которых нет в temp_bans,
    они автоматически удаляются, и отправляется уведомление админам в Telegram.
    """
    logging.info("router_reconciliation_starting_reconciliation_of_blocking_rules")

    # 1. Получаем список известных IP-адресов из таблицы temp_bans
    known_bans = await execute_read_all("SELECT dst_ip FROM temp_bans WHERE server_ip = 'router'")
    known_ips = {ban['dst_ip'] for ban in known_bans}

    # 2. Получаем активные блокировки через backend выбранного роутера
    from modules.router.backends import get_router_backend

    ok, raw_detected, err_msg = await get_router_backend().list_blocked_ips(ssh_cmd=run_router_ssh_cmd)
    if not ok:
        logging.warning("router_reconciliation_failed_to_read_rules_from", err_msg)
        return

    technical_ips = {"127.0.0.1", "::1", "0.0.0.0"}
    if settings.router_ssh_host:
        technical_ips.add(settings.router_ssh_host)

    detected_rules = {
        ip: rules
        for ip, rules in raw_detected.items()
        if ip and ip not in technical_ips
    }

    # 4. Проверяем неавторизованные блокировки
    reconciled_count = 0
    for ip, rules in detected_rules.items():
        if ip not in known_ips:
            logging.info("router_reconciliation_unknown_ban_detected_for_on", ip, rules)

            # Удаляем блокировку на роутере
            success, unban_desc = await unban_router_ip(ip)
            if success:
                reconciled_count += 1
                rules_str = "\n".join(rules)

                # Проверяем, является ли IP доверенным (Proxmox VE или админ)
                is_trusted_node = ip in settings.get_proxmox_host_ips()
                if settings.is_trusted_admin_ip(ip):
                    is_trusted_node = True

                if is_trusted_node:
                    alert_text = get_router_recovery_alert(ip, rules_str)
                else:
                    # Обычное уведомление об очистке неизвестного IP
                    alert_text = get_router_unknown_block_alert(ip, rules_str)

                try:
                    await send_alert_to_admins(alert_text, parse_mode="markdown")
                except Exception as tg_err:
                    logging.error("router_reconciliation_error_sending_telegram_alert", tg_err)
            else:
                logging.error("router_reconciliation_failed_to_remove_unknown_block", ip, unban_desc)

    if reconciled_count > 0:
        logging.info("router_reconciliation_reconciliation_completed_successfully_removed_unknown", reconciled_count)
    else:
        logging.info("router_reconciliation_reconciliation_completed_successfully_no_unknown")


async def reconcile_router_port_bans() -> int:
    """Синхронизирует активные блокировки портов из temp_port_bans с правилами бэкенда роутера."""
    from modules.router.backends import get_router_backend

    backend = get_router_backend()
    sync_fn = getattr(backend, "sync_port_bans", None)
    if not callable(sync_fn):
        return 0

    now_str = datetime.datetime.now().isoformat()
    active_port_bans = await execute_read_all(
        "SELECT client_ip, port, protocol FROM temp_port_bans "
        "WHERE server_ip = 'router' AND (expire_time = 'never' OR expire_time > ?)",
        (now_str,),
    )
    changed_count, err_msg = await sync_fn(active_port_bans or [], ssh_cmd=run_router_ssh_cmd)
    if err_msg:
        logging.warning("[Router Reconciliation] Port ban sync failed: %s", err_msg)
    elif changed_count > 0:
        logging.info("[Router Reconciliation] Synchronized %d router port-block rule change(s).", changed_count)
    return changed_count


async def monitor_expired_bans():
    """
    Периодический фоновый воркер, который проверяет БД на наличие истекших временных блокировок
    и автоматически удаляет их из iptables (как локально, так и удаленно по SSH).
    """
    logging.info("garbage_collector_background_worker_checking_for_expired")
    
    # Сверяем правила на роутере ОДИН РАЗ при старте воркера
    if settings.router_monitor_enable:
        try:
            await reconcile_router_bans()
            await reconcile_router_port_bans()
        except Exception as e:
            logging.error("garbage_collector_error_during_startup_router_rules", e)

    err_streak = 0
    while True:
        try:
            now_str = datetime.datetime.now().isoformat()
            # Находим все истекшие баны
            expired_bans = await execute_read_all(
                "SELECT * FROM temp_bans WHERE expire_time <= ?",
                (now_str,)
            )
            
            for ban in expired_bans:
                server_ip = ban['server_ip']
                dst_ip = ban['dst_ip']
                logging.info("garbage_collector_expired_block_detected_for_on", dst_ip, server_ip)

                should_delete = False
                if server_ip == "local" or server_ip.startswith("pve@"):
                    from modules.proxmox.api import proxmox_manager
                    from modules.proxmox.monitor.traffic.firewall import unban_local_ip
                    pve_host_id = proxmox_manager.parse_host_node_key(server_ip)
                    ok_local, desc = await unban_local_ip(dst_ip, host_id=pve_host_id)
                    if ok_local:
                        should_delete = True
                        logging.info("garbage_collector_local_block_of_removed", dst_ip)
                    else:
                        logging.error("garbage_collector_failed_to_remove_temporary_block", dst_ip, desc)
                elif server_ip == "router":
                    # Снимаем блокировку на роутере через SSH
                    success, desc = await unban_router_ip(dst_ip)
                    if success:
                        should_delete = True
                        logging.info("garbage_collector_temporary_block_of_on_router", dst_ip)
                    else:
                        logging.error("garbage_collector_failed_to_remove_temporary_block", dst_ip, desc)
                else:
                    # Снимаем удаленную блокировку
                    # Ищем настройки нужного сервера
                    server = settings.find_remote_server(server_ip)
                    if server:
                        from modules.proxmox.monitor.remote.traffic.firewall import unban_remote_ip
                        success, desc = await unban_remote_ip(server, dst_ip)
                        if success:
                            should_delete = True
                            logging.info("garbage_collector_remote_block_of_on_vps", dst_ip, server_ip)
                        else:
                            logging.error("garbage_collector_failed_to_remove_remote_block", dst_ip, server_ip, desc)
                    else:
                        logging.warning("garbage_collector_server_not_found_in_remote_servers", server_ip, dst_ip)
                        should_delete = True

                # Удаляем запись из БД только при подтвержденном снятии (или если сервер удален из настроек)
                if should_delete:
                    await execute_write(
                        "DELETE FROM temp_bans WHERE server_ip = ? AND dst_ip = ?",
                        (server_ip, dst_ip)
                    )
                
            # Обрабатываем истекшие блокировки портов
            try:
                expired_port_bans = await execute_read_all(
                    "SELECT * FROM temp_port_bans WHERE expire_time <= ?",
                    (now_str,)
                )
                for pban in expired_port_bans:
                    srv = pban['server_ip']
                    ip = pban['client_ip']
                    port = pban['port']
                    proto = pban['protocol']
                    logging.info(f"Expired port block detected: {ip}:{port}/{proto} on {srv}")
                    if srv == "router":
                        try:
                            from modules.router.router import unban_router_port
                            ok_port, err_port = await unban_router_port(ip, port, proto)
                            if not ok_port:
                                logging.error(f"Error unbanning expired port {port}/{proto} on router: {err_port}")
                        except Exception as err:
                            logging.error(f"Error unbanning expired port {port}/{proto} on router: {err}")
                    else:
                        await execute_write(
                            "DELETE FROM temp_port_bans WHERE server_ip = ? AND client_ip = ? AND port = ? AND protocol = ?",
                            (srv, ip, port, proto)
                        )
            except asyncio.CancelledError:
                raise
            except Exception as e_port:
                logging.error("garbage_collector_error_processing_expired_ports", e_port)

            err_streak = 0
        except asyncio.CancelledError:
            raise
        except Exception as e:
            err_streak += 1
            logging.error("garbage_collector_error_in_background_worker", e)

        sleep_sec = 30 if err_streak == 0 else min(30 * (2 ** min(err_streak - 1, 3)), 300)
        await asyncio.sleep(sleep_sec)
