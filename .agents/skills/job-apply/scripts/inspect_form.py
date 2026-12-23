#!/usr/bin/env python3
"""Open or inspect a job application page via playwright-cli.

Uses a persistent headed browser profile (`workspace/browser-profile`, gitignored)
on session `-s=job-apply` and extracts:
  - `workspace/index/job-apply/page-snapshot.yml` (ARIA snapshot with refs)
  - `workspace/index/job-apply/form-fields.json` (structured inventory of visible
    form controls, labels, options, required flags, maxlength, and step headings)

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


SESSION = "job-apply"

LOGIN_OR_CHALLENGE_MARKERS = (
    "/login",
    "/signin",
    "/sign-in",
    "/authwall",
    "/checkpoint/",
    "/challenge/",
    "captcha",
    "turnstile",
)

EXTRACT_FORM_JS = r"""
() => {
  const isVisible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') {
      return false;
    }
    const rect = el.getBoundingClientRect();
    return rect.width > 0 || rect.height > 0 || el.type === 'file';
  };

  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();

  const getLabel = (el) => {
    const aria = el.getAttribute('aria-label');
    if (aria) return clean(aria);

    const labelledBy = el.getAttribute('aria-labelledby');
    if (labelledBy) {
      const parts = labelledBy
        .split(/\s+/)
        .map((id) => document.getElementById(id))
        .filter(Boolean)
        .map((node) => clean(node.innerText || node.textContent));
      if (parts.length) return parts.join(' — ');
    }

    if (el.id) {
      try {
        const direct = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
        if (direct) return clean(direct.innerText || direct.textContent);
      } catch (_) {}
    }

    const parentLabel = el.closest('label');
    if (parentLabel) {
      const clone = parentLabel.cloneNode(true);
      clone.querySelectorAll('input, select, textarea').forEach((n) => n.remove());
      const txt = clean(clone.innerText || clone.textContent);
      if (txt) return txt;
    }

    const fieldset = el.closest('fieldset');
    if (fieldset) {
      const legend = fieldset.querySelector('legend');
      if (legend) return clean(legend.innerText || legend.textContent);
    }

    const container = el.closest('[role="group"], .field, .form-group, .application-question, li, div');
    if (container) {
      const lbl = container.querySelector('label, legend, [class*="label"], [class*="question"]');
      if (lbl && !lbl.contains(el)) {
        const txt = clean(lbl.innerText || lbl.textContent);
        if (txt && txt.length <= 240) return txt;
      }
    }

    return clean(el.getAttribute('placeholder') || el.getAttribute('name') || el.id || '');
  };

  const controls = Array.from(
    document.querySelectorAll('input, textarea, select, [role="combobox"], [role="textbox"], [role="radiogroup"]')
  );

  const fields = [];
  for (const el of controls) {
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || (tag === 'textarea' ? 'textarea' : tag === 'select' ? 'select' : el.getAttribute('role') || 'text')).toLowerCase();
    if (type === 'hidden' || type === 'submit' || type === 'button' || type === 'reset') continue;
    if (!isVisible(el)) continue;

    const item = {
      tag,
      type,
      label: getLabel(el),
      name: el.getAttribute('name') || '',
      id: el.id || '',
      placeholder: el.getAttribute('placeholder') || '',
      required: Boolean(el.required || el.getAttribute('aria-required') === 'true'),
      disabled: Boolean(el.disabled || el.getAttribute('aria-disabled') === 'true'),
    };

    const maxLen = el.getAttribute('maxlength');
    if (maxLen && Number(maxLen) > 0) item.maxlength = Number(maxLen);

    if (tag === 'select') {
      item.value = el.value || '';
      item.options = Array.from(el.options).slice(0, 60).map((opt) => ({
        value: opt.value,
        text: clean(opt.textContent),
        selected: opt.selected,
      }));
    } else if (type === 'checkbox' || type === 'radio') {
      item.checked = Boolean(el.checked);
      item.value = el.value || '';
    } else if (type === 'file') {
      item.accept = el.getAttribute('accept') || '';
      item.files = el.files ? Array.from(el.files).map((f) => f.name) : [];
    } else if (tag === 'input' || tag === 'textarea') {
      item.value = el.value || '';
    } else {
      item.value = clean(el.innerText || el.textContent || '');
    }

    fields.push(item);
  }

  const headings = Array.from(document.querySelectorAll('h1, h2, h3'))
    .filter(isVisible)
    .map((h) => clean(h.innerText || h.textContent))
    .filter(Boolean)
    .slice(0, 20);

  const buttons = Array.from(document.querySelectorAll('button, input[type="submit"], a[role="button"]'))
    .filter(isVisible)
    .map((b) => clean(b.innerText || b.value || b.getAttribute('aria-label')))
    .filter(Boolean)
    .slice(0, 25);

  const captchaDetected = Boolean(
    document.querySelector(
      'iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="turnstile"], .g-recaptcha, .h-captcha, .cf-turnstile'
    )
  );

  return {
    url: window.location.href,
    title: document.title || '',
    lang: document.documentElement.lang || '',
    captcha_detected: captchaDetected,
    headings,
    buttons,
    field_count: fields.length,
    fields,
  };
}
"""


def ensure_playwright_cli() -> None:
    if shutil.which("playwright-cli") is None:
        sys.exit(
            "Error: `playwright-cli` not found in PATH. Install it before running job-apply."
        )


def run_pw(args: list[str], *, timeout: int = 90) -> subprocess.CompletedProcess[str]:
    cmd = ["playwright-cli", f"-s={SESSION}", *args]
    return subprocess.run(cmd, text=True, capture_output=True, timeout=timeout)


def extract_page_url(stdout: str) -> str:
    match = re.search(r"^- Page URL:\s*(\S+)", stdout, flags=re.M)
    return match.group(1).strip() if match else ""


def extract_json_from_eval(stdout: str) -> dict[str, Any]:
    """Parse the JSON object returned by `playwright-cli eval`."""
    match = re.search(r"### Result\s*\n(.*?)(?:\n### |\Z)", stdout, flags=re.S)
    raw = (match.group(1) if match else stdout).strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.S).strip()
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, str):
            parsed = json.loads(parsed)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    return {"raw_eval": raw, "parse_error": True}


def inspect_current_page(out_dir: Path) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    snapshot_path = out_dir / "page-snapshot.yml"
    fields_path = out_dir / "form-fields.json"

    snap_res = run_pw(["snapshot", f"--filename={snapshot_path}"])
    if snap_res.returncode != 0:
        sys.stderr.write(snap_res.stderr or snap_res.stdout)
        sys.exit(snap_res.returncode)

    eval_res = run_pw(["eval", EXTRACT_FORM_JS])
    if eval_res.returncode != 0:
        sys.stderr.write(eval_res.stderr or eval_res.stdout)
        sys.exit(eval_res.returncode)

    data = extract_json_from_eval(eval_res.stdout)
    if not data.get("url"):
        data["url"] = extract_page_url(snap_res.stdout)
    data["captured_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    data["snapshot_file"] = str(snapshot_path)

    fields_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    url_lower = str(data.get("url", "")).lower()
    needs_human = bool(data.get("captcha_detected")) or any(
        marker in url_lower for marker in LOGIN_OR_CHALLENGE_MARKERS
    )

    print(f"Page URL:    {data.get('url', '(unknown)')}")
    print(f"Page Title:  {data.get('title', '(unknown)')}")
    print(f"Fields:      {data.get('field_count', 0)}")
    print(f"Snapshot:    {snapshot_path}")
    print(f"Form JSON:   {fields_path}")
    if needs_human:
        print(
            "NOTICE: Login wall or CAPTCHA/challenge detected. "
            "Pause and let the user complete it in the visible browser window, "
            "then run `just job-apply-inspect`."
        )
    return data


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Open or inspect a job application page via playwright-cli."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_open = sub.add_parser("open", help="Open a job application URL and inspect Page 1.")
    p_open.add_argument("url", help="Target job application URL")
    p_open.add_argument(
        "--profile",
        default="workspace/browser-profile",
        help="Persistent browser profile directory (default: workspace/browser-profile)",
    )
    p_open.add_argument(
        "--out-dir",
        default="workspace/index/job-apply",
        help="Output directory for snapshot and form-fields.json",
    )

    p_inspect = sub.add_parser("inspect", help="Inspect the currently open page.")
    p_inspect.add_argument(
        "--out-dir",
        default="workspace/index/job-apply",
        help="Output directory for snapshot and form-fields.json",
    )

    sub.add_parser("close", help="Close the job-apply browser session.")

    args = parser.parse_args()
    ensure_playwright_cli()

    if args.command == "open":
        profile = Path(args.profile)
        profile.mkdir(parents=True, exist_ok=True)
        res = run_pw(["open", args.url, "--headed", f"--profile={profile}"])
        if res.returncode != 0:
            sys.stderr.write(res.stderr or res.stdout)
            sys.exit(res.returncode)
        inspect_current_page(Path(args.out_dir))
    elif args.command == "inspect":
        inspect_current_page(Path(args.out_dir))
    elif args.command == "close":
        res = run_pw(["close"])
        if res.returncode != 0:
            sys.stderr.write(res.stderr or res.stdout)
            sys.exit(res.returncode)
        print("Closed job-apply browser session.")


if __name__ == "__main__":
    main()
