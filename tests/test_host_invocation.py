"""Typed commands stay out of automatic invocation on every supported host."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
POLICY = 'policy:\n  allow_implicit_invocation: false\n'


def skills():
    for path in sorted((ROOT / 'skills').glob('*/*/SKILL.md')):
        text = path.read_text()
        typed = re.search(r'^  invocation: typed$', text, re.M) is not None
        yield path, text, typed


class HostInvocation(unittest.TestCase):
    def test_typed_skills_turn_off_codex_implicit_invocation(self):
        typed = []
        for path, _, is_typed in skills():
            policy = path.parent / 'agents' / 'openai.yaml'
            if is_typed:
                typed.append(path.parent.name)
                self.assertTrue(policy.is_file(), path.parent.name)
                self.assertEqual(policy.read_text(), POLICY, path.parent.name)
            else:
                self.assertFalse(policy.exists(), path.parent.name)
        self.assertEqual(len(typed), 9)

    def test_typed_skills_tell_the_agent_to_stop(self):
        for path, text, is_typed in skills():
            if is_typed:
                self.assertIn('If you reached this skill on your own, stop and ask the user to type the command.', text,
                              path.parent.name)

    def test_typed_docs_state_host_behaviour(self):
        for path, _, is_typed in skills():
            if not is_typed:
                continue
            doc = (ROOT / 'docs' / path.parent.parent.name / (path.parent.name + '.md')).read_text()
            self.assertIn("Claude Code and Codex keep it out of the agent's automatic choices", doc, path.parent.name)
            self.assertNotIn("the agent won't reach for it on its own", doc, path.parent.name)

    def test_readme_documents_codex_plugin_install(self):
        readme = (ROOT / 'README.md').read_text()
        self.assertIn('codex plugin marketplace add ~/rds\n', readme)
        self.assertIn('codex plugin add regulated-dev-skills@regulated-dev-skills\n', readme)


class ValidatorRefusesDrift(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        shutil.copytree(ROOT, self.d / 'r', ignore=shutil.ignore_patterns('.git'))
        self.r = self.d / 'r'

    def tearDown(self):
        shutil.rmtree(self.d)

    def repo(self):
        return subprocess.run(['python3', 'tools/validate.py', 'repo'], cwd=self.r, capture_output=True, text=True)

    def test_clean_repo_passes(self):
        result = self.repo()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn('RDS124', result.stdout)
        self.assertNotIn('RDS125', result.stdout)

    def test_typed_skill_without_codex_policy_is_refused(self):
        (self.r / 'skills/gates/approve/agents/openai.yaml').unlink()
        result = self.repo()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('RDS124', result.stdout)

    def test_typed_skill_allowing_implicit_invocation_is_refused(self):
        (self.r / 'skills/gates/release/agents/openai.yaml').write_text('policy:\n  allow_implicit_invocation: true\n')
        result = self.repo()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('RDS124', result.stdout)

    def test_model_skill_blocking_implicit_invocation_is_refused(self):
        policy = self.r / 'skills/regulated/risk/agents/openai.yaml'
        policy.parent.mkdir()
        policy.write_text(POLICY)
        result = self.repo()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('RDS124', result.stdout)

    def test_typed_skill_without_stop_instruction_is_refused(self):
        path = self.r / 'skills/gates/approve/SKILL.md'
        text = path.read_text()
        changed = re.sub(r'^Run this only when a person types .*\n\n', '', text, flags=re.M)
        self.assertNotEqual(text, changed)
        path.write_text(changed)
        result = self.repo()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('RDS125', result.stdout)


if __name__ == '__main__':
    unittest.main()
