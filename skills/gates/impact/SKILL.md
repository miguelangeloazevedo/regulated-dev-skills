---
name: impact
description: "Price a change: blast radius from the links, effort as a range."
disable-model-invocation: true
argument-hint: "<record-id>"
metadata:
  group: gates
  invocation: typed
  role: "standalone"
  leading_word: "blast radius"
  neighbours: [traceability, intake]
  status: draft
  reviewed_by: "models only (Gemini, GPT, Grok, Mistral, Muse); no person"
  reviewed_on: none
  as_of: 2026-12-16
  sources: ["MDCG 2019-11 rev.1", "MDR Annex IX 2.4", "MDR Annex IX 4.10", "21 CFR 807.81(a)(3)", "FDA: Deciding When to Submit a 510(k) for a Software Change to an Existing Device (2017)", "FD&C Act 515C", "AI Act Art 43(4)"]
---

# Impact

Prices a change before you commit to it. Counts come from the link graph, never from memory, and effort is a range with a stated confidence.

Typed commands provide invocation control, not an operating-system permission boundary. An instruction or editable approval field does not establish host-enforced authority.

Run this only when a person types `/impact`. If you reached this skill on your own, stop and ask the user to type the command.

## Reads

The changed record, all records, the change folders.

## Process

1. Read the changed or proposed record. *Done when:* The record and the proposed change are in front of you.
2. Check whether the area already has a migration in flight: two link kinds or fields that encode the same thing, or records in both old and new shapes. *Done when:* In-flight migrations are named, or none was found.
3. Walk the links in both directions with the validator's computed inverse, ring by ring: requirements, specifications, tests, documents, baseline. `python3 tools/rds/rds_impact.py analyse --records-dir <artefacts_dir> --roles <roles_file> --project <block file>` with `--records <ids>`, `--range <base>..<head>` or `--cr <id>` lists the changed records, the suspect links at distance 1 with their direction, the items further out marked review recommended, and the verification to repeat; take the ring counts from it. For records kept in Jira or Notion, export them first with `python3 tools/rds/rds_jira.py snapshot <mapping file> --out <folder>` or `python3 tools/rds/rds_notion.py snapshot <mapping file> --out <folder>`, then run `python3 tools/rds/rds_impact.py analyse --snapshot <folder>/snapshot.json` with the same change selector and without `--records-dir`, `--roles` or `--project`. `--code-map <file>` maps changed source files to records. Only when the user asks, `--scan-tests <code dir>` marks which verification is automated and lets the tool read changed test files; without it, changed test files are not opened. *Done when:* Each ring has a count produced by the validator or the impact tool.
4. List the approvals that would become stale. The impact report's approvals section lists them, with the comparison against the change request's scope when one is named. *Done when:* The list is complete or marked partial.
5. Mark every affected item that is permanent once released: stored names and descriptions, option values and their order, identifiers other systems hold. *Done when:* Permanent items are a separate list.
6. Assess both design and safety paths, including distinct situation/harm contexts and shared controls. State if the graph tool does not supply a complete transitive walk, or records are filtered/unreadable; use a measured export/tool or mark traversal and counts partial, never invent ring counts. Revisit control effectiveness, usability and security assumptions as well as literal hash staleness. The impact tool follows links only, to the depth you set, and lists what it could not assess in its own section; carry that section into the scope instead of dropping it. *Done when:* Direct/indirect scope and unassessable areas are explicit alongside affected evidence.
7. Estimate effort per item as a range and say what it assumes. Get an independent second estimate if one is available. Label the estimate uncalibrated until estimates and actuals have been compared on at least two closed changes. *Done when:* Every estimate is a range with assumptions.
8. Present counts, range, confidence and a recommendation: accept, split or defer. *Done when:* The user can decide.
9. Check the change against the reclassification triggers in the `CLS` record. If one fires, tell the user to run `/intake` before anything else. *Done when:* Triggers are checked.
10. Ask the regulatory question for every change to released software, by route, and record the answer as a person's decision. EU: can it change qualification or class (MDCG 2019-11); for a device certified by a notified body, is it a change to the approved design or quality system the notified body must be told of before it is implemented (Annex IX 2.4, 4.10, or the equivalent in Annex X and XI); a self-certified class I device updates its own technical documentation. US, by the pathway in the `CLS` record: 510(k), is a new 510(k) needed (21 CFR 807.81(a)(3) and FDA's software change guidance); PMA, which PMA supplement or report applies (21 CFR 814.39); De Novo, treated like a 510(k) for later changes once granted; exempt, check the exemption's limits still hold. US: is the change inside an authorised predetermined change control plan (FD&C Act 515C)? EU, for a high-risk AI system that keeps learning: was the change pre-determined at the initial conformity assessment and documented (AI Act Art 43(4))? An FDA PCCP does not answer the EU question. The impact report lists these questions by route from the `CLS` record with empty answers; the tool never answers them. *Done when:* The regulatory answer is drafted for the route in the `CLS` record and waits for a person's decision.
11. Write the estimate into the change folder so it can be compared with the actual effort when the change closes. Save the impact report beside it with `--note <change folder>/impact.md`. Only when the user asks, post it on the change request: `python3 tools/rds/rds_impact.py write` with the same inputs and `--to jira:<key>`, `notion:<page id>`, `github:<owner>/<repo>#<number>` or `file:<folder>` prints the exact note and a fingerprint; posting needs `--write --fingerprint <printed value>`, adds a new comment and never edits an earlier one. The note is a draft analysis for people to review, not an approval or a regulatory decision. *Done when:* The estimate is saved with its assumptions.

## AI/ML branch

A change to model, training data or thresholds counts as a change to every requirement that depends on the model's performance. Say whether it needs a new submission or sits inside a predetermined change control plan; if unsure, say so. An FDA-authorised PCCP does not cover the same change in the EU; read it from the MDR change route above and, for a high-risk AI system, AI Act Art 43(4).

## Lessons from practice

- Price permanence separately from effort. A small edit to a permanent string is a migration.
- Before calling two artefacts a contradiction, ask whether one is replacing the other. You complete a migration; you do not work around it.

## Anti-patterns and their tells

| Anti-pattern | The tell |
| --- | --- |
| Count from memory | The impact note says about twenty tests; the graph has thirty-one. |
| Point estimate | One number with no range and no assumptions. |

## Refuses

- Counting by hand. *Instead:* Run the validator and use its numbers.
- A single-point estimate. *Instead:* Give a range and the assumptions.
- Claiming accuracy it has not measured. *Instead:* Say the estimate is untested against past changes.

## Writes

An impact note in the change folder.

## Done when

- Counts equal the graph's node counts.
- The estimate is a range with assumptions.

## See also

- `traceability`, because it owns the links impact walks. Load the `traceability` skill when that applies: its `SKILL.md` sits in the same skills directory as this one.
- `intake`, because a change that fires a reclassification trigger goes back there. It is typed-only: tell the user to run `/intake`.
