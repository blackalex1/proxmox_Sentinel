# Locale bundle: network (en)

translations = {'proxy': {'proxy_switch_alert': '# ⚠️ [Proxy Monitor] Primary proxy is not responding!\n'
                                 '\n'
                                 '<blockquote>🔄 Bot has automatically switched to backup connection channel.</blockquote>\n'
                                 '\n'
                                 '| Parameter | Value |\n'
                                 '| :--- | :--- |\n'
                                 '| **❌ Primary Proxy** | `{primary_proxy}` |\n'
                                 '| **🔄 Backup Channel** | `{new_proxy}` |\n'
                                 '| **🛡 Failover Tier** | {tier_info} |\n',
           'proxy_restored_alert': '# ✅ [Proxy Monitor] Primary proxy is back online!\n'
                                   '\n'
                                   '<blockquote>🔄 Successfully reverted to primary connection.</blockquote>\n'
                                   '\n'
                                   '| Parameter | Value |\n'
                                   '| :--- | :--- |\n'
                                   '| **🔌 Connection** | `{primary_proxy}` |\n'
                                   '| **ℹ️ Status** | 🟢 Online (Primary Proxy) |\n'},
 'router': {'router_recovery_alert': '# 🚨 Security Recovery · Trusted Node Access Restored\n'
                                     '\n'
                                     '<blockquote>The bot detected that a trusted IP address (Proxmox VE host or '
                                     "administrator's phone) was blocked on the router! The block was <b>automatically "
                                     'lifted</b> by the bot.</blockquote>\n'
                                     '\n'
                                     '🌐 **Trusted IP:** `{ip}`\n'
                                     '\n'
                                     '<details>\n'
                                     '  <summary>📋 <b>Show found and removed rules</b></summary>\n'
                                     '  <pre><code>{rules_str}</code></pre>\n'
                                     '</details>',
            'router_unknown_block_alert': '# ⚠️ Router Reconciliation · Unknown Block Detected\n'
                                          '\n'
                                          '<blockquote>The bot detected blocking rules for IPs that are not in the '
                                          'temporary bans database. For synchronization, the block was automatically lifted.</blockquote>\n'
                                          '\n'
                                          '🌐 **IP Address:** `{ip}`\n'
                                          '\n'
                                          '<details>\n'
                                          '  <summary>📋 <b>Show found and removed rules</b></summary>\n'
                                          '  <pre><code>{rules_str}</code></pre>\n'
                                          '</details>',
            'router_autoblock_alert': '# 🛑 [Router Security] Device Automatically Blocked\n'
                                      '\n'
                                      '<blockquote>Violation threshold exceeded — device IP blocked on the router.</blockquote>\n'
                                      '\n'
                                      '| Parameter | Value |\n'
                                      '| :--- | :--- |\n'
                                      '| **🎯 Reason** | Violation limit reached ({threshold}+ attempts in 10 min) |\n'
                                      '| **👤 Blocked IP** | `{src_ip}` |\n'
                                      '| **🧭 Last Target** | `{dst_host}:{dst_port}` (`{proto}`) |\n'
                                      '\n'
                                      '*Sentinel Security Guard • Time: {timestamp}*',
            'router_port_alert': '# ⚠️ Router Security: {type_str} · Sensitive Port Access\n'
                                 '\n'
                                 '<blockquote>Local device accessed a protected port. Review the connection or whitelist the port.</blockquote>\n'
                                 '\n'
                                 '| Parameter | Value |\n'
                                 '| :--- | :--- |\n'
                                 '| **🔌 Protocol** | `{proto}` |\n'
                                 '| **👤 Source** | `{src_ip}:{src_port}` |\n'
                                 '| **🎯 Target** | `{dst_host}:{dst_port}` |\n'
                                 '\n'
                                 '*Sentinel Security Guard • Time: {timestamp}*',
            'btn_unblock_ip_router': '🟢 Unblock IP',
            'btn_block_ip_router': '🛑 Block IP',
            'btn_block_port_alert': '🔒 Block Port {port}',
            'btn_unblock_port_alert': '🟢 Unblock {port}/{proto}',
            'btn_allow_port_alert': '🟢 Allow {port}',
            'btn_allow_port_alert_opnsense': '🛡 Ignore {port} in IPS',
            'btn_allow_all_alert': '🌐 Allow All Ports',
            'btn_allow_all_alert_opnsense': '🛡 Ignore Ports/Alerts in Bot',
            'btn_ban_all_full': '🛑 Block Completely',
            'btn_unban_all_full': '🟢 Unblock Completely',
            'btn_ban_port_menu': '🔒 Block Port/Service',
            'btn_allow_port_menu': '🟢 Allow Port/Service',
            'btn_allow_port_menu_opnsense': '🛡 IPS Exclusions (Ports)',
            'btn_allow_all_ports': '🌐 Allow All Ports (Trusted)',
            'btn_allow_all_ports_opnsense': '🛡 Ignore Device Ports/Alerts in Bot',
            'btn_manage_bans': '🔎 Manage Restrictions ({count})',
            'btn_manage_rules': '🔎 Manage Rules ({count})',
            'btn_back_to_clients': '🔙 Back to Clients List',
            'btn_web_service': '🌐 Web Browser (80, 443)',
            'btn_ssh_service': '💻 SSH Console (22)',
            'btn_dns_service': '👥 DNS Queries (53)',
            'btn_db_service': '🗄 Databases (3306, 5432)',
            'btn_proxmox_rdp_service': '🖥 Proxmox / RDP (8006, 3389)',
            'btn_custom_port': '✏️ Enter Port Manually...',
            'btn_unban_port_action': '❌ Remove block {port}/{proto}',
            'btn_disallow_port_action': '❌ Revoke {port}/{proto}',
            'btn_disallow_port_action_opnsense': '❌ Remove Exclusion {port}/{proto}',
            'btn_unban_all_action': '🟢 Remove full block',
            'dur_1_hour': '1 hour',
            'dur_1_day': '1 day',
            'dur_1_week': '1 week',
            'dur_forever': 'Forever',
            'prompt_ban_all_duration': '⌛️ <b>Select full block duration for device {ip}:</b>',
            'prompt_ban_port_service': '🔒 <b>Select port or service to block on device {ip}:</b>',
            'prompt_ban_port_duration': '⌛️ <b>Select block duration for ports {port}/{proto} on device {ip}:</b>',
            'prompt_custom_port_input': '✏️ <b>Port restriction for device {ip}</b>\n'
                                        '\n'
                                        'Enter port number or port/protocol (e.g. <code>80</code>, '
                                        '<code>53/udp</code>, <code>8080/tcp</code>):',
            'prompt_allow_port_service': '🟢 <b>Allow Ports for Device {ip}</b>\n'
                                         '\n'
                                         'Select a service or port to permanently whitelist (traffic will not be '
                                         'blocked or trigger alerts):',
            'prompt_allow_port_service_opnsense': '🛡 <b>Router IPS Exclusions for Device {ip}</b>\n'
                                                  '\n'
                                                  'Select a port or mode to ignore in the bot (lifts bot blocks and '
                                                  'suppresses alerts <b>without modifying</b> OPNsense routing/PBR '
                                                  'or block rules):',
            'prompt_custom_allow_port_input': '🟢 <b>Allow Port for Device {ip}</b>\n'
                                              '\n'
                                              'Enter port number (1-65535) or port/proto (e.g. <code>8080</code>, '
                                              '<code>8080/tcp</code>, <code>53/udp</code> or <code>0</code> for all '
                                              'ports):',
            'prompt_custom_allow_port_input_opnsense': '🛡 <b>IPS Port Exclusion for Device {ip}</b>\n'
                                                       '\n'
                                                       'Enter port number (1-65535) or port/proto (e.g. '
                                                       '<code>8080</code>, <code>8080/tcp</code>, <code>53/udp</code> '
                                                       'or <code>0</code> to ignore all ports/alerts in the bot):',
            'active_bans_header': '🔎 <b>Active rules for device {ip}:</b>\n\n',
            'active_ban_ip_item': ' • <b>Full IP Block</b> (Expires: {expire})\n',
            'active_ban_port_item': ' • <b>Port {port}/{proto}</b> (Expires: {expire})\n',
            'active_bans_empty': 'No active rules for this device.',
            'err_session_lost': '❌ Error: session lost. Please restart with /router',
            'err_invalid_proto': '❌ Invalid protocol. Specify tcp or udp (e.g. 80/tcp or 53/udp)',
            'err_invalid_port': '❌ Port must be a number between 1 and 65535 (or 0 for all ports).',
            'action_applying_ssh': 'Applying block via SSH...',
            'action_unbanning_ssh': 'Removing block via SSH...',
            'action_unbanning_port_ssh': 'Removing port {port}/{proto} block via SSH...',
            'action_banning_port_ssh': 'Adding port block rules via SSH...',
            'action_allowing_port_ssh': 'Adding port allow rules via SSH...',
            'action_allowing_port_opnsense': 'Saving bot IPS exclusion...',
            'action_disallowing_port_ssh': 'Removing port allow rules via SSH...',
            'action_disallowing_port_opnsense': 'Removing IPS exclusion...',
            'port_blocked_success': 'Port {port}/{proto} successfully blocked!',
            'port_blocked_alert_success': '🔒 Port {port}/{proto} blocked for {ip} (1h)!',
            'port_unblocked_success': 'Port {port}/{proto} block removed!',
            'port_allowed_success': '🟢 Port {port}/{proto} allowed for {ip}!',
            'port_allowed_success_opnsense': '🛡 IPS exclusion ({port}/{proto}) enabled for {ip} (OPNsense rules unchanged)!',
            'port_disallowed_success': 'Permission for port {port}/{proto} revoked!',
            'port_disallowed_success_opnsense': 'IPS exclusion for {port}/{proto} removed!',
            'ip_blocked_successfully': '🛑 IP {ip} successfully blocked on router!',
            'ip_block_failed': '❌ Block error: {desc}',
            'ip_block_error': 'Error during block: {e}',
            'ip_unblocked_successfully': '🟢 Block from IP {ip} successfully removed!',
            'ip_unblock_failed': '❌ Unblock error: {desc}',
            'ip_unblock_error': 'Error during unblock: {e}',
            'device_blocked_text': '\n\n🛑 <b>DEVICE {ip} BLOCKED ON ROUTER!</b>',
            'invalid_data_format': 'Error: invalid data format.',
            'clients_list_empty': '⚠️ No devices found or router monitoring is disabled in configuration.',
            'clients_list_header': '🖥 <b>Router connected devices:</b>\n'
                                   'Select a device below to manage network restrictions and allowed ports.\n',
            'client_details_title': '🖥 Router Client Management',
            'col_device_name': 'Device Name',
            'col_ip': 'IP Address',
            'col_mac': 'MAC Address',
            'col_net_status': 'Network Status',
            'col_ban_status': 'Restriction Status',
            'col_allowed_ports': 'Allowed Ports',
            'col_allowed_ports_opnsense': 'IPS Exclusions',
            'allowed_ports_all': '🌐 All Ports (Trusted)',
            'allowed_ports_all_opnsense': '🛡 All Ports/Alerts Ignored in Bot',
            'allowed_ports_none': 'Default',
            'allowed_ports_none_opnsense': 'None (all ports monitored)',
            'status_active': '🟢 Active',
            'status_offline': '⚪ Offline',
            'ban_status_full': '🛑 Fully Blocked',
            'ban_status_ports': '🔒 Port Restrictions Active',
            'ban_status_none': '🟢 Access Allowed',
            'client_active_rules_footer': '🔒 Active rules count: <b>{count}</b>',
            'all_ports_label': 'All ports',
            'all_short_label': 'All',
            'reason_manual': 'Manual',
            'reason_manual_tg': 'Manual from TG',
            'reason_from_alert_tg': 'From TG alert',
            'port_allowed_footer': '\n\n🟢 <b>Port {port}/{proto} allowed for client {ip}!</b>',
            'port_allowed_footer_opnsense': '\n\n🛡 <b>IPS exclusion ({port}/{proto}) enabled for {ip} (OPNsense PBR & rules unchanged)!</b>',
            'port_blocked_footer': '\n\n🔒 <b>Port {port}/{proto} blocked for client {ip} (1h)!</b>',
            'btn_copy_ip': '📋 Copy IP',
            'alert_port_reason': 'Port {port} ({proto})',
            'err_monitor_disabled_cfg': 'Router monitoring is disabled in config',
            'err_monitor_disabled': 'Router monitoring is disabled',
            'err_ssh_timeout': 'Router command timeout ({timeout}s)',
            'err_invalid_ip': 'Invalid IP address: {err}',
            'err_invalid_ban_params': 'Invalid block parameters: {err}',
            'err_invalid_unban_params': 'Invalid unblock parameters: {err}',
            'err_invalid_allow_params': 'Invalid allow parameters: {err}',
            'err_invalid_disallow_params': 'Invalid disallow parameters: {err}',
            'desc_ban_nftables': 'Added nftables block rule (FORWARD + INPUT)',
            'desc_ban_iptables_comment': 'Added iptables block rule with comment (FORWARD + INPUT)',
            'desc_ban_iptables_plain': 'Added iptables block rule without comment (FORWARD + INPUT)',
            'desc_openwrt_err': 'OpenWrt error: {desc}',
            'desc_ban_opnsense': 'Added OPNsense block rule (alias + killed active states)',
            'desc_opnsense_err': 'OPNsense error: {desc}',
            'err_opnsense_api_required': 'OPNSENSE_API_KEY and OPNSENSE_API_SECRET are required for OPNsense port rules',
            'desc_ban_keenetic': 'Added Keenetic block rule (FORWARD + INPUT)',
            'desc_ban_generic': 'Added block rule (FORWARD + INPUT)',
            'desc_unban_failed': 'Failed to execute unblock command on router',
            'desc_unban_success': 'Block successfully removed',
            'hostname_unknown': 'Unknown',
            'desc_ban_port_nft': 'Blocked port {port}/{proto} (nftables)',
            'desc_ban_port_ipt_comment': 'Blocked port {port}/{proto} (iptables with comment)',
            'desc_ban_port_ipt_plain': 'Blocked port {port}/{proto} (iptables without comment)',
            'desc_ban_port_generic': 'Blocked port {port}/{proto}',
            'desc_ban_port_opnsense': 'Blocked port {port}/{proto} (OPNsense Filter API)',
            'desc_err_prefix': 'Error: {desc}',
            'desc_unban_port_failed': 'Failed to remove port block on router',
            'desc_unban_port_success': 'Port block successfully removed',
            'desc_allow_db_only': 'Allow rule added to database',
            'desc_allow_all_nft': 'All ports allowed (nftables)',
            'desc_allow_all_ipt_comment': 'All ports allowed (iptables with comment)',
            'desc_allow_all_ipt': 'All ports allowed (iptables)',
            'desc_allow_all_generic': 'All ports allowed',
            'desc_allow_all_opnsense': 'All ports/alerts ignored in Router IPS (OPNsense rules unchanged)',
            'desc_allow_port_nft': 'Port {port}/{proto} allowed (nftables)',
            'desc_allow_port_ipt_comment': 'Port {port}/{proto} allowed (iptables with comment)',
            'desc_allow_port_ipt': 'Port {port}/{proto} allowed (iptables)',
            'desc_allow_port_generic': 'Port {port}/{proto} allowed',
            'desc_allow_port_opnsense': 'Port {port}/{proto} ignored in Router IPS (OPNsense rules unchanged)',
            'desc_disallow_db_only': 'Allow rule removed from database',
            'desc_disallow_failed': 'Failed to revoke port permission on router',
            'desc_disallow_success': 'Port permission successfully revoked',
            'crumb_router': 'Router',
            'crumb_rules': 'Rules',
            'clients_rich_heading': 'Router Network Devices',
            'clients_tab_all': 'All ({count})',
            'clients_tab_active': 'Online ({count})',
            'clients_tab_rules': 'With Rules ({count})',
            'col_device_ip': 'Device · IP',
            'col_status_summary': 'Status',
            'col_action': 'Action',
            'btn_open_inline': 'Open →',
            'btn_remove_inline': 'Remove →',
            'badge_online': 'Online',
            'badge_offline': 'Offline',
            'badge_banned': 'Blocked',
            'badge_port_rules': 'Ports: {count}',
            'badge_trusted': 'Trusted',
            'clients_filter_empty': '<i>No devices match the selected filter.</i>',
            'clients_list_footer': '{router_type} • Online: {online} · Restricted: {blocked} · Total: {total}',
            'client_card_heading': 'Device · {name}',
            'btn_copy_short': 'Copy',
            'btn_refresh_short': 'Refresh',
            'btn_back_clients_short': '◀️ Devices',
            'btn_back_client_short': '◀️ Device',
            'client_card_footer': 'Router • Active rules & exclusions: {count}',
            'active_bans_heading': 'Rules · {ip}',
            'col_rule_type': 'Type',
            'col_rule_target': 'Target · Expires',
            'rule_type_full_ban': '🛑 Full IP Block',
            'rule_type_port_ban': '🔒 Port Block',
            'rule_type_allow_port': '🟢 Allowed Port',
            'rule_type_allow_ips': '🛡 IPS Exclusion',
            'rules_footer': 'Router • Total active rules: {count}'},
 'whitelist': {'whitelist_view_title': '📁 Whitelist: {node_label}',
               'whitelist_empty': '<tr><td colspan="2" style="padding: 8px; color: #a6adc8; text-align: center;"><i>No '
                                  'rules in the whitelist for this node. All connections are filtered by standard IPS '
                                  'rules.</i></td></tr>',
               'whitelist_type_header': 'Rule Type',
               'whitelist_value_header': 'Value',
               'whitelist_rule_ip_port': '🌐 IP / Port',
               'whitelist_rule_process': '⚙️ Process',
               'whitelist_view_all_title': '📋 All Sentinel IPS Whitelist Rules',
               'whitelist_view_all_empty': '<tr><td colspan="2" style="padding: 8px; color: #bf616a; text-align: '
                                           'center;">❌ No rules configured for any node.</td></tr>',
               'global_node': '🌍 Globally (Everywhere)',
               'router_node': '🔌 Router',
               'pve_node': '🖥️ Proxmox Host',
               'lxc_node': '📦 LXC {vmid} ({name})',
               'vm_node': '🖥️ VM {vmid} ({name})',
               'vps_node': '🌐 VPS {ip}',
               'offline_label': '{label} (offline)',
               'btn_show_all': '📋 Show All Rules',
               'btn_back_to_nodes': '🔙 Back to Nodes Selection',
               'btn_back_to_nodes_short': 'Nodes',
               'btn_add_ip_port': '➕ Add IP/Port',
               'btn_add_proc': '➕ Add Process',
               'btn_delete_rule': '🗑️ Delete Rule',
               'btn_back_to_nodes_list': '🔙 Back to Nodes List',
               'btn_cancel': '❌ Cancel',
               'btn_del_ip': '🗑️ IP: {item}',
               'btn_del_proc': '🗑️ Proc: {item}',
               'btn_back_to_view': '🔙 Back to View',
               'wl_crumb_root': 'Whitelists',
               'wl_crumb_all': 'All Rules',
               'wl_main_heading': 'Sentinel IPS Whitelists Management',
               'wl_tab_all': 'All ({count})',
               'wl_tab_active': '📌 With Rules ({count})',
               'wl_tab_workloads': '📦 LXC / VM ({count})',
               'wl_col_node': 'Node',
               'wl_col_infra': 'Network & Hosts',
               'wl_col_workloads': 'Containers & VMs',
               'wl_col_rules': 'Rules',
               'wl_col_action': 'Action',
               'wl_rules_ip_only': '{ip_cnt} IP',
               'wl_rules_proc_only': '{proc_cnt} proc',
               'wl_rules_both': '{ip_cnt} IP · {proc_cnt} proc',
               'wl_open_node_inline': 'Open →',
               'wl_active_empty': 'No rules configured yet. Switch to "All" tab to pick a node.',
               'wl_workloads_empty': 'No containers or virtual machines detected.',
               'wl_btn_all_rules': 'All Rules ({count})',
               'wl_btn_trusted_count': 'Trusted LXC ({count})',
               'wl_main_footer': 'Sentinel IPS • Rules: {rules} · Nodes with rules: {nodes}',
               'wl_all_heading': 'All Whitelist Rules ({count})',
               'wl_all_empty_card': 'No whitelist rules configured yet. Pick any node in Whitelists menu to allow an IP, port, or process.',
               'wl_btn_open_node_inline': 'Node →',
               'wl_btn_del_inline': 'Delete',
               'wl_btn_del_fallback': '🗑 {item} ({node})',
               'wl_btn_undo_delete': 'Restore {item}',
               'wl_all_deleted_toast': '🟢 Deleted: {item} ({node})',
               'wl_all_not_found_toast': 'Rule already deleted or not found',
               'wl_all_undo_expired_toast': 'Undo is no longer available',
               'wl_all_undo_success_toast': '✅ Restored: {item}',
               'wl_all_footer': 'Sentinel IPS • Total rules: {rules} · Nodes with rules: {nodes}',
               'manage_title': '⚙️ <b>Sentinel IPS Whitelists Management</b>\n'
                               '\n'
                               'Select a node to view and configure security rules:',
               'add_ip_port_title': '➕ <b>Add IP/Port to Whitelist</b>\n'
                                    'Node: {node_label}\n'
                                    '\n'
                                    'Send a message containing the IP address or IP:Port combination (for example: '
                                    '<code>1.2.3.4</code>, <code>1.2.3.4:22</code>, or <code>1.2.3.4:*</code> for any '
                                    'port):',
               'invalid_input': 'Invalid input. Please try again or press Cancel.',
               'invalid_ip_port_format': '❌ Invalid IP/Port format. Examples: <code>192.168.1.100</code>, '
                                         '<code>192.168.1.100:22</code>, or <code>192.168.1.100:*</code>.',
               'rule_added_success': '🟢 <b>Rule successfully added!</b>\n'
                                     '\n'
                                     '📁 <b>Whitelist for node: {node_label}</b>\n'
                                     '━━━━━━━━━━━━━━━━━━━━━━━━\n',
               'allowed_ip_ports': '<b>Allowed IPs / IP:Ports:</b>\n',
               'allowed_processes': '<b>Allowed Processes:</b>\n',
               'add_proc_title': '➕ <b>Add Process to Whitelist</b>\n'
                                 'Node: {node_label}\n'
                                 '\n'
                                 'Send a message containing the process name (for example: <code>caddy</code>, '
                                 '<code>nginx</code>, or <code>sshd</code>):',
               'invalid_proc_name': '❌ Invalid process name (only alphanumeric characters are allowed). Please try '
                                    'again.',
               'proc_added_success': '🟢 <b>Process successfully added!</b>\n'
                                     '\n'
                                     '📁 <b>Whitelist for node: {node_label}</b>\n'
                                     '━━━━━━━━━━━━━━━━━━━━━━━━\n',
               'empty_whitelist_err': '❌ Whitelist of this node is empty. Nothing to delete.',
               'del_rule_title': '🗑️ <b>Deleting Whitelist Rules</b>\n'
                                 'Node: {node_label}\n'
                                 '\n'
                                 'Select the rule you want to delete:',
               'del_success_alert': '🟢 Successfully deleted: {item}',
               'cli_add_help': '❌ Usage: <code>/whitelist_add &lt;IP or IP:Port&gt; [node]</code>\n'
                               'Example: <code>/whitelist_add 1.2.3.4:22 router</code>',
               'cli_invalid_ip_port': '❌ Invalid IP/Port format.',
               'cli_added_ip_port': '🟢 Added <code>{val}</code> to the whitelist of node <b>{label}</b>.',
               'cli_rule_exists': 'ℹ️ Rule <code>{val}</code> already exists for node <b>{label}</b>.',
               'cli_proc_help': '❌ Usage: <code>/whitelist_process &lt;process name&gt; [node]</code>\n'
                                'Example: <code>/whitelist_process openvpn global</code>',
               'cli_invalid_proc': '❌ Invalid process name.',
               'cli_added_proc': '🟢 Added process <code>{val}</code> to the whitelist of node <b>{label}</b>.',
               'cli_proc_exists': 'ℹ️ Process <code>{val}</code> already exists in the whitelist of node '
                                  '<b>{label}</b>.',
               'qwl_invalid_callback': '❌ Invalid callback data format.',
               'qwl_added_success': '🟢 Successfully added to whitelist {label}: {val}',
               'qwl_added_msg': '\n\n✅ <b>Added to whitelist ({label}):</b> <code>{val}</code>',
               'qwl_already_whitelisted': 'ℹ️ Already exists in the whitelist of {label}.',
               'qwl_save_error': '❌ An error occurred during saving.',
               'btn_trusted_containers': '🌐 Trusted Containers',
               'trusted_menu_header': '🌐 <b>Trusted LXC Containers</b>\n'
                                      '⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯\n'
                                      'Containers in this list are <b>allowed any outbound ports</b> '
                                      '(for P2P, torrents, streaming, panels, and transit).\n'
                                      'At the same time, any attempts to access <b>sensitive ports</b> '
                                      '(SSH 22, DBs, Proxmox 8006) continue to be strictly monitored and blocked by Active IPS.\n\n',
               'trusted_active_header': '<b>Active trusted containers:</b>\n',
               'trusted_item_line': '• {host_tag}<b>LXC {vmid}</b>{name} — <i>trusted mode active</i>\n',
               'trusted_panel_item_line': '• {host_tag}<b>LXC {vmid}</b>{name} — <i>system-trusted (Sentinel panel)</i>\n',
               'trusted_panel_note': '\n🛡 <i>LXC containers hosting connected Sentinel panels are system-trusted and '
                                     'cannot be removed while the panel is connected in Sentinel.</i>\n',
               'trusted_panel_remove_blocked': '🛡 {tag}LXC {vmid} hosts a connected Sentinel panel '
                                               'and cannot be removed from trusted while the panel is active.',
               'trusted_empty': '<i>There are no trusted containers in the list yet.</i>\n',
               'btn_add_trusted': '➕ Add Trusted Container',
               'btn_remove_trusted': '🗑 Remove {host_tag}LXC {vmid}{name} from trusted',
               'btn_back_short': '⬅️ Back',
               'btn_cancel_short': '⬅️ Cancel',
               'btn_enter_vmid_manual': '✏️ Enter VMID Manually',
               'trusted_add_title': '➕ <b>Add LXC Container to Trusted</b>\n'
                                    '⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯\n'
                                    'Select any container or panel from Proxmox or enter VMID manually:\n',
               'trusted_added_menu_alert': '✅ {tag}LXC {vmid} added to trusted!',
               'trusted_add_error': 'Error adding container',
               'trusted_enter_vmid_prompt': '✏️ <b>Enter container VMID (e.g., <code>102</code> or <code>pve2:102</code>):</b>',
               'trusted_invalid_vmid_format': '❌ <b>Invalid VMID format.</b> Please enter a number '
                                              '(e.g., <code>102</code> or <code>pve2:102</code>).',
               'btn_to_trusted_containers': '🌐 To Trusted Containers',
               'trusted_added_manual_msg': '✅ <b>{tag}LXC {vmid} successfully added to trusted containers!</b>\n'
                                           'Outbound connections to unusual ports will no longer trigger warnings.',
               'trusted_added_alert': '✅ {tag}LXC {vmid} added to trusted nodes (VPN/P2P)!\n'
                                      'All ports allowed except sensitive ones.',
               'trusted_added_footer': '\n\n🌐 <b>{tag}LXC {vmid} switched to trusted mode (VPN/P2P)</b>',
               'trusted_add_alert_error': 'Error adding container to trusted',
               'trusted_removed_alert': '⚠️ {tag}LXC {vmid} removed from trusted nodes. Strict monitoring mode enabled.',
               'trusted_removed_footer': '\n\n⚠️ <b>{tag}LXC {vmid} removed from trusted (strict mode)</b>',
               'trusted_remove_error': 'Error removing container from trusted',
               'qblock_invalid_format': 'Invalid IP block format',
               'qblock_reason': 'Quick block from alert',
               'qblock_success_alert': '🚫 IP {ip}{host_suffix} blocked for 1 hour (iptables DROP)',
               'qblock_success_footer': '\n\n🚫 <b>IP {ip}{host_suffix} blocked for 1 hour (iptables DROP)</b>',
               'qblock_error': 'Error blocking IP'}}
