/* tajmi3 for iPhone: the link between the app page and the native app.
   Loaded before the page. It adds window.TajmiIOS (used by index.html), hides the page's own tab bar
   (the app draws it natively in Liquid Glass) and tells the app what the page is showing. */
(function () {
  'use strict';
  var cfg = window.__TAJMI_IOS__ || {};
  function post(t, v) { try { window.webkit.messageHandlers.tajmi.postMessage({ t: t, v: v }); } catch (e) {} }

  window.TajmiIOS = {
    version: cfg.version || '',
    liveOK: cfg.liveOK !== false,
    state: function (json) { post('state', String(json)); },
    ready: function () { post('ready'); },
    settings: function () { post('settings'); }
  };
  /* the page's haptics (navigator.vibrate) become iPhone taps */
  try { navigator.vibrate = function (ms) { post('hap', Array.isArray(ms) ? ms[0] : +ms || 10); return true; }; } catch (e) {}

  var root = document.documentElement;
  function mark() { root = document.documentElement; if (root) root.classList.add('ios-app', 'ios-native', 'ios-glass'); }
  mark();

  /* the glass look for the page (cards, sheets, toast) and no CSS tab bar on the phone layout */
  var css = [
    'html.ios-native body:not(.wide) #nav{display:none!important}',
    'html.ios-glass body:not(.has-bg){background:radial-gradient(120% 55% at 100% 0%,color-mix(in srgb,var(--acc) 24%,transparent),transparent 62%),radial-gradient(90% 45% at 0% 100%,color-mix(in srgb,var(--acc) 14%,transparent),transparent 60%),var(--bg);background-color:var(--bg);min-height:100vh}',
    'html.ios-glass .card{background:rgba(var(--card-r),.52);-webkit-backdrop-filter:blur(26px) saturate(1.8);backdrop-filter:blur(26px) saturate(1.8);border-color:rgba(255,255,255,.14);box-shadow:inset 0 1px 0 rgba(255,255,255,.22),inset 0 0 0 .5px rgba(255,255,255,.05),0 18px 40px -22px rgba(0,0,0,.55)}',
    'html.ios-glass:not([data-t=dark]) .card{background:rgba(255,255,255,.58);border-color:rgba(255,255,255,.75);box-shadow:inset 0 1px 0 #fff,0 18px 40px -22px rgba(27,36,64,.35)}',
    'html.ios-glass #sc{background:rgba(var(--card-r),.74);-webkit-backdrop-filter:blur(34px) saturate(1.8);backdrop-filter:blur(34px) saturate(1.8);box-shadow:inset 0 1px 0 rgba(255,255,255,.2)}',
    'html.ios-glass #sheet.on{background:rgba(0,0,0,.35)}',
    'html.ios-glass #toast{-webkit-backdrop-filter:blur(24px) saturate(1.8);backdrop-filter:blur(24px) saturate(1.8)}',
    /* small round page buttons (back, close, edit) in glass */
    'html.ios-glass .ib{background:rgba(var(--card-r),.42);-webkit-backdrop-filter:blur(18px) saturate(1.8);backdrop-filter:blur(18px) saturate(1.8);border-color:rgba(255,255,255,.18);box-shadow:inset 0 1px 0 rgba(255,255,255,.28),0 8px 20px -12px rgba(0,0,0,.5);border-radius:50%;transition:transform .25s cubic-bezier(.22,1,.36,1)}',
    'html.ios-glass:not([data-t=dark]) .ib{background:rgba(255,255,255,.55);border-color:rgba(255,255,255,.8)}',
    'html.ios-glass .ib:active{transform:scale(.88)}',
    'html.ios-glass .ib.d{border-radius:50%}',
    /* an app, not a web page: no long-press menus, no text selection outside fields, no tap flash */
    'html.ios-app body{-webkit-touch-callout:none;-webkit-user-select:none;user-select:none;overscroll-behavior-y:none}',
    'html.ios-app input,html.ios-app textarea,html.ios-app [contenteditable]{-webkit-user-select:text;user-select:text;-webkit-touch-callout:default}',
    'html.ios-app img{-webkit-user-drag:none}',
    'html.ios-glass body.wide #nav{background:rgba(var(--card-r),.5);-webkit-backdrop-filter:blur(26px) saturate(1.8);backdrop-filter:blur(26px) saturate(1.8);border-color:rgba(255,255,255,.16);box-shadow:inset 0 1px 0 rgba(255,255,255,.22),0 18px 40px -16px rgba(0,0,0,.5)}'
  ].join('\n');

  /* switch tab from the native bar: the same as tapping the page's own button */
  window.iosNav = function (t) {
    var b = t === 'add' ? document.querySelector('#nav .nadd') : document.querySelector('#nav button[data-v="' + t + '"]');
    if (b) b.click();
  };

  var kb = false, last = '', queued = false, compact = false, lastY = 0;
  /* like iOS 26 tab bars: smaller while scrolling down, full size when scrolling up or at the top */
  window.addEventListener('scroll', function () {
    var y = window.scrollY || 0, c = compact;
    if (y < 40) c = false; else if (y > lastY + 6) c = true; else if (y < lastY - 6) c = false;
    if (Math.abs(y - lastY) > 6 || y < 40) lastY = y;
    if (c !== compact) { compact = c; soon(); }
  }, { passive: true });
  function report() {
    queued = false;
    root = document.documentElement;
    var nav = document.getElementById('nav'); if (!nav || !root || !document.body) return;
    var sh = document.getElementById('sheet'), lb = document.getElementById('lb'), on = nav.querySelector('button.on');
    var st = {
      tab: on ? on.getAttribute('data-v') : '',
      /* 7.0 bar: the round add button in the middle has no tab of its own */
      tabs: Array.prototype.map.call(nav.querySelectorAll('button'), function (b) {
        var add = b.classList.contains('nadd');
        return { v: add ? 'add' : b.getAttribute('data-v'), l: add ? (b.getAttribute('aria-label') || 'سجّل') : (b.textContent || '').trim() };
      }),
      wide: document.body.classList.contains('wide'),
      hidden: nav.style.display === 'none' || kb || !!(sh && sh.classList.contains('on')) || !!(lb && lb.classList.contains('on')),
      canBack: window.iosCanBack ? !!window.iosCanBack() : (!!(sh && sh.classList.contains('on')) || !!(lb && lb.classList.contains('on')) || (!!on && on.getAttribute('data-v') !== 'home')),
      compact: compact,
      acc: getComputedStyle(root).getPropertyValue('--acc').trim(),
      onAcc: getComputedStyle(root).getPropertyValue('--ai').trim(),
      dark: root.getAttribute('data-t') === 'dark'
    };
    var s = JSON.stringify(st);
    if (s !== last) { last = s; post('chrome', st); }
  }
  function soon() { if (!queued) { queued = true; requestAnimationFrame(report); } }

  document.addEventListener('DOMContentLoaded', function () {
    mark();
    /* no pinch zoom, like an app */
    var vp = document.querySelector('meta[name=viewport]');
    if (vp && !/maximum-scale/.test(vp.content)) vp.content += ', maximum-scale=1, user-scalable=no';
    var el = document.createElement('style'); el.id = 'ios-glass'; el.textContent = css; document.head.appendChild(el);
    var mo = new MutationObserver(soon);
    var opt = { attributes: true, attributeFilter: ['class', 'style', 'data-t'] };
    mo.observe(root, opt);
    mo.observe(document.body, opt);
    var app = document.getElementById('app');
    if (app) mo.observe(app, { childList: true });   /* a new screen (settings section, account) was drawn */
    ['nav', 'sheet', 'lb'].forEach(function (id) {
      var n = document.getElementById(id);
      if (n) mo.observe(n, { attributes: true, attributeFilter: ['class', 'style'], subtree: true, childList: true });
    });
    soon();
  });
  function isField(t) { return t && (t.tagName === 'INPUT' && !/^(button|checkbox|radio|range|file|color)$/i.test(t.type) || t.tagName === 'TEXTAREA' || t.isContentEditable); }
  document.addEventListener('focusin', function (e) { if (isField(e.target)) { kb = true; soon(); } });
  document.addEventListener('focusout', function () { setTimeout(function () { kb = isField(document.activeElement); soon(); }, 60); });
  window.addEventListener('resize', soon);
})();
