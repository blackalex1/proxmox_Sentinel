import io
import json
import os
import socket
from unittest.mock import patch

from updater.core.network import NetworkManager, _pick_free_port_pair


def test_pick_free_port_pair_skips_occupied_port():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    occupied = sock.getsockname()[1]
    try:
        chosen = _pick_free_port_pair(preferred=occupied)
        assert chosen != occupied
    finally:
        sock.close()


def test_network_manager_uses_isolated_workdir_and_cleans_up(tmp_path):
    bot_bin = tmp_path / "bot" / "bin"
    bot_cfg = tmp_path / "bot" / "config"
    bot_bin.mkdir(parents=True)
    bot_cfg.mkdir(parents=True)
    (tmp_path / "bot" / "main.py").write_text("# stub\n", encoding="utf-8")
    (bot_cfg / ".env").write_text(
        "PROXY_URL=ss://Y2hhY2hhMjAtaWV0Zi1wb2x5MTMwNTpwYXNz@192.168.1.30:20136#bot-bot\n",
        encoding="utf-8",
    )

    # Создаём фиктивные бинарники ядра, чтобы _ensure_rotator_prerequisites вернул True
    lib_ext = ".dll" if os.name == "nt" else ".so"
    exe_ext = ".exe" if os.name == "nt" else ""
    (bot_bin / f"libsentinel-core{lib_ext}").write_bytes(b"stub")
    (bot_bin / f"sentinel-core{exe_ext}").write_bytes(b"stub")
    (bot_bin / f"sing-box{exe_ext}").write_bytes(b"stub")

    mgr = NetworkManager(project_dir=str(tmp_path), auto_mode=True, allow_env=True)
    captured = {}

    class _FakeProc:
        def __init__(self, cmd):
            captured["cmd"] = list(cmd)
            wd_idx = cmd.index("--work-dir") + 1
            port_idx = cmd.index("--port") + 1
            captured["work_dir"] = cmd[wd_idx]
            captured["port"] = int(cmd[port_idx])
            ready = json.dumps({
                "success": True,
                "running": True,
                "proxyUrl": f"socks5://127.0.0.1:{captured['port']}",
            })
            self.stdout = io.StringIO(ready + "\n")

        def poll(self):
            return None

        def terminate(self):
            pass

        def wait(self, timeout=None):
            return 0

    with patch("updater.core.network.subprocess.Popen", side_effect=lambda cmd, **kw: _FakeProc(cmd)):
        proxy_url = mgr.setup_network()

    assert proxy_url == f"socks5://127.0.0.1:{captured['port']}"
    assert "--work-dir" in captured["cmd"]
    assert captured["work_dir"] != str(bot_bin)
    assert os.path.isdir(captured["work_dir"])
    assert captured["cmd"][captured["cmd"].index("--target-host") + 1] == "objects.githubusercontent.com"

    work_dir_path = captured["work_dir"]
    mgr.cleanup()
    assert not os.path.exists(work_dir_path)


def test_network_manager_cleans_workdir_on_rotator_failure(tmp_path):
    bot_bin = tmp_path / "bot" / "bin"
    bot_cfg = tmp_path / "bot" / "config"
    bot_bin.mkdir(parents=True)
    bot_cfg.mkdir(parents=True)
    (tmp_path / "bot" / "main.py").write_text("# stub\n", encoding="utf-8")
    (bot_cfg / ".env").write_text(
        "PROXY_URL=ss://Y2hhY2hhMjAtaWV0Zi1wb2x5MTMwNTpwYXNz@192.168.1.30:20136#bot-bot\n",
        encoding="utf-8",
    )

    lib_ext = ".dll" if os.name == "nt" else ".so"
    exe_ext = ".exe" if os.name == "nt" else ""
    (bot_bin / f"libsentinel-core{lib_ext}").write_bytes(b"stub")
    (bot_bin / f"sentinel-core{exe_ext}").write_bytes(b"stub")
    (bot_bin / f"sing-box{exe_ext}").write_bytes(b"stub")

    mgr = NetworkManager(project_dir=str(tmp_path), auto_mode=True, allow_env=True)
    captured = {}

    class _FailProc:
        def __init__(self, cmd):
            wd_idx = cmd.index("--work-dir") + 1
            captured["work_dir"] = cmd[wd_idx]
            err_line = json.dumps({"success": False, "error": "singbox tunnel failed probe"})
            self.stdout = io.StringIO(err_line + "\n")

        def poll(self):
            return 1

        def terminate(self):
            pass

        def wait(self, timeout=None):
            return 1

    with patch("updater.core.network.subprocess.Popen", side_effect=lambda cmd, **kw: _FailProc(cmd)):
        proxy_url = mgr.setup_network()

    assert proxy_url is None
    assert not os.path.exists(captured["work_dir"])
