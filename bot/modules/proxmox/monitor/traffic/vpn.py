import asyncio
import logging
from typing import Optional, Tuple
from core import sentinel_core_bridge


def find_real_vpn_client_ip(
    proto: str,
    container_ip: str,
    dst_ip: str,
    sport: int,
    dpt: int,
    conntrack_dump: str = "",
) -> Optional[str]:
    """
    Поиск реального внутреннего IP-адреса VPN-клиента из таблицы conntrack хоста через Go-ядро sentinel_core.
    """
    return sentinel_core_bridge.find_real_vpn_client_ip(
        proto=proto,
        container_ip=str(container_ip),
        dst_ip=str(dst_ip),
        sport=int(sport),
        dpt=int(dpt),
        conntrack_dump=conntrack_dump,
    )


async def find_real_vpn_client_ip_for_host(
    proto: str,
    container_ip: str,
    dst_ip: str,
    sport: int,
    dpt: int,
    host_id: Optional[str] = None,
) -> Optional[str]:
    """
    Асинхронно определяет реальный IP VPN-клиента из conntrack на указанном хосте Proxmox
    (локальном или удалённом через SSH).
    """
    from modules.proxmox.api import proxmox_manager

    client = proxmox_manager.get_client(host_id)
    conntrack_dump = ""
    if client and not client.is_local and client.ssh_server:
        ok, stdout, _ = await proxmox_manager.exec_host(
            client.host_id,
            ["cat /proc/net/nf_conntrack 2>/dev/null || cat /proc/net/ip_conntrack 2>/dev/null || true"],
            timeout=5.0,
        )
        if not ok or not stdout:
            return None
        conntrack_dump = stdout

    return await asyncio.to_thread(
        find_real_vpn_client_ip,
        proto,
        str(container_ip),
        str(dst_ip),
        int(sport),
        int(dpt),
        conntrack_dump,
    )


async def find_xray_client_email(
    vmid: int,
    dst_ip: Optional[str],
    dpt: int,
    client_ip: Optional[str] = None,
    host_id: Optional[str] = None,
) -> Tuple[Optional[str], Optional[str]]:
    """
    Ищет email клиента Xray / Sing-box / Hysteria 2 на панели нужного Proxmox-хоста.
    """
    try:
        from core.spectre_client import spectre_manager
        source_id = f"{host_id}:{vmid}" if host_id else str(vmid)
        res = await spectre_manager.get_client_by_connection(
            client_ip=client_ip,
            dst_ip=dst_ip,
            port=dpt,
            source_type="lxc",
            source_id=source_id,
            strict_target_only=True,
        )
        if res:
            email, panel, source, real_client_ip, inbound_tag = res
            panel_name = getattr(panel, "name", str(panel))
            logging.info("vpn_ips_successfully_found_client_email_via", email, panel_name)
            return email, inbound_tag
    except Exception as e:
        logging.error("error_calling_spectre_panel_api", e)

    return None, None
