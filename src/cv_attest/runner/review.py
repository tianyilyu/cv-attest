"""Bind a submission decision to the current page and source file for this run only."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from cv_attest.facts import sha256_file
from cv_attest.models import PortalAdapter, PortalPacket

# The browser keeps the actual answers in the page. Only a digest crosses the
# boundary. Skip password fields and hidden metadata. Include hidden file inputs.
REVIEW_SCRIPT = r"""async () => {
    const controls = [...document.querySelectorAll(
        'input, textarea, select, [contenteditable=true], [role=combobox], button, [role=button]'
    )].filter(el => !['hidden', 'password'].includes(el.type) &&
        (el.type === 'file' || (el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden')));
    const state = controls.map(el => [
        el.tagName, el.type, el.name, el.id, el.getAttribute('aria-label'),
        el.disabled, el.readOnly, el.required, el.checked, el.value,
        el.isContentEditable || el.matches('button, [role=button], [role=combobox]') ? el.innerText : null,
        el.labels ? [...el.labels].map(label => label.innerText) : [],
        el.selectedOptions ? [...el.selectedOptions].map(option => option.value) : [],
        el.files ? [...el.files].map(f => [f.name, f.size, f.lastModified]) : []
    ]);
    const data = new TextEncoder().encode(JSON.stringify([location.href, performance.timeOrigin, state]));
    const hash = await crypto.subtle.digest('SHA-256', data);
    return Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, '0')).join('');
}"""


class ResumeChangedError(ValueError):
    """The PDF reviewed when creating the packet is no longer available."""


def verify_packet_pdf(packet: PortalPacket) -> None:
    try:
        current = sha256_file(Path(packet.source_pdf))
    except OSError as exc:
        raise ResumeChangedError('Cannot read the resume. Run doctor and prepare a new draft.') from exc
    if current != packet.source_sha256:
        raise ResumeChangedError('Resume file changed. Review the source and prepare a new draft.')


def review_digest(page: Any, packet: PortalPacket, adapter: PortalAdapter,
                  job_id: str, program: str) -> str:
    verify_packet_pdf(packet)
    state = [job_id, program, page.url, packet.source_sha256, adapter.model_dump(), page.evaluate(REVIEW_SCRIPT)]
    return hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()
