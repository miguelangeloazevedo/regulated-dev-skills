"""A link written as a single value means one link, everywhere the validator reads it.

`verifies: SW-1` and `verifies: [SW-1]` are the same link. A single value must never be
read as a string of characters or matched as a substring of another id.

Run: python3 -m unittest discover -s tests
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import validate as V  # noqa: E402

MIN = "examples/minimal-release"
MREC = MIN + "/quality/records/"
EX = "examples/infusion-rate-check"
REC = EX + "/quality/records/"


def cmd(example, *extra):
    return ["python3", "tools/validate.py", "records", example + "/quality", "--roles", example + "/quality/roles.yml",
            "--project", example + "/AGENTS.md"] + list(extra)


def resign(text):
    """Re-bind a fictional signature declaration to the edited result, as the fixture's signer would."""
    return re.sub(r"(signed_by:\n(?:  .*\n)*?  revision: )[0-9a-f]{64}", lambda m: m.group(1) + V.revision_hash(text), text, count=1)


class ScalarLinks(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.r = os.path.join(self.d, "r")
        shutil.copytree(ROOT, self.r, ignore=shutil.ignore_patterns(".git", "__pycache__"))

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def run_cmd(self, c):
        return subprocess.run(c, cwd=self.r, capture_output=True, text=True)

    def read(self, rel):
        with open(os.path.join(self.r, rel), encoding="utf-8") as f:
            return f.read()

    def write(self, rel, text):
        with open(os.path.join(self.r, rel), "w", encoding="utf-8") as f:
            f.write(text)

    def report(self, c):
        r = self.run_cmd(c + ["--report"])
        return json.loads(r.stdout[:r.stdout.rindex("}") + 1]), r

    def test_single_value_links_report_like_lists(self):
        listed, _ = self.report(cmd(EX))
        self.write(REC + "sw/SW-1.md", self.read(REC + "sw/SW-1.md").replace("derives_from: [SYS-1]", "derives_from: SYS-1", 1))
        self.write(REC + "tr/TR-2.md", resign(self.read(REC + "tr/TR-2.md").replace("result_of: [TC-2]", "result_of: TC-2", 1)))
        single, _ = self.report(cmd(EX))
        for key in ("software_requirements_with_several_parents", "software_requirements_without_parent",
                    "test_cases_without_result", "verified", "linked_but_unverified"):
            self.assertEqual(listed[key], single[key], key)

    def test_single_value_result_is_not_matched_as_a_substring(self):
        # TR-2 claims a result of TC-20, a test case that does not validate UN-1. TC-2 is a prefix of TC-20;
        # the user need must still have no passing validation result.
        tc20 = self.read(MREC + "tc/TC-2.md").replace("id: TC-2\n", "id: TC-20\n", 1).replace("validates: [UN-1]\n", "verifies: [SW-1]\n", 1)
        self.write(MREC + "tc/TC-20.md", tc20)
        tr2 = self.read(MREC + "tr/TR-2.md").replace("result_of: [TC-2]", "result_of: TC-20", 1)
        self.write(MREC + "tr/TR-2.md", resign(tr2))
        r = self.run_cmd(cmd(MIN, "--release", "--baseline", "7c2d1e0"))
        self.assertNotIn("RDS220", r.stdout)
        self.assertIn("UN-1: release blocker: user need has no passing validation result", r.stdout)

    def test_single_value_result_still_counts_for_its_own_test_case(self):
        tr2 = self.read(MREC + "tr/TR-2.md").replace("result_of: [TC-2]", "result_of: TC-2", 1)
        self.write(MREC + "tr/TR-2.md", resign(tr2))
        r = self.run_cmd(cmd(MIN, "--release", "--baseline", "7c2d1e0"))
        self.assertNotIn("RDS220", r.stdout)
        self.assertNotIn("user need has no passing validation result", r.stdout)
        self.assertNotIn("test case has no result", r.stdout)


if __name__ == "__main__":
    unittest.main()
