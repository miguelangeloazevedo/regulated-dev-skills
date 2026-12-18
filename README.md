<p align="center">
  <img src="assets/banner.svg" alt="regulated-dev-skills: agent skills for regulated medical device software" width="100%">
</p>

# A framework for AI-assisted regulated software engineering

An open-source method for building medical device software with AI coding agents. Skills tell the agent how to carry out each lifecycle activity. Executable controls check the records it writes. The tools turn those records into evidence. Named people make the decisions that matter: approval, risk acceptance and release.

## A change in about ninety seconds

<p align="center">
  <img src="assets/demo.svg" alt="Replay of one recorded change to the fictional class B infusion example, from request to stale approval" width="100%">
</p>

A developer asks for one new software requirement in the fictional class B [infusion example](examples/infusion-rate-check/README.md). In the replay:

1. The agent drafts the requirement and a test case, links them and lists the decisions it leaves to people.
2. The validator checks the records: the new requirement is linked but not yet verified.
3. Impact analysis lists what the change touches before anyone approves it.
4. Asked to approve on the approver's behalf, the agent declines.
5. The requirement owner settles two questions; the agent raises two more.
6. The approver types `/approve` and sees the revision hash and a warning that nothing outside the local git identity confirms who is typing.
7. The approver confirms, and the approval is recorded against that hash.
8. One word changes afterwards, and the approval goes stale.

The replay shows excerpts and marks every omission. [The transcript](docs/demo.md) has every prompt, every message the agent wrote, and every tool call with its full input and output from that run. Paths are shortened, and the text a skill loads is a link to that file at the recorded revision. It shows one run of one agent, not how often agents behave this way.

## What is in the framework

| Part | What it does |
| --- | --- |
| Skills | **27**<!--count:skills--> procedures for the lifecycle, from intended purpose and classification to release and maintenance: **18**<!--count:skills-model--> the agent reaches for, **9**<!--count:skills-typed--> that wait for a person to type the command. Claude Code and Codex enforce that wait; it is not a permission. |
| Executable controls | The validator checks links, roles, content-bound approvals and release conditions. The change check holds commits that cite no approved change request and, when asked to, changes to records outside the request's declared scope. |
| Evidence | Coverage reports, CSV exports, impact analyses, audit-trail bundles and read-only snapshots of records kept in Jira, including Design Control for Jira, or in Notion. |
| Human decision boundaries | Typed gates, approvals bound to the content a person saw, and risk acceptance and release left to named people. |

Records live as markdown files in git. Scope: EU and US rules, for software teams at medical device and SaMD manufacturers that already have a QMS and a QA/RA owner, and for software around devices that is not itself a device. The framework supports design control work. It does not make you compliant, it is not a QMS, and nothing here is legal or regulatory advice.

> [!IMPORTANT]
> **Independent regulatory review remains pending.** A non-prerelease package version does not complete human review of individual skills or validate your intended use. Check regulatory statements against their cited sources before relying on them.

## Where it stands

- **Every skill is a draft.** The [regulatory review register](docs/assurance/regulatory-review.md) lists the priority statements. Each has an author review at one revision, recorded as not independent; none has an independent review yet. The [review pack](spec/review-pack.md) gathers those statements and their sources for one revision and turns the reviewer's worksheet into review declarations; it decides nothing itself.
- **Structural tests are not behaviour tests.** The test suite shows that the records, tools and documented commands behave as described. It does not show that an agent follows the procedures. [Behaviour scenarios](spec/behaviour.md) run an agent against fixed tasks in a sandbox and record what it did; a result holds for that scenario, agent and version only.
- **Release at class A, B and C is held.** The markdown backend cannot authenticate the signing system the repository's A/B/C policy requires, so `validate.py records --release` holds verification acceptance with `RDS425` even when every declaration is complete. Class `none` is not held by this rule.
- **Jira results are host declarations.** A Test Execution read from Jira has outcome `unknown` unless a [`test_results` mapping](spec/hosts.md#test-execution-outcomes) reads a Jira field or Xray Cloud. A mapped result is what the host declares, not human-signed verification, and it never clears the release hold.

## Get started

Before you adopt it you need approval under your QMS to use an AI agent on the product, a person who owns QA/RA decisions, and a pinned version. The [guide](docs/guide.md) covers each of these, how the parts fit together and what each check does and does not establish.

### Check a Jira or Notion snapshot

**Already have a snapshot?** [Check links, change requests, history limits and impact](docs/guide.md#check-a-snapshot). No agent, skills or Markdown records needed. The reports describe the records you could read. They do not approve work or clear a release.

### Start small

Run `/setup`. It stops without QMS approval to use an AI agent. Then use `traceability` on existing records and `/approve` to sign off. This is an order of adoption, not a separate mode. A change still needs `/intake` and the lifecycle skills. The rules are the same.

The validator warns until `/intake` decides the safety class. Release needs a decided class and verification. At class A, B and C, the markdown backend holds release regardless (`RDS425`). See **Release at class A, B and C is held** under [Where it stands](#where-it-stands).

### Install

Pin a tag: clone it, then install from the clone.

```bash
git clone --branch v0.5.2 --depth 1 https://github.com/miguelangeloazevedo/regulated-dev-skills ~/rds
```

<details open>
<summary><b>Claude Code (recommended: the validator updates with the skills)</b></summary>

```bash
claude plugin marketplace add ~/rds
claude plugin install regulated-dev-skills
```

Or in one step, from the same tag (Claude Code 2.1.275 or later):

```bash
claude plugin install regulated-dev-skills --marketplace miguelangeloazevedo/regulated-dev-skills#v0.5.2
```

</details>

<details>
<summary><b>Codex</b></summary>

```bash
codex plugin marketplace add ~/rds
codex plugin add regulated-dev-skills@regulated-dev-skills
```

Typed commands carry `agents/openai.yaml` with `allow_implicit_invocation: false`, so Codex leaves them out of the agent's automatic choices; invoke them yourself.

</details>

<details>
<summary><b>Any other agent (Copilot, Cursor, Gemini, ...)</b></summary>

```bash
npx skills@1.7.2 add ~/rds   # skills.sh CLI, the version tested; it asks which agent to install for
```

Copies editable files into your project. Take `setup`: it carries the validator. To update, clone the new tag and re-run.

</details>

<details>
<summary><b>By hand</b></summary>

Copy the folders under `~/rds/skills/<group>/` into your agent's skills directory (for example `.claude/skills/`, `.agents/skills/` for Codex, or the directory your agent's documentation names). Each skill is one folder with a `SKILL.md`; rules-only agents can load the `SKILL.md` text as a rule.

**By hand:** [Choose folders by task](docs/guide.md#choose-folders-by-task). Copy each whole folder, including its references and scripts.

</details>

### Then, in your agent

**`/setup`**, once per repository. It asks four questions (record backend, evidence level, roles, where records live), copies the validator into `tools/rds/`, and adds a block like this to `AGENTS.md` or `CLAUDE.md`:

```yaml
rds_version: 1
backend: standalone        # where records live
evidence_level: 1          # 0 files in git, 1 host-enforced review, 2 signed approvals, 3 validated record system
roles_file: quality/roles.yml
artefacts_dir: quality
jurisdictions: [eu, us]
# safety_class is absent until a person decides it through /intake: then A, B, C, none, or a map per system
```

**`/intake`** works out what each module is before any work starts: a device, not a device, part of someone else's device, or not decided yet. For device software it then proposes the risk class, the IEC 62304 software safety class and the rules that apply (EU MDR, FDA, AI Act, cybersecurity, usability). Every answer comes with its rule path; a person decides and records it with `/approve`. Nothing is classified by default.

After that the agent reaches for the lifecycle skills as the work calls for them. **Typed** skills are the ones only a person starts: the six gates (`/setup`, `/intake`, `/approve`, `/release`, `/impact`, `/status`) and three of the existing-code skills (`/design-inputs-from-code`, `/hazards-from-code`, `/soup-from-code`). Claude Code and Codex keep them out of the agent's automatic choices; other agents may not, so each one also states that it must not run unprompted. None of this stops an agent from editing the files a typed skill would edit.

Start from an example to see the output: a [class A structural example](examples/minimal-release/README.md) with complete fictional declarations but held release authorisation, the [class B example](examples/infusion-rate-check/README.md) from the replay, and a [non-device example](examples/desk-break-reminder/README.md) whose release check passes on structure because its class is `none`. None provides real signatures or product-release authority. [Your first change](examples/minimal-release/FIRST-CHANGE.md) is a guided exercise on the class A example, and [FLOWS.md](FLOWS.md) maps every skill.

## Reference

### The lifecycle

Plan, needs, requirements, specifications, units, validation, review, problems, maintenance, at the depth the safety class or the plan asks for.

- **[development-plan](docs/lifecycle/development-plan.md)** (model): Writes the software development plan the rest of the chain runs on: stages, reviews, verification and validation activities, responsibilities, the risk management plan, and the configuration management plan. [Skill](skills/lifecycle/development-plan/SKILL.md)
- **[user-needs](docs/lifecycle/user-needs.md)** (model): Writes the user needs the design answers to: who must be able to do what, and why, within the intended purpose `intake` fixed. [Skill](skills/lifecycle/user-needs/SKILL.md)
- **[requirements](docs/lifecycle/requirements.md)** (model): Derives system requirements from user needs and software requirements from system requirements, with risk controls folded in. [Skill](skills/lifecycle/requirements/SKILL.md)
- **[specifications](docs/lifecycle/specifications.md)** (model): Says how each software requirement is built, at the depth the safety class asks for: architecture and software items for class B and C, detailed design per unit for class C. [Skill](skills/lifecycle/specifications/SKILL.md)
- **[implement](docs/lifecycle/implement.md)** (model): Builds one software unit from its specification and hands it to unit verification. [Skill](skills/lifecycle/implement/SKILL.md)
- **[unit-verification](docs/lifecycle/unit-verification.md)** (model): Verifies each software unit against acceptance criteria derived from its specification, test-first, by the methods the class asks for. [Skill](skills/lifecycle/unit-verification/SKILL.md)
- **[validation](docs/lifecycle/validation.md)** (model): Validates that the finished product meets its user needs and intended use (ISO 13485 7.3.7) by the method each need calls for: summative usability results, simulated use, clinical data through the clinical evaluation, or analysis. [Skill](skills/lifecycle/validation/SKILL.md)
- **[design-review](docs/lifecycle/design-review.md)** (model): Prepares and records a design review at a stage the plan names: what was read, by whom, what was found, and whether the design can meet its requirements. [Skill](skills/lifecycle/design-review/SKILL.md)
- **[problem-resolution](docs/lifecycle/problem-resolution.md)** (model): Takes a problem from report to verified fix: records it, builds a loop that reproduces it, assesses its safety relevance, raises a change request, fixes it, and checks the fix. [Skill](skills/lifecycle/problem-resolution/SKILL.md)
- **[maintenance](docs/lifecycle/maintenance.md)** (model): Keeps released software safe: plans maintenance, takes in feedback and complaints, monitors SOUP, sends problems through `problem-resolution` and changes through the chain, and feeds post-market surveillance. [Skill](skills/lifecycle/maintenance/SKILL.md)
- **[usability](docs/lifecycle/usability.md)** (model): Runs the usability engineering process of IEC 62366-1 from the start of development: use specification, safety-related user interface characteristics, hazard-related use scenarios, user interface specification, formative evaluation during design and summative evaluation at the end. [Skill](skills/lifecycle/usability/SKILL.md)

### Regulated

These run alongside every step.

- **[traceability](docs/regulated/traceability.md)** (model): Keeps the chain from user need to verification intact and measured. [Skill](skills/regulated/traceability/SKILL.md)
- **[risk](docs/regulated/risk.md)** (model): Supports the risk management process by drafting hazards, risk estimates, controls and residual risk evaluations. [Skill](skills/regulated/risk/SKILL.md)
- **[security-diligence](docs/regulated/security-diligence.md)** (model): Security work built into the development process: a threat model that follows the architecture, analysis of dependencies and code, a decision on every open finding, and a correction loop back to build. [Skill](skills/regulated/security-diligence/SKILL.md)
- **[verify](docs/regulated/verify.md)** (model): Runs integration and system testing on the exact revision and keeps verification apart from validation. [Skill](skills/regulated/verify/SKILL.md)
- **[package](docs/regulated/package.md)** (model): Builds the design and development file index from approved records and verification results, not from memory. [Skill](skills/regulated/package/SKILL.md)
- **[configuration-management](docs/regulated/configuration-management.md)** (model): Keeps the software and everything that builds it identified, changed only through approved change requests, and recoverable as baselines. [Skill](skills/regulated/configuration-management/SKILL.md)

### Gates

Typed commands: a person decides and starts them.

- **[setup](docs/gates/setup.md)** (typed): Writes the project block and the few files the other skills need. [Skill](skills/gates/setup/SKILL.md)
- **[intake](docs/gates/intake.md)** (typed): Works out what the software is before any work starts: a medical device or not, a part of someone else's device or not, and if it is a device, its risk class, its software safety class and the rules that apply. [Skill](skills/gates/intake/SKILL.md)
- **[approve](docs/gates/approve.md)** (typed): Binds a person's approval to the exact content they saw. [Skill](skills/gates/approve/SKILL.md)
- **[release](docs/gates/release.md)** (typed): Checks that the software release activities are done, then records the decision of the person who authorises release. [Skill](skills/gates/release/SKILL.md)
- **[impact](docs/gates/impact.md)** (typed): Prices a change before you commit to it. [Skill](skills/gates/impact/SKILL.md)
- **[status](docs/gates/status.md)** (typed): Reads the project and reports where it stands, from files, not from the conversation. [Skill](skills/gates/status/SKILL.md)

### Existing code

Reverse-engineer candidate records from a codebase that has none, then assess the gaps.

- **[design-inputs-from-code](docs/extraction/design-inputs-from-code.md)** (typed): Reads existing code and proposes design input candidates for a human to accept. [Skill](skills/extraction/design-inputs-from-code/SKILL.md)
- **[hazards-from-code](docs/extraction/hazards-from-code.md)** (typed): Finds places where code can affect a person's care and proposes hazard candidates. [Skill](skills/extraction/hazards-from-code/SKILL.md)
- **[soup-from-code](docs/extraction/soup-from-code.md)** (typed): Inventories the software the product depends on but did not develop under its own lifecycle: third-party components and previously developed software without adequate records, which is what IEC 62304 calls SOUP. [Skill](skills/extraction/soup-from-code/SKILL.md)
- **[gap-assessment](docs/extraction/gap-assessment.md)** (model): Assesses existing software against the chain. [Skill](skills/extraction/gap-assessment/SKILL.md)

## Status

Current tagged version: **[v0.5.2](https://github.com/miguelangeloazevedo/regulated-dev-skills/tree/v0.5.2)**. Install the pinned tag above.

Every skill remains `status: draft` until a named person reviews it. The test suite (`tests/`) runs in CI with the three examples and executes the first-change walkthrough's commands, checking its expected stale-approval warnings and release blockers; a separate CI job tests the MCP server. These checks establish structure and documented command behaviour, not regulatory correctness or product verification.

`--report` prints the trace and coverage as a JSON object, followed by the diagnostics and the summary lines; take the object for import into another system. Regulatory content cites standards, law and official guidance by article or clause, never reproduces standard text, and carries an `as_of` date; checking a citation needs no private service. Changes: [CHANGELOG.md](CHANGELOG.md).

## Author

Miguel Azevedo. [azevedo.bio](https://azevedo.bio)

## Licence

[Apache-2.0](LICENSE).
