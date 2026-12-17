# Audit trail checks and evidence bundles

The audit tool reads evidence and raises review items. Applicability to development records depends on their regulated purpose. Grounding references: 21 CFR 11.10(e); FDA Data Integrity Q&A 2018; MHRA GxP data integrity 2018, 6.13; PIC/S PI 041-1, 9.6; EU GMP Annex 11, section 9; 2025 draft EU GMP Annex 11, section 12 (draft, not binding); WHO TRS 1033 Annex 4; ISO 13485, 4.2.4 and 4.2.5; IEC 62304, 8.2.4.

## Sources and coverage

| Source option | Evidence and limits |
| --- | --- |
| `--repo DIR [--branch NAME]` | A pinned tip of a local branch, with author, committer, original offsets, change messages and record revisions. First-parent diffs reconstruct the sequence of states visible on that branch. Reachability comparison covers all commits reachable from its tip. A shallow repository is incomplete. |
| `--records DIR [--roles FILE]` | Current standalone records and their declared dates and roles. A declaration is not a host timestamp or evidence of earlier revisions. A records directory inside the repository also selects the git history paths; otherwise the git defaults are `quality/records` and `records`. |
| `--github-pr OWNER/REPO#NUMBER` | Read-only `gh api` reads of the pull request, timeline, reviews and commits using existing `gh` authentication. Timeline coverage is checked against the PR and review reads. Unknown timeline events remain in the raw evidence. The commit signature verdict is excluded. |
| `--jira-snapshot PATH` or `--jira-mapping FILE` | A snapshot produced by `rds_jira snapshot --with-events`, or a read-only live snapshot under the given mapping. Changelog, statuses and comments are checked where available. Jira link-change coverage is not established by these reads. |
| `--notion-snapshot PATH` | Last-edit time and actor when available. Every selected history check is unassessable. |

Normalised events have `source`, `record`, `at` (UTC), `at_zone` (the original offset when known), `actor` (`id`, `name`, `kind`), `action`, `field`, `old`, `new`, `reason` and `host_id`. Actions are `create`, `modify`, `delete`, `transition`, `link`, `unlink`, `approve`, `sign`, `review`, `review_dismissed`, `force_push`, `base_change`, `merge`, `comment` and `comment_edit`. Missing information stays unknown. Host clock comparison requires a returned HTTP `Date` header and a corresponding local read time.

## Check and document the review

```sh
python3 tools/rds_audit.py check --repo . --records quality/records --json --csv findings.csv
python3 tools/rds_audit.py check --bundle evidence/capture-01 --checks exceptions --working-hours 07-19 --tz Europe/Brussels
python3 tools/rds_audit.py review-events supplied-events.json --object TR-0001
python3 tools/rds_audit.py review-record --bundle evidence/capture-01 --out review.md
```

`--checks` takes a comma-separated selection: `attribution`, `time`, `approval`, `preservation`, `change-control`, `reasons`, `exceptions`, `pull-requests`, `completeness`. Exceptions are off by default; request that group or supply working hours and an IANA time zone. Missing zone data is a usage error. The declared-date tolerance defaults to seven days; the Jira reason window defaults to 30 minutes. Use `--cr-pattern` to enable git change-request message checks, and JSON string arrays for `--automation-actors` and `--generic-reasons`. Generic reasons default to `wip`, `fix`, `update`, `typo` and `misc`.

Findings have severity `info`, `review` or `hold`. These indicate review priority, never an acceptance or compliance verdict. CSV has one row per finding with `code,severity,source,record,at,actor,action,field,detail`. `review-events` checks the supplied event list for a single object, required keys, known actions and monotonic time, not completeness. `review-record` creates a Markdown record of the captured checks and findings without overwriting an existing file. An independent reviewer records the disposition, rationale, name, role and date. Set the review frequency and follow-up for significant deviations under the adopting quality system.

## Capture, verify and compare

```sh
python3 tools/rds_audit.py capture --out evidence/capture-01 --repo . --records quality/records
python3 tools/rds_audit.py capture --out evidence/capture-02 --previous evidence/capture-01 --repo . --records quality/records
python3 tools/rds_audit.py verify evidence/capture-02 --chain
python3 tools/rds_audit.py verify evidence/capture-02 --against-live --repo . --records quality/records
```

Create the evidence parent directory first. Each capture creates a new directory containing `bundle.json` (source scope and selectors, read times, coverage, tool version, check report and previous link), canonical sorted `events.jsonl`, retained responses in `raw/` and `MANIFEST.sha256`. The bundle digest is the SHA-256 of `MANIFEST.sha256`. Chain verification checks the digest and bundle contents of each previous capture, stored beside the newer bundle, and stops at the first break. Anchor the latest digest somewhere the person controlling the bundle does not control alone, such as a release note or change request. The tool does not sign bundles or use a timestamp authority.

`--against-live` compares the overlapping evidence window for captured events no longer observed, events whose values now differ and commits no longer reachable from the captured branch. Omit source options to reuse the captured selectors, including the original branch. Do this only for trusted bundles; for others, supply explicit sources or verify offline. Different scopes or incomplete reads limit the comparison; an incomplete read is not proof of deletion. `check` and `capture` return 2 on incomplete reads or usage errors. `verify` and `review-events` return 1 for reported verification or event-list problems. A zero exit is not a review disposition.

## What the evidence does not establish

The tool does not make git, GitHub, Jira or Notion a compliant audit trail and cannot establish that the host captured every event or that authorised administrators could not change it. Bundle tamper evidence is only as strong as where the digest is kept. Record dates are declarations. Capture directories contain personal data, potentially including names and account IDs, and may contain sensitive record content. Apply the adopting organisation's access, retention and disposal rules to the complete bundle, including raw responses.
