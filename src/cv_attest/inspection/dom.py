"""One-pass DOM form probing with structural fingerprints and private output."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Callable, Literal

from cv_attest.runner.browser import browser_page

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
        .filter(el => visible(el) || el.getAttribute('type') === 'file')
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
                options: el.tagName === 'SELECT' ? [...el.options].slice(0, 20).map(x => compact(x.textContent)) : []
            };
        });
    const buttons = [...document.querySelectorAll('button, [role="button"], input[type="submit"], input[type="button"]')]
        .filter(visible).map(el => ({
            text: compact(el.textContent || el.getAttribute('aria-label')),
            data_test: el.getAttribute('data-test') || el.getAttribute('data-testid') || '',
            candidate_selector: selector(el),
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


def inspect_portal(
    workspace: Path,
    portal_id: str,
    *,
    url: str,
    mode: Literal["sync", "apply"] = "sync",
    cdp_url: str | None = None,
    headless: bool = False,
    out: Path | None = None,
    browser_channel: str | None = "chrome",
    login_prompt_fn: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    with browser_page(workspace, portal_id, headless=headless, cdp_url=cdp_url,
                      browser_channel=browser_channel) as page:
        page.goto(url, wait_until="domcontentloaded")
        if login_prompt_fn is not None and not headless:
            login_prompt_fn(f"[{portal_id}] Log in and open the form, then press Enter...")
        schema = page.evaluate(DOM_SCRIPT)
    schema["mode"] = mode
    normalized = [
        [" ".join(field["label"].lower().split()), field["tag"], field["type"]]
        for field in schema["fields"]
    ]
    schema["structural_fingerprint"] = hashlib.sha256(
        json.dumps(normalized, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    target = out or workspace / "private" / "forms" / f"{portal_id}.json"
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Set permissions before writing so an existing output cannot expose the probe.
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(json.dumps(schema, ensure_ascii=False, indent=2) + "\n")
    return schema
