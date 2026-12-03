<!-- docs page for skills/extraction/hazards-from-code/SKILL.md -->

## What it does

Finds places where code can affect a person's care and proposes hazard candidates. Hazard analysis needs clinical context this skill does not have, so the output is input to a human-led session, never a result.

Typed commands provide invocation control, not an operating-system permission boundary. An instruction or editable approval field does not establish host-enforced authority.

## When to reach for it

You invoke this yourself (`/hazards-from-code` in Claude Code). Claude Code and Codex keep it out of the agent's automatic choices; on other hosts the skill tells the agent to stop and ask you to type the command. Propose hazard candidates from an existing codebase.

## Prerequisites

An intended use statement, or an explicit note that the scan is unscoped.

## Lifecycle handoff

Hand candidates to the broader `risk` analysis, which also covers normal operation, use-related paths and external/lifecycle conditions not visible in code. Preserve distinct situation/harm paths; a code failure-mode inventory or FMEA is not a complete risk file.

## Where software reaches a person

The scan looks where output reaches a care decision, a device actuator or a stored clinical record, and where fallback behaviour is decided. It proposes **hazard candidates** as sequences of events, never as conclusions.

## It's working if

- The output starts with a framing statement and a coverage section.
- No candidate carries a severity a person did not assign.

## Where it fits

Role: chain step. Neighbours: [`risk`](../regulated/risk.md), because it takes the candidates into the risk process; [`intake`](../gates/intake.md), because it fixes the intended use the scan is scoped to. For the whole map, see [FLOWS.md](../../FLOWS.md).
