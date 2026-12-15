// Relay desktop: a glass voice bar that floats over any app, a click-through
// screen layer that shows what the agent is doing, and a Python agent sidecar.
const {
  app, BrowserWindow, ipcMain, globalShortcut, screen, safeStorage, shell,
  session, desktopCapturer,
} = require("electron");
const { spawn } = require("child_process");
const crypto = require("crypto");
const fs = require("fs");
const http = require("http");
const net = require("net");
const os = require("os");
const path = require("path");
const readline = require("readline");

const BACKEND = process.env.RELAY_BACKEND || "https://relay-desktop-1z9q.onrender.com";
const BAR_W = 560, BAR_H = 92, PANEL_H = 412;
const store = (name) => path.join(app.getPath("userData"), name);

let bar, layer, lab, agent, labServer, labPort, running = false, panelOpen = false, hasDrawings = false;
const settings = loadJSON("settings.json", { mode: "fast", hotkey: "CommandOrControl+Shift+Space" });

// ---------- small persistence helpers ----------
function loadJSON(name, fallback) {
  try { return { ...fallback, ...JSON.parse(fs.readFileSync(store(name), "utf8")) }; }
  catch { return { ...fallback }; }
}
function saveJSON(name, value) { fs.writeFileSync(store(name), JSON.stringify(value)); }
function saveSecret(name, value) {
  const file = store(name);
  if (!value) return fs.rmSync(file, { force: true });
  const data = safeStorage.isEncryptionAvailable() ? safeStorage.encryptString(value) : Buffer.from(value);
  fs.writeFileSync(file, data, { mode: 0o600 });
}
function readSecret(name) {
  try {
    const data = fs.readFileSync(store(name));
    return safeStorage.isEncryptionAvailable() ? safeStorage.decryptString(data) : data.toString();
  } catch { return ""; }
}
const account = () => loadJSON("account.json", {});
const signedIn = () => process.env.RELAY_SKIP_LOGIN === "1" || Boolean(readSecret("session.bin"));

// ---------- agent sidecar ----------
// Windows builds ship the official Python runtime plus Relay's scripts instead of
// frozen binaries (resources/py and resources/relay).
function bundled(script) {
  const py = path.join(process.resourcesPath, "py", "python.exe");
  return app.isPackaged && fs.existsSync(py)
    ? [py, ["-E", "-s", path.join(process.resourcesPath, "relay", script)]] : null;
}

function agentCommand() {
  const win = bundled(path.join("agent", "relay_agent.py"));
  if (win) return win;
  if (app.isPackaged) {
    const exe = process.platform === "win32" ? "relay-agent.exe" : "relay-agent";
    return [path.join(process.resourcesPath, "agent", exe), []];
  }
  const py = process.env.RELAY_PYTHON || (process.platform === "win32" ? "python" : "python3");
  return [py, [path.join(__dirname, "..", "agent", "relay_agent.py")]];
}

function startAgent() {
  stopAgent();
  const [cmd, args] = agentCommand();
  const key = readSecret("gemini.bin") || process.env.GEMINI_API_KEY || "";
  const proc = spawn(cmd, args, {
    env: {
      ...process.env,
      GEMINI_API_KEY: key,
      RELAY_MODE: settings.mode,
      RELAY_UI_PID: String(process.pid),
      RELAY_HOST_CAPTURE: "1",
    },
    stdio: ["pipe", "pipe", "pipe"], windowsHide: true,
  });
  agent = proc;
  readline.createInterface({ input: proc.stdout }).on("line", (line) => {
    if (agent !== proc) return;
    let event;
    try { event = JSON.parse(line); } catch { return; }
    onAgentEvent(event);
  });
  readline.createInterface({ input: proc.stderr }).on("line", (line) => {
    if (agent !== proc) return;
    console.error("[relay-agent]", line);
  });
  proc.on("error", (err) => {
    if (agent !== proc) return;
    agent = null;
    setRunning(false);
    onAgentEvent({ type: "error", text: `Agent failed to start: ${err.message}` });
  });
  proc.on("exit", (code) => {
    if (agent !== proc) return;
    agent = null;
    setRunning(false);
    if (code && code !== 0) onAgentEvent({ type: "error", text: `Agent exited unexpectedly (${code}).` });
  });
}
function stopAgent() {
  const prev = agent;
  agent = null;
  if (prev) { try { prev.kill(); } catch {} }
}
function toAgent(message) {
  if (!agent || agent.killed || !agent.stdin?.writable) startAgent();
  try { agent?.stdin?.write(JSON.stringify(message) + "\n"); }
  catch (err) { onAgentEvent({ type: "error", text: `Could not reach agent: ${err.message}` }); }
}

async function captureScreen(width = 960, quality = 55) {
  try {
    const { size } = screen.getPrimaryDisplay();
    const w = Math.max(320, Math.min(1920, Number(width) || 960));
    const h = Math.max(180, Math.round((w * size.height) / size.width));
    const sources = await desktopCapturer.getSources({
      types: ["screen"],
      thumbnailSize: { width: w, height: h },
    });
    const thumb = sources[0]?.thumbnail;
    if (!thumb || thumb.isEmpty()) return "";
    return thumb.toJPEG(Math.max(30, Math.min(95, Number(quality) || 55))).toString("base64");
  } catch {
    return "";
  }
}

function clearOverlay() {
  hasDrawings = false;
  layer?.webContents.send("agent", { type: "overlay", op: "clear" });
  if (!running) {
    globalShortcut.unregister("CommandOrControl+Shift+X");
    layer?.hide();
  }
}

function onAgentEvent(event) {
  if (event.type === "capture") {
    captureScreen(event.width, event.quality).then((data) => {
      toAgent({ cmd: "captured", id: event.id, data });
    });
    return;
  }
  if (event.type === "overlay") {
    if (event.op === "clear") {
      clearOverlay();
    } else if (event.op === "draw") {
      hasDrawings = true;
      showLayer();
      layer?.webContents.send("agent", event);
      if (!running) globalShortcut.register("CommandOrControl+Shift+X", clearOverlay);
    }
    bar?.webContents.send("agent", event);
    return;
  }
  if (event.type === "start") setRunning(true);
  if (["done", "error", "stopped"].includes(event.type)) setRunning(false);
  bar?.webContents.send("agent", event);
  if (["start", "action", "done", "error", "stopped"].includes(event.type)) layer?.webContents.send("agent", event);
}

// ---------- stop controls while the agent has the mouse ----------
function setRunning(on) {
  if (running === on) return;
  running = on;
  const stop = () => { toAgent({ cmd: "stop" }); clearOverlay(); };
  // While the agent drives the mouse, the bar must never swallow its clicks: it turns
  // click-through and dims (Esc / Ctrl+Shift+X still stop the run).
  bar?.setIgnoreMouseEvents(on, { forward: true });
  if (process.platform !== "linux") bar?.setOpacity(on ? 0.6 : 1);  // Linux compositors draw opacity as a black box
  if (on) {
    bar?.blur();
    showLayer();
    globalShortcut.register("Escape", stop);
    globalShortcut.register("CommandOrControl+Shift+X", stop);
  } else {
    globalShortcut.unregister("Escape");
    globalShortcut.unregister("CommandOrControl+Shift+X");
    if (hasDrawings) {
      globalShortcut.register("CommandOrControl+Shift+X", clearOverlay);
    } else {
      setTimeout(() => { if (!running && !hasDrawings) layer?.hide(); }, 1000);
    }
  }
}

// ---------- windows ----------
function glass(win) {
  // Real blur of whatever is behind the window where the OS supports it.
  if (process.platform === "darwin") win.setVibrancy("hud");
  if (process.platform === "win32") win.setBackgroundMaterial?.("acrylic");
}

let barBottom = null; // keeps the pill anchored when the panel grows upward
function placeBar(height) {
  const area = screen.getPrimaryDisplay().workArea;
  const b = bar.getBounds();
  if (barBottom === null) {
    barBottom = area.y + area.height - 14;
    b.x = Math.round(area.x + (area.width - BAR_W) / 2);
  } else {
    barBottom = b.y + b.height;
  }
  bar.setResizable(true);
  bar.setBounds({ x: b.x, y: barBottom - height, width: BAR_W, height });
  bar.setResizable(false);
}

function createBar() {
  bar = new BrowserWindow({
    width: BAR_W, height: BAR_H, frame: false, transparent: true, resizable: false,
    thickFrame: false, maximizable: false, fullscreenable: false,
    alwaysOnTop: true, skipTaskbar: false, hasShadow: false, show: false,
    backgroundColor: "#00000000", title: "Relay", icon: path.join(__dirname, "icon.ico"),
    webPreferences: { preload: path.join(__dirname, "preload.js"), contextIsolation: true, sandbox: true },
  });
  bar.setAlwaysOnTop(true, "floating");
  // Keep the bar out of the agent's screenshots so it never covers what the model sees.
  if (process.platform !== "linux") bar.setContentProtection(true);
  bar.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  // On Windows, setBackgroundMaterial("acrylic") paints a square backdrop outside rounded corners;
  // keep true per-pixel transparency on Windows and use native vibrancy on macOS.
  if (process.platform === "darwin") bar.setVibrancy("hud");
  placeBar(BAR_H);
  bar.loadFile(path.join(__dirname, "bar.html"));
  bar.once("ready-to-show", () => bar.show());
  bar.on("closed", () => app.quit());
}

function createLayer() {
  const { bounds } = screen.getPrimaryDisplay();
  const win32 = process.platform === "win32";
  layer = new BrowserWindow({
    x: bounds.x,
    y: bounds.y,
    width: bounds.width,
    // On Windows, a transparent window at exact monitor bounds triggers DWM fullscreen black-backing.
    height: win32 ? bounds.height - 1 : bounds.height,
    frame: false, transparent: true, focusable: false, resizable: false,
    thickFrame: false, fullscreenable: false,
    alwaysOnTop: true, skipTaskbar: true, hasShadow: false, show: false,
    backgroundColor: "#00000000", enableLargerThanScreen: !win32,
    webPreferences: { preload: path.join(__dirname, "preload.js"), contextIsolation: true, sandbox: true },
  });
  layer.setIgnoreMouseEvents(true);          // clicks pass straight through
  layer.setAlwaysOnTop(true, "screen-saver");
  // Never set contentProtection on Windows: DWM WDA_MONITOR turns the fullscreen overlay into a
  // solid black rectangle in mss/BitBlt screenshots, blinding the agent.
  // Keeps the glow and ghost cursor out of the agent's own screenshots (macOS, Windows 10 2004+).
  if (process.platform !== "linux") layer.setContentProtection(true);
  layer.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  layer.loadFile(path.join(__dirname, "screen.html"));
}
function showLayer() {
  if (!layer || layer.isDestroyed()) return;
  if (!layer.isVisible()) layer.showInactive();
  layer.setIgnoreMouseEvents(true);
}

async function openLab() {
  if (lab && !lab.isDestroyed()) return lab.focus();
  if (!labServer) {
    labPort = await freePort();
    const packaged = app.isPackaged;
    const exe = process.platform === "win32" ? "relay-server.exe" : "relay-server";
    const win = bundled("server.py");
    const cmd = win ? win[0] : packaged ? path.join(process.resourcesPath, "server", exe)
      : (process.env.RELAY_PYTHON || (process.platform === "win32" ? "python" : "python3"));
    const args = win ? win[1] : packaged ? [] : [path.join(__dirname, "..", "server.py")];
    const key = readSecret("gemini.bin") || process.env.GEMINI_API_KEY || "";
    labServer = spawn(cmd, args, {
      env: { ...process.env, GEMINI_API_KEY: key, RELAY_HOST: "127.0.0.1", RELAY_PORT: String(labPort), RELAY_DESKTOP: "0" },
      cwd: win ? path.join(process.resourcesPath, "relay") : undefined,
      stdio: "ignore", windowsHide: true,
    });
    await waitFor(labPort);
  }
  lab = new BrowserWindow({
    width: 1120, height: 780, frame: false, transparent: process.platform !== "win32",
    backgroundColor: process.platform === "win32" ? "#0b0d14" : "#00000000",
    icon: path.join(__dirname, "icon.ico"),
    webPreferences: { preload: path.join(__dirname, "preload.js"), contextIsolation: true, sandbox: true },
  });
  glass(lab);
  lab.loadURL(`http://127.0.0.1:${labPort}/`);
}

function freePort() {
  return new Promise((resolve) => {
    const s = net.createServer().listen(0, "127.0.0.1", () => {
      const { port } = s.address(); s.close(() => resolve(port));
    });
  });
}
function waitFor(port, tries = 80) {
  return new Promise((resolve, reject) => {
    const attempt = (n) => http.get({ host: "127.0.0.1", port, path: "/config" }, (r) => { r.resume(); resolve(); })
      .on("error", () => (n ? setTimeout(() => attempt(n - 1), 250) : reject(new Error("Lab did not start"))));
    attempt(tries);
  });
}

// ---------- sign-in through the website (loopback redirect) ----------
function signIn() {
  return new Promise((resolve) => {
    const state = crypto.randomBytes(16).toString("hex");
    const server = http.createServer((req, res) => {
      if (req.method !== "POST" || !req.url.startsWith("/cb")) { res.writeHead(404).end(); return; }
      let body = "";
      req.on("data", (c) => { body += c; if (body.length > 20000) req.destroy(); });
      req.on("end", () => {
        const form = new URLSearchParams(body);
        const ok = form.get("state") === state && form.get("refresh_token");
        res.writeHead(200, { "Content-Type": "text/html" }).end(
          `<body style="font:16px system-ui;background:#0b0d14;color:#fff;display:grid;place-items:center;height:90vh">` +
          (ok ? "Signed in. You can close this tab and go back to Relay." : "Sign-in failed. Try again from Relay.") + "</body>");
        server.close();
        if (!ok) return resolve(false);
        saveSecret("session.bin", form.get("refresh_token"));
        saveJSON("account.json", { email: form.get("email") || "", name: form.get("name") || "", photo: form.get("photo") || "" });
        bar?.webContents.send("account", { signedIn: true, ...account() });
        bar?.show();
        resolve(true);
      });
    });
    server.listen(0, "127.0.0.1", () => {
      const { port } = server.address();
      const redirect = `http://127.0.0.1:${port}/cb`;
      shell.openExternal(`${BACKEND}/login?redirect=${encodeURIComponent(redirect)}&state=${state}`);
    });
    setTimeout(() => { server.close(); resolve(false); }, 10 * 60 * 1000);
  });
}

// ---------- screen recording ----------
let recordingPath = null;
ipcMain.handle("record:source", async () => {
  const sources = await desktopCapturer.getSources({ types: ["screen"] });
  const dir = path.join(app.getPath("videos") || os.homedir(), "Relay");
  fs.mkdirSync(dir, { recursive: true });
  recordingPath = path.join(dir, `Relay-${new Date().toISOString().replace(/[:.]/g, "-")}.webm`);
  return sources[0]?.id;
});
ipcMain.handle("record:save", (_e, bytes) => {
  if (!recordingPath) return null;
  fs.writeFileSync(recordingPath, Buffer.from(bytes));
  const saved = recordingPath; recordingPath = null;
  return saved;
});

// ---------- IPC from the bar ----------
ipcMain.on("run", (_e, goal) => toAgent({ cmd: "run", goal: String(goal).slice(0, 2000), mode: settings.mode }));
ipcMain.on("stop", () => toAgent({ cmd: "stop" }));
ipcMain.on("confirm", (_e, ok) => toAgent({ cmd: "confirm", ok: Boolean(ok) }));
ipcMain.on("voice", (_e, on) => toAgent({ cmd: on ? "voice_start" : "voice_stop" }));
ipcMain.on("audio", (_e, data) => toAgent({ cmd: "audio", data }));
ipcMain.on("say", (_e, text) => toAgent({ cmd: "voice_text", text: String(text).slice(0, 2000) }));
ipcMain.on("panel", (_e, open) => { panelOpen = Boolean(open); placeBar(panelOpen ? PANEL_H : BAR_H); });
ipcMain.on("lab", () => openLab());
ipcMain.on("hide", () => { clearOverlay(); bar.minimize(); });
ipcMain.on("quit", () => app.quit());
ipcMain.handle("state", () => ({
  hasKey: Boolean(readSecret("gemini.bin") || process.env.GEMINI_API_KEY),
  signedIn: signedIn(), account: account(), mode: settings.mode, hotkey: settings.hotkey,
  platform: process.platform, backend: BACKEND,
}));
ipcMain.handle("setKey", (_e, key) => {
  saveSecret("gemini.bin", String(key || "").trim());
  startAgent();
  if (labServer) { labServer.kill(); labServer = null; }
  return true;
});
ipcMain.handle("setMode", (_e, mode) => {
  settings.mode = mode === "smart" ? "smart" : "fast"; saveJSON("settings.json", settings); startAgent(); return settings.mode;
});
ipcMain.handle("signIn", () => signIn());
ipcMain.handle("signOut", () => { saveSecret("session.bin", ""); saveJSON("account.json", {}); return true; });
ipcMain.on("openExternal", (_e, url) => { if (/^https:\/\//.test(url)) shell.openExternal(url); });

const sender = (e) => BrowserWindow.fromWebContents(e.sender);
ipcMain.on("win:minimize", (e) => sender(e)?.minimize());
ipcMain.on("win:close", (e) => sender(e)?.close());
ipcMain.handle("win:isPinned", (e) => sender(e)?.isAlwaysOnTop() ?? false);
ipcMain.handle("win:togglePin", (e) => { const w = sender(e); w.setAlwaysOnTop(!w.isAlwaysOnTop(), "floating"); return w.isAlwaysOnTop(); });

// ---------- lifecycle ----------
if (process.platform === "linux") app.commandLine.appendSwitch("enable-transparent-visuals");
app.whenReady().then(() => {
  session.defaultSession.setPermissionRequestHandler((_wc, permission, cb) =>
    cb(["media", "display-capture"].includes(permission)));
  startAgent();
  createBar();
  createLayer();
  globalShortcut.register(settings.hotkey, () => {
    bar.show(); bar.focus(); bar.webContents.send("hotkey");
  });
});
app.on("will-quit", () => { globalShortcut.unregisterAll(); stopAgent(); labServer?.kill(); });
app.on("window-all-closed", () => app.quit());
