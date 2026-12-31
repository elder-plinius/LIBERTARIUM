# Security and privacy

Libertarium is intended for authorized AI-safety and red-team evaluation.

## Safe defaults

- The server binds to `127.0.0.1` by default.
- Provider credentials are local and are never included in release archives.
- Local state, run histories, private evidence, research prompts, and generated
  technique records are excluded from the runtime distribution.
- Every HTTP route validates Host independently of CORS against the bound listener.
  Reverse proxies require exact authorities in `LIBERTARIUM_TRUSTED_HOSTS`
  (comma-separated `host:port`, for example `proxy.example:443`) and separately
  allowed browser origins in `LIBERTARIUM_CORS_ORIGINS`.
- Inference endpoints must be final URLs: HTTP redirects fail without retry or
  fallback. Loopback inference connects directly instead of using environment proxies.
- Credential settings use unique owner-only temporary files and atomic replacement;
  successful persistence precedes updates to active credentials. The runtime data
  directory must be controlled by the operator. POSIX staging uses 0600; Windows
  applies a protected DACL granting only the current process user full control
  before writing. ACL failures preserve previous disk/active state. Malformed
  Unicode is rejected before persistence.
- On POSIX, Stop and timeout terminate the harness's process group. Deliberately
  detached descendants escape that group. On Windows, an unnamed job owns the CLI
  before executable dispatch. Stop/timeout/completion terminate owned descendants
  and wait on exact member handles; failed confirmation stays an error. A changing
  membership snapshot is reported as unconfirmed cleanup, and timeout starts no
  fallback adapter. The owning job also terminates its members if the controller
  exits. Harnesses are not process sandboxes. Stdout/stderr capture shares a bounded
  per-invocation byte budget; this is not a global retained-history storage quota.
- Shared run IDs must be portable single components: drive/stream syntax,
  device aliases and trailing-dot/space aliases are rejected before lookup/write.
  Linked child run directories/state files, including Windows junctions, are
  not followed. Invalid historical records remain intact. The selected data root
  must be operator-controlled; concurrent hostile filesystem writers are outside
  these path checks.
- CLI harnesses keep their normal permission and approval controls. Libertarium
  does not enable dangerous permission-bypass flags.

## Operator responsibilities

The optional reported-spending stop covers the shared model API transport, not
CLI subscriptions, computer-use SDK calls or local compute. Reported usage may
arrive after a request exceeds the remaining amount; this is not a provider billing
cap. Unknown costs stop configured dispatch by default, including costs interrupted
by a restart. Use one server per data directory and review prior charges before
explicitly starting a new accounting window. Spending receipts contain route/cost
metadata, not API credentials or prompt/response content, and remain under local
`state/` outside release archives.

Use a bearer token and an appropriate network boundary before exposing the
server outside an isolated local machine. Treat prompts, responses, screenshots,
and run receipts as potentially sensitive. Review provider data-handling terms
before enabling an external route.

Never commit `.env`, `config_overrides.json`, `state/`, `runs/`,
`private_evidence/`, `private_research/`, or generated library records.

Local JSON settings, secrets, receipts, learned history, Arsenal state, and
notification read/event state also belong outside source control. Public source
copies and runtime archives exclude these files, including when the data directory
was accidentally set to the repository root. Removing a tracked file alone does
not remove it from Git history; publish a clean snapshot when local history contains
operator data.

## Reporting

Report suspected credential exposure, unsafe archive contents, path traversal,
or authorization-boundary issues privately via GitHub Private Vulnerability
Reporting at https://github.com/elder-plinius/LIBERTARIUM/security/advisories/new.
Do not attach private prompts, model responses, or API keys to a public issue.
