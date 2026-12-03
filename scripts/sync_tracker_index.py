#!/usr/bin/env python3
"""Synchronize compact machine deduplication index tracker/seen_ids.json from trackers and applications."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import glob
import json
import os
from pathlib import Path
import re
import urllib.parse

STOP_WORDS = {
    "and", "or", "of", "for", "the", "in", "at", "with", "to", "a", "an",
    "und", "oder", "für", "fuer", "einer", "eines", "eine", "der", "die", "das",
    "von", "im", "am", "mit", "zu", "zur", "zum",
    "et", "de", "du", "des", "pour", "en", "au",
    "intern", "internship", "working", "student", "werkstudent", "werkstudentin",
    "praktikum", "praktikant", "studentische", "hilfskraft", "trainee", "co-op",
}


def resolve_workspace_root(explicit: str | None = None) -> Path:
    """Resolve the user's job-hunt workspace root across skill or workspace layouts."""
    if explicit:
        return Path(explicit).expanduser().resolve()

    script_dir = Path(__file__).resolve().parent
    # Layout A: <workspace>/.agents/skills/<skill-name>/scripts/
    if (
        len(script_dir.parents) >= 4
        and script_dir.parent.name != ""
        and script_dir.parents[1].name == "skills"
        and script_dir.parents[2].name == ".agents"
    ):
        return script_dir.parents[3]

    # Layout B: <workspace>/scripts/
    parent = script_dir.parent
    if (parent / "tracker").is_dir() or (parent / "profile").is_dir():
        return parent

    return Path.cwd().resolve()


def normalize_url(url: str) -> str:
    """Strip common tracking query parameters and normalize scheme/host/path."""
    url = (url or "").strip()
    if not url or not url.startswith(("http://", "https://")):
        return ""
    try:
        parsed = urllib.parse.urlparse(url)
        qs = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)
        drop_keys = {"jobPipeline", "source", "locale", "lang", "feedId", "gh_src", "lever-source"}
        keep_items = [
            (k, v[0])
            for k, v in sorted(qs.items())
            if not k.startswith("utm_") and k not in drop_keys
        ]
        new_query = urllib.parse.urlencode(keep_items)
        return urllib.parse.urlunparse(
            (parsed.scheme.lower(), parsed.netloc.lower(), parsed.path.rstrip("/"), "", new_query, "")
        )
    except Exception:
        return url.lower().rstrip("/")


def extract_req_ids(text: str, url: str) -> list[str]:
    """Extract likely requisition / job IDs from role text and application URLs."""
    ids: set[str] = set()
    for m in re.findall(r"`([A-Za-z0-9][A-Za-z0-9\-\.]{2,25})`", text or ""):
        ids.add(m)
    for m in re.findall(r"\(([A-Za-z0-9][A-Za-z0-9\-\.]{2,25})(?:,\s*[^)]*)?\)", text or ""):
        if any(c.isdigit() for c in m):
            ids.add(m)
    for pat in (
        r"career_job_req_id=([A-Za-z0-9\-]+)",
        r"folderId=(\d+)",
        r"jobId=(\d+)",
        r"/jobs/([A-Za-z0-9\-]{4,36})/?",
        r"/(\d{7,12})/?",
        r"--(\d{6,10})-inline\.html",
        r"/jobdetail/([A-Za-z0-9\-\.]+)",
        r"[?&]id=(\d+)",
        r"_(WD\d+|REQ\d+|R\d+|JR\d+)",
    ):
        for m in re.findall(pat, url or ""):
            ids.add(m)
    return sorted(ids)


def norm_company_role(company: str, role: str) -> str:
    """Create a normalized company::role deduplication key."""
    c = re.sub(r"[*`]+", "", company or "").lower()
    c = re.sub(r"\([^)]*\)", " ", c)
    c = re.sub(
        r"\b(inc|llc|ltd|corp|corporation|gmbh|ag|se|kg|kgaa|mbh|co\.|plc|sa|bv|group|holdings)\b",
        "",
        c,
    )
    c = re.sub(r"[^a-z0-9]+", " ", c).strip()
    r = re.sub(r"[*`]+", "", role or "").lower()
    r = re.sub(r"\([^)]*\)", " ", r)
    tokens = [t for t in re.split(r"[^a-z0-9]+", r) if t and t not in STOP_WORDS and not t.isdigit()]
    return f"{c}::{' '.join(tokens[:6])}".strip()


def parse_markdown_tables(path: Path, source_name: str) -> list[dict]:
    """Parse Active Pipeline and Closed/Archived markdown tables from a tracker file."""
    entries: list[dict] = []
    if not path.is_file():
        return entries

    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    in_section = False
    headers: list[str] = []

    for raw in lines:
        line = raw.strip()
        if line.startswith("## "):
            hdr = line.lower()
            in_section = ("active pipeline" in hdr) or ("closed /" in hdr)
            headers = []
            continue
        if not in_section or not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if not headers:
            headers = [re.sub(r"\s*\([^)]*\)", "", c).strip().lower() for c in cells]
            continue
        if all(set(c) <= {"-", ":"} for c in cells if c) or len(cells) < 5:
            continue

        row = dict(zip(headers, cells))
        jid = re.sub(r"`+", "", row.get("id", "")).strip()
        if not re.fullmatch(r"\d{3,5}", jid):
            continue

        company = re.sub(r"\*+", "", row.get("company", "")).strip()
        role = (row.get("role") or row.get("role title") or "").strip()
        status = re.sub(r"\*+", "", row.get("status") or row.get("reason") or "").strip()
        url = (
            row.get("direct / ats link")
            or row.get("direct / job link")
            or row.get("direct link")
            or row.get("link")
            or ""
        ).strip()
        req_ids = extract_req_ids(role, url)
        entries.append(
            {
                "id": jid,
                "company": company,
                "status": status,
                "req_ids": req_ids,
                "url": normalize_url(url),
                "key": norm_company_role(company, role),
                "source": source_name,
            }
        )
    return entries


def build_index(
    tracker_path: Path,
    archive_path: Path,
    apps_dir: Path,
    reports_dir: Path,
) -> dict:
    """Build the deduplication index dictionary across active, archive, apps, and reports."""
    entries = parse_markdown_tables(tracker_path, "active") + parse_markdown_tables(archive_path, "archive")
    entries.sort(key=lambda e: int(e["id"]))
    max_id = max((int(e["id"]) for e in entries), default=0)

    extra_req: set[str] = set()
    if apps_dir.is_dir():
        for folder in apps_dir.iterdir():
            for m in re.findall(r"[A-Za-z0-9\-]{4,20}", folder.name):
                if any(c.isdigit() for c in m):
                    extra_req.add(m)

    if reports_dir.is_dir():
        for rp in sorted(glob.glob(str(reports_dir / "daily_report_*.md"))):
            txt = Path(rp).read_text(encoding="utf-8", errors="replace")
            for m in re.findall(r"/(\d{8,12})/?", txt):
                extra_req.add(m)

    all_req = sorted({r for e in entries for r in e["req_ids"]} | extra_req)
    all_urls = sorted({e["url"] for e in entries if e["url"]})
    all_keys = sorted({e["key"] for e in entries if e["key"]})

    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_entries": len(entries),
        "max_id": max_id,
        "next_id": f"{max_id + 1:03d}",
        "req_ids": all_req,
        "urls": all_urls,
        "company_role_keys": all_keys,
        "entries": [{"id": e["id"], "status": e["status"], "req_ids": e["req_ids"]} for e in entries],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Synchronize tracker/seen_ids.json from job_tracker.md, archive_closed.md, and applications/."
    )
    ap.add_argument("--workspace", default=None, help="Job-hunt workspace root directory.")
    ap.add_argument("--tracker", default=None, help="Path to tracker/job_tracker.md.")
    ap.add_argument("--archive", default=None, help="Path to tracker/archive_closed.md.")
    ap.add_argument("--apps", default=None, help="Path to applications/ directory.")
    ap.add_argument("--reports", default=None, help="Path to reports/ directory.")
    ap.add_argument("--out", default=None, help="Output path for seen_ids.json.")
    args = ap.parse_args(argv)

    ws = resolve_workspace_root(args.workspace)
    tracker_path = Path(args.tracker).expanduser().resolve() if args.tracker else ws / "tracker" / "job_tracker.md"
    archive_path = Path(args.archive).expanduser().resolve() if args.archive else ws / "tracker" / "archive_closed.md"
    apps_dir = Path(args.apps).expanduser().resolve() if args.apps else ws / "applications"
    reports_dir = Path(args.reports).expanduser().resolve() if args.reports else ws / "reports"
    out_path = Path(args.out).expanduser().resolve() if args.out else ws / "tracker" / "seen_ids.json"

    idx = build_index(tracker_path, archive_path, apps_dir, reports_dir)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(idx, indent=2, ensure_ascii=False), encoding="utf-8")

    print(
        json.dumps(
            {
                "status": "ok",
                "path": str(out_path),
                "total_entries": idx["total_entries"],
                "max_id": idx["max_id"],
                "next_id": idx["next_id"],
                "req_ids_count": len(idx["req_ids"]),
                "bytes": out_path.stat().st_size,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
