import pytest
import asyncio
from unittest.mock import AsyncMock, patch, MagicMock
from modules.proxmox.monitor.traffic.killer import get_and_kill_local_or_lxc_process
from modules.proxmox.monitor.traffic.firewall import block_local_ip


@pytest.mark.asyncio
async def test_get_and_kill_local_process():
    # Временно очищаем белый список процессов для теста
    from core.config import settings
    with settings.override(ips_process_whitelist=[]):
        # Сценарий 1: Локальный процесс на хосте (vmid == 0)
        mock_proc = AsyncMock()
        mock_proc.communicate.return_value = (b'tcp ESTAB 0 0 127.0.0.1:22 192.0.2.42:22 users:(("sshd",pid=12345,fd=3))', b"")
        
        with patch("asyncio.create_subprocess_exec", return_value=mock_proc) as mock_exec:
            proc_name, pid = await get_and_kill_local_or_lxc_process(vmid=0, spt=22)
            assert proc_name == "sshd"
            assert pid == "12345"
            
            # Проверяем, что был выполнен ss и соответствующий kill -9
            mock_exec.assert_any_call("ss", "-atnup", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            mock_exec.assert_any_call("kill", "-9", "12345", stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        
@pytest.mark.asyncio
async def test_get_and_kill_lxc_process():
    # Временно очищаем белый список процессов для теста
    from core.config import settings
    with settings.override(ips_process_whitelist=[]):
        # Сценарий 2: Процесс внутри LXC контейнера (vmid == 101)
        mock_proc = AsyncMock()
        mock_proc.communicate.return_value = (b'tcp ESTAB 0 0 127.0.0.1:80 192.0.2.42:80 users:(("nginx",pid=9876,fd=4))', b"")
        
        with patch("asyncio.create_subprocess_exec", return_value=mock_proc) as mock_exec:
            proc_name, pid = await get_and_kill_local_or_lxc_process(vmid=101, spt=80)
            assert proc_name == "nginx"
            assert pid == "9876"
            
            # Проверяем pct exec для получения сокетов и pct exec для kill -9
            mock_exec.assert_any_call("pct", "exec", "101", "--", "ss", "-atnup", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            mock_exec.assert_any_call("pct", "exec", "101", "--", "kill", "-9", "9876", stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)

@pytest.mark.asyncio
async def test_get_and_kill_whitelisted_process():
    # Сценарий 3: Попытка убить защищенный процесс из белого списка
    mock_proc = AsyncMock()
    mock_proc.communicate.return_value = (b'tcp ESTAB 0 0 127.0.0.1:22 192.0.2.42:22 users:(("systemd",pid=1,fd=5))', b"")
    
    from core.config import settings
    # Временно добавляем systemd в белый список
    with settings.override(ips_process_whitelist=["systemd"]):
        with patch("asyncio.create_subprocess_exec", return_value=mock_proc) as mock_exec:
            proc_name, pid = await get_and_kill_local_or_lxc_process(vmid=0, spt=22)
            assert proc_name == "systemd"
            assert pid == "WHITELISTED"
            
            # Проверяем, что ss выполнился, а kill -9 НЕ вызывался
            mock_exec.assert_any_call("ss", "-atnup", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            # Убеждаемся, что kill не вызывался
            for call in mock_exec.call_args_list:
                assert call[0][0] != "kill"

@pytest.mark.asyncio
async def test_block_local_ip():
    mock_proc = AsyncMock()
    mock_proc.communicate = AsyncMock(return_value=(b"", b""))
    mock_proc.returncode = 0

    with patch("asyncio.create_subprocess_exec", return_value=mock_proc) as mock_exec:
        success = await block_local_ip("198.51.100.42", delay=1)
        assert success is True

        # Проверяем, что команды iptables выполнены напрямую без shell-интерпретатора
        mock_exec.assert_any_call(
            "iptables", "-I", "OUTPUT", "-d", "198.51.100.42", "-m", "comment", "--comment", "AEGIS-TEMP-BLOCK", "-j", "DROP",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        mock_exec.assert_any_call(
            "iptables", "-I", "FORWARD", "-d", "198.51.100.42", "-m", "comment", "--comment", "AEGIS-TEMP-BLOCK", "-j", "DROP",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )


@pytest.mark.asyncio
async def test_get_and_kill_self_defense_bot_itself():
    import os
    my_pid = os.getpid()
    
    # Сценарий: Процесс имеет PID самого бота
    mock_proc = AsyncMock()
    mock_proc.communicate.return_value = (f'tcp ESTAB 0 0 127.0.0.1:22 192.0.2.42:22 users:(("python3",pid={my_pid},fd=3))'.encode(), b"")
    
    # Временно очищаем белый список процессов
    from core.config import settings
    with settings.override(ips_process_whitelist=[]):
        with patch("asyncio.create_subprocess_exec", return_value=mock_proc) as mock_exec:
            proc_name, pid = await get_and_kill_local_or_lxc_process(vmid=0, spt=22)
            
            # Проверяем, что процесс распознан как WHITELISTED (самозащита сработала)
            assert proc_name == "python3"
            assert pid == "WHITELISTED"
            
            # Проверяем, что ss выполнился, а kill -9 НЕ вызывался
            mock_exec.assert_any_call("ss", "-atnup", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            for call in mock_exec.call_args_list:
                assert call[0][0] != "kill"

@pytest.mark.asyncio
async def test_get_and_kill_self_defense_child_process():
    import os
    my_pid = os.getpid()
    child_pid = 99999
    
    # Сценарий: Процесс имеет другой PID, но его родитель - наш бот
    mock_proc = AsyncMock()
    mock_proc.communicate.return_value = (f'tcp ESTAB 0 0 127.0.0.1:22 192.0.2.42:22 users:(("python3",pid={child_pid},fd=3))'.encode(), b"")
    
    # Временно очищаем белый список процессов
    from core.config import settings
    
    # Мокаем проверку PPid в файле /proc/99999/status с правильной поддержкой контекстного менеджера с-команды
    mock_open = patch("builtins.open", MagicMock(side_effect=lambda path, *args, **kwargs: 
        MagicMock(__enter__=lambda s: s, __exit__=lambda s, *a: None, __iter__=lambda s: iter([f"Name: python3\n", f"PPid: {my_pid}\n"])) if "99999" in str(path) else open(path, *args, **kwargs)
    ))
    
    with settings.override(ips_process_whitelist=[]):
        with patch("asyncio.create_subprocess_exec", return_value=mock_proc) as mock_exec, \
             patch("os.path.exists", return_value=True), \
             mock_open:
             
            proc_name, pid = await get_and_kill_local_or_lxc_process(vmid=0, spt=22)
            
            # Проверяем, что процесс распознан как дочерний (WHITELISTED)
            assert proc_name == "python3"
            assert pid == "WHITELISTED"
            
            # Проверяем, что kill -9 НЕ вызывался
            for call in mock_exec.call_args_list:
                assert call[0][0] != "kill"


@pytest.mark.asyncio
async def test_get_bot_public_ip():
    from modules.proxmox.monitor.remote.helpers import get_bot_public_ip
    import core.sys_utils as sys_utils

    sys_utils.bot_public_ip = None

    with patch("core.sentinel_core_bridge.get_public_ip", return_value="203.0.113.88") as mock_core_ip:
        ip = await get_bot_public_ip()
        assert ip == "203.0.113.88"
        mock_core_ip.assert_called_once()
        # Cached value is reused without extra FFI calls
        ip2 = await get_bot_public_ip()
        assert ip2 == "203.0.113.88"
        mock_core_ip.assert_called_once()


@pytest.mark.asyncio
async def test_get_bot_public_ip_returns_none_without_http_fallback():
    from modules.proxmox.monitor.remote.helpers import get_bot_public_ip
    import core.sys_utils as sys_utils

    sys_utils.bot_public_ip = None

    with patch("core.sentinel_core_bridge.get_public_ip", return_value=None):
        ip = await get_bot_public_ip()
        assert ip is None



def test_parse_tcp_file():
    from modules.proxmox.monitor.remote.helpers import parse_tcp_file
    
    tcp_content = (
        "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
        "   0: 0100007F:0016 0100007F:0400 01 00000000:00000000 00:00000000 00000000  1000        0 12345 1 0000000000000000\n"
        "   1: 326433C6:3039 326433C6:0016 01 00000000:00000000 00:00000000 00000000     0        0 23456 1 0000000000000000\n"
    )
    
    mock_open = patch("builtins.open", MagicMock(side_effect=lambda path, *args, **kwargs: 
        MagicMock(__enter__=lambda s: s, __exit__=lambda s, *a: None, readlines=lambda: tcp_content.splitlines())
    ))
    
    with patch("os.path.exists", return_value=True), mock_open:
        conns = parse_tcp_file("/proc/999/net/tcp")
        assert len(conns) == 2
        assert conns[1] == (12345, "198.51.100.50", 22, 23456)


def test_get_active_ssh_ports_for_vps():
    from modules.proxmox.monitor.remote.helpers import get_active_ssh_ports_for_vps
    
    with patch("os.getpid", return_value=1000), \
         patch("modules.proxmox.monitor.remote.helpers.get_child_pids", return_value=[1001, 1002]), \
         patch("os.path.exists", side_effect=lambda path: True if "/proc/" in str(path) else False), \
         patch("builtins.open", MagicMock(side_effect=lambda path, *args, **kwargs:
             MagicMock(__enter__=lambda s: s, __exit__=lambda s, *a: None, read=lambda: "ssh" if "1001/comm" in str(path) else "bash")
         )), \
         patch("modules.proxmox.monitor.remote.helpers.get_process_socket_inodes", return_value={99999}), \
         patch("modules.proxmox.monitor.remote.helpers.parse_tcp_file", side_effect=lambda path: 
             [(43210, "198.51.100.50", 22, 99999)] if "1001" in str(path) else []
         ):
        ports = get_active_ssh_ports_for_vps("198.51.100.50")
        assert ports == [43210]


@pytest.mark.asyncio
async def test_handle_remote_ssh_auth_line_trusted_bot():
    from modules.proxmox.monitor.remote.auth import handle_remote_ssh_auth_line
    import modules.proxmox.monitor.remote.auth as remote_auth
    from core.config import settings
    
    server = {
        'ip': '198.51.100.50',
        'user': 'root',
        'key': 'config/dummy_key'
    }
    
    line = "May 27 21:00:00 server sshd[123]: Accepted publickey for root from 203.0.113.88 port 43210 ssh2: RSA SHA256:fingerprint_xyz"
    
    with settings.override(remote_monitor_ignore_keys=["bot@bot"], remote_monitor_ignore_ips=["203.0.113.88"]):
        remote_auth.remote_key_caches[server['ip']] = {"SHA256:fingerprint_xyz": "bot@bot"}
        import core.sys_utils as sys_utils
        sys_utils.bot_public_ip = "203.0.113.88"
        
        with patch("modules.proxmox.monitor.remote.auth.get_active_ssh_ports_for_vps", return_value=[43210]), \
             patch("modules.proxmox.monitor.remote.auth.refresh_remote_key_cache", AsyncMock()) as mock_refresh, \
             patch("modules.proxmox.monitor.remote.auth.send_alert_to_admins", AsyncMock()) as mock_send:
            await handle_remote_ssh_auth_line(line, server=server)
            mock_send.assert_not_called()
            mock_refresh.assert_not_called()


@pytest.mark.asyncio
async def test_handle_remote_ssh_auth_line_unauthorized_ip():
    from modules.proxmox.monitor.remote.auth import handle_remote_ssh_auth_line
    import modules.proxmox.monitor.remote.auth as remote_auth
    from core.config import settings
    
    server = {
        'ip': '198.51.100.50',
        'user': 'root',
        'key': 'config/dummy_key'
    }
    
    line = "May 27 21:00:00 server sshd[123]: Accepted publickey for root from 99.99.99.99 port 54321 ssh2: RSA SHA256:fingerprint_xyz"
    
    with settings.override(remote_monitor_ignore_keys=["bot@bot"], remote_monitor_ignore_ips=["203.0.113.88"]):
        remote_auth.remote_key_caches[server['ip']] = {"SHA256:fingerprint_xyz": "bot@bot"}
        import core.sys_utils as sys_utils
        sys_utils.bot_public_ip = "203.0.113.88"
        
        with patch("modules.proxmox.monitor.remote.auth.get_active_ssh_ports_for_vps", return_value=[]), \
             patch("modules.proxmox.monitor.remote.auth.refresh_remote_key_cache", AsyncMock()) as mock_refresh, \
             patch("modules.proxmox.monitor.remote.auth.send_alert_to_admins", AsyncMock()) as mock_send:
            await handle_remote_ssh_auth_line(line, server=server)
            
            mock_send.assert_called_once()
            alert_text = mock_send.call_args[0][0]
            assert "КРИТИЧЕСКАЯ УГРОЗА" in alert_text
            assert "Возможна утечка приватного ключа" in alert_text
            mock_refresh.assert_not_called()


@pytest.mark.asyncio
async def test_handle_remote_ssh_auth_line_compromised_container():
    from modules.proxmox.monitor.remote.auth import handle_remote_ssh_auth_line
    import modules.proxmox.monitor.remote.auth as remote_auth
    from core.config import settings
    
    server = {
        'ip': '198.51.100.50',
        'user': 'root',
        'key': 'config/dummy_key'
    }
    
    line = "May 27 21:00:00 server sshd[123]: Accepted publickey for root from 203.0.113.88 port 9999 ssh2: RSA SHA256:fingerprint_xyz"
    
    with settings.override(remote_monitor_ignore_keys=["bot@bot"], remote_monitor_ignore_ips=["203.0.113.88"]):
        remote_auth.remote_key_caches[server['ip']] = {"SHA256:fingerprint_xyz": "bot@bot"}
        import core.sys_utils as sys_utils
        sys_utils.bot_public_ip = "203.0.113.88"
        
        with patch("modules.proxmox.monitor.remote.auth.get_active_ssh_ports_for_vps", return_value=[43210]), \
             patch("modules.proxmox.monitor.remote.auth.refresh_remote_key_cache", AsyncMock()) as mock_refresh, \
             patch("modules.proxmox.monitor.remote.auth.send_alert_to_admins", AsyncMock()) as mock_send:
            await handle_remote_ssh_auth_line(line, server=server)
            
            mock_send.assert_called_once()
            alert_text = mock_send.call_args[0][0]
            assert "КРИТИЧЕСКАЯ УГРОЗА" in alert_text
            assert "Высокий риск компрометации хоста/контейнера" in alert_text
            mock_refresh.assert_not_called()




@pytest.mark.asyncio
async def test_parse_auth_line_ssh_close():
    from modules.proxmox.monitor.auth_parser import parse_auth_line
    
    # 1. Connection closed with user
    line = "Jun 04 21:28:15 server sshd[17820]: Connection closed by user alex 192.168.1.92 port 54305"
    event, msg = await parse_auth_line(line, vmid=109, timestamp="2026-06-04 21:28:15", container_name="Gleb")
    assert event is not None
    assert event['type'] == 'CLOSE'
    assert event['user'] == 'alex'
    assert event['pid'] == 17820
    assert "SSH сессия завершена" in msg
    assert "alex" in msg

    # 2. Connection closed preauth (should be ignored)
    line_preauth = "Jun 04 21:28:15 server sshd[17820]: Connection closed by 192.168.1.92 port 54305 [preauth]"
    event_pre, msg_pre = await parse_auth_line(line_preauth, vmid=109, timestamp="2026-06-04 21:28:15", container_name="Gleb")
    assert event_pre is None

    # 3. pam_unix session closed
    line_pam = "Jun 04 21:28:15 server sshd[17820]: pam_unix(sshd:session): session closed for user alex"
    event_pam, msg_pam = await parse_auth_line(line_pam, vmid=109, timestamp="2026-06-04 21:28:15", container_name="Gleb")
    assert event_pam is not None
    assert event_pam['type'] == 'CLOSE'
    assert event_pam['user'] == 'alex'

    # 4. Connection closed without user (should be ignored)
    line_nouser = "Jun 04 21:28:15 server sshd[17820]: Connection closed by 192.168.1.92 port 54305"
    event_nouser, msg_nouser = await parse_auth_line(line_nouser, vmid=109, timestamp="2026-06-04 21:28:15", container_name="Gleb")
    assert event_nouser is None

    # 5. Received disconnect (should be ignored)
    line_disc = "Jun 04 21:28:15 server sshd[17820]: Received disconnect from 192.168.1.92 port 54305"
    event_disc, msg_disc = await parse_auth_line(line_disc, vmid=109, timestamp="2026-06-04 21:28:15", container_name="Gleb")
    assert event_disc is None


@pytest.mark.asyncio
async def test_handle_remote_ssh_auth_line_sudo_exec_and_filters():
    from modules.proxmox.monitor.remote.auth import handle_remote_ssh_auth_line, _recent_sudo_events
    from modules.proxmox.monitor.state import lxc_auth_history
    from core.config import settings

    server = {"ip": "198.51.100.50", "user": "root", "key": "config/dummy_key"}
    lxc_auth_history[server["ip"]].clear()
    _recent_sudo_events.clear()

    sudo_line = "Dec 17 21:00:00 eu-relay-1 sudo[4512]:   ubuntu : TTY=pts/0 ; PWD=/home/ubuntu ; USER=root ; COMMAND=/bin/systemctl restart xray | cat"
    with settings.override(alert_sudo_execute=True, sudo_ignore_users=[]):
        with patch("modules.proxmox.monitor.remote.auth.send_alert_to_admins", AsyncMock()) as mock_send:
            await handle_remote_ssh_auth_line(sudo_line, server=server)
            # Identical line arriving within 2s (e.g. from overlapping journalctl streams) is deduplicated
            await handle_remote_ssh_auth_line(sudo_line, server=server)

            mock_send.assert_called_once()
            alert_text = mock_send.call_args[0][0]
            assert "VPS 198.51.100.50 (eu-relay-1)" in alert_text
            assert "ubuntu" in alert_text
            assert "root" in alert_text
            assert "/bin/systemctl restart xray ¦ cat" in alert_text
            assert len(lxc_auth_history[server["ip"]]) == 1
            assert lxc_auth_history[server["ip"]][0]["type"] == "SUDO"

    # Distinct sudo execution (different PID) is delivered
    sudo_line_2 = "Dec 17 21:00:01 eu-relay-1 sudo[4513]:   mallory : user NOT in sudoers ; TTY=pts/0 ; PWD=/home/mallory ; USER=root ; COMMAND=/bin/su"
    with settings.override(alert_sudo_execute=True, sudo_ignore_users=[]):
        with patch("modules.proxmox.monitor.remote.auth.send_alert_to_admins", AsyncMock()) as mock_send:
            await handle_remote_ssh_auth_line(sudo_line_2, server=server)
            mock_send.assert_called_once()
            alert_text = mock_send.call_args[0][0]
            assert "user NOT in sudoers" in alert_text
            assert "DENIED" in lxc_auth_history[server["ip"]][-1]["msg"]

    # User ignore filter
    ansible_line = "Dec 17 21:00:02 eu-relay-1 sudo[4514]:   ansible : PWD=/home/ansible ; USER=root ; COMMAND=/usr/bin/apt-get update"
    with settings.override(alert_sudo_execute=True, sudo_ignore_users=["ansible"]):
        with patch("modules.proxmox.monitor.remote.auth.send_alert_to_admins", AsyncMock()) as mock_send:
            await handle_remote_ssh_auth_line(ansible_line, server=server)
            mock_send.assert_not_called()

    # Global toggle disabled
    sudo_line_3 = "Dec 17 21:00:03 eu-relay-1 sudo[4515]:   ubuntu : TTY=pts/0 ; PWD=/home/ubuntu ; USER=root ; COMMAND=/usr/bin/id"
    with settings.override(alert_sudo_execute=False, sudo_ignore_users=[]):
        with patch("modules.proxmox.monitor.remote.auth.send_alert_to_admins", AsyncMock()) as mock_send:
            await handle_remote_ssh_auth_line(sudo_line_3, server=server)
            mock_send.assert_not_called()


@pytest.mark.asyncio
async def test_handle_auth_log_line_sudo_on_pve_host_and_lxc():
    from modules.proxmox.monitor.auth import handle_auth_log_line
    from modules.proxmox.monitor.state import lxc_auth_history, lxc_name_cache
    from modules.proxmox.api import proxmox_manager
    from core.config import settings

    lxc_auth_history.clear()
    host_sudo = "Dec 17 21:05:00 pve sudo[2100]:   admin : TTY=pts/0 ; PWD=/home/admin ; USER=root ; COMMAND=/usr/sbin/pct list"

    with settings.override(
        proxmox_hosts_json="",
        proxmox_host="192.168.1.100:8006",
        alert_sudo_execute=True,
        sudo_ignore_users=[],
    ):
        proxmox_manager.sync_clients()
        try:
            with patch("modules.proxmox.monitor.auth.send_alert_to_admins", AsyncMock()) as mock_send:
                await handle_auth_log_line(host_sudo, 0)
                mock_send.assert_called_once()
                alert_text = mock_send.call_args[0][0]
                assert "Хост Proxmox VE (192.168.1.100)" in alert_text
                assert "/usr/sbin/pct list" in alert_text

            s_key = proxmox_manager.state_key("local", 104)
            lxc_name_cache[s_key] = "vpn-node"
            lxc_sudo = "Dec 17 21:06:00 vpn-node sudo[2101]:   ubuntu : TTY=pts/0 ; PWD=/home/ubuntu ; USER=root ; COMMAND=/bin/ls"
            with patch("modules.proxmox.monitor.auth.send_alert_to_admins", AsyncMock()) as mock_send:
                await handle_auth_log_line(lxc_sudo, 104)
                mock_send.assert_called_once()
                alert_text = mock_send.call_args[0][0]
                assert "LXC 104 (vpn-node)" in alert_text
        finally:
            lxc_name_cache.pop(104, None)
            lxc_name_cache.pop(("local", 104), None)
            proxmox_manager.sync_clients()


@pytest.mark.asyncio
async def test_monitor_remote_server_launches_sudo_audit_task():
    from modules.proxmox.monitor.remote import watcher
    from core.config import settings

    launched = []

    async def fake_monitor_remote_task(server, service_name, command_args, callback):
        launched.append((server["ip"], service_name, list(command_args)))

    with settings.override(
        remote_servers=[{"ip": "198.51.100.50", "user": "root", "key": "dummy"}],
        alert_sudo_execute=True,
    ):
        with patch("modules.proxmox.monitor.remote.watcher.cleanup_remote_blocks_on_startup", AsyncMock()), \
             patch("modules.proxmox.monitor.remote.watcher.monitor_remote_task", side_effect=fake_monitor_remote_task):
            await watcher.monitor_remote_server()

    services = {name: args for _, name, args in launched}
    assert "SSH Auth" in services
    assert "Kernel Traffic" in services
    assert services.get("Sudo Audit") == ["journalctl", "-t", "sudo", "-t", "sudoedit", "-f", "-n", "0"]

    launched.clear()
    with settings.override(
        remote_servers=[{"ip": "198.51.100.50", "user": "root", "key": "dummy"}],
        alert_sudo_execute=False,
    ):
        with patch("modules.proxmox.monitor.remote.watcher.cleanup_remote_blocks_on_startup", AsyncMock()), \
             patch("modules.proxmox.monitor.remote.watcher.monitor_remote_task", side_effect=fake_monitor_remote_task):
            await watcher.monitor_remote_server()

    assert "Sudo Audit" not in {name for _, name, _ in launched}


def test_canonicalize_and_ttl_bot_sudo_commands(monkeypatch):
    from core.remote_ssh import (
        canonicalize_bot_sudo_command,
        canonicalize_log_sudo_command,
        clear_bot_sudo_commands,
        format_tailer_remote_args,
        is_bot_sudo_command,
        record_bot_sudo_command,
    )

    clear_bot_sudo_commands()
    bot_cmd = "sudo -n pct exec 102 -- cat /root/sentinel-panel/config/.env"
    log_cmd = "/usr/sbin/pct exec 102 -- cat /root/sentinel-panel/config/.env"
    assert canonicalize_bot_sudo_command(bot_cmd) == "pct exec 102 -- cat /root/sentinel-panel/config/.env"
    assert canonicalize_log_sudo_command(log_cmd) == "pct exec 102 -- cat /root/sentinel-panel/config/.env"

    remote_sh = "if [ -f /var/log/kern.log ]; then exec tail -n 0 -F /var/log/kern.log; fi"
    server = {"ip": "213.176.77.170", "user": "bot"}
    args = format_tailer_remote_args(server, ["sh", "-c", remote_sh])
    assert args == [f"sudo -n sh -c '{remote_sh}'"]
    assert is_bot_sudo_command("213.176.77.170", "bot", f"/usr/bin/sh -c {remote_sh}") is True
    # Нестандартный бинарник (/tmp/sh) не должен маскироваться под системный sh
    assert is_bot_sudo_command("213.176.77.170", "bot", f"/tmp/sh -c {remote_sh}") is False
    # Отказ sudo всегда должен вызывать алерт даже для совпадающей команды
    assert is_bot_sudo_command("213.176.77.170", "bot", f"/usr/bin/sh -c {remote_sh}", reason="not allowed") is False

    fake_now = [1000.0]
    monkeypatch.setattr("core.remote_ssh.time.monotonic", lambda: fake_now[0])
    clear_bot_sudo_commands()
    record_bot_sudo_command(server, "sudo -n id", ttl_sec=5.0)
    assert is_bot_sudo_command("213.176.77.170", "bot", "/usr/bin/id") is True
    fake_now[0] = 1006.0
    assert is_bot_sudo_command("213.176.77.170", "bot", "/usr/bin/id") is False


@pytest.mark.asyncio
async def test_run_remote_ssh_cmd_suppresses_bot_sudo_on_pve_host():
    from types import SimpleNamespace
    from core.config import settings
    from core.remote_ssh import clear_bot_sudo_commands, run_remote_ssh_cmd
    from modules.proxmox.monitor.auth import handle_auth_log_line

    clear_bot_sudo_commands()
    ssh_server = {"ip": "router.proxmox.home", "port": 22, "user": "bot"}
    mock_conn = MagicMock()
    mock_conn.run = AsyncMock(return_value=SimpleNamespace(exit_status=0, stdout=".env", stderr=""))

    with patch("core.remote_ssh.get_ssh_connection", AsyncMock(return_value=mock_conn)):
        ok, _, _ = await run_remote_ssh_cmd(
            ssh_server,
            ["pct", "exec", "102", "--", "cat", "/root/sentinel-panel/config/.env"],
        )
    assert ok is True

    dummy_client = SimpleNamespace(
        host_id="pve-router",
        display_name="PVE-Router",
        host="192.168.1.4:8006",
        ssh_server=ssh_server,
    )

    with settings.override(alert_sudo_execute=True, sudo_ignore_users=[]):
        with patch("modules.proxmox.monitor.auth.proxmox_manager") as mock_mgr, \
             patch("modules.proxmox.monitor.auth.send_alert_to_admins", AsyncMock()) as mock_alert, \
             patch("core.sentinel_core_bridge.parse_auth_line") as mock_parse:
            mock_mgr.get_client.return_value = dummy_client

            # 1) Собственная команда бота на PVE-Router (host != ssh_host) должна подавляться
            mock_parse.return_value = {
                "type": "SUDO_EXEC",
                "user": "bot",
                "run_as": "root",
                "source_ip": "LOCAL",
                "command": "/usr/sbin/pct exec 102 -- cat /root/sentinel-panel/config/.env",
                "reason": "",
                "raw_line": "sudo: bot : USER=root ; COMMAND=/usr/sbin/pct exec 102 -- cat /root/sentinel-panel/config/.env",
            }
            await handle_auth_log_line("Dec 25 23:45:00 pve sudo: ...", vmid=0, host_id="pve-router")
            mock_alert.assert_not_awaited()

            # 2) Отказанная команда с тем же текстом должна слать алерт
            mock_parse.return_value = {
                "type": "SUDO_EXEC",
                "user": "bot",
                "run_as": "root",
                "source_ip": "LOCAL",
                "command": "/usr/sbin/pct exec 102 -- cat /root/sentinel-panel/config/.env",
                "reason": "command not allowed",
                "raw_line": "sudo: bot : command not allowed",
            }
            await handle_auth_log_line("Dec 25 23:45:01 pve sudo: ...", vmid=0, host_id="pve-router")
            assert mock_alert.await_count == 1

            # 3) Несанкционированный sudo (bash) от того же пользователя bot должен слать алерт
            mock_parse.return_value = {
                "type": "SUDO_EXEC",
                "user": "bot",
                "run_as": "root",
                "source_ip": "LOCAL",
                "command": "/bin/bash",
                "reason": "",
                "raw_line": "sudo: bot : USER=root ; COMMAND=/bin/bash",
            }
            await handle_auth_log_line("Dec 25 23:45:02 pve sudo: ...", vmid=0, host_id="pve-router")
            assert mock_alert.await_count == 2

            # 4) Внутри LXC (vmid=102) подавление host-команд не действует
            mock_parse.return_value = {
                "type": "SUDO_EXEC",
                "user": "bot",
                "run_as": "root",
                "source_ip": "LOCAL",
                "command": "/usr/sbin/pct exec 102 -- cat /root/sentinel-panel/config/.env",
                "reason": "",
                "raw_line": "sudo: bot : USER=root ; COMMAND=/usr/sbin/pct exec 102 -- cat /root/sentinel-panel/config/.env",
            }
            await handle_auth_log_line("Dec 25 23:45:03 lxc sudo: ...", vmid=102, host_id="pve-router")
            assert mock_alert.await_count == 3


@pytest.mark.asyncio
async def test_remote_vps_bot_sudo_suppressed_and_unauthorized_alerts():
    from core.config import settings
    from core.remote_ssh import clear_bot_sudo_commands, format_tailer_remote_args
    from modules.proxmox.monitor.remote.auth import handle_remote_ssh_auth_line

    clear_bot_sudo_commands()
    server = {"ip": "213.176.77.170", "port": 22, "user": "bot"}
    script = "if command -v journalctl >/dev/null 2>&1; then exec journalctl -t sudo -f -n 0; fi"
    format_tailer_remote_args(server, ["sh", "-c", script])

    with settings.override(alert_sudo_execute=True, sudo_ignore_users=[]):
        with patch("modules.proxmox.monitor.remote.auth.send_alert_to_admins", AsyncMock()) as mock_alert, \
             patch("core.sentinel_core_bridge.parse_auth_line") as mock_parse:
            # 1) Собственный tailer на VPS подавляется
            mock_parse.return_value = {
                "type": "SUDO_EXEC",
                "user": "bot",
                "run_as": "root",
                "source_ip": "LOCAL",
                "command": f"/usr/bin/sh -c {script}",
                "reason": "",
                "raw_line": f"sudo: bot : USER=root ; COMMAND=/usr/bin/sh -c {script}",
            }
            await handle_remote_ssh_auth_line("Dec 25 23:45:10 vps sudo: ...", server)
            mock_alert.assert_not_awaited()

            # 2) Неизвестная команда sudo id от bot на VPS вызывает алерт
            mock_parse.return_value = {
                "type": "SUDO_EXEC",
                "user": "bot",
                "run_as": "root",
                "source_ip": "LOCAL",
                "command": "/usr/bin/id",
                "reason": "",
                "raw_line": "sudo: bot : USER=root ; COMMAND=/usr/bin/id",
            }
            await handle_remote_ssh_auth_line("Dec 25 23:45:11 vps sudo: ...", server)
            assert mock_alert.await_count == 1


@pytest.mark.asyncio
async def test_real_world_sudo_quoting_and_escaping_formats_suppressed():
    from types import SimpleNamespace
    from core.config import settings
    from core.remote_ssh import (
        build_ssh_tailer_cmd,
        clear_bot_sudo_commands,
        run_remote_ssh_cmd,
    )
    from modules.proxmox.monitor.auth import handle_auth_log_line
    from modules.proxmox.monitor.remote.auth import handle_remote_ssh_auth_line

    clear_bot_sudo_commands()
    vps_server = {"ip": "213.176.77.170", "port": 22, "user": "bot", "key": "/tmp/id_rsa_remote"}
    pve_ssh = {"ip": "router.proxmox.home", "port": 22, "user": "bot", "key": "/tmp/id_rsa_pve_router"}
    pve_client = SimpleNamespace(
        host_id="pve-router",
        display_name="PVE-Router",
        host="router.proxmox.home:8006",
        ssh_server=pve_ssh,
    )

    mock_conn = MagicMock()
    mock_conn.run = AsyncMock(return_value=SimpleNamespace(exit_status=0, stdout="", stderr=""))
    fmt_arg = '{{range .Mounts}}{{if eq .Destination "/app/config"}}{{.Source}}{{end}}{{end}}'

    with patch("core.remote_ssh.get_ssh_connection", AsyncMock(return_value=mock_conn)):
        # Реальные вызовы discover_panels на VPS и PVE + pvedaemon tailer
        await run_remote_ssh_cmd(vps_server, ["docker", "inspect", "spectre-panel", "--format", fmt_arg])
        await run_remote_ssh_cmd(pve_ssh, ["pct", "exec", "102", "--", "docker", "inspect", "spectre-panel", "--format", fmt_arg])

    pve_sh = (
        "if [ -f /var/log/auth.log ] || [ -f /var/log/secure ]; then "
        "if command -v stdbuf >/dev/null 2>&1; then exec stdbuf -oL journalctl -t pvedaemon -f -n 0; "
        "elif command -v journalctl >/dev/null 2>&1; then exec journalctl -t pvedaemon -f -n 0; "
        "else sleep 300; fi; else sleep 300; fi"
    )
    build_ssh_tailer_cmd(pve_ssh, ["sh", "-c", pve_sh])
    # Nested single-quote script (как LXC tailer на PVE-Router)
    lxc_sh = "if [ -f /var/lib/lxc/102/rootfs/var/log/auth.log ]; then exec tail -n 0 -F /var/lib/lxc/102/rootfs/var/log/auth.log; else exec pct exec 102 -- sh -c 'exec journalctl -f -n 0'; fi"
    build_ssh_tailer_cmd(pve_ssh, ["sh", "-c", lxc_sh])

    with settings.override(alert_sudo_execute=True, sudo_ignore_users=[]):
        # 1) VPS sudo < 1.9 логирует `\"/app/config\"` без внешних одинарных кавычек
        with patch("modules.proxmox.monitor.remote.auth.send_alert_to_admins", AsyncMock()) as mock_vps_alert, \
             patch("core.sentinel_core_bridge.parse_auth_line") as mock_parse:
            mock_parse.return_value = {
                "type": "SUDO_EXEC",
                "user": "bot",
                "run_as": "root",
                "source_ip": "LOCAL",
                "command": r'/usr/bin/docker inspect spectre-panel --format {{range .Mounts}}{{if eq .Destination \"/app/config\"}}{{.Source}}{{end}}{{end}}',
                "reason": "",
                "raw_line": "sudo: docker inspect",
            }
            await handle_remote_ssh_auth_line("Dec 26 00:16:31 vps sudo[202726]: ...", vps_server)
            mock_vps_alert.assert_not_awaited()

        # 2) PVE sudo >= 1.9 логирует `'...'` вокруг `--format` и `-c '...'`, и старый не-quoted вариант nested quotes
        with patch("modules.proxmox.monitor.auth.proxmox_manager") as mock_mgr, \
             patch("modules.proxmox.monitor.auth.send_alert_to_admins", AsyncMock()) as mock_pve_alert, \
             patch("core.sentinel_core_bridge.parse_auth_line") as mock_parse:
            mock_mgr.get_client.return_value = pve_client

            for log_cmd in (
                """/usr/sbin/pct exec 102 -- docker inspect spectre-panel --format '{{range .Mounts}}{{if eq .Destination "/app/config"}}{{.Source}}{{end}}{{end}}'""",
                f"/usr/bin/sh -c '{pve_sh}'",
                f"/usr/bin/sh -c {lxc_sh}",
            ):
                mock_parse.return_value = {
                    "type": "SUDO_EXEC",
                    "user": "bot",
                    "run_as": "root",
                    "source_ip": "LOCAL",
                    "command": log_cmd,
                    "reason": "",
                    "raw_line": f"sudo: {log_cmd}",
                }
                await handle_auth_log_line("Dec 26 00:16:34 proxmox sudo: ...", vmid=0, host_id="pve-router")

            mock_pve_alert.assert_not_awaited()

            # 3) Но /tmp/pct всё равно не считается системным бинарником и должен слать алерт
            mock_parse.return_value = {
                "type": "SUDO_EXEC",
                "user": "bot",
                "run_as": "root",
                "source_ip": "LOCAL",
                "command": "/tmp/pct exec 102 -- docker inspect spectre-panel --format '{{range .Mounts}}{{if eq .Destination \"/app/config\"}}{{.Source}}{{end}}{{end}}'",
                "reason": "",
                "raw_line": "sudo: /tmp/pct",
            }
            await handle_auth_log_line("Dec 26 00:16:35 proxmox sudo: ...", vmid=0, host_id="pve-router")
            mock_pve_alert.assert_awaited_once()


@pytest.mark.asyncio
async def test_long_sudo_iptables_command_truncated_at_960_bytes_suppressed():
    import shlex
    from types import SimpleNamespace
    from core.config import settings
    from core.firewall_common import build_ensure_log_rule_shell
    from core.remote_ssh import clear_bot_sudo_commands, run_remote_ssh_cmd
    from modules.proxmox.monitor.auth import handle_auth_log_line
    from modules.proxmox.monitor.firewall import _build_pve_log_specs

    clear_bot_sudo_commands()
    pve_ssh = {"ip": "router.proxmox.home", "port": 22, "user": "bot", "key": "/tmp/id_rsa_pve_router"}
    pve_client = SimpleNamespace(
        host_id="pve-router",
        display_name="PVE-Router",
        host="router.proxmox.home:8006",
        ssh_server=pve_ssh,
    )

    specs = _build_pve_log_specs()
    v4_cmds = [build_ensure_log_rule_shell("iptables", ch, args, pfx) for ch, args, pfx in specs]
    v6_cmds = [build_ensure_log_rule_shell("ip6tables", ch, args, pfx) for ch, args, pfx in specs]
    full_script = (
        "modprobe br_netfilter 2>/dev/null || true; "
        "sysctl -w net.bridge.bridge-nf-call-iptables=1 >/dev/null 2>&1 || true; "
        "sysctl -w net.bridge.bridge-nf-call-ip6tables=1 >/dev/null 2>&1 || true; "
        + " && ".join(v4_cmds)
        + "; if command -v ip6tables >/dev/null 2>&1; then "
        + "; ".join(f"({c} || true)" for c in v6_cmds)
        + "; fi"
    )
    assert len(full_script) > 1000

    mock_conn = MagicMock()
    mock_conn.run = AsyncMock(return_value=SimpleNamespace(exit_status=0, stdout="", stderr=""))
    with patch("core.remote_ssh.get_ssh_connection", AsyncMock(return_value=mock_conn)):
        await run_remote_ssh_cmd(pve_ssh, [full_script])

    # Реальная обрезанная до ~908 байт строка из syslog `sudo` (`syslog_maxlen = 960`)
    truncated_log_cmd = (
        r"/usr/bin/sh -c 'modprobe br_netfilter 2>/dev/null || true; "
        r"sysctl -w net.bridge.bridge-nf-call-iptables=1 >/dev/null 2>&1 || true; "
        r"sysctl -w net.bridge.bridge-nf-call-ip6tables=1 >/dev/null 2>&1 || true; "
        r"(iptables -C FORWARD -m physdev --physdev-out veth+ -m conntrack --ctstate NEW -m comment --comment AEGIS-IPS-LOG -j LOG --log-prefix \'LXC_CONN: \' 2>/dev/null || "
        r"iptables -C FORWARD -m physdev --physdev-out veth+ -m conntrack --ctstate NEW -j LOG --log-prefix \'LXC_CONN: \' 2>/dev/null || "
        r"iptables -I FORWARD -m physdev --physdev-out veth+ -m conntrack --ctstate NEW -m comment --comment AEGIS-IPS-LOG -j LOG --log-prefix \'LXC_CONN: \' 2>/dev/null || "
        r"iptables -I FORWARD -m physdev --physdev-out veth+ -m conntrack --ctstate NEW -j LOG --log-prefix \'LXC_CONN: \') && "
        r"(iptables -C FORWARD -m physdev --physdev-in veth+ -m conntrack --ctstate NEW -m comment --comment AEGIS-IPS-LOG -j LOG --log-prefix"
    )

    with settings.override(alert_sudo_execute=True, sudo_ignore_users=[]):
        with patch("modules.proxmox.monitor.auth.proxmox_manager") as mock_mgr, \
             patch("modules.proxmox.monitor.auth.send_alert_to_admins", AsyncMock()) as mock_alert, \
             patch("core.sentinel_core_bridge.parse_auth_line") as mock_parse:
            mock_mgr.get_client.return_value = pve_client

            # 1) Обрезанный на ~960 байт лог собственной команды iptables должен подавляться
            mock_parse.return_value = {
                "type": "SUDO_EXEC",
                "user": "bot",
                "run_as": "root",
                "source_ip": "LOCAL",
                "command": truncated_log_cmd,
                "reason": "",
                "raw_line": f"sudo: {truncated_log_cmd}",
            }
            await handle_auth_log_line("Dec 26 00:29:13 proxmox sudo: ...", vmid=0, host_id="pve-router")
            mock_alert.assert_not_awaited()

            # 2) Короткий префикс (< 350 символов) НИКОГДА не подавляется
            short_prefix = f"/usr/bin/sh -c {shlex.quote(full_script[:120])}"
            mock_parse.return_value = {
                "type": "SUDO_EXEC",
                "user": "bot",
                "run_as": "root",
                "source_ip": "LOCAL",
                "command": short_prefix,
                "reason": "",
                "raw_line": f"sudo: {short_prefix}",
            }
            await handle_auth_log_line("Dec 26 00:29:14 proxmox sudo: ...", vmid=0, host_id="pve-router")
            assert mock_alert.await_count == 1

            # 3) Длинный префикс с дописанной чужой командой (`&& id`) НЕ должен подавляться
            hijacked = truncated_log_cmd + " && id"
            mock_parse.return_value = {
                "type": "SUDO_EXEC",
                "user": "bot",
                "run_as": "root",
                "source_ip": "LOCAL",
                "command": hijacked,
                "reason": "",
                "raw_line": f"sudo: {hijacked}",
            }
            await handle_auth_log_line("Dec 26 00:29:15 proxmox sudo: ...", vmid=0, host_id="pve-router")
            assert mock_alert.await_count == 2


@pytest.mark.asyncio
async def test_vps_truncated_sudo_iptables_with_bracket_ellipsis_suppressed():
    from types import SimpleNamespace
    from core.config import settings
    from core.firewall_common import build_ensure_log_rule_shell
    from core.remote_ssh import clear_bot_sudo_commands, run_remote_ssh_cmd
    from modules.proxmox.monitor.remote.auth import _recent_sudo_events, handle_remote_ssh_auth_line

    clear_bot_sudo_commands()
    _recent_sudo_events.clear()
    vps_server = {"ip": "213.176.77.170", "port": 22, "user": "bot", "key": "/tmp/id_rsa_remote"}

    match_args = ["-p", "tcp", "-m", "multiport", "--dports", "22,3306,3389,5432,8006,27017", "-m", "conntrack", "--ctstate", "NEW"]
    v4_cmd = build_ensure_log_rule_shell("iptables", "OUTPUT", match_args, "REMOTE_CONN_OUT: ")
    v6_cmd = build_ensure_log_rule_shell("ip6tables", "OUTPUT", match_args, "REMOTE_CONN_OUT: ")
    script = f"{v4_cmd}; if command -v ip6tables >/dev/null 2>&1; then ({v6_cmd} || true); fi"

    mock_conn = MagicMock()
    mock_conn.run = AsyncMock(return_value=SimpleNamespace(exit_status=0, stdout="", stderr=""))
    with patch("core.remote_ssh.get_ssh_connection", AsyncMock(return_value=mock_conn)):
        await run_remote_ssh_cmd(vps_server, [script])

    truncated_with_brackets = (
        r"/usr/bin/sh -c (iptables -C OUTPUT -p tcp -m multiport --dports 22,3306,3389,5432,8006,27017 "
        r"-m conntrack --ctstate NEW -m comment --comment AEGIS-IPS-LOG -j LOG --log-prefix \'REMOTE_CONN_OUT: \' 2>/dev/null || "
        r"iptables -C OUTPUT -p tcp -m multiport --dports 22,3306,3389,5432,8006,27017 -m conntrack --ctstate NEW -j LOG --log-prefix \'REMOTE_CONN_OUT: \' 2>/dev/null || "
        r"iptables -I OUTPUT -p tcp -m multiport --dports 22,3306,3389,5432,8006,27017 -m conntrack --ctstate NEW -m comment --comment AEGIS-IPS-LOG -j LOG --log-prefix \'REMOTE_CONN_OUT: \' 2>/dev/null || "
        r"iptables -I OUTPUT -p tcp -m multiport --dports 22,3306,3389,5432,8006,27017 -m conntrack --ctstate NEW -j LOG --log-prefix \'REMOTE_CONN_OUT: \'); "
        r"if command -v ip6tables >/dev/null 2>&1; then ((ip6tables -C OUTPUT -p tcp -m multiport --dports 22,3306,3389,5432,8006,27017 -m conntrack --ctstate NEW -m comment --comment AEGIS-IPS-LOG -j LOG [...]"
    )

    with settings.override(alert_sudo_execute=True, sudo_ignore_users=[]):
        with patch("modules.proxmox.monitor.remote.auth.send_alert_to_admins", AsyncMock()) as mock_alert, \
             patch("core.sentinel_core_bridge.parse_auth_line") as mock_parse:
            # 1) Обрезанная sudo 1.9 с `[...]` на 960 байтах должна подавляться
            mock_parse.return_value = {
                "type": "SUDO_EXEC",
                "user": "bot",
                "run_as": "root",
                "source_ip": "LOCAL",
                "command": truncated_with_brackets,
                "reason": "",
                "raw_line": f"sudo[240509]: bot : USER=root ; COMMAND={truncated_with_brackets}",
            }
            await handle_remote_ssh_auth_line("Dec 26 02:01:36 vps sudo[240509]: 1", vps_server)
            mock_alert.assert_not_awaited()

            # 2) Маркер `...` тоже подавляется
            mock_parse.return_value["command"] = truncated_with_brackets.replace(" [...]", "...")
            await handle_remote_ssh_auth_line("Dec 26 02:01:36 vps sudo[240510]: 2", vps_server)
            mock_alert.assert_not_awaited()

            # 3) Дописанная команда после префикса и отказ sudo по-прежнему шлют алерт
            mock_parse.return_value["command"] = truncated_with_brackets + " && id"
            await handle_remote_ssh_auth_line("Dec 26 02:01:36 vps sudo[240511]: 3", vps_server)
            assert mock_alert.await_count == 1

            mock_parse.return_value["command"] = truncated_with_brackets
            mock_parse.return_value["reason"] = "command not allowed"
            await handle_remote_ssh_auth_line("Dec 26 02:01:36 vps sudo[240512]: 4", vps_server)
            assert mock_alert.await_count == 2


@pytest.mark.asyncio
async def test_remote_vps_nat_ssh_token_and_fingerprint_verification(tmp_path):
    from types import SimpleNamespace
    import asyncssh
    from core.config import settings
    from core.remote_ssh import _ssh_connections, get_ssh_connection
    from core.runtime_state import clear_bot_ssh_nat_state, parse_ssh_cmd_target
    from modules.proxmox.monitor.remote.auth import (
        _recent_ssh_login_lines,
        handle_remote_ssh_auth_line,
        remote_key_caches,
    )
    from modules.proxmox.monitor.remote.helpers import get_active_ssh_ports_for_vps
    from modules.proxmox.monitor.utils import LogTailer

    assert parse_ssh_cmd_target(["ssh", "-i", "/k", "-o", "ConnectTimeout=5", "-p", "2222", "bot@213.176.77.170", "tail -F"]) == (
        "213.176.77.170",
        2222,
        "bot",
    )

    priv = asyncssh.generate_private_key("ecdsa-sha2-nistp256")
    key_file = tmp_path / "id_rsa_remote"
    key_file.write_bytes(priv.export_private_key())
    fp_raw = priv.get_fingerprint("sha256")

    clear_bot_ssh_nat_state()
    _recent_ssh_login_lines.clear()
    _ssh_connections.clear()

    server = {"ip": "213.176.77.170", "port": 22, "user": "bot", "key": str(key_file)}
    nat_public_ip = "89.110.53.137"

    # Эмулируем успешный asyncssh connect + неуспешный connect (который обязан отозвать свой NAT-токен)
    fake_sock = MagicMock()
    fake_sock.getsockname.return_value = ("192.168.1.5", 49100)
    fake_conn = MagicMock()
    fake_conn.is_closed.return_value = False
    fake_conn.get_extra_info.return_value = fake_sock

    async def fake_asyncssh_connect(ip, **kwargs):
        if kwargs.get("port") == 2222:
            raise asyncssh.PermissionDenied("bad key")
        return fake_conn

    with patch("core.remote_ssh.asyncssh.connect", side_effect=fake_asyncssh_connect):
        conn = await get_ssh_connection(server)
        assert conn is fake_conn
        with pytest.raises(asyncssh.PermissionDenied):
            await get_ssh_connection({"ip": "213.176.77.170", "port": 2222, "user": "bot", "key": str(key_file)})

    # Кастомный порт host:port также должен находиться get_active_ssh_ports_for_vps
    _ssh_connections["213.176.77.170:2222"] = fake_conn
    try:
        with patch("core.sentinel_core_bridge.find_local_bot_socket_ports", return_value=[]):
            assert 49100 in get_active_ssh_ports_for_vps("213.176.77.170")
    finally:
        _ssh_connections.pop("213.176.77.170:2222", None)
        _ssh_connections.clear()

    # Эмулируем LogTailer (один успешный SSH и один упавший с Permission denied / returncode=255)
    ok_proc = MagicMock()
    ok_proc.pid = 41001
    ok_proc.returncode = 0
    ok_proc.stdout = MagicMock()
    ok_proc.stdout.readline = AsyncMock(side_effect=[b"log-line\n", b""])
    ok_proc.stderr = MagicMock()
    ok_proc.stderr.read = AsyncMock(return_value=b"")
    ok_proc.wait = AsyncMock(return_value=0)

    fail_proc = MagicMock()
    fail_proc.pid = 41002
    fail_proc.returncode = 255
    fail_proc.stdout = MagicMock()
    fail_proc.stdout.readline = AsyncMock(side_effect=[b""])
    fail_proc.stderr = MagicMock()
    fail_proc.stderr.read = AsyncMock(return_value=b"Permission denied (publickey).")
    fail_proc.wait = AsyncMock(return_value=255)

    with patch("modules.proxmox.monitor.utils.asyncio.create_subprocess_exec", side_effect=[ok_proc, fail_proc]), \
         patch.object(LogTailer, "_track_ssh_proc_ports", AsyncMock()):
        t1 = LogTailer(["ssh", "-i", str(key_file), "bot@213.176.77.170", "tail -F"], AsyncMock())
        await t1.start()
        await t1.task
        t2 = LogTailer(["ssh", "-i", str(key_file), "bot@213.176.77.170", "tail -F"], AsyncMock())
        await t2.start()
        await t2.task

    # Итого должно остаться ровно 2 валидных 1-to-1 токена (от fake_conn и от t1)
    def _mk_parse_event(user, src_ip, port, pid, fp):
        return {
            "type": "SSH_LOGIN",
            "user": user,
            "source_ip": src_ip,
            "port": port,
            "pid": pid,
            "auth_method": "publickey",
            "key_fingerprint": fp,
        }

    with settings.override(remote_monitor_ignore_keys=["bot@bot"], remote_monitor_ignore_ips=[]):
        remote_key_caches.pop("213.176.77.170", None)
        with patch("modules.proxmox.monitor.remote.auth.get_bot_public_ip", AsyncMock(return_value=nat_public_ip)), \
             patch("core.sys_utils.get_local_machine_ips", return_value={"127.0.0.1", "192.168.1.5"}), \
             patch("modules.proxmox.monitor.remote.auth.get_active_ssh_ports_for_vps", return_value=[49100]), \
             patch("modules.proxmox.monitor.remote.auth.refresh_remote_key_cache", AsyncMock()) as mock_refresh, \
             patch("modules.proxmox.monitor.remote.auth.send_alert_to_admins", AsyncMock()) as mock_send, \
             patch("modules.proxmox.monitor.utils.get_geoip_info", AsyncMock(return_value="RU")), \
             patch("core.sentinel_core_bridge.parse_auth_line") as mock_parse:

            # 1) Первые 2 входа с NAT-портами < 32768 (10572 и 17769) должны пройти по токенам и НЕ слать алерт
            mock_parse.return_value = _mk_parse_event("bot", nat_public_ip, 10572, 240100, fp_raw)
            await handle_remote_ssh_auth_line("Dec 26 02:01:23 vps sshd-session[240100]: conn1", server=server)
            mock_parse.return_value = _mk_parse_event("bot", nat_public_ip, 17769, 240166, fp_raw)
            await handle_remote_ssh_auth_line("Dec 26 02:01:25 vps sshd-session[240166]: conn2", server=server)
            mock_send.assert_not_awaited()
            mock_refresh.assert_not_awaited()

            # 2) Повтор той же подтверждённой NAT-сессии (--since после реконнекта) тоже не должен слать алерт
            mock_parse.return_value = _mk_parse_event("bot", nat_public_ip, 10572, 240100, fp_raw)
            await handle_remote_ssh_auth_line("Dec 26 02:01:23 vps sshd-session[240100]: conn1-replay", server=server)
            mock_send.assert_not_awaited()

            # 3) Лишний 3-й вход с тем же ключом и тем же NAT IP (токенов больше нет) -> КРИТИЧЕСКАЯ УГРОЗА!
            mock_parse.return_value = _mk_parse_event("bot", nat_public_ip, 35504, 240273, fp_raw)
            await handle_remote_ssh_auth_line("Dec 26 02:01:31 vps sshd-session[240273]: rogue", server=server)
            assert mock_send.await_count == 1
            assert "сторонним процессом" in mock_send.call_args[0][0]

            # 4) Даже при активном токене: чужой пользователь (root) с ключом бота -> НЕ подавляется (КРИТИЧЕСКАЯ УГРОЗА)
            from core.runtime_state import record_bot_ssh_connect
            record_bot_ssh_connect("213.176.77.170", 22, "bot", ttl_sec=60.0)
            mock_parse.return_value = _mk_parse_event("root", nat_public_ip, 30201, 240396, fp_raw)
            await handle_remote_ssh_auth_line("Dec 26 02:01:36 vps sshd-session[240396]: root-hijack", server=server)
            assert mock_send.await_count == 2
            assert "сторонним процессом" in mock_send.call_args[0][0]

            # 5) Чужой ключ админа при активном токене -> обычный алерт без расхода токена бота, и последующий вход бота проходит!
            mock_parse.return_value = _mk_parse_event("bot", nat_public_ip, 28046, 240500, "SHA256:AnotherAdminKey123")
            await handle_remote_ssh_auth_line("Dec 26 02:01:37 vps sshd-session[240500]: admin", server=server)
            assert mock_send.await_count == 3
            assert "КРИТИЧЕСКАЯ УГРОЗА" not in mock_send.call_args[0][0]

            # Ранее выданный токен остался нетронутым — легитимный вход бота по своему ключу подавляется
            mock_parse.return_value = _mk_parse_event("bot", nat_public_ip, 28047, 240501, fp_raw)
            await handle_remote_ssh_auth_line("Dec 26 02:01:38 vps sshd-session[240501]: bot-ok", server=server)
            assert mock_send.await_count == 3

            # 6) Вход с неавторизованного IP по ключу бота -> утечка ключа
            mock_parse.return_value = _mk_parse_event("bot", "198.51.100.99", 54321, 240502, fp_raw)
            await handle_remote_ssh_auth_line("Dec 26 02:01:39 vps sshd-session[240502]: leak", server=server)
            assert mock_send.await_count == 4
            assert "утечка приватного ключа" in mock_send.call_args[0][0]

    clear_bot_ssh_nat_state()
    _recent_ssh_login_lines.clear()









