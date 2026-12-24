import asyncio
import os
import re
import shlex
import logging
from core.config import settings


_LIMIT_TOKEN_RE = re.compile(r"^[A-Za-z0-9._:\-]+$")


def validate_ansible_limit(limit_val: str | None) -> str | None:
    """Validate --limit value to block option injection (tokens starting with '-')."""
    if not limit_val:
        return None
    parts = [p.strip() for p in str(limit_val).split(",") if p.strip()]
    if not parts:
        return None
    for part in parts:
        if part.startswith("-") or not _LIMIT_TOKEN_RE.fullmatch(part):
            raise ValueError(f"Invalid Ansible target limit: {part}")
    return ",".join(parts)


def validate_playbook_in_dir(playbook_path: str, base_playbooks_dir: str) -> str:
    """Ensure playbook path stays inside the configured playbooks directory."""
    resolved_pb = os.path.abspath(playbook_path)
    resolved_dir = os.path.abspath(base_playbooks_dir)
    if os.path.commonpath([resolved_pb, resolved_dir]) != resolved_dir:
        raise ValueError("Playbook path escapes configured playbooks directory")
    return resolved_pb


def sanitize_openssh_pubkey(pub_key_content: str) -> str:
    """Validate and normalize a single-line OpenSSH public key before shell quoting."""
    cleaned = (pub_key_content or "").strip()
    if not cleaned or "\n" in cleaned or "\r" in cleaned or "\x00" in cleaned:
        raise ValueError("Invalid SSH public key format")
    return cleaned


def read_ansible_pubkey(playbooks_dir: str | None = None) -> tuple[str | None, str | None]:
    """Read and return (pub_key_content, error_message) for id_ed25519_ansible.pub."""
    target_dir = playbooks_dir or settings.get_ansible_playbooks_dir()
    pub_key_path = os.path.join(target_dir, "id_ed25519_ansible.pub")
    if not os.path.exists(pub_key_path):
        return None, "Public key not found"
    try:
        with open(pub_key_path, "r", encoding="utf-8") as f:
            return f.read().strip(), None
    except Exception as e:
        return None, str(e)


async def run_subprocess_checked(argv: list[str], timeout: float = 60.0) -> tuple[bool, str, str]:
    """Run subprocess via exec with timeout and return (ok, stdout, stderr)."""
    from core.sys_utils import run_local_cmd

    rc, out_s, err_s, timed_out = await run_local_cmd(argv, timeout=timeout)
    if timed_out:
        return False, "", f"Command timed out after {int(timeout)}s"
    return rc == 0, out_s, err_s


async def fetch_running_lxc_resources() -> list[dict]:
    """Fetch running LXC container descriptors across all configured Proxmox hosts without blocking the loop."""
    from modules.proxmox.api import proxmox_manager
    results = []
    for client in proxmox_manager.iter_clients():
        if not client.proxmox:
            continue
        lxcs = await asyncio.to_thread(client.get_all_lxcs)
        for res in (lxcs or []):
            if res.get("status") == "running":
                results.append(
                    {
                        "vmid": res.get("vmid"),
                        "name": res.get("name"),
                        "node": res.get("node"),
                        "host_id": client.host_id,
                        "host_label": client.display_name,
                    }
                )
    return results


def build_ansible_setup_ssh_cmd(pub_key_content: str, append_unique: bool = False) -> str:
    """Build safely quoted POSIX shell command to install ansible authorized_keys."""
    key_q = shlex.quote(sanitize_openssh_pubkey(pub_key_content))
    if append_unique:
        write_step = (
            f"printf '%s\\n' {key_q} >> /home/ansible/.ssh/authorized_keys && "
            f"sort -u /home/ansible/.ssh/authorized_keys -o /home/ansible/.ssh/authorized_keys"
        )
    else:
        write_step = f"printf '%s\\n' {key_q} > /home/ansible/.ssh/authorized_keys"
    return (
        "mkdir -p /home/ansible/.ssh && "
        f"{write_step} && "
        "chown -R ansible:ansible /home/ansible/.ssh && "
        "chmod 700 /home/ansible/.ssh && "
        "chmod 600 /home/ansible/.ssh/authorized_keys"
    )


def build_ansible_check_key_cmd(pub_key_content: str) -> str:
    """Build safely quoted shell command to check whether ansible user holds the public key."""
    parts = (pub_key_content or "").strip().split()
    key_body = parts[1] if len(parts) >= 2 else (pub_key_content or "").strip()
    key_q = shlex.quote(sanitize_openssh_pubkey(key_body))
    return f"id ansible && test -f /home/ansible/.ssh/authorized_keys && grep -F -q -- {key_q} /home/ansible/.ssh/authorized_keys"


def resolve_ansible_target_ips(limit_host: str | None, playbooks_dir: str) -> set[str]:
    """Resolve target IP addresses affected by an Ansible execution for IPS alert suppression."""
    if not limit_host:
        from modules.ansible.parser import get_ansible_inventory_ips
        try:
            return get_ansible_inventory_ips(playbooks_dir)
        except Exception:
            return set()

    running_targets = set()
    from modules.ansible.inventory import get_existing_ip_mappings
    for single_host in (h.strip() for h in limit_host.split(",") if h.strip()):
        if re.match(r"^\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}$", single_host):
            running_targets.add(single_host)
        else:
            try:
                ip_to_name, _ = get_existing_ip_mappings(playbooks_dir)
                for ip, name in ip_to_name.items():
                    if name == single_host:
                        running_targets.add(ip)
            except Exception:
                pass
    return running_targets


def detect_critical_reboot_hosts(reboot_hosts: list[str], playbooks_dir: str | None = None) -> set[str]:
    """Identify hypervisor / Proxmox host entries among reboot targets so UI can warn before reboot."""
    if not reboot_hosts:
        return set()

    critical_ips = set(settings.get_proxmox_host_ips() or [])
    pve_names = {"proxmox"}
    for h in settings.get_proxmox_hosts() or []:
        hid = str(h.get("id") or "").strip().lower()
        hname = str(h.get("name") or "").strip().lower()
        if hid:
            pve_names.add(hid)
            pve_names.add(f"proxmox_{hid}")
        if hname:
            pve_names.add(hname.replace("-", "_").replace(" ", "_"))
        if h.get("is_local"):
            critical_ips.add("127.0.0.1")

    name_to_ips: dict[str, set[str]] = {}
    if playbooks_dir:
        try:
            from modules.ansible.inventory import get_existing_ip_mappings
            ip_to_name, _ = get_existing_ip_mappings(playbooks_dir)
            for ip, name in ip_to_name.items():
                name_to_ips.setdefault(name, set()).add(ip)
        except Exception:
            pass

    critical_hosts: set[str] = set()
    for host in reboot_hosts:
        low = host.strip().lower()
        if low in pve_names or low.startswith("proxmox_"):
            critical_hosts.add(host)
            continue
        host_ips = name_to_ips.get(host, set())
        if host_ips & critical_ips:
            critical_hosts.add(host)
    return critical_hosts
