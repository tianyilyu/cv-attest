"""One-pass DOM form probing with structural fingerprints and private output."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable, Literal

from cv_attest.form_probe import DOM_SCRIPT, FINGERPRINT_VERSION, structural_fingerprint
from cv_attest.runner.browser import browser_page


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
    schema["fingerprint_version"] = FINGERPRINT_VERSION
    schema["structural_fingerprint"] = structural_fingerprint(schema)
    target = out or workspace / "private" / "forms" / f"{portal_id}.json"
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Set permissions before writing so an existing output cannot expose the probe.
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(json.dumps(schema, ensure_ascii=False, indent=2) + "\n")
    return schema
