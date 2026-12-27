import asyncio
import html
import os
import logging
from aiogram import F
from aiogram.types import CallbackQuery

from core.config import settings
from core.sender import edit_rich_message, safe_edit_text
from modules.ansible.keyboards import build_ansible_setup_rich_message, get_ansible_setup_keyboard
from modules.ansible.keys import check_and_generate_ansible_keys
from .playbooks import router
from .setup_common import (
    build_ansible_check_key_cmd,
    fetch_running_lxc_resources,
    read_ansible_pubkey,
    run_subprocess_checked,
)

async def check_lxc_ansible_status(vmid: int, pub_key_content: str, host_id: str | None = None) -> bool:
    """Checks if user 'ansible' is configured in LXC container (local or remote PVE)."""
    if not pub_key_content:
        return False
    try:
        from modules.proxmox.api import proxmox_manager
        if proxmox_manager.is_local_host(host_id):
            check_cmd = [
                "pct", "exec", str(vmid), "--", "bash", "-c",
                build_ansible_check_key_cmd(pub_key_content),
            ]
            ok, _, _ = await run_subprocess_checked(check_cmd, timeout=5.0)
            return ok
        ok, _, _ = await proxmox_manager.exec_lxc(
            host_id, int(vmid), ["bash", "-c", build_ansible_check_key_cmd(pub_key_content)], timeout=8.0
        )
        return ok
    except Exception as e:
        logging.error(f"Error checking ansible status in LXC {vmid}: {e}")
        return False

async def check_vps_ansible_status(server: dict, pub_key_content: str) -> bool:
    """Checks if user 'ansible' is configured on remote VPS."""
    if not pub_key_content:
        return False
    from core.remote_ssh import run_remote_ssh_cmd
    try:
        check_cmd = build_ansible_check_key_cmd(pub_key_content)
        success, _, _ = await run_remote_ssh_cmd(server, [check_cmd])
        return success
    except Exception as e:
        logging.error(f"Error checking ansible status on VPS {server.get('ip')}: {e}")
        return False

async def check_host_ansible_status(pub_key_content: str, host_id: str | None = None) -> bool:
    """Checks if user 'ansible' is configured on the Proxmox Host (local or remote)."""
    if not pub_key_content:
        return False
    try:
        from modules.proxmox.api import proxmox_manager
        if proxmox_manager.is_local_host(host_id):
            check_cmd = ["bash", "-c", build_ansible_check_key_cmd(pub_key_content)]
            ok, _, _ = await run_subprocess_checked(check_cmd, timeout=5.0)
            return ok
        ok, _, _ = await proxmox_manager.exec_host(
            host_id, [build_ansible_check_key_cmd(pub_key_content)], timeout=8.0
        )
        return ok
    except Exception as e:
        logging.error(f"Error checking ansible status on Proxmox Host: {e}")
        return False

from core.messages.ansible import (
    get_ansible_setup_loading_text,
    get_ansible_setup_menu_text,
    get_ansible_setup_status_text,
    get_ansible_text,
)

_ORIG_GET_ANSIBLE_SETUP_KEYBOARD = get_ansible_setup_keyboard


@router.callback_query(F.data.in_({"ansible_setup_menu", "ansible_setup_env"}))
async def process_ansible_setup_menu(callback: CallbackQuery):
    """
    Shows Ansible setup menu and scans PVE host, LXC, and VPS.
    """
    await callback.answer(get_ansible_text("checking_hosts_status"))
    
    status_msg, _ = await safe_edit_text(
        callback.message,
        get_ansible_setup_loading_text(),
        recreate_on_no_text=True,
    )
    
    # Генерируем/проверяем ключи
    playbooks_dir = settings.get_ansible_playbooks_dir()
    check_and_generate_ansible_keys(playbooks_dir)

    pub_key_content, key_err = read_ansible_pubkey(playbooks_dir)
    if key_err:
        logging.error(f"Error reading public key: {key_err}")
    pub_key_content = pub_key_content or ""

    # Получаем список активных LXC без блокировки event loop
    lxc_hosts = []
    try:
        lxc_hosts = await fetch_running_lxc_resources()
    except Exception as e:
        logging.error(f"Error fetching PVE resources for status check: {e}")
            
    # Получаем список VPS
    vps_hosts = settings.get_remote_servers()

    from modules.proxmox.api import proxmox_manager
    pve_clients = proxmox_manager.iter_clients()
    multi_pve = len(pve_clients) > 1

    # Опрашиваем хосты в параллели
    lxc_results = []
    vps_results = []
    host_results = []
    tasks = []

    async def check_lxc(l_host):
        is_ok = await check_lxc_ansible_status(l_host['vmid'], pub_key_content, host_id=l_host.get('host_id'))
        lxc_results.append((l_host, is_ok))

    async def check_vps(v_host):
        is_ok = await check_vps_ansible_status(v_host, pub_key_content)
        vps_results.append((v_host, is_ok))

    async def check_host(pve_client):
        is_ok = await check_host_ansible_status(pub_key_content, host_id=pve_client.host_id)
        host_results.append((pve_client, is_ok))

    for pve_client in pve_clients:
        tasks.append(check_host(pve_client))
    for lxc in lxc_hosts:
        tasks.append(check_lxc(lxc))
    for vps in vps_hosts:
        tasks.append(check_vps(vps))

    if tasks:
        await asyncio.gather(*tasks)

    # Сортируем
    lxc_results.sort(key=lambda x: (x[0].get('host_id', 'local'), int(x[0]['vmid'])))
    vps_results.sort(key=lambda x: x[0].get('ip', ''))

    # Формируем Rich Dashboard и fallback статус-текст
    fallback_pve_ip = (settings.proxmox_host or "127.0.0.1").split(':')[0]

    if get_ansible_setup_keyboard is _ORIG_GET_ANSIBLE_SETUP_KEYBOARD and status_msg is not None:
        rich_msg = build_ansible_setup_rich_message(
            host_results=host_results,
            lxc_results=lxc_results,
            vps_results=vps_results,
            multi_pve=multi_pve,
            fallback_pve_ip=fallback_pve_ip,
        )
        if rich_msg is not None:
            try:
                await edit_rich_message(
                    chat_id=status_msg.chat.id,
                    message_id=status_msg.message_id,
                    text=rich_msg,
                )
                return
            except Exception as rich_err:
                logging.warning("Rich ansible setup menu failed, falling back to inline markup: %s", rich_err)

    status_text = get_ansible_setup_status_text(
        host_results=host_results,
        lxc_results=lxc_results,
        vps_results=vps_results,
        multi_pve=multi_pve,
        fallback_pve_ip=fallback_pve_ip,
    )

    menu_text = get_ansible_setup_menu_text(status_text)
    await safe_edit_text(
        status_msg,
        menu_text,
        reply_markup=get_ansible_setup_keyboard(),
    )

