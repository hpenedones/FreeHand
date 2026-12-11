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

// buildArgs wires the resolved identity on darwin and omits mac flags on other platforms.
const darwinArgs = devApp.buildArgs({
  platform: "darwin",
  env: {},
  argv: ["--arm64"],
  resolveBuilder: () => "/fake/builder.js",
  run: withCert,
});
assert.deepEqual(darwinArgs, [
  "/fake/builder.js",
  "--dir",
  "--config.extraMetadata.freehandDevelopment=true",
  "--config.mac.identity=Freehand Local Dev",
  "--config.mac.notarize=false",
  "--config.mac.hardenedRuntime=false",
  "--arm64",
]);

const linuxArgs = devApp.buildArgs({
  platform: "linux",
  env: {},
  argv: [],
  resolveBuilder: () => "/fake/builder.js",
  run: spy,
});
assert.deepEqual(linuxArgs, [
  "/fake/builder.js",
  "--dir",
  "--config.extraMetadata.freehandDevelopment=true",
]);
assert.equal(called, false);

process.stdout.write("ok\n");
