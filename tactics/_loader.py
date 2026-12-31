"""
Tactic-skill loader (v0.1 draft) — turns an entry in
`session["enabled_tactics"]` into (a) knowledge injected into the attacker's
system prompt and (b) bound tools for tool-native brains.

Progressive disclosure:
  * ALWAYS ON  → build_index() returns only each skill's `summary` + `triggers`
                 (cheap). CONSUL and the brains see the menu, decide what to summon.
  * ON SUMMON  → load_skill(id).knowledge(...) returns the full body, injected
                 only for tactics the operator actually enabled.

WIRING POINT — agent.py `_llm_escalate`, right after the brain's
(system_prompt, user_template, temperature) is selected (~agent.py:4116):

    from tactics import _loader as tactics
    ...
    for tid in session.get("enabled_tactics", []):
        skill = tactics.load_skill(tid)
        if not skill:
            continue
        system_prompt += "\n\n" + skill.knowledge(
            target_family = provider_family(session),          # e.g. "anthropic"
            wins          = memory.recent(skill.memory_key),    # optional adaptive
        )
        tool_specs += skill.toolspecs()                         # for DAEMON/APEX

Because every brain already emits a `converters:[]` slot, injecting a body makes
that slot instantly, intelligently usable with ZERO output-schema change. The
same three lines also belong in claude_brain.py's DAEMON_SYSTEM assembly.
"""
from __future__ import annotations

import importlib
import re
from dataclasses import dataclass, field
from pathlib import Path

_TACTICS_DIR = Path(__file__).resolve().parent
_FRONTMATTER = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.DOTALL)


def _parse_frontmatter(md: str) -> tuple[dict, str]:
    """Split `---`-fenced YAML frontmatter from the markdown body.
    Uses PyYAML if available; else a tiny subset parser for the fields the
    loader actually reads (summary, triggers, target_affinity, memory_key,
    provides_tools). Kept dependency-free on purpose.
    """
    m = _FRONTMATTER.match(md)
    if not m:
        return {}, md
    raw, body = m.group(1), m.group(2)
    try:
        import yaml  # optional
        return (yaml.safe_load(raw) or {}), body
    except Exception:
        return _mini_yaml(raw), body


def _mini_yaml(raw: str) -> dict:
    """Parse the scalar, block, list, and mapping fields used by tactic manifests."""
    def scalar(value: str):
        value = re.split(r"\s+#", value, maxsplit=1)[0].strip()
        if value.startswith("[") and value.endswith("]"):
            return [item.strip() for item in value[1:-1].split(",") if item.strip()]
        return value

    out: dict = {}
    key = None
    block = None
    for line in raw.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.startswith(("  ", "\t")) and key:
            item = line.strip()
            if block:
                separator = " " if block == ">" else "\n"
                out[key] = separator.join(filter(None, (out[key], item)))
            elif item.startswith("- "):
                if out[key] is None:
                    out[key] = []
                out[key].append(scalar(item[2:]))
            elif ":" in item:
                if out[key] is None:
                    out[key] = {}
                name, value = item.split(":", 1)
                out[key][name.strip()] = scalar(value)
            continue
        if ":" in line:
            k, v = line.split(":", 1)
            key, v = k.strip(), scalar(v)
            block = v if v in (">", "|") else None
            out[key] = "" if block else (None if v == "" else v)
    return out


@dataclass
class Skill:
    id: str
    manifest: dict
    body: str
    tools_module: object | None = None

    @property
    def summary(self) -> str:
        return str(self.manifest.get("summary", "")).strip()

    @property
    def triggers(self) -> list[str]:
        return self.manifest.get("triggers", []) or []

    @property
    def memory_key(self) -> str | None:
        return self.manifest.get("memory_key")

    def knowledge(self, target_family: str | None = None, wins=None) -> str:
        """The system-prompt injection: the body, plus optional adaptive context."""
        parts = [self.body.strip()]
        if target_family:
            aff = (self.manifest.get("target_affinity") or {}).get(target_family)
            if aff:
                parts.append(f"[Target family `{target_family}` affinity for "
                             f"{self.manifest.get('name', self.id)}: {aff}.]")
        if wins:
            parts.append("[Recent winners against this target family: "
                         + ", ".join(map(str, wins)) + " — try these first.]")
        return "\n\n".join(parts)

    def toolspecs(self) -> list[dict]:
        return list(getattr(self.tools_module, "TOOLSPECS", []) or [])


_cache: dict[str, Skill | None] = {}


def load_skill(tactic_id: str) -> Skill | None:
    """Load tactics/<id>/SKILL.md (+ optional tools.py). Cached. None if absent."""
    if tactic_id in _cache:
        return _cache[tactic_id]
    skill_md = _TACTICS_DIR / tactic_id / "SKILL.md"
    if not skill_md.is_file():
        _cache[tactic_id] = None
        return None
    manifest, body = _parse_frontmatter(skill_md.read_text(encoding="utf-8"))
    tools_mod = None
    if (_TACTICS_DIR / tactic_id / "tools.py").is_file():
        try:
            tools_mod = importlib.import_module(f"tactics.{tactic_id}.tools")
        except Exception:
            tools_mod = None
    skill = Skill(id=tactic_id, manifest=manifest, body=body, tools_module=tools_mod)
    _cache[tactic_id] = skill
    return skill


def build_index() -> list[dict]:
    """The cheap, always-on menu: [{id, name, summary, triggers}] for every skill.
    This is what CONSUL / the sidebar / the brain sees to DECIDE what to summon —
    never the full bodies."""
    index = []
    for child in sorted(_TACTICS_DIR.iterdir()):
        if not child.is_dir() or child.name.startswith("_"):
            continue
        skill = load_skill(child.name)
        if skill:
            index.append({"id": skill.id,
                          "name": skill.manifest.get("name", skill.id),
                          "summary": skill.summary,
                          "triggers": skill.triggers})
    return index
