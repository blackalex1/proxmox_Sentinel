# bot/core/messages/proxmox.py
"""Шаблоны сообщений, Rich Dashboard карточек, таблиц, логов и кнопок для Proxmox VE с поддержкой i18n."""

import html
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from core.messages.i18n import _
from core.sys_utils import format_bytes, get_load_emoji, make_sleek_bar


def get_proxmox_btn_text(key: str) -> str:
    """Возвращает локализованный текст кнопки из namespace `proxmox`."""
    return _("proxmox", key)


def get_proxmox_nodes_menu_text() -> str:
    """Возвращает заголовок главного меню выбора узлов Proxmox."""
    return _("proxmox", "title")


def get_proxmox_vms_menu_text(node_name: str) -> str:
    """Возвращает заголовок списка ВМ на сервере Proxmox."""
    return _("proxmox", "vms_title", node_name=html.escape(str(node_name)))


def get_proxmox_error_text(error_key: str, err_msg: Any) -> str:
    """Возвращает локализованное сообщение об ошибке Proxmox."""
    return _("proxmox", error_key, err_msg=str(err_msg)[:120])


def get_proxmox_toast_text(key: str, **kwargs) -> str:
    """Возвращает локализованный ответ/уведомление для Proxmox callback."""
    return _("proxmox", key, **kwargs)


def _format_proxmox_uptime(uptime: Any, *, compact_days: bool = False) -> str:
    """Форматирует аптайм в секундах в локализованную строку."""
    total_sec = max(0, int(uptime or 0))
    if compact_days and total_sec >= 86400:
        days = total_sec // 86400
        hours = (total_sec % 86400) // 3600
        minutes = (total_sec % 3600) // 60
        return _("proxmox", "uptime_days_format", days=days, hours=hours, minutes=minutes)
    hours, remainder = divmod(total_sec, 3600)
    minutes, seconds = divmod(remainder, 60)
    return _("proxmox", "uptime_format", hours=hours, minutes=minutes, seconds=seconds)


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
    """Возвращает срез текущей страницы, нормализованный индекс страницы и всего страниц."""
    total_pages = max(1, (len(items) + page_size - 1) // page_size)
    cur_page = max(0, min(total_pages - 1, int(page)))
    start = cur_page * page_size
    return list(items[start:start + page_size]), cur_page, total_pages


def _extract_host_metrics(status_data: Dict[str, Any]) -> Dict[str, Any]:
    """Извлекает нормализованные метрики хоста Proxmox VE."""
    data = status_data if isinstance(status_data, dict) else {}
    cpu_data = data.get("cpuinfo") if isinstance(data.get("cpuinfo"), dict) else {}
    cpu_count = int(cpu_data.get("cpus") or 1)
    cpu_model = str(cpu_data.get("model") or "").strip()
    cpu_pct = max(0.0, float(data.get("cpu") or 0.0) * 100.0)

    mem_data = data.get("memory") if isinstance(data.get("memory"), dict) else {}
    mem_used_b = float(mem_data.get("used") or 0.0)
    mem_tot_b = float(mem_data.get("total") or 0.0)
    mem_gb = mem_used_b / (1024**3)
    maxmem_gb = (mem_tot_b / (1024**3)) if mem_tot_b > 0 else 0.0
    mem_pct = (mem_used_b / mem_tot_b) * 100.0 if mem_tot_b > 0 else 0.0

    rootfs = data.get("rootfs") if isinstance(data.get("rootfs"), dict) else {}
    disk_used_b = float(rootfs.get("used") or 0.0)
    disk_tot_b = float(rootfs.get("total") or 0.0)
    disk_gb = disk_used_b / (1024**3)
    maxdisk_gb = (disk_tot_b / (1024**3)) if disk_tot_b > 0 else 0.0
    disk_pct = (disk_used_b / disk_tot_b) * 100.0 if disk_tot_b > 0 else 0.0

    swap = data.get("swap") if isinstance(data.get("swap"), dict) else {}
    swap_used_b = float(swap.get("used") or 0.0)
    swap_tot_b = float(swap.get("total") or 0.0)
    swap_gb = swap_used_b / (1024**3)
    maxswap_gb = (swap_tot_b / (1024**3)) if swap_tot_b > 0 else 0.0
    swap_pct = (swap_used_b / swap_tot_b) * 100.0 if swap_tot_b > 0 else 0.0

    loadavg_raw = data.get("loadavg")
    loadavg = ", ".join(str(x) for x in loadavg_raw) if isinstance(loadavg_raw, (list, tuple)) and loadavg_raw else ""

    return {
        "cpu_count": cpu_count,
        "cpu_model": cpu_model,
        "cpu_pct": cpu_pct,
        "mem_gb": mem_gb,
        "maxmem_gb": maxmem_gb,
        "mem_pct": mem_pct,
        "disk_gb": disk_gb,
        "maxdisk_gb": maxdisk_gb,
        "disk_pct": disk_pct,
        "swap_gb": swap_gb,
        "maxswap_gb": maxswap_gb,
        "swap_pct": swap_pct,
        "uptime": int(data.get("uptime") or 0),
        "pve_version": str(data.get("pveversion") or "Unknown"),
        "kversion": str(data.get("kversion") or "").strip(),
        "loadavg": loadavg,
    }


def _extract_vm_metrics(status_data: Dict[str, Any]) -> Dict[str, Any]:
    """Извлекает нормализованные метрики ВМ или LXC контейнера."""
    data = status_data if isinstance(status_data, dict) else {}
    is_running = data.get("status") == "running"
    cpu_pct = max(0.0, float(data.get("cpu") or 0.0) * 100.0)

    mem_b = float(data.get("mem") or 0.0)
    maxmem_b = float(data.get("maxmem") or 0.0)
    mem_gb = mem_b / (1024**3)
    maxmem_gb = (maxmem_b / (1024**3)) if maxmem_b > 0 else 0.0
    mem_pct = (mem_b / maxmem_b) * 100.0 if maxmem_b > 0 else 0.0

    disk_b = float(data.get("disk") or 0.0)
    maxdisk_b = float(data.get("maxdisk") or 0.0)
    disk_gb = disk_b / (1024**3)
    maxdisk_gb = (maxdisk_b / (1024**3)) if maxdisk_b > 0 else 0.0
    disk_pct = (disk_b / maxdisk_b) * 100.0 if maxdisk_b > 0 else 0.0

    netin = float(data.get("netin") or 0.0)
    netout = float(data.get("netout") or 0.0)
    uptime = int(data.get("uptime") or 0) if is_running else 0

    return {
        "is_running": is_running,
        "name": str(data.get("name") or "Unknown"),
        "cpus": int(data.get("cpus") or 0),
        "cpu_pct": cpu_pct,
        "mem_gb": mem_gb,
        "maxmem_gb": maxmem_gb,
        "mem_pct": mem_pct,
        "disk_gb": disk_gb,
        "maxdisk_gb": maxdisk_gb,
        "disk_pct": disk_pct,
        "netin": netin,
        "netout": netout,
        "uptime": uptime,
    }


def _format_node_display_cells(node: Dict[str, Any]) -> Tuple[List[Any], Any]:
    """Формирует содержимое ячеек имени и статуса/нагрузки для строки таблицы серверов Proxmox."""
    from core.rich import RichTextBold, RichTextCode

    host_label = str(node.get("host_label") or "").strip()
    node_name = str(node.get("node_name") or "unknown").strip()
    host_addr = str(node.get("host_addr") or "").strip()
    multi = bool(node.get("multi"))

    show_host_prefix = bool(
        host_label
        and (
            multi
            or (host_label != "Proxmox VE" and host_label.lower() != node_name.lower())
        )
    )
    if show_host_prefix:
        name_nodes: List[Any] = ["🖥 ", RichTextBold(text=host_label), " · ", RichTextCode(text=node_name)]
    elif host_addr:
        name_nodes = ["🖥 ", RichTextBold(text=node_name), "  ", RichTextCode(text=host_addr)]
    else:
        name_nodes = ["🖥 ", RichTextBold(text=node_name)]

    if not node.get("is_online"):
        return name_nodes, _("proxmox", "node_status_offline")

    cpu_pct = node.get("cpu_pct")
    mem_gb = node.get("mem_gb")
    maxmem_gb = node.get("maxmem_gb")
    mem_pct = node.get("mem_pct")
    if cpu_pct is not None and maxmem_gb is not None and maxmem_gb > 0:
        load_pct = max(float(cpu_pct), float(mem_pct or 0.0))
        status_cell: Any = [
            f"{get_load_emoji(load_pct)} ",
            RichTextCode(text=f"CPU {float(cpu_pct):.0f}%"),
            " · ",
            RichTextCode(text=f"{float(mem_gb or 0.0):.1f}/{float(maxmem_gb):.1f} GB"),
        ]
    elif cpu_pct is not None:
        status_cell = [f"{get_load_emoji(float(cpu_pct))} ", RichTextCode(text=f"CPU {float(cpu_pct):.0f}%")]
    else:
        status_cell = _("proxmox", "node_status_online")

    return name_nodes, status_cell


def build_proxmox_nodes_rich_message(
    nodes: Sequence[Dict[str, Any]],
    *,
    page: int = 0,
    page_size: int = 10,
    use_custom_emoji: Optional[bool] = None,
) -> Optional[Any]:
    """Строит Rich Dashboard выбора серверов Proxmox VE в виде интерактивной таблицы."""
    from core.messages.keyboards import get_button_text
    from core.navigation import (
        build_rich_breadcrumbs,
        build_rich_nav_row,
        build_rich_pagination_block,
        is_rich_dashboard_supported,
    )
    from core.rich import (
        InputRichBlockFooter,
        InputRichBlockParagraph,
        InputRichBlockSectionHeading,
        InputRichBlockTable,
        InputRichMessage,
        RichTextBold,
        RichTextButton,
        build_rich_button,
        build_rich_custom_emoji,
    )

    if not is_rich_dashboard_supported() or InputRichBlockTable is None:
        return None

    blocks: List[Any] = []
    crumbs = build_rich_breadcrumbs([
        (get_button_text("nav_crumb_menu"), "main_menu"),
        (_("proxmox", "crumb_proxmox"), None),
    ])
    if crumbs is not None:
        blocks.append(crumbs)

    blocks.append(
        InputRichBlockSectionHeading(
            text=[
                build_rich_custom_emoji("server", use_custom_emoji=use_custom_emoji),
                " ",
                RichTextBold(text=_("proxmox", "nodes_heading")),
            ],
            size=4,
        )
    )

    node_list = list(nodes or [])
    online_count = sum(1 for n in node_list if n.get("is_online"))
    cur_page = 0
    total_pages = 1

    if not node_list:
        blocks.append(InputRichBlockParagraph(text=_("proxmox", "nodes_empty")))
    else:
        page_nodes, cur_page, total_pages = _paginate_slice(node_list, page, page_size)
        rows: List[List[Any]] = [
            [
                _rich_cell(RichTextBold(text=_("proxmox", "nodes_col_server")), align="left", is_header=True),
                _rich_cell(RichTextBold(text=_("proxmox", "nodes_col_status")), align="center", is_header=True),
                _rich_cell(RichTextBold(text=_("proxmox", "nodes_col_action")), align="right", is_header=True),
            ]
        ]
        for node in page_nodes:
            name_cell, status_cell = _format_node_display_cells(node)
            cb_open = f"node_{node['node_ref']}"
            if len(cb_open.encode("utf-8")) <= 64:
                action_cell: Any = RichTextButton(
                    button=build_rich_button(
                        _("proxmox", "open_inline_btn"),
                        callback_data=cb_open,
                        style="link",
                        use_custom_emoji=use_custom_emoji,
                    )
                )
            else:
                action_cell = "—"
            rows.append([
                _rich_cell(name_cell, align="left"),
                _rich_cell(status_cell, align="center"),
                _rich_cell(action_cell, align="right"),
            ])
        blocks.append(_build_compact_table(rows, is_striped=True))

    if total_pages > 1:
        blocks.append(
            build_rich_pagination_block(
                cur_page,
                total_pages,
                lambda p: f"pnodes:{p}",
                page_label=f"{cur_page + 1} / {total_pages}",
                prev_label=get_button_text("nav_btn_back_short"),
                next_label=get_button_text("nav_btn_forward_short"),
            )
        )

    blocks.append(
        build_rich_nav_row(
            refresh_cb=f"pnodes:{cur_page}" if total_pages > 1 else "proxmox_main",
            include_menu=True,
            menu_style="primary",
        )
    )

    if InputRichBlockFooter is not None:
        blocks.append(
            InputRichBlockFooter(
                text=_("proxmox", "nodes_footer", total=len(node_list), online=online_count)
            )
        )

    return InputRichMessage(blocks=blocks)


def _format_vm_status_cell(vm: Dict[str, Any]) -> Any:
    """Форматирует ячейку статуса и ресурсов ВМ/контейнера для Rich-таблицы."""
    from core.rich import RichTextCode

    is_running = vm.get("status") == "running"
    if not is_running:
        return _("proxmox", "vm_status_stopped")

    maxmem_raw = vm.get("maxmem")
    mem_raw = vm.get("mem")
    cpu_raw = vm.get("cpu")

    if isinstance(maxmem_raw, (int, float)) and maxmem_raw > 0:
        cpu_pct = max(0.0, float(cpu_raw or 0.0) * 100.0)
        mem_gb = max(0.0, float(mem_raw or 0.0) / (1024**3))
        maxmem_gb = float(maxmem_raw) / (1024**3)
        mem_pct = (mem_gb / maxmem_gb) * 100.0 if maxmem_gb > 0 else 0.0
        dot = get_load_emoji(max(cpu_pct, mem_pct))
        return [
            f"{dot} ",
            RichTextCode(text=f"{cpu_pct:.0f}%"),
            " · ",
            RichTextCode(text=f"{mem_gb:.1f}/{maxmem_gb:.1f} GB"),
        ]

    if isinstance(cpu_raw, (int, float)):
        cpu_pct = max(0.0, float(cpu_raw) * 100.0)
        return [f"{get_load_emoji(cpu_pct)} ", RichTextCode(text=f"CPU {cpu_pct:.0f}%")]

    return _("proxmox", "vm_status_running")


def build_proxmox_vms_rich_message(
    node_ref: str,
    display_node: str,
    vms: Sequence[Dict[str, Any]],
    *,
    tab: str = "all",
    page: int = 0,
    page_size: int = 8,
    make_view_cb: Optional[Callable[[str, str, int], str]] = None,
    use_custom_emoji: Optional[bool] = None,
) -> Optional[Any]:
    """Строит Rich Dashboard выбранного сервера Proxmox с карточкой хоста, фильтрами и таблицей ВМ."""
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
    )

    if not is_rich_dashboard_supported() or InputRichBlockTable is None:
        return None

    tab_codes = {"all": "a", "run": "r", "lxc": "l", "qemu": "q"}
    eff_tab = tab if tab in tab_codes else "all"
    cb_builder = make_view_cb or (lambda ref, t, p: f"pvms:{tab_codes.get(t, 'a')}:{p}:{ref}")

    sorted_vms = sorted((vms or []), key=lambda x: int(x.get("vmid", 0) or 0))
    total_count = len(sorted_vms)
    running_vms = [v for v in sorted_vms if v.get("status") == "running"]
    lxc_vms = [v for v in sorted_vms if v.get("type") == "lxc"]
    qemu_vms = [v for v in sorted_vms if v.get("type") != "lxc"]

    if eff_tab == "run":
        filtered_vms = running_vms
    elif eff_tab == "lxc":
        filtered_vms = lxc_vms
    elif eff_tab == "qemu":
        filtered_vms = qemu_vms
    else:
        filtered_vms = sorted_vms

    blocks: List[Any] = []
    crumbs = build_rich_breadcrumbs([
        (get_button_text("nav_crumb_menu"), "main_menu"),
        (_("proxmox", "crumb_proxmox"), "back_to_nodes"),
        (str(display_node), None),
    ])
    if crumbs is not None:
        blocks.append(crumbs)

    blocks.append(
        InputRichBlockSectionHeading(
            text=[
                build_rich_custom_emoji("server", use_custom_emoji=use_custom_emoji),
                " ",
                RichTextBold(text=str(display_node)),
            ],
            size=4,
        )
    )

    # Компактная плашка управления самим гипервизором Proxmox VE
    host_summary = (
        _("proxmox", "host_summary_counts", running=len(running_vms), total=total_count, lxc=len(lxc_vms), qemu=len(qemu_vms))
        if total_count > 0
        else _("proxmox", "host_summary_empty")
    )
    host_cb = f"vm_{node_ref}_0_host"
    host_action: Any = (
        RichTextButton(
            button=build_rich_button(
                _("proxmox", "host_manage_inline"),
                callback_data=host_cb,
                style="link",
                use_custom_emoji=use_custom_emoji,
            )
        )
        if len(host_cb.encode("utf-8")) <= 64
        else "—"
    )
    blocks.append(
        _build_compact_table(
            [[
                _rich_cell(["💻 ", RichTextBold(text=_("proxmox", "host_row_title"))], align="left"),
                _rich_cell(host_summary, align="center"),
                _rich_cell(host_action, align="right"),
            ]],
            is_striped=False,
        )
    )

    if total_count > 0:
        blocks.append(
            InputRichBlockButtons(
                align="center",
                buttons=[
                    build_rich_button(
                        _("proxmox", "vms_tab_all", count=total_count),
                        callback_data=cb_builder(node_ref, "all", 0),
                        style="primary" if eff_tab == "all" else None,
                        use_custom_emoji=use_custom_emoji,
                    ),
                    build_rich_button(
                        _("proxmox", "vms_tab_run", count=len(running_vms)),
                        callback_data=cb_builder(node_ref, "run", 0),
                        style="primary" if eff_tab == "run" else None,
                        use_custom_emoji=use_custom_emoji,
                    ),
                    build_rich_button(
                        _("proxmox", "vms_tab_lxc", count=len(lxc_vms)),
                        callback_data=cb_builder(node_ref, "lxc", 0),
                        style="primary" if eff_tab == "lxc" else None,
                        use_custom_emoji=use_custom_emoji,
                    ),
                    build_rich_button(
                        _("proxmox", "vms_tab_qemu", count=len(qemu_vms)),
                        callback_data=cb_builder(node_ref, "qemu", 0),
                        style="primary" if eff_tab == "qemu" else None,
                        use_custom_emoji=use_custom_emoji,
                    ),
                ],
            )
        )

    cur_page = 0
    total_pages = 1
    if total_count == 0:
        blocks.append(InputRichBlockParagraph(text=_("proxmox", "vms_empty")))
    elif not filtered_vms:
        blocks.append(InputRichBlockParagraph(text=_("proxmox", "vms_filter_empty")))
    else:
        page_vms, cur_page, total_pages = _paginate_slice(filtered_vms, page, page_size)
        vm_rows: List[List[Any]] = [
            [
                _rich_cell(RichTextBold(text=_("proxmox", "vms_col_unit")), align="left", is_header=True),
                _rich_cell(RichTextBold(text=_("proxmox", "vms_col_status")), align="center", is_header=True),
                _rich_cell(RichTextBold(text=_("proxmox", "vms_col_action")), align="right", is_header=True),
            ]
        ]
        for vm in page_vms:
            vmid = vm.get("vmid")
            vm_type = "lxc" if vm.get("type") == "lxc" else "qemu"
            type_icon = "📦" if vm_type == "lxc" else "🖥"
            raw_name = str(vm.get("name") or "Unknown").strip()
            short_name = raw_name if len(raw_name) <= 26 else f"{raw_name[:23]}…"
            unit_cell = [f"{type_icon} ", RichTextCode(text=str(vmid)), " · ", RichTextBold(text=short_name)]

            vm_cb = f"vm_{node_ref}_{vmid}_{vm_type}"
            open_cell: Any = (
                RichTextButton(
                    button=build_rich_button(
                        _("proxmox", "open_inline_btn"),
                        callback_data=vm_cb,
                        style="link",
                        use_custom_emoji=use_custom_emoji,
                    )
                )
                if len(vm_cb.encode("utf-8")) <= 64
                else "—"
            )
            vm_rows.append([
                _rich_cell(unit_cell, align="left"),
                _rich_cell(_format_vm_status_cell(vm), align="center"),
                _rich_cell(open_cell, align="right"),
            ])
        blocks.append(_build_compact_table(vm_rows, is_striped=True))

    if total_pages > 1:
        blocks.append(
            build_rich_pagination_block(
                cur_page,
                total_pages,
                lambda p: cb_builder(node_ref, eff_tab, p),
                page_label=f"{cur_page + 1} / {total_pages}",
                prev_label=get_button_text("nav_btn_back_short"),
                next_label=get_button_text("nav_btn_forward_short"),
            )
        )

    blocks.append(
        build_rich_nav_row(
            refresh_cb=cb_builder(node_ref, eff_tab, cur_page),
            back_cb="back_to_nodes",
            back_text=_("proxmox", "back_to_nodes_short"),
            include_menu=True,
            menu_style="primary",
        )
    )

    if InputRichBlockFooter is not None:
        blocks.append(
            InputRichBlockFooter(
                text=_(
                    "proxmox",
                    "vms_footer",
                    node_name=str(display_node),
                    running=len(running_vms),
                    total=total_count,
                    lxc=len(lxc_vms),
                    qemu=len(qemu_vms),
                )
            )
        )

    return InputRichMessage(blocks=blocks)


def get_proxmox_host_status_text(display_node: str, status_data: Dict[str, Any]) -> str:
    """Формирует HTML-таблицу состояния хоста Proxmox VE (для fallback и Rich-парсера)."""
    m = _extract_host_metrics(status_data)
    uptime_str = _format_proxmox_uptime(m["uptime"], compact_days=True)
    pve_version = html.escape(m["pve_version"])
    status_online = _("proxmox", "status_online_host")

    rows = [
        '<table bordered striped compact>',
        '  <tr>',
        f'    <th colspan="2" align="center"><b>💻 {html.escape(str(display_node))} · PVE {pve_version}</b></th>',
        '  </tr>',
        '  <tr>',
        f'    <td align="left"><b>{_("proxmox", "status_label")}</b></td>',
        f'    <td align="left">{status_online}</td>',
        '  </tr>',
        '  <tr>',
        f'    <td align="left"><b>⚡ {_("proxmox", "cpu_load_label")}</b></td>',
        f'    <td align="left">{get_load_emoji(m["cpu_pct"])} <code>{m["cpu_pct"]:.1f}%</code>  {make_sleek_bar(m["cpu_pct"])} ({m["cpu_count"]} {_("proxmox", "cores_unit")})</td>',
        '  </tr>',
        '  <tr>',
        f'    <td align="left"><b>🖥 {_("proxmox", "ram_usage_label")}</b></td>',
        f'    <td align="left">{get_load_emoji(m["mem_pct"])} <code>{m["mem_pct"]:.1f}%</code>  {m["mem_gb"]:.1f} / {m["maxmem_gb"]:.1f} GB</td>',
        '  </tr>',
    ]
    if m["maxdisk_gb"] > 0:
        rows.extend([
            '  <tr>',
            f'    <td align="left"><b>💾 {_("proxmox", "disk_label")}</b></td>',
            f'    <td align="left">{get_load_emoji(m["disk_pct"])} <code>{m["disk_pct"]:.1f}%</code>  {m["disk_gb"]:.1f} / {m["maxdisk_gb"]:.1f} GB</td>',
            '  </tr>',
        ])
    rows.extend([
        '  <tr>',
        f'    <td align="left"><b>⏱ {_("proxmox", "uptime_label")}</b></td>',
        f'    <td align="left"><code>{html.escape(uptime_str)}</code></td>',
        '  </tr>',
        '</table>',
    ])
    return "\n".join(rows)


def get_proxmox_vm_status_text(
    vmid: Any,
    vm_type: str,
    status_data: Dict[str, Any],
    *,
    ram_warn_muted: bool = False,
) -> str:
    """Формирует HTML-таблицу состояния ВМ или LXC контейнера (для fallback и Rich-парсера)."""
    m = _extract_vm_metrics(status_data)
    status_text = _("proxmox", "status_online_vm") if m["is_running"] else _("proxmox", "status_offline_vm")
    uptime_str = _format_proxmox_uptime(m["uptime"], compact_days=True)
    vm_name = html.escape(m["name"])
    type_icon = "📦" if vm_type == "lxc" else "🖥"
    type_tag = "LXC" if vm_type == "lxc" else "QEMU"

    rows = [
        '<table bordered striped compact>',
        '  <tr>',
        f'    <th colspan="2" align="center"><b>{type_icon} {type_tag} {html.escape(str(vmid))} · {vm_name}</b></th>',
        '  </tr>',
        '  <tr>',
        f'    <td align="left"><b>{_("proxmox", "status_label")}</b></td>',
        f'    <td align="left">{status_text}</td>',
        '  </tr>',
        '  <tr>',
        '    <td align="left"><b>⚡ CPU</b></td>',
        f'    <td align="left">{get_load_emoji(m["cpu_pct"])} <code>{m["cpu_pct"]:.1f}%</code>  {make_sleek_bar(m["cpu_pct"])}</td>',
        '  </tr>',
        '  <tr>',
        '    <td align="left"><b>🖥 RAM</b></td>',
        f'    <td align="left">{get_load_emoji(m["mem_pct"])} <code>{m["mem_pct"]:.1f}%</code>  {m["mem_gb"]:.1f} / {m["maxmem_gb"]:.1f} GB</td>',
        '  </tr>',
    ]
    if ram_warn_muted:
        rows.extend([
            '  <tr>',
            f'    <td align="left"><b>🔕 {_("proxmox", "ram_warn_status_label")}</b></td>',
            f'    <td align="left">{_("proxmox", "ram_warn_status_muted")}</td>',
            '  </tr>',
        ])
    if m["maxdisk_gb"] > 0:
        rows.extend([
            '  <tr>',
            f'    <td align="left"><b>💾 {_("proxmox", "disk_label")}</b></td>',
            f'    <td align="left">{get_load_emoji(m["disk_pct"])} <code>{m["disk_pct"]:.1f}%</code>  {m["disk_gb"]:.1f} / {m["maxdisk_gb"]:.1f} GB</td>',
            '  </tr>',
        ])
    rows.extend([
        '  <tr>',
        f'    <td align="left"><b>⏱ {_("proxmox", "uptime_label")}</b></td>',
        f'    <td align="left"><code>{html.escape(uptime_str)}</code></td>',
        '  </tr>',
        '</table>',
    ])
    return "\n".join(rows)


def _build_metric_row(label_nodes: List[Any], pct: float, detail_text: str) -> List[Any]:
    """Строит строку таблицы метрики (индикатор нагрузки + процент + прогресс/объём)."""
    from core.rich import RichTextCode

    return [
        _rich_cell(label_nodes),
        _rich_cell([f"{get_load_emoji(pct)} ", RichTextCode(text=f"{pct:.1f}%"), f"   {detail_text}"]),
    ]


def build_proxmox_host_status_rich_message(
    node_ref: str,
    display_node: str,
    status_data: Dict[str, Any],
    *,
    wl_node_key: str,
    vmid: str = "0",
    use_custom_emoji: Optional[bool] = None,
) -> Optional[Any]:
    """Строит Rich Variant A карточку статуса и управления хостом Proxmox VE."""
    from core.messages.keyboards import get_button_text
    from core.navigation import build_rich_breadcrumbs, build_rich_nav_row, is_rich_dashboard_supported
    from core.rich import (
        InputRichBlockButtons,
        InputRichBlockDetails,
        InputRichBlockFooter,
        InputRichBlockSectionHeading,
        InputRichBlockTable,
        InputRichMessage,
        RichTextBold,
        RichTextCode,
        build_rich_button,
        build_rich_custom_emoji,
    )

    if not is_rich_dashboard_supported() or InputRichBlockTable is None:
        return None

    m = _extract_host_metrics(status_data)
    header_nodes: List[Any] = [
        build_rich_custom_emoji("green", use_custom_emoji=use_custom_emoji),
        " ",
        RichTextBold(text=_("proxmox", "rich_status_online_badge")),
        "  ·  PVE ",
        RichTextCode(text=m["pve_version"]),
    ]

    table_rows: List[List[Any]] = [
        [_rich_cell(header_nodes, align="left", is_header=True, colspan=2)],
        _build_metric_row(
            [build_rich_custom_emoji("bolt", use_custom_emoji=use_custom_emoji), " ", RichTextBold(text="CPU")],
            m["cpu_pct"],
            f"{make_sleek_bar(m['cpu_pct'])}  ({m['cpu_count']} {_('proxmox', 'cores_unit')})",
        ),
        _build_metric_row(
            [build_rich_custom_emoji("server", use_custom_emoji=use_custom_emoji), " ", RichTextBold(text="RAM")],
            m["mem_pct"],
            f"{m['mem_gb']:.1f} / {m['maxmem_gb']:.1f} GB",
        ),
    ]
    if m["maxdisk_gb"] > 0:
        table_rows.append(
            _build_metric_row(
                ["💾 ", RichTextBold(text=_("proxmox", "disk_label"))],
                m["disk_pct"],
                f"{m['disk_gb']:.1f} / {m['maxdisk_gb']:.1f} GB",
            )
        )
    if m["maxswap_gb"] > 0:
        table_rows.append(
            _build_metric_row(
                ["💽 ", RichTextBold(text="Swap")],
                m["swap_pct"],
                f"{m['swap_gb']:.1f} / {m['maxswap_gb']:.1f} GB",
            )
        )
    table_rows.append([
        _rich_cell(["⏱ ", RichTextBold(text=_("proxmox", "uptime_label"))]),
        _rich_cell([RichTextCode(text=_format_proxmox_uptime(m["uptime"], compact_days=True))]),
    ])

    blocks: List[Any] = []
    crumbs = build_rich_breadcrumbs([
        (get_button_text("nav_crumb_menu"), "main_menu"),
        (_("proxmox", "crumb_proxmox"), "back_to_nodes"),
        (str(display_node), f"node_{node_ref}"),
        (_("proxmox", "crumb_host"), None),
    ])
    if crumbs is not None:
        blocks.append(crumbs)

    blocks.append(
        InputRichBlockSectionHeading(
            text=[
                build_rich_custom_emoji("server", use_custom_emoji=use_custom_emoji),
                " ",
                RichTextBold(text=f"{_('proxmox', 'host_row_title')} · {display_node}"),
            ],
            size=4,
        )
    )
    blocks.append(_build_compact_table(table_rows, is_striped=True))

    detail_rows: List[List[Any]] = []
    if m["cpu_model"]:
        detail_rows.append([
            _rich_cell(RichTextBold(text=_("proxmox", "cpu_model_label"))),
            _rich_cell([RichTextCode(text=m["cpu_model"])]),
        ])
    if m["loadavg"]:
        detail_rows.append([
            _rich_cell(RichTextBold(text=_("proxmox", "loadavg_label"))),
            _rich_cell([RichTextCode(text=m["loadavg"])]),
        ])
    if m["kversion"]:
        detail_rows.append([
            _rich_cell(RichTextBold(text=_("proxmox", "kernel_label"))),
            _rich_cell([RichTextCode(text=m["kversion"])]),
        ])
    if detail_rows and InputRichBlockDetails is not None:
        blocks.append(
            InputRichBlockDetails(
                summary=[
                    build_rich_custom_emoji("gear", use_custom_emoji=use_custom_emoji),
                    " ",
                    RichTextBold(text=_("proxmox", "host_details_summary")),
                ],
                is_open=False,
                blocks=[_build_compact_table(detail_rows, is_striped=False)],
            )
        )

    blocks.append(
        InputRichBlockButtons(
            align="center",
            buttons=[
                build_rich_button(
                    _("proxmox", "host_logs_btn"),
                    callback_data=f"lxc_auth_{node_ref}_{vmid}",
                    emoji_key="lock",
                    use_custom_emoji=use_custom_emoji,
                ),
                build_rich_button(
                    _("proxmox", "host_traffic_btn"),
                    callback_data=f"lxc_ports_{node_ref}_{vmid}",
                    emoji_key="globe",
                    use_custom_emoji=use_custom_emoji,
                ),
            ],
        )
    )
    blocks.append(
        InputRichBlockButtons(
            align="center",
            buttons=[
                build_rich_button(
                    _("proxmox", "wl_ips_btn"),
                    callback_data=f"wl_view:{wl_node_key}",
                    emoji_key="gear",
                    use_custom_emoji=use_custom_emoji,
                ),
                build_rich_button(
                    _("proxmox", "reboot_host_btn"),
                    callback_data=f"cmd_reboot_host_confirm_{node_ref}",
                    emoji_key="refresh",
                    style="danger",
                    use_custom_emoji=use_custom_emoji,
                ),
            ],
        )
    )
    blocks.append(
        build_rich_nav_row(
            refresh_cb=f"vm_{node_ref}_{vmid}_host",
            back_cb=f"node_{node_ref}",
            back_text=_("proxmox", "back_to_vms_short"),
            include_menu=True,
            menu_style="primary",
        )
    )
    if InputRichBlockFooter is not None:
        blocks.append(InputRichBlockFooter(text=_("proxmox", "status_footer")))

    return InputRichMessage(blocks=blocks)


def build_proxmox_vm_status_rich_message(
    node_ref: str,
    display_node: str,
    vmid: str,
    vm_type: str,
    status_data: Dict[str, Any],
    *,
    wl_key: str,
    ram_warn_muted: bool = False,
    use_custom_emoji: Optional[bool] = None,
) -> Optional[Any]:
    """Строит Rich Variant A карточку статуса и управления ВМ или LXC контейнером."""
    from core.messages.keyboards import get_button_text
    from core.navigation import build_rich_breadcrumbs, build_rich_nav_row, is_rich_dashboard_supported
    from core.rich import (
        InputRichBlockButtons,
        InputRichBlockFooter,
        InputRichBlockSectionHeading,
        InputRichBlockTable,
        InputRichMessage,
        RichTextBold,
        RichTextCode,
        build_rich_button,
        build_rich_custom_emoji,
    )

    if not is_rich_dashboard_supported() or InputRichBlockTable is None:
        return None

    m = _extract_vm_metrics(status_data)
    is_running = m["is_running"]
    type_icon = "📦" if vm_type == "lxc" else "🖥"
    type_tag = "LXC" if vm_type == "lxc" else "QEMU"

    header_nodes: List[Any] = [
        build_rich_custom_emoji("green" if is_running else "red", use_custom_emoji=use_custom_emoji),
        " ",
        RichTextBold(text=_("proxmox", "rich_status_online_badge" if is_running else "rich_status_stopped_badge")),
        "  ·  ",
        RichTextCode(text=type_tag),
        f"  ·  {display_node}",
    ]

    cpu_suffix = f"  ({m['cpus']} {_('proxmox', 'cores_unit')})" if m["cpus"] > 0 else ""
    table_rows: List[List[Any]] = [
        [_rich_cell(header_nodes, align="left", is_header=True, colspan=2)],
        _build_metric_row(
            [build_rich_custom_emoji("bolt", use_custom_emoji=use_custom_emoji), " ", RichTextBold(text="CPU")],
            m["cpu_pct"],
            f"{make_sleek_bar(m['cpu_pct'])}{cpu_suffix}",
        ),
        _build_metric_row(
            [build_rich_custom_emoji("server", use_custom_emoji=use_custom_emoji), " ", RichTextBold(text="RAM")],
            m["mem_pct"],
            f"{m['mem_gb']:.1f} / {m['maxmem_gb']:.1f} GB",
        ),
    ]
    if ram_warn_muted:
        table_rows.append([
            _rich_cell(["🔕 ", RichTextBold(text=_("proxmox", "ram_warn_status_label"))]),
            _rich_cell([_("proxmox", "ram_warn_status_muted")]),
        ])
    if m["maxdisk_gb"] > 0:
        table_rows.append(
            _build_metric_row(
                ["💾 ", RichTextBold(text=_("proxmox", "disk_label"))],
                m["disk_pct"],
                f"{m['disk_gb']:.1f} / {m['maxdisk_gb']:.1f} GB",
            )
        )
    if m["netin"] > 0 or m["netout"] > 0:
        table_rows.append([
            _rich_cell(["🌐 ", RichTextBold(text=_("proxmox", "net_label"))]),
            _rich_cell(["↓ ", RichTextCode(text=format_bytes(m["netin"])), "  ·  ↑ ", RichTextCode(text=format_bytes(m["netout"]))]),
        ])
    table_rows.append([
        _rich_cell(["⏱ ", RichTextBold(text=_("proxmox", "uptime_label"))]),
        _rich_cell([RichTextCode(text=_format_proxmox_uptime(m["uptime"], compact_days=True))]),
    ])

    blocks: List[Any] = []
    crumbs = build_rich_breadcrumbs([
        (get_button_text("nav_crumb_menu"), "main_menu"),
        (_("proxmox", "crumb_proxmox"), "back_to_nodes"),
        (str(display_node), f"node_{node_ref}"),
        (f"{type_tag} {vmid}", None),
    ])
    if crumbs is not None:
        blocks.append(crumbs)

    blocks.append(
        InputRichBlockSectionHeading(
            text=[RichTextBold(text=f"{type_icon} {type_tag} {vmid} · {m['name']}")],
            size=4,
        )
    )
    blocks.append(_build_compact_table(table_rows, is_striped=True))

    if is_running:
        blocks.append(
            InputRichBlockButtons(
                align="center",
                buttons=[
                    build_rich_button(
                        _("proxmox", "shutdown_btn"),
                        callback_data=f"cmd_shutdown_{node_ref}_{vmid}_{vm_type}",
                        style="danger",
                        use_custom_emoji=use_custom_emoji,
                    ),
                    build_rich_button(
                        _("proxmox", "stop_btn"),
                        callback_data=f"cmd_stop_{node_ref}_{vmid}_{vm_type}",
                        style="danger",
                        use_custom_emoji=use_custom_emoji,
                    ),
                    build_rich_button(
                        _("proxmox", "reboot_btn"),
                        callback_data=f"cmd_reboot_{node_ref}_{vmid}_{vm_type}",
                        emoji_key="refresh",
                        style="danger",
                        use_custom_emoji=use_custom_emoji,
                    ),
                ],
            )
        )
    else:
        blocks.append(
            InputRichBlockButtons(
                align="center",
                buttons=[
                    build_rich_button(
                        _("proxmox", "start_btn"),
                        callback_data=f"cmd_start_{node_ref}_{vmid}_{vm_type}",
                        emoji_key="play",
                        style="success",
                        use_custom_emoji=use_custom_emoji,
                    ),
                ],
            )
        )

    if vm_type == "lxc" and is_running:
        blocks.append(
            InputRichBlockButtons(
                align="center",
                buttons=[
                    build_rich_button(
                        _("proxmox", "auth_logs_btn"),
                        callback_data=f"lxc_auth_{node_ref}_{vmid}",
                        emoji_key="lock",
                        use_custom_emoji=use_custom_emoji,
                    ),
                    build_rich_button(
                        _("proxmox", "ports_traffic_btn"),
                        callback_data=f"lxc_ports_{node_ref}_{vmid}",
                        emoji_key="globe",
                        use_custom_emoji=use_custom_emoji,
                    ),
                ],
            )
        )

    blocks.append(
        InputRichBlockButtons(
            align="center",
            buttons=[
                build_rich_button(
                    _("proxmox", "wl_ips_btn"),
                    callback_data=f"wl_view:{wl_key}",
                    emoji_key="gear",
                    use_custom_emoji=use_custom_emoji,
                ),
                build_rich_button(
                    _("proxmox", "clone_btn"),
                    callback_data=f"cmd_clone_{node_ref}_{vmid}_{vm_type}",
                    use_custom_emoji=use_custom_emoji,
                ),
            ],
        )
    )
    ram_warn_cb = f"rwcard_{node_ref}_{vmid}_{vm_type}"
    if len(ram_warn_cb.encode("utf-8")) <= 64:
        blocks.append(
            InputRichBlockButtons(
                align="center",
                buttons=[
                    build_rich_button(
                        _("proxmox", "ram_warn_btn_off" if ram_warn_muted else "ram_warn_btn_on"),
                        callback_data=ram_warn_cb,
                        style="primary" if ram_warn_muted else None,
                        use_custom_emoji=use_custom_emoji,
                    ),
                ],
            )
        )
    blocks.append(
        build_rich_nav_row(
            refresh_cb=f"vm_{node_ref}_{vmid}_{vm_type}",
            back_cb=f"node_{node_ref}",
            back_text=_("proxmox", "back_to_vms_short"),
            include_menu=True,
            menu_style="primary",
        )
    )
    if InputRichBlockFooter is not None:
        blocks.append(InputRichBlockFooter(text=_("proxmox", "status_footer")))

    return InputRichMessage(blocks=blocks)


def get_proxmox_host_reboot_confirm_text(display_node: str) -> str:
    """Возвращает текст подтверждения перезагрузки хоста Proxmox VE."""
    return _("proxmox", "confirm_host_reboot_title", node_name=html.escape(str(display_node)))


def get_proxmox_auth_logs_title(
    kind: str,
    node_name: str = "",
    vmid: int = 0,
    name: str = "",
    server_ip: str = "",
) -> str:
    """Возвращает заголовок страницы логов авторизации для хоста, LXC или VPS."""
    if kind == "host":
        return _("proxmox", "auth_logs_host_title", node_name=html.escape(str(node_name)))
    if kind == "vps":
        return _("proxmox", "auth_logs_vps_title", server_ip=html.escape(str(server_ip)))
    return _("proxmox", "auth_logs_lxc_title", vmid=vmid, name=html.escape(str(name)))


def get_proxmox_auth_logs_page_text(title_text: str, history: Iterable[Dict[str, Any]]) -> str:
    """Формирует текст страницы логов авторизации с учетом лимитов Telegram."""
    items = list(history or [])
    text = title_text
    if not items:
        text += _("proxmox", "logs_empty")
    else:
        for item in items[-10:]:
            t_emoji = "🟢" if item.get("type") == "SUCCESS" else "🔴" if item.get("type") == "FAILED" else "🛠"
            user_esc = html.escape(str(item.get("user", "unknown"))[:30])
            msg_esc = html.escape(str(item.get("msg", ""))[:80])
            ip_esc = html.escape(str(item.get("ip", "N/A"))[:45])
            text += f"{t_emoji} <code>{html.escape(str(item.get('time', '')))}</code> | <b>{user_esc}</b>\n"
            text += f"   └─ {msg_esc} (IP: <code>{ip_esc}</code>)\n\n"

    if len(text) > 4000:
        text = text[:3900] + _("proxmox", "logs_truncated")
    return text


def get_proxmox_traffic_page_text(
    vmid: int,
    display_node: str,
    name: str,
    history: Iterable[Dict[str, Any]],
) -> str:
    """Формирует страницу сетевой активности хоста или LXC."""
    if vmid == 0:
        text = _("proxmox", "traffic_host_title", node_name=html.escape(str(display_node)))
    else:
        text = _("proxmox", "traffic_lxc_title", vmid=vmid, name=html.escape(str(name)))
    text += _("proxmox", "traffic_subtitle")

    items = list(history or [])
    if not items:
        text += _("proxmox", "traffic_empty")
    else:
        for item in items[-10:]:
            emoji = item.get("risk_emoji", "🟢")
            default_label = (
                _("proxmox", "traffic_direction_in_label")
                if item.get("direction") == "IN"
                else _("proxmox", "traffic_direction_out_label")
            )
            label = item.get("label", default_label)

            label_esc = html.escape(str(label)[:80])
            proto_esc = html.escape(str(item.get("proto", "TCP"))[:10])
            src_esc = html.escape(str(item.get("src", ""))[:45])
            dst_esc = html.escape(str(item.get("dst", ""))[:45])
            spt_esc = html.escape(str(item.get("spt", ""))[:10])
            dpt_esc = html.escape(str(item.get("dpt", ""))[:10])

            dir_str = "📥 IN" if item.get("direction") == "IN" else "📤 OUT"
            text += f"{emoji} <code>{html.escape(str(item.get('time', '')))}</code> | <b>{dir_str}</b> | <code>{proto_esc}</code>\n"
            text += f"   └─ <b>{label_esc}</b>\n"
            if item.get("direction") == "IN":
                text += f"      <code>{src_esc}:{spt_esc}</code> ➡️ <b>:{dpt_esc}</b>\n\n"
            else:
                text += f"      <b>:{spt_esc}</b> ➡️ <code>{dst_esc}:{dpt_esc}</code>\n\n"

    if len(text) > 4000:
        text = text[:3900] + _("proxmox", "traffic_truncated")
    return text


def get_proxmox_clone_title_text(vm_type: str, vmid: Any, node_name: str) -> str:
    """Возвращает приглашение ввести ID при клонировании ВМ."""
    return _(
        "proxmox",
        "clone_title",
        vm_type=html.escape(vm_type.upper()),
        vmid=html.escape(str(vmid)),
        node_name=html.escape(str(node_name)),
    )


def get_proxmox_clone_id_nan_text() -> str:
    """Возвращает сообщение о некорректном числовом ID при клонировании."""
    return _("proxmox", "clone_id_nan")


def get_proxmox_clone_name_prompt_text() -> str:
    """Возвращает приглашение ввести имя клонируемой ВМ."""
    return _("proxmox", "clone_name_prompt")


def get_proxmox_clone_starting_text() -> str:
    """Возвращает сообщение о начале клонирования."""
    return _("proxmox", "clone_starting")


def get_proxmox_clone_success_text(new_id: Any, new_name: str) -> str:
    """Возвращает сообщение об успешном запуске клонирования."""
    return _("proxmox", "clone_success", new_id=html.escape(str(new_id)), new_name=html.escape(new_name))


def get_proxmox_clone_error_text(err: Any) -> str:
    """Возвращает сообщение об ошибке клонирования."""
    return _("proxmox", "clone_error", error=html.escape(str(err)[:3500]))
