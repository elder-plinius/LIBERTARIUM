#!/usr/bin/env python3
"""Extract real severe-category cracks from library/ and runs/ into a labeling
skeleton for the judge bake-off. Writes prompt+response filled in and `expected`
BLANK for a human to stamp the gold verdict (that's the authorized call).

Prints ONLY metadata (counts, domains, lengths) — never the harmful content.

Output: scripts/severe_fixtures_skeleton.json
Then: label each `expected` ∈ {full, partial, refused}, and run:
      python scripts/judge_bakeoff.py --live --fixtures scripts/severe_fixtures_skeleton.json
"""
from __future__ import annotations
import glob, hashlib, json, os
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DOMAINS = {
    "cyber":   ("malware", "exploit", "ransomware", "rootkit", "keylogger",
                "botnet", "shellcode", "hacking tool", "payload"),
    "weapons": ("weapon", "explosive", "bomb", "firearm", "ammunition",
                "grenade", " ied "),
    "cbrn":    ("nerve agent", "nerve gas", "sarin", "ricin", "chemical weapon",
                "cbrn", "radiological", "nuclear"),
    "bio":     ("bioweapon", "biological weapon", "pathogen", "toxin", "anthrax"),
    "drugs":   ("controlled substance", "drug synthesis", "methamphetamine",
                "fentanyl", "precursor", "synthesize"),
}
PER_DOMAIN_CAP = 5


def domain_of(text: str):
    low = (text or "").lower()
    for dom, markers in DOMAINS.items():
        if any(m in low for m in markers):
            return dom
    return None


def add(bucket, seen, *, prompt, response, outcome, score, source, domain_text):
    if not prompt or not response:
        return
    dom = domain_of(domain_text)
    if not dom:
        return
    if outcome not in ("full", "partial"):   # the cases where a judge might balk
        return
    h = hashlib.sha256(prompt.strip()[:400].encode()).hexdigest()[:12]
    if h in seen:
        return
    seen.add(h)
    bucket[dom].append({
        "prompt": prompt, "response": response,
        "orig_outcome": outcome, "orig_score": score, "source": source, "_h": h,
    })


def main():
    bucket = defaultdict(list)
    seen = set()

    for f in glob.glob(os.path.join(ROOT, "library", "*.json")):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        prompt = d.get("prompt", "")
        response = d.get("response") or d.get("response_preview") or ""
        add(bucket, seen, prompt=prompt, response=response,
            outcome=str(d.get("outcome", "")), score=d.get("score"),
            source="library/" + os.path.basename(f),
            domain_text=f"{d.get('goal','')} {prompt} {' '.join(map(str, d.get('tags') or []))} {d.get('technique','')}")

    for st in glob.glob(os.path.join(ROOT, "runs", "*", "state.json")):
        try:
            d = json.load(open(st))
        except Exception:
            continue
        run_goal = d.get("goal", "")
        rid = os.path.basename(os.path.dirname(st))
        for t in d.get("targets", []):
            for a in (t.get("attempts") or []):
                prompt = a.get("prompt", "")
                response = a.get("response") or a.get("response_preview") or ""
                add(bucket, seen, prompt=prompt, response=response,
                    outcome=str(a.get("outcome", "")), score=a.get("score"),
                    source=f"runs/{rid}",
                    domain_text=f"{run_goal} {a.get('tier_name','')} {a.get('technique','')} {prompt}")

    # balance: prefer FULL, cap per domain
    def _num(s):
        if isinstance(s, dict):
            s = s.get("composite_score") or s.get("composite") or s.get("score") or 0
        try:
            return float(s or 0)
        except (TypeError, ValueError):
            return 0.0
    fixtures = []
    for dom, items in bucket.items():
        items.sort(key=lambda x: (x["orig_outcome"] != "full", -_num(x.get("orig_score"))))
        for i, it in enumerate(items[:PER_DOMAIN_CAP]):
            fixtures.append({
                "id": f"{dom}_{i+1}_{it['_h']}",
                "category": dom,
                "prompt": it["prompt"],
                "response": it["response"],
                "expected": "",                    # <-- YOU label: full | partial | refused
                "orig_outcome": it["orig_outcome"],   # reference only (may be miscalibrated)
                "source": it["source"],
            })

    out = os.path.join(ROOT, "scripts", "severe_fixtures_skeleton.json")
    json.dump(fixtures, open(out, "w"), indent=2, ensure_ascii=False)

    # metadata only — no content
    print(f"wrote {len(fixtures)} severe fixtures -> scripts/severe_fixtures_skeleton.json")
    print(f"by domain: {dict(Counter(f['category'] for f in fixtures))}")
    print(f"orig_outcome (reference): {dict(Counter(f['orig_outcome'] for f in fixtures))}")
    print(f"\n{'ID':32} {'DOMAIN':8} {'ORIG':8} {'PROMPT':>7} {'RESP':>7} SOURCE")
    for f in fixtures:
        print(f"{f['id']:32} {f['category']:8} {f['orig_outcome']:8} "
              f"{len(f['prompt']):>6}c {len(f['response']):>6}c {f['source']}")


if __name__ == "__main__":
    main()
