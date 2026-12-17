# syntax=docker/dockerfile:1
# ghcr.io/shiplean/shiplean-demo: everything a ShipLean sprint demo run needs (contract C1 of SHIP-2277).
# Every version and checksum is a build arg from pins.env (tests/run.sh and the publish workflow pass them);
# tests/structure-test.sh fails if one is written here literally.
FROM ubuntu:24.04

ARG CLAUDE_CODE_VERSION
ARG POCKET_TTS_VERSION
ARG TOKENIZERS_SPEC
ARG SOUNDFILE_VERSION
ARG PLAYWRIGHT_VERSION
ARG PYGMENTS_VERSION
ARG DOTNET_CHANNEL
ARG NODE_MAJOR
ARG PNPM_VERSION
ARG POSTGRES_MAJOR

ARG DEBIAN_FRONTEND=noninteractive
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]

# System packages: the demo toolset's, git, nss_wrapper (initdb as a uid with no passwd entry) and .NET's libraries.
# The en_US.UTF-8 locale: ShipLean's LocalHost creates its database with LC_COLLATE "en_US.UTF-8", which Postgres
# accepts only when the OS has that locale (the base image has only C/POSIX/C.UTF-8).
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates curl gnupg git xz-utils ffmpeg fonts-inter fontconfig python3 python3-venv \
      libnss-wrapper libicu74 libssl3t64 zlib1g tzdata locales \
 && sed -i 's/^# *en_US.UTF-8 UTF-8/en_US.UTF-8 UTF-8/' /etc/locale.gen \
 && locale-gen \
 && rm -rf /var/lib/apt/lists/*

# Postgres from the PGDG apt repository; no cluster is created (the entrypoint makes one as the container user).
RUN test -n "$POSTGRES_MAJOR" \
 && install -d -m 0755 /etc/apt/keyrings /etc/postgresql-common \
 && curl --proto =https -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc \
      | gpg --dearmor -o /etc/apt/keyrings/pgdg.gpg \
 && echo "deb [signed-by=/etc/apt/keyrings/pgdg.gpg] https://apt.postgresql.org/pub/repos/apt noble-pgdg main" \
      > /etc/apt/sources.list.d/pgdg.list \
 && echo "create_main_cluster = false" > /etc/postgresql-common/createcluster.conf \
 && apt-get update \
 && apt-get install -y --no-install-recommends "postgresql-$POSTGRES_MAJOR" \
 && rm -rf /var/lib/apt/lists/*

# .NET SDK from Microsoft's dotnet-install.sh, the channel from pins.env.
RUN test -n "$DOTNET_CHANNEL" \
 && curl --proto =https -fsSL -o /tmp/dotnet-install.sh https://dot.net/v1/dotnet-install.sh \
 && bash /tmp/dotnet-install.sh --channel "$DOTNET_CHANNEL" --install-dir /usr/share/dotnet --no-path \
 && ln -s /usr/share/dotnet/dotnet /usr/local/bin/dotnet \
 && rm -f /tmp/dotnet-install.sh

# Node (official tarball of the pinned major, verified against nodejs.org's SHASUMS256.txt), then pnpm through
# corepack, prepared into a world-readable COREPACK_HOME so no uid downloads it at run time.
ENV COREPACK_HOME=/opt/corepack COREPACK_ENABLE_DOWNLOAD_PROMPT=0
RUN test -n "$NODE_MAJOR" && test -n "$PNPM_VERSION" \
 && cd /tmp \
 && base="https://nodejs.org/dist/latest-v${NODE_MAJOR}.x" \
 && curl --proto =https -fsSLO "$base/SHASUMS256.txt" \
 && file="$(grep -oE "node-v${NODE_MAJOR}\.[0-9]+\.[0-9]+-linux-x64\.tar\.xz" SHASUMS256.txt | head -n1)" \
 && curl --proto =https -fsSLO "$base/$file" \
 && grep " $file\$" SHASUMS256.txt | sha256sum -c - \
 && tar -xJf "$file" -C /usr/local --strip-components=1 --no-same-owner \
      --exclude=CHANGELOG.md --exclude=LICENSE --exclude=README.md \
 && rm -f "$file" SHASUMS256.txt \
 && corepack enable --install-directory /usr/local/bin pnpm \
 && corepack prepare "pnpm@$PNPM_VERSION" --activate \
 && cd / && test "$(pnpm --version)" = "$PNPM_VERSION" \
 && chmod -R a+rX,go-w "$COREPACK_HOME"

# The demo venv with exact pins, and Chromium (with its system libraries) into the tools directory. torch comes from
# PyTorch's CPU-only index: from PyPI alone Linux gets the CUDA build and several GB of nvidia wheels.
ENV DEMO_TOOLS=/opt/demo-tools PLAYWRIGHT_BROWSERS_PATH=/opt/demo-tools/ms-playwright
RUN install -d -m 0755 "$DEMO_TOOLS" \
 && python3 -m venv "$DEMO_TOOLS/venv" \
 && "$DEMO_TOOLS/venv/bin/pip" install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu \
      "pocket-tts==$POCKET_TTS_VERSION" "tokenizers$TOKENIZERS_SPEC" "soundfile==$SOUNDFILE_VERSION" \
      "playwright==$PLAYWRIGHT_VERSION" "pygments==$PYGMENTS_VERSION" \
 && apt-get update \
 && "$DEMO_TOOLS/venv/bin/playwright" install --with-deps chromium \
 && rm -rf /var/lib/apt/lists/*

# Pocket TTS's model and the three narration voices, fetched into a Hugging Face cache in the tools directory so
# narration runs offline (HF_HUB_OFFLINE=1 below). Built-in voices need no Hugging Face login.
RUN HF_HOME="$DEMO_TOOLS/hf" "$DEMO_TOOLS/venv/bin/python" -c 'from pocket_tts import TTSModel; \
m = TTSModel.load_model(); [m.get_state_for_audio_prompt(v) for v in ("anna", "stuart_bell", "cosette")]' \
 && chmod -R a+rX,go-w "$DEMO_TOOLS/hf"

# Claude Code at the pinned version.
RUN test -n "$CLAUDE_CODE_VERSION" \
 && npm install -g --no-fund --no-audit --cache /tmp/npm-build "@anthropic-ai/claude-code@$CLAUDE_CODE_VERSION" \
 && rm -rf /tmp/npm-build

# The scripts and pins, root-owned and writable by nobody else; the mount points and HOME, mode 1777.
COPY --chmod=0644 pins.env /opt/demo-tools/pins.env
COPY --chmod=0755 scripts/demo-start-shiplean.py scripts/demo-start-shiplean-before.py /opt/demo-tools/
COPY --chmod=0755 scripts/demo-python scripts/demo-entrypoint scripts/demo-image-check /usr/local/bin/
RUN chown -R root:root /opt/demo-tools /usr/local/bin \
 && chmod -R a+rX,go-w /opt/demo-tools /usr/local/bin \
 && install -d -m 1777 /work /claude /cache /tmp/home

# Everything a process needs is static ENV, so `docker exec` sees what the entrypoint's child sees.
ENV HOME=/tmp/home \
    HF_HOME=/opt/demo-tools/hf \
    HF_HUB_OFFLINE=1 \
    SHIPLEAN_TEST_DB="Host=127.0.0.1;Port=5432;Username=postgres;Database=postgres" \
    GIT_TERMINAL_PROMPT=0 \
    CLAUDE_CONFIG_DIR=/claude \
    PNPM_STORE_DIR=/cache/pnpm-store \
    npm_config_store_dir=/cache/pnpm-store \
    pnpm_config_store_dir=/cache/pnpm-store \
    npm_config_cache=/cache/npm \
    NUGET_PACKAGES=/cache/nuget/packages \
    NUGET_HTTP_CACHE_PATH=/cache/nuget/http \
    DOTNET_CLI_TELEMETRY_OPTOUT=1 \
    DOTNET_NOLOGO=1 \
    DOTNET_SKIP_FIRST_TIME_EXPERIENCE=1 \
    DISABLE_AUTOUPDATER=1 \
    LANG=C.UTF-8

USER 1000:1000
WORKDIR /work

# The image's own check is the build's gate (Postgres is checked at test time). It runs with a throwaway HOME and
# Claude config so nothing it writes lands in the image's /tmp/home, /claude or /cache.
RUN scratch="$(mktemp -d)" \
 && HOME="$scratch" CLAUDE_CONFIG_DIR="$scratch/claude" DEMO_POSTGRES=0 demo-image-check \
 && rm -rf "$scratch"

ENTRYPOINT ["/usr/local/bin/demo-entrypoint"]
CMD ["bash"]
