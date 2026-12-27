import asyncio
import datetime
import logging
import os
import re
import shutil
import time
from collections import deque

from core.config import settings
from core.remote_ssh import (
    build_ssh_tailer_cmd,
    get_active_ssh_client_ports,
    get_ssh_base_cmd,
    get_ssh_key_fingerprints,
    normalize_ssh_fingerprint,
)
from core.runtime_state import (
    has_active_or_recent_ansible_run,
    is_ansible_target_active,
    is_recent_bot_port,
    record_bot_port,
)
from modules.proxmox.api import proxmox_manager
from modules.proxmox.monitor.remote.watcher import is_ssh_port_open
from .state import lxc_auth_history, lxc_name_cache, lxc_state_cache, auth_tailers, vm_type_cache
from .utils import LogTailer, send_alert_to_admins
from core.messages.auth import get_auth_text

# rolling-буфер для дедупликации закрытия SSH сессий: (state_key, key_type, value, timestamp)
recent_closed_events = deque(maxlen=200)
# Трекер подавленных SSH-сессий самого бота и сессий, по которым уже отправлен алерт:
# (state_key, ip, port, user, expires_at)
_suppressed_bot_ssh_sessions = deque(maxlen=500)
_alerted_ssh_sessions = deque(maxlen=200)
_BOT_SSH_SESSION_TTL = 86400.0
_RAPID_TAILER_MIN_UPTIME_SEC = 5.0
_TAILER_BACKOFF_STEPS = (30.0, 60.0, 120.0, 300.0)
_REMOTE_PVEDAEMON_PROBE_TTL = 900.0
_remote_pvedaemon_probe_cache: dict[str, tuple[bool, float]] = {}


async def _remote_node_needs_pvedaemon_tailer(hid: str, ssh_server: dict) -> bool:
    """Проверяет на удалённой PVE-ноде наличие auth-файлов и journalctl для запуска отдельного pvedaemon-тайлера."""
    now = time.monotonic()
    cached = _remote_pvedaemon_probe_cache.get(hid)
    if cached is not None and (now - cached[1]) < _REMOTE_PVEDAEMON_PROBE_TTL:
        return cached[0]

    from core.remote_ssh import run_remote_ssh_cmd

    probe_sh = (
        "if ([ -f /var/log/auth.log ] || [ -f /var/log/secure ]) "
        "&& command -v journalctl >/dev/null 2>&1; then echo YES; else echo NO; fi"
    )
    ok, stdout, _ = await run_remote_ssh_cmd(ssh_server, ["sh", "-c", probe_sh], timeout=10.0)
    if not ok:
        return False
    needed = stdout.strip() == "YES"
    _remote_pvedaemon_probe_cache[hid] = (needed, now)
    return needed


def _match_tracked_session(buf: deque, s_key, ip: str, port: int, user: str, pid: int = 0) -> bool:
    now = time.monotonic()
    pid_tag = f"__pid__:{int(pid)}" if pid else ""
    for b_skey, b_ip, b_port, b_user, exp in list(buf):
        if exp < now:
            continue
        if b_skey != s_key or b_user != user:
            continue
        if pid_tag and b_ip == pid_tag:
            return True
        if ip and b_ip == ip and (port == 0 or b_port == 0 or b_port == port):
            return True
    return False


def _record_tracked_session(buf: deque, s_key, ip: str, port: int, user: str, pid: int = 0) -> None:
    exp = time.monotonic() + _BOT_SSH_SESSION_TTL
    if ip:
        buf.append((s_key, ip, int(port or 0), user, exp))
    if pid:
        buf.append((s_key, f"__pid__:{int(pid)}", 0, user, exp))


async def _is_bot_pve_ssh_event(
    client,
    hid: str,
    vmid: int,
    s_key,
    host_ip: str,
    ssh_ip: str,
    event: dict,
    container_name: str = "",
) -> bool:
    """
    Проверяет, является ли SSH_LOGIN / SSH_LOGOUT на хосте PVE (vmid=0) или в LXC (vmid!=0)
    собственным подключением контроллер-бота (мониторинг или активный запуск Ansible).
    """
    ev_type = event.get("type")
    if ev_type not in ("SUCCESS", "CLOSE"):
        return False

    ip = str(event.get("ip") or "").strip()
    user = str(event.get("user") or "").strip()
    if ip == "WEB_GUI" or not user:
        return False

    try:
        port = int(event.get("port") or 0)
    except (TypeError, ValueError):
        port = 0
    try:
        pid = int(event.get("pid") or 0)
    except (TypeError, ValueError):
        pid = 0

    is_host = int(vmid) == 0
    playbooks_dir = settings.get_ansible_playbooks_dir()
    from modules.ansible.handlers.setup_common import get_ansible_ssh_context, resolve_lxc_ansible_ip
    ansible_users, ansible_key_fps = get_ansible_ssh_context(playbooks_dir)
    is_ansible_user = user in ansible_users and user != "root"

    target_name = container_name or lxc_name_cache.get(s_key, "")
    if is_host:
        target_ip = ssh_ip or host_ip
        host_target_candidates = [c for c in (target_ip, host_ip, ssh_ip, "127.0.0.1") if c]
    else:
        target_ip = resolve_lxc_ansible_ip(playbooks_dir, target_name)
        host_target_candidates = [target_ip] if target_ip else []

    ansible_run_active = any(is_ansible_target_active(c) for c in host_target_candidates)
    if not ansible_run_active and not is_host and has_active_or_recent_ansible_run():
        ansible_run_active = True

    # Строка pam_unix "session closed for user ..." может не содержать IP и порт — проверяем по PID и user
    if not ip:
        if ev_type != "CLOSE":
            return False
        if _match_tracked_session(_alerted_ssh_sessions, s_key, "", 0, user, pid=pid):
            return False
        if pid and _match_tracked_session(_suppressed_bot_ssh_sessions, s_key, "", 0, user, pid=pid):
            return True
        if is_ansible_user and ansible_run_active:
            return True
        return False

    from .traffic.watcher import _get_controller_host_ips
    controller_ips = set(_get_controller_host_ips()) | {"127.0.0.1", "::1"}
    if ip not in controller_ips:
        if ev_type == "SUCCESS":
            _record_tracked_session(_alerted_ssh_sessions, s_key, ip, port, user, pid=pid)
        return False

    matching_srvs = []
    if is_host:
        ssh_servers = []
        if client and isinstance(getattr(client, "ssh_server", None), dict):
            ssh_servers.append(client.ssh_server)
        for cfg in settings.get_proxmox_hosts():
            srv = cfg.get("ssh_server")
            if isinstance(srv, dict) and srv not in ssh_servers:
                srv_ip = settings._extract_ip_from_host(str(srv.get("ip") or ""))
                if not (host_ip or ssh_ip) or srv_ip in (host_ip, ssh_ip):
                    ssh_servers.append(srv)

        matching_srvs = [
            srv for srv in ssh_servers
            if str(srv.get("user") or "").strip() == user
        ]

    if not matching_srvs and not is_ansible_user:
        if ev_type == "SUCCESS":
            _record_tracked_session(_alerted_ssh_sessions, s_key, ip, port, user, pid=pid)
        return False

    if ev_type == "CLOSE":
        if _match_tracked_session(_alerted_ssh_sessions, s_key, ip, port, user, pid=pid):
            return False
        if _match_tracked_session(_suppressed_bot_ssh_sessions, s_key, ip, port, user, pid=pid):
            return True
        # Fallback на случай, если соединение открылось до перезапуска процесса бота или старта tailer
        if port > 0 and (is_recent_bot_port(port) or port in get_active_ssh_client_ports()):
            return True
        if matching_srvs and any(bool(get_ssh_key_fingerprints(srv.get("key"))) for srv in matching_srvs):
            return True
        if is_ansible_user and ansible_run_active:
            return True
        return False

    # ev_type == "SUCCESS" (SSH_LOGIN)
    fp_norm = normalize_ssh_fingerprint(event.get("fingerprint"))
    verified = False

    if matching_srvs:
        known_fps: set[str] = set()
        for srv in matching_srvs:
            known_fps.update(get_ssh_key_fingerprints(srv.get("key")))

        if fp_norm and known_fps:
            verified = fp_norm in known_fps
        else:
            pve_target = ssh_ip or host_ip or next((str(s.get("ip") or "") for s in matching_srvs if s.get("ip")), "")
            if port > 0 and (is_recent_bot_port(port) or port in get_active_ssh_client_ports()):
                verified = True
            elif port > 0 and pve_target:
                from core.sys_utils import is_local_bot_process
                verified = await is_local_bot_process(port, pve_target)

    if not verified and is_ansible_user:
        if fp_norm and ansible_key_fps and fp_norm in ansible_key_fps:
            verified = True
        elif port > 0 and (is_recent_bot_port(port) or port in get_active_ssh_client_ports()):
            verified = True
        elif port > 0:
            from core.sys_utils import is_local_bot_process
            verified = await is_local_bot_process(port, target_ip or None)

        if not verified and ansible_run_active:
            verified = True

    if verified:
        if port > 0:
            record_bot_port(port)
        _record_tracked_session(_suppressed_bot_ssh_sessions, s_key, ip, port, user, pid=pid)
        return True

    _record_tracked_session(_alerted_ssh_sessions, s_key, ip, port, user, pid=pid)
    return False

def find_auth_log_path(vmid):
    """Определение пути к файлу логов авторизации контейнера на хосте (если они пишутся в файл)."""
    rootfs = f"/var/lib/lxc/{vmid}/rootfs"
    possible_paths = [
        f"{rootfs}/var/log/auth.log",
        f"{rootfs}/var/log/secure",
        f"{rootfs}/var/log/messages"
    ]
    for p in possible_paths:
        if os.path.exists(p):
            return p
    return None


def _build_local_host_auth_tailer(host_id: str, host_label: str = None):
    """Создает локальный LogTailer для аутентификации хоста Proxmox VE (vmid=0)."""
    host_log = None
    for p in ["/var/log/auth.log", "/var/log/secure"]:
        if os.path.exists(p):
            host_log = p
            break

    if host_log:
        tailer = LogTailer(host_log, handle_auth_log_line, 0, host_id=host_id, host_label=host_label)
        return tailer, ("started_file_tracking_host_auth_logs", host_log)

    cmd = ["journalctl", "-f", "-n", "0"]
    if shutil.which("stdbuf"):
        cmd = ["stdbuf", "-oL"] + cmd
    tailer = LogTailer(cmd, handle_auth_log_line, 0, host_id=host_id, host_label=host_label)
    return tailer, ("host_authorization_log_tracking_via_journalctl",)


def _build_local_pvedaemon_tailer(host_id: str, host_label: str = None):
    """Создает дополнительный локальный LogTailer для pvedaemon при чтении auth.log."""
    if not shutil.which("journalctl"):
        return None
    cmd = ["journalctl", "-t", "pvedaemon", "-f", "-n", "0"]
    if shutil.which("stdbuf"):
        cmd = ["stdbuf", "-oL"] + cmd
    return LogTailer(cmd, handle_auth_log_line, 0, host_id=host_id, host_label=host_label)


def _build_lxc_auth_journal_sh() -> str:
    """Возвращает shell-скрипт для чтения auth-логов внутри LXC контейнера."""
    return (
        "if [ -f /var/log/auth.log ]; then exec tail -n 0 -F /var/log/auth.log; "
        "elif [ -f /var/log/secure ]; then exec tail -n 0 -F /var/log/secure; "
        "elif command -v journalctl >/dev/null 2>&1; then "
        "if command -v stdbuf >/dev/null 2>&1; then exec stdbuf -oL journalctl -f -n 0; "
        "else exec journalctl -f -n 0; fi; "
        "else sleep 300; fi"
    )


async def handle_auth_log_line(line, vmid, host_id: str = "local", host_label: str = None):
    """Парсинг логов аутентификации контейнера/хоста и отправка алертов."""
    try:
        client = proxmox_manager.get_client(host_id)
        hid = client.host_id if client else (host_id or "local")
        s_key = proxmox_manager.state_key(hid, vmid)
        effective_label = host_label
        if effective_label is None and proxmox_manager.has_multiple_hosts() and client:
            effective_label = client.display_name

        host_ip = ""
        ssh_ip = ""
        if client:
            raw_host = getattr(client, "ssh_host", None) or getattr(client, "host", "") or ""
            if raw_host:
                host_ip = settings._extract_ip_from_host(str(raw_host))
            raw_ssh_host = (getattr(client, "ssh_server", None) or {}).get("ip") or ""
            if raw_ssh_host:
                ssh_ip = settings._extract_ip_from_host(str(raw_ssh_host))

        default_name = (
            f"{get_auth_text('host_word')} {effective_label}" if (int(vmid) == 0 and effective_label)
            else (get_auth_text("host_pve_default") if int(vmid) == 0 else "Unknown")
        )
        container_name = proxmox_manager.resolve_lxc_display_name(
            hid,
            vmid,
            default=default_name,
            strip_host_prefix=True,
            host_label=effective_label,
            name_cache=lxc_name_cache,
        )

        timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        from .auth_parser import parse_auth_line
        from core.remote_ssh import sudo_host_context
        with sudo_host_context([h for h in (host_ip, ssh_ip) if h]):
            try:
                event, msg = await parse_auth_line(
                    line,
                    vmid,
                    timestamp,
                    container_name,
                    host_label=effective_label,
                    host_ip=host_ip,
                    scope=f"{hid}:{vmid}",
                )
            except TypeError:
                # Обратная совместимость с тестами, подменяющими parse_auth_line функцией без kwarg scope
                event, msg = await parse_auth_line(
                    line,
                    vmid,
                    timestamp,
                    container_name,
                    host_label=effective_label,
                    host_ip=host_ip,
                )
        if event:
            if await _is_bot_pve_ssh_event(client, hid, vmid, s_key, host_ip, ssh_ip, event, container_name=container_name):
                logging.debug(
                    "auth_monitor_ignoring_bot_ssh_event: host=%s type=%s user=%s ip=%s port=%s",
                    hid,
                    event.get("type"),
                    event.get("user"),
                    event.get("ip"),
                    event.get("port"),
                )
                return

            if not msg:
                lxc_auth_history[s_key].append(event)
                if event.get('type') == 'FAILED':
                    logging.warning(
                        "[PVE/LXC Auth %s:%s] Failed login for %s from %s",
                        hid,
                        vmid,
                        event.get('user', 'unknown'),
                        event.get('ip', ''),
                    )
                return

            target_key = (
                proxmox_manager.storage_host_key(hid)
                if int(vmid) == 0
                else proxmox_manager.lxc_node_key(hid, int(vmid))
            )

            if event.get('type') == 'CLOSE':
                pid = event.get('pid')
                user = event.get('user')
                ip = event.get('ip')
                now = time.time()

                # Fallback-дедупликация CLOSE, если парсинг шёл без stateful Go SSHMonitor
                is_duplicate = False
                for sk, ktype, val, ts in list(recent_closed_events):
                    if sk == s_key and now - ts < 3.0:
                        if pid and ktype == 'pid' and val == pid:
                            is_duplicate = True
                            break
                        if user and user != 'root' and ktype == 'user' and val == user:
                            is_duplicate = True
                            break
                        if ip and ktype == 'ip' and val == ip:
                            is_duplicate = True
                            break

                if is_duplicate:
                    return

                if pid:
                    recent_closed_events.append((s_key, 'pid', pid, now))
                if user and user != 'root':
                    recent_closed_events.append((s_key, 'user', user, now))
                if ip:
                    recent_closed_events.append((s_key, 'ip', ip, now))

                user_str = user or 'unknown'
                logging.info("ssh_close_session_pid_successfully_terminated", user_str, target_key, pid)

            lxc_auth_history[s_key].append(event)

            # Если это успешный вход по SSH, добавляем кнопку сброса сессии
            reply_markup = None
            if event.get('type') == 'SUCCESS' and 'pid' in event and 'WEB_GUI' not in event.get('ip', ''):
                from modules.proxmox.monitor.utils import build_ssh_alert_keyboard

                sshd_pid = event['pid']
                fingerprint = event.get('fingerprint')

                # Если вход выполнен по ключу, кэшируем его в БД для кнопки бана
                if fingerprint:
                    from core.db import get_state, set_state
                    cache = await get_state("ssh_key_cache", {})
                    cache[f"{target_key}:{sshd_pid}"] = [fingerprint, event.get('user', 'root')]
                    await set_state("ssh_key_cache", cache)

                reply_markup = build_ssh_alert_keyboard(
                    target_key,
                    sshd_pid,
                    ip=event.get('ip'),
                    fingerprint=fingerprint,
                )

            await send_alert_to_admins(msg, parse_mode="markdown", reply_markup=reply_markup)

    except Exception as e:
        logging.error("error_parsing_authorization_log", e)


async def monitor_lxc_auth():
    """Динамический запуск и остановка tailer-ов для авторизаций контейнеров и всех хостов Proxmox."""
    logging.info("lxc_and_host_authorization_tracking_service_started")

    err_streak = 0
    tailer_failures: dict = {}
    tailer_retry_after: dict = {}

    def _can_start_tailer(key) -> bool:
        return time.monotonic() >= tailer_retry_after.get(key, 0.0)

    try:
        while True:
            try:
                now_mono = time.monotonic()
                # Самолечение: если какой-либо тайлер завершил работу, удаляем его для автоперезапуска
                for tailer_key in list(auth_tailers.keys()):
                    t = auth_tailers[tailer_key]
                    if t.task and t.task.done():
                        end_ts = float(getattr(t, "finished_at", 0.0) or 0.0) or now_mono
                        uptime = end_ts - float(getattr(t, "started_at", 0.0) or 0.0)
                        auth_tailers.pop(tailer_key, None)
                        if uptime < _RAPID_TAILER_MIN_UPTIME_SEC:
                            streak = min(tailer_failures.get(tailer_key, 0) + 1, len(_TAILER_BACKOFF_STEPS))
                            tailer_failures[tailer_key] = streak
                            delay = _TAILER_BACKOFF_STEPS[streak - 1]
                            tailer_retry_after[tailer_key] = now_mono + delay
                            logging.warning(
                                "auth_monitor_tailer_for_vmid_unexpectedly_terminated",
                                f"{tailer_key} (backoff {int(delay)}s)",
                            )
                        else:
                            tailer_failures.pop(tailer_key, None)
                            tailer_retry_after.pop(tailer_key, None)
                            logging.warning("auth_monitor_tailer_for_vmid_unexpectedly_terminated", tailer_key)

                clients = proxmox_manager.iter_clients()
                multi = len(clients) > 1
                desired_keys = set()

                for client in clients:
                    hlabel = client.display_name if multi else None
                    hid = client.host_id

                    if client.is_local:
                        # 1. Хост PVE (vmid=0)
                        host_key = proxmox_manager.state_key(hid, 0)
                        desired_keys.add(host_key)
                        use_host_file = any(
                            os.path.exists(p) for p in ("/var/log/auth.log", "/var/log/secure")
                        )
                        if host_key not in auth_tailers:
                            host_tailer, log_args = _build_local_host_auth_tailer(hid, hlabel)
                            auth_tailers[host_key] = host_tailer
                            await host_tailer.start()
                            logging.info(*log_args)

                        if use_host_file:
                            pve_daemon_key = f"{hid}:pvedaemon"
                            desired_keys.add(pve_daemon_key)
                            if pve_daemon_key not in auth_tailers:
                                pve_tailer = _build_local_pvedaemon_tailer(hid, hlabel)
                                if pve_tailer is not None:
                                    auth_tailers[pve_daemon_key] = pve_tailer
                                    await pve_tailer.start()

                        # 2. Локальные LXC контейнеры
                        if os.path.exists("/var/lib/lxc"):
                            lxc_dirs = [d for d in os.listdir("/var/lib/lxc") if d.isdigit()]
                            for d in lxc_dirs:
                                vmid = int(d)
                                s_key = proxmox_manager.state_key(hid, vmid)
                                if vm_type_cache.get(s_key, "lxc") != "lxc":
                                    continue
                                state = lxc_state_cache.get(s_key, "stopped")
                                if state == "running":
                                    desired_keys.add(s_key)
                                    if s_key not in auth_tailers:
                                        log_path = find_auth_log_path(vmid)
                                        if log_path:
                                            tailer = LogTailer(
                                                log_path,
                                                handle_auth_log_line,
                                                vmid,
                                                host_id=hid,
                                                host_label=hlabel,
                                            )
                                            auth_tailers[s_key] = tailer
                                            await tailer.start()
                                        else:
                                            if os.path.exists("/etc/pve") and not (
                                                os.path.exists(f"/etc/pve/local/lxc/{vmid}.conf")
                                                or os.path.exists(f"/etc/pve/lxc/{vmid}.conf")
                                            ):
                                                continue
                                            cmd = ["pct", "exec", str(vmid), "--", "sh", "-c", _build_lxc_auth_journal_sh()]
                                            tailer = LogTailer(
                                                cmd,
                                                handle_auth_log_line,
                                                vmid,
                                                host_id=hid,
                                                host_label=hlabel,
                                            )
                                            auth_tailers[s_key] = tailer
                                            await tailer.start()
                                            logging.info("log_file_not_found_started_log", vmid)
                    elif client.ssh_server:
                        ssh_ready = None

                        async def _ensure_ssh_ready():
                            nonlocal ssh_ready
                            if ssh_ready is None:
                                ssh_ready = await is_ssh_port_open(
                                    client.ssh_server["ip"],
                                    client.ssh_server.get("port", 22),
                                    timeout=2.0,
                                )
                            return ssh_ready

                        # 1. Удаленный хост PVE (vmid=0)
                        host_key = proxmox_manager.state_key(hid, 0)
                        desired_keys.add(host_key)
                        if host_key not in auth_tailers and _can_start_tailer(host_key) and await _ensure_ssh_ready():
                            remote_host_sh = (
                                "if [ -f /var/log/auth.log ]; then exec tail -n 0 -F /var/log/auth.log; "
                                "elif [ -f /var/log/secure ]; then exec tail -n 0 -F /var/log/secure; "
                                "elif command -v journalctl >/dev/null 2>&1; then "
                                "if command -v stdbuf >/dev/null 2>&1; then exec stdbuf -oL journalctl -f -n 0; "
                                "else exec journalctl -f -n 0; fi; "
                                "else sleep 300; fi"
                            )
                            cmd = build_ssh_tailer_cmd(client.ssh_server, ["sh", "-c", remote_host_sh])
                            host_tailer = LogTailer(
                                cmd,
                                handle_auth_log_line,
                                0,
                                host_id=hid,
                                host_label=hlabel,
                            )
                            auth_tailers[host_key] = host_tailer
                            await host_tailer.start()
                            logging.info("host_authorization_log_tracking_via_journalctl")

                        if await _ensure_ssh_ready() and await _remote_node_needs_pvedaemon_tailer(hid, client.ssh_server):
                            pve_daemon_key = f"{hid}:pvedaemon"
                            desired_keys.add(pve_daemon_key)
                            if pve_daemon_key not in auth_tailers and _can_start_tailer(pve_daemon_key):
                                remote_pve_sh = (
                                    "if command -v stdbuf >/dev/null 2>&1; then exec stdbuf -oL journalctl -t pvedaemon -f -n 0; "
                                    "else exec journalctl -t pvedaemon -f -n 0; fi"
                                )
                                pve_cmd = build_ssh_tailer_cmd(client.ssh_server, ["sh", "-c", remote_pve_sh])
                                pve_tailer = LogTailer(
                                    pve_cmd,
                                    handle_auth_log_line,
                                    0,
                                    host_id=hid,
                                    host_label=hlabel,
                                )
                                auth_tailers[pve_daemon_key] = pve_tailer
                                await pve_tailer.start()

                        # 2. Работающие LXC контейнеры на удаленном PVE (исключаем QEMU ВМ!)
                        remote_lxcs = {
                            k[1]: st
                            for k, st in list(lxc_state_cache.items())
                            if (
                                isinstance(k, tuple)
                                and len(k) == 2
                                and k[0] == hid
                                and int(k[1]) != 0
                                and vm_type_cache.get(k, "lxc") == "lxc"
                            )
                        }
                        if not remote_lxcs and client.proxmox:
                            lxcs = await asyncio.to_thread(client.get_all_lxcs)
                            for vm in (lxcs or []):
                                vid = int(vm.get("vmid", 0) or 0)
                                if vid <= 0:
                                    continue
                                r_key = proxmox_manager.state_key(hid, vid)
                                vstate = vm.get("status", "stopped")
                                vname = vm.get("name", "Unknown")
                                lxc_name_cache[r_key] = f"[{client.display_name}] {vname}" if multi else vname
                                lxc_state_cache[r_key] = vstate
                                vm_type_cache[r_key] = "lxc"
                                remote_lxcs[vid] = vstate

                        for vmid, state in remote_lxcs.items():
                            if state != "running":
                                continue
                            s_key = proxmox_manager.state_key(hid, vmid)
                            desired_keys.add(s_key)
                            if s_key not in auth_tailers and _can_start_tailer(s_key) and await _ensure_ssh_ready():
                                remote_lxc_sh = (
                                    f"if [ -f /var/lib/lxc/{vmid}/rootfs/var/log/auth.log ]; then "
                                    f"exec tail -n 0 -F /var/lib/lxc/{vmid}/rootfs/var/log/auth.log; "
                                    f"elif [ -f /var/lib/lxc/{vmid}/rootfs/var/log/secure ]; then "
                                    f"exec tail -n 0 -F /var/lib/lxc/{vmid}/rootfs/var/log/secure; "
                                    f"else exec pct exec {vmid} -- sh -c '{_build_lxc_auth_journal_sh()}'; fi"
                                )
                                cmd = build_ssh_tailer_cmd(client.ssh_server, ["sh", "-c", remote_lxc_sh])
                                tailer = LogTailer(
                                    cmd,
                                    handle_auth_log_line,
                                    vmid,
                                    host_id=hid,
                                    host_label=hlabel,
                                )
                                auth_tailers[s_key] = tailer
                                await tailer.start()
                                logging.info("log_file_not_found_started_log", f"{hid}:{vmid}")

                # Очищаем tailer-ы остановленных/удаленных контейнеров и отключенных хостов
                for tailer_key in list(auth_tailers.keys()):
                    if tailer_key not in desired_keys:
                        tailer = auth_tailers.pop(tailer_key)
                        await tailer.stop()

                err_streak = 0
            except asyncio.CancelledError:
                raise
            except Exception as e:
                err_streak += 1
                logging.error("error_in_authorization_tailers_service", e)

            sleep_sec = 15 if err_streak == 0 else min(15 * (2 ** min(err_streak - 1, 3)), 120)
            await asyncio.sleep(sleep_sec)
    finally:
        for tailer_key in list(auth_tailers.keys()):
            tailer = auth_tailers.pop(tailer_key, None)
            if tailer:
                try:
                    await tailer.stop()
                except Exception:
                    pass
