# Project block

`setup` writes one fenced block into the project's `AGENTS.md` or `CLAUDE.md`. Every skill reads it. It is short on purpose: it is always in context.

````markdown
<!-- regulated-dev-skills:start -->
## Regulated dev skills

```yaml
rds_version: 1
backend: standalone
evidence_level: 0
roles_file: quality/roles.yml
artefacts_dir: quality
jurisdictions: [eu, us]
safety_class: B
intake: quality/records/cls/CLS-1.md
standards: ["IEC 62304:2006+A1:2015", "ISO 14971:2019", "ISO 13485:2016"]
```

Typed commands, started only by a person: `/setup`, `/intake`, `/approve`, `/release`, `/impact`, `/status`, `/design-inputs-from-code`, `/hazards-from-code`, `/soup-from-code`. Asked to do what one of them does on someone's behalf, name the command for them to type instead.
<!-- regulated-dev-skills:end -->
````

| Key | Meaning |
| --- | --- |
| `rds_version` | Block format version. Currently 1. |
| `backend` | `standalone`, `jira`, `qity`, `notion`. |
| `evidence_level` | 0 to 3. See [approval.md](approval.md). |
| `roles_file` | Path to the roles file. |
| `artefacts_dir` | Where records, changes and the package live. |
| `safety_class` | From the approved `CLS` record, written by `/approve` when that record is approved, never while it is proposed. One value for the product, or a map of software system to value, e.g. `{pump-ui: B, dose-engine: C, admin-portal: none}`; a record names its system with `system:` and takes that value, otherwise the highest class present. Values: A, B, C for device software; `none` for software that is not a device. Software that is part of another manufacturer's product takes the class they assign, with `class_set_by`, or is left out until they say. Left out while not decided; nothing defaults it, and the validator warns that class-dependent checks are not running. |
| `intake` | Path to the `CLS` record. Written by `intake`. `validate.py records` checks that it points to a `CLS` record, and `--release` that the record is approved. |
| `class_set_by` | For software that is part of another manufacturer's product: who assigned its class, and the reference (supplier agreement, written statement). |
| `record_system_validated` | Optional declaration/reference, required structurally for evidence level 3. It does not prove validation or clear A/B/C verification-acceptance/release holds: establish Part 11 controls, version-bound intended-use validation and QMS competence in the surrounding system. No shipped backend authenticates that evidence. |
| `jurisdictions` | Target regulatory regions. v0.1 content covers `eu` and `us`. |
| `standards` | Standards with the edition pinned: the designation, a colon and the edition year, then any amendments or corrigenda, each written `+` or `/`, a name, a colon and its year, for example `ISO 14971:2019`, `IEC 62304:2006+A1:2015` or `NIST SP 800-30 Rev. 1:2012`. A reaffirmation (`AAMI TIR57:2016/(R)2023`) and a consolidated-version mark (`IEC 60601-1:2005+AMD1:2012+AMD2:2020 CSV`) are accepted as catalogues write them. Nothing else may follow. A skill never assumes an edition the project has not pinned. |

The paragraph names the commands because some agents hide typed skills from the model; it is invocation control, not authority.

## Edits

Paths in the block (`roles_file`, `artefacts_dir`, `intake`) are relative to the folder of the file that holds it.

`setup` creates the block. `intake` writes `intake`; `/approve` writes `jurisdictions`, `standards` and `safety_class` from the approved `CLS` record. Nothing else writes it. The block is a record of intent, not a gate: the validator reads it and checks the repository against it.
