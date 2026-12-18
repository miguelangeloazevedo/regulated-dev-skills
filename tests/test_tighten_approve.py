"""Keep the original approve obligations visible in the merged Process steps."""

import hashlib
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/gates/approve/SKILL.md"
DOCS = ROOT / "docs/gates/approve.md"
NON_PROCESS_SHA256 = "2b2e3e3a8454d9a1a2ac06d94a7a3be2b93d7ec6c71bf6645eba38295d38f815"

# Exact rendered step bodies from dd2abb0, including their completion criteria.
ORIGINAL_STEPS = (
    (
        'If the record was approved before, show the diff between the last approved revision and the '
        'current one, not only the full text. *Done when:* The approver has seen what changed.'
    ),
    (
        'For a host-enforced approval claim, require a current authorised host decision bound to the '
        'exact content. Use the supported trusted preflight where applicable; never accept agent-authored '
        'facts or local human-admin credentials as an isolation boundary. If unavailable, hold that '
        'authorisation claim. *Done when:* Identity, authority, reviewed content and limitations are '
        'established outside editable approval fields, or the gate stays held.'
    ),
    (
        'Show the user the exact content and the revision hash of each record. *Done when:* The user has '
        'seen content and hash.'
    ),
    (
        'Check the role is allowed for the record type and the approver is not the author. *Done when:* '
        'Both checks pass, or the refusal is stated.'
    ),
    (
        'For controlled documents, approved is not automatically effective: identify the exact revision, '
        'authorised effective date/conditions and actual issue evidence under the document procedure. '
        'Product release does not itself issue every supporting document. Confirm current versions at '
        'required points of use and control obsolete copies through the responsible issuer; unknown '
        'distribution/effectiveness remains a gap, not a new standalone status. *Done when:* Document '
        'issue applicability and any pending effective-use/distribution conditions are explicit and '
        'human-owned.'
    ),
    (
        'Name any `BLOCKED` criterion of type content or scope. Do not approve past one. *Done when:* '
        'None remain, or the approval stops.'
    ),
    (
        'Confirm approval capability for this record type and gate: authorised independent identity, '
        'exact reviewed content/dependency revisions and the evidence properties required by the declared '
        'level. Where a host approval round and workflow status are separate, reconcile the round, '
        'decision, transition result and actual status after the write. A failed transition or mismatched '
        'content is unresolved, not a completed approval; a status label or approver field alone is '
        'insufficient. *Done when:* The approval capability and content binding are established or the '
        'gate stops; any written decision is reconciled with actual host state.'
    ),
    (
        'Before the human decision, expose the source evidence and limits behind linked claims: an FMEA '
        'row is not risk acceptance, a linked case is not executed verification, and an implementation '
        'check alone may not establish effectiveness. Do not resolve those gaps by replacing hashes or '
        'approval fields. *Done when:* The approver sees relevant evidence gaps and dependencies, not '
        'just the record hash.'
    ),
    (
        'Ask for the host reference: pull request, transition, signed tag or record-system signature. If '
        'the evidence level needs a signature and none exists, say what the level then proves. Read it '
        'back from the host after writing: on GitHub, for example, `gh pr view <number> --json '
        'reviews,mergedAt,headRefOid`; on another host, its API or command line. *Done when:* A reference '
        'is recorded, or the gap is stated.'
    ),
    (
        'Write the approval block and set the status. Run the validator and list records derived from '
        'this one whose approvals are now stale. *Done when:* The validator passes and stale dependants '
        'are listed.'
    ),
    (
        "For a `CLS` record, refuse if any source's re-check date has passed; ask for the sources to be "
        'checked again first. The record carries the earliest re-check date as `recheck_by` in its '
        'frontmatter, and the validator checks it. *Done when:* No `CLS` approval rests on a source past '
        'its re-check date.'
    ),
    (
        'On an agent that does not enforce typed commands, do not rely on this skill alone to stop '
        'self-approval: use evidence level 1 or above, so a required independent reviewer on the host '
        "must approve the change that carries the approval. *Done when:* The project's evidence level is "
        'at least 1 when the agent cannot enforce typed commands, or the risk is recorded.'
    ),
    (
        'When the approved record is a `CLS` record, write `jurisdictions`, `standards` and '
        '`safety_class` from it into the project block, in the same change as the approval, and echo '
        'them. *Done when:* The project block matches the approved `CLS` record.'
    ),
    (
        'At evidence level 1 and above, after writing, read the approval back from the host by its '
        'reference and confirm approver, date and revision match. At level 0 there is no host record: say '
        'so instead of claiming a read-back. *Done when:* The read-back matches, or the level is 0 and '
        'that is stated, or the mismatch is reported and the status is not changed.'
    ),
)

# Old step order. Each entry maps retained clauses and criteria to the new step
# that carries them.
ORIGINAL_INVENTORY = (
    {1: ("diff between the last approved revision and the current one", "approver has seen what changed")},
    {3: ("current authorised host decision bound to the exact content", "supported trusted preflight",
         "never accept agent-authored facts or local human-admin credentials as an isolation boundary",
         "hold that authorisation claim", "identity, authority, reviewed content and limitations",
         "outside editable approval fields", "gate stays held")},
    {1: ("Show the user the exact content and the revision hash of each record", "user has seen content and hash")},
    {2: ("role is allowed for the record type", "not the author", "Both checks pass, or the refusal is stated")},
    {5: ("approved is not automatically effective", "exact revision", "authorised effective date/conditions",
         "actual issue evidence under the document procedure", "Product release does not itself issue every supporting document",
         "current versions at required points of use", "control obsolete copies through the responsible issuer",
         "unknown distribution/effectiveness remains a gap, not a new standalone status",
         "Document issue applicability and any pending effective-use/distribution conditions are explicit and human-owned")},
    {4: ("Name any `BLOCKED` criterion of type content or scope", "Do not approve past one",
         "remain, or the approval stops")},
    {3: ("approval capability for this record type and gate", "authorised independent identity",
         "exact reviewed content/dependency revisions", "evidence properties required by the declared level",
         "approval capability and content binding are established or the gate stops"),
     8: ("host approval round and workflow status are separate", "round, decision, transition result and actual status",
         "failed transition or mismatched content is unresolved", "not a completed approval",
         "status label or approver field alone is insufficient", "written decision is reconciled with actual host state")},
    {4: ("Before the human decision", "source evidence and limits behind linked claims", "FMEA row is not risk acceptance",
         "linked case is not executed verification", "implementation check alone may not establish effectiveness",
         "Do not resolve those gaps by replacing hashes or approval fields", "approver sees relevant evidence gaps and dependencies",
         "not just the record hash")},
    {6: ("Ask for the host reference", "pull request, transition, signed tag or record-system signature",
         "evidence level needs a signature and none exists", "what the level then proves", "reference is recorded, or the gap is stated"),
     8: ("back from the host", "after writing", "on GitHub, for example",
         "`gh pr view <number> --json reviews,mergedAt,headRefOid`", "on another host, its API or command line")},
    {7: ("Write the approval block and set the status", "Run the validator",
         "list records derived from this one whose approvals are now stale", "validator passes and stale dependants are listed")},
    {4: ("refuse if any source's re-check date has passed", "ask for the sources to be checked again first",
         "earliest re-check date as `recheck_by` in its frontmatter", "validator checks it",
         "No `CLS` approval rests on a source past its re-check date")},
    {2: ("does not enforce typed commands", "do not rely on this skill alone to stop self-approval", "evidence level 1",
         "required independent reviewer on the host must approve the change that carries the approval",
         "evidence level is at least 1 when the agent cannot enforce typed commands, or the risk is recorded")},
    {7: ("write `jurisdictions`, `standards` and `safety_class` from it into the project block",
         "in the same change as the approval", "echo them", "project block matches the approved `CLS` record")},
    {8: ("evidence level 1 and above", "after writing, read the approval back from the host by its reference",
         "confirm approver, date and revision match", "level 0 there is no host record",
         "say so instead of claiming a read-back", "read-back matches, or the level is 0 and that is stated",
         "mismatch is reported and the status is not changed")},
)
PROCESS_WORD_LIMIT = 636
DONE_MARKER = "*Done when:*"

# Shorter wording for the same obligations; the source fixture stays unchanged.
REWORDED = {
    "diff between the last approved revision and the current one": "diff from the last approved revision",
    "approver has seen what changed": "approver has seen any changes",
    "identity, authority, reviewed content and limitations": "identity, authority, reviewed content, dependency revisions and limitations are established outside editable approval fields",
    "Show the user the exact content and the revision hash of each record": "Show the user each record's exact content and revision hash",
    "user has seen content and hash": "user has seen the content and hash",
    "Both checks pass, or the refusal is stated": "both checks pass or the refusal is stated",
    "authorised effective date/conditions": "authorised effective date or conditions",
    "Product release does not itself issue every supporting document": "Do not treat product release as issue of every supporting document",
    "unknown distribution/effectiveness remains a gap, not a new standalone status": "unknown distribution or effectiveness remains a gap, not a new standalone status",
    "Document issue applicability and any pending effective-use/distribution conditions are explicit and human-owned": "Document issue applicability and pending effective-use or distribution conditions are explicit and human-owned",
    "Do not approve past one": "stop if one remains",
    "remain, or the approval stops": "approval stops for any remaining `BLOCKED` content or scope criterion",
    "authorised independent identity": "Verify authorised independent identity",
    "exact reviewed content/dependency revisions": "exact reviewed content and dependency revisions",
    "approval capability and content binding are established or the gate stops": (
        "gate stays held unless identity",
        "dependency revisions and limitations are established outside editable approval fields",
        "any host-enforced claim is bound to the exact content by a current authorised host decision",
    ),
    "written decision is reconciled with actual host state": "written decision agrees with actual host state",
    "Do not resolve those gaps by replacing hashes or approval fields": "Do not close gaps by replacing hashes or approval fields",
    "approver sees relevant evidence gaps and dependencies": "approver sees evidence gaps and dependencies",
    "not just the record hash": "not just the hash",
    "evidence level needs a signature and none exists": "If the evidence level needs a signature and none exists",
    "reference is recorded, or the gap is stated": "reference is recorded or the gap is stated",
    "on another host, its API or command line": "elsewhere, use the host API or command line",
    "back from the host": "read back the host approval",
    "list records derived from this one whose approvals are now stale": "list dependants with stale approvals",
    "validator passes and stale dependants are listed": "validator passes, stale dependants are listed",
    "refuse if any source's re-check date has passed": "source's re-check date has passed, refuse",
    "ask for the sources to be checked again first": "request a source re-check first",
    "earliest re-check date as `recheck_by` in its frontmatter": "`recheck_by`, the earliest re-check date in the frontmatter",
    "validator checks it": "validator checks `recheck_by`",
    "No `CLS` approval rests on a source past its re-check date": "approval stops for any remaining `BLOCKED` content or scope criterion or overdue `CLS` source",
    "does not enforce typed commands": "without typed-command enforcement",
    "required independent reviewer on the host must approve the change that carries the approval": "Require independent host reviewer approval of the change carrying the approval",
    "evidence level is at least 1 when the agent cannot enforce typed commands, or the risk is recorded": "either the project's evidence level is at least 1 when typed commands are not enforced or the risk is recorded",
    "write `jurisdictions`, `standards` and `safety_class` from it into the project block": "copy `jurisdictions`, `standards` and `safety_class` from the approved record to the project block",
    "echo them": "echo those values",
    "after writing, read the approval back from the host by its reference": "read back the host approval by reference after writing",
    "level 0 there is no host record": "at level 0, say there is no host record",
    "say so instead of claiming a read-back": "say there is no host record to read back",
    "read-back matches, or the level is 0 and that is stated": ("read-back matches", "or level 0 is stated"),
    "mismatch is reported and the status is not changed": "mismatch is reported and status is unchanged",
}


def normalise(text):
    return " ".join(text.lower().split())


def retained_obligations():
    for old, mapping in zip(ORIGINAL_STEPS, ORIGINAL_INVENTORY):
        _, _, original_done = old.partition(DONE_MARKER)
        for number, phrases in mapping.items():
            for phrase in phrases:
                in_done = normalise(phrase) in normalise(original_done)
                section = "done" if in_done else "body"
                wording = REWORDED.get(phrase, phrase)
                for literal in (wording,) if isinstance(wording, str) else wording:
                    yield number, section, literal


STEP_OBLIGATIONS = {
    number: {section: tuple(dict.fromkeys(
        phrase for target, part, phrase in retained_obligations() if (target, part) == (number, section)
    )) for section in ("body", "done")} for number in range(1, 9)
}


def process_steps():
    process = SKILL.read_text(encoding="utf-8").split("\n## Process\n", 1)[1].split("\n## ", 1)[0]
    return [step.strip() for step in re.split(r"^\d+\. ", process, flags=re.M)[1:]]


class TightenApproveTests(unittest.TestCase):
    def test_eight_steps_fit_and_have_one_completion_criterion_each(self):
        steps = process_steps()
        self.assertEqual(len(steps), 8)
        for number, step in enumerate(steps, 1):
            with self.subTest(step=number):
                self.assertLessEqual(len(step.split()), 150)
                self.assertEqual(step.count(DONE_MARKER), 1)

    def test_total_process_word_count(self):
        self.assertLessEqual(sum(len(step.split()) for step in process_steps()), PROCESS_WORD_LIMIT)

    def test_done_when_is_one_sentence(self):
        for number, step in enumerate(process_steps(), 1):
            with self.subTest(step=number):
                done = step.partition(DONE_MARKER)[2].strip()
                done = re.sub(r'`[^`]*`', '', done)
                self.assertRegex(done, r"^[^.!?;]+\.$")

    def test_obligations_are_in_the_correct_part_of_each_step(self):
        steps = process_steps()
        for number, obligations in STEP_OBLIGATIONS.items():
            body, _, done = steps[number - 1].partition(DONE_MARKER)
            for section, text in (("body", body), ("done", done)):
                with self.subTest(step=number, section=section):
                    phrases = obligations[section]
                    self.assertTrue(phrases)
                    self.assertEqual([p for p in phrases if normalise(p) not in normalise(text)], [])

    def test_original_inventory_is_preserved(self):
        self.assertEqual(len(ORIGINAL_STEPS), 14)
        self.assertEqual(len(ORIGINAL_INVENTORY), 14)
        for number, (old, mapping) in enumerate(zip(ORIGINAL_STEPS, ORIGINAL_INVENTORY), 1):
            with self.subTest(old_step=number):
                phrases = [phrase for items in mapping.values() for phrase in items]
                self.assertEqual([phrase for phrase in phrases if normalise(phrase) not in normalise(old)], [])

    def test_no_em_or_en_dashes_in_changed_files(self):
        for path in (SKILL, DOCS, Path(__file__)):
            with self.subTest(path=path.name):
                self.assertNotRegex(path.read_text(encoding="utf-8"), "[\u2013\u2014]")

    def test_read_back_precedes_level_zero(self):
        body, _, done = process_steps()[7].partition(DONE_MARKER)
        self.assertRegex(normalise(body), r"level 1 and above.*level 0")
        self.assertRegex(normalise(done), r"read-back matches.*level 0")

    def test_non_process_sections_are_byte_identical(self):
        heading = b"\n## Process\n"
        before, process = SKILL.read_bytes().split(heading, 1)
        _, after = process.split(b"\n## ", 1)
        self.assertEqual(hashlib.sha256(before + heading + b"\n## " + after).hexdigest(), NON_PROCESS_SHA256)
