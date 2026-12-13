"""Synthetic regression coverage for form drift, baselines and application review."""

from __future__ import annotations

import json
from contextlib import nullcontext
from copy import deepcopy

import pytest

from cv_attest.adapters.generator import generate_adapter_from_schema
from cv_attest.adapters.validator import validate_adapter_against_schema
from cv_attest.cli import main
from cv_attest.facts import build_portal_packet
from cv_attest.form_probe import FINGERPRINT_VERSION, structural_fingerprint
from cv_attest.inspection import inspect_portal
from cv_attest.models import PortalAdapter, SelectorSpec
from cv_attest.runner import run_portal_sync, run_pre_submit_apply
from cv_attest.runner.form_guard import load_form_baseline
from fake_portal import Node, Page


URL = 'https://example.invalid/form'
PROBE = {'url': URL, 'fields': [{'tag': 'input', 'label': 'Full name', 'candidate_selector': '#name'}],
         'buttons': [{'text': 'Save', 'candidate_selector': '#save'}]}


def profile(**kwargs):
    return PortalAdapter(portal_id='profile', site='example.invalid', company='Demo', entry_url=URL,
                         basic_info={'name': {'selector': '#name', 'required': True}},
                         save_button={'selector': '#save'}, readback_checks=[{
                             'name': 'name', 'selector': '#name', 'expected_from': 'contact.name',
                             'route': 'edit', 'value_source': 'input_value', 'match_mode': 'exact',
                         }], **kwargs)


def application(url=URL, **kwargs):
    return PortalAdapter(portal_id='apply', site='example.invalid', company='Demo', entry_url=url,
                         scope='maintenance_and_apply', application_actions_enabled=True,
                         apply={'answers': {'name': {'selector': '#name', 'required': True}},
                                'submit_button': {'selector': '#submit'}, 'receipt_selector': '#receipt'}, **kwargs)


@pytest.fixture
def portal(monkeypatch):
    page = Page({'#name': Node(), '#file': Node(), '#submit': Node(tag='BUTTON'), '#receipt': Node(tag='DIV')})
    page.nodes['#save'] = Node(tag='BUTTON', action=page.save)
    page.evaluated_schema = deepcopy(PROBE)
    for module in ('playwright_runner', 'apply_runner'):
        monkeypatch.setattr(f'cv_attest.runner.{module}.browser_page', lambda *a, **kw: nullcontext(page))
    return page


def test_probe_semantics_preserve_counts_and_ignore_generated_ids():
    digest = structural_fingerprint(PROBE)
    updated = deepcopy(PROBE)
    updated['fields'][0].update(id='dynamic-5', label=' FULL  Name ', value='PRIVATE', candidate_selector='#changed')
    updated['sections'] = [{'label': 'Welcome'}]
    assert structural_fingerprint(updated) == digest
    for change in ({'disabled': True}, {'readonly': True}, {'required': True}, {'maxlength': 6},
                   {'options': ['A']}, {'tag': 'textarea'}, {'role': 'combobox'}, {'label': 'City'}):
        changed = deepcopy(updated)
        changed['fields'][0].update(change)
        assert structural_fingerprint(changed) != digest
    # Missing and numeric maxlength on otherwise identical fields must coexist.
    updated['fields'].append({**updated['fields'][0], 'maxlength': 50})
    assert structural_fingerprint(updated) != structural_fingerprint({**updated, 'fields': updated['fields'][::-1]})
    assert structural_fingerprint({**PROBE, 'fields': PROBE['fields'] * 2}) != digest
    assert structural_fingerprint({**PROBE, 'buttons': PROBE['buttons'] * 2}) != digest


def test_drafts_pin_modes_and_reject_invalid_probes(sample_workspace, capsys):
    sync = generate_adapter_from_schema('demo', PROBE)
    apply = generate_adapter_from_schema('demo', PROBE, mode='apply')
    assert sync.form_fingerprint == apply.form_fingerprint == structural_fingerprint(PROBE)
    assert sync.fingerprint_policy == 'block' and apply.fingerprint_policy == 'warn'
    changed = deepcopy(PROBE)
    changed['fields'][0]['required'] = True
    assert not validate_adapter_against_schema(sync, changed).passed
    assert validate_adapter_against_schema(apply, changed).warning_count == 1
    assert not validate_adapter_against_schema(apply, changed, strict=True).passed
    changed.update(fingerprint_version=FINGERPRINT_VERSION, structural_fingerprint=sync.form_fingerprint)
    assert not validate_adapter_against_schema(apply, changed).passed
    with pytest.raises(ValueError, match='probe'):
        generate_adapter_from_schema('demo', changed)
    with pytest.raises(ValueError, match='mode'):
        generate_adapter_from_schema('demo', {**PROBE, 'mode': 'apply'})
    assert not validate_adapter_against_schema(profile(fingerprint_policy='block')).passed
    assert not validate_adapter_against_schema({**sync.model_dump(), 'form_fingerprint': 'invalid'}).passed
    path = sample_workspace / 'probe.json'
    path.write_text(json.dumps(PROBE))
    existing = sample_workspace / 'portal_adapters' / 'demo.json'
    existing.write_text('{}')
    argv = ['--workspace', str(sample_workspace), 'adapter', 'generate', 'demo', '--schema', str(path)]
    assert main(argv) == 1 and not existing.with_suffix('.yaml').exists()
    assert main([*argv, '--out', str(existing)]) == 1 and existing.read_text() == '{}'


def test_sync_legacy_baseline_only_learns_after_verified_save(sample_workspace, portal):
    packet = build_portal_packet(sample_workspace)
    def sync(spec, **kwargs):
        return run_portal_sync(sample_workspace, packet, spec, headless=True, **kwargs)
    declined = sync(profile(), save_prompt_fn=lambda _: False)
    assert declined.save_declined and load_form_baseline(sample_workspace, 'profile') is None
    failed = profile()
    failed.readback_checks[0].expected_from = 'contact.email'
    assert sync(failed, auto_save=True).outcome == 'incomplete'
    assert load_form_baseline(sample_workspace, 'profile') is None
    first = sync(profile(), auto_save=True)
    assert first.outcome == 'verified' and first.warnings
    expected = structural_fingerprint(PROBE)
    assert load_form_baseline(sample_workspace, 'profile') == expected
    baseline = next((sample_workspace / 'private/form_fingerprints').glob('*.json'))
    assert baseline.stat().st_mode & 0o777 == 0o600
    assert packet.contact.name not in baseline.read_text()
    assert sync(profile(), auto_save=True).form_fingerprint_matches is True
    portal.evaluated_schema['fields'].append({'label': 'Additional question'})
    portal.clicks.clear()
    drifted = sync(profile(upload_before_fill=True, attachment={'selector': '#file', 'widget': 'file_upload'}), auto_save=True)
    assert drifted.outcome == 'blocked' and drifted.form_fingerprint_matches is False
    assert not portal.clicks and not drifted.fields_attempted and not drifted.screenshots
    assert drifted.form_fingerprint_source == 'workspace'
    warned = sync(profile(fingerprint_policy='warn'), auto_save=True)
    assert warned.outcome == 'verified' and warned.warnings
    assert load_form_baseline(sample_workspace, 'profile') == expected
    pinned = sync(profile(form_fingerprint=structural_fingerprint(portal.evaluated_schema)), auto_save=True)
    assert pinned.form_fingerprint_source == 'adapter' and pinned.form_fingerprint_matches
    baseline.write_text('[]')
    assert sync(profile(), auto_save=True).outcome == 'blocked'


@pytest.mark.parametrize('target', ['#save', '#name', '#file'])
def test_sync_ambiguous_target_prevents_upload(sample_workspace, portal, target):
    portal.nodes[target] = [Node(), Node()]
    spec = profile(upload_before_fill=True, attachment={'selector': '#file', 'widget': 'file_upload'})
    report = run_portal_sync(sample_workspace, build_portal_packet(sample_workspace), spec, auto_save=True, headless=True)
    assert report.outcome == 'blocked' and not report.fields_attempted and not portal.clicks


def apply_to(ws, spec, **kwargs):
    return run_pre_submit_apply(ws, build_portal_packet(ws), spec, job_url=spec.entry_url,
                                official_job_id='SYN-1', headless=True, **kwargs)


def test_apply_drift_warns_on_draft_or_blocks_before_fill(sample_workspace, portal):
    spec = application(form_fingerprint='0' * 64, fingerprint_policy='block')
    result = apply_to(sample_workspace, spec, confirm_submit=True)
    assert result.outcome == 'blocked' and not result.fields_filled and not portal.clicks
    spec.fingerprint_policy = 'warn'
    draft = apply_to(sample_workspace, spec)
    assert draft.outcome == 'draft' and draft.warnings and draft.fields_filled == ['name']
    assert load_form_baseline(sample_workspace, 'apply') is None


@pytest.mark.parametrize('preference', [None, False, 1, 'true', 'missing'])
def test_submission_needs_explicit_boolean(sample_workspace, portal, preference):
    path = sample_workspace / 'profile/preferences.json'
    value = {} if preference == 'missing' else {'application_submission_enabled': preference}
    path.write_text(json.dumps(value))
    assert apply_to(sample_workspace, application(), confirm_submit=True).outcome == 'blocked'
    assert not portal.navigations and not portal.clicks


@pytest.mark.parametrize('change', ['answer', 'navigation', 'adapter', 'pdf', 'duplicate_button', 'duplicate_receipt'])
def test_changed_preview_cancels_submit(sample_workspace, portal, change):
    spec = application()
    def confirm(prompt):
        assert 'SYN-1' in prompt and 'SHA-256' in prompt and 'pre_submit.png' in prompt
        if change == 'navigation':
            portal.url += '#other'
        elif change == 'answer':
            portal.nodes['#name'].value = 'Changed'
        elif change == 'adapter':
            spec.company = 'Different company'
        elif change == 'pdf':
            (sample_workspace / 'profile/synthetic_cv.pdf').write_bytes(b'changed')
        else:
            portal.nodes['#submit' if change == 'duplicate_button' else '#receipt'] = [Node(), Node()]
        return True
    report = apply_to(sample_workspace, spec, submit_prompt_fn=confirm)
    assert report.outcome == 'blocked' and report.review_digest and not report.submit_executed and not portal.clicks
    assert 'Synthetic Candidate' not in json.dumps(report.to_dict())


@pytest.mark.local_http
def test_browser_detects_drift_and_edited_answer(sample_workspace, serve_html, monkeypatch):
    from cv_attest.runner.browser import browser_page
    url = serve_html('<label>Name<input id="name"></label><button id="submit">Submit</button>')
    schema = inspect_portal(sample_workspace, 'apply', url=url, mode='apply', headless=True)
    spec = application(url, form_fingerprint=schema['structural_fingerprint'], fingerprint_policy='block')
    with browser_page(sample_workspace, 'browser_test', headless=True, cdp_url=None, browser_channel=None) as page:
        monkeypatch.setattr('cv_attest.runner.apply_runner.browser_page', lambda *a, **kw: nullcontext(page))
        def confirm(_):
            page.locator('#name').fill('Manually changed')
            return True
        result = apply_to(sample_workspace, spec, submit_prompt_fn=confirm)
        assert result.form_fingerprint_matches and not result.submit_executed
        assert any('changed after preview' in error for error in result.errors)
        spec.form_fingerprint = 'f' * 64
        blocked = apply_to(sample_workspace, spec, confirm_submit=True)
        assert blocked.outcome == 'blocked' and page.locator('#name').input_value() == ''


@pytest.mark.parametrize('mode', ['sync', 'apply'])
def test_empty_page_with_mappings_stops_before_upload_or_click(sample_workspace, portal, mode):
    portal.evaluated_schema = {'fields': [], 'buttons': [{'text': 'Submit'}]}
    if mode == 'sync':
        spec = profile(upload_before_fill=True, attachment={'selector': '#file', 'widget': 'file_upload'})
        report = run_portal_sync(sample_workspace, build_portal_packet(sample_workspace), spec,
                                 auto_save=True, headless=True)
    else:
        spec = application(fingerprint_policy='warn', form_fingerprint='a' * 64)
        report = apply_to(sample_workspace, spec, confirm_submit=True)
    assert report.outcome == 'blocked' and 'No form fields' in report.errors[0]
    assert not portal.clicks and not portal.nodes['#name'].value


def test_incomplete_dom_recovers_without_repeating_actions(sample_workspace, portal, monkeypatch):
    snapshots = iter([{'fields': []}, {**PROBE, 'fields': PROBE['fields'] * 2}, PROBE])
    monkeypatch.setattr(portal, 'evaluate', lambda script: next(snapshots))
    spec = profile(form_fingerprint=structural_fingerprint(PROBE), fingerprint_policy='block')
    report = run_portal_sync(sample_workspace, build_portal_packet(sample_workspace), spec,
                             headless=True, auto_save=True)
    assert report.outcome == 'verified' and portal.clicks == [portal.nodes['#save']]


@pytest.mark.parametrize('mode', ['sync', 'apply'])
def test_login_delay_cannot_upload_replaced_resume(sample_workspace, portal, mode):
    packet = build_portal_packet(sample_workspace)
    attachment = {'selector': '#file', 'widget': 'file_upload'}

    def change_file(_):
        (sample_workspace / 'profile/synthetic_cv.pdf').write_bytes(b'new version')

    if mode == 'sync':
        spec = profile(upload_before_fill=True, attachment=attachment)
        report = run_portal_sync(sample_workspace, packet, spec, auto_save=True, login_prompt_fn=change_file)
    else:
        spec = application()
        spec.apply.attachment = SelectorSpec(**attachment)
        report = run_pre_submit_apply(sample_workspace, packet, spec, job_url=URL, official_job_id='SYN-1',
                                      confirm_submit=True, login_prompt_fn=change_file)
    assert report.outcome == 'blocked' and 'Resume file changed' in report.errors[0]
    assert not portal.nodes['#file'].value and not portal.clicks
