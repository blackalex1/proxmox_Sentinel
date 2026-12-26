import datetime
import ipaddress
import logging
from aiogram.types import InlineKeyboardMarkup
from core.config import settings
from core.rich import build_inline_button, build_copy_inline_button
from core.sender import send_alert_to_admins
from core.messages.router import get_router_autoblock_alert, get_router_port_alert, get_router_text
from core.runtime_state import GoSyncedThrottleDict, lxc_alert_throttle
from modules.router.router import ban_router_ip
from .parser import parse_router_conntrack_line, parse_router_iptables_line
from .helpers import check_is_bot_or_admin


import time as pytime

_active_banning_ips = set()
_recent_autobans = GoSyncedThrottleDict(("router_autoban",))


def _prune_recent_autobans(now_ts: float, ttl: float = 300.0, max_size: int = 2000) -> None:
    if len(_recent_autobans) <= max_size and not _recent_autobans:
        return
    expired = [k for k, ts in _recent_autobans.items() if now_ts - ts > ttl]
    for k in expired:
        _recent_autobans.pop(k, None)
    while len(_recent_autobans) > max_size:
        oldest_key = min(_recent_autobans, key=_recent_autobans.get)
        _recent_autobans.pop(oldest_key, None)


def _build_router_alert_keyboard(
    src_ip: str,
    dst_port: int,
    proto: str,
    *,
    blocked: bool,
) -> InlineKeyboardMarkup:
    """Формирует семантическую inline-клавиатуру (Variant 1) для алертов безопасности роутера."""
    proto_norm = proto.lower()
    has_port = int(dst_port or 0) > 0
    primary_btn = (
        build_inline_button(
            get_router_text("btn_unblock_ip_router"),
            callback_data=f"router_unblock:{src_ip}",
            style="success",
            emoji_key="green",
        )
        if blocked
        else build_inline_button(
            get_router_text("btn_block_ip_router"),
            callback_data=f"router_block:{src_ip}",
            style="danger",
        )
    )
    copy_btn = build_copy_inline_button(
        get_router_text("btn_copy_ip"),
        src_ip,
        fallback_callback=f"copy:ip:{src_ip}",
    )
    allow_all_btn = build_inline_button(
        get_router_text("btn_allow_all_alert"),
        callback_data=f"r_al_alert:{src_ip}:0:all",
        style="primary",
        emoji_key="globe",
    )

    if blocked:
        buttons = []
        row1 = [primary_btn]
        if has_port:
            row1.append(
                build_inline_button(
                    get_router_text("btn_allow_port_alert", port=dst_port),
                    callback_data=f"r_al_alert:{src_ip}:{dst_port}:{proto_norm}",
                    style="primary",
                    emoji_key="green",
                )
            )
        buttons.append(row1)
        buttons.append([allow_all_btn])
        buttons.append([copy_btn])
        return InlineKeyboardMarkup(inline_keyboard=buttons)

    buttons = []
    row1 = [primary_btn]
    if has_port:
        row1.append(
            build_inline_button(
                get_router_text("btn_block_port_alert", port=dst_port),
                callback_data=f"r_bl_alert:{src_ip}:{dst_port}:{proto_norm}",
                style="danger",
                emoji_key="lock",
            )
        )
    buttons.append(row1)

    row2 = []
    if has_port:
        row2.append(
            build_inline_button(
                get_router_text("btn_allow_port_alert", port=dst_port),
                callback_data=f"r_al_alert:{src_ip}:{dst_port}:{proto_norm}",
                style="success",
                emoji_key="green",
            )
        )
    row2.append(copy_btn)
    buttons.append(row2)
    buttons.append([allow_all_btn])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


_DEFAULT_IGNORED_NETBIOS_UDP_PORTS = frozenset({137, 138})


def _is_broadcast_or_multicast_ip(ip_str: str) -> bool:
    """Returns True for broadcast, multicast, or unspecified destination IPs."""
    trimmed = str(ip_str or "").strip().strip("[]")
    if not trimmed:
        return False
    if trimmed in ("255.255.255.255", "0.0.0.0", "::"):
        return True
    try:
        addr = ipaddress.ip_address(trimmed.split("%", 1)[0])
    except ValueError:
        return False
    if addr.is_unspecified or addr.is_multicast:
        return True
    if addr.version == 4 and addr.packed[-1] == 255 and (addr.is_private or addr.is_link_local):
        return True
    return False


async def _process_router_event(event_type: str, event: dict):
    """Общий обработчик сетевых событий роутера с поведенческим анализом от Go-ядра."""
    src_ip = event['src_ip']
    src_port = event['src_port']
    dst_host = event['dst_host']
    dst_port = event['dst_port']
    proto = event['proto']

    # Ядро sentinel-core выполняет поведенческий анализ (сканирование, брутфорс, эксплойт-порты)
    is_threat = event.get('is_threat', False)
    should_autoban = event.get('should_autoban', False)
    reason = event.get('reason') or get_router_text("alert_port_reason", port=dst_port, proto=proto)

    if not is_threat:
        return

    if _is_broadcast_or_multicast_ip(dst_host):
        return

    proto_upper = str(proto or "").strip().upper()
    if proto_upper == "UDP" and int(dst_port) in _DEFAULT_IGNORED_NETBIOS_UDP_PORTS:
        if int(dst_port) not in settings.get_router_sensitive_ports():
            return

    # Защита от параллельного запуска нескольких банов/проверок одного IP между воркерами через await
    if src_ip in _active_banning_ips:
        return

    _active_banning_ips.add(src_ip)
    try:
        # Проверяем, разрешен ли данный порт клиенту роутера в таблице разрешений или в белом списке
        from core.db import is_router_port_allowed, is_whitelisted
        if await is_router_port_allowed(src_ip, dst_port, proto):
            logging.info("[Router IPS] Port %s/%s is explicitly allowed for client %s, ignoring event.", dst_port, proto, src_ip)
            return
        if await is_whitelisted("router", ip=src_ip, port=dst_port) or await is_whitelisted("router", ip=dst_host, port=dst_port):
            logging.info("[Router IPS] Connection %s -> %s:%s is whitelisted on router/global node, ignoring.", src_ip, dst_host, dst_port)
            return

        # Проверяем, заблокирован ли уже этот IP полностью или точечно для этого порта на роутере
        from core.db import execute_read_one
        full_ban = await execute_read_one("SELECT 1 FROM temp_bans WHERE server_ip = 'router' AND dst_ip = ?", (src_ip,))
        if full_ban:
            return
        port_ban = await execute_read_one("SELECT 1 FROM temp_port_bans WHERE server_ip = 'router' AND client_ip = ? AND port = ? AND protocol = ?", (src_ip, dst_port, proto.lower()))
        if port_ban:
            return

        # Проверяем системные процессы самого бота на хосте (чтобы бот не блокировал свои SSH-опросы роутера/серверов)
        if await check_is_bot_or_admin(src_ip, src_port, dst_host, dst_port):
            return

        curr_time = pytime.time()
        _prune_recent_autobans(curr_time)

        # 1. Автоматический бан при подтвержденной угрозе от ядра с защитой от гонки потоков
        if settings.router_monitor_enable and settings.router_auto_ban and should_autoban:
            from core import sentinel_core_bridge
            ab_res = sentinel_core_bridge.evaluate_alert_throttle("router_autoban", src_ip, "", cooldown_sec=15)
            if ab_res is not None:
                if not ab_res.get("allowed", True):
                    return
            elif curr_time - _recent_autobans.get(src_ip, 0) < 15:
                return
            success, desc = await ban_router_ip(src_ip, reason=reason)
            if success:
                _recent_autobans[src_ip] = curr_time
                timestamp = datetime.datetime.now().strftime("%H:%M:%S")
                msg = get_router_autoblock_alert(src_ip, dst_host, dst_port, proto, timestamp)
                kb = _build_router_alert_keyboard(src_ip, dst_port, proto, blocked=True)

                await send_alert_to_admins(msg, parse_mode="markdown", reply_markup=kb)
                logging.warning("router_ips_device_automatically_banned_on_router", src_ip)
                return
    finally:
        _active_banning_ips.discard(src_ip)

    # 2. Троттлинг предупреждений через Go AlertThrottleManager (с fallback на lxc_alert_throttle)
    curr_time = pytime.time()
    from core import sentinel_core_bridge
    th_res = sentinel_core_bridge.evaluate_alert_throttle(
        "router",
        f"{src_ip}|{dst_host}|{dst_port}",
        "",
        cooldown_sec=15,
    )
    if th_res is not None:
        if not th_res.get("allowed", True):
            return
    else:
        throttle_key = (f"router_{src_ip}", 'threat', 'sensitive_port', dst_host, dst_port)
        last_alert = lxc_alert_throttle.get(throttle_key, 0)
        if curr_time - last_alert < 15:
            return
        lxc_alert_throttle[throttle_key] = curr_time

    kb = _build_router_alert_keyboard(src_ip, dst_port, proto, blocked=False) if settings.router_monitor_enable else None
    timestamp = datetime.datetime.now().strftime("%H:%M:%S")
    msg = get_router_port_alert(event_type, proto, src_ip, src_port, dst_host, dst_port, timestamp)

    await send_alert_to_admins(msg, parse_mode="markdown", reply_markup=kb)
    logging.warning(f"router_ips_{event_type.lower()}_device_accessed_sensitive_port", src_ip, dst_host, dst_port)


async def handle_router_iptables_log_line(line: str):
    """Обрабатывает распарсенную лог-строку iptables/nftables от роутера через Go-ядро."""
    try:
        event = parse_router_iptables_line(line)
        if not event:
            return
        await _process_router_event("IPTables", event)
    except Exception as e:
        logging.error("error_processing_router_iptables_log", e)


async def handle_router_conntrack_log_line(line: str):
    """Обрабатывает распарсенную строку conntrack от роутера через Go-ядро."""
    try:
        event = parse_router_conntrack_line(line)
        if not event:
            return
        await _process_router_event("Conntrack", event)
    except Exception as e:
        logging.error("error_processing_router_conntrack_log", e)

