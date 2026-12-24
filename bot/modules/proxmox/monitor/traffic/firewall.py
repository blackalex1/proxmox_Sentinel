import asyncio
import logging
from typing import Optional

from core.messages.traffic import get_traffic_text
from core.firewall_common import (
    AEGIS_TEMP_BLOCK_TAG,
    build_block_args,
    delete_temp_ban,
    get_iptables_bin,
    parse_tagged_iptables_save_rules,
    save_temp_ban,
    validate_ip_no_zone,
)

# Память для временных блокировок на хостах Proxmox: (server_key, dst_ip) -> asyncio.Task
active_local_blocks = {}


async def _exec_iptables(argv, timeout: float = 10.0, host_id: Optional[str] = None) -> tuple[int, str]:
    from modules.proxmox.api import proxmox_manager

    if proxmox_manager.is_local_host(host_id):
        from core.sys_utils import run_local_cmd

        rc, stdout_s, _, timed_out = await run_local_cmd(argv, timeout=timeout)
        if timed_out:
            return 1, ""
        return rc or 0, stdout_s

    ok, stdout, _ = await proxmox_manager.exec_host(host_id, list(argv), timeout=timeout)
    return (0 if ok else 1), (stdout or "")


async def _remove_local_rules(ipt_bin: str, dst_ip: str, host_id: Optional[str] = None) -> bool:
    all_ok = True
    for chain in ("OUTPUT", "FORWARD"):
        rc, _ = await _exec_iptables(build_block_args(ipt_bin, chain, dst_ip, "delete"), host_id=host_id)
        if rc != 0:
            chk_rc, _ = await _exec_iptables(
                [ipt_bin, "-C", chain, "-d", dst_ip, "-m", "comment", "--comment", AEGIS_TEMP_BLOCK_TAG, "-j", "DROP"],
                host_id=host_id,
            )
            if chk_rc == 0:
                all_ok = False
    return all_ok


async def block_local_ip(dst_ip, delay=3600, reason=None, host_id: Optional[str] = None):
    """Временно блокирует целевой IP на указанном хосте Proxmox (OUTPUT + FORWARD)."""
    if reason is None:
        reason = get_traffic_text("firewall_default_reason")
    from modules.proxmox.api import proxmox_manager

    try:
        dst_ip = validate_ip_no_zone(dst_ip)
    except ValueError:
        logging.error("local_ips_invalid_ip_address_rejected: %s", dst_ip)
        return False

    server_key = proxmox_manager.storage_host_key(host_id)
    key = (server_key, dst_ip)
    if key in active_local_blocks:
        active_local_blocks[key].cancel()

    ipt_bin = get_iptables_bin(dst_ip)
    try:
        for chain in ("OUTPUT", "FORWARD"):
            await _exec_iptables(build_block_args(ipt_bin, chain, dst_ip, "delete"), host_id=host_id)
            rc, _ = await _exec_iptables(build_block_args(ipt_bin, chain, dst_ip, "insert"), host_id=host_id)
            if rc != 0:
                logging.error("local_ips_error_blocking_on_proxmox_host", dst_ip, f"iptables exited {rc}")
                return False

        logging.info("local_ips_temporarily_blocked_target_ip_proxmox_host", dst_ip, delay)
        await save_temp_ban(server_key, dst_ip, delay, reason)

        async def unblock_task():
            try:
                await asyncio.sleep(delay)
                removed = await _remove_local_rules(ipt_bin, dst_ip, host_id=host_id)
                if removed:
                    await delete_temp_ban(server_key, dst_ip)
                    logging.info("local_ips_temporary_block_of_on_proxmox", dst_ip)
            except asyncio.CancelledError:
                pass
            finally:
                active_local_blocks.pop(key, None)

        task = asyncio.create_task(unblock_task())
        active_local_blocks[key] = task
        return True
    except Exception as e:
        logging.error("local_ips_error_blocking_on_proxmox_host", dst_ip, e)
        return False


async def cleanup_local_blocks_on_startup(host_id: Optional[str] = None):
    """Очищает забытые временные блокировки Aegis IPS на локальном или удалённом хосте Proxmox."""
    from modules.proxmox.api import proxmox_manager

    server_key = proxmox_manager.storage_host_key(host_id)
    try:
        for save_bin, ipt_bin in (("iptables-save", "iptables"), ("ip6tables-save", "ip6tables")):
            try:
                rc, stdout = await _exec_iptables([save_bin], host_id=host_id)
            except FileNotFoundError:
                continue
            if rc == 0 and stdout:
                for del_argv in parse_tagged_iptables_save_rules(stdout, ipt_bin):
                    await _exec_iptables(del_argv, host_id=host_id)

        from core.db import execute_write
        await execute_write("DELETE FROM temp_bans WHERE server_ip = ?", (server_key,))
        logging.info("local_ips_successfully_cleared_old_temporary_iptables")
    except Exception as e:
        logging.error("local_ips_error_clearing_local_blocks_at", e)


async def unban_local_ip(dst_ip, host_id: Optional[str] = None):
    """Снимает временную блокировку целевого IP на локальном или удалённом хосте Proxmox."""
    from modules.proxmox.api import proxmox_manager

    try:
        dst_ip = validate_ip_no_zone(dst_ip)
    except ValueError:
        return False, get_traffic_text("firewall_invalid_ip", ip=dst_ip)

    server_key = proxmox_manager.storage_host_key(host_id)
    key = (server_key, dst_ip)
    if key in active_local_blocks:
        active_local_blocks[key].cancel()
        active_local_blocks.pop(key, None)
    if dst_ip in active_local_blocks:
        active_local_blocks[dst_ip].cancel()
        active_local_blocks.pop(dst_ip, None)

    ipt_bin = get_iptables_bin(dst_ip)
    try:
        removed = await _remove_local_rules(ipt_bin, dst_ip, host_id=host_id)
        if not removed:
            logging.error("local_ips_error_unblocking_on_proxmox_host", dst_ip, "iptables delete failed")
            return False, get_traffic_text("firewall_local_unban_failed")

        await delete_temp_ban(server_key, dst_ip)
        logging.info("local_ips_temporary_block_of_on_proxmox_1", dst_ip)
        return True, get_traffic_text("firewall_local_unban_success")
    except Exception as e:
        logging.error("local_ips_error_unblocking_on_proxmox_host", dst_ip, e)
        return False, str(e)
