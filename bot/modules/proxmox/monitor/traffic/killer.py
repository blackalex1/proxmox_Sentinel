import asyncio
import logging
from typing import Optional
from core.config import settings
from core.firewall_common import find_ss_process_by_port


def _is_self_or_child_pid(target_pid: int) -> bool:
    import os
    try:
        if target_pid == os.getpid():
            return True
        if getattr(settings, 'ips_temp_whitelist_cmdline', None):
            cmdline_path = f"/proc/{target_pid}/cmdline"
            if os.path.exists(cmdline_path):
                with open(cmdline_path, "r") as f:
                    if settings.ips_temp_whitelist_cmdline in f.read():
                        return True
        status_path = f"/proc/{target_pid}/status"
        if os.path.exists(status_path):
            with open(status_path, "r") as f:
                for status_line in f:
                    if status_line.startswith("PPid:"):
                        if int(status_line.split()[1]) == os.getpid():
                            return True
                        break
    except Exception:
        pass
    return False


async def get_and_kill_local_or_lxc_process(vmid, spt, host_id: Optional[str] = None):
    """
    Находит и убивает процесс по порту источника на указанном хосте Proxmox (локальном или удалённом по SSH).
    Если vmid == 0, ищет на хосте Proxmox; если vmid > 0 — внутри LXC через 'pct exec'.
    Возвращает кортеж (proc_name, pid) в случае успеха, иначе (None, None).
    """
    from modules.proxmox.api import proxmox_manager

    is_host = (vmid == 0)
    is_local_pve = proxmox_manager.is_local_host(host_id)
    try:
        cmd = ["ss", "-atnup"] if is_host else ["pct", "exec", str(vmid), "--", "ss", "-atnup"]
        logging.info("local_ips_running_command" if is_host else "lxc_ips_running_command", ' '.join(cmd))

        _, stdout, _ = await proxmox_manager.exec_host(host_id, cmd, timeout=10.0, capture_stderr=False)
        if is_host:
            logging.info("local_ips_vyvod_ss_pervykh_500_simvolov", stdout[:500])
        else:
            logging.info("lxc_ips_vyvod_ss_v_lxc_pervykh", vmid, stdout[:500])

        ss_match = find_ss_process_by_port(stdout, int(spt))
        matched = bool(ss_match.get("matched"))
        if matched and ss_match.get("has_process"):
            proc_name = str(ss_match.get("process_name") or "")
            pid = str(ss_match.get("pid") or "")
            if is_host:
                logging.info("local_ips_found_match_line_port", spt, f"{proc_name}:{pid}")
            else:
                logging.info("lxc_ips_found_match_line_lxc_port", vmid, spt, f"{proc_name}:{pid}")

            if proc_name and pid.isdigit():
                if is_host and is_local_pve and _is_self_or_child_pid(int(pid)):
                    logging.info("local_ips_protsess_pid_yavlyaetsya_samim_botom", proc_name, pid)
                    return proc_name, "WHITELISTED"

                node = proxmox_manager.storage_host_key(host_id) if is_host else proxmox_manager.lxc_node_key(host_id, int(vmid))
                from core.db import is_whitelisted
                proc_name_lower = proc_name.lower().strip()
                is_critical = (
                    any(kw in proc_name_lower for kw in ["hysteria", "xray", "sing-box"]) or
                    settings.is_process_whitelisted(proc_name) or
                    await is_whitelisted(node, process=proc_name)
                )
                if is_critical:
                    if is_host:
                        logging.info("local_ips_protsess_pid_na_khoste_v", proc_name, pid)
                    else:
                        logging.info("lxc_ips_protsess_pid_v_lxc_v", proc_name, pid, vmid)
                    return proc_name, "WHITELISTED"

                kill_cmd = ["kill", "-9", pid] if is_host else ["pct", "exec", str(vmid), "--", "kill", "-9", pid]
                await proxmox_manager.exec_host(
                    host_id, kill_cmd, timeout=5.0, capture_stdout=False, capture_stderr=False
                )
                if is_host:
                    logging.info("local_ips_process_pid_host_port_successfully_terminated", proc_name, pid, spt)
                else:
                    logging.info("lxc_ips_process_pid_inside_lxc_port_successfully", proc_name, pid, vmid, spt)
                return proc_name, pid

        if not matched:
            if is_host:
                logging.warning("local_ips_no_connection_to_port_found", spt)
            else:
                logging.warning("lxc_ips_no_connection_to_port_inside", spt, vmid)
    except Exception as e:
        logging.error("lxc_local_ips_error_searching_and_killing", e)
    return None, None
