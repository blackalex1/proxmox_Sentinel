import pytest
from unittest.mock import AsyncMock, patch

@pytest.mark.asyncio
async def test_ssh_run_command_mocked():
    # Создаем моки для asyncssh
    mock_result = AsyncMock()
    mock_result.exit_status = 0
    mock_result.stdout = "mongosh success response"
    mock_result.stderr = ""
    
    from unittest.mock import MagicMock
    mock_conn = AsyncMock()
    mock_conn.run.return_value = mock_result
    mock_conn.is_closed = MagicMock(return_value=False)
    mock_conn.get_extra_info = MagicMock(return_value=None)
    
    with patch("asyncssh.connect", AsyncMock(return_value=mock_conn)) as mock_connect:
        from modules.proxmox.monitor.remote.ssh import run_remote_ssh_cmd
        
        server = {
            'ip': '192.168.1.50',
            'user': 'root',
            'key': 'config/dummy_key'
        }
        
        success, stdout, stderr = await run_remote_ssh_cmd(server, ["echo test"])
        
        # Проверяем корректность вызова и возвращаемых значений
        assert success is True
        assert stdout == "mongosh success response"
        assert stderr == ""
        
        mock_connect.assert_called_once_with(
            '192.168.1.50',
            username='root',
            client_keys=['config/dummy_key'],
            known_hosts=None,
            connect_timeout=10,
            keepalive_interval=30,
            keepalive_count_max=3
        )
        mock_conn.run.assert_called_once_with("echo test", check=False)


def test_non_root_ssh_sudo_formatting_and_tailer_helpers():
    from core.config import Settings
    from core.remote_ssh import (
        build_ssh_tailer_cmd,
        format_remote_command,
        should_use_ssh_sudo,
    )

    assert should_use_ssh_sudo({"ip": "1.2.3.4", "user": "root"}) is False
    assert should_use_ssh_sudo({"ip": "1.2.3.4", "user": "sentinel"}) is True
    assert should_use_ssh_sudo({"ip": "1.2.3.4", "user": "sentinel", "sudo": False}) is False
    assert should_use_ssh_sudo({"ip": "1.2.3.4", "user": "root", "sudo": True}) is True

    assert format_remote_command(["iptables-save"], use_sudo=True) == "sudo -n iptables-save"
    assert format_remote_command(["pct", "exec", "102", "--", "ss", "-atnup"], use_sudo=True) == (
        "sudo -n pct exec 102 -- ss -atnup"
    )
    assert format_remote_command(["if [ -f /var/log/kern.log ]; then echo ok; fi"], use_sudo=True) == (
        "sudo -n sh -c 'if [ -f /var/log/kern.log ]; then echo ok; fi'"
    )
    assert format_remote_command(["sh", "-c", "journalctl -k -f -n 0"], use_sudo=True) == (
        "sudo -n sh -c 'journalctl -k -f -n 0'"
    )
    assert format_remote_command(["sudo -n iptables-save"], use_sudo=True) == "sudo -n iptables-save"

    non_root = {"ip": "192.168.1.4", "port": 22, "user": "sentinel", "key": "/tmp/id_ecdsa"}
    tail_sh = build_ssh_tailer_cmd(non_root, ["sh", "-c", "exec journalctl -k -f -n 0"])
    assert tail_sh[-1] == "sudo -n sh -c 'exec journalctl -k -f -n 0'"
    assert "sentinel@192.168.1.4" in tail_sh

    tail_pct = build_ssh_tailer_cmd(non_root, ["pct", "exec", "104", "--", "tail", "-F", "-n", "0", "/opt/panel/2fa.log"])
    assert tail_pct[-1] == "sudo -n pct exec 104 -- tail -F -n 0 /opt/panel/2fa.log"

    root_srv = {"ip": "192.168.1.4", "port": 22, "user": "root", "key": "/tmp/id_ecdsa"}
    tail_root = build_ssh_tailer_cmd(root_srv, ["sh", "-c", "exec journalctl -k -f -n 0"])
    assert tail_root[-1] == "sh -c 'exec journalctl -k -f -n 0'"

    s = Settings(
        _env_file=None,
        BOT_TOKEN="123456:ABC",
        REMOTE_SERVER_IP="203.0.113.10",
        REMOTE_SERVER_USER="sentinel",
        REMOTE_SERVER_SSH_KEY="/tmp/k",
        PROXMOX_HOSTS_JSON='[{"id":"pve2","host":"10.0.0.2:8006","is_local":false,"ssh_host":"10.0.0.2","ssh_user":"sentinel","ssh_key":"/tmp/pve2","ssh_sudo":true}]',
    )
    assert should_use_ssh_sudo(s.remote_servers[0]) is True
    assert s.find_proxmox_host("pve2")["ssh_server"]["sudo"] is True


@pytest.mark.asyncio
async def test_run_remote_ssh_cmd_wraps_non_root_with_sudo(monkeypatch):
    from unittest.mock import MagicMock
    from core import remote_ssh

    remote_ssh._ssh_connections.clear()
    remote_ssh._auth_cooldown_until.clear()

    mock_result = AsyncMock()
    mock_result.exit_status = 0
    mock_result.stdout = "ok"
    mock_result.stderr = ""

    mock_conn = AsyncMock()
    mock_conn.run.return_value = mock_result
    mock_conn.is_closed = MagicMock(return_value=False)
    mock_conn.get_extra_info = MagicMock(return_value=None)

    with patch("asyncssh.connect", AsyncMock(return_value=mock_conn)):
        server = {"ip": "203.0.113.99", "user": "sentinel", "key": "config/dummy_ecdsa"}
        ok, stdout, _ = await remote_ssh.run_remote_ssh_cmd(server, ["iptables-save"])
        assert ok is True and stdout == "ok"
        mock_conn.run.assert_called_with("sudo -n iptables-save", check=False)

        ok2, _, _ = await remote_ssh.run_remote_ssh_cmd(server, ["vmstat 1 2"], use_sudo=False)
        assert ok2 is True
        mock_conn.run.assert_called_with("vmstat 1 2", check=False)

    remote_ssh._ssh_connections.clear()
