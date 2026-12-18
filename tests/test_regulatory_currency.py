"""Regulatory content that changed after the skills were first written is current and dated.

These are content assertions: each names the source and date the text must carry, so an
edit that drops or misdates it fails here.

Run: python3 -m unittest discover -s tests
"""
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def frontmatter(rel):
    return read(rel).split("---", 2)[1]


def review_item(item_id):
    items = json.loads(read("assurance/regulatory-review.json"))["items"]
    return next(i for i in items if i["id"] == item_id)


class ComputerSoftwareAssurance(unittest.TestCase):
    """FDA CSA guidance (final, 3 February 2026) for validating the agent as QMS software."""

    TITLE = "Computer Software Assurance for Production and Quality Management System Software"

    def test_setup_offers_csa_as_a_us_method_not_a_requirement(self):
        setup = "skills/gates/setup/SKILL.md"
        reference = "references/agent-use-approval.md"
        self.assertIn(f"]({reference})", read(setup))
        s = read(f"skills/gates/setup/{reference}")
        self.assertIn("Computer Software Assurance", s)
        self.assertIn("3 February 2026", s)
        self.assertIn("high process risk", s)
        self.assertIn("ISO 14971", s, "process risk must be kept apart from the device risk analysis")
        self.assertIn("device software functions", s, "CSA scope excludes device software V&V")
        self.assertIn("FDA CSA guidance (2026-02-03)", frontmatter("skills/gates/setup/SKILL.md"))
        self.assertRegex(frontmatter("skills/gates/setup/SKILL.md"), r"as_of: 2026-12-\d\d")

    def test_development_plan_points_to_it(self):
        s = read("skills/lifecycle/development-plan/SKILL.md")
        self.assertIn("Computer Software Assurance", s)
        self.assertRegex(frontmatter("skills/lifecycle/development-plan/SKILL.md"), r"as_of: 2026-12-\d\d")

    def test_template_scales_assurance_to_process_risk(self):
        t = read("skills/gates/setup/AGENT-VALIDATION-TEMPLATE.md")
        self.assertIn(self.TITLE, t)
        self.assertIn("3 February 2026", t)
        self.assertIn("unscripted testing", t)
        self.assertIn("ISO 14971", t)

    def test_superseded_title_is_not_cited(self):
        old = "Production and Quality System Software"
        for dp, _dirs, files in os.walk(os.path.join(ROOT, "skills")):
            for f in files:
                if f.endswith(".md"):
                    with open(os.path.join(dp, f), encoding="utf-8") as fh:
                        self.assertNotIn(old, fh.read(), os.path.join(dp, f))

    def test_review_register_cites_the_current_guidance(self):
        item = review_item("qms-tool-validation")
        fda = [s for s in item["sources"] if s["title"] == self.TITLE]
        self.assertEqual(len(fda), 1)
        self.assertIn("2026", fda[0]["edition"])
        self.assertEqual(fda[0]["authority"], "guidance")
        self.assertIn("US", item.get("jurisdictions", []))
        self.assertIn("skills/gates/setup/SKILL.md", [b["path"] for b in item["bindings"]])


class AIEnabledSoftware(unittest.TestCase):
    """EN 18286 OJ citation, PCCP scope by jurisdiction, GMLP status."""

    def test_intake_dates_the_first_ai_act_harmonised_standard(self):
        s = read("skills/gates/intake/SKILL.md")
        self.assertIn("EN 18286:2026", s)
        self.assertIn("(EU) 2026/2274", s)
        self.assertIn("14 October 2026", s)
        self.assertIn("Art 17(3)", s)
        self.assertIn("Art 43(4)", s)
        self.assertRegex(frontmatter("skills/gates/intake/SKILL.md"), r"as_of: 2026-12-\d\d")

    def test_en_18286_presumption_names_both_mapped_requirements(self):
        # Annex ZA maps Art 17(1), (a) to (m), and the first sentence of Art 11(1); nothing else.
        s = read("skills/gates/intake/SKILL.md")
        self.assertIn("Art 17(1), including points (a) to (m), and the first sentence of Art 11(1)", s)
        self.assertNotIn("the Art 17 quality management requirements its Annex ZA maps", s)

    def test_intake_keeps_pccp_a_us_authorisation_and_gmlp_good_practice(self):
        s = read("skills/gates/intake/SKILL.md")
        self.assertIn("18 August 2025", s)
        self.assertIn("US authorisation", s)
        self.assertIn("IMDRF N88", s)
        self.assertIn("not requirements", s)

    def test_impact_asks_the_pccp_question_per_route(self):
        s = read("skills/gates/impact/SKILL.md")
        self.assertNotIn("For any route, is the change inside an authorised predetermined change control plan?", s)
        self.assertIn("515C", s)
        self.assertIn("Art 43(4)", s)
        self.assertIn("does not cover the same change in the EU", s)

    def test_development_plan_uses_gmlp_as_a_checklist(self):
        s = read("skills/lifecycle/development-plan/SKILL.md")
        self.assertIn("IMDRF N88", s)
        self.assertIn("human-AI team", s)


class EditionAndLiability(unittest.TestCase):
    """IEC 62304 edition 2 status (IEC SC 62A dashboard) and the revised Product Liability Directive as information."""

    def test_intake_keeps_edition_1_and_dates_the_edition_2_status(self):
        s = read("skills/gates/intake/SKILL.md")
        self.assertIn("edition 2", s)
        self.assertIn("IEC SC 62A", s)
        self.assertIn("October 2029", s)
        self.assertIn("rigour levels", s)

    def test_class_obligations_states_the_checked_status(self):
        s = read("skills/gates/intake/CLASS-OBLIGATIONS.md")
        self.assertIn("as of 2026-12-16", s)
        self.assertIn("committee draft", s)
        self.assertNotIn("edition 2 is not confirmed as published", s)

    def test_product_liability_is_information_only(self):
        s = read("skills/gates/intake/SKILL.md")
        body = s.split("\n## Reads", 1)[0].split("\n---\n", 1)[1]
        self.assertIn("(EU) 2024/2853", body)
        self.assertIn("9 December 2026", body)
        self.assertIn("Information only", body)
        self.assertIn("records no answer", body)
        self.assertNotIn("Product Liability", re.search(r"^## Process\n(.+?)^## ", s, re.S | re.M).group(1),
                         "liability must not become an overlay or a process step")


if __name__ == "__main__":
    unittest.main()
