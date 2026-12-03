# Channel context profiles

Per-channel knobs for how SI builds provider context (investigate, translate, media review).

**Resolution:** built-in defaults → host `var/clevertree-live/context-profiles/defaults.json` → per-topic `var/clevertree-live/context-profiles/<topic>.json`.

SI never auto-mints overrides. Ops edit host files; room Advanced → **SI context** can **preview** the assembled request (with real `message_ids` for translate) and open live traces that include **response** after the host worker runs.

## Defaults

```json
{
  "investigate": {
    "recent_lines": 30,
    "max_chars": 6000,
    "include_pin": true,
    "include_abuse_cues": true,
    "include_si_panel": false,
    "system_addendum": ""
  },
  "translate": {
    "recent_context": 5,
    "si_excerpt_chars": 400,
    "include_pin": true,
    "system_addendum": ""
  },
  "media_review": {
    "system_addendum": ""
  }
}
```

## Premium privacy stub

Mark a topic private so provider traces/previews redact:

```json
{
  "privacy": { "private": true }
}
```

Or set `CLEVERTREE_PRIVATE_TOPICS=secret-channel,other`. Public mesh channels stay `private: false`. The room hides **SI context** when `channel_info.privacy.private` is true.

## Related

- Traces: [`chat-host.md`](chat-host.md) (`action=provider_traces` / `provider_trace` / `preview_context`)
- Code: [`clevertree_chat/context_profile.py`](../clevertree_chat/context_profile.py), [`clevertree_chat/provider_trace.py`](../clevertree_chat/provider_trace.py)
