#!/usr/bin/env python3
"""Antigravity Project Scoper (agy-scoper) CLI.

Organizes global Antigravity customizations into a lean Universal Core plus a
shared Stack/Domain Library, and scopes per-project `.agents/` manifests from
codebase and brief signals.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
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
