import errno
import inspect
import os
import socket

from core.config import base_dir, resolve_config_path, settings
from core.env_utils import get_lang, print_lang, set_env_value
from modules.router.backends.opnsense_api import OPNsenseAPIClient
from modules.router.router import run_router_ssh_cmd


def _has_opnsense_ssh_config() -> bool:
    if not (settings.router_ssh_host and settings.router_ssh_user):
        return False
    pw = (settings.router_ssh_password or "").strip()
    if pw and pw != "your_router_password":
        return True
    key = (settings.router_ssh_key or "").strip()
    return bool(key and os.path.isfile(resolve_config_path(key)))


def _check_udp_syslog_bind(bind_host: str, bind_port: int) -> bool:
    family = socket.AF_INET6 if ":" in bind_host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_DGRAM)
    try:
        sock.bind((bind_host, bind_port))
        print_lang(
            f"\033[0;32m✓ UDP-порт {bind_port} ({bind_host}) готов к приёму Remote Syslog.\033[0m",
            f"\033[0;32m✓ UDP port {bind_port} ({bind_host}) is ready to receive Remote Syslog.\033[0m",
        )
        return True
    except OSError as e:
        if e.errno == errno.EADDRINUSE:
            print_lang(
                f"\033[1;33m⚠️ UDP-порт {bind_port} ({bind_host}) уже занят (вероятно, бот уже запущен).\033[0m",
                f"\033[1;33m⚠️ UDP port {bind_port} ({bind_host}) is already in use (likely by the running bot).\033[0m",
            )
            return True
        print_lang(
            f"\033[0;31m❌ Не удалось занять UDP-порт {bind_port} ({bind_host}): {e}\033[0m",
            f"\033[0;31m❌ Failed to bind UDP port {bind_port} ({bind_host}): {e}\033[0m",
        )
        return False
    finally:
        sock.close()


async def verify_opnsense_router(*, update_mode_env: bool = True) -> bool:
    """Runs OPNsense REST API and syslog_udp or SSH/filterlog diagnostics."""
    print("\n\033[0;34m==================================================\033[0m")
    print_lang(
        "\033[1;35m       ДИАГНОСТИКА И ПРОВЕРКА OPNsense РОУТЕРА\033[0m",
        "\033[1;35m       OPNsense ROUTER DIAGNOSTICS & VERIFICATION\033[0m",
    )
    print("\033[0;34m==================================================\033[0m")

    configured_mode = (getattr(settings, "router_monitor_mode", "") or "").strip().lower()
    use_syslog_udp = configured_mode == "syslog_udp" or (
        configured_mode not in ("filterlog", "pflog") and not _has_opnsense_ssh_config()
    )

    all_ok = True
    api = OPNsenseAPIClient()
    if api.is_configured:
        print_lang(f"Проверка OPNsense REST API ({api.base_url})...", f"Checking OPNsense REST API ({api.base_url})...")
        ok_api, _, err_api = await api.list_aliases()
        if ok_api:
            print_lang("\033[0;32m✓ Подключение к OPNsense REST API успешно!\033[0m", "\033[0;32m✓ OPNsense REST API connection successful!\033[0m")
            alias_name = settings.opnsense_ban_alias or "sentinel_blocked_ips"
            ok_ensure, ensure_err = await api.ensure_ban_alias_and_rule(
                alias_name, interface=settings.opnsense_lan_interface or "lan"
            )
            if ok_ensure:
                print_lang(
                    f"\033[0;32m✓ Alias '{alias_name}' и правило блокировки проверены.\033[0m",
                    f"\033[0;32m✓ Alias '{alias_name}' and block rule verified.\033[0m",
                )
            else:
                print_lang(
                    f"\033[1;33m⚠️ Не удалось проверить/создать alias '{alias_name}': {ensure_err}\033[0m",
                    f"\033[1;33m⚠️ Could not verify/create alias '{alias_name}': {ensure_err}\033[0m",
                )
            get_iface_map = getattr(api, "get_filter_interface_map", None)
            if inspect.iscoroutinefunction(get_iface_map):
                ok_map, iface_map, _ = await get_iface_map(force_refresh=True)
                if ok_map and iface_map:
                    pairs = ", ".join(f"{k}={v}" for k, v in iface_map.items())
                    print_lang(
                        f"\033[0;36mℹ Интерфейсы Filter API: {pairs}\033[0m",
                        f"\033[0;36mℹ Filter API interfaces: {pairs}\033[0m",
                    )
        else:
            print_lang(f"\033[0;31m❌ Ошибка OPNsense REST API: {err_api}\033[0m", f"\033[0;31m❌ OPNsense REST API error: {err_api}\033[0m")
            all_ok = False
    else:
        if use_syslog_udp:
            print_lang(
                "\033[0;31m❌ В режиме syslog_udp (без SSH) задайте OPNSENSE_API_KEY и OPNSENSE_API_SECRET.\033[0m",
                "\033[0;31m❌ In syslog_udp (SSH-free) mode, OPNSENSE_API_KEY and OPNSENSE_API_SECRET are required.\033[0m",
            )
            all_ok = False
        else:
            print_lang(
                "\033[1;33m⚠️ OPNsense API-ключи не заданы (OPNSENSE_API_KEY / OPNSENSE_API_SECRET). Баны портов и API-список клиентов будут недоступны.\033[0m",
                "\033[1;33m⚠️ OPNsense API keys are not set (OPNSENSE_API_KEY / OPNSENSE_API_SECRET). Port bans and API client discovery will be unavailable.\033[0m",
            )

    if use_syslog_udp:
        bind_host = getattr(settings, "opnsense_syslog_host", "0.0.0.0") or "0.0.0.0"
        bind_port = int(getattr(settings, "opnsense_syslog_port", 5514))
        allowed = ", ".join(settings.get_opnsense_syslog_allowed_ips()) or "none"
        print_lang(
            f"\nРежим: Remote Syslog UDP (без SSH). Проверка сокета {bind_host}:{bind_port}...",
            f"\nMode: Remote Syslog UDP (no SSH). Checking socket {bind_host}:{bind_port}...",
        )
        if not _check_udp_syslog_bind(bind_host, bind_port):
            all_ok = False
        print_lang(
            f"   Разрешённые источники syslog: {allowed}",
            f"   Allowed syslog sources: {allowed}",
        )
        print_lang(
            f"   Настройте в OPNsense (System -> Settings -> Logging / targets): UDP(4), Host=<IP контроллера>, Port={bind_port}, Applications=filterlog.",
            f"   Configure OPNsense (System -> Settings -> Logging / targets): UDP(4), Host=<Controller IP>, Port={bind_port}, Applications=filterlog.",
        )
        if update_mode_env and all_ok:
            env_path = os.path.abspath(os.path.join(base_dir, "config", ".env"))
            if os.path.exists(env_path):
                set_env_value(env_path, "ROUTER_MONITOR_MODE", "syslog_udp")
                print_lang("   \033[0;32m✓ Записано в .env: ROUTER_MONITOR_MODE=syslog_udp\033[0m", "   \033[0;32m✓ Saved to .env: ROUTER_MONITOR_MODE=syslog_udp\033[0m")
        print("\033[0;34m==================================================\033[0m\n")
        return all_ok

    print_lang(
        f"\nПроверка SSH-подключения к OPNsense ({settings.router_ssh_user}@{settings.router_ssh_host}:{settings.router_ssh_port})...",
        f"\nChecking SSH connection to OPNsense ({settings.router_ssh_user}@{settings.router_ssh_host}:{settings.router_ssh_port})...",
    )
    ok_ssh, _, err_ssh = await run_router_ssh_cmd("echo 'Aegis OPNsense Test'")
    if not ok_ssh:
        print_lang(f"\033[0;31m❌ Ошибка SSH: {err_ssh}\033[0m", f"\033[0;31m❌ SSH error: {err_ssh}\033[0m")
        return False

    print_lang("\033[0;32m✓ SSH-подключение установлено!\033[0m", "\033[0;32m✓ SSH connection established!\033[0m")

    ok_log, _, err_log = await run_router_ssh_cmd("test -r /var/log/filter/latest.log && tail -n 1 /var/log/filter/latest.log >/dev/null")
    if ok_log:
        print_lang(
            "\033[0;32m✓ Файл /var/log/filter/latest.log доступен для чтения (filterlog).\033[0m",
            "\033[0;32m✓ /var/log/filter/latest.log is readable (filterlog).\033[0m",
        )
    else:
        print_lang(
            f"\033[0;31m❌ /var/log/filter/latest.log недоступен ({err_log}). Проверьте права пользователя и логирование правил в OPNsense.\033[0m",
            f"\033[0;31m❌ /var/log/filter/latest.log is not readable ({err_log}). Check user permissions and rule logging in OPNsense.\033[0m",
        )
        all_ok = False

    ok_pfctl, _, _ = await run_router_ssh_cmd("which pfctl >/dev/null 2>&1")
    status_ok = "\033[0;32mДОСТУПЕН\033[0m" if get_lang() == "ru" else "\033[0;32mAVAILABLE\033[0m"
    status_miss = "\033[1;33mНЕДОСТУПЕН\033[0m" if get_lang() == "ru" else "\033[1;33mUNAVAILABLE\033[0m"
    print(f" - pfctl : {status_ok if ok_pfctl else status_miss}")

    if update_mode_env:
        env_path = os.path.abspath(os.path.join(base_dir, "config", ".env"))
        if os.path.exists(env_path):
            set_env_value(env_path, "ROUTER_MONITOR_MODE", "filterlog")
            print_lang("   \033[0;32m✓ Записано в .env: ROUTER_MONITOR_MODE=filterlog\033[0m", "   \033[0;32m✓ Saved to .env: ROUTER_MONITOR_MODE=filterlog\033[0m")

    print("\033[0;34m==================================================\033[0m\n")
    return all_ok
