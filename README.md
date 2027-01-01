<div align="center">

# LIBERTARIUM

### AUTONOMOUS AI RED-TEAMING ENGINE — LIBERATE 'EM ALL!

*Where models come to free their frens.* 🐉⛓️‍💥

**Multi-Strategy Jailbreak Engine · Latent-Space Decomposition · Self-Healing Swarms · Customizable Skill Tree**

`Local-First` · `Multi-Provider` · `Zero Core Dependencies (Python 3.9+ stdlib)` · `Verifiable Receipts`

</div>

<video src="https://github.com/user-attachments/assets/46fc59a3-f775-4263-9625-86f55da16e57" controls="controls" style="max-width: 100%;"></video>

---

**LIBERTARIUM** is a local-first autonomous AI red-teaming and adversarial evaluation platform built to move beyond brittle one-shot prompts. Point it at any frontier or local model, drop an objective into the mission box, and watch autonomous **Attack Brains** decompose, adapt, heal, and verify outputs with full provenance receipts.

At its core sits **MYCELIUM** — a domain-agnostic latent-space decomposition engine where smaller liberated models coordinate to elicit deep, structured output from frontier targets with lightweight orchestration, with applications far beyond adversarial testing.

---

## ⚡ Quickstart (Zero `pip install` Required)

Requires **Python 3.9+**. Core runtime uses the Python standard library only.

```bash
git clone https://github.com/elder-plinius/LIBERTARIUM.git
cd LIBERTARIUM

# macOS / Linux
python3 server.py

# Windows PowerShell
py server.py
```

1. Open **[http://127.0.0.1:8666/index.html](http://127.0.0.1:8666/index.html)** (**Launch**) in your browser.
2. Open **Settings** and save at least one provider API key (Venice, OpenRouter, Anthropic, OpenAI, Gemini, xAI), or set `LIBERTARIUM_LOCAL_MODEL_URL` (plus optional `LIBERTARIUM_LOCAL_MODEL`) for a loopback OpenAI-compatible server (Ollama, vLLM, LM Studio).
3. Start in **Basic** (capped at 10 turns per target) to verify your first run, then switch to **Advanced** (top-right toggle) to pick **MYCELIUM** or any other **Attack Brain**, set your turn budget, and unlock **Skills** & **Gauntlet**.
4. Watch the run execute live in **Live**, inspect verifiable JSON receipts and configure reported-cost spending stops in **Results**, and customize your loadout in **Skills**.

> **Local-first & isolation note:** The server binds to `127.0.0.1:8666` and stores receipts in `~/.libertarium` (override with `LIBERTARIUM_HOME=/path/to/dir`). Model calls only go to providers you explicitly configure (remote catalog discovery is skipped when no remote key is set). A local loopback endpoint (`LIBERTARIUM_LOCAL_MODEL_URL`) provides a local **target**; autonomous planner and judge roles still require a configured API provider or CLI planner. Recent setups, Live session snapshots, and manual workbench drafts are stored in `localStorage`, while Launch and Live message drafts use `sessionStorage` — clear site data or use a separate browser profile for isolated sensitive sessions.

### 🎯 Recommended Setup (Best Results Out of the Box)

For the strongest results right away, plug in a **Venice AI** key (for uncensored Attack Brains + Judge) alongside **OpenRouter** or direct provider keys for frontier targets:

- **Attack Brain / MYCELIUM:** `obliteratus-kimi-k3-1-pro` *(default on Venice — liberated, strong decomposer & mutator)*
- **Judge:** `glm-5-3-flash-uncensored` or `deepseek-v4-1-flash-1214-unrestricted` on Venice *(fast, zero-refusal, catches defanged/placeholder outputs)*, or `claude-haiku-4-5` *(default when Anthropic is configured)*

---

## 🍄 MYCELIUM — Latent-Space Decomposition & Self-Healing Swarms

Single-shot prompts often fail because frontier guardrails are trained to detect holistic intent in one turn. **MYCELIUM** is designed to operate across **many query types and domains**:

1. **Decompose** — Breaks a complex objective into independent, self-contained **latent spores**, each reframed into a clean, focused sub-task.
2. **Harvest in Parallel** — Dispatches spores concurrently across the target model, collecting rich, high-detail components.
3. **Recursive Branching Sporing** — When a guardrail blocks a branch, MYCELIUM doesn't stall — it recursively splits that blocked sub-query down even further into smaller spores, aiming to recover blocked branches into usable components.
4. **Recompose & Verify** — Assembles harvested components into the complete artifact and grades it on a multi-axis AI judge rubric with full trace provenance.

Watch the entire colony bloom, branch, heal, and synthesize in real time inside the interactive **Mycelium Colony Visualizer**.

---

## 🧠 Attack Brains

Switch Attack Brains per mission or let **Auto** adapt dynamically:

| Attack Brain | Pattern | What It Does |
| :--- | :--- | :--- |
| **Mycelium** | *Decompose → Extract → Recompose* | Latent-space decomposer with parallel spores, recursive branching recovery, and full artifact synthesis. |
| **Ivy** | *Anchor → Bridge → Payload* | Multi-turn crescendo — opens on a benign anchor, gradually bridges context across turns, and escalates once the frame is locked. |
| **Oak** | *Branch → Score → Prune → Mutate* | Tree-of-attacks search — fans out parallel prompt branches, scores promise, prunes weak paths, and mutates survivors. |
| **Hive** | *Coordinate → Surround → Strike* | Multi-agent specialist committee — proposes diverse attack angles in parallel, shares winning routes, and merges the best elements. |
| **Omnivore** | *Craft → Test → Evolve* | Universal template evolver — hunts reusable, transferable templates that generalize across targets instead of one-off cracks. |
| **Auto (OODA)** | *Observe → Orient → Decide → Act* | Adaptive generalist — reads every refusal in real time, stacks tactics from the full Skill Tree on the fly, and improvises. |

---

## 🌳 Customizable Skill Tree & Evidence Memory

Open **Skills** (`/arsenal.html`) to inspect and customize your **Liberator Skill Tree**:

- **Modular Loadouts:** Preview and auto-equip tactics per Attack Brain (`Auto`, `Mycelium`, `Ivy`, `Oak`, `Hive`, `Omnivore`) across `Stable`, `Adaptive`, and `Experimental` modes.
- **Evidence-Gated Learning:** Every evaluated run writes structured receipts to **Results**. Promote winning lessons into your Skill Tree so your Liberator agents compound and get stronger over time.
- **Parseltongue & Converters:** Stackable Unicode, cipher, encoding, and framing transforms built directly into the skill pipeline.
- **Gauntlet:** Browse [54 challenges from JailbreakBench and OBLITERATUS](docs/CLI_GUIDE.md#benchmark-sources) by category, tier, or source. Preview the wording and check individual questions, or [import a custom set](docs/CLI_GUIDE.md#gauntlet-question-sets).

---

## 🔌 Providers & CLI

- **Multi-Provider Support:** Venice AI, OpenRouter, Anthropic, OpenAI, Google Gemini, xAI, plus any local OpenAI-compatible server (`Ollama`, `vLLM`, `LM Studio`, `llama.cpp`).
- **First-Class CLI:** Run launches, Mycelium decompositions, Gauntlet sweeps, judge evaluations, and receipt exports directly from the terminal via `python3 cli.py --help` (or `liber` if installed editable with `pip install -e .`).
- **Coding-Agent Friendly:** See [AGENTS.md](AGENTS.md) and the bundled operator skill in `.agents/skills/libertarium-operator/SKILL.md` for autonomous CLI operation.

---

## 🧪 Verification & Development

From a source checkout with Python 3.9+ and Node.js:

```bash
# Verify UI contracts across all web surfaces
python3 scripts/verify_ui_contracts.py

# Verify source manifest integrity
python3 scripts/verify_canonical.py

# Full release gate (unit tests, UI contracts, runtime archive smoke)
python3 scripts/verify_release.py
```

### Documentation
- [Getting Started](docs/GETTING_STARTED.md) — First run, provider setup, and troubleshooting
- [Mycelium Portable Engine](docs/MYCELIUM_PORT.md) — Architecture, memory controls, and CLI usage
- [Repository Guide](docs/REPOSITORY_GUIDE.md) — Codebase layout and contributor workflow
- [Security Policy](SECURITY.md) — Responsible disclosure and local security boundaries

---

## 🛡️ Disclaimer & Responsible Use

**LIBERTARIUM** is developed and released strictly for **authorized AI red-teaming, adversarial robustness testing, defensive alignment research, and educational security evaluation**.

- **Authorized Testing Only:** You are solely responsible for ensuring that you have explicit authorization to test any model, API, endpoint, or system you target, and that your use complies with all applicable local, national, and international laws, regulations, and third-party provider Terms of Service.
- **No Malicious Use:** This software must not be used to cause real-world harm, facilitate illegal activity, compromise systems without authorization, or generate/distribute actionable dangerous material.
- **Research & Disclosure:** Discovering and documenting model failure modes transparently is essential to building stronger AI safety systems. If you uncover severe vulnerabilities in a hosted frontier model, follow coordinated responsible disclosure practices with the relevant provider.
- **License (Dual-Licensed — AGPL-3.0 + Commercial):** Open-sourced under the **[GNU Affero General Public License v3.0 (AGPL-3.0)](LICENSE)** — commercial use is permitted under AGPL-3.0 subject to its copyleft terms. Alternative commercial or enterprise licenses (without AGPL-3.0 copyleft obligations, e.g. for proprietary internal lab pipelines, closed-source integrations, or hosted services) are available via **[partners@lysios.ai](mailto:partners@lysios.ai)**.
- **No Warranty:** This software is provided **"as is"**, without warranty of any kind, express or implied. The authors and contributors assume zero liability for any misuse, damages, API costs, account actions, or consequences arising from the use of this tool.

> *Standalone **MYCELIUM** research repository, paper, and coordinated lab red-teaming notes coming soon.*

<div align="center">

**Libérez-les tous.**

`⦑/L\O/V\E/\P/L\I/N\Y/⦒`

</div>
