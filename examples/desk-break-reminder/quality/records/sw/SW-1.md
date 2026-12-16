---
id: SW-1
type: sw
title: Schedule reminders from the user's settings
status: approved
authored_by: bob
derives_from: [SYS-1]
as_of: 2026-12-16
approval:
  by: carol
  role: engineering
  on: 2026-12-16
  revision: 3ed33fc47ca916f61d2bc945a2956b12dd0fe14347bee869d83ec20880f4966d
  ref: example
---

## Statement
The software shall compute the day's reminder times from the interval, start time and end time in the user's settings, schedule none after the end time, and replace the rest of the day's schedule when a setting changes.

## Rationale
A settings change during the day must take effect without a restart.

## Acceptance criteria
1. Interval 45 minutes, 09:00 to 17:00: reminders at 09:45, then every 45 minutes, the last at 16:30.
2. Changing the end time to 12:00 at 10:00 leaves reminders at 10:30, 11:15 and 12:00 only.
