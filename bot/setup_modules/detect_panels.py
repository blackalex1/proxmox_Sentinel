#!/usr/bin/env python3
import sys
import os
import asyncio
import json
import logging

# Configure logging to print to stderr so it does not clutter stdout JSON
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s', stream=sys.stderr)

# Add parent directory to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

try:
    from core.spectre_client import spectre_manager
except Exception as e:
    logging.error("failed_to_import_spectre_manager", e)
    sys.exit(1)

async def main():
    try:
        from modules.proxmox.api import proxmox_manager
        spectre_manager.configure(lxc_provider=proxmox_manager)
        await spectre_manager.discover_panels()

        panels_list = []
        for p in spectre_manager.iter_panels():
            # Filter out manual panels if they are already in the settings,
            # because we want to see what was auto-detected.
            if p.source_type in ('lxc', 'vps'):
                panels_list.append({
                    "name": p.name,
                    "url": p.url,
                    "token": p.token,
                    "secret_path": p.secret_path
                })

        # Print JSON list of newly auto-detected panels to stdout
        print(json.dumps(panels_list))
    except Exception as e:
        logging.error("error_while_searching_for_panels", e)
        sys.exit(1)
    finally:
        await spectre_manager.close_all()

if __name__ == "__main__":
    asyncio.run(main())
