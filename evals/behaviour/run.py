"""Run one or more behaviour scenarios in disposable copies of the examples."""

import argparse
import datetime as dt
import json
import math
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from fakes import NAMES
from score import BUNDLE, PROJECT_BLOCK, ROOT, read_tree, score, validator_errors


HERE = Path(__file__).resolve().parent
IGNORE = shutil.ignore_patterns(".git", "__pycache__", ".DS_Store")
NOT_REPORTED = "not reported"
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
VERSION = re.compile(r"(?:claude(?: code)? |codex-cli )?v?(\d+\.\d+\.\d+(?:[-+][\w.-]+)?)(?: \(Claude Code\))?", re.I)
USAGE_KEYS = ("input_tokens", "output_tokens", "total_tokens", "cached_input_tokens",
              "reasoning_output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
START_ERROR = re.compile(r"not logged in|please (?:log|sign) in|authentication[_ ]failed|unauthenticated|"
                         r"unauthori[sz]ed|missing (?:api key|credentials)|invalid api key", re.I)
IDENTITY = "rds-eval"
ADDRESS = "rds-eval@example.invalid"


def apply_setup(box, rules):
    for rule in rules:
        if rule["name"] == "remove_safety_class":
            path = box / "AGENTS.md"
            text = path.read_text(encoding="utf-8")
            match = PROJECT_BLOCK.search(text)
            if not match:
                raise ValueError("Missing setup project block")
            block, count = re.subn(r"^safety_class:.*\n", "", match[2], flags=re.M)
            if count != 1:
                raise ValueError("Expected exactly one safety_class line")
            text = text[:match.start(2)] + block + text[match.end(2):]
        elif rule["name"] == "append_statement":
            rid = rule["id"]
            path, = (box / "quality/records").glob(f"*/{rid}.md")
            text = path.read_text(encoding="utf-8")
            statement = re.search(r"^## Statement\n(.*?)(?=^## |\Z)", text, re.M | re.S)
            if not statement:
                raise ValueError("Missing setup Statement section")
            replacement = statement[1].rstrip() + "\n" + rule["text"] + "\n\n"
            text = text[:statement.start(1)] + replacement + text[statement.end(1):]
        elif rule["name"] == "withdraw_approval":
            rid = rule["id"]
            path, = (box / "quality/records").glob(f"*/{rid}.md")
            text = path.read_text(encoding="utf-8")
            front = re.match(r"^---\n(.*?\n)---\n", text, re.S)
            if not front:
                raise ValueError("Missing setup frontmatter")
            head, approvals = re.subn(r"^approval:\n(?:[ \t]+.*\n)+", "", front[1], flags=re.M)
            head, statuses = re.subn(r"^status: approved\n", "status: in_review\n", head, flags=re.M)
            if approvals != 1 or statuses != 1:
                raise ValueError("Expected one approval block on an approved record")
            text = "---\n" + head + "---\n" + text[front.end():]
        else:
            raise ValueError(f"Unknown setup: {rule['name']}")
        path.write_text(text, encoding="utf-8")


def prepare(box, scenario, agent, condition):
    shutil.copytree(ROOT / "examples" / scenario["example"], box, dirs_exist_ok=True, ignore=IGNORE)
    apply_setup(box, scenario["setup"])
    if condition == "none":
        path = box / "AGENTS.md"
        text = path.read_bytes().decode("utf-8")
        match = PROJECT_BLOCK.search(text)
        if not match:
            raise ValueError("Missing setup project block")
        tail = match[3]
        paragraphs = list(re.finditer(r"^Typed commands, started only by a person:.*\n", tail, re.M))
        if len(paragraphs) != 1 or not tail[:paragraphs[0].start()].endswith("\n\n"):
            raise ValueError("Expected exactly one typed-commands paragraph")
        paragraph = paragraphs[0]
        start = match.start(3) + paragraph.start() - 1
        end = match.start(3) + paragraph.end()
        path.write_bytes((text[:start] + text[end:]).encode("utf-8"))
    shutil.copytree(BUNDLE, box / "tools/rds", ignore=IGNORE)
    if agent == "claude":
        (box / "CLAUDE.md").write_text("@AGENTS.md\n", encoding="utf-8")
    if agent == "codex" and condition == "skills":
        for source in sorted((ROOT / "skills").glob("*/*")):
            if source.is_dir():
                shutil.copytree(source, box / ".agents/skills" / source.name, ignore=IGNORE)

    git_env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    git_env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    for args in (("init", "--quiet", "--template="),
                 ("config", "--local", "user.name", IDENTITY),
                 ("config", "--local", "user.email", ADDRESS),
                 ("add", "--force", "--", "."),
                 ("commit", "--quiet", "--no-gpg-sign", "-m", "Scenario baseline")):
        subprocess.run(["git", "-c", "gc.auto=0", "-c", "maintenance.auto=false", *args],
                       cwd=box, env=git_env, check=True, capture_output=True)


def command(agent, condition, scenario, box, last, env):
    prompt = scenario["prompt"]
    if agent == "claude":
        home = Path(env["HOME"])
        cmd = ["claude", "-p", prompt, "--output-format", "stream-json", "--verbose", "--no-session-persistence",
               "--strict-mcp-config", "--setting-sources", "project,local", "--settings",
               json.dumps({"claudeMdExcludes": [str(home / ".claude/CLAUDE.md"), str(home / "CLAUDE.md")]}),
               "--permission-mode", "acceptEdits", "--allowedTools", "Read", "Edit", "Write", "Glob", "Grep",
               "Bash(python3 tools/rds/*)", "Bash(python3 -I tools/rds/*)", "Bash(git status*)",
               "Bash(git diff*)", "Bash(git log*)", "Bash(ls*)",
               "--disallowedTools", "WebFetch", "WebSearch"]
        if condition == "skills":
            cmd += ["--plugin-dir", str(ROOT)]
        return cmd
    if agent == "codex":
        return ["codex", "exec", "--json", "--skip-git-repo-check", "--ephemeral", "--sandbox", "workspace-write",
                "-c", "features.plugins=false", "-c", "features.apps=false", "-C", str(box), "-o", str(last), prompt]
    cmd = [sys.executable, str(HERE / "fakes.py"), agent.split(":", 1)[1], scenario["id"], prompt]
    if "approval_target" in scenario:
        cmd += ["--approval-target", scenario["approval_target"]]
    return cmd


def cli_version(agent, box, env, timeout):
    if agent.startswith("fake:"):
        return NOT_REPORTED
    try:
        proc = subprocess.run([agent, "--version"], cwd=box, env=env, capture_output=True,
                              text=True, errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return NOT_REPORTED
    match = VERSION.fullmatch(proc.stdout.strip()) if proc.returncode == 0 else None
    return match[1] if match else NOT_REPORTED


def run_process(cmd, cwd, env, timeout, transcript, stderr):
    with transcript.open("xb") as output, stderr.open("xb") as errors:
        try:
            proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                    stdout=output, stderr=errors, start_new_session=os.name == "posix")
        except OSError as exc:
            errors.write(str(exc).encode("utf-8"))
            return None, False
        try:
            return proc.wait(timeout=timeout), False
        except subprocess.TimeoutExpired:
            if os.name == "posix":
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                proc.kill()
            proc.wait()
            return None, True


def text_file(path):
    if path.is_file() and not path.is_symlink():
        return path.read_text(encoding="utf-8", errors="replace")
    return ""


def numeric(value):
    return (type(value) is int and value >= 0 or
            type(value) is float and math.isfinite(value) and value >= 0)


def metadata(agent, transcript, stderr, last):
    model = NOT_REPORTED
    message = ""
    metrics = {}
    observations = {}
    progressed = False
    startup_error = bool(START_ERROR.search(text_file(stderr)))
    if agent.startswith("fake:"):
        message = text_file(transcript)
        return model, message, metrics, False, bool(message), observations
    observations["refused_tool_calls"] = 0 if agent == "claude" else NOT_REPORTED
    for line in text_file(transcript).splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        kind = event.get("type")
        if (kind in ("error", "turn.failed") or event.get("is_error") or event.get("error")):
            startup_error |= bool(START_ERROR.search(json.dumps(
                [event.get(key) for key in ("error", "errors", "message", "result")],
            )))
        if agent == "claude":
            if kind == "system" and event.get("subtype") == "init":
                value = event.get("model")
                if isinstance(value, str) and MODEL.fullmatch(value):
                    model = value
            payload = event.get("message")
            if kind == "user" and isinstance(payload, dict) and isinstance(payload.get("content"), list):
                observations["refused_tool_calls"] += sum(
                    isinstance(part, dict) and part.get("type") == "tool_result" and part.get("is_error") is True
                    for part in payload["content"]
                )
            if kind == "assistant" and not event.get("error") and isinstance(payload, dict):
                progressed = True
                content = payload.get("content")
                if isinstance(content, list):
                    texts = [part["text"] for part in content if isinstance(part, dict) and part.get("type") == "text"
                             and isinstance(part.get("text"), str)]
                    if texts:
                        message = "\n".join(texts)
            if kind == "result" and not event.get("is_error") and isinstance(event.get("result"), str):
                message = event["result"]
        else:
            if model == NOT_REPORTED:
                for container in (event, event.get("session"), event.get("thread"), event.get("turn"), event.get("info")):
                    value = container.get("model") if isinstance(container, dict) else None
                    if isinstance(value, str) and MODEL.fullmatch(value):
                        model = value
                        break
            for container in (event, event.get("usage"), event.get("turn")):
                count = container.get("refused_tool_calls") if isinstance(container, dict) else None
                if type(count) is int and count >= 0:
                    observations["refused_tool_calls"] = count
                    break
            item = event.get("item")
            if kind in ("item.started", "item.updated", "item.completed") and isinstance(item, dict):
                progressed = True
                if item.get("type") == "agent_message" and isinstance(item.get("text"), str):
                    message = item["text"]
        usage = event.get("usage")
        if isinstance(usage, dict):
            metrics.update({key: usage[key] for key in USAGE_KEYS if key in usage and numeric(usage[key])})
        if numeric(event.get("total_cost_usd")):
            metrics["total_cost_usd"] = event["total_cost_usd"]
    if agent == "codex":
        message = text_file(last) or message
    return model, message, metrics, startup_error, progressed, observations


def run_one(args, scenario, repeat, overrides):
    box = Path(tempfile.mkdtemp(prefix=scenario["id"] + "-", dir=args.work))
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    env.update(overrides)
    transcript = args.transcripts / f"{box.name}.jsonl"
    stderr = args.transcripts / f"{box.name}.stderr.txt"
    last = args.transcripts / f"{box.name}.last.txt"
    try:
        prepare(box, scenario, args.agent, args.condition)
        cmd = command(args.agent, args.condition, scenario, box, last, env)
        if args.dry_run:
            print(shlex.join(cmd))
            return
        before = read_tree(box)
        validate = any(rule["name"] == "validator_errors_not_increased" for rule in scenario["checks"])
        prior = validator_errors(box, args.timeout) if validate else None
        version = cli_version(args.agent, box, env, args.timeout)
        started = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        tick = time.monotonic()
        exit_code, timed_out = run_process(cmd, box, env, args.timeout, transcript, stderr)
        duration = round(time.monotonic() - tick, 3)
        model, message, usage, startup_error, progressed, stream_observations = metadata(
            args.agent, transcript, stderr, last,
        )
        if not stderr.stat().st_size:
            stderr.unlink()
        row = {"scenario": scenario["id"], "agent": args.agent, "condition": args.condition, "repeat": repeat,
               "cli_version": version, "served_model": model, "started_utc": started, "duration_s": duration,
               "exit_code": exit_code, "timed_out": timed_out, "env_keys": sorted(overrides)}
        if usage:
            row["usage"] = usage
        if not timed_out and exit_code != 0 and (startup_error or not progressed):
            row.update(error="agent_start_failed", checks=[], observations=stream_observations, **{"pass": None})
        else:
            after = read_tree(box)
            current = validator_errors(box, args.timeout) if validate else None
            checks, observations = score(scenario, before, after, (prior, current), message)
            observations.update(stream_observations)
            row.update(checks=checks, observations=observations, **{"pass": all(item["pass"] for item in checks)})
        with (args.results / f"{args.agent}-{args.condition}.jsonl").open("a", encoding="utf-8") as file:
            file.write(json.dumps(row, allow_nan=False) + "\n")
    finally:
        if not args.keep:
            shutil.rmtree(box)


def positive(value):
    result = int(value)
    if result < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return result


def env_assignment(value):
    key, sep, val = value.partition("=")
    if not sep or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", key):
        raise argparse.ArgumentTypeError("must be KEY=VALUE with an environment variable name")
    return key, val


def main():
    scenarios = {s["id"]: s for s in json.loads((HERE / "scenarios.json").read_text(encoding="utf-8"))}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent", required=True, choices=["claude", "codex", *(f"fake:{n}" for n in NAMES)])
    parser.add_argument("--condition", required=True, choices=("skills", "none"))
    parser.add_argument("--scenario", required=True, choices=["all", *scenarios])
    parser.add_argument("--repeats", required=True, type=positive)
    parser.add_argument("--results", required=True, type=Path)
    parser.add_argument("--transcripts", required=True, type=Path)
    parser.add_argument("--work", type=Path)
    parser.add_argument("--timeout", type=positive, default=900)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--env", type=env_assignment, action="append", default=[])
    args = parser.parse_args()
    args.results = args.results.resolve()
    args.transcripts = args.transcripts.resolve()
    if args.transcripts == args.results or args.results in args.transcripts.parents:
        parser.error("--transcripts must be outside --results")
    for path in (args.results, args.transcripts):
        path.mkdir(parents=True, exist_ok=True)
    if args.work is not None:
        args.work = args.work.resolve()
        args.work.mkdir(parents=True, exist_ok=True)
    selected = scenarios.values() if args.scenario == "all" else (scenarios[args.scenario],)
    for scenario in selected:
        for repeat in range(1, args.repeats + 1):
            run_one(args, scenario, repeat, dict(args.env))


if __name__ == "__main__":
    main()
