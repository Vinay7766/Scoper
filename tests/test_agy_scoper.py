import json
import sys
import tempfile
import unittest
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
        self.assertEqual(skills_json["entries"][0]["path"], "~/.gemini/library/skills")
        self.assertIn("stripe-billing", skills_json["entries"][0]["include_only"])
        self.assertEqual(plugins_json["entries"][0]["path"], "~/.gemini/library/plugins")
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
        self.assertIn("~/.gemini/config/plugins/cloud-kit/skills", skill_paths)
        # Disabled config plugin must NOT be placed in .agents/plugins.json under library/plugins
        plugin_includes = [
            name for e in plugins_json["entries"] for name in e.get("include_only", [])
        ]
        self.assertNotIn("cloud-kit", plugin_includes)

    def test_stopwords_and_one_line_plugin_descriptions_prevent_generic_false_matches(self) -> None:
        # Generic words in STOPWORDS must be stripped
        tokens = agy_scoper.tokenize("Build a Python app with json data, code, user files, and project setup")
        for generic in ("app", "build", "json", "data", "code", "user", "files", "project"):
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
        # Python & tests signals should appear multiple times (from extension + manifest + dir)
        self.assertGreater(fp.tokens.count("python"), fp.tokens.count("flutter"))
        self.assertIn("tests", fp.tokens)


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


if __name__ == "__main__":
    unittest.main()
