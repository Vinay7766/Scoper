# Antigravity Project Scoper (`agy-scoper`)

[![CI](https://github.com/Vinay7766/Scoper/actions/workflows/ci.yml/badge.svg)](https://github.com/Vinay7766/Scoper/actions/workflows/ci.yml)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/downloads/)
[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen.svg)](#installation)

**Keep your global `~/.gemini/config/` lean and dynamically scope per-project `.agents/skills.json` and `.agents/plugins.json` manifests** — so Antigravity never pushes project-critical skills into *"excluded due to context budget limits"*.

---

## The Problem
When you install multiple Antigravity plugins and skill packs globally, **every** session loads dozens of unrelated skills and tools. That eats up your customization context budget and pushes the skills your current project actually needs into the excluded list.

## How `agy-scoper` Solves It

```mermaid
flowchart LR
    A["~/.gemini/config/ (Bloated Global)"] -->|"1. migrate (Consent + Backup)"| B["~/.gemini/scoper.json (Core Only)"]
    A -->|"Moves stack skills & disables unused plugins"| C["~/.gemini/library/ (Shared Library)"]
    D["Project Files + PRD.md"] -->|"2. scope (BM25 Ranking)"| E[".agents/skills.json & plugins.json"]
    C -->|"Lightweight include_only pointers"| E
```

- **Zero Hardcoding:** Dynamically parses `SKILL.md` YAML frontmatter, `plugin.json` (+ bundled skills), and actual project manifests (`package.json`, `pubspec.yaml`, `pyproject.toml`, `Cargo.toml`, `go.mod`, `build.gradle*`, `wrangler.*`, `firebase.json`, `PRD.md`, `README.md`).
- **Pure-Python BM25 Ranking:** Ranks library skills and disabled plugins against your project fingerprint using stdlib-only BM25 — zero `pip` dependencies.
- **User-Owned Core Config (`~/.gemini/scoper.json`):** Keep as many or as few universal skills global as you want, with interactive overrides.
- **Consent-First Migration & Auto-Rollback:** Never modifies `~/.gemini/config/` without explicit approval, creates a timestamped backup (`~/.gemini/backups/agy-scoper-<timestamp>/`), disables non-core plugins safely in `config.json`, and rolls back automatically on any error.
- **1-Click `undo`:** Restores your previous global state byte-for-byte anytime.
- **Budget Inspector (`status` / `audit`):** Shows character/token footprint of active global + workspace customizations and flags budget overflow.

---

## Installation

### Option 1: Antigravity Plugin (Recommended)
Clone directly into your Antigravity plugins directory so `rules/AGENTS.md` automatically reminds the agent to scope new projects right after `PRD.md` is finalized:
```bash
git clone https://github.com/Vinay7766/Scoper.git ~/.gemini/config/plugins/agy-scoper
```

### Option 2: Standalone CLI
Clone anywhere and run with Python 3.9+ (no virtual environment or `pip install` needed):
```bash
git clone https://github.com/Vinay7766/Scoper.git
cd Scoper
```

---

## Quick Start

### 1. Audit Your Current Budget
```bash
python skills/agy-scoper/scripts/agy_scoper.py status --project .
```

### 2. Organize Global Config into Core + Library (One-Time)
Preview first (read-only):
```bash
python skills/agy-scoper/scripts/agy_scoper.py migrate --dry-run
```
Apply with explicit consent (or customize with `--keep-skill` / `--move-skill`):
```bash
python skills/agy-scoper/scripts/agy_scoper.py migrate
```
Revert anytime:
```bash
python skills/agy-scoper/scripts/agy_scoper.py undo
```

### 3. Scope Any Existing or New Project
Preview BM25-ranked matches:
```bash
python skills/agy-scoper/scripts/agy_scoper.py scope --project /path/to/repo --dry-run
```
Write `.agents/skills.json` and `.agents/plugins.json`:
```bash
python skills/agy-scoper/scripts/agy_scoper.py scope --project /path/to/repo
```

---

## Safety & Privacy
- **100% Local & Offline:** No network requests or telemetry.
- **Secret-Safe:** Only reads an explicit allowlist of manifest and documentation files — never reads `.env`, `*.key`, `*.pem`, or credentials.
- **No Code Execution:** Parses `SKILL.md` and manifests strictly as text/JSON.
- See [SECURITY.md](SECURITY.md) for full details.

## Contributing
Contributions are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for development principles and test instructions.

```bash
python -m unittest discover -s tests -v
```

## License
Licensed under the [Apache License, Version 2.0](LICENSE).
