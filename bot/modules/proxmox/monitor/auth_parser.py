from typing import Tuple, Optional, Dict, Any
from core.config import settings
from core.messages.auth import (
    get_auth_text,
    get_pve_web_login_alert,
    get_pve_web_fail_alert,
    get_ssh_login_alert,
    get_ssh_fail_alert,
    get_sudo_alert,
    get_sudo_title,
    get_ssh_close_alert,
)
from core import sentinel_core_bridge
from .utils import get_geoip_info

async def parse_auth_line(
    line: str,
    vmid: int,
    timestamp: str,
    container_name: str,
    host_label: Optional[str] = None,
    host_ip: Optional[str] = None,
    scope: Optional[str] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """
    Парсинг логов аутентификации контейнера/хоста через Go-ядро sentinel_core.
    Возвращает кортеж (event_dict, alert_message) или (None, None).
    """
    core_ev = sentinel_core_bridge.parse_auth_line(line, scope=scope)
    if not core_ev or core_ev.get("is_duplicate"):
        return None, None

    ev_type = core_ev.get("type")
    user = core_ev.get("user") or "unknown"
    ip = core_ev.get("source_ip") or ""
    pid = core_ev.get("pid")
    port = core_ev.get("port") or 0
    auth_method = core_ev.get("auth_method") or ""
    fingerprint = core_ev.get("key_fingerprint") or ""
    command = core_ev.get("command") or ""
    run_as = core_ev.get("run_as") or "root"
    reason = core_ev.get("reason") or ""

    host_word = get_auth_text("host_word")
    clean_ip = (host_ip or "").strip()
    if host_label:
        if int(vmid) == 0:
            ip_suffix = f" ({clean_ip})" if clean_ip and clean_ip not in host_label else ""
            target_str = f"{host_word} {host_label}{ip_suffix}"
        else:
            target_str = f"[{host_label}] LXC {vmid} ({container_name})"
    else:
        if int(vmid) == 0:
            ip_suffix = f" ({clean_ip})" if clean_ip else ""
            target_str = f"{host_word} Proxmox VE{ip_suffix}"
        else:
            target_str = f"LXC {vmid} ({container_name})"
    emoji_str = "🖥" if int(vmid) == 0 else "🔒"

    # 1. Proxmox VE Web GUI login
    if ev_type == "PVE_WEB_LOGIN":
        event = {
            'time': timestamp,
            'type': 'SUCCESS',
            'user': user,
            'ip': 'WEB_GUI',
            'msg': get_auth_text("hist_pve_web_login")
        }
        msg = get_pve_web_login_alert(target_str, user, timestamp, line)
        return event, msg

    # 2. Proxmox VE Web GUI failure
    if ev_type == "PVE_WEB_FAIL":
        geoip_info = await get_geoip_info(ip) if ip else None
        event = {
            'time': timestamp,
            'type': 'FAILED',
            'user': user,
            'ip': ip,
            'msg': get_auth_text("hist_pve_web_fail", reason=reason)
        }
        msg = get_pve_web_fail_alert(target_str, user, ip, reason, timestamp, line, geoip_info=geoip_info)
        return event, msg

    # 3. SSH Successful login
    if ev_type == "SSH_LOGIN":
        geoip_info = await get_geoip_info(ip) if ip else None
        event = {
            'time': timestamp,
            'type': 'SUCCESS',
            'user': user,
            'ip': ip,
            'port': port,
            'pid': pid,
            'msg': get_auth_text("hist_ssh_login_port", auth_method=auth_method, port=port)
        }
        if fingerprint:
            event['fingerprint'] = fingerprint

        title_str = get_auth_text("ssh_login_title_host" if vmid == 0 else "ssh_login_title_lxc")
        msg = get_ssh_login_alert(title_str, emoji_str, target_str, user, ip, auth_method, fingerprint, timestamp, line, geoip_info=geoip_info)
        return event, msg

    # 4. SSH Failed login (по умолчанию без алертов в Telegram — расчёт на fail2ban)
    if ev_type == "SSH_FAILED_AUTH":
        method_ru = get_auth_text("ssh_fail_method_password" if auth_method == "password" else "ssh_fail_method_key")
        event = {
            'time': timestamp,
            'type': 'FAILED',
            'user': user,
            'ip': ip,
            'msg': get_auth_text("hist_ssh_fail_port", method=method_ru, port=port)
        }
        if not getattr(settings, "alert_ssh_failed_auth", False):
            return event, None
        geoip_info = await get_geoip_info(ip) if ip else None
        title_str = get_auth_text("ssh_fail_title_host" if vmid == 0 else "ssh_fail_title_lxc")
        msg = get_ssh_fail_alert(title_str, emoji_str, target_str, user, ip, method_ru, timestamp, line, geoip_info=geoip_info)
        return event, msg

    # 5. SUDO execution
    if ev_type == "SUDO_EXEC":
        if not settings.alert_sudo_execute:
            return None, None
        if settings.should_ignore_sudo_user(user):
            return None, None
        from modules.ansible.handlers.setup_common import is_active_ansible_sudo_execution
        if is_active_ansible_sudo_execution(
            user,
            command,
            reason=reason,
            vmid=vmid,
            host_ip=host_ip or "",
            container_name=container_name,
            scope=scope,
        ):
            return None, None
        if vmid in (0, "0", None):
            from core.remote_ssh import is_bot_sudo_command
            if is_bot_sudo_command(
                host_ip,
                user,
                core_ev.get("command") or "",
                reason=core_ev.get("reason") or "",
                scope=scope,
            ):
                return None, None
        event = {
            'time': timestamp,
            'type': 'SUDO',
            'user': user,
            'ip': 'LOCAL',
            'msg': (
                f"sudo DENIED ({reason}) [{run_as}]: {command[:50]}"
                if reason
                else f"sudo [{run_as}]: {command[:50]}"
            ),
        }
        title_str = get_sudo_title("host" if int(vmid) == 0 else "lxc", denied_reason=reason)
        msg = get_sudo_alert(title_str, emoji_str, target_str, user, run_as, command, timestamp, line)
        return event, msg

    # 6. SSH Logout / Closed session
    if ev_type == "SSH_LOGOUT":
        event = {
            'time': timestamp,
            'type': 'CLOSE',
            'user': user,
            'ip': ip,
            'port': port,
            'pid': pid,
            'msg': (
                get_auth_text("hist_ssh_close_port", port=port)
                if port
                else get_auth_text("hist_ssh_close_user", user=user)
            )
        }
        msg = get_ssh_close_alert(target_str, user, ip if ip else None, timestamp, line)
        return event, msg

    return None, None
