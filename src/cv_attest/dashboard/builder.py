"""Static offline dashboard builder that never embeds private account or contact data."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from cv_attest.discovery.validator import validate_workspace_data


def build_dashboard(workspace: Path, *, template_path: Path | None = None) -> dict[str, Any]:
    """Validate workspace records and render dashboard.html without reading private/."""
    validated = validate_workspace_data(workspace)
    tpl = template_path or (workspace / "assets" / "dashboard.template.html")
    template = tpl.read_text(encoding="utf-8")
    if template.count("__PROJECT_DATA__") != 1:
        raise ValueError("dashboard data marker __PROJECT_DATA__ must occur exactly once")

    applications = validated["applications"]
    payload = {
        "preferences": validated["preferences"],
        "dataset": validated["dataset"],
        "sources": validated["sources"],
        "application_count": sum(item["status"] != "draft" for item in applications),
    }
    encoded = (
        json.dumps(payload, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
    target = workspace / "dashboard.html"
    target.write_text(template.replace("__PROJECT_DATA__", encoded), encoding="utf-8")
    return {
        "validated_opportunities": validated["validated_opportunities"],
        "official_detail_samples": sum(
            r["source_tier"] == "official_browser" for r in validated["dataset"]["opportunities"]
        ),
        "applications": len(applications),
        "portals_tracked": len(validated["portals"].get("portals", [])),
        "output": str(target),
        "network_requests": 0,
    }
