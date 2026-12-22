#!/usr/bin/env python3
"""Validate context/linkedin-draft.md against LinkedIn character limits and privacy rules.

Checks:
  - Headline <= 220 characters
  - About <= 2,600 characters
  - Each Experience / Project description block <= 2,000 characters
  - No secret/credential patterns
  - No leaked private GitHub repository URLs from workspace/repos/manifest.json

Stdlib-only Python 3.10+.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


LIMITS = {
    "headline": 220,
    "about": 2600,
    "entry_description": 2000,
}

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b")),
    ("Secret API key", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("AWS Access Key ID", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Private key header", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("Bearer token", re.compile(r"\bBearer\s+[A-Za-z0-9\-._~+/]{24,}=*\b")),
]


def parse_h2_sections(text: str) -> dict[str, str]:
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in text.splitlines():
        if line.startswith("## "):
            current = line[3:].strip().lower()
            sections.setdefault(current, [])
        elif current is not None:
            sections[current].append(line)
    return {k: "\n".join(v).strip() for k, v in sections.items()}


def parse_h3_blocks(section_text: str) -> list[tuple[str, str]]:
    blocks: list[tuple[str, list[str]]] = []
    for line in section_text.splitlines():
        if line.startswith("### "):
            blocks.append((line[4:].strip(), []))
        elif blocks:
            blocks[-1][1].append(line)
    return [(title, "\n".join(lines).strip()) for title, lines in blocks]


def load_private_repo_urls(manifest_path: Path) -> list[tuple[str, str]]:
    if not manifest_path.is_file():
        return []
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    out: list[tuple[str, str]] = []
    for repo in data.get("repositories", []):
        if repo.get("is_private") or repo.get("visibility") == "private":
            fn = repo.get("full_name", "")
            url = repo.get("url", f"https://github.com/{fn}")
            if fn:
                out.append((fn, url))
    return out


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Validate context/linkedin-draft.md for LinkedIn character limits and privacy."
    )
    parser.add_argument(
        "--draft",
        type=Path,
        default=Path("context/linkedin-draft.md"),
        help="Path to LinkedIn draft Markdown (default: context/linkedin-draft.md)",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("workspace/repos/manifest.json"),
        help="Optional GitHub manifest.json for private repo URL leak checks",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not args.draft.is_file():
        print(f"FAIL: {args.draft} does not exist.")
        return 1

    text = args.draft.read_text(encoding="utf-8", errors="replace")
    errors: list[str] = []
    info: list[str] = []

    sections = parse_h2_sections(text)

    if "headline" in sections:
        n = len(sections["headline"])
        info.append(f"Headline: {n}/{LIMITS['headline']} chars")
        if n > LIMITS["headline"]:
            errors.append(
                f"Headline exceeds LinkedIn limit ({n} > {LIMITS['headline']} chars)."
            )

    if "about" in sections:
        n = len(sections["about"])
        info.append(f"About: {n}/{LIMITS['about']} chars")
        if n > LIMITS["about"]:
            errors.append(
                f"About exceeds LinkedIn limit ({n} > {LIMITS['about']} chars)."
            )

    for sec_key in ("experience", "projects"):
        if sec_key in sections:
            for title, body in parse_h3_blocks(sections[sec_key]):
                n = len(body)
                info.append(f"{sec_key.capitalize()} — {title}: {n}/{LIMITS['entry_description']} chars")
                if n > LIMITS["entry_description"]:
                    errors.append(
                        f"{sec_key.capitalize()} entry '{title}' exceeds LinkedIn limit ({n} > {LIMITS['entry_description']} chars)."
                    )

    for label, pattern in SECRET_PATTERNS:
        if pattern.search(text):
            errors.append(f"Potential secret detected ({label}). Remove before posting.")

    text_lower = text.lower()
    for fn, url in load_private_repo_urls(args.manifest):
        if url.lower() in text_lower or f"github.com/{fn.lower()}" in text_lower:
            errors.append(
                f"Private GitHub repository URL detected (`{fn}`). Remove private repo URLs from LinkedIn drafts."
            )

    for line in info:
        print(f"  {line}")

    if errors:
        print("Errors:")
        for e in errors:
            print(f"  - {e}")
        return 1

    print(f"PASS: {args.draft} passed LinkedIn character limit and privacy checks.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
