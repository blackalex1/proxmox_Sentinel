import asyncio
import logging
import time

from typing import Optional

from aiogram.types import InlineKeyboardMarkup
from core.config import settings
from core.rich import build_inline_button
from modules.proxmox.api import proxmox_manager

from .muted_ram import get_muted_ram_set
from .state import lxc_name_cache, lxc_state_cache, lxc_alert_throttle, vm_type_cache
from .trusted_vmids import canonical_host_id, is_vpn_vmid
from .utils import (
    send_alert_to_admins,
    handle_sustained_resource_alert,
    handle_throttled_resource_alert,
)
from .firewall import ensure_vpn_container_rules_async
from core.messages.resources import (
    get_lxc_state_alert,
    get_lxc_cpu_alert,
    get_lxc_ram_alert,
    get_lxc_disk_alert,
    get_resource_text,
)

# Период повторной отправки алертов о нагрузке по ресурсам (10 минут)
ALERT_THROTTLE_INTERVAL = 600

# Отслеживание времени начала высокой нагрузки по CPU/RAM: (state_key, metric) -> timestamp
lxc_high_load_start = {}


def _build_resource_alert_keyboard(
    *,
    ram_mute_ref: Optional[str] = None,
    ram_muted: bool = False,
    vmid: Optional[int] = None,
    vm_type: str = "lxc",
) -> InlineKeyboardMarkup:
    """Формирует компактную клавиатуру перехода к Proxmox VE, статусу систем и управлению RAM-варнами."""
    rows = []
    if ram_mute_ref is not None and vmid is not None:
        unit_code = "q" if vm_type == "qemu" else "l"
        unit_tag = "VM" if vm_type == "qemu" else "LXC"
        action = "on" if ram_muted else "off"
        cb_data = f"ramw:{action}:{unit_code}:{ram_mute_ref}"
        if len(cb_data.encode("utf-8")) <= 64:
            btn_key = "btn_unmute_ram_warn" if ram_muted else "btn_mute_ram_warn"
            rows.append([
                build_inline_button(
                    get_resource_text(btn_key, unit_tag=unit_tag, vmid=int(vmid)),
                    callback_data=cb_data,
                    style="success" if ram_muted else None,
                )
            ])
    rows.append([
        build_inline_button(
            get_resource_text("btn_open_proxmox"),
            callback_data="proxmox_main",
            style="primary",
            emoji_key="server",
        ),
        build_inline_button(
            get_resource_text("btn_open_status"),
            callback_data="status_check",
            emoji_key="chart",
        ),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def poll_proxmox_resources_once() -> None:
    """Выполняет один проход опроса статусов и ресурсов LXC-контейнеров и QEMU ВМ."""
    clients = proxmox_manager.iter_clients()
    multi = len(clients) > 1
    muted_ram_set = None

    for client in clients:
        if not client.proxmox:
            continue
        if not client.is_local:
            host_zero_key = proxmox_manager.state_key(client.host_id, 0)
            lxc_name_cache[host_zero_key] = get_resource_text("host_display_prefix", name=client.display_name)
            lxc_state_cache[host_zero_key] = "running"

        nodes = await asyncio.to_thread(client.get_nodes)
        for node in (nodes or []):
            node_name = node['node']
            if node.get('status') != 'online':
                continue

            node_display = f"[{client.display_name}] {node_name}" if multi else node_name
            vms = await asyncio.to_thread(client.get_vms, node_name)
            for vm in (vms or []):
                vm_type = vm.get('type')
                if vm_type not in ('lxc', 'qemu'):
                    continue

                vmid = int(vm.get('vmid'))
                name = vm.get('name', 'Unknown')
                state = vm.get('status', 'stopped')
                s_key = proxmox_manager.state_key(client.host_id, vmid)
                display_name = f"[{client.display_name}] {name}" if multi else name

                lxc_name_cache[s_key] = display_name
                vm_type_cache[s_key] = vm_type

                # 1. Проверяем изменение состояния (запуск/остановка)
                prev_state = lxc_state_cache.get(s_key)
                if prev_state is not None and prev_state != state:
                    lxc_state_cache[s_key] = state

                    emoji = "🟢" if state == "running" else "🔴"
                    status_text = get_resource_text("lxc_status_running" if state == "running" else "lxc_status_stopped")

                    msg = get_lxc_state_alert(emoji, vmid, display_name, node_display, status_text, vm_type=vm_type)
                    state_kb = _build_resource_alert_keyboard() if state != "running" else None
                    await send_alert_to_admins(msg, parse_mode="markdown", reply_markup=state_kb)

                    if vm_type == 'lxc' and is_vpn_vmid(vmid, host_id=client.host_id) and state == "running":
                        await ensure_vpn_container_rules_async(client.host_id, target_vmid=vmid)
                elif prev_state is None:
                    lxc_state_cache[s_key] = state

                # 2. Если LXC/ВМ работает, мониторим ресурсы
                if state == 'running':
                    try:
                        details = await asyncio.to_thread(
                            client.get_vm_status, node_name, vmid, is_lxc=(vm_type == 'lxc')
                        )
                        details = details or {}

                        cpu = (details.get('cpu', 0) or 0) * 100
                        mem = details.get('mem', 0) or 0
                        maxmem = max(details.get('maxmem', 1) or 1, 1)
                        disk = details.get('disk', 0) or 0
                        maxdisk = max(details.get('maxdisk', 1) or 1, 1)

                        mem_pct = (mem / maxmem) * 100 if maxmem > 0 else 0.0
                        # Proxmox часто возвращает disk=0 для QEMU без гостевого агента
                        disk_pct = (disk / maxdisk) * 100 if (disk > 0 and maxdisk > 0) else 0.0
                        now = time.time()
                        resource_kb = _build_resource_alert_keyboard()
                        if muted_ram_set is None:
                            muted_ram_set = await get_muted_ram_set()
                        ram_muted = (canonical_host_id(client.host_id), vmid) in muted_ram_set
                        ram_exceeded = (not ram_muted) and (mem_pct > settings.monitor_lxc_ram)
                        ram_kb = (
                            _build_resource_alert_keyboard(
                                ram_mute_ref=proxmox_manager.trusted_cb_ref(client.host_id, vmid),
                                ram_muted=False,
                                vmid=vmid,
                                vm_type=vm_type,
                            )
                            if ram_exceeded
                            else None
                        )

                        await handle_sustained_resource_alert(
                            cpu > settings.monitor_lxc_cpu,
                            (s_key, 'cpu'),
                            now,
                            lxc_high_load_start,
                            lxc_alert_throttle,
                            lambda v=vmid, n=display_name, c=cpu, vt=vm_type: get_lxc_cpu_alert(v, n, c, vm_type=vt),
                            throttle_interval=ALERT_THROTTLE_INTERVAL,
                            send_fn=send_alert_to_admins,
                            reply_markup=resource_kb,
                        )
                        await handle_sustained_resource_alert(
                            ram_exceeded,
                            (s_key, 'ram'),
                            now,
                            lxc_high_load_start,
                            lxc_alert_throttle,
                            lambda v=vmid, n=display_name, mp=mem_pct, m=mem, mm=maxmem, vt=vm_type: get_lxc_ram_alert(v, n, mp, m, mm, vm_type=vt),
                            throttle_interval=ALERT_THROTTLE_INTERVAL,
                            send_fn=send_alert_to_admins,
                            reply_markup=ram_kb,
                        )
                        await handle_throttled_resource_alert(
                            disk_pct > settings.monitor_lxc_disk,
                            (s_key, 'disk'),
                            now,
                            lxc_alert_throttle,
                            lambda v=vmid, n=display_name, dp=disk_pct, d=disk, md=maxdisk, vt=vm_type: get_lxc_disk_alert(v, n, dp, d, md, vm_type=vt),
                            throttle_interval=ALERT_THROTTLE_INTERVAL,
                            send_fn=send_alert_to_admins,
                            reply_markup=resource_kb,
                        )

                    except asyncio.CancelledError:
                        raise
                    except Exception as ex:
                        logging.error("failed_to_get_lxc_metrics", vmid, ex)


async def monitor_lxc_resources():
    """Периодический опрос всех хостов Proxmox для контроля статусов и ресурсов LXC и ВМ."""
    logging.info("lxc_resource_monitoring_started")
    backoff = 30
    while True:
        try:
            await poll_proxmox_resources_once()
            backoff = 30
            await asyncio.sleep(30)

        except asyncio.CancelledError:
            raise
        except Exception as e:
            logging.error("error_in_lxc_resources_monitoring_loop", e)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 300)
