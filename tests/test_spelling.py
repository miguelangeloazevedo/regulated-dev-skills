"""Prose uses British spelling, as the rest of the repository does.

Checked: skills, docs, spec, examples and the root README/FLOWS. Not checked: CHANGELOG.md (released entries
stay as published), the assurance registers and their rendered pages (recorded declarations), code, and URLs.
Host status names written as literals (`Done/Canceled`) are kept as the host spells them.

Run: python3 -m unittest discover -s tests
"""
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

US_FORMS = re.compile(
    r"\b(behaviors?|artifacts?|toward|canceled|cancelation|labeling|labeled|modeling|modeled|colors?|favors?|"
    r"centers?|analyzed?|analyzing|organiz\w+|recogniz\w+|minimiz\w+|prioritiz\w+|summariz\w+|authoriz\w+|"
    r"catalogs?|judgment)\b",
    re.I,
)
URL = re.compile(r"https?://\S+|\]\([^)]*\)|<[^>]+>")
HOST_LITERALS = ("Done/Canceled",)


def prose_files(use_git=True):
    """Tracked prose files; a copy without git metadata (a release archive) is read from the file system."""
    try:
        if not use_git:
            raise FileNotFoundError
        out = subprocess.run(["git", "ls-files", "skills/*.md", "docs/*.md", "spec/*.md", "examples/*.md",
                              "README.md", "FLOWS.md"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
        paths = out.split()
    except (OSError, subprocess.CalledProcessError):
        found = [p for top in ("skills", "docs", "spec", "examples") for p in (ROOT / top).rglob("*.md")]
        found += [ROOT / name for name in ("README.md", "FLOWS.md") if (ROOT / name).is_file()]
        paths = sorted(p.relative_to(ROOT).as_posix() for p in found)
    return [ROOT / p for p in paths if not p.startswith("docs/assurance/")]


class BritishSpelling(unittest.TestCase):
    def test_prose_files_are_found(self):
        self.assertGreater(len(prose_files()), 100)

    def test_archive_copies_check_the_same_files(self):
        if not (ROOT / ".git").exists():
            self.skipTest("needs a git checkout to compare against")
        self.assertEqual(set(prose_files(use_git=False)), set(prose_files()))

    def test_no_us_spellings_in_prose(self):
        hits = []
        for path in prose_files():
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                text = URL.sub("", line)
                for literal in HOST_LITERALS:
                    text = text.replace(literal, "")
                for m in US_FORMS.finditer(text):
                    hits.append("%s:%d: %s" % (path.relative_to(ROOT), n, m.group(0)))
        self.assertEqual(hits, [], "\n" + "\n".join(hits))


if __name__ == "__main__":
    unittest.main()
