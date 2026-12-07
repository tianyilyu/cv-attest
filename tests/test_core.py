"""Unit tests for facts, guardrails, adapters, discovery validation, and dashboard."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from cv_attest.adapters import build_update_plan, list_adapters, load_adapter
from cv_attest.dashboard import build_dashboard
from cv_attest.discovery import validate_workspace_data
from cv_attest.facts import build_portal_packet, strip_latex_to_text
from cv_attest.guardrails import run_guardrails
from cv_attest.models import PortalAdapter


def test_strip_latex_preserves_numbers():
    raw = r"\item \textbf{2.58T tokens} and \extlink{https://example.com}{50+ 条} \hfill 2026.05"
    plain = strip_latex_to_text(raw)
    assert "2.58T tokens" in plain
    assert "50+ 条" in plain


def test_guardrails_pass_clean_workspace(sample_workspace: Path):
    report = run_guardrails(sample_workspace)
    assert report.passed is True
    assert report.error_count == 0


def test_guardrails_catch_numeric_drift_and_forbidden_phrase(sample_workspace: Path):
    facts_path = sample_workspace / "profile" / "facts.yaml"
    facts = yaml.safe_load(facts_path.read_text(encoding="utf-8"))
    # Introduce exact drift pattern ("50余" vs "50+") and forbidden phrase ("Lead")
    facts["employment"][0]["variants"]["compact"] = "Lead engineer delivering 2.58T tokens and 50余 unit checks."
    facts_path.write_text(yaml.safe_dump(facts, allow_unicode=True), encoding="utf-8")

    report = run_guardrails(sample_workspace)
    assert report.passed is False
    rules = {(issue.rule, issue.token) for issue in report.issues}
    assert ("ungrounded_number", "50余") in rules
    assert ("forbidden_phrase", "Lead") in rules


def test_packet_fails_closed_on_source_pdf_mutation(sample_workspace: Path):
    pdf_path = sample_workspace / "profile" / "synthetic_cv.pdf"
    pdf_path.write_bytes(pdf_path.read_bytes() + b"\n%tampered")
    with pytest.raises(ValueError, match="PDF SHA-256 mismatch"):
        build_portal_packet(sample_workspace, write_output=False)


def test_update_plan_checks_adapter_length_budget(sample_workspace: Path):
    packet = build_portal_packet(sample_workspace, write_output=True)
    adapter = PortalAdapter.model_validate(
        {
            "portal_id": "mock_portal",
            "company": "Mock Corp",
            "site": "mock.local",
            "entry_url": "http://127.0.0.1:8000/",
            "self_evaluation": {"selector": "#eval", "max_chars": 10},
        }
    )
    plan = build_update_plan(sample_workspace, packet, adapter, write_output=True)
    assert any("exceeds max_chars=10" in w for w in plan["warnings"])
    assert (sample_workspace / "private" / "mock_portal_update_plan.json").exists()


def test_discovery_rejects_stripped_moka_fragment(sample_workspace: Path):
    opp_path = sample_workspace / "data" / "opportunities.json"
    data = json.loads(opp_path.read_text(encoding="utf-8"))
    data["opportunities"][0]["url"] = "https://synthetic.mokahr.com/recruitment/example/000000"
    opp_path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="Moka job ID/fragment missing"):
        validate_workspace_data(sample_workspace)


def test_dashboard_never_embeds_private_accounts(sample_workspace: Path):
    summary = build_dashboard(sample_workspace)
    assert summary["validated_opportunities"] == 1
    html = (sample_workspace / "dashboard.html").read_text(encoding="utf-8")
    assert "SHOULD_NEVER_APPEAR_IN_DASHBOARD" not in html
    assert "Synthetic Company" in html


def test_builtin_bytedance_adapter_loads():
    adapter = load_adapter("bytedance_campus")
    assert adapter.portal_id == "bytedance_campus"
    assert adapter.application_actions_enabled is False
    assert any(h.selector == '[data-test="parseResume"]' for h in adapter.hazards)


def test_all_builtin_adapters_validate():
    adapters = list_adapters()
    ids = {a.portal_id for a in adapters}
    assert {
        "bytedance_campus",
        "tencent_campus",
        "minimax_campus",
        "alibaba_campus",
        "baidu_campus",
        "deepseek",
        "xiaohongshu",
        "mokahr_template",
    }.issubset(ids)


def test_repo_adapters_match_packaged_builtin_adapters():
    root = Path(__file__).resolve().parents[1]
    repo_dir = root / "adapters"
    pkg_dir = root / "src" / "cv_attest" / "builtin_adapters"
    repo_files = {p.name: p.read_text(encoding="utf-8") for p in sorted(repo_dir.glob("*.yaml"))}
    pkg_files = {p.name: p.read_text(encoding="utf-8") for p in sorted(pkg_dir.glob("*.yaml"))}
    assert repo_files == pkg_files


def test_guardrails_catch_field_bank_and_exact_date_mismatch(sample_workspace: Path):
    facts_path = sample_workspace / "profile" / "facts.yaml"
    facts = yaml.safe_load(facts_path.read_text(encoding="utf-8"))
    facts["employment"][0]["exact_start_date"] = "2026-06-01"  # contradicts start_month 2026-05
    facts_path.write_text(yaml.safe_dump(facts, allow_unicode=True), encoding="utf-8")

    (sample_workspace / "profile" / "field_bank.md").write_text(
        "## Compact\nDelivered 50余 unit checks.\n", encoding="utf-8"
    )
    report = run_guardrails(sample_workspace)
    assert report.passed is False
    rules = {(i.rule, i.token) for i in report.issues}
    assert ("date_consistency", "2026-06-01") in rules
    assert ("ungrounded_number", "50余") in rules


def test_discovery_keeps_distinct_tencent_postids(sample_workspace: Path):
    opp_path = sample_workspace / "data" / "opportunities.json"
    data = json.loads(opp_path.read_text(encoding="utf-8"))
    base = dict(data["opportunities"][0])
    second = {
        **base,
        "id": "tencent-2",
        "company": "腾讯",
        "official_job_id": "synthetic-post-002",
        "entry_url": "https://join.qq.com/",
        "url": "https://join.qq.com/post_detail.html?postid=synthetic-post-002",
    }
    first = {
        **base,
        "id": "tencent-1",
        "company": "腾讯",
        "official_job_id": "synthetic-post-001",
        "entry_url": "https://join.qq.com/",
        "url": "https://join.qq.com/post_detail.html?postid=synthetic-post-001",
    }
    data["opportunities"] = [first, second]
    opp_path.write_text(json.dumps(data), encoding="utf-8")
    validated = validate_workspace_data(sample_workspace)
    assert validated["validated_opportunities"] == 2


def test_discovery_keeps_distinct_meituan_jobunionids(sample_workspace: Path):
    opp_path = sample_workspace / "data" / "opportunities.json"
    data = json.loads(opp_path.read_text(encoding="utf-8"))
    base = dict(data["opportunities"][0])
    first = {
        **base,
        "id": "meituan-1",
        "company": "美团",
        "official_job_id": "3153872809",
        "entry_url": "https://zhaopin.meituan.com/web/campus",
        "url": "https://zhaopin.meituan.com/web/position/detail?jobUnionId=3153872809&highlightType=campus",
    }
    second = {
        **base,
        "id": "meituan-2",
        "company": "美团",
        "official_job_id": "4723670007",
        "entry_url": "https://zhaopin.meituan.com/web/campus",
        "url": "https://zhaopin.meituan.com/web/position/detail?jobUnionId=4723670007&highlightType=campus",
    }
    data["opportunities"] = [first, second]
    opp_path.write_text(json.dumps(data), encoding="utf-8")
    validated = validate_workspace_data(sample_workspace)
    assert validated["validated_opportunities"] == 2
