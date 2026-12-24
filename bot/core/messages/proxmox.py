# bot/core/messages/proxmox.py
"""Шаблоны сообщений, карточек, логов и кнопок для Proxmox VE с поддержкой i18n."""

import html
from typing import Any, Dict, Iterable

from core.messages.i18n import _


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


def get_proxmox_host_status_text(display_node: str, status_data: Dict[str, Any]) -> str:
    """Формирует карточку состояния хоста Proxmox VE."""
    cpu_data = status_data.get("cpuinfo") or {}
    cpu_count = cpu_data.get("cpus", 1)
    cpu = (status_data.get("cpu") or 0) * 100

    memory_data = status_data.get("memory") or {}
    mem = (memory_data.get("used") or 0) / (1024**3)
    maxmem = (memory_data.get("total") or 1) / (1024**3)

    uptime = int(status_data.get("uptime") or 0)
    hours, remainder = divmod(uptime, 3600)
    minutes, seconds = divmod(remainder, 60)
    uptime_str = _("proxmox", "uptime_format", hours=hours, minutes=minutes, seconds=seconds)

    pve_version = html.escape(str(status_data.get("pveversion", "Unknown")))
    status_online = _("proxmox", "status_online_host")

    return (
        f"{_('proxmox', 'status_host_title', node_name=html.escape(str(display_node)))}"
        f"{_('proxmox', 'status_label')}: {status_online}\n"
        f"{_('proxmox', 'version_label')}: <code>{pve_version}</code>\n"
        f"{_('proxmox', 'cpu_cores_label')}: {cpu_count}\n"
        f"{_('proxmox', 'cpu_load_label')}: {cpu:.1f}%\n"
        f"{_('proxmox', 'ram_usage_label')}: {mem:.1f} / {maxmem:.1f} GB\n"
        f"{_('proxmox', 'uptime_label')}: {uptime_str}"
    )


def get_proxmox_vm_status_text(vmid: Any, vm_type: str, status_data: Dict[str, Any]) -> str:
    """Формирует карточку состояния ВМ или LXC контейнера."""
    is_running = status_data.get("status") == "running"
    status_text = _("proxmox", "status_online_vm") if is_running else _("proxmox", "status_offline_vm")

    cpu = (status_data.get("cpu") or 0) * 100
    mem = (status_data.get("mem") or 0) / (1024**3)
    maxmem = (status_data.get("maxmem") or 1) / (1024**3)
    uptime = int(status_data.get("uptime") or 0)

    hours, remainder = divmod(uptime, 3600)
    minutes, seconds = divmod(remainder, 60)

    if is_running:
        uptime_str = _("proxmox", "uptime_format", hours=hours, minutes=minutes, seconds=seconds)
    else:
        uptime_str = _("proxmox", "uptime_format", hours=0, minutes=0, seconds=0)

    vm_name = html.escape(str(status_data.get("name", "Unknown")))
    return (
        f"{_('proxmox', 'status_vm_title', vmid=html.escape(str(vmid)), name=vm_name)}"
        f"{_('proxmox', 'status_label')}: {status_text}\n"
        f"{_('proxmox', 'type_label')}: {html.escape(vm_type.upper())}\n"
        f"CPU: {cpu:.1f}%\n"
        f"RAM: {mem:.1f} / {maxmem:.1f} GB\n"
        f"{_('proxmox', 'uptime_label')}: {uptime_str}"
    )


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
