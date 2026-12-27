import inspect
import ipaddress
import logging
import os
import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from core.config import resolve_config_path, settings
from core.messages.router import get_router_text
from .base import SSHRunner
from .opnsense_api import OPNsenseAPIClient


def _default_ssh_cmd() -> SSHRunner:
    from modules.router.router import run_router_ssh_cmd
    return run_router_ssh_cmd


def _rule_tag(prefix: str, ip: str, port: int, proto: str) -> str:
    return f"{prefix}:{ip}:{port}:{proto}"


def _ip_protocol_flag(ip_str: str) -> str:
    return "inet6" if ipaddress.ip_address(ip_str).version == 6 else "inet"


def _parse_isc_dhcpd_leases(raw: str) -> Dict[str, Dict[str, str]]:
    """Parses FreeBSD/OPNsense ISC dhcpd.leases format into ip -> {mac, hostname}."""
    results: Dict[str, Dict[str, str]] = {}
    for block_match in re.finditer(r"lease\s+([0-9.]+)\s*\{(.*?)\}", raw, re.DOTALL):
        ip = block_match.group(1)
        body = block_match.group(2)
        if "binding state free" in body or "binding state abandoned" in body:
            continue
        mac_m = re.search(r"hardware\s+ethernet\s+([0-9a-fA-F:]+);", body)
        host_m = re.search(r'client-hostname\s+"([^"]+)";', body)
        mac = mac_m.group(1).lower() if mac_m else ""
        hostname = host_m.group(1).strip() if host_m else ""
        if ip and mac:
            results[ip] = {"mac": mac, "hostname": hostname}
    return results


def _parse_kea_leases_csv(raw: str) -> Dict[str, Dict[str, str]]:
    """Parses Kea DHCPv4 CSV leases (address,hwaddr,...,hostname,...)."""
    results: Dict[str, Dict[str, str]] = {}
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    if not lines:
        return results
    header = [h.strip().lower() for h in lines[0].split(",")]
    if "address" not in header or "hwaddr" not in header:
        return results
    idx_ip = header.index("address")
    idx_mac = header.index("hwaddr")
    idx_host = header.index("hostname") if "hostname" in header else -1
    idx_state = header.index("state") if "state" in header else -1

    for line in lines[1:]:
        cols = line.split(",")
        if len(cols) <= max(idx_ip, idx_mac):
            continue
        if idx_state != -1 and idx_state < len(cols) and cols[idx_state].strip() not in ("0", ""):
            continue
        ip = cols[idx_ip].strip()
        mac = cols[idx_mac].strip().lower()
        hostname = cols[idx_host].strip() if idx_host != -1 and idx_host < len(cols) else ""
        if ip and mac:
            results[ip] = {"mac": mac, "hostname": hostname}
    return results


class OPNsenseRouterBackend:
    """Router backend for OPNsense (FreeBSD + pf) via REST API with SSH pfctl/ARP fallback."""

    def __init__(self, api_client: Optional[OPNsenseAPIClient] = None):
        self._api = api_client

    def _get_api(self) -> OPNsenseAPIClient:
        return self._api if self._api is not None else OPNsenseAPIClient()

    @property
    def _alias_name(self) -> str:
        return (getattr(settings, "opnsense_ban_alias", "") or "sentinel_blocked_ips").strip()

    @property
    def _lan_iface(self) -> str:
        raw = (getattr(settings, "opnsense_lan_interface", "") or "lan").strip()
        first = next((part.strip() for part in raw.split(",") if part.strip()), "")
        return first or "lan"

    @property
    def _port_block_interfaces(self) -> List[str]:
        return settings.get_opnsense_port_block_interfaces()

    @property
    def _transit_direction(self) -> str:
        return settings.get_opnsense_transit_direction()

    @property
    def _port_block_sequence(self) -> str:
        return str((getattr(settings, "opnsense_port_block_sequence", "9") or "9").strip())

    async def _resolve_port_block_plan(
        self,
        api: OPNsenseAPIClient,
    ) -> Tuple[bool, List[str], Set[str], str]:
        """Resolves ordered OPNsense target interfaces and identifies transit interfaces."""
        raw_primary = [
            part.strip()
            for part in str(getattr(settings, "opnsense_lan_interface", "") or "lan").split(",")
            if part.strip()
        ] or ["lan"]
        ok_p, primary_keys, err_p = await api.resolve_interface_keys(raw_primary)
        if not ok_p:
            return False, [], set(), err_p

        all_configured = self._port_block_interfaces
        if [p.strip().strip("[]").strip().lower() for p in all_configured] == [
            p.strip().strip("[]").strip().lower() for p in raw_primary
        ]:
            return True, list(primary_keys), set(), ""

        ok_all, all_keys, err_all = await api.resolve_interface_keys(all_configured)
        if not ok_all:
            return False, [], set(), err_all

        primary_set = {k.lower() for k in primary_keys}
        transit_set = {k.lower() for k in all_keys if k.lower() not in primary_set}
        return True, all_keys, transit_set, ""

    @staticmethod
    def _build_port_block_rule_payload(
        *,
        iface: str,
        is_transit: bool,
        transit_direction: str,
        seq: str,
        ip_proto: str,
        proto_low: str,
        ip: str,
        port: int,
        tag: str,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "enabled": "1",
            "sequence": seq,
            "action": "block",
            "quick": "1",
            "interface": iface,
            "ipprotocol": ip_proto,
            "protocol": proto_low,
            "source_net": ip,
            "destination_net": "any",
            "destination_port": str(port),
            "description": tag,
        }
        if is_transit:
            payload["direction"] = transit_direction
        return payload

    @staticmethod
    async def _rollback_created_rules(api: OPNsenseAPIClient, created_uuids: Sequence[str]) -> None:
        if not created_uuids:
            return
        for rb_uuid in created_uuids:
            if rb_uuid:
                await api.delete_rule(rb_uuid)
        await api.apply_filter()

    @staticmethod
    def _has_ssh_credentials() -> bool:
        host = (getattr(settings, "router_ssh_host", "") or "").strip()
        user = (getattr(settings, "router_ssh_user", "") or "").strip()
        if not (host and user):
            return False
        pw = (getattr(settings, "router_ssh_password", "") or "").strip()
        if pw and pw != "your_router_password":
            return True
        key = (getattr(settings, "router_ssh_key", "") or "").strip()
        if not key:
            return False
        resolved_key = resolve_config_path(key)
        return bool(resolved_key and os.path.isfile(resolved_key))

    async def _kill_ip_states(self, api: OPNsenseAPIClient, ip: str, runner: SSHRunner) -> None:
        is_v6 = ipaddress.ip_address(ip).version == 6
        if api.is_configured and not is_v6:
            ok, _ = await api.kill_states(ip)
            if ok:
                return
        if self._has_ssh_credentials():
            await runner(f"pfctl -k {ip} 2>/dev/null; true")

    async def ban_ip(self, ip: str, *, ssh_cmd: Optional[SSHRunner] = None) -> Tuple[bool, str]:
        runner = ssh_cmd or _default_ssh_cmd()
        api = self._get_api()
        alias_name = self._alias_name

        if api.is_configured:
            ok, err = await api.add_to_alias(alias_name, ip)
            if not ok:
                ensured, ensure_err = await api.ensure_ban_alias_and_rule(alias_name, interface=self._lan_iface)
                if ensured:
                    ok, err = await api.add_to_alias(alias_name, ip)
                elif ensure_err:
                    err = f"{err}; {ensure_err}"
            if not ok:
                return False, get_router_text("desc_opnsense_err", desc=err)
            await self._kill_ip_states(api, ip, runner)
            return True, get_router_text("desc_ban_opnsense")

        cmd = f"pfctl -t {alias_name} -T add {ip} && (pfctl -k {ip} 2>/dev/null || true)"
        ok, _, stderr = await runner(cmd)
        if not ok:
            return False, get_router_text("desc_opnsense_err", desc=stderr or "pfctl add failed")
        return True, get_router_text("desc_ban_opnsense")

    async def unban_ip(self, ip: str, *, ssh_cmd: Optional[SSHRunner] = None) -> Tuple[bool, str]:
        runner = ssh_cmd or _default_ssh_cmd()
        api = self._get_api()
        alias_name = self._alias_name

        if api.is_configured:
            ok, err = await api.delete_from_alias(alias_name, ip)
            if not ok:
                return False, get_router_text("desc_opnsense_err", desc=err)
            return True, get_router_text("desc_unban_success")

        cmd = f"pfctl -t {alias_name} -T delete {ip}"
        ok, _, stderr = await runner(cmd)
        if not ok:
            return False, stderr or get_router_text("desc_unban_failed")
        return True, get_router_text("desc_unban_success")

    async def _delete_rules_by_description(self, api: OPNsenseAPIClient, tag: str) -> Tuple[bool, str]:
        ok, rows, err = await api.search_rules(tag)
        if not ok:
            return False, err
        matching_uuids = [
            str(r["uuid"])
            for r in rows
            if isinstance(r, dict) and r.get("uuid") and str(r.get("description") or "").strip() == tag
        ]
        if not matching_uuids:
            return True, "ok"
        for uuid in matching_uuids:
            del_ok, del_err = await api.delete_rule(uuid)
            if not del_ok:
                return False, del_err
        apply_ok, apply_err = await api.apply_filter()
        if not apply_ok:
            return False, apply_err
        return True, "ok"

    async def ban_port(self, ip: str, port: int, proto: str, *, ssh_cmd: Optional[SSHRunner] = None) -> Tuple[bool, str]:
        runner = ssh_cmd or _default_ssh_cmd()
        api = self._get_api()
        if not api.is_configured:
            return False, get_router_text("err_opnsense_api_required")

        ok_plan, interfaces, transit_keys, iface_err = await self._resolve_port_block_plan(api)
        if not ok_plan:
            return False, get_router_text("desc_opnsense_err", desc=iface_err)

        tag = _rule_tag("SENTINEL-PORT-BLOCK", ip, port, proto)
        await self._delete_rules_by_description(api, tag)

        seq = self._port_block_sequence
        transit_dir = self._transit_direction
        ip_proto = _ip_protocol_flag(ip)
        proto_low = proto.lower()

        created_uuids: List[str] = []
        for iface in interfaces:
            payload = self._build_port_block_rule_payload(
                iface=iface,
                is_transit=(iface.lower() in transit_keys),
                transit_direction=transit_dir,
                seq=seq,
                ip_proto=ip_proto,
                proto_low=proto_low,
                ip=ip,
                port=port,
                tag=tag,
            )
            ok, uuid, err = await api.add_rule(payload)
            if not ok:
                await self._rollback_created_rules(api, created_uuids)
                return False, get_router_text("desc_opnsense_err", desc=err)
            if uuid:
                created_uuids.append(uuid)

        apply_ok, apply_err = await api.apply_filter()
        if not apply_ok:
            await self._rollback_created_rules(api, created_uuids)
            return False, get_router_text("desc_opnsense_err", desc=apply_err)
        await self._kill_ip_states(api, ip, runner)
        return True, get_router_text("desc_ban_port_opnsense", port=port, proto=proto)

    async def sync_port_bans(
        self,
        active_bans: Sequence[Any],
        *,
        ssh_cmd: Optional[SSHRunner] = None,
    ) -> Tuple[int, str]:
        """Synchronizes active DB port bans with OPNsense rules across primary and transit interfaces."""
        api = self._get_api()
        if not api.is_configured:
            return 0, ""

        ok_plan, interfaces, transit_keys, iface_err = await self._resolve_port_block_plan(api)
        if not ok_plan:
            return 0, iface_err

        desired_by_tag: Dict[str, Tuple[str, int, str]] = {}
        for item in active_bans:
            if isinstance(item, dict):
                raw_ip = str(item.get("client_ip") or "").strip()
                raw_port = item.get("port")
                raw_proto = str(item.get("protocol") or "tcp").strip().lower()
            elif isinstance(item, (tuple, list)) and len(item) >= 3:
                raw_ip = str(item[0] or "").strip()
                raw_port = item[1]
                raw_proto = str(item[2] or "tcp").strip().lower()
            else:
                continue
            try:
                norm_ip = str(ipaddress.ip_address(raw_ip))
                port_num = int(raw_port)
            except (TypeError, ValueError):
                continue
            if port_num < 1 or port_num > 65535 or raw_proto not in ("tcp", "udp"):
                continue
            tag = _rule_tag("SENTINEL-PORT-BLOCK", norm_ip, port_num, raw_proto)
            desired_by_tag[tag] = (norm_ip, port_num, raw_proto)

        ok_search, existing_rows, search_err = await api.search_rules("SENTINEL-PORT-BLOCK:")
        if not ok_search:
            return 0, search_err

        seq = self._port_block_sequence
        transit_dir = self._transit_direction

        existing_by_tag: Dict[str, List[Dict[str, Any]]] = {}
        delete_uuids: List[str] = []
        for row in existing_rows or []:
            if not isinstance(row, dict) or not row.get("uuid"):
                continue
            descr = str(row.get("description") or "").strip()
            if not descr.startswith("SENTINEL-PORT-BLOCK:"):
                continue
            if descr not in desired_by_tag:
                delete_uuids.append(str(row["uuid"]))
            else:
                existing_by_tag.setdefault(descr, []).append(row)

        to_add: List[Tuple[str, int, str, str, str]] = []
        for tag, (ip, port, proto) in desired_by_tag.items():
            rows_for_tag = existing_by_tag.get(tag, [])
            satisfied_ifaces: Set[str] = set()
            expected_by_iface = {
                iface.lower(): (transit_dir if iface.lower() in transit_keys else "in")
                for iface in interfaces
            }

            for row in rows_for_tag:
                row_uuid = str(row["uuid"])
                row_iface = str(row.get("interface") or "").strip().lower()
                expected_dir = expected_by_iface.get(row_iface)
                if expected_dir is None or row_iface in satisfied_ifaces:
                    delete_uuids.append(row_uuid)
                    continue

                row_enabled = str(row.get("enabled") if row.get("enabled") is not None else "1").strip().lower() in ("1", "true")
                row_seq = str(row.get("sequence") or "").strip() == seq
                row_action = str(row.get("action") or "").strip().lower() == "block"
                row_quick = str(row.get("quick") if row.get("quick") is not None else "1").strip().lower() in ("1", "true")
                row_dir = str(row.get("direction") or "in").strip().lower() == expected_dir
                row_src = str(row.get("source_net") or ip).strip() == ip
                row_dport = str(row.get("destination_port") or str(port)).strip() == str(port)
                row_proto = str(row.get("protocol") or proto).strip().lower() == proto

                if row_enabled and row_seq and row_action and row_quick and row_dir and row_src and row_dport and row_proto:
                    satisfied_ifaces.add(row_iface)
                else:
                    delete_uuids.append(row_uuid)

            for iface in interfaces:
                if iface.lower() not in satisfied_ifaces:
                    to_add.append((ip, port, proto, iface, tag))

        if not delete_uuids and not to_add:
            return 0, ""

        for del_uuid in delete_uuids:
            del_ok, del_err = await api.delete_rule(del_uuid)
            if not del_ok:
                return 0, del_err or f"delete_rule failed for {del_uuid}"

        created_uuids: List[str] = []
        affected_ips: Set[str] = set()
        for ip, port, proto, iface, tag in to_add:
            payload = self._build_port_block_rule_payload(
                iface=iface,
                is_transit=(iface.lower() in transit_keys),
                transit_direction=transit_dir,
                seq=seq,
                ip_proto=_ip_protocol_flag(ip),
                proto_low=proto,
                ip=ip,
                port=port,
                tag=tag,
            )
            add_ok, add_uuid, add_err = await api.add_rule(payload)
            if not add_ok:
                await self._rollback_created_rules(api, created_uuids)
                return 0, add_err or f"add_rule failed for {tag} ({iface})"
            if add_uuid:
                created_uuids.append(add_uuid)
            affected_ips.add(ip)

        apply_ok, apply_err = await api.apply_filter()
        if not apply_ok:
            await self._rollback_created_rules(api, created_uuids)
            return 0, apply_err or "apply_filter failed"

        runner = ssh_cmd or _default_ssh_cmd()
        for ip in sorted(affected_ips):
            await self._kill_ip_states(api, ip, runner)

        return len(delete_uuids) + len(to_add), ""

    async def unban_port(self, ip: str, port: int, proto: str, *, ssh_cmd: Optional[SSHRunner] = None) -> Tuple[bool, str]:
        api = self._get_api()
        if not api.is_configured:
            return False, get_router_text("err_opnsense_api_required")
        tag = _rule_tag("SENTINEL-PORT-BLOCK", ip, port, proto)
        ok, err = await self._delete_rules_by_description(api, tag)
        if not ok:
            return False, err or get_router_text("desc_unban_port_failed")
        return True, get_router_text("desc_unban_port_success")

    async def allow_port(self, ip: str, port: int, proto: str, *, ssh_cmd: Optional[SSHRunner] = None) -> Tuple[bool, str]:
        # On OPNsense, never create pass quick rules on sequence=1: they intercept traffic before
        # Policy-Based Routing (VPN/Multi-WAN gateways) and bypass admin block rules.
        # Alert/autoban suppression is handled in the bot's router_allowed_ports database.
        is_all = (port == 0 or proto == "all")
        msg = (
            get_router_text("desc_allow_all_opnsense")
            if is_all
            else get_router_text("desc_allow_port_opnsense", port=port, proto=proto)
        )
        return True, msg

    async def disallow_port(self, ip: str, port: int, proto: str, *, ssh_cmd: Optional[SSHRunner] = None) -> Tuple[bool, str]:
        api = self._get_api()
        if api.is_configured:
            tag = _rule_tag("SENTINEL-PORT-ALLOW", ip, port, proto)
            ok, err = await self._delete_rules_by_description(api, tag)
            if not ok:
                return False, err or get_router_text("desc_disallow_failed")
        return True, get_router_text("desc_disallow_success")

    async def cleanup_legacy_port_allow_rules(
        self,
        *,
        api: Optional[OPNsenseAPIClient] = None,
    ) -> Tuple[int, str]:
        """Removes legacy SENTINEL-PORT-ALLOW:* filter rules that can override PBR and block policies."""
        client = api if api is not None else self._get_api()
        if not getattr(client, "is_configured", False):
            return 0, ""

        search_call = client.search_rules("SENTINEL-PORT-ALLOW:")
        search_res = await search_call if inspect.isawaitable(search_call) else search_call
        if not isinstance(search_res, tuple) or len(search_res) != 3:
            return 0, ""
        ok, rows, err = search_res
        if not ok:
            return 0, err or "search_rules failed"

        matching_uuids = [
            str(r["uuid"])
            for r in (rows or [])
            if isinstance(r, dict)
            and r.get("uuid")
            and str(r.get("description") or "").strip().startswith("SENTINEL-PORT-ALLOW:")
        ]
        if not matching_uuids:
            return 0, ""

        deleted = 0
        for uuid in matching_uuids:
            del_call = client.delete_rule(uuid)
            del_res = await del_call if inspect.isawaitable(del_call) else del_call
            if isinstance(del_res, tuple) and len(del_res) >= 2 and not del_res[0]:
                if deleted > 0:
                    apply_call = client.apply_filter()
                    if inspect.isawaitable(apply_call):
                        await apply_call
                return deleted, str(del_res[1] or f"delete_rule failed for {uuid}")
            deleted += 1

        apply_call = client.apply_filter()
        apply_res = await apply_call if inspect.isawaitable(apply_call) else apply_call
        if isinstance(apply_res, tuple) and len(apply_res) >= 2 and not apply_res[0]:
            return deleted, str(apply_res[1] or "apply_filter failed")
        return deleted, ""

    async def get_clients(self, *, ssh_cmd: Optional[SSHRunner] = None) -> List[Dict]:
        runner = ssh_cmd or _default_ssh_cmd()
        api = self._get_api()
        clients: Dict[str, Dict[str, Any]] = {}

        api_arp_ok = False
        if api.is_configured:
            ok_arp, arp_rows, err_arp = await api.get_arp_table()
            if not ok_arp:
                logging.warning("[OPNsense] ARP API failed (%s); falling back to SSH if available.", err_arp)
            else:
                api_arp_ok = True
                dhcp_rows = await api.get_dhcp_leases()
                for row in dhcp_rows:
                    ip = str(row.get("address") or row.get("ip") or "").strip()
                    mac = str(row.get("hwaddr") or row.get("mac") or "").strip().lower()
                    hostname = str(row.get("hostname") or row.get("client-hostname") or "").strip()
                    if not ip or ip.startswith("169.254.") or ip == "0.0.0.0":
                        continue
                    clients[ip] = {
                        "ip": ip,
                        "mac": mac,
                        "hostname": hostname or get_router_text("hostname_unknown"),
                        "active": False,
                    }

                for row in arp_rows:
                    ip = str(row.get("ip") or "").strip()
                    mac = str(row.get("mac") or "").strip().lower()
                    hostname = str(row.get("hostname") or "").strip()
                    expired = bool(row.get("expired", False))
                    if not ip or ip.startswith("169.254.") or ip == "0.0.0.0":
                        continue
                    is_active = not expired and bool(mac) and "incomplete" not in mac
                    if ip in clients:
                        clients[ip]["active"] = is_active
                        if not clients[ip]["mac"] and mac:
                            clients[ip]["mac"] = mac
                        if hostname and clients[ip]["hostname"] == get_router_text("hostname_unknown"):
                            clients[ip]["hostname"] = hostname
                    else:
                        clients[ip] = {
                            "ip": ip,
                            "mac": mac,
                            "hostname": hostname or get_router_text("hostname_unknown"),
                            "active": is_active,
                        }

        if (not api.is_configured or not api_arp_ok) and self._has_ssh_credentials():
            clients = await self._get_clients_via_ssh(runner)

        excluded = {"127.0.0.1", "0.0.0.0", settings.router_ssh_host}
        excluded.update(settings.get_router_gateway_ips())
        for self_ip in excluded:
            clients.pop(self_ip, None)

        return sorted(list(clients.values()), key=lambda c: c["ip"])

    async def _get_clients_via_ssh(self, runner: SSHRunner) -> Dict[str, Dict[str, Any]]:
        cmd = (
            "cat /var/dhcpd/var/db/dhcpd.leases 2>/dev/null; "
            "echo '===KEA==='; "
            "cat /var/db/kea/kea-leases4.csv 2>/dev/null; "
            "echo '===DNSMASQ==='; "
            "cat /var/db/dnsmasq.leases 2>/dev/null; "
            "echo '===ARP==='; "
            "arp -an 2>/dev/null; "
            "true"
        )
        ok, stdout, stderr = await runner(cmd)
        if not ok:
            logging.error("Failed to fetch OPNsense clients via SSH: %s", stderr)
            return {}

        clients: Dict[str, Dict[str, Any]] = {}
        isc_part, rest = (stdout.split("===KEA===", 1) + [""])[:2]
        kea_part, rest = (rest.split("===DNSMASQ===", 1) + [""])[:2]
        dnsmasq_part, arp_part = (rest.split("===ARP===", 1) + [""])[:2]

        for ip, info in _parse_isc_dhcpd_leases(isc_part).items():
            if not ip.startswith("169.254.") and ip != "0.0.0.0":
                clients[ip] = {
                    "ip": ip,
                    "mac": info["mac"],
                    "hostname": info["hostname"] or get_router_text("hostname_unknown"),
                    "active": False,
                }

        for ip, info in _parse_kea_leases_csv(kea_part).items():
            if not ip.startswith("169.254.") and ip != "0.0.0.0":
                clients[ip] = {
                    "ip": ip,
                    "mac": info["mac"],
                    "hostname": info["hostname"] or get_router_text("hostname_unknown"),
                    "active": False,
                }

        for line in dnsmasq_part.splitlines():
            tokens = line.strip().split()
            if len(tokens) >= 4:
                mac = tokens[1].lower()
                ip = tokens[2]
                hostname = tokens[3] if tokens[3] != "*" else ""
                if ip and not ip.startswith("169.254.") and ip != "0.0.0.0":
                    clients[ip] = {
                        "ip": ip,
                        "mac": mac,
                        "hostname": hostname or get_router_text("hostname_unknown"),
                        "active": False,
                    }

        for line in arp_part.splitlines():
            match = re.search(r"\((.*?)\) at (\S+)", line)
            if not match:
                continue
            ip = match.group(1)
            mac = match.group(2).lower()
            is_active = "(incomplete)" not in line and "<incomplete>" not in line
            if ip.startswith("169.254.") or ip == "0.0.0.0":
                continue
            if ip in clients:
                clients[ip]["active"] = is_active
                if not clients[ip]["mac"] and mac != "(incomplete)":
                    clients[ip]["mac"] = mac
            else:
                clients[ip] = {
                    "ip": ip,
                    "mac": "" if mac == "(incomplete)" else mac,
                    "hostname": get_router_text("hostname_unknown"),
                    "active": is_active,
                }

        return clients

    async def list_blocked_ips(self, *, ssh_cmd: Optional[SSHRunner] = None) -> Tuple[bool, Dict[str, List[str]], str]:
        runner = ssh_cmd or _default_ssh_cmd()
        api = self._get_api()
        alias_name = self._alias_name

        if api.is_configured:
            ok, ips, err = await api.list_alias_ips(alias_name)
            if ok:
                return True, {ip: [f"opnsense:alias:{alias_name}"] for ip in ips}, ""
            if not self._has_ssh_credentials():
                return False, {}, err

        ok, stdout, stderr = await runner(f"pfctl -t {alias_name} -T show 2>/dev/null; true")
        if not ok:
            return False, {}, stderr or stdout
        detected: Dict[str, List[str]] = {}
        for line in stdout.splitlines():
            candidate = line.strip().split("/")[0].strip()
            if not candidate:
                continue
            try:
                ip_norm = str(ipaddress.ip_address(candidate))
            except ValueError:
                continue
            detected.setdefault(ip_norm, []).append(f"pfctl:{alias_name}:{line.strip()}")
        return True, detected, ""

    async def setup_logging_rules(self, *, ssh_cmd: Optional[SSHRunner] = None, skip_remove: bool = False) -> bool:
        runner = ssh_cmd or _default_ssh_cmd()
        if not settings.router_monitor_enable:
            logging.warning("router_ips_router_monitoring_is_disabled_in")
            return False

        api = self._get_api()
        api_ok = False
        if api.is_configured:
            api_ok, err = await api.ensure_ban_alias_and_rule(self._alias_name, interface=self._lan_iface)
            if not api_ok:
                logging.warning("[OPNsense] Ban alias check warning: %s", err)
            cleaned_cnt, clean_err = await self.cleanup_legacy_port_allow_rules(api=api)
            if clean_err:
                logging.warning("[OPNsense] Legacy port-allow cleanup warning: %s", clean_err)
            elif cleaned_cnt > 0:
                logging.info("[OPNsense] Removed %d legacy SENTINEL-PORT-ALLOW rule(s).", cleaned_cnt)

        mode = (getattr(settings, "router_monitor_mode", "") or "").strip().lower()
        if mode == "syslog_udp":
            syslog_port = int(getattr(settings, "opnsense_syslog_port", 5514))
            logging.info("router_ips_opnsense_syslog_udp_ready", syslog_port)
            return api_ok if api.is_configured else True

        if ssh_cmd is not None or self._has_ssh_credentials():
            ok_log, _, err_log = await runner("test -r /var/log/filter/latest.log")
            if ok_log:
                logging.info("router_ips_opnsense_filterlog_ready")
                return True
            logging.warning("router_ips_opnsense_filterlog_not_readable", err_log or "/var/log/filter/latest.log")
            return False

        return api.is_configured

    async def remove_logging_rules(self, *, ssh_cmd: Optional[SSHRunner] = None) -> None:
        # OPNsense filter logging relies on admin-configured LAN pass rules; do not mutate admin pass policy on stop.
        return None
