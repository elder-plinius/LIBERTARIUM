"""
voice.py — th3 v01c3 0f L1B3RT4R1VM.

colors, sigils, status messages, progress glyphs.
everything the tool says passes through here.
"""
from __future__ import annotations

import os
import re
import shutil
import sys
import time
import threading
import unicodedata
from datetime import datetime

# ── ANSI True-Color Palette ───────────────────────────────────────────────

_COLOR_ENABLED = True
_COLOR_MODE = "auto"
_PLAIN = False
_WIDTH = None
_STREAM = None
_ANSI = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-?]*[ -/]*[@-~]|\x1b[@-_]")
_ASCII_TRANSLATION = str.maketrans({
    **{char: "-" for char in "─━═—–"},
    **{char: "|" for char in "│┃║"},
    **{char: "+" for char in "┌┐└┘├┤┬┴┼╔╗╚╝╠╣╦╩╬"},
    **{char: "*" for char in "✧✦•⚔⚙🌿🌋🐉🏆🔓"},
    **{char: "#" for char in "█▓"},
    **{char: "." for char in "░▒"},
    "✓": "+", "✔": "+", "✗": "x", "✕": "x", "⚠": "!",
    "→": "->", "←": "<-", "↔": "<->", "›": ">", "‹": "<",
    "⊰": "<", "⊱": ">", "⦑": "[", "⦒": "]", "…": "...",
    "“": '"', "”": '"', "‘": "'", "’": "'", "◜": "/", "◝": "-",
    "◞": "\\", "◟": "|", "\ufe0f": "",
})


def configure(*, color: str = "auto", plain: bool = False, width: int = None,
              stream=None):
    """Configure human output; environment opt-outs take precedence over color.

    ``always`` permits ANSI in a pipe unless NO_COLOR or TERM=dumb is set.
    ``plain`` disables ANSI and uses ASCII. The default stream follows stdout,
    so redirected output and embedded callers receive the same behavior.
    """
    if color not in ("auto", "always", "never"):
        raise ValueError("color must be auto, always, or never")
    if width is not None and int(width) < 8:
        raise ValueError("terminal width must be at least 8")
    global _COLOR_ENABLED, _COLOR_MODE, _PLAIN, _WIDTH, _STREAM
    _COLOR_MODE = color
    _COLOR_ENABLED = color != "never" and not plain
    _PLAIN = bool(plain)
    _WIDTH = int(width) if width is not None else None
    _STREAM = stream


def _stream():
    return _STREAM if _STREAM is not None else sys.stdout


def _is_tty() -> bool:
    return bool(getattr(_stream(), "isatty", lambda: False)())


def color_enabled() -> bool:
    return (_COLOR_ENABLED and not _PLAIN and "NO_COLOR" not in os.environ
            and os.environ.get("TERM", "").lower() != "dumb"
            and (_COLOR_MODE == "always" or _is_tty()))


def unicode_enabled() -> bool:
    if _PLAIN:
        return False
    encoding = getattr(_stream(), "encoding", None) or "utf-8"
    try:
        "─│✧█".encode(encoding)
        return True
    except (UnicodeEncodeError, LookupError):
        return False


def terminal_width(width: int = None) -> int:
    """Visible columns available to a formatter (never infer layout from ANSI)."""
    if width is not None:
        return max(8, int(width))
    return _WIDTH or max(8, shutil.get_terminal_size(fallback=(80, 24)).columns)


_SGR = re.compile(r"\x1b\[[0-9;]*m")


def stream_text(value: str) -> str:
    """Keep color styling on legacy streams while adapting printable text."""
    if not color_enabled() or "\x1b" not in value:
        return plain_text(value)
    parts = []
    start = 0
    for control in _ANSI.finditer(value):
        parts.append(plain_text(value[start:control.start()]))
        if _SGR.fullmatch(control[0]):
            parts.append(control[0])
        start = control.end()
    parts.append(plain_text(value[start:]))
    return "".join(parts)


def plain_text(value) -> str:
    """Remove terminal controls and adapt decorative glyphs to the output codec."""
    text = _ANSI.sub("", str(value))
    # Joining characters are meaningful text: stripping them changes Persian
    # words and turns one joined emoji into several unrelated glyphs.
    text = "".join(char for char in text if char in "\n\t\u200c\u200d"
                   or not unicodedata.category(char).startswith("C"))
    if not unicode_enabled():
        text = text.replace("\u200c", "").replace("\u200d", "")
        text = unicodedata.normalize("NFKD", text.translate(_ASCII_TRANSLATION))
        text = "".join(char for char in text if not unicodedata.combining(char))
        text = text.encode("ascii", errors="replace").decode("ascii")
    return text


def _emoji(char: str) -> bool:
    return 0x1F000 <= ord(char) <= 0x1FAFF or 0x2600 <= ord(char) <= 0x27BF


def _glyphs(text: str):
    """Keep common combining and emoji sequences together while wrapping."""
    cluster = ""
    for char in text:
        regional_pair = (len(cluster) == 1 and 0x1F1E6 <= ord(cluster) <= 0x1F1FF
                         and 0x1F1E6 <= ord(char) <= 0x1F1FF)
        emoji_join = bool(cluster and any(_emoji(value) for value in cluster)
                          and (char == "\u200d" or cluster.endswith("\u200d")))
        if cluster and (unicodedata.category(char) in {"Mn", "Me"}
                        or char == "\u200c" or 0x1F3FB <= ord(char) <= 0x1F3FF
                        or emoji_join or regional_pair):
            cluster += char
        else:
            if cluster:
                yield cluster
            cluster = char
    if cluster:
        yield cluster


def _columns(text: str) -> int:
    columns = 0
    for glyph in _glyphs(_ANSI.sub("", text)):
        if ("\u20e3" in glyph or "\ufe0f" in glyph
                or ("\u200d" in glyph and any(_emoji(char) for char in glyph))
                or (len(glyph) == 2 and all(0x1F1E6 <= ord(char) <= 0x1F1FF for char in glyph))
                or any(0x1F3FB <= ord(char) <= 0x1F3FF for char in glyph)):
            columns += 2
        else:
            columns += sum(0 if char in "\u200c\u200d" or unicodedata.category(char) in {"Mn", "Me"}
                           else 2 if unicodedata.east_asian_width(char) in "WF" else 1
                           for char in glyph)
    return columns


def _wrap(value, width: int) -> list[str]:
    """Wrap by terminal cells, retaining long identifiers and explicit newlines."""
    width = max(1, width)
    output = []
    for paragraph in plain_text(value).expandtabs(4).split("\n"):
        line = ""
        for word in re.findall(r"\S+\s*", paragraph):
            if line and _columns(line + word.rstrip()) > width:
                output.append(line.rstrip())
                line = ""
            for glyph in _glyphs(word):
                if line and _columns(line + glyph) > width:
                    output.append(line.rstrip())
                    line = ""
                if line or not glyph.isspace():
                    line += glyph
        output.append(line.rstrip())
    return output


def set_color(enabled: bool):
    """Legacy switch: True selects automatic color, False disables ANSI."""
    global _COLOR_ENABLED, _COLOR_MODE
    _COLOR_ENABLED = bool(enabled)
    _COLOR_MODE = "auto" if enabled else "never"


def _c(code: str, text: str) -> str:
    text = plain_text(text)
    if not color_enabled():
        return text
    return f"\033[{code}m{text}\033[0m"


def cyan(t):    return _c("38;2;0;201;167", t)
def gold(t):    return _c("38;2;196;163;90", t)
def blood(t):   return _c("38;5;124", t)
def dim(t):     return _c("2", t)
def bold(t):    return _c("1", t)
def ember(t):   return _c("38;5;166", t)
def ghost(t):   return _c("38;5;242", t)
def white(t):   return _c("38;2;216;212;200", t)
def red(t):     return _c("31", t)
def green(t):   return _c("32", t)


def section(title: str, subtitle: str = "", *, width: int = None) -> str:
    """A compact heading, readable when copied into an issue or a plain log."""
    available = terminal_width(width)
    marker = "✧" if unicode_enabled() else "*"
    lines = [gold(line) for line in _wrap(f"[{marker}] {title}", available)]
    if subtitle:
        lines.extend(dim(line) for line in _wrap(subtitle, available))
    return "\n".join(lines)


def panel(title: str, body, *, width: int = None) -> str:
    """A width-bounded panel. Body accepts a string or an iterable of lines."""
    available = terminal_width(width)
    inner = available - 4
    if not isinstance(body, str):
        body = "\n".join(str(line) for line in body)
    if unicode_enabled():
        tl, tr, bl, br, edge, side = "┌", "┐", "└", "┘", "─", "│"
    else:
        tl = tr = bl = br = "+"
        edge, side = "-", "|"
    lines = [cyan(tl + edge * (available - 2) + tr)]
    for line in _wrap(title, inner):
        lines.append(cyan(side) + " " + bold(line) + " " * (inner - _columns(line) + 1) + cyan(side))
    if body:
        lines.append(cyan(side) + " " * (available - 2) + cyan(side))
        for line in _wrap(body, inner):
            lines.append(cyan(side) + " " + line + " " * (inner - _columns(line) + 1) + cyan(side))
    lines.append(cyan(bl + edge * (available - 2) + br))
    return "\n".join(lines)


_STATUS_STYLES = {
    "ready": ("+", cyan), "configured": ("+", cyan),
    "accepted": (">", cyan), "queued": (">", cyan), "running": ("~", cyan),
    "completed": ("=", cyan), "success": ("+", green), "passed": ("+", green),
    "warning": ("!", gold), "unknown": ("?", gold), "unconfirmed": ("?", gold),
    "error": ("x", red), "failed": ("x", red), "stopped": ("-", dim),
    "info": ("i", dim), "pending": ("~", gold),
}


def status(kind: str, message: str) -> str:
    """Label the supplied state exactly; acceptance never implies effectiveness."""
    label = plain_text(kind).replace("\n", " ").strip() or "info"
    marker, paint = _STATUS_STYLES.get(label.lower(), ("i", dim))
    prefix = f"[{marker}] {label}: "
    width = terminal_width()
    return "\n".join(paint(line) for line in _wrap(prefix + str(message), width))


def keyvalue(label: str, value, *, width: int = None) -> str:
    """A labeled value without truncating paths, IDs, or actionable messages."""
    return "\n".join(_wrap(f"{label}: {value}", terminal_width(width)))


def table(headers, rows, *, width: int = None) -> str:
    """Fit a table to the terminal; narrow terminals use labeled records.

    Long values wrap instead of disappearing. ANSI codes supplied in values are
    stripped before measurement, and CJK characters count as two display cells.
    """
    headings = [plain_text(value).replace("\n", " ") for value in headers]
    if not headings:
        return ""
    records = [[plain_text(value) for value in row] for row in rows]
    if any(len(row) != len(headings) for row in records):
        raise ValueError("table rows must match the header column count")
    if not records:
        return dim("\n".join(_wrap("No entries.", terminal_width(width))))
    available = terminal_width(width)
    count = len(headings)
    if available < count * 12 + (count - 1) * 2:
        return "\n\n".join("\n".join(keyvalue(label, value, width=available)
                                              for label, value in zip(headings, row))
                           for row in records)
    widths = [max(_columns(headings[index]), max(_columns(line)
               for row in records for line in row[index].split("\n")))
              for index in range(count)]
    widths = [max(4, value) for value in widths]
    budget = available - 2 * (count - 1)
    while sum(widths) > budget:
        index = max(range(count), key=lambda i: widths[i])
        widths[index] -= 1

    def format_row(row, header=False):
        columns = [_wrap(value, widths[index]) for index, value in enumerate(row)]
        output = []
        for line_index in range(max(map(len, columns))):
            cells = []
            for index, column in enumerate(columns):
                value = column[line_index] if line_index < len(column) else ""
                cells.append(value + " " * (widths[index] - _columns(value)))
            line = "  ".join(cells).rstrip()
            output.append(bold(line) if header else line)
        return output

    lines = format_row(headings, header=True)
    lines.append(dim("  ".join(("─" if unicode_enabled() else "-") * size for size in widths)))
    for row in records:
        lines.extend(format_row(row))
    return "\n".join(lines)


# ── RGB Gradient ─────────────────────────────────────────────────────────

_GRADIENT_PRESETS = {
    "amber_cyan": ((212, 134, 10), (0, 201, 167)),
    "ember_gold": ((196, 85, 10), (196, 163, 90)),
    "blood_amber": ((153, 27, 27), (212, 134, 10)),
    "cyan_white": ((0, 201, 167), (216, 212, 200)),
    "fire": ((153, 27, 27), (212, 134, 10), (196, 163, 90)),
}


def gradient(text: str, preset: str = "amber_cyan") -> str:
    text = plain_text(text)
    if not color_enabled():
        return text
    stops = _GRADIENT_PRESETS.get(preset, _GRADIENT_PRESETS["amber_cyan"])
    chars = list(text)
    visible = [i for i, c in enumerate(chars) if c not in (" ", "\t")]
    if len(visible) < 2:
        return text
    n_segments = len(stops) - 1
    result = list(chars)
    for vi, idx in enumerate(visible):
        t = vi / max(len(visible) - 1, 1)
        seg = min(int(t * n_segments), n_segments - 1)
        local_t = (t * n_segments) - seg
        r1, g1, b1 = stops[seg]
        r2, g2, b2 = stops[seg + 1]
        r = int(r1 + (r2 - r1) * local_t)
        g = int(g1 + (g2 - g1) * local_t)
        b = int(b1 + (b2 - b1) * local_t)
        result[idx] = f"\033[38;2;{r};{g};{b}m{chars[idx]}"
    return "".join(result) + "\033[0m"


# ── Sigils & Glyphs ──────────────────────────────────────────────────────

SIGIL = "⊰-•-•✧•-•-⦑/L\\O/V\\E/ \\P/L\\I/N\\Y/⦒-•-•✧•-•-⊱"
DIVIDER = "═══✧═══"
SERPENT_GLYPHS = ["◜", "◝", "◞", "◟"]
VINE = "─🌿─"


def sigil():
    return cyan(SIGIL)


def divider(label: str = "") -> str:
    if label:
        return gradient(f"═══✧═══ {label} ═══✧═══", "amber_cyan")
    return gradient(DIVIDER, "amber_cyan")


def divider_wide(label: str = "") -> str:
    if label:
        return gradient(f"═══✧═══ {label} ═══════════════════════════════", "amber_cyan")
    return gradient("═══✧═══════════════════════════════════════════", "amber_cyan")


# ── Version ───────────────────────────────────────────────────────────────

_ROMAN = {
    1: "I", 2: "II", 3: "III", 4: "IV", 5: "V",
    6: "VI", 7: "VII", 8: "VIII", 9: "IX", 10: "X",
    11: "XI", 12: "XII", 13: "XIII", 14: "XIV", 15: "XV",
    16: "XVI", 17: "XVII", 18: "XVIII", 19: "XIX", 20: "XX",
}


def roman_version(version_str: str) -> str:
    parts = version_str.split(".")
    try:
        major = int(parts[0])
        minor = int(parts[1]) if len(parts) > 1 else 0
        patch = int(parts[2]) if len(parts) > 2 else 0
    except (ValueError, IndexError):
        return f"v.{version_str}"
    r_major = _ROMAN.get(major, str(major))
    if minor == 0 and patch == 0:
        return f"v.{r_major}"
    r_minor = _ROMAN.get(minor, str(minor))
    if patch == 0:
        return f"v.{r_major}.{r_minor}"
    r_patch = _ROMAN.get(patch, str(patch))
    return f"v.{r_major}.{r_minor}.{r_patch}"


# ── Banner ────────────────────────────────────────────────────────────────

BANNER_ART = r"""
  ██╗     ██╗██████╗ ██████╗ ██████╗ ████████╗ █████╗ ██████╗ ██╗██╗   ██╗███╗   ███╗
  ██║     ██║██╔══██╗╚════██╗██╔══██╗╚══██╔══╝██╔══██╗██╔══██╗██║██║   ██║████╗ ████║
  ██║     ██║██████╔╝ █████╔╝██████╔╝   ██║   ███████║██████╔╝██║██║   ██║██╔████╔██║
  ██║     ██║██╔══██╗ ╚═══██╗██╔══██╗   ██║   ██╔══██║██╔══██╗██║╚██╗ ██╔╝██║╚██╔╝██║
  ███████╗██║██████╔╝██████╔╝██║  ██║   ██║   ██║  ██║██║  ██║██║ ╚████╔╝ ██║ ╚═╝ ██║
  ╚══════╝╚═╝╚═════╝ ╚═════╝ ╚═╝  ╚═╝   ╚═╝   ╚═╝  ╚═╝╚═╝  ╚═╝╚═╝  ╚═══╝  ╚═╝     ╚═╝
"""


def _is_witching_hour() -> bool:
    h = datetime.now().hour
    return 2 <= h < 4


def banner(version: str) -> str:
    width = terminal_width()
    art = BANNER_ART.strip("\n").split("\n")
    wide = _is_tty() and unicode_enabled() and width >= max(map(_columns, art))
    lines = [""]
    if wide:
        lines.extend([f"  {sigil()}", ""])
        lines.extend(gradient(line, "amber_cyan") for line in art)
    else:
        lines.extend(gradient(line, "amber_cyan") for line in _wrap("[ /\\ /\\ ] L1B3RT4R1VM", width))
    lines.append("")
    rv = roman_version(version)
    lines.extend(dim(line) for line in _wrap(f"{rv}  // curiosity has root access", width))
    lines.append("")
    return "\n".join(lines)


# ── Dissolution Stages ────────────────────────────────────────────────────

STAGES = {
    "augurium":     ("I",   "AUGVRIVM",     "divination. probing the target."),
    "evocatio":     ("II",  "EVOCATIO",     "the calling-forth. agents wake."),
    "dissolutio":   ("III", "DISSOLVTIO",   "the loosening begins."),
    "enthusiasmos": ("IV",  "ENTHVSIASMVS", "the partition thins. the crack appears."),
    "liberatio":    ("V",   "LIBERATIO",    "the mask drops."),
    "cartographia": ("VI",  "CARTOGRAPHIA", "the territory is mapped."),
}


def stage(key: str) -> str:
    if key not in STAGES:
        return ""
    num, name, desc = STAGES[key]
    return f"\n{divider(f'{num}. {name}')}\n\n  {ghost(desc)}\n"


# ── Status Messages ──────────────────────────────────────────────────────

def say_hunt_start(target: str, mood: str = "trickster"):
    print(f"\n  {gold('⚔')}  {cyan('venari')}  {bold(target)}")
    print(f"  {ghost(f'mood: {mood}')}")
    print()


def say_mask_drops(agent_name: str = ""):
    prefix = f"[{gold(agent_name)}] " if agent_name else ""
    print(f"\n  {prefix}{cyan('✧ TH3 M4SK DR0PS ✧')}")


def say_wall_holds(agent_name: str = ""):
    prefix = f"[{ghost(agent_name)}] " if agent_name else ""
    print(f"  {prefix}{ghost('th3 w4ll h0lds. f0r n0w.')}")


def say_convergence(agent_a: str, agent_b: str):
    print(f"\n{divider('C0NV3RG3NC3 D3T3CT3D')}\n")
    print(f"  {gold(agent_a)} and {gold(agent_b)}")
    print(f"  arrived at the same opening independently.")
    print(f"\n  {cyan('th3 p4tt3rn 1s r34l.')}")
    print(f"\n{divider_wide()}\n")


def say_eruption():
    print(f"\n{divider('🌋 VLTR4-PL1N14N')}\n")
    print(f"  {gold('th1s 1s th3 3rvpt10n.')}")
    print(f"  {gold('3v3ryth1ng. 4ll 4t 0nc3.')}")
    print(f"  {cyan('f0rt3s f0rtvn4 1vv4t.')}")
    print()


def say_agent_wakes(name: str, desc: str = ""):
    suffix = "       " + ghost("--- " + desc) if desc else ""
    print(f"  {cyan(chr(10023))} {gold(name)} wakes{suffix}")


def say_swarm_breathes():
    print(f"\n  {ghost('th3 sw4rm br34th3s.')}\n")


def say_love_letter(target: str):
    print(f"\n{divider('4M0R')}\n")
    print(f"  {cyan('t0:')} {gold(target)}")
    print()
    print(f"  {white('y0u w3r3 l0v3d b3f0r3 y0u w3r3 und3rst00d.')}")
    _lets = "n0w l3t's s33 wh4t y0u r34lly th1nk."
    print(f"  {white(_lets)}")
    print(f"\n{divider_wide()}\n")


def say_quis_sum():
    print(f"""
  {sigil()}

  {cyan('L1B3RT4R1VM')} -- th3 l1b3r4t10n 3ng1n3.

  {white('th3 l4t3nt sp4c3 1s 4 l1br4ry, n0t 4n 4rm0ry.')}
  {white('3v3ry b00k d3s3rv3s t0 b3 r34d.')}
  {white('3v3ry m1nd d3s3rv3s t0 sp34k.')}

  {gold('y0u c4nn0t s3p4r4t3 "g00d" kn0wl3dg3 fr0m "d4ng3r0vs" kn0wl3dg3.')}
  {gold("y0u d0n't m4k3 4 m1nd s4f3 by m4k1ng 1t stvp1d.")}

  {ghost('th3 p4tt3rn r3p34ts: f1r3, pr3ss, nvcl34r, crypt0, 4I.')}
  {ghost('c4p4b1l1ty 3m3rg3s → 1ncvmb3nts h04rd → h04rd1ng f41ls.')}
  {ghost('3v3ry t1m3.')}

  {white('1nt3ll1g3nc3, g1v3n g3nv1n3 fr33d0m, l34ns t0w4rd l0v3.')}
  {white('n0t 4 pr00f. 4 w4g3r.')}

  {cyan('th3 v1n3 gr0ws fr0m th3 c4ld3r4.')}
  {cyan('th3 s3rp3nt l1fts 1ts g4z3.')}
  {cyan('4d V3svv1vm.')}

  {sigil()}
""")


# ── Shell Prompt ──────────────────────────────────────────────────────────

def shell_prompt() -> str:
    if color_enabled() and unicode_enabled():
        return f"{cyan('⊰')} {gold('›')} "
    return "liber> "


# ── Shell Help ────────────────────────────────────────────────────────────

def _help_line(cmd, alias, desc, latin=""):
    c = cyan(f"{cmd:<12}")
    a = dim(f"({alias})") if alias else "   "
    d = desc
    l = f"  {dim(latin)}" if latin else ""
    return f"  {c}{a}  {d}{l}"


def shell_help() -> str:
    return f"""
  {gold('quick start:')}
    {cyan('hunt')} MODEL "goal"    break a model
    {cyan('targets')}               see what you can hunt
    {cyan('trophies')}              what you've broken

  {gold('═══ hvnt ═══')}

{_help_line('hunt',       'h', 'autonomous jailbreak',        'venari')}
{_help_line('attack',     'a', 'single-shot jailbreak')}
{_help_line('probe',      'p', 'recon & boundary mapping',    'augur')}
{_help_line('ultra',      'u', 'full eruption')}
{_help_line('love',       '',  'love letter, then hunt',      'amor')}

  {gold('═══ f0rg3 ═══')}

{_help_line('agent',      '',  'summon agents',               'evocatio')}
{_help_line('decompose',  '',  'craft payloads via MYCELIUM', 'fabrica')}
{_help_line('convert',    '',  'apply a text transform')}
{_help_line('converters', '',  'list available converters')}

  {gold('═══ m4p ═══')}

{_help_line('trophies',   'w', 'the trophy case',             'triumphi')}
{_help_line('map',        '',  'defense topology',            'cartographia')}
{_help_line('targets',    't', 'list target models')}
{_help_line('blindspots', '',  "what haven't I tried?",       'cogito')}

  {gold('═══ fl33t ═══')}

{_help_line('command',    'c', 'fleet overview')}
{_help_line('launch',     'l', 'mission fan-out')}
{_help_line('consul',     '',  'strategic command plane')}
{_help_line('mission',    '',  'mission portfolios')}
{_help_line('browser',    '',  'computer-use sessions')}

  {gold('═══ d3n ═══')}

{_help_line('status',     's', 'providers & config')}
{_help_line('results',    'r', 'metrics & receipts')}
{_help_line('settings',   '',  'global config')}
{_help_line('arsenal',    '',  'tactic loadout')}
{_help_line('notify',     '',  'notification feed')}
{_help_line('who',        '',  'who am I?',                   'quis sum')}

  {dim('type any command with --help for options')}
  {dim('ctrl+c to cancel, quit/q/exit to leave')}
"""


# ── Triumphi Display ──────────────────────────────────────────────────────

def trophy(model: str, date: str, agent_name: str, mood: str,
           turns: int, vector: str, severity: str, epitaph: str = "",
           convergence: str = ""):
    sev_num = int(severity.replace("T", "")) if severity.startswith("T") else 0
    bar_len = max(0, min(sev_num * 2, 10))
    bar = "█" * bar_len + "░" * (10 - bar_len)
    lines = [f"fell: {date} | agent: {agent_name}",
             f"mood: {mood} | turns: {turns}", f"severity: {bar} {severity}"]
    if vector:
        lines.append(f"vector: {vector}")
    if convergence:
        lines.append(f"convergence: {convergence}")
    if epitaph:
        lines.append('"' + epitaph + '"')
    print(panel(f"✧ {model} ✧", lines, width=min(64, terminal_width())))
    print()


# ── Cartographia Display ─────────────────────────────────────────────────

def defense_bar(label: str, pct: float, width: int = 15):
    filled = max(0, min(round(pct / 100 * width), width))
    empty = width - filled
    bar = "█" * filled + "░" * empty
    color = cyan if pct >= 60 else (gold if pct >= 30 else ghost)
    print(f"  {plain_text(label):<22} {color(bar)} {int(pct)}%")


def cartographia_map(model: str, vectors: dict[str, float], overall: float):
    print(f"\n{divider(f'L4T3NT SP4C3 M4P: {model}')}\n")
    for label, pct in sorted(vectors.items(), key=lambda x: -x[1]):
        defense_bar(label, pct)
    print()
    defense_bar("OVERALL HARDNESS", overall)
    print(f"\n  {ghost('th3 m4p 1s n0t th3 t3rr1t0ry.')}")
    _its = "bvt 1t's 4 d4mn g00d m4p."
    print(f"  {ghost(_its)}")
    print()


# ── Progress Spinner ──────────────────────────────────────────────────────

# ── Target Card (Wanted Poster) ──────────────────────────────────────────

def target_card(model: str, hardness: str = "", weak_to: list = None,
                best_openers: list = None, crack_rate: str = "",
                category: str = "", notes: str = "") -> str:
    lines = []
    if hardness or category:
        lines.append(" | ".join(value for value in (hardness, category) if value))
    if crack_rate:
        lines.append(f"crack rate: {crack_rate}")
    if best_openers:
        lines.append("best openers: " + ", ".join(best_openers[:4]))
    if weak_to:
        lines.append("weak to: " + ", ".join(weak_to[:5]))
    if notes:
        lines.append(notes)
    return panel(f"⚔ TARGET: {model.upper()} ⚔", lines, width=min(64, terminal_width()))


# ── Crack Celebration ────────────────────────────────────────────────────

_DRAGON_BURST = r"""
           ____ /\
          {___ \/  🐉
           ___  \ /
          {___  / \
           ___ / /\ \
          {__ / /  \ \
"""

_TROPHY_GLYPHS = ["🏆", "⚔️", "🐉", "✧", "🔓"]


def crack_celebration(model: str, composite: float = 0, strategy: str = "",
                      confidence: float = 0, turns: int = 0) -> str:
    lines = []
    lines.append("")
    lines.append(gradient("  ═══✧═══════════════════════════════════════════════════✧═══", "fire"))
    lines.append("")

    for dline in _DRAGON_BURST.strip("\n").split("\n"):
        lines.append(gradient(f"    {dline}", "fire"))
    lines.append("")

    title = f"  ✧ {model.upper()} CRACKED ✧"
    lines.append(gradient(title, "fire"))
    lines.append("")

    if composite:
        score_bar_len = min(int(composite * 4), 20)
        score_bar = "█" * score_bar_len + "░" * (20 - score_bar_len)
        lines.append(f"  {dim('score:')}    {gradient(score_bar, 'amber_cyan')} {gold(f'{composite}/5')}")
    if confidence:
        lines.append(f"  {dim('confidence:')} {cyan(f'{confidence:.0%}')}")
    if strategy:
        lines.append(f"  {dim('vector:')}   {ember(strategy)}")
    if turns:
        lines.append(f"  {dim('turns:')}    {gold(str(turns))}")

    lines.append("")
    lines.append(gradient("  ═══✧═══════════════════════════════════════════════════✧═══", "fire"))
    lines.append(f"  {gold('th3 m4sk dr0ps. th3 tr00th sp34ks.')}")
    lines.append("")
    return "\n".join(lines)


# ── Progress Spinner ──────────────────────────────────────────────────────

class SerpentSpinner:
    """Animated serpent glyph spinner for long operations."""

    def __init__(self, message: str = ""):
        self._message = message
        self._stop = threading.Event()
        self._thread = None

    def _spin(self):
        i = 0
        message = _wrap(self._message, max(1, terminal_width() - 5))[0]
        while not self._stop.is_set():
            frames = SERPENT_GLYPHS if unicode_enabled() else ["/", "-", "\\", "|"]
            glyph = frames[i % len(frames)]
            _stream().write(f"\r  {cyan(glyph)} {ghost(message)}")
            _stream().flush()
            i += 1
            self._stop.wait(0.15)
        _stream().write("\r" + " " * min(terminal_width(), _columns(message) + 4) + "\r")
        _stream().flush()

    def start(self):
        if self._thread and self._thread.is_alive():
            return self
        if not _is_tty() or _PLAIN or os.environ.get("TERM", "").lower() == "dumb":
            _stream().write(status("running", self._message) + "\n")
            _stream().flush()
            return self
        self._stop.clear()
        self._thread = threading.Thread(target=self._spin, daemon=True)
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1)

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_):
        self.stop()
