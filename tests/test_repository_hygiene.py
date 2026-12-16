"""Only source belongs in the repository: no bytecode or caches, and no dot paths beyond the required ones.

Run: python3 -m unittest discover -s tests
"""
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# The plugin manifests and the CI workflow are the only dot paths the repository needs.
REQUIRED_DOT_PATHS = {".claude-plugin/marketplace.json", ".claude-plugin/plugin.json", ".github/workflows/ci.yml"}


def tracked():
    r = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], capture_output=True, text=True)
    if r.returncode != 0:
        raise unittest.SkipTest("not a git work tree")
    return [p for p in r.stdout.split("\0") if p]


class RepositoryHygiene(unittest.TestCase):
    def test_no_bytecode_or_caches_are_tracked(self):
        junk = [p for p in tracked() if "__pycache__/" in p or p.endswith((".pyc", ".pyo", ".DS_Store"))]
        self.assertEqual(junk, [])

    def test_only_required_dot_paths_are_tracked(self):
        dots = {p for p in tracked() if any(part.startswith(".") for part in p.split("/"))}
        self.assertEqual(dots, REQUIRED_DOT_PATHS)


if __name__ == "__main__":
    unittest.main()
