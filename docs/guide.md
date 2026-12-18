# Guide

How to adopt the framework, how its parts fit together and where their limits are. The [README](../README.md) has the short version and a recorded change.

## Before you start

- **Approval to use an AI agent on this product**, under your QMS: which tool and model, where code and records are processed, how output is reviewed. Software used in the QMS is validated before use (ISO 13485 4.1.6). `/setup` asks for the reference.
- **A person who owns QA/RA decisions.** The skills draft; that person approves.
- **A pinned version.** Install a tag, not the moving branch, and record it in your configuration items. Assess a new tag or changed intended use under your QMS change procedure and revalidate as appropriate to the risk of use (ISO 13485 4.1.6).

### Assurance and support

Read the [assurance contract](../spec/assurance.md), [claims](../docs/assurance/claims.md), [measured support inventory](../docs/assurance/support.md), [regulatory review register](../docs/assurance/regulatory-review.md) and [record-system assessment](../docs/assurance/record-system-assessment.md). Unassessed configurations and pending human reviews remain explicit. A CV, structural test suite or package version does not establish expert review, product verification or a validated electronic-record system.

Marking a command as typed controls when the agent may invoke it, not operating-system approval or release permissions. Actual authority needs host-enforced controls and a tested credential/runner boundary; an agent holding the human's credentials is not that boundary. The [synthetic host reference](../examples/host-enforced/README.md) separates restricted drafting credentials from trusted controller and human-gated release jobs; its measurements establish host-authority predicates only, not Part 11 signing-system compliance.

The shipped backend cannot authenticate the signing system that A/B/C policy requires (see [How it works](#how-it-works)), so at A/B/C `validate.py records --release` holds verification acceptance with `RDS425` even when every declaration is complete; use `records --report` for structural checks. Class `none` is not held by this rule.

## Your first change

Follow [Your first change: the empty-schedule message](../examples/minimal-release/FIRST-CHANGE.md), a guided exercise using the fictional class A example:

1. Copy the example into an isolated practice directory and check its records.
2. Change one requirement and see the old approval become stale and the release check refuse it.
3. Use the agent prompts to prepare connected requirement, specification and test-case drafts, stopping for human decisions.

The guide includes commands, expected validator checkpoints and a handoff checklist. It supplies no product code or real verification evidence; the existing approvals, results and baseline are fictional.

## The smallest path

[Start small](../README.md#start-small): run `/setup`, which stops without QMS approval to use an AI agent. Use `traceability` on existing records and `/approve` to sign off. This is an order of adoption, not a separate mode. A change still needs `/intake` and the lifecycle skills. Release needs a decided class and verification. At class A, B and C, the markdown backend holds release regardless (`RDS425`). See **Release at class A, B and C is held** in the [README](../README.md#where-it-stands).

For a first change, in this order. Typed commands you type; the others you ask for by name ("use `requirements`") or let the agent pick.

1. `/setup`, `/intake`, then `development-plan`.
2. `user-needs`, `requirements`, with `risk` alongside; `/approve` the requirements.
3. `specifications`; `/approve` them. Then `implement` and `unit-verification` per unit, and `verify`.
4. `traceability` and `configuration-management` throughout; `usability` from the use specification onwards, `validation` at the end.
5. `/approve` what remains, then `/release`.

## Class A and software that is not a device

The chain is the same; the class-dependent depth is smaller. At class A, IEC 62304 does not require the B/C architecture or unit-verification activities; the approved plan and other applicable requirements still govern (see [CLASS-OBLIGATIONS.md](../skills/gates/intake/CLASS-OBLIGATIONS.md)). A/B/C all require direct independent-human result signatures under repository policy. For software that is not a device, the development plan chooses the depth and QA/RA accepts it, as in the [desk break reminder](../examples/desk-break-reminder/README.md).

## Techniques, evidence and timing

Each regulated skill carries local technique guides, a working worksheet and a fictional example. The approved plan selects methods and records why they fit; inclusion here does not make every technique compulsory.

| Skill | Practical guidance |
| --- | --- |
| `risk` | [Hazard analysis, FMEA, selected fault trees and control evidence](../skills/regulated/risk/references/analysis-techniques.md), connected to early usability engineering |
| `security-diligence` | [Threat models, security-test selection, SBOM and vulnerability triage](../skills/regulated/security-diligence/references/threat-model-and-testing.md) |
| `verify` | [Partitions, boundaries, decision/state cases, robustness and regression](../skills/regulated/verify/references/test-design.md) |
| `traceability` | [Design and safety paths, scoped coverage and evidence freshness](../skills/regulated/traceability/references/chain-and-coverage.md) |
| `configuration-management` | [Change permission, baseline manifests, rebuild and recovery](../skills/regulated/configuration-management/references/baseline-and-change-control.md) |
| `package` | [Evidence indexing, completeness and export reconciliation](../skills/regulated/package/references/evidence-package.md) |

The [lifecycle-method map](../spec/techniques.md) shows when to start, when to repeat and which skill consumes the evidence. A linked test is not an executed result, and implementation verification is not automatically proof of control effectiveness. The [backend contract](../spec/backends.md) explains design-control, quality-event and safety-risk mappings and their representation/approval limits; **only standalone is implemented as a record backend**. Jira and Notion are read through [snapshots](../spec/hosts.md) for reports and checks.

For defects and field reports, `problem-resolution` carries a [quality-event handoff guide](../skills/lifecycle/problem-resolution/references/quality-event-handoff.md) and a [fictional example](../skills/lifecycle/problem-resolution/references/worked-example.md). Interim protection does not wait for reproduction; a verified software fix does not close a complaint or establish CAPA effectiveness. Risk evaluations retain their policy/criteria revision, and calculated acceptability remains separate from a person's decision.

Document and record controls are distinguished in the [document lifecycle and record-correction guide](../skills/regulated/configuration-management/references/document-and-record-control.md): approval is not effective issue, and a completed result is preserved rather than rewritten as a new outcome. Distribution, review schedules, retention and disposition remain explicit QMS/host responsibilities.

## How it works

- **Records, linked upward.** Need, system requirement, software requirement, specification, test, result. One markdown file each. Coverage is computed from the links, never typed.
- **Approval bound to content.** An approval names a person, a role and the revision hash of what they saw. Edit a word and the approval goes stale on its own.
- **Agents draft, people decide.** Approve and release are typed commands. Residual-risk acceptance is a person's call.
- **Human-signed verification (stricter repository policy).** Models may run tests; at A/B/C, a named human independent of the author/builder must sign every result directly, with competence established by the QMS. Part 11 surrounding-system controls and intended-use validation are mandatory by policy even where not legally mandated. A report cannot substitute; editable declarations are not authenticated signatures. Missing or unestablished controls hold verification acceptance and product release.
- **Evidence levels 0 to 3.** The project says what its controls prove; the skills never claim more.

Details: [spec/](../spec/README.md). In a project, check the records with `python3 tools/rds/validate.py records quality --report`. `/setup` copies these tools into `tools/rds/`; each prints its options with `-h`.

| Tool | What it does |
| --- | --- |
| `validate.py records` | Checks records, links, hashes and roles; `--csv` and `--csv-links` export records and links ([CSV exports](../spec/reports.md#csv-exports)). |
| `rds_graph.py report` | Structural coverage from records or a host snapshot ([reports](../spec/reports.md)); `--scan-tests` adds static references found in test code without changing coverage ([test code](../spec/test-code.md)). |
| `rds_jira.py`, `rds_notion.py`, `rds_ghread.py` | Read-only snapshots from Jira (including Design Control for Jira) and Notion, mapping and document register checks, and GitHub repository and issue reads ([hosts](../spec/hosts.md)). The Jira and Notion tests replay responses written from the public API documentation; check a mapping against your site before relying on it ([what the tests cover](../spec/hosts.md#what-the-tests-cover)). |
| `rds_change.py check-cr` | Holds commits or a pull request that cite no approved change request, and changed records outside its scope with `--require-scope` ([change control](../spec/change-control.md#change-request-approval-check)). |
| `rds_audit.py` | Reads the change history in git, GitHub, Jira and Notion, keeps it as chained evidence bundles and writes a form for the reviewer ([audit trail](../spec/audit-trail.md)). |
| `rds_impact.py` | Structural change impact, and append-only draft notes on Jira, Notion, a GitHub pull request or a file after a preview and a matching fingerprint ([impact](../spec/change-control.md#change-impact-analysis)). |

## MCP server

The optional [MCP server](../spec/mcp.md) exposes the repository tools, skill prompts and specification resources over stdio. It is not registered automatically. Replace `<path>` and `<project>` with absolute paths and opt in:

```sh
claude mcp add regulated-dev-skills -- uv run --python 3.12 --with-requirements <path>/mcp-server/requirements.txt python <path>/mcp-server/server.py --root <project>
```

Generic stdio client configuration:

```json
{
  "mcpServers": {
    "regulated-dev-skills": {
      "command": "uv",
      "args": ["run", "--python", "3.12", "--with-requirements", "/absolute/path/mcp-server/requirements.txt", "python", "/absolute/path/mcp-server/server.py", "--root", "/absolute/project"]
    }
  }
}
```

## Words used here

- **Typed skill**: one only a person starts, by typing `/name`. Claude Code and Codex keep it out of the agent's automatic choices; other agents may not enforce that, so each typed skill also states it must not run unprompted.
- **Backend**: where records live and are approved. This version implements `standalone` (markdown files in git); the others are a documented contract without an adapter yet.
- **Snapshot**: a read-only copy of records taken from Jira or Notion with `rds_jira.py` or `rds_notion.py`. The graph, change, audit and impact tools read it; it does not make Jira or Notion a backend.
- **Evidence level**: this repository's own document-control tier, not a regulatory term: 0 files in git, 1 declared host review, 2 declared signatures, 3 a record system you validated. The validator does not verify 1 and 2 against the host. None of them is a Part 11 claim.
- **Safety class**: the IEC 62304 software safety class, for device software only. Never filled in by default.
