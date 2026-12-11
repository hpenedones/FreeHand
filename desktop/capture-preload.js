// Preload bridge for the Quick Capture floating bar: only exposes the capture IPC channels.
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("freehandCapture", {
  onOpen: (listener) => ipcRenderer.on("capture-open", (_event, state) => listener(state)),
  onTheme: (listener) => ipcRenderer.on("capture-theme", (_event, dark) => listener(Boolean(dark))),
  load: () => ipcRenderer.invoke("capture-load"),
  screenshot: () => ipcRenderer.invoke("capture-screenshot"),
  submit: (payload) => ipcRenderer.invoke("capture-submit", payload),
  hide: () => ipcRenderer.send("capture-hide"),
  resize: (height) => ipcRenderer.send("capture-resize", Number(height) || 0),
});
