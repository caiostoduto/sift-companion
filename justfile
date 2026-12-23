set shell := ["zsh", "-cu"]

default:
    @just --list

# Show current workspace and context status
status:
    @echo "=== Workspace & Context Status ==="
    @if [ -f workspace/repos/manifest.json ]; then \
        python3 -c 'import json; d=json.load(open("workspace/repos/manifest.json")); s=d.get("summary",{}); print("Manifest user:", d.get("user"), "| Total:", s.get("total",0), "(public:", s.get("public",0), "private:", s.get("private",0), ") | Cloned:", s.get("cloned",0), "| Skipped (size):", s.get("skipped_too_large",0))'; \
    else \
        echo 'Manifest: not yet generated (run `just github-discover` or `just github-sync`)'; \
    fi
    @if [ -f workspace/index/github-summary.md ]; then \
        echo "Digest:   workspace/index/github-summary.md (ready)"; \
    else \
        echo 'Digest:   not yet generated (run `just github-index`)'; \
    fi
    @if [ -f context/super-context.md ]; then \
        echo "Context:  context/super-context.md ($(wc -l < context/super-context.md | tr -d ' ') lines)"; \
    else \
        echo "Context:  context/super-context.md not yet created"; \
    fi

# Discover GitHub repos and write workspace/repos/manifest.json without cloning
github-discover *args:
    python3 .agents/skills/github-repos/scripts/discover_and_sync.py --discover-only {{args}}

# Discover, shallow-clone into public/ & private/, and collect authored PR/commit metadata
github-sync *args:
    python3 .agents/skills/github-repos/scripts/discover_and_sync.py {{args}}

# Generate structural digest (workspace/index/github-digest.json + github-summary.md)
github-index *args:
    python3 .agents/skills/github-repos/scripts/index_repos.py {{args}}

# Initialize/sync workspace/repos/selection.json (auto-excludes 0-commit repos) and print summary
github-select *args:
    python3 .agents/skills/github-repos/scripts/select_repos.py sync {{args}}

# Open interactive terminal selector (arrow keys + checkboxes) for repos & private disclosure
github-select-ui *args:
    uv run .agents/skills/github-repos/scripts/select_tui.py {{args}}

# Exclude one or more repos from analysis (pass --delete-clone to also remove local clone)
github-exclude *args:
    python3 .agents/skills/github-repos/scripts/select_repos.py exclude {{args}}
    python3 .agents/skills/github-repos/scripts/index_repos.py

# Re-include one or more repos for analysis
github-include *args:
    python3 .agents/skills/github-repos/scripts/select_repos.py include {{args}}
    python3 .agents/skills/github-repos/scripts/index_repos.py

# Set private-repo disclosure mode: named | anonymized | exclude (optional --public-url)
github-disclosure *args:
    python3 .agents/skills/github-repos/scripts/select_repos.py disclosure {{args}}
    python3 .agents/skills/github-repos/scripts/index_repos.py

# Run full GitHub acquisition pipeline (sync + select + index)
github-all *args:
    just github-sync {{args}}
    just github-select
    just github-index

# Extract text from local PDF, DOCX, YAML, MD, or TXT resumes/transcripts (default: workspace/imports/)
import-extract *args:
    uv run .agents/skills/resume-import/scripts/extract_docs.py {{args}}

# Open LinkedIn login in a persistent browser profile (workspace/browser-profile)
linkedin-login:
    python3 .agents/skills/linkedin/scripts/export_linkedin.py --login-only

# Export LinkedIn profile and /details/ sections via playwright-cli
linkedin-export *args:
    python3 .agents/skills/linkedin/scripts/export_linkedin.py {{args}}

# Validate context/linkedin-draft.md against LinkedIn character limits & privacy rules
linkedin-check *args:
    python3 .agents/skills/linkedin/scripts/check_linkedin_draft.py {{args}}

# Open a job application URL in a headed browser and inspect its form fields
job-apply-open url *args:
    python3 .agents/skills/job-apply/scripts/inspect_form.py open {{url}} {{args}}

# Re-snapshot and inspect the current page of the open job-apply browser session
job-apply-inspect *args:
    python3 .agents/skills/job-apply/scripts/inspect_form.py inspect {{args}}

# Close the job-apply browser session
job-apply-close:
    python3 .agents/skills/job-apply/scripts/inspect_form.py close

# Validate context/super-context.md structure and scan for secrets or leaked private repo URLs
check-context *args:
    python3 .agents/skills/super-context/scripts/check_context.py {{args}}

# Remove downloaded repos and index cache (keeps generated context/)
clean-workspace:
    rm -rf workspace/repos workspace/index
