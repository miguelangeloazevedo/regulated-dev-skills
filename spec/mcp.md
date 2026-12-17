# Model Context Protocol server

The optional stdio server uses the official MCP Python SDK 2.3.0 and requires Python 3.10 or later. Its dependency lock contains exact versions and hashes. The core command-line tools do not require the SDK. Registration is explicit; see the [README](../README.md#mcp-server).

## What the server offers

| Tool | Sources | Outputs |
| --- | --- | --- |
| `validate_repo` | Repository checkout | Validation diagnostics |
| `validate_records` | Standalone records, optional roles and project files, and an optional Git revision for release mode | Validation diagnostics and coverage in `report` or `release` mode; optional record and link CSV files (`csv`, `csv_links`, `csv_excel`) |
| `record_hash` | Local record file | Revision hash |
| `trace_report` | Standalone records (optional roles and project files) or a normalised snapshot; optional test source tree | Trace report with optional static test references, and optional record and link CSV files |
| `scan_test_code` | Test source tree and standalone records (optional roles and project files) or a normalised snapshot | Static test reference report and optional CSV file |
| `check_change_request` | Exactly one of standalone records (optional roles and project files), a normalised snapshot or a live Jira mapping; exactly one change set: explicit `cr` IDs, a `git_range` with local `repo`, or a positive `pull_request` number with `github_repository` (`OWNER/NAME`). `require_scope` needs standalone records and a local Git range. | Change request findings and optional CSV file |
| `impact_analyse` | Standalone records or a normalised snapshot; changed record IDs, a change request or a local Git range; optional code map and test source tree | Impact report, note Markdown and analysis fingerprint; optional `csv` file (`csv_excel` requires `csv`) |
| `impact_write` | Same analysis sources as `impact_analyse`; explicit file, Jira, Notion or GitHub target, with a mapping for field writes | Preview and confirmation fingerprint, or a confirmed local note, host comment or draft field update |
| `audit_check` | Local Git, standalone records, a live GitHub pull request (`github_pr` as `OWNER/REPO#NUMBER`), a Jira snapshot or live Jira mapping, and/or a Notion snapshot; alternatively a captured bundle | Audit findings and optional CSV file |
| `audit_verify` | Captured bundle; optionally its preceding bundle chain or a fresh read of audit sources (`against_live` with explicit or captured selectors) | Integrity, chain or source-comparison findings |
| `review_event_sequence` | Local JSON or JSONL audit events and an object ID | Event structure and ordering findings |
| `audit_capture` | Local Git, standalone records, a live GitHub pull request, a Jira snapshot or live Jira mapping, and/or a Notion snapshot; optional previous bundle | Manifest-bound local evidence bundle and digest |
| `audit_review_record` | Verified audit bundle | New blank local review form |
| `assurance_validate` | Repository checkout with assurance declarations | Structural validation report |
| `jira_discover` | Live Jira, optionally filtered by mapping or project keys | Visible configuration report |
| `jira_check_mapping` | Jira mapping and live Jira configuration | Mapping coverage and gaps |
| `jira_snapshot` | Jira mapping and live Jira, with optional events | Normalised snapshot and manifest files |
| `jira_check_register` | Jira mapping and live register, optionally with local baselines | Register report and optional CSV file |
| `notion_check_mapping` | Notion mapping and live Notion configuration | Mapping coverage and gaps |
| `notion_snapshot` | Notion mapping and live Notion | Normalised snapshot and manifest files |
| `notion_page_activity` | Live Notion page | Visible activity metadata |
| `notion_page_fingerprint` | Live Notion page, with optional expected last edit | Content fingerprint |
| `notion_check_register` | Notion mapping and live register, optionally with local baselines | Register report and optional CSV file |
| `notion_baseline` | Live Notion page and document revision identifiers | New local page baseline file and fingerprint |
| `github_materialise` | Live GitHub repository tree, optional ref and path filters | Local directory of selected regular files and a materialisation report |
| `github_issue_snapshot` | Live labelled GitHub issues | Normalised issue snapshot file |
| `github_pr_history` | Live GitHub pull request | Visible timeline, source coverage and audit findings |
| `check_document_register` | Live Jira or Notion register, corresponding mapping and local baseline folder | Register comparison report and optional CSV file |

A Git branch selector requires a local repository, and a roles file requires standalone records. Audit source selection does not permit a Jira snapshot and live Jira mapping together. `audit_verify` does not combine chain and fresh-source verification. Baselines and normalised snapshots alone do not contain the live register rows needed for a register check.

Every skill is available as a named prompt. The prompt uses the skill description and body; when the frontmatter has an argument hint, the prompt exposes an optional `arguments` string with that hint. Repository specifications and host presets are read-only resources at `rds://spec/<file>` and `rds://presets/<host>/<name>` (including file extensions). These resources come from the server checkout, independently of project roots.

## Local roots and credentials

Pass one or more `--root DIR` arguments. Use absolute paths in tool requests; relative paths resolve from the server's working directory. Every tool path, including output paths, captured selectors used for fresh audit reads, and a `file:` impact target, must resolve inside a configured root. A client that advertises roots can only narrow that set. An empty advertised list permits no project paths. Input directory trees are checked for escaping symlinks, and nested directory symlinks are refused. Use trusted checkouts and avoid concurrent edits to their paths. Confinement is a path policy, not an operating-system sandbox for Git or the server process.

No tool takes credentials as arguments. Jira uses `RDS_JIRA_SITE` and either `RDS_JIRA_EMAIL` plus `RDS_JIRA_API_TOKEN`, or `RDS_JIRA_BEARER` plus `RDS_JIRA_CLOUD_ID`; Notion uses `RDS_NOTION_TOKEN`. GitHub uses the environment and authentication available to `gh`. Provide the least host access needed and omit host credentials for local-only use. See [host operations](hosts.md) for scopes and limitations.

## Writes

`impact_write` defaults to a dry run. The preview includes the destination, exact body and a fingerprint that is distinct from the analysis fingerprint returned by `impact_analyse`. Apply by resending the same inputs with `write: true` and the preview fingerprint. A missing, changed or mismatched preview fingerprint cannot authorise a write. File and comment targets are append-only and do not append an identical note twice. The explicit `jira-fields:` and `notion-fields:` targets require a mapping and retain the draft-only field restrictions in [change control](change-control.md) and [host operations](hosts.md).

MCP clients should request user consent before any write. CSV export, snapshots, materialisation, evidence bundles, baselines and review forms write locally when requested. CSV, baseline and review outputs refuse overwrite. Record and link CSV exports require distinct paths. CSV output goes to a file, not to protocol stdout. A local form does not record a reviewer decision.

## Evidence limits

The server adds no authority or capability beyond the tools it exposes. It does not execute scanned tests, approve records, authenticate recorded identities, authorise release, or turn a partial host read into a complete one. GitHub assurance preflight remains a trusted CI operation, not an MCP tool. Fresh audit reads compare observed evidence at the requested scope; they do not prove history is complete. See [audit trail](audit-trail.md) for what bundle integrity can establish.
