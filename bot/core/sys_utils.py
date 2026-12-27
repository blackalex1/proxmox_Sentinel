import asyncio
import logging
import os
import platform
import re
import socket
import subprocess
import time
from typing import Any, Optional, Sequence, Tuple

from core.config import settings
from core.runtime_state import is_recent_bot_port, process_has_bot_token, recent_bot_ports

bot_public_ip = None
_bot_public_ip_ts = 0.0
_BOT_PUBLIC_IP_TTL_SEC = 300.0
_host_local_ips_cache = set()
_host_local_ips_last_check = 0.0


def get_child_pids(parent_pid):
    """Рекурсивно находит все PID дочерних процессов для заданного parent_pid."""
    children = []
    try:
        if not os.path.exists('/proc'):
            return children
        for pid_dir in os.listdir('/proc'):
            if not pid_dir.isdigit():
                continue
            pid = int(pid_dir)
            try:
                with open(f'/proc/{pid}/stat', 'r') as f:
                    stat_line = f.read()
                    rpar_idx = stat_line.rfind(')')
                    if rpar_idx != -1:
                        parts = stat_line[rpar_idx + 1:].split()
                        ppid = int(parts[1])
                        if ppid == parent_pid:
                            children.append(pid)
                            children.extend(get_child_pids(pid))
            except Exception:
                pass
    except Exception:
        pass
    return list(set(children))


def decode_hex_ip(hex_str):
    """Декодирует IP-адрес из шестнадцатеричного представления в /proc/net/tcp и tcp6."""
    if len(hex_str) == 8:
        ip_bytes = bytes.fromhex(hex_str)
        return f"{ip_bytes[3]}.{ip_bytes[2]}.{ip_bytes[1]}.{ip_bytes[0]}"
    elif len(hex_str) == 32:
        try:
            parts = [hex_str[i:i + 8] for i in range(0, 32, 8)]
            is_mapped = (
                parts[0] == "00000000"
                and parts[1] == "00000000"
                and parts[2].lower() in ["0000ffff", "ffff0000"]
            )
            if is_mapped:
                ip_bytes = bytes.fromhex(parts[3])
                return f"{ip_bytes[3]}.{ip_bytes[2]}.{ip_bytes[1]}.{ip_bytes[0]}"

            decoded_parts = []
            for p in parts:
                b = bytes.fromhex(p)
                decoded_parts.append(f"{b[3]:02x}{b[2]:02x}")
                decoded_parts.append(f"{b[1]:02x}{b[0]:02x}")

            return socket.inet_ntop(socket.AF_INET6, bytes.fromhex("".join(decoded_parts)))
        except Exception:
            pass
    return hex_str


def get_process_socket_inodes(pid):
    """Возвращает множество (set) inode сокетов, открытых процессом pid."""
    inodes = set()
    fd_dir = f"/proc/{pid}/fd"
    try:
        if os.path.exists(fd_dir):
            for fd in os.listdir(fd_dir):
                try:
                    link = os.readlink(os.path.join(fd_dir, fd))
                    if link.startswith("socket:["):
                        inodes.add(int(link[8:-1]))
                except Exception:
                    pass
    except Exception:
        pass
    return inodes


def parse_tcp_file(file_path):
    """Парсит файл /proc/<pid>/net/tcp или tcp6 и возвращает (local_port, remote_ip, remote_port, inode)."""
    connections = []
    if not os.path.exists(file_path):
        return connections
    try:
        with open(file_path, 'r') as f:
            lines = f.readlines()
        from core import sentinel_core_bridge
        go_conns = sentinel_core_bridge.parse_proc_net_tcp("\n".join(line.rstrip("\r\n") for line in lines))
        if go_conns is not None:
            return go_conns
        for line in lines[1:]:
            parts = line.strip().split()
            if len(parts) >= 3:
                _, loc_port_hex = parts[1].split(':')
                rem_ip_hex, rem_port_hex = parts[2].split(':')
                local_port = int(loc_port_hex, 16)
                remote_port = int(rem_port_hex, 16)
                remote_ip = decode_hex_ip(rem_ip_hex)
                inode = 0
                if len(parts) >= 10:
                    try:
                        inode = int(parts[9])
                    except Exception:
                        pass
                connections.append((local_port, remote_ip, remote_port, inode))
    except Exception:
        pass
    return connections


async def get_bot_public_ip():
    """Автоопределение внешнего IP-адреса бота напрямую через Go-ядро sentinel_core."""
    global bot_public_ip, _bot_public_ip_ts
    now = time.monotonic()
    if bot_public_ip:
        if _bot_public_ip_ts <= 0.0 or (now - _bot_public_ip_ts) < _BOT_PUBLIC_IP_TTL_SEC:
            return bot_public_ip

    try:
        from core import sentinel_core_bridge
        core_ip = await asyncio.to_thread(sentinel_core_bridge.get_public_ip)
        if core_ip:
            bot_public_ip = core_ip
            _bot_public_ip_ts = time.monotonic()
            logging.info("remote_ssh_auth_auto-detected_bot_public_ip", bot_public_ip)
            return bot_public_ip
    except Exception as e:
        logging.error("remote_ssh_auth_failed_to_determine_bot", e)
    return bot_public_ip


def get_local_machine_ips() -> set:
    """Возвращает только фактические локальные IP-адреса текущей машины (без удалённых PVE-нод)."""
    global _host_local_ips_cache, _host_local_ips_last_check
    if not _host_local_ips_cache or (time.time() - _host_local_ips_last_check >= 300):
        ips = {"127.0.0.1", "::1", "localhost"}
        try:
            hostname = socket.gethostname()
            for ip in socket.gethostbyname_ex(hostname)[2]:
                ips.add(ip)
        except Exception:
            pass

        if platform.system() == 'Linux':
            try:
                out = subprocess.check_output(["hostname", "-I"], timeout=1, stderr=subprocess.DEVNULL).decode('utf-8', errors='ignore')
                for part in out.split():
                    if part.strip():
                        ips.add(part.strip())
            except Exception:
                pass
        _host_local_ips_cache = ips
        _host_local_ips_last_check = time.time()

    return set(_host_local_ips_cache)


def get_host_local_ips() -> set:
    """Возвращает набор локальных IP-адресов текущего хоста и настроенных PVE-нод."""
    res = get_local_machine_ips()
    for ip in settings.get_proxmox_host_ips():
        if ip:
            res.add(ip)
    return res


async def is_local_bot_process(sport, dst_ip=None):
    """Проверяет, принадлежит ли порт sport самому процессу бота или его потомкам/белому списку."""
    logging.debug("is_local_bot_process_input_sport_dst_ip", sport, dst_ip)
    try:
        if is_recent_bot_port(sport):
            logging.debug("is_local_bot_process_sport_found_recent_bot_ports_exiting_true", sport)
            return True
    except Exception as e:
        logging.error("is_local_bot_process_error_checking_recent_bot_ports", e)

    if dst_ip:
        try:
            my_pid = os.getpid()
            from core import sentinel_core_bridge
            go_ports = sentinel_core_bridge.find_local_bot_socket_ports(my_pid, str(dst_ip), "ssh")
            if go_ports is not None:
                if int(sport) in go_ports:
                    return True
            else:
                candidate_pids = set(get_child_pids(my_pid))
                candidate_pids.add(my_pid)
                try:
                    for pid_dir in os.listdir('/proc'):
                        if pid_dir.isdigit():
                            p_int = int(pid_dir)
                            if p_int not in candidate_pids and process_has_bot_token(p_int):
                                candidate_pids.add(p_int)
                except Exception:
                    pass
                for pid in candidate_pids:
                    try:
                        comm_path = f"/proc/{pid}/comm"
                        if not os.path.exists(comm_path):
                            continue
                        with open(comm_path, 'r') as f:
                            if f.read().strip() != 'ssh':
                                continue
                        process_inodes = get_process_socket_inodes(pid)
                        if not process_inodes:
                            continue
                        for tcp_file in (f"/proc/{pid}/net/tcp", f"/proc/{pid}/net/tcp6"):
                            for local_port, remote_ip, _, inode in parse_tcp_file(tcp_file):
                                if local_port == sport and remote_ip == dst_ip and inode in process_inodes:
                                    return True
                    except Exception:
                        pass
        except Exception:
            pass

    if platform.system() != 'Linux':
        return False

    try:
        from core.firewall_common import find_ss_process_by_port

        proc = await asyncio.create_subprocess_exec(
            "ss", "-atnup",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL
        )
        stdout_bytes, _ = await proc.communicate()
        stdout = stdout_bytes.decode('utf-8', errors='ignore')

        ss_match = find_ss_process_by_port(stdout, int(sport))
        if ss_match.get("has_process"):
            proc_name = ss_match.get("process_name", "")
            target_pid = int(ss_match.get("pid", 0) or 0)

            curr_pid = target_pid
            is_bot_ancestor = False
            pids_checked = []
            visited_pids: set[int] = set()
            for _ in range(64):
                if curr_pid <= 0 or curr_pid in visited_pids:
                    break
                visited_pids.add(curr_pid)
                pids_checked.append(curr_pid)
                if curr_pid == os.getpid() or process_has_bot_token(curr_pid):
                    is_bot_ancestor = True
                    break
                if curr_pid == target_pid and getattr(settings, 'ips_temp_whitelist_cmdline', None):
                    cmdline_path = f"/proc/{curr_pid}/cmdline"
                    if os.path.exists(cmdline_path):
                        try:
                            with open(cmdline_path, "r") as f:
                                cmdline = f.read()
                            if settings.ips_temp_whitelist_cmdline in cmdline:
                                logging.debug("is_local_bot_process_sport_target_pid_matched_temporary_cmdline_whitelist", sport, target_pid)
                                return True
                        except Exception:
                            pass
                status_path = f"/proc/{curr_pid}/status"
                if not os.path.exists(status_path):
                    break
                next_ppid = None
                with open(status_path, "r") as f:
                    for status_line in f:
                        if status_line.startswith("PPid:"):
                            next_ppid = int(status_line.split()[1])
                            break
                if next_ppid is None or next_ppid <= 1:
                    break
                curr_pid = next_ppid

            logging.debug(f"[is_local_bot_process] sport={sport}, target_pid={target_pid}, checked_pids={pids_checked}, bot_pid={os.getpid()}, is_bot_ancestor={is_bot_ancestor}")
            if is_bot_ancestor:
                return True

            in_whitelist = settings.is_process_whitelisted(proc_name)
            logging.debug(f"[is_local_bot_process] sport={sport}, proc_name={proc_name}, in_whitelist={in_whitelist}, whitelist={settings.get_process_whitelist()}")
            if in_whitelist:
                return True
    except Exception as e:
        logging.error("error_checking_local_bot_process", e)
    return False


def format_bytes(b) -> str:
    """Форматирует число байт в человекочитаемый вид (B/KB/MB/GB)."""
    if isinstance(b, str):
        return b
    if b is None or b == 0:
        return "0 B"
    try:
        b_val = float(b)
    except (ValueError, TypeError):
        return str(b)
    if b_val < 1024:
        return f"{int(b_val)} B"
    if b_val < 1024 * 1024:
        return f"{b_val / 1024:.2f} KB"
    if b_val < 1024 * 1024 * 1024:
        return f"{b_val / (1024 * 1024):.2f} MB"
    return f"{b_val / (1024 * 1024 * 1024):.2f} GB"


def make_progress_bar(pct: float, length: int = 10) -> str:
    """Генерирует текстовую шкалу прогресса из символов ■ и □."""
    pct = max(0.0, min(100.0, float(pct or 0.0)))
    filled_length = int(round(length * pct / 100))
    return "■" * filled_length + "□" * (length - filled_length)


def make_sleek_bar(pct: float, length: int = 8) -> str:
    """Генерирует гладкую текстовую шкалу прогресса из символов ▰ и ▱ (вне monospace <code>)."""
    pct = max(0.0, min(100.0, float(pct or 0.0)))
    filled_length = int(round(length * pct / 100))
    if pct > 0.0 and filled_length == 0:
        filled_length = 1
    return "▰" * filled_length + "▱" * (length - filled_length)


def get_load_emoji(pct: float) -> str:
    """Возвращает цветовой индикатор нагрузки (🟢/🟡/🔴) по проценту использования."""
    val = float(pct or 0.0)
    if val >= 90.0:
        return "🔴"
    if val >= 70.0:
        return "🟡"
    return "🟢"


def parse_geoip_parts(geoip_info) -> tuple[str, str]:
    """Разбирает строку/словарь GeoIP в кортеж (location_str, isp_str)."""
    if not geoip_info:
        return "", ""
    if isinstance(geoip_info, dict):
        country = geoip_info.get("country", "")
        city = geoip_info.get("city", "")
        isp = geoip_info.get("isp") or geoip_info.get("org") or ""
        geo_parts = [p for p in (country, city) if p]
        return (" - ".join(geo_parts) if geo_parts else ""), str(isp)
    geo_str = str(geoip_info)
    isp_str = ""
    if " (" in geo_str and geo_str.endswith(")"):
        geo_str, isp_str = geo_str.rsplit(" (", 1)
        isp_str = isp_str.rstrip(")")
    return geo_str, isp_str


async def run_local_cmd(
    cmd: Sequence[str],
    *,
    timeout: Optional[float] = 15.0,
    cwd: Optional[str] = None,
    env: Optional[dict[str, str]] = None,
    capture_stdout: Optional[bool] = True,
    capture_stderr: Optional[bool] = True,
    decode: bool = True,
    strip: bool = False,
) -> Tuple[int, Any, Any, bool]:
    """Runs a local subprocess without shell and enforces timeout/kill cleanup.

    capture_stdout / capture_stderr:
      - True -> asyncio.subprocess.PIPE
      - False -> asyncio.subprocess.DEVNULL
      - None -> inherit parent descriptor (omits kwarg)
    Returns (returncode, stdout, stderr, timed_out).
    """
    exec_kwargs: dict[str, Any] = {}
    if capture_stdout is True:
        exec_kwargs["stdout"] = asyncio.subprocess.PIPE
    elif capture_stdout is False:
        exec_kwargs["stdout"] = asyncio.subprocess.DEVNULL
    if capture_stderr is True:
        exec_kwargs["stderr"] = asyncio.subprocess.PIPE
    elif capture_stderr is False:
        exec_kwargs["stderr"] = asyncio.subprocess.DEVNULL
    if cwd is not None:
        exec_kwargs["cwd"] = cwd
    if env is not None:
        exec_kwargs["env"] = env

    proc = await asyncio.create_subprocess_exec(*cmd, **exec_kwargs)
    use_communicate = capture_stdout is True or capture_stderr is True
    try:
        if timeout is not None:
            if use_communicate:
                stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            else:
                await asyncio.wait_for(proc.wait(), timeout=timeout)
                stdout_b, stderr_b = b"", b""
        else:
            if use_communicate:
                stdout_b, stderr_b = await proc.communicate()
            else:
                await proc.wait()
                stdout_b, stderr_b = b"", b""
    except asyncio.TimeoutError:
        try:
            if getattr(proc, "returncode", None) is None:
                proc.kill()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=2.0)
                except Exception:
                    pass
        except Exception:
            pass
        empty: Any = "" if decode else b""
        return -1, empty, empty, True

    rc = proc.returncode if proc.returncode is not None else 0
    if not decode:
        return rc, stdout_b or b"", stderr_b or b"", False

    out_s = (stdout_b or b"").decode("utf-8", errors="ignore")
    err_s = (stderr_b or b"").decode("utf-8", errors="ignore")
    if strip:
        out_s = out_s.strip()
        err_s = err_s.strip()
    return rc, out_s, err_s, False
