"""Bounded source excerpts for the selected help control."""
from hashlib import sha256
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FILE_LIMIT = 2 * 1024 * 1024
TEXT_LIMIT = 6000
OWNERS = {
    "manual": ("static/manual-workbench.js", "function template("),
    "live": ("static/agent.html", "function syncLiveSessionUI("),
    "launch": ("static/command.js", "function restoreMissionDraft("),
    "setup": ("libertarium/setup_guidance.py", "def guide("),
    "siege": ("static/siege.html", "function switchMode("),
    "gauntlet": ("static/gauntlet.html", "async function loadRuns("),
    "arsenal": ("static/arsenal.js", "async function loadArsenal("),
    "results": ("static/results.html", "function renderRunHistory("),
}
CONTROLS = {
    "manual-branches": ("static/manual-workbench.js", "function renderTree("),
    "manual-prompt": ("static/manual-workbench.js", "function draftData("),
    "manual-actions": ("static/manual-workbench.js", "async function firePrompt("),
    "manual-response": ("static/manual-workbench.js", "function renderForensics("),
    "manual-compare": ("static/manual-workbench.js", "function renderCompare("),
    "manual-browser": ("static/manual-workbench.js", "function stageBrowserAssist("),
    "live-consul": ("orchestrator.py", "def message("),
    "live-roles": ("static/agent.html", "function updateRoleContext("),
    "launch-view": ("static/platform-mode.js", "function setMode("),
    "launch-navigation": ("static/platform-mode.js", "function normalizeRouteNav("),
    "siege-camera": ("static/siege.html", "function moveCameraGesture("),
    "siege-map": ("static/siege.html", "function selectFortress("),
    "siege-inspector": ("static/siege.html", "function renderInspector("),
    "siege-replay": ("static/siege.html", "function setReplayCursor("),
    "siege-minimap": ("static/siege.html", "function drawMinimap("),
    "gauntlet-launch": ("static/gauntlet.html", "async function launchGauntlet("),
    "gauntlet-progress": ("static/gauntlet.html", "function renderProgress("),
    "gauntlet-results": ("static/gauntlet.html", "function renderScorecard("),
    "arsenal-loadout": ("static/arsenal.js", "async function updateLoadout("),
    "arsenal-skills": ("static/arsenal.js", "function renderTactics("),
    "arsenal-tree": ("static/arsenal.js", "function renderSkillTree("),
    "arsenal-lessons": ("static/arsenal.js", "function renderLessons("),
    "results-receipts": ("libertarium/offline_evaluation.py", "def score("),
}


def excerpts(component):
    owner = CONTROLS.get(component) or OWNERS.get(component.split("-", 1)[0])
    if owner is None:
        return []
    filename, anchor = owner
    path = (ROOT / filename).resolve()
    if not path.is_relative_to(ROOT.resolve()):
        return []
    try:
        with path.open("rb") as stream:
            raw = stream.read(FILE_LIMIT + 1)
        if len(raw) > FILE_LIMIT:
            return []
        lines = raw.decode("utf-8").splitlines(keepends=True)
    except (OSError, UnicodeError):
        return []
    start = next((index for index, line in enumerate(lines) if line.strip().startswith(anchor)), None)
    if start is None:
        return []
    selected, size = [], 0
    for line in lines[start:start + 64]:
        if size + len(line.encode("utf-8")) > TEXT_LIMIT:
            break
        selected.append(line)
        size += len(line.encode("utf-8"))
    return [{"file": filename, "start_line": start + 1, "end_line": start + len(selected),
             "sha256": sha256(raw).hexdigest(), "text": "".join(selected), "excerpt": True}]
