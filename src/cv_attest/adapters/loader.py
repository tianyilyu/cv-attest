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


def load_adapter_data(portal_id: str, workspace: Path | None = None) -> dict[str, Any]:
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
            return _load_structured(path)
    raise FileNotFoundError(f"Portal adapter '{portal_id}' not found in workspace or built-in adapters.")


def load_adapter(portal_id: str, workspace: Path | None = None) -> PortalAdapter:
    return PortalAdapter.model_validate(load_adapter_data(portal_id, workspace))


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
    warnings: list[str] = []

    def check_limit(label: str, text: str, limit: int | None) -> None:
        if limit is not None and len(text) > limit:
            warnings.append(f"{label} length {len(text)} exceeds max_chars={limit}.")

    sections: dict[str, list[dict[str, Any]]] = {}
    for name in ("employment", "projects"):
        section_spec = getattr(adapter, name)
        description_spec = section_spec.description if section_spec else None
        limit = description_spec.max_chars if description_spec else None
        variant_map = section_spec.variant_map if section_spec else {}
        rows = []
        for index, entry in enumerate(getattr(packet, name)):
            variant = variant_map.get(entry.id)
            text = entry.variants.get(variant, entry.description) if variant else entry.description
            if section_spec:
                check_limit(f"{name}[{index}].description", text, limit)
            rows.append({
                **entry.model_dump(),
                "index": index,
                "variant_used": variant or "default",
                "description": text,
                "characters": len(text),
                "max_chars": limit,
            })
        sections[name] = rows

    self_eval_variant = "full" if "full" in packet.summary_variants else next(iter(packet.summary_variants), None)
    self_eval_text = packet.summary_variants.get(self_eval_variant, "")
    for name, text in (("self_evaluation", self_eval_text), ("skills", packet.skills)):
        spec = getattr(adapter, name)
        if spec:
            check_limit(name, text, spec.max_chars)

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
            "education": [{**entry.model_dump(), "index": i} for i, entry in enumerate(packet.education)],
            **sections,
            "self_evaluation": {
                "variant": self_eval_variant,
                "text": self_eval_text,
                "characters": len(self_eval_text),
            },
            "skills": {"text": packet.skills, "characters": len(packet.skills)},
            "attachment": packet.attachment.model_dump(),
        },
        "hazards": [h.model_dump() for h in adapter.hazards],
        "safety_rules": adapter.safety_rules,
        "warnings": warnings,
        "errors": list(warnings),
        "steps": [
            "Open profile view URL and capture baseline; inspect configured hazards.",
            "Upload attachment and dismiss parsing before filling." if adapter.upload_before_fill
            else "Fill existing records by index before uploading the attachment.",
            "Fill contact, education, employment, projects, self-evaluation, and skills.",
            "Require successful required fields and valid length budgets before saving.",
            "Request human save confirmation; run configured section and global saves.",
            "Reload view/edit routes and verify persisted values and fresh timestamps.",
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
