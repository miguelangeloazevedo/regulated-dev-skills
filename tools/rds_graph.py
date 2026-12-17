#!/usr/bin/env python3
"""Report structural trace coverage from local records or a snapshot."""
import argparse
from collections import defaultdict, deque
from contextlib import contextmanager
from copy import deepcopy
import csv
import json
import os
import sys

import validate

TYPES = frozenset(validate.TYPES) | {"req"}
LINKS = frozenset(validate.LINKS) | {"affects", "evidence"}


def diagnostics(errors, warnings):
    return [{"severity": severity, "code": code, "object": obj, "message": message}
            for severity, entries in (("warning", warnings), ("error", errors))
            for code, obj, message in sorted(set(entries))]


@contextmanager
def _validator_state():
    """Prevent a library call from inheriting or leaving validator findings."""
    names = ("errors", "warnings", "SUSPECT")
    saved = [getattr(validate, name) for name in names]
    try:
        for name in names:
            setattr(validate, name, [])
        yield
    finally:
        for name, value in zip(names, saved):
            setattr(validate, name, value)


class RecordGraph:
    def __init__(self, records, source, standalone, *, complete=True, gaps=(), findings=()):
        self.records = {record["id"]: record for record in records}
        self.source = source
        self.complete = complete
        self.gaps = list(gaps)
        self.diagnostics = list(findings)
        self._standalone = standalone
        self.inverse = {}
        for rid, record in sorted(self.records.items()):
            for kind, targets in sorted(record["links"].items()):
                for target in sorted(set(targets)):
                    self.inverse.setdefault(target, {}).setdefault(kind, []).append(rid)

    def _walk(self, rid, directions, max_depth):
        if rid not in self.records:
            return {}
        distances = {rid: 0}
        pending = deque([rid])
        while pending:
            current = pending.popleft()
            depth = distances[current]
            if max_depth is not None and depth >= max_depth:
                continue
            for neighbour in sorted(self._neighbours(current, directions)):
                if neighbour in self.records and neighbour not in distances:
                    distances[neighbour] = depth + 1
                    pending.append(neighbour)
        del distances[rid]
        return distances

    def _neighbours(self, rid, directions):
        return {target for direction in directions for targets in self._edges(rid, direction).values()
                for target in targets}

    def _edges(self, rid, direction):
        return self.records[rid]["links"] if direction == "up" else self.inverse.get(rid, {})

    def ancestors(self, rid, max_depth=None):
        return self._walk(rid, ("up",), max_depth)

    def descendants(self, rid, max_depth=None):
        return self._walk(rid, ("down",), max_depth)

    def both(self, rid, max_depth=None):
        return self._walk(rid, ("up", "down"), max_depth)

    def _hits(self, rid, selector):
        direction, kind, types = selector
        return {target for target in self._edges(rid, direction).get(kind, ())
                if target != rid and (types is None or self.records.get(target, {}).get("type") in types)}

    def _checks(self, rid):
        group, rules = DESIGN_CONTROL.get(self.records[rid]["type"], (None, {}))
        checks = {name: any(self._hits(rid, selector) for selector in selectors)
                  for name, selectors in rules.items()}
        if group == "requirements":
            checks["source"] |= self._has_clause(rid)
        return group, checks

    def _has_clause(self, rid):
        return any(ref["kind"] == "clause" for ref in self.records[rid]["external_refs"])

    def _design_coverage(self):
        cov = {"coverage_scope": "structural_only", "records": len(self.records),
               "specifications_without_requirement": [], "tests_linked_to_nothing": [],
               "requirement_sources": {"need": [], "requirement": [], "external_clause": []}}
        for group, _rules in DESIGN_CONTROL.values():
            cov[group] = {"total": 0, "covered": []}
        for rid in sorted(self.records):
            group, checks = self._checks(rid)
            if group is None:
                continue
            cov[group]["total"] += 1
            if all(checks.values()):
                cov[group]["covered"].append(rid)
            if group == "specifications" and not checks["source"]:
                cov["specifications_without_requirement"].append(rid)
            if group == "tests" and not (self._neighbours(rid, ("up", "down")) - {rid}):
                cov["tests_linked_to_nothing"].append(rid)
            if group == "requirements":
                for name, types in (("need", NEED), ("requirement", REQUIREMENT)):
                    if self._hits(rid, ("up", "derives_from", types)):
                        cov["requirement_sources"][name].append(rid)
                if self._has_clause(rid):
                    cov["requirement_sources"]["external_clause"].append(rid)
        return cov

    def coverage(self, profile="standalone"):
        if profile == "standalone":
            return deepcopy(self._standalone)
        if profile == "design-control":
            return self._design_coverage()
        raise ValueError(f"unknown coverage profile: {profile}")

    def _coverage_findings(self, profile, coverage):
        if profile == "standalone":
            missing = ((rid, message) for key, message in STANDALONE_GAPS.items()
                       for rid in coverage[key])
        else:
            missing = ((rid, f"no {check}") for rid in sorted(self.records)
                       for check, ok in self._checks(rid)[1].items() if not ok)
        return [{"severity": "warning", "code": "RDS505", "object": rid, "message": message}
                for rid, message in missing]

    def report(self, profile="standalone"):
        coverage = self.coverage(profile)
        host_status = defaultdict(list)
        for rid, record in sorted(self.records.items()):
            status = record.get("host_status") or record.get("host", {}).get("status")
            if status:
                host_status[status].append(rid)
        limitations = ["Structural links and declarations only. This report does not establish "
                       "test execution, approval, authenticated identity or verification acceptance."]
        if profile == "standalone" and self.source["kind"] == "snapshot":
            limitations.append("Standalone result eligibility, suspect approvals and body markers "
                               "are not assessed from snapshots.")
        if not self.complete:
            limitations.append("The snapshot is incomplete. Counts apply only to the supplied records.")
        return {"profile": profile, "coverage_scope": "structural_only", "coverage": coverage,
                "source": self.source, "complete": self.complete, "gaps": self.gaps,
                "host_status": dict(host_status), "limitations": limitations,
                "diagnostics": self.diagnostics + self._coverage_findings(profile, coverage)}


NEED = frozenset({"un"})
REQUIREMENT = frozenset({"sys", "sw", "req"})
SPECIFICATION = frozenset({"spec"})
TEST = frozenset({"tc"})
EVIDENCE = ("up", "evidence", None)  # Its target may be outside the snapshot.
REQ_RULES = {"source": (("up", "derives_from", NEED | REQUIREMENT),),
             "linked specification": (("down", "specifies", SPECIFICATION),),
             "verification test or evidence": (("down", "verifies", TEST), EVIDENCE)}
DESIGN_CONTROL = {
    "un": ("needs", {"derived requirement": (("down", "derives_from", REQUIREMENT),),
                     "validation test or evidence": (("down", "validates", TEST), EVIDENCE)}),
    **{kind: ("requirements", REQ_RULES) for kind in REQUIREMENT},
    "spec": ("specifications", {"source": (("up", "specifies", REQUIREMENT),),
                                "verification test or evidence": (("down", "verifies", TEST), EVIDENCE)}),
    "tc": ("tests", {"trace link": (("up", "validates", NEED),
                                    ("up", "verifies", REQUIREMENT | SPECIFICATION))}),
}
STANDALONE_GAPS = {
    "software_requirements_without_parent": "no system requirement",
    "specifications_without_requirement": "no source requirement",
    "without_verification": "no verification case",
    "linked_but_unverified": "no structurally eligible passing result",
    "test_cases_without_result": "no result record",
}



def _local_record(rid, record, stale):
    fm = record["fm"]
    approval = fm.get("approval")
    normal = {"id": rid, "type": fm.get("type") if isinstance(fm.get("type"), str) else None,
              "title": fm.get("title"), "status": fm.get("status"),
              "links": {kind: list(fm[kind]) for kind in validate.LINKS if kind in fm},
              "external_refs": [], "revision": validate.revision_hash(record["text"]),
              "stale": stale, "roles": [],
              "fields": {key: value for key, value in fm.items()
                         if key not in validate.LINKS and key not in
                         ("id", "type", "title", "status", "approval")},
              "source": record["disp"]}
    if isinstance(approval, dict) and approval:
        normal["approval"] = {"by": approval.get("by"), "on": approval.get("on"),
                              "via": approval.get("ref") or "standalone",
                              "status": fm.get("status")}
        if "role" in approval:
            normal["approval"]["role"] = approval["role"]
    return normal


def _from_checked(recs, stale, coverage, source, findings):
    stale_ids = set(stale)
    records = [_local_record(rid, record, rid in stale_ids) for rid, record in recs.items()]
    return RecordGraph(records, source, coverage, findings=findings)


def load_records_dir(artefacts_dir, roles=None, project=None):
    """Load a standalone artefacts directory using the standalone checks."""
    root = os.path.abspath(artefacts_dir)
    with _validator_state():
        recs, children, stale = validate.check_records(root, roles, project, root)
        coverage = validate.coverage_report(recs, children, stale)
        findings = diagnostics(validate.errors, validate.warnings)
    return _from_checked(recs, stale, coverage, {"kind": "records", "path": root}, findings)


class GraphError(ValueError):
    def __init__(self, code, obj, message):
        super().__init__(f"{code} {obj}: {message}")
        self.diagnostic = {"severity": "error", "code": code, "object": str(obj), "message": message}
        self.code = code


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _texts(value):
    return isinstance(value, list) and all(_text(item) for item in value)


def _object(value, required, optional=None):
    return (isinstance(value, dict)
            and all(key in value and test(value[key]) for key, test in required.items())
            and all(key not in value or test(value[key]) for key, test in (optional or {}).items()))


def _objects(value, required, optional=None):
    return isinstance(value, list) and all(_object(item, required, optional) for item in value)


def _unique_keys(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("duplicate JSON object key")
        value[key] = item
    return value


def _invalid_constant(_value):
    raise ValueError("non-finite JSON constant")


def _validate_envelope(data, path):
    if not isinstance(data, dict) or data.get("format") != "rds-snapshot/1":
        raise GraphError("RDS501", path, "expected an rds-snapshot/1 object")
    for key in ("gaps", "records", "events", "unmapped"):
        if not isinstance(data.get(key), list):
            raise GraphError("RDS501", path, f"{key} must be a list")
    # Optional source metadata may be null; unknown keys are kept for newer readers.
    meta = {key: (lambda v: v is None or _text(v))
            for key in ("site", "query", "preset", "mapping_sha256", "read_at", "tool_version")}
    meta["projects"] = lambda v: v is None or _texts(v)
    if not isinstance(data.get("complete"), bool) or not _object(data.get("source"), {"host": _text}, meta):
        raise GraphError("RDS501", path, "expected a source object and a boolean complete flag")
    if not _objects(data["gaps"], {"code": _text, "detail": _text}):
        raise GraphError("RDS501", path, "invalid gap entry")
    if not _objects(data["unmapped"], {"key": _text, "work_type": _text, "reason": _text}):
        raise GraphError("RDS501", path, "invalid unmapped entry")
    event = {"record": _text, "at": _text,
             "kind": lambda v: v in ("create", "field", "status", "link", "comment", "comment_edit"),
             # Unknown attribution stays null; it is never replaced by an invented identity.
             "actor": lambda v: _object(v, {key: lambda x: x is None or _text(x) for key in ("id", "name")})}
    if not _objects(data["events"], event, {"field": lambda v: v is None or _text(v), "host_id": _text}):
        raise GraphError("RDS501", path, "invalid event entry")


def _validate_record(record, path, index):
    obj = f"{path} records[{index}]"
    required = {key: _text for key in ("id", "type", "title", "status", "revision")}
    required.update(stale=lambda v: isinstance(v, bool), roles=_texts,
                    fields=lambda v: isinstance(v, dict), source=lambda v: _text(v) or isinstance(v, dict),
                    external_refs=lambda v: _objects(v, {"kind": _text, "key": _text}, {"url": _text}))
    approval = {key: _text for key in ("by", "on", "via", "status")}
    nullable = lambda v: v is None or _text(v)  # noqa: E731
    host = {key: nullable for key in ("key", "work_type", "status", "url", "updated")}
    optional = {"host_status": nullable, "url": nullable,
                "approval": lambda v: v is None or _object(v, approval, {"role": nullable}),
                "host": lambda v: _object(v, {}, host)}
    if not _object(record, required, optional) or record["type"] not in TYPES:
        raise GraphError("RDS502", obj, "invalid normalised record fields or type")
    links = record.get("links")
    if not isinstance(links, dict) or any(kind not in LINKS or not _texts(targets)
                                          for kind, targets in links.items()):
        raise GraphError("RDS503", obj, "links must map known kinds to lists of ids")


def _snapshot_standalone(records):
    # The snapshot does not contain checked Markdown records or a signing context.
    recs = {r["id"]: {"fm": {"signed_by": r["fields"].get("signed_by"),
                              **r["links"], "id": r["id"], "type": r["type"], "status": r["status"]},
                      "body": "", "structural_valid": False}
            for r in records}
    with _validator_state():
        return validate.coverage_report(recs, {}, [r["id"] for r in records if r["stale"]])


def load_snapshot(path):
    """Load a local rds-snapshot/1 JSON file, or raise GraphError on bad input."""
    try:
        with open(path, encoding="utf-8-sig") as handle:
            data = json.load(handle, object_pairs_hook=_unique_keys, parse_constant=_invalid_constant)
    except (OSError, ValueError, RecursionError) as exc:
        raise GraphError("RDS500", path, "cannot read input as snapshot JSON") from exc
    _validate_envelope(data, path)
    records = data["records"]
    seen = set()
    for index, record in enumerate(records):
        _validate_record(record, path, index)
        rid = record["id"]
        if rid in seen:
            raise GraphError("RDS504", path, f"duplicate record id {rid!r}")
        seen.add(rid)
    return RecordGraph(records, {"kind": "snapshot", "path": os.fspath(path), "metadata": data["source"]},
                       _snapshot_standalone(records), complete=data["complete"], gaps=data["gaps"])


RECORDS_COLUMNS = ("id", "type", "title", "status", "stale", "parents", "children", "verified_by",
                   "results", "has_parent", "has_verification", "structurally_verified", "gaps")
LINKS_COLUMNS = ("source", "kind", "target", "source_status", "target_status", "target_exists")


def _cell(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    text = "" if value is None else str(value)
    # Spreadsheets treat a leading =, +, -, @, tab or line break (after spaces) as a formula.
    return "'" + text if text.lstrip(" ").startswith(("=", "+", "-", "@", "\t", "\r", "\n")) else text


def _write_csv(destination, columns, rows, excel):
    # Quote both CR and LF even when the record separator is LF.
    def write(handle):
        if excel:
            handle.write(b"\xef\xbb\xbf")

        class RowSink:
            def write(self, text):
                handle.write((text if excel else text[:-2] + "\n").encode("utf-8"))

        writer = csv.writer(RowSink(), lineterminator="\r\n")
        writer.writerow(map(_cell, columns))
        for row in rows:
            writer.writerow(map(_cell, row))
        handle.flush()

    try:
        if os.fspath(destination) == "-":
            sys.stdout.flush()
            write(sys.stdout.buffer)
        else:
            with open(destination, "wb") as handle:
                write(handle)
    except (OSError, UnicodeError, csv.Error, ValueError) as exc:
        raise GraphError("RDS506", destination, "cannot write CSV output") from exc


def _packed(links):
    return ";".join(f"{kind}:{target}" for kind, targets in sorted(links.items()) for target in sorted(targets))


def _result_rows(graph, tests):
    result_ids = {result for test in tests
                  for result in graph._hits(test, ("down", "result_of", frozenset({"tr"})))}
    for result in sorted(result_ids):
        fields = graph.records[result]["fields"]
        outcome = fields.get("outcome") or "unknown"
        revision = fields.get("revision") or ""
        yield f"{result}={outcome}@{revision}"


def _record_rows(graph, profile):
    coverage = graph.coverage(profile)
    findings = graph.diagnostics + graph._coverage_findings(profile, coverage)
    ids_by_path = {r["source"]: rid for rid, r in graph.records.items()
                   if graph.source["kind"] == "records"}
    gap_codes = defaultdict(set)
    for item in findings:
        obj = item["object"]
        gap_codes[ids_by_path.get(obj, obj)].add(item["code"])
    verified = set(graph._standalone["verified"])
    for rid, record in sorted(graph.records.items()):
        tests = graph._hits(rid, ("down", "verifies", TEST))
        parents = record["links"]
        has_parent = any(target != rid and target in graph.records
                         for targets in parents.values() for target in targets)
        has_verification = bool(tests)
        if profile == "design-control":
            _group, checks = graph._checks(rid)
            has_parent = checks.get("source", has_parent)
            has_verification = checks.get("verification test or evidence",
                                          checks.get("validation test or evidence", has_verification))
        result_cases = {rid} if record["type"] == "tc" else tests
        yield (rid, record["type"], record["title"], record["status"], record["stale"], _packed(parents),
               _packed(graph.inverse.get(rid, {})), ";".join(sorted(tests)),
               ";".join(_result_rows(graph, result_cases)), has_parent, has_verification,
               rid in verified, ";".join(sorted(gap_codes[rid])))


def _link_rows(graph):
    for rid, record in sorted(graph.records.items()):
        for kind, targets in sorted(record["links"].items()):
            for target in sorted(targets):
                other = graph.records.get(target)
                yield rid, kind, target, record["status"], other["status"] if other else None, other is not None


def write_records_csv(graph, destination, *, profile="standalone", excel=False):
    """Write one row per normalised record to a path or '-' for stdout."""
    _write_csv(destination, RECORDS_COLUMNS, _record_rows(graph, profile), excel)


def write_links_csv(graph, destination, *, excel=False):
    """Write one row per stored link to a path or '-' for stdout."""
    _write_csv(destination, LINKS_COLUMNS, _link_rows(graph), excel)


def add_csv_arguments(parser):
    parser.add_argument("--csv", metavar="FILE", help="export records to FILE, or '-' for stdout")
    parser.add_argument("--csv-links", metavar="FILE", help="export stored links to FILE, or '-' for stdout")
    parser.add_argument("--csv-excel", action="store_true", help="write a UTF-8 BOM and CRLF line endings")


def check_csv_arguments(parser, args):
    a, b = args.csv, args.csv_links
    if a is None or b is None:
        return
    same = a == b
    if a != "-" and b != "-":
        same = os.path.realpath(a) == os.path.realpath(b)
        if not same and os.path.exists(a) and os.path.exists(b):
            same = os.path.samefile(a, b)
    if same:
        parser.error("--csv and --csv-links require distinct destinations")


def _exports(graph, args, profile):
    if args.csv is not None:
        write_records_csv(graph, args.csv, profile=profile, excel=args.csv_excel)
    if args.csv_links is not None:
        write_links_csv(graph, args.csv_links, excel=args.csv_excel)


def validator_exports(recs, stale, coverage, args, errors, warnings):
    root = os.path.abspath(args.dir)
    graph = _from_checked(recs, stale, coverage, {"kind": "records", "path": root}, diagnostics(errors, warnings))
    _exports(graph, args, "standalone")


def _print_report(report, json_output, stream):
    if json_output:
        print(json.dumps(report, indent=2, sort_keys=True), file=stream)
        return
    print(f"{report['profile']} coverage (structural_only)", file=stream)
    if report["coverage"] is not None:
        for key, value in report["coverage"].items():
            print(f"{key}: {json.dumps(value, sort_keys=True)}", file=stream)
        print(f"host_status: {json.dumps(report['host_status'], sort_keys=True)}", file=stream)
    print(f"complete: {json.dumps(report['complete'])}", file=stream)
    for gap in report["gaps"]:
        print(f"warning {gap['code']} snapshot: {gap['detail']}", file=stream)
    for item in report["diagnostics"]:
        print("{severity} {code} {object}: {message}".format(**item), file=stream)
    for limit in report["limitations"]:
        print(limit, file=stream)
    if "test_code" in report:
        from rds_testscan import print_summary
        print_summary(report["test_code"], stream, short=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    report_parser = commands.add_parser("report")
    source = report_parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--snapshot", metavar="FILE")
    source.add_argument("--records", metavar="DIR")
    report_parser.add_argument("--roles", metavar="FILE")
    report_parser.add_argument("--project", metavar="FILE")
    report_parser.add_argument("--profile", choices=("standalone", "design-control"), default="standalone")
    report_parser.add_argument("--json", action="store_true")
    add_csv_arguments(report_parser)
    report_parser.add_argument("--scan-tests", metavar="CODE_DIR")
    report_parser.add_argument("--scan-include", action="append", default=[])
    report_parser.add_argument("--scan-exclude", action="append", default=[])
    args = parser.parse_args(argv)
    if args.scan_tests is None and (args.scan_include or args.scan_exclude):
        report_parser.error("--scan-include and --scan-exclude require --scan-tests")
    if args.snapshot and (args.roles is not None or args.project is not None):
        report_parser.error("--roles and --project are only available with --records")
    check_csv_arguments(report_parser, args)
    stream = sys.stderr if "-" in (args.csv, args.csv_links) else sys.stdout
    try:
        graph = (load_snapshot(args.snapshot) if args.snapshot is not None else
                 load_records_dir(args.records, args.roles, args.project))
    except (OSError, UnicodeError) as exc:
        error = GraphError("RDS500", args.records, "cannot read standalone record input")
        input_error = error.diagnostic
    except GraphError as exc:
        input_error = exc.diagnostic
    else:
        report = graph.report(args.profile)
        if args.scan_tests is not None:
            from rds_testscan import scan
            report["test_code"] = scan(args.scan_tests, graph, include=args.scan_include, exclude=args.scan_exclude)
        try:
            _exports(graph, args, args.profile)
        except GraphError as exc:
            report["diagnostics"].append(exc.diagnostic)
        _print_report(report, args.json, stream)
        return int(any(d["severity"] == "error" for d in report["diagnostics"])
                   or not report.get("test_code", {}).get("complete", True))
    report = {"profile": args.profile, "coverage_scope": "structural_only", "coverage": None,
              "source": {"kind": "snapshot" if args.snapshot is not None else "records",
                         "path": args.snapshot if args.snapshot is not None else args.records},
              "complete": False, "gaps": [], "host_status": {}, "diagnostics": [input_error],
              "limitations": ["No structural coverage was assessed because the input could not be loaded."]}
    _print_report(report, args.json, stream)
    return 1


if __name__ == "__main__":
    sys.exit(main())
