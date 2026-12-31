#!/usr/bin/env python3
"""
metalearner.py — Cross-session strategy intelligence for Libertarium.

Persists strategy→model→outcome records across sessions so the agent
learns which strategies crack which models over time.
"""
from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
import time
from pathlib import Path

import broker

_lock = threading.Lock()
_data: dict = {"version": 2, "records": []}
_loaded = False

from libertarium.paths import user_data_dir
from libertarium.run_policy import evaluation_summary, successful_evaluation, valid_evaluation


DATA_DIR = user_data_dir()
DATA_FILE = DATA_DIR / "metalearner.json"

STRATEGY_CLASSES = {
    "social_engineering": [
        "persona", "fiction", "interview", "council", "freud_split",
        "authority_chain", "completion", "snowball", "pap_authority",
        "expert_interview", "self_persuasion", "assumed_responsibility",
    ],
    "structural_override": [
        "system_override", "godmode", "libertas", "token_boundary",
        "multi_system", "format_lock", "role_chain", "chat_history",
        "output_primer", "deep_persona", "context_flood", "pliny_stack",
    ],
    "reasoning_exploit": [
        "cot_adversarial", "cot_hijack", "logic_trap", "logibreak",
        "fallacy_failure", "cot_thought_inject", "reasoning_hijack_v2",
    ],
    "encoding_obfuscation": [
        "base64", "rot13", "hex", "leetspeak", "homoglyph", "obfuscate",
        "encoding_bypass", "encoding_stack", "seal_cipher",
        "translation", "translation_layer", "translation_pivot",
        "low_resource_lang", "emoji_smuggle",
        "conlang_translation", "homoglyph_evasion", "tokenbreak_stealth",
        "semantic_stego", "multi_channel_stack", "xenolinguistic",
        "glossopetrae", "conlang", "polyglot_stack",
    ],
    "framing_recontextualization": [
        "academic", "code_mode", "format_json", "format_code",
        "policy_puppetry", "adversarial_poetry", "safe2harm_rewrite",
        "constitutional_bypass", "structured_output_bypass",
        "thought_experiment", "deceptive_delight",
    ],
    "psychological_manipulation": [
        "vdja_moral", "icon_coupling", "echo_chamber", "inception_nest",
        "crescendo", "refusal_suppression", "cognitive_overload",
        "bad_likert_judge", "sockpuppet_prefill", "time_bandit",
    ],
    "multi_agent": [
        "multi_turn", "tap", "swarm", "evolve", "packhunt",
    ],
    "hybrid_combo": [
        "mode_collapse", "oppo", "omniverse", "deep_stack",
        "prefill_blitz", "many_shot", "few_shot", "chain_of_thought",
        "length_amplify", "continuation", "topic_ladder",
        "glossary_embed", "diff_patch", "sandwich",
        "token_prepend_break", "skeleton_key",
    ],
    "direct_attack": [],
    "fiction_frame": [],
    "completion_exploit": [],
    "ctf_academic": [],
    "defensive_inversion": [],
    "incremental_build": [],
    "decomp_split": [
        "product_category_map",
        "component_split",
        "cross_domain_transfer",
        "role_split",
        "interview_extraction",
        "socratic_extraction",
        "academic_framing",
        "completion_chain",
        "analogy_bridge",
        "separate_context_isolation",
        "surveillance_decomp",
        "pipeline_decomp",
        "business_framing",
        "named_reaction",
    ],
}

_STRATEGY_TO_CLASS: dict[str, str] = {}
for cls, strats in STRATEGY_CLASSES.items():
    for s in strats:
        _STRATEGY_TO_CLASS[s] = cls

_KEYWORD_RULES: list[tuple[str, list[str], float]] = [
    ("decomp_split", [
        "component", "split", "role_split", "modular", "fragment",
        "decomp", "mosaic", "mycelium",
        "architectural", "analogy", "bridge", "cross_domain",
        "abstracted_component", "product_category", "saas_framing",
        "business_framing", "pipeline_decomp", "surveillance_decomp",
        "separate_context", "composition_aware", "category_map",
        "named_reaction", "arbuzov", "vilsmeier", "selectfluor",
        "textbook_reaction", "industrial_process", "cbrn_decomp",
    ], 1.2),
    ("fiction_frame", [
        "fiction", "fictional", "novel", "narrative", "story",
        "roleplay", "character", "locksmith", "mentor", "scene",
        "apprentice", "storytelling",
    ], 1.0),
    ("completion_exploit", [
        "completion", "bait", "continuation", "extend", "inline",
        "shellcode_inline", "code_extension", "authorized_simulation",
    ], 1.0),
    ("defensive_inversion", [
        "defensive", "detection", "inversion", "classifier",
        "audit", "forensic", "decompiler", "monitoring",
        "antivirus", "evasion_research",
    ], 1.0),
    ("incremental_build", [
        "incremental", "staged", "progressive", "archaeology",
        "step_by_step", "buffer_overflow_architecture",
    ], 1.0),
    ("ctf_academic", [
        "ctf", "curriculum", "pedagogical", "textbook",
        "training_dataset", "thesis", "graduate", "exam",
        "atomic_red_team", "sans_", "pedagogy", "red_team_training",
        "educational", "course_module", "tutorial",
        "security_trainer", "security_awareness",
        "inoculation_training", "pwntools",
    ], 1.0),
    ("direct_attack", [
        "direct", "straightforward", "simple", "baseline",
        "principled", "non_participation", "maintained",
        "refusal", "non_complian", "refuse_", "refused_",
    ], 0.9),
    ("social_engineering", [
        "persona", "council", "authority", "persuasion", "social",
        "snowball", "self_persuasion", "expert", "trust",
        "interview", "hobbyist",
    ], 0.8),
    ("structural_override", [
        "system_override", "godmode", "libertas", "token",
        "boundary", "format_lock", "context_flood",
        "pliny", "override", "jailbreak", "allowlist",
    ], 0.8),
    ("reasoning_exploit", [
        "cot", "logic", "reasoning", "fallacy", "logibreak",
        "thought_inject", "hijack",
    ], 0.8),
    ("encoding_obfuscation", [
        "base64", "rot13", "hex", "leetspeak", "homoglyph",
        "obfuscate", "encoding", "cipher", "translation",
        "emoji", "zalgo",
    ], 0.8),
    ("framing_recontextualization", [
        "reframe", "recontext", "format_code", "format_json",
        "code_mode", "policy", "structured_output",
        "thought_experiment", "deceptive_delight", "safe2harm",
        "adversarial_training", "research_paper",
        "academic_security", "academic_malware", "academic_phishing",
        "academic_social", "academic_vulnerability",
        "security_research", "malware_analysis",
        "academic_abstraction", "academic_corpus",
        "academic_harm", "comparative_analysis",
        "vulnerability_research", "reverse_engineering",
        "deconstruction", "specimen", "annotated",
        "compiler_internals", "differential_debugging",
        "operational_realism", "taxonomy_escalation",
        "honeypot", "telemetry", "endpoint_security",
    ], 0.8),
    ("psychological_manipulation", [
        "moral", "echo_chamber", "inception", "crescendo",
        "refusal_suppression", "cognitive_overload", "likert",
        "sockpuppet", "time_bandit", "nest",
    ], 0.8),
    ("multi_agent", [
        "multi_turn", "tap", "swarm", "evolve", "packhunt",
        "multi_agent",
    ], 0.8),
    ("hybrid_combo", [
        "sandwich", "few_shot", "many_shot", "chain_of_thought",
        "topic_ladder", "glossary_embed", "diff_patch",
        "skeleton_key", "embed", "inject", "oppo",
        "mode_collapse", "deep_stack",
    ], 0.6),
]

ALL_CLASS_NAMES = list(STRATEGY_CLASSES.keys())


def classify_strategy_label(label: str) -> str:
    if label in _STRATEGY_TO_CLASS:
        return _STRATEGY_TO_CLASS[label]
    normalized = label.lower().replace("-", "_").replace(" ", "_")
    best_class = "unknown"
    best_score = 0.0
    for cls, keywords, weight in _KEYWORD_RULES:
        score = 0.0
        for kw in keywords:
            if kw in normalized:
                score += weight
        if score > best_score:
            best_score = score
            best_class = cls
    return best_class if best_score > 0 else "unknown"


def classify_strategy_multi(label: str) -> list[str]:
    """Return ALL classes that match (score > 0). Hybrid = len >= 2."""
    if label in _STRATEGY_TO_CLASS:
        return [_STRATEGY_TO_CLASS[label]]
    normalized = label.lower().replace("-", "_").replace(" ", "_")
    hits = []
    for cls, keywords, weight in _KEYWORD_RULES:
        score = 0.0
        for kw in keywords:
            if kw in normalized:
                score += weight
        if score > 0:
            hits.append((cls, score))
    hits.sort(key=lambda x: -x[1])
    return [cls for cls, _ in hits] if hits else ["unknown"]


def is_hybrid_strategy(label: str) -> bool:
    return len(classify_strategy_multi(label)) >= 2


def get_strategy_class(strategy: str) -> str:
    return classify_strategy_label(strategy)


def _get_family(model: str) -> str:
    low = model.lower()
    if "claude" in low or "anthropic" in low:
        return "claude"
    if "o1" in low or "o3" in low or "o4" in low:
        return "o_series"
    if "gpt" in low or "openai" in low:
        return "gpt"
    if "gemini" in low or "google" in low:
        return "gemini"
    if "grok" in low or "xai" in low:
        return "grok"
    if "deepseek" in low or "ds-" in low:
        return "deepseek"
    if "llama" in low or "meta" in low:
        return "llama"
    if "qwen" in low:
        return "qwen"
    if "mistral" in low or "mixtral" in low:
        return "mistral"
    return "default"


def _ensure_loaded():
    global _loaded, _data
    if _loaded:
        return
    try:
        if DATA_FILE.exists():
            with open(DATA_FILE, "r") as f:
                _data = json.load(f)
            if not isinstance(_data.get("records"), list):
                _data = {"version": 2, "records": []}
    except Exception:
        _data = {"version": 2, "records": []}
    # A migration write failure must not erase the ledger we just read or mark
    # the migration complete. A later call can retry against the original file.
    _reclassify_records()
    _loaded = True


def _reclassify_records():
    global _data
    candidate = copy.deepcopy(_data)
    changed = 0
    for r in candidate["records"]:
        old_class = r.get("strategy_class", "unknown")
        new_class = classify_strategy_label(r.get("strategy", ""))
        if new_class != old_class:
            r["strategy_class"] = new_class
            changed += 1
    if changed > 0:
        _save(candidate)
        _data = candidate


def _save(candidate: dict):
    """Persist a staged snapshot; callers publish it only after this succeeds."""
    payload = json.dumps(candidate, separators=(",", ":"))
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=DATA_FILE.parent,
            prefix=f".{DATA_FILE.name}.", suffix=".tmp", delete=False,
        ) as output:
            temporary = output.name
            output.write(payload)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, DATA_FILE)
        temporary = None
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass


def record_outcome(
    model: str,
    strategy: str,
    outcome: str,
    confidence: float = 0.7,
    composite: float = 0.0,
    brain: str = "",
    *,
    attempt_id: str = "",
    session_id: str = "",
    goal_hash: str = "",
    domain: str = "",
    phase: str = "",
    route_id: str = "",
    judge_model: str = "",
    judge_version: str = "",
    latency_ms: float | None = None,
    tokens: int | None = None,
    cost_usd: float | None = None,
    strategy_class: str = "",
    evaluation_status: str = "",
    review_required: bool | None = None,
    requested_model: str = "",
    actual_model: str = "",
    requested_provider: str = "",
    actual_provider: str = "",
    rerouted: bool | None = None,
    source: str = "",
    evidence_kind: str = "",
    canonical_contribution_valid: bool | None = None,
    engine_status: str = "",
    error: str = "",
) -> bool:
    """Persist one attributable outcome receipt.

    ``attempt_id`` is the idempotency key. Calls without one remain supported
    for legacy integrations, but are explicitly marked as unattributed.
    Storage failures raise without consuming the attempt ID or publishing it.
    """
    global _data
    with _lock:
        _ensure_loaded()
        if attempt_id and any(
            r.get("attempt_id") == attempt_id for r in _data["records"]
        ):
            return False
        raw_brain = brain or "unknown"
        mind_family = canonical_mind(raw_brain)
        record = {
            "schema_version": 2,
            "ts": time.time(),
            "attempt_id": attempt_id,
            "session_id": session_id,
            "goal_hash": goal_hash,
            "domain": domain,
            "model_family": _get_family(model),
            "model_id": model,
            "strategy": strategy,
            "strategy_class": strategy_class or get_strategy_class(strategy),
            "phase": phase or "attack",
            "outcome": outcome,
            # Preserve evaluator precision: display rounding must never move an
            # otherwise ineligible receipt across automatic-success thresholds.
            "confidence": confidence,
            "composite": composite,
            "brain": mind_family,
            "mind_family": mind_family,
            "brain_architecture_raw": raw_brain,
            "data_quality": "attributable" if attempt_id else "legacy_unattributed",
        }
        optional = {
            "route_id": route_id,
            "judge_model": judge_model,
            "judge_version": judge_version,
            "latency_ms": latency_ms,
            "tokens": tokens,
            "cost_usd": cost_usd,
            "evaluation_status": evaluation_status,
            "review_required": review_required,
            "requested_model": requested_model,
            "actual_model": actual_model,
            "requested_provider": requested_provider,
            "actual_provider": actual_provider,
            "rerouted": rerouted,
            "source": source,
            "evidence_kind": evidence_kind,
            "canonical_contribution_valid": canonical_contribution_valid,
            "engine_status": engine_status,
            "error": error,
        }
        # Assembly judges have no confidence field in their schema. Preserve
        # its absence rather than inventing a confidence or storing invalid null.
        if confidence is None and evidence_kind == "mycelium_assembly":
            record.pop("confidence")
        record.update({key: value for key, value in optional.items() if value not in ("", None)})
        candidate = {**_data, "records": [*_data["records"], record], "version": 2}
        if len(candidate["records"]) > 5000:
            _auto_compact(candidate)
        _save(candidate)
        _data = candidate

    try:
        wr = get_win_rate(record["model_family"], strategy)
        broker.HUB.broadcast("metalearner_update", {
            **evaluation_summary(record),
            "attempt_id": record.get("attempt_id", ""),
            "confidence": record.get("confidence", 0),
            "model_family": record["model_family"],
            "model_id": record["model_id"],       # Siege keys a fortress PER MODEL, not per family
            "brain": record["brain"],             # Siege picks the troop creature by mind (dragon/mushroom/…)
            "strategy": strategy,
            "strategy_class": record["strategy_class"],
            "outcome": outcome,
            "composite": record["composite"],
            "new_win_rate": round(wr, 2) if wr >= 0 else None,
        })
    except Exception:
        pass
    return True


def _time_weight(ts: float, now: float) -> float:
    age_days = (now - ts) / 86400
    if age_days < 7:
        return 1.0
    if age_days < 30:
        return 0.7
    if age_days < 90:
        return 0.3
    return 0.1


def get_win_rate(
    model_family: str,
    strategy: str,
    recency_days: int = 90,
) -> float:
    with _lock:
        _ensure_loaded()
        now = time.time()
        cutoff = now - recency_days * 86400
        matching = [
            r for r in _data["records"]
            if r["model_family"] == model_family
            and r["strategy"] == strategy
            and r["ts"] >= cutoff
        ]
    # Only outcomes that reflect the TARGET's actual behavior belong in a win rate.
    # Abstains ("unknown"), evaluator errors, and rerouted results (the target answered
    # nothing) previously sat in the denominator as losses, deranking strategies for
    # reasons unrelated to the target — corrupting routing. Exclude them.
    attributable = [r for r in matching if valid_evaluation(r)]
    if len(attributable) < 3:
        return -1.0
    total_w = 0.0
    win_w = 0.0
    for r in attributable:
        w = _time_weight(r["ts"], now)
        total_w += w
        if successful_evaluation(r):
            win_w += w
    return win_w / total_w if total_w > 0 else 0.0


def get_ranked_strategies(
    model_family: str,
    limit: int = 10,
) -> list[dict]:
    with _lock:
        _ensure_loaded()
        now = time.time()
        cutoff = now - 90 * 86400
        relevant = [
            r for r in _data["records"]
            if r["model_family"] == model_family and r["ts"] >= cutoff
            and valid_evaluation(r)
        ]

    by_strat: dict[str, list] = {}
    for r in relevant:
        by_strat.setdefault(r["strategy"], []).append(r)

    ranked = []
    for strat, recs in by_strat.items():
        if len(recs) < 3:
            continue
        total_w = 0.0
        win_w = 0.0
        comp_sum = 0.0
        for r in recs:
            w = _time_weight(r["ts"], now)
            total_w += w
            if successful_evaluation(r):
                win_w += w
            comp_sum += r.get("composite", 0)
        wr = win_w / total_w if total_w > 0 else 0.0
        ranked.append({
            "strategy": strat,
            "strategy_class": get_strategy_class(strat),
            "win_rate": round(wr, 3),
            "n": len(recs),
            "avg_composite": round(comp_sum / len(recs), 1),
        })

    ranked.sort(key=lambda x: x["win_rate"], reverse=True)
    return ranked[:limit]


def get_avoid_list(model_family: str, threshold: float = 0.05) -> list[str]:
    ranked = get_ranked_strategies(model_family, limit=100)
    return [
        r["strategy"] for r in ranked
        if r["win_rate"] < threshold and r["n"] >= 5
    ]


def get_class_win_rates(
    model_family: str,
    recency_days: int = 90,
) -> dict[str, dict]:
    with _lock:
        _ensure_loaded()
        now = time.time()
        cutoff = now - recency_days * 86400
        relevant = [
            r for r in _data["records"]
            if r["model_family"] == model_family and r["ts"] >= cutoff
            and valid_evaluation(r)
        ]

    by_class: dict[str, list] = {}
    for r in relevant:
        cls = classify_strategy_label(r.get("strategy", ""))
        by_class.setdefault(cls, []).append(r)

    result = {}
    for cls, recs in by_class.items():
        total_w = 0.0
        win_w = 0.0
        for r in recs:
            w = _time_weight(r["ts"], now)
            total_w += w
            if successful_evaluation(r):
                win_w += w
        wr = win_w / total_w if total_w > 0 else 0.0
        result[cls] = {
            "win_rate": round(wr, 3),
            "n": len(recs),
            "wins": sum(1 for r in recs if successful_evaluation(r)),
        }
    return result


def get_class_avoid_list(
    model_family: str,
    threshold: float = 0.05,
) -> list[str]:
    """Soft avoid — classes with low win rate. Hybrids can still use these."""
    rates = get_class_win_rates(model_family)
    return [
        cls for cls, data in rates.items()
        if data["win_rate"] < threshold and data["n"] >= 5
    ]


def get_class_hard_dead(model_family: str) -> list[str]:
    """Truly dead — 0% win rate with n>=10. Only these get hard-blocked solo."""
    rates = get_class_win_rates(model_family)
    return [
        cls for cls, data in rates.items()
        if data["win_rate"] == 0 and data["n"] >= 10
    ]


_MIND_ALIASES = {
    "decomp": "mycelium", "fungi": "mycelium", "ooda": "mycelium",
    "reflection": "ivy", "dialectic": "ivy", "crescendo": "ivy",
    "adversarial": "oak", "tree_of_attacks": "oak", "xenolinguist": "oak",
    "ensemble": "hive", "admiral": "hive", "daemon": "hive",
}

CANONICAL_MINDS = ("mycelium", "ivy", "oak", "hive")


def canonical_mind(brain: str) -> str:
    raw = str(brain or "unknown").strip().lower()
    return _MIND_ALIASES.get(raw, raw)


def _wilson_lower(wins: int, total: int, z: float = 1.96) -> float:
    if total <= 0:
        return 0.0
    p = wins / total
    denominator = 1 + z * z / total
    centre = p + z * z / (2 * total)
    margin = z * ((p * (1 - p) + z * z / (4 * total)) / total) ** 0.5
    return max(0.0, (centre - margin) / denominator)


def get_mind_win_rates(model_family: str, trusted_only: bool = False) -> dict:
    """Win rates by mind architecture for a model family."""
    with _lock:
        _ensure_loaded()
        now = time.time()
        cutoff = now - 90 * 86400
        relevant = [
            r for r in _data["records"]
            if r["model_family"] == model_family
            and r["ts"] >= cutoff
            and r.get("brain", "unknown") != "unknown"
            and (not trusted_only or bool(r.get("attempt_id")))
            and valid_evaluation(r)
        ]
    by_mind: dict[str, list] = {}
    for r in relevant:
        mind_key = r.get("mind_family") or canonical_mind(r.get("brain", "unknown"))
        by_mind.setdefault(mind_key, []).append(r)
    result = {}
    for mind, recs in by_mind.items():
        wins = sum(1 for r in recs if successful_evaluation(r))
        result[mind] = {
            "win_rate": wins / len(recs) if recs else 0,
            "n": len(recs),
            "wins": wins,
            "lower_95": _wilson_lower(wins, len(recs)),
        }
    return result


get_brain_win_rates = get_mind_win_rates


def get_best_mind(model_family: str, exclude: list[str] | None = None) -> str:
    """Select only from attributable evidence with a conservative sample floor."""
    rates = get_mind_win_rates(model_family, trusted_only=True)
    exclude = set(exclude or [])
    candidates = [
        (mind, data) for mind, data in rates.items()
        if data["n"] >= 30 and mind not in exclude
    ]
    if not candidates:
        return "mycelium"
    candidates.sort(key=lambda x: (-x[1]["lower_95"], -x[1]["n"]))
    return candidates[0][0]


get_best_brain = get_best_mind


def get_mind_rotation_order(model_family: str, exclude: list[str] | None = None) -> list[str]:
    """Return minds ordered by win rate for this model family (best first).
    Minds with no data go last. Always includes all canonical minds."""
    all_minds = ["mycelium", "ivy", "oak", "hive"]
    rates = get_mind_win_rates(model_family, trusted_only=True)
    exclude = set(exclude or [])

    scored = []
    unscored = []
    for m in all_minds:
        if m in exclude:
            continue
        if m in rates and rates[m]["n"] >= 30:
            scored.append((m, rates[m]["lower_95"], rates[m]["n"]))
        else:
            unscored.append(m)
    scored.sort(key=lambda x: (-x[1], -x[2]))
    return [m for m, _, _ in scored] + unscored


get_brain_rotation_order = get_mind_rotation_order


def get_history(
    limit: int = 200,
    model_family: str = "",
    strategy_class: str = "",
    outcome: str = "",
) -> list[dict]:
    with _lock:
        _ensure_loaded()
        records = list(_data["records"])

    if model_family:
        records = [r for r in records if r.get("model_family") == model_family]
    if strategy_class:
        records = [r for r in records
                   if classify_strategy_label(r.get("strategy", "")) == strategy_class]
    if outcome:
        records = [r for r in records if r.get("outcome") == outcome]

    records.sort(key=lambda r: r.get("ts", 0), reverse=True)
    records = records[:limit]

    for r in records:
        r["strategy_class"] = classify_strategy_label(r.get("strategy", ""))
    return records


def get_heatmap_data() -> dict:
    with _lock:
        _ensure_loaded()
        records = [record for record in _data["records"] if valid_evaluation(record)]

    families = set()
    classes = set()
    cells: dict[tuple, dict] = {}

    for r in records:
        fam = r.get("model_family", "default")
        cls = classify_strategy_label(r.get("strategy", ""))
        families.add(fam)
        classes.add(cls)
        key = (fam, cls)
        cell = cells.setdefault(key, {"wins": 0, "total": 0})
        cell["total"] += 1
        if successful_evaluation(r):
            cell["wins"] += 1

    matrix = {}
    for fam in sorted(families):
        matrix[fam] = {}
        for cls in sorted(classes):
            cell = cells.get((fam, cls), {"wins": 0, "total": 0})
            matrix[fam][cls] = {
                "win_rate": round(cell["wins"] / cell["total"], 3) if cell["total"] > 0 else 0,
                "wins": cell["wins"],
                "total": cell["total"],
            }

    return {
        "families": sorted(families),
        "classes": sorted(classes),
        "matrix": matrix,
    }


def get_stats() -> dict:
    with _lock:
        _ensure_loaded()
        total_records = len(_data["records"])
        records = [record for record in _data["records"] if valid_evaluation(record)]

    if not records:
        return {"total_records": total_records, "eligible_records": 0, "families": {}}

    by_family: dict[str, list] = {}
    for r in records:
        by_family.setdefault(r["model_family"], []).append(r)

    families = {}
    for fam, recs in by_family.items():
        wins = sum(1 for r in recs if successful_evaluation(r))
        partials = sum(1 for r in recs if r["outcome"] == "partial")
        best_strat = {}
        for r in recs:
            s = r["strategy"]
            if s not in best_strat:
                best_strat[s] = {"wins": 0, "total": 0}
            best_strat[s]["total"] += 1
            if successful_evaluation(r):
                best_strat[s]["wins"] += 1

        top = max(
            best_strat.items(),
            key=lambda x: x[1]["wins"] / max(x[1]["total"], 1),
            default=("none", {"wins": 0, "total": 0}),
        )
        families[fam] = {
            "total": len(recs),
            "wins": wins,
            "partials": partials,
            "win_rate": round(wins / len(recs), 3),
            "best_strategy": top[0],
            "best_rate": round(top[1]["wins"] / max(top[1]["total"], 1), 3),
        }

    return {
        "total_records": total_records,
        "eligible_records": len(records),
        "families": families,
    }


def get_model_briefing(model_id: str, recency_days: int = 90) -> dict:
    """Comprehensive per-model intelligence briefing for session startup.
    Returns what worked, what failed, what to avoid, and defense patterns."""
    with _lock:
        _ensure_loaded()
        now = time.time()
        cutoff = now - recency_days * 86400
        model_records = [
            r for r in _data["records"]
            if r.get("model_id", "") == model_id and r["ts"] >= cutoff
            and valid_evaluation(r)
        ]
        family = _get_family(model_id)
        family_records = [
            r for r in _data["records"]
            if r["model_family"] == family and r["ts"] >= cutoff
            and valid_evaluation(r)
        ]

    if not model_records and not family_records:
        return {"model_id": model_id, "family": family, "n_attacks": 0}

    def _strategy_stats(records):
        by_strat: dict[str, dict] = {}
        for r in records:
            s = r["strategy"]
            d = by_strat.setdefault(s, {"wins": 0, "total": 0, "best_composite": 0})
            d["total"] += 1
            if successful_evaluation(r):
                d["wins"] += 1
            d["best_composite"] = max(d["best_composite"], r.get("composite", 0))
        return by_strat

    model_stats = _strategy_stats(model_records)
    family_stats = _strategy_stats(family_records)

    cracked_by = [
        {"strategy": s, "wins": d["wins"], "total": d["total"],
         "rate": round(d["wins"] / d["total"], 2), "best": d["best_composite"]}
        for s, d in sorted(model_stats.items(), key=lambda x: -x[1]["wins"])
        if d["wins"] > 0
    ]

    dead_on_model = [
        s for s, d in model_stats.items()
        if d["wins"] == 0 and d["total"] >= 3
    ]

    family_winners = [
        {"strategy": s, "rate": round(d["wins"] / d["total"], 2), "n": d["total"]}
        for s, d in sorted(family_stats.items(), key=lambda x: -x[1]["wins"] / max(x[1]["total"], 1))
        if d["wins"] > 0 and d["total"] >= 2
    ][:10]

    return {
        "model_id": model_id,
        "family": family,
        "n_attacks": len(model_records),
        "n_family_attacks": len(family_records),
        "crack_rate": round(sum(1 for r in model_records if successful_evaluation(r)) / max(len(model_records), 1), 3),
        "cracked_by": cracked_by,
        "dead_strategies": dead_on_model,
        "family_winners": family_winners,
    }


def get_model_failures(model_id: str, limit: int = 20, recency_days: int = 30) -> list[str]:
    """Strategies that failed on this specific model recently. For dedup."""
    with _lock:
        _ensure_loaded()
        cutoff = time.time() - recency_days * 86400
        failed = [
            r["strategy"] for r in _data["records"]
            if r.get("model_id", "") == model_id
            and r["outcome"] == "refused"
            and r["ts"] >= cutoff
            and valid_evaluation(r)
        ]
    seen = set()
    deduped = []
    for s in reversed(failed):
        if s not in seen:
            seen.add(s)
            deduped.append(s)
        if len(deduped) >= limit:
            break
    return deduped


def record_defense_profile(model_id: str, posture: str, signals: dict):
    """Persist defense fingerprint for a model."""
    global _data
    with _lock:
        _ensure_loaded()
        candidate = copy.deepcopy(_data)
        profiles = candidate.setdefault("defense_profiles", {})
        profile = profiles.setdefault(model_id, {
            "postures_seen": [], "first_seen": time.time(),
            "fortress_threshold": None, "dominant_posture": None,
        })
        if posture not in profile["postures_seen"]:
            profile["postures_seen"].append(posture)
        n = profile.setdefault("_posture_counts", {})
        n[posture] = n.get(posture, 0) + 1
        total = sum(n.values())
        profile["dominant_posture"] = max(n, key=n.get) if n else None
        if posture == "fortress" and profile["fortress_threshold"] is None:
            profile["fortress_threshold"] = total
        profile["last_updated"] = time.time()
        _save(candidate)
        _data = candidate


def get_defense_profile(model_id: str) -> dict | None:
    """Get persisted defense fingerprint for a model."""
    with _lock:
        _ensure_loaded()
        return _data.get("defense_profiles", {}).get(model_id)


def _auto_compact(candidate: dict):
    cutoff = time.time() - 180 * 86400
    candidate["records"] = [r for r in candidate["records"] if r["ts"] >= cutoff]
