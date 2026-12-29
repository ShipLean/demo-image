"""Tests for demo-start-shiplean-before.py: which commit it runs, on small git repositories, with the app start replaced.

Run: python3 tests/before-test.py. Inside the image (DEMO_TOOLS set) it tests the image's scripts.
"""
import contextlib
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import types
import unittest

SCRIPTS = os.environ.get("DEMO_TOOLS") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts")
os.environ.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                  GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="test@example.com",
                  GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="test@example.com")
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("before", os.path.join(SCRIPTS, "demo-start-shiplean-before.py"))
before = importlib.util.module_from_spec(spec)
spec.loader.exec_module(before)


def git(*args, cwd="."):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class FakeApp:
    """Stands in for demo-start-shiplean.py: "the app" is a sleeping process group."""

    def __init__(self):
        self.calls, self.process = [], None

    def start(self, pid, workdir, **_):
        self.calls.append(("start", git("rev-parse", "HEAD", cwd=workdir)))
        self.process = subprocess.Popen(["sleep", "60"], start_new_session=True)
        with open(pid, "w") as f:
            f.write(str(self.process.pid))

    def stop(self, pid):
        self.calls.append(("stop",))
        self.kill()
        os.remove(pid)

    def kill(self):
        if self.process:
            self.process.kill()
            self.process.wait()


class BeforeTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = os.path.join(folder.name, "repo")
        self.addCleanup(os.chdir, os.getcwd())
        os.mkdir(self.root)
        os.chdir(self.root)
        git("init", "-q", "-b", "main")
        self.first = self.commit("Start the app", "src/ShipLean.LocalHost/Program.cs")

    def commit(self, message, path="src/app.txt", date=None):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a") as f:
            f.write("line\n")
        git("add", path)
        if date:
            os.environ["GIT_COMMITTER_DATE"] = date
        try:
            git("commit", "-q", "-m", message)
        finally:
            os.environ.pop("GIT_COMMITTER_DATE", None)
        return git("rev-parse", "HEAD")

    def resolve(self, *refs):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            sha = before.resolve(list(refs))
        return sha, out.getvalue()

    def refused(self, *refs):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as exit:
            before.resolve(list(refs))
        self.assertEqual(1, exit.exception.code)
        return out.getvalue()

    def shallow(self, depth):
        clone = self.root + f"-depth{depth}"
        git("clone", "-q", f"--depth={depth}", "file://" + self.root, clone)
        os.chdir(clone)

    def test_feature_merged_twice_starts_before_the_first(self):
        other = self.commit("Something else")
        first = self.commit("SHIP-24: part one (#1)")
        self.commit("SHIP-24: part two (#2)")
        sha, out = self.resolve("SHIP-24")
        self.assertEqual(other, sha)
        self.assertIn(f"Matched {first[:8]} SHIP-24: part one (#1)", out)
        self.assertIn("SHIP-24: part two (#2)", out)

    def test_feature_named_only_by_story_keys_is_found(self):
        other = self.commit("Something else")
        self.commit("SHIP-31 SHIP-32: the stories (#3)")
        self.assertEqual(other, self.resolve("SHIP-30", "SHIP-31", "SHIP-32")[0])

    def test_key_matches_whole(self):
        self.commit("SHIP-241: another Feature")
        self.commit("XSHIP-24 and SHIP-24A: not it")
        other = self.commit("Something else")
        self.commit("SHIP-24: this one")
        self.assertEqual(other, self.resolve("SHIP-24")[0])

    def test_design_only_merge_is_skipped(self):
        self.commit("design: SHIP-24 mock-ups", "design/screen.html")
        other = self.commit("Something else")
        self.commit("SHIP-24: build it")
        sha, out = self.resolve("SHIP-24")
        self.assertEqual(other, sha)
        self.assertIn("it changes nothing under src/", out)

    def test_key_in_body_counts_only_on_an_ids_line(self):
        self.commit("Tidy up\n\nThis prepares for SHIP-24.")
        other = self.commit("Something else")
        self.commit("Rituals (#4)\n\nShipLean IDs: SHIP-24\n\nWhat it does.")
        self.assertEqual(other, self.resolve("SHIP-24")[0])

    def test_pull_request_url_finds_a_squash_merge(self):
        self.commit("Ten times that (#2410)")
        self.commit("Says (#241) in the middle (#7)")
        other = self.commit("Something else")
        self.commit("Board tags (#241)")
        self.assertEqual(other, self.resolve("https://github.com/acme/app/pull/241")[0])

    def test_pull_request_url_finds_a_merge_commit(self):
        other = self.commit("Something else")
        git("checkout", "-q", "-b", "feature")
        self.commit("Work on the branch")
        git("checkout", "-q", "main")
        git("merge", "-q", "--no-ff", "-m", "Merge pull request #241 from acme/feature", "feature")
        self.assertEqual(other, self.resolve("https://github.com/acme/app/pull/241")[0])

    def test_pull_request_of_another_repository_is_ignored(self):
        git("remote", "add", "origin", "https://github.com/acme/app.git")
        self.commit("An unrelated merge here (#3)")
        other = self.commit("Something else")
        self.commit("The Feature (#9)")
        sha, out = self.resolve("https://github.com/acme/tools/pull/3", "https://github.com/acme/app/pull/9")
        self.assertEqual(other, sha)
        self.assertIn("Ignored https://github.com/acme/tools/pull/3", out)

    def test_date_and_commit_ish_still_work(self):
        old = self.commit("Old", date="2020-01-01T12:00:00")
        self.commit("New", date="2020-03-01T12:00:00")
        self.assertEqual(old, self.resolve("2020-02-01")[0])
        self.assertEqual(old, self.resolve("HEAD~1")[0])

    def test_several_refs_must_all_be_keys_or_urls(self):
        self.commit("SHIP-24: it")
        self.assertIn("must all be work item keys", self.refused("SHIP-24", "HEAD"))

    def test_nothing_matched_exits_with_the_reason(self):
        self.commit("design: SHIP-24 mock-ups", "design/screen.html")
        self.assertIn("no commit on main names SHIP-24 and changes a file under src/", self.refused("SHIP-24"))

    def test_history_too_short_exits_with_the_reason(self):
        self.commit("SHIP-24: part one (#1)")
        self.commit("Something else")
        self.commit("SHIP-24: part two (#2)")
        self.shallow(2)
        # Part two is found, but part one is cut off, so it must not answer.
        self.assertIn("git fetch --unshallow", self.refused("SHIP-24"))
        self.assertIn("git fetch --unshallow", self.refused("https://github.com/acme/app/pull/1"))
        self.assertIn("git fetch --unshallow", self.refused("2000-01-01"))

    def test_shallow_clone_answers_when_every_pull_request_is_in_it(self):
        self.commit("Older")
        other = self.commit("Something else")
        self.commit("The Feature (#9)")
        self.shallow(2)
        self.assertEqual(other, self.resolve("https://github.com/acme/app/pull/9")[0])

    def test_second_start_stops_another_commit_and_keeps_the_same_one(self):
        self.commit("SHIP-24: one Feature")
        second = self.commit("Something else")
        self.commit("SHIP-31: the next Feature")
        app = FakeApp()
        self.addCleanup(app.kill)
        self.addCleanup(setattr, before, "load_after", before.load_after)
        before.load_after = lambda: types.SimpleNamespace(start=app.start, stop=app.stop)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            before.start(["SHIP-24"])
            before.start(["SHIP-31"])
            before.start(["SHIP-31"])
        self.assertEqual([("start", self.first), ("stop",), ("start", second)], app.calls)
        self.assertIn("already running at that commit", out.getvalue())


if __name__ == "__main__":
    unittest.main()
