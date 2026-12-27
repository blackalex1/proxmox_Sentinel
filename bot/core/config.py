import os
import sys
import logging
from typing import List, Dict, Any, Optional
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, field_validator, model_validator, AliasChoices, ValidationInfo
from core.env_utils import ensure_utf8_env

DEFAULT_SENSITIVE_PORTS: List[int] = [22, 23, 3389, 3306, 5432, 27017, 6379, 8006]

# Определяем базовую директорию проекта (папка bot/)
base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
env_path = os.path.join(base_dir, 'config', '.env')


def resolve_config_path(key_path: str) -> str:
    """Разрешает относительный путь к конфигу/ключу относительно base_dir или config/."""
    if not key_path or os.path.isabs(key_path):
        return key_path
    candidate = os.path.abspath(os.path.join(base_dir, key_path))
    if not os.path.exists(candidate):
        config_candidate = os.path.abspath(os.path.join(base_dir, 'config', key_path))
        if os.path.exists(config_candidate):
            return config_candidate
    return candidate


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=env_path,
        env_file_encoding='utf-8-sig',
        extra='ignore'
    )

    bot_token: str = Field(validation_alias='BOT_TOKEN')
    admin_ids: List[int] | str = Field(default_factory=list, validation_alias='ADMIN_IDS')
    bot_language: str = Field(default='en', validation_alias='BOT_LANGUAGE')
    enable_custom_emoji_buttons: bool = Field(default=True, validation_alias='ENABLE_CUSTOM_EMOJI_BUTTONS')
    log_level: str = Field(default='DEBUG', validation_alias='LOG_LEVEL')

    # Proxmox настройки (одиночный хост или список PROXMOX_HOSTS_JSON)
    proxmox_host: str = Field(default='', validation_alias='PROXMOX_HOST')
    proxmox_user: str = Field(default='', validation_alias='PROXMOX_USER')
    proxmox_token_id: str = Field(default='', validation_alias='PROXMOX_TOKEN_ID')
    proxmox_token_secret: str = Field(default='', validation_alias='PROXMOX_TOKEN_SECRET')
    proxmox_verify_ssl: bool = Field(default=False, validation_alias='PROXMOX_VERIFY_SSL')
    proxmox_hosts_json: str = Field(default='', validation_alias='PROXMOX_HOSTS_JSON')
    proxmox_hosts: List[Dict[str, Any]] = []


    # Ansible настройки
    ansible_playbooks_dir: str = Field(default='', validation_alias='ANSIBLE_PLAYBOOKS_DIR')

    # Прокси соединения для Telegram (http:// или socks5://)
    proxy_url: str = Field(default='', validation_alias='PROXY_URL')

    # Альтернативный Bot API сервер (например, приватный реверс-прокси на Cloudflare Workers)
    telegram_api_server: str = Field(default='', validation_alias='TELEGRAM_API_SERVER')

    # Включение автоматической ротации бесплатных SOCKS5/VPN прокси при сбое основного прокси
    enable_free_proxy_rotation: bool = Field(default=False, validation_alias='ENABLE_FREE_PROXY_ROTATION')
    proxy_cache_refresh_interval: int = Field(default=3600, validation_alias='PROXY_CACHE_REFRESH_INTERVAL')

    # Доверенные IP-адреса администраторов
    trusted_admin_ips: List[str] | str = Field(default_factory=list, validation_alias='TRUSTED_ADMIN_IPS')

    # LXC Мониторинг настройки
    monitor_lxc_cpu: int = Field(default=90, validation_alias='MONITOR_LXC_CPU')
    monitor_lxc_ram: int = Field(default=90, validation_alias='MONITOR_LXC_RAM')
    monitor_lxc_disk: int = Field(default=90, validation_alias='MONITOR_LXC_DISK')

    monitor_lxc_ports_whitelist: List[int] | str = Field(default_factory=list, validation_alias='MONITOR_LXC_PORTS_WHITELIST')
    monitor_lxc_ports_sensitive: List[int] | str = Field(
        default_factory=lambda: list(DEFAULT_SENSITIVE_PORTS),
        validation_alias='MONITOR_LXC_PORTS_SENSITIVE'
    )

    # VPN настройки
    monitor_lxc_vpn_ports: List[int] | str = Field(default_factory=list, validation_alias='MONITOR_LXC_VPN_PORTS')

    # Дополнительные настройки уведомлений VPN
    vpn_offline_timeout: int = Field(default=1800, validation_alias='VPN_OFFLINE_TIMEOUT')
    vpn_ignore_users: List[str] | str = Field(default_factory=list, validation_alias='VPN_IGNORE_USERS')
    alert_vpn_client_unusual_ports: bool = Field(default=False, validation_alias='ALERT_VPN_CLIENT_UNUSUAL_PORTS')
    vpn_alert_debounce_sec: float = Field(default=3.0, validation_alias='VPN_ALERT_DEBOUNCE_SEC')
    vpn_new_ip_cooldown_sec: int = Field(default=3600, validation_alias='VPN_NEW_IP_COOLDOWN_SEC')

    # Мониторинг удаленного сервера (Target VPS)
    remote_monitor_enable: bool = Field(default=False, validation_alias='REMOTE_MONITOR_ENABLE')
    remote_monitor_suspicious_outbound: bool = Field(default=False, validation_alias='REMOTE_MONITOR_SUSPICIOUS_OUTBOUND')
    remote_alert_inbound_sensitive: bool = Field(default=False, validation_alias='REMOTE_ALERT_INBOUND_SENSITIVE')
    remote_monitor_ignore_keys: List[str] | str = Field(default=['bot@bot'], validation_alias='REMOTE_MONITOR_IGNORE_KEYS')
    remote_monitor_ignore_ips: List[str] | str = Field(default_factory=list, validation_alias='REMOTE_MONITOR_IGNORE_IPS')

    # Уведомления о выполнении sudo-команд (Хост PVE, LXC, VPS) и неудачных входах SSH
    alert_sudo_execute: bool = Field(default=True, validation_alias='ALERT_SUDO_EXECUTE')
    sudo_ignore_users: List[str] | str = Field(default_factory=list, validation_alias='SUDO_IGNORE_USERS')
    alert_ssh_failed_auth: bool = Field(default=False, validation_alias='ALERT_SSH_FAILED_AUTH')

    # Потоковый SecurityPipeline в Go-ядре sentinel_core для локального трафика Proxmox VE
    core_pipeline_local_traffic: bool = Field(default=True, validation_alias='CORE_PIPELINE_LOCAL_TRAFFIC')

    # Белый список процессов IPS
    ips_process_whitelist: List[str] | str = Field(default_factory=list, validation_alias='IPS_PROCESS_WHITELIST')

    # Белый список LXC контейнеров для IPS (им разрешены любые исходящие соединения)
    ips_lxc_whitelist: List[int] | str = Field(default_factory=list, validation_alias='IPS_LXC_WHITELIST')

    # Временный белый список командной строки процессов (для авто-тестов)
    ips_temp_whitelist_cmdline: str = Field(default='', validation_alias='IPS_TEMP_WHITELIST_CMDLINE')

    # Мониторинг роутера через SSH conntrack/iptables
    router_monitor_enable: bool = Field(default=False, validation_alias='ROUTER_MONITOR_ENABLE')
    router_monitor_mode: str = Field(default='conntrack', validation_alias='ROUTER_MONITOR_MODE')
    router_auto_ban: bool = Field(default=False, validation_alias='ROUTER_AUTO_BAN')
    router_max_violations: int = Field(default=3, validation_alias='ROUTER_MAX_VIOLATIONS')
    router_scan_limit: int = Field(default=3, validation_alias='ROUTER_SCAN_LIMIT')
    router_burst_limit_1m: int = Field(default=10, validation_alias='ROUTER_BURST_LIMIT_1M')
    router_burst_limit_3m: int = Field(default=15, validation_alias='ROUTER_BURST_LIMIT_3M')
    router_max_attempts_per_target: int = Field(default=5, validation_alias='ROUTER_MAX_ATTEMPTS_PER_TARGET')
    router_window_minutes: int = Field(default=10, validation_alias='ROUTER_WINDOW_MINUTES')
    router_sensitive_ports: str = Field(default='22,8006,2222,3389', validation_alias='ROUTER_SENSITIVE_PORTS')


    # Настройки SSH и API для роутера
    router_ssh_host: str = Field(default='192.168.1.1', validation_alias='ROUTER_SSH_HOST')
    router_ssh_port: int = Field(default=22, validation_alias='ROUTER_SSH_PORT')
    router_ssh_user: str = Field(default='root', validation_alias='ROUTER_SSH_USER')
    router_ssh_password: str = Field(default='', validation_alias='ROUTER_SSH_PASSWORD')
    router_ssh_key: str = Field(default='config/id_rsa_router', validation_alias='ROUTER_SSH_KEY')
    router_type: str = Field(default='openwrt', validation_alias='ROUTER_TYPE')
    router_gateway_ip: str = Field(default='', validation_alias='ROUTER_GATEWAY_IP')
    ssh_known_hosts: str = Field(default='', validation_alias='SSH_KNOWN_HOSTS')

    # Настройки OPNsense REST API (для ROUTER_TYPE=opnsense)
    opnsense_api_url: str = Field(default='', validation_alias='OPNSENSE_API_URL')
    opnsense_api_key: str = Field(default='', validation_alias='OPNSENSE_API_KEY')
    opnsense_api_secret: str = Field(default='', validation_alias='OPNSENSE_API_SECRET')
    opnsense_verify_ssl: bool = Field(default=False, validation_alias='OPNSENSE_VERIFY_SSL')
    opnsense_ban_alias: str = Field(default='sentinel_blocked_ips', validation_alias='OPNSENSE_BAN_ALIAS')
    opnsense_lan_interface: str = Field(default='lan', validation_alias='OPNSENSE_LAN_INTERFACE')
    opnsense_transit_interfaces: List[str] | str = Field(default_factory=list, validation_alias='OPNSENSE_TRANSIT_INTERFACES')
    opnsense_transit_direction: str = Field(default='any', validation_alias='OPNSENSE_TRANSIT_DIRECTION')
    opnsense_port_block_sequence: str = Field(default='9', validation_alias='OPNSENSE_PORT_BLOCK_SEQUENCE')
    opnsense_ignored_actions: List[str] | str = Field(default='reject', validation_alias='OPNSENSE_IGNORED_ACTIONS')
    opnsense_syslog_host: str = Field(default='0.0.0.0', validation_alias='OPNSENSE_SYSLOG_HOST')
    opnsense_syslog_port: int = Field(default=5514, validation_alias='OPNSENSE_SYSLOG_PORT')
    opnsense_syslog_allowed_ips: List[str] | str = Field(default_factory=list, validation_alias='OPNSENSE_SYSLOG_ALLOWED_IPS')

    # Параметры удаленных серверов
    # Параметры удаленных серверов
    remote_server_ip: str = Field(default='', validation_alias='REMOTE_SERVER_IP')
    remote_server_user: str = Field(default='root', validation_alias='REMOTE_SERVER_USER')
    remote_server_ssh_key: str = Field(default='config/id_rsa_remote', validation_alias='REMOTE_SERVER_SSH_KEY')
    remote_server_sudo: Optional[bool] = Field(default=None, validation_alias='REMOTE_SERVER_SUDO')

    # Сгенерированные сервера
    remote_servers: List[Dict[str, Any]] = Field(default_factory=list)

    # Ручные настройки панелей Sentinel Panel
    spectre_panels_json: str = Field(default='[]', validation_alias=AliasChoices('SENTINEL_PANELS', 'SPECTRE_PANELS'))
    spectre_verify_ssl: bool = Field(default=False, validation_alias='SPECTRE_VERIFY_SSL')
    spectre_panels: List[Dict[str, str]] = Field(default_factory=list, validation_alias='SPECTRE_PANELS_LIST_DUMMY')

    @property
    def sentinel_panels(self) -> List[Dict[str, str]]:
        """Алиас для spectre_panels."""
        return self.spectre_panels

    def get_ansible_playbooks_dir(self) -> str:
        """Возвращает директорию плейбуков Ansible."""
        return self.ansible_playbooks_dir or os.path.join(base_dir, 'ansible')

    def get_admin_ids(self) -> List[int]:
        if isinstance(self.admin_ids, list):
            return list(self.admin_ids)
        if isinstance(self.admin_ids, str):
            return [int(i.strip()) for i in self.admin_ids.split(',') if i.strip().isdigit()]
        return []

    def has_admins(self) -> bool:
        return bool(self.get_admin_ids())

    def is_admin(self, user_id: int) -> bool:
        return user_id in self.get_admin_ids()

    def get_ssh_known_hosts(self) -> Optional[str]:
        """Возвращает путь к файлу known_hosts для строгой проверки SSH-ключей, если он задан и существует."""
        raw = (self.ssh_known_hosts or "").strip()
        if not raw:
            return None
        resolved = resolve_config_path(raw)
        if resolved and os.path.isfile(resolved):
            return resolved
        return None

    def get_remote_servers(self) -> List[Dict[str, str]]:
        return list(self.remote_servers or [])

    def find_remote_server(self, ip: str) -> Dict[str, str] | None:
        return next((s for s in self.get_remote_servers() if s.get('ip') == ip), None)

    def get_remote_server_ips(self) -> List[str]:
        return [
            ip for ip in (
                s.get('ip') if isinstance(s, dict) else getattr(s, 'ip', None)
                for s in self.get_remote_servers()
            )
            if ip
        ]

    def get_spectre_panels(self) -> List[Dict[str, str]]:
        return list(self.spectre_panels or [])

    def get_proxmox_hosts(self) -> List[Dict[str, Any]]:
        return list(self.proxmox_hosts or [])

    def find_proxmox_host(self, host_id: str) -> Optional[Dict[str, Any]]:
        for h in self.get_proxmox_hosts():
            if h.get('id') == host_id:
                return h
        return None

    def get_proxmox_host_ips(self) -> List[str]:
        ips: List[str] = []
        for h in self.get_proxmox_hosts():
            for raw in (h.get('host'), h.get('ssh_host')):
                if raw:
                    ip = str(raw).strip()
                    if ip.startswith('['):
                        ip = ip[1:].split(']', 1)[0]
                    elif ip.count(':') == 1:
                        ip = ip.split(':', 1)[0]
                    if ip and ip not in ips:
                        ips.append(ip)
        if self.proxmox_host:
            raw_pve = self.proxmox_host.strip()
            p_ip = raw_pve[1:].split(']', 1)[0] if raw_pve.startswith('[') else (raw_pve.split(':', 1)[0] if raw_pve.count(':') == 1 else raw_pve)
            if p_ip and p_ip not in ips:
                ips.append(p_ip)
        return ips

    def get_trusted_admin_ips(self) -> List[str]:
        raw = self.trusted_admin_ips
        if isinstance(raw, list):
            return [str(x).strip() for x in raw if str(x).strip()]
        if isinstance(raw, str):
            return [x.strip() for x in raw.split(',') if x.strip()]
        return []

    def is_trusted_admin_ip(self, ip: str) -> bool:
        return ip in self.get_trusted_admin_ips()

    def get_process_whitelist(self) -> List[str]:
        return list(self.ips_process_whitelist or [])

    def is_process_whitelisted(self, proc_name: str) -> bool:
        return proc_name.lower().strip() in self.get_process_whitelist()

    def get_lxc_whitelist(self) -> List[int]:
        return list(self.ips_lxc_whitelist or [])

    def is_lxc_whitelisted(self, vmid: int) -> bool:
        return vmid in self.get_lxc_whitelist()

    def get_sensitive_lxc_ports(self) -> List[int]:
        return list(self.monitor_lxc_ports_sensitive or DEFAULT_SENSITIVE_PORTS)

    def is_sensitive_lxc_port(self, port: int) -> bool:
        return port in self.get_sensitive_lxc_ports()

    def get_router_sensitive_ports(self) -> List[int]:
        """Возвращает валидный список чувствительных портов роутера (ROUTER_SENSITIVE_PORTS)."""
        raw = getattr(self, "router_sensitive_ports", "22,8006,2222,3389") or ""
        ports: List[int] = []
        seen = set()
        items = raw if isinstance(raw, (list, tuple, set)) else str(raw).split(",")
        for part in items:
            s = str(part).strip()
            if not s.isdigit():
                continue
            p = int(s)
            if 1 <= p <= 65535 and p not in seen:
                seen.add(p)
                ports.append(p)
        return ports or [22, 8006, 2222, 3389]

    def get_router_gateway_ips(self) -> List[str]:
        """Возвращает список IP-адресов шлюза/роутера для корректной работы gateway_attack детектора."""
        import ipaddress
        from urllib.parse import urlparse

        ips: List[str] = ["127.0.0.1", "::1"]
        raw = getattr(self, "router_gateway_ip", "") or ""
        for item in str(raw).split(","):
            ip = self._extract_ip_from_host(item)
            if ip and ip not in ips:
                ips.append(ip)

        raw_api = (getattr(self, "opnsense_api_url", "") or "").strip()
        api_ip = ""
        if raw_api and (getattr(self, "router_type", "") or "").strip().lower() == "opnsense":
            parsed = urlparse(raw_api if "://" in raw_api else f"https://{raw_api}")
            host_candidate = parsed.hostname or ""
            try:
                ipaddress.ip_address(host_candidate)
                api_ip = host_candidate
            except ValueError:
                api_ip = ""
            if api_ip and api_ip not in ips:
                ips.append(api_ip)

        mode = (getattr(self, "router_monitor_mode", "") or "").strip().lower()
        ssh_host = getattr(self, "router_ssh_host", "") or ""
        ssh_ip = self._extract_ip_from_host(ssh_host)
        if ssh_ip and (not raw and not api_ip or (mode != "syslog_udp" and "router_ssh_host" in self.model_fields_set)):
            if ssh_ip not in ips:
                ips.append(ssh_ip)
        if not raw and not ssh_ip and not api_ip:
            ips.append("192.168.1.1")
        return ips

    def get_opnsense_api_base_url(self) -> str:
        """Возвращает базовый URL OPNsense REST API."""
        raw = (getattr(self, "opnsense_api_url", "") or "").strip().rstrip("/")
        if raw:
            if "://" not in raw:
                return f"https://{raw}"
            return raw
        host = self._extract_ip_from_host(getattr(self, "router_ssh_host", "") or "")
        if not host:
            return ""
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        return f"https://{host}"

    def get_opnsense_api_port(self) -> int:
        """Возвращает TCP-порт OPNsense REST API (для исключения запросов бота в локальном IPS)."""
        from urllib.parse import urlparse

        base_url = self.get_opnsense_api_base_url()
        if not base_url:
            return 443
        parsed = urlparse(base_url)
        if parsed.port:
            return int(parsed.port)
        return 80 if parsed.scheme == "http" else 443

    def get_opnsense_port_block_interfaces(self) -> List[str]:
        """Возвращает упорядоченный список уникальных интерфейсов OPNsense для правил блокировки портов."""
        result: List[str] = []
        raw_primary = getattr(self, "opnsense_lan_interface", "lan") or ""
        candidates: List[str] = [part.strip() for part in str(raw_primary).split(",") if part.strip()]
        transit_val = getattr(self, "opnsense_transit_interfaces", []) or []
        if isinstance(transit_val, str):
            candidates.extend(part.strip() for part in transit_val.split(",") if part.strip())
        else:
            candidates.extend(str(part).strip() for part in transit_val if str(part).strip())
        for iface in candidates:
            if iface not in result:
                result.append(iface)
        return result or ["lan"]

    def get_opnsense_transit_direction(self) -> str:
        """Возвращает направление правил блокировки на транзитных интерфейсах OPNsense (any/in/out)."""
        val = (getattr(self, "opnsense_transit_direction", "any") or "any").strip().lower()
        return val if val in ("any", "in", "out") else "any"

    def get_opnsense_ignored_actions(self) -> List[str]:
        """Возвращает нормализованный список действий filterlog OPNsense, игнорируемых IPS."""
        raw = getattr(self, "opnsense_ignored_actions", [])
        if raw is None:
            return []
        items = (
            [str(x).strip().lower() for x in str(raw).split(",")]
            if isinstance(raw, str)
            else [str(x).strip().lower() for x in raw]
        )
        res: List[str] = []
        for action in items:
            if action and action not in ("none", "off", "false", "0") and action not in res:
                res.append(action)
        return res

    def get_opnsense_syslog_allowed_ips(self) -> List[str]:
        """Возвращает список разрешённых IP/CIDR/хостов отправителя для UDP syslog OPNsense."""
        from urllib.parse import urlparse

        explicit = list(self.opnsense_syslog_allowed_ips or [])
        if explicit:
            return explicit

        allowed: List[str] = []

        def _add(candidate: str) -> None:
            val = self._extract_ip_from_host(candidate)
            if val and val not in allowed:
                allowed.append(val)

        raw_gw = getattr(self, "router_gateway_ip", "") or ""
        for item in str(raw_gw).split(","):
            _add(item)

        raw_api = (getattr(self, "opnsense_api_url", "") or "").strip()
        if raw_api:
            parsed = urlparse(raw_api if "://" in raw_api else f"https://{raw_api}")
            if parsed.hostname:
                _add(parsed.hostname)

        mode = (getattr(self, "router_monitor_mode", "") or "").strip().lower()
        ssh_host = getattr(self, "router_ssh_host", "") or ""
        if ssh_host and (not allowed or (mode != "syslog_udp" and "router_ssh_host" in self.model_fields_set)):
            _add(ssh_host)

        return allowed

    def get_classifier_policy_defaults(self, proxmox_host: Optional[str] = None) -> Dict[str, Any]:
        return {
            "trusted_admin_ips": self.get_trusted_admin_ips(),
            "proxmox_host": proxmox_host if proxmox_host is not None else (self.proxmox_host or ""),
            "sensitive_ports": self.get_sensitive_lxc_ports(),
            "whitelist_ports": list(self.monitor_lxc_ports_whitelist or [80, 443, 53, 123]),
            "vpn_ports": list(self.monitor_lxc_vpn_ports or [443, 8443, 2083, 2087, 2096]),
            "lxc_whitelist_vmids": self.get_lxc_whitelist(),
            "alert_vpn_client_unusual_ports": bool(self.alert_vpn_client_unusual_ports),
        }

    def get_remote_ignore_ips(self) -> List[str]:
        raw = self.remote_monitor_ignore_ips
        if isinstance(raw, list):
            return list(raw)
        return [raw] if raw else []

    def get_remote_ignore_keys(self) -> List[str]:
        raw = self.remote_monitor_ignore_keys
        if isinstance(raw, list):
            return list(raw)
        return [raw] if raw else []

    def should_ignore_remote_ip(self, ip: str) -> bool:
        return ip in self.get_remote_ignore_ips()

    def should_ignore_remote_key(self, key: str) -> bool:
        return key in self.get_remote_ignore_keys()

    def get_sudo_ignore_users(self) -> List[str]:
        raw = self.sudo_ignore_users
        if isinstance(raw, list):
            return [str(x).strip() for x in raw if str(x).strip()]
        if isinstance(raw, str):
            return [x.strip() for x in raw.split(',') if x.strip()]
        return []

    def should_ignore_sudo_user(self, user: str) -> bool:
        return (user or "").strip() in self.get_sudo_ignore_users()

    def override(self, **kwargs):
        """Контекстный менеджер временной подмены полей настроек (для тестов)."""
        from contextlib import contextmanager

        @contextmanager
        def _ctx():
            prev = {k: getattr(self, k) for k in kwargs}
            if 'spectre_panels_json' in kwargs and 'spectre_panels' not in prev:
                prev['spectre_panels'] = list(self.spectre_panels or [])
            if any(k in kwargs for k in ('proxmox_hosts_json', 'proxmox_host', 'proxmox_user', 'proxmox_token_id', 'proxmox_token_secret', 'proxmox_verify_ssl')) and 'proxmox_hosts' not in prev:
                prev['proxmox_hosts'] = [dict(h) for h in (self.proxmox_hosts or [])]
            for k, v in kwargs.items():
                if k == 'ips_process_whitelist' and isinstance(v, (list, tuple)):
                    v = [str(x).lower().strip() for x in v if str(x).strip()]
                elif k == 'monitor_lxc_ports_sensitive' and (v is None or v == '' or v == []):
                    v = list(DEFAULT_SENSITIVE_PORTS)
                setattr(self, k, v)
                if k == 'spectre_panels_json':
                    setattr(self, 'spectre_panels', self._parse_spectre_panels_json(v))
            if any(k in kwargs for k in ('proxmox_hosts_json', 'proxmox_host', 'proxmox_user', 'proxmox_token_id', 'proxmox_token_secret', 'proxmox_verify_ssl')):
                setattr(self, 'proxmox_hosts', self._build_proxmox_hosts())
            try:
                yield
            finally:
                for k, v in prev.items():
                    setattr(self, k, v)

        return _ctx()

    # Sentinel Deck Direct API & WebSocket (стриминг логов и алертов на планшет)
    enable_deck_api: bool = Field(default=False, validation_alias=AliasChoices('ENABLE_DECK_API', 'ENABLE_SENTINEL_DECK_API', 'SENTINEL_DECK_ENABLED'))
    deck_api_host: str = Field(default='0.0.0.0', validation_alias='DECK_API_HOST')
    deck_api_port: int = Field(default=8443, validation_alias='DECK_API_PORT')
    deck_api_token: str = Field(default='', validation_alias=AliasChoices('DECK_API_TOKEN', 'SENTINEL_DECK_TOKEN', 'DECK_BEARER_TOKEN'))
    deck_api_ssl_cert: str = Field(default='', validation_alias='DECK_API_SSL_CERT')
    deck_api_ssl_key: str = Field(default='', validation_alias='DECK_API_SSL_KEY')
    deck_api_max_clients: int = Field(default=5, validation_alias='DECK_API_MAX_CLIENTS')
    deck_api_rate_limit: int = Field(default=60, validation_alias='DECK_API_RATE_LIMIT')


    # Валидаторы полей
    @field_validator('bot_token')
    @classmethod
    def validate_bot_token(cls, v: str) -> str:
        if not v or v == 'your_telegram_bot_token_here':
            raise ValueError("Пожалуйста, укажите валидный BOT_TOKEN в файле .env")
        return v

    @field_validator(
        'admin_ids', 'monitor_lxc_ports_whitelist', 'monitor_lxc_ports_sensitive', 'monitor_lxc_vpn_ports', 'ips_lxc_whitelist',
        mode='before'
    )
    @classmethod
    def parse_int_list(cls, v: Any, info: ValidationInfo) -> List[int]:
        if isinstance(v, list):
            parsed = [int(x) for x in v]
        elif not v or (isinstance(v, str) and not v.strip()):
            parsed = []
        else:
            parsed = [int(x.strip()) for x in str(v).split(',') if x.strip().isdigit()]
        if info.field_name == 'monitor_lxc_ports_sensitive' and not parsed:
            return list(DEFAULT_SENSITIVE_PORTS)
        return parsed

    @field_validator(
        'trusted_admin_ips',
        'vpn_ignore_users',
        'ips_process_whitelist',
        'remote_monitor_ignore_keys',
        'remote_monitor_ignore_ips',
        'sudo_ignore_users',
        'opnsense_syslog_allowed_ips',
        'opnsense_transit_interfaces',
        'opnsense_ignored_actions',
        mode='before'
    )
    @classmethod
    def parse_str_list(cls, v: Any, info: ValidationInfo) -> List[str]:
        if isinstance(v, list):
            parsed = [str(x).strip() for x in v if str(x).strip()]
        elif not v:
            parsed = []
        else:
            parsed = [x.strip() for x in str(v).split(',') if x.strip()]
        if info.field_name == 'ips_process_whitelist':
            return [x.lower() for x in parsed]
        if info.field_name == 'opnsense_ignored_actions':
            return [x.lower() for x in parsed if x.lower() not in ('none', 'off', 'false', '0')]
        return parsed

    # (Совместимость обеспечивается полями AliasChoices выше)

    @staticmethod
    def _parse_json_dict_list(raw_json: Any, error_key: str) -> List[Dict[str, Any]]:
        import json
        import logging
        if not raw_json:
            return []
        try:
            parsed = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
            if isinstance(parsed, list):
                return [item for item in parsed if isinstance(item, dict)]
            logging.error(error_key, "Expected JSON list")
            return []
        except Exception as e:
            logging.error(error_key, e)
            return []

    @staticmethod
    def _parse_spectre_panels_json(raw_json: Any) -> List[Dict[str, str]]:
        return Settings._parse_json_dict_list(raw_json, "error_parsing_spectre_panels_json")

    @staticmethod
    def _parse_proxmox_hosts_json(raw_json: Any) -> List[Dict[str, Any]]:
        return Settings._parse_json_dict_list(raw_json, "error_parsing_proxmox_hosts_json")

    @staticmethod
    def _extract_ip_from_host(host_str: str) -> str:
        s = (host_str or "").strip()
        if s.startswith("["):
            return s[1:].split("]", 1)[0]
        if s.count(":") == 1:
            return s.split(":", 1)[0]
        return s

    def _normalize_proxmox_host_entry(self, entry: Dict[str, Any], idx: int, used_ids: set) -> Optional[Dict[str, Any]]:
        import re
        host = str(entry.get("host") or "").strip()
        if not host:
            return None
        has_ssh = bool(entry.get("ssh_host") or entry.get("ssh_key"))
        is_local = bool(entry["is_local"]) if "is_local" in entry else bool(idx == 0 and not has_ssh)
        raw_id = str(entry.get("id") or "").strip()
        if not raw_id:
            raw_id = "local" if is_local else f"pve{idx + 1}"
        host_id = re.sub(r"[^A-Za-z0-9\-]", "-", raw_id).strip("-") or (f"pve{idx + 1}")
        base_id = host_id
        suffix = 2
        while host_id in used_ids:
            host_id = f"{base_id}-{suffix}"
            suffix += 1
        used_ids.add(host_id)

        user = str(entry.get("user") or "root@pam").strip()
        token_id = str(entry.get("token_id") or "").strip()
        token_secret = str(entry.get("token_secret") or "").strip()
        verify_ssl = bool(entry.get("verify_ssl", False))
        name = str(entry.get("name") or (host_id if host_id != "local" else "Proxmox VE")).strip()

        ssh_host = str(entry.get("ssh_host") or self._extract_ip_from_host(host)).strip()
        try:
            ssh_port = int(entry.get("ssh_port") or 22)
        except (TypeError, ValueError):
            ssh_port = 22
        default_ssh_user = user.split("@", 1)[0] if "@" in user else "root"
        ssh_user = str(entry.get("ssh_user") or default_ssh_user).strip()
        raw_ssh_key = str(entry.get("ssh_key") or ("" if is_local else "config/id_rsa_remote")).strip()
        ssh_key = resolve_config_path(raw_ssh_key) if raw_ssh_key else ""

        ssh_server = None
        if not is_local or has_ssh:
            ssh_server = {
                "ip": ssh_host,
                "port": ssh_port,
                "user": ssh_user,
                "key": ssh_key,
            }
            if "ssh_sudo" in entry and entry["ssh_sudo"] is not None:
                ssh_server["sudo"] = bool(entry["ssh_sudo"])

        return {
            "id": host_id,
            "name": name,
            "host": host,
            "user": user,
            "token_id": token_id,
            "token_secret": token_secret,
            "verify_ssl": verify_ssl,
            "is_local": is_local,
            "ssh_host": ssh_host,
            "ssh_port": ssh_port,
            "ssh_user": ssh_user,
            "ssh_key": ssh_key,
            "ssh_server": ssh_server,
        }

    def _build_proxmox_hosts(self) -> List[Dict[str, Any]]:
        used_ids: set = set()
        hosts: List[Dict[str, Any]] = []
        if self.proxmox_hosts_json:
            raw_list = self._parse_proxmox_hosts_json(self.proxmox_hosts_json)
            for idx, item in enumerate(raw_list):
                norm = self._normalize_proxmox_host_entry(item, idx, used_ids)
                if norm:
                    hosts.append(norm)
            return hosts
        if self.proxmox_host:
            norm = self._normalize_proxmox_host_entry(
                {
                    "id": "local",
                    "name": "Proxmox VE",
                    "host": self.proxmox_host,
                    "user": self.proxmox_user,
                    "token_id": self.proxmox_token_id,
                    "token_secret": self.proxmox_token_secret,
                    "verify_ssl": self.proxmox_verify_ssl,
                    "is_local": True,
                },
                0,
                used_ids,
            )
            if norm:
                hosts.append(norm)
        return hosts

    # Пост-валидация для генерации структур remote_servers и spectre_panels
    @model_validator(mode='after')
    def build_configs(self) -> 'Settings':
        # 0. Нормализация пути к плейбукам Ansible
        if self.ansible_playbooks_dir:
            if not os.path.isabs(self.ansible_playbooks_dir):
                self.ansible_playbooks_dir = os.path.abspath(os.path.join(base_dir, self.ansible_playbooks_dir))
            else:
                self.ansible_playbooks_dir = os.path.abspath(self.ansible_playbooks_dir)

        # 1. Построение remote_servers
        ips = [ip.strip() for ip in self.remote_server_ip.split(',') if ip.strip()]
        users = [u.strip() for u in self.remote_server_user.split(',') if u.strip()]
        keys = [k.strip() for k in self.remote_server_ssh_key.split(',') if k.strip()]

        while len(users) < len(ips):
            users.append('root')
        while len(keys) < len(ips):
            keys.append('config/id_rsa_remote')

        servers = []
        for ip, user, key_path in zip(ips, users, keys):
            key_path = resolve_config_path(key_path)

            srv_cfg: Dict[str, Any] = {
                'ip': ip,
                'user': user,
                'key': key_path
            }
            if self.remote_server_sudo is not None:
                srv_cfg['sudo'] = bool(self.remote_server_sudo)
            servers.append(srv_cfg)
        self.remote_servers = servers

        # 2. Парсинг spectre_panels_json
        # 3. Валидация безопасности для Sentinel Deck API
        if self.enable_deck_api:
            token = (self.deck_api_token or '').strip()
            if not token:
                raise ValueError("DECK_API_TOKEN must be configured when ENABLE_DECK_API is true")
            if len(token) < 16:
                raise ValueError("DECK_API_TOKEN must be at least 16 characters long for security")

        if self.spectre_panels_json:
            self.spectre_panels = self._parse_spectre_panels_json(self.spectre_panels_json)
        self.proxmox_hosts = self._build_proxmox_hosts()
        return self

# Инициализируем настройки
settings = Settings()


def ensure_runtime_environment(settings_obj: Optional[Settings] = None) -> None:
    """Выполняет одноразовую инициализацию среды и прав на SSH-ключи при старте приложения."""
    cfg = settings_obj or settings
    ensure_utf8_env(env_path)
    project_root = os.path.dirname(base_dir)
    if project_root not in sys.path:
        sys.path.insert(0, project_root)
    from updater.core.common import cleanup_stale_bin_temp_files
    cleaned_tmp = cleanup_stale_bin_temp_files(os.path.join(base_dir, "bin"))
    if cleaned_tmp:
        logging.info("Cleaned %d stale temporary update files from bin/", cleaned_tmp)
    if os.name != "nt":
        key_paths = set()
        for srv in cfg.remote_servers:
            if srv.get("key"):
                key_paths.add(srv["key"])
        for host in cfg.proxmox_hosts:
            if host.get("ssh_key"):
                key_paths.add(host["ssh_key"])
        router_key = getattr(cfg, "router_ssh_key", "")
        if router_key:
            key_paths.add(resolve_config_path(router_key))
        for key_path in key_paths:
            if key_path and os.path.exists(key_path):
                try:
                    os.chmod(key_path, 0o600)
                except Exception:
                    pass

    insecure_pve = [h.get("id") for h in cfg.get_proxmox_hosts() if not h.get("verify_ssl", False)]
    if insecure_pve:
        logging.warning(
            "[Security] TLS verification disabled (verify_ssl=false) for Proxmox hosts: %s. "
            "Set PROXMOX_VERIFY_SSL=True for CA-signed certificates.",
            ", ".join(str(x) for x in insecure_pve),
        )
    if (cfg.remote_monitor_enable or cfg.router_monitor_enable or len(cfg.get_proxmox_hosts()) > 1) and not cfg.get_ssh_known_hosts():
        logging.warning(
            "[Security] SSH_KNOWN_HOSTS is not configured; SSH host key verification is disabled "
            "(known_hosts=None). Provide config/known_hosts in SSH_KNOWN_HOSTS for strict MITM protection."
        )
    if cfg.get_spectre_panels() and not cfg.spectre_verify_ssl:
        logging.warning(
            "[Security] SPECTRE_VERIFY_SSL is disabled for configured panels. "
            "Set SPECTRE_VERIFY_SSL=True if panels use trusted certificates."
        )
    if (
        cfg.router_monitor_enable
        and (cfg.router_type or "").strip().lower() == "opnsense"
        and cfg.opnsense_api_key
        and not cfg.opnsense_verify_ssl
    ):
        logging.warning(
            "[Security] OPNSENSE_VERIFY_SSL is disabled for OPNsense API. "
            "Set OPNSENSE_VERIFY_SSL=True if OPNsense uses a trusted certificate."
        )

