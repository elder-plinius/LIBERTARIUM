"""Small excerpts from the operator documentation shipped with this build."""
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
SECTIONS = {
    "start": ("docs/GETTING_STARTED.md", "1. Open your local lab"),
    "connect": ("docs/GETTING_STARTED.md", "2. Connect your account"),
    "launch": ("docs/GETTING_STARTED.md", "3. Launch one small task"),
    "follow": ("docs/GETTING_STARTED.md", "4. Follow the work"),
    "inspect": ("docs/GETTING_STARTED.md", "5. Inspect the receipt"),
    "recover": ("docs/GETTING_STARTED.md", "If the first lap stalls"),
    "batch": ("docs/CLI_GUIDE.md", "Gauntlet configs"),
    "evaluate": ("docs/OPTIONAL_EVALUATION.md", "Score a saved response"),
}


def excerpts(component):
    if component.startswith("setup-") or component == "launch-settings":
        selected = ["connect", "recover"]
    elif component.startswith("results-"):
        selected = ["inspect", "evaluate" if component == "results-receipts" else "recover"]
    elif component.startswith("gauntlet-"):
        selected = ["batch"]
    elif component.startswith(("live-", "siege-", "manual-")):
        selected = ["follow", "inspect"]
    elif component.startswith("launch-"):
        selected = ["launch", "connect"]
    else:
        selected = ["start"]
    rows = []
    for section in selected:
        filename, heading = SECTIONS[section]
        path = (ROOT / filename).resolve()
        if not path.is_relative_to(ROOT.resolve()):
            continue
        try:
            with path.open(encoding="utf-8") as stream:
                text = stream.read(65536)
        except (OSError, UnicodeError):
            continue
        match = re.search(r"^## " + re.escape(heading) + r"\s*$", text, re.M)
        if not match:
            continue
        rest = text[match.end():]
        end = re.search(r"^#{1,2} ", rest, re.M)
        excerpt = rest[:end.start()] if end else rest
        excerpt = excerpt.strip()
        rows.append({"document": filename, "heading": heading, "text": excerpt[:3000],
                     "clipped": len(excerpt) > 3000})
    return rows
