import logging

from core.config import settings
from modules.router.ssh import run_router_ssh_stream
from .router_handlers import (
    handle_router_conntrack_log_line,
    handle_router_iptables_log_line,
)
from .rules import remove_router_logging_rules, setup_router_logging_rules

CONNTRACK_QUEUE_MAXSIZE = 5000
NUM_CONNTRACK_WORKERS = 4
SYSLOG_QUEUE_MAXSIZE = 2000
NUM_SYSLOG_WORKERS = 2


async def monitor_router_conntrack():
    """Фоновый воркер для чтения событий conntrack роутера через SSH в реальном времени с параллельной очередью."""
    if not settings.router_monitor_enable:
        logging.warning("router_ips_router_monitoring_is_disabled_in_1")
        return

    path_prefix = "export PATH=$PATH:/sbin:/usr/sbin:/opt/bin:/opt/sbin; "
    cmd = f"{path_prefix}conntrack -E -p tcp -e NEW"
    logging.info("router_ips_starting_router_conntrack_events_reading", cmd)

    await run_router_ssh_stream(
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
    cmd = f"{path_prefix}logread -f" if settings.router_type == "openwrt" else f"{path_prefix}tail -f /var/log/messages"
    logging.info("router_ips_starting_router_log_reading_via_ssh", cmd)

    try:
        await run_router_ssh_stream(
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
