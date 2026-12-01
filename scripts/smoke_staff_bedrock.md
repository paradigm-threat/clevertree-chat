# Live smoke (after pub1 resize + Bedrock quotas)

Unit coverage already lands in `tests/test_staff_approval.py` and governor propose tests. Run this on/against pub1 when the host is back and Bedrock TPD is non-zero.

1. Deploy / sync host code; set bot denylist without bare `clevertree`; optional git signing env (see `ops_register_clevertree_nick.md`).
2. `curl -sS 'https://api.clevertree.chat/api/chat?action=provider_status' | jq .failover_order,.bedrock_configured,.bedrock_model_id`
3. Text complete: expect `provider=bedrock` when quotas allow; else failover to groq with `failover=true`.
4. `action=drain_governor&force=1` — `interpreted.json` refreshes; notes may include proposes.
5. IRC as SASL `clevertree`: in `#staff`, `!approve` a queued id from a dry `!answer` or governor propose.
6. Confirm commit author `clevertree-chat-ai`, trailers `Approved-By` / `Approval-Id` / `Host`, and `git verify-commit` if signing is on.
7. Non-admin in `#staff` saying `!approve all` must not apply.
