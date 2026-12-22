#!/usr/bin/env python3
"""Manage repository selection and private-repo disclosure modes.

Reads `workspace/repos/manifest.json` and maintains `workspace/repos/selection.json`.
Each repository gets:
  - `include`: bool (auto-excludes 0-commit repos by default; user can override)
  - `disclosure`: "public" | "public_product" | "personal_named" | "anonymized" | "exclude"
  - `public_url`: optional public website/product URL for `public_product` private repos
  - `reason`: optional note (e.g., "auto_excluded_zero_commits", "user_excluded")

Stdlib-only Python 3.10+.
"""

from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import json
import shutil
import sys
from pathlib import Path
from typing import Any

DISCLOSURE_MODES = (
    "public",
    "named",
    "anonymized",
    "exclude",
)


def normalize_disclosure(raw: str | None, *, is_private: bool) -> str:
    val = (raw or "").strip().lower()
    if val in ("public_product", "personal_named", "named"):
        return "named"
    if val in DISCLOSURE_MODES:
        return val
    return "anonymized" if is_private else "public"


def infer_public_url(repo: dict[str, Any]) -> str:
    hp = str(repo.get("homepage") or "").strip()
    if not hp or " " in hp:
        return ""
    # Do not auto-populate dead homepage URLs into Sift extra.url
    hp_status = repo.get("homepage_status")
    if isinstance(hp_status, dict) and hp_status.get("checked") and hp_status.get("alive") is False:
        return ""
    if hp.startswith("http://") or hp.startswith("https://"):
        return hp
    if "." in hp and not hp.startswith(".") and "://" not in hp:
        return f"https://{hp}"
    return ""


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def default_entry_for(repo: dict[str, Any]) -> dict[str, Any]:
    contrib = repo.get("contributions") or {}
    commits = contrib.get("recent_commits_count")
    prs = contrib.get("prs_count")
    zero_activity = commits == 0 and (prs is None or prs == 0)

    is_private = bool(repo.get("is_private") or repo.get("visibility") == "private")
    inferred_url = infer_public_url(repo)
    if zero_activity:
        return {
            "include": False,
            "disclosure": "exclude",
            "public_url": inferred_url,
            "reason": "auto_excluded_zero_commits",
        }
    if is_private:
        return {
            "include": True,
            "disclosure": "named" if inferred_url else "anonymized",
            "public_url": inferred_url,
            "reason": "inferred_website" if inferred_url else "default",
        }
    return {
        "include": True,
        "disclosure": "public",
        "public_url": inferred_url,
        "reason": "default",
    }


def sync_selection(
    manifest: dict[str, Any],
    existing: dict[str, Any] | None,
) -> dict[str, Any]:
    existing_map: dict[str, dict[str, Any]] = {}
    if existing and isinstance(existing.get("repositories"), dict):
        for k, v in existing["repositories"].items():
            if isinstance(v, dict):
                existing_map[k.lower()] = v

    repos_out: dict[str, dict[str, Any]] = {}
    for repo in manifest.get("repositories", []):
        full_name = repo["full_name"]
        is_private = bool(repo.get("is_private") or repo.get("visibility") == "private")
        prev = existing_map.get(full_name.lower())
        if prev:
            inferred_url = infer_public_url(repo)
            repos_out[full_name] = {
                "include": bool(prev.get("include", True)),
                "disclosure": normalize_disclosure(
                    str(prev.get("disclosure") or ""), is_private=is_private
                ),
                "public_url": str(prev.get("public_url") or "") or inferred_url,
                "reason": str(prev.get("reason") or "user"),
            }
        else:
            repos_out[full_name] = default_entry_for(repo)

    return {
        "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "user": manifest.get("user", "unknown"),
        "repositories": repos_out,
    }


def resolve_repo_keys(selection: dict[str, Any], query: str) -> list[str]:
    """Resolve an exact repo name, short name, or glob pattern (e.g. `progfunc-*/*`)."""
    repos = selection.get("repositories", {})
    q = query.strip().lower()
    if any(ch in q for ch in ("*", "?", "[")):
        return [
            key
            for key in repos
            if fnmatch.fnmatch(key.lower(), q)
            or fnmatch.fnmatch(key.split("/")[-1].lower(), q)
        ]
    for key in repos:
        if key.lower() == q or key.split("/")[-1].lower() == q:
            return [key]
    return []


def print_summary(manifest: dict[str, Any], selection: dict[str, Any]) -> None:
    sel_map = selection.get("repositories", {})
    included_pub: list[tuple[str, dict[str, Any]]] = []
    included_priv: list[tuple[str, dict[str, Any]]] = []
    excluded: list[tuple[str, dict[str, Any]]] = []

    for repo in manifest.get("repositories", []):
        fn = repo["full_name"]
        entry = sel_map.get(fn, default_entry_for(repo))
        if not entry.get("include") or entry.get("disclosure") == "exclude":
            excluded.append((fn, entry))
        elif repo.get("visibility") == "private":
            included_priv.append((fn, entry))
        else:
            included_pub.append((fn, entry))

    print(
        f"Selection summary (@{selection.get('user')}): "
        f"{len(included_pub)} public included, "
        f"{len(included_priv)} private included, "
        f"{len(excluded)} excluded"
    )
    if included_priv:
        print("\nIncluded Private Repositories (check disclosure mode):")
        for fn, entry in included_priv:
            extra = f" -> {entry['public_url']}" if entry.get("public_url") else ""
            print(f"  - {fn} [{entry['disclosure']}]{extra}")
    if excluded:
        print("\nExcluded Repositories:")
        for fn, entry in excluded:
            reason = entry.get("reason") or "excluded"
            print(f"  - {fn} ({reason})")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Manage repository inclusion and private-repo disclosure settings."
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("workspace/repos/manifest.json"),
        help="Path to manifest.json",
    )
    parser.add_argument(
        "--selection",
        type=Path,
        default=Path("workspace/repos/selection.json"),
        help="Path to selection.json",
    )
    sub = parser.add_subparsers(dest="command")

    sub.add_parser(
        "sync",
        help="Initialize/sync selection.json from manifest.json and print summary",
    )

    p_ex = sub.add_parser("exclude", help="Exclude one or more repositories")
    p_ex.add_argument(
        "repos", nargs="+", help="Repo full_name (owner/repo) or repo name"
    )
    p_ex.add_argument(
        "--delete-clone",
        action="store_true",
        help="Also delete the local cloned folder under workspace/repos/",
    )

    p_in = sub.add_parser("include", help="Include one or more repositories")
    p_in.add_argument(
        "repos", nargs="+", help="Repo full_name (owner/repo) or repo name"
    )

    p_disc = sub.add_parser("disclosure", help="Set disclosure mode for a repository")
    p_disc.add_argument("repo", help="Repo full_name (owner/repo) or repo name")
    p_disc.add_argument("mode", choices=DISCLOSURE_MODES, help="Disclosure mode")
    p_disc.add_argument(
        "--public-url",
        default="",
        help="Optional public website/product URL (for public_product mode)",
    )

    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not args.manifest.is_file():
        sys.exit(
            f"Error: manifest not found at {args.manifest}. Run `just github-discover` or `just github-sync` first."
        )

    manifest = load_json(args.manifest)
    existing = load_json(args.selection) if args.selection.is_file() else None
    selection = sync_selection(manifest, existing)
    manifest_by_name = {r["full_name"]: r for r in manifest.get("repositories", [])}

    cmd = args.command or "sync"
    if cmd == "exclude":
        for q in args.repos:
            keys = resolve_repo_keys(selection, q)
            if not keys:
                print(
                    f"Warning: repository not found in manifest: {q}", file=sys.stderr
                )
                continue
            for key in keys:
                selection["repositories"][key] = {
                    "include": False,
                    "disclosure": "exclude",
                    "public_url": "",
                    "reason": "user_excluded",
                }
                if args.delete_clone:
                    local_path = Path(manifest_by_name[key].get("local_path", ""))
                    if local_path.is_dir():
                        shutil.rmtree(local_path)
                        print(f"Deleted local clone: {local_path}")
                print(f"Excluded: {key}")

    elif cmd == "include":
        for q in args.repos:
            keys = resolve_repo_keys(selection, q)
            if not keys:
                print(
                    f"Warning: repository not found in manifest: {q}", file=sys.stderr
                )
                continue
            for key in keys:
                is_priv = manifest_by_name[key].get("visibility") == "private"
                prev = selection["repositories"].get(key, {})
                prev_disc = prev.get("disclosure")
                next_disc = (
                    prev_disc
                    if prev_disc and prev_disc != "exclude"
                    else ("anonymized" if is_priv else "public")
                )
                selection["repositories"][key] = {
                    "include": True,
                    "disclosure": next_disc,
                    "public_url": prev.get("public_url", ""),
                    "reason": "user_included",
                }
                print(f"Included: {key} [{next_disc}]")

    elif cmd == "disclosure":
        keys = resolve_repo_keys(selection, args.repo)
        if not keys:
            sys.exit(f"Error: repository not found in manifest: {args.repo}")
        include = args.mode != "exclude"
        for key in keys:
            selection["repositories"][key] = {
                "include": include,
                "disclosure": args.mode,
                "public_url": args.public_url.strip(),
                "reason": "user_disclosure",
            }
            print(
                f"Updated {key}: include={include}, disclosure={args.mode}"
                + (
                    f", public_url={args.public_url.strip()}"
                    if args.public_url.strip()
                    else ""
                )
            )

    save_json(args.selection, selection)
    if cmd == "sync":
        print_summary(manifest, selection)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
