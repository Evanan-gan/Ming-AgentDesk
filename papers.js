/* Academic Paper Management Studio — Frontend Controller */
const $ = s => document.querySelector(s);
const $$ = s => Array.from(document.querySelectorAll(s));

const state = {
  papers: [],
  activePaperId: null,
  activeVersion: '',
  doc: null,
  mode: 'read', // 'read' | 'edit' | 'pdf'
  activeRoundIdx: 0,
  dirty: false,
  editingSection: null,
  editingFig: null,
  activeReviewRound: null,
  activeRevTab: -1,
  selectedReviewItems: new Map(), // key -> { revId, revRole, tag, text }
  layout: {
    font: 'serif',
    fontSize: 17,
    lineHeight: 1.78,
    v: 2,
    col: 'single',
    showRev: true,
  },
};

/* ---------- Utilities ---------- */
function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

let toastTimer = null;
function showToast(msg, ms = 2600) {
  const el = $('#toast');
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, ms);
}

function scoreTone(val) {
  const n = Number(val);
  if (!Number.isFinite(n)) return 'mid';
  if (n >= 7) return 'good';
  if (n >= 5.5) return 'mid';
  return 'low';
}

function roleShort(role) {
  const map = {
    'Contribution and significance': '贡献与意义',
    'Quantitative evidence': '定量证据',
    'Experimental design and reproducibility': '实验与复现',
    'Figures and scientific interpretation': '图表与诠释',
  };
  return map[role] || role || '审稿人';
}

async function apiJson(url, payload) {
  const opts = payload !== undefined
    ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) }
    : { method: 'GET' };
  const res = await fetch(url, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || data.text || `HTTP ${res.status}`);
  return data;
}

/* ---------- Theme & Layout Persistence ---------- */
function initThemeAndLayout() {
  const savedTheme = localStorage.getItem('desk_theme') || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
  document.documentElement.dataset.theme = savedTheme;
  $('#themeBtn').textContent = savedTheme === 'dark' ? '☀' : '☾';

  try {
    const saved = JSON.parse(localStorage.getItem('desk_paper_layout') || '{}');
    // v2: larger default reading size; lift older saved defaults once
    if (saved.v !== 2) {
      if (!saved.fontSize || saved.fontSize <= 16) saved.fontSize = 17;
      if (!saved.lineHeight || saved.lineHeight < 1.78) saved.lineHeight = 1.78;
      saved.v = 2;
    }
    Object.assign(state.layout, saved);
  } catch (_) {}
  applyLayout();
}

function saveLayout() {
  try { localStorage.setItem('desk_paper_layout', JSON.stringify(state.layout)); } catch (_) {}
}

function applyLayout() {
  const { font, fontSize, lineHeight, col, showRev } = state.layout;
  document.documentElement.style.setProperty('--paper-font-size', `${fontSize}px`);
  document.documentElement.style.setProperty('--paper-line-height', String(lineHeight));
  [$('#paperCanvas'), $('#splitPreviewCanvas')].forEach(c => {
    if (!c) return;
    c.dataset.font = font;
    c.dataset.col = col;
    c.classList.toggle('hide-rev', !showRev);
  });
  $('#fontSizeRange').value = fontSize;
  $('#fontSizeVal').textContent = `${fontSize}px`;
  $('#lineHeightRange').value = lineHeight;
  $('#lineHeightVal').textContent = Number(lineHeight).toFixed(2);
  $('#revToggle').checked = showRev;
  $$('#fontSeg button').forEach(b => b.classList.toggle('active', b.dataset.font === font));
  $$('#colSeg button').forEach(b => b.classList.toggle('active', b.dataset.col === col));
}

/* ---------- Sidebar: Papers List ---------- */
function renderPaperList() {
  const box = $('#paperList');
  $('#paperCountBadge').textContent = state.papers.length;
  if (!state.papers.length) {
    box.innerHTML = '<div class="ps-loading">未在论文目录（DESK_PAPERS_DIR）下发现论文</div>';
    return;
  }
  box.innerHTML = state.papers.map(p => {
    const active = p.id === state.activePaperId ? ' active' : '';
    const fr = p.four_review_summary;
    const scorePill = fr && fr.mean != null
      ? `<span class="pc-score-pill ${scoreTone(fr.mean)}" title="Four-Review 平均分">${Number(fr.mean).toFixed(1)}</span>`
      : '';
    return `
      <button type="button" class="paper-card${active}" data-paper-id="${esc(p.id)}">
        <div class="pc-top">
          <span class="pc-name">${esc(p.name)}</span>
          ${scorePill}
        </div>
        <div class="pc-title">${esc(p.title)}</div>
        <div class="pc-meta">
          ${p.venue ? `<span class="pc-venue">${esc(p.venue)}</span>` : ''}
          <span>${esc(p.latest_version)}</span>
        </div>
      </button>
    `;
  }).join('');

  box.querySelectorAll('.paper-card').forEach(btn => {
    btn.onclick = () => {
      const pid = btn.dataset.paperId;
      closeMobileSidebar();
      if (pid !== state.activePaperId) {
        loadPaper(pid, '');
      }
    };
  });
}

/* ---------- Sidebar Bottom: Four-Review Scores ---------- */
function renderFourReviewPanel() {
  const doc = state.doc;
  const sel = $('#reviewRoundSelect');
  const body = $('#fourReviewBody');
  if (!doc) {
    sel.hidden = true;
    body.innerHTML = '<div class="review-empty">选择一篇论文查看审稿打分</div>';
    return;
  }
  const rounds = doc.four_reviews || [];
  const others = doc.other_reviews || [];

  if (!rounds.length) {
    sel.hidden = true;
    let html = '<div class="review-empty">当前论文暂无 Four-Review 量化打分记录。</div>';
    if (others.length) {
      const chips = others.slice(0, 6).map(r => {
        const url = `/api/papers/${encodeURIComponent(doc.id)}/asset?path=${encodeURIComponent(r.rel)}&raw=1`;
        return `<a class="rev-pdf-chip" href="${esc(url)}" target="_blank" rel="noopener" title="${esc(r.name)}">${esc(r.name)}</a>`;
      }).join('');
      html += `<div class="rev-footer-links">${chips}</div>`;
    }
    body.innerHTML = html;
    return;
  }

  if (state.activeRoundIdx >= rounds.length) state.activeRoundIdx = 0;
  sel.hidden = rounds.length <= 1;
  sel.innerHTML = rounds.map((r, i) => `<option value="${i}" ${i === state.activeRoundIdx ? 'selected' : ''}>${esc(r.label)}</option>`).join('');

  const cur = rounds[state.activeRoundIdx];
  const prevRound = rounds[state.activeRoundIdx + 1] || null;
  const mean = cur.arithmetic_mean != null ? Number(cur.arithmetic_mean) : null;
  const meanTone = scoreTone(mean);
  const checks = doc.review_checks || {};

  // Compute checklist completion count for current round
  let totalItems = 0, handledItems = 0;
  for (const rv of (cur.reviewers || [])) {
    (rv.weaknesses || []).forEach((_, i) => {
      totalItems++;
      if (checks[`${cur.id}:${rv.id}:w:${i}`]) handledItems++;
    });
    (rv.questions || []).forEach((_, i) => {
      totalItems++;
      if (checks[`${cur.id}:${rv.id}:q:${i}`]) handledItems++;
    });
  }

  // Build compact footer row inside score summary card (trend + progress, zero duplication)
  let summaryFootHtml = '';
  const trendLabel = rounds.length >= 2
    ? `${rounds.length} 轮 ${[...rounds].reverse().map(r => Number(r.arithmetic_mean || 0).toFixed(1)).join(' → ')}`
    : '';
  const progLabel = totalItems > 0 ? `已处理 ${handledItems}/${totalItems}` : '';
  if (trendLabel || progLabel) {
    summaryFootHtml = `
      <div class="rs-foot">
        <span class="rs-trend-txt">${esc(trendLabel || '当前轮次')}</span>
        ${progLabel ? `<span class="rev-progress-pill">${esc(progLabel)}</span>` : ''}
      </div>
    `;
  }

  const rowsHtml = (cur.reviewers || []).map((rv, idx) => {
    const sc = rv.score != null ? Number(rv.score) : 0;
    const pct = Math.max(0, Math.min(100, (sc / 10) * 100));
    const tone = scoreTone(sc);
    let deltaHtml = '';
    if (prevRound && prevRound.reviewers && prevRound.reviewers[idx] && prevRound.reviewers[idx].score != null && rv.score != null) {
      const diff = Number(rv.score) - Number(prevRound.reviewers[idx].score);
      if (diff > 0) deltaHtml = `<span class="rev-delta up">+${diff}</span>`;
      else if (diff < 0) deltaHtml = `<span class="rev-delta down">${diff}</span>`;
    }
    return `
      <button type="button" class="rev-row" data-rev-idx="${idx}" title="点击查看 ${esc(rv.id)} 详细意见">
        <span class="rev-id">${esc(rv.id)}</span>
        <span class="rev-role">${esc(roleShort(rv.role))}</span>
        <span class="rev-bar-track"><span class="rev-bar-fill ${tone}" style="width:${pct}%"></span></span>
        <span class="rev-score-val ${tone}">${rv.score ?? '—'}${deltaHtml}</span>
      </button>
    `;
  }).join('');

  const pdfChips = [];
  if (cur.pdf_rel) {
    const pdfUrl = `/api/papers/${encodeURIComponent(doc.id)}/asset?path=${encodeURIComponent(cur.pdf_rel)}&raw=1`;
    pdfChips.push(`<a class="rev-pdf-chip" href="${esc(pdfUrl)}" target="_blank" rel="noopener">审稿 PDF</a>`);
  }
  if (others.length) {
    const latestOther = others[0];
    const u = `/api/papers/${encodeURIComponent(doc.id)}/asset?path=${encodeURIComponent(latestOther.rel)}&raw=1`;
    pdfChips.push(`<a class="rev-pdf-chip" href="${esc(u)}" target="_blank" rel="noopener" title="${esc(latestOther.name)}">${esc(latestOther.name)}</a>`);
  }

  const pdfLink = cur.pdf_rel
    ? `<a class="rev-action-btn" href="/api/papers/${encodeURIComponent(doc.id)}/asset?path=${encodeURIComponent(cur.pdf_rel)}&raw=1" target="_blank" rel="noopener">审稿 PDF</a>`
    : '';
  const extraChips = pdfChips.filter(c => !c.includes('>审稿 PDF<'));
  body.innerHTML = `
    <div class="review-summary-card">
      <div class="rs-top">
        <div class="rs-score-wrap">
          <span class="rs-score-big ${meanTone}">${mean != null ? mean.toFixed(1) : '—'}</span>
          <span class="rs-score-den">/10</span>
        </div>
        <div class="rs-meta">
          <div class="rs-venue">${esc(cur.venue || doc.venue || 'Four-Review')}</div>
          <div class="rs-label">${esc(cur.label)}${cur.effort ? ` · ${esc(cur.effort)}` : ''}</div>
        </div>
      </div>
      ${summaryFootHtml}
    </div>
    <div class="reviewer-rows">${rowsHtml}</div>
    <div class="rev-footer-stack">
      <div class="rev-action-row${pdfLink ? '' : ' single'}">
        <button type="button" class="rev-action-btn" id="openAllReviewersBtn">全部 ${(cur.reviewers || []).length} 位意见</button>
        ${pdfLink}
      </div>
      ${extraChips.length ? `<div class="rev-pdf-row">${extraChips.join('')}</div>` : ''}
    </div>
  `;

  body.querySelectorAll('.rev-row').forEach(btn => {
    btn.onclick = () => openReviewerModal(cur, Number(btn.dataset.revIdx));
  });
  const allBtn = $('#openAllReviewersBtn');
  if (allBtn) allBtn.onclick = () => openReviewerModal(cur, -1);
}

function renderChecklistItem(round, rv, kind, idx, text) {
  const key = `${round.id}:${rv.id}:${kind}:${idx}`;
  const st = (state.doc?.review_checks || {})[key] || 'todo';
  const stLabel = st === 'done' ? '已修改' : st === 'rebuttal' ? '仅回复' : '待处理';
  const nextSt = st === 'todo' ? 'done' : st === 'done' ? 'rebuttal' : 'todo';
  const tag = kind === 'w' ? `W${idx + 1}` : `Q${idx + 1}`;
  const checked = state.selectedReviewItems.has(key);
  return `
    <li class="rev-item-card st-${st}${checked ? ' selected' : ''}">
      <label class="rev-item-check-row">
        <input type="checkbox" class="rev-item-cb" data-sel-key="${esc(key)}" data-rev-id="${esc(rv.id)}" data-rev-role="${esc(rv.role)}" data-tag="${tag}" data-text="${esc(text)}" ${checked ? 'checked' : ''}>
        <div><strong>[${tag}]</strong> ${esc(text)}</div>
      </label>
      <div class="rev-item-actions">
        <button type="button" class="rev-status-btn st-${st}" data-chk-key="${esc(key)}" data-next-st="${nextSt}" title="点击切换状态：待处理 → 已修改 → 仅回复">${stLabel}</button>
      </div>
    </li>
  `;
}

function renderSingleReviewerBlock(round, rv) {
  const blocks = [];
  if (rv.strengths && rv.strengths.length) {
    blocks.push(`<div><div class="rev-block-title">优点 / Strengths (${rv.strengths.length})</div><ol class="rev-item-list">${rv.strengths.map(s => `<li>${esc(s)}</li>`).join('')}</ol></div>`);
  }
  if (rv.weaknesses && rv.weaknesses.length) {
    blocks.push(`<div><div class="rev-block-title">主要问题 / Weaknesses (${rv.weaknesses.length})</div><ul class="rev-item-list" style="padding-left:0;">${rv.weaknesses.map((w, i) => renderChecklistItem(round, rv, 'w', i, w)).join('')}</ul></div>`);
  }
  if (rv.questions && rv.questions.length) {
    blocks.push(`<div><div class="rev-block-title">审稿提问 / Questions (${rv.questions.length})</div><ul class="rev-item-list" style="padding-left:0;">${rv.questions.map((q, i) => renderChecklistItem(round, rv, 'q', i, q)).join('')}</ul></div>`);
  }
  if (!blocks.length) {
    blocks.push(`<pre style="white-space:pre-wrap;font-size:12px;">${esc(JSON.stringify(rv.raw || {}, null, 2))}</pre>`);
  }
  return blocks.join('');
}

function updateReviewSelectionBar() {
  const n = state.selectedReviewItems.size;
  const btn = $('#revDispatchSelectedBtn');
  if (btn) {
    btn.disabled = n === 0;
    btn.textContent = `派发所选 (${n})`;
  }
  const clr = $('#revClearSelBtn');
  if (clr) clr.hidden = n === 0;
}

function openBatchDispatchModal() {
  if (!state.doc || !state.selectedReviewItems.size) return;
  const items = Array.from(state.selectedReviewItems.values());
  const listText = items.map((it, i) => `${i + 1}. [${it.revId} · ${it.revRole} · ${it.tag}] ${it.text}`).join('\n\n');
  const prompt = [
    `请帮我处理论文 ${state.doc.id} (${state.doc.version}) 的以下 ${items.length} 条 Four-Review 审稿意见：`,
    `- 源码路径：${state.doc.tex_path}`,
    '',
    listText,
    '',
    `请先定位论文中对应的章节与实验证据，逐条给出修改方案并最小改动完善稿件（如某条仅需回复或需补实验请明确说明）。`,
  ].join('\n');
  $('#dispatchModalTitle').textContent = `派发 ${items.length} 条审稿意见给 Agent`;
  $('#dispatchModalMeta').textContent = `${state.doc.id} · ${state.doc.version} · 勾选一个或多个 Agent 执行`;
  $('#dispatchPromptInput').value = prompt;
  try {
    const saved = JSON.parse(localStorage.getItem('desk_dispatch_agents') || '["antigravity"]');
    if (Array.isArray(saved) && saved.length) {
      $$('#dispatchAgentGrid input[type="checkbox"]').forEach(cb => {
        cb.checked = saved.includes(cb.value);
      });
    }
  } catch (_) {}
  $('#dispatchModal').hidden = false;
}

async function confirmDispatchToAgents() {
  const agents = $$('#dispatchAgentGrid input[type="checkbox"]:checked').map(cb => cb.value);
  if (!agents.length) {
    showToast('请至少勾选一个 Agent', 2500);
    return;
  }
  const prompt = $('#dispatchPromptInput').value.trim();
  if (!prompt) {
    showToast('派发指令不能为空', 2500);
    return;
  }
  try { localStorage.setItem('desk_dispatch_agents', JSON.stringify(agents)); } catch (_) {}
  const btn = $('#dispatchModalSend');
  btn.disabled = true;
  btn.textContent = '派发中…';
  try {
    const results = await Promise.allSettled(
      agents.map(a => apiJson(`/chat/${encodeURIComponent(a)}`, { action: 'send', text: prompt }))
    );
    const okList = agents.filter((_, i) => results[i].status === 'fulfilled');
    const failList = agents.filter((_, i) => results[i].status === 'rejected');
    if (okList.length) {
      $('#dispatchModal').hidden = true;
      const msg = failList.length
        ? `已派发给 ${okList.join(', ')}（失败：${failList.join(', ')}）`
        : `已派发给 ${okList.join(' / ')}！点左上角「工作台」可查看进度`;
      showToast(msg, 4000);
    } else {
      showToast('派发失败，请检查工作台会话状态', 3800);
    }
  } finally {
    btn.disabled = false;
    btn.textContent = '确认派发';
  }
}

function openReviewerModal(round, revIdx) {
  if (state.activeReviewRound?.id !== round.id) {
    state.selectedReviewItems.clear();
  }
  state.activeReviewRound = round;
  state.activeRevTab = revIdx;
  const revs = round.reviewers || [];
  const isAll = revIdx < 0 || revIdx >= revs.length;
  if (isAll) {
    $('#revModalTitle').textContent = `Four-Review 汇总（均分 ${round.arithmetic_mean ?? '—'} / 10）`;
    $('#revModalMeta').textContent = `${round.venue || ''} · ${round.label}${round.effort ? ` · effort: ${round.effort}` : ''}`;
  } else {
    const rv = revs[revIdx];
    $('#revModalTitle').textContent = `${rv.id} · ${roleShort(rv.role)}（评分 ${rv.score ?? '—'} / 10）`;
    $('#revModalMeta').textContent = `${rv.role} · ${round.venue || ''} · ${round.label}`;
  }

  const tabsHtml = `
    <div class="rev-modal-tabs">
      <button type="button" class="rev-tab-btn${isAll ? ' active' : ''}" data-tab="-1">全部汇总</button>
      ${revs.map((r, i) => `<button type="button" class="rev-tab-btn${i === revIdx ? ' active' : ''}" data-tab="${i}">${esc(r.id)} (${r.score ?? '—'})</button>`).join('')}
    </div>
  `;

  let contentHtml = '';
  if (isAll) {
    contentHtml = revs.map(r => `
      <div style="padding-bottom:14px;border-bottom:1px solid var(--border);">
        <h4 style="margin:0 0 8px;font-size:14.5px;color:var(--text);">${esc(r.id)} · ${esc(roleShort(r.role))} — <span style="color:var(--score-${scoreTone(r.score)})">${r.score ?? '—'}/10</span></h4>
        ${renderSingleReviewerBlock(round, r)}
      </div>
    `).join('');
  } else {
    contentHtml = renderSingleReviewerBlock(round, revs[revIdx]);
  }
  if (round.adaptation) {
    contentHtml += `<div class="rev-adapt-box">${esc(round.adaptation)}</div>`;
  }

  $('#revModalBody').innerHTML = tabsHtml + contentHtml;
  $('#revModalBody').querySelectorAll('.rev-tab-btn').forEach(b => {
    b.onclick = () => openReviewerModal(round, Number(b.dataset.tab));
  });
  $('#revModalBody').querySelectorAll('.rev-status-btn').forEach(b => {
    b.onclick = async () => {
      try {
        const res = await apiJson(`/api/papers/${encodeURIComponent(state.doc.id)}/review-check`, {
          key: b.dataset.chkKey,
          status: b.dataset.nextSt,
        });
        state.doc.review_checks = res.review_checks || {};
        renderFourReviewPanel();
        openReviewerModal(round, revIdx);
      } catch (e) {
        showToast(`更新状态失败：${e.message}`, 3000);
      }
    };
  });
  $('#revModalBody').querySelectorAll('.rev-item-cb').forEach(cb => {
    cb.onchange = () => {
      const k = cb.dataset.selKey;
      const card = cb.closest('.rev-item-card');
      if (cb.checked) {
        state.selectedReviewItems.set(k, {
          revId: cb.dataset.revId,
          revRole: cb.dataset.revRole,
          tag: cb.dataset.tag,
          text: cb.dataset.text,
        });
        card?.classList.add('selected');
      } else {
        state.selectedReviewItems.delete(k);
        card?.classList.remove('selected');
      }
      updateReviewSelectionBar();
    };
  });
  updateReviewSelectionBar();
  $('#revModalFootNote').textContent = `全组平均分：${round.arithmetic_mean ?? '—'} / 10（[${(round.scores || []).join(', ')}]）`;
  const pdfBtn = $('#revModalPdfBtn');
  if (round.pdf_rel) {
    pdfBtn.href = `/api/papers/${encodeURIComponent(state.doc.id)}/asset?path=${encodeURIComponent(round.pdf_rel)}&raw=1`;
    pdfBtn.hidden = false;
  } else {
    pdfBtn.hidden = true;
  }
  $('#reviewModal').hidden = false;
}

/* ---------- Top Section Navigation Bar ---------- */
function renderSectionNav() {
  const pillsBox = $('#sectionNavPills');
  const doc = state.doc;
  if (!doc) {
    pillsBox.innerHTML = '';
    return;
  }
  const pills = (doc.sections || []).map((sec, idx) =>
    `<button type="button" class="sec-pill${idx === 0 ? ' active' : ''}" data-target="${esc(sec.id)}">${esc(sec.short_title || sec.title)}</button>`
  );
  if ((doc.references || []).length) {
    pills.push(`<button type="button" class="sec-pill meta-pill" data-target="sec-references">参考文献 (${doc.references.length})</button>`);
  }
  if ((doc.figures || []).length || (doc.tables || []).length) {
    pills.push(`<button type="button" class="sec-pill meta-pill" id="figJumpBtn" data-target="__figs__">图表 (${(doc.figures || []).length} 图 / ${(doc.tables || []).length} 表) ▾</button>`);
  }
  pillsBox.innerHTML = pills.join('');

  pillsBox.querySelectorAll('.sec-pill').forEach(btn => {
    btn.onclick = e => {
      const tid = btn.dataset.target;
      if (tid === '__figs__') {
        e.stopPropagation();
        toggleFigJumpMenu();
        return;
      }
      $('#figJumpPopover').hidden = true;
      if (state.mode === 'pdf') setMode('read');
      if (state.mode === 'edit') {
        jumpEditorToSection(tid);
      }
      const container = state.mode === 'edit' ? $('#splitPreviewPane') : $('#readView');
      const target = container.querySelector(`#${CSS.escape(tid)}`) || document.getElementById(tid);
      if (target) {
        target.scrollIntoView({ behavior: 'smooth', block: 'start' });
        setActiveNavPill(tid);
      }
    };
  });
}

function jumpEditorToSection(secId) {
  if (!state.doc) return;
  const sec = (state.doc.sections || []).find(s => s.id === secId);
  if (!sec || !sec.start_line) return;
  const ta = $('#fullTexEditor');
  const lines = ta.value.split('\n');
  let charPos = 0;
  for (let i = 0; i < Math.min(sec.start_line - 1, lines.length); i++) {
    charPos += lines[i].length + 1;
  }
  ta.focus();
  ta.setSelectionRange(charPos, charPos);
  const lineHeightPx = 20.8;
  ta.scrollTop = Math.max(0, (sec.start_line - 3) * lineHeightPx);
}

function toggleFigJumpMenu() {
  const pop = $('#figJumpPopover');
  if (!pop.hidden) { pop.hidden = true; return; }
  const doc = state.doc;
  if (!doc) return;
  const parts = [];
  if ((doc.figures || []).length) {
    parts.push('<div class="fjp-group-title">插图 (Figures)</div>');
    for (const f of doc.figures) {
      const shortCap = (f.caption || f.path || '').slice(0, 62);
      parts.push(`<button type="button" class="fjp-item" data-jump="fig-${f.num}"><strong>Fig. ${f.num}</strong> · ${esc(shortCap)}</button>`);
    }
  }
  if ((doc.tables || []).length) {
    parts.push('<div class="fjp-group-title">表格 (Tables)</div>');
    for (const t of doc.tables) {
      const shortCap = (t.caption || '').slice(0, 62);
      parts.push(`<button type="button" class="fjp-item" data-jump="tab-${t.num}"><strong>Table ${esc(t.roman)}</strong> · ${esc(shortCap)}</button>`);
    }
  }
  pop.innerHTML = parts.join('');
  pop.querySelectorAll('.fjp-item').forEach(b => {
    b.onclick = () => {
      pop.hidden = true;
      if (state.mode === 'pdf') setMode('read');
      const container = state.mode === 'edit' ? $('#splitPreviewPane') : $('#readView');
      const el = container.querySelector(`#${CSS.escape(b.dataset.jump)}`) || document.getElementById(b.dataset.jump);
      if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    };
  });
  pop.hidden = false;
}

function setActiveNavPill(secId) {
  $$('#sectionNavPills .sec-pill').forEach(b => {
    b.classList.toggle('active', b.dataset.target === secId);
  });
}

/* ---------- Render Paper HTML into Canvas ---------- */
function buildPaperHtml(doc) {
  const thanksHtml = (doc.thanks || []).length
    ? `<details class="paper-thanks-details"><summary>作者单位与基金致谢 (${doc.thanks.length})</summary><ul>${doc.thanks.map(t => `<li>${esc(t)}</li>`).join('')}</ul></details>`
    : '';

  const headerHtml = `
    <div class="paper-header-block wide-block">
      ${doc.venue ? `<div class="paper-venue-kicker">${esc(doc.venue)} · ${esc(doc.version)}</div>` : ''}
      <h1 class="paper-title">${esc(doc.title)}</h1>
      ${doc.authors ? `<div class="paper-authors">${esc(doc.authors)}</div>` : ''}
      ${thanksHtml}
    </div>
  `;

  let abstractHtml = '';
  const bodySections = [];
  for (const sec of (doc.sections || [])) {
    if (sec.id === 'sec-abstract') {
      abstractHtml = `
        <section class="paper-abstract paper-section wide-block" id="sec-abstract">
          <div class="sec-head-row">
            <h2 class="paper-h2">Abstract</h2>
            <button type="button" class="sec-edit-btn" data-sec-id="sec-abstract">编辑</button>
          </div>
          ${sec.html}
          ${doc.keywords ? `<div class="paper-keywords"><strong>Index Terms—</strong>${esc(doc.keywords)}</div>` : ''}
        </section>
      `;
    } else {
      bodySections.push(`
        <section class="paper-section" id="${esc(sec.id)}">
          <div class="sec-head-row">
            <h2 class="paper-h2">${esc(sec.short_title || sec.title)}</h2>
            <button type="button" class="sec-edit-btn" data-sec-id="${esc(sec.id)}">编辑</button>
          </div>
          ${sec.html}
        </section>
      `);
    }
  }

  let refsHtml = '';
  if ((doc.references || []).length) {
    const items = doc.references.map(r => {
      const parts = [r.author, r.title ? `“${r.title}”` : '', r.venue, r.year].filter(Boolean).join(', ');
      return `<li class="ref-item" id="ref-${esc(r.key)}"><span class="ref-num">[${r.num}]</span><span>${esc(parts)}</span></li>`;
    }).join('');
    refsHtml = `
      <section class="paper-refs wide-block" id="sec-references">
        <h2 class="paper-h2">References</h2>
        <ol class="ref-list">${items}</ol>
      </section>
    `;
  }

  return `${headerHtml}${abstractHtml}<div class="paper-body-flow">${bodySections.join('')}</div>${refsHtml}`;
}

function renderMathIn(el) {
  if (!el || typeof window.renderMathInElement !== 'function') return;
  try {
    window.renderMathInElement(el, {
      delimiters: [
        { left: '$$', right: '$$', display: true },
        { left: '\\[', right: '\\]', display: true },
        { left: '$', right: '$', display: false },
        { left: '\\(', right: '\\)', display: false },
      ],
      macros: {
        '\\ctc': '\\mathrm{CTC}',
        '\\R': '\\mathbb{R}',
      },
      throwOnError: false,
      strict: false,
    });
  } catch (_) {}
}

function bindCanvasInteractions(canvas) {
  // Section edit buttons (hidden for read-only docx)
  const isDocx = state.doc?.kind === 'docx';
  canvas.querySelectorAll('.sec-edit-btn').forEach(btn => {
    if (isDocx) { btn.hidden = true; return; }
    btn.onclick = () => openSectionEditor(btn.dataset.secId);
  });
  // Double-click any single paragraph to quick-edit its exact LaTeX lines
  if (!isDocx) {
    canvas.querySelectorAll('.editable-para').forEach(p => {
      p.ondblclick = () => {
        const sl = Number(p.dataset.startLine || 0);
        const el = Number(p.dataset.endLine || 0);
        if (!sl || !el || !state.doc?.raw_tex) return;
        const lines = state.doc.raw_tex.split('\n');
        const chunk = lines.slice(sl - 1, el).join('\n');
        state.editingSection = { start_line: sl, end_line: el, title: `单段精修（第 ${sl}–${el} 行）`, tex: chunk };
        $('#secModalTitle').textContent = `单段精修（第 ${sl}–${el} 行）`;
        $('#secModalMeta').textContent = `${state.doc.tex_path} · 双击正文任意段落均可触发`;
        $('#secModalTextarea').value = chunk;
        $('#sectionModal').hidden = false;
        $('#secModalTextarea').focus();
      };
    });
  }
  // Figure layout/caption buttons
  canvas.querySelectorAll('.fig-edit-btn').forEach(btn => {
    btn.onclick = () => openFigureModal(Number(btn.dataset.figIdx));
  });
  // TikZ 1-click PDF jump
  canvas.querySelectorAll('.tikz-pdf-btn').forEach(btn => {
    btn.onclick = () => setMode('pdf');
  });
  // Dispatch modal
  $('#dispatchModalClose').onclick = () => { $('#dispatchModal').hidden = true; };
  $('#dispatchModalCancel').onclick = () => { $('#dispatchModal').hidden = true; };
  $('#dispatchModalSend').onclick = confirmDispatchToAgents;

  // Lightbox zoom on figures
  canvas.querySelectorAll('.paper-fig-img').forEach(img => {
    img.onclick = () => {
      const fig = img.closest('figure');
      const cap = fig?.querySelector('figcaption')?.textContent || img.alt || '';
      $('#lightboxImg').src = img.dataset.fullSrc || img.src;
      $('#lightboxCap').textContent = cap;
      $('#lightbox').hidden = false;
    };
  });
}

function renderPaperCanvases() {
  if (!state.doc) return;
  const htmlStr = buildPaperHtml(state.doc);
  [$('#paperCanvas'), $('#splitPreviewCanvas')].forEach(c => {
    if (!c) return;
    c.innerHTML = htmlStr;
    renderMathIn(c);
    bindCanvasInteractions(c);
  });
  applyLayout();
}

function renderPdfPane() {
  const doc = state.doc;
  const wrap = $('#pdfFrameWrap');
  if (!doc || !doc.pdf || !doc.pdf.url) {
    $('#pdfNameLabel').textContent = '暂无已编译 PDF';
    $('#pdfOpenNewTab').hidden = true;
    wrap.innerHTML = '<div class="canvas-empty">未找到已编译的 PDF，点击右上角「编译 PDF」生成。</div>';
    return;
  }
  $('#pdfNameLabel').textContent = doc.pdf.name;
  $('#pdfOpenNewTab').href = doc.pdf.url;
  $('#pdfOpenNewTab').hidden = false;
  wrap.innerHTML = `<iframe src="${esc(doc.pdf.url)}" title="Compiled PDF"></iframe>`;
}

/* ---------- Load Paper ---------- */
async function loadPaper(paperId, version = '') {
  state.activePaperId = paperId;
  state.activeRoundIdx = 0;
  renderPaperList();
  $('#paperCanvas').innerHTML = '<div class="canvas-empty">正在加载与渲染论文…</div>';
  try {
    const qs = version ? `?version=${encodeURIComponent(version)}` : '';
    const doc = await apiJson(`/api/papers/${encodeURIComponent(paperId)}${qs}`);
    state.doc = doc;
    state.activeVersion = doc.version;
    state.dirty = false;
    $('#editorDirtyBadge').hidden = true;

    $('#activePaperName').textContent = doc.id;
    const vsel = $('#versionSelect');
    vsel.innerHTML = (doc.versions || []).map(v => `<option value="${esc(v)}" ${v === doc.version ? 'selected' : ''}>${esc(v)}</option>`).join('');
    if (doc.venue) {
      $('#activeVenueTag').textContent = doc.venue;
      $('#activeVenueTag').hidden = false;
    } else {
      $('#activeVenueTag').hidden = true;
    }

    $('#editorFilePath').textContent = doc.tex_path || 'main.tex';
    $('#fullTexEditor').value = doc.raw_tex || '';

    // Toggle LaTeX-only controls when viewing a .docx manuscript
    const isDocx = doc.kind === 'docx';
    $('#modeEditBtn').hidden = isDocx;
    $('#modePdfBtn').hidden = isDocx;
    $('#compileBtn').hidden = isDocx;
    $('#historyDiffBtn').hidden = isDocx;
    if (isDocx && state.mode !== 'read') setMode('read');

    // Response to Reviewers quick button
    const respBtn = $('#responseBtn');
    if (doc.response_files && doc.response_files.length) {
      respBtn.href = `/api/papers/${encodeURIComponent(doc.id)}/asset?path=${encodeURIComponent(doc.response_files[0].rel)}&raw=1`;
      respBtn.hidden = false;
    } else {
      respBtn.hidden = true;
    }

    // Word & page stats in section nav bar
    const st = doc.stats || {};
    const statsParts = [];
    if (st.abstract_words) {
      const warnCls = st.abstract_words > 300 ? ' class="stat-warn"' : '';
      statsParts.push(`<span${warnCls}>摘要 ${st.abstract_words} 词</span>`);
    }
    if (st.total_words) statsParts.push(`全文 ${st.total_words.toLocaleString()} ${isDocx ? '字' : '词'}`);
    if (st.est_pages) statsParts.push(`≈${st.est_pages} 页`);
    $('#paperStatsBar').innerHTML = statsParts.join(' · ');

    renderSectionNav();
    renderFourReviewPanel();
    renderPaperCanvases();
    if (state.mode === 'pdf') renderPdfPane();
    $('#readView').scrollTop = 0;

    // Persist last viewed paper
    try { localStorage.setItem('desk_last_paper', JSON.stringify({ id: doc.id, version: doc.version })); } catch (_) {}
  } catch (e) {
    $('#paperCanvas').innerHTML = `<div class="canvas-empty">加载失败：${esc(e.message)}</div>`;
    showToast(`加载失败：${e.message}`, 3500);
  }
}

/* ---------- Modes ---------- */
function setMode(mode) {
  state.mode = mode;
  $('#modeReadBtn').setAttribute('aria-pressed', String(mode === 'read'));
  $('#modeEditBtn').setAttribute('aria-pressed', String(mode === 'edit'));
  $('#modePdfBtn').setAttribute('aria-pressed', String(mode === 'pdf'));
  $('#readView').hidden = mode !== 'read';
  $('#splitView').hidden = mode !== 'edit';
  $('#pdfView').hidden = mode !== 'pdf';
  if (mode === 'pdf') renderPdfPane();
}

/* ---------- Section Editing ---------- */
function openSectionEditor(secId) {
  if (!state.doc) return;
  const sec = (state.doc.sections || []).find(s => s.id === secId);
  if (!sec) return;
  state.editingSection = sec;
  $('#secModalTitle').textContent = `编辑：${sec.short_title || sec.title}`;
  $('#secModalMeta').textContent = `${state.doc.tex_path} · 第 ${sec.start_line}–${sec.end_line} 行`;
  $('#secModalTextarea').value = sec.tex || '';
  $('#sectionModal').hidden = false;
  $('#secModalTextarea').focus();
}

async function saveSectionEdit() {
  const sec = state.editingSection;
  if (!sec || !state.doc) return;
  const btn = $('#secModalSave');
  btn.disabled = true;
  btn.textContent = '保存中…';
  try {
    const res = await apiJson(`/api/papers/${encodeURIComponent(state.doc.id)}/save`, {
      version: state.doc.version,
      mode: 'section',
      start_line: sec.start_line,
      end_line: sec.end_line,
      tex: $('#secModalTextarea').value,
    });
    Object.assign(state.doc, res);
    $('#fullTexEditor').value = state.doc.raw_tex || '';
    state.dirty = false;
    $('#editorDirtyBadge').hidden = true;
    renderSectionNav();
    renderPaperCanvases();
    $('#sectionModal').hidden = true;
    showToast(`已保存并自动备份 (${res.backup})`);
  } catch (e) {
    showToast(`保存失败：${e.message}`, 3800);
  } finally {
    btn.disabled = false;
    btn.textContent = '保存本节';
  }
}

/* ---------- Full Source Save ---------- */
async function saveFullTex() {
  if (!state.doc) return;
  const btn = $('#editorSaveBtn');
  btn.disabled = true;
  btn.textContent = '保存中…';
  try {
    const res = await apiJson(`/api/papers/${encodeURIComponent(state.doc.id)}/save`, {
      version: state.doc.version,
      mode: 'full',
      tex: $('#fullTexEditor').value,
    });
    Object.assign(state.doc, res);
    state.dirty = false;
    $('#editorDirtyBadge').hidden = true;
    renderSectionNav();
    renderPaperCanvases();
    showToast(`已保存 main.tex（备份 ${res.backup}）`);
  } catch (e) {
    showToast(`保存失败：${e.message}`, 3800);
  } finally {
    btn.disabled = false;
    btn.textContent = '保存并刷新 (Ctrl+S)';
  }
}

/* ---------- Figure Layout & Caption Edit ---------- */
function openFigureModal(figIdx) {
  if (!state.doc) return;
  const fig = (state.doc.figures || [])[figIdx];
  if (!fig) return;
  state.editingFig = fig;
  $('#figModalTitle').textContent = `调整 Fig. ${fig.num} 排版与图注`;
  $('#figModalPath').textContent = `${fig.path || 'TikZ'} · 第 ${fig.start_line}–${fig.end_line} 行`;
  $('#figWidthRange').value = fig.width_pct || 100;
  $('#figWidthVal').textContent = `${fig.width_pct || 100}%`;
  const pl = $('#figPlacementSelect');
  const cleanPl = (fig.placement || '!t').replace(/[\[\]]/g, '');
  pl.value = Array.from(pl.options).some(o => o.value === cleanPl) ? cleanPl : '!t';
  $('#figCaptionInput').value = fig.caption_tex || '';
  $('#figModal').hidden = false;
}

async function saveFigureEdit() {
  const fig = state.editingFig;
  if (!fig || !state.doc) return;
  const btn = $('#figModalSave');
  btn.disabled = true;
  btn.textContent = '应用中…';
  try {
    const res = await apiJson(`/api/papers/${encodeURIComponent(state.doc.id)}/save`, {
      version: state.doc.version,
      mode: 'figure',
      start_line: fig.start_line,
      end_line: fig.end_line,
      width_pct: Number($('#figWidthRange').value),
      placement: $('#figPlacementSelect').value,
      caption_tex: $('#figCaptionInput').value,
    });
    Object.assign(state.doc, res);
    $('#fullTexEditor').value = state.doc.raw_tex || '';
    renderPaperCanvases();
    $('#figModal').hidden = true;
    showToast(`Fig. ${fig.num} 排版与图注已写回 main.tex`);
  } catch (e) {
    showToast(`保存失败：${e.message}`, 3800);
  } finally {
    btn.disabled = false;
    btn.textContent = '应用并保存';
  }
}

/* ---------- Compile LaTeX -> PDF ---------- */
async function compileCurrentPaper() {
  if (!state.doc) return;
  if (state.dirty) {
    await saveFullTex();
  }
  const btn = $('#compileBtn');
  const lbl = $('#compileBtnLabel');
  btn.disabled = true;
  lbl.textContent = '编译中…';
  showToast('正在运行 latexmk 编译 PDF，请稍候…', 4500);
  try {
    const res = await apiJson(`/api/papers/${encodeURIComponent(state.doc.id)}/compile`, {
      version: state.doc.version,
    });
    if (res.ok && res.pdf_url) {
      state.doc.pdf = { name: 'main.pdf', url: res.pdf_url, mtime: Date.now() / 1000 };
      showToast(`编译成功 (${res.elapsed}s)！已更新 PDF 预览`, 3200);
      setMode('pdf');
    } else {
      showToast(`编译有警告或失败 (exit ${res.returncode})，请检查源码`, 4500);
      console.warn('latexmk log tail:\n', res.log_tail);
    }
  } catch (e) {
    showToast(`编译请求失败：${e.message}`, 4000);
  } finally {
    btn.disabled = false;
    lbl.textContent = '编译 PDF';
  }
}

/* ---------- ScrollSpy for Section Nav ---------- */
function setupScrollSpy() {
  let ticking = false;
  $('#readView').addEventListener('scroll', () => {
    if (ticking || state.mode !== 'read') return;
    ticking = true;
    requestAnimationFrame(() => {
      ticking = false;
      const viewTop = $('#readView').getBoundingClientRect().top + 80;
      const secs = $$('#paperCanvas .paper-section, #paperCanvas .paper-refs');
      let currentId = secs[0]?.id;
      for (const s of secs) {
        if (s.getBoundingClientRect().top <= viewTop) currentId = s.id;
      }
      if (currentId) setActiveNavPill(currentId);
    });
  }, { passive: true });
}

/* ---------- Mobile Sidebar Drawer ---------- */
function openMobileSidebar() {
  $('#paperSidebar').classList.add('open');
  $('#sidebarMask').hidden = false;
}
function closeMobileSidebar() {
  $('#paperSidebar').classList.remove('open');
  $('#sidebarMask').hidden = true;
}

/* ---------- Wire Events ---------- */
function bindEvents() {
  $('#openSidebarBtn').onclick = openMobileSidebar;
  $('#closeSidebarBtn').onclick = closeMobileSidebar;
  $('#sidebarMask').onclick = closeMobileSidebar;

  $('#modeReadBtn').onclick = () => setMode('read');
  $('#modeEditBtn').onclick = () => setMode('edit');
  $('#modePdfBtn').onclick = () => setMode('pdf');

  $('#versionSelect').onchange = e => {
    if (state.activePaperId) loadPaper(state.activePaperId, e.target.value);
  };
  $('#reviewRoundSelect').onchange = e => {
    state.activeRoundIdx = Number(e.target.value) || 0;
    renderFourReviewPanel();
  };

  $('#themeBtn').onclick = () => {
    const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = next;
    localStorage.setItem('desk_theme', next);
    $('#themeBtn').textContent = next === 'dark' ? '☀' : '☾';
  };

  // Layout popover
  $('#layoutBtn').onclick = e => {
    e.stopPropagation();
    $('#layoutPopover').hidden = !$('#layoutPopover').hidden;
  };
  document.addEventListener('click', e => {
    const pop = $('#layoutPopover');
    if (!pop.hidden && !pop.contains(e.target) && e.target !== $('#layoutBtn')) {
      pop.hidden = true;
    }
  });
  $$('#fontSeg button').forEach(b => {
    b.onclick = () => { state.layout.font = b.dataset.font; applyLayout(); saveLayout(); };
  });
  $$('#colSeg button').forEach(b => {
    b.onclick = () => { state.layout.col = b.dataset.col; applyLayout(); saveLayout(); };
  });
  $('#fontSizeRange').oninput = e => { state.layout.fontSize = Number(e.target.value); applyLayout(); saveLayout(); };
  $('#lineHeightRange').oninput = e => { state.layout.lineHeight = Number(e.target.value); applyLayout(); saveLayout(); };
  $('#revToggle').onchange = e => { state.layout.showRev = e.target.checked; applyLayout(); saveLayout(); };

  // Full editor + debounced live draft preview
  let previewTimer = null;
  $('#fullTexEditor').addEventListener('input', () => {
    state.dirty = true;
    $('#editorDirtyBadge').hidden = false;
    clearTimeout(previewTimer);
    previewTimer = setTimeout(async () => {
      if (state.mode !== 'edit' || !state.doc) return;
      try {
        const res = await apiJson(`/api/papers/${encodeURIComponent(state.doc.id)}/preview`, {
          version: state.doc.version,
          tex: $('#fullTexEditor').value,
        });
        const draftDoc = { ...state.doc, ...res };
        const pane = $('#splitPreviewCanvas');
        pane.innerHTML = buildPaperHtml(draftDoc);
        renderMathIn(pane);
        bindCanvasInteractions(pane);
        applyLayout();
      } catch (_) {}
    }, 650);
  });
  document.addEventListener('click', e => {
    const fpop = $('#figJumpPopover');
    if (fpop && !fpop.hidden && !fpop.contains(e.target) && e.target.id !== 'figJumpBtn') {
      fpop.hidden = true;
    }
  });
  $('#editorSaveBtn').onclick = saveFullTex;
  $('#compileBtn').onclick = compileCurrentPaper;
  $('#pdfRecompileBtn').onclick = compileCurrentPaper;

  // Section modal
  $('#secModalClose').onclick = () => { $('#sectionModal').hidden = true; };
  $('#secModalCancel').onclick = () => { $('#sectionModal').hidden = true; };
  $('#secModalSave').onclick = saveSectionEdit;

  // Figure modal
  $('#figWidthRange').oninput = e => { $('#figWidthVal').textContent = `${e.target.value}%`; };
  $('#figModalClose').onclick = () => { $('#figModal').hidden = true; };
  $('#figModalCancel').onclick = () => { $('#figModal').hidden = true; };
  $('#figModalSave').onclick = saveFigureEdit;

  // Review modal
  $('#revModalClose').onclick = () => { $('#reviewModal').hidden = true; };
  $('#revModalOk').onclick = () => { $('#reviewModal').hidden = true; };
  $('#revDispatchSelectedBtn').onclick = openBatchDispatchModal;
  $('#revSelectTodoBtn').onclick = () => {
    const round = state.activeReviewRound;
    if (!round) return;
    const checks = state.doc?.review_checks || {};
    const revs = state.activeRevTab >= 0 ? [round.reviewers[state.activeRevTab]].filter(Boolean) : (round.reviewers || []);
    for (const rv of revs) {
      (rv.weaknesses || []).forEach((t, i) => {
        const k = `${round.id}:${rv.id}:w:${i}`;
        if (!checks[k]) state.selectedReviewItems.set(k, { revId: rv.id, revRole: rv.role, tag: `W${i + 1}`, text: t });
      });
      (rv.questions || []).forEach((t, i) => {
        const k = `${round.id}:${rv.id}:q:${i}`;
        if (!checks[k]) state.selectedReviewItems.set(k, { revId: rv.id, revRole: rv.role, tag: `Q${i + 1}`, text: t });
      });
    }
    openReviewerModal(round, state.activeRevTab);
  };
  $('#revClearSelBtn').onclick = () => {
    state.selectedReviewItems.clear();
    if (state.activeReviewRound) openReviewerModal(state.activeReviewRound, state.activeRevTab);
  };

  // Search & Consistency Modal
  $('#searchBtn').onclick = openSearchModal;
  $('#searchModalClose').onclick = () => { $('#searchModal').hidden = true; };
  $('#searchInput').addEventListener('input', () => runConsistencySearch($('#searchInput').value));

  // History Backup & Diff Modal
  $('#historyDiffBtn').onclick = openDiffModal;
  $('#diffModalClose').onclick = () => { $('#diffModal').hidden = true; };
  $('#backupSelect').onchange = e => loadBackupDiff(e.target.value);
  $('#restoreBackupBtn').onclick = restoreSelectedBackup;

  // Dispatch modal
  $('#dispatchModalClose').onclick = () => { $('#dispatchModal').hidden = true; };
  $('#dispatchModalCancel').onclick = () => { $('#dispatchModal').hidden = true; };
  $('#dispatchModalSend').onclick = confirmDispatchToAgents;

  // Lightbox
  $('#lightboxClose').onclick = () => { $('#lightbox').hidden = true; };
  $('#lightbox').onclick = e => { if (e.target === $('#lightbox')) $('#lightbox').hidden = true; };

  // Keyboard shortcuts
  document.addEventListener('keydown', e => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      openSearchModal();
    } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') {
      if (!$('#sectionModal').hidden) {
        e.preventDefault();
        saveSectionEdit();
      } else if (state.mode === 'edit') {
        e.preventDefault();
        saveFullTex();
      }
    } else if (e.key === 'Escape') {
      $('#sectionModal').hidden = true;
      $('#figModal').hidden = true;
      $('#reviewModal').hidden = true;
      $('#dispatchModal').hidden = true;
      $('#searchModal').hidden = true;
      $('#diffModal').hidden = true;
      $('#lightbox').hidden = true;
      $('#layoutPopover').hidden = true;
      $('#figJumpPopover').hidden = true;
    }
  });

  setupScrollSpy();
}

/* ---------- Full-Text & Number Consistency Search ---------- */
function openSearchModal() {
  if (!state.doc) return;
  // Extract frequent metric numbers (e.g. 27.54, 1.22, 5.14) from abstract & paper for 1-click audit
  const absSec = (state.doc.sections || []).find(s => s.id === 'sec-abstract');
  const seedText = (absSec ? absSec.html : (state.doc.sections?.[0]?.html || '')).replace(/<[^>]+>/g, ' ');
  const nums = Array.from(new Set(seedText.match(/\b\d+\.\d+\b/g) || [])).slice(0, 12);
  const qbox = $('#searchQuickNums');
  qbox.innerHTML = nums.length
    ? nums.map(n => `<button type="button" class="qnum-chip" data-q="${esc(n)}">${esc(n)}</button>`).join('')
    : '';
  qbox.querySelectorAll('.qnum-chip').forEach(b => {
    b.onclick = () => { $('#searchInput').value = b.dataset.q; runConsistencySearch(b.dataset.q); };
  });
  $('#searchModal').hidden = false;
  $('#searchInput').focus();
  if ($('#searchInput').value.trim()) runConsistencySearch($('#searchInput').value);
}

function runConsistencySearch(rawQuery) {
  const q = (rawQuery || '').trim();
  const box = $('#searchResults');
  if (!q || !state.doc) {
    $('#searchCountBadge').textContent = '0 处匹配';
    box.innerHTML = '<div class="review-empty">输入关键词或点击上方高频指标数字即可一键核对全文一致性。</div>';
    return;
  }
  const qLow = q.toLowerCase();
  const hits = [];
  const addHit = (loc, targetId, plainText) => {
    const low = plainText.toLowerCase();
    let idx = 0, count = 0;
    while ((idx = low.indexOf(qLow, idx)) !== -1 && count < 4) {
      const start = Math.max(0, idx - 55);
      const end = Math.min(plainText.length, idx + q.length + 75);
      const before = esc(plainText.slice(start, idx));
      const match = esc(plainText.slice(idx, idx + q.length));
      const after = esc(plainText.slice(idx + q.length, end));
      hits.push({ loc, targetId, snippet: `${start > 0 ? '…' : ''}${before}<mark>${match}</mark>${after}${end < plainText.length ? '…' : ''}` });
      idx += q.length;
      count++;
    }
  };
  for (const s of (state.doc.sections || [])) {
    const plain = s.html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
    addHit(s.short_title || s.title, s.id, plain);
  }
  for (const f of (state.doc.figures || [])) {
    if (f.caption) addHit(`Fig. ${f.num} 图注`, `fig-${f.num}`, f.caption);
  }
  for (const t of (state.doc.tables || [])) {
    if (t.caption) addHit(`Table ${t.roman} 表题`, `tab-${t.num}`, t.caption);
  }
  $('#searchCountBadge').textContent = `${hits.length} 处匹配`;
  if (!hits.length) {
    box.innerHTML = `<div class="review-empty">未在当前论文中找到 “${esc(q)}”。</div>`;
    return;
  }
  box.innerHTML = hits.map(h => `
    <button type="button" class="sr-card" data-jump="${esc(h.targetId)}">
      <div class="sr-loc">${esc(h.loc)}</div>
      <div class="sr-snip">${h.snippet}</div>
    </button>
  `).join('');
  box.querySelectorAll('.sr-card').forEach(b => {
    b.onclick = () => {
      $('#searchModal').hidden = true;
      if (state.mode === 'pdf') setMode('read');
      const container = state.mode === 'edit' ? $('#splitPreviewPane') : $('#readView');
      const el = container.querySelector(`#${CSS.escape(b.dataset.jump)}`) || document.getElementById(b.dataset.jump);
      if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' });
    };
  });
}

/* ---------- History Backup & Diff Modal ---------- */
async function openDiffModal() {
  if (!state.doc || state.doc.kind === 'docx') return;
  $('#diffModal').hidden = false;
  $('#diffViewer').textContent = '正在加载备份列表…';
  try {
    const res = await apiJson(`/api/papers/${encodeURIComponent(state.doc.id)}/backups?version=${encodeURIComponent(state.doc.version)}`);
    const bks = res.backups || [];
    const sel = $('#backupSelect');
    if (!bks.length) {
      sel.innerHTML = '<option value="">暂无历史备份</option>';
      $('#restoreBackupBtn').disabled = true;
      $('#diffViewer').textContent = '当前论文还没有网页保存备份记录（首次在网页保存修改后会自动生成备份）。';
      return;
    }
    $('#restoreBackupBtn').disabled = false;
    sel.innerHTML = bks.map(b => `<option value="${esc(b.name)}">${esc(b.name)} (${(b.size / 1024).toFixed(1)} KB)</option>`).join('');
    await loadBackupDiff(bks[0].name);
  } catch (e) {
    $('#diffViewer').textContent = `加载失败：${e.message}`;
  }
}

async function loadBackupDiff(backupName) {
  if (!backupName || !state.doc) return;
  $('#diffViewer').textContent = '正在计算 Diff…';
  try {
    const res = await apiJson(`/api/papers/${encodeURIComponent(state.doc.id)}/backups?version=${encodeURIComponent(state.doc.version)}&compare=${encodeURIComponent(backupName)}`);
    const lines = res.diff || [];
    if (!lines.length) {
      $('#diffViewer').textContent = '当前 main.tex 与该备份完全一致，无差异。';
      return;
    }
    $('#diffViewer').innerHTML = lines.map(ln => {
      if (ln.startsWith('@@')) return `<span class="diff-hunk">${esc(ln)}</span>`;
      if (ln.startsWith('+') && !ln.startsWith('+++')) return `<span class="diff-add">${esc(ln)}</span>`;
      if (ln.startsWith('-') && !ln.startsWith('---')) return `<span class="diff-del">${esc(ln)}</span>`;
      return `<span>${esc(ln)}\n</span>`;
    }).join('');
  } catch (e) {
    $('#diffViewer').textContent = `对比失败：${e.message}`;
  }
}

async function restoreSelectedBackup() {
  const bname = $('#backupSelect').value;
  if (!bname || !state.doc) return;
  if (!confirm(`确认将 ${state.doc.id} 回滚到备份 ${bname}？（当前版本也会自动备份，不会丢失）`)) return;
  try {
    const res = await apiJson(`/api/papers/${encodeURIComponent(state.doc.id)}/restore`, {
      version: state.doc.version,
      backup: bname,
    });
    Object.assign(state.doc, res);
    $('#fullTexEditor').value = state.doc.raw_tex || '';
    renderSectionNav();
    renderPaperCanvases();
    $('#diffModal').hidden = true;
    showToast(`已成功回滚到 ${bname}`);
  } catch (e) {
    showToast(`回滚失败：${e.message}`, 3800);
  }
}

/* ---------- Boot ---------- */
async function boot() {
  initThemeAndLayout();
  bindEvents();
  try {
    const res = await apiJson('/api/papers');
    state.papers = res.papers || [];
    renderPaperList();
    if (state.papers.length) {
      let targetId = state.papers[0].id;
      let targetVer = '';
      try {
        const saved = JSON.parse(localStorage.getItem('desk_last_paper') || 'null');
        if (saved && state.papers.some(p => p.id === saved.id)) {
          targetId = saved.id;
          targetVer = saved.version || '';
        }
      } catch (_) {}
      await loadPaper(targetId, targetVer);
    }
  } catch (e) {
    $('#paperList').innerHTML = `<div class="ps-loading">加载论文列表失败：${esc(e.message)}</div>`;
  }
}

boot();
