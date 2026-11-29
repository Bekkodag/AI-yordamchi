// overlay.html ko'radigan yagona ko'prik (contextIsolation: sahifa Node'ga to'g'ridan-to'g'ri kira olmaydi).
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('yordamchiDesktop', {
  openPanel: () => ipcRenderer.send('open-panel'),
  setMini: (mini) => ipcRenderer.send('set-mini', !!mini),
  setScale: (k) => ipcRenderer.send('set-scale', Number(k) || 1),
  toCorner: () => ipcRenderer.send('to-corner'),
  quit: () => ipcRenderer.send('quit'),
  // Shaffof joylar sichqonchani orqadagi oynaga o'tkazadi; maskot ustida esa ushlaydi
  setInteractive: (on) => ipcRenderer.send('interactive', !!on),
  dragStart: () => ipcRenderer.send('drag-start'),
  dragEnd: () => ipcRenderer.send('drag-end'),
});
