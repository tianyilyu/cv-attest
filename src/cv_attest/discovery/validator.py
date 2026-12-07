"""Strict validation and deduplication checks for job opportunities and applications."""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit

DEFAULT_OFFICIAL_DOMAINS = (
    "deepseek.com",
    "mokahr.com",
    "bytedance.com",
    "feishu.cn",
    "minimax.cn",
    "minimax.io",
    "qq.com",
    "tencent.com",
    "alibaba.com",
    "huawei.com",
    "baidu.com",
    "xiaohongshu.com",
    "meituan.com",
    "sensetime.com",
)
TIERS = {"official_browser", "official_text", "official_index", "third_party_lead"}
STATUSES = {"open_observed", "unverified", "closed_confirmed"}
QUALIFICATIONS = {"meets_stated_graduation", "needs_confirmation", "ineligible"}
APPLICATION_STATUSES = {"draft", "submitted", "submission_unknown", "interview", "offer", "rejected", "withdrawn"}


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _iso_day(value: Any, label: str, nullable: bool = False) -> None:
    if value is None and nullable:
        return
    _require(
        isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is not None,
        f"{label}: expected YYYY-MM-DD",
    )
    date.fromisoformat(value)


def _validate_url(
    value: Any,
    label: str,
    *,
    official: bool = False,
    official_domains: tuple[str, ...] = DEFAULT_OFFICIAL_DOMAINS,
):
    _require(isinstance(value, str), f"{label}: URL must be text")
    parsed = urlsplit(value)
    _require(
        parsed.scheme == "https" and bool(parsed.hostname) and not parsed.username and not parsed.password,
        f"{label}: expected public HTTPS URL",
    )
    if official:
        host = parsed.hostname.lower()
        _require(
            any(host == domain or host.endswith("." + domain) for domain in official_domains),
            f"{label}: review official host allowlist: {host}",
        )
    return parsed


def validate_opportunities_data(
    data: dict[str, Any],
    *,
    target_cohort: int | None = None,
    official_domains: tuple[str, ...] = DEFAULT_OFFICIAL_DOMAINS,
) -> list[dict[str, Any]]:
    """Validate opportunities.json schema, Moka fragments, cohort consistency, and source tiers."""
    _iso_day(data.get("checked_on"), "checked_on")
    rows = data.get("opportunities")
    _require(isinstance(rows, list), "opportunities must be a list")
    ids, keys, urls = set(), set(), set()
    for row in rows:
        label = row.get("id", "missing id")
        for key in (
            "id",
            "company",
            "official_job_id",
            "title",
            "type",
            "direction",
            "qualification_evidence",
            "next_action",
        ):
            _require(isinstance(row.get(key), str) and bool(row[key].strip()), f"{label}: missing {key}")
        _require(label not in ids, f"duplicate id: {label}")
        ids.add(label)
        dedupe = (row["company"].casefold(), row["official_job_id"])
        _require(dedupe not in keys, f"duplicate company + official_job_id: {label}")
        keys.add(dedupe)
        _require(row.get("source_tier") in TIERS, f"{label}: unknown source tier")
        parsed = _validate_url(
            row.get("url"),
            label,
            official=row["source_tier"].startswith("official_"),
            official_domains=official_domains,
        )
        _validate_url(
            row.get("entry_url"),
            label + " entry",
            official=True,
            official_domains=official_domains,
        )
        # Preserve job-identifying query params (e.g. Tencent ?postid=...) while ignoring referral codes like ?spread=
        id_query = urlencode(
            sorted(
                (k, v)
                for k, v in parse_qsl(parsed.query)
                if k.lower() in {"postid", "id", "jobid", "positionid", "jobunionid"}
            )
        )
        canonical = (parsed.hostname.lower(), parsed.path.rstrip("/"), id_query, parsed.fragment)
        _require(canonical not in urls, f"duplicate job URL: {label}")
        urls.add(canonical)
        if parsed.hostname.endswith("mokahr.com"):
            _require(
                "/job/" + row["official_job_id"] in parsed.fragment or row["official_job_id"] in parsed.path,
                f"{label}: Moka job ID/fragment missing",
            )
        _require(row.get("status") in STATUSES, f"{label}: unknown status")
        _require(row.get("qualification") in QUALIFICATIONS, f"{label}: unknown qualification")
        _require(row.get("fit") in {"high", "medium", "low"}, f"{label}: invalid fit")
        conversion = row.get("conversion")
        _require(isinstance(conversion, dict), f"{label}: conversion verification record missing")
        _require(
            conversion.get("status") in {"unverified", "confirmed", "not_available"},
            f"{label}: invalid conversion status",
        )
        if target_cohort is not None:
            _require(
                conversion.get("target_graduation_cohort") == target_cohort,
                f"{label}: conversion cohort must equal {target_cohort}",
            )
        months = conversion.get("minimum_months")
        _require(months is None or (isinstance(months, int) and months > 0), f"{label}: invalid minimum_months")
        _require(
            conversion.get("current_three_month_window") in {"unverified", "compatible", "conflict"},
            f"{label}: invalid current_three_month_window",
        )
        _require(
            isinstance(conversion.get("notes"), str) and bool(conversion["notes"].strip()),
            f"{label}: conversion notes missing",
        )
        if conversion.get("evidence_url"):
            _validate_url(conversion["evidence_url"], label + " conversion evidence", official_domains=official_domains)
        if conversion["status"] == "confirmed":
            _require(bool(conversion.get("evidence_url")), f"{label}: confirmed conversion needs evidence URL")
        _require(isinstance(row.get("priority"), int) and row["priority"] > 0, f"{label}: invalid priority")
        for key in ("cities", "match_reasons", "gaps"):
            val = row.get(key)
            _require(
                isinstance(val, list) and len(val) > 0 and all(isinstance(x, str) and x.strip() for x in val),
                f"{label}: invalid {key}",
            )
        for key in ("observed_on", "posted_on", "deadline"):
            _iso_day(row.get(key), label + " " + key, nullable=key != "observed_on")
        _require(row["observed_on"] <= data["checked_on"], f"{label}: observed after dataset checked date")
        if row["posted_on"]:
            _require(row["posted_on"] <= row["observed_on"], f"{label}: posted_on exceeds observed_on")
        if row["status"] == "open_observed":
            _require(
                row["source_tier"] in {"official_browser", "official_text"},
                f"{label}: index or third-party lead cannot establish open status",
            )
    return rows


def validate_workspace_data(workspace: Path) -> dict[str, Any]:
    """Validate preferences, opportunities, company_sources, applications, and portal_maintenance."""
    prefs = json.loads((workspace / "profile" / "preferences.json").read_text(encoding="utf-8"))
    duration = prefs["general_duration_months"]
    current = prefs["current_routine_window"]
    _require(0 < duration["min"] <= duration["max"], "invalid general duration range")
    _require(
        0 < current["planned_months"] <= current["max_months"] <= duration["max"],
        "invalid current internship commitment",
    )
    _require(
        prefs["target_graduation_cohort"] == int(prefs["graduation_month"][:4]),
        "graduation cohort mismatch",
    )

    domains = tuple(prefs.get("official_domains", DEFAULT_OFFICIAL_DOMAINS))
    dataset = json.loads((workspace / "data" / "opportunities.json").read_text(encoding="utf-8"))
    rows = validate_opportunities_data(
        dataset,
        target_cohort=prefs.get("target_graduation_cohort"),
        official_domains=domains,
    )

    sources = json.loads((workspace / "data" / "company_sources.json").read_text(encoding="utf-8"))
    for source in sources["sources"]:
        _validate_url(source["url"], source["company"], official_domains=domains)
        _require(source["coverage"] in {"detail_verified", "pending", "index_only"}, "unknown coverage")

    applications = json.loads((workspace / "data" / "applications.json").read_text(encoding="utf-8"))
    _require(isinstance(applications, list), "applications must be a list")
    for item in applications:
        _require(
            isinstance(item, dict) and item.get("status") in APPLICATION_STATUSES,
            "invalid application status",
        )
        _require(bool(item.get("company")) and bool(item.get("official_job_id")), "application company/id missing")
        if item["status"] == "submitted":
            _iso_day(item.get("submitted_on"), "submission date")
            _require(bool(item.get("receipt_reference")), "submitted status needs receipt reference")

    portals_path = workspace / "data" / "portal_maintenance.json"
    portals = json.loads(portals_path.read_text(encoding="utf-8")) if portals_path.exists() else {"portals": []}
    for portal in portals.get("portals", []):
        _require(bool(portal.get("id")) and bool(portal.get("company")), "portal entry missing id/company")
        if portal.get("online_resume_verified") or portal.get("attachment_verified"):
            _require(bool(portal.get("last_checked_on")), f"{portal['id']}: verified portal needs last_checked_on")

    return {
        "preferences": prefs,
        "dataset": dataset,
        "sources": sources,
        "applications": applications,
        "portals": portals,
        "validated_opportunities": len(rows),
    }
