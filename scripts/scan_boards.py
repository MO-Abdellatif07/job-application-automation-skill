#!/usr/bin/env python3
"""Deterministic, low-token job board scanner across Scouts 1-3 with Python-side filtering and dedup."""
import argparse
import concurrent.futures
import email.utils
import html as html_mod
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_SEEN = os.path.join(BASE_DIR, "tracker", "seen_ids.json")

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

STUDENT_RE = re.compile(
    r"(werkstudent|working\s*student|praktik|intern|student|hiwi|aushilfe|thesis|abschlussarbeit|studierende)",
    re.I,
)

EXCLUDE_TITLE_RE = re.compile(
    r"(verkauf|einzelhandel|kassierer|filiale|gastronomie|pflege|reinigung|logistik\s*helfer|lagerhelfer|küche|kellner|psychologie|human\s*factors|kundenberatung|bauzeichner)",
    re.I,
)

GEO_TIER_RE = re.compile(
    r"(braunschweig|wolfsburg|salzgitter|hannover|göttingen|goettingen|peine|hildesheim|celle|gifhorn|remote|homeoffice|home\s*office)",
    re.I,
)

STOP_WORDS = {
    "und", "oder", "für", "fuer", "einer", "eines", "eine", "der", "die", "das",
    "von", "im", "in", "am", "mit", "zu", "zur", "zum", "and", "of", "for", "the",
    "werkstudent", "werkstudentin", "working", "student", "praktikum", "praktikant",
    "intern", "studentische", "hilfskraft", "aushilfe", "inst", "institut",
}

TRACK_PATTERNS = [
    ("A", re.compile(r"batter|thermal\s*runaway|propagation|btms|li-?ion|zell|akku", re.I)),
    ("B", re.compile(r"\bcfd\b|\bfe[am]\b|\bcae\b|thermal|thermo|strömung|fluent|openfoam|abaqus|modelica|simulat|wärme|aerodyn", re.I)),
    ("C", re.compile(r"(simulat|cfd|fem|physik|digital\s*twin).{0,50}(\bai\b|\bki\b|ml|python|pytorch)", re.I)),
    ("D", re.compile(r"(\bki\b|\bai\b|künstliche\s*intelligenz|machine\s*learning|data\s*analy|data\s*scien|data\s*mgmt|data\s*management|\bllm\b|genai|agent|big\s*data|python|digitalisier)", re.I)),
    ("E", re.compile(r"wärmepump|kälte|klima|hvac|\btga\b|energie|anlagenbau|klärschlamm|konstrukt|\bcad\b|solidworks|fahrzeug|maschinenbau|werkstoff", re.I)),
    ("F", re.compile(r"prüfstand|versuch|test\s*rig|messtechnik|labor|hydraulik|pneumatik|pumpe|valid|kompressor|prüfung|emission|reichweite", re.I)),
    ("G", re.compile(r"scientific\s*comput|numerik|numerisch|hpc|high\s*performance|cae.{0,20}automat|digital\s*twin|solver|finite[\s-]*volum", re.I)),
    ("H", re.compile(r"systemsimulat|1d[\s-]*simulat|modelica|simulink|dymola|gt[\s-]*suite|\bmbse\b|modellbasiert|regelungstechnik", re.I)),
    ("I", re.compile(r"elektronikkühlung|electronics\s*cooling|leistungselektronik|inverter\s*cooling|power\s*electronics.{0,25}therm|halbleiter.{0,25}therm", re.I)),
    ("J", re.compile(r"aerodyn|windenerg|windkraft|windkanal|wind\s*tunnel|vereisung|icing|mehrphasen|multiphase|rotorblatt|turbulen", re.I)),
    ("K", re.compile(r"energieberatung|dekarbonisier|co2|nachhaltigkeit|sustainability|technisch.{0,15}projektmanagement|photovoltaik|geothermie|esg", re.I)),
]


def http_get(url: str, headers: dict | None = None, timeout: int = 12) -> str:
    hdrs = {"User-Agent": USER_AGENT, "Accept-Language": "de-DE,de;q=0.9,en;q=0.8"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def resolve_direct_ats_url(url: str, company: str = "", req_id: str = "") -> str:
    """Convert wrapper URLs to single-domain SAP SuccessFactors URLs only when true 3-6 digit SAP req_id is known."""
    u = (url or "").strip()
    comp_l = (company or "").lower()
    rid = (req_id or "").strip()
    if rid and rid.isdigit() and 3 <= len(rid) <= 6:
        if "jobs.dlr.de" in u or "dlr" in comp_l:
            return f"https://career5.successfactors.eu/career?company=dlrdeutsch&career_ns=job_listing&career_job_req_id={rid}"
        if "jobs.volkswagen-group.com" in u or "volkswagen" in comp_l:
            return f"https://career5.successfactors.eu/career?company=VWAGLPPROD10&career_ns=job_listing&career_job_req_id={rid}"
        if "rwe.com" in u or "rweprod" in u:
            return f"https://career5.successfactors.eu/career?company=rweProd&career_ns=job_listing&career_job_req_id={rid}"
    return u


def freshness_from_dt(dt: datetime | None) -> tuple[str, int | None, str]:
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


def parse_iso_dt(s: str) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


def infer_track(title: str) -> str:
    tracks = [name for name, pat in TRACK_PATTERNS if pat.search(title or "")]
    return "/".join(tracks[:2]) if tracks else "Adj"


def load_seen(path: str) -> tuple[set[str], set[str], set[str]]:
    if not path or not os.path.exists(path):
        return set(), set(), set()
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return (
        set(data.get("req_ids") or []),
        set(data.get("urls") or []),
        set(data.get("company_role_keys") or []),
    )


def norm_key(company: str, role: str) -> str:
    c = re.sub(r"\([^)]*\)", " ", (company or "").lower())
    c = re.sub(r"\b(gmbh|ag|se|kg|kgaa|mbh|co\.|deutschland|europe|inst\.?)\b", "", c)
    c = re.sub(r"[^a-z0-9]+", " ", c).strip()
    r = re.sub(r"\([^)]*\)", " ", (role or "").lower())
    tokens = [t for t in re.split(r"[^a-z0-9]+", r) if t and t not in STOP_WORDS and not t.isdigit()]
    return f"{c}::{' '.join(tokens[:6])}".strip()


MINIJOB_EXCLUDE_RE = re.compile(
    r"(pflege|altenpflege|krankenpflege|reinigung|putzkraft|gebäudereinigung|34a|sachkunde|meister|filialleitung|marktleitung|ausbildung|vollzeit)",
    re.I,
)


def scan_minijobs_bs(days: int, errors: list[str]) -> list[dict]:
    """Scan Braunschweig-local Track L safety-net jobs (<=10 km, Minijob + Teilzeit <=20h/wk) via Arbeitsagentur."""
    base = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v6/jobs"
    hdrs = {"X-API-Key": "jobboerse-jobsuche", "Accept": "application/json"}
    queries = [
        "Aushilfe Supermarkt",
        "Warenverräumung",
        "Verkaufshilfe",
        "Kasse",
        "Bäckerei",
        "Servicekraft",
        "Lagerhelfer",
        "Event",
        "Werkstudent Aushilfe",
        "Filialmitarbeiter",
    ]
    tasks = [(q, az) for q in queries for az in ("mj", "tz")]

    def fetch_one(q: str, az: str) -> list[dict]:
        params = {
            "was": q,
            "wo": "Braunschweig",
            "umkreis": "10",
            "arbeitszeit": az,
            "veroeffentlichtseit": str(days),
            "size": "20",
            "page": "1",
        }
        url = f"{base}?{urllib.parse.urlencode(params)}"
        out = []
        src_label = "Arbeitsagentur (Minijob)" if az == "mj" else "Arbeitsagentur (Teilzeit)"
        try:
            data = json.loads(http_get(url, headers=hdrs, timeout=10))
            for job in data.get("ergebnisliste") or []:
                title = (job.get("stellenangebotsTitel") or "").strip()
                if not title or MINIJOB_EXCLUDE_RE.search(title):
                    continue
                ref = (job.get("referenznummer") or "").strip()
                comp = (job.get("firma") or "Unknown").strip()
                locs = job.get("stellenlokationen") or []
                ort = (((locs[0] or {}).get("adresse") or {}).get("ort") if locs else None) or "Braunschweig"
                posted_raw = job.get("datumErsteVeroeffentlichung") or job.get("aenderungsdatum") or ""
                tier, age_d, posted_d = freshness_from_dt(parse_iso_dt(posted_raw))
                if age_d is not None and age_d > days:
                    continue
                ext = (job.get("externeUrl") or "").strip()
                aa_url = f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{ref}" if ref else ext
                out.append({
                    "title": title,
                    "company": comp,
                    "req_id": ref,
                    "location": ort,
                    "work_mode": "Minijob" if az == "mj" else "Teilzeit/<=20h",
                    "track": "L",
                    "posted": posted_d,
                    "freshness_tier": tier,
                    "age_days": age_d,
                    "source": src_label,
                    "url": ext or aa_url,
                })
        except Exception as e:
            errors.append(f"AA-TrackL({q},{az}): {e}")
        return out

    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        for res in ex.map(lambda args: fetch_one(*args), tasks):
            results.extend(res)
    return results


def scan_arbeitsagentur(queries: list[tuple[str, str, int]], days: int, errors: list[str]) -> list[dict]:
    results = []
    base = "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v6/jobs"
    hdrs = {"X-API-Key": "jobboerse-jobsuche", "Accept": "application/json"}

    def fetch_one(q: str, wo: str, radius: int) -> list[dict]:
        params = {
            "was": q,
            "wo": wo,
            "umkreis": str(radius),
            "veroeffentlichtseit": str(days),
            "size": "25",
            "page": "1",
        }
        if not wo:
            params.pop("wo")
            params.pop("umkreis")
            params["arbeitszeit"] = "ho"
        url = f"{base}?{urllib.parse.urlencode(params)}"
        out = []
        try:
            data = json.loads(http_get(url, headers=hdrs, timeout=10))
            for job in data.get("ergebnisliste") or []:
                title = (job.get("stellenangebotsTitel") or "").strip()
                if not STUDENT_RE.search(title) or EXCLUDE_TITLE_RE.search(title):
                    continue
                trk = infer_track(title)
                if trk == "Adj":
                    continue
                ref = (job.get("referenznummer") or "").strip()
                comp = (job.get("firma") or "Unknown").strip()
                locs = job.get("stellenlokationen") or []
                ort = (((locs[0] or {}).get("adresse") or {}).get("ort") if locs else None) or wo or "Remote"
                if job.get("homeofficemoeglich") and "remote" not in ort.lower():
                    ort = f"{ort} (HO)"
                posted_raw = job.get("datumErsteVeroeffentlichung") or job.get("aenderungsdatum") or ""
                tier, age_d, posted_d = freshness_from_dt(parse_iso_dt(posted_raw))
                if age_d is not None and age_d > days:
                    continue
                ext = (job.get("externeUrl") or "").strip()
                aa_url = f"https://www.arbeitsagentur.de/jobsuche/jobdetail/{ref}" if ref else ext
                direct = resolve_direct_ats_url(ext or aa_url, comp, ref)
                out.append({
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
                })
        except Exception as e:
            errors.append(f"AA({q},{wo}): {e}")
        return out

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        for res in ex.map(lambda args: fetch_one(*args), queries):
            results.extend(res)
    return results


def scan_sf_rss(company: str, rss_url: str, days: int, errors: list[str]) -> list[dict]:
    out = []
    try:
        xml_s = http_get(rss_url, timeout=12)
        root = ET.fromstring(xml_s)
        for it in root.findall(".//item"):
            title_raw = html_mod.unescape((it.findtext("title") or "").strip())
            link = (it.findtext("link") or "").split("?")[0].strip()
            pub_raw = (it.findtext("pubDate") or "").strip()
            if not STUDENT_RE.search(title_raw) or EXCLUDE_TITLE_RE.search(title_raw):
                continue
            if not GEO_TIER_RE.search(title_raw) and not GEO_TIER_RE.search(link):
                continue
            dt = None
            try:
                dt = email.utils.parsedate_to_datetime(pub_raw)
            except Exception:
                pass
            tier, age_d, posted_d = freshness_from_dt(dt)
            if age_d is not None and age_d > days:
                continue
            trk = infer_track(title_raw)
            if trk == "Adj":
                continue
            m_req = re.search(r"\((\d{4,6})\)", title_raw)
            rid = m_req.group(1) if m_req else link.rstrip("/").split("/")[-1]
            m_loc = re.search(r"\(([^()]+)\)\s*$", title_raw)
            loc = m_loc.group(1).strip() if m_loc else "Niedersachsen"
            out.append({
                "title": title_raw,
                "company": company,
                "req_id": rid,
                "location": loc,
                "track": trk,
                "posted": posted_d,
                "freshness_tier": tier,
                "age_days": age_d,
                "source": urllib.parse.urlparse(rss_url).netloc,
                "url": resolve_direct_ats_url(link, company, rid),
            })
    except Exception as e:
        errors.append(f"RSS({company}): {e}")
    return out


EXPIRED_BODY_RE = re.compile(
    r"(has been filled|job is no longer available|no longer accepting applications|"
    r"position has been filled|job posting has expired|this job is no longer|"
    r"stelle ist nicht mehr verf|stelle wurde bereits besetzt|"
    r"diese stelle ist leider nicht mehr|nicht mehr online|anzeige ist abgelaufen)",
    re.I,
)


def classify_portal_route(url: str) -> dict:
    """Return deterministic Phase 3 routing hints and shared-tenant keys."""
    u = (url or "").lower()
    if "recruiting.ferchau.com" in u or "cora.my.salesforce-sites.com" in u:
        return {"route": "browser", "reason": "cross_origin_upload_iframe", "shared_tenant": ""}
    if "company=vwaglpprod10" in u or "jobs.volkswagen-group.com" in u:
        return {"route": "browser", "reason": "standard", "shared_tenant": "VWAGLPPROD10"}
    if "company=dlrdeutsch" in u or "jobs.dlr.de" in u:
        return {"route": "browser", "reason": "standard", "shared_tenant": "dlrdeutsch"}
    if "company=rweprod" in u or "rwe.com" in u:
        return {"route": "browser", "reason": "standard", "shared_tenant": "rweProd"}
    if "jobs.siemens.com" in u:
        return {"route": "browser", "reason": "standard", "shared_tenant": "jobs.siemens.com"}
    if ".jobs.personio.de" in u:
        return {"route": "browser", "reason": "turnstile_possible", "shared_tenant": ""}
    return {"route": "browser", "reason": "standard", "shared_tenant": ""}


def preflight_urls(urls: list[str]) -> list[dict]:
    """Check job URLs for liveness/expiration and emit Phase 3 routing hints before Phase 2 tailoring."""
    def check_one(url: str) -> dict:
        routing = classify_portal_route(url)
        hdrs = {"User-Agent": USER_AGENT, "Accept-Language": "de-DE,de;q=0.9,en;q=0.8"}
        req = urllib.request.Request(url, headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                status = getattr(resp, "status", 200)
                final_url = resp.geturl()
                body = resp.read(200_000).decode("utf-8", errors="replace")
                final_routing = classify_portal_route(final_url)
                if final_routing["route"] == "cdp-applier" or final_routing["shared_tenant"]:
                    routing = final_routing
                m_exp = EXPIRED_BODY_RE.search(body)
                us_only_hint = bool(re.search(r"United States of America|authorized to work in the United States|US work authorization", body, re.I))
                remote_hint = bool(re.search(r"100\s*%\s*remote|full\s*remote|komplett\s*remote", body, re.I))
                if status in (404, 410) or m_exp:
                    return {
                        "url": url,
                        "final_url": final_url,
                        "status": status,
                        "alive": False,
                        "expired_match": m_exp.group(0) if m_exp else f"HTTP {status}",
                        "us_only_hint": us_only_hint,
                        "remote_hint": remote_hint,
                        **routing,
                    }
                return {
                    "url": url,
                    "final_url": final_url,
                    "status": status,
                    "alive": True,
                    "expired_match": "",
                    "us_only_hint": us_only_hint,
                    "remote_hint": remote_hint,
                    **routing,
                }
        except urllib.error.HTTPError as e:
            alive = e.code not in (404, 410)
            return {
                "url": url,
                "final_url": url,
                "status": e.code,
                "alive": alive,
                "expired_match": f"HTTP {e.code}" if not alive else "",
                "note": f"HTTP {e.code} (may require browser/JS)" if alive else "",
                **routing,
            }
        except Exception as e:
            return {
                "url": url,
                "final_url": url,
                "status": 0,
                "alive": True,
                "expired_match": "",
                "note": f"Fetch warning: {e}",
                **routing,
            }

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        return list(ex.map(check_one, urls))


def scan_personio_xml(company: str, xml_url: str, days: int, errors: list[str]) -> list[dict]:
    """Parse Personio public XML feeds directly in Python to avoid multi-MB LLM dumps."""
    out = []
    try:
        xml_s = http_get(xml_url, timeout=15)
        root = ET.fromstring(xml_s)
        base_host = urllib.parse.urlparse(xml_url).netloc
        for pos in root.findall("position"):
            title = (pos.findtext("name") or "").strip()
            if not STUDENT_RE.search(title) or EXCLUDE_TITLE_RE.search(title):
                continue
            office = (pos.findtext("office") or "").strip()
            add_offices = " ".join((o.text or "") for o in pos.findall(".//additionalOffices/office"))
            loc_str = f"{office} {add_offices}".strip()
            if not GEO_TIER_RE.search(loc_str) and not GEO_TIER_RE.search(title):
                continue
            dt = parse_iso_dt((pos.findtext("createdAt") or "").strip())
            tier, age_d, posted_d = freshness_from_dt(dt)
            if age_d is not None and age_d > days:
                continue
            trk = infer_track(title)
            if trk == "Adj":
                continue
            pid = (pos.findtext("id") or "").strip()
            apply_url = f"https://{base_host}/job/{pid}/apply" if pid else xml_url
            out.append({
                "title": title,
                "company": company,
                "req_id": pid,
                "location": office or "Remote",
                "track": trk,
                "posted": posted_d,
                "freshness_tier": tier,
                "age_days": age_d,
                "source": base_host,
                "url": apply_url,
            })
    except Exception as e:
        errors.append(f"Personio({company}): {e}")
    return out


def scan_stepstone(urls: list[tuple[str, str]], errors: list[str]) -> list[dict]:
    out = []
    for city_label, url in urls:
        try:
            body = http_get(url, timeout=12)
            found = re.findall(r'"url":"(https://www\.stepstone\.de/stellenangebote--[^"]+--(\d+)-inline\.html)[^"]*"', body)
            seen_local = set()
            for clean_url, sid in found:
                if sid in seen_local:
                    continue
                seen_local.add(sid)
                slug = clean_url.split("stellenangebote--", 1)[-1].rsplit(f"--{sid}-inline.html", 1)[0]
                human = slug.replace("-", " ")
                if not STUDENT_RE.search(human) or EXCLUDE_TITLE_RE.search(human):
                    continue
                trk = infer_track(human)
                if trk == "Adj":
                    continue
                out.append({
                    "title": human[:110],
                    "company": "(from StepStone slug)",
                    "req_id": sid,
                    "location": city_label,
                    "track": trk,
                    "posted": "recent(age<=7d)",
                    "freshness_tier": "<7d",
                    "age_days": None,
                    "source": "StepStone",
                    "url": clean_url,
                })
        except Exception as e:
            errors.append(f"StepStone({city_label}): {e}")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="Low-token deterministic job board scanner & preflight checker.")
    ap.add_argument("--scout", choices=["1", "2", "3", "all"], default="all")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--seen", default=DEFAULT_SEEN)
    ap.add_argument("--limit", type=int, default=35)
    ap.add_argument("--out", default="")
    ap.add_argument("--preflight", nargs="+", default=[], help="Check one or more job URLs for expiration and Phase 3 routing hints.")
    ap.add_argument("--minijob", "--safety-net", dest="minijob", action="store_true", help="Scan Braunschweig-local Track L safety-net jobs (<=10 km, Minijob + Teilzeit <=20h/wk) separately from Tracks A-K.")
    args = ap.parse_args()

    if args.preflight:
        res = {
            "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "results": preflight_urls(args.preflight),
        }
        payload = json.dumps(res, indent=2, ensure_ascii=False)
        if args.out:
            with open(args.out, "w", encoding="utf-8") as f:
                f.write(payload)
        print(payload)
        return

    seen_reqs, seen_urls, seen_keys = load_seen(args.seen)
    raw = []
    errors = []

    if args.minijob:
        raw.extend(scan_minijobs_bs(args.days, errors))
    elif args.scout in ("1", "all"):
        raw.extend(scan_arbeitsagentur([
            ("Werkstudent Simulation", "Braunschweig", 45),
            ("Werkstudent Batterie", "Braunschweig", 45),
            ("Praktikum Batterie", "Salzgitter", 40),
            ("Werkstudent KI", "Hannover", 35),
            ("Werkstudent Data", "Braunschweig", 45),
            ("Praktikum Simulation", "Wolfsburg", 40),
            ("Werkstudent Systemsimulation", "Braunschweig", 45),
            ("Werkstudent CFD", "", 0),
        ], args.days, errors))
        for kw in ["Werkstudent", "Praktikum"]:
            u = f"https://jobs.volkswagen-group.com/services/rss/job/?locale=de_DE&keywords={urllib.parse.quote(kw)}"
            raw.extend(scan_sf_rss("Volkswagen AG", u, args.days, errors))

    if not args.minijob and args.scout in ("2", "all"):
        raw.extend(scan_arbeitsagentur([
            ("Werkstudent Energie", "Hannover", 40),
            ("Werkstudent Wärmepumpe", "Hannover", 45),
            ("Werkstudent TGA", "Hannover", 45),
            ("Werkstudent CAD", "Braunschweig", 45),
            ("Werkstudent Konstruktion", "Braunschweig", 45),
            ("Werkstudent Prüfstand", "Braunschweig", 45),
            ("Werkstudent Versuch", "Hannover", 45),
            ("Praktikum Maschinenbau", "Braunschweig", 45),
            ("Werkstudent Projektmanagement", "Hannover", 40),
            ("Werkstudent Energieberatung", "Hannover", 45),
            ("Werkstudent Windenergie", "Hannover", 50),
        ], args.days, errors))
        raw.extend(scan_stepstone([
            ("Braunschweig/WOB", "https://www.stepstone.de/jobs/werkstudent-ingenieur/in-braunschweig?radius=30&ag=age_7"),
            ("Hannover", "https://www.stepstone.de/jobs/werkstudent-maschinenbau/in-hannover?radius=20&ag=age_7"),
            ("Hannover", "https://www.stepstone.de/jobs/werkstudent-energietechnik/in-hannover?radius=30&ag=age_7"),
            ("Braunschweig/WOB", "https://www.stepstone.de/jobs/werkstudent-cad/in-braunschweig?radius=30&ag=age_7"),
            ("Braunschweig/WOB", "https://www.stepstone.de/jobs/praktikum-maschinenbau/in-braunschweig?radius=30&ag=age_7"),
            ("Hannover", "https://www.stepstone.de/jobs/werkstudent-pruefstand/in-hannover?radius=30&ag=age_7"),
        ], errors))
        raw.extend(scan_personio_xml("1KOMMA5°", "https://1komma5grad.jobs.personio.de/xml", args.days, errors))

    if not args.minijob and args.scout in ("3", "all"):
        for loc in ["Braunschweig", "Hannover", "Göttingen"]:
            for kw in [f"(Student) AND locationSearch:({loc})", f"(Praktikum) AND locationSearch:({loc})"]:
                u = f"https://jobs.dlr.de/services/rss/job/?locale=de_DE&keywords={urllib.parse.quote(kw)}"
                raw.extend(scan_sf_rss("DLR", u, args.days, errors))
        for kw in ["Student", "Intern"]:
            u = f"https://jobs.dlr.de/services/rss/job/?locale=en_US&keywords={urllib.parse.quote(kw)}"
            raw.extend(scan_sf_rss("DLR", u, args.days, errors))
        for kw in ["Student", "Praktikum"]:
            u = f"https://jobs.fraunhofer.de/services/rss/job/?locale=de_DE&keywords={urllib.parse.quote(kw)}"
            raw.extend(scan_sf_rss("Fraunhofer", u, args.days, errors))

    deduped = []
    batch_keys = set()
    skipped_seen = 0
    for item in raw:
        rid = str(item.get("req_id") or "")
        k = norm_key(item.get("company", ""), item.get("title", ""))
        u = item.get("url") or ""
        slug_id_m = re.search(r"/(14\d{8})/?$", u)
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
        "scout": "minijob" if args.minijob else args.scout,
        "days": args.days,
        "raw_hits": len(raw),
        "filtered_already_seen": skipped_seen,
        "new_candidates_count": len(deduped),
        "errors": errors[:5],
        "candidates": deduped,
    }
    payload = json.dumps(digest, indent=2, ensure_ascii=False)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(payload)
    print(payload)


if __name__ == "__main__":
    main()
