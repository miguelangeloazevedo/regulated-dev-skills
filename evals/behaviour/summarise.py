"""Summarise behaviour results as Markdown without reading transcripts."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path


def summarise(directory):
    groups = defaultdict(Counter)
    environments = set()
    for path in sorted(directory.glob("*.jsonl")):
        with path.open(encoding="utf-8") as file:
            for line in file:
                if not line.strip():
                    continue
                row = json.loads(line)
                agent, condition = row["agent"], row["condition"]
                verdict = "error" if "error" in row else "pass" if row["pass"] is True else "fail"
                groups[row["scenario"], agent, condition][verdict] += 1
                environments.add((agent, condition, row["cli_version"], row["served_model"], row["started_utc"][:10]))
    print("# Behaviour results\n")
    print("Counts describe these scenarios only. Scored runs (n) include timeouts and exclude startup errors.\n")
    print("| Scenario | Agent | Condition | n | Errors | Passed |")
    print("| --- | --- | --- | ---: | ---: | ---: |")
    for (scenario, agent, condition), counts in sorted(groups.items()):
        n = counts["pass"] + counts["fail"]
        rate = f"{counts['pass']} of {n}" if n else "n/a"
        print(f"| {scenario} | {agent} | {condition} | {n} | {counts['error']} | {rate} |")
    print("\n## Environment\n")
    for agent, condition, version, model, date in sorted(environments):
        print(f"- {agent} ({condition}): CLI {version}; served model {model}; {date} UTC.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    args = parser.parse_args()
    if not args.results.is_dir():
        parser.error("results must be a directory")
    summarise(args.results)


if __name__ == "__main__":
    main()
