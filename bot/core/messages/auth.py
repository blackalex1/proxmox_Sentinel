# bot/core/messages/auth.py
"""Шаблоны сообщений для авторизаций (SSH, Web GUI, SUDO) на GFM Markdown с поддержкой i18n."""

import html
from core.messages.i18n import _
from core.sys_utils import parse_geoip_parts


def get_auth_text(key: str, **kwargs) -> str:
    """Возвращает локализованную строку или текст кнопки из namespace `auth`."""
    return _("auth", key, **kwargs)


def _build_auth_geo_rows(geoip_info):
    geo_str, isp_str = parse_geoip_parts(geoip_info)
    if not geo_str and not isp_str:
        return ""

    geo_label = _("auth", "geo_label")
    isp_label = _("auth", "isp_label")

    rows = f"| {geo_label} | `{geo_str}` |\n"
    if isp_str:
        rows += f"| {isp_label} | `{isp_str}` |\n"
    return rows

def get_vps_ssh_login_alert(ip, username, client_ip, auth_method, key_name, fingerprint, timestamp, security_warning_str, line, geoip_info=None):
    key_info = ""
    if auth_method == "publickey" and fingerprint:
        key_val = key_name or fingerprint
        key_info = _("auth", "vps_ssh_key_info", key_val=key_val)
    
    security_aside = ""
    if security_warning_str:
        security_aside = f"\n> {security_warning_str}\n"

    raw_line = line.strip()
    geo_row = _build_auth_geo_rows(geoip_info)

    return _(
        "auth", "vps_ssh_login_alert",
        ip=ip, username=username, client_ip=client_ip,
        auth_method=auth_method, key_info=key_info,
        security_aside=security_aside, raw_line=raw_line, geo_row=geo_row
    )

def get_pve_web_login_alert(target_str, user, timestamp, line):
    return _(
        "auth", "pve_web_login_alert",
        target_str=target_str, user=user, line=line.strip()
    )

def get_pve_web_fail_alert(target_str, user, ip, reason, timestamp, line, geoip_info=None):
    geo_row = _build_auth_geo_rows(geoip_info)
            
    return _(
        "auth", "pve_web_fail_alert",
        target_str=target_str, user=user, ip=ip,
        geo_row=geo_row, reason=reason, line=line.strip()
    )

def get_ssh_login_alert(title_str, emoji_str, target_str, user, ip, method, fingerprint, timestamp, line, geoip_info=None):
    key_row = ""
    if fingerprint:
        key_row = _("auth", "ssh_key_row", fingerprint=fingerprint)
            
    geo_row = _build_auth_geo_rows(geoip_info)
            
    return _(
        "auth", "ssh_login_alert",
        emoji_str=emoji_str, title_str=title_str,
        target_str=target_str, user=user, ip=ip,
        geo_row=geo_row, method=method, key_row=key_row, line=line.strip()
    )

def get_ssh_fail_alert(title_str, emoji_str, target_str, user, ip, method_ru, timestamp, line, geoip_info=None):
    geo_row = _build_auth_geo_rows(geoip_info)
            
    return _(
        "auth", "ssh_fail_alert",
        emoji_str=emoji_str, title_str=title_str,
        target_str=target_str, user=user, ip=ip,
        geo_row=geo_row, method_ru=method_ru, line=line.strip()
    )

def _sanitize_markdown_cell(value) -> str:
    """Normalizes single-line Markdown table cell content so commands/hosts do not break formatting."""
    text = "" if value is None else str(value)
    return text.replace("\r", " ").replace("\n", " ").replace("`", "'").replace("|", "¦").strip()


def get_sudo_title(target_kind: str = "host", denied_reason: str = "") -> str:
    kind = target_kind if target_kind in ("host", "lxc", "vps") else "host"
    if denied_reason:
        return _("auth", f"sudo_title_denied_{kind}", reason=_sanitize_markdown_cell(denied_reason))
    return _("auth", f"sudo_title_{kind}")


def get_sudo_alert(title_str, emoji_str, target_str, user, run_as, command, timestamp, line):
    return _(
        "auth", "sudo_alert",
        emoji_str=emoji_str,
        title_str=_sanitize_markdown_cell(title_str),
        target_str=_sanitize_markdown_cell(target_str),
        user=_sanitize_markdown_cell(user),
        run_as=_sanitize_markdown_cell(run_as),
        command=_sanitize_markdown_cell(command),
        line=line.strip(),
    )

def get_ssh_close_alert(target_str, user, ip, timestamp, line):
    ip_row = ""
    if ip:
        ip_row = _("auth", "ssh_ip_row", ip=ip)
            
    return _(
        "auth", "ssh_close_alert",
        target_str=target_str, user=user, ip_row=ip_row, line=line.strip()
    )


def get_ssh_alert_updated_text(orig_text: str, status_text: str) -> str:
    """Форматирует обновлённое сообщение SSH-алерта после сброса сессии или блокировки ключа."""
    return f"{orig_text}\n\n🛑 <b>{html.escape(status_text)}</b>"
