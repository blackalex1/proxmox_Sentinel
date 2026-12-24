import logging
import os


def _read_inventory_parsed(directory: str) -> dict:
    """Читает первый найденный файл инвентаря Ansible и разбирает его через Go-ядро (с fallback на Python)."""
    from core import sentinel_core_bridge

    inventory_files = ['hosts.ini', 'inventory', 'hosts']
    for filename in inventory_files:
        path = os.path.join(directory, filename)
        if not os.path.exists(path):
            continue
        try:
            with open(path, 'r', encoding='utf-8') as f:
                content = f.read()
        except Exception as e:
            logging.error(f"Error reading inventory {path}: {e}")
            break

        go_res = sentinel_core_bridge.parse_ansible_inventory(content)
        if isinstance(go_res, dict):
            return {
                "groups": dict(go_res.get("groups") or {}),
                "hosts": sorted(list(go_res.get("hosts") or [])),
                "ansible_host_ips": set(go_res.get("ansible_host_ips") or []),
            }

        res = {"groups": {}, "hosts": set(), "ansible_host_ips": set()}
        is_ignored_section = False
        current_group = None
        for line in content.splitlines():
            line = line.strip()
            if not line or line.startswith('#') or line.startswith(';'):
                continue
            if line.startswith('[') and line.endswith(']'):
                group_name = line[1:-1].strip()
                if ':' in group_name:
                    is_ignored_section = True
                    current_group = None
                else:
                    is_ignored_section = False
                    current_group = group_name
                    if current_group not in res["groups"]:
                        res["groups"][current_group] = []
                continue
            if is_ignored_section:
                continue
            parts = line.split()
            if not parts:
                continue
            for p in parts:
                if p.startswith('ansible_host='):
                    res["ansible_host_ips"].add(p.split('=', 1)[1].strip())
            host = parts[0].split('=')[0]
            if host:
                res["hosts"].add(host)
                if current_group and host not in res["groups"][current_group]:
                    res["groups"][current_group].append(host)
        res["hosts"] = sorted(list(res["hosts"]))
        return res
    return {"groups": {}, "hosts": [], "ansible_host_ips": set()}


def parse_ansible_inventory(directory: str) -> dict:
    """Читает INI-инвентарь Ansible и возвращает группы и отсортированный список хостов."""
    parsed = _read_inventory_parsed(directory)
    return {"groups": parsed["groups"], "hosts": parsed["hosts"]}


def get_ansible_inventory_ips(directory: str) -> set:
    """Возвращает множество IP-адресов (ansible_host=...) из инвентаря Ansible."""
    return set(_read_inventory_parsed(directory)["ansible_host_ips"])
