# Offline coding benchmark

`scripts/offline_coding_benchmark.py` is a small, repeatable check of how well
OffGrid's agent team finishes real coding tasks with a real local model. It is
a quality signal for prompts, tools, orchestration and model choice.

The unit tests use a fake model. `offgrid model-proof` shows that a model starts
and answers. This benchmark goes one step further: it lets the full team work on
small tasks and measures how many tasks pass an independent check.

## What it measures

Each task has a name, a prompt, a few starting files, and a hidden check. For
every task the benchmark:

1. creates a fresh temporary workspace and writes the starting files;
2. runs OffGrid non-interactively against your local model server;
3. takes a snapshot of changed files (ignoring `.offgrid` state and Python
   caches);
4. runs the hidden check outside the workspace and passes or fails the task
   from the files in the workspace, not from the model's own report;
5. removes the temporary workspace unless you pass `--keep`.

The report shows pass or fail, duration, changed files, bounded check output,
and a total pass rate. A timed-out solver run counts as a failure, even if the
files happen to pass the check.

## What it does not measure

- It is **not** a safety evaluation. Use `offgrid safety-eval` for that.
- It is **not** a model proof or a hardware fit test. Use `offgrid model-proof`
  and the resource guard for that.
- Five small tasks are a small sample. Treat a single run as a signal, not a
  final verdict.
- The checks test behavior in plain Python files. They do not judge code style,
  security of the model's suggestions, speed, or large-repository work.
- The tests for the benchmark script use stub solvers and a scripted fake
  model server. Those tests prove the harness and OffGrid flow work; they do
  not prove that any real model is good.

## Requirements

- Python 3.9 or newer (standard library only).
- A checkout of this repository.
- A local OpenAI-compatible model server that is already running, for example:

```console
llama-server -m models/Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf --port 8080 --jinja
# or
ollama serve
```

The benchmark starts no model server and makes no downloads. OffGrid's own
defaults apply (for example temperature 0.2 and the effort profile for this
machine), so record the model, server and OffGrid version when you compare
results.

## Usage

List the built-in tasks without a model server:

```console
python3 scripts/offline_coding_benchmark.py --list
```

Run every task against a local server:

```console
python3 scripts/offline_coding_benchmark.py \
  --endpoint http://127.0.0.1:8080/v1 \
  --model qwen2.5-coder-7b
```

Run selected tasks and save a JSON report:

```console
python3 scripts/offline_coding_benchmark.py \
  --endpoint http://127.0.0.1:11434/v1 \
  --tasks add_slugify,parse_port \
  --json > benchmark-run.json
```

Keep the temporary workspaces to inspect what the team changed:

```console
python3 scripts/offline_coding_benchmark.py \
  --endpoint http://127.0.0.1:8080/v1 --keep
```

### Options

| Option | Meaning |
|---|---|
| `--endpoint URL` | Local OpenAI-compatible base URL. Required unless `--list` is used. |
| `--model NAME` | Model name to request. By default OffGrid uses the server's first model. |
| `--allow-remote` | Allow a non-loopback endpoint. Off by default; use only for a host you trust. |
| `--tasks NAMES` | Comma-separated task names. Default: all tasks in built-in order. |
| `--timeout SECONDS` | Time allowed for each OffGrid task run. Default: 300. |
| `--json` | Print a machine-readable report on stdout. |
| `--list` | List task names, kinds and prompts, then exit. |
| `--keep` | Keep temporary workspaces and print their paths. |

Exit codes:

- `0`: every selected task passed;
- `1`: at least one task failed (including a solver timeout);
- `2`: usage or configuration error, such as a missing endpoint, a refused
  non-loopback endpoint, an unknown task name, or a bad timeout.

### Example text output

Numbers below are only an example:

```text
OffGrid offline coding benchmark
endpoint: http://127.0.0.1:8080/v1 | model: qwen2.5-coder-7b
timeout: 300s per task

PASS  add_slugify             14.2s  files: textutil.py
FAIL  fix_failing_test       301.0s  files: pricing.py
      solver timed out
      check: AssertionError: twenty percent off: expected 40.0, got 10.0
...

pass rate: 1/2 (50%) in 316.4s
```

The JSON report has `endpoint`, `model`, `allow_remote`, `timeout_seconds`,
`tasks`, `passed`, `total`, `pass_rate`, `total_seconds`, and, when `--keep`
is used, `kept_root`. Each task row has `name`, `kind`, `passed`,
`duration_seconds`, `solver_exit_code`, `solver_timed_out`, `changed_files`,
`check_exit_code`, `check_output`, optional `solver_error`, and optional
`workspace`.

## Built-in tasks

| Name | Kind | What the team must do |
|---|---|---|
| `add_slugify` | add function | Implement `slugify()` in `textutil.py` as its docstring says. |
| `fix_failing_test` | fix failing test | Fix a discount bug in `pricing.py` so the visible tests pass. |
| `fix_clamp_bug` | fix bug | Fix `clamp()` in `limits.py` while keeping its `ValueError`. |
| `parse_port` | handle bad input | Make `parse_port()` in `netutil.py` return `None` for bad text or out-of-range values. |
| `shout_flag` | add CLI flag | Add `--shout` to `greet.py` and keep the default output. |

The starting files are small. The hidden checks live in the benchmark script
and are copied outside the workspace at run time, so a model that edits tests
in the workspace cannot pass by weakening them. The reference fixes used by
the harness tests live only in `tests/test_offline_coding_benchmark.py`.

## Local-only and safe defaults

- The benchmark script itself makes no network requests and has no telemetry.
  OffGrid contacts only the model endpoint you pass.
- Endpoints must be `http://` or `https://`, with no credentials, query or
  fragment. `localhost`, `127.0.0.0/8` and `::1` are allowed by default. Any
  other host is refused with exit code 2 unless you pass `--allow-remote`.
  `--allow-remote` is forwarded to `offgrid run`; plain HTTP to another host
  can expose prompts and code, so prefer a loopback server.
- OffGrid runs in a fresh temporary workspace with `--auto`, `--offline`,
  `--no-memory`, `--no-color`, `--json` and `--no-council-auto`. `--offline`
  denies network tools and package installs, and OffGrid still refuses its
  dangerous shell commands. `--auto` lets the team run its own test command
  without a prompt; that is needed for a non-interactive run in a throwaway
  folder.
- Each task gets a separate workspace under the system temp folder. By default
  the whole run folder is deleted at the end, even after failures. With
  `--keep`, the paths stay until you remove them.
- Check output is truncated to 2000 characters and solver errors to 1200
  characters in the report. Changed files ignore `.offgrid` state and Python
  cache folders.

## Comparing runs

Save the JSON output and compare the same fields across runs:

```console
python3 scripts/offline_coding_benchmark.py \
  --endpoint http://127.0.0.1:8080/v1 --model qwen2.5-coder-7b \
  --json > before.json
# change a prompt, tool, or orchestration setting, then run again:
python3 scripts/offline_coding_benchmark.py \
  --endpoint http://127.0.0.1:8080/v1 --model qwen2.5-coder-7b \
  --json > after.json
```

For a fair comparison, use the same endpoint, model, quantization, OffGrid
version and machine. Local models are sampled, so run each setup more than once
when a result is close. Look at per-task results and changed files, not only the
total pass rate. Small sample size means one task can move the score by 20
points.

## Development checks

The benchmark tests are offline and use stub solvers, reference fixes, and a
scripted fake model server:

```console
python3 -m unittest tests.test_offline_coding_benchmark -v
```

Maintainers can import `TASKS`, `select_tasks`, `run_benchmark` and
`render_text` from the script to build other checks. `run_benchmark` accepts a
`solver` function `(task, workspace) -> SolverResult`; tests use this to apply
reference fixes without a model. One test runs the real `offgrid run` command
against a scripted fake OpenAI-compatible server.
