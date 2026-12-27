import asyncio
import logging
import time

from core.bot import bot, dp
from core.config import ensure_runtime_environment, settings
from core.middlewares import AdminFilter
from core.task_registry import cancel_all_background_tasks, spawn_background_task

from handlers import router as core_router
from modules.proxmox.handlers import router as proxmox_router
from modules.proxmox.tasks import monitor_nodes as proxmox_monitor
from modules.ansible.handlers.playbooks import router as ansible_router
import modules.ansible.handlers.setup
import modules.ansible.handlers.setup_lxc
import modules.ansible.handlers.setup_vps
import modules.ansible.handlers.setup_host

from core.proxy_rotator import proxy_rotator, safe_swap_bot_session, handle_telegram_connection_failure


async def main():
    logging.info("bot_is_starting")

    ensure_runtime_environment()

    # Верификация .env конфигурации
    try:
        from core.env_verifier import verify_env_configuration
        verify_env_configuration()
    except Exception as e:
        logging.error("error_verifying_env", e)

    # Автоматическая проверка и генерация SSH-ключей ED25519 для Ansible
    try:
        from modules.ansible.keys import check_and_generate_ansible_keys
        check_and_generate_ansible_keys(settings.get_ansible_playbooks_dir())

    except Exception as e:
        logging.error("failed_to_verify_generate_ansible_ssh_keys", e)

    try:
        from core.db import init_db
        init_db()
    except Exception as e:
        logging.error("Failed to initialize database: %s", e)

    try:
        from core.sentinel_core_bridge import apply_runtime_core_config
        apply_runtime_core_config(settings)
    except Exception as e:
        logging.debug("Failed to apply runtime sentinel-core config: %s", e)



    primary_proxy_endpoint = None
    session_kwargs = {}
    
    # Настройка прокси и альтернативного Bot API сервера
    if settings.proxy_url or settings.telegram_api_server:
        try:
            from aiogram.client.session.aiohttp import AiohttpSession
            from aiogram.client.telegram import TelegramAPIServer
            
            custom_api = None
            if settings.telegram_api_server:
                custom_api = TelegramAPIServer.from_base(settings.telegram_api_server)
                logging.info("using_alternative_bot_api_server", settings.telegram_api_server)
            
            if custom_api:
                session_kwargs['api'] = custom_api
            
            session = None
            
            if settings.proxy_url:
                safe_url = settings.proxy_url
                if '@' in settings.proxy_url:
                    proto = settings.proxy_url.split('://')[0]
                    host_port = settings.proxy_url.split('@')[1]
                    safe_url = f"{proto}://***:***@{host_port}"
                    
                direct_schemes = ("http://", "https://", "socks://", "socks4://", "socks4a://", "socks5://", "socks5h://")
                is_vpn_proxy = not settings.proxy_url.lower().startswith(direct_schemes)
                try:
                    from core import sentinel_core_bridge
                    parsed_proxy = sentinel_core_bridge.parse_proxy_uri(settings.proxy_url)
                    if isinstance(parsed_proxy, dict) and parsed_proxy.get("protocol"):
                        is_vpn_proxy = True
                except Exception:
                    pass
                if is_vpn_proxy:
                    local_socks_url = "socks5://127.0.0.1:10808"
                    ok = await proxy_rotator.start_tunnel_for_node(settings.proxy_url, port=10808, target_host="api.telegram.org")
                    if ok:
                        primary_proxy_endpoint = local_socks_url
                        session = AiohttpSession(proxy=local_socks_url, **session_kwargs)
                        logging.info("using_vpn_proxy_for_telegram_via_singbox", safe_url)
                    else:
                        logging.warning("failed_to_start_tunnel_for_vpn_node", safe_url)
                else:
                    primary_proxy_endpoint = settings.proxy_url
                    session = AiohttpSession(proxy=settings.proxy_url, **session_kwargs)
                    if settings.proxy_url.startswith(('socks5://', 'socks4://')):
                        logging.info("using_socks_proxy_for_telegram", safe_url)
                    else:
                        logging.info("using_http_proxy_for_telegram", safe_url)
            else:
                session = AiohttpSession(**session_kwargs)
                
            if session:
                old_session = getattr(bot, "session", None)
                bot.session = session
                if old_session and old_session is not session:
                    try:
                        await old_session.close()
                    except Exception:
                        pass
        except Exception as e:
            logging.error("error_configuring_proxy_or_alternative_bot_api", e)

    # Регистрируем глобальные фильтры
    dp.message.filter(AdminFilter())
    dp.callback_query.filter(AdminFilter())

    # Подключаем роутеры
    dp.include_router(core_router)
    dp.include_router(proxmox_router)
    dp.include_router(ansible_router)
    
    from modules.router.handlers import router as router_handlers_router
    dp.include_router(router_handlers_router)
    
    # Инициализация кэша доверенных VPN/транзитных контейнеров и RAM-исключений
    try:
        from modules.proxmox.monitor.trusted_vmids import init_trusted_vpn_vmids_cache
        await init_trusted_vpn_vmids_cache()
    except Exception as e:
        logging.error("failed_to_init_trusted_vpn_vmids_cache", e)

    try:
        from modules.proxmox.monitor.muted_ram import init_muted_ram_vmids_cache
        await init_muted_ram_vmids_cache()
    except Exception as e:
        logging.error("failed_to_init_muted_ram_vmids_cache", e)

    # Настройка зависимостей SpectreClientManager (Proxmox LXC и постобработка IP)
    from core.spectre_client import spectre_manager
    from modules.proxmox.api import proxmox_manager
    from services.panel_sync import sync_approved_ips_to_panels
    spectre_manager.configure(
        lxc_provider=proxmox_manager,
        on_panels_discovered=sync_approved_ips_to_panels,
    )

    # Запускаем фоновые задачи (Proxmox Alert System и Router Monitor)
    if settings.has_admins():
        spawn_background_task(proxmox_monitor(), name="monitor_nodes")
        try:
            from modules.proxmox.monitor.runner import start_all_lxc_monitors
            await start_all_lxc_monitors()
        except Exception as e:
            logging.error("failed_to_start_lxc_monitoring_services", e)
        if settings.router_monitor_enable:
            from modules.router.monitor.core import monitor_router_connections
            spawn_background_task(monitor_router_connections(), name="monitor_router_connections")
            logging.info("router_monitoring_started_mode", settings.router_monitor_mode)
    else:
        logging.warning("warning_admin_ids_not_set_the_bot_will")
        
    # Фоновое периодическое обновление списков с GitHub (раз в час)
    if settings.enable_free_proxy_rotation:
        refresh_interval = getattr(settings, "proxy_cache_refresh_interval", 3600)
        spawn_background_task(proxy_rotator.periodic_cache_refresh_loop(interval_seconds=refresh_interval), name="proxy_cache_refresh_loop")
        # Первичное пассивное сохранение списков с GitHub в дисковый кэш (без тестирования нод)
        spawn_background_task(proxy_rotator.refresh_disk_cache(), name="initial_cache_refresh")
        
    # Запуск фоновой службы отложенной отправки сообщений (Outbox)
    from core.outbox import outbox_sender_loop
    spawn_background_task(outbox_sender_loop(bot), name="outbox_sender_loop")
        
    # Синхронизация одобренных IP базы бота с панелями Spectre Panel
    spawn_background_task(sync_approved_ips_to_panels(), name="sync_approved_ips_to_panels")

    # Прямой API/WebSocket сервер для Sentinel Deck (запускается ТОЛЬКО если enable_deck_api=True в .env)
    if getattr(settings, 'enable_deck_api', False):
        from core.sender import register_alert_broadcaster
        from modules.deck_api import deck_broadcaster, start_deck_api_server
        register_alert_broadcaster(deck_broadcaster.broadcast_alert)
        spawn_background_task(start_deck_api_server(), name="deck_api_server")

    # Запуск пулинга с авто-восстановлением при сетевых сбоях и мгновенной реакцией на SIGTERM
    import signal
    import aiohttp
    from aiogram.exceptions import TelegramNetworkError
    from aiohttp.client_exceptions import ClientOSError

    stop_event = asyncio.Event()
    poll_task: asyncio.Task | None = None

    def _on_signal():
        stop_event.set()
        if poll_task is not None and not poll_task.done():
            poll_task.cancel()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _on_signal)
        except (NotImplementedError, RuntimeError):
            pass

    poll_err_streak = 0
    try:
        while not stop_event.is_set():
            try:
                try:
                    await bot.delete_webhook(drop_pending_updates=True)
                except Exception as e:
                    logging.error("error_deleting_webhook", e)
                
                logging.info("bot_polling_started_and_ready")
                poll_task = asyncio.create_task(dp.start_polling(bot, handle_signals=False, drop_pending_updates=True), name="polling_task")
                poll_err_streak = 0
                await poll_task
                break
            except (TelegramNetworkError, ClientOSError, asyncio.TimeoutError, ConnectionResetError, aiohttp.ClientError) as net_err:
                if stop_event.is_set():
                    break
                poll_err_streak += 1
                logging.warning("polling_network_error_reconnecting", net_err)
                
                # При обрыве связи с Telegram по основному прокси запускаем подбор резервного рабочего канала
                if settings.enable_free_proxy_rotation:
                    await handle_telegram_connection_failure(bot, primary_proxy_endpoint, session_kwargs)
                backoff_sec = min(5.0 * (2 ** min(poll_err_streak - 1, 4)), 60.0)
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=backoff_sec)
                except asyncio.TimeoutError:
                    pass
            except (asyncio.CancelledError, KeyboardInterrupt):
                stop_event.set()
                break
            except Exception as e:
                if stop_event.is_set():
                    break
                poll_err_streak += 1
                logging.error("polling_unexpected_error_reconnecting", e)
                backoff_sec = min(5.0 * (2 ** min(poll_err_streak - 1, 4)), 60.0)
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=backoff_sec)
                except asyncio.TimeoutError:
                    pass
    finally:
        logging.info("stopping_all_background_services")
        try:
            proxy_rotator.stop_tunnel()
        except Exception:
            pass
        if getattr(settings, 'enable_deck_api', False):
            try:
                from modules.deck_api import stop_deck_api_server
                await asyncio.wait_for(stop_deck_api_server(), timeout=2.0)
            except Exception:
                pass
        try:
            from core.remote_ssh import close_all_ssh_connections
            await asyncio.wait_for(close_all_ssh_connections(), timeout=2.0)
        except Exception:
            pass
        try:
            from core.spectre_client import spectre_manager
            await asyncio.wait_for(spectre_manager.close_all(), timeout=2.0)
        except Exception:
            pass

        await cancel_all_background_tasks(timeout=1.5)

        try:
            from modules.proxmox.monitor.firewall import cleanup_iptables
            cleanup_iptables()
        except Exception as e:
            logging.error("error_clearing_iptables", e)
        if settings.remote_monitor_enable:
            try:
                from modules.proxmox.monitor.remote.traffic.firewall import cleanup_remote_vps_iptables
                remote_servers = settings.get_remote_servers()
                if remote_servers:
                    await asyncio.wait_for(
                        asyncio.gather(
                            *(cleanup_remote_vps_iptables(srv) for srv in remote_servers),
                            return_exceptions=True,
                        ),
                        timeout=3.0,
                    )
            except Exception as e:
                logging.error("error_clearing_iptables", e)
        try:
            await asyncio.wait_for(bot.session.close(), timeout=1.0)
        except asyncio.TimeoutError:
            logging.warning("bot_session_closing_timeout_exceeded_forcing_termination")
        except Exception as e:
            logging.error("error_closing_bot_session", e)


if __name__ == "__main__":
    import sys
    from core.logging_setup import setup_logging
    setup_logging()
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass
    except Exception as e:
        logging.critical("critical_bot_startup_error", e, exc_info=True)
        sys.exit(1)
