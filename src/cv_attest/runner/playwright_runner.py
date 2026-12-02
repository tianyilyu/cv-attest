"""Playwright-based deterministic ATS filler with human save gate and readback verification."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from cv_attest.adapters.loader import build_update_plan
from cv_attest.models import PortalAdapter, PortalPacket, SelectorSpec


@dataclass
class ReadbackOutcome:
    name: str
    selector: str
    expected: str
    actual: str | None
    passed: bool
    match_mode: str


@dataclass
class SyncReport:
    portal_id: str
    started_at: str
    finished_at: str
    source_sha256: str
    fields_attempted: list[str] = field(default_factory=list)
    manual_fields_skipped: list[str] = field(default_factory=list)
    hazards_guarded: list[str] = field(default_factory=list)
    save_executed: bool = False
    readback_passed: bool = False
    readback_outcomes: list[ReadbackOutcome] = field(default_factory=list)
    baseline_snapshot: dict[str, Any] = field(default_factory=dict)
    screenshots: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "portal_id": self.portal_id,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "source_sha256": self.source_sha256,
            "fields_attempted": self.fields_attempted,
            "manual_fields_skipped": self.manual_fields_skipped,
            "hazards_guarded": self.hazards_guarded,
            "save_executed": self.save_executed,
            "readback_passed": self.readback_passed,
            "readback_outcomes": [
                {
                    "name": item.name,
                    "selector": item.selector,
                    "expected": item.expected,
                    "actual": item.actual,
                    "passed": item.passed,
                    "match_mode": item.match_mode,
                }
                for item in self.readback_outcomes
            ],
            "baseline_snapshot": self.baseline_snapshot,
            "screenshots": self.screenshots,
            "errors": self.errors,
        }


def resolve_expected_value(expected_from: str, plan: dict[str, Any]) -> str:
    """Resolve dot-path or indexed expression against the generated update plan."""
    if expected_from == "attachment.filename":
        return Path(plan["source_pdf"]).name
    if expected_from == "contact.name":
        return str(plan["fields"]["contact"]["name"])
    if expected_from == "contact.email":
        return str(plan["fields"]["contact"]["email"])
    if expected_from == "self_evaluation.text":
        return plan["fields"]["self_evaluation"]["text"]
    if expected_from == "skills.text":
        return plan["fields"]["skills"]["text"]
    if expected_from.startswith("employment["):
        idx_str, attr = expected_from.split("].", 1)
        idx = int(idx_str.split("[", 1)[1])
        return str(plan["fields"]["employment"][idx][attr])
    raise ValueError(f"Unsupported readback expected_from path: {expected_from}")


def evaluate_readback(expected: str, actual: str | None, match_mode: str) -> bool:
    """Compare readback text from the reloaded view page against expected source truth."""
    if actual is None:
        return False
    norm_actual = " ".join(actual.split())
    norm_expected = " ".join(expected.split())
    if match_mode == "exact":
        return norm_actual == norm_expected
    if match_mode == "contains":
        return norm_expected in norm_actual
    if match_mode == "regex_nonempty":
        return bool(norm_actual)
    if match_mode == "timestamp_after":
        return norm_actual >= norm_expected
    return False


def _fill_locator(locator: Any, value: str, spec: SelectorSpec) -> bool:
    """Apply widget-specific deterministic filling; returns False if manual intervention needed."""
    if spec.widget in {"text_input", "textarea"}:
        locator.fill(value)
        return True
    if spec.widget == "date_input":
        if locator.get_attribute("readonly") is not None:
            return False
        locator.fill(value)
        locator.dispatch_event("change")
        return True
    if spec.widget == "react_controlled":
        locator.evaluate(
            """(el, val) => {
                const proto = el.tagName === 'TEXTAREA'
                    ? window.HTMLTextAreaElement.prototype
                    : window.HTMLInputElement.prototype;
                const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
                if (setter) setter.call(el, val);
                else el.value = val;
                el.dispatchEvent(new Event('input', { bubbles: true }));
                el.dispatchEvent(new Event('change', { bubbles: true }));
            }""",
            value,
        )
        return True
    if spec.widget == "file_upload":
        locator.set_input_files(value)
        return True
    return False


def _scoped_locator(list_container: Any, item_scope: Any, selector: str, use_item_scope: bool, idx: int) -> Any:
    if use_item_scope:
        return item_scope.locator(selector).first
    return list_container.locator(selector).nth(idx)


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
    """Execute deterministic fill + human save gate + reload readback verification via Playwright."""
    from playwright.sync_api import sync_playwright

    started_at = datetime.now().isoformat(timespec="seconds")
    plan = build_update_plan(workspace, packet, adapter, write_output=True)
    report = SyncReport(
        portal_id=adapter.portal_id,
        started_at=started_at,
        finished_at=started_at,
        source_sha256=packet.source_sha256,
    )

    screenshots_dir = workspace / "private" / "screenshots"
    screenshots_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    profile_dir = workspace / "private" / "browser_profile" / adapter.portal_id
    profile_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

    view_url = adapter.profile_view_url or adapter.entry_url
    edit_url = adapter.profile_edit_url or view_url

    with sync_playwright() as pw:
        browser = None
        if cdp_url:
            browser = pw.chromium.connect_over_cdp(cdp_url)
            context = browser.contexts[0] if browser.contexts else browser.new_context()
            page = context.new_page()
        else:
            launch_kwargs: dict[str, Any] = {"headless": headless}
            if browser_channel and not headless:
                launch_kwargs["channel"] = browser_channel
            try:
                context = pw.chromium.launch_persistent_context(str(profile_dir), **launch_kwargs)
            except Exception:
                launch_kwargs.pop("channel", None)
                context = pw.chromium.launch_persistent_context(str(profile_dir), **launch_kwargs)
            page = context.pages[0] if context.pages else context.new_page()

        try:
            # 1. Baseline read on view URL
            page.goto(view_url, wait_until="domcontentloaded")
            if login_prompt_fn is not None and not headless:
                login_prompt_fn(
                    f"[{adapter.portal_id}] Ensure you are logged in on {view_url}, then press Enter..."
                )
            for check in adapter.readback_checks:
                loc = page.locator(check.selector).first
                if loc.count() > 0:
                    report.baseline_snapshot[check.name] = loc.inner_text()

            # 2. Navigate to edit page and record hazards (never click parseResume)
            if edit_url != view_url:
                page.goto(edit_url, wait_until="domcontentloaded")
            for hazard in adapter.hazards:
                if hazard.action == "never_click":
                    report.hazards_guarded.append(hazard.selector)

            # 3. Optional basic info (e.g. fresh account bootstrap)
            if adapter.basic_info:
                for key in ("name", "email", "mobile"):
                    spec = getattr(adapter.basic_info, key)
                    if spec:
                        val = str(plan["fields"]["contact"][key])
                        loc = page.locator(spec.selector).first
                        if loc.count() > 0 and _fill_locator(loc, val, spec):
                            report.fields_attempted.append(f"basic_info.{key}")
                        else:
                            report.manual_fields_skipped.append(f"basic_info.{key}")

            # 4. Fill employment entries by index (never add duplicates)
            if adapter.employment:
                emp_spec = adapter.employment
                list_container = page.locator(emp_spec.list_selector)
                use_item_scope = bool(emp_spec.item_selector)
                for emp_plan in plan["fields"]["employment"]:
                    idx = emp_plan["index"]
                    item_scope = list_container.locator(emp_spec.item_selector).nth(idx) if use_item_scope else list_container

                    if emp_spec.company:
                        comp_loc = _scoped_locator(list_container, item_scope, emp_spec.company.selector, use_item_scope, idx)
                        if comp_loc.count() > 0 and _fill_locator(comp_loc, emp_plan["company"], emp_spec.company):
                            report.fields_attempted.append(f"employment[{idx}].company")
                        else:
                            report.manual_fields_skipped.append(f"employment[{idx}].company")

                    title_loc = _scoped_locator(list_container, item_scope, emp_spec.title.selector, use_item_scope, idx)
                    if title_loc.count() > 0 and _fill_locator(title_loc, emp_plan["title"], emp_spec.title):
                        report.fields_attempted.append(f"employment[{idx}].title")
                    else:
                        report.manual_fields_skipped.append(f"employment[{idx}].title")

                    desc_loc = _scoped_locator(list_container, item_scope, emp_spec.description.selector, use_item_scope, idx)
                    if desc_loc.count() > 0 and _fill_locator(desc_loc, emp_plan["description"], emp_spec.description):
                        report.fields_attempted.append(f"employment[{idx}].description")
                    else:
                        report.manual_fields_skipped.append(f"employment[{idx}].description")

                    for date_key, date_spec in (("start_month", emp_spec.start_month), ("end_month", emp_spec.end_month)):
                        if not date_spec:
                            continue
                        if date_spec.widget == "date_input":
                            raw_val = (
                                emp_plan.get("exact_start_date" if date_key == "start_month" else "exact_end_date")
                                if date_spec.date_format == "YYYY-MM-DD"
                                else emp_plan[date_key]
                            )
                            d_loc = _scoped_locator(list_container, item_scope, date_spec.selector, use_item_scope, idx)
                            if raw_val and d_loc.count() > 0 and _fill_locator(d_loc, raw_val, date_spec):
                                report.fields_attempted.append(f"employment[{idx}].{date_key}")
                            else:
                                report.manual_fields_skipped.append(f"employment[{idx}].{date_key}")
                        else:
                            report.manual_fields_skipped.append(f"employment[{idx}].{date_key} (verify date picker)")

            # 5. Fill self-evaluation & skills
            if adapter.self_evaluation:
                loc = page.locator(adapter.self_evaluation.selector).first
                if loc.count() > 0 and _fill_locator(
                    loc, plan["fields"]["self_evaluation"]["text"], adapter.self_evaluation
                ):
                    report.fields_attempted.append("self_evaluation")
                else:
                    report.manual_fields_skipped.append("self_evaluation")

            if adapter.skills:
                loc = page.locator(adapter.skills.selector).first
                if loc.count() > 0 and _fill_locator(loc, plan["fields"]["skills"]["text"], adapter.skills):
                    report.fields_attempted.append("skills")
                else:
                    report.manual_fields_skipped.append("skills")

            # 6. Upload authoritative PDF (explicitly skipping parse-overwrite hazard)
            if adapter.attachment:
                loc = page.locator(adapter.attachment.selector).first
                if loc.count() > 0 and _fill_locator(loc, packet.source_pdf, adapter.attachment):
                    report.fields_attempted.append("attachment")
                    if adapter.parse_dismiss_selector:
                        dismiss_loc = page.locator(adapter.parse_dismiss_selector).first
                        if dismiss_loc.count() > 0 and dismiss_loc.is_visible():
                            dismiss_loc.click()
                else:
                    report.manual_fields_skipped.append("attachment")

            pre_save_shot = str(screenshots_dir / f"{adapter.portal_id}_pre_save.png")
            page.screenshot(path=pre_save_shot, full_page=True)
            report.screenshots.append(pre_save_shot)

            # 7. Human save gate
            proceed_save = auto_save
            if not auto_save and save_prompt_fn is not None:
                proceed_save = save_prompt_fn(
                    f"[{adapter.portal_id}] Review filled fields in browser. Proceed to click save? [y/N]: "
                )
            if proceed_save and adapter.save_button:
                save_loc = page.locator(adapter.save_button.selector).first
                if save_loc.count() > 0:
                    save_loc.click()
                    page.wait_for_load_state("networkidle")
                    report.save_executed = True

            # 8. Reload view page & verify readback
            if report.save_executed:
                page.goto(view_url, wait_until="domcontentloaded")
                post_save_shot = str(screenshots_dir / f"{adapter.portal_id}_post_save.png")
                page.screenshot(path=post_save_shot, full_page=True)
                report.screenshots.append(post_save_shot)

                all_ok = bool(adapter.readback_checks)
                for check in adapter.readback_checks:
                    expected = resolve_expected_value(check.expected_from, plan)
                    loc = page.locator(check.selector).first
                    actual = loc.inner_text() if loc.count() > 0 else None
                    ok = evaluate_readback(expected, actual, check.match_mode)
                    report.readback_outcomes.append(
                        ReadbackOutcome(
                            name=check.name,
                            selector=check.selector,
                            expected=expected[:120],
                            actual=actual[:120] if actual is not None else None,
                            passed=ok,
                            match_mode=check.match_mode,
                        )
                    )
                    if not ok:
                        all_ok = False
                report.readback_passed = all_ok
        except Exception as exc:
            report.errors.append(str(exc))
        finally:
            if browser is not None:
                page.close()
            else:
                context.close()

    report.finished_at = datetime.now().isoformat(timespec="seconds")
    out_report = workspace / "private" / f"{adapter.portal_id}_sync_report.json"
    out_report.write_text(json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(out_report, 0o600)
    return report
