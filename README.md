# Antigravity Project Scoper (`agy-scoper`)

Keep your global `~/.gemini/config/` lean and dynamically scope per-project `.agents/skills.json` and `.agents/plugins.json` manifests so Antigravity never pushes project-critical skills into *"excluded due to context budget limits"*.

## Features
- **Zero Hardcoding**: Dynamically parses `SKILL.md` YAML frontmatter, `plugin.json` (+ bundled skills), and actual project manifests (`package.json`, `pubspec.yaml`, `pyproject.toml`, `Cargo.toml`, `go.mod`, `build.gradle*`, `wrangler.*`, `firebase.json`, `PRD.md`, `README.md`).
- **Pure-Python BM25 Ranking**: Ranks library skills and plugins against your project fingerprint using stdlib-only BM25—zero external `pip` dependencies (Python 3.9+).
- **User-Owned Core Config (`~/.gemini/scoper.json`)**: Stores your Core vs. Library preferences in `~/.gemini/scoper.json` with interactive overrides.
- **Consent-First Migration & 1-Click Undo**: Never modifies `~/.gemini/config/` without explicit approval, and creates a timestamped backup (`~/.gemini/backups/agy-scoper-<timestamp>/`) for byte-for-byte `undo`.
- **Budget Inspector (`status` / `audit`)**: Estimates character/token footprint of active global + workspace customizations and flags budget overflow.

## Quick Start

### 1. Check Your Current Budget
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
Undo anytime:
```bash
python skills/agy-scoper/scripts/agy_scoper.py undo
```

### 3. Scope a Project
Preview BM25-ranked library matches:
```bash
python skills/agy-scoper/scripts/agy_scoper.py scope --project /path/to/repo --dry-run
```
Write `.agents/skills.json` and `.agents/plugins.json`:
```bash
python skills/agy-scoper/scripts/agy_scoper.py scope --project /path/to/repo
```

## Running Tests
```bash
python -m unittest discover -s tests -v
```
