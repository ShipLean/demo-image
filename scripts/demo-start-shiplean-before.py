"""Start or stop the "before" copy of ShipLean for a sprint demo: an older commit, next to the "after" copy.

Run from the root of a ShipLean checkout, through demo-python (the only launcher a relay demo turn may run):

    demo-python /opt/demo-tools/demo-start-shiplean-before.py start REF   # REF: a commit-ish, or the sprint's start date
    demo-python /opt/demo-tools/demo-start-shiplean-before.py stop

REF YYYY-MM-DD means the last commit on the base branch (origin/main, else main, else HEAD) before that date.
`start` checks that commit out as a detached git worktree in .demo-before/ (reused when it is already at that commit;
the folder is listed in .git/info/exclude), builds it and starts its LocalHost on port 5114 with the database
shiplean_demo_before, logging to localhost-before.log with its pid in localhost-before.pid in the current folder.
It prints the commit it runs and the LocalHost ready lines, and exits 0 with the app running in the background.
When that commit has no LocalHost, or does not build or start, it exits 1: narrate the before instead.
The after copy (demo-start-shiplean.py, port 5113) can run at the same time.
"""
import importlib.util
import os
import re
import subprocess
import sys

PORT = "5114"
DATABASE = "shiplean_demo_before"
LOG = "localhost-before.log"
PID = "localhost-before.pid"
WORKTREE = ".demo-before"
BASE_BRANCHES = ("origin/main", "main", "HEAD")


def load_after():
    sys.dont_write_bytecode = True   # no __pycache__ next to the scripts (the tools directory is read-only anyway)
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "demo-start-shiplean.py")
    spec = importlib.util.spec_from_file_location("demo_start_shiplean", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(*args, cwd="."):
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    return result.returncode, result.stdout.strip(), result.stderr.strip()


def cannot_run(message):
    print(f"The before copy can't run: {message}\nNarrate the before instead (the after copy is unaffected).", flush=True)
    sys.exit(1)


def resolve(ref):
    """The full sha REF names: a commit-ish, or for YYYY-MM-DD the last base-branch commit before that date."""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", ref):
        for branch in BASE_BRANCHES:
            if git("rev-parse", "--verify", "--quiet", branch + "^{commit}")[0] == 0:
                break
        rc, sha, err = git("rev-list", "-1", "--first-parent", f"--before={ref} 00:00:00", branch)
        if rc != 0 or not sha:
            cannot_run(f"no commit on {branch} before {ref}. {err}".strip())
        print(f"{ref} resolves to the last commit on {branch} before that date.", flush=True)
        return sha
    rc, sha, _ = git("rev-parse", "--verify", "--quiet", ref + "^{commit}")
    if rc != 0:
        cannot_run(f"'{ref}' is not a commit or a date (YYYY-MM-DD) in this checkout.")
    return sha


def exclude_worktree():
    rc, path, _ = git("rev-parse", "--git-path", "info/exclude")
    if rc != 0:
        return
    line = f"/{WORKTREE}/"
    try:
        with open(path) as f:
            if line in f.read().splitlines():
                return
    except OSError:
        pass
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "a") as f:
        f.write(f"\n{line}\n")


def checkout(sha):
    """A detached worktree of this checkout at sha in WORKTREE, reusing the folder (and its node_modules) when it can."""
    exclude_worktree()
    here = os.path.realpath(WORKTREE)
    if os.path.isdir(WORKTREE):
        rc, top, _ = git("rev-parse", "--show-toplevel", cwd=WORKTREE)
        if rc != 0 or os.path.realpath(top) != here:
            cannot_run(f"{WORKTREE}/ exists but is not a git worktree. Remove it, then start again.")
        if git("rev-parse", "HEAD", cwd=WORKTREE)[1] == sha:
            print(f"Reusing {WORKTREE}/ (already at that commit).", flush=True)
            return
        rc, _, err = git("checkout", "--force", "--detach", sha, cwd=WORKTREE)
        if rc != 0:
            cannot_run(f"git checkout in {WORKTREE}/ failed: {err}")
        print(f"Moved {WORKTREE}/ to that commit.", flush=True)
        return
    git("worktree", "prune")
    rc, _, err = git("worktree", "add", "--detach", WORKTREE, sha)
    if rc != 0:
        cannot_run(f"git worktree add failed: {err}")
    print(f"Created {WORKTREE}/ at that commit.", flush=True)


def running():
    try:
        number = int(open(PID).read().strip())
        os.killpg(number, 0)
        return True
    except (OSError, ValueError):
        return False


def start(ref):
    after = load_after()
    if not os.path.isdir("src/ShipLean.LocalHost"):
        print("Run this from the root of a ShipLean checkout.")
        sys.exit(2)
    if running():
        print(f"The before copy is already running ({PID}). Stop it first: demo-start-shiplean-before.py stop")
        sys.exit(1)
    sha = resolve(ref)
    print("Before copy commit: " + git("show", "-s", "--format=%h %s (%cs)", sha)[1], flush=True)
    checkout(sha)
    if not os.path.isdir(os.path.join(WORKTREE, "src/ShipLean.LocalHost")):
        cannot_run(f"commit {sha[:10]} has no src/ShipLean.LocalHost (it predates the local host).")
    try:
        # An old commit pins package versions that a security advisory published since then may flag (NU1903), and the repo
        # treats warnings as errors, so its restore fails. The before copy is a local, throwaway demo build of past code, so
        # its NuGet audit is off; the current copy keeps it.
        after.start(port=PORT, database=DATABASE, log=LOG, pid=PID, workdir=WORKTREE, build_props=("-p:NuGetAudit=false",))
    except SystemExit as e:
        if e.code not in (0, None):
            cannot_run(f"commit {sha[:10]} did not build or start (see {LOG}).")
        raise


def stop():
    load_after().stop(PID)


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "start" and len(sys.argv) == 3:
        start(sys.argv[2])
    elif command == "stop" and len(sys.argv) == 2:
        stop()
    else:
        print(__doc__)
        sys.exit(2)
