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


def _parse_filterlog_python(line: str) -> Optional[Dict[str, Any]]:
    """Fallback Python filterlog parser used only if Go library lacks SentinelParseRouterFilterlogLine."""
    csv_payload = _extract_filterlog_csv(line)
    if not csv_payload:
        return None
    fields = csv_payload.split(",")
    if len(fields) < 19:
        return None

    iface = fields[4].strip()
    action = fields[6].strip().lower()
    direction = fields[7].strip().lower()
    ip_ver = fields[8].strip()

    if ip_ver == "4":
        if len(fields) < 22:
            return None
        proto = fields[16].strip().lower()
        src_ip = fields[18].strip()
        dst_ip = fields[19].strip()
        spt_s = fields[20].strip()
        dpt_s = fields[21].strip()
        tcp_flags = fields[23].strip().upper() if proto == "tcp" and len(fields) >= 24 else ""
    elif ip_ver == "6":
        if len(fields) < 19:
            return None
        proto = fields[12].strip().lower()
        src_ip = fields[15].strip()
        dst_ip = fields[16].strip()
        spt_s = fields[17].strip()
        dpt_s = fields[18].strip()
        tcp_flags = fields[20].strip().upper() if proto == "tcp" and len(fields) >= 21 else ""
    else:
        return None

    if proto not in ("tcp", "udp"):
        return None
    if proto == "tcp" and ("S" not in tcp_flags or "A" in tcp_flags):
        return None

    try:
        ipaddress.ip_address(src_ip)
        ipaddress.ip_address(dst_ip)
        spt = int(spt_s)
        dpt = int(dpt_s)
    except ValueError:
        return None

    if not (0 <= spt <= 65535 and 1 <= dpt <= 65535):
        return None

    # Reuse Go threat evaluation via synthetic conntrack line if needed
    synthetic = f"[NEW] {proto} 6 120 SYN_SENT src={src_ip} dst={dst_ip} sport={spt} dport={dpt}"
    ev = sentinel_core_bridge.parse_router_conntrack_line(synthetic)
    if ev is None:
        return None
    ev["action"] = action
    ev["direction"] = direction
    ev["interface"] = iface
    return ev


def parse_router_filterlog_line(line: str) -> Optional[Dict[str, Any]]:
    """Parses an OPNsense filterlog line via Go sentinel_core with Python fallback."""
    if sentinel_core_bridge.has_ffi_symbol("SentinelParseRouterFilterlogLine"):
        return sentinel_core_bridge.parse_router_filterlog_line(line)
    return _parse_filterlog_python(line)
