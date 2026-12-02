---
name: job-application-automation
description: >-
  Universal end-to-end job-search and application automation workflow for any
  job seeker, role, seniority, industry, and global market. Use when
  bootstrapping a candidate vault and tracker, scanning job boards by recency
  and fit score, syncing email application receipts, generating tailored
  HTML-to-PDF resumes/CVs and cover letters, applying sequentially across ATS
  portals without session collisions, researching recruiter/TA contacts,
  drafting high-fit follow-up emails, or generating daily pipeline reports.
---

# Universal Job Application Automation

End-to-end, PII-free workflow for running an organized, high-precision job search across any role, seniority level, industry, and geographic market. All personal candidate data stays strictly inside user-owned workspace directories (`profile/`, `tracker/`, `cv/`, `applications/`, `reports/`), separate from this skill.

---

## Workspace Layout Convention

| Path | Ownership | Purpose |
|---|---|---|
| `profile/application_vault.md` | User Data | Single factual source of truth (contact, work auth, experience, Q&A, docs) |
| `profile/target_criteria.md` | User Data | Target roles, contract types, market/page rules, location tiers, Fit 1–5 rubric |
| `tracker/target_companies.md` | User Data | Curated target companies, career portals, and regional/remote targets |
| `tracker/job_tracker.md` | User Data | Sequential `#` numbered pipeline, recruiter/TA directory, closed/skipped log |
| `cv/src/` | User Data | Master HTML/CSS templates grouped by role track & language |
| `applications/<ID>_<Company>/` | User Data | Job-specific tailored HTML + verified PDFs |
| `reports/daily_report_YYYY-MM-DD.md` | User Data | Daily run summary (submitted, blocked, queued) |

> [!CAUTION]
> Treat the user's original source files (base resumes/CVs, transcripts, diplomas, work permits, certificates) as **strictly read-only**. Never modify, rename, or move them.

---

## Execution Protocol (Phases 0–5)

### Phase 0: First-Time Bootstrap & Vault Load
1. Check whether `profile/application_vault.md`, `profile/target_criteria.md`, and `tracker/job_tracker.md` exist.
   - **If missing (new workspace):** Copy starter skeletons from [resources/](./resources/application_vault.template.md), [target_criteria.template.md](./resources/target_criteria.template.md), and [job_tracker.template.md](./resources/job_tracker.template.md) into `profile/` and `tracker/`. Copy [cv.template.html](./resources/cv.template.html), [cv_style.css](./resources/cv_style.css), [cover_letter.template.html](./resources/cover_letter.template.html), and [letter_style.css](./resources/letter_style.css) into `cv/src/` and `applications/` if needed. Interview the user to populate their factual vault and criteria before searching.
   - **If present:** Read `profile/application_vault.md`, `profile/target_criteria.md`, `tracker/target_companies.md`, and `tracker/job_tracker.md`. Verify paths to supporting PDFs (transcripts, work authorization, certificates) listed in the vault.

### Phase 1: Inbox Sync & Search-and-List First
1. **Sync Email Receipts & Updates (if an email tool/CLI is connected):**
   - Search recent employer receipts, assessment invites, and rejections.
   - If using the `gmail` CLI, always fetch full messages with `gmail readonly get <ID>` (never `gmail readonly read <ID>`, which returns empty bodies). See [ATS Pitfalls & Patterns](./references/ats-pitfalls-and-patterns.md).
2. **Search & List Before Opening Any Portals:**
   - Scan the user's configured boards (e.g., LinkedIn, Indeed, Glassdoor, Wellfound, StepStone, Seek, Reed, university boards, and direct company career pages).
   - Score every candidate role against the user's **Fit 1–5** rubric in `profile/target_criteria.md` and skip any role below their configured minimum cutoff.
   - Sort qualified opportunities strictly by **Freshness Tier** first (`< 1h` -> `< 24h` -> `< 7d` -> `< 14d` -> `< 21d`), then by Fit Score (`5` -> `4`).
   - Record all shortlisted roles in `tracker/job_tracker.md` with sequential `#` numbering **before** opening any ATS application form.

### Phase 2: Per-Job Tailored Resume/CV & Cover Letter
1. Create a dedicated job directory `applications/<ID>_<Company>/`.
2. Select the closest base HTML template from `cv/src/` (or `./resources/`) matching the role track and **the language of the job posting**.
3. Tailor bullets, summary headline, keyword alignment, and cover letter cleanly using **only 100% factual details** from `profile/application_vault.md`. Match regional page-length norms (e.g., `1 page` US/startup resume or `2 pages` European/academic/senior CV; `1 page` cover letter).
4. Render PDFs deterministically using [`scripts/render_pdf.py`](./scripts/render_pdf.py):
   ```bash
   python scripts/render_pdf.py --pair cv_job.html Resume_Job.pdf --pair letter_job.html Cover_Letter_Job.pdf
   ```
5. **Mandatory Visual Verification:** Open both generated PDFs via `read_file` and verify exact page count, zero clipped lines, clean margins, and no awkward orphan page breaks before staging for upload.

### Phase 3: Strict Sequential One-Portal / One-Tab Execution
Review [`references/ats-pitfalls-and-patterns.md`](./references/ats-pitfalls-and-patterns.md) whenever handling complex ATS forms.

1. **One Portal / One Tab at a Time:** Never run parallel application browser subagents or leave multiple application tabs open simultaneously. Shared multi-tenant ATS hosts share cookies/session state across tabs and wipe pre-filled forms when another tab loads.
2. **Stage Uploads Before Every Turn:** `<Artifact Directory Path>/browser_sandbox/uploads/` is wiped automatically on cross-domain navigation and subagent turn exit. Immediately before launching a browser subagent **and again before every `send_message` resume turn**, clear `uploads/` and copy **only** the active job's PDFs (and required supporting PDFs from the vault).
3. **Pre-Fill First & Replace Pre-Populated Files:**
   - Fill all safe personal, work-authorization, compensation, and screening fields from `profile/application_vault.md` and attach staged PDFs before pausing at login, password, or CAPTCHA gates.
   - On repeat ATS portals that remember earlier candidate profiles, explicitly inspect attached files and **replace** older CVs/letters with the current job's tailored PDFs.
   - Never guess/store user passwords or attempt to bypass CAPTCHAs / anti-bot challenges. If blocked, leave the single paused tab clean, report the exact blocker + direct URL to the user, and wait or skip before opening any other portal.
4. **Screenshot Before Closing & Triple-Verify:**
   - Always instruct the browser subagent to capture a screenshot of the final confirmation screen **before** closing the portal tab.
   - Close the completed portal tab cleanly before opening the next employer's portal.
   - Triple-verify submissions where possible: **(1)** final confirmation screenshot, **(2)** portal `My Applications` dashboard status, and **(3)** confirmation email receipt.

### Phase 4: Recruiter / TA Research & High-Fit Outreach Drafts
1. For every submitted and newly shortlisted role, research the recruiter, Talent Acquisition partner, or hiring manager (**Name, Role/Title, Email, Phone, LinkedIn/Profile URL**) from:
   - Application confirmation emails (`gmail readonly get <ID>`)
   - Live job posting contact footers
   - Natural-language web searches (`"<Company> <Job ID or Role> recruiting contact OR talent acquisition email phone"`; avoid raw `"linkedin.com/in"` Boolean X-ray strings).
2. Never fabricate missing fields — write `Not public` for unverified emails, phones, or URLs.
3. Update both `Active Pipeline` (`Recruiter / TA Contact` column) and `Recruiter & Talent Acquisition Directory` in `tracker/job_tracker.md`.
4. For every submitted top-fit role (e.g., `Fit 5` or user threshold in `target_criteria.md`):
   - Create a concise, personalized **draft** follow-up email (e.g., `gmail mutate create-draft`) — **never** auto-send emails without explicit user approval.
   - Prepare a short LinkedIn connection note (`<= 300` characters) referencing the exact requisition ID and role title.

### Phase 5: Daily Report & Scheduled Automation Sync
1. Write or update `reports/daily_report_YYYY-MM-DD.md` summarizing:
   - Applications submitted during the run (with verified confirmation evidence)
   - Applications paused / blocked requiring user action (exact gate + direct link)
   - Fresh shortlisted pipeline sorted by Freshness Tier and Fit Score
2. If the user maintains a scheduled automation/sidecar configuration, update its allowed URL/domain list and prompt whenever new job boards, search queries, or criteria are added, and validate the JSON syntax after editing.
