# Regulatory review pack

The pack gives a named reviewer a starting point for checking the regulatory statements in one Git revision. Use the actual source for each check; an excerpt or a flag is not a decision.

## Build and use the pack

Check out the exact revision in a work tree with no uncommitted changes to tracked files. From the repository root, run:

```sh
python3 tools/rds_review_pack.py build --root . --out /path/to/pack
```

The header of `review-pack.md` gives the full revision, UTC build date and counts. Its four parts are:

1. **Register entries:** the priority entries in register order, with scope, basis, jurisdictions, source details and bound-file hashes. `current` means the file matches the recorded hash; `changed` includes missing files. Each bound file has up to twelve matching excerpts with source locations.
2. **Skills:** skill metadata, the frontmatter source checklist, links by path to bound register entries, and citations from the skill body and its Markdown references. Skills without a binding are still included.
3. **Flags:** prompts for investigation, not findings of non-compliance.
4. **How to record decisions:** the worksheet fields and the command to preview or write declarations.

`citations.csv` is a UTF-8 CSV with the columns `kind`, `id`, `file`, `line`, `family` and `sentence`. It includes register matches beyond the twelve-excerpt display limit. The same source sentence can appear under more than one register entry or under both a register entry and a skill. Multiple families for one sentence appear in one field, separated by semicolons. Line numbers identify where the sentence starts.

### Flag meanings and citation matching

| Flag | What to check |
| --- | --- |
| `F1` | A family cited in the skill body or references is missing from `sources`. |
| `F2` | A source in `sources` has no matching family citation in the skill body or references. |
| `F3` | A register binding no longer matches the recorded SHA-256. |
| `F4` | No priority register entry binds a file in the skill's folder. |
| `F5` | The same family has different explicit editions across `skills/`, `spec/` or the register. A bare mention is not a conflicting edition. Different numbered MDCG or IMDRF documents are not editions of each other. |

Matching uses the fixed, case-insensitive patterns in the tool, for both source titles and prose. They cover ISO 13485, ISO 14971, ISO/TR 24971, IEC 62304, IEC 62366-1, IEC 82304-1, IEC 81001-5-1, IEC 60601-1, IEC 60812, IEC 61025 and EN 18286; MDR (2017/745), IVDR (2017/746), AI Act (2024/1689), GDPR (2016/679), CRA (2024/2847), EHDS (2025/327), the EU Product Liability Directive, EU Decision 2026/2274 and EU Regulation 2026/1744; MDCG, 21 CFR (including Part 11 and QMSR), FD&C Act, IMDRF, the IEC SC 62A project dashboard and MHRA GxP Data Integrity. The named FDA guidance families cover computer software assurance, human factors, 510(k) software changes, cybersecurity, clinical decision support, device software submissions, AI device software lifecycle, predetermined change control plans and data integrity.

Plain paragraphs use conservative sentence splitting; a table row or list item counts as one sentence and Markdown code blocks are skipped. Register matching also uses source locators, including clause numbers. These rules can miss implicit citations or pick up an unrelated matching phrase. Check the original file and source.

## Record decisions

In `worksheet.json`, keep the revision, entry IDs and bindings, and skill names, paths and hashes. Fill in the reviewer's `name`, `role` and `competence_evidence`. Use `accept`, `change`, `withhold`, `not-reviewed` or `null` for each `decision`. For the first three decisions on a register entry, enter a `conclusion`, `reviewed_on` as `YYYY-MM-DD` and a public HTTPS `evidence` reference. Use `comments` for skill notes.

```sh
python3 tools/rds_review_pack.py apply --root . --worksheet /path/to/pack/worksheet.json
python3 tools/rds_review_pack.py apply --root . --worksheet /path/to/pack/worksheet.json --write
```

The first command prints declarations and a skill summary without writing. Add `--write` only when the declarations are ready. If assurance validation fails, the command restores the original register. `change` and `withhold` record completed negative reviews, not acceptance. `not-reviewed` and `null` leave the existing declaration unchanged. Skill decisions are printed for the maintainer and are not written anywhere by the tool.

## Adopting organisation

Pin the library by full Git revision and build the pack from that checkout. Ask a competent QA/RA reviewer to check the statements against the applicable source editions and record the conclusion and supporting evidence. Retain the pack, filled worksheet and resulting declarations together in the organisation's controlled records. Record applicability and any additional review scope for the intended use separately. If a binding changes, review the new material from a fresh pack rather than editing the old hashes.

The pack and tool do not authenticate the reviewer, judge competence, check text against the sources, or change any skill's status or `reviewed_by`. A completed declaration records what one named person concluded about that revision only. It does not establish regulatory compliance, applicability or intended-use validation.
