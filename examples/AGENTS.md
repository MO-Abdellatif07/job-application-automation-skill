# Job Application Workspace Guardrails

For job-search bootstrapping, board scanning, resume/cover-letter tailoring, ATS submission, recruiter research, outreach drafting, or reporting, load and follow the `job-application-automation` skill.

## Non-Negotiable Invariants
- **Read-Only Source Docs:** Never modify, rename, or move the user's original uploaded resume, transcript, or certificate files.
- **Sequential Portal Rule:** Process strictly **one ATS portal / one browser tab at a time**. Close each completed portal tab before opening the next to prevent shared-host session collisions.
- **Sandbox Upload Staging:** Clear `<Artifact Directory Path>/browser_sandbox/uploads/` and stage only the current job's PDFs immediately before every browser `invoke_subagent` and `send_message` turn.
- **Pre-Populated Document Check:** Explicitly inspect and replace older auto-attached resumes on repeat ATS portals with the new job-tailored PDFs.
- **Screenshot Before Close:** Always capture the confirmation screen **before** closing the portal tab, and verify submission via screenshot, portal status, and email receipt where available.
- **Gates & Honesty:** Never bypass CAPTCHAs, guess/store passwords, auto-send emails without explicit user approval, or fabricate missing recruiter contact fields (mark `Not public`).
- **Document Verification:** Visually verify rendered PDF page counts and layout via `read_file` before uploading.

## Pipelined Multi-Agent Architecture & Token-Efficiency Invariants
- **4-Stage Pipeline:** Daily and interactive runs execute the 4-stage pipeline defined in `job-application-automation`:
  1. **Phase 1A (Deterministic Scan + 3 Parallel Scouts):** Scouts run deterministic Python pre-filtering (`scripts/scan_boards.py` against `tracker/seen_ids.json`) first rather than reading raw `>46 KB` HTML/sitemap dumps into LLM context, then return structured candidates and inbox updates without touching `tracker/job_tracker.md`.
  2. **Phase 1B (Single-Writer Coordinator & Hot/Cold Tracker):** Only the Coordinator updates `tracker/job_tracker.md` (hot active pipeline, concise `<=140`-char notes), moves closed/rejected/skipped rows to `tracker/archive_closed.md` and full contact tables to `tracker/recruiter_directory.md`, refreshes `tracker/seen_ids.json`, scores Fit `4–5`, sorts by Freshness Tier then Fit Score, and queues **`5–10`** top jobs per run.
  3. **Phase 2 (Parallel Per-Job Tailoring):** Fan out Tailor workers (up to `2` jobs per worker on `flash` tier for lean cold starts, each writing strictly inside its assigned `applications/<ID>_<Company>/`), render PDFs exclusively via `scripts/render_pdf.py` (isolated temp profiles), verify page count and layout via `read_file`, and immediately emit `TAILORED_READY` without waiting for peer Tailors.
  4. **Phase 3 & 4 (Producer–Consumer Streaming):** Stream each `TAILORED_READY` job immediately to **1x Sequential ATS Applier** (strictly one job / one portal / one tab at a time, navigating directly to single-domain ATS URLs and using 3-macro-step form batching, or standalone CDP browser control when `webview_browser` is unavailable) and launch parallel **Recruiter OSINT & Gmail Drafts** (`gmail mutate create-draft`, never auto-send) concurrently as each application completes.
- **Single-Writer Tracker:** Only the Coordinator modifies `tracker/job_tracker.md`, `tracker/archive_closed.md`, and `tracker/recruiter_directory.md` across all phases.
- **Tailor Isolation:** Tailor workers write strictly inside their assigned `applications/<ID>_<Company>/` directory and must **never** touch `tracker/job_tracker.md`, `<Artifact Directory Path>/browser_sandbox/uploads/`, or shared `.edge_*_tmp` directories.
- **Unblocked Auto-Submit & Gate Stop:** The Sequential ATS Applier submits automatically whenever no login, CAPTCHA, or unconfirmed user-only question blocks submission. When stopped at a CAPTCHA, login, or user-only gate, it captures a gate screenshot, reports `Needs User Action` (direct URL + exact blocker) to the Coordinator, and **closes the blocked tab before popping the next queued job** in unattended/pipelined mode.
