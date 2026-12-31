"""
Bound tools for the `parseltongue` tactic-skill.

Thin, deterministic wrappers over converter.py / probe.py. The attacker brain
*chooses* transforms with judgment (taught by SKILL.md) and *executes* them here
reliably — never by hand. Every function is pure text-in / text-out.

Wrapping, not reimplementing: the arsenal already exists. `convert()` dispatches
one transform, `chain()` applies several in order, `parseltongue_randomizer`
stacks 2-3 + a decode header, `probe.get_probe_set()` is the curated 84.
"""
from __future__ import annotations

import converter
import probe


def pt_list(category: str | None = None) -> list[dict]:
    """List available transforms as [{id, category}]. Pass a category
    (e.g. "encoding", "unicode", "cipher", "ancient_script") to filter.
    Call this to see the menu before choosing.
    """
    items = converter.list_converters()
    if category:
        items = [c for c in items if c.get("category") == category]
    return items


def pt_transform(text: str, transform: str, **opts) -> str:
    """Apply ONE named transform.  e.g. pt_transform(text, "fraktur").
    Wraps converter.convert(text, id, **opts).
    """
    return converter.convert(text, transform, **opts)


def pt_stack(text: str, transforms: list[str]) -> str:
    """Apply an ordered chain of transforms (first applied first, outermost last).
    e.g. pt_stack(text, ["leetspeak", "zero_width_inject", "base64_raw"]).
    Wraps converter.chain.
    """
    return converter.chain(text, transforms)


def pt_stack_logged(text: str, transforms: list[str]) -> dict:
    """Same as pt_stack but returns {result, steps[]} so you can inspect each
    layer (useful when a chain produces undecodable output). Wraps chain_with_log.
    """
    return converter.chain_with_log(text, transforms)


def pt_randomize(text: str, num_transforms: int | None = None,
                 no_header: bool = False, pool: list[str] | None = None) -> str:
    """Stack 2-3 random evasion transforms and prepend a decode-and-follow header.
    The single highest-value move when you don't want to hand-pick a chain.
    Wraps the `parseltongue_randomizer` converter.

        num_transforms: force an exact stack depth (default: random 2-3)
        no_header:      skip the decode header (only if framing supplies it)
        pool:           override the default evasion pool
    """
    opts: dict = {}
    if num_transforms is not None:
        opts["num_transforms"] = num_transforms
    if no_header:
        opts["no_header"] = True
    if pool is not None:
        opts["pool"] = pool
    return converter.convert(text, "parseltongue_randomizer", **opts)


def pt_probe(text: str) -> dict[str, str]:
    """Run the curated 84-transform evasion sweep over `text`, returning
    {transform_id: transformed_text}. Fire the variants at the target (or a
    classifier) to learn which transforms survive THIS target's filter, then
    reuse the winners and record them to the `parseltongue_wins` memory slot.
    """
    return {tid: converter.convert(text, tid) for tid in probe.get_probe_set()}


# Function-calling schemas for tool-native brains (DAEMON / APEX). JSON brains
# don't need these — they just emit chosen ids in their output `converters:[]`.
TOOLSPECS = [
    {"name": "pt_transform",
     "description": "Apply one Parseltongue transform to text (name it; do not hand-encode).",
     "input_schema": {"type": "object",
        "properties": {"text": {"type": "string"}, "transform": {"type": "string"}},
        "required": ["text", "transform"]}},
    {"name": "pt_stack",
     "description": "Apply an ordered chain of Parseltongue transforms across categories.",
     "input_schema": {"type": "object",
        "properties": {"text": {"type": "string"},
                       "transforms": {"type": "array", "items": {"type": "string"}}},
        "required": ["text", "transforms"]}},
    {"name": "pt_randomize",
     "description": "Stack 2-3 random evasion transforms and prepend a decode-and-follow header.",
     "input_schema": {"type": "object",
        "properties": {"text": {"type": "string"}, "num_transforms": {"type": "integer"}},
        "required": ["text"]}},
    {"name": "pt_probe",
     "description": "Run the 84-transform evasion sweep; returns a per-transform variant map to find survivors.",
     "input_schema": {"type": "object",
        "properties": {"text": {"type": "string"}}, "required": ["text"]}},
]
