#!/usr/bin/env python3
"""Universal JSON-driven CV/Resume & Cover Letter HTML + PDF builder.

Lets Tailor subagents emit a compact JSON spec instead of rewriting full HTML
boilerplate per job, then renders print-ready PDFs via scripts/render_pdf.py
and checks page counts in a single command.
"""
from __future__ import annotations

import argparse
import html as html_mod
import json
import sys
from datetime import datetime
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parent
RESOURCES_DIR = SKILL_DIR / "resources"
sys.path.insert(0, str(SCRIPT_DIR))
import render_pdf as rp  # noqa: E402


def esc(text: str) -> str:
    return html_mod.escape(text or "", quote=False)


def render_entries(entries: list[dict]) -> str:
    blocks = []
    for e in entries:
        bullets_html = "\n".join(f"        <li>{b}</li>" for b in (e.get("bullets") or []))
        sub_html = f'      <div class="entry-sub">{e["subtitle"]}</div>\n' if e.get("subtitle") else ""
        org_part = f' · <span class="entry-org">{esc(e["org"])}</span>' if e.get("org") else ""
        blocks.append(
            '    <div class="entry">\n'
            '      <div class="entry-header">\n'
            f'        <div><span class="entry-title">{esc(e.get("title", ""))}</span>{org_part}</div>\n'
            f'        <div class="entry-date">{esc(e.get("date", ""))}</div>\n'
            '      </div>\n'
            f"{sub_html}"
            '      <ul class="bullets">\n'
            f"{bullets_html}\n"
            '      </ul>\n'
            '    </div>'
        )
    return "\n".join(blocks)


def render_skills(rows: list[list[str] | tuple[str, str]]) -> str:
    out = []
    for label, val in rows:
        out.append(
            '      <div class="skill-row">\n'
            f'        <div class="skill-label">{label}</div>\n'
            f'        <div class="skill-value">{val}</div>\n'
            '      </div>'
        )
    return "\n".join(out)


def resolve_css_uri(explicit: str | None, fallback_name: str) -> str:
    if explicit:
        p = Path(explicit).expanduser().resolve()
        if p.is_file():
            return p.as_uri()
    return (RESOURCES_DIR / fallback_name).resolve().as_uri()


def build_cv_html(spec: dict, css_uri: str) -> str:
    lang = (spec.get("lang") or "en").lower()
    cand = spec.get("candidate") or {}
    name = esc(cand.get("name", "Candidate Name"))
    headline = esc(spec.get("headline") or cand.get("headline", ""))
    contact_items = cand.get("contact") or []
    contact_html = "\n      ".join(f"<span>{c}</span>" for c in contact_items)
    meta_html = f'    <div class="header-meta">{cand["availability"]}</div>\n' if cand.get("availability") else ""

    sections_html = []
    if spec.get("profile"):
        prof_title = spec.get("profile_title") or ("Profil" if lang == "de" else "Profile")
        sections_html.append(
            f'  <section class="section">\n'
            f'    <div class="section-title">{esc(prof_title)}</div>\n'
            f'    <p class="profile-text">{spec["profile"].strip()}</p>\n'
            f'  </section>'
        )

    for sec in spec.get("sections") or []:
        if sec.get("page_break_before"):
            p2_hdr = esc(sec.get("running_header") or f"{cand.get('name', '')} · {spec.get('role', '')}")
            p2_pg = esc(sec.get("page_label") or ("Seite 2 von 2" if lang == "de" else "Page 2 of 2"))
            sections_html.append(
                '  <div class="page-break"></div>\n'
                '  <div class="p2-running-header">\n'
                f'    <span>{p2_hdr}</span>\n'
                f'    <span>{p2_pg}</span>\n'
                '  </div>'
            )
        if sec.get("skills"):
            sections_html.append(
                f'  <section class="section">\n'
                f'    <div class="section-title">{esc(sec["title"])}</div>\n'
                f'    <div class="skill-grid">\n{render_skills(sec["skills"])}\n    </div>\n'
                f'  </section>'
            )
        elif sec.get("entries"):
            sections_html.append(
                f'  <section class="section">\n'
                f'    <div class="section-title">{esc(sec["title"])}</div>\n'
                f'{render_entries(sec["entries"])}\n'
                f'  </section>'
            )

    title = esc(f"{cand.get('name', 'Candidate')} – {spec.get('role', '')} ({spec.get('company', '')})")
    return f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
  <meta charset="UTF-8" />
  <title>{title}</title>
  <link rel="stylesheet" href="{css_uri}" />
</head>
<body>
  <header class="header">
    <div class="header-name">{name}</div>
    <div class="header-headline">{headline}</div>
    <div class="header-contact">
      {contact_html}
    </div>
{meta_html}  </header>

{chr(10).join(sections_html)}
</body>
</html>
"""


def build_letter_html(spec: dict, css_uri: str) -> str:
    lang = (spec.get("lang") or "en").lower()
    cand = spec.get("candidate") or {}
    name = esc(cand.get("name", "Candidate Name"))
    sender_contact = esc(cand.get("sender_contact") or " · ".join(cand.get("contact") or []))
    date_line = esc(spec.get("date_line") or datetime.now().strftime("%Y-%m-%d"))
    rec_lines = spec.get("recipient_lines") or [spec.get("company", "Hiring Team")]
    rec_html = "<br />\n    ".join(
        f"<strong>{esc(rec_lines[0])}</strong>" if i == 0 else esc(line)
        for i, line in enumerate(rec_lines)
    )
    subject = esc(spec.get("subject") or f"Application: {spec.get('role', '')}")
    salutation = esc(spec.get("salutation") or ("Sehr geehrte Damen und Herren," if lang == "de" else "Dear Hiring Team,"))
    paragraphs = "\n  ".join(f"<p>{p.strip()}</p>" for p in (spec.get("paragraphs") or []))
    closing = esc(spec.get("closing") or ("Mit freundlichen Grüßen" if lang == "de" else "Kind regards,"))

    return f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
  <meta charset="UTF-8" />
  <title>{subject}</title>
  <link rel="stylesheet" href="{css_uri}" />
</head>
<body>
  <div class="sender-bar">
    <div class="sender-name">{name}</div>
    <div class="sender-contact">{sender_contact}</div>
  </div>
  <div class="recipient">
    {rec_html}
  </div>
  <div class="date-line">{date_line}</div>
  <div class="subject">{subject}</div>

  <p>{salutation}</p>
  {paragraphs}

  <div class="closing">{closing}</div>
  <div class="signature">{name}</div>
</body>
</html>
"""


def main() -> None:
    ap = argparse.ArgumentParser(description="Build tailored CV/Resume & Cover Letter HTML + PDFs from a compact JSON spec.")
    ap.add_argument("spec", help="Path to spec.json inside applications/<ID>_<Company>/")
    ap.add_argument("--cv-css", default="", help="Optional path to custom cv_style.css")
    ap.add_argument("--letter-css", default="", help="Optional path to custom letter_style.css")
    ap.add_argument("--expected-cv-pages", type=int, default=2, help="Expected CV page count (default: 2)")
    ap.add_argument("--no-pdf", action="store_true", help="Write HTML only without rendering PDFs")
    args = ap.parse_args()

    spec_path = Path(args.spec).resolve()
    out_dir = spec_path.parent
    spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))

    lang = (spec.get("lang") or "en").lower()
    slug = spec.get("slug") or "".join(c for c in spec.get("company", "Role") if c.isalnum())[:20]
    slug_l = slug.lower()

    cv_css_uri = resolve_css_uri(args.cv_css or spec.get("cv_css"), "cv_style.css")
    letter_css_uri = resolve_css_uri(args.letter_css or spec.get("letter_css"), "letter_style.css")

    cv_html_path = out_dir / f"cv_{slug_l}_{lang}.html"
    letter_html_path = out_dir / f"letter_{slug_l}_{lang}.html"
    cv_html_path.write_text(build_cv_html(spec, cv_css_uri), encoding="utf-8")
    letter_html_path.write_text(build_letter_html(spec, letter_css_uri), encoding="utf-8")

    result = {
        "spec": str(spec_path),
        "cv_html": str(cv_html_path),
        "letter_html": str(letter_html_path),
    }

    if not args.no_pdf:
        browser_exe = rp.find_browser()
        cv_pdf_path = out_dir / (spec.get("cv_pdf_name") or f"CV_{slug}_{lang.upper()}.pdf")
        letter_pdf_path = out_dir / (spec.get("letter_pdf_name") or f"Cover_Letter_{slug}.pdf")
        cv_bytes, cv_pages = rp.render_pdf(browser_exe, cv_html_path, cv_pdf_path)
        let_bytes, let_pages = rp.render_pdf(browser_exe, letter_html_path, letter_pdf_path)
        expected_cv = int(spec.get("expected_cv_pages", args.expected_cv_pages))
        result.update({
            "cv_pdf": str(cv_pdf_path),
            "cv_bytes": cv_bytes,
            "cv_pages": cv_pages,
            "letter_pdf": str(letter_pdf_path),
            "letter_bytes": let_bytes,
            "letter_pages": let_pages,
            "page_check_ok": (cv_pages == expected_cv and let_pages == 1),
        })

    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
