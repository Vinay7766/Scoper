<div align="center">

# Antigravity Project Scoper (`agy-scoper`)

**Local, project-aware resource manager for Antigravity.**  
`agy-scoper` helps developers organize reusable AI coding skills, identify relevant skills and installed plugins for individual projects, and configure their Antigravity environment through explicit, reversible commands — with **zero dependencies** and **1-click `undo`**.

[![CI](https://github.com/Vinay7766/Scoper/actions/workflows/ci.yml/badge.svg)](https://github.com/Vinay7766/Scoper/actions/workflows/ci.yml)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/downloads/)
[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen.svg)](#installation)

[Install](#installation) · [Quick Start](#quick-start) · [Commands](#commands) · [Results](#results) · [Safety Model](#safety-model)

</div>

---

## Why `agy-scoper`?

Installing multiple plugins and skill packs globally forces Antigravity to load **everything** on every session — eating up the customization context budget and silently pushing project-critical skills into *"excluded due to context budget limits"*.

| | Without `agy-scoper` | With `agy-scoper` |
| :--- | :--- | :--- |
| **Global Footprint** | All 50+ skills (`~/.gemini/config/skills/`, `~/.agents/skills/`) & 10+ plugins loaded in every project | Core skills stay global (`~/.gemini/scoper.json`); non-core skills move to `~/.gemini/library/skills/`; non-core plugins are disabled in `config.json` (remaining in `~/.gemini/config/plugins/`) |
| **Per-Project Context** | Unrelated stacks (Canva, Cloudflare, Figma) eat budget | Explicit `scope` mounts BM25-matched library skills in `.agents/skills.json`; explicit `activate` toggles installed plugins globally in `config.json` |
| **Existing `.agents/` Files** | Manual JSON editing per repository | Non-destructive merge preserving your custom entries |
| **Safety** | Risky manual folder moves | Consent preview + SHA-256 verified backup + **1-click `undo`** |

---

## How It Works

```mermaid
flowchart LR
    A["~/.gemini/config/ (Global)"] -->|"1. migrate (Consent + Backup)"| B["~/.gemini/scoper.json (Core Skills & Plugins)"]
    A -->|"Moves non-core skills"| C["~/.gemini/library/skills/"]
    A -->|"Disables non-core plugins"| F["~/.gemini/config/config.json"]
    D["Project Manifests + Briefs"] -->|"2. scope (Lexical BM25)"| E[".agents/skills.json"]
    C -->|"include_only pointers"| E
    D -->|"3. activate (Explicit)"| F
```

- **Live Discovery & User-Extensible Heuristics:** Discovery is live and the skill/plugin catalog is never hardcoded; two small heuristic tables (workflow terms and file-extension languages) are user-extensible via `~/.gemini/scoper.json` (`extra_core_terms`, `extra_extension_tokens`).
- **Lexical/BM25 Matching (Not Semantic AI):** Combines project manifests (`package.json`, `pubspec.yaml`, `pyproject.toml`, `Cargo.toml`, `go.mod`, `firebase.json`, `wrangler.*`), language extensions, directory names, and briefs (`PRD.md`, `README.md`, `ARCHITECTURE.md`) with dependency-free stemming and lexical BM25 ranking.
- **Non-Destructive Merging & Drift Detection:** Preserves user-authored `.agents/` entries, backs up existing files to `.agents/.agy-scoper-backup/`, and tracks structural fingerprint hashes in `.agents/agy-scoper.json` so `status` warns when your stack changes.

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

### 1. Check your current budget & drift
```bash
python skills/agy-scoper/scripts/agy_scoper.py status --project .
```

### 2. Organize global config once (with consent + backup)
```bash
# Preview what stays global vs. what moves (read-only)
python skills/agy-scoper/scripts/agy_scoper.py migrate --dry-run

# Apply after reviewing the consent prompt (or customize via --keep-skill / --move-skill)
python skills/agy-scoper/scripts/agy_scoper.py migrate

# Revert byte-for-byte anytime (verifies SHA-256 backup checksums first)
python skills/agy-scoper/scripts/agy_scoper.py undo
```

### 3. Scope any project
```bash
# Preview BM25-ranked matches for a project
python skills/agy-scoper/scripts/agy_scoper.py scope --project /path/to/repo --dry-run

# Write .agents/skills.json, .agents/plugins.json, and .agents/agy-scoper.json
python skills/agy-scoper/scripts/agy_scoper.py scope --project /path/to/repo
```
*(On Windows, `scope` writes absolute paths by default because Antigravity `1.5.11` on Windows does not expand `~/`; on Linux/macOS it writes `~/` paths unless `--expand-home` is passed.)*

---

## Results

Evaluated on a synthetic 20-skill / 6-plugin fixture (`python tests/eval_scope.py`):

| Project | Chosen Skills & Plugins | Precision | Recall | Chars (Before -> After) |
| :--- | :--- | ---: | ---: | ---: |
| Flutter + Firebase | firebase, firebase-auth, firestore-queries, flutter | 1.00 | 0.57 | 1964 -> 370 |
| Cloudflare Worker TS | cloudflare, workers-edge, wrangler-deploy | 1.00 | 0.75 | 1964 -> 289 |
| Python CLI | cli-argparse, firebase, pydantic-schemas, python-dev | 0.75 | 0.75 | 1964 -> 347 |
| Empty Repo (README only) | readme-docs | 1.00 | 1.00 | 1964 -> 132 |

---

## Commands

| Command | Purpose | Key Flags |
| :--- | :--- | :--- |
| `status` / `audit` | Show active global + workspace metadata footprint, heaviest items, and drift warnings | `--project`, `--budget-chars` |
| `migrate` | Organize global skills into Core + Library & disable unused plugins in `config.json` | `--dry-run`, `--yes`, `--keep-skill`, `--move-skill` |
| `scope` | Fingerprint a project and merge `.agents/skills.json`, `plugins.json`, and `agy-scoper.json` | `--project`, `--brief`, `--top`, `--min-score`, `--expand-home`, `--activate`, `--dry-run`, `--yes`, `--json` |
| `activate` | Enable `core_plugins` + project-matched plugins in `config.json` and disable all others | `--project`, `--dry-run`, `--yes` |
| `undo` | Verify SHA-256 backup checksums and restore global config & `scoper.json` | `--backup` |

---

## Safety Model
- **100% Local & Offline:** Zero network calls or telemetry; never reads `.env`, `*.key`, `*.pem`, or credentials.
- **Separate Consent & `--yes`:** `scope --activate` prompts separately for workspace `.agents/` writes and global `config.json` plugin activation. Passing `--yes` bypasses **both** interactive prompts (so the consent guarantee relies on the agent showing `--dry-run` output and getting explicit user approval first, as [SKILL.md](skills/agy-scoper/SKILL.md) instructs).
- **What IS Backed Up on `migrate`:** Primary skills being moved (`~/.gemini/config/skills/<moved>`), duplicate skill copies across other global roots (`duplicates/`), `~/.gemini/config/config.json`, `~/.gemini/scoper.json`, and colliding pre-existing library skills (`library_preexisting/`).
- **What is NOT Backed Up on `migrate`:** `~/.gemini/config/plugins/` (plugins are never moved, only toggled in `config.json`) and Core skills that stay in place.
- **Atomic Auto-Rollback & Conflict-Safe `undo`:** Writes use temp-file + `os.replace()`. `undo` verifies SHA-256 backup checksums before modifying any live file and preserves post-migration user edits to `config.json`, `scoper.json`, global skills, or `~/.gemini/library/` skills/plugins (printing a conflict warning instead of deleting or overwriting). When a migrated item overwrote a pre-existing library item and the live library copy was later edited, `undo` preserves the edited live copy and keeps the original pre-migration backup intact under `~/.gemini/backups/agy-scoper-<timestamp>/library_preexisting/`, reporting both paths. Legacy backups without `library_hash_version` compare against `config/` backup copies when available and conservatively preserve library items if unmodified state cannot be established. `activate` also backs up `config.json` before toggling plugins.
- **Plugin Identifier Matching:** Disabled-plugin checks match exact directory names and `plugin.json` `name` fields (no substring matching).
- See [SECURITY.md](SECURITY.md) for full details.

## Product Boundaries & Known Limitations
- **Skills Migrated, Plugins Toggled in Place:** `migrate` moves non-core skills into `~/.gemini/library/skills/`, while installed plugins remain in `~/.gemini/config/plugins/` and are enabled/disabled via `~/.gemini/config/config.json`.
- **Explicit or Agent-Assisted Activation (Not Automatic):** Project scoping (`scope`) and plugin toggling (`activate`) require an explicit CLI command or agent action; `agy-scoper` does not automatically detect project switches.
- **Single Global `config.json`:** Because `activate` writes to `~/.gemini/config/config.json`, running `activate` in Project A toggles plugins globally and can affect multiple open projects.
- **Lexical/BM25 Selection:** Matching is purely lexical (BM25 over extracted project tokens and skill/plugin metadata), not semantic AI understanding.
- **New Conversation Reload:** Antigravity only reloads `.agents/skills.json` and `config.json` at the start of a new conversation (for the current conversation, [SKILL.md](skills/agy-scoper/SKILL.md) instructs the agent to read newly scoped `SKILL.md` files directly via `read_file`).
- **Not Currently Managed:** Standalone global MCP servers (outside plugins), complete Rules management, and runtime token optimization are not currently implemented.
- **Budget Estimates:** `status` / `audit` estimates character/token load from skill/plugin metadata (configurable via `"budget_chars"` in `~/.gemini/scoper.json`); actual prompt size and eviction depend on Antigravity.

<details>
<summary><strong>Live Antigravity Compatibility (Verified on Windows, Antigravity 1.5.11)</strong></summary>

Verified against `agy.exe` `1.5.11` on Windows 11 using isolated disposable workspaces and an isolated `USERPROFILE` profile:

1. **`config.json` plugin toggling:** Antigravity reads `plugins.<name>.enabled` in `~/.gemini/config/config.json`. Setting `"enabled": true` loads the plugin's skills; setting `"enabled": false` unloads them. Existing metadata (`installedFrom`, `installProvenance`, `sidecars`, `userSettings`) is preserved.
2. **`.agents/skills.json` `path` entries:** Absolute Windows paths (including paths with spaces) and relative paths (`../...`) load cleanly. `~/`-prefixed paths are **not** expanded by Antigravity `1.5.11` on Windows, so `agy-scoper` writes absolute paths by default on Windows (`--expand-home` forces absolute paths on Linux/macOS).
3. **`include_only` & discovery depth:** Filters discovered skills by directory name one level deep (`nested_group/<skill>` is not loaded).
4. **`_managed_by` metadata key:** `"_managed_by": "agy-scoper"` in `entries` objects is tolerated without schema errors.

**Remaining Unverified / Platform Notes:**
- Live Antigravity runtimes on Linux and macOS have not been directly tested (existing `~/` defaults on POSIX are preserved).
- `.agents/plugins.json` mounting of plugins moved to `~/.gemini/library/plugins` has not been live-tested in `agy.exe` (`activate` toggles installed plugins in `~/.gemini/config/plugins` via `config.json`).

**Verification Checklist (Antigravity `1.5.11` on Windows):**
- [x] Disable/enable a plugin in `config.json` via `activate` and confirm Antigravity unloads/loads its skills.
- [x] Test `"~/"`-prefixed vs. absolute/relative `path` in `.agents/skills.json` (`~/` not expanded on Windows; default switched to absolute paths on Windows and re-verified live).
- [x] Confirm `include_only` loads only the listed skills (1-level deep).
- [x] Confirm `"_managed_by": "agy-scoper"` does not cause a schema error in `.agents/skills.json`.

</details>

---

## Contributing & License
Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).

```bash
python -m unittest discover -s tests -v
```

Licensed under the [Apache License, Version 2.0](LICENSE).
