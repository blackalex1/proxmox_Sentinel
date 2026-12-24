# Locale bundle: security (ru)

translations = {'auth': {'vps_ssh_login_alert': '# 🖥️ VPS SSH Security: {ip}\n'
                                 '---\n'
                                 '\n'
                                 '### 🟢 Успешный вход по SSH!\n'
                                 '\n'
                                 '| Параметр | Значение |\n'
                                 '| :--- | :--- |\n'
                                 '| **👤 Пользователь** | `{username}` |\n'
                                 '| **🌐 IP-адрес** | `{client_ip}` |\n'
                                 '{geo_row}| **🔑 Метод** | `{auth_method}`{key_info} |\n'
                                 '\n'
                                 '{security_aside}\n'
                                 '<details>\n'
                                 '  <summary>🔍 <b>Показать лог входа</b></summary>\n'
                                 '  <pre><code>{raw_line}</code></pre>\n'
                                 '</details>',
          'pve_web_login_alert': '# 🖥 Web GUI Access\n'
                                 '---\n'
                                 '\n'
                                 '### 🟢 Успешный вход в Proxmox Web GUI!\n'
                                 '\n'
                                 '| Параметр | Значение |\n'
                                 '| :--- | :--- |\n'
                                 '| **📦 Назначение** | {target_str} |\n'
                                 '| **👤 Пользователь** | `{user}` |\n'
                                 '| **🌐 IP-адрес** | `WEB_GUI` |\n'
                                 '\n'
                                 '<details>\n'
                                 '  <summary>🔍 <b>Показать лог входа</b></summary>\n'
                                 '  <pre><code>{line}</code></pre>\n'
                                 '</details>',
          'pve_web_fail_alert': '# 🖥 Web GUI Alert\n'
                                '---\n'
                                '\n'
                                '### ❌ ОШИБКА АВТОРИЗАЦИИ в Proxmox Web GUI!\n'
                                '\n'
                                '| Параметр | Значение |\n'
                                '| :--- | :--- |\n'
                                '| **📦 Назначение** | {target_str} |\n'
                                '| **👤 Попытка входа под** | `{user}` |\n'
                                '| **🌐 IP-адрес** | `{ip}` |\n'
                                '{geo_row}| **📝 Причина** | `{reason}` |\n'
                                '\n'
                                '<details>\n'
                                '  <summary>🔍 <b>Показать лог ошибки</b></summary>\n'
                                '  <pre><code>{line}</code></pre>\n'
                                '</details>',
          'ssh_login_alert': '# {emoji_str} SSH Access Report\n'
                             '---\n'
                             '\n'
                             '### 🟢 {title_str}\n'
                             '\n'
                             '| Параметр | Значение |\n'
                             '| :--- | :--- |\n'
                             '| **📦 Назначение** | {target_str} |\n'
                             '| **👤 Пользователь** | `{user}` |\n'
                             '| **🌐 IP-адрес** | `{ip}` |\n'
                             '{geo_row}| **🔑 Метод** | `{method}` |\n'
                             '{key_row}\n'
                             '<details>\n'
                             '  <summary>🔍 <b>Показать лог входа</b></summary>\n'
                             '  <pre><code>{line}</code></pre>\n'
                             '</details>',
          'ssh_fail_alert': '# {emoji_str} SSH Auth Alert\n'
                            '---\n'
                            '\n'
                            '### ❌ {title_str}\n'
                            '\n'
                            '| Параметр | Значение |\n'
                            '| :--- | :--- |\n'
                            '| **📦 Назначение** | {target_str} |\n'
                            '| **👤 Попытка входа под** | `{user}` |\n'
                            '| **🌐 IP-адрес** | `{ip}` |\n'
                            '{geo_row}| **🔑 Способ** | `{method_ru}` |\n'
                            '\n'
                            '<details>\n'
                            '  <summary>🔍 <b>Показать лог ошибки</b></summary>\n'
                            '  <pre><code>{line}</code></pre>\n'
                            '</details>',
          'sudo_title_host': 'Выполнение SUDO-команды на Хосте!',
          'sudo_title_lxc': 'Выполнение SUDO-команды в LXC!',
          'sudo_title_vps': 'Выполнение SUDO-команды на VPS!',
          'sudo_title_denied_host': 'Отклонённая SUDO-попытка на Хосте ({reason})!',
          'sudo_title_denied_lxc': 'Отклонённая SUDO-попытка в LXC ({reason})!',
          'sudo_title_denied_vps': 'Отклонённая SUDO-попытка на VPS ({reason})!',
          'sudo_alert': '# {emoji_str} Privileged Execution\n'
                        '---\n'
                        '\n'
                        '### 💻 {title_str}\n'
                        '\n'
                        '| Параметр | Значение |\n'
                        '| :--- | :--- |\n'
                        '| **📦 Назначение** | {target_str} |\n'
                        '| **👤 Пользователь** | `{user}` (от имени `{run_as}`) |\n'
                        '| **💻 Команда** | `{command}` |\n'
                        '\n'
                        '<details>\n'
                        '  <summary>🔍 <b>Показать лог выполнения</b></summary>\n'
                        '  <pre><code>{line}</code></pre>\n'
                        '</details>',
          'ssh_close_alert': '# 🚪 SSH Session Close\n'
                             '---\n'
                             '\n'
                             '### 🚪 SSH сессия завершена\n'
                             '\n'
                             '| Параметр | Значение |\n'
                             '| :--- | :--- |\n'
                             '| **📦 Назначение** | {target_str} |\n'
                             '| **👤 Пользователь** | `{user}` |\n'
                             '{ip_row}\n'
                             '<details>\n'
                             '  <summary>🔍 <b>Показать лог завершения</b></summary>\n'
                             '  <pre><code>{line}</code></pre>\n'
                             '</details>',
          'geo_label': '**🗺️ Гео**',
          'isp_label': '**🏢 Провайдер**',
          'vps_ssh_key_info': ' (Ключ: `{key_val}`)',
          'ssh_key_row': '| **🔑 Использован ключ** | `{fingerprint}` |\n',
          'ssh_ip_row': '| **🌐 IP-адрес** | `{ip}` |\n',
          'host_word': 'Хост',
          'host_pve_default': 'Хост Proxmox VE',
          'hist_pve_web_login': 'Вход в Proxmox VE Web GUI',
          'hist_pve_web_fail': 'Ошибка Web GUI: {reason}',
          'hist_ssh_login_port': 'Вход через {auth_method} (порт {port})',
          'hist_ssh_login_key': 'Вход через {auth_method} (ключ: {key_name})',
          'hist_ssh_login_method': 'Вход через {auth_method}',
          'hist_ssh_fail_port': '{method} (порт {port})',
          'hist_ssh_close_port': 'SSH соединение закрыто (порт {port})',
          'hist_ssh_close_user': 'SSH сессия закрыта для {user}',
          'hist_ssh_bad_creds': 'Неверный пароль или SSH-ключ',
          'ssh_login_title_host': 'Успешная SSH авторизация на Хосте!',
          'ssh_login_title_lxc': 'Успешная SSH авторизация в LXC!',
          'ssh_fail_title_host': 'ОШИБКА SSH АВТОРИЗАЦИИ на Хосте!',
          'ssh_fail_title_lxc': 'ОШИБКА АВТОРИЗАЦИИ в LXC!',
          'ssh_fail_method_password': 'Неверный пароль',
          'ssh_fail_method_key': 'Неверный SSH-ключ',
          'service_key_leak_warning': '⚠️ <b>КРИТИЧЕСКАЯ УГРОЗА!</b> Вход по служебному SSH-ключу с '
                                      'неавторизованного IP! Возможна утечка приватного ключа.',
          'service_key_compromise_warning': '⚠️ <b>КРИТИЧЕСКАЯ УГРОЗА!</b> Вход по служебному SSH-ключу с IP бота '
                                            'сторонним процессом. Высокий риск компрометации хоста/контейнера!',
          'btn_drop_ssh_session': '🔴 Сбросить SSH-сессию',
          'btn_ban_ssh_key': '🔴 Заблокировать SSH-ключ',
          'btn_copy_ip': '📋 Скопировать IP',
          'btn_copy_key': '📋 Скопировать ключ',
          'err_msg_unavailable': 'Ошибка: сообщение недоступно.',
          'err_invalid_cb': 'Неверный формат callback-данных.',
          'err_process_request': 'Ошибка при обработке запроса.',
          'err_invalid_lxc_id': 'Неверный ID LXC.',
          'err_ssh_exec': 'Ошибка выполнения команды по SSH',
          'err_ssh_server_not_found': 'Сервер {target} не найден в настройках.',
          'err_ssh_timeout': 'Таймаут через {seconds}с',
          'ssh_drop_already_closed_alert': 'Сессия уже закрыта или не найдена.',
          'ssh_drop_already_closed_status': '🔒 Сессия уже была закрыта или не найдена',
          'ssh_drop_success_alert': 'SSH-сессия успешно сброшена!',
          'ssh_drop_success_status': '❌ SSH-сессия сброшена пользователем через Telegram',
          'ssh_drop_failed_alert': 'Не удалось сбросить сессию: {error}',
          'ssh_key_cache_expired': 'Не удалось найти отпечаток ключа (кэш устарел).',
          'ssh_key_not_found_authkeys': 'Ключ не найден в authorized_keys.',
          'err_ban_script_exec': 'Ошибка выполнения скрипта блокировки',
          'ssh_key_banned_alert': 'SSH-ключ успешно заблокирован и удален!',
          'ssh_key_banned_status': '🚫 SSH-ключ (...{short_fp}) удален из authorized_keys и сессия сброшена',
          'ssh_key_ban_failed_alert': 'Не удалось заблокировать ключ: {error}'},
 'ban_center': {'ban_center_title': '🛑 Центр блокировок Sentinel IPS',
                'ban_center_empty': '<tr><td colspan="4" style="padding: 8px; color: #a6adc8; text-align: '
                                    'center;"><i>Активных блокировок в системе нет.<br/>Вся сетевая активность '
                                    'находится под контролем Active IPS Engine.</i></td></tr>',
                'active_bans_header': '👤 Активные временные блокировки IP',
                'banned_keys_header': '🔑 Заблокированные SSH-ключи',
                'banned_login_ips_header': '🛡 Блокировки входа (Failed Logins)',
                'banned_panel_clients_header': '🚫 Заблокированные клиенты панелей',
                'col_panel': 'Панель',
                'col_client': 'Клиент',
                'col_inbound': 'Инбаунд',
                'col_ip': 'IP-адрес',
                'col_node': 'Узел',
                'col_reason': 'Причина',
                'col_expires': 'Истекает',
                'col_user': 'Пользователь',
                'col_banned_at': 'Забанен',
                'reason_manual': 'Вручную',
                'reason_2fa_blocked': '2FA-блокировка (Вход)',
                'remaining_hours': '{hours}ч {minutes}м',
                'remaining_minutes': '{minutes}м {seconds}с',
                'remaining_unknown': 'Неизвестно',
                'btn_unban_ip': '🔓 Разблокировать {ip}',
                'btn_unban_key': '🔓 Восстановить ключ (...{fp})',
                'btn_unban_pclient': '🔓 Разблокировать {email}',
                'load_err': '❌ Ошибка при загрузке Центра блокировок.',
                'open_err': '❌ Ошибка при открытии Центра блокировок.',
                'invalid_callback_err': '❌ Ошибка: Неверный формат callback.',
                'unban_in_progress': '⏳ Снятие блокировки...',
                'vps_not_found_err': 'VPS с IP {ip} не найден в настройках',
                'unban_success_alert': '🟢 Блокировка с IP {ip} успешно снята!',
                'unban_failed_alert': '❌ Ошибка снятия блокировки: {desc}',
                'key_not_found_err': '❌ Ошибка: Ключ не найден в БД или уже разблокирован.',
                'restore_key_in_progress': '⏳ Восстановление ключа...',
                'invalid_lxc_id_err': 'Неверный ID LXC.',
                'restore_key_success_alert': '🟢 SSH-ключ успешно восстановлен!',
                'restore_key_failed_alert': '❌ Ошибка восстановления: {desc}',
                'pclient_unban_in_progress': '⏳ Разблокировка клиента {email}...',
                'pclient_unban_success_alert': '🟢 Клиент {email} успешно разблокирован на панели {panel_name}!',
                'pclient_unban_failed_alert': '❌ Ошибка разблокировки клиента {email}: {desc}',
                'unban_login_ip_help': '🟢 <b>Разблокировка IP входа:</b>\n'
                                       'Используйте команду: <code>/unban_login_ip &lt;ip&gt;</code>',
                'unban_login_ip_in_progress': '⏳ Разблокировка IP <code>{ip}</code> на всех панелях...',
                'unban_login_ip_success_item': '  • {name}: 🟢 Разблокирован',
                'unban_login_ip_failed_item': '  • {name}: 🔴 Ошибка ({error})',
                'unban_login_ip_success': '✅ <b>Результаты разблокировки IP <code>{ip}</code>:</b>\n{details}',
                'unban_login_ip_failed': '❌ <b>Не удалось разблокировать IP <code>{ip}</code>:</b>\n{details}',
                'duration_forever': 'Навсегда',
                'reason_port_ban': 'Блок порта',
                'reason_2fa_or_settings': '2FA-блокировка или настройки',
                'status_blocked': 'Заблокирован',
                'panel_not_found_named': 'Панель {panel_key} не найдена'},
 'threats': {'title': '⚡ Журнал инцидентов безопасности Sentinel IPS',
             'empty': 'Инцидентов безопасности не зафиксировано. Система работает в штатном режиме.',
             'col_time': '📅 Время',
             'col_ip': '🌐 IP атаки',
             'col_user': '👤 Пользователь',
             'col_reaction': '⚡ Реакция'},
 'traffic': {'ips_investigation_success_alert': '# ✅ IPS: Расследование завершено — Нарушитель найден\n'
                                                '\n'
                                                '<blockquote>✨ Все остальные пользователи туннеля снова в сети!</blockquote>\n'
                                                '\n'
                                                '| Параметр | Значение |\n'
                                                '| :--- | :--- |\n'
                                                '| **👤 Нарушитель** | `{xray_client}` (Заблокирован) |\n'
                                                '| **🔓 Транзитный туннель** | `{tunnel_email}` (Активен) |\n'
                                                '| **🌐 Маршрут атаки** | `{target_panel_name}` → `{tunnel_email}` → '
                                                '`{server_ip}` → `{dst_ip}:{dpt}` |\n'
                                                '\n'
                                                '<details>\n'
                                                '  <summary>📋 <b>Показать детали глобального бана '
                                                'нарушителя</b></summary>\n'
                                                '  <pre><code>{block_details_str}</code></pre>\n'
                                                '</details>\n'
                                                '\n'
                                                '<details>\n'
                                                '  <summary>📋 <b>Показать статус транзитного туннеля</b></summary>\n'
                                                '  <pre><code>{unblock_details_str}</code></pre>\n'
                                                '</details>\n'
                                                '\n'
                                                '*Sentinel Security Guard • Время: {timestamp}*',
             'ips_investigation_failed_alert': '# ⚠️ IPS: Виновник не обнаружен — расследование не удалось\n'
                                               '\n'
                                               '<blockquote>Туннель оставлен в блокировке до ручной проверки логов.</blockquote>\n'
                                               '\n'
                                               '| Параметр | Значение |\n'
                                               '| :--- | :--- |\n'
                                               '| **🚨 Статус туннеля** | `{tunnel_email}` (Оставлен в бане) |\n'
                                               '| **🎯 Цель атаки** | `{dst_ip}:{dpt}` |\n'
                                               '\n'
                                               '<details>\n'
                                               '  <summary>🔍 <b>Показать собранные фрагменты логов</b></summary>\n'
                                               '  <pre><code>{logs_text}</code></pre>\n'
                                               '</details>\n'
                                               '\n'
                                               '*Sentinel Security Guard • Время: {timestamp}*',
             'ips_sensitive_access_alert': '# 🚨 Traffic Security Alert · Входящий доступ на sensitive порт\n'
                                           '\n'
                                           '<blockquote>⚠️ Зафиксировано внешнее подключение к защищённому порту VPS.</blockquote>\n'
                                           '\n'
                                           '| Параметр | Значение |\n'
                                           '| :--- | :--- |\n'
                                           '| **🌐 VPS Server** | `{server_ip}` |\n'
                                           '| **🔌 Протокол** | `{proto}` |\n'
                                           '| **👤 Источник** | `{src}:{spt}` |\n'
                                           '| **🎯 Назначение** | `{dst}:{dpt}` |\n'
                                           '\n'
                                           '*Sentinel Security Guard • Время: {timestamp}*',
             'ips_hysteria_attack_alert': '# 🚨 [VPS Traffic IPS] Обнаружена атака через Hysteria-туннель!\n'
                                          '\n'
                                          '<blockquote>Туннель временно заблокирован до разблокировки или истечения таймаута.</blockquote>\n'
                                          '\n'
                                          '| Параметр | Значение |\n'
                                          '| :--- | :--- |\n'
                                          '| **🌐 VPS Server** | `{server_ip}` |\n'
                                          '| **🔥 Временный бан** | `{email}` |\n'
                                          '| **🔌 Протокол** | `{proto}` |\n'
                                          '| **👤 Источник** | `{src}:{spt}` |\n'
                                          '| **🎯 Назначение** | `{dst}:{dpt}` |\n'
                                          '\n'
                                          '<details>\n'
                                          '  <summary>📋 <b>Показать статус блокировки туннеля</b></summary>\n'
                                          '  <pre><code>{block_details_str}</code></pre>\n'
                                          '</details>\n'
                                          '\n'
                                          '*Sentinel Security Guard • Время: {timestamp}*',
             'ips_xray_attack_alert': '# 🚨 [VPS Traffic IPS] Заблокирована сетевая атака (Xray)!\n'
                                      '\n'
                                      '<blockquote>Аккаунт нарушителя автоматически отключён на панелях.</blockquote>\n'
                                      '\n'
                                      '| Параметр | Значение |\n'
                                      '| :--- | :--- |\n'
                                      '| **🌐 VPS Server** | `{server_ip}` |\n'
                                      '| **👤 Нарушитель (Xray)** | `{email}`{inbound_display} |\n'
                                      '| **🔌 Протокол** | `{proto}` |\n'
                                      '| **👤 Источник** | `{src}:{spt}`{proc_info} |\n'
                                      '| **🎯 Назначение** | `{dst}:{dpt}` |\n'
                                      '\n'
                                      '<details>\n'
                                      '  <summary>🚨 <b>Показать статус авто-блокировки аккаунта '
                                      'нарушителя</b></summary>\n'
                                      '  <pre><code>{block_details_str}</code></pre>\n'
                                      '</details>\n'
                                      '\n'
                                      '*Sentinel Security Guard • Время: {timestamp}*',
             'ips_whitelisted_alert': '# ℹ️ [VPS Traffic] Разрешённое соединение\n'
                                      '\n'
                                      '| Параметр | Значение |\n'
                                      '| :--- | :--- |\n'
                                      '| **🌐 VPS Server** | `{server_ip}` |\n'
                                      '| **📁 Процесс** | `{proc_name}` |\n'
                                      '| **🔌 Протокол** | `{proto}` |\n'
                                      '| **👤 Источник** | `{src}:{spt}` |\n'
                                      '| **🎯 Назначение** | `{dst}:{dpt}` |\n'
                                      '\n'
                                      '*Sentinel Security Guard • Время: {timestamp}*',
             'ips_process_killed_alert': '# 🚨 [VPS Traffic IPS] Атака заблокирована (kill -9)\n'
                                         '\n'
                                         '| Параметр | Значение |\n'
                                         '| :--- | :--- |\n'
                                         '| **🌐 VPS Server** | `{server_ip}` |\n'
                                         '| **🔥 Действие** | **Процесс уничтожен (kill -9)** |\n'
                                         '| **📁 Процесс** | `{proc_name}` (PID: `{killed_pid}`) |\n'
                                         '| **🔌 Протокол** | `{proto}` |\n'
                                         '| **👤 Источник** | `{src}:{spt}` |\n'
                                         '| **🎯 Назначение** | `{dst}:{dpt}` |\n'
                                         '\n'
                                         '*Sentinel Security Guard • Время: {timestamp}*',
             'ips_process_warning_alert': '# ⚠️ [VPS Traffic Warning] Исходящее соединение на sensitive порт\n'
                                          '\n'
                                          '<blockquote>⚠️ Процесс на VPS обращается к чувствительному порту. Проверьте подключение или добавьте легитимный IP в белый список.</blockquote>\n'
                                          '\n'
                                          '| Параметр | Значение |\n'
                                          '| :--- | :--- |\n'
                                          '| **🌐 VPS Server** | `{server_ip}` |\n'
                                          '| **📁 Процесс** | `{proc_display}` |\n'
                                          '| **🔌 Протокол** | `{proto}` |\n'
                                          '| **👤 Источник** | `{src}:{spt}` |\n'
                                          '| **🎯 Назначение** | `{dst}:{dpt}` |\n'
                                          '\n'
                                          '*Sentinel Security Guard • Время: {timestamp}*',
             'ips_vps_suspicious_alert': '# ⚠️ [VPS Traffic Warning] Подозрительная сетевая активность\n'
                                         '\n'
                                         '<blockquote>{desc}</blockquote>\n'
                                         '\n'
                                         '| Параметр | Значение |\n'
                                         '| :--- | :--- |\n'
                                         '| **🌐 VPS Server** | `{server_ip}` |\n'
                                         '| **🏷️ Угроза** | {label} |\n'
                                         '| **🧭 Направление** | `{direction}` |\n'
                                         '| **🔌 Протокол** | `{proto}` |\n'
                                         '| **👤 Источник** | `{src}:{spt}` |\n'
                                         '| **🎯 Назначение** | `{dst}:{dpt}` |\n'
                                         '\n'
                                         '*Sentinel Security Guard • Время: {timestamp}*',
             'local_traffic_alert': '# {clean_h1} · LXC {vmid} ({container_name})\n'
                                    '\n'
                                    '{desc_blockquote}\n'
                                    '\n'
                                    '| Параметр | Значение |\n'
                                    '| :--- | :--- |\n'
                                    '| **📦 Контейнер** | {vmid} (`{container_name}`) |\n'
                                    '| **🏷️ Угроза** | {label} |\n'
                                    '| **🔌 Протокол** | `{proto}` |\n'
                                    '| **🧭 Направление** | {direction_text} |\n'
                                    '| **👤 Источник** | `{src}:{spt}` |\n'
                                    '| **🎯 Назначение** | `{dst}:{dpt}` |\n'
                                    '{vpn_ip_row}{vpn_client_row}{vpn_inbound_row}\n'
                                    '\n'
                                    '{block_details_block}\n'
                                    '\n'
                                    '*Sentinel Security Guard • Время: {timestamp}*',
             'local_h1_allowed': 'ℹ️ Разрешённое соединение',
             'local_h1_blocked': '🚨 Атака заблокирована',
             'local_h1_critical': '🚨 Критическая угроза',
             'local_h1_warning': '⚠️ Подозрительная активность',
             'local_h1_default': '⚠️ Сетевой алерт',
             'local_direction_in': 'ВХОДЯЩЕЕ',
             'local_direction_out': 'ИСХОДЯЩЕЕ',
             'local_real_ip': '| **👤 Реальный IP** | `{real_client_ip}` |\n',
             'local_vpn_client': '| **👤 Клиент VPN** | `{xray_client_email}` |\n',
             'local_vpn_inbound': '| **🔌 Инбаунд VPN** | `{inbound_tag}` |\n',
             'local_block_status': '\n'
                                   '<details>\n'
                                   '  <summary>🚨 <b>Показать статус авто-блокировки аккаунта</b></summary>\n'
                                   '  <pre><code>{block_details_str}</code></pre>\n'
                                   '</details>',
             'proc_info_tmpl': ' (Процесс: `{proc_name}`)',
             'proc_unknown': 'Не определён',
             'bot_traffic_label': '🟢 Служебный трафик бота',
             'bot_traffic_desc': 'Легитимный служебный трафик бота (подбор прокси/сверка/conntrack/SSH)',
             'local_storm_alert': '# 🌊 Шторм сетевой активности · LXC {vmid} ({container_name})\n'
                                  '\n'
                                  '<blockquote>Обнаружен массовый поток исходящих соединений на нетипичные порты. '
                                  'Одиночные алерты заглушены на 30 секунд для защиты чата от переполнения.</blockquote>\n'
                                  '\n'
                                  '| Параметр | Значение |\n'
                                  '| :--- | :--- |\n'
                                  '| **📦 Контейнер** | {vmid} (`{container_name}`) |\n'
                                  '| **🔕 Подавление** | 30 сек (анти-флуд) |\n'
                                  '| **💡 Совет** | Если это VPN/P2P — переведите LXC в доверенные |\n'
                                  '\n'
                                  '*Sentinel Anti-Spam Shield*',
             'local_title_allowed': 'ℹ️ <b>[Local Traffic IPS] Разрешенное соединение</b>',
             'local_desc_allowed': 'ℹ️ <b>Соединение разрешено, так как процесс находится в белом списке IPS. '
                                   'Блокировка не применялась.</b>\n\n📁 Процесс: <code>{proc_name}</code>\n\n{desc}',
             'local_title_blocked': '🚨 <b>[Local Traffic IPS] Атака заблокирована!</b>',
             'local_desc_killed': '🔥 <b>Процесс автоматически уничтожен (kill -9)!</b>\n\n'
                                  '📁 Процесс: <code>{proc_name}</code> (PID: <code>{killed_pid}</code>)\n\n{desc}',
             'local_title_critical': '🚨 <b>КРИТИЧЕСКАЯ УГРОЗА В LXC!</b>',
             'local_title_warning': '⚠️ <b>ПОДОЗРИТЕЛЬНАЯ АКТИВНОСТЬ В LXC!</b>',
             'local_desc_real_ip_suffix': ' (Реальный IP VPN-клиента: {real_client_ip})',
             'local_desc_client_suffix': ' (Клиент: {client_email})',
             'local_desc_autoblock_suffix': ' [АККАУНТ АВТОБЛОКИРОВАН И СЕССИЯ СБРОШЕНА]',
             'btn_allow_ip_everywhere': '🟢 Разрешить IP везде',
             'btn_allow_ip_lxc': '🟢 В белый список LXC {vmid}{host_suffix}',
             'btn_allow_ipport_everywhere': '🛡️ IP:Порт ({port}) везде',
             'btn_allow_ipport_lxc': '🛡️ В белый список LXC {vmid}{host_suffix}',
             'btn_block_ip_1h': '🔴 Заблокировать IP',
             'btn_copy_ip': '📋 Скопировать IP',
             'btn_trust_lxc': '🌐 Сделать LXC {vmid}{host_suffix} доверенным',
             'btn_untrust_lxc': '🚫 Убрать LXC {vmid}{host_suffix} из доверенных',
             'btn_open_bans': '🛑 Центр банов',
             'btn_open_whitelist': '⚙️ Белые списки',
             'btn_open_lxc_wl': '🔒 Правила LXC {vmid}',
             'btn_open_status': '📊 Статус систем',
             'remote_tunnel_active': '🟢 Туннель активен',
             'remote_logs_lxc_header': '\n<b>Логи ({panel_name}):</b>\n<code>{logs}</code>\n',
             'remote_logs_hysteria_header': '\n<b>Логи Hysteria (VPS {ip}):</b>\n<code>{logs}</code>\n',
             'remote_logs_empty': '<i>(Не удалось собрать фрагменты логов)</i>',
             'btn_unban_tunnel': '🔓 Разблокировать туннель',
             'remote_proc_info': ' (Процесс: <code>{proc_name}</code>, PID: <code>{killed_pid}</code>)',
             'remote_transit_active': '• {ip}: 🟢 Транзитный канал ({tunnel}) активен для всех остальных клиентов',
             'remote_tunnel_frozen': '• {target}: Временная заморозка туннеля',
             'firewall_invalid_ip': 'Некорректный IP-адрес: {ip}',
             'firewall_local_unban_failed': 'Не удалось удалить правило блокировки на хосте Proxmox',
             'firewall_local_unban_success': 'Блокировка на хосте Proxmox снята',
             'firewall_remote_unban_success': 'Блокировка на VPS {ip} снята',
             'firewall_default_reason': 'Вручную',
             'geoip_local_network': 'Локальная сеть',
             'geoip_unknown': 'Неизвестно',
             'core_unknown_activity_label': 'Неизвестная активность',
             'core_unknown_activity_desc': 'Не удалось классифицировать сетевую активность'}}
