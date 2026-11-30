/**
 * Strip redundant <nick> wire wrappers from room message bodies.
 * Run: node tests/test_strip_nick_prefix.js
 */
"use strict";

function stripAuthorNickPrefix(text, nick) {
  var body = String(text || "");
  if (!body) return body;
  var m = body.match(/^<([^>\r\n]{1,40})>\s+/);
  if (!m) return body;
  var inner = String(m[1] || "").trim();
  var label = String(nick || "").trim();
  if (!inner) return body;
  if (!label) {
    if (/^[A-Za-z0-9_\-\[\]\\`^{}|.]+$/.test(inner)) {
      return body.slice(m[0].length);
    }
    return body;
  }
  var a = inner.toLowerCase();
  var b = label.toLowerCase();
  if (a === b || a.split("_")[0] === b.split("_")[0]) {
    return body.slice(m[0].length);
  }
  return body;
}

function assert(cond, msg) {
  if (!cond) throw new Error(msg || "assert failed");
}

assert(
  stripAuthorNickPrefix(
    "<clevertree-si> SI ask: What would change this claim?",
    "clevertree-si"
  ) === "SI ask: What would change this claim?",
  "strip matching si nick"
);
assert(
  stripAuthorNickPrefix("<Alice> hello", "alice") === "hello",
  "case-insensitive"
);
assert(
  stripAuthorNickPrefix("<bob> hello", "alice") === "<bob> hello",
  "keep other nick quotes"
);
assert(
  stripAuthorNickPrefix("no prefix", "alice") === "no prefix",
  "plain text"
);

console.log("test_strip_nick_prefix: ok");
