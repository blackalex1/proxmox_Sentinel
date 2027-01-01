# Locale bundle: network (ru)

translations = {'proxy': {'proxy_switch_alert': '# ⚠️ [Proxy Monitor] Основной прокси не отвечает!\n'
                                 '\n'
                                 '<blockquote>🔄 Бот автоматически переключился на резервный канал связи.</blockquote>\n'
                                 '\n'
                                 '| Параметр | Значение |\n'
                                 '| :--- | :--- |\n'
                                 '| **❌ Основной прокси** | `{primary_proxy}` |\n'
                                 '| **🔄 Резервный канал** | `{new_proxy}` |\n'
                                 '| **🛡 Уровень резерва** | {tier_info} |\n',
           'proxy_restored_alert': '# ✅ [Proxy Monitor] Основной прокси снова доступен!\n'
                                   '\n'
                                   '<blockquote>🔄 Успешно вернулись на основное подключение.</blockquote>\n'
                                   '\n'
                                   '| Параметр | Значение |\n'
                                   '| :--- | :--- |\n'
                                   '| **🔌 Подключение** | `{primary_proxy}` |\n'
                                   '| **ℹ️ Статус** | 🟢 В сети (Основной прокси) |\n'},
 'router': {'router_recovery_alert': '# 🚨 Security Recovery · Автоспасение узла\n'
                                     '\n'
                                     '<blockquote><b>КРИТИЧЕСКАЯ УГРОЗА: Восстановлен доступ для доверенного узла!</b>\n'
                                     'Бот обнаружил, что доверенный IP-адрес (хост Proxmox VE или телефон '
                                     'администратора) был заблокирован на роутере! Блокировка была <b>автоматически '
                                     'снята</b> ботом.</blockquote>\n'
                                     '\n'
                                     '🌐 **Доверенный IP:** `{ip}`\n'
                                     '\n'
                                     '<details>\n'
                                     '  <summary>📋 <b>Показать найденные и удаленные правила</b></summary>\n'
                                     '  <pre><code>{rules_str}</code></pre>\n'
                                     '</details>',
            'router_unknown_block_alert': '# ⚠️ Router Reconciliation · Неизвестная блокировка на роутере\n'
                                          '\n'
                                          '<blockquote>Бот обнаружил правила блокировки для IP, которых нет в базе '
                                          'временных банов бота. В целях синхронизации блокировка была автоматически снята.</blockquote>\n'
                                          '\n'
                                          '🌐 **IP-адрес:** `{ip}`\n'
                                          '\n'
                                          '<details>\n'
                                          '  <summary>📋 <b>Показать найденные и удаленные правила</b></summary>\n'
                                          '  <pre><code>{rules_str}</code></pre>\n'
                                          '</details>',
            'router_autoblock_alert': '# 🛑 [Router Security] Устройство заблокировано автоматически\n'
                                      '\n'
                                      '<blockquote>Лимит нарушений превышен — IP-адрес заблокирован на роутере.</blockquote>\n'
                                      '\n'
                                      '| Параметр | Значение |\n'
                                      '| :--- | :--- |\n'
                                      '| **🎯 Причина** | Лимит нарушений ({threshold}+ попыток за 10 мин) |\n'
                                      '| **👤 Заблокированный IP** | `{src_ip}` |\n'
                                      '| **🧭 Последняя цель** | `{dst_host}:{dst_port}` (`{proto}`) |\n'
                                      '\n'
                                      '*Sentinel Security Guard • Время: {timestamp}*',
            'router_port_alert': '# ⚠️ Router Security: {type_str} · Доступ к чувствительному порту\n'
                                 '\n'
                                 '<blockquote>Устройство в локальной сети обратилось к защищённому порту. Проверьте подключение или разрешите порт.</blockquote>\n'
                                 '\n'
                                 '| Параметр | Значение |\n'
                                 '| :--- | :--- |\n'
                                 '| **🔌 Протокол** | `{proto}` |\n'
                                 '| **👤 Источник** | `{src_ip}:{src_port}` |\n'
                                 '| **🎯 Назначение** | `{dst_host}:{dst_port}` |\n'
                                 '\n'
                                 '*Sentinel Security Guard • Время: {timestamp}*',
            'btn_unblock_ip_router': '🟢 Разблокировать IP',
            'btn_block_ip_router': '🛑 Заблокировать IP',
            'btn_block_port_alert': '🔒 Блок порт {port}',
            'btn_unblock_port_alert': '🟢 Снять блок {port}/{proto}',
            'btn_allow_port_alert': '🟢 Разрешить {port}',
            'btn_allow_port_alert_opnsense': '🛡 Игнор {port} в IPS',
            'btn_allow_all_alert': '🌐 Разрешить все порты',
            'btn_allow_all_alert_opnsense': '🛡 Игнорировать порты/алерты в боте',
            'btn_ban_all_full': '🛑 Заблокировать полностью',
            'btn_unban_all_full': '🟢 Разблокировать полностью',
            'btn_ban_port_menu': '🔒 Заблокировать порт/сервис',
            'btn_allow_port_menu': '🟢 Разрешить порт/сервис',
            'btn_allow_port_menu_opnsense': '🛡 Исключения IPS (порты)',
            'btn_allow_all_ports': '🌐 Разрешить все порты (Доверенный)',
            'btn_allow_all_ports_opnsense': '🛡 Игнорировать порты/алерты устройства в боте',
            'btn_manage_bans': '🔎 Управление блокировками ({count})',
            'btn_manage_rules': '🔎 Управление правилами ({count})',
            'btn_back_to_clients': '🔙 Назад к списку клиентов',
            'btn_web_service': '🌐 Web-браузер (80, 443)',
            'btn_ssh_service': '💻 SSH консоль (22)',
            'btn_dns_service': '👥 DNS запросы (53)',
            'btn_db_service': '🗄 Базы данных (3306, 5432)',
            'btn_proxmox_rdp_service': '🖥 Proxmox / RDP (8006, 3389)',
            'btn_custom_port': '✏️ Ввести порт вручную...',
            'btn_unban_port_action': '❌ Снять блок {port}/{proto}',
            'btn_disallow_port_action': '❌ Запретить {port}/{proto}',
            'btn_disallow_port_action_opnsense': '❌ Убрать исключение {port}/{proto}',
            'btn_unban_all_action': '🟢 Снять полную блокировку',
            'dur_1_hour': '1 час',
            'dur_1_day': '1 день',
            'dur_1_week': '1 неделя',
            'dur_forever': 'Навсегда',
            'prompt_ban_all_duration': '⌛️ <b>Выберите длительность полной блокировки для устройства {ip}:</b>',
            'prompt_ban_port_service': '🔒 <b>Выберите порт или сервис для блокировки устройства {ip}:</b>',
            'prompt_ban_port_duration': '⌛️ <b>Выберите длительность блокировки портов {port}/{proto} для устройства '
                                        '{ip}:</b>',
            'prompt_custom_port_input': '✏️ <b>Блокировка порта для устройства {ip}</b>\n'
                                        '\n'
                                        'Введите номер порта или порт/протокол (например: <code>80</code>, '
                                        '<code>53/udp</code>, <code>8080/tcp</code>):',
            'prompt_allow_port_service': '🟢 <b>Разрешение портов для устройства {ip}</b>\n'
                                         '\n'
                                         'Выберите сервис или порт для постоянного разрешения (трафик не будет '
                                         'блокироваться и вызывать алерты):',
            'prompt_allow_port_service_opnsense': '🛡 <b>Исключения Router IPS для устройства {ip}</b>\n'
                                                  '\n'
                                                  'Выберите порт или режим игнорирования в боте (снимает блокировки '
                                                  'бота и подавляет алерты, <b>не изменяя</b> маршрутизацию/PBR и '
                                                  'запреты OPNsense):',
            'prompt_custom_allow_port_input': '🟢 <b>Разрешение порта для устройства {ip}</b>\n'
                                              '\n'
                                              'Введите номер порта (1-65535) или порт/протокол (например: '
                                              '<code>8080</code>, <code>8080/tcp</code>, <code>53/udp</code> или '
                                              '<code>0</code> для всех портов):',
            'prompt_custom_allow_port_input_opnsense': '🛡 <b>Исключение IPS по порту для устройства {ip}</b>\n'
                                                       '\n'
                                                       'Введите номер порта (1-65535) или порт/протокол (например: '
                                                       '<code>8080</code>, <code>8080/tcp</code>, <code>53/udp</code> '
                                                       'или <code>0</code> для игнорирования всех портов/алертов в боте):',
            'active_bans_header': '🔎 <b>Активные правила для устройства {ip}:</b>\n\n',
            'active_ban_ip_item': ' • <b>Полная блокировка IP</b> (Истекает: {expire})\n',
            'active_ban_port_item': ' • <b>Порт {port}/{proto}</b> (Истекает: {expire})\n',
            'active_bans_empty': 'Нет активных правил для этого устройства.',
            'err_session_lost': '❌ Ошибка: сессия утеряна. Начните заново с команды /router',
            'err_invalid_proto': '❌ Неверный протокол. Укажите tcp или udp (например, 80/tcp или 53/udp)',
            'err_invalid_port': '❌ Порт должен быть числом от 1 до 65535 (или 0 для всех портов).',
            'action_applying_ssh': 'Выполняю блокировку по SSH...',
            'action_unbanning_ssh': 'Снимаю блокировку по SSH...',
            'action_unbanning_port_ssh': 'Снимаю блокировку порта {port}/{proto} по SSH...',
            'action_banning_port_ssh': 'Добавляю правила блокировки порта по SSH...',
            'action_allowing_port_ssh': 'Добавляю правила разрешения порта по SSH...',
            'action_allowing_port_opnsense': 'Сохраняю исключение IPS в боте...',
            'action_disallowing_port_ssh': 'Удаляю правила разрешения порта по SSH...',
            'action_disallowing_port_opnsense': 'Удаляю исключение IPS...',
            'port_blocked_success': 'Порт {port}/{proto} успешно заблокирован!',
            'port_blocked_alert_success': '🔒 Порт {port}/{proto} заблокирован для {ip} (1 ч)!',
            'port_unblocked_success': 'Блокировка порта {port}/{proto} снята!',
            'port_allowed_success': '🟢 Порт {port}/{proto} успешно разрешен для {ip}!',
            'port_allowed_success_opnsense': '🛡 Исключение IPS ({port}/{proto}) включено для {ip} (правила OPNsense не изменены)!',
            'port_disallowed_success': 'Разрешение для порта {port}/{proto} снято!',
            'port_disallowed_success_opnsense': 'Исключение IPS для {port}/{proto} удалено!',
            'ip_blocked_successfully': '🛑 IP {ip} успешно заблокирован на роутере!',
            'ip_block_failed': '❌ Ошибка блокировки: {desc}',
            'ip_block_error': 'Ошибка при блокировке: {e}',
            'ip_unblocked_successfully': '🟢 Блокировка с IP {ip} снята!',
            'ip_unblock_failed': '❌ Ошибка снятия блокировки: {desc}',
            'ip_unblock_error': 'Ошибка при разблокировке: {e}',
            'device_blocked_text': '\n\n🛑 <b>УСТРОЙСТВО {ip} ЗАБЛОКИРОВАНО НА РОУТЕРЕ!</b>',
            'invalid_data_format': 'Ошибка: неверный формат данных.',
            'clients_list_empty': '⚠️ Устройства не найдены или мониторинг роутера отключен в конфигурации.',
            'clients_list_header': '🖥 <b>Клиенты вашего роутера:</b>\n'
                                   'Выберите устройство из списка ниже для управления блокировками и разрешениями '
                                   'портов.\n',
            'client_details_title': '🖥 Управление клиентом роутера',
            'col_device_name': 'Имя устройства',
            'col_ip': 'IP-адрес',
            'col_mac': 'MAC-адрес',
            'col_net_status': 'Статус сети',
            'col_ban_status': 'Статус блокировки',
            'col_allowed_ports': 'Разрешенные порты',
            'col_allowed_ports_opnsense': 'Исключения IPS',
            'allowed_ports_all': '🌐 Все порты (Доверенный)',
            'allowed_ports_all_opnsense': '🛡 Все порты/алерты игнорируются в боте',
            'allowed_ports_none': 'По умолчанию',
            'allowed_ports_none_opnsense': 'Нет (проверяются все порты)',
            'status_active': '🟢 Активен',
            'status_offline': '⚪ Офлайн',
            'ban_status_full': '🛑 Заблокирован полностью',
            'ban_status_ports': '🔒 Есть блокировки портов',
            'ban_status_none': '🟢 Доступ разрешен',
            'client_active_rules_footer': '🔒 Всего активных правил: <b>{count}</b>',
            'all_ports_label': 'Все порты',
            'all_short_label': 'Все',
            'reason_manual': 'Вручную',
            'reason_manual_tg': 'Вручную из TG',
            'reason_from_alert_tg': 'Из алерта TG',
            'port_allowed_footer': '\n\n🟢 <b>Порт {port}/{proto} разрешен для клиента {ip}!</b>',
            'port_allowed_footer_opnsense': '\n\n🛡 <b>Исключение IPS ({port}/{proto}) включено для {ip} (PBR и правила OPNsense не изменены)!</b>',
            'port_blocked_footer': '\n\n🔒 <b>Порт {port}/{proto} заблокирован для клиента {ip} (на 1 ч)!</b>',
            'btn_copy_ip': '📋 Скопировать IP',
            'alert_port_reason': 'Порт {port} ({proto})',
            'err_monitor_disabled_cfg': 'Мониторинг роутера отключен в конфиге',
            'err_monitor_disabled': 'Мониторинг роутера отключен',
            'err_ssh_timeout': 'Таймаут выполнения команды на роутере ({timeout}с)',
            'err_invalid_ip': 'Некорректный IP-адрес: {err}',
            'err_invalid_ban_params': 'Некорректные параметры блокировки: {err}',
            'err_invalid_unban_params': 'Некорректные параметры разблокировки: {err}',
            'err_invalid_allow_params': 'Некорректные параметры разрешения: {err}',
            'err_invalid_disallow_params': 'Некорректные параметры отзыва разрешения: {err}',
            'desc_ban_nftables': 'Добавлено правило блокировки nftables (FORWARD + INPUT)',
            'desc_ban_iptables_comment': 'Добавлено правило блокировки iptables с комментом (FORWARD + INPUT)',
            'desc_ban_iptables_plain': 'Добавлено правило блокировки iptables без коммента (FORWARD + INPUT)',
            'desc_openwrt_err': 'Ошибка OpenWrt: {desc}',
            'desc_ban_opnsense': 'Добавлено правило блокировки OPNsense (alias + сброс активных сессий)',
            'desc_opnsense_err': 'Ошибка OPNsense: {desc}',
            'err_opnsense_api_required': 'Для управления правилами портов на OPNsense требуется настроить OPNSENSE_API_KEY и OPNSENSE_API_SECRET',
            'desc_ban_keenetic': 'Добавлено правило блокировки Keenetic (FORWARD + INPUT)',
            'desc_ban_generic': 'Добавлено правило блокировки (FORWARD + INPUT)',
            'desc_unban_failed': 'Не удалось выполнить команду разблокировки на роутере',
            'desc_unban_success': 'Блокировка успешно снята',
            'hostname_unknown': 'Неизвестно',
            'desc_ban_port_nft': 'Заблокирован порт {port}/{proto} (nftables)',
            'desc_ban_port_ipt_comment': 'Заблокирован порт {port}/{proto} (iptables с комментом)',
            'desc_ban_port_ipt_plain': 'Заблокирован порт {port}/{proto} (iptables без комментария)',
            'desc_ban_port_generic': 'Заблокирован порт {port}/{proto}',
            'desc_ban_port_opnsense': 'Заблокирован порт {port}/{proto} (OPNsense Filter API)',
            'desc_err_prefix': 'Ошибка: {desc}',
            'desc_unban_port_failed': 'Не удалось снять блокировку порта на роутере',
            'desc_unban_port_success': 'Блокировка порта успешно снята',
            'desc_allow_db_only': 'Разрешение добавлено в базу данных',
            'desc_allow_all_nft': 'Все порты разрешены (nftables)',
            'desc_allow_all_ipt_comment': 'Все порты разрешены (iptables с комментом)',
            'desc_allow_all_ipt': 'Все порты разрешены (iptables)',
            'desc_allow_all_generic': 'Все порты разрешены',
            'desc_allow_all_opnsense': 'Все порты/алерты устройства игнорируются в Router IPS (правила OPNsense не изменены)',
            'desc_allow_port_nft': 'Порт {port}/{proto} разрешен (nftables)',
            'desc_allow_port_ipt_comment': 'Порт {port}/{proto} разрешен (iptables с комментом)',
            'desc_allow_port_ipt': 'Порт {port}/{proto} разрешен (iptables)',
            'desc_allow_port_generic': 'Порт {port}/{proto} разрешен',
            'desc_allow_port_opnsense': 'Порт {port}/{proto} игнорируется в Router IPS (правила OPNsense не изменены)',
            'desc_disallow_db_only': 'Разрешение удалено из базы данных',
            'desc_disallow_failed': 'Не удалось снять разрешение порта на роутере',
            'desc_disallow_success': 'Разрешение порта успешно снято',
            'crumb_router': 'Роутер',
            'crumb_rules': 'Правила',
            'clients_rich_heading': 'Устройства в сети роутера',
            'clients_tab_all': 'Все ({count})',
            'clients_tab_active': 'Онлайн ({count})',
            'clients_tab_rules': 'С правилами ({count})',
            'col_device_ip': 'Устройство · IP',
            'col_status_summary': 'Статус',
            'col_action': 'Действие',
            'btn_open_inline': 'Открыть →',
            'btn_remove_inline': 'Убрать →',
            'badge_online': 'Онлайн',
            'badge_offline': 'Офлайн',
            'badge_banned': 'Блок IP',
            'badge_port_rules': 'Порты: {count}',
            'badge_trusted': 'Доверен',
            'clients_filter_empty': '<i>По выбранному фильтру устройства не найдены.</i>',
            'clients_list_footer': '{router_type} • Онлайн: {online} · Ограничения: {blocked} · Всего: {total}',
            'client_card_heading': 'Устройство · {name}',
            'btn_copy_short': 'Копировать',
            'btn_refresh_short': 'Обновить',
            'btn_back_clients_short': '◀️ Клиенты',
            'btn_back_client_short': '◀️ Устройство',
            'client_card_footer': 'Роутер • Активных правил и исключений: {count}',
            'active_bans_heading': 'Правила · {ip}',
            'col_rule_type': 'Тип',
            'col_rule_target': 'Цель · Срок',
            'rule_type_full_ban': '🛑 Блок IP',
            'rule_type_port_ban': '🔒 Блок порта',
            'rule_type_allow_port': '🟢 Разрешён',
            'rule_type_allow_ips': '🛡 Исключение IPS',
            'rules_footer': 'Роутер • Всего активных правил: {count}'},
 'whitelist': {'whitelist_view_title': '📁 Белый список: {node_label}',
               'whitelist_empty': '<tr><td colspan="2" style="padding: 8px; color: #a6adc8; text-align: '
                                  'center;"><i>Правил в белом списке для этого узла нет. Все соединения проверяются '
                                  'стандартными правилами IPS.</i></td></tr>',
               'whitelist_type_header': 'Тип правила',
               'whitelist_value_header': 'Значение',
               'whitelist_rule_ip_port': '🌐 IP / Порт',
               'whitelist_rule_process': '⚙️ Процесс',
               'whitelist_view_all_title': '📋 Все правила белых списков Sentinel IPS',
               'whitelist_view_all_empty': '<tr><td colspan="2" style="padding: 8px; color: #bf616a; text-align: '
                                           'center;">❌ Нет настроенных правил ни для одного узла.</td></tr>',
               'global_node': '🌍 Глобально (Везде)',
               'router_node': '🔌 Роутер',
               'pve_node': '🖥️ Proxmox Host',
               'lxc_node': '📦 LXC {vmid} ({name})',
               'vm_node': '🖥️ VM {vmid} ({name})',
               'vps_node': '🌐 VPS {ip}',
               'offline_label': '{label} (офлайн)',
               'btn_show_all': '📋 Показать все правила',
               'btn_back_to_nodes': '🔙 К выбору узла',
               'btn_back_to_nodes_short': 'К узлам',
               'btn_add_ip_port': '➕ Добавить IP/Порт',
               'btn_add_proc': '➕ Добавить Процесс',
               'btn_delete_rule': '🗑️ Удалить правило',
               'btn_back_to_nodes_list': '🔙 Назад к списку узлов',
               'btn_cancel': '❌ Отмена',
               'btn_del_ip': '🗑️ IP: {item}',
               'btn_del_proc': '🗑️ Proc: {item}',
               'btn_back_to_view': '🔙 Назад к просмотру',
               'wl_crumb_root': 'Белые списки',
               'wl_crumb_all': 'Все правила',
               'wl_main_heading': 'Управление белыми списками Sentinel IPS',
               'wl_tab_all': 'Все ({count})',
               'wl_tab_active': '📌 С правилами ({count})',
               'wl_tab_workloads': '📦 LXC / VM ({count})',
               'wl_col_node': 'Узел',
               'wl_col_infra': 'Сеть и хосты',
               'wl_col_workloads': 'Контейнеры и ВМ',
               'wl_col_rules': 'Правила',
               'wl_col_action': 'Действие',
               'wl_rules_ip_only': '{ip_cnt} IP',
               'wl_rules_proc_only': '{proc_cnt} proc',
               'wl_rules_both': '{ip_cnt} IP · {proc_cnt} proc',
               'wl_open_node_inline': 'Открыть →',
               'wl_active_empty': 'Правил пока нет. Откройте вкладку «Все», чтобы выбрать узел.',
               'wl_workloads_empty': 'Контейнеры и виртуальные машины не обнаружены.',
               'wl_btn_all_rules': 'Все правила ({count})',
               'wl_btn_trusted_count': 'Доверенные LXC ({count})',
               'wl_main_footer': 'Sentinel IPS • Правил: {rules} · Активных узлов: {nodes}',
               'wl_all_heading': 'Все правила белых списков ({count})',
               'wl_all_empty_card': 'Настроенных правил пока нет. Выберите любой узел в меню белых списков, чтобы добавить IP, порт или процесс.',
               'wl_btn_open_node_inline': 'Узел →',
               'wl_btn_del_inline': 'Удалить',
               'wl_btn_del_fallback': '🗑 {item} ({node})',
               'wl_btn_undo_delete': 'Вернуть {item}',
               'wl_all_deleted_toast': '🟢 Удалено: {item} ({node})',
               'wl_all_not_found_toast': 'Правило уже удалено или не найдено',
               'wl_all_undo_expired_toast': 'Отмена больше недоступна',
               'wl_all_undo_success_toast': '✅ Восстановлено: {item}',
               'wl_all_footer': 'Sentinel IPS • Всего правил: {rules} · Узлов с правилами: {nodes}',
               'manage_title': '⚙️ <b>Управление белыми списками Sentinel IPS</b>\n'
                               '\n'
                               'Выберите узел (ноду) для просмотра и настройки правил безопасности:',
               'add_ip_port_title': '➕ <b>Добавление IP/Порта в белый список</b>\n'
                                    'Узел: {node_label}\n'
                                    '\n'
                                    'Отправьте сообщением IP-адрес или связку IP:Порт (например: <code>1.2.3.4</code> '
                                    'или <code>1.2.3.4:22</code>, или <code>1.2.3.4:*</code> для любого порта):',
               'invalid_input': 'Неверный ввод. Попробуйте еще раз или нажмите Отмена.',
               'invalid_ip_port_format': '❌ Неверный формат IP/Порта. Примеры: <code>192.168.1.100</code> или '
                                         '<code>192.168.1.100:22</code> или <code>192.168.1.100:*</code>.',
               'rule_added_success': '🟢 <b>Правило успешно добавлено!</b>\n'
                                     '\n'
                                     '📁 <b>Белый список для узла: {node_label}</b>\n'
                                     '━━━━━━━━━━━━━━━━━━━━━━━━\n',
               'allowed_ip_ports': '<b>Разрешенные IP / IP:Порты:</b>\n',
               'allowed_processes': '<b>Разрешенные процессы:</b>\n',
               'add_proc_title': '➕ <b>Добавление процесса в белый список</b>\n'
                                 'Узел: {node_label}\n'
                                 '\n'
                                 'Отправьте сообщением имя процесса (например: <code>caddy</code>, <code>nginx</code> '
                                 'или <code>sshd</code>):',
               'invalid_proc_name': '❌ Неверное имя процесса (разрешены только латинские буквы и цифры). Попробуйте '
                                    'еще раз.',
               'proc_added_success': '🟢 <b>Процесс успешно добавлен!</b>\n'
                                     '\n'
                                     '📁 <b>Белый список для узла: {node_label}</b>\n'
                                     '━━━━━━━━━━━━━━━━━━━━━━━━\n',
               'empty_whitelist_err': '❌ Белый список этого узла пуст. Нечего удалять.',
               'del_rule_title': '🗑️ <b>Удаление правил белого списка</b>\n'
                                 'Узел: {node_label}\n'
                                 '\n'
                                 'Выберите правило, которое хотите удалить:',
               'del_success_alert': '🟢 Успешно удалено: {item}',
               'cli_add_help': '❌ Использование: <code>/whitelist_add &lt;IP или IP:Port&gt; [node]</code>\n'
                               'Пример: <code>/whitelist_add 1.2.3.4:22 router</code>',
               'cli_invalid_ip_port': '❌ Неверный формат IP/Порта.',
               'cli_added_ip_port': '🟢 Добавлено <code>{val}</code> в белый список узла <b>{label}</b>.',
               'cli_rule_exists': 'ℹ️ Правило <code>{val}</code> уже существует для узла <b>{label}</b>.',
               'cli_proc_help': '❌ Использование: <code>/whitelist_process &lt;имя процесса&gt; [node]</code>\n'
                                'Пример: <code>/whitelist_process openvpn global</code>',
               'cli_invalid_proc': '❌ Неверное имя процесса.',
               'cli_added_proc': '🟢 Добавлен процесс <code>{val}</code> в белый список узла <b>{label}</b>.',
               'cli_proc_exists': 'ℹ️ Процесс <code>{val}</code> уже находится в белом списке узла <b>{label}</b>.',
               'qwl_invalid_callback': '❌ Неверный формат callback-данных.',
               'qwl_added_success': '🟢 Успешно добавлено в белый список {label}: {val}',
               'qwl_added_msg': '\n\n✅ <b>Добавлено в белый список ({label}):</b> <code>{val}</code>',
               'qwl_already_whitelisted': 'ℹ️ Уже находится в белом списке {label}.',
               'qwl_save_error': '❌ Произошла ошибка при сохранении.',
               'btn_trusted_containers': '🌐 Доверенные контейнеры',
               'trusted_menu_header': '🌐 <b>Доверенные LXC контейнеры</b>\n'
                                      '⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯\n'
                                      'Контейнерам из этого списка <b>разрешены любые исходящие порты</b> '
                                      '(для P2P, торрентов, стриминга, панелей любого типа и транзита).\n'
                                      'При этом любые попытки доступа на <b>sensitive порты</b> '
                                      '(SSH 22, БД, Proxmox 8006) продолжают строго отслеживаться и пресекаться Active IPS.\n\n',
               'trusted_active_header': '<b>Активные доверенные контейнеры:</b>\n',
               'trusted_item_line': '• {host_tag}<b>LXC {vmid}</b>{name} — <i>доверенный режим активен</i>\n',
               'trusted_panel_item_line': '• {host_tag}<b>LXC {vmid}</b>{name} — <i>системно-доверенный (панель Sentinel)</i>\n',
               'trusted_panel_note': '\n🛡 <i>Контейнеры с подключёнными панелями Sentinel являются системно-доверенными — '
                                     'их нельзя убрать из доверенных, пока панель подключена в Sentinel.</i>\n',
               'trusted_panel_remove_blocked': '🛡 {tag}LXC {vmid} является подключённой панелью Sentinel '
                                               'и не может быть убран из доверенных, пока панель активна.',
               'trusted_empty': '<i>В списке пока нет доверенных контейнеров.</i>\n',
               'btn_add_trusted': '➕ Добавить контейнер в доверенные',
               'btn_remove_trusted': '🗑 Убрать {host_tag}LXC {vmid}{name} из доверенных',
               'btn_back_short': '⬅️ Назад',
               'btn_cancel_short': '⬅️ Отмена',
               'btn_enter_vmid_manual': '✏️ Ввести VMID вручную',
               'trusted_add_title': '➕ <b>Добавить LXC контейнер в доверенные</b>\n'
                                    '⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯\n'
                                    'Выберите любой контейнер или панель из Proxmox или введите VMID вручную:\n',
               'trusted_added_menu_alert': '✅ {tag}LXC {vmid} добавлен в доверенные!',
               'trusted_add_error': 'Ошибка при добавлении контейнера',
               'trusted_enter_vmid_prompt': '✏️ <b>Введите VMID контейнера (например: <code>102</code> или <code>pve2:102</code>):</b>',
               'trusted_invalid_vmid_format': '❌ <b>Неверный формат VMID.</b> Пожалуйста, введите число '
                                              '(например: <code>102</code> или <code>pve2:102</code>).',
               'btn_to_trusted_containers': '🌐 К доверенным контейнерам',
               'trusted_added_manual_msg': '✅ <b>{tag}LXC {vmid} успешно добавлен в доверенные контейнеры!</b>\n'
                                           'Исходящие соединения на нетипичные порты больше не будут вызывать предупреждений.',
               'trusted_added_alert': '✅ {tag}LXC {vmid} добавлен в доверенные узлы (VPN/P2P)!\n'
                                      'Все порты разрешены, кроме sensitive.',
               'trusted_added_footer': '\n\n🌐 <b>{tag}LXC {vmid} переведен в доверенный режим (VPN/P2P)</b>',
               'trusted_add_alert_error': 'Ошибка при добавлении контейнера в доверенные',
               'trusted_removed_alert': '⚠️ {tag}LXC {vmid} удален из доверенных узлов. Включен строгий режим мониторинга.',
               'trusted_removed_footer': '\n\n⚠️ <b>{tag}LXC {vmid} удален из доверенных (строгий режим)</b>',
               'trusted_remove_error': 'Ошибка при удалении контейнера из доверенных',
               'qblock_invalid_format': 'Ошибка формата блокировки IP',
               'qblock_reason': 'Быстрая блокировка из алерта',
               'qblock_success_alert': '🚫 IP {ip}{host_suffix} заблокирован на 1 час (iptables DROP)',
               'qblock_success_footer': '\n\n🚫 <b>IP {ip}{host_suffix} заблокирован на 1 час (iptables DROP)</b>',
               'qblock_error': 'Ошибка при блокировке IP'}}
