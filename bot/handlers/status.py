import logging
import html
import asyncio
from aiogram import Router, types, F
from aiogram.filters.command import Command
from aiogram.types import CallbackQuery
from core.config import settings
from core.messages.keyboards import get_button_text
from core.navigation import build_inline_nav_markup
from core.sender import send_rich_message, edit_rich_message, safe_callback_answer

router = Router(name="core_status_router")

def is_task_running(task_name: str) -> bool:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return False
    for t in asyncio.all_tasks(loop):
        if t.get_name() == task_name and not t.done():
            return True
    return False

async def get_system_status_text() -> str:
    from core.messages.nodes import get_system_status_table
    from modules.proxmox.api import proxmox_manager

    pve_configured = False
    pve_error = None
    pve_nodes = None

    try:
        clients = proxmox_manager.iter_clients()
        active_clients = [c for c in clients if c.proxmox]
        if active_clients:
            pve_configured = True
            multi = len(active_clients) > 1
            results = await asyncio.gather(
                *(asyncio.to_thread(c.get_nodes) for c in active_clients),
                return_exceptions=True,
            )
            pve_nodes = []
            for c, res in zip(active_clients, results):
                if isinstance(res, Exception):
                    pve_error = str(res)
                    continue
                for n in (res or []):
                    node_copy = dict(n)
                    if multi:
                        node_copy['node'] = f"[{c.display_name}] {node_copy.get('node', 'unknown')}"
                    pve_nodes.append(node_copy)
            if pve_nodes:
                pve_error = None
    except Exception as e:
        pve_error = str(e)
        
    services = {
        "resource_monitor": is_task_running("monitor_lxc_resources"),
        "auth_watcher": is_task_running("monitor_lxc_auth"),
        "ips_engine": is_task_running("monitor_lxc_traffic"),
        "remote_monitor": is_task_running("monitor_remote_server") if settings.remote_monitor_enable else None
    }
    
    panels_status = None
    try:
        from core.spectre_client import spectre_manager
        if spectre_manager.has_panels():
            panels_status = []
            
            async def _check_panel(p):
                try:
                    success, res = await asyncio.wait_for(p.request("GET", "/api/security/system-status"), timeout=2.5)
                    if success and isinstance(res, dict) and res.get("success"):
                        stats = res.get("stats", {})
                        counts = res.get("counts", {})
                        return {
                            "name": p.name,
                            "status": "online",
                            "cpu": stats.get("cpu", 0),
                            "online": counts.get("online_clients", 0),
                            "total": counts.get("total_clients", 0),
                            "url": p.url
                        }
                    elif success and isinstance(res, dict):
                        return {
                            "name": p.name,
                            "status": "online",
                            "url": p.url
                        }
                    else:
                        err = res.get("error", "offline") if isinstance(res, dict) else "offline"
                        return {
                            "name": p.name,
                            "status": "offline",
                            "error": err
                        }
                except Exception as e:
                    return {
                        "name": p.name,
                        "status": "offline",
                        "error": str(e)
                    }

            tasks = [_check_panel(p) for p in spectre_manager.iter_panels()]
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for res in results:
                if isinstance(res, dict):
                    panels_status.append(res)
    except Exception as e:
        logging.debug("failed_gathering_panels_for_status", e)
    
    return get_system_status_table(
        pve_nodes=pve_nodes,
        pve_error=pve_error,
        pve_configured=pve_configured,
        services=services,
        panels=panels_status
    )

@router.message(Command("status"))
async def cmd_status(message: types.Message):
    response_text = await get_system_status_text()
    kb = build_inline_nav_markup(
        refresh_cb="status_check",
        refresh_text=get_button_text("btn_refresh_status"),
        refresh_style="primary",
    )
    await send_rich_message(
        chat_id=message.chat.id,
        text=response_text,
        reply_markup=kb
    )

@router.callback_query(F.data == "status_check")
async def callback_status_check(callback: CallbackQuery):
    response_text = await get_system_status_text()
    kb = build_inline_nav_markup(
        refresh_cb="status_check",
        refresh_text=get_button_text("btn_refresh_status"),
        refresh_style="primary",
    )
    
    try:
        if callback.message:
            await edit_rich_message(
                chat_id=callback.message.chat.id,
                message_id=callback.message.message_id,
                text=response_text,
                reply_markup=kb
            )
    except Exception as e:
        logging.error("error_showing_systems_status", e)
    finally:
        await safe_callback_answer(callback)

