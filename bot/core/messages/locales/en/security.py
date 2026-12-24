# Locale bundle: security (en)

translations = {'auth': {'vps_ssh_login_alert': '# 🖥️ VPS SSH Security: {ip}\n'
                                 '---\n'
                                 '\n'
                                 '### 🟢 Successful SSH Login!\n'
                                 '\n'
                                 '| Parameter | Value |\n'
                                 '| :--- | :--- |\n'
                                 '| **👤 User** | `{username}` |\n'
                                 '| **🌐 IP Address** | `{client_ip}` |\n'
                                 '{geo_row}| **🔑 Method** | `{auth_method}`{key_info} |\n'
                                 '\n'
                                 '{security_aside}\n'
                                 '<details>\n'
                                 '  <summary>🔍 <b>Show Login Log</b></summary>\n'
                                 '  <pre><code>{raw_line}</code></pre>\n'
                                 '</details>',
          'pve_web_login_alert': '# 🖥 Web GUI Access\n'
                                 '---\n'
                                 '\n'
                                 '### 🟢 Successful Proxmox Web GUI Login!\n'
                                 '\n'
                                 '| Parameter | Value |\n'
                                 '| :--- | :--- |\n'
                                 '| **📦 Target** | {target_str} |\n'
                                 '| **👤 User** | `{user}` |\n'
                                 '| **🌐 IP Address** | `WEB_GUI` |\n'
                                 '\n'
                                 '<details>\n'
                                 '  <summary>🔍 <b>Show Login Log</b></summary>\n'
                                 '  <pre><code>{line}</code></pre>\n'
                                 '</details>',
          'pve_web_fail_alert': '# 🖥 Web GUI Alert\n'
                                '---\n'
                                '\n'
                                '### ❌ AUTHENTICATION FAILED in Proxmox Web GUI!\n'
                                '\n'
                                '| Parameter | Value |\n'
                                '| :--- | :--- |\n'
                                '| **📦 Target** | {target_str} |\n'
                                '| **👤 Login Attempt As** | `{user}` |\n'
                                '| **🌐 IP Address** | `{ip}` |\n'
                                '{geo_row}| **📝 Reason** | `{reason}` |\n'
                                '\n'
                                '<details>\n'
                                '  <summary>🔍 <b>Show Error Log</b></summary>\n'
                                '  <pre><code>{line}</code></pre>\n'
                                '</details>',
          'ssh_login_alert': '# {emoji_str} SSH Access Report\n'
                             '---\n'
                             '\n'
                             '### 🟢 {title_str}\n'
                             '\n'
                             '| Parameter | Value |\n'
                             '| :--- | :--- |\n'
                             '| **📦 Target** | {target_str} |\n'
                             '| **👤 User** | `{user}` |\n'
                             '| **🌐 IP Address** | `{ip}` |\n'
                             '{geo_row}| **🔑 Method** | `{method}` |\n'
                             '{key_row}\n'
                             '<details>\n'
                             '  <summary>🔍 <b>Show Login Log</b></summary>\n'
                             '  <pre><code>{line}</code></pre>\n'
                             '</details>',
          'ssh_fail_alert': '# {emoji_str} SSH Auth Alert\n'
                            '---\n'
                            '\n'
                            '### ❌ {title_str}\n'
                            '\n'
                            '| Parameter | Value |\n'
                            '| :--- | :--- |\n'
                            '| **📦 Target** | {target_str} |\n'
                            '| **👤 Attempted User** | `{user}` |\n'
                            '| **🌐 IP Address** | `{ip}` |\n'
                            '{geo_row}| **🔑 Method** | `{method_ru}` |\n'
                            '\n'
                            '<details>\n'
                            '  <summary>🔍 <b>Show Error Log</b></summary>\n'
                            '  <pre><code>{line}</code></pre>\n'
                            '</details>',
          'sudo_title_host': 'SUDO Command Executed on Host!',
          'sudo_title_lxc': 'SUDO Command Executed in LXC!',
          'sudo_title_vps': 'SUDO Command Executed on VPS!',
          'sudo_title_denied_host': 'Denied SUDO Attempt on Host ({reason})!',
          'sudo_title_denied_lxc': 'Denied SUDO Attempt in LXC ({reason})!',
          'sudo_title_denied_vps': 'Denied SUDO Attempt on VPS ({reason})!',
          'sudo_alert': '# {emoji_str} Privileged Execution\n'
                        '---\n'
                        '\n'
                        '### 💻 {title_str}\n'
                        '\n'
                        '| Parameter | Value |\n'
                        '| :--- | :--- |\n'
                        '| **📦 Target** | {target_str} |\n'
                        '| **👤 User** | `{user}` (as `{run_as}`) |\n'
                        '| **💻 Command** | `{command}` |\n'
                        '\n'
                        '<details>\n'
                        '  <summary>🔍 <b>Show Execution Log</b></summary>\n'
                        '  <pre><code>{line}</code></pre>\n'
                        '</details>',
          'ssh_close_alert': '# 🚪 SSH Session Close\n'
                             '---\n'
                             '\n'
                             '### 🚪 SSH session closed\n'
                             '\n'
                             '| Parameter | Value |\n'
                             '| :--- | :--- |\n'
                             '| **📦 Target** | {target_str} |\n'
                             '| **👤 User** | `{user}` |\n'
                             '{ip_row}\n'
                             '<details>\n'
                             '  <summary>🔍 <b>Show Close Log</b></summary>\n'
                             '  <pre><code>{line}</code></pre>\n'
                             '</details>',
          'geo_label': '**🗺️ Geo**',
          'isp_label': '**🏢 ISP**',
          'vps_ssh_key_info': ' (Key: `{key_val}`)',
          'ssh_key_row': '| **🔑 Key Used** | `{fingerprint}` |\n',
          'ssh_ip_row': '| **🌐 IP Address** | `{ip}` |\n',
          'host_word': 'Host',
          'host_pve_default': 'Proxmox VE Host',
          'hist_pve_web_login': 'Proxmox VE Web GUI login',
          'hist_pve_web_fail': 'Web GUI error: {reason}',
          'hist_ssh_login_port': 'Login via {auth_method} (port {port})',
          'hist_ssh_login_key': 'Login via {auth_method} (key: {key_name})',
          'hist_ssh_login_method': 'Login via {auth_method}',
          'hist_ssh_fail_port': '{method} (port {port})',
          'hist_ssh_close_port': 'SSH connection closed (port {port})',
          'hist_ssh_close_user': 'SSH session closed for {user}',
          'hist_ssh_bad_creds': 'Invalid password or SSH key',
          'ssh_login_title_host': 'Successful SSH login on Host!',
          'ssh_login_title_lxc': 'Successful SSH login in LXC!',
          'ssh_fail_title_host': 'SSH AUTHENTICATION ERROR on Host!',
          'ssh_fail_title_lxc': 'AUTHENTICATION ERROR in LXC!',
          'ssh_fail_method_password': 'Invalid password',
          'ssh_fail_method_key': 'Invalid SSH key',
          'service_key_leak_warning': '⚠️ <b>CRITICAL THREAT!</b> Login using service SSH key from an '
                                      'unauthorized IP! Possible private key leak.',
          'service_key_compromise_warning': '⚠️ <b>CRITICAL THREAT!</b> Login using service SSH key from bot IP '
                                            'by an external process. High risk of host/container compromise!',
          'btn_drop_ssh_session': '🔴 Terminate SSH Session',
          'btn_ban_ssh_key': '🔴 Ban SSH Key',
          'btn_copy_ip': '📋 Copy IP',
          'btn_copy_key': '📋 Copy Key',
          'err_msg_unavailable': 'Error: message unavailable.',
          'err_invalid_cb': 'Invalid callback data format.',
          'err_process_request': 'Error processing request.',
          'err_invalid_lxc_id': 'Invalid LXC ID.',
          'err_ssh_exec': 'SSH command execution error',
          'err_ssh_server_not_found': 'Server {target} not found in settings.',
          'err_ssh_timeout': 'Timeout after {seconds}s',
          'ssh_drop_already_closed_alert': 'Session is already closed or not found.',
          'ssh_drop_already_closed_status': '🔒 Session was already closed or not found',
          'ssh_drop_success_alert': 'SSH session successfully terminated!',
          'ssh_drop_success_status': '❌ SSH session terminated by user via Telegram',
          'ssh_drop_failed_alert': 'Failed to terminate session: {error}',
          'ssh_key_cache_expired': 'Could not find key fingerprint (cache expired).',
          'ssh_key_not_found_authkeys': 'Key not found in authorized_keys.',
          'err_ban_script_exec': 'Key ban script execution error',
          'ssh_key_banned_alert': 'SSH key successfully banned and removed!',
          'ssh_key_banned_status': '🚫 SSH key (...{short_fp}) removed from authorized_keys and session terminated',
          'ssh_key_ban_failed_alert': 'Failed to ban key: {error}'},
 'ban_center': {'ban_center_title': '🛑 Sentinel IPS Ban Center',
                'ban_center_empty': '<tr><td colspan="4" style="padding: 8px; color: #a6adc8; text-align: '
                                    'center;"><i>No active blocks in the system.<br/>All network activity is monitored '
                                    'by the Active IPS Engine.</i></td></tr>',
                'active_bans_header': '👤 Active Temporary IP Blocks',
                'banned_keys_header': '🔑 Banned SSH Keys',
                'banned_login_ips_header': '🛡 Failed Login Blocks',
                'banned_panel_clients_header': '🚫 Banned Panel Clients',
                'col_panel': 'Panel',
                'col_client': 'Client',
                'col_inbound': 'Inbound',
                'col_ip': 'IP Address',
                'col_node': 'Node',
                'col_reason': 'Reason',
                'col_expires': 'Expires',
                'col_user': 'User',
                'col_banned_at': 'Banned At',
                'reason_manual': 'Manual',
                'reason_2fa_blocked': '2FA Block (Login)',
                'remaining_hours': '{hours}h {minutes}m',
                'remaining_minutes': '{minutes}m {seconds}s',
                'remaining_unknown': 'Unknown',
                'btn_unban_ip': '🔓 Unblock {ip}',
                'btn_unban_key': '🔓 Restore key (...{fp})',
                'btn_unban_pclient': '🔓 Unban {email}',
                'load_err': '❌ Error loading Ban Center.',
                'open_err': '❌ Error opening Ban Center.',
                'invalid_callback_err': '❌ Error: Invalid callback format.',
                'unban_in_progress': '⏳ Removing block...',
                'vps_not_found_err': 'VPS with IP {ip} was not found in settings',
                'unban_success_alert': '🟢 Block on IP {ip} successfully removed!',
                'unban_failed_alert': '❌ Error removing block: {desc}',
                'key_not_found_err': '❌ Error: Key not found in DB or already restored.',
                'restore_key_in_progress': '⏳ Restoring key...',
                'invalid_lxc_id_err': 'Invalid LXC ID.',
                'restore_key_success_alert': '🟢 SSH key successfully restored!',
                'restore_key_failed_alert': '❌ Error restoring key: {desc}',
                'pclient_unban_in_progress': '⏳ Unbanning client {email}...',
                'pclient_unban_success_alert': '🟢 Client {email} successfully unbanned on panel {panel_name}!',
                'pclient_unban_failed_alert': '❌ Error unbanning client {email}: {desc}',
                'unban_login_ip_help': '🟢 <b>Unban Login IP:</b>\nUse command: <code>/unban_login_ip &lt;ip&gt;</code>',
                'unban_login_ip_in_progress': '⏳ Unbanning IP <code>{ip}</code> on all panels...',
                'unban_login_ip_success_item': '  • {name}: 🟢 Unbanned',
                'unban_login_ip_failed_item': '  • {name}: 🔴 Error ({error})',
                'unban_login_ip_success': '✅ <b>IP <code>{ip}</code> unban results:</b>\n{details}',
                'unban_login_ip_failed': '❌ <b>Failed to unban IP <code>{ip}</code>:</b>\n{details}',
                'duration_forever': 'Forever',
                'reason_port_ban': 'Port block',
                'reason_2fa_or_settings': '2FA block or settings',
                'status_blocked': 'Blocked',
                'panel_not_found_named': 'Panel {panel_key} not found'},
 'threats': {'title': '⚡ Sentinel IPS Security Incident Log',
             'empty': 'No security incidents recorded. System running normally.',
             'col_time': '📅 Time',
             'col_ip': '🌐 Attack IP',
             'col_user': '👤 User',
             'col_reaction': '⚡ Reaction'},
 'traffic': {'ips_investigation_success_alert': '# ✅ IPS Investigation Done — Violator Found\n'
                                                '\n'
                                                '<blockquote>✨ All other tunnel users are back online!</blockquote>\n'
                                                '\n'
                                                '| Parameter | Value |\n'
                                                '| :--- | :--- |\n'
                                                '| **👤 Violator** | `{xray_client}` (Blocked) |\n'
                                                '| **🔓 Transit Tunnel** | `{tunnel_email}` (Active) |\n'
                                                '| **🌐 Attack Route** | `{target_panel_name}` → `{tunnel_email}` → '
                                                '`{server_ip}` → `{dst_ip}:{dpt}` |\n'
                                                '\n'
                                                '<details>\n'
                                                '  <summary>📋 <b>Show global block details of the '
                                                'violator</b></summary>\n'
                                                '  <pre><code>{block_details_str}</code></pre>\n'
                                                '</details>\n'
                                                '\n'
                                                '<details>\n'
                                                '  <summary>📋 <b>Show status of the transit tunnel</b></summary>\n'
                                                '  <pre><code>{unblock_details_str}</code></pre>\n'
                                                '</details>\n'
                                                '\n'
                                                '*Sentinel Security Guard • Time: {timestamp}*',
             'ips_investigation_failed_alert': '# ⚠️ IPS Investigation Failed — Violator Not Detected\n'
                                               '\n'
                                               '<blockquote>Tunnel kept in ban until manual log inspection.</blockquote>\n'
                                               '\n'
                                               '| Parameter | Value |\n'
                                               '| :--- | :--- |\n'
                                               '| **🚨 Tunnel Status** | `{tunnel_email}` (Left in ban) |\n'
                                               '| **🎯 Attack Target** | `{dst_ip}:{dpt}` |\n'
                                               '\n'
                                               '<details>\n'
                                               '  <summary>🔍 <b>Show gathered log fragments</b></summary>\n'
                                               '  <pre><code>{logs_text}</code></pre>\n'
                                               '</details>\n'
                                               '\n'
                                               '*Sentinel Security Guard • Time: {timestamp}*',
             'ips_sensitive_access_alert': '# 🚨 Traffic Security Alert · Ingress Access to Sensitive Port\n'
                                           '\n'
                                           '<blockquote>⚠️ External connection attempt to a protected VPS port detected.</blockquote>\n'
                                           '\n'
                                           '| Parameter | Value |\n'
                                           '| :--- | :--- |\n'
                                           '| **🌐 VPS Server** | `{server_ip}` |\n'
                                           '| **🔌 Protocol** | `{proto}` |\n'
                                           '| **👤 Source** | `{src}:{spt}` |\n'
                                           '| **🎯 Target** | `{dst}:{dpt}` |\n'
                                           '\n'
                                           '*Sentinel Security Guard • Time: {timestamp}*',
             'ips_hysteria_attack_alert': '# 🚨 [VPS Traffic IPS] Hysteria Tunnel Attack Detected\n'
                                          '\n'
                                          '<blockquote>Tunnel has been temporarily banned pending review or expiration.</blockquote>\n'
                                          '\n'
                                          '| Parameter | Value |\n'
                                          '| :--- | :--- |\n'
                                          '| **🌐 VPS Server** | `{server_ip}` |\n'
                                          '| **🔥 Temporary Ban** | `{email}` |\n'
                                          '| **🔌 Protocol** | `{proto}` |\n'
                                          '| **👤 Source** | `{src}:{spt}` |\n'
                                          '| **🎯 Target** | `{dst}:{dpt}` |\n'
                                          '\n'
                                          '<details>\n'
                                          '  <summary>📋 <b>Show tunnel block status</b></summary>\n'
                                          '  <pre><code>{block_details_str}</code></pre>\n'
                                          '</details>\n'
                                          '\n'
                                          '*Sentinel Security Guard • Time: {timestamp}*',
             'ips_xray_attack_alert': '# 🚨 [VPS Traffic IPS] Network Attack Blocked (Xray)\n'
                                      '\n'
                                      '<blockquote>Offending client account has been automatically disabled across panels.</blockquote>\n'
                                      '\n'
                                      '| Parameter | Value |\n'
                                      '| :--- | :--- |\n'
                                      '| **🌐 VPS Server** | `{server_ip}` |\n'
                                      '| **👤 Violator (Xray)** | `{email}`{inbound_display} |\n'
                                      '| **🔌 Protocol** | `{proto}` |\n'
                                      '| **👤 Source** | `{src}:{spt}`{proc_info} |\n'
                                      '| **🎯 Target** | `{dst}:{dpt}` |\n'
                                      '\n'
                                      '<details>\n'
                                      '  <summary>🚨 <b>Show auto-block status of the violator account</b></summary>\n'
                                      '  <pre><code>{block_details_str}</code></pre>\n'
                                      '</details>\n'
                                      '\n'
                                      '*Sentinel Security Guard • Time: {timestamp}*',
             'ips_whitelisted_alert': '# ℹ️ [VPS Traffic] Connection Allowed\n'
                                      '\n'
                                      '| Parameter | Value |\n'
                                      '| :--- | :--- |\n'
                                      '| **🌐 VPS Server** | `{server_ip}` |\n'
                                      '| **📁 Process** | `{proc_name}` |\n'
                                      '| **🔌 Protocol** | `{proto}` |\n'
                                      '| **👤 Source** | `{src}:{spt}` |\n'
                                      '| **🎯 Target** | `{dst}:{dpt}` |\n'
                                      '\n'
                                      '*Sentinel Security Guard • Time: {timestamp}*',
             'ips_process_killed_alert': '# 🚨 [VPS Traffic IPS] Network Attack Blocked (kill -9)\n'
                                         '\n'
                                         '| Parameter | Value |\n'
                                         '| :--- | :--- |\n'
                                         '| **🌐 VPS Server** | `{server_ip}` |\n'
                                         '| **🔥 Action** | **Process terminated (kill -9)** |\n'
                                         '| **📁 Process** | `{proc_name}` (PID: `{killed_pid}`) |\n'
                                         '| **🔌 Protocol** | `{proto}` |\n'
                                         '| **👤 Source** | `{src}:{spt}` |\n'
                                         '| **🎯 Target** | `{dst}:{dpt}` |\n'
                                         '\n'
                                         '*Sentinel Security Guard • Time: {timestamp}*',
             'ips_process_warning_alert': '# ⚠️ [VPS Traffic Warning] Outgoing Connection to Sensitive Port\n'
                                          '\n'
                                          '<blockquote>⚠️ An outgoing connection to a sensitive port was detected on the VPS. Review or whitelist trusted targets.</blockquote>\n'
                                          '\n'
                                          '| Parameter | Value |\n'
                                          '| :--- | :--- |\n'
                                          '| **🌐 VPS Server** | `{server_ip}` |\n'
                                          '| **📁 Process** | `{proc_display}` |\n'
                                          '| **🔌 Protocol** | `{proto}` |\n'
                                          '| **👤 Source** | `{src}:{spt}` |\n'
                                          '| **🎯 Target** | `{dst}:{dpt}` |\n'
                                          '\n'
                                          '*Sentinel Security Guard • Time: {timestamp}*',
             'ips_vps_suspicious_alert': '# ⚠️ [VPS Traffic Warning] Suspicious Network Activity\n'
                                         '\n'
                                         '<blockquote>{desc}</blockquote>\n'
                                         '\n'
                                         '| Parameter | Value |\n'
                                         '| :--- | :--- |\n'
                                         '| **🌐 VPS Server** | `{server_ip}` |\n'
                                         '| **🏷️ Threat** | {label} |\n'
                                         '| **🧭 Direction** | `{direction}` |\n'
                                         '| **🔌 Protocol** | `{proto}` |\n'
                                         '| **👤 Source** | `{src}:{spt}` |\n'
                                         '| **🎯 Destination** | `{dst}:{dpt}` |\n'
                                         '\n'
                                         '*Sentinel Security Guard • Time: {timestamp}*',
             'local_traffic_alert': '# {clean_h1} · LXC {vmid} ({container_name})\n'
                                    '\n'
                                    '{desc_blockquote}\n'
                                    '\n'
                                    '| Parameter | Value |\n'
                                    '| :--- | :--- |\n'
                                    '| **📦 Container** | {vmid} (`{container_name}`) |\n'
                                    '| **🏷️ Threat** | {label} |\n'
                                    '| **🔌 Protocol** | `{proto}` |\n'
                                    '| **🧭 Direction** | {direction_text} |\n'
                                    '| **👤 Source** | `{src}:{spt}` |\n'
                                    '| **🎯 Destination** | `{dst}:{dpt}` |\n'
                                    '{vpn_ip_row}{vpn_client_row}{vpn_inbound_row}\n'
                                    '\n'
                                    '{block_details_block}\n'
                                    '\n'
                                    '*Sentinel Security Guard • Time: {timestamp}*',
             'local_h1_allowed': 'ℹ️ Connection Allowed',
             'local_h1_blocked': '🚨 Attack Blocked',
             'local_h1_critical': '🚨 Critical Threat',
             'local_h1_warning': '⚠️ Suspicious Activity',
             'local_h1_default': '⚠️ Traffic Alert',
             'local_direction_in': 'INBOUND',
             'local_direction_out': 'OUTBOUND',
             'local_real_ip': '| **👤 Real IP** | `{real_client_ip}` |\n',
             'local_vpn_client': '| **👤 VPN Client** | `{xray_client_email}` |\n',
             'local_vpn_inbound': '| **🔌 VPN Inbound** | `{inbound_tag}` |\n',
             'local_block_status': '\n'
                                   '<details>\n'
                                   '  <summary>🚨 <b>Show auto-block status of the account</b></summary>\n'
                                   '  <pre><code>{block_details_str}</code></pre>\n'
                                   '</details>',
             'proc_info_tmpl': ' (Process: `{proc_name}`)',
             'proc_unknown': 'Unknown',
             'bot_traffic_label': '🟢 Bot service traffic',
             'bot_traffic_desc': 'Legitimate bot service traffic (proxy check/reconciliation/conntrack/SSH)',
             'local_storm_alert': '# 🌊 Network Activity Storm · LXC {vmid} ({container_name})\n'
                                  '\n'
                                  '<blockquote>Massive outbound traffic to unusual ports detected. '
                                  'Individual alerts are muted for 30 seconds to prevent chat flood.</blockquote>\n'
                                  '\n'
                                  '| Parameter | Value |\n'
                                  '| :--- | :--- |\n'
                                  '| **📦 Container** | {vmid} (`{container_name}`) |\n'
                                  '| **🔕 Mitigation** | 30s anti-flood mute |\n'
                                  '| **💡 Tip** | Trust the LXC if this is expected VPN/P2P traffic |\n'
                                  '\n'
                                  '*Sentinel Anti-Spam Shield*',
             'local_title_allowed': 'ℹ️ <b>[Local Traffic IPS] Allowed Connection</b>',
             'local_desc_allowed': 'ℹ️ <b>Connection allowed because process is in the IPS whitelist. '
                                   'No block applied.</b>\n\n📁 Process: <code>{proc_name}</code>\n\n{desc}',
             'local_title_blocked': '🚨 <b>[Local Traffic IPS] Attack Blocked!</b>',
             'local_desc_killed': '🔥 <b>Process automatically terminated (kill -9)!</b>\n\n'
                                  '📁 Process: <code>{proc_name}</code> (PID: <code>{killed_pid}</code>)\n\n{desc}',
             'local_title_critical': '🚨 <b>CRITICAL THREAT IN LXC!</b>',
             'local_title_warning': '⚠️ <b>SUSPICIOUS ACTIVITY IN LXC!</b>',
             'local_desc_real_ip_suffix': ' (Real VPN client IP: {real_client_ip})',
             'local_desc_client_suffix': ' (Client: {client_email})',
             'local_desc_autoblock_suffix': ' [ACCOUNT AUTO-BLOCKED AND SESSION TERMINATED]',
             'btn_allow_ip_everywhere': '🟢 Allow IP Everywhere',
             'btn_allow_ip_lxc': '🟢 Whitelist LXC {vmid}{host_suffix}',
             'btn_allow_ipport_everywhere': '🛡️ IP:Port ({port}) Everywhere',
             'btn_allow_ipport_lxc': '🛡️ Whitelist LXC {vmid}{host_suffix}',
             'btn_block_ip_1h': '🔴 Block IP',
             'btn_copy_ip': '📋 Copy IP',
             'btn_trust_lxc': '🌐 Trust LXC {vmid}{host_suffix}',
             'btn_untrust_lxc': '🚫 Untrust LXC {vmid}{host_suffix}',
             'btn_open_bans': '🛑 Ban Center',
             'btn_open_whitelist': '⚙️ Whitelists',
             'btn_open_lxc_wl': '🔒 LXC {vmid} Rules',
             'btn_open_status': '📊 System Status',
             'remote_tunnel_active': '🟢 Tunnel active',
             'remote_logs_lxc_header': '\n<b>Logs ({panel_name}):</b>\n<code>{logs}</code>\n',
             'remote_logs_hysteria_header': '\n<b>Hysteria Logs (VPS {ip}):</b>\n<code>{logs}</code>\n',
             'remote_logs_empty': '<i>(Could not collect log fragments)</i>',
             'btn_unban_tunnel': '🔓 Unblock Tunnel',
             'remote_proc_info': ' (Process: <code>{proc_name}</code>, PID: <code>{killed_pid}</code>)',
             'remote_transit_active': '• {ip}: 🟢 Transit channel ({tunnel}) active for all other clients',
             'remote_tunnel_frozen': '• {target}: Temporary tunnel freeze',
             'firewall_invalid_ip': 'Invalid IP address: {ip}',
             'firewall_local_unban_failed': 'Failed to remove block rule on Proxmox host',
             'firewall_local_unban_success': 'Block removed on Proxmox host',
             'firewall_remote_unban_success': 'Block removed on VPS {ip}',
             'firewall_default_reason': 'Manual',
             'geoip_local_network': 'Local Network',
             'geoip_unknown': 'Unknown',
             'core_unknown_activity_label': 'Unknown activity',
             'core_unknown_activity_desc': 'Failed to classify network activity'}}
