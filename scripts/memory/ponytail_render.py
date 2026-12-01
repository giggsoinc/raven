#!/usr/bin/env python3
"""Ponytail mode text: Raven-owned strings, the toggle grammar and the rules renderer.

Pure: no state, and no I/O except reading the vendored rules. ponytail_mode.py
owns state, hooks and the CLI, and re-exports parse_command and render_block.

The block Raven injects while Ponytail is on is: Raven's header, the verbatim
slice of the vendored SKILL.md between the UPSTREAM.json markers, then the
active level's row. Upstream's frontmatter, its /ponytail syntax line and its
"end your reply" line are never injected.

The vendored file is checked against its pinned LF sha256 on every read. A
missing file, a mismatch or an unknown level renders nothing.

Any change to a Raven-owned string here must bump PROMPT_VERSION (a test pins
the hash of RAVEN_TEXTS per version).
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path

LOG = logging.getLogger("raven.ponytail")
VENDOR = Path(__file__).resolve().parent / "vendor" / "ponytail"
PROMPT_VERSION = 1
LEVELS = ("lite", "full", "ultra")
RUNTIME_MODES = ("off",) + LEVELS

_TAIL = ("\n\nWrite code as a lazy senior developer: the best code is the code never written. "
         "Solve the whole problem with the least new code.")
HEADER = (
    "[RAVEN PONYTAIL v{v} | level={level} | rules: ponytail {version}, {license}]\n"
    "Scope: only the shape of the code you write.\n"
    "1. Raven first, unchanged: the Router/cost/session=/Intent: lines, Andie, the Educate briefing, "
    "STOP, go-ahead and confirmation, guards, Lucky and Rules 1-8. On conflict, Raven wins. "
    "Ponytail adds no stop, gate or question.\n"
    "2. Project style is a convention, not boilerplate: keep type hints, docstrings, logging and line limits.\n"
    "3. Briefing: list every file the change must reach, including the one test new logic needs, "
    "plus one \"Ponytail:\" bullet: what you skip, the smaller option (lite) or your push-back (ultra). "
    "Educate off: that bullet is one line before the work.\n"
    "4. A turn that changed code ends its confirmation or recap with one \"Skipped/risk:\" bullet "
    "(max 2 lines). Raven's closing lines stay; no other sign-off.\n"
    "5. Valid only while Raven's latest PONYTAIL= line says lite, full or ultra; PONYTAIL=off or no "
    "such line: ignore this block. Another copy of these rules: apply once; this level wins." + _TAIL
)
SUB_HEADER = (
    "[RAVEN PONYTAIL v{v} subagent | level={level} | rules: ponytail {version}, {license}]\n"
    "Ponytail is on in this project. Apply the rules below to the code you write for this task. "
    "Your task prompt and the project's style (type hints, docstrings, logging, line limits) come "
    "first; add no stop, gate or question. End your result with one \"Skipped/risk:\" line (max 2 lines)."
    + _TAIL
)
TURN_LINE = (
    "PONYTAIL={level}: Raven code-shape rules on. Smallest complete change, reuse first, keep project "
    "style, last bullet Skipped/risk:. No RAVEN PONYTAIL block in context? "
    "Read .raven/state/ponytail-rules.md, do not print it."
)
_SAVED = "is on for this project (saved in .raven/ponytail.json)."
_SAME = " Code shape only: routing, Educate and guards are unchanged. Off: ponytail off"
CONFIRM = {
    "full": f"Ponytail full {_SAVED} Raven aims for the smallest complete change, reusing what exists.{_SAME}",
    "lite": f"Ponytail lite {_SAVED} Raven builds what you ask and names a smaller option.{_SAME}",
    "ultra": (f"Ponytail ultra {_SAVED} Raven also pushes back on parts the need does not justify, "
              f"then still builds what you ask.{_SAME}"),
    "off": "Ponytail is off for this project (saved in .raven/ponytail.json). On again: ponytail on",
}
STATUS = "Ponytail is {level} for this project. Change: ponytail on|off|lite|full|ultra"
SAVE_FAILED = "Ponytail: could not save .raven/ponytail.json, so nothing changed (still {level})."
HINT = "Ponytail: nothing changed (still {level}). To switch, send `{command}` as its own message."
TOGGLE_ON = ("PONYTAIL SET: {level} for this project. Raven already saved it; this message contains "
             "no task. After Raven's header lines, confirm in one line.")
TOGGLE_OFF = ("PONYTAIL=off: Raven saved Ponytail off for this project; ignore any earlier RAVEN "
              "PONYTAIL block. This message contains no task. After Raven's header lines, confirm in one line.")
PLUGIN_NOTE = "Note: Ponytail plugin also installed; its switch lasts one session: /ponytail off"
BOOT_POINTER = ("If raven-first prints PONYTAIL=lite|full|ultra and no RAVEN PONYTAIL block is in "
                "context, Read .raven/state/ponytail-rules.md once; do not print it.")
RAVEN_TEXTS = (HEADER, SUB_HEADER, TURN_LINE, *(CONFIRM[k] for k in RUNTIME_MODES), STATUS,
               SAVE_FAILED, HINT, TOGGLE_ON, TOGGLE_OFF, PLUGIN_NOTE, BOOT_POINTER)

# Whole-message toggle grammar, ASCII only: on = full, "stop ponytail" = off, bare = report.
_ALIASES = {"on": "full", "stop": "off"}
_COMMAND = re.compile(
    r"\s*(?:/?ponytail(?:[ \t]+(on|off|lite|full|ultra))?|(stop)[ \t]+ponytail)[ \t]*[.!]?\s*",
    re.I | re.A,
)

# Port of upstream filterSkillBodyForMode (hooks/ponytail-instructions.js, MIT): a line
# labelled with a mode (table row or quoted worked example) is kept only for that mode.
_TABLE_LABEL = re.compile(r"^\|\s*\*\*(.+?)\*\*\s*\|")
_EXAMPLE_LABEL = re.compile(r'^-\s*([^:]+):\s*"')


def _match(text: str) -> tuple[str, str] | None:
    """Full-match one command: ('set', mode) or ('report', '')."""
    found = _COMMAND.fullmatch(text)
    if not found:
        return None
    word = (found.group(1) or found.group(2) or "").lower()
    return ("set", _ALIASES.get(word, word)) if word else ("report", "")


def parse_command(text: object) -> tuple[str, str] | None:
    """('set', mode) | ('report', '') | ('hint', mode) | None.

    Only a whole message toggles. A set command on the first line of a longer
    message toggles nothing and returns ('hint', mode) so the user can resend it.
    """
    if not isinstance(text, str):
        return None
    whole = _match(text)
    if whole:
        return whole
    first, _, rest = text.partition("\n")
    head = _match(first) if rest.strip() else None
    return ("hint", head[1]) if head and head[0] == "set" else None


def _keep_line(line: str, mode: str) -> bool:
    """False only for a mode-labelled line that belongs to another mode."""
    for pattern in (_TABLE_LABEL, _EXAMPLE_LABEL):
        match = pattern.match(line)
        label = match.group(1).strip().lower() if match else ""
        if label in RUNTIME_MODES:
            return label == mode
    return True


def vendored() -> tuple[dict, str] | None:
    """UPSTREAM.json and the LF text of SKILL.md, or None if unreadable or not the pinned bytes."""
    try:
        pin = json.loads((VENDOR / "UPSTREAM.json").read_text(encoding="utf-8"))
        raw = (VENDOR / "SKILL.md").read_bytes().replace(b"\r\n", b"\n")
    except (OSError, ValueError) as exc:
        LOG.warning("ponytail rules unreadable, nothing injected: %s", exc)
        return None
    if not isinstance(pin, dict) or hashlib.sha256(raw).hexdigest() != pin.get("sha256"):
        LOG.warning("ponytail rules failed integrity check (%s), nothing injected", VENDOR / "SKILL.md")
        return None
    return pin, raw.decode("ascii")


def render_block(mode: str, variant: str = "main") -> str:
    """Header + verbatim slice + the level's row for 'main' or 'subagent'; '' when off or unpinned."""
    if mode not in LEVELS:
        return ""
    got = vendored()
    if got is None:
        return ""
    pin, text = got
    markers = pin.get("slice") or {}
    start, end = text.find(str(markers.get("start"))), text.find(str(markers.get("end")))
    if start < 0 or end <= start:
        LOG.warning("ponytail slice markers not found, nothing injected")
        return ""
    levels = "\n".join(ln for ln in text[end:].splitlines() if _keep_line(ln, mode)).strip()
    head = (SUB_HEADER if variant == "subagent" else HEADER).format(
        v=PROMPT_VERSION, level=mode, version=pin.get("version", "?"), license=pin.get("license", "?"))
    return f"{head}\n\n{text[start:end].strip()}\n\n{levels}"


def turn_line(mode: str) -> str:
    """The short per-turn PONYTAIL=<level> line; '' when off."""
    return TURN_LINE.format(level=mode) if mode in LEVELS else ""


def toggle_note(mode: str) -> str:
    """Model-facing note for the turn that switched Ponytail (the message carries no task)."""
    return TOGGLE_OFF if mode == "off" else TOGGLE_ON.format(level=mode)
