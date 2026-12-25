import asyncio
import json
import sys
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

CONTROLLER_DIR = Path(__file__).resolve().parent.parent
if str(CONTROLLER_DIR) not in sys.path:
    sys.path.insert(0, str(CONTROLLER_DIR))

from core import sentinel_core_bridge
from core.config import settings
from core.messages.ban_center import get_target_label
from core.spectre_client import SpectrePanelInstance, spectre_manager
from modules.proxmox.api import proxmox_manager
from modules.proxmox.monitor.remote.traffic import (
    active_investigations,
    investigate_and_resolve_remote_attack,
    recent_remote_traffic_alerts,
)


def _complex_hosts_json() -> str:
    return json.dumps(
        [
            {
                "id": "pve-main",
                "name": "PVE-Main",
                "host": "main.proxmox.home:8006",
                "user": "root@pam",
                "token_id": "root@pam!bot",
                "token_secret": "sec-main",
                "verify_ssl": False,
                "is_local": True,
            },
            {
                "id": "pve-router",
                "name": "PVE-Router",
                "host": "router.proxmox.home:8006",
                "user": "root@pam",
                "token_id": "root@pam!bot",
                "token_secret": "sec-router",
                "verify_ssl": False,
                "is_local": False,
                "ssh_host": "router.proxmox.home",
                "ssh_port": 22,
                "ssh_user": "bot",
                "ssh_key": "config/id_rsa_pve_router",
            },
        ]
    )


def _mock_proxmox_resources():
    main_resources = [
        {"vmid": 107, "name": "grafana", "node": "pve-main", "status": "running", "type": "lxc"},
        {"vmid": 102, "name": "local-panel", "node": "pve-main", "status": "running", "type": "lxc"},
    ]
    router_resources = [
        {"vmid": 100, "name": "opnsense", "node": "pve-router", "status": "running", "type": "qemu"},
        {"vmid": 101, "name": "mihomo", "node": "pve-router", "status": "running", "type": "qemu"},
        {"vmid": 102, "name": "sentinel-panel", "node": "pve-router", "status": "running", "type": "lxc"},
    ]
    return main_resources, router_resources


@pytest.mark.asyncio
async def test_qemu_vms_visible_and_monitored_across_bot():
    from handlers.whitelist import get_node_label, get_node_selection_keyboard
    from modules.proxmox.keyboards import _build_vms_keyboard, get_vm_control_keyboard
    from modules.proxmox.monitor import resources as res_mod
    from modules.proxmox.monitor.state import lxc_name_cache, lxc_state_cache, vm_type_cache

    main_res, router_res = _mock_proxmox_resources()

    with settings.override(proxmox_hosts_json=_complex_hosts_json()):
        proxmox_manager.sync_clients()
        orig_names = dict(lxc_name_cache)
        orig_states = dict(lxc_state_cache)
        orig_types = dict(vm_type_cache)
        try:
            c_main = proxmox_manager.get_client("pve-main")
            c_router = proxmox_manager.get_client("pve-router")
            c_main.proxmox = MagicMock()
            c_router.proxmox = MagicMock()
            c_main.proxmox.cluster.resources.get.return_value = main_res
            c_router.proxmox.cluster.resources.get.return_value = router_res

            # 1. Proxmox VM list & control keyboard expose QEMU VMs + IPS Whitelist button
            node_ref = proxmox_manager.make_node_ref("pve-router", "pve-router")
            vms_kb = _build_vms_keyboard(node_ref, router_res)
            vm_cbs = {btn.callback_data: btn.text for row in vms_kb.inline_keyboard for btn in row}
            assert f"vm_{node_ref}_100_qemu" in vm_cbs
            assert f"vm_{node_ref}_101_qemu" in vm_cbs
            assert "101: mihomo" in vm_cbs[f"vm_{node_ref}_101_qemu"]

            mihomo_ctrl_kb = get_vm_control_keyboard(node_ref, "101", "qemu", is_running=True)
            mihomo_ctrl_cbs = [btn.callback_data for row in mihomo_ctrl_kb.inline_keyboard for btn in row]
            assert "wl_view:vm@pve-router@101" in mihomo_ctrl_cbs

            # 2. Ban Center / Proxmox key isolation between LXC and QEMU
            assert proxmox_manager.parse_lxc_node_key("vm@pve-router@101") is None
            assert proxmox_manager.parse_vm_node_key("vm@pve-router@101") == ("pve-router", 101)
            assert get_target_label("vm@pve-router@101") == "[pve-router] VM 101"

            # 3. Whitelist menu includes QEMU VMs without duplicating cached entries
            with spectre_manager.override_panels({}):
                with patch("handlers.whitelist.get_node_whitelists", AsyncMock(return_value={})):
                    wl_kb = await get_node_selection_keyboard()
            wl_map = {btn.callback_data: btn.text for row in wl_kb.inline_keyboard for btn in row}
            assert "wl_view:vm@pve-router@100" in wl_map
            assert "wl_view:vm@pve-router@101" in wl_map
            assert "wl_view:lxc@pve-router@102" in wl_map
            assert "wl_view:lxc_102" in wl_map
            assert "mihomo" in wl_map["wl_view:vm@pve-router@101"]
            assert "opnsense" in wl_map["wl_view:vm@pve-router@100"]

            # 4. Resource monitor polls QEMU VMs, handles disk=0 safely, and alerts on VM stop
            c_main.get_nodes = MagicMock(return_value=[{"node": "pve-main", "status": "online"}])
            c_router.get_nodes = MagicMock(return_value=[{"node": "pve-router", "status": "online"}])
            c_main.get_vms = MagicMock(return_value=main_res)
            c_router.get_vms = MagicMock(return_value=router_res)

            def _status_router(node_name, vmid, is_lxc=True):
                if int(vmid) == 101:
                    assert is_lxc is False
                return {"cpu": 0.15, "mem": 512 * 1024**2, "maxmem": 2 * 1024**3, "disk": 0, "maxdisk": 0}

            c_main.get_vm_status = MagicMock(
                return_value={"cpu": 0.10, "mem": 256 * 1024**2, "maxmem": 1024**3, "disk": 1024**3, "maxdisk": 10 * 1024**3}
            )
            c_router.get_vm_status = MagicMock(side_effect=_status_router)

            lxc_name_cache.clear()
            lxc_state_cache.clear()
            vm_type_cache.clear()
            res_mod.lxc_high_load_start.clear()
            res_mod.lxc_alert_throttle.clear()

            sent_alerts = []

            async def _capture_alert(msg, **kwargs):
                sent_alerts.append(msg)

            ensure_rules = AsyncMock(return_value=True)
            with patch.object(res_mod, "send_alert_to_admins", side_effect=_capture_alert), \
                 patch.object(res_mod, "ensure_vpn_container_rules_async", ensure_rules):
                # First poll establishes baseline (no disk=0 false alert)
                await res_mod.poll_proxmox_resources_once()
                assert sent_alerts == []
                assert vm_type_cache[proxmox_manager.state_key("pve-router", 101)] == "qemu"
                assert "VM 101" in get_node_label("vm@pve-router@101")

                # Re-opening whitelist uses vm_type_cache without creating LXC 101 duplicate
                with spectre_manager.override_panels({}):
                    with patch("handlers.whitelist.get_node_whitelists", AsyncMock(return_value={})):
                        wl_kb_after = await get_node_selection_keyboard()
                wl_cbs_after = [btn.callback_data for row in wl_kb_after.inline_keyboard for btn in row]
                assert "wl_view:lxc@pve-router@101" not in wl_cbs_after
                assert wl_cbs_after.count("wl_view:vm@pve-router@101") == 1

                # Simulate Mihomo QEMU VM stopping
                router_res[1] = {**router_res[1], "status": "stopped"}
                await res_mod.poll_proxmox_resources_once()

            assert ensure_rules.await_count == 0
            assert len(sent_alerts) == 1
            assert "mihomo" in sent_alerts[0]
            assert "101" in sent_alerts[0]
        finally:
            lxc_name_cache.clear()
            lxc_name_cache.update(orig_names)
            lxc_state_cache.clear()
            lxc_state_cache.update(orig_states)
            vm_type_cache.clear()
            vm_type_cache.update(orig_types)
            proxmox_manager.sync_clients()


@pytest.mark.asyncio
async def test_cascaded_investigation_remote_pve102_collision_sentinel_docker_and_fakeip_dns(monkeypatch):
    """
    Tests user's real cascade topology:
    Phone (192.168.1.115) -> OPNsense -> Mihomo VM (198.18.x.x Fake-IP / domain) ->
    Remote pve-router LXC 102 (Docker container `sentinel-panel`, sharing VMID 102 with pve-main!) ->
    Exit VPS (213.176.77.170) seeing resolved target IP 127.0.0.1:22 (`localhost`).
    """
    recent_remote_traffic_alerts.clear()
    active_investigations.clear()
    monkeypatch.setattr("core.db.log_ips_incident", AsyncMock(return_value=True))

    now_xray = time.strftime("%Y/%m/%d %H:%M:%S")
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ")

    main_panel_db = {
        "clients": {"local_innocent@vpn": {"enable": 1}},
        "outbounds": [],
    }
    router_panel_db = {
        "clients": {"phone_115@vpn": {"enable": 1}},
        "outbounds": [
            {
                "tag": "out-vps-213",
                "remark": "Exit-VPS-Waicore",
                "protocol": "vless",
                "settings": {"vnext": [{"address": "213.176.77.170", "port": 443}]},
            }
        ],
    }
    vps_panel_db = {
        "clients": {"mihomo_transit_vps@vpn": {"enable": 1}},
        "outbounds": [{"tag": "direct", "remark": "Direct", "protocol": "freedom"}],
    }

    def _make_req(db, is_vps=False, hy_log=""):
        async def _req(method, path, data=None, params=None):
            if path in ("/api/routing/outbounds", "/api/outbounds"):
                return True, {"success": True, "obj": db["outbounds"]}
            if path == "/api/security/disable-client":
                email = (data or {}).get("email")
                if email in db["clients"]:
                    db["clients"][email]["enable"] = 0
                    return True, {"success": True, "msg": f"Disabled {email}"}
                return True, {"success": False, "msg": "Client not found"}
            if path == "/api/security/enable-client":
                email = (data or {}).get("email")
                if email in db["clients"]:
                    db["clients"][email]["enable"] = 1
                    return True, {"success": True, "msg": f"Enabled {email}"}
                return True, {"success": False, "msg": "Client not found"}
            if path == "/api/security/client-by-connection":
                if is_vps:
                    lines = hy_log.splitlines()
                    email = sentinel_core_bridge.find_email_in_hysteria_log(
                        lines, (params or {}).get("dst_ip"), int((params or {}).get("port") or 0), max_age_sec=60
                    )
                    if email:
                        return True, {"success": True, "email": email, "source": "hysteria", "client_ip": "89.110.53.137"}
                return False, {"success": False, "msg": "Force log inspection"}
            return False, {"error": "unhandled"}
        return _req

    vps_hy_log = (
        f'{{"time":"{now_iso}","id":"mihomo_transit_vps@vpn","reqAddr":"127.0.0.1:22","addr":"89.110.53.137:44012"}}\n'
    )
    router_xray_log = (
        f"{now_xray} [info] 192.168.3.2:50122 accepted tcp:localhost:22 "
        f"[vless-mihomo-in >> out-vps-213] email: phone_115@vpn\n"
    )

    p_main_102 = SpectrePanelInstance(
        name="[PVE-Main] Local-102",
        url="http://192.168.1.20:2053",
        token="t1",
        secret_path="ui",
        source_type="lxc",
        identifier="102",
        env_path="/opt/sentinel-panel/config/.env",
        pve_host_id="pve-main",
    )
    p_main_102.request = _make_req(main_panel_db)

    p_router_102 = SpectrePanelInstance(
        name="[PVE-Router] Sentinel-102",
        url="http://192.168.1.30:2053",
        token="t2",
        secret_path="ui",
        source_type="lxc",
        identifier="102",
        env_path="/opt/sentinel-panel/config/.env",
        pve_host_id="pve-router",
    )
    p_router_102.request = _make_req(router_panel_db)

    p_vps = SpectrePanelInstance(
        name="VPS-213.176.77.170",
        url="http://213.176.77.170:2053",
        token="t3",
        secret_path="ui",
        source_type="vps",
        identifier="213.176.77.170",
        env_path="/root/Spectre-panel/config/.env",
    )
    p_vps.request = _make_req(vps_panel_db, is_vps=True, hy_log=vps_hy_log)

    ssh_commands = []

    async def fake_ssh_runner(server, cmd_args, timeout=15.0):
        ssh_commands.append((server, list(cmd_args)))
        cmd_str = " ".join(cmd_args)
        # Only `docker exec sentinel-panel` on pve-router returns the Xray log line!
        if server.get("ip") == "router.proxmox.home" and "docker exec sentinel-panel" in cmd_str and "xray.log" in cmd_str:
            return True, router_xray_log, ""
        return False, "", "not found"

    async def fake_local_exec(cmd, timeout=15.0):
        return 1, b""

    vps_server = {"ip": "213.176.77.170", "user": "bot", "name": "Target VPS"}
    alerts = []

    with settings.override(proxmox_hosts_json=_complex_hosts_json()):
        proxmox_manager.sync_clients()
        orig_provider = spectre_manager._lxc_provider
        orig_runner = spectre_manager._ssh_runner
        try:
            spectre_manager.configure(lxc_provider=proxmox_manager, ssh_runner=fake_ssh_runner)
            with spectre_manager.override_panels(
                {
                    "lxc_pve-main_102": p_main_102,
                    "lxc_pve-router_102": p_router_102,
                    "vps_213.176.77.170": p_vps,
                }
            ):
                # Ensure get_panel_by_vmid distinguishes pve-main:102 from pve-router:102
                assert spectre_manager.get_panel_by_vmid(102, host_id="pve-main") is p_main_102
                assert spectre_manager.get_panel_by_vmid(102, host_id="pve-router") is p_router_102

                with patch.object(spectre_manager, "_run_exec_with_timeout", side_effect=fake_local_exec), \
                     patch("asyncio.sleep", AsyncMock()), \
                     patch("modules.proxmox.monitor.remote.traffic.send_alert_to_admins", AsyncMock(side_effect=lambda m, **kw: alerts.append(m))):
                    await investigate_and_resolve_remote_attack(
                        server=vps_server,
                        dst_ip="127.0.0.1",
                        dpt=22,
                        tunnel_email="mihomo_transit_vps@vpn",
                        proto="TCP",
                        src_ip="203.0.113.10",
                        spt=51000,
                        source="hysteria",
                    )

            assert router_panel_db["clients"]["phone_115@vpn"]["enable"] == 0
            assert main_panel_db["clients"]["local_innocent@vpn"]["enable"] == 1
            assert vps_panel_db["clients"]["mihomo_transit_vps@vpn"]["enable"] == 1
            assert any(
                s.get("ip") == "router.proxmox.home" and "pct" in cmd and "sentinel-panel" in " ".join(cmd)
                for s, cmd in ssh_commands
            )
            assert any("phone_115@vpn" in a and "Exit-VPS-Waicore" in a for a in alerts)
        finally:
            spectre_manager.configure(lxc_provider=orig_provider, ssh_runner=orig_runner)
            proxmox_manager.sync_clients()


@pytest.mark.asyncio
async def test_remote_clash_api_over_ssh_and_domain_metadata_resolution():
    """Verifies LXC Clash API query runs via remote PVE SSH provider and resolves domain metadata."""
    p_router_102 = SpectrePanelInstance(
        name="[PVE-Router] Sentinel-102",
        url="http://192.168.1.30:2053",
        token="t2",
        secret_path="ui",
        source_type="lxc",
        identifier="102",
        env_path="/opt/sentinel-panel/config/.env",
        pve_host_id="pve-router",
    )

    async def fail_req(*args, **kwargs):
        return False, {}

    p_router_102.request = fail_req

    clash_payload = json.dumps(
        {
            "connections": [
                {
                    "metadata": {
                        "host": "fakeip-target.internal.test",
                        "destinationIP": "",
                        "destinationPort": "22",
                        "sourceIP": "192.168.3.2",
                        "inboundUser": "clash_phone@vpn",
                        "inboundTag": "mihomo-singbox",
                    }
                }
            ]
        }
    )

    ssh_calls = []

    async def fake_ssh_runner(server, cmd_args, timeout=15.0):
        ssh_calls.append((server, list(cmd_args)))
        cmd_str = " ".join(cmd_args)
        if "127.0.0.1:9090/connections" in cmd_str:
            return True, clash_payload, ""
        return False, "", ""

    async def forbid_local_exec(cmd, timeout=15.0):
        raise AssertionError(f"Unexpected local pct exec for remote PVE panel: {cmd}")

    fake_addrinfo = [(2, 1, 6, "", ("203.0.113.77", 0))]

    with settings.override(proxmox_hosts_json=_complex_hosts_json()):
        proxmox_manager.sync_clients()
        orig_provider = spectre_manager._lxc_provider
        orig_runner = spectre_manager._ssh_runner
        try:
            spectre_manager.configure(lxc_provider=proxmox_manager, ssh_runner=fake_ssh_runner)
            with spectre_manager.override_panels({"lxc_pve-router_102": p_router_102}):
                with patch.object(spectre_manager, "_run_exec_with_timeout", side_effect=forbid_local_exec), \
                     patch("socket.getaddrinfo", return_value=fake_addrinfo):
                    res = await spectre_manager.get_client_by_connection(
                        client_ip=None,
                        dst_ip="203.0.113.77",
                        port=22,
                        source_type="lxc",
                        source_id="pve-router:102",
                        strict_target_only=True,
                    )

            assert res is not None
            email, panel, source, real_ip, tag = res
            assert email == "clash_phone@vpn"
            assert panel is p_router_102
            assert source == "singbox"
            assert real_ip == "192.168.3.2"
            assert tag == "mihomo-singbox"
            assert any("127.0.0.1:9090/connections" in " ".join(cmd) for _, cmd in ssh_calls)
        finally:
            spectre_manager.configure(lxc_provider=orig_provider, ssh_runner=orig_runner)
            proxmox_manager.sync_clients()


@pytest.mark.asyncio
async def test_manual_upstream_vm_panel_cascade_investigation(monkeypatch):
    """Tests cascade attribution through an upstream manual SPECTRE_PANELS instance on a QEMU VM."""
    recent_remote_traffic_alerts.clear()
    active_investigations.clear()
    monkeypatch.setattr("core.db.log_ips_incident", AsyncMock(return_value=True))

    manual_db = {
        "clients": {"mihomo_vm_user@home": {"enable": 1}},
        "outbounds": [
            {"tag": "out-vps", "remark": "VPS-Direct-Wire", "protocol": "vless", "settings": {"vnext": [{"address": "213.176.77.170", "port": 443}]}}
        ],
    }
    vps_db = {"clients": {"vm_transit@vps": {"enable": 1}}}

    async def manual_req(method, path, data=None, params=None):
        if path == "/api/security/client-by-connection":
            if (params or {}).get("dst_ip") == "203.0.113.88" and str((params or {}).get("port")) == "22":
                return True, {"success": True, "email": "mihomo_vm_user@home", "source": "singbox", "client_ip": "192.168.1.115"}
            return False, {"success": False}
        if path == "/api/security/disable-client":
            manual_db["clients"][(data or {})["email"]]["enable"] = 0
            return True, {"success": True, "msg": "Banned"}
        if path in ("/api/routing/outbounds", "/api/outbounds"):
            return True, {"success": True, "obj": manual_db["outbounds"]}
        return False, {}

    async def vps_req(method, path, data=None, params=None):
        if path == "/api/security/enable-client":
            vps_db["clients"][(data or {})["email"]]["enable"] = 1
            return True, {"success": True, "msg": "Active"}
        return False, {}

    p_manual = SpectrePanelInstance(
        name="Mihomo-VM-Panel",
        url="http://192.168.3.2:2053",
        token="tm",
        secret_path="ui",
        source_type="manual",
        identifier="manual_mihomo",
    )
    p_manual.request = manual_req

    p_vps = SpectrePanelInstance(
        name="VPS-213.176.77.170",
        url="http://213.176.77.170:2053",
        token="tv",
        secret_path="ui",
        source_type="vps",
        identifier="213.176.77.170",
    )
    p_vps.request = vps_req

    with spectre_manager.override_panels({"manual_mihomo": p_manual, "vps_213": p_vps}):
        with patch("asyncio.sleep", AsyncMock()), \
             patch("modules.proxmox.monitor.remote.traffic.send_alert_to_admins", AsyncMock()):
            await investigate_and_resolve_remote_attack(
                server={"ip": "213.176.77.170", "user": "bot", "name": "ExitVPS"},
                dst_ip="203.0.113.88",
                dpt=22,
                tunnel_email="vm_transit@vps",
                proto="TCP",
                src_ip="192.168.3.2",
                spt=44111,
                source="hysteria",
            )

    assert manual_db["clients"]["mihomo_vm_user@home"]["enable"] == 0
    assert vps_db["clients"]["vm_transit@vps"]["enable"] == 1


@pytest.mark.asyncio
async def test_lxc_vpn_local_out_attributes_xray_client_and_deduplicates():
    """Verifies LXC_VPN_LOCAL_OUT (is_local_process=True) triggers Xray/Sing-box attribution."""
    from modules.proxmox.monitor.state import lxc_alert_throttle, recent_local_conns
    from modules.proxmox.monitor.traffic import parser as traffic_parser
    from modules.proxmox.monitor.traffic import watcher as traffic_watcher

    recent_local_conns.clear()
    lxc_alert_throttle.clear()
    with settings.override(
        proxmox_hosts_json=_complex_hosts_json(),
        monitor_lxc_ports_sensitive=[22, 8006],
        ips_lxc_whitelist=[],
    ):
        proxmox_manager.sync_clients()
        try:
            line_local_out = (
                "Dec 26 01:00:00 pve-router kernel: LXC_VPN_LOCAL_OUT_102: "
                "IN= OUT=eth0 SRC=192.168.1.30 DST=203.0.113.50 LEN=60 PROTO=TCP SPT=44556 DPT=22 SYN"
            )
            line_bridge_out = (
                "Dec 26 01:00:00 pve-router kernel: LXC_CONN_OUT: "
                "IN=vmbr0 OUT=vmbr0 PHYSIN=veth102i0 SRC=192.168.1.30 DST=203.0.113.50 LEN=60 PROTO=TCP SPT=44556 DPT=22 SYN"
            )

            parsed_local = traffic_watcher.parse_iptables_line(line_local_out, host_id="pve-router")
            assert parsed_local is not None and parsed_local["is_local_process"] is True and parsed_local["vmid"] == 102

            find_email = AsyncMock(return_value=("local_proc_culprit@vpn", "vless-in"))
            disable_mock = AsyncMock(return_value=[("PVE-Router-102", True, "Blocked")])
            send_mock = AsyncMock()
            exec_lxc_mock = AsyncMock(return_value=(True, "", ""))

            with patch.object(traffic_watcher, "is_vpn_vmid", return_value=True), \
                 patch.object(traffic_parser, "is_vpn_vmid", return_value=True), \
                 patch.object(traffic_parser, "get_trusted_vpn_vmids_sync", return_value=[102]), \
                 patch.object(traffic_watcher, "find_xray_client_email", find_email), \
                 patch.object(traffic_watcher, "get_and_kill_local_or_lxc_process", AsyncMock(return_value=("xray", "WHITELISTED"))), \
                 patch.object(traffic_watcher, "_is_local_bot_traffic", AsyncMock(return_value=False)), \
                 patch("modules.proxmox.monitor.traffic.watcher.proxmox_manager.exec_lxc", exec_lxc_mock), \
                 patch("core.spectre_client.spectre_manager.disable_client_everywhere", disable_mock), \
                 patch("core.db.is_whitelisted", AsyncMock(return_value=False)), \
                 patch("modules.proxmox.monitor.traffic.watcher.send_alert_to_admins", send_mock), \
                 patch("core.db.log_ips_incident", AsyncMock()):
                await traffic_watcher.handle_traffic_log_line(line_local_out, host_id="pve-router")
                # Follow-up forward LXC_CONN_OUT for same socket must be deduplicated cleanly
                await traffic_watcher.handle_traffic_log_line(line_bridge_out, host_id="pve-router")

            find_email.assert_awaited_once()
            disable_mock.assert_awaited_once_with("local_proc_culprit@vpn")
            assert send_mock.await_count == 1
        finally:
            recent_local_conns.clear()
            lxc_alert_throttle.clear()
            proxmox_manager.sync_clients()


@pytest.mark.asyncio
async def test_router_helpers_resolve_hostnames_to_ips():
    """Verifies router helper matches router.proxmox.home / main.proxmox.home / opnsense.home IPs."""
    from modules.router.monitor import helpers as router_helpers

    router_helpers._HOST_DNS_CACHE.clear()
    dns_map = {
        "opnsense.home": [(2, 1, 6, "", ("192.168.1.1", 0))],
        "router.proxmox.home": [(2, 1, 6, "", ("192.168.1.4", 0))],
        "main.proxmox.home": [(2, 1, 6, "", ("192.168.1.5", 0))],
    }

    with settings.override(
        proxmox_hosts_json=_complex_hosts_json(),
        router_type="opnsense",
        router_ssh_host="opnsense.home",
        router_ssh_port=22,
        opnsense_api_url="https://opnsense.home:443",
        remote_server_ip="213.176.77.170",
    ):
        with patch("modules.router.monitor.helpers.socket.getaddrinfo", side_effect=lambda h, *_: dns_map.get(h, [])), \
             patch("modules.router.monitor.helpers.get_host_local_ips", return_value={"192.168.1.5"}), \
             patch("core.sys_utils.get_bot_public_ip", AsyncMock(return_value="89.110.53.137")):
            # Bot (192.168.1.5) querying OPNsense API via resolved IP 192.168.1.1:443
            assert await router_helpers.check_is_bot_or_admin("192.168.1.5", 50001, dst_host="192.168.1.1", dst_port=443) is True
            # Bot (192.168.1.5) connecting SSH to pve-router via resolved IP 192.168.1.4:22
            assert await router_helpers.check_is_bot_or_admin("192.168.1.5", 50002, dst_host="192.168.1.4", dst_port=22) is True
            # Untrusted LAN device hitting router.proxmox.home:8006 is NOT exempted
            with patch("modules.router.monitor.helpers.is_local_bot_process", AsyncMock(return_value=False)):
                assert await router_helpers.check_is_bot_or_admin("192.168.1.115", 50003, dst_host="192.168.1.4", dst_port=8006) is False


@pytest.mark.asyncio
async def test_bot_pve_ecdsa_ssh_login_close_and_traffic_suppressed_while_intruder_alerts(tmp_path):
    """
    Verifies bot SSH sessions from controller (192.168.1.5) to remote PVE (bot user + ECDSA key)
    are suppressed across SSH Access Report, SSH Session Close, and HOST_CONN :22 alerts,
    while wrong-key or root logins from 192.168.1.5 still trigger alerts.
    """
    import asyncssh
    from core import remote_ssh
    from core.runtime_state import is_recent_bot_port, recent_bot_ports
    from modules.proxmox.monitor import auth as pve_auth
    from modules.proxmox.monitor.state import lxc_auth_history, lxc_traffic_history
    from modules.proxmox.monitor.traffic import watcher as traffic_watcher

    key_obj = asyncssh.generate_private_key("ecdsa-sha2-nistp256")
    key_path = tmp_path / "id_rsa_pve_router"
    key_path.write_bytes(key_obj.export_private_key())
    bot_fp = key_obj.get_fingerprint("sha256")

    hosts_json = json.dumps(
        [
            {
                "id": "pve-main",
                "name": "PVE-Main",
                "host": "192.168.1.5:8006",
                "user": "root@pam",
                "token_id": "root@pam!bot",
                "token_secret": "sec-main",
                "verify_ssl": False,
                "is_local": True,
            },
            {
                "id": "pve-router",
                "name": "PVE-Router",
                "host": "192.168.1.4:8006",
                "user": "root@pam",
                "token_id": "root@pam!bot",
                "token_secret": "sec-router",
                "verify_ssl": False,
                "is_local": False,
                "ssh_host": "192.168.1.4",
                "ssh_port": 22,
                "ssh_user": "bot",
                "ssh_key": str(key_path),
            },
        ]
    )

    pve_auth._suppressed_bot_ssh_sessions.clear()
    pve_auth._alerted_ssh_sessions.clear()
    pve_auth.recent_closed_events.clear()
    recent_bot_ports.clear()
    remote_ssh._KEY_FP_CACHE.clear()
    sentinel_core_bridge.reset_auth_scope("pve-router:0")

    with settings.override(proxmox_hosts_json=hosts_json, proxmox_host="192.168.1.5:8006", trusted_admin_ips=[]):
        proxmox_manager.sync_clients()
        try:
            s_key = proxmox_manager.state_key("pve-router", 0)
            lxc_auth_history[s_key].clear()
            lxc_traffic_history[s_key].clear()

            bot_login = (
                f"Dec 26 01:30:21 proxmox sshd-session[118124]: "
                f"Accepted publickey for bot from 192.168.1.5 port 35882 ssh2: ECDSA {bot_fp}"
            )
            bot_close = (
                "Dec 26 01:30:21 proxmox sshd-session[118138]: "
                "Disconnected from user bot 192.168.1.5 port 35882"
            )
            bad_key_login = (
                "Dec 26 01:30:25 proxmox sshd-session[118150]: "
                "Accepted publickey for bot from 192.168.1.5 port 44444 ssh2: ECDSA SHA256:WrongIntruderKey123"
            )
            bad_key_close = (
                "Dec 26 01:30:25 proxmox sshd-session[118155]: "
                "Disconnected from user bot 192.168.1.5 port 44444"
            )
            root_login = (
                f"Dec 26 01:30:30 proxmox sshd-session[118160]: "
                f"Accepted publickey for root from 192.168.1.5 port 44445 ssh2: ECDSA {bot_fp}"
            )

            auth_alerts = AsyncMock()
            traffic_alerts = AsyncMock()
            with patch("core.sys_utils.get_local_machine_ips", return_value={"127.0.0.1", "192.168.1.5"}), \
                 patch("modules.proxmox.monitor.auth.send_alert_to_admins", auth_alerts), \
                 patch("modules.proxmox.monitor.traffic.watcher.send_alert_to_admins", traffic_alerts), \
                 patch("core.db.is_whitelisted", AsyncMock(return_value=False)), \
                 patch("core.sys_utils.is_local_bot_process", AsyncMock(return_value=False)):
                # 1. Legitimate bot SSH login + close are suppressed and port 35882 is recorded
                await pve_auth.handle_auth_log_line(bot_login, 0, host_id="pve-router")
                await pve_auth.handle_auth_log_line(bot_close, 0, host_id="pve-router")
                auth_alerts.assert_not_awaited()
                assert is_recent_bot_port(35882) is True

                # 2. Matching HOST_CONN IN port 22 on PVE-Router is ignored as bot traffic
                host_conn_bot = (
                    "Dec 26 01:30:21 proxmox kernel: HOST_CONN: "
                    "IN=vmbr0 OUT= SRC=192.168.1.5 DST=192.168.1.4 LEN=60 PROTO=TCP SPT=35882 DPT=22"
                )
                await traffic_watcher.handle_traffic_log_line(host_conn_bot, host_id="pve-router")
                traffic_alerts.assert_not_awaited()

                # 3. Wrong SSH key as bot from 192.168.1.5 still fires BOTH login & close alerts
                sentinel_core_bridge.reset_auth_scope("pve-router:0")
                await pve_auth.handle_auth_log_line(bad_key_login, 0, host_id="pve-router")
                await pve_auth.handle_auth_log_line(bad_key_close, 0, host_id="pve-router")
                assert auth_alerts.await_count == 2

                # 4. Login as root from 192.168.1.5 still fires alert
                await pve_auth.handle_auth_log_line(root_login, 0, host_id="pve-router")
                assert auth_alerts.await_count == 3
        finally:
            pve_auth._suppressed_bot_ssh_sessions.clear()
            pve_auth._alerted_ssh_sessions.clear()
            pve_auth.recent_closed_events.clear()
            recent_bot_ports.clear()
            remote_ssh._KEY_FP_CACHE.clear()
            proxmox_manager.sync_clients()


@pytest.mark.asyncio
async def test_logtailer_tracks_ssh_subprocess_socket_port():
    """Verifies LogTailer._track_ssh_proc_ports registers ssh child TCP sockets into recent_bot_ports."""
    from core.runtime_state import is_recent_bot_port, recent_bot_ports
    from modules.proxmox.monitor.utils import LogTailer

    recent_bot_ports.clear()
    fake_proc = MagicMock()
    fake_proc.pid = 424242
    fake_proc.returncode = None

    with patch("core.sys_utils.get_process_socket_inodes", return_value={"998877"}), \
         patch("core.sys_utils.parse_tcp_file", return_value=[(60798, "192.168.1.4", 22, "998877")]):
        await LogTailer._track_ssh_proc_ports(fake_proc)

    assert is_recent_bot_port(60798) is True
    recent_bot_ports.clear()


@pytest.mark.asyncio
async def test_auth_monitor_skips_qemu_vms_and_ping_fallback_suppresses_ssh_probe():
    """
    Verifies monitor_lxc_auth never spawns `pct exec` tailers for QEMU VMs (100/101),
    tracks LogTailer.finished_at accurately for backoff, and suppresses HOST_CONN :22 probes
    from ping_host (both with local_port and old-binary ping fallback).
    """
    from core import runtime_state, sentinel_core_bridge
    from modules.proxmox.monitor import auth as pve_auth
    from modules.proxmox.monitor.state import auth_tailers, lxc_state_cache, vm_type_cache
    from modules.proxmox.monitor.traffic import watcher as traffic_watcher
    from modules.proxmox.monitor.utils import LogTailer

    with settings.override(proxmox_hosts_json=_complex_hosts_json(), proxmox_host="192.168.1.5:8006"):
        proxmox_manager.sync_clients()
        orig_states = dict(lxc_state_cache)
        orig_types = dict(vm_type_cache)
        orig_tailers = dict(auth_tailers)
        try:
            lxc_state_cache.clear()
            vm_type_cache.clear()
            auth_tailers.clear()
            runtime_state.recent_bot_ports.clear()
            runtime_state._recent_bot_pings.clear()

            # Simulate resources.py populating QEMU 100/101 + LXC 102 on pve-router
            k100 = proxmox_manager.state_key("pve-router", 100)
            k101 = proxmox_manager.state_key("pve-router", 101)
            k102 = proxmox_manager.state_key("pve-router", 102)
            lxc_state_cache[k100] = "running"
            lxc_state_cache[k101] = "running"
            lxc_state_cache[k102] = "running"
            vm_type_cache[k100] = "qemu"
            vm_type_cache[k101] = "qemu"
            vm_type_cache[k102] = "lxc"

            started_sources = []

            class FakeTailer:
                def __init__(self, source, callback, vmid, host_id="local", host_label=None):
                    self.source = source
                    self.vmid = vmid
                    self.host_id = host_id
                    self.started_at = 0.0
                    self.finished_at = 0.0
                    self.task = MagicMock()
                    self.task.done.return_value = False

                async def start(self):
                    started_sources.append((self.host_id, self.vmid, self.source))

                async def stop(self):
                    pass

            with patch.object(pve_auth, "LogTailer", FakeTailer), \
                 patch.object(pve_auth, "is_ssh_port_open", AsyncMock(return_value=True)), \
                 patch("modules.proxmox.monitor.auth.os.path.exists", return_value=False), \
                 patch("modules.proxmox.monitor.auth.asyncio.sleep", side_effect=asyncio.CancelledError):
                with pytest.raises(asyncio.CancelledError):
                    await pve_auth.monitor_lxc_auth()

            # Must NOT start tailers for QEMU 100 or 101; only LXC 102 (plus host 0 & pvedaemon)
            router_vmids_started = {vmid for hid, vmid, _ in started_sources if hid == "pve-router"}
            assert 100 not in router_vmids_started
            assert 101 not in router_vmids_started
            assert 102 in router_vmids_started

            # Test LogTailer finished_at recording on rapid failure
            lt = LogTailer(["nonexistent_binary_for_test"], AsyncMock())
            await lt.start()
            await lt.task
            assert lt.finished_at >= lt.started_at
            assert (lt.finished_at - lt.started_at) < 5.0

            # Test ping_host -> _is_local_bot_traffic suppression (even without local_port in old .so)
            remote_client = proxmox_manager.get_client("pve-router")
            with patch("core.sentinel_core_bridge._ffi_call_json", return_value={"success": True, "latencyMs": 1.2}), \
                 patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("192.168.1.4", 0))]), \
                 patch.object(traffic_watcher, "_resolve_host_ips_cached", lambda h: {"192.168.1.4"} if "router.proxmox.home" in str(h) else {"192.168.1.5"}), \
                 patch("core.sys_utils.get_local_machine_ips", return_value={"127.0.0.1", "192.168.1.5"}), \
                 patch("core.sys_utils.is_local_bot_process", AsyncMock(return_value=False)):
                res = sentinel_core_bridge.ping_host("router.proxmox.home", 22, 1500)
                assert res["success"] is True
                assert await traffic_watcher._is_local_bot_traffic(
                    remote_client, "pve-router", 0, "IN", "192.168.1.5", "192.168.1.4", 49123, 22
                ) is True
                # Unrelated port 8006 on 192.168.1.4 must NOT be exempted by a port 22 ping
                assert await traffic_watcher._is_local_bot_traffic(
                    remote_client, "pve-router", 0, "IN", "192.168.1.5", "192.168.1.4", 49124, 8006
                ) is False
        finally:
            lxc_state_cache.clear()
            lxc_state_cache.update(orig_states)
            vm_type_cache.clear()
            vm_type_cache.update(orig_types)
            auth_tailers.clear()
            auth_tailers.update(orig_tailers)
            runtime_state.recent_bot_ports.clear()
            runtime_state._recent_bot_pings.clear()
            proxmox_manager.sync_clients()
