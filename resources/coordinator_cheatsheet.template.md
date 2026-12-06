# Coordinator Lean Cheatsheet (Template)

> **Purpose:** Copy to `profile/coordinator_cheatsheet.md` and keep `<3 KB`. Reading ONLY this file + `tracker/job_tracker.md` on Turn 1 keeps the Coordinator context lean and prevents `100k+` cache-expiry cliffs across multi-step runs.

## Candidate & Defaults (For Quick Scoring & Delegation)
- **Candidate:** `<Full Name>` · `<Degree / Seniority>` · `<Key Domain Strengths>`
- **Languages:** `<e.g., English C1, German B2>`
- **Availability & Work Authorization:** `<e.g., Immediate · 20 hrs/wk or Full-Time · Work permit details>`
- **ATS Defaults:** `<Target rate/salary>`, `<Email>`, `<Phone>`, `<Address>`
- **Static Supporting PDFs (Workspace Root — Read-Only):** `<Transcript.pdf, Certificate.pdf, WorkPermit.pdf>`

## Tracks & Geo Scope (Score Fit 4–5 Only; Skip Fit 1–3)
- **Primary Tracks:** `<Track A, Track B, ...>`
- **Secondary Tracks:** `<Track C, Track D, ...>`
- **Geo Tiers:** `<Local Hubs>` · `<Hybrid Corridor>` · `<Remote Scope>`

## Optimized 4-Stage Pipeline Rules
1. **Phase 1A (Deterministic First + <=2 Lean Gap Scouts):**
   - Run `python scripts/scan_boards.py --scout all --days 7` AND `gmail readonly read "..." --max 15 --json | python scripts/sync_gmail.py --stdin` **once** directly in the Coordinator (retry once on transient HTTP 502).
   - Spawn at most **2** lean `Model="inherit"` gap-search Scouts (`<=4` `search_web` queries each, `<=8` LLM steps, `0` workspace `read_file` calls with criteria passed inline, `write_file` forbidden).
2. **Phase 1B (Tracker + Preflight Redirect/Gate Check):**
   - Update `tracker/job_tracker.md` (Notes `<=140` chars), archive closed/rejected/expired rows to `tracker/archive_closed.md`, run `python scripts/sync_tracker_index.py`, and run `python scripts/scan_boards.py --preflight <urls...>` on the top `5–10` candidates BEFORE Phase 2.
   - Archive `alive: false` postings immediately, use `direct_ats_url`, and mark `known_login_wall: true` shared tenants `Needs User Action` without spawning redundant browser subagents.
3. **Phase 2 (JSON-Driven Tailoring, `Model="inherit"`, up to 2 jobs/Tailor):**
   - Tailors write `applications/<ID>_<Company>/spec.json` and run `python scripts/build_docs.py applications/<ID>_<Company>/spec.json` (HTML + PDFs + page check in 1 command), visually verify both PDFs via `read_file`, and emit `TAILORED_READY`.
4. **Phase 3 & 4 (1x Sequential Browser Applier, `Model="inherit"`, Hard 10-Action Cap):**
   - Stage ONLY the active job's PDFs in `<Artifact Directory Path>/browser_sandbox/uploads/` before every browser turn.
   - **Hard 10-Action Cap:** If a portal has not reached Submit after `<=10` `webview_browser` actions, screenshot, mark `Needs User Action`, close tab, and move on.
   - Run Recruiter OSINT & `gmail mutate create-draft` (never auto-send) concurrently.
5. **Phase 5:** Write `reports/daily_report_YYYY-MM-DD.md`.
