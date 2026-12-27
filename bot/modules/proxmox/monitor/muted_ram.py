import logging
import os
from typing import Optional, Set, Tuple

import core.db as db_mod
from .trusted_vmids import canonical_host_id

logger = logging.getLogger(__name__)

# Кэш LXC/VM с отключёнными RAM-уведомлениями: (canonical_host_id, vmid)
_muted_ram_cache: Set[Tuple[str, int]] = set()
_cache_initialized: bool = False
_cached_db_file: Optional[str] = None


def _current_db_file() -> str:
    return os.path.abspath(str(getattr(db_mod, "DB_FILE", "") or ""))


def _local_host_aliases(host_id: Optional[str]) -> Set[str]:
    """Возвращает возможные алиасы локального host_id для надёжного удаления устаревших записей."""
    canon = canonical_host_id(host_id)
    aliases: Set[str] = {canon}
    if host_id:
        aliases.add(str(host_id))
    if canon == "local":
        try:
            from modules.proxmox.api import proxmox_manager
            local_client = proxmox_manager.get_client("local")
            if local_client and local_client.host_id:
                aliases.add(str(local_client.host_id))
        except Exception:
            pass
    return aliases


def _ensure_cache_sync() -> Set[Tuple[str, int]]:
    global _muted_ram_cache, _cache_initialized, _cached_db_file
    cur_db = _current_db_file()
    if not _cache_initialized or _cached_db_file != cur_db:
        try:
            db_entries = db_mod.get_muted_ram_entries_sync_from_db()
            _muted_ram_cache = {(canonical_host_id(h), int(v)) for h, v in db_entries}
            _cache_initialized = True
            _cached_db_file = cur_db
        except Exception as e:
            logger.debug("Failed to sync load muted RAM vmids: %s", e)
    return _muted_ram_cache


async def init_muted_ram_vmids_cache() -> Set[Tuple[str, int]]:
    """Инициализирует или обновляет кэш VMID с отключёнными RAM-уведомлениями из БД."""
    global _muted_ram_cache, _cache_initialized, _cached_db_file
    try:
        db_entries = await db_mod.get_muted_ram_entries()
        _muted_ram_cache = {(canonical_host_id(h), int(v)) for h, v in db_entries}
        _cache_initialized = True
        _cached_db_file = _current_db_file()
    except Exception as e:
        logger.error("Error initializing muted RAM vmids cache: %s", e)
    return set(_muted_ram_cache)


async def update_muted_ram_vmids_cache() -> Set[Tuple[str, int]]:
    """Принудительно синхронизирует кэш RAM-исключений с базой данных."""
    return await init_muted_ram_vmids_cache()


async def get_muted_ram_set() -> Set[Tuple[str, int]]:
    """Возвращает актуальный набор (canonical_host_id, vmid) с отключёнными RAM-уведомлениями."""
    return await init_muted_ram_vmids_cache()


async def is_ram_warn_muted(vmid: int, host_id: Optional[str] = None) -> bool:
    """Асинхронно проверяет, отключены ли RAM-уведомления для указанного LXC/VM."""
    target_hid = canonical_host_id(host_id)
    muted_set = await get_muted_ram_set()
    return (target_hid, int(vmid)) in muted_set


def is_ram_warn_muted_sync(vmid: int, host_id: Optional[str] = None) -> bool:
    """Синхронно проверяет кэш RAM-исключений для указанного LXC/VM."""
    target_hid = canonical_host_id(host_id)
    return (target_hid, int(vmid)) in _ensure_cache_sync()


def reset_ram_alert_tracking(host_id: Optional[str], vmid: int) -> None:
    """Сбрасывает таймеры высокой нагрузки и троттлинга по RAM для указанного LXC/VM."""
    try:
        from modules.proxmox.api import proxmox_manager
        from .resources import lxc_high_load_start
        from .state import lxc_alert_throttle

        v = int(vmid)
        keys = {proxmox_manager.state_key(host_id, v)}
        if canonical_host_id(host_id) == "local":
            keys.add(v)
        for s_key in keys:
            lxc_high_load_start.pop((s_key, "ram"), None)
            lxc_alert_throttle.pop((s_key, "ram"), None)
    except Exception as e:
        logger.debug("Failed to reset RAM alert tracking for %s/%s: %s", host_id, vmid, e)


async def set_ram_warn_muted(vmid: int, muted: bool, *, host_id: Optional[str] = None) -> bool:
    """Включает или отключает RAM-уведомления для указанного LXC/VM и обновляет кэш."""
    v = int(vmid)
    canon_hid = canonical_host_id(host_id)
    if muted:
        ok = await db_mod.mute_ram_warn_vmid(v, host_id=canon_hid)
    else:
        ok = await db_mod.unmute_ram_warn_vmid(
            v,
            host_id=canon_hid,
            host_aliases=_local_host_aliases(host_id),
        )
    if ok:
        await update_muted_ram_vmids_cache()
        reset_ram_alert_tracking(host_id, v)
    return ok
