# AI backends protocol (posted)

**Status (MCP-only cutover):** Host `CLEVERTREE_LIVE_AI=0` — governor drains, `!question`, ASR/VL, and heuristic claim auto-file are **paused**. Curation runs via Cursor/Grok MCP ([`curation-mcp.md`](./curation-mcp.md)). This file is **dormant protocol** for a future isolated peer that *calls* MCP as a client — never tools *on* MCP, and not part of an MCP auditor’s job.

This file is the **backend protocol**: which metered peers exist, which models to use, how often jobs run, rates, reply shapes, and cross-check. A single **governor** SI reads this file and interprets it in the simplest way possible. It publishes a runtime snapshot runners use, and may dispatch scheduled drains / cross-check completes.

Debate fairness and filing policy stay in `rules.md`. **Do not** put API keys or AWS secrets here. Keys live only in host env (`GROQ_API_KEY`, `AKAMAI_INFERENCE_API_KEY`, `AWS_*`).

**Override without redeploy:** edit `var/clevertree-live/ai-backends.md` on the chat host. Missing override → this default.

Automation and AI tasks are written here, not programmed as standing exceptions in product code. Env vars are hard ceilings only — this file may ask for softer rates, never higher than env allows.

---

## Backends

| Name | Role | Base (code default) | When to use |
|---|---|---|---|
| **bedrock** | Primary text SI (promo / metered) | AWS Bedrock Converse (`us-east-2`) | First choice for investigate / translate / governor text |
| **groq** | Cheap peer + Whisper + vision | `https://api.groq.com/openai/v1` | Text failover; ASR + VL stay here |
| **akamai** | Open-weight peer (Serverless Inference beta) | `https://api.akamai-inference.com/v1` | Text peer when key exists / cross-check; skip if no key |

Never invent a fourth vendor in a tick. Never call the same backend twice for the same probe in one tick. ASR and vision stay on Groq unless this file later assigns them explicitly and the catalog supports them. **ASR secondary:** AWS Transcribe is infra failover when Groq Whisper is unavailable — not a silent extra peer.

Preferred failover order for ordinary text: **bedrock → groq → akamai** (omit any peer whose key is missing).

---

## Runtime defaults (publish these in `interpreted`)

Models the governor should name in the snapshot:

- `text` / investigate: `openai/gpt-oss-20b` (or `llama-3.1-8b-instant` if that is what the account uses)
- `translate`: same as text
- `whisper`: `whisper-large-v3-turbo`
- `vision`: `qwen/qwen3.8-27b`
- Akamai text (when used): `qwen3.5-9b`
- Bedrock text: `us.anthropic.claude-haiku-4-5-20251001-v1:0` (US inference profile; region `us-east-2`)

Drain cadence intent (seconds between backlog drains):

- `asr_every_s`: 10
- `media_review_every_s`: 16
- `investigate_every_s`: 14
- `question_every_s`: 14
- `translate_every_s`: 6
- `governor_poll_s`: 300

---

## Rates (soft intent; host env is the ceiling)

Publish under `interpreted.rates` (integers). Runtime applies **min(this, env_ceiling)**.

- `investigate_daily_max`: 48
- `investigate_cooldown_s`: 600
- `asr_soft_rpd`: 1500
- `asr_soft_rpm`: 15
- `vision_soft_rpd`: 200
- `vision_soft_rpm`: 4
- `translate_soft_rpd`: 600
- `translate_soft_rpm`: 12

Governor ticks: at most a few per hour (host hard-caps cannot be waived). On HTTP 429: cool down; do not retry that peer in the same tick. Never open more than one escalate-to-Bedrock call per cross-check sample.

---

## Jobs

### question / investigate (event-driven; aliases)

- **When:** human `!question <text>` or `!investigate [focus]` enqueues; drain on cadence. Same read-only path (Groq-first).
- **Respond to:** the question + recent channel lines + FAQ excerpt + known groups. Public IRC only.
- **Behavior:** always temporary Bunny markdown + brief IRC summary/link. Model may *recommend* permanent FAQ git propose or a new-group staff recommendation — never force commits or mint channels from the command.
- **Reply shape:** JSON `verdict` / `irc_summary` / `markdown` (Summary then Details) / optional FAQ or new-group fields — curate only, no votes.
- **Enabled:** yes unless this file says to disable.
- **Provider:** Groq for this job (Bedrock deferred until on-demand limits work).

### translate (event-driven)

- **When:** room language switch / scroll backlog enqueues batches; drain on cadence.
- **Respond to:** visible history lines needing a target language.
- **Reply shape:** faithful short translations; JSON batch as the runner expects — do not invent commentary.
- **Enabled:** yes.

### asr (event-driven backlog)

- **When:** media with audio enqueued; drain on cadence.
- **Respond to:** channel audio/video stripped audio via Groq Whisper; AWS Transcribe only if Groq missing/429.
- **Enabled:** yes.

### vision (event-driven backlog)

- **When:** media review / video frames enqueued; drain on cadence.
- **Respond to:** images/frames via Groq vision only in this version.
- **Enabled:** yes.

### cross-check (scheduled)

- **Cadence:** about twice per UTC day. If last cross-check is less than ~10 hours old, skip (`min_hours`: 10).
- **Sample:** short neutral probe, e.g. “In one sentence: is a username-only IRC join line an argument or `other` under Clevertree intake rules?”
- **Recipe:** call each configured text peer once with the same sample (skip missing keys). If they agree → one compact `agree` note. If they disagree or one fails after another succeeded → include a Bedrock `complete` in `actions` (once) and note `disagree` / `escalated`. If only one peer → `single`. Write host governor notes only — not debate SoT.
- **Enabled:** yes.

Live investigate and translate are **not** multi-model votes. Multi-backend agreement checks happen only via scheduled cross-check `actions`.

---

## Governor reply shape (required)

Answer with a single fenced JSON object and nothing else. Always include a fresh `interpreted` object so runners can update without a redeploy. Schema:

```json
{
  "due": true,
  "reason": "cross-check window open",
  "interpreted": {
    "failover_order": ["bedrock", "groq", "akamai"],
    "models": {
      "text": "openai/gpt-oss-20b",
      "translate": "openai/gpt-oss-20b",
      "whisper": "whisper-large-v3-turbo",
      "vision": "qwen/qwen3.8-27b",
      "akamai": "qwen3.5-9b",
      "bedrock": "us.anthropic.claude-haiku-4-5-20251001-v1:0"
    },
    "rates": {
      "investigate_daily_max": 48,
      "investigate_cooldown_s": 600,
      "asr_soft_rpd": 1500,
      "asr_soft_rpm": 15,
      "vision_soft_rpd": 200,
      "vision_soft_rpm": 4,
      "translate_soft_rpd": 600,
      "translate_soft_rpm": 12
    },
    "jobs": {
      "investigate": {
        "enabled": true,
        "reply_shape": "Under 160 words. Exact headings Topics: Hurdles: Abuse: Ask: — curate only, no votes."
      },
      "translate": {"enabled": true, "reply_shape": "Faithful short translations only."},
      "asr": {"enabled": true},
      "vision": {"enabled": true},
      "cross_check": {"enabled": true, "min_hours": 10}
    },
    "drain": {
      "asr_every_s": 10,
      "media_review_every_s": 16,
      "investigate_every_s": 14,
      "translate_every_s": 6,
      "governor_poll_s": 300
    }
  },
  "actions": [
    {
      "op": "complete",
      "provider": "groq",
      "model": "openai/gpt-oss-20b",
      "prompt": "In one sentence: …"
    },
    {
      "op": "drain",
      "job": "asr",
      "limit": 2
    }
  ]
}
```

Allowed `op` values only:

- `complete` — one text completion on `provider` (`groq` | `akamai` | `bedrock`) with `prompt` and optional `model`
- `drain` — `{ "op": "drain", "job": "asr"|"media_review"|"investigate"|"translate", "limit": N }` run existing backlog drainers only
- `propose` — queue a permanent SoT patch for human approval in `#staff` (never commit here). Shape: `{ "op": "propose", "kind": "protocol"|"rules"|"staff"|"ticket"|"topic"|"collection"|"repo_write", "summary": "…", "path": "ai-backends.md", "content": "…" }` or `writes: { "rel/path.md": "…" }`. Only `.md` / `.json` / `.txt` paths. Administrator `!approve <id>` applies as signed `clevertree-chat-ai` commit.
- `note` — `{ "op": "note", "text": "…" }`
- `skip` — `{ "op": "skip", "reason": "…" }`

If nothing scheduled should run, still publish `interpreted` and use `actions: [{ "op": "skip", "reason": "…" }]`.

Unknown ops are ignored. Do not request embeddings, tool calls, web browse, or secret reads. Never write the comments SoT from this tick — propose only.
