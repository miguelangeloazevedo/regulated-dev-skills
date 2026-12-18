# Project tool bundle

Copy the validator (`scripts/validate.py` and `scripts/rds_yaml.py` and `scripts/RECORDS.md`, the record shapes, from the `scripts/` folder next to this `SKILL.md`) into the project at `tools/rds/`, so every other skill can run it. It needs only Python 3.9 or later. Also copy scripts/rds_assurance.py, scripts/rds_github.py and scripts/ASSURANCE.md into tools/rds/.

Copy the other `scripts/rds_*.py` tools and the `scripts/presets/` folder into tools/rds/ as well: graph reports and CSV, read-only Jira (including Design Control for Jira) and Notion snapshots, the test-code scan (run only when a person asks for it), the change request check, audit-trail checks and impact analysis.

The Jira and Notion tools take credentials from environment variables only and read, except an impact note or draft field a person asks for, written with the fingerprint the preview printed; in this version those hosts are sources for snapshots, not a record backend.

The assurance scripts use Python 3.9+; live GitHub preflight additionally requires gh and an isolated trusted job with adequate read permissions. For declaration checks pass --root explicitly; copied scripts do not contain private research services or authentication.

*Done when:* `python3 tools/rds/validate.py project AGENTS.md` and `python3 tools/rds/rds_impact.py -h` run in the project. The assurance modules and guide are present and independently executable.
