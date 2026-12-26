import logging
from typing import Optional

from core.config import settings
from core.firewall_common import validate_ip_no_zone
from core.messages.router import get_router_text
from .backends import get_router_backend
from .ssh import run_router_ssh_cmd as _ssh_run_router_cmd


def _validate_port(port, allow_zero: bool = False) -> int:
    try:
        p = int(port)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid port: {port}") from exc
    min_p = 0 if allow_zero else 1
    if p < min_p or p > 65535:
        raise ValueError(f"Port out of range: {port}")
    return p


def _validate_proto(proto: str, allow_all: bool = False) -> str:
    p = str(proto or "").strip().lower()
    allowed = {"tcp", "udp", "all"} if allow_all else {"tcp", "udp"}
    if p not in allowed:
        raise ValueError(f"Invalid protocol: {proto}")
    return p


async def run_router_ssh_cmd(command: str, timeout: int = 15):
    """Выполняет SSH-команду на роутере (делегирует в modules.router.ssh)."""
    return await _ssh_run_router_cmd(command, timeout=timeout)


async def ban_router_ip(ip, delay=3600, reason=None):
    """Блокирует весь входящий и исходящий трафик для указанного локального IP-адреса на роутере."""
    if not settings.router_monitor_enable:
        return False, get_router_text("err_monitor_disabled")
    try:
        ip = validate_ip_no_zone(ip)
    except ValueError as err:
        return False, get_router_text("err_invalid_ip", err=err)

    success, desc = await get_router_backend().ban_ip(ip, ssh_cmd=run_router_ssh_cmd)
    if success:
        try:
            import datetime
            from core.db import execute_write

            expire_time = (datetime.datetime.now() + datetime.timedelta(seconds=delay)).isoformat()
            await execute_write(
                "INSERT OR REPLACE INTO temp_bans (server_ip, dst_ip, expire_time, reason) VALUES (?, ?, ?, ?)",
                ("router", ip, expire_time, reason or get_router_text("reason_manual")),
            )
            logging.info("router_ban_temporary_block_of_on_router", ip, delay)
        except Exception as db_err:
            logging.error("router_ban_error_writing_temporary_block_to", db_err)

    return success, desc


async def unban_router_ip(ip):
    """Снимает блокировку для указанного локального IP-адреса на роутере."""
    if not settings.router_monitor_enable:
        return False, get_router_text("err_monitor_disabled")
    try:
        ip = validate_ip_no_zone(ip)
    except ValueError as err:
        return False, get_router_text("err_invalid_ip", err=err)

    success, desc = await get_router_backend().unban_ip(ip, ssh_cmd=run_router_ssh_cmd)
    if not success:
        return False, desc

    try:
        from core.db import execute_write

        await execute_write(
            "DELETE FROM temp_bans WHERE server_ip = ? AND dst_ip = ?",
            ("router", ip),
        )
        logging.info("router_ban_temporary_block_of_successfully_removed", ip)
    except Exception as db_err:
        logging.error("router_ban_error_removing_temporary_block_from", db_err)

    return True, desc


async def get_router_clients():
    """Возвращает список клиентов, подключенных к роутеру (IP, MAC, Hostname, активность)."""
    if not settings.router_monitor_enable:
        return []
    return await get_router_backend().get_clients(ssh_cmd=run_router_ssh_cmd)


async def ban_router_port(ip, port, proto="tcp", delay=3600, reason=None):
    """Блокирует конкретный порт (TCP или UDP) для определенного IP на роутере."""
    if not settings.router_monitor_enable:
        return False, get_router_text("err_monitor_disabled")

    try:
        ip = validate_ip_no_zone(ip)
        port = _validate_port(port, allow_zero=False)
        proto = _validate_proto(proto, allow_all=False)
    except ValueError as err:
        return False, get_router_text("err_invalid_ban_params", err=err)

    success, desc = await get_router_backend().ban_port(ip, port, proto, ssh_cmd=run_router_ssh_cmd)
    if success:
        try:
            import datetime
            from core.db import execute_write

            expire_time = (datetime.datetime.now() + datetime.timedelta(seconds=delay)).isoformat() if delay > 0 else "never"
            await execute_write(
                "INSERT OR REPLACE INTO temp_port_bans (server_ip, client_ip, port, protocol, expire_time, reason) VALUES (?, ?, ?, ?, ?, ?)",
                ("router", ip, port, proto, expire_time, reason or get_router_text("reason_manual")),
            )
            logging.info(f"Port block {port}/{proto} of client {ip} successfully saved to DB")
        except Exception as db_err:
            logging.error(f"Error writing port block to DB: {db_err}")

    return success, desc


async def unban_router_port(ip, port, proto="tcp"):
    """Снимает блокировку конкретного порта для указанного IP на роутере."""
    if not settings.router_monitor_enable:
        return False, get_router_text("err_monitor_disabled")

    try:
        ip = validate_ip_no_zone(ip)
        port = _validate_port(port, allow_zero=False)
        proto = _validate_proto(proto, allow_all=False)
    except ValueError as err:
        return False, get_router_text("err_invalid_unban_params", err=err)

    success, desc = await get_router_backend().unban_port(ip, port, proto, ssh_cmd=run_router_ssh_cmd)
    if not success:
        return False, desc

    try:
        from core.db import execute_write

        await execute_write(
            "DELETE FROM temp_port_bans WHERE server_ip = ? AND client_ip = ? AND port = ? AND protocol = ?",
            ("router", ip, port, proto),
        )
        logging.info(f"Port block {port}/{proto} of client {ip} successfully removed from DB")
    except Exception as db_err:
        logging.error(f"Error removing port block from DB: {db_err}")

    return True, desc


async def allow_router_port(ip: str, port: int, proto: str = "tcp", reason: Optional[str] = None):
    """Разрешает порт (или все порты при port=0) для указанного клиента на роутере."""
    try:
        ip = validate_ip_no_zone(ip)
        port = _validate_port(port, allow_zero=True)
        proto = _validate_proto(proto, allow_all=True)
        if port > 0 and proto == "all":
            raise ValueError("Protocol 'all' requires port=0")
    except ValueError as err:
        return False, get_router_text("err_invalid_allow_params", err=err)

    actual_reason = reason or get_router_text("reason_manual")

    if not settings.router_monitor_enable:
        from core.db import add_router_allowed_port

        await add_router_allowed_port(ip, port, protocol=proto, reason=actual_reason)
        return True, get_router_text("desc_allow_db_only")

    if port == 0:
        await unban_router_ip(ip)
        try:
            from core.db import execute_read_all

            port_bans = await execute_read_all(
                "SELECT port, protocol FROM temp_port_bans WHERE server_ip = 'router' AND client_ip = ?",
                (ip,),
            )
            for pb in port_bans:
                await unban_router_port(ip, int(pb["port"]), proto=pb["protocol"])
        except Exception as err:
            logging.debug("Failed to clear port bans while allowing all ports for %s: %s", ip, err)
    else:
        await unban_router_port(ip, port, proto=proto)

    success, desc = await get_router_backend().allow_port(ip, port, proto, ssh_cmd=run_router_ssh_cmd)
    if success:
        from core.db import add_router_allowed_port

        await add_router_allowed_port(ip, port, protocol=proto, reason=actual_reason)
        logging.info(f"Port {port}/{proto} for router client {ip} successfully allowed and saved to DB")

    return success, desc


async def disallow_router_port(ip: str, port: int, proto: str = "tcp"):
    """Отзывает разрешение порта для указанного клиента на роутере."""
    try:
        ip = validate_ip_no_zone(ip)
        port = _validate_port(port, allow_zero=True)
        proto = _validate_proto(proto, allow_all=True)
        if port > 0 and proto == "all":
            raise ValueError("Protocol 'all' requires port=0")
    except ValueError as err:
        return False, get_router_text("err_invalid_disallow_params", err=err)

    if not settings.router_monitor_enable:
        from core.db import remove_router_allowed_port

        await remove_router_allowed_port(ip, port, protocol=proto)
        return True, get_router_text("desc_disallow_db_only")

    success, desc = await get_router_backend().disallow_port(ip, port, proto, ssh_cmd=run_router_ssh_cmd)
    if not success:
        return False, desc

    from core.db import remove_router_allowed_port

    await remove_router_allowed_port(ip, port, protocol=proto)
    logging.info(f"Port {port}/{proto} for router client {ip} successfully disallowed and removed from DB")
    return True, desc
