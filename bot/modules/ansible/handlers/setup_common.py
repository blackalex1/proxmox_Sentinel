import asyncio
import ipaddress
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


def _expand_group_hosts(
    group_name: str,
    groups: dict[str, list[str]],
    visited: set[str] | None = None,
) -> set[str]:
    """Recursively expand an Ansible inventory group into member hostnames."""
    if visited is None:
        visited = set()
    if group_name in visited:
        return set()
    visited.add(group_name)
    members: set[str] = set()
    for item in groups.get(group_name, []) or []:
        if item in groups:
            members.update(_expand_group_hosts(item, groups, visited))
        else:
            members.add(item)
    return members


def _build_name_to_ips_map(playbooks_dir: str) -> tuple[dict[str, set[str]], dict[str, str], dict[str, list[str]]]:
    """Return (name_to_ips, global_vars, groups) parsed from Ansible inventory."""
    from modules.ansible.inventory import get_existing_ip_mappings
    from core.ansible_inventory import parse_ansible_inventory

    name_to_ips: dict[str, set[str]] = {}
    global_vars: dict[str, str] = {}
    groups: dict[str, list[str]] = {}
    try:
        ip_to_name, global_vars = get_existing_ip_mappings(playbooks_dir)
        for ip, name in (ip_to_name or {}).items():
            if name and ip:
                name_to_ips.setdefault(name, set()).add(ip)
    except Exception:
        pass
    try:
        inv = parse_ansible_inventory(playbooks_dir)
        if isinstance(inv, dict):
            groups = inv.get("groups") or {}
    except Exception:
        pass
    return name_to_ips, global_vars, groups


def resolve_ansible_target_ips(limit_host: str | None, playbooks_dir: str) -> set[str]:
    """Resolve target IP addresses affected by an Ansible execution for IPS alert suppression."""
    from core.ansible_inventory import get_ansible_inventory_ips

    if not limit_host:
        try:
            return get_ansible_inventory_ips(playbooks_dir)
        except Exception:
            return set()

    name_to_ips, _, groups = _build_name_to_ips_map(playbooks_dir)
    running_targets: set[str] = set()
    raw_tokens: list[str] = []
    for part in (p.strip() for p in str(limit_host).split(",") if p.strip()):
        bare = part.lstrip("!&")
        is_ip_literal = False
        try:
            ipaddress.ip_address(bare)
            is_ip_literal = True
        except ValueError:
            is_ip_literal = False
        if is_ip_literal:
            raw_tokens.append(bare)
        else:
            raw_tokens.extend(tok.strip() for tok in part.split(":") if tok.strip())
    for token in raw_tokens:
        clean_tok = token.lstrip("!&")
        if not clean_tok:
            continue
        if clean_tok in ("all", "*"):
            try:
                running_targets.update(get_ansible_inventory_ips(playbooks_dir))
            except Exception:
                pass
            continue
        try:
            ipaddress.ip_address(clean_tok)
            running_targets.add(clean_tok)
            continue
        except ValueError:
            pass
        if clean_tok in groups:
            for member in _expand_group_hosts(clean_tok, groups):
                running_targets.update(name_to_ips.get(member, set()))
            continue
        if clean_tok in name_to_ips:
            running_targets.update(name_to_ips[clean_tok])
    return running_targets


def get_ansible_ssh_context(playbooks_dir: str | None = None) -> tuple[set[str], set[str]]:
    """Return (configured_ansible_users, ansible_key_fingerprints) from hosts.ini and playbooks_dir."""
    from core.remote_ssh import get_ssh_key_fingerprints
    from modules.ansible.inventory import get_existing_ip_mappings

    target_dir = playbooks_dir or settings.get_ansible_playbooks_dir()
    users: set[str] = {"ansible"}
    key_paths: list[str] = []
    if target_dir:
        try:
            _, global_vars = get_existing_ip_mappings(target_dir)
        except Exception:
            global_vars = {}
        cfg_user = str((global_vars or {}).get("ansible_user") or "").strip()
        if cfg_user and cfg_user != "root":
            users.add(cfg_user)
        cfg_key = str((global_vars or {}).get("ansible_ssh_private_key_file") or "").strip()
        if cfg_key:
            resolved = cfg_key if os.path.isabs(cfg_key) else os.path.join(target_dir, cfg_key)
            key_paths.append(resolved)
        for default_name in ("id_ed25519_ansible", "id_ecdsa_ansible", "id_rsa_ansible"):
            candidate = os.path.join(target_dir, default_name)
            if candidate not in key_paths:
                key_paths.append(candidate)

    fps: set[str] = set()
    for kp in key_paths:
        if os.path.exists(kp) or os.path.exists(f"{kp}.pub"):
            fps.update(get_ssh_key_fingerprints(kp))
    return users, fps


def resolve_lxc_ansible_ip(playbooks_dir: str | None, container_name: str = "", host_id: str = "") -> str:
    """Resolve an LXC container's Ansible inventory IP from its normalized container name (and optional host_id)."""
    if not container_name:
        return ""
    target_dir = playbooks_dir or settings.get_ansible_playbooks_dir()
    if not target_dir:
        return ""
    stripped = re.sub(r"^\[[^\]]+\]\s*", "", str(container_name or "")).strip()
    norm = stripped.lower().replace("-", "_").replace(" ", "_")
    if not norm:
        return ""
    try:
        from modules.ansible.inventory import get_existing_ip_mappings
        ip_to_name, _ = get_existing_ip_mappings(target_dir)
    except Exception:
        return ""
    clean_hid = str(host_id or "").strip().lower().replace("-", "_").replace(" ", "_")
    if clean_hid and clean_hid != "local":
        prefixed = f"{clean_hid}_{norm}"
        for ip, inv_name in (ip_to_name or {}).items():
            if str(inv_name or "").strip().lower() == prefixed:
                return ip
    for ip, inv_name in (ip_to_name or {}).items():
        inv_low = str(inv_name or "").strip().lower()
        if inv_low == norm or inv_low.endswith(f"_{norm}"):
            return ip
    return ""


def is_active_ansible_sudo_execution(
    user: str,
    command: str = "",
    *,
    reason: str = "",
    vmid: int | str | None = 0,
    host_ip: str = "",
    ssh_ip: str = "",
    container_name: str = "",
    scope: str | None = None,
    target_ips: tuple[str, ...] | list[str] = (),
    playbooks_dir: str | None = None,
) -> bool:
    """Return True if a successful SUDO_EXEC matches an active or recent bot Ansible playbook run."""
    if str(reason or "").strip():
        return False

    from core.runtime_state import has_active_or_recent_ansible_run, is_ansible_target_active

    if not has_active_or_recent_ansible_run():
        return False

    actor = str(user or "").strip()
    target_dir = playbooks_dir or settings.get_ansible_playbooks_dir()
    ansible_users, _ = get_ansible_ssh_context(target_dir)
    if not actor or actor == "root" or actor not in ansible_users:
        return False

    scope_hid = ""
    if scope and ":" in str(scope):
        scope_hid = str(scope).split(":", 1)[0].strip()

    candidates: list[str] = []
    for raw in target_ips or ():
        clean = settings._extract_ip_from_host(str(raw or "")) if raw else ""
        if clean and clean not in candidates:
            candidates.append(clean)

    try:
        is_lxc = vmid is not None and int(vmid) != 0
    except (TypeError, ValueError):
        is_lxc = False

    if is_lxc and not candidates:
        lxc_ip = resolve_lxc_ansible_ip(target_dir, container_name, host_id=scope_hid)
        if lxc_ip:
            candidates.append(lxc_ip)
    elif not is_lxc:
        from core.remote_ssh import _collect_sudo_host_candidates
        from core.sys_utils import get_local_machine_ips

        for h in _collect_sudo_host_candidates([x for x in (host_ip, ssh_ip) if x], scope=scope):
            if h and h not in candidates:
                candidates.append(h)
        local_ips = set(get_local_machine_ips()) | {"127.0.0.1"}
        if not host_ip or host_ip in local_ips or not scope_hid or scope_hid == "local":
            for lip in sorted(local_ips):
                if lip not in candidates:
                    candidates.append(lip)

    if candidates:
        return any(is_ansible_target_active(c) for c in candidates)

    # Fallback only for LXCs whose inventory IP could not be resolved by name:
    # require explicit Ansible become wrapper markers in COMMAND=.
    if is_lxc:
        cmd_str = str(command or "")
        return "BECOME-SUCCESS-" in cmd_str or "/.ansible/tmp/ansible-tmp-" in cmd_str
    return False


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
