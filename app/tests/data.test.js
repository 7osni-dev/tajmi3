/* The saved amounts, tried in the real page with a made-up server and two devices.
     node app/tests/data.test.js [page.html] [page of the second device]
   The second page can be an older version of the app, to see that both still understand each other.
   Needs playwright. Nothing leaves the computer. ONLY=3 runs one test. */
const fs = require('fs'), path = require('path'), { chromium } = require('playwright');
const NEW = path.resolve(process.argv[2] || path.join(__dirname, '../src/main/assets/index.html')), OTHER = path.resolve(process.argv[3] || NEW);
const KEY = 'tajmi3_v1', DAY = 864e5, now = Date.now();
const page1 = (o) => Object.assign({ id: 1, p: { name: 'كاميرا', price: 1000 }, tx: [], acc: 'amber', accHex: '#f5a300', theme: 'dark', bg: { t: 'none', v: '', dim: .6 } }, o);
const state = (o) => Object.assign({ app: 'tajmi3', theme: 'dark', cur: '₪', quick: [200, 100, 50, 10], pages: [page1()], pid: 1, gone: {} }, o);
const ACC = { token: 'T', user: { name: 'A', email: 'a@b.c', sub: '123' }, last: now - DAY, ps: 'SECRET' };
const sleep = ms => new Promise(r => setTimeout(r, ms));

let browser;
function server(d, ts) {   // the same rules as server/app.py save_blob
  const s = { data: d ? JSON.stringify(d) : null, ts: d ? ts : 0, rev: d ? 1 : 0, up: true, ps: 'SECRET', ntfy: [], puts: 0 };
  s.get = () => JSON.parse(s.data);
  s.route = async r => {
    const q = r.request(), u = new URL(q.url()), J = (j, status) => r.fulfill({ status: status || 200, headers: { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*' }, contentType: 'application/json', body: JSON.stringify(j) });
    if (u.hostname === 'ntfy.sh') { s.ntfy.push(q.method() + ' ' + u.pathname); return r.fulfill({ status: 200, body: '{}', headers: { 'access-control-allow-origin': '*' } }); }
    if (u.hostname === 'localhost') return r.continue();
    if (!/tailac190/.test(u.hostname) || !s.up) return r.abort();
    if (q.method() === 'OPTIONS') return J({});
    if (u.pathname === '/health') return J({ ok: true });
    if (u.pathname === '/me') return J({ sub: '123', peer: s.ps });
    if (u.pathname === '/auth/google') return J({ token: 'T', user: { name: 'A', email: 'a@b.c' }, peer: s.ps });
    if (u.pathname === '/sync' && q.method() === 'GET') return J({ data: s.data, ts: s.ts, rev: s.rev, lv: 0 });
    if (u.pathname === '/sync') {
      const b = q.postDataJSON();
      if (b.base == null ? s.data && s.ts >= b.ts : b.base !== s.rev) return J({ conflict: true, ts: s.ts, rev: s.rev }, 409);
      s.ts = Math.max(b.ts, s.data ? s.ts + 1 : 0); s.data = b.data; s.rev++; s.puts++; return J({ ok: true, ts: s.ts, rev: s.rev });
    }
    return J({}, 404);
  };
  return s;
}
/* a device: o.local = saved data, o.ts, o.acc = the account, o.init = script before the page */
async function device(s, o) {
  o = o || {};
  const c = await browser.newContext({ viewport: { width: 420, height: 860 }, reducedMotion: 'reduce', serviceWorkers: 'block' });
  const file = o.file || NEW;
  await c.route('**/*', async r => new URL(r.request().url()).hostname === 'localhost' ? r.fulfill({ contentType: 'text/html', body: fs.readFileSync(file, 'utf8') }) : s.route(r));
  const p = await c.newPage(); p.errs = [];
  p.on('pageerror', e => p.errs.push(e.message));
  await c.addInitScript(([K, l, ts, acc]) => {
    if (localStorage.getItem('seeded')) return; localStorage.setItem('seeded', '1'); localStorage.setItem('tajmi3_news', '9999');
    if (l) { localStorage.setItem(K, l); localStorage.setItem(K + '_t', ts); localStorage.setItem(K + '_m', ts); }
    if (acc) localStorage.setItem('tajmi3_acct', acc);
  }, [KEY, o.local ? JSON.stringify(o.local) : '', String(o.ts || now - DAY), o.acc ? JSON.stringify(o.acc) : '']);
  if (o.init) await c.addInitScript(o.init);
  await p.goto('http://localhost/');
  if (!o.raw) await p.waitForFunction(() => document.querySelector('#app').children.length > 0);
  await sleep(o.wait || 300);
  p.do = (a, v) => p.evaluate(([a, v]) => { const b = document.createElement('button'); b.dataset.a = a; Object.assign(b.dataset, v || {}); b.style.display = 'none'; document.body.appendChild(b); b.click(); b.remove(); }, [a, v && typeof v === 'object' ? v : v == null ? {} : { v: String(v) }]);
  p.data = () => p.evaluate(K => JSON.parse(localStorage.getItem(K)), KEY);
  p.sync = async () => { await p.evaluate(() => dispatchEvent(new Event('online'))); await sleep(500); };
  p.toast = () => p.evaluate(() => document.querySelector('#toast').textContent);
  p.amount = async v => { await p.do('kpad'); if (v < 0) await p.do('km', -1); await p.do('kk', '=' + Math.abs(v)); await p.do('kgo'); await sleep(60); };
  p.price = async v => { await p.do('editp'); await p.fill('#pp', String(v)); await p.do('savep'); await sleep(60); };
  p.yes = async () => { await sleep(60); await p.do('askr', 0); await sleep(400); };
  return p;
}
const sum = g => g.tx.reduce((a, t) => a + t.a, 0);
const eq = (a, b, m) => { if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error(m + ': got ' + JSON.stringify(a) + ', wanted ' + JSON.stringify(b)); };
const ok = (v, m) => { if (!v) throw new Error(m); };

const T = [];
const test = (n, f) => T.push([n, f]);

test('1 a price changed on one device survives an amount saved on another that was open before', async () => {
  const d = state(), s = server(d, now - DAY), A = await device(s, { local: d, acc: ACC }), B = await device(s, { local: d, acc: ACC, file: OTHER });
  await sleep(1300);
  await A.price(800); await A.sync(); eq(s.get().pages[0].p.price, 800, 'server after the edit');
  await B.amount(50); await B.sync(); await A.sync(); if (OTHER !== NEW) await sleep(2800); /* an older app needs the upload that follows */ await B.sync(); await A.sync();
  eq([(await A.data()).pages[0].p.price, sum((await A.data()).pages[0])], [800, 50], 'first device');
  eq([(await B.data()).pages[0].p.price, sum((await B.data()).pages[0])], [800, 50], 'second device');
});
test('1b an edited amount, the page colour, the date and the currency survive too; a later edit wins', async () => {
  const d = state({ pages: [page1({ tx: [{ id: 5, a: 100, d: now - DAY }] })] }), s = server(d, now - DAY), A = await device(s, { local: d, acc: ACC }), B = await device(s, { local: d, acc: ACC });
  await sleep(1300);
  await A.do('etx', 5); await A.evaluate(() => { const e = document.querySelector('#tamt,#sc input[type=number]'); e.value = '70'; }); await A.do('savet');
  await A.do('acc', 'green'); await A.do('setT', '2030-01-01'); await A.do('tt'); await A.sync();
  await B.amount(50); await B.sync(); await A.sync(); await B.sync();
  for (const D of [A, B]) { const g = (await D.data()).pages[0]; eq([sum(g), g.target, g.theme], [120, '2030-01-01', 'light'], 'merged'); }
  await B.price(600); await B.sync(); await A.sync(); await A.price(650); await A.sync(); await B.sync();
  eq((await B.data()).pages[0].p.price, 650, 'the later edit');
});
test('1c restoring an old backup wins over newer edits on other devices', async () => {
  const d = state(), s = server(d, now - DAY), A = await device(s, { local: d, acc: ACC }), B = await device(s, { local: d, acc: ACC });
  await sleep(1300);
  await A.price(800); await A.sync(); await B.sync(); eq((await B.data()).pages[0].p.price, 800, 'B has the edit');
  await A.do('tab', 'set'); await A.do('ss', 'bk'); await A.do('imp');
  await A.setInputFiles('input[data-pick=bkf]', { name: 'b.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(d)) });
  await sleep(200); await A.yes(); await A.sync(); await B.sync(); await A.sync();
  eq([(await A.data()).pages[0].p.price, (await B.data()).pages[0].p.price], [1000, 1000], 'both');
});
test('1d a copy that arrives while a goal is open for editing never lands in another goal', async () => {
  const d = state({ pages: [page1(), page1({ id: 2, p: { name: 'رحلة', price: 500 } })] }), s = server(d, now - DAY), A = await device(s, { local: d, acc: ACC }), B = await device(s, { local: d, acc: ACC });
  await sleep(1300);
  await B.do('page', 2); await B.amount(20); await B.sync();
  await A.do('editp'); await A.fill('#pn', 'كاميرا جديدة'); await A.sync(); await A.do('savep'); await sleep(100);
  eq((await A.data()).pages.map(g => g.p.name), ['كاميرا جديدة', 'رحلة'], 'names');
});
test('2 a record that was already spent cannot be deleted or lowered', async () => {
  const d = state({ pages: [page1({ tx: [{ id: 6, a: -100, d: now - 1e6 }, { id: 5, a: 100, d: now - DAY }] })] }), A = await device(server(), { local: d });
  await A.do('etx', 5); await A.do('delt'); await sleep(60); ok((await A.data()).pages[0].tx.length === 2, 'it was deleted');
  ok(/سحب/.test(await A.toast()), 'no explanation');
  await A.do('close'); await A.amount(50); eq(sum((await A.data()).pages[0]), 50, 'balance');
  await A.do('etx', 6); await A.do('delt'); await sleep(60); eq(sum((await A.data()).pages[0]), 150, 'a withdrawal can be deleted');
});
test('2b an old balance below zero is shown and can be fixed', async () => {
  const d = state({ pages: [page1({ tx: [{ id: 6, a: -100, d: now - 1e6 }] })] }), A = await device(server(), { local: d });
  await A.do('tab', 'hist'); await sleep(60); ok(await A.$('[data-a=fixneg]'), 'no notice');
  await A.do('fixneg'); await sleep(60); await A.amount(50); eq(sum((await A.data()).pages[0]), 50, 'balance');
});
test('3 a date picked for an amount that was never saved does not stick', async () => {
  const A = await device(server(), { local: state() });
  await A.do('kpad'); await A.evaluate(() => { const e = document.querySelector('#adate'); e.value = '2026-01-05T10:00'; e.dispatchEvent(new Event('input', { bubbles: true })); });
  await A.do('close'); await A.do('qadd', 50); await sleep(60);
  ok(Math.abs((await A.data()).pages[0].tx[0].d - Date.now()) < 6e4, 'saved with the old date');
});
test('4 deleting the last goal reaches the server and the other device', async () => {
  const d = state(), s = server(d, now - DAY), A = await device(s, { local: d, acc: ACC }), B = await device(s, { local: d, acc: ACC, file: OTHER });
  await sleep(1300);
  await A.do('delpage'); await A.yes(); await sleep(300); await A.sync();
  eq(s.get().pages.length, 0, 'server'); await B.sync(); await A.sync();
  eq([(await A.data()).pages.length, (await B.data()).pages.length], [0, 0], 'devices');
});
test('4b a device that opens empty gets everything back and deletes nothing', async () => {
  const d = state({ pages: [page1({ tx: [{ id: 5, a: 100, d: now - DAY }] })] }), s = server(d, now - DAY);
  const A = await device(s, { local: state({ pages: [], cur: '$', cd: 1 }), ts: now, acc: Object.assign({}, ACC, { last: 0 }) });
  await sleep(1800); const g = await A.data(); eq([g.pages.length, sum(g.pages[0]), g.cur], [1, 100, '₪'], 'new phone');
  const B = await device(s, { local: state({ pages: [] }), ts: now, acc: ACC }); await sleep(1800);
  eq([(await B.data()).pages.length, s.get().pages.length], [1, 1], 'empty copy of a known account');
});
const slowDb = ms => `(()=>{const g=IDBObjectStore.prototype.get;IDBObjectStore.prototype.get=function(k){const r=g.call(this,k);if(k!=='state')return r;
  const f={};Object.defineProperty(f,'result',{get:()=>r.result});r.onsuccess=()=>setTimeout(()=>f.onsuccess&&f.onsuccess(),${ms});return f}})()`;
test('5 data that is only in the big store is waited for, however slow it is', async () => {
  const d = state({ pages: [page1({ tx: [{ id: 5, a: 100, d: now }] })] });
  const A = await device(server(), { local: d, init: `if(sessionStorage.slow)${slowDb(3000)}` });
  await A.amount(1); await sleep(200);
  await A.evaluate(K => { localStorage.removeItem(K); localStorage.removeItem(K + '_t'); sessionStorage.slow = 1; }, KEY);
  await A.reload(); await sleep(2300); ok(!(await A.evaluate(() => /أهلاً بك/.test(document.querySelector('#app').textContent))), 'started empty');
  await sleep(1500); await A.amount(7); eq(sum((await A.data()).pages[0]), 108, 'balance');
});
const phone = `window.TajmiAndroid=new Proxy({signOut(){},pending:()=>'[]'},{get:(t,k)=>k in t?t[k]:k==='fromStore'||k==='peerStart'||k==='updateCheck'||k==='pinWidget'||k==='then'?undefined:()=>''})`;
const tok = 'x.' + Buffer.from(JSON.stringify({ sub: '123', email: 'a@b.c', name: 'A', exp: now / 1000 + 3600 })).toString('base64url') + '.x';
test('6 nothing is sent through ntfy.sh before the secret arrives from the server', async () => {
  const s = server(); s.up = false; const A = await device(s, { local: state(), init: phone });
  await A.evaluate(t => window.onGoogleToken(t), tok); await sleep(500); await A.amount(5); await sleep(5000);
  eq(s.ntfy, [], 'sent');
  s.up = true; await A.sync(); await sleep(600); s.up = false; await A.sync(); await sleep(5000);
  ok(s.ntfy.some(x => /^POST/.test(x)), 'with the secret the backup way must still work');
});
test('7 closing a new goal without saving leaves nothing behind', async () => {
  const A = await device(server(), { local: state() });
  await A.do('newp', 'item'); await sleep(100); ok((await A.data()).pages.length === 1, 'saved before «حفظ»');
  await A.do('close'); await sleep(600); await A.amount(5); const g = await A.data(); eq([g.pages.length, sum(g.pages[0])], [1, 5], 'pages');
  await A.do('newp', 'car'); await sleep(100); await A.fill('#pn', 'سيارتي'); await A.do('savep'); await sleep(600);
  eq((await A.data()).pages.map(g => g.p.name), ['كاميرا', 'سيارتي'], 'saved');
});
test('7b «حذف» inside the window of a new goal never touches the goal before it', async () => {
  const A = await device(server(), { local: state() });
  await A.do('newp', 'item'); await sleep(50); await A.do('delpage'); await sleep(900); await A.amount(5);
  eq((await A.data()).pages.map(g => [g.p.name, sum(g)]), [['كاميرا', 5]], 'pages');
});
test('8 Esc closes the window', async () => {
  const A = await device(server(), { local: state() });
  await A.do('kpad'); await A.keyboard.press('Escape'); await sleep(100); ok(!(await A.$('#sheet.on')), 'still open');
});
test('9 the average leaves out the month that is not over', async () => {
  const D = new Date(), m = i => new Date(D.getFullYear(), D.getMonth() - i, 1, 0, 0, 1).getTime();
  const A = await device(server(), { local: state({ pages: [page1({ tx: [{ id: 3, a: 10, d: m(0) }, { id: 2, a: 300, d: m(1) }, { id: 1, a: 100, d: m(2) }] })] }) });
  await A.do('tab', 'hist'); await A.do('vt', { k: 'h', v: 'stat' }); await A.do('sk', 'm'); await sleep(60);
  eq(await A.textContent('#stc .g3 .stat:first-child b'), '200', 'average');
});
test('10 a see-through picture gets a white background', async () => {
  const A = await device(server(), { local: state() });
  const png = await A.evaluate(() => { const c = document.createElement('canvas'); c.width = c.height = 64; c.getContext('2d').fillRect(0, 0, 4, 4); return c.toDataURL('image/png').split(',')[1]; });
  await A.do('editp'); await A.do('avt'); await A.setInputFiles('input[data-pick=avf]', { name: 'a.png', mimeType: 'image/png', buffer: Buffer.from(png, 'base64') }); await sleep(600); await A.do('savep'); await sleep(100);
  const px = await A.evaluate(async u => { const i = new Image(); i.src = u; await i.decode(); const c = document.createElement('canvas'); c.width = c.height = 64; const x = c.getContext('2d'); x.drawImage(i, 0, 0); return x.getImageData(50, 50, 1, 1).data[0]; }, (await A.data()).pages[0].p.avatar);
  ok(px > 240, 'background is ' + px);
});
test('11 the first screen offers signing in, and it brings the data back', async () => {
  const d = state({ pages: [page1({ tx: [{ id: 5, a: 100, d: now }] })] }), s = server(d, now - DAY), A = await device(s, { init: phone });
  ok(await A.$('#app [data-a=signin]'), 'no button'); await A.evaluate(t => window.onGoogleToken(t), tok); await sleep(900);
  eq(sum((await A.data()).pages[0]), 100, 'restored');
});

(async () => {
  browser = await chromium.launch(); let bad = 0;
  for (const [n, f] of T) {
    if (process.env.ONLY && !process.env.ONLY.split(',').includes(n.split(' ')[0])) continue;
    try { await f(); console.log('ok   ' + n); } catch (e) { bad++; console.log('FAIL ' + n + '\n       ' + String(e.message).split('\n')[0]); }
    for (const c of browser.contexts()) { for (const p of c.pages()) if (p.errs && p.errs.length) { bad++; console.log('       page error: ' + p.errs[0]); } await c.close(); }
  }
  await browser.close(); process.exit(bad ? 1 : 0);
})();
