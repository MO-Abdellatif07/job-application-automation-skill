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
