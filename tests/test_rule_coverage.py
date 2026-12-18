"""Every validator rule code is shown failing at least once.

Each case copies the repository to a temporary directory, applies one targeted
mutation, runs the validator and asserts the specific code. A rule that has only
ever seen clean input has not been exercised.

Run: python3 -m unittest discover -s tests
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EX = "examples/infusion-rate-check"
MIN = "examples/minimal-release"
REC = EX + "/quality/records/"
MREC = MIN + "/quality/records/"
RISK = "skills/regulated/risk/SKILL.md"
APPROVE = "skills/gates/approve/SKILL.md"
STATUS_DOC = "docs/gates/status.md"
RISK_DOC = "docs/regulated/risk.md"
DOCS_ORDER = ["What it does", "When to reach for it", "Prerequisites", "Common questions", "It's working if", "Where it fits"]
EM_DASH = "\u2014"


def records_cmd(example, *extra):
    return ["python3", "tools/validate.py", "records", example + "/quality", "--roles", example + "/quality/roles.yml",
            "--project", example + "/AGENTS.md"] + list(extra)


REPO = ["python3", "tools/validate.py", "repo"]
RECORDS = records_cmd(EX)
MIN_RECORDS = records_cmd(MIN)
MIN_RELEASE = records_cmd(MIN, "--release", "--baseline", "7c2d1e0")
EX_RELEASE = records_cmd(EX, "--release")


def section(text, heading):
    m = re.search(r"^## %s\s*\n(.*?)(?=^## |\Z)" % re.escape(heading), text, re.M | re.S)
    return m


def replace_section(text, heading, new_body):
    m = section(text, heading)
    return text[:m.start(1)] + new_body + text[m.end(1):]


def first_in_section(text, heading, old, new):
    m = section(text, heading)
    body = m.group(1).replace(old, new, 1)
    return text[:m.start(1)] + body + text[m.end(1):]


def swap_headings(text, a, b):
    return text.replace("## " + a, "## @@TMP@@").replace("## " + b, "## " + a).replace("## @@TMP@@", "## " + b)


def free_form_to_questions(text):
    heads = re.findall(r"^## (.+?)\s*$", text, re.M)
    for h in heads:
        if h not in DOCS_ORDER:
            text = re.sub(r"^## %s\s*$" % re.escape(h), "## Common questions", text, flags=re.M)
    return text


def drop_leading_word(text):
    return re.sub(re.escape("measured, not remembered"), "", text, flags=re.I)


SOUP = """---
id: SOUP-1
type: soup
title: Date and time library
status: draft
authored_by: bob
as_of: 2026-10-19
---

## Item
A third-party date library, version 2.8.2, found in the lockfile.

## Requirements
Correct conversion of local schedule times; no network access.

## Anomaly list
Published by the supplier; not yet evaluated.
"""

# (name, path, mutation, command, code, must_fail)
CASES = [
    # ------------------------------------------------------------ repository
    ("schema out of date", "schemas/record.schema.json", lambda s: s + "\n", REPO, "RDS001", True),
    ("frontmatter that does not parse", RISK, lambda s: s.replace("metadata:\n", "metadata:\n\tbad: x\n", 1), REPO, "RDS101", True),
    ("name differs from the folder", RISK, lambda s: s.replace("name: risk\n", "name: risks\n", 1), REPO, "RDS102", True),
    ("metadata key missing", RISK, lambda s: s.replace("  reviewed_on: none\n", "", 1), REPO, "RDS103", True),
    ("group differs from the folder", RISK, lambda s: s.replace("  group: regulated\n", "  group: lifecycle\n", 1), REPO, "RDS104", True),
    ("unknown invocation", RISK, lambda s: s.replace("  invocation: model\n", "  invocation: auto\n", 1), REPO, "RDS105", True),
    ("model skill that disables model invocation", RISK, lambda s: s.replace("metadata:\n", "disable-model-invocation: true\nmetadata:\n", 1), REPO, "RDS106", True),
    ("empty description", RISK, lambda s: re.sub(r"^description: .*$", 'description: ""', s, count=1, flags=re.M), REPO, "RDS107", True),
    ("model description without a trigger", RISK, lambda s: s.replace('description: "Use when', 'description: "When', 1), REPO, "RDS108", True),
    ("typed description written as a trigger", APPROVE, lambda s: s.replace('description: "', 'description: "Use when ', 1), REPO, "RDS109", True),
    ("source listed twice", RISK, lambda s: re.sub(r'(  sources: \[)("[^"]+")', r"\1\2, \2", s, count=1), REPO, "RDS110", True),
    ("reviewed status with only model testing", RISK, lambda s: s.replace("  status: draft\n", "  status: reviewed\n", 1), REPO, "RDS111", True),
    ("as_of not a date", RISK, lambda s: re.sub(r"  as_of: \d{4}-\d{2}-\d{2}", "  as_of: October 2026", s, count=1), REPO, "RDS112", True),
    ("required skill section missing", RISK, lambda s: s.replace("## Done when\n", "## Finished when\n", 1), REPO, "RDS113", True),
    ("process step without a completion criterion", RISK, lambda s: first_in_section(s, "Process", "*Done when:*", "Then:"), REPO, "RDS114", True),
    ("unknown role", RISK, lambda s: re.sub(r'^  role: ".*"$', '  role: "sometimes"', s, count=1, flags=re.M), REPO, "RDS116", True),
    ("neighbour that does not exist", RISK, lambda s: re.sub(r"^  neighbours: \[.*\]$", "  neighbours: [no-such-skill]", s, count=1, flags=re.M), REPO, "RDS117", True),
    ("leading word too short", RISK, lambda s: re.sub(r'^  leading_word: ".*"$', '  leading_word: "x"', s, count=1, flags=re.M), REPO, "RDS118", True),
    ("neighbour not named in See also", RISK, lambda s: re.sub(r"^  neighbours: \[.*\]$", "  neighbours: [status]", s, count=1, flags=re.M), REPO, "RDS119", True),
    ("plugin manifest is not JSON", ".claude-plugin/plugin.json", lambda s: s + "{", REPO, "RDS120", True),
    ("anti-patterns without a table", RISK, lambda s: replace_section(s, "Anti-patterns and their tells", "None recorded.\n\n"), REPO, "RDS122", True),
    ("refusal without an alternative", RISK, lambda s: first_in_section(s, "Refuses", " *Instead:* ", " "), REPO, "RDS123", True),
    ("README does not link a docs page", "README.md", lambda s: s.replace("docs/regulated/risk.md", "docs/regulated/risk-page.md"), REPO, "RDS130", True),
    ("README count marker is wrong", "README.md", lambda s: re.sub(r"\*\*\d+\*\*<!--count:skills-->", "**99**<!--count:skills-->", s, count=1), REPO, "RDS131", True),
    ("em dash in a document", "spec/README.md", lambda s: s + "\nA note " + EM_DASH + " with a dash.\n", REPO, "RDS140", True),
    ("broken relative link", "spec/README.md", lambda s: s + "\n[gone](no-such-file.md)\n", REPO, "RDS141", True),
    ("FLOWS.md edited by hand", "FLOWS.md", lambda s: s + "\nA hand edit.\n", REPO, "RDS150", True),
    ("H1 on a docs page", STATUS_DOC, lambda s: "# Status\n\n" + s, REPO, "RDS161", True),
    ("docs page section missing", STATUS_DOC, lambda s: s.replace("## It's working if", "## Signs it works", 1), REPO, "RDS162", True),
    ("docs page sections out of order", STATUS_DOC, lambda s: swap_headings(s, "What it does", "Where it fits"), REPO, "RDS163", True),
    ("docs page without a free-form section", STATUS_DOC, free_form_to_questions, REPO, "RDS164", True),
    ("leading word absent from the docs page", STATUS_DOC, drop_leading_word, REPO, "RDS165", True),
    ("docs page does not link FLOWS.md", STATUS_DOC, lambda s: s.replace("FLOWS.md", "FLOW-MAP.md"), REPO, "RDS166", True),
    ("install command on a docs page", STATUS_DOC, lambda s: s + "\nnpx skills add example\n", REPO, "RDS167", True),
    # --------------------------------------------------------------- records
    ("record frontmatter that does not parse", REC + "tc/TC-1.md", lambda s: s.replace("id: TC-1\n", "id: TC-1\n\tbad: x\n", 1), RECORDS, "RDS201", True),
    ("unknown record type", REC + "tc/TC-1.md", lambda s: s.replace("type: tc\n", "type: testcase\n", 1), RECORDS, "RDS202", True),
    ("id that does not match the file name", REC + "tc/TC-1.md", lambda s: s.replace("id: TC-1\n", "id: TC-01\n", 1), RECORDS, "RDS203", True),
    ("record without a title", REC + "tc/TC-1.md", lambda s: re.sub(r"^title: .*\n", "", s, count=1, flags=re.M), RECORDS, "RDS204", True),
    ("link field not valid for the type", REC + "tc/TC-1.md", lambda s: s.replace("verifies: [SW-1]\n", "verifies: [SW-1]\nspecifies: [SW-1]\n", 1), RECORDS, "RDS205", True),
    ("link to the wrong record type", REC + "tc/TC-1.md", lambda s: s.replace("verifies: [SW-1]", "verifies: [HAZ-1]", 1), RECORDS, "RDS207", True),
    ("claim with an unknown basis", REC + "tc/TC-1.md", lambda s: s.replace("as_of: 2026-10-19\n", "claims:\n  boundary: guessed\nas_of: 2026-10-19\n", 1), RECORDS, "RDS209", True),
    ("BLOCKED without a kind", REC + "tc/TC-1.md", lambda s: s + "\nBLOCKED waiting for hardware.\n", RECORDS, "RDS211", True),
    ("extracted record without its anchor", REC + "tc/TC-1.md", lambda s: s.replace("as_of: 2026-10-19\n", "origin: extraction\nas_of: 2026-10-19\n", 1), RECORDS, "RDS212", True),
    ("test result without a verifier", REC + "tr/TR-1.md", lambda s: s.replace("verifier: other_family\n", "", 1), RECORDS, "RDS213", True),
    ("approval without a host reference at level 1", MREC + "sw/SW-1.md", lambda s: s.replace("  ref: example\n", "", 1), MIN_RECORDS, "RDS215", True),
    ("approver acting outside their role", MREC + "sw/SW-1.md", lambda s: s.replace("  role: engineering\n", "  role: qa_ra\n", 1), MIN_RECORDS, "RDS217", True),
    ("count marker in a record is wrong", REC + "tc/TC-1.md", lambda s: s + "\nThere are **9**<!--count:records-tc--> test cases.\n", RECORDS, "RDS219", True),
    ("unknown count key in a record", REC + "tc/TC-1.md", lambda s: s + "\nThere are **1**<!--count:widgets--> widgets.\n", RECORDS, "RDS219", True),
    # ---------------------------------------------------------- project block
    ("no project block", EX + "/AGENTS.md", lambda s: s.replace("<!-- regulated-dev-skills:start -->", "", 1), RECORDS, "RDS301", True),
    ("project block key missing", EX + "/AGENTS.md", lambda s: s.replace("roles_file: quality/roles.yml\n", "", 1), RECORDS, "RDS302", True),
    ("unknown block version", EX + "/AGENTS.md", lambda s: s.replace("rds_version: 1\n", "rds_version: 2\n", 1), RECORDS, "RDS303", True),
    ("unknown backend", EX + "/AGENTS.md", lambda s: s.replace("backend: standalone\n", "backend: sharepoint\n", 1), RECORDS, "RDS305", True),
    ("evidence level out of range", EX + "/AGENTS.md", lambda s: s.replace("evidence_level: 0\n", "evidence_level: 7\n", 1), RECORDS, "RDS306", True),
    ("unknown jurisdiction", EX + "/AGENTS.md", lambda s: s.replace("jurisdictions: [eu, us]", "jurisdictions: [eu, xx]", 1), RECORDS, "RDS308", True),
    ("standard without an edition year", EX + "/AGENTS.md", lambda s: re.sub(r"standards: \[.*\]", 'standards: ["ISO risk management"]', s, count=1), RECORDS, "RDS309", True),
    ("standard number without an edition", EX + "/AGENTS.md", lambda s: re.sub(r"standards: \[.*\]", 'standards: ["ISO 14971", "IEC 62304"]', s, count=1), RECORDS, "RDS309", True),
    ("four-digit standard number without an edition", EX + "/AGENTS.md", lambda s: re.sub(r"standards: \[.*\]", 'standards: ["ISO 2000"]', s, count=1), RECORDS, "RDS309", True),
    ("standard that is a bare year", EX + "/AGENTS.md", lambda s: re.sub(r"standards: \[.*\]", 'standards: ["2019"]', s, count=1), RECORDS, "RDS309", True),
    ("standard that is a number", EX + "/AGENTS.md", lambda s: re.sub(r"standards: \[.*\]", 'standards: [2019]', s, count=1), RECORDS, "RDS309", True),
    ("standard with the year before the designation", EX + "/AGENTS.md", lambda s: re.sub(r"standards: \[.*\]", 'standards: ["2019 ISO 14971"]', s, count=1), RECORDS, "RDS309", True),
    ("standard with text after the year", EX + "/AGENTS.md", lambda s: re.sub(r"standards: \[.*\]", 'standards: ["ISO 14971:2019junk"]', s, count=1), RECORDS, "RDS309", True),
    ("standard with an amendment that has no year", EX + "/AGENTS.md", lambda s: re.sub(r"standards: \[.*\]", 'standards: ["ISO 14971:2019+AMD1:garbage"]', s, count=1), RECORDS, "RDS309", True),
    ("standard with the year in brackets", EX + "/AGENTS.md", lambda s: re.sub(r"standards: \[.*\]", 'standards: ["NIST SP 800-30 Rev. 1 (2012)"]', s, count=1), RECORDS, "RDS309", True),
    ("standard with an unknown mark after the year", EX + "/AGENTS.md", lambda s: re.sub(r"standards: \[.*\]", 'standards: ["IEC 60601-1:2005 CSVX"]', s, count=1), RECORDS, "RDS309", True),
    ("backend without an adapter (a warning)", EX + "/AGENTS.md", lambda s: s.replace("backend: standalone\n", "backend: jira\n", 1), RECORDS, "RDS312", False),
    # ------------------------------------------------------------ roles file
    ("roles file that does not parse", EX + "/quality/roles.yml", lambda s: "\tbad: x\n" + s, RECORDS, "RDS401", True),
    ("roles file that is not a map", EX + "/quality/roles.yml", lambda s: "- engineering\n- qa_ra\n", RECORDS, "RDS402", True),
    ("approvers name an unknown record type", EX + "/quality/roles.yml", lambda s: s.replace("approvers:\n", "approvers:\n  widget: [qa_ra]\n", 1), RECORDS, "RDS403", True),
    ("approvers name an unknown role", EX + "/quality/roles.yml", lambda s: s.replace("  cls: [qa_ra]\n", "  cls: [qa_ra, auditor]\n", 1), RECORDS, "RDS404", True),
    # --------------------------------------------------------------- release
    ("device release without a risk management report", MREC + "rmr/RMR-1.md", None, MIN_RELEASE, "RDS405", True),
    ("fictional baseline outside git is reported unchecked (a warning)", MREC + "sw/SW-1.md", lambda s: s, MIN_RELEASE, "RDS411", True),
]


class RuleCoverage(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.r = os.path.join(self.d, "r")
        shutil.copytree(ROOT, self.r, ignore=shutil.ignore_patterns(".git", "__pycache__"))

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def run_cmd(self, cmd, cwd=None):
        # A user's global git configuration (for example a file-system monitor) must not leak into fixtures.
        env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
        return subprocess.run(cmd, cwd=cwd or self.r, capture_output=True, text=True, env=env)

    def path(self, rel):
        return os.path.join(self.r, rel)

    def read(self, rel):
        with open(self.path(rel), encoding="utf-8") as f:
            return f.read()

    def write(self, rel, text):
        with open(self.path(rel), "w", encoding="utf-8") as f:
            f.write(text)

    # Cases that need more than one file or a git repository.
    def test_no_skills_found(self):
        empty = os.path.join(self.d, "empty")
        os.makedirs(empty)
        r = self.run_cmd(REPO + ["--root", empty])
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("RDS100", r.stdout)

    def test_duplicate_skill_name(self):
        shutil.copytree(self.path("skills/regulated/risk"), self.path("skills/lifecycle/risk"))
        r = self.run_cmd(REPO)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("RDS115", r.stdout)

    def test_manifest_lists_a_missing_skill_and_misses_one(self):
        manifest = json.loads(self.read(".claude-plugin/plugin.json"))
        manifest["skills"] = [s for s in manifest["skills"] if not s.endswith("/risk")] + ["./skills/regulated/no-such-skill"]
        self.write(".claude-plugin/plugin.json", json.dumps(manifest, indent=2) + "\n")
        r = self.run_cmd(REPO)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("skill not listed: ./skills/regulated/risk", r.stdout)
        self.assertIn("lists a skill that does not exist", r.stdout)
        self.assertIn("RDS121", r.stdout)

    def test_missing_manifest_is_a_warning(self):
        os.remove(self.path(".claude-plugin/plugin.json"))
        r = self.run_cmd(REPO)
        self.assertIn("warning RDS120", r.stdout)

    def test_missing_changelog(self):
        os.remove(self.path("CHANGELOG.md"))
        r = self.run_cmd(REPO)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("RDS151", r.stdout)

    def test_missing_docs_page(self):
        os.remove(self.path(RISK_DOC))
        r = self.run_cmd(REPO)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("RDS160", r.stdout)

    def test_soup_without_anomaly_evaluation(self):
        os.makedirs(self.path(REC + "soup"))
        self.write(REC + "soup/SOUP-1.md", SOUP)
        r = self.run_cmd(RECORDS)
        self.assertIn("warning RDS414", r.stdout)
        self.assertNotIn("error   RDS403", r.stdout)
        r = self.run_cmd(EX_RELEASE)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("RDS403", r.stdout)
        evaluated = SOUP.replace("as_of: 2026-10-19\n", "as_of: 2026-10-19\nanomalies_evaluated: 2026-10-19\n")
        self.write(REC + "soup/SOUP-1.md", evaluated)
        r = self.run_cmd(EX_RELEASE)
        self.assertNotIn("RDS403", r.stdout)
        self.assertNotIn("RDS414", r.stdout)

    def _git_copy(self):
        env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
        for cmd in (["git", "init", "-q"], ["git", "add", "-A"],
                    ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "fixture"]):
            subprocess.run(cmd, cwd=self.r, check=True, capture_output=True, env=env)
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=self.r, capture_output=True, text=True, check=True).stdout.strip()

    def test_baseline_that_is_not_a_commit(self):
        self._git_copy()
        r = self.run_cmd(records_cmd(MIN, "--release", "--baseline", "0123456789abcdef"))
        self.assertIn("RDS407", r.stdout)
        self.assertNotIn("RDS411", r.stdout)

    def test_release_from_a_dirty_tree(self):
        head = self._git_copy()
        self.write("README.md", self.read("README.md") + "\nuncommitted\n")
        r = self.run_cmd(records_cmd(MIN, "--release", "--baseline", head))
        self.assertIn("RDS410", r.stdout)
        self.assertIn("uncommitted changes", r.stdout)

    def test_pinned_editions_are_accepted(self):
        pinned = '["IEC 62304:2006+A1:2015", "EN ISO 14971:2019+A11:2021", "IEC 62366-1:2015+A1:2020", "ISO 13485:2016", "IEC 81001-5-1:2021", "ISO/TR 24971:2020", "IEC 60601-1:2005+AMD1:2012+AMD2:2020", "ISO 2000:2019", "ISO 14971:2019/Amd 1:2023", "NIST SP 800-30 Rev. 1:2012", "ISO/IEC 27001:2022", "IEC 60601-1:2005+AMD1:2012+AMD2:2020 CSV", "IEC 60601-1:2005+AMD1:2012 CSV/COR1:2012", "AAMI TIR57:2016/(R)2023", "ISO/IEC/IEEE 12207:2017"]'
        self.write(EX + "/AGENTS.md", re.sub(r"standards: \[.*\]", "standards: " + pinned, self.read(EX + "/AGENTS.md"), count=1))
        r = self.run_cmd(RECORDS)
        self.assertNotIn("RDS309", r.stdout)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_every_rule_code_is_exercised(self):
        """A new rule code needs a test that makes it fire."""
        codes = set()
        for tool in ("validate.py",
                     "rds_graph.py",
                     "rds_hosts.py",
                     "rds_jira.py",
                     "rds_xray.py",
                     "rds_notion.py",
                     "rds_change.py",
                     "rds_impact.py",
                     "rds_notes.py",
                     "rds_testscan.py",
                     "rds_audit.py",
                     "rds_drafts.py",
                     "rds_register.py",
                     "rds_ghread.py",
                     "../mcp-server/server.py"):
            with open(os.path.join(ROOT, "tools", tool), encoding="utf-8") as source:
                codes.update(re.findall(r"RDS\d{3}", source.read()))
        tests_dir = os.path.join(ROOT, "tests")
        tested = set()
        for fn in os.listdir(tests_dir):
            if fn.endswith(".py"):
                with open(os.path.join(tests_dir, fn), encoding="utf-8") as f:
                    tested |= set(re.findall(r"RDS\d{3}", f.read()))
        self.assertEqual(sorted(codes - tested), [], "rule codes no test makes fire")


def make(name, path, fn, cmd, code, must_fail):
    def t(self):
        if fn is None:
            os.remove(self.path(path))
        else:
            before = self.read(path)
            after = fn(before)
            if code != "RDS411":
                self.assertNotEqual(before, after, "mutation did not apply: " + name)
            self.write(path, after)
        r = self.run_cmd(cmd)
        if must_fail:
            self.assertNotEqual(r.returncode, 0, name + "\n" + r.stdout)
        self.assertIn(code, r.stdout, name + "\n" + r.stdout)
    return t


for _i, (_name, _path, _fn, _cmd, _code, _fail) in enumerate(CASES):
    setattr(RuleCoverage, "test_%02d_%s" % (_i, re.sub(r"\W+", "_", _name).strip("_")), make(_name, _path, _fn, _cmd, _code, _fail))


if __name__ == "__main__":
    unittest.main()
