# bot/core/messages/router.py
"""Шаблоны сообщений для роутера и управления клиентами с поддержкой Rich Bot API и i18n."""

import html
from typing import List, Dict, Any, Optional
from core.config import settings
from core.messages.i18n import _


_OPNSENSE_KEY_OVERRIDES = {
    "btn_allow_port_alert": "btn_allow_port_alert_opnsense",
    "btn_allow_all_alert": "btn_allow_all_alert_opnsense",
    "btn_allow_port_menu": "btn_allow_port_menu_opnsense",
    "btn_allow_all_ports": "btn_allow_all_ports_opnsense",
    "btn_disallow_port_action": "btn_disallow_port_action_opnsense",
    "prompt_allow_port_service": "prompt_allow_port_service_opnsense",
    "prompt_custom_allow_port_input": "prompt_custom_allow_port_input_opnsense",
    "action_allowing_port_ssh": "action_allowing_port_opnsense",
    "action_disallowing_port_ssh": "action_disallowing_port_opnsense",
    "col_allowed_ports": "col_allowed_ports_opnsense",
    "allowed_ports_all": "allowed_ports_all_opnsense",
    "allowed_ports_none": "allowed_ports_none_opnsense",
    "port_allowed_success": "port_allowed_success_opnsense",
    "port_allowed_footer": "port_allowed_footer_opnsense",
    "port_disallowed_success": "port_disallowed_success_opnsense",
}


def _resolve_router_key(key: str) -> str:
    if (getattr(settings, "router_type", "") or "").strip().lower() == "opnsense":
        return _OPNSENSE_KEY_OVERRIDES.get(key, key)
    return key


def get_router_text(key: str, **kwargs) -> str:
    """Возвращает локализованный текст или подпись кнопки из namespace `router`."""
    return _("router", _resolve_router_key(key), **kwargs)

def get_router_recovery_alert(ip, rules_str):
    return _(
        "router", "router_recovery_alert",
        ip=ip, rules_str=rules_str
    )

def get_router_unknown_block_alert(ip, rules_str):
    return _(
        "router", "router_unknown_block_alert",
        ip=ip, rules_str=rules_str
    )

def get_router_autoblock_alert(src_ip, dst_host, dst_port, proto, timestamp):
    return _(
        "router", "router_autoblock_alert",
        src_ip=src_ip, dst_host=dst_host, dst_port=dst_port,
        proto=proto, timestamp=timestamp, threshold=settings.router_max_violations
    )

def get_router_port_alert(type_str, proto, src_ip, src_port, dst_host, dst_port, timestamp):
    return _(
        "router", "router_port_alert",
        type_str=type_str, proto=proto, src_ip=src_ip,
        src_port=src_port, dst_host=dst_host, dst_port=dst_port,
        timestamp=timestamp
    )

def get_router_clients_list_text(has_clients: bool) -> str:
    if not has_clients:
        return _("router", "clients_list_empty")
    return _("router", "clients_list_header")

def get_router_client_details_card(
    hostname: str,
    ip: str,
    mac: str = "",
    active: bool = False,
    full_ban: Optional[Dict[str, Any]] = None,
    port_bans: Optional[List[Dict[str, Any]]] = None,
    allowed_ports: Optional[List[Dict[str, Any]]] = None,
    *args,
    **kwargs
) -> str:
    # Обратная совместимость, если port_bans передан 5-м аргументом вместо full_ban
    if isinstance(full_ban, list) and port_bans is None:
        port_bans = full_ban
        full_ban = None

    status_emoji = _("router", "status_active") if active else _("router", "status_offline")
    port_bans_list = port_bans if isinstance(port_bans, list) else []
    allowed_ports_list = allowed_ports if isinstance(allowed_ports, list) else []
    
    if full_ban:
        ban_status = _("router", "ban_status_full")
    elif port_bans_list:
        ban_status = _("router", "ban_status_ports")
    else:
        ban_status = _("router", "ban_status_none")
        
    bans_count = (1 if full_ban else 0) + len(port_bans_list)
    total_rules = bans_count + len(allowed_ports_list)
    
    if any(p.get('port') == 0 or p.get('protocol') == 'all' for p in allowed_ports_list):
        allowed_str = get_router_text("allowed_ports_all")
    elif allowed_ports_list:
        allowed_str = ", ".join(
            f"<code>{html.escape(str(p.get('port')))}/{html.escape(str(p.get('protocol')))}</code>"
            for p in allowed_ports_list
        )
    else:
        allowed_str = get_router_text("allowed_ports_none")
    
    rows = []
    rows.append('<table bordered striped compact>')
    rows.append('  <tr>')
    rows.append(f'    <th colspan="2" align="center"><b>{_("router", "client_details_title")}</b></th>')
    rows.append('  </tr>')
    rows.append('  <tr>')
    rows.append(f'    <td align="left"><b>{_("router", "col_device_name")}</b></td>')
    rows.append(f'    <td align="left"><code>{html.escape(hostname)}</code></td>')
    rows.append('  </tr>')
    rows.append('  <tr>')
    rows.append(f'    <td align="left"><b>{_("router", "col_ip")}</b></td>')
    rows.append(f'    <td align="left"><code>{html.escape(ip)}</code></td>')
    rows.append('  </tr>')
    rows.append('  <tr>')
    rows.append(f'    <td align="left"><b>{_("router", "col_mac")}</b></td>')
    rows.append(f'    <td align="left"><code>{html.escape(mac)}</code></td>')
    rows.append('  </tr>')
    rows.append('  <tr>')
    rows.append(f'    <td align="left"><b>{_("router", "col_net_status")}</b></td>')
    rows.append(f'    <td align="left">{status_emoji}</td>')
    rows.append('  </tr>')
    rows.append('  <tr>')
    rows.append(f'    <td align="left"><b>{_("router", "col_ban_status")}</b></td>')
    rows.append(f'    <td align="left">{ban_status}</td>')
    rows.append('  </tr>')
    rows.append('  <tr>')
    rows.append(f'    <td align="left"><b>{get_router_text("col_allowed_ports")}</b></td>')
    rows.append(f'    <td align="left">{allowed_str}</td>')
    rows.append('  </tr>')
    rows.append('</table>\n')
    
    rows.append(_("router", "client_active_rules_footer", count=total_rules))
    return "\n".join(rows)

def get_router_ban_all_menu_text(ip: str) -> str:
    return _("router", "prompt_ban_all_duration", ip=ip)

def get_router_ban_port_menu_text(ip: str) -> str:
    return _("router", "prompt_ban_port_service", ip=ip)

def get_router_ban_port_duration_text(ip: str, port_label: str, proto: str) -> str:
    return _("router", "prompt_ban_port_duration", ip=ip, port=port_label, proto=proto)

def get_router_custom_port_prompt_text(ip: str) -> str:
    return _("router", "prompt_custom_port_input", ip=ip)

def get_router_allow_port_menu_text(ip: str) -> str:
    return get_router_text("prompt_allow_port_service", ip=ip)

def get_router_custom_allow_port_prompt_text(ip: str) -> str:
    return get_router_text("prompt_custom_allow_port_input", ip=ip)

def get_router_active_bans_text(
    ip: str,
    full_ban: Optional[Dict[str, Any]] = None,
    port_bans: Optional[List[Dict[str, Any]]] = None,
    allowed_ports: Optional[List[Dict[str, Any]]] = None,
    *args,
    **kwargs
) -> str:
    if isinstance(full_ban, list) and port_bans is None:
        port_bans = full_ban
        full_ban = None

    text = _("router", "active_bans_header", ip=html.escape(str(ip)))
    if full_ban:
        expire = full_ban.get('expire_time')
        expire_label = expire.split(".")[0].replace("T", " ") if expire else _("router", "dur_forever")
        text += _("router", "active_ban_ip_item", expire=html.escape(str(expire_label)))
        
    for pb in (port_bans or []):
        p = html.escape(str(pb.get('port')))
        proto = html.escape(str(pb.get('protocol')))
        expire = pb.get('expire_time')
        expire_label = expire.split(".")[0].replace("T", " ") if expire and expire != "never" else _("router", "dur_forever")
        text += _("router", "active_ban_port_item", port=p, proto=proto, expire=html.escape(str(expire_label)))
        
    allowed_ports_list = allowed_ports if isinstance(allowed_ports, list) else []
    if allowed_ports_list:
        text += f"\n\n🟢 <b>{get_router_text('col_allowed_ports')}:</b>\n"
        for ap in allowed_ports_list:
            p = html.escape(str(ap.get('port')))
            proto = html.escape(str(ap.get('protocol')))
            reason = html.escape(str(ap.get('reason') or _('router', 'reason_manual')))
            if str(ap.get('port')) == "0" or ap.get('protocol') == 'all':
                text += f"  • <b>{get_router_text('allowed_ports_all')}</b> ({reason})\n"
            else:
                text += f"  • <code>{p}/{proto}</code> ({reason})\n"

    if not full_ban and not port_bans and not allowed_ports_list:
        text += _("router", "active_bans_empty")
        
    return text
