"""Regression tests for BUG-05, BUG-06, BUG-08.1, BUG-08.2, BUG-08.3, and BUG-08.4."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest

_CONTROLLER_ROOT = str(Path(__file__).resolve().parent.parent)
if _CONTROLLER_ROOT not in sys.path:
    sys.path.insert(0, _CONTROLLER_ROOT)

from core import db as db_mod
from core.config import settings
from core.spectre_client.client import SpectrePanelInstance
from core.spectre_client.manager import SpectreClientManager
from modules.proxmox.monitor import auth as auth_mod
from modules.proxmox.monitor.runner import _build_2fa_log_path, _prune_stale_audit_log_ids
from modules.router.backends.opnsense import OPNsenseRouterBackend
from scripts import cleanup_stale_state
from updater.core.common import cleanup_stale_bin_temp_files


@pytest.mark.asyncio
async def test_panel_instance_close_drains_inflight_and_prevents_leak():
    """BUG-05: close() waits for in-flight requests to finish and prevents post-close ClientSession creation."""
    panel = SpectrePanelInstance("Test", "http://127.0.0.1:2053", "tok", "ui", "lxc", "901")

    entered_request = asyncio.Event()
    release_request = asyncio.Event()

    class _SlowCtx:
        async def __aenter__(self):
            entered_request.set()
            await release_request.wait()
            resp = MagicMock()
            resp.status = 200
            resp.json = AsyncMock(return_value={"success": True})
            return resp

        async def __aexit__(self, exc_type, exc, tb):
            return None

    fake_session = MagicMock()
    fake_session.closed = False
    fake_session.request = MagicMock(return_value=_SlowCtx())
    fake_session.close = AsyncMock()

    with patch("aiohttp.ClientSession", return_value=fake_session):
        req_task = asyncio.create_task(panel.request("GET", "/api/test"))
        await entered_request.wait()

        close_task = asyncio.create_task(panel.close())
        await asyncio.sleep(0.05)
        # Session must NOT close while request is still executing inside context
        assert fake_session.close.await_count == 0

        release_request.set()
        ok, data = await req_task
        await close_task

        assert ok is True
        assert data == {"success": True}
        assert fake_session.close.await_count == 1

        # Subsequent calls after close must abort without spawning a new session
        ok2, err2 = await panel.request("GET", "/api/test")
        assert ok2 is False
        assert "closed" in err2["error"].lower()


@pytest.mark.asyncio
async def test_discover_panels_reuses_unchanged_instances_and_closes_removed():
    """BUG-05: unchanged panels keep their existing SpectrePanelInstance & open session across discovery cycles."""
    manager = SpectreClientManager()
    kept_panel = SpectrePanelInstance(
        "CT 901",
        "http://10.0.0.11:2053",
        "tok1",
        "ui1",
        "lxc",
        "901",
        env_path="/opt/p/.env",
        pve_host_id="local",
    )
    removed_panel = SpectrePanelInstance(
        "VPS 198.51.100.10",
        "http://198.51.100.10:2053",
        "tok2",
        "ui2",
        "vps",
        "198.51.100.10",
        env_path="/opt/p/.env",
    )

    kept_close = AsyncMock()
    removed_close = AsyncMock()
    kept_panel.close = kept_close
    removed_panel.close = removed_close
    manager._panels = {"lxc_901": kept_panel, "vps_198.51.100.10": removed_panel}

    mock_proxmox = MagicMock()
    mock_proxmox.host_id = "local"
    mock_proxmox.is_local = True
    mock_proxmox.get_nodes.return_value = [{"node": "pve1"}]
    mock_proxmox.get_vms.return_value = [{"type": "lxc", "status": "running", "vmid": 901, "name": "CT 901 (Renamed)"}]
    mock_proxmox.get_lxc_ip.return_value = "10.0.0.11"
    manager.configure(lxc_provider=mock_proxmox)

    async def fake_discover_cfg(_runner, _paths, ip=None):
        return (
            {"PANEL_PORT": "2053", "API_TOKEN": "tok1", "PANEL_SECRET_PATH": "ui1_new"},
            "/opt/p2/.env",
        )

    with (
        patch.object(settings, "proxmox_host", "10.0.0.2:8006"),
        patch.object(settings, "remote_monitor_enable", False),
        patch.object(type(settings), "get_spectre_panels", return_value=[]),
        patch("core.spectre_client.manager._discover_panel_config", side_effect=fake_discover_cfg),
        patch("core.spectre_client.manager.probe_panel_url", AsyncMock(return_value="http://10.0.0.11:2053")),
    ):
        await manager.discover_panels()

    assert manager._last_discovery_complete is True
    assert manager._panels["lxc_901"] is kept_panel
    assert kept_panel.name == "LXC 901 (CT 901 (Renamed))"
    assert kept_panel.secret_path == "ui1_new"
    assert kept_panel.env_path == "/opt/p2/.env"
    assert "vps_198.51.100.10" not in manager._panels
    kept_close.assert_not_awaited()
    removed_close.assert_awaited_once()


@pytest.mark.asyncio
async def test_panel_request_empty_str_exception_logs_class_name(caplog):
    """BUG-08.2: empty str(exc) errors log and return type(exc).__name__ instead of blank text."""
    panel = SpectrePanelInstance("VPS Test", "http://198.51.100.20:2053", "tok", "ui", "vps", "198.51.100.20")

    class _RaiseOnEnter:
        async def __aenter__(self):
            raise asyncio.TimeoutError()

        async def __aexit__(self, exc_type, exc, tb):
            return None

    fake_session = MagicMock()
    fake_session.closed = False
    fake_session.request = MagicMock(return_value=_RaiseOnEnter())

    with caplog.at_level(logging.ERROR), patch("aiohttp.ClientSession", return_value=fake_session):
        ok, err = await panel.request("GET", "/api/audit")

    assert ok is False
    assert err["error"] == "TimeoutError"
    assert any("TimeoutError" in rec.getMessage() for rec in caplog.records)


@pytest.mark.asyncio
async def test_remote_node_pvedaemon_probe_cache_and_results():
    """BUG-06: skip remote pvedaemon tailer on journalctl-only hosts and cache result."""
    auth_mod._remote_pvedaemon_probe_cache.clear()
    server = {"ip": "198.51.100.40", "port": 22, "user": "bot", "key": "/tmp/key"}

    with patch(
        "core.remote_ssh.run_remote_ssh_cmd",
        AsyncMock(return_value=(True, "NO", "")),
    ) as mock_ssh:
        assert await auth_mod._remote_node_needs_pvedaemon_tailer("pve_a", server) is False
        assert await auth_mod._remote_node_needs_pvedaemon_tailer("pve_a", server) is False
        assert mock_ssh.await_count == 1

    # On SSH failure, return False without sticky caching
    auth_mod._remote_pvedaemon_probe_cache.clear()
    with patch(
        "core.remote_ssh.run_remote_ssh_cmd",
        AsyncMock(return_value=(False, "", "timeout")),
    ):
        assert await auth_mod._remote_node_needs_pvedaemon_tailer("pve_retry", server) is False
    assert "pve_retry" not in auth_mod._remote_pvedaemon_probe_cache

    auth_mod._remote_pvedaemon_probe_cache.clear()
    with patch(
        "core.remote_ssh.run_remote_ssh_cmd",
        AsyncMock(return_value=(True, "YES", "")),
    ):
        assert await auth_mod._remote_node_needs_pvedaemon_tailer("pve_b", server) is True


def test_build_2fa_log_path_and_audit_id_pruning():
    """BUG-08.1 & BUG-08.4: derive 2fa.log cleanly and prune stale audit_log_last_ids safely."""
    assert _build_2fa_log_path("/opt/sentinel-panel/config/.env") == "/opt/sentinel-panel/config/2fa.log"
    assert _build_2fa_log_path("/opt/my.env/panel/.env") == "/opt/my.env/panel/2fa.log"
    assert _build_2fa_log_path(".env") == "2fa.log"
    assert _build_2fa_log_path("") == ""

    fake_mgr = MagicMock()
    fake_mgr.iter_panel_keys.return_value = ["lxc_102"]
    fake_mgr._last_discovery_complete = False
    fake_settings = MagicMock()
    fake_settings.get_remote_server_ips.return_value = ["198.51.100.50"]

    ids = {
        "lxc_102": 50,
        "lxc_101": 12,
        "vps_198.51.100.50": 80,
        "vps_203.0.113.99": 99,
    }
    changed = _prune_stale_audit_log_ids(ids, fake_mgr, fake_settings)
    assert changed is True
    # Only decommissioned unconfigured VPS is pruned while discovery is incomplete
    assert "vps_203.0.113.99" not in ids
    assert "lxc_101" in ids
    assert "vps_198.51.100.50" in ids

    fake_mgr._last_discovery_complete = True
    assert _prune_stale_audit_log_ids(ids, fake_mgr, fake_settings) is True
    assert ids == {"lxc_102": 50}


@pytest.mark.asyncio
async def test_opnsense_ban_port_uses_configured_sequence_not_5():
    """BUG-08.3: OPNsense SENTINEL-PORT-BLOCK rules avoid manual rule sequence=5 collision."""
    captured = []

    async def fake_add_rule(payload):
        captured.append(payload)
        return True, "uuid-1", ""

    fake_api = MagicMock()
    fake_api.is_configured = True
    fake_api.resolve_interface_keys = AsyncMock(return_value=(True, ["lan"], ""))
    fake_api.add_rule = AsyncMock(side_effect=fake_add_rule)
    fake_api.apply_filter = AsyncMock(return_value=(True, ""))

    backend = OPNsenseRouterBackend()
    with (
        patch.object(backend, "_get_api", return_value=fake_api),
        patch.object(backend, "_delete_rules_by_description", AsyncMock()),
        patch.object(backend, "_kill_ip_states", AsyncMock()),
        patch.object(settings, "opnsense_lan_interface", "lan"),
        patch.object(settings, "opnsense_port_block_sequence", "9"),
    ):
        ok, _ = await backend.ban_port("192.0.2.50", 22, "tcp")

    assert ok is True
    assert len(captured) == 1
    assert captured[0]["sequence"] == "9"


def test_cleanup_stale_bin_temp_files(tmp_path):
    """BUG-08.4: clean dead-PID and old non-PID *.tmp.* files while keeping live PID and real binaries."""
    live_tmp = tmp_path / f"libsentinel-core.so.tmp.{os.getpid()}"
    dead_tmp = tmp_path / "libsentinel-core.so.tmp.999999"
    old_nonpid_tmp = tmp_path / "sentinel-core.tmp.oldpart"
    real_lib = tmp_path / "libsentinel-core-linux-amd64.so"

    for p in (live_tmp, dead_tmp, old_nonpid_tmp, real_lib):
        p.write_bytes(b"data")

    stale_mtime = 1_000_000.0
    os.utime(live_tmp, (stale_mtime, stale_mtime))
    os.utime(dead_tmp, (stale_mtime, stale_mtime))
    os.utime(old_nonpid_tmp, (stale_mtime, stale_mtime))

    removed = cleanup_stale_bin_temp_files(str(tmp_path), max_age_sec=60.0)
    assert removed == 2
    assert not dead_tmp.exists()
    assert not old_nonpid_tmp.exists()
    assert live_tmp.exists()
    assert real_lib.exists()


@pytest.mark.asyncio
async def test_prune_stale_bot_state_and_cli(tmp_path, monkeypatch, capsys):
    """BUG-08.4: prune_stale_bot_state and cleanup_stale_state CLI cleanly remove stale records."""
    db_file = tmp_path / "test_prune.db"
    monkeypatch.setattr(db_mod, "DB_FILE", str(db_file))
    db_mod.init_db()

    await db_mod.set_state("audit_log_last_ids", {"lxc_102": 10, "vps_203.0.113.99": 5})
    await db_mod.save_node_whitelists({"global": ["192.0.2.10:22"], "lxc_999": ["10.0.0.5"]})
    await db_mod.add_router_allowed_port("192.0.2.92", 8080, "tcp")
    await db_mod.add_router_allowed_port("192.0.2.10", 22, "tcp")
    await db_mod.approve_ip("user_alpha", "198.51.100.11")
    await db_mod.approve_ip("user_alpha", "198.51.100.12")

    dry = await db_mod.prune_stale_bot_state(
        audit_keys=["vps_203.0.113.99"],
        whitelist_nodes=["lxc_999"],
        router_clients=["192.0.2.92"],
        approved_pairs=[("user_alpha", "198.51.100.11")],
        dry_run=True,
    )
    assert dry["audit_log_last_ids_removed"] == ["vps_203.0.113.99"]
    assert dry["ips_node_whitelists_removed"] == ["lxc_999"]
    assert dry["router_allowed_ports_removed"] == 1
    assert dry["approved_ips_removed"] == 1
    assert "vps_203.0.113.99" in (await db_mod.get_state("audit_log_last_ids", {}))

    applied = await db_mod.prune_stale_bot_state(
        audit_keys=["vps_203.0.113.99"],
        whitelist_nodes=["lxc_999"],
        router_clients=["192.0.2.92"],
        approved_pairs=[("user_alpha", "198.51.100.11")],
        dry_run=False,
    )
    assert applied["dry_run"] is False
    assert await db_mod.get_state("audit_log_last_ids", {}) == {"lxc_102": 10}
    assert await db_mod.get_node_whitelists() == {"global": ["192.0.2.10:22"]}
    assert [r["client_ip"] for r in await db_mod.get_router_allowed_ports()] == ["192.0.2.10"]
    assert await db_mod.is_ip_approved("user_alpha", "198.51.100.11") is False
    assert await db_mod.is_ip_approved("user_alpha", "198.51.100.12") is True


def test_cleanup_stale_state_cli(tmp_path, capsys):
    """BUG-08.4: cleanup_stale_state CLI supports dry-run and actual pruning on target SQLite DB."""
    db_file = tmp_path / "test_cli.db"
    orig_db = db_mod.DB_FILE
    try:
        db_mod.DB_FILE = str(db_file)
        db_mod.init_db()
        asyncio.run(db_mod.approve_ip("user_beta", "198.51.100.33"))

        rc_dry = cleanup_stale_state.main(
            [
                "--db-path",
                str(db_file),
                "--prune-approved-ip",
                "198.51.100.33",
                "--dry-run",
            ]
        )
        assert rc_dry == 0
        out_dry = json.loads(capsys.readouterr().out)
        assert out_dry["approved_ips_removed"] == 1
        assert asyncio.run(db_mod.is_ip_approved("user_beta", "198.51.100.33")) is True

        rc_apply = cleanup_stale_state.main(
            [
                "--db-path",
                str(db_file),
                "--prune-approved-ip",
                "198.51.100.33",
            ]
        )
        assert rc_apply == 0
        out_apply = json.loads(capsys.readouterr().out)
        assert out_apply["approved_ips_removed"] == 1
        assert asyncio.run(db_mod.is_ip_approved("user_beta", "198.51.100.33")) is False
    finally:
        db_mod.DB_FILE = orig_db
