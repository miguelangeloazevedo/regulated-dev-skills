# Host readers

Jira Cloud and Notion readers export records without changing them. Check the mapping against the host before exporting: a changed or ambiguous name is drift, not an instruction to repair the site. `setup` does not accept Jira, Qity or Notion as an authoring backend. The readers do not create or update records, add links or transition workflows.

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

- [Design Control for Jira](../presets/jira/design-control.json) maps needs, requirements, specifications, tests, executions and defects. `Type` distinguishes system and software requirements; unmapped levels remain `req`. `Category` identifies a risk control without inventing a second record. Both inward and outward link texts are checked. `stored_on` selects the local source end around which to normalise the relationship. When both ends are in the snapshot, both must agree or the edge is excluded. External references are scoped pointers, not verified evidence; their endpoints are not fetched. A Covered label and a specification Done status are host-defined metrics, not computed structural coverage, passing tests or proof of execution. A Test Execution has outcome `unknown`.
- [Engineering change](../presets/jira/engineering-change.json) maps change requests and their `affects` scope. Request approval requires compatible status and a recorded request transition. Implementation authorisation also requires compatible status and a recorded proposal transition. The three configured attendees fields are optional; if present, the observed actor is compared with the users visible in the current field, not a historical approver list. A missing field is a warning. Implementation tasks are not controlled records in this preset; their links remain external references from the change request.
- [Generic Jira](../presets/jira/generic.json) has no work-type defaults. Supply aliases, `statuses` (normalised state to host labels), `status_overrides` (per mapped work type), `content_fields` and `links` as applicable. A link rule names the `type`, `outward` and `inward` text plus the normalised kind `as` and the `stored_on` end.

Jira approval evidence has a ceiling of level 1: a recorded status transition, Jira's account attribution and time. Signatures, authority, independent review and binding to the precise approved revision are not verified. Content or observed link changes after approval mark that record stale. Link-change coverage in the changelog depends on the site and is not established by the reader. No observed change does not establish that no change took place. `--with-events` includes observed creation, changelog and comment events; omitting it still reads the changelog for approval and staleness. The Jira search API is eventually consistent; the snapshot is not a transactionally consistent view of the host.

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

## Snapshot and diagnostics

An export contains `snapshot.json` and `MANIFEST.sha256`. The JSON uses sorted keys, compact UTF-8 encoding and a final newline. The manifest hashes those exact bytes in `sha256sum` format. A checksum detects differences from the captured bytes; it does not authenticate the host, people or file. The revision is a SHA-256 digest of mapped content and sorted normalised relationships, not the standalone Markdown revision hash.

`rds-snapshot/1` contains `format`, `source`, `complete`, `gaps`, `records`, `events` and `unmapped`. The source includes the host, scope, preset, resolved mapping digest, read time, tool version and evidence ceilings. Completeness is relative to the mapping, credentials and APIs, not a claim that inaccessible records or events do not exist. Truncation, failed reads and unusable mappings set `complete: false`; usable partial data is still exported. Diagnostics use `RDS7xx` codes; an optional attendees field warning does not mark a snapshot incomplete. The commands return 0 for a complete read, 1 for gaps preventing completeness and 2 for an invocation or snapshot-write error.

Snapshots can contain regulated record content, personal data such as names and account ids, and private links. Store them under the adopting organisation's access and retention rules. Do not commit tenant snapshots to this public repository.

## Comment helpers

The library-only `add_comment` helpers return a dry-run object containing the site, target, exact request body and fingerprint, without making a request. Passing `write=True` and the matching fingerprint permits one append request. No CLI write command ships. The helpers do not edit or delete comments, search for comments, deduplicate repeated invocations or retry a write with an uncertain result. Verify the returned comment identity at the target before deciding whether to repeat an uncertain request.
