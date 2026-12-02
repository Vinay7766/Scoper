import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "skills" / "agy-scoper" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import agy_scoper  # noqa: E402


class TestPathsDiscoveryAndClassification(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.gemini_dir = Path(self.tmp.name) / ".gemini"
        self.config_skills = self.gemini_dir / "config" / "skills"
        self.config_plugins = self.gemini_dir / "config" / "plugins"
        self.config_skills.mkdir(parents=True)
        self.config_plugins.mkdir(parents=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _make_skill(self, root: Path, name: str, content: str = "# Skill\n") -> Path:
        skill_dir = root / name
        skill_dir.mkdir(parents=True, exist_ok=True)
        (skill_dir / "SKILL.md").write_text(content, encoding="utf-8")
        return skill_dir

    def _make_plugin(self, root: Path, name: str, marker: str = "plugin.json") -> Path:
        plugin_dir = root / name
        marker_path = plugin_dir / marker
        marker_path.parent.mkdir(parents=True, exist_ok=True)
        marker_path.write_text(f'{{"name": "{name}"}}', encoding="utf-8")
        return plugin_dir

    def test_scoper_paths_resolution(self) -> None:
        paths = agy_scoper.ScoperPaths.from_gemini_dir(self.gemini_dir)
        self.assertEqual(paths.gemini_dir, self.gemini_dir)
        self.assertEqual(paths.config_dir, self.gemini_dir / "config")
        self.assertEqual(paths.config_skills_dir, self.gemini_dir / "config" / "skills")
        self.assertEqual(paths.config_plugins_dir, self.gemini_dir / "config" / "plugins")
        self.assertEqual(paths.library_dir, self.gemini_dir / "library")
        self.assertEqual(paths.library_skills_dir, self.gemini_dir / "library" / "skills")
        self.assertEqual(paths.library_plugins_dir, self.gemini_dir / "library" / "plugins")
        self.assertEqual(paths.backups_dir, self.gemini_dir / "backups")

    def test_discover_skills_ignores_non_skill_entries(self) -> None:
        self._make_skill(self.config_skills, "test-driven-development")
        self._make_skill(self.config_skills, "flutter-add-widget-test")
        (self.config_skills / "not-a-skill-dir").mkdir()
        (self.config_skills / "stray-file.txt").write_text("hi", encoding="utf-8")

        discovered = agy_scoper.discover_skills(self.config_skills)
        self.assertEqual([d.name for d in discovered], ["flutter-add-widget-test", "test-driven-development"])

    def test_discover_plugins_supports_native_and_extension_markers(self) -> None:
        self._make_plugin(self.config_plugins, "cloudflare", "plugin.json")
        self._make_plugin(self.config_plugins, "flutter", ".antigravity-plugin/plugin.json")
        self._make_plugin(self.config_plugins, "firebase", ".gemini-plugin/plugin.json")
        (self.config_plugins / "empty-dir").mkdir()

        discovered = agy_scoper.discover_plugins(self.config_plugins)
        self.assertEqual([d.name for d in discovered], ["cloudflare", "firebase", "flutter"])

    def test_classify_items_separates_universal_core_from_stack_library(self) -> None:
        self._make_skill(self.config_skills, "test-driven-development")
        self._make_skill(self.config_skills, "debugging-and-error-recovery")
        self._make_skill(self.config_skills, "git-workflow-and-versioning")
        self._make_skill(self.config_skills, "spec-driven-development")
        self._make_skill(self.config_skills, "agy-scoper")
        self._make_skill(self.config_skills, "flutter-add-widget-test")
        self._make_skill(self.config_skills, "firebase-auth-basics")
        self._make_skill(self.config_skills, "workers-development")

        self._make_plugin(self.config_plugins, "agy-scoper")
        self._make_plugin(self.config_plugins, "cloudflare")
        self._make_plugin(self.config_plugins, "flutter")

        paths = agy_scoper.ScoperPaths.from_gemini_dir(self.gemini_dir)
        result = agy_scoper.classify_items(paths)

        self.assertEqual(
            [s.name for s in result.core_skills],
            [
                "agy-scoper",
                "debugging-and-error-recovery",
                "git-workflow-and-versioning",
                "spec-driven-development",
                "test-driven-development",
            ],
        )
        self.assertEqual(
            [s.name for s in result.library_skills],
            ["firebase-auth-basics", "flutter-add-widget-test", "workers-development"],
        )
        self.assertEqual([p.name for p in result.core_plugins], ["agy-scoper"])
        self.assertEqual([p.name for p in result.library_plugins], ["cloudflare", "flutter"])


class TestMigratorAndUndo(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.gemini_dir = Path(self.tmp.name) / ".gemini"
        self.paths = agy_scoper.ScoperPaths.from_gemini_dir(self.gemini_dir)
        self.paths.config_skills_dir.mkdir(parents=True)
        self.paths.config_plugins_dir.mkdir(parents=True)

        self._make_skill("test-driven-development", "# TDD Core\n")
        self._make_skill("agy-scoper", "# Scoper Core\n")
        self._make_skill("flutter-add-widget-test", "# Flutter Test\n")
        self._make_skill("firebase-auth-basics", "# Firebase Auth\n")

        self._make_plugin("agy-scoper")
        self._make_plugin("cloudflare")
        self.paths.config_json_path.write_text('{"plugins": {"cloudflare": {"enabled": true}}}', encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _make_skill(self, name: str, content: str) -> None:
        d = self.paths.config_skills_dir / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "SKILL.md").write_text(content, encoding="utf-8")

    def _make_plugin(self, name: str) -> None:
        d = self.paths.config_plugins_dir / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "plugin.json").write_text(f'{{"name": "{name}"}}', encoding="utf-8")

    def test_migration_refused_without_consent_makes_zero_changes(self) -> None:
        plan = agy_scoper.build_migration_plan(self.paths, timestamp="20261202-150000")
        preview = agy_scoper.format_consent_preview(plan)
        self.assertIn("test-driven-development", preview)
        self.assertIn("flutter-add-widget-test", preview)
        self.assertIn("agy-scoper-20261202-150000", preview)

        result = agy_scoper.execute_migration(plan, approved=False)
        self.assertFalse(result.executed)
        self.assertTrue((self.paths.config_skills_dir / "flutter-add-widget-test").is_dir())
        self.assertFalse(self.paths.library_skills_dir.exists())
        self.assertFalse(plan.backup_dir.exists())

    def test_migration_and_undo_restores_byte_for_byte(self) -> None:
        plan = agy_scoper.build_migration_plan(self.paths, timestamp="20261202-150001")
        result = agy_scoper.execute_migration(plan, approved=True)

        self.assertTrue(result.executed)
        self.assertTrue((plan.backup_dir / "manifest.json").is_file())
        self.assertTrue((self.paths.config_skills_dir / "test-driven-development").is_dir())
        self.assertTrue((self.paths.config_skills_dir / "agy-scoper").is_dir())
        self.assertFalse((self.paths.config_skills_dir / "flutter-add-widget-test").exists())
        self.assertFalse((self.paths.config_skills_dir / "firebase-auth-basics").exists())
        self.assertTrue((self.paths.library_skills_dir / "flutter-add-widget-test" / "SKILL.md").is_file())
        self.assertTrue((self.paths.library_skills_dir / "firebase-auth-basics" / "SKILL.md").is_file())
        self.assertFalse((self.paths.config_plugins_dir / "cloudflare").exists())
        self.assertTrue((self.paths.library_plugins_dir / "cloudflare" / "plugin.json").is_file())

        undo_result = agy_scoper.execute_undo(self.paths)
        self.assertTrue(undo_result.restored)
        self.assertEqual(
            (self.paths.config_skills_dir / "flutter-add-widget-test" / "SKILL.md").read_text(encoding="utf-8"),
            "# Flutter Test\n",
        )
        self.assertEqual(
            (self.paths.config_skills_dir / "firebase-auth-basics" / "SKILL.md").read_text(encoding="utf-8"),
            "# Firebase Auth\n",
        )
        self.assertTrue((self.paths.config_plugins_dir / "cloudflare" / "plugin.json").is_file())
        self.assertEqual(
            self.paths.config_json_path.read_text(encoding="utf-8"),
            '{"plugins": {"cloudflare": {"enabled": true}}}',
        )
        self.assertFalse((self.paths.library_skills_dir / "flutter-add-widget-test").exists())
        self.assertFalse((self.paths.library_plugins_dir / "cloudflare").exists())


if __name__ == "__main__":
    unittest.main()
