const { contextBridge, ipcRenderer } = require("electron");

const on = (channel) => (cb) => ipcRenderer.on(channel, (_e, data) => cb(data));

// Bar and screen layer API. The page never sees the Gemini key or tokens.
contextBridge.exposeInMainWorld("relay", {
  state: () => ipcRenderer.invoke("state"),
  run: (goal) => ipcRenderer.send("run", goal),
  stop: () => ipcRenderer.send("stop"),
  confirm: (ok) => ipcRenderer.send("confirm", ok),
  voice: (on) => ipcRenderer.send("voice", on),
  audio: (b64) => ipcRenderer.send("audio", b64),
  say: (text) => ipcRenderer.send("say", text),
  panel: (open) => ipcRenderer.send("panel", open),
  lab: () => ipcRenderer.send("lab"),
  hide: () => ipcRenderer.send("hide"),
  quit: () => ipcRenderer.send("quit"),
  setKey: (key) => ipcRenderer.invoke("setKey", key),
  setMode: (mode) => ipcRenderer.invoke("setMode", mode),
  signIn: () => ipcRenderer.invoke("signIn"),
  signOut: () => ipcRenderer.invoke("signOut"),
  open: (url) => ipcRenderer.send("openExternal", url),
  recordSource: () => ipcRenderer.invoke("record:source"),
  recordSave: (bytes) => ipcRenderer.invoke("record:save", bytes),
  onAgent: on("agent"),
  onAccount: on("account"),
  onHotkey: on("hotkey"),
});

// Window controls used by the Lab dashboard (static/index.html).
contextBridge.exposeInMainWorld("relayShell", {
  minimize: () => ipcRenderer.send("win:minimize"),
  close: () => ipcRenderer.send("win:close"),
  togglePin: () => ipcRenderer.invoke("win:togglePin"),
  isPinned: () => ipcRenderer.invoke("win:isPinned"),
});
