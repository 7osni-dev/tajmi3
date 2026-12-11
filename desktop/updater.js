// In-app update for Windows: the build publishes tajmi3-windows.json ({"version":"3.0.<run>"}) next to
// tajmi3-setup.exe on the "latest" release. If it is newer than this app, the page offers the update;
// we download the installer and run it silently (it closes this app, installs over it and starts it again).
const https = require('https');
const fs = require('fs');
const path = require('path');
const os = require('os');
const { spawn } = require('child_process');

const BASE = 'https://github.com/7osni-dev/tajmi3/releases/latest/download/';

function get(url, onRes, hops = 0) {
  return new Promise((resolve, reject) => {
    const req = https.get(url, { headers: { 'User-Agent': 'tajmi3-app' }, timeout: 30000 }, r => {
      if (r.statusCode >= 300 && r.statusCode < 400 && r.headers.location) {
        r.resume();
        const next = new URL(r.headers.location, url).toString();
        if (hops > 6 || !next.startsWith('https:')) return reject(new Error('bad redirect'));
        return get(next, onRes, hops + 1).then(resolve, reject);
      }
      if (r.statusCode !== 200) { r.resume(); return reject(new Error('http ' + r.statusCode)); }
      onRes(r, resolve, reject);
    });
    req.on('timeout', () => req.destroy(new Error('timeout')));
    req.on('error', reject);
  });
}

const newer = (a, b) => { const x = String(a).split('.').map(Number), y = String(b).split('.').map(Number);
  for (let i = 0; i < Math.max(x.length, y.length); i++) { const d = (x[i] || 0) - (y[i] || 0); if (d) return d > 0; } return false; };

const text = (url, max) => get(url, (r, ok, bad) => { const c = []; let n = 0; r.on('data', d => { n += d.length; if (n > max) r.destroy(new Error('too big')); else c.push(d); }); r.on('end', () => ok(Buffer.concat(c))); r.on('error', bad); });

async function check(cur) {
  try {
    const v = String(JSON.parse(await text(BASE + 'tajmi3-windows.json', 10000)).version || '');
    const res = { ok: true, has: !!v && newer(v, cur), code: v, cur };
    try { res.web = JSON.parse(await text(BASE + 'tajmi3-web.json', 10000)); } catch (e) {}
    return res;
  } catch (e) { return { ok: false, cur }; }
}

// Quick update: only the app page (index.html) is replaced, kept in <userData>/web. No installer.
const NATIVE_API = 1;   // raise together with NEED_API in index.html when the page needs new desktop functions
async function webDownload(dir) {
  try {
    const info = JSON.parse(await text(BASE + 'tajmi3-web.json', 10000));
    if (+info.api > NATIVE_API) return 0;
    const html = await text(BASE + 'tajmi3-web.html', 20 * 1024 * 1024);
    if (require('crypto').createHash('sha256').update(html).digest('hex') !== String(info.sha256).toLowerCase()) return 0;
    fs.mkdirSync(dir, { recursive: true });
    fs.writeFileSync(path.join(dir, 'index.html.tmp'), html);
    fs.renameSync(path.join(dir, 'index.html.tmp'), path.join(dir, 'index.html'));
    fs.writeFileSync(path.join(dir, 'web.json'), JSON.stringify(info));
    return +info.v || 0;
  } catch (e) { return 0; }
}

// Page to open: the downloaded one if it is newer than the one inside the app and fits this app
function startPage(dir, bundled) {
  try {
    const f = path.join(dir, 'index.html');
    if (!fs.existsSync(f)) return bundled;
    const info = JSON.parse(fs.readFileSync(path.join(dir, 'web.json'), 'utf8'));
    const m = fs.readFileSync(bundled, 'utf8').match(/const WEB_V=(\d+);/);
    if (+info.v > (m ? +m[1] : 0) && +info.api <= NATIVE_API) return f;
    fs.rmSync(dir, { recursive: true, force: true });   // a full update brought a newer page: drop the old download
  } catch (e) {}
  return bundled;
}

async function install(onProgress, quit) {
  const f = path.join(os.tmpdir(), 'tajmi3-update', 'tajmi3-setup.exe');
  fs.mkdirSync(path.dirname(f), { recursive: true });
  try { fs.unlinkSync(f); } catch (e) {}
  await get(BASE + 'tajmi3-setup.exe', (r, ok, bad) => {
    const total = +r.headers['content-length'] || 0; let done = 0, last = -1;
    const out = fs.createWriteStream(f);
    r.on('data', d => { done += d.length; if (total) { const p = Math.floor(done * 100 / total); if (p !== last) { last = p; onProgress(p); } } });
    r.on('error', bad); out.on('error', bad);
    out.on('finish', () => (total && done !== total ? bad(new Error('short download')) : ok()));
    r.pipe(out);
  });
  onProgress(100);
  // /S = silent; --force-run = start the app again when done
  spawn(f, ['/S', '--force-run'], { detached: true, stdio: 'ignore' }).unref();
  setTimeout(quit, 800);
}

module.exports = { check, install, webDownload, startPage, NATIVE_API };
