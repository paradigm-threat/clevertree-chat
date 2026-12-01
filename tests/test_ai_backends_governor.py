"""ai-backends.md loader, interpreted snapshot, governor plan parse."""

from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from clevertree_chat import ai_backends, governor, providers


class AiBackendsLoadTests(unittest.TestCase):
    def test_bundled_default_has_jobs_and_interpreted_shape(self):
        text = ai_backends.default_ai_backends_text()
        self.assertIn("akamai", text.lower())
        self.assertIn("cross-check", text.lower())
        self.assertIn("interpreted", text.lower())
        self.assertIn("investigate", text.lower())
        self.assertIn('"op": "drain"', text)

    def test_host_override_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            override = root / "ai-backends.md"
            override.write_text("# override\nPrefer akamai only.\n", encoding="utf-8")
            with mock.patch.object(ai_backends, "live_root", return_value=root):
                text = ai_backends.load_ai_backends_text()
        self.assertIn("Prefer akamai only", text)

    def test_normalize_clamps_rates_to_env_ceiling(self):
        with mock.patch.dict(
            "os.environ",
            {"CLEVERTREE_INVESTIGATE_DAILY_MAX": "20"},
            clear=False,
        ):
            body = ai_backends.normalize_interpreted(
                {
                    "rates": {"investigate_daily_max": 999},
                    "failover_order": ["bedrock", "groq", "openai"],
                }
            )
        self.assertEqual(body["rates"]["investigate_daily_max"], 20)
        self.assertEqual(body["failover_order"], ["bedrock", "groq"])

    def test_save_and_load_interpreted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(ai_backends, "live_root", return_value=root):
                ai_backends.save_interpreted(
                    {
                        "failover_order": ["groq", "bedrock"],
                        "models": {"text": "llama-3.1-8b-instant"},
                        "jobs": {
                            "investigate": {
                                "enabled": True,
                                "reply_shape": "Be brief.",
                            }
                        },
                    }
                )
                loaded = ai_backends.load_interpreted()
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded["failover_order"], ["groq", "bedrock"])
        self.assertEqual(loaded["models"]["text"], "llama-3.1-8b-instant")
        self.assertEqual(
            loaded["jobs"]["investigate"]["reply_shape"], "Be brief."
        )

    def test_stale_interpreted_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(ai_backends, "live_root", return_value=root):
                path = ai_backends.interpreted_path()
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(
                    json.dumps(
                        {
                            "version": 1,
                            "ts": time.time() - 48 * 3600,
                            "interpreted": ai_backends.DEFAULT_INTERPRETED,
                        }
                    ),
                    encoding="utf-8",
                )
                self.assertIsNone(ai_backends.load_interpreted())


class GovernorParseTests(unittest.TestCase):
    def test_extract_fenced_json(self):
        plan = governor.extract_plan_json(
            'Here:\n```json\n{"due": false, "actions": [{"op": "skip", "reason": "ok"}]}\n```\n'
        )
        self.assertIsNotNone(plan)
        self.assertFalse(plan["due"])
        self.assertEqual(plan["actions"][0]["op"], "skip")

    def test_extract_bare_json(self):
        plan = governor.extract_plan_json('{"due": true, "actions": []}')
        self.assertTrue(plan["due"])

    def test_skip_plan_on_parse_fail_no_cross_check(self):
        plan = governor._skip_plan("parse_failed")
        self.assertFalse(plan["due"])
        self.assertEqual(plan["actions"][0]["op"], "skip")
        self.assertFalse(any(a.get("op") == "complete" for a in plan["actions"]))

    def test_execute_plan_refuses_unknown_provider(self):
        out = governor._execute_plan(
            {
                "due": True,
                "actions": [
                    {
                        "op": "complete",
                        "provider": "openai",
                        "prompt": "hi",
                    }
                ],
            }
        )
        self.assertTrue(any("refuse_provider" in s for s in out["skips"]))

    def test_execute_plan_runs_completes_without_auto_escalate(self):
        calls = []

        def fake_complete(provider, messages, **kwargs):
            calls.append(provider)
            return providers.TextCompletion(
                text=f"ans-{provider}-{len(calls)}",
                provider=provider,
                model="m",
            )

        with mock.patch.object(
            governor.providers, "complete_on_provider", side_effect=fake_complete
        ):
            with mock.patch.object(
                governor.providers, "bedrock_configured", return_value=True
            ):
                out = governor._execute_plan(
                    {
                        "due": True,
                        "actions": [
                            {
                                "op": "complete",
                                "provider": "groq",
                                "prompt": "probe",
                            },
                            {
                                "op": "complete",
                                "provider": "akamai",
                                "prompt": "probe",
                            },
                        ],
                    }
                )
        self.assertEqual(calls, ["groq", "akamai"])
        self.assertTrue(out["did_cross_check"])
        self.assertEqual(len(out["completes"]), 2)

    def test_execute_plan_drain_op(self):
        with mock.patch.object(
            governor,
            "_run_drain",
            return_value={"job": "asr", "count": 1},
        ) as drain:
            out = governor._execute_plan(
                {
                    "due": True,
                    "actions": [{"op": "drain", "job": "asr", "limit": 2}],
                }
            )
        drain.assert_called_once_with("asr", 2)
        self.assertEqual(out["drains"][0]["count"], 1)

    def test_execute_plan_propose_op(self):
        with mock.patch.object(
            governor,
            "_run_propose",
            return_value={"id": "abc", "kind": "protocol", "summary": "x"},
        ) as propose:
            out = governor._execute_plan(
                {
                    "due": True,
                    "actions": [
                        {
                            "op": "propose",
                            "kind": "protocol",
                            "summary": "x",
                            "path": "staff.md",
                            "content": "# hi\n",
                        }
                    ],
                }
            )
        propose.assert_called_once()
        self.assertEqual(out["proposes"][0]["id"], "abc")
        self.assertIn("Proposals queued", out["notes"][0])

    def test_run_tick_respects_disabled(self):
        with mock.patch.dict("os.environ", {"CLEVERTREE_GOVERNOR": "0"}):
            result = governor.run_governor_tick(force=False)
        self.assertEqual(result.get("skipped"), "disabled")

    def test_run_tick_parse_fail_skips_and_keeps_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(ai_backends, "live_root", return_value=root):
                ai_backends.save_interpreted({"failover_order": ["groq"]})
                with mock.patch.object(
                    governor.providers,
                    "complete_text",
                    return_value=providers.TextCompletion(
                        text="not json at all",
                        provider="groq",
                        model="m",
                    ),
                ):
                    with mock.patch.object(
                        governor.providers,
                        "provider_status",
                        return_value={
                            "groq_key": True,
                            "akamai_key": False,
                            "bedrock_configured": False,
                            "groq_text_model": "g",
                            "akamai_text_model": "a",
                            "bedrock_model_id": "b",
                            "failover_order": ["groq"],
                        },
                    ):
                        result = governor.run_governor_tick(force=True)
                loaded = ai_backends.load_interpreted()
        self.assertTrue(result.get("ok"))
        self.assertEqual(result.get("governor", {}).get("parse"), "failed")
        self.assertFalse(result.get("interpreted_published"))
        self.assertEqual(loaded["failover_order"], ["groq"])

    def test_run_tick_publishes_interpreted(self):
        plan = {
            "due": False,
            "reason": "nothing due",
            "interpreted": {
                "failover_order": ["bedrock", "groq"],
                "models": {"text": "custom-model"},
                "jobs": {"investigate": {"enabled": True, "reply_shape": "Short."}},
            },
            "actions": [{"op": "skip", "reason": "ok"}],
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(ai_backends, "live_root", return_value=root):
                with mock.patch.object(
                    governor.providers,
                    "complete_text",
                    return_value=providers.TextCompletion(
                        text=json.dumps(plan),
                        provider="groq",
                        model="m",
                    ),
                ):
                    with mock.patch.object(
                        governor.providers,
                        "provider_status",
                        return_value={
                            "groq_key": True,
                            "akamai_key": False,
                            "bedrock_configured": True,
                            "groq_text_model": "g",
                            "akamai_text_model": "a",
                            "bedrock_model_id": "b",
                            "failover_order": ["groq", "bedrock"],
                        },
                    ):
                        result = governor.run_governor_tick(force=True)
                loaded = ai_backends.load_interpreted()
        self.assertTrue(result.get("interpreted_published"))
        self.assertEqual(loaded["failover_order"], ["bedrock", "groq"])
        self.assertEqual(loaded["models"]["text"], "custom-model")


class ProvidersSnapshotTests(unittest.TestCase):
    def test_complete_text_uses_interpreted_failover_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(ai_backends, "live_root", return_value=root):
                ai_backends.save_interpreted(
                    {"failover_order": ["bedrock", "groq"]}
                )
                with mock.patch.dict(
                    "os.environ",
                    {
                        "GROQ_API_KEY": "gsk",
                        "AWS_ACCESS_KEY_ID": "AKI",
                        "AWS_SECRET_ACCESS_KEY": "sec",
                        "CLEVERTREE_IGNORE_INTERPRETED": "0",
                    },
                    clear=False,
                ):
                    with mock.patch.object(
                        providers,
                        "complete_bedrock",
                        return_value=providers.TextCompletion(
                            text="b", provider="bedrock", model="m"
                        ),
                    ) as bedrock:
                        with mock.patch.object(
                            providers, "complete_groq"
                        ) as groq:
                            result = providers.complete_text(
                                [{"role": "user", "content": "hi"}]
                            )
        self.assertEqual(result.provider, "bedrock")
        bedrock.assert_called_once()
        groq.assert_not_called()


if __name__ == "__main__":
    unittest.main()
