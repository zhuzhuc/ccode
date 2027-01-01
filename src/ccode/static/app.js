// ═══════════════════════════════════════
// ccode v6 — Codex-style Agent + i18n
// ═══════════════════════════════════════

// ---- i18n ----
let lang = localStorage.getItem('cyberfox_lang') || 'zh';

const I = {
  zh: {
    tagline:'自主渗透测试 Agent',
    pinned:'置顶', no_pinned:'暂无置顶会话', pin:'置顶', unpin:'取消置顶', projects:'项目', recents:'最近',
    nav_history:'全部历史', nav_studio:'任务工作台', ws_code:'代码', ws_find:'搜索', ws_compact:'压缩', ws_export:'导出', ws_keys:'快捷键',
    nav_chat:'对话', nav_tools:'工具', nav_plugins:'插件', nav_skills:'技能', nav_board:'看板', nav_browser:'浏览器', nav_settings:'设置', nav_desktop:'桌面', nav_theme:'明暗切换',
    view_chat:'对话', view_trace:'执行轨迹', trace_duration:'耗时', trace_turns:'对话', trace_calls:'工具', trace_subcalls:'子步骤',
    panel_artifacts:'产物', panel_outputs:'输出', panel_sources:'来源', panel_tools:'工具', panel_agents:'子代理', panel_computer:'桌面',
    palette_label:'工作区配色', palette_fixed:'固定明暗的配色', palette_reset:'恢复默认配色', palette_light_dark_preset:'应用 Light / Dark 预设',
    settings_grp_general:'通用与外观', settings_grp_layout:'布局与圆角', settings_grp_code:'代码高亮',
    settings_back:'返回对话', settings_nav_general:'常规', settings_nav_tools:'扩展与系统',
    settings_grp_connection:'提供商与连接', settings_grp_model_output:'模型与输出', settings_grp_accounts:'账号与网络', settings_grp_diagnostics:'能力诊断与缓存',
    settings_grp_mcp:'已连接的 MCP 服务器', settings_grp_scan:'扫描目标与执行策略',
    settings_desc_model:'选择模型提供商、配置密钥或账号登录，并检查当前模型的真实能力。',
    settings_desc_usage:'查看本机及关联账号的 Token 消耗趋势、额度窗口与缓存命中率。',
    settings_desc_appearance:'定制明暗主题、界面风格、配色预设、字体排版与代码语法高亮。',
    settings_desc_mcp:'管理已接入的外部 MCP 工具服务，使其无缝并入 Agent 工具台。',
    settings_desc_scan:'配置默认扫描目标 URL、步骤上限、技能剧本与 HTTP 代理。',
    settings_desc_windows:'调整桌面端窗口关闭行为、开机启动、菜单集成与渲染策略。',
    code_palette:'代码配色主题', code_palette_hint:'用于代码查看器和对话中的代码块',
    clear_replies:'清晰回复', clear_hint:'优先给出结论，简短回答简单问题，区分实测与估算。', language:'语言', theme:'主题', appearance:'外观与语言', usage_quota:'额度与用量', usage_quota_title:'账号额度与 Token 统计', theme_system:'跟随系统', chrome_style:'界面风格', chrome_style_quiet:'静谧极简', chrome_style_classic:'经典', density:'界面密度', density_standard:'标准', density_compact:'紧凑', radius_style:'圆角风格', radius_standard:'标准', radius_soft:'圆润', radius_sharp:'利落', theme_light:'Light', theme_dark:'Dark', manage_plugins:'管理插件', clear_chat:'清除对话',
    clear_history:'清空', delete:'删除',
    model_config:'模型配置', provider:'提供商', custom_provider:'自定义', model:'模型',
    scope_mode:'目标范围不受主机白名单限制，仅检查 URL 格式。',
    ollama_url:'Ollama 地址', base_url:'接口地址', api_key:'API Key', proxy:'代理',
    scan_config:'扫描配置', target_url:'目标 URL', max_steps:'最大步骤', rate_limit:'速率限制',
    playbook:'技能', ai_driven:'AI 驱动', start_scan:'开始扫描', stop:'停止',
    files:'文件', drop_zone:'拖放文件或点击上传', analyze:'分析', strings:'字符串', image:'图像',
    ready:'就绪', scanning:'扫描中', complete:'已完成', failed:'失败', tools:'工具',
    settings:'设置',
    status_completed:'已完成', status_failed:'失败', status_cancelled:'已取消', status_running:'运行中',
    agent_panel:'Agent 面板',
    agent_panel_sub:'工具调度与运行观测',
    tool_orchestrator:'Tool Orchestrator',
    tool_search:'搜索工具...',
    all_tools:'全部',
    no_tools:'没有匹配的工具',
    quick_recon:'快速侦察',
    quick_audit:'基线审计',
    quick_map:'路径发现',
    quick_verify:'外部验证',
    stage_recon:'侦察',
    stage_map:'映射',
    stage_audit:'审计',
    stage_attack:'验证',
    stage_external:'外部',
    impact_safe:'低扰动',
    impact_medium:'中等',
    impact_high:'高强度',
    recommended:'推荐',
    tab_tools:'工具',
    tab_files:'文件',
    tab_runs:'运行',
    tab_chat:'对话', tab_scanner:'扫描器', tab_reports:'报告',
    mcp:'MCP', mcp_hint:'连接外部 MCP 服务器，其工具将并入 Agent 工具台。', mcp_name:'名称', mcp_command:'stdio 命令', mcp_url:'HTTP 地址', mcp_add:'添加服务器',
    mcp_connected:'已连接', mcp_failed:'连接失败', mcp_removed:'已移除 MCP 服务器', mcp_added:'MCP 服务器已添加', mcp_tools:'个工具',
    mcp_empty:'尚未配置 MCP 服务器', mcp_confirm_remove:'移除该 MCP 服务器？',
    ext_plugins_title:'插件', ext_plugins_sub:'连接外部 MCP 服务器，其工具以 mcp__服务器名__工具名 并入 Agent 工具台。',
    ext_skills_title:'Skills', ext_skills_sub:'扫描技能包：选定后按预设工具序列执行，留空则由 AI 自主规划。',
    ext_add:'添加', ext_name:'名称', ext_command:'命令（含参数）', ext_url:'或 HTTP 地址', ext_env:'环境变量（JSON，可选）',
    ext_env_hint:'例如 {"PYTHONPATH": "/path/to/src"}；stdio 子进程默认继承服务端环境。',
    ext_auto:'自动 · AI 自主规划', ext_selected:'已选用', ext_select:'选用', ext_manage:'管理插件',
    ext_no_plugins:'还没有连接任何插件。添加一个 MCP 服务器开始。', ext_no_skills:'暂无可用技能。',
    ext_plugins_count:'个插件', ext_plugins_none:'未连接插件', ext_back:'返回对话',
    ext_add_failed:'添加失败', ext_invalid:'请填写名称，并填写命令或 URL 之一', ext_skill_chosen:'已选用技能',
    input_placeholder:'向 ccode 发送消息…', send:'发送',
    toolkit:'工具集', scanner_empty_title:'扫描器', scanner_empty_desc:'使用右上角工具抽屉或从对话中启动完整扫描',
    reports_empty_title:'报告', reports_empty_desc:'完成扫描后此处将显示漏洞报告',
    // Tool categories & names
    disc:'发现', audit:'审计', auth:'认证', inj:'注入', ext:'外部',
    fingerprint:'指纹识别', waf_detect:'WAF 检测', directory_bruteforce:'目录爆破',
    crawl_js:'JS 爬取', discover_params:'参数发现', subdomain_guess:'子域名猜测', port_scan:'端口扫描',
    headers_analyze:'响应头分析', cookie_analyze:'Cookie 分析', cors_test:'CORS 测试',
    csrf_check:'CSRF 检测', secrets_scan:'密钥扫描',
    sql_injection_test:'SQL 注入', xss_test:'XSS 测试', ssti_test:'SSTI 测试',
    weak_password_test:'弱口令审计', burp_weak_password_replay:'Burp 弱口令重放',
    xxe_test:'XXE 测试', ssrf_test:'SSRF 测试', nosql_injection_test:'NoSQL 注入',
    command_injection_test:'命令注入', lfi_test:'LFI 测试', rce_test:'RCE 测试',
    run_sqlmap:'sqlmap', run_nuclei:'Nuclei', run_external_dirscan:'ffuf 目录扫描',
    http_request:'HTTP 请求', note:'记录', finish:'结束', generate_report:'生成报告',
    host_info:'主机信息', host_control:'主机控制', host_file_read:'读取主机文件', host_file_list:'列出主机文件',
    view_session:'查看会话', clear_session:'清空会话',
    // Status messages
    select_model:'请先在侧边栏选择或输入模型名称',
    enter_target:'请在侧边栏输入目标 URL',
    enter_target_tool:'请先输入目标 URL',
    scan_starting:'正在启动扫描...',
    scan_started:'扫描已启动',
    scan_stopped:'扫描已停止',
    scan_cancel_failed:'取消扫描失败：',
    scan_failed:'扫描启动失败',
    scan_failed_msg:'扫描失败',
    upload_failed:'上传失败',
    file_uploaded:'文件已上传: ',
    analysis_failed:'分析失败',
    strings_failed:'提取失败',
    image_failed:'图像分析失败: ',
    chat_error:'对话错误: ',
    connection_failed:'连接失败',
    typing:'思考中...',
    run:'运行',
    settings_saved_hint:'设置将自动保存到浏览器',
    no_model:'未选择模型',
    empty_response:'(空响应)',
    scan_target:'扫描目标',
    scan_history:'扫描历史',
    report_title:'漏洞报告',
    drop_hint:'释放文件以上传分析',
    drop_sub:'支持图片、视频、文档、代码等',
    share:'分享',
    new_thread:'新建对话',
    thread_history:'对话历史',
    no_threads:'暂无历史对话', no_thread_matches:'没有匹配的对话',
    edited_file:'Edited a file',
    web_preview:'Web preview',
    copy:'复制',
    copied:'已复制',
    quote:'引用',
    tool_output:'工具输出',
    open_settings:'打开模型设置',
    auth_error_title:'模型认证失败',
    auth_error_body:'API Key 无效、缺失或没有权限。请检查模型配置后重试。',
    model_error_title:'模型请求失败',
    waiting_model:'等待模型响应',
    composer_empty:'输入消息或粘贴请求包',
    composer_chars:'字符',
    no_target:'未设置目标',
    quick_scan:'扫描目标',
    quick_weak:'弱口令检测',
    quick_burp:'分析抓包',
    quick_report:'查看报告',
    no_scan_history:'暂无扫描历史',
    recent_scans:'最近扫描',
    view_all:'查看全部',
    collapse:'收起',
    vuln_short:'漏洞',
    total:'总计',
    test_connection:'测试连接',
    model_ready:'模型可用',
    model_missing:'未选择模型',
    key_missing:'API Key 未填写',
    confirm_high:'高强度工具，建议确认目标和授权范围后运行。',
    view_runs:'查看运行',
    view_report:'查看报告',
    replay_burp:'重放弱口令',
    target_fixed:'已修正目标地址',
    outputs:'输出', sources:'来源',
    artifact_status:'尚无产物', artifact_help:'对话生成的代码和文档会显示在这里。',
    outputs_help:'运行任务后，在这里查看输出和日志。', sources_help:'使用输入框旁的加号添加文件。',
    no_outputs:'暂无输出', no_files:'暂无附件',
    settings_sub:'模型 · 目标 · 运行时',
    model_invalid_action_title:'模型返回了非法指令',
    model_invalid_action_body:'模型连续 3 次没有返回合法的 JSON 工具指令（缺少 tool 字段）。当前模型很可能无法生成 ccode 所需的结构化工具调用，建议换一个更强 / 非 abliterated 的模型后重试。',
    switch_model:'切换模型',
    dismiss:'忽略',
    deep_think:'深度思考', deep_hint:'提供关键依据摘要，再给出回复',
    deep_thinking:'深度思考中…', deep_on:'深度思考已开启', deep_off:'深度思考已关闭',
    regenerate:'重新生成', nothing_to_regen:'没有可重新生成的回复', no_active_run:'当前没有运行中的扫描',
    palette_ph:'搜索命令或对话…', unknown_cmd:'未知命令',
    grp_chat:'对话', grp_scan:'扫描', grp_tools:'工具', grp_ui:'界面',
    cmd_new:'新建对话', cmd_clear:'清除对话', cmd_help:'帮助', cmd_scan:'开始扫描', cmd_stop:'停止扫描',
    cmd_report:'查看漏洞报告', cmd_settings:'打开设置', cmd_plugins:'插件', cmd_skills:'Skills',
    cmd_tools:'工具面板', cmd_outputs:'输出面板', cmd_target:'设置扫描目标',
    tp_save:'保存', tp_recent:'最近使用', tp_more:'扫描参数与代理设置 →',
    tp_placeholder:'目标 URL，如 http://127.0.0.1:8080', tp_no_recent:'暂无历史目标',
    tp_saved:'目标已更新', suggest_title:'试试这些',
    cmd_theme:'切换主题', cmd_lang:'切换语言', cmd_recon:'快速侦察', cmd_baseline:'基线审计',
    task_run:'任务执行', step_view:'查看', out_copy:'复制', steps_unit:'步',
    proc_title:'执行过程', proc_cmd:'运行命令', proc_think:'思考', proc_tool:'调用工具',
    proc_count:'已执行工具', proc_times:'次',
    task_done:'任务', task_done_suffix:'已完成', task_hint:'发送消息创建任务，/ 调用指令，@ 文件或会话',
    turn_waiting_hint:'等待模型响应…工具调用会实时显示在这里', turn_no_tools:'本轮没有工具调用',
    cmd_dirmap:'路径发现', cmd_nuclei:'外部验证', cmd_terminal:'终端面板',
    terminal:'终端', term_policy:'权限', term_policy_safe:'需确认', term_policy_trust:'完全信任', term_policy_off:'已禁用',
    term_tools:'工具', term_clear:'清空', term_run:'运行',
    term_pending_title:'Agent 请求执行命令', term_allow:'允许', term_deny:'拒绝',
    term_badge_agent:'Agent', term_badge_user:'你', term_badge_approved:'你·已批准',
    term_denied:'已拒绝', term_pending:'待确认', term_timeout:'超时', term_running:'运行中', term_exited:'已退出',
    term_empty:'终端已连接。Agent 与你共享这个会话 —— 当前目录、历史与环境都会保留。',
    term_placeholder:'输入命令，Enter 运行', term_tools_hint:'可用 CLI 工具', term_policy_changed:'终端权限已更新',
  },
  en: {
    tagline:'Autonomous Pentest Agent',
    pinned:'Pinned', no_pinned:'No pinned chats', pin:'Pin', unpin:'Unpin', projects:'Projects', recents:'Recents',
    nav_history:'All chats', nav_studio:'Task studio', ws_code:'Code', ws_find:'Find', ws_compact:'Compact', ws_export:'Export', ws_keys:'Shortcuts',
    nav_chat:'Chat', nav_tools:'Tools', nav_plugins:'Plugins', nav_skills:'Skills', nav_board:'Board', nav_browser:'Browser', nav_settings:'Settings', nav_desktop:'Desktop', nav_theme:'Light / Dark',
    view_chat:'Chat', view_trace:'Trajectory', trace_duration:'Duration', trace_turns:'Turns', trace_calls:'Calls', trace_subcalls:'Subcalls',
    panel_artifacts:'Artifacts', panel_outputs:'Outputs', panel_sources:'Sources', panel_tools:'Tools', panel_agents:'Agents', panel_computer:'Desktop',
    palette_label:'Workspace palette', palette_fixed:'Fixed Light and Dark palettes', palette_reset:'Default palette', palette_light_dark_preset:'Apply Light / Dark',
    settings_grp_general:'General & theme', settings_grp_layout:'Layout & corners', settings_grp_code:'Code highlighting',
    settings_back:'Back to app', settings_nav_general:'General', settings_nav_tools:'Integrations',
    settings_grp_connection:'Provider & connection', settings_grp_model_output:'Model & output', settings_grp_accounts:'Accounts & proxy', settings_grp_diagnostics:'Capabilities & cache',
    settings_grp_mcp:'Connected MCP servers', settings_grp_scan:'Target & execution policy',
    settings_desc_model:'Configure model providers, credentials, account sign-in, and inspect live capabilities.',
    settings_desc_usage:'Track token consumption trends, quota windows, and prompt cache hit rates.',
    settings_desc_appearance:'Customize Light and Dark themes, chrome style, typography, density, and syntax themes.',
    settings_desc_mcp:'Connect external MCP tool servers and expose them inside the Agent workbench.',
    settings_desc_scan:'Configure default target URL, step budget, skill playbook, and inspection proxy.',
    settings_desc_windows:'Manage native window close behavior, login startup, shell integration, and rendering.',
    code_palette:'Code theme', code_palette_hint:'Used in the code viewer and chat code blocks',
    clear_replies:'Clear replies', clear_hint:'Lead with the answer, keep simple replies short and distinguish results from estimates.', language:'Language', theme:'Theme', appearance:'Appearance', usage_quota:'Quota & Usage', usage_quota_title:'Account Quotas & Token Usage', theme_system:'System', chrome_style:'Interface style', chrome_style_quiet:'Quiet', chrome_style_classic:'Classic', density:'Density', density_standard:'Standard', density_compact:'Compact', radius_style:'Corner Radius', radius_standard:'Standard', radius_soft:'Soft', radius_sharp:'Sharp', theme_light:'Light', theme_dark:'Dark', manage_plugins:'Manage plugins', clear_chat:'Clear chat',
    clear_history:'Clear', delete:'Delete',
    model_config:'Model Config', provider:'Provider', custom_provider:'Custom', model:'Model',
    scope_mode:'No host allowlist is enforced; URLs are checked for format only.',
    ollama_url:'Ollama URL', base_url:'Base URL', api_key:'API Key', proxy:'Proxy',
    scan_config:'Scan Config', target_url:'Target URL', max_steps:'Max Steps', rate_limit:'Rate Limit',
    playbook:'Skill', ai_driven:'AI Driven', start_scan:'Start Scan', stop:'Stop',
    files:'Files', drop_zone:'Drop files or click to upload', analyze:'Analyze', strings:'Strings', image:'Image',
    ready:'Ready', scanning:'Scanning', complete:'Complete', failed:'Failed', tools:'Tools',
    settings:'Settings',
    status_completed:'completed', status_failed:'failed', status_cancelled:'cancelled', status_running:'running',
    model_invalid_action_title:'Model returned an invalid action',
    model_invalid_action_body:'The model failed to return a valid JSON tool action 3 times in a row (missing the required "tool" field). The current model likely cannot produce the structured tool calls ccode needs — switch to a stronger or non-abliterated model and retry.',
    switch_model:'Switch model',
    dismiss:'Dismiss',
    deep_think:'Deep Think', deep_hint:'Reason fully before answering',
    deep_thinking:'Deep thinking…', deep_on:'Deep Think on', deep_off:'Deep Think off',
    regenerate:'Regenerate', nothing_to_regen:'Nothing to regenerate', no_active_run:'No scan is running',
    palette_ph:'Search commands or chats…', unknown_cmd:'Unknown command',
    grp_chat:'Chat', grp_scan:'Scan', grp_tools:'Tools', grp_ui:'Interface',
    cmd_new:'New chat', cmd_clear:'Clear chat', cmd_help:'Help', cmd_scan:'Start scan', cmd_stop:'Stop scan',
    cmd_report:'Open report', cmd_settings:'Open settings', cmd_plugins:'Plugins', cmd_skills:'Skills',
    cmd_tools:'Tool panel', cmd_outputs:'Outputs panel', cmd_target:'Set scan target',
    tp_save:'Save', tp_recent:'Recent', tp_more:'Scan options & proxy →',
    tp_placeholder:'Target URL, e.g. http://127.0.0.1:8080', tp_no_recent:'No recent targets',
    tp_saved:'Target updated', suggest_title:'Try these',
    cmd_theme:'Toggle theme', cmd_lang:'Toggle language', cmd_recon:'Quick recon', cmd_baseline:'Baseline audit',
    task_run:'Task run', step_view:'View', out_copy:'Copy', steps_unit:'steps',
    proc_title:'Process', proc_cmd:'Run command', proc_think:'Thinking', proc_tool:'Tool call',
    proc_count:'Executed', proc_times:'tool calls',
    task_done:'Task', task_done_suffix:'completed', task_hint:'Send a message to create a task, / for commands, @ for files or chats',
    turn_waiting_hint:'Waiting for the model… tool calls will appear here live', turn_no_tools:'No tool calls this turn',
    cmd_dirmap:'Path discovery', cmd_nuclei:'External verify', cmd_terminal:'Terminal panel',
    terminal:'Terminal', term_policy:'Policy', term_policy_safe:'Confirm', term_policy_trust:'Trust', term_policy_off:'Off',
    term_tools:'Tools', term_clear:'Clear', term_run:'Run',
    term_pending_title:'Agent wants to run', term_allow:'Allow', term_deny:'Deny',
    term_badge_agent:'Agent', term_badge_user:'You', term_badge_approved:'You · approved',
    term_denied:'Denied', term_pending:'Pending', term_timeout:'Timeout', term_running:'Running', term_exited:'Exited',
    term_empty:'Terminal attached. The agent shares this session — cwd, history and env persist.',
    term_placeholder:'Type a command, Enter to run', term_tools_hint:'Available CLI tools', term_policy_changed:'Terminal policy updated',
    agent_panel:'Agent Panel',
    agent_panel_sub:'Tool dispatch and run telemetry',
    tool_orchestrator:'Tool Orchestrator',
    tool_search:'Search tools...',
    all_tools:'All',
    no_tools:'No matching tools',
    quick_recon:'Quick recon',
    quick_audit:'Baseline audit',
    quick_map:'Path discovery',
    quick_verify:'External verify',
    stage_recon:'Recon',
    stage_map:'Map',
    stage_audit:'Audit',
    stage_attack:'Verify',
    stage_external:'External',
    impact_safe:'low impact',
    impact_medium:'medium',
    impact_high:'high intensity',
    recommended:'recommended',
    tab_tools:'Tools',
    tab_files:'Files',
    tab_runs:'Runs',
    tab_chat:'Chat', tab_scanner:'Scanner', tab_reports:'Reports',
    input_placeholder:'Ask anything', send:'Send',
    mcp:'MCP', mcp_hint:'Connect external MCP servers; their tools join the agent toolset.', mcp_name:'Name', mcp_command:'stdio command', mcp_url:'HTTP URL', mcp_add:'Add server',
    mcp_connected:'connected', mcp_failed:'connection failed', mcp_removed:'MCP server removed', mcp_added:'MCP server added', mcp_tools:'tools',
    mcp_empty:'No MCP servers configured', mcp_confirm_remove:'Remove this MCP server?',
    ext_plugins_title:'Plugins', ext_plugins_sub:'Connect external MCP servers; their tools join the agent toolset as mcp__server__tool.',
    ext_skills_title:'Skills', ext_skills_sub:'Scan skill packs: run a preset tool sequence, or leave it automatic for AI planning.',
    ext_add:'Add', ext_name:'Name', ext_command:'Command (with args)', ext_url:'or HTTP URL', ext_env:'Environment (JSON, optional)',
    ext_env_hint:'e.g. {"PYTHONPATH": "/path/to/src"}; stdio children inherit the server env by default.',
    ext_auto:'Automatic · AI plans', ext_selected:'Selected', ext_select:'Select', ext_manage:'Manage plugins',
    ext_no_plugins:'No plugins connected yet. Add an MCP server to start.', ext_no_skills:'No skills available.',
    ext_plugins_count:'plugins', ext_plugins_none:'No plugins', ext_back:'Back to chat',
    ext_add_failed:'Add failed', ext_invalid:'Enter a name plus a command or URL', ext_skill_chosen:'Skill selected',
    toolkit:'Toolkit', scanner_empty_title:'Scanner', scanner_empty_desc:'Use the Tools drawer or run a full scan from Chat',
    reports_empty_title:'Reports', reports_empty_desc:'Complete a scan to see vulnerability reports here',
    // Tool categories
    disc:'disc', audit:'audit', auth:'auth', inj:'inj', ext:'ext',
    fingerprint:'Fingerprint', waf_detect:'WAF Detect', directory_bruteforce:'Dir Bruteforce',
    crawl_js:'Crawl JS', discover_params:'Discover Params', subdomain_guess:'Subdomain Guess', port_scan:'Port Scan',
    headers_analyze:'Headers Analyze', cookie_analyze:'Cookie Analyze', cors_test:'CORS Test',
    csrf_check:'CSRF Check', secrets_scan:'Secrets Scan',
    sql_injection_test:'SQL Injection', xss_test:'XSS Test', ssti_test:'SSTI Test',
    weak_password_test:'Weak Password', burp_weak_password_replay:'Burp Replay',
    xxe_test:'XXE Test', ssrf_test:'SSRF Test', nosql_injection_test:'NoSQL Injection',
    command_injection_test:'Cmd Injection', lfi_test:'LFI Test', rce_test:'RCE Test',
    run_sqlmap:'sqlmap', run_nuclei:'Nuclei', run_external_dirscan:'ffuf Dirscan',
    http_request:'HTTP request', note:'Note', finish:'Finish', generate_report:'Generate report',
    host_info:'Host info', host_control:'Host control', host_file_read:'Host file read', host_file_list:'Host file list',
    view_session:'View session', clear_session:'Clear session',
    // Status messages
    select_model:'Please select or enter a model name in the sidebar',
    enter_target:'Enter a target URL in the sidebar',
    enter_target_tool:'Enter a target URL first',
    scan_starting:'Starting scan...',
    scan_started:'Scan started',
    scan_stopped:'Scan stopped',
    scan_cancel_failed:'Failed to cancel scan: ',
    scan_failed:'Failed to start scan',
    scan_failed_msg:'Scan failed',
    upload_failed:'Upload failed',
    file_uploaded:'File uploaded: ',
    analysis_failed:'Analysis failed',
    strings_failed:'Failed',
    image_failed:'Image analysis failed: ',
    chat_error:'Chat error: ',
    connection_failed:'Connection failed',
    typing:'Thinking...',
    run:'Run',
    settings_saved_hint:'Settings auto-saved to browser',
    no_model:'No model selected',
    empty_response:'(empty response)',
    scan_target:'Scan Target',
    scan_history:'Scan History',
    report_title:'Vulnerability Report',
    drop_hint:'Drop files to upload for analysis',
    drop_sub:'Supports images, videos, documents, code, etc.',
    share:'Share',
    new_thread:'New chat',
    thread_history:'Conversation history',
    no_threads:'No conversations yet', no_thread_matches:'No matching conversations',
    edited_file:'Edited a file',
    web_preview:'Web preview',
    copy:'Copy',
    copied:'Copied',
    quote:'Quote',
    tool_output:'Tool output',
    open_settings:'Open model settings',
    auth_error_title:'Model authentication failed',
    auth_error_body:'The API key is missing, invalid, or does not have permission. Check Model Config and try again.',
    model_error_title:'Model request failed',
    waiting_model:'Waiting for model',
    composer_empty:'Type a message or paste a request',
    composer_chars:'chars',
    no_target:'No target',
    quick_scan:'Scan target',
    quick_weak:'Weak password',
    quick_burp:'Analyze packet',
    quick_report:'View report',
    no_scan_history:'No scan history',
    recent_scans:'Recent scans',
    view_all:'View all',
    collapse:'Collapse',
    vuln_short:'vulns',
    total:'Total',
    test_connection:'Test',
    model_ready:'Model ready',
    model_missing:'No model selected',
    key_missing:'API key missing',
    confirm_high:'High intensity tool. Confirm target and authorization before running.',
    view_runs:'View runs',
    view_report:'View report',
    replay_burp:'Replay weak passwords',
    target_fixed:'Target normalized',
    outputs:'Outputs', sources:'Sources',
    artifact_status:'No artifacts yet', artifact_help:'Code and documents generated in this chat will appear here.',
    outputs_help:'Run a task to see its output and logs here.', sources_help:'Use the plus button in the composer to attach a file.',
    no_outputs:'No outputs yet', no_files:'No files attached',
    settings_sub:'Model · Target · Runtime',
  }
};

function t(key) { return (I[lang] && I[lang][key]) || key; }

function updateLang(initial = false) {
  lang = localStorage.getItem('cyberfox_lang') || 'zh';
  // Update lang switch UI
  document.querySelectorAll('#langSwitch [data-lang]').forEach(button => {
    const active = button.dataset.lang === lang;
    button.classList.toggle('on', active);
    button.setAttribute('aria-pressed', String(active));
  });
  // Update all data-i18n elements
  document.querySelectorAll('[data-i18n]').forEach(el => {
    const key = el.dataset.i18n;
    if ((el.tagName === 'INPUT' || el.tagName === 'TEXTAREA') && el.dataset.i18nPlaceholder) {
      el.placeholder = t(el.dataset.i18nPlaceholder);
    } else if (el.tagName === 'OPTION') {
    } else {
      el.textContent = t(key);
    }
  });
  // Update placeholder inputs
  document.querySelectorAll('[data-i18n-placeholder]').forEach(el => {
    el.placeholder = t(el.dataset.i18nPlaceholder);
  });
  $('userInput')?.setAttribute('aria-label', t('input_placeholder'));
  if (!initial) {
    document.dispatchEvent(new CustomEvent('ccode:language'));
    if (typeof updateSandboxButton === 'function') updateSandboxButton();
    if (typeof renderChatMode === 'function') renderChatMode(true);
  }
  // Update custom provider option text
  var customOpt = document.querySelector('#providerSelect option[data-i18n="custom_provider"]');
  if (customOpt) customOpt.textContent = t('custom_provider');
  // Update AI-driven option
  var aiOpt = document.querySelector('#playbookSelect option[data-i18n="ai_driven"]');
  if (aiOpt) aiOpt.textContent = t('ai_driven');
  if (!initial) {
    renderThreadList();
    renderChatRail();
    if ($('chatMessages')?.querySelector('.project-start')) drawGreeting();
  }
  window.ccodeUpdateTelemetry?.();
  // Update status label
  var sl = document.getElementById('statusLabel');
  if (sl && sl.dataset.i18n) sl.textContent = t(sl.dataset.i18n);
  // Update report modal title
  var rt = document.querySelector('#reportOverlay .modal-hdr h3');
  if (rt && rt.dataset.i18n) rt.textContent = t(rt.dataset.i18n);
  // Rebuild the skill picker (category labels + step-count suffix)
  if (SKILLS_LIST) renderSkillPicker();
}

// ---- State ----
let activeRunId = null, pollTimer = null, selectedFileId = null;
let runStream = null;      // EventSource for live run events
let lastEventId = 0;       // cursor for incremental reads / reconnect
let uploadedFiles = {}, selectedModel = null, conversationId = null;
let pendingSuggestedModel = null;     // applied once the Ollama model list loads
let suggestedModelForSwitch = null;   // carried from an invalid-action run result
let currentTab = 'chat', vulnCache = [], activeReportRunId = null;
let selectedProvider = 'ollama';
let providerModels = {};
const providerKeys = {};
let savedCredentials = {};
let apiKeySaveTimer = 0;

function hasProviderKey(prov = selectedProvider) {
  if (!prov || prov === 'ollama') return true;
  if (prov === selectedProvider && $('apiKey')?.value?.trim()) return true;
  if ((providerKeys[prov] || '').trim()) return true;
  const cred = savedCredentials[prov];
  return Boolean(cred && (cred.saved || cred.env_configured));
}

function renderApiKeyStatus() {
  const input = $('apiKey');
  const box = $('apiKeyStatus');
  const prov = selectedProvider;
  const zh = typeof lang === 'undefined' || lang === 'zh';
  const cred = savedCredentials[prov] || null;
  if (input) {
    if (cred?.saved) {
      input.placeholder = zh
        ? `已加密保存 (${cred.masked}) · 留空保持不变，输入新 Key 覆盖`
        : `Saved securely (${cred.masked}) · Leave blank to keep`;
    } else if (cred?.env_configured) {
      input.placeholder = zh
        ? `已检测到环境变量 (${cred.masked}) · 输入可覆盖保存`
        : `Using env var (${cred.masked}) · Enter key to override`;
    } else {
      input.placeholder = zh
        ? '输入 API Key（自动加密保存至本机，重启不丢失）'
        : 'Enter API Key (saved encrypted locally across restarts)';
    }
  }
  if (!box) return;
  if (!prov || prov === 'ollama' || (!cred?.saved && !cred?.env_configured)) {
    box.hidden = true;
    box.replaceChildren();
    return;
  }
  box.hidden = false;
  const label = cred.saved
    ? (zh ? `✓ 已${cred.encrypted ? '加密' : ''}保存在本机 · ${cred.masked}` : `✓ Saved locally · ${cred.masked}`)
    : (zh ? `✓ 已使用系统环境变量 · ${cred.masked}` : `✓ Using env var · ${cred.masked}`);
  box.innerHTML = `<span class="aks-text">${esc(label)}</span>` +
    (cred.saved ? `<button type="button" class="aks-clear" id="clearApiKeyBtn">${zh ? '清除' : 'Clear'}</button>` : '');
  box.querySelector('#clearApiKeyBtn')?.addEventListener('click', async () => {
    await deleteSavedApiKey(prov);
  });
}

async function loadSavedCredentials() {
  try {
    const d = await apiJson('/api/credentials');
    savedCredentials = d.credentials || {};
    renderApiKeyStatus();
    updateConnectionStatus();
    if (selectedProvider !== 'ollama' && hasProviderKey(selectedProvider) && typeof window.ccodeRefreshCloudModels === 'function') {
      window.ccodeRefreshCloudModels(selectedProvider, true);
    }
  } catch {}
}

async function persistApiKey(prov, rawKey) {
  const targetProv = prov || selectedProvider;
  const clean = String(rawKey || '').trim();
  if (!targetProv || targetProv === 'ollama' || !clean) return;
  try {
    const d = await apiJson('/api/credentials', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ provider: targetProv, api_key: clean }),
    });
    savedCredentials = d.credentials || savedCredentials;
    renderApiKeyStatus();
    updateConnectionStatus();
  } catch {}
  if (typeof window.ccodeRefreshCloudModels === 'function') {
    window.ccodeRefreshCloudModels(targetProv, true);
  }
}

async function deleteSavedApiKey(prov) {
  const targetProv = prov || selectedProvider;
  if (!targetProv || targetProv === 'ollama') return;
  try {
    const d = await apiJson('/api/credentials/' + encodeURIComponent(targetProv), { method: 'DELETE' });
    savedCredentials = d.credentials || {};
    delete providerKeys[targetProv];
    if (targetProv === selectedProvider && $('apiKey')) $('apiKey').value = '';
    renderApiKeyStatus();
    updateConnectionStatus();
    toast((typeof lang === 'undefined' || lang === 'zh') ? '已清除本机保存的 API Key' : 'Cleared saved API Key', 'inf');
  } catch (e) {
    toast(e.message, 'err');
  }
}
let chatHistory = [];  // persisted message log
let currentThreadKey = localStorage.getItem('cyberfox_current_thread') || null;
let threadNavigation = 0;
let savingThreadSnapshot = false;
let snapshotSaveWarned = false;
let renderedRunEvents = new Set();
let pendingTool = null;
let activeReportData = null;
let reportFilter = 'all';

// ---- Settings persistence ----
function saveSettings() {
  const s = {
    provider: selectedProvider,
    provider_models: { ...providerModels, [selectedProvider]: getModel() ||
      (typeof bootstraps !== 'undefined' && bootstraps.has(selectedProvider) ? providerModels[selectedProvider] : '') },
    ollama_url: $('ollamaUrl').value,
    custom_url: $('customBaseUrl').value,
    model_custom: $('modelCustom').value,
    model_select: $('modelSelect') ? $('modelSelect').value : '',
    max_output_tokens: $('maxOutputTokens') ? $('maxOutputTokens').value : '0',
    target_url: $('targetUrl').value,
    max_steps: $('maxSteps').value,
    proxy_url: $('proxyUrl').value,
    playbook: $('playbookSelect').value
  };
  localStorage.setItem('cyberfox_settings', JSON.stringify(s));
  updateTargetBadge();
  updateConnectionStatus();
  document.dispatchEvent(new Event('cyberfox:selection'));
}

// ---- Chat history persistence ----
function readThreads() {
  try {
    const raw = localStorage.getItem('cyberfox_threads');
    const list = raw ? JSON.parse(raw) : [];
    return Array.isArray(list) ? list : [];
  } catch(e) {
    return [];
  }
}

let threadTitles = null;
function indexThreadTitles(threads) {
  return threads.filter(thread => thread?.id && thread.title).map(({id, title}) => ({id, title}));
}
window.addEventListener('storage', event => {
  if (event.storageArea === localStorage && (event.key === 'cyberfox_threads' || event.key === null)) {
    threadTitles = null;
  }
});

function writeThreads(list) {
  const KEY = 'cyberfox_threads';
  const protectedThread = th => th.pinned || th.archived || th.id === currentThreadKey;
  let slots = 40 - list.filter(protectedThread).length;
  let next = list.filter(th => protectedThread(th) || slots-- > 0);
  const attempt = items => {
    try {
      localStorage.setItem(KEY, JSON.stringify(items));
      threadTitles = indexThreadTitles(items);
      return true;
    } catch (e) { return false; }
  };
  if (attempt(next)) return next;
  // Long sessions can exceed the localStorage quota. A failed write used to be
  // swallowed, silently freezing the whole thread list. Shed weight from the
  // least important data first and always keep the active thread intact.
  const slimMessage = (m, outputLimit) => {
    if (!m || !m.activity) return m;
    const activity = {...m.activity};
    if (Array.isArray(activity.steps)) activity.steps = activity.steps.map(s => ({...s, output: s && s.output ? String(s.output).slice(0, outputLimit) : s?.output}));
    if (Array.isArray(activity.changes)) activity.changes = activity.changes.map(c => ({...c, diff: c && c.diff ? String(c.diff).slice(0, outputLimit * 4) : c?.diff}));
    return {...m, activity};
  };
  const isActive = th => th.id === currentThreadKey;
  const stages = [
    items => items.map(th => isActive(th) ? th : {...th, messages: (th.messages || []).map(m => slimMessage(m, 300))}),
    items => items.map(th => isActive(th) ? th : {...th, messages: (th.messages || []).slice(-60).map(m => slimMessage(m, 120))}),
    items => items.map(th => isActive(th) ? {...th, messages: (th.messages || []).map(m => slimMessage(m, 600))} : th),
  ];
  for (const stage of stages) {
    next = stage(next);
    if (attempt(next)) { warnThreadQuota(); return next; }
  }
  // Drop the oldest unpinned, inactive threads one at a time.
  while (next.length > 1) {
    let idx = -1;
    for (let i = next.length - 1; i >= 0; i--) if (!protectedThread(next[i])) { idx = i; break; }
    if (idx < 0) break;
    next.splice(idx, 1);
    if (attempt(next)) { warnThreadQuota(); return next; }
  }
  next = next.map(th => ({...th, messages: (th.messages || []).slice(-80).map(m => slimMessage(m, 120))}));
  if (attempt(next)) { warnThreadQuota(); return next; }
  return false;
}

let threadQuotaWarned = false;
function warnThreadQuota() {
  if (threadQuotaWarned || typeof toast !== 'function') return;
  threadQuotaWarned = true;
  toast(lang === 'zh' ? '本地存储空间不足，已精简较早对话的工具输出以保留当前对话。' : 'Local storage is full; older tool output was trimmed to keep this conversation.', 'inf');
}

// Restoring a long thread used to re-render the history rail, re-scan
// artifacts and force a scroll layout once per message (O(n²)). Render the
// whole list first, then refresh the derived UI exactly once.
function renderHistoryList(list, prependTo, threads) {
  window.ccodeResetChatTree?.();
  const box = $('chatMessages');
  const fullList = Array.isArray(list) ? list : [];

  if (box && fullList.length > CHAT_VIRTUAL_THRESHOLD && window.CCodeVirtualList) {
    destroyChatVirtualList();
    box.innerHTML = '';
    const host = document.createElement('div');
    host.className = 'chat-vl-host';
    host.style.display = 'flex';
    host.style.flexDirection = 'column';
    host.dataset.virtualListHost = '1';
    box.appendChild(host);
    chatVirtualList = window.CCodeVirtualList.create({
      container: host,
      scrollContainer: $('chatScroll') || box,
      items: fullList,
      estimateHeight: (m) => {
        const len = String(m?.text || '').length;
        return Math.min(360, Math.max(56, 48 + Math.ceil(len / 90) * 22));
      },
      overscan: 8,
      threshold: CHAT_VIRTUAL_THRESHOLD,
      keyOf: (m, i) => (m && m.seq ? 'seq:' + m.seq : 'idx:' + i + ':' + (m?.type || '')),
      renderItem: (m) => buildHistoryMessageNode(m, box),
      onRangeChange: () => {
        if (!chatVirtualList || window.__ccodeVlDecorating) return;
        window.__ccodeVlDecorating = true;
        try { window.CcodeLongform?.decorate(); } finally { window.__ccodeVlDecorating = false; }
      },
      renderImmediately: false,
    });
    if (!prependTo) {
      chatVirtualList.scrollToIndex(fullList.length - 1, 'end');
    } else {
      chatVirtualList.refresh();
    }
    renderChatRail();
    if (!prependTo) { scrollDown(true); window.ccodeRestoreUsage?.(); }
    window.CcodeLongform?.refresh(threads);
    window.CcodeHistoryPages?.refresh();
    return;
  }

  destroyChatVirtualList();
  const prepend = prependTo && box && box.children.length === prependTo.length;
  let batch = fullList;
  const first = prepend && box.firstElementChild;
  if (prepend) {
    const retainedAt = list.indexOf(prependTo[0]);
    batch = retainedAt < 0 ? list : list.slice(0, retainedAt);
    const keep = list.length - batch.length;
    while (box.children.length > keep) box.lastElementChild.remove();
  } else if (box) box.innerHTML = '';
  window.__ccodeBulkRender = true;
  try {
    batch.forEach(m => {
      addChatDOM(m.type, m.text, null, m.activity, m.directory, m.media);
      const node = box?.lastElementChild;
      if (m.seq && node) node.dataset.historySeq = m.seq;
      if (first?.parentNode === box && node) box.insertBefore(node, first);
    });
  } finally {
    window.__ccodeBulkRender = false;
  }
  renderChatRail();
  if (!prependTo) { scrollDown(true); window.ccodeRestoreUsage?.(); }
  window.CcodeLongform?.refresh(threads);
  window.CcodeHistoryPages?.refresh();
}

const CHAT_VIRTUAL_THRESHOLD = 80;
let chatVirtualList = null;

function destroyChatVirtualList() {
  if (chatVirtualList) {
    chatVirtualList.destroy();
    chatVirtualList = null;
  }
}

if (typeof window !== 'undefined') {
  window.CCodeChatVirtual = {
    threshold: CHAT_VIRTUAL_THRESHOLD,
    getInstance: () => chatVirtualList,
    trim: () => chatVirtualList?.trimOffscreen?.() || 0,
  };
  window.CCodeIdleManager?.registerCache?.('chat-virtual-list', () => chatVirtualList?.trimOffscreen?.() || 0);
}

function buildHistoryMessageNode(m, box) {
  const prevBulk = window.__ccodeBulkRender;
  window.__ccodeBulkRender = true;
  const beforeLen = box ? box.children.length : 0;
  try {
    addChatDOM(m.type, m.text, null, m.activity, m.directory, m.media);
    const node = box && box.children.length > beforeLen ? box.lastElementChild : null;
    if (node) {
      if (m.seq) node.dataset.historySeq = m.seq;
      node.remove();
      return node;
    }
  } finally {
    window.__ccodeBulkRender = prevBulk;
  }
  const fallback = document.createElement('div');
  fallback.className = 'msg sy';
  fallback.textContent = String(m?.text || '');
  if (m?.seq) fallback.dataset.historySeq = m.seq;
  return fallback;
}

function threadTitle(messages) {
  const firstUser = (messages || []).find(m => m && (m.type === 'user' || m.t === 'user'));
  let text = (firstUser && (firstUser.text || firstUser.x)) || '';
  if (!String(text).trim() && Array.isArray(firstUser?.media) && firstUser.media.length) {
    const firstM = firstUser.media[0];
    const tag = firstM.kind === 'video'
      ? (lang === 'zh' ? '[视频] ' : '[Video] ')
      : firstM.kind === 'audio'
        ? (lang === 'zh' ? '[音频] ' : '[Audio] ')
        : (lang === 'zh' ? '[图片] ' : '[Image] ');
    const extra = firstUser.media.length > 1 ? ` +${firstUser.media.length - 1}` : '';
    text = tag + (firstM.filename || 'media') + extra;
  }
  return String(text || (lang === 'zh' ? '新的对话' : 'New conversation')).replace(/\s+/g, ' ').trim().slice(0, 44) || (lang === 'zh' ? '新的对话' : 'New conversation');
}

function threadSummary(messages) {
  const msg = (messages || []).slice().reverse().find(m => m && (m.type === 'agent' || m.type === 'result' || m.t === 'agent' || m.t === 'result'));
  const text = (msg && (msg.text || msg.x)) || (lang === 'zh' ? '已保存的对话' : 'Saved conversation');
  return String(text)
    .replace(/[`*_#>-]/g, '')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, 72) || (lang === 'zh' ? '已保存的对话' : 'Saved conversation');
}

function threadMeta(messages) {
  const hasFile = (messages || []).some(m => {
    const text = String((m && (m.text || m.x)) || '').toLowerCase();
    return text.includes('file') || text.includes('文件') || text.includes('index.html') || text.includes('.js') || text.includes('.py') || text.includes('.css');
  });
  const hasTool = (messages || []).some(m => (m && (m.type === 'action' || m.t === 'action' || m.type === 'result' || m.t === 'result')));
  const bits = [t('web_preview')];
  if (hasFile) bits.push(t('edited_file'));
  if (hasTool) bits.push('Tools');
  return bits.join('  /  ');
}

function persistThreadSnapshot() {
  const snapshotHistory = window.CcodeHistoryPages?.latestFor(conversationId) || chatHistory;
  if (!snapshotHistory.length) return;
  if (savingThreadSnapshot) return;
  savingThreadSnapshot = true;
  try {
    const threads = readThreads();
    const active = threads.find(th => th.id === currentThreadKey);
    const mismatch = active?.conv_id && active.conv_id !== conversationId;
    const key = (mismatch ? null : currentThreadKey) || 'thread_' + crypto.randomUUID();
    currentThreadKey = key;
    const list = threads.filter(th => th.id !== key);
    const prev = threads.find(th => th.id === key);
    list.unshift({
      id: key,
      title: prev && prev.custom_title ? prev.title : threadTitle(snapshotHistory),
      custom_title: !!(prev && prev.custom_title),
      summary: threadSummary(snapshotHistory),
      meta: threadMeta(snapshotHistory),
      updated_at: Date.now(),
      conv_id: conversationId || '',
      file_id: selectedFileId,
      office_scope: selectedFileId ? window.ccodeOffice?.scope(selectedFileId) : undefined,
      pinned: prev && prev.pinned ? true : false,
      archived: !!prev?.archived,
      branch: prev && prev.branch ? prev.branch : undefined,
      project_root: prev && prev.project_root ? prev.project_root : undefined,
      messages: snapshotHistory.slice(-200)
    });
    const saved = writeThreads(list);
    if (!saved) {
      if (!snapshotSaveWarned) {
        snapshotSaveWarned = true;
        toast(lang === 'zh' ? '本次会话快照未能保存到本机。' : 'This conversation snapshot could not be saved locally.', 'err');
      }
      return;
    }
    snapshotSaveWarned = false;
    try {
      localStorage.setItem('cyberfox_current_thread', key);
    } catch {
      // The conversation itself is saved even if the resume pointer cannot fit.
    }
    renderThreadList(saved);
    renderChatRail();
    return true;
  } finally {
    savingThreadSnapshot = false;
  }
}

// Renders thread rows into a container; empty lists show a localized hint.
// Pinned threads render into #pinnedList, the rest into #threadList.
function threadProjectPath(th) {
  if (!th) return '';
  if (th.project_root) return th.project_root;
  try { return th.conv_id ? (localStorage.getItem('ccode_folder_' + th.conv_id) || '') : ''; } catch { return ''; }
}

function fmtThreadTime(value) {
  const date = value ? new Date(value) : null;
  if (!date || Number.isNaN(date.getTime())) return lang === 'zh' ? '刚刚' : 'now';
  const delta = Math.max(0, Date.now() - date.getTime());
  const minute = 60000;
  const hour = 60 * minute;
  const day = 24 * hour;
  if (delta < minute) return lang === 'zh' ? '刚刚' : 'now';
  if (delta < hour) return Math.floor(delta / minute) + 'm';
  if (delta < day) return Math.floor(delta / hour) + 'h';
  if (delta < 7 * day) return Math.floor(delta / day) + 'd';
  return date.toLocaleDateString(lang === 'zh' ? 'zh-CN' : 'en-US', { month: 'short', day: 'numeric' });
}

function projectMonogram(label) {
  const clean = String(label || '').trim();
  if (!clean) return 'WS';
  const parts = clean.split(/[\s._-]+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return clean.slice(0, 2).toUpperCase();
}

function threadSnippetText(th) {
  const title = String(th?.title || '').trim();
  let raw = String(th?.summary || '').trim();
  if (!raw && Array.isArray(th?.messages) && th.messages.length) {
    const last = th.messages.slice().reverse().find(m => m && (m.type === 'agent' || m.type === 'result' || m.t === 'agent' || m.t === 'result'));
    if (last) raw = String(last.text || last.x || '').replace(/[`*_#>-]/g, '').replace(/\s+/g, ' ').trim();
  }
  if (!raw) return '';
  if (raw === title || raw === '已保存的对话' || raw === 'Saved conversation') return '';
  return raw.slice(0, 68);
}

function threadRowHtml(th, opts = {}) {
  const active = th.id === currentThreadKey ? ' active' : '';
  const current = active ? ' aria-current="true"' : '';
  const pinOn = th.pinned ? ' on' : '';
  const pinLabel = th.archived ? (lang === 'zh' ? '取消归档' : 'Unarchive') : th.pinned ? t('unpin') : t('pin');
  const snippet = threadSnippetText(th);
  const projPath = threadProjectPath(th);
  const projName = projPath ? (projPath.split(/[\\/]/).filter(Boolean).pop() || '') : '';
  const showProjChip = Boolean(opts.showFolderChip && projName);
  const hasSub = Boolean(snippet || showProjChip);
  const leadHtml = th.branch
    ? '<span class="thread-lead is-branch" title="' + esc(lang === 'zh' ? '对话分支' : 'Branch') + '" aria-label="' + esc(lang === 'zh' ? '对话分支' : 'Branch') + '"><svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="6" cy="5" r="2"/><circle cx="6" cy="19" r="2"/><circle cx="18" cy="8" r="2"/><path d="M6 7v10"/><path d="M18 10c0 4-6 3-11.5 7"/></svg></span>'
    : th.pinned
      ? '<span class="thread-lead is-pinned" aria-hidden="true">' + pinIcon() + '</span>'
      : '<span class="thread-lead is-dot" aria-hidden="true"></span>';
  const subHtml = hasSub
    ? '<div class="thread-sub">' +
        (showProjChip ? '<span class="thread-chip">' + esc(projName) + '</span>' : '') +
        (snippet ? '<span class="thread-snippet">' + esc(snippet) + '</span>' : '') +
      '</div>'
    : '';
  return '<div class="thread-item' + active + (th.branch ? ' is-branch' : '') + (hasSub ? ' has-sub' : '') + '" role="button" tabindex="0"' + current + ' data-thread-id="' + esc(th.id) + '" title="' + esc(th.title || '') + '">' +
    leadHtml +
    '<div class="thread-main">' +
      '<div class="thread-top">' +
        '<span class="thread-title">' + esc(th.title || '') + '</span>' +
        '<span class="thread-corner">' +
          '<span class="thread-time" title="' + esc(fmtRunTime(th.updated_at)) + '">' + esc(fmtThreadTime(th.updated_at)) + '</span>' +
          '<span class="thread-actions">' +
            '<button class="thread-edit" type="button" data-thread-edit="' + esc(th.id) + '" title="' + esc(lang === 'zh' ? '重命名' : 'Rename') + '" aria-label="' + esc(lang === 'zh' ? '重命名' : 'Rename') + '"><svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg></button>' +
            '<button class="thread-pin' + pinOn + '" type="button" data-thread-pin="' + esc(th.id) + '" title="' + esc(pinLabel) + '" aria-label="' + esc(pinLabel) + '">' + (th.archived ? '↑' : pinIcon()) + '</button>' +
            '<button class="thread-del" type="button" data-thread-del="' + esc(th.id) + '" title="' + esc(t('delete')) + '" aria-label="' + esc(t('delete')) + '">&#215;</button>' +
          '</span>' +
        '</span>' +
      '</div>' +
      subHtml +
    '</div>' +
  '</div>';
}

const threadListMarkup = new WeakMap();

function renderThreadItems(el, list, emptyKey, grouped = false) {
  if (!el) return;
  let html = '';
  if (!list.length) {
    html = emptyKey ? '<div class="project-thread-empty">' + t(emptyKey) + '</div>' : '';
  } else if (!grouped) {
    html = list.map(th => threadRowHtml(th, { showFolderChip: true })).join('');
  } else {
    const groups = new Map();
    const loose = [];
    for (const th of list) {
      const proj = threadProjectPath(th);
      if (proj) {
        if (!groups.has(proj)) groups.set(proj, []);
        groups.get(proj).push(th);
      } else {
        loose.push(th);
      }
    }
    let collapsed = {};
    try { collapsed = JSON.parse(localStorage.getItem('ccode.collapsed_projects') || '{}') || {}; } catch {}
    let order = [];
    try {
      const saved = JSON.parse(localStorage.getItem('ccode.projectOrder'));
      if (Array.isArray(saved)) order = saved;
    } catch {}
    const rank = new Map(order.map((path,i) => [path,i]));
    const sorted = [...groups].sort(([a],[b]) => (rank.get(a) ?? Infinity) - (rank.get(b) ?? Infinity));
    if (sorted.length) {
      const folderSecTitle = lang === 'zh' ? '项目' : 'Projects';
      const folderSecTip = lang === 'zh' ? '按工作目录归类的项目对话（可拖动排序）' : 'Chats grouped by workspace folder (drag to reorder)';
      html += '<div class="thread-sec-label is-folders" title="' + esc(folderSecTip) + '">'
        + '<span class="tsl-text">' + folderSecTitle + '</span>'
        + '<span class="tsl-rule" aria-hidden="true"></span>'
        + '<span class="tsl-count">' + sorted.length + '</span>'
        + '</div>';
      for (const [proj, items] of sorted) {
        const label = proj.split(/[\\/]/).filter(Boolean).pop() || proj;
        const mono = projectMonogram(label);
        const isCollapsed = !!collapsed[proj];
        html += '<div class="thread-proj-group' + (isCollapsed ? ' is-collapsed' : '') + '" data-proj="' + esc(proj) + '"><button type="button" class="thread-proj-hdr" title="' + esc(proj) + '" aria-expanded="' + (!isCollapsed) + '"><span class="tp-monogram" aria-hidden="true">' + esc(mono) + '</span><span class="tp-label">' + esc(label) + '</span><svg class="tp-caret" width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 12 15 18 9"/></svg><span class="tp-count">' + items.length + '</span></button><div class="thread-proj-items">' + items.map(th => threadRowHtml(th, { showFolderChip: false })).join('') + '</div></div>';
      }
      if (loose.length) {
        const looseTitle = lang === 'zh' ? '其他对话' : 'Other chats';
        const looseTip = lang === 'zh' ? '未关联项目文件夹的独立对话' : 'Standalone chats not tied to a folder';
        html += '<div class="thread-loose-sec">'
          + '<div class="thread-sec-label is-loose" role="separator" title="' + esc(looseTip) + '">'
          + '<span class="tsl-text">' + looseTitle + '</span>'
          + '<span class="tsl-rule" aria-hidden="true"></span>'
          + '<span class="tsl-count">' + loose.length + '</span>'
          + '</div>'
          + '<div class="thread-loose-items">' + loose.map(th => threadRowHtml(th, { showFolderChip: false })).join('') + '</div>'
          + '</div>';
      }
    } else {
      html += loose.map(th => threadRowHtml(th, { showFolderChip: false })).join('');
    }
  }
  const hasProjGroups = Boolean(grouped && list.length && list.some(th => threadProjectPath(th)));
  el.classList.toggle('has-proj-groups', hasProjGroups);
  if (threadListMarkup.get(el) === html) return;
  threadListMarkup.set(el, html);
  el.innerHTML = html;
  if (grouped) {
    el.querySelectorAll('.thread-proj-hdr').forEach(hdr => {
      hdr.draggable = true;
      hdr.title += lang === 'zh' ? ' · 拖动排序，或按 Alt + ↑ / ↓' : ' · Drag to reorder or use Alt + ↑ / ↓';
      const group = hdr.closest('.thread-proj-group');
      const move = (from,to) => {
        const paths = [...el.querySelectorAll('.thread-proj-group')].map(g => g.dataset.proj);
        const origin = paths.indexOf(from);
        if (origin < 0 || to < 0 || to >= paths.length || to === origin) return;
        paths.splice(origin,1);
        paths.splice(to,0,from);
        localStorage.setItem('ccode.projectOrder', JSON.stringify(paths));
        renderThreadList();
        [...el.querySelectorAll('.thread-proj-group')].find(g => g.dataset.proj === from)?.querySelector('button')?.focus();
      };
      hdr.addEventListener('keydown', e => {
        if (!e.altKey || !['ArrowUp','ArrowDown'].includes(e.key)) return;
        e.preventDefault();
        const groupsList = [...el.querySelectorAll('.thread-proj-group')];
        move(group.dataset.proj, groupsList.indexOf(group) + (e.key === 'ArrowUp' ? -1 : 1));
      });
      hdr.addEventListener('dragstart', e => {
        e.dataTransfer.setData('application/x-ccode-project', group.dataset.proj);
        e.dataTransfer.effectAllowed = 'move';
      });
      hdr.addEventListener('dragover', e => {
        if (e.dataTransfer.types.includes('application/x-ccode-project')) e.preventDefault();
      });
      hdr.addEventListener('drop', e => {
        const from = e.dataTransfer.getData('application/x-ccode-project');
        if (!from) return;
        e.preventDefault();
        e.stopPropagation();
        const groupsList = [...el.querySelectorAll('.thread-proj-group')];
        move(from, groupsList.indexOf(group));
      });
      hdr.addEventListener('click', () => {
        const grp = hdr.closest('.thread-proj-group');
        const proj = grp?.dataset.proj;
        if (!grp || !proj) return;
        const next = !grp.classList.contains('is-collapsed');
        grp.classList.toggle('is-collapsed', next);
        threadListMarkup.delete(el);
        hdr.setAttribute('aria-expanded', String(!next));
        try {
          const map = JSON.parse(localStorage.getItem('ccode.collapsed_projects') || '{}') || {};
          if (next) map[proj] = true; else delete map[proj];
          localStorage.setItem('ccode.collapsed_projects', JSON.stringify(map));
        } catch {}
      });
    });
  }
  el.querySelectorAll('.thread-item').forEach(btn => {
    btn.addEventListener('click', e => {
      if (e.target.closest('.thread-rename-input')) return;
      if (e.target.closest('.thread-del')) { deleteThread(e.target.closest('.thread-del').dataset.threadDel); return; }
      if (e.target.closest('.thread-pin')) { togglePin(e.target.closest('.thread-pin').dataset.threadPin); return; }
      if (e.target.closest('.thread-edit')) { renameThread(e.target.closest('.thread-edit').dataset.threadEdit); return; }
      loadThread(btn.dataset.threadId);
    });
    btn.addEventListener('keydown', e => {
      if (e.target !== btn || e.isComposing || e.keyCode === 229) return;
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); loadThread(btn.dataset.threadId); }
    });
    btn.addEventListener('dblclick', e => {
      if (e.target.closest('.thread-del') || e.target.closest('.thread-pin') || e.target.closest('.thread-edit') || e.target.closest('.thread-rename-input')) return;
      renameThread(btn.dataset.threadId);
    });
  });
}

if (typeof document !== 'undefined' && !window.__ccodeThreadHotkeyBound) {
  window.__ccodeThreadHotkeyBound = true;
  document.addEventListener('keydown', e => {
    if (e.defaultPrevented || e.isComposing || document.querySelector?.('dialog[open]')) return;
    const isWin = Boolean(document.documentElement?.classList?.contains('win-client')) || (typeof navigator !== 'undefined' && /Win/i.test(navigator.platform || ''));
    const primaryMod = isWin ? (e.ctrlKey && !e.metaKey) : (e.metaKey && !e.ctrlKey);
    if (!(primaryMod && !e.shiftKey && !e.altKey && /^[1-9]$/.test(e.key))) return;
    const idx = Number(e.key) - 1;
    const items = Array.from(document.querySelectorAll('#pinnedList .thread-item, #threadList .thread-item'))
      .filter(el => !el.closest('.thread-proj-group.is-collapsed'));
    if (items[idx]?.dataset.threadId) {
      e.preventDefault();
      loadThread(items[idx].dataset.threadId);
    }
  });
}

function pinIcon() {
  return '<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 17v5"/><path d="M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"/></svg>';
}

function setThreadArchived(id, archived) {
  const list = readThreads();
  const item = list.find(th => th.id === id);
  if (!item) return;
  item.archived = archived;
  const saved = writeThreads(list);
  if (!saved) {
    toast(lang === 'zh' ? '本地空间不足，无法更新归档' : 'Insufficient local storage', 'err');
    return;
  }
  renderThreadList(saved);
  if (archived && $('threadArchive')) $('threadArchive').open = true;
}

function togglePin(id) {
  const list = readThreads();
  const th = list.find(x => x.id === id);
  if (!th) return;
  if (th.archived) return setThreadArchived(id,false);
  th.pinned = !th.pinned;
  writeThreads(list);
  renderThreadList();
}

function renderThreadList(saved) {
  const el = $('threadList');
  if (!el) return;
  const focused = document.activeElement;
  const focusedRow = focused?.closest('.thread-item');
  const sidebar = $('sidebar');
  const rowSelector = '#pinnedList .thread-item, #threadList .thread-item';
  const visibleRows = () => [...sidebar.querySelectorAll(rowSelector)].filter(row => row.getClientRects().length);
  const previousIndex = focusedRow && sidebar?.contains(focusedRow) ? visibleRows().indexOf(focusedRow) : -1;
  const query = ($('threadSearchInput')?.value || '').trim().toLocaleLowerCase();
  const threads = Array.isArray(saved) ? saved : readThreads();
  threadTitles = indexThreadTitles(threads);
  window.ccodeSyncProject?.();
  const matches = text => String(text ?? '').toLocaleLowerCase().includes(query);
  const list = query ? threads.filter(thread =>
    matches(thread.title) ||
    matches(thread.summary) ||
    (thread.messages || []).some(message => matches(message?.text || message?.x))
  ) : threads;
  const pinned = list.filter(th => th.pinned && !th.archived);
  const recent = list.filter(th => !th.pinned && !th.archived);
  const archive = $('threadArchive');
  if (archive) {
    const archived = list.filter(th => th.archived);
    archive.hidden = !archived.length;
    archive.querySelector('summary').textContent = (lang === 'zh' ? '已归档' : 'Archived') + ' · ' + archived.length;
    if (query && archived.length) archive.open = true;
    renderThreadItems($('archivedList'), archived, null, false);
  }
  const sec = $('pinnedSec');
  if (sec) sec.hidden = pinned.length === 0;
  if ($('pinnedCount')) $('pinnedCount').textContent = pinned.length ? String(pinned.length) : '';
  renderThreadItems($('pinnedList'), pinned, 'no_pinned');
  renderThreadItems(el, recent, query ? (list.length ? null : 'no_thread_matches') : 'no_threads', !query);
  if (previousIndex < 0 || focused.isConnected) return;
  const rows = visibleRows();
  const sameRow = rows.find(row => row.dataset.threadId === focusedRow.dataset.threadId);
  const action = focused.matches('.thread-pin') ? '.thread-pin' : '.thread-del';
  const sameControl = focused === focusedRow ? sameRow : sameRow?.querySelector(action);
  const fallback = query ? $('threadSearchInput') : $('wsSearch');
  (sameControl || rows[Math.min(previousIndex, rows.length - 1)] || fallback)?.focus({preventScroll: true});
}

async function deleteThread(id) {
  if (blockThreadChange()) return;
  const deleted = readThreads().find(th => th.id === id);
  if (deleted?.conv_id) {
    try { await apiJson('/api/chat/' + encodeURIComponent(deleted.conv_id), { method: 'DELETE' }); }
    catch (e) { toast(e.message, 'err'); return; }
  }
  const list = readThreads().filter(th => th.id !== id);
  if (deleted?.conv_id) {
    discardComposerDraft(deleted.conv_id);
    try {
      const key = 'ccode.restore-index';
      const index = JSON.parse(localStorage.getItem(key) || '[]');
      if (index.length) localStorage.setItem(key,JSON.stringify(index.filter(item=>item.conv_id!==deleted.conv_id)));
    } catch {}
  }
  writeThreads(list);
  if (currentThreadKey === id) {
    resetThreadState();
    try {
      localStorage.removeItem('cyberfox_chat');
      localStorage.removeItem('cyberfox_conv_id');
      localStorage.removeItem('cyberfox_current_thread');
    } catch (e) {}
    drawGreeting();
    resetTerminalView();
  }
  renderThreadList();
  renderChatRail();
}

function renameThread(id) {
  const list = readThreads();
  const th = list.find(t => t.id === id);
  if (!th) return;
  const row = [...document.querySelectorAll('#pinnedList .thread-item, #threadList .thread-item')]
    .find(el => el.dataset.threadId === id);
  const titleEl = row?.querySelector('.thread-title');
  if (!row || !titleEl) return;
  if (row.querySelector('.thread-rename-input')) return;
  row.classList.add('is-renaming');
  const inp = document.createElement('input');
  inp.type = 'text';
  inp.className = 'thread-rename-input';
  inp.value = th.title || '';
  inp.maxLength = 60;
  inp.setAttribute('aria-label', lang === 'zh' ? '重命名对话' : 'Rename conversation');
  let done = false;
  const finish = commit => {
    if (done) return;
    done = true;
    const clean = commit ? String(inp.value || '').trim().slice(0, 60) : '';
    row.classList.remove('is-renaming');
    inp.remove();
    if (clean && clean !== th.title) {
      const fresh = readThreads();
      const target = fresh.find(t => t.id === id);
      if (target) { target.title = clean; target.custom_title = true; writeThreads(fresh); }
    }
    renderThreadList();
  };
  inp.addEventListener('click', e => e.stopPropagation());
  inp.addEventListener('dblclick', e => e.stopPropagation());
  inp.addEventListener('keydown', e => {
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === 'Enter') { e.preventDefault(); e.stopPropagation(); finish(true); }
    else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); finish(false); }
  });
  inp.addEventListener('blur', () => finish(true));
  titleEl.after(inp);
  requestAnimationFrame(() => { inp.focus(); inp.select(); });
}

// The rail component owns its DOM, event lifecycle and animation state.
function positionChatRail() { window.CcodeHistoryRail.position(); }
function navigateToMessage(el) { window.CcodeHistoryRail.navigate(el); }
function closeChatRailCards() { window.CcodeHistoryRail.close(); }
function renderChatRail() { window.CcodeHistoryRail.render(); }
function scheduleChatRailViewportUpdate() { window.CcodeHistoryRail.scheduleUpdate(); }
function updateChatRailViewport() { window.CcodeHistoryRail.updateViewport(); }

function loadThread(id) {
  if (blockThreadChange()) return;
  threadNavigation++;
  persistThreadSnapshot();
  window.CCodeWorkspace?.show("chat");
  const found = readThreads().find(th => th.id === id);
  if (!found) return;
  currentThreadKey = found.id;
  localStorage.setItem('cyberfox_current_thread', currentThreadKey);
  conversationId = found.conv_id || null;
  window.ccodeResetComputerPanel?.();
  window.CcodeLongform?.resetSearch?.();
  window.CcodeLongform?.setMemory(null);
  restoreComposerDraft();
  resetTerminalView();
  clearSelectedFile();
  selectedFileId = found.file_id || null;
  window.ccodeOffice?.restore(selectedFileId, found.office_scope);
  if (selectedFileId && uploadedFiles[selectedFileId]) selectFile(selectedFileId);
  lastUserMsg = "";
  chatHistory = (found.messages || []).map(m => ({type: m.type || m.t, text: m.text || m.x || '', activity:m.activity, directory:m.directory, seq:m.seq, media:m.media}));
  const fromSearch = window.CCodeWorkspace?.closeThreadSearch();
  renderHistoryList(chatHistory);
  saveChatHistory();
  globalThis.ccodeRefreshPermissions?.(conversationId);
  closeSidebar();
  if (fromSearch) $('userInput')?.focus({preventScroll: true});
}

function saveChatHistory() {
  if (window.CcodeHistoryPages?.isBrowsing()) return;
  window.CcodeArtifacts?.render();
  if (persistThreadSnapshot()) {
    try { localStorage.removeItem('cyberfox_chat'); } catch {}
  } else if (chatHistory.length) {
    try {
      localStorage.setItem('cyberfox_chat', JSON.stringify(chatHistory.slice(-200)));
      localStorage.setItem('cyberfox_conv_id', conversationId || '');
      localStorage.removeItem('cyberfox_current_thread');
    } catch {}
  }
  window.CcodeHistoryPages?.refresh();
}

function loadChatHistory(threads = readThreads()) {
  // A saved thread owns both its conversation id and its messages. Never
  // combine a resume pointer with a different window's last chat cache.
  const thread = threads.find(th => th.id === currentThreadKey);
  try {
    if (currentThreadKey && !thread) throw Error('Missing thread');
    const messages = thread ? thread.messages : JSON.parse(localStorage.getItem('cyberfox_chat') || '[]');
    if (!Array.isArray(messages) || !messages.length) throw Error('Empty history');
    conversationId = (thread ? thread.conv_id : localStorage.getItem('cyberfox_conv_id')) || null;
    chatHistory = messages.map(m => ({type:m.type || m.t, text:m.text || m.x || '', activity:m.activity, directory:m.directory, seq:m.seq, media:m.media}));
    selectedFileId = thread?.file_id || null;
    window.ccodeOffice?.restore(selectedFileId, thread?.office_scope);
    renderHistoryList(chatHistory, null, threads);
    if (!thread && persistThreadSnapshot()) threads = null;
  } catch {
    chatHistory = []; currentThreadKey = null; conversationId = null; selectedFileId = null;
    drawGreeting(threads);
    renderChatRail();
  }
  restoreComposerDraft();
  globalThis.ccodeRefreshPermissions?.(conversationId);
  return threads;
}

function resetThreadState() {
  threadNavigation++;
  chatHistory = []; conversationId = null; currentThreadKey = null;
  window.ccodeResetComputerPanel?.();
  window.ccodeResetChatTree?.();
  lastUserMsg = '';
  clearSelectedFile();
  window.CcodeLongform?.resetSearch?.();
  window.CcodeLongform?.setMemory(null);
  window.CcodeHistoryPages?.refresh();
  flushComposerDraft();
  $("userInput").value = "";
  autosizeComposer();
  updateComposerStatus();
  globalThis.ccodeRefreshPermissions?.(null);
  window.ccodeRestoreUsage?.();
}

function clearChatHistory() {
  if (blockThreadChange()) return;
  window.CCodeWorkspace?.show("chat");
  persistThreadSnapshot();
  resetThreadState();
  localStorage.removeItem('cyberfox_chat');
  localStorage.removeItem('cyberfox_conv_id');
  localStorage.removeItem('cyberfox_current_thread');
  drawGreeting();
  renderThreadList();
  renderChatRail();
  window.CcodeLongform?.refresh();
  lastUserMsg = "";
  resetTerminalView();
}

function getMaxOutputTokens() {
  const el = $('maxOutputTokens');
  const n = el ? parseInt(el.value, 10) : 0;
  return Number.isFinite(n) && n > 0 ? n : null;
}

function loadSettings() {
  try {
    const s = JSON.parse(localStorage.getItem('cyberfox_settings') || '{}');
    if (Object.prototype.hasOwnProperty.call(s, 'api_key')) {
      delete s.api_key;
      localStorage.setItem('cyberfox_settings', JSON.stringify(s));
    }
    providerModels = s.provider_models || {};
    if (s.provider) { selectedProvider = s.provider; $('providerSelect').value = s.provider; }
    if (s.ollama_url) $('ollamaUrl').value = s.ollama_url;
    if (s.custom_url) $('customBaseUrl').value = s.custom_url;
    if (s.model_custom) $('modelCustom').value = s.model_custom;
    if (s.model_select) { selectedModel = s.model_select; }
    if (s.max_output_tokens != null && $('maxOutputTokens')) { $('maxOutputTokens').value = String(s.max_output_tokens); }
    if (s.target_url) { $('targetUrl').value = s.target_url; $('targetUrl').value = s.target_url; }
    if (s.max_steps) $('maxSteps').value = s.max_steps;
    if (s.proxy_url) $('proxyUrl').value = s.proxy_url;
    $('playbookSelect').dataset.savedValue = s.playbook || '';
    updateTargetBadge();
  } catch(e) {}
}

const $ = id => document.getElementById(id);

// ---- Keyword matching (works with Chinese, no \b boundary issue) ----
function matchCmd(msg, keywords) {
  const isCJK = /[\u4e00-\u9fff]/;
  const cn = keywords.filter(k => isCJK.test(k));
  const en = keywords.filter(k => !isCJK.test(k));
  if (cn.some(k => msg.includes(k))) return true;
  if (en.some(k => new RegExp('\\b' + k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\b', 'i').test(msg))) return true;
  return false;
}

// ---- Tool definitions ----
let activeToolCat = 'all';

const TOOLS = [
  {cat:'disc', id:'fingerprint', name:'fingerprint', desc:{zh:'识别服务、框架、CMS 与响应特征', en:'Identify server, framework, CMS, and response signals'}, stage:'recon', impact:'safe', rec:true},
  {cat:'disc', id:'waf_detect', name:'waf_detect', desc:{zh:'发送轻量探针判断是否存在 WAF', en:'Send a light probe to detect WAF behavior'}, stage:'recon', impact:'safe', rec:true},
  {cat:'disc', id:'directory_bruteforce', name:'directory_bruteforce', desc:{zh:'使用内置 CTF 路径字典发现入口', en:'Find entry points with the built-in CTF path list'}, stage:'map', impact:'medium', rec:true},
  {cat:'disc', id:'crawl_js', name:'crawl_js', desc:{zh:'从 JavaScript 中提取 API、主机和泄漏线索', en:'Extract APIs, hosts, and leaks from JavaScript'}, stage:'map', impact:'safe', rec:true},
  {cat:'disc', id:'discover_params', name:'discover_params', desc:{zh:'解析表单、链接和脚本里的输入参数', en:'Parse forms, links, and scripts for input parameters'}, stage:'map', impact:'safe', rec:true},
  {cat:'disc', id:'subdomain_guess', name:'subdomain_guess', desc:{zh:'生成常见子域候选，用于后续验证', en:'Generate common subdomain candidates for follow-up'}, stage:'map', impact:'safe'},
  {cat:'disc', id:'port_scan', name:'port_scan', desc:{zh:'对目标主机执行常用端口连通性检查', en:'Check common ports on the target host'}, stage:'recon', impact:'medium'},
  {cat:'audit', id:'headers_analyze', name:'headers_analyze', desc:{zh:'检查 CSP、HSTS、Frame 等安全响应头', en:'Check CSP, HSTS, frame, and related headers'}, stage:'audit', impact:'safe', rec:true},
  {cat:'audit', id:'cookie_analyze', name:'cookie_analyze', desc:{zh:'审计 Cookie 的 HttpOnly、Secure、SameSite', en:'Audit cookie HttpOnly, Secure, and SameSite flags'}, stage:'audit', impact:'safe', rec:true},
  {cat:'audit', id:'cors_test', name:'cors_test', desc:{zh:'探测跨域策略是否过宽', en:'Probe for overly permissive CORS policy'}, stage:'audit', impact:'safe'},
  {cat:'audit', id:'csrf_check', name:'csrf_check', desc:{zh:'检查页面表单是否暴露 CSRF 防护线索', en:'Check pages for CSRF protection signals'}, stage:'audit', impact:'safe'},
  {cat:'audit', id:'secrets_scan', name:'secrets_scan', desc:{zh:'在响应内容中搜索密钥、令牌和 flag', en:'Search responses for keys, tokens, and flags'}, stage:'audit', impact:'safe', rec:true},
  {cat:'auth', id:'weak_password_test', name:'weak_password_test', desc:{zh:'识别登录表单并用内置小字典做授权弱口令审计', en:'Detect login forms and run a capped built-in weak credential audit'}, stage:'audit', impact:'medium', rec:true},
  {cat:'auth', id:'burp_weak_password_replay', name:'burp_weak_password_replay', desc:{zh:'上传 Burp/raw 登录请求后重放内置弱口令检查', en:'Replay an uploaded Burp/raw login request with capped weak credential checks'}, stage:'audit', impact:'medium'},
  {cat:'inj', id:'sql_injection_test', name:'sql_injection_test', desc:{zh:'对 URL 参数做 SQL 注入差异测试', en:'Run differential SQL injection checks on URL params'}, stage:'attack', impact:'medium', rec:true},
  {cat:'inj', id:'xss_test', name:'xss_test', desc:{zh:'准备常见 XSS payload，用于反射测试', en:'Prepare common XSS payloads for reflection checks'}, stage:'attack', impact:'medium'},
  {cat:'inj', id:'ssti_test', name:'ssti_test', desc:{zh:'检测模板表达式是否被服务端执行', en:'Detect server-side template expression evaluation'}, stage:'attack', impact:'medium'},
  {cat:'inj', id:'xxe_test', name:'xxe_test', desc:{zh:'向 XML 端点发送外部实体测试载荷', en:'Send external entity payloads to XML endpoints'}, stage:'attack', impact:'medium'},
  {cat:'inj', id:'ssrf_test', name:'ssrf_test', desc:{zh:'测试 URL 参数是否可访问内网/元数据', en:'Test URL params for internal or metadata access'}, stage:'attack', impact:'high'},
  {cat:'inj', id:'nosql_injection_test', name:'nosql_injection_test', desc:{zh:'发送 Mongo 风格操作符测试认证绕过', en:'Send Mongo-style operators to test auth bypass'}, stage:'attack', impact:'medium'},
  {cat:'inj', id:'command_injection_test', name:'command_injection_test', desc:{zh:'测试参数是否进入系统命令执行链路', en:'Check whether params reach shell execution paths'}, stage:'attack', impact:'high'},
  {cat:'inj', id:'lfi_test', name:'lfi_test', desc:{zh:'尝试常见路径穿越读取本地文件', en:'Try common traversal payloads for local file reads'}, stage:'attack', impact:'medium'},
  {cat:'inj', id:'rce_test', name:'rce_test', desc:{zh:'列出技术相关 RCE 探测载荷', en:'List technology-specific RCE probe payloads'}, stage:'attack', impact:'high'},
  {cat:'ext', id:'run_sqlmap', name:'run_sqlmap', desc:{zh:'调用 sqlmap 做深度 SQLi 验证', en:'Run sqlmap for deeper SQLi verification'}, stage:'external', impact:'high'},
  {cat:'ext', id:'run_nuclei', name:'run_nuclei', desc:{zh:'调用 Nuclei 模板进行综合扫描', en:'Run Nuclei templates for broader coverage'}, stage:'external', impact:'high'},
  {cat:'ext', id:'run_external_dirscan', name:'run_external_dirscan', desc:{zh:'调用 ffuf 执行高速目录扫描', en:'Run ffuf for high-speed directory discovery'}, stage:'external', impact:'high'},
];

function toolGlyph(cat) {
  if (lang === 'zh') return {disc:'侦', audit:'审', auth:'权', inj:'测', ext:'外'}[cat] || '工';
  return {disc:'R', audit:'A', auth:'K', inj:'T', ext:'X'}[cat] || 'T';
}

function buildToolList(targetId) {
  const groups = {disc:[], audit:[], auth:[], inj:[], ext:[]};
  const q = (($('toolSearch') && $('toolSearch').value) || '').trim().toLowerCase();
  TOOLS
    .filter(tool => activeToolCat === 'all' || tool.cat === activeToolCat)
    .filter(tool => {
      const desc = tool.desc[lang] || tool.desc.en || '';
      return !q || tool.id.toLowerCase().includes(q) || t(tool.name).toLowerCase().includes(q) || desc.toLowerCase().includes(q);
    })
    .forEach(tool => groups[tool.cat].push(tool));
  const cats = {disc:t('disc'), audit:t('audit'), auth:t('auth'), inj:t('inj'), ext:t('ext')};
  let html = '';
  ['disc','audit','auth','inj','ext'].forEach(cat => {
    if (!groups[cat].length) return;
    const recCount = groups[cat].filter(tool => tool.rec).length;
    html += '<div class="tool-group"><div class="tgl"><span>' + cats[cat] + '</span><span>' + groups[cat].length + (recCount ? ' · ' + t('recommended') : '') + '</span></div>';
    groups[cat].forEach(tool => {
      const desc = tool.desc[lang] || tool.desc.en || '';
      const impactDot = '<span class="tool-impact impact-' + tool.impact + '" title="' + esc(t('impact_' + tool.impact)) + '"></span>';
      html += '<button class="tool-item" type="button" data-tool="' + tool.id + '">';
      html += '<span class="tool-ico ' + tool.cat + '">' + toolGlyph(tool.cat) + '</span>';
      html += '<span class="tool-copy"><span class="tool-top"><span class="nm">' + t(tool.name) + '</span><span class="cat">' + cats[cat] + '</span></span>';
      html += '<span class="td">' + impactDot + esc(desc) + '</span>';
      html += '<span class="tool-meta"><span>' + t('stage_' + tool.stage) + '</span><span class="impact ' + tool.impact + '">' + t('impact_' + tool.impact) + '</span>' + (tool.rec ? '<span>' + t('recommended') + '</span>' : '') + '</span></span>';
      html += '<span class="ru" data-tool="' + tool.id + '">' + t('run') + '</span>';
      html += '</button>';
    });
    html += '</div>';
  });
  // MCP tools form their own group; names arrive prefixed mcp__server__tool.
  if (activeToolCat === 'all' || activeToolCat === 'mcp') {
    const mcpShown = MCP_TOOLS.filter(tool => {
      return !q || tool.tool.toLowerCase().includes(q) || String(tool.description || '').toLowerCase().includes(q);
    });
    if (mcpShown.length) {
      html += '<div class="tool-group"><div class="tgl"><span>' + t('mcp') + '</span><span>' + mcpShown.length + '</span></div>';
      mcpShown.forEach(tool => {
        html += '<button class="tool-item" type="button" data-tool="' + esc(tool.tool) + '">';
        html += '<span class="tool-ico mcp">M</span>';
        html += '<span class="tool-copy"><span class="tool-top"><span class="nm">' + esc(mcpShortName(tool.tool)) + '</span><span class="cat">' + esc(mcpServerOf(tool.tool)) + '</span></span>';
        html += '<span class="td">' + esc(tool.description || '') + '</span></span>';
        html += '<span class="ru" data-tool="' + esc(tool.tool) + '">' + t('run') + '</span>';
        html += '</button>';
      });
      html += '</div>';
    }
  }
  const el = $(targetId || 'toolList');
  if (!el) return;
  el.innerHTML = html || '<div class="tool-empty">' + t('no_tools') + '</div>';
  updatePanelSummary();
  el.querySelectorAll('.tool-item').forEach(item => {
    item.addEventListener('click', () => confirmToolRun(item.dataset.tool));
  });
}

function updatePanelSummary() {
  if ($('panelTarget')) {
    const target = ($('targetUrl') && $('targetUrl').value.trim()) || '';
    $('panelTarget').textContent = target || t('no_target');
    $('panelTarget').classList.toggle('is-empty', !target);
  }
  if ($('panelModel')) {
    const model = getModel() || '';
    $('panelModel').textContent = model || t('no_model');
    $('panelModel').title = model || '';      // full name on hover, since it is ellipsised
    $('panelModel').classList.toggle('is-empty', !model);
  }
  if ($('panelToolCount')) {
    const visible = document.querySelectorAll('#toolListRight .tool-item').length || TOOLS.length;
    $('panelToolCount').textContent = String(visible);
    if ($('rbTabToolsCount')) $('rbTabToolsCount').textContent = String(visible);
  }
}

function setupToolControls() {
  // Both controls MUST rebuild the list — a filter click used to only flip
  // `activeToolCat` and the search box had an empty listener, so neither had
  // any visible effect.
  const rebuild = () => buildToolList('toolListRight');
  const search = $('toolSearch');
  if (search) search.addEventListener('input', rebuild);
  document.querySelectorAll('#toolFilters .tool-filter').forEach(btn => {
    btn.addEventListener('click', () => {
      activeToolCat = btn.dataset.cat || 'all';
      document.querySelectorAll('#toolFilters .tool-filter').forEach(b => b.classList.toggle('on', b === btn));
      rebuild();
    });
  });
  document.querySelectorAll('#toolQuickRow .tool-quick').forEach(btn => {
    btn.addEventListener('click', () => confirmToolRun(btn.dataset.toolShortcut));
  });
}

// ---- Init ----
addEventListener('DOMContentLoaded', () => {
  fetch('/api/version').then(r=>r.json()).then(v=>{if($('buildInfo'))$('buildInfo').textContent=(v.version?'v'+v.version+' · ':'')+'Build '+v.build_id.slice(0,8);}).catch(()=>{});
  updateLang(true);
  loadSettings();
  updateProviderUI();
  loadSavedCredentials();
  loadModels();
  loadPlaybooks();
  buildToolList('toolListRight');
  setupSettingsNavigation();
  setupMobileSidebar();
  setupRightbar();
  setupIconRail();
  setupTopbar();
  setupMoreMenu();
  setupToolControls();
  setupEvents();
  setupCommandPalette();
  setupSlashMenu();
  setupMentionMenu();
  setupDeepThink();
  setupTargetPop();
  setupTerminal();
  setupLangSwitch();
  // Restore chat history or show greeting
  // Restore, populate recents and build the sidebar from a single storage read.
  const startupThreads = loadChatHistory();
  if (startupThreads) renderThreadList(startupThreads);
  $('userInput').focus();
  autosizeComposer();
  updateConnectionStatus();
  const loadSecondaryPanels = () => {
    loadRunHistory();
    loadFiles();
    loadMcpServers();
    loadMcpTools().then(function() { buildToolList('toolListRight'); });
  };
  if (window.requestIdleCallback) window.requestIdleCallback(loadSecondaryPanels, {timeout: 450});
  else setTimeout(loadSecondaryPanels, 0);
  // Send button disable when empty
  updateComposerStatus();
  window.addEventListener('pagehide', flushComposerDraft);
  $('userInput').addEventListener('input', function() {
    autosizeComposer();
    updateComposerStatus();
    updateSlashMenu();
    updateMentionMenu();
  });
  // Setup report modal close
  setupReportModal();
  // Greeting cap click delegation
  $('chatMessages').addEventListener('click', function(e) {
    var mentionChip = e.target.closest('.user-mention-chip[data-open-path]');
    if (mentionChip) {
      e.preventDefault();
      e.stopPropagation();
      if (typeof window.ccodeOpenFile === 'function') {
        const sLn = Number(mentionChip.dataset.startLine || 0) || undefined;
        const eLn = Number(mentionChip.dataset.endLine || 0) || undefined;
        window.ccodeOpenFile(mentionChip.dataset.openPath, sLn ? { startLine: sLn, endLine: eLn || sLn } : {});
      }
      return;
    }
    var cap = e.target.closest('.cap');
    if (cap) capClick(cap.dataset.action);
    var errAction = e.target.closest('[data-error-action="settings"]');
    if (errAction) openSidebar();
    var switchBtn = e.target.closest('[data-error-action="switch-model"]');
    if (switchBtn) { switchToSuggestedModel(); return; }
    var dismissBtn = e.target.closest('[data-error-action="dismiss"]');
    if (dismissBtn) { var card = dismissBtn.closest('.model-fallback'); if (card) card.remove(); }
  });
});

// ---- Lang Switch ----
function setupLangSwitch() {
  document.querySelectorAll('#langSwitch [data-lang]').forEach(s => {
    s.addEventListener('click', () => {
      localStorage.setItem('cyberfox_lang', s.dataset.lang);
      updateLang();
      window.CCodeShortcuts?.syncDom?.(document);
      window.ccodeRefreshDesktopI18n?.();
      window.ccodeRefreshAppearance?.();
      window.ccodeRefreshScheme?.();
      window.ccodeRenderCodeThemePicker?.();
      refreshModelFavorites(getModel());
      $('settingsClose').setAttribute('aria-label', lang === 'zh' ? '关闭设置' : 'Close settings');
      $('providerSelect').options[0].text = lang === 'zh' ? 'Ollama (本地)' : 'Ollama (Local)';
      window.ccodeClearSettingsSearch?.();
      if (selectedProvider === 'antigravity') { refreshAgyLabels(); renderAgyLimits(); }
      if (selectedProvider === 'codex') refreshCodexLabels();
      if (selectedProvider === 'claude') { refreshClaudeLabels?.(); renderClaudeLimits?.(); }
      updateConnectionStatus();
    });
  });
}

// ---- Toast ----
const TOAST_ICONS = {
  ok: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>',
  err: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>',
  inf: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><circle cx="12" cy="12" r="9.5"/><line x1="12" y1="11" x2="12" y2="16.5"/><circle cx="12" cy="7.8" r="0.6" fill="currentColor" stroke="none"/></svg>'
};
function toast(msg, type) {
  type = type || 'inf';
  const el = document.createElement('div');
  el.className = 'toast ' + type;
  el.setAttribute('role', 'status');
  el.innerHTML = (TOAST_ICONS[type] || TOAST_ICONS.inf) + '<span class="toast-msg">' + esc(msg) + '</span>';
  const box = $('toastContainer');
  // Keep the stack shallow: drop the oldest beyond three.
  while (box.children.length >= 3) box.removeChild(box.firstChild);
  box.appendChild(el);
  const sr = $('srLiveStatus');
  if (sr) sr.textContent = String(msg || '');
  setTimeout(() => { el.style.opacity = '0'; el.style.transition = 'opacity .3s'; setTimeout(() => el.remove(), 300); }, 4000);
}

const MODEL_SWITCH_ICON = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l2.1 5.9L20 11l-5.9 2.1L12 19l-2.1-5.9L4 11l5.9-2.1L12 3z"/></svg>';
let _lastModelSwitchSig = '';
let _lastModelSwitchAt = 0;
let _lastChatSwitchKey = '';

function providerDisplayName(prov) {
  const zh = typeof lang === 'undefined' || lang === 'zh';
  switch (prov) {
    case 'ollama': return zh ? 'Ollama (本地)' : 'Ollama (Local)';
    case 'gemini': return 'Google Gemini (API)';
    case 'antigravity': return 'Google Antigravity';
    case 'codex': return 'Codex · ChatGPT';
    case 'claude': return 'Claude · Anthropic';
    case 'deepseek': return 'DeepSeek';
    case 'custom': return zh ? '自定义' : 'Custom';
    default: return String(prov || '');
  }
}

function modelDisplayName(prov, model) {
  const m = String(model || '').trim();
  if (!m) return '';
  if (prov === 'codex' && typeof codexModelLabel === 'function') return codexModelLabel(m);
  if (prov === 'antigravity' && typeof agyLabel === 'function') return agyLabel(m);
  if (prov === 'claude' && typeof claudeModelLabel === 'function') return claudeModelLabel(m);
  return m;
}

window.ccodeNotifyModelSwitch = function (opts = {}) {
  if (window._ccodeSuppressSwitchNotice) return;
  const kind = opts.kind || 'model';
  const prov = opts.provider || selectedProvider || '';
  const rawModel = opts.model !== undefined ? String(opts.model || '').trim() : String(getModel?.() || '').trim();
  const tier = String(opts.tier || '').trim();
  const zh = typeof lang === 'undefined' || lang === 'zh';
  const provLabel = providerDisplayName(prov);
  const modelLabel = modelDisplayName(prov, rawModel);
  const sig = `${kind}|${prov}|${rawModel}|${tier}`;
  const now = Date.now();
  if (sig === _lastModelSwitchSig && now - _lastModelSwitchAt < 350) return;
  _lastModelSwitchSig = sig;
  _lastModelSwitchAt = now;

  let prefix = '';
  let detail = '';
  if (kind === 'tier' && tier) {
    prefix = zh ? '已切换推理强度' : 'Reasoning effort';
    detail = modelLabel ? `${modelLabel} · ${tier}` : `${provLabel} · ${tier}`;
  } else if (modelLabel) {
    prefix = zh ? '已切换模型' : 'Switched model';
    detail = `${provLabel} · ${modelLabel}`;
  } else if (provLabel) {
    prefix = zh ? '已切换提供商' : 'Switched provider';
    detail = provLabel;
  } else {
    return;
  }

  const box = $('toastContainer');
  if (box) {
    box.querySelectorAll('.toast.model-switch').forEach(node => node.remove());
    while (box.children.length >= 3) box.removeChild(box.firstChild);
    const el = document.createElement('div');
    el.className = 'toast model-switch';
    el.setAttribute('role', 'status');
    el.innerHTML =
      '<span class="toast-ms-ico">' + MODEL_SWITCH_ICON + '</span>' +
      '<span class="toast-msg"><span class="toast-ms-k">' + esc(prefix) + '</span><span class="toast-ms-v">' + esc(detail) + '</span></span>';
    box.appendChild(el);
    setTimeout(() => {
      if (!el.isConnected) return;
      el.style.opacity = '0';
      el.style.transition = 'opacity .28s';
      setTimeout(() => el.remove(), 300);
    }, 3200);
  }
  const sr = $('srLiveStatus');
  if (sr) sr.textContent = `${prefix}：${detail}`;
  window.ccodeSyncSessionSwitch?.({ provider: prov, model: rawModel });
  window.ccodeComputerSyncShareCapability?.();

  const chip = $('composerModel');
  if (chip) {
    chip.classList.remove('is-switched');
    void chip.offsetWidth;
    chip.classList.add('is-switched');
    clearTimeout(chip._switchPulseTimer);
    chip._switchPulseTimer = setTimeout(() => chip.classList.remove('is-switched'), 950);
  }

  const msgs = $('chatMessages');
  const scrollBox = $('chatScroll');
  const chatKey = `${prov}|${rawModel}`;
  if (msgs && kind !== 'tier' && modelLabel && typeof chatHistory !== 'undefined' && Array.isArray(chatHistory) && chatHistory.length > 0 && chatKey !== _lastChatSwitchKey) {
    _lastChatSwitchKey = chatKey;
    const nearBottom = !scrollBox || (scrollBox.scrollHeight - scrollBox.scrollTop - scrollBox.clientHeight < 120);
    const labelHtml =
      '<span class="cms-ico" aria-hidden="true">' + MODEL_SWITCH_ICON + '</span>' +
      '<span class="cms-text">' + esc(zh ? '已切换模型' : 'Model switched') + '</span>' +
      '<span class="cms-sep" aria-hidden="true">·</span>' +
      '<span class="cms-model">' + esc(provLabel + ' · ' + modelLabel) + '</span>';
    const lastChild = msgs.lastElementChild;
    if (lastChild && lastChild.classList.contains('chat-model-switch')) {
      lastChild.innerHTML = labelHtml;
    } else {
      const divider = document.createElement('div');
      divider.className = 'chat-model-switch';
      divider.setAttribute('role', 'status');
      divider.innerHTML = labelHtml;
      msgs.appendChild(divider);
    }
    if (nearBottom && scrollBox) {
      scrollBox.scrollTop = scrollBox.scrollHeight;
    }
  }
};

const EXPORT_SAVE_ICON = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>';

window.ccodeNotifyExportSaved = function ({ filename = '', path = '', dir = '', label = '' } = {}) {
  const zh = typeof lang === 'undefined' || lang === 'zh';
  const titleText = label || (zh ? `已导出 ${filename || '文件'}` : `Exported ${filename || 'file'}`);
  const locationText = path || (dir ? `${dir}${dir.includes('\\') ? '\\' : '/'}${filename}` : (zh ? '系统「下载」文件夹' : 'System Downloads folder'));
  const box = $('toastContainer');
  if (!box) {
    toast(`${titleText} · ${locationText}`, 'ok');
    return;
  }
  box.querySelectorAll('.toast.export-saved').forEach(node => node.remove());
  while (box.children.length >= 3) box.removeChild(box.firstChild);

  const el = document.createElement('div');
  el.className = 'toast export-saved';
  el.setAttribute('role', 'status');
  el.innerHTML =
    '<span class="toast-ex-ico">' + EXPORT_SAVE_ICON + '</span>' +
    '<div class="toast-ex-body">' +
      '<div class="toast-ex-head">' +
        '<span class="toast-ex-title">' + esc(titleText) + '</span>' +
        '<button type="button" class="toast-ex-close" aria-label="' + (zh ? '关闭提示' : 'Close') + '">&times;</button>' +
      '</div>' +
      '<div class="toast-ex-path" title="' + esc(locationText) + '">' + esc((zh ? '保存位置：' : 'Saved to: ') + locationText) + '</div>' +
      '<div class="toast-ex-actions">' +
        (path ? '<button type="button" class="toast-ex-btn is-primary" data-ex-act="reveal">' + (zh ? '打开所在文件夹' : 'Open folder') + '</button>' : '') +
        (path ? '<button type="button" class="toast-ex-btn" data-ex-act="copy">' + (zh ? '复制路径' : 'Copy path') + '</button>' : '') +
      '</div>' +
    '</div>';

  let dismissed = false;
  let timer = 0;
  const dismiss = () => {
    if (dismissed || !el.isConnected) return;
    dismissed = true;
    clearTimeout(timer);
    el.style.opacity = '0';
    el.style.transition = 'opacity .25s';
    setTimeout(() => el.remove(), 260);
  };
  const armTimer = (ms = 8500) => {
    clearTimeout(timer);
    timer = setTimeout(dismiss, ms);
  };
  el.addEventListener('mouseenter', () => clearTimeout(timer));
  el.addEventListener('mouseleave', () => armTimer(3500));
  el.querySelector('.toast-ex-close')?.addEventListener('click', dismiss);
  el.querySelector('[data-ex-act="reveal"]')?.addEventListener('click', async () => {
    try {
      const r = await fetch('/api/export/reveal', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path }),
      });
      if (!r.ok) {
        const d = await r.json().catch(() => ({}));
        throw Error(d.detail || ('HTTP ' + r.status));
      }
    } catch (err) {
      toast((zh ? '打开文件夹失败：' : 'Could not open folder: ') + (err?.message || ''), 'err');
    }
  });
  el.querySelector('[data-ex-act="copy"]')?.addEventListener('click', async () => {
    if (typeof copyText === 'function') await copyText(path);
    else try { await navigator.clipboard?.writeText(path); } catch {}
    toast(zh ? '已复制导出路径' : 'Copied export path', 'ok');
  });

  box.appendChild(el);
  const sr = $('srLiveStatus');
  if (sr) sr.textContent = `${titleText}，${zh ? '保存位置：' : 'Saved to: '}${locationText}`;
  armTimer(8500);
};

window.ccodeExportFile = async function ({
  filename = 'export.txt',
  content = null,
  blob = null,
  conversationId: cid = null,
  exportFormat = null,
  title = null,
  label = '',
  mime = 'text/plain;charset=utf-8',
} = {}) {
  const zh = typeof lang === 'undefined' || lang === 'zh';
  const body = { filename };
  if (cid && exportFormat) {
    body.conversation_id = cid;
    body.export_format = exportFormat;
    if (title) body.title = title;
    body.lang = zh ? 'zh' : 'en';
  } else if (blob instanceof Blob) {
    const buf = await blob.arrayBuffer();
    const bytes = new Uint8Array(buf);
    let bin = '';
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) {
      bin += String.fromCharCode(...bytes.subarray(i, i + chunk));
    }
    body.content_base64 = btoa(bin);
  } else if (content !== null) {
    body.content = String(content);
  }
  try {
    const r = await fetch('/api/export/save', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (!r.ok) {
      const errData = await r.json().catch(() => ({}));
      throw Error(errData.detail || ('HTTP ' + r.status));
    }
    const saved = await r.json();
    window.ccodeNotifyExportSaved({
      filename: saved.filename || filename,
      path: saved.path || '',
      dir: saved.dir || '',
      label: label || (zh ? `已导出 ${saved.filename || filename}` : `Exported ${saved.filename || filename}`),
    });
    return saved;
  } catch (err) {
    // Fallback to browser download if local export API is unavailable
    if (content !== null || blob instanceof Blob) {
      const dlBlob = blob instanceof Blob ? blob : new Blob([String(content)], { type: mime });
      const url = URL.createObjectURL(dlBlob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 10000);
      window.ccodeNotifyExportSaved({
        filename,
        label: label || (zh ? `已导出 ${filename}` : `Exported ${filename}`),
      });
      return { ok: true, filename, fallback: true };
    }
    throw err;
  }
};

function selectSettingsSection(section) {
  let activeLabel = '';
  document.querySelectorAll('[data-settings-section]').forEach(button => {
    const active = button.dataset.settingsSection === section;
    button.setAttribute('aria-pressed', String(active));
    if (active) activeLabel = button.textContent.trim();
    const panel = $(button.getAttribute('aria-controls'));
    if (panel) panel.hidden = !active;
  });
  const crumb = $('settingsBreadcrumbCurrent');
  if (crumb) crumb.textContent = activeLabel || t('settings');
  const body = $('settingsPanel')?.querySelector('.settings-body');
  if (body) body.scrollTop = 0;
  $('settingsHeader')?.classList.remove('is-scrolled');
  if (section === 'usage') window.ccodeRenderUsageDashboard?.({ refresh: false });
  if (section === 'appearance') window.ccodeRenderCodeThemePicker?.();
}

function setupSettingsNavigation() {
  document.querySelectorAll('[data-settings-section]').forEach(button => {
    button.addEventListener('click', () => selectSettingsSection(button.dataset.settingsSection));
  });
  if ($('settingsBackBtn')) $('settingsBackBtn').addEventListener('click', closeSettings);
  if ($('settingsTitle')) $('settingsTitle').addEventListener('click', () => selectSettingsSection('model'));
  const body = $('settingsPanel')?.querySelector('.settings-body');
  const header = $('settingsHeader');
  if (body && header) {
    body.addEventListener('scroll', () => {
      header.classList.toggle('is-scrolled', body.scrollTop > 4);
    }, { passive: true });
  }
}

// ---- Provider UI ----
function updateProviderUI() {
  if (selectedProvider === 'groq' || selectedProvider === 'openai') {
    selectedProvider = 'codex';
    const sel = $('providerSelect');
    if (sel) sel.value = 'codex';
  }
  const p = selectedProvider;
  window.ccodeSetChatMode?.(getChatMode(), true);
  const listed = ['ollama','codex','antigravity','claude'].includes(p);
  $('agyAccount').hidden = p !== 'antigravity';
  updateCodexNotice();
  window.ccodeRenderUsage?.();
  $('codexAccount').hidden = p !== 'codex';
  $('codexAccount').style.display = p === 'codex' ? '' : 'none';
  if ($('claudeAccount')) {
    $('claudeAccount').hidden = p !== 'claude';
    $('claudeAccount').style.display = p === 'claude' ? '' : 'none';
  }
  window.syncAccountProxy?.(p);
  $('apiKeyGroup').style.display = listed ? 'none' : '';
  $('ollamaUrlGroup').style.display = (p === 'ollama') ? '' : 'none';
  $('customUrlGroup').style.display = (p === 'custom') ? '' : 'none';
  $('modelSelect').style.display = listed ? '' : 'none';
  $('modelCustom').style.display = listed ? 'none' : '';
  if ($('cloudFetchModelsBtn')) $('cloudFetchModelsBtn').hidden = listed;
  if ($('cloudModelPickerWrap')) $('cloudModelPickerWrap').hidden = listed;
  if (!listed) {
    if ($('cloudModelSelect')) {
      $('cloudModelSelect').hidden = true;
      $('cloudModelSelect').replaceChildren();
    }
    if ($('cloudModelStatus')) $('cloudModelStatus').textContent = '';
  }
  if (p !== 'ollama') {
    $('modelCustom').placeholder = (p === 'deepseek') ? 'deepseek-chat'
      : (p === 'gemini') ? 'gemini-2.5-flash'
      : '输入模型名（或点右侧获取模型）';
  }
  window.ccodeRenderComposerMediaTray?.();
  if (p === 'custom') void window.ccodeSyncCustomVisionPref?.();
}

window.ccodeSyncCloudModelPicker = function (prov, state) {
  if (prov !== selectedProvider) return;
  const wrap = $('cloudModelPickerWrap');
  const sel = $('cloudModelSelect');
  const status = $('cloudModelStatus');
  const fetchBtn = $('cloudFetchModelsBtn');
  if (!wrap || !sel || !status) return;
  const zh = typeof lang === 'undefined' || lang === 'zh';
  if (fetchBtn) {
    fetchBtn.disabled = Boolean(state?.loading);
    fetchBtn.textContent = state?.loading ? (zh ? '获取中…' : 'Fetching…') : (zh ? '获取模型' : 'Fetch');
  }
  if (state?.loading) {
    status.textContent = zh ? '正在从接口拉取可用模型列表…' : 'Fetching available models…';
    return;
  }
  const models = Array.isArray(state?.models) ? state.models : [];
  if (models.length) {
    sel.hidden = false;
    const current = ($('modelCustom')?.value || selectedModel || '').trim();
    const opts = [new Option(zh ? `从接口返回的 ${models.length} 个模型中选择…` : `Pick from ${models.length} models…`, '')];
    for (const name of models) opts.push(new Option(name, name));
    sel.replaceChildren(...opts);
    if (models.includes(current)) {
      sel.value = current;
    } else if (!current && $('modelCustom')) {
      $('modelCustom').value = models[0];
      selectedModel = models[0];
      sel.value = models[0];
      saveSettings();
      updateModelBadge();
    }
    status.textContent = zh ? `已实时获取 ${models.length} 个模型，可直接选择或手动输入` : `Loaded ${models.length} models`;
  } else {
    sel.hidden = true;
    sel.replaceChildren();
    status.textContent = state?.warning || '';
  }
};

// ---- Report Modal ----
function setupReportModal() {
  $('reportClose').addEventListener('click', closeReportModal);
  $('reportOverlay').addEventListener('click', function(e) { if (e.target === this) closeReportModal(); });
  document.addEventListener('keydown', function(e) { if (e.key === 'Escape' && $('reportOverlay').style.display !== 'none') closeReportModal(); });
}

function openReportModal() { $('reportOverlay').style.display = 'flex'; }
function closeReportModal() { $('reportOverlay').style.display = 'none'; }

function openSidebar() {
  if ($('sidebar')) $('sidebar').classList.add('open');
  if ($('sidebarOverlay')) $('sidebarOverlay').classList.add('open');
}

function closeSidebar() {
  if ($('sidebar')) $('sidebar').classList.remove('open');
  if ($('sidebarOverlay')) $('sidebarOverlay').classList.remove('open');
}

function toggleSidebar() {
  const sidebar = $('sidebar');
  if (!sidebar) return;
  if (sidebar.classList.contains('open')) closeSidebar(); else openSidebar();
}

let settingsReturnFocus = null;
function openSettings(focusId) {
  if (!$('settingsPanel')?.classList.contains('open')) settingsReturnFocus = document.activeElement;
  window.ccodeClearSettingsSearch?.();
  const section = focusId && $(focusId)?.closest('.settings-card');
  selectSettingsSection(section?.id.replace('settings-', '') || 'model');
  if ($('settingsPanel')) { $('settingsPanel').inert = false; $('settingsPanel').setAttribute('aria-hidden', 'false'); }
  closeSidebar();
  if ($('settingsPanel')) $('settingsPanel').classList.add('open');
  if ($('settingsOverlay')) $('settingsOverlay').classList.add('open');
  $('irSettings')?.classList.add('on');
  $('irSettings')?.setAttribute('aria-pressed', 'true');
  void window.ccodeSyncCustomVisionPref?.();
  void window.ccodeRefreshMediaCache?.();
  requestAnimationFrame(() => {
    const panel = $('settingsPanel');
    if (!panel?.classList.contains('open') || panel.contains(document.activeElement)) return;
    const rawTarget = $(focusId || 'settingsClose');
    const el = (focusId === 'modelSelect' && $('modelPicker')) || rawTarget?._ccodeTrigger || rawTarget;
    (el?.getClientRects().length && !el.disabled ? el : $('settingsClose')).focus();
  });
}

function closeSettings() {
  const wasOpen = $('settingsPanel')?.classList.contains('open');
  if ($('settingsPanel')) { $('settingsPanel').inert = true; $('settingsPanel').setAttribute('aria-hidden', 'true'); }
  if (wasOpen && settingsReturnFocus?.isConnected) settingsReturnFocus.focus();
  if ($('settingsPanel')) $('settingsPanel').classList.remove('open');
  if ($('settingsOverlay')) $('settingsOverlay').classList.remove('open');
  $('irSettings')?.classList.remove('on');
  $('irSettings')?.setAttribute('aria-pressed', 'false');
}

function setupMobileSidebar() {
  document.addEventListener('keydown', e => {
    if (e.key !== 'Tab' || !$('settingsPanel')?.classList.contains('open')) return;
    const nodes = [...$('settingsPanel').querySelectorAll('button, input, select, [tabindex="0"]')]
      .filter(el => !el.disabled && el.getClientRects().length);
    const first = nodes[0], last = nodes.at(-1);
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last?.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first?.focus(); }
  });
  const btn = $('sidebarToggleBtn');
  const overlay = $('sidebarOverlay');

  if (btn) btn.addEventListener('click', () => openSettings());
  if ($('modelBadge')) $('modelBadge').addEventListener('click', () => openSettings(['ollama','codex','antigravity','claude'].includes(selectedProvider) ? 'modelSelect' : 'modelCustom'));
  if ($('targetBadge')) $('targetBadge').addEventListener('click', () => openSettings('targetUrl'));
  if ($('composerTarget')) $('composerTarget').addEventListener('click', () => toggleTargetPop());
  if ($('threadSidebarBtn')) $('threadSidebarBtn').addEventListener('click', toggleSidebar);
  if (overlay) overlay.addEventListener('click', closeSidebar);
  if ($('settingsClose')) $('settingsClose').addEventListener('click', closeSettings);
  if ($('settingsOverlay')) $('settingsOverlay').addEventListener('click', closeSettings);
  window.addEventListener('resize', () => { if (window.innerWidth > 800) closeSidebar(); });
  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape' || e.defaultPrevented || e.isComposing || e.keyCode === 229) return;
    if (document.querySelector('dialog[open]') || $('cmdkOverlay')?.hidden === false) return;
    if ($('settingsPanel')?.classList.contains('open')) {
      e.preventDefault();
      closeSettings();
    } else if ($('threadSearchBox')?.hidden !== false || document.activeElement !== $('threadSearchInput')) {
      closeSidebar();
    }
  });
}

/* ═══ Agent panel — one floating, non-modal card ═══════════════════════════
   Codex pins a content-sized card under the top bar's right edge. It never
   dims the page, never reserves a layout column, and has no dock/float
   duality — all of which caused the old logic bugs (auto-reopen on refresh,
   dead gutters, panels closing on window resize). Open/close is a pure
   toggle from the top bar ⊞ button, the rail icons, or Escape. */
function openRightbar() {
  if (document.body.classList.contains('code-viewer-open')) {
    window.ccodeCloseCodeViewer?.();
  }
  if (window.innerWidth <= 1100) {
    document.querySelector('.app')?.classList.add('sidebar-hidden');
  }
  window.CcodeArtifacts?.render();
  const bar = $('rightbar');
  if (!bar) return;
  const wasOpen = bar.classList.contains('open');
  bar.classList.add('open');
  document.body.classList.add('panel-open');
  localStorage.setItem('ccode.panel.open', '1');
  if (!bar.dataset.activeTab) bar.dataset.activeTab = rbActiveSec || 'artifacts';
  activateRightbarTab(bar.dataset.activeTab);
  syncPanelToggle();
  if (!wasOpen) {
    const body = bar.querySelector('.rb-body');
    if (body) body.scrollTop = 0;
  }
  requestAnimationFrame(() => positionChatRail());
}

function closeRightbar() {
  const bar = $('rightbar');
  if (bar) bar.classList.remove('open');
  document.body.classList.remove('panel-open');
  localStorage.setItem('ccode.panel.open', '0');
  syncPanelToggle();
  requestAnimationFrame(() => positionChatRail());
}

function toggleRightbar() {
  const bar = $('rightbar');
  if (!bar) return;
  if (bar.classList.contains('open')) closeRightbar();
  else openRightbar();
}

// Keep the top-bar toggle's pressed state and the rail buttons' highlight in
// step with the panel — closing via Escape used to leave stale highlights.
function syncPanelToggle() {
  const open = $('rightbar') && $('rightbar').classList.contains('open');
  const btn = $('tbPanel');
  if (btn) {
    btn.setAttribute('aria-pressed', String(!!open));
    btn.classList.toggle('on', !!open);
  }
  const rail = $('iconRail');
  if (rail) rail.querySelectorAll('.ir-btn[data-panel-sec]').forEach(b => {
    b.classList.toggle('on', !!open && b.dataset.panelSec === rbActiveSec);
  });
  // The message-nav rail repositions with the panel: left of it when docked,
  // far right when hidden.
  positionChatRail();
}

// The right panel uses Codex segmented tabs (Artifacts / Outputs / Sources / Tools).
// Legacy call sites still pass 'tools' | 'files' | 'runs' — map them onto sections.
const RB_TAB_TO_SEC = { artifacts: 'artifacts', tools: 'tools', files: 'sources', sources: 'sources', runs: 'outputs', outputs: 'outputs', agents: 'agents', subagents: 'agents', computer: 'computer' };

// Which section the panel is currently showing — drives the rail & tab highlight.
let rbActiveSec = 'artifacts';

function activateRightbarTab(tab) {
  const sec = RB_TAB_TO_SEC[tab] || tab || 'artifacts';
  rbActiveSec = sec;
  const bar = $('rightbar');
  if (bar) {
    bar.dataset.activeTab = sec;
    bar.querySelectorAll('#rightbarTabs [data-rb-tab]').forEach(btn => {
      const on = btn.dataset.rbTab === sec;
      btn.tabIndex = on ? 0 : -1;
      btn.classList.toggle('is-active', on);
      btn.setAttribute('aria-selected', String(on));
    });
    bar.querySelectorAll('.rb-sec').forEach(el => {
      const on = el.dataset.sec === sec;
      el.classList.toggle('is-tab-active', on);
      if (on) {
        el.classList.remove('collapsed');
        el.querySelector('.rb-sec-toggle')?.setAttribute('aria-expanded', 'true');
      }
    });
  }
  syncPanelToggle();
  if (sec === 'computer') window.ccodeRefreshComputerPanel?.(true);
  if (sec === 'agents') window.ccodeRefreshSubagentsPanel?.(true);
}

function setRightbarSection(sec, collapsed) {
  const el = document.querySelector('#rightbar .rb-sec[data-sec="' + sec + '"]');
  if (!el) return;
  el.classList.toggle('collapsed', !!collapsed);
  el.querySelector('.rb-sec-toggle').setAttribute('aria-expanded', collapsed ? 'false' : 'true');
}

// Rows past this many are folded behind the section's "View all" button so the
// 300px column stays scannable — Codex keeps these lists short too.
const RB_PREVIEW_ROWS = 6;
const RB_SEC_LIST_EL = { outputs: 'runLog', sources: 'fileList' };

function applyViewAll(sec) {
  const listId = RB_SEC_LIST_EL[sec];
  const btn = $(sec + 'ViewAll');
  if (!listId || !btn) return;
  const list = $(listId);
  const rows = list ? Array.from(list.children) : [];
  const expanded = list && list.dataset.rbExpanded === '1';
  rows.forEach((row, i) => { row.hidden = !expanded && i >= RB_PREVIEW_ROWS; });
  const extra = rows.length - RB_PREVIEW_ROWS;
  btn.hidden = extra <= 0;
  if (extra <= 0) return;                 // nothing folded — leave the label alone
  const c = btn.querySelector('.rba-count');
  if (c) c.textContent = expanded ? '' : '(' + rows.length + ')';
  const label = btn.firstElementChild;
  if (label) label.textContent = expanded ? t('collapse') : t('view_all');
}

// Keep the little counters next to each section header in sync with the lists.
function updateRightbarCounts() {
  const out = $('runLog');
  const src = $('fileList');
  const outN = String(out ? out.children.length : 0);
  const srcN = String(src ? src.children.length : 0);
  if ($('outputsCount')) $('outputsCount').textContent = outN;
  if ($('sourcesCount')) $('sourcesCount').textContent = srcN;
  if ($('rbTabOutputsCount')) $('rbTabOutputsCount').textContent = outN;
  if ($('rbTabSourcesCount')) $('rbTabSourcesCount').textContent = srcN;
  if ($('outputsEmpty')) $('outputsEmpty').style.display = (out && out.children.length) ? 'none' : '';
  if ($('sourcesEmpty')) $('sourcesEmpty').style.display = (src && src.children.length) ? 'none' : '';
  applyViewAll('outputs');
  applyViewAll('sources');
}

// `+` on Outputs opens the full run report; `+` on Sources attaches a file.
function handleRightbarAdd(sec) {
  if (sec === 'sources') {
    const attach = $('attachBtn');
    if (attach) { attach.click(); return; }
  }
  if (sec === 'outputs') {
    const list = $('runLog');
    if (list) list.dataset.rbExpanded = '1';
    applyViewAll('outputs');
    let recent = null;
    try { recent = (JSON.parse(localStorage.getItem('cyberfox_run_history') || '[]') || [])[0]; } catch (e) {}
    const rid = activeRunId || (recent && recent.id);
    if (rid) { loadReport(rid, true); openReportModal(); return; }
  }
  openRightbar();
}

// Keep a single tab stop per strip, including in the narrow two-row layout.
function setupViewTabs(strip) {
  if (!strip) return;
  const tabs = [...strip.querySelectorAll('[role="tab"]')];
  for (const tab of tabs) tab.tabIndex = tab.getAttribute('aria-selected') === 'true' ? 0 : -1;
  strip.addEventListener('keydown', event => {
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    const i = tabs.indexOf(event.target);
    if (i < 0) return;
    const next = { ArrowLeft:i-1, ArrowRight:i+1, Home:0, End:tabs.length-1 }[event.key];
    if (typeof next !== 'number') return;
    event.preventDefault();
    event.stopPropagation();
    const target = tabs[(next + tabs.length) % tabs.length];
    target.focus();
    target.click();
  });
}

function setupRightbar() {
  const bar = $('rightbar');
  if (!bar) return;
  setupViewTabs($('rightbarTabs'));
  try {
    const savedW = localStorage.getItem('ccode.rb.width');
    if (savedW) bar.style.setProperty('--rb-w', savedW);
  } catch (e) {}
  bar.addEventListener('click', e => {
    const rbTab = e.target.closest('#rightbarTabs [data-rb-tab]');
    if (rbTab) { activateRightbarTab(rbTab.dataset.rbTab); return; }
    // `+` sits inside the header row and must not toggle the section.
    const add = e.target.closest('.rb-add');
    if (add) { handleRightbarAdd(add.dataset.secAdd); return; }
    const toggle = e.target.closest('.rb-sec-toggle');
    if (toggle) {
      const sec = toggle.closest('.rb-sec');
      const next = !sec.classList.contains('collapsed');
      setRightbarSection(sec.dataset.sec, next);
      try { localStorage.setItem('ccode.rbsec.' + sec.dataset.sec, next ? '1' : '0'); } catch (err) {}
      return;
    }
    const all = e.target.closest('.rb-view-all');
    if (all) {
      const sec = all.closest('.rb-sec').dataset.sec;
      const list = $(RB_SEC_LIST_EL[sec]);
      if (!list) return;
      list.dataset.rbExpanded = list.dataset.rbExpanded === '1' ? '0' : '1';
      applyViewAll(sec);
    }
  });
  const resizer = $('rbResizerX');
  if (resizer) {
    resizer.addEventListener('pointerdown', ev => {
      if (window.innerWidth <= 1100) return;
      ev.preventDefault();
      const startX = ev.clientX;
      const startW = bar.getBoundingClientRect().width;
      bar.classList.add('is-resizing');
      document.body.style.cursor = 'col-resize';
      const onMove = me => {
        const maxW = Math.min(780, Math.round(window.innerWidth * 0.62));
        const nextW = Math.max(300, Math.min(maxW, Math.round(startW + (startX - me.clientX))));
        bar.style.setProperty('--rb-w', nextW + 'px');
        positionChatRail();
      };
      const onUp = () => {
        bar.classList.remove('is-resizing');
        document.body.style.cursor = '';
        window.removeEventListener('pointermove', onMove);
        window.removeEventListener('pointerup', onUp);
        try { localStorage.setItem('ccode.rb.width', bar.style.getPropertyValue('--rb-w')); } catch (e) {}
      };
      window.addEventListener('pointermove', onMove);
      window.addEventListener('pointerup', onUp);
    });
  }
  activateRightbarTab('artifacts');
  updateRightbarCounts();
  if ($('rightbarClose')) $('rightbarClose').addEventListener('click', closeRightbar);
  if ($('clearRunsBtn')) $('clearRunsBtn').addEventListener('click', clearRuns);
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && window.innerWidth <= 1100) closeRightbar();
  });
  if (window.innerWidth > 1100 && localStorage.getItem('ccode.panel.open') === '1') openRightbar();
}

// ---- Drawer (kept for legacy call sites — the rail opens the panel directly)
function openDrawer() {
  activateRightbarTab('tools');
  openRightbar();
}

// ---- Icon Rail (Codex far-left strip) ----
// Each rail button reuses an existing action; we just mark it active and
// delegate so the rail stays a pure navigation layer.
function setupIconRail() {
  const rail = $('iconRail');
  if (!rail) return;
  const wire = (id, fn) => {
    const b = $(id);
    if (b) b.addEventListener('click', fn);
  };
  wire('irHome', () => { if ($('newThreadBtn')) $('newThreadBtn').click(); });
  // Panel rail button: the tools entry is a TOGGLE for the agent panel; Sources
  // and Outputs are always reachable through the top-bar ⊞ toggle, so the
  // redundant per-section rail buttons were removed.
  const wirePanelSec = (id, sec) => {
    const b = $(id);
    if (!b) return;
    b.dataset.panelSec = sec;
    b.addEventListener('click', () => {
      closeSidebar();
      const bar = $('rightbar');
      if (bar && bar.classList.contains('open') && rbActiveSec === sec) { closeRightbar(); return; }
      activateRightbarTab(sec);
      openRightbar();
    });
  };
  wirePanelSec('irTools', 'tools');
  wire('irThemeToggle', () => {
    const next = document.body.classList.contains('theme-dark') ? 'light' : 'dark';
    if (typeof window.ccodeApplyTheme === 'function') window.ccodeApplyTheme(next);
  });
  wire('irSettings', () => openSettings());

  // Roving arrow-key navigation within the vertical app rail
  rail.addEventListener('keydown', e => {
    if (!['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(e.key)) return;
    const items = [...rail.querySelectorAll('.ir-btn')].filter(b => !b.hidden && b.getClientRects().length);
    const idx = items.indexOf(document.activeElement);
    if (idx < 0 || !items.length) return;
    e.preventDefault();
    const next = e.key === 'Home' ? 0
      : e.key === 'End' ? items.length - 1
      : (idx + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
    items[next]?.focus();
  });

  // Sidebar section fold toggles (Pinned / Recents)
  const wireFold = (btnId, secId, storageKey) => {
    const btn = $(btnId);
    const sec = $(secId);
    if (!btn || !sec) return;
    const apply = collapsed => {
      sec.classList.toggle('is-folded', collapsed);
      btn.setAttribute('aria-expanded', String(!collapsed));
    };
    try { apply(localStorage.getItem(storageKey) === '1'); } catch {}
    btn.addEventListener('click', () => {
      const next = !sec.classList.contains('is-folded');
      apply(next);
      try { localStorage.setItem(storageKey, next ? '1' : '0'); } catch {}
    });
  };
  wireFold('pinnedFoldBtn', 'pinnedSec', 'ccode.fold.pinned');
  wireFold('recentsFoldBtn', 'recentsSec', 'ccode.fold.recents');
}

// ---- Top bar (Codex full-width chrome) ----
// `←` goes home; the panel icon collapses/expands the sidebar.
function setupTopbar() {
  const toggle = $('tbSidebar');
  const app = document.querySelector('.app');
  if ($('tbHome')) $('tbHome').addEventListener('click', () => { closeSidebar(); if ($('newThreadBtn')) $('newThreadBtn').click(); });
  if (toggle && app) {
    toggle.addEventListener('click', () => {
      // Narrow screens use the off-canvas drawer, wide screens collapse in place.
      if (window.innerWidth <= 800) { toggleSidebar(); return; }
      const hidden = app.classList.toggle('sidebar-hidden');
      try { localStorage.setItem('ccode.sidebar.hidden', hidden ? '1' : '0'); } catch (e) {}
      positionChatRail();
    });
    try {
      if (window.innerWidth > 800 && localStorage.getItem('ccode.sidebar.hidden') === '1') {
        app.classList.add('sidebar-hidden');
      }
    } catch (e) {}
  }
  // Right-hand trio, Codex order: … (overflow) ⊞ (agent panel toggle) ⚙ (settings).
  if ($('tbPanel')) $('tbPanel').addEventListener('click', toggleRightbar);
  if ($('tbSettings')) $('tbSettings').addEventListener('click', () => openSettings());
  // The message-nav rail is positioned against the live message-column rect.
  window.addEventListener('resize', positionChatRail);
}

// ---- More ("…") overflow menu ----
// Reuses the settings-panel lang/theme controls' click handlers so behaviour
// stays in one place.
function setupMoreMenu() {
  const btn = $('moreMenuBtn');
  const menu = $('moreMenu');
  if (!btn || !menu) return;
  const close = () => { menu.hidden = true; btn.setAttribute('aria-expanded', 'false'); };
  btn.addEventListener('click', (e) => {
    e.stopPropagation();
    const open = menu.hidden;
    menu.hidden = !open;
    btn.setAttribute('aria-expanded', String(open));
  });
  document.addEventListener('click', (e) => {
    if (!menu.hidden && !menu.contains(e.target) && e.target !== btn) close();
  });
  menu.addEventListener('click', (e) => {
    const lang = e.target.closest('[data-more-lang]');
    if (lang) {
      const sp = document.querySelector('#langSwitch [data-lang="' + lang.dataset.moreLang + '"]');
      if (sp) sp.click();
      close();
      return;
    }
    const th = e.target.closest('[data-more-theme]');
    if (th) {
      const p = document.querySelector('#themeToggle .theme-pill[data-theme="' + th.dataset.moreTheme + '"]');
      if (p) p.click();
      close();
      return;
    }
    if (e.target.closest('#moreClearChat')) { clearChatHistory(); close(); }
  });
}

// ─── Command Palette (⌘K) ──────────────────────────────────────────────────
// Codex / Claude-style global launcher: one overlay, fuzzy search, grouped
// actions, full keyboard control. Actions reuse the app's own entry points so
// the palette never duplicates behaviour.
let cmdkItems = [];
let paletteThreads = [];
let paletteRemoteHits = [];
let paletteRemoteTimer = 0;
let paletteRemoteSeq = 0;
let paletteRequest;
let paletteReturnFocus = null;
let cmdkIndex = 0;

const commandIcons = {
  quick_open: 'folder', new_project_task: 'tasks', new_chat: 'plus', saved_prompts: 'star',
  archive_chat: 'download', restore_chat: 'upload', find_chat: 'search', mode_plan: 'tasks',
  mode_agent: 'sparkles', mode_ask: 'chat', compact: 'layers', export_md: 'download',
  clear_chat: 'close', report: 'file', target: 'target', tools_drawer: 'tools',
  terminal: 'terminal', outputs: 'terminal', plugins: 'puzzle', skills: 'sparkles',
  settings: 'settings', shortcuts: 'keyboard', theme: 'sun', lang: 'globe',
};

const CMDK_RECENT_KEY = 'ccode.cmdk_recent';
function readRecentCmdIds() {
  try {
    const arr = JSON.parse(localStorage.getItem(CMDK_RECENT_KEY) || '[]');
    return Array.isArray(arr) ? arr.slice(0, 3) : [];
  } catch { return []; }
}
function rememberRecentCmd(id) {
  if (!id) return;
  const next = [id, ...readRecentCmdIds().filter(x => x !== id)].slice(0, 3);
  try { localStorage.setItem(CMDK_RECENT_KEY, JSON.stringify(next)); } catch {}
}

function paletteCommands() {
  const sc = desktopShortcuts();
  return [
    { id: 'quick_open', group: () => t('grp_tools'), label: () => lang === 'zh' ? '快速打开项目文件' : 'Quick open project file', kbd: sc.quickOpen || (sc.mod + 'P'), glyph: '⌕', run: () => { closePalette(); window.ccodeOpenFileQuickOpen?.(''); } },
    { id: 'new_project_task', group: () => t('grp_chat'), label: () => lang === 'zh' ? '新建项目任务（选择目录或隔离工作区）' : 'New project task or isolated workspace', glyph: '▣', run: () => window.ccodeOpenNewTask() },
    { id: 'new_chat', group: () => t('grp_chat'), label: () => t('cmd_new'), kbd: sc.newChat || (sc.mod + 'N'), glyph: '✎', run: () => { const b = $('newThreadBtn'); if (b) b.click(); } },
    { id: 'saved_prompts', group: () => t('grp_chat'), glyph: '☆',
      label: () => lang === 'zh' ? '常用提示词 · 收藏当前草稿' : 'Saved prompts · Save current draft',
      run: () => window.ccodeOpenPrompts() },
    { id: 'archive_chat', group: () => t('grp_chat'), glyph: '↓',
      label: () => lang === 'zh' ? '归档当前对话' : 'Archive current conversation',
      run: () => { closePalette(); setThreadArchived(currentThreadKey,true); } },
    { id: 'restore_chat', group: () => t('grp_chat'), glyph: '↑',
      label: () => lang === 'zh' ? '取消归档当前对话' : 'Unarchive current conversation',
      run: () => { closePalette(); setThreadArchived(currentThreadKey,false); } },
    { id: 'find_chat', group: () => t('grp_chat'), label: () => lang === 'zh' ? '在当前对话中查找' : 'Find in conversation', kbd: sc.shift + 'F', glyph: '⌕', run: () => { closePalette(); window.CcodeLongform?.toggleSearch(true); } },
    { id: 'mode_plan', group: () => t('grp_chat'), label: () => lang === 'zh' ? '切换模式：规划模式 (Plan)' : 'Switch to Plan mode', glyph: '❖', run: () => { closePalette(); window.ccodeSetChatMode?.('plan'); } },
    { id: 'mode_agent', group: () => t('grp_chat'), label: () => lang === 'zh' ? '切换模式：自动执行 (Agent)' : 'Switch to Agent mode', glyph: '⚡', run: () => { closePalette(); window.ccodeSetChatMode?.('agent'); } },
    { id: 'mode_ask', group: () => t('grp_chat'), label: () => lang === 'zh' ? '切换模式：快速问答 (Ask)' : 'Switch to Ask mode', glyph: '💬', run: () => { closePalette(); window.ccodeSetChatMode?.('ask'); } },
    { id: 'compact', group: () => t('grp_chat'), label: () => lang === 'zh' ? '压缩当前对话记忆 (/compact)' : 'Compact conversation memory', glyph: '⇪', run: () => { closePalette(); window.CcodeLongform?.compactNow(); } },
    ...['docx','pdf'].map(ext => ({
      id: 'export_' + ext, group: () => t('grp_chat'), glyph: '↓',
      label: () => (lang === 'zh' ? '导出已保存对话为 ' : 'Export saved chat to ') + (ext === 'pdf' ? 'PDF' : 'Word'),
      run: () => { closePalette(); window.CcodeLongform?.exportDocument(ext); },
    })),
    { id: 'export_md', group: () => t('grp_chat'), label: () => lang === 'zh' ? '导出完整对话为 Markdown' : 'Export full conversation (.md)', kbd: sc.shift + 'E', glyph: '⤓', run: () => { closePalette(); window.CcodeLongform?.exportMarkdown(); } },
    { id: 'clear_chat', group: () => t('grp_chat'), label: () => t('cmd_clear'), glyph: '⌫', run: () => clearChatHistory() },
    { id: 'help', group: () => t('grp_chat'), label: () => t('cmd_help'), glyph: '?', run: () => { closePalette(); showHelp(); } },
    { id: 'scan', group: () => t('grp_scan'), label: () => t('cmd_scan'), glyph: '▶', run: () => { closePalette(); startFullScan(); } },
    { id: 'stop_run', group: () => t('grp_scan'), label: () => t('cmd_stop'), glyph: '■', run: () => {
      closePalette();
      const b = $('cancelRunBtn');
      if (b && b.style.display !== 'none') b.click(); else toast(t('no_active_run'), 'inf');
    } },
    { id: 'report', group: () => t('grp_scan'), label: () => t('cmd_report'), glyph: '▦', run: () => { closePalette(); openReportModal(); } },
    { id: 'target', group: () => t('grp_scan'), label: () => t('cmd_target'), glyph: '◎', run: () => { closePalette(); toggleTargetPop(true); } },
    { id: 'recon', group: () => t('grp_tools'), label: () => t('cmd_recon'), glyph: '⚡', run: () => { closePalette(); confirmToolRun('fingerprint'); } },
    { id: 'baseline', group: () => t('grp_tools'), label: () => t('cmd_baseline'), glyph: '⚡', run: () => { closePalette(); confirmToolRun('headers_analyze'); } },
    { id: 'dirmap', group: () => t('grp_tools'), label: () => t('cmd_dirmap'), glyph: '⚡', run: () => { closePalette(); confirmToolRun('directory_bruteforce'); } },
    { id: 'nuclei', group: () => t('grp_tools'), label: () => t('cmd_nuclei'), glyph: '⚡', run: () => { closePalette(); confirmToolRun('run_nuclei'); } },
    { id: 'tools_drawer', group: () => t('grp_tools'), label: () => t('cmd_tools'), kbd: sc.toggleCode || (sc.mod + 'E'), glyph: '▣', run: () => { closePalette(); openDrawer(); } },
    { id: 'terminal', group: () => t('grp_tools'), label: () => t('cmd_terminal'), kbd: sc.toggleTerminal || (sc.mod + 'J'), glyph: '>_', run: () => { closePalette(); toggleTerminal(true); } },
    { id: 'outputs', group: () => t('grp_ui'), label: () => t('cmd_outputs'), glyph: '☑', run: () => { closePalette(); openRightbar(); activateRightbarTab('runs'); } },
    { id: 'plugins', group: () => t('grp_ui'), label: () => t('cmd_plugins'), glyph: '⧉', run: () => { closePalette(); const b = $('navPlugins'); if (b) b.click(); } },
    { id: 'skills', group: () => t('grp_ui'), label: () => t('cmd_skills'), glyph: '✦', run: () => { closePalette(); const b = $('navSkills'); if (b) b.click(); } },
    { id: 'settings', group: () => t('grp_ui'), label: () => t('cmd_settings'), kbd: sc.settings || (sc.mod + ','), glyph: '⚙', run: () => { closePalette(); openSettings(); } },
    { id: 'shortcuts', group: () => t('grp_ui'), label: () => lang === 'zh' ? '快捷键指南' : 'Keyboard shortcuts', kbd: sc.shortcuts || (sc.mod + '/'), glyph: '⌨', run: () => { closePalette(); openShortcutsModal(); } },
    { id: 'theme', group: () => t('grp_ui'), label: () => t('cmd_theme'), glyph: '◐', run: () => { closePalette(); cycleTheme(); } },
    { id: 'lang', group: () => t('grp_ui'), label: () => t('cmd_lang'), glyph: '文', run: () => { closePalette(); toggleLang(); } },
  ];
}

// Subsequence fuzzy match: query chars must appear in order. Score favours
// matches closer to the start of the label.
function cmdkMatch(label, q) {
  if (!q) return 0;
  const hay = label.toLowerCase();
  const needle = q.toLowerCase();
  let idx = hay.indexOf(needle);
  if (idx >= 0) return 1000 - idx;             // substring: strongest
  let pos = 0;
  for (const ch of needle) {
    pos = hay.indexOf(ch, pos);
    if (pos < 0) return -1;
    pos++;
  }
  return 100 - pos;
}

async function openGlobalSearchHit(cid, query) {
  if (blockThreadChange()) return;
  const threads = readThreads();
  const existing = threads.find(th => th.conv_id === cid);
  if (existing) {
    loadThread(existing.id);
  } else {
    const navigation = ++threadNavigation;
    const original = conversationId;
    try {
      const page = await apiJson('/api/chat/' + encodeURIComponent(cid) + '/history?limit=100');
      if (navigation !== threadNavigation || original !== conversationId || blockThreadChange()) return;
      if (!Array.isArray(page.messages) || !page.messages.length) return;
      persistThreadSnapshot();
      window.CCodeWorkspace?.show("chat");
      currentThreadKey = null;
      conversationId = cid;
      lastUserMsg = '';
      clearSelectedFile();
      restoreComposerDraft();
      resetTerminalView();
      window.CcodeLongform?.resetSearch?.();
      window.CcodeLongform?.setMemory(null);
      chatHistory = page.messages;
      renderHistoryList(chatHistory);
      saveChatHistory();
    } catch (err) {
      toast(err?.message || (lang === 'zh' ? '加载历史会话失败' : 'Failed to load conversation'), 'err');
      return;
    }
  }
  if (!query) return;
  setTimeout(() => {
    if (conversationId !== cid) return;
    window.CcodeLongform?.toggleSearch(true);
    const inp = document.getElementById('chatSearchInput');
    if (inp && query) {
      inp.value = query;
      inp.dispatchEvent(new Event('input', { bubbles: true }));
    }
  }, 160);
}

function renderPalette(skipRemote = false) {
  const skip = skipRemote === true;
  if (!skip) {
    paletteRequest?.abort();
    paletteRemoteHits = [];
    paletteRemoteSeq++;
  }
  const list = $('cmdkList');
  const input = $('cmdkInput');
  if (!list || !input) return;
  const rawQ = input.value.trim();
  // Prefix routing: `@query` jumps directly into Project File Quick-Open; `>query` filters commands only.
  if (rawQ.startsWith('@')) {
    const fileQ = rawQ.slice(1).trim();
    closePalette();
    window.ccodeOpenFileQuickOpen?.(fileQ);
    return;
  }
  const commandsOnly = rawQ.startsWith('>');
  const q = commandsOnly ? rawQ.slice(1).trim() : rawQ;
  const scored = [];
  const commands = paletteCommands();
  if (!q) {
    const recentIds = readRecentCmdIds();
    const recentItems = recentIds
      .map(id => commands.find(c => c.id === id))
      .filter(Boolean)
      .map(c => ({ ...c, group: () => (lang === 'zh' ? '最近使用' : 'Recent') }));
    cmdkItems = [...recentItems, ...commands];
  } else {
    if (!commandsOnly) commands.push(...paletteThreads);
    for (const c of commands) {
      const score = cmdkMatch(c.label(), q);
      if (score >= 0) scored.push({ c, score });
    }
    scored.sort((a, b) => b.score - a.score);
    cmdkItems = scored.map(s => s.c);
    if (!commandsOnly && q.length >= 2 && paletteRemoteHits.length) {
      cmdkItems.push(...paletteRemoteHits);
    }
  }
  cmdkIndex = 0;
  input.removeAttribute('aria-activedescendant');
  if (!skip) {
    clearTimeout(paletteRemoteTimer);
    if (commandsOnly || q.length < 2) {
      paletteRemoteHits = [];
    } else {
      const seq = ++paletteRemoteSeq;
      paletteRemoteTimer = setTimeout(async () => {
        try {
          paletteRequest = new AbortController();
          const r = await fetch('/api/chats/search?q=' + encodeURIComponent(q) + '&limit=10', {signal:paletteRequest.signal});
          if (!r.ok || seq !== paletteRemoteSeq) return;
          const data = await r.json();
          const curQ = ($('cmdkInput')?.value || '').trim();
          if (seq !== paletteRemoteSeq || curQ !== q || $('cmdkOverlay')?.hidden) return;
          paletteRemoteHits = (data.matches || []).map(hit => ({
            group: () => lang === 'zh' ? '全部历史消息匹配' : 'Global history matches',
            label: () => hit.title || hit.cid,
            snippet: hit.snippet || '',
            kbd: hit.type === 'user' ? (lang === 'zh' ? '用户' : 'User') : 'ccode',
            glyph: '≡',
            run: () => openGlobalSearchHit(hit.cid, q),
          }));
          renderPalette(true);
        } catch (_) {}
      }, 160);
    }
  }
  if (!cmdkItems.length) {
    list.innerHTML = '<div class="cmdk-empty">' + esc(lang === 'zh' ? '没有匹配的命令或对话' : 'No matching commands or chats') + '</div>';
    return;
  }
  let html = '';
  let lastGroup = null;
  cmdkItems.forEach((c, i) => {
    const g = c.group();
    if (g !== lastGroup) { html += '<div class="cmdk-group">' + esc(g) + '</div>'; lastGroup = g; }
    const sub = c.snippet ? '<span class="cmdk-snippet">' + esc(c.snippet) + '</span>' : '';
    html += '<button class="cmdk-item' + (c.snippet ? ' has-snippet' : '') + (i === cmdkIndex ? ' on' : '') + '" type="button" tabindex="-1" role="option" aria-selected="' + (i === cmdkIndex) + '" id="cmdk-option-' + i + '" data-cmdk="' + i + '">' +
      '<span class="cmdk-glyph" aria-hidden="true">' +
        (Object.hasOwn(commandIcons, c.id) ? window.CCodeUI.icon(commandIcons[c.id]) : esc(c.glyph)) + '</span>' +
      '<span class="cmdk-label-wrap"><span class="cmdk-label">' + esc(c.label()) + '</span>' + sub + '</span>' +
      (c.kbd ? '<span class="cmdk-kbd">' + esc(c.kbd) + '</span>' : '') +
      '</button>';
  });
  list.innerHTML = html;
  selectCmdk(0);
}

function selectCmdk(index, scroll = true) {
  const option = $('cmdk-option-' + index);
  if (!option) return;
  const previous = $('cmdk-option-' + cmdkIndex);
  if (previous && previous !== option) {
    previous.classList.remove('on');
    previous.setAttribute('aria-selected', 'false');
  }
  cmdkIndex = index;
  option.classList.add('on');
  option.setAttribute('aria-selected', 'true');
  $('cmdkInput').setAttribute('aria-activedescendant', option.id);
  if (scroll) option.scrollIntoView({block: 'nearest'});
}

function moveCmdk(delta) {
  if (cmdkItems.length) selectCmdk((cmdkIndex + delta + cmdkItems.length) % cmdkItems.length);
}

function runCmdk(i) {
  const c = cmdkItems[i];
  if (!c) return;
  if (c.id) rememberRecentCmd(c.id);
  closePalette();
  c.run();
}

function openPalette() {
  const ov = $('cmdkOverlay');
  const input = $('cmdkInput');
  if (!ov || !ov.hidden) return;
  paletteReturnFocus = document.activeElement;
  threadTitles ??= indexThreadTitles(readThreads());
  paletteThreads = threadTitles.map(({id, title}) => ({
    group: () => t('recents'), label: () => title, glyph: '↗', run: () => loadThread(id)
  }));
  ov.hidden = false;
  if (input) { input.value = ''; input.placeholder = t('palette_ph'); }
  renderPalette();
  input?.setAttribute('aria-expanded', 'true');
  input?.setAttribute('aria-label', input.placeholder);
  $('cmdkClose')?.setAttribute('aria-label', lang === 'zh' ? '关闭命令面板' : 'Close command palette');
  input?.focus({preventScroll: true});
}

function closePalette() {
  const ov = $('cmdkOverlay');
  if (!ov || ov.hidden) return;
  ov.hidden = true;
  $('cmdkInput')?.setAttribute('aria-expanded', 'false');
  $('cmdkInput')?.removeAttribute('aria-activedescendant');
  const target = paletteReturnFocus?.isConnected && paletteReturnFocus !== document.body
    ? paletteReturnFocus : $('userInput');
  target?.focus({preventScroll: true});
  paletteReturnFocus = null;
  cmdkItems = [];
  paletteThreads = [];
  paletteRemoteHits = [];
  paletteRequest?.abort();
  paletteRemoteSeq++;
  clearTimeout(paletteRemoteTimer);
  cmdkIndex = 0;
}

function togglePalette() {
  const ov = $('cmdkOverlay');
  if (!ov) return;
  if (ov.hidden) openPalette(); else closePalette();
}

function cycleTheme() {
  const order = ['system', 'light', 'dark'];
  window.ccodeApplyTheme(order[(order.indexOf(document.body.dataset.theme) + 1) % order.length]);
}

function toggleLang() {
  const other = lang === 'zh' ? 'en' : 'zh';
  const sp = document.querySelector('#langSwitch [data-lang="' + other + '"]');
  if (sp) sp.click();
}

function setupCommandPalette() {
  const ov = $('cmdkOverlay');
  if (!ov) return;
  ov.addEventListener('mousedown', e => { if (e.target === ov) { e.preventDefault(); closePalette(); } });
  const input = $('cmdkInput');
  if (input) {
    input.addEventListener('input', renderPalette);
    input.addEventListener('keydown', e => {
      if (e.isComposing || e.keyCode === 229) { e.stopPropagation(); return; }
      if (e.key === 'Tab') { e.preventDefault(); $('cmdkClose')?.focus(); return; }
      if (['ArrowDown', 'ArrowUp', 'Enter', 'Escape'].includes(e.key)) e.stopPropagation();
      if (e.key === 'ArrowDown') { e.preventDefault(); moveCmdk(1); return; }
      if (e.key === 'ArrowUp') { e.preventDefault(); moveCmdk(-1); return; }
      if (e.key === 'Enter') { e.preventDefault(); runCmdk(cmdkIndex); return; }
      if (e.key === 'Escape') { e.preventDefault(); closePalette(); }
    });
  }
  const list = $('cmdkList');
  if (list) {
    list.addEventListener('click', e => {
      const item = e.target.closest('[data-cmdk]');
      if (!item) return;
      runCmdk(parseInt(item.dataset.cmdk, 10) || 0);
    });
    list.addEventListener('mousemove', e => {
      const item = e.target.closest('[data-cmdk]');
      if (!item) return;
      const i = parseInt(item.dataset.cmdk, 10) || 0;
      if (i !== cmdkIndex) selectCmdk(i, false);
    });
  }
  const close = $('cmdkClose');
  close?.addEventListener('click', closePalette);
  close?.addEventListener('keydown', e => {
    if (e.key === 'Tab') {
      e.preventDefault();
      input?.focus();
    } else if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      closePalette();
    }
  });
  const btn = $('cpPaletteBtn');
  if (btn) btn.addEventListener('click', openPalette);
}

// ─── Slash commands (composer) ──────────────────────────────────────────────
// DeepSeek/Claude-style "/" menu inside the input: type "/" to browse commands,
// ↑↓ to move, Enter/Tab to execute. Unknown /commands are reported in-chat.
let slashItems = [];
let slashIndex = 0;

function slashCommands() {
  return [
    { cmd: '/scan', label: () => t('cmd_scan'), run: () => startFullScan() },
    { cmd: '/stop', label: () => t('cmd_stop'), run: () => {
      const b = $('cancelRunBtn');
      if (b && b.style.display !== 'none') b.click(); else toast(t('no_active_run'), 'inf');
    } },
    { cmd: '/report', label: () => t('cmd_report'), run: () => openReportModal() },
    { cmd: '/tools', label: () => t('cmd_tools'), run: () => openDrawer() },
    { cmd: '/terminal', label: () => t('cmd_terminal'), run: () => toggleTerminal(true) },
    { cmd: '/browser', label: () => lang === 'zh' ? '打开或切换内建浏览器面板（支持持久登录与 AI 操控）' : 'Toggle built-in interactive browser pane', run: () => window.ccodeToggleBrowser?.() },
    { cmd: '/plugins', label: () => t('cmd_plugins'), run: () => { const b = $('navPlugins'); if (b) b.click(); } },
    { cmd: '/skills', label: () => t('cmd_skills'), run: () => { const b = $('navSkills'); if (b) b.click(); } },
    { cmd: '/settings', label: () => t('cmd_settings'), run: () => openSettings() },
    { cmd: '/target', label: () => t('cmd_target'), run: () => toggleTargetPop(true) },
    { cmd: '/new', label: () => t('cmd_new'), run: () => { const b = $('newThreadBtn'); if (b) b.click(); } },
    { cmd: '/plan', label: () => lang === 'zh' ? '切换为规划模式（只读分析并先出方案）' : 'Switch to Plan mode (read-only plan first)', run: () => window.ccodeSetChatMode?.('plan') },
    { cmd: '/agent', label: () => lang === 'zh' ? '切换为自动执行模式（读写文件与验证）' : 'Switch to Agent mode (full execution)', run: () => window.ccodeSetChatMode?.('agent') },
    { cmd: '/ask', label: () => lang === 'zh' ? '切换为快速问答模式（纯流式对话）' : 'Switch to Ask mode (fast direct chat)', run: () => window.ccodeSetChatMode?.('ask') },
    { cmd: '/compact', label: () => lang === 'zh' ? '压缩整理当前对话记忆' : 'Compact conversation memory', run: () => window.CcodeLongform?.compactNow() },
    { cmd: '/prompts', label: () => lang === 'zh' ? '常用提示词' : 'Saved prompts', run: () => window.ccodeOpenPrompts() },
    { cmd: '/word', label: () => lang === 'zh' ? '导出已保存对话为 Word' : 'Export saved chat to Word', run: () => window.CcodeLongform?.exportDocument('docx') },
    { cmd: '/pdf', label: () => lang === 'zh' ? '导出已保存对话为 PDF' : 'Export saved chat to PDF', run: () => window.CcodeLongform?.exportDocument('pdf') },
    { cmd: '/export', label: () => lang === 'zh' ? '导出完整对话为 Markdown' : 'Export full conversation (.md)', run: () => window.CcodeLongform?.exportMarkdown() },
    { cmd: '/find', label: () => lang === 'zh' ? '在当前对话中查找' : 'Find in conversation', run: () => window.CcodeLongform?.toggleSearch(true) },
    { cmd: '/clear', label: () => t('cmd_clear'), run: () => clearChatHistory() },
    { cmd: '/theme', label: () => t('cmd_theme'), run: () => cycleTheme() },
    { cmd: '/lang', label: () => t('cmd_lang'), run: () => toggleLang() },
    { cmd: '/keys', label: () => lang === 'zh' ? '查看快捷键指南 (Ctrl+/)' : 'Keyboard shortcuts (Ctrl+/)', run: () => openShortcutsModal() },
    { cmd: '/help', label: () => t('cmd_help'), run: () => showHelp() },
  ];
}

function updateSlashMenu() {
  const menu = $('slashMenu');
  const input = $('userInput');
  if (!menu || !input) return;
  const v = input.value;
  if (!v.startsWith('/') || /\s/.test(v.slice(1))) { hideSlashMenu(); return; }
  const q = v.slice(1).toLowerCase();
  slashItems = slashCommands().filter(c => c.cmd.slice(1).startsWith(q));
  if (!slashItems.length) { hideSlashMenu(); return; }
  slashIndex = 0;
  menu.innerHTML = slashItems.map((c, i) =>
    '<button class="slash-item' + (i === 0 ? ' on' : '') + '" type="button" data-slash="' + i + '">' +
    '<span class="slash-cmd">' + esc(c.cmd) + '</span>' +
    '<span class="slash-label">' + esc(c.label()) + '</span></button>').join('');
  menu.hidden = false;
}

function hideSlashMenu() {
  const menu = $('slashMenu');
  if (menu) { menu.hidden = true; menu.innerHTML = ''; }
  slashItems = [];
  slashIndex = 0;
}

function moveSlash(delta) {
  if (!slashItems.length) return;
  slashIndex = (slashIndex + delta + slashItems.length) % slashItems.length;
  const menu = $('slashMenu');
  if (!menu) return;
  menu.querySelectorAll('.slash-item').forEach((el, i) => el.classList.toggle('on', i === slashIndex));
  const on = menu.querySelector('.slash-item.on');
  if (on) on.scrollIntoView({ block: 'nearest' });
}

function acceptSlash() {
  const c = slashItems[slashIndex];
  const input = $('userInput');
  hideSlashMenu();
  if (input) { input.value = ''; $('sendBtn').disabled = true; autosizeComposer(); updateComposerStatus(); }
  if (c && c.run) c.run();
}

function runSlashText(msg) {
  const parts = msg.trim().split(/\s+/);
  const cmd = (parts[0] || '').toLowerCase();
  const c = slashCommands().find(x => x.cmd === cmd);
  if (!c) {
    addChat('system', t('unknown_cmd') + ': ' + cmd + ' — /help');
    return true;
  }
  c.run();
  return true;
}

function setupSlashMenu() {
  const menu = $('slashMenu');
  if (!menu) return;
  menu.addEventListener('mousedown', e => {
    const item = e.target.closest('[data-slash]');
    if (!item) return;
    e.preventDefault();
    slashIndex = parseInt(item.dataset.slash, 10) || 0;
    acceptSlash();
  });
}

// ─── @ Project File Mention Autocomplete (Codex / Antigravity / Claude parity) ─
let mentionItems = [];
let mentionIndex = 0;
let mentionRange = null;
let mentionTimer = 0;
let mentionSeq = 0;

function parseMentionTrigger(text, caret) {
  const s = String(text || '');
  const pos = typeof caret === 'number' ? Math.max(0, Math.min(caret, s.length)) : s.length;
  const before = s.slice(0, pos);
  const m = before.match(/(?:^|[\s([{"'，。！？、])@([^\s@]{0,64})$/);
  if (!m) return null;
  const query = m[1] || '';
  const start = pos - query.length - 1;
  return { start, end: pos, query };
}

function hideMentionMenu() {
  clearTimeout(mentionTimer);
  const menu = $('mentionMenu');
  if (menu) { menu.hidden = true; menu.innerHTML = ''; }
  mentionItems = [];
  mentionIndex = 0;
  mentionRange = null;
}

function renderMentionMenu(files, query) {
  const menu = $('mentionMenu');
  if (!menu) return;
  mentionItems = Array.isArray(files) ? files : [];
  if (!mentionItems.length) {
    if (!query) { hideMentionMenu(); return; }
    menu.innerHTML =
      '<div class="mention-head"><span>@ ' + (lang === 'zh' ? '引用项目文件' : 'Mention project file') + '</span></div>' +
      '<div class="mention-empty">' + (lang === 'zh' ? '未找到匹配文件' : 'No matching files') + '</div>';
    menu.hidden = false;
    return;
  }
  mentionIndex = Math.min(mentionIndex, mentionItems.length - 1);
  const iconHtml = typeof changeFileIcon === 'function'
    ? (name => changeFileIcon(name))
    : (name => '<span class="hc-icon ext-cfg">' + esc((name.split('.').pop() || 'FILE').slice(0, 3).toUpperCase()) + '</span>');
  const head = '<div class="mention-head"><span>@ ' + (lang === 'zh' ? '引用项目文件' : 'Mention project file') + '</span><span class="mention-hint">' + (lang === 'zh' ? '↑↓ 选择 · Tab/Enter 插入' : '↑↓ navigate · Tab/Enter insert') + '</span></div>';
  const rows = mentionItems.map((f, i) =>
    '<button class="mention-item' + (i === mentionIndex ? ' on' : '') + '" type="button" role="option" aria-selected="' + (i === mentionIndex) + '" data-mention="' + i + '">' +
      iconHtml(f.name) +
      '<span class="mention-name">' + esc(f.name) + '</span>' +
      '<span class="mention-dir" title="' + esc(f.path) + '">' + esc(f.dir === '.' ? '' : f.dir) + '</span>' +
    '</button>'
  ).join('');
  menu.innerHTML = head + '<div class="mention-list">' + rows + '</div>';
  menu.hidden = false;
}

function moveMention(delta) {
  if (!mentionItems.length) return;
  mentionIndex = (mentionIndex + delta + mentionItems.length) % mentionItems.length;
  const menu = $('mentionMenu');
  if (!menu) return;
  menu.querySelectorAll('.mention-item').forEach((el, i) => {
    const active = i === mentionIndex;
    el.classList.toggle('on', active);
    el.setAttribute('aria-selected', String(active));
  });
  menu.querySelector('.mention-item.on')?.scrollIntoView({ block: 'nearest' });
}

function acceptMention() {
  const item = mentionItems[mentionIndex];
  const input = $('userInput');
  if (!item || !input || !mentionRange) { hideMentionMenu(); return; }
  const val = input.value;
  const insert = '@' + item.path + ' ';
  const nextVal = val.slice(0, mentionRange.start) + insert + val.slice(mentionRange.end);
  const nextCaret = mentionRange.start + insert.length;
  hideMentionMenu();
  input.value = nextVal;
  input.focus();
  if (typeof input.setSelectionRange === 'function') input.setSelectionRange(nextCaret, nextCaret);
  autosizeComposer();
  updateComposerStatus();
}

function updateMentionMenu() {
  const input = $('userInput');
  const slash = $('slashMenu');
  if (!input || (slash && !slash.hidden)) { hideMentionMenu(); return; }
  const trig = parseMentionTrigger(input.value, input.selectionStart);
  if (!trig) { hideMentionMenu(); return; }
  mentionRange = trig;
  mentionIndex = 0;
  clearTimeout(mentionTimer);
  const seq = ++mentionSeq;
  mentionTimer = setTimeout(async () => {
    try {
      const cid = typeof conversationId === 'string' && conversationId ? conversationId : 'default';
      const r = await fetch('/api/project/files?conversation_id=' + encodeURIComponent(cid) + '&q=' + encodeURIComponent(trig.query) + '&limit=12');
      if (!r.ok || seq !== mentionSeq) return;
      const data = await r.json();
      if (seq !== mentionSeq || !mentionRange) return;
      renderMentionMenu(data.files || [], trig.query);
    } catch {}
  }, trig.query ? 55 : 20);
}

function setupMentionMenu() {
  const menu = $('mentionMenu');
  const input = $('userInput');
  if (!menu) return;
  menu.addEventListener('mousedown', e => {
    const item = e.target.closest('[data-mention]');
    if (!item) return;
    e.preventDefault();
    mentionIndex = parseInt(item.dataset.mention, 10) || 0;
    acceptMention();
  });
  input?.addEventListener('blur', () => { setTimeout(hideMentionMenu, 140); });
  window.ccodeParseMentionTrigger = parseMentionTrigger;
  window.ccodeRenderMentionMenu = renderMentionMenu;
}

// ─── 深度思考 chip (DeepSeek-style mode toggle) ─────────────────────────────
let deepThink = false;

function setupDeepThink() {
  const chip = $('composerDeep');
  if (!chip) return;
  try { deepThink = localStorage.getItem('ccode.deepthink') === '1'; } catch (e) {}
  chip.title = t('deep_hint');
  chip.addEventListener('click', () => {
    deepThink = !deepThink;
    try { localStorage.setItem('ccode.deepthink', deepThink ? '1' : '0'); } catch (e) {}
    applyDeepThink();
    toast(deepThink ? t('deep_on') : t('deep_off'), 'inf');
  });
  applyDeepThink();
}

function applyDeepThink() {
  const chip = $('composerDeep');
  if (!chip) return;
  chip.classList.toggle('on', deepThink);
  chip.setAttribute('aria-pressed', String(deepThink));
}

// ─── Regenerate (DeepSeek-style resend of the last user message) ────────────
let lastUserMsg = null;

function regenerateLast() {
  window.CcodeHistoryPages?.returnLatest();
  if (!lastUserMsg) { toast(t('nothing_to_regen'), 'inf'); return; }
  if (turnStartTs || activeRunId) return;
  submitMessage(lastUserMsg, {preserveDraft:true});
}

function regenIcon() {
  return '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="1 4 1 10 7 10"/><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"/></svg>';
}

// ---- Events ----
function setupEvents() {
  document.addEventListener('click', async event=>{
    const foldBtn=event.target.closest('[data-fold-code]');
    if(foldBtn){
      const box=foldBtn.closest('.md-code');
      if(!box)return;
      const collapsed=box.classList.toggle('is-code-collapsed');
      const headBtn=box.querySelector('.md-code-head [data-fold-code]');
      if(headBtn){
        headBtn.textContent=collapsed?(lang==='zh'?'展开':'Expand'):(lang==='zh'?'收起':'Collapse');
        headBtn.setAttribute('aria-expanded',String(!collapsed));
      }
      if(collapsed){
        const rect=box.getBoundingClientRect();
        if(rect.top<64)box.scrollIntoView({block:'nearest',behavior:'smooth'});
      }
      return;
    }
    const wrapBtn=event.target.closest('[data-wrap-code]');
    if(wrapBtn){
      const box=wrapBtn.closest('.md-code');
      if(!box)return;
      const wrapped=box.classList.toggle('is-code-wrap');
      wrapBtn.classList.toggle('is-on',wrapped);
      wrapBtn.setAttribute('aria-pressed',String(wrapped));
      return;
    }
    const lineNoBtn=event.target.closest('[data-linenos-code]');
    if(lineNoBtn){
      const box=lineNoBtn.closest('.md-code');
      if(!box)return;
      const on=box.classList.toggle('has-linenos');
      lineNoBtn.classList.toggle('is-on',on);
      lineNoBtn.setAttribute('aria-pressed',String(on));
      return;
    }
    const sidebarBtn=event.target.closest('[data-sidebar-code]');
    if(sidebarBtn){
      const box=sidebarBtn.closest('.md-code');
      const raw=box?.querySelector('code')?.textContent||'';
      if(!raw.trim())return;
      const codeLang=sidebarBtn.dataset.lang||box?.dataset?.lang||'text';
      window.CcodeArtifacts?.openCodeInSidebar?.({lang:codeLang,code:raw});
      return;
    }
    const runBtn=event.target.closest('[data-run-code]');
    if(runBtn){
      const raw=(runBtn.closest('.md-code')?.querySelector('code')?.textContent||'').trim();
      if(!raw)return;
      const codeLang=(runBtn.dataset.lang||'').toLowerCase();
      const drawer=$('terminalDrawer');
      if(drawer&&drawer.hidden)$('tbTerminal')?.click();
      const shellSel=$('termShell');
      if(shellSel&&!shellSel.closest('[hidden]')){
        if((codeLang==='cmd'||codeLang==='bat'||codeLang==='dos')&&shellSel.value!=='cmd'){
          shellSel.value='cmd';shellSel.dispatchEvent(new Event('change',{bubbles:true}));
        }else if((codeLang==='powershell'||codeLang==='ps1'||codeLang==='pwsh')&&shellSel.value==='cmd'){
          shellSel.value='powershell';shellSel.dispatchEvent(new Event('change',{bubbles:true}));
        }
      }
      const compact=raw.replace(/\r?\n\s*/g,' ');
      const inp=$('termInput');
      if(inp){
        inp.value=compact;
        setTimeout(()=>{inp.focus();inp.select();},60);
      }
      if(typeof toast==='function')toast('已填入终端，按 Enter 执行','ok');
      return;
    }
    const copyTblBtn=event.target.closest('[data-copy-table]');
    if(copyTblBtn){
      const tbl=copyTblBtn.closest('.md-table-wrap')?.querySelector('table');
      if(!tbl)return;
      const mode=copyTblBtn.dataset.copyTable||'tsv';
      const readRow=tr=>[...tr.children].map(td=>String(td.textContent||'').replace(/\s+/g,' ').trim());
      const headRow=tbl.querySelector('thead tr');
      const bodyRows=[...tbl.querySelectorAll('tbody tr')];
      let out='';
      if(mode==='md'){
        const h=headRow?readRow(headRow):[];
        const escMd=s=>s.replace(/\|/g,'\\|');
        if(h.length){
          out+='| '+h.map(escMd).join(' | ')+' |\n| '+h.map(()=>'---').join(' | ')+' |\n';
        }
        out+=bodyRows.map(tr=>'| '+readRow(tr).map(escMd).join(' | ')+' |').join('\n');
      }else{
        const all=headRow?[headRow,...bodyRows]:bodyRows;
        out=all.map(tr=>readRow(tr).join('\t')).join('\n');
      }
      await copyText(out);
      const prev=copyTblBtn.textContent;
      copyTblBtn.textContent=t('copied');
      setTimeout(()=>{copyTblBtn.textContent=prev;},1200);
      return;
    }
    const button=event.target.closest('[data-copy-code]');
    if(!button)return;
    const text=button.closest('.md-code')?.querySelector('code')?.textContent||'';
    await copyText(text);button.textContent='✓ ' + t('copied');
    clearTimeout(button._resetCopy);
    button._resetCopy=setTimeout(()=>button.textContent=lang==='zh'?'复制':'Copy',1500);
  });
  $('sendBtn').addEventListener('click', () => { if ((chatRequestActive || activeRunId) && !$('userInput').value.trim()) stopActiveTask(); else sendMessage(); });
  $('composerStopBtn').addEventListener('click', stopActiveTask);
  if ($('composerMode')) {
    $('composerMode').addEventListener('click', () => window.ccodeCycleChatMode?.());
    window.ccodeSetChatMode?.(typeof getChatMode === 'function' ? getChatMode() : 'agent', true);
  }
  if ($('composerSteerBtn')) $('composerSteerBtn').addEventListener('click', () => window.ccodeSteerActiveNow?.());
  $('wsCodeBtn')?.addEventListener('click', () => window.ccodeToggleWorkspacePane?.());
  $('wsFindBtn')?.addEventListener('click', () => window.CcodeLongform?.toggleSearch(true));
  $('wsCompactBtn')?.addEventListener('click', () => window.CcodeLongform?.compactNow());
  $('wsExportBtn')?.addEventListener('click', () => window.CcodeLongform?.exportMarkdown());
  $('wsShortcutsBtn')?.addEventListener('click', () => openShortcutsModal());
  $('userInput').addEventListener('keydown', e => {
    if (e.isComposing || e.keyCode === 229) return;
    // Slash menu or @ mention picker has keyboard priority while visible.
    const menu = $('slashMenu');
    if (menu && !menu.hidden) {
      if (e.key === 'ArrowDown') { e.preventDefault(); moveSlash(1); return; }
      if (e.key === 'ArrowUp') { e.preventDefault(); moveSlash(-1); return; }
      if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); acceptSlash(); return; }
      if (e.key === 'Escape') { e.preventDefault(); hideSlashMenu(); return; }
    }
    const mMenu = $('mentionMenu');
    if (mMenu && !mMenu.hidden && mentionItems.length) {
      if (e.key === 'ArrowDown') { e.preventDefault(); moveMention(1); return; }
      if (e.key === 'ArrowUp') { e.preventDefault(); moveMention(-1); return; }
      if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); acceptMention(); return; }
      if (e.key === 'Escape') { e.preventDefault(); hideMentionMenu(); return; }
    }
    // Codex parity: ArrowUp in an empty composer recalls the last user prompt for quick tweak/resend
    if (e.key === 'ArrowUp' && !$('userInput').value && !e.shiftKey && !e.ctrlKey && !e.metaKey && !e.altKey) {
      const prev = lastUserMsg || [...chatHistory].reverse().find(m => m && m.type === 'user' && m.text)?.text || '';
      if (prev) {
        e.preventDefault();
        setComposerValue(prev);
        const inp = $('userInput');
        if (inp) inp.setSelectionRange(prev.length, prev.length);
      }
      return;
    }
    // Claude Code / Codex parity: Shift+Tab cycles Agent -> Plan -> Ask mode
    if (e.key === 'Tab' && e.shiftKey && !e.ctrlKey && !e.metaKey) {
      e.preventDefault();
      window.ccodeCycleChatMode?.();
      return;
    }
    // Codex parity: Ctrl+Enter while a turn is running steers the active turn immediately
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey) && chatRequestActive && !activeAccountTurn && $('userInput').value.trim()) {
      e.preventDefault();
      window.ccodeSteerActiveNow?.();
      return;
    }
    if (e.key !== 'Enter' || e.shiftKey || e.isComposing) return;
    e.preventDefault();
    sendMessage();
  });
  // Double-Esc during active streaming stops cleanly without accidental cancellation.
  let lastEscStopAt = 0;
  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape' || e.defaultPrevented) return;
    if (!(chatRequestActive || activeRunId)) { lastEscStopAt = 0; return; }
    if (document.querySelector('#cmdkOverlay:not([hidden]), #settingsPanel.open, .out-viewer, #winControlModal.open, dialog[open], .msg.u.is-editing')) return;
    const now = Date.now();
    if (now - lastEscStopAt <= 1600) {
      lastEscStopAt = 0;
      stopActiveTask();
    } else {
      lastEscStopAt = now;
      toast(lang === 'zh' ? '再按一次 Esc 停止当前回复' : 'Press Esc again to stop', 'inf');
    }
  });
  // Cmd/Ctrl+Enter also sends; ⌘K opens the command palette; ⌘N starts a new
  // thread; Esc dismisses the tool-confirm modal and closes the palette.
  document.addEventListener('keydown', e => {
    if (e.defaultPrevented || e.isComposing || e.keyCode === 229 || document.querySelector('dialog[open]')) return;
    const mod = e.metaKey || e.ctrlKey;
    if (mod && (e.key === 'k' || e.key === 'K')) {
      e.preventDefault();
      togglePalette();
      return;
    }
    if (mod && (e.key === 'n' || e.key === 'N')) {
      e.preventDefault();
      const b = $('newThreadBtn');
      if (b) b.click();
      return;
    }
    if (mod && e.key === ',') {
      e.preventDefault();
      openSettings();
      return;
    }
    if (mod && (e.key === 'j' || e.key === 'J')) {
      e.preventDefault();
      toggleTerminal();
      return;
    }
    if (e.key === 'Escape' && $('cmdkOverlay') && !$('cmdkOverlay').hidden) {
      closePalette();
      return;
    }
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter' && $('cmdkOverlay')?.hidden !== false && !$('settingsPanel')?.classList.contains('open')) {
      sendMessage();
      return;
    }
    if (e.key === 'Escape' && $('toolConfirmOverlay') && $('toolConfirmOverlay').style.display !== 'none') {
      closeToolConfirm();
      return;
    }
    if (e.key === 'Escape' && outViewerEl) {
      closeOutputViewer();
    }
  });
  if ($('chatScroll')) $('chatScroll').addEventListener('scroll', () => {
    if (!chatUnread) return;
    const el = $('chatScroll');
    const distBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    if (distBottom < 80) setChatUnread(false);
  }, {passive: true});
  document.addEventListener('keydown', e => {
    if (e.defaultPrevented || e.isComposing || document.querySelector('dialog[open]')) return;
    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key === '/') {
      e.preventDefault();
      openShortcutsModal();
    }
  });

  $('providerSelect').addEventListener('change', e => {
    if (getModel() || !bootstraps.has(selectedProvider)) providerModels[selectedProvider] = getModel();
    const prevKey = $('apiKey').value.trim();
    if (prevKey && selectedProvider !== 'ollama') {
      providerKeys[selectedProvider] = prevKey;
      persistApiKey(selectedProvider, prevKey);
    }
    window.ccodeCancelCloudModels?.(selectedProvider);
    selectedProvider = e.target.value;
    $('apiKey').value = providerKeys[selectedProvider] || '';
    $('modelCustom').value = providerModels[selectedProvider] || '';
    selectedModel = providerModels[selectedProvider] || '';
    updateProviderUI();
    renderApiKeyStatus();
    loadModels();
    saveSettings();
    updateModelBadge();
    window.ccodeNotifyModelSwitch?.({ kind: 'provider', provider: selectedProvider, model: selectedModel });
  });

  $('modelSelect').addEventListener('change', e => {
    selectedModel = e.target.value;
    saveSettings();
    updateModelBadge();
    window.ccodeRenderComposerMediaTray?.();
    if (selectedModel) window.ccodeNotifyModelSwitch?.({ kind: 'model', provider: selectedProvider, model: selectedModel });
  });

  // Auto-save all settings + persist API key securely to local DPAPI vault
  $('apiKey').addEventListener('input', () => {
    window.ccodeCancelCloudModels?.(selectedProvider);
    if (selectedProvider === 'custom' && $('apiKey').value.trim()) window.ccodeConfirmModelUrl?.(true);
    const val = $('apiKey').value.trim();
    providerKeys[selectedProvider] = val;
    saveSettings();
    updateConnectionStatus();
    clearTimeout(apiKeySaveTimer);
    if (val && selectedProvider !== 'ollama') {
      const provider = selectedProvider;
      apiKeySaveTimer = setTimeout(() => persistApiKey(provider, val), 550);
    }
  });
  $('apiKey').addEventListener('blur', () => {
    clearTimeout(apiKeySaveTimer);
    const val = $('apiKey').value.trim();
    if (val && selectedProvider !== 'ollama') persistApiKey(selectedProvider, val);
  });
  $('ollamaUrl').addEventListener('input', saveSettings);
  let modelReloadTimer;
  $('ollamaUrl').addEventListener('input', () => {
    if (selectedProvider !== 'ollama') return;
    clearTimeout(modelReloadTimer);
    // A response from the previous URL can arrive during the debounce interval.
    ++modelLoadVersion;
    ollamaCatalogRequest?.abort();
    $('modelSelect').disabled = true;
    const url = $('ollamaUrl').value;
    modelReloadTimer = setTimeout(() => {
      if (selectedProvider === 'ollama' && $('ollamaUrl').value === url) loadModels();
    }, 450);
  });

  let customUrlTimer;
  function markPreset(url) {
    $('customUrlPresets')?.querySelectorAll('[data-preset-url]').forEach(b =>
      b.classList.toggle('is-active', b.dataset.presetUrl === url));
  }
  $('customBaseUrl').addEventListener('input', () => {
    window.ccodeCancelCloudModels?.('custom');
    window.ccodeConfirmModelUrl?.(false);
    markPreset($('customBaseUrl').value.trim());
    saveSettings();
    if (selectedProvider !== 'custom') return;
    clearTimeout(customUrlTimer);
    const val = $('customBaseUrl').value.trim();
    if (/^https?:\/\/\S+/i.test(val)) {
      customUrlTimer = setTimeout(() => {
        if (selectedProvider === 'custom' && $('customBaseUrl').value.trim() === val) {
          window.ccodeRefreshCloudModels?.('custom', true);
        }
      }, 550);
    }
  });
  $('customBaseUrl').addEventListener('blur', () => {
    clearTimeout(customUrlTimer);
    const val = $('customBaseUrl').value.trim();
    if (selectedProvider === 'custom' && /^https?:\/\/\S+/i.test(val)) {
      window.ccodeRefreshCloudModels?.('custom', true);
    }
  });
  if ($('customUrlPresets')) {
    $('customUrlPresets').addEventListener('click', (e) => {
      const btn = e.target.closest('[data-preset-url]');
      if (!btn) return;
      const url = btn.dataset.presetUrl || '';
      const previous = $('customBaseUrl')?.value?.trim() || '';
      let sameOrigin = false;
      try { sameOrigin = new URL(previous).origin === new URL(url).origin; } catch {}
      clearTimeout(customUrlTimer);
      window.ccodeCancelCloudModels?.('custom');
      if (!sameOrigin) window.ccodeConfirmModelUrl?.(false);
      markPreset(url);
      const defModel = btn.dataset.presetModel || '';
      if (url && $('customBaseUrl')) $('customBaseUrl').value = url;
      if (defModel && $('modelCustom') && !$('modelCustom').value.trim()) $('modelCustom').value = defModel;
      else if (defModel && $('modelCustom')) $('modelCustom').value = defModel;
      saveSettings();
      updateComposerModelLabel();
      void window.ccodeSyncCustomVisionPref?.();
      window.ccodeRenderComposerMediaTray?.();
      window.ccodeRefreshRuntimeCapabilities?.();
      if (hasProviderKey('custom') && sameOrigin) window.ccodeRefreshCloudModels?.('custom', true);
      else window.ccodeSyncCloudModelPicker?.('custom', {loading:false, warning:hasProviderKey('custom') ? '接口厂商已更改，请确认 API Key 与新地址匹配后点击「获取模型」' : '已填入预设，请配置对应 API Key 后点击「获取模型」'});
      toast((lang === 'zh' ? '已填充接口预设：' : 'Applied preset: ') + btn.textContent.trim(), 'ok');
    });
  }
  async function syncCustomVisionPref() {
    if (selectedProvider !== 'custom') return;
    const sel = $('customVisionMode');
    const hint = $('customVisionHint');
    const base = $('customBaseUrl')?.value?.trim() || '';
    const mod = $('modelCustom')?.value?.trim() || selectedModel || '';
    if (!sel || !mod) return;
    try {
      const r = await fetch('/api/media/vision-pref?base_url=' + encodeURIComponent(base) + '&model=' + encodeURIComponent(mod));
      if (!r.ok) return;
      const d = await r.json();
      sel.value = d.mode || 'auto';
      window.ccodeSetCustomVisionEffective?.(Boolean(d.effective));
      if (hint) {
        const zh = lang === 'zh';
        if (d.mode === 'force_on') hint.textContent = zh ? '已强制启用 image_url 原生视觉直传' : 'Forced image_url vision ON';
        else if (d.mode === 'force_off') hint.textContent = zh ? '已强制关闭视觉直传，图片将走本机 OCR' : 'Forced OCR-only fallback';
        else if (d.learned === false) hint.textContent = zh ? '已自动学习：该模型拒绝 image_url，已记住直接回退 OCR（可切换强制启用）' : 'Learned: model rejects image_url (auto OCR)';
        else if (d.learned === true) hint.textContent = zh ? '已自动学习：该模型支持 image_url 原生视觉' : 'Learned: native image_url supported';
        else hint.textContent = d.hinted ? (zh ? '模型名含视觉标识，将直接启用原生识图' : 'Vision model detected') : (zh ? '首次发图自动探测，不支持时无痛回退并记住' : 'Auto-probed on first image turn');
      }
      window.ccodeRenderComposerMediaTray?.();
    } catch {}
  }
  window.ccodeSyncCustomVisionPref = syncCustomVisionPref;
  $('customVisionMode')?.addEventListener('change', async () => {
    const sel = $('customVisionMode');
    const base = $('customBaseUrl')?.value?.trim() || '';
    const mod = $('modelCustom')?.value?.trim() || selectedModel || '';
    if (!sel || !mod) return;
    try {
      const r = await fetch('/api/media/vision-pref', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ base_url: base, model: mod, mode: sel.value }),
      });
      if (r.ok) {
        await syncCustomVisionPref();
        window.ccodeRefreshRuntimeCapabilities?.();
        toast(lang === 'zh' ? '已保存当前模型视觉直传策略' : 'Saved model vision policy', 'ok');
      }
    } catch {}
  });
  async function refreshMediaCacheStatus() {
    const status = $('mediaCacheStatus');
    if (!status) return;
    try {
      const r = await fetch('/api/media/cache');
      if (!r.ok) return;
      const d = await r.json();
      const cnt = Number(d.files || 0);
      const sz = typeof fmtSize === 'function' ? fmtSize(Number(d.bytes || 0)) : `${d.bytes || 0} B`;
      status.textContent = lang === 'zh'
        ? (cnt ? `当前本地媒体缓存：${cnt} 个文件（${sz}）` : '当前本地媒体缓存为空（0 B）')
        : (cnt ? `Local media cache: ${cnt} files (${sz})` : 'Local media cache is empty (0 B)');
    } catch {}
  }
  window.ccodeRefreshMediaCache = refreshMediaCacheStatus;
  $('mediaCacheClearBtn')?.addEventListener('click', async () => {
    const btn = $('mediaCacheClearBtn');
    if (btn) btn.disabled = true;
    try {
      const r = await fetch('/api/media/cache', { method: 'DELETE' });
      const d = r.ok ? await r.json() : {};
      const freed = typeof fmtSize === 'function' ? fmtSize(Number(d.freed_bytes || 0)) : '0 B';
      toast(lang === 'zh' ? `已清理 ${d.removed_files || 0} 个媒体缓存文件（释放 ${freed}）` : `Cleared ${d.removed_files || 0} cached media files (${freed})`, 'ok');
      await refreshMediaCacheStatus();
    } catch (err) {
      toast((lang === 'zh' ? '清理失败：' : 'Clear failed: ') + (err?.message || ''), 'err');
    } finally {
      if (btn) btn.disabled = false;
    }
  });
  if ($('cloudFetchModelsBtn')) {
    $('cloudFetchModelsBtn').addEventListener('click', async () => {
      if (selectedProvider === 'custom') window.ccodeConfirmModelUrl?.(true);
      const typedKey = $('apiKey')?.value?.trim() || '';
      if (typedKey && selectedProvider !== 'ollama') await persistApiKey(selectedProvider, typedKey);
      window.ccodeRefreshCloudModels?.(selectedProvider, true);
    });
  }
  if ($('cloudModelSelect')) {
    $('cloudModelSelect').addEventListener('change', () => {
      const chosen = $('cloudModelSelect').value.trim();
      if (!chosen) return;
      if ($('modelCustom')) $('modelCustom').value = chosen;
      selectedModel = chosen;
      saveSettings();
      updateModelBadge();
      updateConnectionStatus();
      window.ccodeNotifyModelSwitch?.({ kind: 'model', provider: selectedProvider, model: chosen });
    });
  }
  $('targetUrl').addEventListener('input', saveSettings);
  $('targetUrl').addEventListener('input', () => { updateTargetBadge(); updatePanelSummary(); });
  $('maxSteps').addEventListener('input', saveSettings);
  $('proxyUrl').addEventListener('input', saveSettings);
  $('playbookSelect').addEventListener('change', saveSettings);
  $('modelCustom').addEventListener('input', function() { selectedModel = this.value; saveSettings(); updateModelBadge(); window.ccodeRenderComposerMediaTray?.(); });
  $('modelCustom').addEventListener('change', function() {
    const val = this.value.trim();
    if (selectedProvider === 'custom') void window.ccodeSyncCustomVisionPref?.();
    if (val) window.ccodeNotifyModelSwitch?.({ kind: 'model', provider: selectedProvider, model: val });
  });
  $('maxOutputTokens')?.addEventListener('change', () => {
    saveSettings();
    const sel = $('maxOutputTokens');
    const txt = sel?.selectedOptions?.[0]?.textContent || '';
    if (txt) toast((typeof lang === 'undefined' || lang === 'zh' ? '已更新输出长度：' : 'Output length: ') + txt, 'ok');
  });

  $('startScanBtn').addEventListener('click', startFullScan);
  $('stopBtn').addEventListener('click', stopActiveTask);
  if ($('cancelRunBtn')) $('cancelRunBtn').addEventListener('click', stopActiveTask);




  // Clear chat
  if ($('clearChatBtn')) $('clearChatBtn').addEventListener('click', clearChatHistory);
  if ($('newThreadBtn')) $('newThreadBtn').addEventListener('click', () => {
    if (blockThreadChange()) return;
    clearChatHistory();
    window.ccodeRememberProject?.(null, null);
    drawGreeting();
    closeSidebar();
    $('userInput')?.focus();
  });

  // Codex chrome: composer model chip + workspace header
  if ($('composerModel')) $('composerModel').addEventListener('click', e => {
    if (typeof window.ccodeToggleModelPop === 'function') window.ccodeToggleModelPop(e);
    else openSettings(['ollama','codex','antigravity','claude'].includes(selectedProvider) ? 'modelSelect' : 'modelCustom');
  });
  if ($('wsName')) $('wsName').addEventListener('click', () => openSettings());
  if ($('wsSearch')) $('wsSearch').addEventListener('click', () => window.CCodeWorkspace?.searchThreads());


  // Attach button triggers file input (multi-select)
  $('attachBtn').addEventListener('click', function() { $('fileInput').click(); });
  $('fileInput').addEventListener('change', function(e) {
    if (e.target.files && e.target.files.length) enqueueUploads(e.target.files);
    e.target.value = '';
  });

  // Paste an image (or any file) straight from the clipboard into the composer.
  $('userInput')?.addEventListener('paste', pasteComposerAttachments);

  // File chip remove
  $('fileChipRemove').addEventListener('click', () => { if (!isChatBusy()) { clearSelectedFile(); persistThreadSnapshot(); } });

  // Drag and drop on main area
  var main = document.querySelector('.main');
  var overlay = $('fileDropOverlay');
  var dragCounter = 0;

  document.addEventListener('dragenter', function(e) {
    e.preventDefault();
    dragCounter++;
    if (overlay) overlay.classList.add('on');
  });
  document.addEventListener('dragleave', function(e) {
    dragCounter--;
    if (dragCounter <= 0) {
      dragCounter = 0;
      if (overlay) overlay.classList.remove('on');
    }
  });
  document.addEventListener('dragover', function(e) { e.preventDefault(); });
  document.addEventListener('drop', function(e) {
    e.preventDefault();
    dragCounter = 0;
    if (overlay) overlay.classList.remove('on');
    if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
      enqueueUploads(e.dataTransfer.files);
    }
  });

  // Report modal export buttons
  $('exportJsonBtn').addEventListener('click', async function() {
    if (!activeReportRunId) return;
    try {
      const r = await fetch('/api/runs/' + encodeURIComponent(activeReportRunId) + '/export/json');
      if (!r.ok) throw Error('HTTP ' + r.status);
      await window.ccodeExportFile({ filename: `report-${activeReportRunId}.json`, content: await r.text(), mime: 'application/json;charset=utf-8' });
    } catch (err) { toast((lang === 'zh' ? '导出失败：' : 'Export failed: ') + (err?.message || ''), 'err'); }
  });
  $('exportMdBtn').addEventListener('click', async function() {
    if (!activeReportRunId) return;
    try {
      const r = await fetch('/api/runs/' + encodeURIComponent(activeReportRunId) + '/export/md');
      if (!r.ok) throw Error('HTTP ' + r.status);
      await window.ccodeExportFile({ filename: `report-${activeReportRunId}.md`, content: await r.text(), mime: 'text/markdown;charset=utf-8' });
    } catch (err) { toast((lang === 'zh' ? '导出失败：' : 'Export failed: ') + (err?.message || ''), 'err'); }
  });
  if ($('reportOverlay')) $('reportOverlay').addEventListener('click', function(e) {
    const filter = e.target.closest('[data-sev]');
    if (!filter || !filter.closest('#reportStats, #reportFilters')) return;
    reportFilter = filter.dataset.sev || 'all';
    renderReportVulns(activeReportData || {});
  });

  // Rightbar file action buttons
  if ($('fileAnalyzeBtn')) $('fileAnalyzeBtn').addEventListener('click', () => runFileAction(analyzeFile));
  if ($('fileStringsBtn')) $('fileStringsBtn').addEventListener('click', () => runFileAction(listStrings));
  if ($('fileImageBtn')) $('fileImageBtn').addEventListener('click', () => runFileAction(analyzeImage));
  if ($('fileLsbBtn')) $('fileLsbBtn').addEventListener('click', () => runFileAction(decodeLSB));
  if ($('fileBurpReplayBtn')) $('fileBurpReplayBtn').addEventListener('click', () => confirmToolRun('burp_weak_password_replay'));
  if ($('toolConfirmClose')) $('toolConfirmClose').addEventListener('click', closeToolConfirm);
  if ($('toolConfirmCancel')) $('toolConfirmCancel').addEventListener('click', closeToolConfirm);
  if ($('toolConfirmOverlay')) $('toolConfirmOverlay').addEventListener('click', e => { if (e.target === $('toolConfirmOverlay')) closeToolConfirm(); });
  if ($('toolConfirmRun')) $('toolConfirmRun').addEventListener('click', () => {
    const tool = pendingTool;
    closeToolConfirm();
    if (tool) quickScanTool(tool, true);
  });
  if ($('testConnectionBtn')) $('testConnectionBtn').addEventListener('click', testConnection);
}

let pendingDraft = null;
let draftTimer = 0;
let composerFrame = 0;

const temporaryDrafts = new Map();

function discardComposerDraft(id) {
  const key = 'cyberfox_draft_' + id;
  if (pendingDraft?.key === key) {
    clearTimeout(draftTimer);
    pendingDraft = null;
  }
  temporaryDrafts.delete(key);
  try { localStorage.removeItem(key); } catch {}
}

function flushComposerDraft() {
  clearTimeout(draftTimer);
  if (!pendingDraft) return;
  const {key, value} = pendingDraft;
  pendingDraft = null;
  try {
    if (!value || value.length <= 98304) {
      if (value) localStorage.setItem(key, value);
      else localStorage.removeItem(key);
      temporaryDrafts.delete(key);
      return;
    }
  } catch {}
  const firstFailure = !temporaryDrafts.has(key);
  temporaryDrafts.set(key, value);
  try { localStorage.removeItem(key); } catch {}
  if (firstFailure && value) toast(lang === 'zh' ? '草稿仅保存在当前窗口，刷新或退出前请复制。' : 'Draft kept in this window only. Copy before reloading or quitting.', 'inf');
}
function restoreComposerDraft() {
  flushComposerDraft();
  const key = 'cyberfox_draft_' + (conversationId || 'new');
  const input = $("userInput");
  input.value = '';
  try { input.value = temporaryDrafts.get(key) ?? localStorage.getItem(key) ?? ''; } catch {}
  autosizeComposer(false);
  updateComposerStatus();
}
function autosizeComposer(saveDraft = true) {
  const input = $('userInput');
  if (!input) return;
  if (saveDraft) {
    const key = 'cyberfox_draft_' + (conversationId || 'new');
    if (pendingDraft && pendingDraft.key !== key) flushComposerDraft();
    pendingDraft = {key, value: input.value};
    clearTimeout(draftTimer);
    draftTimer = setTimeout(flushComposerDraft, input.value.length > 8000 ? 600 : 180);
  }
  if (composerFrame) return;
  composerFrame = requestAnimationFrame(() => {
    composerFrame = 0;
    if (!input.clientWidth) return;
    const style = getComputedStyle(input);
    const border = input.offsetHeight - input.clientHeight;
    const limit = parseFloat(style.maxHeight) || 220;
    const previous = input.scrollTop;
    input.style.overflowY = 'hidden';
    input.style.setProperty('height', '0px', 'important');
    const needed = input.scrollHeight + border;
    input.style.setProperty('height', Math.min(needed, limit) + 'px', 'important');
    if (needed > limit) {
      input.style.overflowY = 'auto';
      input.scrollTop = input.selectionEnd === input.value.length ? needed : previous;
    }
  });
}

// Reflow restored drafts when a sidebar, split pane or font changes wrapping.
function observeComposerSize() {
  const input = $('userInput');
  if (!input) return;
  let width = -1;
  const observer = new ResizeObserver(([entry]) => {
    if (entry.contentRect.width === width) return;
    width = entry.contentRect.width;
    autosizeComposer(false);
  });
  observer.observe(input);
  // Centered drafts, multi-line input and split views all change the room above the composer.
  const wrap = input.closest('.input-wrap');
  const main = input.closest('.main');
  if (wrap && main) {
    const fitMenus = new ResizeObserver(() => {
      if (!wrap.clientWidth) return;
      const top = main.getBoundingClientRect().top + 8;
      const edge = wrap.getBoundingClientRect().top - 8;
      const bottom = Math.min(innerHeight - 8, Math.max(edge, top + 144));
      wrap.style.setProperty('--menu-room', Math.max(0, bottom - top) + 'px');
      wrap.style.setProperty('--menu-overlap', (bottom - edge) + 'px');
    });
    for (const element of [main, wrap, $('inputArea'), $('chatScroll'), $('terminalDrawer')]) {
      if (element) fitMenus.observe(element);
    }
  }
  window.addEventListener('resize', () => autosizeComposer(false));
  document.fonts.ready.then(() => autosizeComposer(false));
}
if (typeof document !== 'undefined' && typeof ResizeObserver !== 'undefined') {
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', observeComposerSize, {once: true});
  } else {
    observeComposerSize();
  }
}

function estimateComposerTokens(text) {
  let cjk = 0;
  for (let i = 0; i < text.length; i++) {
    if (text.charCodeAt(i) > 0x2e7f) cjk++;
  }
  const other = text.length - cjk;
  return Math.max(1, Math.round(cjk * 0.7 + other * 0.28));
}

function updateComposerStatus(label) {
  const send = $('sendBtn');
  const stoppable = chatRequestActive || !!activeRunId;
  const hasText = !!$('userInput')?.value.trim();
  const mediaItems = typeof globalThis.ccodeGetComposerMediaItems === 'function' ? globalThis.ccodeGetComposerMediaItems() : [];
  const hasMedia = mediaItems.length > 0;
  const hasPayload = hasText || hasMedia;
  const mode = stoppable ? (hasText ? 'queue' : 'stop') : 'send';
  if (send) {
    send.disabled = !hasPayload && !stoppable;
    const modeChanged = send.dataset.mode !== mode;
    send.dataset.mode = mode;
    const sendLabel = mode === 'stop'
      ? (lang === 'zh' ? '停止生成' : 'Stop generating')
      : mode === 'queue'
        ? (lang === 'zh' ? '追加问题' : 'Queue question')
        : (!hasText && hasMedia
          ? (lang === 'zh' ? '直接发送图片 / 视频 (Enter)' : 'Send media directly (Enter)')
          : (lang === 'zh' ? '发送消息' : 'Send message'));
    send.setAttribute('aria-label', sendLabel);
    send.title = sendLabel;
    if (modeChanged || !send.firstElementChild) send.innerHTML = mode === 'stop' ? '<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><rect x="6" y="6" width="12" height="12" rx="2"/></svg>' : '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 19V5m-6 6 6-6 6 6"/></svg>';
  }
  if ($('composerStopBtn')) $('composerStopBtn').hidden=!(stoppable && hasText);
  const showHint = chatRequestActive && hasText;
  const queueOnly = typeof activeAccountTurn !== 'undefined' && activeAccountTurn;
  if ($('composerSteerBtn')) $('composerSteerBtn').hidden = !showHint || queueOnly;
  if ($('composerSteerBar')) $('composerSteerBar').hidden = !showHint;
  if (showHint && $('composerSteerText')) {
    const zh = lang === 'zh';
    const queue = zh ? '回车排队发送' : 'Enter to queue';
    const steer = desktopShortcuts().steer;
    $('composerSteerText').textContent = queueOnly ? queue : queue + ' · ' + steer + (zh ? ' 立即引导' : ' to steer');
  }
  const status = $('composerStatus');
  const input = $('userInput');
  if (!status || !input) return;
  // An idle "Ready"-looking chip read like a second input box; only show it
  // while there is actual state to report (char count, run status).
  if (label) {
    status.textContent = label;
    status.classList.add('is-active');
    status.classList.remove('is-long-warn');
    status.hidden = false;
    return;
  }
  const raw = input.value.trim();
  const len = raw.length;
  status.hidden = !len;
  if (!len) {
    status.textContent = t('composer_empty');
    status.classList.remove('is-active', 'is-long-stats', 'is-long-warn');
    return;
  }
  const lines = raw.split('\n').length;
  const isLongInput = len >= 400 || lines >= 6;
  if (isLongInput) {
    const estTok = estimateComposerTokens(raw);
    const tokLabel = estTok >= 1000 ? (estTok / 1000).toFixed(1) + 'k' : String(estTok);
    status.textContent = lang === 'zh'
      ? `${len.toLocaleString()}字 · ≈${tokLabel}tok`
      : `${len.toLocaleString()}c · ≈${tokLabel}t`;
    status.title = lang === 'zh'
      ? `${len.toLocaleString()} 字 · ${lines} 行 · 约 ${estTok.toLocaleString()} tokens`
      : `${len.toLocaleString()} chars · ${lines} lines · ~${estTok.toLocaleString()} tokens`;
  } else {
    status.textContent = len + ' ' + t('composer_chars');
    status.title = '';
  }
  const isHuge = len >= 12000;
  status.classList.add('is-active');
  status.classList.toggle('is-long-stats', isLongInput);
  status.classList.toggle('is-long-warn', isHuge);
  if (isHuge) {
    status.title = lang === 'zh'
      ? `${len.toLocaleString()} 字 · ${lines} 行 — 输入较长，建议直接拖入或上传文本文件`
      : `${len.toLocaleString()} chars · ${lines} lines — consider uploading as a file attachment`;
  }
}

// ---- Greeting ----
function desktopShortcuts() {
  if (typeof window !== 'undefined' && window.CCodeShortcuts) {
    return window.CCodeShortcuts;
  }
  const classes = document.documentElement?.classList;
  const mac = classes?.contains('mac-client') || (!classes?.contains('win-client') &&
    typeof navigator !== 'undefined' && /Mac/i.test(navigator.platform || navigator.userAgent || ''));
  const mod = mac ? '⌘' : 'Ctrl+';
  return {
    mac,
    mod,
    shift: mac ? '⌘⇧' : 'Ctrl+Shift+',
    alt: mac ? '⌘⌥' : 'Ctrl+Alt+',
    palette: mod + 'K',
    steer: mac ? '⌘↩' : 'Ctrl+Enter',
    globalHotkey: mac ? '⌃⌥C' : 'Ctrl+Alt+C',
    quit: mac ? '⌘Q' : 'Alt+F4',
  };
}

function drawGreeting(threads = readThreads()) {
  const msgs = $('chatMessages');
  if (!msgs) return;
  const zh = lang === 'zh';
  const project = window.ccodeFolderPath?.() || '';
  const sc = desktopShortcuts();

  const ICONS = {
    folder: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><path d="M3 7a2 2 0 0 1 2-2h4.5l2 2H19a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/></svg>',
    office: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/></svg>',
    upload: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>',
    search: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>',
  };

  const actions = [
    {
      kind: 'folder',
      icon: ICONS.folder,
      title: project ? (zh ? '切换项目' : 'Switch project') : (zh ? '打开项目' : 'Open project'),
      desc: project ? project : (zh ? '浏览、编辑和重构本地代码' : 'Browse, edit and refactor local code'),
      onClick: () => $('attachFolderBtn')?.click(),
    },
    {
      kind: 'office',
      icon: ICONS.office,
      title: zh ? '撰写报告' : 'Write report',
      desc: zh ? '创建和编辑文档，在侧栏实时预览' : 'Edit documents with a live preview',
      onClick: () => {
        const tmpl = zh
          ? '帮我生成一份结构化的 Word + PDF 报告，主题是：'
          : 'Create a structured Word + PDF report about: ';
        setComposerValue(tmpl);
        $('userInput')?.focus();
      },
    },
    {
      kind: 'file',
      icon: ICONS.upload,
      title: zh ? '分析文件' : 'Analyze files',
      desc: zh ? '解读文档、表格、截图或日志' : 'Review documents, screenshots or logs',
      onClick: () => $('attachBtn')?.click(),
    },
    {
      kind: 'search',
      icon: ICONS.search,
      title: zh ? '搜索命令' : 'Commands',
      desc: (zh ? '查找对话、切换模型或运行命令' : 'Find chats, switch models or run commands') + ' · ' + sc.palette,
      popup: true,
      onClick: () => openPalette(),
    },
  ];

  const projectName = project.split(/[\\/]/).filter(Boolean).pop() || project;
  const heading = project
    ? (zh ? '继续处理 ' : 'Continue with ') + projectName
    : (zh ? '今天想做什么？' : 'What would you like to do?');
  msgs.innerHTML =
    '<section class="empty-thread project-start home-redesign">' +
      '<div class="empty-inner">' +
        '<svg class="home-mark" width="72" height="64" viewBox="0 0 72 64" aria-hidden="true">' +
          '<defs><linearGradient id="fold" x1="0" x2="1" y1="0" y2="1">' +
            '<stop stop-color="var(--link)"/><stop offset="1" stop-color="var(--action)"/></linearGradient></defs>' +
          '<g fill="none" stroke="url(#fold)" stroke-width="9" stroke-linecap="round">' +
            '<path opacity=".24" d="M56 13a21 21 0 1 0 0 38"/>' +
            '<path opacity=".52" d="M46 13a21 21 0 1 0 0 38"/>' +
            '<path d="M36 13a21 21 0 1 0 0 38"/>' +
          '</g></svg>' +
        '<h1 class="home-title">' + esc(heading) + '</h1>' +
      '</div>' +
    '</section>';
  msgs.querySelector('.project-start').dataset.project = project;

  // Keep the actual composer mounted so drafts, attachments and IME focus survive layout changes.
  const tools = $('homeTools');
  tools.innerHTML =
    '<div class="start-actions"></div>' +
    '<details class="home-examples"><summary>' + (zh ? '任务示例' : 'Task examples') + '</summary>' +
      '<div class="home-prompts" role="group" aria-label="' + (zh ? '快速开始提示' : 'Quick prompts') + '"></div>' +
      '<div class="home-quick-modes" role="group" aria-label="' + (zh ? '快捷工作流' : 'Quick workflows') + '"' + (project ? '' : ' hidden') + '></div>' +
    '</details>';
  const group = tools.querySelector('.start-actions');
  for (const action of actions) {
    const button = document.createElement('button');
    button.type = 'button';
    button.dataset.cardKind = action.kind;
    button.title = action.desc;
    if (action.popup) button.setAttribute('aria-haspopup', 'dialog');
    button.innerHTML = action.icon + '<span>' + esc(action.title) + '</span>';
    button.querySelector('svg').setAttribute('aria-hidden', 'true');
    button.addEventListener('click', action.onClick);
    group.appendChild(button);
  }

  const promptHost = tools.querySelector('.home-prompts');
  if (promptHost) {
    const starters = project
      ? [
          { label: zh ? '梳理当前项目架构' : 'Map codebase architecture', prompt: zh ? '分析当前项目的目录结构、核心模块与技术栈，给出清晰架构概览。' : 'Analyze this project structure, core modules, and architecture.' },
          { label: zh ? '生成项目 Word + PDF 报告' : 'Generate Word + PDF report', prompt: zh ? '基于当前项目真实源码生成一份包含架构、模块与改进建议的 Word 和 PDF 报告。' : 'Generate a Word and PDF architecture report from this codebase.' },
          { label: zh ? '审查最近代码变更' : 'Review recent changes', prompt: zh ? '检查当前项目的 git status 与近期改动，指出潜在 bug 与优化点。' : 'Inspect git status and recent changes, highlighting risks and improvements.' },
          { label: zh ? '排查性能与安全隐患' : 'Audit performance & security', prompt: zh ? '帮我检查当前代码库中最需要优先修复的性能瓶颈或安全风险。' : 'Identify top performance bottlenecks and security risks in this repository.' },
        ]
      : [
          { label: zh ? '生成 Word + PDF 报告' : 'Word + PDF report', prompt: zh ? '帮我制作一份带目录层级与对比表格的专业报告，同时导出 Word (.docx) 和 PDF (.pdf)：' : 'Create a formatted report exported as both Word (.docx) and PDF (.pdf) about: ', fillOnly: true },
          { label: zh ? '制作带公式 Excel 表格' : 'Excel with formulas', prompt: zh ? '帮我创建一个多工作表 Excel (.xlsx) 统计表，包含自动汇总公式和样式表头：' : 'Build a multi-sheet Excel (.xlsx) workbook with summary formulas for: ', fillOnly: true },
          { label: zh ? '本机配置与监听端口' : 'PC specs & ports', prompt: zh ? '帮我查看本机的 CPU、内存、显卡配置以及当前正在监听的本地端口。' : 'Check this machine hardware specs and currently listening local ports.' },
          { label: zh ? 'PDF 合并与水印编辑' : 'Merge or watermark PDF', prompt: zh ? '请帮我处理 PDF 文件（支持合并、拆分、旋转、加水印或文字替换），我接下来提供文件路径：' : 'Help me edit a PDF (merge, split, rotate, watermark, or redact): ', fillOnly: true },
        ];
    for (const item of starters) {
      const chip = document.createElement('button');
      chip.type = 'button';
      chip.className = 'home-prompt-chip';
      chip.textContent = item.label;
      chip.addEventListener('click', () => {
        if (item.fillOnly) {
          setComposerValue(item.prompt);
          $('userInput')?.focus();
        } else {
          submitMessage(item.prompt);
        }
      });
      promptHost.appendChild(chip);
    }
  }

  const recent = threads.filter(th => th.id !== currentThreadKey && th.messages?.length);
  if (recent.length) {
    const row = document.createElement('div');
    row.className = 'home-recents';
    const seen = new Set();
    for (const th of recent) {
      const path = threadProjectPath(th);
      if (seen.has(path) || (seen.size && !path)) continue;
      const resume = document.createElement('button');
      resume.type = 'button';
      resume.className = 'home-recent-chip';
      resume.textContent = seen.size ? path.split(/[\\/]/).filter(Boolean).pop() :
        (zh ? '继续 · ' : 'Resume · ') + th.title;
      resume.title = [path, th.title].filter(Boolean).join(' · ');
      resume.onclick = () => loadThread(th.id);
      row.append(resume);
      seen.add(path);
      if (seen.size === 3) break;
    }
    group.parentNode.append(row);
  }
  const quickRow = tools.querySelector('.home-quick-modes');
  if (quickRow) {
    const quickItems = [
      {
        mode: 'plan',
        dot: 'is-plan',
        label: zh ? '规划方案（只读调研）' : 'Plan mode (read-only)',
        run: () => {
          window.ccodeSetChatMode?.('plan', true);
          const draft = $('userInput').value;
          setComposerValue((draft ? draft + '\n\n' : '') + (zh ? '先只读分析项目结构，再制定分步改造计划：' : 'Explore the codebase read-only and draft a step-by-step plan for: '));
          $('userInput')?.focus();
        },
      },
      {
        mode: 'agent',
        dot: 'is-agent',
        label: zh ? '审查工作区变更' : 'Review workspace diff',
        run: () => {
          window.ccodeSetChatMode?.('agent', true);
          const review = zh ? '检查当前项目 git status 与最近改动，指出潜在风险与优化建议。' : 'Inspect git status and recent changes in this workspace and highlight risks.';
          const draft = $('userInput').value;
          if (draft) setComposerValue(draft + '\n\n' + review);
          else submitMessage(review);
        },
      },
      {
        mode: 'ask',
        dot: 'is-ask',
        label: zh ? '快速问答（零工具直答）' : 'Ask mode (fast Q&A)',
        run: () => {
          window.ccodeSetChatMode?.('ask', true);
          $('userInput')?.focus();
        },
      },
    ];
    for (const q of quickItems) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'hqm-chip';
      btn.dataset.mode = q.mode;
      btn.innerHTML = '<span class="hqm-dot ' + q.dot + '" aria-hidden="true"></span><span>' + esc(q.label) + '</span>';
      btn.addEventListener('click', q.run);
      quickRow.appendChild(btn);
    }
  }
  const rail = $('chatRail');
  if (rail) {
    rail.innerHTML = '';
    rail.classList.add('is-empty');
  }
}

// ---- Greeting Capability Click ----
function capClick(action) {
  switch (action) {
    case 'help': setComposerValue('help'); sendMessage(); break;
    case 'scan': startFullScan(); break;
    case 'settings': openSettings('targetUrl'); break;
    case 'weak': setComposerValue(lang === 'zh' ? '弱口令检测' : 'weak password test'); openSettings(); break;
    case 'burp': setComposerValue(lang === 'zh' ? '分析 Burp 抓包弱口令' : 'analyze Burp weak password replay'); activateRightbarTab('files'); openSettings(); break;
    case 'report': openReportModal(); break;
    case 'chat': $('userInput').focus(); break;
  }
}

// ---- Status ----
function setStatus(s, step) {
  const liveEl = document.querySelector('.agent-status .live');
  const sl = $('statusLabel');
  if (s === 'running') {
    if (liveEl) liveEl.style.display = '';
    sl.textContent = t('scanning'); sl.dataset.i18n = 'scanning';
  } else if (s === 'done') {
    if (liveEl) liveEl.style.display = 'none';
    sl.textContent = t('complete'); sl.dataset.i18n = 'complete';
    setTimeout(() => { sl.textContent = t('ready'); sl.dataset.i18n = 'ready'; if (liveEl) liveEl.style.display = ''; }, 3000);
  } else if (s === 'fail') {
    if (liveEl) liveEl.style.display = 'none';
    sl.textContent = t('failed'); sl.dataset.i18n = 'failed';
    setTimeout(() => { sl.textContent = t('ready'); sl.dataset.i18n = 'ready'; if (liveEl) liveEl.style.display = ''; }, 3000);
  } else {
    if (liveEl) liveEl.style.display = '';
    sl.textContent = t('ready'); sl.dataset.i18n = 'ready';
  }
  $('stepCounter').textContent = step ? 'Step ' + step : '';
}

// ---- Model Badge ----
// Composer chip shows a short label: "huihui_ai/qwen2.5-code:latest" reads as
// "qwen2.5-code" — the vendor prefix and :tag are noise in a 210px chip.
// The full name stays in the title attribute.
function shortModelName(model) {
  if (!model) return '--';
  if (selectedProvider === 'codex') return codexModelLabel(model);
  if (selectedProvider === 'antigravity') return agyLabel(model);
  if (selectedProvider === 'claude' && typeof claudeModelLabel === 'function') return claudeModelLabel(model);
  var s = String(model);
  var slash = s.lastIndexOf('/');
  if (slash >= 0 && slash < s.length - 1) s = s.substring(slash + 1);
  if (s.endsWith(':latest')) s = s.substring(0, s.length - 7);
  if (s.length > 24) s = s.substring(0, 23) + '…';
  return s;
}

function refreshModelFavorites(model) {
  const star = $('favoriteModel');
  const menu = $('favoriteModels');
  if (!star || !menu) return;
  const key = 'ccode.favoriteModels.' + selectedProvider;
  let names = [];
  try {
    const saved = JSON.parse(localStorage.getItem(key));
    if (Array.isArray(saved)) names = saved.filter(v => typeof v === 'string' && v);
  } catch {}
  const active = names.includes(model);
  star.textContent = active ? '★' : '☆';
  star.disabled = !model;
  star.title = active ? (lang === 'zh' ? '取消收藏' : 'Remove favorite') : (lang === 'zh' ? '收藏模型' : 'Favorite model');
  star.setAttribute('aria-label',star.title);
  star.setAttribute('aria-pressed',String(active));
  star.onclick = () => {
    const next = active ? names.filter(v => v !== model) : [model,...names];
    localStorage.setItem(key,JSON.stringify(next));
    refreshModelFavorites(model);
  };
  menu.hidden = !names.length;
  menu.replaceChildren(new Option(lang === 'zh' ? '常用模型' : 'Favorites',''));
  menu.setAttribute('aria-label',menu.options[0].text);
  for (const name of names) {
    if (selectedProvider === 'codex' && !codexAccountData?.models?.some(m => m.name === name)) continue;
    if (selectedProvider === 'antigravity' && !agyData?.models?.some(m => m.name === name)) continue;
    if (selectedProvider === 'claude' && !claudeAccountData?.models?.some(m => m.name === name)) continue;
    const option = new Option(
      selectedProvider === 'codex' ? codexModelLabel(name)
        : selectedProvider === 'antigravity' ? agyLabel(name)
        : selectedProvider === 'claude' && typeof claudeModelLabel === 'function' ? claudeModelLabel(name)
        : name,
      name
    );
    option.disabled = ['ollama','codex','antigravity','claude'].includes(selectedProvider) && !Array.from($('modelSelect').options).some(o => o.value === name);
    menu.add(option);
  }
  menu.hidden = menu.options.length < 2;
  menu.onchange = () => {
    if (!menu.value) return;
    const local = ['ollama','codex','antigravity','claude'].includes(selectedProvider);
    const input = $(local ? 'modelSelect' : 'modelCustom');
    input.value = menu.value;
    input.dispatchEvent(new Event(local ? 'change' : 'input',{bubbles:true}));
    if (!local) window.ccodeNotifyModelSwitch?.({ kind: 'model', provider: selectedProvider, model: menu.value });
  };
}

function updateModelBadge() {
  window.ccodeRestoreUsage?.(true);
  window.ccodeSyncSettingsModel?.();
  window.CcodeLongform?.refresh?.();
  refreshModelFavorites(getModel());
  var model = getModel();
  var badge = $('modelBadge');
  if (badge) { badge.textContent = model ? shortModelName(model) : '--'; badge.title = model || ''; }
  var chip = $('composerModel');
  if (chip) {
    var label = model ? shortModelName(model) : selectedProvider === 'codex'
      ? (codexAccountData?.loggedIn === false ? codexText('登录 ChatGPT','Sign in to ChatGPT') : 'Codex')
      : selectedProvider === 'claude'
        ? (typeof claudeAccountData !== 'undefined' && claudeAccountData?.loggedIn === false ? codexText('登录 Claude','Sign in to Claude') : 'Claude')
        : (lang === 'zh' ? '选择模型' : 'Select model');
    if (!model && typeof bootstraps !== 'undefined' && bootstraps.has(selectedProvider)) {
      label = $('modelSelect').selectedOptions?.[0]?.textContent || (selectedProvider === 'codex' ? 'Codex' : selectedProvider === 'claude' ? 'Claude' : 'Antigravity') + ' …';
    }
    var tier = selectedProvider === 'antigravity' ? ''
      : selectedProvider === 'codex' ? codexEffortLabel(codexEffort(model))
      : selectedProvider === 'claude' && typeof claudeEffort === 'function' ? claudeEffortLabel(claudeEffort(model))
      : window.ccodeModelTier || (deepThink ? 'High' : 'Medium');
    chip.innerHTML = '<span class="cm-name">' + esc(label) + '</span>' +
      (model && tier ? ' <span class="cm-tier">' + esc(tier) + '</span>' : '') +
      ' <span class="cm-caret">⌄</span>';
    chip.title = model ? (selectedProvider + ' · ' + model + (tier ? ' (' + tier + ')' : '')) : '';
  }
  updateComposerStatus();
  updateConnectionStatus();
  updatePanelSummary();
}

// ─── Target quick-set popover (anchored to the composer target chip) ───────
// Full settings are three panels deep for what is usually a one-field edit;
// Codex/WorkBuddy keep frequent micro-edits one click away.
const TP_RECENTS_KEY = 'ccode.target_recents';
let targetPopOpen = false;

function readRecentTargets() {
  try { return JSON.parse(localStorage.getItem(TP_RECENTS_KEY) || '[]'); } catch (e) { return []; }
}

function rememberRecentTarget(target) {
  const t = String(target || '').trim();
  if (!t) return;
  let list = readRecentTargets().filter(x => x !== t);
  list.unshift(t);
  if (list.length > 5) list.length = 5;
  try { localStorage.setItem(TP_RECENTS_KEY, JSON.stringify(list)); } catch (e) {}
}

function hideTargetPop() {
  const pop = $('targetPop');
  if (pop) pop.hidden = true;
  targetPopOpen = false;
}

function renderTargetPop() {
  const pop = $('targetPop');
  if (!pop) return;
  const input = $('tpInput');
  if (input) {
    input.value = ($('targetUrl')?.value || '').trim();
    setTimeout(() => { input.focus(); input.select(); }, 0);
  }
  const recentEl = $('tpRecent');
  if (recentEl) {
    const list = readRecentTargets();
    if (!list.length) {
      recentEl.innerHTML = '<div class="tp-recent-empty">' + esc(t('tp_no_recent')) + '</div>';
    } else {
      recentEl.innerHTML = '<div class="tp-recent-kicker">' + esc(t('tp_recent')) + '</div>' +
        list.map(x => '<button class="tp-item" type="button" data-tp-target="' + esc(x) + '" title="' + esc(x) + '">' +
          '<span class="tp-dot"></span>' + esc(x) + '</button>').join('');
    }
  }
}

function saveTargetFromPop() {
  const input = $('tpInput');
  const raw = input ? input.value.trim() : '';
  if (!raw) { if (input) input.focus(); return; }
  const normalized = normalizeTargetInput(raw);
  const field = $('targetUrl');
  if (field) field.value = normalized;
  saveSettings();
  rememberRecentTarget(normalized);
  updateTargetBadge();
  hideTargetPop();
  $('userInput')?.focus();
  toast(t('tp_saved') + ': ' + normalized, 'ok');
}

function toggleTargetPop(forceOpen) {
  const pop = $('targetPop');
  if (!pop) return;
  const shouldOpen = forceOpen === true ? true : pop.hidden;
  if (!shouldOpen) { hideTargetPop(); return; }
  hideSlashMenu();
  renderTargetPop();
  pop.hidden = false;
  targetPopOpen = true;
}

function setupTargetPop() {
  const pop = $('targetPop');
  if (!pop) return;
  $('tpSave')?.addEventListener('click', saveTargetFromPop);
  $('tpInput')?.addEventListener('keydown', e => {
    if (e.key === 'Enter') { e.preventDefault(); saveTargetFromPop(); }
    if (e.key === 'Escape') { e.stopPropagation(); hideTargetPop(); $('userInput')?.focus(); }
  });
  $('tpMore')?.addEventListener('click', () => { hideTargetPop(); openSettings('targetUrl'); });
  $('tpRecent')?.addEventListener('click', e => {
    const item = e.target.closest('[data-tp-target]');
    if (!item) return;
    const input = $('tpInput');
    if (input) input.value = item.dataset.tpTarget;
    saveTargetFromPop();
  });
  // Dismiss on outside click (popovers and menus live inside .app).
  document.addEventListener('mousedown', e => {
    if (!targetPopOpen) return;
    if (e.target.closest('#targetPop') || e.target.closest('#composerTarget')) return;
    hideTargetPop();
  });
}

function updateTargetBadge() {
  const badge = $('targetBadge');
  const target = (($('targetUrl') && $('targetUrl').value) || '').trim();
  if (badge) {
    badge.textContent = target || t('no_target');
    badge.classList.toggle('is-empty', !target);
    badge.title = target || t('no_target');
  }
  // Keep the always-visible composer target chip in sync too.
  const ctLabel = $('composerTargetLabel');
  if (ctLabel) ctLabel.textContent = target || t('no_target');
  const ctBtn = $('composerTarget');
  if (ctBtn) ctBtn.classList.toggle('is-empty', !target);
  updatePanelSummary();
}

// Show the macOS account injected by the native client in the sidebar footer.
function updateUserBadge() {
  const u = window.__cfUser;
  if (!u) return;
  const name = u.full || u.user || '本地用户';
  const host = u.host || '';
  const foot = $('workspaceSettings');
  if (foot) {
    const label = foot.querySelector('[data-workspace-label="localWorkspace"]');
    if (label) label.textContent = name;
    foot.title = host ? `${name} · ${host}` : name;
  }
}

function normalizeTargetInput(value) {
  let raw = String(value || '').trim();
  if (!raw) return '';
  raw = raw.replace(/\s+/g, ' ');
  let match = raw.match(/^(https?)\s+([a-z0-9._:-]+)\s+(\d{1,5})(\/.*)?$/i);
  if (match) return match[1].toLowerCase() + '://' + match[2].replace(/:+$/, '') + ':' + match[3] + (match[4] || '');
  match = raw.match(/^([a-z0-9._-]+)\s+(\d{1,5})(\/.*)?$/i);
  if (match) return 'http://' + match[1] + ':' + match[2] + (match[3] || '');
  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(raw)) return 'http://' + raw;
  return raw;
}

function normalizeTargetField() {
  const input = $('targetUrl');
  if (!input) return '';
  const before = input.value.trim();
  const after = normalizeTargetInput(before);
  if (after && after !== before) {
    input.value = after;
    saveSettings();
    toast(t('target_fixed') + ': ' + after, 'inf');
  }
  updateTargetBadge();
  return after;
}

function extractTargetFromMessage(message) {
  const text = String(message || '');
  let match = text.match(/\bhttps?:\/\/[^\s，。；,;]+/i);
  if (match) return normalizeTargetInput(match[0]);
  match = text.match(/\b(https?)\s+([a-z0-9._-]+)\s+(\d{1,5})(\/[^\s，。；,;]*)?/i);
  if (match) return normalizeTargetInput(match[0]);
  match = text.match(/\b([a-z0-9._-]+\.[a-z0-9._-]+|(?:\d{1,3}\.){3}\d{1,3})\s+(\d{1,5})(\/[^\s，。；,;]*)?/i);
  if (match) return normalizeTargetInput(match[0]);
  return '';
}

function maybeApplyTargetFromMessage(message) {
  const found = extractTargetFromMessage(message);
  if (!found) return '';
  const input = $('targetUrl');
  if (input && input.value.trim() !== found) {
    input.value = found;
    saveSettings();
    toast(t('target_fixed') + ': ' + found, 'inf');
  }
  return found;
}

async function readResponseJson(response) {
  const text = await response.text();
  if (!text) return {};
  try {
    return JSON.parse(text);
  } catch(e) {
    return { detail: text };
  }
}

function updateRunBadge(text) {
  const badge = $('runBadge');
  if (!badge) return;
  badge.textContent = text || '';
  badge.style.display = text ? 'inline-flex' : 'none';
}

function updateConnectionStatus(state, message) {
  const card = $('connectionCard');
  const text = $('connectionStatus');
  if (!card || !text) return;
  card.classList.remove('ok', 'warn', 'err');
  const model = getModel();
  let nextState = state || 'ok';
  let nextMessage = message || t('model_ready');
  if (selectedProvider === 'codex' && codexAccountData?.blocked) {
    nextState = 'warn';
    nextMessage = codexLimitNotice();
  } else if (selectedProvider === 'claude' && typeof claudeAccountData !== 'undefined' && claudeAccountData?.blocked) {
    nextState = 'warn';
    nextMessage = typeof claudeLimitNotice === 'function' ? claudeLimitNotice() : t('model_missing');
  } else if (!model) {
    nextState = 'warn';
    nextMessage = selectedProvider === 'codex' ? $('codexStatus').textContent
      : selectedProvider === 'antigravity' ? $('agyStatus').textContent
      : selectedProvider === 'claude' ? ($('claudeStatus')?.textContent || t('model_missing'))
      : t('model_missing');
  } else if (['deepseek', 'gemini', 'openai'].includes(selectedProvider) && !hasProviderKey(selectedProvider)) {
    nextState = 'warn';
    nextMessage = t('key_missing');
  }
  card.classList.add(nextState);
  text.textContent = nextMessage;
  if ($('testConnectionBtn')) $('testConnectionBtn').textContent = t('test_connection');
}

async function testConnection() {
  if (['codex','antigravity','claude'].includes(selectedProvider)) return loadModels();
  const button = $('testConnectionBtn');
  if (button.disabled) return;
  button.disabled = true;
  updateConnectionStatus('warn', lang === 'zh' ? '正在测试连接...' : 'Testing connection...');
  const provider = selectedProvider;
  const base = getBaseUrl();
  const started = performance.now();
  const model = getModel();
  const key = $('apiKey').value;
  const unchanged = () => provider === selectedProvider && base === getBaseUrl() &&
    model === getModel() && key === $('apiKey').value;
  try {
    await apiJson('/api/models/test', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({message: 'connection test', provider, model: getModel() || '',
        ollama_url: base, api_key: $('apiKey').value})
    });
    if (unchanged()) {
      const elapsed = Math.round(performance.now() - started);
      const typedKey = $('apiKey').value.trim();
      if (typedKey && provider !== 'ollama') await persistApiKey(provider, typedKey);
      else if (provider !== 'ollama' && typeof window.ccodeRefreshCloudModels === 'function') {
        window.ccodeRefreshCloudModels(provider, true);
      }
      if (unchanged()) updateConnectionStatus('ok', (lang === 'zh' ? '接口连接成功' : 'API connected') + ' · ' + elapsed + ' ms');
    }
  } catch (e) {
    if (unchanged()) updateConnectionStatus('err', e.message);
  } finally {
    button.disabled = false;
    window.ccodeRefreshRuntimeCapabilities?.();
  }
}

// ---- R03 CapabilityRegistry & R11 ModelHealth UI + R07 Session Switch Sync ----
let _capFetchSeq = 0;
window.ccodeSyncSessionSwitch = function (opts = {}) {
  window.CcodeLongform?.resetSharing?.();
  const cid = typeof conversationId === 'string' ? conversationId : '';
  const prov = opts.provider || selectedProvider || 'ollama';
  const model = opts.model !== undefined ? String(opts.model || '') : String(getModel?.() || '');
  const slot = opts.account_slot || (typeof accountSlot === 'function' ? accountSlot(prov) : '1');
  if (cid) {
    fetch('/api/runtime/sessions/' + encodeURIComponent(cid) + '/switch', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...(typeof profileHeaders === 'function' ? profileHeaders(prov) : {}) },
      body: JSON.stringify({ provider: prov, account_slot: String(slot || '1'), model, mode: typeof chatMode === 'string' ? chatMode : 'agent' }),
    }).catch(() => {});
  }
  window.ccodeRefreshRuntimeCapabilities?.();
};

window.ccodeRefreshRuntimeCapabilities = async function () {
  const card = $('modelCapabilityCard');
  const grid = $('modelCapabilityGrid');
  const badge = $('modelHealthBadge');
  const notes = $('modelCapabilityNotes');
  if (!card || !grid || !badge) return;
  const seq = ++_capFetchSeq;
  const prov = selectedProvider || 'ollama';
  const model = String(getModel?.() || '').trim();
  const mode = typeof chatMode === 'string' ? chatMode : 'agent';
  const cid = typeof conversationId === 'string' ? conversationId : '';
  const zh = typeof lang === 'undefined' || lang === 'zh';
  const titleEl = $('modelCapabilityTitle');
  if (titleEl) titleEl.textContent = zh ? '当前模型真实能力' : 'Verified Model Capabilities';
  const qs = new URLSearchParams({ provider: prov, model, mode });
  if (prov === 'custom' || prov === 'ollama') {
    const url = $(prov === 'custom' ? 'customBaseUrl' : 'ollamaUrl')?.value?.trim();
    if (url) qs.set('base_url', url.split(/[?#]/)[0].replace(/\/\/[^/]*@/, '//'));
  }
  if (cid) qs.set('conversation_id', cid);
  try {
    const res = await fetch('/api/runtime/capabilities?' + qs.toString(), {
      headers: typeof profileHeaders === 'function' ? profileHeaders(prov) : {},
    });
    if (!res.ok || seq !== _capFetchSeq) return;
    const data = await res.json();
    if (seq !== _capFetchSeq) return;
    const h = data.health || {};
    const statusMap = {
      healthy: { cls: 'is-healthy', zh: '健康', en: 'Healthy' },
      degraded: { cls: 'is-warn', zh: '降级', en: 'Degraded' },
      offline: { cls: 'is-err', zh: '离线', en: 'Offline' },
      unauthenticated: { cls: 'is-warn', zh: '未登录', en: 'Unauthenticated' },
      unknown: { cls: '', zh: '待检测', en: 'Unchecked' },
    };
    const meta = statusMap[h.status] || statusMap.unknown;
    let healthLabel = zh ? meta.zh : meta.en;
    if (h.last_success_at) {
      const dt = new Date(h.last_success_at);
      if (!Number.isNaN(dt.getTime())) {
        const hhmm = dt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
        healthLabel += (zh ? ' · 最近成功 ' : ' · Last OK ') + hhmm;
      }
    } else if (typeof h.last_latency_ms === 'number') {
      healthLabel += ' · ' + h.last_latency_ms + ' ms';
    }
    badge.className = 'cap-health-badge' + (meta.cls ? ' ' + meta.cls : '');
    badge.textContent = healthLabel;

    const caps = data.capabilities || {};
    const labels = [
      ['streaming_chat', zh ? '流式聊天' : 'Streaming'],
      ['reasoning_summary', zh ? '推理摘要' : 'Reasoning'],
      ['file_read', zh ? '文件读取' : 'File Read'],
      ['office_analysis', zh ? '办公文档' : 'Office Docs'],
      ['image_understanding', zh ? '图片理解' : 'Vision'],
      ...(caps.video_understanding ? [['video_understanding', zh ? '视频理解' : 'Video']] : []),
      ['desktop_control', zh ? '桌面操控' : 'Computer Use'],
      ['multi_agent', zh ? '多 Agent' : 'Multi-Agent'],
      ['sandbox_isolation', zh ? '沙箱边界' : 'Sandbox'],
    ];
    const reasonGroups = new Map();
    grid.replaceChildren();
    for (const [key, label] of labels) {
      const item = caps[key] || { available: false, reason: zh ? '未启用' : 'Unavailable' };
      const pill = document.createElement('div');
      pill.className = 'cap-pill ' + (item.available ? 'is-ok' : 'is-off');
      pill.title = item.reason || '';
      pill.dataset.cap = key;
      pill.dataset.available = String(!!item.available);
      pill.innerHTML = '<span class="cap-mark" aria-hidden="true">' + (item.available ? '✓' : '—') + '</span><span class="cap-label">' + esc(label) + '</span>';
      grid.appendChild(pill);
      if (!item.available && item.reason) {
        const list = reasonGroups.get(item.reason) || [];
        list.push(label);
        reasonGroups.set(item.reason, list);
      }
    }
    if (notes) {
      const groupedLines = [...reasonGroups.entries()].map(
        ([reason, names]) => names.join(zh ? ' / ' : ' / ') + (zh ? '：' : ': ') + reason
      );
      if (groupedLines.length) {
        notes.replaceChildren();
        for (const line of groupedLines.slice(0, 4)) {
          const span = document.createElement('span');
          span.textContent = line;
          notes.appendChild(span);
        }
        notes.hidden = false;
      } else {
        notes.hidden = true;
      }
    }
  } catch {}
};

// ---- Models ----
let ollamaCatalogRequest;
let modelLoadVersion = 0;
async function loadModels() {
  const version = ++modelLoadVersion;
  ollamaCatalogRequest?.abort();
  ollamaCatalogRequest = null;
  const prov = selectedProvider;
  window.syncProfilePicker?.(prov);
  window.ccodeRestoreUsage?.();
  $('modelSelect').disabled = false;
  if (['antigravity','codex','claude'].includes(prov)) {
    const loader = prov === 'codex' ? loadCodexAccount : prov === 'claude' ? loadClaudeAccount : loadAgyAccount;
    const pending = loader(() => version === modelLoadVersion && selectedProvider === prov);
    updateModelBadge();
    Promise.resolve(pending).finally(() => window.ccodeRefreshRuntimeCapabilities?.());
    return pending;
  }
  if (prov !== 'ollama') {
    $('modelCustom').placeholder = (prov === 'deepseek') ? 'deepseek-chat' : 'model-name';
    selectedModel = $('modelCustom').value;
    updateModelBadge();
    window.ccodeRefreshRuntimeCapabilities?.();
    if (typeof window.ccodeRefreshCloudModels === 'function') {
      window.ccodeRefreshCloudModels(prov, false);
    }
    return;
  }

  const preferred = selectedModel || providerModels.ollama || '';
  selectedModel = '';
  $('modelSelect').disabled = true;
  $('modelSelect').innerHTML = '<option value="">…</option>';
  window.ccodeOllamaStatus?.('loading');
  updateModelBadge();
  try {
    const url = '/api/models?provider=ollama&ollama_url=' + encodeURIComponent($('ollamaUrl').value || 'http://127.0.0.1:11434');
    ollamaCatalogRequest = new AbortController();
    const r = await fetch(url, {signal:ollamaCatalogRequest.signal});
    if (!r.ok) throw new Error();
    const d = await r.json();
    if (version !== modelLoadVersion || prov !== selectedProvider) return;
    if (d.live === false) throw Error('offline');
    $('modelSelect').innerHTML = '';
    const visionMap = {};
    (d.models || []).forEach(m => {
      const o = document.createElement('option');
      o.value = m.name;
      if (typeof m.vision === 'boolean') visionMap[m.name] = m.vision;
      const visTag = m.vision ? ' 👁' : '';
      o.textContent = (m.running ? m.name + ' (running)' : m.name) + visTag;
      $('modelSelect').appendChild(o);
    });
    window.ccodeSetOllamaVisionMap?.(visionMap);
    window.ccodeRenderComposerMediaTray?.();
    if (d.models && d.models.length > 0) {
      selectedModel = d.models.some(m => m.name === preferred) ? preferred : d.models[0].name;
      $('modelSelect').value = selectedModel;
      $('modelSelect').disabled = false;
    } else {
      const empty = document.createElement('option');
      empty.value = '';
      empty.textContent = lang === 'zh' ? '未发现模型' : 'No models found';
      $('modelSelect').appendChild(empty);
      selectedModel = '';
    }
    if (pendingSuggestedModel && d.models && d.models.some(m => m.name === pendingSuggestedModel)) {
      selectedModel = pendingSuggestedModel;
      $('modelSelect').value = pendingSuggestedModel;
      pendingSuggestedModel = null;
    }
    window.ccodeOllamaStatus?.('ready', d.models?.length || 0);
    updateModelBadge();
  } catch {
    if (version !== modelLoadVersion || prov !== selectedProvider) return;
    $('modelSelect').innerHTML = '<option value="">' + (lang === 'zh' ? '无法连接本地模型服务' : 'Local model service unavailable') + '</option>';
    selectedModel = '';
    window.ccodeOllamaStatus?.('failed');
    updateModelBadge();
  } finally {
    if (version === modelLoadVersion) ollamaCatalogRequest = null;
    window.ccodeRefreshRuntimeCapabilities?.();
  }
}

// ---- Playbooks ----
// ---- Skills (scan playbooks) ----
// Fetched from /api/skills: built-in + user-defined, grouped by category in
// the picker, with a live description line under the select.
let SKILL_META = {};
let SKILLS_LIST = null;

function renderSkillPicker() {
  const sel = $('playbookSelect');
  if (!sel || !SKILLS_LIST) return;
  const selected = sel.dataset.savedValue ?? sel.value;
  delete sel.dataset.savedValue;
  SKILL_META = {};
  // Preserve selection when reloading options or changing language.
  sel.querySelectorAll('optgroup').forEach(g => g.remove());
  const skills = SKILLS_LIST;
  skills.forEach(p => { SKILL_META[p.id] = p; });
  const activeSkills = skills.filter(p => p.enabled !== false);
  const CAT_LABEL = { recon: t('stage_recon'), audit: t('stage_audit'), attack: t('stage_attack'), external: t('stage_external'), ctf: 'CTF', '': t('all_tools') };
  const groups = {};
  activeSkills.forEach(p => {
    const cat = p.category || '';
    (groups[cat] = groups[cat] || []).push(p);
  });
  Object.keys(groups).forEach(cat => {
    const g = document.createElement('optgroup');
    g.label = CAT_LABEL[cat] || cat;
    groups[cat].forEach(p => {
      const o = document.createElement('option');
      o.value = p.id;
      o.textContent = p.icon + ' ' + p.name + ' · ' + p.step_count + (lang === 'zh' ? ' 步' : ' steps');
      if (p.source === 'user') o.textContent += ' ★';
      g.appendChild(o);
    });
    sel.appendChild(g);
  });
  sel.value = activeSkills.some(p => p.id === selected) ? selected : '';
  updateSkillDesc();
  document.dispatchEvent(new CustomEvent('cyberfox:skills', {detail: skills}));
}

async function loadPlaybooks() {
  try {
    const r = await fetch('/api/skills');
    if (!r.ok) return;
    const d = await r.json();
    SKILLS_LIST = d.skills || [];
    const sel = $('playbookSelect');
    if (sel && !sel.dataset.skillBound) {
      sel.dataset.skillBound = '1';
      sel.addEventListener('change', updateSkillDesc);
    }
    renderSkillPicker();
  } catch {}
}

function updateSkillDesc() {
  const sel = $('playbookSelect');
  const el = $('skillDesc');
  if (!el || !sel) return;
  document.dispatchEvent(new Event('cyberfox:selection'));
  const meta = SKILL_META[sel.value];
  if (!meta) {
    el.textContent = lang === 'zh' ? '由 AI 自行决定工具调用顺序与节奏。' : 'The AI picks tool order and pacing on its own.';
    return;
  }
  const bits = [meta.description || ''];
  if (meta.estimated_minutes) bits.push((lang === 'zh' ? '约 ' : '~') + meta.estimated_minutes + (lang === 'zh' ? ' 分钟' : ' min'));
  if (meta.source === 'user') bits.push(lang === 'zh' ? '自定义技能' : 'custom skill');
  el.textContent = bits.filter(Boolean).join('  ·  ');
  el.title = meta.prompt || '';
}

// ---- MCP servers (settings panel) ----
async function loadMcpServers() {
  try {
    const r = await fetch('/api/mcp/servers');
    if (!r.ok) return;
    const d = await r.json();
    renderMcpServers(d.servers || []);
    document.dispatchEvent(new CustomEvent("cyberfox:plugins", {detail: d.servers || []}));
  } catch (e) {}
}

function renderMcpServers(servers) {
  const el = $('mcpList');
  if (!el) return;
  if (!servers.length) {
    el.innerHTML = '<div class="mcp-empty">' + t('mcp_empty') + '</div>';
    return;
  }
  el.innerHTML = servers.map(s => {
    const isBuiltin = Boolean(s.builtin || String(s.url || '').startsWith('builtin://'));
    const state = !s.enabled ? 'off' : s.circuit_open ? 'err' : s.connected ? 'ok' : (s.error ? 'err' : 'off');
    const ver = s.version ? ' v' + s.version : '';
    const label = !s.enabled
      ? (lang === 'zh' ? '已停用' : 'Disabled')
      : s.circuit_open
        ? (lang === 'zh' ? '熔断保护中' : 'Circuit open')
        : s.connected
          ? t('mcp_connected') + ' · ' + s.tool_count + ' ' + t('mcp_tools')
          : (s.error || t('mcp_failed'));
    const detail = isBuiltin
      ? (s.name === 'office-suite' ? (lang === 'zh' ? '内置办公全家桶 MCP · Word / Excel / PPT / PDF' : 'Built-in Office Suite MCP') : String(s.url || ''))
      : (s.transport === 'http' ? s.url : [s.command].concat(s.args || []).join(' '));
    const rightCtrl = isBuiltin
      ? '<span class="extension-tag">' + (lang === 'zh' ? '内置' : 'Built-in') + '</span>'
      : '<button class="mcp-del" type="button" data-mcp-del="' + esc(s.name) + '" title="' + esc(t('delete')) + '" aria-label="' + esc(t('delete')) + '">&times;</button>';
    return '<div class="mcp-row is-' + state + '" data-mcp="' + esc(s.name) + '">' +
      '<span class="mcp-dot"></span>' +
      '<span class="mcp-body"><span class="mcp-name">' + esc(s.name) + '<small class="mcp-ver">' + esc(ver) + '</small></span>' +
      '<span class="mcp-meta" title="' + esc(detail) + '">' + esc(detail) + '</span>' +
      '<span class="mcp-state">' + esc(label) + '</span></span>' +
      rightCtrl +
    '</div>';
  }).join('');
  el.querySelectorAll('[data-mcp-del]').forEach(btn => {
    btn.addEventListener('click', () => removeMcpServer(btn.dataset.mcpDel));
  });
}

async function removeMcpServer(name) {
  window.CCodeWorkspace?.removePlugin(name);
}

// ---- MCP tools (right-panel Tools list) ----
let MCP_TOOLS = [];

async function loadMcpTools() {
  try {
    const r = await fetch('/api/mcp/tools');
    if (!r.ok) { MCP_TOOLS = []; return; }
    const d = await r.json();
    MCP_TOOLS = d.tools || [];
  } catch (e) { MCP_TOOLS = []; }
}

function mcpShortName(prefixed) {
  return String(prefixed).replace(/^mcp__[^_]+__/, '');
}

function mcpServerOf(prefixed) {
  return String(prefixed).replace(/^mcp__/, '').replace(/__.*$/, '');
}


// ---- Full-output viewer modal (opened from step cards) ----
let outViewerEl = null;
let outViewerEsc = null;
function openOutputViewer(title, text) {
  closeOutputViewer();
  const ov = document.createElement('div');
  ov.className = 'out-viewer';
  ov.innerHTML =
    '<div class="ov-panel" role="dialog" aria-label="' + esc(title || 'output') + '">' +
      '<div class="ov-head"><span class="ov-title">' + esc(title || '') + '</span><span class="ov-spacer"></span>' +
        '<button class="ov-copy" type="button">' + esc(t('out_copy')) + '</button>' +
        '<button class="ov-close" type="button" aria-label="close">✕</button></div>' +
      '<pre class="ov-body">' + esc(text || '') + '</pre>' +
    '</div>';
  ov.addEventListener('click', e => {
    if (e.target === ov) { closeOutputViewer(); return; }
    if (e.target.closest('.ov-close')) { closeOutputViewer(); return; }
    if (e.target.closest('.ov-copy')) {
      copyText(text || '').then(() => toast(t('copied'), 'ok'));
    }
  });
  outViewerEsc = e => { if (e.key === 'Escape') closeOutputViewer(); };
  document.addEventListener('keydown', outViewerEsc);
  document.body.appendChild(ov);
  outViewerEl = ov;
}
function closeOutputViewer() {
  if (outViewerEsc) { document.removeEventListener('keydown', outViewerEsc); outViewerEsc = null; }
  if (outViewerEl) { outViewerEl.remove(); outViewerEl = null; }
}

// Jump to the matching full output in the right panel (Outputs section) and
// flash it — DeepSeek keeps evidence on the right, so does this.
function flashRunItem(evid) {
  if (!evid) return;
  activateRightbarTab('runs');
  openRightbar();
  const item = document.querySelector('#runLog .log-item[data-evid="' + evid + '"]');
  if (item) {
    item.scrollIntoView({ block: 'center', behavior: 'smooth' });
    item.classList.remove('flash');
    void item.offsetWidth;              // restart the animation
    item.classList.add('flash');
    setTimeout(() => item.classList.remove('flash'), 1800);
  }
}

function showHelp() {
  if (lang === 'zh') {
    addChat('agent', '**ccode 命令**\n\n**对话:**\n- *help* — 显示此信息\n- *扫描目标* 或 */scan* — 启动完整扫描\n- *分析文件* — 分析上传的文件\n- *提取字符串* — 从文件中提取可读字符串\n\n**工具**（在工具抽屉中）:\n- **发现:** 指纹识别、WAF 检测、目录爆破、JS 爬取、参数发现、子域名、端口扫描\n- **审计:** 响应头、Cookie、CORS、CSRF、密钥扫描\n- **注入:** SQLi、XSS、SSTI、XXE、SSRF、NoSQL、CMDi、LFI、RCE\n- **外部:** sqlmap、nuclei、ffuf');
  } else {
    addChat('agent', '**ccode Commands**\n\n**Chat:**\n- *help* — Show this\n- *scan target* or */scan* — Full scan of the configured target\n- *analyze file* — Analyze uploaded file\n- *extract strings* — Extract strings from file\n\n**Tools** (in drawer):\n- **Discovery:** fingerprint, WAF detect, dir bruteforce, JS crawl, params, subdomains, port scan\n- **Audit:** headers, cookies, CORS, CSRF, secrets\n- **Injection:** SQLi, XSS, SSTI, XXE, SSRF, NoSQL, CMDi, LFI, RCE\n- **External:** sqlmap, nuclei, ffuf');
  }
}

// ---- Tool Quick Scan ----
function toolById(id) {
  return TOOLS.find(tool => tool.id === id) || null;
}

function confirmToolRun(toolId) {
  const target = normalizeTargetField();
  if (!target) { openSettings('targetUrl'); toast(t('enter_target_tool'), 'err'); return; }
  const tool = toolById(toolId);
  pendingTool = toolId;
  if ($('toolConfirmTitle')) $('toolConfirmTitle').textContent = toolId.indexOf('mcp__') === 0 ? mcpShortName(toolId) : t(toolId);
  if ($('toolConfirmSub')) $('toolConfirmSub').textContent = tool ? (tool.desc[lang] || tool.desc.en || '') : toolId;
  if ($('toolConfirmTarget')) $('toolConfirmTarget').textContent = target;
  if ($('toolConfirmImpact')) $('toolConfirmImpact').textContent = tool ? t('impact_' + tool.impact) : '--';
  if ($('toolConfirmProxy')) $('toolConfirmProxy').textContent = $('proxyUrl').value.trim() || (lang === 'zh' ? '未使用' : 'off');
  const high = tool && tool.impact === 'high';
  if ($('toolConfirmWarn')) {
    $('toolConfirmWarn').style.display = high ? 'block' : 'none';
    $('toolConfirmWarn').textContent = high ? t('confirm_high') : '';
  }
  if ($('toolConfirmOverlay')) $('toolConfirmOverlay').style.display = 'flex';
}

function closeToolConfirm() {
  pendingTool = null;
  if ($('toolConfirmOverlay')) $('toolConfirmOverlay').style.display = 'none';
}

async function quickScanTool(tool, confirmed) {
  if (activeRunId || scanStarting || chatRequestActive || quickToolBusy) return;
  if (!confirmed) { confirmToolRun(tool); return; }
  const target = normalizeTargetField();
  if (!target) { toast(t('enter_target_tool'), 'err'); return; }
  closeDrawer();
  quickToolBusy = true;
  ensureConversationId();
  setToolBusy(tool, true);
  updateComposerStatus((lang === 'zh' ? '正在运行 ' : 'Running ') + t(tool));
  activateRightbarTab('runs');
  appendRunLog(t(tool), lang === 'zh' ? '任务已加入运行队列' : 'Queued for execution', 'action', true);
  addChat('system', (lang === 'zh' ? '正在运行 ' : 'Running ') + t(tool) + ' · ' + target);
  try {
    const model = getModel();
    const r = await fetch('/api/scan', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: ensureConversationId(), target, tool, model: model || 'gemma3:1b', provider: selectedProvider, ollama_url: getBaseUrl(), api_key: $('apiKey').value, file_id: selectedFileId, plugin_names: window.CCodeWorkspace?.selectedPlugins() ?? null })
    });
    const d = await readResponseJson(r);
    if (!r.ok) throw new Error(d.detail || d.output || ('HTTP ' + r.status));
    appendRunLog(t(tool), d.output || 'No output', d.ok === false ? 'error' : 'result');
    addChat('agent', d.ok === false
      ? ((lang === 'zh' ? '工具执行失败：' : 'Tool failed: ') + (d.output || 'Unknown error'))
      : ((lang === 'zh' ? '工具执行完成：' : 'Tool completed: ') + t(tool)));
    addToolResultCard(tool, d);
    toast(t('complete'), d.ok !== false ? 'ok' : 'err');
    if (d.vulns && d.vulns.length) { vulnCache = d.vulns; renderVulnsInline(d.vulns); }
  } catch(e) {
    appendRunLog(t(tool), e.message || 'Unknown error', 'error');
    addChat('system', (lang==='zh'?'工具运行失败: ':'Tool failed: ') + (e.message || ''));
    toast(t('scan_failed_msg'), 'err');
  } finally {
    quickToolBusy = false;
    setToolBusy(tool, false);
    updateComposerStatus();
  }
}

function addToolResultCard(tool, data) {
  const div = document.createElement('div');
  div.className = 'msg a';
  const ok = data && data.ok !== false;
  const vulnCount = (data && data.vulns && data.vulns.length) || 0;
  div.innerHTML = '<div class="b"><div class="tool-result-card ' + (ok ? 'ok' : 'err') + '">' +
    '<div class="trc-main"><span class="trc-kicker">' + esc(t(tool)) + '</span><strong>' + esc(ok ? (lang === 'zh' ? '工具执行完成' : 'Tool completed') : (lang === 'zh' ? '工具执行失败' : 'Tool failed')) + '</strong>' +
    '<span>' + vulnCount + ' ' + esc(t('vuln_short')) + '</span></div>' +
    '<div class="trc-actions"><button type="button" data-card-action="runs">' + esc(t('view_runs')) + '</button><button type="button" data-card-action="report">' + esc(t('view_report')) + '</button></div>' +
    '</div></div>';
  div.addEventListener('click', e => {
    const btn = e.target.closest('[data-card-action]');
    if (!btn) return;
    if (btn.dataset.cardAction === 'runs') activateRightbarTab('runs');
    if (btn.dataset.cardAction === 'report') openReportModal();
  });
  $('chatMessages').appendChild(div);
  scrollDown();
}

function setToolBusy(tool, busy) {
  document.querySelectorAll('[data-tool="' + tool + '"]').forEach(el => {
    const item = el.closest('.tool-item') || el;
    item.classList.toggle('is-running', busy);
    if (item.tagName === 'BUTTON') item.disabled = busy;
  });
  document.querySelectorAll('[data-tool-shortcut="' + tool + '"]').forEach(el => {
    el.classList.toggle('is-running', busy);
    el.disabled = busy;
  });
}

// ---- Full Scan ----
async function startFullScan() {
  if (activeRunId || scanStarting || chatRequestActive || quickToolBusy) return;
  const model = getModel();
  if (!model && !$('playbookSelect').value) { openSettings(); toast(t('select_model'), 'err'); return; }
  const normalizedTarget = normalizeTargetField();
  if (!normalizedTarget) { addChat('agent', t('enter_target')); return; }
  rememberRecentTarget(normalizedTarget);
  if (selectedProvider === 'deepseek' && !hasProviderKey(selectedProvider)) {
    const name = 'DeepSeek';
    addChat('system', name + (lang === 'zh' ? ' API Key 未填写，请先在模型配置中填写 API Key' : ' API Key is required. Enter it in Model Config.'));
    toast(lang === 'zh' ? '请先填写 API Key' : 'Enter the API Key first', 'err');
    return;
  }
  scanStarting = true;
  ensureConversationId();
  if (!turnStartTs) beginTurn();
  startHarness({target:normalizedTarget});
  setStatus('running');
  updateRunBadge(lang === 'zh' ? '启动扫描' : 'Starting scan');
  stopRunStream();
  setRunControls(true);
  try {
    const r = await fetch('/api/runs', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        session_id: ensureConversationId(),
        target: normalizedTarget, model: model, provider: selectedProvider,
        ollama_url: getBaseUrl(), api_key: $('apiKey').value,
        max_steps: parseInt($('maxSteps').value), playbook_id: $('playbookSelect').value,
        proxy_url: $('proxyUrl').value, rate_limit_ms: 0,
        plugin_names: window.CCodeWorkspace?.selectedPlugins() ?? null
      })
    });
    const d = await readResponseJson(r);
    if (!r.ok || !d.id) throw new Error(d.detail || ('HTTP ' + r.status));
    renderedRunEvents = new Set();
    activeRunId = d.id; $('stepCounter').textContent = 'Run ' + d.id;
    beginRunTimeline(normalizedTarget);
    updateRunBadge('Run ' + d.id.substring(0, 8));
    rememberRun({ id: d.id, status: 'running', target: normalizedTarget, created_at: new Date().toISOString() });
    lastEventId = 0;
    startRunStream(d.id);
  } catch(e) {
    setStatus('fail'); setRunControls(false);
    addChat('system', (lang === 'zh' ? '扫描启动失败：' : 'Scan failed to start: ') + (e.message || t('scan_failed')));
    toast(e.message || t('scan_failed'), 'err');
    updateRunBadge('');
    endTurn(true);
  } finally { scanStarting = false; updateComposerStatus(); }
}

let scanCancelling = false;
async function stopScan() {
  const runId = activeRunId;
  if (!runId || scanCancelling) return;
  scanCancelling = true;
  try {
    const d = await apiJson('/api/runs/' + runId + '/cancel', { method: 'POST' });
    if (activeRunId === runId) {
      stopRunStream();
      finishRun(runId, d.status || 'cancelled', d.message || t('scan_stopped'));
    }
  } catch(e) {
    toast(t('scan_cancel_failed') + e.message, 'err');
    // Keep tracking the run: a failed cancel request is not a stopped scan.
  } finally { scanCancelling = false; updateComposerStatus(); }
}

// ---- Live run streaming (SSE, with polling fallback) ----

const RUN_EVENT_KINDS = ['action', 'result', 'error', 'vulnerabilities', 'report'];

function setRunControls(running) {
  const stopBtn = $('stopBtn');
  const cancelBtn = $('cancelRunBtn');
  running = running || chatRequestActive;
  if (stopBtn) stopBtn.style.display = running ? 'block' : 'none';
  if (cancelBtn) cancelBtn.style.display = running ? 'inline-flex' : 'none';
  const startBtn = $('startScanBtn');
  if (startBtn) startBtn.disabled = !!running;
  updateComposerStatus();
}

let fallbackPollRunId = null;
let fallbackPollDelay = 1500;
let fallbackPollTickFn = null;

function stopRunStream() {
  if (runStream) { try { runStream.close(); } catch(e) {} runStream = null; }
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
  fallbackPollRunId = null;
  fallbackPollTickFn = null;
}

function startRunStream(runId) {
  stopRunStream();
  if (typeof EventSource === 'undefined') { startFallbackPoll(runId); return; }
  let fellBack = false;
  const es = new EventSource('/api/runs/' + runId + '/stream?since=' + lastEventId);
  runStream = es;
  RUN_EVENT_KINDS.forEach(function(kind) {
    es.addEventListener(kind, function(ev) {
      try { handleRunEvent(JSON.parse(ev.data), runId); } catch(e) {}
    });
  });
  es.addEventListener('cursor', function(ev) {
    try { lastEventId = JSON.parse(ev.data).last_id || lastEventId; } catch(e) {}
  });
  es.addEventListener('done', function(ev) {
    if (activeRunId !== runId) return;
    let payload = {};
    try { payload = JSON.parse(ev.data); } catch(e) {}
    stopRunStream();
    finishRun(runId, payload.status || 'completed', payload.message || '', payload.kind || null, payload.suggested_model || null);
  });
  es.onerror = function() {
    if (!runStream) return;                 // closed on purpose (run finished)
    if (fellBack) {
      stopRunStream();
      endRunTimeline(false);
      setStatus('fail'); setRunControls(false); updateRunBadge('');
      addChat('system', lang === 'zh' ? '扫描连接中断' : 'Scan connection lost');
      return;
    }
    // Some proxies buffer SSE; fall back to incremental polling once.
    fellBack = true;
    try { es.close(); } catch(e) {}
    runStream = null;
    startFallbackPoll(runId);
  };
}

function startFallbackPoll(runId) {
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
  fallbackPollRunId = runId;
  fallbackPollDelay = 1500;
  const isHidden = () => (typeof document !== 'undefined' && document.hidden) || Boolean(window.CCodeIdleManager?.isHidden?.());
  const tick = async function() {
    if (activeRunId !== runId) { stopRunStream(); return; }
    if (isHidden()) {
      if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
      return;
    }
    try {
      const r = await fetch('/api/runs/' + runId + '?since=' + lastEventId);
      if (!r.ok) {
        const err = await r.json().catch(() => ({}));
        throw new Error(err.detail || ('HTTP ' + r.status));
      }
      const run = await r.json();
      if (activeRunId !== runId) return;
      (run.events || []).forEach(e => handleRunEvent(e, runId));
      if (run.status !== 'running') {
        stopRunStream();
        finishRun(runId, run.status, run.message || '', run.kind || null, run.suggested_model || null);
      }
    } catch(e) {
      if (runStream) { try { runStream.close(); } catch {} runStream = null; }
      if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
      endRunTimeline(false);
      // Retain the active id and Stop control so a temporary disconnect does
      // not leave an invisible background scan. Retry on the next interval.
      setRunControls(true);
      updateComposerStatus(lang === 'zh' ? '连接中断，正在重试…' : 'Connection lost, retrying…');
      fallbackPollDelay = 3000;
      if (!isHidden()) pollTimer = setInterval(tick, fallbackPollDelay);
    }
  };
  fallbackPollTickFn = tick;
  if (!isHidden()) {
    pollTimer = setInterval(tick, fallbackPollDelay);
    tick();
  }
}

if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
  document.addEventListener('visibilitychange', () => {
    if (!fallbackPollRunId || activeRunId !== fallbackPollRunId || !fallbackPollTickFn) return;
    if (document.hidden) {
      if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
    } else if (!pollTimer) {
      pollTimer = setInterval(fallbackPollTickFn, fallbackPollDelay);
      fallbackPollTickFn();
    }
  });
}

function finishRun(runId, status, message, kind, suggestedModel) {
  if (activeRunId !== runId) return;
  activeRunId = null;
  endRunTimeline(status === 'completed');
  setStatus(status === 'completed' || status === 'cancelled' ? 'done' : 'fail');
  setRunControls(false);
  updateRunBadge('');
  if (kind === 'invalid_action') {
    showInvalidActionCard(message, suggestedModel);
  } else if (message) {
    addChat('agent', message);
  }
  endTurn(true);
  scheduleFollowups();
  updateComposerStatus();
  rememberRun({ id: runId, status: status, message: message, kind: kind, suggested_model: suggestedModel });
  loadReport(runId, false);
}

function handleRunEvent(e, runId) {
  if (runId && activeRunId !== runId) return;
  if (!e) return;
  const id = Number(e.id || 0);
  if (id) lastEventId = Math.max(lastEventId, id);
  const eventKey = String(runId || activeRunId || 'run') + ':' + String(e.id || [e.step, e.kind, e.created_at].join(':'));
  if (renderedRunEvents.has(eventKey)) return;
  renderedRunEvents.add(eventKey);
  const payload = e.payload || {};
  if (harnessTurn) harnessTurn.lastScanStep = e.step;
  if (e.kind === 'action') {
    appendRunLog(payload.tool || '', payload.reason || '', 'action', false, { step: e.step, args: payload, evid: id });
    appendRunTimelineRow('action', payload.tool, payload.reason || formatActionArgs(payload), id);
  } else if (e.kind === 'result') {
    appendRunLog(payload.tool || '', payload.output || '', 'result', false, { step: e.step, evid: id });
    appendRunTimelineRow('result', payload.tool, payload.output || '', id);
  } else if (e.kind === 'error') {
    appendRunLog(payload.tool || '', payload.message || 'Error', 'error', false, { step: e.step, evid: id });
    appendRunTimelineRow('error', payload.tool, payload.message || 'Error', id);
  } else if (e.kind === 'vulnerabilities') {
    renderVulnsInline(payload.vulns || []);
  } else if (e.kind === 'report') {
    appendRunLog(lang === 'zh' ? '报告' : 'Report', payload.report || '', 'result', false, { step: e.step, evid: id });

  }
}

const RUN_LOG_MAX = 300;   // keep the log from growing without bound

function formatActionArgs(args) {
  if (!args) return '';
  const parts = [];
  ['path', 'method', 'param_name', 'command', 'file_id', 'test_payload'].forEach(function(key) {
    if (args[key] !== undefined && args[key] !== null && String(args[key]) !== '') {
      parts.push(key + '=' + String(args[key]));
    }
  });
  return parts.slice(0, 4).join(' ');
}

function appendRunLog(tool, result, kind, temporary, meta) {
  const logEl = $('runLog');
  if (!logEl) return;
  logEl.querySelectorAll('.log-item.is-pending').forEach(el => {
    if (el.dataset.toolName === String(tool || '')) el.remove();
  });
  const item = document.createElement('div');
  item.className = 'log-item' + (temporary ? ' is-pending' : '');
  item.classList.add('log-' + (kind || 'result'));
  item.dataset.toolName = String(tool || '');
  const label = kind === 'error'
    ? (lang === 'zh' ? '错误' : 'Error')
    : kind === 'action'
      ? (lang === 'zh' ? '执行' : 'Action')
      : (lang === 'zh' ? '结果' : 'Result');
  const output = String(result || '').substring(0, 1200);
  const longOutput = output.length > 360 || output.split('\n').length > 8;
  const info = meta || {};
  if (info.evid) item.dataset.evid = String(info.evid);
  let metaLine = '';
  if (info.step !== undefined && info.step !== null) metaLine += '#' + info.step + ' ';
  if (kind === 'action') {
    const args = formatActionArgs(info.args);
    if (args) metaLine += args;
  }
  item.innerHTML = '<div class="log-dot"></div><div class="log-content"><div class="lh"><span class="lt">' + esc(tool || '?') + '</span><span class="ls">' + label + '</span></div>' +
    (metaLine ? '<div class="lm">' + esc(metaLine.trim()) + '</div>' : '') +
    (longOutput
      ? '<details class="log-fold"><summary>' + (lang === 'zh' ? '查看输出' : 'View output') + '</summary><pre>' + esc(output) + '</pre></details>'
      : '<pre>' + esc(output) + '</pre>') + '</div>';
  logEl.appendChild(item);
  while (logEl.children.length > RUN_LOG_MAX) logEl.removeChild(logEl.firstChild);
  if (!logEl.classList.contains('is-pinned')) logEl.scrollTop = logEl.scrollHeight;
  updateRightbarCounts();
}

// Scans and ordinary agent chat use the same activity renderer.
function beginRunTimeline(target) {
  const view = startHarness({target});
  view.root.classList.add('run-timeline');
}
function endRunTimeline(done) { /* final answer closes this turn */ }
function appendRunTimelineRow(kind, tool, summary, evid) {
  if (['note', 'finish', 'report'].includes(tool)) return;
  const key = 'scan-' + (harnessTurn?.lastScanStep || tool);
  liveStepAdd({call_id:key, type:kind === 'action' ? 'tool_start' : undefined,
    tool, summary:kind === 'action' ? summary : (harnessTurn?.steps.get(key)?.summary || tool),
    output:kind === 'action' ? '' : summary, status:kind === 'action' ? 'running' : 'completed', ok:true});
}


function renderEvents(events) {
  (events || []).forEach(e => handleRunEvent(e, activeRunId));
}

// ---- Vulnerabilities (inline in chat) ----

// Same ordering the Markdown/JSON exports use, so UI and export never disagree.
const SEV_ORDER = { critical: 0, high: 1, medium: 2, low: 3, info: 4 };
function sortVulns(list) {
  return (list || []).slice().sort(function(a, b) {
    const delta = (SEV_ORDER[a.severity] === undefined ? 5 : SEV_ORDER[a.severity])
                - (SEV_ORDER[b.severity] === undefined ? 5 : SEV_ORDER[b.severity]);
    if (delta) return delta;
    return String(a.title || '').localeCompare(String(b.title || ''));
  });
}

function renderVulnsInline(vulns) {
  if (!vulns || !vulns.length) return;
  const list = sortVulns(vulns);
  vulnCache = list;
  var div = document.createElement('div');
  div.className = 'msg a';
  div.innerHTML = '<div class="b"><div class="text">';
  var html = '<strong>' + (lang==='zh'?'发现 ':'Found ') + list.length + (lang==='zh'?' 个漏洞':' vulnerabilities') + '</strong>';
  list.forEach(function(v) {
    var sev = v.severity || 'info';
    html += '<div class="vc-inline ' + sev + '">';
    html += '<div class="vh"><span class="vt">' + esc(v.title || 'Untitled') + '</span><span class="vs ' + sev + '">' + sev + '</span></div>';
    html += '<div class="vd">' + esc((v.endpoint || '').substring(0, 100)) + '</div>';
    html += '<div class="vd">' + esc((v.evidence || v.description || '').substring(0, 200)) + '</div>';
    if (v.recommendation) html += '<div class="vd" style="color:var(--green)">' + (lang==='zh'?'修复: ':'Fix: ') + esc(v.recommendation).substring(0, 200) + '</div>';
    html += '</div>';
  });
  div.querySelector('.text').innerHTML = html;
  $('chatMessages').appendChild(div);
  scrollDown();
}

function renderVulns(vulns) {
  renderVulnsInline(vulns);
}

// ---- Reports ----
async function loadReport(runId, showModal) {
  activeReportRunId = runId;
  try {
    var r = await fetch('/api/runs/' + runId + '/report');
    if (!r.ok) {
      // A stale history entry (run cleared, or lost across a restart) — remove
      // it instead of leaving a dead row that errors on every click.
      if (r.status === 404) {
        dropStaleRun(runId);
        toast(lang === 'zh' ? '该扫描记录已失效，已从历史中移除' : 'This scan is no longer available and was removed', 'inf');
        return;
      }
      var error = await r.json().catch(() => ({}));
      throw new Error(error.detail || ('HTTP ' + r.status));
    }
    var d = await r.json();
    renderReportVulns(d);
    updateRunHistory(runId, d);
    rememberRun({ id: runId, status: d.status, target: d.target, created_at: d.created_at, total: d.total });
    if (showModal) openReportModal();
  } catch(e) {
    toast((lang === 'zh' ? '报告加载失败：' : 'Failed to load report: ') + (e.message || ''), 'err');
  }
}

// Remove a run that no longer exists server-side from the cache and the panel.
function dropStaleRun(runId) {
  var list = [];
  try { list = JSON.parse(localStorage.getItem('cyberfox_run_history') || '[]'); } catch(e) {}
  list = list.filter(function(r) { return r.id !== runId; });
  try { localStorage.setItem('cyberfox_run_history', JSON.stringify(list)); } catch(e) {}
  var el = document.querySelector('#runHistory [data-run-id="' + runId + '"]');
  if (el) el.remove();
  applyRunHistoryCap();
  if ($('runHistory') && !$('runHistory').querySelector('.run-item')) {
    $('runHistory').innerHTML = '<div class="run-empty">' + t('no_scan_history') + '</div>';
  }
}

// Minimal, safe markdown-ish renderer for the generated report body.
function renderReportText(text) {
  const esc_html = s => esc(s).replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
                             .replace(/`([^`]+)`/g, '<code>$1</code>');
  const lines = String(text || '').split('\n');
  let html = '';
  let inList = false;
  const closeList = () => { if (inList) { html += '</ul>'; inList = false; } };
  lines.forEach(function(raw) {
    const line = raw.trimEnd();
    if (!line.trim()) { closeList(); return; }
    const heading = line.match(/^(#{1,4})\s+(.*)$/);
    if (heading) {
      closeList();
      const level = Math.min(4, heading[1].length + 2);
      html += '<h' + level + ' class="rpt-h">' + esc_html(heading[2]) + '</h' + level + '>';
      return;
    }
    if (/^([-*]|\d+\.)\s+/.test(line)) {
      if (!inList) { html += '<ul class="rpt-list">'; inList = true; }
      html += '<li>' + esc_html(line.replace(/^([-*]|\d+\.)\s+/, '')) + '</li>';
      return;
    }
    closeList();
    html += '<p class="rpt-p">' + esc_html(line) + '</p>';
  });
  closeList();
  return html;
}

function renderReportVulns(data) {
  activeReportData = data || {};
  if (activeReportData.vulns) activeReportData.vulns = sortVulns(activeReportData.vulns);
  $('reportStats').innerHTML = '';
  const meta = $('reportMeta');
  if (meta) {
    const target = data.target || (($('targetUrl') && $('targetUrl').value) || '');
    const status = data.status || '';
    const statusLabel = status ? (t('status_' + status) || status) : '';
    meta.textContent = (target || (lang === 'zh' ? '未设置目标' : 'No target')) + (statusLabel ? ' · ' + statusLabel : '');
  }
  const summary = $('reportSummary');
  if (summary) {
    const reportText = String(data.report || '').trim();
    summary.style.display = reportText ? 'block' : 'none';
    summary.innerHTML = reportText ? renderReportText(reportText) : '';
  }
  if (!data.vulns || !data.vulns.length) {
    $('reportStats').innerHTML = '<div class="report-empty">' + (lang === 'zh' ? '本次扫描未发现漏洞' : 'No vulnerabilities found') + '</div>';
  }
  const severity = data.severity_count || {};
  const total = Number(data.total || (data.vulns || []).length || 0);
  if (total || Object.values(severity).some(Boolean)) {
    const order = [['total', total], ['critical', severity.critical || 0], ['high', severity.high || 0], ['medium', severity.medium || 0], ['low', severity.low || 0], ['info', severity.info || 0]];
    $('reportStats').innerHTML = order.map(([s, c]) =>
      '<button type="button" class="report-stat ' + s + (reportFilter === (s === 'total' ? 'all' : s) ? ' active' : '') + '" data-sev="' + (s === 'total' ? 'all' : s) + '"><span class="report-stat-num">' + c + '</span><span class="report-stat-label">' + (s === 'total' ? t('total') : s) + '</span></button>'
    ).join('');
  }
  renderReportFilters();
  renderReportCards();
}

function renderReportFilters() {
  const el = $('reportFilters');
  if (!el) return;
  const filters = ['all', 'critical', 'high', 'medium', 'low', 'info'];
  el.innerHTML = filters.map(sev => '<button type="button" class="' + (reportFilter === sev ? 'on' : '') + '" data-sev="' + sev + '">' + (sev === 'all' ? (lang === 'zh' ? '全部' : 'All') : sev) + '</button>').join('');
}

function renderReportCards() {
  const list = $('reportVulns');
  if (!list) return;
  const vulns = (activeReportData && activeReportData.vulns) || [];
  const visible = reportFilter === 'all' ? vulns : vulns.filter(v => (v.severity || 'info') === reportFilter);
  $('reportVulns').innerHTML = '';
  visible.forEach(v => {
    const el = document.createElement('div');
    const sev = v.severity || 'info';
    el.className = 'v-card ' + sev;
    el.innerHTML = '<div class="vh"><span class="vt">' + esc(v.title || 'Untitled') + '</span><span class="vs ' + sev + '">' + sev + '</span></div>' +
      '<div class="vd">' + esc((v.endpoint || '').substring(0, 100)) + '</div>' +
      '<div class="vd">' + esc((v.evidence || v.description || '').substring(0, 300)) + '</div>' +
      (v.recommendation ? '<div class="vd" style="color:var(--green)">' + (lang==='zh'?'修复: ':'Fix: ') + esc(v.recommendation).substring(0, 200) + '</div>' : '');
    $('reportVulns').appendChild(el);
  });
  if (!visible.length) {
    list.innerHTML = '<div class="report-empty">' + (lang === 'zh' ? '当前筛选没有漏洞' : 'No vulnerabilities in this filter') + '</div>';
  }
}

function updateRunHistory(runId, data) {
  var el = $('runHistory');
  if (!el) return;
  var empty = el.querySelector('.run-empty');
  if (empty) empty.remove();
  // Use run-item class for sidebar styling
  var old = el.querySelector('[data-run-id="' + runId + '"]');
  if (old) old.remove();
  var item = document.createElement('div');
  item.className = 'run-item';
  item.dataset.runId = runId;
  item.setAttribute('role', 'button');
  item.tabIndex = 0;
  var status = data.status || 'completed';
  item.classList.toggle('is-running', status === 'running');
  item.classList.toggle('is-failed', status === 'failed');
  item.classList.toggle('is-cancelled', status === 'cancelled');
  var statusLabel = status === 'completed' ? (lang === 'zh' ? '完成' : 'done') : status === 'failed' ? (lang === 'zh' ? '失败' : 'failed') : status === 'cancelled' ? (lang === 'zh' ? '已取消' : 'cancelled') : (lang === 'zh' ? '运行中' : 'running');
  var target = data.target || '';
  // Show only the host (127.0.0.1:8080) — a protocol-prefixed URL ellipsizes
  // mid-host and becomes unreadable in a 240px column. Full URL stays in title.
  var targetHost = target.replace(/^[a-zA-Z][a-zA-Z0-9+.-]*:\/\//, '').replace(/[/?#].*$/, '');
  var time = fmtRunTime(data.created_at);
  var count = Number(data.total || 0);
  item.innerHTML = '<span class="ri-main">' +
    '<span class="ri-row"><span class="ri-dot"></span><span class="ri-id" title="' + esc(target || runId) + '">' + esc(targetHost || target || runId.substring(0, 8)) + '</span></span>' +
    '<span class="ri-meta">' + esc(time) + ' · ' + runId.substring(0, 8) + '</span>' +
    '</span><span class="ri-side"><span class="ri-status ' + (status === 'failed' ? 'err' : status === 'running' ? 'run' : status === 'cancelled' ? 'muted' : 'ok') + '">' + statusLabel + '</span><span class="ri-vulns">' + count + ' ' + t('vuln_short') + '</span></span>' +
    '<button class="ri-del" type="button" title="' + t('delete') + '" aria-label="' + t('delete') + '">&#215;</button>';
  item.addEventListener('click', function(e) {
    if (e.target.closest('.ri-del')) { deleteRun(runId); return; }
    loadReport(runId); openReportModal();
  });
  item.addEventListener('keydown', function(e) {
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); loadReport(runId); openReportModal(); }
  });
  // Prepend so newest is at top
  if (el.firstChild) { el.insertBefore(item, el.firstChild); } else { el.appendChild(item); }
  applyRunHistoryCap();
}

// Remove one run from the server, the local cache and the panel.
async function deleteRun(runId) {
  try { await fetch('/api/runs/' + runId, { method: 'DELETE' }); } catch (e) {}
  var list = [];
  try { list = JSON.parse(localStorage.getItem('cyberfox_run_history') || '[]'); } catch (e) {}
  list = list.filter(function(r) { return r.id !== runId; });
  try { localStorage.setItem('cyberfox_run_history', JSON.stringify(list)); } catch (e) {}
  var el = document.querySelector('#runHistory [data-run-id="' + runId + '"]');
  if (el) el.remove();
  applyRunHistoryCap();
  if (!$('runHistory').querySelector('.run-item')) {
    $('runHistory').innerHTML = '<div class="run-empty">' + t('no_scan_history') + '</div>';
  }
  toast(lang === 'zh' ? '已删除该扫描' : 'Scan deleted', 'inf');
}

// Clear every scan from the server, the local cache and the panel.
async function clearRuns() {
  if (!confirm(lang === 'zh' ? '确定清空所有历史扫描？此操作不可撤销。' : 'Clear all scan history? This cannot be undone.')) return;
  try { await fetch('/api/runs', { method: 'DELETE' }); } catch (e) {}
  try { localStorage.removeItem('cyberfox_run_history'); } catch (e) {}
  var el = $('runHistory');
  if (el) el.innerHTML = '<div class="run-empty">' + t('no_scan_history') + '</div>';
  toast(lang === 'zh' ? '已清空历史扫描' : 'Scan history cleared', 'inf');
}

// Codex keeps the sidebar short and lets you expand — an unbounded run list
// swamps the navigation. Show the newest few, fold the rest behind one row.
const RUN_HISTORY_CAP = 6;

function applyRunHistoryCap() {
  const el = $('runHistory');
  if (!el) return;
  const items = [...el.querySelectorAll('.run-item')];
  const expanded = el.dataset.expanded === '1';
  items.forEach((it, i) => { it.style.display = (!expanded && i >= RUN_HISTORY_CAP) ? 'none' : ''; });
  let more = el.querySelector('.run-more');
  if (items.length <= RUN_HISTORY_CAP) { if (more) more.remove(); return; }
  if (!more) {
    more = document.createElement('button');
    more.type = 'button';
    more.className = 'run-more';
    more.addEventListener('click', () => {
      el.dataset.expanded = el.dataset.expanded === '1' ? '0' : '1';
      applyRunHistoryCap();
    });
    el.appendChild(more);
  }
  more.textContent = expanded
    ? (lang === 'zh' ? '收起' : 'Show less')
    : (lang === 'zh' ? '显示全部 ' + items.length + ' 条' : 'Show all ' + items.length);
}

function fmtRunTime(value) {
  const date = value ? new Date(value) : null;
  if (!date || Number.isNaN(date.getTime())) return lang === 'zh' ? '刚刚' : 'just now';
  const delta = Date.now() - date.getTime();
  const minute = 60000;
  const hour = 60 * minute;
  const day = 24 * hour;
  if (delta < minute) return lang === 'zh' ? '刚刚' : 'just now';
  if (delta < hour) return Math.floor(delta / minute) + (lang === 'zh' ? ' 分钟前' : 'm ago');
  if (delta < day) return Math.floor(delta / hour) + (lang === 'zh' ? ' 小时前' : 'h ago');
  return date.toLocaleDateString(lang === 'zh' ? 'zh-CN' : 'en-US', { month: 'short', day: 'numeric' });
}

function rememberRun(run) {
  if (!run || !run.id) return;
  var list = [];
  try { list = JSON.parse(localStorage.getItem('cyberfox_run_history') || '[]'); } catch(e) {}
  list = list.filter(item => item.id !== run.id);
  list.unshift({ id: run.id, status: run.status || 'running', target: run.target || '', created_at: run.created_at || new Date().toISOString(), total: run.total || 0 });
  try { localStorage.setItem('cyberfox_run_history', JSON.stringify(list.slice(0, 40))); } catch(e) {}
  updateRunHistory(run.id, run);
}

async function loadRunHistory() {
  var local = [];
  try { local = JSON.parse(localStorage.getItem('cyberfox_run_history') || '[]'); } catch(e) {}
  // Reconcile with the server first: drop cached entries whose run no longer
  // exists (cleared, or lost on restart) so dead rows don't pile up and error
  // every time they're clicked.
  try {
    var r = await fetch('/api/runs');
    if (r.ok) {
      var d = await r.json();
      var serverIds = {};
      (d.runs || []).forEach(function(run) { serverIds[run.id] = true; });
      var kept = local.filter(function(run) { return serverIds[run.id]; });
      if (kept.length !== local.length) {
        try { localStorage.setItem('cyberfox_run_history', JSON.stringify(kept)); } catch(e) {}
      }
      local = kept;
      (d.runs || []).forEach(function(run) { rememberRun(run); });
    }
  } catch(e) {}
  local.forEach(function(run) { updateRunHistory(run.id, run); });
  applyRunHistoryCap();
  if ($('runHistory') && !$('runHistory').querySelector('.run-item')) {
    $('runHistory').innerHTML = '<div class="run-empty">' + t('no_scan_history') + '</div>';
  }
}

// ---- Chat Rendering ----
function addChat(type, text, id, extra) {
  window.CcodeHistoryPages?.returnLatest();
  if (type === 'agent' && harnessTurn && !harnessTurn.committed) { harnessTurn.answer(text); return; }
  // Save to history (skip temporary/working messages)
  let trimmed = false;
  if (text == null) text = '';
  text = String(text);
  const media = Array.isArray(extra?.media) && extra.media.length ? extra.media : null;
  if ((text || media) && text !== '_Typing..._' && !text.includes('_正在提取') && !text.includes('_Extracting')) {
    const entry = { type: type, text: text };
    if (media) entry.media = media;
    chatHistory.push(entry);
    if (chatHistory.length > 400) { chatHistory.splice(0, chatHistory.length - 400); trimmed = true; }
    saveChatHistory();
  }
  if (trimmed) { renderHistoryList(chatHistory); return; }
  addChatDOM(type, text, id, null, null, media);
}

function formatUserMessageHtml(text) {
  const s = String(text || '');
  const re = /(^|[\s(\[{\"'，。！？、])@([A-Za-z0-9_.\-/\\]{1,180})(?:#L(\d{1,6})(?:-L?(\d{1,6}))?)?/g;
  let out = '';
  let last = 0;
  let m;
  while ((m = re.exec(s)) !== null) {
    const prefix = m[1];
    const rawPath = m[2].replace(/[.,;:!?)\]}\"']+$/, '');
    const trailing = m[3] ? '' : m[2].slice(rawPath.length);
    if (!rawPath || (!rawPath.includes('.') && !rawPath.includes('/'))) continue;
    const startLn = m[3] ? Number(m[3]) : 0;
    const endLn = m[4] ? Number(m[4]) : startLn;
    const rangeTag = startLn ? (endLn && endLn !== startLn ? `#L${startLn}-L${endLn}` : `#L${startLn}`) : '';
    const lineAttrs = startLn ? ' data-start-line="' + startLn + '" data-end-line="' + (endLn || startLn) + '"' : '';
    out += esc(s.slice(last, m.index)) + esc(prefix);
    const shortName = (rawPath.split(/[\\/]/).pop() || rawPath) + rangeTag;
    out += '<button type="button" class="user-mention-chip" data-open-path="' + esc(rawPath) + '"' + lineAttrs + ' title="' + esc(rawPath + rangeTag) + '"><span class="umc-at">@</span><span>' + esc(shortName) + '</span></button>' + esc(trailing);
    last = m.index + m[0].length;
  }
  out += esc(s.slice(last));
  return out;
}

function formatUserMediaHtml(media) {
  if (!Array.isArray(media) || !media.length) return '';
  const imgItems = media.filter(m => m && m.kind !== 'video' && m.kind !== 'audio');
  const cls = media.length === 1 ? 'user-media-grid is-single' : 'user-media-grid is-multi';
  const zh = typeof lang === 'undefined' || lang === 'zh';
  let imgIdx = 0;
  const cards = media.map(m => {
    const fid = String(m.file_id || '');
    const rawUrl = String(m.url || (fid ? '/api/files/' + encodeURIComponent(fid) + '/raw' : ''));
    const name = String(m.filename || 'media');
    const needsCompat = Boolean(m.compat_preview) || /\.(heic|heif|tif|tiff|bmp)$/i.test(name);
    const compatUrl = needsCompat ? (rawUrl + (rawUrl.includes('?') ? '&compat=1' : '?compat=1')) : rawUrl;
    const thumbUrl = String(m.thumb_url || (fid ? '/api/files/' + encodeURIComponent(fid) + '/thumb' : compatUrl));
    const reattachBtn = fid
      ? '<button type="button" class="user-media-reattach" data-reattach-media="' + esc(fid) + '" title="' + esc(zh ? '再次引用到输入框' : 'Attach to composer') + '">' + (zh ? '+ 引用' : '+ Reuse') + '</button>'
      : '';
    if (m.kind === 'video') {
      const poster = String(m.poster_url || (fid ? '/api/files/' + encodeURIComponent(fid) + '/poster' : ''));
      const dur = m.duration_s ? `${Math.floor(m.duration_s / 60)}:${String(Math.round(m.duration_s % 60)).padStart(2, '0')}` : '';
      return '<div class="user-media-video-card">' +
        '<video class="user-media-video" controls preload="metadata" playsinline' + (poster ? ' poster="' + esc(poster) + '"' : '') + ' src="' + esc(rawUrl) + '"></video>' +
        '<div class="user-media-meta"><span>' + esc(name) + '</span>' + (dur ? '<em>' + esc(dur) + '</em>' : '') + reattachBtn + '</div>' +
      '</div>';
    }
    if (m.kind === 'audio') {
      const dur = m.duration_s ? `${Math.floor(m.duration_s / 60)}:${String(Math.round(m.duration_s % 60)).padStart(2, '0')}` : '';
      return '<div class="user-media-audio-card">' +
        '<div class="user-media-audio-head"><span class="uma-ico" aria-hidden="true">♪</span><span class="uma-name">' + esc(name) + '</span>' + (dur ? '<em>' + esc(dur) + '</em>' : '') + reattachBtn + '</div>' +
        '<audio class="user-media-audio" controls preload="metadata" src="' + esc(rawUrl) + '"></audio>' +
      '</div>';
    }
    const thisIdx = imgIdx++;
    const previewSrc = media.length > 1 ? thumbUrl : compatUrl;
    return '<div class="user-media-img-wrap">' +
      '<button type="button" class="user-media-img-btn" data-lightbox-img="' + esc(compatUrl) + '" data-lightbox-raw="' + esc(rawUrl) + '" data-lightbox-cap="' + esc(name) + '" data-lightbox-idx="' + thisIdx + '" title="' + esc(name) + '">' +
        '<img class="user-media-img" src="' + esc(previewSrc) + '" alt="' + esc(name) + '" loading="lazy" onerror="if(!this.dataset.fb){this.dataset.fb=1;this.src=\'' + esc(compatUrl) + '\';}">' +
      '</button>' +
      reattachBtn +
    '</div>';
  }).join('');
  return '<div class="' + cls + '" data-img-count="' + imgItems.length + '">' + cards + '</div>';
}

function addChatDOM(type, text, id, activity, directory, media) {
  if (type === "agent" && (activity?.task_id || activity?.steps?.length || activity?.verification || activity?.changes?.length || directory)) { renderSavedHarness(text, activity, directory); return; }
  if (text == null || text === undefined) text = '';
  text = String(text);
  const el = document.createElement('div');
  const names = { user: 'u', agent: 'a', action: 'ac', result: 'rs', system: 'sy', error: 'err-card' };
  el.className = 'msg ' + (names[type] || 'sy');
  if (id) el.id = id;
  el.dataset.rawText = text;

  if (type === 'user') {
    const mediaHtml = formatUserMediaHtml(media);
    const textHtml = text ? '<div class="b">' + formatUserMessageHtml(text) + '</div>' : '';
    el.innerHTML = mediaHtml + textHtml;
    if (mediaHtml) {
      el.classList.add('has-media');
      el.addEventListener('click', (ev) => {
        const reBtn = ev.target.closest('[data-reattach-media]');
        if (reBtn && typeof globalThis.ccodeReattachMedia === 'function') {
          ev.preventDefault();
          ev.stopPropagation();
          globalThis.ccodeReattachMedia(reBtn.dataset.reattachMedia);
          return;
        }
        const imgBtn = ev.target.closest('[data-lightbox-img]');
        if (imgBtn && typeof globalThis.ccodeOpenImageLightbox === 'function') {
          const allBtns = Array.from(el.querySelectorAll('[data-lightbox-img]'));
          const gallery = allBtns.map(b => ({
            src: b.dataset.lightboxImg,
            rawSrc: b.dataset.lightboxRaw || b.dataset.lightboxImg,
            caption: b.dataset.lightboxCap || '',
          }));
          const startIdx = Math.max(0, allBtns.indexOf(imgBtn));
          globalThis.ccodeOpenImageLightbox(imgBtn.dataset.lightboxImg, imgBtn.dataset.lightboxCap || '', { items: gallery, index: startIdx });
        }
      });
    }
  } else if (type === 'system') {
    if (isModelError(text)) {
      el.className = 'msg err-card';
      el.innerHTML = renderErrorCard(text);
    } else {
      el.innerHTML = '<div class="b">' + esc(text) + '</div>';
    }
  } else if (type === 'action') {
    el.innerHTML = '<div class="b"><span class="act">TOOL</span>' + esc(text) + '</div>';
  } else if (type === 'result') {
    el.innerHTML = renderResultMessage(text);
  } else if (type === 'error') {
    el.innerHTML = renderErrorCard(text);
  } else {
    // Codex shows no per-message author label — the turn is delimited by the
    // "Worked for … ›" footer that endTurn() appends once the turn settles.
    el.innerHTML = '<div class="b"><div class="text">' + fmtMsg(text || '') + '</div></div>';
  }

  addMessageTools(el, type, text);

  var chatMsgs = $('chatMessages');
  if (chatMsgs) {
    // The first real message replaces the welcome screen — the greeting used to
    // stay on screen above the conversation.
    var empty = chatMsgs.querySelector('.empty-thread');
    if (empty) empty.remove();
    chatMsgs.appendChild(el);
  }
  if (window.__ccodeBulkRender) return;
  el.classList.add('is-live-enter');
  renderChatRail();
  scrollDown(type === 'user');
  if (type === 'user') window.CcodeLongform?.decorate();
}

function addMessageTools(el, type, text, ts) {
  if (!el || type === 'system' || type === 'action') return;
  if (type === 'user' && !String(text || '').trim()) return;
  const tools = document.createElement('div');
  tools.className = 'msg-tools';
  const stamp = type === 'agent' ? '<span class="msg-time" data-ts="' + Number(ts || Date.now()) + '">' + esc(fmtRunTime(ts || Date.now())) + '</span>' : '';
  const feedback = type === 'agent'
    ? '<button class="msg-tool" type="button" data-msg-action="up" title="' + esc(lang === 'zh' ? '有帮助' : 'Helpful') + '" aria-label="' + esc(lang === 'zh' ? '有帮助' : 'Helpful') + '">' + thumbUpIcon() + '</button>' +
      '<button class="msg-tool" type="button" data-msg-action="down" title="' + esc(lang === 'zh' ? '需改进' : 'Not helpful') + '" aria-label="' + esc(lang === 'zh' ? '需改进' : 'Not helpful') + '">' + thumbDownIcon() + '</button>'
    : '';
  tools.innerHTML =
    stamp +
    '<button class="msg-tool" type="button" data-msg-action="copy" title="' + esc(t('copy')) + '" aria-label="' + esc(t('copy')) + '">' + copyIcon() + '</button>' +
    feedback +
    (type === 'agent' ? '<button class="msg-tool s7-export" type="button" data-msg-action="markdown" title="' + (lang === 'zh' ? '导出 Markdown' : 'Export Markdown') + '">↓ MD</button>' : '') +
    '<button class="msg-tool" type="button" data-msg-action="quote" title="' + esc(t('quote')) + '" aria-label="' + esc(t('quote')) + '">' + quoteIcon() + '</button>';
  tools.addEventListener('click', async e => {
    const btn = e.target.closest('.msg-tool');
    if (!btn) return;
    e.preventDefault();
    e.stopPropagation();
    if (btn.dataset.msgAction === 'copy') {
      await copyText(text);
      btn.classList.add('copied');
      btn.dataset.feedback = '✓ ' + t('copied');
      clearTimeout(btn._resetCopy);
      btn.setAttribute('title', t('copied'));
      btn._resetCopy = setTimeout(() => {
        delete btn.dataset.feedback;
        btn.classList.remove('copied');
        btn.setAttribute('title', t('copy'));
      }, 1500);
    } else if (btn.dataset.msgAction === 'markdown') {
      await window.ccodeExportFile({filename:'reply.md',content:text,mime:'text/markdown'});
    } else if (btn.dataset.msgAction === 'quote') {
      quoteToComposer(text);
    } else if (btn.dataset.msgAction === 'up' || btn.dataset.msgAction === 'down') {
      const next = !btn.classList.contains('is-active');
      tools.querySelectorAll('[data-msg-action="up"],[data-msg-action="down"]').forEach(b => b.classList.remove('is-active'));
      btn.classList.toggle('is-active', next);
    }
  });
  el.appendChild(tools);
}

function renderResultMessage(text) {
  const isLong = text.length > 520 || text.split('\n').length > 12;
  const lineCount = text ? text.split('\n').length : 0;
  const label = t('tool_output') + (lineCount ? ' · ' + lineCount + ' lines' : '');
  if (!isLong) return '<div class="b"><div class="text"><pre>' + esc(text) + '</pre></div></div>';
  return '<div class="b"><div class="text"><details class="result-collapse"><summary>' + esc(label) + '</summary><pre>' + esc(text) + '</pre></details></div></div>';
}

function isModelError(text) {
  const s = String(text || '').toLowerCase();
  return s.includes('401') || s.includes('authorization required') || s.includes('api key') || s.includes('unauthorized') || s.includes('invalid model action');
}

function renderErrorCard(text) {
  const auth = isModelError(text);
  const title = auth ? t('auth_error_title') : t('model_error_title');
  const body = auth ? t('auth_error_body') : String(text || t('connection_failed'));
  return '<div class="b"><div class="err-title">' + esc(title) + '</div><div class="err-body">' + esc(body) + '</div>' +
    '<div class="err-actions"><button class="err-action" type="button" data-error-action="settings">' + esc(t('open_settings')) + '</button></div></div>';
}

function showInvalidActionCard(message, suggestedModel) {
  suggestedModelForSwitch = suggestedModel || null;
  const chat = $('chatMessages');
  const el = document.createElement('div');
  el.className = 'msg model-fallback';
  const suggest = suggestedModel
    ? `<div class="mfc-suggest">💡 ${lang === 'zh' ? '建议模型' : 'Suggested model'}: <code>${esc(suggestedModel)}</code></div>`
    : '';
  const detail = message
    ? `<details class="mfc-detail"><summary>${esc(lang === 'zh' ? '详情' : 'Details')}</summary><pre>${esc(message)}</pre></details>`
    : '';
  el.innerHTML =
    `<div class="b model-fallback-card">
       <div class="mfc-title">${esc(t('model_invalid_action_title'))}</div>
       <div class="mfc-body">${esc(t('model_invalid_action_body'))}</div>
       ${suggest}
       ${detail}
       <div class="err-actions">
         <button class="err-action" type="button" data-error-action="switch-model">${esc(t('switch_model'))}</button>
         <button class="err-action ghost" type="button" data-error-action="dismiss">${esc(t('dismiss'))}</button>
       </div>
     </div>`;
  chat.appendChild(el);
  chat.scrollTop = chat.scrollHeight;
}

function switchToSuggestedModel() {
  openSettings(['ollama','codex','antigravity','claude'].includes(selectedProvider) ? 'modelSelect' : 'modelCustom');
  const sug = suggestedModelForSwitch;
  if (!sug || selectedProvider === 'antigravity') return;
  if (selectedProvider === 'codex') {
    if (codexAccountData?.models?.some(m => m.name === sug)) {
      $('modelSelect').value = sug;
      $('modelSelect').dispatchEvent(new Event('change'));
    }
    return;
  }
  if (selectedProvider === 'claude') {
    if (typeof claudeAccountData !== 'undefined' && claudeAccountData?.models?.some(m => m.name === sug)) {
      $('modelSelect').value = sug;
      $('modelSelect').dispatchEvent(new Event('change'));
    }
    return;
  }
  if (selectedProvider === 'ollama') {
    const sel = $('modelSelect');
    if (sel && Array.from(sel.options).some(o => o.value === sug)) {
      sel.value = sug; selectedModel = sug; updateModelBadge(); updatePanelSummary();
    } else {
      pendingSuggestedModel = sug;   // applied when the model list finishes loading
    }
  } else {
    const mc = $('modelCustom');
    if (mc) { mc.value = sug; selectedModel = sug; updateModelBadge(); updatePanelSummary(); }
  }
}

function quoteToComposer(text) {
  const input = $('userInput');
  if (!input) return;
  const clean = String(text || '').split('\n').map(line => '> ' + line).join('\n');
  const prefix = input.value.trim() ? '\n\n' : '';
  input.value += prefix + clean + '\n\n';
  input.focus();
  updateComposerStatus();
  autosizeComposer();
}

async function copyText(text) {
  const value = String(text || '');
  if (navigator.clipboard && window.isSecureContext) {
    await navigator.clipboard.writeText(value);
    return;
  }
  const area = document.createElement('textarea');
  area.value = value;
  area.style.position = 'fixed';
  area.style.opacity = '0';
  document.body.appendChild(area);
  area.select();
  document.execCommand('copy');
  area.remove();
}

function setComposerValue(value) {
  const input = $('userInput');
  if (!input) return;
  input.value = value;
  updateComposerStatus();
  autosizeComposer();
}

function copyIcon() {
  return '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>';
}

function quoteIcon() {
  return '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 6H3"/><path d="M21 12H3"/><path d="M13 18H3"/><path d="m17 16 2 2 2-2"/><path d="M19 12v6"/></svg>';
}

function thumbUpIcon() {
  return '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M7 10v12"/><path d="M15 5.88 14 10h5.83a2 2 0 0 1 1.92 2.56l-2.33 8A2 2 0 0 1 17.5 22H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.76a2 2 0 0 0 1.79-1.11L12 2a3.13 3.13 0 0 1 3 3.88Z"/></svg>';
}

function thumbDownIcon() {
  return '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M17 14V2"/><path d="M9 18.12 10 14H4.17a2 2 0 0 1-1.92-2.56l2.33-8A2 2 0 0 1 6.5 2H20a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-2.76a2 2 0 0 0-1.79 1.11L12 22a3.13 3.13 0 0 1-3-3.88Z"/></svg>';
}

function renderThinkingBlock(label, thinking) {
  return '<details class="think"><summary class="th">' + esc(label) + '</summary><div class="think-body">' + fmtText(thinking) + '</div></details>';
}

function fmtMsg(text) {
  if (!text || typeof text !== 'string') return '';
  const thMatch = text.match(/\*\*思考过程.*?\*\*[:\s]*([\s\S]*?)(?:\*\*回复.*?\*\*|---|$)/i);
  if (thMatch && thMatch[1]) {
    const thinking = thMatch[1].trim();
    const respMatch = text.match(/\*\*回复.*?\*\*[:\s]*([\s\S]*)$/i);
    const response = (respMatch && respMatch[1]) ? respMatch[1].trim() : '';
    return renderThinkingBlock('Thinking', thinking) +
      (response ? '<div style="font-weight:600;font-size:.76rem;color:var(--fg2);margin:8px 0 3px">' + (lang==='zh'?'回复':'Reply') + '</div>' + fmtText(response) : '');
  }
  const enMatch = text.match(/\*\*Thinking.*?\*\*[:\s]*([\s\S]*?)(?:\*\*Response.*?\*\*|---|$)/i);
  if (enMatch && enMatch[1]) {
    const thinking = enMatch[1].trim();
    const respMatch = text.match(/\*\*Response.*?\*\*[:\s]*([\s\S]*)$/i);
    const response = (respMatch && respMatch[1]) ? respMatch[1].trim() : '';
    return renderThinkingBlock('Thinking', thinking) +
      (response ? '<div style="font-weight:600;font-size:.76rem;color:var(--fg2);margin:8px 0 3px">' + (lang==='zh'?'回复':'Reply') + '</div>' + fmtText(response) : '');
  }
  return fmtText(text);
}

function fmtText(text) { return CCodeMarkdown.render(text); }

// Auto-scroll only while the user is already near the bottom; if they scrolled
// up to read, new messages show a "jump to latest" pill instead of yanking them.
let chatUnread = false;
function chatNearBottom(el = $('chatScroll')) {
  return !!el && el.scrollHeight - el.scrollTop - el.clientHeight < 120;
}
function scrollDown(force, follow) {
  if (window.__ccodeBulkRender && !force) return;
  const el = $('chatScroll');
  if (!el) return;
  if (force || (follow ?? chatNearBottom(el))) {
    el.scrollTop = el.scrollHeight;
    setChatUnread(false);
  } else {
    setChatUnread(true);
  }
}
function openShortcutsModal() {
  let ov = document.getElementById('shortcutsOverlay');
  if (ov && !ov.hidden) { ov.hidden = true; return; }
  const zh = lang === 'zh';
  const { mac: isMac, mod, shift: modShift } = desktopShortcuts();
  const sections = [
    {
      title: zh ? '对话与长文本' : 'Chat & Long-Form',
      rows: [
        [mod + 'K', zh ? '命令面板 & 全局搜索（> 命令 · @ 文件）' : 'Command palette (> cmds · @ files)'],
        [mod + 'P', zh ? '快速模糊搜并打开项目文件' : 'Quick open project file'],
        [mod + 'G', zh ? '代码查看器内跳转指定行号' : 'Jump to line in Code Viewer'],
        [modShift + 'F', zh ? '当前对话内关键词查找' : 'Find inside current chat'],
        [modShift + 'E', zh ? '导出对话 Markdown' : 'Export full chat (.md)'],
        ['/compact', zh ? '立即压缩长对话记忆' : 'Compact memory now'],
        ['Shift+Tab', zh ? '切换 自动 / 规划 / 问答' : 'Cycle Agent / Plan / Ask'],
        ['@', zh ? '输入框快速提及并插入项目文件' : 'Mention & insert project file in composer'],
        [mod + (isMac ? '↩' : 'Enter'), zh ? '任务运行中立即中途引导' : 'Steer running turn live'],
        ['↑', zh ? '空输入框召回上一条提问' : 'Recall last prompt when empty'],
        ['Esc ×2', zh ? '快速停止正在生成的回复' : 'Double-press Esc to stop stream'],
        [mod + '/', zh ? '打开 / 关闭快捷键指南' : 'Toggle shortcuts guide'],
      ],
    },
    {
      title: zh ? (isMac ? 'macOS 桌面与操控' : 'Windows 桌面与操控') : (isMac ? 'macOS Desktop' : 'Windows Desktop'),
      rows: isMac ? [
        ['⌃⌥C', zh ? '全局随时唤醒 / 隐藏' : 'Global summon / hide'],
        ['⌘⇧D', zh ? '打开 macOS 操控中心' : 'Open Control Center'],
        ['⌘⇧T', zh ? '切换 Chat / Trajectory 轨迹视图' : 'Toggle Chat / Trajectory'],
        ['⌘\\', zh ? '展开 / 收起右侧产物与工具栏' : 'Toggle right panel'],
        ['⌘,', zh ? '打开设置面板' : 'Open settings'],
        ['⌘= / - / 0', zh ? '界面放大 / 缩小 / 重置' : 'Zoom in / out / reset'],
      ] : [
        ['Ctrl+Alt+C', zh ? '全局随时唤醒 / 隐藏' : 'Global summon / hide'],
        ['Ctrl+Shift+D', zh ? '打开 Windows 操控中心' : 'Open Control Center'],
        ['Ctrl+,', zh ? '打开设置面板' : 'Open settings'],
        ['Ctrl+= / - / 0', zh ? '界面放大 / 缩小 / 重置' : 'Zoom in / out / reset'],
        ['悬停最大化键', zh ? 'Win11 Snap 分屏布局' : 'Win11 Snap Layouts'],
      ],
    },
    {
      title: zh ? (isMac ? '原生 PTY 交互终端' : 'ConPTY 交互终端') : (isMac ? 'Native PTY Terminal' : 'ConPTY Terminal'),
      rows: [
        [mod + 'J', zh ? '展开 / 收起内嵌终端' : 'Toggle terminal drawer'],
        [mod + 'F', zh ? '终端输出内联搜索高亮' : 'Search terminal output'],
        ['Enter / Shift+Enter', zh ? '切换上 / 下匹配' : 'Next / prev match'],
        [modShift + 'C', zh ? '复制选中或全部输出' : 'Copy selection / all'],
        ['鼠标右键', zh ? '有选区复制，无选区粘贴' : 'Right-click copy / paste'],
      ],
    },
  ];
  if (!ov) {
    ov = document.createElement('div');
    ov.id = 'shortcutsOverlay';
    ov.className = 'kbd-guide-overlay';
    ov.setAttribute('role', 'dialog');
    ov.setAttribute('aria-modal', 'true');
    ov.addEventListener('click', e => { if (e.target === ov) ov.hidden = true; });
    document.addEventListener('keydown', e => { if (e.key === 'Escape' && ov && !ov.hidden) ov.hidden = true; });
    document.body.appendChild(ov);
  }
  ov.innerHTML =
    '<div class="kbd-guide-modal">' +
      '<div class="kbd-guide-hdr">' +
        '<div><h3>' + esc(zh ? '键盘快捷键指南' : 'Keyboard Shortcuts') + '</h3>' +
        '<p>' + esc(zh ? (isMac ? '覆盖长对话检索、macOS 原生桌面操控与交互式 PTY 终端' : '覆盖长对话检索、Windows 原生桌面操控与 ConPTY 终端') : (isMac ? 'Long conversations, macOS shell, and PTY terminal' : 'Long conversations, Windows shell, and ConPTY terminal')) + '</p></div>' +
        '<button type="button" class="kbd-guide-close" aria-label="关闭">×</button>' +
      '</div>' +
      '<div class="kbd-guide-grid">' +
        sections.map(sec =>
          '<section class="kbd-guide-sec"><h4>' + esc(sec.title) + '</h4>' +
          sec.rows.map(([k, desc]) =>
            '<div class="kbd-guide-row"><span>' + esc(desc) + '</span><kbd>' + esc(k) + '</kbd></div>'
          ).join('') +
          '</section>'
        ).join('') +
      '</div>' +
    '</div>';
  ov.querySelector('.kbd-guide-close')?.addEventListener('click', () => { ov.hidden = true; });
  ov.hidden = false;
}

let unreadPresentation;
function setChatUnread(on) {
  const state = on ? lang + ':' + chatRequestActive : 'off';
  if (unreadPresentation === state) return;
  unreadPresentation = state;
  chatUnread = on;
  const btn = $('jumpLatest');
  if (btn) {
    btn.classList.toggle('show', on);
    btn.classList.toggle('is-unread', Boolean(on && chatRequestActive));
  }
  const pill = $('chatUnreadPill');
  if (pill) {
    pill.hidden = !on;
    pill.classList.toggle('is-live', Boolean(on && chatRequestActive));
    const lbl = $('chatUnreadLabel');
    if (lbl) {
      lbl.textContent = chatRequestActive
        ? (lang === 'zh' ? '有新回复 · 回到最新' : 'New output · Jump to latest')
        : (lang === 'zh' ? '回到最新回复' : 'Jump to latest');
    }
    if (!pill.dataset.bound) {
      pill.dataset.bound = '1';
      pill.addEventListener('click', () => scrollDown(true));
    }
  }
}
function removeMsg(id) {
  const el = document.getElementById(id);
  if (!el) return;
  if (el._thinkTimer) { clearInterval(el._thinkTimer); el._thinkTimer = null; }
  el.remove();
}

const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
function esc(s) {
  if (s == null) return '';
  return String(s).replace(/[&<>"']/g, ch => ESC_MAP[ch]);
}

document.addEventListener('DOMContentLoaded', () => {
  const browse = document.getElementById('browseSaved');
  if (!browse) return;
  browse.textContent = lang === 'zh' ? '全部历史' : 'All chats';
  browse.onclick = () => {
    const zh = lang === 'zh';
    const dialog = document.createElement('dialog');
    dialog.className = 'saved-browser';
    dialog.setAttribute('aria-label', browse.textContent);
    dialog.innerHTML = '<header><strong></strong><button type="button">×</button></header><section></section><p role="status"></p><button type="button"></button>';
    const close = dialog.querySelector('header button'), list = dialog.querySelector('section');
    const status = dialog.querySelector('p'), more = dialog.lastElementChild;
    dialog.querySelector('strong').textContent = browse.textContent;
    dialog.querySelector('header').prepend(window.CCodeUI.symbol('clock'));
    close.innerHTML = window.CCodeUI.icon('close');
    close.dataset.close = '';
    close.setAttribute('aria-label', zh ? '关闭' : 'Close');
    close.onclick = () => dialog.close();
    const controller = new AbortController();
    const loadedRows = [];
    let savedVirtual = null;
    const renderSavedRow = (row) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = row.title || (zh ? '未命名对话' : 'Untitled chat');
      button.title = button.textContent;
      button.onclick = () => { dialog.close(); openGlobalSearchHit(row.cid, ''); };
      return button;
    };
    dialog.onclose = () => {
      controller.abort();
      if (savedVirtual) { savedVirtual.destroy(); savedVirtual = null; }
      dialog.remove();
    };
    let cursor = null;
    more.textContent = zh ? '加载更多' : 'Load more';
    more.onclick = async () => {
      more.disabled = true;
      status.textContent = zh ? '正在加载…' : 'Loading…';
      try {
        const page = await apiJson('/api/chats/recent?limit=30' + (cursor ? '&before=' + cursor : ''), {signal:controller.signal});
        const items = Array.isArray(page.items) ? page.items : [];
        loadedRows.push(...items);
        if (window.CCodeVirtualList) {
          if (!savedVirtual) {
            savedVirtual = window.CCodeVirtualList.create({
              container: list,
              scrollContainer: list,
              items: loadedRows,
              estimateHeight: 38,
              overscan: 8,
              threshold: 40,
              keyOf: (row, idx) => row.cid || ('row:' + idx),
              renderItem: renderSavedRow,
            });
          } else {
            savedVirtual.setItems(loadedRows, { resetCache: false });
          }
        } else {
          for (const row of items) list.append(renderSavedRow(row));
        }
        cursor = page.before;
        more.hidden = !cursor;
        status.textContent = loadedRows.length ? '' : zh ? '暂无记录' : 'No chats yet';
      } catch (err) {
        status.textContent = err.message;
      } finally { more.disabled = false; }
    };
    document.body.append(dialog);
    dialog.showModal();
    more.click();
  };
});
