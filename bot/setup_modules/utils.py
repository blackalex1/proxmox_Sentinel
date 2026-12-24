import os
import sys
import asyncio

# Colors for output
RED = '\033[0;31m'
GREEN = '\033[0;32m'
YELLOW = '\033[1;33m'
BLUE = '\033[0;34m'
CYAN = '\033[0;36m'
NC = '\033[0m' # No Color

from core.env_utils import ensure_utf8_env, get_lang, echo_lang, print_lang, modify_env_list_value


def print_header(text):
    print(f"\n{BLUE}=== {text} ==={NC}")

def print_success(text):
    print(f"{GREEN}✓ {text}{NC}")

def print_warning(text):
    print(f"{YELLOW}⚠️ {text}{NC}")

def print_error(text):
    print(f"{RED}❌ {text}{NC}")

def print_info(text):
    print(f"{CYAN}i {text}{NC}")

def modify_env_value(env_path, key, value, remove=False):
    if not os.path.exists(env_path):
        print_error(echo_lang(f"Файл конфигурации не найден по пути: {env_path}", f"Configuration file not found at path: {env_path}"))
        return False

    try:
        ok, action = modify_env_list_value(env_path, key, value, remove=remove)
        if not ok:
            return False
        action_messages = {
            "removed_item": echo_lang(f"Удаляем {value} из {key} в .env", f"Removing {value} from {key} in .env"),
            "cleared": echo_lang(f"Очищаем {key} в .env", f"Clearing {key} in .env"),
            "added_item": echo_lang(f"Добавляем {value} в {key} в .env", f"Adding {value} to {key} in .env"),
            "updated": echo_lang(f"Устанавливаем {key}={value} в .env", f"Setting {key}={value} in .env"),
            "appended": echo_lang(f"Добавляем {key}={value} в конец .env", f"Adding {key}={value} to the end of .env"),
        }
        msg = action_messages.get(action)
        if msg:
            print_info(msg)
        return True
    except Exception as e:
        print_error(echo_lang(f"Ошибка при изменении .env ({key}): {e}", f"Error modifying .env ({key}): {e}"))
        return False

async def restart_bot_service():
    print_info(echo_lang("Перезапуск службы proxmox-lxc-bot.service для применения изменений...", "Restarting proxmox-lxc-bot.service to apply changes..."))
    try:
        from core.sys_utils import run_local_cmd
        await run_local_cmd(["systemctl", "restart", "proxmox-lxc-bot.service"], timeout=None)
        # Дополнительная пауза на запуск и инициализацию
        await asyncio.sleep(3)
        print_success(echo_lang("Служба бота перезапущена.", "Bot service restarted successfully."))
        return True
    except Exception as e:
        print_error(echo_lang(f"Не удалось перезапустить службу бота: {e}", f"Failed to restart bot service: {e}"))
        return False
