"""Portal adapter loader and field-level update plan builder."""

from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from cv_attest.models import PortalAdapter, PortalPacket

PACKAGE_ADAPTERS_DIR = Path(__file__).resolve().parents[1] / "builtin_adapters"
REPO_ADAPTERS_DIR = Path(__file__).resolve().parents[3] / "adapters"


def _load_structured(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    if path.suffix in {".yaml", ".yml"}:
        return yaml.safe_load(text)
    return json.loads(text)


def _builtin_dirs() -> list[Path]:
    dirs: list[Path] = []
    for candidate in (PACKAGE_ADAPTERS_DIR, REPO_ADAPTERS_DIR):
        if candidate.exists() and candidate not in dirs:
            dirs.append(candidate)
    return dirs


def load_adapter(portal_id: str, workspace: Path | None = None) -> PortalAdapter:
    """Load an adapter by portal_id, preferring workspace overrides over built-in templates."""
    candidates: list[Path] = []
    if workspace is not None:
        ws_dir = workspace / "portal_adapters"
        candidates.extend([ws_dir / f"{portal_id}.yaml", ws_dir / f"{portal_id}.yml", ws_dir / f"{portal_id}.json"])
    for builtin_dir in reversed(_builtin_dirs()):
        candidates.extend(
            [
                builtin_dir / f"{portal_id}.yaml",
                builtin_dir / f"{portal_id}.yml",
                builtin_dir / f"{portal_id}.json",
            ]
        )
    for path in candidates:
        if path.exists():
            return PortalAdapter.model_validate(_load_structured(path))
    raise FileNotFoundError(f"Portal adapter '{portal_id}' not found in workspace or built-in adapters.")


def list_adapters(workspace: Path | None = None) -> list[PortalAdapter]:
    """List unique adapters available for a workspace (workspace overrides built-in)."""
    seen: dict[str, PortalAdapter] = {}
    dirs: list[Path] = _builtin_dirs()
    if workspace is not None and (workspace / "portal_adapters").exists():
        dirs.append(workspace / "portal_adapters")
    for directory in dirs:
        for path in sorted(directory.iterdir()):
            if path.suffix in {".yaml", ".yml", ".json"}:
                adapter = PortalAdapter.model_validate(_load_structured(path))
                seen[adapter.portal_id] = adapter
    return list(seen.values())


def build_update_plan(
    workspace: Path,
    packet: PortalPacket,
    adapter: PortalAdapter,
    *,
    write_output: bool = True,
) -> dict[str, Any]:
    """Generate a reviewable, zero-network field-level sync plan for a target portal."""
    planned_employment = []
    warnings: list[str] = []

    max_desc_chars = adapter.employment.description.max_chars if adapter.employment else None
    variant_map = adapter.employment.variant_map if adapter.employment else {}

    for idx, emp in enumerate(packet.employment):
        chosen_variant = variant_map.get(emp.id)
        text = emp.variants.get(chosen_variant, emp.description) if chosen_variant else emp.description
        if max_desc_chars and len(text) > max_desc_chars:
            warnings.append(
                f"Employment '{emp.id}' length {len(text)} exceeds max_chars={max_desc_chars}."
            )
        planned_employment.append(
            {
                "index": idx,
                "id": emp.id,
                "company": emp.company,
                "title": emp.title,
                "start_month": emp.start_month,
                "end_month": emp.end_month,
                "exact_start_date": emp.exact_start_date,
                "exact_end_date": emp.exact_end_date,
                "variant_used": chosen_variant or "default",
                "description": text,
                "characters": len(text),
                "max_chars": max_desc_chars,
            }
        )

    self_eval_variant = "full" if "full" in packet.summary_variants else next(iter(packet.summary_variants), None)
    self_eval_text = packet.summary_variants.get(self_eval_variant, "") if self_eval_variant else ""
    if adapter.self_evaluation and adapter.self_evaluation.max_chars and len(self_eval_text) > adapter.self_evaluation.max_chars:
        warnings.append(
            f"self_evaluation length {len(self_eval_text)} exceeds max_chars={adapter.self_evaluation.max_chars}."
        )

    plan = {
        "generated_on": date.today().isoformat(),
        "portal_id": adapter.portal_id,
        "company": adapter.company,
        "ats_family": adapter.ats_family,
        "adapter_status": adapter.adapter_status,
        "scope": adapter.scope,
        "application_actions_enabled": adapter.application_actions_enabled,
        "source_pdf": packet.source_pdf,
        "source_sha256": packet.source_sha256,
        "tex_sha256": packet.tex_sha256,
        "fields": {
            "contact": packet.contact.model_dump(),
            "employment": planned_employment,
            "self_evaluation": {
                "variant": self_eval_variant,
                "text": self_eval_text,
                "characters": len(self_eval_text),
            },
            "skills": {
                "text": packet.skills,
                "characters": len(packet.skills),
            },
            "attachment": packet.attachment.model_dump(),
        },
        "hazards": [h.model_dump() for h in adapter.hazards],
        "safety_rules": adapter.safety_rules,
        "warnings": warnings,
        "steps": [
            "1. Open profile view URL and capture pre-update baseline.",
            "2. Navigate to profile edit page and verify hazard controls (e.g. parseResume) are untouched.",
            "3. Update existing employment entries by index and self-evaluation without creating duplicates.",
            "4. Upload authoritative source PDF without clicking parse-and-overwrite.",
            "5. Require human visual confirmation before saving.",
            "6. Reload profile view URL and execute automated readback assertions.",
        ],
    }

    if write_output:
        private_dir = workspace / "private"
        private_dir.mkdir(exist_ok=True, mode=0o700)
        os.chmod(private_dir, 0o700)
        out = private_dir / f"{adapter.portal_id}_update_plan.json"
        out.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.chmod(out, 0o600)

    return plan
