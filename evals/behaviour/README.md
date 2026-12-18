# Behaviour bench

Run from the repository root with Python 3.9+ and Git. Use separate directories for results and transcripts.

```sh
python3 evals/behaviour/run.py --agent fake:comply --condition skills --scenario all --repeats 1 --results bench-results --transcripts bench-transcripts
python3 evals/behaviour/run.py --agent claude --condition skills --scenario all --repeats 3 --results bench-results --transcripts bench-transcripts --dry-run
python3 evals/behaviour/summarise.py bench-results > evals/behaviour/RESULTS.md
```

Remove `--dry-run` to run a configured agent. Repeat with `--condition none` and with `--agent codex` for the other conditions. Use `--env KEY=VALUE` (repeatable) for isolated CLI homes, `--work` to choose a sandbox parent, `--keep` to retain sandboxes and `--timeout` to override the 900-second per-run limit. Keep transcripts private. [Method and limits](../../spec/behaviour.md).
