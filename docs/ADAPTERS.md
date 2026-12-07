# ATS adapters

Adapters describe public form mechanics. Personal facts and workspace overrides belong outside this repository. Use synthetic names, reserved example domains, and synthetic job IDs in tests.

## Probe, generate, review

~~~bash
cv-attest --workspace ../career_workspace inspect tenant_profile \
  --url "https://jobs.example.invalid/profile/edit" --mode sync --cdp-url http://localhost:9222
cv-attest --workspace ../career_workspace adapter generate tenant_profile \
  --schema ../career_workspace/private/forms/tenant_profile.json
cv-attest --workspace ../career_workspace adapter validate tenant_profile \
  --schema ../career_workspace/private/forms/tenant_profile.json --strict
~~~

Inspection supports interactive login, --headless, --cdp-url, and --out. Its compact JSON probe has mode 0600, excludes prefilled values, and fingerprints normalized labels/tags/types. Generation returns an unverified adapter, maps recognized fields, and lists unmapped fields in observed_notes. The Python generator returns a PortalAdapter; the CLI serializes it to YAML.

For MokaHR application forms, preserve the #/job/<id> fragment. Run inspect tenant_apply --url <job-url> --mode apply, followed by adapter generate tenant_apply --schema <probe.json> --mode apply. Review tenant-specific answers and receipt selectors. Apply drafts require explicit application_actions_enabled activation and a workspace submission preference.

## Strict schema

Unknown keys are rejected in adapter, selector, section, hazard, readback, apply, and portal-rule models. Start at unverified; use selectors_verified after DOM review and readback_verified after a successful save/reload check. Validation requires readback checks for the latter status. Optional --schema comparison reports missing or multiple selector matches; --strict makes these errors. This offline check compares selector strings; review manually refined compound selectors on the actual page.

| Setting | Behavior |
|---|---|
| scope | read_only blocks sync; apply requires maintenance_and_apply |
| application_actions_enabled | Must be true for apply |
| attachment | File-upload selector |
| upload_before_fill | Upload/dismiss parsing before filling |
| parse_dismiss_selector | Safe dismissal control; wait up to 1500 ms |
| basic_info | Optional name/email/mobile |
| education | Container/item; school/faculty/major/degree/dates/highlights |
| employment | Container/item; company/title/dates/description/variant map |
| projects | Container/item; name/role/dates/description/variant map |
| self_evaluation, skills | Text fields with explicit character budgets |
| section_save_buttons | Ordered mapping of section names to saves |
| save_button | Optional global save after section saves |
| hazards | never_click protects matching targets, aliases, ancestors, descendants; warn documents a control |
| apply | Attachment, answer selectors, submit button, receipt selector |

Repeated sections update existing records by index. Item selectors scope records; otherwise field matches under list_selector are indexed. Date_group_selector identifies a two-input date range. Field selectors should remain relative to the record container. Variant_map selects entry variants; keep personal entry mappings in workspace overrides.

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

Widgets: text_input, textarea, react_controlled, month_picker, date_input, select_dropdown, checkbox, file_upload. React setters dispatch input/change/blur. Month pickers accept a single input, two-input wrapper, or separate end_selector. Exact dates use YYYY-MM-DD and source-provided days. Readonly dates support keyboard interaction and a native-setter fallback. Native selects match labels then values; custom options match visible text. Checkboxes accept true/1/yes or false/0/no.

Summary, skills, employment-description, and project-description budgets check selected text. General lint and planning expose warnings; strict pre-sync validation blocks browser execution. Missing/failed required fields block every save. Requested saves require a global or section button.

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

Route defaults to view and value_source to inner_text. Both routes are reloaded after saving. Exact matching normalizes whitespace; contains requires nonempty expected text; regex_nonempty checks nonempty text. Timestamp_after parses ISO/slash-separated dates and times and compares against the run start truncated to the minute, including timezone offsets. Count_at_least uses selector match counts. Missing or failing checks keep sync incomplete. Expected paths support contact, indexed education/employment/projects, summary, skills, attachment filename, section counts, and run_started_at.

## Apply and history

Apply requires maintenance_and_apply scope, application_actions_enabled: true, and an apply section. Submit additionally checks application_submission_enabled in preferences (initialized false; omitted defaults true), required fields, and prior company/job records. Answers support flat dictionaries, shared common fields, and routine/summer groups selected by --program.

A click needs a new visible, nonempty receipt. Missing, hidden, empty, or unchanged receipts record submission_unknown. Submitted/unresolved and interview/offer stages block repeat submits unless explicitly allowed with --allow-repeat-submission. Every run appends an attempt; drafts preserve advanced statuses and receipt history. Apply exits 1 for blocked, unknown, or error results.

## Contribution checks

1. Keep personal names, contacts, resume paths, and referral URLs outside adapters.
2. Mirror community YAML byte-for-byte into src/cv_attest/builtin_adapters/.
3. Add synthetic unit and HTTP fixtures for new mechanics.
4. Run the offline suite, HTTP suite, syntax checks, and adapter validation described in the README.
