import asyncio
import os
import logging
from aiogram import F
from aiogram.types import CallbackQuery
from core.config import settings
from modules.ansible.keyboards import get_ansible_main_keyboard
from .playbooks import router
from .setup_common import build_ansible_setup_ssh_cmd, read_ansible_pubkey

async def setup_ansible_user_on_remote_vps(server: dict, pub_key_content: str) -> bool:
    """Настраивает пользователя ansible на удаленном VPS по SSH (под root)."""
    from core.remote_ssh import run_remote_ssh_cmd
    try:
        # 1. Проверяем, существует ли пользователь ansible
        success, stdout, stderr = await run_remote_ssh_cmd(server, ["id ansible"])
        user_exists = success and "uid=" in stdout
        
        if not user_exists:
            # Создаем пользователя
            create_success, _, create_err = await run_remote_ssh_cmd(server, ["useradd -m -s /bin/bash ansible"])
            if not create_success:
                logging.error("failed_to_create_user_ansible_on_vps", server['ip'], create_err)
                return False
                
        # 2. Настраиваем sudoers
        # Устанавливаем sudo на VPS на случай, если его нет
        await run_remote_ssh_cmd(server, ["apt-get -y install sudo || yum -y install sudo"])
        
        sudoers_line = "ansible ALL=(ALL) NOPASSWD: ALL"
        sudo_cmd = f"echo '{sudoers_line}' > /etc/sudoers.d/ansible && chmod 440 /etc/sudoers.d/ansible"
        sudo_success, _, sudo_err = await run_remote_ssh_cmd(server, [sudo_cmd])
        if not sudo_success:
            logging.error("failed_to_configure_sudoers_on_vps", server['ip'], sudo_err)
            return False
            
        # 3. Настраиваем SSH авторизацию с безопасным экранированием ключа
        ssh_cmd = build_ansible_setup_ssh_cmd(pub_key_content, append_unique=False)
        ssh_success, _, ssh_err = await run_remote_ssh_cmd(server, [ssh_cmd])
        if not ssh_success:
            logging.error("failed_to_configure_ssh_authorized_keys_on_vps", server['ip'], ssh_err)
            return False
            
        logging.info("successfully_configured_user_ansible_on_remote_vps", server['ip'])
        return True
    except Exception as e:
        logging.error("error_configuring_user_ansible_on_vps", server['ip'], e)
        return False

from core.messages.ansible import (
    get_ansible_setup_vps_start_text,
    get_ansible_setup_success_text,
    get_ansible_setup_failed_text,
)
from core.sender import safe_edit_text

@router.callback_query(F.data == "ansible_setup_vps")
async def process_ansible_setup_vps_handler(callback: CallbackQuery):
    await safe_edit_text(callback.message, get_ansible_setup_vps_start_text())
    
    pub_key_content, key_err = read_ansible_pubkey()
    if key_err or not pub_key_content:
        err_msg = get_ansible_setup_failed_text("VPS", key_err or "Public key not found")
        await safe_edit_text(callback.message, err_msg, reply_markup=get_ansible_main_keyboard())
        return

    from core.config import settings
    remote_servers = settings.get_remote_servers()
    if not remote_servers:
        err_msg = get_ansible_setup_failed_text("VPS", "No remote VPS configured in .env")
        await safe_edit_text(callback.message, err_msg, reply_markup=get_ansible_main_keyboard())
        return

    success_ips = []
    failed_ips = []
    tasks = []
    
    async def run_setup_for_vps(server):
        ok = await setup_ansible_user_on_remote_vps(server, pub_key_content)
        if ok:
            success_ips.append(server['ip'])
        else:
            failed_ips.append(server['ip'])
            
    for server in remote_servers:
        tasks.append(run_setup_for_vps(server))
        
    if tasks:
        await asyncio.gather(*tasks)
        
    success_str = ", ".join(success_ips) if success_ips else "none"
    succ_msg = get_ansible_setup_success_text(f"VPS ({success_str})")
    await safe_edit_text(callback.message, succ_msg, reply_markup=get_ansible_main_keyboard())

