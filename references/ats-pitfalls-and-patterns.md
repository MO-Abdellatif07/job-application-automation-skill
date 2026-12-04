# ATS Pitfalls & Verified Patterns

Field-tested failure modes and reliable fixes observed across enterprise and startup Applicant Tracking Systems (ATS), browser sandboxes, email CLIs, and recruiter research.

---

## 1. Shared Multi-Tenant ATS Domain Collisions
- **Symptom:** Opening applications for multiple employers at once (especially **SAP SuccessFactors** hosts like `career55.*` or `career5.*`, or shared Workday/iCIMS/Taleo/Greenhouse/Lever/SmartRecruiters/Rexx tenants) causes cookies or server sessions to collide and silently clears pre-filled forms in background tabs.
- **Fix:** Process portals **strictly one job / one tab at a time**. Always close the current employer's portal tab before navigating to or launching a browser subagent for the next job. Do not run parallel application-filling subagents.

## 2. Automatic Wipe of `browser_sandbox/uploads/`
- **Symptom:** PDFs staged in `<Artifact Directory Path>/browser_sandbox/uploads/` disappear on a multi-step application or after pausing for user login.
- **Root Cause:** The browser sandbox wipes `uploads/` automatically on **cross-domain navigation** (e.g., job board -> company career site -> external ATS host) and on **subagent turn exit**.
- **Fix:**
  1. Clear `uploads/` and stage **only** the current job's PDFs immediately before launching the browser subagent.
  2. When a subagent pauses (e.g., for user login or missing info), **clear and re-stage the exact PDFs again immediately before sending `send_message`** to resume.

## 3. Blank Final Confirmation Screenshot After Tab Close
- **Symptom:** The browser subagent closes the portal tab right after submitting, causing `BROWSER_HOST_FACTS`'s `latest_screenshot` to show a blank `about:blank` or white page.
- **Fix:** Explicitly instruct every browser subagent to **capture a screenshot of the confirmation banner/page before closing the tab**, and triple-verify via:
  1. Confirmation screenshot
  2. Portal `My Applications` / candidate status view
  3. Confirmation email receipt

## 4. Pre-Populated Profile Document Overwrite Trap
- **Symptom:** On repeat applications to an employer or shared ATS portal (such as SAP SuccessFactors or Workday), the ATS auto-attaches an older CV/cover letter saved from a previous application instead of the newly tailored PDFs.
- **Fix:** Always instruct the browser subagent to inspect all uploaded-document slots even when they appear populated, delete or replace stale files, and upload the new job-specific tailored PDFs. Verify the uploaded filenames in the UI before clicking final Submit.

## 5. Single-Page Register + Apply Pre-Fill Pattern
- **Symptom:** An ATS portal requires account creation or login on the same page as the application form, stalling the user with manual data entry.
- **Fix:** Pre-fill all safe contact fields, screening answers, and document uploads **first**, leaving **only** the password box (or CAPTCHA) blank so the user only needs to enter credentials and submit.

## 6. Dynamic Supporting Documents (Work Permits, Transcripts, Certificates)
- **Symptom:** Mid-funnel steps dynamically reveal mandatory upload fields (e.g., front side of a residence permit/work visa, enrollment certificate, transcript, or license) that vary by citizenship or student/professional status.
- **Fix:** Store clean, verified PDFs for all common supporting documents locally (paths indexed in `profile/application_vault.md`) and pre-stage only the ones relevant to the active ATS step alongside the tailored resume and cover letter.

## 7. Workday Guest Apply vs. Existing Account Flow
- **Symptom:** Some Workday tenants offer both **Apply Manually / Guest** and **Create Account / Sign In**, while others force email+password creation.
- **Fix:**
  1. Prefer **Apply Manually** over Workday `Autofill with Resume` if parsing scrambles dates/titles, or verify every parsed field carefully afterward.
  2. If account creation or sign-in is mandatory, pause cleanly at the Sign-In gate (never guess passwords), let the user authenticate in the open browser pane, re-stage `uploads/`, and resume via `send_message` in the same browser subagent conversation.

## 8. Email CLI & Draft-Only Outreach Pitfalls
- **Gmail CLI `get` vs. `read`:** Using `gmail readonly read <ID>` can return empty message bodies. Always use `gmail readonly get <ID>` to inspect full headers, HTML/text bodies, recruiter signatures, and confirmation/forwarding receipts.
- **Draft-Only Rule:** When generating follow-up emails (e.g., `gmail mutate create-draft`), create **drafts only**. Never send emails autonomously without explicit user approval.

## 9. Recruiter / TA Research Query Patterns
- **Symptom:** Using raw Boolean strings like `"linkedin.com/in" (<Company> AND recruiting)` in web search tools often triggers search-engine X-ray tutorial summaries instead of actual people.
- **Fix:**
  1. Check confirmation email signatures (`gmail readonly get <ID>`) and the live ATS job posting first — many postings list a direct recruiter/hiring contact name, phone number, or email.
  2. Use natural-language web queries including the company name, city, exact requisition ID or role title, and terms like `recruiter`, `talent acquisition`, or `hiring contact email phone`.
  3. **Zero Fabrication Rule:** Record verified details only. If an email, phone number, or LinkedIn URL cannot be verified, explicitly write `Not public`.

## 10. Single-Writer Tracker & Parallel Tailor Isolation
- **Symptom:** Allowing parallel Scouts, Tailors, ATS Appliers, and Recruiter OSINT workers to edit `tracker/job_tracker.md` concurrently, share `.edge_*_tmp` Chromium profile directories, or write into `<Artifact Directory Path>/browser_sandbox/uploads/` causes duplicate `#`/`ID` numbers, lost tracker rows, headless browser profile-lock failures, and cross-job PDF upload mix-ups.
- **Fix:**
  1. **Single-Writer Tracker Lock:** Only the Coordinator modifies `tracker/job_tracker.md`. Scouts, the Sequential ATS Applier, and Recruiter OSINT workers return structured updates to the Coordinator.
  2. **Isolated Temp-Profile Rendering:** Parallel Tailors work strictly inside `applications/<ID>_<Company>/` and render PDFs exclusively through `scripts/render_pdf.py` (which creates an isolated `tempfile.TemporaryDirectory(prefix="render_pdf_")` per render) — never ad-hoc scripts using shared `.edge_*_tmp` folders.
  3. **Zero Tailor Access to `uploads/`:** Tailors verify rendered PDFs via `read_file` inside `applications/<ID>_<Company>/` and never touch `<Artifact Directory Path>/browser_sandbox/uploads/`.

## 11. Producer–Consumer Queue, Auto-Submit & Blocked-Tab Hygiene
- **Symptom:** Waiting for all 5–10 parallel Tailors to finish before starting ATS submissions stalls the pipeline; conversely, leaving a CAPTCHA- or login-blocked tab open while starting the next job violates the One-Tab Rule and triggers Pattern 1 session collisions.
- **Fix:**
  1. **Immediate Streaming:** Each Tailor emits `TAILORED_READY` as soon as its PDFs pass `read_file` visual verification, feeding a single (`1x`) Sequential ATS Applier queue while remaining Tailors continue in parallel and Recruiter OSINT runs concurrently for already-submitted jobs.
  2. **Auto-Submit When Unblocked:** Submit automatically whenever no login, CAPTCHA, or unconfirmed user-only question blocks the form.
  3. **Blocked-Tab Hygiene:** In unattended/pipelined runs, if a portal hits a CAPTCHA, login, or unconfirmed-question gate, capture a screenshot of the gate, report `Needs User Action` (direct URL + exact blocker) to the Coordinator, and **close the blocked tab before popping the next queued job**.

## 12. Token & Turn Optimization Patterns
- **Deterministic Scout Pre-Filtering & Zero Ad-Hoc Scrapers:** Dumping raw multi-kilobyte HTML/sitemap responses or writing dozens of ad-hoc Python scraper scripts inside Scout loops causes `200K+` context growth and `60+`-step runs (`8M+` tokens per Scout). Fold recurring boards (RSS/Atom, Greenhouse, Lever, Personio XML, national job APIs, configurable HTML listings) into `profile/board_sources.json` and `scripts/scan_boards.py` so Scouts consume compact JSON digests (`<=6 KB`), run at most `<=8` targeted `search_web` gap queries, never call `write_file`, and stay under `<=15` LLM steps.
- **Pre-Flight Liveness Check Before Phase 2:** Run `python scripts/scan_boards.py --preflight <urls...>` on shortlisted URLs before fanning out Tailors so already-filled or expired postings (`HTTP 404/410` or `"has been filled"` / `"no longer available"` / localized equivalents) are archived immediately without wasting Tailor PDF generation or Phase 3 browser turns.
- **Hot/Cold Tracker Separation:** Splitting closed/expired rows (`archive_closed.md`) and verbose contact directories (`recruiter_directory.md`) away from the active tracker (`job_tracker.md`) keeps every Coordinator read under one tool call (`<18 KB` vs `60 KB+`).
- **Direct Single-Domain ATS Batching, Direct CDP Routing & Shared-Tenant Short-Circuit:** Navigating directly to underlying ATS domains avoids Pattern 2 cross-domain upload wipes, while 3-macro-step DOM inspection + batch filling on `Model: "flash"` cuts sequential browser turns from `40–65` down to `~8–14` per application. Route known cross-origin-iframe portals (e.g., Salesforce Sites upload iframes or domains configured in `portal_routing_rules`, flagged `route: "cdp-applier"` by `--preflight`) **directly** to a dedicated short-lived `cdp-applier` subagent (`define_subagent` with `EnableMCPTools: true, EnableWriteTools: true`, `Model: "flash"`, strictly 1 subagent per portal sequentially) on attempt #1 instead of burning a failing `webview_browser` pass first. Never call `brave-cdp` MCP tools or `scripts/brave_cdp.py` inline inside the Coordinator (which replays its ~200K–300K history on every turn and burns `20M+` avoidable cache-read tokens). Finally, apply **Shared-Tenant Gate Short-Circuiting**: once the first job on a shared ATS tenant (e.g., SAP SuccessFactors `company=<TENANT>`, a Workday tenant, or an enterprise career portal) hits a Sign-In gate in a run, immediately mark remaining queued jobs for that exact tenant `Needs User Action` without spawning extra browser/CDP subagents.
