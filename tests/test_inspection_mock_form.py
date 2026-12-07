"""Real Playwright inspection/generation checks against a synthetic HTTP form."""

from __future__ import annotations

import json

import pytest

from cv_attest.adapters import load_adapter
from cv_attest.cli import main

pytestmark = pytest.mark.local_http

FORM_HTML = """<!doctype html><html><head><meta charset="utf-8"><title>Synthetic Form</title></head><body>
<h1>Synthetic Application</h1><section><h2>Contact</h2>
<label for="name">Full name</label><input id="name" value="PREFILLED-CANDIDATE-SENTINEL" required>
<label for="email">Email</label><input id="email" type="email" value="prefilled-sentinel@example.invalid">
<label for="start_date">Start date</label><input id="start_date" type="date" readonly>
<label for="city">City</label><select id="city"><option>Synthetic City</option><option>Demo City</option></select>
<label>Self evaluation<textarea id="self_evaluation" maxlength="200">PREFILLED-TEXTAREA-SENTINEL</textarea></label>
<textarea id="skills" aria-label="Skills">PREFILLED-SKILLS-SENTINEL</textarea>
<input id="file" type="file" style="display:none" data-test="resume-upload">
<input id="hidden" type="hidden" value="HIDDEN-VALUE-SENTINEL">
<input id="disabled" disabled placeholder="Synthetic unmapped field">
<button id="save">保存</button><button id="submit">Submit Application</button>
<button id="parse">解析并覆盖</button></section></body></html>"""


def test_inspect_generate_validate_cli_and_zero_prefilled_values(sample_workspace, serve_html, capsys):
    url = serve_html(FORM_HTML)
    argv = ['--workspace', str(sample_workspace)]
    assert main(argv + ['inspect', 'synthetic_probe', '--url', url, '--headless']) == 0
    capsys.readouterr()
    path = sample_workspace / 'private' / 'forms' / 'synthetic_probe.json'
    text = path.read_text(encoding='utf-8')
    schema = json.loads(text)
    assert path.stat().st_mode & 0o777 == 0o600
    assert schema['url'] == url and schema['title'] == 'Synthetic Form' and schema['mode'] == 'sync'
    assert len(schema['structural_fingerprint']) == 64 and schema['sections']
    assert all('value' not in field for field in schema['fields'])
    assert all(marker not in text for marker in ('PREFILLED-', 'prefilled-sentinel@example.invalid', 'HIDDEN-VALUE-SENTINEL'))
    assert '#hidden' not in {field['candidate_selector'] for field in schema['fields']}
    fields = {field['id']: field for field in schema['fields']}
    assert fields['name']['required'] and fields['start_date']['readonly'] and fields['disabled']['disabled']
    assert fields['file']['type'] == 'file' and fields['self_evaluation']['label'] == 'Self evaluation'
    assert fields['city']['options'] == ['Synthetic City', 'Demo City']
    assert next(button for button in schema['buttons'] if button['candidate_selector'] == '#parse')['is_hazard_candidate']
    assert main(argv + ['adapter', 'generate', 'synthetic_probe', '--schema', str(path)]) == 0
    assert main(argv + ['adapter', 'validate', 'synthetic_probe', '--schema', str(path), '--strict']) == 0
    capsys.readouterr()
    generated = load_adapter('synthetic_probe', sample_workspace)
    assert generated.adapter_status == 'unverified' and generated.self_evaluation.max_chars == 200
    assert generated.save_button.selector == '#save' and generated.hazards[0].selector == '#parse'
    assert main(argv + ['inspect', 'synthetic_apply', '--url', url, '--mode', 'apply', '--headless']) == 0
    capsys.readouterr()
    apply_schema = sample_workspace / 'private' / 'forms' / 'synthetic_apply.json'
    assert json.loads(apply_schema.read_text())['structural_fingerprint'] == schema['structural_fingerprint']
    assert main(argv + ['adapter', 'generate', 'synthetic_apply', '--mode', 'apply', '--schema', str(apply_schema)]) == 0
    apply = load_adapter('synthetic_apply', sample_workspace)
    assert not apply.application_actions_enabled and apply.apply.answers['preferred_city'].widget == 'select_dropdown'
