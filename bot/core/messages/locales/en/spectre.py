translation = {
    "new_ip_alert": (
        '<table bordered striped compact>\n'
        '  <tr>\n'
        '    <th colspan="2" align="center"><b>🚨 [{protocol}] Connection Detected from New IP</b></th>\n'
        '  </tr>\n'
        '  <tr>\n'
        '    <td align="left"><b>📦 Panel</b></td>\n'
        '    <td align="left"><code>{panel_name}</code></td>\n'
        '  </tr>\n'
        '  <tr>\n'
        '    <td align="left"><b>👤 User</b></td>\n'
        '    <td align="left"><code>{username}</code></td>\n'
        '  </tr>\n'
        '  <tr>\n'
        '    <td align="left"><b>🌐 New IP</b></td>\n'
        '    <td align="left"><code>{client_ip}</code> ⚠️</td>\n'
        '  </tr>\n'
        '{geo_row}'
        '</table>\n\n'
        '<details>\n'
        '  <summary>📋 <b>Previous connections</b></summary>\n'
        '  <pre><code>{history_text}</code></pre>\n'
        '</details>'
    ),
    "btn_approve_ip": "✅ Approve IP",
    "ip_approved_success_toast": "✅ IP {ip} successfully approved!",
    "ip_approve_failed": "❌ Failed to approve IP.",
    "select_audit_category": "📋 <b>Select log category for panel {name}:</b>",
    "audit_cat_all": "📂 All logs",
    "audit_cat_logins": "🔑 Logins",
    "audit_cat_clients": "👤 Client management",
    "audit_cat_inbounds": "🔌 Inbounds / Protocols",
    "audit_cat_security": "🛡️ Security / Bans",
    "audit_cat_settings": "⚙️ System settings",
    "btn_back_to_categories": "🔙 To categories",
    "session_activity_card": (
        '<table bordered striped compact>\n'
        '  <tr>\n'
        '    <th colspan="2" align="center"><b>📊 [{protocol}] {panel_name}</b></th>\n'
        '  </tr>\n'
        '  <tr>\n'
        '    <td align="left"><b>👤 User</b></td>\n'
        '    <td align="left"><code>{username}</code></td>\n'
        '  </tr>\n'
        '  <tr>\n'
        '    <td align="left"><b>📥 Downloaded</b></td>\n'
        '    <td align="left"><b>{download}</b></td>\n'
        '  </tr>\n'
        '  <tr>\n'
        '    <td align="left"><b>📤 Uploaded</b></td>\n'
        '    <td align="left"><b>{upload}</b></td>\n'
        '  </tr>\n'
        '</table>\n\n'
        '<details>\n'
        '  <summary>📋 <b>Event timeline</b></summary>\n'
        '  <pre><code>{timeline}</code></pre>\n'
        '</details>'
    ),

    "client_disconnected_alert": (
        '<table bordered striped compact>\n'
        '  <tr>\n'
        '    <th colspan="2" align="center"><b>🔴 [{protocol}] Client Disconnected</b></th>\n'
        '  </tr>\n'
        '  <tr>\n'
        '    <td align="left"><b>📦 Panel</b></td>\n'
        '    <td align="left"><code>{panel_name}</code></td>\n'
        '  </tr>\n'
        '  <tr>\n'
        '    <td align="left"><b>👤 User</b></td>\n'
        '    <td align="left"><code>{username}</code></td>\n'
        '  </tr>\n'
        '  <tr>\n'
        '    <td align="left"><b>🌐 IP Address</b></td>\n'
        '    <td align="left"><code>{client_ip}</code></td>\n'
        '  </tr>\n'
        '{geo_row}'
        '</table>'
    ),
    "ips_autoblock_alert_audit": (
        '<table bordered striped compact>\n'
        '  <tr>\n'
        '    <th colspan="2" align="center"><b>🛑 [IPS] Account Auto-Block</b></th>\n'
        '  </tr>\n'
        '  <tr>\n'
        '    <td align="left"><b>📦 Panel</b></td>\n'
        '    <td align="left"><code>{panel_name}</code></td>\n'
        '  </tr>\n'
        '  <tr>\n'
        '    <td align="left"><b>👤 User</b></td>\n'
        '    <td align="left"><code>{email}</code></td>\n'
        '  </tr>\n'
        '  <tr>\n'
        '    <td align="left"><b>📝 Reason</b></td>\n'
        '    <td align="left"><b>{details}</b></td>\n'
        '  </tr>\n'
        '</table>'
    ),
    "login_success_alert": (
        '<table bordered striped compact>\n'
        '  <tr>\n'
        '    <th colspan="2" align="center"><b>🔑 Web GUI Access • Login Successful</b></th>\n'
        '  </tr>\n'
        '  <tr>\n'
        '    <td align="left"><b>📦 Panel</b></td>\n'
        '    <td align="left"><code>{panel_name}</code></td>\n'
        '  </tr>\n'
        '  <tr>\n'
        '    <td align="left"><b>👤 Login</b></td>\n'
        '    <td align="left"><code>{username}</code></td>\n'
        '  </tr>\n'
        '  <tr>\n'
        '    <td align="left"><b>🌐 IP Address</b></td>\n'
        '    <td align="left"><code>{ip}</code></td>\n'
        '  </tr>\n'
        '{geo_row}'
        '  <tr>\n'
        '    <td align="left"><b>ℹ️ Details</b></td>\n'
        '    <td align="left"><code>{details}</code></td>\n'
        '  </tr>\n'
        '</table>'
    ),
    "spectre_2fa_alert": (
        '<table bordered striped compact>\n'
        '  <tr>\n'
        '    <th colspan="2" align="center"><b>🔑 Sentinel 2FA Prompt • Login Attempt</b></th>\n'
        '  </tr>\n'
        '  <tr>\n'
        '    <td align="left"><b>📦 Panel</b></td>\n'
        '    <td align="left"><code>{panel_name}</code></td>\n'
        '  </tr>\n'
        '  <tr>\n'
        '    <td align="left"><b>👤 User</b></td>\n'
        '    <td align="left"><code>{username}</code></td>\n'
        '  </tr>\n'
        '  <tr>\n'
        '    <td align="left"><b>🌐 IP Address</b></td>\n'
        '    <td align="left"><code>{client_ip}</code></td>\n'
        '  </tr>\n'
        '{geo_row}'
        '</table>'
    ),
    "panel_status_message": (
        '<table bordered striped compact>\n'
        '  <tr>\n'
        '    <th colspan="2" align="center"><b>📊 Server Status · {panel_name}</b></th>\n'
        '  </tr>\n'
        '  <tr>\n'
        '    <td align="left"><b>⚡ CPU</b></td>\n'
        '    <td align="left">{cpu_dot} <code>{cpu:.1f}%</code>  {cpu_bar}</td>\n'
        '  </tr>\n'
        '  <tr>\n'
        '    <td align="left"><b>🖥 RAM</b></td>\n'
        '    <td align="left">{mem_dot} <code>{mem_pct:.1f}%</code>  {mem_curr:.2f} / {mem_tot:.2f} GB</td>\n'
        '  </tr>\n'
        '{extra_rows}'
        '  <tr>\n'
        '    <td align="left"><b>⏱ Uptime</b></td>\n'
        '    <td align="left"><code>{uptime_str}</code></td>\n'
        '  </tr>\n'
        '  <tr>\n'
        '    <td align="left"><b>🔗 Inbounds</b></td>\n'
        '    <td align="left"><b>{total_inbounds}</b> active</td>\n'
        '  </tr>\n'
        '  <tr>\n'
        '    <td align="left"><b>👥 Clients</b></td>\n'
        '    <td align="left"><b>{total_clients}</b> total · 🟢 {active_clients} active · ⚡ {online_clients} online · 🔴 {blocked_clients} blocked</td>\n'
        '  </tr>\n'
        '</table>'
    ),
    "status_crumb": "Status",
    "status_panels_crumb": "Sentinel Panel",
    "status_online_badge": "Online",
    "status_updated_label": "updated",
    "status_just_now": "just now",
    "status_row_swap": "Swap",
    "status_swap_off": "Off",
    "status_row_net": "Network I/O",
    "status_row_inbounds": "Inbounds",
    "status_inbounds_suffix": "active",
    "status_row_clients": "Clients",
    "status_clients_word_total": "total",
    "status_clients_word_active": "active",
    "status_clients_word_online": "online",
    "status_clients_word_blocked": "blocked",
    "status_open_clients_inline": "Open →",
    "status_details_summary": "VPN cores, BBR & panel endpoint",
    "status_core_running": "running",
    "status_core_stopped": "stopped",
    "status_row_disk": "Disk",
    "status_row_bbr": "TCP BBR",
    "status_bbr_on": "Enabled",
    "status_bbr_off": "Disabled",
    "status_row_endpoint": "Endpoint",
    "status_copy_btn": "Copy",
    "status_btn_refresh": "Refresh",
    "status_btn_clients": "Clients ({count})",
    "status_btn_top": "Top Traffic",
    "status_btn_webapp": "📱 WebApp",
    "status_btn_audit": "Audit",
    "status_btn_backup": "Backup",
    "status_btn_panel_back": "◀️ Panel",
    "status_btn_main_menu": "🏠 Menu",
    "status_footer": "Sentinel Panel • Metrics refresh in-place without resending",
    "status_refreshed_toast": "Status refreshed",
    "top_btn_today": "📅 Today",
    "top_btn_month": "🗓️ Month",
    "top_btn_back_status": "◀️ Back to status",
    "panels_crumb": "Sentinel Panel",
    "panels_list_heading": "Sentinel Panels",
    "panels_col_panel": "Panel",
    "panels_col_endpoint": "Type · Address",
    "panels_col_action": "Action",
    "btn_open_inline": "Open →",
    "panel_source_lxc": "LXC {id}",
    "panel_source_vps": "VPS {id}",
    "panel_source_manual": "Master",
    "panels_list_footer": "Panels: {total} • Select a panel in the table to manage",
    "panel_menu_heading": "Panel Control · {name}",
    "panel_row_source": "Source",
    "panel_vps_logs_clean": "VPS Login Logs",
    "panel_btn_back_list_short": "◀️ Panels",
    "panel_btn_back_short": "◀️ Panel",
    "btn_refresh_short": "Refresh",
    "panel_menu_footer": "Sentinel Panel • Server, clients & backup management",
    
    # Traffic table
    "top_traffic_title": "🏆 Top Traffic Consumers ({period_label})",
    "top_traffic_today": "Today",
    "top_traffic_month": "Month",
    "top_traffic_error": "❌ {panel_name}: {error_info}",
    "top_traffic_panel_header": "📌 Panel: {panel_name}",
    "top_traffic_rank": "#",
    "top_traffic_user": "User",
    "top_traffic_traffic": "Traffic",
    "top_traffic_no_activity": "No user activity",
    "top_traffic_no_data": "No user activity data on panels.",
    "top_traffic_footer": "\n<i>To switch use: <code>/top today</code> or <code>/top month</code></i>",
    
    # Misc strings
    "history_unknown": "unknown",
    "history_empty": "no previous connections",
    "uptime_format": "{days}d {hours}h {minutes}m",
    "timeline_show_more": "*... show more ...*",

    # Panel handler menu strings
    "panel_not_found_err": "❌ <b>Sentinel Panels not found.</b>\nMake sure the panels are running and reachable.",
    "open_panel_btn": "📱 Open {name}",
    "clients_list_btn": "👥 Clients List",
    "status_btn": "⚙️ Status",
    "add_slave_btn": "➕ Add Slave",
    "add_master_btn": "➕ Add Master",
    "add_master_node_btn": "➕ Add Master Node",
    "spectre_panel_title": "🛡️ <b>Sentinel Panel Control</b>\n\nServer: <code>{name}</code>",
    "select_panel_title": "🛡️ <b>Select Sentinel Panel to manage:</b>",
    "panel_not_found": "❌ Panel not found.",
    "open_webapp_btn": "📱 Open WebApp",
    "audit_logs_btn": "📋 Audit Logs",
    "backup_btn": "📥 Backup",
    "vps_logs_btn": "🔒 VPS Login Logs",
    "back_to_list_btn": "🔙 Back to List",
    "manage_panel_title": "🛡️ <b>Manage panel {name}</b>\n\nSelect action:",
    "generating_join_code": "⏳ <b>Generating join code for slave node on {name}...</b>",
    "add_slave_title": (
        "➕ <b>Add Slave Node for {name}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "🔑 Join Code:\n<code>{join_code}</code>\n"
        "⏱ Expires: <b>{expiry_str}</b>\n\n"
        "💻 <b>Command to run on the slave server:</b>\n\n"
        "🐳 <b>Option A (in Docker container):</b>\n"
        "<code>docker compose exec -T sentinel-panel python register_node.py --master \"{master_url}\" --join-code \"{join_code}\"</code>\n\n"
        "🐍 <b>Option B (locally on host via Virtualenv):</b>\n"
        "<code>.venv/bin/python register_node.py --master \"{master_url}\" --join-code \"{join_code}\"</code>\n\n"
        "<i>Run the appropriate command in the slave panel directory to register the public key.</i>"
    ),
    "back_btn": "🔙 Back",
    "generating_error": "❌ <b>Error generating join code for {name}:</b>\n<code>{error_info}</code>",
    "add_master_title": (
        "➕ <b>Add New Master Panel to Controller</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "To connect another Master panel to your Telegram bot:\n\n"
        "1️⃣ Open the controller's <code>.env</code> configuration file.\n"
        "2️⃣ Add or edit the <code>SENTINEL_PANELS</code> variable. This is a JSON list of panels:\n\n"
        "<code>SENTINEL_PANELS='[\n"
        "  {{\"name\": \"My Panel\", \"url\": \"https://ip:port\", \"token\": \"api_token_here\", \"secret_path\": \"secret\"}}\n"
        "]'</code>\n\n"
        "3️⃣ Restart the bot. It will automatically detect it and add it to the menu."
    ),

    # Setup slave node command
    "setup_slave_help": (
        "💻 <b>Setup server as a slave node:</b>\n"
        "Use format: <code>/setup_slave &lt;master_url&gt; &lt;join_code&gt;</code>\n\n"
        "<i>Example:</i>\n<code>/setup_slave https://master.com/secret JOIN-E5A73D1C</code>"
    ),
    "setup_slave_init": "⏳ <b>Initializing connection to Master server...</b>",
    "setup_slave_rejected": "❌ <b>Registration rejected by Master (code {status}):</b>\n<code>{error_info}</code>",
    "setup_slave_success": (
        "✅ <b>Server successfully configured as a slave node!</b>\n\n"
        "Node ID: <code>{node_id}</code>\n"
        "Config saved to: <code>{config_path}</code>\n"
        "🔗 Connection with Master established successfully."
    ),
    "setup_slave_error": "❌ <b>An error occurred while setting up the slave node:</b>\n<code>{error_info}</code>",

    # Admin actions and sessions
    "data_format_err": "Data format error",
    "panel_not_found_or_disabled": "Panel not found or disabled",
    "sessions_fetch_err": "Failed to retrieve sessions from panel",
    "sessions_terminated": "\n\n❌ <b>Sessions of user {username} from IP {ip} successfully terminated ({terminated} sess.).</b>",
    "sessions_terminated_alert": "Sessions successfully terminated",
    "no_active_sessions_err": "Active sessions not found on the panel",
    "error_alert": "Error: {error}",
    "reset_pwd_manual_unsupported": "Cannot reset password for panel configured manually (.env)",
    "reset_pwd_success": "\n\n🔑 <b>Password for user {username} successfully changed!</b>\nNew password: <tg-spoiler><code>{new_pwd}</code></tg-spoiler>",
    "reset_pwd_success_alert": "Password successfully changed",
    "reset_pwd_failed": "Failed to reset password: {error_info}",

    # Clients list and pagination
    "loading_clients": "⏳ Loading client list for <b>{name}</b>...",
    "load_clients_err": "❌ <b>Failed to load clients from panel {name}</b>",
    "clients_list_empty": "👥 <b>Client list on panel {name} is empty.</b>",
    "nav_back": "◀️ Back",
    "nav_start": "⏹️ Start",
    "nav_forward": "Forward ▶️",
    "nav_end": "⏹️ End",
    "back_to_menu_btn": "🔙 Back to Panel Menu",
    "clients_list_title": "👥 <b>Clients on panel {name}</b> (Total: {total_clients}):",
    "clients_crumb": "Clients",
    "clients_list_heading": "Clients · {name} ({total})",
    "clients_tab_all": "All ({count})",
    "clients_tab_online": "Online ({count})",
    "clients_tab_blocked": "Blocked ({count})",
    "clients_col_client": "Client",
    "clients_col_status": "Status · Traffic",
    "clients_col_action": "Profile",
    "client_badge_online": "Online",
    "client_badge_offline": "Offline",
    "client_badge_blocked": "Blocked",
    "clients_filter_empty": "<i>No clients match the selected filter.</i>",
    "clients_list_footer": "Online: {online} · Blocked: {blocked} · Total: {total}",

    # Client view/card
    "client_not_found_err": "❌ <b>Client {email} not found on panel.</b>",
    "no_limit": "No limit",
    "status_online": "🟢 Online",
    "status_offline": "⚪ Offline",
    "btn_ban_client": "🛑 Block",
    "btn_unban_client": "🟢 Unblock",
    "expiry_never": "Never",
    "blocked_by_admin": "Blocked by admin",
    "status_blocked": "🔴 Blocked ({reason})",
    "client_profile_heading": "Profile · {email}",
    "client_row_panel": "Panel",
    "client_row_status": "Status",
    "client_row_dl": "Downloaded (DL)",
    "client_row_ul": "Uploaded (UL)",
    "client_row_limit": "Limit",
    "client_row_expires": "Expires",
    "client_btn_history_clean": "History & IP",
    "client_btn_ban_clean": "Block",
    "client_btn_unban_clean": "Unblock",
    "client_btn_back_list_short": "◀️ Clients",
    "client_profile_footer": "Sentinel Panel • VPN client profile & traffic stats",
    "client_profile_card": (
        '<table bordered striped compact>\n'
        '  <tr><th colspan="2" align="left">👤 <b>Client Profile: {email}</b></th></tr>\n'
        '  <tr><td align="left"><b>🖥️ Panel</b></td><td align="left"><code>{panel_name}</code></td></tr>\n'
        '  <tr><td align="left"><b>⚡ Status</b></td><td align="left">{status_str}</td></tr>\n'
        '  <tr><td align="left"><b>🚦 Downloaded (DL)</b></td><td align="left"><code>{down_gb:.3f} GB</code></td></tr>\n'
        '  <tr><td align="left"><b>📤 Uploaded (UL)</b></td><td align="left"><code>{up_gb:.3f} GB</code></td></tr>\n'
        '  <tr><td align="left"><b>💾 Limit</b></td><td align="left"><code>{total_gb_str}</code></td></tr>\n'
        '  <tr><td align="left"><b>⏱️ Expires</b></td><td align="left"><code>{exp_str}</code></td></tr>\n'
        '</table>'
    ),
    "btn_conn_history": "📊 Connection History & IP",

    # Action results
    "act_banned_success": "Successfully blocked",
    "act_unbanned_success": "Successfully unblocked",
    "act_panel_error": "Panel-side error",
    "act_success_alert": "✅ {success_msg}!",
    "act_failed_alert": "❌ Error: {desc}",

    # System and Backup handler keys
    "no_panels_err": "❌ <b>Sentinel Panels not found.</b>",
    "select_panel_backup": "📥 <b>Select a panel to create backup:</b>",
    "backup_in_progress": "⏳ Creating database backup for <b>{name}</b>...",
    "backup_success": "✅ <b>Backup successfully created!</b>\nServer: <code>{name}</code>",
    "backup_send_err": "❌ Error sending backup file: {error}",
    "backup_failed": "❌ <b>Failed to create backup for {name}:</b>\n<code>{error}</code>",
    "unknown_error": "Unknown error",
    "select_panel_status": "📊 <b>Select a panel to check system status:</b>",
    "status_fetching": "⏳ Fetching system status from <b>{name}</b>...",
    "status_failed": "❌ <b>Failed to get status from {name}:</b>\n<code>{error}</code>",
    "traffic_stats_fetching": "📊 Fetching traffic statistics from all panels...",
    "select_panel_audit": "📋 <b>Select a panel to view audit logs:</b>",
    "audit_logs_fetching": "⏳ Fetching audit logs from <b>{name}</b>...",
    "audit_logs_empty": "📁 <b>{name}</b>: Audit log is empty.",
    "audit_logs_title": "📋 <b>Recent actions on panel: {name}</b>\n━━━━━━━━━━━━━━━━━━━━━━━━\n",
    "audit_logs_failed": "❌ <b>Failed to get audit logs from {name}:</b>\n<code>{error}</code>",

    # Client search and actions keys
    "my_subscription_title": "🔑 <b>Client Subscription Lookup:</b>\nUse command: <code>/my &lt;email or UUID&gt;</code>",
    "lookup_in_progress": "🔍 Searching for client across all panels database...",
    "client_not_found_everywhere": "❌ <b>Client with this email or UUID was not found on any panel.</b>",
    "no_traffic_limit": "No limit",
    "limit_gb": "{limit:.2f} GB",
    "status_active": "🟢 Active",
    "reason_limit_exceeded": "Limits exceeded",
    "status_blocked_with_reason": "🔴 Blocked ({reason})",
    "expires_never": "Never",
    "client_card_sub_title": (
        "🔑 <b>Subscription: {email}</b>\n"
        "📡 Panel/Server: <b>{panel_name}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "📌 Inbound: <b>{remark} (:{port})</b>\n"
        "📡 Protocol: <b>{protocol}</b>\n"
        "🚦 Downloaded (DL): <b>{download_gb:.3f} GB</b>\n"
        "📤 Uploaded (UL): <b>{upload_gb:.3f} GB</b>\n"
        "💾 Traffic Limit: <b>{total_gb_str}</b>\n"
        "⏱ Expires: <b>{expiry_str}</b>\n"
        "⚡ Status: <b>{status_str}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "🔗 <b>Connection links:</b>\n"
    ),
    "copy_link_hint": "\n<i>Click on link to copy it.</i>",
    "btn_conn_history_and_ip": "📊 Connection History & IPs",
    "qr_code_caption": "QR Code {protocol} ({index})",
    "lookup_error": "❌ Search error occurred: {error}",
    "unbanning_tunnel_hint": "👇 You can unblock tunnel manually in one click:",
    "unbanning_tunnel_progress": "⏳ <i>Unblocking tunnel across all connected nodes...</i>",
    "manual_unban_success_details": (
        "{original_text}\n\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "🟢 <b>Tunnel successfully unblocked manually!</b>\n\n"
        "📋 <b>Details by node and panel:</b>\n"
        "{details}\n\n"
        "🕒 <i>Execution time:</i> <code>{timestamp}</code> • <i>Status:</i> 🟢 <b>Active</b>"
    ),
    "manual_unban_failed_details": (
        "{original_text}\n\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "⚠️ <b>Tunnel unblocked with warnings:</b>\n\n"
        "📋 <b>Details by node and panel:</b>\n"
        "{details}\n\n"
        "🕒 <i>Execution time:</i> <code>{timestamp}</code>"
    ),
    "manual_unban_error": (
        "{original_text}\n\n"
        "━━━━━━━━━━━━━━━━━━━━━━━━\n"
        "❌ <b>Error unblocking tunnel:</b>\n"
        "<code>{error}</code>"
    ),
    "ban_help": "🛑 <b>Block Client:</b>\nUse command: <code>/ban &lt;email&gt;</code>",
    "ban_progress": "⏳ <i>Blocking client <code>{email}</code> on all target panels...</i>",
    "ban_status_success": "🟢 Blocked",
    "ban_status_error": "🔴 Error",
    "ban_success_results": (
        "🛑 <b>Client <code>{email}</code> successfully blocked!</b>\n\n"
        "📋 <b>Details by panel:</b>\n"
        "{details}"
    ),
    "ban_failed_results": (
        "❌ <b>Failed to block client <code>{email}</code>:</b>\n\n"
        "📋 <b>Details by panel:</b>\n"
        "{details}"
    ),
    "ban_error": "❌ <b>Error occurred while blocking:</b> <code>{error}</code>",
    "unban_help": "🟢 <b>Unblock Client:</b>\nUse command: <code>/unban &lt;email&gt;</code>",
    "unban_progress": "⏳ <i>Unblocking client <code>{email}</code> on all available panels...</i>",
    "unban_status_success": "🟢 Unblocked",
    "unban_status_error": "🔴 Error",
    "unban_success_results": (
        "🟢 <b>Client <code>{email}</code> successfully unblocked!</b>\n\n"
        "📋 <b>Details by panel:</b>\n"
        "{details}"
    ),
    "unban_failed_results": (
        "❌ <b>Failed to unblock client <code>{email}</code>:</b>\n\n"
        "📋 <b>Details by panel:</b>\n"
        "{details}"
    ),
    "unban_error": "❌ <b>Error occurred while unblocking:</b> <code>{error}</code>",
    "tg_2fa_approved": "✅ <b>Access successfully allowed.</b>",
    "tg_2fa_blocked": "🛑 <b>IP address blocked.</b>",
    "tg_2fa_error": "❌ Error: {error}",
    "tg_2fa_unblock_failed": "Failed to block on any panel",
    "tg_2fa_approve_failed": "Failed to approve on any panel",
    "tg_2fa_block_confirm_btn": "🔥 Yes, block IP",
    "tg_2fa_block_cancel_btn": "🔙 Cancel",
    "tg_2fa_block_confirm_text": "{original_text}\n\n⚠️ <b>Are you sure? Blocking your IP will restrict your access to the server!</b>",
    "tg_2fa_approve_btn": "✅ Yes, allow",
    "tg_2fa_block_btn": "❌ Block IP",
    "tg_2fa_block_cancelled_alert": "IP blocking cancelled",

    # Timeline and Duration strings
    "timeline_connect": "🟢 [{timestamp}] Connected from {ip}",
    "timeline_disconnect": "🔴 [{timestamp}] Disconnected {ip} — {duration}",
    "duration_sec": "{val} sec",
    "duration_min_sec": "{min} min {sec} sec",
    "duration_hour_min": "{hour} h {min} min",
    "geo_label": "🗺️ Geo",
    "isp_label": "🏢 ISP",
    "geo_unknown": "Unknown",
    "uptime_format": "{days}d {hours}h {minutes}m",
    "btn_block_ip": "❌ Deny and Block",
    "btn_unban_audit": "🔓 Unblock",
    "btn_ctrl_term_sess": "❌ Terminate Session",
    "btn_ctrl_reset_pwd": "🔑 Reset Password",
    "auto_backup_caption": "📥 <b>Automatic Spectre Panel Backup</b>\nServer: <code>{name}</code>",
    "tg_2fa_warning_marker": "\n\n⚠️ Are you sure?",
    "invalid_data_format_alert": "Data format error",
    "panel_not_found_alert": "Control panel not found",
    "request_error_fallback": "Request error",
    "ip_blocked_msg": (
        "🛑 <b>IP Connection Blocked!</b>\n\n"
        "👤 <b>User:</b> <code>{username}</code>\n"
        "📍 <b>IP Address:</b> <code>{ip}</code>\n\n"
        "<i>IP added to firewall blacklist; active connections across all cores (Xray, Hysteria 2, Sing-box) forcefully terminated.</i>"
    ),
    "ip_blocked_toast": "IP address successfully blocked!",
    "ip_block_failed_toast": "Failed to block IP: {err}",
    "ip_approved_msg": (
        "✅ <b>Connection Allowed</b>\n\n"
        "👤 <b>User:</b> <code>{username}</code>\n"
        "📍 <b>IP Address:</b> <code>{ip}</code>\n\n"
        "<i>IP address confirmed as trusted.</i>"
    ),
    "allow_ip_usage": (
        "<b>Usage:</b> <code>/allow_ip &lt;email&gt; &lt;ip&gt;</code>\n"
        "Example: <code>/allow_ip Den_double_v2 198.51.100.1</code>"
    ),
    "no_panels_connected": "❌ No control panels connected to controller.",
    "allow_ip_success": "✅ <b>IP {ip} successfully bound/approved for <code>{username}</code>!</b>",
    "allow_ip_failed": "❌ Failed to update allowed IPs on panels.",
    "top_period_month_keyword": "month",
    "mgr_connection_error": "Connection error",
    "mgr_status_banned": "🟢 <b>Blocked</b>",
    "mgr_status_unbanned": "🟢 <b>Unblocked</b>",
    "mgr_status_success": "🟢 <b>Success</b>",
    "mgr_status_not_required": "⚪ <b>Not required</b>",
    "mgr_client_missing_note": " <i>(Client missing)</i>",
    "mgr_status_error": "🔴 <b>Error</b>",
    "mgr_action_detail_line": "  • <b>{panel_name}</b>: {status_text} <i>({msg})</i>",
    "mgr_action_missing_line": "  • <b>{panel_name}</b>: {status_text}{missing_note}",
}

