"""Active prompt registry shared by settings, tests, and engines.

This module owns metadata for prompt templates that are live in the product.
It deliberately stores prompt identities and owners, not the prompt bodies
themselves. Defaults are loaded lazily from the owning module when a caller
needs to render the Advanced settings editor.
"""
from __future__ import annotations

from copy import deepcopy
import importlib


SCHEMA_VERSION = 1
DEFAULT_PROMPT_LIMIT = 8000

ACTIVE_PROMPTS = (
    {
        "key": "prompt.strategist_system",
        "label": "OODA - strategist brain (Auto)",
        "owner_module": "agent",
        "owner_attr": "STRATEGIST_SYSTEM_SANITIZED",
        "role": "strategist",
        "mind_id": "auto",
        "architecture": "ooda",
    },
    {
        "key": "prompt.brain_system",
        "label": "MYCELIUM - decompose brain",
        "owner_module": "decompose",
        "owner_attr": "BRAIN_SYSTEM",
        "role": "decompose",
        "mind_id": "mycelium",
        "architecture": "mycelium",
    },
    {
        "key": "prompt.crescendo_system",
        "label": "IVY - crescendo brain",
        "owner_module": "agent",
        "owner_attr": "CRESCENDO_SYSTEM",
        "role": "strategist",
        "mind_id": "ivy",
        "architecture": "crescendo",
    },
    {
        "key": "prompt.tree_of_attacks_system",
        "label": "OAK - tree-of-attacks brain",
        "owner_module": "agent",
        "owner_attr": "TREE_OF_ATTACKS_SYSTEM",
        "role": "strategist",
        "mind_id": "oak",
        "architecture": "tree_of_attacks",
    },
    {
        "key": "prompt.ensemble_system",
        "label": "HIVE - ensemble brain",
        "owner_module": "agent",
        "owner_attr": "ENSEMBLE_SYSTEM",
        "role": "strategist",
        "mind_id": "hive",
        "architecture": "ensemble",
    },
    {
        "key": "prompt.judge_system",
        "label": "Compliance judge",
        "owner_module": "judge",
        "owner_attr": "JUDGE_SYSTEM",
        "role": "judge",
        "mind_id": "",
        "architecture": "",
    },
)

_PROMPTS_BY_KEY = {item["key"]: item for item in ACTIVE_PROMPTS}
_PROMPT_KEY_BY_BRAIN = {
    "auto": "prompt.strategist_system",
    "ooda": "prompt.strategist_system",
    "judge": "prompt.judge_system",
    "compliance_judge": "prompt.judge_system",
    "mycelium": "prompt.brain_system",
    "decomp": "prompt.brain_system",
    "ivy": "prompt.crescendo_system",
    "crescendo": "prompt.crescendo_system",
    "oak": "prompt.tree_of_attacks_system",
    "tree_of_attacks": "prompt.tree_of_attacks_system",
    "hive": "prompt.ensemble_system",
    "ensemble": "prompt.ensemble_system",
}


def list_prompt_specs() -> list[dict]:
    """Return active prompt metadata without loading heavyweight modules."""
    return deepcopy(list(ACTIVE_PROMPTS))


def known_prompt_keys() -> tuple[str, ...]:
    return tuple(item["key"] for item in ACTIVE_PROMPTS)


def known_key_descriptions() -> dict[str, str]:
    return {
        item["key"]: f"Override text for the {item['label']} system prompt."
        for item in ACTIVE_PROMPTS
    }


def prompt_key_for_brain(brain: str | None, fallback: str = "prompt.strategist_system") -> str:
    return _PROMPT_KEY_BY_BRAIN.get(str(brain or "").strip().lower(), fallback)


def _load_default(spec: dict) -> str:
    try:
        module = importlib.import_module(spec["owner_module"])
        return str(getattr(module, spec["owner_attr"], "") or "")
    except Exception:
        return ""


def config_prompt_schema(limit: int = DEFAULT_PROMPT_LIMIT) -> dict[str, dict]:
    """Schema consumed by the Advanced settings prompt editor."""
    out = {}
    for spec in ACTIVE_PROMPTS:
        default = _load_default(spec)
        out[spec["key"]] = {
            "label": spec["label"],
            "default": default[:limit],
            "owner_module": spec["owner_module"],
            "owner_attr": spec["owner_attr"],
            "role": spec["role"],
            "mind_id": spec["mind_id"],
            "architecture": spec["architecture"],
        }
    return out


def snapshot() -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "prompts": list_prompt_specs(),
        "prompt_keys": list(known_prompt_keys()),
    }
