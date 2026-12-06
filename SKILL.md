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
| `tracker/job_tracker.md` | User Data | Hot active pipeline (`Shortlisted`, `Applied`, `Needs User Action`, `Interview`) with concise `<=140`-char notes |
| `tracker/archive_closed.md` | User Data | Cold archive of rejected, expired, and Fit-skipped rows + older search logs |
| `tracker/recruiter_directory.md` | User Data | Full verified Recruiter & TA contact directory |
| `tracker/seen_ids.json` | Generated | Compact machine deduplication index (`sync_tracker_index.py`) |
| `scripts/` | Optional CLI | Deterministic board scanner (`scan_boards.py`), index sync (`sync_tracker_index.py`), and PDF renderer (`render_pdf.py`) |
| `cv/src/` | User Data | Master HTML/CSS templates grouped by role track & language |
| `applications/<ID>_<Company>/` | User Data | Job-specific tailored HTML + verified PDFs |
| `reports/daily_report_YYYY-MM-DD.md` | User Data | Daily run summary (submitted, blocked, queued) |

> [!CAUTION]
> Treat the user's original source files (base resumes/CVs, transcripts, diplomas, work permits, certificates) as **strictly read-only**. Never modify, rename, or move them.

---

## Execution Protocol (4-Stage Pipelined Multi-Agent Workflow)

### Phase 0: First-Time Bootstrap & Vault Load
1. Check whether `profile/application_vault.md`, `profile/target_criteria.md`, and `tracker/job_tracker.md` exist.
   - **If missing (new workspace):** Copy starter skeletons from [application_vault.template.md](./resources/application_vault.template.md), [target_criteria.template.md](./resources/target_criteria.template.md), [board_sources.template.json](./resources/board_sources.template.json), [job_tracker.template.md](./resources/job_tracker.template.md), [archive_closed.template.md](./resources/archive_closed.template.md), and [recruiter_directory.template.md](./resources/recruiter_directory.template.md) into `profile/` and `tracker/`. Copy [cv.template.html](./resources/cv.template.html), [cv_style.css](./resources/cv_style.css), [cover_letter.template.html](./resources/cover_letter.template.html), and [letter_style.css](./resources/letter_style.css) into `cv/src/` and `applications/` if needed, and optionally copy helper scripts from `scripts/` into workspace `scripts/` (or invoke them directly from the skill's `scripts/` folder). Interview the user to populate their factual vault and criteria before searching.
   - **If present:** For token-lean recurring runs, read **`profile/coordinator_cheatsheet.md`** (when present) and `tracker/job_tracker.md` instead of loading full `application_vault.md`, `target_criteria.md`, `target_companies.md`, and `ats-pitfalls-and-patterns.md` into the Coordinator's context. (Only read full vault/criteria when bootstrapping or answering detailed profile questions.)

### Phase 1A: Deterministic Board & Gmail Sync + <=2 Lean Gap Scouts
Run deterministic Python scripts **once** directly in the Coordinator before spawning any Scout LLM turns:
1. **Deterministic Board & Inbox Sync (0 Scout Tokens):** Run `python scripts/scan_boards.py --scout all --days 7` (plus `--safety-net` for Track L if needed) and `gmail readonly read "newer_than:7d -in:sent -in:drafts (Bewerbung OR application OR Eingangsbestätigung OR Absage OR Interview)" --max 15 --json | python scripts/sync_gmail.py --stdin` directly in the Coordinator. This returns compact (`<=6 KB`) deduplicated job candidates and categorized Gmail receipts/rejections/interviews in 2 commands instead of 40+ Scout turns.
2. **<=2 Lean Gap-Search Scouts (`Model: "inherit"`):** Spawn at most **2** read-only gap-search Scouts for boards `scan_boards.py` cannot scrape directly (e.g., LinkedIn, direct OEM/research portals, StepStone gaps). Pass their 5-line criteria inline so they execute **`0` workspace `read_file` calls**, at most **`<=4` `search_web` queries** each, **`<=8` LLM steps**, and **never write files** (`write_file` forbidden).
3. **Strict Scout Isolation:** Scouts never open application forms and **never edit `tracker/job_tracker.md`**. Each Scout returns a structured list of discovered roles (`title`, `company`, `req_id`, `location`, `work_mode`, `track`, `language`, `posted_age`, `freshness_tier`, `preliminary_fit`, `source_board`, `direct_url`, `recruiter_hint`).

### Phase 1B: Single-Writer Coordinator (Deduplicate, Score, Sort & Shortlist)
Only the **Single-Writer Coordinator** writes to `tracker/job_tracker.md`, `tracker/archive_closed.md`, and `tracker/recruiter_directory.md`:
1. Merge all Scout candidate lists and email status updates.
2. Deduplicate strictly against **both** active (`tracker/job_tracker.md`) and cold archive (`tracker/archive_closed.md` / `tracker/seen_ids.json`) rows matching normalized company + req ID or canonical URL.
3. Move closed/expired/rejected/skipped rows into `tracker/archive_closed.md` and keep `tracker/job_tracker.md` lean (`<=140`-char notes). Refresh `tracker/seen_ids.json` via `sync_tracker_index.py` when present.
4. Score each new candidate against the **Fit 1–5** rubric in `profile/target_criteria.md` and discard/log-skip any role below the configured minimum cutoff.
5. Sort qualified roles strictly by **Freshness Tier** first (`< 1h` -> `< 24h` -> `< 7d` -> `< 14d` -> `< 21d`), then by Fit Score (`5` -> `4`).
6. Assign sequential `#` and `ID` numbers, run **`python scripts/scan_boards.py --preflight <url1> <url2> ...`** on the top **`5–10`** shortlisted URLs **before Phase 2** to archive expired/filled postings (`alive: false`), resolve redirects into `direct_ats_url`, and detect `known_login_wall` / `shared_tenant` hints, then write `Shortlisted` rows (and Gmail status updates) to `tracker/job_tracker.md`.

### Phase 2: Parallel Per-Job Tailoring (5–10 Shortlisted Jobs)
Fan out parallel Tailor workers across up to **`5–10`** shortlisted jobs per run (pairing up to `2` jobs per `Model: "inherit"` Tailor worker to reduce redundant file-read overhead while writing strictly per job):
1. Each Tailor writes strictly inside each job's assigned directory `applications/<ID>_<Company>/` (using pre-extracted vault summary context where provided).
2. **JSON-Driven Fast Path (`scripts/build_docs.py`):** When `scripts/build_docs.py` exists, write a compact `applications/<ID>_<Company>/spec.json` (100% factual from `profile/application_vault.md`; DE default in Germany, EN for English-only postings) and run `python scripts/build_docs.py applications/<ID>_<Company>/spec.json` to render both HTMLs and PDFs + check exact page counts (`2`-page CV + `1`-page Cover Letter) in 1 command. (Fall back to raw HTML + `render_pdf.py` only for custom layouts.)
3. Tailor bullets, summary headline, keyword alignment, and cover letter cleanly using **only 100% factual details** from `profile/application_vault.md`. Match regional page-length norms (e.g., `1 page` US/startup resume or `2 pages` European/academic/senior CV; `1 page` cover letter).
4. Render PDFs **exclusively and deterministically** using [`scripts/render_pdf.py`](./scripts/render_pdf.py) (which isolates browser temp profiles via `tempfile.TemporaryDirectory`; never share `.edge_*_tmp` directories across Tailors):
   ```bash
   python scripts/render_pdf.py --pair cv_job.html Resume_Job.pdf --pair letter_job.html Cover_Letter_Job.pdf
   ```
5. **Mandatory Visual Verification:** Open both generated PDFs via `read_file` and verify exact page count, zero clipped lines, clean margins, and no awkward orphan page breaks.
6. **Tailor Isolation & Immediate Streaming:** Tailors must **never** touch `tracker/job_tracker.md` or `<Artifact Directory Path>/browser_sandbox/uploads/`. Immediately upon passing `read_file` verification for each job, the Tailor emits `TAILORED_READY` (job `ID`, company, direct URL, verified PDF paths) to the Producer–Consumer queue without waiting for peer Tailors.

### Phase 3: Producer–Consumer 1x Sequential ATS Applier
Review [`references/ats-pitfalls-and-patterns.md`](./references/ats-pitfalls-and-patterns.md) whenever handling complex ATS forms. A single (`1x`) Sequential ATS Applier (built-in **`browser` subagent** on `Model: "inherit"` only — do not use Brave or Brave CDP) consumes `TAILORED_READY` items immediately as they arrive:
1. **One Portal / One Tab at a Time:** Process strictly **one job / one ATS portal / one browser tab at a time**. Never run parallel application `browser` subagents or leave multiple application tabs open simultaneously. Shared multi-tenant ATS hosts share cookies/session state across tabs and wipe pre-filled forms when another tab loads.
2. **Direct Single-Domain URLs, 3-Macro-Step Batching, Hard 10-Action Cap & Shared-Tenant Short-Circuit:** Navigate directly to `direct_ats_url` from preflight (avoiding marketing/aggregator wrapper hops that wipe `uploads/` mid-turn) and execute portals in **3 macro-steps**: (a) open + full DOM field/attachment inspection, (b) batch-fill text/select/radio inputs + replace stale attachments, (c) verify filenames + Submit + screenshot **before** closing tab. **Hard 10-Action Cap:** If a portal has not reached Submit after `<=10` `webview_browser` actions, capture a screenshot, mark `Needs User Action` (direct URL + blocker), close the tab, and pop the next job. Always invoke the built-in `browser` subagent with **`Model: "inherit"`** (never launch Brave, `brave-cdp` MCP, or `scripts/brave_cdp.py`, and never perform inline browser work inside the Coordinator). If a portal is genuinely blocked by an unresolvable cross-origin upload iframe or `BROWSER_UNAVAILABLE`, mark it `Needs User Action` with the direct URL and blocker. **Shared-Tenant Gate Short-Circuit:** Once the first job on a shared ATS tenant (e.g., SAP SuccessFactors `company=<TENANT>`, a Workday tenant, or an enterprise career portal) hits a Sign-In gate in a run, immediately mark remaining queued jobs for that exact tenant `Needs User Action` without launching redundant `browser` subagents.
3. **Stage Uploads Before Every Turn:** `<Artifact Directory Path>/browser_sandbox/uploads/` is wiped automatically on cross-domain navigation and subagent turn exit. Immediately before launching the browser subagent **and again before every `send_message` resume turn**, clear `uploads/` and copy **only** the active job's verified PDFs (and required supporting PDFs from the vault).
4. **Pre-Fill, Replace Pre-Populated Files & Auto-Submit When Unblocked:**
   - Fill all safe personal, work-authorization, compensation, and screening fields from `profile/application_vault.md` and attach staged PDFs.
   - On repeat ATS portals that remember earlier candidate profiles, explicitly inspect attached files and **replace** older CVs/letters with the current job's tailored PDFs.
   - **Submit automatically** whenever no login, CAPTCHA, or unconfirmed user-only question blocks submission. **When you reach a Review/Summary page, click Submit immediately—do not spend extra steps reviewing or re-reading the review page.**
   - **Blocked Gate Protocol:** Never guess/store user passwords or attempt to bypass CAPTCHAs / anti-bot challenges. If blocked by login, CAPTCHA, or an unconfirmed user-only question, capture a screenshot of the gate, report `Needs User Action` (direct URL + exact blocker) to the Coordinator, and **close the blocked tab before popping the next queued job** in unattended/pipelined runs (in interactive mode awaiting immediate user login, pause cleanly on that single tab before opening any other portal).
5. **Screenshot Before Closing & Report to Coordinator:**
   - Always capture a screenshot of the final confirmation screen **before** closing the portal tab.
   - Close the completed portal tab cleanly before popping the next `TAILORED_READY` job.
   - Report submission status, confirmation screenshot path, and portal dashboard state back to the **Single-Writer Coordinator** (which updates `tracker/job_tracker.md` and triggers Phase 4 for that job).

### Phase 4: Parallel Recruiter OSINT & Gmail Drafts
Runs concurrently for each job **as soon as Phase 3 finishes submitting it** (plus any newly shortlisted roles as queued):
1. Research the recruiter, Talent Acquisition partner, or hiring manager (**Name, Role/Title, Email, Phone, LinkedIn/Profile URL**) from:
   - Application confirmation emails (`gmail readonly get <ID>`)
   - Live job posting contact footers
   - Natural-language web searches (`"<Company> <Job ID or Role> recruiting contact OR talent acquisition email phone"`; avoid raw `"linkedin.com/in"` Boolean X-ray strings).
2. **Zero Fabrication:** Never fabricate missing fields — write `Not public` for unverified emails, phones, or URLs.
3. For every submitted high-fit role (e.g., `Fit 5` or direct-email applications per `target_criteria.md`):
   - Create a concise, personalized **draft** follow-up email via `gmail mutate create-draft` — **never** auto-send emails without explicit user approval.
   - Prepare a short LinkedIn connection note (`<= 300` characters) referencing the exact requisition ID and role title.
4. Return all verified contacts, LinkedIn notes, and Gmail draft IDs to the **Single-Writer Coordinator** to update `Active Pipeline` (`Recruiter / TA Contact` column) in `tracker/job_tracker.md` and the full directory in `tracker/recruiter_directory.md`.

### Phase 5: Daily Report, Receipt Verification & Sidecar Sync
1. **Triple-Verify & Write Report:** The Coordinator reconciles confirmation screenshots, portal `My Applications` statuses, and Gmail confirmation receipts (`gmail readonly search` / `gmail readonly get <ID>`), then writes or updates `reports/daily_report_YYYY-MM-DD.md` summarizing:
   - Applications submitted automatically during the run (with verified confirmation evidence)
   - Applications stuck / blocked requiring user action (exact gate + direct link)
   - Inbox updates & high-fit follow-up drafts created (never auto-sent)
   - Fresh shortlisted pipeline sorted by Freshness Tier and Fit Score
2. **Sidecar Sync:** If the user maintains a scheduled automation/sidecar configuration (`sidecar.json`), keep its prompt, target tracks/boards, and domain-scoped `read_url(...)` / `command(...)` permissions aligned with `profile/target_criteria.md`, and validate JSON syntax after any edit.
