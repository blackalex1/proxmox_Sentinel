import ast
import os
import sys
import glob
import pytest

# Add bot to sys.path
BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'bot'))
sys.path.insert(0, BASE_DIR)

def get_python_files(directory):
    py_files = []
    for root, _, files in os.walk(directory):
        if "__pycache__" in root or ".venv" in root:
            continue
        for file in files:
            if file.endswith(".py"):
                py_files.append(os.path.join(root, file))
    return py_files

def test_no_inline_multiline_html_in_handlers():
    """
    Scans all handler and monitor files to ensure no handler defines raw multi-line
    HTML alerts or tables inline instead of delegating to core.messages.
    """
    handler_files = get_python_files(os.path.join(BASE_DIR, "handlers"))
    handler_files += get_python_files(os.path.join(BASE_DIR, "modules"))
    
    # Exclude core/messages, locales, test files, and sanitizer utils
    target_files = [
        f for f in handler_files 
        if "messages" not in f and "locales" not in f 
        and not f.endswith("outbox.py") 
        and not f.endswith("rich.py")
        and not (f.endswith("utils.py") and "monitor" in f)
    ]
    
    violations = []
    
    for file_path in target_files:
        rel_path = os.path.relpath(file_path, BASE_DIR)
        with open(file_path, "r", encoding="utf-8") as f:
            source = f.read()
            
        try:
            tree = ast.parse(source, filename=file_path)
        except Exception as e:
            violations.append(f"{rel_path}: Failed to parse AST: {e}")
            continue
            
        for node in ast.walk(tree):
            # Check for multi-line string constants containing table tags or alert banners in handlers
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                val = node.value.strip()
                # If a handler embeds a <table> tag directly rather than in core/messages
                if "<table" in val:
                    violations.append(f"{rel_path}:{node.lineno} Found inline <table...> in handler/monitor: {val[:60]}...")
                    
                # If a handler embeds large multiline markdown alert banners with tables
                if ("### 🚨" in val and "\n" in val) or ("### 🛑" in val and "\n" in val) or ("### ⚠️" in val and "\n" in val):
                    violations.append(f"{rel_path}:{node.lineno} Found inline alert banner template in handler/monitor: {val[:60]}...")

    assert len(violations) == 0, "Found direct message formatting bypassing core.messages:\n" + "\n".join(violations)



def test_monitors_use_core_sender_and_messages():
    """
    Verifies that monitor modules import and use core.messages / core.sender.
    """
    monitor_dir = os.path.join(BASE_DIR, "modules", "proxmox", "monitor")
    if not os.path.exists(monitor_dir):
        return
        
    monitor_files = get_python_files(monitor_dir)
    for file_path in monitor_files:
        rel_path = os.path.relpath(file_path, BASE_DIR)
        with open(file_path, "r", encoding="utf-8") as f:
            source = f.read()
            
        tree = ast.parse(source, filename=file_path)
        
        # Check that no monitor directly calls bot.send_message bypassing sender/messages
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Attribute) and func.attr == "send_message":
                    # Check if caller is 'bot'
                    if isinstance(func.value, ast.Name) and func.value.id == "bot":
                        # Verify if this file is sender.py or monitor utils wrapping it
                        if not rel_path.endswith("sender.py") and not rel_path.endswith("outbox.py"):
                            pytest.fail(f"{rel_path}:{node.lineno} Direct call to bot.send_message found in monitor. Must use send_alert_to_admins or send_rich_message from core.sender.")


def _is_docstring_node(parent_map, node):
    parent = parent_map.get(node)
    if isinstance(parent, ast.Expr):
        grandparent = parent_map.get(parent)
        if isinstance(grandparent, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and grandparent.body and grandparent.body[0] is parent:
            return True
    return False


def _is_logging_call(parent_map, node):
    cur = node
    while cur in parent_map:
        cur = parent_map[cur]
        if isinstance(cur, ast.Call) and isinstance(cur.func, ast.Attribute):
            if cur.func.attr in ("info", "warning", "error", "debug", "critical", "exception"):
                return True
    return False


def test_no_scattered_ui_strings_or_direct_i18n_in_handlers_and_modules():
    """
    Guarantees all Telegram UI strings live in core.messages without direct _() calls
    or hardcoded Cyrillic strings in handlers/, modules/, and services/.
    """
    import re
    cyrillic_re = re.compile(r"[\u0400-\u04ff]")

    target_files = (
        get_python_files(os.path.join(BASE_DIR, "handlers"))
        + get_python_files(os.path.join(BASE_DIR, "modules"))
        + get_python_files(os.path.join(BASE_DIR, "services"))
    )

    violations = []
    for file_path in target_files:
        rel_path = os.path.relpath(file_path, BASE_DIR).replace("\\", "/")
        if rel_path.endswith("modules/deck_api/broadcaster.py"):
            # Contains severity classifier keywords for incoming notifications, not message templates
            continue

        with open(file_path, "r", encoding="utf-8") as f:
            source = f.read()
        tree = ast.parse(source, filename=file_path)
        parent_map = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}

        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_":
                violations.append(f"{rel_path}:{node.lineno} Direct _() call bypassing core.messages facade")
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and cyrillic_re.search(node.value):
                if _is_docstring_node(parent_map, node) or _is_logging_call(parent_map, node):
                    continue
                violations.append(f"{rel_path}:{node.lineno} Hardcoded Cyrillic string outside core.messages: {node.value[:60]!r}")

    assert not violations, "Found scattered UI strings or direct _() calls outside core.messages:\n" + "\n".join(violations)

