from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# 1. sentinel_core_bridge new FFI helpers + Python fallbacks
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("disable_ffi", [False, True])
def test_bridge_ip_and_firewall_validators(monkeypatch, disable_ffi):
    from core import firewall_common, sentinel_core_bridge
    from modules.proxmox.monitor.utils import is_private_ip

    if disable_ffi:
        monkeypatch.setattr(sentinel_core_bridge, "get_sentinel_lib", lambda: None)

    assert is_private_ip("10.0.0.5") is True
    assert is_private_ip("100.64.0.10") is True
    assert is_private_ip("8.8.8.8") is False

    assert firewall_common.validate_ip_no_zone("2001:0db8::1") == "2001:db8::1"
    with pytest.raises(ValueError):
        firewall_common.validate_ip_no_zone("fe80::1%eth0")

    assert firewall_common.validate_ip_or_port_rule("[2001:0db8::1]:8443") == "[2001:db8::1]:8443"
    assert firewall_common.validate_ip_or_port_rule("198.51.100.5:*") == "198.51.100.5:*"
    with pytest.raises(ValueError):
        firewall_common.validate_ip_or_port_rule("198.51.100.5:99999")

    save_txt = (
        "*filter\n"
        '-A INPUT -p tcp -m multiport --dports 22,8006 -m comment --comment "AEGIS-IPS-LOG" -j LOG --log-prefix "HOST_CONN: "\n'
        '-A OUTPUT -d 203.0.113.5 -m comment --comment "AEGIS-TEMP-BLOCK" -j DROP\n'
        "COMMIT\n"
    )
    del_blocks = firewall_common.parse_tagged_iptables_save_rules(save_txt, "iptables")
    assert del_blocks == [["iptables", "-D", "OUTPUT", "-d", "203.0.113.5", "-m", "comment", "--comment", "AEGIS-TEMP-BLOCK", "-j", "DROP"]]


@pytest.mark.parametrize("disable_ffi", [False, True])
def test_bridge_sysinspect_ss_keys_and_inventory(monkeypatch, tmp_path, disable_ffi):
    from core import ansible_inventory, firewall_common, sentinel_core_bridge
    from modules.proxmox.monitor.remote import helpers as remote_helpers

    if disable_ffi:
        monkeypatch.setattr(sentinel_core_bridge, "get_sentinel_lib", lambda: None)

    ss_out = (
        "Netid State Recv-Q Send-Q Local Address:Port Peer Address:Port Process\n"
        "tcp ESTAB 0 0 127.0.0.1:220 1.2.3.4:99 users:((\"other\",pid=101,fd=3))\n"
        "tcp ESTAB 0 0 [fe80::1%eth0]:44123 [fe80::2]:22 users:((\"nc\",pid=777,fd=4))\n"
    )
    res_no = firewall_common.find_ss_process_by_port(ss_out, 22)
    assert res_no["matched"] is False

    res_yes = firewall_common.find_ss_process_by_port(ss_out, 44123)
    assert res_yes["matched"] is True
    assert res_yes["has_process"] is True
    assert res_yes["process_name"] == "nc"
    assert res_yes["pid"] == 777

    keys_stdout = "256 SHA256:fp123deploy bot@bot (ED25519)\n2048 SHA256:fp456admin alex@pc (RSA)\n"
    if not disable_ffi:
        parsed_keys = sentinel_core_bridge.parse_ssh_keygen_list(keys_stdout)
        assert parsed_keys == {"SHA256:fp123deploy": "bot@bot", "SHA256:fp456admin": "alex@pc"}

    # Check router blocked IPs parser
    router_out = (
        '-A INPUT -s 192.168.1.50/32 -m comment --comment "ROUTER-IPS-BLOCK" -j DROP\n'
        'ip saddr 192.168.1.60 drop comment "ROUTER-IPS-BLOCK"\n'
    )
    if not disable_ffi:
        extracted = sentinel_core_bridge.extract_router_blocked_ips(router_out)
        assert extracted is not None
        assert "192.168.1.50" in extracted
        assert "192.168.1.60" in extracted

    # Check Ansible inventory parser via core.ansible_inventory
    (tmp_path / "hosts.ini").write_text(
        "pve ansible_host=192.168.1.100\nvps1 ansible_host=198.51.100.10\n\n[nodes]\npve\nvps1\n\n[all:vars]\nansible_user=root\n",
        encoding="utf-8",
    )
    parsed_inv = ansible_inventory.parse_ansible_inventory(str(tmp_path))
    assert parsed_inv["hosts"] == ["pve", "vps1"]
    assert parsed_inv["groups"] == {"nodes": ["pve", "vps1"]}
    assert ansible_inventory.get_ansible_inventory_ips(str(tmp_path)) == {"192.168.1.100", "198.51.100.10"}

    # Ensure remote_helpers uses Go ssh-keygen parser smoothly
    assert remote_helpers.remote_key_caches is not None


# ---------------------------------------------------------------------------
# 2. SSH Failed Auth suppression (Fail2ban delegates brute-force, only success alerts)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_pve_ssh_failed_auth_records_history_without_alert(monkeypatch):
    from core.config import settings
    from modules.proxmox.monitor import auth as pve_auth
    from modules.proxmox.monitor.state import lxc_auth_history

    lxc_auth_history.clear()
    fail_line = "Dec 20 18:00:00 pve1 sshd[4444]: Failed password for invalid user admin from 203.0.113.99 port 51234 ssh2"

    sent = []
    monkeypatch.setattr(pve_auth, "send_alert_to_admins", AsyncMock(side_effect=lambda *a, **kw: sent.append(a[0])))

    with settings.override(alert_ssh_failed_auth=False):
        await pve_auth.handle_auth_log_line(fail_line, 0, host_id="local")

    assert len(sent) == 0
    hist = list(lxc_auth_history.get(0, []) or lxc_auth_history.get(("local", 0), []))
    assert len(hist) == 1
    assert hist[0]["type"] == "FAILED"
    assert hist[0]["ip"] == "203.0.113.99"

    # Opt-in flag restores alert if explicitly desired
    sent.clear()
    with settings.override(alert_ssh_failed_auth=True):
        await pve_auth.handle_auth_log_line(fail_line, 0, host_id="local")
    assert len(sent) == 1


# ---------------------------------------------------------------------------
# 3. AlertThrottleManager & GoSyncedThrottleDict parity
# ---------------------------------------------------------------------------

def test_go_synced_throttle_dict_resets_go_namespace():
    from core import sentinel_core_bridge
    from core.runtime_state import GoSyncedThrottleDict

    d = GoSyncedThrottleDict(("unit_test_ns",))
    r1 = sentinel_core_bridge.evaluate_alert_throttle("unit_test_ns", "k1", "s1", cooldown_sec=60, storm_window_sec=30, storm_limit=3)
    assert r1 is not None and r1["allowed"] is True

    r2 = sentinel_core_bridge.evaluate_alert_throttle("unit_test_ns", "k1", "s1", cooldown_sec=60, storm_window_sec=30, storm_limit=3)
    assert r2 is not None and r2["allowed"] is False and r2["suppressed_by_cooldown"] is True

    d.clear()
    r3 = sentinel_core_bridge.evaluate_alert_throttle("unit_test_ns", "k1", "s1", cooldown_sec=60, storm_window_sec=30, storm_limit=3)
    assert r3 is not None and r3["allowed"] is True


# ---------------------------------------------------------------------------
# 4. Local SecurityPipeline fast-path in traffic watcher
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_local_pve_traffic_uses_security_pipeline_by_default(monkeypatch):
    import os
    import platform
    from core import sentinel_core_bridge
    from core.config import settings
    from modules.proxmox.monitor.state import lxc_alert_throttle, lxc_traffic_history
    from modules.proxmox.monitor.traffic import watcher

    lxc_alert_throttle.clear()
    lxc_traffic_history.clear()

    monkeypatch.setattr(platform, "system", lambda: "Linux")
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setattr(settings, "core_pipeline_local_traffic", True)
    monkeypatch.setattr(watcher, "cleanup_local_blocks_on_startup", AsyncMock())
    monkeypatch.setattr(watcher, "setup_iptables", lambda: True)
    monkeypatch.setattr(watcher, "find_kernel_log_path", lambda: None)
    monkeypatch.setattr(watcher, "is_whitelisted", AsyncMock(return_value=False), raising=False)
    monkeypatch.setattr("core.db.is_whitelisted", AsyncMock(return_value=False))

    sent = []
    monkeypatch.setattr(watcher, "send_alert_to_admins", AsyncMock(side_effect=lambda *a, **kw: sent.append(a[0])))

    class StopAfterEvent(BaseException):
        pass

    started_cfgs = []
    stopped = {"n": 0}
    poll_calls = {"n": 0}

    monkeypatch.setattr(sentinel_core_bridge, "start_security_pipeline", lambda cfg: started_cfgs.append(cfg) or True)
    monkeypatch.setattr(sentinel_core_bridge, "stop_security_pipeline", lambda: stopped.__setitem__("n", stopped["n"] + 1) or True)

    def fake_poll(_timeout_ms=250):
        poll_calls["n"] += 1
        if poll_calls["n"] == 1:
            return {
                "event_id": "prox-1",
                "event_type": "THREAT_DETECTED",
                "source": "proxmox_iptables",
                "risk_level": "CRITICAL",
                "src_ip": "203.0.113.55",
                "src_port": 44444,
                "dst_host": "192.168.1.100",
                "dst_port": 8006,
                "proto": "TCP",
                "vmid": 0,
                "direction": "IN",
                "threat_type": "Вход на Хост",
                "reason": "Доступ к критическому порту 8006",
            }
        raise StopAfterEvent()

    monkeypatch.setattr(sentinel_core_bridge, "poll_security_event", fake_poll)
    client = SimpleNamespace(host_id="local", host="192.168.1.100:8006", display_name="Proxmox VE")

    with pytest.raises(StopAfterEvent):
        await watcher._monitor_local_pve_traffic(client)

    assert len(started_cfgs) == 1
    assert started_cfgs[0]["proxmox_use_journalctl"] is True
    assert stopped["n"] == 1
    assert len(sent) == 1
    assert "203.0.113.55" in sent[0]
