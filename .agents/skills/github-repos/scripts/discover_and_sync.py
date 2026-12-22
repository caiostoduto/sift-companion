#!/usr/bin/env python3
"""Discover and shallow-clone a user's GitHub repositories via the `gh` CLI.

Categorizes repositories into `public/` and `private/` directories under the
workspace while capturing relationship metadata (`owned`, `org`, `contributed`)
and the user's authored commits/PRs in `manifest.json`.

Stdlib-only Python 3.10+.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import json
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

CONTRIBUTED_GRAPHQL = """
query($login: String!, $cursor: String) {
  user(login: $login) {
    repositoriesContributedTo(
      first: 100
      after: $cursor
      contributionTypes: [COMMIT, PULL_REQUEST]
      includeUserRepositories: true
    ) {
      pageInfo {
        hasNextPage
        endCursor
      }
      nodes {
        nameWithOwner
        name
        owner { login }
        isPrivate
        isFork
        isArchived
        description
        url
        homepageUrl
        diskUsage
        stargazerCount
        createdAt
        pushedAt
        updatedAt
        primaryLanguage { name }
        defaultBranchRef { name }
        repositoryTopics(first: 10) {
          nodes { topic { name } }
        }
      }
    }
  }
}
""".strip()


def run_cmd(
    cmd: list[str],
    *,
    cwd: Path | None = None,
    check: bool = False,
    timeout: int = 180,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        text=True,
        capture_output=True,
        check=check,
        timeout=timeout,
    )


def ensure_tools() -> None:
    for tool in ("gh", "git"):
        if shutil.which(tool) is None:
            sys.exit(f"Error: `{tool}` is not installed or not in PATH.")
    auth = run_cmd(["gh", "auth", "status"])
    if auth.returncode != 0:
        sys.exit(
            "Error: `gh` is not authenticated. Run `gh auth login` first.\n"
            f"{auth.stderr.strip()}"
        )


def get_authenticated_user() -> str:
    res = run_cmd(["gh", "api", "user", "--jq", ".login"])
    if res.returncode != 0 or not res.stdout.strip():
        sys.exit(
            f"Error: failed to determine authenticated GitHub user: {res.stderr.strip()}"
        )
    return res.stdout.strip()


def fetch_user_repos_rest(user: str, authenticated_user: str) -> list[dict[str, Any]]:
    """Fetch owned, collaborator, and org member repos (including private when targeting self)."""
    if user.lower() == authenticated_user.lower():
        endpoint = "/user/repos?affiliation=owner,collaborator,organization_member&per_page=100"
    else:
        endpoint = f"/users/{user}/repos?type=all&per_page=100"

    res = run_cmd(["gh", "api", "--paginate", "--slurp", endpoint], timeout=120)
    if res.returncode != 0:
        sys.exit(f"Error fetching repos via `{endpoint}`: {res.stderr.strip()}")

    pages = json.loads(res.stdout or "[]")
    repos: list[dict[str, Any]] = []
    for page in pages:
        if isinstance(page, list):
            repos.extend(page)
        elif isinstance(page, dict):
            repos.append(page)
    return repos


def fetch_contributed_repos_graphql(user: str) -> list[dict[str, Any]]:
    """Fetch external and org repos the user contributed to (commits or PRs)."""
    repos: list[dict[str, Any]] = []
    cursor: str | None = None

    while True:
        cmd = [
            "gh",
            "api",
            "graphql",
            "-f",
            f"query={CONTRIBUTED_GRAPHQL}",
            "-f",
            f"login={user}",
        ]
        if cursor:
            cmd.extend(["-f", f"cursor={cursor}"])

        res = run_cmd(cmd, timeout=120)
        if res.returncode != 0:
            print(
                f"Warning: GraphQL contributed-repos query failed (continuing with REST results): {res.stderr.strip()}",
                file=sys.stderr,
            )
            break

        payload = json.loads(res.stdout or "{}")
        conn = (
            payload.get("data", {}).get("user", {}).get("repositoriesContributedTo", {})
        )
        nodes = conn.get("nodes") or []
        repos.extend(n for n in nodes if n)

        page_info = conn.get("pageInfo") or {}
        if not page_info.get("hasNextPage"):
            break
        cursor = page_info.get("endCursor")
        if not cursor:
            break

    return repos


def normalize_rest_repo(raw: dict[str, Any], user: str) -> dict[str, Any]:
    owner = (raw.get("owner") or {}).get("login", "")
    full_name = raw.get("full_name") or f"{owner}/{raw.get('name', '')}"
    relationship = "owned" if owner.lower() == user.lower() else "org"
    is_private = bool(raw.get("private", False))
    return {
        "full_name": full_name,
        "owner": owner,
        "name": raw.get("name", full_name.split("/")[-1]),
        "visibility": "private" if is_private else "public",
        "is_private": is_private,
        "relationship": relationship,
        "is_fork": bool(raw.get("fork", False)),
        "is_archived": bool(raw.get("archived", False)),
        "description": raw.get("description") or "",
        "url": raw.get("html_url") or f"https://github.com/{full_name}",
        "homepage": (raw.get("homepage") or "").strip(),
        "disk_usage_kb": int(raw.get("size") or 0),
        "stars": int(raw.get("stargazers_count") or 0),
        "primary_language": raw.get("language") or "",
        "default_branch": raw.get("default_branch") or "",
        "topics": raw.get("topics") or [],
        "created_at": raw.get("created_at") or "",
        "pushed_at": raw.get("pushed_at") or "",
        "updated_at": raw.get("updated_at") or "",
        "sources": ["rest_user_repos"],
    }


def normalize_graphql_repo(raw: dict[str, Any], user: str) -> dict[str, Any]:
    owner = (raw.get("owner") or {}).get("login", "")
    full_name = raw.get("nameWithOwner") or f"{owner}/{raw.get('name', '')}"
    relationship = "owned" if owner.lower() == user.lower() else "contributed"
    is_private = bool(raw.get("isPrivate", False))
    topics = [
        node["topic"]["name"]
        for node in ((raw.get("repositoryTopics") or {}).get("nodes") or [])
        if node and node.get("topic") and node["topic"].get("name")
    ]
    return {
        "full_name": full_name,
        "owner": owner,
        "name": raw.get("name", full_name.split("/")[-1]),
        "visibility": "private" if is_private else "public",
        "is_private": is_private,
        "relationship": relationship,
        "is_fork": bool(raw.get("isFork", False)),
        "is_archived": bool(raw.get("isArchived", False)),
        "description": raw.get("description") or "",
        "url": raw.get("url") or f"https://github.com/{full_name}",
        "homepage": (raw.get("homepageUrl") or "").strip(),
        "disk_usage_kb": int(raw.get("diskUsage") or 0),
        "stars": int(raw.get("stargazerCount") or 0),
        "primary_language": (raw.get("primaryLanguage") or {}).get("name") or "",
        "default_branch": (raw.get("defaultBranchRef") or {}).get("name") or "",
        "topics": topics,
        "created_at": raw.get("createdAt") or "",
        "pushed_at": raw.get("pushedAt") or "",
        "updated_at": raw.get("updatedAt") or "",
        "sources": ["graphql_contributed"],
    }


def merge_repos(
    rest_repos: list[dict[str, Any]],
    gql_repos: list[dict[str, Any]],
    user: str,
) -> list[dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}

    for raw in rest_repos:
        norm = normalize_rest_repo(raw, user)
        merged[norm["full_name"].lower()] = norm

    for raw in gql_repos:
        norm = normalize_graphql_repo(raw, user)
        key = norm["full_name"].lower()
        if key in merged:
            existing = merged[key]
            if "graphql_contributed" not in existing["sources"]:
                existing["sources"].append("graphql_contributed")
            if not existing["disk_usage_kb"] and norm["disk_usage_kb"]:
                existing["disk_usage_kb"] = norm["disk_usage_kb"]
            if not existing["topics"] and norm["topics"]:
                existing["topics"] = norm["topics"]
            if not existing.get("homepage") and norm.get("homepage"):
                existing["homepage"] = norm["homepage"]
            if not existing.get("created_at") and norm.get("created_at"):
                existing["created_at"] = norm["created_at"]
        else:
            merged[key] = norm

    return sorted(
        merged.values(), key=lambda r: (r["visibility"], r["full_name"].lower())
    )


def normalize_homepage_url(raw: str) -> str:
    hp = (raw or "").strip()
    if not hp or " " in hp:
        return ""
    if hp.startswith("http://") or hp.startswith("https://"):
        return hp
    if "." in hp and not hp.startswith(".") and "://" not in hp:
        return f"https://{hp}"
    return ""


def check_url_alive(url: str, timeout: float = 5.0) -> dict[str, Any]:
    """Check whether a public homepage URL is reachable (HTTP 2xx/3xx)."""
    normalized = normalize_homepage_url(url)
    if not normalized:
        return {"checked": False, "alive": False, "status_code": None, "final_url": "", "error": ""}

    headers = {"User-Agent": "vela-companion/1.0"}
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(normalized, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                code = getattr(resp, "status", None) or resp.getcode()
                return {
                    "checked": True,
                    "alive": 200 <= int(code) < 400,
                    "status_code": int(code),
                    "final_url": resp.geturl(),
                    "error": "",
                }
        except urllib.error.HTTPError as exc:
            if method == "HEAD" and exc.code in (403, 405, 501):
                continue
            return {
                "checked": True,
                "alive": False,
                "status_code": int(exc.code),
                "final_url": normalized,
                "error": f"HTTP {exc.code}",
            }
        except Exception as exc:
            if method == "HEAD":
                continue
            return {
                "checked": True,
                "alive": False,
                "status_code": None,
                "final_url": normalized,
                "error": str(exc)[:160],
            }
    return {"checked": True, "alive": False, "status_code": None, "final_url": normalized, "error": "unreachable"}


def _parse_gh_api_with_headers(raw_stdout: str) -> tuple[dict[str, str], Any]:
    """Split `gh api -i` output into lowercase headers dict and parsed JSON body."""
    sep = "\r\n\r\n" if "\r\n\r\n" in raw_stdout else "\n\n"
    if sep not in raw_stdout:
        return {}, json.loads(raw_stdout)
    header_block, body = raw_stdout.split(sep, 1)
    headers: dict[str, str] = {}
    for line in header_block.splitlines()[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    return headers, json.loads(body)


def fetch_user_commits(
    full_name: str, user: str, limit: int = 20
) -> tuple[list[dict[str, str]], str, str]:
    """Return (recent_commits, first_commit_date, latest_commit_date) for `user`."""
    res = run_cmd(
        [
            "gh",
            "api",
            "-i",
            f"/repos/{full_name}/commits?author={user}&per_page={limit}",
        ],
        timeout=45,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return [], "", ""
    try:
        headers, items = _parse_gh_api_with_headers(res.stdout)
    except (ValueError, json.JSONDecodeError):
        return [], "", ""
    if not isinstance(items, list) or not items:
        return [], "", ""

    commits: list[dict[str, str]] = []
    for item in items:
        commit = item.get("commit") or {}
        message = (commit.get("message") or "").splitlines()[0].strip()
        date = ((commit.get("author") or {}).get("date") or "")[:10]
        commits.append(
            {
                "sha": (item.get("sha") or "")[:10],
                "date": date,
                "message": message,
            }
        )

    latest_date = commits[0]["date"] if commits else ""
    first_date = commits[-1]["date"] if commits else ""

    link_header = headers.get("link", "")
    last_match = re.search(r'<([^>]+)>;\s*rel="last"', link_header)
    if last_match:
        last_url = last_match.group(1)
        last_res = run_cmd(["gh", "api", last_url], timeout=45)
        if last_res.returncode == 0 and last_res.stdout.strip():
            try:
                last_items = json.loads(last_res.stdout)
                if isinstance(last_items, list) and last_items:
                    oldest = last_items[-1].get("commit") or {}
                    oldest_date = ((oldest.get("author") or {}).get("date") or "")[:10]
                    if oldest_date:
                        first_date = oldest_date
            except json.JSONDecodeError:
                pass

    return commits, first_date, latest_date


def fetch_contributors_summary(full_name: str, user: str) -> dict[str, Any]:
    """Fetch human contributor count, user's total commit share, and top collaborators."""
    res = run_cmd(
        ["gh", "api", f"/repos/{full_name}/contributors?per_page=30"],
        timeout=45,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return {
            "count": 0,
            "is_multi_contributor": False,
            "user_commits_total": None,
            "total_commits": None,
            "user_share_pct": None,
            "collaborators": [],
        }
    try:
        items = json.loads(res.stdout)
    except json.JSONDecodeError:
        return {
            "count": 0,
            "is_multi_contributor": False,
            "user_commits_total": None,
            "total_commits": None,
            "user_share_pct": None,
            "collaborators": [],
        }
    if not isinstance(items, list):
        return {
            "count": 0,
            "is_multi_contributor": False,
            "user_commits_total": None,
            "total_commits": None,
            "user_share_pct": None,
            "collaborators": [],
        }

    # Filter out bots (e.g. dependabot[bot], github-actions[bot]) so solo repos stay solo
    humans: list[dict[str, Any]] = []
    for item in items:
        login = str(item.get("login") or "")
        user_type = str(item.get("type") or "")
        if not login or user_type.lower() == "bot" or login.lower().endswith("[bot]"):
            continue
        humans.append(
            {
                "login": login,
                "commits": int(item.get("contributions") or 0),
            }
        )

    total_commits = sum(h["commits"] for h in humans)
    user_entry = next((h for h in humans if h["login"].lower() == user.lower()), None)
    user_commits = user_entry["commits"] if user_entry else 0
    share_pct = (
        round((user_commits / total_commits) * 100) if total_commits > 0 else None
    )
    collaborators = [
        h for h in humans if h["login"].lower() != user.lower()
    ][:5]

    return {
        "count": len(humans),
        "is_multi_contributor": len(humans) > 1,
        "user_commits_total": user_commits,
        "total_commits": total_commits,
        "user_share_pct": share_pct,
        "collaborators": collaborators,
    }


def fetch_user_prs(full_name: str, user: str, limit: int = 20) -> list[dict[str, Any]]:
    res = run_cmd(
        [
            "gh",
            "pr",
            "list",
            "--repo",
            full_name,
            "--author",
            user,
            "--state",
            "all",
            "--limit",
            str(limit),
            "--json",
            "number,title,state,url,createdAt,mergedAt",
        ],
        timeout=45,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return []
    try:
        prs = json.loads(res.stdout)
    except json.JSONDecodeError:
        return []
    return prs if isinstance(prs, list) else []


def repo_dir_name(full_name: str) -> str:
    return full_name.replace("/", "__")


def sync_single_repo(
    repo: dict[str, Any],
    *,
    workspace: Path,
    user: str,
    discover_only: bool,
    max_size_kb: int,
    skip_contributions: bool,
    skip_url_check: bool,
) -> dict[str, Any]:
    full_name = repo["full_name"]
    visibility = repo["visibility"]
    dest = workspace / visibility / repo_dir_name(full_name)
    repo["local_path"] = str(dest)

    normalized_hp = normalize_homepage_url(repo.get("homepage") or "")
    if normalized_hp:
        repo["homepage"] = normalized_hp
        if not skip_url_check:
            repo["homepage_status"] = check_url_alive(normalized_hp)
        else:
            repo["homepage_status"] = {
                "checked": False,
                "alive": None,
                "status_code": None,
                "final_url": normalized_hp,
                "error": "",
            }
    else:
        repo["homepage_status"] = None

    if not skip_contributions:
        commits, first_commit_date, latest_commit_date = fetch_user_commits(
            full_name, user, limit=20
        )
        prs = (
            fetch_user_prs(full_name, user, limit=20)
            if repo["relationship"] in ("org", "contributed")
            else []
        )
        repo["contributors"] = fetch_contributors_summary(full_name, user)
        repo["contributions"] = {
            "recent_commits_count": len(commits),
            "first_commit_date": first_commit_date,
            "latest_commit_date": latest_commit_date,
            "recent_commits": commits,
            "prs_count": len(prs),
            "prs": prs,
        }
    else:
        repo["contributors"] = {
            "count": 0,
            "is_multi_contributor": False,
            "user_commits_total": None,
            "total_commits": None,
            "user_share_pct": None,
            "collaborators": [],
        }
        repo["contributions"] = {
            "recent_commits_count": None,
            "first_commit_date": "",
            "latest_commit_date": "",
            "recent_commits": [],
            "prs_count": None,
            "prs": [],
        }

    if discover_only:
        repo["clone_status"] = "discovered_only"
        return repo

    if max_size_kb > 0 and repo["disk_usage_kb"] > max_size_kb:
        repo["clone_status"] = "skipped_too_large"
        return repo

    dest.parent.mkdir(parents=True, exist_ok=True)
    if (dest / ".git").is_dir():
        prev_head = run_cmd(["git", "-C", str(dest), "rev-parse", "HEAD"], timeout=30)
        prev_sha = prev_head.stdout.strip() if prev_head.returncode == 0 else ""

        fetch_res = run_cmd(
            ["git", "-C", str(dest), "fetch", "--depth", "1"], timeout=180
        )
        if fetch_res.returncode == 0:
            next_head = run_cmd(
                ["git", "-C", str(dest), "rev-parse", "FETCH_HEAD"], timeout=30
            )
            next_sha = next_head.stdout.strip() if next_head.returncode == 0 else ""

            if prev_sha and next_sha and prev_sha == next_sha:
                repo["clone_status"] = "unchanged"
                repo["head_sha"] = next_sha[:10]
            else:
                reset_res = run_cmd(
                    ["git", "-C", str(dest), "reset", "--hard", "FETCH_HEAD"],
                    timeout=60,
                )
                if reset_res.returncode == 0:
                    repo["clone_status"] = "updated"
                    if prev_sha:
                        repo["prev_sha"] = prev_sha[:10]
                    if next_sha:
                        repo["head_sha"] = next_sha[:10]
                else:
                    repo["clone_status"] = "update_failed"
                    repo["clone_error"] = reset_res.stderr.strip()[:300]
        else:
            repo["clone_status"] = "update_failed"
            repo["clone_error"] = fetch_res.stderr.strip()[:300]
    else:
        if dest.exists():
            shutil.rmtree(dest)
        clone_res = run_cmd(
            ["gh", "repo", "clone", full_name, str(dest), "--", "--depth", "1"],
            timeout=240,
        )
        if clone_res.returncode == 0:
            repo["clone_status"] = "cloned"
            head_res = run_cmd(
                ["git", "-C", str(dest), "rev-parse", "HEAD"], timeout=30
            )
            if head_res.returncode == 0:
                repo["head_sha"] = head_res.stdout.strip()[:10]
        else:
            repo["clone_status"] = "clone_failed"
            repo["clone_error"] = clone_res.stderr.strip()[:300]

    return repo


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Discover and shallow-clone GitHub repos into public/ and private/ categories."
    )
    parser.add_argument(
        "--workspace",
        type=Path,
        default=Path("workspace/repos"),
        help="Target directory for manifest.json, public/, and private/ (default: workspace/repos)",
    )
    parser.add_argument(
        "--user",
        type=str,
        default=None,
        help="GitHub username to scan (defaults to authenticated `gh` user)",
    )
    parser.add_argument(
        "--discover-only",
        action="store_true",
        help="Write manifest.json without cloning repositories",
    )
    parser.add_argument(
        "--max-size-mb",
        type=int,
        default=200,
        help="Skip cloning repos larger than this size in MB; 0 disables limit (default: 200)",
    )
    parser.add_argument(
        "--visibility",
        choices=("all", "public", "private"),
        default="all",
        help="Filter repositories by visibility (default: all)",
    )
    parser.add_argument(
        "--include-all-forks",
        action="store_true",
        help="Include forks even when the user has no authored commits in them",
    )
    parser.add_argument(
        "--exclude-archived",
        action="store_true",
        help="Exclude archived repositories",
    )
    parser.add_argument(
        "--skip-contributions",
        action="store_true",
        help="Skip fetching per-repo authored commit/PR metadata",
    )
    parser.add_argument(
        "--skip-url-check",
        action="store_true",
        help="Skip HTTP liveness checks on repository homepage URLs",
    )
    parser.add_argument(
        "--jobs",
        type=int,
        default=8,
        help="Parallel worker threads for metadata and cloning (default: 8)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    ensure_tools()

    authenticated_user = get_authenticated_user()
    target_user = args.user or authenticated_user
    print(f"Discovering repositories for @{target_user}...")

    rest_repos = fetch_user_repos_rest(target_user, authenticated_user)
    gql_repos = fetch_contributed_repos_graphql(target_user)
    repos = merge_repos(rest_repos, gql_repos, target_user)

    if args.visibility != "all":
        repos = [r for r in repos if r["visibility"] == args.visibility]
    if args.exclude_archived:
        repos = [r for r in repos if not r["is_archived"]]

    print(f"Found {len(repos)} candidate repositories before fork filtering.")

    max_size_kb = args.max_size_mb * 1024 if args.max_size_mb > 0 else 0
    results: list[dict[str, Any]] = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        futures = [
            pool.submit(
                sync_single_repo,
                repo,
                workspace=args.workspace,
                user=target_user,
                discover_only=args.discover_only,
                max_size_kb=max_size_kb,
                skip_contributions=args.skip_contributions,
                skip_url_check=args.skip_url_check,
            )
            for repo in repos
        ]
        for fut in concurrent.futures.as_completed(futures):
            results.append(fut.result())

    # Filter out untouched forks unless --include-all-forks is set
    kept: list[dict[str, Any]] = []
    skipped_untouched_forks = 0
    for repo in sorted(
        results, key=lambda r: (r["visibility"], r["full_name"].lower())
    ):
        commits_count = (repo.get("contributions") or {}).get("recent_commits_count")
        if not args.include_all_forks and repo["is_fork"] and commits_count == 0:
            skipped_untouched_forks += 1
            # Clean up if it was cloned before filtering
            local_path = Path(repo["local_path"])
            if not args.discover_only and local_path.exists():
                shutil.rmtree(local_path)
            continue
        kept.append(repo)

    summary = {
        "total": len(kept),
        "public": sum(1 for r in kept if r["visibility"] == "public"),
        "private": sum(1 for r in kept if r["visibility"] == "private"),
        "owned": sum(1 for r in kept if r["relationship"] == "owned"),
        "org": sum(1 for r in kept if r["relationship"] == "org"),
        "contributed": sum(1 for r in kept if r["relationship"] == "contributed"),
        "multi_contributor": sum(
            1
            for r in kept
            if (r.get("contributors") or {}).get("is_multi_contributor")
        ),
        "cloned": sum(1 for r in kept if r["clone_status"] == "cloned"),
        "updated": sum(1 for r in kept if r["clone_status"] == "updated"),
        "unchanged": sum(1 for r in kept if r["clone_status"] == "unchanged"),
        "skipped_too_large": sum(
            1 for r in kept if r["clone_status"] == "skipped_too_large"
        ),
        "failed": sum(
            1 for r in kept if r["clone_status"] in ("clone_failed", "update_failed")
        ),
        "skipped_untouched_forks": skipped_untouched_forks,
    }

    manifest = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "user": target_user,
        "workspace": str(args.workspace),
        "max_size_mb": args.max_size_mb,
        "summary": summary,
        "repositories": kept,
    }

    args.workspace.mkdir(parents=True, exist_ok=True)
    manifest_path = args.workspace / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    changed_repos = [
        r for r in kept if r["clone_status"] in ("cloned", "updated")
    ]
    print(
        f"Done. Wrote {manifest_path}\n"
        f"  Total: {summary['total']} (public: {summary['public']}, private: {summary['private']})\n"
        f"  Relationships: owned={summary['owned']}, org={summary['org']}, contributed={summary['contributed']}\n"
        f"  New clones: {summary['cloned']} | Updated: {summary['updated']} | Unchanged: {summary['unchanged']} | "
        f"Skipped (> {args.max_size_mb} MB): {summary['skipped_too_large']} | "
        f"Failed: {summary['failed']} | Untouched forks skipped: {summary['skipped_untouched_forks']}"
    )
    if changed_repos:
        print("  New or updated repositories:")
        for r in changed_repos[:30]:
            sha_info = (
                f" ({r['prev_sha']}..{r['head_sha']})"
                if r.get("prev_sha") and r.get("head_sha")
                else ""
            )
            print(f"    - [{r['clone_status']}] {r['full_name']}{sha_info}")
        if len(changed_repos) > 30:
            print(f"    ... and {len(changed_repos) - 30} more")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
