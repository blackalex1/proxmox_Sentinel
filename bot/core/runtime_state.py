from collections import deque, defaultdict, OrderedDict
from contextlib import asynccontextmanager
import os
import secrets
import threading
import time
from typing import Any, Iterable, Optional, Sequence, Tuple


class GoSyncedThrottleDict(dict):
    """Словарь троттлинга с автоматическим сбросом состояния соответствующих namespace в Go-ядре при clear()."""

    def __init__(self, namespaces: tuple[str, ...], *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._namespaces = tuple(namespaces)
        self._clear_epoch = 0

    def clear(self) -> None:
        super().clear()
        self._clear_epoch += 1
        try:
            from core import sentinel_core_bridge
            for ns in self._namespaces:
                sentinel_core_bridge.reset_alert_throttle(ns)
        except Exception:
            pass


# Общие runtime-буферы и троттлинг (без зависимостей от modules/)
lxc_alert_throttle = GoSyncedThrottleDict(("pve", "router"))    # (vmid, metric) -> timestamp or (vmid, 'threat', label, dst, dpt) -> timestamp

# Rolling буфер для регистрации недавних исходящих портов самого бота (для мгновенного вайтлиста)
recent_bot_ports = deque(maxlen=1000)
_recent_bot_ports_lock = threading.Lock()
# Кратковременный fallback-реестр недавних TCP-пингов без возврата local_port из старого бинарника: (host_or_ip, port) -> monotonic_expires_at
_recent_bot_pings: dict[tuple[str, int], float] = {}
# 1-to-1 токены исходящих SSH-подключений бота (для верификации за NAT с подменой src-port)
_bot_ssh_nat_tokens: deque[tuple[int, str, int, str, float]] = deque(maxlen=500)
_bot_ssh_nat_seq = 0
_verified_nat_ssh_sessions: "OrderedDict[tuple[str, int, int, str, str], float]" = OrderedDict()
_MAX_VERIFIED_NAT_SESSIONS = 500
_SSH_OPT_VALUE_FLAGS = frozenset("BbcDEeFIiJLlmOopQRSWw")


def record_bot_port(port: int) -> None:
    """Потокобезопасно регистрирует локальный исходящий порт бота в recent_bot_ports."""
    try:
        p = int(port)
    except (TypeError, ValueError):
        return
    if p <= 0:
        return
    with _recent_bot_ports_lock:
        recent_bot_ports.append(p)


def is_recent_bot_port(port: int) -> bool:
    """Потокобезопасно проверяет наличие локального порта в recent_bot_ports."""
    try:
        p = int(port)
    except (TypeError, ValueError):
        return False
    if p <= 0:
        return False
    with _recent_bot_ports_lock:
        return p in recent_bot_ports


def record_recent_bot_ping(host: str, port: int, ttl_sec: float = 2.5) -> None:
    """Регистрирует кратковременную TCP-проверку доступности порта, если C-FFI не вернул local_port."""
    clean_host = str(host or "").strip().lower()
    try:
        p = int(port)
    except (TypeError, ValueError):
        return
    if not clean_host or p <= 0:
        return

    targets = {clean_host}
    try:
        import socket
        for info in socket.getaddrinfo(clean_host, None):
            if info and len(info) > 4 and info[4]:
                targets.add(str(info[4][0]).split("%")[0].lower())
    except OSError:
        pass

    now = time.monotonic()
    exp = now + max(0.5, float(ttl_sec))
    with _recent_bot_ports_lock:
        for k in [k for k, v in _recent_bot_pings.items() if v < now]:
            _recent_bot_pings.pop(k, None)
        for t in targets:
            _recent_bot_pings[(t, p)] = exp


def is_recent_bot_ping(dst_ip: str, port: int) -> bool:
    """Проверяет, был ли только что выполнен TCP-пинг бота на указанный IP:порт."""
    clean_ip = str(dst_ip or "").strip().split("%")[0].lower()
    try:
        p = int(port)
    except (TypeError, ValueError):
        return False
    if not clean_ip or p <= 0:
        return False
    now = time.monotonic()
    with _recent_bot_ports_lock:
        exp = _recent_bot_pings.get((clean_ip, p))
        if exp is None or exp < now:
            _recent_bot_pings.pop((clean_ip, p), None)
            return False
        return True


def parse_ssh_cmd_target(cmd: Sequence[str]) -> Tuple[str, int, str]:
    """Извлекает (host, port, user) из argv команды `ssh`."""
    if not isinstance(cmd, (list, tuple)) or not cmd:
        return "", 22, ""
    if os.path.basename(str(cmd[0]).strip()) != "ssh":
        return "", 22, ""
    host = ""
    port = 22
    user = ""
    idx = 1
    end_of_opts = False
    n = len(cmd)
    while idx < n:
        arg = str(cmd[idx])
        if not end_of_opts:
            if arg == "--":
                end_of_opts = True
                idx += 1
                continue
            if arg == "-p" and idx + 1 < n:
                try:
                    port = int(str(cmd[idx + 1]).strip()) or 22
                except (TypeError, ValueError):
                    pass
                idx += 2
                continue
            if arg.startswith("-p") and len(arg) > 2 and arg[2:].isdigit():
                try:
                    port = int(arg[2:]) or 22
                except (TypeError, ValueError):
                    pass
                idx += 1
                continue
            if arg == "-l" and idx + 1 < n:
                user = str(cmd[idx + 1]).strip()
                idx += 2
                continue
            if arg.startswith("-l") and len(arg) > 2:
                user = arg[2:].strip()
                idx += 1
                continue
            if len(arg) == 2 and arg.startswith("-") and arg[1] in _SSH_OPT_VALUE_FLAGS:
                idx += 2
                continue
            if arg.startswith("-"):
                idx += 1
                continue

        if "@" in arg:
            u_part, h_part = arg.rsplit("@", 1)
            if u_part and not user:
                user = u_part.strip()
            host = h_part.strip()
        else:
            host = arg.strip()
        break

    return host.lower(), int(port or 22), user


def _prune_bot_ssh_nat_state(now: float) -> None:
    if _bot_ssh_nat_tokens:
        kept = [tok for tok in _bot_ssh_nat_tokens if tok[4] >= now]
        if len(kept) != len(_bot_ssh_nat_tokens):
            _bot_ssh_nat_tokens.clear()
            _bot_ssh_nat_tokens.extend(kept)
    expired_sess = [k for k, exp in _verified_nat_ssh_sessions.items() if exp < now]
    for k in expired_sess:
        _verified_nat_ssh_sessions.pop(k, None)


def record_bot_ssh_connect(
    host: str,
    port: int = 22,
    user: str = "",
    ttl_sec: float = 60.0,
) -> Optional[int]:
    """Выдаёт 1-to-1 NAT-токен перед исходящим SSH-подключением бота."""
    global _bot_ssh_nat_seq
    clean_host = str(host or "").strip().lower()
    if not clean_host:
        return None
    try:
        p = int(port or 22)
    except (TypeError, ValueError):
        p = 22
    clean_user = str(user or "").strip()
    now = time.monotonic()
    exp = now + max(1.0, float(ttl_sec))
    with _recent_bot_ports_lock:
        _prune_bot_ssh_nat_state(now)
        _bot_ssh_nat_seq += 1
        token_id = _bot_ssh_nat_seq
        _bot_ssh_nat_tokens.append((token_id, clean_host, p, clean_user, exp))
        return token_id


def revoke_bot_ssh_connect(token_id: Optional[int]) -> None:
    """Отзывает неиспользованный NAT-токен, если TCP/SSH-подключение не состоялось."""
    if token_id is None:
        return
    with _recent_bot_ports_lock:
        if not _bot_ssh_nat_tokens:
            return
        kept = [tok for tok in _bot_ssh_nat_tokens if tok[0] != token_id]
        if len(kept) != len(_bot_ssh_nat_tokens):
            _bot_ssh_nat_tokens.clear()
            _bot_ssh_nat_tokens.extend(kept)


def consume_bot_ssh_nat_token(host: str, port: int = 22, user: str = "") -> bool:
    """Списывает ровно один ожидающий NAT-токен бота для (host, port, user)."""
    clean_host = str(host or "").strip().lower()
    if not clean_host:
        return False
    try:
        p = int(port or 22)
    except (TypeError, ValueError):
        p = 22
    clean_user = str(user or "").strip()
    now = time.monotonic()
    with _recent_bot_ports_lock:
        _prune_bot_ssh_nat_state(now)
        for idx, tok in enumerate(_bot_ssh_nat_tokens):
            _, tok_host, tok_port, tok_user, _ = tok
            if tok_host != clean_host:
                continue
            if p > 0 and tok_port > 0 and tok_port != p:
                continue
            if clean_user and tok_user and tok_user != clean_user:
                continue
            items = list(_bot_ssh_nat_tokens)
            items.pop(idx)
            _bot_ssh_nat_tokens.clear()
            _bot_ssh_nat_tokens.extend(items)
            return True
        return False


def record_verified_nat_ssh_session(
    server_ip: str,
    pid: Any,
    port: int,
    user: str,
    fingerprint: str = "",
    ttl_sec: float = 300.0,
) -> None:
    """Запоминает подтверждённую SSH-сессию бота за NAT для защиты от повторов (--since)."""
    clean_ip = str(server_ip or "").strip().lower()
    try:
        pid_int = int(pid or 0)
    except (TypeError, ValueError):
        pid_int = 0
    try:
        port_int = int(port or 0)
    except (TypeError, ValueError):
        port_int = 0
    if not clean_ip or (pid_int <= 0 and port_int <= 0):
        return
    key = (clean_ip, pid_int, port_int, str(user or "").strip(), str(fingerprint or "").strip())
    now = time.monotonic()
    exp = now + max(1.0, float(ttl_sec))
    with _recent_bot_ports_lock:
        _prune_bot_ssh_nat_state(now)
        _verified_nat_ssh_sessions[key] = exp
        _verified_nat_ssh_sessions.move_to_end(key)
        while len(_verified_nat_ssh_sessions) > _MAX_VERIFIED_NAT_SESSIONS:
            _verified_nat_ssh_sessions.popitem(last=False)


def is_verified_nat_ssh_session(
    server_ip: str,
    pid: Any,
    port: int,
    user: str,
    fingerprint: str = "",
) -> bool:
    """Возвращает True, если данная SSH-сессия уже была подтверждена как подключение бота."""
    clean_ip = str(server_ip or "").strip().lower()
    try:
        pid_int = int(pid or 0)
    except (TypeError, ValueError):
        pid_int = 0
    try:
        port_int = int(port or 0)
    except (TypeError, ValueError):
        port_int = 0
    if not clean_ip or (pid_int <= 0 and port_int <= 0):
        return False
    key = (clean_ip, pid_int, port_int, str(user or "").strip(), str(fingerprint or "").strip())
    now = time.monotonic()
    with _recent_bot_ports_lock:
        _prune_bot_ssh_nat_state(now)
        exp = _verified_nat_ssh_sessions.get(key)
        return bool(exp is not None and exp >= now)


def clear_bot_ssh_nat_state() -> None:
    """Очищает реестры NAT-токенов и подтверждённых NAT-сессий (для тестов)."""
    with _recent_bot_ports_lock:
        _bot_ssh_nat_tokens.clear()
        _verified_nat_ssh_sessions.clear()

# Реестр активных проверок прокси: (host, port) -> count
active_proxy_checks = defaultdict(int)

# Временный набор IP-адресов, на которых сейчас активно выполняется ansible-playbook
active_ansible_targets = set()
_active_ansible_runs: dict[str, int] = defaultdict(int)
_recent_ansible_targets: dict[str, float] = {}
_active_ansible_run_count = 0
_last_ansible_finish_ts = 0.0
_DEFAULT_ANSIBLE_GRACE_SEC = 45.0

# Уникальный per-process токен для идентификации дочерних процессов бота (включая daemonized SSH/ControlPersist)
_BOT_CHILD_ENV_VAR = "SENTINEL_BOT_CHILD_TOKEN"
_BOT_CHILD_TOKEN = secrets.token_hex(24)


def get_bot_subprocess_env(base_env: Optional[dict[str, str]] = None) -> dict[str, str]:
    """Возвращает окружение для дочерних процессов бота с токеном самозащиты IPS."""
    env = dict(os.environ if base_env is None else base_env)
    env[_BOT_CHILD_ENV_VAR] = _BOT_CHILD_TOKEN
    return env


def process_has_bot_token(pid: int) -> bool:
    """Проверяет наличие per-process токена бота в /proc/<pid>/environ (без исключений)."""
    try:
        pid_int = int(pid)
        if pid_int <= 0:
            return False
        env_path = f"/proc/{pid_int}/environ"
        if not os.path.exists(env_path):
            return False
        needle = f"{_BOT_CHILD_ENV_VAR}={_BOT_CHILD_TOKEN}".encode("utf-8")
        with open(env_path, "rb") as f:
            raw = f.read(65536)
        if not isinstance(raw, (bytes, bytearray)):
            return False
        return needle in raw.split(b"\x00")
    except Exception:
        return False


def _prune_recent_ansible_targets(now: float) -> None:
    expired = [ip for ip, exp in _recent_ansible_targets.items() if exp < now]
    for ip in expired:
        _recent_ansible_targets.pop(ip, None)


def begin_ansible_run(target_ips: Iterable[str]) -> list[str]:
    """Регистрирует активный запуск Ansible по набору целевых IP (с подсчётом ссылок)."""
    global _active_ansible_run_count
    cleaned = [str(ip).strip() for ip in (target_ips or ()) if str(ip).strip()]
    with _recent_bot_ports_lock:
        _active_ansible_run_count += 1
        for ip in cleaned:
            _active_ansible_runs[ip] += 1
            active_ansible_targets.add(ip)
    return cleaned


def end_ansible_run(target_ips: Iterable[str], grace_sec: float = _DEFAULT_ANSIBLE_GRACE_SEC) -> None:
    """Завершает запуск Ansible и сохраняет короткое grace-окно для асинхронных логов IPS/SSH."""
    global _active_ansible_run_count, _last_ansible_finish_ts
    cleaned = [str(ip).strip() for ip in (target_ips or ()) if str(ip).strip()]
    now = time.monotonic()
    expires_at = now + max(0.0, float(grace_sec))
    with _recent_bot_ports_lock:
        if _active_ansible_run_count > 0:
            _active_ansible_run_count -= 1
        if grace_sec > 0:
            _last_ansible_finish_ts = max(_last_ansible_finish_ts, expires_at)
        for ip in cleaned:
            if _active_ansible_runs.get(ip, 0) > 1:
                _active_ansible_runs[ip] -= 1
            else:
                _active_ansible_runs.pop(ip, None)
                active_ansible_targets.discard(ip)
                if grace_sec > 0:
                    prev = _recent_ansible_targets.get(ip, 0.0)
                    if expires_at > prev:
                        _recent_ansible_targets[ip] = expires_at
        _prune_recent_ansible_targets(now)


def is_ansible_target_active(ip: Optional[str]) -> bool:
    """Возвращает True, если IP является целью активного или недавно завершённого запуска Ansible."""
    clean = str(ip or "").strip()
    if not clean:
        return False
    now = time.monotonic()
    with _recent_bot_ports_lock:
        if clean in active_ansible_targets or _active_ansible_runs.get(clean, 0) > 0:
            return True
        _prune_recent_ansible_targets(now)
        exp = _recent_ansible_targets.get(clean)
        return bool(exp is not None and exp >= now)


def has_active_or_recent_ansible_run() -> bool:
    """Возвращает True, если сейчас выполняется Ansible или не истекло grace-окно."""
    now = time.monotonic()
    with _recent_bot_ports_lock:
        _prune_recent_ansible_targets(now)
        return bool(
            _active_ansible_run_count > 0
            or active_ansible_targets
            or _active_ansible_runs
            or _recent_ansible_targets
            or _last_ansible_finish_ts >= now
        )


def clear_ansible_runtime_state() -> None:
    """Очищает состояние активных и недавних запусков Ansible (для тестов)."""
    global _active_ansible_run_count, _last_ansible_finish_ts
    with _recent_bot_ports_lock:
        active_ansible_targets.clear()
        _active_ansible_runs.clear()
        _recent_ansible_targets.clear()
        _active_ansible_run_count = 0
        _last_ansible_finish_ts = 0.0

# Состояния интерактивных карточек перезагрузки Ansible: (chat_id, message_id) -> session dict
ansible_reboot_sessions: OrderedDict = OrderedDict()
MAX_ANSIBLE_REBOOT_SESSIONS = 100


def register_ansible_reboot_session(chat_id: int, message_id: int, session_data: dict) -> None:
    """Сохраняет состояние интерактивной таблицы перезагрузки с ограничением размера кэша."""
    key = (int(chat_id), int(message_id))
    ansible_reboot_sessions[key] = session_data
    ansible_reboot_sessions.move_to_end(key)
    while len(ansible_reboot_sessions) > MAX_ANSIBLE_REBOOT_SESSIONS:
        ansible_reboot_sessions.popitem(last=False)


def get_ansible_reboot_session(chat_id: int, message_id: int) -> dict | None:
    """Возвращает состояние интерактивной таблицы перезагрузки по (chat_id, message_id)."""
    key = (int(chat_id), int(message_id))
    session = ansible_reboot_sessions.get(key)
    if session is not None:
        ansible_reboot_sessions.move_to_end(key)
    return session

# Флаг и таймстемп активного окна подбора/тестирования прокси ботом
is_proxy_selection_active = False
proxy_selection_active_until = 0.0


def is_proxy_selection_in_progress() -> bool:
    """Возвращает True, если бот прямо сейчас выполняет процедуру подбора/проверки прокси."""
    return is_proxy_selection_active or time.time() < proxy_selection_active_until


@asynccontextmanager
async def proxy_selection_scope(duration: float = 60.0):
    """Устанавливает временное окно игнорирования сетевых проверок на время подбора прокси."""
    global is_proxy_selection_active, proxy_selection_active_until
    is_proxy_selection_active = True
    proxy_selection_active_until = time.time() + duration
    try:
        yield
    finally:
        is_proxy_selection_active = False
        proxy_selection_active_until = 0.0
