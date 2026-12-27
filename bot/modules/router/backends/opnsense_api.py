import logging
import re
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

import aiohttp

from core.config import settings

_CANONICAL_IFACE_KEY_RE = re.compile(r"^(?:lan|wan|opt\d+)$", re.IGNORECASE)
_INTERFACE_MAP_TTL_SEC = 300.0
_interface_map_cache: Dict[str, Tuple[float, Dict[str, str]]] = {}


class OPNsenseAPIClient:
    """Async REST API client for OPNsense (firewall alias_util, filter, diagnostics ARP/states, DHCP leases)."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        api_secret: Optional[str] = None,
        verify_ssl: Optional[bool] = None,
        timeout: float = 15.0,
    ):
        self.base_url = (base_url if base_url is not None else settings.get_opnsense_api_base_url()).rstrip("/")
        self.api_key = api_key if api_key is not None else (settings.opnsense_api_key or "")
        self.api_secret = api_secret if api_secret is not None else (settings.opnsense_api_secret or "")
        self.verify_ssl = bool(settings.opnsense_verify_ssl) if verify_ssl is None else bool(verify_ssl)
        self.timeout = float(timeout)

    @property
    def is_configured(self) -> bool:
        return bool(self.base_url and self.api_key and self.api_secret)

    @property
    def host(self) -> str:
        if not self.base_url:
            return ""
        return urlparse(self.base_url).hostname or ""

    @property
    def port(self) -> int:
        if not self.base_url:
            return 443
        parsed = urlparse(self.base_url)
        if parsed.port:
            return int(parsed.port)
        return 80 if parsed.scheme == "http" else 443

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: Optional[Dict[str, Any]] = None,
        params: Optional[Dict[str, Any]] = None,
    ) -> Tuple[bool, Any, str]:
        if not self.is_configured:
            return False, None, "OPNsense API credentials are not configured"

        url = f"{self.base_url}/{path.lstrip('/')}"
        auth = aiohttp.BasicAuth(self.api_key, self.api_secret)
        ssl_param: Any = None if self.verify_ssl else False
        client_timeout = aiohttp.ClientTimeout(total=self.timeout)

        try:
            async with aiohttp.ClientSession(auth=auth, timeout=client_timeout) as session:
                req_kwargs: Dict[str, Any] = {"ssl": ssl_param}
                if json_body is not None:
                    req_kwargs["json"] = json_body
                if params is not None:
                    req_kwargs["params"] = params

                async with session.request(method.upper(), url, **req_kwargs) as resp:
                    raw_text = await resp.text()
                    try:
                        data = await resp.json(content_type=None)
                    except Exception:
                        data = raw_text.strip()

                    if resp.status >= 400:
                        err_detail = data.get("message") if isinstance(data, dict) else (raw_text.strip() or resp.reason)
                        return False, data, f"HTTP {resp.status}: {err_detail}"

                    if isinstance(data, dict):
                        status_val = str(data.get("status", "")).lower()
                        result_val = str(data.get("result", "")).lower()
                        if status_val == "failed" or result_val == "failed":
                            msg = str(data.get("message") or data.get("validations") or data)
                            return False, data, msg

                    return True, data, ""
        except aiohttp.ClientError as e:
            return False, None, str(e) or type(e).__name__
        except Exception as e:
            return False, None, str(e) or type(e).__name__

    # --- Firewall Alias Utilities ---

    async def list_aliases(self) -> Tuple[bool, Any, str]:
        return await self._request("GET", "/api/firewall/alias_util/aliases")

    async def list_alias_ips(self, alias_name: str) -> Tuple[bool, List[str], str]:
        ok, data, err = await self._request("GET", f"/api/firewall/alias_util/list/{alias_name}")
        if not ok:
            return False, [], err
        rows = data.get("rows", []) if isinstance(data, dict) else []
        ips: List[str] = []
        for row in rows:
            if isinstance(row, dict):
                ip = str(row.get("ip") or row.get("address") or "").strip()
                if ip:
                    ips.append(ip)
            elif isinstance(row, str) and row.strip():
                ips.append(row.strip())
        return True, ips, ""

    async def add_to_alias(self, alias_name: str, address: str) -> Tuple[bool, str]:
        ok, data, err = await self._request(
            "POST",
            f"/api/firewall/alias_util/add/{alias_name}",
            json_body={"address": address},
        )
        if not ok:
            return False, err
        return True, "ok"

    async def delete_from_alias(self, alias_name: str, address: str) -> Tuple[bool, str]:
        ok, data, err = await self._request(
            "POST",
            f"/api/firewall/alias_util/delete/{alias_name}",
            json_body={"address": address},
        )
        if not ok:
            return False, err
        return True, "ok"

    async def ensure_ban_alias_and_rule(self, alias_name: str, interface: str = "lan") -> Tuple[bool, str]:
        """Ensures the external ban alias and a quick block rule for it exist in OPNsense."""
        ok_alias, data_alias, err_alias = await self._request(
            "GET", f"/api/firewall/alias/get_alias_uuid/{alias_name}"
        )
        alias_exists = ok_alias and isinstance(data_alias, dict) and bool(data_alias.get("uuid"))

        if not alias_exists:
            ok_add, _, err_add = await self._request(
                "POST",
                "/api/firewall/alias/add_item",
                json_body={
                    "alias": {
                        "enabled": "1",
                        "name": alias_name,
                        "type": "external",
                        "description": "Sentinel Controller blocked IPs",
                    }
                },
            )
            if not ok_add:
                return False, f"Failed to create alias {alias_name}: {err_add}"
            ok_reconf, _, err_reconf = await self._request("POST", "/api/firewall/alias/reconfigure")
            if not ok_reconf:
                return False, f"Failed to reconfigure aliases: {err_reconf}"

        ok_rules, rules, _ = await self.search_rules("ROUTER-IPS-BLOCK")
        has_rule = ok_rules and any(
            isinstance(r, dict)
            and r.get("description") == "ROUTER-IPS-BLOCK"
            and alias_name in str(r.get("source_net") or "")
            for r in rules
        )
        if not has_rule:
            ok_r, _, err_r = await self.add_rule(
                {
                    "enabled": "1",
                    "sequence": "10",
                    "action": "block",
                    "quick": "1",
                    "interface": interface or "lan",
                    "ipprotocol": "inet46",
                    "protocol": "any",
                    "source_net": alias_name,
                    "destination_net": "any",
                    "description": "ROUTER-IPS-BLOCK",
                }
            )
            if not ok_r:
                logging.warning("[OPNsense] Created alias %s, but failed to auto-create block rule: %s", alias_name, err_r)
            else:
                await self.apply_filter()

        return True, "ok"

    # --- State Management ---

    async def kill_states(self, ip_filter: str) -> Tuple[bool, str]:
        ok, _, err = await self._request(
            "POST",
            "/api/diagnostics/firewall/kill_states",
            json_body={"filter": ip_filter},
        )
        return ok, err

    # --- Firewall Filter Automation Rules ---

    async def search_rules(self, search_phrase: str = "") -> Tuple[bool, List[Dict[str, Any]], str]:
        payload = {"current": 1, "rowCount": 500, "searchPhrase": search_phrase}
        ok, data, err = await self._request("POST", "/api/firewall/filter/search_rule", json_body=payload)
        if not ok and "404" in err:
            ok, data, err = await self._request("GET", "/api/firewall/filter/search_rule", params={"searchPhrase": search_phrase})
        if not ok:
            return False, [], err
        rows = data.get("rows", []) if isinstance(data, dict) else []
        return True, [r for r in rows if isinstance(r, dict)], ""

    async def add_rule(self, rule_fields: Dict[str, Any]) -> Tuple[bool, str, str]:
        ok, data, err = await self._request("POST", "/api/firewall/filter/add_rule", json_body={"rule": rule_fields})
        if not ok:
            return False, "", err
        uuid = str(data.get("uuid", "")) if isinstance(data, dict) else ""
        return True, uuid, ""

    async def delete_rule(self, uuid: str) -> Tuple[bool, str]:
        ok, _, err = await self._request("POST", f"/api/firewall/filter/del_rule/{uuid}")
        return ok, err

    async def get_filter_interface_map(self, *, force_refresh: bool = False) -> Tuple[bool, Dict[str, str], str]:
        """Fetches OPNsense Firewall Filter interface key -> display label mapping from /api/firewall/filter/get_rule."""
        cache_key = self.base_url or "default"
        now = time.monotonic()
        if not force_refresh:
            cached = _interface_map_cache.get(cache_key)
            if cached is not None and (now - cached[0]) < _INTERFACE_MAP_TTL_SEC:
                return True, dict(cached[1]), ""

        ok, data, err = await self._request("GET", "/api/firewall/filter/get_rule")
        if not ok:
            return False, {}, err

        rule_obj = data.get("rule", {}) if isinstance(data, dict) else {}
        raw_ifaces = rule_obj.get("interface", {}) if isinstance(rule_obj, dict) else {}
        if not isinstance(raw_ifaces, dict) or not raw_ifaces:
            return False, {}, "OPNsense filter/get_rule returned no interface options"

        iface_map: Dict[str, str] = {}
        for key, meta in raw_ifaces.items():
            clean_key = str(key or "").strip()
            if not clean_key:
                continue
            label = str(meta.get("value") or "").strip() if isinstance(meta, dict) else str(meta or "").strip()
            iface_map[clean_key] = label or clean_key

        _interface_map_cache[cache_key] = (now, dict(iface_map))
        return True, iface_map, ""

    async def resolve_interface_keys(self, configured_interfaces: Sequence[str]) -> Tuple[bool, List[str], str]:
        """Resolves OPNsense internal interface keys or UI labels (e.g. opt1 or [DMZ]) into API keys."""
        cleaned = [str(item or "").strip().strip("[]").strip() for item in configured_interfaces]
        cleaned = [item for item in cleaned if item]
        if not cleaned:
            return True, ["lan"], ""

        if all(_CANONICAL_IFACE_KEY_RE.match(item) for item in cleaned):
            deduped: List[str] = []
            for item in cleaned:
                low = item.lower()
                if low not in deduped:
                    deduped.append(low)
            return True, deduped, ""

        ok, iface_map, err = await self.get_filter_interface_map()
        if not ok:
            return False, [], err

        def _build_lookup(mapping: Dict[str, str]) -> Dict[str, str]:
            table: Dict[str, str] = {}
            for key, label in mapping.items():
                table.setdefault(key.strip().lower(), key)
                norm_label = str(label or "").strip().strip("[]").strip().lower()
                if norm_label:
                    table.setdefault(norm_label, key)
            return table

        lookup = _build_lookup(iface_map)
        missing = [item for item in cleaned if item.lower() not in lookup]
        if missing:
            ok_ref, refreshed_map, err_ref = await self.get_filter_interface_map(force_refresh=True)
            if not ok_ref:
                return False, [], err_ref
            iface_map = refreshed_map
            lookup = _build_lookup(iface_map)

        resolved: List[str] = []
        for item in cleaned:
            canonical = lookup.get(item.lower())
            if canonical is None:
                available = ", ".join(f"{k} ({v})" for k, v in iface_map.items())
                return False, [], f"Unknown OPNsense interface '{item}'. Available: {available}"
            if canonical not in resolved:
                resolved.append(canonical)
        return True, resolved, ""

    async def apply_filter(self) -> Tuple[bool, str]:
        ok, _, err = await self._request("POST", "/api/firewall/filter/apply")
        if not ok and "404" in err:
            ok, _, err = await self._request("POST", "/api/firewall/filter_base/apply")
        return ok, err

    # --- Client Discovery (ARP + DHCP) ---

    async def get_arp_table(self) -> Tuple[bool, List[Dict[str, Any]], str]:
        ok, data, err = await self._request("GET", "/api/diagnostics/interface/get_arp")
        if not ok and "404" in err:
            ok, data, err = await self._request("GET", "/api/diagnostics/interface/getArp")
        if not ok:
            return False, [], err
        if isinstance(data, list):
            return True, [item for item in data if isinstance(item, dict)], ""
        if isinstance(data, dict) and isinstance(data.get("rows"), list):
            return True, [item for item in data["rows"] if isinstance(item, dict)], ""
        return True, [], ""

    async def get_dhcp_leases(self) -> List[Dict[str, Any]]:
        """Fetches active DHCP leases across ISC DHCPv4, Kea DHCPv4, or Dnsmasq APIs."""
        leases: List[Dict[str, Any]] = []
        endpoints = (
            ("POST", "/api/kea/leases4/search", {"current": 1, "rowCount": 1000}, None),
            ("GET", "/api/dnsmasq/leases/search", None, None),
            ("POST", "/api/dhcpv4/leases/search_lease", {"current": 1, "rowCount": 1000}, None),
            ("GET", "/api/dhcpv4/leases/search_lease", None, None),
        )
        for method, path, body, params in endpoints:
            ok, data, _ = await self._request(method, path, json_body=body, params=params)
            if not ok or not isinstance(data, dict):
                continue
            rows = data.get("rows")
            if isinstance(rows, list) and rows:
                leases.extend(r for r in rows if isinstance(r, dict))
                break
        return leases
