#!/usr/bin/env python3
"""Evaluation harness for agy-scoper project scoping accuracy and budget reduction.

Run directly:
    python tests/eval_scope.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Set, Tuple

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "skills" / "agy-scoper" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import agy_scoper  # noqa: E402


SKILLS_FIXTURE: Dict[str, str] = {
    "flutter-widgets": "Build responsive Flutter Dart widget trees and Material layouts.",
    "flutter-state": "Manage Flutter Riverpod and Bloc state architecture for Dart apps.",
    "dart-analyzer": "Run Dart static analysis and lint checks on pubspec packages.",
    "firebase-auth": "Configure Firebase Authentication and Firestore security rules.",
    "firestore-queries": "Optimize Firestore collections, indexes, and Firebase Cloud Functions.",
    "workers-edge": "Build Cloudflare Workers HTTP handlers and Durable Objects in TypeScript.",
    "wrangler-deploy": "Deploy Cloudflare Workers with wrangler.toml, KV, and D1 bindings.",
    "typescript-strict": "Enforce strict TypeScript tsconfig types and ESLint rules.",
    "python-packaging": "Configure Python pyproject.toml packaging, Ruff, and pytest.",
    "pydantic-schemas": "Generate Python Pydantic v2 models and FastAPI validators.",
    "cli-argparse": "Build Python CLI subcommands with argparse and clean exit codes.",
    "nextjs-app-router": "Build Next.js App Router pages with React Server Components.",
    "tailwind-ui": "Style responsive web UIs with Tailwind CSS and accessible HTML.",
    "android-compose": "Build Android Jetpack Compose screens with Kotlin and Gradle.",
    "rust-cargo": "Build Rust binaries and async services with Cargo and Tokio.",
    "golang-http": "Build Go HTTP servers and modules with go.mod.",
    "docker-compose": "Containerize services with Dockerfiles and docker-compose.",
    "postgres-sql": "Design PostgreSQL schemas, migrations, and SQL indexes.",
    "stripe-billing": "Integrate Stripe checkout, subscriptions, and payment webhooks.",
    "readme-docs": "Write clear project README documentation, quickstarts, and examples.",
}

PLUGINS_FIXTURE: Dict[str, Tuple[str, Dict[str, str]]] = {
    "flutter": ("Flutter and Dart mobile toolkit", {"flutter-test": "Widget testing for Flutter"}),
    "firebase": ("Firebase backend and Firestore rules", {"fb-cli": "Firebase CLI emulator"}),
    "cloudflare": ("Cloudflare Workers edge runtime", {"cf-d1": "Cloudflare D1 SQLite"}),
    "python-dev": ("Python CLI and Pydantic tooling", {"py-lint": "Python Ruff linter"}),
    "web-ui": ("Next.js and Tailwind web frontend", {"a11y-check": "WCAG accessibility audit"}),
    "rust-pack": ("Rust Cargo and Clippy toolkit", {"cargo-fmt": "Format Rust code"}),
}


def _populate_gemini_fixture(paths: agy_scoper.ScoperPaths) -> None:
    paths.config_skills_dir.mkdir(parents=True, exist_ok=True)
    paths.config_plugins_dir.mkdir(parents=True, exist_ok=True)
    paths.library_skills_dir.mkdir(parents=True, exist_ok=True)
    paths.library_plugins_dir.mkdir(parents=True, exist_ok=True)

    # One core skill stays global
    core_dir = paths.config_skills_dir / "core-tdd"
    core_dir.mkdir()
    (core_dir / "SKILL.md").write_text(
        "---\nname: core-tdd\ndescription: Universal test-driven development workflow.\n---\n",
        encoding="utf-8",
    )

    for sname, sdesc in SKILLS_FIXTURE.items():
        d = paths.library_skills_dir / sname
        d.mkdir()
        (d / "SKILL.md").write_text(f"---\nname: {sname}\ndescription: {sdesc}\n---\n", encoding="utf-8")

    for pname, (pdesc, bundled) in PLUGINS_FIXTURE.items():
        d = paths.library_plugins_dir / pname
        d.mkdir()
        (d / "plugin.json").write_text(json.dumps({"name": pname, "description": pdesc}), encoding="utf-8")
        for bs_name, bs_desc in bundled.items():
            bs_dir = d / "skills" / bs_name
            bs_dir.mkdir(parents=True)
            (bs_dir / "SKILL.md").write_text(f"---\nname: {bs_name}\ndescription: {bs_desc}\n---\n", encoding="utf-8")


def _precision_recall(predicted: Set[str], expected: Set[str]) -> Tuple[float, float]:
    if not predicted and not expected:
        return 1.0, 1.0
    tp = len(predicted & expected)
    precision = tp / len(predicted) if predicted else 0.0
    recall = tp / len(expected) if expected else 1.0
    return precision, recall


def run_evaluation() -> str:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        gemini_dir = root / ".gemini"
        paths = agy_scoper.ScoperPaths.from_gemini_dir(gemini_dir)
        _populate_gemini_fixture(paths)

        # Baseline footprint if all 20 skills + 6 plugins were active globally
        all_items = agy_scoper.load_skill_catalog(paths.library_skills_dir) + agy_scoper.load_plugin_catalog(
            paths.library_plugins_dir
        )
        baseline_chars = sum(len(i.full_text or i.searchable_text) for i in all_items)

        scenarios = [
            (
                "Flutter + Firebase",
                {
                    "pubspec.yaml": "name: ringshare\ndependencies:\n  flutter: any\n  firebase_auth: ^5.0.0\n",
                    "firebase.json": '{"firestore": {"rules": "firestore.rules"}}',
                    "lib/main.dart": "void main() {}\n",
                    "README.md": "Mobile Flutter app with Firebase Authentication and Firestore.",
                },
                {"flutter-widgets", "flutter-state", "dart-analyzer", "firebase-auth", "firestore-queries", "flutter", "firebase"},
            ),
            (
                "Cloudflare Worker TS",
                {
                    "wrangler.toml": 'name = "edge-api"\nmain = "src/index.ts"\n',
                    "package.json": json.dumps({"dependencies": {"wrangler": "^3.0.0"}, "devDependencies": {"typescript": "^5.0.0"}}),
                    "src/index.ts": "export default { fetch() { return new Response('ok'); } };\n",
                    "README.md": "Cloudflare Workers edge API deployed with wrangler in TypeScript.",
                },
                {"workers-edge", "wrangler-deploy", "typescript-strict", "cloudflare"},
            ),
            (
                "Python CLI",
                {
                    "pyproject.toml": '[project]\nname = "scoper-cli"\ndependencies = ["pydantic"]\n',
                    "cli.py": "import argparse\n",
                    "tests/test_cli.py": "def test_ok(): pass\n",
                    "README.md": "Python CLI with argparse subcommands and Pydantic schemas.",
                },
                {"python-packaging", "pydantic-schemas", "cli-argparse", "python-dev"},
            ),
            (
                "Empty Repo (README only)",
                {
                    "README.md": "A small project with clear README documentation and quickstarts.",
                },
                {"readme-docs"},
            ),
        ]

        rows: List[str] = [
            "| Project | Chosen Skills & Plugins | Precision | Recall | Chars (Before -> After) |",
            "| :--- | :--- | ---: | ---: | ---: |",
        ]

        for label, files, expected in scenarios:
            proj = root / label.lower().replace(" ", "_")
            proj.mkdir(parents=True, exist_ok=True)
            for rel, content in files.items():
                fpath = proj / rel
                fpath.parent.mkdir(parents=True, exist_ok=True)
                fpath.write_text(content, encoding="utf-8")

            plan = agy_scoper.build_scope_plan(paths, proj)
            agy_scoper.apply_scope_plan(plan, approved=True)
            report = agy_scoper.audit_budget(paths, project_dir=proj)

            chosen = sorted(set(plan.recommended_skills) | set(plan.recommended_plugins))
            if label.startswith("Empty Repo"):
                assert len(chosen) >= 1, "Empty README-only repo should still return a sensible match without crashing"

            prec, rec = _precision_recall(set(chosen), expected)
            chosen_str = ", ".join(chosen) if chosen else "(none)"
            rows.append(
                f"| {label} | {chosen_str} | {prec:.2f} | {rec:.2f} | {baseline_chars} -> {report.total_chars} |"
            )

        return "\n".join(rows)


if __name__ == "__main__":
    print(run_evaluation())
