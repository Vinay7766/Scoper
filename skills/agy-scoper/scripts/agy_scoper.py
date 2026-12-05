#!/usr/bin/env python3
"""Antigravity Project Scoper (agy-scoper) CLI.

Zero-hardcoding organizer and project scoper for Antigravity customizations:
1. Parses live SKILL.md frontmatter and plugin.json (+ bundled skills) metadata.
2. Stores user Core vs. Library preferences in `~/.gemini/scoper.json`.
3. Extracts dynamic project fingerprints from manifests & briefs, ranking
   library items with pure-Python BM25.
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple, Union

PLUGIN_MARKERS = (
    Path("plugin.json"),
    Path(".antigravity-plugin") / "plugin.json",
    Path(".gemini-plugin") / "plugin.json",
)

STOPWORDS = frozenset(
    {
        "a", "about", "all", "an", "and", "any", "are", "as", "at",
        "available", "be", "build", "but", "by", "can", "code", "create",
        "default", "do", "does", "each", "even", "every", "file", "files",
        "for", "from", "get", "has", "have", "help", "how", "if", "in",
        "into", "is", "it", "its", "json", "make", "more", "need", "needs",
        "new", "no", "not", "of", "on", "one", "only", "or", "other", "out",
        "project", "projects", "run", "set", "setup", "should", "so", "some",
        "such", "than", "that", "the", "then", "there", "these", "they", "this",
        "to", "update", "use", "used", "using", "user", "users", "vs", "was",
        "were", "what", "when", "which", "will", "with", "without", "work",
        "would", "write", "you", "your",
    }
)

WORKFLOW_SIGNAL_TERMS = frozenset(
    {
        "agy-scoper",
        "commit",
        "context",
        "debug",
        "debugging",
        "git",
        "incremental",
        "planning",
        "quality",
        "review",
        "scoper",
        "simplification",
        "spec",
        "tdd",
        "test-driven",
        "universal",
        "verification",
        "workflow",
    }
)

BRIEF_FILES = ("PRD.md", "README.md", "ARCHITECTURE.md")


@dataclass(frozen=True)
class ScoperPaths:
    """Resolved filesystem paths for Antigravity config, library, backups, and scoper.json."""

    gemini_dir: Path
    config_dir: Path
    config_skills_dir: Path
    config_plugins_dir: Path
    config_json_path: Path
    library_dir: Path
    library_skills_dir: Path
    library_plugins_dir: Path
    backups_dir: Path
    scoper_config_path: Path
    agents_skills_dir: Path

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
            scoper_config_path=base / "scoper.json",
            agents_skills_dir=base.parent / ".agents" / "skills",
        )

    def global_skill_dirs(self, extra_dirs: Sequence[Path] = ()) -> List[Path]:
        """Return deduplicated global skill root directories in priority order."""
        seen: Set[Path] = set()
        roots: List[Path] = []
        candidates = (
            self.config_skills_dir,
            self.gemini_dir / "skills",
            self.gemini_dir / "antigravity-cli" / "skills",
            self.agents_skills_dir,
            *extra_dirs,
        )
        for candidate in candidates:
            resolved = candidate.expanduser().resolve()
            if resolved not in seen:
                seen.add(resolved)
                roots.append(resolved)
        return roots


@dataclass(frozen=True)
class CatalogItem:
    """Live metadata for a discovered skill or plugin on disk."""

    kind: str  # "skill" or "plugin"
    dir_name: str
    name: str
    path: Path
    description: str
    searchable_text: str
    full_text: str = ""


@dataclass(frozen=True)
class ClassificationResult:
    """Partition of discovered global skills and plugins into core vs library."""

    core_skills: List[CatalogItem]
    library_skills: List[CatalogItem]
    core_plugins: List[CatalogItem]
    library_plugins: List[CatalogItem]
    from_user_config: bool
    duplicate_skills: List[CatalogItem] = field(default_factory=list)


def _is_skill_dir(entry: Path) -> bool:
    return entry.is_dir() and (entry / "SKILL.md").is_file()


def _find_plugin_manifest(entry: Path) -> Optional[Path]:
    if not entry.is_dir():
        return None
    for marker in PLUGIN_MARKERS:
        candidate = entry / marker
        if candidate.is_file():
            return candidate
    return None


def _discover_entries(root: Path, predicate) -> List[Path]:
    if not root.is_dir():
        return []
    return sorted((p for p in root.iterdir() if predicate(p)), key=lambda p: p.name.lower())


def discover_skills(skills_dir: Path) -> List[Path]:
    """Return sorted skill directories under `skills_dir` containing `SKILL.md`."""
    return _discover_entries(skills_dir, _is_skill_dir)


def discover_plugins(plugins_dir: Path) -> List[Path]:
    """Return sorted plugin directories under `plugins_dir` with a plugin manifest."""
    return _discover_entries(plugins_dir, lambda p: _find_plugin_manifest(p) is not None)


def _parse_yaml_frontmatter(text: str) -> Dict[str, str]:
    """Parse simple YAML frontmatter (single-line and >- / | multiline scalars)."""
    match = re.match(r"^---\s*\r?\n(.*?)\r?\n---", text, flags=re.DOTALL)
    if not match:
        return {}

    fields: Dict[str, str] = {}
    lines = match.group(1).splitlines()
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        kv = re.match(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$", line)
        if not kv:
            idx += 1
            continue
        key, raw_val = kv.group(1).strip(), kv.group(2).strip()
        if raw_val in (">-", ">", "|-", "|"):
            block_lines: List[str] = []
            idx += 1
            while idx < len(lines) and (lines[idx].startswith((" ", "\t")) or not lines[idx].strip()):
                if lines[idx].strip():
                    block_lines.append(lines[idx].strip())
                idx += 1
            fields[key] = " ".join(block_lines)
            continue
        fields[key] = raw_val.strip("\"'")
        idx += 1
    return fields


def _one_line_summary(text: str, max_chars: int = 160) -> str:
    """Return a concise single-line summary for BM25 indexing without body bloat."""
    cleaned = " ".join(text.split())
    if not cleaned:
        return ""
    first_sentence = re.split(r"(?<=[.!?])\s+", cleaned, maxsplit=1)[0]
    return first_sentence[:max_chars]


def parse_skill_metadata(skill_dir: Path) -> CatalogItem:
    """Parse a skill directory's `SKILL.md` frontmatter and fallback 1-line summary."""
    skill_md = skill_dir / "SKILL.md"
    raw = skill_md.read_text(encoding="utf-8", errors="ignore")
    fm = _parse_yaml_frontmatter(raw)
    name = fm.get("name") or skill_dir.name
    description = fm.get("description", "")
    if not description:
        body_lines = [
            ln.strip()
            for ln in raw.splitlines()
            if ln.strip() and not ln.strip().startswith(("---", "#"))
        ]
        description = _one_line_summary(body_lines[0]) if body_lines else ""
    searchable = f"{skill_dir.name} {name} {description}".strip()
    full_text = f"{name} {description}".strip()
    return CatalogItem(
        kind="skill",
        dir_name=skill_dir.name,
        name=name,
        path=skill_dir,
        description=description,
        searchable_text=searchable,
        full_text=full_text,
    )


def parse_plugin_metadata(plugin_dir: Path) -> CatalogItem:
    """Parse a plugin manifest and aggregate bundled skill names + 1-line descriptions."""
    manifest_path = _find_plugin_manifest(plugin_dir)
    name = plugin_dir.name
    description = ""
    raw_description = ""
    if manifest_path is not None:
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8", errors="ignore"))
            name = str(data.get("name") or plugin_dir.name)
            raw_description = str(data.get("description") or "")
            description = _one_line_summary(raw_description)
        except json.JSONDecodeError:
            pass

    bundled_parts: List[str] = []
    full_bundled_parts: List[str] = []
    bundled_skills_dir = plugin_dir / "skills"
    if bundled_skills_dir.is_dir():
        for skill_item in load_skill_catalog(bundled_skills_dir):
            short_desc = _one_line_summary(skill_item.description)
            bundled_parts.append(f"{skill_item.name} {short_desc}".strip())
            full_bundled_parts.append(f"{skill_item.name} {skill_item.description}".strip())

    searchable = " ".join(part for part in (plugin_dir.name, name, description, *bundled_parts) if part).strip()
    full_text = " ".join(part for part in (name, raw_description, *full_bundled_parts) if part).strip()
    return CatalogItem(
        kind="plugin",
        dir_name=plugin_dir.name,
        name=name,
        path=plugin_dir,
        description=description,
        searchable_text=searchable,
        full_text=full_text,
    )


def load_skill_catalog(skills_dir: Path) -> List[CatalogItem]:
    """Load live metadata for all skills under `skills_dir`."""
    return [parse_skill_metadata(p) for p in discover_skills(skills_dir)]


def load_plugin_catalog(plugins_dir: Path) -> List[CatalogItem]:
    """Load live metadata for all plugins under `plugins_dir`."""
    return [parse_plugin_metadata(p) for p in discover_plugins(plugins_dir)]


def find_duplicate_global_skills(
    paths: ScoperPaths,
    scoper_cfg: Optional[Mapping[str, object]] = None,
) -> List[CatalogItem]:
    """Return non-primary duplicate skill directories found in lower-priority global roots."""
    extra_paths: List[Path] = []
    if scoper_cfg and isinstance(scoper_cfg.get("extra_global_skill_dirs"), list):
        extra_paths = [Path(str(p)) for p in scoper_cfg["extra_global_skill_dirs"]]

    seen_names: Set[str] = set()
    duplicates: List[CatalogItem] = []
    for root in paths.global_skill_dirs(extra_paths):
        for item in load_skill_catalog(root):
            if item.dir_name in seen_names:
                duplicates.append(item)
            else:
                seen_names.add(item.dir_name)
    return duplicates


def load_global_skill_catalog(
    paths: ScoperPaths,
    scoper_cfg: Optional[Mapping[str, object]] = None,
) -> List[CatalogItem]:
    """Load deduplicated global skills across config/skills, .agents/skills, and extra dirs."""
    extra_paths: List[Path] = []
    if scoper_cfg and isinstance(scoper_cfg.get("extra_global_skill_dirs"), list):
        extra_paths = [Path(str(p)) for p in scoper_cfg["extra_global_skill_dirs"]]

    seen_names: Set[str] = set()
    items: List[CatalogItem] = []
    for root in paths.global_skill_dirs(extra_paths):
        for item in load_skill_catalog(root):
            if item.dir_name not in seen_names:
                seen_names.add(item.dir_name)
                items.append(item)
    return sorted(items, key=lambda i: i.dir_name.lower())


def load_scoper_config(paths: ScoperPaths) -> Optional[Dict[str, object]]:
    """Load `~/.gemini/scoper.json` if present."""
    if not paths.scoper_config_path.is_file():
        return None
    data = json.loads(paths.scoper_config_path.read_text(encoding="utf-8"))
    cfg: Dict[str, object] = {
        "core_skills": list(data.get("core_skills", [])),
        "core_plugins": list(data.get("core_plugins", [])),
    }
    if isinstance(data.get("extra_extension_tokens"), dict):
        cfg["extra_extension_tokens"] = {
            str(k).lower(): str(v) for k, v in data["extra_extension_tokens"].items()
        }
    if isinstance(data.get("extra_core_terms"), list):
        cfg["extra_core_terms"] = [str(t) for t in data["extra_core_terms"]]
    if isinstance(data.get("extra_global_skill_dirs"), list):
        cfg["extra_global_skill_dirs"] = [str(p) for p in data["extra_global_skill_dirs"]]
    if isinstance(data.get("budget_chars"), int):
        cfg["budget_chars"] = data["budget_chars"]
    return cfg


def _atomic_write_text(path: Path, content: str) -> None:
    """Atomically write UTF-8 text to `path` via a same-directory temp file + os.replace()."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(content)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        os.replace(str(tmp_path), str(path))
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _hash_tree(root: Path) -> Dict[str, str]:
    """Return relative POSIX path -> SHA-256 hex digest for all files under `root`."""
    if not root.is_dir():
        return {}
    hashes: Dict[str, str] = {}
    for entry in sorted(root.rglob("*")):
        if entry.is_file():
            hashes[entry.relative_to(root).as_posix()] = _sha256_file(entry)
    return hashes


def _hash_dir_digest(root: Path) -> str:
    """Compute a deterministic SHA-256 digest of a directory's structure, symlinks, and contents."""
    if not root.is_dir():
        return ""
    digest = hashlib.sha256()
    records: List[str] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        cur = Path(dirpath)
        for dname in sorted(dirnames):
            full = cur / dname
            rel = full.relative_to(root).as_posix()
            if full.is_symlink():
                records.append(f"L:{rel}->{os.readlink(full)}")
            else:
                records.append(f"D:{rel}")
        for fname in sorted(filenames):
            full = cur / fname
            rel = full.relative_to(root).as_posix()
            if full.is_symlink():
                records.append(f"L:{rel}->{os.readlink(full)}")
            elif full.is_file():
                records.append(f"F:{rel}:{_sha256_file(full)}")
    for rec in sorted(records):
        digest.update((rec + "\n").encode("utf-8"))
    return digest.hexdigest()


def save_scoper_config(
    paths: ScoperPaths,
    core_skills: Sequence[str],
    core_plugins: Sequence[str],
    extra_extension_tokens: Optional[Mapping[str, str]] = None,
    extra_core_terms: Optional[Sequence[str]] = None,
    budget_chars: Optional[int] = None,
    extra_global_skill_dirs: Optional[Sequence[str]] = None,
) -> Path:
    """Persist user Core vs. Library preferences to `~/.gemini/scoper.json`."""
    existing = load_scoper_config(paths) or {}
    payload: Dict[str, object] = {
        "core_skills": sorted(set(core_skills)),
        "core_plugins": sorted(set(core_plugins)),
    }
    ext_map = extra_extension_tokens if extra_extension_tokens is not None else existing.get("extra_extension_tokens")
    if ext_map:
        payload["extra_extension_tokens"] = dict(ext_map)
    core_terms = extra_core_terms if extra_core_terms is not None else existing.get("extra_core_terms")
    if core_terms:
        payload["extra_core_terms"] = list(core_terms)
    extra_dirs = (
        extra_global_skill_dirs
        if extra_global_skill_dirs is not None
        else existing.get("extra_global_skill_dirs")
    )
    if extra_dirs:
        payload["extra_global_skill_dirs"] = list(extra_dirs)
    b_chars = budget_chars if budget_chars is not None else existing.get("budget_chars")
    if b_chars is not None:
        payload["budget_chars"] = int(b_chars)
    _atomic_write_text(paths.scoper_config_path, json.dumps(payload, indent=2) + "\n")
    return paths.scoper_config_path


def _is_suggested_core(item: CatalogItem, extra_core_terms: Sequence[str] = ()) -> bool:
    if item.dir_name == "agy-scoper" or item.name == "agy-scoper":
        return True
    if item.kind == "plugin":
        return False
    lowered = item.searchable_text.lower()
    all_terms = set(WORKFLOW_SIGNAL_TERMS) | {t.lower() for t in extra_core_terms}
    stemmed_signals = {_stem(t) for t in all_terms if "-" not in t}
    matched: Set[str] = set(tokenize(item.searchable_text)) & stemmed_signals
    for hyphenated in (t for t in all_terms if "-" in t):
        if re.search(rf"\b{re.escape(hyphenated)}\b", lowered):
            matched.add(hyphenated)
    return len(matched) >= 2


def classify_items(
    paths: ScoperPaths,
    keep_skills: Sequence[str] = (),
    move_skills: Sequence[str] = (),
    keep_plugins: Sequence[str] = (),
    move_plugins: Sequence[str] = (),
    extra_core_terms: Sequence[str] = (),
) -> ClassificationResult:
    """Classify global skills & plugins using `scoper.json` or live metadata suggestions."""
    user_cfg = load_scoper_config(paths)
    skills = load_global_skill_catalog(paths, user_cfg)
    plugins = load_plugin_catalog(paths.config_plugins_dir)
    merged_extra = list(extra_core_terms)
    if user_cfg and isinstance(user_cfg.get("extra_core_terms"), list):
        merged_extra.extend(user_cfg["extra_core_terms"])  # type: ignore[arg-type]

    if user_cfg is not None:
        core_skill_set = set(user_cfg["core_skills"])  # type: ignore[arg-type]
        core_plugin_set = set(user_cfg["core_plugins"])  # type: ignore[arg-type]
    else:
        core_skill_set = {item.dir_name for item in skills if _is_suggested_core(item, merged_extra)}
        core_plugin_set = {item.dir_name for item in plugins if _is_suggested_core(item, merged_extra)}

    core_skill_set.update(keep_skills)
    core_skill_set.difference_update(move_skills)
    core_plugin_set.update(keep_plugins)
    core_plugin_set.difference_update(move_plugins)

    core_skills = [s for s in skills if s.dir_name in core_skill_set]
    library_skills = [s for s in skills if s.dir_name not in core_skill_set]
    core_plugins = [p for p in plugins if p.dir_name in core_plugin_set]
    library_plugins = [p for p in plugins if p.dir_name not in core_plugin_set]

    duplicate_skills = find_duplicate_global_skills(paths, user_cfg)
    return ClassificationResult(
        core_skills=core_skills,
        library_skills=library_skills,
        core_plugins=core_plugins,
        library_plugins=library_plugins,
        from_user_config=user_cfg is not None,
        duplicate_skills=duplicate_skills,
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
    verified_checksums: bool = False
    warnings: List[str] = field(default_factory=list)


def build_migration_plan(
    paths: ScoperPaths,
    timestamp: Optional[str] = None,
    keep_skills: Sequence[str] = (),
    move_skills: Sequence[str] = (),
    keep_plugins: Sequence[str] = (),
    move_plugins: Sequence[str] = (),
) -> MigrationPlan:
    """Create a MigrationPlan without touching the filesystem."""
    ts = timestamp or datetime.now().strftime("%Y%m%d-%H%M%S")
    classification = classify_items(
        paths,
        keep_skills=keep_skills,
        move_skills=move_skills,
        keep_plugins=keep_plugins,
        move_plugins=move_plugins,
    )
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
    source_label = "scoper.json" if c.from_user_config else "live metadata suggestion (will save to scoper.json)"
    lines = [
        "=== agy-scoper Global-to-Library Migration Preview ===",
        f"Classification source: {source_label}",
        f"Backup location: {plan.backup_dir}",
        "",
        f"Universal Core skills staying global ({len(c.core_skills)}):",
    ]
    lines.extend(f"  [KEEP] {s.dir_name}" for s in c.core_skills)
    lines.append("")
    lines.append(f"Stack/Domain skills moving to {plan.paths.library_skills_dir} ({len(c.library_skills)}):")
    lines.extend(f"  [MOVE] {s.dir_name}" for s in c.library_skills)
    lines.append("")
    lines.append(f"Core plugins staying enabled ({len(c.core_plugins)}):")
    lines.extend(f"  [KEEP] {p.dir_name}" for p in c.core_plugins)
    lines.append("")
    lines.append(f"Stack/Domain plugins to disable in config.json ({len(c.library_plugins)}):")
    if not c.from_user_config and c.library_plugins:
        lines.append(
            "  NOTE: No scoper.json exists yet; all non-agy-scoper plugins default to disabled in config.json "
            "(disabling their MCP servers, tools, and skills globally) unless kept with --keep-plugin <name>."
        )
    for p in c.library_plugins:
        mcp_note = " (has mcp_config.json)" if (p.path / "mcp_config.json").is_file() else ""
        lines.append(f"  [DISABLE] {p.dir_name}{mcp_note}")
    if c.duplicate_skills:
        primary_by_name = {s.dir_name: s for s in (*c.core_skills, *c.library_skills)}
        lines.append("")
        lines.append(f"Duplicate global skill copies to archive & remove ({len(c.duplicate_skills)}):")
        for d in c.duplicate_skills:
            primary = primary_by_name.get(d.dir_name)
            differs = primary is not None and _hash_dir_digest(d.path) != _hash_dir_digest(primary.path)
            if differs and primary is not None:
                lines.append(
                    f"  [DUPLICATE - DIFFERENT CONTENT!] {d.dir_name} ({d.path.parent}) "
                    f"— archived to backups/duplicates/ before removal; primary in {primary.path.parent}"
                )
            else:
                lines.append(
                    f"  [DUPLICATE - identical content] {d.dir_name} ({d.path.parent}) "
                    "— archived to backups/duplicates/ before removal"
                )
    return "\n".join(lines)


def _handle_remove_readonly(func, path, exc_info) -> None:
    """Clear read-only attribute on Windows (e.g. `.git/objects/pack/*.idx`) and retry."""
    os.chmod(path, stat.S_IWRITE)
    func(path)


def _rmtree_force(path: Path) -> None:
    """Recursively delete `path`, clearing read-only bits on Windows if needed."""
    if not path.exists():
        return
    try:
        shutil.rmtree(path, onexc=_handle_remove_readonly)
    except TypeError:
        shutil.rmtree(path, onerror=_handle_remove_readonly)


def _copy_if_exists(src: Path, dst: Path) -> None:
    if src.is_dir():
        shutil.copytree(src, dst, dirs_exist_ok=True)
    elif src.is_file():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def _move_items(
    items: Iterable[CatalogItem],
    target_root: Path,
    preexisting_backup_dir: Optional[Path] = None,
) -> Tuple[List[str], List[str]]:
    moved: List[str] = []
    preexisting: List[str] = []
    target_root.mkdir(parents=True, exist_ok=True)
    for item in items:
        dest = target_root / item.dir_name
        if dest.exists():
            if preexisting_backup_dir is not None:
                pre_dst = preexisting_backup_dir / item.dir_name
                if pre_dst.exists():
                    _rmtree_force(pre_dst)
                shutil.copytree(dest, pre_dst)
                preexisting.append(item.dir_name)
            _rmtree_force(dest)
        try:
            os.rename(item.path, dest)
        except OSError:
            shutil.copytree(item.path, dest)
            _rmtree_force(item.path)
        moved.append(item.dir_name)
    return moved, preexisting


def _disable_plugins_in_config_json(config_json_path: Path, plugin_names: Iterable[str]) -> List[str]:
    """Disable non-core plugins in `config.json` without losing unrelated keys."""
    names = list(plugin_names)
    if not names:
        return []
    data: Dict[str, object] = {}
    if config_json_path.is_file():
        try:
            loaded = json.loads(config_json_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"{config_json_path} is not valid JSON; refusing to modify it.") from exc
        if not isinstance(loaded, dict):
            raise RuntimeError(f"{config_json_path} must contain a top-level JSON object; refusing to modify it.")
        data = loaded
    plugins_map = data.get("plugins")
    if plugins_map is None:
        plugins_map = {}
    elif not isinstance(plugins_map, dict):
        raise RuntimeError(f"{config_json_path} 'plugins' field must be a JSON object; refusing to modify it.")
    for name in names:
        entry = plugins_map.get(name)
        if not isinstance(entry, dict):
            entry = {}
        entry["enabled"] = False
        plugins_map[name] = entry
    data["plugins"] = plugins_map
    _atomic_write_text(config_json_path, json.dumps(data, indent=2) + "\n")
    return names


def execute_migration(plan: MigrationPlan, approved: bool = False) -> MigrationResult:
    """Back up moved skills, config.json, and scoper.json; move skills; disable non-core plugins.

    Automatically rolls back to the backup if any step fails so no partial state remains.
    """
    if not approved:
        return MigrationResult(executed=False, moved_skills=[], moved_plugins=[], backup_dir=None)

    paths = plan.paths
    backup_config = plan.backup_dir / "config"
    backup_skills_dir = backup_config / "skills"
    backup_config.mkdir(parents=True, exist_ok=True)

    # B3: Back up only skills being moved, config.json, and scoper.json (not config/plugins/)
    for skill in plan.classification.library_skills:
        _copy_if_exists(skill.path, backup_skills_dir / skill.dir_name)
    _copy_if_exists(paths.config_json_path, backup_config / "config.json")
    scoper_existed = paths.scoper_config_path.is_file()
    _copy_if_exists(paths.scoper_config_path, plan.backup_dir / "scoper.json")

    duplicate_entries: List[Dict[str, str]] = []
    backup_dups_dir = plan.backup_dir / "duplicates"
    for idx, dup in enumerate(plan.classification.duplicate_skills, start=1):
        rel_name = f"{idx}_{dup.dir_name}"
        _copy_if_exists(dup.path, backup_dups_dir / rel_name)
        duplicate_entries.append(
            {
                "dir_name": dup.dir_name,
                "source_root": str(dup.path.parent),
                "backup_rel": f"duplicates/{rel_name}",
            }
        )

    checksums = _hash_tree(backup_config)
    scoper_backup_sha256 = (
        _sha256_file(plan.backup_dir / "scoper.json")
        if scoper_existed and (plan.backup_dir / "scoper.json").is_file()
        else ""
    )
    duplicate_checksums = _hash_tree(backup_dups_dir)
    skill_sources = {s.dir_name: str(s.path.parent) for s in plan.classification.library_skills}
    post_library_skill_hashes = {s.dir_name: _hash_dir_digest(s.path) for s in plan.classification.library_skills}
    manifest: Dict[str, object] = {
        "schema_version": 2,
        "library_hash_version": 1,
        "timestamp": plan.timestamp,
        "status": "in_progress",
        "moved_skills": [s.dir_name for s in plan.classification.library_skills],
        "skill_sources": skill_sources,
        "duplicate_entries": duplicate_entries,
        "duplicate_checksums": duplicate_checksums,
        "moved_plugins": [],
        "disabled_plugins": [p.dir_name for p in plan.classification.library_plugins],
        "preexisting_library": [],
        "preexisting_library_plugins": [],
        "post_library_skill_hashes": post_library_skill_hashes,
        "post_library_plugin_hashes": {},
        "scoper_existed": scoper_existed,
        "scoper_backup_sha256": scoper_backup_sha256,
        "checksums": checksums,
    }
    _atomic_write_text(plan.backup_dir / "manifest.json", json.dumps(manifest, indent=2) + "\n")

    try:
        preexisting_dir = plan.backup_dir / "library_preexisting" / "skills"
        moved_skills, preexisting_skills = _move_items(
            plan.classification.library_skills,
            paths.library_skills_dir,
            preexisting_backup_dir=preexisting_dir,
        )
        for dup in plan.classification.duplicate_skills:
            if dup.path.exists():
                _rmtree_force(dup.path)
        # C1: Disable both directory name and manifest name (if different) in config.json
        plugin_keys: List[str] = []
        for p in plan.classification.library_plugins:
            plugin_keys.append(p.dir_name)
            if p.name and p.name != p.dir_name:
                plugin_keys.append(p.name)
        disabled_plugins = _disable_plugins_in_config_json(paths.config_json_path, plugin_keys)

        save_scoper_config(
            paths,
            core_skills=[s.dir_name for s in plan.classification.core_skills],
            core_plugins=[p.dir_name for p in plan.classification.core_plugins],
        )

        manifest["status"] = "completed"
        manifest["moved_skills"] = moved_skills
        manifest["preexisting_library"] = preexisting_skills
        manifest["preexisting_library_checksums"] = _hash_tree(plan.backup_dir / "library_preexisting")
        manifest["post_config_json_sha256"] = (
            _sha256_file(paths.config_json_path) if paths.config_json_path.is_file() else ""
        )
        manifest["post_scoper_json_sha256"] = (
            _sha256_file(paths.scoper_config_path) if paths.scoper_config_path.is_file() else ""
        )
        _atomic_write_text(plan.backup_dir / "manifest.json", json.dumps(manifest, indent=2) + "\n")

        return MigrationResult(
            executed=True,
            moved_skills=moved_skills,
            moved_plugins=disabled_plugins,
            backup_dir=plan.backup_dir,
        )
    except Exception as exc:
        try:
            execute_undo(paths, backup_name=plan.backup_dir.name)
        except Exception as undo_exc:
            raise RuntimeError(
                f"Migration failed ({exc}); automatic rollback also failed ({undo_exc})."
            ) from exc
        raise RuntimeError(
            f"Migration failed safely and was automatically rolled back — nothing was changed. "
            f"Reason: {exc}"
        ) from exc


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


def _restore_entry_from_backup(
    entry: Path,
    dst: Path,
    backup_root: Path,
    warnings: List[str],
) -> List[Tuple[Path, str]]:
    """Restore a single backed-up directory or file to `dst`, warning on conflict."""
    restored: List[Tuple[Path, str]] = []
    dst.parent.mkdir(parents=True, exist_ok=True)
    if entry.is_dir():
        if not dst.exists():
            shutil.copytree(entry, dst)
            for f in entry.rglob("*"):
                if f.is_file():
                    rel_to_entry = f.relative_to(entry)
                    restored.append((dst / rel_to_entry, f.relative_to(backup_root).as_posix()))
        elif _hash_tree(entry) != _hash_tree(dst):
            warnings.append(f"Skipped restoring {dst.name}: live directory exists and differs from backup.")
    elif entry.is_file():
        if not dst.exists():
            shutil.copy2(entry, dst)
            restored.append((dst, entry.relative_to(backup_root).as_posix()))
        elif _sha256_file(entry) != _sha256_file(dst):
            warnings.append(f"Skipped restoring {dst.name}: live file exists and differs from backup.")
    return restored


def _restore_dir_from_backup(
    backup_subdir: Path,
    target_dir: Path,
    warnings: List[str],
    source_overrides: Optional[Mapping[str, str]] = None,
) -> List[Tuple[Path, str]]:
    """Restore entries from `backup_subdir` into `target_dir` (or per-entry `source_overrides`)."""
    restored: List[Tuple[Path, str]] = []
    if not backup_subdir.is_dir():
        return restored
    backup_root = backup_subdir.parent
    for entry in backup_subdir.iterdir():
        dest_root = Path(source_overrides[entry.name]) if (source_overrides and entry.name in source_overrides) else target_dir
        restored.extend(_restore_entry_from_backup(entry, dest_root / entry.name, backup_root, warnings))
    return restored


def _is_valid_sha256_hex(value: object) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value.lower())


def _undo_library_item(
    kind: str,
    name: str,
    target_dir: Path,
    expected_post_hash: Optional[str],
    pre_backup_src: Optional[Path],
    legacy_backup_copy: Optional[Path],
    has_v2_hash_schema: bool,
    warnings: List[str],
) -> None:
    """Safely remove or restore a library skill/plugin without destroying post-migration user edits."""
    pre_exists = pre_backup_src is not None and pre_backup_src.is_dir()

    if not target_dir.exists():
        if pre_exists:
            shutil.copytree(pre_backup_src, target_dir)  # type: ignore[arg-type]
        return

    if pre_exists and _hash_dir_digest(target_dir) == _hash_dir_digest(pre_backup_src):  # type: ignore[arg-type]
        return  # Already restored to pre-existing backup (idempotent)

    current_hash = _hash_dir_digest(target_dir)
    if expected_post_hash is not None:
        if not _is_valid_sha256_hex(expected_post_hash):
            if pre_exists:
                warnings.append(
                    f"Preserved library {kind} '{name}' at {target_dir} (invalid recorded hash); "
                    f"original backup remains at {pre_backup_src}."
                )
            else:
                warnings.append(
                    f"Preserved library {kind} '{name}' at {target_dir}: invalid recorded post-migration hash."
                )
            return
        if current_hash == expected_post_hash:
            _rmtree_force(target_dir)
            if pre_exists:
                shutil.copytree(pre_backup_src, target_dir)  # type: ignore[arg-type]
            return
        if pre_exists:
            warnings.append(
                f"Preserved modified library {kind} '{name}' at {target_dir}; "
                f"original pre-migration backup remains at {pre_backup_src}."
            )
        else:
            warnings.append(
                f"Preserved modified library {kind} '{name}' at {target_dir} (edited after migration)."
            )
        return

    # No expected_post_hash recorded for this item
    if not has_v2_hash_schema and not pre_exists and legacy_backup_copy is not None and legacy_backup_copy.is_dir():
        if current_hash == _hash_dir_digest(legacy_backup_copy):
            _rmtree_force(target_dir)
            return

    if pre_exists:
        warnings.append(
            f"Preserved library {kind} '{name}' at {target_dir} (cannot verify unmodified state); "
            f"original backup remains at {pre_backup_src}."
        )
    else:
        warnings.append(
            f"Preserved library {kind} '{name}' at {target_dir} (missing post-migration hash or modified)."
        )


def execute_undo(paths: ScoperPaths, backup_name: Optional[str] = None) -> UndoResult:
    """Verify backup integrity first, then restore config, scoper.json, and library items safely."""
    backup_dir = _find_backup_dir(paths.backups_dir, backup_name)
    if backup_dir is None:
        return UndoResult(restored=False, backup_dir=None, restored_skills=[], restored_plugins=[])

    backup_config = backup_dir / "config"
    manifest_path = backup_dir / "manifest.json"
    moved_skills: List[str] = []
    moved_plugins: List[str] = []
    preexisting_library: List[str] = []
    preexisting_library_plugins: List[str] = []
    skill_sources: Dict[str, str] = {}
    duplicate_entries: List[Dict[str, str]] = []
    duplicate_checksums: Dict[str, str] = {}
    post_lib_skill_hashes: Dict[str, str] = {}
    post_lib_plugin_hashes: Dict[str, str] = {}
    preexisting_checksums: Dict[str, str] = {}
    has_v2_hash_schema = False
    scoper_existed = False
    scoper_backup_sha256 = ""
    post_config_json_sha256 = ""
    post_scoper_json_sha256 = ""
    checksums: Dict[str, str] = {}
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Backup manifest {manifest_path} is malformed JSON; live files untouched.") from exc
        if not isinstance(manifest, dict):
            raise RuntimeError(f"Backup manifest {manifest_path} must be a JSON object; live files untouched.")
        moved_skills = list(manifest.get("moved_skills", []))
        moved_plugins = list(manifest.get("moved_plugins", []))
        preexisting_library = list(manifest.get("preexisting_library", []))
        preexisting_library_plugins = list(manifest.get("preexisting_library_plugins", []))
        scoper_existed = bool(manifest.get("scoper_existed", False))
        scoper_backup_sha256 = str(manifest.get("scoper_backup_sha256", ""))
        post_config_json_sha256 = str(manifest.get("post_config_json_sha256", ""))
        post_scoper_json_sha256 = str(manifest.get("post_scoper_json_sha256", ""))
        has_v2_hash_schema = "library_hash_version" in manifest or "post_library_skill_hashes" in manifest
        raw_sources = manifest.get("skill_sources")
        if isinstance(raw_sources, dict):
            skill_sources = {str(k): str(v) for k, v in raw_sources.items()}
        raw_dups = manifest.get("duplicate_entries")
        if isinstance(raw_dups, list):
            duplicate_entries = [dict(d) for d in raw_dups if isinstance(d, dict)]
        raw_dup_cs = manifest.get("duplicate_checksums")
        if isinstance(raw_dup_cs, dict):
            duplicate_checksums = {str(k): str(v) for k, v in raw_dup_cs.items()}
        raw_skill_hashes = manifest.get("post_library_skill_hashes")
        if isinstance(raw_skill_hashes, dict):
            post_lib_skill_hashes = {str(k): str(v) for k, v in raw_skill_hashes.items()}
        raw_plugin_hashes = manifest.get("post_library_plugin_hashes")
        if isinstance(raw_plugin_hashes, dict):
            post_lib_plugin_hashes = {str(k): str(v) for k, v in raw_plugin_hashes.items()}
        raw_pre_cs = manifest.get("preexisting_library_checksums")
        if isinstance(raw_pre_cs, dict):
            preexisting_checksums = {str(k): str(v) for k, v in raw_pre_cs.items()}
        raw_checksums = manifest.get("checksums")
        if isinstance(raw_checksums, dict):
            checksums = {str(k): str(v) for k, v in raw_checksums.items()}

    # B2: Verify backup copy integrity BEFORE touching any live file
    if checksums:
        for rel_posix, expected_hash in checksums.items():
            backup_file = backup_config / Path(rel_posix)
            if not backup_file.is_file() or _sha256_file(backup_file) != expected_hash:
                raise RuntimeError(f"Backup integrity check failed for {rel_posix}; live config untouched.")
    if duplicate_checksums:
        backup_dups_dir = backup_dir / "duplicates"
        for rel_posix, expected_hash in duplicate_checksums.items():
            backup_file = backup_dups_dir / Path(rel_posix)
            if not backup_file.is_file() or _sha256_file(backup_file) != expected_hash:
                raise RuntimeError(f"Duplicate backup integrity check failed for {rel_posix}; live config untouched.")
    if preexisting_checksums:
        backup_pre_dir = backup_dir / "library_preexisting"
        for rel_posix, expected_hash in preexisting_checksums.items():
            backup_file = backup_pre_dir / Path(rel_posix)
            if not backup_file.is_file() or _sha256_file(backup_file) != expected_hash:
                raise RuntimeError(f"Pre-existing library backup integrity check failed for {rel_posix}; live files untouched.")
    backup_scoper_json = backup_dir / "scoper.json"
    if scoper_existed and scoper_backup_sha256:
        if not backup_scoper_json.is_file() or _sha256_file(backup_scoper_json) != scoper_backup_sha256:
            raise RuntimeError("Backup integrity check failed for scoper.json; live config untouched.")

    warnings: List[str] = []
    restored_targets: List[Tuple[Path, str]] = []
    restored_targets.extend(
        _restore_dir_from_backup(
            backup_config / "skills",
            paths.config_skills_dir,
            warnings,
            source_overrides=skill_sources,
        )
    )
    restored_targets.extend(
        _restore_dir_from_backup(backup_config / "plugins", paths.config_plugins_dir, warnings)
    )
    for dup in duplicate_entries:
        dup_src = backup_dir / Path(dup.get("backup_rel", ""))
        dup_dst = Path(dup.get("source_root", "")) / dup.get("dir_name", "")
        if dup_src.is_dir() and dup.get("dir_name"):
            _restore_entry_from_backup(dup_src, dup_dst, backup_dir, warnings)

    backup_cfg_json = backup_config / "config.json"
    if backup_cfg_json.is_file():
        live_cfg_hash = _sha256_file(paths.config_json_path) if paths.config_json_path.is_file() else ""
        bak_cfg_hash = _sha256_file(backup_cfg_json)
        if (
            post_config_json_sha256
            and live_cfg_hash
            and live_cfg_hash != post_config_json_sha256
            and live_cfg_hash != bak_cfg_hash
        ):
            warnings.append("Skipped restoring config.json: live file was modified after migration.")
        else:
            shutil.copy2(backup_cfg_json, paths.config_json_path)
            restored_targets.append((paths.config_json_path, "config.json"))

    live_scoper_hash = _sha256_file(paths.scoper_config_path) if paths.scoper_config_path.is_file() else ""
    bak_scoper_hash = _sha256_file(backup_scoper_json) if backup_scoper_json.is_file() else ""
    if (
        post_scoper_json_sha256
        and live_scoper_hash
        and live_scoper_hash != post_scoper_json_sha256
        and (not scoper_existed or live_scoper_hash != bak_scoper_hash)
    ):
        warnings.append("Skipped restoring scoper.json: live file was modified after migration.")
    elif scoper_existed and backup_scoper_json.is_file():
        shutil.copy2(backup_scoper_json, paths.scoper_config_path)
    elif not scoper_existed and paths.scoper_config_path.exists():
        paths.scoper_config_path.unlink()

    pre_skills_dir = backup_dir / "library_preexisting" / "skills"
    pre_plugins_dir = backup_dir / "library_preexisting" / "plugins"
    pre_skill_set = set(preexisting_library)
    pre_plugin_set = set(preexisting_library_plugins)

    for name in sorted(set(moved_skills) | pre_skill_set):
        _undo_library_item(
            kind="skill",
            name=name,
            target_dir=paths.library_skills_dir / name,
            expected_post_hash=post_lib_skill_hashes.get(name),
            pre_backup_src=(pre_skills_dir / name) if name in pre_skill_set else None,
            legacy_backup_copy=backup_config / "skills" / name,
            has_v2_hash_schema=has_v2_hash_schema,
            warnings=warnings,
        )

    for name in sorted(set(moved_plugins) | pre_plugin_set):
        _undo_library_item(
            kind="plugin",
            name=name,
            target_dir=paths.library_plugins_dir / name,
            expected_post_hash=post_lib_plugin_hashes.get(name),
            pre_backup_src=(pre_plugins_dir / name) if name in pre_plugin_set else None,
            legacy_backup_copy=backup_config / "plugins" / name,
            has_v2_hash_schema=has_v2_hash_schema,
            warnings=warnings,
        )

    # B2: Verify checksums of ONLY the files that undo actually restored
    verified = False
    if checksums:
        for live_file, rel_posix in restored_targets:
            expected_hash = checksums.get(rel_posix)
            if expected_hash:
                if not live_file.is_file() or _sha256_file(live_file) != expected_hash:
                    raise RuntimeError(f"Restored file checksum mismatch for {rel_posix}")
        verified = True

    return UndoResult(
        restored=True,
        backup_dir=backup_dir,
        restored_skills=moved_skills,
        restored_plugins=moved_plugins,
        verified_checksums=verified,
        warnings=warnings,
    )


STEM_EXCEPTIONS = frozenset(
    {
        "aws", "css", "devops", "https", "ios", "linux", "macos", "nextjs",
        "postgres", "redis", "tailwindcss", "windows",
    }
)


def _stem(token: str) -> str:
    """Apply lightweight deterministic suffix stripping for BM25 matching.

    Rules (in order):
    - `ies` -> `y` when stem >= 3 chars
    - `ing` -> `` when stem >= 3 chars
    - `ed` -> `` when stem >= 3 chars
    - `es` -> `` only when token > 4 chars and stem >= 3 chars
    - `s` -> `` only when token > 4 chars, not ending in `ss`, and stem >= 3 chars
    Short tokens (<= 4 chars for s/es) and `STEM_EXCEPTIONS` are left intact.
    """
    if token in STEM_EXCEPTIONS:
        return token
    if token.endswith("ies") and len(token) - 3 >= 3:
        return token[:-3] + "y"
    if token.endswith("ing") and len(token) - 3 >= 3:
        return token[:-3]
    if token.endswith("ed") and len(token) - 2 >= 3:
        return token[:-2]
    if len(token) > 4 and token.endswith("es") and len(token) - 2 >= 3:
        return token[:-2]
    if len(token) > 4 and token.endswith("s") and not token.endswith("ss") and len(token) - 1 >= 3:
        return token[:-1]
    return token


def tokenize(text: str) -> List[str]:
    """Lowercase alphanumeric tokenization with lightweight suffix stemming."""
    raw = re.findall(r"[a-z0-9]+", text.lower())
    return [_stem(tok) for tok in raw if len(tok) > 1 and not tok.isdigit() and tok not in STOPWORDS]


@dataclass(frozen=True)
class ProjectFingerprint:
    """Extracted query tokens, weighted terms, and source descriptions for a project."""

    tokens: List[str]
    sources: List[str]
    structural_tokens: List[str] = field(default_factory=list)
    structural_sources: List[str] = field(default_factory=list)
    prose_tokens: List[str] = field(default_factory=list)
    weighted_tokens: Dict[str, float] = field(default_factory=dict)


def _extract_json_manifest_tokens(path: Path) -> List[str]:
    raw = path.read_text(encoding="utf-8", errors="ignore")
    cleaned = re.sub(r"//.*?$|/\*.*?\*/", "", raw, flags=re.MULTILINE | re.DOTALL)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        return tokenize(raw)

    parts: List[str] = []
    for key in ("name", "description"):
        if isinstance(data.get(key), str):
            parts.append(data[key])
    for dep_key in ("dependencies", "devDependencies", "peerDependencies", "mcpServers"):
        deps = data.get(dep_key)
        if isinstance(deps, dict):
            parts.extend(deps.keys())
    for top_key, top_val in data.items():
        if isinstance(top_val, (dict, list)) and top_key not in ("dependencies", "devDependencies", "peerDependencies"):
            parts.append(top_key)
    return tokenize(" ".join(parts))


def _extract_text_manifest_tokens(path: Path) -> List[str]:
    return tokenize(path.read_text(encoding="utf-8", errors="ignore"))


IGNORED_PROJECT_DIRS = frozenset(
    {
        ".agents", ".dart_tool", ".git", ".gradle", ".idea", ".next", ".venv",
        ".vscode", "__pycache__", "build", "dist", "node_modules", "target", "venv",
    }
)

EXTENSION_LANGUAGE_TOKENS = {
    ".c": "c",
    ".cc": "cpp",
    ".cpp": "cpp",
    ".cs": "csharp",
    ".css": "css",
    ".dart": "dart",
    ".go": "go",
    ".h": "cpp",
    ".html": "html",
    ".java": "java",
    ".js": "javascript",
    ".jsx": "javascript",
    ".kt": "kotlin",
    ".kts": "kotlin",
    ".php": "php",
    ".py": "python",
    ".rb": "ruby",
    ".rs": "rust",
    ".scss": "css",
    ".sh": "shell",
    ".sql": "sql",
    ".svelte": "svelte",
    ".swift": "swift",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".vue": "vue",
}


def _scan_codebase_structure(
    project_dir: Path,
    max_depth: int = 3,
    extra_extension_tokens: Optional[Mapping[str, str]] = None,
    max_files: int = 5000,
) -> Tuple[List[str], List[str], bool]:
    """Collect top-level directory tokens and detected language tokens from file extensions."""
    dir_tokens: List[str] = []
    lang_set: Set[str] = set()
    truncated = False

    if not project_dir.is_dir():
        return dir_tokens, [], truncated

    ext_map = dict(EXTENSION_LANGUAGE_TOKENS)
    if extra_extension_tokens:
        for ext, tok in extra_extension_tokens.items():
            norm_ext = ext.lower() if ext.startswith(".") else f".{ext.lower()}"
            ext_map[norm_ext] = tok

    for entry in sorted(project_dir.iterdir(), key=lambda p: p.name.lower()):
        if entry.is_dir() and entry.name not in IGNORED_PROJECT_DIRS and not entry.name.startswith("."):
            dir_tokens.extend(tokenize(entry.name))

    files_seen = 0

    def _walk(current: Path, depth: int) -> None:
        nonlocal files_seen, truncated
        if depth > max_depth or truncated:
            return
        try:
            entries = list(current.iterdir())
        except OSError:
            return
        for entry in entries:
            if truncated:
                return
            if entry.is_dir():
                if entry.name not in IGNORED_PROJECT_DIRS and not entry.name.startswith("."):
                    _walk(entry, depth + 1)
            elif entry.is_file():
                files_seen += 1
                if files_seen > max_files:
                    truncated = True
                    return
                lang = ext_map.get(entry.suffix.lower())
                if lang:
                    lang_set.add(lang)

    _walk(project_dir, 0)
    return dir_tokens, sorted(lang_set), truncated


def _merge_weights(target: Dict[str, float], terms: Iterable[str], weight: float) -> None:
    for term in terms:
        if weight > target.get(term, 0.0):
            target[term] = weight


def extract_project_fingerprint(
    project_dir: Path,
    brief_text: str = "",
    scoper_config: Optional[Mapping[str, object]] = None,
) -> ProjectFingerprint:
    """Extract dynamic project context with explicit per-source weights."""
    tokens: List[str] = []
    sources: List[str] = []
    structural_tokens: List[str] = []
    structural_sources: List[str] = []
    weighted: Dict[str, float] = {}

    extra_ext: Optional[Mapping[str, str]] = None
    if scoper_config and isinstance(scoper_config.get("extra_extension_tokens"), Mapping):
        extra_ext = scoper_config["extra_extension_tokens"]  # type: ignore[assignment]

    dir_tokens, lang_tokens, truncated = _scan_codebase_structure(
        project_dir, extra_extension_tokens=extra_ext
    )
    if truncated:
        sources.append("truncated:true")
    if dir_tokens:
        src = f"dirs:{','.join(sorted(set(dir_tokens)))}"
        sources.append(src)
        structural_sources.append(src)
        structural_tokens.extend(sorted(set(dir_tokens)))
        tokens.extend(dir_tokens * 2)
        _merge_weights(weighted, dir_tokens, 2.0)
    if lang_tokens:
        src = f"langs:{','.join(lang_tokens)}"
        sources.append(src)
        structural_sources.append(src)
        structural_tokens.extend(lang_tokens)
        tokens.extend(lang_tokens * 3)
        _merge_weights(weighted, lang_tokens, 3.0)

    scan_roots: List[Tuple[Path, str]] = [(project_dir, "")]
    if project_dir.is_dir():
        for entry in sorted(project_dir.iterdir(), key=lambda p: p.name.lower()):
            if entry.is_dir() and entry.name not in IGNORED_PROJECT_DIRS and not entry.name.startswith("."):
                scan_roots.append((entry, f"{entry.name}/"))

    json_manifests = ("package.json", "firebase.json", ".firebaserc", "wrangler.json", "wrangler.jsonc", "mcp_config.json")
    text_manifests = (
        "pubspec.yaml",
        "pyproject.toml",
        "requirements.txt",
        "Cargo.toml",
        "go.mod",
        "wrangler.toml",
        "build.gradle",
        "build.gradle.kts",
        "AndroidManifest.xml",
    )

    for scan_dir, prefix in scan_roots:
        for fname in json_manifests:
            fpath = scan_dir / fname
            if fpath.is_file():
                extracted = _extract_json_manifest_tokens(fpath)
                src = f"manifest:{prefix}{fname}"
                sources.append(src)
                structural_sources.append(src)
                structural_tokens.extend(sorted(set(extracted)))
                tokens.extend(extracted * 4)
                _merge_weights(weighted, extracted, 4.0)

        for fname in text_manifests:
            fpath = scan_dir / fname
            if fpath.is_file():
                extracted = _extract_text_manifest_tokens(fpath)
                src = f"manifest:{prefix}{fname}"
                sources.append(src)
                structural_sources.append(src)
                structural_tokens.extend(sorted(set(extracted)))
                tokens.extend(extracted * 4)
                _merge_weights(weighted, extracted, 4.0)

    prose_terms: Set[str] = set()
    for fname in BRIEF_FILES:
        fpath = project_dir / fname
        if fpath.is_file():
            prose_terms.update(tokenize(fpath.read_text(encoding="utf-8", errors="ignore")))
            sources.append(f"brief:{fname}")

    if brief_text:
        prose_terms.update(tokenize(brief_text))
        sources.append("brief:inline")

    sorted_prose = sorted(prose_terms)
    tokens.extend(sorted_prose)
    _merge_weights(weighted, sorted_prose, 1.0)

    return ProjectFingerprint(
        tokens=tokens,
        sources=sources,
        structural_tokens=sorted(set(structural_tokens)),
        structural_sources=structural_sources,
        prose_tokens=sorted_prose,
        weighted_tokens=weighted,
    )


@dataclass(frozen=True)
class ScoredMatch:
    """BM25-ranked catalog item with matched query terms."""

    item: CatalogItem
    score: float
    matched_terms: List[str]


def score_catalog_bm25(
    query_tokens: Union[Sequence[str], Mapping[str, float]],
    catalog: Sequence[CatalogItem],
    top_k: int = 5,
    min_score: float = 1.5,
    k1: float = 1.5,
    b: float = 0.75,
    relative_cutoff: float = 0.52,
    min_keep: int = 2,
) -> List[ScoredMatch]:
    """Rank catalog items against `query_tokens` (sequence or weighted map) using BM25."""
    if not query_tokens or not catalog:
        return []

    if isinstance(query_tokens, Mapping):
        query_weights: Dict[str, float] = {k: float(v) for k, v in query_tokens.items() if float(v) > 0}
    else:
        query_weights = {k: float(min(v, 3)) for k, v in Counter(query_tokens).items()}

    if not query_weights:
        return []

    docs_tokens: List[List[str]] = [tokenize(item.searchable_text) for item in catalog]
    n_docs = len(docs_tokens)
    avgdl = sum(len(dt) for dt in docs_tokens) / n_docs if n_docs else 1.0
    avgdl = max(avgdl, 1.0)

    df: Counter[str] = Counter()
    doc_tfs: List[Counter[str]] = []
    for dt in docs_tokens:
        tf = Counter(dt)
        doc_tfs.append(tf)
        for term in tf:
            df[term] += 1

    matches: List[ScoredMatch] = []

    for item, dt, tf in zip(catalog, docs_tokens, doc_tfs):
        dl = len(dt)
        score = 0.0
        matched: List[str] = []
        for q_term, q_weight in query_weights.items():
            term_tf = tf.get(q_term, 0)
            if term_tf == 0:
                continue
            matched.append(q_term)
            doc_freq = df.get(q_term, 0)
            idf = math.log(1.0 + (n_docs - doc_freq + 0.5) / (doc_freq + 0.5))
            denom = term_tf + k1 * (1.0 - b + b * (dl / avgdl))
            tf_norm = (term_tf * (k1 + 1.0)) / denom
            score += idf * tf_norm * q_weight

        if score >= min_score and matched:
            matches.append(ScoredMatch(item=item, score=round(score, 4), matched_terms=sorted(set(matched))))

    matches.sort(key=lambda m: (-m.score, m.item.dir_name.lower()))
    if matches and relative_cutoff > 0:
        threshold = matches[0].score * relative_cutoff
        filtered = [m for m in matches if m.score >= threshold]
        matches = filtered if len(filtered) >= min_keep else matches[:min_keep]
    return matches[:top_k]


def compute_fingerprint_hash(fingerprint: ProjectFingerprint) -> str:
    """Compute a deterministic SHA-256 hash of structural project signals only (excludes prose)."""
    payload = json.dumps(
        {
            "sources": list(fingerprint.structural_sources),
            "tokens": list(fingerprint.structural_tokens),
        },
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ScopePlan:
    """Recommended `.agents/` manifests for a project."""

    project_dir: Path
    fingerprint: ProjectFingerprint
    skill_matches: List[ScoredMatch]
    plugin_matches: List[ScoredMatch]
    recommended_skills: List[str]
    recommended_plugins: List[str]
    library_recommended_plugins: List[str]
    disabled_plugin_skill_paths: List[str]
    disabled_plugin_mcp_notes: List[str]
    library_total_skills: int
    library_total_plugins: int
    paths: Optional[ScoperPaths] = None


@dataclass(frozen=True)
class ScopeApplyResult:
    """Outcome of applying (or declining) a ScopePlan."""

    written: bool
    skills_json_path: Optional[Path]
    plugins_json_path: Optional[Path]


def build_scope_plan(
    paths: ScoperPaths,
    project_dir: Path,
    brief_text: str = "",
    top_k: int = 10,
    min_score: float = 1.5,
) -> ScopePlan:
    """Analyze a project dynamically and rank library + disabled-plugin items with BM25."""
    scoper_cfg = load_scoper_config(paths)
    fingerprint = extract_project_fingerprint(project_dir, brief_text=brief_text, scoper_config=scoper_cfg)
    lib_skills = load_skill_catalog(paths.library_skills_dir)
    lib_plugins = load_plugin_catalog(paths.library_plugins_dir)
    disabled = _disabled_plugins(paths.config_json_path)
    core_plugin_names = set(scoper_cfg.get("core_plugins", [])) if isinstance(scoper_cfg, dict) else set()
    config_candidate_plugins = [
        p for p in load_plugin_catalog(paths.config_plugins_dir) if p.dir_name not in core_plugin_names
    ]
    candidate_plugins = lib_plugins + config_candidate_plugins

    skill_matches = score_catalog_bm25(fingerprint.weighted_tokens, lib_skills, top_k=top_k, min_score=min_score)
    plugin_matches = score_catalog_bm25(fingerprint.weighted_tokens, candidate_plugins, top_k=top_k, min_score=min_score)

    lib_plugin_names: List[str] = []
    disabled_skill_paths: List[str] = []
    disabled_mcp_notes: List[str] = []
    for match in plugin_matches:
        if match.item.path.parent == paths.library_plugins_dir:
            lib_plugin_names.append(match.item.dir_name)
        elif match.item.path.parent == paths.config_plugins_dir and _is_plugin_disabled(match.item, disabled):
            if discover_skills(match.item.path / "skills"):
                disabled_skill_paths.append(f"~/.gemini/config/plugins/{match.item.dir_name}/skills")
            if (match.item.path / "mcp_config.json").is_file():
                disabled_mcp_notes.append(match.item.dir_name)

    return ScopePlan(
        project_dir=project_dir,
        fingerprint=fingerprint,
        skill_matches=skill_matches,
        plugin_matches=plugin_matches,
        recommended_skills=[m.item.dir_name for m in skill_matches],
        recommended_plugins=[m.item.dir_name for m in plugin_matches],
        library_recommended_plugins=lib_plugin_names,
        disabled_plugin_skill_paths=disabled_skill_paths,
        disabled_plugin_mcp_notes=disabled_mcp_notes,
        library_total_skills=len(lib_skills),
        library_total_plugins=len(candidate_plugins),
        paths=paths,
    )


def format_scope_preview(plan: ScopePlan) -> str:
    """Render a human-readable BM25 scope preview for semantic review."""
    lines = [
        f"=== agy-scoper Project Scope Preview: {plan.project_dir} ===",
        f"Fingerprint sources: {', '.join(plan.fingerprint.sources) or '(none)'}",
        "",
        f"Ranked library skills ({len(plan.skill_matches)} of {plan.library_total_skills}):",
    ]
    for m in plan.skill_matches:
        lines.append(f"  + {m.item.dir_name} (score={m.score:.2f}, terms={', '.join(m.matched_terms)})")
    lines.append("")
    lines.append(f"Ranked library/disabled plugins ({len(plan.plugin_matches)} of {plan.library_total_plugins}):")
    for m in plan.plugin_matches:
        lines.append(f"  + {m.item.dir_name} (score={m.score:.2f}, terms={', '.join(m.matched_terms)})")
    if plan.disabled_plugin_skill_paths:
        lines.append("")
        lines.append("Disabled plugin skills to mount in .agents/skills.json:")
        for sp in plan.disabled_plugin_skill_paths:
            lines.append(f"  + {sp}")
    if plan.disabled_plugin_mcp_notes:
        lines.append("")
        lines.append("MCP tools note (disabled plugins):")
        for pname in plan.disabled_plugin_mcp_notes:
            lines.append(
                f"  [MCP] {pname} has mcp_config.json — enable it in ~/.gemini/config/config.json if you need its MCP tools."
            )
    return "\n".join(lines)


def _is_windows() -> bool:
    """Return True when running on Windows."""
    return sys.platform.startswith("win") or os.name == "nt"


def _default_expand_home() -> bool:
    """Default to absolute paths on Windows where Antigravity does not expand `~/`."""
    return _is_windows()


def _resolve_gemini_subpath(
    tilde_path: str,
    paths: Optional[ScoperPaths],
    expand_home: Optional[bool] = None,
) -> str:
    """Resolve `~/.gemini/...` or `~/...` paths when `expand_home` is enabled.

    Preserves explicit relative paths (`./...`, `../...`) as-is, normalizes
    absolute paths, and raises ValueError if a tilde path cannot be resolved.
    """
    should_expand = _default_expand_home() if expand_home is None else bool(expand_home)
    is_tilde = tilde_path == "~" or tilde_path.startswith("~/") or tilde_path.startswith("~\\")
    if is_tilde:
        if not should_expand:
            return tilde_path
        suffix = tilde_path[1:].lstrip("/\\")
        parts = [part for part in re.split(r"[/\\]+", suffix) if part]
        if parts and parts[0] == ".gemini":
            base = paths.gemini_dir.resolve() if paths is not None else (Path.home() / ".gemini").resolve()
            target = base.joinpath(*parts[1:]) if len(parts) > 1 else base
            return str(target.resolve())
        home_expanded = Path("~").expanduser()
        if str(home_expanded).startswith("~") or not home_expanded.is_absolute():
            raise ValueError(f"Cannot resolve home-relative path: {tilde_path}")
        target = home_expanded.resolve().joinpath(*parts) if parts else home_expanded.resolve()
        return str(target.resolve())

    if Path(tilde_path).is_absolute():
        return os.path.normpath(tilde_path)
    return tilde_path


def _build_skills_entries(
    recommended_skills: Sequence[str],
    disabled_plugin_skill_paths: Sequence[str],
    paths: Optional[ScoperPaths] = None,
    expand_home: Optional[bool] = None,
) -> List[Dict[str, object]]:
    entries: List[Dict[str, object]] = []
    if recommended_skills:
        entries.append(
            {
                "path": _resolve_gemini_subpath("~/.gemini/library/skills", paths, expand_home),
                "include_only": list(recommended_skills),
                "_managed_by": "agy-scoper",
            }
        )
    for skill_path in disabled_plugin_skill_paths:
        entries.append(
            {
                "path": _resolve_gemini_subpath(skill_path, paths, expand_home),
                "_managed_by": "agy-scoper",
            }
        )
    return entries


def _build_plugin_entries(
    library_subpath: str,
    items: Sequence[str],
    paths: Optional[ScoperPaths] = None,
    expand_home: Optional[bool] = None,
) -> List[Dict[str, object]]:
    if not items:
        return []
    return [
        {
            "path": _resolve_gemini_subpath(library_subpath, paths, expand_home),
            "include_only": list(items),
            "_managed_by": "agy-scoper",
        }
    ]


def _merge_managed_manifest(
    manifest_path: Path,
    managed_entries: List[Dict[str, object]],
    backup_dir: Path,
    timestamp: str,
) -> bool:
    """Merge managed entries into `manifest_path`, preserving user-authored entries.

    Returns True if `manifest_path` was written, False if skipped (e.g. no matches over existing file).
    """
    if manifest_path.is_file():
        raw = manifest_path.read_text(encoding="utf-8")
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"{manifest_path} is not valid JSON; refusing to overwrite it.") from exc
        if not isinstance(data, dict):
            raise RuntimeError(f"{manifest_path} must contain a top-level JSON object; refusing to overwrite it.")
        existing_entries = data.get("entries", [])
        if not isinstance(existing_entries, list):
            raise RuntimeError(f"{manifest_path} 'entries' must be a list; refusing to overwrite it.")

        preserved = [
            e for e in existing_entries
            if not (isinstance(e, dict) and e.get("_managed_by") == "agy-scoper")
        ]
        new_entries = preserved + managed_entries
        if new_entries == existing_entries:
            return False

        backup_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(manifest_path, backup_dir / f"{manifest_path.name}.{timestamp}.bak")

        data["entries"] = new_entries
        _atomic_write_text(manifest_path, json.dumps(data, indent=2) + "\n")
        return True

    _atomic_write_text(manifest_path, json.dumps({"entries": managed_entries}, indent=2) + "\n")
    return True


def apply_scope_plan(
    plan: ScopePlan,
    approved: bool = False,
    expand_home: Optional[bool] = None,
) -> ScopeApplyResult:
    """Write `.agents/skills.json`, `.agents/plugins.json`, and `.agents/agy-scoper.json` if approved."""
    if not approved:
        return ScopeApplyResult(written=False, skills_json_path=None, plugins_json_path=None)

    agents_dir = plan.project_dir / ".agents"
    agents_dir.mkdir(parents=True, exist_ok=True)
    backup_dir = agents_dir / ".agy-scoper-backup"
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")

    skills_path = agents_dir / "skills.json"
    plugins_path = agents_dir / "plugins.json"
    scoper_state_path = agents_dir / "agy-scoper.json"

    skills_entries = _build_skills_entries(
        plan.recommended_skills,
        plan.disabled_plugin_skill_paths,
        paths=plan.paths,
        expand_home=expand_home,
    )
    plugin_entries = _build_plugin_entries(
        "~/.gemini/library/plugins",
        plan.library_recommended_plugins,
        paths=plan.paths,
        expand_home=expand_home,
    )

    wrote_skills = _merge_managed_manifest(skills_path, skills_entries, backup_dir, ts)
    wrote_plugins = _merge_managed_manifest(plugins_path, plugin_entries, backup_dir, ts)

    state_payload = {
        "schema_version": 2,
        "fingerprint_sha256": compute_fingerprint_hash(plan.fingerprint),
        "sources": list(plan.fingerprint.structural_sources),
        "recommended_skills": list(plan.recommended_skills),
        "recommended_plugins": list(plan.recommended_plugins),
        "disabled_plugin_skill_paths": list(plan.disabled_plugin_skill_paths),
    }
    _atomic_write_text(scoper_state_path, json.dumps(state_payload, indent=2) + "\n")
    return ScopeApplyResult(
        written=wrote_skills or wrote_plugins,
        skills_json_path=skills_path if wrote_skills else None,
        plugins_json_path=plugins_path if wrote_plugins else None,
    )


@dataclass(frozen=True)
class ActivatePlan:
    """Planned plugin enable/disable state in `config.json` for a project."""

    paths: ScoperPaths
    project_dir: Path
    enabled_plugins: List[CatalogItem]
    disabled_plugins: List[CatalogItem]


@dataclass(frozen=True)
class ActivateResult:
    """Outcome of applying an ActivatePlan to `config.json`."""

    updated: bool
    enabled_plugins: List[str]
    disabled_plugins: List[str]


def build_activate_plan(paths: ScoperPaths, project_dir: Path) -> ActivatePlan:
    """Build per-project plugin activation plan from `.agents/agy-scoper.json` and `scoper.json`."""
    state_path = project_dir / ".agents" / "agy-scoper.json"
    if not state_path.is_file():
        raise RuntimeError(f"{state_path} not found; run `scope` on {project_dir} first.")
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{state_path} is not valid JSON.") from exc
    if not isinstance(state, dict):
        raise RuntimeError(f"{state_path} must contain a JSON object.")

    scoper_cfg = load_scoper_config(paths) or {}
    core_plugins = {str(p) for p in scoper_cfg.get("core_plugins", [])}  # type: ignore[union-attr]
    recommended_plugins = {str(p) for p in state.get("recommended_plugins", [])}
    target_enabled = core_plugins | recommended_plugins

    installed = load_plugin_catalog(paths.config_plugins_dir)
    enabled: List[CatalogItem] = []
    disabled: List[CatalogItem] = []
    for plugin in installed:
        if plugin.dir_name in target_enabled or plugin.name in target_enabled:
            enabled.append(plugin)
        else:
            disabled.append(plugin)

    return ActivatePlan(
        paths=paths,
        project_dir=project_dir,
        enabled_plugins=enabled,
        disabled_plugins=disabled,
    )


def format_activate_preview(plan: ActivatePlan) -> str:
    """Render a human-readable preview of plugin switches for `config.json`."""
    lines = [
        f"=== agy-scoper Plugin Activation Preview: {plan.project_dir} ===",
        f"Enabling ({len(plan.enabled_plugins)}):",
    ]
    lines.extend(f"  [ON]  {p.dir_name}" for p in plan.enabled_plugins)
    lines.append(f"Disabling ({len(plan.disabled_plugins)}):")
    lines.extend(f"  [OFF] {p.dir_name}" for p in plan.disabled_plugins)
    return "\n".join(lines)


def _set_plugins_enabled_in_config_json(
    config_json_path: Path,
    enabled_items: Sequence[CatalogItem],
    disabled_items: Sequence[CatalogItem],
    backup_dir: Optional[Path] = None,
) -> None:
    data: Dict[str, object] = {}
    if config_json_path.is_file():
        try:
            loaded = json.loads(config_json_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"{config_json_path} is not valid JSON; refusing to modify it.") from exc
        if not isinstance(loaded, dict):
            raise RuntimeError(f"{config_json_path} must contain a top-level JSON object; refusing to modify it.")
        data = loaded
        if backup_dir is not None:
            backup_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(config_json_path, backup_dir / "config.json")
    plugins_map = data.get("plugins")
    if plugins_map is None:
        plugins_map = {}
    elif not isinstance(plugins_map, dict):
        raise RuntimeError(f"{config_json_path} 'plugins' field must be a JSON object; refusing to modify it.")

    for flag, items in ((True, enabled_items), (False, disabled_items)):
        for plugin in items:
            keys = [plugin.dir_name]
            if plugin.name and plugin.name != plugin.dir_name:
                keys.append(plugin.name)
            for key in keys:
                entry = plugins_map.get(key)
                if not isinstance(entry, dict):
                    entry = {}
                entry["enabled"] = flag
                plugins_map[key] = entry

    data["plugins"] = plugins_map
    _atomic_write_text(config_json_path, json.dumps(data, indent=2) + "\n")


def execute_activate(plan: ActivatePlan, approved: bool = False) -> ActivateResult:
    """Apply an ActivatePlan to `~/.gemini/config/config.json` atomically after backing it up."""
    if not approved:
        return ActivateResult(updated=False, enabled_plugins=[], disabled_plugins=[])
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir = plan.paths.backups_dir / f"activate-{ts}"
    _set_plugins_enabled_in_config_json(
        plan.paths.config_json_path,
        plan.enabled_plugins,
        plan.disabled_plugins,
        backup_dir=backup_dir,
    )
    return ActivateResult(
        updated=True,
        enabled_plugins=[p.dir_name for p in plan.enabled_plugins],
        disabled_plugins=[p.dir_name for p in plan.disabled_plugins],
    )


DEFAULT_BUDGET_LIMIT_CHARS = 12000


@dataclass(frozen=True)
class BudgetItem:
    """Footprint entry for an active skill or plugin."""

    scope: str  # "global" or "workspace"
    kind: str  # "skill" or "plugin"
    name: str
    chars: int
    estimated_tokens: int


@dataclass(frozen=True)
class BudgetReport:
    """Summary of active customization footprint, budget overflow, and scope drift."""

    global_skill_count: int
    global_plugin_count: int
    workspace_skill_count: int
    workspace_plugin_count: int
    total_chars: int
    estimated_tokens: int
    budget_limit_chars: int
    budget_warning: bool
    heavy_items: List[BudgetItem]
    scope_drift: bool = False
    scope_drift_details: str = ""


def _is_plugin_disabled(plugin: CatalogItem, disabled_keys: Set[str]) -> bool:
    """Match disabled plugins by exact directory name or manifest name (never substring)."""
    return plugin.dir_name in disabled_keys or (bool(plugin.name) and plugin.name in disabled_keys)


def _disabled_plugins(config_json_path: Path) -> Set[str]:
    if not config_json_path.is_file():
        return set()
    try:
        data = json.loads(config_json_path.read_text(encoding="utf-8", errors="ignore"))
    except json.JSONDecodeError:
        return set()
    plugins_map = data.get("plugins")
    if not isinstance(plugins_map, dict):
        return set()
    return {
        name
        for name, cfg in plugins_map.items()
        if isinstance(cfg, dict) and cfg.get("enabled") is False
    }


def _read_workspace_include_only(manifest_path: Path) -> Set[str]:
    if not manifest_path.is_file():
        return set()
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8", errors="ignore"))
    except json.JSONDecodeError:
        return set()
    names: Set[str] = set()
    for entry in data.get("entries", []):
        if isinstance(entry, dict):
            for item in entry.get("include_only", []):
                names.add(str(item))
    return names


def _read_workspace_skill_mounts(manifest_path: Path, paths: ScoperPaths) -> Tuple[Set[str], List[Path]]:
    """Return library skill names and mounted plugin skill dirs from `.agents/skills.json`."""
    if not manifest_path.is_file():
        return set(), []
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8", errors="ignore"))
    except json.JSONDecodeError:
        return set(), []
    names: Set[str] = set()
    mounted_dirs: List[Path] = []
    for entry in data.get("entries", []):
        if not isinstance(entry, dict):
            continue
        for item in entry.get("include_only", []):
            names.add(str(item))
        raw_path = str(entry.get("path", ""))
        if not entry.get("include_only") and raw_path:
            if raw_path.startswith("~/.gemini/"):
                resolved = paths.gemini_dir / raw_path[len("~/.gemini/"):]
            else:
                resolved = Path(raw_path).expanduser()
            if resolved.is_dir():
                mounted_dirs.append(resolved)
    return names, mounted_dirs


def _to_budget_item(scope: str, item: CatalogItem, measure: str = "metadata") -> BudgetItem:
    if measure == "metadata":
        text = item.full_text or item.searchable_text
    else:
        text = item.searchable_text
    chars = len(text)
    return BudgetItem(
        scope=scope,
        kind=item.kind,
        name=item.dir_name,
        chars=chars,
        estimated_tokens=max(1, chars // 4),
    )


def audit_budget(
    paths: ScoperPaths,
    project_dir: Optional[Path] = None,
    budget_limit_chars: Optional[int] = None,
    measure: str = "metadata",
) -> BudgetReport:
    """Measure active global + workspace customization footprint."""
    scoper_cfg = load_scoper_config(paths) or {}
    if budget_limit_chars is None:
        cfg_limit = scoper_cfg.get("budget_chars")
        effective_limit = int(cfg_limit) if isinstance(cfg_limit, int) else DEFAULT_BUDGET_LIMIT_CHARS
    else:
        effective_limit = budget_limit_chars

    disabled = _disabled_plugins(paths.config_json_path)
    global_skills = load_global_skill_catalog(paths, scoper_cfg)
    global_plugins = [p for p in load_plugin_catalog(paths.config_plugins_dir) if not _is_plugin_disabled(p, disabled)]

    items: List[BudgetItem] = []
    items.extend(_to_budget_item("global", s, measure=measure) for s in global_skills)
    items.extend(_to_budget_item("global", p, measure=measure) for p in global_plugins)

    ws_skill_count = 0
    ws_plugin_count = 0
    scope_drift = False
    scope_drift_details = ""
    if project_dir is not None:
        ws_skill_names, mounted_skill_dirs = _read_workspace_skill_mounts(
            project_dir / ".agents" / "skills.json", paths
        )
        ws_plugin_names = _read_workspace_include_only(project_dir / ".agents" / "plugins.json")
        ws_skills = [s for s in load_skill_catalog(paths.library_skills_dir) if s.dir_name in ws_skill_names]
        for mdir in mounted_skill_dirs:
            ws_skills.extend(load_skill_catalog(mdir))
        ws_plugins = [p for p in load_plugin_catalog(paths.library_plugins_dir) if p.dir_name in ws_plugin_names]
        ws_skill_count = len(ws_skills)
        ws_plugin_count = len(ws_plugins)
        items.extend(_to_budget_item("workspace", s, measure=measure) for s in ws_skills)
        items.extend(_to_budget_item("workspace", p, measure=measure) for p in ws_plugins)

        scoper_state_path = project_dir / ".agents" / "agy-scoper.json"
        if scoper_state_path.is_file():
            try:
                saved_state = json.loads(scoper_state_path.read_text(encoding="utf-8", errors="ignore"))
                saved_hash = saved_state.get("fingerprint_sha256")
                schema_ver = saved_state.get("schema_version", 1)
                if schema_ver == 2 and isinstance(saved_hash, str) and saved_hash:
                    current_hash = compute_fingerprint_hash(
                        extract_project_fingerprint(project_dir, scoper_config=scoper_cfg)
                    )
                    if current_hash != saved_hash:
                        scope_drift = True
                        scope_drift_details = "Scope drift detected — re-run `scope` to refresh .agents/ manifests."
                elif not isinstance(schema_ver, int) or schema_ver < 2:
                    scope_drift_details = "Older agy-scoper.json schema detected — re-run `scope` to upgrade."
            except json.JSONDecodeError:
                pass

    total_chars = sum(i.chars for i in items)
    heavy_items = sorted(items, key=lambda i: (-i.chars, i.name.lower()))[:10]

    return BudgetReport(
        global_skill_count=len(global_skills),
        global_plugin_count=len(global_plugins),
        workspace_skill_count=ws_skill_count,
        workspace_plugin_count=ws_plugin_count,
        total_chars=total_chars,
        estimated_tokens=total_chars // 4,
        budget_limit_chars=effective_limit,
        budget_warning=total_chars > effective_limit,
        heavy_items=heavy_items,
        scope_drift=scope_drift,
        scope_drift_details=scope_drift_details,
    )


def format_budget_report(report: BudgetReport) -> str:
    """Render a human-readable budget audit report."""
    lines = [
        "=== agy-scoper Customization Budget Report ===",
        "Note: Estimated from skill/plugin metadata; actual prompt size depends on Antigravity.",
        f"Active global:    {report.global_skill_count} skills, {report.global_plugin_count} plugins",
        f"Active workspace: {report.workspace_skill_count} skills, {report.workspace_plugin_count} plugins",
        f"Total footprint:  {report.total_chars} chars (~{report.estimated_tokens} tokens)",
        f"Budget threshold: {report.budget_limit_chars} chars",
    ]
    if report.budget_warning:
        lines.append("WARNING: Active footprint exceeds budget threshold; consider running `migrate`.")
    else:
        lines.append("OK: Active footprint is within budget threshold.")
    if report.scope_drift:
        lines.append(f"DRIFT WARNING: {report.scope_drift_details}")
    elif report.scope_drift_details:
        lines.append(f"NOTICE: {report.scope_drift_details}")

    if report.heavy_items:
        lines.append("")
        lines.append("Heaviest active items:")
        for item in report.heavy_items:
            lines.append(
                f"  - [{item.scope}/{item.kind}] {item.name}: {item.chars} chars (~{item.estimated_tokens} tokens)"
            )
    return "\n".join(lines)


def _prompt_yes(prompt: str) -> bool:
    try:
        answer = input(prompt).strip().lower()
    except EOFError:
        return False
    return answer in ("y", "yes")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agy-scoper", description="Organize and scope Antigravity customizations.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_mig = sub.add_parser("migrate", help="Organize global config into Core + Library with consent & backup.")
    p_mig.add_argument("--gemini-dir", type=Path, default=None)
    p_mig.add_argument("--yes", action="store_true", help="Approve migration without interactive prompt.")
    p_mig.add_argument("--dry-run", action="store_true", help="Print preview only and exit.")
    p_mig.add_argument("--keep-skill", action="append", default=[])
    p_mig.add_argument("--move-skill", action="append", default=[])
    p_mig.add_argument("--keep-plugin", action="append", default=[])
    p_mig.add_argument("--move-plugin", action="append", default=[])

    p_undo = sub.add_parser("undo", help="Restore global config from backup.")
    p_undo.add_argument("--gemini-dir", type=Path, default=None)
    p_undo.add_argument("--backup", default=None, help="Specific backup directory name.")

    p_scope = sub.add_parser("scope", help="Score library items against project and write .agents/ manifests.")
    p_scope.add_argument("--gemini-dir", type=Path, default=None)
    p_scope.add_argument("--project", type=Path, default=Path.cwd())
    p_scope.add_argument("--brief", default="", help="Optional inline brief text.")
    p_scope.add_argument("--top", type=int, default=5)
    p_scope.add_argument("--min-score", type=float, default=1.5)
    p_scope.add_argument(
        "--yes",
        action="store_true",
        help="Non-interactive: approve workspace manifest writes (and global config.json if --activate is set).",
    )
    p_scope.add_argument("--dry-run", action="store_true")
    p_scope.add_argument("--json", action="store_true", dest="as_json")
    p_scope.add_argument(
        "--expand-home",
        action="store_true",
        default=None,
        help="Write absolute paths instead of ~/... (default on Windows)",
    )
    p_scope.add_argument("--activate", action="store_true", help="Also toggle plugins in config.json (asks separate consent unless --yes).")

    p_act = sub.add_parser("activate", help="Enable core + project-matched plugins in config.json and disable others.")
    p_act.add_argument("--gemini-dir", type=Path, default=None)
    p_act.add_argument("--project", type=Path, default=Path.cwd())
    p_act.add_argument("--yes", action="store_true", help="Non-interactive: approve global config.json changes without prompt.")
    p_act.add_argument("--dry-run", action="store_true")

    for cmd_name in ("status", "audit"):
        p_stat = sub.add_parser(cmd_name, help="Inspect active global + workspace customization budget.")
        p_stat.add_argument("--gemini-dir", type=Path, default=None)
        p_stat.add_argument("--project", type=Path, default=None)
        p_stat.add_argument("--budget-chars", type=int, default=None)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entrypoint for `agy-scoper`."""
    args = _build_parser().parse_args(argv)
    paths = ScoperPaths.from_gemini_dir(args.gemini_dir)

    if args.command == "migrate":
        plan = build_migration_plan(
            paths,
            keep_skills=args.keep_skill,
            move_skills=args.move_skill,
            keep_plugins=args.keep_plugin,
            move_plugins=args.move_plugin,
        )
        print(format_consent_preview(plan))
        if args.dry_run:
            return 0
        approved = args.yes or _prompt_yes("\nProceed with migration and backup? [yes/N]: ")
        res = execute_migration(plan, approved=approved)
        if not res.executed:
            print("Migration cancelled. No files were modified.")
            return 1
        print(f"Migration complete. Backup saved to: {res.backup_dir}")
        return 0

    if args.command == "undo":
        res = execute_undo(paths, backup_name=args.backup)
        if not res.restored:
            print("No backup found to restore.")
            return 1
        for w in res.warnings:
            print(f"WARNING: {w}")
        print(f"Restored backup from: {res.backup_dir}")
        return 0

    if args.command == "scope":
        project_dir = args.project.expanduser().resolve()
        plan = build_scope_plan(
            paths,
            project_dir=project_dir,
            brief_text=args.brief,
            top_k=args.top,
            min_score=args.min_score,
        )
        if args.as_json:
            payload = {
                "project": str(plan.project_dir),
                "sources": plan.fingerprint.sources,
                "skills": [
                    {"name": m.item.dir_name, "score": m.score, "matched_terms": m.matched_terms}
                    for m in plan.skill_matches
                ],
                "plugins": [
                    {"name": m.item.dir_name, "score": m.score, "matched_terms": m.matched_terms}
                    for m in plan.plugin_matches
                ],
            }
            print(json.dumps(payload, indent=2))
        else:
            print(format_scope_preview(plan))
        if args.dry_run:
            return 0
        approved = args.yes or _prompt_yes("\nWrite .agents/skills.json and .agents/plugins.json? [yes/N]: ")
        if not approved:
            print("Scope cancelled. No workspace files were written.")
            return 1
        res = apply_scope_plan(plan, approved=True, expand_home=args.expand_home)
        written_paths = [str(p) for p in (res.skills_json_path, res.plugins_json_path) if p is not None]
        if written_paths:
            print("Wrote " + " and ".join(written_paths))
        else:
            print("No changes to .agents/skills.json or .agents/plugins.json (up to date).")
        if args.activate:
            act_plan = build_activate_plan(paths, project_dir)
            print(format_activate_preview(act_plan))
            act_approved = args.yes or _prompt_yes(
                "\nActivate matched plugins in ~/.gemini/config/config.json? [yes/N]: "
            )
            act_res = execute_activate(act_plan, approved=act_approved)
            if not act_res.updated:
                print("Plugin activation cancelled. Workspace manifests were preserved; config.json was not modified.")
            else:
                print(f"Activated {len(act_res.enabled_plugins)} plugins in {paths.config_json_path}")
        return 0

    if args.command == "activate":
        project_dir = args.project.expanduser().resolve()
        act_plan = build_activate_plan(paths, project_dir)
        print(format_activate_preview(act_plan))
        if args.dry_run:
            return 0
        approved = args.yes or _prompt_yes("\nUpdate ~/.gemini/config/config.json plugins? [yes/N]: ")
        act_res = execute_activate(act_plan, approved=approved)
        if not act_res.updated:
            print("Activate cancelled. config.json was not modified.")
            return 1
        print(f"Updated {paths.config_json_path} ({len(act_res.enabled_plugins)} enabled, {len(act_res.disabled_plugins)} disabled)")
        return 0

    if args.command in ("status", "audit"):
        proj = args.project.expanduser().resolve() if args.project else None
        report = audit_budget(paths, project_dir=proj, budget_limit_chars=args.budget_chars)
        print(format_budget_report(report))
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
