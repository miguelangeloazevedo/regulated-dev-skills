# Coverage report

Run `python3 tools/rds/validate.py records <artefacts_dir> --roles <roles_file> --project <block file> --report` using the paths in the project block (`artefacts_dir`, `roles_file`, and the file that holds the block) and read `verified`, `linked_but_unverified`, `without_verification`, `software_requirements_with_several_parents`, `stale_approvals` and `suspect_approvals` from it. Never compute coverage by hand.

During development `verified` means a passing result exists on some revision; only `--release --baseline` ties results to the baseline. Say which one a report is. Paste the validator's output unedited into the report, above any summary, so a reader can check the summary against it.

Add `--csv <file>` and `--csv-links <file>` for a spreadsheet of records and links.

For records kept in Jira or Notion, check the mapping against the site with `python3 tools/rds/rds_jira.py check-mapping <mapping file>` (or `rds_notion.py`), export with `snapshot <mapping file> --out <folder>`, then run `python3 tools/rds/rds_graph.py report --snapshot <folder>/snapshot.json` (add `--profile design-control` for Design Control for Jira) and say the figures are structural and read from the host when the snapshot was taken.

Only when the user asks, add `--scan-tests <code dir>` to list which test code names which requirement; that is review input and never counts as verification.

*Done when:* Coverage numbers in the output come from the report.
