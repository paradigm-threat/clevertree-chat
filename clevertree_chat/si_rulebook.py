"""Public projection of the operator-configured Relay SI catalog rulebook."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

SCHEMA = "relay.si-rulebook.v1"
DEFAULT_CATALOG = "/opt/relay/src/relay-master/catalog/mcp-services.json"
TOOL = "get_si_rulebook"


def _rulebook_path() -> Path:
    explicit = os.environ.get("RELAY_SI_RULEBOOK_PATH")
    if explicit:
        return Path(explicit)
    registry = Path(os.environ.get("RELAY_MCP_REGISTRY_PATH", DEFAULT_CATALOG))
    return registry.with_name("si-rulebook.json")


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _rules(value: object) -> bool:
    return isinstance(value, list) and bool(value) and all(_text(rule) for rule in value)


def _profile(value: object) -> bool:
    return isinstance(value, dict) and _text(value.get("policy")) and _rules(value.get("rules"))


def get_si_rulebook(*, product: str | None = None) -> dict:
    if product is not None and (
        not isinstance(product, str) or len(product) > 64
        or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", product)
    ):
        return {"ok": False, "error": "invalid_product"}
    try:
        with _rulebook_path().open(encoding="utf-8") as source:
            raw = source.read(65537)
        if len(raw) > 65536:
            return {"ok": False, "error": "si_rulebook_unavailable"}
        data = json.loads(raw)
    except (OSError, ValueError):
        return {"ok": False, "error": "si_rulebook_unavailable"}
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        return {"ok": False, "error": "si_rulebook_unavailable"}
    revision, common, profiles = (data.get(key) for key in ("revision", "common", "products"))
    if type(revision) is not int or revision < 1 or not _rules(common) or not isinstance(profiles, dict) or not profiles:
        return {"ok": False, "error": "si_rulebook_unavailable"}
    if any(not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", key) or not _profile(row)
           for key, row in profiles.items()):
        return {"ok": False, "error": "si_rulebook_unavailable"}
    base = {"ok": True, "schema": SCHEMA, "revision": revision, "common": common}
    if product is None:
        return {**base, "products": sorted(profiles)}
    if product not in profiles:
        return {"ok": False, "error": "unknown_product"}
    selected = profiles[product]
    return {**base, "product": product, "profile": {"policy": selected["policy"], "rules": selected["rules"]}}
