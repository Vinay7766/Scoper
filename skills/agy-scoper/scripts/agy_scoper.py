#!/usr/bin/env python3
"""Antigravity Project Scoper (agy-scoper) CLI.

Organizes global Antigravity customizations into a lean Universal Core plus a
shared Stack/Domain Library, and scopes per-project `.agents/` manifests from
codebase and brief signals.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
import re
import shutil
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

UNIVERSAL_CORE_SKILLS = frozenset(
    {
        "agy-customizations",
        "agy-scoper",
        "code-review-and-quality",
        "code-simplification",
        "context-engineering",
        "debugging-and-error-recovery",
        "git-commit-formatter",
        "git-workflow-and-versioning",
        "incremental-implementation",
        "planning-and-task-breakdown",
        "spec-driven-development",
        "test-driven-development",
        "using-agent-skills",
        "verification-loop",
    }
)

UNIVERSAL_CORE_PLUGINS = frozenset(
    {
        "agy-scoper",
    }
)

PLUGIN_MARKERS = (
    Path("plugin.json"),
    Path(".antigravity-plugin") / "plugin.json",
    Path(".gemini-plugin") / "plugin.json",
)


@dataclass(frozen=True)
class ScoperPaths:
    """Resolved filesystem paths for Antigravity config, library, and backups."""

    gemini_dir: Path
    config_dir: Path
    config_skills_dir: Path
    config_plugins_dir: Path
    config_json_path: Path
    library_dir: Path
    library_skills_dir: Path
    library_plugins_dir: Path
    backups_dir: Path

    @classmethod
    def from_gemini_dir(cls, gemini_dir: Optional[Path] = None) -> "ScoperPaths":
        """Build resolved paths from a `.gemini` root (defaults to `~/.gemini`)."""
        base = (gemini_dir or (Path.home() / ".gemini")).expanduser().resolve()
        config = base / "config"
        library = base / "library"
        return cls(
            gemini_dir=base,
            config_dir=config,
            config_skills_dir=config / "skills",
            config_plugins_dir=config / "plugins",
            config_json_path=config / "config.json",
            library_dir=library,
            library_skills_dir=library / "skills",
            library_plugins_dir=library / "plugins",
            backups_dir=base / "backups",
        )


@dataclass(frozen=True)
class ClassificationResult:
    """Partition of discovered global skills and plugins into core vs library."""

    core_skills: List[Path]
    library_skills: List[Path]
    core_plugins: List[Path]
    library_plugins: List[Path]


def _is_skill_dir(entry: Path) -> bool:
    return entry.is_dir() and (entry / "SKILL.md").is_file()


def _is_plugin_dir(entry: Path) -> bool:
    if not entry.is_dir():
        return False
    return any((entry / marker).is_file() for marker in PLUGIN_MARKERS)


def _discover_entries(root: Path, predicate) -> List[Path]:
    if not root.is_dir():
        return []
    entries = [p for p in root.iterdir() if predicate(p)]
    return sorted(entries, key=lambda p: p.name.lower())


def discover_skills(skills_dir: Path) -> List[Path]:
    """Return sorted skill directories under `skills_dir` containing `SKILL.md`."""
    return _discover_entries(skills_dir, _is_skill_dir)


def discover_plugins(plugins_dir: Path) -> List[Path]:
    """Return sorted plugin directories under `plugins_dir` with a plugin manifest."""
    return _discover_entries(plugins_dir, _is_plugin_dir)


def _partition_by_allowlist(items: Iterable[Path], allowlist: frozenset[str]) -> tuple[List[Path], List[Path]]:
    core: List[Path] = []
    library: List[Path] = []
    for item in items:
        if item.name in allowlist:
            core.append(item)
        else:
            library.append(item)
    return core, library


def classify_items(paths: ScoperPaths) -> ClassificationResult:
    """Classify global skills and plugins into Universal Core vs Stack Library."""
    skills = discover_skills(paths.config_skills_dir)
    plugins = discover_plugins(paths.config_plugins_dir)
    core_skills, library_skills = _partition_by_allowlist(skills, UNIVERSAL_CORE_SKILLS)
    core_plugins, library_plugins = _partition_by_allowlist(plugins, UNIVERSAL_CORE_PLUGINS)
    return ClassificationResult(
        core_skills=core_skills,
        library_skills=library_skills,
        core_plugins=core_plugins,
        library_plugins=library_plugins,
    )


@dataclass(frozen=True)
class MigrationPlan:
    """Planned migration from global config into shared library with backup."""

    paths: ScoperPaths
    classification: ClassificationResult
    backup_dir: Path
    timestamp: str


@dataclass(frozen=True)
class MigrationResult:
    """Outcome of executing (or declining) a MigrationPlan."""

    executed: bool
    moved_skills: List[str]
    moved_plugins: List[str]
    backup_dir: Optional[Path]


@dataclass(frozen=True)
class UndoResult:
    """Outcome of restoring a previous migration backup."""

    restored: bool
    backup_dir: Optional[Path]
    restored_skills: List[str]
    restored_plugins: List[str]


def build_migration_plan(paths: ScoperPaths, timestamp: Optional[str] = None) -> MigrationPlan:
    """Create a MigrationPlan without touching the filesystem."""
    ts = timestamp or datetime.now().strftime("%Y%m%d-%H%M%S")
    classification = classify_items(paths)
    backup_dir = paths.backups_dir / f"agy-scoper-{ts}"
    return MigrationPlan(
        paths=paths,
        classification=classification,
        backup_dir=backup_dir,
        timestamp=ts,
    )


def format_consent_preview(plan: MigrationPlan) -> str:
    """Render a human-readable consent preview for a MigrationPlan."""
    c = plan.classification
    lines = [
        "=== agy-scoper Global-to-Library Migration Preview ===",
        f"Backup location: {plan.backup_dir}",
        "",
        f"Universal Core skills staying global ({len(c.core_skills)}):",
    ]
    lines.extend(f"  [KEEP] {s.name}" for s in c.core_skills)
    lines.append("")
    lines.append(f"Stack/Domain skills moving to {plan.paths.library_skills_dir} ({len(c.library_skills)}):")
    lines.extend(f"  [MOVE] {s.name}" for s in c.library_skills)
    lines.append("")
    lines.append(f"Core plugins staying global ({len(c.core_plugins)}):")
    lines.extend(f"  [KEEP] {p.name}" for p in c.core_plugins)
    lines.append("")
    lines.append(f"Stack/Domain plugins moving to {plan.paths.library_plugins_dir} ({len(c.library_plugins)}):")
    lines.extend(f"  [MOVE] {p.name}" for p in c.library_plugins)
    return "\n".join(lines)


def _copy_if_exists(src: Path, dst: Path) -> None:
    if src.is_dir():
        shutil.copytree(src, dst, dirs_exist_ok=True)
    elif src.is_file():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def _move_items(items: Iterable[Path], target_root: Path) -> List[str]:
    moved: List[str] = []
    target_root.mkdir(parents=True, exist_ok=True)
    for item in items:
        dest = target_root / item.name
        if dest.exists():
            shutil.rmtree(dest)
        shutil.move(str(item), str(dest))
        moved.append(item.name)
    return moved


def execute_migration(plan: MigrationPlan, approved: bool = False) -> MigrationResult:
    """Back up global config and move stack items to library if approved."""
    if not approved:
        return MigrationResult(executed=False, moved_skills=[], moved_plugins=[], backup_dir=None)

    paths = plan.paths
    backup_config = plan.backup_dir / "config"
    backup_config.mkdir(parents=True, exist_ok=True)

    _copy_if_exists(paths.config_skills_dir, backup_config / "skills")
    _copy_if_exists(paths.config_plugins_dir, backup_config / "plugins")
    _copy_if_exists(paths.config_json_path, backup_config / "config.json")

    moved_skills = _move_items(plan.classification.library_skills, paths.library_skills_dir)
    moved_plugins = _move_items(plan.classification.library_plugins, paths.library_plugins_dir)

    manifest = {
        "timestamp": plan.timestamp,
        "moved_skills": moved_skills,
        "moved_plugins": moved_plugins,
    }
    (plan.backup_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    return MigrationResult(
        executed=True,
        moved_skills=moved_skills,
        moved_plugins=moved_plugins,
        backup_dir=plan.backup_dir,
    )


def _find_backup_dir(backups_dir: Path, backup_name: Optional[str] = None) -> Optional[Path]:
    if not backups_dir.is_dir():
        return None
    if backup_name:
        candidate = backups_dir / backup_name
        return candidate if candidate.is_dir() else None
    candidates = sorted(
        (p for p in backups_dir.iterdir() if p.is_dir() and p.name.startswith("agy-scoper-")),
        key=lambda p: p.name,
        reverse=True,
    )
    return candidates[0] if candidates else None


def _restore_dir_from_backup(backup_subdir: Path, target_dir: Path) -> None:
    if target_dir.exists():
        shutil.rmtree(target_dir)
    if backup_subdir.is_dir():
        shutil.copytree(backup_subdir, target_dir)


def execute_undo(paths: ScoperPaths, backup_name: Optional[str] = None) -> UndoResult:
    """Restore global config from the latest (or named) backup and clean moved library items."""
    backup_dir = _find_backup_dir(paths.backups_dir, backup_name)
    if backup_dir is None:
        return UndoResult(restored=False, backup_dir=None, restored_skills=[], restored_plugins=[])

    backup_config = backup_dir / "config"
    _restore_dir_from_backup(backup_config / "skills", paths.config_skills_dir)
    _restore_dir_from_backup(backup_config / "plugins", paths.config_plugins_dir)

    backup_cfg_json = backup_config / "config.json"
    if backup_cfg_json.is_file():
        shutil.copy2(backup_cfg_json, paths.config_json_path)

    manifest_path = backup_dir / "manifest.json"
    moved_skills: List[str] = []
    moved_plugins: List[str] = []
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        moved_skills = list(manifest.get("moved_skills", []))
        moved_plugins = list(manifest.get("moved_plugins", []))

    for name in moved_skills:
        target = paths.library_skills_dir / name
        if target.exists():
            shutil.rmtree(target)
    for name in moved_plugins:
        target = paths.library_plugins_dir / name
        if target.exists():
            shutil.rmtree(target)

    return UndoResult(
        restored=True,
        backup_dir=backup_dir,
        restored_skills=moved_skills,
        restored_plugins=moved_plugins,
    )


@dataclass(frozen=True)
class DomainRule:
    """Declarative detection and matching rules for a tech stack or domain."""

    name: str
    file_signals: Tuple[str, ...]
    keyword_pattern: str
    skill_prefixes: Tuple[str, ...]
    skill_exact: Tuple[str, ...]
    plugins: Tuple[str, ...]


DOMAIN_RULES: Tuple[DomainRule, ...] = (
    DomainRule(
        name="flutter",
        file_signals=("pubspec.yaml", "pubspec.lock", "lib/main.dart"),
        keyword_pattern=r"\b(flutter|dart|widget|pubspec)\b",
        skill_prefixes=("flutter-", "dart-"),
        skill_exact=(),
        plugins=("flutter",),
    ),
    DomainRule(
        name="cloudflare",
        file_signals=("wrangler.toml", "wrangler.jsonc", "wrangler.json"),
        keyword_pattern=r"\b(cloudflare|wrangler|workers|durable objects|d1|r2|kv)\b",
        skill_prefixes=("workers-", "cloudflare", "sandbox-"),
        skill_exact=("wrangler", "cf-cli", "agents-sdk", "artifacts", "basin", "durable-objects", "flagship", "frameworks-on-cloudflare", "gateway-workers", "k2", "nextjs-on-cloudflare", "turnstile-spin"),
        plugins=("cloudflare",),
    ),
    DomainRule(
        name="firebase",
        file_signals=("firebase.json", ".firebaserc", "firestore.rules"),
        keyword_pattern=r"\b(firebase|firestore|crashlytics|remote config)\b",
        skill_prefixes=("firebase-", "firestore-"),
        skill_exact=("extension-to-functions-codebase",),
        plugins=("firebase",),
    ),
    DomainRule(
        name="web",
        file_signals=("package.json", "tsconfig.json", "vite.config.ts", "vite.config.js", "next.config.js", "next.config.mjs", "next.config.ts", "index.html"),
        keyword_pattern=r"\b(next\.?js|react|vue|svelte|tailwind|frontend|web app|html|css|wcag|a11y|browser)\b",
        skill_prefixes=("frontend-", "browser-"),
        skill_exact=("modern-web-guidance", "web-perf", "chrome-extensions"),
        plugins=("chrome-devtools-plugin",),
    ),
    DomainRule(
        name="python",
        file_signals=("pyproject.toml", "requirements.txt", "setup.py", "Pipfile"),
        keyword_pattern=r"\b(python|pydantic|fastapi|django|flask|pytest)\b",
        skill_prefixes=(),
        skill_exact=("json-to-pydantic",),
        plugins=(),
    ),
    DomainRule(
        name="android",
        file_signals=("AndroidManifest.xml", "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts", "android"),
        keyword_pattern=r"\b(android|kotlin|jetpack compose|gradle|adb|avd)\b",
        skill_prefixes=("android-", "compose-"),
        skill_exact=(),
        plugins=("android-cli-plugin",),
    ),
    DomainRule(
        name="figma",
        file_signals=(),
        keyword_pattern=r"\b(figma|figjam|design-to-code)\b",
        skill_prefixes=("figma-",),
        skill_exact=(),
        plugins=("figma",),
    ),
    DomainRule(
        name="canva",
        file_signals=(),
        keyword_pattern=r"\b(canva|brand kit)\b",
        skill_prefixes=("canva-",),
        skill_exact=(),
        plugins=("canva",),
    ),
    DomainRule(
        name="gemini",
        file_signals=(),
        keyword_pattern=r"\b(gemini api|gemini-api|google genai|multimodal)\b",
        skill_prefixes=("gemini-",),
        skill_exact=(),
        plugins=("gemini-api",),
    ),
    DomainRule(
        name="mcp",
        file_signals=("mcp_config.json",),
        keyword_pattern=r"\b(mcp server|model context protocol)\b",
        skill_prefixes=("mcp-",),
        skill_exact=(),
        plugins=(),
    ),
    DomainRule(
        name="security",
        file_signals=(),
        keyword_pattern=r"\b(oauth|jwt|authentication|owasp|security audit)\b",
        skill_prefixes=("security-",),
        skill_exact=(),
        plugins=(),
    ),
    DomainRule(
        name="performance",
        file_signals=(),
        keyword_pattern=r"\b(core web vitals|lighthouse|profiling|performance optimization)\b",
        skill_prefixes=("performance-",),
        skill_exact=("web-perf",),
        plugins=(),
    ),
)

BRIEF_FILES = ("PRD.md", "README.md", "ARCHITECTURE.md")


def _read_brief_sources(project_dir: Path, extra_brief: str = "") -> str:
    chunks: List[str] = [extra_brief] if extra_brief else []
    for filename in BRIEF_FILES:
        candidate = project_dir / filename
        if candidate.is_file():
            chunks.append(candidate.read_text(encoding="utf-8", errors="ignore"))
    return "\n".join(chunks)


def detect_project_domains(project_dir: Path, brief_text: str = "") -> Dict[str, List[str]]:
    """Detect tech stacks/domains from project files and brief/spec text.

    Returns a mapping of domain name -> list of matched signal descriptions.
    """
    combined_brief = _read_brief_sources(project_dir, brief_text)
    detected: Dict[str, List[str]] = {}

    for rule in DOMAIN_RULES:
        reasons: List[str] = []
        for signal in rule.file_signals:
            if (project_dir / signal).exists():
                reasons.append(f"file:{signal}")
        if rule.keyword_pattern and combined_brief:
            match = re.search(rule.keyword_pattern, combined_brief, flags=re.IGNORECASE)
            if match:
                reasons.append(f"brief:{match.group(0)}")
        if reasons:
            detected[rule.name] = reasons

    return detected


def _matches_domain(item_name: str, rule: DomainRule, is_plugin: bool) -> bool:
    if is_plugin:
        return item_name in rule.plugins
    return item_name in rule.skill_exact or any(item_name.startswith(prefix) for prefix in rule.skill_prefixes)


@dataclass(frozen=True)
class ScopePlan:
    """Recommended `.agents/` manifests for a project."""

    project_dir: Path
    detected_domains: Dict[str, List[str]]
    recommended_skills: List[str]
    recommended_plugins: List[str]
    already_global_skills: List[str]
    already_global_plugins: List[str]
    library_total_skills: int
    library_total_plugins: int


@dataclass(frozen=True)
class ScopeApplyResult:
    """Outcome of applying (or declining) a ScopePlan."""

    written: bool
    skills_json_path: Optional[Path]
    plugins_json_path: Optional[Path]


def build_scope_plan(paths: ScoperPaths, project_dir: Path, brief_text: str = "") -> ScopePlan:
    """Analyze a project and compute minimal `.agents/` skill & plugin recommendations."""
    detected = detect_project_domains(project_dir, brief_text=brief_text)
    active_rules = [r for r in DOMAIN_RULES if r.name in detected]

    lib_skills = [p.name for p in discover_skills(paths.library_skills_dir)]
    lib_plugins = [p.name for p in discover_plugins(paths.library_plugins_dir)]
    global_skills = {p.name for p in discover_skills(paths.config_skills_dir)}
    global_plugins = {p.name for p in discover_plugins(paths.config_plugins_dir)}

    rec_skills = sorted(
        name
        for name in lib_skills
        if any(_matches_domain(name, rule, is_plugin=False) for rule in active_rules)
    )
    rec_plugins = sorted(
        name
        for name in lib_plugins
        if any(_matches_domain(name, rule, is_plugin=True) for rule in active_rules)
    )
    already_skills = sorted(
        name
        for name in global_skills
        if name not in UNIVERSAL_CORE_SKILLS
        and any(_matches_domain(name, rule, is_plugin=False) for rule in active_rules)
    )
    already_plugins = sorted(
        name
        for name in global_plugins
        if name not in UNIVERSAL_CORE_PLUGINS
        and any(_matches_domain(name, rule, is_plugin=True) for rule in active_rules)
    )

    return ScopePlan(
        project_dir=project_dir,
        detected_domains=detected,
        recommended_skills=rec_skills,
        recommended_plugins=rec_plugins,
        already_global_skills=already_skills,
        already_global_plugins=already_plugins,
        library_total_skills=len(lib_skills),
        library_total_plugins=len(lib_plugins),
    )


def format_scope_preview(plan: ScopePlan) -> str:
    """Render a human-readable preview of detected domains and `.agents/` manifests."""
    lines = [
        f"=== agy-scoper Project Scope Preview: {plan.project_dir} ===",
        "Detected domains:",
    ]
    if not plan.detected_domains:
        lines.append("  (none detected — only Universal Core skills will be active)")
    else:
        for domain, reasons in plan.detected_domains.items():
            lines.append(f"  - {domain}: {', '.join(reasons)}")

    lines.append("")
    lines.append(
        f"Library skills to enable ({len(plan.recommended_skills)} of {plan.library_total_skills}):"
    )
    lines.extend(f"  + {s}" for s in plan.recommended_skills)
    lines.append("")
    lines.append(
        f"Library plugins to enable ({len(plan.recommended_plugins)} of {plan.library_total_plugins}):"
    )
    lines.extend(f"  + {p}" for p in plan.recommended_plugins)
    if plan.already_global_skills or plan.already_global_plugins:
        lines.append("")
        lines.append("Already active globally (consider running `migrate` to save budget):")
        lines.extend(f"  * skill: {s}" for s in plan.already_global_skills)
        lines.extend(f"  * plugin: {p}" for p in plan.already_global_plugins)
    return "\n".join(lines)


def _render_manifest(library_subpath: str, items: Sequence[str]) -> str:
    entries = []
    if items:
        entries.append(
            {
                "path": library_subpath,
                "include_only": list(items),
            }
        )
    return json.dumps({"entries": entries}, indent=2) + "\n"


def apply_scope_plan(plan: ScopePlan, approved: bool = False) -> ScopeApplyResult:
    """Write `.agents/skills.json` and `.agents/plugins.json` if approved."""
    if not approved:
        return ScopeApplyResult(written=False, skills_json_path=None, plugins_json_path=None)

    agents_dir = plan.project_dir / ".agents"
    agents_dir.mkdir(parents=True, exist_ok=True)

    skills_path = agents_dir / "skills.json"
    plugins_path = agents_dir / "plugins.json"

    skills_path.write_text(
        _render_manifest("~/.gemini/library/skills", plan.recommended_skills),
        encoding="utf-8",
    )
    plugins_path.write_text(
        _render_manifest("~/.gemini/library/plugins", plan.recommended_plugins),
        encoding="utf-8",
    )
    return ScopeApplyResult(
        written=True,
        skills_json_path=skills_path,
        plugins_json_path=plugins_path,
    )
