#!/usr/bin/env python3
"""Ponytail mode: opt-in, per-project code-shape rules. Off by default.

  ponytail_mode.py --hook | --prompt TEXT | --status | --rules

Only reader and writer of .raven/ponytail.json {"mode": "off|lite|full|ultra"}. A toggle is a
whole ASCII message: ponytail on|off|lite|full|ultra (on = full; aliases: stop ponytail,
/ponytail <level|off>). Bare `ponytail` reports the level and never writes. While on, the
rendered rules are kept in .raven/state/ponytail-rules.md (deleted when off). Off prints
nothing. Fails open: errors go to stderr, exit 0. Rules: Ponytail v5.3.3 (MIT), vendor/ponytail/.
"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import sys
import tempfile
import time
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import ponytail_render as render  # noqa: E402
from ponytail_render import LEVELS, parse_command, render_block, turn_line  # noqa: E402

LOG = logging.getLogger("raven.ponytail")
MODES = ("off",) + LEVELS
STATE_FILE = Path(".raven") / "ponytail.json"
RULES_FILE = Path(".raven") / "state" / "ponytail-rules.md"


def project_root() -> Path:
    """CLAUDE_PROJECT_DIR, else the current directory (the rule push-approve.py uses)."""
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())


def load_mode(root: Path) -> str:
    """The saved level. Missing, unreadable, non-UTF-8, BOM, oversized or non-enum = 'off'."""
    try:
        raw = (Path(root) / STATE_FILE).read_bytes()
        data = json.loads(raw.decode("utf-8")) if len(raw) <= 4096 else None
    except (OSError, ValueError):
        return "off"
    mode = data.get("mode") if isinstance(data, dict) else None
    return mode if isinstance(mode, str) and mode in MODES else "off"


def _atomic_write(path: Path, text: str) -> bool:
    """Write a temp file next to `path`, then os.replace it. False (and logged) on failure."""
    tmp = ""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        for attempt in range(3):
            try:
                os.replace(tmp, path)
                return True
            except PermissionError:  # Windows: a reader or OneDrive holds the file
                if attempt == 2:
                    raise
                time.sleep(0.05)
    except OSError as exc:
        LOG.warning("could not write %s: %s", path, exc)
        if tmp:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
    return False


def save_mode(root: Path, mode: str) -> bool:
    """Save the level atomically. True only once os.replace succeeded."""
    if mode not in MODES:
        raise ValueError(f"unknown ponytail mode: {mode!r}")
    return _atomic_write(Path(root) / STATE_FILE, json.dumps({"mode": mode}, indent=2) + "\n")


def apply_prompt(root: Path, text: object) -> tuple[str, str, str]:
    """Act on one user message: (mode now in effect, user-facing line, model-facing toggle note)."""
    kind, arg = parse_command(text) or ("", "")
    mode = load_mode(root)
    if not kind:
        return mode, "", ""
    if kind == "report":
        return mode, render.STATUS.format(level=mode), ""
    if kind == "hint":
        return mode, render.HINT.format(level=mode, command=f"ponytail {arg}"), ""
    if not save_mode(root, arg):
        return mode, render.SAVE_FAILED.format(level=mode), ""
    return arg, render.CONFIRM[arg], render.toggle_note(arg)


def sync_rules_file(root: Path, block: str) -> None:
    """Keep .raven/state/ponytail-rules.md equal to `block`; delete it when there is none."""
    path = Path(root) / RULES_FILE
    if not block:
        with contextlib.suppress(OSError):
            path.unlink()
        return
    with contextlib.suppress(OSError, ValueError):
        if path.read_text(encoding="utf-8") == block + "\n":
            return
    _atomic_write(path, block + "\n")


def _context(root: Path, mode: str) -> tuple[str, str]:
    """(rules block, per-turn line) for `mode`, with the rules file synced. Both '' when off."""
    block = render_block(mode)
    sync_rules_file(root, block)
    return block, (turn_line(mode) if block else "")


def plugin_active() -> bool:
    """True when the separate Ponytail plugin's flag file exists. Never read or changed."""
    try:
        base = os.environ.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude")
        return (Path(base) / ".ponytail-active").exists()
    except (OSError, RuntimeError):  # no home dir, or no permission: just skip the note
        return False


def hook_output(root: Path, payload: dict) -> dict | None:
    """Claude hook JSON for SessionStart, UserPromptSubmit or SubagentStart; None = print nothing."""
    event, msg = payload.get("hook_event_name"), ""
    if event == "SubagentStart":
        ctx = render_block(load_mode(root), "subagent")
    elif event == "SessionStart":
        block, line = _context(root, load_mode(root))
        ctx = f"{block}\n\n{line}" if block else ""
        msg = render.PLUGIN_NOTE if block and plugin_active() else ""
    elif event == "UserPromptSubmit":
        mode, msg, note = apply_prompt(root, payload.get("prompt"))
        block, line = _context(root, mode)
        ctx = "\n\n".join(part for part in (note, block if note else "", line) if part)
    else:
        return None
    out: dict = {"systemMessage": msg} if msg else {}
    if ctx:
        out["hookSpecificOutput"] = {"hookEventName": event, "additionalContext": ctx}
    return out or None


def run(args: list[str], root: Path) -> str:
    """The text to print for one CLI call; '' means print nothing."""
    flag = args[0] if args else ""
    if flag == "--hook":
        try:  # empty, non-JSON or non-object stdin is a no-op
            payload = json.loads(getattr(sys.stdin, "buffer", sys.stdin).read() or "{}")
        except ValueError:
            payload = {}
        out = hook_output(root, payload if isinstance(payload, dict) else {})
        return json.dumps(out, ensure_ascii=True) if out else ""
    if flag == "--prompt":
        mode, msg, _ = apply_prompt(root, args[1] if len(args) > 1 else "")
        lines = (msg, _context(root, mode)[1])
    elif flag == "--status":
        lines = (_context(root, load_mode(root))[1],)
    elif flag == "--rules":
        lines = (render_block(load_mode(root)),)
    else:
        LOG.warning("usage: ponytail_mode.py --hook | --prompt TEXT | --status | --rules")
        return ""
    return "\n".join(line for line in lines if line).encode("ascii", "replace").decode("ascii")


def main(argv: list[str] | None = None) -> int:
    """CLI entry. Always exits 0: a mode switch must never block a prompt or a tool."""
    logging.basicConfig(level=logging.WARNING, format="ponytail_mode: %(message)s")
    try:
        text = run(list(sys.argv[1:] if argv is None else argv), project_root())
        if text:
            sys.stdout.write(text + "\n")
    except Exception:  # noqa: BLE001 - fail open by design
        LOG.exception("ponytail_mode failed; nothing printed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
