import asyncio
import logging
from typing import Any, Dict, List, Optional, Tuple, Union
import requests
import urllib3
from proxmoxer import ProxmoxAPI
from core.config import settings
from core.runtime_state import record_bot_port


def _record_socket_local_port(sock: Any) -> None:
    """Фиксирует эфемерный локальный порт нового TCP-сокета ProxmoxAPI в recent_bot_ports."""
    if sock is None:
        return
    try:
        sockname = sock.getsockname()
        if sockname and len(sockname) >= 2:
            record_bot_port(sockname[1])
    except Exception:
        pass


class _BotTrackingHTTPConnection(urllib3.connection.HTTPConnection):
    def _new_conn(self):
        sock = super()._new_conn()
        _record_socket_local_port(sock)
        return sock


class _BotTrackingHTTPSConnection(urllib3.connection.HTTPSConnection):
    def _new_conn(self):
        sock = super()._new_conn()
        _record_socket_local_port(sock)
        return sock


class _BotTrackingHTTPConnectionPool(urllib3.connectionpool.HTTPConnectionPool):
    ConnectionCls = _BotTrackingHTTPConnection


class _BotTrackingHTTPSConnectionPool(urllib3.connectionpool.HTTPSConnectionPool):
    ConnectionCls = _BotTrackingHTTPSConnection


class _BotTrackingHTTPAdapter(requests.adapters.HTTPAdapter):
    """HTTPAdapter, регистрирующий локальные порты новых соединений ProxmoxAPI."""

    def init_poolmanager(
        self,
        connections,
        maxsize,
        block=requests.adapters.DEFAULT_POOLBLOCK,
        **pool_kwargs,
    ):
        super().init_poolmanager(connections, maxsize, block=block, **pool_kwargs)
        self.poolmanager.pool_classes_by_scheme = {
            **self.poolmanager.pool_classes_by_scheme,
            "http": _BotTrackingHTTPConnectionPool,
            "https": _BotTrackingHTTPSConnectionPool,
        }


def _attach_bot_port_tracker(proxmox_api: Any) -> None:
    """Подключает трекинг исходящих TCP-портов к requests.Session внутри ProxmoxAPI."""
    try:
        store = getattr(proxmox_api, "_store", None)
        session = store.get("session") if isinstance(store, dict) else None
        if isinstance(session, requests.Session):
            adapter = _BotTrackingHTTPAdapter()
            session.mount("https://", adapter)
            session.mount("http://", adapter)
    except Exception:
        pass


class ProxmoxClient:
    def __init__(self, host_config: Optional[Dict[str, Any]] = None):
        self.proxmox = None
        if host_config is None:
            hosts = settings.get_proxmox_hosts()
            if hosts:
                host_config = hosts[0]
            else:
                host_config = {
                    "id": "local",
                    "name": "Proxmox VE",
                    "host": settings.proxmox_host,
                    "user": settings.proxmox_user,
                    "token_id": settings.proxmox_token_id,
                    "token_secret": settings.proxmox_token_secret,
                    "verify_ssl": settings.proxmox_verify_ssl,
                    "is_local": True,
                    "ssh_server": None,
                }

        self.host_id: str = str(host_config.get("id") or "local")
        self.display_name: str = str(host_config.get("name") or self.host_id)
        self.host: str = str(host_config.get("host") or "")
        self.user: str = str(host_config.get("user") or "root@pam")
        self.is_local: bool = bool(host_config.get("is_local", True))
        self.ssh_server: Optional[Dict[str, Any]] = host_config.get("ssh_server")

        if not self.host:
            logging.warning("proxmox_host_is_not_set_work_with_proxmox")
            return

        token_id = host_config.get("token_id") or ""
        token_secret = host_config.get("token_secret") or ""
        verify_ssl = bool(host_config.get("verify_ssl", False))
        if token_id and token_secret:
            token_name = token_id.split("!")[1] if "!" in token_id else token_id
            try:
                self.proxmox = ProxmoxAPI(
                    self.host,
                    user=self.user,
                    token_name=token_name,
                    token_value=token_secret,
                    verify_ssl=verify_ssl,
                )
                _attach_bot_port_tracker(self.proxmox)
            except Exception as e:
                logging.error(f"error_initializing_proxmox_api: {e}")
                self.proxmox = None
        else:
            logging.error("proxmox_token_id_or_proxmox_token_secret_not_set")

    def get_nodes(self):
        if not self.proxmox:
            return []
        try:
            return self.proxmox.nodes.get()
        except Exception as e:
            logging.error("error_obtaining_nodes_list", e)
            return []

    def get_vms(self, node_name):
        if not self.proxmox:
            return []
        try:
            resources = self.proxmox.cluster.resources.get(type="vm")
            return [res for res in resources if res.get("node") == node_name]
        except Exception as e:
            logging.error("error_obtaining_machines_list", e)
            return []

    def get_all_vms(self) -> List[Dict[str, Any]]:
        """Возвращает все LXC-контейнеры и QEMU ВМ данного Proxmox-хоста."""
        if not self.proxmox:
            return []
        try:
            resources = self.proxmox.cluster.resources.get(type="vm")
            return [res for res in (resources or []) if res.get("type") in ("lxc", "qemu")]
        except Exception as e:
            logging.error("error_obtaining_machines_list", e)
            return []

    def get_all_lxcs(self) -> List[Dict[str, Any]]:
        """Возвращает все LXC-контейнеры данного Proxmox-хоста."""
        return [res for res in self.get_all_vms() if res.get("type") == "lxc"]

    def get_all_qemu_vms(self) -> List[Dict[str, Any]]:
        """Возвращает все QEMU/KVM виртуальные машины данного Proxmox-хоста."""
        return [res for res in self.get_all_vms() if res.get("type") == "qemu"]

    def get_lxc_ip(self, node_name, vm_id):
        if not self.proxmox:
            return None
        try:
            try:
                interfaces = self.proxmox.nodes(node_name).lxc(vm_id).interfaces.get()
                for iface in interfaces:
                    if iface.get("name") != "lo":
                        inet = iface.get("inet")
                        if inet:
                            ip = inet.split("/")[0]
                            if ip and ip != "0.0.0.0":
                                return ip
            except Exception:
                pass

            config = self.proxmox.nodes(node_name).lxc(vm_id).config.get()
            for k, v in config.items():
                if k.startswith("net"):
                    for part in v.split(","):
                        if part.startswith("ip="):
                            ip_val = part.split("=")[1]
                            if "/" in ip_val:
                                ip = ip_val.split("/")[0]
                                if ip and ip != "dhcp" and ip != "manual":
                                    return ip
        except Exception as e:
            logging.error("error_obtaining_ip_for_lxc", vm_id, e)
        return None

    def start_vm(self, node_name, vm_id, is_lxc=False):
        if not self.proxmox:
            return None
        vm_type = "lxc" if is_lxc else "qemu"
        return getattr(self.proxmox.nodes(node_name), vm_type)(vm_id).status.start.post()

    def stop_vm(self, node_name, vm_id, is_lxc=False):
        if not self.proxmox:
            return None
        vm_type = "lxc" if is_lxc else "qemu"
        return getattr(self.proxmox.nodes(node_name), vm_type)(vm_id).status.stop.post()

    def shutdown_vm(self, node_name, vm_id, is_lxc=False):
        if not self.proxmox:
            return None
        vm_type = "lxc" if is_lxc else "qemu"
        return getattr(self.proxmox.nodes(node_name), vm_type)(vm_id).status.shutdown.post()

    def reboot_vm(self, node_name, vm_id, is_lxc=False):
        if not self.proxmox:
            return None
        vm_type = "lxc" if is_lxc else "qemu"
        return getattr(self.proxmox.nodes(node_name), vm_type)(vm_id).status.reboot.post()

    def get_vm_status(self, node_name, vm_id, is_lxc=False):
        if not self.proxmox:
            return {}
        vm_type = "lxc" if is_lxc else "qemu"
        return getattr(self.proxmox.nodes(node_name), vm_type)(vm_id).status.current.get()

    def get_node_status(self, node_name):
        if not self.proxmox:
            return {}
        try:
            return self.proxmox.nodes(node_name).status.get()
        except Exception as e:
            logging.error("error_obtaining_status_for_node", node_name, e)
            return {}

    def reboot_node(self, node_name):
        if not self.proxmox:
            return None
        try:
            return self.proxmox.nodes(node_name).status.post(command="reboot")
        except Exception as e:
            logging.error(f"error_rebooting_node {node_name}: {e}")
            raise

    def clone_vm(self, node_name, vm_id, new_id, new_name, is_lxc=False):
        if not self.proxmox:
            return None
        vm_type = "lxc" if is_lxc else "qemu"
        return getattr(self.proxmox.nodes(node_name), vm_type)(vm_id).clone.post(
            newid=new_id,
            name=new_name,
            full=1,
        )


proxmox = ProxmoxClient()


class ProxmoxManager:
    """Управляет одним или несколькими независимыми (некластеризованными) хостами Proxmox VE."""

    _is_proxmox_manager = True

    def __init__(self, primary_client: Optional[ProxmoxClient] = None):
        self._primary_fallback = primary_client or proxmox
        self._clients: Dict[str, ProxmoxClient] = {}
        self._sig: Any = None
        self.sync_clients()

    def sync_clients(self) -> None:
        hosts = settings.get_proxmox_hosts()
        sig = tuple(
            (
                h.get("id"),
                h.get("name"),
                h.get("host"),
                h.get("user"),
                h.get("token_id"),
                h.get("token_secret"),
                bool(h.get("verify_ssl", False)),
                bool(h.get("is_local", True)),
                h.get("ssh_host"),
                h.get("ssh_port"),
                h.get("ssh_user"),
                h.get("ssh_key"),
            )
            for h in hosts
        )
        if sig == self._sig and self._clients:
            return
        self._sig = sig

        clients: Dict[str, ProxmoxClient] = {}
        if not hosts:
            self._clients = {"local": self._primary_fallback}
            return

        for idx, cfg in enumerate(hosts):
            hid = str(cfg.get("id") or f"pve{idx + 1}")
            # При сохранении совместимости с патчами `modules.proxmox.api.proxmox`
            # используем глобальный `proxmox` для первого хоста, если его параметры совпадают.
            if (
                idx == 0
                and self._primary_fallback is not None
                and cfg.get("host") == self._primary_fallback.host
                and bool(cfg.get("is_local", True)) == self._primary_fallback.is_local
            ):
                self._primary_fallback.host_id = hid
                self._primary_fallback.display_name = str(cfg.get("name") or hid)
                self._primary_fallback.is_local = bool(cfg.get("is_local", True))
                self._primary_fallback.ssh_server = cfg.get("ssh_server")
                clients[hid] = self._primary_fallback
            else:
                clients[hid] = ProxmoxClient(cfg)
        self._clients = clients

    def iter_clients(self) -> List[ProxmoxClient]:
        self.sync_clients()
        return list(self._clients.values())

    def get_primary_client(self) -> Optional[ProxmoxClient]:
        clients = self.iter_clients()
        return clients[0] if clients else self._primary_fallback

    def get_client(self, host_id: Optional[str] = None) -> Optional[ProxmoxClient]:
        self.sync_clients()
        if not host_id or host_id == "local":
            for c in self._clients.values():
                if c.is_local:
                    return c
            if host_id and host_id in self._clients:
                return self._clients[host_id]
            return self.get_primary_client()
        return self._clients.get(host_id)

    def has_multiple_hosts(self) -> bool:
        return len(self.iter_clients()) > 1

    def is_local_host(self, host_id: Optional[str] = None) -> bool:
        if host_id in (None, "", "local"):
            c = self.get_client("local")
            return bool(c.is_local) if c else True
        c = self.get_client(host_id)
        if c is not None:
            return bool(c.is_local)
        return False

    def storage_host_key(self, host_id: Optional[str] = None) -> str:
        """Возвращает ключ хоста для БД/коллбэков ('local' для локального PVE или 'pve@<host_id>')."""
        if self.is_local_host(host_id):
            return "local"
        c = self.get_client(host_id)
        hid = c.host_id if c else str(host_id)
        return f"pve@{hid}"

    def _unit_node_key(self, prefix: str, host_id: Optional[str], vmid: int) -> str:
        v = int(vmid)
        if self.is_local_host(host_id):
            return f"{prefix}_{v}"
        c = self.get_client(host_id)
        hid = c.host_id if c else str(host_id)
        return f"{prefix}@{hid}@{v}"

    def _parse_unit_node_key(self, prefix: str, node_key: str) -> Optional[Tuple[str, int]]:
        at_prefix = f"{prefix}@"
        underscore_prefix = f"{prefix}_"
        if node_key.startswith(at_prefix):
            parts = node_key.split("@")
            if len(parts) == 3 and parts[2].isdigit():
                return parts[1], int(parts[2])
            return None
        if node_key.startswith(underscore_prefix):
            rest = node_key.removeprefix(underscore_prefix)
            if rest.isdigit():
                c = self.get_client("local")
                return (c.host_id if (c and c.is_local) else "local"), int(rest)
        return None

    def lxc_node_key(self, host_id: Optional[str], vmid: int) -> str:
        """Возвращает ключ LXC-контейнера для whitelist/SSH ('lxc_<vmid>' или 'lxc@<host_id>@<vmid>')."""
        return self._unit_node_key("lxc", host_id, vmid)

    def vm_node_key(self, host_id: Optional[str], vmid: int) -> str:
        """Возвращает ключ QEMU ВМ для whitelist ('vm_<vmid>' или 'vm@<host_id>@<vmid>')."""
        return self._unit_node_key("vm", host_id, vmid)

    def state_key(self, host_id: Optional[str], vmid: int) -> Any:
        """Ключ кэша в monitor/state.py (int для local, (host_id, vmid) для удалённых PVE)."""
        v = int(vmid)
        if self.is_local_host(host_id):
            return v
        c = self.get_client(host_id)
        hid = c.host_id if c else str(host_id)
        return (hid, v)

    def trusted_token(self, host_id: Optional[str], vmid: int) -> Union[int, str]:
        """Токен для хранения в БД trusted_vpn_vmids (int для local, '<host_id>:<vmid>' для удалённых PVE)."""
        v = int(vmid)
        if self.is_local_host(host_id):
            return v
        c = self.get_client(host_id)
        hid = c.host_id if c else str(host_id)
        return f"{hid}:{v}"

    def trusted_cb_ref(self, host_id: Optional[str], vmid: int) -> str:
        """Токен для callback_data без двоеточия ('<vmid>' или '<host_id>@<vmid>')."""
        v = int(vmid)
        if self.is_local_host(host_id):
            return str(v)
        c = self.get_client(host_id)
        hid = c.host_id if c else str(host_id)
        return f"{hid}@{v}"

    def parse_trusted_ref(self, raw: Any) -> Tuple[str, int]:
        """Разбирает int, '100', 'pve2:100' или 'pve2@100' в (host_id, vmid)."""
        if isinstance(raw, tuple) and len(raw) == 2:
            return str(raw[0]), int(raw[1])
        s = str(raw).strip()
        if "@" in s:
            hid, v = s.rsplit("@", 1)
            return hid, int(v)
        if ":" in s:
            hid, v = s.rsplit(":", 1)
            return hid, int(v)
        local_client = self.get_client("local")
        local_hid = local_client.host_id if (local_client and local_client.is_local) else "local"
        return local_hid, int(s)

    def parse_lxc_node_key(self, node_key: str) -> Optional[Tuple[str, int]]:
        """Разбирает 'lxc_100' или 'lxc@pve2@100' в (host_id, vmid)."""
        return self._parse_unit_node_key("lxc", node_key)

    def parse_vm_node_key(self, node_key: str) -> Optional[Tuple[str, int]]:
        """Разбирает 'vm_100' или 'vm@pve2@100' в (host_id, vmid)."""
        return self._parse_unit_node_key("vm", node_key)

    def parse_proxmox_unit_key(self, node_key: str) -> Optional[Tuple[str, str, int]]:
        """Разбирает LXC/VM-ключ в ('lxc'|'qemu', host_id, vmid)."""
        parsed_lxc = self.parse_lxc_node_key(node_key)
        if parsed_lxc:
            return "lxc", parsed_lxc[0], parsed_lxc[1]
        parsed_vm = self.parse_vm_node_key(node_key)
        if parsed_vm:
            return "qemu", parsed_vm[0], parsed_vm[1]
        return None

    def parse_host_node_key(self, node_key: str) -> Optional[str]:
        """Разбирает 'local' или 'pve@<host_id>' в host_id."""
        if node_key == "local":
            c = self.get_client("local")
            return c.host_id if c else "local"
        if node_key.startswith("pve@"):
            return node_key.removeprefix("pve@")
        return None

    def make_node_ref(self, host_id: str, node_name: str) -> str:
        """Формирует идентификатор ноды для callback_data ('pve' или '<host_id>:pve')."""
        if not self.has_multiple_hosts() and self.is_local_host(host_id):
            return node_name
        return f"{host_id}:{node_name}"

    def parse_node_ref(self, node_ref: str) -> Tuple[Optional[ProxmoxClient], str]:
        """Разбирает 'node_name' или '<host_id>:<node_name>' в (ProxmoxClient, real_node_name)."""
        if ":" in node_ref:
            hid, real_node = node_ref.split(":", 1)
            return self.get_client(hid), real_node
        return self.get_primary_client(), node_ref

    async def exec_host(
        self,
        host_id: Optional[str],
        cmd_args: List[str],
        timeout: float = 15.0,
        capture_stdout: bool = True,
        capture_stderr: bool = True,
    ) -> Tuple[bool, str, str]:
        """Выполняет argv-команду на указанном хосте Proxmox (локально или по SSH)."""
        client = self.get_client(host_id)
        if client is not None and not client.is_local:
            if not client.ssh_server:
                return False, "", f"SSH is not configured for Proxmox host {client.host_id}"
            from core.remote_ssh import run_remote_ssh_cmd
            return await run_remote_ssh_cmd(client.ssh_server, cmd_args, timeout=timeout)

        from core.sys_utils import run_local_cmd

        rc, out_s, err_s, timed_out = await run_local_cmd(
            cmd_args,
            timeout=timeout,
            capture_stdout=capture_stdout,
            capture_stderr=capture_stderr,
            strip=True,
        )
        if timed_out:
            return False, "", f"Timeout after {timeout}s"
        return rc == 0, out_s, err_s

    async def exec_lxc(self, host_id: Optional[str], vmid: int, cmd_args: List[str], timeout: float = 15.0) -> Tuple[bool, str, str]:
        """Выполняет argv-команду внутри LXC на указанном хосте Proxmox."""
        return await self.exec_host(host_id, ["pct", "exec", str(int(vmid)), "--"] + list(cmd_args), timeout=timeout)

    def resolve_lxc_display_name(
        self,
        host_id: Optional[str],
        vmid: int,
        *,
        default: Optional[str] = None,
        prefer_spectre: bool = False,
        include_host_prefix: bool = False,
        strip_host_prefix: bool = False,
        host_label: Optional[str] = None,
        name_cache: Optional[Dict[Any, str]] = None,
    ) -> Optional[str]:
        """Resolves a human-readable LXC/host name via Spectre panels and lxc_name_cache."""
        v = int(vmid)
        client = self.get_client(host_id)
        hid = client.host_id if client else (host_id or "local")
        effective_label = host_label
        if effective_label is None and client:
            effective_label = client.display_name

        resolved: Optional[str] = None
        if prefer_spectre and v != 0:
            try:
                from core.spectre_client import spectre_manager
                panel = spectre_manager.get_panel_by_vmid(v, host_id=hid)
                if panel and getattr(panel, "name", None):
                    resolved = panel.name
            except Exception:
                pass

        if not resolved:
            if name_cache is None:
                from modules.proxmox.monitor.state import lxc_name_cache
                cache = lxc_name_cache
            else:
                cache = name_cache
            s_key = self.state_key(hid, v)
            resolved = cache.get(s_key)
            if not resolved and self.is_local_host(hid):
                resolved = cache.get(v)

        if not resolved:
            resolved = default

        if resolved and strip_host_prefix and effective_label and isinstance(resolved, str):
            prefix = f"[{effective_label}] "
            if resolved.startswith(prefix):
                resolved = resolved[len(prefix):]

        if (
            resolved
            and include_host_prefix
            and v != 0
            and self.has_multiple_hosts()
            and effective_label
            and isinstance(resolved, str)
            and not resolved.startswith("[")
        ):
            resolved = f"[{effective_label}] {resolved}"

        return resolved


proxmox_manager = ProxmoxManager()
