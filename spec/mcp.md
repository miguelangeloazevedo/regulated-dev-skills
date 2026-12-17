# Model Context Protocol server

The optional stdio server uses the official MCP Python SDK 2.3.0 and requires Python 3.10 or later. Its dependency lock contains exact versions and hashes. The core command-line tools do not require the SDK. Registration is explicit; see the [README](../README.md#mcp-server).

## What the server offers

| Area | Tools |
| --- | --- |
| Standalone records and trace | `validate_repo`, `validate_records` (`report` or `release`), `record_hash`, `trace_report`, `scan_test_code` |
| Change control | `check_change_request` (record IDs or local Git range), `impact_analyse`, `impact_write` |
| Audit and assurance | `audit_check`, `audit_verify`, `review_event_sequence`, `audit_capture`, `audit_review_record`, `assurance_validate` |
| Jira | `jira_discover`, `jira_check_mapping`, `jira_snapshot`, `jira_check_register` |
| Notion | `notion_check_mapping`, `notion_snapshot`, `notion_page_activity`, `notion_page_fingerprint`, `notion_check_register`, `notion_baseline` |
| GitHub | `github_materialise` (tree and selected files), `github_issue_snapshot`, `github_pr_history` |
| Document register | `check_document_register` compares a live Jira or Notion register to a local baseline folder. Baselines and normalised snapshots alone do not contain the live register rows needed for a check. |

Every skill is available as a named prompt. The prompt uses the skill description and body; when the frontmatter has an argument hint, the prompt exposes an optional `arguments` string with that hint. Repository specifications and host presets are read-only resources at `rds://spec/<file>` and `rds://presets/<host>/<name>` (including file extensions). These resources come from the server checkout, independently of project roots.

## Local roots and credentials

Pass one or more `--root DIR` arguments. Use absolute paths in tool requests; relative paths resolve from the server's working directory. Every tool path, including output paths and a `file:` impact target, must resolve inside a configured root. A client that advertises roots can only narrow that set. An empty advertised list permits no project paths. Input directory trees are checked for escaping symlinks, and nested directory symlinks are refused. Use trusted checkouts and avoid concurrent edits to their paths. Confinement is a path policy, not an operating-system sandbox for Git or the server process.

No tool takes credentials as arguments. Jira uses `RDS_JIRA_SITE` and either `RDS_JIRA_EMAIL` plus `RDS_JIRA_API_TOKEN`, or `RDS_JIRA_BEARER` plus `RDS_JIRA_CLOUD_ID`; Notion uses `RDS_NOTION_TOKEN`. GitHub uses the environment and authentication available to `gh`. Provide the least host access needed and omit host credentials for local-only use. See [host operations](hosts.md) for scopes and limitations.

## Writes

`impact_write` defaults to a dry run. The preview includes the destination, exact body and a fingerprint that is distinct from the analysis fingerprint returned by `impact_analyse`. Apply by resending the same inputs with `write: true` and the preview fingerprint. A missing, changed or mismatched preview fingerprint cannot authorise a write. File and comment targets are append-only and do not append an identical note twice. The explicit `jira-fields:` and `notion-fields:` targets require a mapping and retain the draft-only field restrictions in [change control](change-control.md) and [host operations](hosts.md).

MCP clients should request user consent before any write. CSV export, snapshots, materialisation, evidence bundles, baselines and review forms write locally when requested. Baseline and review outputs refuse overwrite. A local form does not record a reviewer decision.

## Evidence limits

The server adds no authority or capability beyond the tools it exposes. It does not execute scanned tests, approve records, authenticate recorded identities, authorise release, or turn a partial host read into a complete one. GitHub assurance preflight remains a trusted CI operation, not an MCP tool. Audit verification here is local bundle or chain verification; it does not read captured selectors back against live hosts. See [audit trail](audit-trail.md) for what bundle integrity can establish.
