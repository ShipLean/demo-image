# demo-image

ShipLean's sprint demo image, published as `ghcr.io/shiplean/shiplean-demo` (SHIP-2277). One image holds
everything a ShipLean sprint demo run needs, so making a demo is a pull, not a host set-up.

## What is in it

- The demo toolset: ffmpeg and ffprobe, a Python venv with pocket-tts (CPU-only torch), soundfile, playwright and
  pygments, Chromium (Playwright's) with its system libraries, Pocket TTS's model and the narration voices `anna`,
  `stuart_bell` and `cosette` in a Hugging Face cache, fonts-inter, the `demo-python` wrapper, curl.
- Claude Code at a pinned version.
- What the demo-start scripts need to run a seeded ShipLean LocalHost: the .NET 10 SDK, Node 24, pnpm (through
  corepack, prepared at build), git and Postgres 18.
- `demo-start-shiplean.py` and `demo-start-shiplean-before.py`. agent-relay `deploy/` keeps a byte for byte copy of
  the before script.

Base: Ubuntu 24.04, amd64.

## Interface (contract C1)

- **Reference:** consumers pin `ghcr.io/shiplean/shiplean-demo@sha256:<digest>`. Tags `sha-<12-char commit>` on
  every publish, `latest` from `main` only.
- **User:** any non-root `uid:gid` through `docker run --user`; no passwd entry needed. The image's default user is
  1000. Root is refused: exit 64, `shiplean-demo: refusing to run as root`.
- **Entrypoint** `/usr/local/bin/demo-entrypoint`: unless `DEMO_POSTGRES=0`, starts Postgres 18 on
  `127.0.0.1:5432` with its data in `$HOME/.pg` (log `$HOME/.pg.log`, socket in `$HOME/.pg`), waits up to 60 s
  (else exit 65 with the log tail on stderr), then `exec "$@"`. Default command `bash`. It prints nothing on stdout.
- **Paths:** `/opt/demo-tools/` (`venv/`, `ms-playwright/`, `hf/` with the TTS model and voices as a read-only
  Hugging Face cache, the demo-start scripts, `pins.env`),
  `/usr/local/bin/demo-python`.
- **On PATH:** `claude`, `demo-python`, `ffmpeg`, `ffprobe`, `curl`, `mkdir`, `ls`, `git`, `dotnet`, `node`, `pnpm`,
  `demo-image-check`.
- **Mount points (optional, mode 1777 in the image):** `/work` (the checkout, default working directory), `/claude`
  (Claude's config and login, `CLAUDE_CONFIG_DIR`), `/cache` (package caches).
- **Environment** (static image ENV, so `docker exec` sees it too): `HOME=/tmp/home`,
  `SHIPLEAN_TEST_DB=Host=127.0.0.1;Port=5432;Username=postgres;Database=postgres`, `CLAUDE_CONFIG_DIR=/claude`,
  `DEMO_TOOLS=/opt/demo-tools`, `PLAYWRIGHT_BROWSERS_PATH=/opt/demo-tools/ms-playwright`, `COREPACK_HOME=/opt/corepack`,
  `HF_HOME=/opt/demo-tools/hf`, `HF_HUB_OFFLINE=1` (narration loads the model and voices from the image, no
  network), the cache variables below, `GIT_TERMINAL_PROMPT=0`, `DISABLE_AUTOUPDATER=1`, the .NET opt-outs, `LANG=C.UTF-8`.
- **Run with** `--init --shm-size=1g`. It works with `--cap-drop ALL --security-opt no-new-privileges`. It needs
  outbound HTTPS (Anthropic, the ShipLean upload link, package registries).

`demo-image-check` prints one line per check (`ok <name>` or `MISSING <name>: <fix>`), then `All checks passed.`
and exits 0, or exits 1.

## Running a one-off command

```sh
docker run --rm --init --shm-size=1g -v "$PWD:/work" \
  ghcr.io/shiplean/shiplean-demo@sha256:<digest> demo-python --version
```

Add `-e DEMO_POSTGRES=0` when the command needs no database (it starts faster), and `--user "$(id -u):$(id -g)"`
so files written to `/work` are yours.

The package is public: pulls need no `docker login`.

## The before copy

```sh
demo-python /opt/demo-tools/demo-start-shiplean-before.py start REF [REF ...]
demo-python /opt/demo-tools/demo-start-shiplean-before.py stop
```

It starts an older ShipLean on port 5114, next to the current one. To start the app as it was just before a Feature
was merged, give the work item keys of the Feature and its stories, and the full URLs of its pull requests. Never
write `#241`, which a shell reads as a comment. Together they must name one Feature.

The script reads the first-parent history of `origin/main` (else `main`, else `HEAD`) with git alone. It takes the
oldest commit that names one of them and changes a file under `src/`, and starts the commit just before it. A key
counts only in the commit's subject or on a `ShipLean IDs:` line. A pull request URL matches `(#241)` at the end of a
subject, or `Merge pull request #241`. It prints each merge it matched and the commit it runs.

One REF alone may also be a commit-ish, or a date `YYYY-MM-DD`, which means the last commit before that date.

A before copy that is running at another commit is stopped first. At the same commit it is left running. The script
exits 1 with the reason when nothing matches, when the clone's history is too short to tell (run
`git fetch --unshallow`), or when the old commit can't run.

## The package cache

pnpm, npm and NuGet point at `/cache`: `pnpm_config_store_dir` = `/cache/pnpm-store` (the name pnpm 12 reads; it ignores
`npm_config_*`, and `PNPM_STORE_DIR` / `npm_config_store_dir` are kept for C1 and older tools),
`npm_config_cache=/cache/npm`, `NUGET_PACKAGES=/cache/nuget/packages`, `NUGET_HTTP_CACHE_PATH=/cache/nuget/http`.
Mount a host directory owned by the run user there (`-v ~/.cache/shiplean-demo:/cache`) and a second run restores
packages from it instead of downloading them. It holds packages only, never credentials, the checkout or `HOME`.
Clear it by deleting the host directory's contents (with no container using it). Without a mount the cache lives
and dies with the container.

## Bumping a pin

Every version and checksum is in `pins.env`; the Dockerfile only reads them as build args.

1. Change the line in `pins.env`.
2. `tests/run.sh` builds the image with every pin as a `--build-arg` and runs the acceptance tests.
   `tests/structure-test.sh` fails if a pin is written literally in the Dockerfile.
3. Commit and push. The publish workflow runs on `main` when `Dockerfile`, `pins.env`, `scripts/**` or the
   workflow change, and on demand (`gh workflow run publish.yml --ref <branch>`). Its job summary has the digest to
   pin in consumers.

Node is pinned by major only (`NODE_MAJOR`): each build takes the newest `latest-v<major>.x` tarball (checksum-verified),
so two builds of the same `pins.env` can differ in Node's patch version. Pin consumers to a digest, not a tag.

A container that is restarted rather than removed reuses its `$HOME/.pg`; the entrypoint removes a stale
`postmaster.pid` from the previous life before starting Postgres.

## Tests

`tests/run.sh` (set `DEMO_IMAGE=<ref>` to test an image without building) runs, each printing PASS or FAIL:
`check_as_1000`, `check_as_unknown_uid` (uid 4242, `--cap-drop ALL`), `refuses_root`, `stdout_clean`, `cache_env`,
`exec_sees_env` (`docker exec` into a running container, and `pnpm --version` with `--network none`),
`before_resolves` (`tests/before-test.py`: which commit the before script runs, on small git repositories) and
`pins_not_inlined`.

### End-to-end: a real ShipLean LocalHost (manual)

`tests/shiplean-e2e.sh <image> [scratch-dir]` clones ShipLean, makes detached worktrees of it the way agent-relay
does (checkout and the clone's `.git` mounted at their host paths, a cache dir at `/cache`, uid 1000, `--cap-drop ALL`,
`--memory 8g`), and in the image starts the seeded LocalHost and the "before" copy, takes a Playwright screenshot,
narrates a sentence with Pocket TTS (voice `anna`) and muxes both into `clip.mp4`. Run A uses `docker run -i … sh -s`
and an empty cache; run B uses `docker run -d … sleep infinity` plus `docker exec` per step on a fresh checkout with the
same cache. Checks:
`localhost_ready`, `before_copy_handled`, `clip_has_video_and_audio`, `git_worktree_works_in_container`,
`memory_peak` (the container's cgroup `memory.peak`, fails within 10% of 8 GiB), `exec_path_works`,
`second_run_uses_cache` (pnpm reports `downloaded 0` and no new NuGet package folder appears),
`files_owned_by_1000` and `cache_has_no_credentials`. It needs network (GitHub, npm, NuGet) and takes tens of minutes,
so it is not part of `publish.yml`; run it by hand after a change to the toolchain or the entrypoint.
