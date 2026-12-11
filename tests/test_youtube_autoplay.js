/**
 * ct-music YouTube handoff: /playlist?list= pages stall until tapped, so _playSource
 * opens /watch?list= instead (starts the first track).
 */
const assert = require("assert");
const path = require("path");

const b = require(path.join(__dirname, "../fronts/room/ct-builtins.js"));
const yt = b.ext && b.ext.youtubeAutoplayUrl;
assert.strictEqual(typeof yt, "function", "ct-builtins exports ext.youtubeAutoplayUrl");

assert.strictEqual(
  yt("https://music.youtube.com/playlist?list=PLdYCrt6hIRKaZUFPKC7JHDRRH0FcALzPe"),
  "https://music.youtube.com/watch?list=PLdYCrt6hIRKaZUFPKC7JHDRRH0FcALzPe",
  "YouTube Music playlist page → watch"
);
assert.strictEqual(
  yt("https://www.youtube.com/playlist/?list=PLx&si=abc#t"),
  "https://www.youtube.com/watch?list=PLx&si=abc#t",
  "other params and fragment kept"
);
assert.strictEqual(yt("http://m.youtube.com/playlist?index=3&list=PLx"), "http://m.youtube.com/watch?index=3&list=PLx");
assert.strictEqual(yt("https://youtube.com/playlist?list=PLx"), "https://youtube.com/watch?list=PLx");

for (const same of [
  "https://music.youtube.com/watch?v=abc&list=PLx",
  "https://music.youtube.com/playlist",
  "https://music.youtube.com/playlist?list=",
  "https://music.youtube.com/playlist?playlist=PLx",
  "https://www.youtube.com/playlists?list=PLx",
  "https://notyoutube.com/playlist?list=PLx",
  "https://youtu.be/abc?list=PLx",
  "https://clevos-music.b-cdn.net/playlists/casual.m3u",
  "",
]) {
  assert.strictEqual(yt(same), same, "unchanged: " + same);
}

console.log("test_youtube_autoplay: ok");
