// Global quick-capture floating bar (Option+Shift+Space on macOS): starts a new Freehand session from any app without
// switching away from the current window, optionally attaching a screenshot.
const { execFile: defaultExecFile } = require("node:child_process");
const crypto = require("node:crypto");
const defaultFs = require("node:fs");
const defaultOs = require("node:os");
const path = require("node:path");

const SHORTCUT = "Alt+Shift+Space";
const WIDTH = 620;
const MIN_HEIGHT = 176;
const MAX_HEIGHT = 360;
const MAX_IMAGE_BYTES = 4 * 1024 * 1024;
const SHRINK_THRESHOLD_BYTES = 3_500_000;

function computeBounds(screen, height = MIN_HEIGHT) {
  const clamped = Math.max(MIN_HEIGHT, Math.min(MAX_HEIGHT, Math.round(Number(height) || MIN_HEIGHT)));
  const point = screen.getCursorScreenPoint();
  const area = screen.getDisplayNearestPoint(point).workArea;
  const x = Math.round(area.x + (area.width - WIDTH) / 2);
  const topOffset = Math.min(120, Math.round(area.height * 0.14));
  const y = Math.round(Math.max(area.y + 12, Math.min(area.y + topOffset, area.y + area.height - clamped - 12)));
  return { x, y, width: WIDTH, height: clamped };
}

function extractProjects(state) {
  const seen = new Set();
  const list = [];
  const raw = Array.isArray(state?.projects) ? state.projects : [];
  for (const item of raw) {
    if (!item || typeof item.path !== "string" || !item.path || seen.has(item.path)) continue;
    seen.add(item.path);
    list.push({ path: item.path, name: String(item.name || path.basename(item.path) || item.path) });
  }
  list.push({ path: null, name: "No project" });
  return list;
}

function resolveInitialProject(projects, lastProject) {
  if (lastProject === null) return null;
  if (typeof lastProject === "string" && projects.some((p) => p.path === lastProject)) return lastProject;
  const first = projects.find((p) => p.path !== null);
  return first ? first.path : null;
}

function buildSessionPayload(project) {
  if (typeof project === "string" && project.trim()) return { cwd: project };
  return { no_project: true };
}

function buildMessagePayload(text, screenshot) {
  const payload = { text: String(text || "") };
  if (screenshot && typeof screenshot.data === "string" && screenshot.data.length > 0) {
    payload.images = [{ name: String(screenshot.name || "screenshot.png"), data: screenshot.data }];
  }
  return payload;
}

async function captureScreen({
  execFile = defaultExecFile,
  fs = defaultFs,
  os = defaultOs,
  nativeImage = null,
  platform = process.platform,
} = {}) {
  if (platform !== "darwin") {
    throw new Error("Screen capture is only supported on macOS.");
  }
  const id = crypto.randomBytes(6).toString("hex");
  const tmpFile = path.join(os.tmpdir(), `freehand-capture-${id}.png`);
  try {
    await new Promise((resolve, reject) => {
      execFile("screencapture", ["-i", "-x", tmpFile], { timeout: 120000 }, (error, _stdout, stderr) => {
        if (!error) { resolve(); return; }
        const detail = `${stderr || ""} ${error.message || ""}`.toLowerCase();
        if (/could not create image from (display|rect|window)/.test(detail)) {
          reject(new Error(
            "Screen Recording permission is required. Enable Freehand in System Settings → Privacy & Security → " +
            "Screen & System Audio Recording (if already enabled after an update, toggle it off and back on).",
          ));
          return;
        }
        reject(new Error(error.message || "Could not capture the screen."));
      });
    });
    let raw;
    try {
      raw = await fs.promises.readFile(tmpFile);
    } catch (error) {
      if (error && error.code === "ENOENT") return null;  // user pressed Esc to cancel selection
      throw error;
    }
    let bytes = raw;
    let name = "screenshot.png";
    let mimeType = "image/png";
    let thumbnail = "";
    const img = nativeImage ? nativeImage.createFromBuffer(raw) : null;
    if (bytes.length > SHRINK_THRESHOLD_BYTES && img && !img.isEmpty()) {
      const resized = img.resize({ width: 1920 });
      bytes = resized.toJPEG(85);
      name = "screenshot.jpg";
      mimeType = "image/jpeg";
      thumbnail = resized.resize({ width: 160 }).toDataURL();
    } else if (img && !img.isEmpty()) {
      thumbnail = img.resize({ width: 160 }).toDataURL();
    }
    if (bytes.length > MAX_IMAGE_BYTES) {
      throw new Error("Screenshot is larger than 4 MB.");
    }
    const data = bytes.toString("base64");
    if (!thumbnail) thumbnail = `data:${mimeType};base64,${data}`;
    return { name, data, thumbnail, mimeType };
  } finally {
    await fs.promises.unlink(tmpFile).catch(() => {});
  }
}

function createQuickCapture({
  BrowserWindow,
  screen,
  nativeTheme = null,
  globalShortcut = null,
  nativeImage = null,
  platform = process.platform,
  callService,
  readState = () => ({}),
  remember = () => {},
  onOpenSession = () => {},
  onNotify = () => {},
  takeScreenshot = () => captureScreen({ nativeImage, platform }),
  log = (...args) => console.warn(...args),
}) {
  let win = null;
  let ready = null;
  let height = MIN_HEIGHT;
  let capturing = false;
  let registered = false;

  const isDark = () => Boolean(nativeTheme?.shouldUseDarkColors);

  function syncTheme() {
    if (win && !win.isDestroyed()) win.webContents.send("capture-theme", isDark());
  }

  if (nativeTheme && typeof nativeTheme.on === "function") {
    nativeTheme.on("updated", syncTheme);
  }

  function ensureWindow() {
    if (win && !win.isDestroyed()) return ready;
    win = new BrowserWindow({
      width: WIDTH,
      height,
      show: false,
      frame: false,
      transparent: true,
      backgroundColor: "#00000000",
      hasShadow: false,
      resizable: false,
      movable: true,
      minimizable: false,
      maximizable: false,
      fullscreenable: false,
      skipTaskbar: true,
      alwaysOnTop: true,
      title: "Freehand Quick Capture",
      ...(platform === "darwin" ? { type: "panel" } : {}),
      webPreferences: {
        preload: path.join(__dirname, "capture-preload.js"),
        contextIsolation: true,
        nodeIntegration: false,
        sandbox: true,
      },
    });
    win.freehandCapture = true;
    if (win.setAlwaysOnTop) win.setAlwaysOnTop(true, "floating");
    if (win.setVisibleOnAllWorkspaces) {
      win.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true, skipTransformProcessType: true });
    }
    win.on("blur", () => {
      if (!capturing && win && !win.isDestroyed() && win.isVisible()) win.hide();
    });
    win.on("closed", () => { win = null; ready = null; });
    ready = new Promise((resolve) => win.webContents.once("did-finish-load", resolve));
    win.loadFile(path.join(__dirname, "capture.html"));
    return ready;
  }

  async function show() {
    await ensureWindow();
    if (!win || win.isDestroyed()) return;
    win.setBounds(computeBounds(screen, height));
    win.show();
    win.focus();
    win.webContents.send("capture-open", { dark: isDark() });
  }

  function hide() {
    if (win && !win.isDestroyed() && win.isVisible()) win.hide();
  }

  async function toggle() {
    if (win && !win.isDestroyed() && win.isVisible()) {
      win.hide();
      return;
    }
    await show();
  }

  function isFromCapture(sender) {
    return Boolean(win && !win.isDestroyed() && sender === win.webContents);
  }

  function assertFromCapture(sender) {
    if (!isFromCapture(sender)) throw new Error("Untrusted quick-capture request");
  }

  return {
    registerShortcut(accelerator = SHORTCUT) {
      if (!globalShortcut || typeof globalShortcut.register !== "function") return false;
      try {
        registered = Boolean(globalShortcut.register(accelerator, () => { void toggle(); }));
        if (!registered) log(`Quick Capture shortcut (${accelerator}) could not be registered.`);
        return registered;
      } catch (error) {
        log(`Quick Capture shortcut (${accelerator}) failed to register:`, error?.message || error);
        registered = false;
        return false;
      }
    },
    unregisterShortcut(accelerator = SHORTCUT) {
      if (!globalShortcut) return;
      try {
        if (registered && typeof globalShortcut.unregister === "function") {
          globalShortcut.unregister(accelerator);
        }
      } catch {
        // app is quitting
      }
      registered = false;
    },
    show,
    hide,
    toggle,
    async handleLoad(sender) {
      assertFromCapture(sender);
      let projects = [{ path: null, name: "No project" }];
      let error = "";
      try {
        const state = await callService("/api/state");
        projects = extractProjects(state);
      } catch (failure) {
        error = failure?.message || "Local service is not ready.";
      }
      const saved = readState() || {};
      const initialProject = resolveInitialProject(
        projects,
        Object.prototype.hasOwnProperty.call(saved, "captureProject") ? saved.captureProject : undefined,
      );
      return {
        projects,
        project: initialProject,
        openWindow: Boolean(saved.captureOpenWindow),
        dark: isDark(),
        canScreenshot: platform === "darwin",
        error,
      };
    },
    async handleScreenshot(sender) {
      assertFromCapture(sender);
      capturing = true;
      const wasVisible = Boolean(win && !win.isDestroyed() && win.isVisible());
      // Hide the bar briefly so the screenshot captures the screen behind it rather than the bar itself.
      if (wasVisible) win.hide();
      try {
        return await takeScreenshot();
      } finally {
        if (wasVisible && win && !win.isDestroyed()) {
          win.show();
          win.focus();
        }
        capturing = false;
      }
    },
    async handleSubmit(sender, payload) {
      assertFromCapture(sender);
      const text = String(payload?.text || "").trim();
      const screenshot = payload?.screenshot && payload.screenshot.data ? payload.screenshot : null;
      if (!text && !screenshot) throw new Error("Enter a prompt or attach a screenshot.");
      const project = typeof payload?.project === "string" && payload.project.trim() ? payload.project : null;
      const openWindow = Boolean(payload?.openWindow);
      remember({ captureProject: project, captureOpenWindow: openWindow });
      const created = await callService("/api/sessions", buildSessionPayload(project));
      const id = String(created?.id || "");
      if (!id) throw new Error("The local service did not return a session ID.");
      await callService(`/api/sessions/${encodeURIComponent(id)}/message`, buildMessagePayload(text, screenshot));
      hide();
      if (openWindow) {
        onOpenSession(id);
      } else {
        onNotify({
          title: "Session started",
          body: text.slice(0, 160) || "Screenshot sent to Freehand",
          id,
          ok: true,
          dark: isDark(),
        });
      }
      return { ok: true, id };
    },
    handleHide(sender) {
      if (isFromCapture(sender)) hide();
    },
    handleResize(sender, nextHeight) {
      if (!isFromCapture(sender)) return;
      height = Math.max(MIN_HEIGHT, Math.min(MAX_HEIGHT, Math.round(Number(nextHeight) || MIN_HEIGHT)));
      if (win && !win.isDestroyed()) {
        const current = win.getBounds ? win.getBounds() : computeBounds(screen, height);
        win.setBounds({ x: current.x, y: current.y, width: WIDTH, height });
      }
    },
    close() {
      if (nativeTheme && typeof nativeTheme.removeListener === "function") {
        nativeTheme.removeListener("updated", syncTheme);
      }
      if (win && !win.isDestroyed()) win.destroy();
    },
    get window() { return win; },
    get isRegistered() { return registered; },
  };
}

module.exports = {
  SHORTCUT,
  WIDTH,
  MIN_HEIGHT,
  MAX_HEIGHT,
  computeBounds,
  extractProjects,
  resolveInitialProject,
  buildSessionPayload,
  buildMessagePayload,
  captureScreen,
  createQuickCapture,
};
