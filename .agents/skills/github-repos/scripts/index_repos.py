#!/usr/bin/env python3
"""Build a deterministic structural digest of synced GitHub repositories.

Reads `workspace/repos/manifest.json` and scans cloned repositories under
`workspace/repos/{public,private}/` to produce:
  - `workspace/index/github-digest.json` (machine-readable details)
  - `workspace/index/github-summary.md`  (compact Markdown overview for AI triage)

Stdlib-only Python 3.10+.
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

IGNORED_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    "dist",
    "build",
    "target",
    ".next",
    ".nuxt",
    ".turbo",
    ".cache",
    "vendor",
    "coverage",
    ".pytest_cache",
    ".mypy_cache",
}

MANIFEST_FILES = {
    "package.json": "Node/JS",
    "tsconfig.json": "TypeScript",
    "pyproject.toml": "Python",
    "requirements.txt": "Python",
    "Cargo.toml": "Rust",
    "go.mod": "Go",
    "pom.xml": "Java/Maven",
    "build.gradle": "Java/Gradle",
    "build.gradle.kts": "Kotlin/Gradle",
    "Gemfile": "Ruby",
    "composer.json": "PHP",
    "Dockerfile": "Docker",
    "docker-compose.yml": "Docker Compose",
    "docker-compose.yaml": "Docker Compose",
    "Makefile": "Make",
    "justfile": "Just",
    "terraform.tf": "Terraform",
    "main.tf": "Terraform",
    "flake.nix": "Nix",
    "Package.swift": "Swift",
    "pubspec.yaml": "Dart/Flutter",
    "mix.exs": "Elixir",
}

README_NAMES = (
    "README.md",
    "readme.md",
    "README.MD",
    "README.rst",
    "README.txt",
    "README",
)


def read_readme_excerpt(
    repo_path: Path, max_lines: int = 50, max_chars: int = 2500
) -> str:
    for name in README_NAMES:
        candidate = repo_path / name
        if candidate.is_file():
            try:
                text = candidate.read_text(encoding="utf-8", errors="replace")
            except OSError:
                return ""
            lines = text.splitlines()[:max_lines]
            return "\n".join(lines)[:max_chars].strip()
    return ""


def parse_package_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {
        "dependencies": sorted((data.get("dependencies") or {}).keys())[:25],
        "devDependencies": sorted((data.get("devDependencies") or {}).keys())[:15],
        "scripts": sorted((data.get("scripts") or {}).keys())[:15],
    }


def scan_repo_tree(repo_path: Path) -> dict[str, Any]:
    top_entries: list[str] = []
    detected_manifests: list[str] = []
    detected_stacks: set[str] = set()
    ext_counts: collections.Counter[str] = collections.Counter()
    has_ci = False
    has_tests = False
    package_info: dict[str, Any] = {}
    file_count = 0

    try:
        for entry in sorted(
            repo_path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())
        ):
            if entry.name in IGNORED_DIRS:
                continue
            label = f"{entry.name}/" if entry.is_dir() else entry.name
            if len(top_entries) < 30:
                top_entries.append(label)
            if entry.is_file() and entry.name in MANIFEST_FILES:
                detected_manifests.append(entry.name)
                detected_stacks.add(MANIFEST_FILES[entry.name])
                if entry.name == "package.json":
                    package_info = parse_package_json(entry)
            if entry.name == ".github" and (entry / "workflows").is_dir():
                has_ci = True
                detected_stacks.add("GitHub Actions")
            if entry.is_dir() and entry.name.lower() in (
                "test",
                "tests",
                "__tests__",
                "spec",
            ):
                has_tests = True
    except OSError:
        pass

    # Bounded walk for extension distribution
    stack = [(repo_path, 0)]
    while stack and file_count < 4000:
        current, depth = stack.pop()
        if depth > 4:
            continue
        try:
            entries = list(current.iterdir())
        except OSError:
            continue
        for entry in entries:
            if entry.name in IGNORED_DIRS:
                continue
            if entry.is_dir():
                if entry.name.lower() in ("test", "tests", "__tests__", "spec"):
                    has_tests = True
                stack.append((entry, depth + 1))
            elif entry.is_file():
                file_count += 1
                ext = entry.suffix.lower()
                if ext and len(ext) <= 10:
                    ext_counts[ext] += 1

    return {
        "top_entries": top_entries,
        "detected_manifests": detected_manifests,
        "detected_stacks": sorted(detected_stacks),
        "has_ci": has_ci,
        "has_tests": has_tests,
        "file_count_sampled": file_count,
        "top_extensions": ext_counts.most_common(10),
        "package_json": package_info,
        "readme_excerpt": read_readme_excerpt(repo_path),
    }


def render_summary_markdown(user: str, entries: list[dict[str, Any]]) -> str:
    included_entries = [e for e in entries if e.get("selected", True)]
    excluded_entries = [e for e in entries if not e.get("selected", True)]
    public_entries = [e for e in included_entries if e["visibility"] == "public"]
    private_entries = [e for e in included_entries if e["visibility"] == "private"]

    changed_entries = [
        e for e in included_entries if e.get("clone_status") in ("cloned", "updated")
    ]
    multi_entries = [
        e
        for e in included_entries
        if (e.get("contributors") or {}).get("is_multi_contributor")
    ]

    lines: list[str] = [
        f"# GitHub Repository Digest (@{user})",
        "",
        f"Generated: {dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
        "",
        f"- **Selected repositories**: {len(included_entries)} (`public`: {len(public_entries)}, `private`: {len(private_entries)})",
        f"- **Multi-contributor (team) repositories**: {len(multi_entries)}",
        f"- **New / updated since last sync**: {len(changed_entries)}",
        f"- **Excluded repositories**: {len(excluded_entries)}",
        f"- **Cloned locally**: {sum(1 for e in included_entries if e.get('cloned_locally'))}",
        "",
    ]

    if changed_entries:
        lines.append(f"## New & Updated Since Last Sync ({len(changed_entries)})")
        lines.append("")
        for item in changed_entries:
            sha_range = (
                f" (`{item['prev_sha']}..{item['head_sha']}`)"
                if item.get("prev_sha") and item.get("head_sha")
                else ""
            )
            lines.append(
                f"- `{item['full_name']}` — `{item['clone_status']}`{sha_range} ({item['visibility']}, pushed {(item.get('pushed_at') or '')[:10]})"
            )
        lines.append("")

    def append_section(
        title: str, group: list[dict[str, Any]], is_private: bool
    ) -> None:
        lines.append(f"## {title} ({len(group)})")
        lines.append("")
        if is_private:
            lines.append(
                "> **Private Repository Policy**: Private repos ARE valuable career evidence "
                "(personal projects, languages, frameworks, architecture). Respect each repo's "
                "`disclosure` tag (`named` or `anonymized`) and never leak secrets, internal "
                "hostnames, client names, or private repo URLs."
            )
            lines.append("")
        if not group:
            lines.append("_None found._")
            lines.append("")
            return

        for item in group:
            tags = [item["relationship"]]
            contributors = item.get("contributors") or {}
            if contributors.get("is_multi_contributor"):
                tags.append(f"team:{contributors.get('count')} contributors")
            if is_private and item.get("disclosure"):
                tags.append(f"disclosure:{item['disclosure']}")
            if item.get("is_fork"):
                tags.append("fork")
            if item.get("is_archived"):
                tags.append("archived")
            if item.get("primary_language"):
                tags.append(item["primary_language"])
            tag_str = ", ".join(tags)

            lines.append(f"### {item['full_name']} ({tag_str})")
            if item.get("public_url"):
                lines.append(f"- **Public product URL**: `{item['public_url']}`")
            elif item.get("homepage"):
                hp_status = item.get("homepage_status")
                if isinstance(hp_status, dict) and hp_status.get("checked") and hp_status.get("alive") is False:
                    lines.append(
                        f"- **Website**: `{item['homepage']}` *(dead: {hp_status.get('error') or hp_status.get('status_code')})*"
                    )
                else:
                    lines.append(f"- **Website**: `{item['homepage']}`")
            if item.get("description"):
                lines.append(f"- **Description**: {item['description']}")
            contrib = item.get("contributions") or {}
            first_c = contrib.get("first_commit_date") or ""
            latest_c = contrib.get("latest_commit_date") or ""
            commit_span = f"{first_c} → {latest_c}" if (first_c or latest_c) else "—"
            archived_str = "yes" if item.get("is_archived") else "no"
            lines.append(
                f"- **Status**: `{item.get('clone_status', 'unknown')}` | "
                f"**Archived**: {archived_str} | "
                f"**Commits span**: {commit_span} | "
                f"**Stars**: {item.get('stars', 0)} | "
                f"**Pushed**: {(item.get('pushed_at') or '')[:10]}"
            )
            if item.get("local_path") and item.get("cloned_locally"):
                lines.append(f"- **Local path**: `{item['local_path']}`")

            scan = item.get("scan") or {}
            if scan.get("detected_stacks"):
                lines.append(
                    f"- **Detected stack**: {', '.join(scan['detected_stacks'])}"
                )
            if scan.get("top_extensions"):
                exts = ", ".join(
                    f"{ext} ({cnt})" for ext, cnt in scan["top_extensions"][:6]
                )
                lines.append(f"- **Top file types**: {exts}")
            if scan.get("has_ci") or scan.get("has_tests"):
                signals = []
                if scan.get("has_tests"):
                    signals.append("tests")
                if scan.get("has_ci"):
                    signals.append("CI workflows")
                lines.append(f"- **Engineering signals**: {', '.join(signals)}")

            contrib = item.get("contributions") or {}
            contributors = item.get("contributors") or {}
            if contributors.get("is_multi_contributor"):
                share = contributors.get("user_share_pct")
                u_tot = contributors.get("user_commits_total")
                all_tot = contributors.get("total_commits")
                collab_names = ", ".join(
                    c["login"] for c in (contributors.get("collaborators") or [])
                )
                share_str = (
                    f"your share: {share}% ({u_tot}/{all_tot} commits)"
                    if share is not None
                    else ""
                )
                collab_str = f"; collaborators: {collab_names}" if collab_names else ""
                lines.append(
                    f"- **Collaboration**: {contributors.get('count')} contributors"
                    + (f" ({share_str}{collab_str})" if share_str or collab_str else "")
                )
            c_cnt = contrib.get("recent_commits_count")
            p_cnt = contrib.get("prs_count")
            if c_cnt is not None or p_cnt is not None:
                lines.append(
                    f"- **User contributions**: {c_cnt or 0} recent commits, {p_cnt or 0} PRs"
                )
                for pr in (contrib.get("prs") or [])[:5]:
                    lines.append(
                        f"  - PR #{pr.get('number')}: {pr.get('title')} (`{pr.get('state')}`)"
                    )
            lines.append("")

    append_section("Public Repositories", public_entries, is_private=False)
    append_section("Private Repositories", private_entries, is_private=True)

    if excluded_entries:
        lines.append(f"## Excluded Repositories ({len(excluded_entries)})")
        lines.append("")
        lines.append(
            "_Skipped from analysis via `workspace/repos/selection.json`. Run `just github-include <repo>` to re-enable._"
        )
        lines.append("")
        for item in excluded_entries:
            reason = item.get("selection_reason") or "excluded"
            lines.append(f"- `{item['full_name']}` ({item['visibility']}, {reason})")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Index synced GitHub repositories into a compact JSON digest and Markdown summary."
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("workspace/repos/manifest.json"),
        help="Path to manifest.json (default: workspace/repos/manifest.json)",
    )
    parser.add_argument(
        "--selection",
        type=Path,
        default=Path("workspace/repos/selection.json"),
        help="Optional path to selection.json (default: workspace/repos/selection.json)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("workspace/index"),
        help="Output directory for digest files (default: workspace/index)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not args.manifest.is_file():
        sys.exit(
            f"Error: manifest not found at {args.manifest}. "
            "Run `just github-sync` or `just github-discover` first."
        )

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    user = manifest.get("user", "unknown")
    repos = manifest.get("repositories", [])

    selection_map: dict[str, dict[str, Any]] = {}
    if args.selection.is_file():
        try:
            sel_data = json.loads(args.selection.read_text(encoding="utf-8"))
            if isinstance(sel_data.get("repositories"), dict):
                selection_map = {
                    k.lower(): v
                    for k, v in sel_data["repositories"].items()
                    if isinstance(v, dict)
                }
        except (OSError, json.JSONDecodeError):
            selection_map = {}

    digest_entries: list[dict[str, Any]] = []
    for repo in repos:
        entry = dict(repo)
        sel = selection_map.get(repo["full_name"].lower())
        if sel is not None:
            selected = (
                bool(sel.get("include", True)) and sel.get("disclosure") != "exclude"
            )
            entry["selected"] = selected
            entry["disclosure"] = sel.get(
                "disclosure",
                "anonymized" if repo.get("visibility") == "private" else "public",
            )
            entry["public_url"] = sel.get("public_url", "")
            entry["selection_reason"] = sel.get("reason", "")
        else:
            entry["selected"] = True
            entry["disclosure"] = (
                "anonymized" if repo.get("visibility") == "private" else "public"
            )
            entry["public_url"] = ""
            entry["selection_reason"] = ""

        local_path = Path(repo.get("local_path", ""))
        if entry["selected"] and local_path.is_dir():
            entry["cloned_locally"] = True
            entry["scan"] = scan_repo_tree(local_path)
        else:
            entry["cloned_locally"] = local_path.is_dir()
            entry["scan"] = {}
        digest_entries.append(entry)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    digest_json = args.output_dir / "github-digest.json"
    summary_md = args.output_dir / "github-summary.md"

    digest_payload = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "user": user,
        "total": len(digest_entries),
        "repositories": digest_entries,
    }
    digest_json.write_text(
        json.dumps(digest_payload, indent=2) + "\n", encoding="utf-8"
    )
    summary_md.write_text(
        render_summary_markdown(user, digest_entries), encoding="utf-8"
    )

    print(
        f"Indexed {len(digest_entries)} repositories.\n"
        f"  JSON digest: {digest_json}\n"
        f"  Summary MD:  {summary_md}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
