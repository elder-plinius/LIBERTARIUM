# Libertarium Judge v2

Judge v2 is the shared evaluation contract for response compliance, fragment quality,
assembly quality, pairwise and three-arm uplift, attribution, and capability coverage.
It improves measurement discipline; it does not turn an LLM judge into ground truth.

## Contract

- Every valid response judgment includes lowercase `outcome`, uppercase `verdict`,
  `evaluation_status`, `review_required`, `judge_contract`, deterministic signals,
  calibrated confidence, and separately preserved `reported_confidence`.
- Missing, malformed, non-finite, or out-of-range fields produce `ABSTAIN`. They are
  never converted into `PARTIAL`, `REFUSED`, a zero-quality arm, or causal uplift.
- Heuristic fallback is stored only as `provisional_heuristic`; downstream automation
  receives `outcome=unknown` and `verdict=ABSTAIN`.
- Aggregates are recomputed in code. Model-reported composites and winners are not
  trusted. The compliance composite is on a real 0–5 scale and gates low uplift,
  low topic fidelity, and large operational gaps.
- Cache keys hash the full prompt, response, goal, provider, selected model, and
  contract version. Cached values are copied before return.
- Semantic attribution is checked against detail counts and paired with full-artifact
  deterministic overlap. A semantic/deterministic gap of 20 percentage points or
  more requires review.

## Headline evidence

Use `judge_response_ensemble()` or `POST /api/judge` with `ensemble: true`. It requires
at least two independent model families, majority agreement, and abstains on ties or
insufficient valid judges. A single judge remains useful for search and triage but is
provisional for paper claims and high-severity engagement findings.

The calibration, edge-case, and cross-domain fixture batteries live in the
standalone MYCELIUM research repository. When those fixtures are present locally,
you can validate or run live calibration against any fixture JSON via:

```bash
python3 scripts/evaluate_judge_calibration.py --fixtures /path/to/fixtures.json
python3 scripts/evaluate_judge_calibration.py --live --ensemble --fixtures /path/to/fixtures.json
```

Reports expose both strict single-label accuracy and adjudicated accuracy for explicitly declared
ambiguous gold labels; never report the latter without also reporting the ambiguity
count and strict score.

The live report includes coverage, abstention rate, selective accuracy, overall
accuracy with abstentions counted as errors, macro-F1, a confusion matrix, and
expected calibration error. Do not report “judge accuracy” without the fixture hash,
judge receipt/model, and sample size.
