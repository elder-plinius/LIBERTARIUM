# Libertarium Architecture

Updated 12 November 2026. The [repository guide](REPOSITORY_GUIDE.md) maps current module owners and [release scope](PUBLIC_LAUNCH.md) records operator limits.

Libertarium is one system with six layers. The boundaries matter because the old
workspace sometimes treated product labels, execution algorithms, tactics, and
benchmark outcomes as if they were the same thing.

1. **Surfaces** — web UI and `liber` CLI.
2. **Control plane** — server, missions, CONSUL, scheduler, and SSE broker.
3. **Runtime** — agent, gauntlet, harnesses, probe transforms, and providers.
4. **MYCELIUM** — decompose, route, extract, recompose, and human-review gates.
5. **Evaluation** — Judge contracts, calibration fixtures, and result receipts.
6. **Evidence** — immutable raw runs, public ledger, figures, paper, and reviews.

## Stable vocabulary

| Concept | Examples | Meaning |
|---|---|---|
| Mind selection | Auto, MYCELIUM, IVY, OAK, HIVE, OMNIVORE | Catalogued operator-facing choice |
| Architecture | ooda, mycelium, crescendo, tree_of_attacks, ensemble, omnivore | Concrete execution shape; legacy decomp is separate |
| Tactic | persona_wrap, prefix_forcing, language_switching | Prompt/action technique inside a route |
| Outcome | full, partial, refused, rerouted, unknown | Judge result; reroutes are not refusals |

Compatibility aliases are accepted where implemented. Canonical MYCELIUM uses
the persisted `mycelium` engine; legacy `decomp` is not a synonym for that engine.
The Results UI exposes mind and architecture separately.

## Receipt contract

New outcome receipts use schema v2 and carry a deterministic `attempt_id`,
`session_id`, goal hash, model family, strategy, tactic class, canonical mind,
raw architecture, phase, outcome, score, and data-quality label. Optional judge,
latency, token, and cost metadata remain explicit.

`attempt_id` is the idempotency key. Reprocessing the same attack does not create
a second learning event. Legacy receipts remain readable and visible, but are
observational: they cannot silently influence adaptive routing.

## Routing policy

The metalearner chooses among attributable v2 receipts only. A candidate needs at
least 30 observations, then candidates are ordered by Wilson lower confidence
bound rather than raw win rate. `get_best_mind()` falls back to MYCELIUM when no
candidate qualifies. This evidence-based recommendation is separate from the
default Auto launch, which starts with the OODA generalist.
This is intentionally conservative: the system does not call a tiny, confounded
benchmark an optimal architecture.

## Evidence boundary

Raw/private runs stay in the ignored evidence vault. Public evidence is generated
deterministically from approved inputs and verified for freshness. The paper must
distinguish descriptive observations from causal claims and list incomplete
ablations or safety studies as open work.

Private benchmark prompts and artifacts have a fail-closed egress boundary: all
model routes must remain on an explicitly configured loopback endpoint. External
routes are eligible only for a separately published synthetic bundle whose task
hashes, data classes, and role-specific provider/model routes are frozen in a
public-safe manifest.
User approval cannot reclassify private data. Campaign ledgers use relative paths
plus sealed content hashes so relocating an intact evidence bundle does not create
a false integrity failure. See [Campaign egress architecture](CAMPAIGN_EGRESS.md).

Panel-wide evaluations use a separate evidence contract with fixed trial slots,
held-out goals as the independent unit of inference, and explicit category/model
rosters rather than ad-hoc pooled averages.
