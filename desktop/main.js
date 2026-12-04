// تجميع لويندوز: نفس واجهة تطبيق الأندرويد (app/index.html) + ويدجت على سطح المكتب
const { app, BrowserWindow, ipcMain, Tray, Menu, shell, screen, dialog, nativeTheme } = require('electron');
const path = require('path');
const fs = require('fs');
const http = require('http');
const crypto = require('crypto');

const arg = k => { const a = process.argv.find(x => x === '--' + k || x.startsWith('--' + k + '=')); return a ? (a.split('=')[1] || true) : null; };
const SMOKE = arg('smoke');            // CI: take screenshots and quit
const HIDDEN = !!arg('hidden');        // started with Windows: widget + tray only
if (SMOKE) app.setPath('userData', path.join(String(SMOKE), 'profile'));
app.commandLine.appendSwitch('lang', 'en-GB');   // dates as day/month/year like the rest of the app

const AUTH_PORT = 47615;               // http://127.0.0.1:47615/cb must be in the Google OAuth client
const WW = 340, WH = 156;              // widget size

let win = null, widget = null, tray = null, quitting = false, authSrv = null;
let opts = { widget: true, locked: true, autostart: true, wx: null, wy: null };
let state = null;

const file = n => path.join(app.getPath('userData'), n);
function readJSON(n, d) { try { return JSON.parse(fs.readFileSync(file(n), 'utf8')); } catch (e) { return d; } }
let saveT = null;
function persist() { clearTimeout(saveT); saveT = setTimeout(() => { try { fs.writeFileSync(file('desktop.json'), JSON.stringify({ opts, state })); } catch (e) {} }, 400); }

/* ---------- main window ---------- */
function createMain(show) {
  win = new BrowserWindow({
    width: 1220, height: 820, minWidth: 380, minHeight: 600, show: false, center: true,
    title: 'تجميع', icon: path.join(__dirname, 'assets/icon.png'), autoHideMenuBar: true,
    backgroundColor: '#0f1115',
    // the app draws its own dark title bar; Windows keeps its own minimize/maximize/close buttons
    titleBarStyle: 'hidden',
    titleBarOverlay: process.platform === 'win32' ? { color: '#0f1115', symbolColor: '#c9ccd3', height: 36 } : false,
    webPreferences: { preload: path.join(__dirname, 'preload.js'), spellcheck: false, backgroundThrottling: false }
  });
  win.setMenu(null);
  win.loadFile(path.join(__dirname, 'app/index.html'));
  win.webContents.on('did-finish-load', () => win.webContents.insertCSS('::-webkit-scrollbar{width:8px;height:8px}::-webkit-scrollbar-thumb{background:rgba(128,128,128,.35);border-radius:8px}::-webkit-scrollbar-track{background:transparent}'));
  if (show) win.once('ready-to-show', () => win.show());
  win.webContents.setWindowOpenHandler(({ url }) => { if (/^https?:/i.test(url)) shell.openExternal(url); return { action: 'deny' }; });
  win.webContents.on('will-navigate', (e, url) => { if (!url.startsWith('file:')) { e.preventDefault(); if (/^https?:/i.test(url)) shell.openExternal(url); } });
  // closing keeps the app in the tray so the widget stays and data keeps syncing
  win.on('close', e => { if (!quitting && !SMOKE) { e.preventDefault(); win.hide(); } });
}
function openMain() {
  if (!win) createMain(true);
  if (win.isMinimized()) win.restore();
  win.show(); win.focus();
}

/* ---------- desktop widget ---------- */
function centerPos() {
  const wa = screen.getPrimaryDisplay().workArea;
  return { x: Math.round(wa.x + (wa.width - WW) / 2), y: Math.round(wa.y + (wa.height - WH) / 2) };
}
function validPos(x, y) {
  return x != null && y != null && screen.getAllDisplays().some(d => {
    const a = d.workArea; return x >= a.x - WW / 2 && y >= a.y && x <= a.x + a.width - WW / 2 && y <= a.y + a.height - WH / 2;
  });
}
let user32 = null;
function toBottom() {
  // keep the widget under every other window, sitting on the wallpaper
  if (process.platform !== 'win32' || !widget || widget.isDestroyed()) return;
  try {
    if (!user32) {
      const koffi = require('koffi');
      const lib = koffi.load('user32.dll');
      user32 = { SetWindowPos: lib.func('__stdcall', 'SetWindowPos', 'bool', ['intptr', 'intptr', 'int', 'int', 'int', 'int', 'uint32']) };
    }
    const h = widget.getNativeWindowHandle();
    const hwnd = h.length >= 8 ? h.readBigUInt64LE(0) : BigInt(h.readUInt32LE(0));
    // HWND_BOTTOM=1, SWP_NOSIZE|SWP_NOMOVE|SWP_NOACTIVATE
    user32.SetWindowPos(hwnd, 1n, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010);
  } catch (e) { console.error('toBottom', e); }
}
function createWidget() {
  if (widget && !widget.isDestroyed()) return;
  const p = validPos(opts.wx, opts.wy) ? { x: opts.wx, y: opts.wy } : centerPos();
  widget = new BrowserWindow({
    width: WW, height: WH, x: p.x, y: p.y, frame: false, transparent: true, resizable: false,
    maximizable: false, minimizable: false, fullscreenable: false, skipTaskbar: true, hasShadow: false,
    show: false, title: 'ويدجت تجميع', backgroundColor: '#00000000',
    webPreferences: { preload: path.join(__dirname, 'widget-preload.js'), spellcheck: false, backgroundThrottling: false }
  });
  widget.loadFile(path.join(__dirname, 'widget.html'));
  widget.once('ready-to-show', () => { widget.showInactive(); toBottom(); });
  widget.on('focus', () => setTimeout(toBottom, 30));
  widget.on('blur', toBottom);
  widget.on('show', toBottom);
  let mt = null;
  widget.on('moved', () => { const [x, y] = widget.getPosition(); opts.wx = x; opts.wy = y; persist(); toBottom(); });
  widget.on('move', () => { clearTimeout(mt); mt = setTimeout(() => { if (!widget || widget.isDestroyed()) return; const [x, y] = widget.getPosition(); opts.wx = x; opts.wy = y; persist(); }, 500); });
  widget.on('closed', () => { widget = null; });
}
function widgetSend() {
  if (widget && !widget.isDestroyed()) widget.webContents.send('state', { s: state, locked: !!opts.locked });
}
function applyWidget() {
  if (opts.widget) { createWidget(); widgetSend(); } else if (widget && !widget.isDestroyed()) widget.destroy();
  refreshTray();
}

/* ---------- tray ---------- */
function refreshTray() {
  if (!tray) return;
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: 'افتح تجميع', click: openMain },
    { type: 'separator' },
    { label: 'الويدجت على الخلفية', type: 'checkbox', checked: !!opts.widget, click: () => setOpt('widget', !opts.widget) },
    { label: 'تثبيت مكان الويدجت', type: 'checkbox', checked: !!opts.locked, click: () => setOpt('locked', !opts.locked) },
    { label: 'رجّع الويدجت لنص الشاشة', click: () => setOpt('center', true) },
    { label: 'يشتغل مع تشغيل الكمبيوتر', type: 'checkbox', checked: !!opts.autostart, click: () => setOpt('autostart', !opts.autostart) },
    { type: 'separator' },
    { label: 'خروج', click: () => { quitting = true; app.quit(); } }
  ]));
}
function applyAutostart() {
  if (!app.isPackaged || process.platform !== 'win32') return;
  try { app.setLoginItemSettings({ openAtLogin: !!opts.autostart, path: process.execPath, args: ['--hidden'] }); } catch (e) {}
}
function setOpt(k, v) {
  if (k === 'center') {
    const p = centerPos(); opts.wx = p.x; opts.wy = p.y;
    if (!opts.widget) opts.widget = true;
    applyWidget(); if (widget) { widget.setPosition(p.x, p.y); toBottom(); }
  } else if (k in opts) {
    opts[k] = !!v;
    if (k === 'widget') applyWidget();
    if (k === 'locked') widgetSend();
    if (k === 'autostart') applyAutostart();
  }
  persist(); refreshTray();
  if (win && !win.isDestroyed()) win.webContents.executeJavaScript("try{if(tab==='acct')render()}catch(e){}").catch(() => {});
}

/* ---------- Google sign-in (system browser + local loopback) ---------- */
const CB_PAGE = `<!doctype html><html dir="rtl" lang="ar"><meta charset="utf-8"><title>تجميع</title>
<body style="font-family:Segoe UI,Tahoma,sans-serif;background:#0f1115;color:#eee;display:grid;place-items:center;height:100vh;margin:0">
<div id="m" style="font-size:20px">لحظة...</div><script>
fetch('/tok',{method:'POST',body:location.hash.slice(1)||location.search.slice(1)}).then(r=>r.text()).then(t=>{document.getElementById('m').textContent=t;setTimeout(()=>window.close(),1500)})
.catch(()=>{document.getElementById('m').textContent='صار خطأ، ارجع للتطبيق وجرّب كمان مرة'});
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
        if (done || q.get('state') !== st) { res.end('الرابط هاد قديم، ارجع للتطبيق وجرّب كمان مرة'); return; }
        const tok = q.get('id_token');
        if (tok) {
          res.end('تم ✓ ارجع لتطبيق تجميع'); finish();
          toRenderer(`window.onGoogleToken&&window.onGoogleToken(${JSON.stringify(tok)})`);
          openMain();
        } else {
          res.end('ما تم تسجيل الدخول'); finish();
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
  persist(); widgetSend();
});
ipcMain.on('opts-get', e => { e.returnValue = JSON.stringify(opts); });
ipcMain.on('opt-set', (e, k, v) => setOpt(String(k), v));
ipcMain.on('version', e => { e.returnValue = app.getVersion(); });
ipcMain.on('theme', (e, dark) => {
  nativeTheme.themeSource = dark ? 'dark' : 'light';
  if (!win || win.isDestroyed()) return;
  win.setBackgroundColor(dark ? '#0f1115' : '#eceef2');
  if (process.platform === 'win32') try { win.setTitleBarOverlay({ color: dark ? '#0f1115' : '#eceef2', symbolColor: dark ? '#c9ccd3' : '#3a3d45', height: 36 }); } catch (x) {}
});
ipcMain.on('signin', (e, cid) => googleSignIn(String(cid)));
ipcMain.on('widget-open', () => openMain());
ipcMain.on('widget-ready', () => widgetSend());
// window.confirm / window.prompt with Arabic buttons (Electron has no window.prompt)
ipcMain.on('confirm', (e, msg) => {
  const parent = BrowserWindow.fromWebContents(e.sender);
  const r = dialog.showMessageBoxSync(parent, { type: 'question', buttons: ['موافق', 'إلغاء'], defaultId: 0, cancelId: 1, title: 'تجميع', message: String(msg || '') });
  e.returnValue = r === 0;
});
let dlgN = 0;
ipcMain.on('prompt', (e, msg, def) => {
  const parent = BrowserWindow.fromWebContents(e.sender);
  const id = ++dlgN; let answered = false;
  const d = new BrowserWindow({
    parent, modal: true, width: 420, height: 230, resizable: false, minimizable: false, maximizable: false,
    title: 'تجميع', autoHideMenuBar: true, show: false, backgroundColor: '#16181d',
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
  try {
    createMain(true);
    await new Promise(r => win.webContents.once('did-finish-load', r));
    await wait(2500);
    log('desktop bridge: ' + await win.webContents.executeJavaScript('typeof window.TajmiDesktop'));
    // sample data like a real user
    await win.webContents.executeJavaScript(`localStorage.setItem('tajmi3_v1',JSON.stringify({app:'تجميع',theme:'dark',cur:'₪',quick:[200,100,50,10],pages:[{id:1,p:{name:'DJI Mini 5 Pro',price:3000,store:'',notes:'',url:'',avatar:'',links:[],imgs:[]},tx:[{id:1,a:1350,d:Date.now()}],target:'',acc:'amber',accHex:'#f5a300',theme:'dark',bg:{t:'none',v:'',dim:.5}}],pid:1}));localStorage.setItem('tajmi3_v1_t',String(Date.now()));1`);
    win.webContents.reload();
    await new Promise(r => win.webContents.once('did-finish-load', r));
    await wait(3000);
    fs.writeFileSync(path.join(out, 'home.png'), (await win.capturePage()).toPNG());
    log('layout: ' + await win.webContents.executeJavaScript("document.documentElement.className+' wide='+document.body.classList.contains('wide')+' cols='+document.querySelectorAll('#app .col').length"));
    await win.webContents.executeJavaScript(`(document.querySelector('#nav [data-v="acct"]')||{click(){}}).click();1`);
    await wait(1200);
    fs.writeFileSync(path.join(out, 'account.png'), (await win.capturePage()).toPNG());
    log('state for widget: ' + JSON.stringify(state));
    await wait(1500);
    if (widget) log('widget text: ' + await widget.webContents.executeJavaScript('document.body.innerText'));
    if (widget) fs.writeFileSync(path.join(out, 'widget.png'), (await widget.capturePage()).toPNG());
    log('widget: ' + (widget ? JSON.stringify(widget.getBounds()) : 'none'));
    // confirm() and prompt() replacements must not throw
    setTimeout(() => { BrowserWindow.getAllWindows().forEach(w => { if (w !== win && w !== widget) { log('dialog window seen'); w.close(); } }); }, 2500);
    log('prompt result: ' + JSON.stringify(await win.webContents.executeJavaScript(`String(prompt('test','x'))`)));
    log('koffi: ' + (user32 ? 'loaded' : 'not loaded'));
    log('OK');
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
    Object.assign(opts, saved.opts || {}); state = saved.state || null;
    if (SMOKE) { opts.widget = true; applyWidget(); smoke(); return; }
    if (!saved.opts) applyAutostart();           // first run: start with Windows by default
    tray = new Tray(path.join(__dirname, 'assets/tray.png'));
    tray.setToolTip('تجميع');
    tray.on('click', openMain);
    refreshTray();
    createMain(!HIDDEN);                           // hidden at login: still loads so it can sync
    applyWidget();
    screen.on('display-removed', () => { if (widget && !validPos(...widget.getPosition())) setOpt('center', true); });
    // pull changes from the phone every 5 minutes while the app runs in the tray
    setInterval(() => toRenderer("try{acSync(false)}catch(e){}"), 5 * 60 * 1000);
  });
  app.on('before-quit', () => { quitting = true; });
  app.on('window-all-closed', () => { /* stay in tray */ });
}
