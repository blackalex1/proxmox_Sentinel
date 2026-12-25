import os
import logging
import shlex

import core.sys_utils as _sys_utils
from core.sys_utils import (
    bot_public_ip,
    decode_hex_ip,
    get_bot_public_ip,
    get_child_pids,
    get_process_socket_inodes,
    parse_tcp_file,
)
from .ssh import get_ssh_base_cmd

# Кэш ключей удаленных серверов: server_ip -> fingerprint (str) -> comment (str)
remote_key_caches = {}

async def refresh_remote_key_cache(server):
    """Запрашивает отпечатки и комментарии ключей с удаленного сервера по SSH."""
    try:
        from .ssh import run_remote_ssh_cmd
        ssh_user = str(server.get("user") or "root").strip()
        if ssh_user and ssh_user != "root":
            key_cmd = (
                f"u_home=$(getent passwd {shlex.quote(ssh_user)} 2>/dev/null | cut -d: -f6); "
                "for f in \"${u_home}/.ssh/authorized_keys\" /root/.ssh/authorized_keys; do "
                "[ -n \"$f\" ] && [ -f \"$f\" ] && ssh-keygen -l -f \"$f\"; "
                "done 2>/dev/null; true"
            )
            ok, stdout, stderr = await run_remote_ssh_cmd(server, [key_cmd])
        else:
            ok, stdout, stderr = await run_remote_ssh_cmd(server, ["ssh-keygen -l -f ~/.ssh/authorized_keys"])
        if not ok:
            logging.error("remote_key_cache_error_updating_key_cache", server['ip'], stderr)
            return
            
        from core import sentinel_core_bridge

        new_cache = sentinel_core_bridge.parse_ssh_keygen_list(stdout)
        if new_cache is None:
            new_cache = {}
            for line in stdout.splitlines():
                line = line.strip()
                if not line:
                    continue
                parts = line.split()
                if len(parts) >= 3:
                    fingerprint = parts[1]
                    comment_parts = parts[2:-1]
                    if not comment_parts:
                        comment_parts = parts[2:]
                    comment = " ".join(comment_parts).strip()
                    if comment:
                        new_cache[fingerprint] = comment
                    
        global remote_key_caches
        remote_key_caches[server['ip']] = new_cache
        logging.info("remote_key_cache_cache_successfully_updated", server['ip'], len(new_cache))
    except Exception as e:
        logging.error("remote_key_cache_error_updating_key_cache", server['ip'], e)

def get_active_ssh_ports_for_vps(vps_ip):
    """Возвращает список всех исходящих локальных портов процессов ssh / asyncssh, запущенных ботом к данному VPS."""
    ports = []
    target_ips = {str(vps_ip or "").strip()}
    try:
        import ipaddress
        import socket
        if vps_ip:
            try:
                ipaddress.ip_address(str(vps_ip).strip())
            except ValueError:
                for info in socket.getaddrinfo(str(vps_ip).strip(), None):
                    if info and len(info) > 4 and info[4]:
                        target_ips.add(str(info[4][0]).split("%")[0])
    except Exception:
        pass
    target_ips.discard("")

    # 1. Проверяем активные соединения asyncssh (включая нестандартные порты host:port)
    try:
        from .ssh import _ssh_connections
        for conn_key, conn in list(_ssh_connections.items()):
            key_host = str(conn_key).rsplit(":", 1)[0] if str(conn_key).count(":") == 1 else str(conn_key)
            if str(conn_key) != str(vps_ip) and key_host not in target_ips:
                continue
            if conn and not conn.is_closed():
                sock = conn.get_extra_info('socket')
                if sock:
                    sockname = sock.getsockname()
                    if sockname and isinstance(sockname, tuple) and len(sockname) >= 2:
                        ports.append(sockname[1])
    except Exception:
        pass

    # 2. Проверяем все сокеты процесса бота и его дочерних процессов
    try:
        my_pid = os.getpid()
        helpers_unpatched = (
            get_child_pids is _sys_utils.get_child_pids
            and get_process_socket_inodes is _sys_utils.get_process_socket_inodes
            and parse_tcp_file is _sys_utils.parse_tcp_file
        )
        if helpers_unpatched:
            from core import sentinel_core_bridge
            go_supported = False
            for tip in target_ips:
                go_ports = sentinel_core_bridge.find_local_bot_socket_ports(my_pid, str(tip), "")
                if go_ports is not None:
                    go_supported = True
                    ports.extend(go_ports)
            if go_supported:
                return list(set(ports))

        child_pids = get_child_pids(my_pid)
        all_pids = [my_pid] + child_pids

        for pid in all_pids:
            try:
                process_inodes = get_process_socket_inodes(pid)
                if not process_inodes:
                    continue

                for tcp_file in [f"/proc/{pid}/net/tcp", f"/proc/{pid}/net/tcp6"]:
                    conns = parse_tcp_file(tcp_file)
                    for local_port, remote_ip, remote_port, inode in conns:
                        if remote_ip in target_ips and inode in process_inodes:
                            ports.append(local_port)
            except Exception:
                pass
    except Exception:
        pass
    return list(set(ports))
