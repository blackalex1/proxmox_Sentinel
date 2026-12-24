import os
import glob
from typing import Any, Optional
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from core.config import settings
from core.navigation import build_inline_nav_rows
from core.messages.ansible import (
    get_ansible_rich_report_heading_text,
    get_ansible_rich_report_summary_text,
    get_ansible_text,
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
from .inventory import generate_ansible_hosts_ini
from .parser import parse_ansible_inventory


def get_ansible_main_keyboard() -> InlineKeyboardMarkup:
    buttons = []
    playbooks_dir = settings.get_ansible_playbooks_dir()

    if os.path.exists(playbooks_dir) and os.path.isdir(playbooks_dir):
        files = glob.glob(os.path.join(playbooks_dir, "*.yml")) + glob.glob(os.path.join(playbooks_dir, "*.yaml"))
        for f in files:
            filename = os.path.basename(f)
            if filename == "reboot_server.yml" or filename.startswith("_"):
                continue
            clean_name = filename[:50]
            buttons.append([build_inline_button(f"▶️ {filename}", callback_data=f"ansible_run_{clean_name}", emoji_key="play", style="primary")])
    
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

def get_ansible_dynamic_host_keyboard(selected_hosts: list = None, refresh_inventory: bool = True) -> InlineKeyboardMarkup:
    if selected_hosts is None:
        selected_hosts = []
    buttons = []
    playbooks_dir = settings.get_ansible_playbooks_dir()

    # Автоматически наполняем/обновляем hosts.ini на основе запущенных LXC и внешних VPS
    if refresh_inventory:
        generate_ansible_hosts_ini(playbooks_dir)

    if os.path.exists(playbooks_dir):
        inventory = parse_ansible_inventory(playbooks_dir)
        
        # Сначала выводим группы
        for g_name, members in sorted(inventory["groups"].items()):
            members_str = ", ".join(members[:3]) # Показываем первые 3 хоста
            if len(members) > 3:
                members_str += "..."
            
            is_selected = g_name in selected_hosts
            status_emoji = "☑️" if is_selected else "⬛"
            display_text = f"{status_emoji} 🗄 {g_name} ({members_str})" if members else f"{status_emoji} 🗄 {g_name}"
            clean_g = g_name[:40]
            buttons.append([build_inline_button(display_text, callback_data=f"ansible_toggle_h:{clean_g}", style="primary" if is_selected else None)])
            
        # Затем выводим отдельные хосты
        for h in inventory["hosts"]:
            is_selected = h in selected_hosts
            status_emoji = "☑️" if is_selected else "⬛"
            clean_h = h[:40]
            buttons.append([build_inline_button(f"{status_emoji} 🖥 {h}", callback_data=f"ansible_toggle_h:{clean_h}", style="primary" if is_selected else None)])
            
    # Кнопка запуска на выбранных хостах
    num_selected = len(selected_hosts)
    if num_selected > 0:
        buttons.append([build_inline_button(get_ansible_text("btn_run_selected", count=num_selected), callback_data="ansible_run_selected", emoji_key="play", style="success")])

    buttons.append([build_inline_button(get_ansible_text("btn_run_all"), callback_data="ansible_do_all", style="danger")])
    buttons.append([build_inline_button(get_ansible_text("btn_cancel"), callback_data="ansible_main")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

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

