<!-- docs page for skills/gates/impact/SKILL.md -->

## What it does

Prices a change before you commit to it. Counts come from the link graph, never from memory, and effort is a range with a stated confidence.

Typed commands provide invocation control, not an operating-system permission boundary. An instruction or editable approval field does not establish host-enforced authority.

## When to reach for it

You invoke this yourself (`/impact` in Claude Code). Claude Code and Codex keep it out of the agent's automatic choices; on other hosts the skill tells the agent to stop and ask you to type the command. Price a change: blast radius from the links, effort as a range.

## Lifecycle handoff

Assess both design and safety paths, including distinct situation/harm contexts and shared controls. State if the graph tool does not supply a complete transitive walk, or records are filtered/unreadable; use a measured export/tool or mark traversal and counts partial, never invent ring counts. Revisit control effectiveness, usability and security assumptions as well as literal hash staleness.

## Rings

Impact walks the link graph ring by ring: requirements, specifications, tests, documents, baseline. Each ring has a count the validator or the impact tool produced. The **blast radius** is the set of records whose approvals would go stale, plus any permanent item the change touches. For released software, impact also drafts the regulatory question: notified body, new 510(k), or inside a change control plan. A person answers it.

## It's working if

- The numbers in the note match `validate.py records --report` or `rds_impact.py analyse`.
- Effort is a range with written assumptions.

## Where it fits

Role: standalone. Neighbours: [`traceability`](../regulated/traceability.md), because it owns the links impact walks; [`intake`](../gates/intake.md), because a change that fires a reclassification trigger goes back there. For the whole map, see [FLOWS.md](../../FLOWS.md).
