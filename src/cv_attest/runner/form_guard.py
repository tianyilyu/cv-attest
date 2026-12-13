"""Compare the edit form with a reviewed adapter or a verified, private sync baseline."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from cv_attest.form_probe import DOM_SCRIPT, FINGERPRINT_VERSION, structural_fingerprint
from cv_attest.models import PortalAdapter


class FormDriftError(ValueError):
    """Stop before mutating an unexpected form."""


@dataclass(kw_only=True)
class FormReport:
    observed_form_fingerprint: str | None = None
    expected_form_fingerprint: str | None = None
    form_fingerprint_source: str | None = None
    form_fingerprint_matches: bool | None = None
    warnings: list[str] = field(default_factory=list)


def _baseline_path(workspace: Path, portal_id: str) -> Path:
    key = hashlib.sha256(portal_id.encode()).hexdigest()[:24]
    return workspace / 'private' / 'form_fingerprints' / f'{key}.json'


def load_form_baseline(workspace: Path, portal_id: str) -> str | None:
    path = _baseline_path(workspace, portal_id)
    if not path.exists():
        return None
    try:
        record = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise FormDriftError('Unreadable private form baseline. Re-inspect and review the form.') from exc
    if (not isinstance(record, dict) or record.get('portal_id') != portal_id
            or record.get('version') != FINGERPRINT_VERSION
            or not isinstance(record.get('fingerprint'), str)
            or not re.fullmatch(r'[0-9a-f]{64}', record['fingerprint'])):
        raise FormDriftError('Invalid private form baseline. Re-inspect and pin the reviewed fingerprint.')
    return record['fingerprint']


def remember_verified_form(workspace: Path, portal_id: str, report: FormReport) -> None:
    """Only learn a first baseline. A later warn-only run must never replace it."""
    if report.expected_form_fingerprint is not None or not report.observed_form_fingerprint:
        return
    target = _baseline_path(workspace, portal_id)
    record = {'portal_id': portal_id, 'version': FINGERPRINT_VERSION,
              'fingerprint': report.observed_form_fingerprint}
    try:
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.NamedTemporaryFile(dir=target.parent, mode='w', encoding='utf-8') as temp:
            json.dump(record, temp)
            temp.flush()
            # Atomic create without clobbering a baseline from another run.
            os.link(temp.name, target)
    except FileExistsError:
        report.warnings.append('A concurrent sync recorded a baseline. Review it before the next run.')
    except OSError:
        report.warnings.append('Saved and verified, but could not store the private form baseline.')


def check_form_fingerprint(page: Any, workspace: Path, adapter: PortalAdapter, *,
                           mode: Literal['sync', 'apply'], report: FormReport) -> None:
    expected = adapter.form_fingerprint
    if expected:
        report.form_fingerprint_source = 'adapter'
    elif adapter.fingerprint_policy == 'block':
        raise FormDriftError('Blocking policy requires a reviewed form_fingerprint in the adapter.')
    elif mode == 'sync':
        expected = load_form_baseline(workspace, adapter.portal_id)
        if expected:
            report.form_fingerprint_source = 'workspace'
    report.expected_form_fingerprint = expected
    blocking = adapter.fingerprint_policy == 'block' or (mode == 'sync' and adapter.fingerprint_policy == 'auto')
    if mode == 'sync':
        expects_fields = any((adapter.attachment, adapter.basic_info, adapter.education, adapter.employment,
                              adapter.projects, adapter.self_evaluation, adapter.skills))
    else:
        expects_fields = bool(adapter.apply and (adapter.apply.answers or adapter.apply.attachment))
    # A SPA may still be rendering at DOMContentLoaded. Retry only an incomplete
    # or mismatched snapshot, never a browser mutation or a submit action.
    for delay in (0, 150, 350, 700):
        if delay:
            page.wait_for_timeout(delay)
        schema = page.evaluate(DOM_SCRIPT)
        observed = structural_fingerprint(schema) if schema.get('fields') else None
        if (observed or not expects_fields) and (not expected or observed == expected):
            break
    report.observed_form_fingerprint = observed
    if not observed and expects_fields:
        if expected:
            report.form_fingerprint_matches = False
        raise FormDriftError('No form fields detected. Check the page and wait for the form to load before retrying.')
    if not expected:
        report.warnings.append('No accepted form fingerprint. Review the form before proceeding.')
        return
    report.form_fingerprint_matches = report.observed_form_fingerprint == expected
    if not report.form_fingerprint_matches:
        message = 'Form structure changed. Run inspect and review the adapter before accepting a new fingerprint.'
        if blocking:
            raise FormDriftError(message)
        report.warnings.append(message)
