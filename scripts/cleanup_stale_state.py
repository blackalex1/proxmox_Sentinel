#!/usr/bin/env python3
"""Universal CLI helper for pruning stale entries in vpn_history.db and bot/bin/*.tmp.* artifacts."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import List, Tuple

CONTROLLER_ROOT = Path(__file__).resolve().parent.parent
BOT_ROOT = CONTROLLER_ROOT / "bot"
for _p in (str(CONTROLLER_ROOT), str(BOT_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _parse_approved_pair(raw: str) -> Tuple[str, str]:
    if ":" not in raw:
        raise argparse.ArgumentTypeError(f"Expected USER:IP pair, got {raw!r}")
    username, ip = raw.split(":", 1)
    username = username.strip()
    ip = ip.strip()
    if not username or not ip:
        raise argparse.ArgumentTypeError(f"Empty username or IP in {raw!r}")
    return username, ip


async def _run_cleanup(args: argparse.Namespace) -> dict:
    from core import db as db_mod
    from updater.core.common import cleanup_stale_bin_temp_files

    if args.db_path:
        db_mod.DB_FILE = str(args.db_path)

    db_mod.init_db()

    approved_pairs: List[Tuple[str, str]] = [_parse_approved_pair(p) for p in args.prune_approved_pair]
    summary = await db_mod.prune_stale_bot_state(
        audit_keys=args.prune_audit_key,
        whitelist_nodes=args.prune_whitelist_node,
        router_clients=args.prune_router_client,
        approved_pairs=approved_pairs,
        approved_ips=args.prune_approved_ip,
        dry_run=args.dry_run,
    )

    if args.clean_bin_tmp:
        bin_dir = Path(args.bin_dir) if args.bin_dir else (BOT_ROOT / "bin")
        if args.dry_run:
            import re
            tmp_re = re.compile(r"\.tmp\.([^/\\]+)$")
            matches = [p.name for p in bin_dir.iterdir() if p.is_file() and tmp_re.search(p.name)] if bin_dir.is_dir() else []
            summary["bin_tmp_matched"] = sorted(matches)
        else:
            summary["bin_tmp_removed"] = cleanup_stale_bin_temp_files(str(bin_dir), max_age_sec=args.bin_tmp_max_age)

    return summary


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prune stale Sentinel state records and temporary update files.")
    parser.add_argument("--db-path", default="", help="Override path to vpn_history.db")
    parser.add_argument("--prune-audit-key", action="append", default=[], help="Key to remove from audit_log_last_ids (repeatable)")
    parser.add_argument("--prune-whitelist-node", action="append", default=[], help="Node key to remove from ips_node_whitelists (repeatable)")
    parser.add_argument("--prune-router-client", action="append", default=[], help="Client IP to remove from router_allowed_ports (repeatable)")
    parser.add_argument("--prune-approved-pair", action="append", default=[], help="USER:IP pair to remove from approved_ips (repeatable)")
    parser.add_argument("--prune-approved-ip", action="append", default=[], help="IP to remove from approved_ips (repeatable)")
    parser.add_argument("--clean-bin-tmp", action="store_true", help="Clean orphaned *.tmp.* files from bot/bin/")
    parser.add_argument("--bin-dir", default="", help="Override bin directory path for --clean-bin-tmp")
    parser.add_argument("--bin-tmp-max-age", type=float, default=60.0, help="Minimum age in seconds for --clean-bin-tmp")
    parser.add_argument("--dry-run", action="store_true", help="Report matches without modifying DB or filesystem")
    args = parser.parse_args(argv)

    result = asyncio.run(_run_cleanup(args))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
