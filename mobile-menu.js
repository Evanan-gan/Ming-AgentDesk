/* Phone-only: fold the topbar tool icons into one "更多" menu. Each row just clicks the
   original button, so every existing handler (notify modal, GPU modal, history…) keeps working. */
(function () {
  'use strict';
  const right = document.querySelector('.topbar-right');
  const switcher = document.getElementById('viewSwitch');
  if (!right || !switcher) return;
  const ITEMS = [
    ['notifyBtn', '通知'], ['hubBtn', '助理中心'], ['calendarBtn', '日程'],
    ['papersBtn', '论文库'], ['gpuBtn', 'GPU 监控'], ['historyBtn', '历史记录'],
  ];
  const DOTS = ['notifyBadgeDot', 'hubDot'];

  const btn = document.createElement('button');
  btn.id = 'moreBtn';
  btn.type = 'button';
  btn.className = 'icon-btn more-btn';
  btn.setAttribute('aria-label', '更多功能');
  btn.setAttribute('aria-expanded', 'false');
  btn.innerHTML = '<svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor"><circle cx="5" cy="12" r="1.9"/><circle cx="12" cy="12" r="1.9"/><circle cx="19" cy="12" r="1.9"/></svg><span class="more-dot" hidden></span>';
  right.insertBefore(btn, switcher);

  const menu = document.createElement('div');
  menu.id = 'moreMenu';
  menu.className = 'more-menu';
  menu.hidden = true;
  menu.setAttribute('role', 'menu');
  document.body.appendChild(menu);

  function build() {
    menu.innerHTML = ITEMS.map(([id, label]) => {
      const src = document.getElementById(id);
      if (!src) return '';
      const svg = src.querySelector('svg');
      const dot = (id === 'notifyBtn' && !document.getElementById('notifyBadgeDot')?.hidden) ||
                  (id === 'hubBtn' && !document.getElementById('hubDot')?.hidden);
      return `<button type="button" role="menuitem" class="more-item" data-target="${id}">
        <span class="more-ic">${svg ? svg.outerHTML : ''}</span><span class="more-lb">${label}</span>${dot ? '<span class="more-item-dot"></span>' : ''}</button>`;
    }).join('');
  }
  function syncDot() {
    btn.querySelector('.more-dot').hidden = !DOTS.some(id => { const el = document.getElementById(id); return el && !el.hidden; });
  }
  function open(o) {
    if (o) build();
    menu.hidden = !o;
    btn.setAttribute('aria-expanded', String(o));
  }
  btn.addEventListener('click', e => { e.stopPropagation(); open(menu.hidden); });
  menu.addEventListener('click', e => {
    const it = e.target.closest('[data-target]');
    if (!it) return;
    open(false);
    const src = document.getElementById(it.dataset.target);
    if (src) src.click();
  });
  document.addEventListener('click', e => { if (!menu.hidden && !menu.contains(e.target) && e.target !== btn) open(false); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') open(false); });
  window.addEventListener('resize', () => { if (!matchMedia('(max-width: 520px)').matches) open(false); });

  const mo = new MutationObserver(syncDot);
  DOTS.forEach(id => { const el = document.getElementById(id); if (el) mo.observe(el, { attributes: true, attributeFilter: ['hidden'] }); });
  syncDot();
  // hubDot is created later by today-card.js on first refresh
  setTimeout(() => { const el = document.getElementById('hubDot'); if (el) mo.observe(el, { attributes: true, attributeFilter: ['hidden'] }); syncDot(); }, 4000);
})();
