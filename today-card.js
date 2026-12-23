/* "今日" card in the desk sidebar: next event, today count, due tasks, nearest deadline. */
(function () {
  'use strict';
  const host = document.getElementById('todayCard');
  if (!host) return;
  const pad = n => String(n).padStart(2, '0');
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const DOW = '日一二三四五六';
  const parse = s => { const [d, t = '00:00'] = s.split('T'); const [y, m, dd] = d.split('-').map(Number); const [h, mi] = t.split(':').map(Number); return new Date(y, m - 1, dd, h, mi); };
  const sod = d => { const x = new Date(d); x.setHours(0, 0, 0, 0); return x; };
  const ymd = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const DAY = 864e5;

  function occ(ev, ws, we) {
    const s0 = parse(ev.start), dur = parse(ev.end) - s0, rep = ev.repeat || 'none', ex = new Set(ev.exdates || []);
    const until = ev.until ? sod(parse(ev.until)) : null, out = [];
    if (rep === 'none') { if (s0 < we && +s0 + dur > ws) out.push(s0); return out; }
    let cur = new Date(s0), n = 0, k = 0;
    if (rep !== 'monthly' && ws - dur > s0) { const st = rep === 'weekly' ? 7 : 1; cur = new Date(+s0 + Math.floor(Math.floor((ws - dur - s0) / DAY) / st) * st * DAY); }
    while (cur < we && n++ < 600) {
      if (until && sod(cur) > until) break;
      const ok = rep !== 'weekdays' || (cur.getDay() > 0 && cur.getDay() < 6);
      if (ok && !ex.has(ymd(cur)) && +cur + dur > ws) out.push(new Date(cur));
      if (rep === 'weekly') cur = new Date(+cur + 7 * DAY);
      else if (rep === 'monthly') { k++; const c = new Date(s0); c.setMonth(s0.getMonth() + k); if (c.getDate() !== s0.getDate()) continue; cur = c; }
      else cur = new Date(+cur + DAY);
    }
    return out;
  }
  function rel(min) {
    if (min < 1) return '即将开始';
    if (min < 60) return `${Math.round(min)} 分钟后`;
    if (min < 1440) return `${Math.floor(min / 60)} 小时${Math.round(min % 60) ? Math.round(min % 60) + ' 分' : ''}后`;
    return `${Math.round(min / 1440)} 天后`;
  }

  async function refresh() {
    let d;
    try { d = await (await fetch('/api/calendar', { credentials: 'same-origin' })).json(); } catch (_) { return; }
    const now = new Date(), t0 = sod(now), t1 = new Date(+t0 + DAY);
    const todayItems = [], upcoming = [], dls = [];
    for (const ev of d.events || []) {
      occ(ev, t0, t1).forEach(s => todayItems.push({ ev, s }));
      if (!ev.allDay) occ(ev, now, new Date(+now + 7 * DAY)).forEach(s => { if (s > now) upcoming.push({ ev, s }); });
      if (ev.cat === 'deadline') { const o = occ(ev, t0, new Date(+t0 + 120 * DAY))[0]; if (o) dls.push({ ev, s: o }); }
    }
    upcoming.sort((a, b) => a.s - b.s); dls.sort((a, b) => a.s - b.s);
    const todayStr = ymd(now);
    const due = (d.tasks || []).filter(t => !t.done && t.due && t.due <= todayStr);
    const open = (d.tasks || []).filter(t => !t.done);
    const next = upcoming[0];
    const dl = dls[0];
    const dlDays = dl ? Math.round((sod(dl.s) - t0) / DAY) : null;
    let hub = '';
    try {
      const ov = await (await fetch('/api/hub/overview', { credentials: 'same-origin' })).json();
      const c = ov.experiments.counts;
      const dot = document.getElementById('hubDot');
      if (dot) dot.hidden = !ov.inboxCount;
      const bits = [];
      if (ov.inboxCount) bits.push(`<b>${ov.inboxCount}</b> 件待你拍板`);
      bits.push(`${c.running} 个实验在跑`);
      if (c.stalled + c.failed) bits.push(`<b>${c.stalled + c.failed}</b> 个卡住/失败`);
      if (ov.litNew) bits.push(`${ov.litNew} 篇新文献`);
      if (ov.away && ov.away.away) bits.unshift('外出中');
      hub = `<a class="tc-hub" href="/hub">${bits.join(' · ')}<span>›</span></a>`;
    } catch (_) {}
    const pill = document.getElementById('todaySummaryPill');
    if (pill) {
      pill.textContent = `${now.getMonth() + 1}/${now.getDate()} · ${todayItems.length}日程${open.length ? ` · ${open.length}待办` : ''}`;
    }
    host.innerHTML = `
      <a class="tc-main" href="/calendar" title="打开日程">
        <div class="tc-top">
          <span class="tc-date">${now.getMonth() + 1}月${now.getDate()}日 · 周${DOW[now.getDay()]}</span>
          <span class="tc-meta">${todayItems.length} 项日程 · ${open.length} 待办${due.length ? ` · <b>${due.length} 到期</b>` : ''}</span>
        </div>
        ${next ? `<div class="tc-next"><span class="tc-when">${rel((next.s - now) / 6e4)} · ${pad(next.s.getHours())}:${pad(next.s.getMinutes())}</span><span class="tc-title">${esc(next.ev.title)}</span></div>`
          : '<div class="tc-next"><span class="tc-title tc-dim">接下来 7 天没有定时安排</span></div>'}
        ${dl ? `<div class="tc-dl"><span class="tc-dl-n">${dlDays === 0 ? '今天' : dlDays + ' 天'}</span><span class="tc-dl-t">${esc(dl.ev.title)}</span></div>` : ''}
      </a>
      ${hub}
      <div class="tc-hint">对话里输入 <code>#日程 …</code> 让 Agent 帮你排</div>`;
  }
  refresh();
  setInterval(refresh, 60000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
})();
