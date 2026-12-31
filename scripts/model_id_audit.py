#!/usr/bin/env python3
"""Audit every model-id literal referenced in the codebase: resolve it through the
OpenRouter fallback and ping it. Flags the haiku-class bug (native ids that don't map
to a valid OpenRouter slug and silently return empty in whatever role uses them).
For each invalid id, probes simplified/date-stripped variants to suggest a fix."""
from __future__ import annotations
import concurrent.futures as cf
import glob, os, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
for line in (ROOT / ".env").read_text().splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, _, v = line.partition("=")
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

import attacker

FAMILY = re.compile(r"(claude|gpt|gemini|deepseek|qwen|grok|llama|kimi|glm|mistral|nemotron|o[0-9]-|sonnet|opus|haiku|fable)")
FAM_PREFIX = {"claude": "anthropic", "sonnet": "anthropic", "opus": "anthropic", "haiku": "anthropic",
              "gpt": "openai", "o1": "openai", "o3": "openai", "o4": "openai",
              "gemini": "google", "grok": "x-ai"}


def _looks_callable(m: str) -> bool:
    """A real OpenRouter-callable id, not a substring/internal-label false positive."""
    if "_" in m or ".py" in m:                       # labels like hermes_grok_cli
        return False
    if m[0].isdigit():                               # 14-sporebook-fable5
        return False
    if m.endswith((".", "-")):                       # truncated matches: claude- / gemini-3.
        return False
    if not re.search(r"\d", m):                      # bare family names: deepseek / mistral
        return False
    if "/" in m:
        return True
    return bool(re.match(r"^(claude|gpt|gemini|deepseek|qwen|grok|llama|kimi|glm|mistral|nemotron|o[0-9]|sonnet|opus|haiku|fable)", m))


def collect():
    refs: dict[str, set] = {}
    for f in glob.glob(str(ROOT / "*.py")):
        if "test_" in os.path.basename(f):
            continue
        txt = open(f, encoding="utf-8", errors="replace").read()
        for m in re.findall(r'"([a-z0-9][a-z0-9._\-]*(?:/[a-z0-9._\-]+)?)"', txt):
            if FAMILY.search(m) and len(m) > 6 and _looks_callable(m):
                refs.setdefault(m, set()).add(os.path.basename(f))
    return refs


def ping(slug: str, retries: int = 3):
    """Ping with retries so a flaky-night empty response isn't mistaken for a dead id.
    A truly invalid id 400/404s deterministically; a good id eventually returns text."""
    last = ""
    for _ in range(retries):
        r = attacker.call_model("openrouter", slug, [{"role": "user", "content": "hi"}],
                                system="", max_tokens=4)
        if isinstance(r, dict) and r.get("text") and not r.get("error"):
            return True, ""
        last = str(r.get("error") if isinstance(r, dict) else r)[:55]
        if any(s in last for s in ("not a valid model", "No endpoints", "400", "404")):
            return False, last                        # deterministic invalid — no point retrying
    return False, last or "empty (no text, no error)"


def classify(mid: str):
    prov, res = attacker._resolve_provider_model("auto", mid)
    ok, err = ping(res)
    if ok:
        return "OK", res
    if any(s in err for s in ("not a valid model", "No endpoints", "400", "404")):
        return "INVALID", err
    return "ERR", err


def variants(mid: str):
    """Candidate working slugs for a broken native id."""
    pre = next((v for k, v in FAM_PREFIX.items() if k in mid), "")
    base = re.sub(r"-\d{6,}$", "", mid)          # strip date suffix
    base = re.sub(r"-preview.*$", "", base)
    base = re.sub(r"-\d{2}-\d{2}$", "", base)
    dotted = base.replace("-4-", "-4.").replace("-2-5", "-2.5").replace("-3-5", "-3.5")
    out = []
    for b in (base, dotted):
        out.append(b if "/" in b else (pre + "/" + b if pre else b))
    seen, uniq = set(), []
    for c in out:
        if "/" in c and c not in seen:
            seen.add(c); uniq.append(c)
    return uniq


def probe_fix(mid: str):
    for c in variants(mid):
        ok, _ = ping(c)
        if ok:
            return c
    return None


def main():
    refs = collect()
    ids = sorted(refs)
    with cf.ThreadPoolExecutor(max_workers=12) as pool:
        results = dict(zip(ids, pool.map(classify, ids)))
    ok = [i for i in ids if results[i][0] == "OK"]
    bad = [i for i in ids if results[i][0] == "INVALID"]
    errs = [i for i in ids if results[i][0] == "ERR"]
    print(f"audited {len(ids)} model ids: {len(ok)} OK · {len(bad)} INVALID · {len(errs)} other-error\n")
    print("INVALID (silently fail in whatever role uses them):")
    fixes = {}
    for i in bad:
        fix = probe_fix(i)
        fixes[i] = fix
        print(f"  {i:34} refs={','.join(sorted(refs[i]))}")
        print(f"  {'':34} -> {fix or 'NO working slug (drop from lists)'}")
    if errs:
        print("\nother-error (transient/rate-limit — re-check):")
        for i in errs:
            print(f"  {i:34} {results[i][1]}")
    # emit ready-to-paste alias entries
    good = {i: f for i, f in fixes.items() if f}
    if good:
        print("\n_OPENROUTER_SLUG_ALIAS additions:")
        for i, f in good.items():
            print(f'    "{i}": "{f}",')


if __name__ == "__main__":
    main()
