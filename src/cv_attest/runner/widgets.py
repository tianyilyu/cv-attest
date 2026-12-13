"""Deterministic field widgets shared by sync and apply."""

from __future__ import annotations

import time
from typing import Any, Callable

from cv_attest.models import SelectorSpec
from cv_attest.runner.browser import single_target

NATIVE_SETTER = """(el, value) => {
    const proto = el.tagName === 'TEXTAREA'
        ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
    setter.call(el, value);
    for (const name of ['input', 'change', 'blur']) {
        el.dispatchEvent(new Event(name, {bubbles: true}));
    }
}"""


def _events(locator: Any) -> None:
    for name in ("input", "change", "blur"):
        locator.dispatch_event(name)


def _month(locator: Any, value: str, clear: bool) -> bool:
    from playwright.sync_api import Error

    if locator.is_disabled():
        return False
    if not clear:
        value = locator.input_value() + value
    try:
        locator.fill(value, timeout=1000)
        _events(locator)
    except Error:
        locator.evaluate(NATIVE_SETTER, value)
    locator.press("Enter")
    locator.press("Escape")
    return locator.input_value() == value


def fill_locator(
    locator: Any,
    value: str,
    spec: SelectorSpec,
    *,
    end_value: str | None = None,
    end_locator: Any = None,
    guard: Callable[[Any], None] | None = None,
) -> bool:
    """Fill one widget; return False for missing, disabled, or unsupported values."""
    from playwright.sync_api import Error

    single_target(locator, 'field')
    if not locator.count() or locator.is_disabled():
        return False
    if guard:
        guard(locator)
    if spec.max_chars is not None and len(value) > spec.max_chars:
        return False
    if spec.widget in {"text_input", "textarea"}:
        target = value if spec.clear_before_fill else locator.input_value() + value
        locator.fill(target)
        return locator.input_value() == target
    if spec.widget == "react_controlled":
        if not spec.clear_before_fill:
            value = locator.input_value() + value
        locator.evaluate(NATIVE_SETTER, value)
        return locator.input_value() == value
    if spec.widget == "date_input":
        if not spec.clear_before_fill:
            value = locator.input_value() + value
        if locator.get_attribute("readonly") is not None:
            locator.click()
            locator.press("ControlOrMeta+A")
            locator.press_sequentially(value)
            locator.press("Enter")
            locator.blur()
            if locator.input_value() != value:
                try:
                    locator.evaluate("el => el.removeAttribute('readonly')")
                    locator.evaluate(NATIVE_SETTER, value)
                except Error:
                    return False
        else:
            locator.fill(value)
            _events(locator)
        return locator.input_value() == value
    if spec.widget == "month_picker":
        inputs = locator.locator("input")
        is_input = locator.evaluate("el => el.tagName === 'INPUT'")
        start = locator if is_input else inputs.nth(0)
        if guard and start.count():
            guard(start)
        if not start.count() or not _month(start, value, spec.clear_before_fill):
            return False
        if end_value is not None:
            if end_locator is not None:
                end = end_locator
            elif spec.end_selector:
                end = single_target(locator.page.locator(spec.end_selector), 'end month')
            else:
                end = inputs.nth(1)
            if not end.count():
                return False
            if guard:
                guard(end)
            return _month(end, end_value, spec.clear_before_fill)
        return True
    if spec.widget == "select_dropdown":
        if locator.evaluate("el => el.tagName === 'SELECT'"):
            try:
                locator.select_option(label=value, timeout=1000)
            except Error:
                locator.select_option(value=value, timeout=1000)
            return True
        locator.click()
        options = locator.page.locator(
            '[role="option"]:visible, .el-select-dropdown__item:visible, '
            '.next-menu-item:visible, .ud__select-option:visible, li:visible, div:visible'
        )
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            # Prefer the narrowest exact match, then the narrowest substring match.
            for exact in (True, False):
                for option in reversed(options.all()):
                    text = " ".join(option.inner_text().split())
                    matches = text == value if exact else value in text
                    if matches:
                        if guard:
                            guard(option)
                        option.click()
                        return True
            locator.page.wait_for_timeout(100)
        return False
    if spec.widget == "checkbox":
        normalized = value.lower().strip()
        if normalized in {"true", "1", "yes"}:
            locator.check()
        elif normalized in {"false", "0", "no"}:
            locator.uncheck()
        else:
            return False
        return True
    if spec.widget == "file_upload":
        locator.set_input_files(value)
        return True
    return False


_fill_locator = fill_locator
