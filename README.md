# Job Application Automation Skill

A universal, **PII-free**, cross-platform Antigravity skill for automating job discovery, tailored resume/cover-letter PDF generation, conflict-free ATS submissions, recruiter/TA contact research, high-fit outreach drafting, and daily pipeline reporting across any role, seniority level, industry, or global market.

---

## Features

- **Zero Personal Data in the Skill:** All candidate identity, career history, work authorization, CVs, and trackers live in user-owned workspace folders (`profile/`, `tracker/`, `cv/`, `applications/`, `reports/`), making the skill safe to share or version-control publicly.
- **First-Run Workspace Bootstrap:** Includes starter markdown and HTML/CSS templates in `resources/` so any user can initialize a clean workspace from scratch.
- **Pipelined Multi-Agent Execution:** Runs deterministic Python pre-filtering (`scripts/scan_boards.py` + `seen_ids.json`) alongside 3 read-only scouts (capped at `<=15` steps, zero ad-hoc scraper writing), a Single-Writer Coordinator maintaining a hot/cold tracker split (`job_tracker.md` + `archive_closed.md` + `recruiter_directory.md`) and `--preflight` liveness/routing checks before tailoring, parallel `flash`-tier Tailors (up to 2 jobs/worker), direct single-domain ATS batching (with isolated per-portal `cdp-applier` subagents and shared-tenant Sign-In short-circuiting), and concurrent Recruiter OSINT & outreach drafting.
- **Deterministic HTML-to-PDF Tailoring:** Cross-platform `scripts/render_pdf.py` detects Chrome, Edge, or Chromium on Windows, macOS, and Linux using isolated temp profiles to render pixel-accurate 1-page or 2-page resumes/CVs and 1-page cover letters.
- **Conflict-Free Sequential ATS Protocol:** Eliminates shared-host cookie/session collisions (SAP SuccessFactors, Workday, iCIMS, Taleo, etc.), handles automatic browser upload-sandbox wipes across turns, replaces stale profile CVs, auto-submits when unblocked, and closes blocked tabs cleanly before advancing.
- **Honest Recruiter OSINT & Draft-Only Outreach:** Captures verified TA contacts without fabrication (`Not public` when unavailable) and prepares high-fit email drafts without ever auto-sending.

---

## Directory Structure

```text
job-application-automation/
├── SKILL.md                                 # Core 6-phase runbook (YAML frontmatter + Phases 0–5)
├── README.md                                # Installation & quick-start guide (this file)
├── LICENSE                                  # MIT License
├── .gitignore                               # Ignores local Python cache and OS metadata
├── examples/
│   └── AGENTS.md                            # Optional generic workspace guardrails example
├── references/
│   └── ats-pitfalls-and-patterns.md         # Multi-ATS session, upload, email-CLI, & OSINT playbook
├── scripts/
│   ├── render_pdf.py                        # Cross-platform headless Chrome/Edge/Chromium PDF renderer
│   ├── scan_boards.py                       # Config-driven deterministic board scanner (RSS/Greenhouse/Lever/Personio/HTML) & --preflight checker
│   ├── sync_tracker_index.py                # Generates compact tracker/seen_ids.json deduplication index
│   ├── brave_cdp.py                         # Cross-platform standalone CDP browser controller (One-Tab mode)
│   └── brave_mcp_server.py                  # Pure-Python stdio MCP server wrapping brave_cdp.py
└── resources/
    ├── application_vault.template.md        # Blank factual candidate profile template
    ├── target_criteria.template.md          # Blank roles, markets, commute tiers & Fit 1–5 rubric
    ├── board_sources.template.json          # Example board/RSS/ATS scanner config for scan_boards.py
    ├── job_tracker.template.md              # Hot active pipeline tracker template
    ├── archive_closed.template.md           # Cold archive template for closed/rejected/skipped jobs
    ├── recruiter_directory.template.md      # Dedicated verified Recruiter & TA contact directory template
    ├── cv.template.html                     # Clean ATS-friendly starter HTML resume/CV
    ├── cv_style.css                         # Print-ready CSS (A4/Letter adaptable, 1p or 2p)
    ├── cover_letter.template.html           # Clean 1-page starter cover letter HTML
    └── letter_style.css                     # Print-ready cover letter CSS
```

---

## Prerequisites

- **Python 3.9+** (standard library only — zero third-party `pip` dependencies required for `render_pdf.py`)
- **Google Chrome, Microsoft Edge, or Chromium** installed locally for headless HTML-to-PDF rendering
- **Optional:** Connected email CLI/plugin (such as the Antigravity `gmail` plugin) for receipt sync and follow-up drafts

---

## Installation

### Option A: Workspace-Scoped (Recommended for Testing & GitHub Repos)
Copy the `job-application-automation/` folder into your job-hunt workspace (optionally copying `examples/AGENTS.md` to your workspace root):

```text
<your-job-hunt-workspace>/
├── AGENTS.md                                # Optional generic guardrails file
└── .agents/
    └── skills/
        └── job-application-automation/
```

### Option B: Global (All Workspaces)
Copy `job-application-automation/` into your global Antigravity config skills directory:

- **macOS / Linux:** `~/.gemini/config/skills/job-application-automation/`
- **Windows:** `%USERPROFILE%\.gemini\config\skills\job-application-automation\`

### Optional: Standalone CDP Browser MCP (`brave-cdp`)
If you run headless/scheduled automations where the built-in webview is unavailable, you can register `scripts/brave_mcp_server.py` in your `mcp_config.json`:

```json
{
  "mcpServers": {
    "brave-cdp": {
      "command": "python",
      "args": ["/path/to/job-application-automation/scripts/brave_mcp_server.py"]
    }
  }
}
```

---

## Quick Start

1. Open an empty job-hunt workspace folder in Antigravity and ask the agent:
   > *"Set up my job application workspace using `job-application-automation`."*
2. Provide your base resume/CV, work authorization details, target roles, locations/remote preferences, and minimum Fit threshold during onboarding.
3. Ask the agent to scan your target boards, tailor PDFs per job, and run applications sequentially.

---

## Keeping Personal Data Private on GitHub

If you version-control your workspace, add a `.gitignore` like this at the workspace root so personal files never get pushed alongside the skill:

```gitignore
profile/
tracker/
cv/
applications/
reports/
.brave_job_profile/
*.pdf
*.docx
!AGENTS.md
```

---

## Safety & Ethical Guardrails

- **No CAPTCHA / Bot Bypass:** Never bypasses CAPTCHAs, proof-of-work checks, or anti-bot gates.
- **No Credential Storage/Guessing:** Never guesses, fabricates, or saves account passwords.
- **Draft-Only Outreach:** Follow-up emails are created strictly as drafts (`create-draft`); emails are never auto-sent without explicit approval.
- **Factual Integrity:** Resumes and cover letters strictly reflect facts present in `profile/application_vault.md`, and unverified recruiter contact fields are marked `Not public`.

---

## License

Released under the [MIT License](./LICENSE).
