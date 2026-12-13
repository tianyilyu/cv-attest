"""Deterministic profile updates with required-field, save, and readback gates."""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Literal

from cv_attest.adapters.loader import build_update_plan
from cv_attest.models import PortalAdapter, PortalPacket, SelectorSpec
from cv_attest.runner.browser import AmbiguousTarget, browser_page, guard_target, single_target
from cv_attest.runner.form_guard import FormDriftError, FormReport, check_form_fingerprint, remember_verified_form
from cv_attest.runner.review import ResumeChangedError, verify_packet_pdf
from cv_attest.runner.widgets import fill_locator


@dataclass
class ReadbackOutcome:
    name: str
    selector: str
    expected: str
    actual: str | None
    passed: bool
    match_mode: str
    route: str = "view"
    value_source: str = "inner_text"


@dataclass
class SyncReport(FormReport):
    portal_id: str
    started_at: str
    finished_at: str
    source_sha256: str
    outcome: Literal["verified", "incomplete", "blocked"] = "incomplete"
    fields_attempted: list[str] = field(default_factory=list)
    manual_fields_skipped: list[str] = field(default_factory=list)
    required_fields_skipped: list[str] = field(default_factory=list)
    hazards_guarded: list[str] = field(default_factory=list)
    save_requested: bool = False
    save_declined: bool = False
    save_executed: bool = False
    readback_passed: bool = False
    readback_outcomes: list[ReadbackOutcome] = field(default_factory=list)
    baseline_snapshot: dict[str, Any] = field(default_factory=dict)
    screenshots: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def resolve_expected_value(expected_from: str, plan: dict[str, Any]) -> str:
    """Resolve a packet field path, section count, or run timestamp."""
    if expected_from == "attachment.filename":
        return Path(plan["source_pdf"]).name
    if expected_from == "run_started_at":
        return plan["run_started_at"]
    indexed = re.fullmatch(r"(education|employment|projects)\[(\d+)\]\.([a-z_]+)", expected_from)
    if indexed:
        section, index, key = indexed.groups()
        value = plan["fields"][section][int(index)][key]
        return "" if value is None else str(value)
    section, _, key = expected_from.partition(".")
    if section in plan["fields"] and key:
        if key == "count" and isinstance(plan["fields"][section], list):
            return str(len(plan["fields"][section]))
        value = plan["fields"][section][key]
        return "" if value is None else str(value)
    raise ValueError(f"Unsupported readback expected_from path: {expected_from}")


def _timestamp(text: str) -> datetime | None:
    match = re.search(
        r"\d{4}[-/]\d{1,2}[-/]\d{1,2}"
        r"(?:[ T]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?",
        text,
    )
    if not match:
        return None
    try:
        return datetime.fromisoformat(match[0].replace("/", "-").replace("Z", "+00:00"))
    except ValueError:
        return None


def evaluate_readback(
    expected: str,
    actual: str | None,
    match_mode: str,
    *,
    run_started_at: str | None = None,
) -> bool:
    if actual is None:
        return False
    actual = " ".join(actual.split())
    expected = " ".join(expected.split())
    if match_mode == "exact":
        return actual == expected
    if match_mode == "contains":
        return bool(expected) and expected in actual
    if match_mode == "regex_nonempty":
        return bool(actual)
    if match_mode == "count_at_least":
        return actual.isdigit() and expected.isdigit() and int(actual) >= int(expected)
    if match_mode == "timestamp_after":
        reference = _timestamp(run_started_at or expected)
        observed = _timestamp(actual)
        if reference is None or observed is None:
            return False
        if observed.tzinfo is None:
            observed = observed.replace(tzinfo=reference.tzinfo)
        if reference.tzinfo is None:
            reference = reference.replace(tzinfo=observed.tzinfo)
        return observed >= reference.replace(second=0, microsecond=0)
    return False


def _read_value(page: Any, check: Any) -> str | None:
    loc = page.locator(check.selector)
    if check.match_mode == "count_at_least":
        return str(loc.count())
    if not loc.count():
        return None
    single_target(loc, f"readback {check.name}")
    return loc.input_value() if check.value_source == "input_value" else loc.inner_text()


def _scoped_locator(container: Any, item: Any, selector: str, use_item: bool, index: int) -> Any:
    return single_target(item.locator(selector), 'record field') if use_item else container.locator(selector).nth(index)


def run_portal_sync(
    workspace: Path,
    packet: PortalPacket,
    adapter: PortalAdapter,
    *,
    headless: bool = False,
    auto_save: bool = False,
    cdp_url: str | None = None,
    browser_channel: str | None = "chrome",
    save_prompt_fn: Callable[[str], bool] | None = None,
    login_prompt_fn: Callable[[str], None] | None = None,
) -> SyncReport:
    started_at = datetime.now().astimezone().isoformat(timespec="seconds")
    report = SyncReport(adapter.portal_id, started_at, started_at, packet.source_sha256)
    report.hazards_guarded = [h.selector for h in adapter.hazards if h.action == "never_click"]
    plan = build_update_plan(workspace, packet, adapter, write_output=True)
    plan["run_started_at"] = started_at

    def finish() -> SyncReport:
        report.finished_at = datetime.now().astimezone().isoformat(timespec="seconds")
        target = workspace / "private" / f"{adapter.portal_id}_sync_report.json"
        target.write_text(json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.chmod(target, 0o600)
        return report

    if adapter.scope == "read_only":
        report.errors.append("Adapter scope is read_only; sync blocked.")
        report.outcome = "blocked"
        return finish()
    if plan["errors"]:
        report.errors.extend(plan["errors"])
        return finish()

    view_url = adapter.profile_view_url or adapter.entry_url
    edit_url = adapter.profile_edit_url or view_url
    screenshots = workspace / "private" / "screenshots"
    screenshots.mkdir(parents=True, exist_ok=True, mode=0o700)

    try:
        with browser_page(workspace, adapter.portal_id, headless=headless, cdp_url=cdp_url,
                          browser_channel=browser_channel) as page:
            from playwright.sync_api import Error, TimeoutError

            def guard(loc: Any) -> None:
                guard_target(page, loc, adapter)

            def fill(name: str, loc: Any, value: str | None, spec: SelectorSpec,
                     **kwargs: Any) -> bool:
                success = False
                try:
                    if value is not None and (value or not spec.required):
                        success = fill_locator(loc, value, spec, guard=guard, **kwargs)
                except (Error, ValueError) as exc:
                    report.errors.append(f"{name}: {exc}")
                if success:
                    report.fields_attempted.append(name)
                else:
                    report.manual_fields_skipped.append(name)
                    if spec.required:
                        report.required_fields_skipped.append(name)
                        report.errors.append(f"Required field failed or skipped: {name}")
                return success

            def upload() -> None:
                if not adapter.attachment:
                    return
                verify_packet_pdf(packet)
                if fill("attachment", page.locator(adapter.attachment.selector), packet.source_pdf, adapter.attachment):
                    if adapter.parse_dismiss_selector:
                        dismiss = single_target(page.locator(adapter.parse_dismiss_selector), 'parse dismissal')
                        try:
                            dismiss.wait_for(state="visible", timeout=1500)
                        except TimeoutError:
                            return
                        guard(dismiss)
                        dismiss.click()

            page.goto(view_url, wait_until="domcontentloaded")
            if login_prompt_fn is not None and not headless:
                login_prompt_fn(f"[{adapter.portal_id}] Log in, then press Enter...")
            for route, url in (("view", view_url), ("edit", edit_url)):
                if route == "edit" and url != page.url:
                    page.goto(url, wait_until="domcontentloaded")
                for check in adapter.readback_checks:
                    if check.route == route:
                        report.baseline_snapshot[check.name] = _read_value(page, check)
            if page.url != edit_url:
                page.goto(edit_url, wait_until="domcontentloaded")

            check_form_fingerprint(page, workspace, adapter, mode='sync', report=report)
            buttons = list(adapter.section_save_buttons.values())
            if adapter.save_button:
                buttons.append(adapter.save_button)
            # Detect ambiguous controls before uploading, even if upload comes first.
            for spec in [adapter.attachment, adapter.self_evaluation, adapter.skills, *buttons]:
                if spec:
                    single_target(page.locator(spec.selector), 'profile control')
            if adapter.basic_info:
                for key, spec in adapter.basic_info:
                    if spec:
                        single_target(page.locator(spec.selector), key)
            if adapter.upload_before_fill:
                upload()
            if adapter.basic_info:
                for key in ("name", "email", "mobile"):
                    spec = getattr(adapter.basic_info, key)
                    if spec:
                        fill(f"basic_info.{key}", page.locator(spec.selector),
                             plan["fields"]["contact"][key], spec)

            for section in ("education", "employment", "projects"):
                section_spec = getattr(adapter, section)
                if not section_spec:
                    continue
                container = page.locator(section_spec.list_selector)
                use_item = bool(section_spec.item_selector)
                keys = {
                    "education": ("school", "faculty", "major", "degree", "highlights"),
                    "employment": ("company", "title", "description"),
                    "projects": ("name", "role", "description"),
                }[section]
                for row in plan["fields"][section]:
                    index = row["index"]
                    item = container.locator(section_spec.item_selector).nth(index) if use_item else container

                    def locate(selector: str) -> Any:
                        return _scoped_locator(container, item, selector, use_item, index)

                    for key in keys:
                        spec = getattr(section_spec, key)
                        if spec:
                            fill(f"{section}[{index}].{key}", locate(spec.selector), row.get(key), spec)
                    range_filled = False
                    for key in ("start_month", "end_month"):
                        spec = getattr(section_spec, key)
                        if not spec or (key == "end_month" and range_filled):
                            continue
                        loc = locate(spec.selector)
                        if key == "start_month" and spec.widget == "month_picker" and section_spec.date_group_selector:
                            group = locate(section_spec.date_group_selector)
                            if group.locator("input").count() >= 2:
                                loc = group
                        value = row[key]
                        if spec.date_format == "YYYY-MM-DD":
                            value = row.get("exact_start_date" if key == "start_month" else "exact_end_date")
                        is_range = key == "start_month" and spec.widget == "month_picker" and (
                            spec.end_selector is not None or loc.locator("input").count() >= 2
                        )
                        kwargs = {}
                        if is_range:
                            kwargs["end_value"] = row["end_month"]
                            if spec.end_selector:
                                kwargs["end_locator"] = locate(spec.end_selector)
                        ok = fill(f"{section}[{index}].{key}", loc, value, spec, **kwargs)
                        if is_range:
                            range_filled = ok
                            end_name = f"{section}[{index}].end_month"
                            if ok:
                                report.fields_attempted.append(end_name)
                            elif section_spec.end_month and section_spec.end_month.required:
                                report.required_fields_skipped.append(end_name)
                                report.errors.append(f"Required field failed or skipped: {end_name}")

            for key in ("self_evaluation", "skills"):
                spec = getattr(adapter, key)
                if spec:
                    fill(key, page.locator(spec.selector), plan["fields"][key]["text"], spec)
            if not adapter.upload_before_fill:
                upload()

            pre_shot = screenshots / f"{adapter.portal_id}_pre_save.png"
            page.screenshot(path=str(pre_shot), full_page=True)
            report.screenshots.append(str(pre_shot))

            if not report.errors and not report.required_fields_skipped:
                report.save_requested = auto_save
                if not auto_save and save_prompt_fn is not None:
                    report.save_requested = bool(save_prompt_fn(
                        f"[{adapter.portal_id}] Review {pre_shot}\n"
                        f"{' '.join(report.warnings)}\nClick save? [y/N] "
                    ))
                    report.save_declined = not report.save_requested
                if report.save_requested:
                    if not buttons:
                        report.errors.append("No save_button or section_save_buttons configured")
                    else:
                        # Validate every save target before any section can be saved.
                        for spec in buttons:
                            loc = single_target(page.locator(spec.selector), 'save button')
                            if not loc.count() or not loc.is_visible() or not loc.is_enabled():
                                raise ValueError(f"Save button unavailable: {spec.selector}")
                            guard(loc)
                        for spec in buttons:
                            loc = single_target(page.locator(spec.selector), 'save button')
                            guard(loc)
                            loc.click()
                            report.save_executed = True
                            page.wait_for_load_state("domcontentloaded")
                            page.wait_for_timeout(500)

            if report.save_executed:
                if not adapter.readback_checks:
                    report.errors.append("No readback_checks configured")
                for route, url in (("view", view_url), ("edit", edit_url)):
                    checks = [check for check in adapter.readback_checks if check.route == route]
                    if not checks:
                        continue
                    page.goto(url, wait_until="domcontentloaded")
                    page.reload(wait_until="domcontentloaded")
                    page.wait_for_timeout(500)
                    for check in checks:
                        expected = started_at if check.match_mode == "timestamp_after" else resolve_expected_value(check.expected_from, plan)
                        actual = _read_value(page, check)
                        passed = evaluate_readback(expected, actual, check.match_mode, run_started_at=started_at)
                        report.readback_outcomes.append(ReadbackOutcome(
                            check.name, check.selector, expected[:120],
                            actual[:120] if actual is not None else None, passed, check.match_mode,
                            check.route, check.value_source,
                        ))
                        if not passed:
                            report.errors.append(f"Readback failed: {check.name}")
                    shot = screenshots / f"{adapter.portal_id}_post_save_{route}.png"
                    page.screenshot(path=str(shot), full_page=True)
                    report.screenshots.append(str(shot))
                report.readback_passed = bool(report.readback_outcomes) and all(
                    item.passed for item in report.readback_outcomes
                )
    except (FormDriftError, AmbiguousTarget, ResumeChangedError) as exc:
        report.errors.append(str(exc))
        if not report.save_executed:
            report.outcome = 'blocked'
    except Exception as exc:
        # Browser/DOM failures belong in the persisted execution report.
        report.errors.append(str(exc))
    if not report.errors and report.save_executed and report.readback_passed and not report.required_fields_skipped:
        report.outcome = "verified"
        remember_verified_form(workspace, adapter.portal_id, report)
    return finish()
