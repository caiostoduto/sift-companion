#!/usr/bin/env python3
"""Validate context/super-context.md for completeness and privacy safety.

Checks:
  1. File exists and has required Vela Super Context sections.
  2. No obvious unreplaced template placeholders remain.
  3. No obvious secret/credential patterns (API keys, private keys, tokens).
  4. No private GitHub repository URLs from workspace/repos/manifest.json leaked
     into context/super-context.md (unless explicitly allowed via --allow-private).

Stdlib-only Python 3.10+.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

REQUIRED_HEADINGS = (
    "## Profile & Positioning",
    "## Core Capabilities & Technical Matrix",
    "## Experience",
    "## Selected Projects & Open Source",
)

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("GitHub personal access token", re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b")),
    ("OpenAI/Stripe-style secret key", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("AWS Access Key ID", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Private key header", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("Bearer token", re.compile(r"\bBearer\s+[A-Za-z0-9\-._~+/]{24,}=*\b")),
]

PLACEHOLDER_PATTERN = re.compile(
    r"<(?:Full Name|Role Title|Company Name|Project Name|user)>"
)


def load_private_repo_urls(manifest_path: Path) -> list[tuple[str, str]]:
    if not manifest_path.is_file():
        return []
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    result: list[tuple[str, str]] = []
    for repo in data.get("repositories", []):
        if repo.get("is_private") or repo.get("visibility") == "private":
            full_name = repo.get("full_name", "")
            url = repo.get("url", f"https://github.com/{full_name}")
            if full_name:
                result.append((full_name, url))
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Validate context/super-context.md structure, secrets, and private repo redaction."
    )
    parser.add_argument(
        "--context",
        type=Path,
        default=Path("context/super-context.md"),
        help="Path to super-context.md (default: context/super-context.md)",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("workspace/repos/manifest.json"),
        help="Optional path to GitHub manifest.json for private URL leak checks",
    )
    parser.add_argument(
        "--allow-private",
        action="append",
        default=[],
        help="Private repo full_name (owner/repo) explicitly approved by user to appear",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    errors: list[str] = []
    warnings: list[str] = []

    if not args.context.is_file():
        print(f"FAIL: {args.context} does not exist yet.")
        return 1

    text = args.context.read_text(encoding="utf-8", errors="replace")
    if len(text.strip()) < 200:
        warnings.append(f"{args.context} is very short ({len(text.strip())} chars).")

    # 1. Required headings
    for heading in REQUIRED_HEADINGS:
        if heading not in text:
            warnings.append(f"Missing recommended section heading: `{heading}`")

    # 2. Unreplaced placeholders
    for match in PLACEHOLDER_PATTERN.finditer(text):
        errors.append(f"Unreplaced template placeholder found: {match.group(0)}")

    # 3. Secret patterns
    for label, pattern in SECRET_PATTERNS:
        if pattern.search(text):
            errors.append(f"Potential secret detected ({label}). Remove immediately.")

    # 4. Private repo URL leaks
    allowed = {item.lower() for item in args.allow_private}
    text_lower = text.lower()
    for full_name, url in load_private_repo_urls(args.manifest):
        if full_name.lower() in allowed:
            continue
        if url.lower() in text_lower or f"github.com/{full_name.lower()}" in text_lower:
            errors.append(
                f"Private repository URL leaked: `{full_name}`. "
                "Remove it or pass `--allow-private owner/repo` if user explicitly approved."
            )

    if warnings:
        print("Warnings:")
        for w in warnings:
            print(f"  - {w}")

    if errors:
        print("Errors:")
        for e in errors:
            print(f"  - {e}")
        return 1

    print(f"PASS: {args.context} passed completeness and privacy checks.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
