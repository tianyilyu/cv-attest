"""Shared Playwright page lifetime and destructive-control protection."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from cv_attest.models import PortalAdapter


class AmbiguousTarget(ValueError):
    """A single control cannot be identified safely."""


def single_target(locator: Any, label: str) -> Any:
    """Retain strict Playwright locators. Callers decide whether absence is allowed."""
    count = locator.count()
    if count > 1:
        raise AmbiguousTarget(f'Ambiguous {label} ({count} matches). Narrow the adapter selector.')
    return locator


@contextmanager
def browser_page(
    workspace: Path,
    portal_id: str,
    *,
    headless: bool,
    cdp_url: str | None,
    browser_channel: str | None,
) -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        owns_context = True
        if cdp_url:
            browser = pw.chromium.connect_over_cdp(cdp_url)
            owns_context = not browser.contexts
            context = browser.new_context() if owns_context else browser.contexts[0]
            page = context.new_page()
        else:
            profile = workspace / "private" / "browser_profile" / portal_id
            profile.mkdir(parents=True, exist_ok=True, mode=0o700)
            kwargs: dict[str, Any] = {"headless": headless}
            if browser_channel and not headless:
                kwargs["channel"] = browser_channel
            context = pw.chromium.launch_persistent_context(str(profile), **kwargs)
            page = context.pages[0] if context.pages else context.new_page()
        page.set_default_timeout(5000)
        try:
            yield page
        finally:
            if owns_context:
                context.close()
            else:
                page.close()


def guard_target(page: Any, locator: Any, adapter: PortalAdapter) -> None:
    """Reject selector aliases and descendants that target a never_click control."""
    for hazard in adapter.hazards:
        if hazard.action != "never_click":
            continue
        for blocked in page.locator(hazard.selector).all():
            if locator.evaluate(
                "(el, other) => el === other || other.contains(el) || el.contains(other)",
                blocked.element_handle(),
            ):
                raise ValueError(f"Blocked never_click hazard: {hazard.selector}")
