# bot/core/messages/ansible.py
"""
Шаблоны сообщений и карточек для модуля Ansible с поддержкой i18n.
"""

import html
from typing import Any, Dict, List, Optional, Sequence, Tuple
from core.messages.i18n import _


def get_ansible_text(key: str, **kwargs) -> str:
    """Возвращает локализованную строку или подпись кнопки из namespace `ansible`."""
    return _("ansible", key, **kwargs)


def get_ansible_invalid_param_text(err: Any) -> str:
    """Возвращает сообщение о недопустимом параметре запуска Ansible."""
    return _("ansible", "exec_invalid_param", err=html.escape(str(err)))


def get_ansible_invalid_host_text(err: Any) -> str:
    """Возвращает сообщение о недопустимом имени хоста."""
    return _("ansible", "exec_invalid_host", err=html.escape(str(err)))


def get_ansible_setup_status_text(
    host_results: List[Tuple[Any, bool]],
    lxc_results: List[Tuple[Any, bool]],
    vps_results: List[Tuple[Any, bool]],
    multi_pve: bool,
    fallback_pve_ip: str,
) -> str:
    """Формирует сводный блок статуса готовности хостов, LXC и VPS для меню настройки Ansible."""
    status_text = ""

    if host_results:
        status_text += _("ansible", "setup_hosts_multi_header" if multi_pve else "setup_hosts_single_header")
        for pve_client, h_ok in host_results:
            pve_ip = (pve_client.host or "127.0.0.1").split(":")[0]
            host_emoji = "🟢" if h_ok else "🔴"
            h_name = html.escape(pve_client.display_name if multi_pve else "proxmox")
            status_text += f"{host_emoji} {h_name} ({html.escape(pve_ip)})\n"
        status_text += "\n"
    else:
        status_text += _("ansible", "setup_hosts_single_header")
        status_text += f"🔴 proxmox ({html.escape(fallback_pve_ip)})\n\n"

    if lxc_results:
        status_text += _("ansible", "setup_lxc_header")
        for l_host, is_ok in lxc_results:
            emoji = "🟢" if is_ok else "🔴"
            host_tag = f"[{html.escape(str(l_host.get('host_label') or l_host.get('host_id')))}] " if multi_pve else ""
            status_text += f"{emoji} {host_tag}LXC {html.escape(str(l_host['vmid']))} ({html.escape(str(l_host.get('name') or ''))})\n"
        status_text += "\n"
    else:
        status_text += _("ansible", "setup_lxc_empty")

    if vps_results:
        status_text += _("ansible", "setup_vps_header")
        for v_host, is_ok in vps_results:
            emoji = "🟢" if is_ok else "🔴"
            label = html.escape(str(v_host.get("label") or "VPS"))
            status_text += f"{emoji} {label} ({html.escape(str(v_host.get('ip') or ''))})\n"
        status_text += "\n"
    else:
        status_text += _("ansible", "setup_vps_empty")

    return status_text


def _get_ansible_exec_status(returncode: int) -> str:
    if returncode == 0:
        return _("ansible", "exec_status_success")
    return _("ansible", "exec_status_failed", code=returncode)


def get_ansible_rich_report_heading_text(filename: str) -> str:
    """Возвращает заголовок Rich-отчёта выполнения плейбука Ansible."""
    return _("ansible", "rich_report_heading", filename=html.escape(filename or ""))


def get_ansible_rich_report_summary_text(target_text: str, returncode: int) -> str:
    """Возвращает строку сводки (цель и статус) для Rich-отчёта выполнения плейбука."""
    return _("ansible", "rich_report_target_line", target_text=target_text, status=_get_ansible_exec_status(returncode))


def _get_ansible_reboot_notice(reboot_hosts: List[str]) -> str:
    if not reboot_hosts:
        return ""
    hosts_str = "\n".join(f"• {html.escape(h)}" for h in reboot_hosts)
    return _("ansible", "exec_reboot_required", hosts=hosts_str)


def get_ansible_exec_caption_text(
    filename: str,
    target_text: str,
    returncode: int,
    reboot_hosts: List[str],
) -> str:
    """Формирует подпись документа с полным логом выполнения плейбука."""
    status = _get_ansible_exec_status(returncode)
    caption = _(
        "ansible",
        "exec_full_log_caption",
        filename=html.escape(filename or ""),
        target_text=html.escape(target_text),
        status=status,
    )
    return caption + _get_ansible_reboot_notice(reboot_hosts)


def get_ansible_exec_report_text(
    filename: str,
    target_text: str,
    returncode: int,
    full_log_escaped: str,
    reboot_hosts: List[str],
) -> str:
    """Формирует текстовый отчёт выполнения плейбука Ansible."""
    status = _get_ansible_exec_status(returncode)
    text = _(
        "ansible",
        "exec_report_text",
        filename=html.escape(filename or ""),
        target_text=html.escape(target_text),
        status=status,
        log=full_log_escaped,
    )
    return text + _get_ansible_reboot_notice(reboot_hosts)


def get_ansible_exec_system_error_text(err: Any) -> str:
    """Возвращает сообщение о системной ошибке инициализации Ansible."""
    return _("ansible", "exec_system_error", err=html.escape(str(err)))


def get_ansible_missing_dir_text(playbooks_dir: str) -> str:
    return _("ansible", "missing_dir", playbooks_dir=html.escape(playbooks_dir))


def get_ansible_playbooks_menu_text() -> str:
    return _("ansible", "playbooks_menu")


def get_ansible_selected_targets_summary_text(
    selected_hosts: Optional[Sequence[str]] = None,
    max_preview: int = 8,
) -> str:
    """Возвращает HTML-строку сводки по выбранным целям запуска плейбука."""
    if not selected_hosts:
        return _("ansible", "ask_host_selected_none")
    items = [selected_hosts] if isinstance(selected_hosts, str) else [str(h) for h in selected_hosts if h]
    if not items:
        return _("ansible", "ask_host_selected_none")
    shown = [f"<code>{html.escape(h)}</code>" for h in items[:max_preview]]
    targets_html = ", ".join(shown)
    if len(items) > max_preview:
        targets_html += f" <i>(+{len(items) - max_preview})</i>"
    return _("ansible", "ask_host_selected_list", count=len(items), targets=targets_html)


def get_ansible_host_rich_heading_text(filename: str) -> str:
    """Возвращает заголовок Rich-карточки выбора серверов для запуска плейбука."""
    return _("ansible", "rich_ask_host_heading", filename=html.escape(filename or ""))


def get_ansible_ask_host_text(
    filename: str,
    selected_hosts: Optional[Sequence[str]] = None,
) -> str:
    base = _("ansible", "ask_host", filename=html.escape(filename))
    if selected_hosts is None:
        return base
    return f"{base}\n\n{get_ansible_selected_targets_summary_text(selected_hosts)}"


def get_ansible_setup_loading_text() -> str:
    return _("ansible", "setup_loading")


def get_ansible_setup_menu_text(status_text: str) -> str:
    return _("ansible", "setup_menu", status_text=status_text)


def get_ansible_setup_host_start_text() -> str:
    return _("ansible", "setup_host_start")


def get_ansible_setup_lxc_start_text() -> str:
    return _("ansible", "setup_lxc_start")


def get_ansible_setup_vps_start_text() -> str:
    return _("ansible", "setup_vps_start")


def get_ansible_setup_success_text(target_name: str) -> str:
    return _("ansible", "setup_success", target_name=html.escape(target_name))


def get_ansible_setup_failed_text(target_name: str, error_msg: str) -> str:
    return _("ansible", "setup_failed", target_name=html.escape(target_name), error_msg=html.escape(str(error_msg)))


def get_ansible_target_text(limit_host: str = None) -> str:
    if limit_host:
        return _("ansible", "target_host", host=html.escape(limit_host))
    return _("ansible", "target_all_hosts")


def get_ansible_run_start_text(filename: str, target_text: str) -> str:
    return _("ansible", "run_start", filename=html.escape(filename), target_text=target_text)


def get_ansible_run_success_text(filename: str, target_text: str) -> str:
    return _("ansible", "run_success", filename=html.escape(filename), target_text=target_text)


def get_ansible_run_failed_text(filename: str, target_text: str, error_msg: str) -> str:
    return _("ansible", "run_failed", filename=html.escape(filename), target_text=target_text, error_msg=html.escape(str(error_msg)))


def get_ansible_reboot_start_text(host_name: str) -> str:
    return _("ansible", "reboot_start", host_name=html.escape(host_name))


def get_ansible_reboot_success_text(host_name: str) -> str:
    return _("ansible", "reboot_success", host_name=html.escape(host_name))


def get_ansible_reboot_failed_text(host_name: str, error_msg: str) -> str:
    return _("ansible", "reboot_failed", host_name=html.escape(host_name), error_msg=html.escape(str(error_msg)))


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


def _format_playbook_details_cell(pb: Dict[str, Any]) -> Any:
    """Форматирует ячейку описания и целевых хостов плейбука."""
    from core.rich import RichTextCode

    play_name = str(pb.get("play_name") or "").strip()
    hosts_expr = str(pb.get("hosts_expr") or "").strip()
    tasks_count = int(pb.get("tasks_count") or 0)

    if len(play_name) > 26:
        play_name = f"{play_name[:23]}…"
    if len(hosts_expr) > 20:
        hosts_expr = f"{hosts_expr[:17]}…"

    if play_name and hosts_expr:
        return [play_name, " · ", RichTextCode(text=hosts_expr)]
    if play_name:
        return play_name
    if hosts_expr:
        return [RichTextCode(text=hosts_expr)]
    if tasks_count > 0:
        return _("ansible", "playbook_tasks_count", count=tasks_count)
    return "YAML"


def build_ansible_main_rich_message(
    playbooks: Sequence[Dict[str, Any]],
    *,
    dir_exists: bool = True,
    playbooks_dir: str = "",
    hosts_count: int = 0,
    groups_count: int = 0,
    page: int = 0,
    page_size: int = 8,
    use_custom_emoji: Optional[bool] = None,
) -> Optional[Any]:
    """Строит Rich Dashboard главного меню Ansible Playbooks с таблицей плейбуков и сводкой инвентаря."""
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
        RichTextButton,
        RichTextCode,
        build_rich_button,
        build_rich_custom_emoji,
        parse_to_rich_text,
    )

    if not is_rich_dashboard_supported() or InputRichBlockTable is None:
        return None

    blocks: List[Any] = []
    crumbs = build_rich_breadcrumbs([
        (get_button_text("nav_crumb_menu"), "main_menu"),
        (_("ansible", "crumb_ansible"), None),
    ])
    if crumbs is not None:
        blocks.append(crumbs)

    blocks.append(
        InputRichBlockSectionHeading(
            text=[
                build_rich_custom_emoji("gear", use_custom_emoji=use_custom_emoji),
                " ",
                RichTextBold(text=_("ansible", "main_heading")),
            ],
            size=4,
        )
    )

    pb_list = list(playbooks or [])
    cur_page = 0
    total_pages = 1

    if dir_exists:
        inv_summary = (
            _("ansible", "inventory_summary_counts", hosts=hosts_count, groups=groups_count)
            if (hosts_count > 0 or groups_count > 0)
            else _("ansible", "inventory_summary_empty")
        )
        setup_inline = RichTextButton(
            button=build_rich_button(
                _("ansible", "setup_inline_btn"),
                callback_data="ansible_setup_env",
                style="link",
                use_custom_emoji=use_custom_emoji,
            )
        )
        blocks.append(
            _build_compact_table(
                [[
                    _rich_cell(["📋 ", RichTextBold(text=_("ansible", "inventory_row_title"))], align="left"),
                    _rich_cell(inv_summary, align="center"),
                    _rich_cell(setup_inline, align="right"),
                ]],
                is_striped=False,
            )
        )

    if not dir_exists:
        blocks.append(
            InputRichBlockParagraph(
                text=parse_to_rich_text(get_ansible_missing_dir_text(playbooks_dir or ""))
            )
        )
    elif not pb_list:
        blocks.append(
            InputRichBlockParagraph(
                text=parse_to_rich_text(_("ansible", "playbooks_empty", playbooks_dir=html.escape(playbooks_dir or "")))
            )
        )
    else:
        page_pbs, cur_page, total_pages = _paginate_slice(pb_list, page, page_size)
        rows: List[List[Any]] = [
            [
                _rich_cell(RichTextBold(text=_("ansible", "col_playbook")), align="left", is_header=True),
                _rich_cell(RichTextBold(text=_("ansible", "col_details")), align="center", is_header=True),
                _rich_cell(RichTextBold(text=_("ansible", "col_action")), align="right", is_header=True),
            ]
        ]
        for pb in page_pbs:
            raw_fname = str(pb.get("filename") or "").strip()
            short_fname = raw_fname if len(raw_fname) <= 28 else f"{raw_fname[:25]}…"
            cb_run = str(pb.get("callback_data") or "")
            action_cell: Any = (
                RichTextButton(
                    button=build_rich_button(
                        _("ansible", "btn_open_playbook_inline"),
                        callback_data=cb_run,
                        style="link",
                        use_custom_emoji=use_custom_emoji,
                    )
                )
                if cb_run and len(cb_run.encode("utf-8")) <= 64
                else "—"
            )
            rows.append([
                _rich_cell(["📜 ", RichTextCode(text=short_fname)], align="left"),
                _rich_cell(_format_playbook_details_cell(pb), align="center"),
                _rich_cell(action_cell, align="right"),
            ])
        blocks.append(_build_compact_table(rows, is_striped=True))

    if total_pages > 1:
        blocks.append(
            build_rich_pagination_block(
                cur_page,
                total_pages,
                lambda p: f"ansible_pb_page:{p}",
                page_label=f"{cur_page + 1} / {total_pages}",
                prev_label=get_button_text("nav_btn_back_short"),
                next_label=get_button_text("nav_btn_forward_short"),
            )
        )

    blocks.append(
        InputRichBlockButtons(
            align="center",
            buttons=[
                build_rich_button(
                    _("ansible", "btn_setup_env_clean"),
                    callback_data="ansible_setup_env",
                    emoji_key="lock",
                    use_custom_emoji=use_custom_emoji,
                ),
            ],
        )
    )
    blocks.append(
        build_rich_nav_row(
            refresh_cb=f"ansible_pb_page:{cur_page}" if total_pages > 1 else "ansible_main",
            refresh_text=_("ansible", "btn_refresh_short"),
            include_menu=True,
            menu_style="primary",
        )
    )
    if InputRichBlockFooter is not None:
        blocks.append(
            InputRichBlockFooter(
                text=_(
                    "ansible",
                    "main_footer",
                    playbooks=len(pb_list),
                    hosts=hosts_count,
                    groups=groups_count,
                )
            )
        )

    return InputRichMessage(blocks=blocks)


def build_ansible_setup_rich_message(
    host_results: List[Tuple[Any, bool]],
    lxc_results: List[Tuple[Any, bool]],
    vps_results: List[Tuple[Any, bool]],
    multi_pve: bool,
    fallback_pve_ip: str,
    *,
    use_custom_emoji: Optional[bool] = None,
) -> Optional[Any]:
    """Строит Rich Dashboard настройки SSH/sudo окружения Ansible с таблицей готовности узлов."""
    from core.messages.keyboards import get_button_text
    from core.navigation import build_rich_breadcrumbs, build_rich_nav_row, is_rich_dashboard_supported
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

    blocks: List[Any] = []
    crumbs = build_rich_breadcrumbs([
        (get_button_text("nav_crumb_menu"), "main_menu"),
        (_("ansible", "crumb_ansible"), "ansible_main"),
        (_("ansible", "crumb_setup"), None),
    ])
    if crumbs is not None:
        blocks.append(crumbs)

    blocks.append(
        InputRichBlockSectionHeading(
            text=[
                build_rich_custom_emoji("lock", use_custom_emoji=use_custom_emoji),
                " ",
                RichTextBold(text=_("ansible", "setup_heading")),
            ],
            size=4,
        )
    )
    blocks.append(
        InputRichBlockParagraph(
            text=parse_to_rich_text(_("ansible", "setup_rich_intro"))
        )
    )

    rows: List[List[Any]] = [
        [
            _rich_cell(RichTextBold(text=_("ansible", "col_node")), align="left", is_header=True),
            _rich_cell(RichTextBold(text=_("ansible", "col_target_info")), align="center", is_header=True),
            _rich_cell(RichTextBold(text=_("ansible", "col_status")), align="right", is_header=True),
        ]
    ]

    ready_count = 0
    total_count = 0

    if host_results:
        for pve_client, h_ok in host_results:
            total_count += 1
            if h_ok:
                ready_count += 1
            pve_ip = (getattr(pve_client, "host", None) or "127.0.0.1").split(":")[0]
            h_name = str(getattr(pve_client, "display_name", "proxmox") if multi_pve else "proxmox")
            rows.append([
                _rich_cell(["🖥 ", RichTextBold(text=h_name)], align="left"),
                _rich_cell(["PVE · ", RichTextCode(text=pve_ip)], align="center"),
                _rich_cell(_("ansible", "setup_status_ready" if h_ok else "setup_status_missing"), align="right"),
            ])
    else:
        total_count += 1
        rows.append([
            _rich_cell(["🖥 ", RichTextBold(text="proxmox")], align="left"),
            _rich_cell(["PVE · ", RichTextCode(text=fallback_pve_ip)], align="center"),
            _rich_cell(_("ansible", "setup_status_missing"), align="right"),
        ])

    for l_host, is_ok in lxc_results:
        total_count += 1
        if is_ok:
            ready_count += 1
        vmid = str(l_host.get("vmid") or "")
        c_name = str(l_host.get("name") or "").strip()
        if len(c_name) > 20:
            c_name = f"{c_name[:17]}…"
        host_tag = str(l_host.get("host_label") or l_host.get("host_id") or "") if multi_pve else "Proxmox"
        unit_nodes: List[Any] = ["📦 ", RichTextCode(text=f"LXC {vmid}")]
        if c_name:
            unit_nodes.append(f" · {c_name}")
        rows.append([
            _rich_cell(unit_nodes, align="left"),
            _rich_cell(host_tag, align="center"),
            _rich_cell(_("ansible", "setup_status_ready" if is_ok else "setup_status_missing"), align="right"),
        ])

    for v_host, is_ok in vps_results:
        total_count += 1
        if is_ok:
            ready_count += 1
        label = str(v_host.get("label") or "VPS")
        ip = str(v_host.get("ip") or "")
        rows.append([
            _rich_cell(["🌐 ", RichTextBold(text=label)], align="left"),
            _rich_cell(["VPS · ", RichTextCode(text=ip)] if ip else "VPS", align="center"),
            _rich_cell(_("ansible", "setup_status_ready" if is_ok else "setup_status_missing"), align="right"),
        ])

    blocks.append(_build_compact_table(rows, is_striped=True))

    blocks.append(
        InputRichBlockButtons(
            align="center",
            buttons=[
                build_rich_button(
                    _("ansible", "btn_setup_host_short"),
                    callback_data="ansible_setup_host",
                    emoji_key="server",
                    style="primary",
                    use_custom_emoji=use_custom_emoji,
                ),
                build_rich_button(
                    _("ansible", "btn_setup_lxc_short"),
                    callback_data="ansible_setup_lxc",
                    style="primary",
                    use_custom_emoji=use_custom_emoji,
                ),
                build_rich_button(
                    _("ansible", "btn_setup_vps_short"),
                    callback_data="ansible_setup_vps",
                    emoji_key="globe",
                    style="primary",
                    use_custom_emoji=use_custom_emoji,
                ),
            ],
        )
    )
    blocks.append(
        build_rich_nav_row(
            refresh_cb="ansible_setup_env",
            refresh_text=_("ansible", "btn_refresh_short"),
            back_cb="ansible_main",
            back_text=_("ansible", "btn_back_short"),
            include_menu=True,
            menu_style="primary",
        )
    )
    if InputRichBlockFooter is not None:
        blocks.append(
            InputRichBlockFooter(
                text=_("ansible", "setup_footer", ready=ready_count, total=total_count)
            )
        )

    return InputRichMessage(blocks=blocks)


