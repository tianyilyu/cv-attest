"""Value-free browser form probe and stable structural fingerprinting."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

FINGERPRINT_VERSION = 2

DOM_SCRIPT = r"""() => {
    const compact = text => (text || '').replace(/\s+/g, ' ').trim().slice(0, 240);
    const visible = el => el.getClientRects().length > 0 &&
        getComputedStyle(el).visibility !== 'hidden' && getComputedStyle(el).display !== 'none';
    const labelText = el => {
        if (!el) return '';
        const copy = el.cloneNode(true);
        copy.querySelectorAll('input, textarea, select, [role="combobox"], [contenteditable]').forEach(x => x.remove());
        return compact(copy.textContent);
    };
    const selector = el => {
        const candidates = [];
        if (el.id) candidates.push('#' + CSS.escape(el.id));
        for (const attr of ['data-test', 'data-testid', 'data-form-field-id', 'name']) {
            if (el.getAttribute(attr)) candidates.push(el.tagName.toLowerCase() + '[' + attr + '=' + JSON.stringify(el.getAttribute(attr)) + ']');
        }
        if (candidates.length) return candidates.find(s => document.querySelectorAll(s).length === 1) || candidates[0];
        const parts = [];
        let node = el;
        while (node && node !== document.body) {
            const tag = node.tagName.toLowerCase();
            const siblings = [...node.parentElement.children].filter(x => x.tagName === node.tagName);
            parts.unshift(tag + ':nth-of-type(' + (siblings.indexOf(node) + 1) + ')');
            node = node.parentElement;
        }
        return 'body > ' + parts.join(' > ');
    };
    const fields = [...document.querySelectorAll('input, textarea, select, [role="combobox"]')]
        .filter(el => !['button', 'submit', 'reset', 'image', 'password'].includes(el.type) &&
            (visible(el) || el.type === 'file'))
        .map(el => {
            const parent = el.parentElement;
            const label = compact([...(el.labels || [])].map(labelText).join(' ')) ||
                compact(el.getAttribute('aria-label')) || compact(el.getAttribute('placeholder')) ||
                labelText(el.closest('label')) || labelText(parent && parent.querySelector('label, legend, .label, [class*="label"]'));
            const candidate = selector(el);
            return {
                label, tag: el.tagName.toLowerCase(), type: el.getAttribute('type') || '',
                role: el.getAttribute('role') || '', name: el.getAttribute('name') || '', id: el.id || '',
                data_test: el.getAttribute('data-test') || el.getAttribute('data-testid') || '',
                data_form_field_id: el.getAttribute('data-form-field-id') || '',
                maxlength: el.hasAttribute('maxlength') ? Number(el.getAttribute('maxlength')) : null,
                required: el.required === true || el.getAttribute('aria-required') === 'true',
                readonly: el.hasAttribute('readonly') || el.getAttribute('aria-readonly') === 'true',
                disabled: el.disabled === true || el.getAttribute('aria-disabled') === 'true',
                candidate_selector: candidate, match_count: document.querySelectorAll(candidate).length,
                options: el.tagName === 'SELECT' ? [...el.options].map(x => compact(x.textContent)) : []
            };
        });
    const buttons = [...document.querySelectorAll('button, [role="button"], input[type="submit"], input[type="button"]')]
        .filter(visible).map(el => ({
            text: labelText(el) || compact(el.getAttribute('aria-label')),
            type: el.type || '',
            data_test: el.getAttribute('data-test') || el.getAttribute('data-testid') || '',
            candidate_selector: selector(el),
            match_count: document.querySelectorAll(selector(el)).length,
            is_hazard_candidate: /解析|覆盖|parse|overwrite/i.test(
                [el.textContent, el.getAttribute('aria-label'), el.getAttribute('data-test'), el.getAttribute('data-testid')].filter(Boolean).join(' ')
            )
        }));
    const sections = [...document.querySelectorAll('h1, h2, h3, h4, legend, section, fieldset, [role="group"]')]
        .filter(visible).map(el => ({
            label: labelText(el.matches('section, fieldset, [role="group"]') ? el.querySelector('h1, h2, h3, h4, legend') : el),
            candidate_selector: selector(el)
        }));
    return {url: location.href, title: document.title, sections, fields, buttons};
}"""


def _normalized(value: Any) -> str:
    return " ".join(str(value or "").casefold().split())


def structural_fingerprint(schema: dict[str, Any]) -> str:
    """Keep record multiplicity and order. Ignore generated IDs and decorative headings."""
    fields = [
        (
            _normalized(item.get("label")),
            _normalized(item.get("tag")),
            _normalized(item.get("type")),
            _normalized(item.get("role")),
            bool(item.get("required")),
            bool(item.get("readonly")),
            bool(item.get("disabled")),
            item.get("maxlength"),
            tuple(_normalized(option) for option in item.get("options", [])),
        )
        for item in schema.get("fields", [])
    ]
    buttons = [
        (_normalized(item.get("text")), item.get("type", ""), bool(item.get("is_hazard_candidate")))
        for item in schema.get("buttons", [])
        if item.get("is_hazard_candidate") or item.get("type") == "submit"
        or re.search(r"保存|提交|投递|申请|save|submit|apply", _normalized(item.get("text")))
    ]
    normalized = {"version": FINGERPRINT_VERSION, "fields": fields, "buttons": buttons}
    encoded = json.dumps(normalized, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def probe_fingerprint(schema: dict[str, Any]) -> str:
    """Recompute old probes from their fields. Reject stale or unknown versioned probes."""
    digest = structural_fingerprint(schema)
    version = schema.get("fingerprint_version")
    if version is not None and (version != FINGERPRINT_VERSION or schema.get("structural_fingerprint") != digest):
        raise ValueError("Invalid or outdated form probe. Inspect the form again before proceeding.")
    return digest
