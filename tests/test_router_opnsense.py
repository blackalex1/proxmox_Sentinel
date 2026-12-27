import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


@pytest.mark.asyncio
async def test_opnsense_filterlog_parser_and_noise_filters():
    from core.config import settings
    from modules.router.monitor.opnsense_parser import parse_router_filterlog_line
    from modules.router.monitor.opnsense_worker import handle_router_filterlog_line

    # 1. IPv4 TCP SYN parsed via Go or Python fallback
    syn_line = (
        "<134>1 2026-12-25T21:00:00+03:00 gw.local filterlog 12345 - - "
        "82,,,1000000103,igb1,match,pass,in,4,0x0,,64,12345,0,DF,6,tcp,60,"
        "192.168.1.50,192.168.1.120,54321,22,0,S,123456,,64240,,mss;nop;wscale"
    )
    ev = parse_router_filterlog_line(syn_line)
    assert ev is not None
    assert ev["src_ip"] == "192.168.1.50"
    assert ev["dst_host"] == "192.168.1.120"
    assert ev["proto"] == "TCP"
    assert ev["src_port"] == 54321
    assert ev["dst_port"] == 22
    assert ev["action"] == "pass"
    assert ev["direction"] == "in"
    assert ev["is_threat"] is True

    # 2. Established TCP PSH-ACK is ignored (no false burst flood)
    ack_line = (
        "<134>1 2026-12-25T21:00:01+03:00 gw.local filterlog 12345 - - "
        "82,,,1000000103,igb1,match,pass,in,4,0x0,,64,12346,0,DF,6,tcp,100,"
        "192.168.1.50,192.168.1.120,54321,22,40,PA,123457,999,64240,,"
    )
    assert parse_router_filterlog_line(ack_line) is None

    # 3. IPv6 TCP SYN
    v6_line = "95,,,abc,igb1,match,block,in,6,0x00,0x00000,64,tcp,6,80,2001:db8::50,2001:db8::120,44444,445,0,S,98765,,65535,,mss"
    ev6 = parse_router_filterlog_line(v6_line)
    assert ev6 is not None
    assert ev6["src_ip"] == "2001:db8::50"
    assert ev6["dst_port"] == 445
    assert ev6["action"] == "block"

    # 4. Worker filtering: skip pass/out and external WAN block noise; forward LAN pass/in and LAN block/in
    with settings.override(router_monitor_enable=True, router_type="opnsense"):
        with patch("modules.router.monitor.opnsense_worker._process_router_event", AsyncMock()) as mock_proc:
            # LAN pass,in -> forwarded
            await handle_router_filterlog_line(syn_line)
            assert mock_proc.call_count == 1
            assert mock_proc.call_args[0][0] == "Filterlog"

            # WAN pass,out -> skipped
            out_line = syn_line.replace(",pass,in,4,", ",pass,out,4,")
            await handle_router_filterlog_line(out_line)
            assert mock_proc.call_count == 1

            # WAN block,in from public IP -> skipped
            wan_block = syn_line.replace(",pass,in,4,", ",block,in,4,").replace("192.168.1.50", "198.51.100.77")
            await handle_router_filterlog_line(wan_block)
            assert mock_proc.call_count == 1

            # LAN block,in from private IP -> forwarded
            lan_block = syn_line.replace(",pass,in,4,", ",block,in,4,")
            await handle_router_filterlog_line(lan_block)
            assert mock_proc.call_count == 2


@pytest.mark.asyncio
async def test_opnsense_ban_unban_ip_api_and_kill_states():
    from core.config import settings
    from core.db import execute_read_one, execute_write
    from modules.router.backends.opnsense_api import OPNsenseAPIClient
    from modules.router.router import ban_router_ip, unban_router_ip

    test_ip = "192.168.50.88"
    await execute_write("DELETE FROM temp_bans WHERE server_ip = 'router' AND dst_ip = ?", (test_ip,))

    with settings.override(
        router_monitor_enable=True,
        router_type="opnsense",
        router_ssh_host="192.168.50.1",
        opnsense_api_key="key123",
        opnsense_api_secret="sec456",
        opnsense_ban_alias="sentinel_blocked_ips",
    ):
        with patch.object(OPNsenseAPIClient, "add_to_alias", AsyncMock(side_effect=[(False, "unknown alias"), (True, "ok")])) as mock_add, \
             patch.object(OPNsenseAPIClient, "ensure_ban_alias_and_rule", AsyncMock(return_value=(True, "ok"))) as mock_ensure, \
             patch.object(OPNsenseAPIClient, "kill_states", AsyncMock(return_value=(True, ""))) as mock_kill, \
             patch.object(OPNsenseAPIClient, "delete_from_alias", AsyncMock(side_effect=[(False, "api down"), (True, "ok")])) as mock_del:

            # 1. Ban IP auto-ensures alias on first miss, retries add, kills states, saves DB row
            ok, desc = await ban_router_ip(test_ip, delay=600, reason="Test OPNsense")
            assert ok is True
            assert "OPNsense" in desc
            assert mock_add.call_count == 2
            mock_ensure.assert_called_once()
            mock_kill.assert_called_once_with(test_ip)
            assert await execute_read_one("SELECT 1 FROM temp_bans WHERE server_ip='router' AND dst_ip=?", (test_ip,)) is not None

            # 2. Failed unban retains DB row
            ok_fail, err_fail = await unban_router_ip(test_ip)
            assert ok_fail is False
            assert "api down" in err_fail
            assert await execute_read_one("SELECT 1 FROM temp_bans WHERE server_ip='router' AND dst_ip=?", (test_ip,)) is not None

            # 3. Successful unban deletes DB row
            ok_unban, _ = await unban_router_ip(test_ip)
            assert ok_unban is True
            assert mock_del.call_count == 2
            assert await execute_read_one("SELECT 1 FROM temp_bans WHERE server_ip='router' AND dst_ip=?", (test_ip,)) is None

        # 4. IPv6 ban falls back to SSH pfctl -k for state killing
        v6_ip = "2001:db8::99"
        try:
            with patch.object(OPNsenseAPIClient, "add_to_alias", AsyncMock(return_value=(True, "ok"))), \
                 patch.object(OPNsenseAPIClient, "kill_states", AsyncMock()) as mock_kill_v6, \
                 patch("modules.router.router.run_router_ssh_cmd", AsyncMock(return_value=(True, "", ""))) as mock_ssh:
                ok_v6, _ = await ban_router_ip(v6_ip, delay=120)
                assert ok_v6 is True
                mock_kill_v6.assert_not_called()
                mock_ssh.assert_called_once()
                assert f"pfctl -k {v6_ip}" in mock_ssh.call_args[0][0]
        finally:
            await execute_write("DELETE FROM temp_bans WHERE server_ip = 'router' AND dst_ip = ?", (v6_ip,))


@pytest.mark.asyncio
async def test_opnsense_ban_ip_ssh_fallback_without_api():
    from core.config import settings
    from core.db import execute_write
    from modules.router.router import ban_router_ip, unban_router_ip

    test_ip = "192.168.50.91"
    try:
        with settings.override(
            router_monitor_enable=True,
            router_type="opnsense",
            opnsense_api_key="",
            opnsense_api_secret="",
            opnsense_ban_alias="sentinel_blocked_ips",
        ):
            with patch("modules.router.router.run_router_ssh_cmd", AsyncMock(return_value=(True, "", ""))) as mock_ssh:
                ok_ban, _ = await ban_router_ip(test_ip, delay=60)
                assert ok_ban is True
                assert "pfctl -t sentinel_blocked_ips -T add 192.168.50.91" in mock_ssh.call_args[0][0]

                ok_unban, _ = await unban_router_ip(test_ip)
                assert ok_unban is True
                assert "pfctl -t sentinel_blocked_ips -T delete 192.168.50.91" in mock_ssh.call_args[0][0]
    finally:
        await execute_write("DELETE FROM temp_bans WHERE server_ip = 'router' AND dst_ip = ?", (test_ip,))


@pytest.mark.asyncio
async def test_opnsense_port_ban_and_allow_rules():
    from core.config import settings
    from core.db import execute_read_one, execute_write, is_router_port_allowed
    from modules.router.backends.opnsense_api import OPNsenseAPIClient
    from modules.router.router import allow_router_port, ban_router_port, disallow_router_port, unban_router_port

    client_ip = "192.168.50.42"
    await execute_write("DELETE FROM temp_port_bans WHERE server_ip = 'router' AND client_ip = ?", (client_ip,))

    with settings.override(
        router_monitor_enable=True,
        router_type="opnsense",
        opnsense_api_key="k",
        opnsense_api_secret="s",
        opnsense_lan_interface="lan",
    ):
        with patch.object(OPNsenseAPIClient, "search_rules", AsyncMock(return_value=(True, [{"uuid": "u-1", "description": "SENTINEL-PORT-BLOCK:192.168.50.42:22:tcp"}], ""))) as mock_search, \
             patch.object(OPNsenseAPIClient, "add_rule", AsyncMock(return_value=(True, "u-new", ""))) as mock_add, \
             patch.object(OPNsenseAPIClient, "delete_rule", AsyncMock(return_value=(True, ""))) as mock_del, \
             patch.object(OPNsenseAPIClient, "apply_filter", AsyncMock(return_value=(True, ""))) as mock_apply, \
             patch.object(OPNsenseAPIClient, "kill_states", AsyncMock(return_value=(True, ""))):

            ok_ban, _ = await ban_router_port(client_ip, 22, proto="tcp", delay=300, reason="Test")
            assert ok_ban is True
            added_rule = mock_add.call_args[0][0]
            assert added_rule["action"] == "block"
            assert added_rule["quick"] == "1"
            assert added_rule["destination_port"] == "22"
            assert mock_apply.call_count >= 1
            assert await execute_read_one("SELECT 1 FROM temp_port_bans WHERE client_ip=? AND port=22", (client_ip,)) is not None

            ok_unban, _ = await unban_router_port(client_ip, 22, proto="tcp")
            assert ok_unban is True
            mock_del.assert_called_with("u-1")
            assert await execute_read_one("SELECT 1 FROM temp_port_bans WHERE client_ip=? AND port=22", (client_ip,)) is None

        with patch.object(OPNsenseAPIClient, "search_rules", AsyncMock(return_value=(True, [{"uuid": "u-allow", "description": "SENTINEL-PORT-ALLOW:192.168.50.42:8006:tcp"}], ""))), \
             patch.object(OPNsenseAPIClient, "add_rule", AsyncMock(return_value=(True, "u-a", ""))) as mock_add_allow, \
             patch.object(OPNsenseAPIClient, "delete_rule", AsyncMock(return_value=(True, ""))) as mock_del_allow, \
             patch.object(OPNsenseAPIClient, "apply_filter", AsyncMock(return_value=(True, ""))):

            ok_allow, desc_allow = await allow_router_port(client_ip, 8006, proto="tcp", reason="Admin")
            assert ok_allow is True
            assert "OPNsense Filter API" not in desc_allow
            mock_add_allow.assert_not_called()
            assert await is_router_port_allowed(client_ip, 8006, "tcp") is True

            ok_dis, _ = await disallow_router_port(client_ip, 8006, proto="tcp")
            assert ok_dis is True
            mock_del_allow.assert_called_with("u-allow")
            assert await is_router_port_allowed(client_ip, 8006, "tcp") is False

        # Disallow succeeds even when no SENTINEL-PORT-ALLOW rule exists in OPNsense
        await allow_router_port(client_ip, 8006, proto="tcp", reason="Admin")
        with patch.object(OPNsenseAPIClient, "search_rules", AsyncMock(return_value=(True, [], ""))), \
             patch.object(OPNsenseAPIClient, "delete_rule", AsyncMock(return_value=(True, ""))) as mock_del_empty, \
             patch.object(OPNsenseAPIClient, "apply_filter", AsyncMock(return_value=(True, ""))) as mock_apply_empty:
            ok_dis_empty, _ = await disallow_router_port(client_ip, 8006, proto="tcp")
            assert ok_dis_empty is True
            mock_del_empty.assert_not_called()
            mock_apply_empty.assert_not_called()
            assert await is_router_port_allowed(client_ip, 8006, "tcp") is False


@pytest.mark.asyncio
async def test_opnsense_allow_all_ports_unbans_without_pbr_override():
    from core.config import settings
    from core.db import execute_read_one, execute_write, is_router_port_allowed
    from modules.router.backends.opnsense_api import OPNsenseAPIClient
    from modules.router.monitor.router_handlers import _process_router_event
    from modules.router.router import allow_router_port, disallow_router_port

    client_ip = "192.168.1.100"
    await execute_write("DELETE FROM temp_bans WHERE server_ip = 'router' AND dst_ip = ?", (client_ip,))
    await execute_write("DELETE FROM temp_port_bans WHERE server_ip = 'router' AND client_ip = ?", (client_ip,))
    await execute_write("DELETE FROM router_allowed_ports WHERE server_ip = 'router' AND client_ip = ?", (client_ip,))

    await execute_write(
        "INSERT INTO temp_bans (server_ip, dst_ip, expire_time, reason) VALUES (?, ?, ?, ?)",
        ("router", client_ip, "2099-01-01T00:00:00", "Test ban"),
    )
    await execute_write(
        "INSERT INTO temp_port_bans (server_ip, client_ip, port, protocol, expire_time, reason) VALUES (?, ?, ?, ?, ?, ?)",
        ("router", client_ip, 22, "tcp", "2099-01-01T00:00:00", "Test port ban"),
    )

    try:
        with settings.override(
            router_monitor_enable=True,
            router_type="opnsense",
            opnsense_api_key="k",
            opnsense_api_secret="s",
            opnsense_ban_alias="sentinel_blocked_ips",
            opnsense_lan_interface="lan",
        ):
            with patch.object(OPNsenseAPIClient, "delete_from_alias", AsyncMock(return_value=(True, "ok"))) as mock_del_alias, \
                 patch.object(OPNsenseAPIClient, "search_rules", AsyncMock(return_value=(True, [{"uuid": "u-pblock", "description": "SENTINEL-PORT-BLOCK:192.168.1.100:22:tcp"}], ""))), \
                 patch.object(OPNsenseAPIClient, "delete_rule", AsyncMock(return_value=(True, ""))) as mock_del_rule, \
                 patch.object(OPNsenseAPIClient, "apply_filter", AsyncMock(return_value=(True, ""))), \
                 patch.object(OPNsenseAPIClient, "add_rule", AsyncMock(return_value=(True, "u-should-not-create", ""))) as mock_add_rule:

                ok, desc = await allow_router_port(client_ip, 0, proto="all", reason="From TG alert")
                assert ok is True
                assert "OPNsense" in desc
                mock_del_alias.assert_awaited_once_with("sentinel_blocked_ips", client_ip)
                mock_del_rule.assert_awaited_once_with("u-pblock")
                mock_add_rule.assert_not_called()

            assert await execute_read_one("SELECT 1 FROM temp_bans WHERE server_ip='router' AND dst_ip=?", (client_ip,)) is None
            assert await execute_read_one("SELECT 1 FROM temp_port_bans WHERE server_ip='router' AND client_ip=?", (client_ip,)) is None
            assert await is_router_port_allowed(client_ip, 0, "all") is True
            assert await is_router_port_allowed(client_ip, 22, "tcp") is True
            assert await is_router_port_allowed(client_ip, 137, "udp") is True

            # Subsequent threat events for this client are suppressed by router_allowed_ports without banning/alerting
            with patch("modules.router.monitor.router_handlers.ban_router_ip", AsyncMock()) as mock_ban, \
                 patch("modules.router.monitor.router_handlers.send_alert_to_admins", AsyncMock()) as mock_alert:
                await _process_router_event(
                    "Filterlog",
                    {
                        "src_ip": client_ip,
                        "src_port": 55555,
                        "dst_host": "192.168.1.1",
                        "dst_port": 22,
                        "proto": "TCP",
                        "is_threat": True,
                        "should_autoban": True,
                    },
                )
                mock_ban.assert_not_called()
                mock_alert.assert_not_called()

            with patch.object(OPNsenseAPIClient, "search_rules", AsyncMock(return_value=(True, [], ""))):
                ok_dis, _ = await disallow_router_port(client_ip, 0, proto="all")
                assert ok_dis is True
                assert await is_router_port_allowed(client_ip, 0, "all") is False
    finally:
        await execute_write("DELETE FROM temp_bans WHERE server_ip = 'router' AND dst_ip = ?", (client_ip,))
        await execute_write("DELETE FROM temp_port_bans WHERE server_ip = 'router' AND client_ip = ?", (client_ip,))
        await execute_write("DELETE FROM router_allowed_ports WHERE server_ip = 'router' AND client_ip = ?", (client_ip,))


@pytest.mark.asyncio
async def test_opnsense_setup_logging_rules_cleans_legacy_allow_rules():
    from core.config import settings
    from modules.router.backends.opnsense import OPNsenseRouterBackend

    backend = OPNsenseRouterBackend()
    fake_api = MagicMock()
    fake_api.is_configured = True
    fake_api.ensure_ban_alias_and_rule = AsyncMock(return_value=(True, "ok"))
    fake_api.search_rules = AsyncMock(
        return_value=(
            True,
            [
                {"uuid": "u-leg-1", "description": "SENTINEL-PORT-ALLOW:192.168.1.100:0:all"},
                {"uuid": "u-leg-2", "description": "SENTINEL-PORT-ALLOW:192.168.1.2:138:udp"},
                {"uuid": "u-leg-3", "description": "SENTINEL-PORT-ALLOW:192.168.1.3:137:udp"},
                {"uuid": "u-keep-block", "description": "SENTINEL-PORT-BLOCK:192.168.1.5:22:tcp"},
                {"uuid": "u-keep-user", "description": "Route LAN_VPN_Clients via VPN_GW"},
            ],
            "",
        )
    )
    fake_api.delete_rule = AsyncMock(return_value=(True, ""))
    fake_api.apply_filter = AsyncMock(return_value=(True, ""))

    with settings.override(
        router_monitor_enable=True,
        router_type="opnsense",
        router_monitor_mode="syslog_udp",
        opnsense_api_key="k",
        opnsense_api_secret="s",
    ):
        with patch.object(backend, "_get_api", return_value=fake_api):
            ok = await backend.setup_logging_rules()
            assert ok is True

    deleted_uuids = [c.args[0] for c in fake_api.delete_rule.call_args_list]
    assert deleted_uuids == ["u-leg-1", "u-leg-2", "u-leg-3"]
    fake_api.apply_filter.assert_awaited_once()


@pytest.mark.asyncio
async def test_opnsense_ui_labels_and_netbios_broadcast_guard():
    from core.config import settings
    from core.messages.i18n import translator
    from core.messages.router import (
        get_router_allow_port_menu_text,
        get_router_client_details_card,
        get_router_text,
    )
    from modules.router.monitor.router_handlers import _process_router_event

    orig_lang = translator.get_lang()
    try:
        with settings.override(router_type="opnsense"):
            translator.set_lang("ru")
            assert "Игнорировать" in get_router_text("btn_allow_all_alert")
            assert "Игнорировать порты/алерты устройства в боте" in get_router_text("btn_allow_all_ports")
            assert "OPNsense" in get_router_allow_port_menu_text("192.168.1.100")
            card_ru = get_router_client_details_card(
                "client",
                "192.168.1.100",
                "aa:bb:cc:dd:ee:ff",
                True,
                None,
                [],
                [{"port": 0, "protocol": "all"}],
            )
            assert "Исключения IPS" in card_ru
            assert "игнорируются в боте" in card_ru

            translator.set_lang("en")
            assert "Ignore" in get_router_text("btn_allow_all_alert")
            assert "Ignore Device Ports/Alerts in Bot" in get_router_text("btn_allow_all_ports")
            assert "OPNsense" in get_router_allow_port_menu_text("192.168.1.100")
    finally:
        translator.set_lang(orig_lang)

    # Even if an older native core flags UDP 137/138 or subnet broadcast as exploit_port, Python guard suppresses it
    with settings.override(
        router_monitor_enable=True,
        router_auto_ban=True,
        router_sensitive_ports="22,8006,2222,3389",
    ):
        with patch("modules.router.monitor.router_handlers.ban_router_ip", AsyncMock()) as mock_ban, \
             patch("modules.router.monitor.router_handlers.send_alert_to_admins", AsyncMock()) as mock_alert:
            for dst, port, proto in (
                ("192.168.1.255", 137, "UDP"),
                ("192.168.10.1", 137, "UDP"),
                ("192.168.1.255", 138, "UDP"),
                ("192.168.1.255", 22, "TCP"),
            ):
                await _process_router_event(
                    "Filterlog",
                    {
                        "src_ip": "192.168.1.100",
                        "src_port": 137,
                        "dst_host": dst,
                        "dst_port": port,
                        "proto": proto,
                        "is_threat": True,
                        "should_autoban": True,
                        "threat_type": "exploit_port",
                    },
                )
            mock_ban.assert_not_called()
            mock_alert.assert_not_called()

        # If admin explicitly configures 137 in ROUTER_SENSITIVE_PORTS, unicast 137/UDP is still evaluated
        from core import sentinel_core_bridge
        from modules.router.monitor import router_handlers

        sentinel_core_bridge.reset_alert_throttle("router_autoban")
        router_handlers._recent_autobans.pop("192.168.1.101", None)
        with settings.override(router_sensitive_ports="22,8006,2222,3389,137"):
            with patch("modules.router.monitor.router_handlers.ban_router_ip", AsyncMock(return_value=(True, "ok"))) as mock_ban, \
                 patch("modules.router.monitor.router_handlers.send_alert_to_admins", AsyncMock()) as mock_alert:
                await _process_router_event(
                    "Filterlog",
                    {
                        "src_ip": "192.168.1.101",
                        "src_port": 137,
                        "dst_host": "192.168.10.1",
                        "dst_port": 137,
                        "proto": "UDP",
                        "is_threat": True,
                        "should_autoban": True,
                        "threat_type": "exploit_port",
                    },
                )
                mock_ban.assert_awaited_once()
                mock_alert.assert_awaited_once()


@pytest.mark.asyncio
async def test_opnsense_alert_block_and_unblock_specific_port():
    from core.config import settings
    from core.db import execute_read_one, execute_write
    from modules.router.backends.opnsense_api import OPNsenseAPIClient
    from modules.router.handlers import cb_router_block_port_alert_action, cb_router_unblock_port_alert_action

    client_ip = "192.168.1.102"
    await execute_write("DELETE FROM temp_port_bans WHERE server_ip = 'router' AND client_ip = ?", (client_ip,))

    cb_mock = AsyncMock()
    cb_mock.message = AsyncMock()
    cb_mock.message.chat.id = 12345
    cb_mock.message.message_id = 55
    cb_mock.message.text = "Alert: 192.168.1.102:60276 -> 198.51.100.50:22"

    try:
        with settings.override(
            router_monitor_enable=True,
            router_type="opnsense",
            opnsense_api_key="k",
            opnsense_api_secret="s",
            opnsense_lan_interface="lan",
        ):
            with patch.object(OPNsenseAPIClient, "search_rules", AsyncMock(side_effect=[
                (True, [], ""),
                (True, [{"uuid": "u-blk-22", "description": "SENTINEL-PORT-BLOCK:192.168.1.102:22:tcp"}], ""),
            ])), \
                 patch.object(OPNsenseAPIClient, "add_rule", AsyncMock(return_value=(True, "u-blk-22", ""))) as mock_add, \
                 patch.object(OPNsenseAPIClient, "delete_rule", AsyncMock(return_value=(True, ""))) as mock_del, \
                 patch.object(OPNsenseAPIClient, "apply_filter", AsyncMock(return_value=(True, ""))), \
                 patch.object(OPNsenseAPIClient, "kill_states", AsyncMock(return_value=(True, ""))), \
                 patch("modules.router.handlers.edit_rich_message", AsyncMock()) as mock_edit:

                cb_mock.data = f"r_bl_alert:{client_ip}:22:tcp"
                await cb_router_block_port_alert_action(cb_mock)

                added_rule = mock_add.call_args[0][0]
                assert added_rule["action"] == "block"
                assert added_rule["quick"] == "1"
                assert added_rule["source_net"] == client_ip
                assert added_rule["destination_port"] == "22"
                assert added_rule["description"] == f"SENTINEL-PORT-BLOCK:{client_ip}:22:tcp"
                assert await execute_read_one(
                    "SELECT 1 FROM temp_port_bans WHERE server_ip='router' AND client_ip=? AND port=22 AND protocol='tcp'",
                    (client_ip,),
                ) is not None

                cb_mock.message.text = mock_edit.call_args.kwargs["text"]
                cb_mock.data = f"r_ub_alert:{client_ip}:22:tcp"
                await cb_router_unblock_port_alert_action(cb_mock)

                mock_del.assert_awaited_once_with("u-blk-22")
                assert await execute_read_one(
                    "SELECT 1 FROM temp_port_bans WHERE server_ip='router' AND client_ip=? AND port=22 AND protocol='tcp'",
                    (client_ip,),
                ) is None
    finally:
        await execute_write("DELETE FROM temp_port_bans WHERE server_ip = 'router' AND client_ip = ?", (client_ip,))


@pytest.mark.asyncio
async def test_opnsense_get_clients_api_and_ssh_fallback():
    from core.config import settings
    from modules.router.backends.opnsense_api import OPNsenseAPIClient
    from modules.router.router import get_router_clients

    # 1. API path
    with settings.override(
        router_monitor_enable=True,
        router_type="opnsense",
        router_ssh_host="192.168.10.1",
        router_gateway_ip="192.168.10.1",
        opnsense_api_key="k",
        opnsense_api_secret="s",
    ):
        arp_rows = [
            {"ip": "192.168.10.1", "mac": "00:00:00:00:00:01", "expired": False},
            {"ip": "192.168.10.25", "mac": "aa:bb:cc:dd:ee:01", "expired": False},
            {"ip": "192.168.10.30", "mac": "aa:bb:cc:dd:ee:02", "expired": True},
        ]
        dhcp_rows = [
            {"address": "192.168.10.25", "hwaddr": "aa:bb:cc:dd:ee:01", "hostname": "Workstation"},
            {"address": "192.168.10.31", "hwaddr": "aa:bb:cc:dd:ee:03", "hostname": "Tablet"},
        ]
        with patch.object(OPNsenseAPIClient, "get_arp_table", AsyncMock(return_value=(True, arp_rows, ""))), \
             patch.object(OPNsenseAPIClient, "get_dhcp_leases", AsyncMock(return_value=dhcp_rows)):
            clients = await get_router_clients()
            ips = {c["ip"]: c for c in clients}
            assert "192.168.10.1" not in ips
            assert ips["192.168.10.25"]["hostname"] == "Workstation"
            assert ips["192.168.10.25"]["active"] is True
            assert ips["192.168.10.30"]["active"] is False
            assert ips["192.168.10.31"]["hostname"] == "Tablet"

    # 2. SSH fallback path (ISC + Kea + Dnsmasq + FreeBSD arp -an)
    ssh_stdout = (
        'lease 192.168.10.40 {\n  hardware ethernet aa:bb:cc:dd:ee:40;\n  client-hostname "NAS";\n}\n'
        "===KEA===\n"
        "address,hwaddr,client_id,valid_lifetime,expire,subnet_id,fqdn_fwd,fqdn_rev,hostname,state\n"
        "192.168.10.41,aa:bb:cc:dd:ee:41,01,4000,1900000000,1,0,0,ServerKea,0\n"
        "===DNSMASQ===\n"
        "1700000000 aa:bb:cc:dd:ee:42 192.168.10.42 PhoneDnsmasq *\n"
        "===ARP===\n"
        "? (192.168.10.40) at aa:bb:cc:dd:ee:40 on igb1 expires in 1100 seconds [ethernet]\n"
        "? (192.168.10.43) at (incomplete) on igb1 expired [ethernet]\n"
    )
    with settings.override(
        router_monitor_enable=True,
        router_type="opnsense",
        router_ssh_host="192.168.10.1",
        opnsense_api_key="",
        opnsense_api_secret="",
    ):
        with patch("modules.router.router.run_router_ssh_cmd", AsyncMock(return_value=(True, ssh_stdout, ""))):
            clients = await get_router_clients()
            ips = {c["ip"]: c for c in clients}
            assert ips["192.168.10.40"]["hostname"] == "NAS"
            assert ips["192.168.10.40"]["active"] is True
            assert ips["192.168.10.41"]["hostname"] == "ServerKea"
            assert ips["192.168.10.42"]["hostname"] == "PhoneDnsmasq"
            assert ips["192.168.10.43"]["active"] is False


@pytest.mark.asyncio
async def test_opnsense_reconcile_router_bans():
    from core.config import settings
    from core.db import execute_write
    from modules.proxmox.monitor.traffic.garbage import reconcile_router_bans
    from modules.router.backends.opnsense_api import OPNsenseAPIClient

    await execute_write("DELETE FROM temp_bans WHERE server_ip = 'router'")
    await execute_write(
        "INSERT INTO temp_bans (server_ip, dst_ip, expire_time) VALUES (?, ?, ?)",
        ("router", "192.168.1.55", "2026-12-31T12:00:00"),
    )

    try:
        with settings.override(
            router_monitor_enable=True,
            router_type="opnsense",
            router_ssh_host="192.168.1.1",
            trusted_admin_ips=["192.168.1.50"],
            opnsense_api_key="k",
            opnsense_api_secret="s",
        ):
            with patch.object(
                OPNsenseAPIClient,
                "list_alias_ips",
                AsyncMock(return_value=(True, ["192.168.1.55", "192.168.1.99", "192.168.1.50"], "")),
            ), patch("modules.proxmox.monitor.traffic.garbage.unban_router_ip", AsyncMock(return_value=(True, "OK"))) as mock_unban, \
               patch("modules.proxmox.monitor.traffic.garbage.send_alert_to_admins", AsyncMock()) as mock_alert:
                await reconcile_router_bans()
                assert mock_unban.call_count == 2
                assert {c.args[0] for c in mock_unban.call_args_list} == {"192.168.1.99", "192.168.1.50"}
                assert mock_alert.call_count == 2
    finally:
        await execute_write("DELETE FROM temp_bans WHERE server_ip = 'router'")


@pytest.mark.asyncio
async def test_opnsense_monitor_dispatch_and_helpers_api_port_bypass():
    from core.config import settings
    from modules.router.monitor.core import monitor_router_connections
    from modules.router.monitor.helpers import check_is_bot_or_admin

    with settings.override(
        router_monitor_enable=True,
        router_type="opnsense",
        router_monitor_mode="conntrack",
        router_ssh_host="10.0.0.1",
        opnsense_api_url="https://10.0.0.1:8443",
        proxmox_host="10.0.0.10:8006",
    ):
        # 1. Monitor dispatch runs monitor_router_opnsense even when mode is still default 'conntrack'
        with patch("modules.router.monitor.core.apply_runtime_core_config"), \
             patch("modules.router.monitor.core.monitor_router_opnsense", AsyncMock()) as mock_opn:
            await monitor_router_connections()
            mock_opn.assert_called_once()

        # 2. Local host accessing OPNsense Web API port (8443) is whitelisted in helpers
        with patch("modules.router.monitor.helpers.get_host_local_ips", return_value=["10.0.0.10"]), \
             patch("modules.router.monitor.helpers._sys_utils.get_bot_public_ip", new=AsyncMock(return_value="198.51.100.2")), \
             patch("modules.router.monitor.helpers.is_local_bot_process", new=AsyncMock(return_value=False)):
            assert await check_is_bot_or_admin("10.0.0.10", 51000, dst_host="10.0.0.1", dst_port=8443) is True
            assert await check_is_bot_or_admin("198.51.100.99", 51000, dst_host="10.0.0.1", dst_port=8443) is False


@pytest.mark.asyncio
async def test_monitor_router_opnsense_ssh_stream():
    from core.config import settings
    from modules.router.monitor.opnsense_worker import monitor_router_opnsense

    mock_conn = MagicMock()
    mock_process = AsyncMock()

    async def mock_stdout_iter(*args, **kwargs):
        yield (
            "<134>1 2026-12-25T21:00:00+03:00 gw filterlog 1 - - "
            "82,,,1,igb1,match,pass,in,4,0x0,,64,1,0,DF,6,tcp,60,192.168.1.50,192.168.1.120,54321,22,0,S,1,,64240,,"
        )
        await asyncio.sleep(3600)

    mock_process.stdout.__aiter__ = mock_stdout_iter
    created_cmds = []

    class MockCreateProcess:
        def __init__(self, cmd):
            created_cmds.append(cmd)

        async def __aenter__(self):
            return mock_process

        async def __aexit__(self, exc_type, exc_val, exc_tb):
            pass

    mock_conn.create_process = MockCreateProcess

    class MockSSHConnect:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return mock_conn

        async def __aexit__(self, exc_type, exc_val, exc_tb):
            pass

    with settings.override(router_monitor_enable=True, router_type="opnsense", router_monitor_mode="filterlog"):
        with patch("asyncssh.connect", MockSSHConnect), \
             patch("modules.router.monitor.opnsense_worker.setup_router_logging_rules", AsyncMock(return_value=True)), \
             patch("modules.router.monitor.opnsense_worker.handle_router_filterlog_line", AsyncMock()) as mock_handler:
            task = asyncio.create_task(monitor_router_opnsense())
            await asyncio.sleep(0.1)
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

            assert len(created_cmds) == 1
            assert "tail -F -n 0 /var/log/filter/latest.log" in created_cmds[0]
            mock_handler.assert_called_once()


@pytest.mark.asyncio
async def test_opnsense_port_ban_duplicates_to_transit_interfaces_and_rolls_back():
    from core.config import Settings, settings
    from core.db import execute_read_one, execute_write
    from modules.router.backends.opnsense_api import OPNsenseAPIClient
    from modules.router.router import ban_router_port, unban_router_port

    s = Settings(
        _env_file=None,
        BOT_TOKEN="123456:ABCDEF",
        OPNSENSE_LAN_INTERFACE="lan",
        OPNSENSE_TRANSIT_INTERFACES="opt1, opt2, lan",
        OPNSENSE_IGNORED_ACTIONS="reject, none",
    )
    assert s.get_opnsense_port_block_interfaces() == ["lan", "opt1", "opt2"]
    assert s.get_opnsense_ignored_actions() == ["reject"]

    client_ip = "192.0.2.42"
    await execute_write("DELETE FROM temp_port_bans WHERE server_ip = 'router' AND client_ip = ?", (client_ip,))

    try:
        with settings.override(
            router_monitor_enable=True,
            router_type="opnsense",
            opnsense_api_key="k",
            opnsense_api_secret="s",
            opnsense_lan_interface="lan",
            opnsense_transit_interfaces=["opt1", "opt2", "lan"],
            opnsense_port_block_sequence="9",
        ):
            # 1. Port ban creates matching rules across LAN and transit interfaces, and unban removes all UUIDs
            existing_rows = [
                {"uuid": "u-lan", "description": f"SENTINEL-PORT-BLOCK:{client_ip}:22:tcp"},
                {"uuid": "u-opt1", "description": f"SENTINEL-PORT-BLOCK:{client_ip}:22:tcp"},
                {"uuid": "u-opt2", "description": f"SENTINEL-PORT-BLOCK:{client_ip}:22:tcp"},
            ]
            with (
                patch.object(
                    OPNsenseAPIClient,
                    "search_rules",
                    AsyncMock(side_effect=[(True, [], ""), (True, existing_rows, "")]),
                ),
                patch.object(
                    OPNsenseAPIClient,
                    "add_rule",
                    AsyncMock(side_effect=[(True, "u-lan", ""), (True, "u-opt1", ""), (True, "u-opt2", "")]),
                ) as mock_add,
                patch.object(OPNsenseAPIClient, "delete_rule", AsyncMock(return_value=(True, ""))) as mock_del,
                patch.object(OPNsenseAPIClient, "apply_filter", AsyncMock(return_value=(True, ""))) as mock_apply,
                patch.object(OPNsenseAPIClient, "kill_states", AsyncMock(return_value=(True, ""))) as mock_kill,
            ):
                ok_ban, _ = await ban_router_port(client_ip, 22, proto="tcp", delay=300, reason="Multi-iface")
                assert ok_ban is True
                created_ifaces = [call.args[0]["interface"] for call in mock_add.call_args_list]
                assert created_ifaces == ["lan", "opt1", "opt2"]
                assert "direction" not in mock_add.call_args_list[0].args[0]
                assert mock_add.call_args_list[1].args[0]["direction"] == "any"
                assert mock_add.call_args_list[2].args[0]["direction"] == "any"
                assert all(call.args[0]["sequence"] == "9" for call in mock_add.call_args_list)
                assert all(call.args[0]["source_net"] == client_ip for call in mock_add.call_args_list)
                mock_apply.assert_awaited_once()
                mock_kill.assert_awaited_once_with(client_ip)
                assert await execute_read_one("SELECT 1 FROM temp_port_bans WHERE client_ip=? AND port=22", (client_ip,)) is not None

                ok_unban, _ = await unban_router_port(client_ip, 22, proto="tcp")
                assert ok_unban is True
                deleted_uuids = [call.args[0] for call in mock_del.call_args_list]
                assert deleted_uuids == ["u-lan", "u-opt1", "u-opt2"]

            # 2. Failure on a transit interface rolls back already-created rules on LAN
            with (
                patch.object(OPNsenseAPIClient, "search_rules", AsyncMock(return_value=(True, [], ""))),
                patch.object(
                    OPNsenseAPIClient,
                    "add_rule",
                    AsyncMock(side_effect=[(True, "u-rb-lan", ""), (False, "", "invalid interface")]),
                ),
                patch.object(OPNsenseAPIClient, "delete_rule", AsyncMock(return_value=(True, ""))) as mock_rb_del,
                patch.object(OPNsenseAPIClient, "apply_filter", AsyncMock(return_value=(True, ""))) as mock_rb_apply,
            ):
                ok_fail, err_fail = await ban_router_port(client_ip, 8006, proto="tcp", delay=300)
                assert ok_fail is False
                assert "invalid interface" in err_fail
                mock_rb_del.assert_awaited_once_with("u-rb-lan")
                mock_rb_apply.assert_awaited_once()
    finally:
        await execute_write("DELETE FROM temp_port_bans WHERE server_ip = 'router' AND client_ip = ?", (client_ip,))


@pytest.mark.asyncio
async def test_opnsense_ignore_reject_before_threat_detector_and_custom_actions():
    from core.config import settings
    from modules.router.monitor.opnsense_parser import extract_filterlog_meta
    from modules.router.monitor.opnsense_worker import handle_router_filterlog_line

    priv_reject_line = (
        "<134>1 2026-12-25T21:00:00+03:00 gw.local filterlog 12345 - - "
        "82,,,1000000103,igb1,match,reject,in,4,0x0,,64,12345,0,DF,6,tcp,60,"
        "192.168.77.88,198.51.100.10,54321,22,0,S,123456,,64240,,mss;nop;wscale"
    )
    priv_block_line = priv_reject_line.replace(",reject,in,4,", ",block,in,4,")
    priv_pass_line = priv_reject_line.replace(",reject,in,4,", ",pass,in,4,")
    wan_reject_line = priv_reject_line.replace("192.168.77.88", "198.51.100.77")

    meta = extract_filterlog_meta(priv_reject_line)
    assert meta is not None
    assert meta["action"] == "reject"
    assert meta["direction"] == "in"
    assert meta["interface"] == "igb1"
    assert meta["src_ip"] == "192.168.77.88"

    # 1. Default setting ignores OPNsense REJECT BEFORE RouterThreatDetector accumulates counters
    assert settings.get_opnsense_ignored_actions() == ["reject"]
    with settings.override(router_monitor_enable=True, router_type="opnsense"):
        with (
            patch("modules.router.monitor.opnsense_worker._process_router_event", AsyncMock()) as mock_proc,
            patch(
                "modules.router.monitor.opnsense_worker.parse_router_filterlog_line",
                wraps=__import__("modules.router.monitor.opnsense_parser", fromlist=["parse_router_filterlog_line"]).parse_router_filterlog_line,
            ) as spy_parse,
        ):
            for _ in range(6):
                await handle_router_filterlog_line(priv_reject_line)
            spy_parse.assert_not_called()
            mock_proc.assert_not_awaited()

            # A subsequent single permitted pass/in from same IP must NOT have autoban=True from ignored rejects
            await handle_router_filterlog_line(priv_pass_line)
            spy_parse.assert_called_once()
            mock_proc.assert_awaited_once()
            forwarded_event = mock_proc.call_args[0][1]
            assert forwarded_event["src_ip"] == "192.168.77.88"
            assert forwarded_event["should_autoban"] is False

    # 2. Setting OPNSENSE_IGNORED_ACTIONS=reject,block skips both REJECT and BLOCK before parser/detector
    with settings.override(router_monitor_enable=True, router_type="opnsense", opnsense_ignored_actions="reject, block"):
        with (
            patch("modules.router.monitor.opnsense_worker._process_router_event", AsyncMock()) as mock_proc,
            patch("modules.router.monitor.opnsense_worker.parse_router_filterlog_line") as mock_parse,
        ):
            await handle_router_filterlog_line(priv_reject_line)
            await handle_router_filterlog_line(priv_block_line)
            mock_parse.assert_not_called()
            mock_proc.assert_not_awaited()

    # 3. Disabling ignore (OPNSENSE_IGNORED_ACTIONS=none) forwards internal reject, still skips external WAN reject
    with settings.override(router_monitor_enable=True, router_type="opnsense", opnsense_ignored_actions="none"):
        with patch("modules.router.monitor.opnsense_worker._process_router_event", AsyncMock()) as mock_proc:
            await handle_router_filterlog_line(wan_reject_line)
            mock_proc.assert_not_awaited()

            await handle_router_filterlog_line(priv_reject_line)
            mock_proc.assert_awaited_once()
            assert mock_proc.call_args[0][1]["action"] == "reject"


@pytest.mark.asyncio
async def test_opnsense_resolves_friendly_interface_labels_via_filter_api():
    from core.config import settings
    from core.db import execute_write
    from modules.router.backends import opnsense_api as opnsense_api_mod
    from modules.router.backends.opnsense_api import OPNsenseAPIClient
    from modules.router.router import ban_router_port

    opnsense_api_mod._interface_map_cache.clear()
    client_ip = "192.0.2.43"
    await execute_write("DELETE FROM temp_port_bans WHERE server_ip = 'router' AND client_ip = ?", (client_ip,))

    filter_template_resp = {
        "rule": {
            "interface": {
                "wan": {"value": "WAN", "selected": 0},
                "lan": {"value": "LAN", "selected": 1},
                "opt1": {"value": "VL10_APP", "selected": 0},
                "opt2": {"value": "VL20_MGMT", "selected": 0},
                "opt3": {"value": "VL30_TRANSIT", "selected": 0},
            }
        }
    }

    async def fake_request(self, method, path, *, json_body=None, params=None):
        if method == "GET" and path == "/api/firewall/filter/get_rule":
            return True, filter_template_resp, ""
        raise AssertionError(f"Unexpected _request call: {method} {path}")

    try:
        with settings.override(
            router_monitor_enable=True,
            router_type="opnsense",
            opnsense_api_url="https://127.0.0.1:8443",
            opnsense_api_key="k",
            opnsense_api_secret="s",
            opnsense_lan_interface="lan",
            opnsense_transit_interfaces=["[VL30_TRANSIT]"],
            opnsense_port_block_sequence="9",
        ):
            with (
                patch.object(OPNsenseAPIClient, "_request", new=fake_request),
                patch.object(OPNsenseAPIClient, "search_rules", AsyncMock(return_value=(True, [], ""))) as mock_search,
                patch.object(OPNsenseAPIClient, "add_rule", AsyncMock(side_effect=[(True, "u1", ""), (True, "u2", "")])) as mock_add,
                patch.object(OPNsenseAPIClient, "apply_filter", AsyncMock(return_value=(True, ""))),
                patch.object(OPNsenseAPIClient, "kill_states", AsyncMock(return_value=(True, ""))),
            ):
                ok_ban, _ = await ban_router_port(client_ip, 22, proto="tcp", delay=300)
                assert ok_ban is True
                assert [c.args[0]["interface"] for c in mock_add.call_args_list] == ["lan", "opt3"]

                # Unknown interface fails before deleting existing rules
                opnsense_api_mod._interface_map_cache.clear()
                with settings.override(opnsense_transit_interfaces=["NON_EXISTENT_IF"]):
                    mock_search.reset_mock()
                    ok_err, err_msg = await ban_router_port(client_ip, 22, proto="tcp", delay=300)
                    assert ok_err is False
                    assert "NON_EXISTENT_IF" in err_msg
                    assert "opt3 (VL30_TRANSIT)" in err_msg
                    mock_search.assert_not_awaited()
    finally:
        opnsense_api_mod._interface_map_cache.clear()
        await execute_write("DELETE FROM temp_port_bans WHERE server_ip = 'router' AND client_ip = ?", (client_ip,))


@pytest.mark.asyncio
async def test_opnsense_reconcile_port_bans_migrates_stale_and_is_idempotent():
    import datetime
    from core.config import settings
    from core.db import execute_write
    from modules.proxmox.monitor.traffic.garbage import reconcile_router_port_bans
    from modules.router.backends import opnsense_api as opnsense_api_mod
    from modules.router.backends.opnsense_api import OPNsenseAPIClient

    opnsense_api_mod._interface_map_cache.clear()
    await execute_write("DELETE FROM temp_port_bans WHERE server_ip = 'router'")
    future_exp = (datetime.datetime.now() + datetime.timedelta(hours=1)).isoformat()
    past_exp = (datetime.datetime.now() - datetime.timedelta(hours=1)).isoformat()

    await execute_write(
        "INSERT INTO temp_port_bans (server_ip, client_ip, port, protocol, expire_time, reason) VALUES (?, ?, ?, ?, ?, ?)",
        ("router", "192.0.2.60", 22, "tcp", future_exp, "Active test"),
    )
    await execute_write(
        "INSERT INTO temp_port_bans (server_ip, client_ip, port, protocol, expire_time, reason) VALUES (?, ?, ?, ?, ?, ?)",
        ("router", "192.0.2.61", 23, "tcp", past_exp, "Expired test"),
    )

    filter_template_resp = {
        "rule": {
            "interface": {
                "wan": {"value": "WAN", "selected": 0},
                "lan": {"value": "LAN", "selected": 1},
                "opt1": {"value": "TRANSIT_NET", "selected": 0},
            }
        }
    }
    stale_opnsense_rows = [
        # Old sequence=5 rule on LAN -> must be replaced by seq=9 + duplicated to opt1 (direction=any)
        {
            "uuid": "u-old-seq5",
            "enabled": "1",
            "sequence": "5",
            "action": "block",
            "quick": "1",
            "interface": "lan",
            "direction": "in",
            "protocol": "TCP",
            "source_net": "192.0.2.60",
            "destination_port": "22",
            "description": "SENTINEL-PORT-BLOCK:192.0.2.60:22:tcp",
        },
        # Orphaned rule for expired ban -> must be deleted
        {
            "uuid": "u-orphan-exp",
            "enabled": "1",
            "sequence": "9",
            "action": "block",
            "quick": "1",
            "interface": "lan",
            "direction": "in",
            "protocol": "TCP",
            "source_net": "192.0.2.61",
            "destination_port": "23",
            "description": "SENTINEL-PORT-BLOCK:192.0.2.61:23:tcp",
        },
    ]
    synced_opnsense_rows = [
        {
            "uuid": "u-new-lan",
            "enabled": "1",
            "sequence": "9",
            "action": "block",
            "quick": "1",
            "interface": "lan",
            "direction": "in",
            "protocol": "TCP",
            "source_net": "192.0.2.60",
            "destination_port": "22",
            "description": "SENTINEL-PORT-BLOCK:192.0.2.60:22:tcp",
        },
        {
            "uuid": "u-new-opt1",
            "enabled": "1",
            "sequence": "9",
            "action": "block",
            "quick": "1",
            "interface": "opt1",
            "direction": "any",
            "protocol": "TCP",
            "source_net": "192.0.2.60",
            "destination_port": "22",
            "description": "SENTINEL-PORT-BLOCK:192.0.2.60:22:tcp",
        },
    ]

    async def fake_request(self, method, path, *, json_body=None, params=None):
        if method == "GET" and path == "/api/firewall/filter/get_rule":
            return True, filter_template_resp, ""
        raise AssertionError(f"Unexpected _request call: {method} {path}")

    try:
        with settings.override(
            router_monitor_enable=True,
            router_type="opnsense",
            opnsense_api_url="https://127.0.0.1:8443",
            opnsense_api_key="k",
            opnsense_api_secret="s",
            opnsense_lan_interface="lan",
            opnsense_transit_interfaces=["TRANSIT_NET"],
            opnsense_transit_direction="any",
            opnsense_port_block_sequence="9",
        ):
            # 1. Reconcile migrates seq=5, deletes orphan, adds seq=9 on lan & opt1 (direction=any)
            with (
                patch.object(OPNsenseAPIClient, "_request", new=fake_request),
                patch.object(OPNsenseAPIClient, "search_rules", AsyncMock(return_value=(True, stale_opnsense_rows, ""))),
                patch.object(OPNsenseAPIClient, "delete_rule", AsyncMock(return_value=(True, ""))) as mock_del,
                patch.object(OPNsenseAPIClient, "add_rule", AsyncMock(side_effect=[(True, "u-new-lan", ""), (True, "u-new-opt1", "")])) as mock_add,
                patch.object(OPNsenseAPIClient, "apply_filter", AsyncMock(return_value=(True, ""))) as mock_apply,
                patch.object(OPNsenseAPIClient, "kill_states", AsyncMock(return_value=(True, ""))) as mock_kill,
            ):
                changed = await reconcile_router_port_bans()
                assert changed == 4  # 2 deletes + 2 adds
                assert {c.args[0] for c in mock_del.call_args_list} == {"u-old-seq5", "u-orphan-exp"}
                assert len(mock_add.call_args_list) == 2
                lan_payload = mock_add.call_args_list[0].args[0]
                opt1_payload = mock_add.call_args_list[1].args[0]
                assert lan_payload["interface"] == "lan"
                assert lan_payload["sequence"] == "9"
                assert "direction" not in lan_payload
                assert opt1_payload["interface"] == "opt1"
                assert opt1_payload["sequence"] == "9"
                assert opt1_payload["direction"] == "any"
                mock_apply.assert_awaited_once()
                mock_kill.assert_awaited_once_with("192.0.2.60")

            # 2. Second pass when OPNsense already matches is a complete no-op
            with (
                patch.object(OPNsenseAPIClient, "_request", new=fake_request),
                patch.object(OPNsenseAPIClient, "search_rules", AsyncMock(return_value=(True, synced_opnsense_rows, ""))),
                patch.object(OPNsenseAPIClient, "delete_rule", AsyncMock()) as mock_del2,
                patch.object(OPNsenseAPIClient, "add_rule", AsyncMock()) as mock_add2,
                patch.object(OPNsenseAPIClient, "apply_filter", AsyncMock()) as mock_apply2,
                patch.object(OPNsenseAPIClient, "kill_states", AsyncMock()) as mock_kill2,
            ):
                changed2 = await reconcile_router_port_bans()
                assert changed2 == 0
                mock_del2.assert_not_awaited()
                mock_add2.assert_not_awaited()
                mock_apply2.assert_not_awaited()
                mock_kill2.assert_not_awaited()
    finally:
        opnsense_api_mod._interface_map_cache.clear()
        await execute_write("DELETE FROM temp_port_bans WHERE server_ip = 'router'")

