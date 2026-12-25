import asyncio
import logging
import os
import time
from typing import Any, Optional
from core.bot import bot
from core.config import settings

class LogTailer:
    """Асинхронный watcher для tail-мониторинга файлов логов или вывода команд (например, journalctl)."""
    def __init__(self, source, callback, *args, concurrent: bool = True, max_concurrent_tasks: int = 32, **kwargs):
        self.source = source  # Может быть строкой (путь к файлу) или списком аргументов команды (list)
        self.callback = callback
        self.args = args
        self.kwargs = kwargs
        self.concurrent = concurrent
        self.running = False
        self.task = None
        self.started_at: float = 0.0
        self.finished_at: float = 0.0
        self._background_tasks = set()
        self._callback_sem = asyncio.Semaphore(max(1, int(max_concurrent_tasks)))

    async def start(self):
        self.running = True
        self.started_at = time.monotonic()
        self.finished_at = 0.0
        self.task = asyncio.create_task(self._run())
        logging.info("tailer_started_for_source", self.source)

    async def stop(self):
        self.running = False
        if self.task:
            self.task.cancel()
            try:
                await asyncio.wait_for(self.task, timeout=3.0)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                pass
        for t in list(self._background_tasks):
            t.cancel()
        if self._background_tasks:
            try:
                await asyncio.wait_for(asyncio.gather(*self._background_tasks, return_exceptions=True), timeout=2.0)
            except Exception:
                pass
        logging.info("tailer_stopped_for_source", self.source)

    async def _run(self):
        try:
            if isinstance(self.source, list):
                # Если передан список — запускаем как команду (стриминг stdout)
                await self._run_command()
            else:
                # Если передана строка — работаем в режиме чтения файла
                await self._run_file()
        finally:
            self.finished_at = time.monotonic()

    @staticmethod
    def _is_ssh_command_source(source: Any) -> bool:
        if not isinstance(source, (list, tuple)) or not source:
            return False
        return os.path.basename(str(source[0]).strip()) == "ssh"

    @staticmethod
    async def _track_ssh_proc_ports(proc: asyncio.subprocess.Process) -> None:
        """Регистрирует исходящие TCP-порты дочернего процесса ssh в recent_bot_ports."""
        try:
            from core.runtime_state import record_bot_port
            from core.sys_utils import get_process_socket_inodes, parse_tcp_file
        except Exception:
            return

        pid = getattr(proc, "pid", None)
        if not pid:
            return

        for delay in (0.005, 0.015, 0.04, 0.1, 0.25):
            if proc.returncode is not None:
                return
            try:
                inodes = get_process_socket_inodes(pid)
                if inodes:
                    found_any = False
                    for tcp_file in (f"/proc/{pid}/net/tcp", f"/proc/{pid}/net/tcp6"):
                        for local_port, _remote_ip, remote_port, inode in parse_tcp_file(tcp_file):
                            if local_port and remote_port and inode in inodes:
                                record_bot_port(int(local_port))
                                found_any = True
                    if found_any:
                        return
            except Exception:
                pass
            await asyncio.sleep(delay)

    _SSH_PREAUTH_FAILURE_MARKERS = (
        "permission denied",
        "connection refused",
        "connection timed out",
        "operation timed out",
        "could not resolve hostname",
        "no route to host",
        "network is unreachable",
        "kex_exchange_identification",
        "banner exchange",
        "host key verification failed",
    )

    def _resolve_ssh_nat_target(self) -> tuple[str, int, str]:
        from core.runtime_state import parse_ssh_cmd_target

        cmd_host, cmd_port, cmd_user = parse_ssh_cmd_target(self.source)
        srv = self.kwargs.get("server")
        if isinstance(srv, dict):
            s_host = str(srv.get("ip") or cmd_host or "").strip().lower()
            try:
                s_port = int(srv.get("port") or cmd_port or 22)
            except (TypeError, ValueError):
                s_port = cmd_port or 22
            s_user = str(srv.get("user") or cmd_user or "").strip()
            return s_host, s_port, s_user
        return cmd_host, cmd_port, cmd_user

    async def _run_command(self):
        proc = None
        port_tracker_task = None
        nat_token_id = None
        received_stdout = False
        is_ssh = self._is_ssh_command_source(self.source)
        try:
            if is_ssh:
                from core.runtime_state import record_bot_ssh_connect
                t_host, t_port, t_user = self._resolve_ssh_nat_target()
                nat_token_id = record_bot_ssh_connect(t_host, t_port, t_user, ttl_sec=60.0)
            proc = await asyncio.create_subprocess_exec(
                *self.source,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                limit=1024 * 1024,
            )
            if is_ssh:
                port_tracker_task = asyncio.create_task(self._track_ssh_proc_ports(proc))
            while self.running:
                try:
                    line_bytes = await proc.stdout.readline()
                except (asyncio.LimitOverrunError, ValueError) as over_err:
                    logging.warning("logtailer_line_limit_exceeded: %s (%s)", self.source, over_err)
                    try:
                        await proc.stdout.readuntil(b"\n")
                    except Exception:
                        pass
                    continue
                if not line_bytes:
                    # EOF reached - subprocess closed stdout and terminated
                    await proc.wait()
                    if self.running and proc.returncode != 0:
                        stderr_bytes = await proc.stderr.read() if proc.stderr else b""
                        stderr_text = stderr_bytes.decode('utf-8', errors='ignore').strip()
                        logging.warning("logtailer_process_terminated_code_error", self.source, proc.returncode, stderr_text)
                        if (
                            nat_token_id is not None
                            and not received_stdout
                            and (
                                proc.returncode == 255
                                or any(m in stderr_text.lower() for m in self._SSH_PREAUTH_FAILURE_MARKERS)
                            )
                        ):
                            from core.runtime_state import revoke_bot_ssh_connect
                            revoke_bot_ssh_connect(nat_token_id)
                            nat_token_id = None
                    break
                received_stdout = True
                line = line_bytes.decode('utf-8', errors='ignore')
                await self._trigger_callback(line)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            if nat_token_id is not None and not received_stdout:
                from core.runtime_state import revoke_bot_ssh_connect
                revoke_bot_ssh_connect(nat_token_id)
                nat_token_id = None
            logging.error("error_in_cmd-tailer", self.source, e)
        finally:
            if port_tracker_task:
                port_tracker_task.cancel()
            if proc:
                try:
                    if proc.returncode is None:
                        proc.kill()
                    await proc.wait()
                except Exception:
                    pass

    async def _run_file(self):
        try:
            while self.running:
                # Если файл еще не создан, ждем его появления
                while self.running and not os.path.exists(self.source):
                    await asyncio.sleep(5)

                if not self.running:
                    return

                try:
                    with open(self.source, 'r', encoding='utf-8', errors='ignore') as f:
                        f.seek(0, os.SEEK_END)
                        current_ino = os.stat(self.source).st_ino if os.path.exists(self.source) else None
                        while self.running:
                            line = f.readline()
                            if not line:
                                await asyncio.sleep(1)
                                if not os.path.exists(self.source):
                                    logging.info("logtailer_log_rotation_detected", self.source)
                                    break
                                try:
                                    st = os.stat(self.source)
                                    if (current_ino and st.st_ino != current_ino) or (st.st_size < f.tell()):
                                        logging.info("logtailer_log_rotation_detected", self.source)
                                        break
                                except OSError:
                                    break
                                continue
                            await self._trigger_callback(line)
                except (IOError, OSError) as open_err:
                    logging.warning("logtailer_file_read_warning", self.source, open_err)
                    await asyncio.sleep(2)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logging.error("error_in_file-tailer", self.source, e)

    async def _trigger_callback(self, line):
        try:
            import inspect
            if inspect.iscoroutinefunction(self.callback):
                if self.concurrent:
                    task = asyncio.create_task(self._safe_invoke_callback(line))
                    self._background_tasks.add(task)
                    task.add_done_callback(self._background_tasks.discard)
                else:
                    await self.callback(line, *self.args, **self.kwargs)
            else:
                self.callback(line, *self.args, **self.kwargs)
        except Exception as ex:
            logging.error("error_executing_callback_in_tailer", ex)

    async def _safe_invoke_callback(self, line):
        try:
            async with self._callback_sem:
                await self.callback(line, *self.args, **self.kwargs)
        except asyncio.CancelledError:
            raise
        except Exception as ex:
            logging.error("error_executing_callback_in_tailer", ex)


from core.sys_utils import make_progress_bar


from core.sender import (
    send_rich_message,
    edit_rich_message,
    send_rich_message_draft,
    send_alert_to_admins,
    safe_callback_answer,
)




def is_private_ip(ip):
    """Проверяет, относится ли IP-адрес к приватным/локальным диапазонам RFC 1918 / RFC 4193 / CGNAT."""
    if not ip or ip == 'UNKNOWN':
        return True
    if ip == '::1' or ip == 'localhost':
        return True
    try:
        from core import sentinel_core_bridge
        go_priv = sentinel_core_bridge.is_private_ip(str(ip).strip())
        if go_priv is not None:
            return go_priv
    except Exception:
        pass
    try:
        import ipaddress
        addr = ipaddress.ip_address(ip.strip())
        if isinstance(addr, ipaddress.IPv4Address) and addr in ipaddress.IPv4Network("100.64.0.0/10"):
            return True
        return addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_unspecified
    except Exception:
        pass
    try:
        parts = list(map(int, ip.split('.')))
        if len(parts) != 4:
            return False
        if parts[0] == 127 or parts[0] == 10:
            return True
        if parts[0] == 172 and (16 <= parts[1] <= 31):
            return True
        if parts[0] == 192 and parts[1] == 168:
            return True
        if parts[0] == 169 and parts[1] == 254:
            return True
        if parts[0] == 100 and (64 <= parts[1] <= 127):
            return True
        return False
    except Exception:
        return False


async def get_geoip_info(ip: str) -> str:
    """Получает геолокационную информацию (страна, город, провайдер) напрямую через sentinel_core."""
    from core.messages.traffic import get_traffic_text
    if not ip or ip == "unknown" or ip == "WEB_GUI" or ip == "LOCAL" or is_private_ip(ip):
        return get_traffic_text("geoip_local_network")

    try:
        from core import sentinel_core_bridge
        res = await asyncio.to_thread(sentinel_core_bridge.lookup_geoip, ip)
        if isinstance(res, dict) and (res.get("success") or res.get("local")) and res.get("summary"):
            return str(res["summary"])
    except Exception as e:
        logging.warning("geoip_failed_to_obtain_data_for", ip, e)
    return get_traffic_text("geoip_unknown")


def trim_bounded_dict(mapping: dict, max_entries: int = 500) -> None:
    """Ограничивает размер словаря, вытесняя старейшие записи при превышении лимита."""
    while len(mapping) > max_entries:
        try:
            mapping.pop(next(iter(mapping)), None)
        except Exception:
            break


def build_ssh_alert_keyboard(target_ref: str, sshd_pid: Any, *, ip: Optional[str] = None, fingerprint: Optional[str] = None):
    """Формирует стилизованную inline-клавиатуру для SSH-уведомлений (сброс сессии, бан ключа, копирование)."""
    from aiogram.types import InlineKeyboardMarkup
    from core.messages.auth import get_auth_text
    from core.rich import build_copy_inline_button, build_inline_button

    action_row = [
        build_inline_button(
            get_auth_text("btn_drop_ssh_session"),
            callback_data=f"termssh:{target_ref}:{sshd_pid}",
            style="danger",
            emoji_key="bolt",
        )
    ]
    if fingerprint:
        action_row.append(
            build_inline_button(
                get_auth_text("btn_ban_ssh_key"),
                callback_data=f"bankey:{target_ref}:{sshd_pid}",
                style="danger",
                emoji_key="lock",
            )
        )

    kb = [action_row]
    copy_row = []
    if ip and ip != "WEB_GUI":
        copy_row.append(
            build_copy_inline_button(
                get_auth_text("btn_copy_ip"),
                ip,
                fallback_callback=f"copy:ip:{ip}",
            )
        )
    if fingerprint:
        copy_row.append(
            build_copy_inline_button(
                get_auth_text("btn_copy_key"),
                fingerprint,
            )
        )
    if copy_row:
        kb.append(copy_row)
    return InlineKeyboardMarkup(inline_keyboard=kb)


async def handle_sustained_resource_alert(
    exceeded: bool,
    key,
    now: float,
    high_load_start: dict,
    alert_throttle: dict,
    build_msg,
    *,
    sustained_seconds: float = 300.0,
    throttle_interval: float = 600.0,
    send_fn=None,
    reply_markup=None,
) -> None:
    """Обрабатывает пороговый ресурсный алерт с окном удержания и троттлингом."""
    if exceeded:
        if key not in high_load_start:
            high_load_start[key] = now
            trim_bounded_dict(high_load_start)
        if now - high_load_start[key] >= sustained_seconds:
            last_alert = alert_throttle.get(key, 0)
            if now - last_alert > throttle_interval:
                alert_throttle[key] = now
                trim_bounded_dict(alert_throttle)
                sender = send_fn or send_alert_to_admins
                if reply_markup is not None:
                    await sender(build_msg(), parse_mode="markdown", reply_markup=reply_markup)
                else:
                    await sender(build_msg(), parse_mode="markdown")
    else:
        high_load_start.pop(key, None)
        alert_throttle.pop(key, None)


async def handle_throttled_resource_alert(
    exceeded: bool,
    key,
    now: float,
    alert_throttle: dict,
    build_msg,
    *,
    throttle_interval: float = 600.0,
    send_fn=None,
    reply_markup=None,
) -> None:
    """Обрабатывает мгновенный ресурсный алерт с троттлингом (например, диск)."""
    if exceeded:
        last_alert = alert_throttle.get(key, 0)
        if now - last_alert > throttle_interval:
            alert_throttle[key] = now
            trim_bounded_dict(alert_throttle)
            sender = send_fn or send_alert_to_admins
            if reply_markup is not None:
                await sender(build_msg(), parse_mode="markdown", reply_markup=reply_markup)
            else:
                await sender(build_msg(), parse_mode="markdown")
    else:
        alert_throttle.pop(key, None)




