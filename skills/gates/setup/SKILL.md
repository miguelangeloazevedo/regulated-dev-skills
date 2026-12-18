---
name: setup
description: "Set up the project block: backend, evidence level, roles, artefacts."
disable-model-invocation: true
metadata:
  group: gates
  invocation: typed
  role: "run-once setup"
  leading_word: "measured controls"
  neighbours: [intake, status]
  status: draft
  reviewed_by: "models only (Gemini, GPT, Grok, Mistral, Muse); no person"
  reviewed_on: none
  as_of: 2026-12-16
  sources: ["ISO 13485:2016 4.1.6", "FDA CSA guidance (2026-02-03) III, V.A, V.B"]
---

# Setup

Writes the project block and the few files the other skills need. It asks four questions about tooling and records the answers; it does not decide them. What the product is belongs to `intake`.

Typed commands provide invocation control, not an operating-system permission boundary. An instruction or editable approval field does not establish host-enforced authority.

Run this only when a person types `/setup`. If you reached this skill on your own, stop and ask the user to type the command.

## Reads

`AGENTS.md` or `CLAUDE.md`, the repository remote and any readable branch protection settings, an existing roles file, an existing records directory.

## Process

1. On an existing repository, run the validator once before writing anything and save the output as the baseline. *Done when:* A baseline file exists, or the repository was empty.
2. Separate declared controls, observed host controls and agent behaviour tests. Record exact scope/configuration/evidence and unassessed or stale properties; do not promote a metadata level into a measured verdict. *Done when:* The intended-use validation and record-system assessment have an owner; pending work is visible.
3. Look first. Find an existing block, roles file and records directory. *Done when:* You can say what exists and what is missing.
4. Where the host exposes them, read the controls behind the chosen level (branch protection, required reviewers, signed commits) and compare them with the answer. *Done when:* Each control is measured, not measurable, or contradicted, and contradictions are shown.
5. Confirm QMS approval for agent use on this product: the tool, the model and its version, where code and records are processed, and how agent output is reviewed. Record the approval reference or stop. Ask the QA/RA owner whether the agent needs validation for its intended use in the QMS (ISO 13485 4.1.6) or is a development tool controlled another way. The agent never decides. Record the owner's answer, who gave it, and the validation reference: intended use, pinned tool and model versions, how output is reviewed, and what triggers revalidation. Record unfinished validation as open. Work may start, but `release` stops until validation is complete. Fill [AGENT-VALIDATION-TEMPLATE.md](AGENT-VALIDATION-TEMPLATE.md) or point to your own equivalent. See [Agent use approval and QMS software validation](references/agent-use-approval.md). *Done when:* An approval reference for agent use and the QA/RA owner's answer are recorded, or setup stops.
6. Ask the four items one at a time, recommended answer first: backend (only `standalone` is implemented in this version, so offer only it), evidence level, roles file, where artefacts live. *Done when:* All four have an answer or an explicit "ask later".
7. State in one line what the chosen evidence level proves and what it does not. *Done when:* The user has read it.
8. Write the block, a roles file skeleton and the artefacts directory skeleton. Create only what the answers need. Put this fixed paragraph after the YAML fence, inside the block markers: Typed commands, started only by a person: `/setup`, `/intake`, `/approve`, `/release`, `/impact`, `/status`, `/design-inputs-from-code`, `/hazards-from-code`, `/soup-from-code`. Asked to do what one of them does on someone's behalf, name the command for them to type instead. *Done when:* The validator passes on the result.
9. Copy `scripts/validate.py`, `scripts/rds_yaml.py`, `scripts/RECORDS.md`, `scripts/rds_*.py`, `scripts/ASSURANCE.md` and `scripts/presets/` from beside `SKILL.md` into the project's `tools/rds/` so every other skill can run the validator. Use Python 3.9 or later. Run the test-code scan only when a person asks. Jira and Notion are read-only snapshot sources, not record backends. Credentials come only from environment variables. Write only an impact note or draft field a person requests, with the preview fingerprint. For live GitHub preflight use `gh` in an isolated trusted job with adequate read permissions. For declaration checks pass `--root` explicitly. See [Project tool bundle](references/tool-bundle.md). *Done when:* `python3 tools/rds/validate.py project AGENTS.md` and `python3 tools/rds/rds_impact.py -h` run in the project. The assurance modules and guide are present and independently executable.
10. Print the block, then tell the user to run `/intake` to classify the product. *Done when:* The user has the block and the next step.
11. Check that the installed regulated skills carry their local references folders as well as SKILL.md. The technique guides are loaded from the owning skill, not from the project's copied validator folder. State that only standalone is implemented; configuring a Jira or app name does not install an adapter or prove its mappings. *Done when:* Local technique references are available and backend support is represented honestly.

## Lessons from practice

- Verify against the instance, never against the configuration you wrote. A setting you asked for and a setting the host enforces are different facts.
- Capture the state before you touch it. Without a baseline nobody can tell an introduced finding from an inherited one, and `not run` is never a pass.
- An id is an observation about one instance on one date, not a setting. Resolve by name each time.

## Anti-patterns and their tells

| Anti-pattern | The tell |
| --- | --- |
| Declared, not measured | The block says level 1 but the default branch accepts direct pushes. |
| Inherited noise | The first validator run after setup reports dozens of findings and nobody can say which are new. |

## Refuses

- Choosing the evidence level for the user. *Instead:* Offer a recommendation and ask.
- Declaring a level the controls do not support. *Instead:* State the highest level the declared controls support.
- Writing an id from another instance or from documentation into the project block. *Instead:* Record names; adapters resolve them on the target instance at use time.

## Writes

The project block, a roles file skeleton, the artefacts directory.

## Done when

- The block validates.
- The roles file validates.
- The user confirmed each of the four items.

## See also

- `intake`, because it classifies the product once the tooling is set. It is typed-only: tell the user to run `/intake`.
- `status`, because it reports what setup declared, measured again. It is typed-only: tell the user to run `/status`.
