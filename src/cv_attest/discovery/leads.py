"""Read-only preview of job_radar search exports. Never promote a source record to an application."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .validator import _validate_url


def preview_leads(workspace: Path, source: Path) -> dict[str, Any]:
    snapshot = json.loads(source.read_text(encoding='utf-8'))
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get('results'), list):
        raise ValueError('Expected a job_radar search JSON object with a results list.')
    ledger = workspace / 'data' / 'opportunities.json'
    existing = json.loads(ledger.read_text(encoding='utf-8'))['opportunities']
    known_urls = {row['url'] for row in existing}
    seen = set()
    leads = []
    repeats = 0
    for index, row in enumerate(snapshot['results']):
        label = f'results[{index}]'
        if not isinstance(row, dict) or not all(isinstance(row.get(k), str) and row[k].strip()
                                               for k in ('company', 'title', 'url')):
            raise ValueError(f'{label} requires company, title and url.')
        _validate_url(row['url'], label)
        # A shared careers URL can point to many jobs. Only collapse identical
        # source records and mark URL overlaps for human comparison.
        key = json.dumps(row, sort_keys=True)
        if key in seen:
            repeats += 1
            continue
        seen.add(key)
        lead = {k: row.get(k) for k in (
            'company', 'title', 'url', 'url_scope', 'source_id', 'cities', 'grad_year', 'recruit_type',
            'last_seen', 'apply_end', 'availability', 'source_stale', 'job_stale', 'not_seen_in_latest_success',
        )}
        lead.update(source_record_id=row.get('id'), source_tier='third_party_lead', status='unverified',
                    known_url=row['url'] in known_urls)
        leads.append(lead)
    return {'data_as_of': snapshot.get('data_as_of'), 'stale': snapshot.get('stale'),
            'snapshot_stale': snapshot.get('snapshot_stale'), 'duplicate_records': repeats,
            'leads': leads, 'network_requests': 0, 'writes': 0}
