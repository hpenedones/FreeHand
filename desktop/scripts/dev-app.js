// Local builds have no Developer ID team to match Electron's frameworks. Release builds stay hardened/notarized.
const { spawnSync } = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");

const DEFAULT_DEV_IDENTITY = "Freehand Local Dev";

function findValidIdentity(name, run = spawnSync) {
  const result = run("/usr/bin/security", ["find-identity", "-v", "-p", "codesigning"], {
    encoding: "utf8",
    timeout: 5000,
  });
  if (!result || result.error || result.status !== 0 || typeof result.stdout !== "string") return null;
  for (const line of result.stdout.split(/\r?\n/)) {
    const match = line.match(/"([^"]+)"\s*$/);
    if (match && match[1] === name) return name;
  }
  return null;
}

function resolveMacIdentity({ env = process.env, run = spawnSync } = {}) {
  const explicit = typeof env.FREEHAND_DEV_IDENTITY === "string" ? env.FREEHAND_DEV_IDENTITY.trim() : "";
  if (explicit) return explicit;
  // A persistent self-signed cert keeps the same designated requirement across rebuilds so macOS TCC preserves
  // Screen Recording and other permissions; ad-hoc signing ("-") pins the binary's CDHash and invalidates them.
  return findValidIdentity(DEFAULT_DEV_IDENTITY, run) || "-";
}

function buildArgs({
  platform = process.platform,
  argv = process.argv.slice(2),
  resolveBuilder = () => require.resolve("electron-builder/cli.js"),
} = {}) {
  const args = [resolveBuilder(), "--dir", "--config.extraMetadata.freehandDevelopment=true"];
  // Keep electron-builder on ad-hoc signing so @electron/osx-sign does not invoke `codesign --timestamp`
  // against Apple's timestamp server for every bundled Python .so/.dylib (~5 min). When a persistent dev
  // identity is installed, signBuiltApps() re-signs the top-level .app bundle with --timestamp=none (<1s).
  if (platform === "darwin") args.push("--config.mac.identity=-", "--config.mac.notarize=false",
    "--config.mac.hardenedRuntime=false");
  return [...args, ...argv];
}

function findBuiltApps(distDir = path.join(__dirname, "..", "dist"), fsMod = fs) {
  let entries;
  try {
    entries = fsMod.readdirSync(distDir, { withFileTypes: true });
  } catch {
    return [];
  }
  const apps = [];
  for (const entry of entries) {
    if (!entry.isDirectory() || !entry.name.startsWith("mac")) continue;
    const candidate = path.join(distDir, entry.name, "Freehand.app");
    if (fsMod.existsSync(candidate)) apps.push(candidate);
  }
  return apps;
}

function signBuiltApps(identity, { distDir, fsMod = fs, run = spawnSync } = {}) {
  if (!identity || identity === "-") return 0;
  const apps = findBuiltApps(distDir, fsMod);
  for (const appPath of apps) {
    const res = run("/usr/bin/codesign", ["--force", "--sign", identity, "--timestamp=none", appPath], {
      stdio: "inherit",
    });
    if (res.status !== 0) return res.status ?? 1;
  }
  return 0;
}

if (require.main === module) {
  const result = spawnSync(process.execPath, buildArgs(), { stdio: "inherit" });
  if (result.status !== 0) process.exit(result.status ?? 1);
  if (process.platform === "darwin") {
    const identity = resolveMacIdentity();
    process.exit(signBuiltApps(identity));
  }
  process.exit(0);
}

module.exports = {
  DEFAULT_DEV_IDENTITY,
  findValidIdentity,
  resolveMacIdentity,
  buildArgs,
  findBuiltApps,
  signBuiltApps,
};
