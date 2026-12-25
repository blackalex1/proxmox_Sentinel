import asyncio
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
import logging
import os
import re
import shlex
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, Union
import asyncssh

from core.config import resolve_config_path, settings
from core.runtime_state import (
    recent_bot_ports,
    record_bot_port,
    record_bot_ssh_connect,
    revoke_bot_ssh_connect,
)

# Хранилище постоянных соединений: server_ip -> asyncssh.SSHClientConnection
_ssh_connections = {}
_conn_lock = asyncio.Lock()
_auth_cooldown_until = {}
_AUTH_FAILURE_COOLDOWN_SEC = 30.0
_KEY_FP_CACHE: Dict[Tuple[str, float], set[str]] = {}


def normalize_ssh_fingerprint(fp: Optional[str]) -> str:
    """Нормализует SSH-отпечаток ключа (убирает пробелы и хвостовой '=' у SHA256)."""
    val = str(fp or "").strip()
    if not val:
        return ""
    if val.upper().startswith("SHA256:"):
        body = val.split(":", 1)[1].strip().rstrip("=")
        return f"SHA256:{body}"
    return val


def get_ssh_key_fingerprints(key_path: Optional[str]) -> set[str]:
    """Возвращает нормализованные SHA256/MD5-отпечатки настроенного SSH-ключа бота."""
    raw = str(key_path or "").strip()
    if not raw:
        return set()
    resolved = resolve_config_path(raw)
    if not resolved or not os.path.isfile(resolved):
        return set()

    try:
        mtime = float(os.path.getmtime(resolved))
    except OSError:
        mtime = 0.0

    cache_key = (resolved, mtime)
    cached = _KEY_FP_CACHE.get(cache_key)
    if cached is not None:
        return set(cached)

    fps: set[str] = set()
    try:
        priv = asyncssh.read_private_key(resolved)
        for hash_name in ("sha256", "md5"):
            try:
                fp = priv.get_fingerprint(hash_name)
                if fp:
                    fps.add(normalize_ssh_fingerprint(fp))
            except Exception:
                pass
    except Exception:
        pass

    pub_path = f"{resolved}.pub"
    if os.path.isfile(pub_path):
        try:
            pub = asyncssh.read_public_key(pub_path)
            for hash_name in ("sha256", "md5"):
                try:
                    fp = pub.get_fingerprint(hash_name)
                    if fp:
                        fps.add(normalize_ssh_fingerprint(fp))
                except Exception:
                    pass
        except Exception:
            pass

    if fps:
        if len(_KEY_FP_CACHE) > 128:
            _KEY_FP_CACHE.clear()
        _KEY_FP_CACHE[cache_key] = set(fps)
    return fps


def get_active_ssh_client_ports() -> set[int]:
    """Возвращает локальные TCP-порты всех активных asyncssh-соединений бота."""
    ports: set[int] = set()
    for conn in list(_ssh_connections.values()):
        try:
            if conn and not conn.is_closed():
                sock = conn.get_extra_info("socket")
                if sock:
                    sockname = sock.getsockname()
                    if sockname and isinstance(sockname, tuple) and len(sockname) >= 2:
                        ports.add(int(sockname[1]))
        except Exception:
            pass
    return ports

# Реестр недавних sudo -n команд самого бота для подавления ложных SUDO_EXEC алертов:
# (match_kind, normalized_host, ssh_user, canonical_command) -> monotonic_expires_at
_recent_bot_sudo: "OrderedDict[Tuple[str, str, str, str], float]" = OrderedDict()
_MAX_TRACKED_SUDO_CMDS = 4000
_MIN_SUDO_TRUNCATED_PREFIX_LEN = 350
_SUDO_TRUNC_SUFFIX_RE = re.compile(r"(?:\s*\[\.\.\.\]|\s+\.\.\.|\.\.\.)$")
_sudo_host_context_var: ContextVar[Tuple[str, ...]] = ContextVar("_sudo_host_context_var", default=())
_STD_BIN_PREFIXES = (
    "/usr/local/sbin/",
    "/usr/local/bin/",
    "/usr/sbin/",
    "/usr/bin/",
    "/sbin/",
    "/bin/",
)


def _normalize_sudo_host(host: Any) -> str:
    raw = str(host or "").strip()
    if not raw:
        return ""
    return settings._extract_ip_from_host(raw).strip().lower()


def _normalize_sudo_binary(binary: str) -> str:
    token = str(binary or "").strip().strip("'\"")
    for prefix in _STD_BIN_PREFIXES:
        if token.startswith(prefix):
            return token[len(prefix):]
    return token


def _canonicalize_sudo_tokens(cmd: Union[str, Sequence[str]], *, strip_sudo_prefix: bool) -> str:
    """Единая канонизация argv/shell-команды (с учётом кавычек `'...'` и экранирования `\"` в sudo-логах)."""
    if isinstance(cmd, (list, tuple)):
        tokens = [str(part) for part in cmd if str(part) != ""]
    else:
        raw = str(cmd or "").strip()
        if not raw:
            return ""
        try:
            tokens = shlex.split(raw)
        except ValueError:
            tokens = [t.replace('\\"', '"').replace("\\'", "'") for t in raw.split()]
    if not tokens:
        return ""
    if strip_sudo_prefix and os.path.basename(tokens[0].strip("'\"")) == "sudo":
        tokens = tokens[1:]
        while tokens and tokens[0] in ("-n", "--non-interactive"):
            tokens = tokens[1:]
    if not tokens:
        return ""
    tokens[0] = _normalize_sudo_binary(tokens[0])
    return " ".join(" ".join(tokens).split())


def _fold_sudo_quotes(canonical: str) -> str:
    """Сворачивает различия вложенного экранирования кавычек между версиями sudo (<1.9 и >=1.9)."""
    return " ".join(canonical.replace("'", "").replace('"', "").replace("\\", "").split())


def canonicalize_bot_sudo_command(cmd: Union[str, Sequence[str]]) -> str:
    """Нормализует команду, запускаемую ботом через sudo -n, к каноническому виду для сопоставления с auth-логами."""
    return _canonicalize_sudo_tokens(cmd, strip_sudo_prefix=True)


def canonicalize_log_sudo_command(log_command: str) -> str:
    """Нормализует строку COMMAND= из sudo-лога к каноническому виду."""
    return _canonicalize_sudo_tokens(log_command, strip_sudo_prefix=False)


def _prune_bot_sudo_commands(now: float) -> None:
    expired = [k for k, exp in _recent_bot_sudo.items() if exp < now]
    for k in expired:
        _recent_bot_sudo.pop(k, None)


def _store_bot_sudo_key(key: Tuple[str, str, str, str], expires_at: float) -> None:
    existing = _recent_bot_sudo.get(key)
    if existing is None or expires_at > existing:
        _recent_bot_sudo[key] = expires_at
    _recent_bot_sudo.move_to_end(key)


def record_bot_sudo_command(
    server: Optional[Dict[str, Any]],
    cmd: Union[str, Sequence[str]],
    ttl_sec: float = 60.0,
) -> None:
    """Регистрирует sudo -n команду бота на (host, user) с ограниченным TTL для фильтрации self-SUDO алертов."""
    if not isinstance(server, dict):
        return
    host = _normalize_sudo_host(server.get("ip") or server.get("ssh_host") or server.get("host"))
    user = str(server.get("user") or "").strip()
    canonical = canonicalize_bot_sudo_command(cmd)
    if not host or not user or not canonical:
        return

    now = time.monotonic()
    _prune_bot_sudo_commands(now)
    expires_at = now + max(1.0, float(ttl_sec))
    _store_bot_sudo_key(("exact", host, user, canonical), expires_at)
    folded = _fold_sudo_quotes(canonical)
    if folded and folded != canonical:
        _store_bot_sudo_key(("folded", host, user, folded), expires_at)
    while len(_recent_bot_sudo) > _MAX_TRACKED_SUDO_CMDS:
        _recent_bot_sudo.popitem(last=False)


def clear_bot_sudo_commands() -> None:
    """Очищает кэш отслеживаемых sudo-команд бота (используется в тестах)."""
    _recent_bot_sudo.clear()


@contextmanager
def sudo_host_context(hosts: Union[str, Iterable[str], None]):
    """Передает дополнительные алиасы хоста (например, ssh_host) в парсер SUDO_EXEC без изменения его сигнатуры."""
    extra: List[str] = []
    if isinstance(hosts, str):
        norm = _normalize_sudo_host(hosts)
        if norm:
            extra.append(norm)
    elif hosts is not None:
        for h in hosts:
            norm = _normalize_sudo_host(h)
            if norm and norm not in extra:
                extra.append(norm)
    if not extra:
        yield
        return
    merged = tuple(dict.fromkeys((*_sudo_host_context_var.get(()), *extra)))
    token = _sudo_host_context_var.set(merged)
    try:
        yield
    finally:
        _sudo_host_context_var.reset(token)


def _collect_sudo_host_candidates(
    hosts: Union[str, Iterable[str], None],
    scope: Optional[str] = None,
) -> List[str]:
    candidates: List[str] = []

    def _add(val: Any) -> None:
        norm = _normalize_sudo_host(val)
        if norm and norm not in candidates:
            candidates.append(norm)

    if isinstance(hosts, str):
        _add(hosts)
    elif hosts is not None:
        for h in hosts:
            _add(h)
    for h in _sudo_host_context_var.get(()):
        _add(h)

    scope_hid = ""
    if scope and ":" in str(scope):
        scope_hid = str(scope).split(":", 1)[0].strip()

    try:
        pve_hosts = settings.get_proxmox_hosts()
    except Exception:
        pve_hosts = []

    for entry in pve_hosts or ():
        if not isinstance(entry, dict):
            continue
        entry_id = str(entry.get("id") or "").strip()
        entry_host = _normalize_sudo_host(entry.get("host"))
        entry_ssh_host = _normalize_sudo_host(entry.get("ssh_host"))
        if (scope_hid and entry_id == scope_hid) or (
            entry_host and entry_host in candidates
        ) or (
            entry_ssh_host and entry_ssh_host in candidates
        ):
            _add(entry_host)
            _add(entry_ssh_host)

    return candidates


def _build_sudo_truncated_prefix_candidates(log_command: str, folded: str) -> List[str]:
    """Строит префиксные кандидаты для длинных обрезанных syslog sudo-команд (в т.ч. с маркером `[...]` / `...`)."""
    candidates: List[str] = []
    if folded and len(folded) >= _MIN_SUDO_TRUNCATED_PREFIX_LEN:
        candidates.append(folded)
    raw = str(log_command or "").rstrip()
    if _SUDO_TRUNC_SUFFIX_RE.search(raw):
        stripped_raw = _SUDO_TRUNC_SUFFIX_RE.sub("", raw).rstrip()
        if stripped_raw.endswith("\\"):
            stripped_raw = stripped_raw[:-1].rstrip()
        stripped_folded = _fold_sudo_quotes(canonicalize_log_sudo_command(stripped_raw))
        if stripped_folded and len(stripped_folded) >= _MIN_SUDO_TRUNCATED_PREFIX_LEN and stripped_folded not in candidates:
            candidates.append(stripped_folded)
    return candidates


def is_bot_sudo_command(
    hosts: Union[str, Iterable[str], None],
    user: str,
    log_command: str,
    reason: str = "",
    scope: Optional[str] = None,
) -> bool:
    """Возвращает True, если успешный SUDO_EXEC соответствует недавно запущенной sudo -n команде самого бота."""
    if str(reason or "").strip():
        return False
    actor = str(user or "").strip()
    canonical = canonicalize_log_sudo_command(log_command)
    if not actor or not canonical:
        return False
    candidates = _collect_sudo_host_candidates(hosts, scope=scope)
    if not candidates:
        return False

    now = time.monotonic()
    _prune_bot_sudo_commands(now)
    folded = _fold_sudo_quotes(canonical)
    for host in candidates:
        exp = _recent_bot_sudo.get(("exact", host, actor, canonical))
        if exp is not None and exp >= now:
            return True
        if folded:
            exp_folded = _recent_bot_sudo.get(("folded", host, actor, folded))
            if exp_folded is not None and exp_folded >= now:
                return True

    # sudo по умолчанию режет syslog COMMAND= на ~960 байт (syslog_maxlen, иногда добавляя `[...]` / `...`);
    # для длинных команд допускаем точное префиксное совпадение не короче 350 символов.
    prefix_candidates = _build_sudo_truncated_prefix_candidates(log_command, folded)
    if prefix_candidates:
        candidate_set = set(candidates)
        for (kind, rec_host, rec_actor, rec_cmd), exp in _recent_bot_sudo.items():
            if exp < now or kind not in ("exact", "folded"):
                continue
            if rec_actor == actor and rec_host in candidate_set:
                for pfx in prefix_candidates:
                    if len(rec_cmd) > len(pfx) and rec_cmd.startswith(pfx):
                        return True
    return False

_SHELL_META_RE = re.compile(r"[;&|><$`\n~(){}'\"*?\[\]]")
_SHELL_KEYWORD_RE = re.compile(r"^(?:if|for|while|until|case|export|cd|exec|eval|\.)(?:\s|$)")


def should_use_ssh_sudo(server: Optional[Dict[str, Any]]) -> bool:
    """Возвращает True, если удалённые SSH-команды должны запускаться через sudo -n."""
    if not server or not isinstance(server, dict):
        return False
    if server.get("sudo") is not None:
        return bool(server.get("sudo"))
    user = str(server.get("user") or "root").strip()
    return bool(user and user != "root")


def format_remote_command(
    command_args: Union[str, Sequence[str]],
    *,
    use_sudo: bool = False,
) -> str:
    """Форматирует argv или shell-команду для удалённого выполнения (с опциональной обёрткой sudo -n)."""
    if isinstance(command_args, (list, tuple)):
        if not command_args:
            return ""
        if len(command_args) == 1:
            cmd_str = str(command_args[0]).strip()
            if not cmd_str:
                return ""
            if not use_sudo or cmd_str.startswith(("sudo ", "sudo\t")):
                return cmd_str
            if _SHELL_META_RE.search(cmd_str) or _SHELL_KEYWORD_RE.match(cmd_str):
                return f"sudo -n sh -c {shlex.quote(cmd_str)}"
            return f"sudo -n {cmd_str}"

        args = [str(a) for a in command_args]
        if len(args) >= 3 and args[0] in ("sh", "bash") and args[1] == "-c":
            script = " ".join(args[2:])
            if use_sudo and not script.lstrip().startswith(("sudo ", "sudo\t")):
                return f"sudo -n {args[0]} -c {shlex.quote(script)}"
            return f"{args[0]} -c {shlex.quote(script)}"

        joined = shlex.join(args)
        if use_sudo and args[0] != "sudo":
            return f"sudo -n {joined}"
        return joined

    cmd_str = str(command_args).strip()
    if not cmd_str:
        return ""
    if not use_sudo or cmd_str.startswith(("sudo ", "sudo\t")):
        return cmd_str
    if _SHELL_META_RE.search(cmd_str) or _SHELL_KEYWORD_RE.match(cmd_str):
        return f"sudo -n sh -c {shlex.quote(cmd_str)}"
    return f"sudo -n {cmd_str}"


def format_tailer_remote_args(
    server: Optional[Dict[str, Any]],
    command_args: Sequence[str],
) -> List[str]:
    """Готовит удалённую часть argv для системного `ssh`, корректно экранируя sh -c и добавляя sudo -n."""
    if not command_args:
        return []
    use_sudo = should_use_ssh_sudo(server)
    args = [str(a) for a in command_args]
    if use_sudo or (len(args) >= 3 and args[0] in ("sh", "bash") and args[1] == "-c"):
        formatted = format_remote_command(args, use_sudo=use_sudo)
        if use_sudo:
            record_bot_sudo_command(server, formatted, ttl_sec=120.0)
        return [formatted]
    return args


def build_ssh_tailer_cmd(
    server: Dict[str, Any],
    command_args: Sequence[str],
) -> List[str]:
    """Собирает полную команду `ssh ... remote_cmd` для LogTailer."""
    return get_ssh_base_cmd(server) + format_tailer_remote_args(server, command_args)


def get_ssh_base_cmd(server):
    """Возвращает базовый массив аргументов для подключения по SSH к конкретному VPS/PVE."""
    known_hosts = settings.get_ssh_known_hosts()
    cmd = [
        "ssh",
        "-i", server['key'],
        "-o", f"StrictHostKeyChecking={'yes' if known_hosts else 'no'}",
        *(["-o", f"UserKnownHostsFile={known_hosts}"] if known_hosts else []),
        "-o", "ConnectTimeout=5",
        "-o", "ServerAliveInterval=15",
        "-o", "ServerAliveCountMax=3",
    ]
    port = server.get('port')
    if port and int(port) != 22:
        cmd.extend(["-p", str(int(port))])
    cmd.append(f"{server['user']}@{server['ip']}")
    return cmd


async def get_ssh_connection(server) -> asyncssh.SSHClientConnection:
    """Возвращает активное закэшированное асинхронное соединение asyncssh, либо создает новое."""
    ip = server['ip']
    port = int(server.get('port', 22) or 22)
    conn_key = ip if port == 22 else f"{ip}:{port}"
    async with _conn_lock:
        conn = _ssh_connections.get(conn_key)
        if conn is None or conn.is_closed():
            now = time.monotonic()
            cooldown_until = _auth_cooldown_until.get(conn_key, 0.0)
            if now < cooldown_until:
                raise asyncssh.PermissionDenied(f"SSH auth cooldown active for {ip}")
            logging.info("remote_ssh_establishing_new_asyncssh_connection", ip)
            try:
                connect_kwargs = dict(
                    username=server['user'],
                    client_keys=[server['key']],
                    known_hosts=settings.get_ssh_known_hosts(),
                    connect_timeout=10,
                    keepalive_interval=30,
                    keepalive_count_max=3,
                )
                if port != 22:
                    connect_kwargs['port'] = port
                nat_token_id = record_bot_ssh_connect(ip, port, str(server.get('user') or ''), ttl_sec=60.0)
                try:
                    conn = await asyncssh.connect(ip, **connect_kwargs)
                except Exception:
                    revoke_bot_ssh_connect(nat_token_id)
                    raise

                try:
                    sock = conn.get_extra_info('socket')
                    if sock:
                        sockname = sock.getsockname()
                        record_bot_port(sockname[1])
                except Exception:
                    pass

                _auth_cooldown_until.pop(conn_key, None)
                _ssh_connections[conn_key] = conn
                logging.info("remote_ssh_async_connection_successfully_established_and", ip)
            except asyncssh.PermissionDenied as e:
                _auth_cooldown_until[conn_key] = time.monotonic() + _AUTH_FAILURE_COOLDOWN_SEC
                logging.error("remote_ssh_connection_error", ip, e)
                raise e
            except Exception as e:
                logging.error("remote_ssh_connection_error", ip, e)
                raise e
        return conn


async def close_all_ssh_connections():
    """Закрывает все активные закэшированные SSH-соединения при завершении работы."""
    async with _conn_lock:
        for ip, conn in list(_ssh_connections.items()):
            try:
                conn.close()
            except Exception:
                pass
        _ssh_connections.clear()


async def run_remote_ssh_cmd(server, command_args, timeout: float = 30.0, use_sudo: Optional[bool] = None):
    """Выполняет команду на удаленном сервере VPS через закэшированный асинхронный туннель asyncssh."""
    ip = server['ip']
    port = int(server.get('port', 22) or 22)
    conn_key = ip if port == 22 else f"{ip}:{port}"
    effective_sudo = should_use_ssh_sudo(server) if use_sudo is None else bool(use_sudo)
    cmd_str = format_remote_command(command_args, use_sudo=effective_sudo)
    try:
        conn = await get_ssh_connection(server)
        if effective_sudo:
            record_bot_sudo_command(server, cmd_str, ttl_sec=120.0)
        result = await asyncio.wait_for(conn.run(cmd_str, check=False), timeout=timeout)
        return result.exit_status == 0, result.stdout.strip(), result.stderr.strip()
    except asyncssh.PermissionDenied as e:
        logging.warning("remote_ssh_connection_error_retrying_reconnection", ip, e)
        return False, "", str(e)
    except (asyncssh.Error, OSError, ConnectionError, asyncio.TimeoutError) as e:
        logging.warning("remote_ssh_connection_error_retrying_reconnection", ip, e)
        async with _conn_lock:
            if conn_key in _ssh_connections:
                try:
                    _ssh_connections[conn_key].close()
                except Exception:
                    pass
                del _ssh_connections[conn_key]
        try:
            conn = await get_ssh_connection(server)
            if effective_sudo:
                record_bot_sudo_command(server, cmd_str, ttl_sec=120.0)
            result = await asyncio.wait_for(conn.run(cmd_str, check=False), timeout=timeout)
            return result.exit_status == 0, result.stdout.strip(), result.stderr.strip()
        except Exception as e_retry:
            logging.error("remote_ssh_retry_failed_with_error", ip, e_retry)
            return False, "", str(e_retry)
    except Exception as e:
        logging.error("remote_ssh_critical_error_executing_command", ip, e)
        return False, "", str(e)
