# Antigravity Project Scoper (`agy-scoper`)

`agy-scoper` gives each Antigravity workspace a minimal, reproducible customization profile — keeping universal tooling global while activating only the stack-relevant skills and plugins a project needs.

## Features
- **Zero Hardcoding**: Dynamically parses `SKILL.md` YAML frontmatter, `plugin.json` (+ bundled skills), and actual project manifests (`package.json`, `pubspec.yaml`, `pyproject.toml`, `Cargo.toml`, `go.mod`, `build.gradle*`, `wrangler.*`, `firebase.json`, `PRD.md`, `README.md`).
- **Pure-Python BM25 Ranking**: Ranks library and disabled-plugin skills against your project fingerprint using stdlib-only BM25—zero external `pip` dependencies (Python 3.9+).
- **Metadata-Driven Core vs. Library (`~/.gemini/scoper.json`)**: On `migrate`, `agy-scoper` generates an initial Core vs. Library suggestion from live `SKILL.md` / `plugin.json` metadata without hardcoded lists, lets you review/override any item in the consent preview, and saves your choices to `~/.gemini/scoper.json`.
- **Consent-First Migration, SHA-256 Backups & 1-Click Undo**: Never modifies `~/.gemini/config/` without explicit approval. Creates a timestamped backup (`~/.gemini/backups/agy-scoper-<timestamp>/`) with SHA-256 checksums, atomic file writes, automatic rollback on error, and byte-for-byte `undo` verification.
- **Scope Drift Detection (`.agents/agy-scoper.json`) & Budget Inspector (`status` / `audit`)**: Stores a SHA-256 project fingerprint hash in `.agents/agy-scoper.json` when `scope` runs, and warns in `status` / `audit` if your dependencies or briefs change (*"Scope drift detected — re-run `scope`"*).

## Quick Start

### 1. Check Your Current Budget & Drift
```bash
python skills/agy-scoper/scripts/agy_scoper.py status --project .
```

### 2. Organize Global Config into Core + Library
Preview first (read-only):
```bash
python skills/agy-scoper/scripts/agy_scoper.py migrate --dry-run
```
Apply with explicit consent (or use `--keep-skill` / `--move-skill` to customize):
```bash
python skills/agy-scoper/scripts/agy_scoper.py migrate
```
Undo anytime (verifies SHA-256 backup checksums):
```bash
python skills/agy-scoper/scripts/agy_scoper.py undo
```

### 3. Scope a Project
Preview BM25-ranked matches:
```bash
python skills/agy-scoper/scripts/agy_scoper.py scope --project /path/to/repo --dry-run
```
Write `.agents/skills.json`, `.agents/plugins.json`, and `.agents/agy-scoper.json`:
```bash
python skills/agy-scoper/scripts/agy_scoper.py scope --project /path/to/repo
```

## Running Tests
```bash
python -m unittest discover -s tests -v
```
