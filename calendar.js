/* agent-desk calendar — Outlook-style day / work week / week / month / agenda,
   tasks, and a "My Day" assistant panel. Data lives on the server (/api/calendar). */
'use strict';

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const pad = n => String(n).padStart(2, '0');
const DOW = ['日', '一', '二', '三', '四', '五', '六'];
const DAY_MS = 86400000;
const SNAP = 15; // minutes

const isMobile = () => matchMedia('(max-width: 900px)').matches;
const finePointer = () => matchMedia('(pointer: fine)').matches;

const VIEWS_DESKTOP = [['day', '日'], ['3day', '3日'], ['week', '周'], ['month', '月'], ['agenda', '列表']];
const VIEWS_MOBILE = [['today', '今天'], ['agenda', '列表'], ['day', '日'], ['3day', '3日'], ['month', '月']];

const state = {
  anchor: startOfDay(new Date()),
  view: null,
  events: [],
  tasks: [],
  cats: [],
  settings: { weekStart: 1, briefOn: false, briefTime: '08:00' },
  hidden: new Set(),
  showDone: false,
  overview: null,
  papers: null,
  activity: null,
  weekly: null,
};

/* ---------------- date helpers ---------------- */
function startOfDay(d) { const x = new Date(d); x.setHours(0, 0, 0, 0); return x; }
function addDays(d, n) { const x = new Date(d); x.setDate(x.getDate() + n); return x; }
function addMin(d, n) { return new Date(d.getTime() + n * 60000); }
function ymd(d) { return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; }
function hm(d) { return `${pad(d.getHours())}:${pad(d.getMinutes())}`; }
function iso(d) { return `${ymd(d)}T${hm(d)}`; }
function parseISO(s) {
  const [dp, tp = '00:00'] = s.split('T');
  const [y, m, d] = dp.split('-').map(Number);
  const [hh, mm] = tp.split(':').map(Number);
  return new Date(y, m - 1, d, hh || 0, mm || 0);
}
function parseDate(s) { const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d); }
function sameDay(a, b) { return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate(); }
function startOfWeek(d) { const ws = state.settings.weekStart ?? 1; const x = startOfDay(d); const diff = (x.getDay() - ws + 7) % 7; return addDays(x, -diff); }
function minutesOf(d) { return d.getHours() * 60 + d.getMinutes(); }
function dayDiff(a, b) { return Math.round((startOfDay(b) - startOfDay(a)) / DAY_MS); }
function fmtRelMin(m) {
  if (m < 1) return '即将开始';
  if (m < 60) return `${Math.round(m)} 分钟后`;
  const h = Math.floor(m / 60), r = Math.round(m % 60);
  if (h < 24) return r ? `${h} 小时 ${r} 分后` : `${h} 小时后`;
  return `${Math.round(h / 24)} 天后`;
}

/* ---------------- api ---------------- */
async function api(method, url, body) {
  const res = await fetch(url, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
    credentials: 'same-origin',
  });
  if (!res.ok) throw new Error((await res.text()) || res.statusText);
  return res.json();
}
async function load() {
  const d = await api('GET', '/api/calendar');
  state.events = d.events || [];
  state.tasks = d.tasks || [];
  state.cats = d.categories || [];
  state.settings = { ...state.settings, ...(d.settings || {}) };
}
const catOf = id => state.cats.find(c => c.id === id) || state.cats[0] || { id: 'research', name: '科研', color: '#06b6d4' };

/* ---------------- recurrence (mirror of calendar_store.occurrences) ---------------- */
function* occurrences(ev, ws, we) {
  const s0 = parseISO(ev.start), e0 = parseISO(ev.end);
  const dur = e0 - s0;
  const rep = ev.repeat || 'none';
  const ex = new Set(ev.exdates || []);
  const until = ev.until ? parseDate(ev.until) : null;
  if (rep === 'none') { if (s0 < we && e0 > ws) yield [s0, e0]; return; }
  let cur = new Date(s0);
  if ((rep === 'daily' || rep === 'weekdays' || rep === 'weekly') && ws - dur > s0) {
    const step = rep === 'weekly' ? 7 : 1;
    const skip = Math.floor(Math.floor((ws - dur - s0) / DAY_MS) / step) * step;
    cur = addDays(s0, Math.max(0, skip));
  }
  let n = 0, k = 0;
  while (cur < we && n++ < 1000) {
    if (until && startOfDay(cur) > until) break;
    const ok = rep !== 'weekdays' || (cur.getDay() >= 1 && cur.getDay() <= 5);
    if (ok && !ex.has(ymd(cur)) && cur.getTime() + dur > ws) yield [new Date(cur), new Date(cur.getTime() + dur)];
    if (rep === 'daily' || rep === 'weekdays') cur = addDays(cur, 1);
    else if (rep === 'weekly') cur = addDays(cur, 7);
    else if (rep === 'monthly') {
      k++;
      const c = new Date(s0); c.setMonth(s0.getMonth() + k);
      if (c.getDate() !== s0.getDate()) continue;
      cur = c;
    } else break;
  }
}
function instancesIn(ws, we, { includeHidden = false } = {}) {
  const out = [];
  for (const ev of state.events) {
    if (!includeHidden && state.hidden.has(ev.cat)) continue;
    for (const [s, e] of occurrences(ev, ws, we)) out.push({ ev, s, e });
  }
  out.sort((a, b) => a.s - b.s || (b.e - b.s) - (a.e - a.s));
  return out;
}
const isAllDayInst = i => i.ev.allDay || (i.e - i.s) >= DAY_MS;

/* ---------------- view range ---------------- */
function viewDays() {
  const a = state.anchor;
  switch (state.view) {
    case 'day': return [a];
    case '3day': return [0, 1, 2].map(i => addDays(a, i));
    case 'week': { const s = startOfWeek(a); return [0, 1, 2, 3, 4, 5, 6].map(i => addDays(s, i)); }
    default: return [a];
  }
}
function step(dir) {
  const v = state.view;
  if (v === 'day' || v === 'today') state.anchor = addDays(state.anchor, dir);
  else if (v === '3day') state.anchor = addDays(state.anchor, 3 * dir);
  else if (v === 'week') state.anchor = addDays(state.anchor, 7 * dir);
  else if (v === 'month') { const d = new Date(state.anchor); d.setDate(1); d.setMonth(d.getMonth() + dir); state.anchor = d; }
  else if (v === 'agenda') state.anchor = addDays(state.anchor, 14 * dir);
  render();
}

/* ---------------- render: shell ---------------- */
function setView(v) {
  state.view = v;
  try { localStorage.setItem(isMobile() ? 'cal_view_m' : 'cal_view', v); } catch (_) {}
  render();
}
function renderSeg() {
  const views = isMobile() ? VIEWS_MOBILE : VIEWS_DESKTOP;
  if (!views.some(([k]) => k === state.view)) state.view = views[0][0];
  $('#viewSeg').innerHTML = views.map(([k, n]) => `<button type="button" role="tab" data-v="${k}" aria-selected="${k === state.view}">${n}</button>`).join('');
}
function renderTitle() {
  const a = state.anchor;
  let main = '', sub = '';
  if (state.view === 'month') { main = `${a.getFullYear()}年${a.getMonth() + 1}月`; }
  else if (state.view === 'agenda') { main = `${a.getMonth() + 1}月${a.getDate()}日起`; sub = `${a.getFullYear()}`; }
  else if (state.view === 'today') { main = '我的一天'; }
  else {
    const days = viewDays(); const s = days[0], e = days[days.length - 1];
    if (days.length === 1) { main = `${s.getMonth() + 1}月${s.getDate()}日`; sub = `周${DOW[s.getDay()]} · ${s.getFullYear()}`; }
    else if (s.getMonth() === e.getMonth()) { main = `${s.getFullYear()}年${s.getMonth() + 1}月`; sub = `${s.getDate()}–${e.getDate()}日`; }
    else { main = `${s.getMonth() + 1}月${s.getDate()}日 – ${e.getMonth() + 1}月${e.getDate()}日`; sub = `${e.getFullYear()}`; }
  }
  $('#rangeTitle').innerHTML = `${esc(main)}${sub ? `<span class="sub">${esc(sub)}</span>` : ''}`;
  document.title = `${main} · 日程`;
}
function render() {
  renderSeg();
  renderTitle();
  const v = state.view;
  if (v === 'month') renderMonth();
  else if (v === 'agenda') renderAgenda();
  else if (v === 'today') renderMyDay($('#view'), true);
  else renderTimeGrid(viewDays());
  renderMini();
  renderCats();
  renderTasks();
  if (!isMobile()) renderMyDay($('#myday'));
}

/* ---------------- time grid ---------------- */
function layoutColumn(items) {
  // items: [{s,e,...}] sorted by start. Assign col & cols for overlaps.
  const out = [];
  let cluster = [], clusterEnd = 0, colsEnd = [];
  const flush = () => {
    const n = colsEnd.length;
    cluster.forEach(it => { it.cols = n; });
    out.push(...cluster); cluster = []; colsEnd = [];
  };
  for (const it of items) {
    const sm = it.sm, em = Math.max(it.em, it.sm + 20);
    if (cluster.length && sm >= clusterEnd) flush(), clusterEnd = 0;
    let col = colsEnd.findIndex(end => end <= sm);
    if (col < 0) { col = colsEnd.length; colsEnd.push(em); } else colsEnd[col] = em;
    it.col = col; cluster.push(it); clusterEnd = Math.max(clusterEnd, em);
  }
  flush();
  return out;
}

function renderTimeGrid(days) {
  const view = $('#view');
  const hourPx = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--hour')) || 52;
  const gutter = isMobile() ? 44 : 60;
  const cols = `${gutter}px repeat(${days.length}, minmax(0, 1fr))`;
  const ws = days[0], we = addDays(days[days.length - 1], 1);
  const inst = instancesIn(ws, we);
  const today = startOfDay(new Date());
  const now = new Date();

  const head = days.map(d => {
    const cls = ['tg-dayhead', sameDay(d, today) && 'today', false].filter(Boolean).join(' ');
    return `<div class="${cls}" data-goto="${ymd(d)}"><span class="dh-num">${d.getDate()}</span><span class="dh-dow">周${DOW[d.getDay()]}</span></div>`;
  }).join('');

  const allDayCells = days.map(d => {
    const ds = startOfDay(d), de = addDays(ds, 1);
    const items = inst.filter(i => isAllDayInst(i) && i.s < de && i.e > ds);
    const tasks = state.tasks.filter(t => !t.done && t.due === ymd(d) && !state.hidden.has(t.cat));
    return `<div class="tg-allday-cell" data-day="${ymd(d)}">${items.map(chipHtml).join('')}${tasks.map(taskChipHtml).join('')}</div>`;
  }).join('');

  const hours = Array.from({ length: 23 }, (_, i) => `<span class="tg-hour-label" style="top:${(i + 1) * hourPx}px">${pad(i + 1)}:00</span>`).join('');

  const colsHtml = days.map(d => {
    const ds = startOfDay(d), de = addDays(ds, 1);
    const items = inst.filter(i => !isAllDayInst(i) && i.s < de && i.e > ds).map(i => ({
      ...i,
      sm: Math.max(0, (i.s - ds) / 60000),
      em: Math.min(1440, (i.e - ds) / 60000),
    }));
    const laid = layoutColumn(items);
    const evs = laid.map(it => {
      const top = it.sm / 60 * hourPx;
      const h = Math.max(18, (it.em - it.sm) / 60 * hourPx - 2);
      const w = 100 / it.cols;
      const c = catOf(it.ev.cat).color;
      const short = h < 38;
      const past = it.e < now;
      const rep = it.ev.repeat && it.ev.repeat !== 'none' ? '<span class="ev-rep" title="重复">↻</span>' : '';
      return `<div class="ev${short ? ' short' : ''}${past ? ' past' : ''}" style="--c:${c};top:${top}px;height:${h}px;left:calc(${it.col * w}% + 2px);width:calc(${w}% - 5px)"
        data-id="${it.ev.id}" data-s="${it.s.getTime()}">
        <div class="ev-t">${esc(it.ev.title)}${rep}</div>
        <div class="ev-time">${hm(it.s)}–${hm(it.e)}</div>
        ${!short && it.ev.location ? `<div class="ev-loc">${esc(it.ev.location)}</div>` : ''}
        ${finePointer() ? '<div class="ev-rs"></div>' : ''}
      </div>`;
    }).join('');
    const isToday = sameDay(d, today);
    const nowLine = isToday ? `<div class="now-line" style="top:${minutesOf(now) / 60 * hourPx}px"></div>` : '';
    return `<div class="tg-col${isToday ? ' today' : ''} offhours" data-day="${ymd(d)}">${evs}${nowLine}</div>`;
  }).join('');

  const showNowTag = days.some(d => sameDay(d, today));
  view.innerHTML = `
    <div class="tg">
      <div class="tg-head" style="grid-template-columns:${cols}"><div class="tg-corner">GMT+8</div>${head}</div>
      <div class="tg-allday" style="grid-template-columns:${cols}"><div class="tg-allday-label">全天</div>${allDayCells}</div>
      <div class="tg-scroll" id="tgScroll">
        <div class="tg-body" style="grid-template-columns:${cols}">
          <div class="tg-gutter">${hours}${showNowTag ? `<span class="now-tag" style="top:${minutesOf(now) / 60 * hourPx}px">${hm(now)}</span>` : ''}</div>
          ${colsHtml}
        </div>
      </div>
    </div>`;
  const sc = $('#tgScroll');
  const sbw = sc.offsetWidth - sc.clientWidth;
  view.style.setProperty('--sbw', sbw + 'px');
  const timed = inst.filter(i => !isAllDayInst(i)).map(i => sameDay(i.s, i.e) || i.s >= ws ? minutesOf(i.s) : 0);
  const focusMin = Math.max(0, Math.min(7.5 * 60, ...timed.map(m => m - 30)));
  sc.scrollTop = focusMin / 60 * hourPx;
  bindTimeGrid(sc, hourPx);
}

function chipHtml(i) {
  const c = catOf(i.ev.cat).color;
  const t = i.ev.allDay ? '' : `<span class="ct">${hm(i.s)}</span>`;
  return `<div class="chip" style="--c:${c}" data-id="${i.ev.id}" data-s="${i.s.getTime()}">${t}<span class="cn">${esc(i.ev.title)}</span></div>`;
}
function taskChipHtml(t) {
  return `<div class="chip task-chip" style="--c:${catOf(t.cat).color}" data-task="${t.id}" title="待办"><span class="cn">${esc(t.title)}</span></div>`;
}

function bindTimeGrid(sc, hourPx) {
  const pxToMin = px => Math.round(px / hourPx * 60 / SNAP) * SNAP;
  const colAt = x => $$('.tg-col', sc).find(c => { const r = c.getBoundingClientRect(); return x >= r.left && x < r.right; });

  // create by click / drag on empty column area
  $$('.tg-col', sc).forEach(col => {
    col.addEventListener('pointerdown', e => {
      if (e.target.closest('.ev') || e.button !== 0) return;
      const rect = col.getBoundingClientRect();
      const startMin = Math.max(0, Math.min(1440 - SNAP, pxToMin(e.clientY - rect.top - (SNAP / 60 * hourPx) / 2)));
      const day = parseDate(col.dataset.day);
      if (e.pointerType !== 'mouse') {
        // touch: treat as tap — open on pointerup if it didn't scroll
        const y0 = e.clientY;
        const up = ev2 => { col.removeEventListener('pointerup', up); if (Math.abs(ev2.clientY - y0) < 8) openEditor({ start: addMin(day, startMin), end: addMin(day, startMin + 60) }); };
        col.addEventListener('pointerup', up, { once: true });
        return;
      }
      e.preventDefault();
      const ghost = document.createElement('div');
      ghost.className = 'ev ghost';
      ghost.style.cssText = `--c:${catOf('research').color};left:2px;width:calc(100% - 5px)`;
      col.appendChild(ghost);
      let endMin = startMin + 30;
      const draw = () => {
        const a = Math.min(startMin, endMin), b = Math.max(startMin, endMin);
        ghost.style.top = a / 60 * hourPx + 'px';
        ghost.style.height = Math.max(16, (b - a) / 60 * hourPx - 2) + 'px';
        ghost.innerHTML = `<div class="ev-time">${pad(Math.floor(a / 60))}:${pad(a % 60)}–${pad(Math.floor(b / 60))}:${pad(b % 60)}</div>`;
      };
      draw();
      let moved = false;
      const move = m => { moved = true; endMin = Math.max(0, Math.min(1440, pxToMin(m.clientY - rect.top) + (m.clientY - rect.top > (startMin / 60 * hourPx) ? SNAP : 0))); if (endMin === startMin) endMin = startMin + SNAP; draw(); };
      const up = () => {
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', up);
        ghost.remove();
        let a = Math.min(startMin, endMin), b = Math.max(startMin, endMin);
        if (!moved || b - a < SNAP) { a = startMin; b = startMin + 60; }
        openEditor({ start: addMin(day, a), end: addMin(day, b) });
      };
      window.addEventListener('pointermove', move);
      window.addEventListener('pointerup', up);
    });
  });

  // events: click opens; mouse drag moves; bottom handle resizes
  $$('.ev[data-id]', sc).forEach(el => {
    el.addEventListener('pointerdown', e => {
      if (e.button !== 0) return;
      const ev = state.events.find(x => x.id === el.dataset.id);
      if (!ev) return;
      const occS = new Date(+el.dataset.s);
      if (e.pointerType !== 'mouse') {
        el.addEventListener('pointerup', () => openEditor(ev, occS), { once: true });
        return;
      }
      e.preventDefault();
      e.stopPropagation();
      const resizing = e.target.classList.contains('ev-rs');
      const y0 = e.clientY, x0 = e.clientX;
      const top0 = parseFloat(el.style.top), h0 = parseFloat(el.style.height);
      const col0 = el.parentElement;
      let dMin = 0, dDay = 0, moved = false;
      const move = m => {
        const dy = m.clientY - y0;
        if (!moved && Math.abs(dy) < 4 && Math.abs(m.clientX - x0) < 4) return;
        moved = true;
        el.classList.add('dragging');
        dMin = Math.round(dy / hourPx * 60 / SNAP) * SNAP;
        if (resizing) {
          el.style.height = Math.max(16, h0 + dMin / 60 * hourPx) + 'px';
        } else {
          el.style.top = top0 + dMin / 60 * hourPx + 'px';
          const c = colAt(m.clientX);
          if (c && c !== el.parentElement) c.appendChild(el);
          dDay = c ? dayDiff(parseDate(col0.dataset.day), parseDate((c || col0).dataset.day)) : dDay;
        }
      };
      const up = async () => {
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', up);
        if (!moved) { openEditor(ev, occS); return; }
        const s = parseISO(ev.start), en = parseISO(ev.end);
        const patch = resizing
          ? { end: iso(addMin(en, dMin)) }
          : { start: iso(addMin(addDays(s, dDay), dMin)), end: iso(addMin(addDays(en, dDay), dMin)) };
        if (resizing && parseISO(patch.end) <= s) { render(); return; }
        await saveEvent(ev.id, patch, ev.repeat !== 'none' ? '已调整整个重复系列' : '已更新');
      };
      window.addEventListener('pointermove', move);
      window.addEventListener('pointerup', up);
    });
  });
}

/* ---------------- month ---------------- */
function renderMonth() {
  const a = state.anchor;
  const first = new Date(a.getFullYear(), a.getMonth(), 1);
  const gs = startOfWeek(first);
  const weeks = Math.ceil((dayDiff(gs, new Date(a.getFullYear(), a.getMonth() + 1, 0)) + 1) / 7);
  const days = Array.from({ length: weeks * 7 }, (_, i) => addDays(gs, i));
  const inst = instancesIn(days[0], addDays(days[days.length - 1], 1));
  const today = startOfDay(new Date());
  const ws = state.settings.weekStart ?? 1;
  const maxChips = isMobile() ? 3 : Math.max(2, Math.floor((window.innerHeight - 160) / weeks / 24) - 1);
  const head = Array.from({ length: 7 }, (_, i) => `<div>周${DOW[(ws + i) % 7]}</div>`).join('');
  const cells = days.map(d => {
    const ds = startOfDay(d), de = addDays(ds, 1);
    const items = inst.filter(i => i.s < de && i.e > ds);
    const tasks = state.tasks.filter(t => !t.done && t.due === ymd(d) && !state.hidden.has(t.cat));
    const all = [...items.map(chipHtml), ...tasks.map(taskChipHtml)];
    const shown = all.slice(0, maxChips).join('');
    const more = all.length > maxChips ? `<div class="mo-more" data-goto="${ymd(d)}">还有 ${all.length - maxChips} 项</div>` : '';
    const cls = ['mo-cell', d.getMonth() !== a.getMonth() && 'other', sameDay(d, today) && 'today'].filter(Boolean).join(' ');
    return `<div class="${cls}" data-day="${ymd(d)}"><span class="mo-num" data-goto="${ymd(d)}">${d.getDate() === 1 ? `${d.getMonth() + 1}/` : ''}${d.getDate()}</span>${shown}${more}</div>`;
  }).join('');
  $('#view').innerHTML = `<div class="mo"><div class="mo-head">${head}</div><div class="mo-grid" style="grid-template-rows:repeat(${weeks},1fr)">${cells}</div></div>`;
  $$('.mo-cell').forEach(c => c.addEventListener('click', e => {
    if (e.target.closest('[data-id],[data-task],[data-goto]')) return;
    const d = parseDate(c.dataset.day);
    openEditor({ start: addMin(d, 9 * 60), end: addMin(d, 10 * 60) });
  }));
}

/* ---------------- agenda ---------------- */
function renderAgenda() {
  const start = startOfDay(state.anchor);
  const N = 30;
  const inst = instancesIn(start, addDays(start, N));
  const today = startOfDay(new Date());
  let html = '';
  for (let i = 0; i < N; i++) {
    const d = addDays(start, i), de = addDays(d, 1);
    const items = inst.filter(x => x.s < de && x.e > d);
    const tasks = state.tasks.filter(t => !t.done && t.due === ymd(d) && !state.hidden.has(t.cat));
    const isToday = sameDay(d, today);
    if (!items.length && !tasks.length && !isToday) continue;
    const rows = items.map(x => {
      const c = catOf(x.ev.cat);
      const time = isAllDayInst(x) ? '全天' : `${hm(x.s)} – ${hm(x.e)}`;
      const meta = [c.name, x.ev.location].filter(Boolean).map(esc).join(' · ');
      return `<div class="ag-item" style="--c:${c.color}" data-id="${x.ev.id}" data-s="${x.s.getTime()}">
        <div class="ag-time">${time}</div>
        <div><div class="ag-title">${esc(x.ev.title)}</div><div class="ag-meta">${meta}</div></div></div>`;
    }).join('');
    const trows = tasks.map(t => `<div class="ag-task" data-task="${t.id}">${esc(t.title)}</div>`).join('');
    html += `<div class="ag-day${isToday ? ' today' : ''}">
      <div class="ag-date" data-goto="${ymd(d)}"><span class="ag-num">${d.getDate()}</span><span class="ag-dow">周${DOW[d.getDay()]}${isToday ? ' · 今天' : ''}</span><span class="ag-mon">${d.getMonth() + 1}月</span></div>
      <div class="ag-items">${rows || ''}${trows}${!rows && !trows ? '<div class="ag-empty">今天没有安排，点右下角 + 新建</div>' : ''}</div></div>`;
  }
  $('#view').innerHTML = `<div class="ag">${html || '<div class="ag-day"><div></div><div class="ag-empty">未来 30 天没有安排</div></div>'}</div>`;
}

/* ---------------- mini month ---------------- */
let miniMonth = null;
function renderMini() {
  if (!miniMonth || state._miniFollow) miniMonth = new Date(state.anchor.getFullYear(), state.anchor.getMonth(), 1);
  state._miniFollow = true;
  const m = miniMonth;
  const gs = startOfWeek(m);
  const days = Array.from({ length: 42 }, (_, i) => addDays(gs, i));
  const today = startOfDay(new Date());
  const range = state.view === 'month' || state.view === 'agenda' || state.view === 'today' ? [] : viewDays();
  const busy = new Set(instancesIn(days[0], addDays(days[41], 1)).map(i => ymd(i.s)));
  const ws = state.settings.weekStart ?? 1;
  $('#mini').innerHTML = `
    <div class="mini-head"><span class="mini-title">${m.getFullYear()}年${m.getMonth() + 1}月</span>
      <span class="mini-nav"><button type="button" data-mm="-1" aria-label="上个月">‹</button><button type="button" data-mm="1" aria-label="下个月">›</button></span></div>
    <div class="mini-grid">
      ${Array.from({ length: 7 }, (_, i) => `<span class="mini-dow">${DOW[(ws + i) % 7]}</span>`).join('')}
      ${days.map(d => {
        const cls = ['mini-day', d.getMonth() !== m.getMonth() && 'other', range.some(r => sameDay(r, d)) && 'in-range',
          sameDay(d, state.anchor) && 'sel', sameDay(d, today) && 'today', busy.has(ymd(d)) && 'has'].filter(Boolean).join(' ');
        return `<button type="button" class="${cls}" data-goto="${ymd(d)}">${d.getDate()}</button>`;
      }).join('')}
    </div>`;
}

/* ---------------- categories ---------------- */
function renderCats() {
  const ws = startOfDay(new Date()), we = addDays(ws, 30);
  const counts = {};
  instancesIn(ws, we, { includeHidden: true }).forEach(i => { counts[i.ev.cat] = (counts[i.ev.cat] || 0) + 1; });
  $('#catList').innerHTML = state.cats.map(c => `
    <li class="cat-item${state.hidden.has(c.id) ? ' off' : ''}" data-cat="${c.id}" style="--c:${c.color}">
      <span class="cat-box"><svg width="9" height="9" viewBox="0 0 10 10"><path d="M2 5.2l2 2 4-4.4" stroke="#060708" stroke-width="1.8" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg></span>
      <span class="cat-name">${esc(c.name)}</span><span class="cat-n" title="未来 30 天">${counts[c.id] || ''}</span></li>`).join('');
}

/* ---------------- tasks ---------------- */
function renderTasks() {
  const today = ymd(new Date());
  const open = state.tasks.filter(t => !t.done);
  const done = state.tasks.filter(t => t.done);
  const sortKey = t => [t.important ? 0 : 1, t.due || '9999-99-99', t.created || 0];
  const cmp = (a, b) => { const x = sortKey(a), y = sortKey(b); return x[0] - y[0] || (x[1] < y[1] ? -1 : x[1] > y[1] ? 1 : 0) || x[2] - y[2]; };
  const list = [...open.sort(cmp), ...(state.showDone ? done.sort((a, b) => (b.doneAt || 0) - (a.doneAt || 0)) : [])];
  $('#taskCount').textContent = open.length || '';
  $('#taskList').innerHTML = list.map(t => {
    let due = '';
    if (t.due) {
      const cls = t.due < today && !t.done ? 'overdue' : t.due === today ? 'today' : '';
      const d = parseDate(t.due);
      const label = t.due === today ? '今天' : t.due === ymd(addDays(new Date(), 1)) ? '明天' : `${d.getMonth() + 1}/${d.getDate()} 周${DOW[d.getDay()]}`;
      due = `<div class="task-due ${cls}">${t.due < today && !t.done ? '已逾期 · ' : ''}${label}</div>`;
    }
    return `<li class="task${t.done ? ' done' : ''}" data-tid="${t.id}">
      <input type="checkbox" class="task-cb" ${t.done ? 'checked' : ''} aria-label="完成">
      <div class="task-main"><div class="task-title">${esc(t.title)}</div>${due}</div>
      <button type="button" class="task-star${t.important ? ' on' : ''}" title="重要">★</button>
      <button type="button" class="task-del" title="删除">✕</button></li>`;
  }).join('') || '<li class="hint" style="padding:4px 6px">没有待办</li>';
  $('#toggleDone').textContent = done.length ? (state.showDone ? '隐藏已完成' : `显示已完成 (${done.length})`) : '';
}

/* ---------------- My Day (assistant panel) ---------------- */
function renderMyDay(host, asPage = false) {
  const now = new Date();
  const today = startOfDay(now);
  const inst = instancesIn(today, addDays(today, 1));
  const upcoming = instancesIn(now, addDays(now, 7)).filter(i => !isAllDayInst(i) && i.s > now);
  const next = upcoming[0];
  const todayStr = ymd(now);
  const dueTasks = state.tasks.filter(t => !t.done && t.due && t.due <= todayStr);
  const openTasks = state.tasks.filter(t => !t.done);
  const weekInst = instancesIn(today, addDays(today, 7));
  const busyMin = inst.filter(i => !isAllDayInst(i)).reduce((s, i) => s + (Math.min(i.e, addDays(today, 1)) - Math.max(i.s, today)) / 60000, 0);
  const greet = now.getHours() < 6 ? '夜深了' : now.getHours() < 12 ? '早上好' : now.getHours() < 18 ? '下午好' : '晚上好';

  const rows = inst.map(i => {
    const c = catOf(i.ev.cat).color;
    return `<li class="md-row${i.e < now ? ' past' : ''}" style="--c:${c}" data-id="${i.ev.id}" data-s="${i.s.getTime()}">
      <span class="t">${isAllDayInst(i) ? '全天' : hm(i.s)}</span><span class="n">${esc(i.ev.title)}</span></li>`;
  }).join('');
  const nextHtml = next ? `<div class="md-next" data-id="${next.ev.id}" data-s="${next.s.getTime()}">
      <span class="nm">${fmtRelMin((next.s - now) / 60000)} · ${sameDay(next.s, now) ? '' : `${next.s.getMonth() + 1}/${next.s.getDate()} `}${hm(next.s)}</span>
      <span class="nt">${esc(next.ev.title)}</span>
      ${next.ev.location ? `<span class="md-empty">${esc(next.ev.location)}</span>` : ''}</div>`
    : '<div class="md-empty">接下来 7 天没有定时安排</div>';

  const agents = state.overview?.agents || [];
  const agentsHtml = agents.length ? agents.map(a => {
    const st = !a.online ? ['', '离线'] : a.busy ? ['busy on', '工作中'] : ['on', '空闲'];
    return `<a class="agent" href="/" title="${esc(a.preview || '')}">
      <span class="agent-av">${esc(a.short || a.label?.[0] || '?')}</span>
      <span style="min-width:0"><div class="agent-n">${esc(a.label || a.id)}</div><div class="agent-p">${esc(a.preview || '')}</div></span>
      <span class="agent-st ${st[0]}">${st[1]}</span></a>`;
  }).join('') : '<div class="md-empty">加载中…</div>';

  const papers = (state.papers || []).slice().sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0)).slice(0, 4);
  const papersHtml = papers.length ? papers.map(p => `<a class="paper-row" href="/papers#${encodeURIComponent(p.id)}">
      <span><div class="pn">${esc(p.name)}</div><div class="pv">${esc(p.venue || '')} · ${esc(p.latest_version || '')}</div></span>
      ${p.four_review_summary ? `<span class="ps">${p.four_review_summary.mean}</span>` : ''}</a>`).join('')
    : `<div class="md-empty">${state.papers ? '暂无论文' : '加载中…'}</div>`;

  const dls = [];
  for (const i of instancesIn(today, addDays(today, 120), { includeHidden: true })) {
    if (i.ev.cat === 'deadline' && !dls.some(d => d.ev.id === i.ev.id)) dls.push(i);
  }
  const dlHtml = dls.slice(0, 4).map(i => {
    const days = dayDiff(today, i.s);
    const tone = days <= 3 ? 'hot' : days <= 14 ? 'warm' : '';
    return `<li class="dl-row ${tone}" data-id="${i.ev.id}" data-s="${i.s.getTime()}">
      <span class="dl-n"><b>${days === 0 ? '今' : days}</b>${days === 0 ? '天' : '天'}</span>
      <span class="dl-t"><span class="n2">${esc(i.ev.title)}</span><span class="d2">${i.s.getMonth() + 1}月${i.s.getDate()}日 周${DOW[i.s.getDay()]}</span></span></li>`;
  }).join('');
  const kindName = { agent: 'Agent', group: '内阁', gpu: 'GPU', log: '记录' };
  const acts = (state.activity || []).filter(a => a.ts * 1000 >= today.getTime()).slice(-8).reverse();
  const actHtml = acts.length ? acts.map(a => `<li class="act-row k-${esc(a.kind)}" title="${esc(a.body || '')}">
      <span class="t">${hm(new Date(a.ts * 1000))}</span><span class="act-k">${esc(kindName[a.kind] || a.kind)}</span><span class="n">${esc(a.title)}</span></li>`).join('')
    : `<li class="md-empty">${state.activity ? '今天还没有动态' : '加载中…'}</li>`;
  const wk = state.weekly;
  const wkHtml = wk ? `<div class="wk-grid">
      <div><b>${wk.stats.events}</b><span>日程</span></div><div><b>${wk.stats.hours}</b><span>小时</span></div>
      <div><b>${wk.stats.done}</b><span>完成待办</span></div><div><b>${Object.values(wk.stats.activity || {}).reduce((a, b) => a + b, 0)}</b><span>工作台动态</span></div></div>
      ${Object.keys(wk.stats.byCat || {}).length ? `<div class="wk-bar">${Object.entries(wk.stats.byCat).map(([k, v]) => `<span style="flex:${v};--c:${catOf(k).color}" title="${esc(catOf(k).name)} ${v}h"></span>`).join('')}</div>` : ''}
      <details class="wk-more"><summary>查看全文</summary><pre>${esc(wk.text)}</pre></details>`
    : '<div class="md-empty">加载中…</div>';

  host.innerHTML = `
    <div class="md-hero">
      <div class="md-kicker">// ${greet} · ${pad(now.getMonth() + 1)}.${pad(now.getDate())}</div>
      <div class="md-date">${now.getMonth() + 1}月${now.getDate()}日 周${DOW[now.getDay()]}</div>
      <div class="md-sub">今天 ${inst.length} 项安排，待办 ${openTasks.length} 项${dueTasks.length ? `，<b style="color:var(--brand)">${dueTasks.length} 项今天到期</b>` : ''}</div>
    </div>
    <div class="md-stats">
      <div class="md-stat"><b>${inst.length}</b><span>今日日程</span></div>
      <div class="md-stat"><b>${(busyMin / 60).toFixed(busyMin % 60 ? 1 : 0)}</b><span>小时已排</span></div>
      <div class="md-stat"><b>${weekInst.length}</b><span>7 天内</span></div>
    </div>
    ${dls.length ? `<div class="md-card dl-card"><div class="md-title">截稿倒计时</div><ul class="md-list">${dlHtml}</ul></div>` : ''}
    <div class="md-card"><div class="md-title">下一项</div>${nextHtml}</div>
    <div class="md-card"><div class="md-title">今日安排</div><ul class="md-list">${rows || '<li class="md-empty">今天没有安排</li>'}</ul></div>
    ${dueTasks.length ? `<div class="md-card"><div class="md-title">到期待办</div><ul class="md-list">${dueTasks.map(t => `<li class="md-row" style="--c:${catOf(t.cat).color}" data-task="${t.id}"><span class="t">${t.due < todayStr ? '逾期' : '今天'}</span><span class="n">${esc(t.title)}</span></li>`).join('')}</ul></div>` : ''}
    <div class="md-card"><div class="md-title">Agent 状态 <a href="/">打开对话</a></div>${agentsHtml}</div>
    <div class="md-card"><div class="md-title">今日动态</div><ul class="md-list">${actHtml}</ul></div>
    <div class="md-card"><div class="md-title">近 7 天周报</div>${wkHtml}</div>
    <div class="md-card"><div class="md-title">论文进度 <a href="/papers">论文库</a></div>${papersHtml}</div>`;
  if (asPage) host.style.cssText = 'overflow-y:auto;padding:16px 14px 96px;display:flex;flex-direction:column;gap:14px;background:var(--canvas)';
  else host.style.cssText = '';
}
async function refreshAssistant() {
  try { state.overview = await api('GET', '/api/overview'); } catch (_) {}
  try { state.activity = (await api('GET', '/api/calendar/activity?hours=24')).activity || []; } catch (_) { state.activity = []; }
  try { state.weekly = await api('GET', '/api/calendar/weekly'); } catch (_) {}
  try { state.papers = (await api('GET', '/api/papers')).papers || []; } catch (_) { state.papers = []; }
  if (state.view === 'today') renderMyDay($('#view'), true);
  else if (!isMobile()) renderMyDay($('#myday'));
}

/* ---------------- editor ---------------- */
let editing = null; // { ev?: existing, occS?: Date }
let pickedCat = 'research';
function openEditor(evOrRange, occS) {
  const isExisting = evOrRange && evOrRange.id;
  editing = isExisting ? { ev: evOrRange, occS } : { ev: null };
  const f = $('#evForm');
  let s, e, allDay = false;
  if (isExisting) {
    const ev = evOrRange;
    s = parseISO(ev.start); e = parseISO(ev.end); allDay = !!ev.allDay;
    if (occS && ev.repeat !== 'none') { const d = occS - s; s = new Date(+s + d); e = new Date(+e + d); }
    $('#evTitle').value = ev.title;
    $('#evLoc').value = ev.location || '';
    $('#evNotes').value = ev.notes || '';
    $('#evRepeat').value = ev.repeat || 'none';
    $('#evUntil').value = ev.until || '';
    $('#evRemind').value = ev.remind == null ? '' : String(ev.remind);
    pickedCat = ev.cat || 'research';
  } else {
    const now = new Date();
    s = evOrRange?.start || (() => { const d = new Date(state.anchor); d.setHours(now.getHours() + 1, 0, 0, 0); return d; })();
    e = evOrRange?.end || addMin(s, 60);
    allDay = !!evOrRange?.allDay;
    f.reset();
    $('#evRepeat').value = 'none';
    $('#evRemind').value = '15';
    pickedCat = state.lastCat || 'research';
  }
  if (allDay) e = addDays(e, -1); // show inclusive end date
  $('#evDate').value = ymd(s);
  $('#evEndDate').value = ymd(e);
  $('#evStart').value = hm(s);
  $('#evEnd').value = hm(e);
  $('#evAllDay').checked = allDay;
  syncEditorUi();
  renderCatPick();
  const del = $('#delWrap');
  if (isExisting) {
    const rep = editing.ev.repeat && editing.ev.repeat !== 'none';
    del.innerHTML = rep
      ? '<button class="btn danger" type="button" data-del="one">删除本次</button><button class="btn danger" type="button" data-del="all">删除系列</button>'
      : '<button class="btn danger" type="button" data-del="all">删除</button>';
  } else del.innerHTML = '';
  $('#evModal').hidden = false;
  setTimeout(() => { if (!isExisting && finePointer()) $('#evTitle').focus(); }, 30);
}
function syncEditorUi() {
  const ad = $('#evAllDay').checked;
  $('#evStart').hidden = ad; $('#evEnd').hidden = ad;
  const multi = ad || $('#evEndDate').value !== $('#evDate').value;
  $('.when').classList.toggle('multi', multi);
  $('#untilWrap').hidden = $('#evRepeat').value === 'none';
}
function renderCatPick() {
  $('#evCats').innerHTML = state.cats.map(c => `<button type="button" data-pick="${c.id}" style="--c:${c.color}" aria-pressed="${c.id === pickedCat}">${esc(c.name)}</button>`).join('');
  $('.modal').style.setProperty('--mc', catOf(pickedCat).color);
}
function closeEditor() { $('#evModal').hidden = true; editing = null; }
function readEditor() {
  const ad = $('#evAllDay').checked;
  const d = $('#evDate').value;
  let endD = $('#evEndDate').value || d;
  if (endD < d) endD = d;
  let start, end;
  if (ad) { start = `${d}T00:00`; end = `${ymd(addDays(parseDate(endD), 1))}T00:00`; }
  else {
    start = `${d}T${$('#evStart').value || '09:00'}`;
    end = `${endD}T${$('#evEnd').value || '10:00'}`;
    if (parseISO(end) <= parseISO(start)) end = iso(addMin(parseISO(start), 60));
  }
  return {
    title: $('#evTitle').value.trim(), start, end, allDay: ad, cat: pickedCat,
    location: $('#evLoc').value.trim(), notes: $('#evNotes').value.trim(),
    repeat: $('#evRepeat').value, until: $('#evRepeat').value === 'none' ? null : ($('#evUntil').value || null),
    remind: $('#evRemind').value === '' ? null : Number($('#evRemind').value),
  };
}
async function saveEvent(id, patch, msg) {
  try {
    const res = await api('PATCH', `/api/calendar/events/${id}`, patch);
    const i = state.events.findIndex(x => x.id === id);
    if (i >= 0) state.events[i] = res;
    toast(msg || '已保存');
  } catch (err) { toast('保存失败：' + err.message); }
  render();
}

/* ---------------- toast ---------------- */
let toastTimer;
function toast(msg, action) {
  const t = $('#toast');
  t.innerHTML = esc(msg) + (action ? `<button type="button">${esc(action.label)}</button>` : '');
  t.hidden = false;
  if (action) t.querySelector('button').onclick = () => { t.hidden = true; action.fn(); };
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, action ? 5000 : 2200);
}

/* ---------------- events wiring ---------------- */
function openSide(open) {
  $('#side').classList.toggle('open', open);
  $('#scrim').hidden = !open;
}
function gotoDay(dstr) {
  state.anchor = parseDate(dstr);
  if (state.view === 'month' || state.view === 'agenda' || state.view === 'today') state.view = isMobile() ? 'day' : 'day';
  if (isMobile()) openSide(false);
  render();
}
function bind() {
  $('#todayBtn').onclick = () => { state.anchor = startOfDay(new Date()); render(); };
  $('#prevBtn').onclick = () => step(-1);
  $('#nextBtn').onclick = () => step(1);
  $('#viewSeg').onclick = e => { const b = e.target.closest('[data-v]'); if (b) setView(b.dataset.v); };
  $('#newBtn').onclick = () => { if (isMobile()) openSide(false); openEditor(null); };
  $('#fab').onclick = () => openEditor(null);
  $('#menuBtn').onclick = () => openSide(true);
  $('#closeSide').onclick = () => openSide(false);
  $('#scrim').onclick = () => openSide(false);
  $('#themeBtn').onclick = () => {
    const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem('desk_theme', next); } catch (_) {}
    $('#themeBtn').textContent = next === 'dark' ? '☀' : '☾';
  };
  $('#themeBtn').textContent = document.documentElement.dataset.theme === 'dark' ? '☀' : '☾';

  // delegated clicks for events, chips, goto, tasks in view & panels
  document.addEventListener('click', e => {
    const mm = e.target.closest('[data-mm]');
    if (mm) { state._miniFollow = false; miniMonth = new Date(miniMonth.getFullYear(), miniMonth.getMonth() + Number(mm.dataset.mm), 1); renderMini(); return; }
    const g = e.target.closest('[data-goto]');
    if (g) { gotoDay(g.dataset.goto); return; }
    const evEl = e.target.closest('.chip[data-id], .ag-item[data-id], .md-row[data-id], .md-next[data-id]');
    if (evEl) { const ev = state.events.find(x => x.id === evEl.dataset.id); if (ev) openEditor(ev, new Date(+evEl.dataset.s)); return; }
    const tc = e.target.closest('[data-task]');
    if (tc && !e.target.closest('#taskList')) { openSide(true); const li = $(`[data-tid="${tc.dataset.task}"]`); li?.scrollIntoView({ block: 'center' }); li?.animate([{ background: 'rgba(34,211,238,.25)' }, { background: 'transparent' }], 1200); return; }
    const cat = e.target.closest('.cat-item');
    if (cat) {
      const id = cat.dataset.cat;
      state.hidden.has(id) ? state.hidden.delete(id) : state.hidden.add(id);
      try { localStorage.setItem('cal_hidden', JSON.stringify([...state.hidden])); } catch (_) {}
      render();
    }
  });

  // tasks
  $('#taskDue').addEventListener('change', e => e.target.classList.toggle('set', !!e.target.value));
  $('#taskForm').onsubmit = async e => {
    e.preventDefault();
    const title = $('#taskInput').value.trim();
    if (!title) return;
    try {
      const t = await api('POST', '/api/calendar/tasks', { title, due: $('#taskDue').value || null });
      state.tasks.push(t);
      $('#taskInput').value = ''; $('#taskDue').value = ''; $('#taskDue').classList.remove('set');
      render();
    } catch (err) { toast('添加失败：' + err.message); }
  };
  $('#taskList').addEventListener('click', async e => {
    const li = e.target.closest('[data-tid]');
    if (!li) return;
    const t = state.tasks.find(x => x.id === li.dataset.tid);
    if (!t) return;
    if (e.target.classList.contains('task-cb')) {
      const res = await api('PATCH', `/api/calendar/tasks/${t.id}`, { done: !t.done });
      Object.assign(t, res);
      if (res.done) toast(`完成：${t.title}`, { label: '撤销', fn: async () => { Object.assign(t, await api('PATCH', `/api/calendar/tasks/${t.id}`, { done: false })); render(); } });
      render();
    } else if (e.target.classList.contains('task-star')) {
      Object.assign(t, await api('PATCH', `/api/calendar/tasks/${t.id}`, { important: !t.important }));
      render();
    } else if (e.target.classList.contains('task-del')) {
      await api('DELETE', `/api/calendar/tasks/${t.id}`);
      state.tasks = state.tasks.filter(x => x.id !== t.id);
      render();
    }
  });
  $('#toggleDone').onclick = () => { state.showDone = !state.showDone; renderTasks(); };

  // brief settings
  $('#briefOn').checked = !!state.settings.briefOn;
  $('#briefTime').value = state.settings.briefTime || '08:00';
  const saveBrief = async () => {
    try {
      state.settings = await api('POST', '/api/calendar/settings', { briefOn: $('#briefOn').checked, briefTime: $('#briefTime').value });
      toast(state.settings.briefOn ? `每天 ${state.settings.briefTime} 推送今日简报` : '已关闭每日简报');
    } catch (err) { toast('设置失败：' + err.message); }
  };
  $('#briefOn').onchange = saveBrief;
  $('#briefTime').onchange = saveBrief;
  $('#weeklyOn').checked = !!state.settings.weeklyOn;
  $('#weeklyDay').value = String(state.settings.weeklyDay ?? 0);
  $('#weeklyTime').value = state.settings.weeklyTime || '21:00';
  const saveWeekly = async () => {
    try {
      state.settings = await api('POST', '/api/calendar/settings', { weeklyOn: $('#weeklyOn').checked, weeklyDay: Number($('#weeklyDay').value), weeklyTime: $('#weeklyTime').value });
      toast(state.settings.weeklyOn ? `每周${'日一二三四五六'[state.settings.weeklyDay]} ${state.settings.weeklyTime} 推送周报` : '已关闭周报推送');
    } catch (err) { toast('设置失败：' + err.message); }
  };
  ['weeklyOn', 'weeklyDay', 'weeklyTime'].forEach(id => { $('#' + id).onchange = saveWeekly; });

  // editor
  $('#evModal').addEventListener('click', e => { if (e.target.id === 'evModal' || e.target.closest('[data-close]')) closeEditor(); });
  $('#evAllDay').onchange = syncEditorUi;
  $('#evRepeat').onchange = syncEditorUi;
  $('#evDate').onchange = () => { if ($('#evEndDate').value < $('#evDate').value) $('#evEndDate').value = $('#evDate').value; syncEditorUi(); };
  $('#evEndDate').onchange = syncEditorUi;
  $('#evStart').onchange = () => {
    // keep duration when start changes
    const s = parseISO(`${$('#evDate').value}T${$('#evStart').value}`);
    if (parseISO(`${$('#evEndDate').value}T${$('#evEnd').value}`) <= s) { const e2 = addMin(s, 60); $('#evEnd').value = hm(e2); $('#evEndDate').value = ymd(e2); syncEditorUi(); }
  };
  $('#evCats').onclick = e => { const b = e.target.closest('[data-pick]'); if (b) { pickedCat = b.dataset.pick; renderCatPick(); } };
  $('#evForm').onsubmit = async e => {
    e.preventDefault();
    const body = readEditor();
    if (!body.title) { $('#evTitle').focus(); return; }
    state.lastCat = body.cat;
    try {
      if (editing?.ev) {
        let patch = body;
        if (editing.ev.repeat !== 'none' && editing.occS) {
          // edits on an occurrence move the series by the same offset
          const off = parseISO(editing.ev.start) - editing.occS;
          patch = { ...body, start: iso(new Date(+parseISO(body.start) + off)), end: iso(new Date(+parseISO(body.end) + off)) };
        }
        const res = await api('PATCH', `/api/calendar/events/${editing.ev.id}`, patch);
        state.events[state.events.findIndex(x => x.id === res.id)] = res;
        toast('已保存');
      } else {
        state.events.push(await api('POST', '/api/calendar/events', body));
        toast('已创建');
      }
      closeEditor();
      render();
    } catch (err) { toast('保存失败：' + err.message); }
  };
  $('#delWrap').onclick = async e => {
    const b = e.target.closest('[data-del]');
    if (!b || !editing?.ev) return;
    const ev = editing.ev;
    try {
      if (b.dataset.del === 'one' && editing.occS) {
        const res = await api('PATCH', `/api/calendar/events/${ev.id}`, { exdates: [...(ev.exdates || []), ymd(editing.occS)] });
        state.events[state.events.findIndex(x => x.id === ev.id)] = res;
        toast('已删除本次');
      } else {
        await api('DELETE', `/api/calendar/events/${ev.id}`);
        state.events = state.events.filter(x => x.id !== ev.id);
        toast(`已删除：${ev.title}`, { label: '撤销', fn: async () => {
          const { id, created, updated, ...rest } = ev;
          state.events.push(await api('POST', '/api/calendar/events', rest)); render();
        } });
      }
      closeEditor();
      render();
    } catch (err) { toast('删除失败：' + err.message); }
  };

  // keyboard
  document.addEventListener('keydown', e => {
    if (!$('#evModal').hidden) { if (e.key === 'Escape') closeEditor(); return; }
    if (e.target.matches('input, textarea, select') || e.metaKey || e.ctrlKey || e.altKey) return;
    const k = e.key.toLowerCase();
    if (k === 't') { state.anchor = startOfDay(new Date()); render(); }
    else if (k === 'arrowleft' || k === 'j') step(-1);
    else if (k === 'arrowright' || k === 'k') step(1);
    else if (k === 'n' || k === 'c') { e.preventDefault(); openEditor(null); }
    else if (k === 'd') setView('day');
    else if (k === 'w') setView(isMobile() ? '3day' : 'week');
    else if (k === '3') setView('3day');
    else if (k === 'm') setView('month');
    else if (k === 'a') setView('agenda');
  });

  // re-render on breakpoint change; refresh clock line every minute
  let wasMobile = isMobile();
  window.addEventListener('resize', () => {
    const m = isMobile();
    if (m !== wasMobile) { wasMobile = m; state.view = restoreView(); render(); }
    else if (state.view === 'month') renderMonth();
  });
  setInterval(() => { if (['day', '3day', 'week'].includes(state.view)) { const st = $('#tgScroll')?.scrollTop; render(); if (st != null && $('#tgScroll')) $('#tgScroll').scrollTop = st; } else render(); }, 60000);
  setInterval(refreshAssistant, 60000);
  document.addEventListener('visibilitychange', async () => { if (!document.hidden) { await load().catch(() => {}); render(); refreshAssistant(); } });
}
function restoreView() {
  let v = null;
  try { v = localStorage.getItem(isMobile() ? 'cal_view_m' : 'cal_view'); } catch (_) {}
  if (!v || v === 'workweek') v = isMobile() ? 'today' : 'week';
  return v;
}

/* ---------------- boot ---------------- */
(async function boot() {
  try { state.hidden = new Set(JSON.parse(localStorage.getItem('cal_hidden') || '[]')); } catch (_) {}
  state.view = restoreView();
  try { await load(); } catch (err) { toast('日程加载失败：' + err.message); }
  bind();
  const hash = location.hash.slice(1);
  if (/^\d{4}-\d{2}-\d{2}$/.test(hash)) state.anchor = parseDate(hash);
  render();
  refreshAssistant();
})();
