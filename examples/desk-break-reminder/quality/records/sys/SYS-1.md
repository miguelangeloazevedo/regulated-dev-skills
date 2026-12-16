---
id: SYS-1
type: sys
title: Remind at the chosen interval within working hours
status: approved
authored_by: bob
derives_from: [UN-1]
as_of: 2026-12-16
approval:
  by: alice
  role: qa_ra
  on: 2026-12-16
  revision: 41fa932ed8f9f942763346a62fc5c37c81e8bc3cbd988c5708906d86a3571f3a
  ref: example
---

## Statement
The system shall issue a break reminder at the interval the user chose, and only between the start and end of the working hours they set.

## Rationale
The interval and the hours are the user's choice; the app adds none of its own.

## Acceptance criteria
1. Reminders occur at the chosen interval from the start of working hours.
2. No reminder occurs after the end of working hours.
