import asyncio
import logging
import socket
import time
import datetime
from typing import Any, Dict, Optional, Set, Tuple
from urllib.parse import urlparse

from core.config import settings
from core.firewall_common import extract_host_ip
from core.remote_ssh import build_ssh_tailer_cmd, get_ssh_base_cmd
from core.rich import build_copy_inline_button, build_inline_button
from modules.proxmox.api import proxmox_manager
from modules.proxmox.monitor.remote.watcher import is_ssh_port_open
from modules.proxmox.monitor.state import lxc_name_cache, lxc_traffic_history, recent_local_conns, lxc_alert_throttle, recent_bot_ports
from modules.proxmox.monitor.trusted_vmids import is_system_trusted_panel
from modules.proxmox.monitor.utils import LogTailer, send_alert_to_admins
from core.messages.resources import get_resource_text
from core.messages.traffic import get_local_storm_alert, get_local_traffic_alert, get_traffic_text, is_unusual_port_label
from modules.proxmox.monitor.firewall import setup_iptables, setup_remote_pve_iptables

# Импортируем хелперы из соседних файлов
from .parser import _build_classifier_policy, find_kernel_log_path, parse_iptables_line, classify_connection, is_vpn_vmid
from .vpn import find_real_vpn_client_ip, find_real_vpn_client_ip_for_host, find_xray_client_email
from .killer import get_and_kill_local_or_lxc_process
from .firewall import block_local_ip, cleanup_local_blocks_on_startup


_SENSITIVE_PROC_CACHE: Dict[Tuple[str, int, int], Dict[str, Any]] = {}
_WHITELISTED_PROC_TTL_SEC = 120.0
_PANEL_MISS_PROC_COOLDOWN_SEC = 30.0
_MAX_SENSITIVE_PROC_CACHE = 1000


def _prune_sensitive_proc_cache(now: float, epoch: int) -> None:
    """Removes expired or epoch-stale entries from _SENSITIVE_PROC_CACHE."""
    stale = [
        k for k, entry in _SENSITIVE_PROC_CACHE.items()
        if entry.get("epoch") != epoch or (now - float(entry.get("ts", 0.0))) >= _WHITELISTED_PROC_TTL_SEC
    ]
    for k in stale:
        _SENSITIVE_PROC_CACHE.pop(k, None)
    while len(_SENSITIVE_PROC_CACHE) > _MAX_SENSITIVE_PROC_CACHE:
        _SENSITIVE_PROC_CACHE.pop(next(iter(_SENSITIVE_PROC_CACHE)), None)


async def _resolve_or_kill_sensitive_process(
    hid: str,
    vmid: int,
    spt: int,
    dpt: int,
    *,
    is_panel_container: bool,
) -> Tuple[Optional[str], Optional[Any]]:
    """Checks/kills sensitive-port LXC process while caching repeated whitelisted results."""
    v = int(vmid)
    now = time.monotonic()
    epoch = getattr(lxc_alert_throttle, "_clear_epoch", 0)
    cache_key = (str(hid), v, int(dpt))

    if v > 0:
        _prune_sensitive_proc_cache(now, epoch)
        cached = _SENSITIVE_PROC_CACHE.get(cache_key)
        if cached and cached.get("epoch") == epoch:
            age = now - float(cached.get("ts", 0.0))
            if cached.get("killed_pid") == "WHITELISTED" and age < _WHITELISTED_PROC_TTL_SEC:
                if is_panel_container or int(cached.get("wl_streak", 0)) >= 2:
                    return cached.get("proc_name"), "WHITELISTED"
            elif is_panel_container and cached.get("killed_pid") is None and age < _PANEL_MISS_PROC_COOLDOWN_SEC:
                return cached.get("proc_name"), None
    else:
        cached = None

    logging.info("traffic_monitor_attempting_to_destroy_process_for", vmid, spt)
    proc_name, killed_pid = await get_and_kill_local_or_lxc_process(vmid, spt, host_id=hid)
    logging.info("traffic_monitor_process_destruction_result_proc_name_killed_pid", proc_name, killed_pid)

    if v > 0:
        if killed_pid == "WHITELISTED":
            prev_streak = (
                int(cached.get("wl_streak", 0))
                if (cached and cached.get("epoch") == epoch and cached.get("killed_pid") == "WHITELISTED")
                else 0
            )
            _SENSITIVE_PROC_CACHE[cache_key] = {
                "ts": now,
                "proc_name": proc_name,
                "killed_pid": "WHITELISTED",
                "wl_streak": prev_streak + 1,
                "epoch": epoch,
            }
        elif killed_pid is None and is_panel_container:
            _SENSITIVE_PROC_CACHE[cache_key] = {
                "ts": now,
                "proc_name": proc_name,
                "killed_pid": None,
                "wl_streak": 0,
                "epoch": epoch,
            }
        else:
            _SENSITIVE_PROC_CACHE.pop(cache_key, None)

    return proc_name, killed_pid


def _evaluate_pve_throttle(
    s_key: Any,
    label: str,
    dst: str,
    dpt: int,
    direction: str,
    *,
    is_unusual_out: bool,
) -> tuple[bool, bool]:
    """
    Проверяет анти-шторм (30s, >3) и 5s cooldown через Go AlertThrottleManager.
    Возвращает `(allowed, should_send_storm_summary)`. Сохраняет совместимость с ручным сидом в `lxc_alert_throttle`.
    """
    from core import sentinel_core_bridge

    now = time.time()
    storm_key = (s_key, 'outbound_unusual_storm')
    storm_seed = lxc_alert_throttle.pop(storm_key, None) if (direction == 'OUT' and is_unusual_out) else None
    storm_key_str = f"{s_key}|outbound_unusual_storm" if (direction == 'OUT' and is_unusual_out) else ""
    alert_key_str = f"{s_key}|threat|{label}|{dst}|{dpt}"

    if storm_key_str and isinstance(storm_seed, (list, tuple)) and len(storm_seed) >= 2:
        seed_cnt, seed_ts = int(storm_seed[0]), float(storm_seed[1])
        if 0 < seed_cnt <= 20 and (now - seed_ts) <= 30:
            for _ in range(seed_cnt):
                sentinel_core_bridge.evaluate_alert_throttle(
                    "pve",
                    "",
                    storm_key_str,
                    cooldown_sec=0,
                    storm_window_sec=30,
                    storm_limit=3,
                )

    go_res = sentinel_core_bridge.evaluate_alert_throttle(
        "pve",
        alert_key_str,
        storm_key_str,
        cooldown_sec=5,
        storm_window_sec=30 if storm_key_str else 0,
        storm_limit=3 if storm_key_str else 0,
    )
    if go_res is not None:
        if go_res.get("suppressed_by_storm"):
            return False, bool(go_res.get("storm_triggered", False))
        return bool(go_res.get("allowed", False)), False

    # Pure Python fallback
    if storm_key_str:
        if isinstance(storm_seed, (list, tuple)) and len(storm_seed) >= 2:
            storm_info = [int(storm_seed[0]), float(storm_seed[1])]
        else:
            storm_info = lxc_alert_throttle.get(storm_key, [0, 0])
        if now - storm_info[1] > 30:
            storm_info = [1, now]
        else:
            storm_info[0] += 1
        lxc_alert_throttle[storm_key] = storm_info
        if storm_info[0] > 3:
            return False, (storm_info[0] == 4)

    throttle_key = (s_key, 'threat', label, dst, dpt)
    last_alert = lxc_alert_throttle.get(throttle_key, 0)
    if now - last_alert < 5:
        return False, False
    lxc_alert_throttle[throttle_key] = now
    return True, False


_DNS_CACHE: Dict[str, Tuple[float, Set[str]]] = {}
_DNS_CACHE_TTL_SEC = 300.0


def _resolve_host_ips_cached(host_or_ip: str) -> Set[str]:
    """Resolves a hostname or IP literal to cached IP strings for outgoing bot endpoint matching."""
    import ipaddress

    raw = extract_host_ip(host_or_ip or "")
    if not raw:
        return set()
    try:
        return {str(ipaddress.ip_address(raw))}
    except ValueError:
        pass

    now = time.monotonic()
    cached = _DNS_CACHE.get(raw)
    if cached and (now - cached[0]) < _DNS_CACHE_TTL_SEC:
        return cached[1]

    resolved: Set[str] = {raw}
    try:
        for info in socket.getaddrinfo(raw, None):
            addr = info[4][0] if info and len(info) > 4 and info[4] else ""
            if "%" in addr:
                addr = addr.split("%", 1)[0]
            if addr:
                resolved.add(addr)
    except OSError:
        pass
    _DNS_CACHE[raw] = (now, resolved)
    return resolved


def _is_managed_infra_endpoint(dst: str, dpt: int) -> bool:
    """Returns True if (dst, dpt) is a configured router, Proxmox node, or remote VPS endpoint."""
    dst_norm = extract_host_ip(dst or "")
    if not dst_norm:
        return False

    def _matches(host_or_ip: str, expected_port: int) -> bool:
        if int(dpt) != int(expected_port):
            return False
        if not host_or_ip:
            return False
        if dst_norm == extract_host_ip(host_or_ip):
            return True
        return dst_norm in _resolve_host_ips_cached(host_or_ip)

    if settings.router_monitor_enable:
        if settings.router_ssh_host and _matches(settings.router_ssh_host, int(settings.router_ssh_port or 22)):
            return True
        if (getattr(settings, "router_type", "") or "").strip().lower() == "opnsense":
            api_url = settings.get_opnsense_api_base_url() if hasattr(settings, "get_opnsense_api_base_url") else ""
            api_host = (urlparse(api_url).hostname or "") if api_url else settings.router_ssh_host
            api_port = settings.get_opnsense_api_port() if hasattr(settings, "get_opnsense_api_port") else 443
            if api_host and _matches(api_host, api_port):
                return True

    for pve_client in proxmox_manager.iter_clients():
        if getattr(pve_client, "host", ""):
            parsed = urlparse(pve_client.host if "://" in pve_client.host else f"https://{pve_client.host}")
            pve_port = int(parsed.port or 8006)
            if _matches(parsed.hostname or pve_client.host, pve_port):
                return True
        ssh_srv = getattr(pve_client, "ssh_server", None) or {}
        if ssh_srv.get("ip") and _matches(str(ssh_srv["ip"]), int(ssh_srv.get("port", 22) or 22)):
            return True

    if getattr(settings, "remote_monitor_enable", False):
        if getattr(settings, "remote_server_ip", "") and _matches(settings.remote_server_ip, 22):
            return True
        for srv in settings.get_remote_servers():
            if srv.get("ip") and _matches(str(srv["ip"]), int(srv.get("port", 22) or 22)):
                return True

    return False


def _get_controller_host_ips() -> Set[str]:
    """Возвращает реальные IP-адреса управляющего хоста, на котором работает процесс бота."""
    from core.sys_utils import get_local_machine_ips

    ips: Set[str] = set(get_local_machine_ips())
    remote_ips: Set[str] = set()
    for pve_client in proxmox_manager.iter_clients():
        is_local_node = proxmox_manager.is_local_host(pve_client.host_id)
        candidates: Set[str] = set()
        if getattr(pve_client, "host", ""):
            raw_h = extract_host_ip(pve_client.host)
            if raw_h:
                candidates.add(raw_h)
            candidates.update(_resolve_host_ips_cached(pve_client.host))
        ssh_srv = getattr(pve_client, "ssh_server", None) or {}
        if ssh_srv.get("ip"):
            raw_s = extract_host_ip(str(ssh_srv["ip"]))
            if raw_s:
                candidates.add(raw_s)
            candidates.update(_resolve_host_ips_cached(str(ssh_srv["ip"])))
        if is_local_node:
            ips.update(candidates)
        else:
            remote_ips.update(candidates)

    # Не добавляем IP удалённых нод, но сохраняем primary settings.proxmox_host (важно для одиночного хоста и тестов)
    if getattr(settings, "proxmox_host", ""):
        primary_ip = extract_host_ip(settings.proxmox_host)
        if primary_ip and primary_ip not in remote_ips:
            ips.add(primary_ip)
            ips.update(c for c in _resolve_host_ips_cached(settings.proxmox_host) if c not in remote_ips)
    return ips


async def _is_local_bot_traffic(client, hid: str, vmid: int, direction: str, src: str, dst: str, spt: int, dpt: int) -> bool:
    """Проверяет, принадлежит ли трафик самому процессу бота или активной проверке прокси."""
    is_local_target_host = proxmox_manager.is_local_host(hid)

    is_source_local = False
    if is_local_target_host and int(vmid) == 0 and direction == 'OUT':
        is_source_local = True
    elif direction == 'IN':
        # На локальном хосте (vmid != 0 -> LXC) и на удалённых PVE-нодах (в т.ч. vmid == 0 -> Хост)
        # трафик от самого бота приходит с IP управляющего хоста.
        if not (is_local_target_host and int(vmid) == 0):
            if src in _get_controller_host_ips():
                is_source_local = True

    if not is_source_local:
        return False

    from core.runtime_state import is_ansible_target_active, is_recent_bot_port
    if is_recent_bot_port(spt):
        logging.debug("traffic_monitor_port_found_in_recent_bot_ports", spt)
        return True

    if int(dpt) == 22 and is_ansible_target_active(dst):
        logging.debug("traffic_monitor_ignoring_legitimate_ssh_connection_ansible_pve", src, dst)
        return True

    if is_local_target_host and int(vmid) == 0 and direction == 'OUT':
        try:
            from modules.proxmox.monitor.state import active_proxy_checks, is_proxy_selection_in_progress
            if active_proxy_checks.get((dst, dpt), 0) > 0 or is_proxy_selection_in_progress():
                logging.debug("traffic_monitor_match_found_in_active_proxy_checks_for", dst, dpt)
                return True
        except Exception as e:
            logging.error("traffic_monitor_error_checking_active_proxy_checks", e)

        if _is_managed_infra_endpoint(dst, dpt):
            logging.debug("traffic_monitor_match_found_for_router_ssh_host", dst, dpt)
            return True

    try:
        from core.sys_utils import is_local_bot_process
        if await is_local_bot_process(spt, dst):
            logging.debug("traffic_monitor_port_identified_as_bot_process", spt)
            return True
    except Exception as e:
        logging.error("error_checking_local_bot_process_in_watcher", e)

    # Короткая задержка для гонки между приходом удалённого HOST_CONN и записью порта LogTailer/SSH-авторизацией,
    # а также fallback на недавний TCP ping_host со старым бинарником без возврата local_port.
    if not is_local_target_host and int(vmid) == 0 and direction == 'IN' and _is_managed_infra_endpoint(dst, dpt):
        from core.runtime_state import is_recent_bot_ping
        if is_recent_bot_ping(dst, dpt):
            logging.debug("traffic_monitor_match_found_for_router_ssh_host", dst, dpt)
            return True
        await asyncio.sleep(0.05)
        if is_recent_bot_port(spt):
            logging.debug("traffic_monitor_port_found_in_recent_bot_ports", spt)
            return True

    return False


async def _handle_classified_traffic_event(client, hid: str, event: dict, risk_level: str, label: str, desc: str) -> None:
    """Обработка классифицированного сетевого события (история + whitelist/Ansible/VPN + алерты)."""
    vmid = int(event['vmid'])
    direction = event['direction']
    proto = event['proto']
    src = event['src']
    dst = event['dst']
    spt = int(event['spt'])
    dpt = int(event['dpt'])
    is_local = bool(event.get('is_local_process', False))
    is_local_host = proxmox_manager.is_local_host(hid)

    timestamp = datetime.datetime.now().strftime("%H:%M:%S")
    s_key = proxmox_manager.state_key(hid, vmid)
    multi = proxmox_manager.has_multiple_hosts()
    default_name = (
        get_resource_text("host_display_prefix", name=client.display_name)
        if (vmid == 0 and multi and client)
        else ("Host" if vmid == 0 else "Unknown")
    )
    container_name = proxmox_manager.resolve_lxc_display_name(
        hid,
        vmid,
        default=default_name,
        include_host_prefix=True,
        name_cache=lxc_name_cache,
    )

    logging.debug("traffic_monitor_event_classified_risk_level_is_bot_label", spt, risk_level, False, label)
    risk_emoji = "🟢" if risk_level == 'INFO' else "⚠️" if risk_level == 'WARNING' else "🚨"

    traffic_event = {
        'time': timestamp,
        'direction': direction,
        'proto': proto,
        'src': src,
        'dst': dst,
        'spt': spt,
        'dpt': dpt,
        'risk_level': risk_level,
        'risk_emoji': risk_emoji,
        'label': label,
        'desc': desc,
    }
    lxc_traffic_history[s_key].append(traffic_event)

    if risk_level not in ['WARNING', 'CRITICAL']:
        return

    node = (
        proxmox_manager.storage_host_key(hid)
        if vmid == 0
        else proxmox_manager.lxc_node_key(hid, vmid)
    )
    from core.db import is_whitelisted
    if direction == 'IN':
        whitelisted = await is_whitelisted(node, ip=src, port=dpt)
    else:
        whitelisted = await is_whitelisted(node, ip=dst, port=dpt)

    # Обход предупреждений для легитимного Ansible/SSH трафика между хостами Proxmox/контроллером и инвентарными хостами
    if not whitelisted and dpt == 22:
        from core.runtime_state import is_ansible_target_active

        proxmox_ip = extract_host_ip(client.host if client and client.host else settings.proxmox_host) or "127.0.0.1"
        pve_and_ctrl_ips = set(settings.get_proxmox_host_ips()) | set(_get_controller_host_ips())
        if proxmox_ip:
            pve_and_ctrl_ips.add(proxmox_ip)

        if src in pve_and_ctrl_ips:
            if is_ansible_target_active(dst):
                logging.info("traffic_monitor_ignoring_legitimate_ssh_connection_ansible_pve", src, dst)
                return
            from core.ansible_inventory import get_ansible_inventory_ips
            try:
                inventory_ips = get_ansible_inventory_ips(settings.get_ansible_playbooks_dir())
                if dst in inventory_ips:
                    logging.info("traffic_monitor_ignoring_legitimate_ssh_connection_ansible_pve", src, dst)
                    return
            except Exception as e:
                logging.error("traffic_monitor_error_during_automatic_ansible_inventory", e)

    if whitelisted:
        logging.info("traffic_monitor_connection_whitelisted_node_or_globally_ignoring", src, dst, dpt, node)
        return

    trust_cb_ref = proxmox_manager.trusted_cb_ref(hid, vmid)
    host_suffix = f" ({client.display_name})" if (multi and client) else ""

    allowed, trigger_storm_summary = _evaluate_pve_throttle(
        s_key,
        label,
        dst,
        dpt,
        direction,
        is_unusual_out=bool(direction == 'OUT' and is_unusual_port_label(label)),
    )
    if not allowed:
        if trigger_storm_summary:
            from aiogram.types import InlineKeyboardMarkup
            storm_rows = [
                [
                    build_inline_button(
                        get_traffic_text("btn_trust_lxc", vmid=vmid, host_suffix=host_suffix),
                        callback_data=f"trust_lxc:{trust_cb_ref}",
                        style="primary",
                        emoji_key="server",
                    )
                ]
            ]
            if vmid != 0:
                storm_rows.append([
                    build_inline_button(
                        get_traffic_text("btn_open_lxc_wl", vmid=vmid),
                        callback_data=f"wl_view:{node}",
                        emoji_key="lock",
                    )
                ])
            kb = InlineKeyboardMarkup(inline_keyboard=storm_rows)
            storm_alert = get_local_storm_alert(vmid, container_name)
            await send_alert_to_admins(storm_alert, parse_mode="HTML", reply_markup=kb)
        return

    from core.spectre_client import spectre_manager
    is_panel_container = (
        is_vpn_vmid(vmid, host_id=hid)
        or spectre_manager.get_panel_by_vmid(vmid, host_id=hid) is not None
    )

    proc_name, killed_pid = None, None
    if direction == 'OUT' and settings.is_sensitive_lxc_port(dpt):
        proc_name, killed_pid = await _resolve_or_kill_sensitive_process(
            hid, vmid, spt, dpt, is_panel_container=is_panel_container
        )

    # Реальный IP клиента
    real_client_ip = None
    xray_client_email = None
    inbound_tag = None
    block_details = None
    if is_panel_container and direction == 'OUT':
        if not is_local:
            if is_local_host:
                real_client_ip = find_real_vpn_client_ip(proto, src, dst, spt, dpt)
            else:
                real_client_ip = await find_real_vpn_client_ip_for_host(
                    proto, src, dst, spt, dpt, host_id=hid
                )
        xray_client_email, inbound_tag = await find_xray_client_email(
            vmid, dst, dpt, real_client_ip, host_id=hid
        )

    if killed_pid:
        if killed_pid == "WHITELISTED":
            title = get_traffic_text("local_title_allowed")
            desc_with_client = get_traffic_text("local_desc_allowed", proc_name=proc_name, desc=desc)
        else:
            title = get_traffic_text("local_title_blocked")
            desc_with_client = get_traffic_text("local_desc_killed", proc_name=proc_name, killed_pid=killed_pid, desc=desc)
    else:
        title = get_traffic_text("local_title_critical" if risk_level == 'CRITICAL' else "local_title_warning")

    if not killed_pid:
        desc_with_client = desc

    if real_client_ip and real_client_ip != src:
        desc_with_client += get_traffic_text("local_desc_real_ip_suffix", real_client_ip=real_client_ip)

    if xray_client_email:
        desc_with_client += get_traffic_text("local_desc_client_suffix", client_email=xray_client_email)

        if risk_level == 'CRITICAL' or settings.is_sensitive_lxc_port(dpt):
            if vmid != 0:
                await proxmox_manager.exec_lxc(
                    hid,
                    vmid,
                    ["curl", "-s", "-X", "DELETE", "http://127.0.0.1:9090/connections"],
                    timeout=2.5,
                )

            block_res = await spectre_manager.disable_client_everywhere(xray_client_email)
            all_already_blocked = len(block_res) > 0 and all("already blocked" in item[2].lower() or "not found" in item[2].lower() for item in block_res)
            if all_already_blocked:
                logging.info("Client %s is already blocked everywhere, skipping duplicate alert", xray_client_email)
                return

            _, block_details = spectre_manager.parse_action_results(block_res, action="ban")
            desc_with_client += get_traffic_text("local_desc_autoblock_suffix")

    msg = get_local_traffic_alert(
        title=title,
        desc_with_client=desc_with_client,
        vmid=vmid,
        container_name=container_name,
        label=label,
        proto=proto,
        direction=direction,
        src=src,
        spt=spt,
        dst=dst,
        dpt=dpt,
        real_client_ip=real_client_ip,
        xray_client_email=xray_client_email,
        block_details_list=block_details if (xray_client_email and risk_level == 'CRITICAL') else None,
        timestamp=timestamp,
        inbound_tag=inbound_tag
    )

    from aiogram.types import InlineKeyboardMarkup
    target_ip = src if direction == 'IN' else dst
    target_port = dpt

    buttons = []
    row1 = [
        build_inline_button(
            get_traffic_text("btn_allow_ip_everywhere"),
            callback_data=f"qwl:global:ip:{target_ip}",
            style="success",
            emoji_key="globe",
        )
    ]
    if vmid != 0:
        row1.append(
            build_inline_button(
                get_traffic_text("btn_allow_ip_lxc", vmid=vmid, host_suffix=host_suffix),
                callback_data=f"qwl:{node}:ip:{target_ip}",
                style="success",
                emoji_key="check",
            )
        )
    buttons.append(row1)

    if target_port > 0:
        row2 = [
            build_inline_button(
                get_traffic_text("btn_allow_ipport_everywhere", port=target_port),
                callback_data=f"qwl:global:ipport:{target_ip}:{target_port}",
                emoji_key="shield",
            )
        ]
        if vmid != 0:
            row2.append(
                build_inline_button(
                    get_traffic_text("btn_allow_ipport_lxc", vmid=vmid, host_suffix=host_suffix),
                    callback_data=f"qwl:{node}:ipport:{target_ip}:{target_port}",
                    emoji_key="shield",
                )
            )
        buttons.append(row2)

    block_scope = "ip" if is_local_host else proxmox_manager.storage_host_key(hid)
    row3 = [
        build_inline_button(
            get_traffic_text("btn_block_ip_1h"),
            callback_data=f"qblock:{block_scope}:{target_ip}",
            style="danger",
            emoji_key="ban",
        ),
        build_copy_inline_button(
            get_traffic_text("btn_copy_ip"),
            target_ip,
            fallback_callback=f"copy:ip:{target_ip}",
        ),
    ]
    buttons.append(row3)

    if vmid != 0:
        if not is_vpn_vmid(vmid, host_id=hid):
            buttons.append([
                build_inline_button(
                    get_traffic_text("btn_trust_lxc", vmid=vmid, host_suffix=host_suffix),
                    callback_data=f"trust_lxc:{trust_cb_ref}",
                    style="primary",
                    emoji_key="server",
                )
            ])
        elif (
            spectre_manager.get_panel_by_vmid(vmid, host_id=hid) is None
            and not is_system_trusted_panel(vmid, host_id=hid)
        ):
            buttons.append([
                build_inline_button(
                    get_traffic_text("btn_untrust_lxc", vmid=vmid, host_suffix=host_suffix),
                    callback_data=f"untrust_lxc:{trust_cb_ref}",
                    style="danger",
                    emoji_key="ban",
                )
            ])

    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await send_alert_to_admins(msg, parse_mode="markdown", reply_markup=kb)


async def handle_traffic_log_line(line, host_id: str = "local"):
    """Обработка распарсенных сетевых соединений и отправка мгновенных алертов."""
    try:
        client = proxmox_manager.get_client(host_id)
        hid = client.host_id if client else (host_id or "local")

        event = parse_iptables_line(line, host_id=hid)
        if not event:
            return

        logging.debug("traffic_monitor_network_event_received", event)
        vmid = event['vmid']
        direction = event['direction']
        proto = event['proto']
        src = event['src']
        dst = event['dst']
        spt = event['spt']
        dpt = event['dpt']
        is_local = event.get('is_local_process', False)

        # Дедупликация (с изоляцией по Proxmox-хосту):
        if is_local:
            conn_key = (hid, proto, dst, spt, dpt)
            recent_local_conns.append(conn_key)
        elif is_vpn_vmid(vmid, host_id=hid) and direction == 'OUT':
            conn_key = (hid, proto, dst, spt, dpt)
            if conn_key in recent_local_conns:
                return

        if await _is_local_bot_traffic(client, hid, vmid, direction, src, dst, spt, dpt):
            logging.debug("traffic_monitor_sobytie_opredeleno_kak_bot_recent_bot_ports", spt, list(recent_bot_ports))
            risk_level, label, desc = (
                'INFO',
                get_traffic_text("bot_traffic_label"),
                get_traffic_text("bot_traffic_desc"),
            )
        else:
            risk_level, label, desc = classify_connection(event, host_id=hid)

        await _handle_classified_traffic_event(client, hid, event, risk_level, label, desc)

    except Exception as e:
        logging.error("error_in_traffic_handler", e)


def _build_local_pipeline_config(hid: str) -> dict:
    policy = _build_classifier_policy(host_id=hid)
    log_path = find_kernel_log_path()
    return {
        "vpn_vmid": policy["vpn_vmid"],
        "vpn_vmids": policy["vpn_vmids"],
        "trusted_admin_ips": policy["trusted_admin_ips"],
        "proxmox_host": policy["proxmox_host"],
        "sensitive_ports": policy["sensitive_ports"],
        "whitelist_ports": policy["whitelist_ports"],
        "vpn_ports": policy["vpn_ports"],
        "whitelist_vmids": policy["lxc_whitelist_vmids"],
        "alert_vpn_client_unusual_ports": policy["alert_vpn_client_unusual_ports"],
        "language": getattr(settings, "bot_language", "ru") or "ru",
        "auto_ban_scanners": False,
        "proxmox_log_path": log_path or "",
        "proxmox_use_journalctl": not bool(log_path),
    }


async def _run_local_security_pipeline(client, hid: str) -> bool:
    """Запускает потоковый Go SecurityPipeline для локального Proxmox-хоста. Возвращает False при недоступности FFI."""
    from core import sentinel_core_bridge

    cfg = _build_local_pipeline_config(hid)
    started = await asyncio.to_thread(sentinel_core_bridge.start_security_pipeline, cfg)
    if not started:
        return False

    logging.info("[Traffic Monitor] Local Go SecurityPipeline streaming started (source=%s)", cfg["proxmox_log_path"] or "journalctl")
    last_policy_sync = time.monotonic()
    try:
        while True:
            raw_ev = await asyncio.to_thread(sentinel_core_bridge.poll_security_event, 250)
            now_mono = time.monotonic()
            if now_mono - last_policy_sync >= 15.0:
                last_policy_sync = now_mono
                await asyncio.to_thread(sentinel_core_bridge.configure_security_pipeline, _build_local_pipeline_config(hid))

            if not raw_ev:
                continue
            if raw_ev.get("source") != "proxmox_iptables":
                continue

            vmid = int(raw_ev.get("vmid", 0))
            direction = str(raw_ev.get("direction") or "")
            proto = str(raw_ev.get("proto") or "TCP")
            src = str(raw_ev.get("src_ip") or "UNKNOWN")
            dst = str(raw_ev.get("dst_host") or "UNKNOWN")
            spt = int(raw_ev.get("src_port", 0) or 0)
            dpt = int(raw_ev.get("dst_port", 0) or 0)
            event = {
                "vmid": vmid,
                "direction": direction,
                "proto": proto,
                "src": src,
                "dst": dst,
                "spt": spt,
                "dpt": dpt,
                "is_local_process": bool(raw_ev.get("is_local_process", False)),
                "source_scope": str(raw_ev.get("source_scope") or ""),
            }
            if await _is_local_bot_traffic(client, hid, vmid, direction, src, dst, spt, dpt):
                risk_level = 'INFO'
                label = get_traffic_text("bot_traffic_label")
                desc = get_traffic_text("bot_traffic_desc")
            else:
                risk_level = str(raw_ev.get("risk_level") or "INFO")
                label = str(raw_ev.get("threat_type") or "")
                desc = str(raw_ev.get("reason") or "")

            await _handle_classified_traffic_event(client, hid, event, risk_level, label, desc)
    finally:
        await asyncio.to_thread(sentinel_core_bridge.stop_security_pipeline)


async def _monitor_local_pve_traffic(client):
    """Запускает локальный watcher системных логов для локального хоста Proxmox (SecurityPipeline -> LogTailer fallback)."""
    import os
    import platform

    hid = client.host_id
    asyncio.create_task(cleanup_local_blocks_on_startup(host_id=hid))

    from modules.proxmox.monitor import state
    err_streak = 0
    rules_ready = False
    while True:
        tailer = None
        try:
            if not rules_ready:
                if platform.system() != "Linux" or os.geteuid() != 0:
                    await asyncio.to_thread(setup_iptables)
                    logging.warning("network_connections_monitoring_not_started_insufficient")
                    return
                if not await asyncio.to_thread(setup_iptables):
                    err_streak += 1
                    logging.warning("network_connections_monitoring_not_started_insufficient")
                    backoff_sec = min(10 * (2 ** min(err_streak - 1, 3)), 120)
                    await asyncio.sleep(backoff_sec)
                    continue
                rules_ready = True

            if getattr(settings, "core_pipeline_local_traffic", True):
                err_streak = 0
                ran_pipeline = await _run_local_security_pipeline(client, hid)
                if ran_pipeline:
                    continue

            log_path = find_kernel_log_path()
            if log_path:
                tailer = LogTailer(log_path, handle_traffic_log_line, host_id=hid)
            else:
                import shutil
                cmd = (
                    ["stdbuf", "-oL", "journalctl", "-k", "-f", "-n", "0"]
                    if shutil.which("stdbuf")
                    else ["journalctl", "-k", "-f", "-n", "0"]
                )
                tailer = LogTailer(cmd, handle_traffic_log_line, host_id=hid)
                logging.info("system_log_var_log_messages_not")

            state.traffic_tailer = tailer
            await tailer.start()
            err_streak = 0
            if tailer.task:
                await tailer.task
            logging.warning("traffic_tailer_stopped_for_restart: %s", tailer.source)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            err_streak += 1
            logging.error("error_in_traffic_handler", e)
        finally:
            if tailer:
                try:
                    await tailer.stop()
                except Exception:
                    pass
                if getattr(state, "traffic_tailer", None) is tailer:
                    state.traffic_tailer = None

        backoff_sec = 5 if err_streak == 0 else min(5 * (2 ** min(err_streak - 1, 4)), 60)
        await asyncio.sleep(backoff_sec)


async def _monitor_remote_pve_traffic(client):
    """Запускает SSH tailer-watcher трафика для удаленного хоста Proxmox VE."""
    if not client.ssh_server:
        return

    hid = client.host_id
    asyncio.create_task(cleanup_local_blocks_on_startup(host_id=hid))
    is_reconnect = False
    err_streak = 0
    while True:
        tailer = None
        try:
            if is_reconnect:
                ip = client.ssh_server["ip"]
                port = int(client.ssh_server.get("port", 22) or 22)
                while not await is_ssh_port_open(ip, port, timeout=2.0):
                    await asyncio.sleep(10)

            await setup_remote_pve_iptables(hid)

            remote_sh = (
                "if [ -f /var/log/kern.log ]; then exec tail -n 0 -F /var/log/kern.log; "
                "elif [ -f /var/log/messages ]; then exec tail -n 0 -F /var/log/messages; "
                "else (command -v stdbuf >/dev/null 2>&1 && exec stdbuf -oL journalctl -k -f -n 0 || exec journalctl -k -f -n 0); fi"
            )
            cmd = build_ssh_tailer_cmd(client.ssh_server, ["sh", "-c", remote_sh])
            tailer = LogTailer(cmd, handle_traffic_log_line, host_id=hid)
            await tailer.start()
            err_streak = 0
            if tailer.task:
                await tailer.task
            is_reconnect = True
            logging.warning("traffic_tailer_stopped_for_restart: remote PVE %s", hid)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            is_reconnect = True
            err_streak += 1
            logging.error("error_in_traffic_handler", e)
        finally:
            if tailer:
                try:
                    await tailer.stop()
                except Exception:
                    pass

        backoff_sec = 5 if err_streak == 0 else min(5 * (2 ** min(err_streak - 1, 4)), 60)
        await asyncio.sleep(backoff_sec)


async def monitor_lxc_traffic():
    """Запуск мониторинга трафика для всех настроенных хостов Proxmox (локального и удаленных)."""
    logging.info("starting_lxc_network_traffic_tracking")
    clients = proxmox_manager.iter_clients()
    tasks = []
    for client in clients:
        if client.is_local:
            tasks.append(asyncio.create_task(_monitor_local_pve_traffic(client)))
        elif client.ssh_server:
            tasks.append(asyncio.create_task(_monitor_remote_pve_traffic(client)))

    if not tasks:
        logging.warning("network_connections_monitoring_not_started_insufficient")
        return

    try:
        await asyncio.gather(*tasks)
    except asyncio.CancelledError:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise
