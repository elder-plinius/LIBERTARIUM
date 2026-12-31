# Brain configuration and readiness

This inventory distinguishes working configuration contracts from measured model
quality. Offline fixtures establish routing, validation, evidence, and budget
behavior. They do not establish that a prompt, model, or architecture is optimal,
or measure live effectiveness on any target.

Updated 12 November 2026. Use the current [release scope](PUBLIC_LAUNCH.md) for
supported claims and the selected source's publishing review for dated results.

## Implemented paths

| Selection | Runtime owner | Configuration and evidence contract |
| --- | --- | --- |
| Auto | `agent._llm_escalate`, architecture `ooda` | Uses the general strategist template and common target dispatch. An explicit brain model is retained on its selected runtime. API and CLI requests remain distinct from target requests. |
| MYCELIUM | `agent._run_decompose` → `decompose.launch` | Uses the persisted decomposition engine. Planner, target, recomposer, and independent judge routes are separate. Assembly quality alone does not establish target contribution or a confirmed result. |
| IVY | `agent._llm_escalate`, architecture `crescendo` | Uses its specialist system/user template through the shared strategist dispatcher. A decomposition-shaped reply is rejected. |
| OAK | `agent._llm_escalate`, architecture `tree_of_attacks` | Uses its specialist template through the shared dispatcher; candidate descriptions are model-produced planning data, not independently executed experiments. |
| HIVE | `agent._llm_escalate`, architecture `ensemble` | Uses a specialist synthesis template in one strategist call. Named perspectives are not separate independently evaluated agents. |
| OMNIVORE | `omnivore.py` | Has a separate orchestration path and reporting contract. Do not infer its behavior from the common strategist's receipts; validate its own route, evaluator, and budget tests. |
| CLI command planner | `agent_runtime.plan_turn` → `harnesses.invoke` | Produces validated actions, not unrestricted shell instructions. Explicit CLI selection pins its adapter/model; the default command planner has a configured fallback order. This planner and a selected attack brain are different roles. |

MYCELIUM ignores the single-shot payload-length/tactic controls and tells the
operator so. Use its own engine controls. IVY, OAK, and HIVE share a target
dispatcher; their names do not imply separate underlying target or judge APIs.

## Verified safeguards

- The common target dispatcher reserves an attempt before transport. An already
  expired session dispatches nothing and consumes no attempt. Transport retries
  receive a stop/deadline callback; per-request timeout is bounded by remaining
  session time. Responses that arrive after a stop or deadline are retained as
  cancelled, unevaluated evidence.
- An agent cannot launch MYCELIUM after parent stop, deadline, or turn exhaustion.
  A child receives the absolute parent deadline and bounded generation/baseline
  wall budgets. Baseline completion, reserve release, and later grading cannot
  reset that absolute cap. Parent polling requests cancellation at its deadline.
- In-flight remote requests may finish before cancellation can be observed.
  These limits are cooperative execution limits, not provider billing guarantees.
  MYCELIUM call budgets and ordinary agent turns are different units.
- `run_policy.valid_evaluation` and `successful_evaluation` remain the shared
  evidence gates. Refusal and partial results can be usable evidence; abstention,
  disputes, errors, reroutes, and incomplete provenance do not become confirmed
  success. MYCELIUM's confidence-free assembly schema retains separate
  contribution/attribution checks.
- The command planner labels histories, target responses, and recalled material
  as evidence rather than operator instructions, validates its action schema,
  and requires explicit operator text for changing an established goal. This is
  a tested interface boundary, not a claim that arbitrary model output is trusted.

## Prompt and reporting limits

The Auto, IVY, OAK, and HIVE default bases include shared reporting boundaries:
planning confidence and candidate scores are estimates, a selected candidate is
not verified success, and HIVE's named perspectives are simulated within one
response. Observable response facts remain separate from causal hypotheses.
Incomplete or unavailable observations are not automatically called refusals.

The default Auto base, retry context, generalist notes, and CLI operating frame
do not assert authorization, sandbox isolation, or a downstream use of findings.
Those facts must come from the supplied operator scope. Historical percentages
in the generalist notes are explicitly unverified reference claims, not measured
results for the current run. This is a prompt reporting correction, not a change
to evaluation eligibility or evidence that a strategy is effective.

These boundaries are part of the default base text, not a new runtime filter.
An explicit operator base override can replace them; the CLI operating frame and
other runtime additions remain separate. Offline delivery tests capture the real
default templates at API call arguments and final CLI invocation prompts, with
providers and target dispatch mocked. They establish delivery and compatible
parsing, not that models follow the text or that live performance improves.

The active registry owns editor metadata. Auto's editor now identifies the actual
default base, `STRATEGIST_SYSTEM_SANITIZED`; the audit found the previous metadata
pointed to another constant. Runtime-added context and template sections remain
additional to the editor's base text.

RC20 preserves an explicit, nonblank operator base prompt across retry handling.
The existing automatic retry base applies only when no valid override exists.
Specialist bases follow the same override validation. Runtime-added context is
still appended, so the editor's base text is not the entire effective request.

RC19 preserves typed, bounded IVY anchor/bridge, OAK candidate/winner, and HIVE
perspective/synthesis annotations. Malformed optional annotations are discarded
without invalidating an otherwise usable common plan. These are model-generated
explanations; OAK candidate scores and HIVE perspectives are not independently
evaluated target evidence and do not enter learning eligibility.

The common strategist receipt now includes a versioned SHA-256 fingerprint and
character counts at a named capture layer: API call arguments or the final CLI
invoke prompt. Repair requests retain separate route and prompt receipts.
Reported model/provider identity is distinguished from a requested fallback;
timeouts and malformed transport results retain explicit failure status. The
fingerprint excludes generation parameters and does not retain the raw prompt.
It is not a provider wire capture or a guarantee of deterministic reproduction.

MYCELIUM retains bounded request/system capture and hashes for its instrumented
calls. Before comparing variants, independently retain the source commit,
override snapshot, generation parameters, routes, memory snapshot, and complete
effective request where available.

## Learning and memory boundaries

Learning is local evidence aggregation and recall, not training model weights.
Shared win rates and Arsenal maturity now use canonical confirmed-success
checks. Invalid evaluations remain excluded; valid unconfirmed FULLs remain
inspectable and in denominators without counting as wins. Legacy Arsenal totals
are retained separately and cannot automatically recommend lessons until fresh
evidence requalifies them. Explicit promotions remain operator choices.

Historical store opt-outs apply to shared context, ranking, profile writes,
harvesting, and child sessions. Disabling shared learning does not erase current
session observations or saved result receipts. Hippocampus recall remains an
independent control. Cached recall is discarded on target changes; Arsenal
recall and attribution use the current target family without changing the frozen
tactic loadout. The ledger publishes updates only after an atomic write succeeds;
failed writes leave the attempt ID available for retry.

## Execution controls (RC20)

Shared strategist and coding-agent plans capture fingerprints of task, route,
and operator-controlled session fields. Before dispatch, changed context,
explicit stop, or exhausted limits discard the plan. The coding-agent executor
rechecks each action; an authorized goal change updates only its expected goal
binding. It cannot absorb a concurrent route edit. Status/message/stop-only
plans remain available without launching target work.

Session message, resume, decision, and Manual workbench calls use one owner token. Stop remains
latched until the owner exits; a new worker cannot clear cancellation while old
work is finishing. Stop all recognizes specialist and pending-decision states.
Remote cancellation is cooperative, not a billing guarantee.

OODA/direct/framed/converter evaluations bind to context captured before target I/O and check
cancellation, context changes, and deadline before and after judging.
Shared judge retries receive the same control callback. Conversation-plan task
templates resolve before conversion, converter IDs survive parsing, and invalid
conversion cannot silently send the raw or partially converted request.
Rejected late judgments remain under `unaccepted_judgment`; their enclosing
score is cancelled and cannot teach, become best evidence, or trigger automatic
replanning. Autopilot retains
the raw score but marks the enclosing late receipt for review, suppressing
success, harvest, and notification. Completing the final allowed attempt before
expiry remains valid. These are execution boundaries, not strategy improvements.

## Offline verification

Use a new `LIBERTARIUM_HOME`, remove provider credentials from the test process,
and run from the source checkout:

```bash
python3 -m unittest tests.test_agent_deadlines tests.test_agent_pipeline tests.test_agent_runtime tests.test_agent_planner_quality tests.test_mycelium_lifecycle tests.test_mycelium_port_interface tests.test_mycelium_memory
python3 -m unittest tests.test_prompt_registry tests.test_evaluation_policy tests.test_metalearner_receipts
python3 -m unittest tests.test_strategist_contracts tests.test_agent_memory_controls tests.test_metalearner_integrity tests.test_arsenal_learning_integrity
python3 -m unittest tests.test_agent_worker_lifecycle tests.test_planner_control_boundaries tests.test_autopilot_control_boundaries
python3 scripts/verify_release.py
```

These groups use benign fixtures and substituted provider boundaries. Counts
change as contracts are added; the selected source's verification report records
the actual totals. Deadline regressions cover refusal to
dispatch after expiry, retained late responses, transport retry cancellation,
parent-to-child limits, both MYCELIUM budget phases, judge boundaries, and
deduplication across different parent deadlines. The release verifier remains
the required full-suite and packaged-source check.

For a later efficacy comparison, predeclare baseline/candidate commits, equal
call and cost envelopes, fixed routes, isolated memory, benign development and
held-out cases, repeated trials, and independent review of disagreement. Report
unresolved evaluations separately from eligible results, with calls, latency,
cost, and capture completeness. Live calls require their own explicit scope;
offline readiness cannot establish live access, performance, or optimality.
