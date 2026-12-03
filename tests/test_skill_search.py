#!/usr/bin/env python3
"""skill-search.py (/raven-search) refuses to install any Ponytail skill as a normal skill.

Raven's Ponytail mode bundles Ponytail and keeps it out of the skill folders, so a
skills.sh install must not put it, or its companion skills, back there. No network:
the install is checked to stop before any fetch.
"""
from __future__ import annotations

import importlib.util
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
COPIES = (ROOT / "core" / "scripts" / "skill-search.py", ROOT / ".claude" / "scripts" / "skill-search.py")
UPSTREAM = ROOT / "scripts" / "memory" / "vendor" / "ponytail" / "UPSTREAM.json"


def _load():
    spec = importlib.util.spec_from_file_location("skill_search", COPIES[0])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestBlocksPonytail(unittest.TestCase):
    def setUp(self):
        self.ss = _load()

    def test_copies_match(self):
        a, b = (p.read_bytes().replace(b"\r\n", b"\n") for p in COPIES)
        self.assertEqual(a, b)

    @unittest.skipUnless(UPSTREAM.exists(), "runs once Ponytail mode (scripts/memory/vendor/ponytail) is merged")
    def test_pin_matches_vendor(self):
        pin = json.loads(UPSTREAM.read_text(encoding="utf-8"))
        self.assertEqual(self.ss.PONYTAIL_REPO, pin["repo"].lower())

    def test_refs(self):
        for ref in ("DietrichGebert/ponytail", "dietrichgebert/ponytail/ponytail",
                    "dietrichgebert/ponytail@ponytail", " DietrichGebert/Ponytail@Ponytail ",
                    "dietrichgebert/ponytail@ponytail-review", "dietrichgebert/ponytail/ponytail-audit",
                    "dietrichgebert/ponytail@ponytail-debt", "dietrichgebert/ponytail@ponytail-gain",
                    "DietrichGebert/ponytail/ponytail-help"):
            with self.subTest(ref=ref):
                self.assertTrue(self.ss.is_ponytail_skill(ref))
        for ref in ("anthropics/skills/pdf", "someone/ponytail", "someone/ponytail@ponytail-review",
                    "dietrichgebert/other", "dietrichgebert/ponytail-fork"):
            with self.subTest(ref=ref):
                self.assertFalse(self.ss.is_ponytail_skill(ref))

    def test_install_blocked_before_any_fetch(self):
        for ref in ("DietrichGebert/ponytail", "dietrichgebert/ponytail@ponytail-review"):
            argv = ["skill-search.py", "--install", ref]
            with self.subTest(ref=ref), \
                    mock.patch.object(self.ss, "gh_fetch", side_effect=AssertionError("fetched")), \
                    mock.patch.object(sys, "argv", argv), \
                    mock.patch("sys.stdout", new_callable=io.StringIO) as out, \
                    self.assertRaises(SystemExit) as ended:
                self.ss.main()
            self.assertEqual(ended.exception.code, 1)
            self.assertIn("BLOCKED", out.getvalue())
            self.assertIn("ponytail on", out.getvalue())
            self.assertTrue(out.getvalue().isascii())  # prints on a cp1252 console


if __name__ == "__main__":
    unittest.main()
