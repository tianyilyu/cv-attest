"""Deterministic fact-grounding and boundary guardrails for derived CV text."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Iterable

from cv_attest.facts.loader import (
    extract_pdf_facts,
    load_facts,
    load_resume_source,
    parse_field_bank_sections,
    strip_latex_to_text,
    verify_source_fingerprints,
)
from cv_attest.models import FactsConfig, LintIssue, LintReport, PortalAdapter

# Matches numeric tokens with optional sign and common Chinese/English quantity markers.
NUMERIC_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_.-])([+-]?\d[\d,]*(?:\.\d+)?(?:\s*(?:[%％+＋]|余|多|万|亿|千|T|B|M|K|GB|G|ms|x|X|倍))?)"
)


def normalize_numeric_token(token: str) -> str:
    """Normalize punctuation and whitespace in numeric tokens while preserving suffixes like + vs 余."""
    t = token.strip()
    t = t.replace(",", "").replace("％", "%").replace("＋", "+")
    t = re.sub(r"\s+", "", t)
    return t


def extract_numeric_tokens(text: str) -> set[str]:
    tokens: set[str] = set()
    for match in NUMERIC_TOKEN_RE.finditer(text):
        norm = normalize_numeric_token(match.group(1))
        if norm:
            tokens.add(norm)
    return tokens


def _expand_allowed_tokens(ground_truth_text: str, facts: FactsConfig) -> set[str]:
    allowed = extract_numeric_tokens(ground_truth_text)
    for tok in list(allowed):
        bare = re.match(r"^([+-]?\d+(?:\.\d+)?)", tok)
        if bare:
            allowed.add(bare.group(1))
            if bare.group(1).startswith(("+", "-")):
                allowed.add(bare.group(1)[1:])
    for edu in facts.education:
        allowed |= extract_numeric_tokens(f"{edu.start_month} {edu.end_month}")
    for emp in facts.employment:
        allowed |= extract_numeric_tokens(f"{emp.start_month} {emp.end_month}")
    for project in facts.projects:
        allowed |= extract_numeric_tokens(f"{project.start_month} {project.end_month}")
    for extra in facts.guardrails.allowed_extra_numbers:
        allowed.add(normalize_numeric_token(extra))
    for src, eqs in facts.guardrails.numeric_equivalents.items():
        if normalize_numeric_token(src) in allowed:
            for eq in eqs:
                allowed.add(normalize_numeric_token(eq))
    return allowed


def _check_text_block(
    *,
    location: str,
    text: str,
    allowed_numbers: set[str],
    forbidden_phrases: Iterable[str],
    enforce_numbers: bool,
) -> list[LintIssue]:
    issues: list[LintIssue] = []
    if enforce_numbers:
        found = extract_numeric_tokens(text)
        for tok in sorted(found):
            if tok not in allowed_numbers:
                issues.append(
                    LintIssue(
                        severity="error",
                        rule="ungrounded_number",
                        location=location,
                        token=tok,
                        message=(
                            f"Numeric expression '{tok}' in {location} was not found verbatim in "
                            "authoritative TeX/PDF ground truth or allowed_extra_numbers."
                        ),
                    )
                )
    for phrase in forbidden_phrases:
        if phrase and phrase in text:
            issues.append(
                LintIssue(
                    severity="error",
                    rule="forbidden_phrase",
                    location=location,
                    token=phrase,
                    message=f"Forbidden boundary phrase '{phrase}' detected in {location}.",
                )
            )
    return issues


def run_guardrails(
    workspace: Path,
    adapters: list[PortalAdapter] | None = None,
    *,
    strict_adapter_limits: bool = False,
) -> LintReport:
    """Run fact-grounding, date consistency, field_bank checks, and portal length limits."""
    source = load_resume_source(workspace)
    facts = load_facts(workspace)
    pinned = verify_source_fingerprints(workspace, source)

    pdf_info = extract_pdf_facts(Path(pinned["pdf_path"]))
    ground_truth_parts = [pdf_info["text"]]
    if "tex_path" in pinned:
        tex_raw = Path(pinned["tex_path"]).read_text(encoding="utf-8")
        ground_truth_parts.append(strip_latex_to_text(tex_raw))
    ground_truth = "\n".join(ground_truth_parts)

    allowed_numbers = _expand_allowed_tokens(ground_truth, facts)
    enforce_numbers = facts.guardrails.enforce_tex_grounding
    global_forbidden = facts.guardrails.global_forbidden_phrases

    issues: list[LintIssue] = []

    for section in ("education", "employment", "projects"):
        for index, entry in enumerate(getattr(facts, section)):
            location = f"{section}[{index}]"
            valid_months = True
            for key in ("start_month", "end_month"):
                value = getattr(entry, key)
                try:
                    if not re.fullmatch(r"\d{4}-\d{2}", value):
                        raise ValueError(value)
                    date.fromisoformat(value + "-01")
                except ValueError:
                    valid_months = False
                    issues.append(LintIssue(
                        severity="error", rule="date_consistency", location=f"{location}.{key}",
                        token=value, message=f"Invalid YYYY-MM date: {value}.",
                    ))
            if valid_months and entry.start_month > entry.end_month:
                issues.append(LintIssue(
                    severity="error", rule="date_consistency", location=location,
                    message="start_month exceeds end_month.",
                ))

    for index, education in enumerate(facts.education):
        for key in ("school", "faculty", "major", "degree", "status", "highlights", "start_month", "end_month"):
            issues.extend(_check_text_block(
                location=f"education[{index}].{key}", text=getattr(education, key) or "",
                allowed_numbers=allowed_numbers,
                forbidden_phrases=[*global_forbidden, *education.forbidden_phrases],
                enforce_numbers=enforce_numbers,
            ))

    for project in facts.projects:
        blocks = [(key, getattr(project, key) or "") for key in ("name", "role", "start_month", "end_month")]
        for key, text in [*blocks, *project.variants.items()]:
            issues.extend(_check_text_block(
                location=f"projects.{project.id}.{key}", text=text,
                allowed_numbers=allowed_numbers,
                forbidden_phrases=[*global_forbidden, *project.forbidden_phrases],
                enforce_numbers=enforce_numbers,
            ))

    for variant_name, text in facts.summary_variants.items():
        issues.extend(
            _check_text_block(
                location=f"summary_variants.{variant_name}",
                text=text,
                allowed_numbers=allowed_numbers,
                forbidden_phrases=global_forbidden,
                enforce_numbers=enforce_numbers,
            )
        )

    for emp in facts.employment:
        if emp.exact_start_date and not emp.exact_start_date.startswith(emp.start_month):
            issues.append(
                LintIssue(
                    severity="error",
                    rule="date_consistency",
                    location=f"employment.{emp.id}.exact_start_date",
                    token=emp.exact_start_date,
                    message=f"exact_start_date '{emp.exact_start_date}' does not match start_month '{emp.start_month}'.",
                )
            )
        if emp.exact_end_date and not emp.exact_end_date.startswith(emp.end_month):
            issues.append(
                LintIssue(
                    severity="error",
                    rule="date_consistency",
                    location=f"employment.{emp.id}.exact_end_date",
                    token=emp.exact_end_date,
                    message=f"exact_end_date '{emp.exact_end_date}' does not match end_month '{emp.end_month}'.",
                )
            )
        combined_forbidden = list(dict.fromkeys([*global_forbidden, *emp.forbidden_phrases]))
        for variant_name, text in emp.variants.items():
            issues.extend(
                _check_text_block(
                    location=f"employment.{emp.id}.{variant_name}",
                    text=text,
                    allowed_numbers=allowed_numbers,
                    forbidden_phrases=combined_forbidden,
                    enforce_numbers=enforce_numbers,
                )
            )

    if facts.skills:
        issues.extend(
            _check_text_block(
                location="skills",
                text=facts.skills,
                allowed_numbers=allowed_numbers,
                forbidden_phrases=global_forbidden,
                enforce_numbers=enforce_numbers,
            )
        )

    # Also lint narrative sections of profile/field_bank.md if present so it cannot drift from facts.yaml
    field_bank_path = workspace / "profile" / "field_bank.md"
    if field_bank_path.exists():
        sections = parse_field_bank_sections(field_bank_path.read_text(encoding="utf-8"))
        for title, body in sections.items():
            if title in {"结构化字段与未知项", "使用规则"}:
                continue
            issues.extend(
                _check_text_block(
                    location=f"field_bank.{title}",
                    text=body,
                    allowed_numbers=allowed_numbers,
                    forbidden_phrases=global_forbidden,
                    enforce_numbers=enforce_numbers,
                )
            )

    for adapter in adapters or []:
        selected: list[tuple[str, str, int | None]] = []
        summary_variant = "full" if "full" in facts.summary_variants else next(iter(facts.summary_variants), "")
        for name, text in (("self_evaluation", facts.summary_variants.get(summary_variant, "")), ("skills", facts.skills)):
            spec = getattr(adapter, name)
            if spec:
                selected.append((name, text, spec.max_chars))
        for name in ("employment", "projects"):
            spec = getattr(adapter, name)
            if spec and spec.description:
                for entry in getattr(facts, name):
                    default = entry.variants.get(entry.default_variant) or next(iter(entry.variants.values()), "")
                    variant = spec.variant_map.get(entry.id)
                    text = entry.variants.get(variant, default) if variant else default
                    selected.append((f"{name}.{entry.id}.description", text, spec.description.max_chars))
        for location, text, limit in selected:
            if limit is not None and len(text) > limit:
                issues.append(LintIssue(
                    severity="error" if strict_adapter_limits else "warning",
                    rule="length_exceeds_adapter_limit",
                    location=f"{adapter.portal_id}.{location}",
                    message=f"Length {len(text)} exceeds adapter max_chars={limit}.",
                ))

    error_count = sum(1 for item in issues if item.severity == "error")
    warning_count = sum(1 for item in issues if item.severity == "warning")
    return LintReport(
        passed=error_count == 0,
        error_count=error_count,
        warning_count=warning_count,
        issues=issues,
        extra={
            "pdf_sha256": pinned["pdf_sha256"],
            "tex_sha256": pinned.get("tex_sha256"),
        },
    )
