#!/usr/bin/env bash
set -euo pipefail

if [[ "$(uname -s)" != "Darwin" ]]; then
    printf 'This script requires macOS and Xcode command-line tools.\n' >&2
    exit 1
fi

for tool in lipo codesign; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        printf 'Required tool not found: %s\n' "$tool" >&2
        exit 1
    fi
done

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DIST_DIR="${DIST_DIR:-$ROOT/dist}"
ARM64_BINARY="${RTOP_ARM64_BINARY:-$DIST_DIR/arm64/rtop}"
X86_64_BINARY="${RTOP_X86_64_BINARY:-$DIST_DIR/x86_64/rtop}"
OUTPUT="${RTOP_UNIVERSAL_OUTPUT:-$DIST_DIR/rtop-universal}"
SIGNING_IDENTITY="${RTOP_CODESIGN_IDENTITY:--}"

for binary in "$ARM64_BINARY" "$X86_64_BINARY"; do
    if [[ ! -x "$binary" ]]; then
        printf 'Expected executable architecture build at: %s\n' "$binary" >&2
        exit 1
    fi
done

if [[ "$OUTPUT" == "$ARM64_BINARY" || "$OUTPUT" == "$X86_64_BINARY" ]]; then
    printf 'Universal output must not overwrite an input binary.\n' >&2
    exit 1
fi

ARM64_ARCHS="$(lipo -archs "$ARM64_BINARY")"
X86_64_ARCHS="$(lipo -archs "$X86_64_BINARY")"
if [[ "$ARM64_ARCHS" != "arm64" ]]; then
    printf 'Expected an arm64-only input, found: %s\n' "$ARM64_ARCHS" >&2
    exit 1
fi
if [[ "$X86_64_ARCHS" != "x86_64" ]]; then
    printf 'Expected an x86_64-only input, found: %s\n' "$X86_64_ARCHS" >&2
    exit 1
fi

mkdir -p "$(dirname "$OUTPUT")"
lipo -create "$ARM64_BINARY" "$X86_64_BINARY" -output "$OUTPUT"
UNIVERSAL_ARCHS="$(lipo -archs "$OUTPUT")"
if [[ "$UNIVERSAL_ARCHS" != "arm64 x86_64" \
    && "$UNIVERSAL_ARCHS" != "x86_64 arm64" ]]; then
    printf 'Unexpected universal architectures: %s\n' "$UNIVERSAL_ARCHS" >&2
    exit 1
fi

if [[ "$SIGNING_IDENTITY" == "-" ]]; then
    codesign --force --sign - "$OUTPUT"
    printf 'Applied an ad-hoc signature.\n'
else
    codesign --force --options runtime --timestamp --sign "$SIGNING_IDENTITY" "$OUTPUT"
    printf 'Applied a certificate signature.\n'
fi

codesign --verify --strict --verbose=2 "$OUTPUT"
printf 'Signature verification passed; notarization was not performed.\n'
lipo -info "$OUTPUT"
