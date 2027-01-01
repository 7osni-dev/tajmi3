// الجسر بين صفحة التطبيق وكروم (مثل TajmiDesktop بنسخة الكمبيوتر)
(function () {
  'use strict';
  const Q = new URLSearchParams(location.search);
  const POPUP = Q.get('popup') === '1';
  const KEY = 'tajmi3_v1', AK = 'tajmi3_acct';
  const WEB_CID = '194654000626-2efd9v4gtctt20k1pco63si2iuldnd7v.apps.googleusercontent.com';
  if (POPUP) document.documentElement.classList.add('ext-popup');

  const tab = (extra) => chrome.tabs.create({ url: chrome.runtime.getURL('app.html' + (extra || '')) });

  // Google sign-in: chrome.identity opens Google's page in its own small window.
  // The popup closes as soon as that window takes focus, so from the popup we
  // continue in a full tab, which stays open while the user picks the account.
  let flowBusy = false;
  function signIn(cid) {
    if (POPUP) { tab('?signin=1'); window.close(); return; }
    // Chrome allows one Google window at a time: a second press would only fail
    if (flowBusy) { window.onGoogleError && window.onGoogleError('busy'); return; }
    flowBusy = true;
    const rnd = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, '0')).join('');
    const state = rnd(), nonce = rnd();
    const p = new URLSearchParams({
      client_id: cid, redirect_uri: chrome.identity.getRedirectURL(), response_type: 'id_token',
      scope: 'openid email profile', nonce, state, prompt: 'select_account'
    });
    chrome.identity.launchWebAuthFlow({ url: 'https://accounts.google.com/o/oauth2/v2/auth?' + p, interactive: true }, (resp) => {
      flowBusy = false;
      const err = chrome.runtime.lastError;
      if (err || !resp) {
        const m = String((err && err.message) || '');
        window.onGoogleError && window.onGoogleError(/only one/i.test(m) ? 'busy' : /cancel|closed|did not approve/i.test(m) ? 'cancel' : 'error');
        if (m) console.warn('signin:', m);
        return;
      }
      const h = new URLSearchParams((new URL(resp).hash || '').slice(1));
      if (h.get('state') !== state || !h.get('id_token')) { window.onGoogleError && window.onGoogleError(h.get('error') === 'access_denied' ? 'cancel' : 'error'); return; }
      window.onGoogleToken && window.onGoogleToken(h.get('id_token'));
    });
  }

  // after every change the app calls update(): hand the summary (for the toolbar
  // badge) and the saved data to the background worker. The worker uploads it to
  // the server even if the popup closes before the app's own sync gets to run.
  let t = null;
  function update(json) {
    clearTimeout(t);
    t = setTimeout(() => {
      let ac = {}, data = null, ts = 0, base = null;
      try { ac = JSON.parse(localStorage.getItem(AK)) || {}; } catch (e) {}
      try { data = localStorage.getItem(KEY); ts = +localStorage.getItem(KEY + '_t') || 0; base = localStorage.getItem(KEY + '_r'); } catch (e) {}
      try { chrome.runtime.sendMessage({ type: 'state', state: String(json), data, ts, base: base == null ? null : +base, /* before the first sync is settled (it may ask which copy to keep) nothing goes up */ token: ac.local || !ac.last ? '' : (ac.token || ''), srv: ac.srv || '' }); } catch (e) {}
    }, 300);
  }

  window.TajmiExt = {
    popup: POPUP,
    signIn,
    update,
    // daily or weekly saving reminder: the background worker keeps the plan and shows it (sw.js)
    setReminder: json => { try { chrome.runtime.sendMessage({ type: 'reminder', plan: String(json) }); } catch (e) {} },
    theme: () => {},
    // logo style from Settings → المظهر: the toolbar icon follows it (sw.js sets it again when Chrome starts)
    setIcon: (style) => {
      const k = ['dark', 'light'].includes(style) ? style : 'gold';
      const path = {}; for (const s of [16, 32, 48, 128]) path[s] = `icons/icon${s}-${k}.png`;
      try { chrome.action.setIcon({ path }); chrome.storage.local.set({ icon: k }); } catch (e) {}
    },
    version: () => chrome.runtime.getManifest().version,
    openTab: () => { tab(''); if (POPUP) window.close(); }
  };

  addEventListener('load', () => {
    if (POPUP) {
      const b = document.createElement('button');
      b.id = 'extOpen'; b.title = 'افتح في صفحة كاملة'; b.setAttribute('aria-label', b.title);
      b.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 4h6v6M20 4l-8 8M10 5H6a2 2 0 0 0-2 2v11a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2v-4"/></svg>';
      b.className = 'ib';
      b.onclick = () => window.TajmiExt.openTab();
      // sits in the page's top bar next to the other round buttons; the app redraws the bar, so put it back each time
      const place = () => {
        const top = document.querySelector('#app .top');
        if (!top || top.contains(b)) return;
        let row = top.querySelector(':scope > .row');
        if (!row) {
          row = document.createElement('div'); row.className = 'row';
          [].slice.call(top.children, 1).forEach(n => row.appendChild(n));
          top.appendChild(row);
        }
        row.appendChild(b);
      };
      place();
      new MutationObserver(place).observe(document.body, { childList: true, subtree: true });
    }
    if (Q.get('signin') === '1') {
      history.replaceState(null, '', 'app.html');
      setTimeout(() => { signIn(WEB_CID); }, 400);
    }
  });
})();
