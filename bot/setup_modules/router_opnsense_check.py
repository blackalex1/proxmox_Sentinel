from core.config import base_dir, settings
from core.env_utils import get_lang, print_lang, set_env_value
from modules.router.backends.opnsense_api import OPNsenseAPIClient
from modules.router.router import run_router_ssh_cmd
import os


async def verify_opnsense_router(*, update_mode_env: bool = True) -> bool:
    """Runs OPNsense REST API and SSH/filterlog diagnostics."""
    print("\n\033[0;34m==================================================\033[0m")
    print_lang(
        "\033[1;35m       ДИАГНОСТИКА И ПРОВЕРКА OPNsense РОУТЕРА\033[0m",
        "\033[1;35m       OPNsense ROUTER DIAGNOSTICS & VERIFICATION\033[0m",
    )
    print("\033[0;34m==================================================\033[0m")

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
        else:
            print_lang(f"\033[0;31m❌ Ошибка OPNsense REST API: {err_api}\033[0m", f"\033[0;31m❌ OPNsense REST API error: {err_api}\033[0m")
            all_ok = False
    else:
        print_lang(
            "\033[1;33m⚠️ OPNsense API-ключи не заданы (OPNSENSE_API_KEY / OPNSENSE_API_SECRET). Баны портов и API-список клиентов будут недоступны.\033[0m",
            "\033[1;33m⚠️ OPNsense API keys are not set (OPNSENSE_API_KEY / OPNSENSE_API_SECRET). Port bans and API client discovery will be unavailable.\033[0m",
        )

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
