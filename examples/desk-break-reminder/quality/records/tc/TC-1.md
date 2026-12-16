---
id: TC-1
type: tc
title: System test of the reminder schedule
status: approved
authored_by: bob
verifies: [SYS-1, SW-1]
as_of: 2026-12-16
approval:
  by: carol
  role: engineering
  on: 2026-12-16
  revision: 047dd9147cc135c2e0501eab07a77a564c2b1d380f03363a0704fb70ad55d06e
  ref: example
---

## Procedure
On a test phone, set the interval to 45 minutes and the hours to 09:00 to 17:00, advance the clock through a working day, and record each reminder. Repeat, changing the end time to 12:00 at 10:00.

## Expected result
First run: reminders from 09:45 every 45 minutes, the last at 16:30. Second run: after the change, reminders at 10:30, 11:15 and 12:00 and none later.
