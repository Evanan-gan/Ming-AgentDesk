const $ = s => document.querySelector(s);
const t = (k, vars) => (window.DeskI18n ? window.DeskI18n.t(k, vars) : k);
const isEn = () => window.DeskI18n?.lang === 'en';
const agentLabel = id => t(`agent.${id}.label`);
const agentDesc = id => t(`agent.${id}.desc`);

const AGENTS = [
  { id: 'codex', label: 'Codex', short: '兵', desc: '兵部 · OpenAI Codex' },
  { id: 'claude', label: 'Claude Code', short: '吏', desc: '吏部 · Anthropic Claude' },
  { id: 'antigravity', label: 'Antigravity', short: '工', desc: '工部 · Gemini Agent' },
  { id: 'qwen', label: '本地 Qwen', short: '户', desc: '户部 · 本地模型' },
];
const AGENT_MAP = Object.fromEntries(AGENTS.map(a => [a.id, a]));
let lastOverviewItems = null;

const feed = $('#feed');
const input = $('#input');
const sendBtn = $('#sendBtn');
const form = $('#composer');
const drawer = $('#drawer');
const backdrop = $('#backdrop');
const scrollBottomBtn = $('#scrollBottomBtn');

let current = localStorage.getItem('desk.agent') || 'codex';
if (!AGENT_MAP[current]) current = 'codex';

let formatted = false;
let latest = null;
let previousSig = '';
let epoch = 0;
let pollTimer = null;
let overviewTimer = null;
let chatWs = null;
let termWs = null;
let terminal = null;
let fit = null;
let termOpened = false;
let rawMode = false;
let connected = false;
let sending = false;
let toastTimer = null;
let historyLimit = 80;
let cachedHistory = new Map();
let progressExpanded = true;
let pendingTurn = null;
let pendingTimer = null;
let lastProgressSig = '';
let termResizeTimer = null;
let lastSentTermSize = '';
let pendingUploads = [];
let uploadSeq = 0;

/* Group Meeting Room state */
let viewMode = 'agent'; // 'agent' | 'group'
let currentGroupId = null;
let currentGroup = null;
let groupWs = null;
let cachedGroups = [];
let groupSelectedTargets = [];
let groupMode = 'parallel';
let dispatchTargetAgent = 'claude';
let ctxPickerAgent = 'claude';

const drafts = new Map();
const openCards = new Set();
const scripts = new Map();

function loadScript(path) {
  if (!scripts.has(path)) {
    const p = new Promise((resolve, reject) => {
      const s = document.createElement('script');
      s.src = path;
      s.onload = resolve;
      s.onerror = () => {
        scripts.delete(path);
        s.remove();
        reject(Error('组件加载失败，请重试。'));
      };
      document.head.append(s);
    });
    scripts.set(path, p);
  }
  return scripts.get(path);
}

/* Theme */
function applyTheme(mode) {
  document.documentElement.setAttribute('data-theme', mode);
  const icon = mode === 'dark' ? '☀' : '☾';
  $('#themeBtn').textContent = icon;
  const dt = $('#drawerThemeBtn');
  if (dt) dt.textContent = icon;
  localStorage.setItem('desk.theme', mode);
}
const savedTheme = localStorage.getItem('desk.theme') ||
  (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
applyTheme(savedTheme);
function toggleTheme() {
  applyTheme(document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark');
}
$('#themeBtn').onclick = toggleTheme;
if ($('#drawerThemeBtn')) $('#drawerThemeBtn').onclick = toggleTheme;

/* iOS Safari visualViewport keyboard adaptation */
function syncViewport() {
  const vv = window.visualViewport;
  if (!vv) return;
  const nearBottom = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 120;
  document.documentElement.style.setProperty('--app-height', `${Math.round(vv.height)}px`);
  document.documentElement.style.setProperty('--app-top', `${Math.max(0, Math.round(vv.offsetTop))}px`);
  if (nearBottom && !rawMode) feed.scrollTop = feed.scrollHeight;
  if (rawMode) resizeTerm(false);
}
if (window.visualViewport) {
  window.visualViewport.addEventListener('resize', syncViewport);
  window.visualViewport.addEventListener('scroll', syncViewport);
  syncViewport();
}

/* Collapse stats card by default on mobile to maximize history list room */
if (matchMedia('(max-width: 820px)').matches) {
  const card = document.querySelector('details.sidebar-card');
  if (card) card.open = false;
}

/* Touch edge swipe gestures for mobile drawer */
let swipeStart = null;
document.addEventListener('touchstart', e => {
  if (e.touches.length !== 1) return;
  const t = e.touches[0];
  if (!drawer.classList.contains('open') && t.clientX <= 28 && !rawMode) {
    swipeStart = { x: t.clientX, y: t.clientY, mode: 'open' };
  } else if (drawer.classList.contains('open')) {
    swipeStart = { x: t.clientX, y: t.clientY, mode: 'close' };
  } else {
    swipeStart = null;
  }
}, { passive: true });
document.addEventListener('touchend', e => {
  if (!swipeStart || !e.changedTouches.length) return;
  const t = e.changedTouches[0];
  const dx = t.clientX - swipeStart.x;
  const dy = Math.abs(t.clientY - swipeStart.y);
  if (dy < 50) {
    if (swipeStart.mode === 'open' && dx > 55) setDrawer(true);
    else if (swipeStart.mode === 'close' && dx < -55) setDrawer(false);
  }
  swipeStart = null;
}, { passive: true });

/* Drawer */
function setDrawer(open, focusHistory = false) {
  drawer.classList.toggle('open', open);
  backdrop.hidden = !open;
  if (open) {
    refreshGroups();
    refreshOverview();
    refreshHistory(current);
    if (focusHistory) {
      setTimeout(() => $('#historyList')?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }), 160);
    }
  }
}
$('#menuBtn').onclick = () => setDrawer(true);
$('#historyBtn').onclick = () => setDrawer(true, true);
$('#closeDrawer').onclick = () => setDrawer(false);
backdrop.onclick = () => setDrawer(false);
$('#agentTrigger').onclick = () => {
  if (matchMedia('(max-width: 820px)').matches) setDrawer(true, true);
  else { refreshOverview(); refreshHistory(current); }
};

function showToast(msg, ms = 2600) {
  clearTimeout(toastTimer);
  $('#toast').textContent = msg || '';
  if (msg && ms > 0) {
    toastTimer = setTimeout(() => { if ($('#toast').textContent === msg) $('#toast').textContent = ''; }, ms);
  }
}

function displayUsage(v) {
  if (!v) return t('stat.unreported');
  if (isEn()) return v.trim();
  return v.replace(/(\d+%)\s*left/i, '剩余 $1').replace(/(\d+%)\s*used/i, '已用 $1');
}

function displayUsageCompact(v) {
  if (!v) return '';
  if (isEn()) return v.trim();
  return v
    .replace(/(\d+%)\s*left/i, '剩$1')
    .replace(/(\d+%)\s*used/i, '$1')
    .trim();
}

function clearPendingTurn() {
  pendingTurn = null;
  clearTimeout(pendingTimer);
  pendingTimer = null;
}

function normText(s) {
  return String(s || '').replace(/\s+/g, '').slice(0, 48);
}

function renderStatusWhisper(snap) {
  const el = $('#statusWhisper');
  if (!el) return;
  if (!snap) {
    el.textContent = '';
    return;
  }
  const parts = [];
  if (snap.model) {
    let m = snap.model;
    if (snap.effort && !m.toLowerCase().includes(snap.effort.toLowerCase())) {
      m += ' ' + snap.effort;
    }
    parts.push(m);
  }
  if (snap.context) {
    parts.push(t('whisper.ctx') + ' ' + displayUsageCompact(snap.context));
  }
  if (snap.five_hour) {
    const r5 = snap.five_hour_reset_short || snap.five_hour_reset;
    parts.push('5h ' + displayUsageCompact(snap.five_hour) + (r5 ? ` (${r5})` : ''));
  }
  if (snap.weekly) {
    const rw = snap.weekly_reset_short || snap.weekly_reset;
    parts.push(t('whisper.wk') + ' ' + displayUsageCompact(snap.weekly) + (rw ? ` (${rw})` : ''));
  }
  el.textContent = parts.join(' · ');
}

function buildStepListEl(items, cls = 'progress-list') {
  const ul = document.createElement('ul');
  ul.className = cls;
  for (const it of items) {
    const li = document.createElement('li');
    const st = it.status || 'pending';
    li.className = 'step-row ' + st;
    const glyph = document.createElement('span');
    glyph.className = 'step-glyph ' + st;
    glyph.setAttribute('aria-hidden', 'true');
    glyph.textContent =
      st === 'done' ? '✓' :
      st === 'in_progress' ? '●' :
      st === 'failed' ? '✕' :
      st === 'skipped' ? '–' : '○';
    const txt = document.createElement('span');
    txt.className = 'step-text';
    txt.textContent = it.title || '';
    li.append(glyph, txt);
    ul.append(li);
  }
  return ul;
}

let liveTimerStartMs = null;

function formatElapsedSec(sec) {
  const s = Math.max(0, Math.floor(sec));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}m ${String(rem).padStart(2, '0')}s`;
}

function resolveTimerStartMs(snap) {
  if (viewMode === 'group') {
    if (!snap?.busy) return null;
    const starts = Object.values(snap.run || {})
      .map(v => Number(v?.started_at || 0))
      .filter(n => n > 0);
    return starts.length ? Math.min(...starts) * 1000 : (liveTimerStartMs || Date.now());
  }
  if (snap?.busy) {
    if (snap.busy_started_at) return Number(snap.busy_started_at) * 1000;
    if (pendingTurn?.sentAt) return pendingTurn.sentAt;
    return liveTimerStartMs || Date.now();
  }
  if (pendingTurn?.sentAt) return pendingTurn.sentAt;
  return null;
}

function syncLiveTimers() {
  const active = liveTimerStartMs != null;
  const label = active ? formatElapsedSec((Date.now() - liveTimerStartMs) / 1000) : '';
  document.querySelectorAll('[data-live-timer]').forEach(el => {
    if (el.id === 'progressTimer') el.hidden = !active;
    if (el.textContent !== label) el.textContent = label;
  });
}

setInterval(() => { if (liveTimerStartMs != null) syncLiveTimers(); }, 500);

function renderProgressCard(snap) {
  const card = $('#progressCard');
  if (!card) return;
  const steps = snap?.steps;
  const hasSteps = Boolean(steps && Array.isArray(steps.items) && steps.items.length);
  const isBusy = Boolean(snap?.busy);
  const show = isBusy || Boolean(pendingTurn) || (hasSteps && steps.done < steps.total);

  liveTimerStartMs = show ? resolveTimerStartMs(snap) : null;
  syncLiveTimers();

  if (!show) {
    card.hidden = true;
    lastProgressSig = '';
    return;
  }
  card.hidden = false;

  const titleEl = $('#progressTitle');
  const metaEl = $('#progressMeta');
  const trackEl = $('#progressTrack');
  const fillEl = $('#progressFill');
  const listEl = $('#progressList');
  const toggleBtn = $('#progressToggle');
  const chevEl = $('#progressChev');

  let items = [];
  let done = 0;
  let total = 0;
  let activity = '';
  let titleText = '';

  const hasRealSteps = hasSteps && (steps.source === 'plan' || steps.items.length > 1 || Number(steps.done || 0) > 0);

  if (hasRealSteps) {
    items = steps.items;
    done = Number(steps.done || 0);
    total = Math.max(1, Number(steps.total || items.length));
    const activeItem = items.find(x => x.status === 'in_progress');
    activity = activeItem?.title || steps.activity || snap?.busy_text || '';
    titleText = steps.source === 'plan'
      ? t('progress.plan_title', { d: done, t: total })
      : t('progress.auto_title', { d: done, t: total });
  } else if (pendingTurn && !isBusy) {
    titleText = pendingTurn.delivered ? t('progress.delivered_wait') : t('progress.sending');
    activity = '';
    done = 0;
    total = 1;
  } else {
    titleText = snap?.busy_text || t('progress.thinking');
    activity = '';
    done = 0;
    total = 1;
  }

  const metaText = hasRealSteps && !progressExpanded && activity
    ? `· ${activity}`
    : (hasRealSteps && steps.activity && steps.activity !== activity ? `· ${steps.activity}` : '');

  const pct = total > 0 ? Math.max(done > 0 ? Math.round((done / total) * 100) : 8, 8) : 12;
  const pSig = JSON.stringify({ titleText, metaText, pct, ind: done === 0, exp: progressExpanded, hasRealSteps, items });
  if (pSig === lastProgressSig) return;
  lastProgressSig = pSig;

  titleEl.textContent = titleText;
  metaEl.textContent = metaText;
  trackEl.hidden = false;
  fillEl.style.width = `${Math.min(100, pct)}%`;
  fillEl.classList.toggle('indeterminate', done === 0);

  if (chevEl) chevEl.hidden = !hasRealSteps;
  toggleBtn.setAttribute('aria-expanded', String(hasRealSteps && progressExpanded));
  card.classList.toggle('collapsed', !hasRealSteps || !progressExpanded);

  if (hasRealSteps && progressExpanded && items.length) {
    const built = buildStepListEl(items, 'progress-list');
    listEl.replaceChildren(...built.childNodes);
    listEl.hidden = false;
  } else {
    listEl.hidden = true;
  }
}

if ($('#progressToggle')) {
  $('#progressToggle').onclick = () => {
    progressExpanded = !progressExpanded;
    renderProgressCard(viewMode === 'group' ? currentGroup : latest);
  };
}
if ($('#statusWhisper')) {
  $('#statusWhisper').onclick = () => {
    const card = document.querySelector('details.sidebar-card');
    if (card) card.open = true;
    if (matchMedia('(max-width: 820px)').matches) {
      setDrawer(true);
      setTimeout(() => card?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }), 180);
    } else {
      card?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  };
}

function updateSendState() {
  const uploading = pendingUploads.some(u => u.uploading);
  const readyCount = pendingUploads.filter(u => !u.uploading && u.path).length;
  const hasPayload = Boolean(input.value.trim() || readyCount > 0);
  if (viewMode === 'group') {
    const busy = Boolean(currentGroup?.busy);
    sendBtn.disabled = !currentGroupId || sending || uploading || busy || !hasPayload || !groupSelectedTargets.length;
    return;
  }
  sendBtn.disabled = !connected || sending || uploading || !hasPayload;
}

function formatBytes(n) {
  const v = Number(n || 0);
  if (v < 1024) return `${v} B`;
  if (v < 1024 * 1024) return `${(v / 1024).toFixed(1)} KB`;
  return `${(v / (1024 * 1024)).toFixed(1)} MB`;
}

function fileIcon(name, mime) {
  const m = String(mime || '').toLowerCase();
  const ext = String(name || '').split('.').pop().toLowerCase();
  if (m.startsWith('image/') || ['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg', 'bmp', 'heic'].includes(ext)) return '🖼';
  if (ext === 'pdf') return '📕';
  if (['csv', 'tsv', 'xlsx', 'xls', 'parquet'].includes(ext)) return '📊';
  if (['zip', 'tar', 'gz', 'tgz', '7z', 'rar'].includes(ext)) return '🗜';
  if (m.startsWith('audio/') || ['mp3', 'wav', 'm4a', 'flac', 'ogg'].includes(ext)) return '🎵';
  if (m.startsWith('video/') || ['mp4', 'mov', 'webm', 'mkv'].includes(ext)) return '🎬';
  if (['py', 'js', 'ts', 'sh', 'json', 'yaml', 'yml', 'toml', 'md', 'txt', 'html', 'css', 'c', 'cpp', 'h', 'rs', 'go'].includes(ext)) return '💻';
  return '📎';
}

function renderAttachTray() {
  const tray = $('#attachTray');
  if (!tray) return;
  if (!pendingUploads.length) {
    tray.hidden = true;
    tray.replaceChildren();
    updateSendState();
    return;
  }
  tray.hidden = false;
  const frag = document.createDocumentFragment();
  for (const u of pendingUploads) {
    const chip = document.createElement('div');
    chip.className = 'attach-chip' + (u.uploading ? ' uploading' : '');
    const ico = document.createElement('span');
    ico.className = 'attach-ico';
    ico.textContent = u.uploading ? '⏳' : fileIcon(u.name, u.mime);
    const nm = document.createElement('span');
    nm.className = 'attach-name';
    nm.textContent = u.name;
    const sz = document.createElement('span');
    sz.className = 'attach-size';
    sz.textContent = u.uploading ? '上传中…' : formatBytes(u.size);
    const rm = document.createElement('button');
    rm.type = 'button';
    rm.className = 'attach-rm';
    rm.setAttribute('aria-label', '移除附件');
    rm.textContent = '×';
    rm.onclick = () => {
      pendingUploads = pendingUploads.filter(x => x.id !== u.id);
      renderAttachTray();
    };
    chip.append(ico, nm, sz, rm);
    frag.append(chip);
  }
  tray.replaceChildren(frag);
  updateSendState();
}

async function uploadFiles(fileList) {
  const files = Array.from(fileList || []).filter(Boolean);
  if (!files.length) return;
  const maxBytes = 100 * 1024 * 1024;
  const valid = [];
  for (const f of files) {
    if (f.size > maxBytes) {
      showToast(`「${f.name}」超过 100 MB 限制`, 3500);
      continue;
    }
    valid.push(f);
  }
  if (!valid.length) return;

  const placeholders = valid.map(f => ({
    id: ++uploadSeq,
    name: f.name || 'clipboard.png',
    size: f.size,
    mime: f.type,
    path: '',
    uploading: true,
  }));
  pendingUploads.push(...placeholders);
  renderAttachTray();

  const fd = new FormData();
  for (const f of valid) {
    fd.append('file', f, f.name || `paste_${Date.now()}.png`);
  }

  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 90000);
  try {
    const r = await fetch('/api/upload', { method: 'POST', body: fd, signal: ctrl.signal });
    if (!r.ok) {
      const msg = await r.text().catch(() => '');
      throw Error(msg || `上传失败 (${r.status})`);
    }
    const data = await r.json();
    const saved = data?.files || [];
    const phIds = new Set(placeholders.map(p => p.id));
    pendingUploads = pendingUploads.filter(u => !phIds.has(u.id));
    for (const s of saved) {
      pendingUploads.push({
        id: ++uploadSeq,
        name: s.name,
        size: s.size,
        mime: s.mime,
        path: s.path,
        uploading: false,
      });
    }
    renderAttachTray();
    showToast(`已上传 ${saved.length} 个文件，可直接发送或补充说明`, 2400);
  } catch (e) {
    const phIds = new Set(placeholders.map(p => p.id));
    pendingUploads = pendingUploads.filter(u => !phIds.has(u.id));
    renderAttachTray();
    showToast(e.name === 'AbortError' ? '上传超时，请重试' : (e.message || '上传失败'), 4000);
  } finally {
    clearTimeout(timer);
  }
}

function autoResizeInput() {
  input.style.height = 'auto';
  input.style.height = Math.min(input.scrollHeight, 150) + 'px';
}

function setConnVisual(state, text) {
  const dot = $('#connDot');
  const pill = $('#sidebarStatus');
  dot.className = 'status-dot ' + state;
  pill.className = 'pill-mini ' + state;
  pill.textContent = text;
}

/* Sidebar Agent List */
function renderAgentList(items) {
  lastOverviewItems = items;
  const list = $('#agentList');
  const frag = document.createDocumentFragment();
  for (const a of items) {
    const btn = document.createElement('button');
    btn.type = 'button';
    const isAct = viewMode === 'agent' && a.id === current;
    btn.className = 'agent-item' + (isAct ? ' active' : '');
    btn.setAttribute('role', 'option');
    btn.setAttribute('aria-selected', String(isAct));
    const dotCls = a.alert ? 'alert' : a.busy ? 'busy' : a.online ? 'online' : '';
    const modelLine = a.model ? `${a.model}${a.effort ? ' · ' + a.effort : ''}` : agentDesc(a.id);
    btn.innerHTML = `
      <span class="avatar" data-agent="${a.id}">${a.short}</span>
      <div class="agent-item-body">
        <div class="agent-item-top">
          <span class="agent-item-name"></span>
          <span class="mini-dot ${dotCls}"></span>
        </div>
        <div class="agent-item-model"></div>
        <div class="agent-item-preview"></div>
      </div>`;
    btn.querySelector('.agent-item-name').textContent = agentLabel(a.id);
    btn.querySelector('.agent-item-model').textContent = modelLine;
    btn.querySelector('.agent-item-preview').textContent = a.preview || '';
    btn.onclick = () => {
      setDrawer(false);
      if (viewMode !== 'agent' || a.id !== current) switchAgent(a.id);
    };
    frag.append(btn);
  }
  list.replaceChildren(frag);
}
renderAgentList(AGENTS.map(a => ({ ...a, online: false, preview: '加载中…' })));

async function apiJson(url, packet) {
  const opts = packet
    ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(packet) }
    : { cache: 'no-store' };
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), 12000);
  try {
    const r = await fetch(url, { ...opts, signal: ctrl.signal });
    if (!r.ok || !r.headers.get('content-type')?.includes('application/json')) {
      throw Error(r.status === 409 ? '会话已结束，点击重新连接。' : '连接失败，请刷新或重连。');
    }
    return await r.json();
  } catch (e) {
    if (e.name === 'AbortError') throw Error('请求超时，请检查网络或重试。');
    throw e;
  } finally {
    clearTimeout(t);
  }
}

async function refreshOverview() {
  try {
    const res = await apiJson('/api/overview');
    if (res?.agents) renderAgentList(res.agents);
  } catch (_) {}
}

function formatRelTime(ts) {
  if (!ts) return '';
  const diff = Math.max(0, Math.floor(Date.now() / 1000) - ts);
  if (diff < 60) return t('history.just_now');
  if (diff < 3600) return t('history.min_ago', { n: Math.floor(diff / 60) });
  if (diff < 86400) return t('history.hour_ago', { n: Math.floor(diff / 3600) });
  const d = new Date(ts * 1000);
  return `${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

const HISTORY_CATEGORIES = ['研发实验', '文档与写作', '工具与运维', '日常讨论'];

async function updateSessionMetaApi(agentName, sessionId, patch) {
  try {
    await apiJson('/api/sessions/' + agentName, { session_id: sessionId, ...patch });
    await refreshHistory(agentName);
  } catch (e) {
    showToast(e.message || '保存失败', 3000);
  }
}

function buildHistoryItemEl(s, agentName) {
  const row = document.createElement('div');
  row.className = 'history-item' + (s.active ? ' active' : '') + (s.pinned ? ' pinned' : '') + (s.archived ? ' archived' : '');
  row.setAttribute('role', 'listitem');

  const main = document.createElement('button');
  main.type = 'button';
  main.className = 'history-main';
  main.innerHTML = `
    <div class="history-title"></div>
    <div class="history-sub"><span class="history-meta-tag"></span><span class="history-time"></span></div>`;
  main.querySelector('.history-title').textContent = s.title || s.id;
  const tagText = s.category || s.cwd_name || '';
  main.querySelector('.history-meta-tag').textContent = tagText;
  main.querySelector('.history-time').textContent = formatRelTime(s.updated_at);
  main.onclick = () => resumeSession(s.id, s.title);

  const acts = document.createElement('div');
  acts.className = 'history-item-actions';

  if (!s.archived) {
    const pinBtn = document.createElement('button');
    pinBtn.type = 'button';
    pinBtn.className = 'hist-act' + (s.pinned ? ' on' : '');
    pinBtn.title = s.pinned ? '取消置顶' : '置顶常用';
    pinBtn.textContent = s.pinned ? '★' : '☆';
    pinBtn.onclick = e => {
      e.stopPropagation();
      updateSessionMetaApi(agentName, s.id, { pinned: !s.pinned });
    };

    const renBtn = document.createElement('button');
    renBtn.type = 'button';
    renBtn.className = 'hist-act';
    renBtn.title = '重命名';
    renBtn.textContent = '✎';
    renBtn.onclick = e => {
      e.stopPropagation();
      const next = prompt('修改这条会话的名称：', s.title || '');
      if (next !== null && next.trim()) {
        updateSessionMetaApi(agentName, s.id, { title: next.trim() });
      }
    };

    const archBtn = document.createElement('button');
    archBtn.type = 'button';
    archBtn.className = 'hist-act';
    archBtn.title = '归档隐藏';
    archBtn.textContent = '×';
    archBtn.onclick = e => {
      e.stopPropagation();
      updateSessionMetaApi(agentName, s.id, { archived: true });
    };
    acts.append(pinBtn, renBtn, archBtn);
  } else {
    const resBtn = document.createElement('button');
    resBtn.type = 'button';
    resBtn.className = 'hist-act';
    resBtn.title = '恢复显示';
    resBtn.textContent = '↩';
    resBtn.onclick = e => {
      e.stopPropagation();
      updateSessionMetaApi(agentName, s.id, { archived: false });
    };
    acts.append(resBtn);
  }

  row.append(main, acts);
  return row;
}

function renderHistoryList(agentName, items) {
  if (agentName !== current) return;
  cachedHistory.set(agentName, items || []);
  const box = $('#historyList');
  const q = ($('#historySearch')?.value || '').trim().toLowerCase();
  const filtered = q
    ? (items || []).filter(s =>
        (s.title || '').toLowerCase().includes(q) ||
        (s.raw_title || '').toLowerCase().includes(q) ||
        (s.category || '').toLowerCase().includes(q) ||
        (s.cwd_name || '').toLowerCase().includes(q)
      )
    : (items || []);

  const visible = filtered.filter(s => !s.archived);
  const archived = filtered.filter(s => s.archived);

  if (!visible.length && !archived.length) {
    box.innerHTML = `<div class="history-empty">${q ? '没有匹配的历史记录' : '暂无可恢复的历史聊天记录'}</div>`;
    return;
  }

  const frag = document.createDocumentFragment();
  const appendGroup = (label, list) => {
    if (!list.length) return;
    const hdr = document.createElement('div');
    hdr.className = 'history-group-head';
    hdr.innerHTML = `<span></span><span class="history-group-count"></span>`;
    hdr.querySelector('span:first-child').textContent = label;
    hdr.querySelector('.history-group-count').textContent = String(list.length);
    frag.append(hdr);
    for (const s of list) frag.append(buildHistoryItemEl(s, agentName));
  };

  const pinned = visible.filter(s => s.pinned);
  const regular = visible.filter(s => !s.pinned);

  appendGroup(t('history.pinned'), pinned);
  for (const cat of HISTORY_CATEGORIES) {
    appendGroup(t('cat.' + cat), regular.filter(s => (s.category || '研发实验') === cat));
  }
  const other = regular.filter(s => !HISTORY_CATEGORIES.includes(s.category || '研发实验'));
  appendGroup(t('history.other'), other);

  if (archived.length) {
    const det = document.createElement('details');
    det.className = 'history-archived';
    if (q) det.open = true;
    const sum = document.createElement('summary');
    sum.textContent = `${t('history.archived')} (${archived.length})`;
    const wrap = document.createElement('div');
    wrap.className = 'history-archived-list';
    for (const s of archived) wrap.append(buildHistoryItemEl(s, agentName));
    det.append(sum, wrap);
    frag.append(det);
  }

  box.replaceChildren(frag);
  // If current chat screen is empty, refresh the center welcome picker cards too
  if (latest && (!latest.messages || !latest.messages.length)) {
    previousSig = '';
    renderSnapshot(latest);
  }
}

if ($('#historySearch')) {
  $('#historySearch').oninput = () => renderHistoryList(current, cachedHistory.get(current) || []);
}

async function refreshHistory(agentName = current) {
  const box = $('#historyList');
  if (!box.children.length) box.innerHTML = '<div class="history-empty">加载历史记录中…</div>';
  try {
    const res = await apiJson('/api/sessions/' + agentName);
    renderHistoryList(agentName, res?.sessions || []);
  } catch (_) {
    if (agentName === current) box.innerHTML = '<div class="history-empty">读取历史记录失败</div>';
  }
}

async function resumeSession(sessionId, title) {
  setDrawer(false);
  const id = ++epoch;
  clearTimeout(pollTimer);
  closeChatWs();
  setRawMode(false);
  clearPendingTurn();
  renderProgressCard(null);
  historyLimit = 80;
  latest = null;
  previousSig = '';
  connected = false;
  setConnVisual('busy', '恢复中');
  updateSendState();
  feed.innerHTML = `<div class="empty-state"><div class="spinner"></div><p>正在打开历史会话…</p></div>`;
  showToast(`正在恢复：${title || sessionId.slice(0, 8)}`, 3000);
  try {
    await apiJson('/chat/' + current, { action: 'resume', session_id: sessionId });
    if (id !== epoch) return;
    // Wait briefly for the CLI TUI to restore transcript into tmux, then open live WS stream
    await new Promise(r => setTimeout(r, 900));
    if (id !== epoch) return;
    const snap = await apiJson('/chat/' + current);
    if (id !== epoch) return;
    connected = true;
    renderSnapshot(snap);
    setConnVisual('ok', '已连接');
    updateSendState();
    openChatWs(id);
    refreshHistory(current);
    refreshOverview();
  } catch (e) {
    if (id !== epoch) return;
    setConnVisual('err', '恢复失败');
    showToast(e.message, 4500);
  }
}

async function startNewChat() {
  setDrawer(false);
  const info = AGENT_MAP[current];
  const id = ++epoch;
  clearTimeout(pollTimer);
  closeChatWs();
  setRawMode(false);
  clearPendingTurn();
  renderProgressCard(null);
  historyLimit = 80;
  latest = null;
  previousSig = '';
  connected = false;
  setConnVisual('busy', '新建中');
  updateSendState();
  feed.innerHTML = `<div class="empty-state"><div class="spinner"></div><p>正在为 ${info.label} 新建对话…</p></div>`;
  try {
    await apiJson('/chat/' + current, { action: 'new' });
    if (id !== epoch) return;
    await new Promise(r => setTimeout(r, 800));
    if (id !== epoch) return;
    const snap = await apiJson('/chat/' + current);
    if (id !== epoch) return;
    connected = true;
    renderSnapshot(snap);
    setConnVisual('ok', '已连接');
    updateSendState();
    openChatWs(id);
    refreshHistory(current);
    refreshOverview();
    showToast(`已新建 ${info.label} 对话`, 2000);
  } catch (e) {
    if (id !== epoch) return;
    setConnVisual('err', '失败');
    showToast(e.message, 4000);
  }
}

$('#refreshHistoryBtn').onclick = () => refreshHistory(current);
$('#newChatBtn').onclick = () => startNewChat();

/* Markdown enhancement: code block header + copy + table wrapper */
function renderMarkdownInto(el, text) {
  if (!formatted) {
    el.textContent = text;
    el.style.whiteSpace = 'pre-wrap';
    return;
  }
  el.style.whiteSpace = '';
  const html = DOMPurify.sanitize(marked.parse(text), {
    ALLOWED_TAGS: [
      'p', 'pre', 'code', 'strong', 'em', 'ul', 'li', 'ol', 'blockquote',
      'h1', 'h2', 'h3', 'h4', 'hr', 'br', 'table', 'thead', 'tbody', 'tr', 'td', 'th', 'del', 'a', 'img',
    ],
    ALLOWED_ATTR: ['href', 'title', 'class', 'src', 'alt'],
    ALLOWED_URI_REGEXP: /^(?:https?:|\/)/i,
  });
  el.innerHTML = html;
  el.querySelectorAll('a').forEach(a => {
    a.target = '_blank';
    a.rel = 'noopener noreferrer';
  });
  el.querySelectorAll('img').forEach(img => {
    img.loading = 'lazy';
    img.onclick = () => window.open(img.src, '_blank', 'noopener,noreferrer');
  });
  el.querySelectorAll('table').forEach(tbl => {
    const wrap = document.createElement('div');
    wrap.className = 'table-wrap';
    tbl.parentNode.insertBefore(wrap, tbl);
    wrap.append(tbl);
  });
  el.querySelectorAll('pre').forEach(pre => {
    const code = pre.querySelector('code');
    const langMatch = code?.className?.match(/language-([\w+-]+)/);
    const lang = langMatch ? langMatch[1] : 'code';
    const rawText = code ? code.textContent : pre.textContent;
    const box = document.createElement('div');
    box.className = 'code-block';
    const head = document.createElement('div');
    head.className = 'code-head';
    const label = document.createElement('span');
    label.textContent = lang;
    const cp = document.createElement('button');
    cp.type = 'button';
    cp.className = 'code-copy';
    cp.textContent = t('feed.copy');
    cp.onclick = () => copyText(rawText, cp);
    head.append(label, cp);
    pre.parentNode.insertBefore(box, pre);
    box.append(head, pre);
  });
}

async function copyText(text, btn) {
  try {
    await navigator.clipboard.writeText(text);
    const old = btn.textContent;
    btn.textContent = t('feed.copied');
    setTimeout(() => { btn.textContent = old; }, 1400);
  } catch {
    showToast('复制失败，请手动长按选择');
  }
}

/* Render Snapshot */
function renderSnapshot(snap) {
  latest = snap;
  const info = AGENT_MAP[current];

  // Clear optimistic pending state once backend starts working or a newer assistant reply arrives
  if (pendingTurn) {
    const allMsgs = snap.messages || [];
    const lastAssist = [...allMsgs].reverse().find(m => m.role === 'assistant')?.text || '';
    const hasNewAssist = Boolean(lastAssist && lastAssist !== pendingTurn.baseLastAssistant);
    if (snap.busy || hasNewAssist) {
      clearPendingTurn();
    }
  }

  // Top subtitle (keep topbar clean: session title or model)
  const parts = [];
  if (snap.session_title) parts.push(snap.session_title);
  else if (snap.model) parts.push(snap.model);
  else parts.push(info.desc);
  $('#subtitle').textContent = parts.join(' · ');

  // Unobtrusive translucent bottom status whisper
  renderStatusWhisper(snap);

  // Sidebar stats (concise view without debug source row or redundant "重置" text)
  const stats = $('#stats');
  stats.replaceChildren();
  const wkRst = snap.weekly_reset_short || snap.weekly_reset;
  const fhRst = snap.five_hour_reset_short || snap.five_hour_reset;
  const weeklyDetail = snap.weekly
    ? displayUsage(snap.weekly) + (wkRst ? ` (${wkRst})` : '')
    : t('stat.unreported');
  const fiveHourDetail = snap.five_hour
    ? displayUsage(snap.five_hour) + (fhRst ? ` (${fhRst})` : '')
    : null;
  const rows = [
    [t('stat.model'), snap.model || t('stat.unreported')],
    [t('stat.effort'), snap.effort || t('stat.unreported')],
    [t('stat.context'), displayUsage(snap.context)],
    [t('stat.weekly'), weeklyDetail],
  ];
  if (fiveHourDetail) rows.push([t('stat.five_hour'), fiveHourDetail]);
  for (const [k, v] of rows) {
    const dt = document.createElement('dt');
    const dd = document.createElement('dd');
    dt.textContent = k;
    dd.textContent = v;
    stats.append(dt, dd);
  }

  // Live step progress card & connection indicator
  renderProgressCard(snap);
  if (snap.busy || pendingTurn) {
    setConnVisual('busy', t('status.running'));
  } else if (connected) {
    setConnVisual('ok', t('status.connected'));
  }

  // Alert banner
  const alertEl = $('#alertBanner');
  if (snap.alert) {
    alertEl.hidden = false;
    alertEl.replaceChildren();
    const t = document.createElement('div');
    t.className = 'alert-title';
    t.textContent = snap.alert.title;
    const d = document.createElement('div');
    d.className = 'alert-detail';
    d.textContent = snap.alert.detail;
    const acts = document.createElement('div');
    acts.className = 'alert-actions';
    for (const act of snap.alert.actions || []) {
      const b = document.createElement('button');
      b.type = 'button';
      if (act.primary) b.className = 'primary';
      b.textContent = act.label;
      b.onclick = () => {
        if (act.tab === 'terminal') setRawMode(true);
        else if (act.key) sendChatKey(act.key);
      };
      acts.append(b);
    }
    alertEl.append(t, d, acts);
  } else {
    alertEl.hidden = true;
  }

  // Messages diff check (include optimistic pending bubble, language & busy status text)
  const pendingKey = pendingTurn ? `${pendingTurn.sentAt}:${pendingTurn.delivered ? 1 : 0}:${pendingTurn.text}` : '';
  const sig = (window.DeskI18n?.lang || 'zh') + '|' + JSON.stringify(snap.messages) + '|' + (snap.truncated_count || 0) + '|' + Boolean(snap.busy) + '|' + (snap.busy_text || '') + '|' + formatted + '|' + (cachedHistory.get(current)?.length || 0) + '|' + pendingKey;
  if (sig === previousSig) return;

  const atBottom = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 110;
  const descriptors = [];

  if (snap.truncated_count > 0) {
    descriptors.push({
      sig: `more:${snap.truncated_count}`,
      build: () => {
        const more = document.createElement('button');
        more.type = 'button';
        more.className = 'load-more-btn';
        more.textContent = `加载更早的记录（还有 ${snap.truncated_count} 条）`;
        more.onclick = async () => {
          historyLimit = Math.min(600, historyLimit + 100);
          more.disabled = true;
          more.textContent = '加载中…';
          try {
            const older = await apiJson(`/chat/${current}?limit=${historyLimit}`);
            renderSnapshot(older);
            openChatWs(epoch);
          } catch (e) {
            showToast(e.message, 3000);
          }
        };
        return more;
      },
    });
  }

  // Group contiguous intermediate items (thinking / tool / steps) into a single calm collapsed fold per turn
  const entries = [];
  const rawMsgs = snap.messages || [];
  for (let i = 0; i < rawMsgs.length; i++) {
    const m = rawMsgs[i];
    if (m.role === 'thinking' || m.role === 'tool' || m.role === 'steps') {
      if (entries.length && entries[entries.length - 1].kind === 'process') {
        entries[entries.length - 1].items.push(m);
      } else {
        entries.push({ kind: 'process', startIdx: i, items: [m] });
      }
    } else {
      entries.push({ kind: 'message', idx: i, msg: m });
    }
  }

  function renderProcessFold(group, isTrailingLive) {
    const items = group.items;
    const planItem = [...items].reverse().find(x => x.role === 'steps' && x.steps?.length);
    const toolItems = items.filter(x => x.role === 'tool');
    const thinkItems = items.filter(x => x.role === 'thinking');
    const errCount = toolItems.filter(x => x.status === 'error').length;

    const key = `pf:${current}:${group.startIdx}`;
    const det = document.createElement('details');
    det.className = 'process-fold' + (isTrailingLive ? ' live' : '');
    if (openCards.has(key)) det.open = true;
    det.ontoggle = () => { if (det.open) openCards.add(key); else openCards.delete(key); };

    const sum = document.createElement('summary');
    const badge = document.createElement('span');
    badge.className = 'pf-glyph' + (isTrailingLive ? ' live' : errCount ? ' warn' : ' done');
    badge.textContent = isTrailingLive ? '●' : errCount ? '!' : '✓';

    const label = document.createElement('span');
    label.className = 'pf-label';
    if (planItem) {
      const done = planItem.steps.filter(s => s.status === 'done').length;
      const tot = planItem.steps.length;
      label.textContent = isTrailingLive
        ? t('feed.pf_steps_live', { d: done, t: tot })
        : t('feed.pf_steps_done', { d: done, t: tot });
    } else if (toolItems.length) {
      label.textContent = isTrailingLive
        ? t('feed.pf_tools_live', { n: toolItems.length })
        : t('feed.pf_tools_done', { n: toolItems.length });
    } else {
      label.textContent = isTrailingLive ? t('feed.pf_think_live') : t('feed.pf_think_done');
    }

    const sub = document.createElement('span');
    sub.className = 'pf-sub';
    const subParts = [];
    if (planItem && toolItems.length) subParts.push(isEn() ? `${toolItems.length} tools` : `${toolItems.length} 次工具`);
    if (thinkItems.length && toolItems.length) subParts.push(isEn() ? 'with thinking' : '含思考');
    if (errCount) subParts.push(isEn() ? `${errCount} errors` : `${errCount} 项异常`);
    sub.textContent = subParts.length ? `· ${subParts.join(' · ')}` : '';

    const chev = document.createElement('span');
    chev.className = 'tool-chev';
    chev.textContent = '▸';

    sum.append(badge, label, sub, chev);

    const body = document.createElement('div');
    body.className = 'pf-body';

    if (planItem) {
      body.append(buildStepListEl(planItem.steps, 'pf-steps'));
    }

    items.forEach((m, subIdx) => {
      if (m.role === 'steps') return;
      if (m.role === 'thinking') {
        const tkey = `th:${current}:${group.startIdx}:${subIdx}:${m.text.slice(0, 20)}`;
        const td = document.createElement('details');
        td.className = 'thinking-card';
        if (openCards.has(tkey)) td.open = true;
        td.ontoggle = () => { if (td.open) openCards.add(tkey); else openCards.delete(tkey); };
        const ts = document.createElement('summary');
        ts.innerHTML = `<span class="thinking-spark">✦</span><span class="thinking-label">思考过程</span><span class="thinking-preview"></span><span class="tool-chev">▸</span>`;
        ts.querySelector('.thinking-preview').textContent = m.text.replace(/\s+/g, ' ').slice(0, 60);
        const tb = document.createElement('div');
        tb.className = 'thinking-body';
        tb.textContent = m.text;
        td.append(ts, tb);
        body.append(td);
      } else if (m.role === 'tool') {
        const tkey = `tl:${current}:${group.startIdx}:${subIdx}:${m.title}`;
        const td = document.createElement('details');
        td.className = 'tool-card';
        if (openCards.has(tkey)) td.open = true;
        td.ontoggle = () => { if (td.open) openCards.add(tkey); else openCards.delete(tkey); };
        const isErr = m.status === 'error';
        const ts = document.createElement('summary');
        ts.innerHTML = `<span class="tool-status ${isErr ? 'error' : ''}">${isErr ? '✕' : '✓'}</span><span class="tool-pill"></span><span class="tool-title"></span><span class="tool-chev">▸</span>`;
        ts.querySelector('.tool-pill').textContent = m.tool_name || '工具';
        ts.querySelector('.tool-title').textContent = m.title || '执行输出';

        const detail = document.createElement('div');
        detail.className = 'tool-detail';
        if (m.input) {
          const lbl = document.createElement('div');
          lbl.className = 'tool-section-lbl';
          lbl.textContent = '参数 / 命令';
          const pre = document.createElement('pre');
          pre.className = 'tool-pre';
          pre.textContent = m.input;
          detail.append(lbl, pre);
        }
        const outText = m.output || m.text || '';
        if (outText) {
          const lbl = document.createElement('div');
          lbl.className = 'tool-section-lbl';
          lbl.textContent = '输出';
          const pre = document.createElement('pre');
          pre.className = 'tool-pre';
          pre.textContent = outText;
          detail.append(lbl, pre);
        }
        td.append(ts, detail);
        body.append(td);
      }
    });

    det.append(sum, body);
    return det;
  }

  entries.forEach((entry, eIdx) => {
    if (entry.kind === 'process') {
      const isTrailingLive = Boolean(snap.busy) && eIdx === entries.length - 1;
      const itemSig = `pf:${current}:${entry.startIdx}:${isTrailingLive ? 1 : 0}:${JSON.stringify(entry.items)}`;
      descriptors.push({
        sig: itemSig,
        build: () => renderProcessFold(entry, isTrailingLive),
      });
      return;
    }

    const m = entry.msg;
    const idx = entry.idx;
    const isLast = idx === rawMsgs.length - 1;
    const itemSig = `msg:${current}:${m.role}:${formatted ? 1 : 0}:${isLast && m.options?.length ? JSON.stringify(m.options) : ''}:${m.streaming ? 1 : 0}:${m.meta || ''}:${m.text}`;
    descriptors.push({
      sig: itemSig,
      build: () => {
        const wrap = document.createElement('article');
        wrap.className = 'msg ' + m.role;

        if (m.role === 'user') {
          const bub = document.createElement('div');
          bub.className = 'bubble';
          bub.textContent = m.text;
          wrap.append(bub);
        } else {
          const head = document.createElement('div');
          head.className = 'msg-head';
          const auth = document.createElement('div');
          auth.className = 'msg-author';
          auth.innerHTML = `<span class="mini-badge" data-agent="${current}">${info.short}</span><span></span>`;
          auth.querySelector('span:last-child').textContent = info.label;
          if (m.streaming) {
            const sb = document.createElement('span');
            sb.className = 'streaming-badge';
            sb.title = '正在生成…';
            auth.append(sb);
          }
          if (m.meta) {
            const metaSpan = document.createElement('span');
            metaSpan.className = 'msg-meta';
            metaSpan.textContent = '· ' + m.meta;
            auth.append(metaSpan);
          }
          const cp = document.createElement('button');
          cp.type = 'button';
          cp.className = 'copy-msg-btn';
          cp.textContent = t('feed.copy');
          cp.onclick = () => copyText(m.text, cp);
          head.append(auth, cp);

          const body = document.createElement('div');
          body.className = 'body';
          renderMarkdownInto(body, m.text);
          wrap.append(head, body);

          if (m.options?.length && isLast) {
            const chips = document.createElement('div');
            chips.className = 'option-chips';
            for (const opt of m.options) {
              const ob = document.createElement('button');
              ob.type = 'button';
              ob.className = 'option-chip';
              ob.textContent = opt;
              ob.onclick = () => sendMessage(opt);
              chips.append(ob);
            }
            wrap.append(chips);
          }
        }
        return wrap;
      },
    });
  });

  // Show optimistic user bubble immediately after Enter until the real user message lands in transcript
  if (pendingTurn?.text) {
    const lastUserMsg = [...rawMsgs].reverse().find(m => m.role === 'user');
    const alreadyInFeed = lastUserMsg && normText(lastUserMsg.text) === normText(pendingTurn.text);
    if (!alreadyInFeed) {
      const pText = pendingTurn.text;
      const pDelivered = pendingTurn.delivered;
      descriptors.push({
        sig: `opt-user:${pendingTurn.sentAt}:${pDelivered ? 1 : 0}:${pText}`,
        build: () => {
          const wrap = document.createElement('article');
          wrap.className = 'msg user optimistic';
          const bub = document.createElement('div');
          bub.className = 'bubble';
          bub.textContent = pText;
          const st = document.createElement('div');
          st.className = 'opt-status';
          st.textContent = pDelivered ? '已送达' : '发送中…';
          wrap.append(bub, st);
          return wrap;
        },
      });
    }
  }

  // Show live thinking indicator logo + elapsed timer in feed whenever working without streaming reply yet
  const lastRealMsg = rawMsgs.length ? rawMsgs[rawMsgs.length - 1] : null;
  const showThinkingIndicator = Boolean(snap.busy || pendingTurn) && !lastRealMsg?.streaming;
  if (showThinkingIndicator) {
    const thinkStatus = snap.busy_text
      || (pendingTurn && !snap.busy
        ? (pendingTurn.delivered ? t('think.delivered_wait') : t('think.sending'))
        : t('think.thinking'));
    descriptors.push({
      sig: `thinking-live:${current}:${window.DeskI18n?.lang || 'zh'}:${thinkStatus}`,
      build: () => {
        const row = document.createElement('div');
        row.className = 'thinking-live-row';
        row.setAttribute('aria-live', 'polite');
        row.innerHTML = `
          <span class="mini-badge" data-agent="${current}">${info.short}</span>
          <span class="think-spin" aria-hidden="true"></span>
          <span class="think-live-label"></span>
          <span class="think-sep" aria-hidden="true">·</span>
          <span class="think-timer" data-live-timer="1"></span>`;
        row.querySelector('.think-live-label').textContent = thinkStatus;
        row.querySelector('.think-timer').textContent = liveTimerStartMs != null
          ? formatElapsedSec((Date.now() - liveTimerStartMs) / 1000)
          : '0s';
        return row;
      },
    });
  }

  if (!descriptors.length) {
    const recents = (cachedHistory.get(current) || []).filter(r => !r.archived).slice(0, 6);
    descriptors.push({
      sig: `welcome:${current}:${window.DeskI18n?.lang || 'zh'}:${recents.map(r => r.id + ':' + r.title).join(',')}`,
      build: () => {
        const panel = document.createElement('div');
        panel.className = 'welcome-panel';
        panel.innerHTML = `
          <div class="welcome-head">
            <span class="avatar" data-agent="${current}">${info.short}</span>
            <div>
              <div class="welcome-title">${agentLabel(current)}</div>
              <div class="welcome-sub">${t('welcome.sub')}</div>
            </div>
          </div>`;
        if (recents.length) {
          const lbl = document.createElement('div');
          lbl.className = 'welcome-label';
          lbl.innerHTML = `<span>${t('welcome.recent')}</span><span>${t('welcome.click_resume')}</span>`;
          const cards = document.createElement('div');
          cards.className = 'welcome-cards';
          for (const r of recents) {
            const c = document.createElement('button');
            c.type = 'button';
            c.className = 'welcome-card';
            c.innerHTML = `
              <div class="welcome-card-body">
                <div class="welcome-card-title"></div>
                <div class="welcome-card-meta"></div>
              </div>
              <span class="welcome-card-arrow">›</span>`;
            c.querySelector('.welcome-card-title').textContent = (r.pinned ? '★ ' : '') + (r.title || r.id);
            c.querySelector('.welcome-card-meta').textContent = `${r.category || r.cwd_name || ''} · ${formatRelTime(r.updated_at)}`;
            c.onclick = () => resumeSession(r.id, r.title);
            cards.append(c);
          }
          panel.append(lbl, cards);
        }
        return panel;
      },
    });
  }

  // Incremental DOM patch: untouched nodes are never recreated, eliminating all font/layout flicker
  for (let i = 0; i < descriptors.length; i++) {
    const desc = descriptors[i];
    const existing = feed.children[i];
    if (existing && existing.dataset.sig === desc.sig) {
      continue;
    }
    const nextNode = desc.build();
    nextNode.dataset.sig = desc.sig;
    if (existing) {
      feed.replaceChild(nextNode, existing);
    } else {
      feed.appendChild(nextNode);
    }
  }
  while (feed.children.length > descriptors.length) {
    feed.lastElementChild.remove();
  }

  previousSig = sig;
  syncLiveTimers();
  if (atBottom) feed.scrollTop = feed.scrollHeight;
  updateScrollBtn();
}

function updateScrollBtn() {
  const dist = feed.scrollHeight - feed.scrollTop - feed.clientHeight;
  scrollBottomBtn.hidden = rawMode || dist < 160;
}
feed.addEventListener('scroll', updateScrollBtn, { passive: true });
scrollBottomBtn.onclick = () => feed.scrollTo({ top: feed.scrollHeight, behavior: 'smooth' });

/* Connection & Real-Time WebSocket with Polling Fallback */
function closeChatWs() {
  if (chatWs) {
    chatWs.onclose = null;
    chatWs.onerror = null;
    chatWs.onmessage = null;
    chatWs.close();
    chatWs = null;
  }
}

function startPolling(id) {
  clearTimeout(pollTimer);
  const tick = async () => {
    if (id !== epoch || chatWs?.readyState === 1) return;
    try {
      const snap = await apiJson('/chat/' + current);
      if (id !== epoch) return;
      connected = true;
      renderSnapshot(snap);
      updateSendState();
    } catch (e) {
      if (id !== epoch) return;
      connected = false;
      setConnVisual('err', '已断开');
      showToast(e.message, 4000);
      updateSendState();
    }
    pollTimer = setTimeout(tick, 1500);
  };
  pollTimer = setTimeout(tick, 1200);
}

function openChatWs(id) {
  closeChatWs();
  const proto = location.protocol === 'https:' ? 'wss://' : 'ws://';
  const ws = new WebSocket(proto + location.host + '/ws/chat/' + current + '?limit=' + historyLimit);
  chatWs = ws;
  ws.onopen = () => {
    if (id !== epoch || chatWs !== ws) return;
    clearTimeout(pollTimer);
    connected = true;
    setConnVisual('ok', '实时连接');
    updateSendState();
  };
  ws.onmessage = e => {
    if (id !== epoch || chatWs !== ws) return;
    try {
      const pkt = JSON.parse(e.data);
      if (pkt.type === 'snapshot') {
        connected = true;
        renderSnapshot(pkt.data);
        updateSendState();
      } else if (pkt.type === 'offline') {
        connected = false;
        setConnVisual('err', '会话已结束');
        showToast(pkt.error || '会话已结束', 4000);
        updateSendState();
      }
    } catch (_) {}
  };
  ws.onerror = () => {};
  ws.onclose = () => {
    if (id !== epoch || chatWs !== ws) return;
    chatWs = null;
    startPolling(id);
  };
}

async function switchAgent(name) {
  const id = ++epoch;
  clearTimeout(pollTimer);
  closeChatWs();
  closeGroupWs();
  if (viewMode === 'agent') drafts.set(current, input.value);
  else if (currentGroupId) drafts.set('group:' + currentGroupId, input.value);
  viewMode = 'agent';
  currentGroupId = null;
  currentGroup = null;
  if ($('#groupBar')) $('#groupBar').hidden = true;
  if ($('#groupTargetBar')) $('#groupTargetBar').hidden = true;
  if ($('#viewSwitch')) $('#viewSwitch').hidden = false;
  renderGroupList(cachedGroups);

  current = name;
  localStorage.setItem('desk.agent', current);

  const info = AGENT_MAP[current];
  $('#title').textContent = agentLabel(current);
  $('#activeAvatar').textContent = info.short;
  $('#activeAvatar').setAttribute('data-agent', current);
  $('#subtitle').textContent = t('status.connecting') + '…';
  input.placeholder = t('composer.send_ph', { label: agentLabel(current) });
  input.value = drafts.get(current) || '';
  autoResizeInput();
  renderQuickCommands(current);

  setRawMode(false);
  clearPendingTurn();
  historyLimit = 80;
  latest = null;
  previousSig = '';
  connected = false;
  sending = false;
  $('#alertBanner').hidden = true;
  renderProgressCard(null);
  renderStatusWhisper(null);
  setConnVisual('', '连接中');
  updateSendState();

  feed.innerHTML = '<div class="empty-state"><div class="spinner"></div><p>正在读取当前会话…</p></div>';
  $('#historyList').innerHTML = '<div class="history-empty">加载历史记录中…</div>';
  refreshOverview();
  refreshHistory(current);

  try {
    let snap;
    try {
      snap = await apiJson(`/chat/${current}?limit=${historyLimit}`);
    } catch (e) {
      if (!e.message.startsWith('会话已结束')) throw e;
      if (id !== epoch) return;
      await apiJson('/chat/' + current, { action: 'connect' });
      snap = await apiJson(`/chat/${current}?limit=${historyLimit}`);
    }
    if (id !== epoch) return;
    connected = true;
    renderSnapshot(snap);
    setConnVisual('ok', '已连接');
    updateSendState();
    openChatWs(id);
  } catch (e) {
    if (id !== epoch) return;
    connected = false;
    setConnVisual('err', '重连');
    feed.innerHTML = `<div class="empty-state"><p></p></div>`;
    feed.querySelector('p').textContent = e.message;
    showToast('点击顶部状态或切侧边栏重试', 4000);
    updateSendState();
  }
}

/* Sending text & control keys */
async function sendMessage(text) {
  if (!connected || sending || !text.trim()) return;
  const id = epoch;
  const isSlash = text.trim().startsWith('/');
  sending = true;
  updateSendState();

  // Instant optimistic feedback BEFORE network round-trip so Claude and all agents respond immediately
  const hadDraft = input.value.trim() === text.trim();
  if (!isSlash) {
    if (hadDraft) {
      input.value = '';
      drafts.delete(current);
      autoResizeInput();
      updateSendState();
    }
    const baseMsgs = latest?.messages || [];
    const baseLastAssistant = [...baseMsgs].reverse().find(m => m.role === 'assistant')?.text || '';
    clearPendingTurn();
    pendingTurn = {
      text: text.trim(),
      sentAt: Date.now(),
      delivered: false,
      baseMsgCount: baseMsgs.length,
      baseLastAssistant,
    };
    pendingTimer = setTimeout(() => {
      clearPendingTurn();
      if (latest) renderSnapshot(latest);
      if (connected && !latest?.busy) setConnVisual('ok', '已连接');
    }, 45000);
    setConnVisual('busy', '发送中');
    if (latest) renderSnapshot(latest);
    else renderProgressCard(null);
    feed.scrollTop = feed.scrollHeight;
  }

  try {
    await apiJson('/chat/' + current, { action: 'send', text });
    if (id === epoch) {
      if (isSlash) {
        if (hadDraft) {
          input.value = '';
          drafts.delete(current);
          autoResizeInput();
          updateSendState();
        }
        showToast('已发送命令', 1500);
      } else if (pendingTurn) {
        pendingTurn.delivered = true;
        setConnVisual('busy', '执行中');
        if (latest) renderSnapshot(latest);
        else renderProgressCard(null);
      }
      if (!chatWs || chatWs.readyState !== 1) {
        setTimeout(() => { if (id === epoch) apiJson('/chat/' + current).then(renderSnapshot).catch(() => {}); }, 350);
      }
    }
  } catch (e) {
    if (id === epoch) {
      if (!isSlash) {
        clearPendingTurn();
        if (hadDraft && !input.value) {
          input.value = text;
          autoResizeInput();
        }
        if (latest) renderSnapshot(latest);
        if (connected) setConnVisual('ok', '已连接');
      }
      showToast(e.message, 4000);
    }
  } finally {
    if (id === epoch) {
      sending = false;
      updateSendState();
    }
  }
}

async function sendChatKey(key) {
  try {
    await apiJson('/chat/' + current, { action: 'key', key });
    showToast(`已发送按键 ${key}`, 1400);
  } catch (e) {
    showToast(e.message, 3500);
  }
}

form.onsubmit = async e => {
  e.preventDefault();
  const readyFiles = pendingUploads.filter(u => !u.uploading && u.path);
  const rawText = input.value.trim();
  if (!rawText && !readyFiles.length) return;
  let finalPayload = rawText;
  let backupUploads = null;
  if (readyFiles.length) {
    const lines = readyFiles.map(u => `- ${u.path} (${u.name}, ${formatBytes(u.size)})`);
    finalPayload = `[已上传文件]\n${lines.join('\n')}\n\n${rawText || '请查看以上上传的文件。'}`;
    backupUploads = [...pendingUploads];
    pendingUploads = [];
    renderAttachTray();
    input.value = '';
    autoResizeInput();
  }
  if (viewMode === 'group') {
    const ok = await sendGroupMessage(finalPayload);
    if (!ok && backupUploads) {
      pendingUploads = backupUploads;
      renderAttachTray();
    }
    return;
  }
  await sendMessage(finalPayload);
  if (backupUploads && !pendingTurn && !latest?.busy && !connected) {
    pendingUploads = backupUploads;
    renderAttachTray();
  }
};

if ($('#uploadBtn') && $('#fileInput')) {
  $('#uploadBtn').onclick = () => {
    $('#fileInput').value = '';
    $('#fileInput').click();
  };
  $('#fileInput').onchange = e => {
    if (e.target.files?.length) uploadFiles(e.target.files);
  };
}

input.addEventListener('paste', e => {
  const items = e.clipboardData?.files;
  if (items && items.length) {
    e.preventDefault();
    uploadFiles(items);
  }
});

let dragDepth = 0;
const wsEl = document.querySelector('.workspace');
const dropEl = $('#dropOverlay');
if (wsEl && dropEl) {
  wsEl.addEventListener('dragenter', e => {
    if (rawMode || !e.dataTransfer?.types?.includes('Files')) return;
    e.preventDefault();
    dragDepth++;
    dropEl.hidden = false;
  });
  wsEl.addEventListener('dragover', e => {
    if (rawMode || !e.dataTransfer?.types?.includes('Files')) return;
    e.preventDefault();
  });
  wsEl.addEventListener('dragleave', () => {
    dragDepth = Math.max(0, dragDepth - 1);
    if (dragDepth === 0) dropEl.hidden = true;
  });
  wsEl.addEventListener('drop', e => {
    dragDepth = 0;
    dropEl.hidden = true;
    if (rawMode) return;
    const files = e.dataTransfer?.files;
    if (files && files.length) {
      e.preventDefault();
      uploadFiles(files);
    }
  });
}

input.oninput = () => {
  autoResizeInput();
  updateSendState();
};
input.onkeydown = e => {
  if (
    e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229 &&
    !matchMedia('(pointer:coarse)').matches
  ) {
    e.preventDefault();
    form.requestSubmit();
  }
};

const AGENT_SLASH_CMDS = {
  antigravity: ['/model', '/status', '/compact', '/plan', '/goal', '/boost', '/grill-me', '/help'],
  claude: ['/model', '/status', '/compact', '/clear', '/cost', '/context', '/help'],
  codex: ['/model', '/status', '/compact', '/diff', '/review', '/new', '/help'],
  qwen: ['/model', '/status', '/compact', '/diff', '/new', '/help'],
};

const INTERACTIVE_SLASH_CMDS = new Set([
  '/model', '/status', '/permissions', '/config', '/mcp', '/review', '/cost', '/context', '/resume', '/help',
]);
let slashLockUntil = 0;

async function runSlashCommand(cmd) {
  if (!cmd) return;
  const now = Date.now();
  if (now < slashLockUntil) return;
  slashLockUntil = now + 1400;

  if (INTERACTIVE_SLASH_CMDS.has(cmd.trim().toLowerCase())) {
    const modalOpen = latest?.alert?.kind === 'modal';
    if (!rawMode) {
      await setRawMode(true);
    }
    if (modalOpen) {
      showToast('终端弹窗已打开，请直接选择或按 Esc 退出', 2800);
      return;
    }
    showToast(`正在终端打开 ${cmd}（选完点右上角「对话」返回）`, 3200);
    await sendMessage(cmd);
    return;
  }
  await sendMessage(cmd);
}

function renderQuickCommands(agentName) {
  const row = $('#quickCmdRow');
  if (!row) return;
  const cmds = AGENT_SLASH_CMDS[agentName] || ['/model', '/status', '/compact', '/help'];
  const frag = document.createDocumentFragment();
  for (const cmd of cmds) {
    const b = document.createElement('button');
    b.type = 'button';
    b.textContent = cmd;
    b.onclick = () => runSlashCommand(cmd);
    frag.append(b);
  }
  row.replaceChildren(frag);
}

function insertAtCursor(raw, cursorOffset = 0) {
  const text = raw.replace(/\\n/g, '\n');
  const start = input.selectionStart ?? input.value.length;
  const end = input.selectionEnd ?? input.value.length;
  const before = input.value.slice(0, start);
  const after = input.value.slice(end);
  input.value = before + text + after;
  const pos = Math.max(0, start + text.length + cursorOffset);
  input.focus();
  try { input.setSelectionRange(pos, pos); } catch (_) {}
  autoResizeInput();
  updateSendState();
}

$('#quickToggle').onclick = () => {
  const bar = $('#quickBar');
  const next = bar.hidden;
  bar.hidden = !next;
  $('#quickToggle').setAttribute('aria-pressed', String(next));
};

document.querySelectorAll('[data-insert]').forEach(btn => {
  btn.onclick = () => insertAtCursor(btn.dataset.insert || '', Number(btn.dataset.cursor || 0));
});

document.querySelectorAll('[data-chat-key]').forEach(btn => {
  btn.onclick = () => sendChatKey(btn.dataset.chatKey);
});

document.querySelectorAll('[data-slash]').forEach(btn => {
  btn.onclick = () => {
    setDrawer(false);
    const cmd = btn.dataset.slash;
    runSlashCommand(cmd);
  };
});
renderQuickCommands(current);

$('#stopBtn').onclick = () => {
  if (viewMode === 'group' && currentGroupId) {
    apiJson(`/api/groups/${currentGroupId}/stop`, {})
      .then(res => { if (res?.group) renderGroupSnapshot(res.group); showToast('已停止本轮发言', 1800); })
      .catch(e => showToast(e.message, 3000));
    return;
  }
  sendChatKey('CtrlC');
};
$('#openNativeTerm').onclick = () => { setDrawer(false); setRawMode(true); };
$('#restartBtn').onclick = async () => {
  const info = AGENT_MAP[current];
  if (!confirm(`确定重启「${info.label}」的 tmux 会话吗？当前未保存的终端上下文会被清空。`)) return;
  setDrawer(false);
  try {
    await apiJson('/chat/' + current, { action: 'restart' });
    showToast(`已重启 ${info.label}`, 2500);
    switchAgent(current);
  } catch (e) {
    showToast(e.message, 4000);
  }
};

/* Raw Terminal Mode (xterm.js) */
const RAW_KEYS = {
  Escape: '\x1b',
  Tab: '\t',
  ShiftTab: '\x1b[Z',
  Up: '\x1b[A',
  Down: '\x1b[B',
  Left: '\x1b[D',
  Right: '\x1b[C',
  PageUp: '\x1b[5~',
  PageDown: '\x1b[6~',
  Enter: '\r',
  CtrlC: '\x03',
};

function sendRaw(packet) {
  if (termWs?.readyState === 1) termWs.send(JSON.stringify(packet));
}

function sendTermWheel(up, lines = 1) {
  if (!terminal || termWs?.readyState !== 1) return;
  const col = Math.max(1, Math.floor((terminal.cols || 80) / 2));
  const row = Math.max(1, Math.floor((terminal.rows || 24) / 2));
  const code = up ? 64 : 65;
  const seq = `\x1b[<${code};${col};${row}M`.repeat(Math.max(1, Math.min(6, lines)));
  sendRaw({ input: seq });
}

function updateTermSizeBadge() {
  const b = $('#termSizeBadge');
  if (b && terminal) b.textContent = `${terminal.cols}×${terminal.rows}`;
}

function applyTermFit(forceSend = false) {
  if (!rawMode || !termOpened || !fit || !terminal) return;
  const host = $('#terminal');
  if (!host || host.clientWidth < 40 || host.clientHeight < 40) return;
  fit.fit();
  terminal.scrollToBottom();
  updateTermSizeBadge();
  const key = `${terminal.cols}x${terminal.rows}`;
  if (forceSend || key !== lastSentTermSize) {
    lastSentTermSize = key;
    sendRaw({ size: [terminal.cols, terminal.rows] });
  }
}

function resizeTerm(immediate = false) {
  clearTimeout(termResizeTimer);
  if (immediate) {
    applyTermFit(false);
    return;
  }
  termResizeTimer = setTimeout(() => applyTermFit(false), 80);
}

let termFontSize = Number(localStorage.getItem('desk.termFont')) ||
  (matchMedia('(max-width: 820px)').matches ? 10.5 : 13.5);

function setTermFont(next) {
  termFontSize = Math.max(8.5, Math.min(20, Math.round(next * 2) / 2));
  localStorage.setItem('desk.termFont', String(termFontSize));
  if (terminal) {
    terminal.options.fontSize = termFontSize;
    requestAnimationFrame(() => applyTermFit(true));
  }
  showToast(`终端字号 ${termFontSize}px`, 1200);
}
if ($('#termFontDown')) $('#termFontDown').onclick = () => setTermFont(termFontSize - 1);
if ($('#termFontUp')) $('#termFontUp').onclick = () => setTermFont(termFontSize + 1);
if ($('#termReconnectBtn')) $('#termReconnectBtn').onclick = () => { if (rawMode) setRawMode(true); };

/* Mobile touch-swipe vertical scrolling for tmux / fullscreen TUI inside xterm.js */
let termTouchY = null;
let termTouchAcc = 0;
let termTouchMoved = false;
const termHostEl = $('#terminal');
if (termHostEl) {
  termHostEl.addEventListener('touchstart', e => {
    if (!rawMode || e.touches.length !== 1) return;
    termTouchY = e.touches[0].clientY;
    termTouchAcc = 0;
    termTouchMoved = false;
  }, { passive: true });
  termHostEl.addEventListener('touchmove', e => {
    if (!rawMode || termTouchY === null || e.touches.length !== 1) return;
    const y = e.touches[0].clientY;
    const dy = y - termTouchY;
    termTouchY = y;
    termTouchAcc += dy;
    const stepPx = 22;
    if (Math.abs(termTouchAcc) >= stepPx) {
      e.preventDefault();
      termTouchMoved = true;
      const ticks = Math.trunc(Math.abs(termTouchAcc) / stepPx);
      // Natural scroll: swipe down -> wheel up (older history); swipe up -> wheel down (newer)
      const scrollUp = termTouchAcc > 0;
      termTouchAcc -= Math.sign(termTouchAcc) * ticks * stepPx;
      sendTermWheel(scrollUp, ticks);
    }
  }, { passive: false });
  termHostEl.addEventListener('touchend', () => {
    if (rawMode && !termTouchMoved && terminal) {
      terminal.focus();
    }
    termTouchY = null;
    termTouchAcc = 0;
    termTouchMoved = false;
  }, { passive: true });
}

async function setRawMode(value) {
  const id = epoch;
  rawMode = value;
  clearTimeout(termResizeTimer);
  lastSentTermSize = '';
  termWs?.close();
  termWs = null;

  $('#terminalWrap').hidden = !value;
  $('#feedWrap').hidden = value;
  $('#composerDock').hidden = value;
  $('#termTab').setAttribute('aria-pressed', String(value));
  $('#chatTab').setAttribute('aria-pressed', String(!value));
  updateScrollBtn();

  if (!value) return;

  const info = AGENT_MAP[current];
  if ($('#termLabel')) $('#termLabel').textContent = `${info.label} · 终端`;

  try {
    await Promise.all([loadScript('/xterm.js'), loadScript('/fit.js')]);
    if (!rawMode || epoch !== id) return;
    if (!termOpened) {
      terminal = new Terminal({
        fontSize: termFontSize,
        lineHeight: 1.15,
        letterSpacing: 0,
        fontFamily: 'ui-monospace, "SF Mono", Menlo, Monaco, Consolas, monospace',
        cursorBlink: true,
        cursorStyle: 'bar',
        scrollback: 5000,
        customGlyphs: true,
        macOptionIsMeta: true,
        theme: {
          background: '#0d1117',
          foreground: '#e6edf3',
          cursor: '#58a6ff',
          selectionBackground: 'rgba(88, 166, 255, 0.28)',
          black: '#161b22',
          red: '#ff7b72',
          green: '#3fb950',
          yellow: '#d29922',
          blue: '#58a6ff',
          magenta: '#bc8cff',
          cyan: '#39c5cf',
          white: '#b1bac4',
          brightBlack: '#6e7681',
          brightRed: '#ffa198',
          brightGreen: '#56d364',
          brightYellow: '#e3b341',
          brightBlue: '#79c0ff',
          brightMagenta: '#d2a8ff',
          brightCyan: '#56d4dd',
          brightWhite: '#f0f6fc',
        },
      });
      fit = new FitAddon.FitAddon();
      terminal.loadAddon(fit);
      terminal.open($('#terminal'));
      terminal.onData(data => sendRaw({ input: data }));
      termOpened = true;
    }
  } catch (e) {
    showToast(e.message, 4000);
    return;
  }

  // Wait for layout settle so FitAddon computes exact cols/rows BEFORE connecting tmux
  await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
  if (!rawMode || epoch !== id) return;
  terminal.reset();
  fit.fit();
  terminal.scrollToBottom();
  updateTermSizeBadge();
  const initCols = Math.max(20, terminal.cols || 110);
  const initRows = Math.max(8, terminal.rows || 36);
  lastSentTermSize = `${initCols}x${initRows}`;

  const proto = location.protocol === 'https:' ? 'wss://' : 'ws://';
  const s = new WebSocket(`${proto}${location.host}/terminal/${current}?cols=${initCols}&rows=${initRows}`);
  termWs = s;
  s.binaryType = 'arraybuffer';
  s.onmessage = e => {
    if (termWs === s) terminal.write(new Uint8Array(e.data));
  };
  s.onclose = () => {
    if (termWs === s) showToast('终端连接已断开，点「重连」恢复', 3500);
  };
  const isTouchDevice = matchMedia('(pointer: coarse)').matches;
  await new Promise(resolve => {
    let settled = false;
    const done = () => { if (!settled) { settled = true; resolve(); } };
    const timer = setTimeout(done, 1200);
    s.onopen = () => {
      if (termWs === s) {
        applyTermFit(true);
        setTimeout(() => { if (termWs === s) applyTermFit(true); }, 140);
        setTimeout(() => { if (termWs === s) applyTermFit(false); }, 380);
        // On touch devices, avoid auto-focusing xterm so the soft keyboard doesn't cover bottom menus (/model)
        if (!isTouchDevice) terminal.focus();
      }
      clearTimeout(timer);
      setTimeout(done, 120);
    };
    s.onerror = () => { clearTimeout(timer); done(); };
  });
}

new ResizeObserver(() => resizeTerm(false)).observe($('#terminal'));
window.addEventListener('orientationchange', () => setTimeout(() => applyTermFit(true), 260));
document.querySelectorAll('[data-raw-key]').forEach(btn => {
  btn.onclick = () => sendRaw({ input: RAW_KEYS[btn.dataset.rawKey] });
});

$('#chatTab').onclick = () => setRawMode(false);
$('#termTab').onclick = () => setRawMode(true);
$('#connDot').onclick = () => { if (!connected) switchAgent(current); };

/* ================= Group Meeting Room (组会群聊) ================= */
function closeGroupWs() {
  if (groupWs) {
    groupWs.onclose = null;
    groupWs.onerror = null;
    groupWs.onmessage = null;
    groupWs.close();
    groupWs = null;
  }
}

function renderGroupList(items) {
  cachedGroups = items || [];
  const box = $('#groupList');
  if (!box) return;
  if (!cachedGroups.length) {
    box.innerHTML = `<div class="group-empty">${t('cabinet.empty')}</div>`;
    return;
  }
  const frag = document.createDocumentFragment();
  for (const g of cachedGroups) {
    const btn = document.createElement('button');
    btn.type = 'button';
    const isAct = viewMode === 'group' && g.id === currentGroupId;
    btn.className = 'group-item' + (isAct ? ' active' : '');
    btn.setAttribute('role', 'option');
    btn.setAttribute('aria-selected', String(isAct));
    const tagsHtml = (g.members || [])
      .map(a => AGENT_MAP[a] ? `<span class="group-mini-tag" data-agent="${a}">${AGENT_MAP[a].short}</span>` : '')
      .join('');
    btn.innerHTML = `
      <span class="group-icon">阁</span>
      <div class="group-item-body">
        <div class="group-item-top">
          <span class="group-item-name"></span>
          <span class="mini-dot ${g.busy ? 'busy' : 'online'}"></span>
        </div>
        <div class="group-item-badges">${tagsHtml}<span class="group-item-time"></span></div>
      </div>`;
    btn.querySelector('.group-item-name').textContent = g.title || '未命名内阁会议';
    btn.querySelector('.group-item-time').textContent = formatRelTime(g.updated_at);
    btn.onclick = () => {
      setDrawer(false);
      openGroup(g.id);
    };
    frag.append(btn);
  }
  box.replaceChildren(frag);
}

async function refreshGroups() {
  try {
    const res = await apiJson('/api/groups');
    if (res?.groups) renderGroupList(res.groups);
  } catch (_) {}
}

async function createNewGroup() {
  setDrawer(false);
  const name = prompt('给本次内阁会议起个议题名称（留空则自动命名）：', '');
  if (name === null) return;
  try {
    const res = await apiJson('/api/groups', {
      title: name.trim(),
      members: ['codex', 'claude', 'antigravity'],
    });
    if (res?.group?.id) {
      await refreshGroups();
      openGroup(res.group.id);
      showToast('内阁会议已开启，可随时增删成员或点名议事', 2600);
    }
  } catch (e) {
    showToast(e.message || '创建内阁会议失败', 3500);
  }
}
if ($('#newGroupBtn')) $('#newGroupBtn').onclick = createNewGroup;

function renderGroupBars(grp) {
  const members = grp.members || [];
  // Keep selected targets synced with current member roster
  const validSel = groupSelectedTargets.filter(a => members.includes(a));
  groupSelectedTargets = validSel.length ? validSel : [...members];
  groupMode = grp.default_mode || groupMode || 'parallel';

  // 1. Member roster pills (add/remove any of the 4 agents dynamically)
  const mp = $('#groupMemberPills');
  if (mp) {
    const frag = document.createDocumentFragment();
    for (const a of AGENTS) {
      const inRoom = members.includes(a.id);
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'gb-member-pill' + (inRoom ? ' in' : '');
      b.title = inRoom ? `点击将 ${agentLabel(a.id)} 移出本次组会` : `点击邀请 ${agentLabel(a.id)} 加入本次组会`;
      b.innerHTML = `<span class="gb-member-dot" data-agent="${a.id}">${a.short}</span><span></span>`;
      b.querySelector('span:last-child').textContent = (inRoom ? '' : '+ ') + agentLabel(a.id);
      b.onclick = async () => {
        const next = inRoom ? members.filter(x => x !== a.id) : [...members, a.id];
        if (!next.length) {
          showToast('组会至少保留 1 位 Agent', 2000);
          return;
        }
        try {
          const res = await apiJson(`/api/groups/${grp.id}`, { members: next });
          if (res?.group) {
            if (!inRoom && !groupSelectedTargets.includes(a.id)) groupSelectedTargets.push(a.id);
            renderGroupSnapshot(res.group);
            refreshGroups();
          }
        } catch (e) {
          showToast(e.message, 3000);
        }
      };
      frag.append(b);
    }
    mp.replaceChildren(frag);
  }

  // 2. Attached solo chat context chips
  const ctxRow = $('#groupCtxRow');
  const ctxChips = $('#groupCtxChips');
  const refs = grp.context_refs || [];
  if (ctxRow && ctxChips) {
    ctxRow.hidden = !refs.length;
    const frag = document.createDocumentFragment();
    for (const r of refs) {
      const chip = document.createElement('span');
      chip.className = 'gb-ctx-chip';
      const ag = AGENT_MAP[r.agent];
      const lbl = document.createElement('span');
      lbl.textContent = `${ag ? ag.short : r.agent} · ${r.title || r.session_id.slice(0, 8)}`;
      const rm = document.createElement('button');
      rm.type = 'button';
      rm.textContent = '×';
      rm.title = '移除该背景记录';
      rm.onclick = async () => {
        const nextRefs = refs.filter(x => !(x.agent === r.agent && x.session_id === r.session_id));
        const res = await apiJson(`/api/groups/${grp.id}`, { context_refs: nextRefs }).catch(() => null);
        if (res?.group) renderGroupSnapshot(res.group);
      };
      chip.append(lbl, rm);
      frag.append(chip);
    }
    ctxChips.replaceChildren(frag);
  }

  // 3. Per-turn responder selector above composer
  const tp = $('#groupTargetPills');
  if (tp) {
    const frag = document.createDocumentFragment();
    const allSelected = members.length > 0 && members.every(a => groupSelectedTargets.includes(a));
    const allBtn = document.createElement('button');
    allBtn.type = 'button';
    allBtn.className = 'gt-pill' + (allSelected ? ' active' : '');
    allBtn.textContent = t('group.all');
    allBtn.onclick = () => {
      groupSelectedTargets = [...members];
      renderGroupBars(currentGroup);
      updateSendState();
    };
    frag.append(allBtn);

    for (const id of members) {
      const a = AGENT_MAP[id];
      if (!a) continue;
      const sel = groupSelectedTargets.includes(id);
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'gt-pill' + (sel ? ' active' : '');
      b.dataset.agent = id;
      b.textContent = agentLabel(id);
      b.onclick = () => {
        if (sel) {
          if (groupSelectedTargets.length === 1) {
            showToast('至少选择 1 位回答的 Agent', 1800);
            return;
          }
          groupSelectedTargets = groupSelectedTargets.filter(x => x !== id);
        } else {
          groupSelectedTargets = [...groupSelectedTargets, id];
        }
        renderGroupBars(currentGroup);
        updateSendState();
      };
      frag.append(b);
    }
    tp.replaceChildren(frag);
  }

  const modeBtn = $('#groupModeBtn');
  if (modeBtn) {
    modeBtn.textContent = groupMode === 'sequential' ? t('group.mode_relay') : t('group.mode_parallel');
    modeBtn.title = t('group.mode_title');
  }
}

if ($('#groupModeBtn')) {
  $('#groupModeBtn').onclick = () => {
    groupMode = groupMode === 'parallel' ? 'sequential' : 'parallel';
    if (currentGroup) {
      currentGroup.default_mode = groupMode;
      renderGroupBars(currentGroup);
      $('#statusWhisper').textContent = `内阁会议 · ${currentGroup.members.length} 位成员 · ${groupMode === 'sequential' ? '接力议事' : '并发议事'}`;
    }
  };
}

if ($('#groupRenameBtn')) {
  $('#groupRenameBtn').onclick = async () => {
    if (!currentGroup) return;
    const next = prompt('修改组会名称：', currentGroup.title || '');
    if (next === null || !next.trim()) return;
    try {
      const res = await apiJson(`/api/groups/${currentGroup.id}`, { title: next.trim() });
      if (res?.group) {
        renderGroupSnapshot(res.group);
        refreshGroups();
      }
    } catch (e) {
      showToast(e.message, 3000);
    }
  };
}

if ($('#groupDeleteBtn')) {
  $('#groupDeleteBtn').onclick = async () => {
    if (!currentGroup) return;
    if (!confirm(`确定删除组会「${currentGroup.title}」吗？组会记录将被移除（不影响各 Agent 单聊）。`)) return;
    try {
      const r = await fetch(`/api/groups/${currentGroup.id}`, { method: 'DELETE' });
      if (!r.ok) throw Error('删除失败');
      await refreshGroups();
      switchAgent(current);
      showToast('已删除该组会', 2000);
    } catch (e) {
      showToast(e.message, 3000);
    }
  };
}

function renderGroupSnapshot(grp) {
  if (viewMode !== 'group' || grp.id !== currentGroupId) return;
  currentGroup = grp;

  $('#title').textContent = grp.title || t('cabinet.title');
  $('#activeAvatar').textContent = '阁';
  $('#activeAvatar').setAttribute('data-agent', 'group');
  const mLabels = (grp.members || []).map(a => agentLabel(a)).join(' · ');
  $('#subtitle').textContent = t('group.subtitle', { m: (grp.members || []).length, c: (grp.messages || []).length });
  $('#statusWhisper').textContent = t('group.whisper', {
    members: mLabels,
    mode: groupMode === 'sequential' ? t('group.mode_relay_txt') : t('group.mode_parallel_txt'),
  });
  input.placeholder = t('group.input_ph');

  renderGroupBars(grp);
  renderProgressCard(grp);
  if (grp.busy) setConnVisual('busy', t('status.cabinet_busy'));
  else setConnVisual('ok', t('status.cabinet_live'));
  updateSendState();

  const msgs = grp.messages || [];
  const sig = `grp:${window.DeskI18n?.lang || 'zh'}:${grp.id}:${formatted ? 1 : 0}:${JSON.stringify(msgs)}`;
  if (sig === previousSig) return;

  const atBottom = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 110;
  const descriptors = [];

  if (!msgs.length) {
    descriptors.push({
      sig: `grp-welcome:${grp.id}:${(grp.members || []).join(',')}`,
      build: () => {
        const panel = document.createElement('div');
        panel.className = 'welcome-panel';
        panel.innerHTML = `
          <div class="welcome-head">
            <span class="avatar" data-agent="group">阁</span>
            <div>
              <div class="welcome-title">${grp.title || '内阁会议'}</div>
              <div class="welcome-sub">顶部可随时增删参会成员或引入单聊背景；输入框上方可点选本轮由谁回答（单选或多人并发/接力）</div>
            </div>
          </div>`;
        return panel;
      },
    });
  } else {
    for (const m of msgs) {
      if (m.role === 'system') {
        descriptors.push({
          sig: `gsys:${m.id}:${m.text}`,
          build: () => {
            const div = document.createElement('div');
            div.className = 'group-sys-note';
            const sp = document.createElement('span');
            sp.textContent = m.text;
            div.append(sp);
            if (m.agent && AGENT_MAP[m.agent]) {
              const go = document.createElement('button');
              go.type = 'button';
              go.textContent = `前往 ${AGENT_MAP[m.agent].label} ↗`;
              go.onclick = () => switchAgent(m.agent);
              div.append(go);
            }
            return div;
          },
        });
        continue;
      }

      descriptors.push({
        sig: `gmsg:${m.id}:${formatted ? 1 : 0}:${m.text}:${m.duration_s || ''}`,
        build: () => {
          const wrap = document.createElement('article');
          wrap.className = 'msg ' + m.role;
          if (m.role === 'user') {
            const bub = document.createElement('div');
            bub.className = 'bubble';
            bub.textContent = m.text;
            wrap.append(bub);
            if (m.targets?.length) {
              const tag = document.createElement('div');
              tag.className = 'msg-target-tag';
              const names = m.targets.map(a => AGENT_MAP[a]?.label || a).join(' · ');
              const modeStr = m.mode === 'sequential' ? t('group.mode_relay_txt') : t('group.mode_parallel_txt');
              tag.textContent = isEn() ? `To: ${names} (${modeStr})` : `点名：${names}（${modeStr}）`;
              wrap.append(tag);
            }
          } else {
            const ag = AGENT_MAP[m.agent] || { short: 'AI', label: m.agent || 'Agent' };
            const head = document.createElement('div');
            head.className = 'msg-head';
            const auth = document.createElement('div');
            auth.className = 'msg-author';
            auth.innerHTML = `<span class="mini-badge" data-agent="${m.agent || 'codex'}">${ag.short}</span><span></span>`;
            auth.querySelector('span:last-child').textContent = ag.label;
            if (m.duration_s) {
              const ms = document.createElement('span');
              ms.className = 'msg-meta';
              ms.textContent = `· ${m.duration_s}s`;
              auth.append(ms);
            }
            const acts = document.createElement('div');
            acts.className = 'msg-head-actions';
            const disp = document.createElement('button');
            disp.type = 'button';
            disp.className = 'dispatch-msg-btn';
            disp.textContent = t('group.dispatch_btn');
            disp.onclick = () => openDispatchModal(m.agent, m.text);
            const cp = document.createElement('button');
            cp.type = 'button';
            cp.className = 'copy-msg-btn';
            cp.textContent = t('feed.copy');
            cp.onclick = () => copyText(m.text, cp);
            acts.append(disp, cp);
            head.append(auth, acts);

            const body = document.createElement('div');
            body.className = 'body';
            renderMarkdownInto(body, m.text);
            wrap.append(head, body);
          }
          return wrap;
        },
      });
    }
  }

  for (let i = 0; i < descriptors.length; i++) {
    const desc = descriptors[i];
    const existing = feed.children[i];
    if (existing && existing.dataset.sig === desc.sig) continue;
    const nextNode = desc.build();
    nextNode.dataset.sig = desc.sig;
    if (existing) feed.replaceChild(nextNode, existing);
    else feed.appendChild(nextNode);
  }
  while (feed.children.length > descriptors.length) {
    feed.lastElementChild.remove();
  }

  previousSig = sig;
  syncLiveTimers();
  if (atBottom) feed.scrollTop = feed.scrollHeight;
  updateScrollBtn();
}

function openGroupWs(gid, id) {
  closeGroupWs();
  const proto = location.protocol === 'https:' ? 'wss://' : 'ws://';
  const ws = new WebSocket(`${proto}${location.host}/ws/group/${gid}`);
  groupWs = ws;
  ws.onmessage = e => {
    if (id !== epoch || groupWs !== ws || viewMode !== 'group') return;
    try {
      const pkt = JSON.parse(e.data);
      if (pkt.type === 'group_snapshot' && pkt.data) {
        renderGroupSnapshot(pkt.data);
        refreshGroups();
      }
    } catch (_) {}
  };
  ws.onclose = () => {
    if (id === epoch && groupWs === ws && viewMode === 'group') {
      groupWs = null;
      setTimeout(() => { if (id === epoch && viewMode === 'group') openGroupWs(gid, id); }, 2000);
    }
  };
}

async function openGroup(gid) {
  const id = ++epoch;
  clearTimeout(pollTimer);
  closeChatWs();
  closeGroupWs();
  if (viewMode === 'agent') drafts.set(current, input.value);
  else if (currentGroupId) drafts.set('group:' + currentGroupId, input.value);

  viewMode = 'group';
  currentGroupId = gid;
  currentGroup = null;
  latest = null;
  previousSig = '';
  clearPendingTurn();
  setRawMode(false);
  $('#alertBanner').hidden = true;
  renderProgressCard(null);
  if ($('#viewSwitch')) $('#viewSwitch').hidden = true;
  if ($('#groupBar')) $('#groupBar').hidden = false;
  if ($('#groupTargetBar')) $('#groupTargetBar').hidden = false;

  input.value = drafts.get('group:' + gid) || '';
  autoResizeInput();
  renderGroupList(cachedGroups);
  refreshOverview();
  feed.innerHTML = '<div class="empty-state"><div class="spinner"></div><p>正在进入组会…</p></div>';

  try {
    const grp = await apiJson(`/api/groups/${gid}`);
    if (id !== epoch) return;
    groupSelectedTargets = [...(grp.members || [])];
    groupMode = grp.default_mode || 'parallel';
    renderGroupSnapshot(grp);
    openGroupWs(gid, id);
  } catch (e) {
    if (id !== epoch) return;
    showToast(e.message || '打开组会失败', 4000);
    switchAgent(current);
  }
}

async function sendGroupMessage(text) {
  if (!currentGroupId || sending || !text.trim()) return false;
  if (!groupSelectedTargets.length) {
    showToast('请先选择至少 1 位参与回答的 Agent', 2200);
    return false;
  }
  sending = true;
  updateSendState();
  const hadDraft = input.value.trim() === text.trim();
  if (hadDraft) {
    input.value = '';
    drafts.delete('group:' + currentGroupId);
    autoResizeInput();
    updateSendState();
  }
  try {
    const res = await apiJson(`/api/groups/${currentGroupId}/send`, {
      text,
      targets: groupSelectedTargets,
      mode: groupMode,
    });
    if (res?.group) renderGroupSnapshot(res.group);
    refreshGroups();
    return true;
  } catch (e) {
    if (hadDraft && !input.value) {
      input.value = text;
      autoResizeInput();
    }
    showToast(e.message || '发送失败', 3500);
    return false;
  } finally {
    sending = false;
    updateSendState();
  }
}

/* Modals: Dispatch & Context Reference */
document.querySelectorAll('[data-close-modal]').forEach(btn => {
  btn.onclick = () => {
    const m = $('#' + btn.dataset.closeModal);
    if (m) m.hidden = true;
  };
});
document.querySelectorAll('.desk-modal').forEach(modal => {
  modal.onclick = e => { if (e.target === modal) modal.hidden = true; };
});

function renderDispatchAgents() {
  const grid = $('#dispatchAgentGrid');
  if (!grid) return;
  const frag = document.createDocumentFragment();
  for (const a of AGENTS) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'dm-agent-btn' + (a.id === dispatchTargetAgent ? ' active' : '');
    b.innerHTML = `<span class="mini-badge" data-agent="${a.id}">${a.short}</span><span></span>`;
    b.querySelector('span:last-child').textContent = a.label;
    b.onclick = () => {
      dispatchTargetAgent = a.id;
      renderDispatchAgents();
    };
    frag.append(b);
  }
  grid.replaceChildren(frag);
}

function openDispatchModal(sourceAgent, sourceText) {
  dispatchTargetAgent = sourceAgent && AGENT_MAP[sourceAgent] ? sourceAgent : 'claude';
  renderDispatchAgents();
  const title = currentGroup?.title || '内阁会议';
  const who = AGENT_MAP[sourceAgent]?.label || '内阁会议';
  $('#dispatchText').value = `【来自内阁会议《${title}》的任务派发】\n以下为内阁会议讨论确认的方案要点（${who} 发言）：\n\n${sourceText}\n\n请你据此开始具体执行，如有需确认的细节先简洁告知我。`;
  $('#dispatchModal').hidden = false;
}

if ($('#dispatchConfirmBtn')) {
  $('#dispatchConfirmBtn').onclick = async () => {
    if (!currentGroupId) return;
    const text = $('#dispatchText').value.trim();
    if (!text) return;
    const btn = $('#dispatchConfirmBtn');
    btn.disabled = true;
    btn.textContent = '正在派发…';
    try {
      await apiJson(`/api/groups/${currentGroupId}/dispatch`, {
        agent: dispatchTargetAgent,
        text,
      });
      $('#dispatchModal').hidden = true;
      showToast(`已派发给 ${AGENT_MAP[dispatchTargetAgent].label} 执行`, 2600);
      switchAgent(dispatchTargetAgent);
    } catch (e) {
      showToast(e.message || '派发失败', 4000);
    } finally {
      btn.disabled = false;
      btn.textContent = '发送并切到该 Agent 单聊';
    }
  };
}

async function renderCtxSessionList(agentName) {
  ctxPickerAgent = agentName;
  const tabs = $('#ctxAgentTabs');
  if (tabs) {
    const frag = document.createDocumentFragment();
    for (const a of AGENTS) {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'dm-tab' + (a.id === ctxPickerAgent ? ' active' : '');
      b.textContent = a.label;
      b.onclick = () => renderCtxSessionList(a.id);
      frag.append(b);
    }
    tabs.replaceChildren(frag);
  }

  const list = $('#ctxSessionList');
  if (!list) return;
  list.innerHTML = '<div class="history-empty">加载聊天记录中…</div>';
  try {
    const res = await apiJson('/api/sessions/' + agentName);
    const items = (res?.sessions || []).filter(s => !s.archived);
    const refs = currentGroup?.context_refs || [];
    if (!items.length) {
      list.innerHTML = '<div class="history-empty">该 Agent 暂无可引入的记录</div>';
      return;
    }
    const frag = document.createDocumentFragment();
    for (const s of items) {
      const linked = refs.some(r => r.agent === agentName && r.session_id === s.id);
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'dm-session-item' + (linked ? ' linked' : '');
      b.innerHTML = `<span></span><span style="flex-shrink:0;font-size:11.5px;opacity:.75"></span>`;
      b.querySelector('span:first-child').textContent = s.title || s.id;
      b.querySelector('span:last-child').textContent = linked ? '✓ 已引入' : '+ 引入';
      b.onclick = async () => {
        if (!currentGroup) return;
        const curRefs = currentGroup.context_refs || [];
        const nextRefs = linked
          ? curRefs.filter(r => !(r.agent === agentName && r.session_id === s.id))
          : [...curRefs, { agent: agentName, session_id: s.id, title: s.title || s.id }];
        const upd = await apiJson(`/api/groups/${currentGroup.id}`, { context_refs: nextRefs }).catch(() => null);
        if (upd?.group) {
          renderGroupSnapshot(upd.group);
          renderCtxSessionList(agentName);
        }
      };
      frag.append(b);
    }
    list.replaceChildren(frag);
  } catch (_) {
    list.innerHTML = '<div class="history-empty">读取失败</div>';
  }
}

if ($('#groupAddCtxBtn')) {
  $('#groupAddCtxBtn').onclick = () => {
    $('#ctxRefModal').hidden = false;
    renderCtxSessionList(ctxPickerAgent);
  };
}

/* ================= On-Demand Live GPU Monitor (GPUs Top) ================= */
let gpuWs = null;
let gpuModalOpen = false;

function closeGpuWs() {
  if (gpuWs) {
    gpuWs.onopen = null;
    gpuWs.onmessage = null;
    gpuWs.onerror = null;
    gpuWs.onclose = null;
    try { gpuWs.close(); } catch (_) {}
    gpuWs = null;
  }
}

function gpuLevelClass(pct) {
  if (pct >= 80) return 'high';
  if (pct >= 35) return 'mid';
  return 'low';
}

function fmtGiB(mib) {
  return `${(Number(mib || 0) / 1024).toFixed(1)}G`;
}

function renderGpuSnapshot(data) {
  const sumEl = $('#gpuSummary');
  const bodyEl = $('#gpuBody');
  const timeEl = $('#gpuUpdateTime');
  const dotEl = $('#gpuLiveDot');
  if (!bodyEl) return;

  if (dotEl) dotEl.className = 'gpu-live-dot live';
  if (timeEl && data?.ts) {
    const d = new Date(data.ts * 1000);
    timeEl.textContent = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}:${String(d.getSeconds()).padStart(2, '0')}`;
  }
  if (sumEl) {
    sumEl.innerHTML = `
      <span class="gpu-sum-pill">${t('gpu.online_gpus', { n: data.total_gpus || 0 })}</span>
      <span class="gpu-sum-pill ok">${t('gpu.free_gpus', { n: data.free_gpus || 0 })}</span>
      <span class="gpu-sum-pill mine">${t('gpu.my_jobs', { n: data.mine_procs || 0 })}</span>`;
  }

  const frag = document.createDocumentFragment();
  for (const node of data.nodes || []) {
    const card = document.createElement('section');
    card.className = 'gpu-node-card' + (node.online ? '' : ' offline');
    const hdr = document.createElement('div');
    hdr.className = 'gpu-node-head';
    hdr.innerHTML = `
      <div class="gpu-node-name">
        <span class="mini-dot ${node.online ? 'online' : 'alert'}"></span>
        <span></span>
        <span class="gpu-node-desc"></span>
      </div>
      <span class="gpu-node-status"></span>`;
    hdr.querySelector('.gpu-node-name span:nth-child(2)').textContent = node.label || node.id;
    hdr.querySelector('.gpu-node-desc').textContent = node.desc || '';
    hdr.querySelector('.gpu-node-status').textContent = node.online ? `${node.gpus.length} GPU` : (node.error || '离线');
    card.append(hdr);

    if (node.online && node.gpus?.length) {
      const list = document.createElement('div');
      list.className = 'gpu-list';
      for (const g of node.gpus) {
        const util = Math.max(0, Math.min(100, Number(g.util ?? 0)));
        const memPct = Math.max(0, Math.min(100, Math.round((g.mem_used / Math.max(1, g.mem_total)) * 100)));
        const tempCls = (g.temp || 0) >= 85 ? 'hot' : (g.temp || 0) >= 70 ? 'warm' : 'cool';
        const pwrText = g.power_draw != null && g.power_limit != null
          ? `${Math.round(g.power_draw)}/${Math.round(g.power_limit)}W`
          : '';

        const row = document.createElement('div');
        row.className = 'gpu-row';
        row.innerHTML = `
          <div class="gpu-row-top">
            <span class="gpu-idx">GPU ${g.index}</span>
            <span class="gpu-model"></span>
            <span class="gpu-metrics">
              <span class="gpu-temp ${tempCls}">${g.temp != null ? g.temp + '°C' : '—'}</span>
              ${pwrText ? `<span class="gpu-pwr">${pwrText}</span>` : ''}
            </span>
          </div>
          <div class="gpu-bars">
            <div class="gpu-bar-item">
              <span class="gpu-bar-lbl">${t('gpu.util')}</span>
              <div class="gpu-bar-track"><div class="gpu-bar-fill ${gpuLevelClass(util)}" style="width:${util}%"></div></div>
              <span class="gpu-bar-val">${util}%</span>
            </div>
            <div class="gpu-bar-item">
              <span class="gpu-bar-lbl">${t('gpu.vram')}</span>
              <div class="gpu-bar-track"><div class="gpu-bar-fill ${gpuLevelClass(memPct)}" style="width:${memPct}%"></div></div>
              <span class="gpu-bar-val">${fmtGiB(g.mem_used)} / ${fmtGiB(g.mem_total)}</span>
            </div>
          </div>`;
        row.querySelector('.gpu-model').textContent = g.name || 'GPU';

        const procsWrap = document.createElement('div');
        procsWrap.className = 'gpu-procs';
        if (g.procs?.length) {
          for (const p of g.procs) {
            const tag = document.createElement('span');
            tag.className = 'gpu-proc-tag' + (p.mine ? ' mine' : '');
            const memTxt = p.mem > 0 ? ` ${fmtGiB(p.mem)}` : '';
            tag.textContent = `${p.user === 'win' ? p.cmd : `${p.user} · ${p.cmd}`}${memTxt}`;
            procsWrap.append(tag);
          }
        } else {
          const idle = document.createElement('span');
          idle.className = 'gpu-proc-tag idle';
          idle.textContent = t('gpu.idle');
          procsWrap.append(idle);
        }
        row.append(procsWrap);
        list.append(row);
      }
      card.append(list);
    }
    frag.append(card);
  }
  const prevScroll = bodyEl.scrollTop;
  bodyEl.replaceChildren(frag);
  bodyEl.scrollTop = prevScroll;
}

function connectGpuWs() {
  closeGpuWs();
  if (!gpuModalOpen) return;
  const dotEl = $('#gpuLiveDot');
  const timeEl = $('#gpuUpdateTime');
  if (dotEl) dotEl.className = 'gpu-live-dot';
  if (timeEl) timeEl.textContent = '采集中…';

  const proto = location.protocol === 'https:' ? 'wss://' : 'ws://';
  const ws = new WebSocket(`${proto}${location.host}/ws/gpu`);
  gpuWs = ws;
  ws.onmessage = e => {
    if (gpuWs !== ws || !gpuModalOpen) return;
    try {
      const pkt = JSON.parse(e.data);
      if (pkt.type === 'gpu' && pkt.data) renderGpuSnapshot(pkt.data);
    } catch (_) {}
  };
  ws.onclose = () => {
    if (gpuWs === ws) {
      gpuWs = null;
      if (dotEl) dotEl.className = 'gpu-live-dot';
      if (gpuModalOpen && document.visibilityState === 'visible') {
        if (timeEl) timeEl.textContent = '重连中…';
        setTimeout(() => { if (gpuModalOpen && !gpuWs) connectGpuWs(); }, 2000);
      }
    }
  };
}

function openGpuMonitor() {
  const modal = $('#gpuModal');
  if (!modal) return;
  gpuModalOpen = true;
  modal.hidden = false;
  connectGpuWs();
}

function closeGpuMonitor() {
  const modal = $('#gpuModal');
  gpuModalOpen = false;
  if (modal) modal.hidden = true;
  closeGpuWs();
}

if ($('#gpuBtn')) $('#gpuBtn').onclick = openGpuMonitor;
if ($('#gpuCloseBtn')) $('#gpuCloseBtn').onclick = closeGpuMonitor;
if ($('#gpuDoneBtn')) $('#gpuDoneBtn').onclick = closeGpuMonitor;
if ($('#gpuRefreshBtn')) {
  $('#gpuRefreshBtn').onclick = () => {
    if (gpuWs?.readyState === 1) {
      gpuWs.send(JSON.stringify({ type: 'refresh' }));
      if ($('#gpuUpdateTime')) $('#gpuUpdateTime').textContent = '刷新中…';
    } else if (gpuModalOpen) {
      connectGpuWs();
    }
  };
}
if ($('#gpuModal')) {
  $('#gpuModal').onclick = e => {
    if (e.target === $('#gpuModal')) closeGpuMonitor();
  };
}
document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && gpuModalOpen) closeGpuMonitor();
});
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'hidden') {
    if (gpuWs) closeGpuWs();
  } else if (gpuModalOpen && !gpuWs) {
    connectGpuWs();
  }
});

/* ================= Native Web Push + Notification Switch & Presence Tracker ================= */
const clientId = 'c_' + Math.random().toString(36).slice(2, 10) + Date.now().toString(36).slice(-4);
let notifyMeta = { enabled: false, channel: 'webpush', has_target: false, push_count: 0, push_devices: [], only_when_away: true, min_busy_sec: 20 };
let swRegistration = null;

const NOTIFY_HINTS = {
  webpush: { label: '', placeholder: '', hint: '' },
  bark: {
    label: 'Bark 推送地址（或 Key）',
    placeholder: 'https://api.day.app/你的Key/',
    hint: 'iPhone 安装 Bark 后复制主页链接粘贴即可。',
  },
  pushplus: {
    label: 'PushPlus Token',
    placeholder: '32 位 Token',
    hint: 'pushplus.plus 微信扫码获取 Token。',
  },
  serverchan: {
    label: 'Server酱 SendKey',
    placeholder: 'SCTxxxxxxxxxxxxxxxx',
    hint: 'sct.ftqq.com 获取 SendKey。',
  },
  wecom: {
    label: '企业微信机器人 Webhook URL',
    placeholder: 'https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=...',
    hint: '在企业微信内部群添加群机器人后复制 Webhook 地址。',
  },
};

function urlBase64ToUint8Array(base64String) {
  const padding = '='.repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/');
  const raw = atob(base64);
  const out = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; ++i) out[i] = raw.charCodeAt(i);
  return out;
}

function detectDeviceLabel() {
  const ua = navigator.userAgent || '';
  const isIOS = /iPhone|iPad|iPod/i.test(ua);
  const isMac = /Macintosh/i.test(ua);
  const isWin = /Windows/i.test(ua);
  const isAndroid = /Android/i.test(ua);
  const browser = /Edg\//i.test(ua) ? 'Edge'
    : /Chrome|CriOS/i.test(ua) ? 'Chrome'
    : /Safari/i.test(ua) ? 'Safari'
    : /Firefox/i.test(ua) ? 'Firefox' : 'Browser';
  const os = isIOS ? 'iPhone' : isAndroid ? 'Android' : isMac ? 'Mac' : isWin ? 'Windows' : 'Linux';
  const pwa = (window.navigator.standalone || matchMedia('(display-mode: standalone)').matches) ? ' PWA' : '';
  return `${os} · ${browser}${pwa}`;
}

function isIosNonStandalone() {
  const ua = navigator.userAgent || '';
  const isIOS = /iPhone|iPad|iPod/i.test(ua);
  const standalone = Boolean(window.navigator.standalone || matchMedia('(display-mode: standalone)').matches);
  return isIOS && !standalone;
}

async function ensureServiceWorker() {
  if (!('serviceWorker' in navigator)) return null;
  if (swRegistration) return swRegistration;
  try {
    swRegistration = await navigator.serviceWorker.register('/sw.js', { scope: '/' });
    await navigator.serviceWorker.ready;
    return swRegistration;
  } catch (_) {
    return null;
  }
}

async function getCurrentPushSub() {
  const reg = await ensureServiceWorker();
  if (!reg?.pushManager) return null;
  try {
    return await reg.pushManager.getSubscription();
  } catch (_) {
    return null;
  }
}

async function refreshWebPushUi() {
  const btn = $('#webpushActionBtn');
  const subHint = $('#webpushSubHint');
  const iosGuide = $('#webpushIosGuide');
  const devBox = $('#webpushDevices');
  if (!btn) return;

  const devs = notifyMeta.push_devices || [];
  if (devBox) {
    if (devs.length) {
      devBox.textContent = t('notify.devices', { n: devs.length, list: devs.map(d => d.label).join(', ') });
      devBox.hidden = false;
    } else {
      devBox.textContent = t('notify.no_devices');
      devBox.hidden = false;
    }
  }

  if (isIosNonStandalone()) {
    if (iosGuide) iosGuide.hidden = false;
    btn.disabled = true;
    btn.textContent = t('notify.wp_ios_btn');
    btn.className = 'tiny-btn';
    return;
  }
  if (iosGuide) iosGuide.hidden = true;

  if (!('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window)) {
    btn.disabled = true;
    btn.textContent = t('notify.wp_unsupported');
    btn.className = 'tiny-btn';
    return;
  }

  if (Notification.permission === 'denied') {
    btn.disabled = true;
    btn.textContent = t('notify.wp_denied');
    btn.className = 'tiny-btn';
    if (subHint) subHint.textContent = t('notify.wp_denied_hint');
    return;
  }

  const sub = await getCurrentPushSub();
  btn.disabled = false;
  if (sub) {
    btn.textContent = t('notify.wp_disable');
    btn.className = 'tiny-btn';
    if (subHint) subHint.textContent = t('notify.wp_enabled_hint');
  } else {
    btn.textContent = t('notify.wp_enable');
    btn.className = 'tiny-btn primary';
    if (subHint) subHint.textContent = t('notify.wp_disabled_hint');
  }
}

async function toggleLocalWebPush() {
  const btn = $('#webpushActionBtn');
  if (!btn) return;
  btn.disabled = true;
  try {
    const existing = await getCurrentPushSub();
    if (existing) {
      const ep = existing.endpoint;
      await existing.unsubscribe().catch(() => {});
      const res = await apiJson('/api/push/unsubscribe', { endpoint: ep });
      notifyMeta = res;
      updateNotifyBellVisual();
      await refreshWebPushUi();
      showToast('已取消本机浏览器推送', 2200);
      return;
    }

    const perm = await Notification.requestPermission();
    if (perm !== 'granted') {
      showToast('未获得浏览器通知权限，请允许后重试', 3200);
      await refreshWebPushUi();
      return;
    }
    const reg = await ensureServiceWorker();
    if (!reg?.pushManager) throw Error('Service Worker 未就绪，请刷新重试');

    let pubKey = notifyMeta.vapid_public_key;
    if (!pubKey) {
      const v = await apiJson('/api/push/vapid');
      pubKey = v.public_key;
    }
    const sub = await reg.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToUint8Array(pubKey),
    });
    const res = await apiJson('/api/push/subscribe', {
      subscription: sub.toJSON(),
      label: detectDeviceLabel(),
    });
    notifyMeta = res;
    if ($('#notifyEnabled')) $('#notifyEnabled').checked = Boolean(res.enabled);
    updateNotifyBellVisual();
    await refreshWebPushUi();
    updateNotifyStateBanner();
    showToast('本机原生通知已开启！点「发送测试」试试看', 2800);
  } catch (e) {
    showToast(e.message || '开启通知失败', 4000);
    await refreshWebPushUi();
  }
}

function updateNotifyChannelUi() {
  const ch = $('#notifyChannel')?.value || 'webpush';
  const wrap = $('#notifyTargetWrap');
  if (wrap) wrap.hidden = ch === 'webpush';
  if (ch === 'webpush') return;
  const info = NOTIFY_HINTS[ch] || NOTIFY_HINTS.bark;
  if ($('#notifyTargetLabel')) $('#notifyTargetLabel').textContent = info.label;
  if ($('#notifyTargetHint')) $('#notifyTargetHint').textContent = info.hint;
  const inp = $('#notifyTarget');
  if (inp) {
    inp.placeholder = (notifyMeta.has_target && notifyMeta.channel === ch)
      ? `已保存：${notifyMeta.target_masked}（留空则保持不变）`
      : info.placeholder;
  }
}

function updateNotifyStateBanner() {
  const bar = $('#notifyStateBar');
  if (!bar) return;
  const hasAny = (notifyMeta.push_count || 0) > 0 || (notifyMeta.channel !== 'webpush' && notifyMeta.has_target);
  const stateTxt = !hasAny
    ? t('notify.state_none')
    : notifyMeta.enabled
      ? (notifyMeta.only_when_away ? t('notify.state_on_away') : t('notify.state_on_all'))
      : t('notify.state_off');
  bar.textContent = stateTxt;
}

const PRESENCE_IDLE_MS = 15 * 60 * 1000;
let lastUserInteractAt = Date.now();
let lastSentPresence = null;

function markUserInteract() {
  const now = Date.now();
  const wasIdle = (now - lastUserInteractAt) >= PRESENCE_IDLE_MS;
  lastUserInteractAt = now;
  if (wasIdle && document.visibilityState === 'visible') {
    sendPresence(true);
  }
}

function isClientForeground() {
  if (document.visibilityState !== 'visible') return false;
  if (document.hasFocus()) return true;
  return (Date.now() - lastUserInteractAt) < PRESENCE_IDLE_MS;
}

function sendPresence(visible, useBeacon = false) {
  const flag = Boolean(visible);
  lastSentPresence = flag;
  const payload = JSON.stringify({ client_id: clientId, visible: flag });
  try {
    if (useBeacon && navigator.sendBeacon) {
      const blob = new Blob([payload], { type: 'application/json' });
      if (navigator.sendBeacon('/api/presence', blob)) return;
    }
    fetch('/api/presence', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: payload,
      keepalive: true,
    }).catch(() => {});
  } catch (_) {}
}

function syncPresence() {
  sendPresence(isClientForeground());
}

function updateNotifyBellVisual() {
  const btn = $('#notifyBtn');
  const dot = $('#notifyBadgeDot');
  if (!btn || !dot) return;
  const hasAny = (notifyMeta.push_count || 0) > 0 || (notifyMeta.channel !== 'webpush' && notifyMeta.has_target);
  const active = Boolean(notifyMeta.enabled && hasAny);
  btn.classList.toggle('active', active);
  dot.hidden = !active;
  btn.title = active ? t('notify.bell_on') : t('notify.bell_off');
}

async function refreshNotifyMeta() {
  try {
    const res = await apiJson('/api/notify');
    if (res) {
      notifyMeta = res;
      updateNotifyBellVisual();
    }
  } catch (_) {}
}

async function openNotifyModal() {
  const modal = $('#notifyModal');
  if (!modal) return;
  modal.hidden = false;
  $('#notifyStateBar').textContent = '读取状态中…';
  await refreshNotifyMeta();
  $('#notifyEnabled').checked = Boolean(notifyMeta.enabled);
  $('#notifyAwayOnly').checked = notifyMeta.only_when_away !== false;
  $('#notifyMinSec').value = String(notifyMeta.min_busy_sec ?? 20);
  if ($('#notifyChannel')) $('#notifyChannel').value = notifyMeta.channel || 'webpush';
  if ($('#notifyTarget')) $('#notifyTarget').value = '';
  updateNotifyChannelUi();
  updateNotifyStateBanner();
  await refreshWebPushUi();
}

if ($('#notifyBtn')) $('#notifyBtn').onclick = openNotifyModal;
if ($('#notifyChannel')) $('#notifyChannel').onchange = updateNotifyChannelUi;
if ($('#webpushActionBtn')) $('#webpushActionBtn').onclick = toggleLocalWebPush;

if ($('#notifySaveBtn')) {
  $('#notifySaveBtn').onclick = async () => {
    const enabled = $('#notifyEnabled').checked;
    const channel = $('#notifyChannel')?.value || 'webpush';
    const only_when_away = $('#notifyAwayOnly').checked;
    const min_busy_sec = Math.max(0, Math.min(600, Number($('#notifyMinSec').value || 20)));
    const targetVal = ($('#notifyTarget')?.value || '').trim();
    const payload = { action: 'save', enabled, channel, only_when_away, min_busy_sec };
    if (targetVal) payload.target = targetVal;
    try {
      const res = await apiJson('/api/notify', payload);
      notifyMeta = res;
      updateNotifyBellVisual();
      $('#notifyModal').hidden = true;
      showToast(res.enabled ? '消息推送已开启（离开网页时生效）' : '消息推送已关闭', 2400);
    } catch (e) {
      showToast(e.message || '保存失败', 3500);
    }
  };
}

if ($('#notifyTestBtn')) {
  $('#notifyTestBtn').onclick = async () => {
    const btn = $('#notifyTestBtn');
    const channel = $('#notifyChannel')?.value || 'webpush';
    const targetVal = ($('#notifyTarget')?.value || '').trim();
    btn.disabled = true;
    btn.textContent = '发送中…';
    try {
      const res = await fetch('/api/notify', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'test', channel, target: targetVal }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || !data.ok) throw Error(data.message || '发送失败');
      await refreshNotifyMeta();
      await refreshWebPushUi();
      showToast(data.message || '测试通知已发出！', 3200);
    } catch (e) {
      showToast(e.message || '测试发送失败', 4000);
    } finally {
      btn.disabled = false;
      btn.textContent = '发送测试';
    }
  };
}

['pointerdown', 'keydown', 'wheel', 'touchstart'].forEach(ev => {
  window.addEventListener(ev, markUserInteract, { passive: true });
});
window.addEventListener('focus', () => { lastUserInteractAt = Date.now(); syncPresence(); });
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible') {
    lastUserInteractAt = Date.now();
    sendPresence(true);
  } else {
    sendPresence(false, true);
  }
});
window.addEventListener('pagehide', () => sendPresence(false, true));
window.addEventListener('beforeunload', () => sendPresence(false, true));
syncPresence();
setInterval(() => {
  const fg = isClientForeground();
  if (fg) sendPresence(true);
  else if (lastSentPresence === true) sendPresence(false);
}, 15000);
ensureServiceWorker();
refreshNotifyMeta();

/* Boot */
Promise.all([loadScript('/marked.js'), loadScript('/purify.js')])
  .then(() => {
    if (window.marked?.setOptions) marked.setOptions({ breaks: true, gfm: true });
    formatted = true;
    if (viewMode === 'group' && currentGroup) {
      previousSig = '';
      renderGroupSnapshot(currentGroup);
    } else if (latest) {
      previousSig = '';
      renderSnapshot(latest);
    }
  })
  .catch(() => {});

/* Auto-reconnect when returning from mobile background / lock screen */
function ensureAlive() {
  if (document.visibilityState === 'hidden') return;
  if (viewMode === 'group' && currentGroupId) {
    if (!groupWs || groupWs.readyState !== 1) openGroupWs(currentGroupId, epoch);
    return;
  }
  if (!connected || !chatWs || chatWs.readyState !== 1) {
    const id = epoch;
    apiJson(`/chat/${current}?limit=${historyLimit}`)
      .then(snap => {
        if (id !== epoch) return;
        connected = true;
        renderSnapshot(snap);
        updateSendState();
        if (!chatWs || chatWs.readyState !== 1) openChatWs(id);
      })
      .catch(() => {});
  }
}
document.addEventListener('visibilitychange', ensureAlive);
window.addEventListener('online', ensureAlive);
window.addEventListener('pageshow', ensureAlive);

/* Bilingual Language Switcher */
if (window.DeskI18n) {
  window.DeskI18n.applyStaticI18n();
  if ($('#langBtn')) $('#langBtn').onclick = () => window.DeskI18n.toggle();
  if ($('#drawerLangBtn')) $('#drawerLangBtn').onclick = () => window.DeskI18n.toggle();
  window.addEventListener('desk:langchange', () => {
    lastProgressSig = '';
    previousSig = '';
    if (lastOverviewItems) renderAgentList(lastOverviewItems);
    renderGroupList(cachedGroups);
    if (cachedHistory.has(current)) renderHistoryList(current, cachedHistory.get(current));
    if (viewMode === 'group' && currentGroup) {
      renderGroupSnapshot(currentGroup);
    } else {
      $('#title').textContent = agentLabel(current);
      input.placeholder = t('composer.send_ph', { label: agentLabel(current) });
      if (latest) renderSnapshot(latest);
    }
    updateNotifyBellVisual();
    if ($('#notifyModal') && !$('#notifyModal').hidden) {
      updateNotifyStateBanner();
      refreshWebPushUi();
    }
  });
}

refreshGroups();
switchAgent(current);
overviewTimer = setInterval(() => { refreshOverview(); refreshGroups(); }, 6500);
