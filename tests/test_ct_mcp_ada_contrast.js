/**
 * Static ADA guards for MCP SI widgets (ct-mail / ct-health / ct-mcp-auth)
 * in ct-builtins.js. Catches white-on-dark / bare #b00020 regressions
 * before Playwright/axe.
 */
const fs = require("fs");
const path = require("path");
const assert = require("assert");

const root = path.join(__dirname, "..");
const builtins = fs.readFileSync(
  path.join(root, "fronts/room/ct-builtins.js"),
  "utf8"
);
const darkTokens = fs.readFileSync(
  path.join(root, "fronts/room/themes/dark.css"),
  "utf8"
);

function relLum(hex) {
  const h = String(hex).replace("#", "");
  const rgb = [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16) / 255);
  const lin = rgb.map((c) =>
    c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  );
  return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2];
}

function contrast(a, b) {
  const L1 = relLum(a);
  const L2 = relLum(b);
  const hi = Math.max(L1, L2);
  const lo = Math.min(L1, L2);
  return (hi + 0.05) / (lo + 0.05);
}

// Extract the injected CSS string (STYLE_ID + CSS concat).
const cssMatch = builtins.match(
  /var STYLE_ID = "ct-builtins-style-v\d+";[\s\S]*?var CSS =[\s\S]*?;\s*\n\s*function ensureStyle/
);
assert.ok(cssMatch, "ct-builtins CSS blob expected");
const cssBlob = cssMatch[0];

// Forbidden: white surface buttons without explicit dark ink (was invisible on dark).
assert.ok(
  !/\.ct-mcp-actions button\{[^}]*background:var\(--surface,#fff\)/i.test(cssBlob) &&
    !/\.ct-mcp-actions button\{[^}]*background:#fff/i.test(cssBlob),
  "ct-mcp-actions button must not use background:#fff / --surface,#fff without theme tokens"
);

// Forbidden: bare crimson error without a light/warning surface.
assert.ok(
  !/\.ct-mcp-err\{color:#b00020/i.test(cssBlob),
  "ct-mcp-err must not use bare #b00020 (fails AA on dark paper)"
);

// Preferred: room tokens for card / meta / actions / error.
assert.ok(
  /\.room \.ct-mcp-card/.test(cssBlob) &&
    /background:var\(--paper/.test(cssBlob) &&
    /color:var\(--ink/.test(cssBlob),
  "ct-mcp-card should use --paper / --ink under .room"
);
assert.ok(
  /\.room \.ct-mcp-meta[\s\S]{0,120}color:var\(--muted/.test(cssBlob),
  "ct-mcp-meta should use --muted (no opacity wash)"
);
assert.ok(
  !/\.ct-mcp-meta\{[^}]*opacity:\s*\./i.test(cssBlob) &&
    !/\.ct-mcp-list \.from\{[^}]*opacity:\s*\./i.test(cssBlob),
  "ct-mcp meta/from must not wash contrast with opacity"
);
assert.ok(
  /color:var\(--amber/.test(cssBlob) && /background:var\(--amberbg/.test(cssBlob),
  "ct-mcp-err should use --amber on --amberbg"
);
assert.ok(
  /\.room \.ct-mcp-actions button[\s\S]{0,200}color:var\(--ink/.test(cssBlob) &&
    /\.room \.ct-mcp-actions button[\s\S]{0,200}background:var\(--green2/.test(
      cssBlob
    ),
  "ct-mcp-actions button should match room chips (ink on green2)"
);
assert.ok(
  /button\.primary[\s\S]{0,160}ct-action-ink/.test(cssBlob) &&
    /button\.primary[\s\S]{0,160}ct-action/.test(cssBlob),
  "primary MCP button should use --ct-action-ink on --ct-action"
);

// Documented AA pairs (same dark tokens as Send / Translate).
assert.ok(
  /--ct-action:\s*#a8d4b4/i.test(darkTokens),
  "dark --ct-action expected"
);
assert.ok(
  /--ct-action-ink:\s*#14291d/i.test(darkTokens),
  "dark --ct-action-ink expected"
);
assert.ok(
  /--ct-warning-ink:\s*#fff8e8/i.test(darkTokens),
  "dark --ct-warning-ink expected"
);
assert.ok(
  /--ct-warning-surface:\s*#5c3d12/i.test(darkTokens),
  "dark --ct-warning-surface expected"
);

const actionRatio = contrast("#14291d", "#a8d4b4");
assert.ok(
  actionRatio >= 4.5,
  `dark action ink/action contrast ${actionRatio.toFixed(2)} must be ≥ 4.5`
);

const errDarkRatio = contrast("#fff8e8", "#5c3d12");
assert.ok(
  errDarkRatio >= 4.5,
  `dark warning ink/surface contrast ${errDarkRatio.toFixed(2)} must be ≥ 4.5`
);

const errLightRatio = contrast("#79501d", "#f8edd6");
assert.ok(
  errLightRatio >= 4.5,
  `light amber/amberbg contrast ${errLightRatio.toFixed(2)} must be ≥ 4.5`
);

const chipRatio = contrast("#202d29", "#e8f0e9");
assert.ok(
  chipRatio >= 4.5,
  `light ink/green2 contrast ${chipRatio.toFixed(2)} must be ≥ 4.5`
);

// ct-mcp-auth must be allowlisted + styled with room tokens (Staff panel).
assert.ok(
  /"ct-mcp-auth"/.test(builtins) &&
    /ct-mcp-auth\|ct-map|ct-mcp-auth,ct-map|ct-mail,ct-mcp-auth/.test(builtins),
  "ct-mcp-auth should be in CT_TAGS / CT_TAG_RE"
);
assert.ok(
  /customElements\.define\("ct-mcp-auth"/.test(builtins),
  "ct-mcp-auth custom element must be defined"
);
assert.ok(
  /\.room \.ct-mcp-auth-code[\s\S]{0,160}color:var\(--green/.test(cssBlob),
  "ct-mcp-auth-code should use --green (readable on paper)"
);
assert.ok(
  /\.room \.ct-mcp-auth-empty[\s\S]{0,120}color:var\(--muted/.test(cssBlob),
  "ct-mcp-auth-empty should use --muted"
);

const staffPanel = fs.readFileSync(
  path.join(root, "fronts/room/si/staff/panel.md"),
  "utf8"
);
assert.ok(
  /<ct-mcp-auth>\s*<\/ct-mcp-auth>/.test(staffPanel),
  "#staff panel must embed <ct-mcp-auth>"
);

console.log("test_ct_mcp_ada_contrast.js: ok");
