"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");

const devApp = require(path.join(__dirname, "..", "desktop", "scripts", "dev-app.js"));

const withCert = () => ({
  status: 0,
  stdout: [
    '  1) AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA "Freehand Local Dev"',
    '     1 valid identities found',
  ].join("\n"),
});

const withoutCert = () => ({
  status: 0,
  stdout: "     0 valid identities found\n",
});

const failedSecurity = () => ({ status: 1, error: new Error("enoent"), stdout: "" });

// Auto-detects the trusted local dev certificate when present.
assert.equal(devApp.resolveMacIdentity({ env: {}, run: withCert }), "Freehand Local Dev");

// Falls back to ad-hoc signing ("-") when no local dev certificate is installed or security fails.
assert.equal(devApp.resolveMacIdentity({ env: {}, run: withoutCert }), "-");
assert.equal(devApp.resolveMacIdentity({ env: {}, run: failedSecurity }), "-");

// Explicit FREEHAND_DEV_IDENTITY overrides auto-detection (including opting back into "-").
let called = false;
const spy = () => { called = true; return withCert(); };
assert.equal(devApp.resolveMacIdentity({ env: { FREEHAND_DEV_IDENTITY: "Custom Dev" }, run: spy }), "Custom Dev");
assert.equal(devApp.resolveMacIdentity({ env: { FREEHAND_DEV_IDENTITY: "-" }, run: spy }), "-");
assert.equal(called, false);

// buildArgs keeps electron-builder on fast ad-hoc signing on darwin and omits mac flags on linux.
assert.deepEqual(
  devApp.buildArgs({ platform: "darwin", argv: ["--arm64"], resolveBuilder: () => "/fake/builder.js" }),
  [
    "/fake/builder.js",
    "--dir",
    "--config.extraMetadata.freehandDevelopment=true",
    "--config.mac.identity=-",
    "--config.mac.notarize=false",
    "--config.mac.hardenedRuntime=false",
    "--arm64",
  ],
);
assert.deepEqual(
  devApp.buildArgs({ platform: "linux", argv: [], resolveBuilder: () => "/fake/builder.js" }),
  ["/fake/builder.js", "--dir", "--config.extraMetadata.freehandDevelopment=true"],
);

// signBuiltApps re-signs mac*/Freehand.app bundles with --timestamp=none when a persistent identity is given.
const fakeFs = {
  readdirSync: () => [
    { name: "mac-arm64", isDirectory: () => true },
    { name: "linux-unpacked", isDirectory: () => true },
  ],
  existsSync: (p) => p === path.join("/fake/dist", "mac-arm64", "Freehand.app"),
};
const signCalls = [];
assert.equal(
  devApp.signBuiltApps("Freehand Local Dev", {
    distDir: "/fake/dist",
    fsMod: fakeFs,
    run: (cmd, args) => { signCalls.push([cmd, args]); return { status: 0 }; },
  }),
  0,
);
assert.deepEqual(signCalls, [[
  "/usr/bin/codesign",
  ["--force", "--sign", "Freehand Local Dev", "--timestamp=none", path.join("/fake/dist", "mac-arm64", "Freehand.app")],
]]);

// Ad-hoc identity ("-") is a no-op for signBuiltApps.
assert.equal(
  devApp.signBuiltApps("-", {
    distDir: "/fake/dist",
    fsMod: fakeFs,
    run: () => { throw new Error("should not run"); },
  }),
  0,
);

process.stdout.write("ok\n");
