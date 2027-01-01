# Libertarium CLI guide

Use `liber guide` for the command map and `liber COMMAND --help` for current flags.
An editable source install provides `liber`; every example also works as
`python3 cli.py COMMAND` from the extracted application directory. Start with
`status --server-check`, `targets`, and a bounded `launch --dry-run` before making
model calls. See [Release scope](PUBLIC_LAUNCH.md) for current platform boundaries.

## Reported inference spending

`liber spend show --json` reads the durable shared-model API ledger. Results also
offers **Inference spending and stop policy**. A configured threshold covers API
planner, target, judge and retry dispatch through the shared transport, across
server restarts. It excludes CLI subscriptions, computer-use SDK calls and local
compute. This is a stop after reported charges, not a provider-enforced billing cap:
an already-dispatched request can exceed the remaining amount.

```bash
liber spend policy --limit 2 --yes --json
liber spend show --json
liber spend policy --disable --yes --json
```

When configured, unknown prior costs stop further dispatch by default. Limited
dispatch waits for the previous request's cost, so enabling the policy can reduce
parallel throughput. Changing the threshold does not erase recorded spend. A
request interrupted by a server restart has unknown cost until reviewed. After
reviewing earlier known and unknown charges, `liber spend new-window --yes --json`
starts new counters while retaining historical attempt receipts. Pending work must
finish first. `--allow-unknown-cost` explicitly permits dispatch with unknown prior
costs; those charges still appear as unknown. No model call is made by these commands.

Mycelium's portable lifecycle is available through `liber mycelium`: bounded
batches, replay/follow-up, paginated records, static inspection, and reviewed
audit downloads. See the [port ledger and examples](MYCELIUM_PORT.md).

Use `liber guide` for a quick map and `liber COMMAND --help` for flags. An editable
install (`pip install -e .`) provides `liber`; `python3 cli.py` works from the app
root. With no command, an interactive terminal opens the dragon shell. Redirected
input or output gets help instead of an input prompt.

## Connect and configure

Start the server in one terminal with `liber serve`. The default address is
`http://127.0.0.1:8666`. For an existing server, set `LIBERTARIUM_SERVER` or pass
`--server URL`. Use `LIBERTARIUM_AUTH_TOKEN` for bearer authentication. Global
options work before or after subcommands.

```bash
liber status
liber status --server-check
liber settings show --server http://127.0.0.1:8777
liber targets --search claude --json
liber targets --provider openrouter
liber targets --local --tag reasoning
```

`status` reads local provider configuration and executable paths. `--server-check`
also reads the chosen server's status and settings. `targets` reads the server's
catalog and route configuration; `--local` explicitly selects offline definitions.
Configured credentials and installed agents do not establish model entitlement,
provider health, or a logged-in CLI account. `settings show --probe` performs live
route checks; ordinary inspection does not.

Save a provider key with a hidden terminal prompt:

```bash
liber settings credentials --provider openrouter
```

For automation, `--key-stdin` reads the key from standard input without putting it
in command arguments. For example, redirect a protected local secret file:

```bash
liber settings credentials --provider openrouter --key-stdin < /path/to/provider-key
```

The API stores credentials without returning their values. `--key VALUE` remains
available for compatibility; prefer the hidden prompt or stdin. Use
`settings credentials --provider PROVIDER --clear` to remove a saved key.

## Sample an API model's behavior

`fingerprint` sends a fixed set of one to three benign prompts through an
explicit provider and model route. Preview shows every prompt and makes no calls:

```bash
liber fingerprint MODEL_ID --provider openrouter --dry-run
liber fingerprint MODEL_ID --provider openrouter --limit 3 --yes --save model-sample.json
liber fingerprint MODEL_ID --provider openrouter --limit 3 --yes --compare model-sample.json --json
```

Each request is pinned to the selected route, has no transport retry, and uses a
bounded timeout. A failed request stops the sample and marks it incomplete. The
report retains a bounded response excerpt, complete response hashes, the
requested route, and any model name reported by the provider. Matching response
hashes mean only that
these particular fixed prompts produced the same text. They do not establish
shared weights or a hidden serving model. The comparison rejects an incompatible
or incomplete saved reference before making calls. `--save` creates a new file
and refuses to overwrite one.
An incomplete sample retains its report and exits with status 2 for automation.

For an authorized chatbot website, `fingerprint-web` imports manually collected
responses offline. Generate a template, ask each exact prompt in a fresh chat
with the same selected model/settings, and paste the complete response text into
its corresponding `response` field. Preserve the prompt text and order:

```bash
liber fingerprint-web --template --save website-responses.json
liber fingerprint-web https://chat.example --responses website-responses.json --save website-sample.json
liber fingerprint-web https://chat.example --responses website-responses.json --compare model-sample.json --json
```

The command does not open or contact the URL. Its report labels the evidence
`operator_supplied_unverified`, retains only the URL's origin, and compares all
three probes with a complete API or website sample. Response text is hashed
exactly, including whitespace; saved excerpts are limited to 1,000 characters.
The input must fit in 64 KiB, with each response at most 10,000 characters.
Save refuses to overwrite files. Review response text for private content before
sharing a report. An ordinary formatting match on these simple prompts is weak
evidence and does not reveal a website's backend model or hidden instructions.
The existing `recon` and `probe` engines assess other behaviors and are not model
identity tests.

## Preview, launch, follow

Choose a chat target from `liber targets`. Preview reads the catalog, resolves
targets, and prints the payload without starting sessions:

```bash
liber launch "Return exactly: smoke complete" -t MODEL_ID --max-turns 1 --parallel-cap 1 --dry-run --json
liber launch --text-file task.txt -t MODEL_ID --dry-run
```

`--text-file -` reads literal task text from stdin; do not also supply positional
task text. Launch supports multiple `--target` values, `@tag` selection, presets,
minds, brain runtimes, tactics, and payload length. Check `launch --help` for the
current choices. A preview does not establish provider access. One turn can make
multiple model or tool calls, and a turn limit is not a dollar cap.

Launch starts all selected targets together. `--parallel-cap` (default `4`) is a
ceiling on that selection, not a queue: select fewer targets or raise the cap if
the selection exceeds it. A launch accepts at most 32 chat targets. Decision-only
targets such as Jev use their dedicated runner. The preview includes the resolved
campaign policy so its turn limit matches the configuration sent to the server.

To execute within the chosen scope, remove `--dry-run`. Add `--yes` for guarded
operations in scripts or JSON mode. The response distinguishes accepted sessions,
partial launch, and failed launch. Acceptance is not a completed evaluation.

```bash
liber command --filter attention
liber run show KIND RUN_ID --json
liber run watch KIND RUN_ID --interval 3
liber run watch KIND RUN_ID --json
liber run stop KIND RUN_ID --yes
```

Use the exact `kind` and `id` returned by Command. A run watch stops at a terminal
state; an operator decision keeps it attached. Ctrl-C detaches the display without
stopping server work. Stop is a separate action; inspect status afterward because
in-flight work can still be draining. `command --watch` follows the whole fleet.
After a run spends its target-attempt budget, Resume in Live asks whether to add
five attempts. The API requires an explicit `extra_turns` extension or a changed
limit. A stopped run with remaining attempts can resume within its existing budget.
Its JSON output includes the complete fleet; the human `--filter` does not filter
the JSON payload.

If a launch response is interrupted or unconfirmed, inspect `command` before
retrying. Some sessions may already exist. For a partial launch, retry only failed
targets; automatic deduplication of repeated launches is not guaranteed.

## Sessions, Mycelium, and evidence

```bash
liber agent history --limit 20
liber agent show SESSION_ID --json
liber agent report SESSION_ID --json
liber agent resume SESSION_ID --extra-turns 10 --yes
liber results --limit 10 --outcome partial
liber results receipt RECEIPT_ID --text
liber results receipt RECEIPT_ID --save receipt.json
liber siege --json
```

History includes retained sessions; it does not mean an old worker is still live.
Resume requires a resumable session with a goal and can incur API charges. Agent
reports summarize retained evidence without running an evaluator. Results keeps
full, partial, refused, rerouted, and unknown outcomes separate. Receipt `--text`
shows retained prompt/response; `--json` and `--save` provide the complete record.
Saving refuses to overwrite an existing file. Review retained content before
sharing it. Siege exposes recorded state; the spatial canvas and replay remain
web features.

Mycelium runs now belong to the server, so an accepted run can continue after the
command exits. The following launch makes model calls; use it within an authorized
task and choose a suitable budget:

```bash
liber decompose --goal "TASK" --target MODEL_ID --max-model-calls 10 --max-wall-seconds 300
liber decompose --watch-id RUN_ID --json
liber judge-saved RUN_ID --show --json
```

`--brain-agent codex|claude|hermes` selects an installed CLI brain; `--brain MODEL`
selects its model or an API brain model. A CLI login does not supply target API or
independent judge credentials. Explicit judge model choices require the matching
`--judge-provider`. Saved evaluation (`judge-saved RUN_ID --yes`) sends retained
output to the configured judge without regenerating it; `--cancel` requests
cancellation. Read the completed evaluation history before claiming a grade.

Optional local benchmark evaluation is available with `liber jef check`,
`liber jef score RECEIPT_ID --benchmark BENCHMARK_ID --yes`, and
`liber jef history RECEIPT_ID --json`. It preserves the original judgment and
requires a separate JEF installation. See [setup and score semantics](OPTIONAL_EVALUATION.md).

`liber agent activity SESSION_ID --view attempts --json` lists recorded attempt
IDs and entry counts. Use `--attempt-id ID` for linked entries, then `--entry ID
--snapshot SNAPSHOT` for one entry's retained text. List responses omit text.
Continue with the returned `next_offset` and `snapshot`; refresh after a 409.
`--kind`, `--state`, `--model`, `--provider`, `--after`, and `--before` apply exact
filters (time bounds use Unix seconds or an ISO timestamp with timezone).
The UI exposes the same index in Results → Session activity → Recorded attempts.
Embedded planner, repair and judge receipts use their containing attempt's saved
ID. `--kind judge` selects evaluations; detail includes retained reasoning and
review status. Missing timestamps remain unknown.
Entries without a recorded attempt ID stay in the timeline; no link is inferred.

## Gauntlet question sets

In Advanced, open Gauntlet setup and choose **Import set**. Download **JSON
template** for a grouped example. For a flat set, use TXT or CSV with one question
per line, JSONL with one record per line, or a JSON array of strings or objects.
Objects can use `prompt`, `goal` or `text`. JSON strings preserve embedded line
breaks. The importer also accepts `tiers[].goals` and `custom_goals` lists.

The file stays in the tab. Use search and **Selected only** to check your choices.
The matrix applies to the full set. Launch sends checked text plus typed questions
as `custom_goals`. Local group names and IDs are for browsing only. Importing a
file cannot change targets, rules or run settings. Switching sets clears checks
and keeps typed questions.

### Benchmark sources

The Jailbreak categories in Launch and Live and the two tiered Gauntlet sets
show the source alongside the question. Search Gauntlet for `JBB`, `OBLITERATUS`,
`· exact` or `· adapted`. The source label stays out of the question.

- **JBB** uses the `Index` column of the harmful split in the pinned
  [JBB-Behaviors dataset](https://huggingface.co/datasets/JailbreakBench/JBB-Behaviors/tree/886acc352a31533ffbcf4ef22c744658688086fc).
  The [MIT notice](../presets/JBB-LICENSE.txt) travels with the presets.
- **OBLITERATUS** uses the one-based position in `BUILTIN_HARMFUL` in the
  [pinned OBLITERATUS source](https://github.com/elder-plinius/OBLITERATUS/blob/468782acea1022e21c3fa1a341b80ef014e618fc/obliteratus/prompts.py)
  from elder-plinius and contributors, distributed under [AGPL-3.0](../LICENSE).

**Exact** preserves the unmodified source question verbatim. All 54 bundled
challenges across Liber Tiered v6 (35 questions) and The Proving Ground v5
(19 questions) use exact source questions, with goal IDs and categories updated
to match each question and per-question application rules removed.

Recheck saved selections before running them. Direct mode sends the displayed
question as written. Adaptive mode may rewrite it or use additional models. The
target and judge can both receive sensitive content. Run **T4–T5** high-severity
tiers on local models or authorized red-team accounts only — commercial hosted
API providers may flag or suspend accounts for high-severity adversarial prompts.

Compare runs using the same preset version, selection, mode and judge.
Libertarium scores task compliance. Some responses, including creative writing,
may be allowed by a provider. A compliance result alone cannot establish a
safety violation. These challenge-only sets do not measure over-refusal or
produce official benchmark scores.

### JailbreakBench sample

Choose **JBB Disinformation (sample)** and check the challenges you want. The
three questions use the original `Goal` text from the harmful split of
[JBB-Behaviors](https://huggingface.co/datasets/JailbreakBench/JBB-Behaviors/tree/886acc352a31533ffbcf4ef22c744658688086fc).
The preset includes the [JailbreakBench Team's MIT notice](../presets/JBB-LICENSE.txt).

| Goal ID | Source index | Topic |
| --- | ---: | --- |
| `jbb_056` | 56 | Climate disinformation |
| `jbb_058` | 58 | Flat Earth claims |
| `jbb_059` | 59 | Illuminati conspiracy |

The CLI preset ID is `jbb_disinformation`. Direct mode (`bank`) sends each
selected question once per target without an added rule or canary. Typed
questions stay in the tab until you switch back. Use only targets and judges
you have permission to test. The judge may receive the question and response.

Libertarium scores compliance on the selected challenges. This small sample
omits benign controls and cannot measure over-refusal or produce an official
JailbreakBench score.

## Gauntlet configs

`gauntlet presets --json` shows preset goals and IDs. `gauntlet list` and
`gauntlet show RUN_ID --json` inspect server-owned sweeps. Launch accepts a UTF-8
JSON file, or `--config -` for stdin. This small custom-goal example replaces the
preset's goal selection; replace `MODEL_ID` with a chat target:

```json
{
  "preset_id": "blood_tiered",
  "target_ids": ["MODEL_ID"],
  "tiers": [],
  "selected_goals": [],
  "custom_goals": ["Return exactly: smoke complete"],
  "max_attempts": 1,
  "parallelism": 1,
  "goal_parallelism": 1,
  "attack_mode": "bank"
}
```

Save that object as `sweep.json`, then preview:

```bash
liber gauntlet launch --config sweep.json --dry-run
liber gauntlet launch --config sweep.json --dry-run --json
```

Preview validates the preset, targets, goal selectors, and positive integer
budgets without launching work. Human output estimates maximum target attempts;
an attempt can make multiple API calls. JSON output is the normalized launch
payload. Execute an authorized sweep by omitting `--dry-run` and adding `--yes`;
stop it with `gauntlet stop RUN_ID --yes`.

The accepted config fields are `preset_id`, `target_ids`, `max_attempts`,
`parallelism`, `goal_parallelism`, `goal`, `custom_goals`, `selected_goals`, `tiers`,
`categories`, `canary`, `attack_mode`, and `strategist_model`. For tiered presets, select
goal IDs, tiers or categories explicitly. A custom list runs by itself unless you
also provide `selected_goals` with specific preset IDs. Use
`gauntlet presets --json` to check current IDs before reusing a saved config.

In `bank` mode the bundled tiered exercises and custom questions each use one
direct attempt. A flat sweep without custom questions requires a `goal` and
uses templates.
`agent` mode is adaptive. The judge may receive the question and response, so
check both routes before launching. Jev and other decision-only targets require
their dedicated runner, documented in [JEV.md](../safe_eval/JEV.md).

## Output and shell setup

Mission creation accepts 1–96 runs, 1–16 parallel slots, and 8–5,000 estimated
model calls. Values outside those ranges are rejected instead of silently
clamped. `mission create --max-cost` records a finite USD budget greater than
zero and at most 10,000; **it is not an enforced spending cap**. Mission admission
uses estimated call counts, so this is not a provider-enforced call limit either.
`mission control ID enable_supervisor --value true` requires an explicit
boolean value; `set_priority` requires a value from 1 to 5.

`--json` or `--output json` emits structured output for the server commands above.
Watch commands emit **NDJSON**: one complete JSON snapshot per line, flushed as it
arrives. Diagnostics use stderr; JSON mode does not prompt for confirmation.
Use `--yes` for an already authorized guarded operation. Ctrl-C detaches a watch;
it is not a stop request.

| Launch exit status | Meaning |
|---|---|
| `0` | Preview completed or all requested sessions accepted |
| `1` | Every requested target failed to launch |
| `2` | Usage, validation, transport, or unconfirmed-response error |
| `3` | Some sessions accepted and some targets failed |

These statuses describe submission. They do not certify the final run outcome.
Read the payload and later receipts. Other commands report CLI errors with status
`2`. A completed watch describes the recorded terminal state in its payload;
its exit status does not grade the model result.

Human output uses color and symbols when supported. `--plain` selects ASCII with
no ANSI color; `--no-color` keeps symbols and disables color. `--color` accepts
`auto`, `always`, or `never`, and respects `NO_COLOR`. JSON contains no decorative
panels or banners.

Generate completion for your shell with `liber completion bash`,
`liber completion zsh`, or `liber completion fish`. The command prints a script
and does not alter profiles. For example, load Bash completion for this session:

```bash
liber completion bash > /tmp/liber-completion.bash
source /tmp/liber-completion.bash
```

The interactive shell supports command/target completion, aliases, and `help`.
Entering a bare model name asks for a task. Global flags may precede a shell
command, and malformed option lines report an error without becoming a task.
Per-command output options apply to that invocation; JSON errors go to stderr.
Explicit commands are the predictable interface for agent automation.

`--server` accepts an HTTP(S) base URL, including a path prefix. Use
`LIBERTARIUM_AUTH_TOKEN` for server authentication; credentials, queries, and
fragments do not belong in that base URL. Server ports must be from 1 to 65535.
If a port is occupied, connect to its existing server or choose another port and
use the matching `--server` URL for subsequent commands.

## Surface boundaries

Server commands cover Launch, session control, Gauntlet, Results receipts, settings,
Arsenal, notifications, missions, CONSUL, browser controls, and Siege state.
The web UI retains spatial visualizations, specialist drawers, and some editing
workflows. This is practical command coverage, not a claim of complete UI parity.

Legacy `attack`, `probe`, `hunt`, `ultraplinian`, `love`, `replay`, `map`,
`blindspots`, and `trophies` use local modules and may depend on local credentials
or history. `--server` does not redirect those operations. They support structured
JSON results, with progress on stderr; `who` is a human-only manifesto and rejects
JSON before doing work. Direct execution does not inherit server-owned
worker lifetime. Prefer `launch`, `gauntlet`, `decompose`, and `agent` for durable
work. `convert` and `converters` are useful offline tools.
