# bot/core/messages/resources.py
"""Шаблоны сообщений для мониторинга ресурсов (VPS & LXC) на GFM Markdown с поддержкой i18n."""

from core.config import settings
from core.messages.i18n import _

def get_resource_text(key: str, **kwargs) -> str:
    """Возвращает локализованный текст из namespace `resources`."""
    return _("resources", key, **kwargs)


def get_vps_cpu_alert(ip, cpu):
    return _(
        "resources", "vps_cpu_alert",
        ip=ip, cpu=cpu, threshold=settings.monitor_lxc_cpu
    )

def get_vps_ram_alert(ip, ram_pct):
    return _(
        "resources", "vps_ram_alert",
        ip=ip, ram_pct=ram_pct, threshold=settings.monitor_lxc_ram
    )

def get_vps_disk_alert(ip, disk_pct):
    return _(
        "resources", "vps_disk_alert",
        ip=ip, disk_pct=disk_pct, threshold=settings.monitor_lxc_disk
    )

def get_lxc_state_alert(emoji, vmid, name, node_name, status_text, vm_type: str = "lxc"):
    key = "vm_state_alert" if vm_type == "qemu" else "lxc_state_alert"
    return _(
        "resources", key,
        emoji=emoji, vmid=vmid, name=name,
        node_name=node_name, status_text=status_text
    )

def get_lxc_cpu_alert(vmid, name, cpu, vm_type: str = "lxc"):
    key = "vm_cpu_alert" if vm_type == "qemu" else "lxc_cpu_alert"
    return _(
        "resources", key,
        vmid=vmid, name=name, cpu=cpu, threshold=settings.monitor_lxc_cpu
    )

def get_lxc_ram_alert(vmid, name, mem_pct, mem, maxmem, vm_type: str = "lxc"):
    key = "vm_ram_alert" if vm_type == "qemu" else "lxc_ram_alert"
    return _(
        "resources", key,
        vmid=vmid, name=name, mem_pct=mem_pct,
        mem=mem / (1024**3), maxmem=maxmem / (1024**3),
        threshold=settings.monitor_lxc_ram
    )

def get_lxc_disk_alert(vmid, name, disk_pct, disk, maxdisk, vm_type: str = "lxc"):
    key = "vm_disk_alert" if vm_type == "qemu" else "lxc_disk_alert"
    return _(
        "resources", key,
        vmid=vmid, name=name, disk_pct=disk_pct,
        disk=disk / (1024**3), maxdisk=maxdisk / (1024**3),
        threshold=settings.monitor_lxc_disk
    )
