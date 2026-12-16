---
id: PLAN-1
type: plan
title: Development plan, not a device
status: approved
authored_by: bob
as_of: 2026-12-16
approval:
  by: alice
  role: qa_ra
  on: 2026-12-16
  revision: 1cb873ddc6191ff64420e30be5c97414467aa984c1afd31ee3d9d92147d56e12
  ref: example
---

## Stages and reviews
One stage, then a review of the records before release. QA/RA (alice) accepted the depth on the qualification in CLS-1: a failure misses or mistimes a reminder and affects no diagnosis, treatment or medical decision. Kept: user need, system and software requirements, because the reminder timing is what users and the store listing rely on and a claim change must be traceable to what it touches. Left out: architecture and detailed design records, for one settings screen and one scheduler. A report or claim change that suggests a medical use goes back to `/intake`.

## Verification and validation
System test of each requirement, result recorded by the tester. No direct result signatures: the repository requires them only at class A, B and C. Validation: five office workers use the app for one working week.

## Risk management
No ISO 14971 file, as the software is not a device. Security risk is handled under the EU Cyber Resilience Act: carol handles vulnerabilities and alice owns Art 14 reporting.

## Configuration management
Git; the release baseline is a tagged commit; dependencies pinned in the lockfile. Store reviews and support tickets enter problem resolution.

## QMS boundary
- Document control: owner: alice, document control procedure
- CAPA and complaints: owner: alice, CAPA procedure
- Purchasing and supplier evaluation: owner: alice, purchasing procedure
- Product security and vulnerability reporting: owner: alice, product security procedure
