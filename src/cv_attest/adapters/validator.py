"""Offline adapter schema and observed-selector validation."""

from __future__ import annotations

from typing import Any

import yaml
from pydantic import ValidationError

from cv_attest.form_probe import probe_fingerprint
from cv_attest.models import LintIssue, LintReport, PortalAdapter


def validate_adapter_against_schema(
    adapter: PortalAdapter | dict[str, Any] | str,
    schema_dict: dict[str, Any] | None = None,
    *,
    strict: bool = False,
) -> LintReport:
    issues: list[LintIssue] = []
    raw = yaml.safe_load(adapter) if isinstance(adapter, str) else adapter
    if isinstance(raw, PortalAdapter):
        raw = raw.model_dump()
    try:
        parsed = PortalAdapter.model_validate(raw)
    except ValidationError as exc:
        for error in exc.errors():
            issues.append(LintIssue(
                severity="error", rule="adapter_schema", location=".".join(map(str, error["loc"])),
                message=error["msg"],
            ))
        return LintReport(passed=False, error_count=len(issues), warning_count=0, issues=issues)
    if parsed.adapter_status == "readback_verified" and not parsed.readback_checks:
        issues.append(LintIssue(severity="error", rule="missing_readback", location="readback_checks",
                                message="readback_verified requires readback_checks."))
    if parsed.fingerprint_policy == "block" and parsed.form_fingerprint is None:
        issues.append(LintIssue(severity="error", rule="missing_form_fingerprint", location="form_fingerprint",
                                message="fingerprint_policy: block requires a form_fingerprint."))
    if schema_dict is not None:
        try:
            observed_fingerprint = probe_fingerprint(schema_dict)
        except ValueError as exc:
            issues.append(LintIssue(severity="error", rule="invalid_probe", location="schema", message=str(exc)))
            observed_fingerprint = None
        if parsed.form_fingerprint and observed_fingerprint and parsed.form_fingerprint != observed_fingerprint:
            blocking = parsed.fingerprint_policy == "block" or (
                parsed.fingerprint_policy == "auto" and schema_dict.get("mode", "sync") == "sync"
            )
            severity = "error" if strict or blocking else "warning"
            issues.append(LintIssue(
                severity=severity, rule="form_fingerprint_mismatch", location="form_fingerprint",
                message="The saved adapter fingerprint does not match the supplied form probe.",
            ))
        observed: dict[str, int] = {}
        for group in ("fields", "buttons", "sections"):
            for item in schema_dict.get(group, []):
                observed[item["candidate_selector"]] = item.get("match_count", 1)

        def check_selectors(value: Any, path: str) -> None:
            if isinstance(value, dict):
                for key, child in value.items():
                    location = f"{path}.{key}" if path else key
                    if isinstance(child, str) and (key == "selector" or key.endswith("_selector")):
                        count = observed.get(child, 0)
                        if count != 1:
                            issues.append(LintIssue(
                                severity="error" if strict else "warning",
                                rule="missing_selector" if count == 0 else "multiple_matches",
                                location=location,
                                message=f"Selector {child!r} has {count} observed matches.",
                            ))
                    else:
                        check_selectors(child, location)
            elif isinstance(value, list):
                for index, child in enumerate(value):
                    check_selectors(child, f"{path}[{index}]")

        check_selectors(parsed.model_dump(), "")
    errors = sum(issue.severity == "error" for issue in issues)
    return LintReport(passed=errors == 0, error_count=errors, warning_count=len(issues) - errors, issues=issues)
