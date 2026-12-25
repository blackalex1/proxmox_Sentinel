import logging

from core.config import settings
from core.sentinel_core_bridge import apply_runtime_core_config
from .opnsense_syslog import monitor_router_opnsense_syslog
from .opnsense_worker import monitor_router_opnsense
from .ssh_workers import monitor_router_conntrack, monitor_router_syslog


async def monitor_router_connections():
    """Фоновый воркер для мониторинга трафика роутера (conntrack/iptables или OPNsense filterlog)."""
    if not settings.router_monitor_enable:
        return

    apply_runtime_core_config(settings)

    router_type = (getattr(settings, "router_type", "openwrt") or "openwrt").strip().lower()
    mode = (getattr(settings, "router_monitor_mode", "conntrack") or "conntrack").strip().lower()

    if router_type == "opnsense":
        if mode == "syslog_udp":
            await monitor_router_opnsense_syslog()
            return
        if mode in ("filterlog", "pflog", "conntrack"):
            if mode == "conntrack":
                logging.info("[Router Monitor] OPNsense uses filterlog instead of Linux conntrack; starting filterlog stream.")
            await monitor_router_opnsense()
            return
        logging.error("router_monitor_unknown_traffic_monitoring_mode", mode)
        return

    if mode == "conntrack":
        await monitor_router_conntrack()
        return

    if mode == "iptables":
        await monitor_router_syslog()
        return

    logging.error("router_monitor_unknown_traffic_monitoring_mode", mode)
