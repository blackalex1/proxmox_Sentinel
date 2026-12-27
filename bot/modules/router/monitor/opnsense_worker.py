import ipaddress
import logging

from core import sentinel_core_bridge
from core.config import settings
from modules.router.ssh import run_router_ssh_stream
from .opnsense_parser import extract_filterlog_meta, parse_router_filterlog_line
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


def _should_skip_filterlog_event(action: str, direction: str, src_ip: str) -> bool:
    """Returns True when a filterlog event should be ignored before behavioral evaluation."""
    act = (action or "").strip().lower()
    dir_val = (direction or "").strip().lower()

    # Skip outbound post-NAT duplicates to avoid double counting and WAN IP misattribution.
    if act == "pass" and dir_val == "out":
        return True

    # Skip admin-configured actions (default: reject) before RouterThreatDetector evaluates
    # so denied retries against already-blocked ports cannot build threat counters or trigger autobans.
    if act in settings.get_opnsense_ignored_actions():
        return True

    # Skip external Internet scanners hitting OPNsense's default WAN deny rules.
    if act in ("block", "reject") and src_ip and not _is_private_or_local(src_ip):
        return True

    return False


async def handle_router_filterlog_line(line: str) -> None:
    """Processes an OPNsense filterlog CSV line and routes relevant threats to Router IPS."""
    try:
        meta = extract_filterlog_meta(line)
        if meta is not None and _should_skip_filterlog_event(
            meta.get("action", ""),
            meta.get("direction", ""),
            meta.get("src_ip", ""),
        ):
            return

        event = parse_router_filterlog_line(line)
        if not event:
            return

        if _should_skip_filterlog_event(
            event.get("action", ""),
            event.get("direction", ""),
            event.get("src_ip", ""),
        ):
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
