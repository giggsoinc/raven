#!/usr/bin/env python3
"""Ponytail mode: vendored pin, state, grammar, renderer and hook shapes (acceptance-contract AC-001..AC-029).

Windows-safe: temp project dirs, no network, no ~/RavenVault, LF-normalised hashing, and
subprocesses run without PYTHONUTF8 / PYTHONIOENCODING so cp1252 stdout is the tested case.
"""
from __future__ import annotations

import functools
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
MEM = ROOT / "scripts" / "memory"
MODE_PY = MEM / "ponytail_mode.py"
HOOK_RUN = ROOT / "scripts" / "ops" / "hook-run.py"
VENDOR = MEM / "vendor" / "ponytail"
SKILL_BLOB = "d64edd32265ba21cbf5270158f04e97d96925f27"
SLICE_SHA256 = "e12264f254551d1a32e6411183ea77d408a0f8c72938213b548a267dff3800fc"
# sha256 of "\n\0".join(RAVEN_TEXTS). Changing any Raven-owned string needs a PROMPT_VERSION bump.
RAVEN_TEXT_PINS = {1: "0d2e20d32d01809a79481c1aed03c953d4b86518e30fba4b6131a18deff967d6"}
UPSTREAM_INVARIANTS = (  # check-rule-copies.js:44-56 in ponytail v5.3.3
    "in this codebase", "grep every caller", "never about the change itself",
    "shortcut: <the limit>, <when to upgrade>", "correct on edge cases",
    "Lazy code without its check is unfinished", "validation at trust boundaries",
    "prevents data loss", "security", "accessibility",
)
SLASH_COMMAND = re.compile(r"(?:^|[\s`'\"(])/ponytail", re.I)  # not ".../ponytail-rules.md"
NEVER_INJECTED = (
    "stop ponytail", "normal mode", "End your reply", "argument-hint", "license: MIT",
    "Use on any coding task", "Active for the whole session", "settings.json", "http", "Proactively",
)
EVENTS = ("SessionStart", "UserPromptSubmit", "SubagentStart")


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pm = _load("ponytail_mode", MODE_PY)
render = pm.render


def _lf(path: Path) -> bytes:
    return path.read_bytes().replace(b"\r\n", b"\n")


def _git_blob(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _slice() -> str:
    text = _lf(VENDOR / "SKILL.md").decode("ascii")
    return text[text.index("## Before you write"):text.index("## Levels")].strip()


class _Project(unittest.TestCase):
    """A temp project root; env points CLAUDE_PROJECT_DIR and CLAUDE_CONFIG_DIR into it."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "proj"
        self.root.mkdir()
        self.cfg = Path(tmp.name) / "claude-config"
        env = mock.patch.dict(os.environ, {"CLAUDE_PROJECT_DIR": str(self.root),
                                           "CLAUDE_CONFIG_DIR": str(self.cfg)})
        env.start()
        self.addCleanup(env.stop)

    @property
    def state(self) -> Path:
        return self.root / ".raven" / "ponytail.json"

    @property
    def rules(self) -> Path:
        return self.root / ".raven" / "state" / "ponytail-rules.md"

    def set_mode(self, mode: str) -> None:
        self.assertTrue(pm.save_mode(self.root, mode))

    def hook(self, event: str, **fields) -> dict | None:
        return pm.hook_output(self.root, {"hook_event_name": event, **fields})

    def cli(self, *args: str, stdin: bytes = b"", script: Path = MODE_PY, **env: str):
        base = {k: v for k, v in os.environ.items()
                if k not in ("PYTHONUTF8", "PYTHONIOENCODING", "CLAUDE_PLUGIN_ROOT")}
        base.update(CLAUDE_PROJECT_DIR=str(self.root), CLAUDE_CONFIG_DIR=str(self.cfg), **env)
        return subprocess.run([sys.executable, str(script), *args], input=stdin, cwd=str(self.root),
                              env=base, capture_output=True, timeout=30)


class TestVendor(unittest.TestCase):
    def test_blob_pin(self):  # AC-001
        data = _lf(VENDOR / "SKILL.md")
        pin = json.loads((VENDOR / "UPSTREAM.json").read_text(encoding="utf-8"))
        self.assertEqual(_git_blob(data), SKILL_BLOB)
        self.assertEqual(pin["git_blob"], SKILL_BLOB)
        self.assertEqual(hashlib.sha256(data).hexdigest(), pin["sha256"])
        self.assertTrue(data.startswith(b"---\nname: ponytail\n"), "not a real file (symlink stub?)")

    def test_license_present(self):  # AC-002
        text = (VENDOR / "LICENSE").read_text(encoding="utf-8")
        for phrase in ("MIT License", "Copyright (c) 2026 DietrichGebert", "Permission is hereby granted"):
            self.assertIn(phrase, text)

    def test_upstream_json_fields(self):  # AC-003
        pin = json.loads((VENDOR / "UPSTREAM.json").read_text(encoding="utf-8"))
        self.assertEqual(pin["repo"], "DietrichGebert/ponytail")
        self.assertEqual((pin["tag"], pin["version"], pin["license"]), ("v5.3.3", "5.3.3", "MIT"))
        self.assertEqual(pin["path"], "skills/ponytail/SKILL.md")
        self.assertRegex(pin["commit"], r"^7801d06[0-9a-f]{33}$")
        self.assertRegex(pin["sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(pin["slice"], {"start": "## Before you write", "end": "## Levels",
                                        "sha256": SLICE_SHA256})

    def test_not_a_skill(self):  # AC-004: never under skills/, so it cannot auto-load
        self.assertFalse(list((ROOT / "skills").glob("ponytail*")))
        self.assertFalse(list((ROOT / "core" / "skills").glob("ponytail*")))
        self.assertNotIn("skills", VENDOR.relative_to(ROOT).parts)

    def test_gitignore_line(self):  # AC-005
        lines = [ln.strip() for ln in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()]
        self.assertIn(".raven/ponytail.json", lines)
        self.assertIn(".raven/state/", lines)  # covers .raven/state/ponytail-rules.md


class TestState(_Project):
    def test_load_defaults_off(self):  # AC-006
        self.assertEqual(pm.load_mode(self.root), "off")  # no .raven at all
        self.state.parent.mkdir()
        self.assertEqual(pm.load_mode(self.root), "off")  # no file
        bad = [b"", b"{", b"null", b"[]", b"3", b'"lite"', b'"review"', b'{"mode":3}', b'{"mode":"on"}',
               b'{"mode":"review"}', b'{"mode":"LITE"}', b'{"mode":["full"]}', b'{"level":"full"}',
               b'\xef\xbb\xbf{"mode":"lite"}', b'{"mode":"lite\xe9"}', b'{"mode":"full","x":"' + b"a" * 5000 + b'"}']
        for raw in bad:
            with self.subTest(raw=raw[:40]):
                self.state.write_bytes(raw)
                self.assertEqual(pm.load_mode(self.root), "off")
        self.state.write_bytes(b'{"mode": "ultra"}')
        self.assertEqual(pm.load_mode(self.root), "ultra")
        self.state.unlink()
        self.state.mkdir()  # a directory where the file should be
        self.assertEqual(pm.load_mode(self.root), "off")

    def test_save_atomic_and_failure(self):  # AC-007
        for mode in ("lite", "full", "ultra", "off"):
            with mock.patch.object(pm.os, "replace", side_effect=os.replace) as spy:
                self.assertTrue(pm.save_mode(self.root, mode))
            src, dst = (Path(p) for p in spy.call_args.args)
            self.assertEqual((src.parent, dst), (self.state.parent, self.state))
            self.assertEqual(json.loads(self.state.read_text(encoding="utf-8")), {"mode": mode})
            self.assertEqual(pm.load_mode(self.root), mode)
        for bad in ("turbo", "on", "", "LITE"):
            with self.assertRaises(ValueError):
                pm.save_mode(self.root, bad)
        self.set_mode("lite")
        before = self.state.read_bytes()
        with mock.patch.object(pm.os, "replace", side_effect=PermissionError("locked")), \
                mock.patch.object(pm.time, "sleep"), self.assertLogs("raven.ponytail", "WARNING"):
            self.assertFalse(pm.save_mode(self.root, "ultra"))
            mode, msg, note = pm.apply_prompt(self.root, "ponytail ultra")
        self.assertEqual((mode, note), ("lite", ""))
        self.assertEqual(msg, "Ponytail: could not save .raven/ponytail.json, so nothing changed (still lite).")
        self.assertEqual(self.state.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.state.parent.iterdir()), ["ponytail.json"])  # no temp left

    def test_root_resolution(self):  # AC-012
        self.assertEqual(pm.project_root(), self.root)
        other = self.root / "elsewhere"
        for value in (None, ""):
            with mock.patch.dict(os.environ), mock.patch.object(pm.os, "getcwd", return_value=str(other)):
                os.environ.pop("CLAUDE_PROJECT_DIR", None)
                if value is not None:
                    os.environ["CLAUDE_PROJECT_DIR"] = value
                self.assertEqual(pm.project_root(), other)
        sub = self.root / "sub"
        sub.mkdir()
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
        ran = subprocess.run([sys.executable, str(MODE_PY), "--prompt", "ponytail lite"], cwd=str(sub),
                             env=env, capture_output=True, timeout=30)
        self.assertEqual(ran.returncode, 0)
        self.assertEqual(pm.load_mode(sub), "lite")
        self.assertEqual(pm.load_mode(self.root), "off")


class TestGrammar(_Project):
    COMMANDS = {
        "ponytail on": "full", "ponytail off": "off", "ponytail lite": "lite", "ponytail full": "full",
        "ponytail ultra": "ultra", "PONYTAIL ULTRA": "ultra", "Ponytail Lite": "lite", "PONYTAIL OFF": "off",
        "  ponytail   ultra!\n": "ultra", "ponytail lite.": "lite", "ponytail off!": "off",
        "\tponytail\tfull\t": "full", "ponytail off\r\n": "off", "/ponytail off": "off",
        "/ponytail lite": "lite", "/ponytail ultra": "ultra", "/PONYTAIL FULL": "full", "/ponytail on": "full",
        "stop ponytail": "off", "Stop Ponytail.": "off", "STOP  PONYTAIL!": "off",
    }
    SKEPTIC_PROBES = (  # Round 1 probe B2: an Educate-style parser flipped all 8
        "should I turn ponytail on?", "don't turn ponytail off", "what does ponytail ultra do?",
        "move the ponytail on the character sprite so it swings", "cut the ponytail off the avatar mesh",
        "ponytail on or off? which is better", "the user said 'ponytail off' in the ticket",
        "Here is some context about the avatar rig. " * 11 + "ponytail full",
    )
    NOT_COMMANDS = SKEPTIC_PROBES + (
        "is ponytail on?", "ponytail on?", "turn ponytail off and fix login", "ponytail off and go ahead",
        "fix bug\nponytail off", "ponytail\noff", "ponytail\nfix the bug", "ponytails on", "ponytail medium",
        "ponytail on off", "ponytail status", "/ponytail review", "/ponytail band", "/ponytail default off",
        "/ponytail-review", "ponytail band", "ponytail default", "/stop ponytail", "normal mode", "Lucky",
        "educate off", "`ponytail off`", "> ponytail off", '"ponytail off"', "'ponytail off'",
        "‘ponytail off’", "<pasted_content>ponytail off</pasted_content>", "```\nponytail off\n```",
        "ponytail off", " ponytail off", "PONYTAİL off",
        "pony​tail off", "ｐｏｎｙｔａｉｌ off", "", "   ",
    )

    def test_commands_table(self):  # AC-008
        educate = self.root / ".raven" / "educate.json"
        educate.parent.mkdir()
        educate.write_bytes(b'{\n  "mode": "guided"\n}\n')
        for text, mode in self.COMMANDS.items():
            with self.subTest(text=text):
                self.assertEqual(pm.parse_command(text), ("set", mode))
                start = "lite" if mode == "off" else "off"
                self.set_mode(start)
                self.assertEqual(pm.apply_prompt(self.root, text), (mode, render.CONFIRM[mode], render.toggle_note(mode)))
                self.assertEqual(pm.load_mode(self.root), mode)
        self.assertEqual(educate.read_bytes(), b'{\n  "mode": "guided"\n}\n')  # Educate untouched

    def test_bare_reports_only(self):  # AC-009
        for text in ("ponytail", "/ponytail", "Ponytail.", "  PONYTAIL \n"):
            self.assertEqual(pm.parse_command(text), ("report", ""))
        self.assertEqual(pm.apply_prompt(self.root, "ponytail"),
                         ("off", "Ponytail is off for this project. Change: ponytail on|off|lite|full|ultra", ""))
        self.assertFalse((self.root / ".raven").exists(), "bare ponytail must not write")
        self.set_mode("full")
        before = self.state.stat().st_mtime_ns, self.state.read_bytes()
        mode, msg, note = pm.apply_prompt(self.root, "/ponytail")
        self.assertEqual((mode, note), ("full", ""))
        self.assertTrue(msg.startswith("Ponytail is full for this project."))
        self.assertEqual((self.state.stat().st_mtime_ns, self.state.read_bytes()), before)

    def test_first_line_hint(self):  # AC-010
        cases = {"ponytail lite\nfix the login bug": "lite", "ponytail on\r\nand then refactor": "full",
                 "stop ponytail\nplease": "off", "/ponytail ultra\n\nbuild the export": "ultra",
                 "    ponytail off\n    more pasted code": "off"}
        for text, mode in cases.items():
            with self.subTest(text=text):
                self.assertEqual(pm.parse_command(text), ("hint", mode))
                got, msg, note = pm.apply_prompt(self.root, text)
                self.assertEqual((got, note), ("off", ""))
                self.assertEqual(msg, f"Ponytail: nothing changed (still off). To switch, send `ponytail {mode}` "
                                      "as its own message.")
                self.assertNotIn("\n", msg)
                self.assertEqual(pm.parse_command(msg[msg.index("`") + 1:msg.rindex("`")]), ("set", mode))
        self.assertFalse((self.root / ".raven").exists(), "a first-line command must not write")

    def test_non_commands_table(self):  # AC-011
        self.set_mode("lite")
        before = self.state.read_bytes()
        for text in self.NOT_COMMANDS + (None, 3, ["ponytail off"]):
            with self.subTest(text=str(text)[:50]):
                self.assertIsNone(pm.parse_command(text))
                self.assertEqual(pm.apply_prompt(self.root, text), ("lite", "", ""))
        out = self.hook("UserPromptSubmit", prompt="fix the bug", cwd=str(self.root / "ponytail off"),
                        transcript_path="ponytail off.jsonl")  # Skeptic I14: only `prompt` is read
        self.assertNotIn("systemMessage", out)
        self.assertEqual(self.state.read_bytes(), before)


class TestRender(unittest.TestCase):
    def test_block_parts(self):  # AC-013
        body = _slice()
        for level in render.LEVELS:
            for variant, tag in (("main", ""), ("subagent", " subagent")):
                with self.subTest(level=level, variant=variant):
                    block = pm.render_block(level, variant)
                    self.assertTrue(block.startswith(
                        f"[RAVEN PONYTAIL v{render.PROMPT_VERSION}{tag} | level={level} | rules: ponytail 5.3.3, MIT]\n"))
                    self.assertEqual(block.count(body), 1)
                    head, _, rest = block.partition("\n\n" + body + "\n\n")
                    self.assertIn("the best code is the code never written", head)
                    self.assertTrue(rest.startswith("## Levels\n\n| Level | Behavior |\n|-------|----------|\n"))
                    self.assertTrue(rest.splitlines()[-1].startswith(f"| **{level}** | "))
                    for other in set(render.LEVELS) - {level}:
                        self.assertNotIn(f"| **{other}** |", block)
                    for phrase in UPSTREAM_INVARIANTS:
                        self.assertIn(phrase, block)
                    self.assertLessEqual(len(block), 3700 if variant == "main" else 3100)
            self.assertLessEqual(len(pm.turn_line(level)), 240)
        self.assertIn("Raven wins", pm.render_block("full"))
        # upstream filter port (#571): only quoted, mode-labelled examples are level-specific
        self.assertTrue(render._keep_line("- Full: an ordinary rule bullet", "lite"))
        self.assertFalse(render._keep_line('- full: "worked example"', "lite"))
        self.assertTrue(render._keep_line('- lite: "worked example"', "lite"))

    def test_hash_pins(self):  # AC-014
        self.assertEqual(hashlib.sha256(_slice().encode("ascii")).hexdigest(), SLICE_SHA256)
        joined = "\n\0".join(render.RAVEN_TEXTS).encode("ascii")
        self.assertEqual(hashlib.sha256(joined).hexdigest(), RAVEN_TEXT_PINS.get(render.PROMPT_VERSION),
                         "Raven-owned Ponytail text changed: bump PROMPT_VERSION and re-pin")
        with tempfile.TemporaryDirectory() as td:
            vendor = Path(td) / "ponytail"
            shutil.copytree(VENDOR, vendor)
            skill = vendor / "SKILL.md"
            skill.write_bytes(_lf(VENDOR / "SKILL.md").replace(b"\n", b"\r\n"))  # CRLF checkout
            expected = render.render_block("full")
            with mock.patch.object(render, "VENDOR", vendor):
                self.assertEqual(render.render_block("full"), expected)
                skill.write_bytes(_lf(VENDOR / "SKILL.md").replace(b"Never cut", b"Maybe cut"))
                with self.assertLogs("raven.ponytail", "WARNING") as logs:
                    self.assertEqual(render.render_block("full"), "")
                self.assertIn("integrity", logs.output[0])
                skill.unlink()
                with self.assertLogs("raven.ponytail", "WARNING"):
                    self.assertEqual(render.render_block("lite", "subagent"), "")

    def test_excluded_lines(self):  # AC-015
        injected = [render.toggle_note("full"), render.toggle_note("off"), render.BOOT_POINTER]
        for level in render.LEVELS:
            injected += [pm.render_block(level), pm.render_block(level, "subagent"), pm.turn_line(level)]
        for text in injected:
            for banned in NEVER_INJECTED:
                self.assertNotIn(banned.lower(), text.lower())
            self.assertIsNone(SLASH_COMMAND.search(text))
            self.assertNotIn("\n---\n", "\n" + text)  # no frontmatter
        self.assertNotIn("Switch level", pm.render_block("ultra"))

    def test_ascii_only(self):  # AC-016
        for text in render.RAVEN_TEXTS + tuple(pm.render_block(lv, v) for lv in render.LEVELS
                                               for v in ("main", "subagent")):
            text.encode("ascii")
        self.assertLessEqual(len(render.BOOT_POINTER), 200)
        self.assertNotIn("\n", render.BOOT_POINTER)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            pm.save_mode(root, "ultra")
            with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": td}), \
                    mock.patch.object(sys, "stdin", io.StringIO(json.dumps(
                        {"hook_event_name": "UserPromptSubmit", "prompt": "fix the café menu — \U0001f600"}))):
                out = pm.run(["--hook"], root)
            out.encode("ascii")
            self.assertEqual(json.loads(out)["hookSpecificOutput"]["additionalContext"], pm.turn_line("ultra"))

    def test_off_empty(self):  # AC-017
        for mode in ("off", "", "on", "LITE", "review", None):
            self.assertEqual(pm.render_block(mode), "")
            self.assertEqual(pm.render_block(mode, "subagent"), "")
            self.assertEqual(pm.turn_line(mode), "")


class TestHook(_Project):
    def test_toggle_turn_shape(self):  # AC-019
        out = self.hook("UserPromptSubmit", prompt="ponytail lite")
        self.assertEqual(set(out), {"systemMessage", "hookSpecificOutput"})
        self.assertEqual(out["systemMessage"], render.CONFIRM["lite"])
        spec = out["hookSpecificOutput"]
        self.assertEqual(spec["hookEventName"], "UserPromptSubmit")
        self.assertEqual(spec["additionalContext"], "\n\n".join(
            (render.toggle_note("lite"), pm.render_block("lite"), pm.turn_line("lite"))))
        self.assertIn("this message contains no task", spec["additionalContext"])
        self.assertEqual(pm.load_mode(self.root), "lite")
        self.assertEqual(self.rules.read_text(encoding="utf-8"), pm.render_block("lite") + "\n")

        out = self.hook("UserPromptSubmit", prompt="ponytail off")
        self.assertEqual(out, {"systemMessage": render.CONFIRM["off"], "hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit", "additionalContext": render.TOGGLE_OFF}})
        self.assertFalse(self.rules.exists(), "off must delete the rendered rules file")

        ran = self.cli("--hook", stdin=json.dumps({"hook_event_name": "UserPromptSubmit",
                                                   "prompt": "ponytail ultra"}).encode())
        self.assertEqual(ran.returncode, 0)
        self.assertEqual(ran.stdout.count(b"\n"), 1)
        self.assertEqual(json.loads(ran.stdout)["systemMessage"], render.CONFIRM["ultra"])
        self.assertTrue(self.rules.is_file())
        ran = self.cli("--prompt", "stop ponytail")  # hook-less hosts: one confirmation, rules file gone
        self.assertEqual(ran.stdout.decode("ascii").splitlines(), [render.CONFIRM["off"]])
        self.assertFalse(self.rules.exists())

    def test_on_turn_and_session_start(self):  # AC-020
        self.set_mode("full")
        self.assertEqual(self.hook("UserPromptSubmit", prompt="fix the login bug"), {"hookSpecificOutput": {
            "hookEventName": "UserPromptSubmit", "additionalContext": pm.turn_line("full")}})
        self.assertTrue(pm.turn_line("full").startswith("PONYTAIL=full: "))
        self.rules.unlink()
        for source in ("startup", "resume", "compact"):
            self.assertEqual(self.hook("SessionStart", source=source), {"hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": pm.render_block("full") + "\n\n" + pm.turn_line("full")}})
        self.assertEqual(self.rules.read_text(encoding="utf-8"), pm.render_block("full") + "\n")
        ran = self.cli("--prompt", "fix the login bug")
        self.assertEqual(ran.stdout.decode("ascii").strip(), pm.turn_line("full"))
        ran = self.cli("--prompt", "ponytail lite")
        self.assertEqual(ran.stdout.decode("ascii").splitlines(), [render.CONFIRM["lite"], pm.turn_line("lite")])
        self.assertEqual(self.cli("--status").stdout.decode("ascii").strip(), pm.turn_line("lite"))
        self.assertEqual(self.cli("--rules").stdout.decode("ascii").replace("\r\n", "\n"),
                         pm.render_block("lite") + "\n")

    def test_off_silent_and_fail_open(self):  # AC-021
        runs = [self.cli("--hook", stdin=json.dumps({"hook_event_name": ev, "prompt": "fix bug"}).encode())
                for ev in EVENTS]
        runs += [self.cli("--prompt", "fix bug"), self.cli("--status"), self.cli("--rules")]
        runs += [self.cli("--hook", stdin=raw) for raw in (
            b"", b"not json", b"[]", b"\xff\xfe", b'{"hook_event_name":"UserPromptSubmit"}',
            b'{"hook_event_name":"UserPromptSubmit","prompt":3}', b'{"hook_event_name":"Stop","prompt":"ponytail on"}')]
        for ran in runs:
            self.assertEqual((ran.returncode, ran.stdout, ran.stderr), (0, b"", b""))
        self.assertFalse((self.root / ".raven").exists(), "off must create nothing")
        self.assertEqual(self.cli().returncode, 0)
        self.set_mode("full")
        for boom in ("load_mode", "hook_output"):
            buf = io.StringIO()
            with mock.patch.object(pm, boom, side_effect=RuntimeError("boom")), \
                    mock.patch.object(sys, "stdin", io.StringIO('{"hook_event_name":"SessionStart"}')), \
                    mock.patch.object(sys, "stdout", buf), self.assertLogs("raven.ponytail", "ERROR"):
                self.assertEqual(pm.main(["--hook"]), 0)
            self.assertEqual(buf.getvalue(), "")
        hook_run = _load("hook_run_for_ponytail", HOOK_RUN)
        self.assertNotIn("ponytail_mode.py", hook_run.FAIL_CLOSED_SCRIPTS)

    def test_plugin_warning(self):  # AC-022
        flag = self.cfg / ".ponytail-active"
        flag.parent.mkdir()
        flag.write_bytes(b"full")
        self.assertIsNone(self.hook("SessionStart"), "off stays silent even with the plugin")
        self.set_mode("ultra")
        out = self.hook("SessionStart")
        self.assertEqual(out["systemMessage"], render.PLUGIN_NOTE)
        for level in render.LEVELS:
            self.assertNotIn(level, out["systemMessage"].lower())
        self.assertTrue(out["hookSpecificOutput"]["additionalContext"].startswith(pm.render_block("ultra")))
        self.assertEqual(flag.read_bytes(), b"full")  # plugin state never touched
        home = self.root / "home"
        (home / ".claude").mkdir(parents=True)
        (home / ".claude" / ".ponytail-active").write_bytes(b"")
        with mock.patch.dict(os.environ), mock.patch.object(pm.Path, "home", return_value=home):
            os.environ.pop("CLAUDE_CONFIG_DIR")
            self.assertEqual(self.hook("SessionStart")["systemMessage"], render.PLUGIN_NOTE)

    def test_cp1252_through_hook_run(self):  # AC-023
        payload = json.dumps({"hook_event_name": "UserPromptSubmit", "prompt": "ponytail ultra"}).encode()
        ran = self.cli(str(MODE_PY), "--hook", stdin=payload, script=HOOK_RUN, PYTHONIOENCODING="cp1252")
        self.assertEqual(ran.returncode, 0, ran.stderr)
        out = json.loads(ran.stdout)
        self.assertEqual(out["systemMessage"], render.CONFIRM["ultra"])
        self.assertIn(pm.render_block("ultra"), out["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(pm.load_mode(self.root), "ultra")

    def test_subagent_start_shape(self):  # AC-029
        self.assertIsNone(self.hook("SubagentStart"))
        self.set_mode("lite")
        out = self.hook("SubagentStart", agent_type="general-purpose", prompt="ponytail off")
        self.assertEqual(out, {"hookSpecificOutput": {
            "hookEventName": "SubagentStart", "additionalContext": pm.render_block("lite", "subagent")}})
        self.assertTrue(out["hookSpecificOutput"]["additionalContext"].startswith("[RAVEN PONYTAIL v1 subagent"))
        self.assertEqual(pm.load_mode(self.root), "lite")
        self.assertFalse(self.rules.exists(), "SubagentStart only reads state")
        ran = self.cli("--hook", stdin=b'{"hook_event_name":"SubagentStart"}')
        self.assertEqual(json.loads(ran.stdout)["hookSpecificOutput"]["hookEventName"], "SubagentStart")


HOOK_CMD = 'python3 "{root}/scripts/ops/hook-run.py" scripts/memory/ponytail_mode.py --hook'
CONFIGS = {  # the hand-edited canonical file + the 3 that export-hook-configs.py generates from it
    ".claude/settings.json": "${CLAUDE_PROJECT_DIR:-.}", "plugin/settings.json": "${CLAUDE_PROJECT_DIR:-.}",
    "core/hooks/settings.json": "${CLAUDE_PROJECT_DIR:-.}", "hooks/hooks.json": "${CLAUDE_PLUGIN_ROOT}",
}
WIRED_EVENTS = {"SessionStart", "UserPromptSubmit", "SubagentStart"}
APP_FILES = ("scripts/ops/hook-run.py", "scripts/memory/ponytail_mode.py", "scripts/memory/ponytail_render.py")


def _ponytail_entries(config: Path) -> dict:
    """event -> [(group matcher, hook entry)] for every hook entry that runs ponytail_mode.py."""
    found: dict = {}
    for event, groups in json.loads(config.read_text(encoding="utf-8"))["hooks"].items():
        for group in groups:
            for entry in group.get("hooks", []):
                if "ponytail_mode.py" in entry.get("command", ""):
                    found.setdefault(event, []).append((group.get("matcher"), entry))
    return found


def _git_bash() -> str | None:
    """The shell Claude Code runs hooks with. On Windows that is Git Bash, never WSL's System32 bash."""
    if os.name != "nt":
        return shutil.which("bash")
    candidates = [os.environ.get("CLAUDE_CODE_GIT_BASH_PATH") or ""]
    git = shutil.which("git")
    if git:
        candidates += [str(up / "bin" / "bash.exe") for up in list(Path(git).resolve().parents)[:3]]
    return next((c for c in candidates if c and Path(c).is_file()), None)


def _snapshot(path: Path) -> dict:
    """Every file under `path` -> (bytes, mtime_ns), so any create, rewrite or delete shows up."""
    return {p.relative_to(path).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in sorted(path.rglob("*")) if p.is_file()}


class TestWiring(unittest.TestCase):
    def test_configs_wire_each_event_once(self):  # AC-018 + AC-030
        for rel, root_var in CONFIGS.items():
            with self.subTest(config=rel):
                found = _ponytail_entries(ROOT / rel)
                self.assertEqual(set(found), WIRED_EVENTS)
                for event, entries in found.items():
                    self.assertEqual(len(entries), 1, f"{event}: ponytail wired more than once")
                    matcher, entry = entries[0]
                    self.assertEqual(matcher, "*")  # SessionStart re-fires after compaction; every subagent type
                    self.assertEqual(entry["command"], HOOK_CMD.format(root=root_var))
                    self.assertEqual(entry["timeout"], 5)
                    self.assertIs(entry.get("async", False), False)

    def test_wired_command_through_bash(self):  # AC-018 + AC-021 end to end, as Claude Code runs it
        bash, base = self._bash_env()
        with tempfile.TemporaryDirectory() as td:
            for rel, proj, extra in self._installs(td):
                command = _ponytail_entries(ROOT / rel)["UserPromptSubmit"][0][1]["command"]
                env = dict(base, CLAUDE_PROJECT_DIR=str(proj), CLAUDE_CONFIG_DIR=str(Path(td) / "cfg"), **extra)
                turn = functools.partial(self._bash_turn, bash, command, proj, env)
                with self.subTest(config=rel):
                    self.assertIsNone(turn("fix the login bug"))
                    self.assertFalse((proj / ".raven").exists(), "off must create nothing")
                    out = turn("ponytail lite")
                    self.assertEqual(set(out), {"systemMessage", "hookSpecificOutput"})
                    self.assertEqual(out["systemMessage"], render.CONFIRM["lite"])
                    self.assertEqual(set(out["hookSpecificOutput"]), {"hookEventName", "additionalContext"})
                    self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")
                    self.assertIn(pm.render_block("lite"), out["hookSpecificOutput"]["additionalContext"])
                    self.assertEqual(pm.load_mode(proj), "lite")
                    self.assertEqual(turn("fix the login bug"), {"hookSpecificOutput": {
                        "hookEventName": "UserPromptSubmit", "additionalContext": pm.turn_line("lite")}})
                    self.assertEqual(turn("ponytail off")["systemMessage"], render.CONFIRM["off"])
                    self.assertIsNone(turn("fix the login bug"))

    def test_wired_subagent_start_through_bash(self):  # AC-029 end to end: on = subagent block, off = silent
        bash, base = self._bash_env()
        with tempfile.TemporaryDirectory() as td:
            for rel, proj, extra in self._installs(td):
                command = _ponytail_entries(ROOT / rel)["SubagentStart"][0][1]["command"]
                env = dict(base, CLAUDE_PROJECT_DIR=str(proj), CLAUDE_CONFIG_DIR=str(Path(td) / "cfg"), **extra)
                payload = {"hook_event_name": "SubagentStart", "agent_id": "a1", "agent_type": "general-purpose",
                           "prompt": "ponytail off", "cwd": str(proj)}  # a subagent's task never toggles
                start = functools.partial(self._bash_hook, bash, command, proj, env, payload)
                with self.subTest(config=rel):
                    self.assertIsNone(start())
                    self.assertFalse((proj / ".raven").exists(), "off must create nothing")
                    on = {"hookSpecificOutput": {"hookEventName": "SubagentStart",
                                                 "additionalContext": pm.render_block("lite", "subagent")}}
                    for mode, want in (("lite", on), ("off", None)):
                        self.assertTrue(pm.save_mode(proj, mode))
                        before = _snapshot(proj / ".raven")
                        self.assertEqual(start(), want)
                        self.assertEqual(_snapshot(proj / ".raven"), before, "SubagentStart only reads state")
                        self.assertEqual(pm.load_mode(proj), mode)
                    self.assertFalse((proj / pm.RULES_FILE).exists(), "SubagentStart never writes the rules file")

    def _bash_env(self) -> tuple[str, dict]:
        """Git Bash and a clean env (no UTF-8 overrides, no plugin root), or skip the test."""
        bash = _git_bash()
        if not bash:
            self.skipTest("no Git Bash / bash on this machine")
        base = {k: v for k, v in os.environ.items()
                if k not in ("PYTHONUTF8", "PYTHONIOENCODING", "CLAUDE_PLUGIN_ROOT")}
        probe = [bash, "-c", 'python3 -c "import sys"']  # stdin=DEVNULL: never hand bash the runner's stdin
        if subprocess.run(probe, env=base, stdin=subprocess.DEVNULL, capture_output=True, timeout=60).returncode:
            self.skipTest("python3 is not runnable from bash on this machine")
        return bash, base

    @staticmethod
    def _installs(td: str) -> tuple:
        """(config, project dir, extra env) for an app repo and for a plugin install, both under `td`."""
        app, plug = Path(td) / "app", Path(td) / "plugin-user"
        for rel in APP_FILES:  # an app repo: host-ensure copied scripts/ in
            (app / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / rel, app / rel)
        shutil.copytree(VENDOR, app / "scripts" / "memory" / "vendor" / "ponytail")
        plug.mkdir()  # a plugin install: scripts come from CLAUDE_PLUGIN_ROOT, state from the project
        return ((".claude/settings.json", app, {}), ("hooks/hooks.json", plug, {"CLAUDE_PLUGIN_ROOT": str(ROOT)}))

    def _bash_turn(self, bash: str, command: str, proj: Path, env: dict, prompt: str) -> dict | None:
        """Run one wired hook command via bash -c with a UserPromptSubmit payload; None = empty stdout."""
        payload = {"hook_event_name": "UserPromptSubmit", "prompt": prompt, "cwd": str(proj)}
        return self._bash_hook(bash, command, proj, env, payload)

    def _bash_hook(self, bash: str, command: str, proj: Path, env: dict, payload: dict) -> dict | None:
        """Run one wired hook command via bash -c with `payload` on stdin; None = empty stdout. Must exit 0."""
        ran = subprocess.run([bash, "-c", command], input=json.dumps(payload).encode(), cwd=str(proj), env=env,
                             capture_output=True, timeout=60)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        return json.loads(ran.stdout) if ran.stdout.strip() else None


RAVEN_FIRST = ROOT / "scripts" / "ops" / "raven-first.py"
# The real raven-first main() with _ensure stubbed: host-ensure never runs (it prompts and writes secrets), and
# no raven-python.sh is needed, so _run uses sys.executable (a bare "bash" on Windows can be WSL's).
LAUNCH = ("import importlib.util, sys\n"
          "spec = importlib.util.spec_from_file_location('raven_first', sys.argv[1])\n"
          "rf = importlib.util.module_from_spec(spec)\n"
          "spec.loader.exec_module(rf)\n"
          "rf._ensure = lambda engine, target: None\n"
          "sys.exit(rf.main(sys.argv[2:]))\n")
ROUTER_LINE = "\U0001f500 Router \u00b7 stub"
ROUTER_STUB = ("import os, sys\n"  # prints a toast line as UTF-8 bytes, exits with the code the test chose
               "sys.stdout.buffer.write('\\U0001f500 Router \\u00b7 stub\\n'.encode('utf-8'))\n"
               "sys.stdout.flush()\n"
               "sys.exit(int(os.environ['PONYTAIL_TEST_ROUTER_RC']))\n")
BOOT_FILES = ("AGENTS.md", "AGENTS.override.md", ".agents/agents.md", ".cursor/rules/raven-router.mdc",
              ".windsurf/rules/ide-boot.md", ".vscode/raven-router.md", ".github/copilot-instructions.md",
              "GEMINI.md", "replit.md")


class TestRavenFirst(unittest.TestCase):
    """raven-first in a temp app repo: a stub router, the real Ponytail files, and no jev-key, ask-class or
    memory-card-hook (raven-first carries on when those are missing, so nothing can prompt or write)."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root, self.cfg = Path(tmp.name) / "app", Path(tmp.name) / "cfg"
        router = self.root / "scripts" / "routing" / "model-router.py"
        router.parent.mkdir(parents=True)
        router.write_text(ROUTER_STUB, encoding="ascii")
        mem = self.root / "scripts" / "memory"
        shutil.copytree(VENDOR, mem / "vendor" / "ponytail")
        for name in ("ponytail_mode.py", "ponytail_render.py"):
            shutil.copyfile(MEM / name, mem / name)
        self.mode_py, self.rules = mem / "ponytail_mode.py", self.root / ".raven" / "state" / "ponytail-rules.md"

    def run_first(self, *args: str, rc: int = 0) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items()
               if k not in ("PYTHONUTF8", "PYTHONIOENCODING", "CLAUDE_PLUGIN_ROOT", "RAVEN_PLUGIN_ROOT")}
        env.update(CLAUDE_PROJECT_DIR=str(self.root), CLAUDE_CONFIG_DIR=str(self.cfg),
                   PONYTAIL_TEST_ROUTER_RC=str(rc))
        ran = subprocess.run([sys.executable, "-c", LAUNCH, str(RAVEN_FIRST), *args], cwd=str(self.root),
                             env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
        self.assertNotIn(b"Traceback", ran.stderr, ran.stderr)
        return ran

    def first(self, *args: str, rc: int = 0) -> tuple[int, list[str]]:
        """(exit code, stdout lines) of one raven-first call."""
        ran = self.run_first(*args, rc=rc)
        return ran.returncode, ran.stdout.decode("utf-8").splitlines()

    def test_order_and_exit_code(self):  # AC-025
        line = pm.turn_line("lite")
        self.assertTrue(pm.save_mode(self.root, "lite"))
        for rc in (0, 3):
            with self.subTest(router_rc=rc):
                self.assertEqual(self.first("--prompt", "fix the login bug", rc=rc), (rc, [ROUTER_LINE, line]))
                self.assertEqual(self.first("--session-start", rc=rc), (rc, [ROUTER_LINE, line]))
        self.mode_py.write_text("import sys\nprint('ponytail failed')\nsys.exit(9)\n", encoding="ascii")
        self.assertEqual(self.first("--prompt", "fix the login bug"), (0, [ROUTER_LINE, "ponytail failed"]))
        self.mode_py.unlink()  # an app repo that host-ensure has not refreshed yet
        for rc in (0, 3):
            with self.subTest(router_rc=rc, ponytail="missing"):
                self.assertEqual(self.first("--prompt", "ponytail off", rc=rc), (rc, [ROUTER_LINE]))
                self.assertEqual(self.first("--session-start", rc=rc), (rc, [ROUTER_LINE]))

    def test_rules_file_lifecycle(self):  # AC-026
        line = pm.turn_line("lite")
        self.assertEqual(self.first("--prompt", "ponytail lite"), (0, [ROUTER_LINE, render.CONFIRM["lite"], line]))
        self.assertEqual(self.rules.read_text(encoding="utf-8"), pm.render_block("lite") + "\n")
        self.assertEqual(self.first("--prompt", "fix the login bug"), (0, [ROUTER_LINE, line]))
        self.rules.unlink()  # the file the boot pointer names comes back with the next PONYTAIL= line
        self.assertEqual(self.first("--session-start"), (0, [ROUTER_LINE, line]))
        self.assertEqual(self.rules.read_text(encoding="utf-8"), pm.render_block("lite") + "\n")
        self.assertEqual(self.first("--prompt", "ponytail off"), (0, [ROUTER_LINE, render.CONFIRM["off"]]))
        self.assertFalse(self.rules.exists())
        self.assertEqual(self.first("--prompt", "fix the login bug"), (0, [ROUTER_LINE]))
        self.assertEqual(self.first("--session-start"), (0, [ROUTER_LINE]))
        self.assertFalse(self.rules.exists())

    def test_off_output_unchanged(self):  # AC-027
        calls = (("--prompt", "fix the login bug"), ("--prompt", "explain ponytail mode"), ("--prompt", ""),
                 ("--session-start",))
        source = self.mode_py.read_bytes()
        self.mode_py.unlink()
        absent = [self.run_first(*call) for call in calls]  # raven-first without Ponytail in the target
        self.assertEqual({ran.stdout.decode("utf-8").strip() for ran in absent}, {ROUTER_LINE})
        self.mode_py.write_bytes(source)
        for state in ("never set", "off"):
            if state == "off":
                self.assertFalse((self.root / ".raven").exists(), "off must create nothing")
                self.assertTrue(pm.save_mode(self.root, "off"))
            for call, before in zip(calls, absent):
                with self.subTest(state=state, call=call):
                    ran = self.run_first(*call)
                    self.assertEqual((ran.returncode, ran.stdout, ran.stderr),
                                     (before.returncode, before.stdout, before.stderr))
        self.assertFalse(self.rules.exists())


class TestBootPointer(unittest.TestCase):
    def test_parity(self):  # AC-028
        pointer = render.BOOT_POINTER
        self.assertTrue(pointer.isascii())
        self.assertLessEqual(len(pointer), 200)
        self.assertNotIn("\n", pointer)
        self.assertIn(pm.RULES_FILE.as_posix(), pointer)  # names the file ponytail_mode keeps in sync
        for rel in BOOT_FILES:
            with self.subTest(file=rel):
                data = (ROOT / rel).read_bytes()
                self.assertEqual(data.count(pointer.encode("ascii")), 1)
                lines = data.decode("utf-8").splitlines()
                i = next(n for n, text in enumerate(lines) if pointer in text)
                self.assertEqual(lines[i].strip().removeprefix("- "), pointer)  # its own line, nothing added
                self.assertIn("raven-first.py\" --prompt", lines[i - 1])  # right after the --prompt fallback


if __name__ == "__main__":
    unittest.main()
