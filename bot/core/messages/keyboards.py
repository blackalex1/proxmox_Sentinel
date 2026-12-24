# bot/core/messages/keyboards.py
"""Шаблоны общих UI-сообщений, главного меню, справки и общих кнопок с поддержкой i18n."""

import html
from core.config import settings
from core.messages.i18n import _, get_all_locale_values


def get_button_text(key: str, **kwargs) -> str:
    """Возвращает локализованный текст кнопки из namespace `keyboards`."""
    return _("keyboards", key, **kwargs)


def get_reply_button_triggers(key: str) -> set[str]:
    """Возвращает набор всех локализованных вариантов текста reply-кнопки (с эмодзи и без)."""
    raw_values = get_all_locale_values("keyboards", key)
    triggers: set[str] = set()
    for val in raw_values:
        triggers.add(val)
        parts = val.strip().split(None, 1)
        if len(parts) == 2 and not parts[0][0].isalnum():
            triggers.add(parts[1].strip())
    return triggers


def _get_main_menu_ips() -> tuple[str, str]:
    """Возвращает экранированные строки адресов PVE и VPS для главного меню."""
    not_configured = _("keyboards", "not_configured")
    pve_ips = settings.get_proxmox_host_ips()
    pve_ip = ", ".join(pve_ips) if pve_ips else (settings.proxmox_host.split(":")[0] if settings.proxmox_host else not_configured)
    vps_ip = settings.remote_server_ip if settings.remote_server_ip else not_configured
    return html.escape(str(pve_ip)), html.escape(str(vps_ip))


def get_main_menu_text() -> str:
    """Формирует текст главного меню панели управления."""
    pve_ip, vps_ip = _get_main_menu_ips()
    return _(
        "keyboards",
        "main_menu_text",
        pve_ip=pve_ip,
        vps_ip=vps_ip,
    )


def get_main_menu_hosts_summary() -> str:
    """Возвращает краткую строку адресов PVE и VPS для Rich Dashboard."""
    pve_ip, vps_ip = _get_main_menu_ips()
    return _("keyboards", "menu_hosts_summary", pve_ip=pve_ip, vps_ip=vps_ip)


def get_help_text() -> str:
    """Возвращает текст справки по командам."""
    return _("keyboards", "help_text")


def get_welcome_message_text() -> str:
    """Возвращает приветственное сообщение."""
    return _("keyboards", "welcome_message")


def get_id_message_text(user_id: int, chat_id: int) -> str:
    """Возвращает сообщение с Telegram ID пользователя и чата."""
    return _("keyboards", "id_message", user_id=user_id, chat_id=chat_id)


def get_clear_outbox_text(dropped_count: int) -> str:
    """Возвращает подтверждение очистки отложенной очереди сообщений."""
    return _("keyboards", "clear_outbox_done", count=dropped_count)


def get_outbox_queue_tag(idx: int, total_count: int, markdown: bool = False) -> str:
    """Возвращает локализованную метку отложенного сообщения."""
    key = "outbox_delayed_tag_md" if markdown else "outbox_delayed_tag"
    return _("keyboards", key, idx=idx, total=total_count)
