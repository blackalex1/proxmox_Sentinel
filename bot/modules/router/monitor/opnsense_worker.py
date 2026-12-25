import ipaddress
import logging

from core import sentinel_core_bridge
from core.config import settings
from modules.router.ssh import run_router_ssh_stream
from .opnsense_parser import parse_router_filterlog_line
from .router_handlers import _process_router_event
from .rules import setup_router_logging_rules

OPNSENSE_QUEUE_MAXSIZE = 3000
NUM_OPNSENSE_WORKERS = 2


def _is_private_or_local(ip_str: str) -> bool:
    go_res = sentinel_core_bridge.is_private_ip(ip_str)
    if go_res is not None:
        return go_res
    try:
        addr = ipaddress.ip_address(ip_str)
        return addr.is_private or addr.is_loopback or addr.is_link_local
    except ValueError:
        return False


async def handle_router_filterlog_line(line: str) -> None:
    """Processes an OPNsense filterlog CSV line and routes relevant threats to Router IPS."""
    try:
        event = parse_router_filterlog_line(line)
        if not event:
            return

        action = (event.get("action") or "").lower()
        direction = (event.get("direction") or "").lower()

        # Skip outbound post-NAT duplicates to avoid double counting and WAN IP misattribution.
        if action == "pass" and direction == "out":
            return

        # Skip external Internet scanners hitting OPNsense's default WAN deny rules.
        if action in ("block", "reject") and not _is_private_or_local(event["src_ip"]):
            return

        await _process_router_event("Filterlog", event)
    except Exception as e:
        logging.error("error_processing_router_filterlog", e)


async def monitor_router_opnsense() -> None:
    """Background worker streaming OPNsense /var/log/filter/latest.log over SSH."""
    if not settings.router_monitor_enable:
        logging.warning("router_ips_router_monitoring_is_disabled_in_2")
        return

    await setup_router_logging_rules()

    cmd = "tail -F -n 0 /var/log/filter/latest.log"
    logging.info("router_ips_starting_opnsense_filterlog", cmd)

    await run_router_ssh_stream(
        cmd=cmd,
        queue_maxsize=OPNSENSE_QUEUE_MAXSIZE,
        num_workers=NUM_OPNSENSE_WORKERS,
        worker_handler=handle_router_filterlog_line,
        worker_err_key="error_processing_router_filterlog",
        conn_log_key="router_ips_connected_opnsense_filterlog",
        ssh_err_key="router_ips_error_opnsense_filterlog",
        reconn_log_key="router_ips_reconnecting_opnsense_filterlog",
        line_filter=lambda line: "filterlog" in line,
    )
