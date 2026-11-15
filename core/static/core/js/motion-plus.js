/* MailForge motion-plus.js
   Pure progressive enhancement. Safe to remove: the app works without it.
   Features: count-up stats, sliding sidebar highlight, cursor glow on cards,
   badge bump. Works with Turbo (re-runs on turbo:load). */
(function () {
  'use strict';
  if (window.__mfMotionPlus) return;
  window.__mfMotionPlus = true;

  var reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var navPrev = null; // remembers where the highlight was before a Turbo visit

  /* ---------- 1. Count-up on stat numbers ---------- */
  function countUp(el) {
    if (el.dataset.mfCounted) return;
    var raw = (el.textContent || '').trim();
    var m = raw.match(/^(-?[\d,]*\.?\d+)(.*)$/);
    if (!m) return;
    var target = parseFloat(m[1].replace(/,/g, ''));
    if (!isFinite(target) || target === 0) return;
    var suffix = m[2] || '';
    var decimals = (m[1].split('.')[1] || '').length;
    var grouped = m[1].indexOf(',') !== -1;
    el.dataset.mfCounted = '1';
    if (reduce) return;
    var start = null, dur = 900;
    function fmt(v) {
      var s = v.toFixed(decimals);
      return (grouped ? Number(s).toLocaleString('en-US', { minimumFractionDigits: decimals, maximumFractionDigits: decimals }) : s) + suffix;
    }
    function step(ts) {
      if (start === null) start = ts;
      var p = Math.min((ts - start) / dur, 1);
      var eased = 1 - Math.pow(1 - p, 4);
      el.textContent = fmt(target * eased);
      if (p < 1) requestAnimationFrame(step); else el.textContent = raw;
    }
    el.textContent = fmt(0);
    requestAnimationFrame(step);
  }

  function initCounts() {
    document.querySelectorAll('.app .stat-value').forEach(countUp);
  }

  /* ---------- 2. Sliding sidebar highlight ---------- */
  function placeIndicator(nav, ind, link, animate) {
    var y = link.offsetTop;
    var h = link.offsetHeight;
    if (!animate) ind.style.transition = 'none';
    ind.style.height = h + 'px';
    ind.style.transform = 'translateY(' + y + 'px)';
    if (!animate) { void ind.offsetWidth; ind.style.transition = ''; }
  }

  function initNav() {
    var nav = document.querySelector('.app .nav-groups');
    if (!nav) return;
    var active = nav.querySelector('.nav-link.active');
    var old = nav.querySelector('.nav-indicator');
    if (old) old.remove();
    if (!active) { nav.classList.remove('has-indicator'); return; }
    var ind = document.createElement('span');
    ind.className = 'nav-indicator';
    ind.setAttribute('aria-hidden', 'true');
    nav.insertBefore(ind, nav.firstChild);
    nav.classList.add('has-indicator');
    if (navPrev && !reduce) {
      placeIndicator(nav, ind, { offsetTop: navPrev.y, offsetHeight: navPrev.h }, false);
      requestAnimationFrame(function () {
        requestAnimationFrame(function () { placeIndicator(nav, ind, active, true); });
      });
    } else {
      placeIndicator(nav, ind, active, false);
    }
    navPrev = null;
  }

  document.addEventListener('click', function (e) {
    var link = e.target.closest && e.target.closest('.app .nav-link');
    if (!link) return;
    var ind = document.querySelector('.app .nav-indicator');
    if (ind) {
      var m = /translateY\(([-\d.]+)px\)/.exec(ind.style.transform || '');
      navPrev = { y: m ? parseFloat(m[1]) : 0, h: parseFloat(ind.style.height) || 40 };
    }
  }, true);

  /* ---------- 3. Cursor glow on cards ---------- */
  document.addEventListener('pointermove', function (e) {
    var card = e.target.closest && e.target.closest('.app .panel, .app .stats-cell');
    if (!card) return;
    var r = card.getBoundingClientRect();
    card.style.setProperty('--mx', (e.clientX - r.left) + 'px');
    card.style.setProperty('--my', (e.clientY - r.top) + 'px');
  }, { passive: true });

  /* ---------- 4. Bump the recipient badge when its number changes ---------- */
  function watchBadge() {
    var badge = document.getElementById('countBadge');
    if (!badge || badge.dataset.mfWatch) return;
    badge.dataset.mfWatch = '1';
    new MutationObserver(function () {
      badge.classList.remove('bump');
      void badge.offsetWidth;
      badge.classList.add('bump');
    }).observe(badge, { childList: true, characterData: true, subtree: true });
  }

  /* ---------- 5. Smooth theme switch ---------- */
  document.addEventListener('click', function (e) {
    if (!(e.target.closest && e.target.closest('[data-theme-toggle]'))) return;
    var root = document.documentElement;
    root.classList.add('theme-anim');
    window.setTimeout(function () { root.classList.remove('theme-anim'); }, 320);
  }, true);

  /* ---------- init ---------- */
  function init() {
    try { initCounts(); initNav(); watchBadge(); } catch (err) { /* never break the app */ }
  }

  document.addEventListener('turbo:load', init);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
}());