#!/usr/bin/env python3
"""Cross-platform headless Chromium/Chrome/Edge HTML-to-PDF renderer.

Stdlib-only helper for deterministically converting tailored HTML resumes,
CVs, and cover letters into clean, print-ready PDFs without browser headers
or footers.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile


def find_browser(explicit_path: str | None = None) -> Path:
    """Locate Chrome, Edge, or Chromium executable across Windows, macOS, Linux."""
    if explicit_path:
        candidate = Path(explicit_path).expanduser().resolve()
        if candidate.is_file():
            return candidate
        raise FileNotFoundError(f"Specified browser executable not found: {candidate}")

    system = platform.system().lower()

    which_names = [
        "google-chrome",
        "google-chrome-stable",
        "chromium",
        "chromium-browser",
        "microsoft-edge",
        "microsoft-edge-stable",
        "msedge",
        "chrome",
    ]
    for name in which_names:
        resolved = shutil.which(name)
        if resolved:
            return Path(resolved)

    platform_candidates: list[str] = []
    if system == "windows":
        platform_candidates = [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        ]
    elif system == "darwin":
        platform_candidates = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ]
    else:
        platform_candidates = [
            "/usr/bin/google-chrome",
            "/usr/bin/chromium",
            "/usr/bin/chromium-browser",
            "/usr/bin/microsoft-edge",
            "/snap/bin/chromium",
        ]

    for raw_path in platform_candidates:
        candidate = Path(raw_path)
        if candidate.is_file():
            return candidate

    raise FileNotFoundError(
        "No supported headless browser found (Chrome, Edge, or Chromium). "
        "Install one or pass --browser /path/to/executable."
    )


def estimate_pdf_pages(pdf_path: Path) -> int:
    """Estimate PDF page count by counting non-Pages /Type /Page dictionaries."""
    data = pdf_path.read_bytes()
    return len(re.findall(rb"/Type\s*/Page\b(?!s)", data))


def render_pdf(browser_exe: Path, html_path: Path, pdf_path: Path) -> tuple[int, int]:
    """Render a local HTML file to PDF and return (byte_size, estimated_pages)."""
    html_resolved = html_path.expanduser().resolve()
    pdf_resolved = pdf_path.expanduser().resolve()

    if not html_resolved.is_file():
        raise FileNotFoundError(f"Input HTML not found: {html_resolved}")

    pdf_resolved.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="render_pdf_") as tmp_dir:
        cmd = [
            str(browser_exe),
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--allow-file-access-from-files",
            "--no-pdf-header-footer",
            f"--user-data-dir={tmp_dir}",
            f"--print-to-pdf={pdf_resolved}",
            html_resolved.as_uri(),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if (
            result.returncode != 0
            or not pdf_resolved.is_file()
            or pdf_resolved.stat().st_size == 0
        ):
            raise RuntimeError(
                f"Failed to render {html_resolved.name} -> {pdf_resolved.name} "
                f"(exit={result.returncode}): {result.stderr.strip()}"
            )

    size_bytes = pdf_resolved.stat().st_size
    pages = estimate_pdf_pages(pdf_resolved)
    return size_bytes, pages


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Parse CLI arguments for single-file or batch --pair rendering."""
    parser = argparse.ArgumentParser(
        description="Render HTML files to clean print-ready PDFs via headless Chromium/Edge/Chrome."
    )
    parser.add_argument("input_html", nargs="?", help="Input HTML file (single-file mode)")
    parser.add_argument("output_pdf", nargs="?", help="Output PDF file (single-file mode)")
    parser.add_argument(
        "--pair",
        nargs=2,
        action="append",
        metavar=("HTML", "PDF"),
        help="Input HTML and output PDF pair (repeatable for batch mode)",
    )
    parser.add_argument(
        "--browser",
        default=None,
        help="Optional explicit path to Chrome, Edge, or Chromium executable",
    )
    args = parser.parse_args(argv)

    pairs: list[tuple[Path, Path]] = []
    if args.input_html or args.output_pdf:
        if not (args.input_html and args.output_pdf):
            parser.error("Single-file mode requires both input_html and output_pdf.")
        pairs.append((Path(args.input_html), Path(args.output_pdf)))

    if args.pair:
        for html_in, pdf_out in args.pair:
            pairs.append((Path(html_in), Path(pdf_out)))

    if not pairs:
        parser.error("Provide input_html output_pdf or one or more --pair HTML PDF arguments.")

    args.pairs = pairs
    return args


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    args = parse_args(sys.argv[1:] if argv is None else argv)
    try:
        browser_exe = find_browser(args.browser)
        for html_path, pdf_path in args.pairs:
            size_bytes, pages = render_pdf(browser_exe, html_path, pdf_path)
            print(
                f"OK: {pdf_path.resolve()} "
                f"({size_bytes:,} bytes, ~{pages} page{'s' if pages != 1 else ''})"
            )
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
