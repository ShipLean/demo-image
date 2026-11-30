#!/usr/bin/env bash
# Fails when a value from pins.env is written literally in the Dockerfile instead of coming in as a build arg.
# A value matches as a whole token: not preceded or followed by a letter, digit or dot (so NODE_MAJOR=24 does not
# match ubuntu:24.04). Also fails when a pin has no ARG line. --self-test proves the check catches a literal.
#
#   tests/structure-test.sh [Dockerfile] [pins.env]
#   tests/structure-test.sh --self-test
set -euo pipefail

ROOT="$(cd "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"

check() {
    local dockerfile="$1" pins="$2" failed=0 key value escaped
    while IFS='=' read -r key value; do
        [[ -z "$key" || "$key" == \#* ]] && continue
        if ! grep -qE "^ARG $key\$" "$dockerfile"; then
            echo "pin $key has no 'ARG $key' line in $dockerfile"; failed=1
        fi
        escaped="$(printf '%s' "$value" | sed 's/[][\.*^$/+?(){}|]/\\&/g')"
        if grep -nE "(^|[^A-Za-z0-9.])$escaped([^A-Za-z0-9.]|\$)" "$dockerfile" | grep -v '^[0-9]*:#' >/dev/null; then
            echo "pin $key=$value is written literally in $dockerfile:"
            grep -nE "(^|[^A-Za-z0-9.])$escaped([^A-Za-z0-9.]|\$)" "$dockerfile" | grep -v '^[0-9]*:#' | sed 's/^/    /'
            failed=1
        fi
    done < "$pins"
    return "$failed"
}

if [[ "${1:-}" == --self-test ]]; then
    tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
    pnpm="$(sed -n 's/^PNPM_VERSION=//p' "$ROOT/pins.env")"
    sed "s/pnpm@\$PNPM_VERSION/pnpm@$pnpm/" "$ROOT/Dockerfile" > "$tmp/Dockerfile"
    if cmp -s "$ROOT/Dockerfile" "$tmp/Dockerfile"; then echo "self-test could not inject a literal"; exit 1; fi
    if check "$tmp/Dockerfile" "$ROOT/pins.env" >/dev/null; then
        echo "self-test FAILED: a literal pnpm version was not caught"; exit 1
    fi
    echo "self-test: a literal pin is caught"
    exit 0
fi

check "${1:-$ROOT/Dockerfile}" "${2:-$ROOT/pins.env}"
echo "No pin is written literally in the Dockerfile."
