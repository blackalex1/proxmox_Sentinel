import ipaddress
import re
from typing import Any, Dict, Optional

from core import sentinel_core_bridge

_FILTERLOG_CSV_RE = re.compile(
    r"(?:^|\s)(\d+,[^,\s]*,[^,\s]*,[^,\s]*,[^,\s]+,[^,\s]+,(?:pass|block|reject),(?:in|out),[46],.+)$"
)


def _extract_filterlog_csv(line: str) -> str:
    trimmed = (line or "").strip()
    if not trimmed:
        return ""
    idx = trimmed.find("filterlog")
    if idx != -1:
        rest = trimmed[idx:]
        colon_idx = rest.find(": ")
        if colon_idx != -1:
            cand = rest[colon_idx + 2 :].strip()
            if "," in cand:
                return cand
    m = _FILTERLOG_CSV_RE.search(trimmed)
    return m.group(1).strip() if m else ""


def _parse_filterlog_csv_fields(line: str) -> Optional[Dict[str, str]]:
    """Extracts core FreeBSD/OPNsense filterlog CSV header fields shared by metadata pre-filters and full parser."""
    csv_payload = _extract_filterlog_csv(line)
    if not csv_payload:
        return None
    fields = csv_payload.split(",")
    if len(fields) < 9:
        return None

    iface = fields[4].strip()
    action = fields[6].strip().lower()
    direction = fields[7].strip().lower()
    ip_ver = fields[8].strip()

    proto = ""
    src_ip = ""
    dst_ip = ""
    spt_s = ""
    dpt_s = ""
    tcp_flags = ""

    if ip_ver == "4":
        if len(fields) >= 17:
            proto = fields[16].strip().lower()
        if len(fields) >= 20:
            src_ip = fields[18].strip()
            dst_ip = fields[19].strip()
        if len(fields) >= 22:
            spt_s = fields[20].strip()
            dpt_s = fields[21].strip()
        if proto == "tcp" and len(fields) >= 24:
            tcp_flags = fields[23].strip().upper()
    elif ip_ver == "6":
        if len(fields) >= 13:
            proto = fields[12].strip().lower()
        if len(fields) >= 17:
            src_ip = fields[15].strip()
            dst_ip = fields[16].strip()
        if len(fields) >= 19:
            spt_s = fields[17].strip()
            dpt_s = fields[18].strip()
        if proto == "tcp" and len(fields) >= 21:
            tcp_flags = fields[20].strip().upper()
    else:
        return None

    return {
        "field_count": str(len(fields)),
        "iface": iface,
        "action": action,
        "direction": direction,
        "ip_ver": ip_ver,
        "proto": proto,
        "src_ip": src_ip,
        "dst_ip": dst_ip,
        "spt_s": spt_s,
        "dpt_s": dpt_s,
        "tcp_flags": tcp_flags,
    }


def extract_filterlog_meta(line: str) -> Optional[Dict[str, str]]:
    """Returns lightweight filterlog metadata (action, direction, interface, valid src_ip) for pre-filtering."""
    parsed = _parse_filterlog_csv_fields(line)
    if not parsed:
        return None

    valid_src = ""
    if parsed["src_ip"]:
        try:
            ipaddress.ip_address(parsed["src_ip"])
            valid_src = parsed["src_ip"]
        except ValueError:
            valid_src = ""

    return {
        "interface": parsed["iface"],
        "action": parsed["action"],
        "direction": parsed["direction"],
        "ip_ver": parsed["ip_ver"],
        "proto": parsed["proto"],
        "src_ip": valid_src,
    }


def _parse_filterlog_python(line: str) -> Optional[Dict[str, Any]]:
    """Fallback Python filterlog parser used only if Go library lacks SentinelParseRouterFilterlogLine."""
    parsed = _parse_filterlog_csv_fields(line)
    if not parsed:
        return None

    field_count = int(parsed["field_count"])
    ip_ver = parsed["ip_ver"]
    if ip_ver == "4" and field_count < 22:
        return None
    if ip_ver == "6" and field_count < 19:
        return None

    proto = parsed["proto"]
    if proto not in ("tcp", "udp"):
        return None
    if proto == "tcp" and ("S" not in parsed["tcp_flags"] or "A" in parsed["tcp_flags"]):
        return None

    src_ip = parsed["src_ip"]
    dst_ip = parsed["dst_ip"]
    try:
        ipaddress.ip_address(src_ip)
        ipaddress.ip_address(dst_ip)
        spt = int(parsed["spt_s"])
        dpt = int(parsed["dpt_s"])
    except ValueError:
        return None

    if not (0 <= spt <= 65535 and 1 <= dpt <= 65535):
        return None

    # Reuse Go threat evaluation via synthetic conntrack line if needed
    synthetic = f"[NEW] {proto} 6 120 SYN_SENT src={src_ip} dst={dst_ip} sport={spt} dport={dpt}"
    ev = sentinel_core_bridge.parse_router_conntrack_line(synthetic)
    if ev is None:
        return None
    ev["action"] = parsed["action"]
    ev["direction"] = parsed["direction"]
    ev["interface"] = parsed["iface"]
    return ev


def parse_router_filterlog_line(line: str) -> Optional[Dict[str, Any]]:
    """Parses an OPNsense filterlog line via Go sentinel_core with Python fallback."""
    if sentinel_core_bridge.has_ffi_symbol("SentinelParseRouterFilterlogLine"):
        return sentinel_core_bridge.parse_router_filterlog_line(line)
    return _parse_filterlog_python(line)
