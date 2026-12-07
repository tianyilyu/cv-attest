"""Tests for `cv-attest init` onboarding and pre-submit `apply` gate."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
import yaml

from cv_attest.cli import main as cli_main
from cv_attest.facts import build_portal_packet
from cv_attest.models import PortalAdapter
from cv_attest.runner import run_pre_submit_apply
from conftest import build_minimal_pdf

MOCK_APPLY_HTML = """<!doctype html>
<html>
<head><meta charset="utf-8"><title>Mock Job Apply</title></head>
<body>
  <form id="apply-form">
    <input id="cand-name" />
    <input id="cand-email" />
    <input id="start-date" />
    <input type="file" id="resume-file" />
    <button type="button" id="submit-btn" onclick="submitApp()">Submit Application</button>
  </form>
  <div id="receipt" style="display:none"></div>
  <script>
    function submitApp() {
      const n = document.getElementById('cand-name').value;
      const f = document.getElementById('resume-file').files[0]?.name || '';
      document.getElementById('receipt').style.display = 'block';
      document.getElementById('receipt').textContent = 'RECEIPT-APP-2026-888:' + n + ':' + f;
    }
  </script>
</body>
</html>
"""


@pytest.fixture()
def mock_apply_server(serve_html):
    return serve_html(MOCK_APPLY_HTML, "apply.html")


def test_cli_init_scaffolds_end_to_end_workspace(tmp_path: Path):
    ws = tmp_path / "new_user_ws"
    assert cli_main(["init", str(ws)]) == 0
    assert (ws / "profile" / "facts.yaml").exists()
    assert (ws / "assets" / "dashboard.template.html").exists()

    # Simulate a new user dropping their own TeX + PDF and pinning SHA-256
    tex = ws / "profile" / "my_cv.tex"
    tex.write_text(
        r"\item Built data pipeline processing \textbf{100GB} corpus with \textbf{99\%} test coverage.",
        encoding="utf-8",
    )
    pdf = ws / "profile" / "my_cv.pdf"
    pdf_bytes = build_minimal_pdf(
        ["Your Name", "00000000000", "candidate@example.invalid", "100GB corpus 99% test coverage"]
    )
    pdf.write_bytes(pdf_bytes)

    src = json.loads((ws / "profile" / "resume_source.json").read_text(encoding="utf-8"))
    src["pdf_path"] = str(pdf)
    src["tex_path"] = str(tex)
    src["sha256"] = hashlib.sha256(pdf_bytes).hexdigest()
    src["tex_sha256"] = hashlib.sha256(tex.read_bytes()).hexdigest()
    (ws / "profile" / "resume_source.json").write_text(json.dumps(src), encoding="utf-8")

    assert cli_main(["--workspace", str(ws), "lint"]) == 0
    assert cli_main(["--workspace", str(ws), "packet"]) == 0
    assert cli_main(["--workspace", str(ws), "validate"]) == 0
    assert cli_main(["--workspace", str(ws), "plan", "bytedance_campus"]) == 0
    assert cli_main(["--workspace", str(ws), "dashboard"]) == 0
    assert (ws / "dashboard.html").exists()


@pytest.mark.local_http
def test_apply_pauses_before_submit_by_default_and_logs_receipt_when_confirmed(
    sample_workspace: Path, mock_apply_server: str
):
    (sample_workspace / "profile" / "apply_answers.yaml").write_text(
        yaml.safe_dump({"earliest_start_date": "2027-01-01"}), encoding="utf-8"
    )
    packet = build_portal_packet(sample_workspace, write_output=True)
    adapter = PortalAdapter.model_validate(
        {
            "portal_id": "mock_apply",
            "company": "Mock Lab",
            "site": "127.0.0.1",
            "entry_url": mock_apply_server,
            "scope": "maintenance_and_apply",
            "application_actions_enabled": True,
            "apply": {
                "attachment": {"selector": "#resume-file", "widget": "file_upload"},
                "answers": {
                    "name": {"selector": "#cand-name", "widget": "text_input"},
                    "email": {"selector": "#cand-email", "widget": "text_input"},
                    "earliest_start_date": {"selector": "#start-date", "widget": "text_input"},
                },
                "submit_button": {"selector": "#submit-btn", "widget": "text_input"},
                "receipt_selector": "#receipt",
            },
        }
    )

    # 1. Default mode: fills form & uploads PDF, never clicks Submit -> records "draft"
    draft_report = run_pre_submit_apply(
        sample_workspace,
        packet,
        adapter,
        job_url=f"{mock_apply_server}#/job/123",
        official_job_id="123",
        headless=True,
        confirm_submit=False,
    )
    assert draft_report.submit_executed is False
    assert draft_report.status_recorded == "draft"
    assert set(draft_report.fields_filled) == {"attachment", "name", "email", "earliest_start_date"}
    apps = json.loads((sample_workspace / "data" / "applications.json").read_text(encoding="utf-8"))
    assert apps[0]["status"] == "draft"

    # 2. Confirmed submit mode: clicks Submit, captures receipt -> records "submitted"
    sub_report = run_pre_submit_apply(
        sample_workspace,
        packet,
        adapter,
        job_url=f"{mock_apply_server}#/job/123",
        official_job_id="123",
        headless=True,
        confirm_submit=True,
    )
    assert sub_report.submit_executed is True
    assert sub_report.status_recorded == "submitted"
    assert "RECEIPT-APP-2026-888:Synthetic Candidate:synthetic_cv.pdf" in (sub_report.receipt_reference or "")
    apps = json.loads((sample_workspace / "data" / "applications.json").read_text(encoding="utf-8"))
    assert apps[0]["status"] == "submitted"
    assert apps[0]["receipt_reference"] == sub_report.receipt_reference


@pytest.mark.local_http
@pytest.mark.parametrize('receipt_mode', ['unchanged', 'hidden', 'missing'])
def test_apply_unknown_receipts_block_repeat_and_preserve_attempts(sample_workspace, serve_html, receipt_mode):
    initial = '<div id="receipt" style="display:none"></div>'
    if receipt_mode == 'unchanged':
        html = MOCK_APPLY_HTML.replace(initial, '<div id="receipt">EXISTING-SYNTHETIC-RECEIPT</div>')
        html = html.replace("'RECEIPT-APP-2026-888:' + n + ':' + f", "'EXISTING-SYNTHETIC-RECEIPT'")
    elif receipt_mode == 'hidden':
        html = MOCK_APPLY_HTML.replace(".style.display = 'block'", ".style.display = 'none'")
    else:
        html = MOCK_APPLY_HTML.replace(initial, '')
    url = serve_html(html, 'receipt.html')
    adapter = PortalAdapter.model_validate({
        'portal_id': 'synthetic_receipt', 'company': 'Synthetic Company', 'site': '127.0.0.1', 'entry_url': url,
        'scope': 'maintenance_and_apply', 'application_actions_enabled': True,
        'apply': {'submit_button': {'selector': '#submit-btn'}, 'receipt_selector': '#receipt'},
    })
    packet = build_portal_packet(sample_workspace)
    first = run_pre_submit_apply(sample_workspace, packet, adapter, job_url=url, official_job_id='synthetic-job', headless=True, confirm_submit=True)
    assert first.submit_executed and first.outcome == first.status_recorded == 'submission_unknown'
    second = run_pre_submit_apply(sample_workspace, packet, adapter, job_url=url, official_job_id='synthetic-job', headless=True, confirm_submit=True)
    assert second.outcome == 'blocked' and not second.submit_executed
    draft = run_pre_submit_apply(sample_workspace, packet, adapter, job_url=url, official_job_id='synthetic-job', headless=True)
    assert draft.outcome == 'draft'
    row = json.loads((sample_workspace / 'data' / 'applications.json').read_text())[0]
    assert row['status'] == 'submission_unknown'
    assert [attempt['outcome'] for attempt in row['attempts']] == ['submission_unknown', 'blocked', 'draft']
