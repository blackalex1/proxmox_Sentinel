import asyncio
import builtins
import io
import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


def _write_sample_hosts_ini(tmp_path):
    hosts_ini = tmp_path / "hosts.ini"
    hosts_ini.write_text(
        "# Inventory\n"
        "proxmox ansible_host=127.0.0.1\n"
        "nextcloud ansible_host=192.168.1.63\n"
        "grafana ansible_host=192.168.1.60\n"
        "vps_edge ansible_host=198.51.100.20\n\n"
        "[services]\n"
        "nextcloud\n"
        "grafana\n\n"
        "[all:vars]\n"
        "ansible_user=ansible\n"
        f"ansible_ssh_private_key_file={(tmp_path / 'id_ed25519_ansible').as_posix()}\n",
        encoding="utf-8",
    )
    return hosts_ini


def test_resolve_ansible_target_ips_expands_groups_lists_and_all(tmp_path):
    from modules.ansible.handlers.setup_common import resolve_ansible_target_ips, resolve_lxc_ansible_ip

    _write_sample_hosts_ini(tmp_path)
    pdir = str(tmp_path)

    assert resolve_ansible_target_ips("services", pdir) == {"192.168.1.63", "192.168.1.60"}
    assert resolve_ansible_target_ips("nextcloud,grafana", pdir) == {"192.168.1.63", "192.168.1.60"}
    assert resolve_ansible_target_ips("nextcloud:vps_edge", pdir) == {"192.168.1.63", "198.51.100.20"}
    assert resolve_ansible_target_ips("all", pdir) == {"127.0.0.1", "192.168.1.63", "192.168.1.60", "198.51.100.20"}
    assert resolve_ansible_target_ips(None, pdir) == {"127.0.0.1", "192.168.1.63", "192.168.1.60", "198.51.100.20"}
    assert resolve_lxc_ansible_ip(pdir, "[PVE-Main] Nextcloud") == "192.168.1.63"


def test_ansible_runtime_refcount_grace_window_and_token():
    from core import runtime_state

    runtime_state.clear_ansible_runtime_state()
    try:
        runtime_state.begin_ansible_run(["192.168.1.63", "192.168.1.60"])
        runtime_state.begin_ansible_run(["192.168.1.63"])

        assert runtime_state.is_ansible_target_active("192.168.1.63") is True
        assert runtime_state.is_ansible_target_active("192.168.1.60") is True
        assert runtime_state.has_active_or_recent_ansible_run() is True

        # Finishing first run keeps 192.168.1.63 actively running because second run holds refcount
        runtime_state.end_ansible_run(["192.168.1.63"], grace_sec=30.0)
        assert "192.168.1.63" in runtime_state.active_ansible_targets
        assert runtime_state.is_ansible_target_active("192.168.1.63") is True

        # Finishing remaining targets keeps grace window active for delayed logs
        runtime_state.end_ansible_run(["192.168.1.63", "192.168.1.60"], grace_sec=30.0)
        assert "192.168.1.63" not in runtime_state.active_ansible_targets
        assert runtime_state.is_ansible_target_active("192.168.1.63") is True
        assert runtime_state.has_active_or_recent_ansible_run() is True

        env = runtime_state.get_bot_subprocess_env({"PATH": "/usr/bin"})
        assert env[runtime_state._BOT_CHILD_ENV_VAR] == runtime_state._BOT_CHILD_TOKEN
    finally:
        runtime_state.clear_ansible_runtime_state()


@pytest.mark.asyncio
async def test_killer_protects_multihop_ansible_descendants_and_tokenized_ssh():
    from core import runtime_state
    from core.config import settings
    from modules.proxmox.monitor.traffic.killer import get_and_kill_local_or_lxc_process

    my_pid = os.getpid()
    proc_files = {
        "/proc/88003/status": f"Name:\tssh\nPPid:\t88002\n",
        "/proc/88002/status": f"Name:\tpython3\nPPid:\t88001\n",
        "/proc/88001/status": f"Name:\tansible-playboo\nPPid:\t{my_pid}\n",
        "/proc/88004/status": "Name:\tssh\nPPid:\t1\n",
        "/proc/88004/environ": f"PATH=/usr/bin\x00{runtime_state._BOT_CHILD_ENV_VAR}={runtime_state._BOT_CHILD_TOKEN}\x00".encode(),
        "/proc/88005/status": "Name:\tssh\nPPid:\t1\n",
        "/proc/88005/environ": b"PATH=/usr/bin\x00OTHER=1\x00",
    }
    real_open = builtins.open

    def fake_open(path, mode="r", *args, **kwargs):
        p = str(path).replace("\\", "/")
        if p in proc_files:
            data = proc_files[p]
            return io.BytesIO(data) if "b" in mode else io.StringIO(data)
        return real_open(path, mode, *args, **kwargs)

    with settings.override(ips_process_whitelist=[]):
        # 1. 3-hop child: bot -> ansible-playbook (88001) -> worker (88002) -> ssh (88003)
        mock_proc_tree = AsyncMock()
        mock_proc_tree.communicate.return_value = (
            b'tcp ESTAB 0 0 192.168.1.5:47412 192.168.1.63:22 users:(("ssh",pid=88003,fd=4))',
            b"",
        )
        with patch("asyncio.create_subprocess_exec", return_value=mock_proc_tree) as mock_exec, \
             patch("os.path.exists", side_effect=lambda p: str(p).replace("\\", "/") in proc_files or os.path.lexists(p)), \
             patch("builtins.open", side_effect=fake_open):
            proc_name, pid = await get_and_kill_local_or_lxc_process(vmid=0, spt=47412)
            assert proc_name == "ssh"
            assert pid == "WHITELISTED"
            assert all(call[0][0] != "kill" for call in mock_exec.call_args_list)

        # 2. ControlPersist daemonized ssh (PPid=1) carrying bot subprocess token
        mock_proc_tok = AsyncMock()
        mock_proc_tok.communicate.return_value = (
            b'tcp ESTAB 0 0 192.168.1.5:39210 192.168.1.60:22 users:(("ssh",pid=88004,fd=5))',
            b"",
        )
        with patch("asyncio.create_subprocess_exec", return_value=mock_proc_tok) as mock_exec, \
             patch("os.path.exists", side_effect=lambda p: str(p).replace("\\", "/") in proc_files or os.path.lexists(p)), \
             patch("builtins.open", side_effect=fake_open):
            proc_name, pid = await get_and_kill_local_or_lxc_process(vmid=0, spt=39210)
            assert proc_name == "ssh"
            assert pid == "WHITELISTED"
            assert all(call[0][0] != "kill" for call in mock_exec.call_args_list)

        # 3. Unrelated rogue ssh with PPid=1 and no token is still killed
        mock_proc_rogue = AsyncMock()
        mock_proc_rogue.communicate.return_value = (
            b'tcp ESTAB 0 0 192.168.1.5:55555 198.51.100.77:22 users:(("ssh",pid=88005,fd=6))',
            b"",
        )
        with patch("asyncio.create_subprocess_exec", return_value=mock_proc_rogue) as mock_exec, \
             patch("os.path.exists", side_effect=lambda p: str(p).replace("\\", "/") in proc_files or os.path.lexists(p)), \
             patch("builtins.open", side_effect=fake_open):
            proc_name, pid = await get_and_kill_local_or_lxc_process(vmid=0, spt=55555)
            assert proc_name == "ssh"
            assert pid == "88005"
            mock_exec.assert_any_call("kill", "-9", "88005", stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)


@pytest.mark.asyncio
async def test_is_local_bot_process_deep_ancestry_via_ss_fallback():
    from core import sys_utils
    from core.config import settings
    from core.runtime_state import recent_bot_ports

    recent_bot_ports.clear()
    my_pid = os.getpid()
    # 7-hop ancestry (> old 5-hop limit)
    proc_files = {
        "/proc/77007/status": "Name:\tssh\nPPid:\t77006\n",
        "/proc/77006/status": "Name:\tsh\nPPid:\t77005\n",
        "/proc/77005/status": "Name:\tpython3\nPPid:\t77004\n",
        "/proc/77004/status": "Name:\tpython3\nPPid:\t77003\n",
        "/proc/77003/status": "Name:\tpython3\nPPid:\t77002\n",
        "/proc/77002/status": "Name:\tansible-playboo\nPPid:\t77001\n",
        "/proc/77001/status": f"Name:\tbash\nPPid:\t{my_pid}\n",
    }
    real_open = builtins.open

    def fake_open(path, mode="r", *args, **kwargs):
        p = str(path).replace("\\", "/")
        if p in proc_files:
            return io.StringIO(proc_files[p])
        return real_open(path, mode, *args, **kwargs)

    mock_ss = AsyncMock()
    mock_ss.communicate.return_value = (
        b'tcp ESTAB 0 0 192.168.1.5:48888 192.168.1.63:22 users:(("ssh",pid=77007,fd=3))',
        b"",
    )

    with settings.override(ips_process_whitelist=[]), \
         patch("core.sys_utils.platform.system", return_value="Linux"), \
         patch("core.sentinel_core_bridge.find_local_bot_socket_ports", return_value=[]), \
         patch("asyncio.create_subprocess_exec", return_value=mock_ss), \
         patch("os.path.exists", side_effect=lambda p: str(p).replace("\\", "/") in proc_files or os.path.lexists(p)), \
         patch("builtins.open", side_effect=fake_open):
        assert await sys_utils.is_local_bot_process(48888, "192.168.1.63") is True


@pytest.mark.asyncio
async def test_watcher_allows_ansible_controller_ssh_traffic_and_blocks_reverse(tmp_path):
    from core import runtime_state
    from core.config import settings
    from modules.proxmox.api import proxmox_manager
    from modules.proxmox.monitor.state import lxc_alert_throttle, lxc_traffic_history, recent_bot_ports
    from modules.proxmox.monitor.traffic import watcher

    _write_sample_hosts_ini(tmp_path)
    runtime_state.clear_ansible_runtime_state()
    recent_bot_ports.clear()
    lxc_alert_throttle.clear()
    lxc_traffic_history.clear()

    sent = []

    async def fake_send(msg, parse_mode=None, reply_markup=None):
        sent.append(msg)

    host_out_line = (
        "Dec 26 16:48:21 proxmox kernel: HOST_CONN_OUT: "
        "IN= OUT=vmbr0 SRC=192.168.1.5 DST=192.168.1.63 LEN=60 TOS=0x00 PREC=0x00 TTL=64 ID=1 DF PROTO=TCP SPT=47412 DPT=22"
    )
    lxc_in_line = (
        "Dec 26 16:48:18 proxmox kernel: LXC_CONN: "
        "IN=veth103i0 OUT= SRC=192.168.1.5 DST=192.168.1.63 LEN=60 TOS=0x00 PREC=0x00 TTL=64 ID=2 DF PROTO=TCP SPT=47412 DPT=22"
    )
    lxc_reverse_line = (
        "Dec 26 16:48:30 proxmox kernel: LXC_CONN_OUT: "
        "IN= OUT=veth103i0 SRC=192.168.1.63 DST=192.168.1.5 LEN=60 TOS=0x00 PREC=0x00 TTL=64 ID=3 DF PROTO=TCP SPT=51234 DPT=22"
    )

    with settings.override(
        proxmox_host="127.0.0.1:8006",
        proxmox_hosts_json="",
        ansible_playbooks_dir=str(tmp_path),
        trusted_admin_ips="",
    ):
        proxmox_manager.sync_clients()
        killer_mock = AsyncMock(return_value=("ssh", "9999"))
        with patch.object(watcher, "send_alert_to_admins", fake_send), \
             patch.object(watcher, "get_and_kill_local_or_lxc_process", killer_mock), \
             patch("core.db.is_whitelisted", AsyncMock(return_value=False)), \
             patch("core.db.log_ips_incident", AsyncMock()), \
             patch("core.sys_utils.is_local_bot_process", AsyncMock(return_value=False)), \
             patch("core.sys_utils.get_local_machine_ips", return_value={"127.0.0.1", "192.168.1.5"}), \
             patch("modules.proxmox.monitor.utils.get_geoip_info", AsyncMock(return_value="LAN")):
            # 1. Even with is_local_bot_process=False and inactive window, controller LAN IP -> inventory LXC port 22 is ignored & never killed
            await watcher.handle_traffic_log_line(host_out_line, host_id="local")
            await watcher.handle_traffic_log_line(lxc_in_line, host_id="local")
            assert sent == []
            killer_mock.assert_not_awaited()

            # 2. During active Ansible run, traffic is classified immediately as INFO bot traffic
            runtime_state.begin_ansible_run(["192.168.1.63"])
            lxc_traffic_history[proxmox_manager.state_key("local", 0)].clear()
            await watcher.handle_traffic_log_line(host_out_line, host_id="local")
            assert sent == []
            assert lxc_traffic_history[proxmox_manager.state_key("local", 0)][0]["risk_level"] == "INFO"

            # 3. Reverse connection (compromised LXC attacking PVE port 22) is NOT silently bypassed
            runtime_state.end_ansible_run(["192.168.1.63"], grace_sec=0.0)
            await watcher.handle_traffic_log_line(lxc_reverse_line, host_id="local")
            assert len(sent) == 1
            killer_mock.assert_awaited_once()
        runtime_state.clear_ansible_runtime_state()
        proxmox_manager.sync_clients()


@pytest.mark.asyncio
async def test_auth_suppresses_ansible_lxc_login_and_pid_close_but_alerts_intruders(tmp_path):
    import asyncssh
    from core import remote_ssh, runtime_state, sentinel_core_bridge
    from core.config import settings
    from modules.proxmox.api import proxmox_manager
    from modules.proxmox.monitor import auth as pve_auth
    from modules.proxmox.monitor.state import lxc_auth_history, lxc_name_cache, recent_bot_ports

    _write_sample_hosts_ini(tmp_path)
    key_path = tmp_path / "id_ed25519_ansible"
    key = asyncssh.generate_private_key("ssh-ed25519")
    key.write_private_key(str(key_path))
    key.write_public_key(f"{key_path}.pub")
    ansible_fp = key.get_fingerprint("sha256")

    pve_auth._suppressed_bot_ssh_sessions.clear()
    pve_auth._alerted_ssh_sessions.clear()
    pve_auth.recent_closed_events.clear()
    recent_bot_ports.clear()
    remote_ssh._KEY_FP_CACHE.clear()
    runtime_state.clear_ansible_runtime_state()
    sentinel_core_bridge.reset_auth_scope("local:103")

    with settings.override(
        proxmox_host="127.0.0.1:8006",
        proxmox_hosts_json="",
        ansible_playbooks_dir=str(tmp_path),
        trusted_admin_ips="",
    ):
        proxmox_manager.sync_clients()
        s_key = proxmox_manager.state_key("local", 103)
        lxc_name_cache[s_key] = "Nextcloud"
        lxc_auth_history[s_key].clear()

        alerts = []

        async def fake_alert(msg, parse_mode=None, reply_markup=None):
            alerts.append(msg)

        try:
            # Exact syslog lines observed in bug report (ECDSA runtime key during active Ansible run + pam_unix close without IP)
            active_login_ecdsa = (
                "Dec 26 16:48:17 Nextcloud sshd-session[64811]: "
                "Accepted publickey for ansible from 192.168.1.5 port 47412 ssh2: "
                "ECDSA SHA256:qLLRzjH+moUey/ZrHYO8f6e/qlOoDK2NebGu9u9GlcI"
            )
            active_close_pam = (
                "Dec 26 16:48:23 Nextcloud sshd-session[64811]: "
                "pam_unix(sshd:session): session closed for user ansible"
            )
            pre_tailer_close_pam = (
                "Dec 26 16:48:17 Nextcloud sshd-session[64523]: "
                "pam_unix(sshd:session): session closed for user ansible"
            )
            key_verified_login = (
                f"Dec 26 16:50:01 Nextcloud sshd-session[65001]: "
                f"Accepted publickey for ansible from 192.168.1.5 port 47500 ssh2: ED25519 {ansible_fp}"
            )
            key_verified_close_pam = (
                "Dec 26 16:50:05 Nextcloud sshd-session[65001]: "
                "pam_unix(sshd:session): session closed for user ansible"
            )
            ext_intruder_login = (
                f"Dec 26 16:51:01 Nextcloud sshd-session[66001]: "
                f"Accepted publickey for ansible from 203.0.113.99 port 55555 ssh2: ED25519 {ansible_fp}"
            )
            ext_intruder_close = (
                "Dec 26 16:51:05 Nextcloud sshd-session[66001]: "
                "pam_unix(sshd:session): session closed for user ansible"
            )
            bad_local_login = (
                "Dec 26 16:52:01 Nextcloud sshd-session[67001]: "
                "Accepted publickey for ansible from 192.168.1.5 port 55556 ssh2: ECDSA SHA256:WrongIntruderKey999"
            )
            bad_local_close = (
                "Dec 26 16:52:05 Nextcloud sshd-session[67001]: "
                "pam_unix(sshd:session): session closed for user ansible"
            )
            root_login = (
                f"Dec 26 16:53:01 Nextcloud sshd-session[68001]: "
                f"Accepted publickey for root from 192.168.1.5 port 55557 ssh2: ED25519 {ansible_fp}"
            )

            with patch("modules.proxmox.monitor.auth.send_alert_to_admins", fake_alert), \
                 patch("core.sys_utils.get_local_machine_ips", return_value={"127.0.0.1", "192.168.1.5"}), \
                 patch("core.sys_utils.is_local_bot_process", AsyncMock(return_value=False)), \
                 patch("modules.proxmox.monitor.utils.get_geoip_info", AsyncMock(return_value="LAN")):
                # 1. Active Ansible run suppresses ECDSA login, paired pam_unix close, and pre-existing pam_unix close
                runtime_state.begin_ansible_run(["192.168.1.63"])
                await pve_auth.handle_auth_log_line(pre_tailer_close_pam, 103, host_id="local")
                sentinel_core_bridge.reset_auth_scope("local:103")
                await pve_auth.handle_auth_log_line(active_login_ecdsa, 103, host_id="local")
                assert runtime_state.is_recent_bot_port(47412) is True
                runtime_state.end_ansible_run(["192.168.1.63"], grace_sec=0.0)
                await pve_auth.handle_auth_log_line(active_close_pam, 103, host_id="local")
                assert alerts == []

                # 2. Outside active run, configured id_ed25519_ansible key login + paired pam_unix close is suppressed
                sentinel_core_bridge.reset_auth_scope("local:103")
                await pve_auth.handle_auth_log_line(key_verified_login, 103, host_id="local")
                await pve_auth.handle_auth_log_line(key_verified_close_pam, 103, host_id="local")
                assert alerts == []

                # 3. External IP using ansible key MUST STILL fire both login and close alerts
                sentinel_core_bridge.reset_auth_scope("local:103")
                await pve_auth.handle_auth_log_line(ext_intruder_login, 103, host_id="local")
                await pve_auth.handle_auth_log_line(ext_intruder_close, 103, host_id="local")
                assert len(alerts) == 2

                # 4. Wrong key from local controller IP when no Ansible run is active MUST fire both login and close alerts
                sentinel_core_bridge.reset_auth_scope("local:103")
                pve_auth.recent_closed_events.clear()
                await pve_auth.handle_auth_log_line(bad_local_login, 103, host_id="local")
                await pve_auth.handle_auth_log_line(bad_local_close, 103, host_id="local")
                assert len(alerts) == 4

                # 5. Login as root from local IP MUST still fire alert
                sentinel_core_bridge.reset_auth_scope("local:103")
                await pve_auth.handle_auth_log_line(root_login, 103, host_id="local")
                assert len(alerts) == 5
        finally:
            pve_auth._suppressed_bot_ssh_sessions.clear()
            pve_auth._alerted_ssh_sessions.clear()
            pve_auth.recent_closed_events.clear()
            recent_bot_ports.clear()
            remote_ssh._KEY_FP_CACHE.clear()
            runtime_state.clear_ansible_runtime_state()
            sentinel_core_bridge.reset_auth_scope("local:103")
            proxmox_manager.sync_clients()
