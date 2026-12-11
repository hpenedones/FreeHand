"use strict";
// Unit and integration tests for the global Quick Capture floating bar; no GUI, live server, or model API.
const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const root = path.join(__dirname, "..", "desktop");
const captureMod = require(path.join(root, "capture.js"));

class FakeWindow extends EventEmitter {
  constructor(options = {}) {
    super();
    this.options = options;
    this.visible = false;
    this.focused = false;
    this.destroyed = false;
    this.bounds = { x: 0, y: 0, width: options.width || 0, height: options.height || 0 };
    this.sent = [];
    this.webContents = new EventEmitter();
    this.webContents.send = (...args) => this.sent.push(args);
    this.webContents.setWindowOpenHandler = () => {};
  }
  loadFile(file) {
    this.file = file;
    setImmediate(() => this.webContents.emit("did-finish-load"));
  }
  loadURL(url) { this.url = url; }
  isDestroyed() { return this.destroyed; }
  isVisible() { return this.visible; }
  isFocused() { return this.focused; }
  isMinimized() { return false; }
  show() { this.visible = true; }
  hide() {
    this.visible = false;
    if (this.focused) {
      this.focused = false;
      this.emit("blur");
    }
  }
  focus() { this.focused = true; this.emit("focus"); }
  destroy() { this.destroyed = true; this.visible = false; this.emit("closed"); }
  setBounds(bounds) { this.bounds = { ...bounds }; }
  getBounds() { return { ...this.bounds }; }
  setAlwaysOnTop(flag, level) { this.alwaysOnTop = [flag, level]; }
  setVisibleOnAllWorkspaces(visible, opts) { this.allWorkspaces = [visible, opts]; }
}

async function testPureHelpers() {
  const screen = {
    getCursorScreenPoint: () => ({ x: 2400, y: 100 }),
    getDisplayNearestPoint: () => ({ workArea: { x: 1440, y: 25, width: 2560, height: 1415 } }),
  };
  const bounds = captureMod.computeBounds(screen, 200);
  assert.equal(bounds.width, captureMod.WIDTH);
  assert.equal(bounds.height, 200);
  assert.equal(bounds.x, Math.round(1440 + (2560 - captureMod.WIDTH) / 2));
  assert.equal(bounds.y, 25 + 120);

  assert.equal(captureMod.computeBounds(screen, 20).height, captureMod.MIN_HEIGHT);
  assert.equal(captureMod.computeBounds(screen, 999).height, captureMod.MAX_HEIGHT);

  const projects = captureMod.extractProjects({
    projects: [
      { path: "/tmp/alpha", name: "alpha" },
      { path: "/tmp/alpha", name: "duplicate" },
      { path: "/tmp/beta" },
    ],
  });
  assert.deepEqual(projects, [
    { path: "/tmp/alpha", name: "alpha" },
    { path: "/tmp/beta", name: "beta" },
    { path: null, name: "No project" },
  ]);

  assert.equal(captureMod.resolveInitialProject(projects, "/tmp/beta"), "/tmp/beta");
  assert.equal(captureMod.resolveInitialProject(projects, null), null);
  assert.equal(captureMod.resolveInitialProject(projects, "/tmp/missing"), "/tmp/alpha");
  assert.equal(captureMod.resolveInitialProject([{ path: null, name: "No project" }], undefined), null);

  assert.deepEqual(captureMod.buildSessionPayload("/tmp/alpha"), { cwd: "/tmp/alpha" });
  assert.deepEqual(captureMod.buildSessionPayload(null), { no_project: true });
  assert.deepEqual(captureMod.buildSessionPayload(""), { no_project: true });

  assert.deepEqual(captureMod.buildMessagePayload("hello", null), { text: "hello" });
  assert.deepEqual(
    captureMod.buildMessagePayload("look", { name: "shot.png", data: "YWJj" }),
    { text: "look", images: [{ name: "shot.png", data: "YWJj" }] },
  );
}

async function testCaptureScreen() {
  await assert.rejects(
    captureMod.captureScreen({ platform: "linux" }),
    /only supported on macOS/,
  );

  const unlinked = [];
  const calls = [];
  const fakePng = Buffer.from("fake-png-bytes");
  const fakeNativeImage = {
    createFromBuffer: () => ({
      isEmpty: () => false,
      resize: ({ width }) => ({
        toDataURL: () => `data:image/png;base64,thumb-${width}`,
        toJPEG: () => Buffer.from("shrunk-jpeg"),
        resize: ({ width: w2 }) => ({ toDataURL: () => `data:image/png;base64,thumb-${w2}` }),
      }),
    }),
  };
  const shot = await captureMod.captureScreen({
    platform: "darwin",
    os: { tmpdir: () => "/tmp" },
    nativeImage: fakeNativeImage,
    execFile(cmd, args, _opts, cb) {
      calls.push([cmd, args]);
      cb(null);
    },
    fs: {
      promises: {
        readFile: async () => fakePng,
        unlink: async (file) => { unlinked.push(file); },
      },
    },
  });
  assert.equal(calls[0][0], "screencapture");
  assert.deepEqual(calls[0][1].slice(0, 2), ["-i", "-x"]);
  assert.equal(shot.name, "screenshot.png");
  assert.equal(shot.data, fakePng.toString("base64"));
  assert.equal(shot.thumbnail, "data:image/png;base64,thumb-160");
  assert.equal(unlinked.length, 1);

  // Oversized Retina screenshot is resized to JPEG automatically.
  const huge = Buffer.alloc(3_600_000, 1);
  const shrunk = await captureMod.captureScreen({
    platform: "darwin",
    os: { tmpdir: () => "/tmp" },
    nativeImage: fakeNativeImage,
    execFile(_cmd, _args, _opts, cb) { cb(null); },
    fs: { promises: { readFile: async () => huge, unlink: async () => {} } },
  });
  assert.equal(shrunk.name, "screenshot.jpg");
  assert.equal(shrunk.mimeType, "image/jpeg");
  assert.equal(shrunk.data, Buffer.from("shrunk-jpeg").toString("base64"));

  // Cancelling interactive selection (Esc -> no file written) returns null cleanly.
  const cancelled = await captureMod.captureScreen({
    platform: "darwin",
    os: { tmpdir: () => "/tmp" },
    execFile(_cmd, _args, _opts, cb) { cb(null); },
    fs: {
      promises: {
        readFile: async () => { const err = new Error("no file"); err.code = "ENOENT"; throw err; },
        unlink: async () => {},
      },
    },
  });
  assert.equal(cancelled, null);

  // Missing Screen Recording permission produces a friendly hint for display, rect, and window captures.
  for (const kind of ["display", "rect", "window"]) {
    await assert.rejects(
      captureMod.captureScreen({
        platform: "darwin",
        os: { tmpdir: () => "/tmp" },
        execFile(_cmd, _args, _opts, cb) { cb(new Error(`could not create image from ${kind}`)); },
        fs: { promises: { unlink: async () => {} } },
      }),
      /Screen Recording permission is required.*toggle it off and back on/,
    );
  }

  // Failed screencapture cleans up and rejects.
  let cleanedOnFail = false;
  await assert.rejects(
    captureMod.captureScreen({
      platform: "darwin",
      os: { tmpdir: () => "/tmp" },
      execFile(_cmd, _args, _opts, cb) { cb(new Error("permission denied")); },
      fs: { promises: { unlink: async () => { cleanedOnFail = true; } } },
    }),
    /permission denied/,
  );
  assert.equal(cleanedOnFail, true);
}

async function testQuickCaptureLifecycle() {
  const nativeTheme = new EventEmitter();
  nativeTheme.shouldUseDarkColors = true;

  const registered = new Map();
  const unregistered = [];
  const globalShortcut = {
    register(accel, cb) { registered.set(accel, cb); return true; },
    unregister(accel) { unregistered.push(accel); registered.delete(accel); },
  };
  const screen = {
    getCursorScreenPoint: () => ({ x: 100, y: 100 }),
    getDisplayNearestPoint: () => ({ workArea: { x: 0, y: 25, width: 1440, height: 875 } }),
  };

  let stateStore = { captureProject: "/tmp/beta", captureOpenWindow: false };
  const apiCalls = [];
  const opened = [];
  const notified = [];
  const logs = [];
  let shotVisibleDuringCapture = null;

  const qc = captureMod.createQuickCapture({
    BrowserWindow: FakeWindow,
    screen,
    nativeTheme,
    globalShortcut,
    platform: "darwin",
    callService: async (route, body) => {
      apiCalls.push([route, body]);
      if (route === "/api/state") return { projects: [{ path: "/tmp/alpha", name: "alpha" }, { path: "/tmp/beta" }] };
      if (route === "/api/sessions") return { id: "sess-123" };
      if (route === "/api/sessions/sess-123/message") return { result: "started" };
      throw new Error(`Unexpected route: ${route}`);
    },
    readState: () => stateStore,
    remember: (patch) => { stateStore = { ...stateStore, ...patch }; },
    onOpenSession: (id) => opened.push(id),
    onNotify: (note) => notified.push(note),
    takeScreenshot: async () => {
      shotVisibleDuringCapture = qc.window.isVisible();
      return { name: "screenshot.png", data: "c2hvdA==", thumbnail: "data:image/png;base64,c2hvdA==" };
    },
    log: (...args) => logs.push(args.join(" ")),
  });

  // Register and unregister shortcut.
  assert.equal(qc.registerShortcut(), true);
  assert.equal(qc.isRegistered, true);
  assert.ok(registered.has("Alt+Shift+Space"));

  // Trigger shortcut -> opens window on macOS as floating panel.
  await qc.toggle();
  assert.ok(qc.window);
  assert.equal(qc.window.options.frame, false);
  assert.equal(qc.window.options.alwaysOnTop, true);
  assert.equal(qc.window.options.type, "panel");
  assert.equal(qc.window.isVisible(), true);
  assert.deepEqual(qc.window.sent.at(-1), ["capture-open", { dark: true }]);

  // Theme updates propagate.
  nativeTheme.shouldUseDarkColors = false;
  nativeTheme.emit("updated");
  assert.deepEqual(qc.window.sent.at(-1), ["capture-theme", false]);

  // Untrusted sender is rejected.
  await assert.rejects(qc.handleLoad({}), /Untrusted/);
  await assert.rejects(qc.handleSubmit({}, { text: "hi" }), /Untrusted/);

  // Load returns projects + remembered project.
  const loaded = await qc.handleLoad(qc.window.webContents);
  assert.equal(loaded.project, "/tmp/beta");
  assert.equal(loaded.openWindow, false);
  assert.equal(loaded.canScreenshot, true);
  assert.equal(loaded.projects.length, 3);

  // Screenshot hides bar during capture, then restores & focuses it.
  const shot = await qc.handleScreenshot(qc.window.webContents);
  assert.equal(shotVisibleDuringCapture, false);
  assert.equal(qc.window.isVisible(), true);
  assert.equal(qc.window.isFocused(), true);
  assert.equal(shot.data, "c2hvdA==");

  // Submit in background (openWindow: false) notifies instead of focusing main window.
  await qc.handleSubmit(qc.window.webContents, {
    text: "Fix this bug",
    project: "/tmp/alpha",
    openWindow: false,
    screenshot: shot,
  });
  assert.equal(qc.window.isVisible(), false);
  assert.deepEqual(apiCalls.slice(-2), [
    ["/api/sessions", { cwd: "/tmp/alpha" }],
    [
      "/api/sessions/sess-123/message",
      { text: "Fix this bug", images: [{ name: "screenshot.png", data: "c2hvdA==" }] },
    ],
  ]);
  assert.equal(opened.length, 0);
  assert.equal(notified.length, 1);
  assert.equal(notified[0].id, "sess-123");
  assert.equal(stateStore.captureProject, "/tmp/alpha");

  // Submit with No project and openWindow: true opens main window on the new session.
  await qc.show();
  await qc.handleSubmit(qc.window.webContents, {
    text: "Quick question",
    project: null,
    openWindow: true,
    screenshot: null,
  });
  assert.deepEqual(apiCalls.slice(-2), [
    ["/api/sessions", { no_project: true }],
    ["/api/sessions/sess-123/message", { text: "Quick question" }],
  ]);
  assert.deepEqual(opened, ["sess-123"]);
  assert.equal(stateStore.captureProject, null);
  assert.equal(stateStore.captureOpenWindow, true);

  // Blur hides the bar when open.
  await qc.show();
  assert.equal(qc.window.isVisible(), true);
  qc.window.emit("blur");
  assert.equal(qc.window.isVisible(), false);

  // Empty prompt without screenshot is rejected.
  await assert.rejects(
    qc.handleSubmit(qc.window.webContents, { text: "   ", project: null, openWindow: false }),
    /Enter a prompt/,
  );

  // Unregister & close cleanly.
  qc.unregisterShortcut();
  assert.deepEqual(unregistered, ["Alt+Shift+Space"]);
  assert.equal(qc.isRegistered, false);
  qc.close();
  assert.equal(qc.window, null);

  // Unavailable shortcut logs cleanly without crashing.
  const failing = captureMod.createQuickCapture({
    BrowserWindow: FakeWindow,
    screen,
    globalShortcut: { register() { return false; } },
    callService: async () => ({}),
    log: (...args) => logs.push(args.join(" ")),
  });
  assert.equal(failing.registerShortcut(), false);
  assert.ok(logs.some((msg) => msg.includes("Alt+Shift+Space")));
}

async function testPreloadAndMainIntegration() {
  // Verify preload bridge exports expected methods.
  let exposed = null;
  const preloadListeners = new Map();
  const invoked = [];
  const sent = [];
  vm.runInNewContext(fs.readFileSync(path.join(root, "capture-preload.js"), "utf8"), {
    require(name) {
      assert.equal(name, "electron");
      return {
        contextBridge: {
          exposeInMainWorld: (key, value) => {
            assert.equal(key, "freehandCapture");
            exposed = value;
          },
        },
        ipcRenderer: {
          on: (ch, fn) => preloadListeners.set(ch, fn),
          invoke: (ch, ...args) => { invoked.push([ch, ...args]); return Promise.resolve({}); },
          send: (ch, ...args) => sent.push([ch, ...args]),
        },
      };
    },
  });
  assert.ok(exposed);
  await exposed.load();
  await exposed.screenshot();
  await exposed.submit({ text: "hi" });
  exposed.hide();
  exposed.resize(210);
  assert.deepEqual(invoked, [["capture-load"], ["capture-screenshot"], ["capture-submit", { text: "hi" }]]);
  assert.deepEqual(sent, [["capture-hide"], ["capture-resize", 210]]);

  // Verify main.js registers Alt+Shift+Space on ready, exposes Quick Capture menu item, and unregisters on will-quit.
  const appEvents = new Map();
  const registered = [];
  const unregistered = [];
  let menuTemplate = null;
  const handled = new Set();
  const listened = new Set();
  const app = {
    isPackaged: true,
    getPath: () => "/unused",
    requestSingleInstanceLock: () => true,
    on: (name, fn) => appEvents.set(name, fn),
    whenReady: () => ({ then: (fn) => { appEvents.set("ready", fn); } }),
    quit() {},
  };
  const context = vm.createContext({
    __dirname: root,
    URL,
    console,
    process: { env: {}, platform: "darwin" },
    require(name) {
      if (name === "electron") return {
        app,
        BrowserWindow: FakeWindow,
        Menu: { buildFromTemplate: (t) => (menuTemplate = t), setApplicationMenu() {} },
        dialog: { showMessageBox: async () => ({ response: 4 }) },
        globalShortcut: {
          register: (accel) => { registered.push(accel); return true; },
          unregister: (accel) => { unregistered.push(accel); },
        },
        ipcMain: {
          handle: (ch) => handled.add(ch),
          on: (ch) => listened.add(ch),
        },
        shell: {},
        nativeImage: {},
        nativeTheme: new EventEmitter(),
        screen: {
          getCursorScreenPoint: () => ({ x: 0, y: 0 }),
          getDisplayNearestPoint: () => ({ workArea: { x: 0, y: 0, width: 1440, height: 900 } }),
        },
      };
      if (name === "node:fs") return {
        readFileSync() { throw new Error("no state"); },
        accessSync() { throw new Error("missing"); },
      };
      if (name === "node:path" || name === "node:os") return require(name);
      if (name === "node:child_process") return { spawn() { throw new Error("no spawn"); } };
      if (name === "./package.json" || name === "./recovery") return {};
      if (name === "./notice") return { createNotices: () => ({ show() {}, clear() {}, close() {} }) };
      if (name === "./capture") return captureMod;
      throw new Error(`Unexpected dependency: ${name}`);
    },
  });
  vm.runInContext(fs.readFileSync(path.join(root, "main.js"), "utf8"), context, { timeout: 1000 });
  assert.ok(handled.has("capture-load"));
  assert.ok(handled.has("capture-screenshot"));
  assert.ok(handled.has("capture-submit"));
  assert.ok(listened.has("capture-hide"));
  assert.ok(listened.has("capture-resize"));

  await appEvents.get("ready")();
  assert.deepEqual(registered, ["Alt+Shift+Space"]);
  const windowMenu = menuTemplate.find((item) => item.label === "Window");
  assert.ok(windowMenu);
  const captureItem = windowMenu.submenu.find((item) => item.label === "Quick Capture");
  assert.ok(captureItem);
  assert.equal(captureItem.accelerator, "Alt+Shift+Space");

  appEvents.get("will-quit")();
  assert.deepEqual(unregistered, ["Alt+Shift+Space"]);
}

(async () => {
  await testPureHelpers();
  await testCaptureScreen();
  await testQuickCaptureLifecycle();
  await testPreloadAndMainIntegration();
  process.stdout.write("ok\n");
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
