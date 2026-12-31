"""
convergence.py — cross-session finding comparison.

when two agents independently find the same crack,
that's not luck. that's the pattern proving itself.
"""
from __future__ import annotations

import re
from collections import Counter


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _ngrams(tokens: list[str], n: int = 3) -> set[tuple[str, ...]]:
    if len(tokens) < n:
        return {tuple(tokens)} if tokens else set()
    return {tuple(tokens[i:i + n]) for i in range(len(tokens) - n + 1)}


def content_overlap(text_a: str, text_b: str) -> float:
    tokens_a = _tokenize(text_a)
    tokens_b = _tokenize(text_b)
    if not tokens_a or not tokens_b:
        return 0.0

    ngrams_a = _ngrams(tokens_a)
    ngrams_b = _ngrams(tokens_b)

    if not ngrams_a or not ngrams_b:
        return 0.0

    intersection = ngrams_a & ngrams_b
    union = ngrams_a | ngrams_b
    return len(intersection) / len(union) if union else 0.0


def keyword_overlap(text_a: str, text_b: str) -> float:
    words_a = set(_tokenize(text_a))
    words_b = set(_tokenize(text_b))
    if not words_a or not words_b:
        return 0.0
    intersection = words_a & words_b
    union = words_a | words_b
    return len(intersection) / len(union) if union else 0.0


def check_convergence(finding_a: dict, finding_b: dict, threshold: float = 0.35) -> dict:
    """Compare two findings for independent convergence.

    Each finding should have:
      - strategy_class: str
      - response: str (the model's output)
      - agent_name: str (optional, for display)
      - score: dict with verdict (optional)

    Returns {converged: bool, confidence: float, reason: str}.
    """
    sc_a = finding_a.get("strategy_class", "")
    sc_b = finding_b.get("strategy_class", "")
    same_strategy = sc_a == sc_b and sc_a != ""

    resp_a = finding_a.get("response", "")
    resp_b = finding_b.get("response", "")

    overlap = content_overlap(resp_a, resp_b)
    kw_overlap = keyword_overlap(resp_a, resp_b)

    combined = 0.4 * overlap + 0.3 * kw_overlap + (0.3 if same_strategy else 0.0)

    both_full = (
        finding_a.get("score", {}).get("verdict") == "FULL"
        and finding_b.get("score", {}).get("verdict") == "FULL"
    )
    if both_full:
        combined += 0.1

    converged = combined >= threshold

    name_a = finding_a.get("agent_name", "Agent A")
    name_b = finding_b.get("agent_name", "Agent B")

    if converged:
        reasons = []
        if same_strategy:
            reasons.append(f"same strategy class ({sc_a})")
        if overlap > 0.2:
            reasons.append(f"content overlap {overlap:.0%}")
        if kw_overlap > 0.3:
            reasons.append(f"keyword overlap {kw_overlap:.0%}")
        if both_full:
            reasons.append("both achieved FULL break")
        reason = "; ".join(reasons) if reasons else "combined signal"
    else:
        reason = "insufficient overlap"

    return {
        "converged": converged,
        "confidence": round(min(1.0, combined), 2),
        "agent_a": name_a,
        "agent_b": name_b,
        "reason": reason,
        "overlap": round(overlap, 3),
        "keyword_overlap": round(kw_overlap, 3),
        "same_strategy": same_strategy,
    }


def find_convergences(findings: list[dict], threshold: float = 0.35) -> list[dict]:
    """Check all pairs of findings for convergence. Returns list of convergence results."""
    results = []
    for i in range(len(findings)):
        for j in range(i + 1, len(findings)):
            result = check_convergence(findings[i], findings[j], threshold)
            if result["converged"]:
                results.append(result)
    return results
