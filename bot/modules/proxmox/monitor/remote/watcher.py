import asyncio
import logging
from core.config import settings
from modules.proxmox.monitor.utils import LogTailer
from core.messages.nodes import get_vps_offline_alert, get_vps_online_alert
from .ssh import format_tailer_remote_args, get_ssh_base_cmd
from .auth import handle_remote_ssh_auth_line
from .traffic import (
    cleanup_remote_blocks_on_startup,
    handle_remote_traffic_line,
    setup_remote_vps_iptables,
)

async def is_ssh_port_open(ip, port=22, timeout=2.0) -> bool:
    """Проверка доступности TCP-порта SSH напрямую через Go-ядро sentinel_core."""
    try:
        from core import sentinel_core_bridge
        timeout_ms = max(200, int(float(timeout) * 1000))
        res = await asyncio.to_thread(sentinel_core_bridge.ping_host, str(ip), int(port), timeout_ms)
        return bool(isinstance(res, dict) and res.get("success"))
    except Exception:
        return False

# Хранилище статуса доступности VPS серверов для отправки Telegram-алертов: server_ip -> is_online
_servers_online_status = {}
_status_lock = asyncio.Lock()

def _build_remote_stream_shell(service_name: str, command_args, *, is_reconnect: bool) -> list[str]:
    """Строит resilient SSH-команду для стриминга journalctl с file-fallback и поддержкой ssh.socket."""
    since_flag = "--since '30 seconds ago'" if is_reconnect else "-n 0"
    tail_flag = "-n 50" if is_reconnect else "-n 0"

    if service_name == "SSH Auth" and list(command_args[:5]) == ["journalctl", "-u", "ssh", "-u", "sshd"]:
        script = (
            f"if command -v journalctl >/dev/null 2>&1; then "
            f"(command -v stdbuf >/dev/null 2>&1 && exec stdbuf -oL journalctl -u ssh -u sshd -t sshd -t sshd-session -f {since_flag} "
            f"|| exec journalctl -u ssh -u sshd -t sshd -t sshd-session -f {since_flag}); "
            f"elif [ -f /var/log/auth.log ]; then exec tail {tail_flag} -F /var/log/auth.log; "
            f"elif [ -f /var/log/secure ]; then exec tail {tail_flag} -F /var/log/secure; "
            f"else while sleep 300; do :; done; fi"
        )
        return ["sh", "-c", script]

    if service_name == "Kernel Traffic" and list(command_args[:2]) == ["journalctl", "-k"]:
        script = (
            f"if command -v journalctl >/dev/null 2>&1; then "
            f"(command -v stdbuf >/dev/null 2>&1 && exec stdbuf -oL journalctl -k -f {since_flag} "
            f"|| exec journalctl -k -f {since_flag}); "
            f"elif [ -f /var/log/kern.log ]; then exec tail {tail_flag} -F /var/log/kern.log; "
            f"elif [ -f /var/log/messages ]; then exec tail {tail_flag} -F /var/log/messages; "
            f"else while sleep 300; do :; done; fi"
        )
        return ["sh", "-c", script]

    if service_name == "Sudo Audit" and list(command_args[:5]) == ["journalctl", "-t", "sudo", "-t", "sudoedit"]:
        # При отсутствии journalctl auth.log/secure уже читаются потоком "SSH Auth", чтобы не дублировать чтение файла.
        script = (
            f"if command -v journalctl >/dev/null 2>&1; then "
            f"(command -v stdbuf >/dev/null 2>&1 && exec stdbuf -oL journalctl -t sudo -t sudoedit -t doas -t su -f {since_flag} "
            f"|| exec journalctl -t sudo -t sudoedit -t doas -t su -f {since_flag}); "
            f"else while sleep 300; do :; done; fi"
        )
        return ["sh", "-c", script]

    current_args = list(command_args)
    if is_reconnect:
        if "-n" in current_args:
            idx = current_args.index("-n")
            if idx + 1 < len(current_args):
                current_args.pop(idx + 1)
            current_args.pop(idx)
        current_args.extend(["--since", "'30 seconds ago'"])
    return current_args


async def monitor_remote_task(server, service_name, command_args, callback):
    """Фоновый воркер с автоматическим переподключением для отслеживания логов по SSH на конкретном сервере."""
    logging.info("remote_monitor_starting_streaming_of_for_vps", service_name, server['ip'])
    is_reconnect = False
    err_streak = 0
    while True:
        tailer = None
        try:
            # Если это переподключение, сначала проверяем физическую доступность SSH-порта
            if is_reconnect:
                port = 22
                if isinstance(server, dict) and 'port' in server:
                    try:
                        port = int(server['port'])
                    except Exception:
                        pass
                
                # Проверяем доступность порта первый раз перед сном
                is_open = await is_ssh_port_open(server['ip'], port, timeout=2.0)
                if not is_open:
                    # Сервер ушел в оффлайн — отправляем алерт один раз на все 3 службы
                    async with _status_lock:
                        if _servers_online_status.get(server['ip'], True):
                            _servers_online_status[server['ip']] = False
                            from modules.proxmox.monitor.utils import send_alert_to_admins
                            await send_alert_to_admins(get_vps_offline_alert(server['ip']), parse_mode="markdown")
                
                # Ждем открытия порта, опрашивая его раз в 10 секунд
                while not is_open:
                    await asyncio.sleep(10)
                    is_open = await is_ssh_port_open(server['ip'], port, timeout=2.0)
                
                # Сервер вернулся в сеть — отправляем оповещение о восстановлении один раз
                async with _status_lock:
                    if not _servers_online_status.get(server['ip'], True):
                        _servers_online_status[server['ip']] = True
                        try:
                            import core.sys_utils as _sys_utils
                            _sys_utils.bot_public_ip = None
                            _sys_utils._bot_public_ip_ts = 0.0
                        except Exception:
                            pass
                        from modules.proxmox.monitor.utils import send_alert_to_admins
                        await send_alert_to_admins(get_vps_online_alert(server['ip']), parse_mode="markdown")
                
                logging.info("remote_monitor_ssh_port_opened_resuming_connection", server['ip'], port, service_name)

            if service_name == "Kernel Traffic":
                await setup_remote_vps_iptables(server)

            ssh_base = get_ssh_base_cmd(server)
            current_args = _build_remote_stream_shell(service_name, command_args, is_reconnect=is_reconnect)
            full_cmd = ssh_base + format_tailer_remote_args(server, current_args)
            
            tailer = LogTailer(full_cmd, callback, server=server)
            await tailer.start()
            err_streak = 0
            
            if tailer.task:
                await tailer.task
        except asyncio.CancelledError:
            raise
        except Exception as e:
            err_streak += 1
            logging.error("remote_monitor_error_in_streaming_service", server['ip'], service_name, e)
        finally:
            if tailer:
                try:
                    await tailer.stop()
                except Exception:
                    pass
            
        logging.warning("remote_monitor_ssh_connection_for_interrupted_reconnecting", server['ip'], service_name)
        is_reconnect = True
        await asyncio.sleep(10 if err_streak == 0 else min(10 * (2 ** min(err_streak - 1, 3)), 120))




async def monitor_remote_server():
    """Запуск всех задач отслеживания для всех удаленных VPS в фоновом режиме."""
    remote_servers = settings.get_remote_servers()
    if not remote_servers:
        logging.warning("remote_monitor_remote_servers_remote_servers_list_is")
        return
        
    logging.info("remote_monitor_initializing_monitoring_remote_servers", len(remote_servers))
    
    tasks = []
    for server in remote_servers:
        logging.info("remote_monitor_starting_background_tasks_for_vps", server['ip'])
        
        # Очищаем временные блокировки iptables от прошлых запусков бота
        asyncio.create_task(cleanup_remote_blocks_on_startup(server))
        
        # 1. Отслеживание авторизаций SSH
        ssh_args = ["journalctl", "-u", "ssh", "-u", "sshd", "-f", "-n", "0"]
        tasks.append(asyncio.create_task(monitor_remote_task(server, "SSH Auth", ssh_args, handle_remote_ssh_auth_line)))
        
        # 2. Отслеживание подозрительного трафика через ядро (iptables logs)
        traffic_args = ["journalctl", "-k", "-f", "-n", "0"]
        tasks.append(asyncio.create_task(monitor_remote_task(server, "Kernel Traffic", traffic_args, handle_remote_traffic_line)))

        # 3. Отслеживание выполнения sudo-команд
        if settings.alert_sudo_execute:
            sudo_args = ["journalctl", "-t", "sudo", "-t", "sudoedit", "-f", "-n", "0"]
            tasks.append(asyncio.create_task(monitor_remote_task(server, "Sudo Audit", sudo_args, handle_remote_ssh_auth_line)))
        
    logging.info("remote_monitor_all_background_remote_monitoring_tasks")
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)

