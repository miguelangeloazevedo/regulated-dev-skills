"""The non-device example passes the release gate on structure, and only because its class is `none`.

Run: python3 -m unittest discover -s tests
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EX = os.path.join(ROOT, "examples", "desk-break-reminder")
VALIDATE = os.path.join(ROOT, "tools", "validate.py")


def run(example, *extra):
    return subprocess.run([sys.executable, VALIDATE, "records", os.path.join(example, "quality"),
                           "--roles", os.path.join(example, "quality", "roles.yml"),
                           "--project", os.path.join(example, "AGENTS.md")] + list(extra),
                          capture_output=True, text=True)


def copy_with_class(value):
    tmp = tempfile.mkdtemp()
    dst = os.path.join(tmp, "ex")
    shutil.copytree(EX, dst)
    path = os.path.join(dst, "AGENTS.md")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    line = "safety_class: %s\n" % value if value else ""
    text = re.sub(r"^safety_class: none\n", line, text, flags=re.M)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return tmp, dst


class NonDeviceExample(unittest.TestCase):
    def test_structure_and_release_gate_pass(self):
        r = run(EX, "--report")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("0 error(s), 0 warning(s)", r.stdout)
        r = run(EX, "--release")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("Release gate passed on structure", r.stdout)

    def test_the_same_records_are_held_at_class_a(self):
        tmp, dst = copy_with_class("A")
        try:
            r = run(dst, "--release")
            self.assertEqual(r.returncode, 1)
            self.assertIn("RDS425", r.stdout)
            self.assertIn("RDS405", r.stdout)
        finally:
            shutil.rmtree(tmp)

    def test_class_none_without_its_classification_record_blocks_release(self):
        tmp, dst = copy_with_class("none")
        try:
            os.remove(os.path.join(dst, "quality", "records", "cls", "CLS-1.md"))
            r = run(dst, "--release")
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertIn("RDS405", r.stdout)
            self.assertIn("RDS313", r.stdout)
        finally:
            shutil.rmtree(tmp)

    def test_intake_pointer_must_name_the_classification_record(self):
        for pointer in ("quality/records/plan/PLAN-1.md", "quality/records/cls/CLS-9.md", "[CLS-1]"):
            tmp, dst = copy_with_class("none")
            try:
                path = os.path.join(dst, "AGENTS.md")
                with open(path, encoding="utf-8") as f:
                    text = f.read()
                new = text.replace("intake: quality/records/cls/CLS-1.md\n", "intake: %s\n" % pointer, 1)
                self.assertNotEqual(text, new)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(new)
                r = run(dst, "--report")
                self.assertEqual(r.returncode, 1, pointer + "\n" + r.stdout)
                self.assertIn("RDS313", r.stdout, pointer)
            finally:
                shutil.rmtree(tmp)

    def test_cra_scope_rests_on_market_and_data_connection(self):
        with open(os.path.join(EX, "quality", "records", "cls", "CLS-1.md"), encoding="utf-8") as f:
            cls = f.read()
        # Not being a device removes the Art 2(2) exclusion; it does not by itself put the app in scope.
        self.assertIn("made available on the EU market", cls)
        self.assertIn("data connection to a device or network (Art 2(1))", cls)
        self.assertIn("(Art 69(3))", cls)
        self.assertIn("(Art 69(2))", cls)
        self.assertNotIn("so as software that is not a device the app is a product with digital elements", cls)
        # Art 71(2): Chapter IV from 11 June 2026, Art 14 from 11 September 2026, the rest from 11 December 2027.
        self.assertIn("Chapter IV (Articles 35 to 51, notified bodies) has applied since 11 June 2026", cls)
        self.assertNotIn("The other requirements apply from 11 December 2027", cls)

    def test_an_obsolete_classification_blocks_release(self):
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import validate as V
        tmp, dst = copy_with_class("none")
        try:
            path = os.path.join(dst, "quality", "records", "cls", "CLS-1.md")
            with open(path, encoding="utf-8") as f:
                text = f.read()
            text = text.replace("status: approved\n", "status: obsolete\nobsoleted_by: Withdrawn\n", 1)
            text = re.sub(r"^  revision: [a-f0-9]{64}", "  revision: " + V.revision_hash(text), text, count=1, flags=re.M)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            r = run(dst, "--release")
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertIn("RDS405", r.stdout)
            self.assertIn("'obsolete'", r.stdout)
        finally:
            shutil.rmtree(tmp)

    def test_intake_path_resolves_through_a_symlink_and_from_the_block_folder(self):
        tmp, dst = copy_with_class("none")
        try:
            os.symlink(os.path.join(dst, "quality"), os.path.join(dst, "quality-link"), target_is_directory=True)
            r = subprocess.run([sys.executable, VALIDATE, "records", os.path.join(dst, "quality-link"),
                                "--roles", os.path.join(dst, "quality-link", "roles.yml"),
                                "--project", os.path.join(dst, "AGENTS.md"), "--release"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout)
            # A block in a subfolder: its paths are relative to that subfolder.
            os.mkdir(os.path.join(dst, "sub"))
            with open(os.path.join(dst, "AGENTS.md"), encoding="utf-8") as f:
                block = f.read()
            nested = os.path.join(dst, "sub", "AGENTS.md")
            for pointer, code in (("quality/records/cls/CLS-1.md", 1), ("../quality/records/cls/CLS-1.md", 0)):
                with open(nested, "w", encoding="utf-8") as f:
                    f.write(block.replace("intake: quality/records/cls/CLS-1.md\n", "intake: %s\n" % pointer, 1))
                r = subprocess.run([sys.executable, VALIDATE, "records", os.path.join(dst, "quality"),
                                    "--roles", os.path.join(dst, "quality", "roles.yml"), "--project", nested],
                                   capture_output=True, text=True)
                self.assertEqual(r.returncode, code, pointer + "\n" + r.stdout)
                self.assertEqual("RDS313" in r.stdout, code == 1, pointer)
        finally:
            shutil.rmtree(tmp)

    def test_an_undecided_class_blocks_release(self):
        tmp, dst = copy_with_class(None)
        try:
            r = run(dst, "--release")
            self.assertEqual(r.returncode, 1)
            self.assertIn("RDS402", r.stdout)
        finally:
            shutil.rmtree(tmp)

    def test_qualification_names_its_ruling_step_and_what_would_change_it(self):
        with open(os.path.join(EX, "quality", "records", "cls", "CLS-1.md"), encoding="utf-8") as f:
            cls = f.read()
        self.assertIn("MDR Art 2(1)", cls)
        self.assertIn("520(o)(1)(B)", cls)
        self.assertIn("## What would change this", cls)
        self.assertNotIn("62304 4.3", cls, "no safety class is proposed for software that is not a device")

    def test_plan_gives_a_reason_and_an_acceptor_for_the_depth(self):
        with open(os.path.join(EX, "quality", "records", "plan", "PLAN-1.md"), encoding="utf-8") as f:
            plan = f.read()
        self.assertIn("QA/RA (alice) accepted the depth", plan)
        self.assertIn("Left out:", plan)


if __name__ == "__main__":
    unittest.main()
