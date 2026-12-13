# Changelog

## 0.2.0 — 2026-12-13

### Changes for existing workspaces

- Final submission requires a literal JSON `true` for `application_submission_enabled`. Omitting the setting now disables submission. Drafts still require an application-enabled adapter.
- Single-control selectors that match multiple elements stop the operation. Use scoped selectors for repeated records.
- Existing sync adapters with the default policy learn a private form baseline after the first verified save. Review structural changes before pinning a replacement. See the [adapter guide](docs/ADAPTERS.md).
- `adapter generate` inherits the probe mode and refuses to overwrite existing drafts. Use a new `--out` path when reviewing changes.

### Additions

- `doctor` checks local sources, adapters and records. `leads` previews a local job_radar search export. Both commands leave the workspace unchanged.
- Sync and apply recheck the PDF before upload to catch changes made during login.
- The application runner compares the preview with the form and source immediately before clicking submit. Attempts record the PDF digest and program.
- CI checks offline behavior, installed adapter files and synthetic browser workflows separately.
