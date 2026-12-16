"""README statements that are derived from the repository stay in step with it.

Run: python3 -m unittest discover -s tests
"""
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NUMBERS = {2: "both", 3: "three", 4: "four", 5: "five"}


def readme(text=None):
    return text if text is not None else (ROOT / "README.md").read_text(encoding="utf-8")


def typed_skills():
    out = []
    for path in sorted((ROOT / "skills").glob("*/*/SKILL.md")):
        if re.search(r"^  invocation: typed$", path.read_text(encoding="utf-8"), re.M):
            out.append(path.parent.name)
    return out


def example_record_sets():
    return sorted(p.parent.name for p in (ROOT / "examples").glob("*/quality/roles.yml"))


def check_typed_sentence(test, text):
    line = next(l for l in text.splitlines() if "**Typed** skills are the ones only a person starts" in l)
    named = set(re.findall(r"`/([a-z-]+)`", line))
    test.assertEqual(named, set(typed_skills()))


def check_example_count(test, text):
    word = NUMBERS[len(example_record_sets())]
    test.assertIn("runs in CI with %s examples" % (word if word == "both" else "the " + word), text)


class ReadmeMatchesRepository(unittest.TestCase):
    def test_typed_sentence_names_every_typed_skill(self):
        self.assertEqual(len(typed_skills()), 9)
        check_typed_sentence(self, readme())

    def test_status_counts_the_example_record_sets(self):
        check_example_count(self, readme())

    def test_report_output_is_described_as_it_is(self):
        # stdout is one JSON object, then the diagnostics and the summary lines.
        ex = ROOT / "examples" / "desk-break-reminder"
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "validate.py"), "records", str(ex / "quality"),
                            "--roles", str(ex / "quality" / "roles.yml"), "--project", str(ex / "AGENTS.md"), "--report"],
                           capture_output=True, text=True)
        obj, end = json.JSONDecoder().raw_decode(r.stdout)
        self.assertEqual(obj["coverage_scope"], "structural_only")
        self.assertIn("0 error(s), 0 warning(s)", r.stdout[end:])
        self.assertIn("as a JSON object, followed by the diagnostics and the summary lines", readme())

    def test_typed_commands_are_not_said_to_be_unfireable(self):
        self.assertNotIn("the agent never fires", readme())


if __name__ == "__main__":
    unittest.main()
