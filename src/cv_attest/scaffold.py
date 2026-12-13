"""Workspace scaffold generator (`cv-attest init`) for new users."""

from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path
from typing import Any

import yaml

GITIGNORE_TEMPLATE = """# Keep private credentials, sessions, generated packets, and browser profiles out of Git.
private/
.venv/
__pycache__/
*.pyc
.DS_Store
"""

DASHBOARD_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>cv-attest Career Workspace</title>
<style>
body{margin:0;background:#f4f7f3;color:#172825;font-family:-apple-system,BlinkMacSystemFont,sans-serif;line-height:1.6;padding:24px}
header{background:#173c32;color:#fff;padding:24px;border-radius:12px;margin-bottom:20px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:14px}
.card{background:#fff;border:1px solid #dce5df;border-radius:10px;padding:16px}
.muted{color:#657570;font-size:13px}
</style>
</head>
<body>
<header><h1>cv-attest Career Workspace</h1><p id="meta"></p></header>
<main>
  <h2>Opportunities</h2>
  <div id="opps" class="grid"></div>
  <h2>Portal Coverage</h2>
  <div id="sources" class="grid"></div>
</main>
<script id="project-data" type="application/json">__PROJECT_DATA__</script>
<script>
const data = JSON.parse(document.getElementById('project-data').textContent);
const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, char => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
}[char]));
document.getElementById('meta').textContent =
  `Cohort ${data.preferences.target_graduation_cohort} · Checked ${data.dataset.checked_on} · Submitted apps: ${data.application_count}`;
document.getElementById('opps').innerHTML = data.dataset.opportunities.length
  ? data.dataset.opportunities.map(o =>
      `<div class="card"><strong>${escapeHtml(o.company)}</strong><h3>${escapeHtml(o.title)}</h3><p class="muted">${escapeHtml(o.cities.join(' / '))} · ${escapeHtml(o.fit)}</p></div>`
    ).join('')
  : '<div class="card muted">No opportunities recorded yet. Edit data/opportunities.json and run cv-attest dashboard.</div>';
document.getElementById('sources').innerHTML = data.sources.sources.map(s =>
  `<div class="card"><strong>${escapeHtml(s.company)}</strong><div class="muted">${escapeHtml(s.coverage)}</div><p>${escapeHtml(s.notes)}</p></div>`
).join('');
</script>
</body>
</html>
"""


def init_workspace(target_dir: Path, *, force: bool = False) -> dict[str, Any]:
    """Create a clean, PII-free private workspace skeleton ready for user customization."""
    target = target_dir.resolve()
    if target.exists() and any(target.iterdir()) and not force:
        raise FileExistsError(
            f"Target directory {target} is not empty. Pass --force to initialize into an existing directory."
        )

    for sub in ("profile", "data", "portal_adapters", "assets", "daily", "private"):
        (target / sub).mkdir(parents=True, exist_ok=True)
    os.chmod(target / "private", 0o700)

    today = date.today().isoformat()
    (target / ".gitignore").write_text(GITIGNORE_TEMPLATE, encoding="utf-8")

    (target / "profile" / "resume_source.json").write_text(
        json.dumps(
            {
                "checked_on": today,
                "pdf_path": "profile/replace_with_your_cv.pdf",
                "tex_path": "profile/replace_with_your_cv.tex",
                "sha256": "REPLACE_WITH_PDF_SHA256",
                "tex_sha256": "REPLACE_WITH_TEX_SHA256",
                "role_focus": "Software / ML Engineering",
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    facts_template = {
        "contact": {
            "name": "Your Name",
            "mobile": "00000000000",
            "email": "candidate@example.invalid",
        },
        "education": [
            {
                "school": "Example University",
                "faculty": "School of Computing",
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
                "id": "example_intern",
                "company": "Example Lab",
                "department": "Core Systems",
                "title": "Research Engineering Intern",
                "start_month": "2026-05",
                "end_month": "2026-11",
                "exact_start_date": "2026-05-01",
                "exact_end_date": "2026-11-30",
                "default_variant": "compact",
                "variants": {
                    "compact": "Built data pipeline processing 100GB corpus with 99% test coverage.",
                },
                "forbidden_phrases": ["Lead", "Principal Investigator"],
            }
        ],
        "summary_variants": {
            "short": "CS Master candidate focusing on LLM systems and data pipelines.",
        },
        "projects": [],
        "skills": "Python, PyTorch, Spark, Ray",
        "unknown_fields_do_not_invent": ["ID numbers", "unverified metrics"],
        "guardrails": {
            "enforce_tex_grounding": True,
            "global_forbidden_phrases": ["主导", "第一作者"],
            "allowed_extra_numbers": ["2026", "2027", "2028", "3", "5", "6"],
            "numeric_equivalents": {},
        },
    }
    (target / "profile" / "facts.yaml").write_text(
        yaml.safe_dump(facts_template, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )

    (target / "profile" / "preferences.json").write_text(
        json.dumps(
            {
                "updated_on": today,
                "graduation_month": "2028-07",
                "target_graduation_cohort": 2028,
                "earliest_start_after": "2027-01-01",
                "days_per_week": 5,
                "preferred_cities": ["深圳", "上海", "北京"],
                "general_duration_months": {"min": 3, "max": 6},
                "current_routine_window": {"start_month": "2027-01", "planned_months": 3, "max_months": 3},
                "automation_enabled": False,
                "application_submission_enabled": False,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    (target / "profile" / "apply_answers.yaml").write_text(
        yaml.safe_dump(
            {
                "earliest_start_date": "2027-01-01",
                "available_duration": "3 months (routine) / 3-6 months (summer)",
                "preferred_city": "深圳",
                "referral_code": "",
            },
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    (target / "data" / "opportunities.json").write_text(
        json.dumps(
            {
                "checked_on": today,
                "coverage_note": "Initial empty dataset",
                "opportunities": [],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (target / "data" / "company_sources.json").write_text(
        json.dumps(
            {
                "checked_on": today,
                "sources": [
                    {
                        "company": "Example Portal",
                        "url": "https://jobs.bytedance.com/campus/",
                        "coverage": "pending",
                        "notes": "Replace with your target portals.",
                    }
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (target / "data" / "applications.json").write_text("[]\n", encoding="utf-8")
    (target / "data" / "portal_maintenance.json").write_text(
        json.dumps({"updated_on": today, "portals": []}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (target / "assets" / "dashboard.template.html").write_text(DASHBOARD_TEMPLATE, encoding="utf-8")

    accounts_path = target / "private" / "accounts.json"
    accounts_path.write_text(
        json.dumps(
            {"updated_on": today, "note": "Store masked hints only; never store passwords or tokens.", "accounts": []},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    os.chmod(accounts_path, 0o600)

    (target / "README.md").write_text(
        "# Private Career Workspace\n\n"
        "Generated by `cv-attest init`. Replace `profile/resume_source.json` and `profile/facts.yaml` "
        "with your own PDF/TeX paths and SHA-256 digests. Review the example preferences and answers. "
        "Keep this entire workspace private. Start with these offline checks.\n\n"
        "```bash\n"
        "cv-attest --workspace . doctor\n"
        "cv-attest --workspace . lint\n"
        "cv-attest --workspace . packet\n"
        "cv-attest --workspace . validate\n"
        "cv-attest --workspace . plan bytedance_campus\n"
        "cv-attest --workspace . dashboard\n"
        "```\n\nReview each portal before using `sync` or `apply`. An upload or autosave can "
        "send personal data before the final confirmation.\n",
        encoding="utf-8",
    )

    return {"workspace": str(target), "initialized_on": today}
