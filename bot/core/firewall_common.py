import datetime
import ipaddress
import logging
import re
import shlex
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

_SS_PROC_RE = re.compile(r'users:\(\("([^"]+)",(?:pid=)?(\d+)')

AEGIS_TEMP_BLOCK_TAG = "AEGIS-TEMP-BLOCK"
AEGIS_LOG_TAG = "AEGIS-IPS-LOG"
DEFAULT_LOG_PREFIXES: Tuple[str, ...] = (
    "LXC_CONN:",
    "LXC_CONN_OUT:",
    "HOST_CONN:",
    "HOST_CONN_OUT:",
    "LXC_VPN_LOCAL_OUT",
    "REMOTE_CONN:",
    "REMOTE_CONN_OUT:",
)
_ALLOWED_CHAINS = ("INPUT", "OUTPUT", "FORWARD")


def extract_host_ip(raw_host: Optional[str]) -> str:
    """Extracts IP/hostname cleanly without port numbers or IPv6 square brackets."""
    if not raw_host:
        return ""
    val = str(raw_host).strip()
    if val.startswith("[") and "]" in val:
        return val[1:val.index("]")]
    if val.count(":") == 1:
        return val.split(":", 1)[0]
    return val


def validate_ip_no_zone(ip_str: str) -> str:
    """Validates an IPv4/IPv6 literal, rejecting scope IDs (%) or shell metacharacters."""
    from core import sentinel_core_bridge

    go_norm = sentinel_core_bridge.validate_ip_no_zone(ip_str)
    if go_norm is not None:
        return go_norm

    raw = str(ip_str).strip()
    if not raw or "%" in raw or "/" in raw or any(ch.isspace() for ch in raw):
        raise ValueError(f"Invalid IP literal: {ip_str!r}")
    addr = ipaddress.ip_address(raw)
    return str(addr)


def validate_ip_or_port_rule(raw_rule: str) -> str:
    """Validates IPv4/IPv6 or IP:port / [IPv6]:port / IP:* rules and returns normalized representation."""
    from core import sentinel_core_bridge

    go_norm = sentinel_core_bridge.validate_ip_or_port_rule(raw_rule)
    if go_norm is not None:
        return go_norm

    val = (raw_rule or "").strip()
    if not val or any(ch.isspace() for ch in val):
        raise ValueError(f"Invalid IP/port rule: {raw_rule!r}")

    # Split optional port part
    host_part = val
    port_part = None
    if val.startswith("["):
        if "]" not in val:
            raise ValueError(f"Unclosed bracket in IPv6 rule: {raw_rule!r}")
        idx = val.index("]")
        host_part = val[1:idx]
        rest = val[idx + 1:]
        if rest:
            if not rest.startswith(":"):
                raise ValueError(f"Invalid suffix after IPv6 bracket: {raw_rule!r}")
            port_part = rest[1:]
    elif val.count(":") == 1:
        host_part, port_part = val.split(":", 1)

    norm_ip = validate_ip_no_zone(host_part)
    if port_part is None:
        return norm_ip

    if port_part == "*":
        normalized_port = "*"
    elif port_part.isdigit():
        p_int = int(port_part)
        if not (1 <= p_int <= 65535):
            raise ValueError(f"Port out of range: {port_part!r}")
        normalized_port = str(p_int)
    else:
        raise ValueError(f"Invalid port value: {port_part!r}")

    if ":" in norm_ip:
        return f"[{norm_ip}]:{normalized_port}"
    return f"{norm_ip}:{normalized_port}"


def get_iptables_bin(ip_str: str) -> str:
    """Returns 'ip6tables' for IPv6 addresses and 'iptables' for IPv4."""
    try:
        clean_ip = validate_ip_no_zone(ip_str)
        addr = ipaddress.ip_address(clean_ip)
        return "ip6tables" if addr.version == 6 else "iptables"
    except ValueError:
        return "ip6tables" if ":" in str(ip_str) else "iptables"


def build_block_args(ipt_bin: str, chain: str, dst_ip: str, action: str) -> List[str]:
    """Builds argument list for iptables/ip6tables temp-block rules."""
    if chain not in _ALLOWED_CHAINS:
        raise ValueError(f"Unsupported chain: {chain}")
    flag = "-I" if action == "insert" else "-D"
    return [
        ipt_bin,
        flag,
        chain,
        "-d",
        dst_ip,
        "-m",
        "comment",
        "--comment",
        AEGIS_TEMP_BLOCK_TAG,
        "-j",
        "DROP",
    ]


def parse_tagged_iptables_save_rules(
    stdout: str, ipt_bin: str, tag: str = AEGIS_TEMP_BLOCK_TAG
) -> List[List[str]]:
    """Safely converts `iptables-save` rules containing `tag` into `[ipt_bin, '-D', ...]` argvs without `eval`."""
    from core import sentinel_core_bridge

    go_cmds = sentinel_core_bridge.extract_iptables_delete_args(stdout, ipt_bin, tag=tag, prefixes=())
    if go_cmds is not None:
        return go_cmds

    cmds: List[List[str]] = []
    for line in (stdout or "").splitlines():
        s = line.strip()
        if tag not in s or not s.startswith("-A "):
            continue
        try:
            tokens = shlex.split(s)
        except ValueError:
            continue
        if len(tokens) < 3 or tokens[0] != "-A" or tokens[1] not in _ALLOWED_CHAINS:
            continue
        cmds.append([ipt_bin, "-D", *tokens[1:]])
    return cmds


async def save_temp_ban(server_ip: str, dst_ip: str, delay: int, reason: str) -> None:
    from core.db import execute_write
    from core.messages.traffic import get_traffic_text

    expire_time = (datetime.datetime.now() + datetime.timedelta(seconds=delay)).isoformat()
    await execute_write(
        "INSERT OR REPLACE INTO temp_bans (server_ip, dst_ip, expire_time, reason) VALUES (?, ?, ?, ?)",
        (server_ip, dst_ip, expire_time, reason or get_traffic_text("firewall_default_reason")),
    )


async def delete_temp_ban(server_ip: str, dst_ip: str) -> None:
    from core.db import execute_write

    await execute_write(
        "DELETE FROM temp_bans WHERE server_ip = ? AND dst_ip = ?",
        (server_ip, dst_ip),
    )


def format_cmd_for_ssh(argv: List[str]) -> str:
    return shlex.join(argv)


def chunk_multiport_ports(ports: Iterable[int], chunk_size: int = 15) -> List[List[int]]:
    """Splits valid sorted TCP/UDP port numbers into <=15-port multiport chunks."""
    unique: List[int] = []
    seen = set()
    for p in ports:
        try:
            pi = int(p)
        except (TypeError, ValueError):
            continue
        if 1 <= pi <= 65535 and pi not in seen:
            seen.add(pi)
            unique.append(pi)
    unique.sort()
    return [unique[i:i + chunk_size] for i in range(0, len(unique), chunk_size)]


def build_log_rule_args(
    ipt_bin: str,
    chain: str,
    action: str,
    match_args: Sequence[str],
    log_prefix: str,
    *,
    use_comment: bool = True,
) -> List[str]:
    """Builds an iptables/ip6tables LOG rule argv safely without shell interpolation."""
    if chain not in _ALLOWED_CHAINS:
        raise ValueError(f"Unsupported chain: {chain}")
    flag_map = {"insert": "-I", "check": "-C", "delete": "-D"}
    if action not in flag_map:
        raise ValueError(f"Unsupported rule action: {action}")
    argv = [ipt_bin, flag_map[action], chain, *match_args]
    if use_comment:
        argv.extend(["-m", "comment", "--comment", AEGIS_LOG_TAG])
    argv.extend(["-j", "LOG", "--log-prefix", log_prefix])
    return argv


def build_check_log_rule_shell(
    ipt_bin: str,
    chain: str,
    match_args: Sequence[str],
    log_prefix: str,
) -> str:
    """Builds a shell expression verifying whether a LOG rule already exists (with or without comment)."""
    chk_tag = format_cmd_for_ssh(build_log_rule_args(ipt_bin, chain, "check", match_args, log_prefix, use_comment=True))
    chk_plain = format_cmd_for_ssh(build_log_rule_args(ipt_bin, chain, "check", match_args, log_prefix, use_comment=False))
    return f"({chk_tag} 2>/dev/null || {chk_plain} 2>/dev/null)"


def build_ensure_log_rule_shell(
    ipt_bin: str,
    chain: str,
    match_args: Sequence[str],
    log_prefix: str,
) -> str:
    """Builds an idempotent shell command that checks/inserts a LOG rule (comment tag with fallback)."""
    chk_both = build_check_log_rule_shell(ipt_bin, chain, match_args, log_prefix).strip("()")
    ins_tag = format_cmd_for_ssh(build_log_rule_args(ipt_bin, chain, "insert", match_args, log_prefix, use_comment=True))
    ins_plain = format_cmd_for_ssh(build_log_rule_args(ipt_bin, chain, "insert", match_args, log_prefix, use_comment=False))
    return f"({chk_both} || {ins_tag} 2>/dev/null || {ins_plain})"


def parse_log_rules_from_save(
    stdout: str,
    ipt_bin: str,
    prefixes: Sequence[str] = DEFAULT_LOG_PREFIXES,
    tag: str = AEGIS_LOG_TAG,
) -> List[List[str]]:
    """Extracts `[ipt_bin, '-D', ...]` deletion argvs for Sentinel LOG rules from `iptables-save` output."""
    from core import sentinel_core_bridge

    go_cmds = sentinel_core_bridge.extract_iptables_delete_args(stdout, ipt_bin, tag=tag, prefixes=prefixes)
    if go_cmds is not None:
        return go_cmds

    cmds: List[List[str]] = []
    for line in (stdout or "").splitlines():
        s = line.strip()
        if not s.startswith("-A "):
            continue
        if tag not in s and not any(pfx in s for pfx in prefixes):
            continue
        try:
            tokens = shlex.split(s)
        except ValueError:
            continue
        if len(tokens) < 3 or tokens[0] != "-A" or tokens[1] not in _ALLOWED_CHAINS:
            continue
        cmds.append([ipt_bin, "-D", *tokens[1:]])
    return cmds


def _normalize_ss_host_port(addr_token: str) -> Optional[int]:
    """Extracts integer port from `ss` Local Address:Port token (supports IPv4 & IPv6%zone)."""
    clean = (addr_token or "").strip()
    if ":" not in clean:
        return None
    if clean.startswith("[") and "]:" in clean:
        port_part = clean.rsplit("]:", 1)[1]
    else:
        port_part = clean.rsplit(":", 1)[1]
    port_part = port_part.split("%", 1)[0]
    if port_part.isdigit():
        return int(port_part)
    return None


def match_ss_local_port(line: str, spt: int) -> bool:
    """Matches spt strictly against the Local Address:Port column of `ss -atnup` output."""
    parts = (line or "").strip().split()
    if len(parts) < 5:
        return False
    target = int(spt)
    for col in (parts[4], parts[3]):
        parsed = _normalize_ss_host_port(col)
        if parsed is not None and parsed == target:
            return True
    return False


def find_ss_process_by_port(ss_output: str, target_port: int) -> Dict[str, Any]:
    """Extracts `{matched, has_process, process_name, pid, local_port}` from `ss -atnup` stdout."""
    from core import sentinel_core_bridge

    go_match = sentinel_core_bridge.match_ss_process_by_port(ss_output or "", int(target_port))
    if go_match is not None:
        return go_match

    matched = False
    for raw_line in (ss_output or "").splitlines():
        if not match_ss_local_port(raw_line, int(target_port)):
            continue
        matched = True
        m = _SS_PROC_RE.search(raw_line)
        if m:
            proc_name, pid_str = m.groups()
            return {
                "matched": True,
                "has_process": True,
                "process_name": proc_name,
                "pid": int(pid_str),
                "local_port": int(target_port),
            }
    return {"matched": matched, "has_process": False, "process_name": "", "pid": 0, "local_port": int(target_port) if matched else 0}
