import pytest
from unittest.mock import AsyncMock, patch
import datetime

def test_parse_router_iptables_line():
    from modules.router.monitor.parser import parse_router_iptables_line
    
    line = "May 29 23:25:35 router kernel: [12345.678] ROUTER-IPS: IN=br-lan OUT= SRC=192.168.1.150 DST=203.0.113.100 PROTO=TCP SPT=54321 DPT=22"
    event = parse_router_iptables_line(line)
    
    assert event is not None
    assert event['src_ip'] == "192.168.1.150"
    assert event['dst_host'] == "203.0.113.100"
    assert event['proto'] == "TCP"
    assert event['src_port'] == 54321
    assert event['dst_port'] == 22


@pytest.mark.asyncio
async def test_handle_router_iptables_log_line_sensitive():
    from modules.router.monitor.router_handlers import handle_router_iptables_log_line
    from modules.proxmox.monitor.state import lxc_alert_throttle
    
    lxc_alert_throttle.clear()
    
    line = "ROUTER-IPS: IN=br-lan OUT= SRC=192.168.1.150 DST=192.168.1.1 PROTO=TCP SPT=54321 DPT=22"
    
    with patch("modules.router.monitor.router_handlers.parse_router_iptables_line", return_value={
        'src_ip': '192.168.1.150', 'src_port': 54321, 'dst_host': '192.168.1.1', 'dst_port': 22,
        'proto': 'TCP', 'is_threat': True, 'should_autoban': False
    }), patch("modules.router.monitor.router_handlers.send_alert_to_admins", AsyncMock()) as mock_alert:
        await handle_router_iptables_log_line(line)
        
        # Проверяем, что алерт безопасности БЫЛ вызван
        mock_alert.assert_called_once()
        alert_text = mock_alert.call_args[0][0]
        assert "Router Security: IPTables" in alert_text
        assert "192.168.1.150:54321" in alert_text
        assert "192.168.1.1:22" in alert_text


@pytest.mark.asyncio
async def test_setup_router_logging_rules():
    from modules.router.monitor.rules import setup_router_logging_rules
    from core.config import settings
    
    original_ssh = settings.router_monitor_enable
    original_type = settings.router_type
    
    settings.router_monitor_enable = True
    settings.router_type = 'openwrt'
    
    try:
        with patch("modules.router.monitor.rules.run_router_ssh_cmd", AsyncMock(return_value=(True, "", ""))) as mock_cmd, \
             patch("modules.router.monitor.rules.remove_router_logging_rules", AsyncMock()) as mock_remove:
            
            success = await setup_router_logging_rules()
            assert success is True
            
            mock_remove.assert_called_once()
            mock_cmd.assert_called_once()
            cmd_arg = mock_cmd.call_args[0][0]
            assert "nft add rule inet fw4 forward tcp dport" in cmd_arg
            assert "log prefix \"ROUTER-IPS: \"" in cmd_arg
    finally:
        settings.router_monitor_enable = original_ssh
        settings.router_type = original_type


@pytest.mark.asyncio
async def test_remove_router_logging_rules():
    from modules.router.monitor.rules import remove_router_logging_rules
    from core.config import settings
    
    original_ssh = settings.router_monitor_enable
    original_type = settings.router_type
    
    settings.router_monitor_enable = True
    settings.router_type = 'openwrt'
    
    try:
        with patch(
            "modules.router.monitor.rules.run_router_ssh_cmd",
            AsyncMock(return_value=(True, "42\n", "")),
        ) as mock_cmd:
            await remove_router_logging_rules()

            assert mock_cmd.call_count > 0
            calls = [c[0][0] for c in mock_cmd.call_args_list]
            assert any("nft -a list chain inet fw4" in cmd and "ROUTER-IPS: " in cmd for cmd in calls)
            assert any("nft delete rule inet fw4" in cmd and "handle" in cmd for cmd in calls)
            assert not any("/etc/init.d/firewall reload" in cmd for cmd in calls)
    finally:
        settings.router_monitor_enable = original_ssh
        settings.router_type = original_type


@pytest.mark.asyncio
async def test_monitor_router_syslog_execution():
    import asyncio
    from modules.router.monitor.core import monitor_router_syslog
    from core.config import settings
    from unittest.mock import MagicMock
    
    original_ssh = settings.router_monitor_enable
    original_type = settings.router_type
    
    settings.router_monitor_enable = True
    settings.router_type = 'openwrt'
    
    try:
        mock_conn = MagicMock()
        mock_process = AsyncMock()
        
        async def mock_stdout_iter(*args, **kwargs):
            yield "May 29 23:25:35 router kernel: ROUTER-IPS: IN=br-lan OUT= SRC=192.168.1.150 DST=203.0.113.100 PROTO=TCP SPT=54321 DPT=22"
            await asyncio.sleep(3600)
            
        mock_process.stdout.__aiter__ = mock_stdout_iter
        
        # Моки для отслеживания вызовов
        connect_called = []
        create_process_called = []
        
        class MockCreateProcess:
            def __init__(self, cmd):
                create_process_called.append(cmd)
            async def __aenter__(self):
                return mock_process
            async def __aexit__(self, exc_type, exc_val, exc_tb):
                pass
                
        mock_conn.create_process = MockCreateProcess
        
        class MockSSHConnect:
            def __init__(self, **kwargs):
                connect_called.append(kwargs)
            async def __aenter__(self):
                return mock_conn
            async def __aexit__(self, exc_type, exc_val, exc_tb):
                pass
                
        with patch("asyncssh.connect", MockSSHConnect), \
             patch("modules.router.monitor.ssh_workers.setup_router_logging_rules", AsyncMock()) as mock_setup, \
             patch("modules.router.monitor.ssh_workers.remove_router_logging_rules", AsyncMock()) as mock_remove, \
             patch("modules.router.monitor.ssh_workers.handle_router_iptables_log_line", AsyncMock()) as mock_handler:
             
            # Запускаем как задачу, чтобы можно было прервать бесконечный цикл переподключений
            task = asyncio.create_task(monitor_router_syslog())
            
            # Даем воркеру время прочитать первую строчку
            await asyncio.sleep(0.1)
            
            # Отменяем задачу
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
                
            mock_setup.assert_called_once()
            assert len(connect_called) == 1
            assert len(create_process_called) == 1
            assert "logread -f" in create_process_called[0]
            mock_handler.assert_called_once()
            mock_remove.assert_called_once()
            
    finally:
        settings.router_monitor_enable = original_ssh
        settings.router_type = original_type


@pytest.mark.asyncio
async def test_parse_router_conntrack_line():
    from modules.router.monitor.parser import parse_router_conntrack_line
    
    # Realistic conntrack -E output line (IPv4)
    line = "[NEW] tcp      6 120 SYN_SENT src=192.168.1.200 dst=198.51.100.242 sport=33296 dport=22 [UNREPLIED] src=198.51.100.242 dst=203.0.113.4 sport=443 dport=33296"
    event = parse_router_conntrack_line(line)
    
    assert event is not None
    assert event['src_ip'] == "192.168.1.200"
    assert event['dst_host'] == "198.51.100.242"
    assert event['proto'] == "TCP"
    assert event['src_port'] == 33296
    assert event['dst_port'] == 22
    assert event.get('is_threat') is True
    assert event.get('should_autoban') is False
    assert event.get('threat_type') == "sensitive_port"

    # Non-matching line
    bad_line = "[UPDATE] tcp      6 120 src=192.168.1.200"
    assert parse_router_conntrack_line(bad_line) is None


@pytest.mark.asyncio
async def test_handle_router_conntrack_log_line():
    from modules.router.monitor.router_handlers import handle_router_conntrack_log_line
    from modules.proxmox.monitor.state import lxc_alert_throttle
    from core.config import settings
    
    lxc_alert_throttle.clear()
    
    # Sensitive port 22
    line = "[NEW] tcp      6 120 SYN_SENT src=192.168.1.200 dst=192.168.1.1 sport=33296 dport=22 [UNREPLIED]"
    
    with patch("modules.router.monitor.router_handlers.parse_router_conntrack_line", return_value={
        'src_ip': '192.168.1.200', 'src_port': 33296, 'dst_host': '192.168.1.1', 'dst_port': 22,
        'proto': 'TCP', 'is_threat': True, 'should_autoban': False
    }), patch("modules.router.monitor.router_handlers.send_alert_to_admins", AsyncMock()) as mock_alert:
        await handle_router_conntrack_log_line(line)
        mock_alert.assert_called_once()
        alert_text = mock_alert.call_args[0][0]
        assert "Router Security: Conntrack" in alert_text
        assert "192.168.1.200" in alert_text
        assert "192.168.1.1:22" in alert_text

    # Safe port 443
    lxc_alert_throttle.clear()
    safe_line = "[NEW] tcp      6 120 SYN_SENT src=192.168.1.200 dst=8.8.8.8 sport=33296 dport=443 [UNREPLIED]"
    
    with patch("modules.router.monitor.router_handlers.send_alert_to_admins", AsyncMock()) as mock_alert:
        await handle_router_conntrack_log_line(safe_line)
        mock_alert.assert_not_called()


@pytest.mark.asyncio
async def test_monitor_router_conntrack_execution():
    import asyncio
    from modules.router.monitor.core import monitor_router_conntrack
    from core.config import settings
    from unittest.mock import MagicMock
    
    original_ssh = settings.router_monitor_enable
    settings.router_monitor_enable = True
    
    try:
        mock_conn = MagicMock()
        mock_process = AsyncMock()
        
        async def mock_stdout_iter(*args, **kwargs):
            yield "[NEW] tcp      6 120 SYN_SENT src=192.168.1.200 dst=192.168.1.1 sport=33296 dport=22"
            await asyncio.sleep(3600)
            
        mock_process.stdout.__aiter__ = mock_stdout_iter
        
        connect_called = []
        create_process_called = []
        
        class MockCreateProcess:
            def __init__(self, cmd):
                create_process_called.append(cmd)
            async def __aenter__(self):
                return mock_process
            async def __aexit__(self, exc_type, exc_val, exc_tb):
                pass
                
        mock_conn.create_process = MockCreateProcess
        
        class MockSSHConnect:
            def __init__(self, **kwargs):
                connect_called.append(kwargs)
            async def __aenter__(self):
                return mock_conn
            async def __aexit__(self, exc_type, exc_val, exc_tb):
                pass
                
        with patch("asyncssh.connect", MockSSHConnect), \
             patch("modules.router.monitor.ssh_workers.handle_router_conntrack_log_line", AsyncMock()) as mock_handler:
             
            task = asyncio.create_task(monitor_router_conntrack())
            await asyncio.sleep(0.1)
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
                
            assert len(connect_called) == 1
            assert len(create_process_called) == 1
            assert "conntrack -E -p tcp -e NEW" in create_process_called[0]
            mock_handler.assert_called_once()
            
    finally:
        settings.router_monitor_enable = original_ssh



@pytest.mark.asyncio
async def test_check_is_bot_or_admin():
    from modules.router.monitor.helpers import check_is_bot_or_admin
    from core.config import settings
    
    with settings.override(
        trusted_admin_ips="192.168.1.92, 192.168.1.93",
        router_ssh_host="192.168.1.1",
        proxmox_host="192.168.1.120:8006",
    ):
        # Whitelisted admin IPs
        assert await check_is_bot_or_admin("192.168.1.92", 12345) is True
        assert await check_is_bot_or_admin("192.168.1.93", 12345) is True
        
        # Router IP
        assert await check_is_bot_or_admin("192.168.1.1", 12345) is True
        
        # Proxmox host IP with mocked local process check
        with patch("modules.router.monitor.helpers.is_local_bot_process", AsyncMock(return_value=True)) as mock_local:
            assert await check_is_bot_or_admin("192.168.1.120", 47278) is True
            mock_local.assert_called_once_with(47278)
            
        with patch("modules.router.monitor.helpers.is_local_bot_process", AsyncMock(return_value=False)) as mock_local:
            assert await check_is_bot_or_admin("192.168.1.120", 47278) is False
            mock_local.assert_called_once_with(47278)
            
        # Proactive SSH connection bypass check
        with settings.override(router_ssh_port=22, remote_servers=[{"ip": "198.51.100.42", "user": "root", "key": "key"}]):
            # Proxmox host connecting to router SSH port (192.168.1.1:22)
            assert await check_is_bot_or_admin("192.168.1.120", 47278, "192.168.1.1", 22) is True
            # Proxmox host connecting to remote VPS SSH port (198.51.100.42:22)
            assert await check_is_bot_or_admin("192.168.1.120", 47278, "198.51.100.42", 22) is True
            # Proxmox host connecting to some random IP on port 22 (should fall back to is_local_bot_process, returning False)
            with patch("modules.router.monitor.helpers.is_local_bot_process", AsyncMock(return_value=False)):
                assert await check_is_bot_or_admin("192.168.1.120", 47278, "198.51.100.1", 22) is False

        # Bot's own public IP bypass check
        with patch("core.sys_utils.get_bot_public_ip", AsyncMock(return_value="198.51.100.4")):
            assert await check_is_bot_or_admin("198.51.100.4", 12345) is True

        # Normal client IP
        assert await check_is_bot_or_admin("192.168.1.50", 12345) is False


@pytest.mark.asyncio
async def test_monitor_expired_bans_router():
    from modules.proxmox.monitor.traffic.garbage import monitor_expired_bans
    from core.db import execute_write, execute_read_one
    import datetime
    import asyncio
    
    # Clear temp_bans first for isolation
    await execute_write("DELETE FROM temp_bans")
    
    # Insert expired router ban
    dst_ip = "192.168.1.199"
    expire_time = (datetime.datetime.now() - datetime.timedelta(seconds=60)).isoformat()
    await execute_write(
        "INSERT OR REPLACE INTO temp_bans (server_ip, dst_ip, expire_time) VALUES (?, ?, ?)",
        ("router", dst_ip, expire_time)
    )
    
    # Mock unban_router_ip to return True and mock reconcile_router_bans to do nothing
    with patch("modules.proxmox.monitor.traffic.garbage.unban_router_ip", AsyncMock(return_value=(True, "OK"))) as mock_unban, \
         patch("modules.proxmox.monitor.traffic.garbage.reconcile_router_bans", AsyncMock()) as mock_reconcile:
         
        task = asyncio.create_task(monitor_expired_bans())
        await asyncio.sleep(0.05)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
            
        mock_unban.assert_called_once_with(dst_ip)
        
        # Verify the ban is deleted from the DB
        ban_in_db = await execute_read_one("SELECT * FROM temp_bans WHERE dst_ip = ?", (dst_ip,))
        assert ban_in_db is None


@pytest.mark.asyncio
async def test_reconcile_router_bans():
    from modules.proxmox.monitor.traffic.garbage import reconcile_router_bans
    from core.db import execute_write, execute_read_all
    from core.config import settings
    
    # 1. Setup clean state
    await execute_write("DELETE FROM temp_bans WHERE server_ip = 'router'")
    
    # 2. Add one "known" ban to the SQLite DB
    known_ip = "192.168.1.55"
    await execute_write(
        "INSERT INTO temp_bans (server_ip, dst_ip, expire_time) VALUES (?, ?, ?)",
        ("router", known_ip, "2026-05-29T12:00:00")
    )
    
    # 3. Define simulated stdout from router containing:
    # - A known ban rule (should NOT be removed)
    # - An unknown iptables ban rule (should be automatically removed)
    # - An unknown nftables ban rule (should be automatically removed)
    # - A blocked trusted admin IP rule (should be rescued and trigger critical alert)
    # - A safe/whitelisted technical IP rule (should NOT be touched)
    # - A generic non-DROP rule (should NOT be touched)
    simulated_stdout = (
        f"-A FORWARD -s {known_ip}/32 -j DROP\n"
        f"-A INPUT -s 192.168.1.99/32 -j DROP\n"
        f"ip saddr 192.168.1.150 drop\n"
        f"-A FORWARD -s 192.168.1.50/32 -j DROP\n"
        f"-A FORWARD -s 127.0.0.1 -j DROP\n"
        f"-A FORWARD -p tcp --dport 80 -j ACCEPT\n"
    )
    
    # Mock settings
    with settings.override(router_ssh_host="192.168.1.1", trusted_admin_ips=["192.168.1.50"]):
        with patch("modules.proxmox.monitor.traffic.garbage.run_router_ssh_cmd", AsyncMock(return_value=(True, simulated_stdout, ""))) as mock_run:
            # Mock unban_router_ip and send_alert_to_admins
            with patch("modules.proxmox.monitor.traffic.garbage.unban_router_ip", AsyncMock(return_value=(True, "OK"))) as mock_unban, \
                 patch("modules.proxmox.monitor.traffic.garbage.send_alert_to_admins", AsyncMock()) as mock_alert:
                 
                await reconcile_router_bans()
                
                # Check that run_router_ssh_cmd was called once
                mock_run.assert_called_once()
                
                # Check that unban_router_ip was called for unknown and trusted blocked IPs:
                # 192.168.1.99 (iptables DROP), 192.168.1.150 (nftables drop), and 192.168.1.50 (trusted IP)
                # But NOT for known_ip (192.168.1.55) or loopback/technical ones.
                assert mock_unban.call_count == 3
                unbanned_ips = {call.args[0] for call in mock_unban.call_args_list}
                assert unbanned_ips == {"192.168.1.99", "192.168.1.150", "192.168.1.50"}
                
                # Check that Telegram alerts were sent for all 3 unbans
                assert mock_alert.call_count == 3
                alert_texts = [call.args[0] for call in mock_alert.call_args_list]
                assert any("192.168.1.99" in txt for txt in alert_texts)
                assert any("192.168.1.150" in txt for txt in alert_texts)
                # Verify the trusted rescue alert triggered correctly
                assert any("КРИТИЧЕСКАЯ УГРОЗА: Восстановлен доступ для доверенного узла!" in txt for txt in alert_texts)
                assert any("192.168.1.50" in txt for txt in alert_texts)


@pytest.mark.asyncio
async def test_get_router_clients():
    from modules.router.router import get_router_clients
    from core.config import settings
    
    original_ssh = settings.router_monitor_enable
    settings.router_monitor_enable = True
    
    simulated_stdout = (
        "1622328335 00:11:22:33:44:55 192.168.1.15 MyPhone *\n"
        "1622328336 00:11:22:33:44:66 192.168.1.16 * 01:00:11:22:33:44:66\n"
        "===ARP===\n"
        "IP address       HW type     Flags       HW address            Mask     Device\n"
        "192.168.1.15     0x1         0x2         00:11:22:33:44:55     *        br-lan\n"
        "192.168.1.17     0x1         0x2         00:11:22:33:44:77     *        br-lan\n"
    )
    
    try:
        with patch("modules.router.router.run_router_ssh_cmd", AsyncMock(return_value=(True, simulated_stdout, ""))) as mock_run:
            clients = await get_router_clients()
            assert len(clients) == 3
            
            # Check parsing
            c1 = next(c for c in clients if c['ip'] == "192.168.1.15")
            assert c1['hostname'] == "MyPhone"
            assert c1['mac'] == "00:11:22:33:44:55"
            assert c1['active'] is True
            
            # Check parsing unknown host in DHCP
            c2 = next(c for c in clients if c['ip'] == "192.168.1.16")
            assert c2['hostname'] == "Неизвестно"
            assert c2['mac'] == "00:11:22:33:44:66"
            
            # Check parsing ARP-only device
            c3 = next(c for c in clients if c['ip'] == "192.168.1.17")
            assert c3['hostname'] == "Неизвестно"
            assert c3['mac'] == "00:11:22:33:44:77"
            assert c3['active'] is True
    finally:
        settings.router_monitor_enable = original_ssh


@pytest.mark.asyncio
async def test_ban_unban_router_port():
    from modules.router.router import ban_router_port, unban_router_port
    from core.config import settings
    from core.db import execute_read_one
    
    original_ssh = settings.router_monitor_enable
    original_type = settings.router_type
    
    settings.router_monitor_enable = True
    settings.router_type = "openwrt"
    
    try:
        # Mock SSH cmd run
        with patch("modules.router.router.run_router_ssh_cmd", AsyncMock(return_value=(True, "OK", ""))) as mock_run:
            # 1. Ban port
            success, desc = await ban_router_port("192.168.1.100", 80, proto="tcp", delay=3600, reason="Test")
            assert success is True
            assert "nftables" in desc or "iptables" in desc or "заблокирован" in desc.lower()
            
            # Check database entry
            row = await execute_read_one(
                "SELECT * FROM temp_port_bans WHERE client_ip = ? AND port = ?",
                ("192.168.1.100", 80)
            )
            assert row is not None
            assert row['protocol'] == "tcp"
            assert row['reason'] == "Test"
            
            # 2. Unban port
            success, desc = await unban_router_port("192.168.1.100", 80, proto="tcp")
            assert success is True
            
            # Check database removal
            row = await execute_read_one(
                "SELECT * FROM temp_port_bans WHERE client_ip = ? AND port = ?",
                ("192.168.1.100", 80)
            )
            assert row is None
    finally:
        settings.router_monitor_enable = original_ssh
        settings.router_type = original_type


@pytest.mark.asyncio
async def test_process_router_event_threat_and_autoban():
    from modules.router.monitor.router_handlers import _process_router_event
    from unittest.mock import AsyncMock, patch

    event_threat = {
        "src_ip": "192.168.1.88",
        "src_port": 54321,
        "dst_host": "192.0.2.30",
        "dst_port": 22,
        "proto": "TCP",
        "is_threat": True,
        "should_autoban": True,
        "threat_type": "horizontal_scan",
        "reason": "Массовое сканирование сети (3 целевых IP на порт 22)",
    }

    with patch("modules.router.monitor.router_handlers.ban_router_ip", AsyncMock(return_value=(True, "banned"))) as mock_ban, \
         patch("modules.router.monitor.router_handlers.send_alert_to_admins", AsyncMock()) as mock_alert:
        await _process_router_event("Conntrack", event_threat)
        mock_ban.assert_called_once_with("192.168.1.88", reason="Массовое сканирование сети (3 целевых IP на порт 22)")
        mock_alert.assert_called_once()


@pytest.mark.asyncio
async def test_allow_disallow_router_port():
    from modules.router.router import allow_router_port, disallow_router_port
    from core.config import settings
    from core.db import get_router_allowed_ports, is_router_port_allowed

    original_ssh = settings.router_monitor_enable
    original_type = settings.router_type

    settings.router_monitor_enable = True
    settings.router_type = "openwrt"

    try:
        with patch("modules.router.router.run_router_ssh_cmd", AsyncMock(return_value=(True, "OK", ""))):
            # 1. Разрешаем конкретный порт (22/tcp) для 192.168.1.50
            success, desc = await allow_router_port("192.168.1.50", 22, proto="tcp", reason="SSH Dev")
            assert success is True
            assert await is_router_port_allowed("192.168.1.50", 22, "tcp") is True
            assert await is_router_port_allowed("192.168.1.50", 80, "tcp") is False
            assert await is_router_port_allowed("192.168.1.51", 22, "tcp") is False

            # Проверяем записи в БД
            client_rules = await get_router_allowed_ports("192.168.1.50")
            assert len(client_rules) == 1
            assert client_rules[0]['port'] == 22
            assert client_rules[0]['protocol'] == "tcp"

            # 2. Разрешаем ВСЕ порты для 192.168.1.60 (port=0)
            success_all, _ = await allow_router_port("192.168.1.60", 0, proto="all", reason="Trusted Device")
            assert success_all is True
            assert await is_router_port_allowed("192.168.1.60", 22, "tcp") is True
            assert await is_router_port_allowed("192.168.1.60", 8006, "tcp") is True
            assert await is_router_port_allowed("192.168.1.60", 53, "udp") is True

            # 3. Отзываем разрешение для 192.168.1.50
            success_del, _ = await disallow_router_port("192.168.1.50", 22, proto="tcp")
            assert success_del is True
            assert await is_router_port_allowed("192.168.1.50", 22, "tcp") is False
            assert len(await get_router_allowed_ports("192.168.1.50")) == 0

            # Очищаем 192.168.1.60
            await disallow_router_port("192.168.1.60", 0, proto="all")
            assert await is_router_port_allowed("192.168.1.60", 22, "tcp") is False
    finally:
        settings.router_monitor_enable = original_ssh
        settings.router_type = original_type


@pytest.mark.asyncio
async def test_process_router_event_allowed_port_skipped():
    from modules.router.monitor.router_handlers import _process_router_event
    from modules.router.router import allow_router_port, disallow_router_port
    from core.config import settings

    original_ssh = settings.router_monitor_enable
    settings.router_monitor_enable = True

    try:
        with patch("modules.router.router.run_router_ssh_cmd", AsyncMock(return_value=(True, "OK", ""))):
            # Добавляем 22 в разрешенные порты для 192.168.1.77
            await allow_router_port("192.168.1.77", 22, proto="tcp", reason="Dev PC")

            event = {
                "src_ip": "192.168.1.77",
                "src_port": 54321,
                "dst_host": "192.0.2.30",
                "dst_port": 22,
                "proto": "TCP",
                "is_threat": True,
                "should_autoban": True,
            }

            with patch("modules.router.monitor.router_handlers.ban_router_ip", AsyncMock()) as mock_ban, \
                 patch("modules.router.monitor.router_handlers.send_alert_to_admins", AsyncMock()) as mock_alert:
                await _process_router_event("Conntrack", event)
                # Событие должно быть проигнорировано (никаких алертов и банов)
                mock_ban.assert_not_called()
                mock_alert.assert_not_called()

            # Очистка
            await disallow_router_port("192.168.1.77", 22, proto="tcp")
    finally:
        settings.router_monitor_enable = original_ssh


@pytest.mark.asyncio
async def test_router_allow_callbacks():
    from modules.router.handlers import (
        cb_router_allow_port_action,
        cb_router_allow_alert_action,
        cb_router_disallow_port_action,
        process_custom_allow_port_input
    )
    from core.db import is_router_port_allowed

    cb_mock = AsyncMock()
    cb_mock.message = AsyncMock()
    cb_mock.message.chat.id = 12345
    cb_mock.message.message_id = 99
    cb_mock.message.text = "Router Alert Text"

    with patch("modules.router.router.run_router_ssh_cmd", AsyncMock(return_value=(True, "OK", ""))), \
         patch("modules.router.handlers.render_client_details", AsyncMock(return_value=("text", None))), \
         patch("modules.router.handlers.edit_rich_message", AsyncMock()), \
         patch("modules.router.handlers.send_rich_message", AsyncMock()):
        # 1. Быстрое разрешение из алерта: r_al_alert:192.168.1.99:8006:tcp
        cb_mock.data = "r_al_alert:192.168.1.99:8006:tcp"
        await cb_router_allow_alert_action(cb_mock)
        assert await is_router_port_allowed("192.168.1.99", 8006, "tcp") is True

        # 2. Отзыв разрешения: r_disallow_port:192.168.1.99:8006:tcp
        cb_mock.data = "r_disallow_port:192.168.1.99:8006:tcp"
        await cb_router_disallow_port_action(cb_mock)
        assert await is_router_port_allowed("192.168.1.99", 8006, "tcp") is False

        # 3. Разрешение сервиса через меню: r_allow_act:192.168.1.99:80_443:tcp
        cb_mock.data = "r_allow_act:192.168.1.99:80_443:tcp"
        await cb_router_allow_port_action(cb_mock)
        assert await is_router_port_allowed("192.168.1.99", 80, "tcp") is True
        assert await is_router_port_allowed("192.168.1.99", 443, "tcp") is True

        # Очистка
        from modules.router.router import disallow_router_port
        await disallow_router_port("192.168.1.99", 80, "tcp")
        await disallow_router_port("192.168.1.99", 443, "tcp")


@pytest.mark.asyncio
async def test_router_block_and_unblock_port_alert_callbacks():
    from modules.router.handlers import (
        cb_router_block_port_alert_action,
        cb_router_unblock_port_alert_action,
    )
    from core.config import settings
    from core.db import add_router_allowed_port, execute_read_one, execute_write, is_router_port_allowed

    client_ip = "192.168.1.102"
    await execute_write("DELETE FROM temp_port_bans WHERE server_ip = 'router' AND client_ip = ?", (client_ip,))
    await add_router_allowed_port(client_ip, 22, protocol="tcp", reason="Old allow")

    cb_mock = AsyncMock()
    cb_mock.message = AsyncMock()
    cb_mock.message.chat.id = 12345
    cb_mock.message.message_id = 77
    cb_mock.message.text = "Router Port Alert"

    try:
        with settings.override(router_monitor_enable=True, router_type="openwrt"):
            with patch("modules.router.router.run_router_ssh_cmd", AsyncMock(return_value=(True, "OK", ""))), \
                 patch("modules.router.handlers.edit_rich_message", AsyncMock()) as mock_edit:
                cb_mock.data = f"r_bl_alert:{client_ip}:22:tcp"
                await cb_router_block_port_alert_action(cb_mock)

                row = await execute_read_one(
                    "SELECT * FROM temp_port_bans WHERE server_ip = 'router' AND client_ip = ? AND port = 22 AND protocol = 'tcp'",
                    (client_ip,),
                )
                assert row is not None
                assert await is_router_port_allowed(client_ip, 22, "tcp") is False

                edit_kwargs = mock_edit.call_args.kwargs
                assert "22/tcp" in edit_kwargs["text"]
                kb_btns = [b.callback_data for r in edit_kwargs["reply_markup"].inline_keyboard for b in r if b.callback_data]
                assert f"r_ub_alert:{client_ip}:22:tcp" in kb_btns
                assert f"router_block:{client_ip}" in kb_btns

                cb_mock.message.text = edit_kwargs["text"]
                cb_mock.data = f"r_ub_alert:{client_ip}:22:tcp"
                await cb_router_unblock_port_alert_action(cb_mock)

                row_after = await execute_read_one(
                    "SELECT * FROM temp_port_bans WHERE server_ip = 'router' AND client_ip = ? AND port = 22 AND protocol = 'tcp'",
                    (client_ip,),
                )
                assert row_after is None
                restored_kwargs = mock_edit.call_args.kwargs
                assert "22/tcp" not in restored_kwargs["text"]
                restored_cbs = [b.callback_data for r in restored_kwargs["reply_markup"].inline_keyboard for b in r if b.callback_data]
                assert f"r_bl_alert:{client_ip}:22:tcp" in restored_cbs
                assert f"r_al_alert:{client_ip}:22:tcp" in restored_cbs
    finally:
        await execute_write("DELETE FROM temp_port_bans WHERE server_ip = 'router' AND client_ip = ?", (client_ip,))
        await execute_write("DELETE FROM router_allowed_ports WHERE server_ip = 'router' AND client_ip = ?", (client_ip,))


@pytest.mark.asyncio
async def test_unban_router_ip_bounded_command():
    from modules.router.router import unban_router_ip
    from core.config import settings

    orig_enable = settings.router_monitor_enable
    orig_type = settings.router_type
    settings.router_monitor_enable = True
    settings.router_type = 'keenetic'

    try:
        with patch("modules.router.router.run_router_ssh_cmd", AsyncMock(return_value=(True, "", ""))) as mock_cmd:
            success, desc = await unban_router_ip("192.168.1.97")
            assert success is True
            mock_cmd.assert_called_once()
            called_cmd = mock_cmd.call_args[0][0]
            # Убеждаемся, что бесконечный while заменен на безопасный ограниченный цикл
            assert "while iptables" not in called_cmd
            assert "for i in 1 2 3" in called_cmd
    finally:
        settings.router_monitor_enable = orig_enable
        settings.router_type = orig_type


@pytest.mark.asyncio
async def test_handle_router_unblock_ip_safe_callback():
    from modules.router.handlers import handle_router_unblock_ip
    from aiogram.exceptions import TelegramBadRequest

    cb_mock = AsyncMock()
    cb_mock.data = "router_unblock:192.168.1.97"
    cb_mock.message = AsyncMock()
    cb_mock.message.chat.id = 12345
    cb_mock.message.message_id = 99
    cb_mock.message.text = "Alert\n\n🛑 <b>УСТРОЙСТВО 192.168.1.97 ЗАБЛОКИРОВАНО НА РОУТЕРЕ!</b>"
    # Симулируем ошибку таймаута Telegram Callback
    cb_mock.answer.side_effect = TelegramBadRequest(method="answerCallbackQuery", message="query is too old and response timeout expired or query ID is invalid")

    with patch("modules.router.handlers.unban_router_ip", AsyncMock(return_value=(True, "OK"))), \
         patch("modules.router.handlers.edit_rich_message", AsyncMock()) as mock_edit:
        # Хэндлер не должен падать с необработанным исключением
        await handle_router_unblock_ip(cb_mock)
        mock_edit.assert_called_once()
        # Проверяем, что текст сообщения обновился несмотря на таймаут callback
        new_text = mock_edit.call_args[1]["text"]
        assert "ЗАБЛОКИРОВАНО" not in new_text


