/* Lightweight Bilingual (ZH / EN) i18n module for Ming AgentDesk */
(function () {
  const DICT = {
    zh: {
      // Sidebar
      'cabinet.title': '内阁会议',
      'cabinet.new': '+ 开会',
      'cabinet.new_title': '新建多 Agent 内阁会议',
      'cabinet.empty': '暂无内阁会议，点右上角「+ 开会」',
      'agents.section': '单聊 Agent',
      'history.title': '历史聊天记录',
      'history.refresh_title': '刷新历史列表',
      'history.new': '+ 新建',
      'history.new_title': '新建对话',
      'history.search': '搜索历史对话…',
      'history.loading': '加载历史记录中…',
      'history.empty': '暂无历史记录',
      'history.pinned': '★ 常用置顶',
      'history.other': '其他',
      'history.archived': '已归档',
      'history.just_now': '刚刚',
      'history.min_ago': '{n}分钟前',
      'history.hour_ago': '{n}小时前',
      'history.day_ago': '{n}天前',
      'status.card_title': '当前会话状态',
      'status.connecting': '连接中',
      'status.connected': '已连接',
      'status.live': '实时连接',
      'status.running': '执行中',
      'status.sending': '发送中',
      'status.disconnected': '已断开',
      'status.reconnect': '重连',
      'status.ended': '会话已结束',
      'status.cabinet_live': '内阁在线',
      'status.cabinet_busy': '议事中',
      'action.model': '切换模型 /model',
      'action.status': '会话状态 /status',
      'action.terminal': '原生终端 ↗',
      'action.restart': '重启此会话',

      // Topbar & Views
      'drop.hint': '松开即可上传文件到工作站',
      'tab.chat': '对话',
      'tab.terminal': '终端',
      'top.notify_title': '离席消息推送开关与设置',
      'top.gpu_title': 'GPU 实时监控（打开才运行，关闭即停）',
      'top.history_title': '历史聊天记录',
      'top.theme_title': '切换深浅色主题',
      'top.lang_title': '切换中 / 英文 (Switch to English)',
      'term.label': '终端',
      'term.reconnect': '重连',
      'term.pgup': '⇞ 上翻',
      'term.pgdn': '⇟ 下翻',
      'term.enter': '回车',

      // Group Bar & Target Bar
      'group.members': '参会成员',
      'group.add_ctx': '+ 引入记录',
      'group.add_ctx_title': '从单聊聊天记录引入背景',
      'group.rename_title': '重命名内阁会议',
      'group.delete_title': '删除此内阁会议',
      'group.ctx_label': '背景记录',
      'group.responders': '本轮回答',
      'group.all': '全员',
      'group.mode_parallel': '并发 ⚡',
      'group.mode_relay': '接力 ↻',
      'group.mode_title': '切换并发讨论或接力讨论',
      'group.subtitle': '{m} 位参会 · {c} 条发言',
      'group.whisper': '内阁会议 · {members} · {mode}',
      'group.mode_parallel_txt': '并发议事',
      'group.mode_relay_txt': '接力议事',
      'group.input_ph': '向内阁成员提出议题或点名发言…',
      'group.dispatch_btn': '派发执行 ↗',

      // Composer & Progress
      'progress.processing': '正在处理…',
      'progress.stop': '停止 ^C',
      'progress.plan_title': '任务进度 {d}/{t}',
      'progress.auto_title': '正在处理 {d}/{t}',
      'progress.delivered_wait': '已送达，等待响应',
      'progress.sending': '正在发送',
      'progress.thinking': '思考中',
      'think.delivered_wait': '已送达，等待思考响应',
      'think.sending': '正在发送消息',
      'think.thinking': '思考中',
      'quick.cmd': '命令',
      'quick.sym': '符号',
      'quick.key': '按键',
      'quick.newline': '↵ 换行',
      'quick.confirm': '确认 ↵',
      'composer.quick_title': '快捷命令与控制键',
      'composer.upload_title': '上传文件（图片/文档/代码/表格/压缩包等）',
      'composer.send_ph': '发消息给 {label}…',

      // Feed & Messages
      'feed.loading': '正在读取当前会话…',
      'feed.load_more': '加载更早的记录（还有 {n} 条）',
      'feed.loading_short': '加载中…',
      'feed.copy': '复制',
      'feed.copied': '已复制 ✓',
      'feed.thinking_proc': '思考过程',
      'feed.tool_input': '参数 / 命令',
      'feed.tool_output': '输出',
      'feed.pf_steps_live': '执行步骤 {d}/{t}',
      'feed.pf_steps_done': '已完成 {d}/{t} 步骤',
      'feed.pf_tools_live': '正在执行 · 已完成 {n} 步',
      'feed.pf_tools_done': '已处理 {n} 个步骤',
      'feed.pf_think_live': '正在思考…',
      'feed.pf_think_done': '已思考过程',
      'feed.opt_delivered': '已送达',
      'feed.opt_sending': '发送中…',
      'welcome.sub': '选择一条最近对话继续，或在下方直接发送新消息',
      'welcome.recent': '最近聊天记录',
      'welcome.click_resume': '点击直接恢复',

      // Stats & Whisper
      'stat.model': '模型',
      'stat.effort': 'Effort',
      'stat.context': '上下文',
      'stat.weekly': '周额度',
      'stat.five_hour': '5小时',
      'stat.unreported': '未报告',
      'whisper.ctx': '上下文',
      'whisper.wk': '周',

      // Modals
      'modal.cancel': '取消',
      'modal.close': '关闭',
      'modal.done': '完成',
      'modal.save': '保存设置',
      'modal.dispatch_title': '派发任务给单聊 Agent 执行',
      'modal.dispatch_pick': '选择执行 Agent',
      'modal.dispatch_text': '派发内容（可按需修改）',
      'modal.dispatch_confirm': '发送并切到该 Agent 单聊',
      'modal.ctx_title': '引入单聊聊天记录作为内阁会议背景',

      // GPU Modal
      'gpu.title': 'GPU 监控',
      'gpu.connecting': '连接中…',
      'gpu.collecting': '采集中…',
      'gpu.refreshing': '刷新中…',
      'gpu.reconnecting': '重连中…',
      'gpu.refresh': '↻ 刷新',
      'gpu.summary_init': '正在连接各节点采集 GPU 状态…',
      'gpu.body_init': '正在采集节点 GPU 信息…',
      'gpu.foot_note': '仅打开弹窗时每 3 秒刷新 · 关闭后后台立即停止',
      'gpu.online_gpus': '在线 <b>{n}</b> 张卡',
      'gpu.free_gpus': '空闲 <b>{n}</b> 张',
      'gpu.my_jobs': '我的任务 <b>{n}</b>',
      'gpu.util': '算力',
      'gpu.vram': '显存',
      'gpu.idle': '空闲',
      'gpu.offline': '离线',

      // Notify Modal
      'notify.title': '消息推送通知',
      'notify.loading': '读取状态中…',
      'notify.wp_title': '浏览器 / 手机原生通知（推荐）',
      'notify.wp_sub': '零第三方、零实名，支持 Chrome 与 iPhone 主屏幕 PWA 锁屏弹窗',
      'notify.wp_enable': '开启本机通知',
      'notify.wp_disable': '取消本机订阅',
      'notify.wp_enabled_hint': '✓ 本机已订阅原生系统推送（Chrome / iPhone 锁屏均有效）',
      'notify.wp_disabled_hint': '零第三方、零实名，点右侧按钮即可接收本机系统弹窗通知',
      'notify.wp_ios_btn': '请先添加到主屏幕',
      'notify.wp_ios_guide': 'iPhone Safari 需先点底部「分享 → 添加到主屏幕」，再从桌面图标打开「Ming AgentDesk」后点击「开启本机通知」。',
      'notify.wp_unsupported': '当前浏览器不支持',
      'notify.wp_denied': '通知权限已被拦截',
      'notify.wp_denied_hint': '请在浏览器地址栏锁图标或系统通知设置中允许本网站通知后刷新。',
      'notify.devices': '已订阅设备 ({n})：{list}',
      'notify.no_devices': '当前尚未订阅任何浏览器设备',
      'notify.master_title': '总开关：开启离席推送',
      'notify.master_sub': '长任务完成、内阁议事结束、或需要你拍板确认时推送',
      'notify.away_title': '我在网页前台时不打扰',
      'notify.away_sub': '网页处于前台聚焦时自动静默；切到后台 / 锁屏 / 离开后才推送',
      'notify.min_sec_lbl': '普通回复仅在任务耗时超过（秒）时推送',
      'notify.min_sec_hint': '需要你确认权限或选选项时会无视时长立即推送；设为 20 秒可过滤日常短回复。',
      'notify.extra_summary': '可选：同时附加 Bark / 第三方通道',
      'notify.extra_channel': '附加通道',
      'notify.ch_webpush': '仅使用浏览器原生通知（默认）',
      'notify.ch_bark': '同时推送到 Bark（iPhone）',
      'notify.ch_pushplus': '同时推送到 PushPlus',
      'notify.ch_serverchan': '同时推送到 Server酱',
      'notify.ch_wecom': '同时推送到企业微信机器人',
      'notify.target_lbl': 'Token / 推送地址',
      'notify.target_ph': '粘贴你的 Token 或 URL…',
      'notify.test': '发送测试',
      'notify.testing': '发送中…',
      'notify.state_none': '点击下方「开启本机通知」即可在本机（Chrome / iPhone 主屏幕）收到弹窗',
      'notify.state_on_away': '已开启 · 当前你在网页前台（暂不打扰），切到后台/锁屏后自动推送',
      'notify.state_on_all': '已开启 · 任何状态均推送',
      'notify.state_off': '已关闭 · 不会发送推送',
      'notify.bell_on': '离席消息推送已开启（你在网页前台时不打扰，离开后自动推送）',
      'notify.bell_off': '消息推送未开启（点击设置）',

      // Agent labels/descriptions
      'agent.codex.label': 'Codex',
      'agent.codex.desc': '兵部 · OpenAI Codex',
      'agent.claude.label': 'Claude Code',
      'agent.claude.desc': '吏部 · Anthropic Claude',
      'agent.antigravity.label': 'Antigravity',
      'agent.antigravity.desc': '工部 · Gemini Agent',
      'agent.qwen.label': '本地 Qwen',
      'agent.qwen.desc': '户部 · 本地模型',

      // Categories
      'cat.科研实验': '科研实验',
      'cat.论文写作': '论文写作',
      'cat.工作台与运维': '工作台与运维',
      'cat.日常与杂项': '日常与杂项',
      'cat.研发实验': '研发实验',
      'cat.文档与写作': '文档与写作',
      'cat.工具与运维': '工具与运维',
      'cat.日常讨论': '日常讨论',
    },
    en: {
      // Sidebar
      'cabinet.title': 'Cabinet Meetings',
      'cabinet.new': '+ Meet',
      'cabinet.new_title': 'New Multi-Agent Cabinet Meeting',
      'cabinet.empty': 'No meetings yet — click "+ Meet" to start one',
      'agents.section': 'Solo Agents',
      'history.title': 'Chat History',
      'history.refresh_title': 'Refresh history',
      'history.new': '+ New',
      'history.new_title': 'New chat',
      'history.search': 'Search chat history…',
      'history.loading': 'Loading history…',
      'history.empty': 'No chat history yet',
      'history.pinned': '★ Pinned',
      'history.other': 'Other',
      'history.archived': 'Archived',
      'history.just_now': 'Just now',
      'history.min_ago': '{n}m ago',
      'history.hour_ago': '{n}h ago',
      'history.day_ago': '{n}d ago',
      'status.card_title': 'Session Status',
      'status.connecting': 'Connecting',
      'status.connected': 'Connected',
      'status.live': 'Live',
      'status.running': 'Running',
      'status.sending': 'Sending',
      'status.disconnected': 'Offline',
      'status.reconnect': 'Reconnect',
      'status.ended': 'Session ended',
      'status.cabinet_live': 'Cabinet Live',
      'status.cabinet_busy': 'In Session',
      'action.model': 'Model /model',
      'action.status': 'Status /status',
      'action.terminal': 'Terminal ↗',
      'action.restart': 'Restart Session',

      // Topbar & Views
      'drop.hint': 'Drop files to upload to workspace',
      'tab.chat': 'Chat',
      'tab.terminal': 'Terminal',
      'top.notify_title': 'Away Push Notifications',
      'top.gpu_title': 'Live GPU Monitor (on-demand only)',
      'top.history_title': 'Chat History',
      'top.theme_title': 'Toggle Light / Dark Theme',
      'top.lang_title': 'Switch Language (切换中文)',
      'term.label': 'Terminal',
      'term.reconnect': 'Reconnect',
      'term.pgup': '⇞ PgUp',
      'term.pgdn': '⇟ PgDn',
      'term.enter': 'Enter',

      // Group Bar & Target Bar
      'group.members': 'Members',
      'group.add_ctx': '+ Context',
      'group.add_ctx_title': 'Attach solo chat history as context',
      'group.rename_title': 'Rename meeting',
      'group.delete_title': 'Delete meeting',
      'group.ctx_label': 'Context',
      'group.responders': 'Responders',
      'group.all': 'All',
      'group.mode_parallel': 'Parallel ⚡',
      'group.mode_relay': 'Relay ↻',
      'group.mode_title': 'Toggle Parallel or Relay discussion mode',
      'group.subtitle': '{m} members · {c} messages',
      'group.whisper': 'Cabinet · {members} · {mode}',
      'group.mode_parallel_txt': 'Parallel',
      'group.mode_relay_txt': 'Relay',
      'group.input_ph': 'Ask the Cabinet or mention specific agents…',
      'group.dispatch_btn': 'Dispatch ↗',

      // Composer & Progress
      'progress.processing': 'Processing…',
      'progress.stop': 'Stop ^C',
      'progress.plan_title': 'Progress {d}/{t}',
      'progress.auto_title': 'Working {d}/{t}',
      'progress.delivered_wait': 'Delivered, waiting',
      'progress.sending': 'Sending',
      'progress.thinking': 'Thinking',
      'think.delivered_wait': 'Delivered, waiting for reply',
      'think.sending': 'Sending message',
      'think.thinking': 'Thinking',
      'quick.cmd': 'Cmds',
      'quick.sym': 'Syms',
      'quick.key': 'Keys',
      'quick.newline': '↵ Newline',
      'quick.confirm': 'Enter ↵',
      'composer.quick_title': 'Quick commands & control keys',
      'composer.upload_title': 'Upload files (images, docs, code, archives)',
      'composer.send_ph': 'Message {label}…',

      // Feed & Messages
      'feed.loading': 'Loading current session…',
      'feed.load_more': 'Load earlier messages ({n} more)',
      'feed.loading_short': 'Loading…',
      'feed.copy': 'Copy',
      'feed.copied': 'Copied ✓',
      'feed.thinking_proc': 'Thinking',
      'feed.tool_input': 'Input / Command',
      'feed.tool_output': 'Output',
      'feed.pf_steps_live': 'Steps {d}/{t}',
      'feed.pf_steps_done': 'Completed {d}/{t} steps',
      'feed.pf_tools_live': 'Running · {n} steps done',
      'feed.pf_tools_done': 'Processed {n} steps',
      'feed.pf_think_live': 'Thinking…',
      'feed.pf_think_done': 'Thought process',
      'feed.opt_delivered': 'Delivered',
      'feed.opt_sending': 'Sending…',
      'welcome.sub': 'Pick a recent conversation below or send a new message',
      'welcome.recent': 'Recent Conversations',
      'welcome.click_resume': 'Click to resume',

      // Stats & Whisper
      'stat.model': 'Model',
      'stat.effort': 'Effort',
      'stat.context': 'Context',
      'stat.weekly': 'Weekly',
      'stat.five_hour': '5-Hour',
      'stat.unreported': 'N/A',
      'whisper.ctx': 'Ctx',
      'whisper.wk': 'Wk',

      // Modals
      'modal.cancel': 'Cancel',
      'modal.close': 'Close',
      'modal.done': 'Done',
      'modal.save': 'Save',
      'modal.dispatch_title': 'Dispatch Task to Solo Agent',
      'modal.dispatch_pick': 'Select Target Agent',
      'modal.dispatch_text': 'Task Instructions (editable)',
      'modal.dispatch_confirm': 'Send & Switch to Solo Chat',
      'modal.ctx_title': 'Attach Solo Chat History as Context',

      // GPU Modal
      'gpu.title': 'GPU Monitor',
      'gpu.connecting': 'Connecting…',
      'gpu.collecting': 'Polling…',
      'gpu.refreshing': 'Refreshing…',
      'gpu.reconnecting': 'Reconnecting…',
      'gpu.refresh': '↻ Refresh',
      'gpu.summary_init': 'Connecting to nodes to collect GPU metrics…',
      'gpu.body_init': 'Collecting GPU metrics…',
      'gpu.foot_note': 'Polls every 3s while open · stops immediately on close',
      'gpu.online_gpus': '<b>{n}</b> GPUs Online',
      'gpu.free_gpus': '<b>{n}</b> Free',
      'gpu.my_jobs': 'My Jobs <b>{n}</b>',
      'gpu.util': 'Util',
      'gpu.vram': 'VRAM',
      'gpu.idle': 'Idle',
      'gpu.offline': 'Offline',

      // Notify Modal
      'notify.title': 'Push Notifications',
      'notify.loading': 'Loading status…',
      'notify.wp_title': 'Native Browser / Mobile Push (Recommended)',
      'notify.wp_sub': 'Zero third-party apps — supports Chrome & iOS Home Screen PWA lock-screen alerts',
      'notify.wp_enable': 'Enable Push',
      'notify.wp_disable': 'Unsubscribe',
      'notify.wp_enabled_hint': '✓ Subscribed on this device (Chrome & iOS lock-screen ready)',
      'notify.wp_disabled_hint': 'Click the button to receive native OS push notifications on this device',
      'notify.wp_ios_btn': 'Add to Home Screen First',
      'notify.wp_ios_guide': 'On iPhone Safari, tap Share → Add to Home Screen, open "Ming AgentDesk" from Home Screen, then tap "Enable Push".',
      'notify.wp_unsupported': 'Unsupported Browser',
      'notify.wp_denied': 'Permission Blocked',
      'notify.wp_denied_hint': 'Allow notifications for this site in browser/OS settings, then reload.',
      'notify.devices': 'Subscribed devices ({n}): {list}',
      'notify.no_devices': 'No browser devices subscribed yet',
      'notify.master_title': 'Master Switch: Away Notifications',
      'notify.master_sub': 'Notify when long tasks finish, Cabinet rounds complete, or approval is needed',
      'notify.away_title': 'Mute While Viewing Page',
      'notify.away_sub': 'Silent when this tab is focused; pushes automatically when backgrounded or locked',
      'notify.min_sec_lbl': 'Only notify normal replies after task exceeds (seconds)',
      'notify.min_sec_hint': 'Approval/permission prompts always notify immediately; 20s filters short replies.',
      'notify.extra_summary': 'Optional: Also forward to Bark / Webhook channels',
      'notify.extra_channel': 'Extra Channel',
      'notify.ch_webpush': 'Native Browser Push Only (Default)',
      'notify.ch_bark': 'Also push to Bark (iPhone)',
      'notify.ch_pushplus': 'Also push to PushPlus',
      'notify.ch_serverchan': 'Also push to ServerChan',
      'notify.ch_wecom': 'Also push to WeCom Webhook',
      'notify.target_lbl': 'Token / Webhook URL',
      'notify.target_ph': 'Paste your token or webhook URL…',
      'notify.test': 'Send Test',
      'notify.testing': 'Sending…',
      'notify.state_none': 'Click "Enable Push" below to receive native alerts on Chrome or iOS PWA',
      'notify.state_on_away': 'Active · Muted while you are on this tab; pushes automatically when away/locked',
      'notify.state_on_all': 'Active · Pushes in all states',
      'notify.state_off': 'Off · Push notifications disabled',
      'notify.bell_on': 'Away push notifications ON (muted while active, pushes when away)',
      'notify.bell_off': 'Push notifications OFF (click to configure)',

      // Agent labels/descriptions
      'agent.codex.label': 'Codex',
      'agent.codex.desc': 'War · OpenAI Codex',
      'agent.claude.label': 'Claude Code',
      'agent.claude.desc': 'Personnel · Anthropic Claude',
      'agent.antigravity.label': 'Antigravity',
      'agent.antigravity.desc': 'Works · Gemini Agent',
      'agent.qwen.label': 'Local Qwen',
      'agent.qwen.desc': 'Revenue · Local LLM',

      // Categories
      'cat.科研实验': 'Experiments',
      'cat.论文写作': 'Papers & Writing',
      'cat.工作台与运维': 'Desk & Ops',
      'cat.日常与杂项': 'General',
      'cat.研发实验': 'Experiments',
      'cat.文档与写作': 'Docs & Writing',
      'cat.工具与运维': 'Tools & Ops',
      'cat.日常讨论': 'General',
    },
  };

  function detectDefaultLang() {
    const saved = localStorage.getItem('desk.lang');
    if (saved === 'zh' || saved === 'en') return saved;
    const nav = (navigator.language || 'en').toLowerCase();
    return nav.startsWith('zh') ? 'zh' : 'en';
  }

  let currentLang = detectDefaultLang();

  function t(key, vars) {
    const pack = DICT[currentLang] || DICT.zh;
    let out = pack[key] ?? DICT.zh[key] ?? key;
    if (vars && typeof vars === 'object') {
      for (const [k, v] of Object.entries(vars)) {
        out = out.replaceAll('{' + k + '}', String(v ?? ''));
      }
    }
    return out;
  }

  function applyStaticI18n() {
    document.documentElement.lang = currentLang === 'en' ? 'en' : 'zh-CN';
    document.querySelectorAll('[data-i18n]').forEach(el => {
      el.textContent = t(el.dataset.i18n);
    });
    document.querySelectorAll('[data-i18n-ph]').forEach(el => {
      el.placeholder = t(el.dataset.i18nPh);
    });
    document.querySelectorAll('[data-i18n-title]').forEach(el => {
      el.title = t(el.dataset.i18nTitle);
    });
    const nextLabel = currentLang === 'zh' ? 'EN' : '中';
    const b1 = document.getElementById('langBtn');
    const b2 = document.getElementById('drawerLangBtn');
    if (b1) {
      b1.textContent = nextLabel;
      b1.title = t('top.lang_title');
    }
    if (b2) {
      b2.textContent = nextLabel;
      b2.title = t('top.lang_title');
    }
  }

  window.DeskI18n = {
    get lang() { return currentLang; },
    t,
    applyStaticI18n,
    setLang(next) {
      currentLang = next === 'en' ? 'en' : 'zh';
      localStorage.setItem('desk.lang', currentLang);
      applyStaticI18n();
      window.dispatchEvent(new CustomEvent('desk:langchange', { detail: { lang: currentLang } }));
    },
    toggle() {
      this.setLang(currentLang === 'zh' ? 'en' : 'zh');
    },
  };
})();
