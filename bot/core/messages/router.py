# bot/core/messages/router.py
"""Шаблоны сообщений для роутера и управления клиентами с поддержкой Rich Bot API и i18n."""

import html
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple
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

def _summarize_router_client_state(
    active: bool,
    full_ban: Optional[Dict[str, Any]] = None,
    port_bans: Optional[List[Dict[str, Any]]] = None,
    allowed_ports: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Агрегирует сетевой статус, ограничения и разрешённые порты клиента роутера."""
    if isinstance(full_ban, list) and port_bans is None:
        port_bans = full_ban
        full_ban = None

    port_bans_list = port_bans if isinstance(port_bans, list) else []
    allowed_ports_list = allowed_ports if isinstance(allowed_ports, list) else []

    status_emoji = _("router", "status_active") if active else _("router", "status_offline")
    if full_ban:
        ban_kind = "full"
        ban_status = _("router", "ban_status_full")
    elif port_bans_list:
        ban_kind = "ports"
        ban_status = _("router", "ban_status_ports")
    else:
        ban_kind = "none"
        ban_status = _("router", "ban_status_none")

    bans_count = (1 if full_ban else 0) + len(port_bans_list)
    total_rules = bans_count + len(allowed_ports_list)
    is_trusted_all = any(p.get("port") == 0 or p.get("protocol") == "all" for p in allowed_ports_list)

    if is_trusted_all:
        allowed_plain = get_router_text("allowed_ports_all")
        allowed_html = allowed_plain
    elif allowed_ports_list:
        allowed_plain = ", ".join(
            f"{p.get('port')}/{p.get('protocol')}"
            for p in allowed_ports_list
        )
        allowed_html = ", ".join(
            f"<code>{html.escape(str(p.get('port')))}/{html.escape(str(p.get('protocol')))}</code>"
            for p in allowed_ports_list
        )
    else:
        allowed_plain = get_router_text("allowed_ports_none")
        allowed_html = allowed_plain

    return {
        "full_ban": full_ban,
        "port_bans": port_bans_list,
        "allowed_ports": allowed_ports_list,
        "status_emoji": status_emoji,
        "ban_kind": ban_kind,
        "ban_status": ban_status,
        "total_rules": total_rules,
        "is_trusted_all": is_trusted_all,
        "allowed_plain": allowed_plain,
        "allowed_html": allowed_html,
    }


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
    state = _summarize_router_client_state(active, full_ban, port_bans, allowed_ports)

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
    rows.append(f'    <td align="left">{state["status_emoji"]}</td>')
    rows.append('  </tr>')
    rows.append('  <tr>')
    rows.append(f'    <td align="left"><b>{_("router", "col_ban_status")}</b></td>')
    rows.append(f'    <td align="left">{state["ban_status"]}</td>')
    rows.append('  </tr>')
    rows.append('  <tr>')
    rows.append(f'    <td align="left"><b>{get_router_text("col_allowed_ports")}</b></td>')
    rows.append(f'    <td align="left">{state["allowed_html"]}</td>')
    rows.append('  </tr>')
    rows.append('</table>\n')

    rows.append(_("router", "client_active_rules_footer", count=state["total_rules"]))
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


def _rich_cell(
    text: Any,
    *,
    align: str = "left",
    is_header: Optional[bool] = None,
    colspan: Optional[int] = None,
) -> Any:
    """Создаёт RichBlockTableCell с выравниванием по центру строки."""
    from core.rich import RichBlockTableCell

    kwargs: Dict[str, Any] = {"text": text, "align": align, "valign": "middle"}
    if is_header is not None:
        kwargs["is_header"] = is_header
    if colspan is not None:
        kwargs["colspan"] = colspan
    return RichBlockTableCell(**kwargs)


def _build_compact_table(rows: List[List[Any]], *, is_striped: bool = True) -> Any:
    """Создаёт компактную обрамлённую Rich-таблицу."""
    from core.rich import InputRichBlockTable

    tbl_kwargs: Dict[str, Any] = {"is_bordered": True, "is_striped": is_striped, "cells": rows}
    if "is_compact" in getattr(InputRichBlockTable, "model_fields", {}):
        tbl_kwargs["is_compact"] = True
    return InputRichBlockTable(**tbl_kwargs)


def _paginate_slice(items: Sequence[Any], page: int, page_size: int) -> Tuple[List[Any], int, int]:
    """Возвращает срез текущей страницы, нормализованный индекс и общее число страниц."""
    total_pages = max(1, (len(items) + page_size - 1) // page_size)
    cur_page = max(0, min(total_pages - 1, int(page)))
    start = cur_page * page_size
    return list(items[start:start + page_size]), cur_page, total_pages


def _inline_link_cell(
    label: str,
    callback_data: Optional[str],
    *,
    use_custom_emoji: Optional[bool] = None,
) -> Any:
    """Возвращает встроенную ссылку RichTextButton с защитой лимита 64 байта."""
    from core.rich import RichTextButton, build_rich_button

    if callback_data and len(callback_data.encode("utf-8")) <= 64:
        return RichTextButton(
            button=build_rich_button(
                label,
                callback_data=callback_data,
                style="link",
                use_custom_emoji=use_custom_emoji,
            )
        )
    return "—"


def _truncate_label(value: str, max_len: int) -> str:
    txt = str(value or "").strip()
    if len(txt) <= max_len:
        return txt
    return f"{txt[: max(1, max_len - 1)]}…"


def _format_router_type_label(raw_type: Optional[str] = None) -> str:
    val = (raw_type if raw_type is not None else (getattr(settings, "router_type", "") or "openwrt")).strip().lower()
    mapping = {
        "opnsense": "OPNsense",
        "openwrt": "OpenWrt",
        "keenetic": "Keenetic",
    }
    return mapping.get(val, val.upper() if val else "Router")


def _format_expire_short(expire_val: Any) -> str:
    raw = str(expire_val or "").strip()
    if not raw or raw == "never":
        return _("router", "dur_forever")
    return raw.split(".")[0].replace("T", " ")


def build_router_clients_rich_message(
    clients: Sequence[Dict[str, Any]],
    *,
    full_banned_ips: Iterable[str] = (),
    port_bans_by_ip: Optional[Dict[str, int]] = None,
    allowed_ports_by_ip: Optional[Dict[str, int]] = None,
    trusted_all_ips: Iterable[str] = (),
    tab: str = "all",
    page: int = 0,
    page_size: int = 8,
    include_nav: bool = True,
    router_type_label: Optional[str] = None,
    make_client_cb: Optional[Callable[[str, str, int], Optional[str]]] = None,
    make_page_cb: Optional[Callable[[str, int], Optional[str]]] = None,
    use_custom_emoji: Optional[bool] = None,
) -> Optional[Any]:
    """Строит Rich Dashboard со списком клиентов роутера в виде таблицы с фильтрами и пагинацией."""
    from core.messages.keyboards import get_button_text
    from core.navigation import (
        build_rich_breadcrumbs,
        build_rich_nav_row,
        build_rich_pagination_block,
        is_rich_dashboard_supported,
    )
    from core.rich import (
        InputRichBlockButtons,
        InputRichBlockFooter,
        InputRichBlockParagraph,
        InputRichBlockSectionHeading,
        InputRichBlockTable,
        InputRichMessage,
        RichTextBold,
        RichTextCode,
        build_rich_button,
        build_rich_custom_emoji,
        parse_to_rich_text,
    )

    if not is_rich_dashboard_supported() or InputRichBlockTable is None:
        return None

    banned_set = {str(ip) for ip in (full_banned_ips or ())}
    trusted_set = {str(ip) for ip in (trusted_all_ips or ())}
    port_map = port_bans_by_ip or {}
    allow_map = allowed_ports_by_ip or {}

    normalized: List[Dict[str, Any]] = []
    for raw in (clients or ()):
        ip = str(raw.get("ip") or "").strip()
        if not ip:
            continue
        hostname = str(raw.get("hostname") or _("router", "hostname_unknown")).strip() or _("router", "hostname_unknown")
        active = bool(raw.get("active", False))
        is_full_ban = ip in banned_set
        port_bans_cnt = int(port_map.get(ip, 0) or 0)
        allowed_cnt = int(allow_map.get(ip, 0) or 0)
        is_trusted = ip in trusted_set
        has_rules = is_full_ban or port_bans_cnt > 0 or allowed_cnt > 0
        normalized.append({
            "ip": ip,
            "hostname": hostname,
            "mac": str(raw.get("mac") or "").strip(),
            "active": active,
            "is_full_ban": is_full_ban,
            "port_bans": port_bans_cnt,
            "allowed_ports": allowed_cnt,
            "is_trusted": is_trusted,
            "has_rules": has_rules,
        })

    normalized.sort(key=lambda c: (not c["active"], not c["has_rules"], c["ip"]))

    online_count = sum(1 for c in normalized if c["active"])
    rules_count = sum(1 for c in normalized if c["has_rules"])
    blocked_count = sum(1 for c in normalized if c["is_full_ban"] or c["port_bans"] > 0)

    cur_tab = tab if tab in ("all", "active", "rules") else "all"
    if cur_tab == "active":
        filtered = [c for c in normalized if c["active"]]
    elif cur_tab == "rules":
        filtered = [c for c in normalized if c["has_rules"]]
    else:
        filtered = normalized

    tab_codes = {"all": "a", "active": "o", "rules": "r"}
    page_cb_fn = make_page_cb or (
        lambda t, p: "r_list" if (t == "all" and p == 0) else f"r_clp:{tab_codes.get(t, 'a')}:{p}"
    )
    client_cb_fn = make_client_cb or (lambda ip, _t, _p: f"r_cl:{ip}")

    blocks: List[Any] = []
    crumbs = build_rich_breadcrumbs([
        (get_button_text("nav_crumb_menu"), "main_menu"),
        (_("router", "crumb_router"), None),
    ])
    if crumbs is not None:
        blocks.append(crumbs)

    blocks.append(
        InputRichBlockSectionHeading(
            text=[
                build_rich_custom_emoji("globe", use_custom_emoji=use_custom_emoji),
                " ",
                RichTextBold(text=_("router", "clients_rich_heading")),
            ],
            size=4,
        )
    )

    if normalized:
        tab_btns = [
            build_rich_button(
                _("router", "clients_tab_all", count=len(normalized)),
                callback_data=page_cb_fn("all", 0),
                style="primary" if cur_tab == "all" else None,
                use_custom_emoji=use_custom_emoji,
            ),
            build_rich_button(
                _("router", "clients_tab_active", count=online_count),
                callback_data=page_cb_fn("active", 0),
                emoji_key="green",
                style="primary" if cur_tab == "active" else None,
                use_custom_emoji=use_custom_emoji,
            ),
            build_rich_button(
                _("router", "clients_tab_rules", count=rules_count),
                callback_data=page_cb_fn("rules", 0),
                emoji_key="lock",
                style="primary" if cur_tab == "rules" else None,
                use_custom_emoji=use_custom_emoji,
            ),
        ]
        blocks.append(InputRichBlockButtons(align="center", buttons=tab_btns))

    cur_page = 0
    total_pages = 1
    if not normalized:
        blocks.append(
            InputRichBlockParagraph(
                text=parse_to_rich_text(_("router", "clients_list_empty"))
            )
        )
    elif not filtered:
        blocks.append(
            InputRichBlockParagraph(
                text=parse_to_rich_text(_("router", "clients_filter_empty"))
            )
        )
    else:
        page_items, cur_page, total_pages = _paginate_slice(filtered, page, page_size)
        rows: List[List[Any]] = [
            [
                _rich_cell(RichTextBold(text=_("router", "col_device_ip")), align="left", is_header=True),
                _rich_cell(RichTextBold(text=_("router", "col_status_summary")), align="center", is_header=True),
                _rich_cell(RichTextBold(text=_("router", "col_action")), align="right", is_header=True),
            ]
        ]
        for entry in page_items:
            short_host = _truncate_label(entry["hostname"], 18)
            short_ip = _truncate_label(entry["ip"], 24)
            device_nodes: List[Any] = [RichTextBold(text=short_host), " · ", RichTextCode(text=short_ip)]

            if entry["is_full_ban"]:
                status_nodes: List[Any] = [
                    build_rich_custom_emoji("red", use_custom_emoji=use_custom_emoji),
                    f" {_('router', 'badge_banned')}",
                ]
            else:
                if entry["active"]:
                    status_nodes = [
                        build_rich_custom_emoji("green", use_custom_emoji=use_custom_emoji),
                        f" {_('router', 'badge_online')}",
                    ]
                else:
                    status_nodes = [f"⚪ {_('router', 'badge_offline')}"]

                if entry["port_bans"] > 0:
                    status_nodes.extend([
                        " · ",
                        build_rich_custom_emoji("lock", use_custom_emoji=use_custom_emoji),
                        f" {entry['port_bans']}",
                    ])
                if entry["is_trusted"]:
                    status_nodes.append(f" · 🌐 {_('router', 'badge_trusted')}")
                elif entry["allowed_ports"] > 0:
                    status_nodes.append(f" · 🛡 {entry['allowed_ports']}")

            rows.append([
                _rich_cell(device_nodes, align="left"),
                _rich_cell(status_nodes, align="center"),
                _rich_cell(
                    _inline_link_cell(
                        _("router", "btn_open_inline"),
                        client_cb_fn(entry["ip"], cur_tab, cur_page),
                        use_custom_emoji=use_custom_emoji,
                    ),
                    align="right",
                ),
            ])
        blocks.append(_build_compact_table(rows, is_striped=True))

    if total_pages > 1:
        blocks.append(
            build_rich_pagination_block(
                cur_page,
                total_pages,
                lambda p: page_cb_fn(cur_tab, p) or "r_list",
                page_label=f"{cur_page + 1} / {total_pages}",
                prev_label=get_button_text("nav_btn_back_short"),
                next_label=get_button_text("nav_btn_forward_short"),
            )
        )

    if include_nav:
        blocks.append(
            build_rich_nav_row(
                refresh_cb=page_cb_fn(cur_tab, cur_page) or "r_list",
                refresh_text=_("router", "btn_refresh_short"),
                include_menu=True,
                menu_style="primary",
            )
        )

    if InputRichBlockFooter is not None:
        blocks.append(
            InputRichBlockFooter(
                text=_(
                    "router",
                    "clients_list_footer",
                    router_type=_format_router_type_label(router_type_label),
                    online=online_count,
                    blocked=blocked_count,
                    total=len(normalized),
                )
            )
        )

    return InputRichMessage(blocks=blocks)


def build_router_client_details_rich_message(
    hostname: str,
    ip: str,
    mac: str = "",
    active: bool = False,
    full_ban: Optional[Dict[str, Any]] = None,
    port_bans: Optional[List[Dict[str, Any]]] = None,
    allowed_ports: Optional[List[Dict[str, Any]]] = None,
    *,
    back_cb: str = "r_list",
    make_action_cb: Optional[Callable[[str, str], Optional[str]]] = None,
    use_custom_emoji: Optional[bool] = None,
) -> Optional[Any]:
    """Строит Rich Dashboard карточки управления конкретным клиентом роутера."""
    from core.messages.keyboards import get_button_text
    from core.navigation import (
        build_rich_breadcrumbs,
        build_rich_nav_row,
        is_rich_dashboard_supported,
    )
    from core.rich import (
        CopyTextButton,
        InputRichBlockButtons,
        InputRichBlockFooter,
        InputRichBlockSectionHeading,
        InputRichBlockTable,
        InputRichMessage,
        RichMessageButton,
        RichTextBold,
        RichTextButton,
        RichTextCode,
        build_rich_button,
        build_rich_custom_emoji,
    )

    if not is_rich_dashboard_supported() or InputRichBlockTable is None:
        return None

    state = _summarize_router_client_state(active, full_ban, port_bans, allowed_ports)
    cb_fn = make_action_cb or (lambda prefix, target_ip: f"{prefix}:{target_ip}")
    display_host = str(hostname or _("router", "hostname_unknown"))
    short_title = _truncate_label(display_host if display_host != _("router", "hostname_unknown") else ip, 22)

    head_emoji = build_rich_custom_emoji(
        "red" if state["ban_kind"] == "full" else ("green" if active else "server"),
        use_custom_emoji=use_custom_emoji,
    )

    blocks: List[Any] = []
    crumbs = build_rich_breadcrumbs([
        (get_button_text("nav_crumb_menu"), "main_menu"),
        (_("router", "crumb_router"), back_cb),
        (short_title, None),
    ])
    if crumbs is not None:
        blocks.append(crumbs)

    blocks.append(
        InputRichBlockSectionHeading(
            text=[
                head_emoji,
                " ",
                RichTextBold(text=_("router", "client_card_heading", name=display_host)),
            ],
            size=4,
        )
    )

    ip_nodes: List[Any] = [RichTextCode(text=ip)]
    if CopyTextButton is not None and RichMessageButton is not None and RichTextButton is not None:
        ip_nodes.extend([
            "  ",
            RichTextButton(
                button=RichMessageButton(
                    text=_("router", "btn_copy_short"),
                    style="link",
                    copy_text=CopyTextButton(text=str(ip)),
                )
            ),
        ])

    rows: List[List[Any]] = [
        [
            _rich_cell(["🖥 ", RichTextBold(text=_("router", "col_device_name"))]),
            _rich_cell(RichTextCode(text=display_host)),
        ],
        [
            _rich_cell(["🌐 ", RichTextBold(text=_("router", "col_ip"))]),
            _rich_cell(ip_nodes),
        ],
        [
            _rich_cell(["🔗 ", RichTextBold(text=_("router", "col_mac"))]),
            _rich_cell(RichTextCode(text=str(mac or "—"))),
        ],
        [
            _rich_cell(["⚡ ", RichTextBold(text=_("router", "col_net_status"))]),
            _rich_cell(state["status_emoji"]),
        ],
        [
            _rich_cell(["🛡 ", RichTextBold(text=_("router", "col_ban_status"))]),
            _rich_cell(state["ban_status"]),
        ],
        [
            _rich_cell(["🔓 ", RichTextBold(text=get_router_text("col_allowed_ports"))]),
            _rich_cell(RichTextCode(text=state["allowed_plain"]) if state["allowed_ports"] else state["allowed_plain"]),
        ],
    ]
    blocks.append(_build_compact_table(rows, is_striped=True))

    row1_btns: List[Any] = []
    if not state["full_ban"]:
        row1_btns.append(
            build_rich_button(
                get_router_text("btn_ban_all_full"),
                callback_data=cb_fn("r_ban_all_menu", ip),
                style="danger",
                use_custom_emoji=use_custom_emoji,
            )
        )
    else:
        row1_btns.append(
            build_rich_button(
                get_router_text("btn_unban_all_full"),
                callback_data=cb_fn("r_unban_all", ip),
                style="success",
                use_custom_emoji=use_custom_emoji,
            )
        )

    if state["total_rules"] > 0:
        row1_btns.append(
            build_rich_button(
                get_router_text("btn_manage_rules", count=state["total_rules"]),
                callback_data=cb_fn("r_bans", ip),
                style="primary",
                use_custom_emoji=use_custom_emoji,
            )
        )

    row2_btns: List[Any] = [
        build_rich_button(
            get_router_text("btn_allow_port_menu"),
            callback_data=cb_fn("r_allow_port_menu", ip),
            style="success",
            use_custom_emoji=use_custom_emoji,
        ),
        build_rich_button(
            get_router_text("btn_ban_port_menu"),
            callback_data=cb_fn("r_ban_port_menu", ip),
            style="danger",
            use_custom_emoji=use_custom_emoji,
        ),
    ]

    blocks.append(InputRichBlockButtons(align="center", buttons=row1_btns))
    blocks.append(InputRichBlockButtons(align="center", buttons=row2_btns))
    blocks.append(
        build_rich_nav_row(
            refresh_cb=cb_fn("r_cl", ip),
            refresh_text=_("router", "btn_refresh_short"),
            back_cb=back_cb,
            back_text=_("router", "btn_back_clients_short"),
            include_menu=True,
            menu_style="primary",
        )
    )

    if InputRichBlockFooter is not None:
        blocks.append(
            InputRichBlockFooter(
                text=_("router", "client_card_footer", count=state["total_rules"])
            )
        )

    return InputRichMessage(blocks=blocks)


def build_router_active_bans_rich_message(
    ip: str,
    full_ban: Optional[Dict[str, Any]] = None,
    port_bans: Optional[List[Dict[str, Any]]] = None,
    allowed_ports: Optional[List[Dict[str, Any]]] = None,
    *,
    is_opnsense: Optional[bool] = None,
    back_cb: Optional[str] = None,
    use_custom_emoji: Optional[bool] = None,
) -> Optional[Any]:
    """Строит Rich Dashboard активных ограничений и разрешений для клиента роутера."""
    from core.messages.keyboards import get_button_text
    from core.navigation import (
        build_rich_breadcrumbs,
        build_rich_nav_row,
        is_rich_dashboard_supported,
    )
    from core.rich import (
        InputRichBlockFooter,
        InputRichBlockParagraph,
        InputRichBlockSectionHeading,
        InputRichBlockTable,
        InputRichMessage,
        RichTextBold,
        RichTextCode,
        build_rich_custom_emoji,
        parse_to_rich_text,
    )

    if not is_rich_dashboard_supported() or InputRichBlockTable is None:
        return None

    state = _summarize_router_client_state(True, full_ban, port_bans, allowed_ports)
    opnsense_mode = (
        bool(is_opnsense)
        if is_opnsense is not None
        else ((getattr(settings, "router_type", "") or "").strip().lower() == "opnsense")
    )
    client_back = back_cb or f"r_cl:{ip}"

    blocks: List[Any] = []
    crumbs = build_rich_breadcrumbs([
        (get_button_text("nav_crumb_menu"), "main_menu"),
        (_("router", "crumb_router"), "r_list"),
        (_truncate_label(ip, 18), client_back),
        (_("router", "crumb_rules"), None),
    ])
    if crumbs is not None:
        blocks.append(crumbs)

    blocks.append(
        InputRichBlockSectionHeading(
            text=[
                build_rich_custom_emoji("lock", use_custom_emoji=use_custom_emoji),
                " ",
                RichTextBold(text=_("router", "active_bans_heading", ip=ip)),
            ],
            size=4,
        )
    )

    rows: List[List[Any]] = [
        [
            _rich_cell(RichTextBold(text=_("router", "col_rule_type")), align="left", is_header=True),
            _rich_cell(RichTextBold(text=_("router", "col_rule_target")), align="center", is_header=True),
            _rich_cell(RichTextBold(text=_("router", "col_action")), align="right", is_header=True),
        ]
    ]

    if state["full_ban"]:
        exp_lbl = _format_expire_short(state["full_ban"].get("expire_time"))
        rows.append([
            _rich_cell(RichTextBold(text=_("router", "rule_type_full_ban")), align="left"),
            _rich_cell([RichTextCode(text=ip), f" · {exp_lbl}"], align="center"),
            _rich_cell(_inline_link_cell(_("router", "btn_remove_inline"), f"r_unban_all:{ip}", use_custom_emoji=use_custom_emoji), align="right"),
        ])

    for pb in state["port_bans"]:
        p = pb.get("port")
        proto = pb.get("protocol")
        exp_lbl = _format_expire_short(pb.get("expire_time"))
        rows.append([
            _rich_cell(RichTextBold(text=_("router", "rule_type_port_ban")), align="left"),
            _rich_cell([RichTextCode(text=f"{p}/{proto}"), f" · {exp_lbl}"], align="center"),
            _rich_cell(_inline_link_cell(_("router", "btn_remove_inline"), f"r_unban_port:{ip}:{p}:{proto}", use_custom_emoji=use_custom_emoji), align="right"),
        ])

    allow_title = _("router", "rule_type_allow_ips") if opnsense_mode else _("router", "rule_type_allow_port")
    for ap in state["allowed_ports"]:
        p = ap.get("port")
        proto = ap.get("protocol")
        target_str = get_router_text("allowed_ports_all") if (str(p) == "0" or proto == "all") else f"{p}/{proto}"
        reason = _truncate_label(str(ap.get("reason") or _("router", "reason_manual")), 18)
        rows.append([
            _rich_cell(RichTextBold(text=allow_title), align="left"),
            _rich_cell([RichTextCode(text=target_str), f" · {reason}"], align="center"),
            _rich_cell(_inline_link_cell(_("router", "btn_remove_inline"), f"r_disallow_port:{ip}:{p}:{proto}", use_custom_emoji=use_custom_emoji), align="right"),
        ])

    if len(rows) > 1:
        blocks.append(_build_compact_table(rows, is_striped=True))
    else:
        blocks.append(
            InputRichBlockParagraph(
                text=parse_to_rich_text(_("router", "active_bans_empty"))
            )
        )

    blocks.append(
        build_rich_nav_row(
            refresh_cb=f"r_bans:{ip}",
            refresh_text=_("router", "btn_refresh_short"),
            back_cb=client_back,
            back_text=_("router", "btn_back_client_short"),
            include_menu=True,
            menu_style="primary",
        )
    )

    if InputRichBlockFooter is not None:
        blocks.append(InputRichBlockFooter(text=_("router", "rules_footer", count=state["total_rules"])))

    return InputRichMessage(blocks=blocks)
