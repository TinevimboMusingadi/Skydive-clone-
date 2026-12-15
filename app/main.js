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
const BAR_W = 780, BAR_H = 104, PANEL_H = 420;
const store = (name) => path.join(app.getPath("userData"), name);

let bar, layer, lab, agent, labServer, labPort, running = false, panelOpen = false;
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
function agentCommand() {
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
  agent = spawn(cmd, args, {
    env: { ...process.env, GEMINI_API_KEY: key, RELAY_MODE: settings.mode },
    stdio: ["pipe", "pipe", "inherit"], windowsHide: true,
  });
  readline.createInterface({ input: agent.stdout }).on("line", (line) => {
    let event;
    try { event = JSON.parse(line); } catch { return; }
    onAgentEvent(event);
  });
  agent.on("exit", () => { agent = null; setRunning(false); });
}
function stopAgent() { if (agent) { agent.kill(); agent = null; } }
function toAgent(message) { if (agent) agent.stdin.write(JSON.stringify(message) + "\n"); }

function onAgentEvent(event) {
  if (event.type === "start") setRunning(true);
  if (["done", "error", "stopped"].includes(event.type)) setRunning(false);
  bar?.webContents.send("agent", event);
  if (["start", "action", "done", "error", "stopped"].includes(event.type)) layer?.webContents.send("agent", event);
}

// ---------- stop controls while the agent has the mouse ----------
function setRunning(on) {
  if (running === on) return;
  running = on;
  const stop = () => toAgent({ cmd: "stop" });
  if (on) {
    showLayer();
    globalShortcut.register("Escape", stop);
    globalShortcut.register("CommandOrControl+Shift+X", stop);
  } else {
    globalShortcut.unregister("Escape");
    globalShortcut.unregister("CommandOrControl+Shift+X");
    setTimeout(() => { if (!running) layer?.hide(); }, 1600);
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
    barBottom = area.y + area.height - 16;
    b.x = Math.round(area.x + (area.width - BAR_W) / 2);
  } else {
    barBottom = b.y + b.height;
  }
  bar.setBounds({ x: b.x, y: barBottom - height, width: BAR_W, height });
}

function createBar() {
  bar = new BrowserWindow({
    width: BAR_W, height: BAR_H, frame: false, transparent: true, resizable: true, maximizable: false, fullscreenable: false,
    alwaysOnTop: true, skipTaskbar: false, hasShadow: false, show: false,
    backgroundColor: "#00000000", title: "Relay",
    webPreferences: { preload: path.join(__dirname, "preload.js"), contextIsolation: true, sandbox: true },
  });
  bar.setAlwaysOnTop(true, "floating");
  bar.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  glass(bar);
  placeBar(BAR_H);
  bar.loadFile(path.join(__dirname, "bar.html"));
  bar.once("ready-to-show", () => bar.show());
  bar.on("closed", () => app.quit());
}

function createLayer() {
  const { bounds } = screen.getPrimaryDisplay();
  layer = new BrowserWindow({
    ...bounds, frame: false, transparent: true, focusable: false, resizable: false,
    alwaysOnTop: true, skipTaskbar: true, hasShadow: false, show: false,
    backgroundColor: "#00000000", enableLargerThanScreen: true,
    webPreferences: { preload: path.join(__dirname, "preload.js"), contextIsolation: true, sandbox: true },
  });
  layer.setIgnoreMouseEvents(true);          // clicks pass straight through
  layer.setAlwaysOnTop(true, "screen-saver");
  layer.setContentProtection(true);          // invisible to the agent's screenshots (Windows/macOS)
  layer.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true });
  layer.loadFile(path.join(__dirname, "screen.html"));
}
function showLayer() { if (layer && !layer.isVisible()) layer.showInactive(); }

async function openLab() {
  if (lab && !lab.isDestroyed()) return lab.focus();
  if (!labServer) {
    labPort = await freePort();
    const packaged = app.isPackaged;
    const exe = process.platform === "win32" ? "relay-server.exe" : "relay-server";
    const cmd = packaged ? path.join(process.resourcesPath, "server", exe)
      : (process.env.RELAY_PYTHON || "python3");
    const args = packaged ? [] : [path.join(__dirname, "..", "server.py")];
    labServer = spawn(cmd, args, {
      env: { ...process.env, RELAY_HOST: "127.0.0.1", RELAY_PORT: String(labPort), RELAY_DESKTOP: "0" },
      stdio: "ignore", windowsHide: true,
    });
    await waitFor(labPort);
  }
  lab = new BrowserWindow({
    width: 1120, height: 780, frame: false, transparent: process.platform !== "win32",
    backgroundColor: process.platform === "win32" ? "#0b0d14" : "#00000000",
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
ipcMain.on("hide", () => bar.minimize());
ipcMain.on("quit", () => app.quit());
ipcMain.handle("state", () => ({
  hasKey: Boolean(readSecret("gemini.bin") || process.env.GEMINI_API_KEY),
  signedIn: signedIn(), account: account(), mode: settings.mode, hotkey: settings.hotkey,
  platform: process.platform, backend: BACKEND,
}));
ipcMain.handle("setKey", (_e, key) => { saveSecret("gemini.bin", String(key || "").trim()); startAgent(); return true; });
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
