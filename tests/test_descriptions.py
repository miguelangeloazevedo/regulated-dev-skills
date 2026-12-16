"""Model-invoked descriptions name the requests that should route to the skill.

Each case is a request phrasing that routed to no skill, or to a neighbour, before the description named it.

Run: python3 -m unittest discover -s tests
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def description(group, name):
    text = (ROOT / "skills" / group / name / "SKILL.md").read_text()
    return re.search(r'^description: "(.*)"$', text, re.M).group(1)


class TriggerPhrasing(unittest.TestCase):
    def test_traceability_covers_coverage_questions(self):
        d = description("regulated", "traceability")
        self.assertTrue(d.startswith("Use when"))
        self.assertIn("coverage", d)
        self.assertIn("no linked test", d)

    def test_configuration_management_covers_what_went_into_a_build(self):
        d = description("regulated", "configuration-management")
        self.assertTrue(d.startswith("Use when"))
        self.assertIn("what went into a build or release", d)

    def test_verify_names_integration_and_system_testing(self):
        d = description("regulated", "verify")
        self.assertTrue(d.startswith("Use when"))
        self.assertIn("software system testing", d)

    def test_neighbours_keep_their_own_triggers(self):
        self.assertNotIn("coverage", description("regulated", "verify"))
        self.assertNotIn("build", description("regulated", "traceability"))


if __name__ == "__main__":
    unittest.main()
