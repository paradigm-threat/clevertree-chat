#!/usr/bin/env node
"use strict";

require("../fronts/room/url-chips.js");
var C = globalThis.ClevertreeUrlChips;
var assert = require("assert");

function ok(raw) {
  var a = C.acceptUrlCandidate(raw);
  assert.ok(a, "expected accept: " + raw);
  return a;
}
function no(raw) {
  assert.strictEqual(C.acceptUrlCandidate(raw), null, "expected reject: " + raw);
}

ok("https://example.com");
ok("http://example.com/path?q=1");
ok("example.com/foo");
ok("www.blogger.com/post/123");
ok("example.com/");
no("example.com");
no("www.example.com");
no("foo.bar");
no("javascript:alert(1)");

var html = C.linkifyHtml("see https://blogger.com/post/1 and example.com please");
assert.ok(html.indexOf('data-kind="url"') >= 0, html);
assert.ok(html.indexOf("blogger.com") >= 0, html);
assert.ok(html.indexOf("example.com please") >= 0 || /example\.com(?!\/)/.test(html), html);
assert.ok(html.indexOf("https://blogger.com/post/1") >= 0 || html.indexOf("href=") >= 0, html);
// bare domain must remain text
assert.ok(!/ct-tag[^>]*>example\.com</.test(html), "bare domain linked: " + html);

var peeled = C.linkifyHtml("end https://x.com/y).");
assert.ok(peeled.indexOf(").</") < 0 || peeled.indexOf(").</a>") < 0, peeled);

console.log("test_url_chips: ok");
