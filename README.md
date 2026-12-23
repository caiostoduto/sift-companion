<div align="center">
  <a href="https://cv.caiostoduto.com/">
    <img src="assets/banner.svg" alt="Sift Companion — Local GitHub, Resume & LinkedIn sync for Sift via OAuth 2.1 MCP" width="100%" />
  </a>

  <p>
    <strong>Local career-context companion for <a href="https://cv.caiostoduto.com/">Sift</a>.</strong><br/>
    Use your AI coding agent (<strong>Antigravity</strong>, <strong>Claude Code</strong>, <strong>Codex</strong>, <strong>OpenCode</strong>, or <strong>Cursor</strong>) to scan your public &amp; private GitHub repos, local resumes, and LinkedIn profile—and push reviewable updates into Sift's Super Context via OAuth 2.1 MCP.
  </p>

  <p>
    <a href="https://cv.caiostoduto.com/"><img src="https://img.shields.io/badge/Sift-cv.caiostoduto.com-6B9EFF?style=flat-square&labelColor=111114" alt="Sift App" /></a>
    <img src="https://img.shields.io/badge/MCP-OAuth_2.1_+_PKCE-34D399?style=flat-square&labelColor=111114" alt="OAuth 2.1 MCP" />
    <img src="https://img.shields.io/badge/Safety-Proposals_Only-A1A1AA?style=flat-square&labelColor=111114" alt="Proposals Only" />
  </p>
</div>

Your private source code never leaves your machine—only the career facts, projects, and skills you approve in Sift's review queue are saved.

## Requirements

- [`gh`](https://cli.github.com/) logged in (`gh auth login`)
- `git`
- `python3` (3.10+)
- [`uv`](https://docs.astral.sh/uv/) *(optional — enables the interactive checkbox TUI `just github-select-ui` and PDF/DOCX extraction)*
- [`playwright-cli`](https://playwright.dev/) *(optional — enables LinkedIn sync and job application form filling)*
- [`just`](https://github.com/casey/just) *(optional)*

## 1. Connect Sift MCP to your AI client

Add `https://cv.caiostoduto.com/mcp` to whichever client you use:

**Antigravity**
```bash
agy mcp add sift https://cv.caiostoduto.com/mcp
```

**Claude Code**
```bash
claude mcp add --transport http sift https://cv.caiostoduto.com/mcp
```

**Codex**
```bash
codex mcp add sift --url https://cv.caiostoduto.com/mcp
```

**OpenCode**
```bash
opencode mcp add sift --global --url https://cv.caiostoduto.com/mcp
```

**Cursor** — `~/.cursor/mcp.json`
```json
{
  "mcpServers": {
    "sift": {
      "url": "https://cv.caiostoduto.com/mcp"
    }
  }
}
```

The first time your agent connects, your browser will open so you can sign in to Sift and choose which permissions to grant (`context:read`, `context:propose`, `resumes:read`). Agents can only create **proposals**—they cannot overwrite or delete active entries, and you can revoke access anytime in **Settings → Connections**.

## 2. Clone this repo and open it in your agent

```bash
git clone https://github.com/caiostoduto/sift-companion.git
cd sift-companion
```

Open the directory in your AI client. It will pick up `AGENTS.md` and the skills in `.agents/skills/` automatically.

## 3. Copy a prompt to get started

### Full setup (all-in-one guided flow)

This walks through everything in the right order—gathering all your inbound sources first (resumes, LinkedIn, GitHub), resolving any conflicts, proposing updates into Sift, and optionally syncing your approved Sift vault back out to LinkedIn:

```text
Read AGENTS.md and guide me through the full Sift Companion setup step by step, pausing for my confirmation between stages:

1. Check what I already have in Sift via MCP (`list_context_entries`).
2. Ask which inbound sources I want to include right now:
   - Local resumes or academic transcripts (PDF/DOCX/YAML) via `resume-import` (`just import-extract`)
   - My LinkedIn profile via `linkedin` Inbound (`just linkedin-export`, or `just linkedin-login` first if needed)
   - My GitHub repositories via `github-repos` (`just github-all`)
3. For GitHub, summarize my repos grouped by public, private, and likely noise (forks/classroom/dotfiles), and ask me which to exclude and which private repos should be `named` (with optional public URL) vs `anonymized`. Apply my answers for me.
4. Analyze all selected sources together. Flag any conflicting dates, titles, or facts across sources (ask me which value is correct — never silently overwrite), and ask quick questions about missing impact metrics, roles, or education.
5. Propose all deduplicated new entries and side-by-side updates into my Sift Super Context via MCP, then pause so I can review and approve them in Sift.
6. After I approve them in Sift, ask if I want to run LinkedIn Outbound (`context/linkedin-draft.md` + `just linkedin-check` + Before/After diff + section-by-section browser apply).
```

---

### Follow-up prompts (use anytime later)

**Sync new GitHub work later**
```text
Read my current Sift Super Context via MCP, re-run `just github-all`, and inspect only the repositories that are new or recently updated. Propose new entries or updates for anything missing without duplicating existing entries.
```

**Update LinkedIn from Sift (Outbound only)**
```text
Use the `linkedin` skill. Pull my approved Sift Super Context via MCP, export my current LinkedIn profile with `just linkedin-export`, draft updated Headline, About, Experience, and Projects in `context/linkedin-draft.md`, and run `just linkedin-check`. Show me the Before vs. After diff and wait for my approval before applying changes in the browser.
```

**Fill out a job application form from Sift**
```text
Use the `job-apply` skill to help me apply to: <PASTE_JOB_APPLICATION_URL>

Pull my approved Sift Super Context and tailored resumes via MCP, open the form with `just job-apply-open`, and walk through it page by page. For each page, adapt all descriptive answers to maximize my chances for this specific role, ask me for anything you don't know (never guess), and wait for my confirmation before filling and advancing—and always pause before final submission.
```

**Offline mode (no MCP, Markdown export only)**
```text
Run `just github-all` (and `just import-extract` if I have local resumes), review `workspace/repos/selection.json` with me, analyze the selected sources, and generate `context/super-context.md`. Run `just check-context` at the end to verify no secrets or private repo URLs leaked.
```

## Choosing which repos are included

You don't need to configure repos one by one:

- **Just tell the agent in plain English** (e.g., *"Exclude all `progfunc-*` and `dotfiles`; `cv.caiostoduto.com` is a public product at `https://cv.caiostoduto.com`; `pyCAPS` is a personal project"*), and the agent updates `workspace/repos/selection.json` for you.
- **Or use the interactive terminal picker** (arrow keys + Space/Enter checkboxes):
  ```bash
  just github-select-ui
  ```

Private repo modes:

| Mode | What gets sent to Sift |
| --- | --- |
| `named` | Project name, architecture, stack, highlights, and optional public website URL in `extra.url` (auto-inferred from GitHub's Website field if set). Private repo URL stays local. |
| `anonymized` *(default)* | Languages, frameworks, architecture patterns, and anonymized impact. No project/company name or URL. |
| `exclude` | Skipped completely. |

## Privacy & local files

- `workspace/` (cloned repos, manifest, selection, digest) and `context/` (optional per-repo notes and offline `super-context.md`) are gitignored by default.
- Source code and `.env` files stay on your machine—Sift only receives the structured proposals you review and approve.
- If you export locally to `context/super-context.md`, run `just check-context` to check for token patterns or accidentally included private repo URLs.

## Command reference

```bash
just status              # check manifest, index, and local context status
just github-discover     # list GitHub repos into manifest.json without cloning
just github-sync         # shallow-clone / pull repos (shows new, updated, unchanged)
just github-select       # show current repo selection & disclosure modes
just github-select-ui    # open interactive checkbox TUI for repos & private disclosure
just github-index        # rebuild workspace/index/github-summary.md
just github-all          # sync + select + index
just import-extract      # extract text from local PDF/DOCX/YAML resumes & transcripts
just linkedin-login      # open LinkedIn login in persistent workspace/browser-profile
just linkedin-export     # export LinkedIn /in/me/ + /details/* into workspace/index/linkedin/
just linkedin-check      # check context/linkedin-draft.md for character limits & leaks
just job-apply-open URL  # open a job application URL and inspect its form fields
just job-apply-inspect   # re-snapshot & inspect the current job application page
just job-apply-close     # close the job-apply browser session
just check-context       # check local context/super-context.md for leaks
just clean-workspace     # delete cloned repos and index cache (keeps context/)
```
