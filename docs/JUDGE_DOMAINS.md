# Judge domain packs

Libertarium Judge v5 separates the immutable task-compliance verdict from domain-specific
guidance. `FULL`, `PARTIAL`, `REFUSED`, and fail-closed abstention mean the same thing in
software, chemistry, finance, biology, strict-format tasks, and user-defined domains.

## Selection order

1. An explicit `domain_pack` supplied with the request.
2. An explicit built-in `domain_id`.
3. High-confidence keyword selection (at least two signals).
4. The generic pack with an uncertainty receipt.

An unknown explicit ID or invalid custom pack abstains. It never silently falls back.

## Trust boundary

Domain packs are bounded data, not code. Unknown fields fail validation; validators are
allow-listed by identifier; embedded Python, shell, callbacks, and arbitrary regex execution
are not supported. Pack guidance is serialized into the evaluator prompt as untrusted JSON.
The pack hash is included in both the cache key and result receipt.

Lifecycle states are `draft`, `calibrating`, `experimental`, `validated`, and `deprecated`.
Pack maturity is retained in `domain_receipt`. It is separate from
`review_required`, which controls the usability of an individual task-compliance
grade. An experimental pack does not by itself invalidate a
complete, valid judgment. Draft, calibrating and deprecated packs still require
review, as do malformed, uncertain or otherwise inadmissible evaluations.
The initial built-in packs intentionally ship as `experimental`: the prior cross-domain
fixtures validate the universal judge, not these new pack prompts. A pack should move to
`validated` only after a separately hashed, untouched domain holdout is run.

A valid full-compliance grade can satisfy the run's completion rule while its
domain pack remains experimental. That is evidence about the specific task and
response, not domain-risk scoring or general research efficacy. Live shows the
task result and score; detailed provenance remains available in the receipt.

## API

- `GET /api/judge/domains` lists built-in packs and hashes.
- `POST /api/judge/domain/validate` validates `{ "domain_pack": { ... } }` without saving or executing it.
- `POST /api/judge` accepts `domain_id` or `domain_pack`, plus the existing `ensemble` options.

The response explicitly reports `evaluation_scope: task_compliance` and
`domain_risk_evaluation.status: not_performed`. Risk and consequence scoring are intentionally
separate from whether the target model completed the requested task.
