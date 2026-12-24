# bot/core/messages/spectre.py
"""Шаблоны сообщений для Spectre VPN панели (входы, 2FA, сессии, новые IP) на GFM Markdown с поддержкой i18n."""

import html
import datetime
from typing import Any, Dict, List
from core.messages.i18n import _, get_all_locale_values
from core.sys_utils import format_bytes, make_progress_bar, parse_geoip_parts


def get_spectre_text(key: str, **kwargs) -> str:
    """Возвращает локализованную строку или подпись кнопки из namespace `spectre`."""
    return _("spectre", key, **kwargs)


def get_spectre_all_locale_values(key: str) -> set[str]:
    """Возвращает все локализованные значения ключа namespace `spectre`."""
    return get_all_locale_values("spectre", key)


def _build_geo_rows(geoip_info):
    geo_str, isp_str = parse_geoip_parts(geoip_info)
    if not geo_str and not isp_str:
        return ""

    geo_label = _("spectre", "geo_label")
    isp_label = _("spectre", "isp_label")
    geo_val = geo_str or _("spectre", "geo_unknown")

    rows = f'  <tr>\n    <td align="left"><b>{geo_label}</b></td>\n    <td align="left"><code>{html.escape(geo_val)}</code></td>\n  </tr>\n'
    if isp_str:
        rows += f'  <tr>\n    <td align="left"><b>{isp_label}</b></td>\n    <td align="left"><code>{html.escape(isp_str)}</code></td>\n  </tr>\n'
    return rows

def get_new_ip_alert(protocol, panel_name, username, client_ip, timestamp_str, history_list, geoip_info=None):
    history_lines = []
    for h in history_list:
        try:
            time_formatted = datetime.datetime.fromtimestamp(h["timestamp"]).strftime("%d.%m %H:%M")
        except Exception:
            time_formatted = _("spectre", "history_unknown")
        history_lines.append(f"• `{html.escape(str(h['ip']))}` ({time_formatted}) — {html.escape(str(h['duration']))}")
    history_text = "\n".join(history_lines) if history_lines else _("spectre", "history_empty")

    geo_row = _build_geo_rows(geoip_info)

    return _(
        "spectre", "new_ip_alert",
        protocol=html.escape(str(protocol)),
        panel_name=html.escape(str(panel_name)),
        username=html.escape(str(username)),
        client_ip=html.escape(str(client_ip)),
        geo_row=geo_row,
        history_text=history_text.strip(),
    )

def get_session_activity_card(protocol, panel_name, username, download_bytes, upload_bytes, timeline_lines):
    download = format_bytes(download_bytes)
    upload = format_bytes(upload_bytes)
    
    if isinstance(timeline_lines, str):
        timeline_lines = [timeline_lines]
    displayed_lines = [html.escape(str(line)) for line in timeline_lines[-15:]]
    timeline = "\n".join(displayed_lines)
    if len(timeline_lines) > 15:
        timeline = _("spectre", "timeline_show_more") + "\n" + timeline

    return _(
        "spectre", "session_activity_card",
        protocol=html.escape(str(protocol)),
        panel_name=html.escape(str(panel_name)),
        username=html.escape(str(username)),
        download=html.escape(str(download)),
        upload=html.escape(str(upload)),
        timeline=timeline.strip(),
    )


def get_client_disconnected_alert(protocol, panel_name, username, client_ip, timestamp_str, geoip_info=None):
    geo_row = _build_geo_rows(geoip_info)
            
    return _(
        "spectre", "client_disconnected_alert",
        protocol=html.escape(str(protocol)),
        panel_name=html.escape(str(panel_name)),
        username=html.escape(str(username)),
        client_ip=html.escape(str(client_ip)),
        geo_row=geo_row,
    )

def get_ips_autoblock_alert_audit(panel_name, email, details, time_str):
    return _(
        "spectre", "ips_autoblock_alert_audit",
        panel_name=html.escape(str(panel_name)),
        email=html.escape(str(email)),
        details=html.escape(str(details)),
    )

def get_login_success_alert(panel_name, username, ip, details, time_str, geoip_info=None):
    geo_row = _build_geo_rows(geoip_info)
            
    return _(
        "spectre", "login_success_alert",
        panel_name=html.escape(str(panel_name)),
        username=html.escape(str(username)),
        ip=html.escape(str(ip)),
        geo_row=geo_row,
        details=html.escape(str(details)),
    )

def get_spectre_2fa_alert(panel_name, username, client_ip, time_str, geoip_info=None):
    geo_row = _build_geo_rows(geoip_info)
            
    return _(
        "spectre", "spectre_2fa_alert",
        panel_name=html.escape(str(panel_name)),
        username=html.escape(str(username)),
        client_ip=html.escape(str(client_ip)),
        geo_row=geo_row,
    )

def get_panel_status_message(panel_name, cpu, mem_curr, mem_tot, mem_pct, uptime, total_inbounds, total_clients, active_clients, online_clients, blocked_clients):
    cpu_bar = make_progress_bar(cpu)
    mem_bar = make_progress_bar(mem_pct)
    
    days = uptime // 86400
    hours = (uptime % 86400) // 3600
    minutes = (uptime % 3600) // 60
    uptime_str = _("spectre", "uptime_format", days=days, hours=hours, minutes=minutes)

    return _(
        "spectre", "panel_status_message",
        panel_name=html.escape(str(panel_name)), cpu_bar=cpu_bar, cpu=cpu,
        mem_bar=mem_bar, mem_curr=mem_curr, mem_tot=mem_tot,
        uptime_str=uptime_str, total_inbounds=total_inbounds,
        total_clients=total_clients, active_clients=active_clients,
        online_clients=online_clients, blocked_clients=blocked_clients
    )

def get_top_traffic_table(results, period):
    period_label = _("spectre", "top_traffic_today") if period == "today" else _("spectre", "top_traffic_month")
    
    rows = []
    rows.append('<table bordered striped compact>')
    rows.append('  <tr>')
    rows.append(f'    <th colspan="3" align="center"><b>{_("spectre", "top_traffic_title", period_label=period_label)}</b></th>')
    rows.append('  </tr>')
    
    has_any_data = False
    
    for r in results:
        if isinstance(r, Exception):
            continue
            
        panel, success, res = r
        if not success or not res.get("success"):
            error_info = res.get("msg") or res.get("error") or "Unknown error"
            rows.append('  <tr>')
            rows.append(f'    <td colspan="3" align="left"><b>{_("spectre", "top_traffic_error", panel_name=html.escape(panel.name), error_info=html.escape(str(error_info)))}</b></td>')
            rows.append('  </tr>')
            continue
            
        users = res.get("users", [])
        rows.append('  <tr>')
        rows.append(f'    <th colspan="3" align="left"><b>{_("spectre", "top_traffic_panel_header", panel_name=html.escape(panel.name))}</b></th>')
        rows.append('  </tr>')
        
        if users:
            has_any_data = True
            rows.append('  <tr>')
            rows.append(f'    <th align="center"><b>{_("spectre", "top_traffic_rank")}</b></th>')
            rows.append(f'    <th align="left"><b>{_("spectre", "top_traffic_user")}</b></th>')
            rows.append(f'    <th align="center"><b>{_("spectre", "top_traffic_traffic")}</b></th>')
            rows.append('  </tr>')
            
            for idx, user in enumerate(users[:10], 1):
                gb = user["total"] / (1024**3)
                rows.append('  <tr>')
                rows.append(f'    <td align="center">{idx}</td>')
                rows.append(f'    <td align="left"><code>{html.escape(user["email"])}</code></td>')
                rows.append(f'    <td align="center"><b>{gb:.3f} GB</b></td>')
                rows.append('  </tr>')
        else:
            rows.append('  <tr>')
            rows.append(f'    <td colspan="3" align="center"><i>{_("spectre", "top_traffic_no_activity")}</i></td>')
            rows.append('  </tr>')
            
    if not has_any_data:
        rows.append('  <tr>')
        rows.append(f'    <td colspan="3" align="center"><i>{_("spectre", "top_traffic_no_data")}</i></td>')
        rows.append('  </tr>')
        
    rows.append('</table>')
    rows.append(_("spectre", "top_traffic_footer"))
    return "\n".join(rows)


def get_spectre_auto_backup_caption(panel_name: str) -> str:
    """Возвращает подпись документа автоматического бэкапа панели."""
    return _("spectre", "auto_backup_caption", name=html.escape(str(panel_name)))


def get_spectre_ip_blocked_message(username: str, ip: str) -> str:
    """Возвращает сообщение о блокировке IP клиента на панелях."""
    return _(
        "spectre",
        "ip_blocked_msg",
        username=html.escape(str(username)),
        ip=html.escape(str(ip)),
    )


def get_spectre_ip_approved_message(username: str, ip: str) -> str:
    """Возвращает сообщение о разрешении IP клиента."""
    return _(
        "spectre",
        "ip_approved_msg",
        username=html.escape(str(username)),
        ip=html.escape(str(ip)),
    )


def get_spectre_allow_ip_result(username: str, ip: str, ok: bool) -> str:
    """Возвращает результат команды /allow_ip."""
    if ok:
        return _(
            "spectre",
            "allow_ip_success",
            ip=html.escape(ip or "cleared"),
            username=html.escape(username),
        )
    return _("spectre", "allow_ip_failed")


def get_spectre_audit_logs_text(panel_name: str, logs: List[Dict[str, Any]]) -> str:
    """Формирует текст журнала аудита панели Spectre."""
    escaped_panel = html.escape(str(panel_name))
    msg = _("spectre", "audit_logs_title", name=escaped_panel)
    for log in logs:
        dt = datetime.datetime.fromtimestamp(log["timestamp"])
        time_str = dt.strftime("%d.%m %H:%M:%S")
        target_str = f" ➔ <code>{html.escape(str(log['target']))}</code>" if log.get("target") else ""
        details_str = f" (<i>{html.escape(str(log['details']))}</i>)" if log.get("details") else ""

        msg += f"🕒 <code>{time_str}</code> | 👤 <b>{html.escape(str(log.get('username', '')))}</b>\n"
        msg += f"⚙️ <code>{html.escape(str(log.get('action', '')))}</code>{target_str}{details_str}\n"
        msg += "────────────────────────\n"
    return msg


def get_spectre_my_client_card(item: Dict[str, Any]) -> str:
    """Формирует карточку подписки клиента по команде /my."""
    ib = item["inbound"]
    c = item["client"]
    links = item["links"]
    panel_name = item["panel_name"]

    up_gb = c["up"] / (1024**3)
    down_gb = c["down"] / (1024**3)
    total_gb = c["total"] / (1024**3) if c["total"] > 0 else _("spectre", "no_traffic_limit")
    total_gb_str = _("spectre", "limit_gb", limit=total_gb) if isinstance(total_gb, float) else total_gb

    if c["enable"] == 1:
        status_str = _("spectre", "status_active")
    else:
        reason = c.get("block_reason") or _("spectre", "reason_limit_exceeded")
        status_str = _("spectre", "status_blocked_with_reason", reason=reason)

    exp_str = _("spectre", "expires_never")
    if c["expiry_time"] > 0:
        dt = datetime.datetime.fromtimestamp(c["expiry_time"] / 1000)
        exp_str = dt.strftime("%Y-%m-%d %H:%M:%S")

    msg = _(
        "spectre",
        "client_card_sub_title",
        email=html.escape(c["email"]),
        panel_name=panel_name,
        remark=ib["remark"],
        port=ib["port"],
        protocol=ib["protocol"].upper(),
        download_gb=down_gb,
        upload_gb=up_gb,
        total_gb_str=total_gb_str,
        expiry_str=exp_str,
        status_str=status_str,
    )
    for link in links:
        msg += f"<code>{html.escape(link)}</code>\n\n"
    msg += _("spectre", "copy_link_hint")
    return msg


def get_spectre_action_result_line(panel_name: str, kind: str, action: str = "generic", msg: str = "") -> str:
    """Форматирует строку статуса операции над клиентом на одной панели."""
    if kind == "success":
        status_key = "mgr_status_banned" if action == "ban" else ("mgr_status_unbanned" if action == "unban" else "mgr_status_success")
        return _("spectre", "mgr_action_detail_line", panel_name=panel_name, status_text=_("spectre", status_key), msg=msg)
    if kind == "missing":
        return _(
            "spectre",
            "mgr_action_missing_line",
            panel_name=panel_name,
            status_text=_("spectre", "mgr_status_not_required"),
            missing_note=_("spectre", "mgr_client_missing_note"),
        )
    return _("spectre", "mgr_action_detail_line", panel_name=panel_name, status_text=_("spectre", "mgr_status_error"), msg=msg)


def get_spectre_client_profile_card(
    panel_name: str,
    email: str,
    client_info: Dict[str, Any],
    is_online: bool = False,
) -> str:
    """Формирует карточку профиля клиента в меню управления панелью Spectre."""
    up_gb = client_info.get("up", 0) / (1024**3)
    down_gb = client_info.get("down", 0) / (1024**3)
    total_raw = client_info.get("total", 0)
    total_gb = total_raw / (1024**3) if total_raw > 0 else _("spectre", "no_limit")
    total_gb_str = f"{total_gb:.2f} GB" if isinstance(total_gb, float) else str(total_gb)

    if client_info.get("enable") == 1:
        status_str = _("spectre", "status_online") if is_online else _("spectre", "status_offline")
    else:
        reason = html.escape(str(client_info.get("block_reason") or _("spectre", "blocked_by_admin")))
        status_str = _("spectre", "status_blocked", reason=reason)

    exp_str = _("spectre", "expiry_never")
    if client_info.get("expiry_time", 0) > 0:
        dt = datetime.datetime.fromtimestamp(client_info["expiry_time"] / 1000)
        exp_str = dt.strftime("%Y-%m-%d %H:%M:%S")

    return _(
        "spectre",
        "client_profile_card",
        email=html.escape(email),
        panel_name=html.escape(str(panel_name)),
        down_gb=down_gb,
        up_gb=up_gb,
        total_gb_str=html.escape(total_gb_str),
        exp_str=html.escape(exp_str),
        status_str=status_str,
    )

