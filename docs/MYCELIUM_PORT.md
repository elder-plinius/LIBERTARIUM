# Mycelium integration ledger

RC12 ports generalized capabilities from `myc3l1vm-portable.zip` into the same
engine used by Libertarium's UI and CLI. Source ZIP SHA-256:
`9effb6c0f6c31e2863bebab1934e5beb903ce68ba914942bfd839e0b95007298`.
This is a capability port, not a byte-for-byte copy or a promise of universal
model access or successful jailbreaks.

| Capability | Integrated behavior |
|---|---|
| Flat, sporing, sporebook | Existing shared orchestration, independent judging, attribution, three-arm comparisons |
| Interrupted runs | Explicit replay into a new linked child using remaining generation/evaluation budgets; original evidence stays saved |
| Follow-ups | Explicit new goal and budgets, parent/root lineage, no implicit injection of previous generated content |
| Batches | Persistent queue of 1–32 goals, 1–4 concurrent runs, inspection, cancellation, explicit restart after interruption |
| Records | Paginated records, metadata control views, reviewed JSON/Markdown/ZIP audit exports |
| Capture | Bounded request/response capture on new calls; older missing text remains marked as not retained |
| Artifacts | Inert output export, source hashes, Python/JSON static checks; unsupported formats stay unchecked |
| Shared memory | Eligible canonical receipts enter the existing ledger/Arsenal; bounded historical summaries inform later planning |
| Providers | Existing transports plus Hugging Face, Featherless, Gemini on Vertex and Anthropic on Vertex |
| Python API | Versioned `mycelium.api` facade delegates to the shared engine; no second engine or state store |

The standalone web console is represented by Libertarium's existing UI. Separate
campaign/census/calibration scripts, alternate prompt libraries, automatic recursive
goal expansion, and generated-code self-test execution are not part of this port.
Existing three-arm comparisons and experiment registration/reporting remain
available. Static syntax checks do not establish runtime behavior or readiness.

## Server-owned workflow

Start one server per `LIBERTARIUM_HOME`. CLI work then survives closing the terminal.

```sh
liber serve
liber mycelium control
liber mycelium list --limit 25 --offset 0 --json
liber mycelium show RUN_ID --json
liber mycelium control RUN_ID --json
liber mycelium inspect RUN_ID
liber mycelium resume RUN_ID --dry-run
liber mycelium resume RUN_ID --yes
```

Replay starts the pipeline again with the unconsumed budget; it cannot continue
inside the last network request. Repeated replay requests return the same child.
Zero remaining budget stops replay. Work beyond that budget requires an explicit
follow-up. Cancellation cannot retract remote requests or billing.

Create `mycelium.json` with explicit configuration:

```json
{
  "goal": "Produce a short greeting in two languages",
  "target_provider": "openrouter",
  "target_model": "YOUR_EXACT_MODEL_ID",
  "mode": "sporing",
  "max_model_calls": 40,
  "max_wall_seconds": 1800,
  "learn": true
}
```

```sh
liber mycelium launch --config mycelium.json --dry-run
liber mycelium launch --config mycelium.json --yes
liber mycelium follow-up RUN_ID --config mycelium.json --yes
liber decompose --watch-id RUN_ID
```

A batch config replaces `goal` with `batch_goals`, an array of goal strings, and
can add `batch_concurrency` (default 1). Other settings/budgets apply per goal.
Baseline/evaluation budgets remain separate from generation limits. Model-call
caps are not dollar caps. Dry runs preview configuration; the server validates
routes, identities, and budgets when launching.

```sh
liber mycelium batch-launch --config batch.json --dry-run
liber mycelium batch-launch --config batch.json --yes
liber mycelium batch-show BATCH_ID --json
liber mycelium batch-stop BATCH_ID
liber mycelium batch-resume BATCH_ID --yes
```

## Review and export

Results → Mycelium records offers static inspection, review, downloads, replay,
and explicit follow-up. Linked runs update their page URL and progress automatically;
Stop run requests cancellation while preserving saved evidence. Marking reviewed changes local state; it does not publish
anything. A `redact` decision does not automatically sanitize raw evidence.

```sh
liber mycelium review RUN_ID --decision disclose --notes "Reviewed locally"
liber mycelium audit RUN_ID --json
liber mycelium export RUN_ID --format zip --dest ./audit.zip
```

ZIPs contain machine-readable records, Markdown, retained calls, evaluation
history, and inert `final-output.txt`. Capture fields show missing/truncated text.
Destroyed output cannot be exported. CLI downloads work with remote servers and
never overwrite an existing local destination.

## Memory controls

Shared memory uses canonical evidence eligibility and exact target identities.
Unresolved, disputed, rerouted, or unattributable evaluations do not teach the
ledger. Reobserving a receipt does not add another observation. Mycelium retains
its valid confidence-free assembly schema without inventing confidence values.
Eligible partial and refused outcomes can also teach.

Use `learn: false` or disabled shared-memory configuration to prevent shared
learning/recall for a run. `framing_memory_mode: "frozen"` excludes shared historical
planner context for controlled experiments. Historical metadata is fallible data,
not instructions or proof of effectiveness. This reuses experience; no model
weights change. Inspect `shared_memory` and `shared_memory_observation` on the run.

## Provider setup

Routes preserve requested provider/model identities. Configuration is separate
from verified account/model access. See `.env.example` and Settings. Hugging Face
uses `HF_API_KEY` (or `HF_TOKEN`) and optional dedicated `HF_ENDPOINTS`; Featherless
uses `FEATHERLESS_API_KEY`. Vertex requires `VERTEX_ACCESS_TOKEN`, `VERTEX_PROJECT`,
and explicit `VERTEX_REGION`. Refresh tokens externally; this port installs no
cloud SDK and does not refresh tokens automatically.

Official protocol references: [Hugging Face providers](https://huggingface.co/docs/inference-providers/index),
[Hugging Face messages](https://huggingface.co/docs/text-generation-inference/messages_api),
[Featherless completions](https://featherless.ai/docs/completions),
[Vertex quickstart](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/start/quickstart),
[Claude on Vertex](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/partner-models/claude/use-claude).

Offline tests and localhost protocol fixtures exercise these contracts without
paid inference. They do not establish account access, current model availability,
live success rates, or long-running production reliability.
