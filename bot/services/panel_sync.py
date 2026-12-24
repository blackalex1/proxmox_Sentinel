import asyncio
import logging

from core.db import (
    approve_ip,
    cleanup_orphaned_approved_ips,
    execute_read_all,
    execute_write_many,
    is_valid_ip_or_cidr,
)
from core.spectre_client import spectre_manager


async def approve_and_sync_ip(username: str, ip: str) -> bool:
    """Одобряет IP в базе данных бота и синхронизирует его на релевантные панели Spectre."""
    res = await approve_ip(username, ip)
    if not res:
        return False

    try:
        found_clients = await spectre_manager.search_client_all(username)
        target_panel_names = {
            c.get("panel_name")
            for c in (found_clients or [])
            if isinstance(c, dict) and c.get("panel_name")
        }
        target_panels = [
            p for p in spectre_manager.iter_panels()
            if not target_panel_names or p.name in target_panel_names
        ]
        if target_panels:
            responses = await asyncio.gather(
                *(
                    panel.request("POST", "/api/security/allow-ip", json={"ip": ip, "email": username})
                    for panel in target_panels
                ),
                return_exceptions=True,
            )
            for panel, result in zip(target_panels, responses):
                if isinstance(result, Exception):
                    logging.warning(f"Failed syncing allow-ip for {username} ({ip}) to {panel.name}: {result}")
                    continue
                res_ok, resp = result
                if not res_ok or (isinstance(resp, dict) and resp.get("success") is False):
                    logging.warning(f"Panel {panel.name} rejected allow-ip for {username} ({ip}): {resp}")
    except Exception as e:
        logging.error(f"Error syncing allow-ip to panel: {e}")
    return res


async def sync_approved_ips_to_panels() -> None:
    """Двусторонняя синхронизация одобренных IP между БД бота и панелями Spectre."""
    try:
        if not spectre_manager.has_panels():
            return

        all_clients = await spectre_manager.search_client_all("")
        client_panels_map = {}
        active_emails = set()
        reachable_panels = set()
        panel_by_name = {p.name: p for p in spectre_manager.iter_panels()}
        pending_inserts = []

        for c in (all_clients or []):
            if not isinstance(c, dict):
                continue
            c_info = c.get("client")
            if not isinstance(c_info, dict):
                c_info = {}
            email = c.get("email") or c_info.get("email")
            p_name = c.get("panel_name")
            if p_name:
                reachable_panels.add(p_name)
            if email:
                active_emails.add(email)
                if p_name and p_name in panel_by_name:
                    client_panels_map.setdefault(email.lower(), set()).add(panel_by_name[p_name])

                allowed_ips_str = c_info.get("allowed_ips") or c_info.get("allowedIps") or ""
                if allowed_ips_str:
                    for panel_ip in allowed_ips_str.split(","):
                        panel_ip = panel_ip.strip()
                        if panel_ip and is_valid_ip_or_cidr(panel_ip):
                            pending_inserts.append((email, panel_ip))

        if pending_inserts:
            await execute_write_many(
                "INSERT OR IGNORE INTO approved_ips (username, ip) VALUES (?, ?)",
                list(dict.fromkeys(pending_inserts)),
            )

        total_configured_panels = spectre_manager.panel_count()
        if active_emails and len(reachable_panels) >= total_configured_panels:
            await cleanup_orphaned_approved_ips(active_emails)

        rows = await execute_read_all("SELECT username, ip FROM approved_ips")
        if not rows:
            return

        synced_count = 0
        for r in rows:
            username = r.get("username") if isinstance(r, dict) else r[0]
            ip = r.get("ip") if isinstance(r, dict) else r[1]
            if not username or not ip or not is_valid_ip_or_cidr(ip):
                continue
            target_panels = client_panels_map.get(username.lower(), set())
            if not target_panels:
                target_panels = set(spectre_manager.iter_panels())

            for panel in target_panels:
                try:
                    res_ok, res = await panel.request("POST", "/api/security/allow-ip", json={"ip": ip, "email": username})
                    if res_ok and isinstance(res, dict) and res.get("success"):
                        synced_count += 1
                except Exception as e:
                    logging.error(f"Error syncing approved IP {ip} for {username} to panel {panel.name}: {e}")
        if synced_count > 0:
            logging.info(f"[IP Sync] Successfully synced {synced_count} approved IP addresses to target panels.")
    except Exception as e:
        logging.error(f"Error in sync_approved_ips_to_panels: {e}")
