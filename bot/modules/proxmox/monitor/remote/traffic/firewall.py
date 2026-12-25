import asyncio
import logging

from core.config import settings
from core.messages.traffic import get_traffic_text
from core.firewall_common import (
    AEGIS_LOG_TAG,
    build_block_args,
    build_check_log_rule_shell,
    build_ensure_log_rule_shell,
    chunk_multiport_ports,
    delete_temp_ban,
    format_cmd_for_ssh,
    get_iptables_bin,
    parse_log_rules_from_save,
    parse_tagged_iptables_save_rules,
    save_temp_ban,
    validate_ip_no_zone,
)
from ..ssh import run_remote_ssh_cmd

_VPS_LOG_PREFIXES = ("REMOTE_CONN:", "REMOTE_CONN_OUT:")

# Память для активных временных блокировок IP на удаленном сервере: (server_ip, dst_ip) -> asyncio.Task
active_remote_blocks = {}


async def cleanup_remote_blocks_on_startup(server):
    """Очищает любые забытые временные блокировки Aegis IPS на удаленном сервере при старте бота."""
    try:
        for save_bin, ipt_bin in (("iptables-save", "iptables"), ("ip6tables-save", "ip6tables")):
            ok, stdout, _ = await run_remote_ssh_cmd(server, [save_bin])
            if not ok:
                continue
            for del_argv in parse_tagged_iptables_save_rules(stdout, ipt_bin):
                await run_remote_ssh_cmd(server, [format_cmd_for_ssh(del_argv)])

        from core.db import execute_write
        await execute_write("DELETE FROM temp_bans WHERE server_ip = ?", (server["ip"],))
        logging.info("remote_ips_successfully_cleared_old_temporary_iptables", server["ip"])
    except Exception as e:
        logging.error("remote_ips_error_trying_to_clear_blocks", server["ip"], e)


def _build_remote_vps_log_specs():
    """Строит список LOG-правил iptables/ip6tables для удалённого VPS."""
    specs = []
    sens_ports = settings.get_sensitive_lxc_ports()
    include_inbound = bool(getattr(settings, "remote_alert_inbound_sensitive", False))
    for chunk in chunk_multiport_ports(sens_ports):
        csv = ",".join(str(p) for p in chunk)
        if include_inbound:
            specs.append((
                "INPUT",
                ["-p", "tcp", "-m", "multiport", "--dports", csv, "-m", "conntrack", "--ctstate", "NEW"],
                "REMOTE_CONN: ",
            ))
        specs.append((
            "OUTPUT",
            ["-p", "tcp", "-m", "multiport", "--dports", csv, "-m", "conntrack", "--ctstate", "NEW"],
            "REMOTE_CONN_OUT: ",
        ))

    if getattr(settings, "remote_monitor_suspicious_outbound", False):
        safe_ports = [80, 443, 53, 123]
        for p in list(getattr(settings, "monitor_lxc_ports_whitelist", []) or []):
            if p not in safe_ports:
                safe_ports.append(p)
        for p in list(getattr(settings, "monitor_lxc_vpn_ports", []) or []):
            if p not in safe_ports:
                safe_ports.append(p)
        for p in sens_ports:
            if p not in safe_ports:
                safe_ports.append(p)
        valid_safe = []
        for p in safe_ports:
            try:
                pi = int(p)
            except (TypeError, ValueError):
                continue
            if 1 <= pi <= 65535 and pi not in valid_safe:
                valid_safe.append(pi)
        # Лимит ядра xt_multiport — максимум 15 портов в одном правиле
        excluded_csv = ",".join(str(p) for p in valid_safe[:15])
        if excluded_csv:
            specs.append((
                "OUTPUT",
                [
                    "-p", "tcp",
                    "-m", "conntrack", "--ctstate", "NEW",
                    "-m", "multiport", "!", "--dports", excluded_csv,
                    "-m", "limit", "--limit", "30/min", "--limit-burst", "60",
                ],
                "REMOTE_CONN_OUT: ",
            ))
    return specs


async def cleanup_remote_vps_iptables(server) -> None:
    """Удаляет LOG-правила REMOTE_CONN / REMOTE_CONN_OUT на удалённом VPS."""
    try:
        for save_bin, ipt_bin in (("iptables-save", "iptables"), ("ip6tables-save", "ip6tables")):
            ok, stdout, _ = await run_remote_ssh_cmd(server, [save_bin])
            if not ok or not stdout:
                continue
            del_cmds = parse_log_rules_from_save(stdout, ipt_bin, prefixes=_VPS_LOG_PREFIXES, tag=AEGIS_LOG_TAG)
            if del_cmds:
                joined = "; ".join(format_cmd_for_ssh(cmd) + " 2>/dev/null || true" for cmd in del_cmds)
                await run_remote_ssh_cmd(server, [joined])
    except Exception as e:
        logging.debug("Error cleaning up remote VPS iptables LOG rules on %s: %s", server.get("ip"), e)


async def setup_remote_vps_iptables(server) -> bool:
    """Устанавливает LOG-правила iptables/ip6tables (REMOTE_CONN / REMOTE_CONN_OUT) на удалённом VPS."""
    specs = _build_remote_vps_log_specs()
    if not specs:
        return False

    try:
        v4_ensure = [build_ensure_log_rule_shell("iptables", ch, args, pfx) for ch, args, pfx in specs]
        # Проверяем, все ли текущие правила уже установлены; если нет (или остались старые INPUT-правила при отключённом REMOTE_ALERT_INBOUND_SENSITIVE) — чистим и ставим заново
        v4_check_parts = [
            build_check_log_rule_shell("iptables", ch, args, pfx)
            for ch, args, pfx in specs
        ]
        if not getattr(settings, "remote_alert_inbound_sensitive", False):
            v4_check_parts.append("! (iptables-save 2>/dev/null | grep -Fq 'REMOTE_CONN: ')")
            v4_check_parts.append("! (ip6tables-save 2>/dev/null | grep -Fq 'REMOTE_CONN: ')")
        v4_checks = " && ".join(v4_check_parts)
        ok_chk, _, _ = await run_remote_ssh_cmd(server, [v4_checks], timeout=10.0)
        if not ok_chk:
            await cleanup_remote_vps_iptables(server)

        v6_cmds = [build_ensure_log_rule_shell("ip6tables", ch, args, pfx) for ch, args, pfx in specs]
        script = (
            " && ".join(v4_ensure)
            + "; if command -v ip6tables >/dev/null 2>&1; then "
            + "; ".join(f"({c} || true)" for c in v6_cmds)
            + "; fi"
        )
        ok, _, stderr = await run_remote_ssh_cmd(server, [script], timeout=15.0)
        if not ok:
            logging.error("error_setting_iptables_log_rules", f"{server.get('ip')}: {stderr}")
            return False
        logging.info("installed_iptables_rule_outbound_host_traffic")
        return True
    except Exception as e:
        logging.error("error_setting_iptables_log_rules", f"{server.get('ip')}: {e}")
        return False


async def block_remote_ip(server, dst_ip, delay=3600, reason=None):
    """Временно блокирует целевой IP на удаленном сервере с помощью iptables/ip6tables (цепочка OUTPUT)."""
    if reason is None:
        reason = get_traffic_text("firewall_default_reason")
    try:
        dst_ip = validate_ip_no_zone(dst_ip)
    except ValueError:
        logging.error("remote_ips_invalid_ip_address_rejected: %s", dst_ip)
        return False

    key = (server["ip"], dst_ip)
    if key in active_remote_blocks:
        active_remote_blocks[key].cancel()

    ipt_bin = get_iptables_bin(dst_ip)
    del_cmd = format_cmd_for_ssh(build_block_args(ipt_bin, "OUTPUT", dst_ip, "delete"))
    add_cmd = format_cmd_for_ssh(build_block_args(ipt_bin, "OUTPUT", dst_ip, "insert"))

    success, _, stderr = await run_remote_ssh_cmd(server, [f"{del_cmd} 2>/dev/null || true; {add_cmd}"])
    if success:
        logging.info("remote_ips_temporarily_blocked_target_ip_for", server["ip"], dst_ip, delay)
        await save_temp_ban(server["ip"], dst_ip, delay, reason)

        async def unblock_task():
            try:
                await asyncio.sleep(delay)
                unblock_cmd = [format_cmd_for_ssh(build_block_args(ipt_bin, "OUTPUT", dst_ip, "delete"))]
                unblock_success, _, unblock_err = await run_remote_ssh_cmd(server, unblock_cmd)
                if unblock_success:
                    await delete_temp_ban(server["ip"], dst_ip)
                    logging.info("remote_ips_temporary_block_of_successfully_removed", server["ip"], dst_ip)
                else:
                    logging.error("remote_ips_failed_to_remove_block_from", server["ip"], dst_ip, unblock_err)
            except asyncio.CancelledError:
                pass
            finally:
                active_remote_blocks.pop(key, None)

        task = asyncio.create_task(unblock_task())
        active_remote_blocks[key] = task
        return True
    else:
        logging.error("remote_ips_error_blocking_via_iptables", server["ip"], dst_ip, stderr)
        return False


async def unban_remote_ip(server, dst_ip):
    """Снимает временную блокировку целевого IP на удаленном сервере вручную."""
    try:
        dst_ip = validate_ip_no_zone(dst_ip)
    except ValueError:
        return False, get_traffic_text("firewall_invalid_ip", ip=dst_ip)

    key = (server["ip"], dst_ip)
    if key in active_remote_blocks:
        active_remote_blocks[key].cancel()
        active_remote_blocks.pop(key, None)

    ipt_bin = get_iptables_bin(dst_ip)
    try:
        cmd = [format_cmd_for_ssh(build_block_args(ipt_bin, "OUTPUT", dst_ip, "delete"))]
        success, _, stderr = await run_remote_ssh_cmd(server, cmd)
        if success:
            await delete_temp_ban(server["ip"], dst_ip)
            logging.info("remote_ips_temporary_block_of_successfully_removed_1", server["ip"], dst_ip)
            return True, get_traffic_text("firewall_remote_unban_success", ip=server["ip"])
        else:
            logging.error("remote_ips_error_unblocking", server["ip"], dst_ip, stderr)
            return False, stderr
    except Exception as e:
        logging.error("remote_ips_exception_while_unblocking", server["ip"], dst_ip, e)
        return False, str(e)
