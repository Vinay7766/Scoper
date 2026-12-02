---
name: agy-scoper
description: >-
  Organize bloated global Antigravity skills/plugins (~/.gemini/config/) into a
  lean Universal Core + shared Library (~/.gemini/library/) with explicit
  consent and 1-click undo, and dynamically scope per-project .agents/skills.json
  and .agents/plugins.json manifests from live metadata and BM25 ranking.
---

# Antigravity Project Scoper (`agy-scoper`)

Use this skill when the user wants to:
- Clean up global customizations hitting Antigravity's context budget (`migrate`)
- Undo a previous migration (`undo`)
- Scope a new or existing project right after `PRD.md` / brief (`scope`)
- Inspect active global + workspace token/character footprint (`status` / `audit`)

## CLI Location

Run the standalone zero-dependency Python CLI bundled with this skill:

```bash
python skills/agy-scoper/scripts/agy_scoper.py <command> [options]
```

(If installed as a global plugin, resolve `skills/agy-scoper/scripts/agy_scoper.py` relative to the plugin root.)

## Workflows

### 1. Audit Budget (`status` / `audit`)
Run before migrating or when checking budget health:
```bash
python skills/agy-scoper/scripts/agy_scoper.py status --project /path/to/project
```

### 2. Safe Global-to-Library Migration (`migrate`)
1. Always run a `--dry-run` preview first:
   ```bash
   python skills/agy-scoper/scripts/agy_scoper.py migrate --dry-run
   ```
2. Present the **Consent Preview** to the user:
   - Universal Core items staying global
   - Stack/Domain items moving to `~/.gemini/library/`
   - Exact backup path (`~/.gemini/backups/agy-scoper-<timestamp>/`)
   - Note that their Core vs. Library choices will be saved to `~/.gemini/scoper.json`
3. Ask if they want to override any item (`--keep-skill`, `--move-skill`, `--keep-plugin`, `--move-plugin`).
4. **Only after explicit user confirmation**, run with `--yes` (and any overrides).

### 3. 1-Click Undo (`undo`)
To restore `~/.gemini/config/` and `~/.gemini/scoper.json` byte-for-byte from the latest backup:
```bash
python skills/agy-scoper/scripts/agy_scoper.py undo
```

### 4. Project Context Scoper (`scope`)
1. Run a JSON preview to inspect dynamic project fingerprint sources and BM25-ranked library matches:
   ```bash
   python skills/agy-scoper/scripts/agy_scoper.py scope --project /path/to/project --dry-run --json
   ```
2. Perform a **semantic review** of the BM25 results in chat:
   - Check `matched_terms` and `score` for each skill/plugin.
   - Drop any false positives and note any obvious gaps from `PRD.md` / codebase.
3. Present the recommended `.agents/skills.json` and `.agents/plugins.json` to the user.
4. **Only after user approval**, write the manifests:
   ```bash
   python skills/agy-scoper/scripts/agy_scoper.py scope --project /path/to/project --yes
   ```
5. **Continue in the same conversation**:
   - Antigravity only reloads `.agents/skills.json` at the start of a new conversation.
   - For the **remainder of the current conversation**, read the newly scoped `SKILL.md` files directly via `read_file` (from `~/.gemini/library/skills/<name>/SKILL.md` or `~/.gemini/config/plugins/<plugin>/skills/<name>/SKILL.md`) whenever those skills apply—so the user does not need to restart or open a new chat.
   - Inform the user that any future conversation in this project will load these scoped skills automatically.
6. **Fallback for unmounted `.agents/skills.json`**:
   - If `.agents/skills.json` exists in the workspace and any of its listed skills are not in `<skills>`, read `.agents/skills.json` and load the relevant `SKILL.md` files on demand via `read_file`.
