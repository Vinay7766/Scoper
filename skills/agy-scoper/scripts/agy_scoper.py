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
import shutil
from typing import Iterable, List, Optional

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
