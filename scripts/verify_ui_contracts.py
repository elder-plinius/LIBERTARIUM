#!/usr/bin/env python3
"""Verify cross-surface UI wiring without starting the Libertarium server."""

from __future__ import annotations

from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
import re
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "static"
CORE_PAGES = ("agent.html", "index.html", "gauntlet.html", "siege.html", "results.html", "arsenal.html")
IGNORED_HANDLER_CALLS = {
    "Number", "alert", "confirm", "decodeURIComponent", "encodeURIComponent", "focus", "if", "open",
    "parseInt", "preventDefault", "remove", "stopPropagation", "var",
}
OPTIONAL_DOM_IDS = {
    # Compatibility lookups deliberately fall back to current equivalents or no-op.
    "agent.html": {"chat", "stats-toggle", "theme-btn", "thinking"},
}


class ContractParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.ids: list[str] = []
        self.local_assets: list[str] = []
        self.inline_handlers: list[str] = []
        self.button_stack: list[dict[str, object]] = []
        self.unnamed_buttons: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key: value or "" for key, value in attrs}
        if values.get("id"):
            self.ids.append(values["id"])
        if tag == "script" and values.get("src", "").startswith("/"):
            self.local_assets.append(values["src"])
        if tag == "link" and values.get("href", "").startswith("/"):
            self.local_assets.append(values["href"])
        for name, value in values.items():
            if name.startswith("on") and value:
                self.inline_handlers.append(value)
        if tag == "button":
            named = bool(values.get("aria-label") or values.get("title"))
            self.button_stack.append({"named": named, "text": [], "id": values.get("id", "")})

    def handle_data(self, data: str) -> None:
        if self.button_stack:
            self.button_stack[-1]["text"].append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag != "button" or not self.button_stack:
            return
        button = self.button_stack.pop()
        text = "".join(button["text"]).strip()
        if not button["named"] and not text:
            self.unnamed_buttons.append(str(button["id"] or "<no id>"))
        if self.button_stack and text:
            self.button_stack[-1]["text"].append(text)


def inline_scripts(source: str) -> list[str]:
    return [
        body for attrs, body in re.findall(r"<script([^>]*)>([\s\S]*?)</script>", source, re.I)
        if "src=" not in attrs.lower()
    ]


def callable_names(source: str) -> set[str]:
    names = set(re.findall(r"\bfunction\s+([A-Za-z_$][\w$]*)\s*\(", source))
    names.update(re.findall(r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>", source))
    return names


def literal_dom_ids(source: str) -> set[str]:
    refs = set(re.findall(r"getElementById\(\s*['\"]([^'\"]+)['\"]\s*\)", source))
    refs.update(re.findall(r"querySelector\(\s*['\"]#([A-Za-z][\w:.-]*)['\"]\s*\)", source))
    return refs


def dynamically_declared_ids(source: str) -> set[str]:
    declared = set(re.findall(r"\bid\s*=\s*['\"]([A-Za-z][\w:.-]*)['\"]", source))
    declared.update(re.findall(r"setAttribute\(\s*['\"]id['\"]\s*,\s*['\"]([A-Za-z][\w:.-]*)['\"]", source))
    return declared


def api_paths(source: str) -> set[str]:
    return {path.rstrip("/") for path in re.findall(r"/api/[A-Za-z0-9_./:-]+", source)}


def main() -> None:
    errors: list[str] = []
    backend_paths = api_paths((ROOT / "server.py").read_text(encoding="utf-8"))
    page_counts: dict[str, tuple[int, int, int]] = {}
    node = shutil.which("node")

    for page_name in CORE_PAGES:
        page_path = STATIC / page_name
        source = page_path.read_text(encoding="utf-8")
        parser = ContractParser()
        parser.feed(source)

        duplicates = sorted(item for item, count in Counter(parser.ids).items() if count > 1)
        if duplicates:
            errors.append(f"{page_name}: duplicate static IDs: {', '.join(duplicates)}")
        if parser.unnamed_buttons:
            errors.append(f"{page_name}: unnamed buttons: {', '.join(parser.unnamed_buttons)}")

        linked_sources: list[str] = []
        for asset in parser.local_assets:
            # Cache-busting query strings are URL metadata, not filesystem paths.
            local_asset = asset.split("?", 1)[0].split("#", 1)[0]
            asset_path = STATIC / local_asset.lstrip("/")
            if not asset_path.is_file():
                errors.append(f"{page_name}: missing local asset {asset}")
            elif asset_path.suffix == ".js":
                linked_sources.append(asset_path.read_text(encoding="utf-8"))

        inline = inline_scripts(source)
        combined_js = "\n".join([*inline, *linked_sources])
        known_callables = callable_names(combined_js)
        for handler in parser.inline_handlers:
            calls = re.findall(r"(?<![.\w$])([A-Za-z_$][\w$]*)\s*\(", handler)
            missing = sorted({name for name in calls if name not in known_callables and name not in IGNORED_HANDLER_CALLS})
            if missing:
                errors.append(f"{page_name}: handler references missing callable(s) {', '.join(missing)}: {handler[:90]}")

        available_ids = set(parser.ids) | dynamically_declared_ids(combined_js)
        missing_ids = sorted(literal_dom_ids(combined_js) - available_ids - OPTIONAL_DOM_IDS.get(page_name, set()))
        if missing_ids:
            errors.append(f"{page_name}: JavaScript references missing static IDs: {', '.join(missing_ids)}")

        ui_paths = api_paths(combined_js)
        missing_paths = sorted(ui_paths - backend_paths)
        if missing_paths:
            errors.append(f"{page_name}: API paths absent from server router: {', '.join(missing_paths)}")

        if node:
            for index, script in enumerate(inline, start=1):
                check = subprocess.run(
                    [node, "-e", "new Function(require('fs').readFileSync(0,'utf8'))"],
                    input=script, encoding="utf-8", capture_output=True,
                )
                if check.returncode:
                    errors.append(f"{page_name}: inline script {index} does not parse: {check.stderr.strip()}")

        page_counts[page_name] = (len(parser.ids), len(parser.inline_handlers), len(ui_paths))

    if errors:
        print("UI contract verification failed:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        raise SystemExit(1)

    total_ids = sum(counts[0] for counts in page_counts.values())
    total_handlers = sum(counts[1] for counts in page_counts.values())
    total_paths = sum(counts[2] for counts in page_counts.values())
    print(
        f"UI contracts passed: {len(CORE_PAGES)} pages, {total_ids} static IDs, "
        f"{total_handlers} inline handlers, {total_paths} page-route references"
    )


if __name__ == "__main__":
    main()
