# ATS adapters

[English quick start](../README.md) · [中文快速上手](../README_ZH.md) · [Privacy](../SECURITY.md)

Adapters describe public form mechanics. Keep personal data, account-specific form fingerprints and overrides in the private workspace. Workspace overrides in `portal_adapters/` take precedence over bundled adapters. Use separate IDs for a profile editor and a job application when they show different forms.

## Probe, generate, review

~~~bash
cv-attest --workspace ../career_workspace inspect tenant_profile \
  --url "https://jobs.example.invalid/profile/edit" --mode sync
cv-attest --workspace ../career_workspace adapter generate tenant_profile \
  --schema ../career_workspace/private/forms/tenant_profile.json
cv-attest --workspace ../career_workspace adapter validate tenant_profile \
  --schema ../career_workspace/private/forms/tenant_profile.json --strict
~~~

`inspect` supports interactive login, `--headless`, `--cdp-url` and `--out`. Log in and wait for the correct form to load before confirming. The JSON file has mode `0600` and omits prefilled input values. URLs, labels and options may still contain personal information. The CLI also prints the probe to stdout.

`adapter generate` inherits the probe mode and rejects a conflicting `--mode` or an empty form. It maps known fields and puts unrecognized controls in `observed_notes`. The default destination is `portal_adapters/<portal_id>.yaml`. If a YAML, YML or JSON override already exists, choose a fresh `--out` path outside that folder to compare drafts. Generation never overwrites an existing output file.

For MokaHR applications, preserve the `#/job/<id>` fragment in the quoted official URL. Run `inspect tenant_apply --url '<job-url>' --mode apply`, then `adapter generate tenant_apply --schema <probe.json>`. Review each tenant's questions, submit control and receipt selector. Generated drafts have application actions disabled.

## Detecting form changes

`inspect` stores `fingerprint_version: 2` and a `structural_fingerprint`. Generated adapters copy this SHA-256 into `form_fingerprint`. The digest covers field order and count, normalized labels, tags, types, roles, required, read-only and disabled states, length limits, select options and key actions. It ignores generated IDs, URLs, input values and decorative headings. It cannot prove that an employer, site or job is legitimate.

| `fingerprint_policy` | Behavior before filling |
| --- | --- |
| `auto` (default) | Use the adapter pin if present. Sync can also use a private baseline. A mismatch blocks sync and warns on apply. |
| `block` (generated sync adapters) | Require a pin in the adapter. A mismatch stops the run before filling or uploading. |
| `warn` (generated apply adapters) | Record differences as warnings. Job-specific questions can vary. Review warnings before continuing. |

The runner briefly retries an empty or mismatched snapshot without filling anything. If an adapter maps fields and no form fields appear, it stops even under `warn`. A button-only application with no field mappings can still proceed.

A legacy sync adapter without a pin or baseline warns on the first run. After a save with successful readback, the runner stores the observed nonempty form in `private/form_fingerprints/`. Later runs never replace that record automatically. Application runs never learn a sync baseline. Set a reviewed pin before the first run if the form must match from the start.

### When a site changes

1. Check the account, locale, hiring cycle, page and number of existing records. Inspect the fully loaded form again with a new `--out` path to keep the old probe.
2. Compare the fields, choices and controls with the old probe or reviewed adapter. `adapter validate ... --schema <new-probe.json> --strict` flags mismatches, including ones that would only warn at runtime.
3. Update the private field mappings and readback rules. Once reviewed, set the private adapter's `form_fingerprint` to the new probe's `structural_fingerprint`. This pin takes precedence over a learned baseline. Keep personal pins out of public YAML.
4. Validate again and review a fresh `plan` before saving. If a versioned probe is stale or inconsistent, inspect again. Older unversioned probes are recomputed from their stored structure.

## Strict schema

The adapter, selector, section, hazard, readback, apply and portal-rule models reject unknown keys. Start at `unverified`. Use `selectors_verified` after reviewing the DOM and `readback_verified` after a successful save and reload. The latter status requires configured readback checks.

With `--schema`, validation compares selector strings with the probe. It reports missing or multiple matches and `--strict` turns those warnings into errors. Review manually refined compound selectors on the page. Offline validation compares the pin stored in the adapter. The sync runner also checks learned workspace baselines when the adapter has no pin.

| Setting | Behavior |
| --- | --- |
| `scope` | `read_only` blocks sync. Applying requires `maintenance_and_apply`. |
| `application_actions_enabled` | Must be `true` for application filling. |
| `attachment` | File-upload selector. The runner rechecks the PDF digest before upload. |
| `upload_before_fill` | Upload before filling if the portal parses the file into existing fields. |
| `parse_dismiss_selector` | Wait up to 1500 ms for a safe way to dismiss parsing. |
| `basic_info` | Optional name, email and mobile fields. |
| `education` | School, faculty, major, degree, dates and highlights. |
| `employment` | Company, title, dates, description and variant map. |
| `projects` | Name, role, dates, description and variant map. |
| `self_evaluation`, `skills` | Text fields with explicit character budgets. |
| `section_save_buttons` | Section save buttons in execution order. |
| `save_button` | Optional global save after section saves. |
| `hazards` | `never_click` blocks matching targets, aliases, ancestors and descendants. `warn` documents a control. |
| `apply` | Attachment, answer selectors, submit button and receipt selector. |

A selector for one field, save button, submit button or receipt must identify at most one element. For readback, use `count_at_least` when a collection is intentional.

Repeated sections update existing records by index. With `item_selector`, each record scopes its own fields. Otherwise the runner indexes field matches under `list_selector`. Use relative field selectors within records. `date_group_selector` identifies a two-input date range. Keep personal `variant_map` selections in workspace overrides.

## Widgets

~~~yaml
selector: '#example-field'
widget: month_picker
required: true
clear_before_fill: true
max_chars: 200
end_selector: '#example-end'
date_format: YYYY-MM
~~~

- `text_input`, `textarea` and `react_controlled` check the resulting input value. React setters dispatch `input`, `change` and `blur` events.
- `month_picker` accepts a single input, a two-input wrapper or a separate `end_selector`. `date_input` uses exact `YYYY-MM-DD` dates supplied in the facts. Read-only dates support keyboard interaction and a native-setter fallback.
- `select_dropdown` tries labels, then values, on native selects. Custom options match visible text. `checkbox` accepts true/1/yes or false/0/no. Use `file_upload` for the attachment.

Summary, skills, employment and project description budgets use the selected text. General lint and planning report warnings. Strict pre-sync validation blocks browser execution for overlong selections. Missing or failed required fields block saving. Saving requires a global or section button.

## Readback evidence

~~~yaml
readback_checks:
  - name: first_project
    selector: '#projects textarea >> nth=0'
    expected_from: projects[0].description
    route: edit
    value_source: input_value
    match_mode: exact
  - name: updated
    selector: '.last-updated'
    expected_from: run_started_at
    route: view
    match_mode: timestamp_after
  - name: education_count
    selector: '.education-card'
    expected_from: education.count
    match_mode: count_at_least
~~~

`route` defaults to `view` and `value_source` to `inner_text`. Each route with checks is reloaded after saving. Missing or failing checks keep sync incomplete.

| `match_mode` | Evidence |
| --- | --- |
| `exact` | Equal after whitespace normalization. |
| `contains` | Includes the nonempty expected text. |
| `regex_nonempty` | Nonempty text. |
| `timestamp_after` | An ISO or slash-separated timestamp at or after the run start truncated to the minute, accounting for timezone offsets. |
| `count_at_least` | The number of matching elements reaches the expected count. |

Expected paths include `contact.*`, indexed `education`, `employment` and `projects` fields, `self_evaluation.text`, `skills.text`, `attachment.filename`, section counts and `run_started_at`.

## Apply and history

Filling requires `scope: maintenance_and_apply`, `application_actions_enabled: true` and an `apply` section. Answers in `profile/apply_answers.yaml` can be flat or grouped under `common`, `programs.routine`, `programs.summer`, `routine` and `summer`. Later groups for the selected `--program` take precedence. Uploads and page autosave can happen during filling.

Final submission requires the JSON boolean `"application_submission_enabled": true` in `profile/preferences.json`. Missing values, strings and numbers disable submission. The initial value is `false`. An interactive confirmation or `--confirm-submit` is also required. Required fields, the submit control and prior company/job records are checked before the click.

The runner computes a preview digest and rechecks it before clicking. It covers the page URL and document, visible form control state, file metadata, the loaded adapter, program, job ID and the pinned PDF. A change cancels the click. The check uses Web Crypto in a secure browser context such as HTTPS or localhost. It does not cover arbitrary hidden metadata or the employer's server state.

A new, visible, nonempty receipt must differ from its previous text. Missing, hidden, empty or unchanged receipts result in `submission_unknown`. Verify the application on the official site before retrying. Submitted, unresolved, interview and offer records block repeat submissions unless explicitly allowed with `--allow-repeat-submission`. The application ledger preserves attempts, source digests, program, advanced statuses and receipt history. `apply` exits 1 for blocked, unknown or error results.

## Contribution checks

1. Keep personal names, contacts, resume paths, and referral URLs outside adapters.
2. Mirror community YAML byte-for-byte into src/cv_attest/builtin_adapters/.
3. Add synthetic unit and HTTP fixtures for new mechanics.
4. Follow the [contribution checks](../CONTRIBUTING.md) for adapter validation and both test suites.
