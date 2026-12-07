"""Command-line interface for cv-attest."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml

from cv_attest.adapters import build_update_plan, list_adapters, load_adapter
from cv_attest.adapters.generator import generate_adapter_from_schema
from cv_attest.adapters.loader import load_adapter_data
from cv_attest.adapters.validator import validate_adapter_against_schema
from cv_attest.dashboard import build_dashboard
from cv_attest.discovery import validate_workspace_data
from cv_attest.facts import build_portal_packet
from cv_attest.guardrails import run_guardrails
from cv_attest.inspection import inspect_portal
from cv_attest.runner import run_portal_sync, run_pre_submit_apply
from cv_attest.scaffold import init_workspace


def _resolve_workspace(raw: str | None) -> Path:
    return Path(raw).resolve() if raw else Path.cwd().resolve()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cv-attest",
        description="Source-pinned, guardrail-checked, readback-verified ATS profile sync & pre-submit apply.",
    )
    parser.add_argument(
        "--workspace",
        default=".",
        help="Path to the private career workspace directory (default: current directory).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    init_p = sub.add_parser("init", help="Initialize a clean private career workspace template.")
    init_p.add_argument("target_dir", nargs="?", default=".", help="Directory to initialize.")
    init_p.add_argument("--force", action="store_true", help="Allow initializing into a non-empty directory.")

    sub.add_parser("lint", help="Run source fingerprint, numeric grounding, and boundary guardrails.")
    sub.add_parser("packet", help="Verify authoritative fingerprints and generate private/portal_packet.json.")
    sub.add_parser("validate", help="Validate workspace preferences and tracking records offline.")

    inspect_p = sub.add_parser("inspect", help="Probe a compact form schema without field values.")
    inspect_p.add_argument("portal_id")
    inspect_p.add_argument("--url", required=True)
    inspect_p.add_argument("--mode", choices=("sync", "apply"), default="sync")
    inspect_p.add_argument("--cdp-url")
    inspect_p.add_argument("--headless", action="store_true")
    inspect_p.add_argument("--out", type=Path)

    adapter_p = sub.add_parser("adapter", help="Generate or validate a portal adapter offline.")
    adapter_sub = adapter_p.add_subparsers(dest="adapter_command", required=True)
    generate_p = adapter_sub.add_parser("generate", help="Generate an unverified adapter from a form schema.")
    generate_p.add_argument("portal_id")
    generate_p.add_argument("--schema", required=True, type=Path)
    generate_p.add_argument("--mode", choices=("sync", "apply"), default="sync")
    generate_p.add_argument("--out", type=Path)
    adapter_validate_p = adapter_sub.add_parser("validate", help="Validate an adapter and observed selectors.")
    adapter_validate_p.add_argument("portal_id")
    adapter_validate_p.add_argument("--schema", type=Path)
    adapter_validate_p.add_argument("--strict", action="store_true")

    plan_p = sub.add_parser("plan", help="Generate a reviewable, zero-network portal update diff plan.")
    plan_p.add_argument("portal_id", help="Adapter portal ID (e.g. bytedance_campus).")

    sync_p = sub.add_parser("sync", help="Run Playwright portal sync with human save gate & readback verification.")
    sync_p.add_argument("portal_id", help="Adapter portal ID (e.g. bytedance_campus).")
    sync_p.add_argument("--headless", action="store_true", help="Run browser in headless mode (for mock tests).")
    sync_p.add_argument("--auto-save", action="store_true", help="Click save automatically without prompt.")
    sync_p.add_argument("--cdp-url", default=None, help="Connect to an existing browser over CDP URL.")

    apply_p = sub.add_parser(
        "apply",
        help="Fill a job application form and pause at a mandatory human pre-submit gate.",
    )
    apply_p.add_argument("portal_id", help="Adapter portal ID.")
    apply_p.add_argument("--job-url", required=True, help="Official job URL (preserving #/job/<id> fragments).")
    apply_p.add_argument("--job-id", required=True, help="Official job ID for deduplication and receipt logging.")
    apply_p.add_argument("--headless", action="store_true", help="Run browser in headless mode (for mock tests).")
    apply_p.add_argument(
        "--confirm-submit",
        action="store_true",
        help="Confirm clicking Submit (never set implicitly; logs draft otherwise).",
    )
    apply_p.add_argument("--cdp-url", default=None, help="Connect to an existing browser over CDP URL.")
    apply_p.add_argument("--program", choices=("routine", "summer"), default="routine")
    apply_p.add_argument("--allow-repeat-submission", action="store_true", help="Explicitly allow a repeat submission.")

    sub.add_parser("dashboard", help="Validate workspace data and build offline dashboard.html.")

    args = parser.parse_args(argv)
    workspace = _resolve_workspace(args.workspace)

    if args.command == "init":
        summary = init_workspace(Path(args.target_dir), force=args.force)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    if args.command == "inspect":
        schema = inspect_portal(
            workspace, args.portal_id, url=args.url, mode=args.mode, cdp_url=args.cdp_url,
            headless=args.headless, out=args.out,
            login_prompt_fn=None if args.headless else lambda msg: input(msg),
        )
        print(json.dumps(schema, ensure_ascii=False, indent=2))
        return 0

    if args.command == "adapter":
        schema = json.loads(args.schema.read_text(encoding="utf-8")) if args.schema else None
        if args.adapter_command == "generate":
            adapter = generate_adapter_from_schema(args.portal_id, schema, mode=args.mode)
            target = args.out or workspace / "portal_adapters" / f"{args.portal_id}.yaml"
            target.parent.mkdir(parents=True, exist_ok=True)
            data = adapter.model_dump(exclude_none=True, exclude_defaults=True)
            data["adapter_status"] = "unverified"
            target.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
            print(json.dumps({"output": str(target), "adapter_status": "unverified"}, indent=2))
            return 0
        report = validate_adapter_against_schema(
            load_adapter_data(args.portal_id, workspace), schema, strict=args.strict,
        )
        print(json.dumps(report.model_dump(), ensure_ascii=False, indent=2))
        return 0 if report.passed else 1

    if args.command == "validate":
        validated = validate_workspace_data(workspace)
        print(json.dumps({"validated_opportunities": validated["validated_opportunities"],
                          "applications": len(validated["applications"]), "network_requests": 0}, indent=2))
        return 0

    if args.command == "lint":
        adapters = list_adapters(workspace)
        report = run_guardrails(workspace, adapters=adapters)
        print(json.dumps(report.model_dump(), ensure_ascii=False, indent=2))
        return 0 if report.passed else 1

    if args.command == "packet":
        report = run_guardrails(workspace, adapters=list_adapters(workspace))
        if not report.passed:
            print(json.dumps(report.model_dump(), ensure_ascii=False, indent=2))
            return 1
        packet = build_portal_packet(workspace, write_output=True)
        print(
            json.dumps(
                {
                    "packet": str(workspace / "private" / "portal_packet.json"),
                    "source_sha256": packet.source_sha256,
                    "tex_sha256": packet.tex_sha256,
                    "education_records": len(packet.education),
                    "employment_records": len(packet.employment),
                    "project_records": len(packet.projects),
                    "guardrails": "passed",
                    "network_requests": 0,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if args.command == "plan":
        report = run_guardrails(workspace, adapters=list_adapters(workspace))
        if not report.passed:
            print(json.dumps(report.model_dump(), ensure_ascii=False, indent=2))
            return 1
        packet = build_portal_packet(workspace, write_output=False)
        adapter = load_adapter(args.portal_id, workspace)
        plan = build_update_plan(workspace, packet, adapter, write_output=True)
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return 0

    if args.command == "sync":
        adapter = load_adapter(args.portal_id, workspace)
        report = run_guardrails(workspace, adapters=[adapter], strict_adapter_limits=True)
        if not report.passed:
            print(json.dumps(report.model_dump(), ensure_ascii=False, indent=2))
            return 1
        packet = build_portal_packet(workspace, write_output=True)
        result = run_portal_sync(
            workspace,
            packet,
            adapter,
            headless=args.headless,
            auto_save=args.auto_save,
            cdp_url=args.cdp_url,
            login_prompt_fn=None if args.headless else lambda msg: input(msg),
            save_prompt_fn=None if args.auto_save or args.headless else lambda msg: input(msg).strip().lower() in {"y", "yes"},
        )
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        success = not result.errors and not result.required_fields_skipped and (
            result.outcome == "verified" or not args.auto_save and result.save_declined
        )
        return 0 if success else 1

    if args.command == "apply":
        report = run_guardrails(workspace, adapters=list_adapters(workspace))
        if not report.passed:
            print(json.dumps(report.model_dump(), ensure_ascii=False, indent=2))
            return 1
        packet = build_portal_packet(workspace, write_output=True)
        adapter = load_adapter(args.portal_id, workspace)
        result = run_pre_submit_apply(
            workspace,
            packet,
            adapter,
            job_url=args.job_url,
            official_job_id=args.job_id,
            headless=args.headless,
            confirm_submit=args.confirm_submit,
            program=args.program,
            allow_repeat_submission=args.allow_repeat_submission,
            cdp_url=args.cdp_url,
            login_prompt_fn=None if args.headless else lambda msg: input(msg),
            submit_prompt_fn=None
            if (args.confirm_submit or args.headless)
            else lambda msg: input(msg).strip().lower() in {"y", "yes"},
        )
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        return 0 if not result.errors and result.outcome in {"draft", "submitted"} else 1

    if args.command == "dashboard":
        summary = build_dashboard(workspace)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
