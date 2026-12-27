import glob
import hashlib
import os
from typing import Any, Dict, List, Optional
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from core.config import settings
from core.messages.ansible import (
    build_ansible_main_rich_message,
    build_ansible_setup_rich_message,
    get_ansible_host_rich_heading_text,
    get_ansible_rich_report_heading_text,
    get_ansible_rich_report_summary_text,
    get_ansible_selected_targets_summary_text,
    get_ansible_text,
)
from core.messages.keyboards import get_button_text
from core.navigation import (
    build_inline_nav_rows,
    build_inline_pagination_row,
    build_rich_breadcrumbs,
    build_rich_nav_row,
    build_rich_pagination_block,
)
from core.rich import (
    HAS_RICH_API,
    HAS_RICH_BUTTONS_API,
    HAS_RICH_DOCUMENT_API,
    InputMediaDocument,
    InputRichBlockButtons,
    InputRichBlockDetails,
    InputRichBlockDocument,
    InputRichBlockParagraph,
    InputRichBlockPreformatted,
    InputRichBlockSectionHeading,
    InputRichBlockTable,
    InputRichMessage,
    RichBlockCaption,
    RichBlockTableCell,
    RichTextBold,
    RichTextButton,
    RichTextCode,
    build_inline_button,
    build_rich_button,
    parse_to_rich_text,
)
from .inventory import generate_ansible_hosts_ini, get_existing_ip_mappings
from .parser import parse_ansible_inventory


_PLAYBOOK_RUN_TOKENS: Dict[str, str] = {}
_MAX_PLAYBOOK_RUN_TOKENS = 128


def encode_ansible_run_cb(filename: str) -> str:
    """Кодирует callback запуска/выбора плейбука с учётом лимита Telegram в 64 байта UTF-8."""
    clean_name = filename[:50]
    direct = f"ansible_run_{clean_name}"
    if len(direct.encode("utf-8")) <= 64:
        return direct
    token = "#" + hashlib.sha256(filename.encode("utf-8")).hexdigest()[:12]
    if len(_PLAYBOOK_RUN_TOKENS) >= _MAX_PLAYBOOK_RUN_TOKENS and token not in _PLAYBOOK_RUN_TOKENS:
        _PLAYBOOK_RUN_TOKENS.pop(next(iter(_PLAYBOOK_RUN_TOKENS)), None)
    _PLAYBOOK_RUN_TOKENS[token] = filename
    return f"ansible_run_{token}"


def resolve_ansible_playbook_file(clean_name: str, files: List[str]) -> Optional[str]:
    """Находит путь к файлу плейбука по прямому префиксу имени или хэш-токену."""
    if clean_name.startswith("#"):
        resolved_name = _PLAYBOOK_RUN_TOKENS.get(clean_name)
        if resolved_name:
            for f in files:
                if os.path.basename(f) == resolved_name:
                    return f
        for f in files:
            fname = os.path.basename(f)
            if fname == "reboot_server.yml" or fname.startswith("_"):
                continue
            token = "#" + hashlib.sha256(fname.encode("utf-8")).hexdigest()[:12]
            if token == clean_name:
                return f
        return None

    return next(
        (
            f
            for f in files
            if os.path.basename(f)[:50] == clean_name and os.path.basename(f) != "reboot_server.yml"
        ),
        None,
    )


def _extract_playbook_meta(file_path: str) -> Dict[str, Any]:
    """Безопасно извлекает метаданные плейбука (name, hosts, число задач) из YAML."""
    play_name = ""
    hosts_expr = ""
    tasks_count = 0
    try:
        with open(file_path, "r", encoding="utf-8") as fh:
            content = fh.read()
        try:
            import yaml

            parsed = yaml.safe_load(content)
        except Exception:
            parsed = None

        if isinstance(parsed, list):
            for play in parsed:
                if not isinstance(play, dict):
                    continue
                if not play_name and play.get("name"):
                    play_name = str(play["name"]).strip()
                if not hosts_expr and play.get("hosts"):
                    raw_hosts = play["hosts"]
                    hosts_expr = ", ".join(str(x) for x in raw_hosts) if isinstance(raw_hosts, list) else str(raw_hosts).strip()
                tasks = play.get("tasks")
                if isinstance(tasks, list):
                    tasks_count += len(tasks)
    except Exception:
        pass
    return {
        "play_name": play_name,
        "hosts_expr": hosts_expr,
        "tasks_count": tasks_count,
    }


def collect_ansible_playbooks(playbooks_dir: Optional[str] = None) -> List[Dict[str, Any]]:
    """Возвращает отсортированный список доступных плейбуков Ansible с метаданными."""
    target_dir = playbooks_dir or settings.get_ansible_playbooks_dir()
    if not target_dir or not os.path.exists(target_dir) or not os.path.isdir(target_dir):
        return []

    files = sorted(
        glob.glob(os.path.join(target_dir, "*.yml")) + glob.glob(os.path.join(target_dir, "*.yaml")),
        key=lambda p: os.path.basename(p).lower(),
    )
    items: List[Dict[str, Any]] = []
    for f in files:
        filename = os.path.basename(f)
        if filename == "reboot_server.yml" or filename.startswith("_"):
            continue
        meta = _extract_playbook_meta(f)
        items.append({
            "filename": filename,
            "clean_name": filename[:50],
            "callback_data": encode_ansible_run_cb(filename),
            **meta,
        })
    return items


def get_ansible_main_keyboard() -> InlineKeyboardMarkup:
    buttons = []
    for pb in collect_ansible_playbooks():
        buttons.append([
            build_inline_button(
                f"▶️ {pb['filename']}",
                callback_data=pb["callback_data"],
                emoji_key="play",
                style="primary",
            )
        ])

    buttons.append([build_inline_button(get_ansible_text("btn_setup_env"), callback_data="ansible_setup_env")])
    buttons.extend(
        build_inline_nav_rows(
            refresh_cb="ansible_main",
            refresh_text=get_ansible_text("btn_refresh_list"),
            menu_text=get_ansible_text("btn_back_to_menu"),
        )
    )
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def get_ansible_setup_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        [build_inline_button(get_ansible_text("btn_setup_host"), callback_data="ansible_setup_host", emoji_key="server", style="primary")],
        [build_inline_button(get_ansible_text("btn_setup_lxc"), callback_data="ansible_setup_lxc", style="primary")],
        [build_inline_button(get_ansible_text("btn_setup_vps"), callback_data="ansible_setup_vps", emoji_key="globe", style="primary")],
        [build_inline_button(get_ansible_text("btn_back"), callback_data="ansible_main")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

HOST_PAGINATION_THRESHOLD = 15
HOST_PAGE_SIZE = 12


def _ansible_toggle_alias(target: str) -> str:
    return "~" + hashlib.sha256(target.encode("utf-8")).hexdigest()[:16]


def encode_ansible_toggle_cb(target: str) -> str:
    """Кодирует callback выбора цели Ansible с учётом лимита Telegram в 64 байта UTF-8."""
    direct = f"ansible_toggle_h:{target}"
    if len(direct.encode("utf-8")) <= 64:
        return direct
    return f"ansible_toggle_h:{_ansible_toggle_alias(target)}"


def resolve_ansible_toggle_target(token: str, inventory: Optional[dict]) -> str:
    """Восстанавливает полное имя хоста/группы из callback-токена (прямого или хэшированного)."""
    if token.startswith("~") and len(token) == 17 and inventory:
        candidates = list((inventory.get("groups") or {}).keys()) + list(inventory.get("hosts") or [])
        for name in candidates:
            if _ansible_toggle_alias(name) == token:
                return name
    return token


def load_ansible_host_inventory(
    refresh_inventory: bool = True,
    playbooks_dir: Optional[str] = None,
) -> tuple[dict, dict[str, str]]:
    """Загружает разобранный инвентарь Ansible и маппинг host -> IP."""
    target_dir = playbooks_dir or settings.get_ansible_playbooks_dir()
    if refresh_inventory and target_dir:
        generate_ansible_hosts_ini(target_dir)

    if target_dir and os.path.exists(target_dir):
        inventory = parse_ansible_inventory(target_dir)
        ip_to_name, _ = get_existing_ip_mappings(target_dir)
        host_to_ip = {name: ip for ip, name in ip_to_name.items()}
        return inventory, host_to_ip

    return {"groups": {}, "hosts": []}, {}


def get_ansible_select_all_targets(inventory: dict) -> list[str]:
    """Возвращает цели для кнопки «Выбрать все» (все хосты, либо группы при пустом списке хостов)."""
    hosts = list(inventory.get("hosts") or [])
    if hosts:
        return hosts
    return sorted((inventory.get("groups") or {}).keys())


def _format_group_members_preview(members: list[str], limit: int = 3) -> str:
    if not members:
        return ""
    preview = ", ".join(members[:limit])
    if len(members) > limit:
        preview += f" +{len(members) - limit}"
    return preview


def _paginate_host_list(
    hosts: list[str],
    page: int,
    *,
    threshold: int = HOST_PAGINATION_THRESHOLD,
    page_size: int = HOST_PAGE_SIZE,
) -> tuple[list[str], int, int]:
    if len(hosts) <= threshold:
        return hosts, 0, 1
    total_pages = max(1, (len(hosts) + page_size - 1) // page_size)
    clamped_page = max(0, min(total_pages - 1, int(page)))
    start = clamped_page * page_size
    return hosts[start:start + page_size], clamped_page, total_pages


def _build_host_action_buttons(
    btn_factory: Any,
    inventory: dict,
    selected_hosts: list[str],
    *,
    use_custom_emoji: Optional[bool] = None,
) -> tuple[list[Any], list[Any]]:
    """Строит общие кнопки быстрого выбора и запуска плейбука для Inline и Rich UI."""
    selected_set = set(selected_hosts)
    select_all_targets = get_ansible_select_all_targets(inventory)
    sel_buttons: list[Any] = []
    if select_all_targets:
        if not set(select_all_targets).issubset(selected_set):
            sel_buttons.append(
                btn_factory(
                    get_ansible_text("btn_select_all", count=len(select_all_targets)),
                    callback_data="ansible_select_all",
                    emoji_key="checkbox",
                    style="primary" if not selected_hosts else None,
                    use_custom_emoji=use_custom_emoji,
                )
            )
        if selected_hosts:
            sel_buttons.append(
                btn_factory(
                    get_ansible_text("btn_clear_selection"),
                    callback_data="ansible_clear_sel",
                    emoji_key="cross",
                    use_custom_emoji=use_custom_emoji,
                )
            )

    num_selected = len(selected_hosts)
    run_selected_btn = btn_factory(
        get_ansible_text("btn_run_selected", count=num_selected),
        callback_data="ansible_run_selected" if num_selected > 0 else None,
        emoji_key="play",
        style="success" if num_selected > 0 else None,
        disabled=(num_selected == 0),
        use_custom_emoji=use_custom_emoji,
    )
    run_all_btn = btn_factory(
        get_ansible_text("btn_run_all"),
        callback_data="ansible_do_all",
        emoji_key="globe",
        style="danger",
        use_custom_emoji=use_custom_emoji,
    )
    return sel_buttons, [run_selected_btn, run_all_btn]


def get_ansible_dynamic_host_keyboard(
    selected_hosts: list = None,
    refresh_inventory: bool = True,
    *,
    page: int = 0,
    inventory: Optional[dict] = None,
    use_custom_emoji: Optional[bool] = None,
) -> InlineKeyboardMarkup:
    """Формирует современную inline-клавиатуру выбора групп и серверов Ansible (Bot API 10.3)."""
    if selected_hosts is None:
        selected_hosts = []
    selected_set = set(selected_hosts)
    buttons: list[list[InlineKeyboardButton]] = []

    if inventory is None:
        inventory, _ = load_ansible_host_inventory(refresh_inventory=refresh_inventory)

    groups = inventory.get("groups") or {}
    hosts = list(inventory.get("hosts") or [])

    for g_name, members in sorted(groups.items()):
        members_str = _format_group_members_preview(members)
        is_selected = g_name in selected_set
        display_text = f"🗄 {g_name} ({members_str})" if members_str else f"🗄 {g_name}"
        buttons.append([
            build_inline_button(
                display_text,
                callback_data=encode_ansible_toggle_cb(g_name),
                emoji_key="checkbox" if is_selected else None,
                style="primary" if is_selected else None,
                use_custom_emoji=use_custom_emoji,
            )
        ])

    page_hosts, cur_page, total_pages = _paginate_host_list(hosts, page)
    short_hosts = [h for h in page_hosts if len(h) <= 18]
    long_hosts = [h for h in page_hosts if len(h) > 18]

    def _make_host_btn(host_name: str) -> InlineKeyboardButton:
        is_selected = host_name in selected_set
        return build_inline_button(
            host_name,
            callback_data=encode_ansible_toggle_cb(host_name),
            emoji_key="checkbox" if is_selected else "server",
            style="primary" if is_selected else None,
            use_custom_emoji=use_custom_emoji,
        )

    for idx in range(0, len(short_hosts), 2):
        buttons.append([_make_host_btn(h) for h in short_hosts[idx:idx + 2]])
    for h in long_hosts:
        buttons.append([_make_host_btn(h)])

    if total_pages > 1:
        buttons.append(
            build_inline_pagination_row(
                cur_page,
                total_pages,
                lambda p: f"ansible_host_page:{p}",
                page_label=f"{cur_page + 1}/{total_pages}",
                prev_label="◀️",
                next_label="▶️",
            )
        )

    sel_buttons, exec_buttons = _build_host_action_buttons(
        build_inline_button,
        inventory,
        selected_hosts,
        use_custom_emoji=use_custom_emoji,
    )
    if sel_buttons:
        buttons.append(sel_buttons)
    for exec_btn in exec_buttons:
        buttons.append([exec_btn])

    buttons.extend(
        build_inline_nav_rows(
            refresh_cb="ansible_refresh_hosts",
            refresh_text=get_ansible_text("btn_refresh_short"),
            back_cb="ansible_main",
            back_text=get_ansible_text("btn_back_short"),
            menu_text=get_button_text("nav_btn_menu_short"),
        )
    )
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _make_rich_host_toggle_button(
    target: str,
    is_selected: bool,
    use_custom_emoji: Optional[bool],
) -> Any:
    cb = encode_ansible_toggle_cb(target)
    if is_selected:
        return build_rich_button(
            get_ansible_text("btn_target_selected"),
            callback_data=cb,
            emoji_key="check",
            style="success",
            use_custom_emoji=use_custom_emoji,
        )
    return build_rich_button(
        get_ansible_text("btn_target_select"),
        callback_data=cb,
        style="link",
        use_custom_emoji=use_custom_emoji,
    )


def _build_rich_groups_table(
    groups: dict,
    selected_set: set[str],
    use_custom_emoji: Optional[bool],
) -> Any:
    rows = [
        [
            RichBlockTableCell(align="left", valign="middle", is_header=True, text=RichTextBold(text=get_ansible_text("col_group"))),
            RichBlockTableCell(align="left", valign="middle", is_header=True, text=RichTextBold(text=get_ansible_text("col_members"))),
            RichBlockTableCell(align="right", valign="middle", is_header=True, text=RichTextBold(text=get_ansible_text("col_select"))),
        ]
    ]
    for g_name, members in sorted(groups.items()):
        is_selected = g_name in selected_set
        name_node = RichTextBold(text=f"🗄 {g_name}") if is_selected else RichTextCode(text=g_name)
        members_text = _format_group_members_preview(members) or "—"
        toggle_btn = _make_rich_host_toggle_button(g_name, is_selected, use_custom_emoji)
        rows.append([
            RichBlockTableCell(align="left", valign="middle", text=[name_node]),
            RichBlockTableCell(align="left", valign="middle", text=members_text),
            RichBlockTableCell(align="right", valign="middle", text=[RichTextButton(button=toggle_btn)]),
        ])
    return InputRichBlockTable(is_bordered=True, is_striped=True, is_compact=True, cells=rows)


def _build_rich_hosts_table(
    page_hosts: list[str],
    selected_set: set[str],
    host_to_ip: dict[str, str],
    use_custom_emoji: Optional[bool],
) -> Any:
    has_ips = any(host_to_ip.get(h) for h in page_hosts)
    header_row = [
        RichBlockTableCell(align="left", valign="middle", is_header=True, text=RichTextBold(text=get_ansible_text("col_server"))),
    ]
    if has_ips:
        header_row.append(
            RichBlockTableCell(align="center", valign="middle", is_header=True, text=RichTextBold(text=get_ansible_text("col_ip")))
        )
    header_row.append(
        RichBlockTableCell(align="right", valign="middle", is_header=True, text=RichTextBold(text=get_ansible_text("col_select")))
    )
    rows = [header_row]

    for h in page_hosts:
        is_selected = h in selected_set
        name_node = RichTextBold(text=f"🖥 {h}") if is_selected else RichTextCode(text=h)
        row = [RichBlockTableCell(align="left", valign="middle", text=[name_node])]
        if has_ips:
            ip_val = host_to_ip.get(h)
            row.append(
                RichBlockTableCell(
                    align="center",
                    valign="middle",
                    text=[RichTextCode(text=ip_val)] if ip_val else "—",
                )
            )
        toggle_btn = _make_rich_host_toggle_button(h, is_selected, use_custom_emoji)
        row.append(RichBlockTableCell(align="right", valign="middle", text=[RichTextButton(button=toggle_btn)]))
        rows.append(row)
    return InputRichBlockTable(is_bordered=True, is_striped=True, is_compact=True, cells=rows)


def build_ansible_host_select_rich_message(
    filename: str,
    selected_hosts: list = None,
    refresh_inventory: bool = False,
    *,
    page: int = 0,
    inventory: Optional[dict] = None,
    host_to_ip: Optional[dict[str, str]] = None,
    use_custom_emoji: Optional[bool] = None,
) -> Any:
    """Формирует Rich-карточку выбора серверов и групп для запуска плейбука Ansible."""
    if not (HAS_RICH_API and HAS_RICH_BUTTONS_API and InputRichMessage is not None):
        return None

    if selected_hosts is None:
        selected_hosts = []
    selected_set = set(selected_hosts)

    if inventory is None or host_to_ip is None:
        loaded_inv, loaded_ips = load_ansible_host_inventory(refresh_inventory=refresh_inventory)
        if inventory is None:
            inventory = loaded_inv
        if host_to_ip is None:
            host_to_ip = loaded_ips

    groups = inventory.get("groups") or {}
    hosts = list(inventory.get("hosts") or [])

    blocks: list[Any] = []
    crumbs = build_rich_breadcrumbs([
        (get_button_text("nav_crumb_menu"), "main_menu"),
        ("🛠 Ansible", "ansible_main"),
        (filename or "playbook", None),
    ])
    if crumbs is not None:
        blocks.append(crumbs)

    blocks.append(
        InputRichBlockSectionHeading(
            text=parse_to_rich_text(get_ansible_host_rich_heading_text(filename)),
            size=2,
        )
    )
    blocks.append(
        InputRichBlockParagraph(
            text=parse_to_rich_text(
                f"{get_ansible_text('ask_host_rich_hint')}\n{get_ansible_selected_targets_summary_text(selected_hosts)}"
            )
        )
    )

    if groups:
        blocks.append(_build_rich_groups_table(groups, selected_set, use_custom_emoji))

    page_hosts, cur_page, total_pages = _paginate_host_list(hosts, page)
    if page_hosts:
        blocks.append(_build_rich_hosts_table(page_hosts, selected_set, host_to_ip, use_custom_emoji))

    if not groups and not hosts:
        blocks.append(InputRichBlockParagraph(text=parse_to_rich_text(get_ansible_text("ask_host_empty_inventory"))))

    if total_pages > 1:
        blocks.append(
            build_rich_pagination_block(
                cur_page,
                total_pages,
                lambda p: f"ansible_host_page:{p}",
                page_label=f"{cur_page + 1}/{total_pages}",
            )
        )

    sel_buttons, exec_buttons = _build_host_action_buttons(
        build_rich_button,
        inventory,
        selected_hosts,
        use_custom_emoji=use_custom_emoji,
    )
    if sel_buttons:
        blocks.append(InputRichBlockButtons(align="center", buttons=sel_buttons))
    blocks.append(InputRichBlockButtons(align="center", buttons=exec_buttons))
    blocks.append(
        build_rich_nav_row(
            refresh_cb="ansible_refresh_hosts",
            refresh_text=get_ansible_text("btn_refresh_short"),
            back_cb="ansible_main",
            back_text=get_ansible_text("btn_back_short"),
            include_menu=True,
            menu_style="primary",
        )
    )
    return InputRichMessage(blocks=blocks)

def get_ansible_reboot_keyboard(
    reboot_hosts: list,
    selected_reboot_hosts: list = None,
    critical_hosts: set | list | None = None,
) -> InlineKeyboardMarkup:
    """Формирует фолбэк inline-клавиатуру выбора серверов для перезагрузки с выделением критических узлов."""
    if selected_reboot_hosts is None:
        selected_reboot_hosts = []
    critical_set = set(critical_hosts or [])
    buttons = []

    for h in reboot_hosts:
        is_selected = h in selected_reboot_hosts
        is_crit = h in critical_set
        status_emoji = "☑️" if is_selected else "⬛"
        key = "btn_reboot_host_critical" if is_crit else "btn_reboot_host"
        style = ("danger" if is_crit else "primary") if is_selected else None
        buttons.append([
            build_inline_button(
                get_ansible_text(key, emoji=status_emoji, host=h),
                callback_data=f"ansible_toggle_reboot:{h}",
                style=style,
            )
        ])

    safe_hosts = [h for h in reboot_hosts if h not in critical_set]
    if reboot_hosts:
        sel_row = []
        if safe_hosts and len(safe_hosts) < len(reboot_hosts):
            if set(safe_hosts).issubset(selected_reboot_hosts) and not (set(selected_reboot_hosts) & critical_set):
                sel_row.append(
                    build_inline_button(
                        get_ansible_text("btn_clear_selection"),
                        callback_data="ansible_reboot_none",
                        emoji_key="cross",
                    )
                )
            else:
                sel_row.append(
                    build_inline_button(
                        get_ansible_text("btn_select_safe", count=len(safe_hosts)),
                        callback_data="ansible_reboot_safe",
                        emoji_key="checkbox",
                        style="primary",
                    )
                )
        if len(selected_reboot_hosts) == len(reboot_hosts):
            if not sel_row:
                sel_row.append(
                    build_inline_button(
                        get_ansible_text("btn_clear_selection"),
                        callback_data="ansible_reboot_none",
                        emoji_key="cross",
                    )
                )
        else:
            sel_row.append(
                build_inline_button(
                    get_ansible_text("btn_select_all", count=len(reboot_hosts)),
                    callback_data="ansible_reboot_all",
                    emoji_key="checkbox",
                )
            )
        if sel_row:
            buttons.append(sel_row)

    num_selected = len(selected_reboot_hosts)
    if num_selected > 0:
        buttons.append([
            build_inline_button(
                get_ansible_text("btn_reboot_selected", count=num_selected),
                callback_data="ansible_reboot_selected",
                style="danger",
            )
        ])
    else:
        buttons.append([
            build_inline_button(
                get_ansible_text("btn_reboot_selected", count=0),
                emoji_key="refresh",
                disabled=True,
            )
        ])

    buttons.append([build_inline_button(get_ansible_text("btn_setup_env"), callback_data="ansible_setup_env")])
    buttons.append([build_inline_button(get_ansible_text("btn_refresh_list"), callback_data="ansible_main")])
    buttons.append([build_inline_button(get_ansible_text("btn_back_to_menu"), callback_data="main_menu")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def build_ansible_reboot_rich_message(
    filename: str,
    target_text: str,
    returncode: int,
    full_log: str,
    reboot_hosts: list[str],
    host_statuses: dict[str, str],
    critical_hosts: set[str] | list[str] | None = None,
    *,
    doc_media: Any = None,
    log_char_count: Optional[int] = None,
    use_custom_emoji: Optional[bool] = None,
) -> Any:
    """Формирует единое Rich Message (Вариант 1+) с документом/деталями лога, таблицей ребута и кнопками действий."""
    if not (HAS_RICH_API and HAS_RICH_BUTTONS_API and InputRichMessage is not None):
        return None

    critical_set = set(critical_hosts or [])
    blocks = [
        InputRichBlockSectionHeading(
            text=parse_to_rich_text(get_ansible_rich_report_heading_text(filename)),
            size=2,
        ),
        InputRichBlockParagraph(
            text=parse_to_rich_text(get_ansible_rich_report_summary_text(target_text, returncode)),
        ),
    ]

    if doc_media is not None and HAS_RICH_DOCUMENT_API:
        blocks.append(
            InputRichBlockDocument(
                document=InputMediaDocument(media=doc_media),
                caption=RichBlockCaption(
                    text=get_ansible_text(
                        "doc_log_caption",
                        filename=filename or "output",
                        size=log_char_count if log_char_count is not None else len(full_log or ""),
                    )
                ),
            )
        )
    else:
        snippet = (full_log or "").strip()
        if len(snippet) > 3200:
            snippet = snippet[-3200:]
        blocks.append(
            InputRichBlockDetails(
                summary=get_ansible_text("details_log_summary"),
                is_open=False,
                blocks=[InputRichBlockPreformatted(text=snippet or "...", language="bash")],
            )
        )

    table_rows = [
        [
            RichBlockTableCell(align="left", valign="middle", is_header=True, text=RichTextBold(text=get_ansible_text("col_server"))),
            RichBlockTableCell(align="center", valign="middle", is_header=True, text=RichTextBold(text=get_ansible_text("col_status"))),
            RichBlockTableCell(align="right", valign="middle", is_header=True, text=RichTextBold(text=get_ansible_text("col_action"))),
        ]
    ]

    for idx, host in enumerate(reboot_hosts):
        is_crit = host in critical_set
        st = host_statuses.get(host, "pending")
        server_cell = RichTextBold(text=f"🔴 {host}") if is_crit else RichTextCode(text=host)

        if st == "rebooting":
            status_text = get_ansible_text("reboot_status_rebooting")
            btn = build_rich_button(
                get_ansible_text("btn_table_rebooting"),
                style="link",
                disabled=True,
                use_custom_emoji=use_custom_emoji,
            )
        elif st == "done":
            status_text = get_ansible_text("reboot_status_done")
            btn = build_rich_button(
                get_ansible_text("btn_table_rebooted"),
                emoji_key="check",
                style="link",
                disabled=True,
                use_custom_emoji=use_custom_emoji,
            )
        elif st == "failed":
            status_text = get_ansible_text("reboot_status_failed")
            btn = build_rich_button(
                get_ansible_text("btn_table_retry"),
                callback_data=f"ansible_rb:{idx}",
                emoji_key="refresh",
                style="danger",
                use_custom_emoji=use_custom_emoji,
            )
        else:
            status_text = get_ansible_text("reboot_status_critical_pve") if is_crit else get_ansible_text("reboot_status_pending")
            btn = build_rich_button(
                get_ansible_text("btn_table_reboot_critical") if is_crit else get_ansible_text("btn_table_reboot"),
                callback_data=f"ansible_rb:{idx}",
                emoji_key="warn" if is_crit else "refresh",
                style="danger" if is_crit else "link",
                use_custom_emoji=use_custom_emoji,
            )

        table_rows.append([
            RichBlockTableCell(align="left", valign="middle", text=[server_cell]),
            RichBlockTableCell(align="center", valign="middle", text=status_text),
            RichBlockTableCell(align="right", valign="middle", text=[RichTextButton(button=btn)]),
        ])

    blocks.append(InputRichBlockTable(is_bordered=True, is_striped=True, cells=table_rows))

    crit_in_list = [h for h in reboot_hosts if h in critical_set]
    if crit_in_list:
        blocks.append(
            InputRichBlockParagraph(
                text=[
                    RichTextBold(text=get_ansible_text("critical_node_warning_prefix", hosts=", ".join(crit_in_list))),
                    get_ansible_text("critical_node_warning_body"),
                ]
            )
        )

    pending_hosts = [h for h in reboot_hosts if host_statuses.get(h, "pending") in ("pending", "failed")]
    safe_pending = [h for h in pending_hosts if h not in critical_set]

    action_buttons = []
    if safe_pending and len(safe_pending) < len(pending_hosts):
        action_buttons.append(
            build_rich_button(
                get_ansible_text("btn_reboot_safe_all", count=len(safe_pending)),
                callback_data="ansible_rb_safe",
                emoji_key="refresh",
                style="primary",
                use_custom_emoji=use_custom_emoji,
            )
        )
    if pending_hosts:
        action_buttons.append(
            build_rich_button(
                get_ansible_text("btn_reboot_all", count=len(pending_hosts)),
                callback_data="ansible_rb_all",
                emoji_key="fire",
                style="danger",
                use_custom_emoji=use_custom_emoji,
            )
        )
    else:
        action_buttons.append(
            build_rich_button(
                get_ansible_text("btn_all_rebooted"),
                emoji_key="check",
                style="success",
                disabled=True,
                use_custom_emoji=use_custom_emoji,
            )
        )

    blocks.append(InputRichBlockButtons(align="center", buttons=action_buttons))
    blocks.append(
        InputRichBlockButtons(
            align="left",
            buttons=[
                build_rich_button(
                    get_ansible_text("btn_setup_env"),
                    callback_data="ansible_setup_env",
                    emoji_key="lock",
                    style="link",
                    use_custom_emoji=use_custom_emoji,
                ),
                build_rich_button(
                    get_ansible_text("btn_back_to_menu"),
                    callback_data="main_menu",
                    style="link",
                    use_custom_emoji=use_custom_emoji,
                ),
            ],
        )
    )

    return InputRichMessage(blocks=blocks)

