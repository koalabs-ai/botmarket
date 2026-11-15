/* VENDORED from koa/07_tools/koa-base/snippets/ks-theme.js on 2026-08-01.
 * Canon source: koa-base/snippets/ks-theme.js · contract: koa-base/patterns/_theme.md
 * Deploy target has no access to koa-base — this is a copy, NOT a symlink.
 * Re-vendor if the canon file changes (check header date vs canon mtime).
 */
/**
 * ks-theme.js — KOA theme runtime
 *
 * Single source of truth for theme resolution and cross-frame sync.
 * Source-of-truth contract: 07_tools/koa-base/patterns/_theme.md
 *
 * Order of precedence (highest wins):
 *   1. ?theme=light|dark querystring (locked for the page lifetime — does NOT persist)
 *   2. localStorage['koa-theme']
 *   3. prefers-color-scheme media query
 *   4. fallback: 'dark'
 *
 * Cross-frame protocol:
 *   - Parent emits:  iframe.contentWindow.postMessage({type:'koa-theme', value:'dark'|'light'}, '*')
 *   - Child listens: window.addEventListener('message', ...) below.
 *
 * Drop this in the <head> BEFORE paint to avoid flash:
 *   <script src="/koa-base/snippets/ks-theme.js"></script>
 */
(function () {
  'use strict';

  var STORAGE_KEY = 'koa-theme';
  var MSG_TYPE = 'koa-theme';

  function fromQuery() {
    try {
      var p = new URLSearchParams(window.location.search).get('theme');
      return p === 'light' || p === 'dark' ? p : null;
    } catch (e) { return null; }
  }
  function fromStorage() {
    try {
      var s = localStorage.getItem(STORAGE_KEY);
      return s === 'light' || s === 'dark' ? s : null;
    } catch (e) { return null; }
  }
  function fromMedia() {
    try {
      return window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
    } catch (e) { return 'dark'; }
  }
  function apply(theme, persist) {
    document.documentElement.setAttribute('data-theme', theme);
    if (persist) {
      try { localStorage.setItem(STORAGE_KEY, theme); } catch (e) {}
    }
    try {
      window.dispatchEvent(new CustomEvent('koa-theme-changed', { detail: { theme: theme } }));
    } catch (e) {}
  }

  // Querystring locks the page for its lifetime and does NOT persist.
  var qs = fromQuery();
  var initial = qs || fromStorage() || fromMedia() || 'dark';
  apply(initial, false);

  // Cross-frame listener — parent emits {type:'koa-theme', value:'dark|light'}.
  // Ignored if querystring forced a theme for this iframe.
  window.addEventListener('message', function (ev) {
    if (qs) return; // querystring wins for the page lifetime
    var d = ev && ev.data;
    if (!d || d.type !== MSG_TYPE) return;
    if (d.value !== 'light' && d.value !== 'dark') return;
    apply(d.value, true);
  });

  // Public API for in-page toggles.
  window.KsTheme = {
    get: function () { return document.documentElement.getAttribute('data-theme') || 'dark'; },
    set: function (theme) {
      if (theme !== 'light' && theme !== 'dark') return;
      apply(theme, !qs);
      // Notify all child iframes too.
      var frames = document.querySelectorAll('iframe');
      for (var i = 0; i < frames.length; i++) {
        try { frames[i].contentWindow.postMessage({ type: MSG_TYPE, value: theme }, '*'); } catch (e) {}
      }
    },
    toggle: function () {
      var next = this.get() === 'dark' ? 'light' : 'dark';
      this.set(next);
      return next;
    }
  };
})();
