"""Start or stop a local seeded ShipLean for a sprint demo recording: the "after" copy, built from the checkout as it is.

Run from the root of a ShipLean checkout, through demo-python (the only launcher a relay demo turn may run):

    demo-python /opt/demo-tools/demo-start-shiplean.py start   # builds the client, starts LocalHost, waits until ready
    demo-python /opt/demo-tools/demo-start-shiplean.py stop

`start` prints the LocalHost ready lines (URL and sign-in) and exits 0, leaving the app running in the background.
On failure it prints the tail of localhost.log and exits 1. Needs pnpm, dotnet and Docker access for the run user.
The "before" copy (an older commit, port 5114) is demo-start-shiplean-before.py, which imports start and stop from here;
both copies can run at the same time.
"""
import os
import signal
import subprocess
import sys
import time

PORT = "5113"
DATABASE = "shiplean_demo"
LOG = "localhost.log"
PID = "localhost.pid"
READY = "SHIPLEAN_LOCAL_URL="
TIMEOUT_S = 20 * 60


def tail(path, lines=40):
    try:
        with open(path, errors="replace") as f:
            return "".join(f.readlines()[-lines:])
    except OSError:
        return ""


def run(cmd, cwd, log=LOG):
    print("$ " + " ".join(cmd), flush=True)
    with open(log, "a") as out:
        result = subprocess.run(cmd, cwd=cwd, stdout=out, stderr=subprocess.STDOUT)
    if result.returncode != 0:
        print(f"failed with exit code {result.returncode}\n" + tail(log), flush=True)
        sys.exit(1)


def start(port=PORT, database=DATABASE, log=LOG, pid=PID, workdir=".", build_props=()):
    """Builds the client in workdir and starts its LocalHost. log and pid are paths relative to the current folder.
    build_props are extra MSBuild properties for dotnet run, such as "-p:NuGetAudit=false"."""
    if not os.path.isdir(os.path.join(workdir, "src/ShipLean.LocalHost")):
        print("Run this from the root of a ShipLean checkout.")
        sys.exit(2)
    open(log, "w").close()
    client = os.path.join(workdir, "src/ShipLean.Client")
    run(["pnpm", "install", "--frozen-lockfile"], client, log)
    run(["pnpm", "run", "build"], client, log)
    out = open(log, "a")
    proc = subprocess.Popen(
        ["dotnet", "run", *build_props, "--project", "src/ShipLean.LocalHost", "--", "--port", port, "--database", database],
        cwd=workdir, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
    with open(pid, "w") as f:
        f.write(str(proc.pid))
    deadline = time.time() + TIMEOUT_S
    while time.time() < deadline:
        text = tail(log, 400)
        if READY in text:
            lines = [l for l in text.splitlines() if l.startswith(("ShipLean is running", "Sign in as", READY))]
            print("\n".join(lines), flush=True)
            return
        if proc.poll() is not None:
            print(f"LocalHost exited with code {proc.returncode} before it was ready.\n" + tail(log), flush=True)
            sys.exit(1)
        time.sleep(5)
    print("LocalHost was not ready within 20 minutes.\n" + tail(log), flush=True)
    stop(pid)
    sys.exit(1)


def stop(pid=PID):
    try:
        number = int(open(pid).read().strip())
    except (OSError, ValueError):
        print(f"Not running (no {pid}).")
        return
    try:
        os.killpg(number, signal.SIGINT)
    except ProcessLookupError:
        pass
    for _ in range(60):
        try:
            os.killpg(number, 0)
        except ProcessLookupError:
            break
        time.sleep(1)
    else:
        os.killpg(number, signal.SIGKILL)
    os.remove(pid)
    print("Stopped.")


if __name__ == "__main__":
    {"start": start, "stop": stop}.get(sys.argv[1] if len(sys.argv) > 1 else "", lambda: (print(__doc__), sys.exit(2)))()
