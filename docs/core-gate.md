# The core gate

The core gate judges an engine core by what it does itself, before any module of the game exists: the hash of the
state, the random streams, the sim event queue, the delivery of commands, the module loader, fuel, hosting a module
against its recordings, the files service, the console lines a core reads alone, the results of the runtime, and the frames a core draws from the stored display lists and from made ones. The same gate also judges a core that plays a scenario
(the scenario mode, below), with the same command line and the same result.

The vectors are in `reference/core/` and `reference/files/` (the kit's copy of `reference/core/raster.json` lacks the held-out scenarios, "raster" below), and the runtime's in `tests/runtime/vectors/` (the kit's
`runtime/vectors/`). Each was made by the in-repo engine, and a vector the
in-repo engine can't pass is wrong.

The programs this page names (`tools/coregate.py`, `tools/displayreplay.py`, `tools/filesgate.py`, `tools/abidiff.py`, `tools/test_coregate.py`) belong to the repository and are not in the kit (the kit holds only the tools its README lists): the gate runs on the host, and a core is judged by the verdict it returns.

## Running a core

A core is one program. The gate runs it once for each vector, as

```sh
CORE GROUP CALLS OUT
```

in a directory that holds the vector's input files (the gate's inputs directory, below). `GROUP` is the name of a group
of the table below, `CALLS` is a text file of calls, one per line, and `OUT` is the file the core writes, one line for
each call in order. A file that a call names is a path relative to the current directory, with `/` as its separator.
The core exits with status 0 when it has answered every call or stopped at an error that ends the run (below). Each run
starts from nothing: no stream seeded, an empty queue, no manifest loaded, no module loaded.

The files group is the one exception: the gate runs it as the files gate runs a loader, `CORE files --game DIR CALLS OUT`
(`docs/files-gate.md`, "Running a loader").

The raster group is the other: `CORE raster --game DIR CALLS OUT`, with the retail game directory as `DIR` ("raster", below).
The `raster-made` group runs the same way, with a made game directory as `DIR` ("raster-made", below).

The play group is run once for each scenario, as `CORE play --game DIR scenarios/NAME.txt --out play/NAME`, and the core writes files
into that directory instead of an `OUT` ("The scenario mode", below).

Every group, these included, is the same program's. A core whose files service or rasteriser is a program of its own still
answers `files`, `raster` and `raster-made` itself (by calling that code, or by running that program with the same arguments): the gate runs
only CORE, and a core that refuses the group or reads `--game` as `CALLS` exits with a status other than 0, which fails every
vector of the group (`failed`, with what the core wrote to its standard error, "How a run can fail" below). To judge these
groups alone, give their names, with the game directory the raster group needs:

```sh
uv run tools/coregate.py CORE --sandbox IMAGE --module MODULE.wasm --game-dir DIR --group files --group raster --group raster-made
```

A call is its name and its arguments, separated by tab characters. A line of `OUT` is the call's name, a tab, and its
value as JSON. The gate compares parsed values, so spacing within the JSON is free, but the types must match: an integer
is written as one (`1`, not `1.0` or `true`), and `null` is not `0`. Every number in a call is decimal, and may be
negative where a signed value is meant.

**An error that ends the run.** Where the engine ends the game (a full sim event queue in a test-mode run, a loader
refusal, a trap, running out of fuel, `FatalError`) or a dump fails (`docs/trace-format.md`, section 11), the core writes the call's line with the value the group states for it, answers
no further call, and exits with status 0. The gate then compares the lines it wrote with the stored ones, so an error at
the wrong call, or a missing one, is `differs`.

## The groups

| Group | What it covers |
| --- | --- |
| `hash` | the rows of `docs/trace-format.md` (sections 3, 6 and 10), recomputed from a dump, the `tick` row among them |
| `rand` | the random streams of the game logic and the generator of `RandomInt` (`interfaces/rand_stream.h`, `interfaces/services.h`): seeding, each kind of draw, and the stream words after each |
| `events` | the sim event queue of `docs/sim-events.md`, "The queue": recording, two-record events, the ring, the overflow in test mode and when playing, and draining |
| `commands` | the delivery of the commands of a tick (`docs/commands.md`, sections 1 and 2): their order and the tick each precedes |
| `loader` | the manifest and module checks of `docs/module-abi.md`, section 5.2, and the start-up errors and traps of section 13 |
| `fuel` | the fuel of section 11: the budget set for each tick, the fuel left, and the call at which a module runs out |
| `host` | hosting a module: the recordings of `tests/replay/wind_meteors/` replayed against a wind_meteors module, as `docs/replay-format.md` states ("Replaying"), the import refusals and the full handle table of `docs/module-abi.md` sections 8.1 and 13 on fixture modules, `LoadAlloc`'s legal window and size refusals, the seal and the region's reset between matches (sections 18.4 and 18.5) on fixture modules, and the class word table of section 7.1 on fixtures of players and movement, the order of `Send`'s refusals (section 17) on fixtures of the presentation module, the world views' unit walk (sections 9.2 and 19) on a fixture of economy, and the text and frame parsers of the engine module (sections 9.3 and 19) on fixtures of wind_meteors, `FatalError`'s text, a negative `RecordSimEvent` count and the scratch area's size on fixtures of wind_meteors and pathfinding |
| `files` | the files gate (`docs/files-gate.md`), with its own groups |
| `console` | reading a console line (`docs/commands.md`, section 3) and the events of the commands of section 4.2 that need nothing but a stated match setup |
| `engine_setup` | reading and checking a scenario text, as the engine module's `Setup` slot does (`docs/module-abi.md`, section 19): accepted or refused, the line a refusal names and the local player, the plan of the setup and the load that the module's `Next` slot hands the host, and the `%f` scanner and `_ftol` conversion of the initial missions |
| `map_setup` | the map module's bucket slots on a made map: the grid, the records, the allocations in order, and the frees |
| `runtime` | the results of the runtime calls of the game logic: the entries of the runtime vectors, one call per record |
| `raster` | drawing the stored display lists (`docs/display-log.md`) with the retail game data into frames, judged by their hashes and, where they differ, the frame itself |
| `raster-made` | drawing made display lists, over a made game directory, into frames, judged as `raster` is: the cases the stored lists do not reach |
| `play` | playing a scenario of `docs/commands.md`, section 7, and writing its trace, events and, with the presentation module, the display, sound, UI, command and setup logs ("The scenario mode") |

A vector file is `reference/core/<group>.json`: `{"format", "group", "vectors"}`, where each vector is `{"name",
"calls", "results"}`: the calls, each a list of strings, and the `[call, value]` the in-repo engine wrote for each.
The input files the calls name are in `reference/core/<group>/`, and the gate copies them into the inputs directory at
the same relative paths, unpacking each `.xz` file under its name without `.xz`. It also puts there
`trace_schema.json` (the kit's `data/trace_schema.json`) and `module.wasm`, the core's wind_meteors module.

### hash

| Call | Arguments | Value |
| --- | --- | --- |
| `rows` | dump, schema | the rows the dump gives, by tick and then in the row order of `docs/trace-format.md`, section 2, whatever the order of the dump's blocks: a list of `[tick, phase, hash]`, `tick` an integer, `phase` a row name of `docs/trace-format.md`, section 2 (`units` to `meteors`, `world` and `tick`), and `hash` its 16 lowercase hex digits; `{"error": "dump"}` when the dump fails |

The dump is a `dump.txt` of a test-mode run (`docs/trace-format.md`, section 10), and the schema is the kit's
`data/trace_schema.json`, which the gate copies to `trace_schema.json`. A block is a run of consecutive lines of one
tick and one phase. A dump gives a phase row for each phase block, the `world` row after the `meteors` row, and the
`tick` row of its `tick` block, and a block that appears twice in the file gives its rows twice. Blocks of the same tick
and phase come in the order of the file. A dump fails, and the call's value is `{"error": "dump"}`, when any of its
blocks holds an order effect of a class above 5 (an `orderFx[id].class` line, section 8.11) or a mission condition of
class 0 (a `playersState.conditions.victory[k].class` or `defeat[k].class` line, section 8.17), although neither line is
hash input; each is a run the reference fails (section 11). The `pathfinder.*` lines of sections 16 and 17 are hash input
of no row (section 8.7), so a section 17 with no lines, as a pathfinder that is not the default writes it, changes no row.

The vectors named `<scenario>-<tick>` are dumps of the in-repo engine, and their rows are the ones it wrote to
`trace.txt` in the run that wrote the dump. Between them they reach:

| Vector | What it reaches |
| --- | --- |
| `edges-economy-targeting-200` | the overflow record (`rec:overflow`), `link:` pointers of the units' order lists, and the pathfinder's `node:` pointers, which sections 16 and 17 dump and no row hashes |
| `orders-attack-nomove-1` | tick 1, the only tick whose rows hash sections 29 to 31 (the unit types, the weapons and the mission), and live features |
| `orders-air-fights-700` | non-null `list2` pointers, the overflow record, `link:` pointers, and path-order effects |
| `orders-guard-attacked-300` | live projectiles, a live feature, the overflow record, `link:` pointers and path-order effects |
| `meteors-earthquake-102` | many live features (the earthquake's) and a projectile |

The others are made from the blocks of two of those dumps, and their rows are the in-repo engine's rows of the same
blocks. Each has one fault:

| Vector | What it holds | Value |
| --- | --- | --- |
| `blocks-reordered` | blocks of two ticks out of tick and of row order: tick 700's `tick` and `units` blocks (of `orders-air-fights-700`), tick 300's `meteors` and `units` (of `orders-guard-attacked-300`), tick 700's `meteors`, tick 300's `players`, then tick 300's `units` block again | tick 300's rows (its `units` row twice) and then tick 700's, in row order |
| `order-effect-class-6` | the `wind` block of `orders-guard-attacked-300` alone, with the class of `orderFx[0]` changed from 1 to 6 | `{"error": "dump"}` |
| `condition-class-0` | the `explosions` block of `orders-guard-attacked-300` alone, with the class of `playersState.conditions.defeat[0]` changed from 6 to 0 | `{"error": "dump"}` |
| `pathfinder-no-section-17` | the `meteors` and `tick` blocks of `orders-guard-attacked-300` without the lines of section 17 (`pathfinder.playerTickLoad`, `pathfinder.playerBudgetCap`, `pathfinder.budgetRefreshCounter`) | the rows of those blocks in the stored dump |

No vector reaches a `link:` value of 2^31 or more (a link into a path order, `docs/trace-format.md`): no dump of the
scenarios that was searched holds one (Known limits). No vector's dump holds a string that contains a newline byte
(0x0a), which the dump cannot carry (`docs/trace-format.md`, section 8.19), so the gate never judges one.

### rand

A stream is `main` or `load` (`RAND_STREAM_MAIN` and `RAND_STREAM_LOAD`), and `seed` names the generator of
`RandomInt`, which is not a stream of `GameRand`. A word is a stream's or the generator's 32-bit state, as an unsigned
integer.

| Call | Arguments | Value |
| --- | --- | --- |
| `srand` | stream, seed | seeds the stream: its word afterwards |
| `rand` | stream | `GameRand`: `[value, word]`, the value drawn and the stream's word afterwards; a stream given as a decimal number other than 0 and 1 is none (`docs/module-abi.md`, section 9.3, a malformed argument): `[0, null]`, and no word changes |
| `shuffle` | stream, d | one draw of a shuffle from the stream for a range of `d` (the draw of a shuffle that widens the value 15 bits at a time while the range is above 0x7fff, and returns it modulo `d`): `[value, word]` |
| `seed` | seed | seeds the generator: its word afterwards |
| `int` | range | `RandomInt(range)`: `[value, word]` (a range below 2 gives 0 and leaves the word alone) |
| `state` | none | `[main, load, seed]`: the three words |

Every vector seeds each stream and the generator before it draws from them, so the words before the first seeding are
not judged. These are the words a trace hashes as `rng.crtHoldrand` (the `main` stream) and the Park-Miller state of `rng` (the
generator); the `load` stream is in no row.

`stream-invalid` draws from the streams 2, 3 and 4294967295 between seeding and drawing from the two streams, and its
`state` shows that the three words are as seeded. `long-load` draws 400 values from the load stream, and
`load-reseed-keeps-main` reseeds the load stream between draws of the main stream, which goes on as if it had not.

### events

The queue is the one of `docs/sim-events.md`, and the radar arena and the load brackets are the engine module's
(`docs/module-abi.md`, section 19, "What each slot does" and "The load bracket"). A record is written `[kind, flags, tick,
[six arguments]]`, each an unsigned integer. A run starts in test mode, with the tick counter 0, the queue and the arena
empty, no bracket of the load open and the load region (the game manifest's `load_data`, 67108864 bytes) empty, with no
class word table in it.

| Call | Arguments | Value |
| --- | --- | --- |
| `mode` | `test` or `play` | `null`: the mode of the run. A vector gives it once, as its first call, since a run's mode never changes (`engine_host.TestMode`, section 19) |
| `absent` | `queue` or `arena` | `null`: the block has no queue (or no arena) in this run (section 19, "The queue and the arena": the head's word is 0). A vector gives it before any call that needs the queue or the arena |
| `tick` | n | `null`: the tick counter that the events recorded from now on carry |
| `record` | kind, flags, then 0 to 12 arguments | `[head, tail, dropped]` afterwards; in test mode, an event that does not fit ends the run with the value `"full"`; with no queue, `null` in play mode, and in test mode the end of the run (below) |
| `repeat` | count, kind, flags, then 0 to 12 arguments | `record` of the same event `count` times: `[head, tail, dropped]` after the last; in test mode, the one that does not fit ends the run with `"full"` |
| `counters` | none | `[head, tail, dropped, reserved]` |
| `ring` | index | the record at that index of the ring (0 to 4095) |
| `pending` | none | the pending records, oldest first, without draining them |
| `drain` | none | the records the drain hands over, oldest first; the queue is empty afterwards |
| `capture` | bytes, 0 to 2097152 | `SimCaptureAlloc` with an offset address of the core's own: `[offset, used, dropped]` afterwards, the offset it wrote and the arena's two header words; `[null, used, dropped]` when a full arena refuses it in play mode; `null` with no arena in play mode; in test mode a full arena, or none, ends the run |
| `load_begin` | kind | `null`: `LoadBegin(kind)`, an `EngineLoadKind` (0 the process-start load, 1 a match load, 2 a reload) |
| `load_end` | kind | `null`: `LoadEnd(kind)`, with the kind its `load_begin` was given |
| `load_alloc` | size | `LoadAlloc(size)`: the offset of the allocation from the region's base; outside a bracket, or when the region cannot hold it, the end of the run |

An event of seven to twelve arguments is two records, as `docs/sim-events.md`, "The record", states, and both are in
`pending`, `drain` and the ring. `flags` is the event's flags; the core sets bit 15 of the second record itself.

**The end of a run.** Besides `"full"` for a full queue, the other errors of the group end the run with `{"error":
"fatal", "message": TEXT}`, TEXT the engine module's text: `The sim event queue does not exist.`, `The sim radar arena is
full.` and `The sim radar arena does not exist.` (section 19, "What each slot does"), and `load_data: LoadAlloc outside a
load` and `load_data: the region is full` (section 13).

`record` hands the event to the queue as the engine's own code does, so the kinds that the `RecordSimEvent` service refuses
(24 and those above 35, section 9.3) are judged by the `host` group, where a module calls the service
(`record_event_kind`, `record_event_kind_24`, and `record_event_kind_zero` for kind 0, which the service takes).

| Vectors | What they judge |
| --- | --- |
| `absent-queue-test`, `absent-queue-play`, `absent-arena-test`, `absent-arena-play` | a block with no queue or no arena: in test mode the first call that needs it ends the run; in play mode `record` records and counts nothing and `capture` returns nothing, and the other one still works |
| `capture-sizes` | sizes rounded up to 8 (1, 8, 9, 0, 7, 104, 16): each offset is the `used` before the call, and a size of 0 reserves nothing |
| `capture-fill-exact-test`, `capture-full-test` | an arena filled to its last byte, a size of 0 at its end, then a size that does not fit, in test mode |
| `capture-full-play`, `capture-and-queue-play` | the same in play mode: each refusal adds 1 to the arena's `dropped`, a later size that fits is taken, and the queue's `dropped` and the arena's are apart |
| `load-outside` | `LoadAlloc` at depth 0 |
| `load-end-at-depth-0` | `LoadEnd` of kinds 0 and 2 at depth 0 leaves the depth at 0: a bracket opened after them takes `LoadAlloc`, and once its one `LoadEnd` closes it, `LoadAlloc` is outside a load again. What such a call does to the mark is not judged, since the host only closes a bracket it opened |
| `load-nesting` | brackets of the three kinds inside one another: the depth falls to 0 only when the outermost closes |
| `load-process-mark`, `load-process-nested`, `load-process-inside-match` | the mark: taken when the outermost bracket of a process-start load closes (not when a process-start bracket closes inside another), returned to when the outermost bracket of a match load opens, and never by a reload |
| `load-no-process-mark`, `load-match-inside-match` | a match load with no process-start load closed before it keeps the fill mark, and a match bracket inside another resets nothing |
| `load-full`, `load-full-unsigned` | a region filled to its last byte, then `LoadAlloc(0)` (8 bytes), and a size of 4294967295 |

`mode-switch` fills the queue in play mode, drains it and records again: the mode is given once, as in every vector.

### commands

| Call | Arguments | Value |
| --- | --- | --- |
| `deliver` | script | the lines of `commands.txt` (`docs/commands.md`, section 2) for the commands of the script, without its `bt-commands`, `units` and `end` lines, in the order the core delivers them: a list of strings |

A script is a text file whose first line is `bt-script 1`; every later line is one scripted line of a scenario, in the
order of the scenario file, as `<line> <key> <tick>` followed by what the command publishes, as a line of
`commands.txt` holds it after its tick, key and line (`<count>[ <KIND> <hex>]...`). Turning a line into events needs the
modules (the map, the orders), so the script gives them, as the in-repo engine published them in a test-mode run of the
scenario; what the group judges is the delivery: the order of section 1 (the ticks in order, and within a tick the
`spawn` lines, then the `order` lines, then the `console` lines, each group in file order), and the tick each command
precedes. The vectors' scripts are made from scenarios of `docs/commands.md`, section 7, judged ones, and the expected
lines are the `commands.txt` the in-repo engine wrote for them.

### loader and fuel

The two groups share their calls. A vector's manifest and modules are files of `reference/core/loader/` or
`reference/core/fuel/`, made from the WebAssembly text beside each module (`NAME.wat`), with the canonical-NaN pass of
`docs/module-abi.md` section 3.3 applied to every module but the loader group's `nan_raw_*` modules, which break its rule
on purpose, and the fuel pass of section 11 applied to the modules of the fuel group. The manifests have the layout of section 4.
Section 5.2's refusals of the numbers are vectors for each number a manifest has: `stack_size` (`manifest_stack_negative`,
`manifest_stack_fraction`), `fuel_budget` (`manifest_fuel_negative`, `manifest_fuel_fraction`, `manifest_fuel_text`, and
`manifest_fuel_zero`, since section 11.3's range starts at 1) and `size_budget` (`manifest_size_budget_negative`,
`manifest_size_budget_fraction`). `blocked` is accepted as a reason or as `true` (`manifest_blocked_reason`,
`manifest_blocked_true`) and refused as `false` or a number (`manifest_blocked_false`, `manifest_blocked_number`). `manifest_pages_max` accepts `memory_pages` 65536 with the block at its ceiling and
a `fuel_budget` of 2147483647, and the fuel group's `budget_max` runs a module on that budget.
`table_slots_past_range` (section 2.3: slots past `table_slots` get no table entry) loads `a`, six slots at `table_base` 0
with `table_slots` 4, and `b`, one slot at `table_base` 4, and calls `a`'s `probe` with 3, 4 and 5, which calls the table
entry of that index: entry 3 is `a`'s fourth slot (`{"result": 3}`), entry 4 is `b`'s slot (`{"result": 40}`), not `a`'s
fifth, and entry 5 is empty, a `table` trap of `a`.
`manifest_table_size_32m` (a `table_size` of 33554432, above 2^24: `manifest` and `memory` accept it, a module loads and `add` returns 42), `manifest_table_size_max` (2147483647, accepted by `manifest`, with no `memory` call, as "Large legal manifests" below says) and `manifest_table_size_over` (2147483648, a `manifest` error, since section 4.1 refuses a number above 2147483647).

| Call | Arguments | Value |
| --- | --- | --- |
| `manifest` | manifest | `null` when the manifest is accepted; otherwise an error (below) |
| `memory` | none | `null` once the memory and the table are created; otherwise an error |
| `load` | name, module | `null` when the module is loaded (section 5.1, step 4); otherwise an error |
| `tick` | none | `null`: a new tick starts, so the next slot call of each module is the first of its tick and sets its fuel (section 11.2) |
| `call` | name, export, then i32 arguments | `{"result": n}` for a call that returns an i32, `{"result": null}` for one that returns nothing; otherwise an error |
| `fuel` | name | the module's counter, as its `__fuel_get` returns it; the call sets no fuel, so before the module's first `call` it is the counter's initial value |
| `word` | address | the i32 at that address of the shared memory |

An error is `{"error": CLASS, "modules": [names]}`: its class, below, and the modules it names, by class:

- `manifest` and `layout` name none.
- `module_entry` names the entry's name when the entry has one (`manifest_no_data_base`: `["a"]`). It names none when
  the entry has no name, or when the fault is in `modules` itself (`manifest_no_name`, `manifest_no_modules`,
  `manifest_modules_missing`: `[]`). A name listed twice is named once (`manifest_duplicate`: `["a"]`).
- `window` and `window_reaches` name the module at fault (`manifest_window_memory`, `manifest_window_table`,
  `manifest_reaches_block`, `manifest_reaches_scratch`, `manifest_reaches_load_data`, `manifest_reaches_view`: `["b"]`).
- `overlap` names both modules, the earlier in the manifest first (`manifest_overlap`, `manifest_overlap_table`:
  `["a", "b"]`).
- The classes of `load` and `call` name the module loaded or called (`not_in_manifest`: `["zz"]`), except the
  interface-major refusal at `load`, a `manifest` error, which names none (`load_major_newer`).

Every error ends the run (section 13), so it is the last line. Only a module whose manifest entry has a
`fuel_budget` gets its fuel set; a `tick` before its first call is not needed for that.

| Class | Section | When |
| --- | --- | --- |
| `manifest` | 5.2, 10 | the manifest is not valid JSON or not an object (a number anywhere in it that has a fraction or an exponent, as `4096.5`, `4096.0` or `1e3`, or is above 2147483647, makes it invalid JSON: `manifest_data_base_fraction`), a required number of section 4.1 (`memory_pages`, `table_size`, `window`, `table_slots`) is missing, a value is not a non-negative integer (a negative `data_base` or `table_base` of a module entry included), `memory_pages` or `window` is 0 or `memory_pages` above 65536, `stack_size` is not a non-negative integer, `block_base` comes without `block_size`, `scratch` is not `[base, size]`, a module entry's `fuel_budget` is not an integer from 1 to 2147483647 its `size_budget` not a non-negative integer or its `blocked` neither a non-empty string nor `true`; and at `load`, a refusal of the interface majors (section 10.2: a module built against a major the manifest's does not match, with no adapter, or an adapter of section 10.2 that is refused), whose `modules` is empty |
| `layout` | 5.2 | the block, the scratch area, the load data region or the view region does not fit the memory, the scratch area passes the block base, the load data region starts below the block's ceiling or the scratch area's end, the view region starts below the block's ceiling, the scratch area's end or the load data region's end, or `block_max` is below `block_size` |
| `module_entry` | 5.2 | `modules` missing, not a list or empty, an entry that is not an object or has no name, a name listed twice, a missing `data_base` or `table_base`, `exports` or `data` present and not a list of names |
| `window` | 5.2 | a module's window does not fit the memory, or its table range does not fit the table |
| `window_reaches` | 5.2 | a window reaches the block base, the scratch base, the load data base or the view base |
| `overlap` | 5.2 | two windows overlap, or two table ranges |
| `not_in_manifest` | 5.2 | a module loaded that the manifest does not list |
| `loaded_twice` | 5.2 | a module loaded a second time |
| `no_memory` | 5.2 | a module loaded before the memory exists |
| `compile` | 5.2 | the module does not compile |
| `nan_unwrapped` | 3.3, 5.2 | the module breaks the canonical-NaN rule: an operation of section 3.3's list that is not wrapped, a vector float operation, or a relaxed SIMD operation |
| `instantiate` | 5.2 | the module does not instantiate: an import the host did not define, an import of another type, a memory or table import whose limits do not fit, or a trap in its start function (whatever the trap) |
| `export` | 5.2 | at `load`, a name of `exports` that is not a function export, or of `data` that is not an i32 global export; at `call`, an export the module does not have |
| `unreachable` | 13 | a trap at `unreachable` |
| `memory_access` | 13 | an access outside the memory |
| `divide` | 13 | an integer division by zero, an integer overflow trap, or a float-to-integer conversion of a value out of range or a NaN |
| `table` | 13 | a call through an empty table entry, one of the wrong type, or an index at or past `table_size` (`trap_table_range`: index 100 of a 16-entry table) |
| `stack` | 13 | the engine's stack overflows |
| `out_of_fuel` | 13 | the module's counter went below zero (section 11) |

Beyond the memory and the table, the host defines one import at `memory`, `fixture.mix`, of the signature
`[[int, int, int], int]`: it returns a + 10 * b + 100 * c of its arguments a, b and c, in i32 arithmetic that wraps. The
fixture modules import nothing else, except the ones that refuse to instantiate. `host_import` calls it unadapted.

**NaN.** `nan_canonical` returns and stores computed NaNs (section 3.2): f32 0/0, -1/0 (an infinity, -8388608), a NaN
with a payload plus 1 (of either sign), the square root of -1, and an f64 0/0 and -5/0 (an infinity) stored to memory
and read back as two words. Every NaN is the canonical one, 2143289344 (0x7fc00000), and 0 then 2146959360 (0x7ff80000)
for the f64. `nan_bitwise` gives NaNs with a payload to `neg`, `abs` and `copysign`, which are not arithmetic (section
3.2): f32 0x7fa00001 and 0xffc00123, and f64 0x7ff4000000000001 and 0xfff4000000000001, built from two words and stored
back. Each result keeps the payload and changes only the sign bit: `neg` of 0x7fa00001 is -6291455 (0xffa00001), `abs` of
0xffc00123 and `copysign` of it with 1.0 are 2143289635 (0x7fc00123), and the f64 results read back as 1 then -786432
(0xfff40000) or 2146697216 (0x7ff40000).

**Canonical NaNs at build time** (section 3.3). `nan.wasm`, the module of `nan_canonical`, is the canonical-NaN pass's
output, so its NaNs are canonical on any host; `nan_bitwise`'s module has no operation to wrap and loads as it is.
`nan_wrapped` loads `nan_all.wasm`, the pass's output for a module with one function for each of the 24 operations of
the list, and gives each a NaN with a payload of either sign (f32 0x7fa00001 and 0xffc00123, f64 0x7ff40000_00000001 and
0xfff80000_00000001), or a value whose result is a NaN (0/0, the square root of -1): every f32 result is 2143289344
(0x7fc00000), and every f64 result reads back as 0 then 2146959360 (0x7ff80000). An ordinary result is the hardware's:
1 + 2 is 3, the trunc of 2.5 is 2, the square root of 4 is 2. `nan_needs_no_wrap` loads `nan_free.wasm`, whose
conversions from an integer, NaN constants with payloads, loads, stores and comparison are not wrapped, and its NaN
constants keep their bits (f32 2141192193, 0x7fa00001; f64 1 then -786432, 0xfff40000). Each `nan_refused_<case>` is a
`load` refused with `{"error": "nan_unwrapped", "modules": ["a"]}`:

| Vector | Its module |
| --- | --- |
| `nan_refused_unwrapped` | one `f32.add` with no wrap |
| `nan_refused_partial` | a wrapped `f32.add` and an `f64.sqrt` with no wrap in another function |
| `nan_refused_negative`, `nan_refused_payload` | the wrap's constant is the negative NaN 0xffc00000, or the signalling NaN 0x7f800001 |
| `nan_refused_local` | `local.tee` of one local and the two `local.get` of another |
| `nan_refused_typed_select` | the wrap ends in `select` with a type (0x1c) |
| `nan_refused_split` | a `nop` between the two `local.get` |
| `nan_refused_dead` | an `f32.add` with no wrap after a `return`, in code that never runs |
| `nan_refused_vector` | an `f32x4.add`, beside an `i32x4.add`, which the rule leaves alone |
| `nan_refused_<shape>_relaxed_<op>` | one relaxed SIMD operation, the one its name gives with `_` for `.` (`nan_refused_i8x16_relaxed_swizzle` has an `i8x16.relaxed_swizzle`), on constant operands: one vector for each of the twenty of section 3.3, the eight float ones included |

`nan_vector_integer` loads `nan_vector_integer.wasm`, whose only vector code is integer (an `i32x4.add` of the constant
lanes 1, 2, 3 and 4 and four copies of the argument, then lane 3 of the sum) and which has no vector float operation:
the rule leaves its vector instructions alone, so the load gives `null`, and `lanes` of 10 gives 14 and of -5 gives -1.

**Post-MVP features before the NaN check.** The loader compiles a module with the default WebAssembly features minus atomics and threads (`docs/module-abi.md`, section 5.2), and the compile comes before the check of section 3.3. For each of fourteen features, `feature_<name>` loads a module that uses it and has no float operation, and `feature_<name>_float` loads one that also has an `f32.add` with no wrap. For `atomics` (an `i32.atomic.load`) and `threads` (a shared memory and an atomic load) both are refused at `load` with class `compile` and `["a"]`, since the compile is first. For the other twelve (`bulk_memory`, `reference_types`, `multi_value`, `sign_extension`, `saturating_conversions`, `tail_calls`, `exceptions`, `memory64`, `gc`, `multi_memory`, `extended_const` and `function_references`) the first loads (`null`) and the second is refused with class `nan_unwrapped` and `["a"]`. The modules of the second kind are `nan_raw_feature_<name>`, the rest go through the canonical-NaN pass.

The check's place in the order of step 8 below: `nan_order_compile` (a module that does not validate and has an
`f32.add` with no wrap) is `compile`; `nan_order_instantiate` (an import the host does not define), `nan_order_start`
(a start function that divides and then traps) and `nan_order_export` (no export of its entry's `exports`) are
`nan_unwrapped`; `nan_order_twice`, a wrapped module and then an unwrapped one loaded under the same name, is
`loaded_twice`.

**Export types.** A function export must have the type its entry's `slots` states (`docs/module-abi.md`, section 5.2).
`export_type_ok` loads `ok.wasm` against a `slots` table that matches it, and `add` of 2 and 3 gives 5. Each of
`export_type_params` (`add` declared with one parameter), `export_type_result` (`load` declared with no result) and
`export_type_kind` (`add` declared with an `f32` second parameter) is refused at `load` with class `export` and
`["a"]`; so are `export_type_fuel_set` (a `__fuel_set` of `(param i32)`) and `export_type_fuel_get` (a `__fuel_get` of
`(result i32)`), whose entry has no `slots`. A `v128` or a reference-typed export is refused the same way
(`export_type_v128`, `export_type_ref` as a parameter of `add`; `export_type_fuel_get_v128`, `export_type_fuel_get_ref` as the result of
`__fuel_get`). An entry with an `interface` and no `slots` is judged against the manifest's `signatures` of that interface:
`export_type_interface_ok` loads and `add` of 2 and 3 gives 5, `export_type_interface` (its `add` declared with one parameter) is refused.

**Fuel set.** `fuel_set_trap` loads a module whose entry has a `fuel_budget` and whose `__fuel_set` traps at
`unreachable`. Its first `call` sets its fuel (section 11.2) and ends with that trap, `{"error": "unreachable",
"modules": ["a"]}`: the slot does not run.

**Adapters** (section 10.2). A module built against major 1 of an interface whose manifest major is 2 loads only
through an adapter of its entry, and each refusal is a `manifest` error at `load`, with `modules` empty:

| Vector | What it judges |
| --- | --- |
| `adapter_slot` | four adapted slots of `adapt.wasm`: `f` called with two arguments reaches the module's three as `[1, 0, {"const": 7}]` (2, 3 gives 723); `g` with none gets the constant 4 and returns the constant 9; `h` returns nothing (`"void"`) though the module's returns an int; `f16`, of 15 parameters now and 16 in the module, passes the 15 reversed and the constant 100 last (1 to 15 gives 15 - 100, -85) |
| `adapter_import` | an adapted import: the module's `fixture.mix` of two parameters reaches the host's of three as `[1, {"const": 5}, 0]` (2, 3 gives 253) |
| `adapter_none` | a slot that changed with no adapter |
| `adapter_kind`, `adapter_const_kind` | an `args` entry that changes a parameter's kind (`linear` to `int`), a constant for a parameter that is not `int` |
| `adapter_index`, `adapter_index_negative` | an `args` index at or past the caller's parameter count, or negative |
| `adapter_args_length` | `args` of another length than the callee's parameters |
| `adapter_result_form`, `adapter_result_const_kind`, `adapter_result_pass_void`, `adapter_result_pass_kind`, `adapter_result_void` | a `result` that is not `"pass"`, `"void"` or `{"const": n}`; a constant for a result that is not `int`; `"pass"` when the caller's result is `void`, or of another kind; `"void"` when the caller expects a result |
| `adapter_values` | a signature of 17 parameters (the most is 16) |
| `adapter_import_undefined`, `adapter_import_signature` | an adapted import the host does not define, or defines with another signature than the manifest's |
| `major_not_number`, `major_manifest_not_number` | a module's major, or the manifest's, that is not a number |

A `block_size` without `block_base` is no block, and is not refused. `exports` and `data` may be left out of an entry: the
module is then loaded with no slots and no data words, and `call` still reaches any function the module exports, since
`call` names an export, not a slot of `exports`. A module whose entry has no `fuel_budget` gets no fuel set: `fuel` gives its
counter's initial value, 9223372036854775807, which its calls lower as they burn fuel (the fuel group's `unbudgeted`).

**Load data** (section 4.1). A `load_data` is `[base, size]`; a manifest without one has none.

| Vector | What it judges |
| --- | --- |
| `manifest_load_data_shape`, `manifest_load_data_negative` | a `load_data` that is not `[base, size]` (one number), or has a negative size: `manifest` |
| `manifest_layout_load_data_memory`, `manifest_layout_load_data_block`, `manifest_layout_load_data_scratch` | a `load_data` that does not fit the memory, starts below the block's ceiling, or starts below the scratch area's end: `layout` |
| `manifest_load_data_ok` | a `load_data` that starts at the block's ceiling: accepted (`null`) |
| `manifest_load_data_empty` | a `load_data` of size 0: `manifest`, a region with no room for a copy |
| `manifest_order_scratch_load_data` | a scratch area that does not fit the memory with a malformed `load_data`: `layout`, step 3 before step 4 |

**View** (section 4.1). A `view` is `[base, size]`; a manifest without one has none, and it needs no `load_data`.

| Vector | What it judges |
| --- | --- |
| `manifest_view_shape`, `manifest_view_negative` | a `view` that is not `[base, size]` (one number), or has a negative size: `manifest` |
| `manifest_view_empty` | a `view` of size 0: `manifest` |
| `manifest_layout_view_memory`, `manifest_layout_view_load_data`, `manifest_layout_view_block`, `manifest_layout_view_scratch` | a `view` that does not fit the memory, starts below the load data region's end, starts below the block's ceiling (no `load_data`), or starts below the scratch area's end (no block): `layout` |
| `manifest_view_ok`, `manifest_view_ok_no_load_data` | a `view` that starts at the load data region's end, and one that starts at the block's ceiling in a manifest with no `load_data`: accepted (`null`) |
| `manifest_reaches_view` | a window that reaches the base of a `view`, in a manifest with no block, scratch area or load data region: `window_reaches`, `["b"]` |
| `manifest_order_scratch_view`, `manifest_order_load_data_view` | a scratch area that does not fit the memory with a malformed `view`: `layout`, step 3 before step 5; a malformed `load_data` with a `view` that does not fit the memory: `manifest`, step 4 before step 5 |

**Which error comes first.** When a manifest holds more than one fault, the error is the first fault in this order:

1. the manifest as a whole: valid JSON (so a number with a fraction or an exponent, wherever it is, is a fault of this
   step, before any `layout` fault) and an object, then the required numbers in the order `memory_pages`, `table_size`,
   `window`, `table_slots`, then `stack_size`, then their ranges (`manifest`);
2. the block, when `block_base` is present: `block_base` and `block_size` (`manifest`), then `block_max`, then whether
   the block fits the memory (`layout`);
3. `scratch`: its form (`manifest`), then whether it fits the memory and lies below the block base (`layout`);
4. `load_data`, when present: its form, `[base, size]` of two non-negative integers with a size above 0 (`manifest`), then whether it fits the
   memory and starts at or above the block's ceiling (`block_base + block_max`) and the scratch area's end (`layout`);
5. `view`, when present: its form, `[base, size]` of two non-negative integers with a size above 0 (`manifest`), then whether it fits the
   memory and starts at or above the block's ceiling, the scratch area's end and the load data region's end (`layout`);
6. `modules` (`module_entry`), then each entry in the manifest's order, each one whole before the next: an object with
   a name, `data_base` and then `table_base` (missing: `module_entry`; negative: `manifest`), `fuel_budget` and then
   `size_budget` and then `blocked` (`manifest`), `exports` and then `data`, then a name an earlier entry has (`module_entry`);
7. once every entry is read, each module in the manifest's order: its window and table range (`window`), its window
   against the block base, then the scratch base, then the load data base, then the view base (`window_reaches`), then its overlap with each later module in
   turn, each pair checked memory first and then table before the next pair (`overlap`). So a `window` or
   `window_reaches` fault of a module comes before its overlap with a later one, and an overlap of two modules comes
   before a `window` fault of a third, later module;
8. at `load`: a module not in the manifest (`not_in_manifest`), no memory (`no_memory`), a module loaded already
   (`loaded_twice`), the interface majors (`manifest`), then `compile`, `nan_unwrapped`, `instantiate` and `export`.

A vector `pair_<a>_<b>` holds a fault of class `a` and one of class `b` in one manifest, and expects `a`, for each pair
of the classes `manifest`, `layout`, `module_entry`, `window`, `window_reaches` and `overlap` (in the pairs of `window`,
`window_reaches` and `overlap`, both faults are of the first module). The `manifest` fault of each `pair_manifest_<b>`
vector is a step 1 fault (`window` 0), so the order list above, not this sentence, decides between a `manifest` fault of
a later step and a fault of an earlier one: a `scratch` that is not `[base, size]` (step 3, `manifest`) against a block
that does not fit the memory (step 2, `layout`) gives `layout`. `manifest_entry` in a name is a `manifest` fault of an
entry (a negative `data_base` or `table_base`), which comes in step 6, after `layout`.

The gate makes no `call` or `fuel` call that names a module not loaded, and no `fuel` call on a module without
`__fuel_get`: they are not part of the call text, and a core may answer them as it likes.

### host

| Call | Arguments | Value |
| --- | --- | --- |
| `presentation` | module | runs a presentation module (section 17 of `docs/module-abi.md`) through one `Load` and one `Frame` with an empty frame input, and then, when `Frame` returns, one `Shutdown`: `null` when all three return, or the error that ends the run, which stops it before `Shutdown` (the presentation vectors, below) |
| `replay` | recording, module, a block size or none, a files directory or none, and a search steps word or none | a list with one entry for each `call` line of the recording, in order: the list of the `i` lines of the imports the module calls once the recording's import lines for that call have run out (an import that differs from the next recorded line is a mismatch instead, which the list does not show), then the `w` lines, then the closing `o` lines (`docs/replay-format.md`, "Lines"), that the core's replay of that call gives, each a string without its indentation, as `"w SimGlobals.g_meteorScheduleGap 1800"` |
| `nest` | recording, module, a depth | `replay` of a recording of the fixture `economy_nest.wasm`, with the module calling itself: once the recording's lines have run out the core answers `services.SchedPassDeliver` by calling the same slot again (`RequestGranted` with the unit 0 and the levels still to make as its second argument), `depth` times in all, each from inside the import of the call before. The value is a `replay`'s: the list of the call's lines, or the error that ends the run (the nest vectors, below) |
| `fuel` | `engine` | the engine module's counter as its `__fuel_get` returns it, read before any call of the run: 9223372036854775807, since the module's entry has no `fuel_budget` (`docs/module-abi.md`, section 11.1); an integer |

The recording, in `reference/core/host/`, is a file of `tests/replay/wind_meteors/` with what the core must produce taken
out: every `w` line and every closing `o` line (`docs/replay-format.md`, "Lines") is withheld, and the rest (the `call`
lines, the `r`, `a`, `i` and `c` lines, and each import's own `o` lines) is kept in order. The module is `module.wasm`,
except for the refusal vectors below.
The core replays the recording as `docs/replay-format.md` states: it restores each `r` line, builds the slot's arguments
from the `a` lines (an event payload as "Event arguments", "The payload in memory", states), calls the slot of its
module, answers each import from its `i` and its own `o` lines, and writes, for the call, the fields of the write set
whose value after the call differs from the last known value, and the closing lines of what the slot wrote through its
own arguments and returned. The write set's fields are the block's and those of each object the call reaches, and
the `w` lines name an object's field as the recordings do (`w Player#0.type 0`). The last known value of a field is as `docs/replay-format.md`, "Lines", defines it, with
the `w` lines the core wrote in place of the withheld ones, so a field with no known value is written. The expected values are the lines the gate withheld, which the in-repo engine writes
when it runs its own wind_meteors module on the same input, so a core passes only by running the module and reading
what it wrote: the stored lines are not in its input (`tools/test_coregate.py` checks that a core that echoes the lines
of a recording fails). A trap or running out of fuel ends the run with an error of the loader classes, and two errors
of section 13 end it with an error that also carries the text: an import's refusal, `{"error": "import", "modules":
["wind_meteors"], "message": TEXT}`, where TEXT is section 13's text from `import ` to the end of its line, and a full
handle table (section 8.1), `{"error": "glue", "modules": ["wind_meteors"], "message": "wind_meteors: the handle
table is full"}`. `FatalError` (section 13) ends it with the message itself, not a trap text: `{"error": "fatal",
"modules": ["wind_meteors"], "message": TEXT}`, where TEXT is the module's message up to its NUL, its first line
break or its 699th byte, whichever comes first.

**The block size.** The third argument of `replay`, when there is one, is the size of the block in bytes, as the scenario key
`block_bytes` gives it (`docs/scenario-format.md`): 0 or a multiple of 65536 from 33554432 to 268435456. Left out or 0, it is
33554432, the size the modules need. The core makes every block of the replay that size, writes it as the head's size
word (`docs/module-abi.md`, section 19, "The block size") and allocates only below it. An allocation the block cannot hold
(section 13, "The sim block runs out") ends the run as `FatalError` does, with section 13's text: `{"error": "fatal",
"modules": ["wind_meteors"], "message": "sim block: out of memory, the match setup's block size is too small (size S, ceiling
268435456)"}`, `S` the size word in decimal.

**The files directory.** The fourth argument of `replay`, when there is one, names a directory of the inputs whose files the
replay's files service serves as loose files, as the game serves the files of its directory (`docs/module-abi.md`, section
9.1): a path a service is given is a path below it, and the directory holds no archive. A call with a fourth argument has a
third, 0 for the default block size, and `-` for it names no directory (a call with a fifth argument has a fourth). Without
one, a replay reads no file. The repository stores a TDF file of such a
directory as `<name>.tdf.txt`, since it refuses files of the game's data formats, and the gate gives it to the core as
`<name>.tdf`: the inputs directory holds `host/tdf/gamedata/walk.tdf` where `reference/core/` holds
`host/tdf/gamedata/walk.tdf.txt`, with the same bytes.

**The search steps word.** The fifth argument of `replay`, when there is one, is the search steps word of the block's head, as
the scenario key `search_steps` gives it (`docs/scenario-format.md`; `docs/module-abi.md`, section 19, "The block's head"): a
number from 0 to 4294967295 in decimal digits, with no sign (a core refuses any other word). Left out, it is 0. The core writes it into the head of every block of the replay, where
`pathworld.SearchStepLimit` reads it (`path_search_steps`, below).

**Loads and the seal** (`docs/module-abi.md`, sections 18.4 and 18.5). A call line whose tick is `-` or 0 is a call of the
match load, which runs before tick 1: `LoadAlloc` is legal in it, and the core seals what the load allocated when it returns.
A call at a tick of 1 or more is outside a load, so `LoadAlloc` in it ends the run. A call at tick `-` or 0 that comes after a call at a tick of 1 or more
is the load of the next match: the core returns the load region to its mark, the end of the used part of the region when the
process-start load ended (in these recordings, after the class word table), drops what the earlier match allocated, runs the call
as a load call and seals again when its load returns (`docs/module-abi.md`, sections 18.4 and 18.5). When a call at a tick of 1 or more
returns, the core compares the bytes `LoadAlloc` returned, the host's copies and the class word table with what they were
at the seal, and a difference ends the run with the tick of that call. The three `load_data:` texts of section 13 that a
fixture reaches end the run as `FatalError` does, `{"error": "fatal", "modules": ["wind_meteors"], "message": TEXT}`:
`load_data: LoadAlloc outside a load`, `load_data: the region is full` and `load_data: the load data changed at tick N`.

**The refusal vectors.** Each replays a short recording of `reference/core/host/` against a fixture module beside it,
`wind_meteors_<vector>.wasm`, made from its `.wat` with the canonical-NaN pass and the fuel pass. A fixture is shaped as a wind_meteors module of
the game manifest (`wasm/modules.json`): it imports the memory, the table and the services it calls, exports the four
data words at 0x30000 to 0x3000c and the eight slots, and does in one slot what its vector judges:

| Vector | Slot and imports | Value |
| --- | --- | --- |
| `import_pointer` | `FatalError(-16)` | `import FatalError: pointer argument 0 is outside the module memory` |
| `import_pointer_last` | `BuildDataPath` with argument 3 the memory's size, the first address past it | `import BuildDataPath: pointer argument 3 is outside the module memory` |
| `import_buffer_size` | `TdfFile_LoadFile` issues handle 1, then `TdfRecord_GetFieldString` of it with `size` 0 | `import TdfRecord_GetFieldString: the buffer size is below 1` |
| `import_buffer_past` | `TdfFile_LoadFile` issues handle 1, then `TdfRecord_GetFieldString` of it with a buffer of 5 bytes 4 below the memory's end | `import TdfRecord_GetFieldString: the buffer runs past the module memory` |
| `import_string_past` | `TdfFile_LoadFile` of a path whose bytes run to the memory's last byte with no 0 | `import TdfFile_LoadFile: a string runs past the module memory` |
| `import_string_long` | `TdfFile_LoadFile` of a path of 65537 bytes before its 0 | `import TdfFile_LoadFile: a string is longer than 65536 bytes` |
| `import_path_past` | `BuildDataPath` of a buffer 4 bytes below the memory's end, from `gamedata`, `meteor` and `tdf` | `import BuildDataPath: the path runs past the module memory` |
| `import_default_past` | `TdfFile_LoadFile` issues handle 1, then `TdfRecord_GetFieldString` of it with a buffer of 4 bytes at the memory's end and a default of 5 bytes | `import TdfRecord_GetFieldString: the default runs past the module memory` |
| `import_null_handle` | `TdfRecord_GetFieldInt` of handle 0 | `import TdfRecord_GetFieldInt: null handle` |
| `import_unknown_handle` | `TdfFile_LoadFile` issues handle 1, then `TdfRecord_GetFieldInt` of handle 2 | `import TdfRecord_GetFieldInt: unknown handle 2` |
| `import_stale_handle` | the first call keeps handle 1 in a static, the second passes it back: the table was cleared when the first returned | `import TdfRecord_GetFieldInt: unknown handle 1` |
| `handles_32` | `LoadMeteorDefaults` gets a root record and 31 `TdfFile_SelectRecord` results, 32 distinct records in one call, and writes the last handle to `params.radius` | `o params.radius 32`: 32 handles fit, numbered from 1 |
| `handles_full` | as `handles_32`, with a 33rd record | `wind_meteors: the handle table is full` (class `glue`) |
| `import_string_cut` | `LoadMeteorDefaults` reads the field `Meteor` with `size` 3 into `params.weapon` | `o params.weapon "Me"`: the copy is cut to `size` - 1 bytes and a 0 (`docs/replay-format.md`, a text out with a `size`) |
| `fatal_error` | `UpdateMeteors` calls `FatalError` with the message `meteor stop` | `{"error": "fatal", "modules": ["wind_meteors"], "message": "meteor stop"}` |
| `alloc_zero` | `SimAlloc(0)` | `o params.radius 1`: the address it returns is not null (the recording's `services.SimAlloc 0` line has it) |
| `alloc_tagged_null` | `SimAllocTagged` with a null tag and a size of 8 | `o params.radius 1`: a null tag is taken like any tag, and the address is not null |
| `free_twice` | `SimAlloc(8)`, then `SimFree` of it twice | `o params.radius 7`, reached with one `services.SimFree` line: the second free of an address already returned does nothing and does not trap |
| `load_alloc_in_load`, `load_alloc_in_load_tick_0` | `InitMeteors` at tick `-` (the second vector at tick 0, with the same fixture): `LoadAlloc(24)`, a store of 77 at offset 8 of the result and a read of it back, a second `LoadAlloc(0)`, and the sum of the read and of four faults (a nonzero word at offset 16, an address that is not a multiple of 8, a second address inside the first 24 bytes, an address outside the region 269484032 to 336592895), each worth more than the read, written to `g_meteorNextStrikeTime` | `w SimGlobals.g_meteorNextStrikeTime 77` (with the `w` lines of the two other fields of the write set, at 0 and null): the bytes are zeroed, 8-byte aligned and inside the region, the store reads back, and a size of 0 gives a new address |
| `load_alloc_outside_load` | `UpdateMeteors` at tick 1 calls `LoadAlloc(8)` | `{"error": "fatal", "modules": ["wind_meteors"], "message": "load_data: LoadAlloc outside a load"}` |
| `load_alloc_full` | `InitMeteors` at tick `-` calls `LoadAlloc(2147483647)` | `{"error": "fatal", ..., "message": "load_data: the region is full"}` |
| `load_alloc_full_unsigned` | as `load_alloc_full` with `LoadAlloc(-1)`: the size is unsigned, 4294967295 | the same error |
| `load_alloc_full_after` | `InitMeteors` at tick `-` calls `LoadAlloc(62914560)`, which fits, then `LoadAlloc(8388608)`, which the rest of the 67108864 bytes cannot hold after it | the same error: the bump pointer carries over between calls |
| `load_data_written` | `InitMeteors` at tick `-` allocates 8 bytes, writes one and keeps the address; `UpdateMeteors` at ticks 1 to 4 does nothing in its first two calls and writes a byte of the allocation in its third | `{"error": "fatal", ..., "message": "load_data: the load data changed at tick 3"}`: the check follows the call of tick 3 that wrote, not tick 4's |
| `load_data_load_write` | `InitMeteors` at tick `-` allocates 8 bytes and writes one twice; `UpdateMeteors` at ticks 1 and 2 does nothing | no error: a write to what the load allocated, before the seal, is legal, and the later calls change nothing; the value is the `w` lines of the three calls |
| `load_alloc_exact` | `InitMeteors` at tick `-` calls `LoadAlloc(62914560)`, then `LoadAlloc(4194104)`, which ends exactly at the region's end: the class word table (49 entries, 196 bytes, 200 at the 8-byte boundary) and the two sizes make 67108864. The module writes 1 to `g_meteorNextStrikeTime` when the second address plus its size is 336592896, the first byte past the region | `w SimGlobals.g_meteorNextStrikeTime 1` (with the `w` lines of the two other fields of the write set): an allocation that fits to the last byte is allocated |
| `load_alloc_full_by_one` | as `load_alloc_exact` with `LoadAlloc(4194105)`, which rounds up to 4194112 and ends 8 bytes past the region | `{"error": "fatal", ..., "message": "load_data: the region is full"}`: a size is rounded up to 8 before the region is asked to hold it |
| `load_alloc_again` | the recording is `call - InitMeteors`, `call 1 UpdateMeteors`, `call - InitMeteors`, `call 1 UpdateMeteors`. `InitMeteors` allocates 24 and 40 bytes, writes a byte at offset 8 of the first and keeps both addresses; in the second call it compares them with the first call's and reads that word, and writes 77 to `g_meteorNextStrikeTime` when both addresses are the same and the word is 0, and otherwise the sum of 1000 (the first address differs), 2000 (the second differs) and 4000 (the word is not 0) | `w SimGlobals.g_meteorNextStrikeTime 77` in the third call's lines: the second match's load starts at the mark the first one started at (`docs/module-abi.md`, section 18.4), so it allocates the same addresses, in zeroed bytes |
| `load_data_written_again` | the recording is `call - InitMeteors`, `call 1 UpdateMeteors`, `call - InitMeteors`, `call 1 UpdateMeteors`, `call 2 UpdateMeteors`. `InitMeteors` allocates 8 bytes, writes the number of the load to the first and keeps the address; `UpdateMeteors` writes a byte of the allocation in its third call | `{"error": "fatal", ..., "message": "load_data: the load data changed at tick 2"}`: the second load seals again over the byte it wrote (a core that keeps the first seal ends the run at tick 1 of the second match), and the check follows the call of tick 2 that wrote |
| `record_event_kind` | `RecordSimEvent` of kind 36, a kind not of `interfaces/sim_events.h`, with no arguments | `o params.radius 7`, with no `i services.RecordSimEvent` line: the call changes nothing, so the engine never queues the event |
| `record_event_null_array` | `RecordSimEvent` of kind 1 with a null array and a count of 3 | `o params.radius 7`, with no `i services.RecordSimEvent` line: the host refuses the call before the queue reads the array |
| `capture_null_offset` | `SimCaptureAlloc(8, 0)`, with `params.radius` set to 9 before | `o params.radius 0`, with no `services.SimCaptureAlloc` line: a null offset address gives a null result |
| `slot_dpid_above` | `GetSlotDpid(11)` | `o params.radius -1`, with no `services.GetSlotDpid` line: a slot above 10 gives the answer for none |
| `find_slot_none` | `FindSlotByDpid(-1)`, with no import line in the recording | `i services.FindSlotByDpid -1`, then `o params.radius 0`: `-1` is not refused before the import, so the call leaves an import line (section 9.3), and with the recording's lines run out the replay answers it 0 |
| `gaf_frame_null_table` | `GetGafFrame(0, 0)`, with `params.radius` set to 9 before | `o params.radius 0`, with no `services.GetGafFrame` line: a null table gives a null frame |
| `gaf_init_null_animation` | `InitGafSequence` of a cursor of 458755 (index 3, 7 ticks left) with a null animation, then `params.radius` set to the cursor's first word | `o params.radius 458755`, with no `services.InitGafSequence` line: the cursor is unchanged |
| `gaf_step_null_cursor` | `StepGafSequence(0)`, with `params.radius` set to 9 before | `o params.radius 0`, with no `services.StepGafSequence` line: a null cursor gives 0 |
| `gaf_sequence_frame_null_cursor` | `GetGafSequenceFrame(0)`, with `params.radius` set to 9 before | `o params.radius 0`, with no `services.GetGafSequenceFrame` line: a null cursor gives a null frame |
| `emit_size`, `emit_past`, `emit_kind`, `emit_payload_size`, `emit_weapon` | `Emit` of a SPAWN of 3 bytes, of one that runs past the memory, of kind 81, of 40 bytes, and of weapon 256 | section 13's five `Emit` texts; a size of 3 is refused as outside an effect before its kind is read (section 9.3 gives the order of the checks) |
| `free_outside_below`, `free_outside_above`, `free_outside_memory` | `SimFree` of 65536 (in the memory, below the block), of the block's base plus its size word (the first byte past it) and of 0xFFFFFFF0 (outside the memory) | `import SimFree: the pointer is outside the sim block`: an address outside the block is refused the same way whether or not it lies in the memory |
| `realloc_outside_below`, `realloc_outside_above`, `realloc_outside_memory` | `SimRealloc` of the same three addresses | `import SimRealloc: the pointer is outside the sim block` |
| `realloc_zero` | `SimAlloc(24)`, then `SimRealloc` of it to 0, then `SimFree` of the old address; 7 when the realloc returned null | `o params.radius 7`, with the recording's two lines and no `SimFree` line of its own: a size of 0 frees the allocation and returns null, and the later free of an address already returned does nothing |
| `realloc_null_zero` | `SimRealloc(null, 0)`, 7 when the result is not null and 8-byte aligned, then `SimFree` of it | `o params.radius 7`: a null address allocates as `SimAlloc(0)` does, so the size of 0 frees nothing |
| `realloc_not_live` | `SimAlloc(24)`, `SimFree` of it, then `SimRealloc` of that address to 40; 7 when it returned null | `o params.radius 7`, with no `SimRealloc` line: a reallocation of an address that is not a live allocation returns null and leaves no import line (section 9.3) |
| `record_event_kind_zero` | `RecordSimEvent` of kind 0 with one argument, 5 | `i services.RecordSimEvent 0 0 [5] 1`, then `o params.radius 7`: kind 0 is a kind of `interfaces/sim_events.h` and is queued |
| `record_event_kind_24` | `RecordSimEvent` of kind 24 with one argument | `o params.radius 7`, with no `i services.RecordSimEvent` line: kind 24 has no event, so the call changes nothing, as for kind 36 |
| `record_event_order` | `RecordSimEvent` of kind 36 (refused) with 3 arguments that start 4 bytes below the memory's end | `import RecordSimEvent: the buffer runs past the module memory`: the buffer is checked before the kind |
| `alloc_tagged_pointer` | `SimAllocTagged` with the tag at 0xFFFFFFF0 and a size of 8 | `import SimAllocTagged: pointer argument 0 is outside the module memory`, whatever the allocation would have done |
| `block_word_default`, `block_word_min`, `block_word_64m`, `block_word_max` | writes the block head's size word (offset 0x18) to `params.radius`; the replays give no block size, 33554432, 67108864 and 268435456 | `o params.radius 33554432`, `33554432`, `67108864` and `268435456`: the word is the block size of the replay, and none gives the size the modules need |
| `alloc_past_block`, `alloc_past_block_64m` | `SimAlloc` of the size word plus 1, with no block size and with 67108864 | `{"error": "fatal", ..., "message": "sim block: out of memory, the match setup's block size is too small (size 33554432, ceiling 268435456)"}`, and `size 67108864` for the second (section 13, "The sim block runs out") |

**The class word vectors** (section 7.1 of `docs/module-abi.md`). Each replays a hand-made recording of another entry
against a fixture of that entry, `<entry>_<vector>.wasm`, shaped as above with that entry's data words and slots. The
recording's `subsystem` line names the entry, and players and movement, whose entries have no `fuel_budget`, run with the
largest budget, 2147483647. The fixture follows block offsets from the data words to an object the recording's `r` lines
make, reads a word of the object, and returns the index of the first entry of the class word table (49 entries) that
holds the same word, or -1:

| Vector | Slot, and the object | Value |
| --- | --- | --- |
| `class_word_condition` | players `Apply`: the word at 0 of `victory[0]` of `Game.list_391ed`, a `VictoryKillAllMobileUnits` | `o result 35`, that class's entry, after the `w` lines of every field of the write set the call reaches, none of which it changed |
| `class_word_condition_base` | as `class_word_condition`, the word at 12, the class's `UnitScanVisitor` base | `o result 36`, the entry of that base of the class |
| `class_word_goal` | movement `HasNetState`: the word at 0 of `obj` of the argument's `motion`, a `LiteGoal` | `o result 18`, that class's entry |

**The weapons vectors** (section 7.2 and section 13 of `docs/module-abi.md`). Each replays a recording of one call line,
`call 1 UpdateProjectiles` of `subsystem weapons 4.0`, with no other line, against a fixture `weapons_<vector>.wasm` shaped
as the weapons entry of the game manifest. The slot makes one import call with an argument outside the memory, 0xFFFFFFF0,
and an in-memory address, 360704, for any other pointer; the value is the refusal, `{"error": "import", "modules":
["weapons"], "message": TEXT}`, so a host that runs the slot before it checks the arguments fails:

| Vector | Call | TEXT |
| --- | --- | --- |
| `weapon_fire_origin`, `weapon_fire_aim` | `network.SendWeaponFire` with the origin (argument 3), then the aim (argument 4), outside the memory | `import network.SendWeaponFire: pointer argument 3 is outside the module memory`, and `4` for the second |
| `weapon_fire_at_origin`, `weapon_fire_at_aim` | `network.SendWeaponFireAt` the same, arguments 1 and 2 | `import network.SendWeaponFireAt: pointer argument 1 is outside the module memory`, and `2` for the second |
| `script_call_by_name_text` | `network.SendScriptCallByName` with the text (argument 1) outside the memory | `import network.SendScriptCallByName: pointer argument 1 is outside the module memory` |
| `emit_kind_80_other` | `Emit` of a SPAWN (kind 80) of 36 bytes at 360704 from the weapons entry | `import Emit: the kind is not in the module's publishes table`: only wind_meteors publishes kind 80 (`wasm/modules.json`), so another module's SPAWN is refused before any check of its payload |

**The allocator vectors** (section 13 of `docs/module-abi.md`, the `SimAlloc`, `SimAllocTagged`, `SimFree` and
`SimRealloc` rows). Each replays a recording of `call 1 UpdatePlayerHead` of `subsystem players 5.5` against a fixture
`players_<vector>.wasm`, shaped as the players entry and run with the largest budget, 2147483647. The slot checks what it
was given and returns 7 when every check holds, or 1000 plus the sum of the failures: 1 an address that is not 8-byte
aligned, 2 bytes that are not zero, 4 bytes that the call should have kept and did not, 8 a null address, 16 a
`SimRealloc` that does not return null, 32 bytes of a live allocation that changed. The value is the call's lines, ending
`w region null` and `o result 7`. Where the recording holds no import lines, the value lists the `i` lines too, with
every block named `alloc#?`: no line names the blocks, so the value is the same wherever the allocator places them,
and a reallocation may move or stay (section 13 lets it).

| Vector | Calls | Checks |
| --- | --- | --- |
| `realloc_grow` | `SimAlloc(24)`, written with a pattern, then `SimRealloc` to 1040 | the result is aligned, its first 24 bytes are the pattern and the other 1016 are zero |
| `realloc_shrink_grow` | `SimAlloc(1040)`, written with a pattern, `SimRealloc` to 24, then to 1040 | each result is aligned, the first 24 bytes are kept through both, and the 1016 past them are zero after the grow |
| `alloc_tagged_size` | `SimAllocTagged` with the tag `tag` and a size of 1040, then all 1040 bytes written and freed | the address is aligned and all 1040 bytes are zero: the size is the one the call asks for |
| `alloc_dirty_again` | `SimAlloc(1040)`, every byte written 255, `SimFree`, then `SimAlloc(1040)` again | the second address is aligned and zeroed, though the block may give the freed bytes back |
| `free_not_returned` | `SimAlloc(2048)` as A and `SimAlloc(64)` as B; B's 64 bytes and the 8 before them copied into A at 512, then `SimRealloc` to 32 and `SimFree` of A plus 520, an aligned address inside A that no call returned; then `SimFree` of A and B and a new `SimAlloc(64)` | the reallocation returns null, A and B are unchanged after both calls, and the new allocation is aligned and zeroed: liveness is a fact about calls, not about the bytes of a block |
| `free_chunk_reused` | `SimAlloc(112904)` for a table, then 28226 calls of `SimAlloc(1040)`, every second one freed, then 131072 calls of `SimAlloc(32)`, each written | every address is aligned and zeroed, and the run never ends with the out-of-memory text: the 32-byte allocations need more than the block's untouched space and fit in the freed blocks |

The recording of `free_chunk_reused` (`free_chunk_reused.txt.xz`, unpacked by the gate) writes its 173412 import lines
with no names (`i services.SimAlloc 1040`, `i services.SimFree alloc#?`), since a replay names at most 8192 blocks of a kind
(`docs/replay-format.md`).

**The world view vectors** (`docs/module-abi.md`, sections 9.2 and 19). Once a call's recorded import lines have run out,
the core answers a world view import itself, as it answers a service: every call of `econworld` but `Emit`, and every call
of `pathworld` but three, `BeginSearch` and `EndSearch` (with `Emit`, the three the host keeps, section 9.2) and `MoveClass`
(which no vector judges, section 19, "What no vector judges": the in-repo core gives 0 for it and is no oracle for it), from the block as the world view's header states (`interfaces/economy.h`, `interfaces/pathfinding.h`), and the value lists the `i` line of each such import
with its arguments; a call with no argument is its name alone (`i econworld.Tick`). A unit is named by its slot in either
world view (`Unit#3`), and a movement class of `pathworld` by its number (`MovementClass#2`, record 2 of
`g_movementClasses`), wherever the block holds them: in a recording `pathworld`'s units and classes are block offsets
(`docs/replay-format.md`), which the allocator's placement decides, so the value names them as `econworld`'s units are
named. A recording's `r` lines may set any field of the replay schema, not only the fields of the slot's read and object
sets: a world view reads fields that no economy or pathfinding slot's sets hold, as `Player.unitsBegin`, `Unit.flags`,
`Game.difficulty` and `PassMap#2.cells`.

The walk vectors replay `call 0 Init`, which gives the module its world view, and `call 1 RequestGranted` of `subsystem
economy 5.0` against `economy_walk.wasm`, shaped as the economy entry. Its `RequestGranted(unit, player)` walks the player's
unit slots from `FirstUnit` to `LastUnit` with `NextUnit`, calling `UnitInfo` on each, then calls `UnitInfo` on `NextUnit`
of the last slot, and returns the slots it visited, plus 100 for each unit in play, plus 10000 when the slot after the last
holds a unit in play. Player 0's slots are `Unit#1` to `Unit#3`, so the `i` lines of each value show the walk's answers by
the slots they name, ending with `Unit#4`, the slot after the last:

| Vector | Units in play (`flags` with bit 0x10000000) | Value |
| --- | --- | --- |
| `walk_empty` | none | `o result 3`: the walk visits the three slots and finds no unit |
| `walk_end` | `Unit#1` to `Unit#4` | `o result 10303`: the walk stops at `LastUnit`, and `NextUnit` of the last slot is the slot after it, the next player's first, which the walk neither skips nor wraps |
| `walk_removed` | `Unit#1` and `Unit#3`; `Unit#2` holds a unit no longer in play (`flags` 0x221) | `o result 203`: the walk goes on past the removed unit, and `UnitInfo` reports it not in play |

The query vectors (#1971) judge every other world view answer that a module of the reference reads. Each replays `call 0
Init` and then one call for each query, against one of two fixtures. `economy_world.wasm`, shaped as the economy entry, makes
in `RequestGranted(unit, query)` the one `econworld` call the query names and returns one word of its answer; the recording
gives the query as the call's second argument, `a resources N`.
`pathfinding_world.wasm`, shaped as the pathfinding entry, does the same in `Poll(out, size, points, query)`, of `subsystem
pathfinding 4.1`, whose recording gives the query as the fourth argument, `a capacity N`; each call passes `size` 0, so it writes no `out` bytes and its value is its `i` lines and `o result`. Before
each call a fixture fills its answer buffer with the word 0x5a5a5a5a, so a word the call does not write reads 1515870810 (a
16-bit field 23130). It finds slot *k* of the unit table at `Game.units` + 280 *k* and movement class *n* at record *n* of
`g_movementClasses` (`layout.json`), which the `i` lines name `Unit#k` and `MovementClass#n`. A float answer is returned as
its bits, as a signed word.

| `economy_world` query | Call | Result |
| --- | --- | --- |
| 10000 + *p* | `Tick`, `Difficulty`, `SharingEnabled`, `Wind`, `Tide` for *p* 0 to 4 | its result |
| 20000 + 100 *n* + *w* | `PlayerInfo(n)` | word *w* of `EconPlayerInfo`: 0 `active`, 1 `controller`, 2 `index`, 3 `human`, 4 `shareMetal`, 5 `shareEnergy`, 6 `shareMapping`, 7 `inGame`, 8 `storage` |
| 30000 + 100 *a* + *b* | `Allied(a, b)` | its result |
| 40000 + *w* | `UnitInfo(unit)` | word *w* of `EconUnitInfo` in the header's order, 0 `player` to 14 `hasScript`, and for *w* 15 the call's result |
| 50000 + 100 *t* + *w* | `TypeInfo(t)` | word *w* of `EconTypeInfo` in the header's order, 0 `energyMake` to 10 `makesMetal` |
| 60000 + 100 (*x* + 1) + (*y* + 1) | `CellMetal(x, y)` | its result |
| 70000 | `UnitSlot(unit)` | its result |

| `pathfinding_world` query | Call | Result |
| --- | --- | --- |
| 1000 + *p* | `Tick`, `SearchStepLimit`, `PlayerCount`, `UnitsPerPlayer` for *p* 0 to 3; `SeenSize` for 4 and 5 | its result; the width for 4, the height for 5 |
| 2000 + *p* | `IsPlaying(p - 100)` | its result |
| 3000 + 100 *n* + *y* | `Seen(n, x, y)` for *x* 0 to 7 | the sum of each result times 10 to the *x*: one decimal digit for each cell, *x* 0 the last |
| 4000 + 10 *k* + *w* | `UnitState(Unit#k)` | for *w* 0 the call's result, 1 `cell.x` and 2 `cell.y` (signed 16 bits), 3 `heading` (unsigned 16 bits), 4 the number of the `moveClass` record, 5 `footprintX`, 6 `footprintY` |
| 5000 + 100 *n* + *y* | `InBounds(MovementClass#n, x, y)` for *x* -1 to 8 | the sum of each result times 10 to the *x* + 1 |
| 6000 + 100 *n* + *y* | `Pass(MovementClass#n, x, y)` for *x* 0 to 7 | the sum of each result times 10 to the *x* |
| 7000 + *n* | the walk of player *n*: `FirstUnit`, `LastUnit`, then `UnitState` and `NextUnit` of each slot to `LastUnit`, then `UnitState` of `NextUnit` of the last | the slots visited, plus 100 for each `UnitState` of 1, plus 10000 when the slot after the last gives 1 |

| Vector | The world (`r` lines) | Value |
| --- | --- | --- |
| `world_scalars` | at tick 5: `Game.difficulty` 2, `Game.flags_2a44` 1 (bit 0, the network game's sharing), `windStrength` 12.75, `tidal` 6.5; at tick 6: `difficulty` 3, `flags_2a44` 254, player 2 active with type 3 | `Tick` 5, then 6 (the call's tick); `Difficulty` 2, then 3, as the field holds it; `SharingEnabled` 1, then 0: bit 0 alone decides, and a replay has no scenario, so no slot is remote (`docs/scenario-format.md`) whatever a player's type; `Wind` 1095499776 and `Tide` 1087373312, the bits of 12.75 and 6.5; `UnitSlot` of `Unit#0`, `Unit#1` and `Unit#250`: 0, 1 and 250 |
| `world_players` | player 0: active 1, type 1, index 0, a `PlayerInfo` of kind 1 with `flags_97_wide` 38 (bits 1, 2 and 5), no unit ever made, `flags` 1, `allied` bytes 0, 2 (as 5) and 10 set; player 1: active 1, type 2, index 1, kind 2 with `flags_97_wide` 11 (bits 0, 1 and 3), 4 units made and none left, `flags` 2, `allied` byte 0; player 2: active 7, type 3, index 10, no `PlayerInfo`, 3 units of 5 made, `flags` 65535; player 3: nothing | `PlayerInfo` of player 0: `controller` 1, `index` 0 and every other word 1; of player 1: `active` 1, `controller` 2, `index` 1, `shareMetal` 1 and the others 0 (kind 2 is not human, of bits 0, 1 and 3 only bit 1 shares, a player whose units are all gone is out of the game, and bit 1 of `flags` is no storage); of player 2: `active` 7 (as the field holds it), `controller` 3, `index` 10, `inGame` and `storage` 1, and the four words between them 0, since it has no `PlayerInfo`; of player 3: `inGame` 1 and the others 0. `Allied` (0, 0) 1, (0, 1) 0, (0, 2) 1, (0, 10) 1, (1, 0) 1, (1, 1) 0: a byte that is not 0 gives 1, the eleventh byte is player 10's, and each player's bytes are its own view |
| `world_unit_info` | `Unit#1` in play: `flags` 0x30001804, `playerIndex` 2, type 7, `activateFlags` 3, `workTime` 1234, `buildLeft` 0.25, `extraction` 1.5, `cell` (-3, 40), `footprint` (2, 3), a script; `Unit#2` no longer in play: `flags` 0x228, `playerIndex` 1, type 4, `activateFlags` 2, `buildLeft` 1, `cell` (5, 6), `footprint` (1, 1); `Unit#3`: nothing | `Unit#1`: `player` 2, `type` 7, the five flags `structure` (bit 29), `active` (bit 0 of `activateFlags`), `cloakOn` (bit 11), `cloakBlocked` (bit 12) and `moving` (bit 2) each 1, `workTime` 1234, `buildLeft` and `extraction` the bits of 0.25 and 1.5, the cell (-3, 40) sign-extended, the footprint (2, 3), `hasScript` 1, and result 1; `Unit#2`: `player` 1, `type` 4, `moving` 1 (bit 3 is `moving` too) and the other flags 0, `buildLeft` the bits of 1, the cell (5, 6), the footprint (1, 1), `workTime`, `extraction` and `hasScript` 0, and result 0: the words are filled though the unit is not in play; `Unit#3`: every word 0 and result 0 |
| `world_type_info` | `UnitDef#7` of 8: `energymake` 1, `energyuse` 2.5, `metalmake` 0.125, `extractsMetal` 0.0625, `windgenerator` 3, `tidalgenerator` -0.5, `cloakcost` 10, `cloakcostmoving` 20, `energystorage` 100, `metalstorage` 50, `makesMetal` 200 | `TypeInfo(7)`: 1065353216, 1075838976, 1040187392, 1031798784, 1077936128, -1090519040, 1092616192, 1101004800, 1120403456, 1112014848, the bits of the ten floats as the definition holds them, and 200 |
| `world_cell_metal` | a map of 4 by 3 cells, metal 9 at (0, 0), 200 at (3, 0), 7 at (0, 2), 255 at (3, 2) | 9, 200, 7, 255, then 0 at (1, 1), and -1 at (-1, 0), (0, -1), (4, 0) and (0, 3): the metal as an unsigned byte, and -1 past each edge |
| `path_scalars` | at tick 9: `numPlayers` 3, `unitsPerPlayer` 250, a map of 17 by 9 cells | `Tick` 9, `SearchStepLimit` 0, `PlayerCount` 3, `UnitsPerPlayer` 250, `SeenSize` 8 by 4 (each halved, rounding down) |
| `path_search_steps` | the recording of `path_scalars`, with the search steps word 1200 (the fifth argument of `replay`) | as `path_scalars`, but `SearchStepLimit` 1200: the word itself |
| `path_is_playing` | players 0 to 6 with active, type and index (1, 1, 0), (1, 2, 1), (1, 3, 2), (0, 1, 3), (1, 0, 4), (1, 1, 10) and (5, 1, 6); 7 to 9 nothing | `IsPlaying` of -1 to 10: 0, 1, 1, 1, 0, 0, 0, 1, 0, 0, 0, 0: active not 0, type 1, 2 or 3 and index not 10, and 0 outside 0 to 9 |
| `path_seen` | a map of 17 by 9 cells and its 8 by 4 visibility entries | `SeenSize` 8 and 4; `Seen` of player 0 on rows 0 to 3: 1010101, 11111111, 0 and 100000; of player 1 on row 0: 10000110; of player 2 on row 0: 0; of player 5 on row 2: 11000; of player 9 on row 3: 10000001: bit *n* of entry 8 *y* + *x* |
| `path_unit_state` | `Unit#1`: type 3, a motion of class 2 (footprint 3 by 2), owner player 1, `cell` (-2, 300), `heading` -16384; `Unit#2`: type 0 with a motion and class; `Unit#3`: type 5 with no motion; `Unit#4`: type 5, a motion with no class; `Unit#5`: type 9, a motion of class 5 (footprint 1 by 4), no owner, `cell` (7, 0), `heading` 32767, not in play | `Unit#1`: 1, -2, 300, 49152, 2, 3, 2 (the heading unsigned, the footprint the class's); `Unit#2`, `Unit#3` and `Unit#4`: 0, and `cell.x` 23130: nothing written; `Unit#5`: 1, 7, 0, 32767, 5, 1, 4: the bit of a unit in play is not read |
| `path_pass` | `PassMap#2` of 8 by 20 cells with pass values on rows 0, 15, 16 and 19; `PassMap#5` of 4 by 3 | `InBounds` of class 2 on rows 0 and 19: 111111110 (*x* -1 and 8 outside), on row 20: 0; of class 5 on rows 0 and 2: 11110, on row 3: 0 (each class its own map, compared unsigned); `Pass` of class 2 on rows 0, 15, 16 and 19: 1332013, 31113330, 33001111 and 3030303: the 2-bit value at bit 2 (*y* mod 16) of word 8 floor(*y* / 16) + *x*, a stored 2 included |
| `path_walk` | player 0's slots `Unit#1` to `Unit#3`, player 1's `Unit#4` to `Unit#6`; `Unit#1`, `Unit#3`, `Unit#4` and `Unit#6` with a class, `Unit#2` empty, `Unit#5` with a type and no motion | the walk of player 0: 10203 (three slots, two with a state, and `Unit#4`, after the last, has one); of player 1: 203 (`Unit#7`, after the last, has none): the walk of `pathworld` is that of `econworld` |

**The hostile pointer vectors and the unset world view** (`docs/module-abi.md`, sections 7.2, 9.2 and 13). Each replays one call
against a fixture that makes one world view call with the address its query gives, and ends the run with the import's refusal,
`{"error": "import", "modules": [ENTRY], "message": TEXT}`. `economy_world_pointer.wasm` (the economy entry) takes the call and the
address in its second argument, as `op * 536870912 + address` (`op` 1 `PlayerInfo` of player 0, 2 `UnitInfo` of its unit, 3 `TypeInfo`
of type 0), and `pathfinding_world_pointer.wasm` (the pathfinding entry) in the fourth, `op` 1 `UnitState` of `Unit#1`, 2 `SeenSize` with the
address as the width pointer, 3 with it as the height pointer. The memory is 421134336 bytes, and each answer is a whole record or two words
(`PlayerInfo` 36 bytes, `UnitInfo` 60, `TypeInfo` 44, `UnitState` 24, each of `SeenSize`'s two words 4): a pointer that starts at the memory's
end and one that starts inside it but whose answer runs past it are both outside the module memory, whichever side answers.

| Vector | The pointer | TEXT |
| --- | --- | --- |
| `world_pointer_player_info`, `world_pointer_player_info_last` | 421134336, and 421134301 (the answer's size less one before the end) | `import econworld.PlayerInfo: pointer argument 1 is outside the module memory` |
| `world_pointer_unit_info`, `world_pointer_unit_info_last` | 421134336, and 421134277 | `import econworld.UnitInfo: pointer argument 1 is outside the module memory` |
| `world_pointer_type_info`, `world_pointer_type_info_last` | 421134336, and 421134293 | `import econworld.TypeInfo: pointer argument 1 is outside the module memory` |
| `path_pointer_unit_state`, `path_pointer_unit_state_last` | 421134336, and 421134313 | `import pathworld.UnitState: pointer argument 1 is outside the module memory` |
| `path_pointer_seen_size_width`, `path_pointer_seen_size_width_last` | 421134336, and 421134333 | `import pathworld.SeenSize: pointer argument 0 is outside the module memory` |
| `path_pointer_seen_size_height`, `path_pointer_seen_size_height_last` | 421134336, and 421134333 | `import pathworld.SeenSize: pointer argument 1 is outside the module memory` |

`world_unset` replays `call 1 RequestGranted` of `economy_world.wasm` with no `call 0 Init` before it, so the module holds no world view:
`econworld.Tick` ends the run with `{"error": "import", "modules": ["economy"], "message": "import econworld.Tick: the world view is not set"}`. The
in-repo core has no unset state of `pathworld`, whose answers never depend on a world given to the module, so none judges it. No vector
makes the hostile pointers in a play run, since a play run loads no fixture.

**The line of sight and terrain vectors.** `pathfinding_terrain.wasm`, shaped as the pathfinding entry, calls `pathworld.LineOfSight` or
`pathworld.TerrainPass` of the class named in a row of a table in its data, the row its fourth argument gives, and returns the answer; the
`i` and `o result` lines show it. A class is named `MovementClass#n` with its pass map `PassMap#n`.

| Vector | The world | Value |
| --- | --- | --- |
| `path_los` | `PassMap#2` of 8 by 8 cells, all open (3) but (3, 0), (5, 5) and (2, 6) blocked (0) and (1, 4) and (6, 2) passable at a cost (1); sixteen segments | a segment from a cell to itself gives that cell's answer (open 1, blocked 0); an exact diagonal crosses the corner between four cells, and is refused when either side cell is blocked (the sides of (4, 2) to (5, 3) are (5, 2) and (4, 3), of (5, 2) to (4, 3) are (4, 2) and (5, 3)) and allowed when they are open; a segment through a cell that passes at a cost is allowed, through a blocked cell refused; a segment that starts or ends outside the map (x -1, x 9 and y -1 here) gives 0 |
| `path_terrain` | an 8 by 8 map at sea level 20, every cell open ground at height 30 with no feature, except (3, 1) held by a feature that does not exist, (5, 2) under water (heights 15), (6, 2) under water too deep (5), (4, 2) on the shore (19 to 20), (1, 4) and (2, 4) of slope 3 and 6, (5, 5) at height 130 and (5, 6) across the sea level (18 to 22); `PassMap#2` (footprint 2 by 2, water depth 10 to -100, slopes 4 and 2 on land and 3 and 1 in water) and `PassMap#5` (1 by 1, slopes 1 and 0) | each cell of both classes: the footprint's answer with the strips round it, 3 only when the footprint and every strip are open ground, 1 when a strip or the footprint's slope is passable at a cost, 0 when a cell is blocked or the footprint leaves the map; the queries of class 2 are asked again at tick 2 with `Game.mapFlags` 65535 and give the same answers, so the sea level is read as the byte it is and not as a word that takes in the bytes after it (the debug byte, which no recording can set, and the map flags) |

**The nest vectors** (`docs/module-abi.md`, sections 9.3 and 19, "How the others reach it"). A world view call that the engine module answers is a call of one of its slots made while an import runs, so it counts towards the cap of 16 module calls on the stack. `economy_nest.wasm`, shaped as the economy entry, does this in `RequestGranted(unit, levels)`: with `levels` above 0 it calls `services.SchedPassDeliver(1)`, and with 0 it calls `econworld.Tick` and returns the answer, which each call above it returns in turn. The recording `nest_world_view.txt` is `call 0 Init` and one call at tick 7 with `levels` 1; `nest` makes the nested calls, so a depth of *d* puts *d* + 1 calls of the slot on the stack when `Tick` is called.

| Vector | Depth | Value |
| --- | --- | --- |
| `nest_world_view_ok` | 14 | `i econworld.Tick`, `o result 7`: 15 calls on the stack, so `Tick` is the 16th call and runs |
| `nest_world_view_cap` | 15 | `{"error": "glue", "modules": ["economy"], "message": "slot Tick: called past the cap of 16 module calls on the stack: economy.RequestGranted > ..."}`, the sixteen calls of the stack named from the outermost: `Tick` would be the 17th, and does not run |
| `nest_slot_cap` | 16 | the same with `slot RequestGranted`: the 17th call of the slot itself on the stack (the 16th nested) is refused, as `docs/module-abi.md`, section 9.3 states |

**The review findings' vectors** (#1981). `fatal_two_lines` and `fatal_long` (`FatalError` of a text with a line break, and of one of 800 bytes) judge the `message` of the `fatal` error (`docs/module-abi.md`, section 13): the host group cuts the text at the first line break (`first line`), and keeps the first 699 bytes of a longer one. `record_event_negative_count` is `RecordSimEvent` of kind 1 with an array inside the memory and a count of -1: a malformed argument (section 9.3), so the call returns and queues nothing, with no `i services.RecordSimEvent` line, and the run goes on. `scratch_fits` and `scratch_past` call `pathfinding`'s `Poll` (fixture `pathfinding_scratch.wasm`) with an `out` argument of `size` bytes and a `capacity` of 0: the glue copies `out` into the scratch area, and a `size` of 311296 fits (`o result 0`) while 311297 is the glue error `{"error": "glue", "modules": ["pathfinding"], "message": "slot Poll: the argument does not fit the scratch area"}`. The numbers are the replay's: it holds the last 16384 bytes of the 327680 of the scratch area for the text answers of imports, so argument copies have 311296.

**The engine module's counter.** `engine_fuel_at_load` is the one `fuel engine` call: 9223372036854775807, the largest i64, as a module with no `fuel_budget` starts (section 11.1). The in-repo engine has no engine module, so its adapter states the contract's value; a core that hosts the module reads the module's own counter.

**What no vector can judge here** (each is a kit line, with the reason):
- `SharingEnabled` in a live game (a remote player in a game that is not a test-mode run, with bit 0 of the network game flags clear) is Unrecorded in `specs/engine.md`, section 4.9: no run of the gate is a live game, and no stored multiplayer recording has a path into the gate (a recording of it would fix it). The btm multiplayer play-test covers it.
- The unset world view of `pathworld`: the in-repo `pathworld` is not handed to a module, so it has no unset state and the trusted core cannot make the vector. `world_unset` judges `econworld`.
- A hostile pointer in a play run: a play run loads the game's modules, never a fixture, so no module makes a call with an address of its choosing. The replay vectors above judge it.
- The debug byte beside the sea level: it is no field a recording can set, so `path_terrain` sets `Game.mapFlags` alone, which a read of the sea level as a 32-bit word also takes in.

What judges each answer of the engine module's world view slots (`interfaces/engine.h`; a recording judges an answer only where its
own lines give it, as the call line's tick gives `Tick`):

| Slot | Fields | Judged by |
| --- | --- | --- |
| `Tick` | the result | the recordings (the call's tick), `world_scalars`, `path_scalars` |
| `Difficulty`, `Wind`, `Tide` | the result | `world_scalars` |
| `SharingEnabled` | the result | `world_scalars` (bit 0 of the network flags); in a test-mode run with a remote slot, the `play` traces of the scenarios with one |
| `PlayerInfo` | all nine | `world_players` |
| `Allied` | the result | `world_players` |
| `FirstUnit`, `LastUnit`, `NextUnit` | the result | `walk_empty`, `walk_end`, `walk_removed`, `path_walk` |
| `UnitSlot` | the result | the recordings (the unit's name), `world_scalars` |
| `UnitInfo` | the result and all fifteen | `world_unit_info`; the result also the `walk_*` vectors |
| `TypeInfo` | all eleven | `world_type_info` |
| `CellMetal` | the result | `world_cell_metal` |
| `SearchStepLimit` | the result | `path_scalars` (0), `path_search_steps` (1200) |
| `PlayerCount`, `UnitsPerPlayer` | the result | `path_scalars` |
| `IsPlaying` | the result | `path_is_playing` |
| `UnitState` | the result, `cell`, `heading`, `moveClass`, `footprintX`, `footprintY` | `path_unit_state`; the result also `path_walk` |
| `UnitState` | `player` | nothing: no module of the reference reads it (`docs/module-abi.md`, section 19, "What no vector judges") |
| `InBounds`, `Pass` | the result | `path_pass` |
| `SeenSize`, `Seen` | the result | `path_seen`; `SeenSize` also `path_scalars` |
| `LineOfSight` | the result | `path_los` |
| `TerrainPass` | the result | `path_terrain` |
| `MoveClass` | the result | nothing: no module of the reference calls it (`docs/module-abi.md`, section 19, "What no vector judges") |

**The parser vectors** (`docs/module-abi.md`, sections 9.3 and 19, "The parsers in the engine module"). Once a call's
recorded import lines have run out, the core answers `BuildDataPath`, the seven TDF services and the four GAF services
itself, as the engine module answers them, and the value lists the `i` line of each such call with its arguments; the
record a TDF call names is `rec#N`, numbered from 1 over the whole replay in the order the parses make the records (the
root first, then each record before the records inside it, in the order of the file, so the records of a second load
continue the count), and the handles the module holds are those of section 8.1. Each
vector replays `call 0 LoadMeteorDefaults` of `subsystem wind_meteors 3.1`, with no import line, against a fixture shaped
as the refusal vectors' (above), which reads hand-written TDF files from the files directory `host/tdf/` and shows what
the services answered in the `params` fields it writes: a sum of results by digits, or a text the module read and passed
as the key or path of a later call, where its `i` line shows it. `walk.tdf` holds the record `Meteor`, with the fields
`Weapon=Hailstone`, `Radius=  250 `, `Density=1.5`, `Hex=0x10`, `Trail=42abc`, `Name=first` and `name=second`, the records
`Inner` (`Duration=7.25`, `Label=inner text`) and `inner` (`Duration=9`) inside it and a block comment after them, then
the record `Other` (`Radius=3`); `many.tdf` holds the 34 records `r0` to `r33`, each with `Index`; `empty.tdf` is empty;
and `bad.tdf` holds a record whose field has no `=`.

| Vector | Calls | Value |
| --- | --- | --- |
| `tdf_walk` | loads `gamedata\walk.tdf`, selects `meteor`, reads `WEAPON` as a string (default `none`), `Radius` as an int, `Density` and `Absent` as doubles (defaults 9 and 2.5) and `Absent` as an int (default 7) | `o params.weapon "Hailstone"`, `o params.radius 250`, `density` 1.5, `duration` 2.5 and `interval` 1117: the load and the select give 1, a select and a key compare without case, a missing field gives the default, and the string read of a field that is present gives 1 |
| `tdf_values` | reads `NAME` as a string, `Trail`, `Hex` and `Weapon` as ints and `Trail`, `Radius` and `Weapon` as doubles | `o params.weapon "second"`, `o params.radius 42000` (42, 0 and 0), `density` 42, `duration` 250 and `interval` 0: of two fields that differ only in case a lookup returns the later one (`docs/files-gate.md`, "The TDF reading"), and a text reads as `atoi` and `atof` read it |
| `tdf_string` | reads `Weapon` with `size` 5 and default `dflt`, `Absent` with default `dflt`, and `Absent` with a null default into a buffer holding `kept`, then passes each buffer as a key | the keys `"Hail"`, `"dflt"` and `"kept"`, and `o params.radius 100`: a present field is cut to `size` - 1 bytes and gives 1, a missing one copies the default and gives 0, and with a null default copies nothing |
| `tdf_select` | selects `Meteor`, then `INNER`, reads its `Duration` and `Label`, selects `Missing`, then `Other` and reads its `Radius`, selects `Meteor` twice and reads the root's `Radius` | `o params.weapon "inner text"`, `o params.radius 110101`, `density` 7.25, `duration` 3 and `interval` -1, and the reads name `rec#3`, `rec#5` and `rec#1`: a select looks in the current record, takes the first child of the name, leaves no record current when it finds none (so the next looks in the root again), and the root has no fields |
| `tdf_select_at` | selects `Meteor`, then its child 0 (`Inner`) and reads its `Label`, child 5 (none), `Meteor` again, its child 1 (`inner`) and reads its `Duration`, child 0 (none), then from no record child 1 of the root (`Other`) and reads its `Radius`, child -1 (none) and child 0 of the root (`Meteor`) and reads its `Radius` | `o params.weapon "inner text"`, `o params.radius 110110101`, `o params.density f32:0x41100000`, `o params.duration f32:0x40400000`, `o params.interval f32:0x437a0000` |
| `tdf_not_read` | loads `gamedata\none.tdf`, which no file has, and `gamedata\empty.tdf` | `o params.radius 0` and the file's three words 0: neither load reads, and the file stays empty |
| `tdf_flags` | writes -1 in the flags word after `TdfFile_Construct`, loads `walk.tdf`, selects `Meteor` and shows the three words | `o params.radius 1`, `density` 1, `duration` 2 and `interval` 0: the root and the current record are the handles 1 and 2, and the flags word is 0 after the load |
| `tdf_parse_error` | loads `gamedata\bad.tdf` | `{"error": "fatal", "modules": ["wind_meteors"], "message": "Parse error in .TDF File! Data field - '=' not found - name = 'Meteor' from file gamedata\\bad.tdf"}` |
| `tdf_destruct` | loads `walk.tdf`, selects `Meteor`, destructs the file, then reads `Radius` of the record it had selected | `{"error": "import", "modules": ["wind_meteors"], "message": "import TdfRecord_GetFieldInt: unknown handle 2"}`: `TdfFile_Destruct` releases the handles of the file's records |
| `tdf_reload` | loads `walk.tdf`, selects `Meteor`, loads `walk.tdf` again into the same file, selects `Inner`, then `Other` and reads its `Radius`, selects `Meteor` twice and reads its `Radius` and `Weapon` | `o params.weapon "Hailstone"`, `o params.radius 1110101`, `density` 3 and `duration` 250, and the reads name `rec#10` and `rec#7`: the second load frees the first load's records and leaves no record current (so `Inner` is looked for in the new root and not found), and the reads answer from the new records |
| `tdf_root_unknown` | after `TdfFile_Construct` writes -3 (0xFFFFFFFD) in the `root` word and selects `Meteor` | `{"error": "import", "modules": ["wind_meteors"], "message": "import TdfFile_SelectRecord: unknown handle 4294967293"}`: a word of a `TdfFile` that names no handle of the call is an unknown handle, read as an unsigned number, and never a wrapped address |
| `tdf_current_unknown` | loads `walk.tdf`, selects `Meteor`, writes -3 in the `current` word and calls `TdfFile_SelectRecordAt` of child 0 | the same error, `import TdfFile_SelectRecordAt: unknown handle 4294967293` |
| `tdf_load_root_unknown` | writes -3 in the `root` word of a constructed file and loads `walk.tdf` into it | the same error, `import TdfFile_LoadFile: unknown handle 4294967293` |
| `tdf_second_match` | the recording is `call 0 LoadMeteorDefaults`, `call 1 UpdateMeteors`, `call 0 LoadMeteorDefaults`; each load call constructs a file, loads `walk.tdf`, selects `Meteor`, reads its `Radius` and destructs the file | `o params.radius 250` twice, the first load's reads naming `rec#2` and the second's `rec#7`: a file opened and closed in one match leaves the next match's numbering to continue over the whole replay, and the handles start again at 1 in each call |
| `tdf_handles_full` | loads `gamedata\many.tdf` and selects `r0`, `r1` and on from the root, each followed by a second select of the same name, which looks inside the record just selected, finds no such child and leaves no record current, so that the next select looks in the root again | `{"error": "glue", "modules": ["wind_meteors"], "message": "wind_meteors: the handle table is full"}`: the root and 31 records fill the table, and the 32nd record is the 33rd handle |
| `build_data_path` | `BuildDataPath` of `gamedata` and `meteor.old` with `tdf`, an empty extension and none, and of `game.data` and `meteor` with `tdf`, then loads each path | the paths `"gamedata\\meteor.tdf"`, `"gamedata\\meteor.old"` twice and `"game.tdf"`, and `o params.radius 100` and `density` 1: the extension replaces the text from the path's last full stop, which is `dir`'s when the name has none, and no language directory is tried |
| `gaf_own` | `InitMeteors` (a load call) builds a frame table of three frames with `LoadAlloc`, durations 2, 1 and 3 and the loop flag set; `LoadMeteorDefaults` calls `GetGafFrame` of indexes 2, 3 and -1, `InitGafSequence` at index 1, `StepGafSequence` four times and `GetGafSequenceFrame` | `o params.weapon "B"`, `o params.radius 1611`, `density` 111, `duration` 11001 and `interval` 2: the third frame's address, 0 past the count and for a negative index, the cursor at index 1 with 1 tick and the loop flag, the steps' results, and the first frame with 2 ticks after the sequence loops |
| `gaf_not_load_address` | the table's first frame address is 0x14000000, inside the load region but past its fill mark, and `LoadMeteorDefaults` calls `GetGafFrame` of index 0 | `{"error": "fatal", "modules": ["wind_meteors"], "message": "load_data: 14000000 is not a load address"}` |

**What no parser vector can reach** (the parser findings of #1986). A record's layout is the engine module's own: the contract names no word of it, and what a module hands the host through the parsers is the handle words of a `TdfFile` it owns (`root` and `current`), which `tdf_root_unknown`, `tdf_current_unknown` and `tdf_load_root_unknown` judge. So no vector can put a sibling or field word in a record's tree, and none can make a tree cyclic: the parse builds a tree and no import or slot joins two records. A module's own walk of a cyclic tree burns its own fuel at each function entry and loop iteration, and ends as out of fuel when it runs past its budget (`docs/module-abi.md`, section 11.1). Fuel counts the module's own code alone, so work a host does in an import, a walk of records included, is charged to no counter, and a host keeps its own bounds on such a walk.

The GAF calls on a copy the host made are judged by the recordings and the null vectors only: a replay names a host's frame
table by its count alone (`docs/replay-format.md`), so once a recording's lines have run out the core reads no frame of
one, and no vector asks it for one. What a core answers for an address inside the used part of the load region that lies
in no allocation or copy is not judged (section 13 leaves it outside the contract), nor a select or a field read of a
file that has no root. `path_search_steps` judges a search steps word other than 0 (`docs/module-abi.md`, section 19, "The block's head"),
which no recording answers `pathworld.SearchStepLimit` with.

**The presentation vectors** (section 17 of `docs/module-abi.md`, "`Send`'s size rule"). Each is one `presentation` call
of a fixture beside the vectors, `presentation_<vector>.wasm`, made from its `.wat` with the canonical-NaN pass and the fuel pass. A fixture is shaped
as the presentation entry of the game manifest: it imports the memory, the table and `commands` `Send`, and exports
`Load`, `Frame` and `Shutdown`. `Load` returns 0, and `Frame` stores a kind at an address (or none) and calls `Send` with
an address and a size. The core runs it as its host runs the presentation module: the manifest is the game manifest, the
kit's `wasm/modules.json`, which the core carries (no call names a manifest, and the inputs directory holds none; the in-repo
engine reads its build's copy), and the fixture loads under its `presentation` entry, though it imports one of the entry's 84
calls (`docs/module-abi.md`, section 17, "How the host loads it"). The `Load` record's view seed is 0 and its screen 640 by 480, and the frame input has frame 0, tick
0, no inputs, no events and no view. The value of a refusal is `{"error": "import", "modules": ["presentation"],
"message": TEXT}`, TEXT as section 13 gives it from `import ` to the end of its line; a trap or running out of fuel ends
the run with an error of the loader classes and the modules `["presentation"]`, and a module that `Send` does not refuse
gives `null`. The memory is 421134336 bytes (6426 pages), and 688192 is an address inside it:

| Vector | `Frame` stores, then calls `Send` with | Value: `import Send:` and |
| --- | --- | --- |
| `send_pointer` | nothing; address 0xF0000000, size 12 | `pointer argument 0 is outside the module memory` |
| `send_past` | kind 296 (`ORDERS_CANCEL`) at 421134332, the last word; that address, size 12 | `the event runs past the module memory` |
| `send_kind` | kind 999 at 688192; that address, size 12 | `the kind is not a PresentationCommandKind` |
| `send_size_cancel_larger`, `send_size_cancel_smaller` | kind 296 (`ORDERS_CANCEL`, an `OrdersCancel` of 12 bytes) at 688192; that address, size 16 and 8 | `the size is not the payload's size of its kind` |
| `send_size_leave_game_larger`, `send_size_leave_game_smaller` | kind 202 (`PLAYERS_LEAVE_GAME`, a `PlayersEventHeader` of 8 bytes) at 688192; that address, size 12 and 4 | `the size is not the payload's size of its kind` |
| `send_size_compact_ranks_larger`, `send_size_compact_ranks_smaller` | kind 205 (`PLAYERS_COMPACT_RANKS`, a `PlayersEventHeader`) at 688192; that address, size 12 and 4 | `the size is not the payload's size of its kind` |
| `send_size_forget_attacker_larger`, `send_size_forget_attacker_smaller` | kind 398 (`UNITS_FORGET_ATTACKER`, a `UnitsEventHeader` of 8 bytes) at 688192; that address, size 12 and 4 | `the size is not the payload's size of its kind` |
| `send_pair_pointer_past` | nothing; address 0xF0000000, size 100000: outside the memory, and past it | `pointer argument 0 is outside the module memory` |
| `send_pair_past_kind` | kind 999 at 421134332; that address, size 12: past the memory, and not a kind | `the event runs past the module memory` |
| `send_pair_kind_size` | kind 999 at 688192; that address, size 13: not a kind, and no kind's size | `the kind is not a PresentationCommandKind` |

The last three are the adjacent pairs of the order, each refused by the earlier check, so a host that makes any two
adjacent checks in the other order fails one of them (`tools/test_coregate.py` checks it). No vector gives a presentation
module that its load refuses (an import outside the six groups' list, a listed call of another signature) or a refused call of
a group other than `commands`, so neither is judged here (`docs/module-abi.md`, section 17, "How the host loads it").

The gate never gives the core the in-repo engine's wind_meteors module. The module is the one that comes with the
core's submission (below): the clean room's own, which the module gate has judged.

### console

A vector states a match, then gives console lines, and each line is run as a `console` line of a scenario is when it is
delivered (`docs/commands.md`, section 3). The events a line publishes are not delivered to any module: no state but bit
0x2 of `uiOptionFlags` changes between lines.

| Call | Arguments | Value |
| --- | --- | --- |
| `match` | game type, local player, viewing player, code | `null`: the game type (1, 2 or 3), `localPlayer`, `playerIndex`, and bit 0x2 of `uiOptionFlags` (1 set, 0 clear) |
| `slot` | slot, active, type, side, index | `null`: the player of that slot (0 to 9): whether its record is active (1) or not (0), its type, the side of its player info (0 Arm, 1 Core) and its index |
| `line` | text | `{"events": [[kind, payload], ...], "code": bit}`: the events the line publishes, in publication order, and bit 0x2 of `uiOptionFlags` after it |

The setup is the whole match: a vector gives `match` and then a `slot` for each of the ten slots before its first line,
and nothing else of a match is stated. The text is the line's bytes as lowercase hex (so that a tab in it is not a
separator): at most 79 bytes, each from 0x01 to 0x7f. An event is written as a line of `commands.txt` holds it
(`docs/commands.md`, section 2): the kind's name, and the event's bytes as lowercase hex.

A line's first word is one of `give`, `meteor`, `atm`, `nometal`, `noenergy`, `sealevel`, `iwin`, `ilose`, `ai`, `kill`,
`burnall` and `now`, in any case, or the line has no word. The other commands need what the setup does not state (the
cursor, the units, the unit and feature types) or are not events (section 4.3), and the scenario mode judges them.

For example, with the code set, the local player 0 and its side 0:

```text
line	6977696e
line	{"events": [["PLAYERS_KILL_UNITS", "c10000000000000001000000"], ["PLAYERS_END_GAME", "c70000000000000001000000"]], "code": 1}
```

The first line is the call (`iwin`), the second what the core writes for it.

### engine_setup

A vector is a list of `parse` calls, of `plan` and `plan-list` calls (below), of `fscan` calls, or of `ftol` calls. The core answers a `parse` call as the engine module's `Setup` slot would (`docs/module-abi.md`, section 19, "Setup"): it reads the scenario file, checks all of it as `docs/scenario-format.md`, section 1 states, and keeps only the match keys. Each call is judged alone: the file's text is the only input, and nothing carries from one call to the next.

| Call | Arguments | Value |
| --- | --- | --- |
| `parse` | file | `{"status": 0}` or `{"status": 0, "local": N}` for a file the core accepts, `{"status": 2, "line": N}` for one it refuses |
| `plan` | file, and optionally a seat | `{"calls": N, "digest": HEX}`: the number of lines of the plan and the SHA-256 of its lines, each followed by a line feed |
| `plan-list` | file, and optionally a seat | `{"calls": N, "lines": [...]}`: the lines of the plan |
| `fscan` | text, as lowercase hex | `{"n": 1, "bits": "3f800000"}` when the scanner stores a float, `{"n": N}` with N 0 or -1 when it stores none |
| `ftol` | a double, as the 16 hex digits of its 8 bytes in memory order | the int `_ftol` returns |

The file is a path in the inputs directory: `engine_setup/stored/NAME.txt` is a scenario of `reference/scenarios/`, and `engine_setup/NAME.txt` a file the group stores. The call is `Setup` with the whole file as the text and a seat of -1. `status` is what `Setup` returns (0 accepted, 2 refused). A refusal's `line` is the number of the line that the refusal names (counted from 1, blank and comment lines included), and 0 for an error that no line holds (a missing `ticks` or `map` line, fewer than two players, and the other errors the whole file decides). The wording of the refusal is not judged. When a file has a wrong line, the refusal names the first one, and no check of the whole file runs; a file whose lines are all right is checked as a whole. The vectors never combine two checks of the whole file.

`local` is present for a file that sets up the match itself, one with `frontend 0` (or no `frontend` line) and no `load` line: the player the seat of -1 gives, the `local_player` line when the file has one and otherwise the lowest-numbered slot that is a human and not remote, or 0 when there is none. A file with `frontend 1` or a `load` line leaves the local player to the menus or the saved game, so the call has no `local`.

The 178 stored scenarios are accepted, and are twelve vectors (`stored_1` to `stored_12`, of 13 to 15 calls). The group stores 178 more files in `reference/core/engine_setup/`, in vectors by what they show (a kind with many files is split into numbered vectors of at most 16 calls, `parse_keys_1` to `parse_keys_4`, `parse_checks_1` and `parse_checks_2`, and `parse_script_1` to `parse_script_4`):

| Vector | Files |
| --- | --- |
| `parse_accepted` | forms that are accepted: blanks, comments and Windows line ends, a later line that replaces an earlier one, numbers in decimal, hex and octal, the `local_player` line and the default local player (it skips computer players and remote slots), a `frontend 1` file and a `load` file, the script lines, the player keys |
| `parse_keys` | one wrong line: a key that is not known, a key with no value, a number that does not parse or is out of range, a value that is not one of the words the key takes, a `screen` that is not an offered size, a spec that is not a quirk spec, more `roundtrip` lines than the format allows, and more `frames` ticks than it allows, with the refusal naming the line |
| `parse_duplicates` | a second line for each key that takes one line only, and a second `ticks` line, which replaces |
| `parse_whole` | the errors that name no line: an empty file, no `ticks`, no `map`, fewer than two players, game type 1 with no campaign, and a roundtrip past the last tick |
| `parse_checks` | the checks that read the whole file and name a line: a `local_player` the file does not name, remote slots, keys that need a game type or a `frontend` value, `after_end` with more than one step a frame, a `save` past the last tick |
| `parse_script` | wrong `order`, `spawn`, `console` and `input` lines, and the checks across them (ticks past the last, slots that are not named, human or remote, two events on one frame, a release with no drag) |
| `parse_reader` | six files the reference accepts and a reader of text lines may not (below), each also a made scenario of the play group |

**Reading the text.** `parse_reader` holds the files of the made scenarios (`reference/playmade/scenarios/`, "Made scenarios" below), byte for byte: `reader_high_byte` (an `input` line whose `char` is one byte above 127, so the file is not valid UTF-8), `reader_ctrl_z` (a 0x1A byte after which the reference reads nothing, with lines after it that the reference would refuse), `reader_nul` (a line that starts with a NUL byte, which the reference skips, and a line with a NUL after its value, which the reference cuts), `reader_white_space` (a vertical tab or a form feed between a key and its value and after a value, and a no-break space in a comment), `reader_numbers_wide` (numbers that do not fit 32 bits, which the reference reads as the largest 32-bit value) and `reader_numbers_radix` (numbers in hex and octal). Each gives `{"status": 0, "local": 0}`: a core whose first reader refuses one of them is wrong.

For example, a file that gives `difficulty 3` on its fifth line gives

```text
parse	engine_setup/keys.txt
parse	{"status": 2, "line": 5}
```

**The plan.** A `plan` call is the file's `Next` slot (`docs/module-abi.md`, section 19, "Next"): the slot calls the core's setup and load of the match make, in order, from the first call the setup makes to the last one the load makes before tick 1. The value is made from the plan's lines, one for each call, written as the in-repo engine logs them, with the arguments normalised (a core states them from its records as below, and its own offsets, sizes and addresses never appear):

| Line | Meaning |
| --- | --- |
| `slot(args)` or `slot(args) = R` | a record: `entry.Slot` with its arguments, and the result word the host hands back when a later record takes it or the line shows a count (`= R` for `mission.LoadMissionByName`, `units.GetMovementLimits` and `engine.MoveClass`; for `MoveClass` 1 for a class and 0 for none, for `LoadMissionByName` 1 or 0) |
| `[open 1]` before a line, `[close 1]` after it | the bracket flag of the record (the match load, kind 1) |
| an `int` argument | its decimal value (the game type, the class count, the random stream, an event size) |
| `block text "T"` | a block offset of a NUL-terminated text, by the text |
| `block NAME`, `block NAME{w,...}` | a block offset of a record, by its type and, for the map info records of the `RegionSize` calls, its words in decimal (the sizes of the map, the unit slots, the players, the movement classes); `block limits` is the output records of `units.GetMovementLimits`, and `block event WIND_METEORS_RESET` the wind event |
| `block region "TAG"` and `size` | a block offset of the region a `RegionSize` result sized (by its tag), and the size the call took, which the plan never states, since it is the core's own |
| `seat N` | the local player the setup wrote (not a record): the seat of the call, else the default of `parse` |
| `start units` | where the start units come (not a record): the plan lists none of their calls (a later step moves them) |

The `RegionSize` results are not in the lines: a core's regions are its own size (the engine takes the largest that a module needs), and the load's later calls depend on them only through the sizes of the regions, which the lines leave out. A file with `frontend 1` or a `load` line has no plan (`{"calls": 0, ...}`: its match comes from the menus). The seat is the call's optional second word, 0 to 7: it overrides the local player, and shows in the `seat` line only.

The 178 stored scenarios give 178 `plan` calls, in 30 vectors of 6 (`plan_stored_1` to `plan_stored_30`), 15 of them with no plan. One scenario of each map and game type that sets up a match itself (43 scenarios) gives a `plan-list` call, in 15 vectors of 3 (`plan_lists_1` to `plan_lists_15`); `plan_seat` has two calls of `duel-great-divide` with the seat 1. The scenarios that share a map, a game type and their slots share a plan, so the lines of a list stand for them all, and a digest of each other scenario shows a call that is out of order, missing, repeated or given another argument.

`fscan` is the initial missions' scanner: the `sscanf` conversion `%f` of the C runtime, applied to the text (hex stands for its bytes, which are never 0), the way the game scans a number of a mission command. `n` is what `sscanf` returns: 1 when a float was stored (`bits` is its 32-bit pattern, so a negative zero, an infinity and a denormal show), 0 when the text starts with no number, and -1 for an empty text or one of white space only. The scanner does not always give the correctly rounded float (`tests/runtime/vectors`, `float_text`), and the vectors show it with inputs that sit on or next to the middle of two floats, as the runtime vectors of the kit do. `ftol` is the conversion of a double to an int: the double truncated toward zero to a 64-bit integer, of which the result is the low 32 bits, and 0 for a NaN, an infinity and a magnitude of 2^63 or more. Each call is judged alone.

The `fscan` vector has 226 calls: plain and signed numbers, white space before the number, text after it, texts with no number, mantissas of up to 120 digits, exponents from -99999999999 to 99999999999, the largest and smallest floats and the values at and past them, halfway cases, values past 2^31 and 2^32, and 120 numbers made by a fixed generator. The `ftol` vector has 154 calls: zeros of both signs, fractions below and above 1, values on and next to 2^31, 2^32, 2^52, 2^53, 2^62 and 2^63, negative values past -2^63, NaNs of both signs, infinities, a denormal and 100 doubles of a fixed generator with exponents from 2^-23 to 2^77.

The vectors were made by reading each file with the in-repo engine, and by calling its number routines on each text and double, twice, and the two runs agree. A run of the in-repo engine through the gate (`--trusted`) judges the group only with `--game-dir`, since the engine reads the files beside the game's libraries; a default run without it reports the group `not_judged`.

### map_setup

A vector is a list of calls that sets up one made match and runs the map module's two bucket slots on it (`docs/module-abi.md`, section 18.9: `AllocateBuckets` and `FreeBuckets`). Every vector starts with a `grid` call.

| Call | Arguments | Value |
| --- | --- | --- |
| `grid` | width, height, baseX, baseY, sea, heights | `null`: a new match with no buckets, in which the map is `width` by `height` cells (1 to 4096 each), `Game.baseX` and `Game.baseY` are given, `Game.seaLevel` is `sea` (0 to 255) and the cell `high` bytes are `heights`, 2 lowercase hex digits for each cell in row order (`width * height` bytes), or `-` for all 0. Every other field of the block and of the cells is 0 |
| `allocate` | none, or `hash` | `AllocateBuckets` run once; the value is the object below |
| `free` | none | `FreeBuckets` run once; the value is the same object |

The value of `allocate` and `free` is a JSON object: `allocs`, the `SimAlloc` and `SimFree` calls the slot made, in order, as `["alloc", size]` and `["free", size]` (a free names the size its allocation had); `width`, `height`, `count`, `widthFixed` and `heightFixed`, the five numbers of the bucket grid in the block (`widthFixed` and `heightFixed` as signed integers, the others as the block holds them); `overflow`, the 10 bytes of the overflow bucket as 20 hex digits, or `null` when there is none; and `buckets`, the `count` records of 10 bytes each (the highest ground `a`, the highest of its neighbours `b`, the 32-bit flags, and the 32-bit first-unit word, little-endian) as hex, or `null` when there are none. With `hash` the `buckets` string is `fnv1a64:` and 16 hex digits, the 64-bit FNV-1a hash (offset basis 0xcbf29ce484222325, prime 0x100000001b3) of those `count * 10` bytes.

What the vectors show of the slot:

- The grid is `(baseX * 65536 + 0x7fffff) >> 23` buckets wide and the same of `baseY` high, in 32-bit arithmetic with an arithmetic shift, and `count` is their product rounded up to a multiple of 8, so a grid of 6 buckets has 8 records. The two numbers `widthFixed` and `heightFixed` are `baseX * 65536` and `baseY * 65536`.
- The allocations are, in this order: the overflow bucket (10 bytes, flags 0x1f, nothing else set), then a free of the previous grid's records when there is one, then the records (`count * 10` bytes), or none when `count` is 0. The previous overflow bucket is not freed, so a second `allocate` leaves it behind (`reallocate`: the first call allocates 10 and 80 bytes, the second 10, a free of 80 and 80).
- Every record starts with `a` at the sea level, so a bucket over ground below the sea level, and every padding record, holds the sea level (`sea-above-ground`, `grid-3x2`). A cell raises `a` of the bucket that holds its column and row divided by 8 to its `high` byte when that is greater (`grid-partial-cells`, `ground-255`).
- The flags hold 1 for the top row, 2 for the bottom row, 4 for the left column and 8 for the right column, so a grid one bucket wide or high has several bits in each record (`grid-one-bucket`); padding records hold none.
- `b` is the highest `a` in the 3 by 3 buckets around (the bucket itself, and the buckets of the neighbouring rows and columns that exist). A grid one bucket wide or one bucket high leaves `b` at 0 in every record (`grid-one-bucket-wide`, `grid-one-bucket-tall`, `grid-one-bucket`).
- `free` sets `width`, `height` and `count` to 0, frees the records and then the overflow bucket (in that order), and leaves `widthFixed` and `heightFixed` as they were; it frees nothing when there is nothing to free (`free-twice`, `free-without-allocate`).

The cases keep the cells inside the grid (`ceil(width / 8)` is at most the grid's width, and the same for rows), which is what every map of the game does. `grid-largest-without-wrap` is the widest grid whose arithmetic does not wrap (`baseX` and `baseY` of 32640, 255 by 255 buckets). Not judged: a `baseX` or `baseY` of 32656 or more. The wrapped sums are negative there, the reference's loops count the grid's width and height as unsigned numbers of about 4.29 billion, and the in-repo engine faults with a write far past the records. No map of the game or of any scenario is 2041 cells wide or high, so no vector reaches it, and a module may do what it likes there.

`FreeBuckets` runs at the match end in the game (`docs/module-abi.md`, section 18.2), where nothing a trace row or a log sees depends on it: the engine drops the state block next. The group judges the slot itself (`free-after-allocate`, `free-twice`, `free-without-allocate`, `allocate-after-free`), and no vector judges that a core calls it at the match end, since no run of the reference differs for a core that does not.

The vectors were made by running the in-repo engine's slots twice, and the two runs agree. The group needs no game directory.

### runtime

The vectors are the runtime vectors (the kit's `runtime/vectors/`; its `README.md` states each entry and the record
format). Each entry is one vector, named after the entry, and each of its records is one call, its edge records first
and then its random ones:

| Call | Arguments | Value |
| --- | --- | --- |
| the entry's name | the record's inputs, as one JSON array | the record's outputs, as a JSON array |

The fields of both are in the order of the entry's `inputs` and `outputs` in `vectors.json`, which names each field
(the `README.md` entry of `apply_rotation` spells its order out), and of the types of `layouts.txt`: an `i32` is a signed integer, a `u32` an unsigned
one (a float stored as a `u32` stays its 32-bit pattern), an `f64` its 64-bit pattern as an unsigned integer, and a `str`
or `bytes<N>` its bytes as lowercase hex (a `str` without its length). The gate gives the core only the inputs and
compares what it writes with the record's outputs. A vector that differs names the entry, and its `line` is the first
record that differs, counted from 1.

A call is one line: the entry's name, a tab, and the inputs as one JSON array; the core writes the entry's name, a tab,
and the outputs as one JSON array. In each example below, the first line is the call and the second what the core
writes for it.

A record of `atoi` (`str` in, `i32` out):

```text
atoi	["202d3132"]
atoi	[-12]
```

A record of `sqrt` (`f64` in and out: 4.0 is the pattern 0x4010000000000000 and 2.0 is 0x4000000000000000, each
written as the decimal unsigned integer of its 64 bits, never as a JSON number with a fraction):

```text
sqrt	[4616189618054758400]
sqrt	[4611686018427387904]
```

A record of `load_sequence` (`u32`, `i32` in; `bytes40`, `bytes16` out: each `bytes<N>` is one JSON string of exactly
2N lowercase hex digits, the bytes in memory order, so each 4-byte integer in it is little-endian):

```text
load_sequence	[0, 3]
load_sequence	["01000000020000000000000003000000040000000500000006000000070000000800000009000000", "523c0000e84c00005f6e0000c34b0000"]
```

A record of `rand` (`u32` in; `bytes40000` out, one string of 80000 hex digits, shortened here after its first 32 bytes):

```text
rand	[0]
rand	["26000000271e0000f65200008509000097220000152e0000ad2000001d7e0000..."]
```

A `str` output is written as its bytes in hex too, without its length, as a `str` input is (`itoa` of `[-12, 10]`
writes `["2d3132"]`).

### files

The gate judges the core as `tools/filesgate.py check --loader CORE` does (`docs/files-gate.md`), so the core answers
the files gate's calls as a loader does, and reports the files gate's groups (`formats`, `listing`, `lookup`,
`mounting`, `reading`, `malformed`, `cob`, `gaf` and `3do`) under `files` in the result, with the files gate's own
verdicts. When the files gate can't run (its exit status 2: its vectors can't be read or its fixtures don't rebuild),
the group is `failed`, with the files gate's message as its `reason`.

### raster

The group is run as `CORE raster --game DIR CALLS OUT`, where `DIR` is the retail game directory of the gate's `--game-dir`
(its archives, as the game reads them). The directory is read-only for the core, and the gate gives it to the core for this
run alone ("The sandbox", below). It is the only retail data the gate gives a core: it is never in the inputs directory,
the kit, a vector or the core's own tree. One vector for each scenario that has a stored display list and a `frames` line
(`docs/frame-dump.md`) is judged, and the vector is named after the scenario; its calls are one `draw` for each tick of the
`frames` line, in ascending order. The gate puts the stored list of each scenario in the inputs directory, unpacked, as
`raster/<scenario>.txt` (`docs/display-log.md`, "The display list": the format, the `picture` lines, the areas and the
order of the items are there).

| Call | Arguments | Value |
| --- | --- | --- |
| `draw` | `LIST TICK [WIDTH HEIGHT]` | `[palette_sha256, pixels_sha256]` |
| `frame-dump` | `LIST TICK [WIDTH HEIGHT]` | the frame as one lowercase hex string |

`LIST` is a path relative to the current directory, `TICK` the tick of a frame of that list (decimal). `WIDTH` and `HEIGHT` (decimal) are the size of the `screen` target and so of the frame: they are given for a scenario whose `screen` line names a size other than 640 by 480 (`docs/scenario-format.md`, section 3.7), and left out for the others, which are 640 by 480. A frame is the
first frame of the list with that tick (a frame dump is taken at the first frame of its tick; later frames of the same tick are redraws). The core draws, on blank targets and with the game's data,
the default software rasteriser at 640x480 (or the size of the call) in 256 colours: from the first call of the run, every frame of the list up to
and including that frame; on a later call of the run, the frames after the one the previous call stopped at (ticks ascend
within a run, and a run starts from blank targets). It then answers the frame of the `screen` target as the frame dump
writes it (`docs/frame-dump.md`, "Files"), the mouse cursor left out. `draw` answers the lowercase hex SHA-256 of the 1024
palette bytes and the lowercase hex SHA-256 of the width x height pixel bytes (the `WIDTH x HEIGHT` bytes, 307200 at 640x480, top row first, no
padding). `frame-dump` starts from blank targets again and answers the whole file image (header `BTFR`, version 1, the
tick, 1024 palette bytes, the pixels) as one lowercase hex string of 616480 digits at 640x480 (2 x (1040 + `WIDTH x HEIGHT`) at another size), with no separator.

The gate compares each `draw` answer with the stored hashes (`reference/core/raster.json`, made from
`reference/frames/` by `tools/coregate.py record`, which runs no engine; `tools/displayreplay.py` is what shows that the
stored lists draw the stored frames). The calls of a `frame-dump` run are written with the others before the core first
runs, and the core runs them only for the first tick of a vector whose hashes differ or are missing, and only when the
vector's `draw` run did not fail. The gate then compares the frame the core dumped with the stored frame on the host, and
adds to that vector's entry in `vectors` (beside `status`, `line`, `call` and `value`) a `where`:

| `where` | When |
| --- | --- |
| `{"part": "header"}` | the first 16 bytes differ (size, tick or version) |
| `{"part": "palette", "entry": N}` | the palette differs; `N` (from 0) is the first entry whose four bytes differ |
| `{"part": "pixels", "item": K, "kind": KIND, "x": X, "y": Y}` | the pixels differ (below) |

For the pixels the gate takes the set of differing pixels of the frame. `item` is the number `K`, from 1, of the first item of
the frame in list order whose area on the target `screen` holds a differing pixel, counting the frame's items as
`docs/display-log.md` does (the `picture` lines and the frame and cursor lines are not items), `kind` is that item's kind, and
`x`, `y` the first differing pixel in reading order inside that area. When no item's area holds one, `item` and `kind` are
`null` and `x`, `y` are the first differing pixel of the frame. The first item of a frame that holds a pixel is often an early,
large one (the `clear` of the screen, a `terrain`), so `item` says where to start looking, not what drew the wrong pixel.

The gate never reports a palette index, a colour or any other value of a stored frame, in `result.json`, in a message or in a
log: only the part, the entry number, the item and the position. A `frame-dump` that is not one lowercase hex string holding a
frame file of the size its header states makes the vector `failed`, with a `reason` that gives no data. A `frame-dump` run
that fails, or writes no line, leaves the vector `differs` without a `where`.

**Held-out frames.** The gate judges every scenario of the group. The kit holds the stored frames and the raster vectors
only of the scenarios not listed in `data/raster_heldout.csv`, so a core that stores the kit's frames has no answer for the
others: it must draw them. The lists of all scenarios are in the kit. A scenario keeps its side once its frames are
stored, so that no frame the kit has shown becomes held out and no held-out frame moves into the kit: each recording that
stores the frames of new scenarios is one batch of `tools/test_coregate.py`, and every second of a batch by name is listed.

**The game directory without `--game-dir`.** `tools/coregate.py` takes `--game-dir DIR` (the broker forwards its own). A
default run without it reports `raster` as `not_judged`, as it does `play`, and the group does not count in the verdict. A
run that asks for the group (`--group raster`) without one reports it `failed`, with that reason. `--trusted` answers the
group from the stored frames (the adapter is the oracle), so the group of a trusted run is trivially equal and says nothing
about the lists; `tools/displayreplay.py` checks them.

### raster-made

The group is run as `CORE raster-made --game DIR CALLS OUT`, where `DIR` is a game directory the gate builds, with no retail
byte: `tools/rastermade.py` (standard library only, with `tools/filesfixtures.py`; both are in the kit) makes it from text,
and the gate checks it against `reference/rastermade/fixture.json` before the run. Unlike the retail directory of `raster`,
it is in the inputs directory, as the files gate's fixtures are, so the group is judged in every run and needs no
`--game-dir`. It holds a palette with its four tables (`palettes\PALETTE.PAL`, `.ALP`, `.SHD`, `.LHT`, the tables built by the
rules of the display spec, so a core that reads them and one that computes them get the same bytes), five 3DO models under
`objects3d` (a sixth, `madeorder`, for `model-archive-order`), three texture archives under `textures`, `made.ufo`, an archive that holds
`objects3d\caf\xe9.3do`, and `made2.ufo`, an archive whose `textures` directory stores `zord.gaf` before `aord.gaf`.

The calls, the values and the judging are those of `raster` ("raster", above): one vector for each list, named after it, with a
`draw` for each tick of its frame lines, and `frame-dump` for the first tick that differs, with the same `where`. The lists are
in `reference/core/raster-made/<name>.txt`, in the inputs directory as `raster-made/<name>.txt`, and every one is a single
frame of tick 20 whose steps are 20 (so the clock of an animated texture is 20): it clears the screen to colour 3 and draws the
items below. The expected values are not from the stored frames of a scenario: `tools/coregate.py record raster-made --game-dir DIR`
has the in-repo engine draw each list twice over the fixture (the engine's display replay, "The replay" of
`docs/display-log.md`, with the fixture's files placed in the game's copy, where the disk is searched before the archives, and
the fixture's palette), requires the two frames to agree, and stores them under `reference/rastermade/frames/` (xz) beside the
hashes of `reference/core/raster-made.json`. `--trusted` answers the group from those frames, so a trusted run is trivial and
says nothing about the lists. Every `model` item of these lists has its world position at `(x - 128, 0, y - 32)` pixels
(in 16.16), so that the scroll of the frame is 0 and no `terrain` item is needed (the fixture holds no map); the ground
height under a model with no `terrain` item is then 0 and the sea level 0. The replay reads the scenario's real map for those
cells, which the made game directory does not hold, so the frames depend on that map and are not hermetic in that respect.

| Vector | What it reaches |
| --- | --- |
| `model-noz-unit` | a model with no `z` and `build` `00000000`, a unit (`draw` `-`): one with a kept and a live piece, one with live pieces only and turned |
| `model-noz-structure` | the same for a structure (`s`): the lit kept picture and its shadow, live pieces of a structure |
| `model-noz-moving` | `m` on a unit and on a structure (`sm`) |
| `model-noz-structure-h` | `h` on a structure (`sh`), where the shadow is the silhouette, and on a unit |
| `model-noz-cache` | `cache` `-` (no kept picture), then `n` and `k` for one key |
| `model-noz-cloak` | `cloak` 1 on this path, a unit and a structure |
| `model-noz-animated` | an animated texture on a live piece, with `m` (the frame of the clock) and without (frame 0) |
| `model-noz-lit-textured` | the lit textured fills of a structure's kept piece and live piece, where the shade rows of the face's vertices, interpolated across it, are applied to every texel; they run on the doubled picture, which has a depth plane, so this is not Q5.7 of the display spec (a lit textured fill into a picture with no depth plane), which the `model-letters-a` list reaches |
| `model-noz-wide` | Q5.6 of the display spec: a texture 128 wide into a picture with no depth plane, whose spans are drawn twice, in the plain fills (a unit's kept and live piece, and the live piece of a structure) |
| `model-noz-cargo` | a `cargo` item after a model on this path |
| `model-disk-order` | a texture named in two archives of the `textures` directory, `armx.gaf` and `arm_x.gaf`, which the build writes in the order opposite to their names (a listing of the disk sorts by name with the letters folded to upper case, so `armx` comes first and its picture is the one drawn: `docs/files-gate.md`, "The order of a disk listing") |
| `model-high-byte-name` | a model whose name holds the byte 0xE9, `caf%E9`, which only an archive can hold on every host |
| `wrap-polygon` | `polygon` items whose edges span 40000 pixels, so that `(xb - xa) << 16` does not fit in 32 bits |
| `wrap-line` | `line` items whose ends are 30000 or more pixels from the screen, so that the products of the clip wrap |
| `wrap-circle` | `circle` and `circle_dashed` items whose radius is 39800 to 50300 and whose centre is far outside the screen, so that the points of the 32 lines and the products of their clipping do not fit in 32 bits |
| `model-noz-structure-hv` | `v` with `h` on a structure (`shv` beside `sh`, `sv` and `s`, with kept pieces, and with kept and lit pieces) and on a unit (`hv` beside `h`, `v` and `-`): `v` stops the silhouette, so `shv` is neither `sh` nor `sv` |
| `model-noz-lit-rows` | a lit (piece state 4) textured fill of a structure, a texture 64 and one 128 wide, at three turns and four lights, so that the shade row is not 15 and a host that writes the raw texel differs on each of the twelve models |
| `model-archive-order` | a texture named in two archives of one archive's `textures` directory, stored in the order opposite to their names: the first stored (`zord.gaf`, colour 90) is the picture drawn, and a listing sorted by name draws the other |
| `wrap-polygon-outside` | `polygon` items whose corners are all left (or all right) of the area, with edges longer than 32767 pixels: the extent test of the fill leaves them out and draws nothing, where a host that fills them draws the columns the 32-bit wrap puts inside the area; a third item with one corner inside the area is drawn |
| `dither-wide` | `dither` over areas up to 360 pixels wider than the 640-pixel target, with a width of 0, 1, 2 and 3 mod 4 and both phases: the area is cut to the target, and nothing lands on the next rows |
| `model-structure-shadow-again` | a structure's `k` item with `r` after an `n` item of its key at another turn: the shadow is made again from the `r` item's own turn, drawn for it and kept for the next `k` item of the key (the last item), where a host that keeps the shadow the key had draws another shadow; the kept picture is not changed |
| `model-structure-picture-again` | the same with `rp`: the kept picture is made again from the `r` item's turn as well, used for it and for the next `k` item of the key, so that those two draw another picture than in `model-structure-shadow-again` |
| `polygon-side-turns-back` | a `polygon` of six corners whose left side goes up between two edges that go down, so that more than one edge of the side has some rows: the side's records are matched to the rows in the order the walk gives them, which differs from taking, at each row, the record of the last (or the first) edge that has the row, and from taking the edge that has the row once the side is ended at the first corner of the greatest `y`; it cannot differ from numbering the records in walk order after that end, which gives the same records |
| `quad-side-turns-back` | the same for a `quad` with a single corner of the greatest `y` (a texture of the made `textures/madetex.gaf`, the whole picture mapped), where the records also carry the source position; it judges the same readings as `polygon-side-turns-back` |
| `model-noz-cache-build` | a `model` item with `cache` `-` and `draw` `-` (no picture) whose `build` is not `00000000`, and a `cargo` item after it, twice: the item's own pieces are drawn live as with a `build` of `00000000`, with no build effect, and the cargo draws nothing |
| `shard-flat` | `shard` items whose face is `#<colour>` (a face of one colour), in two turns and two colours |
| `model-letters-l`, `model-letters-lz` | a structure with `l` (`sl`, and `slz` with a depth plane) over five models (flat faces, a texture 64 and one 128 wide, lit or not): the plain doubled picture of a `cache` `n` item, a `k` item with the same letters and a `k` item with the letters of the other state (`s`, or `sz` with a depth plane: both options on), which draws the picture as it was made |
| `model-letters-a`, `model-letters-az` | the same with `a` (`sa`, `saz`): the lit picture at its own size, with no depth plane when there is no `z` (a shaded flat fill takes its shade row, Q5.6 for a texture 128 wide, Q5.7 for a lit textured fill) |
| `model-letters-la`, `model-letters-laz` | the same with both letters (`sla`, `slaz`): the plain picture at its own size |
| `model-again-r-noz-1`, `model-again-r-z-1` | an `r` item (shadow made again) that carries `l` or `a`, after an `n` item with the other letters, with and without `z`: the letters change nothing of the shadow or of the kept picture |
| `model-again-p-noz-1` to `-3`, `model-again-p-z-1` and `-2` | a `p` item (`srp` with the letters `l`, `a` or `la`, or none) after an `n` item of the other state, with and without `z`, on textures 64 and 128 wide: the picture is made again with the `p` item's letters, and the next `k` item draws it |
| `model-k-other-path` | a `k` item over a picture made by an item of the other path (`sz` and `s`, `z` and `-`, both ways): the path follows the picture; the four `k` items that draw a model of two pieces tell the paths apart by 2 pixels each (for the two over a picture with no depth plane, only against a plane like that of a picture made with `sz`), the four that draw a model of one piece do not |
| `model-k-over-cargo` | a `k` item (`z`, `-`, `sz` and `s`) over the picture a `cargo` item made (the frame is the same on either path) |
| `model-letters-build` | `l`, `a` and both on a structure with a `build` of 0.5 and 0.2 (flat faces, a texture 64 and one 128 wide): the build effect on the plain, own size and plain own size pictures |
| `model-k-path-live` | a `k` item over a picture of the other path in the four directions (`sz` over `s`, `s` over `sz`, `z` over `-`, `-` over `z`), with a live piece (`turret`, state 5) moved down into the kept picture (move `0 -14 0`) or behind it (`0 -4 -12`): the depth plane path hides the part of the piece inside the picture and the other path draws the whole piece over it, so the frames of the two paths differ (in `model-k-other-path` they differ by 2 pixels in the four items of two pieces) |
| `model-k-path-sea` | the same four directions with kept pieces only and the item below the sea level (`wy` is -6 pixels, and -10 pixels with `t`; the sea level of the replay's map is 0): the depth plane path cuts the picture's low pixels, or tints them for `t` (the viewing player's own), and the other path draws the picture whole |
| `model-k-cargo-path` | a `k` item over the picture a `cargo` item made (a carrier with `z` or `sz`), with a live piece sunk into it or the item at -6 pixels, and the letters `z` and `-` or `sz` and `s`: the picture a `cargo` item made takes the depth plane path whatever the letters of the `k` item, so its frame is the depth plane path's in both |
| `model-cargo-drops-shadow` | a structure's `n` item (`s`) whose key then has a `cargo` item with `cache` `n` (a carrier with `z` or `sz`), and a `k` item with `s` of the key at another turn: the `cargo` item replaces the picture and drops the key's shadow picture, so the `k` item makes the shadow from its own turn; the last key has no `cargo` item, and its `k` item draws the shadow it kept |

Input that the game never meets is not here: an oversized shadow, a malformed 3DO, `lz77` output past its size, and a bound
per item are left to Milestone 3 (#392), and the gate's 120 second limit is the only bound.

## The scenario mode

```sh
CORE play --game DIR scenarios/NAME.txt --out play/NAME
```

plays the scenario `NAME` of `reference/scenarios/` (`docs/scenario-format.md`) in a test-mode run and writes its files into
the directory after `--out`, which exists and is empty. `DIR` is the retail game directory of the gate's `--game-dir`,
given as for `raster` ("raster", above): read-only, and the gate gives it to the core for this run alone. The scenario file
is one of the gate's inputs, copied to `scenarios/NAME.txt` of the inputs directory, and `DIR`'s data is what the match
loads. Each run has a limit of 900 seconds, and any other failure is as in "How a run can fail", with `failed` for the whole
scenario. A run that exceeds the limit is `failed` and its directory is never read (the gate only looks whether it holds a
`trace.txt` or an `events.txt`), though the core may go on running in the machine until the gate run ends and deletes it:
that changes no verdict, since the gate takes a file of a core on trust for nothing but its comparison with the stored one. After 3
runs have timed out the gate stops the group: the scenarios it has not started are `failed` (`not run: 3 runs timed out`), so a
core that hangs on every scenario costs the gate about 15 minutes, not one limit for each scenario.

**What the core writes.** Each file is a kind of the group, and the gate judges a kind by the stored file of the same
scenario:

| Kind | File | Compared with | How |
| --- | --- | --- | --- |
| `trace` | `trace.txt` (`docs/trace-format.md`, section 2) | `reference/traces/NAME.txt` | the `tick` rows against the `state` column of the digest (section 9), one tick at a time: the first tick whose row differs, or is missing or extra, with `field` `state` (`tick` when the tick numbers differ). The other rows are not read |
| `events` | `events.txt`: the digest of the sim event log (`docs/events-log.md`, "The digest"), not the log | `reference/events/NAME.txt` | the two header lines and the `tick` lines, as `--end-of-tick` of that page does; the core makes the digest itself (the gate does not see its log), and the lines of the runs are not compared, so the phase of an event is free and the core may leave those lines out. The first line must be `bt-event-digest 2` |
| `display` | `display.txt` (`docs/display-log.md`, "The digest") | `reference/display/NAME.txt` | the two header lines and, for each frame, its number, tick, count and `set`; `ordered` is not compared |
| `sound` | `sound.txt` (`docs/sound-log.md`) | `reference/sounds/NAME.txt` | line by line, as the presentation gate judges a module's sound requests: a stamp the frame allows, and the tail and the scripted build-queue requests left out ("The sound log", below) |
| `ui` | `ui.txt` (`docs/ui-log.md`) | `reference/ui/NAME.txt` | line by line, byte by byte |
| `commands` | `commands.txt` (`docs/commands.md`, section 2) | `reference/commands/NAME.txt` | the interface records decoded (section 2.1, `tools/interfacelog.py`) against the stored ones, line by line. A scenario with no stored file has no `input` line, and its decoded records must be none (`bt-interface 1` alone). The records of the kind that `reference.py`'s `COMMANDS_LEFT_OUT` names for a scenario are left out of the decoded ones, as the trace gate leaves them out (`ui-console-unit-at-cursor` and `ui-console-wildcard-edge`, the UNITS_CREATE of a chat line, which the reference does not record, #1840). The scripted lines are not compared |
| `setup` | `setup.txt` (`docs/scenario-format.md`, section 3.6) | `reference/setup/NAME.txt` | byte by byte, for the scenarios the menus start (`frontend 1`), the only ones that store one; for the others the file is not judged |

`trace.txt` and `events.txt` are the core's own, the files of a core without the presentation module. A core that plays
with the presentation module also writes the other five. A file a core does not write is `not_judged` for that kind (and a
kind is `not_judged` when no scenario judged it), never `differs`, so a core without presentation is judged on traces and
events alone. A missing `trace.txt` or `events.txt` is `failed` (`no trace.txt`). A file that is not a regular file (a
link, a directory), is larger than 64 MiB (the largest the in-repo engine writes is a `trace.txt` of 15.6 MiB, and the largest events digest is 6.2 MiB), has more than 4 million lines (the largest, a `trace.txt`, has 0.54 million) or is malformed (a `bt-trace` file with a row that is none, an `events.txt` whose first line is not `bt-event-digest 2`, a `commands.txt` that does not decode) is `failed` for that kind, with the reason.

**The sound log.** A presentation module's sound requests (`SoundCalls`) carry no tick, so a core can stamp a request only with the tick of the frame in which the module made it, and the last pass of a run draws no frame and so makes no call. The stored `reference/sounds` are the engine's own: each request is stamped with the tick when the engine made it, and the requests of the last pass are kept. The gate therefore judges a core's `sound.txt` as `docs/presentation-gate.md` judges a module's sound requests ("The four scopes", `sound`, and "Known gaps of the recording"), with the same code (`tools/presentationgate.py`), taking the frames and the tail from the scenario's stored recording (`reference/presentation/NAME/scopes.txt.xz`, `docs/presentation-recordings.md`), which is not given to the core. The lines are compared one by one, in order, and:

- **A stamp** may differ from the stored one on a line that is equal otherwise when both are the tick of a frame or the tick before it, or when the core's is the tick of the first frame at or after the stored stamp, or of the first frame strictly after it (`ai-react`, `view-steps`: a request stored at tick 13 with frames at ticks 12 and 15 is stamped 15 by a core). Any other stamp differs, and so does a request the core lacks or one it adds.
- **The tail** is left out: the stored requests made after the last frame, whether the recording's `tail` counts them or counts them nowhere (the run of `ui-dialogs`, which quits), and the lines of the core's file stamped after the last frame's tick. A core writes no tail. `ai-react` has two requests at tick 600 and its last frame is at tick 599, `view-steps` three at ticks 118 to 120 and `console-iwin` one at tick 30.
- **Scripted build-queue requests** are left out of the stored log only: as many `play ADDBUILD` lines stamped at the tick of an `order ... qbuild` of the scenario as there are such orders at that tick whose unit is not the viewer's (`local_player`, 0 when unset) or whose build is a stockpile weapon's (`MAKENUKE`, `MAKEANTI`). The cause holds for a core as for a recorded module: the script's order reaches the core's simulation directly, and the module sees a build queue only of a unit of the viewer's view, so a request it makes from a frame's inputs is never the one of such an order. A core's own line at that tick is a difference. The qbuild of a viewer's unit is compared (`orders-factory`, `orders-air` and `units-transport` leave out nothing).
- **The harness's `stop_all` of tick 0 in a run the menus start** (`frontend 1`) is not left out. The presentation gate leaves it out because its test host makes a `stop_all` in frame 2 of such a run that the stored log has not (the stored one is the game's, at the match load); no host of that kind stands between a core and its sound log, which is the module's own calls, so a `stop_all` the core adds in frame 2 is a request the reference does not have, and differs.

The vector `play/NAME/sound` is `equal` or `differs` as any kind is, and has the field `left_out` when the comparison left something out: a count of each kind, as in `1 tail request left out` or `2 scripted qbuild requests left out` (the stored requests are never in the result). `line` is the line of the core's file, the stored lines that were left out not counted. The in-repo engine of a `--trusted` run is not a module: it plays the script itself and writes the tail the stored log has, so for it no scripted qbuild request is left out, and its file is cut of the same number of last lines as the stored log's tail. A scenario with no stored recording in `reference/presentation/` cannot be judged: the gate stops with `coregate: no stored recording for NAME`. The 170 scenarios of the group (98 judged, and 72 played only with the presentation module) all have one; the recordings are release assets and not in git, so a checkout fetches them first (`uv run tools/recordings.py fetch`).

**The scenarios.** The gate plays every scenario that `docs/commands.md`, section 7, marks `judged`. A core that plays with the
presentation module is also played on the scenarios that section leaves out only for their `input` lines (the scenarios
with an `input` line and no `save` or `load` line, among them the ones the menus start): the gate plays them after the
first, when the core wrote a `display.txt` for any of them, and otherwise leaves them unplayed. The scenarios that save or
load a game are not played. `--scenario NAME` (repeatable) plays only the scenarios it names, of either list.

**The result.** `play` is `equal` when every kind judged is, else `failed` when one is, else `differs`. Its entry in
`groups` has `vectors`, the number of scenarios played, and `kinds`: by kind, the `status` and the number of `vectors`
judged (a kind judged by no scenario is `{"status": "not_judged"}`). The vector `play/NAME/KIND` has `status` and, for
`differs`, the `tick` where it is known, the `field` that differs (`state` for a trace; for a digest, `tick`, `phase`, `count`,
`ordered`, `set`, `frame` or `header`; otherwise `line`), the `line` of the file (every kind but the trace), and `value`, what the core wrote
there (`missing` for a line it lacks). A `sound` vector also has `left_out` when the comparison left requests out ("The sound log"), and a `commands` vector when it left records out, as in `3 UNITS_CREATE command(s) left out`. For `failed`, `reason`; a run that failed has the vector `play/NAME` with it.
The stored value is never in the file. An `events` vector that differs at a tick also has `kinds`, a list of `[A, B, hash]` with the core's optional lines of that tick (`docs/events-log.md`, "The lines of the kinds"), when the core wrote any `kinds` line; the verdict never depends on it.

**Explaining a difference of the events.** The events of a scenario can differ in `ordered` with equal state (the digest says only that an order moved at a tick). `uv run tools/coregate.py --explain-events NAME --game-dir DIR --out OUT` reads `OUT/result.json`, plays the reference build of the scenario's stored trace (`--reference-dir` names a built one), and prints, for the first tick that differs, each pair of kinds whose order counts and whose projection holds two different records (the others cannot differ) with the number of the tick's records of the pair, how many of them differ from one another, the reference's projection hash and the core's. A core with `kinds` lines gets the first differing projection named; one without gets `module side has no per-kind digests` and the reference kinds whose order can have moved (a projection of two different records, the only place an order can differ). The report of a run prints the command under each events vector that differs. The mode changes no verdict and no stored file. It plays the reference with Wine, so it needs the retail `orig/TotalA.exe` in the checkout, and a `build/playtest` directory on a file system that allows `cp -al` (a link to a directory elsewhere works), or the copy of the Wine prefix fails.

A core that has no scenario mode answers each run with nothing (or an error). When `play` was not asked for by name
(`--group play`) and no run, whatever its exit status, left a `trace.txt` or an `events.txt`, the group is `not_judged` with a `reason`, and the
gate's verdict is that of the other groups; with `--group play` the same core is `failed`. A core that has a scenario mode and
crashes on every scenario after writing one of the two files is judged, and `failed`.

The gate needs `--game-dir` as `raster` does: a default run without it reports `play` as `not_judged`, and the group does not
count in the verdict; `--group play` without it is `failed`, with that reason. `--trusted` plays the scenarios with the in-repo
engine, so the group of a trusted run is the engine equal to its own stored data.

**Made scenarios.** `reference/playmade/scenarios/` holds scenarios of the play group that are not in `reference/scenarios/`: files the reference's reader accepts and a reader of text lines might refuse (the files of `parse_reader`, above). The group plays them with the stored ones, as `CORE play --game DIR scenarios/NAME.txt --out play/NAME`, and the core must exit with status 0. Only the `trace` and `events` kinds are judged, against `reference/playmade/traces/NAME.txt` and `reference/playmade/events/NAME.txt`, which the in-repo engine wrote (`uv run tools/coregate.py record playmade --game-dir DIR`, two runs that agree). A made scenario has no recording and no presentation files, and is not in `docs/commands.md`. A file that the reference refuses stays a `parse` vector of `engine_setup` (status 2, with the line).

The other made scenarios judge the pathfinding module's `SetSearchScale` slot, which `console-units` calls with the scale the base weight already has, so that no stored scenario can tell the slot from a call that does nothing. Each of `search_scale_default`, `search_scale_up`, `search_scale_down`, `search_scale_zero`, `search_scale_negative` and `search_scale_wrap` has the seeds and the lines of the others except one: `+search 0 SCALE` at tick 10 (no step count, so only the scale changes), with SCALE 1.5, 3.0, 0.5, 0, -1.5 and 20000.0. Eight kbots spawned at tick 5 are ordered across the map from tick 160, after the refresh of the heuristic weights, which the pathfinder makes every 150 ticks, at tick 150, so the weights the searches use come from the scale. The scale is stored as given, with no clamp: 0 and a negative scale give weights of 0 and below, and 20000.0 gives weights that wrap 32 bits. The pathfinder's own state is in no trace row, so each scenario's trace and events differ from `search_scale_default` from the first search after the refresh, through the waypoints the searches leave. The call of `SetSearchScale` while no pathfinder region is set (after `Shutdown`) is judged by no scenario: a match has a region from its load to its end, and no console line runs outside one.

### What judges a load

The load of a match (`docs/module-abi.md`, section 18; the order is `docs/schedule.md`, "The load") is judged twice, and by
nothing else.

- **A core that plays a match: `CORE play`.** The match a scenario starts is loaded by the core from the game directory
  (`--game`), and the verdict is the traces and events above. Tick 1's `tick` row hashes what the load leaves in the
  block (the unit and weapon definitions with their damage tables, the mission record, the move classes, and the map and
  features of the world sections: `docs/trace-format.md`, sections 8.18 to 8.20), and every later row what the load made
  the tick read. A load that differs shows as `state` at tick 1, or at the first tick that reads it. The core's load
  is judged the same whether the load is the engine's native code or the modules'.
- **A module: a recorded load of its subsystem.** A subsystem's load-class slots are recorded as the first calls of its
  load recording (`tests/replay/loads.json`: one recording of each subsystem that has load slots, the others starting after the load), in the order of the load, each with the files it read (name, size and sha256, never the bytes, which the
  gate serves from the `--game-dir` as `raster` does). The module is judged on the block it writes (the `w` lines), its
  imports in order (queries aside), the payloads of its `Emit`, its draws from the load stream and its results. It is not
  judged on the bytes of the load region or on what `LoadAlloc` returns, and not on how often it is called. That is the
  verdict of a module that loads before any core runs it (`docs/module-abi.md`, section 15, the recordings route), and
  the `host` group's vectors judge the host's side of it: `LoadAlloc` inside a load, outside one and past the region's
  size, the reset of the region when the next match loads, and the seal of the load data (`load_data: the load data changed at tick k`).
- **A module with a layout of its own.** A module that loads its data into a layout of its own is replayed with its own
  load slots, so that it is judged on the recordings after the load too: before the first call of a recording that has
  script files and no `LoadScript` call, the replayer calls the module's `LoadScript` once for each file, reading it from
  the `--game-dir` and checking it against the recording by size and sha256, and restores `UnitDef.data` to what the module
  wrote. A pointer into a table the module built (a frame table, the names of a damage table) is judged by which fields
  share it, and a pointer to its script by the holder that the load call made it for, never by an address or by bytes
  (`docs/replay-format.md`, "A module's own load").

What nothing judges: a unit type no scenario builds, a model or a script nothing reads, the contents of the load region, and
`LoadAlloc` inside a reload (`docs/module-abi.md`, section 18.6): a recording does not mark a reload, so its calls at a tick
above 0 are outside a load for a core that replays it.

## Running a core the gate doesn't trust

**The form.** A core is one file: an x86_64 Linux executable (ELF, 64-bit, little-endian, machine 62), statically linked
(musl), so that it needs nothing of the machine it runs in but the kernel. It is built in the clean-room image
and comes with the wind_meteors module the `host` group runs it against.

**The sandbox.** The gate runs it only inside a microVM of that image, the sandbox of the clean room, never on the host:

- one machine for the gate run, with no network device, made from the clean-room image;
- one directory of the host shared with it, at the same path inside the machine: the inputs directory, the core and its
  module, and the files the core writes;
- with `--game-dir`, the retail game directory, mounted read-only at `/game` in that machine (the core is given that path, whatever the host path holds), for the gate run alone
  (the raster and play groups). It is checked apart from the share: it exists, is a directory, has no colon in its path, and neither
  holds, lies inside nor overlaps this repository, the share or a forbidden home path (`~/.ssh`, `~/.config/gh`, ...), except
  that it may be `~/.ta` or inside it. Nothing else of the host is visible in the machine;
- each run of the core is one command executed in the machine, with a time limit of 120 seconds;
- the gate writes every input, the calls of every vector included, into the shared directory before the core first
  runs, and nothing after. It reads each `OUT` without following a link the core made, through descriptors of the
  inputs directory taken before the first run, and compares it with the stored vectors on the host. The stored values
  never enter the machine, and only `result.json` crosses back to the clean room, as for a module
  (`docs/module-abi.md`, section 15).

**How a run can fail.** Each run of a vector gets one of these, and the others of its group still run:

| What the core does | The vector's verdict |
| --- | --- |
| exits with status 0 and writes a line for each call, or stops at an error that ends the run | `equal` or `differs`, by comparison |
| writes fewer lines than the stored vector has, and exits 0 | `differs`, at the first missing line, with the value `missing` |
| crashes, or exits with a status other than 0 | `failed`, `reason` `exit status N` (a signal is reported as its negative number), followed by `: ` and the start of what the core wrote to its standard error (its whitespace collapsed, cut to 256 characters) when it wrote any |
| runs past the time limit | `failed`, `reason` `timed out after 120 s`; the gate stops waiting for it, and the machine is deleted at the end of the gate run |
| writes no `OUT`, or a line that is not a call name, a tab and JSON | `failed`, `reason` `no output file` or `malformed output: ...` |
| leaves at `OUT` something other than a regular file (a link, a directory, a pipe), or replaces a directory on its path with one | `failed`, `reason` `OUT is not a regular file` |
| writes an `OUT` of more than 256 MiB | `failed`, `reason` `OUT is larger than 268435456 bytes` |
| can't be started | `failed`, `reason` `could not start the core: ...` |

**The mailbox.** Through the mailbox of the clean room, a request is `outbox/ID/core` (the executable),
`outbox/ID/module.wasm` (its wind_meteors module) and `outbox/ID/ready`, and the answer is `inbox/ID.json`, the
`result.json` below. A request with a `subsystem` file is a module request (`docs/module-abi.md`, section 15). The broker
runs every core request in the sandbox. Running a core directly on the host is only for the in-repo engine's adapter,
which is trusted, and `tools/coregate.py` does it only when told so with `--trusted`.

## The verdict

```sh
uv run tools/coregate.py CORE --sandbox IMAGE --module MODULE.wasm [--game-dir DIR] [--group G] [--out DIR]   # a submitted core
uv run tools/coregate.py [--game-dir DIR] [--group G] [--out DIR] --trusted                                   # the in-repo engine
```

writes `DIR/result.json` (default `build/core-gate/result.json`) in the fields of `docs/module-abi.md`, section 15:

| Field | Meaning |
| --- | --- |
| `format` | 1 |
| `verdict` | `equal`, `differs`, `failed`, `not_judged` or `refused` |
| `suite` | `core` |
| `core` | `sha256` and `bytes` of the core (absent for the in-repo engine) |
| `kit` | `interfaces` and `reference_traces`: the newest `interfaces-v*` and `reference-traces-v*` tags |
| `seconds` | wall time of the run |
| `message` | with `refused`: why the core was not run |
| `groups` | by group: `status` and the number of `vectors`; `files` also has `groups`, the files gate's own groups, or a `reason` when the files gate could not run; `play` also has `kinds`, by kind of file, and is `not_judged` with `raster` in a default run without `--game-dir`; each of them is `failed`, with a `reason`, when asked for without one; a group other than `play`, and a files gate group, whose every vector failed also has a `reason`, `all N vectors failed, the first with: ` and that vector's `reason` |
| `vectors` | by `<group>/<vector>` (the files group's as `files/<group>/<vector>`): `status` and, for `differs`, `line` (the first call that differs, from 1), `call` and `value` (what the core wrote, or `missing`), and for a `raster` vector whose frame the gate compared, `where` ("raster" above); a `play` vector is `play/<scenario>/<kind>` ("The scenario mode", above); for `failed`, `reason` |

A group is `failed` when one of its vectors is, else `differs` when one differs. The verdict is `failed` when a group
is, else `differs` when one differs, and a `not_judged` group does not count, so the verdict is `not_judged` when no group was judged. The verdict is `refused` when the core is not an
x86_64 Linux executable or the sandbox could not start, and then `message` says which and there are no groups. A
`value` is what the core produced; the stored value is never in the file.

Exit status: 0 when every judged group is equal, 1 when one differs or failed, 2 when the core was refused or the gate
could not run (the vectors can't be read, or neither `--sandbox` nor `--trusted` was given).

## The freeze

The human froze the core's five headers at their `interfaces-v35` majors until a clean-room core passes this gate
(#1042, 2026-11-25): `services.h` 4, `rand_stream.h` 1, `state_writer.h` 1, `sim_events.h` 1 and `files.h` 3. Minors
(additions) still land. What the headers mean is frozen too (how `Emit` picks an outbox, sim event order, the order of
random draws, what `WriteState` hashes), and that shows in the stored vectors, so they are frozen as well.

`data/frozen_interfaces.csv` holds one row per frozen header (`header,major,decision`), and CI enforces it:

- `tools/abidiff.py` fails a header whose major is not its row's, even when the bump would otherwise pass.
- `tools/coregate.py --check-frozen` fails a pull request that changes or removes a vector of
  `reference/core/<group>.json` (by name) or a file under `reference/core/<group>/`, compared with the merge base with
  `origin/moddable`. Added vectors, files and groups pass.

A sanctioned change edits the CSV in the same pull request, and the maintainer checks the citation in review:

- **A major bump** moves the header's row to the new major and sets `decision` to the human's decision (an issue or
  comment link).
- **A re-record** adds or edits the row `reference/core/<group>.json` (`major` empty) with a decision. A change to what
  the group judges needs the human; a re-record that only changes a vector's inputs may cite the maintainer when the
  pull request shows the judged value is unchanged. Only a row the pull request adds or edits lets the group change, so
  a row left from an earlier one unfreezes nothing.

Lifting the freeze removes the header rows.

## Known limits

- **The order of the tick** (`docs/schedule.md`) is judged by no group: it needs the modules to run. The scenario mode
  judges it, once enough modules exist.
- **Translating a scripted line into events** is judged only by the scenario mode: a `spawn` or `order` line can't
  become events without the map (its ground height and footprint snapping) and the orders (`GetOrderType`). The
  `commands` group judges what the core itself does with them: the order of delivery, the tick each command precedes,
  and that only outermost publications are logged and counted. The `console` group judges the console lines that need
  nothing but the match setup it states; the others wait for the scenario mode too.
- **The limit of 20 words** of a console line changes nothing any command of the `console` group reads (none reads
  past word 5, and none compares the count of words with a number above 6), so no vector can tell it apart.
- **The radar arena** of `docs/sim-events.md` is judged by no group: its snapshots are written by the logic of
  los_radar, so only the scenario mode reaches it, once los_radar is a module. A core may leave it out until then.
- **A link into a path order** in the hash group: the rule that hashes a `link:` value of 2^31 or more is stated
  (`docs/trace-format.md`), but no dump of the scenarios searched (each scenario at two points, and the order
  scenarios at ten to twenty ticks) holds one.
- **The `node:` pointers** of the pathfinder are in the dumps but in no row (sections 16 and 17 are dumped only), so
  they change no row and no vector judges them: a core need not read them.
- **The stack-depth limit:** the `stack` class is judged by `trap_stack`, which recurses without end, so any limit
  passes it. How deep a module may call before the engine's stack overflows (the host's, not the module's
  `stack_size`, which nothing guards, `docs/module-abi.md` section 2.2) is not judged.
- **The drain of the queue and the arena** (`docs/sim-events.md`): no field a host replay compares is a queue or an arena
  record, and nothing between its calls drains, so the `host` group cannot see that the queue drains and the radar
  arena empties between ticks. The `events` group judges the queue's drain, and no
  group the arena's (the radar arena limit above).
- **The services a module imports** (`docs/module-abi.md`, section 9.3) are judged by the `host` group only as far as
  the recordings call them. Of the import refusals of section 13, the `host` group judges every one but two:
  `returned a buffer other than the one it was given` (`BuildDataPath`) and `returned a weapon outside the sim block`
  (`FindWeaponByName`) are refusals of the result of the engine's own service, and a replay answers each import from
  its recording, which gives the result the engine gave, always the buffer and a weapon of the block. A core checks
  them in its own services, and only the scenario mode reaches them. The glue errors of a slot (`slot <name>: ...`)
  are judged by no group.
- **Hidden state** (section 12) is checked by the module gate on each module. No group of the core gate runs a module
  over ticks with its statics hashed (a replay doesn't check them: `import_stale_handle` keeps a static between calls),
  so a core's own check, and its error text, are judged only by the scenario mode. The same holds for the baseline the host takes again after a load bracket (section 12 of the module ABI).
- **`memory` at 65536 pages** is not judged: `manifest_pages_max` accepts the manifest, but the in-repo engine is a
  32-bit program that can't create 4 GiB of memory, so no vector calls `memory` on it. A core must not need 4 GiB of
  RAM for it (a reserved, untouched memory is enough), since a grader may have less.
- **Numbers above 2147483647** in a manifest are refused as invalid JSON (section 4.1), so no vector holds a larger
  `fuel_budget` or `size_budget`.
- **What the build checks** (`docs/module-abi.md`, section 5.2, "What the loader does not check") is judged by no
  group: a `.wasm` larger than its `size_budget` (section 11.3), imports other than the entry's `imports` and
  `optional_imports` that the host defines anyway, exports beyond the entry's `exports`, `data`, `__fuel_set` and `__fuel_get` (section 9.1), and a fuel
  counter global exported (section 11.1) are refused by the build and by `wasm_modules.py check-module`, which the module
  gate runs, and not by the loader. What section 5.2 gives the loader is judged: an import the host does not define or
  defines with another type (`instantiate_bad_import`, `instantiate_bad_type`), and a name of `exports` or `data` the
  module does not export as it must (`export_func`, `export_global`, `export_data_func`, `export_data`).
- **The fuel surface** (`docs/module-abi.md`, sections 5.2 and 11.1): a module whose entry has a `fuel_budget` and that
  lacks `__fuel_set` or `__fuel_get` is refused by the build's surface check, not by the loader, so no vector loads one
  and a core may answer it as it likes. An export of either with another type than `(param i64)` and `(result i64)` is
  refused by the loader (`export_type_fuel_set`, `export_type_fuel_get`).
  A `__fuel_set` with the surface intact that traps is judged (`fuel_set_trap`).
- **Large legal manifests** (`docs/module-abi.md`, section 4.1): a `window` near 2^31 or a `table_size` of 2147483647 is
  accepted by `manifest`, but its memory or table may be more than a grader can reserve, so no vector calls `memory` on
  one. A core may refuse, with `memory`, a `window` or `table_size` whose memory or table it can't reserve, and the gate
  doesn't judge it.
- **Console commands outside the group:** `edge`, `nowisee` and `reloadaiprofiles` need only the line and the match
  (`docs/commands.md`, section 4.2), but the `console` group holds the twelve commands of its first-word list and no
  others, so the scenario mode judges them, not the core gate.
- **What a frame verdict does not judge:** the mouse cursor (the cursor lines of a list are judged by the display log's
  digests, not here), sizes other than the one a call names (640x480 when it names none), palettes other than the 256 colours of the stored frames, and any
  frame of a scenario that has no `frames` line. A core is judged on the frames of the `frames` ticks only, so a frame
  between them that a core draws wrongly shows only if a later frame inherits it.
- **The allocator's capacity** (#1875, the capacity ruling): how much space an allocation takes
  besides its size, which free space serves it and where it lies are a core's own, so no vector judges the point at which
  a block runs out. What is judged is the end itself, with a request larger than the block (`alloc_past_block`), that a
  free chunk that holds a request serves it (`free_chunk_reused`). No vector judges a long churn of mixed sizes in a
  nearly full block: the in-repo engine's allocator runs out in one held about 90 percent full (#1957).
- **The network stubs** of the engine module (`docs/module-abi.md`, section 19) are judged by no group: a replay answers a
  module's `network` import from its recording (or with 0 once the recording's lines have run out), so no call reaches a
  core's stub. The `host` group judges only the host's check of their pointer arguments, which comes before the import
  (`weapon_fire_origin` and the other refusal vectors of the weapons fixtures).
- **A snapshot line of a recording** (`i services.SimCaptureAlloc 104 = snapshot#1`, as the los_radar recordings have) is
  answered by the replayer from the recording: it shows the module's call and nothing of what an arena does with it.
  The `events` group's `capture` vectors judge the arena.
- **Capture and restore of a block** (`docs/module-abi.md`, section 19, "What it keeps") are judged by no group: no call
  takes or restores a capture, and what a host reads to take one is not behaviour a vector shows. `alloc_dirty_again`
  judges what a restore must keep true of the allocator: bytes a freed allocation held read 0 when they are allocated
  again.
- **Runtime results at large sizes:** a `sprintf` width or precision above 4096 and a `shuffle` of more than 2^24
  elements are in no record (`tests/runtime/vectors/README.md`, "Left out"), and a core may refuse them.
