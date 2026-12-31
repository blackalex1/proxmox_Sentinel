import asyncio
import inspect
import json
import logging
import time
from typing import Any, Dict, List, Optional, Tuple

from core.config import settings
from core.messages.spectre import get_spectre_action_result_line, get_spectre_text
from core.task_registry import spawn_background_task
from .client import SpectrePanelInstance, probe_panel_url, normalize_url, parse_env_content

logger = logging.getLogger(__name__)

_LOG_TAIL_LINES = "500"
_LXC_LOG_PROBE_TTL_SEC = 120.0
_CLASH_SNAPSHOT_TTL_SEC = 2.0
_CLASH_UNAVAILABLE_COOLDOWN_SEC = 60.0
_CLIENT_LOOKUP_HIT_TTL_SEC = 5.0
_CLIENT_LOOKUP_MISS_TTL_SEC = 8.0
_UNIT_CHECK_OK_COOLDOWN_SEC = 5.0
_UNIT_CHECK_FAIL_COOLDOWN_SEC = 60.0
_MAX_LOOKUP_CACHE_ENTRIES = 256
_DOCKER_PANEL_CONTAINERS = ("sentinel-panel", "spectre-panel", "panel")

_LXC_LOG_PROBE_SCRIPT = (
    'echo "__SENTINEL_PROBE_V1__"\n'
    'd=""\n'
    'if command -v docker >/dev/null 2>&1; then\n'
    '  for c in sentinel-panel spectre-panel panel; do\n'
    '    if docker inspect -f "{{.State.Running}}" "$c" 2>/dev/null | grep -q "^true$"; then\n'
    '      d="$c"\n'
    '      printf "D:%s\\n" "$c"\n'
    '      break\n'
    '    fi\n'
    '  done\n'
    'fi\n'
    'for p in "$@"; do\n'
    '  [ -s "$p" ] && printf "H:%s\\n" "$p"\n'
    'done\n'
    'if [ -n "$d" ]; then\n'
    '  docker exec "$d" sh -c \'for p in "$@"; do [ -s "$p" ] && printf "F:%s\\n" "$p"; done\' _ "$@" 2>/dev/null\n'
    'fi\n'
    'if command -v journalctl >/dev/null 2>&1; then\n'
    '  for u in xray hysteria sing-box; do\n'
    '    if [ -n "$(journalctl -u "$u" -n 1 --since "10 minutes ago" --no-pager -q 2>/dev/null)" ]; then\n'
    '      printf "U:%s\\n" "$u"\n'
    '    fi\n'
    '  done\n'
    'fi\n'
    'true\n'
)


def _infer_service_unit(log_path: str) -> Optional[str]:
    """Infers systemd unit name from a candidate proxy log path."""
    low = log_path.lower()
    if "xray" in low:
        return "xray"
    if "hysteria" in low:
        return "hysteria"
    if "sing" in low:
        return "sing-box"
    return None


def _build_candidate_log_paths(panel: SpectrePanelInstance) -> Tuple[List[str], List[str]]:
    """Builds deduplicated Hysteria and Xray/Sing-box candidate log paths for a panel."""
    hysteria_paths = ["/var/log/hysteria.log", "/app/bin/hysteria.log"]
    xray_paths = ["/var/log/xray/access.log", "/var/log/xray/error.log", "/app/bin/xray.log", "/app/bin/singbox.log"]
    if panel.env_path:
        base_dir = panel.env_path.replace("/config/.env", "").rstrip("/")
        hysteria_paths.extend([f"{base_dir}/bin/hysteria.log", f"{base_dir}/hysteria.log"])
        xray_paths.extend([
            f"{base_dir}/bin/xray.log",
            f"{base_dir}/bin/singbox.log",
            f"{base_dir}/xray.log",
            f"{base_dir}/singbox.log",
        ])
    return list(dict.fromkeys(hysteria_paths)), list(dict.fromkeys(xray_paths))


async def _discover_panel_config(run_cmd, candidate_paths: List[str], ip: Optional[str] = None) -> Optional[Tuple[dict, str]]:
    """
    Универсальный процесс поиска файла конфигурации .env на инстансе (LXC или VPS).
    run_cmd - асинхронная функция, принимающая список аргументов команды и возвращающая (success, stdout)
    """
    import aiohttp

    # 1. Поиск через смонтированные тома запущенных Docker-контейнеров панели
    docker_mount_paths = []
    for cname in ["sentinel-panel", "spectre-panel", "panel"]:
        try:
            success_d, stdout_d = await run_cmd([
                "docker", "inspect", cname,
                "--format", "{{range .Mounts}}{{if eq .Destination \"/app/config\"}}{{.Source}}{{end}}{{end}}"
            ])
            if success_d and stdout_d and stdout_d.strip():
                m_path = stdout_d.strip().rstrip('/')
                d_path = f"{m_path}/.env"
                if d_path not in docker_mount_paths:
                    docker_mount_paths.append(d_path)
        except Exception:
            pass

    # 2. Поиск через systemd-сервисы агента и панели
    service_paths = []
    for svc_name in ["sentinel-agent", "spectre-agent", "sentinel-panel", "spectre-panel"]:
        try:
            success_svc, stdout_svc = await run_cmd(["systemctl", "show", "-p", "WorkingDirectory", svc_name])
            if success_svc and stdout_svc:
                svc_out = stdout_svc.strip()
                if svc_out.startswith("WorkingDirectory=") and len(svc_out) > 17:
                    work_dir = svc_out.split("=", 1)[1].strip()
                    if work_dir.endswith("/host") or work_dir.endswith("\\host"):
                        proj_dir = work_dir[:-5]
                    else:
                        proj_dir = work_dir
                    s_path = f"{proj_dir.rstrip('/')}/config/.env"
                    if s_path not in service_paths:
                        service_paths.append(s_path)
        except Exception:
            pass

    # 3. Динамический поиск файлов config/.env с помощью find
    detected_paths = []
    try:
        success_find, stdout_find = await run_cmd([
            "find", "/opt", "/root", "/home", "/app", "/var",
            "-maxdepth", "5", "-name", ".env"
        ])
        if success_find and stdout_find:
            for found_path in stdout_find.splitlines():
                found_path = found_path.strip()
                if found_path.endswith('/config/.env') and found_path not in detected_paths:
                    detected_paths.append(found_path)
    except Exception:
        pass

    # 4. Формируем единый упорядоченный список путей для проверки
    paths_to_check = []
    for p in docker_mount_paths + service_paths + detected_paths + candidate_paths:
        if p and p not in paths_to_check:
            paths_to_check.append(p)

    found_configs: List[Tuple[dict, str]] = []
    seen_keys = set()
    for path in paths_to_check:
        try:
            success, stdout = await run_cmd(["cat", path])
            if success and stdout:
                config = parse_env_content(stdout)
                port = config.get("PANEL_PORT")
                token = config.get("API_TOKEN")
                if port and token:
                    sig = (port, token, config.get("PANEL_SECRET_PATH"))
                    if sig not in seen_keys:
                        seen_keys.add(sig)
                        found_configs.append((config, path))
        except Exception:
            pass

    if not found_configs:
        return None

    # Если кандидатов несколько с разными портами и передан IP, проверяем, какой порт реально отвечает по сети
    unique_ports = {c.get("PANEL_PORT") for c, _ in found_configs if c.get("PANEL_PORT")}
    if ip and len(unique_ports) > 1:
        connector = aiohttp.TCPConnector(ssl=False)
        try:
            async with aiohttp.ClientSession(connector=connector) as session:
                for config, path in found_configs:
                    port = config.get("PANEL_PORT")
                    if not port:
                        continue
                    for proto in ["https", "http"]:
                        try:
                            async with session.get(f"{proto}://{ip}:{port}", timeout=1.0) as resp:
                                if resp.status in (200, 301, 302, 304, 400, 401, 403, 404, 405, 500):
                                    return config, path
                        except Exception:
                            pass
        except Exception:
            pass

    # Возвращаем наиболее приоритетный найденный конфиг
    return found_configs[0]


class SpectreClientManager:
    """
    Менеджер для автоматического поиска и управления панелями Spectre Panel.
    """
    def __init__(self):
        self._panels: Dict[str, SpectrePanelInstance] = {}
        self._lock = asyncio.Lock()
        self._discover_lock = asyncio.Lock()
        self._last_discovery_complete: bool = False
        self._lxc_provider = None
        self._ssh_runner = None
        self._on_panels_discovered = None

    @staticmethod
    def _can_reuse_panel(existing: SpectrePanelInstance, candidate: SpectrePanelInstance) -> bool:
        if getattr(existing, "_closed", False):
            return False
        return (
            existing.url == candidate.url
            and existing.token == candidate.token
            and bool(existing.verify_ssl) == bool(candidate.verify_ssl)
            and existing.source_type == candidate.source_type
            and str(existing.identifier) == str(candidate.identifier)
            and existing.pve_host_id == candidate.pve_host_id
        )

    def has_panels(self) -> bool:
        return bool(self._panels)

    def panel_count(self) -> int:
        return len(self._panels)

    def get_panel(self, key: str) -> Optional[SpectrePanelInstance]:
        return self._panels.get(key)

    def first_panel(self) -> Optional[SpectrePanelInstance]:
        return next(iter(self._panels.values()), None)

    def iter_panels(self) -> List[SpectrePanelInstance]:
        return list(self._panels.values())

    def iter_panel_items(self) -> List[Tuple[str, SpectrePanelInstance]]:
        return list(self._panels.items())

    def iter_panel_keys(self) -> List[str]:
        return list(self._panels.keys())

    def get_lxc_panels(self) -> List[SpectrePanelInstance]:
        return [p for p in self._panels.values() if p.source_type == 'lxc']

    def get_upstream_panels(self, exclude_vps_ip: Optional[str] = None) -> List[SpectrePanelInstance]:
        """Возвращает панели, способные выступать upstream-узлами (LXC + внешние manual, кроме текущего VPS)."""
        exclude_clean = str(exclude_vps_ip).strip().lower() if exclude_vps_ip else ""
        upstream: List[SpectrePanelInstance] = []
        for p in self._panels.values():
            if p.source_type == 'lxc':
                upstream.append(p)
            elif p.source_type == 'manual':
                norm = normalize_url(p.url)
                host = norm[0] if norm else ""
                if exclude_clean and (host == exclude_clean or str(p.identifier).strip().lower() == exclude_clean):
                    continue
                upstream.append(p)
        return upstream

    def find_panel_by_prefix(self, raw: str) -> Tuple[Optional[str], str]:
        """Ищет ключ панели по префиксу `<panel_key>:` в callback-данных и возвращает (key, remainder)."""
        for k in self._panels.keys():
            if raw.startswith(f"{k}:"):
                return k, raw[len(k) + 1:]
        return None, raw

    def set_panels(self, panels: Dict[str, SpectrePanelInstance]) -> None:
        self._panels = dict(panels)

    def set_panel(self, key: str, panel: SpectrePanelInstance) -> None:
        self._panels[key] = panel

    def remove_panel(self, key: str) -> Optional[SpectrePanelInstance]:
        return self._panels.pop(key, None)

    def clear_panels(self) -> None:
        self._panels.clear()

    async def close_all(self) -> None:
        """Закрывает HTTP-сессии всех зарегистрированных панелей."""
        async with self._lock:
            panels = list(self._panels.values())
        await self._close_panel_sessions(panels)

    @staticmethod
    async def _close_panel_sessions(panels: List[SpectrePanelInstance]) -> None:
        coros = [
            p.close()
            for p in panels
            if inspect.iscoroutinefunction(getattr(p, "close", None))
        ]
        if coros:
            await asyncio.gather(*coros, return_exceptions=True)

    @staticmethod
    async def _call_provider(fn, *args):
        if inspect.iscoroutinefunction(fn):
            return await fn(*args)
        return await asyncio.to_thread(fn, *args)

    @staticmethod
    async def _run_exec_with_timeout(cmd: List[str], timeout: float = 15.0) -> Tuple[int, bytes]:
        from core.sys_utils import run_local_cmd

        rc, stdout_b, _, timed_out = await run_local_cmd(
            cmd,
            timeout=timeout,
            capture_stdout=True,
            capture_stderr=False,
            decode=False,
        )
        if timed_out:
            raise asyncio.TimeoutError()
        return rc, stdout_b

    @staticmethod
    def _register_unique_panel(
        new_panels: Dict[str, SpectrePanelInstance],
        key: str,
        panel: SpectrePanelInstance,
    ) -> bool:
        norm_url = normalize_url(panel.url)
        raw_url = panel.url.rstrip('/').lower()
        for ep in new_panels.values():
            norm_ep = normalize_url(ep.url)
            if norm_ep and norm_url and norm_ep == norm_url:
                return False
            if ep.url.rstrip('/').lower() == raw_url:
                return False
        new_panels[key] = panel
        return True

    def override_panels(self, panels: Dict[str, SpectrePanelInstance]):
        """Контекстный менеджер временной подмены панелей (для тестов)."""
        from contextlib import contextmanager

        @contextmanager
        def _ctx():
            prev = dict(self._panels)
            self._panels = dict(panels)
            try:
                yield
            finally:
                self._panels = prev

        return _ctx()

    def configure(self, *, lxc_provider=None, ssh_runner=None, on_panels_discovered=None) -> None:
        """Настраивает внешние адаптеры (Proxmox API, SSH-раннер, хук после обнаружения панелей)."""
        if lxc_provider is not None:
            self._lxc_provider = lxc_provider
        if ssh_runner is not None:
            self._ssh_runner = ssh_runner
        if on_panels_discovered is not None:
            self._on_panels_discovered = on_panels_discovered

    def _get_ssh_runner(self):
        if self._ssh_runner is not None:
            return self._ssh_runner
        from core.remote_ssh import run_remote_ssh_cmd
        return run_remote_ssh_cmd
        
    def _iter_lxc_providers(self) -> List:
        if self._lxc_provider is None:
            return []
        if getattr(self._lxc_provider, "_is_proxmox_manager", False) is True:
            return list(self._lxc_provider.iter_clients())
        return [self._lxc_provider]

    def _resolve_lxc_provider(self, host_id: Optional[str]):
        if self._lxc_provider is None:
            return None
        if getattr(self._lxc_provider, "_is_proxmox_manager", False) is True:
            return self._lxc_provider.get_client(host_id)
        return self._lxc_provider

    async def _run_lxc_provider_cmd(self, provider, vmid: str, cmd: List[str], timeout: float = 15.0) -> Tuple[bool, str]:
        full_cmd = ["pct", "exec", str(vmid), "--"] + list(cmd)
        raw_local = getattr(provider, "is_local", True) if provider is not None else True
        is_local = raw_local if isinstance(raw_local, bool) else True
        raw_ssh = getattr(provider, "ssh_server", None) if provider is not None else None
        ssh_server = raw_ssh if isinstance(raw_ssh, dict) else None
        if not is_local and ssh_server:
            ssh_runner = self._get_ssh_runner()
            success, stdout, _ = await ssh_runner(ssh_server, full_cmd)
            return bool(success), stdout or ""
        try:
            rc, stdout_b = await self._run_exec_with_timeout(full_cmd, timeout=timeout)
            return rc == 0, stdout_b.decode('utf-8', errors='ignore')
        except asyncio.TimeoutError:
            logging.warning(f"LXC command timed out for VMID {vmid}")
            return False, ""

    def get_panel_by_vmid(self, vmid: int, host_id: Optional[str] = None) -> Optional[SpectrePanelInstance]:
        """Возвращает панель, запущенную в LXC с указанным VMID (с учётом host_id при наличии)."""
        target_str = str(vmid)
        if host_id is not None:
            provider = self._resolve_lxc_provider(host_id)
            raw_local = getattr(provider, "is_local", host_id in ("", "local")) if provider else (host_id in ("", "local"))
            canonical_is_local = raw_local if isinstance(raw_local, bool) else (host_id in ("", "local"))
            raw_hid = getattr(provider, "host_id", host_id) if provider else host_id
            canonical_hid = raw_hid if isinstance(raw_hid, str) else host_id
            for p in self._panels.values():
                if p.source_type == 'lxc' and str(p.identifier) == target_str:
                    p_hid = p.pve_host_id
                    if p_hid == host_id or p_hid == canonical_hid or (canonical_is_local and p_hid in (None, "local")):
                        return p
            # При явно заданном host_id не смешиваем панели других известных Proxmox-хостов,
            # разрешаем только fallback к панели без привязки (p_hid is None).
            for p in self._panels.values():
                if p.source_type == 'lxc' and str(p.identifier) == target_str and p.pve_host_id is None:
                    return p
            return None
        for p in self._panels.values():
            if p.source_type == 'lxc' and str(p.identifier) == target_str:
                return p
        return None

    def get_panel_by_manual_id(self, source_id: str) -> Optional[SpectrePanelInstance]:
        """Возвращает вручную заданную панель по identifier, имени или хосту URL."""
        target = str(source_id).strip().lower()
        for p in self._panels.values():
            if p.source_type != 'manual':
                continue
            norm = normalize_url(p.url)
            host = norm[0] if norm else ""
            if target in (
                str(p.identifier or "").strip().lower(),
                str(p.name or "").strip().lower(),
                host,
            ):
                return p
        return None
        
    def get_panel_by_vps_ip(self, ip: str) -> Optional[SpectrePanelInstance]:
        """Возвращает панель, запущенную на удаленном VPS с указанным IP."""
        for p in self._panels.values():
            if p.source_type == 'vps' and str(p.identifier) == str(ip):
                return p
        return None

    def get_panel_by_name(self, name: str) -> Optional[SpectrePanelInstance]:
        """Возвращает панель по её отображаемому имени."""
        for p in self._panels.values():
            if p.name == name:
                return p
        return None

    async def discover_panels(self):
        """
        Производит автоматический поиск Spectre Panel на Proxmox LXC и удаленных VPS.
        """
        async with self._discover_lock:
            logging.info("spectre_discovery_starting_panel_autodiscovery")
            new_panels = {}
            discovery_errors = False
            candidate_paths = [
                "/opt/sentinel-panel/config/.env",
                "/home/alex/sentinel-panel/config/.env",
                "/home/alex/panel/config/.env",
                "/root/sentinel-panel/config/.env",
                "/root/Sentinel-panel/config/.env",
                "/root/panel/config/.env",
                "/home/sentinel-panel/config/.env",
                "/opt/vpn_panel/config/.env",
                "/app/config/.env",
                "/opt/spectre-panel/config/.env",
                "/home/alex/Spectre-panel/config/.env",
                "/root/Spectre-panel/config/.env",
                "/home/spectre-panel/config/.env",
                "/opt/Spectre-panel/config/.env"
            ]

            lxc_providers = self._iter_lxc_providers()
            multi_pve = len(lxc_providers) > 1

            async def discover_lxc_panel(lxc_client, node_name, vm):
                nonlocal discovery_errors
                vmid = vm['vmid']
                raw_hid = getattr(lxc_client, "host_id", "local")
                host_id = raw_hid if isinstance(raw_hid, str) and raw_hid else "local"
                raw_local = getattr(lxc_client, "is_local", True)
                is_local = raw_local if isinstance(raw_local, bool) else True
                raw_label = getattr(lxc_client, "display_name", host_id)
                host_label = raw_label if isinstance(raw_label, str) and raw_label else host_id
                try:
                    async def run_lxc_cmd(cmd: List[str]) -> Tuple[bool, str]:
                        return await self._run_lxc_provider_cmd(lxc_client, str(vmid), cmd, timeout=15.0)

                    ip = await self._call_provider(lxc_client.get_lxc_ip, node_name, vmid)
                    res = await _discover_panel_config(run_lxc_cmd, candidate_paths, ip=ip)
                    if res:
                        config, path = res
                        port = config.get("PANEL_PORT")
                        token = config.get("API_TOKEN")
                        secret_path = config.get("PANEL_SECRET_PATH", "ui")

                        if port and token and ip:
                            url = await probe_panel_url(ip, port)
                            base_name = vm.get('name') or f'LXC {vmid}'
                            panel_name = f"[{host_label}] LXC {vmid} ({base_name})" if multi_pve else f"LXC {vmid} ({base_name})"
                            panel_key = f"lxc_{vmid}" if is_local else f"pve_{host_id}_lxc_{vmid}"
                            panel = SpectrePanelInstance(
                                name=panel_name,
                                url=url,
                                token=token,
                                secret_path=secret_path,
                                source_type="lxc",
                                identifier=str(vmid),
                                env_path=path,
                                verify_ssl=settings.spectre_verify_ssl,
                                pve_host_id=host_id,
                            )
                            if self._register_unique_panel(new_panels, panel_key, panel):
                                logging.info("spectre_discovery_local_panel_found", panel.name, url)
                except Exception as e:
                    discovery_errors = True
                    logging.error("spectre_discovery_error_searching_in_lxc", vmid, e)

            async def discover_vps_panel(server):
                nonlocal discovery_errors
                vps_ip = server['ip']
                try:
                    ssh_runner = self._get_ssh_runner()
                    async def run_vps_cmd(cmd: List[str]) -> Tuple[bool, str]:
                        success, stdout, _ = await ssh_runner(server, cmd)
                        return success, stdout

                    res = await _discover_panel_config(run_vps_cmd, candidate_paths, ip=vps_ip)
                    if res:
                        config, path = res
                        port = config.get("PANEL_PORT")
                        token = config.get("API_TOKEN")
                        secret_path = config.get("PANEL_SECRET_PATH", "ui")

                        if port and token:
                            url = await probe_panel_url(vps_ip, port)
                            panel = SpectrePanelInstance(
                                name=f"VPS {vps_ip}",
                                url=url,
                                token=token,
                                secret_path=secret_path,
                                source_type="vps",
                                identifier=vps_ip,
                                env_path=path,
                                verify_ssl=settings.spectre_verify_ssl,
                            )
                            if self._register_unique_panel(new_panels, f"vps_{vps_ip}", panel):
                                logging.info("spectre_discovery_remote_panel_found", panel.name, url)
                except Exception as e:
                    discovery_errors = True
                    logging.error("spectre_discovery_error_searching_on_remote_vps", vps_ip, e)

            # Собираем все асинхронные задачи поиска
            tasks = []

            # 1. Поиск на LXC-контейнерах всех настроенных хостов Proxmox
            if (settings.proxmox_host or settings.get_proxmox_hosts()) and lxc_providers:
                for lxc_client in lxc_providers:
                    try:
                        nodes = await self._call_provider(lxc_client.get_nodes)
                        for node in (nodes or []):
                            node_name = node['node']
                            vms = await self._call_provider(lxc_client.get_vms, node_name)
                            for vm in (vms or []):
                                if vm.get('type') == 'lxc' and vm.get('status') == 'running':
                                    tasks.append(discover_lxc_panel(lxc_client, node_name, vm))
                    except Exception as e:
                        discovery_errors = True
                        logging.error("spectre_discovery_error_searching_in_proxmox", e)

            # 2. Поиск на удаленных серверах VPS
            remote_servers = settings.get_remote_servers()
            if settings.remote_monitor_enable and remote_servers:
                for server in remote_servers:
                    tasks.append(discover_vps_panel(server))

            # Запускаем все задачи автообнаружения параллельно
            if tasks:
                await asyncio.gather(*tasks)

            # 3. Добавление панелей, настроенных вручную в .env
            manual_panels = settings.get_spectre_panels()
            if manual_panels:
                for idx, p in enumerate(manual_panels):
                    url = p.get("url")
                    token = p.get("token")
                    if url and token:
                        # Пробуем распарсить url и динамически проверить протокол (HTTP/HTTPS)
                        try:
                            from urllib.parse import urlparse
                            parsed = urlparse(url)
                            host = parsed.hostname
                            port = parsed.port
                            if host and port:
                                url = await probe_panel_url(host, str(port))
                        except Exception:
                            pass

                        name = p.get("name", f"Manual Panel {idx+1}")
                        secret_path = p.get("secret_path", "ui")
                        panel = SpectrePanelInstance(
                            name=name,
                            url=url,
                            token=token,
                            secret_path=secret_path,
                            source_type="manual",
                            identifier=str(idx),
                            verify_ssl=settings.spectre_verify_ssl,
                        )
                        if self._register_unique_panel(new_panels, f"manual_{idx}", panel):
                            logging.info("spectre_discovery_manual_panel_added", name, url)

            async with self._lock:
                merged_panels: Dict[str, SpectrePanelInstance] = {}
                reused_ids: set[int] = set()
                for p_key, candidate in new_panels.items():
                    existing = self._panels.get(p_key)
                    if existing is not None and self._can_reuse_panel(existing, candidate):
                        env_changed = existing.env_path != candidate.env_path
                        existing.name = candidate.name
                        existing.secret_path = candidate.secret_path
                        existing.env_path = candidate.env_path
                        if env_changed and isinstance(getattr(existing, "__dict__", {}).get("_runtime_cache"), dict):
                            existing._runtime_cache.pop("lxc_probe", None)
                        merged_panels[p_key] = existing
                        reused_ids.add(id(existing))
                    else:
                        merged_panels[p_key] = candidate

                panels_to_close = [
                    old_p for old_p in self._panels.values()
                    if id(old_p) not in reused_ids
                ]
                self._panels = merged_panels
                self._last_discovery_complete = not discovery_errors

            await self._close_panel_sessions(panels_to_close)
            logging.info("spectre_discovery_autodiscovery_completed_found_panels", len(self._panels))
            if self._panels and self._on_panels_discovered is not None:
                try:
                    spawn_background_task(self._on_panels_discovered(), name="on_panels_discovered")
                except Exception as e:
                    logging.error(f"Error triggering on_panels_discovered hook: {e}")

    async def start_discovery_loop(self):
        """Фоновый периодический запуск поиска новых панелей раз в 5 минут."""
        backoff = 30
        while True:
            try:
                await asyncio.sleep(300)
                await self.discover_panels()
                backoff = 30
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logging.error("spectre_discovery_error_in_autodiscovery_loop", e)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 300)

    # --- Высокоуровневые API для взаимодействия с панелями ---

    @staticmethod
    def _get_panel_cache(panel: Any) -> Dict[str, Any]:
        """Returns a per-panel mutable dict for runtime capability and lookup caching."""
        inst_dict = getattr(panel, "__dict__", None)
        if isinstance(inst_dict, dict):
            cache = inst_dict.get("_runtime_cache")
            if isinstance(cache, dict):
                return cache
            cache = {}
            inst_dict["_runtime_cache"] = cache
            return cache
        return {}

    @staticmethod
    def _can_query_unit(cache: Dict[str, Any], service_unit: str, now: float) -> bool:
        unit_cooldowns = cache.get("unit_cooldowns")
        if not isinstance(unit_cooldowns, dict):
            return True
        return now >= float(unit_cooldowns.get(service_unit, 0.0))

    @staticmethod
    def _mark_unit_checked(cache: Dict[str, Any], service_unit: str, now: float, *, had_output: bool) -> None:
        unit_cooldowns = cache.setdefault("unit_cooldowns", {})
        ttl = _UNIT_CHECK_OK_COOLDOWN_SEC if had_output else _UNIT_CHECK_FAIL_COOLDOWN_SEC
        unit_cooldowns[service_unit] = now + ttl

    @staticmethod
    def _should_read_probed_path(probe: Optional[Dict[str, Any]], path: str, checked_units: set[str]) -> bool:
        if probe is None:
            return True
        if path in probe["host_files"] or path in probe["docker_files"]:
            return True
        unit = _infer_service_unit(path)
        if unit and unit in probe["units"] and unit not in checked_units:
            checked_units.add(unit)
            return True
        return False

    async def _probe_lxc_log_sources(self, panel: SpectrePanelInstance, candidate_paths: List[str]) -> Optional[Dict[str, Any]]:
        """Discovers existing container name, log files, and systemd units on an LXC in a single command."""
        if panel.source_type != 'lxc':
            return None
        cache = self._get_panel_cache(panel)
        now = time.monotonic()
        cached_probe = cache.get("lxc_probe")
        if (
            isinstance(cached_probe, dict)
            and (now - float(cached_probe.get("ts", 0.0))) < _LXC_LOG_PROBE_TTL_SEC
            and set(candidate_paths).issubset(cached_probe.get("paths", set()))
        ):
            return cached_probe

        try:
            provider = self._resolve_lxc_provider(panel.pve_host_id)
            ok, stdout = await self._run_lxc_provider_cmd(
                provider,
                str(panel.identifier),
                ["sh", "-c", _LXC_LOG_PROBE_SCRIPT, "_", *candidate_paths],
                timeout=10.0,
            )
        except Exception as e:
            logging.debug(f"LXC log probe failed for {panel.name}: {e}")
            return None

        if not ok or not stdout or "__SENTINEL_PROBE_V1__" not in stdout:
            return None

        docker_container: Optional[str] = None
        host_files: set[str] = set()
        docker_files: set[str] = set()
        units: set[str] = set()
        for raw_line in stdout.splitlines():
            line = raw_line.strip()
            if line.startswith("D:") and len(line) > 2:
                docker_container = line[2:]
            elif line.startswith("H:") and len(line) > 2:
                host_files.add(line[2:])
            elif line.startswith("F:") and len(line) > 2:
                docker_files.add(line[2:])
            elif line.startswith("U:") and len(line) > 2:
                units.add(line[2:])

        probe = {
            "ts": now,
            "paths": set(candidate_paths),
            "docker_container": docker_container,
            "host_files": host_files,
            "docker_files": docker_files,
            "units": units,
        }
        cache["lxc_probe"] = probe
        if docker_container:
            cache["docker_container"] = docker_container
        return probe

    async def _read_lxc_journalctl(self, provider: Any, panel: SpectrePanelInstance, cache: Dict[str, Any], service_unit: str, now: float) -> List[str]:
        if not self._can_query_unit(cache, service_unit, now):
            return []
        try:
            ok, stdout = await self._run_lxc_provider_cmd(
                provider,
                str(panel.identifier),
                ["journalctl", "-u", service_unit, "-n", _LOG_TAIL_LINES, "--no-pager"],
                timeout=15.0,
            )
            lines = stdout.splitlines() if (ok and stdout) else []
            self._mark_unit_checked(cache, service_unit, now, had_output=bool(lines))
            return lines
        except Exception as e:
            self._mark_unit_checked(cache, service_unit, now, had_output=False)
            logging.debug(f"Journalctl failed for LXC {panel.name} ({service_unit}): {e}")
            return []

    async def _read_log_lines(self, panel: SpectrePanelInstance, log_path: str) -> List[str]:
        lines: List[str] = []
        cache = self._get_panel_cache(panel)
        now = time.monotonic()

        if panel.source_type == 'lxc':
            provider = self._resolve_lxc_provider(panel.pve_host_id)
            probe = cache.get("lxc_probe")
            probe_valid = (
                isinstance(probe, dict)
                and (now - float(probe.get("ts", 0.0))) < _LXC_LOG_PROBE_TTL_SEC
                and log_path in probe.get("paths", set())
            )
            if probe_valid:
                if log_path in probe["host_files"]:
                    try:
                        ok, stdout = await self._run_lxc_provider_cmd(
                            provider, str(panel.identifier), ["tail", "-n", _LOG_TAIL_LINES, log_path], timeout=15.0
                        )
                        if ok and stdout:
                            return stdout.splitlines()
                    except Exception as e:
                        logging.error(f"Failed to read LXC log {log_path} for {panel.name}: {e}")
                if log_path in probe["docker_files"] and probe.get("docker_container"):
                    try:
                        ok, stdout = await self._run_lxc_provider_cmd(
                            provider,
                            str(panel.identifier),
                            ["docker", "exec", probe["docker_container"], "tail", "-n", _LOG_TAIL_LINES, log_path],
                            timeout=15.0,
                        )
                        if ok and stdout:
                            return stdout.splitlines()
                    except Exception as e:
                        logging.debug(f"Docker exec ({probe['docker_container']}) failed for LXC {panel.name}: {e}")
                service_unit = _infer_service_unit(log_path)
                if service_unit and service_unit in probe["units"]:
                    return await self._read_lxc_journalctl(provider, panel, cache, service_unit, now)
                return []

            try:
                ok, stdout = await self._run_lxc_provider_cmd(
                    provider, str(panel.identifier), ["tail", "-n", _LOG_TAIL_LINES, log_path], timeout=15.0
                )
                if ok and stdout:
                    lines = stdout.splitlines()
            except Exception as e:
                logging.error(f"Failed to read LXC log {log_path} for {panel.name}: {e}")

            # Docker exec inside panel container on LXC (cached container or fallback probe list)
            if not lines:
                known_container = cache.get("docker_container")
                containers = (known_container,) if known_container else _DOCKER_PANEL_CONTAINERS
                for container_name in containers:
                    try:
                        ok, stdout = await self._run_lxc_provider_cmd(
                            provider,
                            str(panel.identifier),
                            ["docker", "exec", container_name, "tail", "-n", _LOG_TAIL_LINES, log_path],
                            timeout=15.0,
                        )
                        if ok and stdout:
                            cache["docker_container"] = container_name
                            lines = stdout.splitlines()
                            break
                    except Exception as e:
                        logging.debug(f"Docker exec ({container_name}) failed for LXC {panel.name}: {e}")

            # journalctl for systemd services (deduplicated per unit via cooldown)
            if not lines:
                service_unit = _infer_service_unit(log_path)
                if service_unit:
                    lines = await self._read_lxc_journalctl(provider, panel, cache, service_unit, now)

        elif panel.source_type == 'vps':
            server = settings.find_remote_server(panel.identifier)
            if server:
                try:
                    ssh_runner = self._get_ssh_runner()
                    success, stdout, _ = await ssh_runner(server, ["tail", "-n", _LOG_TAIL_LINES, log_path])
                    if success and stdout:
                        lines = stdout.splitlines()
                    else:
                        d_success, d_stdout, _ = await ssh_runner(
                            server,
                            [
                                f"docker exec sentinel-panel tail -n {_LOG_TAIL_LINES} {log_path} 2>/dev/null "
                                f"|| docker exec spectre-panel tail -n {_LOG_TAIL_LINES} {log_path}"
                            ],
                        )
                        if d_success and d_stdout:
                            lines = d_stdout.splitlines()
                        else:
                            service_unit = _infer_service_unit(log_path)
                            if service_unit and self._can_query_unit(cache, service_unit, now):
                                j_success, j_stdout, _ = await ssh_runner(
                                    server, [f"journalctl -u {service_unit} -n {_LOG_TAIL_LINES} --no-pager"]
                                )
                                lines = j_stdout.splitlines() if (j_success and j_stdout) else []
                                self._mark_unit_checked(cache, service_unit, now, had_output=bool(lines))
                except Exception as e:
                    logging.error(f"Failed to read remote VPS log {log_path} for {panel.name}: {e}")
        return lines

    async def _query_clash_api_client(
        self,
        panel: SpectrePanelInstance,
        client_ip: Optional[str],
        dst_ip: Optional[str],
        port: int,
        *,
        use_cache: bool = True,
    ) -> Optional[Tuple[str, str, Optional[str], Optional[str]]]:
        """Queries Sing-box Clash API (127.0.0.1:9090/connections) inside an LXC panel."""
        if panel.source_type != 'lxc':
            return None
        cache = self._get_panel_cache(panel)
        now = time.monotonic()
        if use_cache and now < float(cache.get("clash_unavailable_until", 0.0)):
            return None

        clash_data: Optional[Dict[str, Any]] = None
        snap = cache.get("clash_snapshot")
        if use_cache and isinstance(snap, tuple) and len(snap) == 2 and (now - float(snap[0])) < _CLASH_SNAPSHOT_TTL_SEC:
            clash_data = snap[1]

        if clash_data is None:
            try:
                provider = self._resolve_lxc_provider(panel.pve_host_id)
                ok_clash, stdout_clash = await self._run_lxc_provider_cmd(
                    provider,
                    str(panel.identifier),
                    ["curl", "-s", "--max-time", "1", "http://127.0.0.1:9090/connections"],
                    timeout=5.0,
                )
            except Exception as e:
                logging.debug(f"Clash API query error for LXC {panel.name}: {e}")
                return None

            if not ok_clash or not stdout_clash:
                cache["clash_unavailable_until"] = now + _CLASH_UNAVAILABLE_COOLDOWN_SEC
                return None

            try:
                parsed = json.loads(stdout_clash)
            except Exception as e:
                logging.debug(f"Clash API JSON parse error for LXC {panel.name}: {e}")
                cache["clash_unavailable_until"] = now + _CLASH_UNAVAILABLE_COOLDOWN_SEC
                return None

            if not isinstance(parsed, dict):
                return None
            clash_data = parsed
            cache.pop("clash_unavailable_until", None)
            cache["clash_snapshot"] = (now, clash_data)

        conns = clash_data.get("connections") or []
        domain_candidates = []
        for conn in conns:
            if not isinstance(conn, dict):
                continue
            meta = conn.get("metadata", {}) or {}
            c_dpt = meta.get("destinationPort")
            if str(c_dpt) != str(port):
                continue
            meta_ip = str(meta.get("destinationIP") or "").strip()
            meta_host = str(meta.get("host") or "").strip()
            user = meta.get("inboundUser") or meta.get("user") or conn.get("user")
            if not user:
                continue
            if not dst_ip or meta_ip == dst_ip or meta_host == dst_ip:
                return user, "singbox", meta.get("sourceIP", client_ip), meta.get("inboundTag", "sing-box")
            if meta_host and "." in meta_host:
                domain_candidates.append((meta_host, user, meta.get("sourceIP", client_ip), meta.get("inboundTag", "sing-box")))
        if dst_ip and domain_candidates:
            import socket
            checked: dict[str, set[str]] = {}
            for d_host, d_user, d_src, d_tag in domain_candidates[:16]:
                key = d_host.lower()
                if key not in checked:
                    try:
                        infos = await asyncio.to_thread(socket.getaddrinfo, d_host, None)
                        checked[key] = {info[4][0] for info in infos if info and len(info) > 4}
                    except Exception:
                        checked[key] = set()
                if dst_ip in checked[key]:
                    return d_user, "singbox", d_src, d_tag
        return None

    async def _get_client_from_panel_logs(
        self,
        panel: SpectrePanelInstance,
        client_ip: Optional[str],
        dst_ip: Optional[str],
        port: int,
        *,
        use_cache: bool = True,
    ) -> Optional[Tuple[str, str, Optional[str], Optional[str]]]:
        cache = self._get_panel_cache(panel)
        lookup_cache: Dict[Tuple[str, str, int], Tuple[float, Optional[Tuple[str, str, Optional[str], Optional[str]]]]] = cache.setdefault("client_lookup", {})
        lookup_key = (str(client_ip or ""), str(dst_ip or ""), int(port))
        now = time.monotonic()

        if use_cache:
            cached_entry = lookup_cache.get(lookup_key)
            if cached_entry is not None:
                exp_ts, cached_res = cached_entry
                if now < exp_ts:
                    return cached_res
                lookup_cache.pop(lookup_key, None)

        def _store_lookup(result: Optional[Tuple[str, str, Optional[str], Optional[str]]]) -> Optional[Tuple[str, str, Optional[str], Optional[str]]]:
            ts_now = time.monotonic()
            stale_keys = [k for k, (exp, _) in lookup_cache.items() if ts_now >= exp]
            for k in stale_keys:
                lookup_cache.pop(k, None)
            while len(lookup_cache) >= _MAX_LOOKUP_CACHE_ENTRIES:
                lookup_cache.pop(next(iter(lookup_cache)), None)
            ttl = _CLIENT_LOOKUP_HIT_TTL_SEC if result is not None else _CLIENT_LOOKUP_MISS_TTL_SEC
            lookup_cache[lookup_key] = (ts_now + ttl, result)
            return result

        # 0. Сначала опрашиваем сам быстрый API панели
        try:
            success, res_api = await panel.request("GET", "/api/security/client-by-connection", params={"client_ip": client_ip or "", "dst_ip": dst_ip or "", "port": port})
            if success and isinstance(res_api, dict) and res_api.get("success") and res_api.get("email"):
                email = res_api.get("email")
                source = res_api.get("source", "proxy")
                real_client_ip = res_api.get("client_ip", client_ip)
                return _store_lookup((email, source, real_client_ip, source))
        except Exception as e:
            logging.debug(f"API client-by-connection fallback for {panel.name}: {e}")

        # 1. Быстрый опрос Clash API (активные соединения sing-box на LXC, до перебора файлов/journalctl)
        if panel.source_type == 'lxc':
            clash_res = await self._query_clash_api_client(panel, client_ip, dst_ip, port, use_cache=use_cache)
            if clash_res:
                return _store_lookup(clash_res)

        from .log_parser import find_email_in_hysteria_log, find_client_ip_for_email_in_hysteria_log, find_email_and_ip_in_xray_log

        hysteria_paths, xray_paths = _build_candidate_log_paths(panel)
        probe = None
        if panel.source_type == 'lxc' and "_read_log_lines" not in self.__dict__:
            probe = await self._probe_lxc_log_sources(panel, hysteria_paths + xray_paths)
        checked_units: set[str] = set()

        # 2. Hysteria logs search
        for path in hysteria_paths:
            if not self._should_read_probed_path(probe, path, checked_units):
                continue
            lines = await self._read_log_lines(panel, path)
            if lines:
                email = find_email_in_hysteria_log(lines, dst_ip, port, max_age_sec=45)
                if email:
                    real_client_ip = find_client_ip_for_email_in_hysteria_log(lines, email, max_age_sec=45)
                    return _store_lookup((email, "hysteria", real_client_ip, "Hysteria2"))

        # 3. Xray / Singbox logs search
        for path in xray_paths:
            if not self._should_read_probed_path(probe, path, checked_units):
                continue
            lines = await self._read_log_lines(panel, path)
            if lines:
                res = find_email_and_ip_in_xray_log(lines, client_ip, dst_ip, port, max_age_sec=45)
                if res:
                    email, ip, inbound_tag = res
                    return _store_lookup((email, "xray", ip, inbound_tag))

        return _store_lookup(None)

    async def get_client_by_connection(
        self,
        client_ip: Optional[str],
        dst_ip: Optional[str],
        port: int,
        source_type: str,
        source_id: str,
        strict_target_only: bool = False,
        use_cache: bool = True,
    ) -> Optional[Tuple[str, SpectrePanelInstance, str, Optional[str], Optional[str]]]:
        """
        Ищет email клиента, парся логи Xray/Hysteria напрямую на стороне бота.
        Возвращает кортеж (email, panel, source, real_client_ip, inbound_tag) или None.
        Если strict_target_only=True, ищет строго на указанной панели без fallback на другие узлы.
        """
        panel = None
        if source_type == 'lxc':
            src_str = str(source_id)
            if ":" in src_str:
                hid, vid_str = src_str.rsplit(":", 1)
                if vid_str.isdigit():
                    panel = self.get_panel_by_vmid(int(vid_str), host_id=hid)
            elif src_str.isdigit():
                panel = self.get_panel_by_vmid(int(src_str))
        elif source_type == 'vps':
            panel = self.get_panel_by_vps_ip(source_id)
        elif source_type == 'manual':
            panel = self.get_panel_by_manual_id(source_id)

        # 1. Сначала опрашиваем целевую панель, на которой зафиксировано событие
        if panel:
            res = await self._get_client_from_panel_logs(panel, client_ip, dst_ip, port, use_cache=use_cache)
            if res:
                email, source, real_client_ip, inbound_tag = res
                return email, panel, source, real_client_ip, inbound_tag

        if strict_target_only:
            return None

        # 2. Резервный поиск (Fallback): опрашиваем все остальные панели.
        for p in self._panels.values():
            if panel and (
                p is panel
                or (
                    p.name == panel.name
                    and p.pve_host_id == panel.pve_host_id
                    and str(p.identifier) == str(panel.identifier)
                )
            ):
                continue
            res = await self._get_client_from_panel_logs(p, client_ip, dst_ip, port, use_cache=use_cache)
            if res:
                email, source, real_client_ip, inbound_tag = res
                return email, p, source, real_client_ip, inbound_tag

        return None


    async def _broadcast_client_toggle(self, endpoint: str, email: str) -> List[Tuple[str, bool, str]]:
        """Executes a client enable/disable request across all discovered panels."""
        results = []
        conn_err = get_spectre_text("mgr_connection_error")
        for p in self._panels.values():
            success, res = await p.request("POST", endpoint, data={"email": email})
            is_dict = isinstance(res, dict)
            msg = res.get("msg", "OK" if success else conn_err) if is_dict else str(res or conn_err)
            ok = bool(success and is_dict and res.get("success", False))
            results.append((p.name, ok, msg))
        return results

    async def disable_client_everywhere(self, email: str) -> List[Tuple[str, bool, str]]:
        """
        Блокирует клиента и сбрасывает сессии на ВСЕХ обнаруженных панелях.
        Возвращает список результатов: (имя_панели, успешно_ли, сообщение)
        """
        return await self._broadcast_client_toggle("/api/security/disable-client", email)

    async def enable_client_everywhere(self, email: str) -> List[Tuple[str, bool, str]]:
        """
        Разблокирует клиента на ВСЕХ обнаруженных панелях.
        Возвращает список результатов: (имя_панели, успешно_ли, сообщение)
        """
        return await self._broadcast_client_toggle("/api/security/enable-client", email)

    async def search_client_all(self, key: str) -> List[dict]:
        """
        Ищет клиента на всех панелях.
        """
        results = []
        for p in self._panels.values():
            success, res = await p.request("GET", "/api/security/search-client", params={"key": key})
            if success and isinstance(res, dict) and res.get("success"):
                for item in res.get("clients", []) or []:
                    if not isinstance(item, dict):
                        continue
                    item["panel_name"] = p.name
                    item["panel_url"] = p.url
                    item["panel_secret"] = p.secret_path
                    results.append(item)
        return results

    async def report_investigation_to_master(self, action: str, culprit_email: str, 
                                              tunnel_email: str, details: str):
        """
        Просит каждую свою панель переслать отчёт о расследовании мастер-панели.
        Панели без node_config.json (не слейвы) вернут reported=false и будут пропущены.
        Первая панель-слейв, успешно отправившая отчёт, прерывает цикл.
        """
        for p in self._panels.values():
            try:
                success, res = await p.request("POST", "/api/security/report-to-master", json={
                    "action": action,
                    "client_email": culprit_email,
                    "tunnel_email": tunnel_email,
                    "details": details
                })
                if success and isinstance(res, dict) and res.get("reported"):
                    logging.info("spectre_panel_forwarded_investigation_report_to_master", p.name)
                    return True
                elif success and isinstance(res, dict) and not res.get("reported"):
                    logging.debug("spectre_panel_is_not_a_slave_skipping", p.name)
            except Exception as e:
                logging.error("spectre_error_sending_report_via", p.name, e)
        
        logging.debug("spectre_no_panels_slaves_report_not")
        return False

    def parse_action_results(self, results: List[Tuple[str, bool, str]], action: str = "generic") -> Tuple[bool, List[str]]:
        """
        Разбирает результаты блокировки/разблокировки клиента на панелях.
        Учитывает, что клиент может отсутствовать на некоторых панелях (no-op/не найден),
        что не является ошибкой для общего результата, если на других панелях всё успешно.
        """
        success_count = 0
        not_found_count = 0
        failure_count = 0
        
        formatted_details = []
        
        for panel_name, success, msg in results:
            msg_lower = msg.lower()
            is_not_found = "not found" in msg_lower or "не найден" in msg_lower
            
            if success:
                success_count += 1
                formatted_details.append(
                    get_spectre_action_result_line(panel_name, "success", action=action, msg=msg)
                )
            elif is_not_found:
                not_found_count += 1
                formatted_details.append(
                    get_spectre_action_result_line(panel_name, "missing", action=action, msg=msg)
                )
            else:
                failure_count += 1
                formatted_details.append(
                    get_spectre_action_result_line(panel_name, "error", action=action, msg=msg)
                )
                
        # Общий успех: хотя бы один реальный успех и отсутствие реальных ошибок
        overall_success = (success_count > 0) and (failure_count == 0)
        
        # Если ни одна панель не вернула успех, но были "не найдены"
        if success_count == 0 and failure_count == 0 and not_found_count > 0:
            overall_success = False
            
        return overall_success, formatted_details

    async def reset_panel_admin_password(
        self,
        panel: SpectrePanelInstance,
        username: str,
        timeout: float = 20.0,
    ) -> Tuple[str, Optional[str], str]:
        """
        Сбрасывает пароль администратора панели Spectre через LXC или SSH VPS.
        Возвращает кортеж `(status, new_password, error_msg)`, где `status` ∈
        `{'ok', 'unsupported', 'not_found', 'error'}`.
        """
        if panel.source_type not in ("lxc", "vps"):
            return "unsupported", None, ""

        import secrets
        import string

        alphabet = string.ascii_letters + string.digits + "!@#$%&*+?="
        new_pwd = "".join(secrets.choice(alphabet) for _ in range(16))

        u_json = json.dumps(username)
        p_json = json.dumps(new_pwd)
        py_cmd = (
            "from backend.database.crud.auth import update_admin_password; "
            f"import sys; sys.exit(0 if update_admin_password({u_json}, {p_json}) else 1)"
        )
        docker_cmd = ["docker", "exec", "spectre-panel", "python", "-c", py_cmd]

        if panel.source_type == "lxc":
            provider = self._resolve_lxc_provider(panel.pve_host_id)
            ok, out = await self._run_lxc_provider_cmd(
                provider, str(panel.identifier), docker_cmd, timeout=timeout
            )
            if ok:
                return "ok", new_pwd, ""
            return "error", None, out or "LXC command failed"

        server_cfg = settings.find_remote_server(panel.identifier)
        if not server_cfg:
            return "not_found", None, ""
        ssh_runner = self._get_ssh_runner()
        ssh_ok, _stdout, stderr = await ssh_runner(server_cfg, docker_cmd)
        if ssh_ok:
            return "ok", new_pwd, ""
        return "error", None, (stderr or "").strip() or "SSH execution failed"


spectre_manager = SpectreClientManager()
sentinel_manager = spectre_manager
