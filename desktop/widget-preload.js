const { contextBridge, ipcRenderer } = require('electron');
contextBridge.exposeInMainWorld('TW', {
  onState: cb => ipcRenderer.on('state', (e, s) => cb(s)),
  ready: () => ipcRenderer.send('widget-ready'),
  open: () => ipcRenderer.send('widget-open'),
  done: (id, v) => ipcRenderer.send('dialog-done', +id, v)
});
