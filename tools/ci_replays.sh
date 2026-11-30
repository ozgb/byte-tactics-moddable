#!/usr/bin/env bash
set -eo pipefail

bindir=${1:?usage: ci_replays.sh <bindir> [runner]}
runner=${2:-}
cd "$(dirname "$0")/.."
logs=${RUNNER_TEMP:-${TMPDIR:-/tmp}}
rec=tests/replay

py=
for candidate in python3 python; do
  if "$candidate" -c '' 2>/dev/null; then
    py=$candidate
    break
  fi
done
[ -n "$py" ] || { echo "ci_replays.sh: no python3 or python on PATH" >&2; exit 1; }
"$py" tools/replay_subsystems.py check
"$py" tools/test_renumber_orders.py

if [ "$(basename "${runner:-none}")" = wine ]; then
  "$py" tools/test_wineserver.py
  wineserver=${WINESERVER:-wineserver}
  mkdir -p "${WINEPREFIX:-$HOME/.wine}"
  if "$wineserver" -p; then
    trap '"$wineserver" -k || true; "$wineserver" -w || true' EXIT
  fi
fi

run() {
  local log=$1 want=$2
  shift 2
  # shellcheck disable=SC2086
  $runner "$@" </dev/null | tee "$logs/$log.log"
  grep -q "^$want: all passed" "$logs/$log.log"
}

rows() {
  "$py" tools/replay_subsystems.py list "$1"
}

for t in block_test ref_test pathfinding_writer_test economy_writer_test features_writer_test targeting_writer_test los_radar_writer_test map_writer_test players_writer_test ai_writer_test units_writer_test weapons_writer_test orders_writer_test movement_writer_test scripts_writer_test units_hash_test request_guard_test view_block_test replay_test; do
  run "$t" "$t" "$bindir/$t.exe"
done
while IFS=$'\t' read -r log name; do
  run "$log" replay_native_test "$bindir/replay_native_test.exe" "$rec/$name"/*.txt
done < <(rows native)
for _ in $(seq "${REPLAY_SELF_REPEAT:-1}"); do
  while IFS=$'\t' read -r log name file; do
    run "$log" replay_native_test "$bindir/replay_native_test.exe" --self-test "$rec/$name/$file"
  done < <(rows self)
done
while IFS=$'\t' read -r log name expect field file; do
  run "$log" replay_native_test "$bindir/replay_inject_test.exe" --expect "$expect" "$field" "$rec/$name/$file"
done < <(rows inject)
while IFS=$'\t' read -r log name module; do
  run "$log" replay_native_test "$bindir/replay_native_test.exe" --wasm "$bindir/$module.wasm" "$rec/$name"/*.txt
done < <(rows wasm)
for _ in $(seq "${REPLAY_SELF_REPEAT:-1}"); do
  while IFS=$'\t' read -r log name module file; do
    run "$log" replay_native_test "$bindir/replay_native_test.exe" --wasm "$bindir/$module.wasm" --self-test "$rec/$name/$file"
  done < <(rows wasm-self)
done
while IFS=$'\t' read -r log name variant expect field file; do
  run "$log" replay_native_test "$bindir/replay_native_test.exe" --wasm "$bindir/$variant.wasm" --expect "$expect" "$field" "$rec/$name/$file"
done < <(rows wasm-inject)
cp tests/wasm/fixtures/mission_pointer_fields.wasm "$bindir/"
run replay_wasm_pointer_fields replay_native_test "$bindir/replay_native_test.exe" --wasm "$bindir/mission_pointer_fields.wasm" --no-budgets tests/wasm/fixtures/mission_pointer_fields.txt
cp tests/wasm/fixtures/features_load_pointers.wasm "$bindir/"
run replay_wasm_load_pointers replay_native_test "$bindir/replay_native_test.exe" --wasm "$bindir/features_load_pointers.wasm" --no-budgets tests/wasm/fixtures/features_model_pointer.txt tests/wasm/fixtures/features_smoke_cursor.txt
cp tests/wasm/fixtures/orders_self_publish.wasm "$bindir/"
run replay_wasm_self_publish replay_native_test "$bindir/replay_native_test.exe" --wasm "$bindir/orders_self_publish.wasm" --no-budgets tests/wasm/fixtures/orders_self_publish.txt
cp tests/wasm/fixtures/orders_nested_refused.wasm "$bindir/"
# shellcheck disable=SC2086
$runner "$bindir/replay_native_test.exe" --wasm "$bindir/orders_nested_refused.wasm" --no-budgets tests/wasm/fixtures/orders_nested_refused.txt </dev/null | tee "$logs/replay_wasm_nested_refused.log" || true
grep -q "slot Apply: called inside the Apply of a publish to its own inbox" "$logs/replay_wasm_nested_refused.log"
