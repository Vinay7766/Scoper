# Antigravity Project Scoper Rule (`agy-scoper`)

When starting implementation in a project—especially right after `PRD.md` or a project brief is finalized and before writing application code:

1. Check if `.agents/skills.json` and `.agents/plugins.json` already exist in the project root.
2. If they do not exist (or the project's stack/brief has changed significantly), activate the `agy-scoper` skill and run a preview (`scope --dry-run --json`) against the current project.
3. Present the ranked library skills/plugins (with BM25 matched terms and a quick semantic check) to the user for approval before writing `.agents/skills.json` and `.agents/plugins.json`.
4. Never run `migrate` without showing the full Consent Preview and getting explicit user confirmation.
