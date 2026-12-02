"""Pre-submit application form filler with mandatory human submit gate and receipt logging."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable

import yaml

from cv_attest.models import PortalAdapter, PortalPacket
from cv_attest.runner.playwright_runner import _fill_locator


@dataclass
class ApplyReport:
    portal_id: str
    company: str
    official_job_id: str
    job_url: str
    started_at: str
    finished_at: str
    fields_filled: list[str] = field(default_factory=list)
    submit_executed: bool = False
    receipt_reference: str | None = None
    status_recorded: str = "draft"
    screenshots: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "portal_id": self.portal_id,
            "company": self.company,
            "official_job_id": self.official_job_id,
            "job_url": self.job_url,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "fields_filled": self.fields_filled,
            "submit_executed": self.submit_executed,
            "receipt_reference": self.receipt_reference,
            "status_recorded": self.status_recorded,
            "screenshots": self.screenshots,
            "errors": self.errors,
        }


def load_apply_answers(workspace: Path) -> dict[str, Any]:
    path = workspace / "profile" / "apply_answers.yaml"
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _record_application_ledger(workspace: Path, report: ApplyReport) -> None:
    ledger_path = workspace / "data" / "applications.json"
    existing: list[dict[str, Any]] = (
        json.loads(ledger_path.read_text(encoding="utf-8")) if ledger_path.exists() else []
    )
    entry: dict[str, Any] = {
        "company": report.company,
        "portal_id": report.portal_id,
        "official_job_id": report.official_job_id,
        "url": report.job_url,
        "status": report.status_recorded,
        "updated_on": date.today().isoformat(),
    }
    if report.status_recorded == "submitted":
        entry["submitted_on"] = date.today().isoformat()
        entry["receipt_reference"] = report.receipt_reference
    # Dedupe by (company, official_job_id)
    updated = [
        row
        for row in existing
        if not (row.get("company") == report.company and row.get("official_job_id") == report.official_job_id)
    ]
    updated.append(entry)
    ledger_path.write_text(json.dumps(updated, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run_pre_submit_apply(
    workspace: Path,
    packet: PortalPacket,
    adapter: PortalAdapter,
    *,
    job_url: str,
    official_job_id: str,
    headless: bool = False,
    confirm_submit: bool = False,
    cdp_url: str | None = None,
    browser_channel: str | None = "chrome",
    submit_prompt_fn: Callable[[str], bool] | None = None,
    login_prompt_fn: Callable[[str], None] | None = None,
) -> ApplyReport:
    """Fill a specific job application form and pause strictly before submit unless explicitly confirmed."""
    from playwright.sync_api import sync_playwright

    started_at = datetime.now().isoformat(timespec="seconds")
    report = ApplyReport(
        portal_id=adapter.portal_id,
        company=adapter.company,
        official_job_id=official_job_id,
        job_url=job_url,
        started_at=started_at,
        finished_at=started_at,
    )
    answers = load_apply_answers(workspace)

    screenshots_dir = workspace / "private" / "screenshots"
    screenshots_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    profile_dir = workspace / "private" / "browser_profile" / adapter.portal_id
    profile_dir.mkdir(parents=True, exist_ok=True, mode=0o700)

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
            page.goto(job_url, wait_until="domcontentloaded")
            if login_prompt_fn is not None and not headless:
                login_prompt_fn(
                    f"[{adapter.portal_id}] Confirm login on {job_url} and press Enter to fill form..."
                )

            apply_spec = adapter.apply
            if apply_spec:
                if apply_spec.attachment:
                    loc = page.locator(apply_spec.attachment.selector).first
                    if loc.count() > 0 and _fill_locator(loc, packet.source_pdf, apply_spec.attachment):
                        report.fields_filled.append("attachment")

                merged_values = {
                    "name": packet.contact.name,
                    "mobile": packet.contact.mobile,
                    "email": packet.contact.email,
                    **{k: str(v) for k, v in answers.items() if v is not None},
                }
                for key, spec in apply_spec.answers.items():
                    if key in merged_values and merged_values[key]:
                        loc = page.locator(spec.selector).first
                        if loc.count() > 0 and _fill_locator(loc, merged_values[key], spec):
                            report.fields_filled.append(key)

            pre_shot = str(screenshots_dir / f"{adapter.portal_id}_{official_job_id}_pre_submit.png")
            page.screenshot(path=pre_shot, full_page=True)
            report.screenshots.append(pre_shot)

            # Strict Pre-Submit Human Gate
            should_submit = confirm_submit
            if not confirm_submit and submit_prompt_fn is not None:
                should_submit = submit_prompt_fn(
                    f"[{adapter.portal_id}] Form filled for {official_job_id}. Click final Submit? [y/N]: "
                )

            if should_submit and apply_spec and apply_spec.submit_button:
                btn = page.locator(apply_spec.submit_button.selector).first
                if btn.count() > 0:
                    btn.click()
                    page.wait_for_load_state("networkidle")
                    report.submit_executed = True
                    post_shot = str(screenshots_dir / f"{adapter.portal_id}_{official_job_id}_post_submit.png")
                    page.screenshot(path=post_shot, full_page=True)
                    report.screenshots.append(post_shot)

                    if apply_spec.receipt_selector:
                        rec_loc = page.locator(apply_spec.receipt_selector).first
                        if rec_loc.count() > 0:
                            receipt_text = " ".join(rec_loc.inner_text().split())
                            if receipt_text:
                                report.receipt_reference = receipt_text
                                report.status_recorded = "submitted"
        except Exception as exc:
            report.errors.append(str(exc))
        finally:
            if browser is not None:
                page.close()
            else:
                context.close()

    _record_application_ledger(workspace, report)
    report.finished_at = datetime.now().isoformat(timespec="seconds")
    out_report = workspace / "private" / f"{adapter.portal_id}_{official_job_id}_apply_report.json"
    out_report.write_text(json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(out_report, 0o600)
    return report
