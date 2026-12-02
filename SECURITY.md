# Security Policy

## Privacy & Local Execution Guarantees
`agy-scoper` runs **100% locally and offline**:
- Zero network calls, telemetry, or external API requests.
- `extract_project_fingerprint()` only reads an explicit allowlist of project manifest and documentation filenames (`package.json`, `pubspec.yaml`, `pyproject.toml`, `PRD.md`, `README.md`, etc.) and **never** reads `.env`, `*.pem`, `*.key`, or credential files.
- Untrusted `SKILL.md`, `PRD.md`, and manifest files are parsed strictly as text/JSON without code execution.

## Reporting a Vulnerability
If you discover a security issue (such as unsafe path handling, unintended file deletion, or sensitive file exposure), please **do not** open a public issue with exploit details.

Instead, open a private security advisory on GitHub (`Security` -> `Advisories` -> `Report a vulnerability`) or contact the maintainer directly via GitHub.
