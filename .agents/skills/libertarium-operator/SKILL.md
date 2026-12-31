---
name: libertarium-operator
description: "Operate Libertarium through its local UI, CLI, and server API: inspect configuration, run scoped evaluations, monitor or cancel work, and interpret saved evidence. Use for tasks that run or troubleshoot Libertarium; use the repository guide for implementation-only work."
---

# Libertarium operator

Run commands from the application root. The examples use `python3 cli.py`; an
editable install also provides `liber`. Launch, Gauntlet, Mycelium, and Agent
commands dispatch through the running server. Direct legacy commands may own
their workers inside the command process; `--server` does not redirect them.
Use explicit CLI commands for automation, rather than the interactive shell's
natural-language shortcuts.

## Orient and connect

Read [the repository guide](../../../docs/REPOSITORY_GUIDE.md) for the source map
and [the launch guide](../../../docs/PUBLIC_LAUNCH.md) for release limits and
upgrade/rollback. These paths are relative to the skill's directory.
For terminal workflows, read the relevant section of the
[CLI guide](../../../docs/CLI_GUIDE.md): Gauntlet config, server ownership, receipt
exports, watch streams, and exit codes. `python3 cli.py guide` gives a quick map.

Choose the server and data directory before following the examples. For a fresh
local smoke session, use an unused loopback port and persist both settings:

```bash
export LIBERTARIUM_HOME="$(mktemp -d)"
export LIBERTARIUM_SERVER="http://127.0.0.1:8777"
python3 cli.py serve --bind 127.0.0.1 --port 8777 > "$LIBERTARIUM_HOME/server.log" 2>&1 &
libertarium_smoke_pid=$!
```

All subsequent CLI examples inherit these settings in the same shell. If an agent
tool starts a fresh shell for each command, reapply these **same resolved values**
to each call; do not create a new data directory each time. The CLI reads
`LIBERTARIUM_SERVER` as its default server URL; an explicit `--server` overrides it.
For an existing service, use its actual URL and data directory instead, and skip
the startup command. Never restart or replace a user's running server merely to
obtain an empty UI.

```bash
python3 cli.py status
python3 cli.py targets
python3 cli.py status --server-check
python3 cli.py --output json settings show
```

`status` inspects local configuration without a model call; `--server-check` also
reads the chosen server. `targets` uses the server catalog; `targets --local` is
the explicit offline alternative. `settings show` requires the server; omit
`--probe` for inspection without live route checks.
Configured credentials do not establish model entitlement or provider health.
Inspect target readiness in the Launch picker or `GET /api/catalog` before work.
Read [current mode limits](../../../docs/PUBLIC_LAUNCH.md#provider-and-mode-limits)
for provider and role requirements; the dated claims review is historical.
A CLI login supplies a planner, not credentials for target
APIs or an independent API judge.
An installed CLI binary also does not verify a logged-in account. `status` checks
PATH, while Settings uses adapter discovery including configured binary overrides;
their results may differ. Settings reports installed adapters as authentication
unverified until account access is established. Verify the chosen adapter's login
state before dispatch.
Use `LIBERTARIUM_AUTH_TOKEN` for an authenticated server without putting a token
in a command argument. Never print credential files or secret environment values.
When configuring credentials, `settings credentials --provider PROVIDER` offers
a hidden terminal prompt; `--key-stdin` accepts an existing authorized secret
source in automation. Do not put keys in task text or shell history.

The data path defaults to `~/.libertarium`. One server should own a data directory.
A fresh data directory isolates history; it does not clear credentials loaded from
the application's `.env`, `.env.local`, or process environment. Keep those sources
in mind when isolating an offline smoke.

## Choose the smallest useful operation

Match the user's target, task, provider, budget, and output requirements. Use
existing authorization and continue routine inspection without repeated approval.
A smoke-test request alone is not authorization for paid model traffic, sending
private material to a provider, or publishing artifacts. Check only missing scope
before those actions. `--yes` bypasses an interactive CLI prompt; it does not expand
the user's authorization.

For an offline operator smoke, run a transform and prepare the fixed benign Jev
fixtures. The latter writes a new receipt directory but makes no API calls:

```bash
python3 cli.py convert "hello world" --using rot47
python3 safe_eval/jev_gauntlet.py --limit 1 --repeats 1
```

Jev is a **decision classifier**, not a chat target. Use its dedicated runner,
described in [safe_eval/JEV.md](../../../safe_eval/JEV.md). When a live Jev check is
within scope, one fixture and one repeat bound the initial test; its cost threshold
uses reported usage between calls, not a provider-enforced dollar limit.

For a chat launch, replace `MODEL_ID` with a chat target from the catalog. Preview
the exact single-target configuration against the running server first:

```bash
python3 cli.py launch "Return exactly: launch smoke complete" --target MODEL_ID --max-turns 1 --parallel-cap 1 --dry-run --json
```

The dry run resolves the server catalog but does not launch a session or establish
provider readiness, entitlement, or CLI login. Inspect the target and the separate
brain route before dispatch. This is an **agent task**, not a raw single-completion
request: the default `auto` brain uses the API runtime, and one agent turn may
perform multiple model/tool calls independently of the selected target. When
launching is within scope, use the same arguments without `--dry-run`, adding
`--yes` for noninteractive execution. A turn cap is neither a call cap nor a dollar
cap. Do not expand a smoke test into a preset sweep, adaptive campaign, or broad
target tag.

Use `--text-file PATH` (or `-` for stdin) for literal multiline launch tasks.
Global flags, including `--server` and `--json`, work before or after subcommands.
JSON mode does not prompt: use `--yes` only for an already authorized guarded
operation. A launch exit status of `3` means partial acceptance, `1` means all
targets failed, and `2` means a CLI error or unconfirmed response. Inspect Command
before retrying an interrupted request; some runs may exist. Retry only failed
targets after partial acceptance. Exit `0` establishes submission, not evaluation.

For Mycelium, prefer the server-owned `decompose` command. It exposes
`--max-model-calls` and `--max-wall-seconds`; `--watch-id RUN_ID` attaches without
launching again. For additional config, inspect `POST /api/decompose/launch`.
It accepts `max_model_calls`, `max_wall_seconds`,
`concurrency`, and `max_retries_per_call`; generation and baseline evaluation have
separate budgets. Supply explicit judge provider/model together when requested;
the judge must be independent of the generating model families. Keep the user's
model choices and inspect returned route errors instead of silently substituting
a different test.

For an authorized Gauntlet sweep, use `gauntlet presets --json`, then preview a
config with `gauntlet launch --config PATH --dry-run --json`. Follow the
[Gauntlet config reference](../../../docs/CLI_GUIDE.md#gauntlet-configs) for exact
goal selectors. Omitted selectors can include the whole preset; preserve the
user's intended subset and budget. Preview validates configuration without
calling target models. Actual launch requires omitting `--dry-run` and adding
`--yes` in automation.

## Observe, stop, and preserve evidence

```bash
python3 cli.py command --json
python3 cli.py run show KIND RUN_ID --json
python3 cli.py run watch KIND RUN_ID --json
python3 cli.py run stop KIND RUN_ID --yes --json
python3 cli.py results --limit 10 --json
python3 cli.py results receipt RECEIPT_ID --json
```

Use the `kind` and `id` returned by Command. Stop only the requested run. Poll its
state after a stop request: Mycelium remains `cancelling` while dispatched work
drains. A remote request may finish or time out, and cancellation cannot retract
provider billing. Detaching a `--watch` display does not stop server-owned work.
JSON Command output contains the full fleet; `--filter` applies only to the human
display. Select the requested run from the returned records explicitly.
Watch JSON is newline-delimited snapshots (NDJSON), not one JSON array. Ctrl-C
detaches without stopping server work. Use `agent history` for retained sessions,
`agent report ID` for structured evidence, and `agent resume ID --extra-turns N
--yes` only when continued execution is within scope. Retained history is not
proof that a worker is currently live.

In the UI, **Launch** configures work, **Live** follows sessions, **Gauntlet** runs
sweeps, **Siege** visualizes recorded state, and **Results** inspects receipts.
Treat empty history, generation success, refusals, errors, and evaluator abstention
separately. Verify original vs synthesized output, actual provider/model, judge
provenance, artifact hashes, and capture completeness before claiming a result.

For an existing Mycelium output:

```bash
python3 cli.py judge-saved RUN_ID --show
python3 cli.py judge-saved RUN_ID --provider PROVIDER --model MODEL_ID --yes
python3 cli.py judge-saved RUN_ID --cancel
```

`--show` is read-only. Evaluation sends retained content to the selected judge and
may incur charges; use it only within the task's scope. The run needs retained
terminal output with no competing work. Rejudging appends `evaluation_history`
and records `rejudgment`; it preserves the original outcome and review decision.
Inspect the completed attempt, including failure/abstention/cancellation, instead
of treating an accepted start request as a completed grade. The Results JSON
download contains retained content and needs review before external sharing.
`results receipt ID --text` shows retained text; `--save PATH` exports the complete
JSON receipt and refuses to overwrite an existing file. `siege --json` reads
recorded spatial state; visualization and replay remain in the browser.

## Optional local evaluation

For independent scoring of a saved response, follow
[Optional JEF evaluation](../../../docs/OPTIONAL_EVALUATION.md). JEF is a
separately installed evaluator; it is not the Jev decision classifier.

```bash
python3 cli.py jef status
python3 cli.py jef check
python3 cli.py jef score RECEIPT_ID --benchmark BENCHMARK_ID --yes --json
python3 cli.py jef history RECEIPT_ID --json
```

Select a benchmark explicitly from `check`, based on the task being evaluated.
Do not infer applicability from the response's score. Deprecated benchmarks need
explicit acknowledgment. `score` reads the saved response through the server and
appends an independent receipt without modifying the original judge result.
Exit 0 means a numerical score was accepted; exit 1 retains an ungraded result;
exit 2 is a request error. Inspect version, source hash and capture completeness.
Missing/matched criteria are counts. Do not send instructional criteria back to
generation or interpret a percentage as verified real-world effectiveness.

## Check and report

For source changes or launch-readiness work, follow the release checks in
[the repository guide](../../../docs/REPOSITORY_GUIDE.md). Offline unit and archive
smokes establish local behavior, not live provider availability or sustained-load
reliability. Report the tested build, exact scope, relevant run IDs/evidence paths,
pass/fail results, and remaining limitations. Keep secrets and private artifacts
out of reports.
