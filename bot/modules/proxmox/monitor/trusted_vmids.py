import logging
from typing import List, Optional, Set, Tuple

from core.db import get_trusted_vpn_entries, get_trusted_vpn_entries_sync_from_db
from core.spectre_client import spectre_manager

logger = logging.getLogger(__name__)

# Кэш доверенных VPN/транзитных контейнеров в памяти: (host_id, vmid), где "local" для локального PVE
_trusted_vpn_cache: Set[Tuple[str, int]] = set()
_cache_initialized: bool = False


def canonical_host_id(host_id: Optional[str]) -> str:
    """Нормализует идентификатор Proxmox-хоста (локальный хост приводится к 'local')."""
    if not host_id or host_id == "local":
        return "local"
    try:
        from modules.proxmox.api import proxmox_manager
        if proxmox_manager.is_local_host(host_id):
            return "local"
    except Exception:
        pass
    return str(host_id)


_canonical_host_id = canonical_host_id


def get_trusted_vpn_vmids_cache() -> Set[int]:
    """Возвращает набор VMID доверенных контейнеров на локальном хосте Proxmox."""
    global _trusted_vpn_cache, _cache_initialized
    if not _cache_initialized:
        try:
            db_entries = get_trusted_vpn_entries_sync_from_db()
            _trusted_vpn_cache = {(_canonical_host_id(h), int(v)) for h, v in db_entries}
            _cache_initialized = True
        except Exception as e:
            logger.debug("Failed to sync load trusted vpn vmids: %s", e)
    return {v for h, v in _trusted_vpn_cache if h == "local"}


def _ensure_cache_sync() -> Set[Tuple[str, int]]:
    global _trusted_vpn_cache, _cache_initialized
    if not _cache_initialized:
        get_trusted_vpn_vmids_cache()
    return _trusted_vpn_cache


async def init_trusted_vpn_vmids_cache():
    global _trusted_vpn_cache, _cache_initialized
    try:
        db_entries = await get_trusted_vpn_entries()
        _trusted_vpn_cache = {(_canonical_host_id(h), int(v)) for h, v in db_entries}
        _cache_initialized = True
    except Exception as e:
        logger.error("Error initializing trusted vpn vmids cache: %s", e)


async def update_trusted_vpn_vmids_cache():
    await init_trusted_vpn_vmids_cache()


def get_trusted_vpn_vmids_sync(host_id: Optional[str] = None) -> List[int]:
    """Возвращает доверенные + панельные VPN VMID для конкретного хоста Proxmox."""
    target_hid = _canonical_host_id(host_id)
    cached = {v for h, v in _ensure_cache_sync() if h == target_hid}
    try:
        for p in spectre_manager.get_lxc_panels():
            if not (p.identifier and str(p.identifier).isdigit()):
                continue
            p_hid = _canonical_host_id(getattr(p, "pve_host_id", None))
            if p_hid == target_hid:
                cached.add(int(p.identifier))
    except Exception:
        pass
    return sorted(cached)


def get_trusted_vpn_refs_sync() -> List[Tuple[str, int]]:
    """Возвращает все доверенные VPN-контейнеры со всех Proxmox-хостов в виде (host_id, vmid)."""
    refs = set(_ensure_cache_sync())
    try:
        for p in spectre_manager.get_lxc_panels():
            if p.identifier and str(p.identifier).isdigit():
                refs.add((_canonical_host_id(getattr(p, "pve_host_id", None)), int(p.identifier)))
    except Exception:
        pass
    return sorted(refs, key=lambda x: (x[0] != "local", x[0], x[1]))


def is_vpn_vmid(vmid: int, host_id: Optional[str] = None) -> bool:
    """Проверка, является ли VMID доверенным VPN/транзитным контейнером на указанном Proxmox-хосте."""
    target_hid = _canonical_host_id(host_id)
    v = int(vmid)
    if (target_hid, v) in _ensure_cache_sync():
        return True
    try:
        if spectre_manager.get_panel_by_vmid(v, host_id=target_hid) is not None:
            return True
    except Exception:
        pass
    return False
