# Contributing to cv-attest

A useful adapter change starts with one reproducible form behavior. Describe the old behavior, the intended result, and how you checked it. English and Chinese reports are welcome.

## Local checks

From a checkout, create a virtual environment with Python 3.10 or later. These commands use a POSIX shell.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[dev]'
python -m pytest -q -m 'not local_http'
python -m playwright install chromium
python -m pytest -q -m local_http
```

The browser tests serve synthetic forms on `127.0.0.1`. They need a local port and a working Chromium installation. If your environment blocks the tests, include that limitation in the PR. CI also loads the packaged YAML files outside the checkout.

## Adapter changes

1. Use the [adapter guide](docs/ADAPTERS.md) to review form controls. Use a synthetic HTML fixture to reproduce the behavior. Include a failure case showing when filling or saving should stop.
2. Put public mechanics in `adapters/<portal_id>.yaml` and copy the exact bytes into `src/cv_attest/builtin_adapters/`. Use `unverified` for new drafts. Keep account-specific fingerprints and answer mappings in private overrides.
3. Run `cv-attest adapter validate <portal_id> --strict` from the checkout. Update both [English](README.md) and [Chinese](README_ZH.md) coverage tables when a public adapter changes scope.
4. Describe which checks ran against a mock. A saved profile, an uploaded attachment, and a submitted application each require their own evidence.

## What to share

Use invented names, reserved example domains and synthetic job IDs. Keep real resumes, snapshots, dashboard data, form probes, referral links, browser profiles, console dumps and screenshots out of issues and commits. Follow the [privacy and reporting guidance](SECURITY.md) if an example might expose personal data.
