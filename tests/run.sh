#!/usr/bin/env bash
# The demo image's acceptance tests (contract C1). Builds the image from this checkout with every pin from
# pins.env as a --build-arg, then runs each named step and prints PASS or FAIL. Exit 1 when any step fails.
#
#   tests/run.sh                         build shiplean-demo:test, then test it
#   DEMO_IMAGE=<ref> tests/run.sh        test an image that is already built (no build)
#   DEMO_IMAGE_TAG=<tag> tests/run.sh    build under another tag
set -uo pipefail

ROOT="$(cd "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
TAG="${DEMO_IMAGE_TAG:-shiplean-demo:test}"
RUN_OPTS=(--rm --init --shm-size=1g)
STRICT=(--cap-drop ALL --security-opt no-new-privileges)
FAILED=0
CONTAINERS=()
trap 'for c in "${CONTAINERS[@]}"; do docker rm -f "$c" >/dev/null 2>&1; done' EXIT

pin() { sed -n "s/^$1=//p" "$ROOT/pins.env"; }
result() { if [[ "$2" == 0 ]]; then echo "PASS $1"; else echo "FAIL $1${3:+: $3}"; FAILED=1; fi; }

if [[ -z "${DEMO_IMAGE:-}" ]]; then
    args=()
    while IFS= read -r line; do
        [[ -z "$line" || "$line" == \#* ]] && continue
        args+=(--build-arg "$line")
    done < "$ROOT/pins.env"
    echo "== build $TAG"
    DOCKER_BUILDKIT=1 docker build "${args[@]}" -t "$TAG" "$ROOT" || { echo "FAIL build"; exit 1; }
    DEMO_IMAGE="$TAG"
fi
IMAGE="$DEMO_IMAGE"

echo "== check_as_1000"
out="$(docker run "${RUN_OPTS[@]}" --user 1000:1000 "$IMAGE" demo-image-check 2>&1)"; rc=$?
echo "$out"; result check_as_1000 "$rc"

echo "== check_as_unknown_uid"
out="$(docker run "${RUN_OPTS[@]}" "${STRICT[@]}" --user 4242:4242 "$IMAGE" demo-image-check 2>&1)"; rc=$?
echo "$out"; result check_as_unknown_uid "$rc"

echo "== refuses_root"
err="$(docker run "${RUN_OPTS[@]}" --user 0:0 "$IMAGE" true 2>&1 >/dev/null)"; rc=$?
if [[ "$rc" == 64 && "$err" == *"shiplean-demo: refusing to run as root"* ]]; then
    result refuses_root 0
else
    result refuses_root 1 "exit $rc, stderr '$err'"
fi

echo "== stdout_clean"
out="$(docker run "${RUN_OPTS[@]}" --user 4242:4242 "$IMAGE" sh -c 'echo hi' 2>/dev/null)"; rc=$?
if [[ "$rc" == 0 && "$out" == hi ]]; then result stdout_clean 0; else result stdout_clean 1 "exit $rc, stdout '$out'"; fi

# Each cache setting is read back through the tool that uses it, not echoed: a name the pinned version ignores
# reports the tool's default instead. Only stdout is compared; npm and dotnet print unrelated warnings on stderr.
echo "== cache_env"
errfile="$(mktemp)"
out="$(docker run "${RUN_OPTS[@]}" --user 4242:4242 -e DEMO_POSTGRES=0 "$IMAGE" \
    sh -c 'pnpm config get store-dir && npm config get cache \
        && dotnet nuget locals global-packages --list && dotnet nuget locals http-cache --list' 2>"$errfile")"; rc=$?
err="$(cat "$errfile")"; rm -f "$errfile"
want=$'/cache/pnpm-store\n/cache/npm\nglobal-packages: /cache/nuget/packages\nhttp-cache: /cache/nuget/http'
if [[ "$rc" == 0 && "$out" == "$want" ]]; then
    result cache_env 0
else
    result cache_env 1 "exit $rc, got '$out', stderr '$err'"
fi

echo "== exec_sees_env"
name="shiplean-demo-test-$$"
CONTAINERS+=("$name")
rc=1
if docker run -d --name "$name" --init --shm-size=1g "${STRICT[@]}" --user 4242:4242 "$IMAGE" sleep infinity >/dev/null; then
    # The entrypoint has finished (Postgres up) once `sleep infinity` runs. Match the whole command line: the
    # entrypoint's own wait loop runs `sleep 1`.
    for _ in $(seq 1 150); do
        docker exec "$name" sh -c 'for f in /proc/[0-9]*/cmdline; do tr "\\0" " " <"$f"; echo; done 2>/dev/null | grep -qx "sleep infinity "' \
            2>/dev/null && break
        sleep 1
    done
    out="$(docker exec "$name" demo-image-check 2>&1)"; rc=$?
    echo "$out"
fi
want="$(pin PNPM_VERSION)"
offline="$(docker run "${RUN_OPTS[@]}" --network none --user 4242:4242 -e DEMO_POSTGRES=0 "$IMAGE" pnpm --version 2>&1)"; orc=$?
if [[ "$rc" == 0 && "$orc" == 0 && "$offline" == "$want" ]]; then
    result exec_sees_env 0
else
    result exec_sees_env 1 "exec check exit $rc; offline pnpm exit $orc, '$offline' (want $want)"
fi

echo "== pins_not_inlined"
out="$("$ROOT/tests/structure-test.sh" 2>&1 && "$ROOT/tests/structure-test.sh" --self-test 2>&1)"; rc=$?
echo "$out"; result pins_not_inlined "$rc"

if [[ "$FAILED" -ne 0 ]]; then echo "tests/run.sh: FAILED"; exit 1; fi
echo "tests/run.sh: all steps passed"
