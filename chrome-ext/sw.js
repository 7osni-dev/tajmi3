// tajmi3: عامل الخلفية بكروم
// - النسبة على أيقونة الإضافة (badge)
// - رفع التعديلات للسيرفر حتى لو انسكّرت النافذة الصغيرة بسرعة
// - كل ربع ساعة يجيب آخر نسخة من السيرفر ليحدّث النسبة (لو زدت مبلغ من الموبايل)
'use strict';
importScripts('reminder.js');

function pct(saved, target) { return target > 0 ? Math.min(100, Math.floor(saved / target * 100 + 1e-9)) : 0; }

async function badge(st) {
  try {
    if (!st || st.empty) { await chrome.action.setBadgeText({ text: '' }); await chrome.action.setTitle({ title: 'tajmi3' }); return; }
    const p = pct(+st.saved || 0, +st.target || 0);
    await chrome.action.setBadgeText({ text: st.target > 0 ? p + '%' : '' });
    await chrome.action.setBadgeBackgroundColor({ color: /^#[0-9a-f]{6}$/i.test(st.acc || '') ? st.acc : '#f5a300' });
    if (chrome.action.setBadgeTextColor) await chrome.action.setBadgeTextColor({ color: '#14161a' });
    const n = x => Number(x).toLocaleString('en-US', { maximumFractionDigits: 2 });
    const rem = Math.max(0, (+st.target || 0) - (+st.saved || 0));
    await chrome.action.setTitle({ title: `tajmi3 · ${st.name || ''}\n${n(st.saved)} من ${n(st.target)} ${st.cur || ''} (${p}%)\nالمتبقي ${n(rem)} ${st.cur || ''}` });
  } catch (e) {}
}

// summary from the raw saved data (same shape the app saves)
function summaryFrom(data) {
  try {
    const r = JSON.parse(data), pages = Array.isArray(r.pages) ? r.pages : [];
    if (!pages.length) return { empty: true };
    const g = pages.find(x => +x.id === +r.pid) || pages[0];
    const saved = Math.max(0, (g.tx || []).reduce((s, t) => s + (+t.a || 0), 0));
    const now = Date.now(), last = Math.max(0, ...pages.flatMap(x => (x.tx || []).filter(t => +t.a > 0).map(t => +t.d || +t.id || 0).filter(d => d <= now)));
    return { last, name: (g.p && g.p.name) || '', saved, target: +(g.p && g.p.price) || 0, cur: r.cur || '₪', acc: g.accHex || '#f5a300' };
  } catch (e) { return null; }
}

const base = srv => String(srv || '').trim().replace(/\/+$/, '');

async function upload(m) {
  if (!m.token || !m.srv || !m.data || !m.ts) return;
  const { sentTs, sentRev } = await chrome.storage.local.get(['sentTs', 'sentRev']);
  if (sentTs === m.ts) return;
  try {
    const r = await fetch(base(m.srv) + '/sync', {
      method: 'PUT',
      headers: { 'Authorization': 'Bearer ' + m.token, 'Content-Type': 'application/json' },
      // base = the server revision this copy started from (or our own last upload), so the server can refuse to
      // write over something another device saved in between; the app then merges both
      body: JSON.stringify({ data: m.data, ts: m.ts, ...(m.base == null ? {} : { base: Math.max(m.base, sentRev || 0) }) })
    });
    // 409 = the server has a newer copy (e.g. from the phone): the app takes it next time it opens
    if (r.ok) { const j = await r.json().catch(() => ({})); await chrome.storage.local.set({ sentTs: m.ts, sentRev: j.rev || 0 }); }
    else if (r.status === 409) await chrome.storage.local.set({ sentTs: m.ts });
  } catch (e) { /* offline: the app retries when it opens */ }
}

// daily or weekly saving reminder
const remShow = p => chrome.notifications.create('reminder', { type: 'basic', iconUrl: 'icons/icon128.png', title: p.title, message: p.body });
async function remAlarm() {
  const { rem } = await chrome.storage.local.get('rem');
  if (rem && rem.on) await chrome.alarms.create('reminder', { when: Reminder.nextDue(rem, Date.now()) });
  else await chrome.alarms.clear('reminder');
}
async function remSet(json) {
  const p = Reminder.clean(json); if (!p) return;
  if (p.test) { await remShow(p); return; }
  const { rem } = await chrome.storage.local.get('rem');
  await chrome.storage.local.set(Reminder.sameTime(rem, p) ? { rem: p } : { rem: p, remDone: Date.now() });
  await remAlarm();
}
async function remTick() {
  await poll();   // an amount added on the phone counts too
  const { rem, remDone, st } = await chrome.storage.local.get(['rem', 'remDone', 'st']);
  if (!rem || !rem.on) return;
  const r = Reminder.check({ ...rem, last: Math.max(rem.last || 0, (st && st.last) || 0) }, remDone, Date.now());
  await chrome.storage.local.set({ remDone: r.done });
  if (r.show) await remShow(rem);
  await remAlarm();
}
chrome.notifications.onClicked.addListener(id => {
  if (id !== 'reminder') return;
  chrome.notifications.clear(id);
  chrome.tabs.create({ url: chrome.runtime.getURL('app.html') });
});

chrome.runtime.onMessage.addListener((m, sender, reply) => {
  if (!m || sender.id !== chrome.runtime.id) return;
  if (m.type === 'reminder') { remSet(m.plan); return; }
  if (m.type !== 'state') return;
  let st = null; try { st = JSON.parse(m.state); } catch (e) {}
  (async () => {
    if (st) { await chrome.storage.local.set({ st }); await badge(st); }
    await chrome.storage.local.set({ acct: { token: m.token || '', srv: m.srv || '' } });
    await upload(m);
  })();
});

async function poll() {
  const { acct } = await chrome.storage.local.get('acct');
  if (!acct || !acct.token || !acct.srv) return;
  try {
    const r = await fetch(base(acct.srv) + '/sync', { headers: { 'Authorization': 'Bearer ' + acct.token } });
    if (!r.ok) return;
    const j = await r.json();
    if (!j || !j.data) return;
    const st = summaryFrom(j.data);
    if (st) { await chrome.storage.local.set({ st }); await badge(st); }
  } catch (e) {}
}

function setup() {
  chrome.alarms.create('poll', { periodInMinutes: 15, delayInMinutes: 1 });
  chrome.contextMenus.removeAll(() => {
    chrome.contextMenus.create({ id: 'open', title: 'افتح tajmi3 في صفحة كاملة', contexts: ['action'] });
  });
}
chrome.runtime.onInstalled.addListener(() => { setup(); remAlarm(); });   // replacing the extension clears its alarms
chrome.runtime.onStartup.addListener(async () => {
  setup();
  const { st, icon } = await chrome.storage.local.get(['st', 'icon']);
  badge(st);
  if (icon && icon !== 'gold') { const path = {}; for (const s of [16, 32, 48, 128]) path[s] = `icons/icon${s}-${icon}.png`; chrome.action.setIcon({ path }).catch(() => {}); }
  await remTick();   // Chrome was closed at the reminder time: show it now if it is still the same day
  poll();
});
chrome.alarms.onAlarm.addListener(a => { if (a.name === 'poll') poll(); else if (a.name === 'reminder') remTick(); });
chrome.contextMenus.onClicked.addListener(i => {
  if (i.menuItemId === 'open') chrome.tabs.create({ url: chrome.runtime.getURL('app.html') });
});
