import logging

from core.config import settings
from core.runtime_state import active_proxy_checks, is_proxy_selection_in_progress
import core.sys_utils as _sys_utils
from core.sys_utils import get_host_local_ips, is_local_bot_process


from core.firewall_common import extract_host_ip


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

    if src_ip == settings.router_ssh_host:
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
        if dst_host == settings.router_ssh_host and int(dst_port) == int(settings.router_ssh_port):
            return True
        if (getattr(settings, "router_type", "") or "").strip().lower() == "opnsense":
            from urllib.parse import urlparse

            api_url = settings.get_opnsense_api_base_url() if hasattr(settings, "get_opnsense_api_base_url") else ""
            api_host = (urlparse(api_url).hostname or "") if api_url else settings.router_ssh_host
            api_port = settings.get_opnsense_api_port() if hasattr(settings, "get_opnsense_api_port") else 443
            if api_host and dst_host == api_host and int(dst_port) == int(api_port):
                return True
        dst_port_int = int(dst_port)
        for srv in settings.get_remote_servers():
            srv_ip = srv.get("ip") if isinstance(srv, dict) else getattr(srv, "ip", None)
            srv_port = int((srv.get("port", 22) if isinstance(srv, dict) else getattr(srv, "port", 22)) or 22)
            if srv_ip and dst_host == srv_ip and dst_port_int == srv_port:
                return True
        for host_cfg in settings.get_proxmox_hosts():
            pve_ssh_ip = extract_host_ip(host_cfg.get("ssh_host") or host_cfg.get("host"))
            pve_ssh_port = int(host_cfg.get("ssh_port") or 22)
            if pve_ssh_ip and dst_host == pve_ssh_ip and dst_port_int == pve_ssh_port:
                return True
        remote_ips = settings.get_remote_server_ips()
        if dst_host in remote_ips and dst_port_int == 22:
            return True

    if src_port and is_local_source and await is_local_bot_process(src_port):
        return True

    return False
