const { contextBridge, ipcRenderer } = require("electron");

// The only things the page may ask the shell to do.
contextBridge.exposeInMainWorld("relayShell", {
  minimize: () => ipcRenderer.send("win:minimize"),
  close: () => ipcRenderer.send("win:close"),
  togglePin: () => ipcRenderer.invoke("win:togglePin"),
  isPinned: () => ipcRenderer.invoke("win:isPinned"),
});
