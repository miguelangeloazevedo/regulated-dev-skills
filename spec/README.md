# Shared-core specification

Status: draft 0.1, experimental. This is the contract every skill, adapter, validator rule and eval relies on. Change it here first, then propagate.

| File | What it fixes |
| --- | --- |
| [skill-format.md](skill-format.md) | The three layers, frontmatter, the two description grammars, the body contract, the restricted YAML subset |
| [docs-page.md](docs-page.md) | The human-facing page every skill carries |
| [project-block.md](project-block.md) | The block `setup` writes into `AGENTS.md` or `CLAUDE.md` |
| [records.md](records.md) | Record types, identifiers, links, statuses, claim types, blocked criteria |
| [reports.md](reports.md) | Structural coverage profiles, graph inputs and CSV exports |
| [test-code.md](test-code.md) | Opt-in static references from test code to records |
| [approval.md](approval.md) | Approval by reference plus content binding, roles file, evidence levels 0 to 3, timeouts |
| [verification.md](verification.md) | Independent verification as a declared property of the verifier |
| [changes.md](changes.md) | One change, one folder |
| [change-control.md](change-control.md) | Recorded change request approval and scope, structural impact analysis and impact notes |
| [backends.md](backends.md) | The action contract and what each backend can and cannot give you |
| [hosts.md](hosts.md) | Jira, Notion and GitHub reads, document registers, snapshots and gated draft fields |
| [audit-trail.md](audit-trail.md) | Audit-trail checks, evidence bundles and human review records |
| [mcp.md](mcp.md) | Opt-in MCP tools, prompts, resources and write boundaries |
| [extraction.md](extraction.md) | Stable identity and reconcile rules for the reverse-engineering skills |
| [review-pack.md](review-pack.md) | Revision-bound material and worksheets for human regulatory review |
| [behaviour.md](behaviour.md) | Agent behaviour scenarios, scoring, isolation and limits |

Vocabulary, once, so the other files can stay short:

- **Skill**: a folder with a `SKILL.md`.
- **Record**: one markdown file describing one item in the traceability chain.
- **Gate**: a point where a human decides. Gates are typed commands, never fired by the agent.
- **Revision hash**: the content hash a record is approved against.
- **Evidence level**: 0 to 3, declared by the project, never claimed beyond what it proves.
