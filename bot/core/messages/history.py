# bot/core/messages/history.py
"""Шаблоны сообщений и кнопок для истории VPN-подключений с поддержкой i18n."""

import datetime
import html
from typing import Any, Dict, List

from core.messages.i18n import _
from core.sys_utils import format_bytes


def format_session_duration(duration_sec: int | None = None) -> str:
    """Форматирует длительность VPN-сессии в активной локали."""
    if duration_sec is None:
        return _("history", "duration_unknown")
    if duration_sec < 60:
        return _("history", "duration_sec", sec=duration_sec)
    if duration_sec < 3600:
        return _("history", "duration_min_sec", minutes=duration_sec // 60, sec=duration_sec % 60)
    return _("history", "duration_hour_min", hours=duration_sec // 3600, minutes=(duration_sec % 3600) // 60)


def get_history_btn_text(key: str, **kwargs) -> str:
    """Возвращает локализованный текст кнопки из namespace `history`."""
    return _("history", key, **kwargs)


def get_history_user_btn_text(username: str, total_sessions: int) -> str:
    """Возвращает текст кнопки пользователя в меню выбора истории VPN."""
    return _("history", "user_btn_label", username=username, total_sessions=total_sessions)


def get_history_select_empty_text() -> str:
    """Возвращает сообщение о пустой истории подключений."""
    return f"{_('history', 'title_main')}\n\n{_('history', 'empty_history')}"


def get_history_select_text() -> str:
    """Возвращает заголовок выбора пользователя истории VPN."""
    return (
        f"{_('history', 'title_main')}\n"
        f"━━━━━━━━━━━━━━━━━━━━━━━━\n"
        f"{_('history', 'select_user_desc')}"
    )


def get_history_empty_user_text(username: str) -> str:
    """Возвращает сообщение об отсутствии сессий конкретного пользователя."""
    return (
        f"{_('history', 'user_title', username=html.escape(str(username)))}\n\n"
        f"{_('history', 'empty_user_history')}"
    )


def get_history_user_page_text(
    username: str,
    ip_rows: List[Dict[str, Any]],
    page_sessions: List[Dict[str, Any]],
    page: int,
    total_pages: int,
    total_sessions: int,
    offset: int,
) -> str:
    """Формирует страницу истории сессий конкретного пользователя."""
    ip_summary_lines = [_("history", "used_ips_header")]
    for idx, row in enumerate(ip_rows):
        char = "└─" if idx == len(ip_rows) - 1 else "├─"
        ip_summary_lines.append(
            _("history", "used_ips_line", char=char, ip=html.escape(str(row["ip"])), count=row["cnt"])
        )

    safe_username = html.escape(str(username))
    lines = [
        _("history", "session_history_title", username=safe_username),
        "━━━━━━━━━━━━━━━━━━━━━━━━",
        _("history", "label_user", username=safe_username),
        "\n".join(ip_summary_lines),
        _("history", "label_page", page=page + 1, total=total_pages),
        _("history", "label_total_sessions", total=total_sessions),
        "━━━━━━━━━━━━━━━━━━━━━━━━\n",
    ]

    for idx, s in enumerate(page_sessions):
        session_num = total_sessions - (offset + idx)
        try:
            conn_dt = datetime.datetime.strptime(s["connect_time"], "%Y-%m-%d %H:%M:%S")
            conn_str = conn_dt.strftime("%d.%m %H:%M:%S")
        except Exception:
            conn_str = str(s.get("connect_time", ""))

        disc_str = _("history", "status_active")
        if s.get("disconnect_time"):
            try:
                disc_dt = datetime.datetime.strptime(s["disconnect_time"], "%Y-%m-%d %H:%M:%S")
                disc_str = disc_dt.strftime("%d.%m %H:%M:%S")
            except Exception:
                disc_str = str(s["disconnect_time"])

        duration = s.get("duration") or _("history", "status_active")
        if duration in ("активна", "active"):
            duration = _("history", "status_active")

        status_emoji = "🟢" if s.get("disconnect_time") is None else "⚪"
        ip_warning = _("history", "ip_warning_new") if s.get("is_new_ip") else ""
        download = format_bytes(s.get("download_bytes", 0))
        upload = format_bytes(s.get("upload_bytes", 0))

        lines.append(
            f"{status_emoji} {_('history', 'session_header', session_num=session_num)}\n"
            f"   ├─ <b>{_('history', 'session_ip')}</b> <code>{html.escape(str(s['ip']))}</code>{ip_warning}\n"
            f"   ├─ <b>{_('history', 'session_login')}</b> <code>{html.escape(str(conn_str))}</code>\n"
            f"   ├─ <b>{_('history', 'session_logout')}</b> <code>{html.escape(str(disc_str))}</code>\n"
            f"   ├─ <b>{_('history', 'session_traffic')}</b> 📥 <code>{html.escape(str(download))}</code> | 📤 <code>{html.escape(str(upload))}</code>\n"
            f"   └─ <b>{_('history', 'session_duration')}</b> <code>{html.escape(str(duration))}</code>\n"
        )

    return "\n".join(lines)


def get_history_clear_confirm_text() -> str:
    """Возвращает текст подтверждения очистки истории VPN."""
    return _("history", "clear_confirm_desc")


def get_history_clear_success_text() -> str:
    """Возвращает текст успешной очистки истории VPN."""
    return _("history", "clear_success")
