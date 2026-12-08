const test = require("node:test");
const assert = require("node:assert/strict");
const {brandIndex} = require("../brand/host.cjs");

test("ReleaseGuard supplies the only favicon and manifest on first load", () => {
  const html = `<head><link rel="manifest" href="./manifest.webmanifest">
    <link rel="icon" href="./favicon-dark.svg" media="(prefers-color-scheme: dark)">
    <link rel="icon" href="./favicon.svg">
    <link rel="stylesheet" href="./style.css"></head><body></body>`;
  const result = brandIndex(html);
  assert.doesNotMatch(result, /href="\.\/favicon|href="\.\/manifest/);
  assert.match(result, /rel="icon"[^>]+href="\/releaseguard\/icon\.png"/);
  assert.match(result, /rel="manifest" href="\/releaseguard\/manifest\.webmanifest"/);
  assert.match(result, /rel="stylesheet" href="\.\/style\.css"/);
});
