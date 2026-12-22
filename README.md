# Vela Companion

Use your AI coding agent (**Antigravity**, **Claude Code**, **Codex**, **OpenCode**, or **Cursor**) to scan your public and private GitHub repositories locally and push reviewable career updates into **[Vela](https://cv.caiostoduto.com/)**'s Super Context via OAuth 2.1 MCP.

Your private source code never leaves your machine—only the career facts, projects, and skills you approve in Vela's review queue are saved.

## Requirements

- [`gh`](https://cli.github.com/) logged in (`gh auth login`)
- `git`
- `python3` (3.10+)
- [`uv`](https://docs.astral.sh/uv/) *(optional — enables the interactive checkbox TUI `just github-select-ui` and PDF/DOCX extraction)*
- [`playwright-cli`](https://playwright.dev/) *(optional — enables LinkedIn Inbound & Outbound browser sync)*
- [`just`](https://github.com/casey/just) *(optional)*

## 1. Connect Vela MCP to your AI client

Add `https://cv.caiostoduto.com/mcp` to whichever client you use:

**Antigravity**
```bash
agy mcp add vela https://cv.caiostoduto.com/mcp
```

**Claude Code**
```bash
claude mcp add --transport http vela https://cv.caiostoduto.com/mcp
```

**Codex**
```bash
codex mcp add vela --url https://cv.caiostoduto.com/mcp
```

**OpenCode**
```bash
opencode mcp add vela --global --url https://cv.caiostoduto.com/mcp
```

**Cursor** — `~/.cursor/mcp.json`
```json
{
  "mcpServers": {
    "vela": {
      "url": "https://cv.caiostoduto.com/mcp"
    }
  }
}
```

The first time your agent connects, your browser will open so you can sign in to Vela and choose which permissions to grant (`context:read`, `context:propose`, `resumes:read`). Agents can only create **proposals**—they cannot overwrite or delete active entries, and you can revoke access anytime in **Settings → Connections**.

## 2. Clone this repo and open it in your agent

```bash
git clone https://github.com/caiostoduto/cv-context.git
cd cv-context
```

Open the directory in your AI client. It will pick up `AGENTS.md` and the skills in `.agents/skills/` automatically.

## 3. Copy a prompt to get started

### First-time setup (full GitHub scan)

```text
Read AGENTS.md. Check what I already have in Vela via MCP, then run `just github-all` to discover, clone, and index my GitHub repositories.

Before analyzing everything, summarize my repos grouped by public, private, and likely noise (forks/classroom/dotfiles), and ask me which ones to exclude and which private repos should be `named` (with an optional public URL) vs `anonymized`. Apply my answers for me.

After I confirm, inspect the selected repos, ask me quick questions about missing impact metrics, roles, or education, and propose the resulting projects, skills, and updates into my Vela Super Context.
```

### Sync new work later

```text
Read my current Vela Super Context via MCP, re-run `just github-all`, and inspect only the repositories that are new or recently updated. Propose new entries or updates for anything missing without duplicating existing entries.
```

### Import an existing resume or academic transcript (PDF, DOCX, YAML)

```text
Use the `resume-import` skill. Run `just import-extract path/to/resume.pdf path/to/transcript.pdf`, read my current Vela Super Context via MCP so nothing gets duplicated, and propose the extracted experience, education (with full coursework), certifications, and languages into Vela.
```

### Import from LinkedIn into Vela (Inbound)

```text
Use the `linkedin` skill. Run `just linkedin-export` (or `just linkedin-login` first if I'm not signed in), read my current Vela Super Context via MCP so nothing gets duplicated, and propose any missing experience, skills, certifications, projects, or enrichments from my LinkedIn profile into Vela.
```

### Update LinkedIn from Vela (Outbound)

```text
Use the `linkedin` skill. Pull my approved Vela Super Context via MCP, export my current LinkedIn profile with `just linkedin-export`, draft updated Headline, About, Experience, and Projects in `context/linkedin-draft.md`, and run `just linkedin-check`. Show me the Before vs. After diff and wait for my approval before applying changes in the browser.
```

### Add a private repo that backs a public website/product

```text
Include <owner/repo> as a `named` private project with public URL <https://example.com>. Set its disclosure mode with `just github-disclosure`, inspect the codebase locally, and propose a Super Context project entry to Vela without leaking private repo URLs or secrets.
```

### Offline mode (no MCP, Markdown export only)

```text
Run `just github-all`, review `workspace/repos/selection.json` with me, analyze the selected repositories, and generate `context/super-context.md`. Run `just check-context` at the end to verify no secrets or private repo URLs leaked.
```

## Choosing which repos are included

You don't need to configure repos one by one:

- **Just tell the agent in plain English** (e.g., *"Exclude all `progfunc-*` and `dotfiles`; `cv.caiostoduto.com` is a public product at `https://cv.caiostoduto.com`; `pyCAPS` is a personal project"*), and the agent updates `workspace/repos/selection.json` for you.
- **Or use the interactive terminal picker** (arrow keys + Space/Enter checkboxes):
  ```bash
  just github-select-ui
  ```

Private repo modes:

| Mode | What gets sent to Vela |
| --- | --- |
| `named` | Project name, architecture, stack, highlights, and optional public website URL in `extra.url` (auto-inferred from GitHub's Website field if set). Private repo URL stays local. |
| `anonymized` *(default)* | Languages, frameworks, architecture patterns, and anonymized impact. No project/company name or URL. |
| `exclude` | Skipped completely. |

## Privacy & local files

- `workspace/` (cloned repos, manifest, selection, digest) and `context/` (optional per-repo notes and offline `super-context.md`) are gitignored by default.
- Source code and `.env` files stay on your machine—Vela only receives the structured proposals you review and approve.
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
just check-context       # check local context/super-context.md for leaks
just clean-workspace     # delete cloned repos and index cache (keeps context/)
```
