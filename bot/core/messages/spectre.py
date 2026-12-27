# bot/core/messages/spectre.py
"""Шаблоны сообщений для Spectre VPN панели (входы, 2FA, сессии, новые IP) на GFM Markdown с поддержкой i18n."""

import html
import datetime
import time
from typing import Any, Dict, List, Optional
from core.messages.i18n import _, get_all_locale_values
from core.sys_utils import format_bytes, get_load_emoji, make_sleek_bar, parse_geoip_parts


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

def _format_uptime(uptime: Any) -> str:
    """Форматирует аптайм (секунды) в локализованную строку."""
    total_sec = max(0, int(uptime or 0))
    days = total_sec // 86400
    hours = (total_sec % 86400) // 3600
    minutes = (total_sec % 3600) // 60
    return _("spectre", "uptime_format", days=days, hours=hours, minutes=minutes)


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


def _build_status_details_block(
    server_info: Optional[Dict[str, Any]],
    panel_url: Optional[str],
    *,
    use_custom_emoji: Optional[bool] = None,
) -> Optional[Any]:
    """Формирует сворачиваемый блок подробностей о ядрах VPN, диске, BBR и эндпоинте панели."""
    from core.rich import (
        CopyTextButton,
        InputRichBlockDetails,
        InputRichBlockTable,
        RichMessageButton,
        RichTextBold,
        RichTextButton,
        RichTextCode,
        build_rich_custom_emoji,
    )

    detail_rows: List[List[Any]] = []
    if isinstance(server_info, dict) and server_info:
        for key, label in (("xray", "Xray"), ("hysteria", "Hysteria 2"), ("singbox", "Sing-box")):
            core_data = server_info.get(key)
            if not isinstance(core_data, dict):
                continue
            state = str(core_data.get("state") or "stopped").lower()
            is_running = state == "running"
            dot = build_rich_custom_emoji("green" if is_running else "red", use_custom_emoji=use_custom_emoji)
            state_txt = _("spectre", "status_core_running" if is_running else "status_core_stopped")
            version = str(core_data.get("version") or "").strip()
            ver_suffix = f" ({version})" if version and version.lower() not in ("unknown", "неизвестно") else ""
            detail_rows.append([
                _rich_cell(RichTextBold(text=label)),
                _rich_cell([dot, f" {state_txt}{ver_suffix}"]),
            ])

        disk = server_info.get("disk")
        if isinstance(disk, dict) and (disk.get("total") or 0) > 0:
            disk_curr = float(disk.get("current", 0)) / (1024**3)
            disk_tot = float(disk.get("total", 0)) / (1024**3)
            disk_pct = float(disk.get("percent", 0.0) or ((disk_curr / disk_tot) * 100.0 if disk_tot else 0.0))
            detail_rows.append([
                _rich_cell(["💾 ", RichTextBold(text=_("spectre", "status_row_disk"))]),
                _rich_cell([f"{get_load_emoji(disk_pct)} ", RichTextCode(text=f"{disk_pct:.1f}%"), f"   {disk_curr:.2f} / {disk_tot:.2f} GB"]),
            ])

        bbr = server_info.get("bbr")
        if isinstance(bbr, dict):
            enabled = bool(bbr.get("enabled", False))
            bbr_icon = build_rich_custom_emoji("check" if enabled else "info", use_custom_emoji=use_custom_emoji)
            bbr_txt = _("spectre", "status_bbr_on" if enabled else "status_bbr_off")
            detail_rows.append([
                _rich_cell(RichTextBold(text=_("spectre", "status_row_bbr"))),
                _rich_cell([bbr_icon, f" {bbr_txt}"]),
            ])

    if panel_url:
        ep_nodes: List[Any] = [RichTextCode(text=panel_url)]
        if CopyTextButton is not None and RichMessageButton is not None and RichTextButton is not None:
            ep_nodes.extend([
                "  ",
                RichTextButton(
                    button=RichMessageButton(
                        text=_("spectre", "status_copy_btn"),
                        style="link",
                        copy_text=CopyTextButton(text=str(panel_url)),
                    )
                ),
            ])
        detail_rows.append([
            _rich_cell(RichTextBold(text=_("spectre", "status_row_endpoint"))),
            _rich_cell(ep_nodes),
        ])

    if not detail_rows or InputRichBlockDetails is None:
        return None

    tbl_kwargs: Dict[str, Any] = {"is_bordered": True, "cells": detail_rows}
    if "is_compact" in getattr(InputRichBlockTable, "model_fields", {}):
        tbl_kwargs["is_compact"] = True

    gear_icon = build_rich_custom_emoji("gear", use_custom_emoji=use_custom_emoji)
    return InputRichBlockDetails(
        summary=[gear_icon, " ", RichTextBold(text=_("spectre", "status_details_summary"))],
        is_open=False,
        blocks=[InputRichBlockTable(**tbl_kwargs)],
    )


def get_panel_status_message(
    panel_name,
    cpu,
    mem_curr,
    mem_tot,
    mem_pct,
    uptime,
    total_inbounds,
    total_clients,
    active_clients,
    online_clients,
    blocked_clients,
    *,
    swap_curr: float = 0.0,
    swap_tot: float = 0.0,
    swap_pct: float = 0.0,
    net_down: Optional[float] = None,
    net_up: Optional[float] = None,
):
    cpu_val = float(cpu or 0.0)
    mem_pct_val = float(mem_pct or 0.0)
    cpu_dot = get_load_emoji(cpu_val)
    mem_dot = get_load_emoji(mem_pct_val)
    cpu_bar = make_sleek_bar(cpu_val)
    uptime_str = _format_uptime(uptime)

    extra_lines: List[str] = []
    if swap_tot > 0 or swap_curr > 0:
        swap_pct_val = float(swap_pct or ((swap_curr / swap_tot) * 100.0 if swap_tot else 0.0))
        extra_lines.append(
            f'  <tr>\n'
            f'    <td align="left"><b>💽 {html.escape(_("spectre", "status_row_swap"))}</b></td>\n'
            f'    <td align="left">{get_load_emoji(swap_pct_val)} <code>{swap_pct_val:.1f}%</code>  {swap_curr:.2f} / {swap_tot:.2f} GB</td>\n'
            f'  </tr>'
        )
    if net_down is not None and net_up is not None:
        extra_lines.append(
            f'  <tr>\n'
            f'    <td align="left"><b>🌐 {html.escape(_("spectre", "status_row_net"))}</b></td>\n'
            f'    <td align="left">↓ <code>{html.escape(format_bytes(net_down))}</code> · ↑ <code>{html.escape(format_bytes(net_up))}</code></td>\n'
            f'  </tr>'
        )
    extra_rows = ("\n".join(extra_lines) + "\n") if extra_lines else ""

    return _(
        "spectre", "panel_status_message",
        panel_name=html.escape(str(panel_name)),
        cpu_dot=cpu_dot, cpu_bar=cpu_bar, cpu=cpu_val,
        mem_dot=mem_dot, mem_pct=mem_pct_val, mem_curr=float(mem_curr or 0.0), mem_tot=float(mem_tot or 0.0),
        extra_rows=extra_rows,
        uptime_str=uptime_str, total_inbounds=total_inbounds,
        total_clients=total_clients, active_clients=active_clients,
        online_clients=online_clients, blocked_clients=blocked_clients,
    )


def build_panel_status_fallback_keyboard(
    panel_key: str,
    *,
    total_clients: int = 0,
    webapp_url: Optional[str] = None,
):
    """Формирует компактную fallback-клавиатуру для карточки статуса панели."""
    from aiogram.types import InlineKeyboardMarkup, WebAppInfo
    from core.rich import build_inline_button

    row1 = [
        build_inline_button(_("spectre", "status_btn_refresh"), callback_data=f"spectre_status_refresh:{panel_key}", emoji_key="refresh", style="primary"),
        build_inline_button(_("spectre", "status_btn_clients", count=total_clients), callback_data=f"spectre_clients:{panel_key}:0", emoji_key="green"),
    ]
    row2 = [
        build_inline_button(_("spectre", "status_btn_top"), callback_data=f"spectre_top:{panel_key}:today", emoji_key="chart"),
        build_inline_button(_("spectre", "status_btn_audit"), callback_data=f"spectre_audit:{panel_key}", emoji_key="info"),
        build_inline_button(_("spectre", "status_btn_backup"), callback_data=f"spectre_backup:{panel_key}", emoji_key="shield"),
    ]
    rows: List[List[Any]] = [row1, row2]
    if webapp_url and webapp_url.startswith("https://"):
        rows.append([build_inline_button(_("spectre", "status_btn_webapp"), web_app=WebAppInfo(url=webapp_url), style="success")])
    rows.append([
        build_inline_button(_("spectre", "status_btn_panel_back"), callback_data=f"spectre_menu:{panel_key}"),
        build_inline_button(_("spectre", "status_btn_main_menu"), callback_data="main_menu", style="primary"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_panel_status_rich_message(
    panel_key: str,
    panel_name: str,
    cpu: float,
    mem_curr: float,
    mem_tot: float,
    mem_pct: float,
    uptime: Any,
    total_inbounds: int,
    total_clients: int,
    active_clients: int,
    online_clients: int,
    blocked_clients: int,
    *,
    swap_curr: float = 0.0,
    swap_tot: float = 0.0,
    swap_pct: float = 0.0,
    net_down: float = 0.0,
    net_up: float = 0.0,
    server_info: Optional[Dict[str, Any]] = None,
    panel_url: Optional[str] = None,
    webapp_url: Optional[str] = None,
    updated_ts: Optional[int] = None,
    use_custom_emoji: Optional[bool] = None,
) -> Optional[Any]:
    """Строит Rich-карточку Server Status панели Sentinel Panel (Вариант A)."""
    from core.messages.keyboards import get_button_text
    from core.navigation import build_rich_breadcrumbs, is_rich_dashboard_supported
    from core.rich import (
        InputRichBlockButtons,
        InputRichBlockFooter,
        InputRichBlockSectionHeading,
        InputRichBlockTable,
        InputRichMessage,
        RichMessageButton,
        RichTextBold,
        RichTextButton,
        RichTextCode,
        RichTextDateTime,
        build_rich_button,
        build_rich_custom_emoji,
    )

    if not is_rich_dashboard_supported() or InputRichBlockTable is None:
        return None

    from aiogram.types import WebAppInfo

    now_ts = int(updated_ts if updated_ts is not None else time.time())
    cpu_val = float(cpu or 0.0)
    mem_pct_val = float(mem_pct or 0.0)
    swap_pct_val = float(swap_pct or ((swap_curr / swap_tot) * 100.0 if swap_tot else 0.0))

    header_nodes: List[Any] = [
        build_rich_custom_emoji("green", use_custom_emoji=use_custom_emoji),
        " ",
        RichTextBold(text=_("spectre", "status_online_badge")),
        f"  ·  {_('spectre', 'status_updated_label')} ",
    ]
    if RichTextDateTime is not None:
        header_nodes.append(
            RichTextDateTime(text=_("spectre", "status_just_now"), unix_time=now_ts, date_time_format="t")
        )
    else:
        header_nodes.append(datetime.datetime.fromtimestamp(now_ts).strftime("%H:%M"))

    swap_nodes: List[Any]
    if swap_tot > 0:
        swap_nodes = [
            f"{get_load_emoji(swap_pct_val)} ",
            RichTextCode(text=f"{swap_pct_val:.1f}%"),
            f"   {swap_curr:.2f} / {swap_tot:.2f} GB",
        ]
    else:
        swap_nodes = ["⚪ ", RichTextCode(text=_("spectre", "status_swap_off"))]

    client_nodes: List[Any] = [
        RichTextBold(text=str(total_clients)),
        f" {_('spectre', 'status_clients_word_total')} · 🟢 ",
        RichTextBold(text=str(active_clients)),
        f" {_('spectre', 'status_clients_word_active')} · ⚡ ",
        RichTextBold(text=str(online_clients)),
        f" {_('spectre', 'status_clients_word_online')} · 🔴 ",
        RichTextBold(text=str(blocked_clients)),
        f" {_('spectre', 'status_clients_word_blocked')}  ",
        RichTextButton(
            button=build_rich_button(
                _("spectre", "status_open_clients_inline"),
                callback_data=f"spectre_clients:{panel_key}:0",
                style="link",
                use_custom_emoji=use_custom_emoji,
            )
        ),
    ]

    table_rows = [
        [_rich_cell(header_nodes, align="left", is_header=True, colspan=2)],
        [
            _rich_cell([build_rich_custom_emoji("bolt", use_custom_emoji=use_custom_emoji), " ", RichTextBold(text="CPU")]),
            _rich_cell([f"{get_load_emoji(cpu_val)} ", RichTextCode(text=f"{cpu_val:.1f}%"), f"   {make_sleek_bar(cpu_val)}"]),
        ],
        [
            _rich_cell([build_rich_custom_emoji("server", use_custom_emoji=use_custom_emoji), " ", RichTextBold(text="RAM")]),
            _rich_cell([f"{get_load_emoji(mem_pct_val)} ", RichTextCode(text=f"{mem_pct_val:.1f}%"), f"   {float(mem_curr or 0.0):.2f} / {float(mem_tot or 0.0):.2f} GB"]),
        ],
        [
            _rich_cell(["💽 ", RichTextBold(text=_("spectre", "status_row_swap"))]),
            _rich_cell(swap_nodes),
        ],
        [
            _rich_cell(["🌐 ", RichTextBold(text=_("spectre", "status_row_net"))]),
            _rich_cell(["↓ ", RichTextCode(text=format_bytes(net_down)), "  ·  ↑ ", RichTextCode(text=format_bytes(net_up))]),
        ],
        [
            _rich_cell(["⏱ ", RichTextBold(text="Uptime")]),
            _rich_cell([RichTextCode(text=_format_uptime(uptime))]),
        ],
        [
            _rich_cell([build_rich_custom_emoji("link", use_custom_emoji=use_custom_emoji), " ", RichTextBold(text=_("spectre", "status_row_inbounds"))]),
            _rich_cell([RichTextBold(text=str(total_inbounds)), f" {_('spectre', 'status_inbounds_suffix')}"]),
        ],
        [
            _rich_cell(["👥 ", RichTextBold(text=_("spectre", "status_row_clients"))]),
            _rich_cell(client_nodes),
        ],
    ]

    blocks: List[Any] = []
    crumbs = build_rich_breadcrumbs([
        (get_button_text("nav_crumb_menu"), "main_menu"),
        (_("spectre", "status_panels_crumb"), "spectre_list"),
        (str(panel_name), f"spectre_menu:{panel_key}"),
        (_("spectre", "status_crumb"), None),
    ])
    if crumbs is not None:
        blocks.append(crumbs)

    blocks.append(
        InputRichBlockSectionHeading(
            text=[
                build_rich_custom_emoji("chart", use_custom_emoji=use_custom_emoji),
                " ",
                RichTextBold(text=f"Server Status · {panel_name}"),
            ],
            size=4,
        )
    )

    tbl_kwargs: Dict[str, Any] = {"is_bordered": True, "is_striped": True, "cells": table_rows}
    if "is_compact" in getattr(InputRichBlockTable, "model_fields", {}):
        tbl_kwargs["is_compact"] = True
    blocks.append(InputRichBlockTable(**tbl_kwargs))

    details_block = _build_status_details_block(server_info, panel_url, use_custom_emoji=use_custom_emoji)
    if details_block is not None:
        blocks.append(details_block)

    row1_btns = [
        build_rich_button(
            _("spectre", "status_btn_refresh"),
            callback_data=f"spectre_status_refresh:{panel_key}",
            emoji_key="refresh",
            style="primary",
            use_custom_emoji=use_custom_emoji,
        ),
        build_rich_button(
            _("spectre", "status_btn_clients", count=total_clients),
            callback_data=f"spectre_clients:{panel_key}:0",
            emoji_key="green",
            use_custom_emoji=use_custom_emoji,
        ),
        build_rich_button(
            _("spectre", "status_btn_top"),
            callback_data=f"spectre_top:{panel_key}:today",
            emoji_key="chart",
            use_custom_emoji=use_custom_emoji,
        ),
    ]

    row2_btns: List[Any] = []
    if webapp_url and webapp_url.startswith("https://"):
        row2_btns.append(
            RichMessageButton(
                text=_("spectre", "status_btn_webapp"),
                web_app=WebAppInfo(url=webapp_url),
                style="success",
            )
        )
    row2_btns.extend([
        build_rich_button(
            _("spectre", "status_btn_audit"),
            callback_data=f"spectre_audit:{panel_key}",
            emoji_key="info",
            use_custom_emoji=use_custom_emoji,
        ),
        build_rich_button(
            _("spectre", "status_btn_backup"),
            callback_data=f"spectre_backup:{panel_key}",
            emoji_key="shield",
            use_custom_emoji=use_custom_emoji,
        ),
    ])

    row3_btns = [
        RichMessageButton(text=_("spectre", "status_btn_panel_back"), callback_data=f"spectre_menu:{panel_key}"),
        RichMessageButton(text=_("spectre", "status_btn_main_menu"), callback_data="main_menu", style="primary"),
    ]

    blocks.append(InputRichBlockButtons(align="center", buttons=row1_btns))
    blocks.append(InputRichBlockButtons(align="center", buttons=row2_btns))
    blocks.append(InputRichBlockButtons(align="center", buttons=row3_btns))

    if InputRichBlockFooter is not None:
        blocks.append(InputRichBlockFooter(text=_("spectre", "status_footer")))

    return InputRichMessage(blocks=blocks)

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

