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
"$py" tools/test_presentationgate.py
"$py" tools/test_presentationhost.py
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

jobs=${REPLAY_JOBS:-$(nproc 2>/dev/null || getconf _NPROCESSORS_ONLN 2>/dev/null || echo 2)}
spawned=()

spawn() {
  local log=$1 want=$2
  shift 2
  while [ "$(jobs -pr | wc -l)" -ge "$jobs" ]; do sleep 0.2; done
  rm -f "$logs/$log.rc"
  (
    set +e
    # shellcheck disable=SC2086
    $runner "$@" </dev/null >"$logs/$log.log" 2>&1
    rc=$?
    grep -q "^$want: all passed" "$logs/$log.log" || rc=1
    echo "$rc" >"$logs/$log.rc"
  ) &
  spawned+=("$log")
}

reap() {
  local log failed=
  wait
  for log in "${spawned[@]}"; do
    cat "$logs/$log.log"
    if [ "$(cat "$logs/$log.rc" 2>/dev/null)" != 0 ]; then
      failed="$failed $log"
    fi
  done
  spawned=()
  if [ -n "$failed" ]; then
    echo "ci_replays.sh: failed:$failed" >&2
    exit 1
  fi
}

rows() {
  "$py" tools/replay_subsystems.py list "$1"
}

run block_test block_test "$bindir/block_test.exe"
for t in ref_test pathfinding_writer_test economy_writer_test features_writer_test targeting_writer_test los_radar_writer_test map_writer_test players_writer_test ai_writer_test units_writer_test weapons_writer_test orders_writer_test movement_writer_test scripts_writer_test units_hash_test request_guard_test view_block_test replay_test; do
  spawn "$t" "$t" "$bindir/$t.exe"
done
spawn presentation_host_test presentation_host_test "$bindir/presentation_host_test.exe"
while IFS=$'\t' read -r log name; do
  for file in "$rec/$name"/*.txt; do
    spawn "${log}_$(basename "$file" .txt)" replay_native_test "$bindir/replay_native_test.exe" "$file"
  done
done < <(rows native)
for i in $(seq "${REPLAY_SELF_REPEAT:-1}"); do
  while IFS=$'\t' read -r log name file; do
    spawn "${log}_$i" replay_native_test "$bindir/replay_native_test.exe" --self-test "$rec/$name/$file"
  done < <(rows self)
done
while IFS=$'\t' read -r log name expect field file; do
  spawn "$log" replay_native_test "$bindir/replay_inject_test.exe" --expect "$expect" "$field" "$rec/$name/$file"
done < <(rows inject)
while IFS=$'\t' read -r log name module; do
  for file in "$rec/$name"/*.txt; do
    spawn "${log}_$(basename "$file" .txt)" replay_native_test "$bindir/replay_native_test.exe" --wasm "$bindir/$module.wasm" "$file"
  done
done < <(rows wasm)
for i in $(seq "${REPLAY_SELF_REPEAT:-1}"); do
  while IFS=$'\t' read -r log name module file; do
    spawn "${log}_$i" replay_native_test "$bindir/replay_native_test.exe" --wasm "$bindir/$module.wasm" --self-test "$rec/$name/$file"
  done < <(rows wasm-self)
done
while IFS=$'\t' read -r log name variant expect field file; do
  spawn "$log" replay_native_test "$bindir/replay_native_test.exe" --wasm "$bindir/$variant.wasm" --expect "$expect" "$field" "$rec/$name/$file"
done < <(rows wasm-inject)
reap
cp tests/wasm/fixtures/mission_pointer_fields.wasm "$bindir/"
run replay_wasm_pointer_fields replay_native_test "$bindir/replay_native_test.exe" --wasm "$bindir/mission_pointer_fields.wasm" --no-budgets tests/wasm/fixtures/mission_pointer_fields.txt
# a recording without its class change must not replay: the replayed module holds the old class
sed '/^  m PathOrder#1 PlainOrderFx#1$/d' "$rec/orders/orders-air.txt" > "$logs/orders-air-without-class-change.txt"
if $runner "$bindir/replay_native_test.exe" "$logs/orders-air-without-class-change.txt" >/dev/null 2>&1; then
  echo "ci_replays.sh: orders-air replays without its class change line" >&2
  exit 1
fi
# a moved unit of a group command must not replay: the payload depends on the position of every unit of the group
"$py" - "$rec/orders/orders-air.txt" "$logs/orders-air-moved-unit.txt" <<'PY'
import sys
lines = open(sys.argv[1]).read().split("\n")
calls = [i for i, l in enumerate(lines) if l.startswith("call ")]
start = calls[262]
assert lines[start].endswith(" ExpandGroupCommand")
at = next(i for i in range(start, calls[263]) if lines[i].startswith("  r Unit#5.posX "))
lines[at] = lines[at].rsplit(" ", 1)[0] + " " + str(int(lines[at].rsplit(" ", 1)[1]) + 65536)
open(sys.argv[2], "w").write("\n".join(lines))
PY
if $runner "$bindir/replay_native_test.exe" "$logs/orders-air-moved-unit.txt" >/dev/null 2>&1; then
  echo "ci_replays.sh: orders-air replays with a moved unit of its group command" >&2
  exit 1
fi
cp tests/wasm/fixtures/features_load_pointers.wasm "$bindir/"
run replay_wasm_load_pointers replay_native_test "$bindir/replay_native_test.exe" --wasm "$bindir/features_load_pointers.wasm" --no-budgets tests/wasm/fixtures/features_model_pointer.txt tests/wasm/fixtures/features_smoke_cursor.txt
mkdir -p "$logs/load-slot-game-dir"
cp tests/wasm/fixtures/weapons_alloc_array.wasm tests/wasm/fixtures/weapons_alloc_array_wrong.wasm "$bindir/"
run replay_wasm_load_slot replay_native_test "$bindir/replay_native_test.exe" --game-dir "$logs/load-slot-game-dir" --wasm "$bindir/weapons_alloc_array.wasm" --no-budgets tests/wasm/fixtures/weapons_alloc_array.txt
run replay_wasm_load_slot_wrong replay_native_test "$bindir/replay_native_test.exe" --game-dir "$logs/load-slot-game-dir" --wasm "$bindir/weapons_alloc_array_wrong.wasm" --no-budgets --expect 0 Game.projectileCount tests/wasm/fixtures/weapons_alloc_array.txt
cp tests/wasm/fixtures/weapons_load_file_alloc.wasm "$bindir/"
run replay_wasm_load_file_alloc replay_native_test "$bindir/replay_native_test.exe" --game-dir "$logs/load-slot-game-dir" --wasm "$bindir/weapons_load_file_alloc.wasm" --no-budgets tests/wasm/fixtures/weapons_load_file_alloc.txt
cp tests/wasm/fixtures/weapons_load_cache.wasm tests/wasm/fixtures/weapons_load_cache_wrong.wasm "$bindir/"
run replay_wasm_load_cache replay_native_test "$bindir/replay_native_test.exe" --game-dir "$logs/load-slot-game-dir" --wasm "$bindir/weapons_load_cache.wasm" --no-budgets tests/wasm/fixtures/weapons_load_cache.txt
run replay_wasm_load_cache_wrong replay_native_test "$bindir/replay_native_test.exe" --game-dir "$logs/load-slot-game-dir" --wasm "$bindir/weapons_load_cache_wrong.wasm" --no-budgets --expect 0 "cache debris" tests/wasm/fixtures/weapons_load_cache.txt
run replay_load_cache replay_native_test "$bindir/replay_native_test.exe" tests/wasm/fixtures/weapons_load_cache.txt
mkdir -p "$logs/own-layout-game-dir/scripts"
cp tests/wasm/fixtures/scripts_own_layout.script "$logs/own-layout-game-dir/scripts/FIX.COB"
cp tests/wasm/fixtures/scripts_own_layout.wasm tests/wasm/fixtures/weapons_own_tables.wasm "$bindir/"
run replay_wasm_own_layout_load replay_native_test "$bindir/replay_native_test.exe" --game-dir "$logs/own-layout-game-dir" --wasm "$bindir/scripts_own_layout.wasm" --no-budgets tests/wasm/fixtures/scripts_own_layout_load.txt
run replay_wasm_own_layout_tick replay_native_test "$bindir/replay_native_test.exe" --game-dir "$logs/own-layout-game-dir" --wasm "$bindir/scripts_own_layout.wasm" --no-budgets tests/wasm/fixtures/scripts_own_layout.txt
run replay_wasm_own_tables replay_native_test "$bindir/replay_native_test.exe" --game-dir "$logs/load-slot-game-dir" --wasm "$bindir/weapons_own_tables.wasm" --no-budgets tests/wasm/fixtures/weapons_own_tables.txt
fixtures=tests/wasm/fixtures
own="$logs/own-layout-variants"
mkdir -p "$own"
cp "$fixtures/scripts_own_layout_wrong.wasm" "$bindir/"
sed 's/checksum 543$/checksum 544/' "$fixtures/scripts_own_layout.txt" > "$own/wrong-checksum.txt"
sed 's/^  w UnitDef#1.data UnitDef#1$/  w UnitDef#1.data null/' "$fixtures/scripts_own_layout_load.txt" > "$own/null-holder.txt"
sed 's/^  w WeaponLoad#1.explosionSeq FrameTable#57$/  w WeaponLoad#1.explosionSeq FrameTable#58/' "$fixtures/weapons_own_tables.txt" > "$own/shared-table.txt"
sed 's/^  w WeaponLoad#2.splash FrameTable#57$/  w WeaponLoad#2.splash FrameTable#21/' "$fixtures/weapons_own_tables.txt" > "$own/split-table.txt"
sed 's/^  w WeaponFire#2.fire weaponFire\[3\]$/  w WeaponFire#2.fire weaponFire[2]/' "$fixtures/weapons_own_tables.txt" > "$own/other-code-word.txt"
replay_own() {
  local log=$1 module=$2 call=$3 field=$4 file=$5
  run "$log" replay_native_test "$bindir/replay_native_test.exe" --game-dir "$logs/own-layout-game-dir" --wasm "$bindir/$module.wasm" --no-budgets --expect "$call" "$field" "$file"
}
replay_own replay_wasm_own_layout_wrong_checksum scripts_own_layout 0 CobScript#1.checksum "$own/wrong-checksum.txt"
replay_own replay_wasm_own_layout_null_holder scripts_own_layout 0 UnitDef#1.data "$own/null-holder.txt"
replay_own replay_wasm_own_layout_other_image scripts_own_layout_wrong 1 UnitDef#2.data "$fixtures/scripts_own_layout_load.txt"
replay_own replay_wasm_own_tables_shared weapons_own_tables 0 WeaponLoad#1.explosionSeq "$own/shared-table.txt"
replay_own replay_wasm_own_tables_split weapons_own_tables 0 WeaponLoad#2.splash "$own/split-table.txt"
replay_own replay_wasm_own_tables_code_word weapons_own_tables 0 WeaponFire#2.fire "$own/other-code-word.txt"
cp "$fixtures/features_own_gaf.wasm" "$fixtures/features_own_gaf_static.wasm" "$bindir/"
sed 's/^  w Feature#1.anims Gaf#2$/  w Feature#1.anims Gaf#1/' "$fixtures/features_own_gaf.txt" > "$own/shared-gaf.txt"
sed 's/^  w Feature#0.anims Gaf#1$/  w Feature#0.anims null/' "$fixtures/features_own_gaf.txt" > "$own/no-gaf.txt"
run replay_wasm_own_gaf replay_native_test "$bindir/replay_native_test.exe" --game-dir "$logs/load-slot-game-dir" --wasm "$bindir/features_own_gaf.wasm" --no-budgets "$fixtures/features_own_gaf.txt"
replay_own replay_wasm_own_gaf_shared features_own_gaf 1 Feature#1.anims "$own/shared-gaf.txt"
replay_own replay_wasm_own_gaf_none features_own_gaf 0 Feature#0.anims "$own/no-gaf.txt"
replay_own replay_wasm_own_gaf_static features_own_gaf_static 0 Feature#0.anims "$fixtures/features_own_gaf.txt"
cp "$fixtures/features_own_model.wasm" "$fixtures/features_own_model_static.wasm" "$bindir/"
sed 's/^  w Feature#1.object Object3do#2$/  w Feature#1.object Object3do#1/' "$fixtures/features_own_model.txt" > "$own/shared-model.txt"
sed 's/^  w Feature#0.object Object3do#1$/  w Feature#0.object null/' "$fixtures/features_own_model.txt" > "$own/no-model.txt"
sed 's/^  i scripts.ObjectStateSize Object3do#2 = 88$/  i scripts.ObjectStateSize Object3do#1 = 88/' "$fixtures/features_own_model.txt" > "$own/other-model.txt"
run replay_wasm_own_model replay_native_test "$bindir/replay_native_test.exe" --game-dir "$logs/load-slot-game-dir" --wasm "$bindir/features_own_model.wasm" --no-budgets "$fixtures/features_own_model.txt"
replay_own replay_wasm_own_model_shared features_own_model 1 Feature#1.object "$own/shared-model.txt"
replay_own replay_wasm_own_model_none features_own_model 0 Feature#0.object "$own/no-model.txt"
replay_own replay_wasm_own_model_import features_own_model 2 "import 0 scripts.ObjectStateSize" "$own/other-model.txt"
replay_own replay_wasm_own_model_static features_own_model_static 0 Feature#0.object "$fixtures/features_own_model.txt"
cp "$fixtures/features_own_anim.wasm" "$fixtures/features_own_anim_other.wasm" "$fixtures/features_own_anim_static.wasm" "$bindir/"
sed 's/^  i services.StepGafSequence Feature#0.anim = 1$/  i services.StepGafSequence Feature#0.anim = 0/' "$fixtures/features_own_anim.txt" > "$own/step-result.txt"
run replay_wasm_own_anim replay_native_test "$bindir/replay_native_test.exe" --game-dir "$logs/load-slot-game-dir" --wasm "$bindir/features_own_anim.wasm" --no-budgets "$fixtures/features_own_anim.txt"
replay_own replay_wasm_own_anim_frames features_own_anim_other 1 "import 0 services.InitGafSequence" "$fixtures/features_own_anim.txt"
replay_own replay_wasm_own_anim_result features_own_anim 1 "import 1 services.StepGafSequence" "$own/step-result.txt"
replay_own replay_wasm_own_anim_static features_own_anim_static 0 Feature#0.seq "$fixtures/features_own_anim.txt"
cp "$fixtures/los_radar_load_calls.wasm" "$fixtures/los_radar_load_calls_wrong.wasm" "$fixtures/los_radar_tick_publish.wasm" "$bindir/"
sed 's/x:4400000064000000b80b0000/x:4400000065000000b80b0000/' "$fixtures/los_radar_load_calls.txt" > "$own/other-wind-limits.txt"
sed 's/\(x:4400000064000000b80b0000\) 12/\1/' "$fixtures/los_radar_load_calls.txt" > "$own/no-size-wind-limits.txt"
run replay_wasm_load_calls replay_native_test "$bindir/replay_native_test.exe" --game-dir "$logs/load-slot-game-dir" --wasm "$bindir/los_radar_load_calls.wasm" --no-budgets "$fixtures/los_radar_load_calls.txt"
run replay_wasm_load_calls_missing replay_native_test "$bindir/replay_native_test.exe" --game-dir "$logs/load-slot-game-dir" --wasm "$bindir/los_radar_load_calls_wrong.wasm" --no-budgets --expect 0 "import 5 features.StampFeatureMetal" "$fixtures/los_radar_load_calls.txt"
run replay_wasm_load_calls_publish replay_native_test "$bindir/replay_native_test.exe" --game-dir "$logs/load-slot-game-dir" --wasm "$bindir/los_radar_load_calls.wasm" --no-budgets --expect 0 "import 0 services.Emit" "$own/other-wind-limits.txt"
run replay_wasm_tick_publish replay_native_test "$bindir/replay_native_test.exe" --game-dir "$logs/load-slot-game-dir" --wasm "$bindir/los_radar_tick_publish.wasm" --no-budgets --expect 0 "import 0 services.Emit" "$fixtures/los_radar_tick_publish.txt"
run replay_wasm_load_calls_no_size replay_native_test "$bindir/replay_native_test.exe" --game-dir "$logs/load-slot-game-dir" --wasm "$bindir/los_radar_load_calls.wasm" --no-budgets --expect 0 "import 0 services.Emit" "$own/no-size-wind-limits.txt"
cp tests/wasm/fixtures/features_place_mission.wasm "$bindir/"
run replay_wasm_place_mission replay_native_test "$bindir/replay_native_test.exe" --game-dir "$logs/load-slot-game-dir" --wasm "$bindir/features_place_mission.wasm" --no-budgets tests/wasm/fixtures/features_place_mission.txt
cp "$fixtures/los_radar_name_slot.wasm" "$bindir/"
run replay_wasm_name_slot replay_native_test "$bindir/replay_native_test.exe" --game-dir "$logs/load-slot-game-dir" --wasm "$bindir/los_radar_name_slot.wasm" --no-budgets "$fixtures/los_radar_name_slot.txt"
cp "$fixtures/los_radar_place_delivery.wasm" "$bindir/"
sed 's/Emit (32,2,1,5,/Emit (32,3,1,5,/' "$fixtures/los_radar_place_delivery.txt" > "$own/other-place.txt"
sed 's/^  w Cell#7.metal 223$/  w Cell#7.metal 4/' "$fixtures/los_radar_place_delivery.txt" > "$own/split-stamp.txt"
sed 's/^  w Cell#7.feature 65534$/  w Cell#7.feature 65535/' "$fixtures/los_radar_place_delivery.txt" > "$own/one-cell-place.txt"
run replay_wasm_place_delivery replay_native_test "$bindir/replay_native_test.exe" --game-dir "$logs/load-slot-game-dir" --wasm "$bindir/los_radar_place_delivery.wasm" --no-budgets "$fixtures/los_radar_place_delivery.txt"
run replay_wasm_place_delivery_payload replay_native_test "$bindir/replay_native_test.exe" --game-dir "$logs/load-slot-game-dir" --wasm "$bindir/los_radar_place_delivery.wasm" --no-budgets --expect 0 "import 1 services.Emit" "$own/other-place.txt"
run replay_wasm_place_delivery_stamp replay_native_test "$bindir/replay_native_test.exe" --game-dir "$logs/load-slot-game-dir" --wasm "$bindir/los_radar_place_delivery.wasm" --no-budgets --expect 0 Cell#6.metal "$own/split-stamp.txt"
run replay_wasm_place_delivery_footprint replay_native_test "$bindir/replay_native_test.exe" --game-dir "$logs/load-slot-game-dir" --wasm "$bindir/los_radar_place_delivery.wasm" --no-budgets --expect 0 Cell#7.metal "$own/one-cell-place.txt"
cp "$fixtures/los_radar_place_delivery_height.wasm" "$bindir/"
run replay_wasm_place_delivery_height replay_native_test "$bindir/replay_native_test.exe" --game-dir "$logs/load-slot-game-dir" --wasm "$bindir/los_radar_place_delivery_height.wasm" --no-budgets --expect 0 Cell#6.height "$fixtures/los_radar_place_delivery.txt"
cp tests/wasm/fixtures/orders_self_publish.wasm "$bindir/"
run replay_wasm_self_publish replay_native_test "$bindir/replay_native_test.exe" --wasm "$bindir/orders_self_publish.wasm" --no-budgets tests/wasm/fixtures/orders_self_publish.txt
cp tests/wasm/fixtures/orders_nested_refused.wasm "$bindir/"
# shellcheck disable=SC2086
$runner "$bindir/replay_native_test.exe" --wasm "$bindir/orders_nested_refused.wasm" --no-budgets tests/wasm/fixtures/orders_nested_refused.txt </dev/null | tee "$logs/replay_wasm_nested_refused.log" || true
grep -q "slot Apply: called past the cap of [0-9]* module calls on the stack" "$logs/replay_wasm_nested_refused.log"
cp tests/wasm/fixtures/units_nesting.wasm tests/wasm/fixtures/players_nesting.wasm "$bindir/"
# shellcheck disable=SC2086
$runner "$bindir/replay_native_test.exe" --nesting "$bindir" </dev/null | tee "$logs/replay_wasm_nesting.log"
grep -q "^PASS: a call past the cap is refused" "$logs/replay_wasm_nesting.log"
if grep -q "^FAIL" "$logs/replay_wasm_nesting.log"; then
  exit 1
fi
cp tests/wasm/fixtures/units_pass_deliver.wasm "$bindir/"
run replay_wasm_pass_deliver replay_native_test "$bindir/replay_native_test.exe" --wasm "$bindir/units_pass_deliver.wasm" --no-budgets tests/wasm/fixtures/units_pass_deliver.txt
cp tests/wasm/fixtures/units_pass_nested_refused.wasm "$bindir/"
# shellcheck disable=SC2086
$runner "$bindir/replay_native_test.exe" --wasm "$bindir/units_pass_nested_refused.wasm" --no-budgets tests/wasm/fixtures/units_pass_nested_refused.txt </dev/null | tee "$logs/replay_wasm_pass_nested_refused.log" || true
grep -q "slot Apply: called past the cap of [0-9]* module calls on the stack" "$logs/replay_wasm_pass_nested_refused.log"
