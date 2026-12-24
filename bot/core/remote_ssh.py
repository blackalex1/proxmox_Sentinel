import asyncio
import logging
import shlex
import asyncssh

from core.config import settings
from core.runtime_state import recent_bot_ports

# Хранилище постоянных соединений: server_ip -> asyncssh.SSHClientConnection
_ssh_connections = {}
_conn_lock = asyncio.Lock()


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

                _ssh_connections[conn_key] = conn
                logging.info("remote_ssh_async_connection_successfully_established_and", ip)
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


async def run_remote_ssh_cmd(server, command_args, timeout: float = 30.0):
    """Выполняет команду на удаленном сервере VPS через закэшированный асинхронный туннель asyncssh."""
    ip = server['ip']
    port = int(server.get('port', 22) or 22)
    conn_key = ip if port == 22 else f"{ip}:{port}"
    if isinstance(command_args, (list, tuple)):
        cmd_str = command_args[0] if len(command_args) == 1 else shlex.join(command_args)
    else:
        cmd_str = str(command_args)
    try:
        conn = await get_ssh_connection(server)
        result = await asyncio.wait_for(conn.run(cmd_str, check=False), timeout=timeout)
        return result.exit_status == 0, result.stdout.strip(), result.stderr.strip()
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
