// فحص سريع: بيحمّل الإضافة بكروميوم، بيفتح النافذة الصغيرة، وبيتأكد إنو النسبة طلعت على الأيقونة
//   node chrome-ext/smoke.js <built-extension-dir>
const path = require('path'), os = require('os'), fs = require('fs');
const { chromium } = require('playwright');
(async () => {
  const dir = path.resolve(process.argv[2]);
  const prof = fs.mkdtempSync(path.join(os.tmpdir(), 'tajmi3-'));
  const ctx = await chromium.launchPersistentContext(prof, {
    headless: true, channel: 'chromium', viewport: { width: 400, height: 600 },
    args: [`--disable-extensions-except=${dir}`, `--load-extension=${dir}`]
  });
  const sw = ctx.serviceWorkers()[0] || await ctx.waitForEvent('serviceworker', { timeout: 30000 });
  const id = sw.url().split('/')[2];
  console.log('extension id', id);
  const p = await ctx.newPage(), errs = [];
  p.on('pageerror', e => errs.push(e.message));
  p.on('console', m => { if (m.type() === 'error' && !/fonts\.g/.test(m.text())) errs.push(m.text()); });
  await p.goto(`chrome-extension://${id}/app.html?popup=1`);
  await p.evaluate(() => {
    localStorage.setItem('tajmi3_v1', JSON.stringify({ cur: '₪', pages: [{ id: 1, p: { name: 'Test', price: 1000 }, tx: [{ id: 1, a: 450 }] }], pid: 1 }));
    localStorage.setItem('tajmi3_v1_t', String(Date.now()));
  });
  await p.reload();
  await p.waitForTimeout(1500);
  const badge = await sw.evaluate(() => chrome.action.getBadgeText({}));
  console.log('badge', badge);
  // switch the reminder on in Settings: the background worker must get the plan and set its alarm
  await p.evaluate(() => { const c = s => document.querySelector(s).click(); c('#nav [data-v="set"]'); });
  await p.waitForTimeout(700);
  await p.evaluate(() => document.querySelector('[data-a="ss"][data-v="rem"]').click());
  await p.waitForTimeout(300);
  await p.evaluate(() => { document.querySelector('[data-a="remon"]').click(); document.querySelector('[data-a="remtest"]').click(); });
  await p.waitForTimeout(700);
  const rem = await sw.evaluate(async () => ({ alarm: !!(await chrome.alarms.get('reminder')), shown: Object.keys(await chrome.notifications.getAll()).length }));
  console.log('reminder', JSON.stringify(rem));
  if (errs.length) console.log('errors:\n' + errs.join('\n'));
  await ctx.close();
  const ok = badge === '45%' && rem.alarm && rem.shown === 1 && !errs.length;
  console.log(ok ? 'OK' : 'FAILED');
  process.exit(ok ? 0 : 1);
})().catch(e => { console.error(e); process.exit(1); });
