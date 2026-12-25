import asyncio
import logging
import os
from typing import Callable, Optional

import asyncssh

from core.config import resolve_config_path, settings
from core.messages.router import get_router_text


def resolve_router_ssh_kwargs(*, strict_known_hosts: bool = True, keepalive: bool = False) -> dict:
    """Builds asyncssh.connect kwargs from router settings."""
    key_path = resolve_config_path(settings.router_ssh_key)
    known_hosts = settings.get_ssh_known_hosts() if strict_known_hosts else None

    connect_kwargs: dict = {
        "host": settings.router_ssh_host,
        "port": settings.router_ssh_port,
        "username": settings.router_ssh_user,
        "known_hosts": known_hosts,
        "connect_timeout": 10,
    }
    if keepalive:
        connect_kwargs["keepalive_interval"] = 15
        connect_kwargs["keepalive_count_max"] = 3

    if settings.router_ssh_password:
        connect_kwargs["password"] = settings.router_ssh_password
    elif key_path and os.path.exists(key_path):
        connect_kwargs["client_keys"] = [key_path]
    return connect_kwargs


def _record_bot_socket_port(conn) -> None:
    """Registers local outbound SSH socket port so host IPS ignores bot traffic."""
    try:
        sock = conn.get_extra_info("socket")
        if sock:
            sockname = sock.getsockname()
            if sockname and isinstance(sockname, tuple):
                from core.runtime_state import recent_bot_ports
                recent_bot_ports.append(sockname[1])
                return
    except Exception:
        pass
    try:
        sockname = conn.get_extra_info("sockname")
        if sockname and isinstance(sockname, tuple):
            from core.runtime_state import recent_bot_ports
            recent_bot_ports.append(sockname[1])
    except Exception:
        pass


async def run_router_ssh_cmd(command: str, timeout: int = 15) -> tuple[bool, str, str]:
    """Выполняет SSH-команду на роутере с поддержкой авторизации по паролю или ключу."""
    if not settings.router_monitor_enable:
        return False, "", get_router_text("err_monitor_disabled_cfg")

    try:
        connect_kwargs = resolve_router_ssh_kwargs(strict_known_hosts=False, keepalive=False)
        connect_kwargs["connect_timeout"] = min(timeout, 10)

        async with asyncssh.connect(**connect_kwargs) as conn:
            _record_bot_socket_port(conn)
            result = await asyncio.wait_for(conn.run(command, check=False), timeout=timeout)
            return result.exit_status == 0, result.stdout.strip(), result.stderr.strip()

    except asyncio.TimeoutError:
        logging.error("router_ssh_command_execution_timeout", f"Command timed out after {timeout}s: {command[:80]}")
        return False, "", get_router_text("err_ssh_timeout", timeout=timeout)
    except Exception as e:
        err_msg = str(e) or type(e).__name__
        logging.error("router_ssh_command_execution_error", err_msg)
        return False, "", err_msg


async def _worker_loop(queue: asyncio.Queue, handler, err_log_key: str) -> None:
    """Универсальный потребитель очереди событий роутера."""
    while True:
        try:
            line = await queue.get()
            try:
                await handler(line)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logging.error(err_log_key, e)
            finally:
                queue.task_done()
        except asyncio.CancelledError:
            raise


async def run_router_ssh_stream(
    cmd: str,
    queue_maxsize: int,
    num_workers: int,
    worker_handler,
    worker_err_key: str,
    conn_log_key: str,
    ssh_err_key: str,
    reconn_log_key: str,
    line_filter: Optional[Callable[[str], bool]] = None,
) -> None:
    """Runs a resilient auto-reconnecting SSH stdout stream into bounded async workers."""
    connect_kwargs = resolve_router_ssh_kwargs(strict_known_hosts=True, keepalive=True)
    err_streak = 0
    while True:
        queue: asyncio.Queue = asyncio.Queue(maxsize=queue_maxsize)
        workers = [asyncio.create_task(_worker_loop(queue, worker_handler, worker_err_key)) for _ in range(num_workers)]
        try:
            async with asyncssh.connect(**connect_kwargs) as conn:
                _record_bot_socket_port(conn)
                err_streak = 0
                logging.info(conn_log_key)
                async with conn.create_process(cmd) as process:
                    async for line in process.stdout:
                        if line_filter is not None and not line_filter(line):
                            continue
                        try:
                            queue.put_nowait(line)
                        except asyncio.QueueFull:
                            try:
                                _ = queue.get_nowait()
                                queue.task_done()
                            except (asyncio.QueueEmpty, ValueError):
                                pass
                            queue.put_nowait(line)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            err_streak += 1
            err_msg = str(e) or type(e).__name__
            logging.warning(ssh_err_key, err_msg)
        finally:
            for w in workers:
                w.cancel()
            await asyncio.gather(*workers, return_exceptions=True)

        logging.info(reconn_log_key)
        sleep_sec = 15 if err_streak == 0 else min(15 * (2 ** min(err_streak - 1, 3)), 120)
        await asyncio.sleep(sleep_sec)
