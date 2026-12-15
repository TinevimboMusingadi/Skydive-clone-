// Floating glass window around the Relay Python server.
const { app, BrowserWindow, ipcMain, shell } = require("electron");
const { spawn } = require("child_process");
const path = require("path");
const http = require("http");
const net = require("net");

let server, win, port;

function freePort() {
  return new Promise((resolve, reject) => {
    const s = net.createServer().listen(0, "127.0.0.1", () => {
      const { port } = s.address();
      s.close(() => resolve(port));
    });
    s.on("error", reject);
  });
}

function serverCommand() {
  const env = { ...process.env, RELAY_HOST: "127.0.0.1", RELAY_PORT: String(port), RELAY_DESKTOP: process.env.RELAY_DESKTOP || "0" };
  if (app.isPackaged) {
    const exe = process.platform === "win32" ? "relay-server.exe" : "relay-server";
    return [path.join(process.resourcesPath, "server", exe), [], env];
  }
  // Dev: run from source. RELAY_PYTHON overrides the interpreter.
  const py = process.env.RELAY_PYTHON || (process.platform === "win32" ? "python" : "python3");
  return [py, [path.join(__dirname, "..", "server.py")], env];
}

function waitForServer(tries = 80) {
  return new Promise((resolve, reject) => {
    const attempt = (n) =>
      http
        .get({ host: "127.0.0.1", port, path: "/config" }, (res) => {
          res.resume();
          resolve();
        })
        .on("error", () => (n <= 0 ? reject(new Error("Relay server did not start")) : setTimeout(() => attempt(n - 1), 250)));
    attempt(tries);
  });
}

async function createWindow() {
  win = new BrowserWindow({
    width: 1120,
    height: 780,
    minWidth: 760,
    minHeight: 520,
    frame: false, // our glass header is the drag handle
    transparent: process.platform !== "win32", // Win11 acrylic below needs an opaque-capable window
    backgroundColor: process.platform === "win32" ? "#00000000" : undefined,
    hasShadow: true,
    roundedCorners: true,
    vibrancy: "under-window", // macOS: real blur of whatever is behind the window
    visualEffectState: "active",
    backgroundMaterial: "acrylic", // Windows 11: real blur behind the window
    webPreferences: { preload: path.join(__dirname, "preload.js"), contextIsolation: true, sandbox: true, nodeIntegration: false },
  });
  win.setAlwaysOnTop(true, "floating"); // floats over other apps; the pin button toggles it
  win.webContents.setWindowOpenHandler(({ url }) => {
    shell.openExternal(url);
    return { action: "deny" };
  });
  win.webContents.on("will-navigate", (e, url) => {
    if (!url.startsWith(`http://127.0.0.1:${port}`)) e.preventDefault();
  });
  await win.loadURL(`http://127.0.0.1:${port}/`);
}

ipcMain.on("win:minimize", () => win?.minimize());
ipcMain.on("win:close", () => win?.close());
ipcMain.handle("win:isPinned", () => win?.isAlwaysOnTop() ?? false);
ipcMain.handle("win:togglePin", () => {
  win.setAlwaysOnTop(!win.isAlwaysOnTop(), "floating");
  return win.isAlwaysOnTop();
});

app.whenReady().then(async () => {
  port = await freePort();
  const [cmd, args, env] = serverCommand();
  server = spawn(cmd, args, { env, stdio: "inherit", windowsHide: true });
  server.on("exit", (code) => {
    if (win && code) app.quit();
  });
  await waitForServer();
  await createWindow();
});

app.on("window-all-closed", () => app.quit());
app.on("before-quit", () => server?.kill());
