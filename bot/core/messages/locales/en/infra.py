# Locale bundle: infra (en)

translations = {'ansible': {'missing_dir': '🛠 <b>Ansible Control:</b>\n'
                            '❌ Folder <code>{playbooks_dir}</code> not found.\n'
                            'Please create this directory or check <code>ANSIBLE_PLAYBOOKS_DIR</code> in your .env',
             'playbooks_menu': '🛠 <b>Ansible Control:</b>\nSelect a playbook to run:',
             'ask_host': '🛠 Playbook: <b>{filename}</b>\n'
                         '\n'
                         'Which hosts (or groups) do you want to run it on?\n'
                         '<i>✏️ Select a target from the list (read from hosts.ini)\n'
                         'or type a custom target in chat:</i>',
             'setup_loading': '🔍 <b>Ansible Setup</b>\n'
                              '\n'
                              '⌛ <i>Checking LXC containers and remote servers status, please wait...</i>',
             'setup_menu': '🔑 <b>Ansible Environment Setup</b>\n'
                           '\n'
                           'I can automatically create the <code>ansible</code> user with passwordless '
                           '<code>sudo</code> and configure the generated public SSH key on:\n'
                           '• The <b>Proxmox VE Host</b>.\n'
                           '• All <b>active LXC containers</b> on Proxmox.\n'
                           '• All <b>remote VPS servers</b> in configuration.\n'
                           '\n'
                           '📋 <b>Current Host Readiness:</b>\n'
                           '{status_text}<i>🟢 — configured for Ansible\n'
                           '🔴 — not configured (or offline)</i>\n'
                           '\n'
                           'Select setup target:',
             'setup_host_start': '⏳ Starting setup on Proxmox VE host. This may take a few seconds...',
             'setup_lxc_start': '⏳ Starting setup on all active LXC containers. This may take a few seconds...',
             'setup_vps_start': '⏳ Starting setup on all remote VPS servers. Please wait...',
             'setup_success': '✅ SSH access for Ansible successfully configured: <b>{target_name}</b>',
             'setup_failed': '❌ Error setting up {target_name}: <code>{error_msg}</code>',
             'run_start': '⏳ Running <b>{filename}</b> {target_text}...\nPlease wait.',
             'run_success': '✅ Playbook <b>{filename}</b> executed successfully!',
             'run_failed': '❌ Playbook <b>{filename}</b> failed:\n<pre><code>{error_msg}</code></pre>',
             'reboot_start': '⏳ Rebooting hosts <b>{host_name}</b> via Ansible...',
             'reboot_success': '✅ Reboot command sent successfully to <b>{host_name}</b>!',
             'reboot_failed': '❌ Failed to reboot hosts <b>{host_name}</b>:\n<pre><code>{error_msg}</code></pre>',
             'target_all_hosts': 'on <b>all hosts</b>',
             'target_host': 'on host: <b>{host}</b>',
             'btn_setup_env': '🔑 Setup Environment',
             'btn_refresh_list': '🔄 Refresh List',
             'btn_back_to_menu': '🔙 Back to Main Menu',
             'btn_setup_host': '🖥 Setup on Proxmox Host',
             'btn_setup_lxc': '📦 Setup in all active LXC',
             'btn_setup_vps': '🌐 Setup on all remote VPS',
             'btn_back': '🔙 Back',
             'btn_run_selected': '▶️ Run on selected ({count})',
             'btn_run_all': '🌐 Run everywhere (All)',
             'btn_cancel': '🔙 Cancel',
             'btn_target_select': 'Select',
             'btn_target_selected': 'Selected',
             'btn_refresh_short': 'Refresh',
             'btn_back_short': 'Back',
             'ask_host_selected_none': '🎯 <b>Selected:</b> <i>none yet</i>',
             'ask_host_selected_list': '🎯 <b>Selected ({count}):</b> {targets}',
             'ask_host_rich_hint': 'Toggle groups or servers below, or type a custom target in chat.',
             'ask_host_empty_inventory': '⚠️ Server list in <code>hosts.ini</code> is empty. Press Refresh, set up environment, or type a host manually.',
             'rich_ask_host_heading': '🛠 Playbook: {filename}',
             'col_group': 'Group',
             'col_members': 'Hosts',
             'col_ip': 'Address',
             'col_select': 'Select',
             'toast_targets_refreshed': '🔄 Server list refreshed',
             'toast_all_selected': '☑️ Selected all targets ({count})',
             'toast_selection_cleared': '❌ Selection cleared',
             'btn_reboot_host': '{emoji} 🔄 Reboot {host}',
             'btn_reboot_selected': '▶️ Reboot selected ({count})',
             'playbook_not_found': 'Playbook file not found!',
             'no_hosts_selected': 'No hosts selected!',
             'no_reboot_hosts_selected': 'No hosts selected for reboot!',
             'checking_hosts_status': 'Checking host status...',
             'setup_hosts_multi_header': '<b>Proxmox VE Hosts:</b>\n',
             'setup_hosts_single_header': '<b>Proxmox VE Host:</b>\n',
             'setup_lxc_header': '<b>LXC Containers:</b>\n',
             'setup_lxc_empty': '<b>LXC Containers:</b>\n<i>No active containers</i>\n\n',
             'setup_vps_header': '<b>Remote VPS Servers:</b>\n',
             'setup_vps_empty': '<b>Remote VPS Servers:</b>\n<i>No configured VPS servers</i>\n\n',
             'exec_invalid_param': '❌ <b>Invalid Ansible run parameter:</b> <code>{err}</code>',
             'exec_invalid_host': '❌ <b>Invalid hostname:</b> <code>{err}</code>',
             'exec_starting_toast': 'Starting...',
             'exec_status_success': '✅ Success',
             'exec_status_failed': '❌ Error (Code: {code})',
             'exec_full_log_caption': '📝 Full log <b>{filename}</b> {target_text}.\nStatus: {status}',
             'exec_report_text': '📝 Report for <b>{filename}</b> {target_text}\nStatus: {status}\n'
                                 '<pre><code class=\'language-bash\'>{log}</code></pre>',
             'exec_reboot_required': '\n\n⚠️ <b>Reboot required for:</b>\n{hosts}',
             'exec_system_error': '❌ System error initializing Ansible:\n'
                                  'Make sure \'ansible-playbook\' is installed.\n'
                                  '<code>{err}</code>',
             'col_server': 'Server',
             'col_status': 'Status',
             'col_action': 'Action',
             'reboot_status_critical_pve': '🔴 Critical (PVE)',
             'reboot_status_pending': '⚠️ Reboot needed',
             'reboot_status_rebooting': '⏳ Rebooting',
             'reboot_status_done': '✅ Rebooted',
             'reboot_status_failed': '❌ Failed',
             'btn_table_reboot': 'Reboot',
             'btn_table_reboot_critical': 'Reboot (risk)',
             'btn_table_rebooting': 'Rebooting...',
             'btn_table_rebooted': 'Sent',
             'btn_table_retry': 'Retry',
             'btn_reboot_safe_all': 'Reboot safe ({count})',
             'btn_reboot_all': 'Reboot ALL ({count})',
             'btn_all_rebooted': 'All rebooted',
             'btn_reboot_host_critical': '{emoji} ⚠️ {host} (Critical PVE)',
             'btn_select_safe': 'Safe only ({count})',
             'btn_select_all': 'Select all ({count})',
             'btn_clear_selection': 'Clear selection',
             'critical_node_warning_prefix': '🔴 Critical node ({hosts}): ',
             'critical_node_warning_body': 'rebooting the Proxmox hypervisor will temporarily stop all running LXC/VMs and this bot.',
             'details_log_summary': '📋 Playbook execution log (expand)',
             'doc_log_caption': '📄 Full log {filename} ({size} chars)',
             'rich_report_heading': '📝 Report for {filename}',
             'rich_report_target_line': 'Target: {target_text} · Status: {status}',
             'toast_rebooting_host': '⏳ Rebooting {host}...',
             'toast_rebooting_critical': '⚠️ Rebooting critical node {host}...',
             'toast_rebooting_safe': '⏳ Rebooting safe hosts ({count})...',
             'toast_rebooting_all': '⚠️ Rebooting ALL hosts ({count})...',
             'toast_already_rebooted': 'Host {host} is already rebooting or rebooted',
             'toast_reboot_session_expired': 'List expired — please re-run the playbook.',
             'toast_no_safe_hosts': 'No non-critical hosts available',
             'toast_no_pending_hosts': 'All hosts are already rebooted',
             'crumb_ansible': '🛠 Ansible',
             'crumb_setup': '🔑 Environment',
             'main_heading': 'Ansible Control',
             'inventory_row_title': 'Inventory (hosts.ini)',
             'inventory_summary_counts': '🖥 {hosts} hosts · 🗄 {groups} groups',
             'inventory_summary_empty': '⚠️ Inventory empty',
             'setup_inline_btn': 'Setup →',
             'col_playbook': 'Playbook',
             'col_details': 'Description / Target',
             'btn_open_playbook_inline': 'Open →',
             'btn_setup_env_clean': 'Setup Environment',
             'playbooks_empty': '⚠️ No playbooks (<code>.yml</code>/<code>.yaml</code>) found in <code>{playbooks_dir}</code>.',
             'playbook_tasks_count': '{count} tasks',
             'main_footer': 'Ansible • Playbooks: {playbooks} · Hosts: {hosts} · Groups: {groups}',
             'setup_heading': 'Ansible Environment Setup',
             'setup_rich_intro': 'Create user <code>ansible</code> with passwordless <code>sudo</code> and deploy SSH public key to target nodes:',
             'col_node': 'Node',
             'col_target_info': 'Type / Address',
             'setup_status_ready': '🟢 Ready',
             'setup_status_missing': '🔴 Not configured',
             'btn_setup_host_short': 'Setup PVE Host',
             'btn_setup_lxc_short': '📦 Setup LXC',
             'btn_setup_vps_short': 'Setup VPS',
             'setup_footer': 'Ansible Setup • Ready: {ready}/{total}'},
 'nodes': {'vps_offline_alert': '# ⚠️ [Remote Monitor] Remote VPS server is offline!\n'
                                '\n'
                                '<blockquote>SSH port stopped responding during scheduled health check.</blockquote>\n'
                                '\n'
                                '| Parameter | Value |\n'
                                '| :--- | :--- |\n'
                                '| **🌐 IP Address** | `{ip}` |\n'
                                '| **🔌 Status** | 🔴 Offline (SSH port closed) |\n',
           'vps_online_alert': '# ✅ [Remote Monitor] Connection with VPS restored!\n'
                               '\n'
                               '| Parameter | Value |\n'
                               '| :--- | :--- |\n'
                               '| **🌐 IP Address** | `{ip}` |\n'
                               '| **🔌 Status** | 🟢 Online (Connection restored) |\n',
           'node_offline_alert': '# ⚠️ [Cluster Monitor] Server is offline!\n'
                                 '\n'
                                 '<blockquote>Proxmox cluster node transitioned to offline status.</blockquote>\n'
                                 '\n'
                                 '| Parameter | Value |\n'
                                 '| :--- | :--- |\n'
                                 '| **🖥 Server** | **{node_name}** |\n'
                                 '| **🔌 Status** | 🔴 {status} |\n',
           'node_online_alert': '# ✅ [Cluster Monitor] Server is back online!\n'
                                '\n'
                                '| Parameter | Value |\n'
                                '| :--- | :--- |\n'
                                '| **🖥 Server** | **{node_name}** |\n'
                                '| **🔌 Status** | 🟢 Online |\n',
           'status_audit_title': '📊 Proxmox Sentinel System Status Audit',
           'hypervisor_header': '🖥 Hypervisor (Proxmox VE)',
           'pve_not_configured': '⚪ <b>Proxmox VE:</b> Not configured',
           'pve_error': '🔴 <b>Proxmox VE:</b> Error: <code>{error}</code>',
           'pve_nodes_not_found': '🔴 <b>Proxmox VE:</b> Nodes not found',
           'pve_online_detail': '🟢 online (CPU: {cpu:.1f}% | RAM: {mem:.1f}/{maxmem:.1f} GB)',
           'pve_offline_detail': '🔴 offline',
           'security_services_header': '🛡 Background Security Services',
           'service_active': '🟢 Active',
           'service_stopped': '🔴 Stopped',
           'ips_enabled': '🟢 Protection enabled',
           'ips_disabled': '🔴 Protection disabled',
           'remote_vps_disabled_env': '⚪ Disabled in .env',
           'panels_header': '🛡️ Sentinel Panels',
           'panels_not_found': '⚪ <i>No connected panels found</i>',
           'panel_online_detail': '🟢 online (Clients: {online}/{total} | CPU: {cpu:.1f}%)',
           'panel_online_simple': '🟢 online',
           'panel_offline_detail': '🔴 offline ({error})'},
 'proxmox': {'title': '👨‍💻 <b>Proxmox Control Panel:</b>\nSelect a server from the list below:',
             'error_connect': '❌ Connection error: {err_msg}',
             'error': 'Error: {err_msg}',
             'vms_title': '<b>Virtual Machines on server {node_name}:</b>',
             'host_label': '💻 [Host] Proxmox VE',
             'back_to_nodes': '🔙 Back to Servers',
             'crumb_proxmox': '🖥 Proxmox VE',
             'crumb_host': '💻 Host',
             'nodes_heading': 'Proxmox VE Control Panel',
             'nodes_col_server': 'Server',
             'nodes_col_status': 'Status',
             'nodes_col_action': 'Action',
             'node_status_online': '🟢 Online',
             'node_status_offline': '🔴 Offline',
             'nodes_empty': '⚠️ No Proxmox VE nodes found or hosts are unreachable. Press Refresh to retry.',
             'nodes_footer': 'Proxmox VE • Nodes: {total} · Online: {online}',
             'nodes_refreshed_toast': '🔄 Server list refreshed',
             'open_inline_btn': 'Open →',
             'host_row_title': 'Proxmox VE Host',
             'host_manage_inline': 'Manage →',
             'host_summary_counts': '{running}/{total} online · 📦 {lxc} · 🖥 {qemu}',
             'host_summary_empty': '🟢 Hypervisor',
             'vms_tab_all': 'All ({count})',
             'vms_tab_run': '🟢 Running ({count})',
             'vms_tab_lxc': '📦 LXC ({count})',
             'vms_tab_qemu': '🖥 VM ({count})',
             'vms_col_unit': 'VM / Container',
             'vms_col_status': 'Status / Resources',
             'vms_col_action': 'Action',
             'vm_status_running': '🟢 Running',
             'vm_status_stopped': '🔴 Stopped',
             'vms_empty': 'No virtual machines or containers found on this node.',
             'vms_filter_empty': 'No virtual machines or containers match the selected filter.',
             'vms_footer': 'Proxmox VE • {node_name} · Online: {running}/{total} · 📦 {lxc} LXC · 🖥 {qemu} VM',
             'vms_refreshed_toast': '🔄 VM list refreshed',
             'vms_session_expired_toast': 'View expired — please re-open the server',
             'back_to_nodes_short': '◀️ Servers',
             'back_to_vms_short': '◀️ VMs',
             'rich_status_online_badge': 'Online',
             'rich_status_stopped_badge': 'Stopped',
             'cores_unit': 'cores',
             'host_details_summary': 'CPU, kernel & load details',
             'cpu_model_label': 'CPU Model',
             'kernel_label': 'Kernel',
             'loadavg_label': 'Load Avg',
             'disk_label': 'Disk',
             'net_label': 'Network I/O',
             'status_footer': 'Proxmox VE • Metrics refresh in-place',
             'uptime_days_format': '{days}d {hours}h {minutes}m',
             'host_logs_btn': '🔒 Host Login Logs',
             'host_traffic_btn': '🌐 Host Traffic',
             'wl_ips_btn': '⚙️ IPS Whitelist',
             'refresh_status_btn': '🔄 Refresh Status',
             'back_to_vms_btn': '🔙 Back to VM List',
             'shutdown_btn': '🔌 Graceful Shutdown',
             'stop_btn': '🛑 Stop VM',
             'reboot_btn': '🔄 Reboot VM',
             'reboot_host_btn': '🔄 Reboot Host',
             'start_btn': '▶️ Start VM',
             'auth_logs_btn': '🔒 Login Logs',
             'ports_traffic_btn': '🌐 Port Traffic',
             'clone_btn': '👯 Clone VM',
             'ram_warn_btn_on': '🔔 RAM Alerts: On',
             'ram_warn_btn_off': '🔕 RAM Alerts: Off',
             'ram_warn_status_label': 'RAM Alerts',
             'ram_warn_status_muted': '🔕 Muted',
             'refresh_log_btn': '🔄 Refresh Log',
             'back_to_vm_btn': '🔙 Back to VM',
             'refresh_traffic_btn': '🔄 Refresh Activity',
             'back_to_panel_btn': '🔙 Back to Panel',
             'confirm_host_reboot_title': '<b>⚠️ WARNING! Host Reboot ({node_name})</b>\n'
                                          '\n'
                                          '<blockquote>Are you sure you want to reboot hypervisor <b>{node_name}</b>?\n'
                                          'This will stop all running VMs and LXC containers on this host!</blockquote>',
             'confirm_host_reboot_yes': '⚠️ Yes, Reboot Host!',
             'confirm_host_reboot_cancel': '❌ Cancel',
             'host_reboot_initiated': '⏳ Host reboot request sent for {node_name}!',
             'status_host_title': '💻 <b>Proxmox VE Host ({node_name})</b>\n\n',
             'status_vm_title': '🖥 <b>VM {vmid} ({name})</b>\n\n',
             'status_label': 'Status',
             'status_online_vm': '🟢 Running',
             'status_online_host': '🟢 Online',
             'status_offline_vm': '🔴 Stopped',
             'version_label': 'PVE Version',
             'cpu_cores_label': 'CPU Cores',
             'cpu_load_label': 'CPU Load',
             'ram_usage_label': 'RAM Usage',
             'uptime_label': 'Uptime',
             'type_label': 'Type',
             'host_data_actual': 'Host data is up to date',
             'vm_data_actual': 'VM data is up to date',
             'error_vm_load': 'Error loading VM: {err_msg}',
             'exec_cmd': '⏳ Executing command {action}...',
             'error_cmd': '❌ Command error:\n{err_msg}',
             'uptime_format': '{hours}h {minutes}m {seconds}s',
             'clone_title': '📝 <b>Cloning {vm_type} {vmid} ({node_name})</b>\n'
                            '\n'
                            'Enter <b>ID</b> for the new machine (e.g., 105):',
             'clone_id_nan': '❌ ID must be a number! Please try again:',
             'clone_name_prompt': 'Enter a <b>name</b> for the new machine (e.g., my-new-server):',
             'clone_starting': '⏳ Starting cloning...',
             'clone_success': '✅ Cloning successfully started!\nNew VM ID: {new_id}, Name: {new_name}',
             'clone_error': '❌ Cloning error: {error}',
             'host_label_default': 'Proxmox VE Host',
             'auth_logs_host_title': '🔒 <b>Authorization logs for Host {node_name}:</b>\n\n',
             'auth_logs_lxc_title': '🔒 <b>Authorization logs for LXC {vmid} ({name}):</b>\n\n',
             'auth_logs_vps_title': '🔒 <b>Authorization logs for VPS ({server_ip}):</b>\n\n',
             'logs_empty': '<i>History is empty or the bot was recently restarted. Logs will appear upon new login '
                           'attempts.</i>',
             'logs_truncated': '\n\n<i>... [Part of logs truncated due to Telegram size limits] ...</i>',
             'log_actual': 'Log is up to date',
             'log_error': 'Error retrieving logs: {err_msg}',
             'log_vps_error': 'Error retrieving VPS logs: {err_msg}',
             'traffic_host_title': '🌐 <b>Network activity for Host {node_name}:</b>\n',
             'traffic_lxc_title': '🌐 <b>Network activity for LXC {vmid} ({name}):</b>\n',
             'traffic_subtitle': '<i>(Recent connections and their threat level)</i>\n\n',
             'traffic_empty': '<i>No connections recorded. Network activity will appear when new traffic passes.</i>',
             'traffic_direction_in_label': 'Inbound connection',
             'traffic_direction_out_label': 'Outbound connection',
             'traffic_truncated': '\n\n<i>... [Part of activity truncated due to Telegram size limits] ...</i>',
             'traffic_actual': 'Activity is up to date',
             'traffic_error': 'Error retrieving network activity: {err_msg}'},
 'resources': {'vps_cpu_alert': '# ⚠️ [VPS Monitor] High CPU load (>5 min)!\n'
                                '\n'
                                '<blockquote>CPU usage exceeds the {threshold}% threshold. Inspect active processes.</blockquote>\n'
                                '\n'
                                '| Parameter | Value |\n'
                                '| :--- | :--- |\n'
                                '| **🌐 VPS IP** | `{ip}` |\n'
                                '| **🔴 CPU load** | **{cpu:.1f}%** (Threshold: {threshold}%) |\n'
                                '\n'
                                '*Sentinel Resource Monitor*',
               'vps_ram_alert': '# ⚠️ [VPS Monitor] High RAM usage (>5 min)!\n'
                                '\n'
                                '<blockquote>Memory consumption exceeds the {threshold}% threshold.</blockquote>\n'
                                '\n'
                                '| Parameter | Value |\n'
                                '| :--- | :--- |\n'
                                '| **🌐 VPS IP** | `{ip}` |\n'
                                '| **🔴 RAM load** | **{ram_pct:.1f}%** (Threshold: {threshold}%) |\n'
                                '\n'
                                '*Sentinel Resource Monitor*',
               'vps_disk_alert': '# ⚠️ [VPS Monitor] VPS Disk space running low!\n'
                                 '\n'
                                 '<blockquote>Root filesystem disk usage exceeds {threshold}%. Clean up logs or cache.</blockquote>\n'
                                 '\n'
                                 '| Parameter | Value |\n'
                                 '| :--- | :--- |\n'
                                 '| **🌐 VPS IP** | `{ip}` |\n'
                                 '| **🔴 Disk usage** | **{disk_pct:.1f}%** (Threshold: {threshold}%) |\n'
                                 '\n'
                                 '*Sentinel Resource Monitor*',
               'lxc_state_alert': '# {emoji} LXC {vmid} ({name}) Status Changed\n'
                                  '\n'
                                  '| Parameter | Value |\n'
                                  '| :--- | :--- |\n'
                                  '| **📦 ID** | `{vmid}` |\n'
                                  '| **🏷 Name** | `{name}` |\n'
                                  '| **⚡️ Server** | `{node_name}` |\n'
                                  '| **ℹ️ Status** | **{status_text}** |\n',
               'lxc_cpu_alert': '# ⚠️ [LXC Monitor] High CPU load (>5 min)!\n'
                                '\n'
                                '<blockquote>Container CPU usage exceeds the {threshold}% threshold.</blockquote>\n'
                                '\n'
                                '| Parameter | Value |\n'
                                '| :--- | :--- |\n'
                                '| **📦 LXC Container** | {vmid} (`{name}`) |\n'
                                '| **🔴 CPU load** | **{cpu:.1f}%** (Threshold: {threshold}%) |\n'
                                '\n'
                                '*Sentinel Resource Monitor*',
               'lxc_ram_alert': '# ⚠️ [LXC Monitor] High RAM usage (>5 min)!\n'
                                '\n'
                                '<blockquote>Container memory usage exceeds the {threshold}% threshold.</blockquote>\n'
                                '\n'
                                '| Parameter | Value |\n'
                                '| :--- | :--- |\n'
                                '| **📦 LXC Container** | {vmid} (`{name}`) |\n'
                                '| **🔴 RAM usage** | **{mem_pct:.1f}%** ({mem:.1f} / {maxmem:.1f} GB) (Threshold: '
                                '{threshold}%) |\n'
                                '\n'
                                '*Sentinel Resource Monitor*',
               'lxc_disk_alert': '# ⚠️ [LXC Monitor] LXC Disk space running low!\n'
                                 '\n'
                                 '<blockquote>Container disk usage exceeds the {threshold}% threshold.</blockquote>\n'
                                 '\n'
                                 '| Parameter | Value |\n'
                                 '| :--- | :--- |\n'
                                 '| **📦 LXC Container** | {vmid} (`{name}`) |\n'
                                 '| **🔴 Disk usage** | **{disk_pct:.1f}%** ({disk:.1f} / {maxdisk:.1f} GB) (Threshold: '
                                 '{threshold}%) |\n'
                                 '\n'
                                 '*Sentinel Resource Monitor*',
               'vm_state_alert': '# {emoji} VM {vmid} ({name}) Status Changed\n'
                                 '\n'
                                 '| Parameter | Value |\n'
                                 '| :--- | :--- |\n'
                                 '| **🖥️ VM ID** | `{vmid}` |\n'
                                 '| **🏷 Name** | `{name}` |\n'
                                 '| **⚡️ Server** | `{node_name}` |\n'
                                 '| **ℹ️ Status** | **{status_text}** |\n',
               'vm_cpu_alert': '# ⚠️ [VM Monitor] High CPU load (>5 min)!\n'
                               '\n'
                               '<blockquote>VM CPU usage exceeds the {threshold}% threshold.</blockquote>\n'
                               '\n'
                               '| Parameter | Value |\n'
                               '| :--- | :--- |\n'
                               '| **🖥️ QEMU VM** | {vmid} (`{name}`) |\n'
                               '| **🔴 CPU load** | **{cpu:.1f}%** (Threshold: {threshold}%) |\n'
                               '\n'
                               '*Sentinel Resource Monitor*',
               'vm_ram_alert': '# ⚠️ [VM Monitor] High RAM usage (>5 min)!\n'
                               '\n'
                               '<blockquote>VM memory usage exceeds the {threshold}% threshold.</blockquote>\n'
                               '\n'
                               '| Parameter | Value |\n'
                               '| :--- | :--- |\n'
                               '| **🖥️ QEMU VM** | {vmid} (`{name}`) |\n'
                               '| **🔴 RAM usage** | **{mem_pct:.1f}%** ({mem:.1f} / {maxmem:.1f} GB) (Threshold: '
                               '{threshold}%) |\n'
                               '\n'
                               '*Sentinel Resource Monitor*',
               'vm_disk_alert': '# ⚠️ [VM Monitor] VM Disk space running low!\n'
                                '\n'
                                '<blockquote>VM disk usage exceeds the {threshold}% threshold.</blockquote>\n'
                                '\n'
                                '| Parameter | Value |\n'
                                '| :--- | :--- |\n'
                                '| **🖥️ QEMU VM** | {vmid} (`{name}`) |\n'
                                '| **🔴 Disk usage** | **{disk_pct:.1f}%** ({disk:.1f} / {maxdisk:.1f} GB) (Threshold: '
                                '{threshold}%) |\n'
                                '\n'
                                '*Sentinel Resource Monitor*',
               'lxc_status_running': 'RUNNING',
               'lxc_status_stopped': 'STOPPED',
               'host_display_prefix': 'Host {name}',
               'btn_open_proxmox': '🖥️ Open Proxmox VE',
               'btn_open_status': '📊 System Status',
               'btn_mute_ram_warn': '🔕 Disable RAM alerts ({unit_tag} {vmid})',
               'btn_unmute_ram_warn': '🔔 Enable RAM alerts ({unit_tag} {vmid})',
               'ram_warn_muted_alert': '🔕 RAM alerts for {target_label} have been disabled.\n\nYou can re-enable them using the button below or on the Proxmox VE card.',
               'ram_warn_unmuted_alert': '🔔 RAM alerts for {target_label} have been re-enabled.',
               'ram_warn_muted_toast': '🔕 RAM alerts disabled',
               'ram_warn_unmuted_toast': '🔔 RAM alerts enabled',
               'ram_warn_invalid_cb': '❌ Invalid container/VM identifier.',
               'ram_warn_save_error': '❌ Failed to save RAM alert preference.'}}
