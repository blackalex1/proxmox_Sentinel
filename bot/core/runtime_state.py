from collections import deque, defaultdict, OrderedDict
from contextlib import asynccontextmanager
import threading
import time


class GoSyncedThrottleDict(dict):
    """Словарь троттлинга с автоматическим сбросом состояния соответствующих namespace в Go-ядре при clear()."""

    def __init__(self, namespaces: tuple[str, ...], *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._namespaces = tuple(namespaces)

    def clear(self) -> None:
        super().clear()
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

# Реестр активных проверок прокси: (host, port) -> count
active_proxy_checks = defaultdict(int)

# Временный набор IP-адресов, на которых сейчас активно выполняется ansible-playbook
active_ansible_targets = set()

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
