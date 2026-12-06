#!/usr/bin/env python3
"""Universal, config-driven deterministic job board scanner & preflight checker across Scouts 1-3.

Parses RSS/Atom feeds, Greenhouse, Lever, Personio XML, Arbeitsagentur, and configurable HTML job listings
in Python, filters by freshness/title/location/tracks, deduplicates against tracker/seen_ids.json,
and emits a compact JSON digest so LLM Scouts avoid reading large raw HTML/XML dumps.
Also supports `--preflight <urls...>` to check posting liveness and emit Phase 3 routing hints before tailoring.
"""

from __future__ import annotations

import argparse
import concurrent.futures
from datetime import datetime, timezone
import email.utils
import html as html_mod
import json
from pathlib import Path
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

DEFAULT_STOP_WORDS = {
    "and", "or", "of", "for", "the", "in", "at", "with", "to", "a", "an",
    "und", "oder", "für", "fuer", "einer", "eines", "eine", "der", "die", "das",
    "von", "im", "am", "mit", "zu", "zur", "zum",
    "intern", "internship", "working", "student", "werkstudent", "werkstudentin",
    "praktikum", "praktikant", "studentische", "hilfskraft", "trainee",
}


def resolve_workspace_root(explicit: str | None = None) -> Path:
    """Resolve the user's job-hunt workspace root across skill or workspace layouts."""
    if explicit:
        return Path(explicit).expanduser().resolve()

    script_dir = Path(__file__).resolve().parent
    if (
        len(script_dir.parents) >= 4
        and script_dir.parent.name != ""
        and script_dir.parents[1].name == "skills"
        and script_dir.parents[2].name == ".agents"
    ):
        return script_dir.parents[3]

    parent = script_dir.parent
    if (parent / "tracker").is_dir() or (parent / "profile").is_dir():
        return parent

    return Path.cwd().resolve()


def http_get(url: str, headers: dict[str, str] | None = None, timeout: int = 12) -> str:
    """Fetch UTF-8 decoded HTTP content using stdlib urllib."""
    hdrs = {"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def compile_optional_regex(pattern: str | None) -> re.Pattern[str] | None:
    if not pattern:
        return None
    return re.compile(pattern, re.I)


def freshness_from_dt(dt: datetime | None) -> tuple[str, int | None, str]:
    """Map a posting timestamp to a Freshness Tier and age in days."""
    if dt is None:
        return ("Unknown", None, "")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    hrs = max(0.0, (datetime.now(timezone.utc) - dt).total_seconds() / 3600.0)
    days = int(hrs // 24)
    if hrs < 1:
        tier = "<1h"
    elif hrs < 24:
        tier = "<24h"
    elif days <= 7:
        tier = "<7d"
    elif days <= 14:
        tier = "<14d"
    elif days <= 21:
        tier = "<21d"
    else:
        tier = ">21d"
    return (tier, days, dt.strftime("%Y-%m-%d"))


def parse_dt(raw: str) -> datetime | None:
    """Parse ISO-8601 or RFC-2822 timestamps safely."""
    s = (raw or "").strip()
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        pass
    try:
        return email.utils.parsedate_to_datetime(s)
    except Exception:
        return None


def infer_track(title: str, track_patterns: list[tuple[str, re.Pattern[str]]]) -> str:
    """Classify a job title into up to two configured tracks, or General if unconfigured/unmatched."""
    if not track_patterns:
        return "General"
    matches = [name for name, pat in track_patterns if pat.search(title or "")]
    return "/".join(matches[:2]) if matches else "Adj"


def resolve_direct_ats_url(
    url: str,
    company: str,
    req_id: str,
    rules: list[dict],
) -> str:
    """Apply user-configured direct ATS URL rewrite rules when a matching requisition ID exists."""
    u = (url or "").strip()
    rid = (req_id or "").strip()
    comp_l = (company or "").lower()
    for rule in rules:
        id_pat = rule.get("req_id_regex", r"^\d{3,8}$")
        if not rid or not re.fullmatch(id_pat, rid):
            continue
        url_sub = (rule.get("url_contains") or "").lower()
        comp_sub = (rule.get("company_contains") or "").lower()
        url_ok = bool(url_sub and url_sub in u.lower())
        comp_ok = bool(comp_sub and comp_sub in comp_l)
        if url_ok or comp_ok:
            tpl = rule.get("template") or ""
            if tpl:
                return tpl.format(req_id=urllib.parse.quote(rid), url=u, company=company)
    return u


def norm_key(company: str, role: str) -> str:
    """Normalize company and role title into a deduplication key matching sync_tracker_index.py."""
    c = re.sub(r"\([^)]*\)", " ", (company or "").lower())
    c = re.sub(
        r"\b(inc|llc|ltd|corp|corporation|gmbh|ag|se|kg|kgaa|mbh|co\.|plc|sa|bv|group|holdings)\b",
        "",
        c,
    )
    c = re.sub(r"[^a-z0-9]+", " ", c).strip()
    r = re.sub(r"\([^)]*\)", " ", (role or "").lower())
    tokens = [t for t in re.split(r"[^a-z0-9]+", r) if t and t not in DEFAULT_STOP_WORDS and not t.isdigit()]
    return f"{c}::{' '.join(tokens[:6])}".strip()


def load_seen(path: Path) -> tuple[set[str], set[str], set[str]]:
    """Load req_ids, normalized URLs, and company::role keys from seen_ids.json."""
    if not path.is_file():
        return set(), set(), set()
    data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    return (
        set(data.get("req_ids") or []),
        set(data.get("urls") or []),
        set(data.get("company_role_keys") or []),
    )


def passes_filters(
    title: str,
    location: str,
    url: str,
    include_re: re.Pattern[str] | None,
    exclude_re: re.Pattern[str] | None,
    location_re: re.Pattern[str] | None,
    track_patterns: list[tuple[str, re.Pattern[str]]],
    require_track_match: bool,
) -> tuple[bool, str]:
    """Evaluate title, exclusion, location, and track filters for a candidate listing."""
    if include_re and not include_re.search(title):
        return False, ""
    if exclude_re and exclude_re.search(title):
        return False, ""
    if location_re and not (location_re.search(location) or location_re.search(title) or location_re.search(url)):
        return False, ""
    trk = infer_track(title, track_patterns)
    if require_track_match and track_patterns and trk == "Adj":
        return False, ""
    return True, trk


def scan_rss_source(
    src: dict,
    days: int,
    include_re: re.Pattern[str] | None,
    exclude_re: re.Pattern[str] | None,
    location_re: re.Pattern[str] | None,
    track_patterns: list[tuple[str, re.Pattern[str]]],
    require_track_match: bool,
    ats_rules: list[dict],
    errors: list[str],
) -> list[dict]:
    """Parse RSS 2.0 or Atom feeds into normalized candidate dicts."""
    out: list[dict] = []
    company = src.get("company") or src.get("name") or "Unknown"
    url = src["url"]
    try:
        xml_s = http_get(url, timeout=12)
        root = ET.fromstring(xml_s)

        # Support both RSS <item> and Atom <entry>
        items = root.findall(".//item")
        is_atom = False
        if not items:
            items = root.findall(".//{http://www.w3.org/2005/Atom}entry") + root.findall(".//entry")
            is_atom = True

        for it in items:
            if is_atom:
                title_raw = html_mod.unescape(
                    (it.findtext("{http://www.w3.org/2005/Atom}title") or it.findtext("title") or "").strip()
                )
                link_el = it.find("{http://www.w3.org/2005/Atom}link") or it.find("link")
                link = (link_el.attrib.get("href", "") if link_el is not None else "").strip()
                pub_raw = (
                    it.findtext("{http://www.w3.org/2005/Atom}updated")
                    or it.findtext("{http://www.w3.org/2005/Atom}published")
                    or it.findtext("updated")
                    or it.findtext("published")
                    or ""
                ).strip()
            else:
                title_raw = html_mod.unescape((it.findtext("title") or "").strip())
                link = (it.findtext("link") or "").split("?")[0].strip()
                pub_raw = (it.findtext("pubDate") or it.findtext("dc:date") or "").strip()

            m_loc = re.search(r"\(([^()]+)\)\s*$", title_raw)
            loc = (m_loc.group(1).strip() if m_loc else "") or src.get("default_location", "")
            ok, trk = passes_filters(
                title_raw, loc, link, include_re, exclude_re, location_re, track_patterns, require_track_match
            )
            if not ok:
                continue

            tier, age_d, posted_d = freshness_from_dt(parse_dt(pub_raw))
            if age_d is not None and age_d > days:
                continue

            m_req = re.search(r"\((\d{3,8})\)", title_raw)
            rid = m_req.group(1) if m_req else link.rstrip("/").split("/")[-1]
            out.append(
                {
                    "title": title_raw,
                    "company": company,
                    "req_id": rid,
                    "location": loc or "See posting",
                    "track": trk,
                    "posted": posted_d,
                    "freshness_tier": tier,
                    "age_days": age_d,
                    "source": urllib.parse.urlparse(url).netloc or "RSS",
                    "url": resolve_direct_ats_url(link, company, rid, ats_rules),
                }
            )
    except Exception as exc:
        errors.append(f"RSS({company}): {exc}")
    return out


def scan_greenhouse_source(
    src: dict,
    days: int,
    include_re: re.Pattern[str] | None,
    exclude_re: re.Pattern[str] | None,
    location_re: re.Pattern[str] | None,
    track_patterns: list[tuple[str, re.Pattern[str]]],
    require_track_match: bool,
    errors: list[str],
) -> list[dict]:
    """Query public Greenhouse Boards API (https://boards-api.greenhouse.io/v1/boards/<token>/jobs)."""
    out: list[dict] = []
    token = src.get("board_token") or ""
    company = src.get("company") or token or "Greenhouse"
    url = src.get("url") or f"https://boards-api.greenhouse.io/v1/boards/{urllib.parse.quote(token)}/jobs"
    try:
        data = json.loads(http_get(url, headers={"Accept": "application/json"}, timeout=12))
        for job in data.get("jobs") or []:
            title = (job.get("title") or "").strip()
            loc = ((job.get("location") or {}).get("name") or "").strip()
            link = (job.get("absolute_url") or "").strip()
            ok, trk = passes_filters(
                title, loc, link, include_re, exclude_re, location_re, track_patterns, require_track_match
            )
            if not ok:
                continue
            tier, age_d, posted_d = freshness_from_dt(parse_dt(job.get("updated_at") or ""))
            if age_d is not None and age_d > days:
                continue
            out.append(
                {
                    "title": title,
                    "company": company,
                    "req_id": str(job.get("id") or ""),
                    "location": loc or "See posting",
                    "track": trk,
                    "posted": posted_d,
                    "freshness_tier": tier,
                    "age_days": age_d,
                    "source": "Greenhouse",
                    "url": link,
                }
            )
    except Exception as exc:
        errors.append(f"Greenhouse({company}): {exc}")
    return out


def scan_lever_source(
    src: dict,
    days: int,
    include_re: re.Pattern[str] | None,
    exclude_re: re.Pattern[str] | None,
    location_re: re.Pattern[str] | None,
    track_patterns: list[tuple[str, re.Pattern[str]]],
    require_track_match: bool,
    errors: list[str],
) -> list[dict]:
    """Query public Lever Postings API (https://api.lever.co/v0/postings/<site>?mode=json)."""
    out: list[dict] = []
    site = src.get("site") or ""
    company = src.get("company") or site or "Lever"
    url = src.get("url") or f"https://api.lever.co/v0/postings/{urllib.parse.quote(site)}?mode=json"
    try:
        jobs = json.loads(http_get(url, headers={"Accept": "application/json"}, timeout=12))
        for job in jobs or []:
            title = (job.get("text") or "").strip()
            cats = job.get("categories") or {}
            loc = (cats.get("location") or "").strip()
            link = (job.get("hostedUrl") or job.get("applyUrl") or "").strip()
            ok, trk = passes_filters(
                title, loc, link, include_re, exclude_re, location_re, track_patterns, require_track_match
            )
            if not ok:
                continue
            created_ms = job.get("createdAt")
            dt = (
                datetime.fromtimestamp(created_ms / 1000.0, tz=timezone.utc)
                if isinstance(created_ms, (int, float))
                else None
            )
            tier, age_d, posted_d = freshness_from_dt(dt)
            if age_d is not None and age_d > days:
                continue
            out.append(
                {
                    "title": title,
                    "company": company,
                    "req_id": str(job.get("id") or ""),
                    "location": loc or "See posting",
                    "track": trk,
                    "posted": posted_d,
                    "freshness_tier": tier,
                    "age_days": age_d,
                    "source": "Lever",
                    "url": link,
                }
            )
    except Exception as exc:
        errors.append(f"Lever({company}): {exc}")
    return out


def scan_arbeitsagentur_source(
    src: dict,
    days: int,
    include_re: re.Pattern[str] | None,
    exclude_re: re.Pattern[str] | None,
    location_re: re.Pattern[str] | None,
    track_patterns: list[tuple[str, re.Pattern[str]]],
    require_track_match: bool,
    ats_rules: list[dict],
    errors: list[str],
) -> list[dict]:
    """Query public German Federal Employment Agency REST API (pc/v6/jobs) from config."""
    out: list[dict] = []
    base = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v6/jobs"
    hdrs = {"X-API-Key": "jobboerse-jobsuche", "Accept": "application/json"}
    q = src.get("query", "")
    wo = src.get("location", "")
    radius = int(src.get("radius_km", 40))

    params = {
        "was": q,
        "veroeffentlichtseit": str(days),
        "size": str(src.get("size", 25)),
        "page": "1",
    }
    if wo:
        params["wo"] = wo
        params["umkreis"] = str(radius)
    elif src.get("remote_only"):
        params["arbeitszeit"] = "ho"

    url = f"{base}?{urllib.parse.urlencode(params)}"
    try:
        data = json.loads(http_get(url, headers=hdrs, timeout=10))
        for job in data.get("ergebnisliste") or []:
            title = (job.get("stellenangebotsTitel") or "").strip()
            ref = (job.get("referenznummer") or "").strip()
            comp = (job.get("firma") or "Unknown").strip()
            locs = job.get("stellenlokationen") or []
            ort = (((locs[0] or {}).get("adresse") or {}).get("ort") if locs else None) or wo or "Remote"
            if job.get("homeofficemoeglich") and "remote" not in ort.lower():
                ort = f"{ort} (Remote/Hybrid)"
            ext = (job.get("externeUrl") or "").strip()
            aa_url = f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{ref}" if ref else ext
            direct = resolve_direct_ats_url(ext or aa_url, comp, ref, ats_rules)

            ok, trk = passes_filters(
                title, ort, direct, include_re, exclude_re, location_re, track_patterns, require_track_match
            )
            if not ok:
                continue
            posted_raw = job.get("datumErsteVeroeffentlichung") or job.get("aenderungsdatum") or ""
            tier, age_d, posted_d = freshness_from_dt(parse_dt(posted_raw))
            if age_d is not None and age_d > days:
                continue
            out.append(
                {
                    "title": title,
                    "company": comp,
                    "req_id": ref,
                    "location": ort,
                    "track": trk,
                    "posted": posted_d,
                    "freshness_tier": tier,
                    "age_days": age_d,
                    "source": "Arbeitsagentur",
                    "url": direct,
                }
            )
    except Exception as exc:
        errors.append(f"Arbeitsagentur({q},{wo}): {exc}")
    return out


DEFAULT_EXPIRED_BODY_RE = re.compile(
    r"(has been filled|job is no longer available|no longer accepting applications|"
    r"position has been filled|job posting has expired|this job is no longer|"
    r"vacancy is closed|role has been filled|"
    r"stelle ist nicht mehr verf|stelle wurde bereits besetzt|"
    r"diese stelle ist leider nicht mehr|nicht mehr online|anzeige ist abgelaufen)",
    re.I,
)


DEFAULT_LOGIN_GATE_BODY_RE = re.compile(
    r"(anmelden\s+um\s+sich\s+zu\s+bewerben|sign\s+in\s+to\s+apply|log\s+in\s+to\s+apply|"
    r"create\s+an?\s+account\s+to\s+apply|bewerberkonto\s+erstellen|"
    r"returning\s+candidate|already\s+have\s+an\s+account|passwort\s+vergessen)",
    re.I,
)


def classify_portal_route(url: str, routing_rules: list[dict] | None = None) -> dict:
    """Return universal Phase 3 routing hints, shared-tenant keys, and known login-gate flags."""
    u = (url or "").strip()
    ul = u.lower()
    parsed = urllib.parse.urlparse(u)
    host = parsed.netloc.lower()
    qs = urllib.parse.parse_qs(parsed.query)

    for rule in routing_rules or []:
        sub = (rule.get("url_contains") or "").lower()
        if sub and sub in ul:
            return {
                "route": rule.get("route") or "browser",
                "reason": rule.get("reason") or "configured_rule",
                "shared_tenant": rule.get("shared_tenant") or "",
                "known_login_wall": bool(rule.get("known_login_wall", False)),
            }

    # Universal shared-tenant detection for common enterprise ATS platforms
    if "successfactors." in host:
        comp = (qs.get("company") or [""])[0]
        return {
            "route": "browser",
            "reason": "login_gate_likely",
            "shared_tenant": f"successfactors:{comp}" if comp else host,
            "known_login_wall": True,
        }
    if ".myworkdayjobs.com" in host:
        return {"route": "browser", "reason": "workday_account_likely", "shared_tenant": host, "known_login_wall": True}
    if ".jobs.personio." in host:
        return {"route": "browser", "reason": "anti_bot_possible", "shared_tenant": "", "known_login_wall": False}
    if "my.salesforce-sites.com" in host:
        return {"route": "browser", "reason": "cross_origin_upload_iframe", "shared_tenant": "", "known_login_wall": False}
    if "coveto.de" in host or "softgarden.de" in host or "dvinci-hr.com" in host:
        return {"route": "browser", "reason": "guest_apply_friendly", "shared_tenant": "", "known_login_wall": False}

    return {"route": "browser", "reason": "standard", "shared_tenant": "", "known_login_wall": False}


def preflight_urls(
    urls: list[str],
    routing_rules: list[dict] | None = None,
    expired_re: re.Pattern[str] = DEFAULT_EXPIRED_BODY_RE,
) -> list[dict]:
    """Check job URLs for liveness/expiration, follow redirects, and detect login gates before Phase 2/3."""
    def check_one(url: str) -> dict:
        routing = classify_portal_route(url, routing_rules)
        hdrs = {"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9,de;q=0.8"}
        req = urllib.request.Request(url, headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                status = getattr(resp, "status", 200)
                final_url = resp.geturl()
                body = resp.read(200_000).decode("utf-8", errors="replace")
                final_routing = classify_portal_route(final_url, routing_rules)
                if final_routing["shared_tenant"] or final_routing["reason"] != "standard":
                    routing = final_routing
                embedded_ats = ""
                for pat in (
                    r'(https?://[^"\'\s<>]*coveto\.de/[^"\'\s<>]+)',
                    r'(https?://[^"\'\s<>]*career\.softgarden\.de/[^"\'\s<>]+)',
                    r'(https?://career\d*\.successfactors\.eu/[^"\'\s<>]+)',
                    r'(https?://[^"\'\s<>]*\.jobs\.personio\.de/job/\d+[^"\'\s<>]*)',
                ):
                    m_ats = re.search(pat, body, re.I)
                    if m_ats:
                        embedded_ats = html_mod.unescape(m_ats.group(1))
                        emb_routing = classify_portal_route(embedded_ats, routing_rules)
                        if emb_routing["shared_tenant"] or emb_routing["reason"] != "standard":
                            routing = emb_routing
                        break
                m_exp = expired_re.search(body)
                login_gate_hint = routing.get("known_login_wall", False) or bool(DEFAULT_LOGIN_GATE_BODY_RE.search(body))
                us_only_hint = bool(re.search(r"United States of America|authorized to work in the United States|US work authorization", body, re.I))
                remote_hint = bool(re.search(r"100\s*%\s*remote|full\s*remote|komplett\s*remote", body, re.I))
                if status in (404, 410) or m_exp:
                    return {
                        "url": url,
                        "final_url": final_url,
                        "direct_ats_url": embedded_ats or final_url,
                        "status": status,
                        "alive": False,
                        "expired_match": m_exp.group(0) if m_exp else f"HTTP {status}",
                        "login_gate_hint": login_gate_hint,
                        "us_only_hint": us_only_hint,
                        "remote_hint": remote_hint,
                        **routing,
                    }
                return {
                    "url": url,
                    "final_url": final_url,
                    "direct_ats_url": embedded_ats or final_url,
                    "status": status,
                    "alive": True,
                    "expired_match": "",
                    "login_gate_hint": login_gate_hint,
                    "us_only_hint": us_only_hint,
                    "remote_hint": remote_hint,
                    **routing,
                }
        except urllib.error.HTTPError as exc:
            alive = exc.code not in (404, 410)
            return {
                "url": url,
                "final_url": url,
                "direct_ats_url": url,
                "status": exc.code,
                "alive": alive,
                "expired_match": f"HTTP {exc.code}" if not alive else "",
                "login_gate_hint": routing.get("known_login_wall", False),
                "note": f"HTTP {exc.code} (may require JS/browser)" if alive else "",
                **routing,
            }
        except Exception as exc:
            return {
                "url": url,
                "final_url": url,
                "direct_ats_url": url,
                "status": 0,
                "alive": True,
                "expired_match": "",
                "login_gate_hint": routing.get("known_login_wall", False),
                "note": f"Fetch warning: {exc}",
                **routing,
            }

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        return list(ex.map(check_one, urls))


def scan_personio_xml_source(
    src: dict,
    days: int,
    include_re: re.Pattern[str] | None,
    exclude_re: re.Pattern[str] | None,
    location_re: re.Pattern[str] | None,
    track_patterns: list[tuple[str, re.Pattern[str]]],
    require_track_match: bool,
    ats_rules: list[dict],
    errors: list[str],
) -> list[dict]:
    """Parse public Personio XML career feeds in Python to avoid multi-MB LLM dumps."""
    out: list[dict] = []
    company = src.get("company") or src.get("name") or "Personio"
    url = src["url"]
    try:
        xml_s = http_get(url, timeout=15)
        root = ET.fromstring(xml_s)
        base_host = urllib.parse.urlparse(url).netloc or "Personio"
        for pos in root.findall("position"):
            title = (pos.findtext("name") or "").strip()
            office = (pos.findtext("office") or "").strip()
            add_offices = " ".join((o.text or "") for o in pos.findall(".//additionalOffices/office"))
            loc_str = f"{office} {add_offices}".strip() or src.get("default_location", "")
            pid = (pos.findtext("id") or "").strip()
            apply_url = f"https://{base_host}/job/{pid}/apply" if pid else url
            ok, trk = passes_filters(
                title, loc_str, apply_url, include_re, exclude_re, location_re, track_patterns, require_track_match
            )
            if not ok:
                continue
            tier, age_d, posted_d = freshness_from_dt(parse_dt(pos.findtext("createdAt") or ""))
            if age_d is not None and age_d > days:
                continue
            out.append(
                {
                    "title": title,
                    "company": company,
                    "req_id": pid,
                    "location": office or loc_str or "See posting",
                    "track": trk,
                    "posted": posted_d,
                    "freshness_tier": tier,
                    "age_days": age_d,
                    "source": base_host,
                    "url": resolve_direct_ats_url(apply_url, company, pid, ats_rules),
                }
            )
    except Exception as exc:
        errors.append(f"PersonioXML({company}): {exc}")
    return out


def scan_html_regex_source(
    src: dict,
    include_re: re.Pattern[str] | None,
    exclude_re: re.Pattern[str] | None,
    location_re: re.Pattern[str] | None,
    track_patterns: list[tuple[str, re.Pattern[str]]],
    require_track_match: bool,
    ats_rules: list[dict],
    errors: list[str],
) -> list[dict]:
    """Extract job links from an HTML listing page using a configured regex with URL/ID groups."""
    out: list[dict] = []
    label = src.get("name") or src.get("company") or "HTML"
    page_url = src["url"]
    pattern = src.get("regex") or r'href="(https?://[^"]+)"'
    default_loc = src.get("default_location", "See posting")
    freshness = src.get("freshness_tier", "<7d")
    try:
        body = http_get(page_url, timeout=12)
        seen_local: set[str] = set()
        for match in re.findall(pattern, body):
            if isinstance(match, tuple):
                raw_url = match[0]
                rid = match[1] if len(match) > 1 else ""
                title_hint = match[2] if len(match) > 2 else ""
            else:
                raw_url, rid, title_hint = match, "", ""
            full_url = urllib.parse.urljoin(page_url, raw_url)
            dedup_token = rid or full_url
            if dedup_token in seen_local:
                continue
            seen_local.add(dedup_token)

            if not title_hint:
                slug = urllib.parse.urlparse(full_url).path.rstrip("/").split("/")[-1]
                title_hint = re.sub(r"[-_]+", " ", slug)
            ok, trk = passes_filters(
                title_hint,
                default_loc,
                full_url,
                include_re,
                exclude_re,
                location_re,
                track_patterns,
                require_track_match,
            )
            if not ok:
                continue
            company = src.get("company") or f"({label})"
            out.append(
                {
                    "title": title_hint[:110],
                    "company": company,
                    "req_id": rid,
                    "location": default_loc,
                    "track": trk,
                    "posted": "",
                    "freshness_tier": freshness,
                    "age_days": None,
                    "source": label,
                    "url": resolve_direct_ats_url(full_url, company, rid, ats_rules),
                }
            )
    except Exception as exc:
        errors.append(f"HTML({label}): {exc}")
    return out


def run_source(
    src: dict,
    days: int,
    global_filters: dict,
    track_patterns: list[tuple[str, re.Pattern[str]]],
    ats_rules: list[dict],
    errors: list[str],
) -> list[dict]:
    """Dispatch a single configured source entry."""
    include_re = compile_optional_regex(src.get("include_title_regex") or global_filters.get("include_title_regex"))
    exclude_re = compile_optional_regex(src.get("exclude_title_regex") or global_filters.get("exclude_title_regex"))
    location_re = compile_optional_regex(src.get("location_regex") or global_filters.get("location_regex"))
    require_track_match = bool(
        src.get("require_track_match", global_filters.get("require_track_match", False))
    )

    stype = (src.get("type") or "").lower()
    if stype == "rss":
        return scan_rss_source(
            src, days, include_re, exclude_re, location_re, track_patterns, require_track_match, ats_rules, errors
        )
    if stype == "greenhouse":
        return scan_greenhouse_source(
            src, days, include_re, exclude_re, location_re, track_patterns, require_track_match, errors
        )
    if stype == "lever":
        return scan_lever_source(
            src, days, include_re, exclude_re, location_re, track_patterns, require_track_match, errors
        )
    if stype == "arbeitsagentur":
        return scan_arbeitsagentur_source(
            src, days, include_re, exclude_re, location_re, track_patterns, require_track_match, ats_rules, errors
        )
    if stype == "personio_xml":
        return scan_personio_xml_source(
            src, days, include_re, exclude_re, location_re, track_patterns, require_track_match, ats_rules, errors
        )
    if stype == "html_regex":
        return scan_html_regex_source(
            src, include_re, exclude_re, location_re, track_patterns, require_track_match, ats_rules, errors
        )
    errors.append(f"Unsupported source type: {stype!r}")
    return []


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Universal config-driven deterministic job board scanner & preflight checker.")
    ap.add_argument("--workspace", default=None, help="Job-hunt workspace root directory.")
    ap.add_argument("--config", default=None, help="Path to board_sources.json config.")
    ap.add_argument("--scout", choices=["1", "2", "3", "all"], default="all")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--seen", default=None, help="Path to tracker/seen_ids.json.")
    ap.add_argument("--limit", type=int, default=35)
    ap.add_argument("--out", default="")
    ap.add_argument(
        "--preflight",
        nargs="+",
        default=[],
        help="Check one or more job URLs for expiration and emit Phase 3 routing hints.",
    )
    args = ap.parse_args(argv)

    ws = resolve_workspace_root(args.workspace)
    config_path = Path(args.config).expanduser().resolve() if args.config else ws / "profile" / "board_sources.json"
    seen_path = Path(args.seen).expanduser().resolve() if args.seen else ws / "tracker" / "seen_ids.json"

    if args.preflight:
        routing_rules: list[dict] = []
        if config_path.is_file():
            cfg = json.loads(config_path.read_text(encoding="utf-8", errors="replace"))
            routing_rules = cfg.get("portal_routing_rules") or []
        res = {
            "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "results": preflight_urls(args.preflight, routing_rules=routing_rules),
        }
        payload = json.dumps(res, indent=2, ensure_ascii=False)
        if args.out:
            Path(args.out).write_text(payload, encoding="utf-8")
        print(payload)
        return 0

    if not config_path.is_file():
        digest = {
            "scanned_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "status": "no_config",
            "message": (
                f"Board config not found at {config_path}. "
                "Copy resources/board_sources.template.json to profile/board_sources.json to enable deterministic scanning."
            ),
            "scout": args.scout,
            "days": args.days,
            "raw_hits": 0,
            "filtered_already_seen": 0,
            "new_candidates_count": 0,
            "errors": [],
            "candidates": [],
        }
        payload = json.dumps(digest, indent=2, ensure_ascii=False)
        if args.out:
            Path(args.out).write_text(payload, encoding="utf-8")
        print(payload)
        return 0

    cfg = json.loads(config_path.read_text(encoding="utf-8", errors="replace"))
    global_filters = cfg.get("filters") or {}
    track_patterns = [
        (str(name), re.compile(str(pat), re.I))
        for name, pat in (cfg.get("tracks") or {}).items()
    ]
    ats_rules = cfg.get("direct_ats_rules") or []
    sources = [
        s
        for s in (cfg.get("sources") or [])
        if s.get("enabled", True) and (args.scout == "all" or str(s.get("scout", "1")) == args.scout)
    ]

    seen_reqs, seen_urls, seen_keys = load_seen(seen_path)
    raw: list[dict] = []
    errors: list[str] = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        futures = [
            ex.submit(run_source, src, args.days, global_filters, track_patterns, ats_rules, errors)
            for src in sources
        ]
        for fut in concurrent.futures.as_completed(futures):
            raw.extend(fut.result())

    deduped: list[dict] = []
    batch_keys: set[str] = set()
    skipped_seen = 0
    for item in raw:
        rid = str(item.get("req_id") or "")
        k = norm_key(item.get("company", ""), item.get("title", ""))
        u = item.get("url") or ""
        slug_id_m = re.search(r"/(\d{8,12})/?$", u)
        slug_id = slug_id_m.group(1) if slug_id_m else ""

        if (rid and rid in seen_reqs) or (slug_id and slug_id in seen_reqs) or (u and u in seen_urls) or (k in seen_keys):
            skipped_seen += 1
            continue
        if (rid and f"r:{rid}" in batch_keys) or (f"k:{k}" in batch_keys):
            continue
        if rid:
            batch_keys.add(f"r:{rid}")
        batch_keys.add(f"k:{k}")
        deduped.append(item)

    tier_order = {"<1h": 0, "<24h": 1, "<7d": 2, "<14d": 3, "<21d": 4, ">21d": 5, "Unknown": 6}
    deduped.sort(key=lambda x: (tier_order.get(x["freshness_tier"], 9), x["track"]))
    deduped = deduped[: args.limit]

    digest = {
        "scanned_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "status": "ok",
        "scout": args.scout,
        "days": args.days,
        "sources_scanned": len(sources),
        "raw_hits": len(raw),
        "filtered_already_seen": skipped_seen,
        "new_candidates_count": len(deduped),
        "errors": errors[:10],
        "candidates": deduped,
    }
    payload = json.dumps(digest, indent=2, ensure_ascii=False)
    if args.out:
        Path(args.out).write_text(payload, encoding="utf-8")
    print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
