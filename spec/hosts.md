# Host operations

The Jira Cloud and Notion export commands are read-only. Check the mapping against the host before exporting: a changed or ambiguous name is drift, not an instruction to repair the site. `setup` does not accept Jira, Qity or Notion as an authoring backend. The library write helpers are separate, explicitly gated operations; they never create records, add links or transition workflows.

## What the tests cover

The Jira and Notion readers and writers follow the public Jira Cloud REST and Notion API documentation. Their tests replay hand-built responses written from that documentation, including the comment and draft-field writes. Work-type names, field names, statuses and link texts in the presets, including the Design Control for Jira preset, describe a typical configuration and may differ on your site: run `check-mapping` against it before relying on a preset, preview every write, and confirm the result on the host.

## Jira Cloud

Set `RDS_JIRA_SITE` to the HTTPS tenant origin (no trailing slash). With basic authentication set `RDS_JIRA_EMAIL` and `RDS_JIRA_API_TOKEN`. With bearer authentication set `RDS_JIRA_BEARER` and `RDS_JIRA_CLOUD_ID`; the reader calls the corresponding cloud API gateway. Use a reader identity with access limited to the intended projects. Secrets are not mapping keys or CLI arguments.

```sh
python3 tools/rds_jira.py discover --site-env --project DC
python3 tools/rds_jira.py check-mapping mapping.json
python3 tools/rds_jira.py snapshot mapping.json --out export --with-events
```

`discover` accepts a mapping instead of `--project`; without either it lists site-wide fields and link types only. `check-mapping` shows resolved ids and diagnostics. Field ids can disambiguate duplicate field names on the target site. Work-type aliases are alternatives within each project; work types in scope that are not mapped or explicitly ignored are reported. Configured statuses and link directions are checked against the actual workflows and descriptions. The reader does not establish that the default `Approve` and `Reject` transitions are available to each user in each current state.

Mappings are JSON or the restricted YAML subset (use JSON for lists of maps). `extend` selects a built-in preset. Maps merge recursively, empty maps clear a default map and lists replace a default list. Use `projects` to constrain the read, and optionally `jql` to narrow that scope; if omitted, the reader queries the named projects ordered by key. Issues outside configured projects are not normalised. For example:

```json
{
  "format": "rds-host-mapping/1",
  "host": "jira",
  "extend": "design-control",
  "projects": ["DC"],
  "work_types": {"un": ["Stakeholder Need", "User Need"]}
}
```

- [Design Control for Jira](../presets/jira/design-control.json) maps needs, requirements, specifications, tests, executions and defects. `Type` distinguishes system and software requirements; unmapped levels remain `req`. `Category` identifies a risk control without inventing a second record. Both inward and outward link texts are checked. `stored_on` selects the local source end around which to normalise the relationship. When both ends are in the snapshot, both must agree or the edge is excluded. External references are scoped pointers, not verified evidence; their endpoints are not fetched. A Covered label and a specification Done status are host-defined metrics, not computed structural coverage, passing tests or proof of execution. Without a `test_results` mapping, a Test Execution has outcome `unknown`.
- [Engineering change](../presets/jira/engineering-change.json) maps change requests and their `affects` scope. Request approval requires compatible status and a recorded request transition. Implementation authorisation also requires compatible status and a recorded proposal transition. The three configured attendees fields are optional; if present, the observed actor is compared with the users visible in the current field, not a historical approver list. A missing field is a warning. Implementation tasks are not controlled records in this preset; their links remain external references from the change request.
- [Generic Jira](../presets/jira/generic.json) has no work-type defaults. Supply aliases, `statuses` (normalised state to host labels), `status_overrides` (per mapped work type), `content_fields` and `links` as applicable. A link rule names the `type`, `outward` and `inward` text plus the normalised kind `as` and the `stored_on` end.

Jira approval evidence has a ceiling of level 1: a recorded status transition, Jira's account attribution and time. Signatures, authority, independent review and binding to the precise approved revision are not verified. Content or observed link changes after approval mark that record stale. Link-change coverage in the changelog depends on the site and is not established by the reader. No observed change does not establish that no change took place. `--with-events` includes observed creation, changelog and comment events; omitting it still reads the changelog for approval and staleness. The Jira search API is eventually consistent; the snapshot is not a transactionally consistent view of the host.

### Test execution outcomes

Add `test_results` to a Jira mapping to opt in. The outcome map accepts exactly `pass`, `fail` and `blocked` and must have at least one entry. Host values match exactly.

```json
{"source": "field", "field": "Result", "map": {"Passed": "pass", "Failed": "fail"}}
```

This `test_results` value reads a named Jira field on each Test Execution. `check-mapping` resolves the field against the site's fields. The reader uses the plain value of a select, text or option field.

```json
{"source": "xray-cloud", "map": {"PASSED": "pass", "FAILED": "fail"}}
```

This value reads Xray Cloud runs by Jira execution issue id. Set `XRAY_CLIENT_ID` and `XRAY_CLIENT_SECRET` in the environment. `XRAY_BASE_URL` defaults to `https://xray.cloud.getxray.app`; set `XRAY_GRAPHQL_URL` to override the default endpoint at `{base}/api/v2/graphql`. `check-mapping` authenticates and runs a read query. Each run has an `<execution key>:<test key>` identity, links to its test, and carries the execution's Jira status, URL and stored links. A confirmed execution with no runs keeps its Jira record and `unknown` outcome. Failed reads leave gaps and do not stand in for an empty execution.

The snapshot's `source.test_results` identifies `jira-field` or `xray-cloud`. Result records carry `outcome_source` and the raw `host_outcome`. Results are declarations by the host, not human-signed verification or approval. With `test_results` set, the reader takes no approval from a Test Execution's Jira status. Results never clear the standalone release hold (`RDS425`).

## Notion

Set `RDS_NOTION_TOKEN` in the environment. The reader pins Notion API version `2026-12-01`. Configure one `data_source_id` or `database_id` per record type. When a database has anything other than one visible data source, specify `data_source_id`. Identifiers are API ids, not URLs.

```sh
python3 tools/rds_notion.py check-mapping mapping.json
python3 tools/rds_notion.py snapshot mapping.json --out export
```

[Generic Notion](../presets/notion/generic.json) defines the mapping format without source defaults. For example:

```json
{
  "extend": "generic",
  "record_types": {
    "sw": {
      "data_source_id": "00000000-0000-0000-0000-000000000003",
      "id_property": "Record",
      "title_property": "Name",
      "status_property": "State",
      "statuses": {"Draft": "draft"},
      "relations": {"Needs": "derives_from"},
      "content_fields": ["Detail", "Owner"]
    }
  }
}
```

The reader uses the page id if `id_property` is omitted. `check-mapping` retrieves each data-source schema and checks the named properties and types. Titles use `title` or `rich_text`; ids may also use `unique_id` or `number`; status uses `select` or `status`; links use `relation`. Content fields support those scalar and text types plus `people`, `date` and `url`. Only mapped properties, not page blocks, are read. Relations to pages in the export resolve to their record ids; others remain external references. Truncated relation lists are paged separately. An incomplete query status is a gap even if subsequent pages succeed.

Notion approval evidence has a ceiling of level 0. Status is a label, not evidence of approval. The page's last editor and edit time do not provide edit history. The reader does not derive approval, change events or staleness from them.

## Notion page activity and content fingerprints

```sh
python3 tools/rds_notion.py page-activity PAGE_ID
python3 tools/rds_notion.py fingerprint PAGE_ID
```

Page activity reports the creation and last-edit times, the corresponding user references and the archived and in-trash flags. It is not a history and does not authenticate the user references.

The fingerprint is SHA-256 over compact canonical UTF-8 JSON. Each block contributes its type, plain text and ordered children. Table row cells retain their boundaries; captions, child titles and equations contribute their visible text. IDs, annotations, link destinations, attachment bytes, page properties and timestamps are excluded. The read does not follow linked content. The first block level counts as depth 1. The reader requests 100 children per page with opaque cursors and refuses a hash for missing or inconsistent pagination, repeated cursors or block ids, unsupported blocks, more than eight levels, more than 5,000 blocks, or more than 50 response pages for any parent. A changed page `last_edited_time` across the read also prevents a fingerprint. Timestamp agreement is not a transactional read guarantee. A fingerprint is structural evidence, not proof of execution, approval or identity.

## Controlled-document registers and baselines

```sh
python3 tools/rds_notion.py check-register mapping.json --json --csv register.csv
python3 tools/rds_jira.py check-register mapping.json --baselines baselines --json
python3 tools/rds_notion.py baseline PAGE_ID --document SPEC-1 --revision 2 --out baselines
```

Fill the `document_register` section in the generic preset for the host. A Notion register names a `data_source_id` and uses property names. A Jira register names its own `jql` and uses field ids (for example `summary` or `customfield_10100`). Include `fields` for `document_id`, `title`, `revision`, `status`, `owner`, `approved_by`, `approved_at`, `effective_date` and `approved_fingerprint`. Set `approved_statuses` and `effective_statuses` to arrays of exact host labels. An effective status also requires approval metadata. No status labels or field names are inferred. Jira additionally takes a non-empty `content_fields` array of field ids in this section (or the top-level list if omitted). Jira hashes the mapped raw field values using the snapshot revision function with no links or external references. Notion hashes the page blocks and checks that the page edit time also agrees with the register query result.

The report distinguishes `complete` (the host reads succeeded) from `passed` (the reads succeeded and there are no register errors). It checks required values, approval metadata for approved and effective statuses, effective dates for effective rows, date order, duplicate document and revision pairs, more than one effective revision for a document, and approved fingerprints that are missing, malformed or differ from live content. If either date is date-only, order is compared at day precision after converting timestamps to UTC. Matching approver and owner identifiers are informational. JSON includes diagnostic details; CSV contains the row values and overall result. CSV refuses to overwrite an existing file. Register findings or read gaps exit 1; invalid invocation or output errors exit 2. A passing result is structural only and does not establish execution, approval or authenticated identity.

Notion `baseline` writes `<id>--<rev>.page-baseline.json` with `format: rds-page-baseline/1`, `page_id`, `document_id`, `revision`, `fingerprint`, `read_at` and `last_edited_time`. It never overwrites. For Jira, `--baselines` reads externally supplied `<id>--<rev>.issue-baseline.json` with `format: rds-issue-baseline/1`, `site`, `issue_key`, `document_id`, `revision`, `fingerprint` and `read_at`; no Jira baseline writer is provided. With `--baselines`, a matching file is required for each identified row. The comparison binds to the same host object and never treats a Notion hash as a Jira hash. Baseline paths refuse symbolic links, unsafe names, non-regular files and files over 1 MiB. Baselines do not establish that the saved values were approved or have not since been edited locally.

## GitHub remote reads and issue snapshots

```sh
python3 tools/rds_ghread.py materialise fictional/instruments@main --out source --include 'src/*'
python3 tools/rds_ghread.py issues fictional/instruments --label 'user need' --type un --out issues.json
```

Set `GH_TOKEN` or `GITHUB_TOKEN` in the environment. The reader runs `gh api` against `github.com` without cloning. Omit `@REF` to resolve the default branch. The recursive tree must not be truncated. Include patterns are repeatable, case-sensitive shell-style matches against repository-relative paths, with `*` able to span `/`; omission selects all files. Materialisation stages only regular Git blobs as non-executable local files, up to 1 MiB per blob. It refuses a non-empty destination, unsafe or colliding paths, selected symbolic links or submodules, and invalid or oversized blobs. It does not publish an incomplete tree. Do not execute files from an untrusted source tree.

The issues command follows all pages for one label and excludes pull requests. The record type is `req` unless set by `--type`. It writes one `rds-snapshot/1` JSON file without overwriting an existing file. Record ids are `OWNER/REPO#n`, with open or closed kept as host status, not normalised approval. The snapshot carries evidence level 0. Failed pagination, malformed rows and repeated issue numbers make the snapshot incomplete. The results are structural and limited to the visible API responses, not execution evidence, approval or authenticated identity.

## Snapshot and diagnostics

An export contains `snapshot.json` and `MANIFEST.sha256`. The JSON uses sorted keys, compact UTF-8 encoding and a final newline. The manifest hashes those exact bytes in `sha256sum` format. A checksum detects differences from the captured bytes; it does not authenticate the host, people or file. The revision is a SHA-256 digest of mapped content and sorted normalised relationships, not the standalone Markdown revision hash.

`rds-snapshot/1` contains `format`, `source`, `complete`, `gaps`, `records`, `events` and `unmapped`. The source includes the host, scope, preset, resolved mapping digest, read time, tool version and evidence ceilings. Completeness is relative to the mapping, credentials and APIs, not a claim that inaccessible records or events do not exist. Truncation, failed reads and unusable mappings set `complete: false`; usable partial data is still exported. Diagnostics use `RDS7xx` codes; an optional attendees field warning does not mark a snapshot incomplete. The commands return 0 for a complete read, 1 for gaps preventing completeness and 2 for an invocation or snapshot-write error.

Jira test result findings:

| Code | Meaning |
| --- | --- |
| `RDS712` | The Jira result field is empty; outcome is `unknown`. |
| `RDS713` | The host result value has no entry in the outcome map; outcome is `unknown`. |
| `RDS714` | The Xray run status is not final; outcome is `unknown`. |
| `RDS715` | Xray GraphQL reports errors; the affected response is not used. |

Missing Xray credentials use `RDS709`, failed authentication and HTTP reads use `RDS700`, and malformed response data uses `RDS701`.

Snapshots can contain regulated record content, personal data such as names and account ids, and private links. Store them under the adopting organisation's access and retention rules. Do not commit tenant snapshots to this public repository.

## Comment helpers

The library-only `add_comment` helpers return a dry-run object containing the site, target, exact request body and fingerprint, without making a request. Passing `write=True` and the matching fingerprint permits one append request. No CLI write command ships. The helpers do not edit or delete comments, search for comments, deduplicate repeated invocations or retry a write with an uncertain result. Verify the returned comment identity at the target before deciding whether to repeat an uncertain request.

## Draft-field writers

`rds_notion.update_draft_fields(page_id, values, mapping, transport, write=False, fingerprint=None)` and `rds_jira.update_draft_fields(site, key, values, mapping, transport, write=False, fingerprint=None)` are library-only. Map caller-facing keys to host targets with `draft_fields`, for example `{"draft_fields": {"summary": "Draft summary"}}` for Notion or `{"draft_fields": {"summary": "customfield_12345"}}` for Jira. Pass only mapped text values. The default returns the exact body, site, object and fingerprint without making a request. A write requires `write=True` and the exact fingerprint for those values and target. The helper does not retry the write and verifies the returned field values with a read at the same target. If verification fails, inspect the target rather than repeating the write blindly.

Notion uses existing property names and writes rich text in chunks of at most 2,000 characters. It optionally writes a separate select with `draft_state: {"field": "Draft state", "value": "Proposed"}` and a rich-text property named by `draft_fingerprint`. Configure the select option on the host beforehand. The draft property fingerprint hashes the proposed properties before adding the fingerprint property itself. It is not the dry-run fingerprint. Jira accepts custom field ids and sends Atlassian Document Format for rich text. Use ids for all protected Jira custom fields in the same mapping so the writer can assess overlap. Content, status, approval, approver, link and register fields are refused, including for the optional Notion fields.

Draft fields are replacements, not append operations. Notion keeps prior values only in page history, which the API does not expose; Jira keeps prior values in the issue history. The draft is not reviewed, approved or authorised. The operation does not establish execution or authenticated identity.
