# Change control

## Change request approval check

`tools/rds_change.py check-cr` checks recorded change request status and history. It is read-only apart from an optional local CSV export. A pass does not grant approval or establish who is authorised in the QMS. It does not authenticate identities, verify signatures or establish test execution.

Select exactly one source: `--records DIR` for a standalone artefacts directory containing `records/` (or its `records/` subdirectory), `--snapshot FILE` for an `rds-snapshot/1` JSON file, or `--mapping FILE` for a live Jira read using the credentials and mapping described in [hosts.md](hosts.md). `--roles FILE` and `--project FILE` apply to standalone records only.

Select exactly one change set:

| Input | What is checked |
| --- | --- |
| `--range BASE..HEAD` | Citations in each local git commit's subject and body. For standalone records, changed Markdown record files under `records/` are identified from the committed trees, including deleted files. Merge changes are measured against the first parent. |
| `--pr N --repo OWNER/NAME` | Citations in the pull request title, body and head branch apply to the pull request's commits. A commit can also cite a CR in its own subject or body. The command uses `gh pr view` and holds if the commit list reaches 100 entries without a completeness marker. Use a git range in that case. |
| `--cr ID [ID ...]` | Explicit identifiers, evaluated without a commit list. |

`--cr-pattern REGEX` matches the entire cited identifier, not a capture group. The default is `\bCR-\d+\b`. For Jira, configured project keys are also recognised. By default an uncited commit holds the check. `--allow-uncited-merges` ignores an uncited commit only when its history identifies more than one parent. This option does not excuse a cited CR that fails the check.

A standalone CR must have `status: approved` and an approval bound to the current content hash. When supplied, the roles file must permit the declared approver and role to approve `cr`. For a git range that touches controlled records, an approval date after the first such commit produces a warning naming the commits. The comparison uses the committer date in its recorded offset; dates are declarations, not proof of when work or approval occurred.

For Jira, `--require approved` uses the recorded request approval. `--require authorised` additionally needs the reader's implementation authorisation predicate and recorded proposal approval. The default is `authorised` for a Jira source that distinguishes it, otherwise `approved`. Changed content or links after recorded approval cause a hold; a source without the required history cannot pass on status alone. An incomplete source causes a hold rather than treating missing records as absent.

`--require-scope` needs a standalone source and a git range. Each changed controlled record must appear in at least one qualifying cited CR's `affects` list. Without this option, `affects` is reported but does not restrict scope. The check does not infer a record from an ordinary source file or infer changes from a CR's own declaration of scope.

```sh
python3 tools/rds_change.py check-cr --records quality --roles quality/roles.yml --range main..HEAD --require-scope
python3 tools/rds_change.py check-cr --snapshot read/snapshot.json --cr DC-100008 --require authorised --json
```

Exit `0` means pass (possibly with warnings), `1` means hold, and `2` means invalid usage. `--json` includes the required predicate, completeness, the CRs and their recorded approvals and scope, changed record IDs, findings, source gaps and limitations. `--csv FILE` exports one row per finding with `severity,code,object,message`. Use `--csv -` for CSV on standard output and the text summary on standard error; this cannot be combined with `--json`.

| Code | Finding |
| --- | --- |
| `RDS800` | No CR citation |
| `RDS801` | Cited CR missing or not a CR |
| `RDS802` | No qualifying recorded approval |
| `RDS803` | No qualifying implementation authorisation |
| `RDS804` | Stale standalone approval revision |
| `RDS805` | Host content or link changes after recorded approval |
| `RDS806` | Declared approval after implementation started (warning) |
| `RDS807` | Changed record outside qualifying CR scope |
| `RDS808` | Declared approver or role not permitted for `cr` |
| `RDS809` | Incomplete record source or change set |

### In a pull request workflow

Run the check as its own step, for example `python3 tools/rds_change.py check-cr --records quality --pr 12 --repo owner/name`. It reads the pull request's title, body, branch name and commits with `gh` and exits 1 on a hold. It is separate from the GitHub release preflight and confers no review or release authority.
