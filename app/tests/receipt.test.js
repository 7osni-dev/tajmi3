/* The receipt photo, tried in the real page with a made-up server: node app/tests/receipt.test.js [page.html]
   Needs playwright. Nothing leaves the computer. */
const fs = require('fs'), path = require('path'), assert = require('assert'), { chromium } = require('playwright');
const PAGE = fs.readFileSync(path.resolve(process.argv[2] || path.join(__dirname, '../src/main/assets/index.html')), 'utf8');
const day = n => { const d = new Date(Date.now() - n * 864e5); return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); };
const good = { receipt: true, total: 87.4, currency: 'ILS', store: 'Super', date: day(2), category: 'food', clear: true };
(async () => {
  const b = await chromium.launch(), c = await b.newContext({ viewport: { width: 400, height: 860 }, reducedMotion: 'reduce', serviceWorkers: 'block' });
  let reply = {}, status = 200, sent = [], hold = null; const errs = [];
  await c.route('**/*', async r => {
    const q = r.request(), u = new URL(q.url()), h = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*', 'access-control-allow-methods': '*' };
    if (u.hostname === 'localhost') return r.fulfill({ contentType: 'text/html', body: PAGE });
    if (!/tailac190/.test(u.hostname)) return r.abort();
    if (q.method() === 'OPTIONS') return r.fulfill({ headers: h });
    if (u.pathname === '/ai/photo') { sent.push(q.postDataJSON()); if (hold) await hold; return r.fulfill({ status, headers: h, json: { text: typeof reply === 'string' ? reply : JSON.stringify(reply) } }); }
    return r.fulfill({ headers: h, json: u.pathname === '/me' ? { sub: '1', peer: 'x' } : { ok: true, data: null, ts: 0, rev: 0, lv: 0 } });
  });
  await c.addInitScript(() => { if (localStorage.getItem('tajmi3_v1')) return;
    localStorage.setItem('tajmi3_news', '9999'); localStorage.setItem('tajmi3_v1', JSON.stringify({ app: 'tajmi3', cur: '₪', pages: [{ id: 1, p: { name: 'A', price: 1000 }, tx: [] }], pid: 1, gone: {} }));
    localStorage.setItem('tajmi3_acct', JSON.stringify({ token: 'T', user: { name: 'A', email: 'a@b.c', sub: '1' }, last: Date.now(), ps: 'x' })); });
  const p = await c.newPage(); p.on('pageerror', e => errs.push(e.message)); await p.goto('http://localhost/'); await p.waitForFunction(() => document.querySelector('#app').children.length);
  const act = a => p.evaluate(a => { const b = document.createElement('button'); b.dataset.a = a; document.body.appendChild(b); b.click(); b.remove(); }, a);
  const pic = await p.evaluate(() => { const c = document.createElement('canvas'); c.width = 900; c.height = 3000; const x = c.getContext('2d'); x.fillStyle = '#fff'; x.fillRect(0, 0, 900, 3000); return c.toDataURL('image/png').split(',')[1]; });
  const shot = async (r, s) => { reply = r; status = s || 200; await act('rcopen'); await p.setInputFiles('#sc [data-pick=rcf] >> nth=0', { name: 'r.png', mimeType: 'image/png', buffer: Buffer.from(pic, 'base64') }); await p.waitForFunction(() => document.querySelector('#rcs') && !document.querySelector('.rcw')); };
  const ex = () => p.evaluate(() => JSON.parse(localStorage.getItem('tajmi3_v1')).ex || []), text = () => p.textContent('#sc');
  const ok = n => console.log('ok  ' + n);

  await shot(good);
  assert(/^data:image\/jpeg;base64,/.test(sent[0].image)); assert.equal((await ex()).length, 0); ok('nothing saved before the person confirms');
  assert.equal(await p.inputValue('#rca'), '87.4'); assert.equal(await p.inputValue('#rcd'), day(2));
  await p.click('[data-a=rcok]'); await p.waitForTimeout(150); let L = await ex();
  assert.equal(L.length, 1); assert.deepEqual([L[0].a, L[0].c, L[0].n], [87.4, 'food', 'Super']); assert.equal(new Date(L[0].d).getDate(), +day(2).slice(8)); ok('saved with amount, kind, shop and day');
  assert(!JSON.stringify(await p.evaluate(() => ({ ...localStorage }))).includes('data:image/jpeg')); ok('the photo is not kept');
  await shot(good); assert(/مسجّلة من قبل/.test(await text())); ok('the same receipt twice is pointed out');
  await p.click('[data-v=out][data-a=rcc]'); await p.fill('#rca', '12.5'); await p.click('[data-a=rcok]'); await p.waitForTimeout(150); L = await ex(); assert(L.some(x => x.a === 12.5 && x.c === 'out')); ok('corrections are what is saved');
  await shot({ ...good, currency: 'USD' }); assert.equal(await p.inputValue('#rca'), ''); assert(/بعملة أخرى/.test(await text())); await p.click('[data-a=rcok]'); assert.equal((await ex()).length, 2); ok('another currency is never saved as shekels');
  await shot({ ...good, total: '12,50' }); assert.equal(await p.inputValue('#rca'), '12.5'); await shot({ ...good, total: '1,250.90' }); assert.equal(await p.inputValue('#rca'), '1250.9'); ok('commas');
  await shot({ ...good, date: '2031-02-03', category: '<img>', store: '<img src=x onerror=alert(1)>', clear: false }); assert.equal(await p.inputValue('#rcd'), day(0)); assert.equal(await p.locator('#sc img').count(), 1); assert(/غير واضحة/.test(await text())); ok('strange answers are harmless');
  await p.evaluate(() => { const b = document.createElement('button'); b.dataset.a = 'tab'; b.dataset.v = 'exp'; document.body.appendChild(b); b.click(); b.remove(); });
  await shot({ ...good, total: 41, date: day(40) }); await p.click('[data-a=rcok]'); await p.waitForTimeout(150); assert(/41 ₪/.test(await p.textContent('#app .tx.new'))); ok('an older receipt is shown in its own month');
  await shot({ receipt: false }); assert(/لا تبدو/.test(await text())); await shot('hello'); assert(/لم تُقرأ/.test(await text())); ok('not a receipt, or no sense');
  await shot(good, 404); assert(/غير متاحة الآن/.test(await text())); ok('an older server');
  let go; hold = new Promise(r => go = r); reply = good; status = 200; await act('rcopen'); await p.setInputFiles('#sc [data-pick=rcf] >> nth=0', { name: 'r.png', mimeType: 'image/png', buffer: Buffer.from(pic, 'base64') }); await p.waitForSelector('.rcw img'); await act('close'); await act('exadd'); go(); hold = null; await p.waitForTimeout(400); assert(await p.locator('#sc .kp').count()); ok('closing while it reads opens nothing later');
  assert.deepEqual(errs, []); await b.close();
})().catch(e => { console.error(e); process.exit(1); });
