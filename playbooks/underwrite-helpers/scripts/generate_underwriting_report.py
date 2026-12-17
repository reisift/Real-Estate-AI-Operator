#!/usr/bin/env python3
"""
Florida Cash Real Estate — Underwriting Report PDF Generator (v3)
Converts the rendered HTML underwriting report to PDF via WeasyPrint.

Usage:
    python generate_underwriting_report.py <data.json> <output.pdf>

Design decision — April 2026:
    Previously, this script built a PDF directly from deal.json using ReportLab.
    That meant we had TWO independent rendering paths (HTML via render_html_report,
    PDF via this file) that had to be kept in sync manually. When the renderer
    added new sections (Deal Snapshot, Flipper-Margin Matrix, etc.), they only
    appeared in the HTML, and the PDF silently fell behind.

    The fix: HTML is now the single source of truth. This script renders the
    HTML first (via render_html_report.py), then converts the HTML to PDF. Any
    section added to the HTML renderer automatically appears in the PDF.

Arg compatibility:
    For backward compatibility with pipeline.py and legacy call sites, this
    script accepts <data.json> <output.pdf>. It locates the associated HTML
    by swapping the output extension. If the HTML doesn't exist, it renders
    it first.
"""

import sys
import subprocess
from pathlib import Path

from weasyprint import HTML


def generate_pdf(deal_json_path: Path, output_pdf_path: Path) -> Path:
    """
    Render HTML (if not already rendered) then convert to PDF.
    Returns the PDF output path.
    """
    deal_json_path = Path(deal_json_path)
    output_pdf_path = Path(output_pdf_path)

    # Find or render the sibling HTML
    html_path = output_pdf_path.with_suffix(".html")

    if not html_path.exists():
        renderer = Path(__file__).parent / "render_html_report.py"
        if not renderer.exists():
            raise FileNotFoundError(f"render_html_report.py not found at {renderer}")
        result = subprocess.run(
            [sys.executable, str(renderer), str(deal_json_path), str(html_path)],
            capture_output=True, text=True
        )
        if result.returncode != 0:
            raise RuntimeError(f"HTML render failed:\n{result.stderr}")

    # Convert HTML → PDF
    HTML(filename=str(html_path)).write_pdf(str(output_pdf_path))
    return output_pdf_path


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("Usage: python generate_underwriting_report.py <data.json> <output.pdf>")
        sys.exit(1)

    deal_json = Path(sys.argv[1])
    output_pdf = Path(sys.argv[2])

    out = generate_pdf(deal_json, output_pdf)
    size_kb = out.stat().st_size // 1024
    print(f"Report generated: {out} ({size_kb:,} KB)")
