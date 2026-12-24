import logging
import os
from typing import Optional, Dict, Any, Tuple
from core.config import settings
from core import sentinel_core_bridge
from modules.proxmox.monitor.trusted_vmids import (
    get_trusted_vpn_vmids_cache,
    init_trusted_vpn_vmids_cache,
    update_trusted_vpn_vmids_cache,
    get_trusted_vpn_vmids_sync,
    is_vpn_vmid,
)

logger = logging.getLogger(__name__)


def find_kernel_log_path() -> Optional[str]:
    """Поиск файла системного лога, куда ядро пишет сообщения от iptables."""
    paths = ["/var/log/messages", "/var/log/syslog", "/var/log/kern.log"]
    for p in paths:
        if os.path.exists(p):
            return p
    return None


def _build_classifier_policy(event_vmid: Optional[int] = None, host_id: Optional[str] = None) -> Dict[str, Any]:
    """Формирует актуальную конфигурацию политики для Go ядра sentinel_core с учётом Proxmox-хоста."""
    vpn_vmids = get_trusted_vpn_vmids_sync(host_id=host_id)
    if event_vmid is not None and is_vpn_vmid(event_vmid, host_id=host_id) and event_vmid not in vpn_vmids:
        vpn_vmids.append(event_vmid)

    primary_vmid = vpn_vmids[0] if vpn_vmids else 0
    proxmox_host = None
    if host_id and host_id != "local":
        try:
            from modules.proxmox.api import proxmox_manager
            c = proxmox_manager.get_client(host_id)
            if c and c.host:
                proxmox_host = c.host
        except Exception:
            pass

    return {
        "vpn_vmid": primary_vmid,
        "vpn_vmids": vpn_vmids,
        **settings.get_classifier_policy_defaults(proxmox_host=proxmox_host),
    }


def classify_connection(event: Dict[str, Any], host_id: Optional[str] = None) -> Tuple[str, str, str]:
    """
    Классифицирует сетевое подключение через Go-ядро sentinel_core.
    Возвращает кортеж: (risk_level, label, description)
    """
    policy = _build_classifier_policy(event_vmid=event.get("vmid"), host_id=host_id)
    lang = getattr(settings, "bot_language", "ru") or "ru"
    return sentinel_core_bridge.classify_connection(event, policy=policy, lang=lang)


def parse_iptables_line(line: str, host_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Парсинг лог-линии iptables ядра через Go-ядро sentinel_core."""
    vpn_vmids = get_trusted_vpn_vmids_sync(host_id=host_id)
    primary_vmid = vpn_vmids[0] if vpn_vmids else 0
    return sentinel_core_bridge.parse_iptables_line(line, vpn_vmid=primary_vmid)
