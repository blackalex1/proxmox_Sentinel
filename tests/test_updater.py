"""Tests for Modular Sentinel Controller Updater."""

import os
import pytest
from unittest.mock import MagicMock, patch

from updater.core.downloader import Downloader
from updater.core.sentinel_core import SentinelCoreManager
from updater.controller.engines import ProxyEngineManager
from updater.core.git import GitManager


def test_downloader_compute_sha256(tmp_path):
    f = tmp_path / "sample.txt"
    f.write_text("sentinel-core-test", encoding="utf-8")
    h = Downloader.compute_sha256(str(f))
    assert isinstance(h, str)
    assert len(h) == 64


def test_core_manager_platform_info():
    mgr = SentinelCoreManager(bin_dir=".")
    os_name, arch, ext = mgr._get_platform_info()
    assert os_name in ("windows", "linux", "darwin")
    assert arch in ("amd64", "arm64", "armv7")
    assert ext in (".dll", ".so", ".dylib")


def test_proxy_engine_manager_platform_info():
    mgr = ProxyEngineManager(bin_dir=".")
    os_name, arch_sb, arch_xray = mgr._get_platform_info()
    assert os_name in ("windows", "linux", "darwin")
    assert arch_sb in ("amd64", "arm64", "armv7", "386")
    assert arch_xray in ("64", "arm64-v8a", "arm32-v7a", "32")


def test_downloader_fetch_github_api():
    downloader = Downloader()
    mock_proc = MagicMock()
    mock_proc.returncode = 0
    mock_proc.stdout = '{"tag_name": "v0.0.1"}'
    with patch("shutil.which", return_value="curl"), patch("subprocess.run", return_value=mock_proc):
        res = downloader.fetch_github_api("https://api.github.com/repos/test/releases/latest")
        assert res == {"tag_name": "v0.0.1"}


def test_proxy_engine_manager_delegates_directly_to_sentinel_core(tmp_path):
    mgr = ProxyEngineManager(bin_dir=str(tmp_path), proxy_url="socks5://127.0.0.1:10808")
    os_name, arch_sb, _ = mgr._get_platform_info()
    exe_ext = ".exe" if os_name == "windows" else ""
    sc_bin = tmp_path / f"sentinel-core-{os_name}-{arch_sb}{exe_ext}"
    sc_bin.write_bytes(b"bin")
    sb_bin = tmp_path / ("sing-box.exe" if os_name == "windows" else "sing-box")
    xray_bin = tmp_path / ("xray.exe" if os_name == "windows" else "xray")

    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if "sing-box" in cmd:
            sb_bin.write_bytes(b"sb")
        if "xray" in cmd:
            xray_bin.write_bytes(b"xr")
        m = MagicMock()
        m.returncode = 0
        m.stdout = '{"success": true}'
        m.stderr = ""
        return m

    with patch("subprocess.run", side_effect=fake_run):
        assert mgr.download_singbox(tag="1.12.0") is True
        assert mgr.download_xray(tag="v26.1.1") is True

    assert any("artifacts-download" in c and "sing-box" in c and "--version" in c and "v1.12.0" in c for c in calls)
    assert any("artifacts-download" in c and "xray" in c and "--version" in c and "v26.1.1" in c for c in calls)
    assert any("geo-download" in c and "--bin-dir" in c for c in calls)


def test_updater_main_lazy_runner_imports():
    import sys
    for mod_name in ("updater.main", "updater.controller.runner", "updater.panel.runner"):
        sys.modules.pop(mod_name, None)

    import updater.main as u_main

    assert "updater.controller.runner" not in sys.modules
    assert "updater.panel.runner" not in sys.modules
    assert u_main._import_controller_runner().__name__ == "ControllerRunner"
    assert u_main._import_panel_runner().__name__ == "PanelRunner"


def test_sync_updater_check_and_sync(tmp_path):
    import importlib.util
    import shutil
    from pathlib import Path

    controller_root = Path(__file__).resolve().parent.parent
    script_path = controller_root / "scripts" / "sync_updater.py"
    spec = importlib.util.spec_from_file_location("sync_updater", script_path)
    sync_updater = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(sync_updater)

    # Real controller/updater and updater/updater in the workspace must stay aligned
    assert sync_updater.main(["--check"]) == 0

    src = tmp_path / "src_updater"
    dst = tmp_path / "dst_updater"
    shutil.copytree(
        controller_root / "updater",
        src,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    shutil.copytree(src, dst)

    # Simulate TargetType.AUTO + drift + stale file
    cfg_text = (dst / "config.py").read_text(encoding="utf-8")
    (dst / "config.py").write_text(
        cfg_text.replace("TargetType.CONTROLLER", "TargetType.AUTO"),
        encoding="utf-8",
    )
    (dst / "main.py").write_text("# drifted\n", encoding="utf-8")
    stale_file = dst / "core" / "stale_helper.py"
    stale_file.write_text("# obsolete\n", encoding="utf-8")

    assert sync_updater.main(["--check", "--src", str(src), "--dst", str(dst)]) == 1
    assert sync_updater.main(["--sync", "--src", str(src), "--dst", str(dst)]) == 0
    assert not stale_file.exists()
    assert "TargetType.AUTO" in (dst / "config.py").read_text(encoding="utf-8")
    assert sync_updater.main(["--check", "--src", str(src), "--dst", str(dst)]) == 0


def test_proxy_engine_manager_resolves_sha256_fallback_to_json(tmp_path):
    mgr = ProxyEngineManager(bin_dir=str(tmp_path))
    os_name, arch_sb, _ = mgr._get_platform_info()
    exe_ext = ".exe" if os_name == "windows" else ""
    sc_bin = tmp_path / f"sentinel-core-{os_name}-{arch_sb}{exe_ext}"
    sc_bin.write_bytes(b"bin")
    sb_bin = tmp_path / ("sing-box.exe" if os_name == "windows" else "sing-box")

    ext = ".zip" if os_name == "windows" else ".tar.gz"
    asset_name = f"sing-box-1.14.11-{os_name}-{arch_sb}{ext}"
    digest_hex = "4ee312005becc6cdb9315508f42238d2908eac62cde895d2000aa278ec7feeec"

    calls = []

    def fake_cli(cmd, **kwargs):
        calls.append(cmd)
        m = MagicMock()
        if "--json" in cmd:
            sb_bin.write_bytes(b"sb-new")
            m.returncode = 0
            m.stdout = '{"success": true}'
            m.stderr = ""
        else:
            m.returncode = 1
            m.stdout = '{"success": false, "error": "checksums.txt missing"}'
            m.stderr = ""
        return m

    api_resp = {
        "tag_name": "v1.14.11",
        "assets": [
            {
                "name": asset_name,
                "browser_download_url": f"https://github.com/SagerNet/sing-box/releases/download/v1.14.11/{asset_name}",
                "digest": f"sha256:{digest_hex}",
            }
        ],
    }

    with patch("subprocess.run", side_effect=fake_cli), patch.object(
        mgr.downloader, "fetch_github_api", return_value=api_resp
    ):
        assert mgr.download_singbox(tag="v1.14.11") is True

    json_calls = [c for c in calls if "--json" in c]
    assert len(json_calls) == 1
    import json
    payload = json.loads(json_calls[0][json_calls[0].index("--json") + 1])
    assert payload["sha256"] == digest_hex
    assert payload["version"] == "v1.14.11"
    assert asset_name in payload["downloadUrl"]


