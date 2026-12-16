# Changelog

## Unreleased

- CI runs on Python 3.9 and 3.13, with GitHub Actions pinned to full commit SHAs and checkout credentials not persisted.
- Every validator rule code has a test that makes it fire, and a new code that no test names fails the suite; earlier tests that accepted any code now assert the exact one.
- The project check no longer takes the digits of a standard number (14971, 62304) for an edition year: `standards` entries need a year such as "ISO 14971:2019" (RDS309).
- A link written as a single value (`result_of: TC-2`) counts as one link everywhere. Before, the release gate could match it as a substring of another id and treat a user need as validated by an unrelated test case, and the coverage report misread it as several parents or a test case without a result.
- The validator reports a value of the wrong shape (a list where a name belongs, a number where a list belongs, an empty id or evidence level) with its rule code instead of stopping with a traceback, and a seeded sweep of malformed values runs in the test suite.
- `setup` and `development-plan` describe FDA's Computer Software Assurance guidance (final, 3 February 2026) as one risk-based way to validate the agent as QMS software in the US, kept apart from the device's ISO 14971 risk analysis; the agent validation template and the regulatory review register cite it.
- `intake` records EN 18286:2026 as the first AI Act harmonised standard cited in the Official Journal (14 October 2026) and what its presumption covers, AI Act Art 17(3) and 43(4), the August 2025 FDA PCCP guidance as a US-only authorisation, and the GMLP principles (IMDRF N88) as good practice; `impact` asks the planned-change question per route instead of for any route; `development-plan` uses GMLP as a planning checklist.
- `intake` dates the IEC 62304 edition 2 status from the IEC SC 62A dashboard (second committee draft, forecast publication October 2029) and keeps the draft's rigour levels out of classification; it notes the revised EU Product Liability Directive (from 9 December 2026) as information only, with no new obligation or record.
- The plugin ships an icon, and the README gives a one-step install pinned to the same tag as the clone line (Claude Code 2.1.275 or later).
- `traceability`, `configuration-management` and `verify` descriptions name coverage questions, identifying what went into a build or release, and integration and system testing, so those requests reach the right skill.
- A fictional non-device example, the desk break reminder: qualification ruled out in the EU and the US, a development plan that chooses its depth with reasons, and a release check that passes on structure only because its class is `none`.
- Prose uses British spelling throughout (behaviour, artefact, towards, cancelled), checked by a test; host status names and recorded declarations keep their original spelling.
- README: the typed-skill list names all nine typed skills, the gates no longer claim an agent can never start them, the status line counts the three examples, and the host-authority caveat sits with the assurance notes; a test keeps those statements in step with the repository.
- Validator: an empty record status no longer stops `records --report`. A `jurisdictions` value that is not a list (such as 0 or false), a record `system` that is not one software system name and a skill neighbour that is not a name are reported with their rule codes instead of passing.
- `standards` entries are text with the designation, a colon and the edition year (`ISO 14971:2019`, `IEC 62304:2006+A1:2015`). A four-digit standard number such as "ISO 2000", a bare year, a number or text after the year no longer passes as a pinned edition (RDS309); amendments are written `+` or `/`, a name, a colon and their year, and catalogue reaffirmation (`/(R)2023`) and consolidated-version (`CSV`) marks are accepted.
- Validator: the project block's `intake` path must point to a classification (`CLS`) record (RDS313), and `--release` with `safety_class: none` needs that record (RDS405), as the device classes already did. The desk break reminder README says exactly what its passing release check covers.
- `intake`: the EN 18286:2026 presumption names both requirements its Annex ZA maps, Art 17(1) with points (a) to (m) and the first sentence of Art 11(1), and still nothing else.
- Desk break reminder example: the Cyber Resilience Act scope rests on the app being sold in the EU with a network data connection (Art 2(1)), not on its not being a device, and the classification gives the transition rules for releases placed on the market before 11 December 2027 (Art 69(2), 69(3)).
- README: `--report` output is described as it is, a JSON object followed by the diagnostics and the summary lines.
- Tests check that no bytecode or cache files are tracked and that the only dot paths are the plugin manifests and the CI workflow.
- Validator: `--release` needs the classification the project block's `intake` names to be approved, not obsolete or draft (RDS405), at every class. Paths in the project block are relative to the folder of the file that holds it, and `intake` is compared as a resolved path, so a symlinked records folder is the same record set.
- Desk break reminder example: the Cyber Resilience Act dates name all three application dates in Art 71(2), including Chapter IV from 11 June 2026.

## 0.2.1

- Typed commands ship `agents/openai.yaml` with `allow_implicit_invocation: false`, so Codex keeps them out of the agent's automatic choices as Claude Code does; each still tells the agent to stop when reached unprompted.
- `validate.py repo` refuses a typed skill without that policy or its stop instruction, and a model-invoked skill that blocks implicit invocation (RDS124, RDS125).
- README adds the Codex plugin install and names the current tagged version; typed docs pages state how each host handles them.
- CI runs on Ubuntu 24.04 so the Python 3.9 floor stays tested.

## 0.2.0

- A/B/C verification requires direct independent-human result signatures, QMS-established competence and established Part 11 signing-system controls as repository policy; report substitution is removed and the shipped backend holds acceptance/release with RDS425.
- Structural coverage excludes invalid signature declarations; fictional examples and the first-change guide distinguish record checks from held release authorisation.
- Assurance registers distinguish declared controls, observed host behavior, unassessed configurations, pending human review and record-system assessment.
- A trusted GitHub preflight checks exact revisions, independent review authority and current protected policy separately from structural validation.
- A synthetic host reference isolates restricted drafting credentials from trusted controller and human-gated release jobs; support remains limited to recorded observations.
- Regulatory review entries distinguish obligations, interpretations and stricter repository rules, with primary-source locators and content bindings.
- Typed-command invocation is not presented as an operating-system permission boundary; setup bundles the assurance tools and intended-use assessment guidance.
- Design, quality-event, safety-risk and document/record handoffs preserve software-resolution boundaries, policy-bound risk decisions, point-of-use controls and original evidence.

## 0.1.0-draft.9

- All six regulated skills include selectable technique guides, evidence worksheets and fictional worked examples, with lifecycle timing and human decision boundaries.
- Risk analysis adds FMEA and selected fault-tree guidance, estimation uncertainty and separate implementation/effectiveness evidence, linked to early usability engineering.
- Security, verification, configuration and package guidance adds threat/test selection, vulnerability triage, baseline recovery and evidence reconciliation.
- Traceability covers safety context and harm, control requirements, scoped coverage, incomplete connections and actual evidence; the backend contract records the Safety Risk mapping and standalone limits.
- Lifecycle, gate and extraction handoffs keep method planning early and feedback loops explicit; packaging tests check local guidance and fictional trace examples.

## 0.1.0-draft.8

- A first-change walkthrough uses the class A schedule example to draft an explicit empty-day message, inspect stale approvals and prepare a human-reviewed handoff.
- The walkthrough includes isolated practice commands, agent prompts, expected validator checkpoints and explicit boundaries between fictional records and real evidence.
- A regression test executes the walkthrough commands and checks its stale-approval and release-blocker checkpoints without changing the source fixture.

## 0.1.0-draft.7

- `design-review` leaves each participant's read-list blank for them to fill.
- `implement` works only under a change the configuration rules allow: the plan's change classes before the first release, an approved `CR` after it.
- `traceability` puts the validator's output unedited into its report, above the summary.

## 0.1.0-draft.6

- `validation` records the clinical evaluation report and revision behind each need that depends on clinical evidence.
- `implement` keeps each test run's command and output as a log file and puts its path and hash in the `TR`.
- `specifications`: at class B and C, a design that relies on a SOUP item waits for that item's requirements and anomaly evaluation (IEC 62304 5.3.3, 5.3.4, 7.1.3).
- `development-plan`: for software that is not a device, each activity's depth has a reason and the criterion QA/RA used to accept it.
- README notes the validator's test suite and the JSON report; the count-marker example in `spec/records.md` uses the supported keys.

## 0.1.0-draft.5

- `requirements`: the risk analysis is re-evaluated against the software requirements at every class (IEC 62304 5.2.4); risk controls become requirements at class B and C (5.2.3).
- `CLS` records carry `recheck_by`, the earliest re-check date of their dated sources; `--release` refuses a classification past it (RDS412).
- The validator warns during development when a class B or C SOUP item has no anomaly evaluation, instead of only at release (RDS414).
- `approve` names a concrete read-back for the host reference (for example `gh pr view`); `hazards-from-code` lists the search terms it used.
- `spec/backends.md`: shorter description of the backends.

## 0.1.0-draft.4

- README: shorter draft notice.

## 0.1.0-draft.3

- `setup` and `development-plan` ask the QA/RA owner whether the agent is software that must be validated under ISO 13485 4.1.6; the agent never decides it. A validation in progress lets work start.
- `release` stops while the agent toolchain validation is still open.
- README: a section on class A and software that is not a device, pointing to the smallest record set that passes the release gate.

## 0.1.0-draft.2

- Release is refused while any software system has no decided class, whether or not IEC 62304 is claimed; software that is not a device records `none`.
- `--release` ends by saying that passing is a structure check and that the `REL` record still needs approval by the people your QMS names.
- FLOWS names the US post-market reports next to the EU ones: medical device reports (21 CFR 803) and corrections and removals (21 CFR 806).
- README: the smallest path points to `usability` from the use specification and `validation` at the end.

## 0.1.0-draft.1

First public draft.

- 27 skills in four groups: gates, lifecycle, regulated and extraction.
- Record shapes, an approval model bound to content hashes, and a validator with a release gate (`tools/validate.py`).
- Two worked examples: a class B project that fails the release gate on real gaps, and a class A project that passes it.
- Every skill is a draft until a named person reviews it.
