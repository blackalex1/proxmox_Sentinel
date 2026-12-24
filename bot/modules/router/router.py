import asyncio
import ipaddress
import logging
import asyncssh
import os
from typing import Optional
from core.config import settings
from core.messages.router import get_router_text
from core.firewall_common import validate_ip_no_zone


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


def _ip_family_cmds(ip_str: str) -> tuple[str, str]:
    """Return (nft_family_prefix, iptables_bin) for validated IPv4/IPv6."""
    if ipaddress.ip_address(ip_str).version == 6:
        return "ip6", "ip6tables"
    return "ip", "iptables"


async def _run_router_steps(steps: list[tuple[str, str]]) -> tuple[bool, str]:
    """Execute fallback shell command steps in order until one succeeds."""
    last_err = ""
    for cmd, success_desc in steps:
        ok, _, stderr = await run_router_ssh_cmd(cmd)
        if ok:
            return True, success_desc
        last_err = stderr or "Command failed"
    return False, last_err

async def run_router_ssh_cmd(command, timeout=15):
    """Выполняет SSH-команду на роутере с поддержкой авторизации по паролю или ключу."""
    if not settings.router_monitor_enable:
        return False, "", get_router_text("err_monitor_disabled_cfg")
        
    try:
        # Находим полный абсолютный путь к SSH-ключу роутера
        from core.config import resolve_config_path
        key_path = resolve_config_path(settings.router_ssh_key)

        connect_kwargs = {
            'host': settings.router_ssh_host,
            'port': settings.router_ssh_port,
            'username': settings.router_ssh_user,
            'known_hosts': None,
            'connect_timeout': min(timeout, 10),
        }
        
        if settings.router_ssh_password:
            connect_kwargs['password'] = settings.router_ssh_password
        elif key_path and os.path.exists(key_path):
            connect_kwargs['client_keys'] = [key_path]
            
        async with asyncssh.connect(**connect_kwargs) as conn:
            # Регистрируем исходящий порт сокета бота для вайтлиста
            try:
                sock = conn.get_extra_info('socket')
                if sock:
                    sockname = sock.getsockname()
                    if sockname and isinstance(sockname, tuple):
                        from core.runtime_state import recent_bot_ports
                        recent_bot_ports.append(sockname[1])
            except Exception:
                pass
            result = await asyncio.wait_for(conn.run(command, check=False), timeout=timeout)
            return result.exit_status == 0, result.stdout.strip(), result.stderr.strip()
            
    except asyncio.TimeoutError:
        logging.error("router_ssh_command_execution_timeout", f"Command timed out after {timeout}s: {command[:80]}")
        return False, "", get_router_text("err_ssh_timeout", timeout=timeout)
    except Exception as e:
        err_msg = str(e) or type(e).__name__
        logging.error("router_ssh_command_execution_error", err_msg)
        return False, "", err_msg

async def ban_router_ip(ip, delay=3600, reason=None):
    """Блокирует весь входящий и исходящий трафик для указанного локального IP-адреса на роутере."""
    if not settings.router_monitor_enable:
        return False, get_router_text("err_monitor_disabled")
    try:
        ip = validate_ip_no_zone(ip)
    except ValueError as err:
        return False, get_router_text("err_invalid_ip", err=err)
    nft_fam, ipt_bin = _ip_family_cmds(ip)
    if settings.router_type == 'openwrt':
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
        success, desc = await _run_router_steps(steps)
        if not success:
            desc = get_router_text("desc_openwrt_err", desc=desc)
    else:
        ipt_cmd = (
            f"({ipt_bin} -w -I FORWARD -s {ip} -j DROP 2>/dev/null || {ipt_bin} -I FORWARD -s {ip} -j DROP) && "
            f"({ipt_bin} -w -I INPUT -s {ip} -j DROP 2>/dev/null || {ipt_bin} -I INPUT -s {ip} -j DROP)"
        )
        ok, _, stderr = await run_router_ssh_cmd(ipt_cmd)
        ok_desc = get_router_text("desc_ban_keenetic" if settings.router_type == 'keenetic' else "desc_ban_generic")
        success, desc = (True, ok_desc) if ok else (False, stderr)
            
    if success:
        try:
            import datetime
            from core.db import execute_write
            expire_time = (datetime.datetime.now() + datetime.timedelta(seconds=delay)).isoformat()
            await execute_write(
                "INSERT OR REPLACE INTO temp_bans (server_ip, dst_ip, expire_time, reason) VALUES (?, ?, ?, ?)",
                ("router", ip, expire_time, reason or get_router_text("reason_manual"))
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
    nft_fam, ipt_bin = _ip_family_cmds(ip)
    if settings.router_type == 'openwrt':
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
    ok, _, stderr = await run_router_ssh_cmd(combined_cmd)
    if not ok:
        return False, stderr or get_router_text("desc_unban_failed")
    success, desc = True, get_router_text("desc_unban_success")
        
    if success:
        try:
            from core.db import execute_write
            await execute_write(
                "DELETE FROM temp_bans WHERE server_ip = ? AND dst_ip = ?",
                ("router", ip)
            )
            logging.info("router_ban_temporary_block_of_successfully_removed", ip)
        except Exception as db_err:
            logging.error("router_ban_error_removing_temporary_block_from", db_err)
            
    return success, desc


async def get_router_clients():
    """Возвращает список клиентов, подключенных к роутеру (IP, MAC, Hostname, активность)."""
    if not settings.router_monitor_enable:
        return []
    
    import re
    # Запрашиваем DHCP leases, ARP-таблицу и DHCP bindings (для Keenetic)
    cmd = (
        "cat /tmp/dhcp.leases 2>/dev/null; "
        "echo '===ARP==='; "
        "cat /proc/net/arp 2>/dev/null || arp -an 2>/dev/null; "
        "echo '===KEENETIC==='; "
        "ndmc -c 'show ip dhcp bindings' 2>/dev/null; "
        "true"
    )
    ok, stdout, stderr = await run_router_ssh_cmd(cmd)
    if not ok:
        logging.error(f"Failed to fetch router clients: {stderr}")
        return []
        
    clients = {} # ip -> {ip, mac, hostname, active}
    
    # Делим вывод на части
    parts_str = stdout.split('===ARP===')
    dhcp_part = parts_str[0]
    remaining_part = parts_str[1] if len(parts_str) > 1 else ""
    
    arp_parts = remaining_part.split('===KEENETIC===')
    arp_part = arp_parts[0]
    keenetic_part = arp_parts[1] if len(arp_parts) > 1 else ""
    
    # 1. Парсим DHCP leases (OpenWrt)
    for line in dhcp_part.splitlines():
        line = line.strip()
        if not line:
            continue
        tokens = line.split()
        if len(tokens) >= 4:
            mac = tokens[1].lower()
            ip = tokens[2]
            hostname = tokens[3]
            if hostname == '*':
                hostname = get_router_text("hostname_unknown")
            if ip.startswith("169.254.") or ip == "0.0.0.0":
                continue
            clients[ip] = {
                'ip': ip,
                'mac': mac,
                'hostname': hostname,
                'active': False
            }
            
    # 2. Парсим Keenetic DHCP bindings
    if keenetic_part:
        lease_blocks = keenetic_part.split("lease:")
        for block in lease_blocks:
            lines = block.splitlines()
            ip = None
            mac = None
            hostname = None
            for line in lines:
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
                clients[ip] = {
                    'ip': ip,
                    'mac': mac,
                    'hostname': hostname,
                    'active': False
                }
            
    # 3. Парсим ARP-таблицу
    for line in arp_part.splitlines():
        line = line.strip()
        if not line or "IP address" in line:
            continue
        tokens = line.split()
        if len(tokens) >= 4 and ':' in tokens[3]:
            ip = tokens[0]
            mac = tokens[3].lower()
            flags = tokens[2]
            is_active = flags != "0x0"
            
            if ip.startswith("169.254.") or ip == "0.0.0.0":
                continue
                
            if ip in clients:
                clients[ip]['active'] = is_active
                if not clients[ip]['mac']:
                    clients[ip]['mac'] = mac
            else:
                clients[ip] = {
                    'ip': ip,
                    'mac': mac,
                    'hostname': get_router_text("hostname_unknown"),
                    'active': is_active
                }
        else:
            match = re.search(r'\((.*?)\) at (.*?) ', line)
            if match:
                ip = match.group(1)
                mac = match.group(2).lower()
                is_active = "<incomplete>" not in line
                
                if ip.startswith("169.254.") or ip == "0.0.0.0":
                    continue
                    
                if ip in clients:
                    clients[ip]['active'] = is_active
                    if not clients[ip]['mac']:
                        clients[ip]['mac'] = mac
                else:
                    clients[ip] = {
                        'ip': ip,
                        'mac': mac,
                        'hostname': get_router_text("hostname_unknown"),
                        'active': is_active
                    }
                    
    # Отфильтровываем сам роутер и локальный адрес хоста если совпадает
    for self_ip in ["127.0.0.1", "0.0.0.0", settings.router_ssh_host]:
        clients.pop(self_ip, None)
        
    return sorted(list(clients.values()), key=lambda c: c['ip'])


async def ban_router_port(ip, port, proto='tcp', delay=3600, reason=None):
    """Блокирует конкретный порт (TCP или UDP) для определенного IP на роутере."""
    if not settings.router_monitor_enable:
        return False, get_router_text("err_monitor_disabled")

    try:
        ip = validate_ip_no_zone(ip)
        port = _validate_port(port, allow_zero=False)
        proto = _validate_proto(proto, allow_all=False)
    except ValueError as err:
        return False, get_router_text("err_invalid_ban_params", err=err)

    nft_fam, ipt_bin = _ip_family_cmds(ip)

    if settings.router_type == 'openwrt':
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
        success, desc = await _run_router_steps(steps)
        if not success:
            desc = get_router_text("desc_err_prefix", desc=desc)
    else:
        ipt_cmd = f"{ipt_bin} -I FORWARD -s {ip} -p {proto} --dport {port} -j DROP && {ipt_bin} -I INPUT -s {ip} -p {proto} --dport {port} -j DROP"
        ok, _, stderr = await run_router_ssh_cmd(ipt_cmd)
        success, desc = (True, get_router_text("desc_ban_port_generic", port=port, proto=proto)) if ok else (False, stderr)

    if success:
        try:
            import datetime
            from core.db import execute_write
            expire_time = (datetime.datetime.now() + datetime.timedelta(seconds=delay)).isoformat() if delay > 0 else "never"
            await execute_write(
                "INSERT OR REPLACE INTO temp_port_bans (server_ip, client_ip, port, protocol, expire_time, reason) VALUES (?, ?, ?, ?, ?, ?)",
                ("router", ip, port, proto, expire_time, reason or get_router_text("reason_manual"))
            )
            logging.info(f"Port block {port}/{proto} of client {ip} successfully saved to DB")
        except Exception as db_err:
            logging.error(f"Error writing port block to DB: {db_err}")

    return success, desc


async def unban_router_port(ip, port, proto='tcp'):
    """Снимает блокировку конкретного порта для указанного IP на роутере."""
    if not settings.router_monitor_enable:
        return False, get_router_text("err_monitor_disabled")

    try:
        ip = validate_ip_no_zone(ip)
        port = _validate_port(port, allow_zero=False)
        proto = _validate_proto(proto, allow_all=False)
    except ValueError as err:
        return False, get_router_text("err_invalid_unban_params", err=err)

    nft_fam, ipt_bin = _ip_family_cmds(ip)

    if settings.router_type == 'openwrt':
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

    ok, _, stderr = await run_router_ssh_cmd(combined_cmd)
    if not ok:
        return False, stderr or get_router_text("desc_unban_port_failed")

    success, desc = True, get_router_text("desc_unban_port_success")
    try:
        from core.db import execute_write
        await execute_write(
            "DELETE FROM temp_port_bans WHERE server_ip = ? AND client_ip = ? AND port = ? AND protocol = ?",
            ("router", ip, port, proto)
        )
        logging.info(f"Port block {port}/{proto} of client {ip} successfully removed from DB")
    except Exception as db_err:
        logging.error(f"Error removing port block from DB: {db_err}")

    return success, desc


async def allow_router_port(ip: str, port: int, proto: str = 'tcp', reason: Optional[str] = None):
    """
    Разрешает порт (или все порты при port=0) для указанного клиента на роутере.
    Снимает существующие блокировки на данный порт и добавляет правило ACCEPT на роутере.
    """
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

    nft_fam, ipt_bin = _ip_family_cmds(ip)

    # 1. Если был заблокирован этот порт (или все порты), снимаем блокировку
    if port == 0:
        await unban_router_ip(ip)
    else:
        await unban_router_port(ip, port, proto=proto)

    is_all = (port == 0 or proto == 'all')
    if settings.router_type == 'openwrt':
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
        success, desc = await _run_router_steps(steps)
    else:
        if is_all:
            ipt_cmd = f"{ipt_bin} -I FORWARD 1 -s {ip} -j ACCEPT && {ipt_bin} -I INPUT 1 -s {ip} -j ACCEPT"
            ok_msg = get_router_text("desc_allow_all_generic")
        else:
            ipt_cmd = f"{ipt_bin} -I FORWARD 1 -s {ip} -p {proto} --dport {port} -j ACCEPT && {ipt_bin} -I INPUT 1 -s {ip} -p {proto} --dport {port} -j ACCEPT"
            ok_msg = get_router_text("desc_allow_port_generic", port=port, proto=proto)
        ok, _, stderr = await run_router_ssh_cmd(ipt_cmd)
        success, desc = (True, ok_msg) if ok else (False, stderr)

    if success:
        from core.db import add_router_allowed_port
        await add_router_allowed_port(ip, port, protocol=proto, reason=actual_reason)
        logging.info(f"Port {port}/{proto} for router client {ip} successfully allowed and saved to DB")

    return success, desc


async def disallow_router_port(ip: str, port: int, proto: str = 'tcp'):
    """
    Отзывает разрешение порта для указанного клиента на роутере.
    Удаляет ACCEPT-правила и удаляет запись из базы данных и кэша.
    """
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

    nft_fam, ipt_bin = _ip_family_cmds(ip)
    is_all = (port == 0 or proto == 'all')

    if settings.router_type == 'openwrt':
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

    ok, _, stderr = await run_router_ssh_cmd(combined_cmd)
    if not ok:
        return False, stderr or get_router_text("desc_disallow_failed")

    from core.db import remove_router_allowed_port
    await remove_router_allowed_port(ip, port, protocol=proto)
    logging.info(f"Port {port}/{proto} for router client {ip} successfully disallowed and removed from DB")
    return True, get_router_text("desc_disallow_success")

