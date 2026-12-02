# Antigravity Project Scoper (`agy-scoper`)

Keep your global `~/.gemini/config/` lean and dynamically scope per-project `.agents/skills.json` and `.agents/plugins.json` manifests so Antigravity never pushes project-critical skills into *"excluded due to context budget limits"*.

## Why `agy-scoper`?
Installing multiple Antigravity plugins and skill packs causes every session to load dozens of unrelated skills, blowing past the customization context budget. `agy-scoper` solves this cleanly with **zero hardcoded rules**:

- **Zero Hardcoding**: Dynamically parses `SKILL.md` YAML frontmatter, `plugin.json` (+ bundled skills), and actual project manifests (`package.json`, `pubspec.yaml`, `pyproject.toml`, `Cargo.toml`, `go.mod`, `build.gradle*`, `wrangler.*`, `firebase.json`, `PRD.md`, `README.md`).
- **Pure-Python BM25 Ranking**: Ranks library skills and disabled plugins against your project fingerprint using stdlib-only BM25 — zero external `pip` dependencies (Python 3.9+).
- **User-Owned Core Config (`~/.gemini/scoper.json`)**: Stores your Core vs. Library preferences in `~/.gemini/scoper.json` with interactive overrides.
- **Consent-First Migration & Auto-Rollback**: Never modifies `~/.gemini/config/` without explicit approval, creates a timestamped backup (`~/.gemini/backups/agy-scoper-<timestamp>/`), disables non-core plugins safely in `config.json`, and rolls back automatically on any error.
- **1-Click `undo`**: Restores your previous global state byte-for-byte anytime.
- **Budget Inspector (`status` / `audit`)**: Estimates character/token footprint of active global + workspace customizations and flags budget overflow.

## Installation

### As an Antigravity Plugin (Recommended)
Clone this repository into your Antigravity plugins directory (or register its path in `~/.gemini/config/plugins.json`):
```bash
git clone https://github.com/<your-username>/agy-scoper.git ~/.gemini/config/plugins/agy-scoper
```
Once installed, `rules/AGENTS.md` automatically reminds the agent to scope your project right after `PRD.md` is finalized.

### Standalone CLI
Clone anywhere and run with Python 3.9+ (no `pip install` needed):
```bash
git clone https://github.com/<your-username>/agy-scoper.git
cd agy-scoper
```

## Quick Start

### 1. Check Your Current Budget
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
Undo anytime:
```bash
python skills/agy-scoper/scripts/agy_scoper.py undo
```

### 3. Scope Any Project
Preview BM25-ranked matches:
```bash
python skills/agy-scoper/scripts/agy_scoper.py scope --project /path/to/repo --dry-run
```
Write `.agents/skills.json` and `.agents/plugins.json`:
```bash
python skills/agy-scoper/scripts/agy_scoper.py scope --project /path/to/repo
```

## Safety & Privacy
- **100% Local & Offline**: No network requests or telemetry.
- **Secret-Safe**: Only reads an explicit allowlist of manifest and documentation files — never reads `.env`, `*.key`, `*.pem`, or credentials.
- **No Code Execution**: Parses `SKILL.md` and manifests strictly as text/JSON.

## Running Tests
```bash
python -m unittest discover -s tests -v
```

## License
[MIT](LICENSE)
