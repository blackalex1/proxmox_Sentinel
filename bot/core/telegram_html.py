"""Форматирование, санитизация HTML/Markdown для Telegram и ключи дедупликации outbox."""

import re
from typing import Any, Optional


def _format_html_tr(
    row_content: str,
    *,
    two_col_sep: str,
    multi_col_sep: str,
    line_prefix: str = "",
    line_suffix: str = "",
    skip_header_rows: bool = False,
) -> str:
    """Converts a single HTML <tr> inner body into plain-text key/value or joined columns."""
    if skip_header_rows and re.findall(r'<th\b[^>]*>(.*?)</th>', row_content, flags=re.DOTALL):
        return ""
    cols = re.findall(r'<(?:td|th)\b[^>]*>(.*?)</(?:td|th)>', row_content, flags=re.DOTALL)
    if not cols:
        return ""
    cleaned = [re.sub(r'\s+', ' ', c).strip() for c in cols]
    joined = f"{cleaned[0]}{two_col_sep}{cleaned[1]}" if len(cleaned) == 2 else multi_col_sep.join(cleaned)
    return f"{line_prefix}{joined}{line_suffix}"


def clean_mixed_html_to_markdown(text: str) -> str:
    if not text:
        return text
    text = re.sub(r'</?details[^>]*>', '', text)
    text = re.sub(
        r'<summary\b[^>]*>(.*?)</summary>',
        lambda m: f"**{re.sub(r'</?(?:b|strong)[^>]*>', '', m.group(1))}**\n",
        text,
        flags=re.DOTALL | re.IGNORECASE,
    )

    text = re.sub(r'<pre\b[^>]*>\s*<code\b[^>]*>', '```\n', text)
    text = re.sub(r'</code>\s*</pre>', '\n```', text)
    text = re.sub(r'</?code[^>]*>', '`', text)

    text = re.sub(
        r'\s*<tr\b[^>]*>(.*?)</tr>\s*',
        lambda m: _format_html_tr(m.group(1), two_col_sep=" | ", multi_col_sep=" | ", line_suffix="\n"),
        text,
        flags=re.DOTALL,
    )
    text = re.sub(r'</?table[^>]*>', '', text)

    text = re.sub(r'</?(?:b|strong)[^>]*>', '**', text)
    text = re.sub(r'</?(?:i|em)[^>]*>', '*', text)
    text = re.sub(r'<[^>]+>', '', text)
    text = re.sub(r'\*{4,}', '**', text)
    text = re.sub(r'^#+\s+(.*?)$', r'**\1**', text, flags=re.MULTILINE)
    text = re.sub(r'^---\s*$', '⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯', text, flags=re.MULTILINE)
    return text


def clean_html_for_telegram(text: str) -> str:
    if not text:
        return text

    code_blocks = []

    def mask_code(match):
        code_blocks.append(match.group(0))
        return f"__CODE_BLOCK_MASK_{len(code_blocks)-1}__"

    text = re.sub(r'<pre\b[^>]*>.*?</pre>', mask_code, text, flags=re.DOTALL)
    text = re.sub(r'<code\b[^>]*>.*?</code>', mask_code, text, flags=re.DOTALL)
    text = re.sub(r'```[\s\S]*?```', mask_code, text)
    text = re.sub(r'`[^`\n]+`', mask_code, text)

    text = re.sub(r'^#+\s+(.*?)$', r'<b>\1</b>\n', text, flags=re.MULTILINE)
    text = re.sub(r'</?h[1-6][^>]*>', lambda m: '<b>' if m.group(0).startswith('<h') else '</b>\n', text)
    text = re.sub(r'<hr\s*/?>', '\n⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯\n', text)
    text = re.sub(r'^---\s*$', '⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯', text, flags=re.MULTILINE)

    def process_details_html(match):
        summary = match.group(1).strip()
        body = match.group(2).strip()
        summary_clean = re.sub(r'</?(?:b|strong)[^>]*>', '', summary)
        return f"\n<blockquote expandable><b>{summary_clean}</b>\n{body}</blockquote>\n"

    text = re.sub(
        r'<details\b[^>]*>\s*<summary\b[^>]*>(.*?)</summary>(.*?)</details>',
        process_details_html,
        text,
        flags=re.DOTALL | re.IGNORECASE,
    )
    text = re.sub(r'\s*</?details[^>]*>\s*', '\n', text)
    text = re.sub(r'[ \t]*<summary[^>]*>', '<b>', text)
    text = re.sub(r'</summary>\s*', '</b>\n', text)

    text = re.sub(r'<tg-thinking\b[^>]*>(.*?)</tg-thinking>', r'⏳ <i>\1</i>', text, flags=re.DOTALL | re.IGNORECASE)

    text = re.sub(
        r'<tr\b[^>]*>(.*?)</tr>',
        lambda m: _format_html_tr(
            m.group(1),
            two_col_sep=": ",
            multi_col_sep=" - ",
            line_prefix="\n",
            skip_header_rows=True,
        ),
        text,
        flags=re.DOTALL,
    )
    text = re.sub(r'</?table[^>]*>', '', text)

    lines = text.split('\n')
    out_lines = []
    for line in lines:
        trimmed = line.strip()
        if trimmed.startswith('|') and trimmed.endswith('|'):
            parts = [p.strip() for p in trimmed.strip('|').split('|')]
            if any(p.startswith(':--') or p.startswith('---') for p in parts):
                continue
            if len(parts) == 2:
                if parts[0] in ("Параметр", "Parameter", "Metric", "Показатель"):
                    continue
                out_lines.append(f"{parts[0]}: {parts[1]}")
            else:
                out_lines.append(" - ".join(parts))
        else:
            out_lines.append(line)
    text = '\n'.join(out_lines)

    text = re.sub(r'\*\*(.*?)\*\*', r'<b>\1</b>', text)
    text = re.sub(r'(?<!\*)\*([^\*\n]+)\*(?!\*)', r'<i>\1</i>', text)

    for idx, block in enumerate(code_blocks):
        if block.startswith('```') and block.endswith('```'):
            inner = block.strip('`').strip('\n')
            block = f"<pre><code>{inner}</code></pre>"
        elif block.startswith('`') and block.endswith('`'):
            inner = block.strip('`')
            block = f"<code>{inner}</code>"
        text = text.replace(f"__CODE_BLOCK_MASK_{idx}__", block)

    def strip_unsupported_tags(match):
        full_tag = match.group(0)
        tag = match.group(1).lower()
        is_closing = tag.startswith('/')
        tag_name = tag[1:] if is_closing else tag
        if tag_name in (
            'a', 'b', 'strong', 'i', 'em', 'u', 'ins',
            's', 'strike', 'del', 'span', 'code', 'pre',
            'blockquote', 'tg-spoiler', 'tg-emoji',
        ):
            return full_tag
        return ''

    text = re.sub(r'<(/?[a-zA-Z0-9_-]+)(?:\s+[^>]*)?>', strip_unsupported_tags, text)
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def extract_outbox_dedup_key(msg: dict[str, Any]) -> Optional[tuple]:
    """Возвращает ключ дедупликации для перезаписываемых сообщений (карточки активности, меню)."""
    if msg.get("is_edit"):
        return ("edit", msg.get("chat_id"), msg.get("message_id"))

    text = msg.get("text", "")
    if not isinstance(text, str):
        return None
    chat_id = msg.get("chat_id")

    if "Proxmox Sentinel • Панель управления" in text or "Proxmox Sentinel • Control Panel" in text:
        return ("menu", chat_id)

    if any(marker in text for marker in ("👤 Пользователь", "Пользователь", "👤 User", "User")):
        m = re.search(r'<code>([a-zA-Z0-9_\-\.]+)</code>', text)
        if m:
            username = m.group(1)
            proto_m = re.search(r'\[(Sing-box|Hysteria 2|Xray|VPN)\]\s*([^<\n]+)', text)
            server_info = proto_m.group(0) if proto_m else ""
            return ("card", chat_id, username, server_info)

    return None
