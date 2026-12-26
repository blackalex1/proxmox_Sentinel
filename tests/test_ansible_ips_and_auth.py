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


@pytest.mark.asyncio
async def test_sudo_suppressed_for_active_ansible_on_host_lxc_and_vps_only(tmp_path):
    from core import runtime_state, sentinel_core_bridge
    from core.config import settings
    from modules.proxmox.api import proxmox_manager
    from modules.proxmox.monitor import auth as pve_auth
    from modules.proxmox.monitor.remote.auth import _recent_sudo_events, handle_remote_ssh_auth_line
    from modules.proxmox.monitor.state import lxc_auth_history, lxc_name_cache

    _write_sample_hosts_ini(tmp_path)
    runtime_state.clear_ansible_runtime_state()
    _recent_sudo_events.clear()
    sentinel_core_bridge.reset_auth_scope("")

    vps_server = {"ip": "213.176.77.170", "user": "bot", "key": str(tmp_path / "bot_vps_key")}
    lxc_become = (
        "2026-12-26T14:13:20.252342+00:00 Nextcloud sudo: ansible : TTY=/dev/pts/3 ; PWD=/home/ansible ; "
        "USER=root ; COMMAND=/usr/bin/sh -c echo BECOME-SUCCESS-abc ; /usr/bin/python3 /home/ansible/.ansible/tmp/ansible-tmp-1/AnsiballZ_setup.py"
    )
    host_become = (
        "Dec 26 17:13:20 proxmox sudo[2393113]: ansible : TTY=pts/8 ; PWD=/home/ansible ; USER=root ; "
        "COMMAND=/bin/sh -c 'echo BECOME-SUCCESS-def ; /usr/bin/python3.13 /home/ansible/.ansible/tmp/ansible-tmp-2/AnsiballZ_setup.py'"
    )
    vps_become = (
        "Dec 26 17:13:26 instance249871.waicore.network sudo[612500]: ansible : TTY=pts/2 ; PWD=/home/ansible ; USER=root ; "
        "COMMAND=/bin/sh -c 'echo BECOME-SUCCESS-ghi ; /usr/bin/python3 /home/ansible/.ansible/tmp/ansible-tmp-3/AnsiballZ_setup.py'"
    )
    denied_ansible = (
        "Dec 26 17:13:22 proxmox sudo[2393115]: ansible : user NOT in sudoers ; TTY=pts/8 ; PWD=/home/ansible ; "
        "USER=root ; COMMAND=/bin/sh -c 'echo BECOME-SUCCESS-bad ; /bin/id'"
    )
    untargeted_grafana_become = (
        "Dec 26 17:13:20 grafana sudo[26661]: ansible : TTY=pts/3 ; PWD=/home/ansible ; USER=root ; "
        "COMMAND=/bin/sh -c 'echo BECOME-SUCCESS-xyz ; /usr/bin/python3.13 /home/ansible/.ansible/tmp/ansible-tmp-4/AnsiballZ_setup.py'"
    )
    idle_ansible_sudo = (
        "Dec 26 17:20:00 Nextcloud sudo[99999]: ansible : TTY=pts/1 ; PWD=/home/ansible ; USER=root ; "
        "COMMAND=/usr/bin/cat /etc/shadow"
    )

    with settings.override(
        proxmox_host="127.0.0.1:8006",
        proxmox_hosts_json="",
        ansible_playbooks_dir=str(tmp_path),
        alert_sudo_execute=True,
        sudo_ignore_users=[],
    ):
        proxmox_manager.sync_clients()
        s_nextcloud = proxmox_manager.state_key("local", 103)
        s_grafana = proxmox_manager.state_key("local", 104)
        lxc_name_cache[s_nextcloud] = "Nextcloud"
        lxc_name_cache[s_grafana] = "grafana"
        lxc_auth_history[s_nextcloud].clear()
        lxc_auth_history[s_grafana].clear()
        lxc_auth_history[vps_server["ip"]].clear()

        pve_alerts = []
        vps_alerts = []

        async def fake_pve_alert(msg, parse_mode=None, reply_markup=None):
            pve_alerts.append(msg)

        async def fake_vps_alert(msg, parse_mode=None, reply_markup=None):
            vps_alerts.append(msg)

        try:
            with patch("modules.proxmox.monitor.auth.send_alert_to_admins", fake_pve_alert), \
                 patch("modules.proxmox.monitor.remote.auth.send_alert_to_admins", fake_vps_alert), \
                 patch("core.sys_utils.get_local_machine_ips", return_value={"127.0.0.1", "192.168.1.5"}):
                # Active run targeting proxmox + Nextcloud + VPS (NOT grafana)
                runtime_state.begin_ansible_run(["127.0.0.1", "192.168.1.63", "213.176.77.170"])
                await pve_auth.handle_auth_log_line(host_become, 0, host_id="local")
                await pve_auth.handle_auth_log_line(lxc_become, 103, host_id="local")
                await handle_remote_ssh_auth_line(vps_become, server=vps_server)
                assert pve_alerts == []
                assert vps_alerts == []

                # Denied sudo attempt MUST STILL fire alert even during active Ansible run
                await pve_auth.handle_auth_log_line(denied_ansible, 0, host_id="local")
                assert len(pve_alerts) == 1

                # Resolved LXC NOT in active targets (grafana=192.168.1.60) MUST NOT be suppressed
                await pve_auth.handle_auth_log_line(untargeted_grafana_become, 104, host_id="local")
                assert len(pve_alerts) == 2

                # Outside active/grace run, arbitrary sudo by ansible MUST STILL fire alert when sudo_ignore_users=[]
                runtime_state.end_ansible_run(["127.0.0.1", "192.168.1.63", "213.176.77.170"], grace_sec=0.0)
                await pve_auth.handle_auth_log_line(idle_ansible_sudo, 103, host_id="local")
                assert len(pve_alerts) == 3
        finally:
            _recent_sudo_events.clear()
            runtime_state.clear_ansible_runtime_state()
            sentinel_core_bridge.reset_auth_scope("")
            proxmox_manager.sync_clients()


@pytest.mark.asyncio
async def test_remote_vps_suppresses_ansible_ssh_login_behind_nat_but_alerts_leaks(tmp_path):
    import asyncssh
    from core import remote_ssh, runtime_state, sentinel_core_bridge
    from core.config import settings
    from modules.proxmox.monitor.remote.auth import (
        _recent_ssh_login_lines,
        _recent_sudo_events,
        handle_remote_ssh_auth_line,
        remote_key_caches,
    )
    from modules.proxmox.monitor.state import lxc_auth_history

    _write_sample_hosts_ini(tmp_path)
    bot_key_path = tmp_path / "vps_bot_key"
    bot_key = asyncssh.generate_private_key("ssh-ed25519")
    bot_key.write_private_key(str(bot_key_path))
    bot_key.write_public_key(f"{bot_key_path}.pub")

    ansible_key_path = tmp_path / "id_ed25519_ansible"
    ansible_key = asyncssh.generate_private_key("ecdsa-sha2-nistp256")
    ansible_key.write_private_key(str(ansible_key_path))
    ansible_key.write_public_key(f"{ansible_key_path}.pub")
    ansible_fp = ansible_key.get_fingerprint("sha256")

    server = {"ip": "213.176.77.170", "port": 22, "user": "bot", "key": str(bot_key_path)}
    nat_public_ip = "89.110.53.137"

    runtime_state.clear_ansible_runtime_state()
    runtime_state.clear_bot_ssh_nat_state()
    _recent_ssh_login_lines.clear()
    _recent_sudo_events.clear()
    remote_ssh._KEY_FP_CACHE.clear()
    remote_key_caches.pop(server["ip"], None)
    lxc_auth_history[server["ip"]].clear()
    sentinel_core_bridge.reset_auth_scope("vps:213.176.77.170")

    ansible_ecdsa_login = (
        "Dec 26 17:13:25 instance249871.waicore.network sshd-session[612465]: "
        "Accepted publickey for ansible from 89.110.53.137 port 31449 ssh2: "
        "ECDSA SHA256:qLLRzjH+moUey/ZrHYO8f6e/qlOoDK2NebGu9u9GlcI"
    )
    ansible_ecdsa_replay_login = (
        "Dec 26 17:13:28 instance249871.waicore.network sshd-session[612465]: "
        "Accepted publickey for ansible from 89.110.53.137 port 31449 ssh2: "
        "ECDSA SHA256:qLLRzjH+moUey/ZrHYO8f6e/qlOoDK2NebGu9u9GlcI"
    )
    ansible_fp_login = (
        f"Dec 26 17:14:00 instance249871.waicore.network sshd-session[612800]: "
        f"Accepted publickey for ansible from 89.110.53.137 port 31455 ssh2: ECDSA {ansible_fp}"
    )
    ansible_fp_replay_login = (
        f"Dec 26 17:14:05 instance249871.waicore.network sshd-session[612800]: "
        f"Accepted publickey for ansible from 89.110.53.137 port 31455 ssh2: ECDSA {ansible_fp}"
    )
    ansible_leak_login = (
        f"Dec 26 17:15:00 instance249871.waicore.network sshd-session[613000]: "
        f"Accepted publickey for ansible from 198.51.100.77 port 44444 ssh2: ECDSA {ansible_fp}"
    )

    alerts = []

    async def fake_send(msg, parse_mode=None, reply_markup=None):
        alerts.append(msg)

    with settings.override(
        ansible_playbooks_dir=str(tmp_path),
        remote_monitor_ignore_keys=["bot@bot"],
        remote_monitor_ignore_ips=[],
    ):
        try:
            with patch("modules.proxmox.monitor.remote.auth.get_bot_public_ip", AsyncMock(return_value=nat_public_ip)), \
                 patch("core.sys_utils.get_local_machine_ips", return_value={"127.0.0.1", "192.168.1.5"}), \
                 patch("core.sys_utils.is_local_bot_process", AsyncMock(return_value=False)), \
                 patch("modules.proxmox.monitor.remote.auth.get_active_ssh_ports_for_vps", return_value=[49100]), \
                 patch("modules.proxmox.monitor.remote.auth.refresh_remote_key_cache", AsyncMock()), \
                 patch("modules.proxmox.monitor.remote.auth.send_alert_to_admins", fake_send), \
                 patch("modules.proxmox.monitor.utils.get_geoip_info", AsyncMock(return_value="NL")):
                # 1. Exact bug-report VPS login as ansible (different user/key from server['user']='bot') behind NAT during active Ansible run is suppressed
                runtime_state.begin_ansible_run(["213.176.77.170"])
                await handle_remote_ssh_auth_line(ansible_ecdsa_login, server=server)
                await handle_remote_ssh_auth_line(ansible_fp_login, server=server)
                assert alerts == []

                # 2. Replay of verified Ansible NAT sessions (both custom ECDSA and hosts.ini key) after ending run is still recognized
                _recent_ssh_login_lines.clear()
                runtime_state.end_ansible_run(["213.176.77.170"], grace_sec=0.0)
                sentinel_core_bridge.reset_auth_scope("vps:213.176.77.170")
                await handle_remote_ssh_auth_line(ansible_ecdsa_replay_login, server=server)
                await handle_remote_ssh_auth_line(ansible_fp_replay_login, server=server)
                assert alerts == []

                # 3. Same ECDSA replay outside run also suppressed if fp_matches (here fp not in file so it's treated cautiously outside run),
                # while compromised Ansible key used from unauthorized external IP MUST fire CRITICAL key-leak alert
                sentinel_core_bridge.reset_auth_scope("vps:213.176.77.170")
                await handle_remote_ssh_auth_line(ansible_leak_login, server=server)
                assert len(alerts) == 1
                assert "утечка приватного ключа" in alerts[0]
        finally:
            runtime_state.clear_ansible_runtime_state()
            runtime_state.clear_bot_ssh_nat_state()
            _recent_ssh_login_lines.clear()
            _recent_sudo_events.clear()
            remote_ssh._KEY_FP_CACHE.clear()
            remote_key_caches.pop(server["ip"], None)
            sentinel_core_bridge.reset_auth_scope("vps:213.176.77.170")

