# bot/core/messages/ansible.py
"""
Шаблоны сообщений и карточек для модуля Ansible с поддержкой i18n.
"""

import html
from typing import Any, List, Optional, Sequence, Tuple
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

