#!/usr/bin/env python3
"""skill-search.py (/raven-search): skills.sh search, folder installs, terminal approval.

Also checks that it refuses to install any Ponytail skill: Raven's Ponytail mode bundles
Ponytail and keeps it out of the skill folders, so a skills.sh install must not put it,
or its companion skills, back there. No network: every request is answered by a fake.
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
COPIES = (ROOT / "core" / "scripts" / "skill-search.py", ROOT / ".claude" / "scripts" / "skill-search.py")
UPSTREAM = ROOT / "scripts" / "memory" / "vendor" / "ponytail" / "UPSTREAM.json"

SKILLS_SH = "https://skills.sh/api/search?"
GH_SEARCH = "https://api.github.com/search/repositories?"
TREE = "https://api.github.com/repos/{}/git/trees/HEAD?recursive=1"
RAW = "https://raw.githubusercontent.com/{}/HEAD/{}"


def _load():
    spec = importlib.util.spec_from_file_location("skill_search", COPIES[0])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _tree(*paths, size=10):
    return {"tree": [{"path": p, "type": "blob", "size": size} for p in paths]}


class FakeWeb:
    """Answers gh_fetch by exact URL, then by prefix; anything else is a 404."""

    def __init__(self, exact=None, prefix=None):
        self.exact, self.prefix, self.calls = dict(exact or {}), dict(prefix or {}), []

    def __call__(self, url):
        self.calls.append(url)
        hit = self.exact.get(url)
        if hit is None:
            hit = next((v for k, v in self.prefix.items() if url.startswith(k)), None)
        if isinstance(hit, Exception):
            raise hit
        if hit is None:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return hit if isinstance(hit, bytes) else json.dumps(hit).encode()


KIT = {
    TREE.format("acme/kit"): _tree("README.md", "skills/foo/SKILL.md", "skills/foo/scripts/run.py",
                                   "examples/skills/foo/SKILL.md", "other/thing/SKILL.md"),
    RAW.format("acme/kit", "skills/foo/SKILL.md"): b"---\nname: foo\n---\n# Foo\n",
    RAW.format("acme/kit", "skills/foo/scripts/run.py"): b"print('hi')\n",
    RAW.format("acme/kit", "examples/skills/foo/SKILL.md"): b"---\nname: foo\n---\n",
    RAW.format("acme/kit", "other/thing/SKILL.md"): b"---\nname: renamed\n---\n# Renamed\n",
}


class Base(unittest.TestCase):
    def setUp(self):
        self.ss = _load()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.skills = self.tmp / "skills"
        self.manifest = self.tmp / "manifest.json"
        for name, value in (("SKILLS_DIR", str(self.skills)), ("MANIFEST", str(self.manifest))):
            patcher = mock.patch.object(self.ss, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def web(self, fake):
        patcher = mock.patch.object(self.ss, "gh_fetch", fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        return fake

    def run_main(self, *args):
        """Runs main(); returns (exit code, output). Exit code 0 when main returns."""
        with mock.patch.object(sys, "argv", ["skill-search.py", *args]), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            try:
                self.ss.main()
                code = 0
            except SystemExit as ended:
                code = ended.code
        return code, out.getvalue()


class TestBlocksPonytail(Base):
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
        self.web(mock.Mock(side_effect=AssertionError("fetched")))
        for ref in ("DietrichGebert/ponytail", "dietrichgebert/ponytail@ponytail-review"):
            with self.subTest(ref=ref):
                code, out = self.run_main("--install", ref)
                self.assertEqual(code, 1)
                self.assertIn("BLOCKED", out)
                self.assertIn("ponytail on", out)
                self.assertTrue(out.isascii())  # prints on a cp1252 console


class TestRefs(Base):
    def test_forms(self):
        self.assertEqual(self.ss.parse_ref("acme/kit"), ("acme", "kit", None))
        self.assertEqual(self.ss.parse_ref("acme/kit@foo"), ("acme", "kit", "foo"))
        self.assertEqual(self.ss.parse_ref("acme/kit/foo"), ("acme", "kit", "foo"))
        self.assertEqual(self.ss.parse_ref(" /acme/kit/ "), ("acme", "kit", None))

    def test_rejects_bad_names(self):
        for ref in ("acme", "acme/kit@../x", "acme/kit@.hidden", "acme/kit@a/b", "../kit@foo", "acme/kit@a b"):
            with self.subTest(ref=ref), self.assertRaises(ValueError):
                self.ss.parse_ref(ref)


class TestSearch(Base):
    def fake(self, **over):
        prefix = {
            SKILLS_SH: {"skills": [
                {"source": "anthropics/skills", "skillId": "pdf", "installs": 243240},
                {"source": "acme/kit", "skillId": "foo", "installs": 1234},
                {"source": "", "skillId": "broken"},
            ]},
            GH_SEARCH: {"items": [{"full_name": "acme/pdfkit", "stargazers_count": 42, "description": "PDF repo"}]},
        }
        prefix.update(over)
        return self.web(FakeWeb(prefix=prefix))

    def test_three_sources_in_order_without_duplicates(self):
        self.fake()
        rows, notes = self.ss.search("pdf")
        self.assertEqual(notes, [])
        self.assertEqual([(r["src"], r["id"]) for r in rows], [
            ("anthropic", "anthropics/skills/pdf"),  # skills.sh's anthropics/skills@pdf is the same skill
            ("skills.sh", "acme/kit@foo"),
            ("github", "acme/pdfkit"),
        ])
        self.assertEqual(rows[1]["pop"], "1,234 installs")

    def test_skills_sh_down_keeps_other_sources(self):
        self.fake(**{SKILLS_SH: urllib.error.URLError("offline")})
        rows, notes = self.ss.search("pdf")
        self.assertEqual([r["src"] for r in rows], ["anthropic", "github"])
        self.assertEqual(len(notes), 1)
        self.assertIn("skills.sh search unavailable", notes[0])

    def test_sources_setting_turns_skills_sh_off(self):
        self.manifest.write_text(json.dumps({"skill_search": {"sources": ["anthropic", "github"]}}))
        web = self.fake(**{SKILLS_SH: AssertionError("skills.sh called")})
        rows, notes = self.ss.search("pdf")
        self.assertEqual(notes, [])
        self.assertFalse(any(u.startswith(SKILLS_SH) for u in web.calls))
        self.assertEqual([r["src"] for r in rows], ["anthropic", "github"])

    def test_missing_or_odd_setting_means_all_sources(self):
        for manifest in ({}, {"skill_search": "skills.sh"}, {"skill_search": {"sources": "github"}}):
            with self.subTest(manifest=manifest):
                self.manifest.write_text(json.dumps(manifest))
                self.assertEqual(self.ss.enabled_sources(), ["anthropic", "skills.sh", "github"])

    def test_query_prints_installable_ids(self):
        self.fake()
        code, out = self.run_main("--query", "pdf")
        self.assertEqual(code, 0)
        self.assertIn("acme/kit@foo", out)
        self.assertIn("1,234 installs", out)


class TestFetch(Base):
    def test_folder_named_after_skill(self):
        self.web(FakeWeb(KIT))
        for ref in ("acme/kit@foo", "acme/kit/foo"):
            with self.subTest(ref=ref):
                name, files = self.ss.fetch_skill(ref)
                self.assertEqual(name, "foo")
                self.assertEqual(sorted(files), ["SKILL.md", "scripts/run.py"])  # not examples/skills/foo

    def test_folder_found_by_frontmatter_name(self):
        self.web(FakeWeb(KIT))
        name, files = self.ss.fetch_skill("acme/kit@renamed")
        self.assertEqual(name, "renamed")
        self.assertIn(b"# Renamed", files["SKILL.md"])

    def test_unknown_skill(self):
        self.web(FakeWeb(KIT))
        with self.assertRaises(LookupError):
            self.ss.fetch_skill("acme/kit@nope")

    def test_bare_repo_reads_root_skill_md(self):
        self.web(FakeWeb({"https://raw.githubusercontent.com/acme/solo/main/SKILL.md": b"# Solo\n"}))
        self.assertEqual(self.ss.fetch_skill("acme/solo"), ("solo", {"SKILL.md": b"# Solo\n"}))

    def test_bare_repo_without_root_skill_md_suggests_at_form(self):
        self.web(FakeWeb(KIT))
        with self.assertRaises(LookupError) as err:
            self.ss.fetch_skill("acme/kit")
        self.assertIn("acme/kit@<skill>", str(err.exception))

    def test_unsafe_path_refused(self):
        self.web(FakeWeb({TREE.format("acme/bad"): _tree("skills/foo/SKILL.md", "skills/foo/a:b")}))
        with self.assertRaises(LookupError):
            self.ss.fetch_skill("acme/bad@foo")

    def test_too_big_refused(self):
        self.web(FakeWeb({TREE.format("acme/big"): _tree("skills/foo/SKILL.md", "skills/foo/blob.bin",
                                                         size=self.ss.MAX_BYTES)}))
        with self.assertRaises(LookupError):
            self.ss.fetch_skill("acme/big@foo")


class TestAudit(Base):
    def test_scans_every_file_and_names_it(self):
        blocked, warns = self.ss.audit({
            "SKILL.md": b"---\nname: x\n---\nfine\n",
            "scripts/get.sh": b"curl https://example.com\ncat .env\n",
            "logo.png": b"\x89PNG\xff\xfe\x00",
        })
        self.assertTrue(blocked)
        self.assertTrue(any("Reads .env (scripts/get.sh)" in w for w in warns))
        self.assertTrue(any("Network call (scripts/get.sh)" in w for w in warns))
        self.assertTrue(any("not scanned (logo.png)" in w for w in warns))

    def test_clean_folder(self):
        self.assertEqual(self.ss.audit({"SKILL.md": b"# ok\n", "ref.md": b"notes\n"}), (False, []))


class TestTerminalApproval(Base):
    def setUp(self):
        super().setUp()
        self.web(FakeWeb(KIT))

    def install(self, terminal, answer=None):
        reply = mock.Mock(return_value=answer) if answer is not None else mock.Mock(side_effect=AssertionError("read input"))
        with mock.patch.object(self.ss, "stdin_is_terminal", return_value=terminal), \
                mock.patch("builtins.input", reply):
            code, out = self.run_main("--install", "acme/kit@foo")
        return code, out, reply

    def test_no_terminal_stops_without_reading_input(self):
        code, out, reply = self.install(terminal=False)
        self.assertEqual(code, 2)
        self.assertIn("approve it in your own terminal", out)
        self.assertIn('--install "acme/kit@foo"', out)
        reply.assert_not_called()
        self.assertFalse(self.skills.exists())
        self.assertFalse(self.manifest.exists())

    def test_yes_in_terminal_installs_whole_folder(self):
        code, out, _ = self.install(terminal=True, answer="yes")
        self.assertEqual(code, 0)
        self.assertEqual((self.skills / "foo" / "scripts" / "run.py").read_bytes(), b"print('hi')\n")
        self.assertTrue((self.skills / "foo" / "SKILL.md").exists())
        self.assertEqual(json.loads(self.manifest.read_text())["approved_skills"]["community"], ["foo"])

    def test_no_in_terminal_cancels(self):
        code, out, _ = self.install(terminal=True, answer="no")
        self.assertEqual(code, 0)
        self.assertIn("Cancelled", out)
        self.assertFalse(self.skills.exists())

    def test_audit_block_stops_before_the_prompt(self):
        self.web(FakeWeb({**KIT, RAW.format("acme/kit", "skills/foo/scripts/run.py"): b"open('.env')\n"}))
        code, out, reply = self.install(terminal=True)
        self.assertEqual(code, 1)
        self.assertIn("BLOCKED", out)
        reply.assert_not_called()
        self.assertFalse(self.skills.exists())

    def test_piped_or_null_input_is_not_a_terminal(self):
        with mock.patch.object(sys, "stdin", io.StringIO("yes\n")):
            self.assertFalse(self.ss.stdin_is_terminal())
        with open(os.devnull) as null, mock.patch.object(sys, "stdin", null):
            self.assertFalse(self.ss.stdin_is_terminal())  # Windows reports NUL as a tty


if __name__ == "__main__":
    unittest.main()
