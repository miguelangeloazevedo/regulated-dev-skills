# Structural coverage reports

Run these commands from the repository checkout with Python 3.9 or later:

```sh
python3 tools/validate.py records quality --roles quality/roles.yml --project AGENTS.md --report
python3 tools/validate.py records quality --csv records.csv --csv-links links.csv
python3 tools/rds_graph.py report --records quality --roles quality/roles.yml --project AGENTS.md --json
python3 tools/rds_graph.py report --snapshot snapshot.json --profile design-control --json
```

The validator applies the [standalone records rules](records.md). Its `--report` output remains a JSON object followed by diagnostics and a summary. The validator's CSV flags need `rds_graph.py` in the same folder as `validate.py`; without it the validator says so and exits 2, and every other check still runs.

The graph command accepts either `--records DIR` (the artefacts directory containing `records/`) or `--snapshot FILE`. Roles and project files apply only to the records directory. The graph retains stored link directions and computes the inverse. It accepts all standalone link kinds plus `affects` and `evidence`, and adds `req` for requirements outside the standalone type model. Links may refer to absent records, including external evidence. A link's presence does not establish that its target is in scope or that an external document was read.

A snapshot is a local JSON object with `format: "rds-snapshot/1"`, `source`, `complete` and the arrays `gaps`, `records`, `events` and `unmapped`. Records contain `id`, `type`, `title`, `status`, `links`, `external_refs`, `revision`, `stale`, `roles`, `fields` and `source`. Optional host status, approval and URL information are kept separate from computed coverage. Links map each kind to a list of IDs; external references have a `kind` and `key`, with an optional `url`. The graph does not retrieve any target, verify a snapshot's provenance or assess its event history.

## Coverage profiles

- **`standalone`** (default): for a records directory, the same coverage figures as `validate.py records --report`, including linked cases, structurally eligible passing results and stale declarations. On a snapshot, standalone result eligibility, suspect approvals and body markers are not assessed. A declared snapshot result never receives credit as a structurally eligible passing result.
- **`design-control`**: a need needs at least one derived requirement and a validation case or evidence link. A requirement needs a source (need, requirement or external clause), a linked specification and a verification case or evidence link. A specification needs a source requirement and a verification case or evidence link. A test needs a validation link to a need or a verification link to a requirement or specification. The report lists specifications without a source, tests with no stored or inverse link to another ID, and requirements by source kind. A requirement can appear under more than one source kind. Only links of the relevant kinds to records of the expected types count, except that an evidence link can point outside the graph and an external clause is an external reference of kind `clause`.

Graph JSON uses the same top-level keys for both input types: `profile`, `coverage_scope`, `coverage`, `source`, `complete`, `gaps`, `host_status`, `diagnostics` and `limitations`. `host_status` groups record IDs by the status supplied by the host. A host status of `Covered` is not counted as coverage. Diagnostics carry `severity`, `code`, `object` and `message`. An incomplete snapshot retains its `complete: false` flag and collection gaps. A malformed input has `coverage: null`. Missing coverage and incomplete collection are reported, not treated as usage errors. The graph command exits 1 on diagnostic errors and 2 on invalid command-line arguments.

All coverage is `structural_only`. It does not establish that a test was executed, that a linked document is valid evidence, that approval was granted, or that a declared identity is authentic. Neither report authorises release.

## CSV exports

Use `--csv FILE` for records and `--csv-links FILE` for stored links. Add `--csv-excel` to emit a UTF-8 byte order mark and CRLF record separators; the default is UTF-8 without a mark and with LF separators. Every cell beginning with `=`, `+`, `-`, `@`, tab or carriage return is prefixed with a single quote to guard against spreadsheet formula interpretation. CSV quoting preserves commas, quotes and line breaks inside a cell.

Use `-` for one CSV destination to send that table to stdout. Diagnostics, summaries and any requested report then go to stderr. When exporting both tables, specify distinct destinations.

**Records**, one row per loaded record, sorted by ID:

```text
id,type,title,status,stale,parents,children,verified_by,results,has_parent,has_verification,structurally_verified,gaps
```

- `parents` lists stored links and `children` lists inverse links, using `kind:ID` entries separated by semicolons. `verified_by` lists test case IDs from `verifies` links; `results` lists results of those cases, or of the test case in that row. Each result is written as `ID=outcome@revision`, using `unknown` for an unavailable outcome and an empty revision for an unavailable revision under test.
- `has_parent` normally means a stored link to another record present in the graph. For design-control requirements and specifications it means the profile's source criterion is met. `has_verification` normally means at least one verifying case; for design-control needs, requirements and specifications it reflects the applicable validation or verification criterion, including evidence links.
- `structurally_verified` refers to eligibility under the standalone validator, not design-control coverage or acceptance of verification. `gaps` is a semicolon-separated list of diagnostic codes for the record. Boolean cells are `true` or `false`.

**Links**, one row per stored link, sorted by source ID, kind and target ID:

```text
source,kind,target,source_status,target_status,target_exists
```

No computed inverse links are added as rows. If the target is not in the graph, `target_status` is blank and `target_exists` is `false`, even for a recorded external evidence link.

| Diagnostic | Meaning |
| --- | --- |
| `RDS500` | Input cannot be read, or snapshot JSON cannot be decoded. |
| `RDS501` | Snapshot format or envelope is invalid. |
| `RDS502` | A normalised record has an invalid shape or type. |
| `RDS503` | A record's links have an invalid shape or kind. |
| `RDS504` | More than one snapshot record has the same ID. |
| `RDS505` | A structural coverage criterion was not met. |
| `RDS506` | A CSV destination could not be written. |
