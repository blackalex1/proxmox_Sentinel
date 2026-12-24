import asyncio
import os
import logging
from aiogram import F
from aiogram.types import CallbackQuery
from core.config import settings
from modules.ansible.keyboards import get_ansible_main_keyboard
from .playbooks import router
from .setup_common import (
    build_ansible_setup_ssh_cmd,
    read_ansible_pubkey,
    run_subprocess_checked,
)

async def setup_ansible_user_on_host(pub_key_content: str, host_id: str | None = None) -> bool:
    """Настраивает пользователя ansible на хосте Proxmox (локальном или удалённом)."""
    try:
        from modules.proxmox.api import proxmox_manager
        is_local = proxmox_manager.is_local_host(host_id)
        sudoers_line = "ansible ALL=(ALL) NOPASSWD: ALL"
        ssh_script = build_ansible_setup_ssh_cmd(pub_key_content, append_unique=True)

        async def _exec(cmd_args, timeout=15.0):
            if is_local:
                return await run_subprocess_checked(cmd_args, timeout=timeout)
            if len(cmd_args) >= 2 and cmd_args[0] == "bash" and cmd_args[1] == "-c":
                return await proxmox_manager.exec_host(host_id, [cmd_args[2]], timeout=timeout)
            return await proxmox_manager.exec_host(host_id, cmd_args, timeout=timeout)

        # 1. Проверяем, существует ли пользователь ansible
        user_exists, _, _ = await _exec(["id", "ansible"], timeout=15.0)
        if not user_exists:
            ok, _, err = await _exec(["useradd", "-m", "-s", "/bin/bash", "ansible"], timeout=30.0)
            if not ok:
                logging.error("error_configuring_user_ansible_on_proxmox_host", err)
                return False
            logging.info("created_user_ansible_on_proxmox_host")

        # 2. Добавляем в sudoers для беспарольного доступа
        ok, _, err = await _exec(
            ["bash", "-c", f"echo '{sudoers_line}' > /etc/sudoers.d/ansible && chmod 440 /etc/sudoers.d/ansible"],
            timeout=15.0,
        )
        if not ok:
            logging.error("error_configuring_user_ansible_on_proxmox_host", err)
            return False

        # 3. Настраиваем SSH authorized_keys с безопасным экранированием
        ok, _, err = await _exec(["bash", "-c", ssh_script], timeout=15.0)
        if not ok:
            logging.error("error_configuring_user_ansible_on_proxmox_host", err)
            return False

        logging.info("successfully_configured_user_ansible_on_proxmox_host")
        return True
    except Exception as e:
        logging.error("error_configuring_user_ansible_on_proxmox_host", e)
        return False

from core.messages.ansible import (
    get_ansible_setup_host_start_text,
    get_ansible_setup_success_text,
    get_ansible_setup_failed_text,
)
from core.sender import safe_edit_text

@router.callback_query(F.data == "ansible_setup_host")
async def process_ansible_setup_host_handler(callback: CallbackQuery):
    await safe_edit_text(callback.message, get_ansible_setup_host_start_text())

    pub_key_content, key_err = read_ansible_pubkey()
    if key_err or not pub_key_content:
        err_msg = get_ansible_setup_failed_text("Proxmox VE Host", key_err or "Public key not found")
        await safe_edit_text(callback.message, err_msg, reply_markup=get_ansible_main_keyboard())
        return

    from modules.proxmox.api import proxmox_manager
    clients = proxmox_manager.iter_clients()
    if not clients:
        ok = await setup_ansible_user_on_host(pub_key_content)
        target_label = "Proxmox VE Host"
    else:
        results = await asyncio.gather(*[setup_ansible_user_on_host(pub_key_content, host_id=c.host_id) for c in clients])
        ok = all(results)
        ok_names = [c.display_name for c, r in zip(clients, results) if r]
        target_label = ", ".join(ok_names) if ok_names else "Proxmox VE Hosts"

    if ok:
        succ_msg = get_ansible_setup_success_text(target_label)
        await safe_edit_text(callback.message, succ_msg, reply_markup=get_ansible_main_keyboard())
    else:
        err_msg = get_ansible_setup_failed_text("Proxmox VE Host", "Check bot logs")
        await safe_edit_text(callback.message, err_msg, reply_markup=get_ansible_main_keyboard())

