"""Lightweight stdlib-only atomic file I/O, CLI bilingual text, and .env helpers."""

from __future__ import annotations

import json
import os
import threading
from typing import Any, Dict, Optional, Tuple


def get_lang() -> str:
    """Returns configured bot language ('ru'/'en'), defaulting to 'en' if unavailable."""
    try:
        from core.config import settings
        return getattr(settings, "bot_language", "en") or "en"
    except Exception:
        return "en"


def echo_lang(ru: str, en: str) -> str:
    """Selects Russian or English CLI text according to get_lang()."""
    return ru if get_lang() == "ru" else en


def print_lang(ru: str, en: str) -> None:
    """Prints localized CLI text selected via echo_lang()."""
    print(echo_lang(ru, en))


def atomic_write_text(
    target_path: str,
    data: str,
    *,
    encoding: str = "utf-8",
    mode: Optional[int] = None,
) -> None:
    """Atomically writes text to target_path via a PID/thread-unique temp file."""
    tmp_target = f"{target_path}.tmp.{os.getpid()}.{threading.get_ident()}"
    try:
        with open(tmp_target, "w", encoding=encoding) as f:
            f.write(data)
        if mode is not None:
            try:
                os.chmod(tmp_target, mode)
            except Exception:
                pass
        os.replace(tmp_target, target_path)
    except Exception:
        try:
            if os.path.exists(tmp_target):
                os.remove(tmp_target)
        except Exception:
            pass
        raise


def atomic_write_json(
    target_path: str,
    payload: Any,
    *,
    encoding: str = "utf-8",
    indent: Optional[int] = 2,
    ensure_ascii: bool = False,
    mode: Optional[int] = None,
) -> None:
    """Serializes payload as JSON and writes it atomically to target_path."""
    serialized = json.dumps(payload, ensure_ascii=ensure_ascii, indent=indent)
    atomic_write_text(target_path, serialized, encoding=encoding, mode=mode)


def ensure_utf8_env(path: str) -> None:
    """Converts a .env file from CP1251/legacy encodings to UTF-8 atomically if needed."""
    if not path or not os.path.exists(path):
        return
    try:
        with open(path, 'r', encoding='utf-8') as f:
            f.read()
        return
    except UnicodeDecodeError:
        pass

    try:
        with open(path, 'r', encoding='cp1251') as f:
            content = f.read()
        atomic_write_text(path, content)
        return
    except Exception:
        pass

    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            content = f.read()
        atomic_write_text(path, content)
    except Exception:
        pass


def parse_env_content(content: str) -> Dict[str, str]:
    """Parses raw .env text content into a dict of key -> unquoted value."""
    result: Dict[str, str] = {}
    for line in (content or "").splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        if '=' in line:
            k, v = line.split('=', 1)
            result[k.strip()] = v.strip().strip('"').strip("'")
    return result


def read_env_file(env_path: str) -> Dict[str, str]:
    """Reads and parses a .env file after normalizing encoding to UTF-8."""
    if not env_path or not os.path.exists(env_path):
        return {}
    ensure_utf8_env(env_path)
    with open(env_path, 'r', encoding='utf-8') as f:
        return parse_env_content(f.read())


def set_env_value(
    env_path: str,
    key: str,
    value: str,
    *,
    create_if_missing: bool = False,
) -> bool:
    """Updates or appends KEY=VALUE in a .env file atomically."""
    if not env_path:
        return False
    exists = os.path.exists(env_path)
    if not exists:
        if not create_if_missing:
            return False
        lines = []
    else:
        ensure_utf8_env(env_path)
        with open(env_path, 'r', encoding='utf-8') as f:
            lines = f.readlines()

    updated = False
    new_lines = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(key) and '=' in stripped:
            k, _ = stripped.split('=', 1)
            if k.strip() == key:
                new_lines.append(f"{key}={value}\n")
                updated = True
                continue
        new_lines.append(line)

    if not updated:
        if new_lines and not new_lines[-1].endswith('\n'):
            new_lines[-1] += '\n'
        new_lines.append(f"{key}={value}\n")

    atomic_write_text(env_path, "".join(new_lines))
    return True


def modify_env_list_value(
    env_path: str,
    key: str,
    value: str,
    *,
    remove: bool = False,
    list_keys: Tuple[str, ...] = ("TRUSTED_ADMIN_IPS",),
) -> Tuple[bool, str]:
    """Adds, removes, or clears a scalar or comma-separated .env value atomically.

    Returns (success, action) where action is one of:
    'missing_file', 'removed_item', 'cleared', 'added_item', 'updated',
    'appended', or 'unchanged'.
    """
    if not env_path or not os.path.exists(env_path):
        return False, "missing_file"

    ensure_utf8_env(env_path)
    with open(env_path, 'r', encoding='utf-8') as f:
        lines = f.readlines()

    found = False
    action = "unchanged"
    new_lines = []

    for line in lines:
        stripped = line.strip()
        if stripped.startswith(key) and '=' in stripped:
            k, val = stripped.split('=', 1)
            if k.strip() == key:
                found = True
                is_list = (',' in val) or (key in list_keys)
                if remove:
                    if is_list:
                        items = [x.strip() for x in val.split(',') if x.strip()]
                        if value in items:
                            items.remove(value)
                        if items:
                            new_lines.append(f"{key}={','.join(items)}\n")
                            action = "removed_item"
                        else:
                            new_lines.append(f"{key}=\n")
                            action = "cleared"
                    else:
                        new_lines.append(f"{key}=\n")
                        action = "cleared"
                else:
                    if is_list:
                        items = [x.strip() for x in val.split(',') if x.strip()]
                        if value not in items:
                            items.append(value)
                        new_lines.append(f"{key}={','.join(items)}\n")
                        action = "added_item"
                    else:
                        new_lines.append(f"{key}={value}\n")
                        action = "updated"
                continue
        new_lines.append(line)

    if not found and not remove:
        if new_lines and not new_lines[-1].endswith('\n'):
            new_lines[-1] += '\n'
        new_lines.append(f"{key}={value}\n")
        action = "appended"

    atomic_write_text(env_path, "".join(new_lines))
    return True, action
