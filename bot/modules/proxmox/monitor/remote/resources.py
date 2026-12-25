import asyncio
import logging
import time
from aiogram.types import InlineKeyboardMarkup
from core.config import settings
from core.rich import build_inline_button
from modules.proxmox.monitor.remote.ssh import run_remote_ssh_cmd
from modules.proxmox.monitor.utils import (
    send_alert_to_admins,
    handle_sustained_resource_alert,
    handle_throttled_resource_alert,
)
from core.messages.resources import (
    get_vps_cpu_alert,
    get_vps_ram_alert,
    get_vps_disk_alert,
    get_resource_text,
)

# Период повторной отправки алертов о нагрузке по ресурсам (10 минут)
ALERT_THROTTLE_INTERVAL = 600

# Отслеживание времени начала высокой нагрузки по CPU/RAM: (ip, metric) -> timestamp
vps_high_load_start = {}

# Хранилище троттлинга отправки алертов: (ip, metric) -> timestamp
vps_alert_throttle = {}


def _build_vps_resource_alert_keyboard() -> InlineKeyboardMarkup:
    """Формирует кнопку быстрого перехода в статус систем для VPS-алертов."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                build_inline_button(
                    get_resource_text("btn_open_status"),
                    callback_data="status_check",
                    style="primary",
                    emoji_key="chart",
                )
            ]
        ]
    )


async def monitor_remote_resources():
    """Периодический опрос удаленных VPS для контроля использования CPU, RAM и диска."""
    logging.info("remote_vps_resource_monitoring_started")
    backoff = 30
    while True:
        try:
            remote_servers = settings.get_remote_servers()
            if not remote_servers:
                await asyncio.sleep(60)
                continue

            for server in remote_servers:
                ip = server['ip']
                now = time.time()

                # 1. Сбор CPU usage (без sudo, чтобы не спамить в аудит-лог раз в минуту)
                cpu_success, cpu_out, _ = await run_remote_ssh_cmd(server, ["vmstat 1 2 | tail -n1 | awk '{print 100 - $15}'"], use_sudo=False)
                cpu = 0.0
                if cpu_success:
                    try:
                        cpu = float(cpu_out)
                    except ValueError:
                        pass

                # 2. Сбор RAM usage
                ram_success, ram_out, _ = await run_remote_ssh_cmd(server, ["free | awk '/Mem:/{print $3/$2 * 100}'"], use_sudo=False)
                ram_pct = 0.0
                if ram_success:
                    try:
                        ram_pct = float(ram_out)
                    except ValueError:
                        pass

                # 3. Сбор Disk usage
                disk_success, disk_out, _ = await run_remote_ssh_cmd(server, ["df -h / | awk 'NR==2 {print $5}' | sed 's/%//'"], use_sudo=False)
                disk_pct = 0.0
                if disk_success:
                    try:
                        disk_pct = float(disk_out)
                    except ValueError:
                        pass

                vps_kb = _build_vps_resource_alert_keyboard()

                await handle_sustained_resource_alert(
                    bool(cpu_success and cpu > settings.monitor_lxc_cpu),
                    (ip, 'cpu'),
                    now,
                    vps_high_load_start,
                    vps_alert_throttle,
                    lambda s_ip=ip, c=cpu: get_vps_cpu_alert(s_ip, c),
                    throttle_interval=ALERT_THROTTLE_INTERVAL,
                    send_fn=send_alert_to_admins,
                    reply_markup=vps_kb,
                )
                await handle_sustained_resource_alert(
                    bool(ram_success and ram_pct > settings.monitor_lxc_ram),
                    (ip, 'ram'),
                    now,
                    vps_high_load_start,
                    vps_alert_throttle,
                    lambda s_ip=ip, rp=ram_pct: get_vps_ram_alert(s_ip, rp),
                    throttle_interval=ALERT_THROTTLE_INTERVAL,
                    send_fn=send_alert_to_admins,
                    reply_markup=vps_kb,
                )
                await handle_throttled_resource_alert(
                    bool(disk_success and disk_pct > settings.monitor_lxc_disk),
                    (ip, 'disk'),
                    now,
                    vps_alert_throttle,
                    lambda s_ip=ip, dp=disk_pct: get_vps_disk_alert(s_ip, dp),
                    throttle_interval=ALERT_THROTTLE_INTERVAL,
                    send_fn=send_alert_to_admins,
                    reply_markup=vps_kb,
                )

            backoff = 30
            await asyncio.sleep(60)

        except asyncio.CancelledError:
            raise
        except Exception as e:
            logging.error("error_in_vps_resources_monitoring_loop", e)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 300)
