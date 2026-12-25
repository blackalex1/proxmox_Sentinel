import sys
import os
import logging
from core.config import settings, env_path
from core.env_utils import echo_lang, print_lang, read_env_file, set_env_value
from core.messages.i18n import _


def prompt_variable(key, description, default=""):
    # Read current value from env_path if exists
    current_val = read_env_file(env_path).get(key, "") or default

    prompt_msg = f"\n👉 {description}"
    if current_val:
        print(f"{prompt_msg}\n   " + echo_lang(
            f"[Текущее значение / По умолчанию: {current_val}]",
            f"[Current Value / Default: {current_val}]",
        ))
    else:
        print(prompt_msg)

    try:
        user_input = input(echo_lang(
            "   Введите значение (нажмите Enter для сохранения текущего): ",
            "   Enter value (press Enter to keep current): ",
        )).strip()
    except (KeyboardInterrupt, EOFError):
        user_input = ""

    if not user_input:
        user_input = current_val

    set_env_value(env_path, key, user_input, create_if_missing=True)
    print_lang(f"   ✓ Сохранено: {key}={user_input}", f"   ✓ Saved: {key}={user_input}")
    return user_input

def verify_env_configuration():
    """
    Проверяет настройки из файла .env и выводит в лог предупреждения
    о недостающих параметрах. Если запущен в интерактивном режиме (tty),
    предлагает пользователю дозаполнить отсутствующие параметры.
    """
    while True:
        missing = []
        
        # 1. BOT_TOKEN
        bot_token_placeholder = "ваш_токен_телеграм_бота"
        is_token_missing = (not settings.bot_token or 
                            settings.bot_token == bot_token_placeholder or 
                            settings.bot_token == "your_telegram_bot_token")
        if is_token_missing:
            missing.append(_("logs", "env_verifier_bot_token"))
            
        # 2. Администраторы для получения алертов
        if not settings.has_admins():
            missing.append(_("logs", "env_verifier_admin_ids"))
            
        # 3. Мониторинг Proxmox (одиночный хост или PROXMOX_HOSTS_JSON)
        proxmox_fields = [settings.proxmox_host, settings.proxmox_user, settings.proxmox_token_id, settings.proxmox_token_secret]
        has_all_proxmox = all(proxmox_fields) or any(
            all([h.get("host"), h.get("user"), h.get("token_id"), h.get("token_secret")])
            for h in settings.get_proxmox_hosts()
        )
        if not has_all_proxmox:
            missing.append(_("logs", "env_verifier_proxmox"))
            
        # 4. Ansible Playbooks
        if not settings.ansible_playbooks_dir:
            missing.append(_("logs", "env_verifier_ansible"))
            
        # 5. Блокировки на роутере
        is_router_missing_details = False
        is_opnsense_missing_api = False
        is_opnsense_missing_host = False
        router_type = (settings.router_type or "").strip().lower()
        router_mode = (getattr(settings, "router_monitor_mode", "") or "").strip().lower()
        is_opnsense_syslog_udp = router_type == "opnsense" and router_mode == "syslog_udp"
        if settings.router_monitor_enable:
            if not is_opnsense_syslog_udp and not all([settings.router_ssh_host, settings.router_ssh_user]):
                is_router_missing_details = True
                missing.append(_("logs", "env_verifier_router_ssh"))
            if router_type == "opnsense":
                if not settings.get_opnsense_api_base_url():
                    is_opnsense_missing_host = True
                    missing.append(_("logs", "env_verifier_opnsense_url"))
                if not (settings.opnsense_api_key and settings.opnsense_api_secret):
                    is_opnsense_missing_api = True
                    missing.append(_("logs", "env_verifier_opnsense_api"))
        else:
            missing.append(_("logs", "env_verifier_router_enable"))
            
        # 6. Мониторинг удаленных серверов (VPS)
        is_vps_missing_details = False
        if settings.remote_monitor_enable:
            if not all([settings.remote_server_ip, settings.remote_server_user]):
                is_vps_missing_details = True
                missing.append(_("logs", "env_verifier_remote_ssh"))
        else:
            missing.append(_("logs", "env_verifier_remote_enable"))
            
        # 7. Язык бота (BOT_LANGUAGE)
        is_lang_missing = False
        if 'bot_language' not in settings.model_fields_set:
            is_lang_missing = True
            missing.append(_("logs", "env_verifier_bot_language"))
            
        if not missing:
            logging.info("env_verifier_all_required_environment_variables_are")
            break
            
        logging.warning("env_verifier_the_following_parameters_are_missing")
        for item in missing:
            logging.warning(f"  - {item}")
            
        # If interactive, prompt to configure
        if sys.stdin.isatty() and sys.stdout.isatty() and os.environ.get("ENV_NON_INTERACTIVE") != "1":
            try:
                if settings.bot_language == 'ru':
                    print("\n⚠️ В конфигурации .env обнаружены недостающие или незаполненные важные параметры:")
                    for item in missing:
                        print(f"  - {item}")
                    ans = input("\nХотите дозаполнить их интерактивно прямо сейчас? (y/n) [y]: ").strip().lower()
                else:
                    print("\n⚠️ Missing or empty important parameters detected in .env:")
                    for item in missing:
                        print(f"  - {item}")
                    ans = input("\nDo you want to configure them right now? (y/n) [y]: ").strip().lower()
            except (KeyboardInterrupt, EOFError):
                print()
                break
                
            if ans in ('', 'y', 'yes', 'д', 'да'):
                # 1. BOT_TOKEN
                if is_token_missing:
                    prompt_variable("BOT_TOKEN", 
                                    echo_lang("Токен вашего Telegram-бота (BOT_TOKEN)", "Your Telegram Bot Token (BOT_TOKEN)"),
                                    bot_token_placeholder)
                # 2. ADMIN_IDS
                if not settings.has_admins():
                    prompt_variable("ADMIN_IDS", 
                                    echo_lang("Telegram ID администраторов через запятую (ADMIN_IDS)", "Telegram IDs of administrators, comma-separated (ADMIN_IDS)"))
                # 3. Proxmox
                if not has_all_proxmox:
                    prompt_variable("PROXMOX_HOST", 
                                    echo_lang("IP и порт вашего хоста Proxmox VE (PROXMOX_HOST)", "IP and port of your Proxmox VE host (PROXMOX_HOST)"), 
                                    "127.0.0.1:8006")
                    prompt_variable("PROXMOX_USER", 
                                    echo_lang("Имя пользователя Proxmox (PROXMOX_USER)", "Proxmox username (PROXMOX_USER)"), 
                                    "root@pam")
                    prompt_variable("PROXMOX_TOKEN_ID", 
                                    echo_lang("Proxmox API Token ID (PROXMOX_TOKEN_ID)", "Proxmox API Token ID (PROXMOX_TOKEN_ID)"), 
                                    "root@pam!MyToken")
                    prompt_variable("PROXMOX_TOKEN_SECRET", 
                                    echo_lang("Proxmox API Token Secret (PROXMOX_TOKEN_SECRET)", "Proxmox API Token Secret (PROXMOX_TOKEN_SECRET)"))
                # 4. Ansible
                if not settings.ansible_playbooks_dir:
                    prompt_variable("ANSIBLE_PLAYBOOKS_DIR", 
                                    echo_lang("Путь к папке с плейбуками Ansible (ANSIBLE_PLAYBOOKS_DIR)", "Path to Ansible playbooks folder (ANSIBLE_PLAYBOOKS_DIR)"), 
                                    "./ansible")
                # 5. Router SSH Details
                if is_router_missing_details:
                    prompt_variable("ROUTER_SSH_HOST", 
                                    echo_lang("IP-адрес SSH роутера (ROUTER_SSH_HOST)", "Router SSH IP address (ROUTER_SSH_HOST)"), 
                                    "192.168.1.1")
                    prompt_variable("ROUTER_SSH_USER", 
                                    echo_lang("Имя пользователя SSH роутера (ROUTER_SSH_USER)", "Router SSH username (ROUTER_SSH_USER)"), 
                                    "root")
                if is_opnsense_missing_host:
                    prompt_variable("OPNSENSE_API_URL",
                                    echo_lang("URL OPNsense REST API (например, https://192.168.1.1)", "OPNsense REST API URL (e.g., https://192.168.1.1)"),
                                    "https://192.168.1.1")
                if is_opnsense_missing_api:
                    prompt_variable("OPNSENSE_API_KEY",
                                    echo_lang("Ключ OPNsense REST API (OPNSENSE_API_KEY)", "OPNsense REST API Key (OPNSENSE_API_KEY)"))
                    prompt_variable("OPNSENSE_API_SECRET",
                                    echo_lang("Секрет OPNsense REST API (OPNSENSE_API_SECRET)", "OPNsense REST API Secret (OPNSENSE_API_SECRET)"))
                # 6. VPS SSH Details
                if is_vps_missing_details:
                    prompt_variable("REMOTE_SERVER_IP", 
                                    echo_lang("IP-адрес удаленного сервера VPS (REMOTE_SERVER_IP)", "IP address of target VPS (REMOTE_SERVER_IP)"))
                    prompt_variable("REMOTE_SERVER_USER", 
                                    echo_lang("Имя пользователя SSH на VPS (REMOTE_SERVER_USER)", "SSH username on VPS (REMOTE_SERVER_USER)"), 
                                    "root")
                # 7. BOT_LANGUAGE
                if is_lang_missing:
                    prompt_variable("BOT_LANGUAGE", 
                                    echo_lang("Язык интерфейса бота (ru / en) (BOT_LANGUAGE)", "Bot interface language (ru / en) (BOT_LANGUAGE)"), 
                                    settings.bot_language)
                
                # Reload settings to re-verify
                settings.__init__()
                print_lang("\n🔄 Настройки успешно обновлены. Повторная проверка...", "\n🔄 Settings successfully updated. Re-verifying...")
            else:
                break
        else:
            break
