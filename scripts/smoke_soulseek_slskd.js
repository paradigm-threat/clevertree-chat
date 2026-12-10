#!/usr/bin/env node
/**
 * Live Soulseek smoke against local slskd.
 *
 * Reads ~/.config/clevos/slskd.env (SLSKD_USERNAME / SLSKD_PASSWORD or SLSKD_API_KEY).
 * Never prints secrets.
 *
 * Usage:
 *   node scripts/smoke_soulseek_slskd.js
 *   SLSKD_BASE=http://127.0.0.1:5030 node scripts/smoke_soulseek_slskd.js
 */
"use strict";

const fs = require("fs");
const path = require("path");
const vm = require("vm");
const os = require("os");

const ENV_FILE = path.join(os.homedir(), ".config/clevos/slskd.env");
const BASE = (process.env.SLSKD_BASE || "http://127.0.0.1:5030").replace(/\/$/, "");
const ROOT = path.join(__dirname, "..");

function loadEnvFile(file) {
  const out = {};
  if (!fs.existsSync(file)) return out;
  for (const line of fs.readFileSync(file, "utf8").split(/\r?\n/)) {
    const t = line.trim();
    if (!t || t.startsWith("#") || !t.includes("=")) continue;
    const i = t.indexOf("=");
    const k = t.slice(0, i).trim();
    let v = t.slice(i + 1).trim();
    if (
      (v.startsWith('"') && v.endsWith('"')) ||
      (v.startsWith("'") && v.endsWith("'"))
    ) {
      v = v.slice(1, -1);
    }
    out[k] = v;
  }
  return out;
}

function loadAdapters() {
  const store = {};
  const sandbox = {
    console,
    URL,
    URLSearchParams,
    setTimeout,
    clearTimeout,
    fetch,
    AbortController,
    crypto,
    localStorage: {
      getItem: (k) => (k in store ? store[k] : null),
      setItem: (k, v) => {
        store[k] = String(v);
      },
      removeItem: (k) => {
        delete store[k];
      },
    },
    module: { exports: {} },
  };
  sandbox.globalThis = sandbox;
  sandbox.self = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(
    fs.readFileSync(path.join(ROOT, "fronts/room/known-servers.js"), "utf8"),
    sandbox
  );
  vm.runInContext(
    fs.readFileSync(path.join(ROOT, "fronts/room/soulseek-adapter.js"), "utf8"),
    sandbox
  );
  return sandbox;
}

async function main() {
  const env = Object.assign({}, loadEnvFile(ENV_FILE), process.env);
  const user = env.SLSKD_USERNAME || "";
  const pass = env.SLSKD_PASSWORD || "";
  const apiKey = env.SLSKD_API_KEY || "";
  if (!apiKey && !(user && pass)) {
    console.error("missing creds in", ENV_FILE, "(need SLSKD_API_KEY or USERNAME/PASSWORD)");
    process.exit(2);
  }

  const box = loadAdapters();
  const K = box.ClevertreeKnownServers;
  const S = box.ClevertreeSoulseekAdapter;
  const server = {
    id: "soulseek-local",
    label: "Soulseek local",
    apiBase: BASE,
    kind: "soulseek",
    auth: "soulseek",
  };
  K.upsertServer(server, { apiBase: "https://api.clevertree.chat" });

  console.log("base", BASE);
  let login;
  if (user && pass) {
    console.log("auth mode: session (web user set=%s)", !!user);
    login = await S.login(server, user, pass);
  } else {
    console.log("auth mode: api key");
    login = await S.login(server, "api", apiKey);
  }
  if (!login.ok) {
    console.error("login FAILED", login.error || login);
    process.exit(1);
  }
  console.log("login ok as", login.username || "(token)");

  const app = await S.application(server);
  const loggedIn = !!(app && app.server && app.server.isLoggedIn);
  const netUser = app && app.user && app.user.username;
  console.log("network loggedIn=%s username=%s", loggedIn, netUser || "?");
  if (!loggedIn) {
    console.error("slskd is up but not logged into Soulseek network");
    process.exit(1);
  }

  const rooms = await S.searchRooms(server, "blues");
  console.log(
    "rooms q=blues ok=%s count=%s sample=%s",
    rooms.ok,
    (rooms.rooms || []).length,
    (rooms.rooms || [])
      .slice(0, 5)
      .map((r) => r.title)
      .join(" | ")
  );
  if (!rooms.ok || !(rooms.rooms || []).length) {
    console.error("room list failed or empty for q=blues");
    process.exit(1);
  }

  const pick = (rooms.rooms.find((r) => /^#?blues$/i.test(r.title)) || rooms.rooms[0]).title;
  const joined = await S.joinRoom(server, pick);
  console.log("join", pick, "ok=" + !!joined.ok);
  if (!joined.ok) {
    console.error("join failed", joined);
    process.exit(1);
  }

  const users = await S.searchUsers(server, "");
  console.log("users in joined rooms count=%s", (users.users || []).length);

  const files = await S.searchFiles(server, "kind of blue");
  console.log(
    "files q='kind of blue' ok=%s count=%s first=%s",
    files.ok,
    (files.files || []).length,
    files.files && files.files[0]
      ? `${files.files[0].user} :: ${String(files.files[0].name).slice(0, 80)}`
      : "(none)"
  );
  if (!files.ok || !(files.files || []).length) {
    console.error("file search returned no results");
    process.exit(1);
  }

  console.log("smoke_soulseek_slskd: OK");
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
