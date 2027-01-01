import os
import sqlite3
import json
import logging
import asyncio
import threading
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

# Находим корневой каталог проекта
current_dir = os.path.dirname(os.path.abspath(__file__))
# bot/core/db.py -> bot/config/vpn_history.db
DB_FILE = os.path.abspath(os.path.join(current_dir, '../config/vpn_history.db'))
JSON_FILE = os.path.abspath(os.path.join(current_dir, '../config/vpn_connections_history.json'))

# Глобальная блокировка для синхронизации записи в SQLite и ленивой инициализации
_db_lock = asyncio.Lock()
_state_lock = asyncio.Lock()
_init_lock = threading.Lock()
_initialized_db_files: Set[str] = set()


def get_state_lock() -> asyncio.Lock:
    """Возвращает общий asyncio.Lock для атомарного чтения-модификации-записи в bot_state."""
    return _state_lock


def get_db_connection(skip_init: bool = False) -> sqlite3.Connection:
    db_abs = os.path.abspath(DB_FILE)
    db_dir = os.path.dirname(db_abs)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    if not os.path.exists(db_abs):
        _initialized_db_files.discard(db_abs)
    if not skip_init and db_abs not in _initialized_db_files:
        init_db()
    conn = sqlite3.connect(db_abs, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=10000;")
    return conn


def init_db():
    """Инициализирует таблицы БД и запускает автоматическую миграцию старых данных."""
    db_abs = os.path.abspath(DB_FILE)
    with _init_lock:
        conn = get_db_connection(skip_init=True)
        try:
            try:
                conn.execute("PRAGMA journal_mode=WAL;")
            except Exception as wal_err:
                logging.debug("Failed to enable WAL mode for %s: %s", db_abs, wal_err)
            with conn:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS vpn_sessions (
                        session_id TEXT,
                        username TEXT,
                        ip TEXT,
                        connect_time TEXT,
                        disconnect_time TEXT,
                        duration TEXT,
                        is_new_ip INTEGER,
                        download_bytes INTEGER DEFAULT 0,
                        upload_bytes INTEGER DEFAULT 0,
                        PRIMARY KEY (username, session_id)
                    );
                """)

                # Автоматическая миграция: добавляем новые колонки для трафика, если их нет
                try:
                    conn.execute("ALTER TABLE vpn_sessions ADD COLUMN download_bytes INTEGER DEFAULT 0;")
                except sqlite3.OperationalError:
                    pass # уже существует
                try:
                    conn.execute("ALTER TABLE vpn_sessions ADD COLUMN upload_bytes INTEGER DEFAULT 0;")
                except sqlite3.OperationalError:
                    pass # уже существует
                try:
                    conn.execute("ALTER TABLE vpn_sessions ADD COLUMN cumulative_tx INTEGER DEFAULT 0;")
                except sqlite3.OperationalError:
                    pass # уже существует
                try:
                    conn.execute("ALTER TABLE vpn_sessions ADD COLUMN cumulative_rx INTEGER DEFAULT 0;")
                except sqlite3.OperationalError:
                    pass # уже существует

                conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_username ON vpn_sessions (username);")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_ip ON vpn_sessions (ip);")
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS bot_state (
                        key TEXT PRIMARY KEY,
                        value TEXT
                    );
                """)
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS temp_bans (
                        server_ip TEXT,
                        dst_ip TEXT,
                        expire_time TEXT,
                        reason TEXT DEFAULT 'Вручную',
                        PRIMARY KEY (server_ip, dst_ip)
                    );
                """)
                try:
                    conn.execute("ALTER TABLE temp_bans ADD COLUMN reason TEXT DEFAULT 'Вручную';")
                except sqlite3.OperationalError:
                    pass # уже существует

                conn.execute("""
                    CREATE TABLE IF NOT EXISTS ips_incidents (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        attacker_ip TEXT,
                        tunnel_name TEXT,
                        attacker_email TEXT,
                        reaction_time TEXT,
                        timestamp TEXT
                    );
                """)
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS approved_ips (
                        username TEXT,
                        ip TEXT,
                        PRIMARY KEY (username, ip)
                    );
                """)
                conn.execute("CREATE INDEX IF NOT EXISTS idx_approved_ips_username ON approved_ips (username);")
                conn.execute("DELETE FROM approved_ips WHERE ip = 'ip' OR (ip NOT LIKE '%.%' AND ip NOT LIKE '%:%');")

                conn.execute("""
                    CREATE TABLE IF NOT EXISTS temp_port_bans (
                        server_ip TEXT,
                        client_ip TEXT,
                        port INTEGER,
                        protocol TEXT DEFAULT 'tcp',
                        expire_time TEXT,
                        reason TEXT DEFAULT 'Вручную',
                        PRIMARY KEY (server_ip, client_ip, port, protocol)
                    );
                """)

                conn.execute("""
                    CREATE TABLE IF NOT EXISTS router_allowed_ports (
                        server_ip TEXT DEFAULT 'router',
                        client_ip TEXT,
                        port INTEGER,
                        protocol TEXT DEFAULT 'tcp',
                        created_at TEXT,
                        reason TEXT DEFAULT 'Вручную',
                        PRIMARY KEY (server_ip, client_ip, port, protocol)
                    );
                """)

            logging.info("database_database_tables_successfully_verified_created_with")
        
            # Миграция из JSON файла при первом запуске
            if os.path.exists(JSON_FILE):
                logging.info("database_old_json_history_file_detected_starting")
                try:
                    with open(JSON_FILE, 'r', encoding='utf-8') as f:
                        history = json.load(f)

                    migrated_count = 0
                    with conn:
                        for username, sessions in history.items():
                            for s in sessions:
                                # Проверяем, существует ли уже эта сессия
                                cursor = conn.execute(
                                    "SELECT 1 FROM vpn_sessions WHERE username = ? AND session_id = ?",
                                    (username, str(s['session_id']))
                                )
                                if not cursor.fetchone():
                                    conn.execute("""
                                        INSERT INTO vpn_sessions (session_id, username, ip, connect_time, disconnect_time, duration, is_new_ip)
                                        VALUES (?, ?, ?, ?, ?, ?, ?)
                                    """, (
                                        str(s['session_id']),
                                        username,
                                        s.get('ip'),
                                        s.get('connect_time'),
                                        s.get('disconnect_time'),
                                        s.get('duration'),
                                        1 if s.get('is_new_ip') else 0
                                    ))
                                    migrated_count += 1

                    logging.info("database_migration_completed_successfully_transferred_records", migrated_count)

                    # Переименовываем старый JSON файл в бэкап, чтобы не сканировать повторно
                    backup_file = JSON_FILE + ".backup"
                    if os.path.exists(backup_file):
                        os.remove(backup_file)
                    os.rename(JSON_FILE, backup_file)
                    logging.info("database_staryy_fayl_istorii_pereimenovan_v", os.path.basename(backup_file))
                except Exception as e:
                    logging.error("database_error_migrating_old_history", e)
            _initialized_db_files.add(db_abs)
        finally:
            conn.close()

# --- Асинхронные обертки для операций БД ---

async def execute_write(query: str, params: tuple = ()) -> bool:
    """Выполняет команду записи (INSERT/UPDATE/DELETE) в потокобезопасном режиме."""
    async with _db_lock:
        def _write():
            conn = get_db_connection()
            try:
                with conn:
                    conn.execute(query, params)
                return True
            except Exception as e:
                logging.error("database_error_write_error_query", e, query)
                return False
            finally:
                conn.close()
        return await asyncio.to_thread(_write)

async def execute_read_all(query: str, params: tuple = ()) -> List[dict]:
    """Выполняет чтение списка строк."""
    def _read():
        conn = get_db_connection()
        try:
            cursor = conn.execute(query, params)
            return [dict(row) for row in cursor.fetchall()]
        except Exception as e:
            logging.error("database_error_read_error_query", e, query)
            return []
        finally:
            conn.close()
    return await asyncio.to_thread(_read)

async def execute_read_one(query: str, params: tuple = ()) -> Optional[dict]:
    """Выполняет чтение одной строки."""
    def _read():
        conn = get_db_connection()
        try:
            cursor = conn.execute(query, params)
            row = cursor.fetchone()
            return dict(row) if row else None
        except Exception as e:
            logging.error("database_error_row_read_error_query", e, query)
            return None
        finally:
            conn.close()
    return await asyncio.to_thread(_read)


async def execute_write_many(query: str, params_list: List[tuple]) -> bool:
    """Выполняет пакетную запись (executemany) в SQLite в одной транзакции."""
    if not params_list:
        return True

    def _write_many():
        conn = get_db_connection()
        try:
            with conn:
                conn.executemany(query, params_list)
            return True
        except Exception as e:
            logging.error("database_error_write_error_query", e, query)
            return False
        finally:
            conn.close()

    return await asyncio.to_thread(_write_many)


async def get_state(key: str, default=None):
    """Считывает сериализованный JSON-объект состояния из БД по ключу."""
    row = await execute_read_one("SELECT value FROM bot_state WHERE key = ?", (key,))
    if not row:
        return default
    try:
        return json.loads(row['value'])
    except Exception as e:
        logging.error("database_deserialization_state_error_for", key, e)
        return default


async def set_state(key: str, value) -> bool:
    """Записывает сериализованный JSON-объект состояния в БД по ключу."""
    try:
        val_str = json.dumps(value, ensure_ascii=False)
        return await execute_write(
            "INSERT OR REPLACE INTO bot_state (key, value) VALUES (?, ?)",
            (key, val_str)
        )
    except Exception as e:
        logging.error("database_serialization_state_error_for", key, e)
        return False

async def log_ips_incident(attacker_ip: str, tunnel_name: str, attacker_email: str, reaction_time: str) -> bool:
    """Записывает инцидент IPS в базу данных."""
    import datetime
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return await execute_write(
        "INSERT INTO ips_incidents (attacker_ip, tunnel_name, attacker_email, reaction_time, timestamp) VALUES (?, ?, ?, ?, ?)",
        (attacker_ip, tunnel_name, attacker_email, reaction_time, timestamp)
    )

async def get_node_whitelists() -> dict:
    """Возвращает все белые списки нод."""
    return await get_state("ips_node_whitelists", {})

async def save_node_whitelists(whitelists: dict) -> bool:
    """Сохраняет все белые списки нод."""
    return await set_state("ips_node_whitelists", whitelists)

def _normalize_trusted_entry(entry: Any) -> Optional[Tuple[str, int]]:
    if isinstance(entry, int) and not isinstance(entry, bool):
        return "local", entry
    if isinstance(entry, (tuple, list)) and len(entry) == 2 and str(entry[1]).isdigit():
        hid = str(entry[0]).strip() or "local"
        return hid, int(entry[1])
    s = str(entry).strip()
    if s.isdigit():
        return "local", int(s)
    if ":" in s:
        hid, v = s.rsplit(":", 1)
        if v.isdigit():
            return (hid.strip() or "local"), int(v)
    return None


def _parse_vmid_state_list(val: Any) -> List[Tuple[str, int]]:
    entries: List[Tuple[str, int]] = []
    if isinstance(val, list):
        for item in val:
            parsed = _normalize_trusted_entry(item)
            if parsed and parsed not in entries:
                entries.append(parsed)
    return entries


async def _get_vmid_state_entries(state_key: str) -> List[Tuple[str, int]]:
    """Возвращает список пар (host_id, vmid) для указанного ключа состояния bot_state."""
    return _parse_vmid_state_list(await get_state(state_key, []))


async def _add_vmid_state_entry(
    state_key: str,
    vmid: int,
    host_id: Optional[str] = None,
    *,
    host_aliases: Optional[Set[str]] = None,
) -> bool:
    """Атомарно добавляет (host_id, vmid) в список состояния bot_state."""
    async with _state_lock:
        val = await get_state(state_key, [])
        items = list(val) if isinstance(val, list) else []
        target_hid = host_id or "local"
        target_vmid = int(vmid)
        token: Any = target_vmid if target_hid == "local" else f"{target_hid}:{target_vmid}"
        allowed_hids = set(host_aliases) if host_aliases else {target_hid}
        allowed_hids.add(target_hid)

        new_items = []
        found = False
        changed = False
        for existing in items:
            parsed = _normalize_trusted_entry(existing)
            if parsed is not None and parsed[1] == target_vmid and parsed[0] in allowed_hids:
                if not found:
                    if existing != token:
                        new_items.append(token)
                        changed = True
                    else:
                        new_items.append(existing)
                    found = True
                else:
                    changed = True
            else:
                new_items.append(existing)

        if found:
            return await set_state(state_key, new_items) if changed else True
        new_items.append(token)
        return await set_state(state_key, new_items)


async def _remove_vmid_state_entry(
    state_key: str,
    vmid: int,
    host_id: Optional[str] = None,
    *,
    host_aliases: Optional[Set[str]] = None,
) -> bool:
    """Атомарно удаляет (host_id, vmid) из списка состояния bot_state."""
    async with _state_lock:
        val = await get_state(state_key, [])
        items = list(val) if isinstance(val, list) else []
        target_hid = host_id or "local"
        allowed_hids = set(host_aliases) if host_aliases else {target_hid}
        allowed_hids.add(target_hid)
        target_vmid = int(vmid)
        new_items = []
        for item in items:
            parsed = _normalize_trusted_entry(item)
            if parsed is not None and parsed[1] == target_vmid and parsed[0] in allowed_hids:
                continue
            new_items.append(item)
        if len(new_items) != len(items):
            return await set_state(state_key, new_items)
        return True


def _get_vmid_state_entries_sync(state_key: str) -> List[Tuple[str, int]]:
    """Синхронное чтение списка пар (host_id, vmid) из SQLite bot_state."""
    conn = get_db_connection()
    try:
        cursor = conn.execute("SELECT value FROM bot_state WHERE key = ?", (state_key,))
        row = cursor.fetchone()
        if row and row['value']:
            return _parse_vmid_state_list(json.loads(row['value']))
    except Exception:
        pass
    finally:
        conn.close()
    return []


async def get_trusted_vpn_entries() -> List[Tuple[str, int]]:
    """Возвращает все записи доверенных VPN-контейнеров в формате (host_id, vmid)."""
    return await _get_vmid_state_entries("trusted_vpn_vmids")


async def get_trusted_vpn_vmids(host_id: Optional[str] = None) -> List[int]:
    """Возвращает список VMID доверенных контейнеров (для local или указанного host_id)."""
    target_hid = host_id or "local"
    return [v for hid, v in await get_trusted_vpn_entries() if hid == target_hid]


async def add_trusted_vpn_vmid(
    vmid: int,
    host_id: Optional[str] = None,
    *,
    host_aliases: Optional[Set[str]] = None,
) -> bool:
    """Добавляет VMID (с опциональным host_id) в список доверенных контейнеров."""
    return await _add_vmid_state_entry(
        "trusted_vpn_vmids",
        vmid,
        host_id=host_id,
        host_aliases=host_aliases,
    )


async def remove_trusted_vpn_vmid(
    vmid: int,
    host_id: Optional[str] = None,
    *,
    host_aliases: Optional[Set[str]] = None,
) -> bool:
    """Удаляет VMID (для local или указанного host_id) из списка доверенных контейнеров."""
    return await _remove_vmid_state_entry(
        "trusted_vpn_vmids",
        vmid,
        host_id=host_id,
        host_aliases=host_aliases,
    )


def get_trusted_vpn_entries_sync_from_db() -> List[Tuple[str, int]]:
    """Синхронное чтение всех записей (host_id, vmid) доверенных контейнеров из SQLite."""
    return _get_vmid_state_entries_sync("trusted_vpn_vmids")


def get_trusted_vpn_vmids_sync_from_db(host_id: Optional[str] = None) -> List[int]:
    """Синхронное чтение доверенных контейнеров из SQLite при первом старте/инициализации."""
    target_hid = host_id or "local"
    return [v for hid, v in get_trusted_vpn_entries_sync_from_db() if hid == target_hid]


async def get_muted_ram_entries() -> List[Tuple[str, int]]:
    """Возвращает все записи LXC/VM с отключёнными RAM-уведомлениями в формате (host_id, vmid)."""
    return await _get_vmid_state_entries("muted_ram_vmids")


async def get_muted_ram_vmids(host_id: Optional[str] = None) -> List[int]:
    """Возвращает список VMID с отключёнными RAM-уведомлениями для указанного host_id."""
    target_hid = host_id or "local"
    return [v for hid, v in await get_muted_ram_entries() if hid == target_hid]


async def mute_ram_warn_vmid(vmid: int, host_id: Optional[str] = None) -> bool:
    """Добавляет VMID (с опциональным host_id) в список игнорирования RAM-уведомлений."""
    return await _add_vmid_state_entry("muted_ram_vmids", vmid, host_id=host_id)


async def unmute_ram_warn_vmid(
    vmid: int,
    host_id: Optional[str] = None,
    *,
    host_aliases: Optional[Set[str]] = None,
) -> bool:
    """Удаляет VMID (для local или указанного host_id) из списка игнорирования RAM-уведомлений."""
    return await _remove_vmid_state_entry(
        "muted_ram_vmids",
        vmid,
        host_id=host_id,
        host_aliases=host_aliases,
    )


def get_muted_ram_entries_sync_from_db() -> List[Tuple[str, int]]:
    """Синхронное чтение всех записей (host_id, vmid) с отключёнными RAM-уведомлениями из SQLite."""
    return _get_vmid_state_entries_sync("muted_ram_vmids")

async def is_whitelisted(node: str, ip: Optional[str] = None, port: Optional[int] = None, process: Optional[str] = None) -> bool:
    """
    Проверяет, находится ли IP:Порт или Процесс в белом списке для данной ноды или глобально.
    """
    whitelists = await get_node_whitelists()
    
    # Проверяем конкретную ноду и глобальную ноду
    nodes_to_check = ["global", node]
    
    for n in nodes_to_check:
        wl = whitelists.get(n, {})
        
        # Проверяем процессы
        if process:
            proc_wl = wl.get("processes", [])
            if process.lower().strip() in [p.lower().strip() for p in proc_wl]:
                logging.info("whitelist_check_process_is_whitelisted_on_node", process, n)
                return True
                
        # Проверяем IP и Порт
        if ip:
            norm_target_ip = str(ip).strip()
            try:
                norm_target_ip = str(ipaddress.ip_address(norm_target_ip))
            except ValueError:
                pass
            ip_port_wl = wl.get("ip_ports", [])
            for raw_entry in ip_port_wl:
                entry = str(raw_entry).strip()
                if not entry:
                    continue
                entry_ip = entry
                entry_port = None
                try:
                    # Если правило — чистый IPv4/IPv6 без порта
                    entry_ip = str(ipaddress.ip_address(entry))
                except ValueError:
                    if entry.startswith("[") and "]" in entry:
                        idx = entry.index("]")
                        entry_ip = entry[1:idx]
                        rest = entry[idx + 1:]
                        if rest.startswith(":"):
                            entry_port = rest[1:]
                    elif ":" in entry:
                        entry_ip, entry_port = entry.rsplit(":", 1)
                    try:
                        if entry_ip != "*":
                            entry_ip = str(ipaddress.ip_address(entry_ip))
                    except ValueError:
                        pass

                if entry_ip == norm_target_ip or entry_ip == "*":
                    if entry_port is None or entry_port == "*" or (port is not None and str(entry_port) == str(port)):
                        logging.info("whitelist_check_connection_matched_rule_on_node" if entry_port is not None else "whitelist_check_ip_matched_rule_on_node", ip, *( [port, entry, n] if entry_port is not None else [entry, n] ))
                        return True
                        
    return False


# --- Разрешенные порты клиентов роутера (in-memory кэш + SQLite) ---

_router_allowed_ports_cache: Set[Tuple[str, int, str]] = set()
_router_allowed_cache_initialized: bool = False
_router_cache_lock = threading.Lock()


def _parse_db_datetime(raw: str):
    """Разбирает строку времени из SQLite (YYYY-MM-DD HH:MM:SS или ISO) в naive local datetime."""
    import datetime
    val = str(raw or "").strip()
    if not val:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S",):
        try:
            return datetime.datetime.strptime(val, fmt)
        except ValueError:
            pass
    dt = datetime.datetime.fromisoformat(val)
    if dt.tzinfo is not None:
        dt = dt.astimezone().replace(tzinfo=None)
    return dt


def get_router_allowed_ports_cache() -> Set[Tuple[str, int, str]]:
    """Возвращает снимок кэша разрешенных портов клиентов роутера (client_ip, port, proto)."""
    global _router_allowed_ports_cache, _router_allowed_cache_initialized
    with _router_cache_lock:
        if not _router_allowed_cache_initialized:
            try:
                conn = get_db_connection()
                try:
                    cursor = conn.execute("SELECT client_ip, port, protocol FROM router_allowed_ports WHERE server_ip = 'router'")
                    for row in cursor.fetchall():
                        _router_allowed_ports_cache.add((row['client_ip'], int(row['port']), row['protocol'].lower()))
                    _router_allowed_cache_initialized = True
                finally:
                    conn.close()
            except Exception as e:
                logging.debug("Failed to sync load router allowed ports cache: %s", e)
        return set(_router_allowed_ports_cache)


async def init_router_allowed_ports_cache():
    """Асинхронная инициализация кэша разрешенных портов роутера."""
    global _router_allowed_ports_cache, _router_allowed_cache_initialized
    try:
        rows = await execute_read_all("SELECT client_ip, port, protocol FROM router_allowed_ports WHERE server_ip = 'router'")
        new_cache = {(r['client_ip'], int(r['port']), r['protocol'].lower()) for r in rows}
        with _router_cache_lock:
            _router_allowed_ports_cache = new_cache
            _router_allowed_cache_initialized = True
    except Exception as e:
        logging.error("Error initializing router allowed ports cache: %s", e)

async def get_router_allowed_ports(client_ip: Optional[str] = None) -> List[Dict[str, Any]]:
    """Возвращает список разрешенных портов клиентов роутера."""
    if client_ip:
        return await execute_read_all(
            "SELECT * FROM router_allowed_ports WHERE server_ip = 'router' AND client_ip = ? ORDER BY port ASC",
            (client_ip,)
        )
    return await execute_read_all("SELECT * FROM router_allowed_ports WHERE server_ip = 'router' ORDER BY client_ip, port ASC")

async def add_router_allowed_port(client_ip: str, port: int, protocol: str = 'tcp', reason: str = 'Вручную') -> bool:
    """Добавляет разрешенный порт клиенту роутера в БД и кэш."""
    import datetime
    created_at = datetime.datetime.now().isoformat()
    proto = protocol.lower()
    ok = await execute_write(
        "INSERT OR REPLACE INTO router_allowed_ports (server_ip, client_ip, port, protocol, created_at, reason) VALUES (?, ?, ?, ?, ?, ?)",
        ("router", client_ip, int(port), proto, created_at, reason)
    )
    if ok:
        with _router_cache_lock:
            _router_allowed_ports_cache.add((client_ip, int(port), proto))
    return ok

async def remove_router_allowed_port(client_ip: str, port: int, protocol: str = 'tcp') -> bool:
    """Удаляет разрешенный порт клиенту роутера из БД и кэша."""
    proto = protocol.lower()
    ok = await execute_write(
        "DELETE FROM router_allowed_ports WHERE server_ip = ? AND client_ip = ? AND port = ? AND protocol = ?",
        ("router", client_ip, int(port), proto)
    )
    if ok:
        with _router_cache_lock:
            _router_allowed_ports_cache.discard((client_ip, int(port), proto))
    return ok

async def is_router_port_allowed(client_ip: str, port: int, protocol: str = 'tcp') -> bool:
    """
    Проверяет, разрешен ли конкретный порт или все порты для клиента роутера.
    """
    proto = protocol.lower()
    cache = get_router_allowed_ports_cache()
    # 1. Точное совпадение (client, port, proto)
    if (client_ip, int(port), proto) in cache:
        return True
    # 2. Любой протокол на этот порт
    if (client_ip, int(port), 'all') in cache:
        return True
    # 3. Все порты разрешены для данного клиента (port=0)
    if (client_ip, 0, 'all') in cache or (client_ip, 0, proto) in cache:
        return True
    # 4. Wildcard для всех клиентов (*, port, proto) или (*, 0, all)
    if ("*", int(port), proto) in cache or ("*", int(port), "all") in cache or ("*", 0, "all") in cache:
        return True
    return False



import ipaddress

def is_valid_ip_or_cidr(val: str) -> bool:
    val = (val or "").strip()
    if not val or val == "ip":
        return False
    try:
        ipaddress.ip_address(val)
        return True
    except ValueError:
        pass
    try:
        ipaddress.ip_network(val, strict=False)
        return True
    except ValueError:
        pass
    return False

async def is_ip_approved(username: str, ip: str) -> bool:
    """Проверяет, одобрен ли IP для пользователя (без учета регистра имени пользователя)."""
    if not is_valid_ip_or_cidr(ip):
        return False
    row = await execute_read_one(
        "SELECT 1 FROM approved_ips WHERE LOWER(username) = LOWER(?) AND ip = ?",
        (username, ip)
    )
    return row is not None


async def approve_ip(username: str, ip: str) -> bool:
    """Добавляет IP в список одобренных для пользователя в базе данных."""
    if not is_valid_ip_or_cidr(ip):
        logging.warning(f"Invalid IP '{ip}' passed to approve_ip for {username}")
        return False
    return await execute_write(
        "INSERT OR IGNORE INTO approved_ips (username, ip) VALUES (?, ?)",
        (username, ip)
    )


async def cleanup_orphaned_approved_ips(active_emails: set) -> int:
    """Удаляет из базы данных бота (approved_ips) удаленных пользователей, которых больше нет на панелях."""
    if not active_emails:
        return 0
    # Приводим к нижнему регистру для надежной сверки
    active_emails_lower = {e.lower() for e in active_emails}
    rows = await execute_read_all("SELECT DISTINCT username FROM approved_ips")
    if not rows:
        return 0
    deleted_count = 0
    for row in rows:
        username = row.get("username") if isinstance(row, dict) else row[0]
        if username and username.lower() not in active_emails_lower:
            await execute_write("DELETE FROM approved_ips WHERE username = ?", (username,))
            deleted_count += 1
            logging.info(f"[Cleanup] Removed orphaned approved_ips for deleted user: {username}")
    return deleted_count


async def save_vpn_connect(username: str, ip: str, connect_time_str: str, tx: int, rx: int) -> str:
    """
    Сохраняет событие подключения к VPN в базу данных.
    Проверяет, является ли данный IP новым для этого пользователя.
    Возвращает сгенерированный session_id.
    """
    import uuid
    # 1. Проверяем, одобрен ли IP
    is_approved = await is_ip_approved(username, ip)
    is_new_ip = 0 if is_approved else 1
    
    # 2. Генерируем уникальный session_id
    session_id = str(uuid.uuid4())
    
    # 3. Записываем в базу данных
    ok = await execute_write(
        "INSERT INTO vpn_sessions (session_id, username, ip, connect_time, disconnect_time, duration, is_new_ip, download_bytes, upload_bytes) VALUES (?, ?, ?, ?, NULL, NULL, ?, ?, ?)",
        (session_id, username, ip, connect_time_str, is_new_ip, tx, rx)
    )
    if ok:
        logging.info("[Database] Connection registered: %s (%s), is_approved=%s, is_new_ip=%s, session_id=%s", username, ip, is_approved, is_new_ip, session_id)
    else:
        logging.error("controller_database_error_saving_connection", f"INSERT failed for {username} ({ip})")
    return session_id


async def save_vpn_disconnect(username: str, ip: str, disconnect_time_str: str, tx: int, rx: int):
    """
    Обновляет сессию VPN информацией о времени отключения, длительности и потреблении трафика.
    Корректно рассчитывает дельту сессии из накопительного счетчика tx/rx демона.
    """
    # 1. Ищем последнюю активную сессию пользователя с этого IP
    session = await execute_read_one(
        "SELECT session_id, connect_time, download_bytes, upload_bytes FROM vpn_sessions WHERE username = ? AND ip = ? AND disconnect_time IS NULL ORDER BY connect_time DESC LIMIT 1",
        (username, ip)
    )
    
    if session:
        session_id = session['session_id']
        connect_time_str = session['connect_time']
        initial_tx = session['download_bytes'] or 0
        initial_rx = session['upload_bytes'] or 0
        
        # Если baseline при старте сессии был 0, проверяем последнюю закрытую сессию
        if initial_tx == 0 and tx > 0:
            prev = await execute_read_one(
                "SELECT cumulative_tx, cumulative_rx FROM vpn_sessions WHERE username = ? AND session_id != ? AND cumulative_tx > 0 ORDER BY connect_time DESC LIMIT 1",
                (username, session_id)
            )
            if prev:
                initial_tx = prev['cumulative_tx'] or 0
                initial_rx = prev['cumulative_rx'] or 0

        # Расчет реальной дельты потребленного трафика за сессию
        diff_tx = max(0, tx - initial_tx) if tx >= initial_tx else tx
        diff_rx = max(0, rx - initial_rx) if rx >= initial_rx else rx
        
        # Расчет длительности
        try:
            conn_dt = _parse_db_datetime(connect_time_str)
            disc_dt = _parse_db_datetime(disconnect_time_str)
            duration_sec = max(0, int((disc_dt - conn_dt).total_seconds())) if (conn_dt and disc_dt) else 0
        except Exception:
            duration_sec = 0
            
        from core.messages.history import format_session_duration
        duration_str = format_session_duration(duration_sec)
            
        ok = await execute_write(
            "UPDATE vpn_sessions SET disconnect_time = ?, duration = ?, download_bytes = ?, upload_bytes = ?, cumulative_tx = ?, cumulative_rx = ? WHERE username = ? AND session_id = ?",
            (disconnect_time_str, duration_str, diff_tx, diff_rx, tx, rx, username, session_id)
        )
        if not ok:
            logging.error("controller_database_error_saving_disconnection", f"UPDATE failed for {username} ({ip})")
        is_noise = (duration_sec <= 3 and diff_tx == 0 and diff_rx == 0)
        if ok and not is_noise:
            logging.info("database_disconnection_registered_used_tx_rx", username, ip, diff_tx, diff_rx, session_id)
        return session_id, duration_sec, diff_tx, diff_rx
    else:
        # Резервный вариант: если сессия не найдена (пропустили подключение), создаем завершенную
        import uuid
        session_id = str(uuid.uuid4())
        
        row = await execute_read_one(
            "SELECT 1 FROM vpn_sessions WHERE username = ? AND ip = ? LIMIT 1",
            (username, ip)
        )
        is_new_ip = 0 if row else 1
        from core.messages.history import format_session_duration
        duration_str = format_session_duration(None)

        prev = await execute_read_one(
            "SELECT cumulative_tx, cumulative_rx FROM vpn_sessions WHERE username = ? AND cumulative_tx > 0 ORDER BY connect_time DESC LIMIT 1",
            (username,)
        )
        prev_tx = prev['cumulative_tx'] or 0 if prev else 0
        prev_rx = prev['cumulative_rx'] or 0 if prev else 0
        diff_tx = max(0, tx - prev_tx) if tx >= prev_tx else tx
        diff_rx = max(0, rx - prev_rx) if rx >= prev_rx else rx
        
        ok = await execute_write(
            "INSERT INTO vpn_sessions (session_id, username, ip, connect_time, disconnect_time, duration, is_new_ip, download_bytes, upload_bytes, cumulative_tx, cumulative_rx) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (session_id, username, ip, disconnect_time_str, disconnect_time_str, duration_str, is_new_ip, diff_tx, diff_rx, tx, rx)
        )
        if ok:
            logging.info("database_disconnection_registered_without_connection_session_id", username, ip, session_id)
        else:
            logging.error("controller_database_error_saving_disconnection", f"INSERT fallback failed for {username} ({ip})")
        return session_id, 0, diff_tx, diff_rx


async def get_client_cumulative_traffic(username: str) -> tuple[int, int]:
    """Возвращает совокупный исторический трафик (download, upload) пользователя из базы бота."""
    if not username:
        return 0, 0
    try:
        row_max = await execute_read_one(
            "SELECT MAX(cumulative_tx) as max_down, MAX(cumulative_rx) as max_up FROM vpn_sessions WHERE username = ?",
            (username,)
        )
        max_down = int(row_max.get('max_down') or 0) if row_max else 0
        max_up = int(row_max.get('max_up') or 0) if row_max else 0

        row_sum = await execute_read_one(
            "SELECT SUM(download_bytes) as total_down, SUM(upload_bytes) as total_up FROM vpn_sessions WHERE username = ?",
            (username,)
        )
        total_down = int(row_sum.get('total_down') or 0) if row_sum else 0
        total_up = int(row_sum.get('total_up') or 0) if row_sum else 0

        final_down = max(max_down, total_down)
        final_up = max(max_up, total_up)
        return final_down, final_up
    except Exception:
        pass
    return 0, 0


async def prune_stale_bot_state(
    *,
    audit_keys: Optional[Sequence[str]] = None,
    whitelist_nodes: Optional[Sequence[str]] = None,
    router_clients: Optional[Sequence[str]] = None,
    approved_pairs: Optional[Sequence[Tuple[str, str]]] = None,
    approved_ips: Optional[Sequence[str]] = None,
    active_emails: Optional[set] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Удаляет устаревшие записи узлов, правил маршрутизатора и одобренных IP из БД."""
    report: Dict[str, Any] = {
        "audit_log_last_ids_removed": [],
        "ips_node_whitelists_removed": [],
        "router_allowed_ports_removed": 0,
        "approved_ips_removed": 0,
        "dry_run": dry_run,
    }

    async with _state_lock:
        if audit_keys:
            target_audit = {str(k).strip() for k in audit_keys if str(k).strip()}
            state = await get_state("audit_log_last_ids", {})
            if isinstance(state, dict):
                matched = [k for k in state if k in target_audit]
                if matched:
                    report["audit_log_last_ids_removed"] = sorted(matched)
                    if not dry_run:
                        updated = {k: v for k, v in state.items() if k not in target_audit}
                        await set_state("audit_log_last_ids", updated)

        if whitelist_nodes:
            target_nodes = {str(k).strip() for k in whitelist_nodes if str(k).strip()}
            wl = await get_node_whitelists()
            if isinstance(wl, dict):
                matched_nodes = [k for k in wl if k in target_nodes]
                if matched_nodes:
                    report["ips_node_whitelists_removed"] = sorted(matched_nodes)
                    if not dry_run:
                        updated_wl = {k: v for k, v in wl.items() if k not in target_nodes}
                        await save_node_whitelists(updated_wl)

    if router_clients:
        clean_clients = sorted({str(c).strip() for c in router_clients if str(c).strip()})
        if clean_clients:
            placeholders = ",".join("?" for _ in clean_clients)
            row = await execute_read_one(
                f"SELECT COUNT(*) AS cnt FROM router_allowed_ports WHERE server_ip = 'router' AND client_ip IN ({placeholders})",
                tuple(clean_clients),
            )
            cnt = int(row.get("cnt") or 0) if row else 0
            report["router_allowed_ports_removed"] += cnt
            if cnt and not dry_run:
                await execute_write(
                    f"DELETE FROM router_allowed_ports WHERE server_ip = 'router' AND client_ip IN ({placeholders})",
                    tuple(clean_clients),
                )
                await init_router_allowed_ports_cache()

    if approved_pairs:
        for username, ip in approved_pairs:
            u = str(username or "").strip()
            addr = str(ip or "").strip()
            if not u or not addr:
                continue
            row = await execute_read_one(
                "SELECT COUNT(*) AS cnt FROM approved_ips WHERE LOWER(username) = LOWER(?) AND ip = ?",
                (u, addr),
            )
            cnt = int(row.get("cnt") or 0) if row else 0
            report["approved_ips_removed"] += cnt
            if cnt and not dry_run:
                await execute_write(
                    "DELETE FROM approved_ips WHERE LOWER(username) = LOWER(?) AND ip = ?",
                    (u, addr),
                )

    if approved_ips:
        clean_ips = sorted({str(ip).strip() for ip in approved_ips if str(ip).strip()})
        if clean_ips:
            placeholders = ",".join("?" for _ in clean_ips)
            row = await execute_read_one(
                f"SELECT COUNT(*) AS cnt FROM approved_ips WHERE ip IN ({placeholders})",
                tuple(clean_ips),
            )
            cnt = int(row.get("cnt") or 0) if row else 0
            report["approved_ips_removed"] += cnt
            if cnt and not dry_run:
                await execute_write(
                    f"DELETE FROM approved_ips WHERE ip IN ({placeholders})",
                    tuple(clean_ips),
                )

    if active_emails:
        if dry_run:
            active_lower = {e.lower() for e in active_emails}
            rows = await execute_read_all("SELECT username FROM approved_ips")
            report["approved_ips_removed"] += sum(
                1 for r in (rows or []) if (r.get("username") if isinstance(r, dict) else r[0]).lower() not in active_lower
            )
        else:
            rows = await execute_read_all("SELECT DISTINCT username FROM approved_ips")
            active_lower = {e.lower() for e in active_emails}
            orphaned = [
                (r.get("username") if isinstance(r, dict) else r[0])
                for r in (rows or [])
            ]
            orphaned_cnt = 0
            for uname in orphaned:
                if uname and uname.lower() not in active_lower:
                    row = await execute_read_one("SELECT COUNT(*) AS cnt FROM approved_ips WHERE username = ?", (uname,))
                    orphaned_cnt += int(row.get("cnt") or 0) if row else 0
            await cleanup_orphaned_approved_ips(active_emails)
            report["approved_ips_removed"] += orphaned_cnt

    return report




