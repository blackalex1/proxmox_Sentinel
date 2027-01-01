import logging
import os
from typing import List, Optional, Set, Tuple

import core.db as db_mod
from core.spectre_client import spectre_manager

logger = logging.getLogger(__name__)

# Кэш доверенных VPN/транзитных контейнеров в памяти: (host_id, vmid), где "local" для локального PVE
_trusted_vpn_cache: Set[Tuple[str, int]] = set()
_cache_initialized: bool = False
_cached_db_file: Optional[str] = None


def _current_db_file() -> str:
    return os.path.abspath(str(getattr(db_mod, "DB_FILE", "") or ""))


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


def local_host_aliases(host_id: Optional[str]) -> Set[str]:
    """Возвращает возможные алиасы локального host_id для надёжной работы с записями bot_state."""
    canon = canonical_host_id(host_id)
    aliases: Set[str] = {canon}
    if host_id:
        aliases.add(str(host_id))
    if canon == "local":
        try:
            from modules.proxmox.api import proxmox_manager
            local_client = proxmox_manager.get_client("local")
            if local_client and getattr(local_client, "is_local", False) and local_client.host_id:
                aliases.add(str(local_client.host_id))
        except Exception:
            pass
    return aliases


def get_system_trusted_panel_refs_sync() -> Set[Tuple[str, int]]:
    """Возвращает (canonical_host_id, vmid) автообнаруженных LXC-панелей Spectre."""
    refs: Set[Tuple[str, int]] = set()
    try:
        for p in spectre_manager.get_lxc_panels():
            if p.identifier and str(p.identifier).isdigit():
                refs.add((_canonical_host_id(getattr(p, "pve_host_id", None)), int(p.identifier)))
    except Exception:
        pass
    return refs


def is_system_trusted_panel(vmid: int, host_id: Optional[str] = None) -> bool:
    """Проверяет, является ли контейнер автообнаруженной панелью Spectre (системно-доверенной)."""
    target_hid = _canonical_host_id(host_id)
    v = int(vmid)
    if (target_hid, v) in get_system_trusted_panel_refs_sync():
        return True
    try:
        panel = spectre_manager.get_panel_by_vmid(v, host_id=target_hid)
        if panel is not None:
            p_hid = getattr(panel, "pve_host_id", None)
            if isinstance(p_hid, str) or p_hid is None:
                return _canonical_host_id(p_hid) == target_hid
            return True
    except Exception:
        pass
    return False


def get_trusted_vpn_vmids_cache() -> Set[int]:
    """Возвращает набор VMID доверенных контейнеров на локальном хосте Proxmox."""
    return {v for h, v in _ensure_cache_sync() if h == "local"}


def _ensure_cache_sync() -> Set[Tuple[str, int]]:
    global _trusted_vpn_cache, _cache_initialized, _cached_db_file
    cur_db = _current_db_file()
    if not _cache_initialized or _cached_db_file != cur_db:
        try:
            db_entries = db_mod.get_trusted_vpn_entries_sync_from_db()
            _trusted_vpn_cache = {(_canonical_host_id(h), int(v)) for h, v in db_entries}
            _cache_initialized = True
            _cached_db_file = cur_db
        except Exception as e:
            logger.debug("Failed to sync load trusted vpn vmids: %s", e)
    return _trusted_vpn_cache


async def init_trusted_vpn_vmids_cache():
    global _trusted_vpn_cache, _cache_initialized, _cached_db_file
    try:
        db_entries = await db_mod.get_trusted_vpn_entries()
        _trusted_vpn_cache = {(_canonical_host_id(h), int(v)) for h, v in db_entries}
        _cache_initialized = True
        _cached_db_file = _current_db_file()
    except Exception as e:
        logger.error("Error initializing trusted vpn vmids cache: %s", e)


async def update_trusted_vpn_vmids_cache():
    await init_trusted_vpn_vmids_cache()


def get_trusted_vpn_vmids_sync(host_id: Optional[str] = None) -> List[int]:
    """Возвращает доверенные + панельные VPN VMID для конкретного хоста Proxmox."""
    target_hid = _canonical_host_id(host_id)
    cached = {v for h, v in _ensure_cache_sync() if h == target_hid}
    for p_hid, p_vmid in get_system_trusted_panel_refs_sync():
        if p_hid == target_hid:
            cached.add(p_vmid)
    return sorted(cached)


def get_trusted_vpn_refs_sync() -> List[Tuple[str, int]]:
    """Возвращает все доверенные VPN-контейнеры со всех Proxmox-хостов в виде (host_id, vmid)."""
    refs = set(_ensure_cache_sync()) | get_system_trusted_panel_refs_sync()
    return sorted(refs, key=lambda x: (x[0] != "local", x[0], x[1]))


def is_vpn_vmid(vmid: int, host_id: Optional[str] = None) -> bool:
    """Проверка, является ли VMID доверенным VPN/транзитным контейнером на указанном Proxmox-хосте."""
    target_hid = _canonical_host_id(host_id)
    v = int(vmid)
    if (target_hid, v) in _ensure_cache_sync():
        return True
    if (target_hid, v) in get_system_trusted_panel_refs_sync():
        return True
    try:
        if spectre_manager.get_panel_by_vmid(v, host_id=target_hid) is not None:
            return True
    except Exception:
        pass
    return False
