// AI-yordamchi desktop maskoti (Electron).
// Haqiqiy shaffof (har piksel alfa), ramkasiz, doim ustida turadigan oyna. Shaffof joylarda sichqoncha
// orqadagi oynaga o'tadi. Yordamchiga boshqaruv paneli API'si orqali ulanadi: /overlay sahifasi.
//
// Ishga tushirish: yordamchi o'zi ochadi (ui.desktop = true) yoki qo'lda:  cd desktop && npm start

const { app, BrowserWindow, Tray, Menu, ipcMain, shell, screen, nativeImage } = require('electron');
const fs = require('fs');
const path = require('path');
const http = require('http');

const ROOT = path.resolve(__dirname, '..');
const DATA = process.env.YORDAMCHI_DATA || path.join(ROOT, 'data');
const STATE = path.join(DATA, 'desktop.json');
const MARGIN = 16;

let win = null;
let tray = null;
let mini = false;
let scale = 1;        // maskot o'lchami (panel: "Maskot o'lchami", 0.5..2)
let base = null;

// Oyna o'lchami: shar 190 px (kichik rejimda 96 px) × scale; pufak va asboblar paneli uchun joy qo'shiladi
function dims(isMini = mini, k = scale) {
  if (isMini) { const s = Math.round(112 * k); return { width: s, height: s }; }
  const orb = Math.round(190 * k);
  return { width: Math.max(330, orb + 60), height: 270 + orb };
}

function readJson(p, fallback) {
  try { return JSON.parse(fs.readFileSync(p, 'utf8')); } catch { return fallback; }
}
function saveState(patch) {
  try { fs.writeFileSync(STATE, JSON.stringify({ ...readJson(STATE, {}), ...patch })); } catch { /* ixtiyoriy */ }
}
function panel() {
  const p = readJson(path.join(DATA, 'panel.json'), {});
  return { host: p.host || '127.0.0.1', port: p.port || Number(process.env.API_PORT) || 8765 };
}
function token() {
  try { return fs.readFileSync(path.join(DATA, 'api_token'), 'utf8').trim(); } catch { return ''; }
}

function ping(url) {
  return new Promise((resolve) => {
    const req = http.get(url, (res) => { res.resume(); resolve(res.statusCode === 200); });
    req.on('error', () => resolve(false));
    req.setTimeout(2000, () => { req.destroy(); resolve(false); });
  });
}
async function waitForPanel(timeoutMs = 90000) {
  const end = Date.now() + timeoutMs;
  while (Date.now() < end) {
    const p = panel();                       // port qayta ishga tushganda o'zgarishi mumkin
    const b = `http://${p.host}:${p.port}`;
    if (await ping(b + '/login')) return b;
    await new Promise((r) => setTimeout(r, 800));
  }
  return null;
}

function corner(size) {
  const wa = screen.getPrimaryDisplay().workArea;   // vazifalar panelisiz maydon
  return { x: wa.x + wa.width - size.width - MARGIN, y: wa.y + wa.height - size.height - MARGIN };
}
function onScreen(x, y, size) {
  return screen.getAllDisplays().some((d) => {
    const a = d.workArea;
    return x + size.width / 2 >= a.x && x + size.width / 2 <= a.x + a.width && y + size.height / 2 >= a.y && y + size.height / 2 <= a.y + a.height;
  });
}

function reshape(nextMini, nextScale) {
  if (!win) return;
  const [x, y] = win.getPosition();
  const old = dims();
  mini = nextMini; scale = nextScale;
  const next = dims();
  // pastki o'ng burchak joyida qoladi — maskot "sakrab" ketmaydi
  win.setBounds({ x: x + old.width - next.width, y: y + old.height - next.height, ...next });
  saveState({ mini, scale });
}
const setMini = (on) => reshape(on, scale);
function setScale(k) {
  k = Math.max(0.5, Math.min(2, Number(k) || 1));
  if (Math.abs(k - scale) > 0.001) reshape(mini, k);
}

async function createWindow() {
  base = await waitForPanel();
  if (!base) {
    console.error('Boshqaruv paneli javob bermadi: avval yordamchini ishga tushiring (python -m yordamchi --voice).');
    app.quit();
    return;
  }
  const st = readJson(STATE, {});
  mini = !!st.mini;
  scale = Math.max(0.5, Math.min(2, Number(st.scale) || 1));
  const size = dims();
  let pos = (Number.isFinite(st.x) && Number.isFinite(st.y) && onScreen(st.x, st.y, size)) ? { x: st.x, y: st.y } : corner(size);

  win = new BrowserWindow({
    ...size, ...pos,
    transparent: true, frame: false, resizable: false, maximizable: false, fullscreenable: false,
    alwaysOnTop: true, skipTaskbar: true, hasShadow: false, backgroundColor: '#00000000', show: false,
    title: 'AI-yordamchi',
    webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, sandbox: true },
  });
  win.setAlwaysOnTop(true, 'floating');
  win.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  win.setIgnoreMouseEvents(true, { forward: true });   // boshida hammasi "o'tkazuvchan", sahifa o'zi yoqadi
  win.once('ready-to-show', () => win.showInactive());
  win.on('moved', () => { const [x, y] = win.getPosition(); saveState({ x, y }); });
  // Maskot yig'ilmaydi: Win+D / "ish stolini ko'rsatish" yoki boshqa dastur yig'ib qo'ysa — darhol qaytadi
  // (vazifalar panelida ikonkasi yo'q, aks holda uni qaytarib bo'lmasdi; yashirish — tray menyusidan)
  win.on('minimize', () => setTimeout(() => { if (win && win.isMinimized()) { win.restore(); win.showInactive(); } }, 150));
  // Faqat o'z panelimiz: boshqa saytga o'tish yoki yangi oyna ochish taqiqlangan
  win.webContents.on('will-navigate', (e, url) => { if (!url.startsWith(base)) e.preventDefault(); });
  win.webContents.setWindowOpenHandler(({ url }) => { if (/^https?:/.test(url)) shell.openExternal(url); return { action: 'deny' }; });
  win.webContents.on('render-process-gone', () => setTimeout(() => win && win.reload(), 1500));
  await win.loadURL(`${base}/overlay?token=${encodeURIComponent(token())}&desktop=1`);
  createTray();
}

function createTray() {
  const icon = nativeImage.createFromPath(path.join(__dirname, 'icon.png'));
  tray = new Tray(icon.isEmpty() ? nativeImage.createEmpty() : icon);
  tray.setToolTip('AI-yordamchi');
  const menu = Menu.buildFromTemplate([
    { label: "Ko'rsatish / yashirish", click: () => (win.isVisible() ? win.hide() : win.showInactive()) },
    { label: 'Boshqaruv paneli', click: openPanel },
    { label: 'Burchakka qaytarish', click: () => win.setPosition(...Object.values(corner(dims()))) },
    { type: 'separator' },
    { label: 'Maskotni yopish', click: () => app.quit() },
  ]);
  tray.setContextMenu(menu);
  tray.on('click', () => (win.isVisible() ? win.hide() : win.showInactive()));
}

function openPanel() {
  if (base) shell.openExternal(`${base}/?token=${encodeURIComponent(token())}`);
}

// ------------------------------------------------------------------ sahifadan kelgan buyruqlar
let drag = null;
ipcMain.on('open-panel', openPanel);
ipcMain.on('set-mini', (_e, on) => setMini(on));
ipcMain.on('set-scale', (_e, k) => setScale(k));
ipcMain.on('to-corner', () => win && win.setPosition(...Object.values(corner(dims()))));
ipcMain.on('quit', () => app.quit());
ipcMain.on('interactive', (_e, on) => {
  if (win && !drag) win.setIgnoreMouseEvents(!on, { forward: true });
});
ipcMain.on('drag-start', () => {
  if (!win) return;
  const c = screen.getCursorScreenPoint();
  const [x, y] = win.getPosition();
  const dx = c.x - x, dy = c.y - y;
  clearInterval(drag);
  drag = setInterval(() => {
    const p = screen.getCursorScreenPoint();
    win.setPosition(p.x - dx, p.y - dy);
  }, 12);
});
ipcMain.on('drag-end', () => {
  clearInterval(drag); drag = null;
  if (win) { const [x, y] = win.getPosition(); saveState({ x, y }); }
});

// Yordamchi ochgan bo'lsa: u yopilganda (hatto majburan o'ldirilganda ham) maskot ham yopiladi
const PARENT = Number(process.env.YORDAMCHI_PARENT || 0);
if (PARENT) {
  setInterval(() => {
    try { process.kill(PARENT, 0); } catch { app.quit(); }
  }, 2000);
}

// ------------------------------------------------------------------ hayot sikli
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => win && win.showInactive());
  app.whenReady().then(createWindow);
  app.on('window-all-closed', () => app.quit());
}
