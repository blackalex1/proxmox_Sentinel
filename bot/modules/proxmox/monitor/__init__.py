"""Ленивый фасад пакета мониторинга Proxmox без циклических eager-импортов."""

import importlib
from typing import Any

_EXPORTS = {
    "lxc_auth_history": ".state",
    "lxc_traffic_history": ".state",
    "lxc_name_cache": ".state",
    "lxc_state_cache": ".state",
    "lxc_alert_throttle": ".state",
    "auth_tailers": ".state",
    "traffic_tailer": ".state",
    "recent_local_conns": ".state",
    "LogTailer": ".utils",
    "send_alert_to_admins": ".utils",
    "is_private_ip": ".utils",
    "send_rich_message": ".utils",
    "edit_rich_message": ".utils",
    "send_rich_message_draft": ".utils",
    "setup_vpn_container_rules": ".firewall",
    "cleanup_vpn_container_rules": ".firewall",
    "setup_iptables": ".firewall",
    "cleanup_iptables": ".firewall",
    "monitor_lxc_resources": ".resources",
    "find_auth_log_path": ".auth",
    "handle_auth_log_line": ".auth",
    "monitor_lxc_auth": ".auth",
    "find_real_vpn_client_ip": ".traffic",
    "find_xray_client_email": ".traffic",
    "classify_connection": ".traffic",
    "parse_iptables_line": ".traffic",
    "handle_traffic_log_line": ".traffic",
    "monitor_lxc_traffic": ".traffic",
    "start_all_lxc_monitors": ".runner",
    "monitor_remote_server": ".remote",
}

__all__ = list(_EXPORTS.keys())


def __getattr__(name: str) -> Any:
    submod_rel = _EXPORTS.get(name)
    if submod_rel is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod = importlib.import_module(submod_rel, __name__)
    val = getattr(mod, name)
    globals()[name] = val
    return val
