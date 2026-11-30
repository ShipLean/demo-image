# demo-image

ShipLean's sprint demo image, published as `ghcr.io/shiplean/shiplean-demo` (SHIP-2277). One image holds
everything a ShipLean sprint demo run needs, so making a demo is a pull, not a host set-up.

## What is in it

- The demo toolset: ffmpeg and ffprobe, a Python venv with kokoro-onnx, soundfile, playwright and pygments,
  Chromium (Playwright's) with its system libraries, the two Kokoro model files, fonts-inter, the `demo-python`
  wrapper, curl.
- Claude Code at a pinned version.
- What the demo-start scripts need to run a seeded ShipLean LocalHost: the .NET 10 SDK, Node 24, pnpm (through
  corepack, prepared at build), git and Postgres 18.
- `demo-start-shiplean.py` and `demo-start-shiplean-before.py`, copied from agent-relay `deploy/` at dba4257.

Base: Ubuntu 24.04, amd64.

## Interface (contract C1)

- **Reference:** consumers pin `ghcr.io/shiplean/shiplean-demo@sha256:<digest>`. Tags `sha-<12-char commit>` on
  every publish, `latest` from `main` only.
- **User:** any non-root `uid:gid` through `docker run --user`; no passwd entry needed. The image's default user is
  1000. Root is refused: exit 64, `shiplean-demo: refusing to run as root`.
- **Entrypoint** `/usr/local/bin/demo-entrypoint`: unless `DEMO_POSTGRES=0`, starts Postgres 18 on
  `127.0.0.1:5432` with its data in `$HOME/.pg` (log `$HOME/.pg.log`, socket in `$HOME/.pg`), waits up to 60 s
  (else exit 65 with the log tail on stderr), then `exec "$@"`. Default command `bash`. It prints nothing on stdout.
- **Paths:** `/opt/demo-tools/` (`venv/`, `ms-playwright/`, the model files, the demo-start scripts, `pins.env`),
  `/usr/local/bin/demo-python`.
- **On PATH:** `claude`, `demo-python`, `ffmpeg`, `ffprobe`, `curl`, `mkdir`, `ls`, `git`, `dotnet`, `node`, `pnpm`,
  `demo-image-check`.
- **Mount points (optional, mode 1777 in the image):** `/work` (the checkout, default working directory), `/claude`
  (Claude's config and login, `CLAUDE_CONFIG_DIR`), `/cache` (package caches).
- **Environment** (static image ENV, so `docker exec` sees it too): `HOME=/tmp/home`,
  `SHIPLEAN_TEST_DB=Host=127.0.0.1;Port=5432;Username=postgres;Database=postgres`, `CLAUDE_CONFIG_DIR=/claude`,
  `DEMO_TOOLS=/opt/demo-tools`, `PLAYWRIGHT_BROWSERS_PATH=/opt/demo-tools/ms-playwright`, `COREPACK_HOME=/opt/corepack`,
  the cache variables below, `GIT_TERMINAL_PROMPT=0`, `DISABLE_AUTOUPDATER=1`, the .NET opt-outs, `LANG=C.UTF-8`.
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

Until the GHCR package is public, `docker login ghcr.io` (a token with `read:packages`) before pulling.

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

1. Change the line in `pins.env` (for a model file, change its URL and SHA-256 together).
2. `tests/run.sh` builds the image with every pin as a `--build-arg` and runs the acceptance tests.
   `tests/structure-test.sh` fails if a pin is written literally in the Dockerfile.
3. Commit and push. The publish workflow runs on `main` when `Dockerfile`, `pins.env`, `scripts/**` or the
   workflow change, and on demand (`gh workflow run publish.yml --ref <branch>`). Its job summary has the digest to
   pin in consumers.

## Tests

`tests/run.sh` (set `DEMO_IMAGE=<ref>` to test an image without building) runs, each printing PASS or FAIL:
`check_as_1000`, `check_as_unknown_uid` (uid 4242, `--cap-drop ALL`), `refuses_root`, `stdout_clean`, `cache_env`,
`exec_sees_env` (`docker exec` into a running container, and `pnpm --version` with `--network none`) and
`pins_not_inlined`.
