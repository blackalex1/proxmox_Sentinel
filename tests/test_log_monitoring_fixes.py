import asyncio
import datetime
import subprocess
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest


# ---------------------------------------------------------------------------
# 1. sentinel_core_bridge: Auth FFI + Python fallback + iptables netfilter
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("disable_ffi", [False, True])
def test_parse_auth_line_pam_sudo_su_doas(monkeypatch, disable_ffi):
    from core import sentinel_core_bridge

    if disable_ffi:
        monkeypatch.setattr(sentinel_core_bridge, "get_sentinel_lib", lambda: None)

    sudo_pam_line = (
        "Dec 20 15:01:02 srv sudo: pam_unix(sudo:auth): authentication failure; "
        "logname=alice uid=1000 euid=0 tty=/dev/pts/0 ruser=alice rhost= user=alice"
    )
    ev_sudo = sentinel_core_bridge.parse_auth_line(sudo_pam_line)
    assert ev_sudo is not None
    assert ev_sudo["type"] == "SUDO_EXEC"
    assert ev_sudo["user"] == "alice"
    assert ev_sudo.get("reason")

    su_fail_line = "Dec 20 15:01:05 srv su[412]: FAILED SU (to root) bob on /dev/pts/1"
    ev_su = sentinel_core_bridge.parse_auth_line(su_fail_line)
    assert ev_su is not None
    assert ev_su["type"] == "SUDO_EXEC"
    assert ev_su["user"] == "bob"
    assert ev_su["run_as"] == "root"

    doas_run_line = "Dec 20 15:01:08 srv doas[991]: charlie ran command /usr/bin/id as root from /home/charlie"
    ev_doas = sentinel_core_bridge.parse_auth_line(doas_run_line)
    assert ev_doas is not None
    assert ev_doas["type"] == "SUDO_EXEC"
    assert ev_doas["user"] == "charlie"
    assert ev_doas["run_as"] == "root"
    assert "/usr/bin/id" in ev_doas["command"]


def test_parse_iptables_line_vpn_vmid_and_vps_scope():
    from core import sentinel_core_bridge

    line_105 = (
        "Dec 20 15:10:00 pve kernel: [123.45] LXC_VPN_LOCAL_OUT_105: IN= OUT=eth0 "
        "SRC=10.10.105.2 DST=93.184.216.34 LEN=60 PROTO=TCP SPT=51234 DPT=4444"
    )
    ev_105 = sentinel_core_bridge.parse_iptables_line(line_105, vpn_vmid=100)
    assert ev_105 is not None
    assert ev_105["vmid"] == 105
    assert ev_105["direction"] == "OUT"

    line_legacy = (
        "Dec 20 15:10:01 pve kernel: [123.46] LXC_VPN_LOCAL_OUT: IN= OUT=eth0 "
        "SRC=10.10.100.2 DST=93.184.216.34 LEN=60 PROTO=TCP SPT=51235 DPT=4444"
    )
    ev_legacy = sentinel_core_bridge.parse_iptables_line(line_legacy, vpn_vmid=102)
    assert ev_legacy is not None
    assert ev_legacy["vmid"] == 102

    vps_out = (
        "Dec 20 15:10:02 vps kernel: [123.47] REMOTE_CONN_OUT: IN= OUT=eth0 "
        "SRC=198.51.100.10 DST=203.0.113.55 LEN=60 PROTO=TCP SPT=44444 DPT=4444"
    )
    ev_vps = sentinel_core_bridge.parse_iptables_line(vps_out, vpn_vmid=0)
    assert ev_vps is not None
    assert ev_vps.get("source_scope") == "vps"

    risk, label, _desc = sentinel_core_bridge.classify_connection(
        ev_vps,
        policy={"sensitive_ports": [22, 8006], "vpn_ports": [443], "port_whitelist": [80, 443, 53]},
        lang="ru",
    )
    assert risk == "WARNING"
    assert label


# ---------------------------------------------------------------------------
# 2. firewall_common & ss matching
# ---------------------------------------------------------------------------

def test_firewall_common_helpers():
    from core.firewall_common import (
        AEGIS_LOG_TAG,
        build_ensure_log_rule_shell,
        chunk_multiport_ports,
        match_ss_local_port,
        parse_log_rules_from_save,
    )

    chunks = chunk_multiport_ports([8006, 22, 3389, "bad", 0, 70000] + list(range(5000, 5020)))
    assert len(chunks) == 2
    assert len(chunks[0]) == 15
    assert chunks[0][0] == 22

    sh = build_ensure_log_rule_shell(
        "iptables",
        "INPUT",
        ["-p", "tcp", "-m", "multiport", "--dports", "22,8006", "-m", "conntrack", "--ctstate", "NEW"],
        "HOST_CONN: ",
    )
    assert AEGIS_LOG_TAG in sh
    assert "iptables -C INPUT" in sh
    assert "iptables -I INPUT" in sh

    save_txt = (
        "*filter\n"
        f'-A INPUT -p tcp -m multiport --dports 22,8006 -m comment --comment "{AEGIS_LOG_TAG}" -j LOG --log-prefix "HOST_CONN: "\n'
        '-A FORWARD -m physdev --physdev-out veth+ -j LOG --log-prefix "LXC_CONN: "\n'
        '-A INPUT -s 1.2.3.4 -j DROP\n'
        "COMMIT\n"
    )
    del_cmds = parse_log_rules_from_save(save_txt, "iptables", prefixes=("HOST_CONN:",), tag=AEGIS_LOG_TAG)
    assert len(del_cmds) == 1
    assert del_cmds[0][:3] == ["iptables", "-D", "INPUT"]

    assert match_ss_local_port("tcp ESTAB 0 0 10.0.0.1:443 1.2.3.4:55555", 443) is True
    assert match_ss_local_port("tcp LISTEN 0 128 [fe80::1%eth0]:22 *:*", 22) is True
    assert match_ss_local_port("tcp LISTEN 0 128 *:8006 *:*", 8006) is True
    assert match_ss_local_port("tcp ESTAB 0 0 127.0.0.1:220 1.2.3.4:99", 22) is False


# ---------------------------------------------------------------------------
# 3. Proxmox firewall (HOST_CONN ports, multi-VPN prefix, ip6tables, retry)
# ---------------------------------------------------------------------------

def test_proxmox_setup_iptables_ports_multi_vpn_and_ip6tables_best_effort(monkeypatch):
    from core.config import settings
    from modules.proxmox.monitor import firewall

    monkeypatch.setattr(firewall.platform, "system", lambda: "Linux")
    monkeypatch.setattr(firewall.os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setattr(settings, "monitor_lxc_ports_sensitive", [22, 3306, 8006])
    monkeypatch.setattr(firewall, "get_trusted_vpn_vmids_sync", lambda host_id=None: [105, 106])

    executed = []

    def fake_subprocess_run(cmd, **kwargs):
        return SimpleNamespace(returncode=0, stdout="1\n", stderr="")

    def fake_run_cmd(cmd, **kwargs):
        executed.append(list(cmd))
        # iptables -C returns 1 so insert happens; ip6tables returns 1 to test best-effort
        if cmd[0] == "ip6tables":
            return SimpleNamespace(returncode=1, stdout="", stderr="no ip6tables")
        if cmd[:2] == ["iptables", "-C"]:
            return SimpleNamespace(returncode=1, stdout="", stderr="")
        if cmd[:2] == ["pct", "status"]:
            return SimpleNamespace(returncode=0, stdout="status: running", stderr="")
        if len(cmd) >= 4 and cmd[0] == "pct" and cmd[2] == "105" and "ip6tables" in str(cmd):
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(firewall.subprocess, "run", fake_subprocess_run)
    monkeypatch.setattr(firewall, "_run_cmd", fake_run_cmd)

    assert firewall.setup_iptables() is True

    host_conn_ins = [
        c for c in executed if c[:3] == ["iptables", "-I", "INPUT"] and "HOST_CONN: " in c
    ]
    assert host_conn_ins
    dports_val = host_conn_ins[0][host_conn_ins[0].index("--dports") + 1]
    assert "3306" in dports_val and "8006" in dports_val and "22" in dports_val

    pct_execs = [" ".join(c) for c in executed if c[:2] == ["pct", "exec"]]
    assert any("LXC_VPN_LOCAL_OUT_105: " in s for s in pct_execs)
    assert any("LXC_VPN_LOCAL_OUT_106: " in s for s in pct_execs)


@pytest.mark.asyncio
async def test_setup_remote_pve_iptables(monkeypatch):
    from core.config import settings
    from modules.proxmox.monitor import firewall

    monkeypatch.setattr(settings, "monitor_lxc_ports_sensitive", [22, 5432, 8006])
    calls = []

    fake_client = SimpleNamespace(host_id="pve2", is_local=False, ssh_server={"ip": "10.0.0.2"})
    fake_mgr = SimpleNamespace(
        get_client=lambda hid: fake_client if hid == "pve2" else None,
        exec_host=AsyncMock(side_effect=lambda hid, cmd, timeout=10.0: (calls.append(("host", cmd)) or (True, "", ""))),
        exec_lxc=AsyncMock(side_effect=lambda hid, vmid, cmd, timeout=10.0: (calls.append(("lxc", vmid, cmd)) or (True, "", ""))),
    )

    import modules.proxmox.api as proxmox_api
    monkeypatch.setattr(proxmox_api, "proxmox_manager", fake_mgr)
    monkeypatch.setattr(firewall, "get_trusted_vpn_vmids_sync", lambda hid=None: [108])

    # Ensure exec_host returns running status when pct status runs
    async def smart_exec_host(hid, cmd, timeout=10.0):
        calls.append(("host", cmd))
        if cmd[:2] == ["pct", "status"]:
            return True, "status: running", ""
        return True, "", ""

    fake_mgr.exec_host = AsyncMock(side_effect=smart_exec_host)
    assert await firewall.setup_remote_pve_iptables("pve2") is True

    joined_host = "\n".join(" ".join(item[1]) for item in calls if item[0] == "host")
    assert "bridge-nf-call-ip6tables=1" in joined_host
    assert "5432" in joined_host
    assert "ip6tables" in joined_host

    joined_lxc = "\n".join(" ".join(cmd) for item in calls if item[0] == "lxc" for cmd in [item[2]])
    assert "LXC_VPN_LOCAL_OUT_108: " in joined_lxc


@pytest.mark.asyncio
async def test_local_pve_traffic_retries_setup_iptables(monkeypatch):
    from core.config import settings
    from modules.proxmox.monitor.traffic import watcher
    import platform
    import os

    monkeypatch.setattr(platform, "system", lambda: "Linux")
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setattr(settings, "core_pipeline_local_traffic", False)
    monkeypatch.setattr(watcher, "cleanup_local_blocks_on_startup", AsyncMock())
    monkeypatch.setattr(watcher, "find_kernel_log_path", lambda: "/var/log/kern.log")

    attempts = {"n": 0}

    def flaky_setup():
        attempts["n"] += 1
        return attempts["n"] >= 2

    monkeypatch.setattr(watcher, "setup_iptables", flaky_setup)

    class StopLoop(BaseException):
        pass

    class FakeTailer:
        def __init__(self, source, callback, host_id=None):
            self.source = source
            self.task = None

        async def start(self):
            raise StopLoop()

        async def stop(self):
            pass

    monkeypatch.setattr(watcher, "LogTailer", FakeTailer)
    monkeypatch.setattr(watcher.asyncio, "sleep", AsyncMock())

    client = SimpleNamespace(host_id="local")
    with pytest.raises(StopLoop):
        await watcher._monitor_local_pve_traffic(client)

    assert attempts["n"] == 2


# ---------------------------------------------------------------------------
# 4. Remote VPS firewall, suspicious traffic classification, & SSH streams
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_remote_vps_iptables_setup_and_cleanup(monkeypatch):
    from core.config import settings
    from modules.proxmox.monitor.remote.traffic import firewall as rfw

    monkeypatch.setattr(settings, "monitor_lxc_ports_sensitive", [22, 8006])
    monkeypatch.setattr(settings, "remote_monitor_suspicious_outbound", True)
    monkeypatch.setattr(settings, "remote_alert_inbound_sensitive", False)
    monkeypatch.setattr(settings, "monitor_lxc_ports_whitelist", [53, 80, 443] + list(range(9000, 9020)))
    monkeypatch.setattr(settings, "monitor_lxc_vpn_ports", [51820])

    specs = rfw._build_remote_vps_log_specs()
    assert not any(pfx == "REMOTE_CONN: " for _, _, pfx in specs)
    assert any(pfx == "REMOTE_CONN_OUT: " for _, _, pfx in specs)
    susp_specs = [s for s in specs if "--limit" in s[1]]
    assert len(susp_specs) == 1
    dports_idx = susp_specs[0][1].index("--dports") + 1
    excluded = susp_specs[0][1][dports_idx].split(",")
    assert len(excluded) <= 15

    monkeypatch.setattr(settings, "remote_alert_inbound_sensitive", True)
    specs_with_in = rfw._build_remote_vps_log_specs()
    assert any(ch == "INPUT" and pfx == "REMOTE_CONN: " for ch, _, pfx in specs_with_in)
    monkeypatch.setattr(settings, "remote_alert_inbound_sensitive", False)

    ssh_cmds = []

    async def fake_ssh(server, cmd, timeout=10):
        ssh_cmds.append(cmd)
        if cmd == ["iptables-save"]:
            return True, '-A INPUT -p tcp -m comment --comment "AEGIS-IPS-LOG" -j LOG --log-prefix "REMOTE_CONN: "\n', ""
        if cmd == ["ip6tables-save"]:
            return True, "", ""
        return True, "", ""

    monkeypatch.setattr(rfw, "run_remote_ssh_cmd", fake_ssh)

    server = {"ip": "198.51.100.10", "port": 22}
    assert await rfw.setup_remote_vps_iptables(server) is True
    assert any("REMOTE_CONN_OUT:" in str(c) and "ip6tables" in str(c) for c in ssh_cmds)

    ssh_cmds.clear()
    await rfw.cleanup_remote_vps_iptables(server)
    assert any("iptables -D INPUT" in str(c) for c in ssh_cmds)


@pytest.mark.asyncio
async def test_remote_traffic_sensitive_buttons_and_suspicious_outbound(monkeypatch):
    from core.config import settings
    from modules.proxmox.monitor.remote import traffic as rtraffic

    rtraffic.recent_remote_traffic_alerts.clear()
    rtraffic._remote_storm_counters.clear()

    sent = []

    async def fake_send(msg, parse_mode=None, reply_markup=None):
        sent.append({"msg": msg, "reply_markup": reply_markup})

    monkeypatch.setattr(rtraffic, "send_alert_to_admins", fake_send)
    monkeypatch.setattr(rtraffic, "is_whitelisted", AsyncMock(return_value=False))
    monkeypatch.setattr(settings, "monitor_lxc_ports_sensitive", [22, 8006])
    monkeypatch.setattr(settings, "trusted_admin_ips", [])
    monkeypatch.setattr(settings, "remote_alert_inbound_sensitive", False)

    server = {"ip": "198.51.100.20", "port": 22}

    # 0. By default (REMOTE_ALERT_INBOUND_SENSITIVE=False) internet scanners on port 22 do NOT spam Telegram
    sens_line = (
        "Dec 20 15:20:00 vps kernel: [12.3] REMOTE_CONN: IN=eth0 OUT= "
        "SRC=203.0.113.88 DST=198.51.100.20 LEN=60 PROTO=TCP SPT=55555 DPT=22"
    )
    await rtraffic.handle_remote_traffic_line(sens_line, server=server)
    assert len(sent) == 0

    # 1. When REMOTE_ALERT_INBOUND_SENSITIVE=True, inbound sensitive alert fires WITH buttons and storm limit (>3)
    monkeypatch.setattr(settings, "remote_alert_inbound_sensitive", True)
    await rtraffic.handle_remote_traffic_line(sens_line, server=server)
    assert len(sent) == 1
    assert sent[0]["reply_markup"] is not None
    callbacks = [b.callback_data for row in sent[0]["reply_markup"].inline_keyboard for b in row if getattr(b, "callback_data", None)]
    assert any(cb.startswith("qwl:global:ip:") for cb in callbacks)
    assert "ban_center_main" in callbacks

    for idx in range(5):
        scan_line = (
            f"Dec 20 15:20:1{idx} vps kernel: [12.{idx}] REMOTE_CONN: IN=eth0 OUT= "
            f"SRC=203.0.113.{100 + idx} DST=198.51.100.20 LEN=60 PROTO=TCP SPT=5555{idx} DPT=22"
        )
        await rtraffic.handle_remote_traffic_line(scan_line, server=server)
    # Anti-storm limit=3 caps total inbound port 22 alerts to 3 within 60s
    assert len(sent) == 3

    # 2. Outgoing non-sensitive suspicious port (4444) triggers get_ips_vps_suspicious_alert with buttons
    for idx in range(5):
        out_line = (
            f"Dec 20 15:20:0{idx} vps kernel: [12.{idx}] REMOTE_CONN_OUT: IN= OUT=eth0 "
            f"SRC=198.51.100.20 DST=203.0.113.{10 + idx} LEN=60 PROTO=TCP SPT=4000{idx} DPT=4444"
        )
        await rtraffic.handle_remote_traffic_line(out_line, server=server)

    # First 3 trigger storm_count 1..3; 4th & 5th are suppressed by storm limit (>3)
    assert len(sent) == 6
    assert sent[3]["reply_markup"] is not None

    # 3. _prune_remote_throttle safely cleans expired storm counters without RuntimeError
    rtraffic._remote_storm_counters["remote_storm_old"] = (1, 1.0)
    rtraffic._prune_remote_throttle(500.0)
    assert "remote_storm_old" not in rtraffic._remote_storm_counters


@pytest.mark.asyncio
async def test_remote_watcher_stream_shell_and_kernel_setup(monkeypatch):
    from modules.proxmox.monitor.remote import watcher as rwatcher

    ssh_cmd = rwatcher._build_remote_stream_shell("SSH Auth", ["journalctl", "-u", "ssh", "-u", "sshd", "-f", "-n", "0"], is_reconnect=True)
    assert ssh_cmd[:2] == ["sh", "-c"]
    assert "sshd-session" in ssh_cmd[2]
    assert "/var/log/auth.log" in ssh_cmd[2]
    assert "--since '30 seconds ago'" in ssh_cmd[2]
    assert "while sleep 300; do :; done; fi" in ssh_cmd[2]

    kern_cmd = rwatcher._build_remote_stream_shell("Kernel Traffic", ["journalctl", "-k", "-f", "-n", "0"], is_reconnect=False)
    assert "/var/log/kern.log" in kern_cmd[2]
    assert "while sleep 300; do :; done; fi" in kern_cmd[2]

    sudo_cmd = rwatcher._build_remote_stream_shell("Sudo Audit", ["journalctl", "-t", "sudo", "-t", "sudoedit", "-f", "-n", "0"], is_reconnect=False)
    assert "-t doas -t su" in sudo_cmd[2]
    assert "while sleep 300; do :; done; fi" in sudo_cmd[2]

    setup_mock = AsyncMock(return_value=True)
    monkeypatch.setattr(rwatcher, "setup_remote_vps_iptables", setup_mock)

    class StopTailer(BaseException):
        pass

    class DummyTailer:
        def __init__(self, *args, **kwargs):
            self.task = None

        async def start(self):
            raise StopTailer()

        async def stop(self):
            pass

    monkeypatch.setattr(rwatcher, "get_ssh_base_cmd", lambda srv: ["ssh", srv["ip"]])
    monkeypatch.setattr(rwatcher.asyncio, "sleep", AsyncMock())
    monkeypatch.setattr(rwatcher, "LogTailer", DummyTailer)
    with pytest.raises(StopTailer):
        await rwatcher.monitor_remote_task(
            {"ip": "198.51.100.30", "port": 22, "user": "root"},
            "Kernel Traffic",
            ["journalctl", "-k", "-f", "-n", "0"],
            AsyncMock(),
        )
    setup_mock.assert_awaited_once()


# ---------------------------------------------------------------------------
# 5. Router config alignment + custom SSH ports + Proxmox auth pvedaemon/LXC
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_router_sensitive_ports_unification_and_bridge(monkeypatch):
    from core.config import settings
    from core import sentinel_core_bridge
    from modules.router.monitor import rules as router_rules

    monkeypatch.setattr(settings, "router_sensitive_ports", "2222,3389,8006")
    assert settings.get_router_sensitive_ports() == [2222, 3389, 8006]

    captured = {}
    monkeypatch.setattr(sentinel_core_bridge, "set_core_language", lambda l: True)
    monkeypatch.setattr(
        sentinel_core_bridge,
        "configure_router_threat_detector",
        lambda **kw: captured.update(kw) or True,
    )
    sentinel_core_bridge.apply_runtime_core_config(settings)
    assert captured["sensitive_ports"] == [2222, 3389, 8006]

    ssh_cmds = []
    monkeypatch.setattr(settings, "router_monitor_enable", True)
    monkeypatch.setattr(settings, "router_type", "openwrt")
    monkeypatch.setattr(router_rules, "remove_router_logging_rules", AsyncMock())
    monkeypatch.setattr(
        router_rules,
        "run_router_ssh_cmd",
        AsyncMock(side_effect=lambda cmd: ssh_cmds.append(cmd) or (True, "", "")),
    )
    assert await router_rules.setup_router_logging_rules() is True
    assert ssh_cmds and "2222,3389,8006" in ssh_cmds[0]


@pytest.mark.asyncio
async def test_router_helpers_respect_custom_ssh_ports(monkeypatch):
    from core.config import settings
    from modules.router.monitor import helpers as rhelpers

    monkeypatch.setattr(settings, "trusted_admin_ips", [])
    monkeypatch.setattr(settings, "router_ssh_host", "192.168.1.1")
    monkeypatch.setattr(settings, "router_ssh_port", 22)
    monkeypatch.setattr(rhelpers, "get_host_local_ips", lambda: ["192.168.1.50"])
    monkeypatch.setattr(rhelpers, "is_local_bot_process", AsyncMock(return_value=False))
    monkeypatch.setattr(rhelpers._sys_utils, "get_bot_public_ip", AsyncMock(return_value=None))
    monkeypatch.setattr(settings, "proxmox_hosts", [{"id": "pve2", "host": "192.168.1.20:8006", "ssh_host": "192.168.1.20", "ssh_port": 22022}])
    monkeypatch.setattr(settings, "remote_servers", [{"ip": "198.51.100.77", "port": 2222}])
    monkeypatch.setattr(settings, "remote_server_ip", "")

    assert await rhelpers.check_is_bot_or_admin("192.168.1.50", 51000, "198.51.100.77", 2222) is True
    assert await rhelpers.check_is_bot_or_admin("192.168.1.50", 51001, "192.168.1.20", 22022) is True
    assert await rhelpers.check_is_bot_or_admin("192.168.1.50", 51002, "192.168.1.20", 9999) is False


def test_proxmox_auth_tailer_stdbuf_pvedaemon_and_lxc_fallback(monkeypatch):
    from modules.proxmox.monitor import auth as pve_auth

    lxc_sh = pve_auth._build_lxc_auth_journal_sh()
    assert "/var/log/auth.log" in lxc_sh
    assert "/var/log/secure" in lxc_sh
    assert "command -v journalctl" in lxc_sh
    assert "command -v stdbuf" in lxc_sh
    assert "sleep 300" in lxc_sh

    monkeypatch.setattr(pve_auth.os.path, "exists", lambda p: False)
    monkeypatch.setattr(pve_auth.shutil, "which", lambda bin_name: "/usr/bin/journalctl" if bin_name == "journalctl" else None)

    tailer, log_args = pve_auth._build_local_host_auth_tailer("local")
    assert tailer.source == ["journalctl", "-f", "-n", "0"]
    assert log_args == ("host_authorization_log_tracking_via_journalctl",)

    pve_tailer = pve_auth._build_local_pvedaemon_tailer("local")
    assert pve_tailer is not None
    assert pve_tailer.source == ["journalctl", "-t", "pvedaemon", "-f", "-n", "0"]


@pytest.mark.asyncio
async def test_monitor_lxc_auth_starts_companion_pvedaemon_tailer(monkeypatch):
    from modules.proxmox.monitor import auth as pve_auth

    pve_auth.auth_tailers.clear()
    fake_client = SimpleNamespace(host_id="local", display_name="Local", is_local=True, ssh_server=None)
    monkeypatch.setattr(pve_auth.proxmox_manager, "iter_clients", lambda: [fake_client])
    monkeypatch.setattr(pve_auth.os.path, "exists", lambda p: p == "/var/log/auth.log")
    monkeypatch.setattr(pve_auth.shutil, "which", lambda b: f"/usr/bin/{b}")

    started = []

    class DummyAuthTailer:
        def __init__(self, source, callback, vmid=0, host_id=None, host_label=None):
            self.source = source
            self.vmid = vmid
            self.task = None

        async def start(self):
            started.append(self.source)

        async def stop(self):
            pass

    class StopAuthLoop(BaseException):
        pass

    observed_keys = []

    async def fake_sleep(_sec):
        observed_keys.extend(pve_auth.auth_tailers.keys())
        raise StopAuthLoop()

    monkeypatch.setattr(pve_auth, "LogTailer", DummyAuthTailer)
    monkeypatch.setattr(pve_auth.asyncio, "sleep", fake_sleep)

    with pytest.raises(StopAuthLoop):
        await pve_auth.monitor_lxc_auth()

    assert any(k in observed_keys for k in (0, "local:0"))
    assert "local:pvedaemon" in observed_keys
    assert "/var/log/auth.log" in started
    assert any(isinstance(s, list) and "-t" in s and "pvedaemon" in s for s in started)

