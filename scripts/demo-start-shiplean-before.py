"""Start or stop the "before" copy of ShipLean for a sprint demo: an older commit, next to the "after" copy.

Run from the root of a ShipLean checkout, through demo-python (the only launcher a relay demo turn may run):

    demo-python /opt/demo-tools/demo-start-shiplean-before.py start REF [REF ...]
    demo-python /opt/demo-tools/demo-start-shiplean-before.py stop

To start the app as it was just before one Feature was merged, give the work item keys (SHIP-2838) of the Feature
and its stories, and the full URLs of its pull requests (never #241, which a shell reads as a comment). Together
they must name one Feature. The script reads the first-parent history of the base branch (origin/main, else main,
else HEAD), takes the oldest commit that names one of them and changes a file under src/, and starts the commit
just before it. A key counts only in the commit's subject or on a "ShipLean IDs:" line of its message. A pull
request URL matches "(#241)" at the end of the subject, or "Merge pull request #241". It prints each merge it
matched and the commit it runs. It uses git only, with no network.

One REF alone may also be a commit-ish, or a date YYYY-MM-DD: the last commit on the base branch before that date.

`start` checks the commit out as a detached git worktree in .demo-before/ (reused when it can be; the folder is
listed in .git/info/exclude), builds it and starts its LocalHost on port 5114 with the database
shiplean_demo_before, logging to localhost-before.log with its pid in localhost-before.pid in the current folder.
It prints the LocalHost ready lines and exits 0 with the app running in the background. A before copy that is
running at another commit is stopped first. At the same commit it is left running.
It exits 1 with the reason when nothing matches, when the clone's history is too short to tell (run
git fetch --unshallow), or when that commit has no LocalHost or does not build or start: narrate the before instead.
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
KEY = re.compile(r"[A-Z][A-Z0-9]*-\d+")
PR_URL = re.compile(r"https?://[^/]+/([^/]+/[^/]+)/pull/(\d+)(?:[/?#].*)?")
IDS_LINE = re.compile(r"^[ \t]*ShipLean IDs:(.*)$", re.MULTILINE | re.IGNORECASE)


def load_after():
    sys.dont_write_bytecode = True   # no __pycache__ next to the scripts (the tools directory is read-only anyway)
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "demo-start-shiplean.py")
    spec = importlib.util.spec_from_file_location("demo_start_shiplean", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(*args, cwd="."):
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, encoding="utf-8", errors="replace")
    return result.returncode, result.stdout.strip(), result.stderr.strip()


def cannot_run(message):
    print(f"The before copy can't run: {message}\nNarrate the before instead (the after copy is unaffected).", flush=True)
    sys.exit(1)


def base_branch():
    for branch in BASE_BRANCHES:
        if git("rev-parse", "--verify", "--quiet", branch + "^{commit}")[0] == 0:
            return branch
    cannot_run("this checkout has no commits.")


def is_shallow():
    return git("rev-parse", "--is-shallow-repository")[1] == "true"


def shallow_boundary():
    """The commits a shallow clone's history was cut at: git shows them without parents."""
    if not is_shallow():
        return set()
    with open(git("rev-parse", "--git-path", "shallow")[1]) as f:
        return set(f.read().split())


def resolve(refs):
    """The full sha to run: just before the Feature the keys and pull request URLs name, or the one commit-ish or date."""
    if all(KEY.fullmatch(ref) or PR_URL.fullmatch(ref) for ref in refs):
        return before_feature(refs)
    if len(refs) > 1:
        cannot_run("several REFs must all be work item keys (SHIP-123) or full pull request URLs.")
    return resolve_commit(refs[0])


def resolve_commit(ref):
    """The full sha REF names: a commit-ish, or for YYYY-MM-DD the last base-branch commit before that date."""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", ref):
        branch = base_branch()
        rc, sha, err = git("rev-list", "-1", "--first-parent", f"--before={ref} 00:00:00", branch)
        if rc != 0 or not sha:
            if is_shallow():
                cannot_run(f"this clone's history is too short to tell what {branch} was before {ref}. "
                           "Run git fetch --unshallow, then start again.")
            cannot_run(f"no commit on {branch} before {ref}. {err}".strip())
        print(f"{ref} resolves to the last commit on {branch} before that date.", flush=True)
        return sha
    rc, sha, _ = git("rev-parse", "--verify", "--quiet", ref + "^{commit}")
    if rc != 0:
        cannot_run(f"'{ref}' is not a commit, a date (YYYY-MM-DD), a work item key or a pull request URL "
                   "in this checkout.")
    return sha


def pull_numbers(refs):
    """The pull request number each URL names. A URL of another repository than origin's is left out: its number
    would match an unrelated merge here."""
    origin = re.search(r"(?:://[^/]+/|@[^/:]+:)([^/]+/[^/]+?)(?:\.git)?/?$", git("config", "remote.origin.url")[1])
    numbers = {}
    for ref in refs:
        url = PR_URL.fullmatch(ref)
        if not url:
            continue
        if origin and url[1].lower() != origin[1].lower():
            print(f"Ignored {ref}: this checkout is of {origin[1]}.", flush=True)
            continue
        numbers[ref] = url[2]
    return numbers


def named(subject, body, keys, numbers):
    """The REFs a commit names."""
    text = "\n".join([subject, *IDS_LINE.findall(body)])
    found = {key for key in keys if re.search(rf"(?<![A-Za-z0-9]){key}(?![A-Za-z0-9])", text)}
    for url, number in numbers.items():
        if re.search(rf"\(#{number}\)$|^Merge pull request #{number}(?!\d)", subject):
            found.add(url)
    return found


def before_feature(refs):
    """The first parent of the oldest first-parent commit on the base branch that names a REF and changes src/."""
    keys = [ref for ref in refs if KEY.fullmatch(ref)]
    numbers = pull_numbers(refs)
    branch = base_branch()
    rc, log, err = git("log", "-z", "--first-parent", "--reverse", "--format=%H%n%P%n%s%n%b", branch)
    if rc != 0:
        cannot_run(f"git log {branch} failed: {err}")
    commits = [(record.split("\n", 3) + ["", ""])[:4] for record in log.split("\0") if record]
    matches, found = [], set()
    for sha, parents, subject, body in commits:
        names = named(subject, body, keys, numbers)
        if not names:
            continue
        found |= names
        parent = parents.split()[0] if parents else None
        # A commit where the history starts has nothing to compare with: it counts, and is handled below.
        if parent and not git("diff-tree", "-r", "--name-only", parent, sha, "--", "src")[1]:
            print(f"Skipped {sha[:8]} {subject}: it changes nothing under src/.", flush=True)
            continue
        matches.append((sha, parent, subject))
    # A pull request merges once, so when every URL is found nothing older can be missing. A key can be in any number
    # of merges, so an older one may be in the history that a shallow clone does not have.
    certain = not keys and found == set(numbers) and bool(matches) and matches[0][1] is not None
    if commits[0][0] in shallow_boundary() and not certain:
        cannot_run(f"this clone's history is too short to tell where {', '.join(refs)} began. "
                   "Run git fetch --unshallow, then start again.")
    if not matches:
        cannot_run(f"no commit on {branch} names {', '.join(refs)} and changes a file under src/.")
    for sha, _, subject in matches:
        print(f"Matched {sha[:8]} {subject}", flush=True)
    first, parent, _ = matches[0]
    if parent is None:
        cannot_run(f"{first[:8]} is the first commit on {branch}: there is nothing before it.")
    print(f"The before copy runs the commit just before {first[:8]}.", flush=True)
    return parent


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


def start(refs):
    after = load_after()
    if not os.path.isdir("src/ShipLean.LocalHost"):
        print("Run this from the root of a ShipLean checkout.")
        sys.exit(2)
    sha = resolve(refs)
    print("Before copy commit: " + git("show", "-s", "--format=%h %s (%cs)", sha)[1], flush=True)
    if running():
        if git("rev-parse", "HEAD", cwd=WORKTREE)[1] == sha:
            print(f"The before copy is already running at that commit ({PID}).", flush=True)
            return
        print("The before copy is running at another commit. Stopping it first.", flush=True)
        after.stop(PID)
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
    if command == "start" and len(sys.argv) >= 3:
        start(sys.argv[2:])
    elif command == "stop" and len(sys.argv) == 2:
        stop()
    else:
        print(__doc__)
        sys.exit(2)
