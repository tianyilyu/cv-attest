# cv-attest

[English](README.md) · [简体中文](README_ZH.md) · [Adapter guide](docs/ADAPTERS.md) · [Contributing](CONTRIBUTING.md)

[![CI](https://github.com/tianyilyu/cv-attest/actions/workflows/ci.yml/badge.svg)](https://github.com/tianyilyu/cv-attest/actions/workflows/ci.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB)
[![License MIT](https://img.shields.io/badge/license-MIT-287745)](LICENSE)

**Keep your resume consistent across employer career sites.** cv-attest checks the source files you reviewed, prepares a field-by-field plan, fills supported forms and reloads saved profiles to verify what persisted. It runs locally with Python and Playwright. No model or API key is required.

You can check your workspace and review a plan offline. Browser actions use a separate private workspace for your resume, answers, screenshots and history. All 11 bundled adapters ship with application actions disabled.

```mermaid
flowchart LR
    A[Private resume and facts] --> B[Offline checks]
    B --> C[Field plan]
    C --> D[Check form and fill]
    D --> E[Confirm save]
    E --> F[Reload and compare]
    D --> G[Review application]
    G --> H[Confirm submission]
    H --> I[Check receipt and log attempt]
```

## Start offline

From the repository root in a POSIX shell, use Python 3.10 or later. Pick a new workspace directory outside the checkout.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e .
WS=../career_workspace
cv-attest init "$WS"
cv-attest --workspace "$WS" validate
cv-attest --workspace "$WS" doctor
```

`validate` checks the example preferences and tracking records. **The first `doctor` should exit 1** because the template points to missing resume files. It reports source issues, adapter checks, record counts, unresolved receipts and the submission preference without printing personal facts or writing files. `playwright_installed` indicates package availability only.

1. Set `pdf_path` and its SHA-256 in `profile/resume_source.json`. Paths can be relative to the workspace. Set `tex_path` and `tex_sha256` for a TeX source, or remove both keys. On macOS, `shasum -a 256 path/to/resume.pdf` prints a file digest.
2. Replace the examples in `profile/facts.yaml` with reviewed facts and text variants. Check dates, contact information, preferences and `profile/apply_answers.yaml`.
3. Run the checks again. If a file changed, compare it with your facts before updating any digest. The tool never refreshes a digest for you.

```bash
cv-attest --workspace "$WS" doctor
cv-attest --workspace "$WS" lint
cv-attest --workspace "$WS" plan bytedance_campus
```

`lint` checks dates, numeric claims, forbidden phrases and text budgets. `plan` writes `private/<portal_id>_update_plan.json` with the selected variants, lengths, warnings and errors. Check its contents before opening a browser. An overlong description can appear as a lint warning and still block `sync`. Select a shorter, grounded variant in your private adapter.

### Other offline commands

| Command after `cv-attest --workspace "$WS"` | Result |
| --- | --- |
| `packet` | Writes the checked data to `private/portal_packet.json`. |
| `leads path/to/search.json` | Previews a local [job_radar](https://github.com/lijiaqi-AI-Product-Manager/job_radar) export. Leaves your records untouched. |
| `dashboard` | Validates tracking records and builds the private HTML dashboard. |

`leads` expects a JSON object with a `results` array. Each row needs `company`, `title` and an HTTPS `url`. The preview retains snapshot dates and staleness, flags exact URL matches and collapses only identical rows. Every result stays `third_party_lead` / `unverified`. Confirm the official listing and job ID yourself. Multiple jobs can share a URL.

## Bundled adapters

The status comes from the [public YAML files](adapters/). `readback_verified` records a prior save and reload check. The current form can vary by account, hiring cycle and site revision. Check the controls before using a real account.

| Scope | Recorded status | Adapter IDs |
| --- | --- | --- |
| Profile maintenance | `readback_verified` | `bytedance_campus`, `minimax_campus`, `tencent_campus`, `alibaba_campus` |
| Profile maintenance | `readback_verified` | `baidu_campus`, `meituan_campus`, `sensetime_campus`, `xiaomi_campus` |
| Read only | `selectors_verified` | `deepseek`, `xiaohongshu` |
| MokaHR starting template | `unverified` | `mokahr_template` |

## Review a form before filling

Install the browser extra for interactive use. By default the CLI opens local Chrome and waits for you to sign in. Headless tests use Playwright Chromium.

```bash
python -m pip install -e '.[browser]'
python -m playwright install chromium
```

The example URL is deliberately fictional. Substitute a profile **edit** URL that you trust and are authorized to use. Open the fully loaded form before confirming the inspection.

```bash
cv-attest --workspace "$WS" inspect example_profile \
  --url 'https://jobs.example.invalid/profile/edit' --mode sync
cv-attest --workspace "$WS" adapter generate example_profile \
  --schema "$WS/private/forms/example_profile.json"
cv-attest --workspace "$WS" adapter validate example_profile \
  --schema "$WS/private/forms/example_profile.json" --strict
```

Generation creates an `unverified` draft in `portal_adapters/`. Review the field mappings, save controls, hazards and readback checks using the [adapter guide](docs/ADAPTERS.md). Use a new `--out` path to compare a revised draft with an existing override.

- A generated sync adapter pins the form structure and blocks unexpected changes. Older adapters with the default `auto` policy learn a private baseline only after a verified save. On drift, inspect again and compare both forms before accepting the new fingerprint.
- A generated application adapter warns about structural differences because job questions vary. A selector meant for one control must never match several. Repeated records use explicit indexes.

> [!WARNING]
> `sync` and `apply` recheck the PDF before upload. Both can send data during filling through file uploads or site autosave. Declining a final prompt cannot undo data already sent. Keep plans, probes, screenshots, browser profiles and command output private. See [Privacy and reporting](SECURITY.md).

### Save a profile

Run `cv-attest --workspace "$WS" sync example_profile` after reviewing the adapter. Required field failures block saving. The default interactive flow asks before clicking save. `verified` requires an executed save and successful configured readback checks. `incomplete` and `blocked` provide no such evidence. A clean interactive decline can exit 0 without saving. Headless sync without `--auto-save` exits 1.

### Prepare an application

Inspect the official job URL with `--mode apply` and generate a **separate** workspace adapter. Keep any `#/job/<id>` fragment. Review the questions, attachment, submit and receipt controls. Filling requires `scope: maintenance_and_apply`, `application_actions_enabled: true` and an `apply` section.

```bash
cv-attest --workspace "$WS" apply example_apply \
  --job-url 'https://jobs.example.invalid/#/job/synthetic-job' \
  --job-id synthetic-job --program routine
```

**Upgrade note.** Submission now requires the JSON boolean `"application_submission_enabled": true` in `profile/preferences.json`. Missing values, strings and numbers keep submission disabled. New workspaces default to `false`.

Review the screenshot, job ID, resume digest, filled fields and warnings. The runner compares the page and form state, loaded adapter, program and PDF again before clicking. If they change, prepare another draft. `--confirm-submit` explicitly requests submission without the interactive question.

A fresh, visible, nonempty receipt is required for `submitted`. If you see `submission_unknown`, check the employer's application history before retrying. The ledger in `data/applications.json` preserves attempts by company and official job ID. Submitted, unresolved, interview and offer records block repeat submissions by default.

## Development

See [Contributing](CONTRIBUTING.md) for offline and local Chromium tests, [the adapter reference](docs/ADAPTERS.md) for widgets and readback rules, and [the changelog](CHANGELOG.md) for compatibility notes. CI exercises synthetic portals only.
