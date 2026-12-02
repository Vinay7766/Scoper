# Antigravity Project Scoper Rule (`agy-scoper`)

When starting implementation in a project—especially right after `PRD.md` or a project brief is finalized and before writing application code:

1. Check if `.agents/skills.json` and `.agents/plugins.json` already exist in the project root.
2. If they do not exist (or the project's stack/brief has changed significantly), activate the `agy-scoper` skill and run a preview (`scope --dry-run --json`) against the current project.
3. Present the ranked library skills/plugins (with BM25 matched terms and a quick semantic check) to the user for approval before writing `.agents/skills.json` and `.agents/plugins.json`.
4. **Same-conversation continuity**: Because Antigravity only reloads `.agents/skills.json` at the start of a new conversation, for the **remainder of the current conversation**, read the newly scoped `SKILL.md` files directly via `read_file` whenever those skills apply (do not ask the user to restart or open a new chat). Any future conversation in the project will load them automatically.
5. **Fallback for unmounted `.agents/skills.json`**: If `.agents/skills.json` exists in the workspace and any of its listed skills are not in `<skills>`, read `.agents/skills.json` and load the relevant `SKILL.md` files on demand via `read_file`.
6. Never run `migrate` without showing the full Consent Preview and getting explicit user confirmation.
