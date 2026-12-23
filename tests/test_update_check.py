"""Offline tests for update_check.py. Run from the repo root: python -I -B tests/test_update_check.py"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import update_check as uc  # noqa: E402

FAKE_AUDIT = r'''
import sys, os
args = sys.argv[1:]
out = args[args.index("--out") + 1]
mod = args[args.index("--mod") + 1]
n = 0
try:
    n = int(open(os.path.join(mod, "unresolved.txt")).read())
except OSError:
    pass
rows = {"Load errors (missing or unparsable files)": 0, "a. Unresolved references": n,
        "b. Duplicate definitions": 0, "c. Override differences, total lines": 0,
        "d. Broken asset paths": 0, "d. Asset paths that match only ignoring case": 0,
        "e. Element names not in any game item/affliction file": 0,
        "e. Attributes never seen on that element in game files (unseen, check)": "0 names, 0 uses",
        "a. Particles defined only in an unloaded mod file": 0, "f. Missing variantof/inheritfrom targets": 0}
lines = ["| Check | Count |", "|---|---|"] + [f"| {k} | {v} |" for k, v in rows.items()]
lines += ["", "## a. Unresolved references, every use", ""] + [f"- ref{i}" for i in range(n)]
open(out, "w").write("\n".join(lines) + "\n")
'''


def write(path, text, newline="\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline=newline) as fh:
        fh.write(text)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.game = os.path.join(self.tmp, "game")
        write(os.path.join(self.game, "Content", "ContentPackages", "Vanilla.xml"),
              '<contentpackage name="Vanilla" gameversion="1.2.0.0" />')
        write(os.path.join(self.game, "DLC", "D", "filelist.xml"),
              '<contentpackage name="D" modversion="2.0" gameversion="1.2.0.0" />')
        self.state = os.path.join(self.tmp, "state")
        self.mods = os.path.join(self.tmp, "mods")
        self.audit = os.path.join(self.tmp, "audit.py")
        write(self.audit, FAKE_AUDIT)
        self.wt = os.path.join(self.tmp, "wt")
        self.filelist = os.path.join(self.wt, "Pkg", "filelist.xml")
        write(self.filelist, '<?xml version="1.0"?>\n<contentpackage name="Pkg" modversion="1.4.0" '
                             'gameversion="1.0.0.0">\n  <Item file="%ModDir%/a.xml" />\n</contentpackage>\n',
              newline="\r\n")
        write(os.path.join(self.wt, "Pkg", "a.xml"), "<Items />\n")
        write(os.path.join(self.wt, "Pkg", "Lua", "a.lua"), "return 1\n")
        self.cfg = {"name": "M", "repo": "M", "packages": ["Pkg"], "tests": []}
        self.save_cfg()
        self.tools = {"audit": self.audit, "lua": shutil.which("lua"), "projects": self.tmp}

    def save_cfg(self):
        write(os.path.join(self.mods, "M.json"), json.dumps(self.cfg))

    def patched(self):
        return [mock.patch.object(uc, "MODS_DIR", self.mods), mock.patch.object(uc, "find_tools", lambda g: self.tools)]

    def call(self, fn, *args):
        ps = self.patched()
        for p in ps:
            p.start()
        try:
            with redirect_stdout(io.StringIO()) as buf:
                code = fn(*args)
        finally:
            for p in ps:
                p.stop()
        self.out = buf.getvalue()
        return code

    def bump(self):
        return self.call(uc.bump, self.game, "M", self.wt, self.state)

    def report(self):
        with open(os.path.join(self.state, "M", "report.md"), encoding="utf-8") as fh:
            return fh.read()

    def data(self):
        with open(self.filelist, "rb") as fh:
            return fh.read()


class HelperTests(unittest.TestCase):
    def test_set_gameversion_changes_only_the_value(self):
        d = b'<contentpackage name="A" GameVersion=\'1.0\' x="gameversion=\'9\'">\r\n'
        self.assertEqual(uc.filelist_gameversion(d), "1.0")
        self.assertEqual(uc.set_filelist_gameversion(d, "1.15.41.0"), d.replace(b"'1.0'", b"'1.15.41.0'"))
        self.assertIsNone(uc.set_filelist_gameversion(b'<contentpackage name="A" />', "1"))

    def test_version_tuple(self):
        self.assertLess(uc.version_tuple("1.15.38.1"), uc.version_tuple("1.15.41.0"))
        self.assertLess(uc.version_tuple("1.9"), uc.version_tuple("1.15"))
        self.assertIsNone(uc.version_tuple("@GAMEVERSION@"))

    def test_parse_counts_reads_a_names_and_uses_cell(self):
        rows = "\n".join(f"| {label} | 3 |" for label, _ in uc.COUNTS.values())
        rows = rows.replace("(unseen, check) | 3 |", "(unseen, check) | 4 names, 9 uses |")
        c = uc.parse_audit_counts(rows)
        self.assertEqual(c["unseen_attributes"], 4)
        self.assertEqual(c["unresolved"], 3)


@unittest.skipUnless(shutil.which("lua"), "lua not installed")
class BumpTests(Base):
    def test_clean_run_bumps_only_gameversion_and_reruns(self):
        before = self.data()
        self.assertEqual(self.bump(), 0)
        self.assertEqual(self.data(), before.replace(b'gameversion="1.0.0.0"', b'gameversion="1.2.0.0"'))
        self.assertIn(b'modversion="1.4.0"', self.data())
        self.assertIn(b"\r\n", self.data())
        self.assertIn("Rerun after the bump: OK", self.out)
        self.assertIn("PASS Pkg: gameversion: 1.2.0.0", self.report())

    def test_already_current_is_nothing_to_bump(self):
        self.assertEqual(self.bump(), 0)
        before = self.data()
        self.assertEqual(self.bump(), 0)
        self.assertIn("Nothing to bump", self.out)
        self.assertEqual(self.data(), before)

    def test_never_lowers_a_newer_version(self):
        write(self.filelist, '<contentpackage name="Pkg" gameversion="1.3.0.0"><Item file="a.xml"/></contentpackage>')
        before = self.data()
        self.assertEqual(self.bump(), 0)
        self.assertEqual(self.data(), before)

    def test_regression_blocks_the_bump(self):
        write(os.path.join(self.wt, "Pkg", "unresolved.txt"), "1")
        self.assertEqual(self.bump(), 0)  # baseline at 1, and bumped
        write(self.filelist, self.data().decode().replace("1.2.0.0", "1.0.0.0"))
        before = self.data()
        write(os.path.join(self.wt, "Pkg", "unresolved.txt"), "3")
        self.assertEqual(self.bump(), 2)
        self.assertEqual(self.data(), before)
        self.assertIn("Not bumped: verdict REGRESSIONS", self.out)
        self.assertIn("unresolved refs 1 -> 3", self.report())

    def test_failures_block_the_bump(self):
        write(os.path.join(self.wt, "Pkg", "bad.xml"), "<Items>")
        before = self.data()
        self.assertEqual(self.bump(), 1)
        self.assertEqual(self.data(), before)
        write(os.path.join(self.wt, "Pkg", "bad.xml"), "<Items/>")
        write(os.path.join(self.wt, "Pkg", "Lua", "b.lua"), "local x = = 1\n")
        self.assertEqual(self.bump(), 1)
        self.assertEqual(self.data(), before)
        self.assertIn("FAIL Lua syntax", self.report())

    def test_failing_mod_test_blocks_the_bump(self):
        self.cfg["tests"] = [{"name": "fails", "cmd": ["{python}", "-c", "import sys; sys.exit(1)"]}]
        self.save_cfg()
        before = self.data()
        self.assertEqual(self.bump(), 1)
        self.assertEqual(self.data(), before)

    def test_skips_block_the_bump(self):
        self.tools["audit"] = None
        before = self.data()
        self.assertEqual(self.bump(), 3)
        self.assertEqual(self.data(), before)

    def test_failed_rerun_puts_the_filelist_back(self):
        # a test that passes only while the filelist still says 1.0.0.0
        self.cfg["tests"] = [{"name": "pin", "cmd": ["{python}", "-c",
                              "import sys; sys.exit(0 if b'1.0.0.0' in open('Pkg/filelist.xml','rb').read() else 1)"]}]
        self.save_cfg()
        before = self.data()
        self.assertEqual(self.bump(), 4)
        self.assertEqual(self.data(), before)
        self.assertIn("put back", self.out)

    def test_gameversion_pinned_test_waits_for_the_bump(self):
        pin = ["{python}", "-c",
               "import sys; sys.exit(0 if b'1.2.0.0' in open('Pkg/filelist.xml','rb').read() else 1)"]
        self.cfg["tests"] = [{"name": "pin", "cmd": pin}]
        self.save_cfg()
        before = self.data()
        self.assertEqual(self.bump(), 1)  # unflagged: a plain failure
        self.assertEqual(self.data(), before)
        self.cfg["tests"][0]["needs_current_gameversion"] = True
        self.save_cfg()
        self.assertEqual(self.bump(), 0)
        self.assertIn(b'gameversion="1.2.0.0"', self.data())
        self.assertIn("- PASS pin", self.report())

    def test_pinned_test_other_failures_still_block(self):
        # passes the gameversion pin on the bumped copy, but fails for another reason
        self.cfg["tests"] = [{"name": "pin", "needs_current_gameversion": True, "cmd": ["{python}", "-c",
                              "import sys; d=open('Pkg/filelist.xml','rb').read(); "
                              "sys.exit(0 if b'1.2.0.0' in d and b'ok' in d else 1)"]}]
        self.save_cfg()
        before = self.data()
        self.assertEqual(self.bump(), 1)
        self.assertEqual(self.data(), before)
        self.assertIn("FAIL pin (with gameversion bumped)", self.report())

    def test_pinned_test_still_fails_when_current(self):
        self.cfg["tests"] = [{"name": "x", "cmd": ["{python}", "-c", "import sys; sys.exit(1)"],
                              "needs_current_gameversion": True}]
        self.save_cfg()
        write(self.filelist, self.data().decode().replace("1.0.0.0", "1.2.0.0"))
        self.assertEqual(self.bump(), 1)
        self.assertIn("- FAIL x", self.report())

    def test_generated_in_repo_is_not_bumped(self):
        self.cfg["generated_in_repo"] = "python tools/build.py"
        self.save_cfg()
        before = self.data()
        self.assertEqual(self.bump(), 5)
        self.assertEqual(self.data(), before)

    def test_generated_packages_are_not_bumped(self):
        self.cfg["build"] = ["{python}", "-c", "pass"]
        self.save_cfg()
        before = self.data()
        self.assertEqual(self.bump(), 5)
        self.assertEqual(self.data(), before)


@unittest.skipUnless(shutil.which("git") and shutil.which("lua"), "git or lua not installed")
class FullTests(Base):
    def setUp(self):
        super().setUp()
        repo = os.path.join(self.tmp, "M")
        shutil.copytree(self.wt, repo)
        git = ["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
        subprocess.run(git + ["add", "-A"], check=True)
        subprocess.run(git + ["commit", "-q", "-m", "x"], check=True)
        self.cfg["ref"] = "main"
        self.save_cfg()
        self.repo = repo

    def test_full_exports_the_ref_and_never_writes_the_repo(self):
        write(os.path.join(self.repo, "Pkg", "untracked.xml"), "<broken")  # not in the ref: ignored
        code = self.call(uc.full, self.game, None, self.state)
        self.assertEqual(code, 0)
        self.assertIn("NOTE Pkg: gameversion: 1.0.0.0, game is 1.2.0.0 (--bump)", self.report())
        status = subprocess.run(["git", "-C", self.repo, "status", "--porcelain"], capture_output=True, text=True)
        self.assertEqual(status.stdout.strip(), "?? Pkg/untracked.xml")
        with open(os.path.join(self.state, "summary.md"), encoding="utf-8") as fh:
            self.assertIn("| M | OK | 1 package(s) to bump |", fh.read())

    def test_precheck(self):
        self.assertEqual(self.call(uc.precheck, self.game, False, self.state), 0)
        self.call(uc.full, self.game, None, self.state)
        self.assertEqual(self.call(uc.precheck, self.game, False, self.state), 1)
        self.assertEqual(self.call(uc.precheck, self.game, True, self.state), 0)
        write(os.path.join(self.game, "DLC", "D", "filelist.xml"),
              '<contentpackage name="D" modversion="2.1" gameversion="1.2.0.0" />')
        self.assertEqual(self.call(uc.precheck, self.game, False, self.state), 0)


if __name__ == "__main__":
    unittest.main()
