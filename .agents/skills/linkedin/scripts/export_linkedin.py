#!/usr/bin/env python3
"""Export your logged-in LinkedIn profile & /details/ sections as clean ARIA YAML snapshots.

Uses `playwright-cli` with a persistent gitignored profile (`workspace/browser-profile`),
scopes snapshots to LinkedIn's `[aria-label="Primary content"]` landmark (excluding
sidebar recommendations and footer noise), and writes:
  - `workspace/index/linkedin/main.yml`
  - `workspace/index/linkedin/<section>.yml` (experience, education, projects, skills,
    certifications, languages, honors, publications)
  - `workspace/index/linkedin/manifest.json`

Each YAML snapshot preserves exact hierarchy and keeps every certificate/project
`/url:` attached to its parent item so per-section subagents can parse them cleanly.

Stdlib-only Python 3.10+ (requires `playwright-cli` in PATH).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse


DETAIL_SECTIONS = (
    "experience",
    "education",
    "projects",
    "skills",
    "certifications",
    "languages",
    "honors",
    "publications",
)

PRIMARY_SELECTOR = '[aria-label="Primary content"]'


def run_pw(
    session: str,
    args: list[str],
    *,
    timeout: int = 90,
) -> subprocess.CompletedProcess[str]:
    cmd = ["playwright-cli", f"-s={session}", *args]
    return subprocess.run(cmd, text=True, capture_output=True, timeout=timeout)


def ensure_playwright_cli() -> None:
    if shutil.which("playwright-cli") is None:
        sys.exit(
            "Error: `playwright-cli` not found in PATH. Install it before running LinkedIn export."
        )


def extract_page_url(stdout: str) -> str:
    match = re.search(r"^- Page URL:\s*(\S+)", stdout, flags=re.M)
    return match.group(1).strip() if match else ""


def is_login_or_challenge_url(url: str) -> bool:
    lower = url.lower()
    return any(
        marker in lower
        for marker in (
            "/login",
            "/authwall",
            "/uas/login",
            "/checkpoint/",
            "/challenge/",
            "/signup",
        )
    )


def scroll_to_load_all(session: str, max_rounds: int = 25) -> None:
    """Scroll using real mouse wheel + click any Load/Show more buttons until Primary content stabilizes."""
    scroll_code = (
        "async page => {"
        "  await page.waitForTimeout(2000);"
        "  await page.mouse.move(600, 450);"
        "  let lastLen = 0;"
        "  let stable = 0;"
        f"  for (let i = 0; i < {max_rounds}; i++) {{"
        "    const clicked = await page.evaluate(() => {"
        "      const root = document.querySelector('[aria-label=\"Primary content\"]') || document.querySelector('main') || document.body;"
        "      for (const b of root.querySelectorAll('button')) {"
        "        const t = (b.innerText || '').trim().toLowerCase();"
        "        if (t === 'load more' || t === 'show more results' || t === 'mostrar mais resultados' || t === 'carregar mais') {"
        "          b.scrollIntoView({ block: 'center' });"
        "          b.click();"
        "          return true;"
        "        }"
        "      }"
        "      return false;"
        "    });"
        "    await page.mouse.wheel(0, 1400);"
        "    await page.waitForTimeout(clicked ? 1400 : 850);"
        "    const curLen = await page.evaluate(() => {"
        "      const root = document.querySelector('[aria-label=\"Primary content\"]') || document.querySelector('main') || document.body;"
        "      return (root.innerText || '').length;"
        "    });"
        "    if (curLen === lastLen && !clicked) {"
        "      stable += 1;"
        "      if (stable >= 2) break;"
        "    } else {"
        "      stable = 0;"
        "      lastLen = curLen;"
        "    }"
        "  }"
        "  await page.evaluate(() => window.scrollTo(0, 0));"
        "  await page.waitForTimeout(300);"
        "}"
    )
    run_pw(session, ["run-code", scroll_code], timeout=120)


def unwrap_linkedin_safety_urls(yaml_text: str) -> str:
    """Decode LinkedIn `/safety/go/?url=https%3A%2F%2F...` redirect links into clean URLs."""
    def _replace(match: re.Match[str]) -> str:
        raw_path = match.group(1)
        qs = parse_qs(urlparse(raw_path).query)
        target = (qs.get("url") or [""])[0]
        if target:
            decoded = unquote(target)
            if decoded.startswith("http://") or decoded.startswith("https://"):
                return f"- /url: {decoded}"
        return match.group(0)

    return re.sub(r"- /url: (/safety/go/\?[^\s]+)", _replace, yaml_text)


def capture_primary_snapshot(session: str, out_file: Path) -> tuple[bool, int]:
    """Capture ARIA snapshot of LinkedIn's Primary content landmark into `out_file`."""
    out_file.parent.mkdir(parents=True, exist_ok=True)
    if out_file.exists():
        out_file.unlink()

    res = run_pw(
        session,
        ["snapshot", PRIMARY_SELECTOR, f"--filename={out_file}"],
        timeout=60,
    )
    if res.returncode != 0 or not out_file.is_file() or out_file.stat().st_size == 0:
        # Fallback to `main` if LinkedIn omits the Primary content aria-label
        res = run_pw(
            session,
            ["snapshot", "main", f"--filename={out_file}"],
            timeout=60,
        )

    if out_file.is_file():
        cleaned = unwrap_linkedin_safety_urls(
            out_file.read_text(encoding="utf-8", errors="replace")
        )
        out_file.write_text(cleaned, encoding="utf-8")
        lines = len(cleaned.splitlines())
        return True, lines
    return False, 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export LinkedIn profile & /details/ sections as clean per-section ARIA YAML snapshots."
    )
    parser.add_argument(
        "--session",
        default="linkedin",
        help="playwright-cli session name (default: linkedin)",
    )
    parser.add_argument(
        "--profile",
        type=Path,
        default=Path("workspace/browser-profile"),
        help="Persistent browser profile directory (default: workspace/browser-profile)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("workspace/index/linkedin"),
        help="Output directory for section YAML snapshots (default: workspace/index/linkedin)",
    )
    parser.add_argument(
        "--sections",
        nargs="*",
        choices=DETAIL_SECTIONS,
        default=list(DETAIL_SECTIONS),
        help="Specific /details/<section>/ pages to export (default: all)",
    )
    parser.add_argument(
        "--keep-open",
        action="store_true",
        help="Leave the browser window open after exporting",
    )
    parser.add_argument(
        "--login-only",
        action="store_true",
        help="Open LinkedIn login in a headed persistent browser so the user can sign in",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    ensure_playwright_cli()
    args.profile.mkdir(parents=True, exist_ok=True)

    if args.login_only:
        res = run_pw(
            args.session,
            [
                "open",
                "https://www.linkedin.com/login",
                "--headed",
                f"--profile={args.profile}",
            ],
            timeout=60,
        )
        if res.returncode != 0:
            sys.exit(f"Failed to open browser:\n{res.stderr or res.stdout}")
        print(
            "Opened LinkedIn login in a visible browser window.\n"
            "Sign in there (session is saved in workspace/browser-profile), then run `just linkedin-export`."
        )
        return 0

    open_res = run_pw(
        args.session,
        [
            "open",
            "https://www.linkedin.com/in/me/",
            "--headed",
            f"--profile={args.profile}",
        ],
        timeout=60,
    )
    if open_res.returncode != 0:
        open_res = run_pw(
            args.session, ["goto", "https://www.linkedin.com/in/me/"], timeout=60
        )
        if open_res.returncode != 0:
            sys.exit(f"Failed to open LinkedIn:\n{open_res.stderr or open_res.stdout}")

    landed_url = extract_page_url(open_res.stdout)
    if is_login_or_challenge_url(landed_url):
        run_pw(args.session, ["goto", "https://www.linkedin.com/login"], timeout=45)
        print(
            "LinkedIn requires sign-in or verification.\n"
            f"Current URL: {landed_url}\n"
            "Complete sign-in / verification directly in the open browser window, then re-run `just linkedin-export`."
        )
        return 2

    scroll_to_load_all(args.session, max_rounds=6)
    url_res = run_pw(args.session, ["--raw", "eval", "location.href"], timeout=30)
    raw_url = url_res.stdout.strip().strip('"') or landed_url
    profile_url = raw_url.split("?")[0].rstrip("/")
    if not profile_url or is_login_or_challenge_url(profile_url):
        print(
            "LinkedIn redirected to a login or verification page. Sign in directly in the browser window and retry."
        )
        return 2

    print(f"Exporting LinkedIn ARIA snapshots: {profile_url}")
    args.output_dir.mkdir(parents=True, exist_ok=True)

    captured: dict[str, dict[str, Any]] = {}

    main_file = args.output_dir / "main.yml"
    ok, line_count = capture_primary_snapshot(args.session, main_file)
    captured["main"] = {
        "url": f"{profile_url}/",
        "snapshot": str(main_file),
        "ok": ok,
        "lines": line_count,
    }
    print(f"  - main: {line_count} lines -> {main_file}")

    for sec in args.sections:
        sec_url = f"{profile_url}/details/{sec}/"
        goto_res = run_pw(args.session, ["goto", sec_url], timeout=45)
        cur_url = extract_page_url(goto_res.stdout)
        if is_login_or_challenge_url(cur_url):
            print(
                f"Stopped at `{sec}`: LinkedIn presented a verification/login page ({cur_url})."
            )
            return 2

        scroll_to_load_all(args.session, max_rounds=25 if sec in ("skills", "certifications") else 12)
        sec_file = args.output_dir / f"{sec}.yml"
        ok, line_count = capture_primary_snapshot(args.session, sec_file)
        captured[sec] = {
            "url": sec_url,
            "snapshot": str(sec_file),
            "ok": ok,
            "lines": line_count,
        }
        print(f"  - {sec}: {line_count} lines -> {sec_file}")

    manifest_path = args.output_dir / "manifest.json"
    manifest = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "profile_url": profile_url,
        "sections": captured,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    if not args.keep_open:
        run_pw(args.session, ["close"], timeout=30)

    print(f"Done. Manifest: {manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
