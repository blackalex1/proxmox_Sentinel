import asyncio
import json
import os
import tempfile
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.config import settings
from core.db import (
    add_trusted_vpn_vmid,
    execute_read_all,
    execute_write,
    remove_trusted_vpn_vmid,
)
from core.messages.ban_center import get_target_label
from core.remote_ssh import get_ssh_base_cmd
from core.spectre_client import SpectreClientManager
from modules.proxmox.api import proxmox_manager
from modules.proxmox.monitor.state import (
    lxc_alert_throttle,
    lxc_auth_history,
    lxc_name_cache,
    lxc_state_cache,
    lxc_traffic_history,
)
from modules.proxmox.monitor.trusted_vmids import (
    is_vpn_vmid,
    update_trusted_vpn_vmids_cache,
)


def _two_host_json() -> str:
    return json.dumps(
        [
            {
                "id": "pve1",
                "name": "PVE-1",
                "host": "10.0.0.10:8006",
                "user": "root@pam",
                "token_id": "root@pam!Bot1",
                "token_secret": "secret_one_value",
                "verify_ssl": False,
                "is_local": True,
            },
            {
                "id": "pve2",
                "name": "PVE-2",
                "host": "10.0.0.20:8006",
                "user": "root@pam",
                "token_id": "root@pam!Bot2",
                "token_secret": "supersecret_pve2_token",
                "verify_ssl": False,
                "is_local": False,
                "ssh_host": "10.0.0.20",
                "ssh_port": 2222,
                "ssh_user": "root",
                "ssh_key": "/tmp/pve2_id_ed25519",
            },
        ]
    )


def test_multi_proxmox_config_ssh_port_and_redaction():
    from modules.deck_api.broadcaster import sanitize_text

    with settings.override(proxmox_hosts_json=_two_host_json()):
        proxmox_manager.sync_clients()
        hosts = settings.get_proxmox_hosts()
        assert len(hosts) == 2
        assert hosts[0]["id"] == "pve1" and hosts[0]["is_local"] is True
        assert hosts[1]["id"] == "pve2" and hosts[1]["is_local"] is False

        pve2 = settings.find_proxmox_host("pve2")
        assert pve2 is not None
        assert pve2["ssh_server"]["port"] == 2222
        assert "10.0.0.10" in settings.get_proxmox_host_ips()
        assert "10.0.0.20" in settings.get_proxmox_host_ips()

        ssh_cmd = get_ssh_base_cmd(pve2["ssh_server"])
        assert "-p" in ssh_cmd and "2222" in ssh_cmd
        assert ssh_cmd[-1] == "root@10.0.0.20"

        redacted = sanitize_text('config PROXMOX_HOSTS_JSON={"token_secret":"supersecret_pve2_token"}')
        assert "supersecret_pve2_token" not in redacted
        assert "[REDACTED_SECRET]" in redacted

    proxmox_manager.sync_clients()


@pytest.mark.asyncio
async def test_multi_proxmox_ui_and_deck_api_with_colliding_node_and_vmid():
    from modules.deck_api.routes import handle_get_nodes
    from modules.proxmox.handlers.nodes import process_node_select
    from modules.proxmox.handlers.vms import process_vm_select
    from modules.proxmox.keyboards import get_node_keyboard_async

    with settings.override(proxmox_hosts_json=_two_host_json()):
        proxmox_manager.sync_clients()
        try:
            c1 = proxmox_manager.get_client("pve1")
            c2 = proxmox_manager.get_client("pve2")
            assert c1 is not None and c2 is not None

            c1.get_nodes = MagicMock(return_value=[{"node": "pve", "status": "online"}])
            c2.get_nodes = MagicMock(return_value=[{"node": "pve", "status": "online"}])
            c1.get_vms = MagicMock(return_value=[{"vmid": 100, "name": "vpn-eu", "status": "running", "type": "lxc"}])
            c2.get_vms = MagicMock(return_value=[{"vmid": 100, "name": "vpn-us", "status": "running", "type": "lxc"}])
            c1.get_vm_status = MagicMock(return_value={"status": "running", "cpu": 0.1, "mem": 1024**3, "maxmem": 2 * 1024**3, "uptime": 60})
            c2.get_vm_status = MagicMock(return_value={"status": "running", "cpu": 0.25, "mem": 1024**3, "maxmem": 4 * 1024**3, "uptime": 120})

            kb = await get_node_keyboard_async()
            callbacks = [btn.callback_data for row in kb.inline_keyboard for btn in row]
            assert "node_pve1:pve" in callbacks
            assert "node_pve2:pve" in callbacks

            cb_node = MagicMock()
            cb_node.data = "node_pve2:pve"
            cb_node.message = AsyncMock()
            cb_node.answer = AsyncMock()
            await process_node_select(cb_node)
            node_kb = cb_node.message.edit_text.call_args.kwargs["reply_markup"]
            node_cbs = [btn.callback_data for row in node_kb.inline_keyboard for btn in row]
            assert "vm_pve2:pve_100_lxc" in node_cbs

            cb_vm = MagicMock()
            cb_vm.data = "vm_pve2:pve_100_lxc"
            cb_vm.message = AsyncMock()
            cb_vm.answer = AsyncMock()
            await process_vm_select(cb_vm)
            c2.get_vm_status.assert_called_once_with("pve", "100", is_lxc=True)
            c1.get_vm_status.assert_not_called()

            c1.proxmox = MagicMock()
            c2.proxmox = MagicMock()
            resp = await handle_get_nodes(MagicMock())
            payload = json.loads(resp.text)
            assert len(payload["nodes"]) == 2
            host_ids = {n["host_id"] for n in payload["nodes"]}
            assert host_ids == {"pve1", "pve2"}
        finally:
            proxmox_manager.sync_clients()


@pytest.mark.asyncio
async def test_spectre_discovery_and_logs_across_two_non_clustered_pve():
    manager = SpectreClientManager()

    with settings.override(proxmox_hosts_json=_two_host_json(), remote_monitor_enable=False):
        proxmox_manager.sync_clients()
        try:
            c1 = proxmox_manager.get_client("pve1")
            c2 = proxmox_manager.get_client("pve2")
            c1.get_nodes = MagicMock(return_value=[{"node": "pve"}])
            c2.get_nodes = MagicMock(return_value=[{"node": "pve"}])
            c1.get_vms = MagicMock(return_value=[{"type": "lxc", "status": "running", "vmid": 100, "name": "vpn-1"}])
            c2.get_vms = MagicMock(return_value=[{"type": "lxc", "status": "running", "vmid": 100, "name": "vpn-2"}])
            c1.get_lxc_ip = MagicMock(return_value="10.10.1.100")
            c2.get_lxc_ip = MagicMock(return_value="10.10.2.100")

            mock_local_proc = AsyncMock()
            mock_local_proc.returncode = 0
            mock_local_proc.communicate.return_value = (
                b"PANEL_PORT=2053\nAPI_TOKEN=tok_pve1\nPANEL_SECRET_PATH=ui1",
                b"",
            )

            async def fake_ssh(server, cmd):
                cmd_str = " ".join(cmd)
                if "cat " in cmd_str:
                    return True, "PANEL_PORT=2053\nAPI_TOKEN=tok_pve2\nPANEL_SECRET_PATH=ui2", ""
                if "tail -n" in cmd_str:
                    return True, "2026-12-15 INFO [2FA] login ok on pve2", ""
                return True, "", ""

            manager.configure(lxc_provider=proxmox_manager, ssh_runner=fake_ssh)
            with patch("asyncio.create_subprocess_exec", return_value=mock_local_proc), \
                 patch("core.spectre_client.manager.probe_panel_url", AsyncMock(side_effect=lambda ip, port: f"http://{ip}:{port}")):
                await manager.discover_panels()

            assert manager.panel_count() == 2
            p1 = manager.get_panel("lxc_100")
            p2 = manager.get_panel("pve_pve2_lxc_100")
            assert p1 is not None and p2 is not None
            assert p1.url == "http://10.10.1.100:2053"
            assert p2.url == "http://10.10.2.100:2053"

            assert manager.get_panel_by_vmid(100, host_id="pve1") is p1
            assert manager.get_panel_by_vmid(100, host_id="pve2") is p2

            lines = await manager._read_log_lines(p2, "/var/log/xray/access.log")
            assert any("pve2" in line for line in lines)
        finally:
            proxmox_manager.sync_clients()


@pytest.mark.asyncio
async def test_trusted_vpn_vmid_isolation_and_remote_traffic_ips_flow():
    from handlers.ban_center import process_ban_center_unban
    from handlers.ssh_alerts import _exec_target_sh
    from handlers.whitelist import cb_quick_block_ip
    from modules.proxmox.monitor.auth import handle_auth_log_line
    from modules.proxmox.monitor.firewall import ensure_vpn_container_rules_async
    from modules.proxmox.monitor.traffic.parser import classify_connection
    from modules.proxmox.monitor.traffic.watcher import handle_traffic_log_line

    await remove_trusted_vpn_vmid(100, host_id="local")
    await remove_trusted_vpn_vmid(100, host_id="pve1")
    await remove_trusted_vpn_vmid(100, host_id="pve2")
    await update_trusted_vpn_vmids_cache()

    with settings.override(proxmox_hosts_json=_two_host_json()):
        proxmox_manager.sync_clients()
        ssh_calls = []

        async def fake_run_remote_ssh(server, cmd_args, timeout=30.0):
            cmd_str = " ".join(cmd_args) if isinstance(cmd_args, (list, tuple)) else str(cmd_args)
            ssh_calls.append((server["ip"], cmd_str))
            if "pct status 100" in cmd_str:
                return True, "status: running", ""
            if "nf_conntrack" in cmd_str:
                return True, "", ""
            if "iptables" in cmd_str:
                return True, "", ""
            return True, "ok", ""

        try:
            await add_trusted_vpn_vmid(100, host_id="pve2")
            await update_trusted_vpn_vmids_cache()

            assert is_vpn_vmid(100, host_id="pve2") is True
            assert is_vpn_vmid(100, host_id="pve1") is False

            ev_p2p = {
                "vmid": 100,
                "direction": "OUT",
                "proto": "TCP",
                "src": "10.10.2.100",
                "dst": "198.51.100.77",
                "spt": 51234,
                "dpt": 52777,
            }
            risk_pve2, _, _ = classify_connection(ev_p2p, host_id="pve2")
            risk_pve1, _, _ = classify_connection(ev_p2p, host_id="pve1")
            assert risk_pve2 == "INFO"
            assert risk_pve1 == "WARNING"

            with patch("core.remote_ssh.run_remote_ssh_cmd", side_effect=fake_run_remote_ssh):
                ok_fw = await ensure_vpn_container_rules_async("pve2", target_vmid=100, remove=False)
                assert ok_fw is True
                assert any(ip == "10.0.0.20" and "LXC_VPN_LOCAL_OUT:" in cmd for ip, cmd in ssh_calls)

            # Remote PVE2 alert + callback buttons isolation
            lxc_name_cache[("pve2", 100)] = "[PVE-2] vpn-us"
            lxc_traffic_history.clear()
            lxc_alert_throttle.clear()
            line = (
                "Dec 15 18:00:00 pve2 kernel: [999.1] LXC_CONN_OUT: "
                "IN=veth100i0 OUT= SRC=10.10.2.100 DST=198.51.100.88 LEN=60 "
                "PROTO=TCP SPT=51234 DPT=443"
            )
            with patch("modules.proxmox.monitor.traffic.parser.classify_connection", return_value=("WARNING", "Suspicious", "Test")), \
                 patch("modules.proxmox.monitor.traffic.watcher.classify_connection", return_value=("WARNING", "Suspicious", "Test")), \
                 patch("modules.proxmox.monitor.traffic.watcher.send_alert_to_admins", AsyncMock()) as mock_alert, \
                 patch("core.remote_ssh.run_remote_ssh_cmd", side_effect=fake_run_remote_ssh):
                await handle_traffic_log_line(line, host_id="pve2")

            mock_alert.assert_called_once()
            kb = mock_alert.call_args.kwargs["reply_markup"]
            cb_data = [btn.callback_data for row in kb.inline_keyboard for btn in row]
            assert "qwl:lxc@pve2@100:ip:198.51.100.88" in cb_data
            assert "qblock:pve@pve2:198.51.100.88" in cb_data
            assert "untrust_lxc:pve2@100" in cb_data
            assert len(lxc_traffic_history[("pve2", 100)]) == 1
            assert len(lxc_traffic_history[100]) == 0

            # Quick block & ban center unban on remote pve2
            cb_block = MagicMock()
            cb_block.data = "qblock:pve@pve2:203.0.113.77"
            cb_block.answer = AsyncMock()
            cb_block.message = AsyncMock()
            cb_block.message.html_text = "alert"
            with patch("core.remote_ssh.run_remote_ssh_cmd", side_effect=fake_run_remote_ssh):
                await cb_quick_block_ip(cb_block)

            rows = await execute_read_all(
                "SELECT * FROM temp_bans WHERE server_ip = ? AND dst_ip = ?",
                ("pve@pve2", "203.0.113.77"),
            )
            assert len(rows) == 1
            assert "PVE-2" in get_target_label("pve@pve2") or "pve2" in get_target_label("pve@pve2")

            cb_unban = MagicMock()
            cb_unban.data = "ban_center_unban:pve@pve2:203.0.113.77"
            cb_unban.answer = AsyncMock()
            cb_unban.message = AsyncMock()
            cb_unban.message.chat = MagicMock(id=1)
            cb_unban.message.message_id = 1
            with patch("core.remote_ssh.run_remote_ssh_cmd", side_effect=fake_run_remote_ssh), \
                 patch("handlers.ban_center.edit_rich_message", AsyncMock()):
                await process_ban_center_unban(cb_unban)

            rows_after = await execute_read_all(
                "SELECT * FROM temp_bans WHERE server_ip = ? AND dst_ip = ?",
                ("pve@pve2", "203.0.113.77"),
            )
            assert len(rows_after) == 0

            # Remote PVE2 SSH auth alert & _exec_target_sh on lxc@pve2@100
            lxc_auth_history.clear()
            auth_line = "Dec 15 18:01:00 vpn sshd[4321]: Accepted publickey for root from 203.0.113.5 port 55555 ssh2: ED25519 SHA256:testfp123"
            with patch("modules.proxmox.monitor.auth.send_alert_to_admins", AsyncMock()) as mock_auth_alert:
                await handle_auth_log_line(auth_line, 100, host_id="pve2", host_label="PVE-2")
            mock_auth_alert.assert_called_once()
            auth_kb = mock_auth_alert.call_args.kwargs["reply_markup"]
            auth_cbs = [btn.callback_data for row in auth_kb.inline_keyboard for btn in row]
            assert "termssh:lxc@pve2@100:4321" in auth_cbs
            assert "bankey:lxc@pve2@100:4321" in auth_cbs

            ssh_calls.clear()
            with patch("core.remote_ssh.run_remote_ssh_cmd", side_effect=fake_run_remote_ssh):
                ok_sh, _, _, _ = await _exec_target_sh("lxc@pve2@100", "kill -TERM 4321")
            assert ok_sh is True
            assert any(ip == "10.0.0.20" and "pct exec 100" in cmd for ip, cmd in ssh_calls)
        finally:
            await execute_write("DELETE FROM temp_bans WHERE server_ip = ? AND dst_ip = ?", ("pve@pve2", "203.0.113.77"))
            await remove_trusted_vpn_vmid(100, host_id="pve2")
            await update_trusted_vpn_vmids_cache()
            lxc_name_cache.pop(("pve2", 100), None)
            lxc_traffic_history.clear()
            lxc_auth_history.clear()
            lxc_alert_throttle.clear()
            proxmox_manager.sync_clients()


@pytest.mark.asyncio
async def test_ansible_inventory_and_router_helpers_multi_pve():
    from modules.ansible.inventory import generate_ansible_hosts_ini
    from modules.router.monitor.helpers import check_is_bot_or_admin

    with settings.override(
        proxmox_hosts_json=_two_host_json(),
        router_ssh_host="192.168.1.1",
        router_ssh_port=22,
    ):
        proxmox_manager.sync_clients()
        try:
            c1 = proxmox_manager.get_client("pve1")
            c2 = proxmox_manager.get_client("pve2")
            c1.proxmox = MagicMock()
            c2.proxmox = MagicMock()
            c1.get_all_lxcs = MagicMock(return_value=[{"vmid": 100, "name": "vpn", "node": "pve", "status": "running", "type": "lxc"}])
            c2.get_all_lxcs = MagicMock(return_value=[{"vmid": 100, "name": "vpn", "node": "pve", "status": "running", "type": "lxc"}])
            c1.get_lxc_ip = MagicMock(return_value="10.10.1.100")
            c2.get_lxc_ip = MagicMock(return_value="10.10.2.100")

            with tempfile.TemporaryDirectory() as tmpdir:
                ok = generate_ansible_hosts_ini(tmpdir)
                assert ok is True
                with open(os.path.join(tmpdir, "hosts.ini"), "r", encoding="utf-8") as f:
                    inv = f.read()
                assert "10.0.0.10" in inv and "10.0.0.20" in inv
                assert "10.10.1.100" in inv and "10.10.2.100" in inv

            with patch("core.sys_utils.get_bot_public_ip", AsyncMock(return_value=None)), \
                 patch("modules.router.monitor.helpers.get_host_local_ips", return_value=set()):
                assert await check_is_bot_or_admin("10.0.0.20", 0, dst_host="192.168.1.1", dst_port=22) is True
                assert await check_is_bot_or_admin("198.51.100.99", 0, dst_host="192.168.1.1", dst_port=22) is False
        finally:
            proxmox_manager.sync_clients()


@pytest.mark.asyncio
async def test_whitelist_callbacks_and_outbox_isolation_multi_pve():
    from core.outbox import ResilientOutbox
    from handlers.whitelist import (
        cb_trust_lxc_menu,
        cb_untrust_lxc,
        cb_whitelist_trusted_vmids,
        get_node_label,
    )

    await remove_trusted_vpn_vmid(100, host_id="pve2")
    await update_trusted_vpn_vmids_cache()

    with settings.override(proxmox_hosts_json=_two_host_json()):
        proxmox_manager.sync_clients()
        try:
            assert "PVE-2" in get_node_label("pve@pve2")
            assert "LXC 100" in get_node_label("lxc@pve2@100")

            cb_trust = MagicMock()
            cb_trust.data = "trust_lxc_menu:pve2@100"
            cb_trust.answer = AsyncMock()
            cb_trust.message = AsyncMock()
            with patch("modules.proxmox.monitor.firewall.ensure_vpn_container_rules_async", AsyncMock(return_value=True)), \
                 patch("core.outbox.outbox.drop_alerts_for_vmid", return_value=0):
                await cb_trust_lxc_menu(cb_trust)

            assert is_vpn_vmid(100, host_id="pve2") is True
            assert is_vpn_vmid(100, host_id="pve1") is False

            cb_list = MagicMock()
            cb_list.answer = AsyncMock()
            cb_list.message = AsyncMock()
            await cb_whitelist_trusted_vmids(cb_list)
            list_kb = cb_list.message.edit_text.call_args.kwargs["reply_markup"]
            list_cbs = [btn.callback_data for row in list_kb.inline_keyboard for btn in row]
            assert "untrust_lxc:pve2@100" in list_cbs

            cb_untrust = MagicMock()
            cb_untrust.data = "untrust_lxc:pve2@100"
            cb_untrust.answer = AsyncMock()
            cb_untrust.message = AsyncMock()
            cb_untrust.message.text = "plain alert"
            cb_untrust.message.html_text = "plain alert"
            with patch("modules.proxmox.monitor.firewall.ensure_vpn_container_rules_async", AsyncMock(return_value=True)):
                await cb_untrust_lxc(cb_untrust)
            assert is_vpn_vmid(100, host_id="pve2") is False

            # Outbox scoping: dropping pve2 LXC 100 keeps local/pve1 LXC 100 queued
            ob = ResilientOutbox.__new__(ResilientOutbox)
            ob._queue = [
                {"text": "Alert LXC 100", "kwargs": {"reply_markup": "qwl:lxc_100:ip:1.1.1.1"}},
                {"text": "Alert [PVE-2] LXC 100", "kwargs": {"reply_markup": "qwl:lxc@pve2@100:ip:1.1.1.2"}},
            ]
            ob.save_to_disk = MagicMock()
            dropped = ob.drop_alerts_for_vmid(100, host_id="pve2")
            assert dropped == 1
            assert len(ob._queue) == 1
            assert "lxc_100" in str(ob._queue[0])
        finally:
            await remove_trusted_vpn_vmid(100, host_id="pve2")
            await update_trusted_vpn_vmids_cache()
            proxmox_manager.sync_clients()


def test_local_bot_traffic_exempts_remote_pve_and_vps(monkeypatch):
    from modules.proxmox.monitor.traffic import watcher as traffic_watcher

    async def run():
        traffic_watcher._DNS_CACHE.clear()
        hosts_json = json.dumps(
            [
                {
                    "id": "pve1",
                    "name": "PVE-1",
                    "host": "10.0.0.10:8006",
                    "user": "root@pam",
                    "token_id": "root@pam!Bot1",
                    "token_secret": "sec1",
                    "verify_ssl": False,
                    "is_local": True,
                },
                {
                    "id": "pve2",
                    "name": "PVE-2",
                    "host": "pve2.proxmox.home:8006",
                    "user": "root@pam",
                    "token_id": "root@pam!Bot2",
                    "token_secret": "sec2",
                    "verify_ssl": False,
                    "is_local": False,
                    "ssh_host": "pve2.proxmox.home",
                    "ssh_port": 2222,
                    "ssh_user": "root",
                    "ssh_key": "/tmp/pve2_id",
                },
            ]
        )
        with settings.override(
            proxmox_hosts_json=hosts_json,
            remote_monitor_enable=True,
            remote_server_ip="203.0.113.50",
        ):
            proxmox_manager.sync_clients()
            monkeypatch.setattr(
                traffic_watcher,
                "_resolve_host_ips_cached",
                lambda h: {"192.168.1.4"} if "pve2.proxmox.home" in str(h) else {str(h)},
            )
            local_client = proxmox_manager.get_client("pve1")

            assert await traffic_watcher._is_local_bot_traffic(
                local_client, "pve1", 0, "OUT", "10.0.0.10", "192.168.1.4", 45123, 2222
            ) is True
            assert await traffic_watcher._is_local_bot_traffic(
                local_client, "pve1", 0, "OUT", "10.0.0.10", "203.0.113.50", 45124, 22
            ) is True
            assert await traffic_watcher._is_local_bot_traffic(
                local_client, "pve1", 0, "OUT", "10.0.0.10", "198.51.100.99", 45125, 22
            ) is False
            assert await traffic_watcher._is_local_bot_traffic(
                local_client, "pve1", 104, "OUT", "10.0.0.104", "203.0.113.50", 45126, 22
            ) is False

    try:
        asyncio.run(run())
    finally:
        proxmox_manager.sync_clients()


def test_remote_ssh_permission_denied_sets_cooldown_no_immediate_retry(monkeypatch):
    import asyncssh
    from core import remote_ssh

    async def run():
        remote_ssh._ssh_connections.clear()
        remote_ssh._auth_cooldown_until.clear()
        connect_calls = []

        async def fake_connect(ip, **kwargs):
            connect_calls.append(ip)
            raise asyncssh.PermissionDenied("Permission denied for user root")

        monkeypatch.setattr(remote_ssh.asyncssh, "connect", fake_connect)
        server = {"ip": "203.0.113.77", "port": 22, "user": "root", "key": "config/id_rsa_remote"}

        ok1, _, err1 = await remote_ssh.run_remote_ssh_cmd(server, "echo test")
        assert ok1 is False
        assert "Permission denied" in err1
        assert len(connect_calls) == 1

        # Second call immediately hits cooldown without spamming TCP port 22
        ok2, _, err2 = await remote_ssh.run_remote_ssh_cmd(server, "echo test")
        assert ok2 is False
        assert "cooldown" in err2.lower()
        assert len(connect_calls) == 1

    try:
        asyncio.run(run())
    finally:
        remote_ssh._ssh_connections.clear()
        remote_ssh._auth_cooldown_until.clear()


def test_proxmox_client_records_outgoing_api_port():
    import http.server
    import threading
    from core.runtime_state import is_recent_bot_port, recent_bot_ports
    from modules.proxmox.api import ProxmoxClient

    recent_bot_ports.clear()
    seen_ports = []

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen_ports.append(int(self.client_address[1]))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, format, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        client = ProxmoxClient(
            {
                "id": "pve-test",
                "name": "PVE-Test",
                "host": f"127.0.0.1:{port}",
                "user": "root@pam",
                "token_id": "root@pam!bot",
                "token_secret": "sec",
                "verify_ssl": False,
                "is_local": False,
            }
        )
        assert client.proxmox is not None
        session = client.proxmox._store["session"]
        resp = session.get(f"http://127.0.0.1:{port}/api2/json/nodes", timeout=3)
        assert resp.status_code == 200
        assert len(seen_ports) == 1
        assert is_recent_bot_port(seen_ports[0]) is True
    finally:
        server.shutdown()
        server.server_close()
        recent_bot_ports.clear()


def test_remote_pve_inbound_bot_traffic_suppressed_and_unauthorized_alerts(monkeypatch):
    from unittest.mock import AsyncMock, patch
    from core.config import settings
    from core.runtime_state import recent_bot_ports, record_bot_port
    from modules.proxmox.api import proxmox_manager
    from modules.proxmox.monitor.state import lxc_traffic_history
    from modules.proxmox.monitor.traffic import watcher as traffic_watcher

    async def run():
        hosts_json = json.dumps(
            [
                {
                    "id": "pve-main",
                    "name": "PVE-Main",
                    "host": "10.0.0.10:8006",
                    "user": "root@pam",
                    "token_id": "root@pam!Bot1",
                    "token_secret": "sec1",
                    "verify_ssl": False,
                    "is_local": True,
                },
                {
                    "id": "pve-router",
                    "name": "PVE-Router",
                    "host": "router.proxmox.home:8006",
                    "user": "root@pam",
                    "token_id": "root@pam!Bot2",
                    "token_secret": "sec2",
                    "verify_ssl": False,
                    "is_local": False,
                    "ssh_host": "router.proxmox.home",
                    "ssh_port": 22,
                    "ssh_user": "bot",
                    "ssh_key": "/tmp/pve_router_id",
                },
            ]
        )
        with settings.override(proxmox_hosts_json=hosts_json, proxmox_host="10.0.0.10:8006", trusted_admin_ips=[]):
            proxmox_manager.sync_clients()
            monkeypatch.setattr(
                traffic_watcher,
                "_resolve_host_ips_cached",
                lambda h: {"192.168.1.4"} if "router.proxmox.home" in str(h) else {str(h).split(":")[0]},
            )
            monkeypatch.setattr("core.sys_utils.get_local_machine_ips", lambda: {"127.0.0.1", "10.0.0.10"})

            remote_client = proxmox_manager.get_client("pve-router")
            recent_bot_ports.clear()
            record_bot_port(44204)
            lxc_traffic_history.clear()

            # 1) Собственное обращение бота с PVE-Main (10.0.0.10:44204) на PVE-Router (192.168.1.4:8006)
            assert await traffic_watcher._is_local_bot_traffic(
                remote_client, "pve-router", 0, "IN", "10.0.0.10", "192.168.1.4", 44204, 8006
            ) is True

            # 2) Незарегистрированный порт с того же хоста (посторонний процесс) НЕ подавляется
            with patch("core.sys_utils.is_local_bot_process", AsyncMock(return_value=False)):
                assert await traffic_watcher._is_local_bot_traffic(
                    remote_client, "pve-router", 0, "IN", "10.0.0.10", "192.168.1.4", 55555, 8006
                ) is False

            # 3) Сторонний IP (например Grafana LXC 192.168.1.63) никогда не засчитывается за бота
            assert await traffic_watcher._is_local_bot_traffic(
                remote_client, "pve-router", 0, "IN", "192.168.1.63", "192.168.1.4", 44204, 8006
            ) is False

            # 4) End-to-end обработка лога HOST_CONN с PVE-Router
            bot_log = (
                "Dec 26 00:02:12 pve-router kernel: HOST_CONN: "
                "IN=vmbr0 OUT= SRC=10.0.0.10 DST=192.168.1.4 LEN=60 PROTO=TCP SPT=44204 DPT=8006"
            )
            alien_log = (
                "Dec 26 00:02:13 pve-router kernel: HOST_CONN: "
                "IN=vmbr0 OUT= SRC=10.0.0.10 DST=192.168.1.4 LEN=60 PROTO=TCP SPT=55555 DPT=8006"
            )
            s_key = proxmox_manager.state_key("pve-router", 0)
            lxc_traffic_history[s_key].clear()
            with patch("core.sys_utils.is_local_bot_process", AsyncMock(return_value=False)), \
                 patch("modules.proxmox.monitor.traffic.watcher.send_alert_to_admins", AsyncMock()) as mock_alert, \
                 patch("core.db.is_whitelisted", AsyncMock(return_value=False)):
                await traffic_watcher.handle_traffic_log_line(bot_log, host_id="pve-router")
                mock_alert.assert_not_awaited()
                assert len(lxc_traffic_history[s_key]) == 1
                assert lxc_traffic_history[s_key][0]["risk_level"] == "INFO"

                await traffic_watcher.handle_traffic_log_line(alien_log, host_id="pve-router")
                mock_alert.assert_awaited_once()
                assert len(lxc_traffic_history[s_key]) == 2
                assert lxc_traffic_history[s_key][1]["risk_level"] == "WARNING"

    try:
        asyncio.run(run())
    finally:
        recent_bot_ports.clear()
        proxmox_manager.sync_clients()

