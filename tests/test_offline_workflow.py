"""Read-only user workflows with synthetic workspace data."""

import json
import re
from pathlib import Path

import pytest

from cv_attest.adapters import list_adapters
from cv_attest.cli import main


def contents(root):
    return {path: path.read_bytes() for path in root.rglob('*') if path.is_file()}


def test_doctor_separates_source_drift_from_records(sample_workspace, capsys):
    argv = ['--workspace', str(sample_workspace), 'doctor']
    before = contents(sample_workspace)
    assert main(argv) == 0
    result = json.loads(capsys.readouterr().out)
    assert result['checks']['records']['opportunities'] == 1 and result['checks']['adapters']['ok']
    assert result['network_requests'] == result['writes'] == 0 and contents(sample_workspace) == before
    for file in ('synthetic_cv.pdf', 'resume.tex'):
        (sample_workspace / 'profile' / file).write_bytes(b'changed')
    assert main(argv) == 1
    output = capsys.readouterr().out
    assert str(sample_workspace) not in output and 'candidate@example.invalid' not in output
    assert json.loads(output)['checks']['resume']['issues'] == ['pdf_sha256_mismatch', 'tex_sha256_mismatch']


def test_doctor_handles_empty_workspace_and_bad_yaml(tmp_path, sample_workspace, capsys):
    assert main(['--workspace', str(tmp_path / 'absent'), 'doctor']) == 1
    assert not (tmp_path / 'absent').exists()
    capsys.readouterr()
    (sample_workspace / 'portal_adapters/bad.yaml').write_text('company: [\n  PRIVATE_SENTINEL')
    assert main(['--workspace', str(sample_workspace), 'doctor']) == 1
    output = capsys.readouterr().out
    assert 'PRIVATE_SENTINEL' not in output and not json.loads(output)['checks']['adapters']['ok']


def test_leads_keep_staleness_and_shared_listings_without_writing(sample_workspace, capsys):
    existing = json.loads((sample_workspace / 'data/opportunities.json').read_text())['opportunities'][0]
    row = {'company': 'Demo', 'title': 'ML Internship', 'id': 'radar-entry', 'job_stale': True,
           'url': existing['url'], 'source_tier': 'official_browser', 'status': 'open_observed',
           'url_scope': 'project_listing', 'official_job_id': 'untrusted'}
    source = sample_workspace / 'private/export.json'
    source.write_text(json.dumps({'data_as_of': '2026-10-12T10:00:00Z', 'stale': True, 'snapshot_stale': False,
                                  'results': [row, row, {**row, 'id': 'different'}]}))
    before = contents(sample_workspace)
    assert main(['--workspace', str(sample_workspace), 'leads', str(source)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result['stale'] and not result['snapshot_stale'] and result['duplicate_records'] == 1
    assert [item['source_record_id'] for item in result['leads']] == ['radar-entry', 'different']
    for lead in result['leads']:
        assert lead['known_url'] and lead['url'] == existing['url'] and lead['job_stale']
        assert lead['source_tier'] == 'third_party_lead' and lead['status'] == 'unverified'
        assert 'official_job_id' not in lead and lead['grad_year'] is None
    assert contents(sample_workspace) == before


@pytest.mark.parametrize('data', [{}, {'results': [None]}, {'results': [{'title': 'X', 'company': 'Demo', 'url': 'file:///local'}]}])
def test_leads_reject_malformed_or_non_https_input(sample_workspace, capsys, data):
    source = sample_workspace / 'export.json'
    source.write_text(json.dumps(data))
    assert main(['--workspace', str(sample_workspace), 'leads', str(source)]) == 1
    assert 'error' in json.loads(capsys.readouterr().out)


def test_documented_adapter_status_and_local_links():
    root = Path(__file__).resolve().parents[1]
    for name, translation in [('README.md', 'README_ZH.md'), ('README_ZH.md', 'README.md')]:
        text = (root / name).read_text(encoding='utf-8')
        assert f']({translation})' in text
        for adapter in list_adapters():
            assert any(f'`{adapter.portal_id}`' in line and f'`{adapter.adapter_status}`' in line
                       for line in text.splitlines()), (name, adapter.portal_id)
    for document in [*root.glob('*.md'), *root.glob('docs/*.md')]:
        for target in re.findall(r'\]\(([^)]+)\)', document.read_text(encoding='utf-8')):
            if '://' not in target and not target.startswith('#'):
                assert (document.parent / target.split('#')[0]).exists(), (document.name, target)


def test_source_drift_stops_cli_with_private_diagnostic(sample_workspace, capsys):
    (sample_workspace / 'profile/synthetic_cv.pdf').write_bytes(b'replaced')
    before = contents(sample_workspace)
    assert main(['--workspace', str(sample_workspace), 'sync', 'bytedance_campus', '--headless']) == 1
    result = capsys.readouterr()
    assert 'doctor' in json.loads(result.out)['action'] and not result.err
    assert json.loads(result.out)['issues'] == ['pdf_sha256_mismatch']
    assert str(sample_workspace) not in result.out and before == contents(sample_workspace)


@pytest.mark.parametrize('probe', ['{', '[]', '{"fields":[null]}'])
def test_malformed_probe_does_not_create_a_draft(sample_workspace, capsys, probe):
    path = sample_workspace / 'probe.json'
    path.write_text(probe, encoding='utf-8')
    before = contents(sample_workspace)
    assert main(['--workspace', str(sample_workspace), 'adapter', 'generate', 'test', '--schema', str(path)]) == 1
    assert 'inspect' in json.loads(capsys.readouterr().out)['error']
    assert before == contents(sample_workspace)
