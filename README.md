<div align="center">

# Antigravity Project Scoper (`agy-scoper`)

**Stop blowing your Antigravity context budget on unrelated skills and plugins.**  
Automatically keep your global `~/.gemini/config/` lean and scope each project to *only* what it needs — with **zero hardcoding** and **zero dependencies**.

[![CI](https://github.com/Vinay7766/Scoper/actions/workflows/ci.yml/badge.svg)](https://github.com/Vinay7766/Scoper/actions/workflows/ci.yml)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/downloads/)
[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen.svg)](#installation)

[Install](#installation) · [Quick Start](#quick-start) · [Commands](#commands) · [How It Works](#how-it-works) · [Safety](#safety--privacy)

</div>

---

## Why `agy-scoper`?

Installing multiple plugins and skill packs globally forces Antigravity to load **everything** on every session — hitting the customization context budget and silently pushing project-critical skills into *"excluded due to context budget limits"*.

| | Without `agy-scoper` | With `agy-scoper` |
| :--- | :--- | :--- |
| **Global Footprint** | All 50+ skills & 10+ plugins loaded in every project | Only your chosen universal core stays global (`~/.gemini/scoper.json`) |
| **Per-Project Context** | Unrelated stacks (Canva, Cloudflare, Figma) eat budget | Only top BM25-matched skills/plugins load via `.agents/` |
| **Setup Effort** | Manual JSON editing per repository | 1 command (or auto-triggered right after `PRD.md`) |
| **Safety** | Risky manual folder moves | Consent preview + timestamped backup + **1-click `undo`** |

---

## How It Works

```mermaid
flowchart LR
    A["~/.gemini/config/ (Global)"] -->|"1. migrate (Consent + Backup)"| B["~/.gemini/scoper.json (Universal Core)"]
    A -->|"Moves stack skills & disables plugins"| C["~/.gemini/library/ (Shared Library)"]
    D["Project Manifests + PRD.md"] -->|"2. scope (BM25 Ranking)"| E[".agents/skills.json & plugins.json"]
    C -->|"Lightweight include_only pointers"| E
```

1. **Live Metadata Discovery (Zero Hardcoding):** Parses `SKILL.md` YAML frontmatter (`name`, `description`) and `plugin.json` (+ bundled skills) directly from disk — any new skill or plugin you install works automatically.
2. **Dynamic Project Fingerprinting:** Reads dependency manifests (`package.json`, `pubspec.yaml`, `pyproject.toml`, `Cargo.toml`, `go.mod`, `build.gradle*`, `wrangler.*`, `firebase.json`) and briefs (`PRD.md`, `README.md`, `ARCHITECTURE.md`).
3. **Pure-Python BM25 Scoring:** Ranks library skills and disabled plugins using stdlib-only BM25, keeping only high-signal matches (`--top 5` + relative score cutoff).

---

## Installation

### Option 1: Antigravity Plugin (Recommended)
Install into your plugins directory so `rules/AGENTS.md` automatically reminds the agent to scope new projects right after `PRD.md` is finalized:
```bash
git clone https://github.com/Vinay7766/Scoper.git ~/.gemini/config/plugins/agy-scoper
```

### Option 2: Standalone CLI
Requires only Python 3.9+ (no `pip install` or virtual environment needed):
```bash
git clone https://github.com/Vinay7766/Scoper.git
cd Scoper
```

---

## Quick Start

### 1. Check your current budget
```bash
python skills/agy-scoper/scripts/agy_scoper.py status --project .
```

### 2. Organize global config once (with consent + backup)
```bash
# Preview what stays global vs. what moves (read-only)
python skills/agy-scoper/scripts/agy_scoper.py migrate --dry-run

# Apply after reviewing the consent prompt
python skills/agy-scoper/scripts/agy_scoper.py migrate

# Revert byte-for-byte anytime
python skills/agy-scoper/scripts/agy_scoper.py undo
```

### 3. Scope any project
```bash
# Preview top matches for a project
python skills/agy-scoper/scripts/agy_scoper.py scope --project /path/to/repo --dry-run

# Write .agents/skills.json and .agents/plugins.json
python skills/agy-scoper/scripts/agy_scoper.py scope --project /path/to/repo
```

---

## Interactive Examples

<details>
<summary><strong>Example 1: Real <code>scope</code> output on a Flutter + Firebase project</strong></summary>

```text
=== agy-scoper Project Scope Preview: C:\Projects\RingShare ===
Fingerprint sources: manifest:firebase.json, manifest:.firebaserc, manifest:pubspec.yaml, brief:PRD.md, brief:README.md, brief:ARCHITECTURE.md

Ranked library skills (5 of 11):
  + security-and-hardening (score=44.58, terms=authentication, compliance, data, dependencies, login, privacy, security)
  + source-driven-development (score=42.00, terms=development, docs, documentation, library, outdated)
  + api-and-interface-design (score=24.23, terms=api, boundaries, design)
  ...

Ranked library plugins (5 of 12):
  + flutter (score=362.99, terms=dart, flutter, pubspec, widget, widgets, yaml)
  + figma (score=271.93, terms=components, design, layout, ui)
  + agent-skills (score=255.37, terms=architecture, prd, security, test)
  + firebase (score=241.53, terms=auth, cloud, database, firebase, firestore)
```

</details>

<details>
<summary><strong>Example 2: Generated <code>.agents/skills.json</code> (lightweight pointers, zero file duplication)</strong></summary>

```json
{
  "entries": [
    {
      "path": "~/.gemini/library/skills",
      "include_only": [
        "security-and-hardening",
        "source-driven-development",
        "api-and-interface-design"
      ]
    }
  ]
}
```

</details>

---

## Commands

| Command | Purpose | Key Flags |
| :--- | :--- | :--- |
| `status` / `audit` | Show active global + workspace token footprint and heaviest items | `--project`, `--budget-chars` |
| `migrate` | Organize global skills into Core + Library & disable unused plugins in `config.json` | `--dry-run`, `--yes`, `--keep-skill`, `--move-skill` |
| `scope` | Fingerprint a project and write `.agents/skills.json` & `.agents/plugins.json` | `--project`, `--brief`, `--top`, `--min-score`, `--dry-run`, `--yes`, `--json` |
| `undo` | Restore global config and `scoper.json` byte-for-byte from backup | `--backup` |

---

## Safety & Privacy
- **100% Local & Offline:** Zero network calls or telemetry.
- **Secret-Safe:** Only reads an explicit allowlist of manifest and doc files — never reads `.env`, `*.key`, `*.pem`, or credentials.
- **Atomic Auto-Rollback:** If any step in `migrate` fails (e.g., locked files on Windows), it automatically restores from the backup so no partial state remains.
- See [SECURITY.md](SECURITY.md) for details.

## Contributing & License
Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).

```bash
python -m unittest discover -s tests -v
```

Licensed under the [Apache License, Version 2.0](LICENSE).
