"""Offline health checks that do not emit workspace paths, raw exceptions or private facts."""

from __future__ import annotations

from importlib.util import find_spec
from pathlib import Path
from typing import Any

import yaml

from cv_attest.adapters import list_adapters
from cv_attest.adapters.validator import validate_adapter_against_schema
from cv_attest.discovery import validate_workspace_data
from cv_attest.facts import build_portal_packet, load_resume_source, sha256_file
from cv_attest.guardrails import run_guardrails
from cv_attest.runner.form_guard import load_form_baseline


def source_issues(workspace: Path) -> list[str]:
    source = load_resume_source(workspace)
    issues = []
    for kind, filename, digest in [('pdf', source.pdf_path, source.sha256), ('tex', source.tex_path, source.tex_sha256)]:
        if kind == 'tex' and not filename:
            continue
        path = workspace / filename
        if not path.is_file():
            issues.append(f'{kind}_missing')
        elif digest and sha256_file(path) != digest:
            issues.append(f'{kind}_sha256_mismatch')
    return issues


def check_workspace(workspace: Path) -> dict[str, Any]:
    checks: dict[str, Any] = {}
    adapters = []
    try:
        adapters = list_adapters(workspace)
        invalid = sum(not validate_adapter_against_schema(item).passed for item in adapters)
        pinned = sum(bool(item.form_fingerprint or load_form_baseline(workspace, item.portal_id))
                     for item in adapters if item.scope != 'read_only')
        checks['adapters'] = dict(ok=not invalid, total=len(adapters), invalid=invalid, sync_baselines=pinned)
    except (OSError, ValueError, TypeError, KeyError, yaml.YAMLError) as exc:
        checks['adapters'] = dict(ok=False, error=type(exc).__name__, action='Review adapters and private form baselines.')
    try:
        issues = source_issues(workspace)
        if issues:
            checks['resume'] = dict(ok=False, issues=issues, action='Compare source files with reviewed facts before updating digests.')
        else:
            report = run_guardrails(workspace, adapters=adapters)
            build_portal_packet(workspace, write_output=False)
            checks['resume'] = dict(ok=report.passed, errors=report.error_count, warnings=report.warning_count)
    except Exception as exc:
        # Parsers may include snippets of resume data in exception messages.
        checks['resume'] = dict(ok=False, error=type(exc).__name__, action='Check resume_source.json and facts, then run lint.')
    try:
        validated = validate_workspace_data(workspace)
        checks['records'] = dict(ok=True, opportunities=validated['validated_opportunities'],
                                 pending_receipts=sum(row['status'] == 'submission_unknown' for row in validated['applications']),
                                 submission_enabled=validated['preferences'].get('application_submission_enabled') is True)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        checks['records'] = dict(ok=False, error=type(exc).__name__, action='Review preferences and run validate.')
    return {'passed': all(item['ok'] for item in checks.values()), 'checks': checks,
            'playwright_installed': find_spec('playwright') is not None, 'network_requests': 0, 'writes': 0}
