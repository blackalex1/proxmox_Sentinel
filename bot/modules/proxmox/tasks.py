import asyncio
import logging
from core.config import settings
from modules.proxmox.api import proxmox_manager
from core.messages.nodes import get_node_offline_alert, get_node_online_alert

# Кэш для мониторинга падений нод: (host_id, node_name)
offline_nodes_cache = set()


async def monitor_nodes():
    """Фоновая задача для алерта о падении нод на всех настроенных хостах Proxmox."""
    err_streak = 0
    while True:
        try:
            admin_ids = settings.get_admin_ids()
            if admin_ids:
                clients = proxmox_manager.iter_clients()
                multi = len(clients) > 1
                results = await asyncio.gather(
                    *(asyncio.to_thread(c.get_nodes) for c in clients),
                    return_exceptions=True,
                )

                for client, nodes in zip(clients, results):
                    if isinstance(nodes, Exception) or not nodes:
                        continue
                    for node in nodes:
                        node_name = node['node']
                        cache_key = (client.host_id, node_name)
                        display_node = f"[{client.display_name}] {node_name}" if multi else node_name
                        is_offline = (node.get('status') != "online")

                        if is_offline:
                            if cache_key not in offline_nodes_cache:
                                offline_nodes_cache.add(cache_key)
                                for admin_id in admin_ids:
                                    try:
                                        from modules.proxmox.monitor.utils import send_rich_message
                                        msg = get_node_offline_alert(display_node, node.get('status', 'offline'))
                                        await send_rich_message(admin_id, msg, parse_mode="markdown")
                                    except Exception:
                                        pass
                        else:
                            if cache_key in offline_nodes_cache:
                                offline_nodes_cache.remove(cache_key)
                                for admin_id in admin_ids:
                                    try:
                                        from modules.proxmox.monitor.utils import send_rich_message
                                        msg = get_node_online_alert(display_node)
                                        await send_rich_message(admin_id, msg, parse_mode="markdown")
                                    except Exception:
                                        pass
            err_streak = 0
        except asyncio.CancelledError:
            raise
        except Exception as e:
            err_streak += 1
            logging.error("error_in_background_proxmox_monitoring", e)

        sleep_sec = 60 if err_streak == 0 else min(60 * (2 ** min(err_streak - 1, 3)), 300)
        await asyncio.sleep(sleep_sec)
