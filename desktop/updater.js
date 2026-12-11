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

async function check(cur) {
  try {
    const txt = await get(BASE + 'tajmi3-windows.json', (r, ok, bad) => { let s = ''; r.on('data', d => { s += d; if (s.length > 10000) r.destroy(); }); r.on('end', () => ok(s)); r.on('error', bad); });
    const v = String(JSON.parse(txt).version || '');
    return { ok: true, has: !!v && newer(v, cur), code: v, cur };
  } catch (e) { return { ok: false, cur }; }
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

module.exports = { check, install };
