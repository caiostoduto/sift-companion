#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "textual>=2.0.0",
# ]
# ///
"""Interactive Textual TUI for selecting GitHub repos and private disclosure modes.

Run via:
    just github-select-ui
    # or:
    uv run .agents/skills/github-repos/scripts/select_tui.py

Controls:
    ↑/↓ or j/k   Navigate repositories
    Space        Toggle include / exclude
    d            Cycle private disclosure mode (anonymized → personal_named → public_product → exclude)
    u            Edit public product URL (sets disclosure to public_product)
    /            Focus search filter (type to filter; Esc to return to list)
    a / x        Include / Exclude all currently visible (filtered) repos
    s            Save selection.json, rebuild index, and quit
    q            Quit without saving
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from rich.text import Text
from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, DataTable, Footer, Header, Input, Label, Static

PRIVATE_DISCLOSURE_CYCLE = ("anonymized", "named")


def normalize_disclosure(raw: str | None, *, is_private: bool) -> str:
    val = (raw or "").strip().lower()
    if val in ("public_product", "personal_named", "named"):
        return "named"
    if val in ("public", "anonymized", "exclude"):
        return val
    return "anonymized" if is_private else "public"


def infer_public_url(repo: dict[str, Any]) -> str:
    hp = str(repo.get("homepage") or "").strip()
    if not hp or " " in hp:
        return ""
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


class PublicUrlModal(ModalScreen[str | None]):
    """Clean modal dialog to enter/edit a public product URL for a private repo."""

    CSS = """
    PublicUrlModal {
        align: center middle;
        background: $background 65%;
    }
    #url-dialog {
        width: 72;
        max-width: 92%;
        height: auto;
        padding: 1 2;
        border: round $primary;
        background: $surface;
    }
    #url-title {
        text-style: bold;
        color: $text;
        margin-bottom: 1;
    }
    #url-hint {
        color: $text-muted;
        margin-bottom: 1;
    }
    #url-input {
        margin-bottom: 1;
    }
    #url-actions {
        height: auto;
        align-horizontal: right;
    }
    #url-actions Button {
        margin-left: 1;
    }
    """

    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def __init__(self, repo_name: str, current_url: str) -> None:
        super().__init__()
        self.repo_name = repo_name
        self.current_url = current_url

    def compose(self) -> ComposeResult:
        with Vertical(id="url-dialog"):
            yield Label(f"Public Product URL — {self.repo_name}", id="url-title")
            yield Static(
                "Stored in Sift's extra.url (keeps private repo URL & source local). Leave blank to omit.",
                id="url-hint",
            )
            yield Input(
                value=self.current_url,
                placeholder="https://cv.caiostoduto.com",
                id="url-input",
            )
            with Horizontal(id="url-actions"):
                yield Button("Cancel", variant="default", id="btn-cancel")
                yield Button("Save URL", variant="primary", id="btn-save")

    def on_mount(self) -> None:
        self.query_one("#url-input", Input).focus()

    def action_cancel(self) -> None:
        self.dismiss(None)

    @on(Button.Pressed, "#btn-cancel")
    def handle_cancel(self) -> None:
        self.dismiss(None)

    @on(Button.Pressed, "#btn-save")
    def handle_save(self) -> None:
        val = self.query_one("#url-input", Input).value.strip()
        self.dismiss(val)

    @on(Input.Submitted, "#url-input")
    def handle_submit(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip())


class RepoSelectorApp(App[bool]):
    """Full-screen TUI for selecting repositories and private disclosure modes."""

    TITLE = "Sift Companion · Repo Selector"
    ENABLE_COMMAND_PALETTE = False

    CSS = """
    Screen {
        background: #0d1117;
        color: #e6edf3;
    }
    Header {
        background: #161b22;
        color: #e6edf3;
    }
    Footer {
        background: #161b22;
    }
    #topbar {
        height: auto;
        padding: 1 2 0 2;
        background: #0d1117;
    }
    #stats {
        height: auto;
        padding: 0 1 1 1;
        color: #8b949e;
    }
    #filter-row {
        height: 3;
        margin-bottom: 1;
    }
    #filter-input {
        width: 1fr;
        border: tall #30363d;
        background: #161b22;
    }
    #filter-input:focus {
        border: tall #58a6ff;
    }
    #table-wrap {
        height: 1fr;
        padding: 0 2 1 2;
    }
    DataTable {
        height: 1fr;
        border: round #30363d;
        background: #0d1117;
    }
    DataTable > .datatable--header {
        background: #161b22;
        color: #8b949e;
        text-style: bold;
    }
    DataTable > .datatable--cursor {
        background: #1f2937;
        color: #ffffff;
    }
    #detail-bar {
        height: auto;
        padding: 0 2 1 2;
        color: #8b949e;
    }
    """

    BINDINGS = [
        Binding("space", "toggle_current", "Toggle", show=True),
        Binding("d", "cycle_disclosure", "Named/Anon", show=True),
        Binding("u", "edit_url", "Public URL", show=True),
        Binding("slash", "focus_filter", "Filter", show=True),
        Binding("a", "include_visible", "Include All", show=True),
        Binding("x", "exclude_visible", "Exclude All", show=True),
        Binding("s", "save_and_quit", "Save", show=True),
        Binding("ctrl+s", "force_save_and_quit", "Save", show=False),
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
        Binding("q", "quit_without_saving", "Quit", show=True),
    ]

    def __init__(
        self,
        manifest: dict[str, Any],
        selection_path: Path,
        no_reindex: bool = False,
    ) -> None:
        super().__init__()
        self.manifest = manifest
        self.selection_path = selection_path
        self.no_reindex = no_reindex
        self.user = str(manifest.get("user") or "unknown")
        self.repos: list[dict[str, Any]] = sorted(
            manifest.get("repositories", []),
            key=lambda r: (
                0 if r.get("visibility") == "private" else 1,
                r["full_name"].lower(),
            ),
        )
        self.repo_by_name = {r["full_name"]: r for r in self.repos}
        self.state: dict[str, dict[str, Any]] = self._load_initial_state()
        self.visible_names: list[str] = []
        self.filter_text: str = ""
        self.sub_title = f"@{self.user}"

    def _load_initial_state(self) -> dict[str, dict[str, Any]]:
        existing_map: dict[str, dict[str, Any]] = {}
        if self.selection_path.is_file():
            try:
                raw = load_json(self.selection_path)
                if isinstance(raw.get("repositories"), dict):
                    existing_map = {
                        k.lower(): v
                        for k, v in raw["repositories"].items()
                        if isinstance(v, dict)
                    }
            except (OSError, json.JSONDecodeError):
                pass
        result: dict[str, dict[str, Any]] = {}
        for repo in self.repos:
            fn = repo["full_name"]
            is_priv = repo.get("visibility") == "private"
            prev = existing_map.get(fn.lower())
            if prev:
                entry = dict(prev)
                entry["disclosure"] = normalize_disclosure(
                    str(entry.get("disclosure") or ""), is_private=is_priv
                )
                if not entry.get("public_url"):
                    entry["public_url"] = infer_public_url(repo)
                result[fn] = entry
            else:
                result[fn] = default_entry_for(repo)
        return result

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        with Vertical(id="topbar"):
            yield Static("", id="stats")
            with Horizontal(id="filter-row"):
                yield Input(
                    placeholder="Filter repos by name, org, language, or mode (press / to focus, Esc for list)...",
                    id="filter-input",
                )
        with Vertical(id="table-wrap"):
            yield DataTable(id="repo-table", cursor_type="row")
        yield Static("", id="detail-bar")
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#repo-table", DataTable)
        table.add_columns(
            "Use",
            "Visibility",
            "Repository",
            "Lang",
            "Commits",
            "Disclosure",
            "Public URL",
        )
        self._rebuild_table()
        table.focus()

    def _format_row(self, repo: dict[str, Any]) -> tuple[Any, ...]:
        fn = repo["full_name"]
        st = self.state[fn]
        included = bool(st.get("include", True)) and st.get("disclosure") != "exclude"
        vis = repo.get("visibility", "public")
        lang = repo.get("primary_language") or "—"
        commits = (repo.get("contributions") or {}).get("recent_commits_count")
        commits_str = str(commits) if commits is not None else "—"
        disc = st.get("disclosure", "public")
        pub_url = st.get("public_url") or ""

        use_cell = (
            Text("  ✓  ", style="bold #3fb950")
            if included
            else Text("  ·  ", style="#484f58")
        )
        vis_cell = (
            Text("PRIVATE", style="bold #d2a8ff")
            if vis == "private"
            else Text("PUBLIC ", style="bold #58a6ff")
        )
        name_cell = Text(fn, style="bold #e6edf3" if included else "#6e7681 strike")
        lang_cell = Text(lang, style="#8b949e")
        commits_cell = Text(commits_str, style="#8b949e")

        disc_styles = {
            "public": "#58a6ff",
            "named": "bold #3fb950",
            "anonymized": "#a5d6ff",
            "exclude": "#6e7681",
        }
        disc_cell = Text(disc, style=disc_styles.get(disc, "#8b949e"))
        url_cell = Text(
            pub_url if pub_url else "—", style="#3fb950" if pub_url else "#484f58"
        )
        hp_status = repo.get("homepage_status")
        if (
            not pub_url
            and isinstance(hp_status, dict)
            and hp_status.get("checked")
            and hp_status.get("alive") is False
        ):
            url_cell = Text(
                f"dead ({hp_status.get('status_code') or 'err'})", style="#f85149"
            )

        if repo.get("is_archived"):
            name_cell = Text.assemble(name_cell, (" [archived]", "#d29922"))
        contributors = repo.get("contributors") or {}
        if contributors.get("is_multi_contributor"):
            name_cell = Text.assemble(
                name_cell, (f" [team:{contributors.get('count')}]", "#79c0ff")
            )

        return (
            use_cell,
            vis_cell,
            name_cell,
            lang_cell,
            commits_cell,
            disc_cell,
            url_cell,
        )

    def _matches_filter(self, repo: dict[str, Any]) -> bool:
        q = self.filter_text.strip().lower()
        if not q:
            return True
        fn = repo["full_name"]
        st = self.state[fn]
        contributors = repo.get("contributors") or {}
        team_keyword = "team multi collaborative" if contributors.get("is_multi_contributor") else "solo"
        haystack = " ".join(
            [
                fn,
                repo.get("visibility", ""),
                repo.get("primary_language", ""),
                repo.get("description", ""),
                st.get("disclosure", ""),
                team_keyword,
            ]
        ).lower()
        return all(tok in haystack for tok in q.split())

    def _rebuild_table(self, keep_repo: str | None = None) -> None:
        table = self.query_one("#repo-table", DataTable)
        prev_row_idx = table.cursor_row
        table.clear()
        self.visible_names = []

        for repo in self.repos:
            if not self._matches_filter(repo):
                continue
            fn = repo["full_name"]
            self.visible_names.append(fn)
            table.add_row(*self._format_row(repo), key=fn)

        if self.visible_names:
            if keep_repo and keep_repo in self.visible_names:
                target = self.visible_names.index(keep_repo)
            else:
                target = min(max(prev_row_idx, 0), len(self.visible_names) - 1)
            table.move_cursor(row=target)

        self._update_stats_and_detail()

    def _update_single_row(self, fn: str) -> None:
        table = self.query_one("#repo-table", DataTable)
        if fn not in self.visible_names:
            return
        row_values = self._format_row(self.repo_by_name[fn])
        col_keys = list(table.columns.keys())
        for col_key, val in zip(col_keys, row_values):
            table.update_cell(fn, col_key, val, update_width=False)
        self._update_stats_and_detail()

    def _current_repo_name(self) -> str | None:
        table = self.query_one("#repo-table", DataTable)
        idx = table.cursor_row
        if 0 <= idx < len(self.visible_names):
            return self.visible_names[idx]
        return None

    def _update_stats_and_detail(self) -> None:
        pub_inc = sum(
            1
            for fn, s in self.state.items()
            if s["include"] and self.repo_by_name[fn]["visibility"] == "public"
        )
        priv_named = sum(
            1
            for s in self.state.values()
            if s["include"] and s["disclosure"] == "named"
        )
        priv_anon = sum(
            1
            for s in self.state.values()
            if s["include"] and s["disclosure"] == "anonymized"
        )
        excl = sum(1 for s in self.state.values() if not s["include"])

        stats = Text()
        stats.append(f"Public: {pub_inc}", style="bold #58a6ff")
        stats.append("   ·   ", style="#484f58")
        stats.append(f"Private: {priv_named + priv_anon}", style="bold #d2a8ff")
        stats.append(
            f" ({priv_named} named, {priv_anon} anonymized)",
            style="#8b949e",
        )
        stats.append("   ·   ", style="#484f58")
        stats.append(f"Excluded: {excl}", style="#6e7681")
        if self.filter_text.strip():
            stats.append(
                f"   ·   Showing {len(self.visible_names)}/{len(self.repos)}",
                style="#d29922",
            )
        stats.append("\n")
        stats.append("Private modes: ", style="#6e7681")
        stats.append("named", style="bold #3fb950")
        stats.append(" = project name + optional public URL   ·   ", style="#6e7681")
        stats.append("anonymized", style="#a5d6ff")
        stats.append(" = skills & architecture only (no name/URL)", style="#6e7681")
        self.query_one("#stats", Static).update(stats)

        fn = self._current_repo_name()
        detail = self.query_one("#detail-bar", Static)
        if not fn:
            detail.update(Text("No matching repositories.", style="#6e7681"))
            return
        repo = self.repo_by_name[fn]
        desc = (repo.get("description") or "No description").strip()
        contrib = repo.get("contributions") or {}
        first_d = contrib.get("first_commit_date") or ""
        latest_d = contrib.get("latest_commit_date") or (repo.get("pushed_at") or "")[:10]
        date_span = f"{first_d} → {latest_d}" if first_d and latest_d else (latest_d or "")
        archived_tag = "  ·  ARCHIVED" if repo.get("is_archived") else ""
        contributors = repo.get("contributors") or {}
        team_tag = ""
        if contributors.get("is_multi_contributor"):
            share = contributors.get("user_share_pct")
            team_tag = (
                f"  ·  {contributors.get('count')} contributors ({share}% yours)"
                if share is not None
                else f"  ·  {contributors.get('count')} contributors"
            )
        detail.update(
            Text.assemble(
                (fn, "bold #e6edf3"),
                (archived_tag, "bold #d29922"),
                (team_tag, "#79c0ff"),
                ("  ·  ", "#484f58"),
                (date_span, "#8b949e"),
                ("  ·  ", "#484f58"),
                (desc[:90], "#8b949e"),
            )
        )

    @on(DataTable.RowHighlighted)
    def on_row_highlighted(self) -> None:
        self._update_stats_and_detail()

    @on(Input.Changed, "#filter-input")
    def on_filter_changed(self, event: Input.Changed) -> None:
        self.filter_text = event.value
        self._rebuild_table()

    @on(Input.Submitted, "#filter-input")
    def on_filter_submitted(self) -> None:
        self.query_one("#repo-table", DataTable).focus()

    def on_key(self, event: Any) -> None:
        if event.key == "escape" and self.focused and self.focused.id == "filter-input":
            self.query_one("#repo-table", DataTable).focus()
            event.stop()

    def action_focus_filter(self) -> None:
        self.query_one("#filter-input", Input).focus()

    def action_cursor_down(self) -> None:
        if self.focused and self.focused.id == "filter-input":
            return
        self.query_one("#repo-table", DataTable).action_cursor_down()

    def action_cursor_up(self) -> None:
        if self.focused and self.focused.id == "filter-input":
            return
        self.query_one("#repo-table", DataTable).action_cursor_up()

    def action_toggle_current(self) -> None:
        if self.focused and self.focused.id == "filter-input":
            return
        fn = self._current_repo_name()
        if not fn:
            return
        st = self.state[fn]
        is_priv = self.repo_by_name[fn]["visibility"] == "private"
        currently_included = (
            bool(st.get("include", True)) and st.get("disclosure") != "exclude"
        )
        if currently_included:
            st["include"] = False
            st["disclosure"] = "exclude"
            st["reason"] = "user_excluded"
        else:
            st["include"] = True
            st["disclosure"] = "anonymized" if is_priv else "public"
            st["reason"] = "user_included"
        self._update_single_row(fn)

    def action_cycle_disclosure(self) -> None:
        if self.focused and self.focused.id == "filter-input":
            return
        fn = self._current_repo_name()
        if not fn:
            return
        repo = self.repo_by_name[fn]
        if repo["visibility"] != "private":
            self.action_toggle_current()
            return
        st = self.state[fn]
        cur = st.get("disclosure", "anonymized")
        nxt = "named" if cur != "named" else "anonymized"
        st["disclosure"] = nxt
        st["include"] = True
        st["reason"] = "user_disclosure"
        if nxt == "anonymized":
            st["public_url"] = ""
        elif not st.get("public_url"):
            st["public_url"] = infer_public_url(repo)
        self._update_single_row(fn)

    def action_edit_url(self) -> None:
        if self.focused and self.focused.id == "filter-input":
            return
        fn = self._current_repo_name()
        if not fn:
            return
        self._open_url_modal(fn)

    def _open_url_modal(self, fn: str) -> None:
        current_url = self.state[fn].get("public_url") or infer_public_url(
            self.repo_by_name[fn]
        )

        def _on_close(result: str | None) -> None:
            if result is None:
                return
            self.state[fn]["public_url"] = result
            if result and self.repo_by_name[fn]["visibility"] == "private":
                self.state[fn]["disclosure"] = "named"
                self.state[fn]["include"] = True
                self.state[fn]["reason"] = "user_disclosure"
            self._update_single_row(fn)

        self.push_screen(PublicUrlModal(fn, current_url), _on_close)

    def action_include_visible(self) -> None:
        if self.focused and self.focused.id == "filter-input":
            return
        for fn in self.visible_names:
            is_priv = self.repo_by_name[fn]["visibility"] == "private"
            st = self.state[fn]
            st["include"] = True
            if not st.get("disclosure") or st["disclosure"] == "exclude":
                st["disclosure"] = "anonymized" if is_priv else "public"
            st["reason"] = "user_included"
        self._rebuild_table(keep_repo=self._current_repo_name())

    def action_exclude_visible(self) -> None:
        if self.focused and self.focused.id == "filter-input":
            return
        for fn in self.visible_names:
            st = self.state[fn]
            st["include"] = False
            st["disclosure"] = "exclude"
            st["public_url"] = ""
            st["reason"] = "user_excluded"
        self._rebuild_table(keep_repo=self._current_repo_name())

    def action_save_and_quit(self) -> None:
        if self.focused and self.focused.id == "filter-input":
            return
        self.action_force_save_and_quit()

    def action_force_save_and_quit(self) -> None:
        payload = {
            "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "user": self.user,
            "repositories": self.state,
        }
        save_json(self.selection_path, payload)
        self.exit(True)

    def action_quit_without_saving(self) -> None:
        if self.focused and self.focused.id == "filter-input":
            return
        self.exit(False)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Interactive Textual TUI for selecting GitHub repos and private disclosure modes."
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("workspace/repos/manifest.json"),
    )
    parser.add_argument(
        "--selection",
        type=Path,
        default=Path("workspace/repos/selection.json"),
    )
    parser.add_argument(
        "--no-reindex",
        action="store_true",
        help="Skip rebuilding workspace/index/github-summary.md after saving",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if not args.manifest.is_file():
        print(
            f"Error: manifest not found at {args.manifest}. Run `just github-all` first.",
            file=sys.stderr,
        )
        return 1

    manifest = load_json(args.manifest)
    app = RepoSelectorApp(
        manifest=manifest,
        selection_path=args.selection,
        no_reindex=args.no_reindex,
    )
    saved = app.run()
    if not saved:
        print("Cancelled without saving.")
        return 0

    print(f"Saved selection to {args.selection}")
    if not args.no_reindex:
        index_script = Path(__file__).parent / "index_repos.py"
        subprocess.run([sys.executable, str(index_script)], check=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
