"""Malformed input is reported with a rule code, never a traceback.

The validator reads hand-edited files. A value of the wrong shape (a list where a name
belongs, a number where a list belongs, a missing value) must end as a coded error that
the rest of the run still reports around, not as an uncaught exception.

Run: python3 -m unittest discover -s tests
"""
import contextlib
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import rds_yaml  # noqa: E402
import validate as V  # noqa: E402

EX = "examples/infusion-rate-check"
MIN = "examples/minimal-release"
REC = EX + "/quality/records/"
MREC = MIN + "/quality/records/"
RISK = "skills/regulated/risk/SKILL.md"


def cmd(example, *extra):
    return ["python3", "tools/validate.py", "records", example + "/quality", "--roles", example + "/quality/roles.yml",
            "--project", example + "/AGENTS.md"] + list(extra)


REPO = ["python3", "tools/validate.py", "repo"]

# (name, file, old, new, command, expected code)
CASES = [
    ("record id that is empty", REC + "spec/SPEC-1.md", "id: SPEC-1\n", "id: ~\n", cmd(EX), "RDS203"),
    ("record id that is a list", REC + "tc/TC-3.md", "id: TC-3\n", "id: [a, b]\n", cmd(EX), "RDS203"),
    ("record type that is a list", REC + "rc/RC-1.md", "type: rc\n", "type: [rc]\n", cmd(EX, "--release"), "RDS202"),
    ("record status that is a list", REC + "tc/TC-3.md", "status: draft\n", "status: [draft]\n", cmd(EX, "--report"), "RDS204"),
    ("link that is a number", REC + "tc/TC-2.md", "verifies: [", "verifies: 7\nx_old: [", cmd(EX, "--report"), "RDS205"),
    ("parent link that is a number", REC + "sw/SW-2.md", "derives_from: [SYS-1, SYS-2]", "derives_from: 7", cmd(EX, "--report"), "RDS205"),
    ("claims that are a list", REC + "tc/TC-1.md", "as_of: 2026-10-19\n", "claims: [observed]\nas_of: 2026-10-19\n", cmd(EX), "RDS209"),
    ("approval role that is a list", MREC + "plan/PLAN-1.md", "  role: qa_ra\n", "  role: []\n", cmd(MIN), "RDS214"),
    ("roles entry that is a number", EX + "/quality/roles.yml", "  haz: [qa_ra]\n", "  haz: 7\n", cmd(EX), "RDS402"),
    ("evidence level that is empty", MIN + "/AGENTS.md", "evidence_level: 1\n", "evidence_level: ~\n", cmd(MIN, "--release"), "RDS306"),
    ("backend that is a list", MIN + "/AGENTS.md", "backend: standalone\n", "backend: [a, b]\n", cmd(MIN, "--release"), "RDS305"),
    ("jurisdictions that are a number", EX + "/AGENTS.md", "jurisdictions: [eu, us]\n", "jurisdictions: 7\n", cmd(EX), "RDS308"),
    ("standards that are a number", EX + "/AGENTS.md", "standards: [", "standards: 7\nx_old: [", cmd(EX, "--release"), "RDS309"),
    ("project block that is a list", EX + "/AGENTS.md", "rds_version: 1\n", "- rds_version\n", cmd(EX, "--release"), "RDS301"),
    ("neighbours that are a number", RISK, "  neighbours: [", "  neighbours: 7\n  x_old: [", REPO, "RDS117"),
    ("neighbour that is a number", RISK, "  neighbours: [hazards-from-code,", "  neighbours: [7,", REPO, "RDS117"),
    ("record status that is empty, report", REC + "tc/TC-3.md", "status: draft\n", "status: ~\n", cmd(EX, "--report"), "RDS204"),
    ("record status that is empty, report and release", REC + "tc/TC-3.md", "status: draft\n", "status: ~\n", cmd(EX, "--report", "--release"), "RDS204"),
    ("record status that is a number, report", REC + "tc/TC-3.md", "status: draft\n", "status: 7\n", cmd(EX, "--report"), "RDS204"),
    ("jurisdictions that are zero", EX + "/AGENTS.md", "jurisdictions: [eu, us]\n", "jurisdictions: 0\n", cmd(EX, "--release"), "RDS308"),
    ("jurisdictions that are empty", EX + "/AGENTS.md", "jurisdictions: [eu, us]\n", "jurisdictions: ~\n", cmd(EX), "RDS308"),
    ("jurisdictions that are false", EX + "/AGENTS.md", "jurisdictions: [eu, us]\n", "jurisdictions: false\n", cmd(EX), "RDS308"),
    ("software system that is a number", REC + "tr/TR-1.md", "type: tr\n", "type: tr\nsystem: 7\n", cmd(EX, "--report"), "RDS204"),
    ("software system that is empty", REC + "tr/TR-1.md", "type: tr\n", "type: tr\nsystem: ~\n", cmd(EX, "--report"), "RDS204"),
]


class MalformedInput(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.r = os.path.join(self.d, "r")
        shutil.copytree(ROOT, self.r, ignore=shutil.ignore_patterns(".git", "__pycache__"))

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def edit(self, rel, fn):
        p = os.path.join(self.r, rel)
        with open(p, encoding="utf-8") as f:
            before = f.read()
        after = fn(before)
        self.assertNotEqual(before, after, "mutation did not apply: " + rel)
        with open(p, "w", encoding="utf-8") as f:
            f.write(after)

    def run_cmd(self, c):
        return subprocess.run(c, cwd=self.r, capture_output=True, text=True)

    def assert_coded(self, r, code, name):
        self.assertNotIn("Traceback", r.stderr, name + "\n" + r.stderr)
        self.assertEqual(r.returncode, 1, name + "\n" + r.stdout + r.stderr)
        self.assertIn(code, r.stdout, name + "\n" + r.stdout)

    def test_software_system_that_is_a_list(self):
        # With a per-system class map, a record's system must be one system name.
        self.edit(EX + "/AGENTS.md", lambda s: s.replace("safety_class: B\n", "safety_class:\n  pump: B\n", 1))
        self.edit(REC + "tr/TR-1.md", lambda s: s.replace("type: tr\n", "type: tr\nsystem: [pump]\n", 1))
        self.assert_coded(self.run_cmd(cmd(EX, "--report")), "RDS204", "software system that is a list")

    def test_report_is_valid_json_with_an_empty_status(self):
        # The report groups records by status; an empty status gets its own named bucket.
        self.edit(REC + "tc/TC-3.md", lambda s: s.replace("status: draft\n", "status: ~\n", 1))
        try:
            recs, children, stale = V.check_records(os.path.join(self.r, EX, "quality"), None, None, None)
            cov = json.loads(json.dumps(V.coverage_report(recs, children, stale), sort_keys=True))
        finally:
            del V.errors[:], V.warnings[:]
        self.assertEqual(cov["by_status"].get("<missing>"), 1)

    def test_metadata_that_is_a_list(self):
        self.edit(RISK, lambda s: re.sub(r"metadata:\n(  .*\n)+", "metadata:\n  - a\n", s, count=1))
        self.assert_coded(self.run_cmd(REPO), "RDS103", "metadata that is a list")

    def test_random_value_shapes_never_crash(self):
        """Seeded sweep: replace one frontmatter value with a value of another shape."""
        shapes = ["[]", "[a, b]", "7", "-1", "true", "~", '""', '"x"', "SW-1", "\n  x: y", "\n  - a\n  - b"]
        rng = random.Random(20261216)
        files = []
        for ex in (EX, MIN):
            base = os.path.join(self.r, ex)
            for dp, _dirs, fs in os.walk(base):
                files += [(ex, os.path.join(dp, f)) for f in fs if f.endswith((".md", ".yml"))]
        originals = {p: open(p, encoding="utf-8").read() for _ex, p in files}
        for i in range(300):
            ex, path = rng.choice(files)
            lines = originals[path].split("\n")
            keys = [n for n, ln in enumerate(lines) if re.match(r"^ *[a-z_]+: ", ln)]
            if not keys:
                continue
            n = rng.choice(keys)
            lines[n] = lines[n].split(":")[0] + ": " + rng.choice(shapes)
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines))
            exdir = os.path.join(self.r, ex)
            V.errors.clear()
            V.warnings.clear()
            V.SUSPECT[:] = []
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    recs, children, stale = V.check_records(exdir + "/quality", exdir + "/quality/roles.yml", exdir + "/AGENTS.md", exdir + "/quality")
                    cov = V.coverage_report(recs, children, stale)
                    V.release_gate(recs, cov, exdir + "/AGENTS.md", exdir + "/quality", None)
            except Exception as e:  # pragma: no cover - the assertion reports it
                self.fail("iteration %d, %s line %d -> %r raised %r" % (i, os.path.relpath(path, self.r), n + 1, lines[n], e))
            finally:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(originals[path])
        V.errors.clear()
        V.warnings.clear()

    def test_parser_raises_only_its_own_error(self):
        texts = []
        for dp, _dirs, fs in os.walk(os.path.join(ROOT, "examples")):
            for f in fs:
                if f.endswith(".md") and "/records/" in os.path.join(dp, f):
                    with open(os.path.join(dp, f), encoding="utf-8") as fh:
                        texts.append(rds_yaml.split_frontmatter(fh.read())[0])
        alphabet = ' -:[]",#\\\n\t{}&*|>!%@`~0123456789abc\''
        rng = random.Random(62304)
        for i in range(3000):
            t = list(rng.choice(texts))
            for _ in range(rng.randint(1, 6)):
                p = rng.randrange(len(t) + 1)
                op = rng.random()
                if op < 0.4:
                    t.insert(p, rng.choice(alphabet))
                elif t and op < 0.7:
                    del t[min(p, len(t) - 1)]
                elif t:
                    t[min(p, len(t) - 1)] = rng.choice(alphabet)
            s = "".join(t)
            try:
                rds_yaml.parse(s)
            except rds_yaml.YamlError:
                pass
            except Exception as e:  # pragma: no cover - the assertion reports it
                self.fail("iteration %d: %r raised %r" % (i, s[:120], e))


def make(name, rel, old, new, c, code):
    def t(self):
        self.edit(rel, lambda s: s.replace(old, new, 1))
        self.assert_coded(self.run_cmd(c), code, name)
    return t


for _i, (_name, _rel, _old, _new, _cmd, _code) in enumerate(CASES):
    setattr(MalformedInput, "test_%02d_%s" % (_i, re.sub(r"\W+", "_", _name).strip("_")), make(_name, _rel, _old, _new, _cmd, _code))


if __name__ == "__main__":
    unittest.main()
