#!/usr/bin/env python3
"""Local Gemini smoke tests (text + optional image). Not wired into the chat host.

Usage (from repo root):
  export $(grep -E '^GEMINI_API_KEY=' .env.local | xargs)   # or set in shell
  .venv-gemini/bin/python scripts/gemini_smoke.py
  .venv-gemini/bin/python scripts/gemini_smoke.py --image
"""

from __future__ import annotations

import argparse
import base64
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "var" / "gemini-smoke"


def _load_dotenv_local() -> None:
    path = ROOT / ".env.local"
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def main() -> int:
    parser = argparse.ArgumentParser(description="Gemini local smoke (text / image)")
    parser.add_argument(
        "--image",
        action="store_true",
        help="Also run Nano Banana image generation (writes PNG under var/gemini-smoke/)",
    )
    parser.add_argument(
        "--text-model",
        default=os.environ.get("GEMINI_TEXT_MODEL", "gemini-3.5-flash-lite"),
        help="Text model id (default: gemini-3.5-flash-lite)",
    )
    parser.add_argument(
        "--image-model",
        default=os.environ.get("GEMINI_IMAGE_MODEL", "gemini-nano-banana-2.1"),
        help="Image model id (default: gemini-nano-banana-2.1; needs paid tier — free quota is 0)",
    )
    args = parser.parse_args()

    _load_dotenv_local()
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        print(
            "Missing GEMINI_API_KEY. Copy the key from AI Studio, then:\n"
            "  printf 'GEMINI_API_KEY=%s\\n' 'YOUR_KEY' >> .env.local\n"
            "(file is gitignored via .env*)",
            file=sys.stderr,
        )
        return 1

    from google import genai

    client = genai.Client(api_key=api_key)

    print(f"text model: {args.text_model}")
    response = client.models.generate_content(
        model=args.text_model,
        contents="In one short sentence: what is Clevertree Chat?",
    )
    text = (getattr(response, "text", None) or "").strip() or str(response)
    print("text OK:", text[:400])

    if not args.image:
        print("skip image (pass --image to generate)")
        return 0

    print(f"image model: {args.image_model}")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    prompt = (
        "Simple flat icon of a leafy tree next to a chat bubble, "
        "teal and charcoal, clean vector style, no text"
    )
    img_response = client.models.generate_content(
        model=args.image_model,
        contents=prompt,
    )

    saved = 0
    parts = []
    cand = getattr(img_response, "candidates", None) or []
    for c in cand:
        content = getattr(c, "content", None)
        if content is None:
            continue
        parts.extend(getattr(content, "parts", None) or [])
    if not parts and hasattr(img_response, "parts"):
        parts = list(img_response.parts or [])

    for i, part in enumerate(parts):
        inline = getattr(part, "inline_data", None)
        if inline is None:
            continue
        data = getattr(inline, "data", None)
        mime = getattr(inline, "mime_type", "") or "image/png"
        if not data:
            continue
        raw = data if isinstance(data, (bytes, bytearray)) else base64.b64decode(data)
        ext = "png" if "png" in mime else "jpg" if "jpeg" in mime or "jpg" in mime else "bin"
        out = OUT_DIR / f"smoke-{i}.{ext}"
        out.write_bytes(raw)
        print(f"image OK: {out} ({len(raw)} bytes, {mime})")
        saved += 1

    if saved == 0:
        print("image call returned no inline image parts:", img_response, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
