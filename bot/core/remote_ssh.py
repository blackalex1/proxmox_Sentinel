import asyncio
import logging
import re
import shlex
import time
from typing import Any, Dict, List, Optional, Sequence, Union
import asyncssh

from core.config import settings
from core.runtime_state import recent_bot_ports

# Хранилище постоянных соединений: server_ip -> asyncssh.SSHClientConnection
_ssh_connections = {}
_conn_lock = asyncio.Lock()
_auth_cooldown_until = {}
_AUTH_FAILURE_COOLDOWN_SEC = 30.0

_SHELL_META_RE = re.compile(r"[;&|><$`\n~(){}'\"*?\[\]]")
_SHELL_KEYWORD_RE = re.compile(r"^(?:if|for|while|until|case|export|cd|exec|eval|\.)(?:\s|$)")


def should_use_ssh_sudo(server: Optional[Dict[str, Any]]) -> bool:
    """Возвращает True, если удалённые SSH-команды должны запускаться через sudo -n."""
    if not server or not isinstance(server, dict):
        return False
    if server.get("sudo") is not None:
        return bool(server.get("sudo"))
    user = str(server.get("user") or "root").strip()
    return bool(user and user != "root")


def format_remote_command(
    command_args: Union[str, Sequence[str]],
    *,
    use_sudo: bool = False,
) -> str:
    """Форматирует argv или shell-команду для удалённого выполнения (с опциональной обёрткой sudo -n)."""
    if isinstance(command_args, (list, tuple)):
        if not command_args:
            return ""
        if len(command_args) == 1:
            cmd_str = str(command_args[0]).strip()
            if not cmd_str:
                return ""
            if not use_sudo or cmd_str.startswith(("sudo ", "sudo\t")):
                return cmd_str
            if _SHELL_META_RE.search(cmd_str) or _SHELL_KEYWORD_RE.match(cmd_str):
                return f"sudo -n sh -c {shlex.quote(cmd_str)}"
            return f"sudo -n {cmd_str}"

        args = [str(a) for a in command_args]
        if len(args) >= 3 and args[0] in ("sh", "bash") and args[1] == "-c":
            script = " ".join(args[2:])
            if use_sudo and not script.lstrip().startswith(("sudo ", "sudo\t")):
                return f"sudo -n {args[0]} -c {shlex.quote(script)}"
            return f"{args[0]} -c {shlex.quote(script)}"

        joined = shlex.join(args)
        if use_sudo and args[0] != "sudo":
            return f"sudo -n {joined}"
        return joined

    cmd_str = str(command_args).strip()
    if not cmd_str:
        return ""
    if not use_sudo or cmd_str.startswith(("sudo ", "sudo\t")):
        return cmd_str
    if _SHELL_META_RE.search(cmd_str) or _SHELL_KEYWORD_RE.match(cmd_str):
        return f"sudo -n sh -c {shlex.quote(cmd_str)}"
    return f"sudo -n {cmd_str}"


def format_tailer_remote_args(
    server: Optional[Dict[str, Any]],
    command_args: Sequence[str],
) -> List[str]:
    """Готовит удалённую часть argv для системного `ssh`, корректно экранируя sh -c и добавляя sudo -n."""
    if not command_args:
        return []
    use_sudo = should_use_ssh_sudo(server)
    args = [str(a) for a in command_args]
    if use_sudo or (len(args) >= 3 and args[0] in ("sh", "bash") and args[1] == "-c"):
        return [format_remote_command(args, use_sudo=use_sudo)]
    return args


def build_ssh_tailer_cmd(
    server: Dict[str, Any],
    command_args: Sequence[str],
) -> List[str]:
    """Собирает полную команду `ssh ... remote_cmd` для LogTailer."""
    return get_ssh_base_cmd(server) + format_tailer_remote_args(server, command_args)


def get_ssh_base_cmd(server):
    """Возвращает базовый массив аргументов для подключения по SSH к конкретному VPS/PVE."""
    known_hosts = settings.get_ssh_known_hosts()
    cmd = [
        "ssh",
        "-i", server['key'],
        "-o", f"StrictHostKeyChecking={'yes' if known_hosts else 'no'}",
        *(["-o", f"UserKnownHostsFile={known_hosts}"] if known_hosts else []),
        "-o", "ConnectTimeout=5",
        "-o", "ServerAliveInterval=15",
        "-o", "ServerAliveCountMax=3",
    ]
    port = server.get('port')
    if port and int(port) != 22:
        cmd.extend(["-p", str(int(port))])
    cmd.append(f"{server['user']}@{server['ip']}")
    return cmd


async def get_ssh_connection(server) -> asyncssh.SSHClientConnection:
    """Возвращает активное закэшированное асинхронное соединение asyncssh, либо создает новое."""
    ip = server['ip']
    port = int(server.get('port', 22) or 22)
    conn_key = ip if port == 22 else f"{ip}:{port}"
    async with _conn_lock:
        conn = _ssh_connections.get(conn_key)
        if conn is None or conn.is_closed():
            now = time.monotonic()
            cooldown_until = _auth_cooldown_until.get(conn_key, 0.0)
            if now < cooldown_until:
                raise asyncssh.PermissionDenied(f"SSH auth cooldown active for {ip}")
            logging.info("remote_ssh_establishing_new_asyncssh_connection", ip)
            try:
                connect_kwargs = dict(
                    username=server['user'],
                    client_keys=[server['key']],
                    known_hosts=settings.get_ssh_known_hosts(),
                    connect_timeout=10,
                    keepalive_interval=30,
                    keepalive_count_max=3,
                )
                if port != 22:
                    connect_kwargs['port'] = port
                conn = await asyncssh.connect(ip, **connect_kwargs)

                try:
                    sock = conn.get_extra_info('socket')
                    if sock:
                        sockname = sock.getsockname()
                        recent_bot_ports.append(sockname[1])
                except Exception:
                    pass

                _auth_cooldown_until.pop(conn_key, None)
                _ssh_connections[conn_key] = conn
                logging.info("remote_ssh_async_connection_successfully_established_and", ip)
            except asyncssh.PermissionDenied as e:
                _auth_cooldown_until[conn_key] = time.monotonic() + _AUTH_FAILURE_COOLDOWN_SEC
                logging.error("remote_ssh_connection_error", ip, e)
                raise e
            except Exception as e:
                logging.error("remote_ssh_connection_error", ip, e)
                raise e
        return conn


async def close_all_ssh_connections():
    """Закрывает все активные закэшированные SSH-соединения при завершении работы."""
    async with _conn_lock:
        for ip, conn in list(_ssh_connections.items()):
            try:
                conn.close()
            except Exception:
                pass
        _ssh_connections.clear()


async def run_remote_ssh_cmd(server, command_args, timeout: float = 30.0, use_sudo: Optional[bool] = None):
    """Выполняет команду на удаленном сервере VPS через закэшированный асинхронный туннель asyncssh."""
    ip = server['ip']
    port = int(server.get('port', 22) or 22)
    conn_key = ip if port == 22 else f"{ip}:{port}"
    effective_sudo = should_use_ssh_sudo(server) if use_sudo is None else bool(use_sudo)
    cmd_str = format_remote_command(command_args, use_sudo=effective_sudo)
    try:
        conn = await get_ssh_connection(server)
        result = await asyncio.wait_for(conn.run(cmd_str, check=False), timeout=timeout)
        return result.exit_status == 0, result.stdout.strip(), result.stderr.strip()
    except asyncssh.PermissionDenied as e:
        logging.warning("remote_ssh_connection_error_retrying_reconnection", ip, e)
        return False, "", str(e)
    except (asyncssh.Error, OSError, ConnectionError, asyncio.TimeoutError) as e:
        logging.warning("remote_ssh_connection_error_retrying_reconnection", ip, e)
        async with _conn_lock:
            if conn_key in _ssh_connections:
                try:
                    _ssh_connections[conn_key].close()
                except Exception:
                    pass
                del _ssh_connections[conn_key]
        try:
            conn = await get_ssh_connection(server)
            result = await asyncio.wait_for(conn.run(cmd_str, check=False), timeout=timeout)
            return result.exit_status == 0, result.stdout.strip(), result.stderr.strip()
        except Exception as e_retry:
            logging.error("remote_ssh_retry_failed_with_error", ip, e_retry)
            return False, "", str(e_retry)
    except Exception as e:
        logging.error("remote_ssh_critical_error_executing_command", ip, e)
        return False, "", str(e)
