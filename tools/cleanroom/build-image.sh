#!/bin/sh
set -eu
here=$(cd "$(dirname "$0")" && pwd)
out=${1:?usage: build-image.sh OUTPUT-DIR}
smolvm=${SMOLVM:-$HOME/.local/bin/smolvm}
name=cleanroom-build-$$
mkdir -p "$out"
"$smolvm" machine create --net --name "$name" -s "$here/Smolfile"
trap '"$smolvm" machine delete --name "$name" --force >/dev/null 2>&1 || true' EXIT
"$smolvm" machine start --name "$name"
"$smolvm" machine exec --name "$name" -- mkdir -p /etc/claude-code
"$smolvm" machine cp "$here/managed-settings.json" "$name:/etc/claude-code/managed-settings.json"
versions=$("$smolvm" machine exec --name "$name" -- sh -c 'rustc --version && cargo --version && cargo fmt --version && cargo clippy --version && wasm-ld --version && wasm-tools --version && clang --version | head -n 1 && llvm-ar --version | sed -n 2p && wasm-opt --version && cmake --version | head -n 1 && echo ninja $(ninja --version) && claude --version')
printf '%s\n' "$versions"
case $versions in "rustc 1.100.1 "*) ;; *) echo "build-image.sh: rustc is not 1.100.1" >&2; exit 1 ;; esac
printf '%s\n' "$versions" | grep -qE 'clang version 22\.1\.8( |$)' || { echo "build-image.sh: clang is not 22.1.8" >&2; exit 1; }
printf '%s\n' "$versions" | grep -qE '^wasm-opt version 133( |$)' || { echo "build-image.sh: wasm-opt is not 133" >&2; exit 1; }
"$smolvm" machine stop --name "$name"
"$smolvm" pack create --from-vm "$name" -o "$out/cleanroom"
