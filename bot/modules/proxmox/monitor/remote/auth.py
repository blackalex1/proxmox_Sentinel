import asyncio
import logging
import datetime
import re
import time
from collections import deque
from modules.proxmox.monitor.utils import send_alert_to_admins
from core.messages.auth import get_auth_text, get_vps_ssh_login_alert, get_sudo_alert, get_sudo_title
from .ssh import run_remote_ssh_cmd
from .helpers import (
    get_active_ssh_ports_for_vps,
    get_bot_public_ip,
    remote_key_caches,
    refresh_remote_key_cache
)

class _GoSyncedSudoDeque(deque):
    """Буфер дедупликации sudo, сбрасывающий scope-кэш Go при явной очистке."""

    def clear(self) -> None:
        super().clear()
        try:
            from core import sentinel_core_bridge
            sentinel_core_bridge.reset_auth_scope("")
        except Exception:
            pass


_recent_sudo_events = _GoSyncedSudoDeque(maxlen=200)
_recent_ssh_login_lines = deque(maxlen=200)
_SYSLOG_HOST_RE = re.compile(
    r"^(?:[A-Z][a-z]{2}\s+\d+\s+\d{2}:\d{2}:\d{2}|\d{4}-\d{2}-\d{2}T\S+)\s+(\S+)\s+sudo(?:edit)?(?:\[\d+\])?:"
)


def _extract_log_hostname(line: str) -> str:
    m = _SYSLOG_HOST_RE.match((line or "").strip())
    return m.group(1).strip() if m else ""


def _format_vps_sudo_target(server: dict, line: str) -> str:
    server_ip = str(server.get("ip") or "unknown").strip()
    server_name = str(server.get("name") or "").strip()
    if server_name and server_ip not in server_name:
        return f"VPS {server_name} ({server_ip})"
    hostname = _extract_log_hostname(line)
    if hostname and hostname != server_ip:
        return f"VPS {server_ip} ({hostname})"
    return f"VPS {server_ip}"


async def handle_remote_ssh_auth_line(line, server=None):
    """Парсинг логов авторизаций SSH (успешные входы и попытки брутфорса) через ядро Sentinel-Core."""
    if not server or not line:
        return
    try:
        from core import sentinel_core_bridge
        server_ip = str(server.get("ip") or "unknown")
        auth_scope = f"vps:{server_ip}"
        try:
            event = sentinel_core_bridge.parse_auth_line(line, scope=auth_scope)
        except TypeError:
            event = sentinel_core_bridge.parse_auth_line(line)
        
        if event and event.get("type") == "SSH_LOGIN":
            clean_login_line = line.strip()
            now_login = time.monotonic()
            for prev_ip, prev_line, prev_ts in list(_recent_ssh_login_lines):
                if prev_ip == server_ip and prev_line == clean_login_line and (now_login - prev_ts) < 35.0:
                    return
            _recent_ssh_login_lines.append((server_ip, clean_login_line, now_login))

            sshd_pid = event.get("pid")
            auth_method = event.get("auth_method", "publickey")
            username = event.get("user", "unknown")
            client_ip = event.get("source_ip", "")
            client_port = event.get("port")
            fingerprint = event.get("key_fingerprint")

            from core.remote_ssh import get_ssh_key_fingerprints, normalize_ssh_fingerprint
            from core.runtime_state import (
                active_ansible_targets,
                consume_bot_ssh_nat_token,
                is_ansible_target_active,
                is_recent_bot_port,
                is_verified_nat_ssh_session,
                record_verified_nat_ssh_session,
            )
            from core.sys_utils import get_local_machine_ips, is_local_bot_process
            from modules.ansible.handlers.setup_common import get_ansible_ssh_context

            try:
                expected_user = str(server.get("user") or "").strip()
                expected_port = int(server.get("port") or 22)
            except (TypeError, ValueError):
                expected_user = str(server.get("user") or "").strip()
                expected_port = 22
            known_bot_fps = get_ssh_key_fingerprints(server.get("key"))
            ansible_users, ansible_key_fps = get_ansible_ssh_context()
            fp_norm = normalize_ssh_fingerprint(fingerprint)
            fp_matches_local_key = bool(fp_norm and known_bot_fps and fp_norm in known_bot_fps)
            fp_matches_ansible_key = bool(fp_norm and ansible_key_fps and fp_norm in ansible_key_fps)
            is_ansible_user = bool(username in ansible_users and username != "root")
            ansible_run_active = bool(is_ansible_target_active(server_ip) or server_ip in active_ansible_targets)
            user_matches = (not expected_user or username == expected_user)
            key_crypto_ok = (not known_bot_fps) or fp_matches_local_key

            def _lookup_key_name(cache: dict) -> str | None:
                if not cache or not fingerprint:
                    return None
                if fingerprint in cache:
                    return cache[fingerprint]
                if fp_norm:
                    for k_fp, k_name in cache.items():
                        if normalize_ssh_fingerprint(k_fp) == fp_norm:
                            return k_name
                return None

            key_name = None
            if fingerprint:
                server_cache = remote_key_caches.get(server['ip'], {})
                key_name = _lookup_key_name(server_cache)
                if not key_name and not fp_matches_local_key:
                    await refresh_remote_key_cache(server)
                    server_cache = remote_key_caches.get(server['ip'], {})
                    key_name = _lookup_key_name(server_cache)

            # Проверка игнорируемых ключей и IP-адресов с защитой от компрометации
            from core.config import settings

            ignore_ips = settings.get_remote_ignore_ips()

            # Получаем публичный IP бота для привязки ключа к IP
            auto_ip = await get_bot_public_ip()
            trusted_ips = list(ignore_ips)
            if auto_ip:
                trusted_ips.append(auto_ip)

            ip_is_trusted = client_ip in trusted_ips

            # Идентификация процесса: действительно ли это наш собственный бот (direct port, 1-to-1 NAT токен или Ansible)
            is_verified_bot = False
            is_verified_ansible_bot = False
            is_behind_nat = bool(
                auto_ip
                and client_ip == auto_ip
                and auto_ip not in get_local_machine_ips()
            )
            if ip_is_trusted:
                if client_port is not None:
                    bot_active_ports = get_active_ssh_ports_for_vps(server['ip'])
                    if client_port in bot_active_ports or is_recent_bot_port(client_port):
                        if user_matches and key_crypto_ok:
                            is_verified_bot = True
                        elif not fp_norm and not known_bot_fps:
                            is_verified_bot = True
                        elif is_ansible_user and (fp_matches_ansible_key or ansible_run_active):
                            is_verified_ansible_bot = True
                    else:
                        if is_behind_nat and user_matches and key_crypto_ok:
                            if is_verified_nat_ssh_session(server_ip, sshd_pid, client_port, username, fp_norm):
                                is_verified_bot = True
                            elif consume_bot_ssh_nat_token(server_ip, port=expected_port, user=username):
                                record_verified_nat_ssh_session(server_ip, sshd_pid, client_port, username, fp_norm)
                                is_verified_bot = True
                            elif ansible_run_active:
                                record_verified_nat_ssh_session(server_ip, sshd_pid, client_port, username, fp_norm)
                                is_verified_bot = True

                    if not is_verified_bot and not is_verified_ansible_bot and is_ansible_user:
                        if ansible_run_active:
                            if is_behind_nat:
                                record_verified_nat_ssh_session(server_ip, sshd_pid, client_port, username, fp_norm)
                            is_verified_ansible_bot = True
                        elif is_behind_nat and is_verified_nat_ssh_session(server_ip, sshd_pid, client_port, username, fp_norm):
                            is_verified_ansible_bot = True
                        elif fp_matches_ansible_key and await is_local_bot_process(client_port, server_ip):
                            is_verified_ansible_bot = True
                else:
                    # Если порт не удалось распарсить (старая версия логов), доверяем IP-адресу
                    is_verified_bot = True
            else:
                is_verified_bot = False

            if is_verified_ansible_bot:
                is_verified_bot = True

            ignore_by_key = False
            ignore_keys = settings.get_remote_ignore_keys()

            security_warning_str = ""
            service_key_matched = False
            for ignored in ignore_keys:
                if key_name and ignored.lower() in key_name.lower():
                    service_key_matched = True
                    break
                if fingerprint and ignored.lower() in fingerprint.lower():
                    service_key_matched = True
                    break
            if not service_key_matched and (fp_matches_local_key or fp_matches_ansible_key or is_verified_ansible_bot):
                service_key_matched = True

            if service_key_matched:
                # Безопасность: Игнорируем только если процесс/ключ подтверждён как наш бот!
                if is_verified_bot:
                    ignore_by_key = True
                else:
                    # Ключ совпал, но проверка подлинности процесса провалилась!
                    if not ip_is_trusted:
                        # Кейс 1: Утечка ключа, вход с неавторизованного IP
                        logging.warning("remote_ssh_auth_suspicious_activity", server['ip'], key_name or fingerprint, client_ip)
                        security_warning_str = get_auth_text("service_key_leak_warning")
                    else:
                        # Кейс 2: Вход с IP бота, но процесс сторонний (компрометация хоста/контейнера!)
                        logging.warning("remote_ssh_auth_suspicious_activity_1", server['ip'], key_name or fingerprint, client_port)
                        security_warning_str = get_auth_text("service_key_compromise_warning")

            ignore_by_ip = False
            # Если IP в белом списке и ключ не используется (или используется другой не служебный ключ),
            # но пользователь явно хочет игнорировать любые входы с этого IP:
            if client_ip in ignore_ips and not security_warning_str:
                ignore_by_ip = True

            if (ignore_by_key or ignore_by_ip) and not security_warning_str:
                logging.info("remote_ssh_auth_ignoring_successful_login_ip_key_ip", server['ip'], username, client_ip, key_name or fingerprint, client_ip in ignore_ips or ip_is_trusted)
                return

            if fingerprint and not key_name:
                await refresh_remote_key_cache(server)
                server_cache = remote_key_caches.get(server['ip'], {})
                key_name = _lookup_key_name(server_cache)

            from modules.proxmox.monitor.utils import get_geoip_info
            geoip_info = await get_geoip_info(client_ip)
            timestamp = datetime.datetime.now().strftime("%H:%M:%S")

            msg = get_vps_ssh_login_alert(
                server['ip'], username, client_ip, auth_method, key_name, fingerprint, timestamp, security_warning_str, line, geoip_info=geoip_info
            )
            reply_markup = None
            if sshd_pid:
                from modules.proxmox.monitor.utils import build_ssh_alert_keyboard

                key_fp = fingerprint if (auth_method == "publickey" and fingerprint) else None

                # Если вход выполнен по ключу, кэшируем его в БД для кнопки бана
                if key_fp:
                    from core.db import get_state, set_state
                    cache = await get_state("ssh_key_cache", {})
                    cache[f"{server['ip']}:{sshd_pid}"] = [key_fp, username]
                    await set_state("ssh_key_cache", cache)

                reply_markup = build_ssh_alert_keyboard(
                    server['ip'],
                    sshd_pid,
                    ip=client_ip,
                    fingerprint=fingerprint,
                )
            
            # Сохраняем событие в историю
            event = {
                'time': datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                'type': 'SUCCESS',
                'user': username,
                'ip': client_ip,
                'pid': sshd_pid,
                'msg': (
                    get_auth_text("hist_ssh_login_key", auth_method=auth_method, key_name=key_name or "N/A")
                    if auth_method == "publickey"
                    else get_auth_text("hist_ssh_login_method", auth_method=auth_method)
                )
            }
            from modules.proxmox.monitor.state import lxc_auth_history
            lxc_auth_history[server['ip']].append(event)
            
            await send_alert_to_admins(msg, parse_mode="markdown", reply_markup=reply_markup)
            logging.info(f"[Remote SSH Auth {server['ip']}] Successful login for {username} from {client_ip} via {auth_method}")

        elif event and event.get("type") == "SSH_FAILED_AUTH":
            client_ip = event.get("source_ip", "")
            username = event.get("user", "unknown")
            
            # Сохраняем событие в историю
            hist_event = {
                'time': datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                'type': 'FAILED',
                'user': username,
                'ip': client_ip,
                'msg': get_auth_text("hist_ssh_bad_creds")
            }
            from modules.proxmox.monitor.state import lxc_auth_history
            lxc_auth_history[server['ip']].append(hist_event)
            
            logging.warning(f"[Remote SSH Auth {server['ip']}] Failed login attempt for {username} from {client_ip}")

        elif event and event.get("type") == "SUDO_EXEC":
            from core.config import settings
            if not settings.alert_sudo_execute:
                return

            username = event.get("user") or "unknown"
            if settings.should_ignore_sudo_user(username):
                return

            server_ip = str(server.get("ip") or "unknown")
            from modules.ansible.handlers.setup_common import is_active_ansible_sudo_execution
            if is_active_ansible_sudo_execution(
                username,
                str(event.get("command") or ""),
                reason=str(event.get("reason") or ""),
                vmid=0,
                target_ips=(server_ip,),
            ):
                return
            from modules.proxmox.monitor.remote.ssh import is_bot_sudo_command
            if is_bot_sudo_command(
                server_ip,
                username,
                str(event.get("command") or ""),
                reason=str(event.get("reason") or ""),
            ):
                return
            clean_line = line.strip()
            if event.get("is_duplicate"):
                return
            now = time.monotonic()
            for prev_ip, prev_line, prev_ts in list(_recent_sudo_events):
                if prev_ip == server_ip and prev_line == clean_line and (now - prev_ts) < 2.0:
                    return
            _recent_sudo_events.append((server_ip, clean_line, now))

            run_as = event.get("run_as") or "root"
            command = event.get("command") or ""
            reason = event.get("reason") or ""
            timestamp = datetime.datetime.now().strftime("%H:%M:%S")
            target_str = _format_vps_sudo_target(server, line)
            title_str = get_sudo_title("vps", denied_reason=reason)
            msg = get_sudo_alert(title_str, "🖥", target_str, username, run_as, command, timestamp, line)

            hist_event = {
                'time': datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                'type': 'SUDO',
                'user': username,
                'ip': 'LOCAL',
                'msg': (
                    f"sudo DENIED ({reason}) [{run_as}]: {command[:50]}"
                    if reason
                    else f"sudo [{run_as}]: {command[:50]}"
                ),
            }
            from modules.proxmox.monitor.state import lxc_auth_history
            lxc_auth_history[server_ip].append(hist_event)

            await send_alert_to_admins(msg, parse_mode="markdown")
            logging.info("[Remote SUDO %s] %s executed as %s: %s", server_ip, username, run_as, command)

    except Exception as e:
        logging.error("error_parsing_ssh_auth_log_line", server['ip'], e)
