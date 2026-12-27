import pytest
import asyncio
from unittest.mock import AsyncMock, patch, MagicMock, mock_open
from core.spectre_client import parse_env_content, SpectrePanelInstance, SpectreClientManager, spectre_manager
from handlers.spectre import cmd_panel, cmd_backup, cmd_status_spectre, cmd_my_spectre, cmd_ban_client, cmd_unban_client
from core.config import settings


@pytest.fixture(autouse=True)
def set_russian_locale():
    orig = getattr(settings, "bot_language", "ru")
    settings.bot_language = "ru"
    yield
    settings.bot_language = orig


def test_parse_env_content():
    content = """
    # This is a comment
    PANEL_PORT=2053
    PANEL_SECRET_PATH="my_secret_path"
    API_TOKEN='some_api_token'
    """
    config = parse_env_content(content)
    assert config["PANEL_PORT"] == "2053"
    assert config["PANEL_SECRET_PATH"] == "my_secret_path"
    assert config["API_TOKEN"] == "some_api_token"

@pytest.mark.asyncio
async def test_spectre_panel_request():
    panel = SpectrePanelInstance("Test", "http://127.0.0.1:2053", "token", "ui", "lxc", "999")
    
    mock_response = MagicMock()
    mock_response.status = 200
    mock_response.json = AsyncMock(return_value={"success": True, "data": "ok"})
    
    mock_request_ctx = MagicMock()
    mock_request_ctx.__aenter__ = AsyncMock(return_value=mock_response)
    mock_request_ctx.__aexit__ = AsyncMock(return_value=None)
    
    mock_session = MagicMock()
    mock_session.request = MagicMock(return_value=mock_request_ctx)
    mock_session.__aenter__ = AsyncMock(return_value=mock_session)
    mock_session.__aexit__ = AsyncMock(return_value=None)
    
    with patch("aiohttp.ClientSession", return_value=mock_session):
        success, res = await panel.request("GET", "/api/test")
        assert success is True
        assert res["success"] is True
        assert res["data"] == "ok"

@pytest.mark.asyncio
async def test_discover_panels():
    manager = SpectreClientManager()
    
    # Mock Proxmox API
    mock_proxmox = MagicMock()
    mock_proxmox.get_nodes.return_value = [{'node': 'pve1'}]
    mock_proxmox.get_vms.return_value = [{'type': 'lxc', 'status': 'running', 'vmid': 999, 'name': 'VPN-LXC'}]
    mock_proxmox.get_lxc_ip.return_value = '10.0.0.99'
    
    # Mock subprocess exec (for cat command in LXC)
    mock_proc = AsyncMock()
    mock_proc.returncode = 0
    mock_proc.communicate.return_value = (
        b"PANEL_PORT=2053\nAPI_TOKEN=lxc_token\nPANEL_SECRET_PATH=secret",
        b""
    )
    
    # Mock remote VPS discovery
    mock_server = {'ip': '1.1.1.1', 'user': 'root', 'key': 'key_path'}
    mock_ssh = AsyncMock(return_value=(
        True,
        "PANEL_PORT=15000\nAPI_TOKEN=vps_token\nPANEL_SECRET_PATH=ui",
        ""
    ))
    manager.configure(lxc_provider=mock_proxmox, ssh_runner=mock_ssh)

    with patch("asyncio.create_subprocess_exec", return_value=mock_proc), \
         settings.override(proxmox_host="192.168.1.100:8006", remote_monitor_enable=True, remote_servers=[mock_server]), \
         patch("core.spectre_client.manager.probe_panel_url", AsyncMock(side_effect=lambda ip, port: f"http://{ip}:{port}")):
         
        await manager.discover_panels()
        
        # Verify both LXC and VPS panels were discovered
        assert manager.panel_count() == 2
        assert manager.get_panel("lxc_999") is not None
        assert manager.get_panel("vps_1.1.1.1") is not None
        
        # Check details
        lxc_p = manager.get_panel("lxc_999")
        assert lxc_p.url == "http://10.0.0.99:2053"
        assert lxc_p.token == "lxc_token"
        assert lxc_p.secret_path == "secret"
        
        vps_p = manager.get_panel("vps_1.1.1.1")
        assert vps_p.url == "http://1.1.1.1:15000"
        assert vps_p.token == "vps_token"
        assert vps_p.secret_path == "ui"

@pytest.mark.asyncio
async def test_spectre_handlers_panel(monkeypatch):
    mock_message = AsyncMock()
    
    # Setup mock panels
    panel1 = SpectrePanelInstance("Panel 1", "http://10.0.0.99:2053", "token1", "ui", "lxc", "999")
    spectre_manager.set_panels({"lxc_999": panel1})
    
    # Test single panel handler
    await cmd_panel(mock_message)
    mock_message.reply.assert_called_once()
    args, kwargs = mock_message.reply.call_args
    assert "Panel 1" in args[0]
    assert kwargs.get("reply_markup") is not None
    
    # Test multiple panels handler
    mock_message.reply.reset_mock()
    panel2 = SpectrePanelInstance("Panel 2", "http://1.1.1.1:15000", "token2", "ui", "vps", "1.1.1.1")
    spectre_manager.set_panels({"lxc_999": panel1, "vps_1.1.1.1": panel2})
    
    await cmd_panel(mock_message)
    mock_message.reply.assert_called_once()
    args, kwargs = mock_message.reply.call_args
    assert kwargs.get("reply_markup") is not None


@pytest.mark.asyncio

async def test_two_phase_ips_success(monkeypatch):
    """
    Интеграционный тест успешного сценария каскадного IPS:
    1. Обнаружение атаки на VPS по порту 22.
    2. Мгновенный опрос LXC-панелей и обнаружение реального нарушителя на LXC.
    3. Перманентный бан реального нарушителя на LXC.
    4. Сохранение/разбан транзитного туннеля на VPS.
    """
    from core.spectre_client import SpectrePanelInstance, spectre_manager
    from modules.proxmox.monitor.remote.traffic import handle_remote_traffic_line, recent_remote_traffic_alerts
    
    recent_remote_traffic_alerts.clear()
    
    lxc_panel = SpectrePanelInstance("LXC Panel", "http://127.0.0.1:20530", "lxc_token", "ui", "lxc", "999")
    vps_panel = SpectrePanelInstance("VPS Panel", "http://127.0.0.1:15000", "vps_token", "ui", "vps", "1.1.1.1")
    
    spectre_manager.set_panels({
        "lxc_999": lxc_panel,
        "vps_1.1.1.1": vps_panel
    })
    
    api_calls = []
    
    async def mock_request(self, method, path, **kwargs):
        api_calls.append((self.name, method, path, kwargs))
        if path == "/api/security/disable-client":
            email = kwargs.get("data", {}).get("email")
            return True, {"success": True, "msg": f"Client {email} blocked"}
        elif path == "/api/security/enable-client":
            email = kwargs.get("data", {}).get("email")
            return True, {"success": True, "msg": f"Client {email} unblocked"}
        return False, {"error": "Not mocked"}
        
    monkeypatch.setattr(SpectrePanelInstance, "request", mock_request)

    async def mock_get_client_by_connection(client_ip, dst_ip, port, source_type, source_id):
        if source_type == 'vps':
            return "user_8324", vps_panel, "singbox", "1.2.3.4", "Singbox-VLESS"
        elif source_type == 'lxc':
            return "phone", lxc_panel, "singbox", "192.168.1.50", "VLESS-TCP"
        return None
    monkeypatch.setattr(spectre_manager, "get_client_by_connection", mock_get_client_by_connection)
    
    telegram_alerts = []
    async def mock_send_alert(text, parse_mode="HTML", reply_markup=None):
        telegram_alerts.append((text, reply_markup))
        
    monkeypatch.setattr("modules.proxmox.monitor.remote.traffic.send_alert_to_admins", mock_send_alert)
    monkeypatch.setattr("modules.proxmox.monitor.remote.traffic.get_and_kill_remote_process", AsyncMock(return_value=("sing-box", "WHITELISTED")))
    
    line = "Jun 07 00:30:05 vps kernel: [123456.789] REMOTE_CONN_OUT: IN= OUT=eth0 SRC=1.1.1.1 DST=8.8.8.8 LEN=60 PROTO=TCP SPT=12345 DPT=22"
    server_vps = {'ip': '1.1.1.1', 'user': 'root', 'key': 'key_path'}
    
    await handle_remote_traffic_line(line, server=server_vps)
    await asyncio.sleep(0.02)
    
    assert len(telegram_alerts) >= 1
    alert_text = telegram_alerts[0][0]
    
    assert "Нарушитель найден" in alert_text
    assert "phone" in alert_text
    assert "user_8324" in alert_text
    assert "Транзитный канал" in alert_text
    
    disabled_emails = [call[3].get("data", {}).get("email") for call in api_calls if call[2] == "/api/security/disable-client"]
    assert "phone" in disabled_emails
    assert "user_8324" not in disabled_emails


@pytest.mark.asyncio
async def test_cascaded_xray_tunnel_investigation(monkeypatch):
    """
    Тест каскадной атаки Xray:
    phone (LXC) -> xray_tunnel (VPS) -> port 22.
    Проверяем, что забанен phone на LXC, а xray_tunnel на VPS остался активен.
    """
    from core.spectre_client import SpectrePanelInstance, spectre_manager
    from modules.proxmox.monitor.remote.traffic import handle_remote_traffic_line, recent_remote_traffic_alerts
    
    recent_remote_traffic_alerts.clear()
    
    lxc_panel = SpectrePanelInstance("LXC Panel", "http://127.0.0.1:20530", "lxc_token", "ui", "lxc", "999")
    vps_panel = SpectrePanelInstance("VPS Panel", "http://127.0.0.1:15000", "vps_token", "ui", "vps", "1.1.1.1")
    
    spectre_manager.set_panels({
        "lxc_999": lxc_panel,
        "vps_1.1.1.1": vps_panel
    })
    
    api_calls = []
    async def mock_request(self, method, path, **kwargs):
        api_calls.append((self.name, method, path, kwargs))
        return True, {"success": True, "msg": "OK"}
    monkeypatch.setattr(SpectrePanelInstance, "request", mock_request)

    async def mock_get_client_by_connection(client_ip, dst_ip, port, source_type, source_id):
        if source_type == 'vps':
            return "xray_tunnel_user", vps_panel, "xray", "1.2.3.4", "Xray-Inbound"
        elif source_type == 'lxc':
            return "rogue_client", lxc_panel, "xray", "192.168.1.99", "Xray-LAN"
        return None
    monkeypatch.setattr(spectre_manager, "get_client_by_connection", mock_get_client_by_connection)
    
    telegram_alerts = []
    monkeypatch.setattr("modules.proxmox.monitor.remote.traffic.send_alert_to_admins", AsyncMock(side_effect=lambda text, **kw: telegram_alerts.append(text)))
    monkeypatch.setattr("modules.proxmox.monitor.remote.traffic.get_and_kill_remote_process", AsyncMock(return_value=("xray", "WHITELISTED")))
    
    line = "Jun 07 00:30:05 vps kernel: [123456.789] REMOTE_CONN_OUT: IN= OUT=eth0 SRC=1.1.1.1 DST=8.8.8.8 LEN=60 PROTO=TCP SPT=12345 DPT=22"
    server_vps = {'ip': '1.1.1.1', 'user': 'root', 'key': 'key_path'}
    
    await handle_remote_traffic_line(line, server=server_vps)
    await asyncio.sleep(0.02)
    
    assert len(telegram_alerts) == 1
    assert "rogue_client" in telegram_alerts[0]
    assert "xray_tunnel_user" in telegram_alerts[0]
    
    disabled_emails = [call[3].get("data", {}).get("email") for call in api_calls if call[2] == "/api/security/disable-client"]
    assert "rogue_client" in disabled_emails
    assert "xray_tunnel_user" not in disabled_emails


@pytest.mark.asyncio
async def test_direct_vps_client_attack(monkeypatch):
    """
    Тест прямой атаки от клиента самого VPS (без LXC панелей):
    direct_attacker (VPS) -> port 22.
    Проверяем, что direct_attacker банится на VPS.
    """
    from core.spectre_client import SpectrePanelInstance, spectre_manager
    from modules.proxmox.monitor.remote.traffic import handle_remote_traffic_line, recent_remote_traffic_alerts
    
    recent_remote_traffic_alerts.clear()
    
    vps_panel = SpectrePanelInstance("VPS Panel", "http://127.0.0.1:15000", "vps_token", "ui", "vps", "1.1.1.1")
    spectre_manager.set_panels({
        "vps_1.1.1.1": vps_panel
    })
    
    api_calls = []
    async def mock_request(self, method, path, **kwargs):
        api_calls.append((self.name, method, path, kwargs))
        return True, {"success": True, "msg": "Blocked"}
    monkeypatch.setattr(SpectrePanelInstance, "request", mock_request)

    async def mock_get_client_by_connection(client_ip, dst_ip, port, source_type, source_id):
        if source_type == 'vps':
            return "direct_attacker@vps.com", vps_panel, "xray", "1.2.3.4", "VLESS-VPS"
        return None
    monkeypatch.setattr(spectre_manager, "get_client_by_connection", mock_get_client_by_connection)
    
    telegram_alerts = []
    monkeypatch.setattr("modules.proxmox.monitor.remote.traffic.send_alert_to_admins", AsyncMock(side_effect=lambda text, **kw: telegram_alerts.append(text)))
    monkeypatch.setattr("modules.proxmox.monitor.remote.traffic.get_and_kill_remote_process", AsyncMock(return_value=("xray", "WHITELISTED")))
    
    line = "Jun 07 00:30:05 vps kernel: [123456.789] REMOTE_CONN_OUT: IN= OUT=eth0 SRC=1.1.1.1 DST=8.8.8.8 LEN=60 PROTO=TCP SPT=12345 DPT=22"
    server_vps = {'ip': '1.1.1.1', 'user': 'root', 'key': 'key_path'}
    
    await handle_remote_traffic_line(line, server=server_vps)
    await asyncio.sleep(0.02)
    
    assert len(telegram_alerts) == 1
    assert "direct_attacker@vps.com" in telegram_alerts[0]
    
    disabled_emails = [call[3].get("data", {}).get("email") for call in api_calls if call[2] == "/api/security/disable-client"]
    assert "direct_attacker@vps.com" in disabled_emails


@pytest.mark.asyncio

async def test_two_phase_ips_failure(monkeypatch):
    """
    Интеграционный тест сценария с неудачным расследованием:
    1. Обнаружение атаки на VPS по порту 22.
    2. Временный бан туннеля Hysteria.
    3. Асинхронное расследование не находит виновника в Xray на LXC.
    4. Туннель остается заблокированным.
    5. Админу отсылается сообщение с логами и кнопкой ручной разблокировки.
    """
    from core.spectre_client import SpectrePanelInstance, spectre_manager
    from modules.proxmox.monitor.remote.traffic import handle_remote_traffic_line, recent_remote_traffic_alerts
    
    # Сбрасываем кэш троттлинга
    recent_remote_traffic_alerts.clear()
    

    
    lxc_panel = SpectrePanelInstance("LXC Panel", "http://127.0.0.1:20530", "lxc-token", "ui", "lxc", "999")
    vps_panel = SpectrePanelInstance("VPS Panel", "http://127.0.0.1:15000", "vps-token", "ui", "vps", "1.1.1.1")
    
    spectre_manager.set_panels({
        "lxc_999": lxc_panel,
        "vps_1.1.1.1": vps_panel
    })
    
    api_calls = []
    
    async def mock_request(self, method, path, **kwargs):
        api_calls.append((self.name, method, path, kwargs))
        if path == "/api/security/disable-client":
            return True, {"success": True, "msg": "Blocked"}
        return False, {"error": "Not mocked"}
        
    monkeypatch.setattr(SpectrePanelInstance, "request", mock_request)

    async def mock_get_client_by_connection(client_ip, dst_ip, port, source_type, source_id):
        if source_type == 'vps':
            return "tunnel@hysteria.com", vps_panel, "hysteria", "1.2.3.4", "Hysteria2"
        return None
    monkeypatch.setattr(spectre_manager, "get_client_by_connection", mock_get_client_by_connection)
    
    telegram_alerts = []
    async def mock_send_alert(text, parse_mode="HTML", reply_markup=None):
        telegram_alerts.append((text, reply_markup))
        
    monkeypatch.setattr("modules.proxmox.monitor.remote.traffic.send_alert_to_admins", mock_send_alert)
    monkeypatch.setattr("modules.proxmox.monitor.remote.traffic.get_and_kill_remote_process", AsyncMock(return_value=("hysteria", "WHITELISTED")))
    
    orig_sleep = asyncio.sleep
    async def mock_sleep(delay, *args, **kwargs):
        await orig_sleep(0.001)
    monkeypatch.setattr("modules.proxmox.monitor.remote.traffic.asyncio.sleep", mock_sleep)
    
    # Мокаем сбор логов по pct exec и ssh
    mock_proc = AsyncMock()
    mock_proc.returncode = 0
    mock_proc.communicate.return_value = (b"mock xray logs", b"")
    monkeypatch.setattr("asyncio.create_subprocess_exec", AsyncMock(return_value=mock_proc))
    monkeypatch.setattr("modules.proxmox.monitor.remote.traffic.run_remote_ssh_cmd", AsyncMock(return_value=(True, "mock hysteria logs", "")))
    
    line = "Jun 07 00:30:05 vps kernel: [123456.789] REMOTE_CONN_OUT: IN= OUT=eth0 SRC=1.1.1.1 DST=8.8.8.8 LEN=60 PROTO=TCP SPT=12345 DPT=22"
    server_vps = {'ip': '1.1.1.1', 'user': 'root', 'key': 'key_path'}
    
    await handle_remote_traffic_line(line, server=server_vps)
    await orig_sleep(0.05)
    
    assert len(telegram_alerts) >= 2
    alert_1, kb_1 = telegram_alerts[0]
    alert_2, kb_2 = telegram_alerts[1]
    
    assert "Обнаружена атака через Hysteria-туннель" in alert_1
    assert "Виновник не обнаружен" in alert_2
    assert "Оставлен в бане" in alert_2
    assert "mock xray logs" in alert_2
    assert "mock hysteria logs" in alert_2
    
    assert kb_2 is not None
    assert kb_2.inline_keyboard[0][0].text == "🔓 Разблокировать туннель"
    assert kb_2.inline_keyboard[0][0].callback_data == "unban_tunnel:tunnel@hysteria.com"

@pytest.mark.asyncio
async def test_callback_unban_tunnel(monkeypatch):
    """
    Тестирование callback хэндлера unban_tunnel.
    """
    from handlers.spectre import cb_unban_tunnel
    from core.spectre_client import spectre_manager, SpectrePanelInstance
    
    panel = SpectrePanelInstance("Panel", "http://127.0.0.1:15000", "token", "ui", "vps", "1.1.1.1")
    spectre_manager.set_panels({"vps_1.1.1.1": panel})
    
    async def mock_request(self, method, path, **kwargs):
        if path == "/api/security/enable-client":
            return True, {"success": True, "msg": "Client unblocked"}
        return False, {}
    monkeypatch.setattr(SpectrePanelInstance, "request", mock_request)
    
    mock_callback = AsyncMock()
    mock_callback.data = "unban_tunnel:tunnel@hysteria.com"
    mock_callback.message.html_text = "🚨 Текст алерта\n👇 Вы можете разблокировать туннель вручную в один клик:"
    mock_callback.message.reply_markup = MagicMock()
    
    await cb_unban_tunnel(mock_callback)
    
    mock_callback.message.edit_text.assert_called()
    called_args = mock_callback.message.edit_text.call_args_list
    assert any("Туннель успешно разблокирован вручную!" in call[0][0] for call in called_args)
    mock_callback.answer.assert_called_once()


@pytest.mark.asyncio
async def test_spectre_handlers_ban_client(monkeypatch):
    from core.spectre_client import spectre_manager, SpectrePanelInstance
    
    panel = SpectrePanelInstance("Panel", "http://127.0.0.1:15000", "token", "ui", "vps", "1.1.1.1")
    spectre_manager.set_panels({"vps_1.1.1.1": panel})
    
    async def mock_request(self, method, path, **kwargs):
        if path == "/api/security/disable-client":
            email = kwargs.get("data", {}).get("email")
            return True, {"success": True, "msg": f"Client {email} blocked"}
        return False, {}
    monkeypatch.setattr(SpectrePanelInstance, "request", mock_request)
    
    mock_status_msg = AsyncMock()
    mock_message = AsyncMock()
    mock_message.text = "/ban attacker@xray.com"
    mock_message.reply = AsyncMock(return_value=mock_status_msg)
    
    await cmd_ban_client(mock_message)
    
    mock_message.reply.assert_called_once()
    assert "attacker@xray.com" in mock_message.reply.call_args[0][0]
    
    mock_status_msg.edit_text.assert_called_once()
    assert "Заблокирован" in mock_status_msg.edit_text.call_args[0][0]
    assert "attacker@xray.com" in mock_status_msg.edit_text.call_args[0][0]


@pytest.mark.asyncio
async def test_spectre_handlers_unban_client(monkeypatch):
    from core.spectre_client import spectre_manager, SpectrePanelInstance
    
    panel = SpectrePanelInstance("Panel", "http://127.0.0.1:15000", "token", "ui", "vps", "1.1.1.1")
    spectre_manager.set_panels({"vps_1.1.1.1": panel})
    
    async def mock_request(self, method, path, **kwargs):
        if path == "/api/security/enable-client":
            email = kwargs.get("data", {}).get("email")
            return True, {"success": True, "msg": f"Client {email} unblocked"}
        return False, {}
    monkeypatch.setattr(SpectrePanelInstance, "request", mock_request)
    
    mock_status_msg = AsyncMock()
    mock_message = AsyncMock()
    mock_message.text = "/unban attacker@xray.com"
    mock_message.reply = AsyncMock(return_value=mock_status_msg)
    
    await cmd_unban_client(mock_message)
    
    mock_message.reply.assert_called_once()
    assert "attacker@xray.com" in mock_message.reply.call_args[0][0]
    
    mock_status_msg.edit_text.assert_called_once()
    assert "Разблокирован" in mock_status_msg.edit_text.call_args[0][0]
    assert "attacker@xray.com" in mock_status_msg.edit_text.call_args[0][0]


@pytest.mark.asyncio
async def test_spectre_panel_get_audit_logs():
    panel = SpectrePanelInstance("Test", "http://127.0.0.1:2053", "token", "ui", "lxc", "999")
    
    mock_response = MagicMock()
    mock_response.status = 200
    mock_response.json = AsyncMock(return_value={"success": True, "logs": []})
    
    mock_request_ctx = MagicMock()
    mock_request_ctx.__aenter__ = AsyncMock(return_value=mock_response)
    mock_request_ctx.__aexit__ = AsyncMock(return_value=None)
    
    mock_session = MagicMock()
    mock_session.request = MagicMock(return_value=mock_request_ctx)
    mock_session.__aenter__ = AsyncMock(return_value=mock_session)
    mock_session.__aexit__ = AsyncMock(return_value=None)
    
    with patch("aiohttp.ClientSession", return_value=mock_session):
        success, res = await panel.get_audit_logs()
        assert success is True
        assert res["success"] is True
        assert "logs" in res


@pytest.mark.asyncio
async def test_spectre_handlers_audit(monkeypatch):
    from handlers.spectre import cmd_audit
    from core.spectre_client import spectre_manager, SpectrePanelInstance
    
    panel = SpectrePanelInstance("Panel", "http://127.0.0.1:15000", "token", "ui", "vps", "1.1.1.1")
    spectre_manager.set_panels({"vps_1.1.1.1": panel})
    
    async def mock_get_audit_logs(self, limit=10, search=""):
        import time
        return True, {
            "success": True,
            "logs": [
                {
                    "timestamp": int(time.time()),
                    "username": "admin",
                    "action": "login_success",
                    "target": "1.2.3.4",
                    "details": "Details"
                }
            ]
        }
    monkeypatch.setattr(SpectrePanelInstance, "get_audit_logs", mock_get_audit_logs)
    
    mock_status_msg = AsyncMock()
    mock_message = AsyncMock()
    mock_message.answer = AsyncMock(return_value=mock_status_msg)
    
    # 1. Проверяем, что cmd_audit выводит выбор категорий
    await cmd_audit(mock_message)
    assert mock_message.answer.call_count == 1
    call_text = mock_message.answer.call_args_list[0][0][0]
    assert "Выберите категорию логов" in call_text
    
    # 2. Проверяем, что cb_audit_category загружает и выводит логи
    from handlers.spectre.system import cb_audit_category
    mock_callback = AsyncMock()
    mock_callback.data = "spectre_audit_cat:vps_1.1.1.1:login"
    mock_callback.message = AsyncMock()
    mock_callback.message.chat = AsyncMock()
    mock_callback.message.chat.id = 12345
    mock_callback.message.answer = AsyncMock(return_value=mock_status_msg)
    
    await cb_audit_category(mock_callback)
    
    mock_callback.message.delete.assert_called_once()
    assert mock_callback.message.answer.call_count == 2
    mock_status_msg.delete.assert_called_once()
    
    second_call_text = mock_callback.message.answer.call_args_list[1][0][0]
    assert "Последние действия в панели" in second_call_text


@pytest.mark.asyncio
async def test_spectre_handlers_add_slave(monkeypatch):
    from handlers.spectre import cb_add_slave
    from core.spectre_client import spectre_manager, SpectrePanelInstance
    
    panel = SpectrePanelInstance("Panel", "http://127.0.0.1:15000", "token", "ui", "vps", "1.1.1.1")
    spectre_manager.set_panels({"vps_1.1.1.1": panel})
    
    async def mock_request(self, method, path, **kwargs):
        if path == "/api/nodes/join-code":
            return True, {"success": True, "code": "JOIN-12345", "expires_at": 1780847253}
        return False, {}
    monkeypatch.setattr(SpectrePanelInstance, "request", mock_request)
    
    mock_callback = AsyncMock()
    mock_callback.data = "spectre_add_slave:vps_1.1.1.1"
    
    await cb_add_slave(mock_callback)
    
    mock_callback.message.edit_text.assert_called()
    called_args = mock_callback.message.edit_text.call_args_list
    assert any("JOIN-12345" in call[0][0] for call in called_args)
    assert any("python register_node.py" in call[0][0] for call in called_args)
    mock_callback.answer.assert_called_once()


@pytest.mark.asyncio
async def test_spectre_handlers_add_master(monkeypatch):
    from handlers.spectre import cb_add_master
    
    mock_callback = AsyncMock()
    mock_callback.data = "spectre_add_master"
    
    await cb_add_master(mock_callback)
    
    mock_callback.message.edit_text.assert_called_once()
    assert "Добавление новой Мастер-панели" in mock_callback.message.edit_text.call_args[0][0]
    mock_callback.answer.assert_called_once()


@pytest.mark.asyncio
async def test_spectre_handlers_setup_slave(monkeypatch):
    from handlers.spectre import cmd_setup_slave
    
    # Mock aiohttp client session post
    mock_response = MagicMock()
    mock_response.status = 200
    mock_response.json = AsyncMock(return_value={
        "node_id": "node-mock-123",
        "node_api_token": "token-mock-123",
        "master_public_key": "pub-mock-123"
    })
    
    mock_post_ctx = MagicMock()
    mock_post_ctx.__aenter__ = AsyncMock(return_value=mock_response)
    mock_post_ctx.__aexit__ = AsyncMock(return_value=None)
    
    mock_session = MagicMock()
    mock_session.post = MagicMock(return_value=mock_post_ctx)
    mock_session.__aenter__ = AsyncMock(return_value=mock_session)
    mock_session.__aexit__ = AsyncMock(return_value=None)
    
    mock_status_msg = AsyncMock()
    mock_message = AsyncMock()
    mock_message.text = "/setup_slave https://master-server.com/secret JOIN-12345"
    mock_message.reply = AsyncMock(return_value=mock_status_msg)

    with patch("builtins.open", mock_open()), \
         patch("aiohttp.ClientSession", return_value=mock_session), \
         patch("os.path.exists", return_value=True), \
         patch("os.chmod", return_value=True), \
         patch("os.replace", return_value=True):
         
        await cmd_setup_slave(mock_message)
        
        mock_message.reply.assert_called_once()
        mock_status_msg.edit_text.assert_called_once()
        assert "Сервер успешно настроен" in mock_status_msg.edit_text.call_args[0][0]
        assert "node-mock-123" in mock_status_msg.edit_text.call_args[0][0]


@pytest.mark.asyncio
async def test_spectre_panel_status_variant_a_and_callbacks(monkeypatch):
    from aiogram.types import (
        CopyTextButton,
        InlineKeyboardMarkup,
        InputRichBlockButtons,
        InputRichBlockDetails,
        InputRichBlockFooter,
        InputRichBlockSectionHeading,
        InputRichBlockTable,
        InputRichMessage,
        RichTextButton,
        WebAppInfo,
    )
    from core.messages.spectre import build_panel_status_rich_message
    from handlers.spectre.system import cb_status, cb_status_refresh, cb_top_spectre

    panel = SpectrePanelInstance(
        "[PVE-Main] LXC 104 (Panel)",
        "http://192.168.1.104:8443",
        "token",
        "secret",
        "lxc",
        "104",
    )
    spectre_manager.set_panels({"lxc_104": panel})

    # Direct builder check: https webapp creates WebAppInfo button, http does not
    rich_https = build_panel_status_rich_message(
        panel_key="lxc_104",
        panel_name=panel.name,
        cpu=1.5,
        mem_curr=0.5,
        mem_tot=10.0,
        mem_pct=5.0,
        uptime=3665,
        total_inbounds=3,
        total_clients=5,
        active_clients=4,
        online_clients=2,
        blocked_clients=1,
        swap_curr=0.0,
        swap_tot=0.0,
        net_down=1024 * 1024,
        net_up=2048 * 1024,
        server_info={
            "xray": {"state": "running", "version": "25.1"},
            "hysteria": {"state": "running", "version": "2.6"},
            "singbox": {"state": "stopped", "version": "1.11"},
            "disk": {"current": 5 * 1024**3, "total": 20 * 1024**3, "percent": 25.0},
            "bbr": {"enabled": True},
        },
        panel_url=panel.url,
        webapp_url="https://panel.example.com:8443/secret/",
        updated_ts=1770000000,
    )
    assert isinstance(rich_https, InputRichMessage)
    assert any(isinstance(b, InputRichBlockSectionHeading) for b in rich_https.blocks)
    tables = [b for b in rich_https.blocks if isinstance(b, InputRichBlockTable)]
    assert len(tables) == 1 and tables[0].is_compact is True
    details = [b for b in rich_https.blocks if isinstance(b, InputRichBlockDetails)]
    assert len(details) == 1 and details[0].is_open is False
    assert any(isinstance(b, InputRichBlockFooter) for b in rich_https.blocks)

    rich_http = build_panel_status_rich_message(
        panel_key="lxc_104",
        panel_name=panel.name,
        cpu=1.5,
        mem_curr=0.5,
        mem_tot=10.0,
        mem_pct=5.0,
        uptime=3665,
        total_inbounds=3,
        total_clients=5,
        active_clients=4,
        online_clients=2,
        blocked_clients=1,
        panel_url=panel.url,
        webapp_url="http://192.168.1.104:8443/secret/",
    )
    btn_blocks_https = [b for b in rich_https.blocks if isinstance(b, InputRichBlockButtons)]
    btn_blocks_http = [b for b in rich_http.blocks if isinstance(b, InputRichBlockButtons)]
    assert any(isinstance(getattr(btn, "web_app", None), WebAppInfo) for blk in btn_blocks_https for btn in blk.buttons)
    assert not any(getattr(btn, "web_app", None) is not None for blk in btn_blocks_http for btn in blk.buttons)
    assert any(isinstance(n, RichTextButton) and n.button.copy_text == CopyTextButton(text=panel.url) for row in details[0].blocks[0].cells for c in row for n in (c.text if isinstance(c.text, list) else [c.text]))

    async def mock_request(self, method, path, **kwargs):
        if path == "/api/security/system-status":
            return True, {
                "success": True,
                "stats": {
                    "cpu": 2.4,
                    "mem": {"current": 512 * 1024**2, "total": 4 * 1024**3},
                    "swap": {"current": 0, "total": 1024**3, "percent": 0.0},
                    "uptime": 7200,
                    "netIO": {"down": 1024**2, "up": 2 * 1024**2},
                },
                "counts": {
                    "total_inbounds": 2,
                    "total_clients": 4,
                    "active_clients": 3,
                    "online_clients": 1,
                    "blocked_clients": 1,
                },
            }
        if path == "/api/server/status":
            return True, {
                "success": True,
                "obj": {
                    "xray": {"state": "running", "version": "25.1"},
                    "bbr": {"enabled": True},
                },
            }
        if path == "/api/settings":
            return True, {"ssl_domain": "panel.example.com"}
        if path == "/api/security/top-traffic":
            return True, {"success": True, "users": [{"email": "alice", "total": 2 * 1024**3}]}
        return False, {}

    monkeypatch.setattr(SpectrePanelInstance, "request", mock_request)

    # 1. /spectre_status command edits placeholder in-place with Rich Variant A
    status_msg = AsyncMock()
    status_msg.message_id = 501
    msg = AsyncMock()
    msg.chat.id = 42
    msg.answer = AsyncMock(return_value=status_msg)
    mock_edit_rich = AsyncMock()
    mock_send_rich = AsyncMock()
    with patch("handlers.spectre.system.edit_rich_message", mock_edit_rich), \
         patch("handlers.spectre.system.send_rich_message", mock_send_rich):
        await cmd_status_spectre(msg)

    mock_edit_rich.assert_awaited_once()
    assert isinstance(mock_edit_rich.call_args.kwargs["text"], InputRichMessage)
    mock_send_rich.assert_not_awaited()

    # Fallback on Rich edit error falls back to HTML table + InlineKeyboardMarkup
    fallback_edit = AsyncMock(side_effect=[RuntimeError("Rich unsupported"), None])
    with patch("handlers.spectre.system.edit_rich_message", fallback_edit):
        cb = AsyncMock()
        cb.data = "spectre_status:lxc_104"
        cb.message.chat.id = 42
        cb.message.message_id = 501
        cb.message.delete = AsyncMock()
        cb.answer = AsyncMock()
        await cb_status(cb)

    assert fallback_edit.await_count == 2
    assert isinstance(fallback_edit.call_args_list[1].kwargs["reply_markup"], InlineKeyboardMarkup)
    assert "[□□" not in fallback_edit.call_args_list[1].kwargs["text"]
    cb.message.delete.assert_not_awaited()
    cb.answer.assert_awaited_once()

    # 2. Refresh button edits in-place and shows toast
    refresh_edit = AsyncMock()
    with patch("handlers.spectre.system.edit_rich_message", refresh_edit):
        cb_ref = AsyncMock()
        cb_ref.data = "spectre_status_refresh:lxc_104"
        cb_ref.message.chat.id = 42
        cb_ref.message.message_id = 501
        cb_ref.answer = AsyncMock()
        await cb_status_refresh(cb_ref)

    refresh_edit.assert_awaited_once()
    assert isinstance(refresh_edit.call_args.kwargs["text"], InputRichMessage)
    cb_ref.answer.assert_awaited_once()
    assert cb_ref.answer.call_args.args[0] == "Статус обновлён"

    # 3. Top Traffic callback from status card
    top_edit = AsyncMock()
    with patch("handlers.spectre.system.edit_rich_message", top_edit):
        cb_top = AsyncMock()
        cb_top.data = "spectre_top:lxc_104:month"
        cb_top.message.chat.id = 42
        cb_top.message.message_id = 501
        cb_top.answer = AsyncMock()
        await cb_top_spectre(cb_top)

    top_edit.assert_awaited_once()
    assert "alice" in top_edit.call_args.kwargs["text"]
    top_kb = top_edit.call_args.kwargs["reply_markup"]
    assert any(b.callback_data == "spectre_status:lxc_104" for row in top_kb.inline_keyboard for b in row)
    cb_top.answer.assert_awaited_once()




