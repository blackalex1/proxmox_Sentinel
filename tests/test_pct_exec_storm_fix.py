import datetime
import json
import time
from unittest.mock import AsyncMock, patch

import pytest

from core.config import settings
from core.spectre_client import SpectrePanelInstance, spectre_manager
from core.spectre_client.manager import SpectreClientManager
from modules.proxmox.api import proxmox_manager
from modules.proxmox.monitor.state import (
    lxc_alert_throttle,
    lxc_name_cache,
    lxc_traffic_history,
    recent_local_conns,
)
from modules.proxmox.monitor.traffic import vpn as traffic_vpn
from modules.proxmox.monitor.traffic import watcher as traffic_watcher


def _two_pve_hosts_json() -> str:
    return json.dumps(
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
                "ssh_key": "/tmp/fake_key",
            },
        ]
    )


@pytest.mark.asyncio
async def test_watcher_throttles_before_kill_and_caches_whitelisted_lxc_process():
    recent_local_conns.clear()
    lxc_alert_throttle.clear()
    lxc_traffic_history.clear()
    traffic_watcher._SENSITIVE_PROC_CACHE.clear()

    with settings.override(
        proxmox_hosts_json=_two_pve_hosts_json(),
        monitor_lxc_ports_sensitive=[22, 8006],
        ips_lxc_whitelist=[],
    ):
        proxmox_manager.sync_clients()
        try:
            s_key_102 = proxmox_manager.state_key("pve-router", 102)
            lxc_name_cache[s_key_102] = "sentinel-panel"

            killer_mock = AsyncMock(return_value=("sing-box", "WHITELISTED"))
            find_email_mock = AsyncMock(return_value=(None, None))
            send_mock = AsyncMock()

            with patch.object(traffic_watcher, "is_vpn_vmid", return_value=True), \
                 patch.object(traffic_watcher, "classify_connection", return_value=("CRITICAL", "Sensitive port", "Outbound connection to 8006")), \
                 patch.object(traffic_watcher, "_is_local_bot_traffic", AsyncMock(return_value=False)), \
                 patch.object(traffic_watcher, "get_and_kill_local_or_lxc_process", killer_mock), \
                 patch.object(traffic_watcher, "find_real_vpn_client_ip_for_host", AsyncMock(return_value=None)), \
                 patch.object(traffic_watcher, "find_xray_client_email", find_email_mock), \
                 patch.object(traffic_watcher, "send_alert_to_admins", send_mock), \
                 patch("core.db.is_whitelisted", AsyncMock(return_value=False)):
                # 1) Burst of 15 events to same dst:8006 with varying ephemeral spt -> throttled after 1st
                for idx in range(15):
                    line = (
                        f"Dec 31 12:00:{idx:02d} pve-router kernel: LXC_CONN_OUT: "
                        f"IN=vmbr0 OUT=vmbr0 PHYSIN=veth102i0 SRC=192.168.1.30 DST=192.168.1.5 "
                        f"LEN=60 PROTO=TCP SPT={41000 + idx} DPT=8006"
                    )
                    await traffic_watcher.handle_traffic_log_line(line, host_id="pve-router")

                assert killer_mock.await_count == 1
                assert find_email_mock.await_count == 1
                assert send_mock.await_count == 1

                # 2) Different dst on same sensitive port 8006 (passes throttle) -> cached WHITELISTED reused (0 extra ss calls)
                line_other_dst = (
                    "Dec 31 12:00:20 pve-router kernel: LXC_CONN_OUT: "
                    "IN=vmbr0 OUT=vmbr0 PHYSIN=veth102i0 SRC=192.168.1.30 DST=192.168.1.6 "
                    "LEN=60 PROTO=TCP SPT=42000 DPT=8006"
                )
                await traffic_watcher.handle_traffic_log_line(line_other_dst, host_id="pve-router")
                assert killer_mock.await_count == 1
                assert find_email_mock.await_count == 2
                assert send_mock.await_count == 2
                assert "sing-box" in send_mock.call_args_list[1].args[0]

                # 3) Different sensitive port 22 on same panel LXC is NOT suppressed and kills rogue process
                killer_mock.return_value = ("nc", "7777")
                line_port22 = (
                    "Dec 31 12:00:25 pve-router kernel: LXC_CONN_OUT: "
                    "IN=vmbr0 OUT=vmbr0 PHYSIN=veth102i0 SRC=192.168.1.30 DST=192.168.1.5 "
                    "LEN=60 PROTO=TCP SPT=43000 DPT=22"
                )
                await traffic_watcher.handle_traffic_log_line(line_port22, host_id="pve-router")
                assert killer_mock.await_count == 2

            # 4) Non-panel container: numeric kills are never cached, repeated WHITELISTED (2x) caches on 3rd call
            lxc_alert_throttle.clear()
            killer_non_panel = AsyncMock(return_value=("ssh", "5555"))
            with patch.object(traffic_watcher, "is_vpn_vmid", return_value=False), \
                 patch.object(traffic_watcher, "classify_connection", return_value=("CRITICAL", "Sensitive port", "Outbound connection")), \
                 patch.object(traffic_watcher, "_is_local_bot_traffic", AsyncMock(return_value=False)), \
                 patch.object(traffic_watcher, "get_and_kill_local_or_lxc_process", killer_non_panel), \
                 patch.object(traffic_watcher, "send_alert_to_admins", AsyncMock()), \
                 patch("core.db.is_whitelisted", AsyncMock(return_value=False)), \
                 patch("core.spectre_client.spectre_manager.get_panel_by_vmid", return_value=None):
                for idx, dst_ip in enumerate(("192.0.2.1", "192.0.2.2")):
                    await traffic_watcher.handle_traffic_log_line(
                        f"Dec 31 12:01:0{idx} pve-router kernel: LXC_CONN_OUT: IN=vmbr0 OUT=vmbr0 PHYSIN=veth105i0 SRC=10.0.0.5 DST={dst_ip} LEN=60 PROTO=TCP SPT={44000 + idx} DPT=22",
                        host_id="pve-router",
                    )
                assert killer_non_panel.await_count == 2

                killer_non_panel.reset_mock()
                killer_non_panel.return_value = ("xray", "WHITELISTED")
                for idx, dst_ip in enumerate(("192.0.2.10", "192.0.2.11", "192.0.2.12")):
                    await traffic_watcher.handle_traffic_log_line(
                        f"Dec 31 12:02:0{idx} pve-router kernel: LXC_CONN_OUT: IN=vmbr0 OUT=vmbr0 PHYSIN=veth105i0 SRC=10.0.0.5 DST={dst_ip} LEN=60 PROTO=TCP SPT={45000 + idx} DPT=8006",
                        host_id="pve-router",
                    )
                assert killer_non_panel.await_count == 2
        finally:
            recent_local_conns.clear()
            lxc_alert_throttle.clear()
            lxc_traffic_history.clear()
            traffic_watcher._SENSITIVE_PROC_CACHE.clear()
            proxmox_manager.sync_clients()


@pytest.mark.asyncio
async def test_find_xray_client_email_uses_strict_target_only():
    p_router_102 = SpectrePanelInstance(
        name="Router-102",
        url="http://192.168.1.30:2053",
        token="t1",
        secret_path="ui",
        source_type="lxc",
        identifier="102",
        pve_host_id="pve-router",
    )
    p_main_107 = SpectrePanelInstance(
        name="Main-107",
        url="http://192.168.1.20:2053",
        token="t2",
        secret_path="ui",
        source_type="lxc",
        identifier="107",
        pve_host_id="pve-main",
    )
    p_vps = SpectrePanelInstance(
        name="Exit-VPS",
        url="http://203.0.113.10:2053",
        token="t3",
        secret_path="ui",
        source_type="vps",
        identifier="203.0.113.10",
    )

    queried_panels = []

    async def fake_panel_lookup(panel, client_ip, dst_ip, port, *, use_cache=True):
        queried_panels.append(panel)
        return None

    with settings.override(proxmox_hosts_json=_two_pve_hosts_json()):
        proxmox_manager.sync_clients()
        orig_provider = spectre_manager._lxc_provider
        try:
            spectre_manager.configure(lxc_provider=proxmox_manager)
            with spectre_manager.override_panels(
                {
                    "pve_pve-router_lxc_102": p_router_102,
                    "lxc_107": p_main_107,
                    "vps_203.0.113.10": p_vps,
                }
            ):
                with patch.object(spectre_manager, "_get_client_from_panel_logs", side_effect=fake_panel_lookup):
                    res_102 = await traffic_vpn.find_xray_client_email(
                        vmid=102,
                        dst_ip="192.168.1.5",
                        dpt=8006,
                        client_ip="192.168.1.50",
                        host_id="pve-router",
                    )
                    assert res_102 == (None, None)
                    assert queried_panels == [p_router_102]

                    queried_panels.clear()
                    res_missing = await traffic_vpn.find_xray_client_email(
                        vmid=199,
                        dst_ip="192.168.1.5",
                        dpt=8006,
                        client_ip=None,
                        host_id="pve-router",
                    )
                    assert res_missing == (None, None)
                    assert queried_panels == []
        finally:
            spectre_manager.configure(lxc_provider=orig_provider)
            proxmox_manager.sync_clients()


@pytest.mark.asyncio
async def test_spectre_manager_clash_first_probe_cache_and_lookup_cache():
    with settings.override(proxmox_hosts_json=_two_pve_hosts_json()):
        proxmox_manager.sync_clients()
        try:
            # A) Clash API queried BEFORE file/journalctl probing
            p_clash = SpectrePanelInstance(
                name="[PVE-Router] Sentinel-102",
                url="http://192.168.1.30:2053",
                token="t1",
                secret_path="ui",
                source_type="lxc",
                identifier="102",
                env_path="/opt/sentinel-panel/config/.env",
                pve_host_id="pve-router",
            )
            p_clash.request = AsyncMock(return_value=(False, {"success": False}))

            clash_hit_payload = json.dumps(
                {
                    "connections": [
                        {
                            "metadata": {
                                "destinationIP": "192.168.1.5",
                                "destinationPort": "8006",
                                "sourceIP": "192.168.1.77",
                                "inboundUser": "clash_user@vpn",
                                "inboundTag": "vless-reality",
                            }
                        }
                    ]
                }
            )
            ssh_cmds = []

            async def fake_ssh_clash_hit(server, cmd_args, timeout=15.0):
                cmd_str = " ".join(cmd_args)
                ssh_cmds.append(cmd_str)
                if "127.0.0.1:9090/connections" in cmd_str:
                    return True, clash_hit_payload, ""
                return False, "", ""

            mgr = SpectreClientManager()
            mgr.configure(lxc_provider=proxmox_manager, ssh_runner=fake_ssh_clash_hit)
            mgr.set_panels({"pve_pve-router_lxc_102": p_clash})

            res = await mgr.get_client_by_connection(
                client_ip=None,
                dst_ip="192.168.1.5",
                port=8006,
                source_type="lxc",
                source_id="pve-router:102",
                strict_target_only=True,
            )
            assert res is not None
            assert res[0] == "clash_user@vpn"
            assert len(ssh_cmds) == 1
            assert "127.0.0.1:9090/connections" in ssh_cmds[0]

            # B) Clash API miss (no inboundUser) + single LXC probe discovers no files/units + short-lived lookup cache
            p_empty = SpectrePanelInstance(
                name="[PVE-Router] Sentinel-102",
                url="http://192.168.1.30:2053",
                token="t1",
                secret_path="ui",
                source_type="lxc",
                identifier="102",
                env_path="/opt/sentinel-panel/config/.env",
                pve_host_id="pve-router",
            )
            p_empty.request = AsyncMock(return_value=(False, {"success": False}))

            clash_no_user = json.dumps(
                {"connections": [{"metadata": {"destinationIP": "192.168.1.5", "destinationPort": "8006"}}]}
            )
            ssh_cmds_b = []

            async def fake_ssh_probe_empty(server, cmd_args, timeout=15.0):
                cmd_str = " ".join(cmd_args)
                ssh_cmds_b.append(cmd_str)
                if "127.0.0.1:9090/connections" in cmd_str:
                    return True, clash_no_user, ""
                if "__SENTINEL_PROBE_V1__" in cmd_str:
                    return True, "__SENTINEL_PROBE_V1__\nD:sentinel-panel\n", ""
                return False, "", "unexpected fallback"

            mgr.configure(lxc_provider=proxmox_manager, ssh_runner=fake_ssh_probe_empty)
            mgr.set_panels({"pve_pve-router_lxc_102": p_empty})

            assert await mgr._get_client_from_panel_logs(p_empty, None, "192.168.1.5", 8006) is None
            assert len(ssh_cmds_b) == 2
            assert "127.0.0.1:9090/connections" in ssh_cmds_b[0]
            assert "__SENTINEL_PROBE_V1__" in ssh_cmds_b[1]
            assert not any(
                " -- tail " in c or "docker exec sentinel-panel tail" in c or " -- journalctl " in c
                for c in ssh_cmds_b
            )

            # Repeat exact lookup -> served from short-lived client_lookup cache (0 SSH, 0 HTTP)
            api_calls_before = p_empty.request.await_count
            assert await mgr._get_client_from_panel_logs(p_empty, None, "192.168.1.5", 8006) is None
            assert len(ssh_cmds_b) == 2
            assert p_empty.request.await_count == api_calls_before

            # Different dst_ip -> uses cached lxc_probe & clash_snapshot (0 extra SSH commands within 2s)
            assert await mgr._get_client_from_panel_logs(p_empty, None, "192.168.1.99", 8006) is None
            assert len(ssh_cmds_b) == 2

            # C) Probe finds /app/bin/xray.log inside sentinel-panel -> reads ONLY that file with tail -n 500
            p_file = SpectrePanelInstance(
                name="[PVE-Router] Sentinel-102",
                url="http://192.168.1.30:2053",
                token="t1",
                secret_path="ui",
                source_type="lxc",
                identifier="102",
                env_path="/opt/sentinel-panel/config/.env",
                pve_host_id="pve-router",
            )
            p_file.request = AsyncMock(return_value=(False, {"success": False}))
            now_xray = datetime.datetime.now().strftime("%Y/%m/%d %H:%M:%S")
            ssh_cmds_c = []

            async def fake_ssh_probe_file(server, cmd_args, timeout=15.0):
                cmd_str = " ".join(cmd_args)
                ssh_cmds_c.append(cmd_str)
                if "__SENTINEL_PROBE_V1__" in cmd_str:
                    return True, "__SENTINEL_PROBE_V1__\nD:sentinel-panel\nF:/app/bin/xray.log\n", ""
                if "docker exec sentinel-panel tail -n 500 /app/bin/xray.log" in cmd_str:
                    return True, f"{now_xray} [info] 10.0.0.2:41234 accepted tcp:192.168.1.5:8006 [vless] email: xray_culprit@vpn\n", ""
                return False, "", ""

            mgr.configure(lxc_provider=proxmox_manager, ssh_runner=fake_ssh_probe_file)
            res_c = await mgr._get_client_from_panel_logs(p_file, None, "192.168.1.5", 8006, use_cache=False)
            assert res_c is not None
            assert res_c[0] == "xray_culprit@vpn"
            assert len(ssh_cmds_c) == 3
            assert not any("5000" in c for c in ssh_cmds_c)
            assert not any("docker exec spectre-panel" in c or "docker exec panel" in c or " -- tail -n" in c for c in ssh_cmds_c)

            # D) Fallback when probe is unsupported -> journalctl runs at most once per service unit & uses -n 500
            p_fallback = SpectrePanelInstance(
                name="[PVE-Router] Sentinel-102",
                url="http://192.168.1.30:2053",
                token="t1",
                secret_path="ui",
                source_type="lxc",
                identifier="102",
                env_path="/opt/sentinel-panel/config/.env",
                pve_host_id="pve-router",
            )
            p_fallback.request = AsyncMock(return_value=(False, {"success": False}))
            ssh_cmds_d = []

            async def fake_ssh_no_probe(server, cmd_args, timeout=15.0):
                cmd_str = " ".join(cmd_args)
                ssh_cmds_d.append(cmd_str)
                return False, "", "not found"

            mgr.configure(lxc_provider=proxmox_manager, ssh_runner=fake_ssh_no_probe)
            assert await mgr._get_client_from_panel_logs(p_fallback, None, "192.168.1.5", 8006) is None
            j_xray = [c for c in ssh_cmds_d if "journalctl -u xray" in c]
            j_hy = [c for c in ssh_cmds_d if "journalctl -u hysteria" in c]
            j_sb = [c for c in ssh_cmds_d if "journalctl -u sing-box" in c]
            assert len(j_xray) == 1
            assert len(j_hy) == 1
            assert len(j_sb) == 1
            assert not any("5000" in c for c in ssh_cmds_d)
        finally:
            proxmox_manager.sync_clients()


@pytest.mark.asyncio
async def test_remote_cascade_retry_bypasses_negative_lookup_cache():
    from modules.proxmox.monitor.remote.traffic import (
        active_investigations,
        investigate_and_resolve_remote_attack,
        recent_remote_traffic_alerts,
    )

    recent_remote_traffic_alerts.clear()
    active_investigations.clear()

    with settings.override(proxmox_hosts_json=_two_pve_hosts_json()):
        proxmox_manager.sync_clients()
        orig_provider = spectre_manager._lxc_provider
        orig_runner = spectre_manager._ssh_runner
        try:
            p_router = SpectrePanelInstance(
                name="[PVE-Router] Sentinel-102",
                url="http://192.168.1.30:2053",
                token="t1",
                secret_path="ui",
                source_type="lxc",
                identifier="102",
                env_path="/opt/sentinel-panel/config/.env",
                pve_host_id="pve-router",
            )
            p_vps = SpectrePanelInstance(
                name="VPS-203.0.113.10",
                url="http://203.0.113.10:2053",
                token="t2",
                secret_path="ui",
                source_type="vps",
                identifier="203.0.113.10",
            )

            log_flushed = False
            now_xray = datetime.datetime.now().strftime("%Y/%m/%d %H:%M:%S")
            disabled = []

            async def router_req(method, path, data=None, params=None):
                if path == "/api/security/disable-client":
                    disabled.append((data or {}).get("email"))
                    return True, {"success": True, "msg": "Banned"}
                if path in ("/api/routing/outbounds", "/api/outbounds"):
                    return True, {"success": True, "obj": []}
                return False, {"success": False}

            p_router.request = router_req
            p_vps.request = AsyncMock(return_value=(True, {"success": True, "msg": "OK"}))

            async def fake_ssh(server, cmd_args, timeout=15.0):
                cmd_str = " ".join(cmd_args)
                if "__SENTINEL_PROBE_V1__" in cmd_str:
                    return True, "__SENTINEL_PROBE_V1__\nD:sentinel-panel\nF:/app/bin/xray.log\n", ""
                if "docker exec sentinel-panel tail -n 500 /app/bin/xray.log" in cmd_str:
                    if log_flushed:
                        return True, f"{now_xray} [info] 10.0.0.9:51111 accepted tcp:198.51.100.44:22 [vless] email: delayed_culprit@vpn\n", ""
                    return False, "", ""
                return False, "", ""

            spectre_manager.configure(lxc_provider=proxmox_manager, ssh_runner=fake_ssh)
            with spectre_manager.override_panels({"pve_pve-router_lxc_102": p_router, "vps_203.0.113.10": p_vps}):
                # Initial check at t=0 populates short-lived negative lookup cache
                assert await spectre_manager._get_client_from_panel_logs(p_router, None, "198.51.100.44", 22) is None

                # Simulate log flushing right before 1.5s retry in investigate_and_resolve_remote_attack
                log_flushed = True
                with patch("asyncio.sleep", AsyncMock()), \
                     patch("modules.proxmox.monitor.remote.traffic.send_alert_to_admins", AsyncMock()), \
                     patch("core.db.log_ips_incident", AsyncMock()):
                    await investigate_and_resolve_remote_attack(
                        server={"ip": "203.0.113.10", "user": "bot"},
                        dst_ip="198.51.100.44",
                        dpt=22,
                        tunnel_email="transit@vps",
                        proto="TCP",
                        src_ip="192.168.1.30",
                        spt=51000,
                        source="hysteria",
                    )

            assert disabled == ["delayed_culprit@vpn"]
        finally:
            recent_remote_traffic_alerts.clear()
            active_investigations.clear()
            spectre_manager.configure(lxc_provider=orig_provider, ssh_runner=orig_runner)
            proxmox_manager.sync_clients()

