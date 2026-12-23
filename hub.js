/* Assistant hub UI — 总览 / 实验 / 待决 / 投稿 / 台账 / 文献 / 周报.
   Every view reads server caches only; the scheduler on the server does the slow work. */
'use strict';

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const pad = n => String(n).padStart(2, '0');
const isMobile = () => matchMedia('(max-width: 900px)').matches;
const STATUS = { running: '运行中', stalled: '可能卡住', waiting: '等待中', done: '已完成', failed: '失败', stopped: '已停止', idle: '空闲',
  open: '待决', answered: '已回复', dismissed: '已忽略', superseded: '已过期', active: '进行', };
const TABS = [
  ['overview', '总览', '◎'], ['exp', '实验', '⌁'], ['inbox', '待你拍板', '✋'], ['subs', '投稿', '✎'],
  ['ledger', '授权台账', '☰'], ['lit', '文献雷达', '✦'], ['report', '导师周报', '✉'],
];
const state = { tab: 'overview', ov: null, expFilter: 'active', ledgerQ: '', cache: {} };

function ago(ts) {
  if (!ts) return '—';
  const s = Date.now() / 1000 - ts;
  if (s < 60) return '刚刚';
  if (s < 3600) return `${Math.round(s / 60)} 分钟前`;
  if (s < 86400) return `${Math.round(s / 3600)} 小时前`;
  return `${Math.round(s / 86400)} 天前`;
}
function dur(sec) {
  if (sec < 3600) return `${Math.round(sec / 60)} 分`;
  if (sec < 86400) return `${(sec / 3600).toFixed(1)} 小时`;
  return `${(sec / 86400).toFixed(1)} 天`;
}
const pill = (st, label) => `<span class="pill s-${esc(st)}">${esc(label || STATUS[st] || st)}</span>`;

async function api(method, url, body) {
  const r = await fetch(url, { method, credentials: 'same-origin', headers: body ? { 'Content-Type': 'application/json' } : undefined, body: body ? JSON.stringify(body) : undefined });
  if (!r.ok) throw new Error((await r.text()) || r.statusText);
  return r.json();
}
let toastT;
function toast(msg) { const t = $('#toast'); t.textContent = msg; t.hidden = false; clearTimeout(toastT); toastT = setTimeout(() => { t.hidden = true; }, 2400); }

/* ---------------- shell ---------------- */
function badges() {
  const ov = state.ov;
  if (!ov) return {};
  const c = ov.experiments.counts;
  return { inbox: ov.inboxCount, exp: c.running + c.stalled, lit: ov.litNew };
}
function renderNav() {
  const b = badges();
  const hot = { inbox: b.inbox > 0, exp: (state.ov?.experiments.counts.stalled || 0) > 0 };
  $('#hubNav').innerHTML = TABS.map(([k, n, ic]) => `<button type="button" data-tab="${k}" aria-current="${k === state.tab}">
    <span class="ic">${ic}</span>${n}${b[k] ? `<span class="badge${hot[k] ? ' hot' : ''}">${b[k]}</span>` : ''}</button>`).join('');
  $('#tabsM').innerHTML = TABS.map(([k, n]) => `<button type="button" data-tab="${k}" aria-selected="${k === state.tab}">${n}${b[k] ? `<span class="n">${b[k]}</span>` : ''}</button>`).join('');
  $('#pageTitle').textContent = TABS.find(t => t[0] === state.tab)[1];
  const cur = $('#tabsM [aria-selected="true"]');
  cur?.scrollIntoView({ inline: 'nearest', block: 'nearest' });
}
function renderSideExtras() {
  const ov = state.ov;
  if (!ov) return;
  const a = ov.away;
  $('#awayBox').innerHTML = a.away
    ? `<div class="away-on">● 外出中</div><div class="muted">${esc(a.label || '')}${a.until ? ` · 至 ${new Date(a.until * 1000).toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })}` : ''}</div>
       <div class="muted">"任务完成"类推送每 2 小时汇总一次；待你拍板、日程提醒照常即时推送。</div>
       ${a.source === 'manual' ? '<div class="away-btns"><button type="button" data-away="off">结束外出</button></div>' : '<div class="muted">由日程自动开启（标题含"外出 / ✈"）</div>'}`
    : `<div class="muted">在电脑前。外出时把零碎推送合并，每 2 小时一条。日程标题含"外出 / ✈"会自动开启。</div>
       <div class="away-btns"><button type="button" data-away="2">外出 2 小时</button><button type="button" data-away="6">6 小时</button><button type="button" data-away="0">直到关闭</button></div>`;
  const names = { experiments: '实验扫描', literature: '文献抓取', digest: '外出汇总' };
  $('#jobs').innerHTML = Object.entries(ov.jobs).map(([k, j]) =>
    `<div class="j"><b>${names[k] || k}</b><span class="${j.lastErr ? 'err' : ''}" title="${esc(j.lastErr || '')}">${j.running ? '运行中…' : j.lastErr ? '失败' : j.lastOk ? ago(j.lastOk) : '等待首次'}</span></div>`).join('');
}
async function loadOverview() {
  try { state.ov = await api('GET', '/api/hub/overview'); } catch (_) { return; }
  renderNav();
  renderSideExtras();
  if (state.tab === 'overview') renderOverview();
}

/* ---------------- 总览 ---------------- */
function renderOverview() {
  const ov = state.ov;
  if (!ov) { $('#view').innerHTML = '<div class="empty">加载中…</div>'; return; }
  const c = ov.experiments.counts;
  const inbox = ov.inbox.map(it => `<div class="ov-row" data-go="inbox">${pill('open', it.kind === 'alert' ? '需处理' : '待决')}
      <span class="n"><b>${esc(it.label.split('·').pop().trim())}</b>　${esc(it.question)}</span><span class="m">${ago(it.ts)}</span></div>`).join('')
    || '<div class="empty">没有等你决定的事</div>';
  const exps = ov.experiments.active.map(e => {
    const st = e.state || {};
    const prog = 'done' in st ? `${st.done}${st.total ? '/' + st.total : ''}` : `${e.nproc} 进程`;
    return `<div class="ov-row" data-go="exp">${pill(e.status)}<span class="n">${esc(e.name)}</span><span class="m">${esc(e.host)} · ${prog}</span></div>`;
  }).join('') || '<div class="empty">当前没有在跑的实验</div>';
  const subs = Object.entries(ov.subs || {}).filter(([, r]) => r.stage || r.deadline).map(([pid, r]) => {
    const d = r.deadline ? Math.round((new Date(r.deadline) - new Date(new Date().toDateString())) / 864e5) : null;
    return `<div class="ov-row" data-go="subs"><span class="pill">${esc(r.stage || '—')}</span><span class="n"><b>${esc(pid)}</b>　${esc(r.next || '')}</span><span class="m">${d != null ? (d >= 0 ? `截稿 ${d} 天` : '已过截稿') : ''}</span></div>`;
  }).join('') || '<div class="empty">还没设置投稿状态，去「投稿」页填一下阶段和截稿日</div>';
  const lit = ov.litTop.map(it => `<div class="ov-row" data-go="lit"><span class="rel">${esc(it.related[0] || 'NEW')}</span><span class="n">${esc(it.title)}</span><span class="m">${esc(it.published.slice(5))}</span></div>`).join('')
    || '<div class="empty">暂无新文献</div>';
  const hostWarn = Object.entries(ov.experiments.hosts).filter(([, h]) => !h.ok).map(([n, h]) => `${n}：${h.err || '无法连接'}`);
  $('#view').innerHTML = `
    <div class="grid g4">
      <div class="card kpi ${ov.inboxCount ? 'hot' : ''}" data-go="inbox"><b>${ov.inboxCount}</b><span>待你拍板</span></div>
      <div class="card kpi ${c.running ? 'hot' : ''}" data-go="exp"><b>${c.running}</b><span>实验运行中</span></div>
      <div class="card kpi ${c.stalled + c.failed ? 'warn' : ''}" data-go="exp"><b>${c.stalled + c.failed}</b><span>卡住 / 失败</span></div>
      <div class="card kpi" data-go="exp"><b>${c.done24}</b><span>24 小时内完成</span></div>
    </div>
    ${hostWarn.length ? `<div class="card" style="margin-top:14px;border-color:rgba(225,29,72,.4)"><span class="muted">服务器连接异常：</span>${hostWarn.map(esc).join('；')}</div>` : ''}
    <div class="grid g2" style="margin-top:14px">
      <div class="card"><div class="card-h"><span class="card-t">待你拍板</span><a data-go="inbox">全部</a></div>${inbox}</div>
      <div class="card"><div class="card-h"><span class="card-t">实验</span><a data-go="exp">看板</a></div>${exps}
        <div class="muted" style="font-size:12px;margin-top:8px">更新于 ${ago(ov.experiments.updated)} · 每 3 分钟自动扫描</div></div>
      <div class="card"><div class="card-h"><span class="card-t">投稿</span><a data-go="subs">管理</a></div>${subs}</div>
      <div class="card"><div class="card-h"><span class="card-t">新文献 ${ov.litNew ? `<span class="mono">${ov.litNew}</span>` : ''}</span><a data-go="lit">雷达</a></div>${lit}</div>
    </div>`;
}

/* ---------------- 实验 ---------------- */
async function renderExp() {
  const d = await api('GET', '/api/hub/experiments');
  const hosts = Object.entries(d.hosts || {});
  const hostsHtml = hosts.map(([n, h]) => `<div class="host">
      <div class="host-h"><span class="host-n">${esc(n)}</span><span class="host-m ${h.ok ? '' : 'err'}">${h.ok ? `${ago(h.ts)} · 扫描 ${h.took ?? '?'}s${h.via ? ' · 经 ' + esc(h.via) : ''}` : esc(h.err || '离线') + (h.staleSince ? ' · 显示上次结果' : '')}</span></div>
      <div class="gpus">${(h.gpus || []).map(g => `<div class="gpu"><span>GPU${g.i}</span>
        <span style="display:flex;flex-direction:column;gap:3px"><span class="gbar"><i style="width:${g.util}%"></i></span><span class="gbar"><i class="mem" style="width:${Math.round(g.mem / g.total * 100)}%"></i></span></span>
        <span>${g.util}% · ${(g.mem / 1024).toFixed(0)}/${(g.total / 1024).toFixed(0)}G</span></div>`).join('') || '<span class="muted">无 GPU 信息</span>'}</div></div>`).join('');
  let rows = [];
  hosts.forEach(([n, h]) => (h.experiments || []).forEach(e => rows.push({ ...e, host: n })));
  const groups = { active: ['running', 'stalled', 'failed'], done: ['done'], waiting: ['waiting', 'idle', 'stopped'], all: null };
  const counts = Object.fromEntries(Object.entries(groups).map(([k, v]) => [k, v ? rows.filter(r => v.includes(r.status)).length : rows.length]));
  const sel = groups[state.expFilter];
  if (sel) rows = rows.filter(r => sel.includes(r.status));
  const names = { active: '进行中', done: '近 3 天完成', waiting: '等待 / 已停', all: '全部' };
  const list = rows.map(e => {
    const st = e.state || {};
    const hasProg = st.total && 'done' in st;
    const pct = hasProg ? Math.min(100, Math.round(st.done / st.total * 100)) : null;
    const prog = 'done' in st ? `完成 ${st.done}${st.total ? '/' + st.total : ''}` : e.jobDone ? `完成标记 ${e.jobDone}` : '';
    return `<div class="exp st-${e.status}">
      <div><div class="exp-n">${esc(e.name)}</div>
        <div class="exp-m"><span>${esc(e.host)}</span>${e.nproc ? `<span>${e.nproc} 进程 · 最长 ${dur(e.oldestProcAge)}</span>` : ''}${e.gpuMiB ? `<span>${(e.gpuMiB / 1024).toFixed(1)}G 显存</span>` : ''}
        ${prog ? `<span>${prog}</span>` : ''}${st.failed ? `<span style="color:#e11d48">失败 ${st.failed}</span>` : ''}${st.running != null ? `<span>运行槽 ${st.running}</span>` : ''}<span>最近写入 ${ago(e.last)}</span></div></div>
      <div class="exp-r">${pill(e.status)}${pct != null ? `<span class="prog" title="${pct}%"><i style="width:${pct}%"></i></span>` : ''}</div>
      <details><summary>详情</summary><pre>${esc(e.path)}${st.file ? '\n状态文件：' + st.file : ''}${e.markers?.length ? '\n标记：' + e.markers.join(', ') : ''}${(e.procs || []).map(p => `\nPID ${p.pid} · ${dur(p.age)}${p.gpu ? ' · ' + p.gpu + 'MiB' : ''}\n  ${p.cmd}`).join('')}</pre></details>
    </div>`;
  }).join('') || `<div class="empty">${state.expFilter === 'active' ? '当前没有在跑的实验' : '没有记录'}</div>`;
  $('#view').innerHTML = `<div class="hosts">${hostsHtml || '<div class="empty">首次扫描中，约 30 秒…</div>'}</div>
    <div class="filters">${Object.keys(groups).map(k => `<button type="button" data-ef="${k}" aria-pressed="${k === state.expFilter}">${names[k]} ${counts[k]}</button>`).join('')}</div>
    <div class="exp-list">${list}</div>
    <p class="tip" style="margin-top:14px">只读扫描 <code>.env</code> 中 <code>DESK_HUB_HOSTS</code> 配置的远端实验节点（最低优先级，不影响训练）。状态变成"已完成 / 失败 / 卡住"时自动推送并记入今日动态。</p>`;
}

/* ---------------- 待你拍板 ---------------- */
async function renderInbox() {
  const d = await api('GET', '/api/hub/inbox');
  const card = it => {
    const open = it.status === 'open';
    const quick = it.options?.length ? it.options : ['同意，按你说的做', '先不做', '说说理由再定'];
    return `<div class="ibx ${open ? 'open' : ''}" data-iid="${it.id}">
      <div class="ibx-h"><span class="ibx-a">${esc(it.label)}</span>${pill(it.status, it.kind === 'alert' && open ? '需处理' : null)}${open && it.how === 'guess' ? '<span class="infer" title="按关键词自动识别，可能误报">自动识别</span>' : ''}<span class="muted" style="font-size:12px">${esc(it.session)}</span><span class="ibx-t">${ago(it.ts)}</span></div>
      <div class="ibx-q">${esc(it.question)}</div>
      ${it.snippet ? `<div class="ibx-s">${esc(it.snippet)}</div><button type="button" class="link" data-more>展开上下文</button>` : ''}
      ${open ? `${it.kind === 'alert' ? '<div class="tip">这是终端里的确认框（如权限请求），需要到对话页的终端里处理；也可以直接回一句话。</div>' : ''}
        <div class="ibx-quick">${quick.map(q => `<button type="button" data-quick="${esc(q)}">${esc(q)}</button>`).join('')}</div>
        <div class="ibx-reply"><textarea rows="2" placeholder="回复 ${esc(it.label.split('·').pop().trim())}，会直接发进它的对话（忙时自动排队）"></textarea><button class="btn primary" type="button" data-send>发送</button></div>
        <div class="ibx-foot"><a class="link" href="/">打开对话</a><button type="button" class="link" data-dismiss>不用处理</button>${it.how === 'guess' ? '<button type="button" class="link" data-false title="这条不是在问你，帮助改进识别">这不是问题</button>' : ''}</div>`
        : it.reply ? `<div class="tip">你的回复：${esc(it.reply)}</div>` : ''}
    </div>`;
  };
  $('#view').innerHTML = `
    <div class="exp-list">${d.open.map(card).join('') || '<div class="card"><div class="empty">没有等你决定的事。Agent 回复里出现"是否 / 要不要 / 需要你确认"等问题时，会自动收进这里并推送到手机。</div></div>'}</div>
    ${d.closed.length ? `<div class="sec-h">最近处理 <span class="n">${d.closed.length}</span></div><div class="exp-list">${d.closed.slice(0, 12).map(card).join('')}</div>` : ''}`;
}

/* ---------------- 投稿 ---------------- */
function venueBlock(r) {
  const v = r.venueInfo;
  if (!v) return '<div class="vi vi-empty">在下面填期刊简称（如 TBME、TNNLS、JBHI、BSPC），自动补全全称、投稿系统和作者须知。</div>';
  const links = [];
  if (v.submit) links.push(`<a class="vbtn primary" href="${esc(v.submit)}" target="_blank" rel="noopener">查看稿件状态 ↗</a>`);
  if (v.authors) links.push(`<a class="vbtn" href="${esc(v.authors)}" target="_blank" rel="noopener">作者须知 ↗</a>`);
  if (!v.submit && v.key !== 'THESIS') links.push(`<a class="vbtn" href="${esc(v.searchSubmit)}" target="_blank" rel="noopener">搜投稿系统 ↗</a>`);
  return `<div class="vi">
    <div class="vi-h"><span class="vi-k">${esc(v.key)}</span><span class="vi-f">${esc(v.full || '未识别的期刊，已尝试联网补全')}</span></div>
    <div class="vi-m">${[v.publisher, v.system, v.issn ? 'ISSN ' + v.issn : ''].filter(Boolean).map(esc).join(' · ')}${v.submitCustom ? ' · <span class="muted">投稿链接为你设置的</span>' : ''}</div>
    <div class="vi-l">${links.join('')}</div>
    ${!v.submit && v.key !== 'THESIS' ? '<div class="vi-tip">这个期刊的投稿系统地址我没能确认，第一次登录后把地址栏网址贴到下方「投稿系统链接」，以后一点直达。</div>' : ''}
  </div>`;
}
async function renderSubs() {
  const d = await api('GET', '/api/hub/submissions');
  const today = new Date(new Date().toDateString());
  $('#view').innerHTML = `<div class="exp-list">${d.rows.map(r => {
    const idx = d.stages.indexOf(r.stage);
    const days = r.deadline ? Math.round((new Date(r.deadline) - today) / 864e5) : null;
    const needUrl = r.venueInfo && !r.venueInfo.submit && r.venueInfo.key !== 'THESIS';
    return `<div class="sub" data-pid="${esc(r.id)}">
      <div><div class="sub-n">${esc(r.name || r.id)}</div><div class="sub-t">${esc(r.title || '')}</div>
        <div class="sub-m"><span>${esc(r.version || '')}</span>${r.score != null ? `<span>Four-Review ${r.score}${r.rounds ? ` · ${r.rounds} 轮` : ''}</span>` : ''}${r.msid ? `<span>稿件号 ${esc(r.msid)}</span>` : ''}</div>
        ${days != null ? `<div class="sub-dl ${days <= 7 ? 'hot' : ''}">截稿 ${esc(r.deadline)} · ${days >= 0 ? `还有 ${days} 天` : `已过 ${-days} 天`}</div>` : ''}
        ${venueBlock(r)}</div>
      <div><div class="stages">${d.stages.map((s, i) => `<button type="button" data-stage="${esc(s)}" class="${i === idx ? 'cur' : idx >= 0 && i < idx && i < 8 ? 'past' : ''}">${esc(s)}</button>`).join('')}</div>
        <div class="sub-f"><input data-k="venue" value="${esc(r.venue || '')}" placeholder="期刊简称，如 TBME"><input data-k="msid" value="${esc(r.msid || '')}" placeholder="稿件编号（可选）"></div>
        <div class="sub-f" style="margin-top:8px"><input data-k="next" value="${esc(r.next)}" placeholder="下一步要做什么（回车保存）"><input data-k="deadline" type="date" value="${esc(r.deadline || '')}" title="截稿 / 返修截止日：自动在日程里建截稿事件"></div>
        ${needUrl || r.venueInfo?.submitCustom ? `<div class="sub-f" style="margin-top:8px;grid-template-columns:1fr"><input data-k="submitUrl" value="${esc(r.venueInfo?.submitCustom ? r.venueInfo.submit : '')}" placeholder="投稿系统链接（登录后地址栏的网址，贴一次即可）"></div>` : ''}</div>
    </div>`;
  }).join('') || '<div class="empty">论文库里还没有论文</div>'}</div>
  <p class="tip" style="margin-top:14px">填期刊简称就自动补全；稿件状态要登录投稿系统才能看到（我不保存你的账号），点「查看稿件状态」直达登录页，看完在上面点一下阶段即可。截稿 / 返修截止日会自动进日程，前一天 15:00 提醒。</p>`;
}

/* ---------------- 授权台账 ---------------- */
async function renderLedger() {
  const d = await api('GET', '/api/hub/ledger?q=' + encodeURIComponent(state.ledgerQ));
  const rows = d.rows.slice(0, 120).map(r => `<div class="led">
      <div class="led-h"><span class="led-d">${esc(r.date)}${r.time ? ' ' + esc(r.time) : ''}</span>
        ${r.live ? `${pill(r.live.status)}<span class="infer">${esc(r.live.host)} 实时</span>` : `${pill(r.status === 'active' ? 'idle' : r.status, { active: '进行（推断）', done: '完成（推断）', stopped: '已停（推断）' }[r.status])}`}
        ${r.quote ? `<span class="led-q">${esc(r.quote)}</span>` : ''}</div>
      ${r.paths.length ? `<div class="led-paths">${r.paths.map(p => `<code>${esc(p)}</code>`).join('')}</div>` : ''}
      <details><summary>${esc(r.title)}</summary><pre>${esc(r.text)}</pre></details></div>`).join('');
  $('#view').innerHTML = `<div class="searchbar"><input id="ledgerQ" type="search" placeholder="搜实验名、日期、关键词（如 baseline、gpu-node-1、ablation）" value="${esc(state.ledgerQ)}"></div>
    <div class="tip" style="margin-bottom:10px">来自项目 AGENTS.md 的 ${d.total} 条授权记录。能对上实验看板的显示实时状态，其余按文字推断。</div>
    <div class="exp-list">${rows || '<div class="empty">没有匹配的记录</div>'}</div>`;
  const inp = $('#ledgerQ');
  let t;
  inp.oninput = () => { clearTimeout(t); t = setTimeout(() => { state.ledgerQ = inp.value.trim(); renderLedger().then(() => { const i = $('#ledgerQ'); i.focus(); i.setSelectionRange(i.value.length, i.value.length); }); }, 300); };
}

/* ---------------- 文献雷达 ---------------- */
async function renderLit() {
  const d = await api('GET', '/api/hub/literature');
  const items = (d.items || []).slice(0, 80);
  const list = items.map(it => `<div class="lit ${it.read ? '' : 'new'}">
      <a class="lit-t" href="${esc(it.url)}" target="_blank" rel="noopener">${esc(it.title)}</a>
      <div class="lit-m"><span>${esc(it.published)}</span><span>${esc(it.authors.slice(0, 3).join(', '))}${it.nAuthors > 3 ? ' 等' : ''}</span>
        ${it.related.map(r => `<span class="rel">↔ ${esc(r)}</span>`).join('')}<span class="score">相关度 ${it.score}</span></div>
      <details><summary class="link">摘要</summary><div class="lit-s">${esc(it.summary)}</div></details></div>`).join('');
  $('#view').innerHTML = `<div class="report-bar"><button class="btn" type="button" data-lit="read">全部标为已读</button><button class="btn" type="button" data-lit="refresh">立即抓取</button>
      <span class="tip">arXiv：imagined / covert / inner speech、speech decoding、phoneme decoding × EEG/MEG/ECoG，每 2 天一次（不耗 token）。${d.fetched ? '上次 ' + ago(d.fetched) : (d.job?.running ? '抓取中…' : '首次抓取约 1 分钟后')}${d.job?.lastErr ? ' · 失败：' + esc(d.job.lastErr) : ''}</span></div>
    <div class="exp-list">${list || '<div class="empty">还没有抓到文献</div>'}</div>`;
}

/* ---------------- 导师周报 ---------------- */
async function renderReport() {
  const d = await api('GET', '/api/hub/report');
  $('#view').innerHTML = `<div class="report-bar"><button class="btn primary" type="button" id="copyRep">复制</button>
      <span class="tip">自动汇总本周实验记录、完成项、在跑实验、投稿和下周安排（不含"生活"类）。想要英文邮件：在任意 Agent 对话输入 <code>#导师周报</code>。</span></div>
    <div class="report"><pre id="repText">${esc(d.text)}</pre></div>`;
  $('#copyRep').onclick = async () => { try { await navigator.clipboard.writeText(d.text); toast('已复制'); } catch (_) { toast('复制失败，请手动选择'); } };
}

/* ---------------- routing ---------------- */
const RENDER = { overview: async () => renderOverview(), exp: renderExp, inbox: renderInbox, subs: renderSubs, ledger: renderLedger, lit: renderLit, report: renderReport };
async function show(tab, { keepScroll = false } = {}) {
  state.tab = RENDER[tab] ? tab : 'overview';
  if (location.hash.slice(1) !== state.tab) history.replaceState(null, '', '#' + state.tab);
  renderNav();
  const v = $('#view');
  const st = v.scrollTop;
  try { await RENDER[state.tab](); } catch (err) { v.innerHTML = `<div class="card"><div class="empty">加载失败：${esc(err.message)}</div></div>`; }
  if (keepScroll) v.scrollTop = st; else v.scrollTop = 0;
  if (isMobile()) openSide(false);
}
function openSide(o) { $('#side').classList.toggle('open', o); $('#scrim').hidden = !o; }

function bind() {
  document.addEventListener('click', async e => {
    const t = e.target.closest('[data-tab]');
    if (t) { show(t.dataset.tab); return; }
    const g = e.target.closest('[data-go]');
    if (g) { show(g.dataset.go); return; }
    const ef = e.target.closest('[data-ef]');
    if (ef) { state.expFilter = ef.dataset.ef; renderExp(); return; }
    const aw = e.target.closest('[data-away]');
    if (aw) {
      const v = aw.dataset.away;
      await api('POST', '/api/hub/away', v === 'off' ? { on: false } : { on: true, hours: Number(v) || null });
      toast(v === 'off' ? '已结束外出，积压的推送马上汇总发出' : '已开启外出模式');
      loadOverview();
      return;
    }
    const ibx = e.target.closest('[data-iid]');
    if (ibx) {
      const iid = ibx.dataset.iid;
      if (e.target.matches('[data-more]')) { ibx.querySelector('.ibx-s').classList.toggle('full'); e.target.textContent = ibx.querySelector('.ibx-s.full') ? '收起' : '展开上下文'; return; }
      if (e.target.matches('[data-quick]')) { ibx.querySelector('textarea').value = e.target.dataset.quick; ibx.querySelector('textarea').focus(); return; }
      if (e.target.matches('[data-false]')) { await api('POST', `/api/hub/inbox/${iid}/false`, {}); toast('已记录为误报，谢谢'); renderInbox(); loadOverview(); return; }
      if (e.target.matches('[data-dismiss]')) { await api('POST', `/api/hub/inbox/${iid}/dismiss`, {}); toast('已忽略'); renderInbox(); loadOverview(); return; }
      if (e.target.matches('[data-send]')) {
        const text = ibx.querySelector('textarea').value.trim();
        if (!text) { ibx.querySelector('textarea').focus(); return; }
        e.target.disabled = true;
        try {
          const r = await api('POST', `/api/hub/inbox/${iid}/reply`, { text });
          toast(r.delivery === 'queued' ? '已排队，Agent 忙完会收到' : '已发送给 Agent');
          renderInbox(); loadOverview();
        } catch (err) { toast('发送失败：' + err.message); e.target.disabled = false; }
        return;
      }
    }
    const sub = e.target.closest('[data-pid]');
    if (sub && e.target.matches('[data-stage]')) {
      await api('PATCH', `/api/hub/submissions/${encodeURIComponent(sub.dataset.pid)}`, { stage: e.target.dataset.stage });
      toast(`${sub.dataset.pid} → ${e.target.dataset.stage}`); renderSubs(); loadOverview(); return;
    }
    const lit = e.target.closest('[data-lit]');
    if (lit) {
      await api('POST', '/api/hub/literature', lit.dataset.lit === 'refresh' ? { action: 'refresh' } : {});
      toast(lit.dataset.lit === 'refresh' ? '已排队抓取，约 1 分钟' : '已全部标为已读');
      setTimeout(() => renderLit(), lit.dataset.lit === 'refresh' ? 15000 : 0); loadOverview(); return;
    }
  });
  // submissions: save text fields on change / enter
  document.addEventListener('change', async e => {
    const inp = e.target.closest('.sub [data-k]');
    if (!inp) return;
    const pid = inp.closest('[data-pid]').dataset.pid;
    try { await api('PATCH', `/api/hub/submissions/${encodeURIComponent(pid)}`, { [inp.dataset.k]: inp.value }); toast('已保存'); if (['deadline', 'venue', 'submitUrl', 'msid'].includes(inp.dataset.k)) renderSubs(); loadOverview(); }
    catch (err) { toast('保存失败：' + err.message); }
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Enter' && e.target.matches('.sub input[data-k]')) e.target.blur();
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && e.target.matches('.ibx textarea')) e.target.closest('.ibx').querySelector('[data-send]').click();
  });
  $('#menuBtn').onclick = () => openSide(true);
  $('#closeSide').onclick = () => openSide(false);
  $('#scrim').onclick = () => openSide(false);
  $('#refreshBtn').onclick = async () => {
    if (state.tab === 'exp' || state.tab === 'overview') { await api('POST', '/api/hub/experiments', {}); toast('已触发扫描，约 20 秒后更新'); setTimeout(() => { loadOverview(); if (state.tab === 'exp') renderExp(); }, 20000); }
    else if (state.tab === 'lit') { await api('POST', '/api/hub/literature', { action: 'refresh' }); toast('已排队抓取'); }
    else show(state.tab, { keepScroll: true });
  };
  $('#themeBtn').onclick = () => {
    const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem('desk_theme', next); } catch (_) {}
    $('#themeBtn').textContent = next === 'dark' ? '☀' : '☾';
  };
  $('#themeBtn').textContent = document.documentElement.dataset.theme === 'dark' ? '☀' : '☾';
  window.addEventListener('hashchange', () => { const h = location.hash.slice(1); if (h && h !== state.tab) show(h); });
  // light polling: overview every 30s; the open tab refreshes only if the user isn't typing
  setInterval(() => {
    if (document.hidden) return;
    loadOverview();
    const typing = document.activeElement && document.activeElement.matches('textarea, input');
    if (!typing && (state.tab === 'exp' || state.tab === 'inbox')) show(state.tab, { keepScroll: true });
  }, 30000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) loadOverview(); });
}

(async function boot() {
  bind();
  state.tab = location.hash.slice(1) || 'overview';
  renderNav();
  await loadOverview();
  show(state.tab);
})();
