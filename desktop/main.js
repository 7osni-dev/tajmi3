// tajmi3 لويندوز: نفس واجهة تطبيق الأندرويد (app/index.html) + ويدجت على سطح المكتب
const { app, BrowserWindow, ipcMain, Tray, Menu, shell, screen, dialog, nativeTheme, Notification } = require('electron');
const path = require('path');
const fs = require('fs');
const http = require('http');
const crypto = require('crypto');
const os = require('os');

const arg = k => { const a = process.argv.find(x => x === '--' + k || x.startsWith('--' + k + '=')); return a ? (a.split('=')[1] || true) : null; };
const SMOKE = arg('smoke');            // CI: take screenshots and quit
const HIDDEN = !!arg('hidden');        // started with Windows: widget + tray only
if (SMOKE) app.setPath('userData', path.join(String(SMOKE), 'profile'));
app.commandLine.appendSwitch('lang', 'en-GB');   // dates as day/month/year like the rest of the app

const AUTH_PORT = 47615;               // http://127.0.0.1:47615/cb must be in the Google OAuth client
// widget styles: size of each window
const STYLES = {
  card: { w: 352, h: 168 },   // بطاقة: الحلقة + الاسم + المبالغ
  ring: { w: 216, h: 236 },   // دائرة كبيرة
  mini: { w: 250, h: 78 },    // صغير
  bar:  { w: 440, h: 112 }    // شريط عريض
};

let win = null, tray = null, quitting = false, authSrv = null;
let opts = { locked: true, autostart: true, widgets: [{ id: 1, style: 'card', page: 'cur', x: null, y: null }] };
let state = null;
let rem = null, remDone = 0;           // saving reminder (reminder.js) and the last time it was handled
const wins = new Map();   // widget id -> BrowserWindow

const file = n => path.join(app.getPath('userData'), n);
function readJSON(n, d) { try { return JSON.parse(fs.readFileSync(file(n), 'utf8')); } catch (e) { return d; } }
let saveT = null;
function persist() { clearTimeout(saveT); saveT = setTimeout(() => { try { fs.writeFileSync(file('desktop.json'), JSON.stringify({ opts, state, rem, remDone })); } catch (e) {} }, 400); }
function loadOpts(saved) {
  const o = saved || {};
  if (typeof o.locked === 'boolean') opts.locked = o.locked;
  if (typeof o.autostart === 'boolean') opts.autostart = o.autostart;
  if (Array.isArray(o.widgets)) opts.widgets = o.widgets.filter(w => w && STYLES[w.style]).slice(0, 8);
  else if (o.widget === false) opts.widgets = [];                                       // older version: widget switched off
  else if (o.wx != null) opts.widgets = [{ id: 1, style: 'card', page: 'cur', x: o.wx, y: o.wy }];
}

/* ---------- main window ---------- */
function createMain(show) {
  win = new BrowserWindow({
    width: 1220, height: 820, minWidth: 380, minHeight: 600, show: false, center: true,
    title: 'tajmi3', icon: path.join(__dirname, 'assets/icon.png'), autoHideMenuBar: true,
    backgroundColor: '#0f1115',
    // the app draws its whole title bar, window buttons included, so it follows the page colours.
    // frame:false, not titleBarStyle:'hidden': on Windows 'hidden' still paints its own dark button box
    frame: false,
    webPreferences: { preload: path.join(__dirname, 'preload.js'), spellcheck: false, backgroundThrottling: false }
  });
  win.setMenu(null);
  win.loadFile(require('./updater').startPage(path.join(app.getPath('userData'), 'web'), path.join(__dirname, 'app/index.html')));
  win.webContents.on('did-finish-load', () => win.webContents.insertCSS('::-webkit-scrollbar{width:8px;height:8px}::-webkit-scrollbar-thumb{background:rgba(128,128,128,.35);border-radius:8px}::-webkit-scrollbar-track{background:transparent}'));
  if (show) win.once('ready-to-show', () => win.show());
  win.webContents.setWindowOpenHandler(({ url }) => { if (/^https?:/i.test(url)) shell.openExternal(url); return { action: 'deny' }; });
  win.webContents.on('will-navigate', (e, url) => {
    // only the app's own page may open here (a reload); it has the preload bridge, so no other page or file gets in
    if (url.split(/[?#]/)[0] === win.webContents.getURL().split(/[?#]/)[0]) return;
    e.preventDefault(); if (/^https?:/i.test(url)) shell.openExternal(url);
  });
  // closing keeps the app in the tray so the widgets stay and data keeps syncing
  const maxed = () => { try { win.webContents.send('maxed', win.isMaximized()); } catch (x) {} };
  win.on('maximize', maxed); win.on('unmaximize', maxed);
  win.on('close', e => { if (!quitting && !SMOKE) { e.preventDefault(); win.hide(); } });
}
function openMain() {
  if (!win) createMain(true);
  if (win.isMinimized()) win.restore();
  win.show(); win.focus();
}

/* ---------- Win32: keep widgets on the wallpaper ----------
   Each widget sits directly above the desktop window (the one holding the icons):
   under every app window, never behind the wallpaper, and back on top of the
   desktop after "Show desktop" (Win+D) or a click on the desktop. */
let W32 = null;
function w32() {
  if (W32 !== null) return W32;
  W32 = false;
  if (process.platform !== 'win32') return W32;
  try {
    const koffi = require('koffi');
    const u = koffi.load('user32.dll');
    W32 = {
      FindWindowW: u.func('__stdcall', 'FindWindowW', 'intptr', ['str16', 'str16']),
      FindWindowExW: u.func('__stdcall', 'FindWindowExW', 'intptr', ['intptr', 'intptr', 'str16', 'str16']),
      GetWindow: u.func('__stdcall', 'GetWindow', 'intptr', ['intptr', 'uint32']),
      SetWindowPos: u.func('__stdcall', 'SetWindowPos', 'bool', ['intptr', 'intptr', 'int', 'int', 'int', 'int', 'uint32']),
      GetWindowLongPtrW: u.func('__stdcall', 'GetWindowLongPtrW', 'intptr', ['intptr', 'int']),
      SetWindowLongPtrW: u.func('__stdcall', 'SetWindowLongPtrW', 'intptr', ['intptr', 'int', 'intptr']),
      IsWindowVisible: u.func('__stdcall', 'IsWindowVisible', 'bool', ['intptr']),
      keybd_event: u.func('__stdcall', 'keybd_event', 'void', ['uint8', 'uint8', 'uint32', 'uintptr'])
    };
  } catch (e) { console.error('koffi', e); }
  return W32;
}
const big = v => BigInt(v || 0);
function hwndOf(bw) { const h = bw.getNativeWindowHandle(); return h.length >= 8 ? h.readBigInt64LE(0) : BigInt(h.readInt32LE(0)); }
function desktopHwnd() {
  const W = w32(); if (!W) return 0n;
  const pm = big(W.FindWindowW('Progman', null));
  if (pm && big(W.FindWindowExW(pm, 0, 'SHELLDLL_DefView', null))) return pm;
  let w = 0n;
  for (let i = 0; i < 64; i++) {
    w = big(W.FindWindowExW(0, w, 'WorkerW', null)); if (!w) break;
    if (big(W.FindWindowExW(w, 0, 'SHELLDLL_DefView', null))) return w;
  }
  return pm;
}
function toolWindow(bw) {
  // WS_EX_TOOLWINDOW: not in Alt+Tab and not hidden by "Show desktop"; drop WS_EX_APPWINDOW
  const W = w32(); if (!W) return;
  try { const h = hwndOf(bw); const ex = big(W.GetWindowLongPtrW(h, -20)); W.SetWindowLongPtrW(h, -20, (ex | 0x80n) & ~0x40000n); } catch (e) {}
}
function keepOnDesktop() {
  const W = w32(); if (!W || !wins.size) return;
  try {
    const d = desktopHwnd(); if (!d) return;
    const ours = new Set();
    for (const bw of wins.values()) if (!bw.isDestroyed()) ours.add(hwndOf(bw));
    // first window above the desktop that is not one of our widgets
    let above = big(W.GetWindow(d, 3)), n = 0, ok = 0;
    while (above && ours.has(above) && n++ < 20) { ok++; above = big(W.GetWindow(above, 3)); }
    for (const bw of wins.values()) {
      if (bw.isDestroyed()) continue;
      if (!bw.isVisible() || bw.isMinimized()) { bw.showInactive(); }
    }
    if (ok === ours.size) return;                       // already right above the desktop
    let after = above;
    if (after && (big(W.GetWindowLongPtrW(after, -20)) & 0x8n)) after = 0n;   // topmost window above: use HWND_TOP
    for (const h of ours) W.SetWindowPos(h, after, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0200);
  } catch (e) { console.error('keepOnDesktop', e); }
}
let keepTimer = null;
function startKeeper() { if (!keepTimer && process.platform === 'win32') keepTimer = setInterval(keepOnDesktop, 400); }

/* ---------- desktop widgets ---------- */
const SIZES = [0.75, 0.9, 1, 1.25, 1.5];
const LOOKS = ['page', 'glass', 'dark', 'light', 'clear'];
const scaleOf = w => SIZES.includes(+w.size) ? +w.size : 1;
const sizeOf = w => { const b = STYLES[w.style] || STYLES.card, k = scaleOf(w); return { w: Math.round(b.w * k), h: Math.round(b.h * k) }; };
const lookOf = w => LOOKS.includes(w.look) ? w.look : 'page';
const glassOK = () => process.platform === 'win32' && parseInt(require('os').release().split('.')[2] || '0', 10) >= 22621;
// first widget in the middle, the next ones around it so they don't cover each other
const SPOTS = [[0, 0], [0, -1], [0, 1], [-1, 0], [1, 0], [-1, -1], [1, -1], [-1, 1]];
function centerPos(w, k) {
  const wa = screen.getPrimaryDisplay().workArea, s = sizeOf(w), [dx, dy] = SPOTS[(k || 0) % SPOTS.length];
  const x = wa.x + (wa.width - s.w) / 2 + dx * 380, y = wa.y + (wa.height - s.h) / 2 + dy * 210;
  return { x: Math.round(Math.min(Math.max(x, wa.x), wa.x + wa.width - s.w)), y: Math.round(Math.min(Math.max(y, wa.y), wa.y + wa.height - s.h)) };
}
// a free spot for a widget: near the middle of the screen, not on top of another widget
const rectOf = w => { const s = sizeOf(w); return { x: w.x, y: w.y, w: s.w, h: s.h }; };
const hits = (a, b, g = 14) => a.x < b.x + b.w + g && b.x < a.x + a.w + g && a.y < b.y + b.h + g && b.y < a.y + a.h + g;
function overlaps(w, others) { const r = rectOf(w); return others.some(o => o !== w && o.x != null && o.y != null && hits(r, rectOf(o))); }
function freePos(w, others) {
  const wa = screen.getPrimaryDisplay().workArea, s = sizeOf(w);
  const clamp = p => ({ x: Math.round(Math.min(Math.max(p.x, wa.x), wa.x + wa.width - s.w)), y: Math.round(Math.min(Math.max(p.y, wa.y), wa.y + wa.height - s.h)) });
  const ok = p => !overlaps(Object.assign({}, w, p), others);
  for (let k = 0; k < SPOTS.length; k++) { const p = centerPos(w, k); if (ok(p)) return p; }
  // walk outwards from the middle in rings until something fits
  const cx = wa.x + (wa.width - s.w) / 2, cy = wa.y + (wa.height - s.h) / 2;
  for (let r = 1; r < 40; r++) for (let a = 0; a < 16; a++) {
    const t = a / 16 * Math.PI * 2, p = clamp({ x: cx + Math.cos(t) * r * 40, y: cy + Math.sin(t) * r * 28 });
    if (ok(p)) return p;
  }
  return centerPos(w, others.length);
}
function validPos(w) {
  const s = sizeOf(w);
  return w.x != null && w.y != null && screen.getAllDisplays().some(d => {
    const a = d.workArea; return w.x >= a.x - s.w / 2 && w.y >= a.y - 10 && w.x <= a.x + a.width - s.w / 2 && w.y <= a.y + a.height - s.h / 2;
  });
}
function widgetSend(id) {
  for (const [wid, bw] of wins) {
    if (id != null && wid !== id) continue;
    const cfg = opts.widgets.find(w => w.id === wid);
    if (cfg && !bw.isDestroyed()) bw.webContents.send('state', { s: state, cfg, locked: !!opts.locked });
  }
}
function createWidget(cfg, k) {
  if (!validPos(cfg)) Object.assign(cfg, freePos(cfg, opts.widgets.filter(o => o !== cfg && validPos(o))));
  const s = sizeOf(cfg);
  // glass: Windows 11 acrylic behind the widget (blurred wallpaper); other looks are drawn by the page
  const glass = lookOf(cfg) === 'glass' && glassOK();
  const bw = new BrowserWindow({
    width: s.w, height: s.h, x: cfg.x, y: cfg.y, frame: false, transparent: !glass, resizable: false,
    maximizable: false, minimizable: false, fullscreenable: false, skipTaskbar: true, hasShadow: glass,
    show: false, title: 'ويدجت tajmi3', backgroundColor: '#00000000',
    ...(glass ? { backgroundMaterial: 'acrylic', roundedCorners: true } : {}),
    webPreferences: { preload: path.join(__dirname, 'widget-preload.js'), spellcheck: false, backgroundThrottling: false, zoomFactor: scaleOf(cfg) }
  });
  bw._look = lookOf(cfg) + (glass ? '+' : '');
  wins.set(cfg.id, bw);
  bw.loadFile(path.join(__dirname, 'widget.html'), { query: { id: String(cfg.id), glass: glass ? '1' : '' } });
  bw.webContents.on('did-finish-load', () => bw.webContents.setZoomFactor(scaleOf(cfg)));
  bw.once('ready-to-show', () => { toolWindow(bw); bw.showInactive(); keepOnDesktop(); });
  bw.on('focus', () => setTimeout(keepOnDesktop, 20));
  bw.on('blur', keepOnDesktop);
  bw.on('minimize', () => { bw.restore(); bw.showInactive(); });
  let mt = null;
  const savePos = () => { if (bw.isDestroyed()) return; const [x, y] = bw.getPosition(); cfg.x = x; cfg.y = y; persist(); };
  bw.on('moved', () => { savePos(); keepOnDesktop(); });
  bw.on('move', () => { clearTimeout(mt); mt = setTimeout(savePos, 500); });
  bw.on('closed', () => { if (wins.get(cfg.id) === bw) wins.delete(cfg.id); });
}
function applyWidgets() {
  // close windows that were removed or changed style, open the missing ones
  for (const [id, bw] of [...wins]) {
    const cfg = opts.widgets.find(w => w.id === id);
    const s = cfg && sizeOf(cfg), b = bw.isDestroyed() ? null : bw.getBounds();
    const lookChanged = cfg && (bw._look || '').replace('+', '') !== lookOf(cfg) && (lookOf(cfg) === 'glass' || (bw._look || '').endsWith('+'));
    if (!cfg || !b || b.width !== s.w || b.height !== s.h || lookChanged) { wins.delete(id); if (!bw.isDestroyed()) bw.destroy(); }
  }
  opts.widgets.forEach((cfg, k) => { if (!wins.has(cfg.id)) createWidget(cfg, k); });
  widgetSend(); refreshTray();
  if (opts.widgets.length) startKeeper();
}

/* ---------- tray ---------- */
function refreshTray() {
  if (!tray) return;
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: 'افتح tajmi3', click: openMain },
    { type: 'separator' },
    { label: 'أضف ويدجت', click: () => addWidget('card') },
    { label: 'تثبيت مكان الويدجتات', type: 'checkbox', checked: !!opts.locked, click: () => setOpt('locked', !opts.locked) },
    { label: 'إعادة الويدجتات إلى منتصف الشاشة', click: () => setOpt('center', true) },
    { label: 'التشغيل مع بدء الكمبيوتر', type: 'checkbox', checked: !!opts.autostart, click: () => setOpt('autostart', !opts.autostart) },
    { type: 'separator' },
    { label: 'خروج', click: () => { quitting = true; app.quit(); } }
  ]));
}
function applyAutostart() {
  if (!app.isPackaged || process.platform !== 'win32') return;
  try { app.setLoginItemSettings({ openAtLogin: !!opts.autostart, path: process.execPath, args: ['--hidden'] }); } catch (e) {}
}
function rerenderAcct() { if (win && !win.isDestroyed()) win.webContents.executeJavaScript("window.tajmiRefresh&&window.tajmiRefresh()").catch(() => {}); }
function addWidget(style) {
  if (opts.widgets.length >= 8) return;
  const id = Math.max(0, ...opts.widgets.map(w => w.id)) + 1;
  const cfg = { id, style: STYLES[style] ? style : 'card', page: 'cur', size: 1, look: 'page', x: null, y: null };
  Object.assign(cfg, freePos(cfg, opts.widgets)); opts.widgets.push(cfg);
  applyWidgets(); persist(); rerenderAcct();
}
function setOpt(k, v) {
  if (k === 'center') {
    const done = [];
    opts.widgets.forEach(w => { Object.assign(w, freePos(w, done)); done.push(w); const bw = wins.get(w.id); if (bw && !bw.isDestroyed()) bw.setPosition(w.x, w.y); });
    keepOnDesktop();
  } else if (k === 'locked' || k === 'autostart') {
    opts[k] = !!v;
    if (k === 'locked') widgetSend();
    if (k === 'autostart') applyAutostart();
  }
  persist(); refreshTray(); rerenderAcct();
}
// the app page sends the whole widget list: [{id, style, page}]
function setWidgets(json) {
  let list; try { list = JSON.parse(json); } catch (e) { return; }
  if (!Array.isArray(list)) return;
  const old = new Map(opts.widgets.map(w => [w.id, w]));
  opts.widgets = list.slice(0, 8).map((w, i) => {
    const o = old.get(+w.id) || {};
    const style = STYLES[w.style] ? w.style : 'card';
    return { id: +w.id || (i + 1), style, page: w.page === 'cur' ? 'cur' : (+w.page || 'cur'),
      size: SIZES.includes(+w.size) ? +w.size : 1, look: LOOKS.includes(w.look) ? w.look : 'page', x: o.x, y: o.y };
  });
  // a widget that changed size grows from its middle, and moves aside if it now covers another one
  opts.widgets.forEach(w => {
    const o = old.get(w.id);
    if (!o || o.x == null || o.y == null) return;
    const a = sizeOf(o), b = sizeOf(w);
    if (a.w === b.w && a.h === b.h) return;
    w.x = Math.round(o.x + (a.w - b.w) / 2); w.y = Math.round(o.y + (a.h - b.h) / 2);
    const d = screen.getDisplayNearestPoint({ x: o.x + a.w / 2, y: o.y + a.h / 2 }).workArea;
    w.x = Math.min(Math.max(w.x, d.x), d.x + d.width - b.w); w.y = Math.min(Math.max(w.y, d.y), d.y + d.height - b.h);
    if (overlaps(w, opts.widgets)) Object.assign(w, freePos(w, opts.widgets));
  });
  applyWidgets(); persist(); rerenderAcct();
}

/* ---------- Google sign-in (system browser + local loopback) ---------- */
const CB_PAGE = `<!doctype html><html dir="rtl" lang="ar"><meta charset="utf-8"><title>tajmi3</title>
<body style="font-family:Segoe UI,Tahoma,sans-serif;background:#0f1115;color:#eee;display:grid;place-items:center;height:100vh;margin:0">
<div id="m" style="font-size:20px">يرجى الانتظار...</div><script>
fetch('/tok',{method:'POST',body:location.hash.slice(1)||location.search.slice(1)}).then(r=>r.text()).then(t=>{document.getElementById('m').textContent=t;setTimeout(()=>window.close(),1500)})
.catch(()=>{document.getElementById('m').textContent='حدث خطأ، عُد إلى التطبيق وحاول مرة أخرى'});
</script></body></html>`;
function toRenderer(code) { if (win && !win.isDestroyed()) win.webContents.executeJavaScript(code).catch(() => {}); }
function googleSignIn(clientId) {
  if (authSrv) { try { authSrv.close(); } catch (e) {} authSrv = null; }
  const st = crypto.randomBytes(16).toString('hex'), nonce = crypto.randomBytes(16).toString('hex');
  const redirect = `http://127.0.0.1:${AUTH_PORT}/cb`;
  let done = false;
  const finish = () => { done = true; setTimeout(() => { if (authSrv) { try { authSrv.close(); } catch (e) {} authSrv = null; } }, 2000); };
  const srv = http.createServer((req, res) => {
    const u = new URL(req.url, 'http://127.0.0.1');
    if (u.pathname === '/cb' && req.method === 'GET') { res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' }); res.end(CB_PAGE); return; }
    if (u.pathname === '/tok' && req.method === 'POST') {
      let body = '';
      req.on('data', c => { body += c; if (body.length > 20000) req.destroy(); });
      req.on('end', () => {
        const q = new URLSearchParams(body);
        res.writeHead(200, { 'Content-Type': 'text/plain; charset=utf-8' });
        if (done || q.get('state') !== st) { res.end('انتهت صلاحية هذا الرابط، عُد إلى التطبيق وحاول مرة أخرى'); return; }
        const tok = q.get('id_token');
        if (tok) {
          res.end('تم بنجاح ✓ عُد إلى تطبيق tajmi3'); finish();
          toRenderer(`window.onGoogleToken&&window.onGoogleToken(${JSON.stringify(tok)})`);
          openMain();
        } else {
          res.end('لم يتم تسجيل الدخول'); finish();
          toRenderer(`window.onGoogleError&&window.onGoogleError(${JSON.stringify(q.get('error') === 'access_denied' ? 'cancel' : 'error')})`);
        }
      });
      return;
    }
    res.writeHead(404); res.end();
  });
  srv.on('error', () => toRenderer("window.onGoogleError&&window.onGoogleError('error')"));
  srv.listen(AUTH_PORT, '127.0.0.1', () => {
    authSrv = srv;
    const p = new URLSearchParams({
      client_id: clientId, redirect_uri: redirect, response_type: 'id_token',
      scope: 'openid email profile', nonce, state: st, prompt: 'select_account'
    });
    shell.openExternal('https://accounts.google.com/o/oauth2/v2/auth?' + p.toString());
  });
  setTimeout(() => { if (authSrv === srv && !done) { try { srv.close(); } catch (e) {} authSrv = null; } }, 10 * 60 * 1000);
}

/* ---------- IPC from the app page ---------- */
ipcMain.on('state', (e, json) => {
  try { state = JSON.parse(json); } catch (x) { return; }
  persist(); widgetSend(); writeWidgetFile();
});
// numbers for the Windows Widgets board / lock screen widget (widget-provider/), no photos
let wfT = null;
function writeWidgetFile() {
  clearTimeout(wfT);
  wfT = setTimeout(() => {
    try {
      const s = state || {};
      const slim = { app: s.app || 'tajmi3', cur: s.cur || '₪', pid: s.pid, updated: Date.now(),
        pages: (s.pages || []).map(p => ({ id: p.id, name: p.name, saved: p.saved, target: p.target, acc: p.acc, dark: p.dark })) };
      const dir = path.join(os.homedir(), '.tajmi3');
      fs.mkdirSync(dir, { recursive: true });
      const tmp = path.join(dir, 'widget.json.tmp');
      fs.writeFileSync(tmp, JSON.stringify(slim));
      fs.renameSync(tmp, path.join(dir, 'widget.json'));
    } catch (e) {}
  }, 500);
}
ipcMain.on('opts-get', e => { e.returnValue = JSON.stringify(opts); });
ipcMain.on('opt-set', (e, k, v) => setOpt(String(k), v));
ipcMain.on('version', e => { e.returnValue = app.getVersion(); });
// in-app update (updater.js)
const updater = require('./updater');
ipcMain.on('update-check', async () => { const r = await updater.check(app.getVersion()); toRenderer(`window.onUpdateInfo&&window.onUpdateInfo(${JSON.stringify(r)})`); });
ipcMain.on('native-api', e => { e.returnValue = updater.NATIVE_API; });
ipcMain.on('widget-url', e => { e.returnValue = require('url').pathToFileURL(path.join(__dirname, 'widget.html')).href; });
// the smoke test checks the page it was built with: a quick update would reload the window in the middle of it
ipcMain.on('web-download', async () => { if (SMOKE) return; const v = await updater.webDownload(path.join(app.getPath('userData'), 'web')); toRenderer(`window.onWebReady&&window.onWebReady(${+v})`); });
ipcMain.on('web-apply', () => { if (SMOKE) return; if (win && !win.isDestroyed()) win.loadFile(updater.startPage(path.join(app.getPath('userData'), 'web'), path.join(__dirname, 'app/index.html'))); });
ipcMain.on('update-install', () => {
  if (SMOKE) return;
  updater.install(p => toRenderer(`window.onUpdateProgress&&window.onUpdateProgress(${+p})`), () => { quitting = true; app.quit(); })
    .catch(() => toRenderer('window.onUpdateProgress&&window.onUpdateProgress(-1)'));
});
// device-to-device sync while the server is down (peer.js)
const peer = require('./peer')(n => toRenderer(`window.onPeers&&window.onPeers(${+n})`));
ipcMain.on('peer-start', (e, tag, blob) => peer.start(String(tag), String(blob)));
ipcMain.on('peer-set', (e, blob) => peer.set(String(blob)));
ipcMain.on('peer-stop', () => peer.stop());
ipcMain.on('peer-scan', () => peer.scan());
ipcMain.on('peer-take', e => { e.returnValue = peer.take(); });
// daily or weekly saving reminder: checked twice a minute, so it also works after sleep
const reminder = require('./reminder');
let remN = null;   // kept here so it is not garbage collected before it is clicked
function remShow(p) {
  if (!Notification.isSupported()) return;
  remN = new Notification({ title: p.title, body: p.body, icon: path.join(__dirname, 'assets/icon.png') });
  remN.on('click', openMain);
  remN.show();
}
function remTick() {
  const r = reminder.check(rem, remDone, Date.now());
  if (rem && rem.on && r.done !== remDone) { remDone = r.done; persist(); }
  if (r.show) remShow(rem);
}
ipcMain.on('reminder-set', (e, json) => {
  const p = reminder.clean(json); if (!p) return;
  if (p.test) { remShow(p); return; }
  if (!reminder.sameTime(rem, p)) remDone = Date.now();
  rem = p; persist();
});
ipcMain.on('theme', (e, dark) => {
  nativeTheme.themeSource = dark ? 'dark' : 'light';
  if (!win || win.isDestroyed()) return;
  win.setBackgroundColor(dark ? '#0f1115' : '#eceef2');
});
ipcMain.on('win', (e, a) => {
  const w = BrowserWindow.fromWebContents(e.sender);
  if (!w) return;
  if (a === 'min') w.minimize();
  else if (a === 'max') w.isMaximized() ? w.unmaximize() : w.maximize();
  else if (a === 'close') w.close();
});
ipcMain.on('signin', (e, cid) => googleSignIn(String(cid)));
ipcMain.on('widget-open', () => openMain());
ipcMain.on('widget-ready', (e, id) => widgetSend(+id));
ipcMain.on('widgets-set', (e, json) => setWidgets(String(json)));
ipcMain.on('widget-add', (e, style) => addWidget(String(style)));
// logo style from Settings → المظهر: window, taskbar and tray icon
ipcMain.on('set-icon', (e, style) => {
  const k = ['dark', 'light'].includes(style) ? style : 'gold';
  try {
    if (win && !win.isDestroyed()) win.setIcon(path.join(__dirname, `assets/icon-${k}.png`));
    if (tray) tray.setImage(path.join(__dirname, `assets/tray-${k}.png`));
  } catch (x) {}
});
// window.confirm / window.prompt with Arabic buttons (Electron has no window.prompt)
ipcMain.on('confirm', (e, msg) => {
  const parent = BrowserWindow.fromWebContents(e.sender);
  const r = dialog.showMessageBoxSync(parent, { type: 'question', buttons: ['موافق', 'إلغاء'], defaultId: 0, cancelId: 1, title: 'tajmi3', message: String(msg || '') });
  e.returnValue = r === 0;
});
let dlgN = 0;
ipcMain.on('prompt', (e, msg, def) => {
  const parent = BrowserWindow.fromWebContents(e.sender);
  const id = ++dlgN; let answered = false;
  const d = new BrowserWindow({
    parent, modal: true, width: 420, height: 230, resizable: false, minimizable: false, maximizable: false,
    title: 'tajmi3', autoHideMenuBar: true, show: false, backgroundColor: '#16181d',
    webPreferences: { preload: path.join(__dirname, 'widget-preload.js') }
  });
  d.setMenu(null);
  d.loadFile(path.join(__dirname, 'dialog.html'), { query: { id: String(id), m: String(msg || ''), d: def == null ? '' : String(def) } });
  d.once('ready-to-show', () => d.show());
  const onDone = (ev, did, v) => { if (did !== id) return; answered = true; ipcMain.removeListener('dialog-done', onDone); e.returnValue = v; if (!d.isDestroyed()) d.destroy(); };
  ipcMain.on('dialog-done', onDone);
  d.on('closed', () => { if (!answered) { ipcMain.removeListener('dialog-done', onDone); e.returnValue = null; } });
});

/* ---------- CI smoke test: screenshots of the app and the widget ---------- */
async function smoke() {
  const out = String(SMOKE); fs.mkdirSync(out, { recursive: true });
  const log = m => fs.appendFileSync(path.join(out, 'log.txt'), m + '\n');
  const wait = ms => new Promise(r => setTimeout(r, ms));
  let fail = false;
  try {
    createMain(true);
    await new Promise(r => win.webContents.once('did-finish-load', r));
    await wait(2500);
    log('desktop bridge: ' + await win.webContents.executeJavaScript('typeof window.TajmiDesktop'));
    // sample data like a real user: two pages
    await win.webContents.executeJavaScript(`localStorage.setItem('tajmi3_v1',JSON.stringify({app:'tajmi3',theme:'dark',cur:'₪',quick:[200,100,50,10],pages:[{id:1,p:{name:'DJI Mini 5 Pro',price:3000,store:'',notes:'',url:'',avatar:'',links:[],imgs:[]},tx:[{id:1,a:1350,d:Date.now()}],target:'',acc:'amber',accHex:'#f5a300',theme:'dark',bg:{t:'none',v:'',dim:.5}},{id:2,p:{name:'آيباد',price:2500,store:'',notes:'',url:'',avatar:'',links:[],imgs:[]},tx:[{id:2,a:2000,d:Date.now()}],target:'',acc:'blue',accHex:'#3b82f6',theme:'dark',bg:{t:'none',v:'',dim:.5}}],pid:1}));localStorage.setItem('tajmi3_v1_t',String(Date.now()));1`);
    win.webContents.reload();
    await new Promise(r => win.webContents.once('did-finish-load', r));
    await wait(3000);
    fs.writeFileSync(path.join(out, 'home.png'), (await win.capturePage()).toPNG());
    log('layout: ' + await win.webContents.executeJavaScript("document.documentElement.className+' wide='+document.body.classList.contains('wide')+' cols='+document.querySelectorAll('#app .col').length"));
    log('window buttons: ' + await win.webContents.executeJavaScript("document.querySelectorAll('#wbtn button').length") + ' drawn by the app, native frame=' + (process.platform === 'win32' ? 'off' : 'n/a'));
    // desktop widgets live in Settings → الإشعارات و Now Bar
    // (close any sheet first, such as "what's new", so it can't cover the page)
    await win.webContents.executeJavaScript(`(()=>{try{closeS()}catch(e){}(document.querySelector('#nav [data-v="set"]')||{click(){}}).click();return 1})()`);
    await wait(800);
    await win.webContents.executeJavaScript(`(document.querySelector('[data-a="ss"][data-v="notif"]')||{click(){}}).click();1`);
    await wait(800);
    log('settings page: tab=' + await win.webContents.executeJavaScript(`(()=>{try{return document.documentElement.className+' sheet='+document.getElementById('sheet').classList.contains('on')+' wadd='+document.querySelectorAll('[data-a="wadd"]').length}catch(e){return 'ERR '+e.message}})()`));
    // add the other three styles from the settings page, like a user would
    for (const st of ['ring', 'mini', 'bar']) { await win.webContents.executeJavaScript(`(document.querySelector('[data-a="wadd"]')||{click(){}}).click();1`); await wait(1200);
      await win.webContents.executeJavaScript(`(()=>{const r=[...document.querySelectorAll('[data-a="wsty"][data-v$=":${st}"]')].pop();r&&r.click();return 1})()`); await wait(1200); }
    await win.webContents.executeJavaScript(`(()=>{const r=[...document.querySelectorAll('[data-a="wpage"]')].pop();r&&r.click();return 1})()`);
    await wait(1500);
    fs.writeFileSync(path.join(out, 'account.png'), (await win.capturePage()).toPNG());
    // looks and sizes
    const looks = [['glass', 1], ['clear', 1.25], ['light', 0.9], ['dark', 1]];
    setWidgets(JSON.stringify(opts.widgets.map((w, i) => Object.assign({}, w, { look: looks[i][0], size: looks[i][1] }))));
    await wait(2500);
    fs.writeFileSync(path.join(out, 'account-looks.png'), (await win.capturePage()).toPNG());
    // saving reminder: switch it on from the settings page, the plan must reach this process
    await win.webContents.executeJavaScript(`(()=>{const c=s=>(document.querySelector(s)||{click(){}}).click();c('[data-a="ss"][data-v=""]');c('[data-a="ss"][data-v="rem"]');c('[data-a="remon"]');c('[data-a="remtest"]');return 1})()`);
    await wait(800);
    log('reminder: ' + JSON.stringify(rem) + ' toasts=' + Notification.isSupported());
    if (!rem || !rem.on) { fail = true; log('FAIL reminder did not arrive'); }
    fs.writeFileSync(path.join(out, 'reminder.png'), (await win.capturePage()).toPNG());
    log('dbg: ' + await win.webContents.executeJavaScript("(()=>{try{return typeof window.tajmiRefresh}catch(e){return 'ERR '+e.message}})()"));
    log('widgets: ' + JSON.stringify(opts.widgets.map(w => [w.id, w.style, w.page])));
    if (opts.widgets.length !== 4) { fail = true; log('FAIL expected 4 widgets'); }
    await wait(1500);
    for (const [id, bw] of wins) {
      const cfg = opts.widgets.find(w => w.id === id);
      log(`widget ${id} ${cfg.style}/${cfg.look}/${cfg.size} zoom=${bw.webContents.getZoomFactor()} ${JSON.stringify(bw.getBounds())}: ` + (await bw.webContents.executeJavaScript('document.body.innerText')).replace(/\s+/g, ' '));
      fs.writeFileSync(path.join(out, `widget-${cfg.style}-${cfg.look}.png`), (await bw.capturePage()).toPNG());
    }
    // z-order on real Windows: widgets right above the desktop, under app windows, and back after Win+D
    const W = w32();
    if (W) {
      const ours = new Set([...wins.values()].map(hwndOf));
      const chain = () => { const d = desktopHwnd(); let h = big(W.GetWindow(d, 3)), k = 0, r = []; while (h && k++ < 6) { r.push(ours.has(h) ? 'W' : (h === hwndOf(win) ? 'APP' : 'x')); h = big(W.GetWindow(h, 3)); } return r.join('<'); };
      const check = (label) => { const c = chain(); const good = c.startsWith('W<W<W<W'); log(`${label}: desktop<${c} ${good ? 'good' : 'BAD'}`); if (!good) fail = true;
        for (const bw of wins.values()) if (!W.IsWindowVisible(hwndOf(bw))) { fail = true; log(label + ': widget hidden'); } };
      log('desktop window: ' + desktopHwnd());
      win.show(); win.focus(); await wait(1200); check('after app focus');
      const first = wins.values().next().value; first.focus(); await wait(1200); check('after widget click');
      W.keybd_event(0x5B, 0, 0, 0); W.keybd_event(0x44, 0, 0, 0); W.keybd_event(0x44, 0, 2, 0); W.keybd_event(0x5B, 0, 2, 0);
      await wait(2000); check('after Win+D');
      W.keybd_event(0x5B, 0, 0, 0); W.keybd_event(0x44, 0, 0, 0); W.keybd_event(0x44, 0, 2, 0); W.keybd_event(0x5B, 0, 2, 0);
      await wait(1500); check('after Win+D again');
      try { const { desktopCapturer } = require('electron'); const sz = screen.getPrimaryDisplay().size;
        const src = await desktopCapturer.getSources({ types: ['screen'], thumbnailSize: sz });
        if (src[0]) fs.writeFileSync(path.join(out, 'screen.png'), src[0].thumbnail.toPNG()); } catch (e) { log('screen capture: ' + e.message); }
    }
    // confirm() and prompt() replacements must not throw
    setTimeout(() => { BrowserWindow.getAllWindows().forEach(w => { if (w !== win && ![...wins.values()].includes(w)) { log('dialog window seen'); w.close(); } }); }, 2500);
    log('prompt result: ' + JSON.stringify(await win.webContents.executeJavaScript(`String(prompt('test','x'))`)));
    log('koffi: ' + (W ? 'loaded' : 'not loaded'));
    log(fail ? 'FAILED' : 'OK');
  } catch (e) { log('ERROR ' + (e && e.stack || e)); }
  quitting = true; app.quit();
}

/* ---------- start ---------- */
if (!SMOKE && !app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', (e, argv) => { if (!argv.includes('--hidden')) openMain(); });
  app.whenReady().then(() => {
    const saved = readJSON('desktop.json', {});
    loadOpts(saved.opts); state = saved.state || null;
    rem = saved.rem ? reminder.clean(JSON.stringify(saved.rem)) : null; remDone = +saved.remDone || 0;
    app.setAppUserModelId('com.tajmi3.desktop');   // same as appId in package.json: Windows shows toasts only with it
    if (SMOKE) { applyWidgets(); smoke(); return; }
    if (!saved.opts) applyAutostart();           // first run: start with Windows by default
    tray = new Tray(path.join(__dirname, 'assets/tray.png'));
    tray.setToolTip('tajmi3');
    tray.on('click', openMain);
    refreshTray();
    createMain(!HIDDEN);                           // hidden at login: still loads so it can sync
    applyWidgets();
    screen.on('display-removed', () => { if (opts.widgets.some(w => !validPos(w))) setOpt('center', true); });
    setInterval(remTick, 30 * 1000);
    // pull changes from the phone every 5 minutes while the app runs in the tray
    setInterval(() => toRenderer("try{acSync(false)}catch(e){}"), 5 * 60 * 1000);
  });
  app.on('before-quit', () => { quitting = true; });
  app.on('window-all-closed', () => { /* stay in tray */ });
}
