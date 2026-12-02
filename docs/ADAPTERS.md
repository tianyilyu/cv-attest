# Contributing ATS Portal Adapters

`cv-attest` separates **portal mechanics** (selectors, character limits, date widgets, parse-overwrite hazards, readback assertions) from **personal data**.

## Adapter Schema Overview

Place new community adapters under `adapters/<portal_id>.yaml` (strictly PII-free). Key fields:

- `portal_id`: Snake-case unique identifier (e.g. `stepfun_campus`).
- `ats_family`: `feishu_atsx`, `mokahr`, `tencent_join`, or `custom`.
- `adapter_status`: Set `unverified` until inspected on a real logged-in session; `selectors_verified` once DOM selectors and limits are verified; `readback_verified` only after a full save + page reload readback passes.
- `hazards`: Explicit `never_click` selectors for destructive auto-parse buttons (e.g. `[data-test="parseResume"]`, `.tip-btn__w2mhX`, `button:has-text("是，覆盖掉")`).
- `employment`: Container and field rules with `widget` (`react_controlled`, `text_input`, `month_picker`, etc.) and `max_chars`.
- `apply`: Optional per-job application form selectors (`attachment`, `answers`, `submit_button`, `receipt_selector`) for `cv-attest apply`.
- `readback_checks`: Selectors on `profile_view_url` used to verify persisted state after reload.

## Before Opening a PR

1. Remove any personal identifiers, emails, phone numbers, or tenant referral query strings.
2. Add or update a mock HTML fixture test if your adapter introduces a new widget pattern.
3. Run `.venv/bin/pytest -v` and confirm all tests pass.
