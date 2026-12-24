# bot/core/messages/whitelist.py
"""Шаблоны сообщений для белых списков Aegis IPS на Rich HTML таблицах с поддержкой i18n."""

import html
from core.messages.i18n import _, get_all_locale_values


def get_whitelist_text(key: str, **kwargs) -> str:
    """Возвращает локализованный текст или подпись кнопки из namespace `whitelist`."""
    return _("whitelist", key, **kwargs)


def is_trusted_lxc_menu_text(text: str) -> bool:
    """Проверяет по локализованному заголовку, открыто ли меню доверенных LXC."""
    if not text:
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
        for host_tag, vmid, name in trusted_items:
            name_part = f" ({html.escape(str(name))})" if name else ""
            text += _(
                "whitelist",
                "trusted_item_line",
                host_tag=html.escape(host_tag),
                vmid=vmid,
                name=name_part,
            )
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

