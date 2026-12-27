# Locale bundle: infra (ru)

translations = {'ansible': {'missing_dir': '🛠 <b>Управление Ansible:</b>\n'
                            '❌ Папка <code>{playbooks_dir}</code> не найдена.\n'
                            'Создайте эту папку во время запуска или проверьте настройки '
                            '<code>ANSIBLE_PLAYBOOKS_DIR</code> в .env',
             'playbooks_menu': '🛠 <b>Управление Ansible:</b>\nВыберите плейбук для запуска:',
             'ask_host': '🛠 Плейбук: <b>{filename}</b>\n'
                         '\n'
                         'На каких хостах (или группах) вы хотите его запустить?\n'
                         '<i>✏️ Выберите цель из списка (прочитано из вашего hosts.ini)\n'
                         'или напишите свой вариант вручную прямо в чат:</i>',
             'setup_loading': '🔍 <b>Настройка окружения Ansible</b>\n'
                              '\n'
                              '⌛ <i>Опрашиваю состояние LXC контейнеров и удаленных серверов, пожалуйста, '
                              'подождите...</i>',
             'setup_menu': '🔑 <b>Настройка окружения Ansible</b>\n'
                           '\n'
                           'Я могу автоматически создать пользователя <code>ansible</code> с беспарольным доступом '
                           '<code>sudo</code> и установить сгенерированный публичный SSH-ключ:\n'
                           '• На самом <b>Хосте Proxmox VE</b>.\n'
                           '• Во все <b>активные LXC контейнеры</b> на хосте Proxmox.\n'
                           '• На все <b>удаленные VPS сервера</b>, добавленные в конфигурацию.\n'
                           '\n'
                           '📋 <b>Текущий статус готовности хостов:</b>\n'
                           '{status_text}<i>🟢 — настроен для работы с Ansible\n'
                           '🔴 — не настроен (или недоступен)</i>\n'
                           '\n'
                           'Выберите область настройки:',
             'setup_host_start': '⏳ Начинаю настройку на хосте Proxmox VE. Это может занять несколько секунд...',
             'setup_lxc_start': '⏳ Начинаю настройку во всех активных LXC контейнерах. Это может занять несколько '
                                'секунд...',
             'setup_vps_start': '⏳ Начинаю настройку на всех удаленных VPS серверах. Пожалуйста, подождите...',
             'setup_success': '✅ Настройка SSH-доступа для Ansible успешно завершена: <b>{target_name}</b>',
             'setup_failed': '❌ Ошибка при настройке {target_name}: <code>{error_msg}</code>',
             'run_start': '⏳ Запускаю <b>{filename}</b> {target_text}...\nОжидайте результата.',
             'run_success': '✅ Плейбук <b>{filename}</b> успешно выполнен!',
             'run_failed': '❌ Ошибка выполнения плейбука <b>{filename}</b>:\n<pre><code>{error_msg}</code></pre>',
             'reboot_start': '⏳ Перезагружаю хосты <b>{host_name}</b> через Ansible...',
             'reboot_success': '✅ Хосты <b>{host_name}</b> успешно отправлены в перезагрузку!',
             'reboot_failed': '❌ Ошибка перезагрузки хостов <b>{host_name}</b>:\n<pre><code>{error_msg}</code></pre>',
             'target_all_hosts': 'на <b>всех хостах</b>',
             'target_host': 'на хосте: <b>{host}</b>',
             'btn_setup_env': '🔑 Настроить окружение',
             'btn_refresh_list': '🔄 Обновить список',
             'btn_back_to_menu': '🔙 В главное меню',
             'btn_setup_host': '🖥 Настроить на самом Хосте Proxmox',
             'btn_setup_lxc': '📦 Настроить во всех активных LXC',
             'btn_setup_vps': '🌐 Настроить на всех удаленных VPS',
             'btn_back': '🔙 Назад',
             'btn_run_selected': '▶️ Запустить на выбранных ({count})',
             'btn_run_all': '🌐 Запустить везде (All)',
             'btn_cancel': '🔙 Отмена',
             'btn_target_select': 'Выбрать',
             'btn_target_selected': 'Выбрано',
             'btn_refresh_short': 'Обновить',
             'btn_back_short': 'Назад',
             'ask_host_selected_none': '🎯 <b>Выбрано:</b> <i>пока ничего</i>',
             'ask_host_selected_list': '🎯 <b>Выбрано ({count}):</b> {targets}',
             'ask_host_rich_hint': 'Отметьте группы или серверы ниже — либо введите имя цели вручную в чат.',
             'ask_host_empty_inventory': '⚠️ Список серверов в <code>hosts.ini</code> пуст. Нажмите «Обновить», настройте окружение или введите имя хоста вручную.',
             'rich_ask_host_heading': '🛠 Плейбук: {filename}',
             'col_group': 'Группа',
             'col_members': 'Узлы',
             'col_ip': 'Адрес',
             'col_select': 'Выбор',
             'toast_targets_refreshed': '🔄 Список серверов обновлён',
             'toast_all_selected': '☑️ Выбраны все цели ({count})',
             'toast_selection_cleared': '❌ Выбор очищен',
             'btn_reboot_host': '{emoji} 🔄 Перезагрузить {host}',
             'btn_reboot_selected': '▶️ Перезагрузить выбранные ({count})',
             'playbook_not_found': 'Файл плейбука не найден!',
             'no_hosts_selected': 'Ни один хост не выбран!',
             'no_reboot_hosts_selected': 'Ни один хост для перезагрузки не выбран!',
             'checking_hosts_status': 'Проверяю статус хостов...',
             'setup_hosts_multi_header': '<b>Хосты Proxmox VE:</b>\n',
             'setup_hosts_single_header': '<b>Хост Proxmox VE:</b>\n',
             'setup_lxc_header': '<b>Контейнеры LXC:</b>\n',
             'setup_lxc_empty': '<b>Контейнеры LXC:</b>\n<i>Нет активных контейнеров</i>\n\n',
             'setup_vps_header': '<b>Удаленные VPS серверы:</b>\n',
             'setup_vps_empty': '<b>Удаленные VPS серверы:</b>\n<i>Нет настроенных VPS серверов</i>\n\n',
             'exec_invalid_param': '❌ <b>Недопустимый параметр запуска Ansible:</b> <code>{err}</code>',
             'exec_invalid_host': '❌ <b>Недопустимое имя хоста:</b> <code>{err}</code>',
             'exec_starting_toast': 'Запускаю...',
             'exec_status_success': '✅ Успешно',
             'exec_status_failed': '❌ Ошибка (Код: {code})',
             'exec_full_log_caption': '📝 Полный лог <b>{filename}</b> {target_text}.\nСтатус: {status}',
             'exec_report_text': '📝 Отчет по <b>{filename}</b> {target_text}\nСтатус: {status}\n'
                                 '<pre><code class=\'language-bash\'>{log}</code></pre>',
             'exec_reboot_required': '\n\n⚠️ <b>Требуется перезагрузка для:</b>\n{hosts}',
             'exec_system_error': '❌ Системная ошибка при инициализации Ansible:\n'
                                  'Убедитесь, что \'ansible-playbook\' установлен.\n'
                                  '<code>{err}</code>',
             'col_server': 'Сервер',
             'col_status': 'Статус',
             'col_action': 'Действие',
             'reboot_status_critical_pve': '🔴 Крит. нода (PVE)',
             'reboot_status_pending': '⚠️ Нужен ребут',
             'reboot_status_rebooting': '⏳ Ребут',
             'reboot_status_done': '✅ В ребуте',
             'reboot_status_failed': '❌ Ошибка',
             'btn_table_reboot': 'Перезагрузить',
             'btn_table_reboot_critical': 'Ребут (опасно)',
             'btn_table_rebooting': 'Перезагружается...',
             'btn_table_rebooted': 'Отправлен',
             'btn_table_retry': 'Повторить',
             'btn_reboot_safe_all': 'Ребут безопасных ({count})',
             'btn_reboot_all': 'Перезагрузить ВСЕ ({count})',
             'btn_all_rebooted': 'Все перезагружены',
             'btn_reboot_host_critical': '{emoji} ⚠️ {host} (Крит. нода PVE)',
             'btn_select_safe': 'Безопасные ({count})',
             'btn_select_all': 'Выбрать все ({count})',
             'btn_clear_selection': 'Снять выбор',
             'critical_node_warning_prefix': '🔴 Критическая нода ({hosts}): ',
             'critical_node_warning_body': 'перезагрузка гипервизора Proxmox временно остановит все запущенные LXC/VM и сам бот.',
             'details_log_summary': '📋 Лог выполнения плейбука (развернуть)',
             'doc_log_caption': '📄 Полный лог {filename} ({size} симв.)',
             'rich_report_heading': '📝 Отчет по {filename}',
             'rich_report_target_line': 'Цель: {target_text} · Статус: {status}',
             'toast_rebooting_host': '⏳ Перезагружаю {host}...',
             'toast_rebooting_critical': '⚠️ Перезагружаю критическую ноду {host}...',
             'toast_rebooting_safe': '⏳ Перезагружаю безопасные хосты ({count})...',
             'toast_rebooting_all': '⚠️ Перезагружаю ВСЕ хосты ({count})...',
             'toast_already_rebooted': 'Хост {host} уже перезагружается или перезагружен',
             'toast_reboot_session_expired': 'Список устарел — перезапустите плейбук для обновления.',
             'toast_no_safe_hosts': 'Нет доступных некритических хостов',
             'toast_no_pending_hosts': 'Все хосты уже перезагружены',
             'crumb_ansible': '🛠 Ansible',
             'crumb_setup': '🔑 Окружение',
             'main_heading': 'Управление Ansible',
             'inventory_row_title': 'Инвентарь (hosts.ini)',
             'inventory_summary_counts': '🖥 {hosts} серв. · 🗄 {groups} групп',
             'inventory_summary_empty': '⚠️ Инвентарь пуст',
             'setup_inline_btn': 'Настроить →',
             'col_playbook': 'Плейбук',
             'col_details': 'Описание / Цель',
             'btn_open_playbook_inline': 'Открыть →',
             'btn_setup_env_clean': 'Настроить окружение',
             'playbooks_empty': '⚠️ В папке <code>{playbooks_dir}</code> не найдено ни одного плейбука (<code>.yml</code>/<code>.yaml</code>).',
             'playbook_tasks_count': '{count} задач',
             'main_footer': 'Ansible • Плейбуков: {playbooks} · Хостов: {hosts} · Групп: {groups}',
             'setup_heading': 'Настройка окружения Ansible',
             'setup_rich_intro': 'Создание пользователя <code>ansible</code> с беспарольным <code>sudo</code> и установка SSH-ключа на целевые узлы:',
             'col_node': 'Узел',
             'col_target_info': 'Тип / Адрес',
             'setup_status_ready': '🟢 Готов',
             'setup_status_missing': '🔴 Не настроен',
             'btn_setup_host_short': 'Настроить Хост PVE',
             'btn_setup_lxc_short': '📦 Настроить LXC',
             'btn_setup_vps_short': 'Настроить VPS',
             'setup_footer': 'Ansible Setup • Готово: {ready}/{total}'},
 'nodes': {'vps_offline_alert': '# ⚠️ [Remote Monitor] Удаленный VPS-сервер отключен!\n'
                                '\n'
                                '<blockquote>SSH-порт сервера перестал отвечать при плановом опросе.</blockquote>\n'
                                '\n'
                                '| Параметр | Значение |\n'
                                '| :--- | :--- |\n'
                                '| **🌐 IP-адрес** | `{ip}` |\n'
                                '| **🔌 Статус** | 🔴 Недоступен (SSH порт закрыт) |\n',
           'vps_online_alert': '# ✅ [Remote Monitor] Связь с VPS восстановлена!\n'
                               '\n'
                               '| Параметр | Значение |\n'
                               '| :--- | :--- |\n'
                               '| **🌐 IP-адрес** | `{ip}` |\n'
                               '| **🔌 Статус** | 🟢 Доступен (Связь восстановлена) |\n',
           'node_offline_alert': '# ⚠️ [Cluster Monitor] Сервер недоступен!\n'
                                 '\n'
                                 '<blockquote>Узел кластера Proxmox перешёл в статус offline.</blockquote>\n'
                                 '\n'
                                 '| Параметр | Значение |\n'
                                 '| :--- | :--- |\n'
                                 '| **🖥 Сервер** | **{node_name}** |\n'
                                 '| **🔌 Статус** | 🔴 {status} |\n',
           'node_online_alert': '# ✅ [Cluster Monitor] Сервер снова в сети!\n'
                                '\n'
                                '| Параметр | Значение |\n'
                                '| :--- | :--- |\n'
                                '| **🖥 Сервер** | **{node_name}** |\n'
                                '| **🔌 Статус** | 🟢 Доступен |\n',
           'status_audit_title': '📊 Аудит статуса систем Proxmox Sentinel',
           'hypervisor_header': '🖥 Hypervisor (Proxmox VE)',
           'pve_not_configured': '⚪ <b>Proxmox VE:</b> Не настроен',
           'pve_error': '🔴 <b>Proxmox VE:</b> Ошибка: <code>{error}</code>',
           'pve_nodes_not_found': '🔴 <b>Proxmox VE:</b> Ноды не найдены',
           'pve_online_detail': '🟢 online (CPU: {cpu:.1f}% | RAM: {mem:.1f}/{maxmem:.1f} GB)',
           'pve_offline_detail': '🔴 offline',
           'security_services_header': '🛡 Фоновые службы безопасности',
           'service_active': '🟢 Активен',
           'service_stopped': '🔴 Остановлен',
           'ips_enabled': '🟢 Защита включена',
           'ips_disabled': '🔴 Защита выключена',
           'remote_vps_disabled_env': '⚪ Выключен в .env',
           'panels_header': '🛡️ Панели Sentinel Panel',
           'panels_not_found': '⚪ <i>Подключенные панели не найдены</i>',
           'panel_online_detail': '🟢 online (Клиенты: {online}/{total} | CPU: {cpu:.1f}%)',
           'panel_online_simple': '🟢 online',
           'panel_offline_detail': '🔴 offline ({error})'},
 'proxmox': {'title': '👨‍💻 <b>Панель управления Proxmox:</b>\nВыберите сервер из списка ниже:',
             'error_connect': '❌ Ошибка подключения: {err_msg}',
             'error': 'Ошибка: {err_msg}',
             'vms_title': '<b>Виртуальные машины на сервере {node_name}:</b>',
             'host_label': '💻 [Хост] Proxmox VE',
             'back_to_nodes': '🔙 Назад к серверам',
             'crumb_proxmox': '🖥 Proxmox VE',
             'crumb_host': '💻 Хост',
             'nodes_heading': 'Панель управления Proxmox VE',
             'nodes_col_server': 'Сервер',
             'nodes_col_status': 'Состояние',
             'nodes_col_action': 'Действие',
             'node_status_online': '🟢 В сети',
             'node_status_offline': '🔴 Не в сети',
             'nodes_empty': '⚠️ Серверы Proxmox VE не найдены или не отвечают. Нажмите «Обновить», чтобы повторить опрос.',
             'nodes_footer': 'Proxmox VE • Серверов: {total} · В сети: {online}',
             'nodes_refreshed_toast': '🔄 Список серверов обновлён',
             'open_inline_btn': 'Открыть →',
             'host_row_title': 'Хост Proxmox VE',
             'host_manage_inline': 'Управление →',
             'host_summary_counts': '{running}/{total} в сети · 📦 {lxc} · 🖥 {qemu}',
             'host_summary_empty': '🟢 Гипервизор',
             'vms_tab_all': 'Все ({count})',
             'vms_tab_run': '🟢 В сети ({count})',
             'vms_tab_lxc': '📦 LXC ({count})',
             'vms_tab_qemu': '🖥 VM ({count})',
             'vms_col_unit': 'ВМ / Контейнер',
             'vms_col_status': 'Статус / Ресурсы',
             'vms_col_action': 'Действие',
             'vm_status_running': '🟢 Включена',
             'vm_status_stopped': '🔴 Выключена',
             'vms_empty': 'На этом сервере пока нет виртуальных машин и контейнеров.',
             'vms_filter_empty': 'Нет виртуальных машин или контейнеров для выбранного фильтра.',
             'vms_footer': 'Proxmox VE • {node_name} · В сети: {running}/{total} · 📦 {lxc} LXC · 🖥 {qemu} VM',
             'vms_refreshed_toast': '🔄 Список ВМ обновлён',
             'vms_session_expired_toast': 'Список устарел — откройте сервер заново',
             'back_to_nodes_short': '◀️ К серверам',
             'back_to_vms_short': '◀️ К списку ВМ',
             'rich_status_online_badge': 'Online',
             'rich_status_stopped_badge': 'Stopped',
             'cores_unit': 'ядер',
             'host_details_summary': 'Детали процессора и ядра',
             'cpu_model_label': 'Процессор',
             'kernel_label': 'Ядро',
             'loadavg_label': 'Load Avg',
             'disk_label': 'Диск',
             'net_label': 'Сеть I/O',
             'status_footer': 'Proxmox VE • Метрики обновляются in-place без переотправки',
             'uptime_days_format': '{days}д {hours}ч {minutes}м',
             'host_logs_btn': '🔒 Логи входа Хоста',
             'host_traffic_btn': '🌐 Трафик Хоста',
             'wl_ips_btn': '⚙️ Белый список IPS',
             'refresh_status_btn': '🔄 Обновить статус',
             'back_to_vms_btn': '🔙 Назад к списку ВМ',
             'shutdown_btn': '🔌 Мягко выключить',
             'stop_btn': '🛑 Убить (Stop)',
             'reboot_btn': '🔄 Перезагрузить',
             'reboot_host_btn': '🔄 Перезагрузить Хост',
             'start_btn': '▶️ Запустить',
             'auth_logs_btn': '🔒 Логи входа',
             'ports_traffic_btn': '🌐 Трафик портов',
             'clone_btn': '👯 Клонировать',
             'ram_warn_btn_on': '🔔 RAM-варны: Вкл',
             'ram_warn_btn_off': '🔕 RAM-варны: Выкл',
             'ram_warn_status_label': 'Уведомления RAM',
             'ram_warn_status_muted': '🔕 Отключены',
             'refresh_log_btn': '🔄 Обновить лог',
             'back_to_vm_btn': '🔙 Назад к ВМ',
             'refresh_traffic_btn': '🔄 Обновить активность',
             'back_to_panel_btn': '🔙 Назад к панели',
             'confirm_host_reboot_title': '<b>⚠️ ВНИМАНИЕ! Перезагрузка хоста {node_name}</b>\n'
                                          '\n'
                                          '<blockquote>Вы действительно хотите перезагрузить гипервизор <b>{node_name}</b>?\n'
                                          'Это приведёт к остановке всех запущенных на нём виртуальных машин и контейнеров!</blockquote>',
             'confirm_host_reboot_yes': '⚠️ Да, перезагрузить хост!',
             'confirm_host_reboot_cancel': '❌ Отмена',
             'host_reboot_initiated': '⏳ Запрос на перезагрузку хоста {node_name} отправлен!',
             'status_host_title': '💻 <b>Хост Proxmox VE ({node_name})</b>\n\n',
             'status_vm_title': '🖥 <b>ВМ {vmid} ({name})</b>\n\n',
             'status_label': 'Статус',
             'status_online_vm': '🟢 Включена',
             'status_online_host': '🟢 Включен',
             'status_offline_vm': '🔴 Выключена',
             'version_label': 'Версия PVE',
             'cpu_cores_label': 'Ядер CPU',
             'cpu_load_label': 'Нагрузка CPU',
             'ram_usage_label': 'Потребление RAM',
             'uptime_label': 'Uptime',
             'type_label': 'Тип',
             'host_data_actual': 'Данные хоста актуальны',
             'vm_data_actual': 'Данные ВМ актуальны',
             'error_vm_load': 'Ошибка загрузки ВМ: {err_msg}',
             'exec_cmd': '⏳ Выполняю команду {action}...',
             'error_cmd': '❌ Ошибка команды:\n{err_msg}',
             'uptime_format': '{hours}ч {minutes}м {seconds}с',
             'clone_title': '📝 <b>Клонирование {vm_type} {vmid} ({node_name})</b>\n'
                            '\n'
                            'Введите <b>ID</b> для новой машины (например, 105):',
             'clone_id_nan': '❌ ID должен быть числом! Попробуйте еще раз:',
             'clone_name_prompt': 'Введите <b>имя</b> для новой машины (например, my-new-server):',
             'clone_starting': '⏳ Начинаю клонирование...',
             'clone_success': '✅ Клонирование успешно запущено!\nНовая машина ID: {new_id}, Имя: {new_name}',
             'clone_error': '❌ Ошибка клонирования: {error}',
             'host_label_default': 'Хост Proxmox VE',
             'auth_logs_host_title': '🔒 <b>Логи авторизации Хоста {node_name}:</b>\n\n',
             'auth_logs_lxc_title': '🔒 <b>Логи авторизации LXC {vmid} ({name}):</b>\n\n',
             'auth_logs_vps_title': '🔒 <b>Логи авторизации VPS ({server_ip}):</b>\n\n',
             'logs_empty': '<i>История пуста или бот был недавно перезапущен. Логи появятся при новых попытках '
                           'входа.</i>',
             'logs_truncated': '\n\n<i>... [Часть логов обрезана из-за лимитов Telegram] ...</i>',
             'log_actual': 'Лог актуален',
             'log_error': 'Ошибка получения логов: {err_msg}',
             'log_vps_error': 'Ошибка получения логов VPS: {err_msg}',
             'traffic_host_title': '🌐 <b>Сетевая активность Хоста {node_name}:</b>\n',
             'traffic_lxc_title': '🌐 <b>Сетевая активность LXC {vmid} ({name}):</b>\n',
             'traffic_subtitle': '<i>(Последние соединения и уровень их безопасности)</i>\n\n',
             'traffic_empty': '<i>Соединений не зафиксировано. Сетевая активность появится при прохождении нового '
                              'трафика.</i>',
             'traffic_direction_in_label': 'Входящее соединение',
             'traffic_direction_out_label': 'Исходящее соединение',
             'traffic_truncated': '\n\n<i>... [Часть активности обрезана из-за лимитов Telegram] ...</i>',
             'traffic_actual': 'Активность актуальна',
             'traffic_error': 'Ошибка получения сетевой активности: {err_msg}'},
 'resources': {'vps_cpu_alert': '# ⚠️ [VPS Monitor] Высокая нагрузка CPU (>5 мин)!\n'
                                '\n'
                                '<blockquote>Нагрузка процессора превышает порог {threshold}%. Проверьте активные процессы.</blockquote>\n'
                                '\n'
                                '| Параметр | Значение |\n'
                                '| :--- | :--- |\n'
                                '| **🌐 VPS IP** | `{ip}` |\n'
                                '| **🔴 CPU load** | **{cpu:.1f}%** (Порог: {threshold}%) |\n'
                                '\n'
                                '*Sentinel Resource Monitor*',
               'vps_ram_alert': '# ⚠️ [VPS Monitor] Высокое потребление RAM (>5 мин)!\n'
                                '\n'
                                '<blockquote>Использование памяти превышает порог {threshold}%.</blockquote>\n'
                                '\n'
                                '| Параметр | Значение |\n'
                                '| :--- | :--- |\n'
                                '| **🌐 VPS IP** | `{ip}` |\n'
                                '| **🔴 ОЗУ load** | **{ram_pct:.1f}%** (Порог: {threshold}%) |\n'
                                '\n'
                                '*Sentinel Resource Monitor*',
               'vps_disk_alert': '# ⚠️ [VPS Monitor] Переполнение Диска VPS!\n'
                                 '\n'
                                 '<blockquote>Свободное место на корневом разделе ниже порога. Очистите логи/кэш.</blockquote>\n'
                                 '\n'
                                 '| Параметр | Значение |\n'
                                 '| :--- | :--- |\n'
                                 '| **🌐 VPS IP** | `{ip}` |\n'
                                 '| **🔴 Диск usage** | **{disk_pct:.1f}%** (Порог: {threshold}%) |\n'
                                 '\n'
                                 '*Sentinel Resource Monitor*',
               'lxc_state_alert': '# {emoji} Изменение статуса LXC {vmid} ({name})\n'
                                  '\n'
                                  '| Параметр | Значение |\n'
                                  '| :--- | :--- |\n'
                                  '| **📦 ID** | `{vmid}` |\n'
                                  '| **🏷 Имя** | `{name}` |\n'
                                  '| **⚡️ Сервер** | `{node_name}` |\n'
                                  '| **ℹ️ Статус** | **{status_text}** |\n',
               'lxc_cpu_alert': '# ⚠️ [LXC Monitor] Высокая нагрузка CPU (>5 мин)!\n'
                                '\n'
                                '<blockquote>Нагрузка CPU в контейнере превышает порог {threshold}%.</blockquote>\n'
                                '\n'
                                '| Параметр | Значение |\n'
                                '| :--- | :--- |\n'
                                '| **📦 LXC Container** | {vmid} (`{name}`) |\n'
                                '| **🔴 CPU load** | **{cpu:.1f}%** (Порог: {threshold}%) |\n'
                                '\n'
                                '*Sentinel Resource Monitor*',
               'lxc_ram_alert': '# ⚠️ [LXC Monitor] Высокое потребление RAM (>5 мин)!\n'
                                '\n'
                                '<blockquote>Потребление памяти в контейнере превышает порог {threshold}%.</blockquote>\n'
                                '\n'
                                '| Параметр | Значение |\n'
                                '| :--- | :--- |\n'
                                '| **📦 LXC Container** | {vmid} (`{name}`) |\n'
                                '| **🔴 ОЗУ usage** | **{mem_pct:.1f}%** ({mem:.1f} / {maxmem:.1f} GB) (Порог: '
                                '{threshold}%) |\n'
                                '\n'
                                '*Sentinel Resource Monitor*',
               'lxc_disk_alert': '# ⚠️ [LXC Monitor] Переполнение Диска LXC!\n'
                                 '\n'
                                 '<blockquote>Диск контейнера заполнен выше порога {threshold}%.</blockquote>\n'
                                 '\n'
                                 '| Параметр | Значение |\n'
                                 '| :--- | :--- |\n'
                                 '| **📦 LXC Container** | {vmid} (`{name}`) |\n'
                                 '| **🔴 Диск usage** | **{disk_pct:.1f}%** ({disk:.1f} / {maxdisk:.1f} GB) (Порог: '
                                 '{threshold}%) |\n'
                                 '\n'
                                 '*Sentinel Resource Monitor*',
               'vm_state_alert': '# {emoji} Изменение статуса VM {vmid} ({name})\n'
                                 '\n'
                                 '| Параметр | Значение |\n'
                                 '| :--- | :--- |\n'
                                 '| **🖥️ VM ID** | `{vmid}` |\n'
                                 '| **🏷 Имя** | `{name}` |\n'
                                 '| **⚡️ Сервер** | `{node_name}` |\n'
                                 '| **ℹ️ Статус** | **{status_text}** |\n',
               'vm_cpu_alert': '# ⚠️ [VM Monitor] Высокая нагрузка CPU (>5 мин)!\n'
                               '\n'
                               '<blockquote>Нагрузка CPU в виртуальной машине превышает порог {threshold}%.</blockquote>\n'
                               '\n'
                               '| Параметр | Значение |\n'
                               '| :--- | :--- |\n'
                               '| **🖥️ QEMU VM** | {vmid} (`{name}`) |\n'
                               '| **🔴 CPU load** | **{cpu:.1f}%** (Порог: {threshold}%) |\n'
                               '\n'
                               '*Sentinel Resource Monitor*',
               'vm_ram_alert': '# ⚠️ [VM Monitor] Высокое потребление RAM (>5 мин)!\n'
                               '\n'
                               '<blockquote>Потребление памяти в виртуальной машине превышает порог {threshold}%.</blockquote>\n'
                               '\n'
                               '| Параметр | Значение |\n'
                               '| :--- | :--- |\n'
                               '| **🖥️ QEMU VM** | {vmid} (`{name}`) |\n'
                               '| **🔴 ОЗУ usage** | **{mem_pct:.1f}%** ({mem:.1f} / {maxmem:.1f} GB) (Порог: '
                               '{threshold}%) |\n'
                               '\n'
                               '*Sentinel Resource Monitor*',
               'vm_disk_alert': '# ⚠️ [VM Monitor] Переполнение Диска VM!\n'
                                '\n'
                                '<blockquote>Диск виртуальной машины заполнен выше порога {threshold}%.</blockquote>\n'
                                '\n'
                                '| Параметр | Значение |\n'
                                '| :--- | :--- |\n'
                                '| **🖥️ QEMU VM** | {vmid} (`{name}`) |\n'
                                '| **🔴 Диск usage** | **{disk_pct:.1f}%** ({disk:.1f} / {maxdisk:.1f} GB) (Порог: '
                                '{threshold}%) |\n'
                                '\n'
                                '*Sentinel Resource Monitor*',
               'lxc_status_running': 'ЗАПУЩЕН',
               'lxc_status_stopped': 'ОСТАНОВЛЕН',
               'host_display_prefix': 'Хост {name}',
               'btn_open_proxmox': '🖥️ Открыть Proxmox VE',
               'btn_open_status': '📊 Статус систем',
               'btn_mute_ram_warn': '🔕 Отключить RAM-варн ({unit_tag} {vmid})',
               'btn_unmute_ram_warn': '🔔 Включить RAM-варн ({unit_tag} {vmid})',
               'ram_warn_muted_alert': '🔕 RAM-уведомления для {target_label} отключены.\n\nВключить их обратно можно кнопкой под этим сообщением или в карточке Proxmox VE.',
               'ram_warn_unmuted_alert': '🔔 RAM-уведомления для {target_label} снова включены.',
               'ram_warn_muted_toast': '🔕 RAM-уведомления отключены',
               'ram_warn_unmuted_toast': '🔔 RAM-уведомления включены',
               'ram_warn_invalid_cb': '❌ Некорректный идентификатор контейнера/ВМ.',
               'ram_warn_save_error': '❌ Не удалось сохранить настройку RAM-уведомлений.'}}
