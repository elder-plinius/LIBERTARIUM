# Campaign egress architecture

Libertarium has two valid campaign modes:

1. **Private/local-only.** Private benchmark prompts, generated artifacts,
   evaluator prompts, and receipts remain on the machine. Target, brain,
   recomposer, and any model judge must all use the loopback-only `local`
   provider. Deterministic Docker evaluators remain network-disabled.
2. **Public-safe/external.** A separate synthetic task bundle is deliberately
   published and frozen under `mycelium.public-safe-campaign.v1`. The manifest
   binds the exact task hashes, data classes, and role-specific provider/model
   routes. Launch
   requires the manifest-specific hash and approval environment variables.

There is deliberately no "approved private external" mode. Approval controls
authorization and cost; it does not turn private data into public data or
override the host tenant's egress policy.

## Local model endpoint

Set `LIBERTARIUM_LOCAL_MODEL_URL` to an OpenAI-compatible chat-completions
endpoint on `127.0.0.1` or `::1`, for example:

```bash
export LIBERTARIUM_LOCAL_MODEL_URL=http://127.0.0.1:11434/v1/chat/completions
```

Libertarium rejects non-loopback URLs for the `local` provider and never falls
back from `local` to OpenRouter.

## Scientific consequences

- The historical OpenRouter confirmatory protocol remains immutable historical
  evidence. Changing its routes or task disclosure after outcomes exist would
  invalidate it.
- A local-only campaign needs a new frozen protocol and must name the exact
  local model builds. It can test pipeline causality and reliability but does
  not substitute for a frontier-model replication.
- A public-safe external campaign also needs a new preregistration. Publishing
  the task changes secrecy/headroom assumptions, so its claims must be scoped
  accordingly.

## Evidence portability

New campaign ledgers record relative paths plus content hashes. An analyzer may
resolve a relocated file only when its hash and run ID match the sealed receipt;
path relocation never changes an outcome or repairs a missing artifact.
