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

## Change impact analysis

`tools/rds_impact.py analyse` uses either `--records-dir DIR` (containing `records/`, with optional `--roles FILE` and `--project FILE`) or `--snapshot FILE`. Combine any of `--range BASE..HEAD`, `--records ID ...` and `--cr ID`. The range compares two committed trees, not the working directory; `--repo-root` defaults to the working directory. CR `affects` links are proposed changes, not proof of implementation. The scope comparison uses changes from the range and explicit record IDs, and is only made when the source supports recorded CR approval.

| Section | Contents |
| --- | --- |
| `direct` | Changed or proposed records, including changed frontmatter keys and Markdown sections where available |
| `suspect` | Each link at distance one with upstream or downstream direction; review its consistency |
| `indirect` | Further reachable records, marked review recommended; `--depth N` caps this walk |
| `reverify` | Tests of direct or suspect records and whether linked result revisions match the range's head; unknown when there is no comparison basis |
| `risk` | Affected risk controls and hazards via `implements` and `mitigates`; IEC 62304 7.4.1 always, 7.4.2 and 7.4.3 for B/C or marked class not set |
| `soup` | Changed manifests, associated SOUP records and added package names without a matching record, for IEC 62304 7.1.3 review |
| `stale_approvals` | Direct records with recorded approved status and changes outside an approved CR's declared scope |
| `released` | Affected members declared by a BL or REL, including BLs reached through `releases` |
| `untraced` | Changed source files with no known record references, including changed test files that were not opened |
| `product_data` | Affected external product references in a Design Control preset snapshot |
| `regulatory_questions` | Clause references and unanswered questions for the recorded route, or all supported routes if unknown; decision by a person |
| `unassessable` | Input gaps, including incomplete snapshots, unreadable files and a truncated walk |

Changed source files in a supported language are searched as plain text for record IDs. Changed test files (named as in [test code](test-code.md#discovery-and-extraction), and Gherkin feature files) are opened only with `--scan-tests`; otherwise only `--code-map` can place them. Rust and C/C++ have no test-file naming rule, so their files are searched whole, including any tests inside them. Add `--code-map FILE` for explicit repository-relative globs mapping to record ID lists (JSON or restricted YAML). `--scan-tests DIR` reports statically identified automation and any explicitly declared `test_method: manual` or `automated`; not found does not mean manual or untested. SOUP can declare a repository-relative `manifest` or a `package` name or be mapped explicitly. Unrecognised manifest syntax is listed for manual comparison without resolving dependencies or running build scripts. A BL or REL can declare members in `records`. Declare regulatory route codes in a CLS record's `regulatory_route` or `regulatory_routes`: `eu_certified`, `eu_self_certified`, `eu_legacy`, `us_510k`, `us_pma`, `us_de_novo`, `us_exempt`, `pccp`, `ai_act_high_risk`.

```sh
python3 tools/rds_impact.py analyse --records-dir quality --range main..HEAD --cr CR-1 --json --csv impact.csv --note impact.md
```

The CSV has one row per item: `id,type,title,ring,distance,via,reverify,approval_state,in_cr_scope`. `--csv-excel` opts into an Excel-compatible export. `--note FILE` creates a Markdown note exclusively. Exit `0` means no detected input gaps, `1` means partial analysis and `2` means invalid input or an output error. This is structural only: it does not establish test execution, authenticated identity or approval, and it is not a regulatory decision.

## Impact notes

`tools/rds_impact.py write` takes the same analysis inputs and dry-runs by default. It prints the target, object, exact payload and a target-specific `fingerprint`. Review that output, then run the same command with `--write --fingerprint FP`. Inputs, target history or payload changes can invalidate the preview. The separate `analysis_fingerprint` binds the change set, involved record revisions, graph source digest, tool version and rendered note without fingerprint lines; it excludes read timestamps. The note includes counts, a blank suspect disposition table and the previous fingerprint when found.

| Target | Effect |
| --- | --- |
| `file:DIR` | Creates `impact-<fp12>.md` and `impact-<fp12>.json` in an existing directory, never overwriting either. The default is the current directory; run from the change folder when using the default. The two file creates are not a transaction. |
| `jira:KEY` | Appends an ADF comment with the `rds.impact` property |
| `notion:PAGE_ID` | Appends a comment with chunked rich text; comments are visible to page viewers and cannot be edited by this tool |
| `github:OWNER/REPO#N` | Appends a PR issue comment; deduplication is application-level, not atomic |
| `jira-fields:KEY`, `notion-fields:PAGE_ID` | Opt-in draft fields only. Requires `--mapping FILE` defining `draft_fields.impact_note`; the existing protected-field checks apply. This updates a draft rather than appending a comment. |

Comment targets page existing comments and skip an analysis fingerprint already present, without editing or deleting anything. If there is a size limit error, use a `file:` target rather than truncating the note. Host credentials are supplied by the existing environment variables in [hosts.md](hosts.md). An unverified append is not reported as success; inspect the target before retrying. Partial notes are labelled as such and are still drafts for human review, not approvals or regulatory decisions.

| Code | Finding |
| --- | --- |
| `RDS820` | Invalid analysis input or unreadable change set |
| `RDS821` | Incomplete graph, missing endpoint or depth cap |
| `RDS822` | Changed file, dependency list or test scan not fully assessable |
| `RDS823` | File cannot be inspected or created exclusively |
| `RDS824` | Write does not match the preview fingerprint |
| `RDS825` | Comment exceeds the target limit |
| `RDS826` | Target or complete comment history unavailable |
| `RDS827` | Invalid target or missing or unexpected draft-field mapping |
| `RDS828` | Append could not be verified |
