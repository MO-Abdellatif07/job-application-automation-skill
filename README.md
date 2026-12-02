# Job Application Automation Skill

A universal, **PII-free**, cross-platform Antigravity skill for automating job discovery, tailored resume/cover-letter PDF generation, conflict-free ATS submissions, recruiter/TA contact research, high-fit outreach drafting, and daily pipeline reporting across any role, seniority level, industry, or global market.

---

## Features

- **Zero Personal Data in the Skill:** All candidate identity, career history, work authorization, CVs, and trackers live in user-owned workspace folders (`profile/`, `tracker/`, `cv/`, `applications/`, `reports/`), making the skill safe to share or version-control publicly.
- **First-Run Workspace Bootstrap:** Includes starter markdown and HTML/CSS templates in `resources/` so any user can initialize a clean workspace from scratch.
- **Search-and-List First + Recency Ranking:** Scans configured boards, scores against a customizable Fit `1–5` rubric, sorts by Freshness Tier (`<1h` through `<21d`), and queues sequential `#` IDs before opening ATS forms.
- **Deterministic HTML-to-PDF Tailoring:** Cross-platform `scripts/render_pdf.py` detects Chrome, Edge, or Chromium on Windows, macOS, and Linux to render pixel-accurate 1-page or 2-page resumes/CVs and 1-page cover letters.
- **Conflict-Free Sequential ATS Protocol:** Eliminates shared-host cookie/session collisions (SAP SuccessFactors, Workday, iCIMS, Taleo, etc.), handles automatic browser upload-sandbox wipes across turns, replaces stale profile CVs, and triple-verifies submissions.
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
│   └── render_pdf.py                        # Cross-platform headless Chrome/Edge/Chromium PDF renderer
└── resources/
    ├── application_vault.template.md        # Blank factual candidate profile template
    ├── target_criteria.template.md          # Blank roles, markets, commute tiers & Fit 1–5 rubric
    ├── job_tracker.template.md              # Blank numbered pipeline & recruiter directory template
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
