# Antigravity Project Scoper (`agy-scoper`)

`agy-scoper` gives each Antigravity workspace a minimal, reproducible customization profile — keeping universal tooling global while activating only the stack-relevant skills and plugins a project needs.

## Features
- **Live Discovery & User-Extensible Heuristics**: Discovery is live and the skill/plugin catalog is never hardcoded; two small heuristic tables (workflow terms and file-extension languages) are user-extensible via `~/.gemini/scoper.json` (`extra_core_terms`, `extra_extension_tokens`).
- **Pure-Python BM25 Ranking**: Ranks library and disabled-plugin skills against your project's weighted structural & brief fingerprint using stdlib-only BM25—zero external `pip` dependencies (Python 3.9+).
- **Metadata-Driven Core vs. Library (`~/.gemini/scoper.json`)**: On `migrate`, `agy-scoper` generates an initial Core vs. Library suggestion from live `SKILL.md` / `plugin.json` metadata, lets you review/override any item in the consent preview, and saves your choices to `~/.gemini/scoper.json`.
- **Non-Destructive Workspace Merging**: `scope` preserves user-authored entries in `.agents/skills.json` and `.agents/plugins.json`, tags managed entries with `"_managed_by": "agy-scoper"`, and backs up existing files to `.agents/.agy-scoper-backup/` before writing.
- **Scope Drift Detection (`.agents/agy-scoper.json`) & Budget Inspector (`status` / `audit`)**: Stores a SHA-256 structural project fingerprint hash in `.agents/agy-scoper.json` when `scope` runs, and warns in `status` / `audit` if your manifests or languages change.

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
Undo anytime (verifies SHA-256 backup checksums before restoring):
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
Use `--expand-home` to write absolute paths instead of `~/...` if your environment does not expand `~/` in `.agents/` configs.

## Safety Model
- `--yes` bypasses the interactive terminal prompt, so the consent guarantee relies on the agent showing `--dry-run` output and getting explicit user approval first (as `skills/agy-scoper/SKILL.md` instructs).
- **What is backed up on `migrate`**: skills being moved (`~/.gemini/config/skills/<moved>`), `~/.gemini/config/config.json`, `~/.gemini/scoper.json`, and any pre-existing library skills with colliding names (`library_preexisting/`).
- **What is NOT backed up on `migrate`**: `~/.gemini/config/plugins/` (plugins are never moved, only toggled in `config.json`) and Core skills that stay in place.
- `undo` verifies backup SHA-256 checksums before modifying any live file and skips live files that were edited after migration (printing a warning).

## Compatibility Assumptions
> TODO: verify against a live Antigravity install.

1. `config.json` keys plugins by directory name (as a safeguard, `agy-scoper` writes both the directory name and `plugin.json` `name` when they differ).
2. `~/` is expanded in `.agents/skills.json` and `.agents/plugins.json` `path` entries (pass `--expand-home` to write absolute paths instead).
3. `include_only` filters discovered items by directory name one level deep.
4. Unknown keys (such as `"_managed_by": "agy-scoper"`) in `entries` objects are ignored by Antigravity.

### Manual Verification Checklist
- [ ] Disable a plugin in `config.json` and confirm Antigravity unloads its tools.
- [ ] Add a `"~/"`-prefixed `path` in `.agents/skills.json` and confirm Antigravity loads those skills in a new conversation.
- [ ] Confirm `include_only` loads only the listed skills.
- [ ] Confirm `"_managed_by": "agy-scoper"` does not cause a schema error in `.agents/skills.json`.

## Results

Evaluated on a synthetic 20-skill / 6-plugin fixture (`python tests/eval_scope.py`):

| Project | Chosen Skills & Plugins | Precision | Recall | Chars (Before -> After) |
| :--- | :--- | ---: | ---: | ---: |
| Flutter + Firebase | firebase, firebase-auth, firestore-queries, flutter | 1.00 | 0.57 | 1964 -> 370 |
| Cloudflare Worker TS | cloudflare, workers-edge, wrangler-deploy | 1.00 | 0.75 | 1964 -> 289 |
| Python CLI | cli-argparse, firebase, pydantic-schemas, python-dev | 0.75 | 0.75 | 1964 -> 347 |
| Empty Repo (README only) | readme-docs | 1.00 | 1.00 | 1964 -> 132 |

## Running Tests
```bash
python -m unittest discover -s tests -v
```
