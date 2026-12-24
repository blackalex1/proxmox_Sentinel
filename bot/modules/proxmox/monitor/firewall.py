import os
import platform
import shlex
import subprocess
import logging
from typing import Iterable, List, Optional, Sequence, Tuple

from core.config import settings
from core.firewall_common import (
    AEGIS_LOG_TAG,
    build_ensure_log_rule_shell,
    build_log_rule_args,
    chunk_multiport_ports,
    format_cmd_for_ssh,
    parse_log_rules_from_save,
)
from .trusted_vmids import get_trusted_vpn_vmids_sync

_HOST_PORT_LOG_PREFIXES = ("HOST_CONN:", "HOST_CONN_OUT:")
_ALL_PVE_LOG_PREFIXES = ("LXC_CONN:", "LXC_CONN_OUT:", "HOST_CONN:", "HOST_CONN_OUT:")


def _run_cmd(cmd, timeout: int = 10, **kwargs):
    """Запускает системную команду с обязательным таймаутом."""
    return subprocess.run(cmd, timeout=timeout, **kwargs)


def _get_host_in_ports() -> List[int]:
    return sorted(set([22, 8006] + settings.get_sensitive_lxc_ports()))


def _build_pve_log_specs() -> List[Tuple[str, List[str], str]]:
    """Возвращает целевой список LOG-правил (chain, match_args, log_prefix) для хоста PVE."""
    specs: List[Tuple[str, List[str], str]] = [
        ("FORWARD", ["-m", "physdev", "--physdev-out", "veth+", "-m", "conntrack", "--ctstate", "NEW"], "LXC_CONN: "),
        ("FORWARD", ["-m", "physdev", "--physdev-in", "veth+", "-m", "conntrack", "--ctstate", "NEW"], "LXC_CONN_OUT: "),
    ]
    for chunk in chunk_multiport_ports(_get_host_in_ports()):
        csv = ",".join(str(p) for p in chunk)
        specs.append(("INPUT", ["-p", "tcp", "-m", "multiport", "--dports", csv, "-m", "conntrack", "--ctstate", "NEW"], "HOST_CONN: "))
    for chunk in chunk_multiport_ports(settings.get_sensitive_lxc_ports()):
        csv = ",".join(str(p) for p in chunk)
        specs.append(("OUTPUT", ["-p", "tcp", "-m", "multiport", "--dports", csv, "-m", "conntrack", "--ctstate", "NEW"], "HOST_CONN_OUT: "))
    return specs


def _check_local_log_rule(ipt_bin: str, chain: str, match_args: Sequence[str], log_prefix: str) -> bool:
    for use_comment in (True, False):
        res = _run_cmd(
            build_log_rule_args(ipt_bin, chain, "check", match_args, log_prefix, use_comment=use_comment),
            capture_output=True,
        )
        if res.returncode == 0:
            return True
    return False


def _ensure_local_log_rule(ipt_bin: str, chain: str, match_args: Sequence[str], log_prefix: str, *, required: bool = True) -> bool:
    if _check_local_log_rule(ipt_bin, chain, match_args, log_prefix):
        return True
    try:
        res = _run_cmd(
            build_log_rule_args(ipt_bin, chain, "insert", match_args, log_prefix, use_comment=True),
            capture_output=True,
        )
        if res.returncode != 0:
            _run_cmd(
                build_log_rule_args(ipt_bin, chain, "insert", match_args, log_prefix, use_comment=False),
                check=True,
                capture_output=True,
            )
        return True
    except Exception:
        if required:
            raise
        return False


def _cleanup_local_rules_via_save(ipt_bin: str, save_bin: str, prefixes: Sequence[str]) -> None:
    try:
        save_res = _run_cmd([save_bin], capture_output=True, text=True)
        if save_res.returncode != 0 or not save_res.stdout:
            return
        for del_argv in parse_log_rules_from_save(save_res.stdout, ipt_bin, prefixes=prefixes):
            _run_cmd(del_argv, capture_output=True)
    except FileNotFoundError:
        return
    except Exception as e:
        logging.debug("Local %s cleanup warning: %s", save_bin, e)


def _vpn_container_prefixes(vmid: int) -> Tuple[str, str]:
    return (f"LXC_VPN_LOCAL_OUT_{int(vmid)}: ", "LXC_VPN_LOCAL_OUT: ")


def setup_vpn_container_rules(vmids: Optional[Iterable[int]] = None):
    """Установка logging-правил iptables/ip6tables внутри доверенных контейнеров."""
    if platform.system() != 'Linux' or os.geteuid() != 0:
        return False
    vmids = list(vmids) if vmids is not None else get_trusted_vpn_vmids_sync()
    if not vmids:
        logging.info("internal_traffic_monitoring_vpn_container_disabled")
        return False

    success = True
    match_args = ["-m", "conntrack", "--ctstate", "NEW"]
    for vmid in vmids:
        vmid_int = int(vmid)
        prefix, legacy_prefix = _vpn_container_prefixes(vmid_int)
        try:
            status_check = _run_cmd(
                ["pct", "status", str(vmid_int)],
                capture_output=True,
                text=True,
            )
            if "status: running" not in status_check.stdout:
                logging.info("vpn_container_is_not_running_skipping_rules", vmid_int)
                continue

            # Удаляем устаревшее правило без VMID, если оно осталось от предыдущей версии
            for ipt_bin in ("iptables", "ip6tables"):
                for use_comment in (True, False):
                    _run_cmd(
                        ["pct", "exec", str(vmid_int), "--", *build_log_rule_args(ipt_bin, "OUTPUT", "delete", match_args, legacy_prefix, use_comment=use_comment)],
                        capture_output=True,
                    )

            rule_cmd = build_ensure_log_rule_shell("iptables", "OUTPUT", match_args, prefix)
            ip6_cmd = build_ensure_log_rule_shell("ip6tables", "OUTPUT", match_args, prefix)
            inner_sh = f"{rule_cmd} && (command -v ip6tables >/dev/null 2>&1 && {ip6_cmd} || true)"
            run_res = _run_cmd(["pct", "exec", str(vmid_int), "--", "sh", "-c", inner_sh], capture_output=True, text=True)
            if run_res.returncode != 0:
                raise subprocess.CalledProcessError(run_res.returncode, "pct exec", output=run_res.stdout, stderr=run_res.stderr)
            logging.info("successfully_set_iptables_rule_for_local_processes", vmid_int)
        except Exception as e:
            logging.error("error_setting_iptables_rules_in_vpn_container", vmid_int, e)
            success = False
    return success


def cleanup_vpn_container_rules(target_vmid: Optional[int] = None, vmids: Optional[Iterable[int]] = None):
    """Удаление logging-правил iptables/ip6tables из доверенных контейнеров."""
    if platform.system() != 'Linux' or os.geteuid() != 0:
        return
    if target_vmid is not None:
        target_vmids = [target_vmid]
    elif vmids is not None:
        target_vmids = list(vmids)
    else:
        target_vmids = get_trusted_vpn_vmids_sync("local")

    match_args = ["-m", "conntrack", "--ctstate", "NEW"]
    for vmid in target_vmids:
        vmid_int = int(vmid)
        try:
            status_check = _run_cmd(["pct", "status", str(vmid_int)], capture_output=True, text=True)
            if "status: running" not in status_check.stdout:
                continue
            for ipt_bin in ("iptables", "ip6tables"):
                for pfx in _vpn_container_prefixes(vmid_int):
                    for use_comment in (True, False):
                        _run_cmd(
                            ["pct", "exec", str(vmid_int), "--", *build_log_rule_args(ipt_bin, "OUTPUT", "delete", match_args, pfx, use_comment=use_comment)],
                            capture_output=True,
                        )
            logging.info("iptables_rules_successfully_removed_from_vpn_container", vmid_int)
        except Exception as e:
            logging.error("error_removing_iptables_rules_from_vpn_container", vmid_int, e)


async def ensure_vpn_container_rules_async(host_id: Optional[str] = None, target_vmid: Optional[int] = None, remove: bool = False) -> bool:
    """Асинхронная установка или удаление правил LXC_VPN_LOCAL_OUT_<vmid> на локальном или удалённом PVE."""
    import asyncio
    from modules.proxmox.api import proxmox_manager

    client = proxmox_manager.get_client(host_id)
    if client is None or client.is_local:
        if remove:
            await asyncio.to_thread(cleanup_vpn_container_rules, target_vmid)
            return True
        vmids_arg = [int(target_vmid)] if target_vmid is not None else None
        return await asyncio.to_thread(setup_vpn_container_rules, vmids_arg)

    vmids = [int(target_vmid)] if target_vmid is not None else get_trusted_vpn_vmids_sync(client.host_id)
    if not vmids:
        return True if remove else False

    ok_all = True
    match_args = ["-m", "conntrack", "--ctstate", "NEW"]
    for vmid in vmids:
        vmid_int = int(vmid)
        prefix, legacy_prefix = _vpn_container_prefixes(vmid_int)
        ok_st, out_st, _ = await proxmox_manager.exec_host(client.host_id, ["pct", "status", str(vmid_int)], timeout=10.0)
        if not ok_st or "status: running" not in out_st:
            continue
        if remove:
            del_cmds = []
            for ipt_bin in ("iptables", "ip6tables"):
                for pfx in (prefix, legacy_prefix):
                    for use_comment in (True, False):
                        del_cmds.append(
                            format_cmd_for_ssh(build_log_rule_args(ipt_bin, "OUTPUT", "delete", match_args, pfx, use_comment=use_comment)) + " 2>/dev/null || true"
                        )
            await proxmox_manager.exec_lxc(client.host_id, vmid_int, ["sh", "-c", "; ".join(del_cmds)], timeout=10.0)
        else:
            clean_legacy = []
            for ipt_bin in ("iptables", "ip6tables"):
                for use_comment in (True, False):
                    clean_legacy.append(
                        format_cmd_for_ssh(build_log_rule_args(ipt_bin, "OUTPUT", "delete", match_args, legacy_prefix, use_comment=use_comment)) + " 2>/dev/null || true"
                    )
            ensure_v4 = build_ensure_log_rule_shell("iptables", "OUTPUT", match_args, prefix)
            ensure_v6 = f"(command -v ip6tables >/dev/null 2>&1 && {build_ensure_log_rule_shell('ip6tables', 'OUTPUT', match_args, prefix)} || true)"
            script = "; ".join(clean_legacy + [f"{ensure_v4} && {ensure_v6}"])
            ins_ok, _, err = await proxmox_manager.exec_lxc(client.host_id, vmid_int, ["sh", "-c", script], timeout=10.0)
            if not ins_ok:
                logging.error("error_setting_iptables_rules_in_vpn_container", vmid_int, err)
                ok_all = False
            else:
                logging.info("successfully_set_iptables_rule_for_local_processes", vmid_int)
    return ok_all


async def setup_remote_pve_iptables(host_id: str) -> bool:
    """Устанавливает logging-правила iptables/ip6tables на удалённом Proxmox-хосте по SSH."""
    from modules.proxmox.api import proxmox_manager

    client = proxmox_manager.get_client(host_id)
    if not client or client.is_local or not client.ssh_server:
        return False

    specs = _build_pve_log_specs()
    # Очищаем устаревшие HOST_CONN/HOST_CONN_OUT правила (включая старый 22,8006 без multiport списка), если наборы менялись
    for save_bin, ipt_bin in (("iptables-save", "iptables"), ("ip6tables-save", "ip6tables")):
        ok_save, stdout_save, _ = await proxmox_manager.exec_host(host_id, [save_bin], timeout=10.0)
        if ok_save and stdout_save:
            del_cmds = parse_log_rules_from_save(stdout_save, ipt_bin, prefixes=_HOST_PORT_LOG_PREFIXES, tag=AEGIS_LOG_TAG)
            if del_cmds:
                # Удаляем только правила HOST_CONN / HOST_CONN_OUT (оставляя LXC_CONN нетронутыми), чтобы корректно обновить порты
                host_dels = [
                    format_cmd_for_ssh(cmd) + " 2>/dev/null || true"
                    for cmd in del_cmds
                    if any("HOST_CONN" in tok for tok in cmd)
                ]
                if host_dels:
                    await proxmox_manager.exec_host(host_id, ["; ".join(host_dels)], timeout=10.0)

    v4_cmds = [build_ensure_log_rule_shell("iptables", ch, args, pfx) for ch, args, pfx in specs]
    v6_cmds = [build_ensure_log_rule_shell("ip6tables", ch, args, pfx) for ch, args, pfx in specs]
    script = (
        "modprobe br_netfilter 2>/dev/null || true; "
        "sysctl -w net.bridge.bridge-nf-call-iptables=1 >/dev/null 2>&1 || true; "
        "sysctl -w net.bridge.bridge-nf-call-ip6tables=1 >/dev/null 2>&1 || true; "
        + " && ".join(v4_cmds)
        + "; if command -v ip6tables >/dev/null 2>&1; then "
        + "; ".join(f"({c} || true)" for c in v6_cmds)
        + "; fi"
    )
    ok, _, err = await proxmox_manager.exec_host(host_id, [script], timeout=15.0)
    if not ok:
        logging.error("error_setting_iptables_log_rules", err)
        return False

    await ensure_vpn_container_rules_async(host_id)
    return True


def setup_iptables():
    """Установка logging-правил в iptables/ip6tables для захвата трафика LXC и Хоста."""
    if platform.system() != 'Linux':
        logging.warning("port_traffic_monitoring_is_only_available_on")
        return False

    try:
        if os.geteuid() != 0:
            logging.error("trafik_portov_trebuyutsya_prava_root_sudo_dlya")
            return False

        try:
            subprocess.run(["modprobe", "br_netfilter"], capture_output=True, timeout=3)
            sysctl_check = subprocess.run(
                ["sysctl", "-n", "net.bridge.bridge-nf-call-iptables"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            if sysctl_check.returncode != 0 or sysctl_check.stdout.strip() != "1":
                subprocess.run(
                    ["sysctl", "-w", "net.bridge.bridge-nf-call-iptables=1"],
                    capture_output=True,
                    check=True,
                    timeout=3,
                )
                logging.info("kernel_parameter_sysctl_net_bridge_bridge")
            else:
                logging.info("kernel_parameter_net_bridge_bridge_nf")
            subprocess.run(
                ["sysctl", "-w", "net.bridge.bridge-nf-call-ip6tables=1"],
                capture_output=True,
                timeout=3,
            )
        except Exception as sysctl_err:
            logging.warning("failed_to_configure_bridge-nf-call-iptables_automatically_make_sure", sysctl_err)

        specs = _build_pve_log_specs()
        if not all(_check_local_log_rule("iptables", ch, args, pfx) for ch, args, pfx in specs):
            _cleanup_local_rules_via_save("iptables", "iptables-save", _HOST_PORT_LOG_PREFIXES)
        for ch, args, pfx in specs:
            _ensure_local_log_rule("iptables", ch, args, pfx, required=True)

        # Best-effort IPv6 LOG rules (не прерываем мониторинг IPv4 при отсутствии поддержки ip6tables)
        try:
            if not all(_check_local_log_rule("ip6tables", ch, args, pfx) for ch, args, pfx in specs):
                _cleanup_local_rules_via_save("ip6tables", "ip6tables-save", _HOST_PORT_LOG_PREFIXES)
            for ch, args, pfx in specs:
                _ensure_local_log_rule("ip6tables", ch, args, pfx, required=False)
        except Exception as v6_err:
            logging.debug("Local ip6tables LOG setup skipped: %s", v6_err)

        logging.info("installed_iptables_rule_inbound_lxc_traffic")
        setup_vpn_container_rules()
        return True
    except Exception as e:
        logging.error("error_setting_iptables_log_rules", e)
        return False


def cleanup_iptables():
    """Удаление logging-правил из iptables/ip6tables при завершении работы."""
    if platform.system() != 'Linux' or os.geteuid() != 0:
        return

    try:
        for ipt_bin, save_bin in (("iptables", "iptables-save"), ("ip6tables", "ip6tables-save")):
            _cleanup_local_rules_via_save(ipt_bin, save_bin, _ALL_PVE_LOG_PREFIXES)
            for ch, args, pfx in _build_pve_log_specs():
                for use_comment in (True, False):
                    _run_cmd(
                        build_log_rule_args(ipt_bin, ch, "delete", args, pfx, use_comment=use_comment),
                        capture_output=True,
                    )

        cleanup_vpn_container_rules()
        logging.info("iptables_rules_for_lxc_and_host_traffic")
    except Exception as e:
        logging.error("error_removing_iptables_rules", e)


setup_trusted_container_rules = setup_vpn_container_rules
cleanup_trusted_container_rules = cleanup_vpn_container_rules
