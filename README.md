# cv-attest

[English](README.md) | [简体中文](README_ZH.md)

Source-pinned ATS profile synchronization and application preparation with deterministic filling, explicit save/submit gates, and persisted readback evidence. Python 3.10+; MIT licensed.

The repository contains synthetic fixtures and public portal mechanics. Keep personal facts, resumes, referral links, credentials, and browser artifacts in a separate private workspace.

## Install and initialize

~~~bash
python -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"
.venv/bin/playwright install chromium
.venv/bin/cv-attest init ../career_workspace
~~~

The scaffold contains template facts, preferences, tracking ledgers, and a dashboard template. Configure PDF/optional TeX paths and SHA-256 digests in profile/resume_source.json, then review profile/facts.yaml. Source paths and checksums remain placeholders until configured. Education, employment, projects, summary variants, and skills come from these pinned facts.

~~~bash
cv-attest --workspace ../career_workspace lint
cv-attest --workspace ../career_workspace packet
cv-attest --workspace ../career_workspace validate
cv-attest --workspace ../career_workspace plan bytedance_campus
cv-attest --workspace ../career_workspace sync bytedance_campus
cv-attest --workspace ../career_workspace dashboard
~~~

Lint checks fingerprints, dates, numeric grounding, forbidden phrases, and selected text budgets. Adapter length violations are warnings during general lint and planning; plans contain both warnings and blocking errors. Strict target-specific validation blocks sync before browser launch. Select a grounded shorter variant in a workspace adapter to resolve overflow. The validate command checks preferences and opportunity/application/portal records offline. Dashboard generation validates those records and escapes embedded JSON and displayed strings.

## Inspect and draft adapters

~~~bash
cv-attest --workspace ../career_workspace inspect example_portal \
  --url "https://jobs.example.invalid/profile/edit" --mode sync
cv-attest --workspace ../career_workspace adapter generate example_portal \
  --schema ../career_workspace/private/forms/example_portal.json
cv-attest --workspace ../career_workspace adapter validate example_portal \
  --schema ../career_workspace/private/forms/example_portal.json --strict
~~~

Inspect opens a persistent profile under private/browser_profile/<portal_id> and pauses for login in interactive mode. It supports --headless, --cdp-url, --mode sync|apply, and --out. A single DOM evaluation extracts visible field structure, hidden file inputs, labels, selectors, match counts, options, buttons, sections, and a SHA-256 structural fingerprint. It excludes prefilled field values. Default JSON output is private/forms/<portal_id>.json with mode 0600.

Adapter generation writes portal_adapters/<portal_id>.yaml by default and accepts --out and --mode. Drafts have adapter_status: unverified; apply drafts keep application actions disabled. Review unmapped fields, field limits, save/submit selectors, receipt selectors, hazards, and readback checks. Adapter validation rejects unsupported keys, requires checks for readback_verified, and reports missing or ambiguous selectors against an optional probe. --strict makes selector warnings errors.

## Sync outcomes and widgets

Widgets support text, textarea, React native setters with input/change/blur events, month inputs/ranges, exact dates, native/custom dropdowns, checkboxes, and file uploads. Existing education, employment, and project records are updated by index. Exact dates require source facts that supply an exact day. A missing or failed required field blocks saving.

Set upload_before_fill: true for portals that parse uploads into fields. The runner uploads first and waits up to 1500 ms for parse_dismiss_selector. Configure destructive controls as never_click hazards; aliases and nested targets are checked before mutations. Requested saves require save_button and/or section_save_buttons. Section saves run in YAML order, followed by the global save.

Readback checks select route: view|edit and value_source: inner_text|input_value. The selected route is reloaded after saving. Modes are exact, contains, regex_nonempty, timestamp_after, and count_at_least. Timestamp checks parse date/time strings and compare against the run start truncated to the minute. Count checks compare selector matches with a packet section count. Paths include contact.*, education[i].*, employment[i].*, projects[i].*, self_evaluation.text, skills.text, attachment.filename, section .count, and run_started_at.

Reports use verified, incomplete, or blocked. Verified requires an executed save, passing configured readback, zero errors, and no skipped required fields. Read-only adapters block sync before browser launch. CLI exit 0 requires verified save evidence or an explicit interactive save decline with zero errors and no skipped required fields. Headless sync without --auto-save stays incomplete and exits 1.

## Apply gates and ledger

Create a reviewed workspace adapter for each application portal:

~~~bash
cv-attest --workspace ../career_workspace inspect example_apply \
  --url "https://jobs.example.invalid/#/job/synthetic-job" --mode apply
cv-attest --workspace ../career_workspace adapter generate example_apply --mode apply \
  --schema ../career_workspace/private/forms/example_apply.json
# Review selectors, configure receipt_selector, and explicitly enable the apply gates.
cv-attest --workspace ../career_workspace apply example_apply \
  --job-url "https://jobs.example.invalid/#/job/synthetic-job" --job-id synthetic-job --program routine
~~~

Apply requires scope: maintenance_and_apply, application_actions_enabled: true, and an apply spec. Final submission also requires application_submission_enabled: true in profile/preferences.json. Initialized workspaces set this preference to false; minimal existing workspaces that omit it retain a true default. --confirm-submit explicitly requests submission; interactive runs can confirm at the prompt. Required fields, submit controls, and submission preferences are checked before clicking.

Apply answers support flat dictionaries, shared common answers, and routine/summer dictionaries selected by --program. A submitted result requires a fresh, visible, nonempty receipt differing from its pre-submit text. A click without that evidence records submission_unknown and exits 1. Submitted/unresolved jobs and interview/offer stages block repeat submission unless --allow-repeat-submission is explicitly set.

Data/applications.json retains an append-only attempts list per (company, official_job_id). Subsequent drafts preserve submitted, unresolved, interview, and offer statuses and receipt/history metadata. Reports, screenshots, and profiles stay under private/.

## Adapters and verification

Built-ins cover ByteDance, MiniMax, Tencent, Alibaba, Baidu, DeepSeek, Xiaohongshu, and a MokaHR template. Review selectors and status metadata against the current authenticated form. The deepseek and xiaohongshu adapters are read-only and block sync mutations and apply. Keep adapters/*.yaml byte-identical to src/cv_attest/builtin_adapters/*.yaml. See [docs/ADAPTERS.md](docs/ADAPTERS.md).

~~~bash
.venv/bin/python -m pytest -q -m "not local_http"
.venv/bin/python -m pytest -q -m local_http
.venv/bin/python -m compileall -q src tests
.venv/bin/cv-attest --help
~~~

The first suite runs offline unit and scaffold tests. The second uses local HTTP mock portals and Playwright Chromium; it requires localhost bind/connect and browser process permissions. Fixtures contain synthetic data only. Tests retain HTTP failures when the environment denies those operations.
