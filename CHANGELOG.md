# Changelog

## Unreleased

- `/approve` has eight steps instead of fourteen: overlapping checks are merged, each is stated once, and the steps follow the order the agent acts. Every check, refusal, stop condition and record field is kept, and the approval rules are unchanged.
- The README and guide show how to check a Jira or Notion snapshot with the bundled tools, without an agent or skills, and which skill folders to copy for a given task on a prepared project. The guide's tools table says `rds_change.py check-cr --cr` checks named change requests without commits, and that `rds_audit.py` reads Notion's last edit only, not its history.

## 0.5.1

- The README has a Start small section: run `/setup`, then use `traceability` on existing records and `/approve` to sign off. It is an order of adoption, not a separate mode: a change still needs `/intake` and the lifecycle skills, and the class A, B and C release hold is unchanged. Three dense steps are shorter (`setup` steps 5 and 9, `traceability` step 4). What the agent must do or record stays in each step; background moves into new reference files beside the skill, and the `qms-tool-validation` register entry also binds `skills/gates/setup/references/agent-use-approval.md`, which holds the setup skill's FDA Computer Software Assurance text.
- The 13 priority entries in the regulatory review register record a completed author review at revision c60d6db, all accepted, with the review in issue #56. The author is not independent: the README says so, the register still lists independent review as outstanding, skills stay draft and the class A, B and C release hold is unchanged.

## 0.5.0

- The README opens with a new header and a recorded change to the class B example, replayed in `assets/demo.svg` with the full transcript in `docs/demo.md`, and describes the project as a framework. It lists the read-only snapshots of records kept in Jira, including Design Control for Jira, or in Notion among the evidence; `docs/guide.md` holds the setup, assurance and how-it-works detail, including how the coverage, change request, audit-trail and impact tools read those snapshots.
- `rds_jira.py` can take a Test Execution's outcome from a named Jira field or from Xray Cloud runs through an opt-in `test_results` mapping (`pass`, `fail`, `blocked`); without it the outcome stays `unknown`. Mapped results record their source and raw host value, take no approval from the execution's Jira status and never clear the release hold (RDS425); empty, unmapped, unfinished and errored reads are reported (RDS712 to RDS715).
- `tools/rds_review_pack.py` builds a review pack for one revision: the priority register entries with bound-file hashes and excerpts, each skill's sources and citations, flags that set review priority (F1 to F5) and a worksheet whose register-entry decisions by a named reviewer `apply` writes as review declarations. The pack decides nothing; `spec/review-pack.md` describes it.
- `evals/behaviour` runs Claude Code or Codex against nine fixed scenarios in a sandbox copy of an example, with and without the skills (without them, the copied project block also drops the typed-commands paragraph), and scores the files the agent left: no approval or signature added, gated records still in review, release and classification untouched. `spec/behaviour.md` gives the checks and their limits; a result holds for that scenario, agent and version only.
- The project block written by `/setup` now names the nine typed commands and tells an agent asked to do one of those steps on someone's behalf to name the command instead. The specification and the three examples carry the paragraph, and a test keeps the list equal to the typed skills.
- The review pack tests also run from an unpacked release archive, not only from a Git checkout, so the test suite no longer errors when run from the download.

## 0.4.0

- `tools/rds_graph.py report` gives structural coverage from a records folder or a host snapshot, with a standalone and a Design Control profile; `validate.py records` and the graph report export records and links as CSV (`--csv`, `--csv-links`, `--csv-excel` for spreadsheets).
- Read-only Jira Cloud and Notion readers (`rds_jira.py`, `rds_notion.py`) discover a site, check a mapping and write a snapshot that the graph, change, audit and impact tools read. Presets cover Design Control for Jira, an engineering change workflow and generic projects. Credentials come from environment variables only; Jira and Notion are snapshot sources, not a record backend. The tests replay responses written from the public API documentation, so check a mapping against your site before relying on a preset.
- `rds_change.py check-cr` holds a git range or a pull request whose commits cite no change request, or one that is missing, not approved or stale, and warns when a declared approval is dated after the work started; for standalone records and a git range, `--require-scope` also holds changed records outside the request's new `affects` links. It runs as its own step, not as part of the release preflight.
- Static test-code references, only when asked: `rds_testscan.py scan` and `rds_graph.py report --scan-tests` list which tests name which record in Python, JavaScript, TypeScript, Java, Kotlin, C#, Go, Rust, C, C++ and Gherkin sources, without importing or running them. The list is review input and never counts as verification.
- `rds_audit.py check` reads the change history in git, a GitHub pull request and Jira or Notion snapshots for attribution, timing, approval integrity (content changed after approval, approvals re-bound without a new decision, approver independence), preservation, change control, reasons and completeness. `capture` keeps what it read as a bundle with a manifest chained to the previous capture, `verify` re-checks it, and `review-record` writes the form a reviewer completes. Findings set review priority; they are not a compliance verdict.
- Notion page activity and content fingerprints, controlled-document register checks and baselines in Jira and Notion, GitHub repository and issue reads (`rds_ghread.py`), and opt-in draft fields on a Jira issue or Notion page that refuse content, status, approval and link fields.
- `rds_impact.py analyse` reports the structural impact of a git range, named records or a change request: changed records, suspect links with their direction, items further out, verification to repeat, risk activities by safety class (never assumed), SOUP from dependency manifests, approvals and scope, released baselines, changed files with no record, and regulatory questions by route left for a person. Changed test files are read only with `--scan-tests`. `write` adds the report as a new comment on a Jira issue, a Notion page or a GitHub pull request, or as a file, only with `--write` and the fingerprint its preview printed, and skips a note that is already there.
- An optional MCP server (`mcp-server/`, Python 3.10 or later, the official MCP Python SDK from a hashed lock) offers the repository's tools, each skill as a prompt and the specifications and presets as resources, confined to the folders given with `--root`. It is not registered automatically; the README shows how.
- `/setup` copies the graph, host, test-scan, change, audit and impact tools and the host presets into `tools/rds/` with the validator, and `validate.py repo` checks every bundled copy against its source (RDS170). `impact`, `traceability`, `configuration-management` and `setup` say when to use them, and the README lists them.

## 0.3.0

- CI runs on Python 3.9 and 3.13, with GitHub Actions pinned to full commit SHAs and checkout credentials not persisted.
- Every validator rule code has a test that makes it fire, and a new code that no test names fails the suite; earlier tests that accepted any code now assert the exact one.
- A link written as a single value (`result_of: TC-2`) counts as one link everywhere. Before, the release gate could match it as a substring of another id and treat a user need as validated by an unrelated test case, and the coverage report misread it as several parents or a test case without a result.
- The validator reports a value of the wrong shape (a list where a name belongs, a number or `false` where a list belongs, an empty id, status or evidence level, a skill neighbour that is not a name) with its rule code instead of stopping with a traceback or passing, including under `records --report`, and a seeded sweep of malformed values runs in the test suite.
- `standards` entries are text with the designation, a colon and the edition year, then any amendments written `+` or `/`, a name, a colon and their year (`ISO 14971:2019`, `IEC 62304:2006+A1:2015`); catalogue reaffirmation (`/(R)2023`) and consolidated-version (`CSV`) marks are accepted. The digits of a standard number (14971, 62304, 2000), a bare year, a number or text after the year no longer pass as a pinned edition (RDS309).
- The project block's `intake` path must point to a classification (`CLS`) record (RDS313), and `--release` at any decided class, `none` included, needs that record approved (RDS405). Paths in the project block are relative to the folder of the file that holds it.
- `setup` and `development-plan` describe FDA's Computer Software Assurance guidance (final, 3 February 2026) as one risk-based way to validate the agent as QMS software in the US, kept apart from the device's ISO 14971 risk analysis; the agent validation template and the regulatory review register cite it.
- `intake` records EN 18286:2026 as the first AI Act harmonised standard cited in the Official Journal (14 October 2026), with its presumption limited to what its Annex ZA maps (Art 17(1) with points (a) to (m), and the first sentence of Art 11(1)), AI Act Art 17(3) and 43(4), the August 2025 FDA PCCP guidance as a US-only authorisation, and the GMLP principles (IMDRF N88) as good practice; `impact` asks the planned-change question per route instead of for any route; `development-plan` uses GMLP as a planning checklist.
- `intake` dates the IEC 62304 edition 2 status from the IEC SC 62A dashboard (second committee draft, forecast publication October 2029) and keeps the draft's rigour levels out of classification; it notes the revised EU Product Liability Directive (from 9 December 2026) as information only, with no new obligation or record.
- The plugin ships an icon, and the README gives a one-step install pinned to the same tag as the clone line (Claude Code 2.1.275 or later).
- `traceability`, `configuration-management` and `verify` descriptions name coverage questions, identifying what went into a build or release, and integration and system testing, so those requests reach the right skill.
- A fictional non-device example, the desk break reminder: qualification ruled out in the EU and the US, Cyber Resilience Act scope grounded in EU market availability and a network data connection (Art 2(1)) with its application and transition dates (Art 69(2), 69(3), 71(2)), a development plan that chooses its depth with reasons, and a release check that passes on structure only because its class is `none`.
- Prose uses British spelling throughout (behaviour, artefact, towards, cancelled), checked by a test; host status names and recorded declarations keep their original spelling.
- README: the typed-skill list names all nine typed skills, the gates no longer claim an agent can never start them, the status line counts the three examples, `--report` output is described as a JSON object followed by the diagnostics and the summary lines, and the host-authority caveat sits with the assurance notes; a test keeps those statements in step with the repository.
- Tests check that no bytecode or cache files are tracked and that the only dot paths are the plugin manifests and the CI workflow.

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
