// Local builds have no Developer ID team to match Electron's frameworks. Release builds stay hardened/notarized.
const { spawnSync } = require("node:child_process");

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
  env = process.env,
  argv = process.argv.slice(2),
  resolveBuilder = () => require.resolve("electron-builder/cli.js"),
  run = spawnSync,
} = {}) {
  const args = [resolveBuilder(), "--dir", "--config.extraMetadata.freehandDevelopment=true"];
  if (platform === "darwin") {
    const identity = resolveMacIdentity({ env, run });
    args.push(`--config.mac.identity=${identity}`, "--config.mac.notarize=false",
      "--config.mac.hardenedRuntime=false");
  }
  return [...args, ...argv];
}

if (require.main === module) {
  const result = spawnSync(process.execPath, buildArgs(), { stdio: "inherit" });
  process.exit(result.status ?? 1);
}

module.exports = { DEFAULT_DEV_IDENTITY, findValidIdentity, resolveMacIdentity, buildArgs };
