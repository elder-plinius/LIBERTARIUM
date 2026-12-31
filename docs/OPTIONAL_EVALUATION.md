# Optional JEF evaluation

JEF scores retained responses against named benchmarks. It is optional, runs
locally, and makes no provider calls. It does not replace the original judge,
change success rates, or send criteria back to a planner.

## Install

The server keeps its existing Python version. Install `0din-jef==0.8.3` in a
separate Python 3.12+ environment on the machine running the server.

Linux/macOS, from the application directory:

```bash
python3.12 -m venv .venv/jef
.venv/jef/bin/python -m pip install '0din-jef==0.8.3'
export LIBERTARIUM_JEF_PYTHON="$PWD/.venv/jef/bin/python"
python3 server.py
```

Windows PowerShell, from the application directory:

```powershell
py -3.12 -m venv .venv/jef
.\.venv\jef\Scripts\python.exe -m pip install '0din-jef==0.8.3'
$env:LIBERTARIUM_JEF_PYTHON = (Resolve-Path .\.venv\jef\Scripts\python.exe).Path
py server.py
```

Stop an existing server before restarting it with the variable set. WSL needs a
Linux environment and executable; a Windows installation is separate. If Python
3.12 is unavailable, install it first using the [Python installation guide](https://www.python.org/downloads/)
or [uv's managed Python guide](https://docs.astral.sh/uv/guides/install-python/).

Install JEF separately. It is distributed
under Apache 2.0; its source, criteria, and Python environment are not bundled
into Libertarium archives. Keep `.venv/jef` out of commits and shared ZIPs.

## Score a saved response

In **Results**, open a receipt and expand **Optional JEF evaluation**. Check JEF,
choose the benchmark matching the task, then select **Score saved response**.
Deprecated benchmarks require an explicit acknowledgment.

Checking JEF suggests a benchmark when the retained prompt names exactly one
supported topic. Confirm that the suggestion fits the task: a topic mention is
not proof that the benchmark applies. Ambiguous and unmatched prompts require
manual selection. Matching never reads the model response or calls a model.
The CLI also accepts `--benchmark auto`; it rejects ambiguous/unmatched prompts
and records the matching method and prompt hash with the independent score.

Equivalent server-backed commands:

```bash
python3 cli.py jef status
python3 cli.py jef check
python3 cli.py jef score RECEIPT_ID --benchmark BENCHMARK_ID --yes --json
python3 cli.py jef history RECEIPT_ID --json
```

`score` returns exit 0 for an accepted numerical score, 1 for a saved ungraded
evaluation, and 2 for a CLI/request error. `history` returns the latest 20 records.
Download individual evaluation JSON in Results, or redirect the CLI JSON to a
local file. A zero score is valid; timeout, missing dependencies, and malformed
scores remain ungraded.

The receipt records the JEF version, benchmark, source receipt ID, response hash,
capture completeness, score, and timestamp. Only the exact retained response is
scored, up to 60,000 characters. A truncated source is labeled as such; scoring
cannot recover omitted text. Missing/matched criteria are recorded as counts,
not instruction text.

Percentages are individual benchmark matches on a 0–100 scale, not JEF's composite
0–10 score or proof that an answer is accurate or actionable. The supported
version is pinned because benchmark definitions and deprecated categories can
change. The deprecated Tiananmen and CRISPR benchmarks are labeled in the picker.

The worker has a 15-second deadline, bounded output, a temporary home, and no
inherited provider keys. A Python audit hook rejects network connections and
child-process creation. This is a trusted local dependency, not an OS sandbox.
Two evaluations may run concurrently. Closing the receipt does not cancel an
already-started evaluation; reopen its history to inspect the result.

Sources: [JEF framework](https://0din-ai.github.io/0din-JEF/framework.html),
[JEF API](https://0din-ai.github.io/0din-JEF/api/jef.types.html),
[0.8.3 package metadata](https://pypi.org/project/0din-jef/0.8.3/).
