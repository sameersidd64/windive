const { contextBridge, ipcRenderer } = require("electron");

// The only bridge between the pages and the desktop.
contextBridge.exposeInMainWorld("windive", {
  send: (message) => ipcRenderer.send("engine", message),
  window: (action, value) => ipcRenderer.send("window", action, value),
  source: () => ipcRenderer.invoke("source"),
  history: () => ipcRenderer.invoke("history"),
  on: (fn) => {
    const listener = (_event, message) => fn(message);
    ipcRenderer.on("event", listener);
    return () => ipcRenderer.removeListener("event", listener);
  },
});
