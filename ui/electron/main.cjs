// The desktop shell: three see-through windows, the tray icon, and the engine as a child process.
const { app, BrowserWindow, Menu, Tray, desktopCapturer, ipcMain, nativeImage, screen, session } = require("electron");
const { spawn } = require("node:child_process");
const path = require("node:path");
const readline = require("node:readline");

const PANEL = { width: 760, height: 640 };
const ISLAND = { width: 560, height: 260 };
const assets = path.join(__dirname, "..", "assets");
const shot = process.env.WINDIVE_SHOT; // development: see scripts/shots.cjs

let engine, tray, panel, island, overlay;
let quitting = false;
let settings = null;
let last = {}; // the newest settings and models, for a page that loads late
let state = "idle";
let closing = null; // when the panel last hid

if (!app.requestSingleInstanceLock()) app.quit();
app.on("second-instance", () => openPanel());
app.setAppUserModelId("WinDive.App");
// A still frame is taken while a window is hidden, so hidden pages keep running.
app.commandLine.appendSwitch("disable-renderer-backgrounding");

// ---------------------------------------------------------------- engine
function startEngine() {
  const root = path.join(__dirname, "..", "..");
  const [file, args, cwd] = app.isPackaged
    ? [path.join(process.resourcesPath, "engine", "windive-engine.exe"), [], undefined]
    : [path.join(root, ".venv", "Scripts", "python.exe"), ["-m", "windive"], root];
  engine = spawn(file, args, {
    cwd,
    windowsHide: true,
    env: { ...process.env, WINDIVE_UI_PID: String(process.pid), PYTHONUTF8: "1" },
    stdio: ["pipe", "pipe", "pipe"],
  });
  let errors = "";
  engine.stderr.on("data", (d) => (errors = (errors + d).slice(-2000)));
  engine.stdin.on("error", () => {});
  readline.createInterface({ input: engine.stdout }).on("line", (line) => {
    let message;
    try {
      message = JSON.parse(line);
    } catch {
      return;
    }
    onEngine(message);
  });
  const failed = (why) => {
    if (quitting) return;
    broadcast({ event: "engine_lost", text: `The engine stopped. ${why}`.trim() });
    openPanel();
  };
  engine.on("error", (e) => failed(e.message));
  engine.on("exit", () => failed(errors.trim().split("\n").pop() || ""));
}

function toEngine(message) {
  if (engine?.stdin.writable) engine.stdin.write(JSON.stringify(message) + "\n");
}

function broadcast(message) {
  for (const w of [panel, island, overlay]) if (w && !w.isDestroyed()) w.webContents.send("event", message);
}

function onEngine(m) {
  if (m.event === "settings") {
    settings = m;
    for (const w of [panel, island, overlay]) protect(w);
  }
  if (m.event === "settings" || m.event === "models") last[m.event] = m;
  if (m.event === "state") onState(m);
  if (m.event === "show") placeOverlay(m.display);
  if (m.event === "open") return openPanel();
  if (m.event === "toggle") return panel.isVisible() ? hidePanel() : openPanel();
  if (m.event === "clap") return panel.isVisible() || state !== "idle" ? goodbye() : wake();
  broadcast(m);
  if (m.event === "ready") wake();
  if (m.event === "answer") openPanel(false);
  if ((m.event === "finished" || (m.event === "step" && ["error", "note"].includes(m.kind))) && !panel.isVisible())
    showIsland();
}

function onState(m) {
  state = m.name;
  tray.setImage(icon(state === "idle" ? "tray" : "tray-active"));
  if (state !== "idle" && !(panel.isVisible() && ["listening", "live"].includes(state))) showIsland();
}

// --------------------------------------------------------------- windows
function create(view, options) {
  const w = new BrowserWindow({
    show: false,
    frame: false,
    transparent: true,
    hasShadow: false,
    resizable: false,
    maximizable: false,
    minimizable: false,
    fullscreenable: false,
    skipTaskbar: true,
    alwaysOnTop: true,
    title: "WinDive",
    icon: path.join(assets, "icon.ico"),
    ...options,
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      backgroundThrottling: false,
    },
  });
  w.setAlwaysOnTop(true, "screen-saver");
  w.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  w.webContents.on("will-navigate", (e) => e.preventDefault());
  w.on("close", (e) => {
    if (!quitting) {
      e.preventDefault();
      w === panel ? hidePanel() : w.hide();
    }
  });
  w.on("show", () => protect(w));
  w.loadFile(path.join(__dirname, "..", "dist", "index.html"), { query: { view } });
  return w;
}

// Our windows stay out of screenshots: the model never sees its own controls,
// and the glass can show the live desktop behind it without showing itself.
function protect(w) {
  if (w && !w.isDestroyed()) w.setContentProtection(!settings?.values.recordable);
}

function bottomCentre(size, gap) {
  const area = screen.getDisplayNearestPoint(screen.getCursorScreenPoint()).workArea;
  return {
    x: Math.round(area.x + (area.width - size.width) / 2),
    y: Math.round(area.y + area.height - size.height - gap),
    ...size,
  };
}

function openPanel(focus = true) {
  if (!panel.isVisible()) {
    panel.setBounds(bottomCentre(PANEL, 8));
    island.hide();
    panel.webContents.send("event", { event: "prepare", focus });
    toEngine({ op: "warm" });
    return; // the page answers "show" once it has a picture of the desktop
  }
  if (focus) panel.focus();
}

function hidePanel() {
  if (!panel.isVisible() || closing) return;
  panel.webContents.send("event", { event: "leave" });
  closing = setTimeout(() => {
    closing = null;
    panel.hide();
    if (state === "live") showIsland();
  }, 200);
}

function showIsland() {
  if (!island.isVisible()) {
    island.setBounds(bottomCentre(ISLAND, 8));
    island.webContents.send("event", { event: "prepare" });
  }
}

function placeOverlay(d) {
  const at = d ? screen.screenToDipRect(null, d) : screen.getPrimaryDisplay().bounds;
  const now = overlay.getBounds();
  if (["x", "y", "width", "height"].some((k) => Math.round(at[k]) !== now[k])) {
    overlay.setBounds({ x: Math.round(at.x), y: Math.round(at.y), width: Math.round(at.width), height: Math.round(at.height) });
  }
  if (!overlay.isVisible()) overlay.showInactive();
}

function wake() {
  if (shot) return;
  if (!settings?.values.dive) return openPanel();
  const d = screen.getDisplayNearestPoint(screen.getCursorScreenPoint());
  overlay.setBounds(d.bounds);
  overlay.showInactive();
  const spot = bottomCentre(PANEL, 8);
  overlay.webContents.send("event", {
    event: "dive",
    x: spot.x + PANEL.width / 2 - d.bounds.x,
    y: spot.y + PANEL.height - 70 - d.bounds.y,
  });
  setTimeout(openPanel, 620);
}

// Clicks land on the glass and pass through everywhere else. The page says
// where its glass is, and the pointer is compared with it here.
let panelGlass = [];
function watchPointer() {
  if (panel.isDestroyed() || !panel.isVisible()) return;
  const p = screen.getCursorScreenPoint();
  const b = panel.getBounds();
  const over = panelGlass.some(
    (r) => p.x >= b.x + r.x && p.x < b.x + r.x + r.w && p.y >= b.y + r.y && p.y < b.y + r.y + r.h,
  );
  if (over !== panel.overGlass) {
    panel.overGlass = over;
    panel.setIgnoreMouseEvents(!over);
  }
}

// Switching click-through on a window that never takes focus loses its clicks
// once the panel has been open, so the island is an ordinary window, shown
// without focus and cut to the shape of its glass with room for the shadow.
// After a click on it the engine hands the keyboard back to the user's app.
function cutIsland(rects) {
  const room = 22;
  const shape = rects
    .filter((r) => r.w > 2 && r.h > 2)
    .map((r) => ({ x: Math.max(0, r.x - room), y: Math.max(0, r.y - room), width: r.w + 2 * room, height: r.h + 2 * room }));
  if (shape.length) island.setShape(shape);
}

function goodbye() {
  toEngine({ op: "stop" });
  hidePanel();
  island.hide();
}

ipcMain.on("window", (event, action, value) => {
  const w = BrowserWindow.fromWebContents(event.sender);
  if (!w) return;
  if (action === "show") {
    if (w === panel && value !== false) {
      w.show();
      w.focus();
      // Windows may leave the keyboard with the app that had it; the engine insists.
      toEngine({ op: "focus", window: w.getNativeWindowHandle().readUInt32LE(0) });
    } else w.showInactive();
  } else if (action === "hide") w === panel ? hidePanel() : w.hide();
  else if (action === "glass") w === panel ? (panelGlass = value) : w === island && cutIsland(value);
  else if (action === "quit") quit();
});

ipcMain.on("engine", (_event, message) => {
  if (message?.op === "submit") hidePanel();
  toEngine(message);
});

ipcMain.handle("history", () => last);

ipcMain.handle("source", async (event) => {
  const w = BrowserWindow.fromWebContents(event.sender);
  const d = screen.getDisplayMatching(w.getBounds());
  const all = await desktopCapturer.getSources({ types: ["screen"], thumbnailSize: { width: 0, height: 0 } });
  const source = all.find((s) => s.display_id === String(d.id)) ?? all[0];
  return { id: source?.id ?? "", bounds: d.bounds, live: !settings?.values.recordable };
});

// ------------------------------------------------------------------- app
function icon(name) {
  return nativeImage.createFromPath(path.join(assets, `${name}.png`));
}

function quit() {
  quitting = true;
  engine?.stdin.end();
  setTimeout(() => {
    engine?.kill();
    app.exit(0);
  }, 900);
}

app.whenReady().then(() => {
  // Pages may read the screen (for the glass) and nothing else: no camera, no microphone.
  const own = (wc) => wc && [panel, island, overlay].some((w) => w?.webContents === wc);
  session.defaultSession.setPermissionRequestHandler((wc, permission, done) => done(own(wc) && permission === "media"));
  session.defaultSession.setPermissionCheckHandler((wc, permission) => own(wc) && permission === "media");

  panel = create("panel", { ...PANEL });
  island = create("island", { ...ISLAND });
  overlay = create("overlay", { width: 800, height: 600, focusable: false });
  for (const w of [panel, overlay]) w.setIgnoreMouseEvents(true);
  setInterval(watchPointer, 30);

  tray = new Tray(icon("tray"));
  tray.setToolTip("WinDive");
  tray.on("click", () => (panel.isVisible() ? hidePanel() : openPanel()));
  tray.setContextMenu(
    Menu.buildFromTemplate([
      { label: "Open WinDive", click: () => openPanel() },
      { label: "Stop", click: () => toEngine({ op: "stop" }) },
      { label: "Clear drawings", click: () => broadcast({ event: "clear" }) },
      { type: "separator" },
      { label: "Quit", click: quit },
    ]),
  );
  Promise.all([panel, island, overlay].map((w) => new Promise((ok) => w.webContents.once("did-finish-load", ok)))).then(
    () => (shot ? require("../scripts/shots.cjs")({ panel, island, overlay, broadcast, app }) : startEngine()),
  );
});
app.on("window-all-closed", () => {});
