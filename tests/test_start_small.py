"""Preserve the decisions and operational details of the original steps."""

import json
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
# Literal inventory from the original rendered steps, not derived from the new text.
CASES = (
    ("gates/setup", 5, "agent-use-approval.md", (
        "Confirm the use of an AI agent on this product is approved under your QMS: the tool, the model and its version, where code and records are processed, and how agent output is reviewed.",
        "Ask the QA/RA owner whether the agent counts as software used in the QMS that must be validated for its intended use (ISO 13485 4.1.6) or as a development tool controlled another way; the agent never makes that decision.",
        "FDA's Computer Software Assurance guidance (final, 3 February 2026, aligned with the QMSR)",
        "establish the intended use (direct use in the QMS, such as maintaining a quality record, or use that supports it), identify the reasonably foreseeable failures, decide whether a failure is high process risk, and scale the assurance activities and objective evidence to that risk.",
        "The guidance is nonbinding.",
        "Its process-risk analysis is separate from the device risk analysis under ISO 14971, and it does not cover verification or validation of device software functions, which stay with design controls.",
        "Record the answer, who gave it, and the validation reference: intended use, pinned tool and model versions, how output is reviewed, what triggers revalidation.",
        "A validation still in progress is recorded as open; work may start, and `release` stops until it is complete.",
        "Record the approval reference for agent use, or stop.",
        "AGENT-VALIDATION-TEMPLATE.md",
        "or point to your own equivalent.",
        "An approval reference for agent use and the QA/RA owner's answer are recorded, or setup stops.",
    )),
    ("gates/setup", 9, "tool-bundle.md", (
        "`scripts/validate.py` and `scripts/rds_yaml.py` and `scripts/RECORDS.md`",
        "from the `scripts/` folder next to this `SKILL.md`) into the project at `tools/rds/`",
        "It needs only Python 3.9 or later.",
        "Also copy scripts/rds_assurance.py, scripts/rds_github.py and scripts/ASSURANCE.md into tools/rds/.",
        "Copy the other `scripts/rds_*.py` tools and the `scripts/presets/` folder into tools/rds/ as well: graph reports and CSV, read-only Jira (including Design Control for Jira) and Notion snapshots, the test-code scan (run only when a person asks for it), the change request check, audit-trail checks and impact analysis.",
        "The Jira and Notion tools take credentials from environment variables only and read, except an impact note or draft field a person asks for, written with the fingerprint the preview printed; in this version those hosts are sources for snapshots, not a record backend.",
        "The assurance scripts use Python 3.9+; live GitHub preflight additionally requires gh and an isolated trusted job with adequate read permissions.",
        "For declaration checks pass --root explicitly; copied scripts do not contain private research services or authentication.",
        "`python3 tools/rds/validate.py project AGENTS.md` and `python3 tools/rds/rds_impact.py -h` run in the project.",
        "The assurance modules and guide are present and independently executable.",
    )),
    ("regulated/traceability", 4, "coverage-report.md", (
        "`python3 tools/rds/validate.py records <artefacts_dir> --roles <roles_file> --project <block file> --report`",
        "using the paths in the project block (`artefacts_dir`, `roles_file`, and the file that holds the block)",
        "`verified`, `linked_but_unverified`, `without_verification`, `software_requirements_with_several_parents`, `stale_approvals` and `suspect_approvals`",
        "Never compute coverage by hand.",
        "During development `verified` means a passing result exists on some revision; only `--release --baseline` ties results to the baseline.",
        "Say which one a report is.",
        "Paste the validator's output unedited into the report, above any summary, so a reader can check the summary against it.",
        "Add `--csv <file>` and `--csv-links <file>` for a spreadsheet of records and links.",
        "check the mapping against the site with `python3 tools/rds/rds_jira.py check-mapping <mapping file>` (or `rds_notion.py`)",
        "export with `snapshot <mapping file> --out <folder>`",
        "`python3 tools/rds/rds_graph.py report --snapshot <folder>/snapshot.json` (add `--profile design-control` for Design Control for Jira)",
        "say the figures are structural and read from the host when the snapshot was taken.",
        "Only when the user asks, add `--scan-tests <code dir>` to list which test code names which requirement; that is review input and never counts as verification.",
        "Coverage numbers in the output come from the report.",
    )),
)

# These instructions must be visible without opening a reference.
STEP_OBLIGATIONS = {
    ("gates/setup", 5): (
        "model and its version",
        "where code and records are processed",
        "how agent output is reviewed",
        "intended use",
        "pinned tool and model versions",
        "what triggers revalidation",
        "ISO 13485 4.1.6",
        "never decides",
        "Record the approval reference or stop",
        "`release` stops until validation is complete",
    ),
    ("gates/setup", 9): (
        "read-only", "environment variables", "fingerprint", "only when a person asks",
        "so every other skill can run the validator",
    ),
    ("regulated/traceability", 4): (
        "`verified`", "`linked_but_unverified`", "`without_verification`",
        "`software_requirements_with_several_parents`", "`stale_approvals`", "`suspect_approvals`",
        "During development `verified` means a passing result exists on some revision; "
        "only `--release --baseline` ties results to the baseline. Say which one a report is.",
        "--scan-tests", "never counts as verification", "user",
    ),
}


def step_text(skill, number):
    text = (ROOT / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
    process = text.split("\n## Process\n", 1)[1].split("\n## ", 1)[0]
    match = re.search(rf"^{number}\. (.*?)(?=\n\d+\. |\Z)", process, re.M | re.S)
    if match is None:
        raise AssertionError(f"Missing step {number} in {skill}")
    return match[1].strip()


class StartSmallTests(unittest.TestCase):
    def test_obligations_are_in_the_steps(self):
        for (skill, number), inventory in STEP_OBLIGATIONS.items():
            step = " ".join(step_text(skill, number).split())
            for item in inventory:
                with self.subTest(skill=skill, step=number, item=item):
                    self.assertIn(item, step)

    def test_readme_start_small_names_the_release_hold(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        section = readme.split("\n### Start small\n", 1)[1].split("\n### ", 1)[0]
        with self.subTest(check="names the hold"):
            self.assertIn("`RDS425`", section)
        with self.subTest(check="does not imply release follows verification"):
            self.assertNotIn("until intake and verification are done", section)

    def test_steps_fit_and_link_to_their_references(self):
        for skill, number, name, _ in CASES:
            with self.subTest(skill=skill, step=number):
                step = step_text(skill, number)
                self.assertLessEqual(len(step.split()), 150)
                self.assertIn(f"](references/{name})", step)
                group, slug = skill.split("/")
                docs = (ROOT / "docs" / group / f"{slug}.md").read_text(encoding="utf-8")
                self.assertIn(f"](../../skills/{skill}/references/{name})", docs)

    def test_original_inventory_is_preserved(self):
        for skill, number, name, inventory in CASES:
            step = step_text(skill, number)
            link = f"references/{name}"
            # Before the change the inventory is present in the step itself.
            reference = (ROOT / "skills" / skill / link).read_text(encoding="utf-8") if f"]({link})" in step else ""
            combined = " ".join(f"{step}\n{reference}".split())
            for item in inventory:
                with self.subTest(skill=skill, step=number, item=item):
                    self.assertIn(item, combined)

    def test_register_binds_the_moved_guidance_text(self):
        # The FDA Computer Software Assurance text moved from setup step 5 into its reference.
        register = json.loads((ROOT / "assurance" / "regulatory-review.json").read_text(encoding="utf-8"))
        entry = next(item for item in register["items"] if item["id"] == "qms-tool-validation")
        bound = " ".join((ROOT / binding["path"]).read_text(encoding="utf-8") for binding in entry["bindings"])
        for phrase in ("Computer Software Assurance", "3 February 2026", "ISO 13485 4.1.6"):
            with self.subTest(phrase=phrase):
                self.assertTrue(phrase in " ".join(bound.split()), f"{phrase!r} is not in a bound file")
