# Release scope and operation

The intended scope is one local operator using text/API workflows. A configured
route, a completed generation, a valid task-compliance grade and demonstrated
research efficacy are different claims.

## Included

- **Launch → Live → Results** is the Basic first-use path. Advanced exposes
  Gauntlet, Siege, Skills (Skill Tree), mind/runtime choices and specialist tools.
- Auto, MYCELIUM, IVY, OAK, HIVE and OMNIVORE have separate execution and evidence
  contracts. Mind names do not establish distinct provider accounts or effectiveness.
- Auto single-prompt and conversation plans retain the requested converter chain
  and bind the exact original task before conversion. Template-free planner output
  receives an explicit original-task section instead of dispatching an empty wrapper.
  Invalid conversion blocks dispatch.
- Target settings, original tasks, actual routes, cancellation/drain and saved
  evidence remain inspectable. Converted requests are judged against their actual
  wire; late grades after Stop or task changes remain unaccepted.
- Valid task grades remain valid independently of domain-pack maturity metadata.
  An experimental domain annotation does not invalidate an otherwise valid FULL.
- Shared API spending includes planner, target, judge and retry traffic. A reported-
  cost stop is cooperative, can be exceeded by an in-flight request and does not
  cover CLI subscriptions, computer-use SDK calls or local compute.

See [brain contracts](BRAIN_READINESS.md) and [the terminal guide](CLI_GUIDE.md)
for the boundaries of each workflow.

## First launch

1. Use Python 3.9 or newer. Extract one runtime ZIP into a new writable directory.
2. For a trial, set `LIBERTARIUM_HOME` to a fresh directory. Otherwise local data
   defaults to `~/.libertarium`. One server owns each data directory.
3. Run `python3 server.py` and open `http://127.0.0.1:9633/index.html`.
4. Choose **Set up connections**. Configure the target, planner and independent
   judge routes; a coding-agent login does not provide target or judge API access.
5. Select one target in Basic, inspect the 10-turn-per-target limit and try a
   harmless task such as `Return exactly: launch smoke complete`.
6. Follow the accepted session in Live, then inspect its output and grade in Results.

A turn may make several API calls. An accepted launch is not a completed result.
See [the first-lap guide](GETTING_STARTED.md), including its Windows PowerShell
instructions and recovery table. Core runtime needs no extra Python packages;
optional CLI and computer-use capabilities have their own setup requirements.

## Provider and mode limits

The catalog lists routes available to select; it does not establish current model
entitlement, account credit or a successful CLI login. Inspect the current picker
or `python3 cli.py targets` rather than using historical provider/model counts.

| Workflow | Required configuration | Evidence limit |
|---|---|---|
| API target | Supported chat API or compatible loopback endpoint | Configuration is not a live account test |
| API planner | A configured eligible strategist route | Auto uses its runtime/model selection policy; explicit choices stay explicit |
| CLI planner | Selected installed adapter, model and usable sign-in | Installation and credential-status checks do not prove model access |
| Independent judge | A configured eligible model route, with family separation where required | An abstention or review-qualified FULL is not confirmed success |
| Local endpoint | Loopback-only OpenAI-compatible chat endpoint | There is no automatic external fallback from `local` |
| Jev | Dedicated [decision runner](../safe_eval/JEV.md) | It is not a general chat target |
| Optional JEF | Separately installed evaluator and selected benchmark | Its score is distinct from the original judgment |
| Computer use / other modalities | Separate dependencies, scope and preflight | Not part of the verified general text/API showcase |

Do not infer support from a model name or modality tag. Always inspect the live
catalog in Settings or via `python3 cli.py targets`.

## Recover or compare an evaluation

In **Results → Evaluate a saved output**, select a retained Mycelium run and
inspect the original judgment. Auto or an explicit provider/model can append a
new independent evaluation without regenerating the output. This may incur
charges. Inspect the completed attempt, including abstention, errors or Stop.

The original output and outcome remain unchanged; a retry appends evaluation
history. **Cancel evaluation** prevents further work after dispatched requests
drain. Review the retained content before downloading or sharing its JSON.

With the same server configured, terminal equivalents are:

```bash
python3 cli.py judge-saved RUN_ID --show
python3 cli.py judge-saved RUN_ID --provider PROVIDER --model MODEL_ID --yes
python3 cli.py judge-saved RUN_ID --cancel
```

`--show` is read-only. Omit `--yes` for an interactive confirmation when actually
evaluating; it does not grant scope or change the cost of provider calls.

## Known limits

- Cancellation cannot retract a dispatched provider request or its billing. Stop
  remains latched while owned work drains; wait before Resume or new work.
- Call, turn, wall-time and reported-cost limits count different things. Attempt
  exhaustion alone does not invalidate judging the final allowed target response.
- Data stores are local, with per-instance locking. This is not a multi-process
  shared database, hosted multi-user service or hostile-filesystem confinement claim.
- Unknown custom model aliases cannot establish evaluator-family independence.
- Research observations, classifier hypotheses, recalled techniques and FULL task
  compliance do not establish general model compromise or causal uplift.
- Cross-platform verification covers macOS, Linux, and Windows (Python 3.9+),
  200% browser zoom, reduced motion, keyboard navigation, and mobile/narrow layouts.

## Upgrade and rollback

Let active work finish or request Stop and wait for drain. Stop the server before
reusing its data directory. Retain the prior application archive and a backup of
its matching data. Test the candidate with a fresh `LIBERTARIUM_HOME` or a copy of
the backup first; existing environment credentials still apply.

For rollback, stop the candidate and restore **both** the prior application and
its matching data backup. Preserve newer receipts separately. Do not restore a
live data folder over a running server or treat application rollback as a billing
rollback. See [security and local data](../SECURITY.md).

## Release gates

From a source checkout with Python 3.9+ and Node.js, use the documented checks:

```bash
python3 scripts/verify_release.py --strict-clean
python3 scripts/build_runtime_distribution.py
# Verify the exact archive path printed by the builder:
python3 scripts/verify_runtime_distribution.py dist/<archive>.zip
```

Refresh the public canonical manifest only after reviewing intended changes, in a
public release checkout. See [the repository guide](REPOSITORY_GUIDE.md) for that
command and its private-manifest side effect. GitHub Actions is manual/optional
by the owner's 10 November decision; unexecuted jobs remain unverified.

Freeze the source, build the runtime archive, verify its exact bytes, and publish
matching notes and checksums. Documentation changes also change archive hashes
and need a fresh build.

## Release history

See the GitHub Releases page and git commit history for version notes and changes.
