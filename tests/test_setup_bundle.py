"""The /setup bundle works on its own once copied into a project's tools/rds/."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / "skills/gates/setup/scripts"
EXAMPLE = ROOT / "examples/minimal-release"
COMMANDS = ("validate", "rds_assurance", "rds_graph", "rds_jira", "rds_notion", "rds_ghread", "rds_testscan",
            "rds_change", "rds_audit", "rds_impact")


class SetupBundleTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.project = Path(self.folder.name) / "project"
        shutil.copytree(EXAMPLE, self.project)
        shutil.copytree(BUNDLE, self.project / "tools/rds")
        self.env = {key: value for key, value in os.environ.items() if key not in ("PYTHONPATH", "PYTHONHOME")}

    def tearDown(self):
        self.folder.cleanup()

    def run_tool(self, name, *args):
        return subprocess.run([sys.executable, str(self.project / "tools/rds" / (name + ".py")), *map(str, args)],
                              capture_output=True, text=True, cwd=self.project, env=self.env)

    def records(self):
        return ("--roles", self.project / "quality/roles.yml", "--project", self.project / "AGENTS.md")

    def test_every_command_in_the_bundle_starts(self):
        for name in COMMANDS:
            with self.subTest(name=name):
                result = self.run_tool(name, "-h")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("usage:", result.stdout)

    def test_graph_csv_and_impact_run_from_the_bundle(self):
        csv_path = self.project / "records.csv"
        result = self.run_tool("validate", "records", self.project / "quality", *self.records(), "--csv", csv_path)
        self.assertNotIn("Traceback", result.stderr)
        self.assertTrue(csv_path.read_text(encoding="utf-8").startswith("id,"))
        result = self.run_tool("rds_graph", "report", "--records", self.project / "quality", *self.records(), "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("SW-1", json.dumps(json.loads(result.stdout)))
        result = self.run_tool("rds_impact", "analyse", "--records-dir", self.project / "quality", *self.records(),
                               "--records", "SW-1", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["direct"][0]["id"], "SW-1")

    def test_presets_resolve_next_to_the_copied_scripts(self):
        code = ("import sys; sys.path.insert(0, 'tools/rds'); import rds_hosts; "
                "print(rds_hosts.PRESETS); m = rds_hosts.expand_mapping({'extend': 'design-control', "
                "'site': 'https://example.invalid', 'project': 'DC'}, 'jira'); print(m['preset'])")
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=self.project,
                                env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        presets, preset = result.stdout.split()
        self.assertEqual(Path(presets).resolve(), (self.project / "tools/rds/presets").resolve())
        self.assertEqual(preset, "design-control")

    def test_presets_never_fall_back_to_another_folder(self):
        shutil.rmtree(self.project / "tools/rds/presets")
        shutil.copytree(ROOT / "presets", self.project / "tools/presets")
        code = ("import sys; sys.path.insert(0, 'tools/rds'); import rds_hosts; print(rds_hosts.PRESETS); "
                "rds_hosts.expand_mapping({'extend': 'design-control', 'site': 'https://example.invalid', "
                "'project': 'DC'}, 'jira')")
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=self.project,
                                env=self.env)
        self.assertEqual(Path(result.stdout.split()[0]).resolve(), (self.project / "tools/rds/presets").resolve())
        self.assertIn("RDS702", result.stderr)

    def test_repository_tools_use_the_repository_presets(self):
        repository = Path(self.folder.name) / "repository"
        (repository / "tools/presets/jira").mkdir(parents=True)
        (repository / "skills/gates/setup/scripts").mkdir(parents=True)
        shutil.copytree(ROOT / "presets", repository / "presets")
        for name in ("rds_hosts.py", "rds_yaml.py"):
            shutil.copy(ROOT / "tools" / name, repository / "tools" / name)
        code = "import sys; sys.path.insert(0, 'tools'); import rds_hosts; print(rds_hosts.PRESETS)"
        result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=repository,
                                env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(Path(result.stdout.strip()).resolve(), (repository / "presets").resolve())


if __name__ == "__main__":
    unittest.main()
