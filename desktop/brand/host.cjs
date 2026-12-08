const fs = require("node:fs");
const path = require("node:path");

const iconUrl = "/releaseguard/icon.png";
const manifestUrl = "/releaseguard/manifest.webmanifest";
const stockLink = /<link\b(?=[^>]*\srel\s*=\s*(?:"(?:icon|shortcut icon|apple-touch-icon|manifest)"|'(?:icon|shortcut icon|apple-touch-icon|manifest)'))[^>]*>/gi;

function brandIndex(html) {
  return html.replace(stockLink, "").replace(/<\/head>/i,
    '<link rel="icon" type="image/png" sizes="256x256" href="' + iconUrl + '">' +
    '<link rel="manifest" href="' + manifestUrl + '"></head>');
}

exports.brandIndex = brandIndex;
exports.inject = ["workspaceRegistry", "webServer"];
exports.apply = async function apply(ctx, config) {
  const icon = fs.readFileSync(path.join(__dirname, "releaseguard.png"));
  const ico = fs.readFileSync(path.join(__dirname, "releaseguard.ico"));
  const manifest = JSON.stringify({
    id: "/",
    start_url: "/",
    scope: "/",
    name: "ReleaseGuard",
    short_name: "ReleaseGuard",
    display: "standalone",
    background_color: "#f4f2ec",
    theme_color: "#222a39",
    icons: [{src: iconUrl, sizes: "256x256", type: "image/png"}]
  });
  for (const [url, type, body] of [
    [iconUrl, "image/png", icon],
    ["/favicon.ico", "image/x-icon", ico],
    [manifestUrl, "application/manifest+json; charset=utf-8", manifest]
  ]) {
    ctx.effect(() => ctx.webServer.register({
      kind: "exact",
      path: url,
      handler(req, res) {
        res.writeHead(200, {"Content-Type": type, "Cache-Control": "no-cache"});
        res.end(req.method === "HEAD" ? undefined : body);
      }
    }));
  }
  ctx.effect(() => ctx.webServer.tapIndex(brandIndex));

  // Claim the native first-use workspace before the stock UI initializes one.
  await ctx.workspaceRegistry.initializeDefault(() => config.workspace);
  if (config.explicitWorkspace) await ctx.workspaceRegistry.create(config.workspace);
};
