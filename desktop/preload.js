// الجسر بين صفحة التطبيق وويندوز (مثل TajmiAndroid بالأندرويد)
const { contextBridge, ipcRenderer, webFrame } = require('electron');

contextBridge.exposeInMainWorld('TajmiDesktop', {
  update: json => ipcRenderer.send('state', String(json)),
  version: () => ipcRenderer.sendSync('version'),
  getOpts: () => ipcRenderer.sendSync('opts-get'),
  setOpt: (k, v) => ipcRenderer.send('opt-set', String(k), !!v),
  widgets: json => ipcRenderer.send('widgets-set', String(json)),
  addWidget: style => ipcRenderer.send('widget-add', String(style || 'card')),
  signIn: cid => ipcRenderer.send('signin', String(cid)),
  setReminder: json => ipcRenderer.send('reminder-set', String(json)),
  theme: dark => ipcRenderer.send('theme', !!dark),
  setIcon: style => ipcRenderer.send('set-icon', String(style || 'gold')),
  win: a => ipcRenderer.send('win', String(a)),
  updateCheck: () => ipcRenderer.send('update-check'),
  updateInstall: () => ipcRenderer.send('update-install'),
  nativeApi: () => ipcRenderer.sendSync('native-api'),
  widgetUrl: () => ipcRenderer.sendSync('widget-url'),
  webDownload: () => ipcRenderer.send('web-download'),
  webApply: () => ipcRenderer.send('web-apply'),
  peerStart: (tag, blob) => ipcRenderer.send('peer-start', String(tag), String(blob)),
  peerSet: blob => ipcRenderer.send('peer-set', String(blob)),
  peerStop: () => ipcRenderer.send('peer-stop'),
  peerScan: () => ipcRenderer.send('peer-scan'),
  peerTake: () => ipcRenderer.sendSync('peer-take'),
  onMax: cb => ipcRenderer.on('maxed', (e, m) => { try { cb(!!m); } catch (x) {} }),
  confirm: m => ipcRenderer.sendSync('confirm', m == null ? '' : String(m)),
  prompt: (m, d) => ipcRenderer.sendSync('prompt', m == null ? '' : String(m), d == null ? null : String(d))
});

// Electron has no window.prompt, and the default confirm has English buttons
webFrame.executeJavaScript(
  "window.confirm=m=>window.TajmiDesktop.confirm(m);window.prompt=(m,d)=>window.TajmiDesktop.prompt(m,d);"
);
