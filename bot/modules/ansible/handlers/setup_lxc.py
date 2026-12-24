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
    fetch_running_lxc_resources,
    read_ansible_pubkey,
    run_subprocess_checked,
)

async def setup_ansible_user_in_lxc(vmid: int, pub_key_content: str, host_id: str | None = None) -> bool:
    """Настраивает пользователя ansible в LXC контейнере с помощью pct exec (локально или по SSH на втором PVE)."""
    try:
        from modules.proxmox.api import proxmox_manager
        is_local = proxmox_manager.is_local_host(host_id)
        sudoers_line = "ansible ALL=(ALL) NOPASSWD: ALL"
        ssh_script = build_ansible_setup_ssh_cmd(pub_key_content, append_unique=False)

        async def _exec_lxc(args, timeout=15.0):
            if is_local:
                return await run_subprocess_checked(["pct", "exec", str(vmid), "--", *args], timeout=timeout)
            return await proxmox_manager.exec_lxc(host_id, int(vmid), args, timeout=timeout)

        # 1. Проверяем, существует ли пользователь ansible
        user_exists, _, _ = await _exec_lxc(["id", "ansible"], timeout=15.0)
        if not user_exists:
            ok, _, err = await _exec_lxc(["useradd", "-m", "-s", "/bin/bash", "ansible"], timeout=30.0)
            if not ok:
                logging.error("error_configuring_user_ansible_in_lxc", vmid, err)
                return False
            logging.info("created_user_ansible_in_lxc", vmid)

        # 2. Устанавливаем sudo и добавляем беспарольный sudoers
        await _exec_lxc(["apt-get", "-y", "install", "sudo"], timeout=120.0)

        ok, _, err = await _exec_lxc(
            ["bash", "-c", f"echo '{sudoers_line}' > /etc/sudoers.d/ansible && chmod 440 /etc/sudoers.d/ansible"],
            timeout=15.0,
        )
        if not ok:
            logging.error("error_configuring_user_ansible_in_lxc", vmid, err)
            return False

        # 3. Настраиваем SSH authorized_keys с безопасным экранированием
        ok, _, err = await _exec_lxc(["bash", "-c", ssh_script], timeout=15.0)
        if not ok:
            logging.error("error_configuring_user_ansible_in_lxc", vmid, err)
            return False

        logging.info("successfully_configured_user_ansible_in_lxc", vmid)
        return True
    except Exception as e:
        logging.error("error_configuring_user_ansible_in_lxc", vmid, e)
        return False

from core.messages.ansible import (
    get_ansible_setup_lxc_start_text,
    get_ansible_setup_success_text,
    get_ansible_setup_failed_text,
)
from core.sender import safe_edit_text

@router.callback_query(F.data == "ansible_setup_lxc")
async def process_ansible_setup_lxc_handler(callback: CallbackQuery):
    await safe_edit_text(callback.message, get_ansible_setup_lxc_start_text())

    pub_key_content, key_err = read_ansible_pubkey()
    if key_err or not pub_key_content:
        err_msg = get_ansible_setup_failed_text("LXC", key_err or "Public key not found")
        await safe_edit_text(callback.message, err_msg, reply_markup=get_ansible_main_keyboard())
        return

    from modules.proxmox.api import proxmox_manager
    success_ids = []
    failed_ids = []

    if not any(c.proxmox for c in proxmox_manager.iter_clients()):
        err_msg = get_ansible_setup_failed_text("LXC", "Proxmox connection not configured")
        await safe_edit_text(callback.message, err_msg, reply_markup=get_ansible_main_keyboard())
        return

    try:
        lxc_list = await fetch_running_lxc_resources()
        tasks = []

        async def run_setup_for_lxc(res):
            vmid = res.get('vmid')
            hid = res.get('host_id')
            ok = await setup_ansible_user_in_lxc(vmid, pub_key_content, host_id=hid)
            label = f"{hid}:{vmid}" if (proxmox_manager.has_multiple_hosts() and hid) else str(vmid)
            if ok:
                success_ids.append(label)
            else:
                failed_ids.append(label)

        for res in lxc_list:
            tasks.append(run_setup_for_lxc(res))

        if tasks:
            await asyncio.gather(*tasks)

        success_str = ", ".join(sorted(success_ids)) if success_ids else "none"
        succ_msg = get_ansible_setup_success_text(f"LXC ({success_str})")
        await safe_edit_text(
            callback.message,
            succ_msg,
            reply_markup=get_ansible_main_keyboard(),
        )
    except Exception as e:
        logging.error(f"Ansible LXC setup error: {e}")
        err_msg = get_ansible_setup_failed_text("LXC", str(e))
        await safe_edit_text(callback.message, err_msg, reply_markup=get_ansible_main_keyboard())

