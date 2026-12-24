import asyncio
import os
import logging
from core.config import settings
from .rules import setup_router_logging_rules, remove_router_logging_rules
from .router_handlers import (
    handle_router_conntrack_log_line,
    handle_router_iptables_log_line
)

CONNTRACK_QUEUE_MAXSIZE = 5000
NUM_CONNTRACK_WORKERS = 4
SYSLOG_QUEUE_MAXSIZE = 2000
NUM_SYSLOG_WORKERS = 2


async def _worker_loop(queue: asyncio.Queue, handler, err_log_key: str):
    """Универсальный потребитель очереди событий роутера."""
    while True:
        try:
            line = await queue.get()
            try:
                await handler(line)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logging.error(err_log_key, e)
            finally:
                queue.task_done()
        except asyncio.CancelledError:
            raise


def _resolve_router_ssh_kwargs() -> dict:
    from core.config import resolve_config_path
    key_path = resolve_config_path(settings.router_ssh_key)

    connect_kwargs = {
        'host': settings.router_ssh_host,
        'port': settings.router_ssh_port,
        'username': settings.router_ssh_user,
        'known_hosts': settings.get_ssh_known_hosts(),
        'connect_timeout': 10,
        'keepalive_interval': 15,
        'keepalive_count_max': 3,
    }
    if settings.router_ssh_password:
        connect_kwargs['password'] = settings.router_ssh_password
    elif key_path and os.path.exists(key_path):
        connect_kwargs['client_keys'] = [key_path]
    return connect_kwargs


async def _run_router_ssh_stream(
    cmd: str,
    queue_maxsize: int,
    num_workers: int,
    worker_handler,
    worker_err_key: str,
    conn_log_key: str,
    ssh_err_key: str,
    reconn_log_key: str,
    line_filter=None,
):
    connect_kwargs = _resolve_router_ssh_kwargs()
    err_streak = 0
    while True:
        queue = asyncio.Queue(maxsize=queue_maxsize)
        workers = [asyncio.create_task(_worker_loop(queue, worker_handler, worker_err_key)) for _ in range(num_workers)]
        try:
            import asyncssh
            async with asyncssh.connect(**connect_kwargs) as conn:
                sockname = conn.get_extra_info('sockname')
                if sockname and isinstance(sockname, tuple):
                    try:
                        from core.runtime_state import recent_bot_ports
                        recent_bot_ports.append(sockname[1])
                    except Exception:
                        pass
                err_streak = 0
                logging.info(conn_log_key)
                async with conn.create_process(cmd) as process:
                    async for line in process.stdout:
                        if line_filter is not None and not line_filter(line):
                            continue
                        try:
                            queue.put_nowait(line)
                        except asyncio.QueueFull:
                            try:
                                _ = queue.get_nowait()
                                queue.task_done()
                            except (asyncio.QueueEmpty, ValueError):
                                pass
                            queue.put_nowait(line)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            err_streak += 1
            err_msg = str(e) or type(e).__name__
            logging.warning(ssh_err_key, err_msg)
        finally:
            for w in workers:
                w.cancel()
            await asyncio.gather(*workers, return_exceptions=True)

        logging.info(reconn_log_key)
        sleep_sec = 15 if err_streak == 0 else min(15 * (2 ** min(err_streak - 1, 3)), 120)
        await asyncio.sleep(sleep_sec)


async def monitor_router_conntrack():
    """Фоновый воркер для чтения событий conntrack роутера через SSH в реальном времени с параллельной очередью."""
    if not settings.router_monitor_enable:
        logging.warning("router_ips_router_monitoring_is_disabled_in_1")
        return

    path_prefix = "export PATH=$PATH:/sbin:/usr/sbin:/opt/bin:/opt/sbin; "
    cmd = f"{path_prefix}conntrack -E -p tcp -e NEW"
    logging.info("router_ips_starting_router_conntrack_events_reading", cmd)

    await _run_router_ssh_stream(
        cmd=cmd,
        queue_maxsize=CONNTRACK_QUEUE_MAXSIZE,
        num_workers=NUM_CONNTRACK_WORKERS,
        worker_handler=handle_router_conntrack_log_line,
        worker_err_key="error_processing_router_conntrack_log",
        conn_log_key="router_ips_successfully_connected_via_ssh_to",
        ssh_err_key="router_ips_error_connecting_via_ssh_router_conntrack",
        reconn_log_key="router_ips_reconnecting_ssh_conntrack_15_seconds",
    )


async def monitor_router_syslog():
    """Фоновый воркер для чтения логов роутера через SSH в реальном времени с параллельной очередью."""
    if not settings.router_monitor_enable:
        logging.warning("router_ips_router_monitoring_is_disabled_in_2")
        return

    await setup_router_logging_rules()

    path_prefix = "export PATH=$PATH:/sbin:/usr/sbin:/opt/bin:/opt/sbin; "
    cmd = f"{path_prefix}logread -f" if settings.router_type == 'openwrt' else f"{path_prefix}tail -f /var/log/messages"
    logging.info("router_ips_starting_router_log_reading_via_ssh", cmd)

    try:
        await _run_router_ssh_stream(
            cmd=cmd,
            queue_maxsize=SYSLOG_QUEUE_MAXSIZE,
            num_workers=NUM_SYSLOG_WORKERS,
            worker_handler=handle_router_iptables_log_line,
            worker_err_key="error_processing_router_iptables_log",
            conn_log_key="router_ips_successfully_connected_via_ssh_to_1",
            ssh_err_key="router_ips_error_connecting_via_ssh_to",
            reconn_log_key="router_ips_reconnecting_to_ssh_in_15",
            line_filter=lambda line: "ROUTER-IPS:" in line,
        )
    finally:
        await remove_router_logging_rules()
