import asyncio
import ipaddress
import logging
import socket
import time
from urllib.parse import urlparse

from core.config import settings
from core.runtime_state import active_proxy_checks, is_proxy_selection_in_progress
import core.sys_utils as _sys_utils
from core.sys_utils import get_host_local_ips, is_local_bot_process
from core.firewall_common import extract_host_ip

_HOST_DNS_CACHE: dict[str, tuple[set[str], float]] = {}
_HOST_DNS_CACHE_TTL = 300.0


def _extract_raw_host(raw_value: str) -> str:
    val = (raw_value or "").strip()
    if not val:
        return ""
    if "://" in val:
        parsed = urlparse(val)
        return (parsed.hostname or "").strip()
    ip_only = extract_host_ip(val)
    if ip_only and ip_only != val:
        return ip_only
    if val.startswith("["):
        end = val.find("]")
        if end != -1:
            return val[1:end]
    if val.count(":") == 1:
        host_part, port_part = val.rsplit(":", 1)
        if port_part.isdigit():
            return host_part.strip()
    return val.strip("[]")


def _resolve_hostname_sync(hostname: str) -> set[str]:
    ips: set[str] = set()
    try:
        for info in socket.getaddrinfo(hostname, None):
            if info and len(info) > 4 and info[4]:
                ips.add(str(info[4][0]).split("%")[0])
    except OSError:
        pass
    return ips


async def _host_matches_ip(configured_host: str, target_ip: str) -> bool:
    if not configured_host or not target_ip:
        return False
    clean_cfg = _extract_raw_host(configured_host)
    clean_target = str(target_ip).strip().split("%")[0]
    if not clean_cfg or not clean_target:
        return False
    if clean_cfg == clean_target:
        return True
    try:
        if ipaddress.ip_address(clean_cfg) == ipaddress.ip_address(clean_target):
            return True
        return False
    except ValueError:
        pass

    now = time.monotonic()
    cached = _HOST_DNS_CACHE.get(clean_cfg.lower())
    if cached and cached[1] > now:
        resolved = cached[0]
    else:
        resolved = await asyncio.to_thread(_resolve_hostname_sync, clean_cfg)
        if len(_HOST_DNS_CACHE) > 256:
            _HOST_DNS_CACHE.clear()
        _HOST_DNS_CACHE[clean_cfg.lower()] = (resolved, now + (_HOST_DNS_CACHE_TTL if resolved else 30.0))
    return clean_target in resolved


async def check_is_bot_or_admin(src_ip, src_port, dst_host=None, dst_port=None):
    """Проверяет, является ли отправитель доверенным (администратором или легитимным процессом бота на хосте)."""
    try:
        if is_proxy_selection_in_progress():
            host_ips = get_host_local_ips()
            if src_ip in host_ips:
                logging.debug("check_is_bot_or_admin_match_found_during_proxy_selection: src=%s, dst=%s:%s", src_ip, dst_host, dst_port)
                return True
    except Exception as e:
        logging.error("check_is_bot_or_admin_error_checking_proxy_selection", e)

    if dst_host and dst_port:
        try:
            if active_proxy_checks.get((dst_host, dst_port), 0) > 0:
                logging.debug("check_is_bot_or_admin_match_found_in_active_proxy_checks_for", dst_host, dst_port)
                return True
        except Exception as e:
            logging.error("check_is_bot_or_admin_error_checking_active_proxy_checks", e)

    if settings.is_trusted_admin_ip(src_ip):
        return True

    if await _host_matches_ip(settings.router_ssh_host, src_ip):
        return True

    try:
        bot_pub_ip = await _sys_utils.get_bot_public_ip()
        if bot_pub_ip and src_ip == bot_pub_ip:
            return True
    except Exception:
        pass

    host_ips = get_host_local_ips()
    pve_ips = set(settings.get_proxmox_host_ips())
    is_local_source = (
        src_ip in host_ips
        or src_ip in ("127.0.0.1", "::1")
        or src_ip in pve_ips
    )

    if dst_host and dst_port and is_local_source:
        dst_port_int = int(dst_port)
        if dst_port_int == int(settings.router_ssh_port) and await _host_matches_ip(settings.router_ssh_host, dst_host):
            return True
        if (getattr(settings, "router_type", "") or "").strip().lower() == "opnsense":
            api_url = settings.get_opnsense_api_base_url() if hasattr(settings, "get_opnsense_api_base_url") else ""
            api_host = (urlparse(api_url).hostname or "") if api_url else settings.router_ssh_host
            api_port = settings.get_opnsense_api_port() if hasattr(settings, "get_opnsense_api_port") else 443
            if api_host and dst_port_int == int(api_port) and await _host_matches_ip(api_host, dst_host):
                return True
        for srv in settings.get_remote_servers():
            srv_ip = srv.get("ip") if isinstance(srv, dict) else getattr(srv, "ip", None)
            srv_port = int((srv.get("port", 22) if isinstance(srv, dict) else getattr(srv, "port", 22)) or 22)
            if srv_ip and dst_port_int == srv_port and await _host_matches_ip(srv_ip, dst_host):
                return True
        for host_cfg in settings.get_proxmox_hosts():
            pve_raw = host_cfg.get("ssh_host") or host_cfg.get("host") or ""
            pve_ssh_port = int(host_cfg.get("ssh_port") or 22)
            if pve_raw and dst_port_int == pve_ssh_port and await _host_matches_ip(pve_raw, dst_host):
                return True
        remote_ips = settings.get_remote_server_ips()
        if dst_host in remote_ips and dst_port_int == 22:
            return True

    if src_port and is_local_source and await is_local_bot_process(src_port):
        return True

    return False
