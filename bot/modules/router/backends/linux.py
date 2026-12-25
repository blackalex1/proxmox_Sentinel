import ipaddress
import logging
import re
from typing import Dict, List, Optional, Tuple

from core.config import settings
from core.messages.router import get_router_text
from .base import SSHRunner


def _default_ssh_cmd() -> SSHRunner:
    from modules.router.router import run_router_ssh_cmd
    return run_router_ssh_cmd


def _ip_family_cmds(ip_str: str) -> tuple[str, str]:
    """Return (nft_family_prefix, iptables_bin) for validated IPv4/IPv6."""
    if ipaddress.ip_address(ip_str).version == 6:
        return "ip6", "ip6tables"
    return "ip", "iptables"


async def _run_router_steps(steps: list[tuple[str, str]], ssh_cmd: SSHRunner) -> tuple[bool, str]:
    """Execute fallback shell command steps in order until one succeeds."""
    last_err = ""
    for cmd, success_desc in steps:
        ok, _, stderr = await ssh_cmd(cmd)
        if ok:
            return True, success_desc
        last_err = stderr or "Command failed"
    return False, last_err


class LinuxRouterBackend:
    """Router backend for Linux-based routers (OpenWrt, Keenetic, Generic iptables/nftables)."""

    def __init__(self, router_type: str = "openwrt"):
        self.router_type = (router_type or "openwrt").strip().lower()

    async def ban_ip(self, ip: str, *, ssh_cmd: Optional[SSHRunner] = None) -> Tuple[bool, str]:
        runner = ssh_cmd or _default_ssh_cmd()
        nft_fam, ipt_bin = _ip_family_cmds(ip)
        if self.router_type == "openwrt":
            steps = [
                (
                    f"nft add rule inet fw4 forward {nft_fam} saddr {ip} drop comment \"ROUTER-IPS-BLOCK\" && "
                    f"nft add rule inet fw4 input {nft_fam} saddr {ip} drop comment \"ROUTER-IPS-BLOCK\"",
                    get_router_text("desc_ban_nftables"),
                ),
                (
                    f"{ipt_bin} -I FORWARD -s {ip} -j DROP -m comment --comment \"ROUTER-IPS-BLOCK\" && "
                    f"{ipt_bin} -I INPUT -s {ip} -j DROP -m comment --comment \"ROUTER-IPS-BLOCK\"",
                    get_router_text("desc_ban_iptables_comment"),
                ),
                (
                    f"{ipt_bin} -I FORWARD -s {ip} -j DROP && {ipt_bin} -I INPUT -s {ip} -j DROP",
                    get_router_text("desc_ban_iptables_plain"),
                ),
            ]
            success, desc = await _run_router_steps(steps, runner)
            if not success:
                desc = get_router_text("desc_openwrt_err", desc=desc)
            return success, desc

        ipt_cmd = (
            f"({ipt_bin} -w -I FORWARD -s {ip} -j DROP 2>/dev/null || {ipt_bin} -I FORWARD -s {ip} -j DROP) && "
            f"({ipt_bin} -w -I INPUT -s {ip} -j DROP 2>/dev/null || {ipt_bin} -I INPUT -s {ip} -j DROP)"
        )
        ok, _, stderr = await runner(ipt_cmd)
        ok_desc = get_router_text("desc_ban_keenetic" if self.router_type == "keenetic" else "desc_ban_generic")
        return (True, ok_desc) if ok else (False, stderr)

    async def unban_ip(self, ip: str, *, ssh_cmd: Optional[SSHRunner] = None) -> Tuple[bool, str]:
        runner = ssh_cmd or _default_ssh_cmd()
        nft_fam, ipt_bin = _ip_family_cmds(ip)
        if self.router_type == "openwrt":
            combined_cmd = (
                f"{ipt_bin} -D FORWARD -s {ip} -j DROP -m comment --comment \"ROUTER-IPS-BLOCK\" 2>/dev/null; "
                f"{ipt_bin} -D INPUT -s {ip} -j DROP -m comment --comment \"ROUTER-IPS-BLOCK\" 2>/dev/null; "
                f"{ipt_bin} -D FORWARD -s {ip} -j DROP 2>/dev/null; "
                f"{ipt_bin} -D INPUT -s {ip} -j DROP 2>/dev/null; "
                f"nft delete rule inet fw4 forward {nft_fam} saddr {ip} drop 2>/dev/null; "
                f"nft delete rule inet fw4 input {nft_fam} saddr {ip} drop 2>/dev/null; "
                "true"
            )
        else:
            combined_cmd = (
                f"for i in 1 2 3; do {ipt_bin} -w -D FORWARD -s {ip} -j DROP 2>/dev/null || {ipt_bin} -D FORWARD -s {ip} -j DROP 2>/dev/null || break; done; "
                f"for i in 1 2 3; do {ipt_bin} -w -D INPUT -s {ip} -j DROP 2>/dev/null || {ipt_bin} -D INPUT -s {ip} -j DROP 2>/dev/null || break; done; "
                "true"
            )
        ok, _, stderr = await runner(combined_cmd)
        if not ok:
            return False, stderr or get_router_text("desc_unban_failed")
        return True, get_router_text("desc_unban_success")

    async def ban_port(self, ip: str, port: int, proto: str, *, ssh_cmd: Optional[SSHRunner] = None) -> Tuple[bool, str]:
        runner = ssh_cmd or _default_ssh_cmd()
        nft_fam, ipt_bin = _ip_family_cmds(ip)
        if self.router_type == "openwrt":
            steps = [
                (
                    f"nft add rule inet fw4 forward {nft_fam} saddr {ip} {proto} dport {port} drop comment \"SENTINEL-PORT-BLOCK\" && "
                    f"nft add rule inet fw4 input {nft_fam} saddr {ip} {proto} dport {port} drop comment \"SENTINEL-PORT-BLOCK\"",
                    get_router_text("desc_ban_port_nft", port=port, proto=proto),
                ),
                (
                    f"{ipt_bin} -I FORWARD -s {ip} -p {proto} --dport {port} -j DROP -m comment --comment \"SENTINEL-PORT-BLOCK\" && "
                    f"{ipt_bin} -I INPUT -s {ip} -p {proto} --dport {port} -j DROP -m comment --comment \"SENTINEL-PORT-BLOCK\"",
                    get_router_text("desc_ban_port_ipt_comment", port=port, proto=proto),
                ),
                (
                    f"{ipt_bin} -I FORWARD -s {ip} -p {proto} --dport {port} -j DROP && "
                    f"{ipt_bin} -I INPUT -s {ip} -p {proto} --dport {port} -j DROP",
                    get_router_text("desc_ban_port_ipt_plain", port=port, proto=proto),
                ),
            ]
            success, desc = await _run_router_steps(steps, runner)
            if not success:
                desc = get_router_text("desc_err_prefix", desc=desc)
            return success, desc

        ipt_cmd = f"{ipt_bin} -I FORWARD -s {ip} -p {proto} --dport {port} -j DROP && {ipt_bin} -I INPUT -s {ip} -p {proto} --dport {port} -j DROP"
        ok, _, stderr = await runner(ipt_cmd)
        return (True, get_router_text("desc_ban_port_generic", port=port, proto=proto)) if ok else (False, stderr)

    async def unban_port(self, ip: str, port: int, proto: str, *, ssh_cmd: Optional[SSHRunner] = None) -> Tuple[bool, str]:
        runner = ssh_cmd or _default_ssh_cmd()
        nft_fam, ipt_bin = _ip_family_cmds(ip)
        if self.router_type == "openwrt":
            combined_cmd = (
                f"{ipt_bin} -D FORWARD -s {ip} -p {proto} --dport {port} -j DROP -m comment --comment \"SENTINEL-PORT-BLOCK\" 2>/dev/null; "
                f"{ipt_bin} -D INPUT -s {ip} -p {proto} --dport {port} -j DROP -m comment --comment \"SENTINEL-PORT-BLOCK\" 2>/dev/null; "
                f"{ipt_bin} -D FORWARD -s {ip} -p {proto} --dport {port} -j DROP 2>/dev/null; "
                f"{ipt_bin} -D INPUT -s {ip} -p {proto} --dport {port} -j DROP 2>/dev/null; "
                f"nft delete rule inet fw4 forward {nft_fam} saddr {ip} {proto} dport {port} drop 2>/dev/null; "
                f"nft delete rule inet fw4 input {nft_fam} saddr {ip} {proto} dport {port} drop 2>/dev/null; "
                "true"
            )
        else:
            combined_cmd = (
                f"for i in 1 2 3; do {ipt_bin} -D FORWARD -s {ip} -p {proto} --dport {port} -j DROP 2>/dev/null || break; done; "
                f"for i in 1 2 3; do {ipt_bin} -D INPUT -s {ip} -p {proto} --dport {port} -j DROP 2>/dev/null || break; done; "
                "true"
            )

        ok, _, stderr = await runner(combined_cmd)
        if not ok:
            return False, stderr or get_router_text("desc_unban_port_failed")
        return True, get_router_text("desc_unban_port_success")

    async def allow_port(self, ip: str, port: int, proto: str, *, ssh_cmd: Optional[SSHRunner] = None) -> Tuple[bool, str]:
        runner = ssh_cmd or _default_ssh_cmd()
        nft_fam, ipt_bin = _ip_family_cmds(ip)
        is_all = (port == 0 or proto == "all")
        if self.router_type == "openwrt":
            if is_all:
                steps = [
                    (
                        f"nft insert rule inet fw4 forward {nft_fam} saddr {ip} accept comment \"SENTINEL-PORT-ALLOW\" && "
                        f"nft insert rule inet fw4 input {nft_fam} saddr {ip} accept comment \"SENTINEL-PORT-ALLOW\"",
                        get_router_text("desc_allow_all_nft"),
                    ),
                    (
                        f"{ipt_bin} -I FORWARD 1 -s {ip} -j ACCEPT -m comment --comment \"SENTINEL-PORT-ALLOW\" && "
                        f"{ipt_bin} -I INPUT 1 -s {ip} -j ACCEPT -m comment --comment \"SENTINEL-PORT-ALLOW\"",
                        get_router_text("desc_allow_all_ipt_comment"),
                    ),
                    (
                        f"{ipt_bin} -I FORWARD 1 -s {ip} -j ACCEPT && {ipt_bin} -I INPUT 1 -s {ip} -j ACCEPT",
                        get_router_text("desc_allow_all_ipt"),
                    ),
                ]
            else:
                steps = [
                    (
                        f"nft insert rule inet fw4 forward {nft_fam} saddr {ip} {proto} dport {port} accept comment \"SENTINEL-PORT-ALLOW\" && "
                        f"nft insert rule inet fw4 input {nft_fam} saddr {ip} {proto} dport {port} accept comment \"SENTINEL-PORT-ALLOW\"",
                        get_router_text("desc_allow_port_nft", port=port, proto=proto),
                    ),
                    (
                        f"{ipt_bin} -I FORWARD 1 -s {ip} -p {proto} --dport {port} -j ACCEPT -m comment --comment \"SENTINEL-PORT-ALLOW\" && "
                        f"{ipt_bin} -I INPUT 1 -s {ip} -p {proto} --dport {port} -j ACCEPT -m comment --comment \"SENTINEL-PORT-ALLOW\"",
                        get_router_text("desc_allow_port_ipt_comment", port=port, proto=proto),
                    ),
                    (
                        f"{ipt_bin} -I FORWARD 1 -s {ip} -p {proto} --dport {port} -j ACCEPT && "
                        f"{ipt_bin} -I INPUT 1 -s {ip} -p {proto} --dport {port} -j ACCEPT",
                        get_router_text("desc_allow_port_ipt", port=port, proto=proto),
                    ),
                ]
            return await _run_router_steps(steps, runner)

        if is_all:
            ipt_cmd = f"{ipt_bin} -I FORWARD 1 -s {ip} -j ACCEPT && {ipt_bin} -I INPUT 1 -s {ip} -j ACCEPT"
            ok_msg = get_router_text("desc_allow_all_generic")
        else:
            ipt_cmd = f"{ipt_bin} -I FORWARD 1 -s {ip} -p {proto} --dport {port} -j ACCEPT && {ipt_bin} -I INPUT 1 -s {ip} -p {proto} --dport {port} -j ACCEPT"
            ok_msg = get_router_text("desc_allow_port_generic", port=port, proto=proto)
        ok, _, stderr = await runner(ipt_cmd)
        return (True, ok_msg) if ok else (False, stderr)

    async def disallow_port(self, ip: str, port: int, proto: str, *, ssh_cmd: Optional[SSHRunner] = None) -> Tuple[bool, str]:
        runner = ssh_cmd or _default_ssh_cmd()
        nft_fam, ipt_bin = _ip_family_cmds(ip)
        is_all = (port == 0 or proto == "all")
        if self.router_type == "openwrt":
            if is_all:
                combined_cmd = (
                    f"{ipt_bin} -D FORWARD -s {ip} -j ACCEPT -m comment --comment \"SENTINEL-PORT-ALLOW\" 2>/dev/null; "
                    f"{ipt_bin} -D INPUT -s {ip} -j ACCEPT -m comment --comment \"SENTINEL-PORT-ALLOW\" 2>/dev/null; "
                    f"{ipt_bin} -D FORWARD -s {ip} -j ACCEPT 2>/dev/null; "
                    f"{ipt_bin} -D INPUT -s {ip} -j ACCEPT 2>/dev/null; "
                    f"nft delete rule inet fw4 forward {nft_fam} saddr {ip} accept 2>/dev/null; "
                    f"nft delete rule inet fw4 input {nft_fam} saddr {ip} accept 2>/dev/null; "
                    "true"
                )
            else:
                combined_cmd = (
                    f"{ipt_bin} -D FORWARD -s {ip} -p {proto} --dport {port} -j ACCEPT -m comment --comment \"SENTINEL-PORT-ALLOW\" 2>/dev/null; "
                    f"{ipt_bin} -D INPUT -s {ip} -p {proto} --dport {port} -j ACCEPT -m comment --comment \"SENTINEL-PORT-ALLOW\" 2>/dev/null; "
                    f"{ipt_bin} -D FORWARD -s {ip} -p {proto} --dport {port} -j ACCEPT 2>/dev/null; "
                    f"{ipt_bin} -D INPUT -s {ip} -p {proto} --dport {port} -j ACCEPT 2>/dev/null; "
                    f"nft delete rule inet fw4 forward {nft_fam} saddr {ip} {proto} dport {port} accept 2>/dev/null; "
                    f"nft delete rule inet fw4 input {nft_fam} saddr {ip} {proto} dport {port} accept 2>/dev/null; "
                    "true"
                )
        else:
            if is_all:
                combined_cmd = (
                    f"for i in 1 2 3; do {ipt_bin} -D FORWARD -s {ip} -j ACCEPT 2>/dev/null || break; done; "
                    f"for i in 1 2 3; do {ipt_bin} -D INPUT -s {ip} -j ACCEPT 2>/dev/null || break; done; "
                    "true"
                )
            else:
                combined_cmd = (
                    f"for i in 1 2 3; do {ipt_bin} -D FORWARD -s {ip} -p {proto} --dport {port} -j ACCEPT 2>/dev/null || break; done; "
                    f"for i in 1 2 3; do {ipt_bin} -D INPUT -s {ip} -p {proto} --dport {port} -j ACCEPT 2>/dev/null || break; done; "
                    "true"
                )

        ok, _, stderr = await runner(combined_cmd)
        if not ok:
            return False, stderr or get_router_text("desc_disallow_failed")
        return True, get_router_text("desc_disallow_success")

    async def get_clients(self, *, ssh_cmd: Optional[SSHRunner] = None) -> List[Dict]:
        runner = ssh_cmd or _default_ssh_cmd()
        cmd = (
            "cat /tmp/dhcp.leases 2>/dev/null; "
            "echo '===ARP==='; "
            "cat /proc/net/arp 2>/dev/null || arp -an 2>/dev/null; "
            "echo '===KEENETIC==='; "
            "ndmc -c 'show ip dhcp bindings' 2>/dev/null; "
            "true"
        )
        ok, stdout, stderr = await runner(cmd)
        if not ok:
            logging.error(f"Failed to fetch router clients: {stderr}")
            return []

        clients: Dict[str, Dict] = {}
        parts_str = stdout.split("===ARP===")
        dhcp_part = parts_str[0]
        remaining_part = parts_str[1] if len(parts_str) > 1 else ""
        arp_parts = remaining_part.split("===KEENETIC===")
        arp_part = arp_parts[0]
        keenetic_part = arp_parts[1] if len(arp_parts) > 1 else ""

        for line in dhcp_part.splitlines():
            tokens = line.strip().split()
            if len(tokens) >= 4:
                mac = tokens[1].lower()
                ip = tokens[2]
                hostname = tokens[3]
                if hostname == "*":
                    hostname = get_router_text("hostname_unknown")
                if ip.startswith("169.254.") or ip == "0.0.0.0":
                    continue
                clients[ip] = {"ip": ip, "mac": mac, "hostname": hostname, "active": False}

        if keenetic_part:
            for block in keenetic_part.split("lease:"):
                ip = mac = hostname = None
                for line in block.splitlines():
                    line = line.strip()
                    if line.startswith("ip:"):
                        ip = line.split(":", 1)[1].strip()
                    elif line.startswith("mac:"):
                        mac = line.split(":", 1)[1].strip().lower()
                    elif line.startswith("hostname:"):
                        hostname = line.split(":", 1)[1].strip()
                    elif line.startswith("name:") and not hostname:
                        hostname = line.split(":", 1)[1].strip()
                if ip and mac:
                    if ip.startswith("169.254.") or ip == "0.0.0.0":
                        continue
                    if not hostname or hostname == "*":
                        hostname = get_router_text("hostname_unknown")
                    clients[ip] = {"ip": ip, "mac": mac, "hostname": hostname, "active": False}

        for line in arp_part.splitlines():
            line = line.strip()
            if not line or "IP address" in line:
                continue
            tokens = line.split()
            if len(tokens) >= 4 and ":" in tokens[3]:
                ip = tokens[0]
                mac = tokens[3].lower()
                is_active = tokens[2] != "0x0"
                if ip.startswith("169.254.") or ip == "0.0.0.0":
                    continue
                if ip in clients:
                    clients[ip]["active"] = is_active
                    if not clients[ip]["mac"]:
                        clients[ip]["mac"] = mac
                else:
                    clients[ip] = {
                        "ip": ip,
                        "mac": mac,
                        "hostname": get_router_text("hostname_unknown"),
                        "active": is_active,
                    }
            else:
                match = re.search(r"\((.*?)\) at (.*?) ", line)
                if match:
                    ip = match.group(1)
                    mac = match.group(2).lower()
                    is_active = "<incomplete>" not in line and "(incomplete)" not in line
                    if ip.startswith("169.254.") or ip == "0.0.0.0":
                        continue
                    if ip in clients:
                        clients[ip]["active"] = is_active
                        if not clients[ip]["mac"]:
                            clients[ip]["mac"] = mac
                    else:
                        clients[ip] = {
                            "ip": ip,
                            "mac": mac,
                            "hostname": get_router_text("hostname_unknown"),
                            "active": is_active,
                        }

        for self_ip in ["127.0.0.1", "0.0.0.0", settings.router_ssh_host]:
            clients.pop(self_ip, None)

        return sorted(list(clients.values()), key=lambda c: c["ip"])

    async def list_blocked_ips(self, *, ssh_cmd: Optional[SSHRunner] = None) -> Tuple[bool, Dict[str, List[str]], str]:
        runner = ssh_cmd or _default_ssh_cmd()
        cmd = "iptables -S INPUT 2>/dev/null; iptables -S FORWARD 2>/dev/null; nft list table inet fw4 2>/dev/null; true"
        ok, stdout, stderr = await runner(cmd)
        if not ok:
            return False, {}, stderr or stdout

        from core import sentinel_core_bridge

        raw_detected = sentinel_core_bridge.extract_router_blocked_ips(stdout)
        if raw_detected is None:
            raw_detected = {}
            for line in stdout.splitlines():
                line_strip = line.strip()
                if not line_strip:
                    continue

                ip = None
                if "ROUTER-IPS-BLOCK" in line_strip:
                    if "-j DROP" in line_strip:
                        ip_match = re.search(r"-s\s+([0-9a-fA-F\.\:]+)(?:/\d+)?(?:\s+|$)", line_strip)
                        if ip_match:
                            ip = ip_match.group(1)
                    elif "drop" in line_strip and ("saddr" in line_strip or "ip saddr" in line_strip):
                        ip_match = re.search(r"saddr\s+([0-9a-fA-F\.\:]+)(?:/\d+)?(?:\s+|$)", line_strip)
                        if ip_match:
                            ip = ip_match.group(1)
                elif "comment" not in line_strip:
                    bare_ipt = re.match(
                        r"^-A\s+(?:INPUT|FORWARD)\s+-s\s+([0-9a-fA-F\.\:]+)(?:/(?:32|128))?\s+-j\s+DROP$",
                        line_strip,
                    )
                    bare_nft = re.match(
                        r"^(?:ip6?\s+)?saddr\s+([0-9a-fA-F\.\:]+)(?:/(?:32|128))?(?:\s+counter\s+packets\s+\d+\s+bytes\s+\d+)?\s+drop$",
                        line_strip,
                    )
                    if bare_ipt:
                        ip = bare_ipt.group(1)
                    elif bare_nft:
                        ip = bare_nft.group(1)

                if ip:
                    raw_detected.setdefault(ip, []).append(line_strip)

        return True, raw_detected, ""

    async def setup_logging_rules(self, *, ssh_cmd: Optional[SSHRunner] = None, skip_remove: bool = False) -> bool:
        runner = ssh_cmd or _default_ssh_cmd()
        if not settings.router_monitor_enable:
            logging.warning("router_ips_router_monitoring_is_disabled_in")
            return False

        sensitive_ports = settings.get_router_sensitive_ports()
        ports_str = ",".join(str(p) for p in sensitive_ports)
        if not ports_str:
            return False

        logging.info("router_ips_configuring_logging_rules_router_ports", ports_str)
        if not skip_remove:
            await self.remove_logging_rules(ssh_cmd=runner)

        path_prefix = "export PATH=$PATH:/sbin:/usr/sbin:/opt/bin:/opt/sbin; "
        if self.router_type == "openwrt":
            nft_cmd = (
                f"{path_prefix}nft add rule inet fw4 forward tcp dport {{ {ports_str} }} log prefix \"ROUTER-IPS: \" && "
                f"{path_prefix}nft add rule inet fw4 input tcp dport {{ {ports_str} }} log prefix \"ROUTER-IPS: \""
            )
            success, _, stderr = await runner(nft_cmd)
            if success:
                logging.info("router_ips_logging_rules_successfully_added_nftables_openwrt")
                return True
            logging.warning("router_ips_failed_to_configure_nftables_trying", stderr)

            ipt_cmd = (
                f"{path_prefix}iptables -I FORWARD -p tcp -m multiport --dports {ports_str} -j LOG --log-prefix \"ROUTER-IPS: \" -m comment --comment \"ROUTER-IPS-LOG\" && "
                f"{path_prefix}iptables -I INPUT -p tcp -m multiport --dports {ports_str} -j LOG --log-prefix \"ROUTER-IPS: \" -m comment --comment \"ROUTER-IPS-LOG\""
            )
            success, _, stderr = await runner(ipt_cmd)
            if success:
                logging.info("router_ips_logging_rules_successfully_added_nftables_openwrt_1")
                return True
            logging.warning("router_ips_failed_to_configure_iptables_with", stderr)

        success_all = True
        for port in sensitive_ports:
            ipt_single_cmd = (
                f"{path_prefix}iptables -I FORWARD -p tcp --dport {port} -j LOG --log-prefix \"ROUTER-IPS: \" && "
                f"{path_prefix}iptables -I INPUT -p tcp --dport {port} -j LOG --log-prefix \"ROUTER-IPS: \""
            )
            success, _, stderr = await runner(ipt_single_cmd)
            if not success:
                success_all = False
                logging.error("router_ips_failed_configure_logging_port", port, stderr)

        if success_all:
            logging.info("router_ips_successfully_added_individual_logging_rules_iptables")
            return True

        logging.error("router_ips_failed_configure_logging_rules_router_any")
        return False

    async def remove_logging_rules(self, *, ssh_cmd: Optional[SSHRunner] = None) -> None:
        runner = ssh_cmd or _default_ssh_cmd()
        if not settings.router_monitor_enable:
            return

        sensitive_ports = settings.get_router_sensitive_ports()
        ports_str = ",".join(str(p) for p in sensitive_ports)
        if not ports_str:
            return

        path_prefix = "export PATH=$PATH:/sbin:/usr/sbin:/opt/bin:/opt/sbin; "
        if self.router_type == "openwrt":
            for cmd in (
                f"{path_prefix}iptables -D FORWARD -p tcp -m multiport --dports {ports_str} -j LOG --log-prefix \"ROUTER-IPS: \" -m comment --comment \"ROUTER-IPS-LOG\"",
                f"{path_prefix}iptables -D INPUT -p tcp -m multiport --dports {ports_str} -j LOG --log-prefix \"ROUTER-IPS: \" -m comment --comment \"ROUTER-IPS-LOG\"",
                f"{path_prefix}iptables -D FORWARD -p tcp -m multiport --dports {ports_str} -j LOG --log-prefix \"ROUTER-IPS: \"",
                f"{path_prefix}iptables -D INPUT -p tcp -m multiport --dports {ports_str} -j LOG --log-prefix \"ROUTER-IPS: \"",
                (
                    f"{path_prefix}"
                    "for chain in forward input; do "
                    "nft -a list chain inet fw4 $chain 2>/dev/null | awk '/ROUTER-IPS: / {print $NF}' | while read -r h; do "
                    "[ -n \"$h\" ] && nft delete rule inet fw4 $chain handle \"$h\" 2>/dev/null; "
                    "done; "
                    "done; true"
                ),
            ):
                await runner(cmd)
        else:
            await runner(f"{path_prefix}iptables -D FORWARD -p tcp -m multiport --dports {ports_str} -j LOG --log-prefix \"ROUTER-IPS: \"")
            await runner(f"{path_prefix}iptables -D INPUT -p tcp -m multiport --dports {ports_str} -j LOG --log-prefix \"ROUTER-IPS: \"")

        for port in sensitive_ports:
            ipt_single_del = (
                f"{path_prefix}iptables -D FORWARD -p tcp --dport {port} -j LOG --log-prefix \"ROUTER-IPS: \" && "
                f"{path_prefix}iptables -D INPUT -p tcp --dport {port} -j LOG --log-prefix \"ROUTER-IPS: \""
            )
            await runner(ipt_single_del)
