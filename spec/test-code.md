# Static test-code references

Scan local test sources against a standalone record graph or a local snapshot. The scan does not import, compile or run project code, and it makes no network requests.

```sh
python3 tools/rds_testscan.py scan --root src --records quality --roles quality/roles.yml --project AGENTS.md --json
python3 tools/rds_testscan.py scan --root src --snapshot capture/snapshot.json --csv test-references.csv --csv-excel
python3 tools/rds_graph.py report --records quality --scan-tests src --json
```

The standalone scan accepts repeatable `--include GLOB`, `--exclude GLOB` and `--id-pattern REGEX` options and `--list-unreferenced`. The graph report accepts repeatable `--scan-include GLOB` and `--scan-exclude GLOB` with `--scan-tests`. It adds `test_code` to JSON reports and a short summary to text reports. Without `--scan-tests`, no source scan takes place. Impact analysis follows the same rule for changed test files: without `--scan-tests` it does not open them (see [change control](change-control.md#change-impact-analysis)).

## Discovery and extraction

| Source | Default candidates and units |
| --- | --- |
| Python | `test_*.py`, `*_test.py`; `test*` functions and methods on `Test*` classes or recognised `unittest.TestCase` subclasses. Uses the syntax tree and tokenised comments. |
| JavaScript and TypeScript | `*.test.*`, `*.spec.*`, or files in `__tests__/` with a supported JS/TS extension; `it`, `test` and `describe` calls, including common modifiers and `each` calls. |
| Java and Kotlin | `*Test.java`, `*Tests.java`, `*Test.kt`, `*Tests.kt`; `@Test` and `@ParameterizedTest` methods, including `@Tag`, `@DisplayName` and adjacent documentation comments. |
| C# | `*Tests.cs`; `[Fact]`, `[Theory]`, `[Test]` and `[TestMethod]` methods, including `[Trait]` values. |
| Go | `*_test.go`; `func TestXxx` and `t.Run` subtests with literal titles. |
| Rust | `.rs`; `#[test]` functions and documentation comments. |
| C and C++ | C/C++ source and header extensions; `TEST`, `TEST_F`, `TEST_P`, `TEST_CASE` and `SECTION` with a braced body. |
| Gherkin | `.feature`; English `Scenario` and `Scenario Outline` titles and tags, including inherited feature tags. |

An include list replaces the defaults; exclusions take precedence. Globs with slashes match root-relative paths, with `**` matching zero or more path components. A pattern without slashes matches any path component. The scan does not traverse `.git` or follow symlinks. Files must be UTF-8 (a BOM is accepted). The limits are 1,000,000 bytes per file and 20,000 selected files.

References are matched case-sensitively on word boundaries. Defaults are the [standalone record prefixes](records.md) with a numeric suffix and the exact IDs in the graph, including host keys. Each `--id-pattern` adds a Python regular expression; the entire non-empty match is the ID. Use a pattern when an ID family is not covered by the defaults. Names, titles, docstrings, annotations, tags, and comments inside or directly above the unit are searched; ordinary strings in bodies, test data and steps are not. A nested test owns its own comments. IDs in URLs are included, with location and kind for review. Each occurrence is reported once per unit, ID, line and kind.

Except for Python, discovery uses declaration syntax and balanced delimiters or Gherkin headers, not a full language grammar. Dynamic titles, generated tests and names assembled at runtime are not resolved. A recognised syntax or input failure is reported rather than silently ignored; a successful scan is not a syntax check for the scanned language.

For library use, `extract_references(path, text, id_patterns)` returns `{id, line, context}` hits, with the original line as context. When no test unit is recognised it searches the supplied text at file level. This fallback is for source mapping, not for the test report. Parse errors propagate to the caller.

## Reading the report

`scope: static_reference_only` identifies this section. `units` lists units with a reference, including their declaration location and the location and kind of each reference. The report lists requirements (`sys`, `sw`, `spec`, `req`, `rc` and validation needs `un`) that were not seen. It separately lists referenced and unreferenced test cases; an unreferenced test case may be manual. Units with no references are counted and can be listed with `--list-unreferenced`.

| Code | Finding |
| --- | --- |
| RDS600 | Source could not be decoded or parsed by the scanner. |
| RDS601 | Source could not be read or traversed, or a symlink was not followed. |
| RDS602 | Per-file byte limit exceeded. |
| RDS603 | Selected file limit exceeded. |
| RDS604 | A reference is absent from the supplied graph. |
| RDS605 | A reference names a superseded or obsolete record. |
| RDS606 | A unit names both a test case and a requirement or need that the test case neither verifies nor validates. |

RDS600 to RDS603 are scan gaps. A scan gap or incomplete graph makes `complete` false; interpret absence lists as partial observations in that case. The scan exits 1 on an incomplete scan or a failed export, 2 on invalid arguments and 0 otherwise. Review findings do not make a complete scan fail. A graph report with an explicitly requested incomplete scan also exits 1; its coverage and graph completeness fields remain unchanged.

`--csv FILE` produces one row per unit and ID, using the first occurrence by line (then by kind if on the same line). Columns: `file`, `line`, `unit`, `id`, `id_exists`, `id_type`, `id_status`, `kind`. Kind is `name`, `doc`, `tag` or `comment`. `--csv -` sends the CSV to stdout and the report to stderr. Formula-like cells are prefixed with a single quote; `--csv-excel` adds a UTF-8 BOM and CRLF line endings. Use the report for completeness and diagnostics; these are not CSV rows.

A reference in code is not verification or validation evidence and does not change coverage. This report does not establish test execution, approval or authenticated identity.
