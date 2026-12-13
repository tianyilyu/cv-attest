"""Shared synthetic fixtures for cv-attest tests (zero PII)."""

from __future__ import annotations

import hashlib
import functools
import http.server
import json
import threading
from pathlib import Path

import pytest
import yaml


@pytest.fixture()
def serve_html(tmp_path: Path):
    """Serve synthetic HTML on an ephemeral localhost port with joined cleanup."""
    servers = []

    def serve(html: str, filename: str = "portal.html") -> str:
        directory = tmp_path / f"http_{len(servers)}"
        directory.mkdir()
        (directory / filename).write_text(html, encoding="utf-8")
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(directory))
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        servers.append((server, thread))
        thread.start()
        return f"http://127.0.0.1:{server.server_port}/{filename}"

    yield serve
    for server, thread in reversed(servers):
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def build_minimal_pdf(text_lines: list[str]) -> bytes:
    """Create a minimal valid single-page PDF containing the given ASCII text lines."""
    escaped = []
    y = 740
    for line in text_lines:
        safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        escaped.append(f"BT /F1 12 Tf 50 {y} Td ({safe}) Tj ET")
        y -= 18
    stream = "\n".join(escaped).encode("latin-1")

    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n",
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        f"5 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("latin-1")
        + stream
        + b"\nendstream\nendobj\n",
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(pdf))
        pdf.extend(obj)
    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    pdf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    pdf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "latin-1"
        )
    )
    return bytes(pdf)


@pytest.fixture()
def sample_workspace(tmp_path: Path) -> Path:
    """Build a complete synthetic workspace with authoritative TeX/PDF, preferences, and data."""
    ws = tmp_path / "workspace"
    for sub in ("profile", "data", "portal_adapters", "assets", "private"):
        (ws / sub).mkdir(parents=True)

    tex_content = r"""
\name{}{Synthetic Candidate}
\mobile{00000000000}
\email{candidate@example.invalid}
\begin{abstract}
LLM Pretraining Engineer focusing on 2.58T tokens corpus cleaning and sandbox code synthesis.
\end{abstract}
\item \textbf{Demo University} \quad Computer Science (Master) \hfill 2026.09 -- 2028.07
\item \textbf{Acme AI} \quad Pretraining Data Intern (Contributor) \hfill 2026.05 -- 2026.11
\begin{itemize}
\item Built Ray + vLLM OCR pipeline and delivered \textbf{2.58T tokens} clean corpus with \textbf{50+} unit checks.
\end{itemize}
"""
    tex_path = ws / "profile" / "resume.tex"
    tex_path.write_text(tex_content, encoding="utf-8")

    pdf_bytes = build_minimal_pdf(
        [
            "Synthetic Candidate",
            "00000000000",
            "candidate@example.invalid",
            "Demo University Computer Science 2026.09 - 2028.07",
            "Acme AI Pretraining Data Intern 2026.05 - 2026.11",
            "Built Ray + vLLM OCR pipeline delivering 2.58T tokens and 50+ unit checks.",
        ]
    )
    pdf_path = ws / "profile" / "synthetic_cv.pdf"
    pdf_path.write_bytes(pdf_bytes)

    pdf_sha = hashlib.sha256(pdf_bytes).hexdigest()
    tex_sha = hashlib.sha256(tex_path.read_bytes()).hexdigest()

    (ws / "profile" / "resume_source.json").write_text(
        json.dumps(
            {
                "checked_on": "2026-12-01",
                "pdf_path": str(pdf_path),
                "tex_path": str(tex_path),
                "sha256": pdf_sha,
                "tex_sha256": tex_sha,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    facts = {
        "contact": {
            "name": "Synthetic Candidate",
            "mobile": "00000000000",
            "email": "candidate@example.invalid",
        },
        "education": [
            {
                "school": "Demo University",
                "major": "Computer Science",
                "degree": "Master",
                "status": "Enrolled",
                "start_month": "2026-09",
                "end_month": "2028-07",
                "end_is_expected": True,
            }
        ],
        "employment": [
            {
                "id": "acme_ai",
                "company": "Acme AI",
                "title": "Pretraining Data Intern",
                "start_month": "2026-05",
                "end_month": "2026-11",
                "default_variant": "compact",
                "variants": {
                    "compact": "Built Ray + vLLM OCR pipeline delivering 2.58T tokens and 50+ unit checks.",
                },
                "forbidden_phrases": ["Lead", "First Author"],
            }
        ],
        "summary_variants": {
            "full": "LLM Pretraining Engineer focusing on 2.58T tokens corpus cleaning.",
        },
        "skills": "Python, Ray, vLLM, Megatron-LM",
        "guardrails": {
            "global_forbidden_phrases": ["主导"],
            "allowed_extra_numbers": ["2026", "2028", "3", "5", "6"],
            "enforce_tex_grounding": True,
        },
    }
    (ws / "profile" / "facts.yaml").write_text(yaml.safe_dump(facts, allow_unicode=True), encoding="utf-8")

    (ws / "profile" / "preferences.json").write_text(
        json.dumps(
            {
                "graduation_month": "2028-07",
                "target_graduation_cohort": 2028,
                "general_duration_months": {"min": 3, "max": 6},
                "current_routine_window": {"start_month": "2027-01", "planned_months": 3, "max_months": 3},
                "earliest_start_after": "2027-01-01",
                "days_per_week": 5,
                "automation_enabled": False,
                # Only the synthetic submission tests exercise the opt-in path.
                "application_submission_enabled": True,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    (ws / "data" / "opportunities.json").write_text(
        json.dumps(
            {
                "checked_on": "2026-12-01",
                "coverage_note": "Synthetic fixture",
                "opportunities": [
                    {
                        "id": "demo-moka-1",
                        "company": "Synthetic Company",
                        "official_job_id": "synthetic-job-001",
                        "title": "Pretraining Researcher",
                        "cities": ["北京"],
                        "url": "https://synthetic.mokahr.com/recruitment/example/000000#/job/synthetic-job-001",
                        "entry_url": "https://synthetic.mokahr.com/",
                        "type": "Intern",
                        "direction": "Pretraining Data",
                        "source_tier": "official_browser",
                        "observed_on": "2026-12-01",
                        "posted_on": None,
                        "deadline": None,
                        "status": "open_observed",
                        "qualification": "needs_confirmation",
                        "fit": "high",
                        "priority": 1,
                        "match_reasons": ["Corpus governance"],
                        "qualification_evidence": "Listed on portal",
                        "gaps": ["Duration unconfirmed"],
                        "next_action": "Verify duration",
                        "conversion": {
                            "status": "unverified",
                            "target_graduation_cohort": 2028,
                            "minimum_months": None,
                            "current_three_month_window": "unverified",
                            "notes": "Pending verification",
                        },
                    }
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    (ws / "data" / "company_sources.json").write_text(
        json.dumps(
            {
                "checked_on": "2026-12-01",
                "sources": [{"company": "Synthetic Company", "url": "https://synthetic.mokahr.com/", "coverage": "detail_verified", "notes": "ok"}],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    (ws / "data" / "applications.json").write_text("[]", encoding="utf-8")
    (ws / "data" / "portal_maintenance.json").write_text(json.dumps({"portals": []}), encoding="utf-8")
    (ws / "private" / "accounts.json").write_text(
        json.dumps({"secret_marker": "SHOULD_NEVER_APPEAR_IN_DASHBOARD"}),
        encoding="utf-8",
    )
    (ws / "assets" / "dashboard.template.html").write_text(
        "<html><body><script id='d'>__PROJECT_DATA__</script></body></html>",
        encoding="utf-8",
    )
    return ws
