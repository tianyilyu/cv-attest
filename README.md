# cv-attest

[![CI](https://github.com/tianyilyu/cv-attest/actions/workflows/ci.yml/badge.svg)](https://github.com/tianyilyu/cv-attest/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](pyproject.toml)

**[English](README.md) | [简体中文](README_ZH.md)**

**Source-pinned, guardrail-checked, and readback-verified ATS resume profile synchronization & pre-submit application assistant.**

Most AI job-search tools blindly rewrite bullets and push strings into ATS forms without verifying whether React/ElementUI state actually updated, whether a PDF auto-parser quietly wiped your dates, or whether `"50+"` drifted into `"50余"`.

**`cv-attest`** enforces three strict engineering invariants across every portal:
1. **Do Not Add (`lint`)**: Pin your authoritative LaTeX/PDF CV by SHA-256 (`resume_source.json`). A deterministic guardrail linter blocks ungrounded numbers, forbidden boundary claims (e.g., upgrading `Contributor` to `Lead`), and adapter `max_chars` overflows before touching any browser.
2. **Do Not Lose (`sync`)**: Drive React/ElementUI/Fusion controlled inputs and file uploads via a local persistent Playwright profile while guarding destructive `parse-and-overwrite` controls (`parseResume`, `是，覆盖掉`, `解析填充并覆盖`).
3. **Require Evidence (`readback` & `apply`)**: Reload the portal view page after saving and assert persisted fields + attachment timestamps. Job applications stop at a **mandatory pre-submit human gate** (`cv-attest apply`) and only mark `submitted` when a real receipt is observed.

---

## Architecture: Two-Repo Separation

`cv-attest` contains **zero personal data**. Every user runs `cv-attest init` to scaffold an isolated local/private workspace (e.g. `my_job_search/`) that holds their CV pointers, facts, masked account hints, and tracking ledgers:

```mermaid
flowchart LR
  A["Authoritative CV<br/>(resume.tex + PDF, SHA-256)"] --> B["facts.yaml + guardrails<br/>(cv-attest lint)"]
  B --> C["Source-Pinned Packet<br/>(cv-attest packet)"]
  D["ATS Adapters<br/>(adapters/*.yaml)"] --> E["Diff Plan<br/>(cv-attest plan)"]
  C --> E
  E --> F["Playwright Runner<br/>(Human Login & Save Gate)"]
  F --> G["Reload View Page<br/>(Readback Assertions)"]
  C --> H["Pre-Submit Apply Gate<br/>(cv-attest apply)"]
  I["Opportunity Ledger<br/>(data/*.json)"] --> J["Offline Dashboard<br/>(cv-attest dashboard)"]
```

---

## Quick Start for Any User (After `git clone`)

### 1. Install `cv-attest`

```bash
git clone https://github.com/tianyilyu/cv-attest.git
cd cv-attest
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/playwright install chromium
```

### 2. Scaffold Your Own Private Career Workspace

Keep your personal data in a separate folder outside `cv-attest`:

```bash
.venv/bin/cv-attest init ../my_job_search
cd ../my_job_search
```

### 3. Pin Your Authoritative CV & Facts

1. Put your authoritative PDF (and optional `resume.tex`) path and SHA-256 digests into `profile/resume_source.json`:
   ```bash
   shasum -a 256 /path/to/your_cv.pdf /path/to/your_resume.tex
   ```
2. Edit `profile/facts.yaml` with your education, multi-variant experience descriptions (e.g., `compact`, `full`, or length-capped variants such as `1000`-char versions), and guardrail rules (`global_forbidden_phrases`, `allowed_extra_numbers`).
3. Edit `profile/preferences.json` and `profile/apply_answers.yaml` with your availability, preferred cities, and graduation cohort.

### 4. Validate, Plan, Sync, and Track

```bash
# 1. Run SHA-256 fingerprint check + numeric grounding + boundary guardrails
/path/to/cv-attest/.venv/bin/cv-attest --workspace . lint

# 2. Generate a source-pinned private/portal_packet.json
/path/to/cv-attest/.venv/bin/cv-attest --workspace . packet

# 3. Preview a zero-network field-level update plan for a portal
/path/to/cv-attest/.venv/bin/cv-attest --workspace . plan bytedance_campus

# 4. Launch persistent browser for human login, batch fill, human save gate, and view readback
/path/to/cv-attest/.venv/bin/cv-attest --workspace . sync bytedance_campus

# 5. Fill a specific job application form and pause strictly BEFORE final submit
/path/to/cv-attest/.venv/bin/cv-attest --workspace . apply deepseek \
  --job-url "https://app.mokahr.com/social-recruitment/high-flyer/140576#/job/<uuid>" \
  --job-id "<uuid>"

# 6. Validate opportunity records and render offline dashboard.html (never embeds private/)
/path/to/cv-attest/.venv/bin/cv-attest --workspace . dashboard
```

---

## Verified ATS Adapter Matrix

| Portal / ATS Family | Adapter ID | Status | Key Hazards & Constraints Captured |
|---|---|---|---|
| ByteDance Campus (`feishu_atsx`) | `bytedance_campus` | `readback_verified` | `#formily-item-internship_list`, React controlled inputs, guard `[data-test="parseResume"]`, no separate skills field |
| Tencent Campus (`tencent_join`) | `tencent_campus` | `readback_verified` | Element UI `maxlength=1000` (internships) / `500` (supplemental), `YYYY-MM-DD` exact dates, single active application lock, guard `解析并填写` |
| MiniMax Campus (`feishu_atsx`) | `minimax_campus` | `readback_verified` | Independent Feishu tenant, `+852` default login prefix, guard `[data-test="parseResume"]`, no self-evaluation section |
| Alibaba Campus (`custom` Fusion Design) | `alibaba_campus` | `readback_verified` | Decline `是，覆盖掉` overwrite modal, Master's requires `* 实验室` & `* 导师`, section-level `保存` buttons |
| Baidu Campus (`custom` Brick UI) | `baidu_campus` | `readback_verified` | Guard `.tip-btn__w2mhX` (`解析填充并覆盖`), `实习生简历` uses `工作经历*` & requires `项目经验*` |
| DeepSeek (`mokahr`) | `deepseek` | `selectors_verified` | Read-only confirmed: no standalone `我的简历` center outside application flows; preserve `#/job/<uuid>` |
| Xiaohongshu (`custom`) | `xiaohongshu` | `selectors_verified` | Read-only confirmed: no standalone `我的简历` center outside application flows |
| Generic MokaHR | `mokahr_template` | `unverified` | Template preserving `#/job/<uuid>` fragments and AntD date-picker notes |

See [docs/ADAPTERS.md](docs/ADAPTERS.md) to contribute new ATS adapters.

---

## Privacy & Safety Guarantees

- **Zero Credential Storage**: Passwords, OTPs, cookies, and auth tokens are never written into repository files. `private/browser_profile/` and `private/accounts.json` (masked hints only) stay strictly gitignored.
- **Fail-Closed Source Pinning**: If your PDF or `resume.tex` changes, `lint`, `packet`, `plan`, `sync`, and `apply` refuse to run until you review `facts.yaml` and update `resume_source.json`.
- **No Unapproved Submissions**: `cv-attest apply` pauses before clicking Submit and logs `draft` unless explicit human confirmation is given and a receipt is observed.
- **Offline Dashboard**: `cv-attest dashboard` never reads `private/` and escapes embedded JSON safely.

## Verification & Scope Transparency

```bash
.venv/bin/pytest -v
```

- **Automated CI (`pytest`)**: Tests source fingerprint locking, LaTeX stripping, numeric/boundary/date guardrails, `cv-attest init`, `cv-attest apply` pre-submit gating, and Playwright `cv-attest sync` against **local HTTP Mock ATS HTML fixtures** (single/multi-card React inputs, `date_input`, `parseResume` modal dismissal, and view readback).
- **Live Portal Verification**: The built-in selectors, character limits (`1000` / `500` / `3000`), and parse-overwrite hazards in `builtin_adapters/*.yaml` were captured and readback-verified in live authenticated browser sessions; standalone `cv-attest sync` execution against live third-party portals should always be run with human review at the login and save gates.

## License

MIT
