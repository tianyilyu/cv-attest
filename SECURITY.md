# Privacy and reporting

Keep the **entire career workspace** outside the public checkout. `profile/`, `data/`, overrides and `dashboard.html` can contain personal information even when `private/` is ignored. A `.gitignore` file does not encrypt data or remove tracked files.

- `inspect` omits prefilled field values. Page URLs, titles, labels, choices and selectors can still identify an account. Keep probe JSON and command output private.
- `sync` and `apply` can send data as soon as a page autosaves or an attachment is selected. Review the destination and the adapter before running either command. Declining the final prompt cannot undo a prior upload.
- Reports, browser profiles and screenshots stay in the workspace. Use synthetic HTML to reproduce bugs. Never attach a real profile, application history or session data to a public report.

For a sensitive issue, use **Security → Report a vulnerability** on GitHub if available. Otherwise request a private contact route in a minimal public issue without disclosing sensitive details. Include the affected version, the expected outcome and a synthetic reproduction through the private channel.
