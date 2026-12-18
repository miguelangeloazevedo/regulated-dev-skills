"""Project blocks name the human-started commands from the skill catalogue."""
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class ProjectBlockMatchesTypedSkills(unittest.TestCase):
    def test_project_blocks_name_every_typed_skill(self):
        typed = {
            path.parent.name
            for path in (ROOT / "skills").glob("*/*/SKILL.md")
            if "  invocation: typed" in path.read_text(encoding="utf-8").split("---", 2)[1].splitlines()
        }
        self.assertEqual(len(typed), 9)
        blocks = [ROOT / "spec/project-block.md", *sorted((ROOT / "examples").glob("*/AGENTS.md"))]
        for path in blocks:
            with self.subTest(path=path.relative_to(ROOT)):
                text = path.read_text(encoding="utf-8")
                block = text.split("<!-- regulated-dev-skills:start -->", 1)[1].split("<!-- regulated-dev-skills:end -->", 1)[0]
                prose = re.search(r"^```yaml\n.*?^```\n(.*)", block, re.M | re.S)
                if prose is None:
                    self.fail("The block has no YAML fence")
                paragraph = next((p for p in prose[1].strip().split("\n\n")
                                  if p.startswith("Typed commands, started only by a person:")), "")
                self.assertEqual(set(re.findall(r"`/([a-z-]+)`", paragraph)), typed)
