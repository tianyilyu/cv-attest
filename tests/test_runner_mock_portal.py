"""End-to-end Playwright test against a local mock Feishu-style ATS portal."""

from __future__ import annotations

import functools
import http.server
import threading
from pathlib import Path

import pytest

from cv_attest.facts import build_portal_packet
from cv_attest.models import PortalAdapter
from cv_attest.runner import run_portal_sync

import yaml

MOCK_HTML = """<!doctype html>
<html>
<head><meta charset="utf-8"><title>Mock ATS Portal</title></head>
<body>
  <div id="view-pane" style="display:none">
    <h2>Profile View</h2>
    <div id="view-title"></div>
    <div id="view-desc"></div>
    <div id="view-eval"></div>
    <div id="view-attachment"></div>
  </div>

  <div id="edit-pane">
    <h2>Profile Edit</h2>
    <div data-form-field-id="internship_list">
      <input data-form-field-id="title" value="Old Title" />
      <textarea data-form-field-id="desc">Old Description</textarea>
    </div>
    <textarea data-form-field-name="self_evaluation">Old Evaluation</textarea>
    <input type="file" data-cy="inputUpload" />
    <button type="button" data-test="parseResume" onclick="triggerParseHazard()">Parse and Overwrite</button>
    <button type="button" data-test="saveResumeBtn" onclick="saveProfile()">Save</button>
  </div>

  <script>
    // Simulate React controlled state: only updates when 'input' event fires!
    const state = { title: 'Old Title', desc: 'Old Description', eval: 'Old Evaluation', file: '' };
    const titleEl = document.querySelector('input[data-form-field-id="title"]');
    const descEl = document.querySelector('textarea[data-form-field-id="desc"]');
    const evalEl = document.querySelector('textarea[data-form-field-name="self_evaluation"]');
    const fileEl = document.querySelector('input[data-cy="inputUpload"]');

    titleEl.addEventListener('input', (e) => { state.title = e.target.value; });
    descEl.addEventListener('input', (e) => { state.desc = e.target.value; });
    evalEl.addEventListener('input', (e) => { state.eval = e.target.value; });
    fileEl.addEventListener('change', (e) => {
      if (e.target.files && e.target.files.length) {
        state.file = e.target.files[0].name;
      }
    });

    function triggerParseHazard() {
      state.desc = 'CORRUPTED_BY_PARSE_RESUME';
      descEl.value = state.desc;
    }

    function saveProfile() {
      localStorage.setItem('mock_ats_saved', JSON.stringify(state));
      window.location.hash = '#view';
      renderMode();
    }

    function renderMode() {
      if (window.location.hash === '#view') {
        const saved = JSON.parse(localStorage.getItem('mock_ats_saved') || '{}');
        document.getElementById('edit-pane').style.display = 'none';
        document.getElementById('view-pane').style.display = 'block';
        document.getElementById('view-title').textContent = saved.title || '';
        document.getElementById('view-desc').textContent = saved.desc || '';
        document.getElementById('view-eval').textContent = saved.eval || '';
        document.getElementById('view-attachment').textContent = saved.file || '';
      } else {
        document.getElementById('edit-pane').style.display = 'block';
        document.getElementById('view-pane').style.display = 'none';
      }
    }
    window.addEventListener('hashchange', renderMode);
    renderMode();
  </script>
</body>
</html>
"""


@pytest.fixture()
def mock_ats_server(tmp_path: Path):
    web_dir = tmp_path / "web"
    web_dir.mkdir()
    (web_dir / "portal.html").write_text(MOCK_HTML, encoding="utf-8")
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(web_dir))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/portal.html"
    finally:
        server.shutdown()
        server.server_close()


def test_playwright_sync_and_readback_against_mock_portal(sample_workspace: Path, mock_ats_server: str):
    packet = build_portal_packet(sample_workspace, write_output=True)
    adapter = PortalAdapter.model_validate(
        {
            "portal_id": "mock_feishu",
            "company": "Mock Feishu ATS",
            "ats_family": "feishu_atsx",
            "site": "127.0.0.1",
            "entry_url": mock_ats_server,
            "profile_view_url": f"{mock_ats_server}#view",
            "profile_edit_url": f"{mock_ats_server}#edit",
            "attachment": {"selector": 'input[data-cy="inputUpload"]', "widget": "file_upload"},
            "self_evaluation": {
                "selector": 'textarea[data-form-field-name="self_evaluation"]',
                "widget": "react_controlled",
            },
            "save_button": {"selector": 'button[data-test="saveResumeBtn"]', "widget": "text_input"},
            "employment": {
                "list_selector": '[data-form-field-id="internship_list"]',
                "title": {"selector": 'input[data-form-field-id="title"]', "widget": "react_controlled"},
                "description": {"selector": 'textarea[data-form-field-id="desc"]', "widget": "react_controlled"},
            },
            "hazards": [
                {
                    "selector": '[data-test="parseResume"]',
                    "action": "never_click",
                    "reason": "Would corrupt descriptions",
                }
            ],
            "readback_checks": [
                {
                    "name": "employment_0_title",
                    "selector": "#view-title",
                    "expected_from": "employment[0].title",
                    "match_mode": "exact",
                },
                {
                    "name": "employment_0_desc",
                    "selector": "#view-desc",
                    "expected_from": "employment[0].description",
                    "match_mode": "exact",
                },
                {
                    "name": "self_evaluation",
                    "selector": "#view-eval",
                    "expected_from": "self_evaluation.text",
                    "match_mode": "exact",
                },
                {
                    "name": "attachment",
                    "selector": "#view-attachment",
                    "expected_from": "attachment.filename",
                    "match_mode": "exact",
                },
            ],
        }
    )

    report = run_portal_sync(
        sample_workspace,
        packet,
        adapter,
        headless=True,
        auto_save=True,
    )
    assert report.errors == []
    assert report.save_executed is True
    assert report.readback_passed is True
    assert '[data-test="parseResume"]' in report.hazards_guarded
    assert all(item.passed for item in report.readback_outcomes)


MULTI_CARD_HTML = """<!doctype html>
<html>
<head><meta charset="utf-8"><title>Multi-Card Mock ATS</title></head>
<body>
  <div id="view" style="display:none">
    <div id="v-name"></div>
    <div id="v-c0"></div><div id="v-d0"></div>
    <div id="v-c1"></div><div id="v-d1"></div>
  </div>
  <div id="edit">
    <input id="cand-name" value="" />
    <div id="emp-list">
      <div class="emp-card">
        <input class="emp-comp" /><input class="emp-title" /><input class="emp-start" /><textarea class="emp-desc"></textarea>
      </div>
      <div class="emp-card">
        <input class="emp-comp" /><input class="emp-title" /><input class="emp-start" /><textarea class="emp-desc"></textarea>
      </div>
    </div>
    <input type="file" id="pdf-up" />
    <div id="parse-modal" style="display:none">
      <button type="button" id="btn-overwrite" onclick="clobber()">Overwrite</button>
      <button type="button" id="btn-dismiss" onclick="document.getElementById('parse-modal').style.display='none'">Keep Manual</button>
    </div>
    <button type="button" id="save" onclick="doSave()">Save</button>
  </div>
  <script>
    document.getElementById('pdf-up').addEventListener('change', () => {
      document.getElementById('parse-modal').style.display = 'block';
    });
    function clobber() {
      document.querySelectorAll('.emp-comp')[0].value = 'CLOBBERED';
    }
    function doSave() {
      const comps = [...document.querySelectorAll('.emp-comp')].map(e => e.value);
      const starts = [...document.querySelectorAll('.emp-start')].map(e => e.value);
      localStorage.setItem('mc', JSON.stringify({name: document.getElementById('cand-name').value, comps, starts}));
      location.hash = '#view';
      render();
    }
    function render() {
      if (location.hash === '#view') {
        const d = JSON.parse(localStorage.getItem('mc') || '{}');
        document.getElementById('edit').style.display = 'none';
        document.getElementById('view').style.display = 'block';
        document.getElementById('v-name').textContent = d.name || '';
        document.getElementById('v-c0').textContent = (d.comps || [])[0] || '';
        document.getElementById('v-d0').textContent = (d.starts || [])[0] || '';
        document.getElementById('v-c1').textContent = (d.comps || [])[1] || '';
        document.getElementById('v-d1').textContent = (d.starts || [])[1] || '';
      }
    }
    window.addEventListener('hashchange', render);
  </script>
</body>
</html>
"""


def test_playwright_multi_card_dates_company_and_dismiss_modal(sample_workspace: Path, tmp_path: Path):
    facts_path = sample_workspace / "profile" / "facts.yaml"
    facts = yaml.safe_load(facts_path.read_text(encoding="utf-8"))
    facts["employment"][0]["exact_start_date"] = "2026-05-06"
    facts["employment"].append(
        {
            "id": "second_lab",
            "company": "Beta Lab",
            "title": "Systems Intern",
            "start_month": "2026-02",
            "end_month": "2026-05",
            "exact_start_date": "2026-02-09",
            "default_variant": "compact",
            "variants": {"compact": "2.58T pipeline support."},
        }
    )
    facts_path.write_text(yaml.safe_dump(facts, allow_unicode=True), encoding="utf-8")
    packet = build_portal_packet(sample_workspace, write_output=True)

    web_dir = tmp_path / "mc_web"
    web_dir.mkdir()
    (web_dir / "mc.html").write_text(MULTI_CARD_HTML, encoding="utf-8")
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(web_dir))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/mc.html"
        adapter = PortalAdapter.model_validate(
            {
                "portal_id": "multi_mock",
                "company": "Multi Mock",
                "site": "127.0.0.1",
                "entry_url": url,
                "profile_view_url": f"{url}#view",
                "profile_edit_url": f"{url}#edit",
                "basic_info": {"name": {"selector": "#cand-name", "widget": "text_input"}},
                "attachment": {"selector": "#pdf-up", "widget": "file_upload"},
                "parse_dismiss_selector": "#btn-dismiss",
                "save_button": {"selector": "#save", "widget": "text_input"},
                "employment": {
                    "list_selector": "#emp-list",
                    "item_selector": ".emp-card",
                    "company": {"selector": ".emp-comp", "widget": "text_input"},
                    "title": {"selector": ".emp-title", "widget": "text_input"},
                    "start_month": {"selector": ".emp-start", "widget": "date_input", "date_format": "YYYY-MM-DD"},
                    "description": {"selector": ".emp-desc", "widget": "textarea"},
                },
                "hazards": [{"selector": "#btn-overwrite", "action": "never_click", "reason": "Clobbers company"}],
                "readback_checks": [
                    {"name": "name", "selector": "#v-name", "expected_from": "contact.name", "match_mode": "exact"},
                    {"name": "c0", "selector": "#v-c0", "expected_from": "employment[0].company", "match_mode": "exact"},
                    {"name": "c1", "selector": "#v-c1", "expected_from": "employment[1].company", "match_mode": "exact"},
                ],
            }
        )
        report = run_portal_sync(sample_workspace, packet, adapter, headless=True, auto_save=True)
        assert report.errors == []
        assert report.readback_passed is True
        assert "employment[0].start_month" in report.fields_attempted
        assert "employment[1].company" in report.fields_attempted
    finally:
        server.shutdown()
        server.server_close()
