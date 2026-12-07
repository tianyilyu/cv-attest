"""Synthetic unit coverage for strict schemas, grounding, plans, and execution gates."""

from __future__ import annotations

import json
from contextlib import nullcontext
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from cv_attest.adapters import build_update_plan, load_adapter
from cv_attest.adapters.generator import generate_adapter_from_schema
from cv_attest.adapters.validator import validate_adapter_against_schema
from cv_attest.cli import main
from cv_attest.discovery import validate_workspace_data
from cv_attest.facts import build_portal_packet
from cv_attest.guardrails import run_guardrails
from cv_attest.models import (
    ApplySpec, BasicInfoAdapterSpec, EducationAdapterSpec, EmploymentAdapterSpec,
    HazardRule, PortalAdapter, PortalRules, ProjectAdapterSpec, ReadbackFieldSpec, SelectorSpec,
)
from cv_attest.runner.apply_runner import ApplyReport, _record_application_ledger, load_apply_answers, run_pre_submit_apply
from cv_attest.runner.playwright_runner import SyncReport, evaluate_readback, resolve_expected_value, run_portal_sync
from cv_attest.runner.widgets import fill_locator
from fake_portal import Node, Page


def adapter(**kwargs):
    return PortalAdapter(portal_id='synthetic', company='Synthetic Company', site='example.invalid',
                         entry_url='https://example.invalid/view', profile_edit_url='https://example.invalid/edit', **kwargs)


@pytest.mark.parametrize(('model', 'data'), [
    (PortalAdapter, dict(portal_id='x', company='X', site='example.invalid', entry_url='https://example.invalid')),
    (SelectorSpec, dict(selector='#field')),
    (BasicInfoAdapterSpec, {}),
    (EmploymentAdapterSpec, dict(list_selector='#list', title={'selector': '#title'}, description={'selector': '#desc'})),
    (EducationAdapterSpec, dict(list_selector='#list')),
    (ProjectAdapterSpec, dict(list_selector='#list')),
    (HazardRule, dict(selector='#parse', reason='Synthetic hazard')),
    (ReadbackFieldSpec, dict(name='field', selector='#field', expected_from='contact.name')),
    (PortalRules, {}),
    (ApplySpec, {}),
])
def test_adapter_models_reject_unknown_keys(model, data):
    with pytest.raises(ValidationError, match='extra_forbidden'):
        model.model_validate({**data, 'unsupported_typo': True})


def add_project(workspace):
    path = workspace / 'profile' / 'facts.yaml'
    facts = yaml.safe_load(path.read_text())
    facts['projects'] = [{
        'id': 'synthetic_pipeline', 'name': 'Synthetic Pipeline', 'role': 'Contributor',
        'start_month': '2026-05', 'end_month': '2026-11',
        'variants': {'compact': 'Delivered 50+ unit checks.', 'short': 'Pipeline support.'},
        'forbidden_phrases': ['Owner'],
    }]
    path.write_text(yaml.safe_dump(facts), encoding='utf-8')
    return facts


def test_project_packet_and_selected_variant_planning(sample_workspace):
    add_project(sample_workspace)
    packet = build_portal_packet(sample_workspace, write_output=False)
    spec = adapter(projects={'list_selector': '#projects', 'description': {'selector': '#desc', 'max_chars': 20},
                             'variant_map': {'synthetic_pipeline': 'short'}})
    plan = build_update_plan(sample_workspace, packet, spec, write_output=False)
    assert packet.projects[0].description == 'Delivered 50+ unit checks.'
    assert plan['fields']['projects'][0]['description'] == 'Pipeline support.'
    assert plan['fields']['education'][0]['school'] == packet.education[0].school
    assert not plan['warnings']
    assert run_guardrails(sample_workspace, [spec], strict_adapter_limits=True).passed


def test_education_projects_grounding_and_date_order(sample_workspace):
    facts = add_project(sample_workspace)
    facts['education'][0].update(highlights='Owner delivering 98765 checks.', forbidden_phrases=['Owner'], start_month='2029-09')
    facts['projects'][0]['variants']['compact'] = 'Owner delivering 98765 checks.'
    facts['projects'][0]['end_month'] = '2026-13'
    (sample_workspace / 'profile' / 'facts.yaml').write_text(yaml.safe_dump(facts), encoding='utf-8')
    report = run_guardrails(sample_workspace)
    assert not report.passed
    assert {issue.rule for issue in report.issues} == {'date_consistency', 'forbidden_phrase', 'ungrounded_number'}
    assert any(issue.location.startswith('education') and issue.token == '98765' for issue in report.issues)
    assert any(issue.location.startswith('projects') and issue.token == 'Owner' for issue in report.issues)


def test_all_selected_length_budgets_warn_plan_and_block_strict_lint(sample_workspace):
    add_project(sample_workspace)
    spec = adapter(self_evaluation={'selector': '#eval', 'max_chars': 1}, skills={'selector': '#skills', 'max_chars': 1},
                   employment={'list_selector': '#emp', 'title': {'selector': '#title'}, 'description': {'selector': '#desc', 'max_chars': 1}},
                   projects={'list_selector': '#projects', 'description': {'selector': '#project-desc', 'max_chars': 1}})
    warnings = run_guardrails(sample_workspace, [spec])
    strict = run_guardrails(sample_workspace, [spec], strict_adapter_limits=True)
    assert warnings.passed and warnings.warning_count == 4
    assert not strict.passed and strict.error_count == 4
    packet = build_portal_packet(sample_workspace, write_output=False)
    plan = build_update_plan(sample_workspace, packet, spec, write_output=False)
    assert len(plan['warnings']) == len(plan['errors']) == 4


@pytest.mark.parametrize(('actual', 'passed'), [
    ('2020-01-01', False), ('updated 2026-12-07 20:15', True), ('2026/12/07 20:15', True),
    ('2026-12-07T12:15:00Z', True), ('2026-12-07 20:14', False), ('2026-99-99', False), ('', False),
])
def test_timestamp_readback_requires_fresh_parsed_time(actual, passed):
    assert evaluate_readback('unused', actual, 'timestamp_after', run_started_at='2026-12-07T20:15:59+08:00') is passed


def test_readback_counts_and_paths(sample_workspace):
    add_project(sample_workspace)
    packet = build_portal_packet(sample_workspace, write_output=False)
    plan = build_update_plan(sample_workspace, packet, adapter(), write_output=False)
    for path, expected in [('contact.mobile', packet.contact.mobile), ('education[0].school', packet.education[0].school),
                           ('projects[0].name', 'Synthetic Pipeline'), ('employment[0].title', packet.employment[0].title),
                           ('education.count', '1'), ('attachment.filename', Path(packet.source_pdf).name)]:
        assert resolve_expected_value(path, plan) == expected
    assert evaluate_readback('2', '3', 'count_at_least')
    assert not evaluate_readback('2', '1', 'count_at_least')
    assert not evaluate_readback('', 'anything', 'contains')


def no_browser(*args, **kwargs):
    raise AssertionError('Browser launch forbidden by this gate')


@pytest.mark.parametrize('read_only', [True, False])
def test_sync_preflight_blocks_before_browser(sample_workspace, monkeypatch, read_only):
    monkeypatch.setattr('cv_attest.runner.playwright_runner.browser_page', no_browser)
    spec = adapter(scope='read_only') if read_only else adapter(skills={'selector': '#skills', 'max_chars': 1})
    result = run_portal_sync(sample_workspace, build_portal_packet(sample_workspace), spec, auto_save=True)
    assert result.outcome == ('blocked' if read_only else 'incomplete')
    assert result.errors and not result.save_executed
    if read_only:
        assert result.errors == ['Adapter scope is read_only; sync blocked.']


@pytest.mark.parametrize('kwargs', [
    {'scope': 'resume_maintenance_only', 'application_actions_enabled': True, 'apply': {}},
    {'scope': 'maintenance_and_apply', 'application_actions_enabled': False, 'apply': {}},
    {'scope': 'maintenance_and_apply', 'application_actions_enabled': True},
])
def test_apply_scope_spec_and_enabled_gate_precede_browser(sample_workspace, monkeypatch, kwargs):
    monkeypatch.setattr('cv_attest.runner.apply_runner.browser_page', no_browser)
    report = run_pre_submit_apply(sample_workspace, build_portal_packet(sample_workspace), adapter(**kwargs),
                                  job_url='https://example.invalid/job/1', official_job_id='1', confirm_submit=True)
    assert report.outcome == 'blocked' and report.errors and not report.fields_filled


@pytest.mark.parametrize('prior_status', ['submitted', 'submission_unknown', 'interview', 'offer', 'disabled'])
def test_apply_preferences_and_duplicate_gate_precede_browser(sample_workspace, monkeypatch, prior_status):
    monkeypatch.setattr('cv_attest.runner.apply_runner.browser_page', no_browser)
    if prior_status == 'disabled':
        path = sample_workspace / 'profile' / 'preferences.json'
        prefs = json.loads(path.read_text())
        prefs['application_submission_enabled'] = False
        path.write_text(json.dumps(prefs), encoding='utf-8')
    else:
        (sample_workspace / 'data' / 'applications.json').write_text(json.dumps([
            {'company': 'Synthetic Company', 'official_job_id': '1', 'status': prior_status, 'attempts': [{'status': prior_status}]}
        ]), encoding='utf-8')
    report = run_pre_submit_apply(sample_workspace, build_portal_packet(sample_workspace),
                                  adapter(scope='maintenance_and_apply', application_actions_enabled=True, apply={}),
                                  job_url='https://example.invalid/job/1', official_job_id='1', confirm_submit=True)
    assert report.outcome == 'blocked' and not report.submit_executed
    if prior_status != 'disabled':
        row = json.loads((sample_workspace / 'data' / 'applications.json').read_text())[0]
        assert row['status'] == prior_status and len(row['attempts']) == 2


@pytest.mark.parametrize('status', ['submitted', 'interview', 'offer', 'submission_unknown'])
def test_append_only_ledger_preserves_submission_history(sample_workspace, status):
    path = sample_workspace / 'data' / 'applications.json'
    original = {'company': 'Synthetic Company', 'official_job_id': '1', 'status': status,
                'receipt_reference': 'SYNTHETIC-RECEIPT', 'submitted_on': '2026-12-01',
                'attempts': [{'status': status}], 'custom_metadata': 'retained'}
    path.write_text(json.dumps([original]), encoding='utf-8')
    report = ApplyReport('synthetic', 'Synthetic Company', '1', 'https://example.invalid/job/1', '2026-12-07', '2026-12-07')
    _record_application_ledger(sample_workspace, report)
    _record_application_ledger(sample_workspace, report)
    row = json.loads(path.read_text())[0]
    assert row['status'] == status and row['receipt_reference'] == 'SYNTHETIC-RECEIPT'
    assert row['custom_metadata'] == 'retained' and row['attempts'][0] == original['attempts'][0]
    assert [attempt['status'] for attempt in row['attempts']] == [status, 'draft', 'draft']
    validate_workspace_data(sample_workspace)


def test_apply_answers_flat_and_nested_programs(sample_workspace):
    path = sample_workspace / 'profile' / 'apply_answers.yaml'
    path.write_text(yaml.safe_dump({'earliest_start_date': '2027-01-01'}))
    assert load_apply_answers(sample_workspace, 'summer')['earliest_start_date'] == '2027-01-01'
    path.write_text(yaml.safe_dump({'preferred_city': 'Synthetic City', 'routine': {'earliest_start_date': '2027-01-01'},
                                    'summer': {'earliest_start_date': '2027-06-01'}}))
    assert load_apply_answers(sample_workspace)['earliest_start_date'] == '2027-01-01'
    assert load_apply_answers(sample_workspace, 'summer') == {'preferred_city': 'Synthetic City', 'earliest_start_date': '2027-06-01'}


@pytest.mark.parametrize(('widget', 'value', 'expected'), [
    ('text_input', 'synthetic', 'synthetic'), ('textarea', 'synthetic', 'synthetic'),
    ('react_controlled', 'synthetic', 'synthetic'), ('date_input', '2026-05-01', '2026-05-01'),
    ('month_picker', '2026-05', '2026-05'), ('select_dropdown', 'Master', 'Master'),
    ('file_upload', '/synthetic/resume.pdf', '/synthetic/resume.pdf'),
])
def test_widget_engines(widget, value, expected):
    node = Node(tag='SELECT' if widget == 'select_dropdown' else 'INPUT', readonly=widget == 'date_input')
    page = Page({'#field': node})
    assert fill_locator(page.locator('#field'), value, SelectorSpec(selector='#field', widget=widget))
    assert node.value == expected
    if widget in {'date_input', 'react_controlled'}:
        assert {'input', 'change', 'blur'} <= set(node.events)


@pytest.mark.parametrize(('value', 'checked'), [('true', True), ('1', True), ('yes', True), ('false', False), ('0', False), ('no', False)])
def test_checkbox_widget(value, checked):
    page = Page({'#checkbox': Node(checked=not checked)})
    assert fill_locator(page.locator('#checkbox'), value, SelectorSpec(selector='#checkbox', widget='checkbox'))
    assert page.nodes['#checkbox'].checked is checked


def test_month_range_end_selector_and_append_mode():
    start, end = Node(), Node()
    page = Page({'#range': Node(tag='DIV', children=[start, end]), '#start': start, '#end': end})
    spec = SelectorSpec(selector='#range', widget='month_picker')
    assert fill_locator(page.locator('#range'), '2026-01', spec, end_value='2026-11')
    assert (start.value, end.value) == ('2026-01', '2026-11')
    assert fill_locator(page.locator('#start'), '2026-02', spec, end_value='2026-12', end_locator=page.locator('#end'))
    assert end.value == '2026-12'
    assert fill_locator(page.locator('#start'), '2026-03',
                        SelectorSpec(selector='#start', widget='month_picker', end_selector='#end'),
                        end_value='2026-10')
    assert end.value == '2026-10'
    assert fill_locator(page.locator('#start'), ' suffix', SelectorSpec(selector='#start', clear_before_fill=False))
    assert start.value == '2026-03 suffix'


def test_dropdown_exact_match_and_disabled_field():
    selected = []
    exact = Node(text='Master', tag='DIV', action=lambda: selected.append('Master'))
    partial = Node(text='Master of Science', tag='DIV', action=lambda: selected.append('other'))
    page = Page({'#trigger': Node(tag='DIV')})
    options_selector = '[role="option"]:visible, .el-select-dropdown__item:visible, .next-menu-item:visible, .ud__select-option:visible, li:visible, div:visible'
    page.nodes[options_selector] = [exact, partial]
    assert fill_locator(page.locator('#trigger'), 'Master', SelectorSpec(selector='#trigger', widget='select_dropdown'))
    assert selected == ['Master']
    page.nodes['#trigger'].disabled = True
    assert not fill_locator(page.locator('#trigger'), 'anything', SelectorSpec(selector='#trigger'))


def sync_with_page(workspace, monkeypatch, page, spec, **kwargs):
    monkeypatch.setattr('cv_attest.runner.playwright_runner.browser_page', lambda *a, **k: nullcontext(page))
    return run_portal_sync(workspace, build_portal_packet(workspace), spec, headless=True, **kwargs)


def test_sync_covers_sections_dates_upload_first_and_persisted_edit_readback(sample_workspace, monkeypatch):
    add_project(sample_workspace)
    nodes = {selector: Node() for selector in ('#name', '#school', '#degree', '#emp-title', '#emp-desc', '#emp-start', '#emp-end', '#project-name', '#project-desc', '#project-start', '#project-end', '#summary', '#file')}
    nodes['#emp'] = Node(tag='DIV')
    nodes['#education'] = Node(tag='DIV')
    nodes['#projects'] = Node(tag='DIV')
    nodes['#degree'].tag = 'SELECT'
    page = Page(nodes)
    page.nodes['#file'].action = lambda: setattr(page.nodes['#name'], 'value', 'PARSED-OVERWRITE')
    page.nodes['#dismiss'] = Node(tag='BUTTON')
    page.nodes['#save-section'] = Node(tag='BUTTON', action=page.save)
    spec = adapter(
        upload_before_fill=True, attachment={'selector': '#file', 'widget': 'file_upload', 'required': True},
        parse_dismiss_selector='#dismiss', basic_info={'name': {'selector': '#name', 'required': True}},
        education={'list_selector': '#education', 'school': {'selector': '#school'}, 'degree': {'selector': '#degree', 'widget': 'select_dropdown'}},
        employment={'list_selector': '#emp', 'title': {'selector': '#emp-title'}, 'description': {'selector': '#emp-desc'},
                    'start_month': {'selector': '#emp-start', 'widget': 'month_picker'}, 'end_month': {'selector': '#emp-end', 'widget': 'month_picker'}},
        projects={'list_selector': '#projects', 'name': {'selector': '#project-name'}, 'description': {'selector': '#project-desc'},
                  'start_month': {'selector': '#project-start', 'widget': 'month_picker'}, 'end_month': {'selector': '#project-end', 'widget': 'month_picker'}},
        self_evaluation={'selector': '#summary'}, section_save_buttons={'profile': {'selector': '#save-section'}},
        readback_checks=[{'name': 'name', 'selector': '#name', 'expected_from': 'contact.name', 'route': 'edit', 'value_source': 'input_value', 'match_mode': 'exact'},
                         {'name': 'project', 'selector': '#project-desc', 'expected_from': 'projects[0].description', 'route': 'edit', 'value_source': 'input_value', 'match_mode': 'exact'}],
    )
    result = sync_with_page(sample_workspace, monkeypatch, page, spec, auto_save=True)
    assert result.errors == [] and result.outcome == 'verified'
    assert page.saved['#name'] != 'PARSED-OVERWRITE'
    assert page.saved['#emp-end'] == page.saved['#project-end'] == '2026-11'
    assert {'education[0].school', 'employment[0].end_month', 'projects[0].end_month'} <= set(result.fields_attempted)
    assert result.save_executed and result.readback_passed
    assert page.clicks.index(nodes['#file']) < page.clicks.index(nodes['#save-section'])
    assert result.to_dict()['outcome'] == 'verified'


@pytest.mark.parametrize(('kind', 'expected_error'), [
    ('missing_required', 'Required field failed or skipped'), ('disabled_required', 'Required field failed or skipped'),
    ('missing_save', 'No save_button or section_save_buttons configured'),
    ('missing_readback', 'No readback_checks configured'), ('stale_timestamp', 'Readback failed: timestamp'),
    ('hazard_alias', 'Blocked never_click hazard'),
])
def test_sync_save_and_readback_failure_gates(sample_workspace, monkeypatch, kind, expected_error):
    page = Page({'#summary': Node(), '#save': Node(tag='BUTTON'), '#timestamp': Node(text='2020-01-01')})
    page.nodes['#save'].action = page.save
    kwargs = {'self_evaluation': {'selector': '#summary', 'required': True}, 'save_button': {'selector': '#save'},
              'readback_checks': [{'name': 'summary', 'selector': '#summary', 'expected_from': 'self_evaluation.text', 'route': 'edit', 'value_source': 'input_value', 'match_mode': 'exact'}]}
    if kind == 'missing_required':
        page.nodes.pop('#summary')
    elif kind == 'disabled_required':
        page.nodes['#summary'].disabled = True
    elif kind == 'missing_save':
        kwargs.pop('save_button')
    elif kind == 'missing_readback':
        kwargs['readback_checks'] = []
    elif kind == 'stale_timestamp':
        kwargs['readback_checks'] = [{'name': 'timestamp', 'selector': '#timestamp', 'expected_from': 'run_started_at', 'match_mode': 'timestamp_after'}]
    else:
        page.nodes['#parse-alias'] = page.nodes['#save']
        kwargs['hazards'] = [{'selector': '#parse-alias', 'reason': 'Destructive'}]
    result = sync_with_page(sample_workspace, monkeypatch, page, adapter(**kwargs), auto_save=True)
    assert result.outcome == 'incomplete'
    assert any(expected_error in error for error in result.errors)
    assert result.save_executed is (kind in {'missing_readback', 'stale_timestamp'})
    if kind == 'hazard_alias':
        assert page.nodes['#save'] not in page.clicks


def test_sync_explicit_decline_remains_incomplete(sample_workspace, monkeypatch):
    result = sync_with_page(sample_workspace, monkeypatch, Page(), adapter(), save_prompt_fn=lambda _: False)
    assert result.save_declined and result.outcome == 'incomplete' and result.errors == []


@pytest.mark.parametrize(('outcome', 'declined', 'errors', 'auto_save', 'code'), [
    ('verified', False, [], True, 0), ('incomplete', False, [], True, 1),
    ('incomplete', True, [], False, 0), ('incomplete', False, [], False, 1),
    ('blocked', False, ['blocked'], False, 1), ('incomplete', True, ['failed'], False, 1),
])
def test_sync_cli_requires_verified_save_or_explicit_decline(sample_workspace, monkeypatch, capsys, outcome, declined, errors, auto_save, code):
    monkeypatch.setattr('cv_attest.cli.load_adapter', lambda *a: adapter())
    report = SyncReport('synthetic', '', '', '', outcome=outcome, save_declined=declined, errors=errors)
    monkeypatch.setattr('cv_attest.cli.run_portal_sync', lambda *a, **k: report)
    argv = ['--workspace', str(sample_workspace), 'sync', 'synthetic', '--headless']
    if auto_save:
        argv.append('--auto-save')
    assert main(argv) == code
    assert json.loads(capsys.readouterr().out)['outcome'] == outcome


@pytest.mark.parametrize(('receipt_mode', 'expected'), [('fresh', 'submitted'), ('hidden', 'submission_unknown'), ('unchanged', 'submission_unknown'), ('missing', 'submission_unknown'), ('empty', 'submission_unknown')])
def test_apply_receipt_requires_fresh_visible_nonempty_evidence(sample_workspace, monkeypatch, receipt_mode, expected):
    receipt = Node(tag='DIV', text='PREVIOUS-RECEIPT', visible=receipt_mode != 'hidden')
    page = Page({'#name': Node(), '#submit': Node(tag='BUTTON'), '#receipt': receipt})
    def submit():
        if receipt_mode == 'fresh' or receipt_mode == 'hidden':
            receipt.text = 'NEW-SYNTHETIC-RECEIPT'
        elif receipt_mode == 'empty':
            receipt.text = ''
    page.nodes['#submit'].action = submit
    if receipt_mode == 'missing':
        page.nodes.pop('#receipt')
    monkeypatch.setattr('cv_attest.runner.apply_runner.browser_page', lambda *a, **k: nullcontext(page))
    spec = adapter(scope='maintenance_and_apply', application_actions_enabled=True,
                   apply={'answers': {'name': {'selector': '#name', 'required': True}}, 'submit_button': {'selector': '#submit'}, 'receipt_selector': '#receipt'})
    result = run_pre_submit_apply(sample_workspace, build_portal_packet(sample_workspace), spec,
                                  job_url='https://example.invalid/job/1', official_job_id='1', headless=True, confirm_submit=True)
    assert result.submit_executed and result.outcome == result.status_recorded == expected
    row = json.loads((sample_workspace / 'data' / 'applications.json').read_text())[0]
    assert row['status'] == expected and row['attempts'][0]['outcome'] == expected
    assert bool(result.receipt_reference) is (expected == 'submitted')


@pytest.mark.parametrize('kind', ['preference', 'duplicate', 'required', 'missing_submit'])
def test_apply_prompt_and_required_gates_prevent_click(sample_workspace, monkeypatch, kind):
    page = Page({'#submit': Node(tag='BUTTON')})
    monkeypatch.setattr('cv_attest.runner.apply_runner.browser_page', lambda *a, **k: nullcontext(page))
    apply_spec = {'submit_button': {'selector': '#submit'}}
    if kind == 'required':
        apply_spec['answers'] = {'email': {'selector': '#missing', 'required': True}}
    if kind == 'missing_submit':
        apply_spec = {}
    if kind == 'preference':
        path = sample_workspace / 'profile' / 'preferences.json'
        prefs = json.loads(path.read_text())
        prefs['application_submission_enabled'] = False
        path.write_text(json.dumps(prefs))
    elif kind == 'duplicate':
        (sample_workspace / 'data' / 'applications.json').write_text(json.dumps([{
            'company': 'Synthetic Company', 'official_job_id': '1', 'status': 'submission_unknown'
        }]))
    result = run_pre_submit_apply(sample_workspace, build_portal_packet(sample_workspace),
                                  adapter(scope='maintenance_and_apply', application_actions_enabled=True, apply=apply_spec),
                                  job_url='https://example.invalid/job/1', official_job_id='1', headless=True, submit_prompt_fn=lambda _: True)
    assert result.outcome == 'blocked' and result.errors and not result.submit_executed
    assert not page.clicks


def form_schema():
    labels = [('name', '姓名', 'input', 'text'), ('email', '邮箱', 'input', 'email'), ('self_evaluation', '自我评价', 'textarea', ''),
              ('skills', '技能', 'textarea', ''), ('file', '简历', 'input', 'file'), ('start_date', '到岗日期', 'input', 'date'),
              ('city', '城市', 'select', ''), ('unknown', 'Synthetic unmapped', 'input', '')]
    return {'url': 'https://example.invalid/form', 'title': 'Synthetic Form', 'sections': [],
            'fields': [{'label': label, 'id': name, 'tag': tag, 'type': kind, 'candidate_selector': '#' + name, 'match_count': 1, 'maxlength': None}
                       for name, label, tag, kind in labels],
            'buttons': [{'text': '保存', 'candidate_selector': '#save'}, {'text': '解析并覆盖', 'candidate_selector': '#parse', 'is_hazard_candidate': True},
                        {'text': 'Submit Application', 'candidate_selector': '#submit'}]}


def test_generator_deterministic_mapping_and_validator_strictness():
    schema = form_schema()
    generated = generate_adapter_from_schema('synthetic', schema)
    assert generated == generate_adapter_from_schema('synthetic', schema)
    assert generated.adapter_status == 'unverified' and generated.self_evaluation and generated.skills
    assert generated.attachment.widget == 'file_upload' and generated.save_button.selector == '#save'
    assert generated.hazards[0].selector == '#parse' and any('Synthetic unmapped' in note for note in generated.observed_notes)
    assert validate_adapter_against_schema(generated, schema, strict=True).passed
    generated.self_evaluation.selector = '#missing'
    schema['buttons'][1]['match_count'] = 2
    warning = validate_adapter_against_schema(generated, schema)
    strict = validate_adapter_against_schema(generated, schema, strict=True)
    assert warning.passed and warning.warning_count == 2
    assert not strict.passed and strict.error_count == 2
    assert not validate_adapter_against_schema({**generated.model_dump(), 'typo': True}).passed
    assert not validate_adapter_against_schema(adapter(adapter_status='readback_verified')).passed
    apply = generate_adapter_from_schema('synthetic', schema, mode='apply')
    assert apply.scope == 'maintenance_and_apply' and not apply.application_actions_enabled
    assert apply.apply.answers['earliest_start_date'].date_format == 'YYYY-MM-DD'
    assert apply.apply.answers['preferred_city'].widget == 'select_dropdown'
    assert apply.apply.submit_button.selector == '#submit'


def test_probe_private_output_and_cli_adapter_workflow(sample_workspace, monkeypatch, capsys):
    from cv_attest.inspection.dom import inspect_portal
    page = Page()
    page.evaluated_schema = form_schema()
    monkeypatch.setattr('cv_attest.inspection.dom.browser_page', lambda *a, **k: nullcontext(page))
    probe = inspect_portal(sample_workspace, 'synthetic', url='https://example.invalid/form', headless=True)
    target = sample_workspace / 'private' / 'forms' / 'synthetic.json'
    assert target.stat().st_mode & 0o777 == 0o600
    assert len(probe['structural_fingerprint']) == 64 and probe['mode'] == 'sync'
    assert main(['--workspace', str(sample_workspace), 'adapter', 'generate', 'synthetic', '--schema', str(target)]) == 0
    capsys.readouterr()
    assert main(['--workspace', str(sample_workspace), 'adapter', 'validate', 'synthetic', '--schema', str(target), '--strict']) == 0
    assert json.loads(capsys.readouterr().out)['passed']
    assert main(['--workspace', str(sample_workspace), 'validate']) == 0
    assert json.loads(capsys.readouterr().out)['network_requests'] == 0


def test_builtin_upgrade_settings_and_adapter_validation():
    for portal in ('alibaba_campus', 'baidu_campus', 'bytedance_campus', 'minimax_campus', 'tencent_campus', 'mokahr_template'):
        assert validate_adapter_against_schema(load_adapter(portal), strict=True).passed
    alibaba = load_adapter('alibaba_campus')
    assert alibaba.upload_before_fill and alibaba.section_save_buttons
    assert r'#tfitem_3\.name' in alibaba.employment.list_selector
    assert '\\\\' not in alibaba.employment.title.selector
    tencent = load_adapter('tencent_campus')
    assert tencent.employment.start_month.widget == tencent.employment.end_month.widget == 'date_input'
    for portal in ('bytedance_campus', 'minimax_campus'):
        spec = load_adapter(portal)
        assert all(check.match_mode == 'timestamp_after' for check in spec.readback_checks if check.name in {'last_updated', 'attachment_timestamp'})


def test_widget_native_select_value_fallback_and_react_month_setter(monkeypatch):
    from playwright.sync_api import Error
    page = Page({'#select': Node(tag='SELECT'), '#month': Node()})
    select = page.locator('#select')
    original = select.select_option
    def select_option(**kwargs):
        if 'label' in kwargs:
            raise Error('No matching label')
        original(**kwargs)
    monkeypatch.setattr(select, 'select_option', select_option)
    assert fill_locator(select, 'synthetic-value', SelectorSpec(selector='#select', widget='select_dropdown'))
    assert page.nodes['#select'].value == 'synthetic-value'
    # The calendar wrapper may expose a controlled or readonly input.
    from fake_portal import Locator
    def refuse_fill(self, *args, **kwargs):
        raise Error('Readonly controlled input')
    monkeypatch.setattr(Locator, 'fill', refuse_fill)
    assert fill_locator(page.locator('#month'), '2026-05', SelectorSpec(selector='#month', widget='month_picker'))
    assert {'input', 'change', 'blur', 'Enter', 'Escape'} <= set(page.nodes['#month'].events)


def test_widget_custom_substring_and_invalid_checkbox():
    page = Page({'#trigger': Node(tag='DIV')})
    options_selector = '[role="option"]:visible, .el-select-dropdown__item:visible, .next-menu-item:visible, .ud__select-option:visible, li:visible, div:visible'
    option = Node(text='Synthetic City Office', tag='LI')
    page.nodes[options_selector] = [option]
    assert fill_locator(page.locator('#trigger'), 'Synthetic City', SelectorSpec(selector='#trigger', widget='select_dropdown'))
    assert option in page.clicks
    assert not fill_locator(page.locator('#trigger'), 'maybe', SelectorSpec(selector='#trigger', widget='checkbox'))


def test_non_readonly_date_events_and_immutable_readonly(monkeypatch):
    from playwright.sync_api import Error
    page = Page({'#date': Node()})
    spec = SelectorSpec(selector='#date', widget='date_input')
    assert fill_locator(page.locator('#date'), '2026-12-07', spec)
    assert {'input', 'change', 'blur'} <= set(page.nodes['#date'].events)
    page.nodes['#date'].readonly = True
    loc = page.locator('#date')
    def immutable(*args, **kwargs):
        raise Error('Immutable date control')
    monkeypatch.setattr(loc, 'evaluate', immutable)
    assert not fill_locator(loc, '2026-12-08', spec)


def test_sync_detects_readback_drift_after_reload(sample_workspace, monkeypatch):
    page = Page({'#summary': Node(), '#save': Node(tag='BUTTON')})
    def save_stale_value():
        page.saved['#summary'] = 'STALE-PERSISTED-TEXT'
    page.nodes['#save'].action = save_stale_value
    spec = adapter(self_evaluation={'selector': '#summary'}, save_button={'selector': '#save'}, readback_checks=[{
        'name': 'summary', 'selector': '#summary', 'expected_from': 'self_evaluation.text',
        'route': 'edit', 'value_source': 'input_value', 'match_mode': 'exact',
    }])
    report = sync_with_page(sample_workspace, monkeypatch, page, spec, auto_save=True)
    assert report.save_executed and report.outcome == 'incomplete'
    assert not report.readback_passed and report.readback_outcomes[0].actual == 'STALE-PERSISTED-TEXT'


def test_apply_explicit_repeat_override_and_draft_preserve_submitted(sample_workspace, monkeypatch):
    path = sample_workspace / 'data' / 'applications.json'
    path.write_text(json.dumps([{'company': 'Synthetic Company', 'official_job_id': '1', 'status': 'submitted',
                                 'receipt_reference': 'FIRST-RECEIPT', 'submitted_on': '2026-12-01', 'attempts': [{'status': 'submitted'}]}]))
    page = Page({'#submit': Node(tag='BUTTON'), '#receipt': Node(tag='DIV', text='')})
    page.nodes['#submit'].action = lambda: setattr(page.nodes['#receipt'], 'text', 'NEW-RECEIPT')
    monkeypatch.setattr('cv_attest.runner.apply_runner.browser_page', lambda *a, **k: nullcontext(page))
    spec = adapter(scope='maintenance_and_apply', application_actions_enabled=True, apply={
        'submit_button': {'selector': '#submit'}, 'receipt_selector': '#receipt',
    })
    packet = build_portal_packet(sample_workspace)
    submitted = run_pre_submit_apply(sample_workspace, packet, spec, job_url='https://example.invalid/job/1',
                                      official_job_id='1', headless=True, confirm_submit=True, allow_repeat_submission=True)
    assert submitted.outcome == 'submitted'
    draft = run_pre_submit_apply(sample_workspace, packet, spec, job_url='https://example.invalid/job/1', official_job_id='1', headless=True)
    assert draft.outcome == 'draft'
    row = json.loads(path.read_text())[0]
    assert row['status'] == 'submitted' and row['receipt_reference'] == 'FIRST-RECEIPT'
    assert row['attempts'][-2]['receipt_reference'] == 'NEW-RECEIPT' and len(row['attempts']) == 3


def test_sync_cli_blocks_target_length_budget_before_browser(sample_workspace, monkeypatch, capsys):
    monkeypatch.setattr('cv_attest.cli.load_adapter', lambda *a: adapter(skills={'selector': '#skills', 'max_chars': 1}))
    monkeypatch.setattr('cv_attest.cli.run_portal_sync', no_browser)
    assert main(['--workspace', str(sample_workspace), 'sync', 'synthetic', '--headless', '--auto-save']) == 1
    report = json.loads(capsys.readouterr().out)
    assert report['error_count'] == 1 and report['issues'][0]['rule'] == 'length_exceeds_adapter_limit'
