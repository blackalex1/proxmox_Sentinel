import inspect
import importlib
import re
import pytest

import core.messages  # noqa: F401
from core.messages.i18n import _NAMESPACE_TO_BUNDLE, _get_locale_dict, translator

NAMESPACES = [
    "ansible",
    "nodes",
    "proxmox",
    "resources",
    "auth",
    "ban_center",
    "threats",
    "traffic",
    "history",
    "keyboards",
    "proxy",
    "router",
    "whitelist",
    "logs",
    "spectre",
]

MESSAGE_SUBMODULES = [
    "ansible",
    "auth",
    "ban_center",
    "history",
    "keyboards",
    "nodes",
    "proxmox",
    "proxy",
    "resources",
    "router",
    "spectre",
    "threats",
    "traffic",
    "whitelist",
]


@pytest.fixture(autouse=True)
def restore_translator_lang():
    orig_lang = translator.get_lang()
    yield
    translator.set_lang(orig_lang)
    translator.clear_cache()


def test_locales_keys_parity():
    """Проверяет, что списки ключей перевода полностью совпадают для RU и EN локалей во всех пространствах имен."""
    assert set(NAMESPACES) == set(_NAMESPACE_TO_BUNDLE.keys())
    for ns in NAMESPACES:
        ru_keys = set(_get_locale_dict("ru", ns).keys())
        en_keys = set(_get_locale_dict("en", ns).keys())

        missing_in_en = ru_keys - en_keys
        missing_in_ru = en_keys - ru_keys

        assert not missing_in_en, f"В английской локале '{ns}' отсутствуют ключи: {missing_in_en}"
        assert not missing_in_ru, f"В русской локале '{ns}' отсутствуют ключи: {missing_in_ru}"


def _sample_key_without_placeholders(namespace: str, lang: str) -> str:
    """Возвращает валидный ключ локали без обязательных плейсхолдеров форматирования."""
    bundle = _get_locale_dict(lang, namespace)
    for key, value in bundle.items():
        if isinstance(value, str) and "{" not in value:
            return key
    return next(iter(bundle.keys()))


def get_dummy_args(func, submod_name: str, lang: str):
    """Генерирует подходящие фейковые аргументы для вызова функций на основе имен параметров."""
    sig = inspect.signature(func)
    args = []
    for name, param in sig.parameters.items():
        if param.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue
        if param.default is not inspect.Parameter.empty:
            continue

        name_lower = name.lower()
        if name_lower == "key":
            val = _sample_key_without_placeholders(submod_name, lang)
        elif name_lower == "error_key":
            val = "error_vm_load"
        elif any(x in name_lower for x in ("ip", "client_ip", "server_ip", "dst_ip", "src", "dst", "real_client_ip", "primary_proxy", "new_proxy")) and name_lower != "ip_rows":
            val = "127.0.0.1"
        elif name_lower in ("returncode", "page", "total_pages", "total_sessions", "offset", "user_id", "chat_id", "dropped_count", "idx", "total_count"):
            val = 1
        elif any(x in name_lower for x in ("port", "dpt", "spt", "dst_port", "src_port", "vmid", "killed_pid")):
            val = 80
        elif any(x in name_lower for x in ("cpu", "ram", "disk", "mem", "maxmem", "maxdisk", "limit", "pct", "curr", "tot", "latency", "bytes", "download", "upload", "uptime")):
            val = 50.0
        elif name_lower == "history_list":
            val = [{"ip": "1.1.1.1", "timestamp": 1600000000, "duration": "10s"}]
        elif name_lower == "history":
            val = [{
                "time": "12:00:00",
                "user": "root",
                "msg": "ok",
                "ip": "1.1.1.1",
                "type": "SUCCESS",
                "direction": "IN",
                "label": "SSH",
                "proto": "TCP",
                "src": "1.1.1.1",
                "dst": "2.2.2.2",
                "spt": "1234",
                "dpt": "22",
            }]
        elif name_lower == "ip_rows":
            val = [{"ip": "1.1.1.1", "cnt": 3}]
        elif name_lower == "page_sessions":
            val = [{
                "ip": "1.1.1.1",
                "connect_time": "2026-01-01 12:00:00",
                "disconnect_time": None,
                "duration": "10s",
                "is_new_ip": False,
                "download_bytes": 1024,
                "upload_bytes": 2048,
            }]
        elif name_lower in ("timeline_lines", "block_details_list", "reboot_hosts"):
            val = ["line1", "line2"]
        elif name_lower == "host_results":
            class MockHostClient:
                host = "10.0.0.1:8006"
                display_name = "pve1"
            val = [(MockHostClient(), True)]
        elif name_lower == "lxc_results":
            val = [({"host_label": "pve1", "host_id": "pve1", "vmid": 101, "name": "test"}, True)]
        elif name_lower == "vps_results":
            val = [({"label": "VPS-1", "ip": "198.51.100.1"}, True)]
        elif name_lower == "multi_pve":
            val = True
        elif name_lower == "status_data":
            val = {"cpuinfo": {"cpus": 4}, "cpu": 0.25, "memory": {"used": 1024**3, "total": 4 * 1024**3}, "uptime": 3600, "pveversion": "8.2", "status": "running", "mem": 1024**3, "maxmem": 2 * 1024**3, "name": "vm-test"}
        elif name_lower == "logs":
            val = [{"timestamp": 1700000000, "username": "admin", "action": "login", "target": "1.1.1.1", "details": "ok"}]
        elif name_lower == "item":
            val = {
                "inbound": {"remark": "test", "port": 443, "protocol": "vless"},
                "client": {"email": "user@test.com", "up": 1024, "down": 2048, "total": 1024**3, "enable": 1, "expiry_time": 0},
                "links": ["vless://test"],
                "panel_name": "Panel1",
            }
        elif name_lower == "client_info":
            val = {"up": 1024, "down": 2048, "total": 1024**3, "enable": 1, "expiry_time": 0}
        elif name_lower == "trusted_items":
            val = [("[pve] ", 102, "panel")]
        elif name_lower == "wl":
            val = {"ip_ports": ["1.1.1.1:80"], "processes": ["nginx"]}
        elif name_lower == "kind":
            val = "success" if submod_name == "spectre" else "host"
        elif name_lower == "results":
            class MockPanel:
                name = "MockPanel"
            val = [(MockPanel(), True, {"success": True, "users": [{"email": "user@test.com", "total": 1024**3}]})]
        elif name_lower == "incidents":
            val = [{"timestamp": "12:00:00", "ip": "1.1.1.1", "tunnel_name": "xray", "attacker_email": "user@test.com", "reaction_time": "0.01s"}]
        elif name_lower == "port_bans":
            val = [{"port": 80, "protocol": "tcp", "reason": "test"}]
        elif name_lower == "full_ban":
            val = {"reason": "test", "created_at": 1600000000}
        elif name_lower == "active_bans":
            val = [{"dst_ip": "1.1.1.1", "label": "node1", "reason": "test", "remaining": "10m"}]
        elif name_lower == "banned_keys":
            val = [{"username": "root", "fingerprint": "xyzxyzxyz", "target": "node1", "banned_at": "now"}]
        elif name_lower == "whitelists":
            val = {"node1": {"ip_ports": ["1.1.1.1"], "processes": ["nginx"]}}
        elif name_lower == "node_label_func":
            val = lambda x: f"Label-{x}"
        elif name_lower == "services":
            val = {"resource_monitor": True, "auth_watcher": True, "ips_engine": True, "remote_monitor": True}
        else:
            val = f"mock_{name}"

        args.append(val)

    return args


@pytest.mark.parametrize("lang", ["ru", "en"])
def test_all_messages_functions_can_be_translated(lang):
    """Динамически вызывает все экспортируемые функции формирования сообщений и проверяет результат."""
    translator.set_lang(lang)
    translator.clear_cache()

    for submod_name in MESSAGE_SUBMODULES:
        submod = importlib.import_module(f"core.messages.{submod_name}")
        for func_name, func in inspect.getmembers(submod, inspect.isfunction):
            if func.__module__ != submod.__name__ or not func_name.startswith("get_"):
                continue

            if func_name == "get_reply_button_triggers":
                result = func("btn_status")
                assert isinstance(result, set) and len(result) >= 2
                continue
            if func_name == "get_spectre_all_locale_values":
                result = func("unbanning_tunnel_hint")
                assert isinstance(result, set) and len(result) >= 2
                continue

            args = get_dummy_args(func, submod_name, lang)
            try:
                result = func(*args)
            except Exception as e:
                pytest.fail(f"Функция {submod_name}.{func_name} бросила исключение при вызове с фейковыми аргументами: {e}")

            assert isinstance(result, str), f"Функция {submod_name}.{func_name} вернула {type(result)} вместо строки"
            assert len(result) > 0, f"Функция {submod_name}.{func_name} вернула пустую строку"

            for ns in NAMESPACES:
                assert not re.search(rf"\b{re.escape(ns)}:[a-zA-Z0-9_]+", result), (
                    f"Найден непереведенный ключ '{ns}:...' в результате функции {submod_name}.{func_name} на языке '{lang}':\n{result}"
                )

            unresolved_placeholders = re.findall(r'(?<!\{)\{([a-zA-Z_][a-zA-Z0-9_]*)\}(?!\})', result)
            unresolved_placeholders = [p for p in unresolved_placeholders if p not in ('background-color', 'border-collapse', 'width', 'padding', 'text-align', 'color')]
            assert not unresolved_placeholders, f"Найдены нераскрытые плейсхолдеры {unresolved_placeholders} в результате функции {submod_name}.{func_name} на языке '{lang}'"
