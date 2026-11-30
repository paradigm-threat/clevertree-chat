/**
 * Delete + re-upsert channel=pt rows into chat-edge history.sqlite from JSONL.
 * Run on pub1: node scripts/reindex_pt_history.mjs
 */
import { openHistoryDb, defaultDbPath } from "/opt/relay/chat/chat-edge/history-db.mjs";
import fs from "node:fs";
import path from "node:path";

const LOG_ROOT = process.env.CHAT_LOG_ROOT || "/opt/relay/chat/logs";
const DB_PATH = process.env.CHAT_HISTORY_DB || defaultDbPath(LOG_ROOT);
const dbWrap = openHistoryDb(DB_PATH);
const db = dbWrap.db;

const del = db.prepare(
  "DELETE FROM messages WHERE lower(replace(channel, '#', '')) = ?"
);
const info = del.run("pt");
console.log(JSON.stringify({ deleted: info.changes }));

const dir = path.join(LOG_ROOT, "pt");
let rows = 0;
let skipped = 0;
for (const f of fs.readdirSync(dir).filter((x) => x.endsWith(".jsonl")).sort()) {
  const raw = fs.readFileSync(path.join(dir, f), "utf8");
  for (const line of raw.split("\n")) {
    if (!line.trim()) continue;
    let obj;
    try {
      obj = JSON.parse(line);
    } catch {
      skipped += 1;
      continue;
    }
    if (!obj.id) obj.id = `${obj.ts || f}-${obj.nick || "x"}-${rows}`;
    if (!obj.channel) obj.channel = "pt";
    try {
      dbWrap.upsertMessage(obj);
      rows += 1;
    } catch (err) {
      skipped += 1;
      if (skipped < 5) console.warn("skip", err.message);
    }
  }
}
dbWrap.close();
console.log(JSON.stringify({ ok: true, upserted: rows, skipped, db: DB_PATH }));
