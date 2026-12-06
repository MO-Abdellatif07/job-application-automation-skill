#!/usr/bin/env python3
"""Deterministic, 1-command email inbox digest parser for job-application receipts, rejections, and interviews.

Usage (recommended inside Antigravity sandbox so `gmail` receives managed OAuth):
  gmail readonly read "newer_than:7d -in:sent -in:drafts (application OR receipt OR interview OR rejection OR Bewerbung OR Absage)" --max 15 --json | python scripts/sync_gmail.py --stdin
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone

INTERVIEW_RE = re.compile(
    r"(vorstellungsgespräch|einladung\s+zum|interview|kennenlern|terminvorschlag|"
    r"gesprächstermin|video[-\s]?interview|next\s+step|invite\s+you\s+to|schedule\s+a\s+call)",
    re.I,
)
REJECTION_RE = re.compile(
    r"(absage|leider\s+(können|müssen|nicht|keine)|nicht\s+berücksichtigen|"
    r"anderweitig\s+entschieden|regret\s+to\s+inform|unfortunately|"
    r"not\s+move\s+forward|other\s+candidates|decided\s+not\s+to\s+proceed)",
    re.I,
)
RECEIPT_RE = re.compile(
    r"(eingangsbestätigung|vielen\s+dank\s+für\s+(ihre|deine|die\s+zusendung)|"
    r"bewerbung\s+(ist\s+)?eingegangen|thank\s+you\s+(very\s+much\s+)?for\s+(your\s+)?(applying|application)|"
    r"application\s+(has\s+been\s+)?received|we\s+(have\s+)?received\s+your\s+application|"
    r"bestätigung\s+(ihrer|deiner)\s+bewerbung|erfolgreich\s+übermittelt)",
    re.I,
)
ACTION_RE = re.compile(
    r"(verifizierung|verification\s+code|bestätigen\s+sie\s+ihre\s+e-mail|"
    r"confirm\s+your\s+email|rückfrage|fehlende\s+unterlagen|additional\s+information|"
    r"online[-\s]?test|assessment|einladung\s+zum\s+test)",
    re.I,
)
ALERT_RE = re.compile(
    r"(jobalarm|job\s*alert|neue\s+jobs|passende\s+stellen|empfohlene\s+jobs|stepstone|indeed|linkedin\s+job)",
    re.I,
)


def classify(subject: str, snippet: str, sender: str) -> str:
    text = f"{subject} {snippet}"
    if ALERT_RE.search(f"{sender} {subject}") and not RECEIPT_RE.search(text):
        return "job_alert"
    if INTERVIEW_RE.search(text):
        return "interview"
    if REJECTION_RE.search(text):
        return "rejection"
    if ACTION_RE.search(text):
        return "action_required"
    if RECEIPT_RE.search(text):
        return "receipt"
    return "other"


def parse_message(data: dict) -> dict:
    hdrs = {h.get("name", "").lower(): h.get("value", "") for h in (data.get("payload") or {}).get("headers") or []}
    subject = hdrs.get("subject", "")
    sender = hdrs.get("from", "")
    date = hdrs.get("date", "")
    snippet = (data.get("snippet") or "").strip()[:220]
    return {
        "id": data.get("id", ""),
        "thread_id": data.get("threadId", ""),
        "date": date,
        "from": sender,
        "subject": subject,
        "category": classify(subject, snippet, sender),
        "snippet": snippet,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Parse piped `gmail readonly read ... --json` output into a compact job-sync digest.")
    ap.add_argument("--stdin", action="store_true", help="Read Gmail JSON array from stdin.")
    ap.add_argument("--input", default="", help="Optional path to a Gmail JSON file.")
    ap.add_argument("--self-email", default=os.environ.get("JOB_AGENT_SELF_EMAIL", ""), help="Optional sender email to skip self-sent messages.")
    ap.add_argument("--include-alerts", action="store_true", help="Include job-alert emails.")
    ap.add_argument("--out", default="", help="Optional path to write JSON digest.")
    args = ap.parse_args()

    if args.input:
        with open(args.input, "r", encoding="utf-8-sig") as f:
            raw_text = f.read().strip()
    else:
        raw_text = sys.stdin.read().strip()

    if not raw_text:
        raw_list = []
    else:
        parsed = json.loads(raw_text)
        raw_list = parsed if isinstance(parsed, list) else (parsed.get("messages") or [parsed])

    self_email = (args.self_email or "").strip().lower()
    grouped = {"interview": [], "action_required": [], "rejection": [], "receipt": [], "other": []}
    skipped_self = 0
    skipped_alerts = 0
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        m = parse_message(item)
        if self_email and self_email in m["from"].lower():
            skipped_self += 1
            continue
        if m["category"] == "job_alert" and not args.include_alerts:
            skipped_alerts += 1
            continue
        grouped.setdefault(m["category"], []).append(m)

    digest = {
        "synced_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "scanned_count": len(raw_list),
        "skipped_self": skipped_self,
        "skipped_alerts": skipped_alerts,
        "counts": {k: len(v) for k, v in grouped.items()},
        "interviews": grouped["interview"],
        "action_required": grouped["action_required"],
        "rejections": grouped["rejection"],
        "receipts": grouped["receipt"],
        "other": grouped["other"][:6],
    }
    payload = json.dumps(digest, indent=2, ensure_ascii=False)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(payload)
    print(payload)


if __name__ == "__main__":
    main()
