import ctypes
import json
import logging
import os
import platform
import re
import sys
import threading
from typing import Any, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

_SENTINEL_LIB: Optional[ctypes.CDLL] = None
_SENTINEL_LIB_TRIED: bool = False
_LIB_LOCK = threading.Lock()


def _detect_os_arch() -> Tuple[str, str]:
    is_windows = sys.platform == "win32" or os.name == "nt"
    is_darwin = sys.platform == "darwin"
    os_tag = "windows" if is_windows else ("darwin" if is_darwin else "linux")
    raw_arch = platform.machine().lower()
    if any(x in raw_arch for x in ("aarch64", "arm64")):
        arch = "arm64"
    elif "arm" in raw_arch:
        arch = "armv7"
    else:
        arch = "amd64"
    return os_tag, arch


def _find_sentinel_core_lib_path() -> Optional[str]:
    """Finds the sentinel-core shared library (.dll, .so, .dylib) on Windows, Linux, or macOS."""
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    project_root = os.path.dirname(base_dir)
    os_tag, arch = _detect_os_arch()

    if os_tag == "windows":
        lib_names = [
            f"libsentinel-core-windows-{arch}.dll",
            "libsentinel-core.dll",
            "sentinel-core.dll",
        ]
    elif os_tag == "darwin":
        lib_names = [
            f"libsentinel-core-darwin-{arch}.dylib",
            "libsentinel-core.dylib",
            "sentinel-core.dylib",
        ]
    else:
        lib_names = [
            f"libsentinel-core-linux-{arch}.so",
            "libsentinel-core.so",
            "sentinel-core.so",
            "libsentinel_core_16k_arm64.so",
        ]

    candidate_dirs = [
        os.path.join(base_dir, "bin"),
        os.path.join(project_root, "bin"),
        "/usr/local/lib",
        "/usr/lib",
        os.path.join(os.path.dirname(project_root), "sentinel_core"),
        os.path.join(os.path.dirname(project_root), "sentinel_core", "dist"),
        os.path.join(os.path.dirname(project_root), "sentinel_core", "bin"),
        os.path.join(os.path.dirname(project_root), "panel", "bin"),
    ]

    for d in candidate_dirs:
        for name in lib_names:
            p = os.path.join(d, name)
            if os.path.isfile(p) and os.path.getsize(p) > 3 * 1024 * 1024:
                return p

    try:
        from ctypes.util import find_library
        sys_lib = find_library("sentinel-core") or find_library("libsentinel-core")
        if sys_lib:
            return sys_lib
    except Exception:
        pass

    return None


def _init_sentinel_lib(lib: Any) -> Any:
    """Configures argtypes and restype for all exported Sentinel C-FFI functions."""
    if hasattr(lib, "SentinelFreeString"):
        try:
            lib.SentinelFreeString.argtypes = [ctypes.c_void_p]
            lib.SentinelFreeString.restype = None
        except (AttributeError, TypeError):
            pass

    func_signatures = [
        ("SentinelGetEngineVersion", []),
        ("SentinelParseIptablesLine", [ctypes.c_char_p, ctypes.c_int]),
        ("SentinelClassifyConnection", [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p]),
        ("SentinelFindRealVPNClientIP", [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.c_char_p]),
        ("SentinelFindXrayClientEmail", [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_int]),
        ("SentinelFindHysteriaClientEmail", [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_int]),
        ("SentinelFindClientIPForEmail", [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]),
        ("SentinelParseAuthLogLine", [ctypes.c_char_p]),
        ("SentinelParseRouterConntrackLine", [ctypes.c_char_p]),
        ("SentinelParseRouterIptablesLine", [ctypes.c_char_p]),
        ("SentinelParseRouterFilterlogLine", [ctypes.c_char_p]),
        ("SentinelPing", [ctypes.c_char_p, ctypes.c_int, ctypes.c_int]),
        ("SentinelParseURI", [ctypes.c_char_p]),
        ("SentinelGenerateURI", [ctypes.c_char_p]),
        ("SentinelGetSecuritySchema", [ctypes.c_char_p]),
        ("SentinelParseSubscription", [ctypes.c_char_p]),
        ("SentinelBatchCheckProxies", [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]),
        ("SentinelFindFastestProxy", [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]),
        ("SentinelBuildFailoverClientConfig", [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.c_char_p]),
        ("SentinelSetLanguage", [ctypes.c_char_p]),
        ("SentinelStartSecurityPipeline", [ctypes.c_char_p]),
        ("SentinelPollSecurityEvent", [ctypes.c_int]),
        ("SentinelStopSecurityPipeline", []),
        ("SentinelProcessTrafficLine", [ctypes.c_char_p, ctypes.c_char_p]),
        ("SentinelConfigureRouterThreatDetector", [ctypes.c_char_p]),
        ("SentinelRotatorStart", [ctypes.c_char_p]),
        ("SentinelRotatorStartNode", [ctypes.c_char_p]),
        ("SentinelRotatorStop", []),
        ("SentinelRotatorStatus", []),
        ("SentinelRotatorRefreshCache", [ctypes.c_char_p]),
        ("SentinelRotatorProbeProxy", [ctypes.c_char_p]),
        ("SentinelGetPublicIP", [ctypes.c_int, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int]),
        ("SentinelLookupGeoIP", [ctypes.c_char_p, ctypes.c_int]),
        ("SentinelEnsureSelfSignedCert", [ctypes.c_char_p]),
        ("SentinelInspectCertStatus", [ctypes.c_char_p]),
        ("SentinelListReleases", [ctypes.c_char_p]),
        ("SentinelCheckReleaseUpdate", [ctypes.c_char_p]),
        ("SentinelDownloadCoreArtifact", [ctypes.c_char_p]),
        ("SentinelDownloadGeoFiles", [ctypes.c_char_p]),
        ("SentinelGetGeoFilesStatus", [ctypes.c_char_p]),
        ("SentinelValidateRuleOrConfig", [ctypes.c_char_p]),
        ("SentinelConfigureSecurityPipeline", [ctypes.c_char_p]),
        ("SentinelProcessAuthLogLineScoped", [ctypes.c_char_p, ctypes.c_char_p]),
        ("SentinelResetAuthScope", [ctypes.c_char_p]),
        ("SentinelEvaluateAlertThrottle", [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.c_int]),
        ("SentinelResetAlertThrottle", [ctypes.c_char_p]),
        ("SentinelIsPrivateIP", [ctypes.c_char_p]),
        ("SentinelValidateIPNoZone", [ctypes.c_char_p]),
        ("SentinelValidateIPOrPortRule", [ctypes.c_char_p]),
        ("SentinelParseProcNetTCP", [ctypes.c_char_p]),
        ("SentinelFindLocalBotSocketPorts", [ctypes.c_int, ctypes.c_char_p, ctypes.c_char_p]),
        ("SentinelMatchSSProcessByPort", [ctypes.c_char_p, ctypes.c_int]),
        ("SentinelParseSSHKeygenList", [ctypes.c_char_p]),
        ("SentinelParseAnsibleInventory", [ctypes.c_char_p]),
        ("SentinelExtractIptablesDeleteArgs", [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p]),
        ("SentinelExtractRouterBlockedIPs", [ctypes.c_char_p]),
    ]


    for name, argtypes in func_signatures:
        if hasattr(lib, name):
            try:
                func = getattr(lib, name)
                func.argtypes = argtypes
                func.restype = ctypes.c_void_p
            except (AttributeError, TypeError):
                pass

    return lib


def get_sentinel_lib() -> Optional[ctypes.CDLL]:
    """Returns the loaded ctypes.CDLL instance for sentinel-core, or None if unavailable."""
    global _SENTINEL_LIB, _SENTINEL_LIB_TRIED
    if _SENTINEL_LIB is not None:
        return _SENTINEL_LIB
    with _LIB_LOCK:
        if _SENTINEL_LIB is not None:
            return _SENTINEL_LIB
        if _SENTINEL_LIB_TRIED:
            return None

        _SENTINEL_LIB_TRIED = True
        lib_path = _find_sentinel_core_lib_path()
        if not lib_path:
            return None

        try:
            lib = ctypes.CDLL(lib_path)
            _init_sentinel_lib(lib)
            _SENTINEL_LIB = lib
            logger.info("sentinel_core_library_loaded", lib_path)
            return _SENTINEL_LIB
        except Exception as e:
            logger.warning("sentinel_core_bridge_call_failed", "load_lib", e)
            return None


def _ffi_call_str(func_name: str, *args) -> Optional[str]:
    """Calls a C-FFI function returning a Go allocated string, decodes utf-8, and frees memory via SentinelFreeString."""
    lib = get_sentinel_lib()
    if not lib:
        logger.error("sentinel-core shared library is not loaded; cannot execute %s", func_name)
        return None
    if not hasattr(lib, func_name):
        logger.error("sentinel-core shared library is missing symbol %s", func_name)
        return None

    func = getattr(lib, func_name)
    if hasattr(func, "restype") and func.restype != ctypes.c_void_p and func_name != "SentinelFreeString":
        func.restype = ctypes.c_void_p

    c_args = []
    for a in args:
        if isinstance(a, str):
            c_args.append(a.encode("utf-8"))
        elif isinstance(a, int):
            c_args.append(ctypes.c_int(a))
        elif isinstance(a, bytes):
            c_args.append(a)
        elif a is None:
            c_args.append(None)
        else:
            c_args.append(a)

    ptr = func(*c_args)
    if not ptr:
        return None
    try:
        raw_bytes = ctypes.cast(ptr, ctypes.c_char_p).value
        if raw_bytes is None:
            return None
        return raw_bytes.decode("utf-8", errors="replace")
    finally:
        if hasattr(lib, "SentinelFreeString"):
            lib.SentinelFreeString(ctypes.c_void_p(ptr))


def _ffi_call_json(func_name: str, *args) -> Optional[Any]:
    """Calls a C-FFI function and parses its JSON output."""
    raw = _ffi_call_str(func_name, *args)
    if raw is None or raw == "":
        return None
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {"raw": raw}


def parse_iptables_line(line: str, vpn_vmid: int = 100) -> Optional[Dict[str, Any]]:
    """Parses a netfilter/iptables kernel log line via sentinel-core C-FFI."""
    try:
        res = _ffi_call_json("SentinelParseIptablesLine", line, int(vpn_vmid))
        if isinstance(res, dict) and "proto" in res:
            return res
    except Exception as e:
        logger.debug("FFI parse_iptables_line error: %s", e)
    return None


def classify_connection(
    event: Dict[str, Any],
    policy: Optional[Dict[str, Any]] = None,
    lang: str = "ru"
) -> Tuple[str, str, str]:
    """
    Classifies a network event using sentinel-core security matrix via C-FFI.
    Returns tuple: (risk_level, label, description)
    risk_level is one of: 'INFO', 'WARNING', 'CRITICAL'
    """
    event_json = json.dumps(event)
    policy_json = json.dumps(policy or {})

    try:
        res = _ffi_call_json("SentinelClassifyConnection", event_json, policy_json, lang)
        if isinstance(res, dict) and "risk_level" in res:
            return res.get("risk_level", "INFO"), res.get("label", ""), res.get("description", "")
    except Exception as e:
        logger.debug("FFI classify_connection error: %s", e)

    from core.messages.traffic import get_traffic_text
    return (
        "INFO",
        get_traffic_text("core_unknown_activity_label"),
        get_traffic_text("core_unknown_activity_desc"),
    )


def find_real_vpn_client_ip(
    proto: str,
    container_ip: str,
    dst_ip: str,
    sport: int,
    dpt: int,
    conntrack_dump: str = ""
) -> Optional[str]:
    """Resolves the real client IP from conntrack NAT table via sentinel-core C-FFI."""
    if not conntrack_dump:
        for p in ("/proc/net/nf_conntrack", "/proc/net/ip_conntrack"):
            if os.path.exists(p):
                with open(p, "r", encoding="utf-8", errors="replace") as f:
                    conntrack_dump = f.read()
                if conntrack_dump:
                    break

    try:
        client_ip = _ffi_call_str("SentinelFindRealVPNClientIP", proto, container_ip, dst_ip, int(sport), int(dpt), conntrack_dump)
        if client_ip:
            return client_ip.strip()
    except Exception as e:
        logger.debug("FFI find_real_vpn_client_ip error: %s", e)
    return None


def find_xray_client_email(
    lines: List[str],
    dst_ip: Optional[str],
    dst_port: int,
    client_ip: Optional[str] = None,
    max_age_sec: int = 300
) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """
    Searches Xray and Sing-box log lines for client email, IP, and inbound tag via sentinel-core C-FFI.
    Returns: (email, ip, inbound_tag)
    """
    lines_json = json.dumps(lines)
    try:
        res = _ffi_call_json("SentinelFindXrayClientEmail", lines_json, client_ip or "", dst_ip or "", int(dst_port), int(max_age_sec))
        if isinstance(res, dict) and res.get("email"):
            return res.get("email"), res.get("ip") or client_ip, res.get("inbound_tag")
    except Exception as e:
        logger.debug("FFI find_xray_client_email error: %s", e)
    return None, None, None


def find_hysteria_client_email(
    lines: List[str],
    dst_ip: Optional[str],
    dst_port: int,
    max_age_sec: int = 300
) -> Optional[str]:
    """Searches Hysteria 2 log lines for client user/email via sentinel-core C-FFI."""
    if dst_ip:
        dst_ip = dst_ip.replace("[", "").replace("]", "").strip()
    lines_json = json.dumps(lines)
    try:
        res = _ffi_call_json("SentinelFindHysteriaClientEmail", lines_json, dst_ip or "", int(dst_port), int(max_age_sec))
        if isinstance(res, dict):
            if res.get("error"):
                logger.debug("FFI find_hysteria_client_email error: %s", res["error"])
                return None
            email = str(res.get("email") or "").strip()
            return email or None
    except Exception as e:
        logger.debug("FFI find_hysteria_client_email error: %s", e)
    return None


def find_client_ip_for_email_in_hysteria_log(
    lines: List[str],
    email: str,
    max_age_sec: int = 300
) -> Optional[str]:
    """Searches Hysteria 2 log lines for latest client IP by email via sentinel-core C-FFI."""
    lines_json = json.dumps(lines)
    try:
        res = _ffi_call_json("SentinelFindClientIPForEmail", lines_json, email, int(max_age_sec))
        if isinstance(res, dict):
            if res.get("error"):
                logger.debug("FFI find_client_ip_for_email_in_hysteria_log error: %s", res["error"])
                return None
            ip = str(res.get("ip") or "").strip()
            return ip or None
    except Exception as e:
        logger.debug("FFI find_client_ip_for_email_in_hysteria_log error: %s", e)
    return None


_SUDO_PID_PREFIX_RE = re.compile(r"\bsudo(?:edit)?\[\d+\]:")
_SUDO_PAM_AUTH_FAIL_RE = re.compile(
    r"sudo(?:edit)?(?:\[\d+\])?:\s+pam_unix\(sudo[^)]*:auth\):\s+authentication failure;"
)
_SUDO_SU_FAIL_RE = re.compile(r"\bsu(?:\[\d+\])?:\s+FAILED SU\s+\(to\s+(\S+)\)\s+(\S+)")
_DOAS_RUN_RE = re.compile(r"\bdoas(?:\[\d+\])?:\s+(\S+)\s+ran command\s+(.+?)\s+as\s+(\S+?)(?:\s+from\s+.*)?$")
_PAM_USER_RE = re.compile(r"\buser=([^\s;]+)")
_PAM_LOGNAME_RE = re.compile(r"\blogname=([^\s;]+)")
_PAM_RUSER_RE = re.compile(r"\bruser=([^\s;]+)")
_SUDO_DENIAL_MARKERS = (
    ("not in sudoers", "user NOT in sudoers"),
    ("incorrect password attempt", "incorrect password"),
    ("command not allowed", "command not allowed"),
    ("not allowed to execute", "not allowed to execute"),
    ("authentication failure", "authentication failure"),
)


def _extract_pam_field(line: str, *patterns: re.Pattern) -> str:
    for pat in patterns:
        m = pat.search(line)
        if m and m.group(1).strip():
            return m.group(1).strip()
    return ""


def parse_auth_line(line: str, scope: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Parses auth log lines (SSH, sudo, PVE Web GUI) via sentinel-core C-FFI (optionally stateful per scope)."""
    try:
        if scope is not None:
            res = _ffi_call_json("SentinelProcessAuthLogLineScoped", scope, line)
            if not (isinstance(res, dict) and "type" in res) and line and _SUDO_PID_PREFIX_RE.search(line):
                normalized = _SUDO_PID_PREFIX_RE.sub("sudo:", line, count=1)
                res = _ffi_call_json("SentinelProcessAuthLogLineScoped", scope, normalized)
        else:
            res = _ffi_call_json("SentinelParseAuthLogLine", line)
            if not (isinstance(res, dict) and "type" in res) and line and _SUDO_PID_PREFIX_RE.search(line):
                normalized = _SUDO_PID_PREFIX_RE.sub("sudo:", line, count=1)
                res = _ffi_call_json("SentinelParseAuthLogLine", normalized)
        if isinstance(res, dict) and "type" in res:
            if res.get("type") == "SUDO_EXEC" and not res.get("reason") and line:
                lower_line = line.lower()
                for marker, reason_text in _SUDO_DENIAL_MARKERS:
                    if marker in lower_line:
                        res["reason"] = reason_text
                        break
            return res
        if line:
            if _SUDO_PAM_AUTH_FAIL_RE.search(line):
                actor = _extract_pam_field(line, _PAM_USER_RE, _PAM_LOGNAME_RE, _PAM_RUSER_RE) or "unknown"
                return {
                    "type": "SUDO_EXEC",
                    "user": actor,
                    "run_as": "root",
                    "source_ip": "LOCAL",
                    "command": "(PAM authentication)",
                    "reason": "authentication failure",
                    "raw_line": line.strip(),
                }
            m_su = _SUDO_SU_FAIL_RE.search(line)
            if m_su:
                return {
                    "type": "SUDO_EXEC",
                    "user": m_su.group(2),
                    "run_as": m_su.group(1),
                    "source_ip": "LOCAL",
                    "command": "su",
                    "reason": "authentication failure",
                    "raw_line": line.strip(),
                }
            m_doas = _DOAS_RUN_RE.search(line.strip())
            if m_doas:
                return {
                    "type": "SUDO_EXEC",
                    "user": m_doas.group(1),
                    "run_as": m_doas.group(3).strip(),
                    "source_ip": "LOCAL",
                    "command": m_doas.group(2).strip(),
                    "raw_line": line.strip(),
                }
    except Exception as e:
        logger.debug("FFI parse_auth_line error: %s", e)
    return None


def reset_auth_scope(scope: str = "") -> bool:
    """Resets stateful SSH/sudo dedup state for the given scope in Go sentinel-core."""
    try:
        res = _ffi_call_json("SentinelResetAuthScope", scope or "")
        return isinstance(res, dict) and res.get("success") is True
    except Exception:
        return False


def evaluate_alert_throttle(
    namespace: str,
    alert_key: str = "",
    storm_key: str = "",
    cooldown_sec: int = 0,
    storm_window_sec: int = 0,
    storm_limit: int = 0,
) -> Optional[Dict[str, Any]]:
    """Evaluates per-key alert cooldown and anti-storm limits via Go Guard AlertThrottleManager."""
    try:
        res = _ffi_call_json(
            "SentinelEvaluateAlertThrottle",
            namespace or "",
            alert_key or "",
            storm_key or "",
            int(cooldown_sec),
            int(storm_window_sec),
            int(storm_limit),
        )
        if isinstance(res, dict) and "allowed" in res:
            return res
    except Exception as e:
        logger.debug("FFI evaluate_alert_throttle error: %s", e)
    return None


def reset_alert_throttle(namespace: str = "") -> bool:
    """Resets Go Guard AlertThrottleManager state for a namespace (or all namespaces)."""
    try:
        res = _ffi_call_json("SentinelResetAlertThrottle", namespace or "")
        return isinstance(res, dict) and res.get("success") is True
    except Exception:
        return False


def is_private_ip(ip_str: str) -> Optional[bool]:
    """Checks if an IP belongs to private/loopback/link-local/CGNAT ranges via Go sentinel-core."""
    try:
        res = _ffi_call_json("SentinelIsPrivateIP", str(ip_str or ""))
        if isinstance(res, dict) and "is_private" in res:
            return bool(res["is_private"])
    except Exception as e:
        logger.debug("FFI is_private_ip error: %s", e)
    return None


def validate_ip_no_zone(ip_str: str) -> Optional[str]:
    """Validates IPv4/IPv6 without zone ID via Go. Returns None when FFI unavailable; raises ValueError on invalid IP."""
    try:
        res = _ffi_call_json("SentinelValidateIPNoZone", str(ip_str or ""))
    except Exception as e:
        logger.debug("FFI validate_ip_no_zone error: %s", e)
        return None
    if isinstance(res, dict) and "valid" in res:
        if res["valid"]:
            return str(res.get("normalized") or "")
        raise ValueError(str(res.get("error") or f"Invalid IP literal: {ip_str!r}"))
    return None


def validate_ip_or_port_rule(raw_rule: str) -> Optional[str]:
    """Validates IP/port whitelist rule via Go. Returns None when FFI unavailable; raises ValueError on invalid rule."""
    try:
        res = _ffi_call_json("SentinelValidateIPOrPortRule", str(raw_rule or ""))
    except Exception as e:
        logger.debug("FFI validate_ip_or_port_rule error: %s", e)
        return None
    if isinstance(res, dict) and "valid" in res:
        if res["valid"]:
            return str(res.get("normalized") or "")
        raise ValueError(str(res.get("error") or f"Invalid IP/port rule: {raw_rule!r}"))
    return None


def parse_proc_net_tcp(content: str) -> Optional[List[Tuple[int, str, int, int]]]:
    """Parses `/proc/<pid>/net/tcp{,6}` via Go sysinspect into `(local_port, remote_ip, remote_port, inode)`."""
    try:
        res = _ffi_call_json("SentinelParseProcNetTCP", content or "")
        if isinstance(res, list):
            return [
                (
                    int(item.get("local_port", 0)),
                    str(item.get("remote_ip", "")),
                    int(item.get("remote_port", 0)),
                    int(item.get("inode", 0)),
                )
                for item in res
                if isinstance(item, dict)
            ]
    except Exception as e:
        logger.debug("FFI parse_proc_net_tcp error: %s", e)
    return None


def find_local_bot_socket_ports(bot_pid: int, target_ip: str, comm_filter: str = "") -> Optional[List[int]]:
    """Finds active local TCP ports belonging to bot_pid/descendants connected to target_ip via Go `/proc` inspection."""
    try:
        res = _ffi_call_json("SentinelFindLocalBotSocketPorts", int(bot_pid), str(target_ip or ""), comm_filter or "")
        if isinstance(res, list):
            return [int(p) for p in res]
    except Exception as e:
        logger.debug("FFI find_local_bot_socket_ports error: %s", e)
    return None


def match_ss_process_by_port(ss_output: str, target_port: int) -> Optional[Dict[str, Any]]:
    """Parses `ss -atnup` output and extracts `{matched, has_process, process_name, pid, local_port}` via Go."""
    try:
        res = _ffi_call_json("SentinelMatchSSProcessByPort", ss_output or "", int(target_port))
        if isinstance(res, dict) and "matched" in res:
            return res
    except Exception as e:
        logger.debug("FFI match_ss_process_by_port error: %s", e)
    return None


def parse_ssh_keygen_list(stdout: str) -> Optional[Dict[str, str]]:
    """Parses `ssh-keygen -l` output into `fingerprint -> comment` via Go sysinspect."""
    try:
        res = _ffi_call_json("SentinelParseSSHKeygenList", stdout or "")
        if isinstance(res, dict) and "error" not in res:
            return {str(k): str(v) for k, v in res.items()}
    except Exception as e:
        logger.debug("FFI parse_ssh_keygen_list error: %s", e)
    return None


def parse_ansible_inventory(content: str) -> Optional[Dict[str, Any]]:
    """Parses INI-style Ansible inventory text into `{groups, hosts, ansible_host_ips}` via Go."""
    try:
        res = _ffi_call_json("SentinelParseAnsibleInventory", content or "")
        if isinstance(res, dict) and "hosts" in res and "groups" in res:
            return res
    except Exception as e:
        logger.debug("FFI parse_ansible_inventory error: %s", e)
    return None


def extract_iptables_delete_args(
    save_stdout: str,
    ipt_bin: str,
    tag: str = "",
    prefixes: Optional[Sequence[str]] = None,
) -> Optional[List[List[str]]]:
    """Parses `iptables-save` rules into `[ipt_bin, '-D', ...]` argvs via Go netfilter parser."""
    try:
        prefixes_json = json.dumps(list(prefixes or []))
        res = _ffi_call_json("SentinelExtractIptablesDeleteArgs", save_stdout or "", ipt_bin, tag or "", prefixes_json)
        if isinstance(res, list):
            return [[str(tok) for tok in cmd] for cmd in res if isinstance(cmd, list)]
    except Exception as e:
        logger.debug("FFI extract_iptables_delete_args error: %s", e)
    return None


def extract_router_blocked_ips(stdout: str) -> Optional[Dict[str, List[str]]]:
    """Extracts blocked IPs & rule lines from router `iptables -S` + `nft list` output via Go."""
    try:
        res = _ffi_call_json("SentinelExtractRouterBlockedIPs", stdout or "")
        if isinstance(res, dict) and "error" not in res:
            return {str(ip): [str(r) for r in rules] for ip, rules in res.items() if isinstance(rules, list)}
    except Exception as e:
        logger.debug("FFI extract_router_blocked_ips error: %s", e)
    return None


def parse_router_conntrack_line(line: str) -> Optional[Dict[str, Any]]:
    """Parses router conntrack line via sentinel-core C-FFI."""
    try:
        res = _ffi_call_json("SentinelParseRouterConntrackLine", line)
        if isinstance(res, dict) and "src_ip" in res:
            return res
    except Exception as e:
        logger.debug("FFI parse_router_conntrack_line error: %s", e)
    return None


def parse_router_iptables_line(line: str) -> Optional[Dict[str, Any]]:
    """Parses router iptables syslog line via sentinel-core C-FFI."""
    try:
        res = _ffi_call_json("SentinelParseRouterIptablesLine", line)
        if isinstance(res, dict) and "src_ip" in res:
            return res
    except Exception as e:
        logger.debug("FFI parse_router_iptables_line error: %s", e)
    return None


def has_ffi_symbol(func_name: str) -> bool:
    """Returns True if the loaded sentinel-core shared library exports func_name."""
    lib = get_sentinel_lib()
    return bool(lib and hasattr(lib, func_name))


def parse_router_filterlog_line(line: str) -> Optional[Dict[str, Any]]:
    """Parses OPNsense/FreeBSD filterlog CSV line via sentinel-core C-FFI."""
    try:
        res = _ffi_call_json("SentinelParseRouterFilterlogLine", line)
        if isinstance(res, dict) and "src_ip" in res:
            return res
    except Exception as e:
        logger.debug("FFI parse_router_filterlog_line error: %s", e)
    return None


def process_traffic_line(source: str, line: str) -> Optional[Dict[str, Any]]:
    """Processes a traffic/conntrack/auth line through sentinel-core C-FFI."""
    try:
        res = _ffi_call_json("SentinelProcessTrafficLine", source, line)
        if isinstance(res, dict) and "event_type" in res:
            return res
    except Exception as e:
        logger.debug("FFI process_traffic_line error: %s", e)
    return None


def start_security_pipeline(config: Dict[str, Any]) -> bool:
    """Starts the streaming Go SecurityPipeline in the background."""
    try:
        res = _ffi_call_json("SentinelStartSecurityPipeline", json.dumps(config or {}))
        return isinstance(res, dict) and res.get("success") is True
    except Exception as e:
        logger.debug("FFI start_security_pipeline error: %s", e)
    return False


def configure_security_pipeline(config: Dict[str, Any]) -> bool:
    """Updates running Go SecurityPipeline classification policy dynamically."""
    try:
        res = _ffi_call_json("SentinelConfigureSecurityPipeline", json.dumps(config or {}))
        return isinstance(res, dict) and res.get("success") is True
    except Exception as e:
        logger.debug("FFI configure_security_pipeline error: %s", e)
    return False


def poll_security_event(timeout_ms: int = 500) -> Optional[Dict[str, Any]]:
    """Polls one SecurityEvent JSON dict from Go SecurityPipeline event queue."""
    try:
        res = _ffi_call_json("SentinelPollSecurityEvent", int(timeout_ms))
        if isinstance(res, dict) and "event_type" in res:
            return res
    except Exception as e:
        logger.debug("FFI poll_security_event error: %s", e)
    return None


def stop_security_pipeline() -> bool:
    """Stops the background Go SecurityPipeline tailers cleanly."""
    try:
        res = _ffi_call_json("SentinelStopSecurityPipeline")
        return isinstance(res, dict) and res.get("success") is True
    except Exception as e:
        logger.debug("FFI stop_security_pipeline error: %s", e)
    return False


def ping_host(host: str, port: int = 443, timeout_ms: int = 3000) -> Dict[str, Any]:
    """Performs TCP latency handshake directly via sentinel-core C-FFI."""
    try:
        res = _ffi_call_json("SentinelPing", host, int(port), int(timeout_ms))
        if isinstance(res, dict) and "success" in res:
            from core.runtime_state import record_bot_port, record_recent_bot_ping

            local_port = res.get("local_port")
            if local_port:
                record_bot_port(int(local_port))
            else:
                record_recent_bot_ping(host, int(port), ttl_sec=2.5)
            return res
    except Exception as e:
        logger.debug("FFI ping_host error: %s", e)
    return {"success": False, "error": "failed to ping"}


def parse_proxy_uri(raw_uri: str) -> Dict[str, Any]:
    """Parses any proxy URI (vless, hy2, trojan, ss, etc.) directly via sentinel-core C-FFI."""
    try:
        res = _ffi_call_json("SentinelParseURI", raw_uri)
        if isinstance(res, dict):
            return res
    except Exception as e:
        logger.debug("FFI parse_proxy_uri error: %s", e)
    return {"error": "failed to parse proxy URI"}


def parse_subscription(content: str) -> List[Dict[str, Any]]:
    """Parses multi-line or base64 subscription directly via sentinel-core C-FFI."""
    if not content or not content.strip():
        return []

    try:
        res = _ffi_call_json("SentinelParseSubscription", content)
        if isinstance(res, list):
            return res
        if isinstance(res, dict) and isinstance(res.get("profiles"), list):
            return res["profiles"]
    except Exception as e:
        logger.debug("FFI SentinelParseSubscription error: %s", e)
    return []


def _ffi_call_proxy_batch(
    func_name: str,
    proxies: List[str],
    target_host: str,
    target_port: int,
    use_tls: bool,
    timeout_ms: int,
    concurrency: int,
    *,
    error_label: str,
) -> Optional[Any]:
    """Shared FFI dispatcher for batch proxy checking and fastest-proxy lookup."""
    if not proxies:
        return None
    try:
        return _ffi_call_json(
            func_name,
            json.dumps(proxies),
            target_host,
            int(target_port),
            1 if use_tls else 0,
            int(timeout_ms),
            int(concurrency),
        )
    except Exception as e:
        logger.debug("FFI %s error: %s", error_label, e)
        return None


def _ffi_call_payload_dict(
    func_name: str,
    payload: Optional[Dict[str, Any]] = None,
    *,
    error_label: str,
    require_success_key: bool = False,
    default: Any = None,
) -> Any:
    """Shared FFI dispatcher for dict-returning commands taking an optional JSON payload."""
    try:
        res = _ffi_call_json(func_name) if payload is None else _ffi_call_json(func_name, json.dumps(payload))
        if isinstance(res, dict) and (not require_success_key or "success" in res):
            return res
    except Exception as e:
        logger.debug("FFI %s error: %s", error_label, e)
    return dict(default) if isinstance(default, dict) else default


def check_proxies(
    proxies: List[str],
    target_host: str = "api.telegram.org",
    target_port: int = 443,
    use_tls: bool = True,
    timeout_ms: int = 3000,
    concurrency: int = 64
) -> List[Dict[str, Any]]:
    """Checks batch of proxies / VLESS links concurrently via sentinel-core C-FFI."""
    res = _ffi_call_proxy_batch(
        "SentinelBatchCheckProxies",
        proxies,
        target_host,
        target_port,
        use_tls,
        timeout_ms,
        concurrency,
        error_label="SentinelBatchCheckProxies",
    )
    return res if isinstance(res, list) else []


def find_fastest_proxy(
    proxies: List[str],
    target_host: str = "api.telegram.org",
    target_port: int = 443,
    use_tls: bool = True,
    timeout_ms: int = 3000,
    concurrency: int = 64
) -> Optional[Dict[str, Any]]:
    """Finds fastest responsive proxy / VLESS link directly via sentinel-core C-FFI."""
    res = _ffi_call_proxy_batch(
        "SentinelFindFastestProxy",
        proxies,
        target_host,
        target_port,
        use_tls,
        timeout_ms,
        concurrency,
        error_label="SentinelFindFastestProxy",
    )
    return res if isinstance(res, dict) and res.get("success") else None


def build_failover_client_config(
    profiles: List[Dict[str, Any]],
    socks_port: int = 10808,
    http_port: int = 10809,
    health_url: str = "https://www.gstatic.com/generate_204"
) -> Optional[str]:
    """Generates complete Sing-box client JSON config directly via sentinel-core C-FFI."""
    if not profiles:
        return None

    profiles_json = json.dumps(profiles)
    try:
        res = _ffi_call_json(
            "SentinelBuildFailoverClientConfig",
            profiles_json,
            "singbox",
            int(socks_port),
            int(http_port),
            health_url
        )
        if isinstance(res, dict) and res.get("configJson"):
            return res["configJson"]
    except Exception as e:
        logger.debug("FFI SentinelBuildFailoverClientConfig error: %s", e)
    return None


def set_core_language(lang: str) -> bool:
    """Sets language locale in Go sentinel-core ('ru' or 'en')."""
    try:
        res = _ffi_call_json("SentinelSetLanguage", lang)
        return isinstance(res, dict) and res.get("success") is True
    except Exception:
        return False


def configure_router_threat_detector(
    scan_limit: int = 3,
    burst_limit_1m: int = 10,
    burst_limit_3m: int = 15,
    target_brute_limit: int = 5,
    window_minutes: int = 10,
    sensitive_ports: Optional[List[int]] = None,
    gateway_ips: Optional[List[str]] = None,
) -> bool:
    """Configures Go RouterThreatDetector thresholds, sensitive ports, and gateway IPs dynamically."""
    payload = {
        "scan_limit": int(scan_limit),
        "burst_limit_1m": int(burst_limit_1m),
        "burst_limit_3m": int(burst_limit_3m),
        "target_brute_limit": int(target_brute_limit),
        "window_minutes": int(window_minutes),
        "sensitive_ports": sensitive_ports or [22, 8006, 2222, 3389],
    }
    if gateway_ips:
        payload["gateway_ips"] = list(gateway_ips)
    res = _ffi_call_payload_dict(
        "SentinelConfigureRouterThreatDetector",
        payload,
        error_label="configure_router_threat_detector",
    )
    return isinstance(res, dict) and res.get("success") is True


def rotator_start(
    bin_dir: str,
    cache_file: str = "",
    port: int = 10818,
    target_host: str = "objects.githubusercontent.com",
    exclude_proxy_uri: str = "",
) -> Dict[str, Any]:
    """Starts the Go-managed 3-tier failover proxy rotator tunnel cleanly."""
    payload = {
        "binDir": bin_dir,
        "cacheFile": cache_file,
        "port": int(port or 10818),
        "targetHost": target_host or "objects.githubusercontent.com",
        "excludeProxyUri": exclude_proxy_uri or "",
    }
    return _ffi_call_payload_dict(
        "SentinelRotatorStart",
        payload,
        error_label="rotator_start",
        require_success_key=True,
        default={"success": False, "error": "rotator start failed"},
    )


def rotator_start_node(
    node_uri: str,
    bin_dir: str,
    cache_file: str = "",
    port: int = 10818,
    target_host: str = "objects.githubusercontent.com",
    exclude_proxy_uri: str = "",
) -> Dict[str, Any]:
    """Starts the Go-managed failover tunnel dedicated to node_uri."""
    payload = {
        "nodeUri": node_uri,
        "binDir": bin_dir,
        "cacheFile": cache_file,
        "port": int(port or 10818),
        "targetHost": target_host or "objects.githubusercontent.com",
        "excludeProxyUri": exclude_proxy_uri or "",
    }
    return _ffi_call_payload_dict(
        "SentinelRotatorStartNode",
        payload,
        error_label="rotator_start_node",
        require_success_key=True,
        default={"success": False, "error": "rotator start node failed"},
    )


def rotator_stop() -> Dict[str, Any]:
    """Stops the Go-managed rotator tunnel cleanly."""
    return _ffi_call_payload_dict("SentinelRotatorStop", error_label="rotator_stop", default={"success": False})


def rotator_refresh_cache(cache_file: str, exclude_proxy_uri: str = "") -> int:
    """Passively refreshes failover node cache directly via sentinel-core C-FFI."""
    res = _ffi_call_payload_dict(
        "SentinelRotatorRefreshCache",
        {"cacheFile": cache_file or "", "excludeProxyUri": exclude_proxy_uri or ""},
        error_label="rotator_refresh_cache",
    )
    return int(res.get("saved", 0) or 0) if isinstance(res, dict) else 0


def rotator_probe_proxy(
    proxy_url: str,
    target_host: str = "objects.githubusercontent.com",
    target_port: int = 443,
    timeout_ms: int = 4000,
) -> Dict[str, Any]:
    """Probes live reachability through an existing proxy URI directly via sentinel-core C-FFI."""
    payload = {
        "proxyUrl": proxy_url,
        "targetHost": target_host,
        "targetPort": int(target_port or 443),
        "timeoutMs": int(timeout_ms or 4000),
    }
    return _ffi_call_payload_dict("SentinelRotatorProbeProxy", payload, error_label="rotator_probe_proxy", default={"success": False})


def get_public_ip(
    socks_port: int = 0,
    auth_user: str = "",
    auth_pass: str = "",
    timeout_ms: int = 3500,
) -> Optional[str]:
    """Resolves public egress IP via Go sentinel-core C-FFI (optional SOCKS5)."""
    try:
        res = _ffi_call_json("SentinelGetPublicIP", int(socks_port), auth_user or "", auth_pass or "", int(timeout_ms))
        if isinstance(res, dict) and res.get("ip"):
            return str(res["ip"]).strip()
    except Exception as e:
        logger.debug("FFI SentinelGetPublicIP error: %s", e)
    return None


def lookup_geoip(ip: str, timeout_ms: int = 3000) -> Optional[Dict[str, Any]]:
    """Looks up GeoIP metadata directly via Go sentinel-core C-FFI."""
    if not ip:
        return None
    try:
        res = _ffi_call_json("SentinelLookupGeoIP", str(ip), int(timeout_ms))
        if isinstance(res, dict) and "summary" in res:
            return res
    except Exception as e:
        logger.debug("FFI SentinelLookupGeoIP error: %s", e)
    return None


def ensure_self_signed_cert(
    cert_path: str,
    key_path: str,
    server_domain: str = "SentinelDeckServer",
    server_ip: str = "",
    snis: Optional[List[str]] = None,
    valid_days: int = 3650,
    force: bool = False,
) -> Optional[Dict[str, Any]]:
    """Ensures a self-signed X.509 certificate directly via Go sentinel-core C-FFI."""
    payload = {
        "certPath": cert_path,
        "keyPath": key_path,
        "serverDomain": server_domain,
        "serverIp": server_ip,
        "snis": snis or [],
        "validDays": int(valid_days or 3650),
        "force": bool(force),
    }
    return _ffi_call_payload_dict("SentinelEnsureSelfSignedCert", payload, error_label="SentinelEnsureSelfSignedCert")


def download_core_artifact(
    target: str,
    bin_dir: str,
    version: str = "",
    channel: str = "stable",
    proxy_url: str = "",
    force: bool = False,
) -> Dict[str, Any]:
    """Downloads a core binary/artifact with SHA-256 verification directly via sentinel-core C-FFI."""
    payload = {
        "target": target,
        "binDir": bin_dir,
        "version": version,
        "channel": channel,
        "proxyUrl": proxy_url,
        "force": bool(force),
    }
    return _ffi_call_payload_dict(
        "SentinelDownloadCoreArtifact",
        payload,
        error_label="SentinelDownloadCoreArtifact",
        default={"success": False, "error": "artifacts-download failed"},
    )


def download_geo_files(bin_dir: str, proxy_url: str = "") -> Dict[str, Any]:
    """Downloads geoip.dat and geosite.dat directly via sentinel-core C-FFI."""
    return _ffi_call_payload_dict(
        "SentinelDownloadGeoFiles",
        {"binDir": bin_dir, "proxyUrl": proxy_url},
        error_label="SentinelDownloadGeoFiles",
        default={"success": False, "error": "geo-download failed"},
    )


def list_releases(
    target: str,
    *,
    channel: str = "stable",
    include_prerelease: bool = False,
    limit: int = 20,
    force: bool = False,
    proxy_url: str = "",
) -> Dict[str, Any]:
    """Lists GitHub releases for a target component via sentinel-core C-FFI."""
    return _ffi_call_payload_dict(
        "SentinelListReleases",
        {
            "target": target,
            "channel": channel,
            "includePrerelease": include_prerelease,
            "limit": limit,
            "force": force,
            "proxyUrl": proxy_url,
        },
        error_label="SentinelListReleases",
        default={"success": False, "error": "list-releases failed", "releases": []},
    )


def check_release_update(
    target: str,
    current_version: str = "",
    *,
    channel: str = "stable",
    loaded_version: str = "",
    is_installed: bool = True,
    force: bool = False,
    proxy_url: str = "",
) -> Dict[str, Any]:
    """Checks for an available release update for a target component via sentinel-core C-FFI."""
    return _ffi_call_payload_dict(
        "SentinelCheckReleaseUpdate",
        {
            "target": target,
            "channel": channel,
            "currentVersion": current_version,
            "loadedVersion": loaded_version,
            "isInstalled": is_installed,
            "force": force,
            "proxyUrl": proxy_url,
        },
        error_label="SentinelCheckReleaseUpdate",
        default={"success": False, "error": "check-release-update failed"},
    )


def apply_runtime_core_config(settings_obj) -> None:
    """Propagates language and router threat detector thresholds from settings to sentinel-core."""
    lang = getattr(settings_obj, "bot_language", "ru") or "ru"
    set_core_language(lang)
    getter = getattr(settings_obj, "get_router_sensitive_ports", None)
    if callable(getter):
        ports = list(getter())
    else:
        ports_raw = getattr(settings_obj, "router_sensitive_ports", "22,8006,2222,3389") or ""
        ports = [int(p.strip()) for p in str(ports_raw).split(",") if p.strip().isdigit()]
    gw_getter = getattr(settings_obj, "get_router_gateway_ips", None)
    gateway_ips = list(gw_getter()) if callable(gw_getter) else None
    configure_router_threat_detector(
        scan_limit=getattr(settings_obj, "router_scan_limit", 3),
        burst_limit_1m=getattr(settings_obj, "router_burst_limit_1m", 10),
        burst_limit_3m=getattr(settings_obj, "router_burst_limit_3m", 15),
        target_brute_limit=getattr(settings_obj, "router_max_attempts_per_target", 5),
        window_minutes=getattr(settings_obj, "router_window_minutes", 10),
        sensitive_ports=ports or [22, 8006, 2222, 3389],
        gateway_ips=gateway_ips,
    )
    policy_getter = getattr(settings_obj, "get_classifier_policy_defaults", None)
    if callable(policy_getter):
        pol = dict(policy_getter())
        configure_security_pipeline({
            "trusted_admin_ips": pol.get("trusted_admin_ips", []),
            "proxmox_host": pol.get("proxmox_host", ""),
            "sensitive_ports": pol.get("sensitive_ports", []),
            "whitelist_ports": pol.get("whitelist_ports", []),
            "vpn_ports": pol.get("vpn_ports", []),
            "whitelist_vmids": pol.get("lxc_whitelist_vmids", []),
            "alert_vpn_client_unusual_ports": bool(pol.get("alert_vpn_client_unusual_ports", False)),
            "language": lang,
        })



