import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "skills" / "agy-scoper" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import agy_scoper  # noqa: E402


class TestPathsCatalogAndUserConfig(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.gemini_dir = Path(self.tmp.name) / ".gemini"
        self.paths = agy_scoper.ScoperPaths.from_gemini_dir(self.gemini_dir)
        self.paths.config_skills_dir.mkdir(parents=True)
        self.paths.config_plugins_dir.mkdir(parents=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _make_skill(self, root: Path, dirname: str, content: str) -> Path:
        skill_dir = root / dirname
        skill_dir.mkdir(parents=True, exist_ok=True)
        (skill_dir / "SKILL.md").write_text(content, encoding="utf-8")
        return skill_dir

    def _make_plugin(
        self,
        root: Path,
        dirname: str,
        marker: str = "plugin.json",
        description: str = "",
        bundled_skills: dict[str, str] | None = None,
    ) -> Path:
        plugin_dir = root / dirname
        marker_path = plugin_dir / marker
        marker_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"name": dirname}
        if description:
            payload["description"] = description
        marker_path.write_text(json.dumps(payload), encoding="utf-8")
        if bundled_skills:
            for sname, scontent in bundled_skills.items():
                self._make_skill(plugin_dir / "skills", sname, scontent)
        return plugin_dir

    def test_scoper_paths_resolution_includes_scoper_json(self) -> None:
        self.assertEqual(self.paths.gemini_dir, self.gemini_dir.resolve())
        self.assertEqual(self.paths.config_dir, self.gemini_dir.resolve() / "config")
        self.assertEqual(self.paths.library_dir, self.gemini_dir.resolve() / "library")
        self.assertEqual(self.paths.backups_dir, self.gemini_dir.resolve() / "backups")
        self.assertEqual(self.paths.scoper_config_path, self.gemini_dir.resolve() / "scoper.json")

    def test_parse_skill_frontmatter_single_and_multiline(self) -> None:
        self._make_skill(
            self.paths.config_skills_dir,
            "my-workflow",
            (
                "---\n"
                "name: my-workflow\n"
                "description: >-\n"
                "  Guides systematic root-cause debugging\n"
                "  and test-driven verification.\n"
                "---\n\n# Body\n"
            ),
        )
        items = agy_scoper.load_skill_catalog(self.paths.config_skills_dir)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].name, "my-workflow")
        self.assertIn("systematic root-cause debugging", items[0].description)
        self.assertIn("test-driven verification", items[0].description)

    def test_load_plugin_catalog_aggregates_bundled_skills(self) -> None:
        self._make_plugin(
            self.paths.config_plugins_dir,
            "edge-kit",
            marker=".antigravity-plugin/plugin.json",
            description="Edge runtime toolkit",
            bundled_skills={
                "edge-kv": "---\nname: edge-kv\ndescription: Manage distributed key-value storage.\n---\n"
            },
        )
        items = agy_scoper.load_plugin_catalog(self.paths.config_plugins_dir)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].name, "edge-kit")
        self.assertIn("Edge runtime toolkit", items[0].description)
        self.assertIn("distributed key-value storage", items[0].searchable_text)

    def test_classify_uses_scoper_json_and_metadata_suggestion_fallback(self) -> None:
        self._make_skill(
            self.paths.config_skills_dir,
            "custom-tdd",
            "---\nname: custom-tdd\ndescription: Universal test-driven development and git workflow.\n---\n",
        )
        self._make_skill(
            self.paths.config_skills_dir,
            "stripe-webhooks",
            "---\nname: stripe-webhooks\ndescription: Handle Stripe payment webhooks and checkout sessions.\n---\n",
        )
        self._make_plugin(self.paths.config_plugins_dir, "agy-scoper", description="Project scoper")
        self._make_plugin(self.paths.config_plugins_dir, "stripe-kit", description="Stripe payments")

        # Without scoper.json, initial suggestion uses metadata dynamically
        suggested = agy_scoper.classify_items(self.paths)
        self.assertIn("custom-tdd", [s.name for s in suggested.core_skills])
        self.assertIn("stripe-webhooks", [s.name for s in suggested.library_skills])
        self.assertIn("agy-scoper", [p.name for p in suggested.core_plugins])
        self.assertIn("stripe-kit", [p.name for p in suggested.library_plugins])

        # With scoper.json, user preference overrides suggestion
        agy_scoper.save_scoper_config(
            self.paths,
            core_skills=["stripe-webhooks"],
            core_plugins=["agy-scoper", "stripe-kit"],
        )
        from_cfg = agy_scoper.classify_items(self.paths)
        self.assertEqual([s.name for s in from_cfg.core_skills], ["stripe-webhooks"])
        self.assertEqual([s.name for s in from_cfg.library_skills], ["custom-tdd"])
        self.assertEqual([p.name for p in from_cfg.core_plugins], ["agy-scoper", "stripe-kit"])
        self.assertEqual(from_cfg.library_plugins, [])


class TestMigratorAndUndo(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.gemini_dir = Path(self.tmp.name) / ".gemini"
        self.paths = agy_scoper.ScoperPaths.from_gemini_dir(self.gemini_dir)
        self.paths.config_skills_dir.mkdir(parents=True)
        self.paths.config_plugins_dir.mkdir(parents=True)

        self._make_skill("core-tdd", "---\nname: core-tdd\ndescription: Universal test-driven development.\n---\n")
        self._make_skill("agy-scoper", "---\nname: agy-scoper\ndescription: Scoper tool.\n---\n")
        self._make_skill("vendor-sdk", "---\nname: vendor-sdk\ndescription: Build VendorCloud widgets.\n---\n")

        self._make_plugin("agy-scoper", "Scoper plugin")
        self._make_plugin("vendor-plugin", "VendorCloud plugin")
        self.paths.config_json_path.write_text('{"plugins": {"vendor-plugin": {"enabled": true}}}', encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _make_skill(self, name: str, content: str) -> None:
        d = self.paths.config_skills_dir / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "SKILL.md").write_text(content, encoding="utf-8")

    def _make_plugin(self, name: str, desc: str) -> None:
        d = self.paths.config_plugins_dir / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "plugin.json").write_text(json.dumps({"name": name, "description": desc}), encoding="utf-8")

    def test_migration_refused_without_consent_makes_zero_changes(self) -> None:
        plan = agy_scoper.build_migration_plan(self.paths, timestamp="20261202-150000")
        preview = agy_scoper.format_consent_preview(plan)
        self.assertIn("core-tdd", preview)
        self.assertIn("vendor-sdk", preview)
        self.assertIn("agy-scoper-20261202-150000", preview)

        result = agy_scoper.execute_migration(plan, approved=False)
        self.assertFalse(result.executed)
        self.assertTrue((self.paths.config_skills_dir / "vendor-sdk").is_dir())
        self.assertFalse(self.paths.library_skills_dir.exists())
        self.assertFalse(self.paths.scoper_config_path.exists())

    def test_migration_saves_scoper_json_and_undo_restores_byte_for_byte(self) -> None:
        plan = agy_scoper.build_migration_plan(
            self.paths,
            timestamp="20261202-150001",
            keep_skills=["core-tdd", "agy-scoper"],
            move_skills=["vendor-sdk"],
        )
        result = agy_scoper.execute_migration(plan, approved=True)

        self.assertTrue(result.executed)
        self.assertTrue(self.paths.scoper_config_path.is_file())
        saved_cfg = json.loads(self.paths.scoper_config_path.read_text(encoding="utf-8"))
        self.assertIn("core-tdd", saved_cfg["core_skills"])
        self.assertNotIn("vendor-sdk", saved_cfg["core_skills"])
        self.assertTrue((self.paths.library_skills_dir / "vendor-sdk" / "SKILL.md").is_file())
        self.assertFalse((self.paths.config_skills_dir / "vendor-sdk").exists())

        undo_result = agy_scoper.execute_undo(self.paths)
        self.assertTrue(undo_result.restored)
        self.assertTrue((self.paths.config_skills_dir / "vendor-sdk" / "SKILL.md").is_file())
        self.assertTrue((self.paths.config_plugins_dir / "vendor-plugin" / "plugin.json").is_file())
        self.assertEqual(
            self.paths.config_json_path.read_text(encoding="utf-8"),
            '{"plugins": {"vendor-plugin": {"enabled": true}}}',
        )
        self.assertFalse((self.paths.library_skills_dir / "vendor-sdk").exists())
        self.assertFalse(self.paths.scoper_config_path.exists())


class TestDynamicFingerprintAndBM25Scoper(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.gemini_dir = self.root / ".gemini"
        self.paths = agy_scoper.ScoperPaths.from_gemini_dir(self.gemini_dir)
        self.paths.config_skills_dir.mkdir(parents=True)
        self.paths.library_skills_dir.mkdir(parents=True)
        self.paths.library_plugins_dir.mkdir(parents=True)

        # Populate library with arbitrary skills & plugins (never hardcoded in agy_scoper.py)
        skills = {
            "stripe-billing": "Integrate Stripe checkout, subscriptions, and payment webhooks.",
            "supabase-rls": "Author PostgreSQL row-level security policies for Supabase.",
            "flutter-layouts": "Build responsive Flutter Dart widget trees and layouts.",
            "cloudflare-d1": "Query Cloudflare Workers D1 SQLite databases via wrangler.",
            "pydantic-models": "Generate Python Pydantic schemas and FastAPI validators.",
        }
        for name, desc in skills.items():
            d = self.paths.library_skills_dir / name
            d.mkdir(parents=True)
            (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {desc}\n---\n", encoding="utf-8")

        plugins = {
            "payments-pack": ("Stripe billing and subscription helpers", {"stripe-cli": "Stripe CLI webhooks"}),
            "mobile-pack": ("Flutter and Dart mobile tooling", {"dart-fmt": "Format Dart code"}),
        }
        for name, (desc, bundled) in plugins.items():
            d = self.paths.library_plugins_dir / name
            d.mkdir(parents=True)
            (d / "plugin.json").write_text(json.dumps({"name": name, "description": desc}), encoding="utf-8")
            for sname, sdesc in bundled.items():
                sd = d / "skills" / sname
                sd.mkdir(parents=True)
                (sd / "SKILL.md").write_text(f"---\nname: {sname}\ndescription: {sdesc}\n---\n", encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_extract_project_fingerprint_reads_manifests_and_briefs(self) -> None:
        proj = self.root / "saas_app"
        proj.mkdir()
        (proj / "package.json").write_text(
            json.dumps({"name": "saas-app", "dependencies": {"stripe": "^17.0.0", "@supabase/supabase-js": "^2.0.0"}}),
            encoding="utf-8",
        )
        (proj / "pyproject.toml").write_text(
            '[project]\nname = "backend"\ndependencies = ["fastapi", "pydantic"]\n',
            encoding="utf-8",
        )
        (proj / "PRD.md").write_text("Build a subscription SaaS with row-level security.", encoding="utf-8")

        fp = agy_scoper.extract_project_fingerprint(proj)
        self.assertIn("stripe", fp.tokens)
        self.assertIn("supabase", fp.tokens)
        self.assertIn("pydantic", fp.tokens)
        self.assertIn("fastapi", fp.tokens)
        self.assertTrue(any("package.json" in s for s in fp.sources))

    def test_bm25_ranks_relevant_library_items_with_matched_terms(self) -> None:
        proj = self.root / "billing_worker"
        proj.mkdir()
        (proj / "package.json").write_text(
            json.dumps({"dependencies": {"stripe": "^17.0.0"}}),
            encoding="utf-8",
        )
        (proj / "PRD.md").write_text("Handle Stripe subscription checkout webhooks.", encoding="utf-8")

        plan = agy_scoper.build_scope_plan(self.paths, proj)
        self.assertGreater(len(plan.skill_matches), 0)
        top_skill = plan.skill_matches[0]
        self.assertEqual(top_skill.item.name, "stripe-billing")
        self.assertGreater(top_skill.score, 0.0)
        self.assertIn("stripe", top_skill.matched_terms)
        self.assertNotIn("flutter-layouts", plan.recommended_skills)

        self.assertGreater(len(plan.plugin_matches), 0)
        self.assertEqual(plan.plugin_matches[0].item.name, "payments-pack")

        # Declining writes nothing; approving writes .agents/ manifests
        self.assertFalse(agy_scoper.apply_scope_plan(plan, approved=False).written)
        self.assertFalse((proj / ".agents" / "skills.json").exists())

        applied = agy_scoper.apply_scope_plan(plan, approved=True)
        self.assertTrue(applied.written)
        skills_json = json.loads((proj / ".agents" / "skills.json").read_text(encoding="utf-8"))
        plugins_json = json.loads((proj / ".agents" / "plugins.json").read_text(encoding="utf-8"))
        expected_skills = str(self.paths.library_skills_dir.resolve()) if sys.platform.startswith("win") else "~/.gemini/library/skills"
        expected_plugins = str(self.paths.library_plugins_dir.resolve()) if sys.platform.startswith("win") else "~/.gemini/library/plugins"
        self.assertEqual(skills_json["entries"][0]["path"], expected_skills)
        self.assertIn("stripe-billing", skills_json["entries"][0]["include_only"])
        self.assertEqual(plugins_json["entries"][0]["path"], expected_plugins)
        self.assertIn("payments-pack", plugins_json["entries"][0]["include_only"])

    def test_disabled_config_plugin_skills_added_to_skills_json_and_mcp_noted(self) -> None:
        # Create a disabled plugin in ~/.gemini/config/plugins/cloud-kit with skills/ and mcp_config.json
        disabled_plugin = self.paths.config_plugins_dir / "cloud-kit"
        disabled_plugin.mkdir(parents=True, exist_ok=True)
        (disabled_plugin / "plugin.json").write_text(
            json.dumps({"name": "cloud-kit", "description": "Cloudflare Workers edge deployment"}),
            encoding="utf-8",
        )
        (disabled_plugin / "mcp_config.json").write_text('{"mcpServers": {"cf": {}}}', encoding="utf-8")
        bundled_skill = disabled_plugin / "skills" / "wrangler-deploy"
        bundled_skill.mkdir(parents=True)
        (bundled_skill / "SKILL.md").write_text(
            "---\nname: wrangler-deploy\ndescription: Deploy Cloudflare Workers with wrangler.\n---\n",
            encoding="utf-8",
        )
        self.paths.config_json_path.write_text(
            json.dumps({"plugins": {"cloud-kit": {"enabled": False}}}),
            encoding="utf-8",
        )

        proj = self.root / "edge_worker"
        proj.mkdir()
        (proj / "wrangler.toml").write_text("name = 'edge-worker'\n", encoding="utf-8")

        plan = agy_scoper.build_scope_plan(self.paths, proj)
        self.assertIn("cloud-kit", plan.recommended_plugins)
        preview = agy_scoper.format_scope_preview(plan)
        self.assertIn("mcp_config.json", preview)

        applied = agy_scoper.apply_scope_plan(plan, approved=True)
        self.assertTrue(applied.written)
        skills_json = json.loads((proj / ".agents" / "skills.json").read_text(encoding="utf-8"))
        plugins_json = json.loads((proj / ".agents" / "plugins.json").read_text(encoding="utf-8"))

        skill_paths = [e["path"] for e in skills_json["entries"]]
        expected_plugin_skills = (
            str((disabled_plugin / "skills").resolve())
            if sys.platform.startswith("win")
            else "~/.gemini/config/plugins/cloud-kit/skills"
        )
        self.assertIn(expected_plugin_skills, skill_paths)
        # Disabled config plugin must NOT be placed in .agents/plugins.json under library/plugins
        plugin_includes = [
            name for e in plugins_json["entries"] for name in e.get("include_only", [])
        ]
        self.assertNotIn("cloud-kit", plugin_includes)

    def test_stopwords_and_one_line_plugin_descriptions_prevent_generic_false_matches(self) -> None:
        # Generic words in STOPWORDS must be stripped (note: app/data are handled by IDF per B4)
        tokens = agy_scoper.tokenize("Build a Python app with json data, code, user files, and project setup")
        for generic in ("build", "json", "code", "user", "files", "project"):
            self.assertNotIn(generic, tokens)

        # Plugin with huge body text in bundled skill without frontmatter should only index 1-line summary
        noisy_plugin = self.paths.library_plugins_dir / "noisy-design"
        noisy_plugin.mkdir(parents=True)
        (noisy_plugin / "plugin.json").write_text(
            json.dumps({"name": "noisy-design", "description": "Design mockups"}),
            encoding="utf-8",
        )
        ns_skill = noisy_plugin / "skills" / "design-guide"
        ns_skill.mkdir(parents=True)
        (ns_skill / "SKILL.md").write_text(
            "# Design Guide\n"
            "First line summary for design.\n"
            "Second line mentions kubernetes terraform helm unexpectedly.\n"
            "Third line mentions graphql prisma unexpectedly.\n",
            encoding="utf-8",
        )
        item = agy_scoper.parse_plugin_metadata(noisy_plugin)
        self.assertNotIn("kubernetes", item.searchable_text)
        self.assertNotIn("graphql", item.searchable_text)

    def test_codebase_dirs_and_extensions_outweigh_passing_prd_mentions(self) -> None:
        # Python project whose PRD.md mentions flutter once as an example
        proj = self.root / "py_cli"
        proj.mkdir()
        (proj / "tests").mkdir()
        (proj / "cli.py").write_text("print('hi')\n", encoding="utf-8")
        (proj / "pyproject.toml").write_text('[project]\nname = "py-cli"\ndependencies = ["pydantic"]\n', encoding="utf-8")
        (proj / "PRD.md").write_text(
            "A Python CLI tool. For example, other teams use flutter or dart, but this repo is Python.",
            encoding="utf-8",
        )

        fp = agy_scoper.extract_project_fingerprint(proj)
        # Python & tests signals should appear in weighted tokens (tests stems to test via A6)
        self.assertGreater(fp.weighted_tokens["python"], fp.weighted_tokens["flutter"])
        self.assertIn("test", fp.tokens)


class TestBudgetAuditAndCLI(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.gemini_dir = self.root / ".gemini"
        self.paths = agy_scoper.ScoperPaths.from_gemini_dir(self.gemini_dir)
        self.paths.config_skills_dir.mkdir(parents=True)
        self.paths.config_plugins_dir.mkdir(parents=True)
        self.paths.library_skills_dir.mkdir(parents=True)

        # Core skill
        s1 = self.paths.config_skills_dir / "core-tdd"
        s1.mkdir()
        (s1 / "SKILL.md").write_text("---\nname: core-tdd\ndescription: Universal test-driven workflow.\n---\n", encoding="utf-8")

        # Heavy global skill
        s2 = self.paths.config_skills_dir / "heavy-vendor"
        s2.mkdir()
        (s2 / "SKILL.md").write_text("---\nname: heavy-vendor\ndescription: " + ("x" * 800) + "\n---\n", encoding="utf-8")

        # Disabled global plugin should not count toward active budget
        p_off = self.paths.config_plugins_dir / "disabled-pack"
        p_off.mkdir()
        (p_off / "plugin.json").write_text(json.dumps({"name": "disabled-pack", "description": "y" * 500}), encoding="utf-8")
        self.paths.config_json_path.write_text(
            json.dumps({"plugins": {"disabled-pack": {"enabled": False}}}),
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_audit_budget_calculates_tokens_and_flags_overflow(self) -> None:
        report = agy_scoper.audit_budget(self.paths, budget_limit_chars=500)
        self.assertEqual(report.global_skill_count, 2)
        self.assertEqual(report.global_plugin_count, 0)
        self.assertTrue(report.budget_warning)
        self.assertEqual(report.heavy_items[0].name, "heavy-vendor")
        rendered = agy_scoper.format_budget_report(report)
        self.assertIn("heavy-vendor", rendered)
        self.assertIn("WARNING", rendered)

    def test_cli_end_to_end_migrate_scope_status_undo(self) -> None:
        proj = self.root / "demo_proj"
        proj.mkdir()
        (proj / "package.json").write_text(json.dumps({"dependencies": {"heavy": "1.0.0"}}), encoding="utf-8")
        (proj / "PRD.md").write_text("Use heavy vendor integration.", encoding="utf-8")

        # Migrate with --yes
        rc_mig = agy_scoper.main(["migrate", "--gemini-dir", str(self.gemini_dir), "--yes"])
        self.assertEqual(rc_mig, 0)
        self.assertTrue((self.paths.library_skills_dir / "heavy-vendor" / "SKILL.md").is_file())
        self.assertFalse((self.paths.config_skills_dir / "heavy-vendor").exists())

        # Scope with --yes
        rc_scope = agy_scoper.main(["scope", "--gemini-dir", str(self.gemini_dir), "--project", str(proj), "--yes"])
        self.assertEqual(rc_scope, 0)
        self.assertTrue((proj / ".agents" / "skills.json").is_file())

        # Status / audit
        rc_status = agy_scoper.main(["status", "--gemini-dir", str(self.gemini_dir), "--project", str(proj)])
        self.assertEqual(rc_status, 0)

        # Undo
        rc_undo = agy_scoper.main(["undo", "--gemini-dir", str(self.gemini_dir)])
        self.assertEqual(rc_undo, 0)
        self.assertTrue((self.paths.config_skills_dir / "heavy-vendor" / "SKILL.md").is_file())


class TestPluginPackaging(unittest.TestCase):
    def test_plugin_manifest_rules_and_skill_exist(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        plugin_manifest = json.loads((repo_root / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(plugin_manifest["name"], "agy-scoper")
        self.assertTrue((repo_root / "rules" / "AGENTS.md").is_file())
        skill_item = agy_scoper.parse_skill_metadata(repo_root / "skills" / "agy-scoper")
        self.assertEqual(skill_item.name, "agy-scoper")
        self.assertIn("BM25", skill_item.description)


class TestHardeningAndEdgeCases(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.gemini_dir = self.root / ".gemini"
        self.paths = agy_scoper.ScoperPaths.from_gemini_dir(self.gemini_dir)
        self.paths.config_skills_dir.mkdir(parents=True)
        self.paths.config_plugins_dir.mkdir(parents=True)
        self.paths.library_skills_dir.mkdir(parents=True)
        self.paths.library_plugins_dir.mkdir(parents=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_atomic_write_text_replaces_target_cleanly(self) -> None:
        target = self.root / "nested" / "config.json"
        agy_scoper._atomic_write_text(target, '{"v": 1}\n')
        agy_scoper._atomic_write_text(target, '{"v": 2}\n')
        self.assertEqual(target.read_text(encoding="utf-8"), '{"v": 2}\n')
        leftovers = [p for p in target.parent.iterdir() if p.name.startswith(".tmp_")]
        self.assertEqual(leftovers, [])

    def test_malformed_yaml_frontmatter_and_duplicate_skill_names(self) -> None:
        # Malformed unclosed frontmatter should not crash
        s_bad = self.paths.library_skills_dir / "broken-yaml"
        s_bad.mkdir()
        (s_bad / "SKILL.md").write_text("---\nname: broken\nno closing fence\nSummary line here.\n", encoding="utf-8")
        item = agy_scoper.parse_skill_metadata(s_bad)
        self.assertEqual(item.dir_name, "broken-yaml")
        self.assertTrue(len(item.searchable_text) > 0)

        # Two directories declaring the same frontmatter name should both remain distinct by dir_name
        for dname, desc in (("alpha-copy", "Cloudflare worker alpha"), ("beta-copy", "Cloudflare worker beta")):
            d = self.paths.library_skills_dir / dname
            d.mkdir()
            (d / "SKILL.md").write_text(f"---\nname: shared-name\ndescription: {desc}\n---\n", encoding="utf-8")

        catalog = agy_scoper.load_skill_catalog(self.paths.library_skills_dir)
        dir_names = {c.dir_name for c in catalog}
        self.assertIn("alpha-copy", dir_names)
        self.assertIn("beta-copy", dir_names)

    def test_bm25_min_keep_floor_on_sparse_repo(self) -> None:
        # Sparse repo with only a single dependency; 1st match scores much higher than 2nd
        for name, desc in (
            ("python-exact", "Python python python pydantic fastapi"),
            ("python-helper", "Python linting helper"),
            ("unrelated-rust", "Cargo rust crate"),
        ):
            d = self.paths.library_skills_dir / name
            d.mkdir()
            (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {desc}\n---\n", encoding="utf-8")

        catalog = agy_scoper.load_skill_catalog(self.paths.library_skills_dir)
        matches = agy_scoper.score_catalog_bm25(
            ["python", "python", "pydantic", "fastapi"],
            catalog,
            top_k=5,
            min_score=0.5,
            relative_cutoff=0.95,
            min_keep=2,
        )
        self.assertEqual(len(matches), 2)
        self.assertEqual([m.item.dir_name for m in matches], ["python-exact", "python-helper"])

    def test_scope_drift_detection_and_sha256_backup_verification(self) -> None:
        # Setup global skill + migrate with SHA-256 checksums
        s = self.paths.config_skills_dir / "vendor-x"
        s.mkdir()
        (s / "SKILL.md").write_text("---\nname: vendor-x\ndescription: VendorX cloud SDK.\n---\n", encoding="utf-8")
        self.paths.config_json_path.write_text('{"plugins": {}}', encoding="utf-8")

        plan = agy_scoper.build_migration_plan(self.paths, timestamp="20261202-185000")
        mig_res = agy_scoper.execute_migration(plan, approved=True)
        self.assertTrue(mig_res.executed)
        manifest = json.loads((plan.backup_dir / "manifest.json").read_text(encoding="utf-8"))
        self.assertIn("checksums", manifest)
        self.assertGreater(len(manifest["checksums"]), 0)

        # Scope a project and verify .agents/agy-scoper.json is written
        proj = self.root / "drift_proj"
        proj.mkdir()
        (proj / "package.json").write_text(json.dumps({"dependencies": {"vendorx": "1.0.0"}}), encoding="utf-8")
        scope_plan = agy_scoper.build_scope_plan(self.paths, proj)
        agy_scoper.apply_scope_plan(scope_plan, approved=True)
        self.assertTrue((proj / ".agents" / "agy-scoper.json").is_file())

        # No drift initially
        report_clean = agy_scoper.audit_budget(self.paths, project_dir=proj)
        self.assertFalse(report_clean.scope_drift)

        # Modify package.json -> drift detected
        (proj / "package.json").write_text(
            json.dumps({"dependencies": {"vendorx": "1.0.0", "stripe": "17.0.0"}}),
            encoding="utf-8",
        )
        report_drift = agy_scoper.audit_budget(self.paths, project_dir=proj)
        self.assertTrue(report_drift.scope_drift)
        self.assertIn("Scope drift detected", agy_scoper.format_budget_report(report_drift))

        # Undo verifies checksums
        undo_res = agy_scoper.execute_undo(self.paths)
        self.assertTrue(undo_res.restored)
        self.assertTrue(undo_res.verified_checksums)

    def test_interrupted_migration_triggers_auto_rollback(self) -> None:
        s = self.paths.config_skills_dir / "vendor-y"
        s.mkdir()
        (s / "SKILL.md").write_text("---\nname: vendor-y\ndescription: VendorY SDK.\n---\n", encoding="utf-8")

        plan = agy_scoper.build_migration_plan(self.paths, timestamp="20261202-185100")
        orig_save = agy_scoper.save_scoper_config

        def _boom(*args, **kwargs):
            raise OSError("simulated disk error")

        agy_scoper.save_scoper_config = _boom
        try:
            with self.assertRaises(RuntimeError) as ctx:
                agy_scoper.execute_migration(plan, approved=True)
            self.assertIn("automatically rolled back", str(ctx.exception))
            self.assertTrue((self.paths.config_skills_dir / "vendor-y" / "SKILL.md").is_file())
            self.assertFalse((self.paths.library_skills_dir / "vendor-y").exists())
        finally:
            agy_scoper.save_scoper_config = orig_save


class TestPartABugFixes(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.gemini_dir = self.root / ".gemini"
        self.paths = agy_scoper.ScoperPaths.from_gemini_dir(self.gemini_dir)
        self.paths.config_skills_dir.mkdir(parents=True)
        self.paths.config_plugins_dir.mkdir(parents=True)
        self.paths.library_skills_dir.mkdir(parents=True)
        self.paths.library_plugins_dir.mkdir(parents=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_a1_suggested_core_whole_tokens_and_min_two_terms(self) -> None:
        items = [
            ("flutter-ui", "Build specific Flutter widgets"),
            ("doc-handler", "Handle digital documents"),
            ("core-dev", "Test-driven development workflow with git commits"),
            ("agy-scoper", "Scope project skills"),
        ]
        for name, desc in items:
            d = self.paths.config_skills_dir / name
            d.mkdir(parents=True, exist_ok=True)
            (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {desc}\n---\n", encoding="utf-8")

        res = agy_scoper.classify_items(self.paths)
        core_names = {s.dir_name for s in res.core_skills}
        self.assertNotIn("flutter-ui", core_names)
        self.assertNotIn("doc-handler", core_names)
        self.assertIn("core-dev", core_names)
        self.assertIn("agy-scoper", core_names)

    def test_a2_scope_preserves_custom_entries_backups_and_aborts_bad_json(self) -> None:
        s = self.paths.library_skills_dir / "stripe-billing"
        s.mkdir()
        (s / "SKILL.md").write_text("---\nname: stripe-billing\ndescription: Stripe payments\n---\n", encoding="utf-8")

        proj = self.root / "proj_a2"
        proj.mkdir()
        (proj / "package.json").write_text(json.dumps({"dependencies": {"stripe": "1.0.0"}}), encoding="utf-8")
        agents_dir = proj / ".agents"
        agents_dir.mkdir()
        skills_json_path = agents_dir / "skills.json"
        skills_json_path.write_text(
            json.dumps({"entries": [{"path": "./my-skills"}]}),
            encoding="utf-8",
        )

        plan = agy_scoper.build_scope_plan(self.paths, proj)
        res = agy_scoper.apply_scope_plan(plan, approved=True)
        self.assertTrue(res.written)

        # Backup created
        backup_dir = agents_dir / ".agy-scoper-backup"
        self.assertTrue(backup_dir.is_dir())
        self.assertTrue(any(p.name.startswith("skills.json.") and p.name.endswith(".bak") for p in backup_dir.iterdir()))

        # Custom entry preserved alongside managed entry
        expected_lib_skills = str(self.paths.library_skills_dir.resolve()) if sys.platform.startswith("win") else "~/.gemini/library/skills"
        data1 = json.loads(skills_json_path.read_text(encoding="utf-8"))
        paths1 = [e["path"] for e in data1["entries"]]
        self.assertIn("./my-skills", paths1)
        self.assertIn(expected_lib_skills, paths1)

        # Re-running scope replaces only managed entries with no duplicates
        agy_scoper.apply_scope_plan(plan, approved=True)
        data2 = json.loads(skills_json_path.read_text(encoding="utf-8"))
        self.assertEqual([e["path"] for e in data2["entries"]].count(expected_lib_skills), 1)
        self.assertIn("./my-skills", [e["path"] for e in data2["entries"]])

        # Malformed JSON aborts without modification
        bad_raw = '{"entries": [{"path": "./my-skills",}]}'
        skills_json_path.write_text(bad_raw, encoding="utf-8")
        with self.assertRaises(RuntimeError):
            agy_scoper.apply_scope_plan(plan, approved=True)
        self.assertEqual(skills_json_path.read_text(encoding="utf-8"), bad_raw)

    def test_a3_malformed_config_json_raises_and_preserves_unrelated_keys(self) -> None:
        # Unrelated keys survive
        p_dir = self.paths.config_plugins_dir / "vendor-p"
        p_dir.mkdir()
        (p_dir / "plugin.json").write_text(json.dumps({"name": "vendor-p"}), encoding="utf-8")
        self.paths.config_json_path.write_text(
            json.dumps({"theme": "dark", "user_id": 42, "plugins": {"other": {"enabled": True}}}),
            encoding="utf-8",
        )
        agy_scoper._disable_plugins_in_config_json(self.paths.config_json_path, ["vendor-p"])
        updated = json.loads(self.paths.config_json_path.read_text(encoding="utf-8"))
        self.assertEqual(updated["theme"], "dark")
        self.assertEqual(updated["user_id"], 42)
        self.assertTrue(updated["plugins"]["other"]["enabled"])
        self.assertFalse(updated["plugins"]["vendor-p"]["enabled"])

        # Trailing comma JSON raises and stays byte-identical
        bad_cfg = '{"theme": "dark",}'
        self.paths.config_json_path.write_text(bad_cfg, encoding="utf-8")
        with self.assertRaises(RuntimeError):
            agy_scoper._disable_plugins_in_config_json(self.paths.config_json_path, ["vendor-p"])
        self.assertEqual(self.paths.config_json_path.read_text(encoding="utf-8"), bad_cfg)

        # Full execute_migration with bad config.json rolls back and leaves skills in place
        s_dir = self.paths.config_skills_dir / "vendor-s"
        s_dir.mkdir()
        (s_dir / "SKILL.md").write_text("---\nname: vendor-s\ndescription: VendorS\n---\n", encoding="utf-8")
        plan = agy_scoper.build_migration_plan(self.paths, timestamp="20261202-191000")
        with self.assertRaises(RuntimeError):
            agy_scoper.execute_migration(plan, approved=True)
        self.assertTrue((self.paths.config_skills_dir / "vendor-s" / "SKILL.md").is_file())
        self.assertEqual(self.paths.config_json_path.read_text(encoding="utf-8"), bad_cfg)

    def test_a4_scope_drift_ignores_brief_and_readme_but_detects_manifest_and_lang(self) -> None:
        s = self.paths.library_skills_dir / "py-cli"
        s.mkdir()
        (s / "SKILL.md").write_text("---\nname: py-cli\ndescription: Python CLI\n---\n", encoding="utf-8")

        proj = self.root / "proj_a4"
        proj.mkdir()
        (proj / "README.md").write_text("Initial readme prose.\n", encoding="utf-8")
        (proj / "app.py").write_text("print(1)\n", encoding="utf-8")

        # Scoped with --brief -> audited without brief -> no drift
        plan = agy_scoper.build_scope_plan(self.paths, proj, brief_text="temporary inline brief")
        agy_scoper.apply_scope_plan(plan, approved=True)
        state = json.loads((proj / ".agents" / "agy-scoper.json").read_text(encoding="utf-8"))
        self.assertEqual(state["schema_version"], 2)
        self.assertFalse(agy_scoper.audit_budget(self.paths, project_dir=proj).scope_drift)

        # Editing README prose -> no drift
        (proj / "README.md").write_text("Completely different README prose.\n", encoding="utf-8")
        self.assertFalse(agy_scoper.audit_budget(self.paths, project_dir=proj).scope_drift)

        # Adding a new manifest -> drift
        (proj / "package.json").write_text('{"name": "x"}', encoding="utf-8")
        self.assertTrue(agy_scoper.audit_budget(self.paths, project_dir=proj).scope_drift)

        # Re-scope, then add a new language extension -> drift
        agy_scoper.apply_scope_plan(agy_scoper.build_scope_plan(self.paths, proj), approved=True)
        self.assertFalse(agy_scoper.audit_budget(self.paths, project_dir=proj).scope_drift)
        (proj / "main.go").write_text("package main\n", encoding="utf-8")
        self.assertTrue(agy_scoper.audit_budget(self.paths, project_dir=proj).scope_drift)

        # Older schema_version (v1) warns without false drift
        (proj / ".agents" / "agy-scoper.json").write_text(json.dumps({"fingerprint_sha256": "old"}), encoding="utf-8")
        v1_report = agy_scoper.audit_budget(self.paths, project_dir=proj)
        self.assertFalse(v1_report.scope_drift)
        self.assertIn("Older agy-scoper.json", v1_report.scope_drift_details)

    def test_a5_weighted_fingerprint_outranks_prose_and_backward_compat(self) -> None:
        for name, desc in (("alpha-tool", "Alpha integration"), ("beta-tool", "Beta integration")):
            d = self.paths.library_skills_dir / name
            d.mkdir()
            (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {desc}\n---\n", encoding="utf-8")

        proj = self.root / "proj_a5"
        proj.mkdir()
        (proj / "package.json").write_text(json.dumps({"dependencies": {"alpha": "1.0.0"}}), encoding="utf-8")
        (proj / "README.md").write_text("beta beta beta beta", encoding="utf-8")

        fp = agy_scoper.extract_project_fingerprint(proj)
        self.assertGreater(fp.weighted_tokens["alpha"], fp.weighted_tokens["beta"])

        catalog = agy_scoper.load_skill_catalog(self.paths.library_skills_dir)
        m1 = agy_scoper.score_catalog_bm25(fp.weighted_tokens, catalog, min_score=0.1, min_keep=1)
        m2 = agy_scoper.score_catalog_bm25(fp.weighted_tokens, catalog, min_score=0.1, min_keep=1)
        self.assertEqual(m1[0].item.dir_name, "alpha-tool")
        self.assertEqual(m1, m2)

        # Old list-based API still works
        legacy = agy_scoper.score_catalog_bm25(["alpha"], catalog, min_score=0.1, min_keep=1)
        self.assertEqual(legacy[0].item.dir_name, "alpha-tool")

    def test_a6_stemming_matches_workers_testing_and_preserves_short_exceptions(self) -> None:
        w_skill = self.paths.library_skills_dir / "cf-workers"
        w_skill.mkdir()
        (w_skill / "SKILL.md").write_text("---\nname: cf-workers\ndescription: Cloudflare Workers\n---\n", encoding="utf-8")
        t_skill = self.paths.library_skills_dir / "test-patterns"
        t_skill.mkdir()
        (t_skill / "SKILL.md").write_text("---\nname: test-patterns\ndescription: Testing patterns\n---\n", encoding="utf-8")

        catalog = agy_scoper.load_skill_catalog(self.paths.library_skills_dir)
        w_matches = agy_scoper.score_catalog_bm25(agy_scoper.tokenize("worker"), catalog, min_score=0.1, min_keep=1)
        self.assertEqual(w_matches[0].item.dir_name, "cf-workers")

        t_matches = agy_scoper.score_catalog_bm25(agy_scoper.tokenize("tests"), catalog, min_score=0.1, min_keep=1)
        self.assertEqual(t_matches[0].item.dir_name, "test-patterns")

        self.assertEqual(agy_scoper.tokenize("css aws ios"), ["css", "aws", "ios"])
        once = agy_scoper.tokenize("workers testing stories deployed")
        twice = agy_scoper.tokenize(" ".join(once))
        self.assertEqual(once, twice)


class TestPartBAndPartC(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.gemini_dir = self.root / ".gemini"
        self.paths = agy_scoper.ScoperPaths.from_gemini_dir(self.gemini_dir)
        self.paths.config_skills_dir.mkdir(parents=True)
        self.paths.config_plugins_dir.mkdir(parents=True)
        self.paths.library_skills_dir.mkdir(parents=True)
        self.paths.library_plugins_dir.mkdir(parents=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_b1_migration_preserves_preexisting_library_skill_on_undo(self) -> None:
        # Pre-existing skill in library with custom content
        lib_existing = self.paths.library_skills_dir / "dup-skill"
        lib_existing.mkdir()
        (lib_existing / "SKILL.md").write_text("---\nname: dup-skill\ndescription: Library original\n---\n", encoding="utf-8")

        # Global skill with same dir_name
        cfg_skill = self.paths.config_skills_dir / "dup-skill"
        cfg_skill.mkdir()
        (cfg_skill / "SKILL.md").write_text("---\nname: dup-skill\ndescription: Global copy\n---\n", encoding="utf-8")

        plan = agy_scoper.build_migration_plan(self.paths, timestamp="20261202-192000", move_skills=["dup-skill"])
        agy_scoper.execute_migration(plan, approved=True)
        self.assertIn("Global copy", (lib_existing / "SKILL.md").read_text(encoding="utf-8"))

        undo_res = agy_scoper.execute_undo(self.paths)
        self.assertTrue(undo_res.restored)
        self.assertIn("Library original", (lib_existing / "SKILL.md").read_text(encoding="utf-8"))
        self.assertIn("Global copy", (cfg_skill / "SKILL.md").read_text(encoding="utf-8"))

    def test_b2_undo_verifies_backup_before_restoring_and_handles_edited_core_skill(self) -> None:
        core = self.paths.config_skills_dir / "core-tdd"
        core.mkdir()
        (core / "SKILL.md").write_text("---\nname: core-tdd\ndescription: Universal test-driven workflow.\n---\n", encoding="utf-8")
        vendor = self.paths.config_skills_dir / "vendor-a"
        vendor.mkdir()
        (vendor / "SKILL.md").write_text("---\nname: vendor-a\ndescription: VendorA\n---\n", encoding="utf-8")

        plan = agy_scoper.build_migration_plan(self.paths, timestamp="20261202-192100")
        agy_scoper.execute_migration(plan, approved=True)

        # Edit core skill after migrating -> undo should succeed without crashing
        (core / "SKILL.md").write_text("---\nname: core-tdd\ndescription: Edited by user.\n---\n", encoding="utf-8")
        undo1 = agy_scoper.execute_undo(self.paths)
        self.assertTrue(undo1.restored)
        self.assertIn("Edited by user.", (core / "SKILL.md").read_text(encoding="utf-8"))

        # Undo twice is idempotent
        undo2 = agy_scoper.execute_undo(self.paths)
        self.assertTrue(undo2.restored)

        # Corrupt a backup file -> undo fails BEFORE modifying live config
        agy_scoper.execute_migration(agy_scoper.build_migration_plan(self.paths, timestamp="20261202-192200"), approved=True)
        corrupted = self.paths.backups_dir / "agy-scoper-20261202-192200" / "config" / "skills" / "vendor-a" / "SKILL.md"
        corrupted.write_text("CORRUPTED", encoding="utf-8")
        with self.assertRaises(RuntimeError):
            agy_scoper.execute_undo(self.paths, backup_name="agy-scoper-20261202-192200")
        self.assertFalse((self.paths.config_skills_dir / "vendor-a").exists())

    def test_b2_undo_preserves_post_migration_edits_to_config_scoper_and_skills(self) -> None:
        vendor = self.paths.config_skills_dir / "vendor-c"
        vendor.mkdir()
        (vendor / "SKILL.md").write_text("---\nname: vendor-c\ndescription: VendorC\n---\n", encoding="utf-8")
        plug = self.paths.config_plugins_dir / "plug-c"
        plug.mkdir()
        (plug / "plugin.json").write_text('{"name": "plug-c"}', encoding="utf-8")
        self.paths.config_json_path.write_text(json.dumps({"plugins": {}}), encoding="utf-8")

        plan = agy_scoper.build_migration_plan(self.paths, timestamp="20261203-194000")
        agy_scoper.execute_migration(plan, approved=True)

        # User modifies config.json, scoper.json, AND re-creates/edits vendor-c after migration
        user_cfg = json.dumps({"theme": "user-custom", "plugins": {"plug-c": {"enabled": True}}}, indent=2) + "\n"
        self.paths.config_json_path.write_text(user_cfg, encoding="utf-8")
        user_scoper = json.dumps({"core_skills": ["user-added"], "core_plugins": []}, indent=2) + "\n"
        self.paths.scoper_config_path.write_text(user_scoper, encoding="utf-8")
        (self.paths.config_skills_dir / "vendor-c").mkdir()
        (self.paths.config_skills_dir / "vendor-c" / "SKILL.md").write_text("USER EDITED SKILL", encoding="utf-8")

        undo_res = agy_scoper.execute_undo(self.paths, backup_name="agy-scoper-20261203-194000")
        self.assertTrue(undo_res.restored)
        self.assertEqual(self.paths.config_json_path.read_text(encoding="utf-8"), user_cfg)
        self.assertEqual(self.paths.scoper_config_path.read_text(encoding="utf-8"), user_scoper)
        self.assertEqual(
            (self.paths.config_skills_dir / "vendor-c" / "SKILL.md").read_text(encoding="utf-8"),
            "USER EDITED SKILL",
        )
        joined_warnings = "\n".join(undo_res.warnings)
        self.assertIn("config.json", joined_warnings)
        self.assertIn("scoper.json", joined_warnings)
        self.assertIn("vendor-c", joined_warnings)

        # Missing backup returns restored=False safely
        missing = agy_scoper.execute_undo(self.paths, backup_name="agy-scoper-nonexistent")
        self.assertFalse(missing.restored)

    def test_b3_backup_excludes_plugins_and_reads_legacy_backups(self) -> None:
        p = self.paths.config_plugins_dir / "big-plugin"
        p.mkdir()
        (p / "plugin.json").write_text('{"name": "big-plugin"}', encoding="utf-8")
        (p / "huge.bin").write_text("z" * 1000, encoding="utf-8")

        s = self.paths.config_skills_dir / "vendor-b"
        s.mkdir()
        (s / "SKILL.md").write_text("---\nname: vendor-b\ndescription: VendorB\n---\n", encoding="utf-8")

        plan = agy_scoper.build_migration_plan(self.paths, timestamp="20261202-192300")
        agy_scoper.execute_migration(plan, approved=True)
        self.assertFalse((plan.backup_dir / "config" / "plugins").exists())

    def test_b4_extra_scoper_extensions_data_idf_and_walk_cap(self) -> None:
        # Generic "data" token is not in STOPWORDS, yet IDF keeps rare match above common "data"
        self.assertIn("data", agy_scoper.tokenize("data"))
        for name, desc in (
            ("data-a", "data handling"),
            ("data-b", "data storage"),
            ("data-c", "data stripe"),
        ):
            d = self.paths.library_skills_dir / name
            d.mkdir()
            (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {desc}\n---\n", encoding="utf-8")
        cat = agy_scoper.load_skill_catalog(self.paths.library_skills_dir)
        ranked = agy_scoper.score_catalog_bm25({"data": 1.0, "stripe": 1.0}, cat, min_score=0.1, min_keep=1)
        self.assertEqual(ranked[0].item.dir_name, "data-c")

        # User-extensible extra_extension_tokens & extra_core_terms via scoper.json
        agy_scoper.save_scoper_config(
            self.paths,
            core_skills=[],
            core_plugins=[],
            extra_extension_tokens={".xyz": "xyzlang"},
            extra_core_terms=["mycorp"],
        )
        proj = self.root / "proj_b4"
        proj.mkdir()
        (proj / "hello.xyz").write_text("x", encoding="utf-8")
        fp = agy_scoper.extract_project_fingerprint(proj, scoper_config=agy_scoper.load_scoper_config(self.paths))
        self.assertIn("xyzlang", fp.structural_tokens)

        # Walk cap truncation
        for i in range(6):
            (proj / f"f{i}.py").write_text("x", encoding="utf-8")
        _, _, truncated = agy_scoper._scan_codebase_structure(proj, max_files=3)
        self.assertTrue(truncated)

    def test_b5_budget_audit_counts_mounted_plugin_skills_and_full_description(self) -> None:
        # Disabled plugin with a bundled skill whose description > 160 chars
        long_desc = "Full description " + ("A" * 250)
        p = self.paths.config_plugins_dir / "plug-x"
        (p / "skills" / "sk-x").mkdir(parents=True)
        (p / "plugin.json").write_text('{"name": "plug-x", "description": "PlugX"}', encoding="utf-8")
        (p / "skills" / "sk-x" / "SKILL.md").write_text(f"---\nname: sk-x\ndescription: {long_desc}\n---\n", encoding="utf-8")
        self.paths.config_json_path.write_text(json.dumps({"plugins": {"plug-x": {"enabled": False}}}), encoding="utf-8")

        proj = self.root / "proj_b5"
        (proj / ".agents").mkdir(parents=True)
        (proj / ".agents" / "skills.json").write_text(
            json.dumps({"entries": [{"path": "~/.gemini/config/plugins/plug-x/skills"}]}),
            encoding="utf-8",
        )
        report = agy_scoper.audit_budget(self.paths, project_dir=proj)
        self.assertEqual(report.workspace_skill_count, 1)
        self.assertGreater(report.total_chars, 250)
        rendered = agy_scoper.format_budget_report(report)
        self.assertIn("Estimated from skill/plugin metadata", rendered)

    def test_b6_no_hyphenated_script_name_in_repo_and_skill_md_script_exists(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        forbidden = "agy" + "-scoper.py"
        for rel in ("README.md", "skills/agy-scoper/SKILL.md", "rules/AGENTS.md"):
            content = (repo_root / rel).read_text(encoding="utf-8")
            self.assertNotIn(forbidden, content, f"Found stale {forbidden} in {rel}")
        skill_md = (repo_root / "skills" / "agy-scoper" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("agy_scoper.py", skill_md)
        self.assertTrue((repo_root / "skills" / "agy-scoper" / "scripts" / "agy_scoper.py").is_file())

    def test_c1_c2_disable_both_dir_and_manifest_name_and_expand_home(self) -> None:
        p = self.paths.config_plugins_dir / "dir-plug"
        p.mkdir()
        (p / "plugin.json").write_text('{"name": "Manifest Plug", "description": "Cloudflare"}', encoding="utf-8")
        plan = agy_scoper.build_migration_plan(self.paths, timestamp="20261202-192400")
        agy_scoper.execute_migration(plan, approved=True)
        cfg = json.loads(self.paths.config_json_path.read_text(encoding="utf-8"))
        self.assertFalse(cfg["plugins"]["dir-plug"]["enabled"])
        self.assertFalse(cfg["plugins"]["Manifest Plug"]["enabled"])

        # --expand-home writes absolute path instead of ~/
        for sname, sdesc in (("py-helper", "Python helper"), ("rust-helper", "Rust Cargo crate")):
            s = self.paths.library_skills_dir / sname
            s.mkdir()
            (s / "SKILL.md").write_text(f"---\nname: {sname}\ndescription: {sdesc}\n---\n", encoding="utf-8")
        proj = self.root / "proj_c2"
        proj.mkdir()
        (proj / "app.py").write_text("print(1)\n", encoding="utf-8")
        scope_plan = agy_scoper.build_scope_plan(self.paths, proj)
        agy_scoper.apply_scope_plan(scope_plan, approved=True, expand_home=True)
        skills_json = json.loads((proj / ".agents" / "skills.json").read_text(encoding="utf-8"))
        self.assertFalse(skills_json["entries"][0]["path"].startswith("~/"))
        self.assertTrue(Path(skills_json["entries"][0]["path"]).is_absolute())


class TestMultiRootGlobalSkills(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.gemini_dir = self.root / ".gemini"
        self.paths = agy_scoper.ScoperPaths.from_gemini_dir(self.gemini_dir)
        self.paths.config_skills_dir.mkdir(parents=True)
        self.paths.config_plugins_dir.mkdir(parents=True)
        self.paths.agents_skills_dir.mkdir(parents=True)
        self.paths.library_skills_dir.mkdir(parents=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _make_skill(self, root: Path, name: str, desc: str) -> Path:
        d = root / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {desc}\n---\n", encoding="utf-8")
        return d

    def test_multi_root_discovery_dedup_and_extra_dirs(self) -> None:
        self._make_skill(self.paths.config_skills_dir, "core-tdd", "Universal test-driven workflow with git")
        self._make_skill(self.paths.config_skills_dir, "shared-skill", "Config version")
        self._make_skill(self.paths.agents_skills_dir, "shared-skill", "Agents duplicate version")
        self._make_skill(self.paths.agents_skills_dir, "agents-vendor", "Agents-only vendor skill")

        extra_dir = self.root / "custom_global_skills"
        self._make_skill(extra_dir, "extra-vendor", "Extra global skill")
        self._make_skill(self.paths.gemini_dir / "skills", "gem-root-skill", "Gemini root skill")
        self._make_skill(self.paths.gemini_dir / "antigravity-cli" / "skills", "cli-root-skill", "CLI root skill")
        agy_scoper.save_scoper_config(
            self.paths,
            core_skills=["core-tdd"],
            core_plugins=[],
            extra_global_skill_dirs=[str(extra_dir)],
        )

        catalog = agy_scoper.load_global_skill_catalog(self.paths, agy_scoper.load_scoper_config(self.paths))
        by_name = {c.dir_name: c for c in catalog}
        self.assertEqual(
            set(by_name.keys()),
            {"core-tdd", "shared-skill", "agents-vendor", "extra-vendor", "gem-root-skill", "cli-root-skill"},
        )
        # config/skills takes precedence on duplicate dir_name
        self.assertIn("Config version", by_name["shared-skill"].description)

    def test_migrate_and_sha256_undo_restores_to_exact_original_roots(self) -> None:
        self._make_skill(self.paths.config_skills_dir, "core-tdd", "Universal test-driven workflow with git")
        self._make_skill(self.paths.config_skills_dir, "cfg-vendor", "Config vendor skill")
        self._make_skill(self.paths.agents_skills_dir, "agents-vendor", "Agents vendor skill")

        plan = agy_scoper.build_migration_plan(self.paths, timestamp="20261202-210000")
        res = agy_scoper.execute_migration(plan, approved=True)
        self.assertTrue(res.executed)
        self.assertIn("cfg-vendor", res.moved_skills)
        self.assertIn("agents-vendor", res.moved_skills)
        self.assertFalse((self.paths.config_skills_dir / "cfg-vendor").exists())
        self.assertFalse((self.paths.agents_skills_dir / "agents-vendor").exists())
        self.assertTrue((self.paths.library_skills_dir / "cfg-vendor" / "SKILL.md").is_file())
        self.assertTrue((self.paths.library_skills_dir / "agents-vendor" / "SKILL.md").is_file())

        manifest = json.loads((plan.backup_dir / "manifest.json").read_text(encoding="utf-8"))
        self.assertIn("skill_sources", manifest)
        self.assertEqual(Path(manifest["skill_sources"]["agents-vendor"]), self.paths.agents_skills_dir)

        undo_res = agy_scoper.execute_undo(self.paths)
        self.assertTrue(undo_res.restored)
        self.assertTrue(undo_res.verified_checksums)
        self.assertTrue((self.paths.config_skills_dir / "cfg-vendor" / "SKILL.md").is_file())
        self.assertTrue((self.paths.agents_skills_dir / "agents-vendor" / "SKILL.md").is_file())
        self.assertFalse((self.paths.library_skills_dir / "agents-vendor").exists())

    def test_audit_budget_counts_all_global_roots(self) -> None:
        self._make_skill(self.paths.config_skills_dir, "s1", "First global skill")
        self._make_skill(self.paths.agents_skills_dir, "s2", "Second global skill in agents")
        report = agy_scoper.audit_budget(self.paths)
        self.assertEqual(report.global_skill_count, 2)

    def test_duplicate_skills_across_two_and_three_roots_migrated_and_restored(self) -> None:
        # Same skill dir_name in 3 global roots with different contents
        self._make_skill(self.paths.config_skills_dir, "dup-vendor", "Config copy v1")
        self._make_skill(self.paths.agents_skills_dir, "dup-vendor", "Agents copy v2")
        cli_skills = self.paths.gemini_dir / "antigravity-cli" / "skills"
        self._make_skill(cli_skills, "dup-vendor", "CLI copy v3")

        # Also pre-existing library skill with same name
        lib_existing = self._make_skill(self.paths.library_skills_dir, "dup-vendor", "Preexisting library copy")

        plan = agy_scoper.build_migration_plan(self.paths, timestamp="20261203-193500", move_skills=["dup-vendor"])
        preview = agy_scoper.format_consent_preview(plan)
        self.assertIn("DUPLICATE", preview)
        self.assertEqual(len(plan.classification.duplicate_skills), 2)

        res = agy_scoper.execute_migration(plan, approved=True)
        self.assertTrue(res.executed)
        # No duplicate or orphaned copies remain in any global root
        self.assertFalse((self.paths.config_skills_dir / "dup-vendor").exists())
        self.assertFalse((self.paths.agents_skills_dir / "dup-vendor").exists())
        self.assertFalse((cli_skills / "dup-vendor").exists())
        # Primary copy is in library
        self.assertIn("Config copy v1", (lib_existing / "SKILL.md").read_text(encoding="utf-8"))

        # Undo restores every original copy byte-for-byte + preexisting library copy
        undo_res = agy_scoper.execute_undo(self.paths)
        self.assertTrue(undo_res.restored)
        self.assertTrue(undo_res.verified_checksums)
        self.assertIn("Config copy v1", (self.paths.config_skills_dir / "dup-vendor" / "SKILL.md").read_text(encoding="utf-8"))
        self.assertIn("Agents copy v2", (self.paths.agents_skills_dir / "dup-vendor" / "SKILL.md").read_text(encoding="utf-8"))
        self.assertIn("CLI copy v3", (cli_skills / "dup-vendor" / "SKILL.md").read_text(encoding="utf-8"))
        self.assertIn("Preexisting library copy", (lib_existing / "SKILL.md").read_text(encoding="utf-8"))

    def test_interrupted_migration_with_duplicates_rolls_back_all_copies(self) -> None:
        self._make_skill(self.paths.config_skills_dir, "dup-rb", "Config rb")
        self._make_skill(self.paths.agents_skills_dir, "dup-rb", "Agents rb")

        plan = agy_scoper.build_migration_plan(self.paths, timestamp="20261203-193600", move_skills=["dup-rb"])
        orig_save = agy_scoper.save_scoper_config

        def _boom(*args, **kwargs):
            raise OSError("disk full")

        agy_scoper.save_scoper_config = _boom
        try:
            with self.assertRaises(RuntimeError):
                agy_scoper.execute_migration(plan, approved=True)
            self.assertIn("Config rb", (self.paths.config_skills_dir / "dup-rb" / "SKILL.md").read_text(encoding="utf-8"))
            self.assertIn("Agents rb", (self.paths.agents_skills_dir / "dup-rb" / "SKILL.md").read_text(encoding="utf-8"))
        finally:
            agy_scoper.save_scoper_config = orig_save


class TestSubfolderManifestsAndActivate(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.gemini_dir = self.root / ".gemini"
        self.paths = agy_scoper.ScoperPaths.from_gemini_dir(self.gemini_dir)
        self.paths.config_skills_dir.mkdir(parents=True)
        self.paths.config_plugins_dir.mkdir(parents=True)
        self.paths.library_skills_dir.mkdir(parents=True)
        self.paths.library_plugins_dir.mkdir(parents=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_one_level_subfolder_manifests_detected_and_ignored_dirs_skipped(self) -> None:
        proj = self.root / "monorepo"
        (proj / "worker").mkdir(parents=True)
        (proj / "worker" / "wrangler.toml").write_text('name = "edge-worker"\n', encoding="utf-8")
        (proj / "backend").mkdir(parents=True)
        (proj / "backend" / "package.json").write_text(
            json.dumps({"dependencies": {"hono": "^4.0.0"}}),
            encoding="utf-8",
        )
        (proj / "node_modules" / "pkg").mkdir(parents=True)
        (proj / "node_modules" / "pkg" / "package.json").write_text(
            json.dumps({"dependencies": {"should_ignore": "1.0.0"}}),
            encoding="utf-8",
        )

        fp = agy_scoper.extract_project_fingerprint(proj)
        self.assertIn("manifest:worker/wrangler.toml", fp.structural_sources)
        self.assertIn("manifest:backend/package.json", fp.structural_sources)
        self.assertIn("hono", fp.structural_tokens)
        self.assertNotIn("should_ignore", fp.structural_tokens)

    def test_scope_scores_enabled_non_core_config_plugins_too(self) -> None:
        # Both plugins are currently ENABLED in config.json (not disabled)
        for dname, desc in (("cf-plug", "Cloudflare Workers wrangler"), ("fb-plug", "Firebase Firestore")):
            p = self.paths.config_plugins_dir / dname
            p.mkdir()
            (p / "plugin.json").write_text(json.dumps({"name": dname, "description": desc}), encoding="utf-8")
        agy_scoper.save_scoper_config(self.paths, core_skills=[], core_plugins=[])
        self.paths.config_json_path.write_text(
            json.dumps({"plugins": {"cf-plug": {"enabled": True}, "fb-plug": {"enabled": True}}}),
            encoding="utf-8",
        )

        proj = self.root / "cf_only"
        (proj / "worker").mkdir(parents=True)
        (proj / "worker" / "wrangler.toml").write_text('name = "w"\n', encoding="utf-8")
        (proj / "README.md").write_text("Cloudflare Workers edge service", encoding="utf-8")
        plan = agy_scoper.build_scope_plan(self.paths, proj)
        self.assertIn("cf-plug", plan.recommended_plugins)
        self.assertEqual(plan.disabled_plugin_skill_paths, [])

    def test_activate_toggles_plugins_and_aborts_on_malformed_config_json(self) -> None:
        # Installed plugins: core-plug, cf-dir (manifest name "Cloudflare Pack"), figma-plug
        for dname, mname, desc in (
            ("core-plug", "core-plug", "Core plugin"),
            ("cf-dir", "Cloudflare Pack", "Cloudflare Workers wrangler"),
            ("figma-plug", "figma-plug", "Figma design"),
        ):
            p = self.paths.config_plugins_dir / dname
            p.mkdir()
            (p / "plugin.json").write_text(json.dumps({"name": mname, "description": desc}), encoding="utf-8")

        agy_scoper.save_scoper_config(self.paths, core_skills=[], core_plugins=["core-plug"])
        self.paths.config_json_path.write_text(
            json.dumps(
                {
                    "theme": "light",
                    "plugins": {
                        "cf-dir": {"enabled": False},
                        "figma-plug": {"enabled": False},
                    },
                }
            ),
            encoding="utf-8",
        )

        proj = self.root / "cf_proj"
        (proj / "worker").mkdir(parents=True)
        (proj / "worker" / "wrangler.toml").write_text('name = "w"\n', encoding="utf-8")
        (proj / "README.md").write_text("Cloudflare Workers wrangler", encoding="utf-8")

        # Scope with --activate via CLI
        rc = agy_scoper.main(
            ["scope", "--gemini-dir", str(self.gemini_dir), "--project", str(proj), "--yes", "--activate"]
        )
        self.assertEqual(rc, 0)

        cfg = json.loads(self.paths.config_json_path.read_text(encoding="utf-8"))
        self.assertEqual(cfg["theme"], "light")
        self.assertTrue(cfg["plugins"]["core-plug"]["enabled"])
        self.assertTrue(cfg["plugins"]["cf-dir"]["enabled"])
        self.assertTrue(cfg["plugins"]["Cloudflare Pack"]["enabled"])
        self.assertFalse(cfg["plugins"]["figma-plug"]["enabled"])
        # Backup of config.json was created before activate modified it
        self.assertTrue(any(p.name.startswith("activate-") for p in self.paths.backups_dir.iterdir()))

        # Malformed config.json aborts cleanly without modification
        bad_cfg = '{"theme": "light",}'
        self.paths.config_json_path.write_text(bad_cfg, encoding="utf-8")
        with self.assertRaises(RuntimeError):
            plan = agy_scoper.build_activate_plan(self.paths, proj)
            agy_scoper.execute_activate(plan, approved=True)
        self.assertEqual(self.paths.config_json_path.read_text(encoding="utf-8"), bad_cfg)

    def test_scope_activate_separate_consent_matrix_and_missing_config_json(self) -> None:
        for dname, desc in (("cf-dir", "Cloudflare Workers wrangler"), ("figma-plug", "Figma design")):
            p = self.paths.config_plugins_dir / dname
            p.mkdir()
            (p / "plugin.json").write_text(json.dumps({"name": dname, "description": desc}), encoding="utf-8")
        agy_scoper.save_scoper_config(self.paths, core_skills=[], core_plugins=[])

        proj = self.root / "consent_proj"
        (proj / "worker").mkdir(parents=True)
        (proj / "worker" / "wrangler.toml").write_text('name = "w"\n', encoding="utf-8")
        (proj / "README.md").write_text("Cloudflare Workers wrangler", encoding="utf-8")

        # 1) Scope Declined + Activation Approved (not reached) -> neither executes
        with mock.patch("builtins.input", side_effect=["no", "yes"]):
            rc = agy_scoper.main(["scope", "--gemini-dir", str(self.gemini_dir), "--project", str(proj), "--activate"])
        self.assertEqual(rc, 1)
        self.assertFalse((proj / ".agents" / "skills.json").exists())
        self.assertFalse(self.paths.config_json_path.exists())

        # 2) Scope Declined + Activation Declined -> neither executes
        with mock.patch("builtins.input", side_effect=["no", "no"]):
            rc = agy_scoper.main(["scope", "--gemini-dir", str(self.gemini_dir), "--project", str(proj), "--activate"])
        self.assertEqual(rc, 1)
        self.assertFalse((proj / ".agents" / "skills.json").exists())
        self.assertFalse(self.paths.config_json_path.exists())

        # 3) Scope Approved + Activation Declined -> only workspace scope executes
        with mock.patch("builtins.input", side_effect=["yes", "no"]):
            rc = agy_scoper.main(["scope", "--gemini-dir", str(self.gemini_dir), "--project", str(proj), "--activate"])
        self.assertEqual(rc, 0)
        self.assertTrue((proj / ".agents" / "skills.json").is_file())
        self.assertFalse(self.paths.config_json_path.exists())

        # 4) Scope Approved + Activation Approved (with missing config.json) -> both execute
        with mock.patch("builtins.input", side_effect=["yes", "yes"]):
            rc = agy_scoper.main(["scope", "--gemini-dir", str(self.gemini_dir), "--project", str(proj), "--activate"])
        self.assertEqual(rc, 0)
        cfg = json.loads(self.paths.config_json_path.read_text(encoding="utf-8"))
        self.assertTrue(cfg["plugins"]["cf-dir"]["enabled"])
        self.assertFalse(cfg["plugins"]["figma-plug"]["enabled"])

    def test_disabled_plugin_matching_dir_and_manifest_name_without_substrings(self) -> None:
        # 1) Plugin with different dir_name ("cf-dir") and manifest name ("Cloudflare Pack"), disabled via manifest name
        p1 = self.paths.config_plugins_dir / "cf-dir"
        (p1 / "skills" / "cf-skill").mkdir(parents=True)
        (p1 / "plugin.json").write_text(
            json.dumps({"name": "Cloudflare Pack", "description": "Cloudflare Workers wrangler"}),
            encoding="utf-8",
        )
        (p1 / "skills" / "cf-skill" / "SKILL.md").write_text(
            "---\nname: cf-skill\ndescription: Cloudflare Workers\n---\n",
            encoding="utf-8",
        )
        # 2) Similar-named plugin ("cf") enabled, and ("cf-extra") disabled via dir_name while enabled via manifest name
        p2 = self.paths.config_plugins_dir / "cf"
        p2.mkdir()
        (p2 / "plugin.json").write_text(json.dumps({"name": "cf", "description": "Short CF"}), encoding="utf-8")

        p3 = self.paths.config_plugins_dir / "cf-extra"
        p3.mkdir()
        (p3 / "plugin.json").write_text(json.dumps({"name": "CF Extra", "description": "Extra"}), encoding="utf-8")

        self.paths.config_json_path.write_text(
            json.dumps(
                {
                    "plugins": {
                        "Cloudflare Pack": {"enabled": False},
                        "cf": {"enabled": True},
                        "cf-extra": {"enabled": False},
                        "CF Extra": {"enabled": True},
                    }
                }
            ),
            encoding="utf-8",
        )

        # audit_budget must count only "cf" (1 active plugin), NOT "cf-dir" or "cf-extra"
        report = agy_scoper.audit_budget(self.paths)
        self.assertEqual(report.global_plugin_count, 1)

        # build_scope_plan must recognize "cf-dir" as disabled via "Cloudflare Pack" and mount its skills/
        proj = self.root / "cf_match_proj"
        (proj / "worker").mkdir(parents=True)
        (proj / "worker" / "wrangler.toml").write_text('name = "w"\n', encoding="utf-8")
        (proj / "README.md").write_text("Cloudflare Workers wrangler", encoding="utf-8")
        plan = agy_scoper.build_scope_plan(self.paths, proj)
        self.assertIn("~/.gemini/config/plugins/cf-dir/skills", plan.disabled_plugin_skill_paths)

        # Malformed config.json does not crash read-only audit_budget
        self.paths.config_json_path.write_text('{"plugins": {', encoding="utf-8")
        report_bad = agy_scoper.audit_budget(self.paths)
        self.assertEqual(report_bad.global_plugin_count, 3)


class TestLibraryUndoProtection(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.gemini_dir = self.root / ".gemini"
        self.paths = agy_scoper.ScoperPaths.from_gemini_dir(self.gemini_dir)
        self.paths.config_skills_dir.mkdir(parents=True)
        self.paths.config_plugins_dir.mkdir(parents=True)
        self.paths.library_skills_dir.mkdir(parents=True)
        self.paths.library_plugins_dir.mkdir(parents=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _make_skill(self, root: Path, name: str, desc: str = "Skill desc", extra_files: dict[str, str] | None = None) -> Path:
        d = root / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {desc}\n---\n", encoding="utf-8")
        if extra_files:
            for rel, content in extra_files.items():
                f = d / rel
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(content, encoding="utf-8")
        return d

    def _make_plugin(self, root: Path, name: str, desc: str = "Plugin desc", skill_desc: str = "Bundled") -> Path:
        d = root / name
        (d / "skills" / "sub-skill").mkdir(parents=True, exist_ok=True)
        (d / "plugin.json").write_text(json.dumps({"name": name, "description": desc}), encoding="utf-8")
        (d / "skills" / "sub-skill" / "SKILL.md").write_text(
            f"---\nname: sub-skill\ndescription: {skill_desc}\n---\n",
            encoding="utf-8",
        )
        return d

    def test_1_and_2_migrated_skill_unchanged_removed_vs_edited_preserved(self) -> None:
        self._make_skill(self.paths.config_skills_dir, "sk-clean", "Clean vendor", {"scripts/run.py": "print(1)\n"})
        self._make_skill(self.paths.config_skills_dir, "sk-edited", "Edited vendor", {"scripts/run.py": "print(1)\n"})

        plan = agy_scoper.build_migration_plan(self.paths, timestamp="20261204-000100")
        agy_scoper.execute_migration(plan, approved=True)

        # Edit sk-edited in library (nested file)
        lib_edited = self.paths.library_skills_dir / "sk-edited"
        (lib_edited / "scripts" / "run.py").write_text("print('user edit')\n", encoding="utf-8")

        undo_res = agy_scoper.execute_undo(self.paths, backup_name="agy-scoper-20261204-000100")
        self.assertTrue(undo_res.restored)
        # Unchanged skill removed from library and restored to global
        self.assertFalse((self.paths.library_skills_dir / "sk-clean").exists())
        self.assertTrue((self.paths.config_skills_dir / "sk-clean" / "SKILL.md").is_file())
        # Edited skill preserved in library AND original restored to global
        self.assertEqual((lib_edited / "scripts" / "run.py").read_text(encoding="utf-8"), "print('user edit')\n")
        self.assertEqual(
            (self.paths.config_skills_dir / "sk-edited" / "scripts" / "run.py").read_text(encoding="utf-8"),
            "print(1)\n",
        )
        self.assertTrue(any("sk-edited" in w and str(lib_edited) in w for w in undo_res.warnings))

    def test_3_and_4_migrated_plugin_unchanged_removed_vs_modified_preserved(self) -> None:
        # Simulate a backup that recorded moved_plugins (e.g. legacy or plugin-move backup)
        p_clean = self._make_plugin(self.paths.library_plugins_dir, "plug-clean")
        p_mod = self._make_plugin(self.paths.library_plugins_dir, "plug-mod")
        bdir = self.paths.backups_dir / "agy-scoper-20261204-000200"
        (bdir / "config" / "plugins").mkdir(parents=True)
        agy_scoper._copy_if_exists(p_clean, bdir / "config" / "plugins" / "plug-clean")
        agy_scoper._copy_if_exists(p_mod, bdir / "config" / "plugins" / "plug-mod")

        manifest = {
            "schema_version": 2,
            "library_hash_version": 1,
            "timestamp": "20261204-000200",
            "moved_skills": [],
            "moved_plugins": ["plug-clean", "plug-mod"],
            "post_library_skill_hashes": {},
            "post_library_plugin_hashes": {
                "plug-clean": agy_scoper._hash_dir_digest(p_clean),
                "plug-mod": agy_scoper._hash_dir_digest(p_mod),
            },
            "checksums": agy_scoper._hash_tree(bdir / "config"),
        }
        (bdir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        # Modify bundled skill inside plug-mod
        (p_mod / "skills" / "sub-skill" / "SKILL.md").write_text("USER MODIFIED BUNDLED SKILL", encoding="utf-8")

        undo_res = agy_scoper.execute_undo(self.paths, backup_name="agy-scoper-20261204-000200")
        self.assertTrue(undo_res.restored)
        self.assertFalse(p_clean.exists())
        self.assertTrue((self.paths.config_plugins_dir / "plug-clean" / "plugin.json").is_file())
        self.assertEqual(
            (p_mod / "skills" / "sub-skill" / "SKILL.md").read_text(encoding="utf-8"),
            "USER MODIFIED BUNDLED SKILL",
        )
        self.assertTrue(any("plug-mod" in w and str(p_mod) in w for w in undo_res.warnings))

    def test_5_and_6_preexisting_library_skill_unchanged_restored_vs_modified_preserved(self) -> None:
        self._make_skill(self.paths.library_skills_dir, "pre-clean", "Original lib clean")
        self._make_skill(self.paths.library_skills_dir, "pre-mod", "Original lib mod")
        self._make_skill(self.paths.config_skills_dir, "pre-clean", "Global clean")
        self._make_skill(self.paths.config_skills_dir, "pre-mod", "Global mod")

        plan = agy_scoper.build_migration_plan(self.paths, timestamp="20261204-000300")
        agy_scoper.execute_migration(plan, approved=True)

        # Modify pre-mod in library after migration
        lib_mod = self.paths.library_skills_dir / "pre-mod"
        (lib_mod / "SKILL.md").write_text("POST MIGRATION USER EDIT", encoding="utf-8")

        undo_res = agy_scoper.execute_undo(self.paths, backup_name="agy-scoper-20261204-000300")
        self.assertTrue(undo_res.restored)
        # Unchanged pre-clean restored to original library version
        self.assertIn("Original lib clean", (self.paths.library_skills_dir / "pre-clean" / "SKILL.md").read_text(encoding="utf-8"))
        # Modified pre-mod preserved in library AND original backup preserved intact
        self.assertEqual((lib_mod / "SKILL.md").read_text(encoding="utf-8"), "POST MIGRATION USER EDIT")
        pre_backup = plan.backup_dir / "library_preexisting" / "skills" / "pre-mod"
        self.assertIn("Original lib mod", (pre_backup / "SKILL.md").read_text(encoding="utf-8"))
        self.assertTrue(any("pre-mod" in w and str(lib_mod) in w and str(pre_backup) in w for w in undo_res.warnings))

    def test_7_preexisting_library_plugin_modified_preserved_with_backup(self) -> None:
        p_live = self._make_plugin(self.paths.library_plugins_dir, "pre-plug", skill_desc="User edited plugin")
        bdir = self.paths.backups_dir / "agy-scoper-20261204-000400"
        pre_plug_bak = self._make_plugin(bdir / "library_preexisting" / "plugins", "pre-plug", skill_desc="Original lib plugin")
        (bdir / "config" / "plugins").mkdir(parents=True)
        self._make_plugin(bdir / "config" / "plugins", "pre-plug", skill_desc="Global plugin")

        manifest = {
            "schema_version": 2,
            "library_hash_version": 1,
            "timestamp": "20261204-000400",
            "moved_skills": [],
            "moved_plugins": ["pre-plug"],
            "preexisting_library": [],
            "preexisting_library_plugins": ["pre-plug"],
            "post_library_skill_hashes": {},
            "post_library_plugin_hashes": {"pre-plug": "0" * 64},
            "checksums": agy_scoper._hash_tree(bdir / "config"),
            "preexisting_library_checksums": agy_scoper._hash_tree(bdir / "library_preexisting"),
        }
        (bdir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        undo_res = agy_scoper.execute_undo(self.paths, backup_name="agy-scoper-20261204-000400")
        self.assertTrue(undo_res.restored)
        self.assertIn("User edited plugin", (p_live / "skills" / "sub-skill" / "SKILL.md").read_text(encoding="utf-8"))
        self.assertIn("Original lib plugin", (pre_plug_bak / "skills" / "sub-skill" / "SKILL.md").read_text(encoding="utf-8"))
        self.assertTrue(any("pre-plug" in w and str(p_live) in w and str(pre_plug_bak) in w for w in undo_res.warnings))

    def test_8_and_9_multiple_conflicts_and_repeated_undo_idempotent(self) -> None:
        self._make_skill(self.paths.config_skills_dir, "s1", "Skill 1")
        self._make_skill(self.paths.config_skills_dir, "s2", "Skill 2")
        self._make_skill(self.paths.library_skills_dir, "s2", "Original lib s2")

        plan = agy_scoper.build_migration_plan(self.paths, timestamp="20261204-000500")
        agy_scoper.execute_migration(plan, approved=True)

        (self.paths.library_skills_dir / "s1" / "SKILL.md").write_text("EDIT S1", encoding="utf-8")
        (self.paths.library_skills_dir / "s2" / "SKILL.md").write_text("EDIT S2", encoding="utf-8")

        undo1 = agy_scoper.execute_undo(self.paths, backup_name="agy-scoper-20261204-000500")
        self.assertTrue(undo1.restored)
        self.assertTrue(any("s1" in w for w in undo1.warnings))
        self.assertTrue(any("s2" in w for w in undo1.warnings))
        self.assertEqual((self.paths.library_skills_dir / "s1" / "SKILL.md").read_text(encoding="utf-8"), "EDIT S1")
        self.assertEqual((self.paths.library_skills_dir / "s2" / "SKILL.md").read_text(encoding="utf-8"), "EDIT S2")

        # Repeated undo remains safe and preserves both edits
        undo2 = agy_scoper.execute_undo(self.paths, backup_name="agy-scoper-20261204-000500")
        self.assertTrue(undo2.restored)
        self.assertEqual((self.paths.library_skills_dir / "s1" / "SKILL.md").read_text(encoding="utf-8"), "EDIT S1")
        self.assertEqual((self.paths.library_skills_dir / "s2" / "SKILL.md").read_text(encoding="utf-8"), "EDIT S2")

    def test_10_missing_or_corrupted_hash_never_deletes_user_data(self) -> None:
        self._make_skill(self.paths.config_skills_dir, "sk-nohash", "Skill nohash")
        plan = agy_scoper.build_migration_plan(self.paths, timestamp="20261204-000600")
        agy_scoper.execute_migration(plan, approved=True)

        # Remove recorded hash from manifest.json (simulating missing/corrupted hash metadata)
        mpath = plan.backup_dir / "manifest.json"
        mdata = json.loads(mpath.read_text(encoding="utf-8"))
        mdata["post_library_skill_hashes"] = {}
        mpath.write_text(json.dumps(mdata, indent=2), encoding="utf-8")

        undo_res = agy_scoper.execute_undo(self.paths, backup_name="agy-scoper-20261204-000600")
        self.assertTrue(undo_res.restored)
        # Never silently delete user data when v2 hash is missing
        self.assertTrue((self.paths.library_skills_dir / "sk-nohash" / "SKILL.md").is_file())
        self.assertTrue(any("sk-nohash" in w for w in undo_res.warnings))

    def test_11_legacy_backup_without_new_hash_fields_safe_and_compatible(self) -> None:
        # Legacy backup (no schema_version, no post_library_skill_hashes)
        bdir = self.paths.backups_dir / "agy-scoper-20261204-000700"
        self._make_skill(bdir / "config" / "skills", "leg-clean", "Legacy clean")
        self._make_skill(bdir / "config" / "skills", "leg-mod", "Legacy mod")
        self._make_skill(self.paths.library_skills_dir, "leg-clean", "Legacy clean")
        self._make_skill(self.paths.library_skills_dir, "leg-mod", "User edited legacy mod")

        manifest = {
            "timestamp": "20261204-000700",
            "moved_skills": ["leg-clean", "leg-mod"],
            "moved_plugins": [],
        }
        (bdir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        undo_res = agy_scoper.execute_undo(self.paths, backup_name="agy-scoper-20261204-000700")
        self.assertTrue(undo_res.restored)
        # Unmodified legacy skill removed cleanly; modified legacy skill preserved conservatively
        self.assertFalse((self.paths.library_skills_dir / "leg-clean").exists())
        self.assertTrue((self.paths.library_skills_dir / "leg-mod" / "SKILL.md").is_file())
        self.assertTrue(any("leg-mod" in w for w in undo_res.warnings))


class TestWindowsPathSerialization(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.gemini_dir = self.root / ".gemini"
        self.paths = agy_scoper.ScoperPaths.from_gemini_dir(self.gemini_dir)
        self.paths.config_skills_dir.mkdir(parents=True)
        self.paths.config_plugins_dir.mkdir(parents=True)
        self.paths.library_skills_dir.mkdir(parents=True)
        self.paths.library_plugins_dir.mkdir(parents=True)

        s = self.paths.library_skills_dir / "py-helper"
        s.mkdir()
        (s / "SKILL.md").write_text("---\nname: py-helper\ndescription: Python pyproject helper.\n---\n", encoding="utf-8")
        s2 = self.paths.library_skills_dir / "rust-helper"
        s2.mkdir()
        (s2 / "SKILL.md").write_text("---\nname: rust-helper\ndescription: Rust cargo helper.\n---\n", encoding="utf-8")

        p = self.paths.library_plugins_dir / "py-pack"
        p.mkdir()
        (p / "plugin.json").write_text(json.dumps({"name": "py-pack", "description": "Python pyproject pack"}), encoding="utf-8")
        p2 = self.paths.library_plugins_dir / "rust-pack"
        p2.mkdir()
        (p2 / "plugin.json").write_text(json.dumps({"name": "rust-pack", "description": "Rust cargo pack"}), encoding="utf-8")

        self.proj = self.root / "my_py_proj"
        self.proj.mkdir()
        (self.proj / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
        (self.proj / "app.py").write_text("print('python')\n", encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_1_windows_default_path_serialization_produces_absolute_path(self) -> None:
        with unittest.mock.patch.object(agy_scoper, "_is_windows", return_value=True):
            plan = agy_scoper.build_scope_plan(self.paths, self.proj)
            res = agy_scoper.apply_scope_plan(plan, approved=True)
            self.assertTrue(res.written)
            skills_data = json.loads((self.proj / ".agents" / "skills.json").read_text(encoding="utf-8"))
            plugins_data = json.loads((self.proj / ".agents" / "plugins.json").read_text(encoding="utf-8"))
            skill_path = skills_data["entries"][0]["path"]
            plugin_path = plugins_data["entries"][0]["path"]
            self.assertFalse(skill_path.startswith("~"))
            self.assertFalse(plugin_path.startswith("~"))
            self.assertEqual(skill_path, str(self.paths.library_skills_dir.resolve()))
            self.assertEqual(plugin_path, str(self.paths.library_plugins_dir.resolve()))

    def test_2_windows_home_relative_input_resolved_correctly(self) -> None:
        self.assertEqual(
            agy_scoper._resolve_gemini_subpath("~/.gemini/library/skills", self.paths, expand_home=True),
            str(self.paths.library_skills_dir.resolve()),
        )
        self.assertEqual(
            agy_scoper._resolve_gemini_subpath("~\\.gemini\\library\\skills", self.paths, expand_home=True),
            str(self.paths.library_skills_dir.resolve()),
        )
        custom = agy_scoper._resolve_gemini_subpath("~/custom dir//skills", self.paths, expand_home=True)
        self.assertFalse(custom.startswith("~"))
        self.assertTrue(Path(custom).is_absolute())
        self.assertNotIn("\\\\", custom)

        with unittest.mock.patch.object(Path, "expanduser", return_value=Path("~/unresolvable/skills")):
            with self.assertRaises(ValueError):
                agy_scoper._resolve_gemini_subpath("~/unresolvable/skills", self.paths, expand_home=True)

    def test_3_paths_containing_spaces_work(self) -> None:
        spaced_gemini = self.root / "My User Dir" / ".gemini"
        spaced_paths = agy_scoper.ScoperPaths.from_gemini_dir(spaced_gemini)
        spaced_paths.library_skills_dir.mkdir(parents=True)
        spaced_paths.config_plugins_dir.mkdir(parents=True)
        sk = spaced_paths.library_skills_dir / "py-helper"
        sk.mkdir()
        (sk / "SKILL.md").write_text("---\nname: py-helper\ndescription: Python pyproject helper.\n---\n", encoding="utf-8")
        sk2 = spaced_paths.library_skills_dir / "rust-helper"
        sk2.mkdir()
        (sk2 / "SKILL.md").write_text("---\nname: rust-helper\ndescription: Rust cargo helper.\n---\n", encoding="utf-8")

        with unittest.mock.patch.object(agy_scoper, "_is_windows", return_value=True):
            plan = agy_scoper.build_scope_plan(spaced_paths, self.proj)
            agy_scoper.apply_scope_plan(plan, approved=True)
            data = json.loads((self.proj / ".agents" / "skills.json").read_text(encoding="utf-8"))
            resolved_path = data["entries"][0]["path"]
            self.assertIn("My User Dir", resolved_path)
            self.assertEqual(resolved_path, str(spaced_paths.library_skills_dir.resolve()))
            self.assertTrue(Path(resolved_path).is_dir())

    def test_4_existing_expand_home_flag_compatible(self) -> None:
        rc = agy_scoper.main([
            "scope",
            "--gemini-dir", str(self.gemini_dir),
            "--project", str(self.proj),
            "--yes",
            "--expand-home",
        ])
        self.assertEqual(rc, 0)
        data = json.loads((self.proj / ".agents" / "skills.json").read_text(encoding="utf-8"))
        self.assertEqual(data["entries"][0]["path"], str(self.paths.library_skills_dir.resolve()))

    def test_5_relative_paths_preserved_when_explicitly_requested(self) -> None:
        self.assertEqual(
            agy_scoper._resolve_gemini_subpath("../disposable_skills", self.paths, expand_home=True),
            "../disposable_skills",
        )
        self.assertEqual(
            agy_scoper._resolve_gemini_subpath("./my-skills", self.paths, expand_home=True),
            "./my-skills",
        )
        plan = agy_scoper.build_scope_plan(self.paths, self.proj)
        agy_scoper.apply_scope_plan(plan, approved=True, expand_home=False)
        data = json.loads((self.proj / ".agents" / "skills.json").read_text(encoding="utf-8"))
        self.assertEqual(data["entries"][0]["path"], "~/.gemini/library/skills")

    def test_6_linux_macos_behavior_unchanged(self) -> None:
        for plat in ("linux", "darwin"):
            with unittest.mock.patch.object(agy_scoper, "_is_windows", return_value=False):
                with unittest.mock.patch.object(sys, "platform", plat):
                    plan = agy_scoper.build_scope_plan(self.paths, self.proj)
                    agy_scoper.apply_scope_plan(plan, approved=True)
                    skills_data = json.loads((self.proj / ".agents" / "skills.json").read_text(encoding="utf-8"))
                    plugins_data = json.loads((self.proj / ".agents" / "plugins.json").read_text(encoding="utf-8"))
                    self.assertEqual(skills_data["entries"][0]["path"], "~/.gemini/library/skills")
                    self.assertEqual(plugins_data["entries"][0]["path"], "~/.gemini/library/plugins")

                    agy_scoper.apply_scope_plan(plan, approved=True, expand_home=True)
                    skills_exp = json.loads((self.proj / ".agents" / "skills.json").read_text(encoding="utf-8"))
                    self.assertEqual(skills_exp["entries"][0]["path"], str(self.paths.library_skills_dir.resolve()))

    def test_7_generated_json_valid_and_clean_separators(self) -> None:
        with unittest.mock.patch.object(agy_scoper, "_is_windows", return_value=True):
            plan = agy_scoper.build_scope_plan(self.paths, self.proj)
            agy_scoper.apply_scope_plan(plan, approved=True)
            for fname in ("skills.json", "plugins.json"):
                raw = (self.proj / ".agents" / fname).read_text(encoding="utf-8")
                parsed = json.loads(raw)
                self.assertIn("entries", parsed)
                for entry in parsed["entries"]:
                    self.assertEqual(entry.get("_managed_by"), "agy-scoper")
                    self.assertNotIn("//", entry["path"])
                    self.assertNotIn("\\\\", entry["path"])

    def test_8_repeated_scope_operations_no_duplicate_entries(self) -> None:
        agents_dir = self.proj / ".agents"
        agents_dir.mkdir(parents=True, exist_ok=True)
        (agents_dir / "skills.json").write_text(
            json.dumps({"entries": [{"path": "./custom-skills"}]}),
            encoding="utf-8",
        )
        with unittest.mock.patch.object(agy_scoper, "_is_windows", return_value=True):
            plan = agy_scoper.build_scope_plan(self.paths, self.proj)
            agy_scoper.apply_scope_plan(plan, approved=True)
            agy_scoper.apply_scope_plan(plan, approved=True)
            data = json.loads((agents_dir / "skills.json").read_text(encoding="utf-8"))
            paths = [e["path"] for e in data["entries"]]
            self.assertIn("./custom-skills", paths)
            self.assertEqual(paths.count(str(self.paths.library_skills_dir.resolve())), 1)
            self.assertEqual(len(paths), 2)


class TestPhase1BugFixes(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.gemini_dir = self.root / ".gemini"
        self.paths = agy_scoper.ScoperPaths.from_gemini_dir(self.gemini_dir)
        self.paths.config_skills_dir.mkdir(parents=True)
        self.paths.config_plugins_dir.mkdir(parents=True)
        self.paths.library_skills_dir.mkdir(parents=True)
        self.paths.library_plugins_dir.mkdir(parents=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_1_zero_match_rescope_clears_stale_managed_entries_and_cli_output(self) -> None:
        s = self.paths.library_skills_dir / "py-helper"
        s.mkdir()
        (s / "SKILL.md").write_text("---\nname: py-helper\ndescription: Python pyproject helper.\n---\n", encoding="utf-8")
        s2 = self.paths.library_skills_dir / "rust-helper"
        s2.mkdir()
        (s2 / "SKILL.md").write_text("---\nname: rust-helper\ndescription: Rust cargo helper.\n---\n", encoding="utf-8")

        proj = self.root / "proj_stale"
        proj.mkdir()
        (proj / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
        (proj / "app.py").write_text("print('python')\n", encoding="utf-8")
        agents_dir = proj / ".agents"
        agents_dir.mkdir()
        (agents_dir / "skills.json").write_text(
            json.dumps({"entries": [{"path": "./user-custom"}]}),
            encoding="utf-8",
        )

        # First scope matches py-helper
        plan1 = agy_scoper.build_scope_plan(self.paths, proj)
        self.assertIn("py-helper", plan1.recommended_skills)
        agy_scoper.apply_scope_plan(plan1, approved=True)

        # Remove project files so re-scope has zero matches
        (proj / "pyproject.toml").unlink()
        (proj / "app.py").unlink()
        (proj / "README.md").write_text("empty\n", encoding="utf-8")

        plan2 = agy_scoper.build_scope_plan(self.paths, proj)
        self.assertEqual(plan2.recommended_skills, [])
        res2 = agy_scoper.apply_scope_plan(plan2, approved=True)
        self.assertTrue(res2.written)

        skills_data = json.loads((agents_dir / "skills.json").read_text(encoding="utf-8"))
        paths_list = [e["path"] for e in skills_data["entries"]]
        self.assertEqual(paths_list, ["./user-custom"])
        state_data = json.loads((agents_dir / "agy-scoper.json").read_text(encoding="utf-8"))
        self.assertEqual(state_data["recommended_skills"], [])

        # Re-running CLI when nothing changes must not print "Wrote None and None"
        import io
        from contextlib import redirect_stdout

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = agy_scoper.main([
                "scope",
                "--gemini-dir", str(self.gemini_dir),
                "--project", str(proj),
                "--yes",
            ])
        self.assertEqual(rc, 0)
        self.assertNotIn("Wrote None", buf.getvalue())

    def test_2_no_false_drift_with_extra_extension_tokens(self) -> None:
        s1 = self.paths.library_skills_dir / "zig-helper"
        s1.mkdir()
        (s1 / "SKILL.md").write_text("---\nname: zig-helper\ndescription: Zig build helper.\n---\n", encoding="utf-8")
        s2 = self.paths.library_skills_dir / "rust-helper"
        s2.mkdir()
        (s2 / "SKILL.md").write_text("---\nname: rust-helper\ndescription: Rust cargo helper.\n---\n", encoding="utf-8")

        self.paths.scoper_config_path.write_text(
            json.dumps({
                "core_skills": [],
                "core_plugins": [],
                "extra_extension_tokens": {".zig": "zig"},
            }),
            encoding="utf-8",
        )

        proj = self.root / "zig_proj"
        proj.mkdir()
        (proj / "main.zig").write_text("const std = @import(\"std\");\n", encoding="utf-8")

        plan = agy_scoper.build_scope_plan(self.paths, proj)
        agy_scoper.apply_scope_plan(plan, approved=True)

        report = agy_scoper.audit_budget(self.paths, project_dir=proj)
        self.assertFalse(report.scope_drift, f"Unexpected drift: {report.scope_drift_details}")

    def test_3_duplicate_skill_content_differs_flagged_in_preview_and_restored(self) -> None:
        self.paths.agents_skills_dir.mkdir(parents=True)
        cfg_sk = self.paths.config_skills_dir / "shared-sk"
        cfg_sk.mkdir()
        (cfg_sk / "SKILL.md").write_text("---\nname: shared-sk\ndescription: Config copy.\n---\n", encoding="utf-8")
        ag_sk = self.paths.agents_skills_dir / "shared-sk"
        ag_sk.mkdir()
        (ag_sk / "SKILL.md").write_text("---\nname: shared-sk\ndescription: Customized agents copy.\n---\n", encoding="utf-8")

        plan = agy_scoper.build_migration_plan(self.paths, timestamp="20261205-120500")
        preview = agy_scoper.format_consent_preview(plan)
        self.assertIn("DUPLICATE", preview)
        self.assertIn("DIFFERENT CONTENT", preview)

        res = agy_scoper.execute_migration(plan, approved=True)
        self.assertTrue(res.executed)
        undo_res = agy_scoper.execute_undo(self.paths)
        self.assertTrue(undo_res.restored)
        self.assertIn("Customized agents copy", (ag_sk / "SKILL.md").read_text(encoding="utf-8"))

    def test_4_first_migration_plugin_preview_explicit_and_preserves_fields(self) -> None:
        plug = self.paths.config_plugins_dir / "custom-plug"
        plug.mkdir()
        (plug / "plugin.json").write_text(
            json.dumps({"name": "custom-plug", "description": "Custom workflow plugin"}),
            encoding="utf-8",
        )
        (plug / "mcp_config.json").write_text('{"mcpServers": {}}', encoding="utf-8")
        self.paths.config_json_path.write_text(
            json.dumps({
                "plugins": {
                    "custom-plug": {
                        "enabled": True,
                        "installProvenance": {"installedAt": "2026-12-01T00:00:00Z"},
                    }
                },
                "sidecars": {"s": {"enabled": True}},
                "userSettings": {"theme": "light"},
            }),
            encoding="utf-8",
        )

        plan = agy_scoper.build_migration_plan(self.paths, timestamp="20261205-120600")
        preview = agy_scoper.format_consent_preview(plan)
        self.assertIn("No scoper.json exists yet", preview)
        self.assertIn("mcp_config.json", preview)

        res = agy_scoper.execute_migration(plan, approved=True)
        self.assertTrue(res.executed)
        cfg = json.loads(self.paths.config_json_path.read_text(encoding="utf-8"))
        self.assertFalse(cfg["plugins"]["custom-plug"]["enabled"])
        self.assertEqual(cfg["plugins"]["custom-plug"]["installProvenance"], {"installedAt": "2026-12-01T00:00:00Z"})
        self.assertEqual(cfg["sidecars"], {"s": {"enabled": True}})
        self.assertEqual(cfg["userSettings"], {"theme": "light"})


if __name__ == "__main__":
    unittest.main()
