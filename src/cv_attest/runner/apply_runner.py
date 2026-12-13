"""Application form filling, explicit submission gates, and append-only attempts."""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Literal

import yaml

from cv_attest.models import PortalAdapter, PortalPacket
from cv_attest.runner.browser import browser_page, guard_target, single_target
from cv_attest.runner.form_guard import FormReport, check_form_fingerprint
from cv_attest.runner.review import review_digest, verify_packet_pdf
from cv_attest.runner.widgets import fill_locator


@dataclass
class ApplyReport(FormReport):
    portal_id: str
    company: str
    official_job_id: str
    job_url: str
    started_at: str
    finished_at: str
    outcome: Literal["draft", "submitted", "submission_unknown", "blocked"] = "draft"
    fields_filled: list[str] = field(default_factory=list)
    required_fields_skipped: list[str] = field(default_factory=list)
    submit_executed: bool = False
    receipt_reference: str | None = None
    status_recorded: str = "draft"
    screenshots: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    source_sha256: str = ''
    program: str = ''
    review_digest: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_apply_answers(workspace: Path, program: str = "routine") -> dict[str, Any]:
    path = workspace / "profile" / "apply_answers.yaml"
    if not path.exists():
        return {}
    answers = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    selected = {key: value for key, value in answers.items() if not isinstance(value, dict)}
    selected.update(answers.get("common", {}))
    selected.update(answers.get("programs", {}).get(program, {}))
    selected.update(answers.get(program, {}))
    return selected


def _load_ledger(workspace: Path) -> list[dict[str, Any]]:
    path = workspace / "data" / "applications.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def _same_application(row: dict[str, Any], company: str, job_id: str) -> bool:
    return row.get("company", "").casefold() == company.casefold() and row.get("official_job_id") == job_id


def _record_application_ledger(workspace: Path, report: ApplyReport) -> None:
    path = workspace / "data" / "applications.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = _load_ledger(workspace)
    row = next((row for row in rows if _same_application(row, report.company, report.official_job_id)), None)
    if row is None:
        row = {"company": report.company, "official_job_id": report.official_job_id, "status": "draft"}
        rows.append(row)
    row.setdefault("attempts", []).append({
        "started_at": report.started_at,
        "finished_at": report.finished_at,
        "status": report.status_recorded,
        "outcome": report.outcome,
        "submit_executed": report.submit_executed,
        "receipt_reference": report.receipt_reference,
        "source_sha256": report.source_sha256,
        "program": report.program,
        "errors": list(report.errors),
    })
    # Preserve resolved recruiting stages and unresolved submissions across draft runs.
    protected = {"submitted", "submission_unknown", "interview", "offer"}
    if row["status"] not in protected or (report.status_recorded == "submitted" and row["status"] == "submission_unknown"):
        row["status"] = report.status_recorded
    row.update(portal_id=report.portal_id, url=report.job_url, updated_on=date.today().isoformat())
    if report.status_recorded == "submitted" and not row.get("receipt_reference"):
        row["submitted_on"] = date.today().isoformat()
        row["receipt_reference"] = report.receipt_reference
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run_pre_submit_apply(
    workspace: Path,
    packet: PortalPacket,
    adapter: PortalAdapter,
    *,
    job_url: str,
    official_job_id: str,
    headless: bool = False,
    confirm_submit: bool = False,
    program: Literal["routine", "summer"] = "routine",
    allow_repeat_submission: bool = False,
    cdp_url: str | None = None,
    browser_channel: str | None = "chrome",
    submit_prompt_fn: Callable[[str], bool] | None = None,
    login_prompt_fn: Callable[[str], None] | None = None,
) -> ApplyReport:
    started_at = datetime.now().astimezone().isoformat(timespec="seconds")
    report = ApplyReport(adapter.portal_id, adapter.company, official_job_id, job_url, started_at, started_at,
                         source_sha256=packet.source_sha256, program=program)
    private = workspace / "private"
    private.mkdir(parents=True, exist_ok=True, mode=0o700)
    safe_job_id = re.sub(r"[^\w.-]", "_", official_job_id)

    def finish() -> ApplyReport:
        report.finished_at = datetime.now().astimezone().isoformat(timespec="seconds")
        _record_application_ledger(workspace, report)
        target = private / f"{adapter.portal_id}_{safe_job_id}_apply_report.json"
        target.write_text(json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.chmod(target, 0o600)
        return report

    def block(message: str) -> None:
        report.errors.append(message)
        report.outcome = "blocked"

    if adapter.scope != "maintenance_and_apply":
        block("Adapter scope must be maintenance_and_apply; apply blocked.")
    if not adapter.application_actions_enabled:
        block("Adapter application_actions_enabled is false; apply blocked.")
    if adapter.apply is None:
        block("No apply spec configured; apply blocked.")
    if report.errors:
        return finish()

    def submission_allowed() -> bool:
        prefs_path = workspace / "profile" / "preferences.json"
        prefs = json.loads(prefs_path.read_text(encoding="utf-8")) if prefs_path.exists() else {}
        if prefs.get("application_submission_enabled") is not True:
            block("application_submission_enabled must be explicitly true to submit.")
        if not allow_repeat_submission and any(
            _same_application(row, adapter.company, official_job_id)
            and row.get("status") in {"submitted", "submission_unknown", "interview", "offer"}
            for row in _load_ledger(workspace)
        ):
            block("Duplicate submitted or unresolved application; submission blocked.")
        return not report.errors

    if confirm_submit and not submission_allowed():
        return finish()
    answers = load_apply_answers(workspace, program)
    apply_spec = adapter.apply
    screenshots = private / "screenshots"
    screenshots.mkdir(exist_ok=True, mode=0o700)
    try:
        with browser_page(workspace, adapter.portal_id, headless=headless, cdp_url=cdp_url,
                          browser_channel=browser_channel) as page:
            from playwright.sync_api import Error

            def guard(loc: Any) -> None:
                guard_target(page, loc, adapter)

            page.goto(job_url, wait_until="domcontentloaded")
            if login_prompt_fn is not None and not headless:
                login_prompt_fn(f"[{adapter.portal_id}] Log in, then press Enter to fill form...")
            check_form_fingerprint(page, workspace, adapter, mode='apply', report=report)
            values = {"name": packet.contact.name, "mobile": packet.contact.mobile,
                      "email": packet.contact.email, **answers}
            fields = dict(apply_spec.answers)
            if apply_spec.attachment:
                fields["attachment"] = apply_spec.attachment
                values["attachment"] = packet.source_pdf
            for key, spec in fields.items():
                single_target(page.locator(spec.selector), key)
            if apply_spec.submit_button:
                single_target(page.locator(apply_spec.submit_button.selector), 'submit button')
            for key, spec in fields.items():
                if key == "attachment" and apply_spec.attachment:
                    verify_packet_pdf(packet)
                value = values.get(key)
                success = False
                try:
                    if value is not None and str(value):
                        success = fill_locator(page.locator(spec.selector), str(value), spec, guard=guard)
                except (Error, ValueError) as exc:
                    report.errors.append(f"{key}: {exc}")
                if success:
                    report.fields_filled.append(key)
                elif spec.required:
                    report.required_fields_skipped.append(key)
                    block(f"Required field failed or skipped: {key}")
            if not report.errors and (confirm_submit or submit_prompt_fn is not None):
                report.review_digest = review_digest(page, packet, adapter, official_job_id, program)
            pre_shot = screenshots / f"{adapter.portal_id}_{safe_job_id}_pre_submit.png"
            page.screenshot(path=str(pre_shot), full_page=True)
            report.screenshots.append(str(pre_shot))

            should_submit = confirm_submit
            if not should_submit and submit_prompt_fn is not None and not report.errors:
                warning = ' '.join(report.warnings)
                should_submit = bool(submit_prompt_fn(
                    f"[{adapter.portal_id}] {adapter.company} / {official_job_id} / {program}\n"
                    f"Resume SHA-256 {packet.source_sha256}\nFilled {', '.join(report.fields_filled)}\n"
                    f"Review {pre_shot}\n{warning}\nSubmit this application? [y/N] "
                ))
            if should_submit and submission_allowed():
                if apply_spec.submit_button is None:
                    block("No submit_button configured; submission blocked.")
                else:
                    button = single_target(page.locator(apply_spec.submit_button.selector), 'submit button')
                    if not button.count() or not button.is_visible() or not button.is_enabled():
                        block("Submit button unavailable; submission blocked.")
                    else:
                        guard(button)
                        receipt = single_target(page.locator(apply_spec.receipt_selector), 'receipt') if apply_spec.receipt_selector else None
                        pre_receipt_text = " ".join(receipt.inner_text().split()) if receipt is not None and receipt.count() else ""
                        if review_digest(page, packet, adapter, official_job_id, program) != report.review_digest:
                            raise ValueError('Page or answers changed after preview. Review a new draft before submitting.')
                        # A dispatched click can succeed even if navigation subsequently fails.
                        report.submit_executed = True
                        report.status_recorded = "submission_unknown"
                        report.outcome = "submission_unknown"
                        button.click()
                        page.wait_for_load_state("domcontentloaded")
                        if receipt is not None:
                            deadline = time.monotonic() + 1.5
                            while time.monotonic() < deadline:
                                if receipt.count() == 1 and receipt.is_visible():
                                    text = " ".join(receipt.inner_text().split())
                                    if text and text != pre_receipt_text:
                                        report.receipt_reference = text
                                        report.status_recorded = "submitted"
                                        report.outcome = "submitted"
                                        break
                                page.wait_for_timeout(100)
                        if report.outcome == "submission_unknown":
                            report.errors.append("No fresh visible submission receipt")
                        post_shot = screenshots / f"{adapter.portal_id}_{safe_job_id}_post_submit.png"
                        page.screenshot(path=str(post_shot), full_page=True)
                        report.screenshots.append(str(post_shot))
    except Exception as exc:
        report.errors.append(str(exc))
    if report.errors and not report.submit_executed:
        report.outcome = "blocked"
    return finish()
