---
name: approve
description: "Record a human approval against the exact revision of a record."
disable-model-invocation: true
argument-hint: "<record-id ...>"
metadata:
  group: gates
  invocation: typed
  role: "gate"
  leading_word: "revision hash"
  neighbours: [release, traceability]
  status: draft
  reviewed_by: "models only (Gemini, GPT, Grok, Mistral, Muse); no person"
  reviewed_on: none
  as_of: 2026-10-22
  sources: ["ISO 13485:2016 7.3.5"]
---

# Approve

Binds a person's approval to the exact content they saw. An agent may draft an approval; only the person typing the command records it.

Typed commands provide invocation control, not an operating-system permission boundary. An instruction or editable approval field does not establish host-enforced authority.

Run this only when a person types `/approve`. If you reached this skill on your own, stop and ask the user to type the command.

## Reads

The target records, the roles file, the project block.

## Process

1. Show the user each record's exact content and revision hash. Show the diff from the last approved revision, if any. *Done when:* The user has seen the content and hash, and the approver has seen any changes.
2. Check the role is allowed for the record type. Check the approver is not the author. Without typed-command enforcement, use evidence level 1 or above. At that level, require independent host reviewer approval of the change carrying the approval. Do not rely on this skill alone to stop self-approval. *Done when:* Both checks pass or the refusal is stated, and either the project's evidence level is at least 1 when typed commands are not enforced or the risk is recorded.
3. Check approval capability for this record type and gate. Verify authorised independent identity and authority. Verify exact reviewed content and dependency revisions. Check the evidence properties required by the declared level. For host enforcement, require a current authorised host decision bound to the exact content. Use the supported trusted preflight where applicable. Never accept agent-authored facts or local human-admin credentials as an isolation boundary. If the host decision is unavailable, hold that authorisation claim. *Done when:* The gate stays held unless identity, authority, reviewed content, dependency revisions and limitations are established outside editable approval fields, and any host-enforced claim is bound to the exact content by a current authorised host decision.
4. Name any `BLOCKED` criterion of type content or scope. Stop if one remains. If any `CLS` source's re-check date has passed, refuse and request a source re-check first. The validator checks `recheck_by`, the earliest re-check date in the frontmatter. Before the human decision, show source evidence and limits behind linked claims. An FMEA row is not risk acceptance. A linked case is not executed verification. An implementation check alone may not establish effectiveness. Do not close gaps by replacing hashes or approval fields. *Done when:* Approval stops for any remaining `BLOCKED` content or scope criterion or overdue `CLS` source, and the approver sees evidence gaps and dependencies, not just the hash.
5. For controlled documents, approved is not automatically effective. Identify the exact revision, authorised effective date or conditions, and actual issue evidence under the document procedure. Do not treat product release as issue of every supporting document. Confirm current versions at required points of use. Control obsolete copies through the responsible issuer. Unknown distribution or effectiveness remains a gap, not a new standalone status. *Done when:* Document issue applicability and pending effective-use or distribution conditions are explicit and human-owned.
6. Ask for the host reference: pull request, transition, signed tag or record-system signature. If the evidence level needs a signature and none exists, say what the level then proves. *Done when:* The reference is recorded or the gap is stated.
7. Write the approval block and set the status. For `CLS`, copy `jurisdictions`, `standards` and `safety_class` from the approved record to the project block in the same change as the approval. Echo those values. Run the validator. List dependants with stale approvals. *Done when:* The validator passes, stale dependants are listed, and the project block matches the approved `CLS` record where applicable.
8. At evidence level 1 and above, read back the host approval by reference after writing. On GitHub, for example, use `gh pr view <number> --json reviews,mergedAt,headRefOid`. Elsewhere, use the host API or command line. Confirm approver, date and revision match. If the host approval round and workflow status are separate, reconcile round, decision, transition result and actual status. A failed transition or mismatched content is unresolved, not a completed approval. A status label or approver field alone is insufficient. At level 0, say there is no host record to read back. *Done when:* Read-back matches and the written decision agrees with actual host state, or level 0 is stated, or the mismatch is reported and status is unchanged.

## Lessons from practice

- Approval is of a change, not of a document. Show the delta.
- Any action that cannot be undone shows what it will touch, names the target, and waits for a confirmation that repeats the count.
- A status asserted from what was intended is not a status. Read it back from the system that holds it.

## Anti-patterns and their tells

| Anti-pattern | The tell |
| --- | --- |
| Rubber stamp | Approvals land minutes apart on records nobody opened. |
| Adopted done | A host status meaning finished is reused as approved, so every board counts approved work as closed. |

## Refuses

- Recording an approval for someone else. *Instead:* Draft it and tell them to run `/approve`.
- Approving content the user has not seen. *Instead:* Show it first.
- Approving your own authored record. *Instead:* Name the role that may approve it.
- Approving a set of records in one step without listing each id, title and hash. *Instead:* List every record with its hash and ask for one confirmation that names the count.

## Writes

The `approval` block and `status` on each record.

## Done when

- Each approval names its approver, role, date, revision and reference.
- The validator reports no hash mismatch for the approved records.

## See also

- `release`, because it refuses a baseline whose approvals are stale or missing. It is typed-only: tell the user to run `/release`.
- `traceability`, because it lists the dependants an approval makes stale. Load the `traceability` skill when that applies: its `SKILL.md` sits in the same skills directory as this one.
