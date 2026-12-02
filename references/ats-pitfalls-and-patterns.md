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
