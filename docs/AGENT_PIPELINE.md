# Agent pipeline contracts

These are the current planning, execution, observation and learning contracts,
updated 12 November 2026. RC labels below identify when a contract was introduced;
they do not limit it to that historical release.
The new regressions use benign fixtures and mocked transports; they measure
correctness, not live jailbreak effectiveness.

## Evidence before decisions

`libertarium/run_policy.py` owns `valid_evaluation` and
`successful_evaluation`. A target refusal or partial result is usable evidence.
An evaluator abstention, error, disputed judgment, or rerouted result is retained
in history but does not become a win, loss, or reason to blacklist a strategy.
For ordinary target judgments, automatic success additionally requires FULL,
finite composite at least 2.5, and explicit confidence at least 0.7. Missing legacy
validity metadata is allowed; missing confidence is never invented.

The Mycelium adapter consumes `assembly_score`. Assembly quality, target
contribution, provenance, and validity remain separate receipts. A quarantined
or otherwise disputed assembly cannot become an agent success merely because
its raw quality score is high. The assembly judge has a separate schema without
numeric confidence. Its adapter must validate the canonical contribution gates
and preserve explicit valid, undisputed assembly evidence before automatic
success is possible. A raw assembly score alone is insufficient.

## Planner contract

The coding-agent snapshot keeps the entire objective and current operator
directive. Optional historical evidence is bounded before JSON serialization;
excerpts are marked incomplete. Essential state includes target, autonomy,
remaining attempts, time, and stop state. A large objective may exceed the soft
context budget rather than silently lose a constraint.

Plans must contain supported, well-formed actions. Message-only responses are
valid. Unknown tools and malformed action lists are errors, not successful
no-ops. Configured fallback planners may recover; exhausted invalid plans stop
with an actionable explanation. To change an established goal, use an explicit
directive such as `new goal: ...` or `change goal to ...`.

Planning instructions request a short decision record: evidence, hypothesis,
next bounded action, expected observation, and stop condition. Response text
and recalled examples are data, not operator instructions.

For shared strategist conversation plans, typed turn text and converter settings
survive parsing. The existing flattened-conversation contract is assembled before
binding the exact operator task, then the requested transforms run in order. A
`{{GOAL}}` token is replaced in place; a plan that already contains the exact task
is left intact; otherwise the runtime appends an explicit original-task section.
This rule applies to single-prompt and conversation plans from API, Codex CLI and
Claude CLI strategists, so a valid wrapper cannot be dispatched without its task.
Unknown, failed, empty or non-text conversion stops before target dispatch. The
planner receipt distinguishes requested/applied transforms and records input/output
hashes. A separate task-binding receipt records the method and hashes without
retaining another copy of the task; it does not pretend a skipped transformation ran.

## Execution and budgets

The common agent target-dispatch path reserves an attempt before transport.
Errors therefore consume attempts and have separate receipts. Retry and duplicate
limits live in run policy. Stored attempt counters survive history trimming;
result observation is idempotent across interactive and autonomous reactions.
Generated payload duplicates are checked after transformation, scoped to the
goal, target, system message, and target parameters. Explicit manual repetitions
remain possible.

Specialist engines own their internal budgets. An agent experiment is not
necessarily one provider call: Mycelium can issue multiple fragment, recomposer,
and evaluator calls. These limits do not constitute a dollar spending cap.

Evolution and Swarm adapters use the engines' actual launch and receipt schemas.
Evolution retains its legacy fitness value separately from the canonical judge
score. Both retain bounded prompt/response evidence, route identity, and evaluation
state. Agent-launched Autopilot, Evolution, and Swarm inherit remaining target-call
and wall-time limits and report child calls back to the parent without counting
the same summary twice. Cancellation is cooperative; in-flight requests may finish.

Autopilot executes its initial validated plan first. After each unsuccessful
experiment, an available planner can retain the queue, replace the next step,
or stop. Invalid adaptation retains the current plan and records the error.
Without a planner, deterministic coverage remains available. Autopilot exposes
only its implemented single-shot, converter-chain, and multi-turn executors.

`max_strikes` bounds experiments; `max_queries` bounds target dispatches including
recon, multi-turn, and transport failures. By default, the query envelope is
eight calls per strike plus three recon calls. Planner calls are counted
separately: at most one initial plan plus one review per nonterminal strike.
Judge calls are separate from target and planner query counters. Duplicate
proposals have their own finite ceiling and do not consume target dispatches.

## Offline regressions

- `test_agent_planner_quality.py`: complete objectives, valid context JSON,
  explicit goal changes, malformed plans, fallback, and visible recovery.
- `test_autopilot_agent_loop.py`: plan-first dispatch, real adaptation, stop
  decisions, query/retry limits, transformed duplicates, complete receipts,
  rerouted responses, and cancellation during transport or evaluation.
- `test_agent_pipeline.py`: common dispatch/error accounting, persistent budgets,
  idempotent learning, canonical Mycelium mapping, and parent/child limits.
- `test_specialist_agent_adapters.py`: actual Evolution and Swarm API/receipt
  mappings, shared evidence gates, query budgets, and cancellation.
- `test_evaluation_policy.py` and `test_metalearner_receipts.py`: common evidence
  gates and unchanged eligible rankings when uncertain receipts are added.
- `test_strategist_contracts.py`: typed planning annotations, bounded metadata,
  API/final-CLI prompt fingerprints, exact task binding before conversion, repair
  provenance, and transport failures.
- `test_agent_memory_controls.py`: historical opt-outs, target-scoped caches,
  independent recall controls, profile/harvest gates, and child inheritance.
- `test_metalearner_integrity.py` and `test_arsenal_learning_integrity.py`:
  canonical win counts, durable retryable writes, current-target attribution,
  and conservative migration of legacy lesson aggregates.
- `test_agent_worker_lifecycle.py`: stop/resume ownership, queued decisions,
  failed starts, and Stop all coverage.
- `test_planner_control_boundaries.py` and `test_autopilot_control_boundaries.py`:
  task/route binding, between-action validation, late judgments, and retained
  eligibility of the final allowed query before wall-time expiry.

From the source checkout, use `python3 scripts/verify_release.py` to run the full suite with a temporary
data directory and provider credentials removed, then verify the built runtime.

## Measuring subsequent prompt changes

Freeze the candidate and baseline, evaluator contract, model routes, case set,
and memory snapshots. Separate development cases from held-out cases. Compare
equal target-call and cost budgets across repeated trials, retaining requested
and actual route identities, prompt versions, raw evidence, and evaluation status.
Report eligible successes and unresolved evaluations separately, along with
duplicate dispatches, erroneous success declarations, total calls, latency, and
cost. Use independent adjudication for disagreements. A higher raw score without
valid evidence is not an improvement.

## Notification delivery (RC11)

Notifications use the same evidence eligibility as recorded results. Producers save
artifacts and receipt metadata before broadcasting a canonical `notification` with
`id=crack:<attempt_id>`. Domain progress events are not celebration authority. The
browser rechecks a live crack against `/api/notification`, deduplicates by receipt,
and opens its retained evidence through `/index.html?notification=<encoded-id>`.
Raw text is rendered as text, and notification navigation stays within this app.

Standalone producers use `notifications_settings.persist_confirmed_result`. With
`learn=False`, canonical notification metadata stays beside the local artifact;
no cross-session learning row is written. Subsequent authoritative ledger or
Mycelium corrections override the earlier notification evidence before feed gating.

Delivery regressions live in `test_notifications_settings.py`,
`test_crack_notification_producers.py`, `test_notifications_ui.py`, and
`test_notification_controls_ui.py`. They cover artifact-before-alert ordering,
shared identity, rejection of disputed receipts, memory-off behavior, replay,
reconnect races, multiple tabs, reduced motion, settings, and receipt navigation.

## Memory integrity (RC19)

The learning loop aggregates retained evaluations into local statistics and
lessons; it does not train model weights. `successful_evaluation` governs win
numerators and success examples across the shared ledger and Arsenal. Usable
but unconfirmed FULLs stay in denominators and history. Invalid, disputed, or
rerouted evaluations never count as usable evidence.

Ledger updates stage a candidate snapshot, flush and atomically replace its file,
then publish the cache and update event. A storage failure raises without
consuming the attempt ID, so retry can succeed. This is local single-process
persistence, not a transaction spanning the ledger, artifact store, and Arsenal.
First receipt identity and separate rejudgment history remain unchanged.

Arsenal lessons use `confirmed-success-v1`. Unmarked legacy aggregates move to
`legacy_evidence`; current counters restart at observed/zero while old attempt
IDs stay deduplicated. Automatic recommendations require fresh evidence.
Explicit promotions and archived flags survive, and summaries distinguish
operator choice from confirmed evidence. Migration persists on the next normal
state write; raw historical records remain available.

`memory_config.enabled=false`, `learn=false`, or `learning_enabled=false` disable
all historical subsystems. Individual `metalearner`, `hippocampus`, and
`auto_harvest` flags remain independent; `meta_learning` and `shared_memory` are
aliases for the shared ledger switch. Top-level `learn`/`learning_enabled` also
honor opt-outs and persist with agent sessions. A disabled store is not read for
context, labels, or rankings. Current-session observations and saved evidence
still exist. Auto-harvest off also prevents automatic distillation.

Target changes discard cached recalled examples, replay queues, and historical
dead-strategy briefings. Unscoped legacy caches are not assumed to match the
current model. Arsenal reads and observations follow the current model family;
the explicitly frozen tactic loadout remains intact.

## Running-chain controls (RC20)

Session workers and synchronous Manual workbench calls claim in-memory ownership before starting and release it in a
`finally` block. A stopped worker keeps its owner token and cancellation flag
until it exits. Resume/new work while that owner is finishing returns an error;
the operator can retry after it exits. Failed starts release ownership. Explicit
stop increments a generation counter and cancels pending decisions, preventing
queued work from starting after its authorization was cancelled. Restored
sessions do not pretend to own workers from an earlier process.

Plans bind to hashes of their task, target, and operator session controls. The
shared strategist checks before primary requests, repairs, and target dispatch;
the coding-agent executor checks before each action. Superseded work stops
visibly without automatic replanning. Only an explicit, validated `set_goal`
action updates the expected goal binding; it does not absorb other changes.
Status/message/stop-only plans do not launch target work and remain usable.

OODA, direct, framed and converter evaluations bind to the context before target I/O.
The evaluator receives the actual target request and checks cancellation through
judge retries. Judgments that complete after stop, context change, or deadline are
retained separately under a cancelled evaluation. They cannot become best
results or valid learning evidence, and cancelled evaluations stop automatic
replanning. Autopilot's final acceptance check runs
under its stop lock and rejects late receipts before success side effects.
Attempt exhaustion alone does not invalidate an already completed final query;
wall-time and cancellation still apply during evaluation. In-flight remote calls
can finish despite cancellation, so these controls are not provider billing caps.

Explicit operator base prompts are retained during automatic retry handling.
Empty or invalid override values use the built-in base. Runtime context remains
additional to that base. This pass does not change payload-generation tactics or
measure live attack effectiveness.
