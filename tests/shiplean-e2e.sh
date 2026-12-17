#!/usr/bin/env bash
# End-to-end test of the demo image for the job it exists for: a real seeded ShipLean LocalHost, started the way a
# relay demo turn starts it (contract C2's mount layout), a short clip with narration made from it, and a second run
# that restores its packages from the /cache mount. Needs network (GitHub, npm, NuGet) and takes many minutes, so it is
# a manual step, not part of publish.yml.
#
#   tests/shiplean-e2e.sh <image> [scratch-dir]
#
# Run A: `docker run -i ... sh -s` with every step in one script, a fresh checkout and an empty /cache.
# Run B: `docker run -d ... sleep infinity`, then each step through `docker exec` (the handover recipe), on a second
#        fresh checkout with the same /cache, so it must restore pnpm and NuGet packages from the cache.
# Prints PASS/FAIL per named check; exit 1 when any fails. The scratch dir is kept for inspection.
set -uo pipefail

IMAGE="${1:?usage: tests/shiplean-e2e.sh <image> [scratch-dir]}"
SCRATCH="${2:-$(mktemp -d "${TMPDIR:-/tmp}/shiplean-e2e.XXXXXX")}"
SCRATCH="$(mkdir -p "$SCRATCH" && cd "$SCRATCH" && pwd)"
BASE="$SCRATCH/base"
CACHE="$SCRATCH/cache"
MEMORY_LIMIT=$((8 * 1024 * 1024 * 1024))
BEFORE_REF="$(date -u -d '7 days ago' +%F)"
FAILED=0
NAME_B="shiplean-e2e-$$"
trap 'docker rm -f "$NAME_B" >/dev/null 2>&1' EXIT

result() { if [[ "$2" == 0 ]]; then echo "PASS $1${3:+ ($3)}"; else echo "FAIL $1${3:+: $3}"; FAILED=1; fi; }
opts() { # $1 = checkout: the relay's flags and mounts (C2), checkout and clone .git at their host paths
    echo --init --user 1000:1000 --cap-drop ALL --security-opt no-new-privileges --shm-size 1g --memory 8g \
        --pids-limit 4096 -v "$1:$1" -v "$BASE/.git:$BASE/.git" -v "$CACHE:/cache" -w "$1"
}

# The steps of one demo run, each a shell snippet run in the checkout. Markers (RC_*, GIT_OK, STREAMS, MEMPEAK) are
# what the checks read.
STEPS=(
'start=$(date +%s); demo-python /opt/demo-tools/demo-start-shiplean.py start; echo "RC_START=$? SECONDS_START=$(( $(date +%s) - start ))"; cp localhost.log e2e-start.log'
"demo-python /opt/demo-tools/demo-start-shiplean-before.py start $BEFORE_REF; echo \"RC_BEFORE=\$?\""
'git status --short >/dev/null && git rev-parse HEAD >/dev/null && git worktree list && echo GIT_OK'
'demo-python - <<"EOF"
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page(viewport={"width": 1280, "height": 720})
    page.goto("http://127.0.0.1:5113", wait_until="networkidle")
    page.screenshot(path="e2e-shot.png")
    b.close()
print("screenshot ok")
EOF'
'demo-python - <<"EOF"
import os, soundfile
d = os.environ["DEMO_TOOLS"]
os.environ.setdefault("HF_HOME", d + "/hf")
os.environ.setdefault("HF_HUB_OFFLINE", "1")
from pocket_tts import TTSModel
m = TTSModel.load_model()
audio = m.generate_audio(m.get_state_for_audio_prompt("anna"), "This is ShipLean running inside the demo image.")
soundfile.write("e2e-narration.wav", audio.numpy(), m.sample_rate)
print("narration ok")
EOF'
'ffmpeg -y -v error -loop 1 -i e2e-shot.png -i e2e-narration.wav -vf "scale=trunc(iw/2)*2:trunc(ih/2)*2" -c:v libx264 -tune stillimage -pix_fmt yuv420p -c:a aac -shortest clip.mp4 && echo "STREAMS=$(ffprobe -v error -show_entries stream=codec_type,codec_name -of csv=p=0 clip.mp4 | tr "\n" " ")"'
'demo-python /opt/demo-tools/demo-start-shiplean-before.py stop; demo-python /opt/demo-tools/demo-start-shiplean.py stop'
'echo "MEMPEAK=$(cat /sys/fs/cgroup/memory.peak)"'
)

checkout() { # $1 = name: a detached worktree of the base clone, as the relay makes it
    git -C "$BASE" worktree add -q --detach "../$1" origin/main && echo "$SCRATCH/$1"
}

checks() { # $1 = run label, $2 = log
    local log="$2" rc_before peak streams
    result "localhost_ready[$1]" "$(grep -q '^RC_START=0 ' "$log" && grep -q '^SHIPLEAN_LOCAL_URL=' "$log"; echo $?)"
    rc_before="$(sed -n 's/^RC_BEFORE=//p' "$log")"
    # 0 = the before copy runs; 1 = the documented "no LocalHost or does not build" exit. Anything else is a crash.
    result "before_copy_handled[$1]" "$([[ "$rc_before" == 0 || "$rc_before" == 1 ]]; echo $?)" "exit ${rc_before:-none}"
    streams="$(sed -n 's/^STREAMS=//p' "$log")"
    result "clip_has_video_and_audio[$1]" "$([[ "$streams" == *h264,video* && "$streams" == *aac,audio* ]]; echo $?)" "$streams"
    result "git_worktree_works_in_container[$1]" "$(grep -q '^GIT_OK$' "$log"; echo $?)"
    peak="$(sed -n 's/^MEMPEAK=//p' "$log")"
    result "memory_peak[$1]" "$([[ -n "$peak" && "$peak" -lt $((MEMORY_LIMIT * 9 / 10)) ]]; echo $?)" \
        "memory.peak=${peak:-unknown} bytes = $(( ${peak:-0} / 1024 / 1024 )) MiB of 8192 MiB"
    echo "info [$1] start took $(sed -n 's/^RC_START=[0-9]* SECONDS_START=//p' "$log") s"
}

echo "== scratch $SCRATCH, image $IMAGE, before ref $BEFORE_REF"
mkdir -p "$CACHE"
[[ -d "$BASE/.git" ]] || git clone -q https://github.com/ShipLean/ShipLean "$BASE" || { echo "FAIL clone"; exit 1; }

# Run A: one docker run, the steps as one script on stdin.
A="$(checkout SHIP-demo-test)" || { echo "FAIL worktree A"; exit 1; }
echo "== run A (docker run -i, empty cache) in $A"
# shellcheck disable=SC2046
printf '%s\n' "${STEPS[@]}" | docker run --rm -i $(opts "$A") "$IMAGE" sh -s >"$SCRATCH/run-a.log" 2>&1
tail -n 5 "$SCRATCH/run-a.log"
checks A "$SCRATCH/run-a.log"

# Run B: docker run -d, then each step through docker exec, on a fresh checkout with the same /cache.
find "$CACHE/nuget/packages" -mindepth 2 -maxdepth 2 2>/dev/null | sort >"$SCRATCH/nuget-before.txt"
B="$(checkout SHIP-demo-test2)" || { echo "FAIL worktree B"; exit 1; }
echo "== run B (docker run -d + docker exec, same cache) in $B"
# shellcheck disable=SC2046
docker run -d --name "$NAME_B" $(opts "$B") "$IMAGE" sleep infinity >/dev/null
for _ in $(seq 60); do
    docker exec "$NAME_B" sh -c '"/usr/lib/postgresql/$(sed -n "s/^POSTGRES_MAJOR=//p" /opt/demo-tools/pins.env)/bin/pg_isready" -q -h 127.0.0.1 -U postgres -d postgres' && break
    sleep 1
done
exec_ok=0
for step in "${STEPS[@]}"; do
    docker exec -w "$B" "$NAME_B" sh -c "$step" >>"$SCRATCH/run-b.log" 2>&1 || exec_ok=1
done
docker rm -f "$NAME_B" >/dev/null 2>&1
tail -n 5 "$SCRATCH/run-b.log"
result exec_path_works "$( (( exec_ok == 0 )) && grep -q '^RC_START=0 ' "$SCRATCH/run-b.log"; echo $?)"
checks B "$SCRATCH/run-b.log"

find "$CACHE/nuget/packages" -mindepth 2 -maxdepth 2 2>/dev/null | sort >"$SCRATCH/nuget-after.txt"
new_nuget="$(comm -13 "$SCRATCH/nuget-before.txt" "$SCRATCH/nuget-after.txt" | wc -l)"
pnpm_downloaded="$(grep -o 'downloaded [0-9]*' "$B/e2e-start.log" | tail -n 1 | grep -o '[0-9]*')"
result second_run_uses_cache "$([[ "$pnpm_downloaded" == 0 && "$new_nuget" == 0 && -s "$SCRATCH/nuget-before.txt" ]]; echo $?)" \
    "pnpm downloaded ${pnpm_downloaded:-unknown}, new NuGet packages $new_nuget of $(wc -l <"$SCRATCH/nuget-before.txt")"

others="$(find "$A" "$B" "$CACHE" "$BASE/.git" ! -uid 1000 2>/dev/null | head -n 5)"
result files_owned_by_1000 "$([[ -z "$others" ]]; echo $?)" "$others"

# The brief's literal scan (ghp_, github_pat_, sk-ant-, _authToken) also hits package docs that only mention them (a
# pnpm store holds whole packages: napi-postinstall's CHANGELOG says "_authToken"), so it is printed for information and
# the check fails on credential-shaped values and credential files instead.
mentions="$(grep -rIl -E '(ghp_|github_pat_|sk-ant-|_authToken)' "$CACHE" 2>/dev/null | wc -l)"
echo "info files in the cache that mention a token prefix: $mentions"
creds="$( { grep -rIl -E 'ghp_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{22,}|sk-ant-[A-Za-z0-9_-]{20,}|_authToken[[:space:]]*=[[:space:]]*[^[:space:]$]' "$CACHE"
    find "$CACHE" -iname .npmrc -o -iname nuget.config -o -iname .credentials.json; } 2>/dev/null | head -n 5)"
result cache_has_no_credentials "$([[ -z "$creds" ]]; echo $?)" "$creds"

exit "$FAILED"
