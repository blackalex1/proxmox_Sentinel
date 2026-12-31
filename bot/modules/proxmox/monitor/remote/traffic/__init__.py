import asyncio
import html
import json
import re
import datetime
import logging
import time
from typing import Optional, Tuple, Dict, Any, List
from core.config import settings
from core.db import is_whitelisted
from core.firewall_common import find_ss_process_by_port, match_ss_local_port
from core.runtime_state import GoSyncedThrottleDict

from modules.proxmox.monitor.utils import send_alert_to_admins
from core.messages.traffic import (
    get_ips_investigation_success_alert,
    get_ips_investigation_failed_alert,
    get_ips_sensitive_access_alert,
    get_ips_hysteria_attack_alert,
    get_ips_xray_attack_alert,
    get_ips_whitelisted_alert,
    get_ips_process_killed_alert,
    get_ips_process_warning_alert,
    get_ips_vps_suspicious_alert,
    get_traffic_text,
    is_unusual_port_label,
)
from ..ssh import run_remote_ssh_cmd
from .firewall import block_remote_ip, cleanup_remote_blocks_on_startup, setup_remote_vps_iptables, cleanup_remote_vps_iptables
from core.rich import build_copy_inline_button, build_inline_button
from aiogram.types import InlineKeyboardMarkup

# Память для троттлинга алертов трафика удаленного VPS (key -> monotonic timestamp)
recent_remote_traffic_alerts: Dict[str, float] = GoSyncedThrottleDict(("remote",))
_remote_storm_counters: Dict[str, Tuple[int, float]] = GoSyncedThrottleDict(("remote",))
active_investigations = set()
_ALERT_THROTTLE_TTL = 300.0
_ALERT_THROTTLE_MAX = 2000


def _evaluate_remote_throttle(
    alert_key: str,
    *,
    cooldown_sec: int,
    storm_key: str = "",
    storm_window_sec: int = 0,
    storm_limit: int = 0,
    now: Optional[float] = None,
) -> bool:
    """Evaluates VPS alert cooldown & anti-storm limits via Go Guard AlertThrottleManager with Python fallback."""
    from core import sentinel_core_bridge

    go_res = sentinel_core_bridge.evaluate_alert_throttle(
        "remote",
        alert_key,
        storm_key,
        cooldown_sec=cooldown_sec,
        storm_window_sec=storm_window_sec,
        storm_limit=storm_limit,
    )
    if go_res is not None:
        return bool(go_res.get("allowed", False))

    ts_now = time.monotonic() if now is None else now
    _prune_remote_throttle(ts_now)
    if storm_key and storm_window_sec > 0 and storm_limit > 0:
        storm_count, storm_ts = _remote_storm_counters.get(storm_key, (0, 0.0))
        if ts_now - storm_ts > storm_window_sec:
            storm_info = (1, ts_now)
        else:
            storm_info = (storm_count + 1, storm_ts)
        _remote_storm_counters[storm_key] = storm_info
        if storm_info[0] > storm_limit:
            return False

    if alert_key and cooldown_sec > 0:
        last_alert = recent_remote_traffic_alerts.get(alert_key, 0.0)
        if ts_now - last_alert < cooldown_sec:
            return False
        recent_remote_traffic_alerts[alert_key] = ts_now
    return True


def _prune_remote_throttle(now: float) -> None:
    """Evicts expired entries so the throttle maps stay bounded."""
    if len(recent_remote_traffic_alerts) <= _ALERT_THROTTLE_MAX and not _remote_storm_counters and now % 60 > 5:
        return
    cutoff = now - _ALERT_THROTTLE_TTL
    stale = [
        k for k, ts in recent_remote_traffic_alerts.items()
        if isinstance(ts, (int, float)) and ts < cutoff
    ]
    for k in stale:
        recent_remote_traffic_alerts.pop(k, None)
    while len(recent_remote_traffic_alerts) > _ALERT_THROTTLE_MAX:
        recent_remote_traffic_alerts.pop(next(iter(recent_remote_traffic_alerts)), None)

    stale_storm = [k for k, (_, ts) in _remote_storm_counters.items() if now - ts > _ALERT_THROTTLE_TTL]
    for k in stale_storm:
        _remote_storm_counters.pop(k, None)


def _build_vps_alert_keyboard(target_ip: str) -> InlineKeyboardMarkup:
    """Формирует единую клавиатуру Варианта 1 для WARN/ALERT-уведомлений VPS."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            build_inline_button(
                get_traffic_text("btn_allow_ip_everywhere"),
                callback_data=f"qwl:global:ip:{target_ip}",
                style="success",
                emoji_key="globe",
            ),
            build_copy_inline_button(
                get_traffic_text("btn_copy_ip"),
                target_ip,
                fallback_callback=f"copy:ip:{target_ip}",
            ),
        ],
        [
            build_inline_button(
                get_traffic_text("btn_open_bans"),
                callback_data="ban_center_main",
                style="danger",
                emoji_key="ban",
            ),
            build_inline_button(
                get_traffic_text("btn_open_status"),
                callback_data="status_check",
                style="primary",
                emoji_key="chart",
            ),
        ],
    ])

def parse_remote_iptables_line(line):
    """Парсинг логов iptables с префиксами REMOTE_CONN / REMOTE_CONN_OUT через Go-ядро sentinel_core."""
    from core import sentinel_core_bridge
    return sentinel_core_bridge.parse_iptables_line(line)


def _match_ss_local_port(line: str, spt: int) -> bool:
    """Matches spt strictly against the Local Address:Port column of `ss -atnup`."""
    return match_ss_local_port(line, spt)


async def get_and_kill_remote_process(server, spt):
    """
    Находит и убивает процесс по порту источника на удаленном сервере VPS по SSH.
    Возвращает кортеж (proc_name, pid) в случае успеха, иначе (None, None).
    """
    try:
        spt_int = int(spt)
    except (TypeError, ValueError):
        return None, None
    node_name = f"vps_{server['ip']}"
    try:
        success, stdout, stderr = await asyncio.wait_for(run_remote_ssh_cmd(server, ["ss -atnup"]), timeout=5.0)
        if not success:
            logging.error("remote_ips_failed_to_execute_ss_-atnup", server['ip'], stderr)
            return None, None
            
        ss_match = find_ss_process_by_port(stdout, spt_int)
        if ss_match.get("has_process"):
            proc_name = str(ss_match.get("process_name") or "")
            pid = int(ss_match.get("pid") or 0)
            if proc_name and pid > 0:
                proc_name_lower = proc_name.lower().strip()
                is_critical = (
                    any(kw in proc_name_lower for kw in ["hysteria", "xray", "sing-box"]) or
                    settings.is_process_whitelisted(proc_name) or
                    await is_whitelisted(node_name, process=proc_name)
                )
                if is_critical:
                    logging.info("remote_ips_process_pid_whitelisted_termination_cancelled", server['ip'], proc_name, pid)
                    return proc_name, "WHITELISTED"

                kill_success, _, kill_err = await asyncio.wait_for(
                    run_remote_ssh_cmd(server, [f"kill -9 {pid}"]),
                    timeout=5.0,
                )
                if kill_success:
                    logging.info("remote_ips_process_pid_port_vps_successfully_terminated", server['ip'], proc_name, pid, spt_int)
                    return proc_name, str(pid)
                else:
                    logging.error("remote_ips_failed_terminate_process_pid_vps", server['ip'], proc_name, pid, kill_err)
                    return proc_name, None
    except Exception as e:
        logging.error("remote_ips_error_searching_and_killing_process", server['ip'], e)
    return None, None

async def resolve_cascaded_tunnel_name(target_panel, server, vps_client_email: Optional[str] = None, proto: str = "TCP") -> str:
    """
    Определяет точное и реальное название туннеля между upstream LXC-панелью и удаленным VPS.
    Берет реальный remark/tag/protocol из БД Outbounds панели LXC или зарегистрированное имя ноды VPS.
    Никаких заглушек.
    """
    from core.spectre_client import spectre_manager
    vps_ip = server['ip']
    vps_panel = spectre_manager.get_panel_by_vps_ip(vps_ip)
    vps_display_name = vps_panel.name if vps_panel else f"VPS {vps_ip}"
    
    matched_ob = None
    if target_panel:
        try:
            outbounds = await target_panel.get_outbounds()
            for ob in outbounds:
                ob_settings_str = json.dumps(ob.get("settings", {}))
                ob_stream_str = json.dumps(ob.get("streamSettings", {}))
                ob_tag = ob.get("tag", "")
                ob_remark = ob.get("remark", "")
                if vps_ip in ob_settings_str or vps_ip in ob_stream_str or vps_ip in ob_tag or vps_ip in ob_remark:
                    matched_ob = ob
                    break
        except Exception as e:
            logging.debug(f"Error resolving outbound tunnel from {target_panel.name}: {e}")
            
    if matched_ob:
        ob_name = matched_ob.get("remark") or matched_ob.get("tag")
        ob_protocol = (matched_ob.get("protocol") or proto).upper()
        if vps_client_email and vps_client_email != "phone":
            return f"{ob_name} ({ob_protocol}) [{vps_client_email}]"
        return f"{ob_name} ({ob_protocol})"
        
    if vps_client_email and vps_client_email != "phone":
        return f"{vps_client_email} ({vps_display_name})"
        
    return f"{vps_display_name} ({proto.upper()})"


async def _safe_get_client_by_connection(
    manager,
    client_ip,
    dst_ip,
    port,
    source_type,
    source_id,
    strict_target_only=True,
    use_cache=True,
):
    call_variants = [
        {"strict_target_only": strict_target_only, "use_cache": use_cache},
        {"strict_target_only": strict_target_only},
        {},
    ]
    for extra_kwargs in call_variants:
        try:
            return await asyncio.wait_for(
                manager.get_client_by_connection(
                    client_ip=client_ip,
                    dst_ip=dst_ip,
                    port=port,
                    source_type=source_type,
                    source_id=source_id,
                    **extra_kwargs,
                ),
                timeout=5.0,
            )
        except TypeError:
            continue
        except Exception:
            return None
    return None


async def _find_upstream_lxc_culprit(
    spectre_manager,
    dst_ip,
    dpt,
    exclude_email=None,
    exclude_vps_ip=None,
    *,
    use_cache=True,
):
    """Searches upstream panels (LXC across all PVE hosts + external manual panels) for matching dst_ip:dpt."""
    if hasattr(spectre_manager, "get_upstream_panels"):
        candidates = spectre_manager.get_upstream_panels(exclude_vps_ip=exclude_vps_ip)
    else:
        candidates = spectre_manager.get_lxc_panels()

    for p in candidates:
        try:
            p_hid = getattr(p, "pve_host_id", None)
            if p.source_type == "lxc":
                req_source_id = f"{p_hid}:{p.identifier}" if p_hid else str(p.identifier)
            else:
                req_source_id = str(p.identifier or p.url or p.name)

            res_conn = await _safe_get_client_by_connection(
                spectre_manager,
                client_ip=None,
                dst_ip=dst_ip,
                port=dpt,
                source_type=p.source_type,
                source_id=req_source_id,
                strict_target_only=True,
                use_cache=use_cache,
            )
            if res_conn:
                email, panel, _source, _real_ip, tag = res_conn
                if (
                    email
                    and email != exclude_email
                    and panel
                    and str(panel.identifier) == str(p.identifier)
                    and getattr(panel, "pve_host_id", None) == p_hid
                    and getattr(panel, "source_type", None) == p.source_type
                ):
                    return email, panel, tag
        except Exception as e:
            logging.debug(f"Investigation error on upstream panel {p.name}: {e}")
    return None, None, None


async def _disable_client_or_skip_if_banned(spectre_manager, panel, email: str):
    """Disables client on target panel or everywhere; returns None if already blocked."""
    if panel:
        success_req, res_req = await panel.request("POST", "/api/security/disable-client", data={"email": email})
        msg = res_req.get("msg", "") if isinstance(res_req, dict) else ""
        if success_req and "already blocked" in msg.lower():
            logging.info("Client %s is already blocked on %s, skipping duplicate alert", email, panel.name)
            return None
        ok = success_req and (res_req.get("success", False) if isinstance(res_req, dict) else False)
        return [(panel.name, ok, msg or ("OK" if ok else "Error"))]

    block_res = await spectre_manager.disable_client_everywhere(email)
    all_already_blocked = len(block_res) > 0 and all(
        "already blocked" in item[2].lower() or "not found" in item[2].lower()
        for item in block_res
    )
    if all_already_blocked:
        logging.info("Client %s was already blocked everywhere, skipping duplicate alert", email)
        return None
    return block_res


async def investigate_and_resolve_remote_attack(server, dst_ip, dpt, tunnel_email, proto, src_ip, spt, source="tunnel"):
    """
    Асинхронная задача универсального расследования каскадной атаки:
    1. Ждет 1.5 секунды, чтобы логи прокси на upstream-панелях (LXC) записались.
    2. Опрашивает все локальные LXC панели в поисках реального клиента по IP/порту назначения.
    3. Если виновник найден (например, phone на LXC 104):
       - Перманентно банит виновника на его домашней панели LXC.
       - Гарантирует, что транзитный туннель на VPS (tunnel_email) разблокирован и активен.
       - Отправляет админам отчет о завершении расследования.
    4. Если виновник не найден на upstream-панелях (прямой клиент VPS):
       - Если это был временный бан туннеля Hysteria, оставляет в бане и шлет отчет с кнопкой.
       - Если это клиент Xray/Sing-box на VPS, блокирует его на панели VPS.
    """
    inv_key = (server['ip'], dst_ip, dpt)
    if inv_key in active_investigations:
        logging.info("Investigation for %s is already running, skipping duplicate task", inv_key)
        return
    active_investigations.add(inv_key)
    
    try:
        from core.spectre_client import spectre_manager
        
        # 1. Ждем запись логов
        await asyncio.sleep(1.5)
        
        # 2. Ищем виновника на upstream LXC и ручных панелях напрямую в их логах
        culprit_client, target_panel, inbound_tag = await _find_upstream_lxc_culprit(
            spectre_manager, dst_ip, dpt, exclude_email=tunnel_email, exclude_vps_ip=server['ip'], use_cache=False
        )
                
        timestamp = datetime.datetime.now().strftime("%H:%M:%S")
        
        if culprit_client:
            # Фаза 2: Нарушитель найден на upstream LXC!
            block_res = await _disable_client_or_skip_if_banned(spectre_manager, target_panel, culprit_client)
            if block_res is None:
                return
                
            _, block_details = spectre_manager.parse_action_results(block_res, action="ban")
            block_details_str = "\n".join(block_details)
            
            # Гарантируем разбан транзитного туннеля на панели этого VPS
            vps_panel = spectre_manager.get_panel_by_vps_ip(server['ip'])
            if vps_panel and tunnel_email:
                success, res = await vps_panel.request("POST", "/api/security/enable-client", data={"email": tunnel_email})
                res_msg = res.get("msg", "OK") if isinstance(res, dict) else "OK"
                res_ok = res.get("success", False) if isinstance(res, dict) else False
                unblock_res = [(vps_panel.name, success and res_ok, res_msg)]
            elif tunnel_email:
                unblock_res = await spectre_manager.enable_client_everywhere(tunnel_email)
            else:
                unblock_res = []
                
            _, unblock_details = (
                spectre_manager.parse_action_results(unblock_res, action="unban")
                if unblock_res
                else ("", [get_traffic_text("remote_tunnel_active")])
            )
            unblock_details_str = "\n".join(unblock_details)
            
            real_tunnel_display = await resolve_cascaded_tunnel_name(target_panel, server, vps_client_email=tunnel_email if tunnel_email != culprit_client else None, proto=proto)
            
            msg = get_ips_investigation_success_alert(
                culprit_client, real_tunnel_display, target_panel.name if target_panel else 'LXC',
                server['ip'], dst_ip, dpt, block_details_str, unblock_details_str, timestamp,
                inbound_tag=inbound_tag
            )
            await send_alert_to_admins(msg, parse_mode="markdown")
            
            from core.db import log_ips_incident
            await log_ips_incident(attacker_ip=src_ip, tunnel_name=f"Cascaded-{target_panel.name if target_panel else 'LXC'}", attacker_email=culprit_client, reaction_time="< 2.0s")
            
            # Отчёт мастер-панели (если этот бот — слейв, иначе no-op)
            await spectre_manager.report_investigation_to_master(
                action="investigation_result",
                culprit_email=culprit_client,
                tunnel_email=tunnel_email,
                details=f"dst={dst_ip}:{dpt}, vps={server['ip']}, route={target_panel.name if target_panel else 'unknown'}->tunnel->vps"
            )
        else:
            # Фаза 2: Виновник на LXC не найден (прямой клиент VPS или атака непосредственно туннеля)
            if source == "hysteria":
                xray_logs_summary = ""
                hysteria_logs_summary = ""
                
                # Сбор логов с LXC контейнеров
                for p in spectre_manager.get_lxc_panels():
                    try:
                        xray_paths = ["/var/log/xray/access.log", "/var/log/xray/error.log", "/app/bin/xray.log", "/app/bin/singbox.log"]
                        if p.env_path:
                            base_dir = p.env_path.replace("/config/.env", "")
                            xray_paths.append(f"{base_dir}/bin/xray.log")
                            xray_paths.append(f"{base_dir}/bin/singbox.log")
                        
                        lines = None
                        for path in xray_paths:
                            lines = await spectre_manager._read_log_lines(p, path)
                            if lines:
                                break
                        if lines:
                            last_lines = [html.escape(l) for l in lines[-5:]]
                            xray_logs_summary += get_traffic_text(
                                "remote_logs_lxc_header",
                                panel_name=html.escape(p.name),
                                logs="\n".join(last_lines),
                            )
                    except Exception as e:
                        logging.error(f"Failed to gather LXC logs: {e}")
                            
                # Сбор логов Hysteria с VPS
                try:
                    vps_panel = spectre_manager.get_panel_by_vps_ip(server['ip'])
                    lines = None
                    if vps_panel:
                        hysteria_paths = ["/var/log/hysteria.log"]
                        if vps_panel.env_path:
                            base_dir = vps_panel.env_path.replace("/config/.env", "")
                            hysteria_paths.append(f"{base_dir}/bin/hysteria.log")
                        for path in hysteria_paths:
                            lines = await spectre_manager._read_log_lines(vps_panel, path)
                            if lines:
                                break
                    if not lines:
                        success_ssh, stdout_ssh, _ = await run_remote_ssh_cmd(server, ["tail", "-n", "10", "/var/log/hysteria.log"])
                        if success_ssh and stdout_ssh:
                            lines = stdout_ssh.splitlines()
                    if lines:
                        clean_lines = [html.escape(re.sub(r'\x1b\[[0-9;]*[a-zA-Z]', '', line)) for line in lines[-5:]]
                        hysteria_logs_summary += get_traffic_text(
                            "remote_logs_hysteria_header",
                            ip=html.escape(str(server['ip'])),
                            logs="\n".join(clean_lines),
                        )
                except Exception as e:
                    logging.error(f"Failed to gather VPS logs: {e}")
                    
                logs_text = xray_logs_summary + hysteria_logs_summary
                if not logs_text.strip():
                    logs_text = get_traffic_text("remote_logs_empty")
                    
                keyboard = InlineKeyboardMarkup(inline_keyboard=[
                    [
                        build_inline_button(
                            get_traffic_text("btn_unban_tunnel"),
                            callback_data=f"unban_tunnel:{tunnel_email}",
                            style="primary",
                            emoji_key="lock",
                        )
                    ]
                ])
                
                msg = get_ips_investigation_failed_alert(
                    tunnel_email, dst_ip, dpt, logs_text, timestamp
                )
                await send_alert_to_admins(msg, parse_mode="markdown", reply_markup=keyboard)
            else:
                # Прямой клиент Xray/Singbox на самом VPS — перманентно баним его на панели VPS
                vps_panel = spectre_manager.get_panel_by_vps_ip(server['ip'])
                block_res = await _disable_client_or_skip_if_banned(spectre_manager, vps_panel, tunnel_email)
                if block_res is None:
                    return
                    
                _, block_details = spectre_manager.parse_action_results(block_res, action="ban")
                block_details_str = "\n".join(block_details)
                
                proc_name, killed_pid = await get_and_kill_remote_process(server, spt)
                proc_info = (
                    get_traffic_text("remote_proc_info", proc_name=html.escape(proc_name), killed_pid=killed_pid)
                    if proc_name and killed_pid
                    else ""
                )
                msg = get_ips_xray_attack_alert(
                    server['ip'], tunnel_email, proto, src_ip, spt, dst_ip, dpt, block_details_str, proc_info, timestamp
                )
                await send_alert_to_admins(msg, parse_mode="markdown")
    finally:
        active_investigations.discard(inv_key)


async def handle_remote_traffic_line(line, server=None):
    """Парсинг сетевых алертов iptables удаленного VPS."""
    if not server:
        return
    try:
        event = parse_remote_iptables_line(line)
        if not event:
            return
            
        proto = event['proto']
        src = event['src']
        dst = event['dst']
        spt = event['spt']
        dpt = event['dpt']
        direction = event['direction']
        
        if dst in ['127.0.0.1', '::1', 'localhost'] or src in ['127.0.0.1', '::1', 'localhost'] or dst == src:
            return
            
        is_sensitive = settings.is_sensitive_lxc_port(dpt)
        
        now = time.monotonic()
        _prune_remote_throttle(now)
        throttle_key = f"remote_traffic_{server['ip']}_{direction}_{src}_{dst}_{dpt}"
        
        if direction == 'IN' and is_sensitive:
            if not getattr(settings, "remote_alert_inbound_sensitive", False):
                return
            if int(dpt) == 22:
                from core.runtime_state import active_ansible_targets, is_ansible_target_active
                if is_ansible_target_active(server['ip']) or server['ip'] in active_ansible_targets:
                    from .helpers import get_bot_public_ip
                    auto_ip = await get_bot_public_ip()
                    if auto_ip and src == auto_ip:
                        return
            if not settings.is_trusted_admin_ip(src):
                storm_key = f"remote_in_sens_storm_{server['ip']}_{dpt}"
                if not _evaluate_remote_throttle(
                    throttle_key,
                    cooldown_sec=300,
                    storm_key=storm_key,
                    storm_window_sec=60,
                    storm_limit=3,
                    now=now,
                ):
                    return

                node_name = f"vps_{server['ip']}"
                if await is_whitelisted(node_name, ip=src, port=dpt):
                    logging.info("remote_ips_incoming_connection_from_to_is", server['ip'], src, dpt)
                    return

                timestamp = datetime.datetime.now().strftime("%H:%M:%S")
                msg = get_ips_sensitive_access_alert(
                    server['ip'], proto, src, spt, dst, dpt, timestamp
                )
                await send_alert_to_admins(msg, parse_mode="markdown", reply_markup=_build_vps_alert_keyboard(src))
        elif direction == 'OUT' and is_sensitive:
            if not _evaluate_remote_throttle(throttle_key, cooldown_sec=60, now=now):
                return

            node_name = f"vps_{server['ip']}"
            if await is_whitelisted(node_name, ip=dst, port=dpt):
                logging.info("remote_ips_outgoing_connection_to_is_whitelisted", server['ip'], dst, dpt)
                return
            
            timestamp = datetime.datetime.now().strftime("%H:%M:%S")
            from core.spectre_client import spectre_manager

            # 1. Сначала проверяем, не пришел ли этот трафик через каскад с домашней LXC/VM-панели
            upstream_panels = (
                spectre_manager.get_upstream_panels(exclude_vps_ip=server['ip'])
                if hasattr(spectre_manager, "get_upstream_panels")
                else spectre_manager.get_lxc_panels()
            )
            culprit_client, target_panel, upstream_inbound_tag = await _find_upstream_lxc_culprit(
                spectre_manager, dst, dpt, exclude_vps_ip=server['ip']
            )

            # 2. Ищем учетную запись на самом удаленном VPS (строго на этом VPS)
            res_connection = None
            try:
                raw_conn = await _safe_get_client_by_connection(
                    spectre_manager,
                    client_ip=None,
                    dst_ip=dst,
                    port=dpt,
                    source_type='vps',
                    source_id=server['ip'],
                    strict_target_only=True
                )
                if raw_conn and raw_conn[1] is not None and raw_conn[1].source_type == 'vps' and str(raw_conn[1].identifier) == str(server['ip']):
                    res_connection = raw_conn
            except Exception as e:
                logging.error(f"Error resolving remote traffic client on VPS: {e}")


            # СЦЕНАРИЙ 1: Найден реальный нарушитель на домашней LXC-панели!
            if culprit_client:
                # Блокируем ТОЛЬКО нарушителя на его домашней панели LXC
                block_res = await _disable_client_or_skip_if_banned(spectre_manager, target_panel, culprit_client)
                if block_res is None:
                    return
                _, block_details = spectre_manager.parse_action_results(block_res, action="ban")
                block_details_str = "\n".join(block_details)
                
                # Реальное имя туннеля (из БД outbounds панели LXC или ноды VPS)
                vps_inbound_account = res_connection[0] if (res_connection and res_connection[0] != culprit_client) else None
                real_tunnel_display = await resolve_cascaded_tunnel_name(target_panel, server, vps_client_email=vps_inbound_account, proto=proto)
                
                # Гарантируем, что транзитный аккаунт на VPS НЕ заблокирован (сохраняем туннель для всех)
                if vps_inbound_account:
                    vps_panel = spectre_manager.get_panel_by_vps_ip(server['ip'])
                    if vps_panel:
                        await vps_panel.request("POST", "/api/security/enable-client", data={"email": vps_inbound_account})
                        
                unblock_details_str = get_traffic_text(
                    "remote_transit_active",
                    ip=html.escape(str(server['ip'])),
                    tunnel=html.escape(real_tunnel_display),
                )
                
                from core.db import log_ips_incident
                await log_ips_incident(attacker_ip=src, tunnel_name=f"Cascaded-{target_panel.name if target_panel else 'LXC'}", attacker_email=culprit_client, reaction_time="< 0.5s")
                
                msg = get_ips_investigation_success_alert(
                    culprit_client, real_tunnel_display, target_panel.name if target_panel else 'LXC',
                    server['ip'], dst, dpt, block_details_str, unblock_details_str, timestamp,
                    inbound_tag=upstream_inbound_tag
                )
                await send_alert_to_admins(msg, parse_mode="markdown")
                return

            # СЦЕНАРИЙ 2: На LXC виновник сразу не найден, но на VPS зафиксировано соединение

            if res_connection:
                email, panel, source, real_client_ip, inbound_tag = res_connection
                src_display = f"{src} ({real_client_ip})" if real_client_ip else src
                
                # Защита от спама и повторных расследований для уже заблокированного туннеля/клиента
                tunnel_throttle_key = f"banned_tunnel_{server['ip']}_{email}"
                if now - recent_remote_traffic_alerts.get(tunnel_throttle_key, 0) < 60:
                    logging.debug("Tunnel %s is in cooldown, skipping redundant alert", email)
                    return

                # Если у нас есть подключенные upstream-панели (LXC или внешние VM), запускаем расследование с задержкой 1.5с
                if upstream_panels:
                    if source == "hysteria":
                        if panel:
                            await panel.request("POST", "/api/security/disable-client", data={"email": email})
                        recent_remote_traffic_alerts[tunnel_throttle_key] = now
                        msg = get_ips_hysteria_attack_alert(
                            server['ip'],
                            email,
                            proto,
                            src_display,
                            spt,
                            dst,
                            dpt,
                            get_traffic_text("remote_tunnel_frozen", target=html.escape(panel.name if panel else str(server['ip']))),
                            timestamp,
                        )
                        await send_alert_to_admins(msg, parse_mode="markdown")
                        
                    inv_key = (server['ip'], dst, dpt)
                    if inv_key not in active_investigations:
                        asyncio.create_task(investigate_and_resolve_remote_attack(server, dst, dpt, email, proto, src, spt, source=source))
                    return
                else:
                    # Это автономный VPS без каскадных LXC панелей — баним прямого клиента VPS
                    start_time = time.monotonic()
                    block_res = await _disable_client_or_skip_if_banned(spectre_manager, panel, email)
                    if block_res is None:
                        return
                        
                    recent_remote_traffic_alerts[tunnel_throttle_key] = now
                        
                    reaction_time = f"{time.monotonic() - start_time:.3f}s"
                    from core.db import log_ips_incident
                    await log_ips_incident(attacker_ip=src, tunnel_name="Direct-VPS", attacker_email=email, reaction_time=reaction_time)
                    
                    _, block_details = spectre_manager.parse_action_results(block_res, action="ban")
                    block_details_str = "\n".join(block_details)
                    
                    proc_name, killed_pid = await get_and_kill_remote_process(server, spt)
                    proc_info = (
                        get_traffic_text("remote_proc_info", proc_name=html.escape(proc_name), killed_pid=killed_pid)
                        if proc_name and killed_pid
                        else ""
                    )
                    msg = get_ips_xray_attack_alert(
                        server['ip'], email, proto, src_display, spt, dst, dpt, block_details_str, proc_info, timestamp, inbound_tag=inbound_tag
                    )
                    await send_alert_to_admins(msg, parse_mode="markdown")
                    return
            
            # Если клиент не определен, пытаемся найти и завершить процесс по порту
            proc_name, killed_pid = await get_and_kill_remote_process(server, spt)
            
            if proc_name and killed_pid:
                if killed_pid == "WHITELISTED":
                    msg = get_ips_whitelisted_alert(
                        server['ip'], proc_name, proto, src, spt, dst, dpt, timestamp
                    )
                else:
                    # Процесс убит
                    from core.db import log_ips_incident
                    await log_ips_incident(attacker_ip=src, tunnel_name="Process", attacker_email=f"Process: {proc_name}", reaction_time="< 1.0s")
                    
                    msg = get_ips_process_killed_alert(
                        server['ip'], proc_name, killed_pid, proto, src, spt, dst, dpt, timestamp
                    )
            else:
                msg = get_ips_process_warning_alert(
                    server['ip'], proc_name, proto, src, spt, dst, dpt, timestamp
                )
                await send_alert_to_admins(msg, parse_mode="markdown", reply_markup=_build_vps_alert_keyboard(dst))
                return
            await send_alert_to_admins(msg, parse_mode="markdown")
        elif not is_sensitive:
            target_ip = src if direction == 'IN' else dst
            if direction == 'IN' and settings.is_trusted_admin_ip(src):
                return

            from core import sentinel_core_bridge
            lang = getattr(settings, "bot_language", "ru") or "ru"
            classify_ev = dict(event)
            classify_ev.setdefault("source_scope", "vps")
            risk_level, label, desc = sentinel_core_bridge.classify_connection(
                classify_ev,
                policy=settings.get_classifier_policy_defaults(),
                lang=lang,
            )
            if risk_level not in ("WARNING", "CRITICAL"):
                return

            node_name = f"vps_{server['ip']}"
            if await is_whitelisted(node_name, ip=target_ip, port=dpt):
                return

            # Защита от спама и троттлинг через Go AlertThrottleManager (с fallback на dicts)
            storm_key = (
                f"remote_storm_{server['ip']}"
                if (direction == 'OUT' and is_unusual_port_label(label))
                else ""
            )
            susp_key = f"remote_suspicious_{server['ip']}_{direction}_{target_ip}_{dpt}"
            if not _evaluate_remote_throttle(
                susp_key,
                cooldown_sec=30,
                storm_key=storm_key,
                storm_window_sec=30,
                storm_limit=3,
                now=now,
            ):
                return

            timestamp = datetime.datetime.now().strftime("%H:%M:%S")
            msg = get_ips_vps_suspicious_alert(
                server['ip'], label, desc, direction, proto, src, spt, dst, dpt, timestamp
            )
            await send_alert_to_admins(msg, parse_mode="markdown", reply_markup=_build_vps_alert_keyboard(target_ip))
    except Exception as e:
        logging.error("error_traffic_logs_handler_remote_server", server['ip'], e)

