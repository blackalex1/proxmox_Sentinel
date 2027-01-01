# bot/core/messages/whitelist.py
"""Шаблоны сообщений для белых списков Aegis IPS на Rich HTML таблицах с поддержкой i18n."""

import hashlib
import html
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from core.messages.i18n import _, get_all_locale_values


def get_whitelist_text(key: str, **kwargs) -> str:
    """Возвращает локализованный текст или подпись кнопки из namespace `whitelist`."""
    return _("whitelist", key, **kwargs)


def is_trusted_lxc_menu_text(text: str) -> bool:
    """Проверяет по локализованному заголовку, открыто ли меню доверенных LXC."""
    if not isinstance(text, str) or not text:
        return False
    for header in get_all_locale_values("whitelist", "trusted_menu_header"):
        marker = header.split("\n", 1)[0].replace("🌐 <b>", "").replace("</b>", "").strip()
        if marker and marker in text:
            return True
    return False


def get_trusted_lxc_menu_text(trusted_items) -> str:
    """Формирует текст раздела доверенных LXC контейнеров."""
    text = _("whitelist", "trusted_menu_header")
    if trusted_items:
        text += _("whitelist", "trusted_active_header")
        has_system_panels = False
        for item in trusted_items:
            if len(item) == 4:
                host_tag, vmid, name, is_system_panel = item
            else:
                host_tag, vmid, name = item
                is_system_panel = False
            name_part = f" ({html.escape(str(name))})" if name else ""
            if is_system_panel:
                has_system_panels = True
            line_key = "trusted_panel_item_line" if is_system_panel else "trusted_item_line"
            text += _(
                "whitelist",
                line_key,
                host_tag=html.escape(host_tag),
                vmid=vmid,
                name=name_part,
            )
        if has_system_panels:
            text += _("whitelist", "trusted_panel_note")
    else:
        text += _("whitelist", "trusted_empty")
    return text


def get_whitelist_rule_added_text(node_label: str, wl: dict, is_process: bool = False) -> str:
    """Формирует сообщение после добавления IP/порта или процесса в белый список узла."""
    key = "proc_added_success" if is_process else "rule_added_success"
    text = _("whitelist", key, node_label=node_label)
    if wl.get("ip_ports"):
        text += _("whitelist", "allowed_ip_ports")
        for item in wl["ip_ports"]:
            text += f"  • <code>{html.escape(str(item))}</code>\n"
        text += "\n"
    if wl.get("processes"):
        text += _("whitelist", "allowed_processes")
        for item in wl["processes"]:
            text += f"  • <code>{html.escape(str(item))}</code>\n"
    return text


def get_whitelist_view_table(node_label, ip_ports=None, processes=None):
    rows = []
    rows.append('<table bordered striped compact>')
    rows.append('  <tr>')
    rows.append(f'    <th colspan="2" align="center"><b>{_("whitelist", "whitelist_view_title", node_label=html.escape(node_label))}</b></th>')
    rows.append('  </tr>')
    
    if not ip_ports and not processes:
        rows.append(f'  {_("whitelist", "whitelist_empty")}')
    else:
        rows.append('  <tr>')
        rows.append(f'    <th align="left"><b>{_("whitelist", "whitelist_type_header")}</b></th>')
        rows.append(f'    <th align="left"><b>{_("whitelist", "whitelist_value_header")}</b></th>')
        rows.append('  </tr>')
        
        if ip_ports:
            for item in ip_ports:
                rows.append('  <tr>')
                rows.append(f'    <td align="left">{_("whitelist", "whitelist_rule_ip_port")}</td>')
                rows.append(f'    <td align="left"><code>{html.escape(str(item))}</code></td>')
                rows.append('  </tr>')
                
        if processes:
            for item in processes:
                rows.append('  <tr>')
                rows.append(f'    <td align="left">{_("whitelist", "whitelist_rule_process")}</td>')
                rows.append(f'    <td align="left"><code>{html.escape(str(item))}</code></td>')
                rows.append('  </tr>')
                
    rows.append('</table>')
    return "\n".join(rows)

def get_whitelist_view_all_table(whitelists, node_label_func):
    rows = []
    rows.append('<table bordered striped compact>')
    rows.append('  <tr>')
    rows.append(f'    <th colspan="2" align="center"><b>{_("whitelist", "whitelist_view_all_title")}</b></th>')
    rows.append('  </tr>')
    
    has_rules = False
    for node, wl in whitelists.items():
        ip_ports = wl.get("ip_ports", [])
        processes = wl.get("processes", [])
        
        if not ip_ports and not processes:
            continue
            
        has_rules = True
        node_label = node_label_func(node)
        
        rows.append('  <tr>')
        rows.append(f'    <th colspan="2" align="left"><b>{html.escape(node_label)}</b></th>')
        rows.append('  </tr>')
        
        if ip_ports:
            for item in ip_ports:
                rows.append('  <tr>')
                rows.append(f'    <td align="left">{_("whitelist", "whitelist_rule_ip_port")}</td>')
                rows.append(f'    <td align="left"><code>{html.escape(str(item))}</code></td>')
                rows.append('  </tr>')
                
        if processes:
            for item in processes:
                rows.append('  <tr>')
                rows.append(f'    <td align="left">{_("whitelist", "whitelist_rule_process")}</td>')
                rows.append(f'    <td align="left"><code>{html.escape(str(item))}</code></td>')
                rows.append('  </tr>')
                
    if not has_rules:
        rows.append(f'  {_("whitelist", "whitelist_view_all_empty")}')
        
    rows.append('</table>')
    return "\n".join(rows)


def make_whitelist_rule_token(node: str, item_type: str, item: str) -> str:
    """Возвращает детерминированный 12-символьный токен правила для короткого callback_data (<=64B)."""
    raw = f"{node}\0{item_type}\0{item}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:12]


def _rich_cell(
    text: Any,
    *,
    align: str = "left",
    is_header: Optional[bool] = None,
    colspan: Optional[int] = None,
) -> Any:
    from core.rich import RichBlockTableCell

    kwargs: Dict[str, Any] = {"text": text, "align": align, "valign": "middle"}
    if is_header is not None:
        kwargs["is_header"] = is_header
    if colspan is not None:
        kwargs["colspan"] = colspan
    return RichBlockTableCell(**kwargs)


def _paginate_slice(items: Sequence[Any], page: int, page_size: int) -> Tuple[List[Any], int, int]:
    total_pages = max(1, (len(items) + page_size - 1) // page_size)
    cur_page = max(0, min(total_pages - 1, int(page)))
    start = cur_page * page_size
    return list(items[start:start + page_size]), cur_page, total_pages


def _format_rules_badge(ip_cnt: int, proc_cnt: int) -> str:
    if ip_cnt > 0 and proc_cnt > 0:
        return _("whitelist", "wl_rules_both", ip_cnt=ip_cnt, proc_cnt=proc_cnt)
    if ip_cnt > 0:
        return _("whitelist", "wl_rules_ip_only", ip_cnt=ip_cnt)
    if proc_cnt > 0:
        return _("whitelist", "wl_rules_proc_only", proc_cnt=proc_cnt)
    return "—"


def _node_order_key(node: str) -> Tuple[int, str]:
    if node == "global":
        return (0, "")
    if node == "router":
        return (1, "")
    if node == "local" or node.startswith("pve@"):
        return (2, node)
    if node.startswith("vps_"):
        return (3, node)
    return (4, node)


def flatten_whitelist_rules(
    whitelists: Dict[str, Dict[str, List[str]]],
    node_label_func: Callable[[str], str],
) -> Tuple[List[Dict[str, Any]], int]:
    """Преобразует словарь правил по узлам в плоский упорядоченный список записей с токенами."""
    flat: List[Dict[str, Any]] = []
    active_nodes = 0
    for node in sorted(whitelists.keys(), key=_node_order_key):
        wl = whitelists.get(node) or {}
        ip_ports = list(wl.get("ip_ports") or [])
        processes = list(wl.get("processes") or [])
        if not ip_ports and not processes:
            continue
        active_nodes += 1
        node_label = str(node_label_func(node))
        for item in ip_ports:
            flat.append({
                "node": node,
                "node_label": node_label,
                "item_type": "ip_ports",
                "item": str(item),
                "token": make_whitelist_rule_token(node, "ip_ports", str(item)),
            })
        for item in processes:
            flat.append({
                "node": node,
                "node_label": node_label,
                "item_type": "processes",
                "item": str(item),
                "token": make_whitelist_rule_token(node, "processes", str(item)),
            })
    return flat, active_nodes


def _build_nodes_rich_table(
    nodes: Sequence[Dict[str, Any]],
    first_col_title: str,
    *,
    use_custom_emoji: Optional[bool] = None,
) -> Any:
    from core.rich import (
        InputRichBlockTable,
        RichTextBold,
        RichTextButton,
        RichTextMarked,
        build_rich_button,
    )

    rows: List[List[Any]] = [
        [
            _rich_cell(RichTextBold(text=first_col_title), align="left", is_header=True),
            _rich_cell(RichTextBold(text=_("whitelist", "wl_col_rules")), align="center", is_header=True),
            _rich_cell(RichTextBold(text=_("whitelist", "wl_col_action")), align="right", is_header=True),
        ]
    ]

    for n in nodes:
        badge = _format_rules_badge(int(n.get("ip_count", 0)), int(n.get("proc_count", 0)))
        if int(n.get("rules_count", 0)) > 0:
            badge_node: Any = RichTextMarked(text=badge) if RichTextMarked is not None else RichTextBold(text=badge)
        else:
            badge_node = "—"

        cb_open = f"wl_view:{n['key']}"
        open_cell: Any
        if len(cb_open.encode("utf-8")) <= 64:
            open_cell = RichTextButton(
                button=build_rich_button(
                    _("whitelist", "wl_open_node_inline"),
                    callback_data=cb_open,
                    style="link",
                    use_custom_emoji=use_custom_emoji,
                )
            )
        else:
            open_cell = "—"

        rows.append([
            _rich_cell(str(n.get("table_label") or n.get("label") or n["key"]), align="left"),
            _rich_cell(badge_node, align="center"),
            _rich_cell(open_cell, align="right"),
        ])

    tbl_kwargs: Dict[str, Any] = {"is_bordered": True, "is_striped": True, "cells": rows}
    if "is_compact" in getattr(InputRichBlockTable, "model_fields", {}):
        tbl_kwargs["is_compact"] = True
    return InputRichBlockTable(**tbl_kwargs)


def build_whitelist_main_rich_message(
    nodes: Sequence[Dict[str, Any]],
    *,
    tab: str = "all",
    page: int = 0,
    trusted_count: int = 0,
    use_custom_emoji: Optional[bool] = None,
) -> Optional[Any]:
    """Строит компактный Rich Dashboard управления белыми списками с фильтрами и пагинацией."""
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
        build_rich_button,
        build_rich_custom_emoji,
    )

    if not is_rich_dashboard_supported() or InputRichBlockTable is None:
        return None

    eff_tab = tab if tab in ("all", "active", "workloads") else "all"
    total_rules = sum(int(n.get("rules_count", 0)) for n in nodes)
    active_nodes = [n for n in nodes if int(n.get("rules_count", 0)) > 0]
    system_nodes = [n for n in nodes if n.get("group") == "system"]
    workload_nodes = [n for n in nodes if n.get("group") != "system"]

    blocks: List[Any] = []
    crumbs = build_rich_breadcrumbs([
        (get_button_text("nav_crumb_menu"), "main_menu"),
        (_("whitelist", "wl_crumb_root"), None),
    ])
    if crumbs is not None:
        blocks.append(crumbs)

    blocks.append(
        InputRichBlockSectionHeading(
            text=[
                build_rich_custom_emoji("shield", use_custom_emoji=use_custom_emoji),
                " ",
                RichTextBold(text=_("whitelist", "wl_main_heading")),
            ],
            size=4,
        )
    )

    # Filter tabs row
    blocks.append(
        InputRichBlockButtons(
            align="center",
            buttons=[
                build_rich_button(
                    _("whitelist", "wl_tab_all", count=len(nodes)),
                    callback_data="wl_list:all:0",
                    style="primary" if eff_tab == "all" else None,
                    use_custom_emoji=use_custom_emoji,
                ),
                build_rich_button(
                    _("whitelist", "wl_tab_active", count=len(active_nodes)),
                    callback_data="wl_list:active:0",
                    style="primary" if eff_tab == "active" else None,
                    use_custom_emoji=use_custom_emoji,
                ),
                build_rich_button(
                    _("whitelist", "wl_tab_workloads", count=len(workload_nodes)),
                    callback_data="wl_list:workloads:0",
                    style="primary" if eff_tab == "workloads" else None,
                    use_custom_emoji=use_custom_emoji,
                ),
            ],
        )
    )

    cur_page = 0
    total_pages = 1
    if eff_tab == "active":
        page_items, cur_page, total_pages = _paginate_slice(active_nodes, page, 8)
        if page_items:
            blocks.append(
                _build_nodes_rich_table(
                    page_items,
                    _("whitelist", "wl_col_node"),
                    use_custom_emoji=use_custom_emoji,
                )
            )
        else:
            blocks.append(InputRichBlockParagraph(text=_("whitelist", "wl_active_empty")))
    elif eff_tab == "workloads":
        page_items, cur_page, total_pages = _paginate_slice(workload_nodes, page, 8)
        if page_items:
            blocks.append(
                _build_nodes_rich_table(
                    page_items,
                    _("whitelist", "wl_col_workloads"),
                    use_custom_emoji=use_custom_emoji,
                )
            )
        else:
            blocks.append(InputRichBlockParagraph(text=_("whitelist", "wl_workloads_empty")))
    else:
        if system_nodes:
            blocks.append(
                _build_nodes_rich_table(
                    system_nodes,
                    _("whitelist", "wl_col_infra"),
                    use_custom_emoji=use_custom_emoji,
                )
            )
        if workload_nodes:
            page_items, cur_page, total_pages = _paginate_slice(workload_nodes, page, 6)
            blocks.append(
                _build_nodes_rich_table(
                    page_items,
                    _("whitelist", "wl_col_workloads"),
                    use_custom_emoji=use_custom_emoji,
                )
            )

    if total_pages > 1:
        blocks.append(
            build_rich_pagination_block(
                cur_page,
                total_pages,
                lambda p: f"wl_list:{eff_tab}:{p}",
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
                    _("whitelist", "wl_btn_all_rules", count=total_rules),
                    callback_data="wl_all:0",
                    emoji_key="chart",
                    style="primary",
                    use_custom_emoji=use_custom_emoji,
                ),
                build_rich_button(
                    _("whitelist", "wl_btn_trusted_count", count=trusted_count),
                    callback_data="wl_trusted_vmids",
                    emoji_key="globe",
                    use_custom_emoji=use_custom_emoji,
                ),
            ],
        )
    )

    blocks.append(
        build_rich_nav_row(
            refresh_cb=f"wl_list:{eff_tab}:{cur_page}",
            include_menu=True,
            menu_style="primary",
        )
    )

    if InputRichBlockFooter is not None:
        blocks.append(
            InputRichBlockFooter(
                text=_("whitelist", "wl_main_footer", rules=total_rules, nodes=len(active_nodes))
            )
        )

    return InputRichMessage(blocks=blocks)


def build_whitelist_all_rich_message(
    whitelists: Dict[str, Dict[str, List[str]]],
    node_label_func: Callable[[str], str],
    *,
    page: int = 0,
    page_size: int = 12,
    undo_entry: Optional[Dict[str, str]] = None,
    use_custom_emoji: Optional[bool] = None,
) -> Optional[Any]:
    """Строит Rich-карточку всех правил белых списков со встроенным удалением и отменой."""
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

    flat_rules, active_nodes = flatten_whitelist_rules(whitelists, node_label_func)
    page_rules, cur_page, total_pages = _paginate_slice(flat_rules, page, page_size)

    blocks: List[Any] = []
    crumbs = build_rich_breadcrumbs([
        (get_button_text("nav_crumb_menu"), "main_menu"),
        (_("whitelist", "wl_crumb_root"), "whitelist_main"),
        (_("whitelist", "wl_crumb_all"), None),
    ])
    if crumbs is not None:
        blocks.append(crumbs)

    blocks.append(
        InputRichBlockSectionHeading(
            text=[
                build_rich_custom_emoji("chart", use_custom_emoji=use_custom_emoji),
                " ",
                RichTextBold(text=_("whitelist", "wl_all_heading", count=len(flat_rules))),
            ],
            size=4,
        )
    )

    if not page_rules:
        blocks.append(InputRichBlockParagraph(text=_("whitelist", "wl_all_empty_card")))
    else:
        rows: List[List[Any]] = []
        last_node: Optional[str] = None
        for r in page_rules:
            node = r["node"]
            if node != last_node:
                last_node = node
                cb_open = f"wl_view:{node}"
                open_hdr: Any
                if len(cb_open.encode("utf-8")) <= 64:
                    open_hdr = RichTextButton(
                        button=build_rich_button(
                            _("whitelist", "wl_btn_open_node_inline"),
                            callback_data=cb_open,
                            style="link",
                            use_custom_emoji=use_custom_emoji,
                        )
                    )
                else:
                    open_hdr = ""
                rows.append([
                    _rich_cell(RichTextBold(text=r["node_label"]), align="left", is_header=True),
                    _rich_cell(open_hdr, align="right", is_header=True),
                ])

            icon = "🌐 " if r["item_type"] == "ip_ports" else "⚙️ "
            del_btn = build_rich_button(
                _("whitelist", "wl_btn_del_inline"),
                callback_data=f"wl_adel:{cur_page}:{r['token']}",
                emoji_key="trash",
                style="danger",
                use_custom_emoji=use_custom_emoji,
            )
            rows.append([
                _rich_cell([icon, RichTextCode(text=r["item"])], align="left"),
                _rich_cell([RichTextButton(button=del_btn)], align="right"),
            ])

        tbl_kwargs: Dict[str, Any] = {"is_bordered": True, "is_striped": True, "cells": rows}
        if "is_compact" in getattr(InputRichBlockTable, "model_fields", {}):
            tbl_kwargs["is_compact"] = True
        blocks.append(InputRichBlockTable(**tbl_kwargs))

    if total_pages > 1:
        blocks.append(
            build_rich_pagination_block(
                cur_page,
                total_pages,
                lambda p: f"wl_all:{p}",
                page_label=f"{cur_page + 1} / {total_pages}",
                prev_label=get_button_text("nav_btn_back_short"),
                next_label=get_button_text("nav_btn_forward_short"),
            )
        )

    if undo_entry and undo_entry.get("token"):
        raw_item = str(undo_entry.get("item") or "")
        short_item = raw_item if len(raw_item) <= 22 else f"{raw_item[:19]}…"
        blocks.append(
            InputRichBlockButtons(
                align="center",
                buttons=[
                    build_rich_button(
                        _("whitelist", "wl_btn_undo_delete", item=short_item),
                        callback_data=f"wl_aundo:{cur_page}:{undo_entry['token']}",
                        emoji_key="refresh",
                        style="success",
                        use_custom_emoji=use_custom_emoji,
                    )
                ],
            )
        )

    blocks.append(
        build_rich_nav_row(
            refresh_cb=f"wl_all:{cur_page}",
            back_cb="whitelist_main",
            back_text=_("whitelist", "btn_back_to_nodes_short"),
            include_menu=True,
            menu_style="primary",
        )
    )

    if InputRichBlockFooter is not None:
        blocks.append(
            InputRichBlockFooter(
                text=_("whitelist", "wl_all_footer", rules=len(flat_rules), nodes=active_nodes)
            )
        )

    return InputRichMessage(blocks=blocks)


def build_whitelist_all_fallback_keyboard(
    whitelists: Dict[str, Dict[str, List[str]]],
    node_label_func: Callable[[str], str],
    *,
    page: int = 0,
    page_size: int = 12,
    undo_entry: Optional[Dict[str, str]] = None,
) -> Any:
    """Формирует fallback InlineKeyboardMarkup с кнопками удаления и пагинации для wl_view_all."""
    from aiogram.types import InlineKeyboardMarkup
    from core.messages.keyboards import get_button_text
    from core.navigation import build_inline_nav_rows, build_inline_pagination_row
    from core.rich import build_inline_button

    flat_rules, _active_nodes = flatten_whitelist_rules(whitelists, node_label_func)
    page_rules, cur_page, total_pages = _paginate_slice(flat_rules, page, page_size)

    rows: List[List[Any]] = []
    if undo_entry and undo_entry.get("token"):
        raw_item = str(undo_entry.get("item") or "")
        short_item = raw_item if len(raw_item) <= 22 else f"{raw_item[:19]}…"
        rows.append([
            build_inline_button(
                _("whitelist", "wl_btn_undo_delete", item=short_item),
                callback_data=f"wl_aundo:{cur_page}:{undo_entry['token']}",
                emoji_key="refresh",
                style="success",
            )
        ])

    for r in page_rules:
        short_node = r["node_label"]
        if len(short_node) > 18:
            short_node = f"{short_node[:16]}…"
        rows.append([
            build_inline_button(
                _("whitelist", "wl_btn_del_fallback", item=r["item"], node=short_node),
                callback_data=f"wl_adel:{cur_page}:{r['token']}",
                emoji_key="trash",
                style="danger",
            )
        ])

    if total_pages > 1:
        rows.append(
            build_inline_pagination_row(
                cur_page,
                total_pages,
                lambda p: f"wl_all:{p}",
                page_label=f"{cur_page + 1}/{total_pages}",
                prev_label=get_button_text("nav_btn_back_short"),
                next_label=get_button_text("nav_btn_forward_short"),
            )
        )

    rows.extend(
        build_inline_nav_rows(
            refresh_cb=f"wl_all:{cur_page}",
            back_cb="whitelist_main",
            back_text=_("whitelist", "btn_back_to_nodes"),
        )
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)

