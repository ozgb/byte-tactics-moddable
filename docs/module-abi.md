# Module ABI

This page defines what a WASM module must be and do for the loader to accept it and the engine to
call it, so that a module author who never sees this repository can build a conforming module in any
language. It describes behaviour and interfaces only. The numbers it gives are the ones in
`wasm/modules.json` (the game manifest) and `tests/wasm/modules/modules.json` (the fixture manifest)
today; the text names the manifest field each one is read from, and the manifest wins if a number
here goes stale.

Contents:

1. [Conventions](#1-conventions)
2. [The shared memory and table](#2-the-shared-memory-and-table)
3. [Building a module](#3-building-a-module)
4. [The manifest](#4-the-manifest)
5. [What the loader does and refuses](#5-what-the-loader-does-and-refuses)
6. [Slots](#6-slots)
7. [Argument kinds and the pointer rule](#7-argument-kinds-and-the-pointer-rule)
8. [Handles and the loader data words](#8-handles-and-the-loader-data-words)
9. [Imports](#9-imports)
10. [Interface majors, signatures and adapters](#10-interface-majors-signatures-and-adapters)
11. [Fuel](#11-fuel)
12. [No hidden state](#12-no-hidden-state)
13. [Errors and traps](#13-errors-and-traps)
14. [Worked example: the Rust fixture](#14-worked-example-the-rust-fixture)
15. [Judging a module](#15-judging-a-module)
16. [Appendix: values in the manifests](#16-appendix-values-in-the-manifests)
17. [The presentation module](#17-the-presentation-module)
18. [The load](#18-the-load)
19. [The engine module](#19-the-engine-module)

## 1. Conventions

- All values are little-endian. "i32", "f32" and "f64" are the WebAssembly value types; an address or an
  offset is an unsigned 32-bit value held in an i32.
- A **slot** is a function a module exports for the engine to call, one per entry of an interface
  (a function table the engine calls a subsystem through). A **module** implements the slots of one
  interface.
- An **import group** is a WebAssembly import module name other than `env`. A group is either an
  interface the module calls (`weapons`) or the engine services (`services`); the engine module's one group is `engine_host`
  (section 19).
- The **loader** reads the manifest, creates the shared memory and table, and instantiates modules.
  The **host** is the engine that owns the loader: it defines the imports, calls the slots, and
  writes the loader data words. The two are separate only in this text; the in-repo host links the
  loader as a library.
- The reference toolchain is clang and wasm-ld at the version `tools.clang` of `wasm/modules.json`
  pins, `wasm-tools` at `tools.wasm-tools`, and (for the fixtures) rustc at `tools.rustc` of the
  fixture manifest. The engine is wasmtime; the fixtures are checked under the version in
  `tools.wasmtime` of the fixture manifest, and the game embeds the 50.0.0 C API on its Pulley
  interpreter. Behaviour that the document states does not depend on the engine's back end.
- "The reference's checks" are `tools/wasm_modules.py` (`build`, `check`, `imports`, `statics`,
  `adapters`), `tools/wasm_nan.py` and `tools/wasm_fuel.py`. They are the executable form of the rules below. The data kit carries
  `wasm/modules.json` (the game manifest, section 4), `tools/wasm_nan.py` (the canonical-NaN pass, section 3.3) and
  `tools/wasm_fuel.py` (the fuel pass, section 11); it does not carry `tools/wasm_modules.py`.

## 2. The shared memory and table

Every module runs in **one linear memory and one function table** that the loader creates before
any module is loaded, except that the presentation module has a function table of its own (section 2.3 and section 17). Modules
do not create or grow them.

### 2.1 The memory

- The module imports it as `env.memory`. Its size is `memory_pages` of the manifest (6426 pages of
  65536 bytes in the game manifest, 421134336 bytes: the 1 MiB below the block, the block up to its ceiling, the 64 MiB of load data above it, the 266 pages of the view above that, and the 1024 pages of the presentation module's memory above the view). Its minimum and maximum are both
  `memory_pages`, so it never grows and never moves, and an address stays valid for the whole run.
- A module declares its own minimum in its import. It must be at most `memory_pages`. It must not
  declare a maximum smaller than `memory_pages`. Linking with `--import-memory` and no
  `--max-memory`, as section 3 says, does both.
- The layout of the game manifest, from low addresses to high:

  | Region | Where | Read from |
  | --- | --- | --- |
  | unused, so that address 0 is never an object | below the lowest window (0x10000 in the manifests) | convention |
  | module windows, one per module, `window` bytes each | from each module's `data_base` | `window`, `modules[].data_base` |
  | scratch area, 327680 bytes | 0xB0000 (720896), the end of the windows | `scratch` = `[base, size]` |
  | the state block, 32 MiB to 256 MiB | 0x100000 (1048576) | `block_base`, `block_size`, `block_max` |
  | load data, 64 MiB | 0x10100000 (269484032), the block's ceiling | `load_data` = `[base, size]` |
  | the view, 266 pages (17432576 bytes) | 0x14100000 (336592896), the end of the load data | `view` = `[base, size]` |
  | the presentation module's memory, 64 MiB (1024 pages) | 0x151a0000 (354025472), the end of the view | `presentation_memory` = `[base, size]` |

  The load data region starts at the block's ceiling, `block_base + block_max`. The view region, when the manifest has
  one, starts where the region below it ends. The presentation memory, when the manifest has one, starts where the view ends, and the last region ends the memory: its base plus its size equals
  `memory_pages * 65536`. The load data's bytes are read-only once the load has ended: the class word table at its
  start, then the load data (section 7.1); section 18 says who writes it and when. The view region is where the host puts the `PlayerView` of a frame
  for the presentation module (section 17): the whole struct of `interfaces/view.h`, `sizeof(PlayerView)` = 17393816 bytes,
  which the 266 pages hold, with or without a state block (and so with or without a core: its place does not depend on
  `block_base`). The host writes it before each frame, and a module reads it and never writes it.
  The presentation memory is the 64 MiB that only the presentation module reads and writes (section 17): the host never writes it, no other module touches it, and the module allocates inside it itself, since the ABI gives it no heap.
  The block itself is as large as the match needs (`block_size` to `block_max`, a multiple of 65536):
  it starts at `block_base`, the engine tells modules
  only addresses inside it, and the bytes after its end are never read or written. A module must not
  assume the block ends at the end of the memory. A manifest without `block_max` has a block of
  `block_size` bytes only.
- Windows sit below the scratch area. The loader refuses a window that reaches the scratch base,
  the block base, the load data base, the view base or the presentation memory base (section 5).
- **The state block** holds the whole simulation state. The engine allocates and owns it; modules
  read and write it through the addresses the engine gives them. A module keeps nothing between
  ticks outside the block (section 12).
- **The scratch area** is where a native host puts a copy of a slot argument that does not live in
  the block, for the length of one call (section 7), and where the presentation host puts the load record and a frame's
  input (section 17). A module never allocates from it and never keeps an address in it. It fills the space between the
  last window and the block, and its 327680 bytes hold the largest frame input of the stored recordings (194016 bytes, the
  first frame after the load of `console-burnall-big-map`) with 133664 bytes to spare.

### 2.2 A module's window

A **window** is the `window` bytes (32768 in the game manifest) starting at the module's
`data_base`. The game manifest has an entry for each of the 17 modules: the engine module first (section 19), with its window
at `0x28000` and its table range at 16, then wind_meteors, the 14 subsystems in the manifest's order and the presentation module
(section 17), the *i*-th of which (wind_meteors the 0th) has its window at `0x30000 + i * 0x8000` and its table range at
`48 + i * 32`. So the windows fill `0x28000..0xB0000`, below the scratch area, and the ranges fill the table from entry 16.
The fixture manifest's modules have a memory and a table of their own (section 16), so the windows and ranges of one
manifest are judged against each other only: the engine module's lie inside the fixtures' and meet none of the game's.
A module's data, bss and stack must lie entirely inside its window:

- `data_base` is the address wasm-ld is told to start the module's data at (`--global-base`, section 3).
  Data comes first, then bss.
- The stack comes after the data (`--no-stack-first`) and grows down from its top. Its size is
  `stack_size` of the manifest (4096 bytes). There is no guard below the stack: an overflow writes
  into the module's own statics and nothing traps. Size the work of a slot to fit.
- The module has no heap. The ABI provides no allocator; the freestanding headers of the reference
  build declare `malloc` and `free` but the module links without them. The presentation module has memory to allocate from, the region of section 2.1 that it manages itself, and no allocator either.
- The loader zeroes the whole window before it instantiates the module, then the instance writes its
  active data segments. A module may rely on its bss and unwritten data being zero at instantiation.
- The windows of two modules must not overlap, and a window's end must not pass the scratch base.

### 2.3 The table

- The module imports it as `env.__indirect_function_table`. Its size is `table_size` of the manifest
  (560 entries in the game manifest, 64 in the fixture manifest), minimum equal to maximum, every entry
  empty (null) when the first module loads. A module declares a minimum of at most `table_size` and no
  maximum.
- Each module owns the range `[table_base, table_base + table_slots)` (`table_slots` is 32 in the
  game manifest, 16 in the fixtures). Ranges must not overlap.
- Linking with `--table-base=table_base` makes the module's function pointers (indirect call
  targets, virtual tables, a seam record of function pointers) start at `table_base`. The linker
  writes them as an active element segment, applied at instantiation, so they are in the table before
  any host call. **A module's element segments must stay inside its range.** The reference's build
  check refuses a module whose segments leave it; the loader does not look at segments.
- The loader also puts the module's slots in its range: slot *i* (the *i*-th name of the module's
  `exports`) goes to entry `table_base + i`, **only if *i* is below `table_slots`, that entry is still empty after
  instantiation** and the slot is not adapted (section 10). A module whose own function pointers
  already fill the range, as the game manifest's module does, gets no loader entries; the host calls
  such a slot by its export name, which is the only way the host ever calls a slot (section 6). A module may
  have more slots than `table_slots` (the engine module has, section 19): slot `table_slots` and every later one
  gets no table entry, in its range or in another's, and is called by its export name like any other. The core
  gate's `table_slots_past_range` vector judges this (`docs/core-gate.md`, "loader and fuel").
- A call through the table is a plain `call_indirect` in the calling module. The only table entries a
  module may call are in its own range. A module that wants a function of another module calls an
  import (section 9).
- An **adapted slot is not in the table**: the adapter is a host-side conversion and only the host's
  call reaches it. A module must not call another module's adapted slot through the table. If
  multi-module work needs that call, it places a trampoline in the table, a function that calls the
  adapted slot through the host.
- **The presentation module has a table of its own** (section 17). The host defines its `env.__indirect_function_table` as a
  new table of the same type, `table_size` entries with every entry empty when it loads, and not as the table the other modules
  share. Its own element segments and loader entries land at the same indices as they would in the shared table (its range is
  `[528, 560)` in the game manifest), so a module that calls only its own range sees no difference. Every entry outside its
  range is empty, and a `call_indirect` on one traps: none of the other modules' function pointers, loader entries or the
  imports their element segments put in the shared table is in it. Nothing of its range is in the shared table either.

## 3. Building a module

### 3.1 The fixed-base convention

Every module is linked at a fixed place. Its data base and table base are chosen when the module is
built, are recorded in the manifest, and the loader needs no relocation at load. A module is **not**
a dynamic-linking side module: it has no `dylink.0` section. It must be rebuilt, not just
re-registered, to move.

The link step takes these `wasm-ld` options, with `D` the module's `data_base`, `T` its `table_base`
and `N` the manifest's `stack_size`:

```
--import-memory --import-table --global-base=D --table-base=T --no-stack-first --no-entry -zstack-size=N
```

- The stack must come after the data, inside the window (section 2.2); the loader never looks at it, and the
  reference's `build` and `check-module` refuse a module whose stack leaves the window. `wasm-ld` at the version
  `tools.clang` pins (22.1.8) spells this `--no-stack-first`; without it lld puts every module's stack at
  address 0. That linker's `wasm-ld --help` lists both `--stack-first` (the default) and `--no-stack-first`. A
  linker whose help does not list the option cannot be told what to do here: check its help, and check the result,
  which is the first `i32.const` global (`__stack_pointer`) lying inside the window.
- Do not pass `--allow-undefined`. Every function the module does not define must be one of its
  declared imports (section 9), so a missing definition is a link error, not a runtime trap. This is a
  convention: what the loader and the checks depend on is that the module has no import outside its entry's
  list, and a function left undefined by `--allow-undefined` becomes an import from `env`, which the
  `imports` check refuses and the loader cannot instantiate (the host defines nothing in `env` but the memory
  and the table). A build that passes it still fails, later and with a less direct message.
- Do not pass `--max-memory` or `--shared-memory`. The module has no threads and no atomics.
- `--gc-sections` is recommended, so that only the slots and what they reach remain.
- Pass `--export=<name>` for each data word of section 8 if the source does not export it already.
  Slots are exported by the source (section 6).

Through `rustc`, the same options go through the linker one at a time:

```
cargo rustc --release --locked --target wasm32-unknown-unknown -- \
  -C link-arg=--import-memory -C link-arg=--import-table \
  -C link-arg=--global-base=D -C link-arg=--table-base=T \
  -C link-arg=--no-stack-first -C link-arg=--no-entry -C link-arg=-zstack-size=N
```

A rustc build meets the rules of this section as follows (checked with rustc 1.100.1, the version
`tools.rustc` of the fixture manifest pins; `cargo rustc ... -- --print link-args` prints the link line of any
other version, which is the thing to read):

| What rustc does | Who depends on the rule | What a build does |
| --- | --- | --- |
| passes `--stack-first` before the `-C link-arg` options | the checks (the stack inside the window); not the loader | nothing else: the last of the two options wins, and the `-C link-arg` options come after rustc's own, so `--no-stack-first` takes effect (and `-zstack-size=N` wins over rustc's `-z stack-size=1048576` the same way) |
| passes `--allow-undefined` (a rustc that does; 1.100.1 does not) | nobody: a convention (see above) | may leave it; an undefined function shows up as an `env` import that `imports` refuses. The rule stays, for the clearer message |
| exports `__heap_base` and `__data_end` (a rustc that does; 1.100.1 does not) | the checks: the exports must equal the entry's `exports` plus `data` plus the two fuel functions, exactly (section 9.1). The loader ignores extra exports | must not export them. lld has no option that takes back an `--export`, so a build whose rustc adds them filters those two arguments out of the link line with a linker wrapper (`-C linker=`) and calls the real linker with the rest |

The unmodified commands above link the fixture with rustc 1.100.1 with no wrapper, and the fixture's `check` passes.

The crate is `no_std`, of crate type `cdylib`, with `panic = "abort"` in the release profile and a
`#[panic_handler]`. The reference uses stable rustc; stable rustc cannot emit a dynamic-linking side
module for code with a panic path, which is why the convention is fixed-base. A Rust module declares
an import and an export like this:

```rust
#![no_std]

#[link(wasm_import_module = "services")]
extern "C" {
    #[link_name = "GameRand"]
    fn game_rand(stream: i32) -> i32;
}

#[no_mangle]
pub static mut g_blockBase: u32 = 0;

#[no_mangle]
pub extern "C" fn UpdateWind() { /* ... */ }

#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! { loop {} }
```

A `#[no_mangle] pub static` is exported as an immutable i32 global holding its address, which is
what section 8 asks for.

For clang, a module is compiled with `--target=wasm32` and declares imports and exports with
attributes:

```c
#define IMPORT(module, name) __attribute__((import_module(module), import_name(name)))
#define EXPORT(name) __attribute__((export_name(name)))
```

### 3.2 Compile flags and constraints

- **`build_flags`** of the game manifest (`-mno-nontrapping-fptoint`) is passed to every compile of
  a game module. It matters because of float-to-int conversion: the conformity target converts a
  double or a float that overflows an i32, or is NaN, to 0x80000000. With the nontrapping
  conversion instructions a wasm toolchain gives 0x7fffffff on overflow and 0 on NaN, which differs.
  With the flag, clang lowers the conversion to a guarded sequence with the required result. A
  language whose float-to-int cast has its own definition (Rust's `as` saturates) must do the
  guarded conversion itself wherever the value can overflow or be NaN. The bit-exact result is a
  conformity requirement, not a taste.
- **No imported globals.** A module reads its block base from the data word `g_blockBase`
  (section 8), never from an imported global. (Stable Rust cannot declare one.) The reference's
  `check` and `imports` refuse any imported global.
- **Statics are hashed.** A module's statics must not change between ticks (section 12).
- **No clock, no random, no files, no network, no WASI.** The only way to the outside is an import in
  the module's manifest entry (section 9).
- **NaN bit patterns.** WebAssembly leaves the bits of a NaN that an arithmetic instruction computes to the hardware.
  A module makes them canonical itself, in its own code, by the rule of section 3.3, so the bytes a host runs are the
  bytes of the module's digest and every host computes the same bits; the loader refuses a module that breaks the rule
  (section 5.2). A module must still not let a result depend on a NaN's bit pattern. `neg`, `abs` and `copysign` are
  not arithmetic: as WebAssembly defines them, they change only the sign bit, and a NaN's payload survives them on
  every host.
- **Freestanding.** The reference compiles C and C++ with `-nostdinc`, against its own small
  headers (`wasm/include`) and a small C runtime (`wasm/crt`: `memcpy`, `memmove`, `memset`,
  `memcmp`, `strcpy`, `strlen`, `strcmp`, `strncpy`, `_strcmpi`). There is no host libc and no
  exceptions or RTTI. C++ is compiled with `-fno-rtti -fno-exceptions`.
- **WebAssembly features.** The reference modules use the WebAssembly 1.0 instructions plus
  sign extension and bulk memory (which wasm-ld uses to zero bss); do not rely on more than they use. The in-repo
  game's engine is configured with deterministic relaxed SIMD and NaN canonicalisation, and with no threads or fuel,
  but that is one host's configuration and not the ABI: a module makes its NaNs canonical itself (section 3.3) and
  must not rely on a host doing it, as it meters itself (section 11). A vector float operation has no wrapped form, and
  a relaxed SIMD operation has results the host chooses, so a module has neither (section 3.3). The engine's relaxed
  SIMD setting therefore changes nothing for a module: no module it loads has a relaxed SIMD operation.
- **Value types at the boundary** are i32, f32 and f64 only (section 7). No slot or import takes or
  returns an i64 or more than one result. An f32 crosses the boundary bit for bit: neither the host
  nor the module widens, rounds, canonicalises or otherwise converts it, and a NaN payload and a
  denormal arrive as they left.
- **Start function.** A module may have one. It runs while the module is instantiated, before the
  host writes the data words and before the fuel counter is set, so it runs unmetered
  (section 11). It must not depend on the data words.

### 3.3 Canonical NaNs

WebAssembly fixes every bit of a float result but one case: the sign and payload of a NaN that an arithmetic
operation returns are the hardware's. Two hosts can then compute different bits from the same module, and a store, a
reinterpretation or the hash of the memory makes the difference part of the match. So a module makes each such NaN
canonical in its own code, after linking, as it carries its own fuel (section 11). The bytes a host runs are then the
bytes of the module's digest: no host rewrites a module when it loads it, and the loader refuses a module that breaks
the rule. The rule is `nan` of the game manifest, version 1, so a record that names the manifest names the rule.
Every module the loader loads keeps it, the presentation module (section 17) included, whose frames are judged byte
for byte, and the engine module (section 19), whose answers are the other modules' arguments.

**What a module wraps.** These operations, and no others:

- `f32.add`, `f32.sub`, `f32.mul`, `f32.div`, `f32.sqrt`, `f32.min`, `f32.max`, `f32.ceil`, `f32.floor`, `f32.trunc`,
  `f32.nearest` and `f32.demote_f64`, whose result is an f32;
- `f64.add`, `f64.sub`, `f64.mul`, `f64.div`, `f64.sqrt`, `f64.min`, `f64.max`, `f64.ceil`, `f64.floor`, `f64.trunc`,
  `f64.nearest` and `f64.promote_f32`, whose result is an f64.

`neg`, `abs` and `copysign` change only the sign bit (section 3.2), a conversion from an integer never makes a NaN, a
comparison's result is an integer, and constants, loads, stores, `reinterpret`, locals, globals and `select` keep the
bits they are given. None of them is wrapped, and a NaN a module writes as a constant, loads or stores keeps its bits.
A module with no operation of the list keeps the rule as it is.

**The wrap.** Each operation of the list is followed at once, with no instruction between, by these six instructions,
with one local *L* of the operation's result type, the same local in all three places:

| f32 result | f64 result | Encoding |
| --- | --- | --- |
| `local.tee` *L* | `local.tee` *L* | 0x22, *L* |
| `f32.const` of the bits 0x7fc00000 | `f64.const` of the bits 0x7ff8000000000000 | 0x43 00 00 c0 7f; 0x44 00 00 00 00 00 00 f8 7f |
| `local.get` *L* | `local.get` *L* | 0x20, *L* |
| `local.get` *L* | `local.get` *L* | 0x20, *L* |
| `f32.eq` | `f64.eq` | 0x5b; 0x61 |
| `select` | `select` | 0x1b, the form without a type |

A value equals itself unless it is a NaN, so `select` keeps every other result as the hardware computed it and puts
the canonical NaN, positive with only the top bit of the payload set, in place of any NaN. *L* may be any local of
that type, a parameter included. A `select` with a type (0x1c), another constant (a negative NaN, or another payload),
a different local in any of the three places, or any instruction between leaves the operation unwrapped.

**Decoded instructions.** The rule is judged on the instructions as they decode, not on their bytes. A local index is
its value, so an index written as an overlong LEB128 (`0x22 0x82 0x00` for local 2) is the same local as its shortest
form. A constant is its four or eight bytes, so it is the canonical NaN exactly when its bits are 0x7fc00000 or
0x7ff8000000000000, however a text form writes it. The reference pass and check read the text `wasm-tools print`
writes, which shows the decoded index and the constant's bits, so they judge it this way; a loader or a pass that
reads the binary decodes each LEB128 to its value before it compares the three locals, and compares a constant by
its bits.

**Every one.** Every operation of the list in every function the module defines is wrapped: in the start function, and
in code that never runs (after an `unreachable`, a `return` or a `br`) as well.

**Vector float operations** have no wrapped form, so a module has none: `f32x4` and `f64x2` `add`, `sub`, `mul`,
`div`, `sqrt`, `min`, `max`, `ceil`, `floor`, `trunc` and `nearest`, `f32x4.demote_f64x2_zero`,
`f64x2.promote_low_f32x4`, and the relaxed `relaxed_madd`, `relaxed_nmadd`, `relaxed_min` and `relaxed_max` of both
shapes.

**Relaxed SIMD operations**, every instruction of WebAssembly's relaxed SIMD, give some inputs a result each host
chooses, so two hosts can run the same module to different states. The ABI does not define those results: a module has
none of them, and a host may leave relaxed SIMD off. They are the twenty instructions of the prefix 0xfd from 0x100 to
0x113 (each opcode a LEB128 after the prefix: 0x100 is `0xfd 0x80 0x02`):

| Opcode | Instruction | Opcode | Instruction |
| --- | --- | --- | --- |
| 0x100 | `i8x16.relaxed_swizzle` | 0x10a | `i16x8.relaxed_laneselect` |
| 0x101 | `i32x4.relaxed_trunc_f32x4_s` | 0x10b | `i32x4.relaxed_laneselect` |
| 0x102 | `i32x4.relaxed_trunc_f32x4_u` | 0x10c | `i64x2.relaxed_laneselect` |
| 0x103 | `i32x4.relaxed_trunc_f64x2_s_zero` | 0x10d | `f32x4.relaxed_min` |
| 0x104 | `i32x4.relaxed_trunc_f64x2_u_zero` | 0x10e | `f32x4.relaxed_max` |
| 0x105 | `f32x4.relaxed_madd` | 0x10f | `f64x2.relaxed_min` |
| 0x106 | `f32x4.relaxed_nmadd` | 0x110 | `f64x2.relaxed_max` |
| 0x107 | `f64x2.relaxed_madd` | 0x111 | `i16x8.relaxed_q15mulr_s` |
| 0x108 | `f64x2.relaxed_nmadd` | 0x112 | `i16x8.relaxed_dot_i8x16_i7x16_s` |
| 0x109 | `i8x16.relaxed_laneselect` | 0x113 | `i32x4.relaxed_dot_i8x16_i7x16_add_s` |

The eight float ones (0x105 to 0x108 and 0x10d to 0x110) are vector float operations as well, and are named as such
(below); the other twelve are named relaxed SIMD operations. The manifest's `nan` entry keeps its text: the loader
refuses all twenty in the same check as the vector float operations. The rule says nothing of other vector
instructions, which a module may use.

**The pass.** `tools/wasm_nan.py` is the reference pass, and the data kit carries it as a standalone script (standard
library and `wasm-tools` only): `python3 wasm_nan.py module.wasm -o wrapped.wasm`, with `wasm-tools` found as the fuel
pass finds it. It reads the text `wasm-tools print` writes, line by line, and was written against `wasm-tools` 1.262.0,
`tools.wasm-tools` of the game manifest: a printer that lays the text out otherwise can make it misread a module. The
pass does not check the version of `wasm-tools` it runs: its caller does, as the reference's `build`, `check` and
`check-module` do, which stop when the `wasm-tools` they find is not that version. It adds one f32 local and one f64
local to each function that needs them, after the locals it has, so no index moves. It adds no function, loop or global,
so a module burns the same fuel wrapped or not, and the fuel pass and this one give the same bytes in either order. The
fuel pass (section 11) adds no float operation and puts its instructions at the start of a function or of a loop body,
never between an operation and its wrap, so a module wrapped and then metered still keeps the rule; a fuel pass of one's
own keeps the rule as long as it does the same, adding no operation of the list and no instruction between an operation
and its six. It leaves an operation that is already wrapped as it is, so a second run changes nothing, and a module with
nothing to wrap comes back byte for byte. It refuses a module with a vector float operation or a relaxed SIMD
operation. `python3 wasm_nan.py module.wasm --check` prints a line `FAIL <words>` on standard output for each operation that breaks the rule, in the
loader's words (below) and in the order the loader meets them, and exits 1 when there is one and 0 when there is none.
Either mode exits 2, with a message on standard error and no verdict on the module, when it could not run: the module
cannot be read or the output written, `wasm-tools` is not found, or `wasm-tools` fails (a file that is not a module
included). Wrapping a module with a vector float operation or a relaxed SIMD operation exits 1. The reference's `build` runs the pass on every game
module before the fuel pass, and its `check` refuses a built module that breaks the rule. An implementation may run it
or write its own pass from the rule above: the loader judges the module, never how the pass was made.

**What the loader does.** Once a module compiles, and before its imports are linked and it is instantiated (so its
start function has not run), the loader reads every function body it defines and refuses the module when an operation
of the list is not wrapped, or a vector float operation or a relaxed SIMD operation is there: class `nan_unwrapped`,
naming the module (section 5.2). The loader's words are `function <n>: <instruction> is not wrapped`, `function <n>:
<instruction> is a vector float operation` (the eight relaxed float operations included) or `function <n>:
<instruction> is a relaxed SIMD operation` (the other twelve), for the first such instruction, where *n* counts the
module's functions with its imported ones first and *instruction* is the name above (`f32.add`,
`i8x16.relaxed_swizzle`). The first is the one in the function of the lowest index *n* that has one, and the first in
that function's body. In the order of the checks, a module compiles when it validates with the relaxed SIMD operations
allowed: a host that leaves relaxed SIMD off still refuses a module that is valid but for them as `nan_unwrapped`, with
these words, never as `compile`. The core gate's `loader` group judges the class and the module
(`docs/core-gate.md`, "loader and fuel"). The in-repo game's loader makes the check on the module's bytes, decoding
each LEB128 and comparing each constant by its bits, and ends the game at start-up on a refusal (section 5.2), so no
module it loads breaks the rule. The reference's `check-module`, which the judge runs on a submitted file before
anything plays (section 5.2), refuses the same modules with the class `nan_unwrapped` and the same words, first
instruction only: `<name>: nan_unwrapped: function <n>: f32.add is not wrapped`. The in-repo engine also
canonicalises every NaN itself, which changes no result of a wrapped module.

**The manifest's `nan` entry** records the rule for the checks and for a record that names the manifest (section
4.1). A loader does not read it: it applies the rule above to every module whether the entry is there or not, and
whatever the entry holds, so an entry that is not an object, that has no `version`, or whose `version` is not 1 changes
nothing at load, as an absent entry changes nothing. The fixture manifest has none (section 16), and the core gate's
`loader` group refuses unwrapped modules under it. The reference's `check` refuses a game manifest whose `nan` is not
exactly `{"rule": text, "version": 1}` with the pass's text: absent, not an object, without `version`, of another
version or with another text. No vector gives a manifest of another version: a later version of the rule comes with
the kit that states it.

## 4. The manifest

A manifest is one JSON object. The game manifest is `wasm/modules.json`; the fixture manifest,
`tests/wasm/modules/modules.json`, has the same layout for the fixtures. The loader loads one
manifest per run.

### 4.1 Top-level fields

| Field | Meaning | Read by |
| --- | --- | --- |
| `memory_pages` | size of the shared memory in 65536-byte pages, 1 to 65536 | loader, required |
| `table_size` | entries in the shared table | loader, required |
| `window` | bytes of every module window, more than 0 | loader, required |
| `table_slots` | table entries of every module range | loader, required |
| `stack_size` | bytes of every module stack | host and checks (the loader checks only that it is a non-negative integer) |
| `block_base`, `block_size`, `block_max` | the state block: `block_base` needs `block_size` (a `block_size` without `block_base` is ignored, and there is no block); `block_max`, optional, at least `block_size` (the default), is the most the block can grow to | loader |
| `scratch` | `[base, size]` of the scratch area | loader |
| `load_data` | `[base, size]` of the load data region, optional: its size is above 0, it starts at or above the block's ceiling and the scratch area's end, and fits the memory | loader |
| `view` | `[base, size]` of the view region (section 2.1), optional: its size is above 0, it starts at or above the block's ceiling, the scratch area's end and the load data's end, and fits the memory | loader |
| `presentation_memory` | `[base, size]` of the presentation module's memory (section 2.1), optional: its size is above 0, it starts where the region below it (the view, else the load data, else the block) ends, and it ends the memory, so that no region overlaps another and none leaves a gap | loader |
| `majors`, `signatures`, `adapters` | section 10 | loader |
| `layout` | the version of the state block layout the core was built against: a positive integer that equals the `layout_version` of the kit's `layout.json`; a change of the layout of any record raises it (section 4.3) | checks; a module's own manifest |
| `modules` | a non-empty list of module entries | loader, required |
| `tools` | the pinned tool versions: `clang`, `wasm-tools` (game manifest); `clang`, `rustc`, `wasmtime` (fixture manifest) | checks |
| `build_flags` | compile flags for every game module | build |
| `fuel` | `{"rule": text, "version": 1}`, the metering rule of section 11 | checks |
| `nan` | `{"rule": text, "version": 1}`, the canonical-NaN rule of section 3.3 | checks; no loader reads it: the game's loader applies the rule to every module whatever the entry holds (section 3.3) |

A number must be a non-negative integer. A number with a fraction or an exponent (`4096.5`, `4096.0`, `1e3`) is not
valid JSON to the loader, so the whole manifest is refused as not valid JSON. A number above 2147483647 is refused too.

### 4.2 Module entries

| Field | Meaning | Read by |
| --- | --- | --- |
| `name` | a non-empty string, unique in the manifest | loader, required |
| `data_base`, `table_base` | the module's window and table range (section 2) | loader, required |
| `exports` | the slot names, in the interface's slot order, without the engine slots | loader; checks |
| `engine` | `{slot: reason}`, the slots of the interface that stay in the engine (section 6): the host calls the native default for them, and the module does not export them. A slot that a match reaches leaves it (the setup slots, section 18.9, with how each is judged); what stays is a save, load, free, dump, network, presentation or menu query that no match reaches, or a slot with no caller, each with its reason. The key has nothing to do with the entry named `engine`, the engine module of section 19, which has no such key | host; checks |
| `blocked` | the subsystem's default does not build to WASM yet: the reason (a non-empty string), or `true` in the data kit, whose manifest leaves the reason out (it names source files); the loader refuses any other value, `false` included, as a manifest fault, and an entry that is not blocked has no `blocked`. Such an entry has no `.wasm` of the repository's own build, and the host runs the native default for every slot, unless a clean-room `NAME.wasm` of the entry is beside the exe (section 5.1), which the host then loads as it loads any module and runs on the entry's budgets; the gate judges no fuel or size for a module of a blocked entry, whether the entry carries budgets or not: a blocked entry's `fuel_budget` and `size_budget` are provisional (11.3) and are kept in the manifest so that they are there when the entry is unblocked (the `presentation` and `engine` entries are blocked in the same way, for the reasons sections 17 and 19 give, carry none and are never loaded this way) | build and checks; host; gate |
| `data` | the loader data words (section 8.2), in order: the four every module has, then `g_region` for a module whose slots take its region | loader; checks |
| `interface` | the interface whose slots the module implements | loader (majors) |
| `majors` | the major of each interface it uses, section 10 | loader |
| `layout` | the version of the state block layout the module was built against; it equals the top-level `layout` and `layout.json`'s `layout_version` (section 4.3) | checks; a module's own manifest |
| `slots` | `{slot: [[argument kinds], result kind]}` | loader (adapters); checks |
| `imports` | `{group: {import: [[argument kinds], result kind]}}`; a group is `services`, an interface (section 9.2), or a world view of an interface header (`econworld`, the `EconomyWorldView` of `economy.h`; `pathworld`, the `PathWorldView` of `pathfinding.h`), whose major is its header's; a host answers a world view's import itself, or through the engine module's slot of the same name when it loads that module (sections 9.2 and 19); the engine module's group is `engine_host`, whose major is `engine.h`'s (section 19) | loader (adapters); checks |
| `optional_imports` | the same shape as `imports`: the calls a module may import or not (section 9.1), for calls only a modded module makes; a name is in at most one of `imports` and `optional_imports`, and an entry with none has no `optional_imports`. Scripts' `{"mission": {"GetMissionParams": [["linear"], "void"]}}` (ozgb/btm#285) is the one entry today | loader (adapters); checks |
| `publishes` | `{kind: payload size}`, the kinds the module may publish through `Emit` (the kind as a decimal string, the size in bytes; wind_meteors': `{"80": 36}`); each is a kind the route table (`data/routes.csv`, `docs/schedule.md`, "Routes") takes from the entry's outbox, its `interface` (its own effect kinds and the routed inbox kinds of other modules), with that kind's payload size | host (the `Emit` import); checks |
| `fuel_budget` | fuel per tick, section 11; required unless `blocked`; a blocked entry may carry one, provisional and not judged, measured from the clean-room module the game runs (11.3) | host; loader (its range, 11.3); checks |
| `size_budget` | the most bytes the `.wasm` may be, as it ships: after the NaN pass (section 3.3) and the fuel pass (section 11), which the reference's build runs before its size check; required unless `blocked`; a blocked entry may carry one, provisional and not judged: 1.3 times that clean-room module's size | checks; loader (a non-negative integer) |
| `cxx`, `c` | source files of the module in the reference repository | the reference build only; the kit's manifest leaves them out |

The entries' order is the order a host loads them in (section 5.1). The engine module's entry is the first, so a core
that loads it loads it before every other module, since the others import from it (section 19).

A kind is one of `int`, `f32`, `f64`, `void` (a result only), `linear`, `block`, `scratch`, `handle`
(section 7). A signature has at most 16 arguments and at most one result. `exports` and `data`
must be lists of names.

`tools/wasm_glue.py` writes the engine module's entry from `interfaces/engine.h` and the kinds of the imports it answers (section 19),
and every other entry but wind_meteors' budgets and sources from the subsystem's interface header (the
slots in its order and their kinds), the replay schema (`data/replay_schema.json`: the argument modes, the services, the
header's imports and the engine slots, `record: false` with a load, save, network, presentation or query reason; a setup slot is `record: false` with another reason, and is exported) and the
subsystem's recordings (the services they import; an import of another subsystem's load- or save-class engine slot is
left out, since only engine slots make it), and `uv run tools/wasm_glue.py --check` fails when the manifest is
not what it writes. `uv run tools/wasm_modules.py check-module FILE.wasm --name <subsystem>` checks a file against any
entry.

The fixture manifest's entries also have `slot_arg`, `slot_result` and `data_word`, the values its
check uses (section 14).

### 4.3 The layout version

`layout.json` carries `layout_version`. The manifest states the version a module was built against in the `layout` of the module's entry, and the version of the core in the top-level `layout`. All of them equal `layout_version`, and a change of the layout of any record the block holds (a field added, moved or resized) raises the version, the manifest's fields with it. The manifest checks of the repository and the kit's export refuse a manifest whose fields differ from the version. A module's own manifest, embedded in its `.wasm`, repeats its entry, so a host that reads it can tell a set of modules built against another layout. The reference's loader reads neither the manifest's `layout` nor a module's own manifest, and no vector or run gives a manifest or a module of another version. So the core gate's table has no class for the layout-version refusal (its `layout` class is the memory layout of section 2.1, a different check) and section 5.2's order no place for it: a host that makes the layout-version refusal chooses its class and its place itself (section 17 says the same of the presentation module).

A module's embedded manifest counts towards its size, so a `size_budget` is at least twice the larger of the module's built size without it and the budget before it.

## 5. What the loader does and refuses

### 5.1 Order

1. Read the manifest and check it (5.2).
2. Create the memory and the table and define `env.memory` and `env.__indirect_function_table`.
3. The host defines every import of every group (sections 9 and 10). An import that is not defined
   by the time a module that needs it is loaded is an instantiation error (the loader can stub missing
   imports as traps; the game does not ask for that).
4. For each module the game loads: check the interface majors (section 10); zero its window; compile it; check its
   float operations (section 3.3); link its imports; instantiate it (this runs the start function); look up each name of `exports` as a
   function export and fill free table entries (2.3); read each name of `data` as an i32 global
   export, whose value is the address of the data word (section 8).
   The game loads every manifest entry that is not `blocked`, in manifest order, and every `blocked` entry
   (the `presentation` and `engine` entries excepted) that has a clean-room `NAME.wasm` beside the exe, or with
   `-modules=<name>[,<name>...]` only the entries named; the others run their native defaults. A name
   that is not in the manifest, that is `blocked` with no `NAME.wasm` beside the exe or that is given twice ends the game at start-up.
   `cmake -DBT_CLEANROOM_MODULES=DIR` makes the `wasm_runtime` target copy the `NAME.wasm` files of DIR (`tools/btm_modules.py build`
   makes them from a checkout of ozgb/btm) beside the exe, in place of the built modules (never the `presentation` or `engine`
   module's), and refuses a file that imports anything its manifest entry does not list under `imports` or `optional_imports`
   (section 9.1). A core that loads the engine module loads it first, as the manifest's order has it, since the
   others import from it (section 19). Before
   step 4 the game checks, for every entry, that the manifest and the glue tables agree on `blocked`.
5. Before each slot call the host writes the data words (section 8). At the first slot call of a
   tick the host sets the fuel counter (section 11). A slot call made while an import runs is a nested call, and
   the one rule for it is in section 9.3.

### 5.2 Refusals

Each refusal is an error that names the manifest or the module (and, for overlaps, both modules). The game ends on any of
them at start-up (section 13). When a manifest has more than one fault, the loader reports the first in the order
`docs/core-gate.md`, "loader and fuel", states.

- A manifest that is not valid JSON (a number with a fraction or an exponent included, section 4.1) or not an
  object; a required field missing; a value that is not a non-negative integer (`stack_size`, and a module's
  `fuel_budget` and `size_budget`, included); `memory_pages` or `window` zero, or `memory_pages` over 65536; a
  `fuel_budget` of 0 (section 11.3); a `scratch`, a `load_data`, a `view` or a `presentation_memory` that is not `[base, size]`, or a `load_data`, a `view` or a `presentation_memory` of size 0.
- A block that does not fit the memory; a scratch area that does not fit the memory or that passes
  the block base; a load data region that does not fit the memory or that starts below the block's
  ceiling or the scratch area's end; a view region that does not fit the memory or that starts below the block's
  ceiling, the scratch area's end or the load data region's end; a presentation memory that does not fit the memory, that starts below the end of the view (or of the region below it), that leaves a gap above that end or that does not end the memory.
- No modules, a module without a name, a duplicate name, a missing `data_base` or `table_base`,
  `exports` or `data` that is not a list of names.
- A module whose window does not fit the memory, or whose table range does not fit the table.
- A window that reaches the block base, the scratch base, the load data base, the view base or the presentation memory base.
- Two windows that overlap, or two table ranges that overlap.
- A module not in the manifest, loaded twice, or loaded before the memory exists.
- A module that breaks the rule of section 3.3: an operation of its list that is not wrapped, a vector float
  operation, or a relaxed SIMD operation. The class is `nan_unwrapped`, and the check comes after the
  module compiles (with the relaxed SIMD operations allowed) and before it is instantiated.
- A module that does not compile, or does not instantiate: an import the host did not define, an
  import whose type differs from the host's (the host's types are `i` for i32, `f` for f32 and `d` for f64),
  an import of the memory or table with a minimum above the real size or a maximum below it, or a trap in its
  start function. The reference loader compiles with WebAssembly's default features, minus atomics and threads: a module that uses an
  atomic instruction (the prefix 0xfe), alone or with a shared memory, does not compile, whatever else it holds, so it is class
  `compile`, never `nan_unwrapped`, even when it also has an unwrapped float operation. A module with sign extension, saturating
  conversions, bulk memory, reference types, multi-value, tail calls, exceptions, memory64, multiple memories, extended constants,
  function references, garbage collection or integer vector code compiles (and then meets the check of section 3.3).
- A name in `exports` that is not a function export, or a name in `data` that is not an i32 global
  export.
- A function export whose type is not the entry's: an entry's `slots` gives the parameter and result kinds of each slot
  (section 4.2), and the export's wasm parameter and result types must be those of its kinds (`i32` for `int`, `linear`,
  `block`, `scratch` and `handle`, `f32`, `f64`; no result for `void`). A slot with no `slots` entry has the kinds of the manifest's
  `signatures` for the entry's `interface`, and a slot with neither is not judged. An export of any other wasm type, a `v128` or a
  reference type included, is a wrong type and is refused, not an error of the loader. The
  module's `__fuel_set` must be `(param i64)` and its `__fuel_get` `(result i64)`, when it exports them. The refusal is
  class `export`, and no table entry is filled before the check.
- An interface-major problem (section 10).

What the loader does **not** check, and the build must:

- that the module's data, stack and element segments lie inside its window and table range
  (the reference's `build` fails when the linked data or stack leave the window, when the table
  entries leave the range, or when the window meets another module's or the scratch area);
- that the base a module was linked at is the manifest's `data_base`: the reference's build checks
  only that the linked data and stack lie inside the window. A module linked at another base
  instantiates without a loader error, and its data goes where it was linked, not where the
  loader zeroed and the statics check looks. Link at the manifest's base;
- that its imports are exactly the allowlist (every call of `imports`, any of `optional_imports`, nothing else) and its exports
  exactly the entry's (the reference's `imports` check); the
  types of the exports the host calls are checked by the loader, above;
- that it has no imported global, that its metering surface is intact, that its size is within its
  budget, and that the interface majors and signatures agree with the headers (the reference's
  `check`).

A conforming build runs those checks. The judge (section 15) runs the reference's own checks on a submitted module before it
plays: `uv run tools/wasm_modules.py check-module FILE.wasm --name SUBSYSTEM` runs the window and table check, the
imports, exports and kinds check, the canonical-NaN check (section 3.3: class `nan_unwrapped` and the loader's words, for the
first instruction that breaks the rule), the metering surface and the size budget on that one file, against the manifest's entry. It
exits 0 when the file passes, 1 when it prints problems, and 2 when the check could not run (an unknown subsystem, no
`wasm-tools`, an internal error): that is not a verdict on the module.

## 6. Slots

A slot is a function export of the module's wasm instance, named exactly like the interface's slot
(`UpdateWind`, `Apply`). The module's `exports` lists them, in the interface's slot order.
`Apply` takes a `linear` address of the module's `<Module>EventHeader` record, the event of its inbox, and the size
in bytes of the event's payload (6.1). The in-repo host copies at most the largest payload of the module's inbox kinds
(the header's size when no kind has a payload struct) and passes the smaller of that and the size it was given.

**Engine slots.** A slot named in the entry's `engine` stays in the engine: loading and saving a game, the network, the
presentation, and the queries only the dump, a saved game or the campaign makes. The module does not export it, and
the host calls the engine's native slot instead, with the module's state in the block as the native slot reads it. A
re-implementation leaves these out of its module; they are the engine's until a later issue moves them. The setup slots
that change a match are no longer among them: they are their modules' exports (section 18.9).

### 6.1 Event payloads

The events and effects of a module with an inbox share one convention. Each module has an `<Module>EventHeader` that
starts with `int kind` and holds the fields every kind of the module has (pathfinding's is `PathfindingEventHeader`).
Each kind has a payload struct `<Module><Kind>` (`TargetingSetUnit`, `EconomySpend`) that starts with the header and adds
the fields of that kind, or has no payload struct, in which case the event is the header alone and its size is the
header's. A payload is plain data: 4-byte fields and arrays of them, or of bytes, no pointers; a unit or a piece state is a block
offset. Two kinds share one payload struct only when their fields mean the same.

A payload that names a set of units carries it as a bit set over one player's range of the unit array, not as a counted
list: the header's `unit` is the first unit of the range (the player's `unitsBegin`), and bit `i` (bit `i % 32` of word
`i / 32`) stands for the unit `i` records after it. The set has a fixed size, so the payload has one size and fits an
inbox entry, and the units come in the order of the unit array, the order 3.1c gives them their orders in.
`OrdersGroupCommand` holds 512 bits, above the 500 units a player may have.

The publisher passes the payload's size with it: `Emit(&payload, sizeof payload)`. An event of fewer
than 4 bytes has no kind to route by, and is a fatal error. The scheduler copies `size` bytes into a 128-byte inbox entry,
keeps the size with it, and hands the subscriber the event as a pointer to the header together with its size, whether it
delivers the event at once or from the inbox: the size the publisher gave, for a route that says `as published`, and the size
of the payload of the subscriber's own kind, for a route that builds the subscriber's event (below). A slot that consumes an event takes the header and that
size, `Apply(header, size)`: it first refuses a size smaller than the header with outcome 0, before it reads `kind`; then
it switches on `kind`, checks that `size` is at least the size of that kind's payload, and refuses a smaller one with
outcome 0 and no change (a `void` `Apply`, as wind_meteors', just ignores it); only then does it read the payload's fields.
The module's interface header says which struct belongs to which kind. An effect is routed by its kind, and its route says
what the subscriber is handed. The routes whose `mapping` is `as published` (the events other modules and the engine publish
to an inbox, which are kinds of that inbox) hand the subscriber the event itself: it reads the payload of the kind it
subscribed to, and does nothing with an event smaller than that payload. Every other route is of an effect, a kind of the
publisher's own outbox, which the subscriber has no kind for: the delivery builds the subscriber's event from it, of the
subscriber's kind that the row's `subscriber_kind` names, its fields filled as the row's `mapping` says, and hands the
subscriber that event, never the effect. The subscriber's `Apply` is called with a kind of its own header, as the recordings
show (`c units.Apply (385,Unit#1) 8 = 1`); an effect smaller than the publisher's payload builds no event. A route whose
subscriber has no event for the effect is called through a slot of the subscriber instead, and its `subscriber_kind` is the
slot's name (`docs/schedule.md`, "Routes", defines the notation of `mapping` and states each rule).

**Where routes are stated.** Which subsystem receives each effect, and whether it is delivered before the publish returns
(synchronous) or from the subscriber's inbox (queued), is stated in two places and nowhere else: the interface headers,
whose effect enums name the kinds a module publishes and whose event enums name the kinds its inbox takes, with what each
does; and `docs/schedule.md`, "Routes", which is the route table itself, a row per publisher, kind and subscriber in the
order the effect is delivered, with each row's delivery, the kind of the event the subscriber is handed and how its fields are filled, and the rules for when an inbox is delivered. The table is
generated from the engine and checked in CI, so the two do not drift; it is also a file of the kit, `data/routes.csv`.

- **Finding.** The host finds a slot by export name in the module's instance. It never looks one up
  in the table. (The loader keeps the slots in the order of `exports`, and puts free table entries in
  that order, but a host calls by name.)
- **Signature.** A slot takes at most 16 arguments and returns at most one result, each i32, f32 or f64,
  as the manifest's `slots` entry says in kinds (section 7). Calling-convention keywords of the
  engine's native language do not exist at the boundary: a slot called with an implicit `this` in
  the native build takes it as its first argument.
- **Calling.** The host calls with its arguments in order. It does not check the real wasm signature
  against the manifest on each call (the call is unchecked, for speed); a mismatch is a build
  error that the reference's `imports` check finds, not something the host detects.
- **Exactly the slots.** A module exports its slots, the data words, and the two fuel functions
  (section 11), and nothing else.
- **Nested calls.** The host supports a slot call made while an import runs (an import that calls back
  into the engine, which calls a slot of the same module or of another): through any slot, of any
  module, including one already on the call stack, to the depth cap. A module that is not on the stack has its own
  handle table and its own fuel counter, and one that is shares them with its outer call (sections 8.1 and 11.2). The one rule is in section 9.3, "A slot call made while an import runs".
  A module must not rely on shared state it read before an import that can call back (section 9.3).

- **Hook points.** Every slot's doc comment ends with a `Hooks:` line: the synced mod hooks of
  [#1](https://github.com/ozgb/byte-tactics-moddable/issues/1) that attach to that call, or
  `Hooks: none`. The `Apply` slots, the tick drivers and the world-view slots have one too. A hook
  that changes how a module answers an event (`UnitDestroyed`, `AllowCommand`) is named on that
  event kind's doc comment instead, and an event kind with no hook has no `Hooks:` line. A hook that
  runs once a tick (`GameFrame`) is named on the tick driver that starts the tick,
  `units.UpdateAllUnits`. A named slot or event kind is where the hook runs, so a re-implementation
  keeps it as a call or an event of its own, with the same arguments and at the same point in the
  tick: it does not fold it into another slot or inline it into its caller. Milestone 3 decides how
  a module calls the hook; until then the line only fixes where.

## 7. Argument kinds and the pointer rule

A kind says what an argument or a result is. The wasm type of `int`, `linear`, `block`, `scratch`
and `handle` is i32; of `f32`, f32; of `f64`, f64; `void` is no result.

| Kind | At the boundary |
| --- | --- |
| `int` | a 32-bit integer: a count, an enumerator (a random stream is 0 for the main stream, 1 for the load stream), a flag, a signed value |
| `f32` | an IEEE 754 single, the 32 bits carried unchanged: the host moves it as a 32-bit pattern and does not pass it through a wider or a canonicalising type |
| `f64` | an IEEE 754 double |
| `void` | no result |
| `linear` | an address in the shared memory; 0 is null. The object it points to is in the module's window, on its stack, or in the block (or in the scratch area, for a slot argument), and a callee reads and writes it in place; or it is load data outside the block (a frame table or one of its frames, section 7.1), which a module reads and never writes |
| `block` | a linear address that lies inside the state block, or 0. As a result, the host checks that it lies inside the block |
| `scratch` | a linear address in the scratch area, where the host put a copy of a native object for this call |
| `handle` | an opaque u32 (section 8) |

A params or event record such as `MeteorShowerParams` (the `LoadMeteorDefaults` argument) or `WindMeteorsParams` (a payload the `Apply` slot reads) is a `linear` argument: the caller owns the object and the callee reads and writes it in place.

The published headers spell every integer at the boundary as `int` or `unsigned`, which are 32 bits
on every target; `long` and the C library's size type, whose width depends on the platform, are not used. A slot or a
service may still take or return a `char`, a `short` or a `bool` (`unsigned char player`, an
`unsigned short` unit id). Each is the `int` kind, an i32, carried as clang's wasm32 C ABI carries
it: the side that produces the value extends it to 32 bits, the caller for an argument and the
callee for a result, and the side that receives it does not extend it again. A `signed char` or a
`short` is sign-extended, an `unsigned char` or an `unsigned short` is zero-extended, and a `bool` is
0 or 1. A module in another language must keep the same rule: it passes and returns these values
already extended, and it may rely on what it receives being extended. A `bool` field of a record is
one byte of the record's layout; it is not an argument kind.

### 7.1 The pointer rule for Milestone 2

- **A pointer stored in the block is a block offset.** It is a 32-bit offset from the block's base
  (0 is null), not an address. A module and the engine store and read the same bytes. To follow it,
  add the block base: the value of the data word `g_blockBase` (section 8), which equals
  `block_base`. To store one, subtract the base. A record that stores a pointer has a field of this
  kind (a `Ref`); the record layout says which fields.
- **A raw pointer field of the block is a linear address.** A field that is a plain pointer (not a `Ref`) holds the address
  the engine's own code stored in it, which is an address in the shared memory, 0 for null: it is not a block offset, and
  this section's offset rule is for `Ref` fields only. A module follows it with the load data or `Game` reads this
  section names and never writes a raw pointer field it did not allocate itself. The mission module reads one this way and
  writes one: it reads `Game.options`, the skirmish options table (a
  `SkirmishOptionsTable` of `layout.json`: 11 entries of 24 bytes, six 32-bit ints each (`SkirmishPlayer`: the controller,
  the side, the ally group, the metal, the energy and the colour), then the mission option flags, the fixed locations flag,
  the map name, the gadget count, the current entry and the difficulty, 0x22c bytes in all), and never writes it; it writes
  `Mission.mapList`, the map list of the `Mission` record, and `Mission.mapCount`, its length. `mapList` holds the address
  `services.SimAlloc` gave for the buffer of the names (0 for none), which the engine frees by that address when the mission
  is freed, so the module neither moves nor frees the buffer after it stored it, and a list it replaces it frees itself with
  `services.SimFree` first.
- **A pointer argument is a linear address.** Every pointer given to a slot or to an import, and
  every pointer returned, is an address in the shared memory, never an offset and never a native
  address.
- **A pointer to load data is a linear address.** Some block fields point at load data outside the
  block: a frame table (a GAF animation's frames) or one of the frames it lists. Such a field holds
  the object's address in the shared memory, not a block offset. The engine loads or makes every
  frame table before the match starts and neither changes nor frees it while the match runs, so the
  address stays valid across ticks. The recordings (`tests/replay/`) show these fields:

  | Subsystem | Field | Points at |
  | --- | --- | --- |
  | los_radar | `Game.losTable` | the sight masks, a frame table loaded from a GAF |
  | features | `Feature.seqburn`, `Feature.seqdie`, `Feature.seqreclamate` | sequences of the feature type's GAF |
  | features | `Spot.anim.src` | the animation of a sequence cursor, a frame table |
  | features | `Feature.object` | the 3D model of the feature type, which features never reads and passes, as the 32 bits the field holds, to `scripts.ObjectStateSize` |
  | scripts, weapons | `ModelPiece.object` | a node of the loaded 3D model of the unit's type, the start of a piece of its model state |
  | units | `UnitModel.model` (`Game.types[N]`) | the first node of the loaded 3D model of unit type N, which units passes to `scripts.CreatePlayerObjectState` |
  | units | `UnitDef.data` | the compiled script of the unit type, in scripts' own layout (section 18.7): `scripts.LoadScript` writes it, units only tests it for null, and scripts reads it from the unit type that `scripts.SetCob` and `scripts.CreatePlayerObjectState` take; 0 for a type with no script |
  | scripts | the `model` argument of `scripts.CreateObjectState` and `scripts.CreatePlayerObjectState` (an argument of the slot and of the import) | the first node of a loaded 3D model |
  | scripts | `CobScript.table` | the compiled script of the unit's type, in scripts' own layout, as `scripts.SetCob` stored it |
  | weapons | `weapondef.explosionSeq`, `weapondef.splash` | the explosion sequences of the weapon type's GAFs (the splash one on a lava world) |
  | weapons | `Debris.ref1.src`, `Debris.ref2.src` | the animation of a sequence cursor, a frame table |
  | weapons | `DebrisFace.texTeamSrc` | a face's team texture, a frame table whose address weapons copies from the loaded 3DO model |
  | weapons | `DebrisFace.texPic` | a frame of that table, which weapons writes from `GetGafFrame`'s result |
  | weapons | `GafSrc1.ptr` to `GafSrc3.ptr`, `GafSources.ptr` | sequences of the fx GAF (`Game.src1` to `Game.src3`, `Game.sources`) |
  | weapons | `DamageTableEntry.name` (`WeaponDef.table`'s entries) | the name of a damage table entry, a zero-terminated string in load data that a module reads and never writes; the field holds the copy's address in the `load_data` region, never a block offset, and the copy is made by whoever loads the weapon types: a module that has the load slots (`LoadWeaponTypes`) makes it with `LoadAlloc` (section 18.4), and the host makes it only for a module without them (the native build keeps its native pointers) |
  | weapons | `GafLists.ptr` | the three explosions of `Game.lists`, frame tables the engine makes at load rather than reads from a GAF |
  | orders | `OrderTableEntry.name`, `OrderTableEntry.value` (the order type table's entries) | the order type's name and its status text, zero-terminated strings in load data that a module's own `RegisterAllOrderTypes` writes with `LoadAlloc` (section 18.4) when it has the load slots: each field holds the string's address in the `load_data` region, never a block offset, and `orders` reads `name` (for `MissionTypeFromName`) and leaves `value` unread |

  A module gets these addresses from such fields, from the GAF services (section 9.3) and from the
  loaded 3DO model data (a face's texture). It reads a frame table and its frames
  (`FrameTable.count`, a frame's size, offsets, transparency and pixels) and never writes them.
  Nothing traps a write: a wasm32 memory has no read-only pages, so this is the module's obligation,
  not something the host enforces. The host copies frame tables and frames into the `load_data` region
  (section 2.1) when a field first points at one, and the fields hold the copy's address; the native
  build maps nothing and its fields hold native pointers. A loaded 3D model is load data in the same way: the host
  copies the whole file, as the game holds it once loaded, into the `load_data` region when a field first points into it,
  and every pointer inside the copy is an address of the copy. A model address of a field or an argument (above) may
  point at any node of the model, not only its first. `scripts.ObjectStateSize`, `scripts.CreateObjectState` and
  `scripts.CreatePlayerObjectState` take the model as such an address (an address that is neither a copy the host made nor inside an allocation the module made with `LoadAlloc`
  ends the game as a load data error, section 13). A model the module built itself with `LoadAlloc` (section 18.4) is the module's own: it writes the
  model, in the layout of this section, with every pointer a linear address inside the load region, and the root node is the first byte of its allocation. The game
  reads it, and binds the textures of its faces as it does for a model it loads (until it does, the picture word of a textured
  face is a string of the model). The module writes the model completely before it first passes an address inside it to the game, in a field or an import argument, and never writes it after that
  (section 18.4); the replayer's imports only name the model, so it is judged by name there, `docs/replay-format.md`, "A module's own load". A module reads these parts of a model and never writes any of them:

  | Part | Layout (byte offsets) |
  | --- | --- |
  | a node, 52 bytes | the state byte (0); the number of vertices (4), of faces (8) and the index of the first face, -1 for none (12), 32-bit signed; the box (16, 20, 24) of three signed 32-bit offsets of the node, mirrored as the vertices are (x and z negated, so the box in the game's copy has the opposite x and z of the file's bytes); the name (28), a pointer to a zero-terminated string; the vertices (36), the faces (40), the sibling (44) and the child (48), pointers that are 0 for none (the sibling and the child are nodes) |
  | a vertex, 12 bytes | three signed 32-bit coordinates x, y and z, as the game holds them once loaded (x and z mirrored) |
  | a face, 32 bytes | the fill colour (0); the number of vertices (4); the pointer to its 16-bit vertex indices (12); the flags word (28), whose bit 0 says the face is textured, bit 1 that it takes its picture from a sequence and bit 2 that it is shaded; the picture word (16), the number of the face's sequence (its index and duration) when bit 1 is set, else 0 or a pointer to a frame of load data (a texture) or to a string of the model; the sequence (24), a pointer to a frame table when bit 1 is set; the texture kind (20), whose low byte is the kind of the sequence |

  The faces of a node are in the order the game holds them once loaded, which is not the order of the file (the loader
  sorts them): a module reads that order from the copy and never computes it. The host writes the picture word (16, the
  sequence's index and duration, 4 bytes) of each face whose bit 1 is set, and sets the sequence (24) to 0 when the game's
  sequence ends, once per tick: after the game steps its sequences, which is after phase 5 (features) and before the wind
  phase, so a module that reads a face after the wind phase reads the word the game holds. The host writes it into every copy it made of a model with such
  a face, from the game's own model, so that the copy always shows what native code reads; a module never writes these
  words, and the host writes no other word of a copy after it made it. A pointer field of a model that is not in
  the list above is not one a module may follow.

  Of the modules, only los_radar reads frame data as simulation input (the
  sight masks of `Game.losTable`). features uses a sequence only as a timer, and weapons' cursors and
  debris pictures are presentation state kept in the block. units reads one more such field,
  `ModelState.bitmap`, a unit's cached picture: that frame is not load data but the presentation's,
  which draws it and may replace it while the match runs, and units only tests whether the field is
  null.
- **A module that loads its own data writes these layouts itself** (section 18.7). The tables above and below are what a model or a frame table must look like in the region when a second module, or the engine, reads it through a block field: the layout of 3.1c's loaded copy, node offsets included, since a recording names a model's node by its offset in that copy. Data that only one module reads has no published layout.
- **The class word table starts the `load_data` region.** Some block objects are told apart only by
  their first word, which in the engine is the address of their class's code: a native address that
  differs from one build to the next, so the kit cannot give it. The host writes the build's words,
  one 32-bit word per entry, at the `load_data` base (0x10100000), before the first slot runs and
  before any load data is mapped; the load data starts at the next 8-byte boundary after the table.
  The table's length and order are `class_words` of `layout.json`: entry `index` is at
  `load_data` base + 4 × `index`, and the table has as many entries as `class_words` lists (49
  today). Each entry names the object kind (`class`, as the recordings name objects) and the offset
  in the object of the word (`offset`): 0 for the first word, or, for a class that has a second base
  with code of its own, that base's offset and its name (`base`); such a class has two entries, the
  word at 0 and the base's word. The table covers the object kinds of the replay recordings that
  have a word: the concrete classes a recording names. It leaves out three classes with a word that
  no recording names as an object: `Callback` (a script's completion handler, which a recording names
  as a callback), and `PacketManager` and `PacketReceiver` (the network's one instance of each, in the
  sim globals, which no module reads as an object). An index never changes: a new class is
  appended, and a class that is gone keeps its entry, with `removed` set and no `offset`, and its
  word is 0. The words are opaque: a module compares an object's word with an entry to learn its class, and copies an entry
  into an object it makes so that the engine's slots recognise it; it never computes with a word or
  calls through it, and never writes the table. The host hashes the table with the load data and
  checks those hashes after each tick of a test-mode run, so a write to it ends the game at the end of that tick,
  with `load_data: the load data changed at tick <tick>` (section 13), rather than where the write is made. A replay writes the table of the build that replays, so a
  recording, which names an object by its class, stays the same from build to build, and a call
  that writes the table fails the replay.
- In Milestone 2 every module is WASM and every object the simulation uses is already in the shared
  memory, so no translation happens: the caller passes the address of the object where it lives. The
  two rules together mean that a pointer into the block is an offset when it is stored and an address
  when it is passed.

### 7.2 What the in-repo host does (a native engine)

The in-repo host is a native program that still owns some objects in its own memory, so it translates
at the boundary. A Milestone 2 host does none of this, but the kinds were named for it, and the
behaviour is the contract the existing module was built against.

- A `linear` slot argument that is an object in the block is passed as its address in the memory.
  An object outside the block is copied into the scratch area and the scratch address is passed;
  after the call it is copied back if the slot can write it. An object that is bigger than the
  scratch area is a fatal error.
- A `scratch` slot argument is always such a copy. All copies start at the scratch base, so a slot
  has at most one `scratch` argument. The module reads such an object only through the import that
  takes it; its raw bytes and the offsets inside them are for the engine, which is free to change them.
- An import's `linear` argument is checked to lie inside the memory (not past its size); an
  argument outside it is a trap that names the import and the argument index. An import that takes a
  buffer together with its size checks the whole buffer, from its address to its size, and refuses a
  size below 1. An import that takes a buffer without a size does not look at how many bytes the callee
  will use, so the module is responsible for passing a buffer big enough.
- A `block` result that is not inside the block is a trap.
- **The glue is generated.** One generic glue holds the loader, the services and the checks above, and a generated
  table gives each module's slot table, slot calls and interface imports, from its manifest entry, the replay schema's
  argument modes and the interface header. A
  slot argument of mode `handle` becomes a handle, `text` a copy in scratch, an object in the block (`object`, `weapon`,
  `load`, `pending`, or a pointer with no mode) its address, `region` its address and the `g_region` word (8.2),
  `world` nothing (the host keeps the world view and a module reaches it through the view's imports), an `event` a
  scratch copy of at most the inbox's largest payload, an `array` the first `count` elements of the argument, where `count` is the member of the event's payload that the kind names (`PathfindingProgress.count` and `PathfindingFinished.count` for `ApplyPathEvent`'s `waypoints`, 0 for any other kind), at most the argument's `max` (64), a buffer with its length a scratch copy of that many elements,
  and a pointer to a record a scratch copy of the record, copied back unless it is only read. Each pointer field of a copied record (a member of pointer type in the interface header's struct) is turned from a native pointer into a linear address on the way in and back into a native pointer on the way out, with 0 staying 0, and an address outside the memory is refused. An interface import's
  pointer argument is checked to lie in the memory, a `handle` one to be live, and an argument the callee writes a pointer
  through has that pointer turned back into an address, and so has each pointer field of a record the callee fills in
  the caller's memory, unless the call's result is 0 (the `name` of `mission.GetMissionFeature`'s record is the address
  of the text in the mission's record, which lies in the block).
- **Publishing.** The host hands an `Emit` to the scheduler as the subsystem's native code publishes the same kind, as an effect: every module's recording has `services.Emit` lines that carry the payload, so a replay compares a module's `Emit` with the line its recording has, byte for byte.

### 7.3 A buffer the caller supplies

A slot that returns a list of objects takes a buffer from the caller, so that no memory is handed
across the seam and no native container layout is part of the contract. `los_radar.GetVisibleEnemiesInRadius` (kinds `[int, linear, int, int, linear, int] -> int`: the player, a
position, a radius, flags, the output buffer and its capacity in units) is the slot of this form, and
`units.GetFactoriesInRadius` (the player, a position, a radius, the buffer and its capacity) has it too.

- It returns the number of units found, which may be above `capacity`.
- It writes the first `min(count, capacity)` units to `out`, each as a block offset (section 7.1), in
  the order the engine finds them, and writes nothing past `capacity`.
- The host copies back to the caller's buffer only what the result says the module wrote, at most
  `capacity` entries: the bytes of `out` after the first `min(count, capacity)` units are not changed,
  as when a native module is the callee. A module must not rely on the bytes it leaves unwritten
  being copied back, and a caller may keep its own contents there. The same holds for `map.UnitsInRange`
  (`ids`, its result is the number of ids written) and for `pathfinding.Poll` (`out`, its result is the
  payload's size in bytes, at most `size`).
- A caller sizes the buffer for the most the list can hold: the engine's list of units has each unit
  once, so a buffer of one entry per slot of the unit pool never gets a count above its capacity.

## 8. Handles and the loader data words

### 8.1 Handles

A **handle** is how the engine gives a module a thing the module can only hand back, never look at:
a TDF record, a bank of saved-game items (`HapiBank`).

- It is an opaque `u32`: index plus 1 into a table the host keeps; 0 is the null handle.
- It is valid **only until the outermost slot call returns**: the call of the module that is not made while the same module is
  on the call stack. A call made while an import runs of a module that is not on the stack has a table of its own, released when that
  call returns, and one of a module that is on the stack shares its outermost call's table (section 9.3). The host clears the table then, so a
  handle kept in the block, in a static or in a `TdfFile` of the module's own memory that outlives the call is garbage later,
  and a later call may give the same number to something else.
- Within one outermost call, the same engine object always has the same handle. The table holds 32
  handles; more than 32 live at once in one call is a fatal error. `TdfFile_Destruct` releases the
  handles of the file's records, and the host gives the lowest free number to the next new object,
  so a slot may load and destroy any number of files one after another. A walk over more than 32
  records of one file in one call still runs out, since every record it selects keeps its handle until the
  file is destroyed. Mission's `CountMissions` and `MissionExists`, which make such a walk on a campaign of
  more than 31 missions, are engine slots (campaign queries), so no module makes it yet; a module that takes them needs an
  ABI change first (a larger table, or a record handle that lasts only while it is its file's current record). A released
  handle is an unknown handle to every import.
- A module must **never read through a handle**: it is not an address. It only passes it back to an
  import whose parameter kind is `handle`. An unknown handle (above the number issued) and a null
  handle where an object is required are traps naming the import.
- A `TdfFile` object (three 32-bit words: root record handle, current record handle, flags) lives
  in the module's own memory, usually on its stack, and the TDF imports write the two handles into
  it. A module therefore constructs, uses and destroys a `TdfFile` inside one slot call.
- **A file the engine keeps.** A `TdfFile` that lies in the sim block (the campaign file in `Mission::list`, offset 2568 of
  the 3780-byte `Mission`) is the engine's own, and a module that loads it (`TdfFile_LoadFile`) leaves it there: when the
  outermost call returns, the host turns the file's `root` and `current` words back into the engine's records and keeps the
  records, so the engine's own slots (`CountMissions`, `MissionExists`, `GetCampaignMissionName`, `AdvanceMission`) read the
  file at a later tick or call. A module never reads those words in a later call, and a handle it holds of the file's records is
  garbage then, like every handle. At its next call a module that wants the file reads the engine's current words as
  handles again through any TDF import given the file's address (they come back as new handles of that call), or loads it
  again. `TdfFile_Destruct` of a file in the block frees its records and leaves it empty. A handle the module does not hold
  at the next call is no handle: using it is the trap of an unknown handle. A write of 0 into the `current` word of the
  file, before the first TDF import of the call that is given the file's address, survives that import: the host leaves a
  word the module wrote before it as written, so no record is current and a select then looks in the root. (After that import
  the word holds a handle, and 0 is the null handle, which also leaves no record current.) A module that reads a record of a
  kept file after another select writes 0 there first, as the engine's own slots clear the current record before each select.
- **How many handles a call takes.** Every record a call hands to a module takes one handle until the call ends, and the same
  record takes the same handle. `TdfFile_LoadFile` takes one, for the root of the file it loaded, and leaves no record current
  (the current word is 0). A select (`TdfFile_SelectRecord`, `TdfFile_SelectRecordAt`) that finds a record takes one for it, and
  one that finds none takes none. So a walk over a kept file takes one for the root and one for each record it selects: n
  records make n + 1, and the 32-handle limit is met at the 32nd handle of one call. Mission's `LoadMissionByName` of type 1 holds
  the root of the campaign file (1), a handle for each of the n mission records it selects, and the root and the header record of
  the mission file it parses for the conditions (2): n + 3. A campaign of at most 29 missions therefore fits; the game's largest
  has 25.
- **A file the caller parsed.** A module may write 0, or a handle it holds of a record of that file, into the `current` word
  of a `TdfFile` the caller built (the engine's key reads of `SelectSchema` do): the host checks the handle names a record of
  that file and turns it into the record, as for any import. 0 leaves no record current, and a handle makes that record
  the current one. `TdfFile_SelectRecordAt` walks the children of the current record by index.

### 8.2 The loader data words

A module exports the **data words** its entry lists: four, five for economy, pathfinding and players (with `g_region`), four for los_radar (`g_game`, `g_simGlobals`, `g_blockBase` and `g_region`: its entry leaves `g_extTdf` out, since it reads its files itself and builds no data path), and three for the engine module (`g_game`, `g_simGlobals` and `g_blockBase`: it builds no data path and takes no region, section 19). Each is an exported i32 global whose value is the address, in
the module's window, of a 4-byte location (`g_extTdf`: a 4-byte area). The name list is `data` of the
module's manifest entry. The loader reads each global once, when the module is loaded. **The host
writes the words before every slot call, so a module may assume they are set whenever a slot runs**,
and not in the start function.

| Export | The host writes | Used for |
| --- | --- | --- |
| `g_game` | the linear address of the game record (the top-level simulation record, in the block) | the module's pointer to the game record |
| `g_simGlobals` | the linear address of the simulation globals record, in the block | the module's pointer to the globals record |
| `g_extTdf` | the 4 bytes `tdf` plus a terminating 0, the extension of TDF data files (written when the entry lists it) | building a data path |
| `g_blockBase` | the linear address of the block's first byte (`block_base`, 1048576 today) | adding to a block offset, section 7.1 |
| `g_region` | the linear address of the module's state region in the block, the record the last slot that takes a `region` argument was given (0 before one has); the host refuses a region outside the block | the module's pointer to its own state |

The `MeteorShowerParams` record and the event payloads (6.1) are not data words: they reach a module as the `linear` argument of a slot (section 6).

The host writes the words directly, not through an import. They are excluded from the hash of
section 12.

## 9. Imports

A module's imports are the allowlist below and nothing else.

### 9.1 The allowlist

- `env.memory` and `env.__indirect_function_table`, as in section 2. The reference's `imports` check
  requires both; wasm-ld leaves the table import out of a module that never uses it, so such a
  module takes one function pointer to keep it.
- The functions its manifest entry lists under `imports`, group by group: `imports` is
  `{group: {name: [[kinds], result]}}`. A group is an interface (`weapons`) or `services`. The module
  imports each function by group and name exactly as listed, and imports nothing the entry does not
  list, and every listed function must be imported (the lists are exact).
- The functions its manifest entry lists under `optional_imports`, the same shape as `imports`: the one
  exception to the exact rule. The module may import each of them, by group and name and with the listed
  kinds, or leave it out, and either passes. They are calls only a modded module makes, behind a switch
  that is off by default, which neither 3.1c nor a module built without the switch calls. A name is in
  at most one of the two lists, and an optional group counts as a group the module uses (section 10).
  The one entry today is scripts' `mission.GetMissionParams` (ozgb/btm#285): a scripts module built
  with mods answers COB value 271 through it, and one built without them does not import it.
- No imported globals, tables or memories other than the two above. No function from `env`, from
  a group whose name starts with `wasi`, or from any group the entry does not list. No clock, no
  random source, no file or network function.
- A module with a load slot lists `LoadAlloc` under `services` (the manifest has it for each such module), and a module that reads
  a game file itself in its load lists the `files` calls it makes (`LengthByName`, `ReadAt`) under `files`, as the engine
  module lists the two it reads a TDF file with, in whatever call `TdfFile_LoadFile` is imported (section 19). The lists are
  exact, so a module that lists a call it does not import is refused like one that imports a call it does not list.
- The module's exports must equal the entry's `exports` plus its `data` plus `__fuel_set` and
  `__fuel_get`, exactly.
- For every import and slot, the manifest's kinds must match the wasm signature: the same number of
  arguments, `f32` exactly where the wasm type is f32, `f64` exactly where the wasm type is f64, and `void` exactly where there is no result.

The reference's `imports` check enforces all of this on every built module. It is the check that
catches non-determinism at the boundary whatever language the module is written in. It refuses an import it cannot read,
such as one of a compact import section.

### 9.2 Interface imports

A group named after an interface imports the interface's slots by their names, with the interface's
signature. The game manifest's module imports `weapons.FindWeaponByName`. The host defines each by calling the engine's slot of the same name.

| Import | Signature (kinds) | Behaviour |
| --- | --- | --- |
| `weapons.FindWeaponByName` | `[linear] -> block` | finds a weapon definition by its TDF name (a NUL-terminated string); returns its address in the block, or 0 |

**A world view answered by a module.** The world views, `econworld` and `pathworld` (section 4.2), are groups of an
interface header's world view struct, and the host answers them. A host that loads the engine module (section 19) answers
them through it instead: it defines each import of `econworld` and `pathworld` but three as the engine module's slot of the
same name, so the importing module's call runs in the engine module. The three are `econworld.Emit`, which publishes
through the routes and inboxes of `docs/schedule.md`, and `pathworld.BeginSearch` and `pathworld.EndSearch`, which deliver
the map's pending inbox and call a slot of the map module; the engine module makes neither, so the host keeps answering
them. The importing modules do not change: the names, kinds and majors are the header's, and a module cannot tell which
answers. The host's own checks of an import's arguments (section 7.2) and its refusal `the world view is not set`
(section 13) come before the slot runs, as for a service the engine module answers (section 19, "How the others reach
it"), so a run ends at the same call with the same text whichever answers; an import with no such check, as the unit walk
(`FirstUnit`, `LastUnit` and `NextUnit`), may be bound to the slot itself. A host that does not load the engine module
answers every world view import itself, as the in-repo game does.

**An import's text result.** An import whose `linear` result is text (`mission.GetNameSlot`: the name in a slot of the match setup, a NUL-terminated string)
returns an address in module memory, or 0 for no text, and the host refuses an address outside the memory (section 13). The text is valid until the calling slot
returns: a module reads it in place during that slot, and copies what it keeps, since the next call of the slot, or another import's answer, may put something else
at the address. A module never keeps the address from one slot call to the next, and never writes through it. A replay answers such an import from its recording
with the text in module memory in the same way (`docs/replay-format.md`, "Against the WASM module").

### 9.3 Engine services

The `services` group is the engine functions a module may import, and `interfaces/services.h` declares exactly those,
each as a free function under its import name. `signatures.services` of the manifest gives each one's kinds, whether or
not a module of the manifest imports it yet, and a module's `imports.services` is a subset of it. An engine class's
member is imported as `<Class>_<Member>`, with the object as the first argument: a `linear` address when it lives in the
module's memory (a `TdfFileLayout`) and a `handle` when it is an engine object (a `TdfRecord`, a `HapiBank`). The rest
of the engine's services (the scheduler's publishing and synchronous calls, the recorders of the dump's events, the
whole TDF and console command classes) are in an engine header outside `interfaces/`, which only the native engine
includes; a module reaches the scheduler's calls through the imports of "Routes in the recordings" below. The imports'
signatures are below.

**Who answers a service.** The host answers every service, unless it loads the engine module (section 19). A host that does
answers `GameRand`, `RandomInt`, `SimAlloc`, `SimFree`, `SimRealloc`, `LoadAlloc`, `RecordSimEvent` and `SimCaptureAlloc`
through the engine module's slot of the same name, `SimAllocTagged` through its `SimAlloc` with the size, every import of
the `network` group (`interfaces/network.h`) through its slot of the same name, and the parsers, `BuildDataPath`, the seven
TDF services and the four GAF services, through its slot of the same name ("The parsers in the engine module", below); it
answers the rest itself (`FatalError`, the bank services, `GetCobChecksum`, `GetSlotDpid`, `FindSlotByDpid`,
`SchedPassDeliver` and `Emit`). The behaviour below is the same either way, in a test-mode run and in a live run, and a module cannot tell which answers: the
names, kinds, majors and refusal texts do not change. The in-repo game loads no engine module.

**The parsers in the engine module.** A host that loads the engine module keeps the handles of section 8.1 and translates
them: the engine module keeps a file's records in the block, and a record is, for it, the linear address of the record. The
`TdfRecord_*` slots take that address as their first argument (`linear`, where the import's is `handle`): the host checks the
handle as section 7.2 says and passes the record's address to the slot. The `TdfFile_*` slots take the module's
`TdfFileLayout` with record addresses in `root` and `current`: the host turns the handles there into addresses before the
call and the addresses the slot leaves into handles after it, as it does for records the host answers itself, and
`TdfFile_Destruct` releases the handles of the file's records. The parse, the order of a record's fields and which of
two fields of one name a lookup returns are those of `docs/files-gate.md`, "The TDF reading", whichever answers. The records of a file that no `TdfFile_Destruct` unloads stay
allocated in the block. The engine module reads the file with `files.LengthByName` and `files.ReadAt`, into `SimAlloc`
allocations that `TdfFile_Destruct` frees, and writes 0 in `flags`, the third word of the layout, which no module reads: a
module never reads the word, whichever answers. `BuildDataPath` builds the plain path only (section 18.3, "The data language
directory"): `dir`, a backslash and `name`, and, when `ext` is neither null nor empty, the path cut at its last full stop
(which may be one of `dir`'s, when `name` has none) and a full stop and `ext` appended. The GAF slots read frame tables and
cursors as the rows below state, and a table, an animation or a frame address that is not load data ends the game as "The
GAF services take load data" says. `FatalError` stays the host's, and a parse error of `TdfFile_LoadFile` ends the run with
the parser's text (`Parse error in .TDF File! ...`) as `FatalError` does (section 13). A record's layout is the module's own and the contract names none of its words, so a host never relies on one, and a tree cannot be made cyclic through a service or a slot. A word of a `TdfFile` in the module's memory that names no handle of the call (`root` or `current`, any 32-bit value, read as unsigned) is refused as `unknown handle <n>` by the import it is given to, with the import's name.

| Import | Signature (kinds) | Behaviour |
| --- | --- | --- |
| `GameRand` | `[int] -> int` | advances the named random stream and returns the next value, 0 to 0x7fff; the stream's state is in the block |
| `RandomInt` | `[int] -> int` | a random number in `[0, range)` from a generator of its own, whose state is `rng.seed` in the recordings and is not a game logic stream (`rng.main`, `rng.load`); a range below 2 gives 0 and leaves the generator alone |
| `FatalError` | `[linear] -> void` | ends the game with the NUL-terminated message after the call unwinds (section 13); does not return to the module |
| `BuildDataPath` | `[linear, linear, linear, linear] -> linear` | builds `dir\name.ext` below the data directory into the buffer (first argument) and returns the buffer's address: `dir`, a backslash and `name`, then, when `ext` is neither null nor empty, the path cut at its last full stop and `.ext` appended; the host traps if the result is not the buffer |
| `TdfFile_Construct` | `[linear] -> void` | builds an empty file in place, a `TdfFileLayout` (root, current record, flags); a module never reads `flags`, and the engine module writes 0 there |
| `TdfFile_Destruct` | `[linear] -> void` | unloads the file and frees the engine's records |
| `TdfFile_LoadFile` | `[linear, linear] -> int` | loads and parses the file at a path; returns 1 when the file was read, with the new root as `root`, no current record and the old records freed, and 0, changing nothing, when no file has the path or it is empty; a parse error ends the game with the parser's text (section 13) |
| `TdfFile_SelectRecord` | `[linear, linear] -> int` | selects the first child of the given name, compared without case, of the current record (of the root when none is current) as the current one, and returns 1; when it has none, no record is current and it returns 0 |
| `TdfFile_SelectRecordAt` | `[linear, int] -> int` | selects the child at an index (from 0, in file order) of the current record (of the root when none is current) as the current one and returns 1; when there is none (an index below 0 or past the last child) no record is current and it returns 0 |
| `TdfRecord_GetFieldInt` | `[handle, linear, int] -> int` | reads an integer field, or the default (third argument) when it is missing; the field is the one a lookup of the key returns and its text reads as the integer of `docs/files-gate.md`, "The TDF reading" (a C `atoi`: `0x10` reads 0, `42abc` 42) |
| `TdfRecord_GetFieldDouble` | `[handle, linear, f64] -> f64` | reads a double field, or the default; the text reads as the double of `docs/files-gate.md`, "The TDF reading" (`42abc` reads 42, a word 0) |
| `TdfRecord_GetFieldString` | `[handle, linear, linear, int, linear] -> int` | copies a field's text into a buffer (arguments: record, destination, key, size, default), cut to `size - 1` bytes and a NUL, and returns 1; when the field is missing it copies the default whole (nothing when it is null) and returns 0 |
| `HapiBank_OpenAccount` | `[handle, linear] -> int` | opens the named account of a saved-game bank |
| `HapiBank_SetIntegerItem` | `[handle, linear, int] -> int` | writes an integer item of the open account |
| `HapiBank_GetIntegerItem` | `[handle, linear, int] -> int` | reads an integer item, or the default |
| `SimAlloc` | `[int] -> linear` | allocates the size in bytes in the state block, zeroed and 8-byte aligned, and returns its address; the allocation stays until `SimFree` returns it, across ticks, and its bytes are game state like any other of the block; a size of 0 is allocated like any small size, as the block's smallest chunk, so it returns a new address, never null, which `SimFree` takes back; a size the block cannot hold ends the game (section 13) |
| `SimAllocTagged` | `[linear, int] -> linear` | allocates as `SimAlloc` does (arguments: tag, size); the tag is a NUL-terminated name of the allocation, which the recordings carry and which changes nothing |
| `SimFree` | `[linear] -> void` | returns an allocation of `SimAlloc`, `SimAllocTagged` or `SimRealloc`, by the address they returned, to the block; null does nothing |
| `SimRealloc` | `[linear, int] -> linear` | resizes an allocation (arguments: its address, the new size in bytes) and returns its address, 8-byte aligned as `SimAlloc`'s, which may move: the bytes up to the smaller of the two sizes are kept, those past the old size are zeroed, and a moved allocation's old address is returned to the block as `SimFree` returns it; a null address allocates as `SimAlloc` does; a size of 0 frees the allocation as `SimFree` does and returns null; a size the block cannot hold ends the game (section 13) |
| `LoadAlloc` | `[int] -> linear` | allocates the size in bytes in the load region (section 18.4), zeroed and 8-byte aligned, and returns its address; there is no free, and the host frees every allocation of a match when the next match's load begins (section 18.4); it is legal only while a load slot or a reload runs (section 18), and a call at any other time ends the game with `load_data: LoadAlloc outside a load`; a size the region cannot hold ends the game with `load_data: the region is full`; a size of 0 returns a new address, as `SimAlloc` does |
| `RecordSimEvent` | `[int, int, linear, int] -> void` | appends a sim event to the sim event queue of the block (arguments: kind, flags, the arguments as an array of 32-bit words, their count): one record per six arguments, at least one, each with the kind, the tick and the next six arguments (zero past the count), every record after the first with the flags and the continuation flag; the kinds, their arguments and the flags are in `docs/sim-events.md`; a queue that has no room ends the game in test mode, and otherwise drops the event and counts it in the queue's dropped count |
| `SimCaptureAlloc` | `[int, linear] -> linear` | reserves the size in bytes, rounded up to 8, in the radar arena of the block (`docs/sim-events.md`, "Radar events"), zeroes it, writes its offset in the arena to the 32-bit word at the second argument and returns its address; the offset is what a radar event records, and it holds until the drain that hands over that event empties the arena; an arena that has no room ends the game in test mode, and otherwise returns 0, writes nothing and counts it in the arena's dropped count |
| `GetGafFrame` | `[linear, int] -> linear` | returns the frame of the given index of a frame table (a GAF animation's frames: its count, a 16-bit word at the start, and 8-byte entries from offset 40, each the frame's address and its duration in ticks), or 0 when the index is negative or not below the count; the table and the frame are load data (section 7.1), so the result is an address outside the block that the module reads and never writes; it is a pure query (its result depends on its arguments alone and it changes nothing), so a module may call it as often as it likes and in any order: a replay answers each call by its arguments, and does not compare how many calls there are or where they fall among the other imports (section 15) |
| `InitGafSequence` | `[linear, linear, int] -> void` | starts a sequence cursor (a 12-byte record of the block: the frame index and the ticks left on it, two 16-bit words, the loop flag, a byte, and at offset 8 the animation's address) on an animation (a frame table, load data of section 7.1, its loop flag the byte at offset 2) at a frame index, the first frame when the index is not below the count, with that frame's duration as its ticks left |
| `StepGafSequence` | `[linear] -> int` | advances a sequence cursor by a tick: a cursor with no animation stays and returns 0; one with two or more ticks left loses one and returns 0; otherwise it moves to the next frame and its duration and returns 1, and past the last frame it goes back to the first when the animation loops, and when it does not, it drops the animation (address 0) and returns 1 |
| `GetGafSequenceFrame` | `[linear] -> linear` | returns the frame a sequence cursor shows: the frame of the cursor's animation (its address at offset 8, a frame table of load data, section 7.1) at the cursor's frame index, or 0 when the cursor has no animation or its index is not below the animation's frame count (a replay's copy of a frame table whose count its recording does not give has 65535 frames, so the bound never refuses a cursor the recording shows, section 15); the result is an address outside the block that the module reads and never writes; it reads the cursor, which `InitGafSequence` and `StepGafSequence` change, so it is not a pure query of its arguments and a replay compares it in the recorded order |
| `GetCobChecksum` | `[linear] -> int` | returns the checksum of the file a compiled script was loaded from, for the address of the script as the engine loaded it, and 0 for a null table; no module imports it since scripts 4.0, which computes the checksum of the file it loads itself (section 18.7), and the engine reaches it only through this import, so a module that did call it would leave an ordinary import line, compared in order like the other imports (it is not a query of section 15) |
| `GetSlotDpid` | `[int] -> int` | returns the network id of the player in a slot of the game record, or -1 when the slot is below 0 or above 10 (none) or its player's type is 0 (empty) |
| `FindSlotByDpid` | `[int] -> int` | returns the lowest slot, 0 to 9, whose network id (as `GetSlotDpid` gives it) is the argument, or 10 when none is or the argument is -1 |
| `SchedPassDeliver` | `[int] -> void` | runs the events queued for the scheduler module the argument names (its id: units 2, orders 3, players 4, weapons 6, ai 10, los_radar 11, scripts 13, movement 14), each through that module's `Apply` in the order they were published, and returns when the queue is empty; a driver (units' `UpdateAllUnits`) makes it before each slot that reads what the events change; an id outside the table, or of a module with no events, does nothing |
| `Emit` | `[linear, int] -> void` | publishes an effect (a payload that starts with its interface's event header; the second argument is its size in bytes) to the calling module's outbox, the one of its entry's `interface`, never one an argument names; `Emit` takes any kind a route carries from that outbox, the same set the native publish delivers; the host refuses, as an import error and in this order, a pointer outside the module memory, a size outside 4 to 128 bytes (an effect holds at least its kind, and at most an inbox entry), an effect that runs past the module memory, a kind not in the entry's `publishes` table, a kind of that table that no route takes from the module's outbox (the checks refuse such a manifest, so only one edited by hand gets this far), and a size other than that kind's; a per-kind hook then runs (wind_meteors' SPAWN, a `WindMeteorsSpawn`: the weapon slot must be in the table of weapons); the engine delivers the effect as the native publish does, as `docs/schedule.md`, "Routes", states (at once on a synchronous route or outside the tick, otherwise from the subscriber's inbox), and the recordings carry the effect's fields as the import's argument |

**A malformed argument changes nothing and does not trap, except as below** (ozgb/btm#25). The default modules never pass one, so no
recording shows what it does, and this is the contract: an address the import does not trap on (section 7.2) that is not
what the argument must be, or a number outside its range, makes the call return 0 (null, for an address; `-1` for
`GetSlotDpid` and `10` for `FindSlotByDpid`, their answers for none) and write nothing. For each service above:
`GameRand` with a stream other than 0 and 1, which returns 0 and steps no word; `SimFree` of an address that is not a live allocation (not one `SimAlloc`, `SimAllocTagged` or `SimRealloc` returned, or one already
returned); `SimRealloc` of such an address, which returns null; `RecordSimEvent` with a kind that is not
a kind of `interfaces/sim_events.h`, with a negative count, or with a null array and a count above 0; `SimCaptureAlloc` with a null offset
address; `GetGafFrame` with a null table; `InitGafSequence` with a null cursor or animation, or a negative index;
`StepGafSequence` with a null cursor; `GetGafSequenceFrame` with a null cursor; `GetSlotDpid` with a slot below 0 or above 10. `GetCobChecksum` of a null table is not malformed: it answers 0. `SimAllocTagged` takes any tag, null
included, since the tag changes nothing. `FindSlotByDpid` of `-1` is not malformed: it answers 10 without reading a
slot, as the engine's lookup does, and leaves an import line (`i services.FindSlotByDpid -1 = 10`) like any other
argument; `GetSlotDpid` below 0 or above 10 leaves none.

**The GAF services take load data.** The table of `GetGafFrame`, the animation of `InitGafSequence` and the animation a cursor holds for `GetGafSequenceFrame` and `StepGafSequence` are addresses
of the `load_data` region (sections 2.1 and 7.1), and a cursor's animation is one too. An address of the memory that is
neither a copy the host made nor inside an allocation the module made with `LoadAlloc` ends the game as a load data error (section 13), not as an import trap; one outside the
memory is the pointer trap of section 7.2. The engine module refuses every address outside the used part of the load region
(from its base to the fill mark) with `load_data: <hex> is not a load address`; an address inside the used part that lies in
no allocation or copy is outside the contract, and no vector passes one. A cursor (the 12-byte record that `InitGafSequence`, `StepGafSequence` and
`GetGafSequenceFrame` take first) that starts inside the memory but whose 12 bytes reach past its end is refused with
`import <service>: the cursor runs past the module memory` (section 13). The replayer takes the module's own table too, one a
module built with `LoadAlloc`: it runs `InitGafSequence` and `StepGafSequence` on the table's bytes and judges the cursor they leave,
and `docs/replay-format.md`, "A module's own load", says what it compares; the game takes it too, and reads its bytes under the rule of section 18.4, with every pointer in them a linear address inside the load region.

**Routes in the recordings.** A recording carries some calls a module makes to the engine under the engine's own
service names (`docs/replay-format.md`): the scheduler's publishing call and its synchronous calls into another
subsystem. No module imports these names. A module makes the call through the import of the table below, and a spec
names that import, never the recorded name. The import takes the arguments of the slot it names, in the slot's order. The
recorded line shows the ones the recording keeps: an argument it leaves out (the event of `Emit`, the position
buffer of `GetWeaponTargetPos`, the record of `Spend`) is not in the line, and a cell the line gives by value (`(x,y)`)
is passed as the address of a `Point16` holding it. The engine delivers the
callee's pending inbox before the call when the slot's header says so, and records a synchronous call into a module in
the dump as section "Who records the dump's events" states.

| Recorded call | Import | What the module does |
| --- | --- | --- |
| `services.ScheduleTargetingTargetUnit` | `targeting.GetWeaponTargetUnit` | asks for the unit a weapon aims at |
| `services.ScheduleTargetingTargetPos` | `targeting.GetWeaponTargetPos` | asks for the position a weapon aims at, into a `Vec3` of its own; the recording's `x`, `y` and `z` outputs are the three words the callee wrote |
| `services.ScheduleTargetingFind` | `targeting.FindWeaponTarget` | picks the best enemy for a weapon |
| `services.ScheduleTargetingFireAtWill` | `targeting.FindBestTargetIfFireAtWill` | picks the best enemy for a unit that fires at will |
| `services.ScheduleMapCanBuildAt` | `map.CanBuildAt` | asks whether a unit type can be built at a cell; the recording's `SimGlobals.g_lastPlaceMetalSum` output is the placement record the callee filled |
| `services.ScheduleMapCanPlaceUnitFootprint` | `map.CanPlaceUnitFootprint` | asks whether a unit type's footprint fits at a cell, with the same output |
| `services.ScheduleMapPickReclaimable` | `map.PickRandomReclaimableResourcesInRadius` | picks the best reclaimable energy feature and metal feature within a radius of a position (the callee scans the cells of the radius for reclaimable features and draws three times from the game logic stream for each kind it found); the `energy` and `metal` arguments are the addresses of 4-byte cells of the module, each holding the address of a `Vec3` of the module's own, and `energyAmount` and `metalAmount` are the addresses of floats, as the paragraph below says |
| `services.ScheduleEconomySpend` | `economy.Spend` | spends a player's energy and metal (an `EconomySpend`) |
| `services.ScheduleEconomyRequestGranted` | `economy.RequestGranted` | asks whether a unit's request for resources would be granted |
| `services.ScheduleMetalExtraction` | `economy.UpdateMetalExtraction` | sets a metal extractor's rate |

The kinds each module's outbox carries are the rows of `data/routes.csv` with that publisher; a spec names a publish by its kind and cites that file.

`map.PickRandomReclaimableResourcesInRadius` is synchronous and draws from the game logic stream, so a module that calls it
gets the draws in the order of the call. The call takes the position (the address of a
`Vec3`), the radius as an integer, and the four out arguments. For each kind the scan found (energy first, then metal), the
callee writes the chosen position's `x` and `z` into the `Vec3` the cell points at (its `y` is written too, with an indeterminate value that no caller reads, so a module must not rely on its own `y` surviving), leaves the cell
as it was, and writes the amount into the float. For a kind it found nothing of, it writes 0 into the cell and 0.0 into the
float. A module gives each cell the address of a `Vec3` of its own and each amount the address of a float of its own; the call is refused with an import error, as `Emit`'s refusals are, when an address is 0 or too near the end of the module's memory to hold its value, or when a cell's value is 0 or leaves less than 12 bytes (a `Vec3`) to the end of memory. The result is 1 when
either kind was found, else 0. The recording's import line holds the radius and the result, followed by
`o energy`, `o energyAmount`, `o metal` and `o metalAmount` lines (`docs/replay-format.md`, "A service that leaves a block
field behind"): the position is `(x,z)` or `null` (the cell now holds 0), and the amount is a float's bits.

`economy.RequestGranted` reaches the engine's `ScheduleEconomyRequestGranted`, so a module's call gets the same check a
native caller's does. The call does not deliver economy's inbox first, so it is answered as of economy's last run. The
check is made only in a test-mode run, and it is a fatal error only when a RESET or LOAD of the asking unit is pending in
economy's inbox (`RequestGranted: a RESET or LOAD of the asking unit is pending in economy's inbox`); any other pending
event leaves the call answered as of economy's last run. The engine's
call that delivers units' inbox at once has no import: only units' handling of the unit states the network receives
makes it, and that stays in the engine, so no module makes it and no slot matches it.

**A slot call made while an import runs.** An import hands control to the engine, and the engine's code behind it may call a slot of
any module, as 3.1c does, synchronously, inside the importing call: an import of the table above whose callee is another module,
a publish (`Emit`) that the engine delivers at once, a delivery of a phase driver (`SchedPassDeliver`), an interface import (9.2)
that reaches another subsystem. The engine cannot queue or defer these calls without changing the order of what happens. A WASM
module's slot call made this way is supported, and one rule governs every such call, between two modules, from a module back
into itself, and from a core:

- **Nesting.** The call is made on the callee's instance as a call from the engine's own code is. The caller's call is suspended at
  the import, with its linear memory, its globals and its stack as they were, and goes on when the callee returns. The callee runs
  to its end first, and may itself make imports that call further slots.
- **Re-entry.** A module may be called while it is already on the call stack, through any of its slots and through any other
  module: a module's slot, suspended at an import, may find the module's `Apply` (or any other slot) running on top of it, because
  its own `Emit` was delivered at once to its own inbox, because a delivery to its own inbox runs inside the import, or because another
  module's handler, called by the engine inside the first module's import, calls it. What the re-entered call wrote to the module's
  memory is there when the suspended call goes on.
- **Fuel.** Each module has its own counter (section 11). A call burns from the counter of the module it runs in, and the caller's
  counter does not move while the callee runs, so each budget measures its own module's work and a module that is swapped for another
  cannot push its caller over its budget. A module re-entered while it is on the stack burns from the one counter it has, which the
  call it interrupted has not reset (the host does not reset it within a tick), so the pair never burns more than one budget. A call
  that runs its module's counter below zero is out of fuel, as a single call would be.
- **Handles.** A call of a module that is not on the call stack has a handle table of its own (section 8.1): empty when the call
  begins, and released, with every handle in it, when the call returns. A call of a module that is already on the stack shares the
  table of its outermost call on the stack: a handle the suspended call holds at the import stays valid in the re-entered call and after
  it, a handle the re-entered call gets is valid in the suspended call after the import returns, and the table's 32 entries are
  shared between them. A handle names an object in the table of the call that got it, so a call that has a table of its own does not
  see the handles of the call that suspended at the import.
- **Depth.** The only cap is one total depth of the call stack of module calls: at most 16 slot calls of WASM modules are on the
  stack at once, a module that is on it several times counting each call. In 3.1c the deepest stack, over the conformity suite with
  every module as WASM, is 8 module calls, and the cap is that and a margin: it is there to stop a runaway recursion, and a call
  of a conforming module never reaches it. A call that would be the one past the cap does not run: the glue refuses it with
  `slot <name>: called past the cap of 16 module calls on the stack: <module>.<slot> > <module>.<slot> > ...` (section 13), the
  names being the calls on the stack from the outermost, and the game ends once the outer call returns.
- **A trap** at any level, or a fuel overrun, ends the game, as a trap of a single call does.
- **Recording.** A replay judges a module alone (section 15). A nested call is two lines in its recording: the import of the caller
  holds the answer the engine gave, and the call of the callee, when the callee is the module judged, is a `c` line under the `i`
  line of that import (`docs/replay-format.md`, "The phase driver"); the replay compares its event, its size and its result.

**A module's shared state may have changed when an import returns.** An import that can reach another module's slot, or the module's
own, can change the state the module shares with them: the block's records, the fields of the units, the economy, and what a nested
`Apply` wrote. A module therefore never keeps a value it read from shared state before such an import and uses it after the import
returns: it reads again. Every import of an interface group (9.2), `Emit`, and `SchedPassDeliver` can call back. A module's own
memory is as the module left it, so a value in the module's own statics or stack is not stale.

**A module's publish to its own subsystem.** An `Emit` of a kind that a route takes to the publisher's own subsystem
(orders' COMMAND, `data/routes.csv`, published by `ExpandGroupCommand`) is delivered as any publish is
(`docs/schedule.md`, "Routes"): when the route is synchronous, or the publish is outside the tick, the engine calls
the handler of the subscriber before `Emit` returns, and otherwise it queues the event in the module's own inbox for a
later delivery. When the delivery is at once, the host calls the module's own `Apply` export inside the `Emit` import,
after the event is copied and before `Emit` returns, so the module is re-entered by the rule above: its earlier slot call (here
`ExpandGroupCommand`) is suspended at the `Emit`, and `Apply` runs to its end on top of it and may itself `Emit`. When `Apply`
returns, `Emit` returns and the first call goes on, so what `Apply` wrote is there for its next statement, as for the native module.
The events already queued in the inbox are delivered first, each in its own call, then the event itself, one call after another and
never two at once. The nested call is a `c orders.Apply` line under the `i services.Emit` line of the publish
(`docs/replay-format.md`, "The phase driver").

**A phase driver's delivery to its own inbox.** The `SchedPassDeliver` import (the table above) whose argument is the module's own
subsystem (the units pass delivers `SchedPassDeliver(2)` between its slots) runs the events queued in the module's own inbox through
the module's own `Apply`, each in its own call inside the import, in the order they were published, and returns when the
inbox is empty. It is a re-entry by the rule above. The recording is a `c units.Apply` line under the `i services.SchedPassDeliver`
line (`docs/replay-format.md`, "The phase driver"). A delivery to the inbox of another subsystem whose module is WASM runs that
module's `Apply` the same way, and a handler of that module may publish back to the first.

**What stays in the engine.** A slot of an entry's `engine` (section 6) is not a module's, and nothing a module imports
reaches its state. `WriteState`, the dump's writer of a subsystem's state, is one: it is called by the test harness
only, outside the tick, and writes through the engine's `StateWriter`, which is not in the shared memory; the engine
writes a module's state from the block as it does a native one's, so a module writes nothing for the dump.
`mission.GetCampaignMissionName` is one too: it serves the menus and the map list, and the localised key it builds
needs the language prefix of the translation table, which no import gives. Map's plot-map slots (`LoadMetalPlotmap`,
`SaveMetalPlotmap`, `LoadPlayerFeaturesPlotmap`, `SavePlayerFeaturesPlotmap`) are save-class slots: their buffers of
`width x height` bytes (65536 on a 256 x 256 map) are the engine's, in its own memory, and never cross the boundary, so
no window or scratch area has to hold one. Map's entry imports no `files.Bank*` service for the same reason: the
saved-game bank is used only by those slots.

**The load-class slots.** A load-class slot loads or frees what a subsystem builds before tick 0, and no recording
covers it yet. The schema names the reason of each slot that is not part of the load's steps: `saved game`, `engine free`, `reload` or `engine load` (`docs/replay-format.md`). A subsystem's load-class slots are the slots of its own interface that its manifest entry keeps in
`engine` (section 6) while its module does not export them; a module that exports them is called at their steps of the
load, in the order of `docs/schedule.md`, "The load", and section 18 is the contract of that call. Until a subsystem's
module exports them, the host runs the native default. The setup slots are exports, not load-class slots (section
18.9). Ai's are `LoadProfiles`, `ParseDownloadableAiWeightScripts` and `ReparseAiWeightScriptsIfLimitNotSticky`: they
read the AI script files with `files.LengthByName` and `files.ReadAt` and run the command parser over them, in the
module. Ai's `Apply` takes `RELOAD_PROFILES` without them: the module resets the unit tables of every active computer
player and returns 1. The console publishes it outside the tick, where it is delivered at once, and then calls
`LoadProfiles` (section 18.6). Ai's `ResetAIPlayers` stays in the engine: nothing calls it, since `Apply` and
`LoadProfiles` do its work. Ai's `DumpPlayerAI` stays in the engine, as a dump query: it writes its
report to a file, and no service writes one. The slots that read or write a saved game's banks (`LoadUnits`, `LoadUnit`,
`LoadState` of weapons, `LoadPlayers`, `LoadConditions`, `LoadMappingData` and the others of their class) are outside
the load contract of section 18 and stay engine slots.

`tools/speclint.py` reads the first two columns of this table from the kit's copy of this page: a spec may name a
recorded call of the first column (to say which recorded line an import makes) as well as its import.

**Who records the dump's events.** In test mode a dump lists the events and effects of each module on the scheduler
(`docs/trace-format.md`, sections 8.22 and 8.24 to 8.30). The engine records each event it delivers to a module's
inbox, with the outcome `Apply` returns, and each synchronous call into the module (economy's `Spend`, features'
`Place`) with its answer. An effect is recorded by the service that publishes it: `Emit` puts the effect in
the calling module's outbox and records it in one call, so a module built from a spec has nothing else to call, and the dump's events
come out whole. The host takes the outbox from the calling module's manifest entry, never from an argument, so a module
cannot publish as another; an event kind cannot name the outbox, since kinds repeat across interfaces. The engine's native
modules publish and record their effects through an engine-only call that names the outbox, which no module can import. A module that takes over
another subsystem imports `Emit` and its manifest entry gets a `publishes` table, with no host change. No trace row hashes
these records. A replay carries a publishing service's call as an `i services.<Name>` line (for `Emit`, with the effect's
value and its size), and the gate judges an effect through what its subscribers do with it. The `services` list of a subsystem in the replay schema (`annotations.subsystems.<name>.services` of
`data/replay_schema.json`) is not the module's import list, which is `imports.services` of its manifest entry:
targeting's names `RandomInt` and `Emit`, and its recordings carry `i services.Emit` lines.

The services interface is at major 4 and minor 9 in the header (`SERVICES_VERSION_MAJOR`, `SERVICES_VERSION_MINOR` of
`interfaces/services.h`). The 1.x line added the scheduler's services one minor at a time; major 2 gave every recorder
of the dump's events and wind_meteors' publishing import the payload's size, and 2.1 and 2.2 added the recorders of orders, movement,
units and scripts. Major 3 splits the header: `interfaces/services.h` keeps the imports above, the TDF and bank
members become free functions under their import names, the strings they only read become const, the size
of `TdfRecord_GetFieldString` becomes an `int`, and the rest moves to the engine header. Since the import names and kinds stay, a module built against major 2 imports the same functions. Major 4 replaces that wind_meteors-only import with the general `Emit` (same kinds, `[linear, int] -> void`; the host takes the outbox from the calling module's entry). A module built against major 3 imports the old service, which no longer exists, so it must be rebuilt against major 4; no adapter covers a renamed import. Minor 1 adds the allocation services (`SimAlloc`, `SimAllocTagged`, `SimFree`), the sim event services (`RecordSimEvent`, `SimCaptureAlloc`) and the player slot services (`GetSlotDpid`, `FindSlotByDpid`), services the recordings of the subsystems other than wind_meteors import, so that each module's manifest entry can list them. Minor 2 adds the GAF services (`GetGafFrame`, `InitGafSequence`, `StepGafSequence`), which the recordings of features, los_radar and weapons import, with `linear` kinds: the frame tables they take are load data in the shared memory (section 7.1). Minor 3 adds `GetGafSequenceFrame`, which features imports to read the frame a smoke spot's cursor shows, with a `linear` cursor and result. Minor 4 adds `SimRealloc`, with which scripts' `SetCob` sizes a script's statics and pieces, so that the recordings carry the reallocation as an import line. Minor 5 adds `SchedPassDeliver`, with which a phase driver of a module delivers the events queued for a scheduler module between its slots. Minor 6 adds `GetCobChecksum`, with which scripts reads the checksum of a unit type's compiled script, which it cannot compute from the loaded copy (section 7.1). Minor 7 adds `LoadAlloc`, with which a module that loads its own data allocates it in the load region (section 18). Minor 8 adds no declaration: the game accepts a module's own `LoadAlloc` model, frame table and GAF file where it accepts a copy the host made, and never frees one (sections 7.1, 9.3 and 18.4).

`tools/abidiff.py` judges `services.h` entry by entry: every free function and non-virtual member function, keyed
`Class::Method` (the name a module imports is `Class_Method`) or by its plain name, with its return type, parameter
types, const-ness, calling convention and `static`. An entry removed or retyped is breaking and needs a major bump; one
added needs the minor bump. An overload added to a name that had one signature is breaking too, since both signatures
would map to the same `Class_Method` import. It also ties the header to the manifest: the entries, by import name, must
be exactly the names of `signatures.services`, each with its kinds there, and every name of a module's `imports.services`
must be one of them, or the `services (imports)` line fails. A service is added to the header and to
`signatures.services` in one change, before or with the first module that imports it.
The baseline is the newest `interfaces-v*` tag.

A service never returns a native address. A service that finds something outside what it may reach
(a pointer outside the memory, an unknown handle) traps with a message that names it (section 13).

## 10. Interface majors, signatures and adapters

An interface has a major version that changes when a slot is removed or its signature changes.
(A minor version, for an added slot, needs nothing here.)

### 10.1 What the manifest records

- `majors`: the current major of each interface and of each import group's interface, read from the
  interface headers. The game manifest's are in `wasm/modules.json` (section 16).
- `modules[].interface`: the interface whose slots the module implements.
- `modules[].majors`: for its own interface and for every import group, those of `optional_imports`
  included, the major the module was built against.
- `signatures`: for each interface, `{name: [[kinds], result]}`, the **current** signature of every
  slot and import the manifest's modules use. A name no module of the manifest uses is dropped, even
  one the interface still declares. A module built against the current major gives its name's
  signature; a name only older modules use keeps its entry, and the build fails when the interface's
  header no longer declares it (that module needs an adapter or a rebuild before the slot can go).
  `services` is the exception: it has every service `interfaces/services.h` declares, imported or
  not (section 9.3).
- `adapters`: a list of `{"interface", "from_major", "name", "args", "result"}`.

### 10.2 What the loader does

For each interface in the module's `majors`:

- A module built against a **newer** major than the manifest's, or whose `majors` or the manifest's
  entry is not a number, is refused.
- The **same** major: nothing to do.
- An **older** major: for each slot (own interface) or import (a group, of `imports` or `optional_imports`) of the module, compare its
  signature with the manifest's current one. Equal: nothing to do. Different: the manifest must
  have an adapter for the interface, the older major and the name. With none, the load is refused with an error
  naming the module, the interface, the slot or import and both majors. An adapter the loader cannot
  build (below) is refused with the reason.

The adapter makes the call between the two signatures; the module is not rebuilt. The **caller**
makes the call and the **callee** receives the converted call: for a slot, the caller is the host
(with the current signature) and the callee the module (the old one); for an import, the caller is
the module (the old signature) and the callee the host (the current one). `args` has **one entry per
parameter of the callee**: the index of a caller parameter of the same kind, or `{"const": n}`, an
integer constant for an `int` parameter. `result` is `"pass"` (the callee's result is the caller's;
both must have one, of the same kind), `"void"` (the caller has none) or `{"const": n}` (the
caller's `int` result is the constant).

Only reorders, drops, added constants and result changes between these forms fit. The loader
**refuses** any conversion that needs code: a different kind (an `int` into a `linear`, a `linear`
into a `handle`, an `int` into an `f64`), a constant for a parameter that is not `int`, an index out
of range, an `args` of the wrong length, a `result` of another form, a constant result for a caller
whose result is not `int`, a signature of more than 16 parameters. For an adapted import the host must have defined the
import with the manifest's current signature, or the module is refused. The loader judges the adapters from the
entry's `slots`, `imports` and `optional_imports` and the manifest's `signatures` alone, before it compiles the module, so a refusal does
not depend on what the module exports or imports.

Adapters apply to the module's slots as the host calls them, and to its imports as the module calls
them. They do not apply to a call through the table (2.3).

## 11. Fuel

Fuel bounds the work a module does in a tick, counted by code that is part of the module, so that a
host without engine fuel (a browser) stops a module at the same point. The engine's own fuel is off.

### 11.1 Rule v1

The rule is `fuel` of the game manifest, version 1:

> The counter drops by 1 at each function entry and at the top of each loop body (once per call and
> once per iteration). When it goes below zero the module traps (`unreachable`).

An implementation applies it to the finished module, after linking:

- The counter is a **mutable i64 global defined by the module**. It is neither imported nor exported.
  It starts at the largest i64 (9223372036854775807), so that a start function runs unmetered.
- At the **start of every function the module defines** (before any other instruction) and at the
  **start of every `loop` body** (so a branch back to the loop's top counts again), the module does:
  counter = counter - 1; if counter < 0, `unreachable`.
- Functions the metering adds (below) and imports cost nothing.
- The module exports `__fuel_set(i64)`, which stores its argument in the counter, and
  `__fuel_get() -> i64`, which returns the counter. These are the only way in or out.
- Nothing else about the module changes: no function, global, table, data or memory index moves, and
  the layout of memory and the table is the same. The reference pass adds the counter global, the
  two functions and the two exports after everything the module already has. It refuses a module that
  is already metered, since a second counter would burn twice per step.
- `tools/wasm_fuel.py` is the reference pass, and the data kit carries it as a standalone script (standard
  library and `wasm-tools` only, no game source): `python3 wasm_fuel.py module.wasm -o metered.wasm`, with
  `wasm-tools` at `tools.wasm-tools` of the manifest, found by `--wasm-tools`, `$WASM_TOOLS` or `PATH`. An
  implementation may run it or write its own pass from the rule above: the gate accepts a module by the surface
  (the exports, the counter not exported, no imported global) and by the fuel the module burns against its budget, never
  by how the pass was made. The reference's `build` runs the pass as the last step of building a game module, and
  `check` and `imports` verify the surface (the two exports present, `__fuel_set` of type `(param i64)` and
  `__fuel_get` of type `(result i64)`, no counter exported, no imported global). The loader checks the types of the two
  exports when the module has them, and does not check that they are present or that the counter is not exported (section 5.2).

Fuel counts the function entries and loop iterations of a module's own code, so it depends on the
final code: a different compiler, an inlining decision or a different optimisation level changes it.
A module's budget belongs to that build.

### 11.2 What the host does

- Before the first outermost slot call of each tick, the host calls `__fuel_set(fuel_budget)`, with
  `fuel_budget` from the module's manifest entry. It does not reset the counter again that tick, so
  the budget covers all the slot calls of the tick together, those made while another module's import runs included: each module
  burns from its own counter and the caller's does not move while a callee runs (section 9.3). The tick is the game's tick counter. A trap in
  `__fuel_set` is a trap of that slot call (section 13), and the slot does not run.
- In test mode the host reads `__fuel_get` after the tick; the fuel used is the budget minus the
  value read.
- Running out: a trap with the counter below zero is out of fuel. The game ends with a message that
  names the module, the tick and the budget (section 13).

### 11.3 Budgets

- `fuel_budget` is an integer from 1 to 2147483647. The game manifest's value is ten times the
  most fuel any tick of the conformity gate's scenarios burns (the gate's runs record the maximum). The
  load window, the slot calls before tick 1 (a module's load-time work, such as the creation of the players),
  is metered as one window under the same budget, and `fuel.txt` records it as an entry of its own, apart from
  the busiest tick (`tools/reference.py` reports both, the load as `load`). The budget covers the larger of the two.
  A blocked entry has them too: ten times the larger window (and 1.3 times the size) of the clean-room module the game ran in the tier,
  provisional where that run stopped early. The oracle gate does not judge them (above).
  The budget of a module that parses a game file is sized by its largest file, not by the scenarios: mission's load parses a
  campaign map's `.ota` (the largest of the game's is 214 KB, and a 173 KB one burns about 0.73 million fuel in a plain TDF
  parser, 4.2 fuel a byte), so its `fuel_budget` is 4000000, over twice the largest file's fuel, until its clean-room module is measured. The reference's `statics` run checks its stubbed run against the same budget.
- `size_budget` is the most bytes the module's `.wasm` may be, judged on the file as it ships, wrapped (section 3.3)
  and metered; the reference's `check` fails above it.

## 12. No hidden state

A module keeps nothing between ticks outside the block. Game state in a static would be missed by
the synchronisation hash, by saved games, by rejoining a game and by snapshots.

- Statics are the module's memory from its `data_base` up to the bottom of its stack
  (`stack_top - stack_size`), including bss. The stack and the four data words are excluded.
- In a test-mode run, the host hashes the statics after each tick. The first hash is the
  baseline. Any later hash that differs is fatal: the module name and the tick are in the message
  (section 13).
- The reference's `statics` check does the same on a stubbed run of 2000 ticks, with the imports
  replaced by stubs, and fails on the first tick whose hash differs.
- A buffer that one call needs and that is larger than the stack (`stack_size`, 4096 bytes), such as a list of 5000 unit
  references, lives in the module's statics. The block is not the place for it, because the block's bytes are game state.
  The module restores the buffer's bytes to what they were before the call returns, so the hash taken after the tick
  does not change. The buffer counts against the module's `window` (section 2.2), with the rest of its statics.
- A module may keep constants in its data, and values that are rebuilt every tick from the block
  (for instance, a pointer it computes each call). It must not keep anything the next tick reads.
- **One exception: a load bracket.** A module may change its statics inside a load bracket (a match load or a reload,
  sections 18.4 and 18.6), and the host takes the baseline hash again at the first hash after the bracket closes. A module
  keeps load-derived data there, such as the category table units rebuilds from the unit files at every load and reload and
  reads in later ticks. Nothing it holds is missed by a saved game, a rejoin or a snapshot, since each of them runs the load
  again, which rebuilds it. Only the host opens a bracket, so a module cannot use one to keep state of its own between
  ticks. A change outside a bracket is fatal as before.
- The engine module (section 19) has no exception: what it keeps from one call to the next, its load bracket and the load
  region's fill mark included, is in the block. Its world view slots keep nothing: each reads the block and
  writes only what the caller's arguments point to.

## 13. Errors and traps

Every error or trap ends the game, in this version. There is no recovery and no skipping a module.

- **Where it is reported.** The message goes to the log. In test mode the process then exits with
  code 2; otherwise the game shows a fatal-error dialog with the message.
- **Start-up errors** (a missing `.wasm`, a manifest or loader refusal from section 5, a module
  that fails to instantiate) end the game before the match. The message starts with the module name
  and then the loader's text, which names the module (and both modules of an overlap).
- **A trap in a slot or in an import's error.** The message is
  `<module> trapped at tick <tick>: <engine text>`. Before the match it reads
  `<module> trapped before the match: ...`. The tick is the game's tick counter. Causes:
  `unreachable`, an out-of-bounds memory access, a division by zero, a call through an empty table
  entry or one of the wrong type, a stack-overflow trap of the engine, an integer overflow trap, and an
  import returning an error (below).
- **Out of fuel.** `<module> ran out of fuel at tick <tick>: it burned more than its fuel_budget
  of <budget> in one tick`.
- **Hidden state.** `<module> kept state between ticks: its statics changed at tick <tick>`.
- **The sim block runs out.** An allocation the block cannot hold ends the process where it is made:
  `sim block: out of memory, the match setup's block size is too small (size <bytes>, ceiling <bytes>)`,
  written to the error output, then an abort. Unlike the errors above, it writes no log line and shows no dialog, and the
  exit is the abort's, not 2. A module's `SimAlloc` or `SimRealloc` of such a size ends the process this way, without a
  trap (section 9.3).
- **An import's refusal** is a trap whose text begins `import <name>: ` (an interface's import is named `<group>.<Name>`, a service by its bare name; when the engine adds a backtrace the refusal is the cause, on the line after its `Caused by:`) and names the cause:
  `pointer argument <n> is outside the module memory`, `the buffer size is below 1`,
  `the buffer runs past the module memory`, `a string runs past the module memory` (a string argument of `FatalError`,
  `BuildDataPath` or a `TdfFile`, `TdfRecord` or `HapiBank` service has no 0 before the memory's end), `a string is longer than 65536 bytes`,
  `the path runs past the module memory` (`BuildDataPath`: its buffer does not hold the longest path it could build, which is the
  lengths of its three strings plus 68 bytes), `the default runs past the module memory` (`TdfRecord_GetFieldString`: copying the default
  would pass the memory's end), `the cursor runs past the module memory` (a GAF service's cursor
  does not fit before the memory's end), `unknown handle <n>`, `null handle`,
  `returned a buffer other than the one it was given`, `returned a weapon outside the sim block` (or an `object`, a
  `region` or a `pointer`, by the result's mode), `returned a pointer outside the module memory`, `the world view is not
  set`; `SimFree` and `SimRealloc` add `the pointer is outside the sim block` (an address that is not null and lies outside the block, in the memory or not: the whole refusals are `import SimFree: the pointer is outside the sim block` and `import SimRealloc: the pointer is outside the sim block`, so the trap reads `<module> trapped at tick <tick>: import SimFree: the pointer is outside the sim block`); `Emit` adds `the size is outside an effect`, `the effect runs past the module memory`, `the kind is not in the module's publishes table`, `the kind is not routed from the module's outbox` and `the size is not the payload's size of its kind`, and a per-kind hook adds its own (wind_meteors' SPAWN: `the weapon slot is outside the table of weapons`).
- **Load data errors** end the game with the text itself (not a trap text): `load_data: <hex> is not a load
  address` (a GAF service or a model argument was given an address of the memory that is neither a copy the host made nor inside an allocation of the module's own `LoadAlloc`: the engine module refuses with it any address outside the used part of the region, from its base to the fill mark, and an address inside the used part that lies in no allocation or copy is outside the contract), `load_data: the load
  data changed at tick <tick>` (a module wrote a byte of a copy, of the class word table or of what `LoadAlloc` returned before the seal, which it must never do),
  `load_data: the region is full` (the host's copy or a `LoadAlloc` the region cannot hold), `load_data: LoadAlloc outside a load` (section 18.4), `load_data: the class words come first in the region` (the host wrote the class
  word table after mapping load data, or twice) and `load_data: out of memory`; a manifest without a `load_data` region fails at start-up with
  `the manifest has no load_data region`, and a class word table longer than the host holds with `the class word table
  is too long`.
- **Glue errors** name the slot: `slot <name>: g_game is not in the sim block`, `slot <name>: the region is not in the
  sim block`, `slot <name>: an object argument is not in the sim block`,
  `slot <name>: g_simGlobals is not in the sim block`, `slot <name>: the argument does not fit the
  scratch area`, `slot <name>: called past the cap of <n> module calls on the stack: <module>.<slot> > ...` (a slot call
  made while an import runs that would be the one past the depth cap; the call does nothing, the message names the calls on the
  stack from the outermost, and the game ends once the outer call returns: section 9.3), and `<module>: the handle table
  is full`.
- **A service that ends the game on purpose.** `FatalError(message)` does not end the process inside
  the call. The import returns an error carrying the message, so the call unwinds as a trap does, and
  the game ends with the message itself (not a trap text) once the call has returned: logged, then
  exit code 2 in test mode, otherwise the fatal-error dialog titled `Byte Tactics`. The message is the module's
  first 699 bytes up to its NUL byte; a line break in it is kept, not cut. The `host` group of the core gate, unlike a
  game run, also cuts at the first line break (`docs/core-gate.md`). A fatal of the
  game's own code reached inside an import (a parse error of a TDF file) ends the game the same way.

- **The stop file.** In test mode the host also writes `modulestop.txt` in the game's directory when the loader refuses a
  module, a module traps or runs out of fuel in any call the host makes into it (its fuel exports included), a glue
  error stops it, or a fatal error is pending when a call returns (`FatalError`). Its first
  line is the host's alone, from fixed words and the manifest's module names: `<kind> <module> <where>`, where `kind` is
  `load`, `trap`, `fuel`, `glue` or `fatal` and `where` is `before-match` or `tick <tick>`. The lines after it are the message
  of the log, which can hold text a module chose (an import's refusal that echoes an argument, `FatalError`'s message, an
  instantiation that ran the module's code). A reader that hands anything on takes it from the first line, never from the
  log: a module can write a line to the log that looks like any message above.

A conformance run uses these as pass/fail: a module that traps or runs out of fuel in a scenario
fails it.

## 14. Worked example: the Rust fixture

`tests/wasm/modules/rust` is the feasibility fixture for sections 2 and 3: a `no_std` Rust module
built by the commands of 3.1. It exercises the **memory and table imports, the fixed base, the
window and the table range, and an element segment in the module's range**. It does **not**
exercise the rest of this page: it exports `module_data` and `module_slot` (a function returning the
address of one data word, and one returning the address of a function-pointer cell), not slots by
name; it has no data words, no services, no fuel exports and no `imports`. It is checked by
`uv run tools/wasm_modules.py check`, and by `imports` against the two exports it has; the game's
`statics` check does not run it.

The fixture manifest gives it: `memory_pages` 4, `table_size` 64, `window` 65536, `table_slots` 16,
`stack_size` 4096, and for module `rust`, `data_base` 65536 and `table_base` 16. Build it, from
`tests/wasm/modules/rust`, with the command of 3.1 and `D` = 65536, `T` = 16, `N` = 4096 (and
`--offline` to stay on the committed lockfile). Then:

1. Create a memory of 4 pages with the same minimum and maximum, and a funcref table of 64 entries
   with the same minimum and maximum.
2. Define them as `env.memory` and `env.__indirect_function_table` and instantiate the module. It
   has no other imports.
3. The module's element segment has put its function at table entry 16, `table_base`. Calling the
   function at that entry with 7 returns 4342 (`slot_result` of the fixture manifest), 7 times 3 plus
   the data word 4321 (`data_word`).
4. `module_data()` returns an address inside the window, 65536 up to 131072, and the word at that
   address is 4321.

The same fixture's C counterpart is linked at `data_base` 131072 and `table_base` 32, so both fit
in one memory and one table side by side; the fixture manifest's windows and ranges do not overlap.

## 15. Judging a module

`tools/oraclegate.py` judges a module by behaviour alone. It plays the suite and the subsystem's stored recordings with the
submitted module in place of the default one, and writes a result that holds verdicts and the module's own values.

```sh
uv run tools/oraclegate.py MODULE.wasm --subsystem wind_meteors [--full | --recordings-only] [--manifest M] [--out DIR] [--build-dir build/modern] [--game-dir DIR] [--jobs N]
```

Every run first removes `DIR/result.json`, `DIR/runtime/` and `DIR/logs/`, so a run that stops with an error leaves no
earlier result behind. It has two routes, and the result's `scope` names the one it took:

- **`scenarios`**, the steps below: the suite and the recordings. It is the route of a subsystem whose manifest entry builds
  (no `blocked`), so that the game loads the module in every scenario.
- **`recordings`**, for a subsystem whose entry is `blocked` (its default does not build to WASM, so no scenario can load a
  module of it), or any subsystem with `--recordings-only`: step 1, then every recording below `tests/replay/<subsystem>/`
  (`long/` included, below) replayed against the module, one `replay_native_test.exe --wasm` run per recording (`docs/replay-format.md`, "Against the
  WASM module"). The scenarios are not played: the result has `scenarios: not_judged`, and the module has met its contract
  on those recordings only. `--manifest` judges against another game manifest than `wasm/modules.json`, on this route only:
  the replayer reads whichever `modules.json` lies beside it, but the game refuses at start a `modules.json` whose digest is
  not the one its glue tables were built from, so the scenario route can only play the manifest of the build it runs. To
  judge a module against another manifest on the scenarios, build the game from a tree that has it and pass that build with
  `--build-dir`.
  Before the first recording it checks the host: the build must have `replay_native_test.exe` and `wasmtime_host.dll`, and
  `wine replay_native_test.exe` with no arguments must print the replayer's usage line, which proves that wine starts a
  program in its prefix. When a check fails the run plays nothing and its result is an error of the host (below).

**Every stored recording is judged**, on both routes: the files of `tests/replay/<subsystem>/` and those of a directory
below it. Mission's `long/mission-build-unit` is one: CI does not replay it for its size (`docs/replay-format.md`,
"Replaying", the recordings of mission), but it is the only recording that reaches `GetMissionUnit`, `CountMissionUnits` and
`GetMissionFeature`, so the gate judges it beside `console-ilose`. A recording is named by its path below `tests/replay/`
without `.txt`: `mission/console-ilose`, `mission/long/mission-build-unit`.

**A blocked entry is judged without budgets.** Its `size_budget` and `fuel_budget` (section 11.3) are measured from the clean-room
module the game runs, are provisional where that run stopped early (four are the maximum, 2147483647: pathfinding, players, units and map), and mean nothing to the broker,
since they come from the module under judgement. So check-module does not judge the module's size, and the replayer runs it with the
largest fuel budget of section 11.3, 2147483647 a tick (`replay_native_test.exe --wasm MODULE.wasm --no-budgets`). Everything else of
step 1 is checked as for any module. The result has `budgets: not_judged`, and the summary line ends `budgets not judged`. A module
that is equal there has met its contract on its recordings. Every other result has `budgets: judged`.

The recordings route names the replay rules it judged under in `rules`:

- `queries`: the imports answered as pure queries, by their arguments, whenever the module calls them. They are not counted
  and their order among the other imports is not compared, so a module that asks more often, less often or at another point
  of the call is equal. `services.GetGafFrame` is the one (section 9.3); `InitGafSequence` and `StepGafSequence` change the
  cursor they take, and `GetGafSequenceFrame` reads it, so they stay in the recorded order. A query whose arguments no recorded call has is reported at the
  query (`query services.GetGafFrame`), with the arguments the module passed.
- `unread_arguments`: arguments the callee never reads, which are left out of the comparison of the import's arguments.
  `los_radar.GetMapCellAtPosition pos.y` is the one: the cell lookup reads only `x` and `z`, and the reclaim scan (the
  pick of a random reclaimable feature in a radius) passes a position whose `y` it never sets, so the recorded `y` is whatever was on
  the stack and no module can be asked to reproduce it. The `x` and `z` are compared.

1. It runs `uv run tools/wasm_modules.py check-module MODULE.wasm --name <subsystem>` on the file: the data, bss and stack
   inside the entry's window and the table entries inside its table range, no import off the manifest's list (no global,
   WASI, clock, random, file or network import), exactly the manifest's exports, the manifest's kinds against the wasm
   signatures, the metering surface, and the size budget (section 5.2, the checks the loader leaves to the build). A problem
   ends the run before the game starts: the problems are the result's `message`, the verdict is `refused`. The interface
   majors are not part of it. When the check could not run (exit 2), the run stops with an error and writes no result.
2. It copies the runtime files of the modern build (the exe, `wasmtime_host.dll`, `modules.json` and every module as built) into
   `DIR/runtime/`, removing what was there, and puts `MODULE.wasm` in the place of `<subsystem>.wasm`. The manifest is kept.
3. It starts the game on a ten-tick scenario. A refusal of section 5.2 (and a trap, out of fuel or `FatalError` before the
   match, section 13) ends that start, and the result is `refused`, with the refusal's `reason` and `class` read from the
   host's `modulestop.txt` (section 13) and never from the log; "What a refusal says" below. A module linked at another base inside its window is not
   refused by either step (section 5.2): it is judged like any other, and differs where its data is not where the loader zeroed
   it.
4. It plays `tools/reference.py --check --end-of-tick --tier` on that runtime (`--full`: the full `--check --end-of-tick`), and then
   `tools/replay.py --check --subsystem <subsystem>` on every recording below `tests/replay/<subsystem>/`, `long/` included. The comparisons are theirs.
   `--end-of-tick` judges each scenario on its `state` column (the `tick` row, `docs/trace-format.md`, section 6), the state at
   the end of each tick, and reports the `digest` column (every row of the tick) and the `view` column (the `view` row, the player view of the tick, `docs/view.md`, "The recorded view") beside it without failing on either.
   The shared gate lock is kept, a cached pass is not used, and the key of the cache covers the module, so a cached pass could
   not stand for another one.

`DIR/result.json` (default `build/oracle/result.json`) is built from fields parsed out of the two reports, never from their text:

| Field | Meaning |
| --- | --- |
| `format` | 5 |
| `scope` | `scenarios` or `recordings`: the route the run took |
| `budgets` | `judged`, or `not_judged` for a blocked entry's module, judged without its size and fuel budgets |
| `rules` | with `recordings`: `queries` and `unread_arguments`, the replay rules above |
| `verdict` | `equal`, `differs`, `failed` (a run did not finish, or a check other than the traces failed) or `refused`; a scenario counts by its `state` verdict |
| `digest` | `equal`, `differs` or `not_judged`: whether every judged scenario is also equal on every row of each tick (absent with `refused`) |
| `view` | `equal`, `differs` or `not_judged`: whether every judged scenario is also equal on the `view` row of each tick (absent with `refused`) |
| `subsystem`, `suite` | the subsystem, and `tier` or `full` (with `scenarios`) |
| `module` | `sha256` and `bytes` of the submitted file |
| `kit` | `interfaces` and `reference_traces`: the kit of the commit the gate runs from, found as the kit export finds it, never the newest tag of the repository: the `interfaces-v*` tag on that commit and the highest `reference-traces-v*` tag merged into it. A tag the commit lacks is `null`, and `reason` then says which |
| `seconds` | wall time of the run |
| `stage` | with `refused`: `check-module` or `load` (the game's start, step 3) |
| `message` | with `refused`: with `check-module` the problems it found, with `load` a fixed sentence for the `reason` and `class`; no `scenarios` or `recordings` |
| `scenarios` | `not_judged` with `recordings`; otherwise by scenario name: `status` (the end-of-tick state) and, for `differs`, `tick`, `phase`, `field` and `value`; `digest` and `view`: `status` `equal`, `differs` with the first `tick` whose digest (or view) differs, or `not_judged`; an `other_checks` entry (`failed`) when every scenario is equal and another check of the run failed, with `reason` `block-pointer` when it was the block pointer check: a fault of the harness's scan of the shared state block, not of the module |
| `recordings` | by the recording's path below `tests/replay/` without `.txt` (`<subsystem>/<recording>`, or `<subsystem>/long/<recording>`): `status` and, for `differs`, `line`, `tick`, `phase` (the slot), `kind`, `field` and `value`; with `recordings`, `call` (the replayer's call index) in place of `line` and `kind`, and `field` is the replayer's key (a field, `import <n> <name>` or `query <name>`) |
| `reason`, `class`, `import` | in a scenario or recording whose `status` is `failed`: why it did not run to its end, below (`import` only with a `module-trap` of class `import`); at the top level with `refused` and `load`: the refusal's `reason` and `class` |

A `status` is `equal`, `differs`, `failed` (the scenario did not run to its end) or `not_judged` (the run stopped at the first
divergence before this scenario was reported). Only the first divergence of a run carries `phase`, `field` and `value` for a
scenario: the others have their `tick`. A `value` is what the module produced; the reference's value, its memory and anything of
the build other than the names of the traced fields are never in the file. The report is cut into lines at line feeds alone,
and the divergence is read only from the lines of the divergence report, at their own columns (`first divergence:` at the start of
a line, `  first differing field:` after two spaces, the first of each) and after the line that opens the report: a run's log can quote text a module
chose, with a carriage return or another break in it, and such a quote is never read as a divergence. On the recordings
route a divergence is read only from a replayer run that ended as one (exit 1, its last line the count of failures), and only
from the lines printed after its last `DIVERGED` line, which come after the module's runs; any other end is `failed`. A
`value` with a character that is not printable is left out (null), and a `line` or `tick` that is not a number is null. The raw reports are kept in `DIR/logs/` for the host
and are not part of the result.

**Why a run failed.** A `failed` scenario or recording has a `reason`, one word of a closed set that says whose fault it is.
It is parsed from the run's output, and no text of the output (no message of wine, the replayer, the engine or the module, and
no source name) is in the result.

| `reason` | Whose fault | When |
| --- | --- | --- |
| `host-runtime` | the host's | wine did not start the program (its prefix does not load, say), or the replayer could not load `wasmtime_host.dll` |
| `host-replayer` | the host's | wine found no `replay_native_test.exe` |
| `host-timeout` | usually the host's (a module that stalls in native code also times out) | the run did not end in its time: the replayer's hour, or a scenario's timeout |
| `module-load` | the module's | the loader refused the module (section 5.2); `class` is `compile`, `instantiate`, `export` or `major` (an interface-major refusal, section 10), the classes of `docs/core-gate.md`, "loader and fuel" |
| `module-trap` | the module's | the module trapped or was stopped (section 13); `class` is `unreachable`, `memory_access`, `divide`, `table`, `stack` or `trap` (any other engine trap) for an engine trap, `out_of_fuel`, `import` (an import's refusal, with an `import` field: below), `glue` (a glue error or a full handle table) or `fatal` (the module called `FatalError`) |
| `unknown` | either | anything else: a crash of the process, a stop of the replayer that is none of the above, or a run that ended without a verdict |

Only `module-load` and `module-trap` have a `class`. A module that traps on a recording gets `failed` with `reason:
module-trap` and the trap's `class`. The class of an engine trap is read from the engine's cause line (`wasm trap: ...`),
which comes after the backtrace; the loader keeps the first 400 characters of the message, so when a long backtrace cuts the
cause off the class is `trap`, never a guess from the frames.

A trap whose cause is an import's refusal has class `import` and an `import` field, the name of the import (`group.Name`, or the
bare name of a service). The refusal is the cause when it is the line after the engine's last `Caused by:` (a trap in a slot, after
its backtrace), and the whole text when the text begins with it. The field is kept only when the name is one of the manifest's
import names, so it is a closed set and never text of the run; a refusal of another name has class `import` and no field. A name in
a line of the backtrace is never read.

On the scenario route the reason comes from the first line of the game's stop message (section 13), the one line
`tools/reference.py` quotes for a run that ended early, or from the last lines of a run that failed to start. That line names
`out_of_fuel`, `import` and `glue`, but an engine trap's cause is on a later line, so its class there is `trap` with no `import` field, and a run whose
quoted lines hold no stop message is `unknown`. The recordings route gives the full class.

**What a refusal says.** A refusal at `load` crosses as its `reason` (`module-load` or `module-trap`), its `class` and a
fixed sentence for the two: `the loader refused the module before the match: <class>` or `the module was stopped before
the match: <class>`. The classes are those of the table above, with `other` for a load refusal of none of them, and `fatal`
for any fatal error pending when a call returned, `glue` for a glue error. No text of the loader's message crosses, not the module's names in it either:
the message can hold text the module chose at run time (`FatalError`'s message, an import's refusal echoing an argument,
the error of an instantiation that ran the module's code), and a name the host printed cannot be told apart from it. A
`check-module` refusal crosses with its problems, at most 2000 characters: `check-module` reads the submitted file alone,
before anything runs, so its text holds only what the submitter wrote. The class is the module's to choose in any case
(it can trap one way or another), so it carries no more than a verdict does. The clean room's broker rebuilds the
sentence from `reason` and `class` itself and answers any other form of `refused` with `reason: unknown` and `the module
was refused`. A run that ended in the probe with no refusal file, or with one that does not say `before-match`, has no
refusal: the gate stops with an error and writes no result.

**An error of the host.** When the host check of the recordings route fails, the run writes `DIR/result.json` with only
`format`, `subsystem`, `reason` (`host-runtime` or `host-replayer`) and `error`, a fixed sentence for the reason that says the
fault is the host's, and exits 2. The clean room's broker answers such a result with an `error` and its `reason`, never
a verdict, and passes on no other text: an `error` result whose `reason` is not one of those two is answered with
`reason: unknown`. The broker's own timeout is an `error` with `reason: host-timeout`. Any other run that writes no usable
result is an `error` that names only the gate's exit status.

A module that is equal on `state` and differs on `digest` kept the end-of-tick contract with another order of work inside the
tick: the state at the end of each tick is 3.1c's, and some phase row in between is not. Format 1 had no `digest` and judged
the scenarios on every row; format 2 had no `view`; format 3 had no `scope` and no recordings route; format 4 had no `stage` and gave the loader's
message as a refusal's `message`.

Exit status: 0 when everything is equal, 1 when something differs or failed, 2 when the loader refused the module or the host
check failed.

#519 wires the tool to the sandbox's mailbox: a submitted module goes in, and `result.json` comes back.

## 16. Appendix: values in the manifests

The values below are read from the files named; they are copied here for orientation only.

| Name | Game manifest | Fixture manifest |
| --- | --- | --- |
| `memory_pages` | 6426 | 4 |
| `table_size` | 560 | 64 |
| `window` | 32768 | 65536 |
| `table_slots` | 32 | 16 |
| `stack_size` | 4096 | 4096 |
| `block_base`, `block_size`, `block_max` | 1048576 (0x100000), 33554432, 268435456 | none |
| `scratch` | `[720896, 327680]` (0xB0000) | none |
| `load_data` | `[269484032, 67108864]` (0x10100000) | none |
| `view` | `[336592896, 17432576]` (0x14100000) | none |
| `presentation_memory` | `[354025472, 67108864]` (0x151a0000) | none |
| `build_flags` | `-mno-nontrapping-fptoint` | none |
| `fuel` | version 1 | none |
| `nan` | version 1 | none |
| `majors` | one per interface header, as `wasm/modules.json` records them; they move with the headers | none |
| module `engine` | the first entry (section 19): `data_base` 163840 (0x28000), `table_base` 16, `blocked`, no budgets | |
| module `wind_meteors` | `data_base` 196608 (0x30000), `table_base` 48, `fuel_budget` 920, `size_budget` 27000 | |
| the 14 subsystems | row *i* (1 to 14, wind_meteors' row 0, section 2.2): `data_base` 0x30000 + *i* * 0x8000, `table_base` 48 + *i* * 32 | |
| module `presentation` | row 15, the last entry: `data_base` 0xA8000 (688128), `table_base` 528, `blocked`, no budgets | |
| module `rust` | | `data_base` 65536, `table_base` 16 |
| module `c` | | `data_base` 131072, `table_base` 32 |

## 17. The presentation module

The presentation module is the one module of the manifest that has no part in the tick. Its interface is
`interfaces/presentation.h` (`docs/presentation-interface.md` is the inventory), and it differs from a subsystem's in what its
entry may hold.

**The entry.** It is named `presentation` and its `interface` is `presentation`. Its `exports` are the slots of
`PresentationEntries` in the header's order, with these kinds (all are `linear` for a pointer to a record of the module's memory,
`int` otherwise): `Load` `[linear] -> int`; `Frame` `[linear] -> int`; `Shutdown` `[] -> void`. Its `majors` name `presentation`, the
five groups that are structs of its header (`display`, `sound`, `interface`, `commands` and `music`, each with the header's major, as `econworld`
has the major of `economy.h`), `files` and `view`, the interface of the view it reads (section 2.1); `signatures` has a table for each group.
Its row is the last of the manifest, `data_base` 0xA8000 and `table_base` 528, which made `table_size` 560.

**What it shares.** The memory, not the table. Its `env.memory` is the one memory of every module of the game (section 2.1), and
its `env.__indirect_function_table` is a table of its own of the same size, with its range at the same indices (section 2.3). The
only calls it can make into the engine are the imports of the six groups below, which the host checks on each call.

**What it may import.** Six groups, and nothing else besides `env.memory` and `env.__indirect_function_table`. Unlike a
subsystem's module, whose imports the build checks (section 5.2), a presentation module is checked by the host itself: it
refuses, before it instantiates the module, an import of another group, name or kind (`docs/presentation-interface.md`,
section 4).

| Group | Interface struct | Imports |
| --- | --- | --- |
| `display` | `DisplayCalls` | all 41 calls, named as the header names them |
| `sound` | `SoundCalls` | all 8 calls |
| `interface` | `InterfaceCalls` | all 12 calls; `StartMatch` is `[linear] -> int` and `GraphicsRuntimeTooOld` is `[] -> int` |
| `commands` | `CommandCalls` | `Send`, `[linear, int] -> void` |
| `music` | `MusicCalls` | all 9 calls; `TrackCount` and `Playing` are `[] -> int`, `SetCategory` is `[int, int] -> void`, `PlayTrack` and `SetMusicVolume` are `[int] -> void`, `StartNarration` is `[linear] -> void`, and `StopMusic`, `PauseMusic` and `ResumeMusic` are `[] -> void` |
| `files` | `FilesSeam` | 13 calls, below |

**The `files` calls.** The module reads game data and never writes a file, so it imports the read half of `FilesSeam`, by name and with the
header's signature, and nothing else of it:

| Import | Signature (kinds) | What the module uses it for |
| --- | --- | --- |
| `OpenRead` | `[linear] -> handle` | opens a game file, loose or in an archive; the handle is the host's (section 8.1) |
| `Close` | `[handle] -> int` | closes it |
| `Seek`, `Tell` | `[handle, int] -> int`, `[handle] -> int` | the read position |
| `Read` | `[handle, linear, int] -> int` | reads into a buffer of the module's memory |
| `Length` | `[handle] -> int` | the size of an open file |
| `LengthByName` | `[linear] -> int` | the size of a named file, or 0 |
| `ReadAt` | `[linear, linear, int, int] -> linear` | reads part of a named file into a buffer of the module's memory, and returns that buffer or 0 |
| `MatchWildcard` | `[linear, linear] -> int` | a name against a `*` and `?` pattern |
| `FindFirst`, `FindNext`, `FindClose` | `[linear, linear, int, int] -> int`, `[int, linear] -> int`, `[int] -> int` | a search of a directory, for the lists of maps, saved games and campaigns |
| `CountDirectoryEntries` | `[linear, int] -> int` | the entries matching a path |

Every other call of `FilesSeam` is not allowed: the calls that write, create, rename or remove a file (`Create`, `OpenAppend`, `Write`,
`WriteBuffer`, `Remove`, `Rename`) and the banks of the account files; the calls that hand back a buffer the host allocated
(`Load`, `LoadOpenFile`: a host buffer is not an address of the module's memory) and a list in the engine's own types
(`ListDirectory`, `FindFilesRecursive`: a `FileNameList`); the archive calls (`IsInArchive`, `AddArchive`, `CloseArchive`,
`DropMissingArchives`, `ResolveShadowedFiles`, the compression calls); and the drive and directory calls (`ChangeDrive`,
`ChangeDirectory`, `GetCurrentDriveLetter`, `GetDriveDirectory`, `MakeDirectoryPath`, `SaveStartDirectory`, `GetStartDirectory`). A simulation module that reads data in its load lists the `files` calls it makes in its entry: `LengthByName` and `ReadAt` to read a named file whole, and `FindFirst`, `FindNext` and `FindClose` to list a directory. The find record below, in the module's own memory, tells an entry of an archive from one on the disk, which is how weapons' load follows 3.1c (it reads a weapon file only from an archive, or from the directory only when the game uses no archive); `IsInArchive`, which takes an open file, is not a call a simulation module needs. Each
import does what the engine's call of the same name does (`interfaces/files.h`), and the host refuses, as an import error, an address
outside the module's memory (section 7.2).

It has no `services` import of the sim (no `Emit`, no allocation in the block, no random draw of the game's streams, no sim
event recorder), no import of another subsystem's slots, no `publishes` table, and none of the loader's data words: `data`
is empty, since it has no access to the state block. The host has no native default to fall back on in a re-implementation, and the
repository builds no module of this entry (the native presentation is behind no seam), so the entry carries `blocked` with that reason
(the kit's manifest has `true`) and, unlike the blocked entries of the simulation (whose budgets are provisional, measured from the clean-room module the game runs, and not judged by the oracle gate, 11.3), no `fuel_budget` and no `size_budget` yet: the tools that build and run the manifest's modules skip it,
and `check-module FILE.wasm --name presentation` judges a module's window, table range, imports, exports, kinds, canonical NaNs and metering surface
against the entry as it does for any entry, and not its size. A budget for a frame is set when a gate records what a frame burns.
It has no sim seam and no outbox in the glue tables of `tools/wasm_glue.py`: no `SCHED_` outbox, no timing run and no thunk of a slot.

**How the host loads it.** The host loads the module under the `presentation` entry of the game manifest, by the steps of section
5.1, step 4, with one check more, the import check below.

- **The manifest.** No call and no scenario names one. The in-repo game reads the `modules.json` beside its exe, which must be the
  manifest its build was made from (section 15, the recordings route), and a core carries the kit's `wasm/modules.json` in itself,
  the one manifest of every module it hosts, the presentation module included (`docs/core-gate.md`, "host", the presentation
  vectors). The load reads the entry's `data_base`, `table_base`, `majors`, `exports` and `slots`, the manifest's `signatures`
  (section 10) and its `view` region, which must hold a `PlayerView` or the run ends at start-up. The entry's `blocked` keeps it out
  of the tools that build and run the simulation's modules, not out of this load. The top-level `layout` and the entry's (section
  4.3) are read by the reference's checks and not by its loader, and no vector or run gives a manifest of another layout version, so
  whether a core checks the `layout` of the manifest it carries is its own choice.
- **The order.** The first of these that applies refuses the module: the interface majors (section 10.2), the compile, the float
  operations (section 3.3), the import check, the instantiation (an import of a type
  other than the host's, a memory or table import whose limits do not fit, or a trap in the start function), the exports (`Load`,
  `Frame` and `Shutdown` as function exports of the entry's kinds, class `export`), and last `__fuel_set` and `__fuel_get`, which
  the host needs to meter a frame. These are the steps of section 5.2 in the order `docs/core-gate.md`, "loader and fuel", gives
  them, with the import check between the float operations and the instantiation: no import is linked and no code of the module
  has run when it refuses one.
- **The import check.** Each import is `env.memory` as a memory, `env.__indirect_function_table` as a table, or a function that the
  table of the six groups above lists, by group and name. Any other import is refused: a name of another group (`services`, `env`,
  a group whose name starts with `wasi`, another module's interface) or one its group does not list, and a listed name imported as
  a global, a table or a memory. The check reads the group, the name and what is imported (a function, a global, a table or a
  memory), never a function's signature: a listed call imported with another signature (`commands` `Send` as `[int] -> void`)
  passes it and is refused by the instantiation, as an import whose type differs from the host's (section 5.2).
- **Every call, or some.** The host defines all 84 calls of the six groups before it loads the module, and a module imports any of
  them and leaves the others out: a module that imports one call loads, as the core gate's presentation fixtures do, which import
  `commands` `Send` alone (`docs/core-gate.md`, "host"). `check-module FILE.wasm --name presentation` is stricter, as for every
  entry: it reports each call of the entry's `imports` that the module does not import (section 9.1). No gate runs it on a
  presentation module, so its report is the build's, not a refusal.
- **A refusal.** Each refusal of the load is a start-up error (section 13): the run ends before the module's `Load`, with the
  loader's text naming the module, and a test-mode run exits with status 2. The presentation gate answers a module that the import
  check refuses with `refused` and `load: the module has an import the interface does not list`, which names nothing of the
  module's (`docs/presentation-interface.md`, section 4; `docs/presentation-gate.md`, "Submitting a module"). A call that the start
  function makes and the host refuses is answered with that call's line, as in a frame. Every other refusal of the load, a listed
  call of another signature and a trap in the start function among them, has no line of the host's list: each run of a scenario
  fails with `the game exited with code 2`, and with no scenario run to its end the answer is an `error` with the reason `no-run`.
  In the core
  gate a `presentation` call that the load refuses ends with an error of the loader classes naming `presentation`, and the class
  that fits an import outside the list is `instantiate`, an import the host did not define (section 5.2), after `nan_unwrapped` in
  the order. No vector of the `host` group gives a module that its load refuses, so the class, the message and the place of such a
  refusal are judged by no vector, and a core's are its own, but for the float check, which stays before any import is linked
  (section 3.3). In a `CORE play` run the core loads the module it carries, and a
  refusal is a run that exits with status 2, which the gate counts `failed` for its scenario.

**The find record.** `FindFirst` and `FindNext` fill the record at `fd`: 280 bytes, five 32-bit little-endian words and a name
field of 260 bytes. The host refuses, as an import error, an `fd` of 0 and one whose 280 bytes don't all lie in the module's
memory, whether or not there is an entry to put there.

| Offset | Bytes | Field | An entry on the disk | An entry of an archive |
| ---: | ---: | --- | --- | --- |
| 0 | 4 | attributes | the host's `HOST_ATTR_` bits for the entry (`interfaces/host.h`): a plain file may have none, and a directory has 0x10 among them | 0x01 for a file and 0x11 for a directory, with no other bit |
| 4 | 4 | creation time | 0 | 0 |
| 8 | 4 | last access time | 0 | 0 |
| 12 | 4 | last write time | the file system's, in seconds since 1970-01-01 UTC | 0 |
| 16 | 4 | size | the file's length in bytes, and 0 for a directory | the entry's own length in bytes once unpacked, and 0 for a directory |
| 20 | 260 | name | the entry's name without any directory, ended by a NUL byte, as the file system holds it | the same, as the archive stores it |

A call writes the name and its NUL, and the bytes of the name field after them keep what they held. A call that returns -1 writes
nothing in the record. A disk entry's write time, and its attribute bits other than read-only (0x01) and directory (0x10),
depend on the host's file system, and the files gate doesn't compare them (`docs/files-gate.md`, "Known limits"): a disk
directory's attribute word need not be 0x10 alone. The name field holds a name of at most 259 bytes: an archive that stores a
longer one is outside this interface, since the search writes it past the record.

**What a search reads.** `path` names a directory and a pattern. A module passes a `path` of at most 255 bytes, and the host refuses a longer one (`FindFirst` and
`CountDirectoryEntries`). On the disk the search takes the host's listing of `path` (`host_dir_first` in `interfaces/host.h`), in the order
`docs/files-gate.md` gives ("The order of a disk listing"), with `.` and `..` where the pattern matches them.

In an archive `path` is split at its last `\`: what is before it names the directory (the archive's root when there is no `\`),
and what follows is matched against the names as `MatchWildcard` does, a pattern of `*.*` being read as `*`. Only `\` separates
directory names, and a `/` is an ordinary character. Each name before the last `\` is looked up in turn among the stored entries,
without regard to case, and an empty name, `.` and `..` have no special meaning (so `\*` doesn't search the root). Where a
directory stores a name more than once, the last stored entry is taken: an earlier directory of that name isn't searched, and when
the last is a file, the archive doesn't hold the directory. An archive that doesn't hold the directory is passed over.

An archive's entries come in the order it stores them, every stored entry whose name matches, each with its own attributes and
size. A file entry that the mount sequence marked as hidden (`docs/files-gate.md`) is left out. In a later archive the mount marks
only the entry that the file's path leads to there (the last stored under each name), so an earlier duplicate in that archive stays
listed. A directory is never hidden: it comes once for each entry that stores it, in every source the search reads.

`state` and `recursive` select the sources. `recursive` is read as its low byte (a C `char`), and no search enters a
subdirectory, whatever its value.

| `state` | `recursive` | The search reads |
| --- | --- | --- |
| -1 | 0 | the disk alone: when nothing there matches, `FindFirst` returns -1 without reading an archive |
| -1 | not 0 | the disk, then every archive in search order, whether or not the disk had a match |
| `n`, 0 or more | 0 | one archive, the first at position `n` or later of the search order (counted from 0) that holds the directory: the search ends with it, even when none of its entries match. Never the disk |
| `n`, 0 or more | not 0 | every archive from position `n` of the search order to the last. Never the disk |

An `n` at or past the number of mounted archives finds nothing. A module passes no `state` below -1: the host doesn't check it,
and what such a search does is not defined.

**The search handle.** `FindFirst` returns -1 when its sources give no entry, and no search is then open: `FindNext` and
`FindClose` refuse -1, as an unknown handle, with an import error. Otherwise the record holds the first entry and the result is a
search handle from 1 to 16, a plain `int` and not a handle of section 8.1. `FindNext` fills the record with the next entry and
returns 0, or returns -1 when there is none. A search stays open until `FindClose`, which returns 0, or until the module's export
that opened it returns, when the host closes it. A `FindFirst` that finds an entry while 16 searches are open is an import error.
Once `FindNext` has returned -1 a module doesn't call it again on that search: after a search of the disk alone, a further call
goes on into the first archive that holds the directory.

**The memory it reads.** The `view` of a frame input is a `linear` address of a `PlayerView` that the host places in the manifest's `view`
region (section 2.1), outside the state block and outside every window, at the region's base, and the module reads it and never writes it, as it reads the `inputs` and `events`
arrays. The host places it there for each frame with or without a core, so the module's place for it never depends on `block_base`. The frame input itself and its arrays (`inputs`, `events`, `radar` and each snapshot's bytes, `poses`) are one after the other from the base of the scratch area, so a frame's input is at most the scratch area's 327680 bytes; the host ends a run whose frame does not fit. Like every record it is valid for the call alone. What the module keeps between frames is in its window and in the `presentation_memory` region of the manifest (section 2.1), 64 MiB that it allocates itself and that no other module and the host never touch,
and its fuel (section 11) is a budget for a frame, not for a tick.

**What the host does with a call.** A display, sound, interface or command call is judged and recorded as the display log, the
sound log, the UI log and the commands log record it (`docs/display-log.md`, `docs/sound-log.md`, `docs/ui-log.md`,
`docs/commands.md`, section 8); the host writes each log's text from the call's plain values, and stamps a UI log record
with the tick of the frame unless the call carries its own. `GraphicsRuntimeTooOld` is answered by the host (1 in the gate's host). The `music` calls write the sound log's `music_category`, `music_track`, `narration`, `music_stop`, `music_pause`, `music_resume` and `music_volume` records (`docs/sound-log.md`), with a sound's name rules for `StartNarration`; `TrackCount` is 16 (0 in a session that starts in a match) and `Playing` 0 in the gate's host, and the host refuses a category outside 0 to 4, a track outside 1 to `TrackCount` and a volume outside 0 to 64. `Pause`, `Console`, `StartMatch`, `LeaveMatch` and `Speed` are requests to the driver and the core; `StartMatch` reads a `PresentationMatch` of the module's memory (its names are `linear` addresses of strings) and the host writes the setup log (`docs/scenario-format.md`, section 3.6) from it. The frame input's `matchEvent` says what became of the match, and its `view` is null while no match is loaded. The host refuses a
command of a kind that is not a `PresentationCommandKind`, as an import error. A pointer that is outside the module's memory
traps as section 7.2 says.

**`Send`'s size rule.** The payload of `Send(event, size)` is the event struct of its kind, and the size is that struct's `sizeof`: the
payload struct the owning interface's header names for the kind (`AiSetSquad`, `LosRadarShareMap`, `OrdersCancel`, `OrdersQueueBuild`,
`OrdersGroupCommand` for both `ORDERS_GROUP_COMMAND` and `ORDERS_GROUP_BUILD`, `PlayersGiveUnit`, `PlayersSetStore`,
`PlayersSetWatching`, `PlayersTransfer`), or the interface's event header alone for a kind that has no payload struct (`PLAYERS_COMPACT_RANKS`,
`PLAYERS_LEAVE_GAME`, `UNITS_FORGET_ATTACKER`: `PlayersEventHeader`, `UnitsEventHeader`). The host refuses a size other than that
one, larger or smaller, as an import error, `the size is not the payload's size of its kind`, the text section 9.3 gives `Emit` for the
same refusal. It comes last: the host refuses first a pointer outside the module's memory, then an event that runs past it, then a kind that is not a
`PresentationCommandKind`. No hook runs for a kind, and no table in the entry lists the kinds: the enum of the header is the list.

## 18. The load

What a module that loads its own data does, when the core calls it, what it may use and what it must leave. The order of
the calls is `docs/schedule.md`, "The load"; what judges a load is in `docs/core-gate.md`. This section is the contract
of Milestone 2: where it says a later milestone revisits a point, nothing here depends on how it does.

### 18.1 The load slots

- **The slots of the load are the existing load-class slots,** the slots of a subsystem's own interface that
  `docs/schedule.md` lists as the 27 steps of the load of a match, with the start-up slot `orders.RegisterAllOrderTypes`.
  There is no slot of a module that loads all of it: a core calls a module at each of its steps, in the table's order,
  and no other order. Folding the steps into fewer slots is for a later milestone.
- **A slot is the module's when the module exports it** (section 6) and the engine's while the entry keeps it in
  `engine`.
- **The slots that read or write a saved game** (`LoadUnits`, `LoadUnit`, `LoadState` of weapons, `LoadPlayers`,
  `LoadConditions`, `LoadMappingData` and the others of their class) are not part of this contract. They stay engine
  slots; no scenario the core is judged on saves or loads a game. A load slot takes the branch of no saved game: it
  never reads `Game.pendingSaveStore` (`docs/schedule.md`, "The load").

### 18.2 The lifetimes

| Lifetime | When | What runs |
| --- | --- | --- |
| process | once, before the first match | `orders.RegisterAllOrderTypes`, inside its own load bracket (section 18.4). It draws nothing and publishes nothing |
| setup | before tick 1, outside any tick: before the first step and after the last | the setup slots of section 18.9 (the engine module plans their calls with `Next`, section 19): the mission's load, the player slots and the conditions before the steps, and the starting resources, the computer players' feature cells and the start units after them. Section 18.3 binds them as it binds a step, with one difference: the ones before the steps run from the menus and the match's setup, outside the load's bracket (section 18.4), whose reset at the match load would drop what they allocated, so a setup slot keeps what it keeps in the block (`SimAlloc`) and makes no `LoadAlloc` |
| match load | before tick 1, outside any tick | the 27 steps, then the start units, then the players phase on the load stream (`docs/schedule.md`). What a step publishes with `Emit` is delivered at once |
| reload | during play, between ticks | `UNITS_RELOAD_TYPE` in units' `Apply`, and `ai.LoadProfiles` after `AI_RELOAD_PROFILES` (section 18.6) |
| match end | after the last tick | the two frees of section 18.9, `map.FreeBuckets` and `players.FreeConditions`, which no trace row sees. The engine drops the state block and leaves the load region as it is until the next match's load begins, which resets it (section 18.4); a host that loads the engine module keeps the three load words of the block's header through the drop (section 19, "The block's head"); the other `Free` slots stay the engine's, since no trace row sees what they do |

### 18.3 What a load slot may use

- **The files service** (`files.h`, section 9.2), by name: the namespace of archives and loose files is the host's, and the
  host parses no format. Parsing, TDF included, is the module's own code.
- **The load stream** of the random generator: `GameRand` with the load stream (1). Only the load draws from it, in the
  order `docs/schedule.md`, "Draws from the load stream", gives.
- **Memory:** the block's allocator for working memory (`SimAlloc`, `SimAllocTagged`, `SimRealloc`, `SimFree`: a parser's
  heap, freed before the slot returns), and `LoadAlloc` for what the module keeps (section 18.4). The window and the
  stack are the manifest's (section 2.2) and bind a load slot as they bind any slot: a manifest whose window or stack is
  too small for a parser changes with the module that needs it, not here.
- **Other subsystems:** the interface imports the module's entry lists, of the subsystems whose step comes earlier (the
  last column of the table in `docs/schedule.md` says what each step reads of another), the block reads of
  `docs/schedule.md`, and `Emit`. A slot that another subsystem's entry keeps in `engine` is still an import of a load
  module's entry when its load recording shows the module's load slot calling it: los_radar's `LoadTntMap` calls
  `features.InitFeatureAnimPool`, `features.PlaceMissionFeatures`, `map.AllocateBuckets` and `features.StampFeatureMetal`
  at the places its recording shows (the three of features are slots of features' own entry, `map.AllocateBuckets` a setup slot of map's, section 18.9), and players' `InitPlayers` calls `ai.LoadProfiles`. The host answers each by running
  that subsystem's slot at that place (the slot of its module when the subsystem has one), so the order is a property of
  the module's calls.
- **Publishes:** a load slot publishes with `Emit` from its module's own outbox, and a kind it publishes is in the entry's
  `publishes` and has a row of `data/routes.csv` for the module's outbox. los_radar's `LoadTntMap` publishes
  WIND_METEORS_LIMITS (68, once) and FEATURES_PLACE (32, once for each feature the map places). The game publishes the same
  events from the engine's outbox, so a recording of the game holds the wind limits as `services.SchedPublish 0` and the
  features as `services.Emit`; a module's `Emit` of the same kind and bytes is judged equal to either, in a load slot only: a slot
  that is no load differs where the game called `SchedPublish 0` and the module called `Emit`. A load delivers each
  publish at once, so the order of delivery is the order of the calls. The host's delivery is the subscriber's handler at that
  point, so what the handler writes is judged as part of the load call: the handler of FEATURES_PLACE writes the feature
  numbers of the placed cells, and a module that follows this rule does not write them. A delivered cell's feature number,
  owner, flag bit 0, footprint and stamped metal come from the recording, so a replay does not judge a module's error in
  exactly those fields of a placed footprint (the scenario and match judging do); every other field of the cell is judged.
  **An entry with no outbox of its own** (mission, until step 7 of the engine move, #1873, gives the routes and
  inboxes to the engine module) publishes through the engine's routes, and only so: only in a setup slot (section 18.9),
  and only the kinds its `publishes` lists, WIND_METEORS_ENABLE (64), WIND_METEORS_DISABLE (65) and WIND_METEORS_PARAMS
  (66), which mission's load publishes from the mission file. The host delivers its `Emit` exactly as the game's
  `SchedPublish 0` of the same bytes (the `engine` rows of `data/routes.csv`), and an `Emit` of any other kind is refused
  as it is for every entry. The in-repo host checks the entry and the kind, not which slot is running.
- **Fuel:** a load slot burns from the load window of section 11.3, one window for all the calls before tick 1, under the
  entry's `fuel_budget`.
- **The services a load cannot call:** a service that is silent in a load and that the replayer does not run there
  (`load_quiet` without `load_run` in `data/replay_schema.json`: `BuildDataPath`, `TdfFile_*`, `TdfRecord_*` and the
  like) is a fault when a load slot calls it, except for the files of the next item. A module reads any other TDF file itself, with `files.LengthByName` and
  `files.ReadAt` or the search calls, and parses it. A load module's entry lists such a service only when a recording of
  one of its slots outside the load shows it called (features' and weapons' GAF services, los_radar's `GetGafFrame`).
- **The files read through the TDF services,** in a setup slot of mission or players (section 18.9) and nowhere else; they
  are the exceptions to the rule above:
  1. The mission file that mission's load passes to `players.RegisterConditions`, which reads the conditions of the mission
     from it as 3.1c does. `RegisterConditions` reads only the record its caller selected in the file its caller passes,
     with `TdfRecord_GetFieldInt` and `TdfRecord_GetFieldString`, and calls no other TDF service; the call shares the handle
     table of the mission call that passes the file (section 8.1), so that record's handle is valid in it. Mission's load makes
     that file with `TdfFile_Construct`, `TdfFile_LoadFile` and `TdfFile_Destruct`.
  2. The campaign file the engine keeps (`Mission.list`, section 8.1, "A file the engine keeps"): mission's `LoadCampaign`
     loads it with `TdfFile_LoadFile`, and `LoadCampaign`, `SelectMission` and `LoadMissionByName` read its mission records
     with `TdfFile_SelectRecord` and `TdfRecord_GetFieldString`, so that the engine's own mission slots read it after the call.
  3. The file that the caller of mission's `SelectSchema` parsed (section 8.1, "A file the caller parsed"): `SelectSchema`
     walks its records with `TdfFile_SelectRecord` and `TdfFile_SelectRecordAt` and reads their keys with
     `TdfRecord_GetFieldString`.

  Mission's load parses every other file it reads itself; no other setup or load slot reads a file through the TDF services.
- **The data language directory:** 3.1c reads some data files from `gamedata-<language>` first and then from `gamedata`
  (`BuildDataPath`). No import gives a module the player's language and no recording uses a language directory, so the
  language directory is outside the contract: a module reads the files of `gamedata` and the other fixed directories only.
  A language setting is Milestone 3 work.
- **Not:** the slots of a tick (`Apply` of an event, an update pass), a clock, or any file function but the files
  service. A trap, out of fuel or `FatalError` in a load slot ends the game before the match (section 13).

### 18.4 The load region and `LoadAlloc`

- **One region.** The load region is the `load_data` region of section 2.1: outside the block, the synchronisation hash and
  saved games, and derived from the files. It starts with the class word table, which the host writes before the first
  slot runs; `LoadAlloc` allocates after it.
- **What goes where.** What a trace row walks lives in the block at the kit's layout: the unit and weapon definitions
  with their damage tables, the move classes, the mission record, the map's cells and the features, which the `tick` row
  of tick 1 hashes (`docs/trace-format.md`, sections 8.18 to 8.20). What no trace row walks lives in the load region:
  models, frame tables, compiled scripts, name strings and sight masks. A module never moves a definition into the region.
- **The game reads an allocation too.** What a module allocates with `LoadAlloc` is load data wherever the game takes load data: a model, a frame table or a GAF file that a field or an
  argument names by an address of the allocation is read by the game, with every pointer inside it a linear address of the region, (a module writes an allocation completely before it first passes an address inside it to the game, in a field or an import argument, and never writes it after that;
  what the game reads of a later write is not defined and no recording judges it; the seal of section 18.5 also forbids any write after the load). The game never frees an allocation (there is no free, below), and
  an address that is neither one of the module's own nor a copy the host made is the load data error of section 13.
- **`LoadAlloc(size)`** returns zeroed, 8-byte-aligned bytes of the region from a bump pointer. There is no free: the host frees every allocation of a match when the next match's load begins (the reset below). It is
  legal only inside a load slot (the match load) or a reload (section 18.6); at any other time it ends the game with
  `load_data: LoadAlloc outside a load`. A region that cannot hold the size ends the game with `load_data: the region is
  full` (section 13).
- **The reset between matches.** A process that plays more than one match does not keep the last match's allocations. The
  host takes a **mark** when the process-start load ends (after `orders.RegisterAllOrderTypes`'s bracket, section 18.2): the
  end of the used part of the region, which holds the class word table, what that load allocated and the host's copies it
  made. The load of each match begins by returning the bump pointer to the mark, dropping every allocation and every
  host copy past it (in a recording, the first `-` or 0 call after a call at a tick of 1 or more starts it,
  `docs/replay-format.md`, "Lines"), and seals again when it ends (section 18.5), so the same load allocates the same
  addresses in each match, zeroed again. A reload (section 18.6) never resets: it allocates after what the match holds. A region that the
  match's allocations fill ends the game with `load_data: the region is full`, as before; what an earlier match left does not
  count against it.
- **What a load is.** The host counts the load as a depth: the match load, from its first slot to the end of the players
  phase on the load stream, is one bracket, and each reload (section 18.6) is another, and a bracket inside a bracket
  adds to the depth. A call the host makes into a module while the depth is above 0 is a call in a load, and at depth 0
  it is not. A recording marks a call of the match load by its tick, `-` or 0, since the load runs before tick 1
  (`docs/replay-format.md`, "Lines"); a call at a tick above 0 is outside a load in a recording, and a recording does not
  mark a reload.
- **Addresses are absolute and stay put.** A pointer inside the region, and a block field that holds a region address,
  is a linear address (section 7.1), not an offset. It stays valid because the manifest fixes the region's base and a
  module allocates in the load's fixed order, so every run over the same files gives the same addresses (a reload
  changes them from then on). A module keeps a region address only in a block field that the layouts of section 7.1 name
  for it, or inside the region itself. A later milestone revisits this together with the layout of models (section 18.7).
- **The size of the region** is the manifest's `load_data`, 64 MiB in the game manifest. It holds an eager load of every
  unit type, which the host's own copies, made when a field first points at a file, never needed to; the first module
  specs state the sizes they need, and the manifest changes with them.

### 18.5 The seal

A WebAssembly memory has no read-only pages, so nothing traps a write to the region. The host seals it instead.

- **The seal** is a hash of the class word table and the used part of the region: the host hashes the table and each copy
  it makes when it writes them, and hashes the bytes `LoadAlloc` returned when the outermost bracket of section 18.4 ends,
  which is when the match load ends (after the players phase of the load) and again whenever a reload ends, so that an
  allocation made in a reload is covered from then on. Until the bracket ends a module may write the bytes it allocated;
  it never writes the table or a copy.
- **The check:** in a test-mode run the host hashes the same bytes after each tick and ends the game on a difference,
  with `load_data: the load data changed at tick <tick>` (section 13). A live run does not check.
- **What the seal leaves out:** the picture and sequence words of a textured face of a model (section 7.1), which the
  game rewrites once a tick. They stay with the model's owner, outside the seal; which bytes they are is settled with the
  module that owns the models.

### 18.6 Reload

The load data changes during play in two cases, and in no other.

- **`UNITS_RELOAD_TYPE`** (the event of `interfaces/units.h`). The owner applies it whole, inside its own `Apply`: it
  kills the units of the type, reads the unit's definition again from its file, and loads the type's other data again
  (the compiled script, through the module that owns scripts' data; the model is kept). Where the data of the type lives
  in another module (the corpse feature types the definition names, `features.FindOrLoadFeatureType`), it calls that
  module's load slot synchronously, as a slot call made while an import runs (section 9.3). One `Apply` is atomic: no
  query sees a type half loaded.
- **`AI_RELOAD_PROFILES`.** Ai's `Apply` resets the unit tables of the active computer players, and the core then calls
  `ai.LoadProfiles` between the same two ticks, as the console does.

A reload is one bracket of the load (section 18.4), opened before the owner's `Apply` of `UNITS_RELOAD_TYPE` and before `ai.LoadProfiles` and closed when the call returns. While it is open `LoadAlloc` is legal; the old copy of what it replaces stays in the region until the next match's load begins (a reload
frees nothing), so the number of reloads in a match is bounded by the region. When the outermost call returns, the host seals
again (section 18.5), and takes the baseline hash of each module's statics again at the first hash after it (section 12). A reload reads files during play: a host that cannot read a file at that moment does not run the
`reload` command.

### 18.7 Shared data

- **One owner loads each kind of file.** A module that reads data it did not load reads it through the address a block
  field holds (section 7.1): units owns unit types' models, features its feature types' models and frame tables,
  los_radar the sight masks, weapons the frame tables of its explosions and effects.
- **Data that two modules read has the kit's layout** (the tables of section 7.1: 3.1c's loaded copy, node offsets
  included, because a recording names a model's node by its offset). **Data that one module reads has that module's own
  layout** and no published table. Models keep 3.1c's layout and absolute pointers in this milestone; a later milestone
  revisits both together, and the frame tables' layout with them.
- **Script data.** Scripts loads the compiled script of a unit type and keeps it in a layout of its own, and `SetCob` and
  `CreatePlayerObjectState` take the unit type in place of the script table; units asks scripts to load a type's script
  from its per-type loop, where 3.1c loads it, so the order of the load does not change (`scripts.LoadScript`, scripts
  4.0). The type's `UnitDef.data` holds the address of what scripts kept, which only scripts reads, and units tests it
  for null. Scripts computes the checksum of the script's file itself, from the bytes it reads through the files service
  (section 18.3), and stores it in the unit's script (`CobScript.checksum`); no table of the compiled script is published.
- **A word a module writes in a `code` field** (`WeaponDef.fire`, `OrderEntry.notify`) is the number of the entry in the
  field's code table plus 1, and 0 for none. The engine holds a function's address there, which a module has none of;
  the replayer reads the word as the number and judges it as the entry the recording names (`docs/replay-format.md`,
  "Code pointers"), and writes the same number into a field it restores for a module.
- **A module's own load is judged by what it leaves.** A module that loads into a layout of its own (scripts' scripts,
  weapons' frame and damage tables) is replayed with its own load slots: the replayer runs `scripts.LoadScript` for each
  script file of a recording, restores `UnitDef.data` to what the module wrote, and judges a pointer into a table the
  module built by which fields share it, never by an ordinal, an address or the bytes (`docs/replay-format.md`, "A
  module's own load"). A module that loads a file or builds a table lists `LoadAlloc` and, to read a file, the `files`
  calls in its `imports` (section 9.1).
- **Map tile data is not shared.** `los_radar.LoadTntMap` also builds the map's tile map, tile set, radar picture and draw
  lists, which presentation's view reads and no recording judges. They are not part of los_radar's contract; a presentation
  that needs them reads them from the map file itself.

### 18.8 How a load is judged

`docs/core-gate.md`, "The scenario mode" and "What judges a load", states it. In short: a core that plays a match is
judged by its traces (the tick-1 row hashes what the load leaves in the block), and a module by a recorded load of its
subsystem: the block it writes, its imports in order, its `Emit` payloads, its draws and its results, never the
region's bytes and never `LoadAlloc`'s addresses; a recording of the calls after the load is replayed against the
module's own load (section 18.7, `docs/replay-format.md`, "A module's own load"). The imports of a load slot that run another
subsystem's slot (section 18.3) are judged as any import is, in order, by their arguments: a module that leaves one out
differs at the missing import, as `features.StampFeatureMetal` does in a fixture (`tools/ci_replays.sh`). The `host` group's vectors judge `LoadAlloc`'s legal window, its size
refusals, the reset between matches and the seal on fixture modules (`docs/core-gate.md`, "host").

**Which kit a module is judged at.** A module is judged at the kit tag its repository pins (`interfaces-v*`, with the
`reference-traces-v*` tag paired with it, `docs/reference-traces.md`). From the first tag that carries a module's own
load (the manifest entries of the parts with load slots, which list their load-slot exports, `LoadAlloc` and, to read a
file, the `files` calls) an entry that lists load-slot exports refuses a module that has none, naming the missing export.
A module whose own load is not written yet is not changed to fit: it stays pinned at the last tag before that, where
it is judged `equal` today, and moves its pin to the first tag that carries its load when its own load part lands.
The rule is a pin, not a code path of `check-module`: a module is judged against one kit, a check that
accepted a module without its load exports would judge a different contract at the same tag.

### 18.9 The setup slots

The setup slots are the slots of a module's own interface that change a match and run outside the 27 steps: before the
first step, after the last, or inside the module's own `Apply` for an event of the console. They are exports of their
modules (#1966). Before that, the entries kept them in `engine`. A host calls the module's export for each, and runs
the native default only for an entry whose module it does not load. No recording holds a call of one: the schema marks
each `record: false` with a `setup`, `match end`, `inside units' Apply` or console reason. So each is judged by the
traces of the scenarios that reach it (`docs/core-gate.md`, "What judges a load"). Tick 1 hashes what the setup leaves
in the block, and a console scenario hashes, from its tick on, what the slot changes. The scenarios counted below are
the stored ones that enter the slot, and a scenario of the gate's tier is named where one reaches the slot.

| Slot | When | Judged by |
| --- | --- | --- |
| `mission.SetMissionType` | setup: makes an empty mission of a game type | tick 1 of every scenario (the mission record) |
| `mission.LoadCampaign` | setup: loads a campaign and its first mission | tick 1 of the campaign scenarios (`mission-build-unit` and the other `mission-*` of the tier) |
| `mission.LoadMissionByName` | setup: loads a map's mission | tick 1 of every scenario that is not a campaign's |
| `mission.SelectMission` | setup: loads a mission of the campaign | `frontend-endmission`, the next mission's briefing (the menus start it), and the mission load it shares with `LoadCampaign` |
| `mission.SelectSchema` | setup: reads the schema of a mission file | tick 1 of every scenario (the schema's settings in the mission record) |
| `mission.RefreshMapList` | setup: builds the list of maps the setup picks from | tick 1 of every scenario, through the map the setup takes from the list |
| `mission.SetMissionUnitPosition` | setup, after the steps: places a start unit of the mission | the campaign scenarios (the start units) |
| `players.SetupPlayerSlot` | setup: fills a player slot | tick 1 of every scenario (the player records) |
| `players.InitPlayerResources` | setup, after the steps: the starting metal and energy | tick 1 of every scenario |
| `players.RebuildAIFeatureCells` | setup, after the steps: the computer players' feature cells | tick 1 of every scenario |
| `players.NewConditions`, `players.RegisterConditions` | setup: the mission's load builds the conditions object and reads the conditions of the mission file (section 18.3) | tick 1, and the victory and defeat of the campaign scenarios, `conditions-dark-side` and `allied-victory` |
| `players.DeleteConditions` | setup: the mission's load frees the last mission's conditions | nothing a trace row sees: a trap or a refusal ends the run, and a second match in one run (`frontend-endgame`) shows a bad free at its load |
| `players.FreeConditions` | match end: frees the condition objects when the mission is freed | as `DeleteConditions` |
| `ai.LoadProfiles` | setup, inside `players.InitPlayers` (step 25), and a reload after `AI_RELOAD_PROFILES` (section 18.6) | tick 1 of every scenario (the computer players' weights and limits), and `console-sight` from tick 110 |
| `ai.ParseDownloadableAiWeightScripts`, `ai.ReparseAiWeightScriptsIfLimitNotSticky` | inside `ai.LoadProfiles` | as `ai.LoadProfiles` |
| `units.UnitTypeSetAddTypeOrCategory` | setup: a name lookup that `ai.LoadProfiles` and the console make | as `ai.LoadProfiles` |
| `units.RefreshUnitInfo` | setup: builds the unit type table that `units.LoadUnitTypes` starts from, which every match needs; the engine's setup calls it through `Next` (#1973) | tick 1 of every scenario (the unit type table) |
| `units.FindMissionUnit` | setup: units calls it while it places the units of a mission | the campaign scenarios |
| `units.ReloadUnitType`, `units.KillUnitsOfType` | inside units' `Apply` of `UNITS_RELOAD_TYPE` (section 18.6) | `console-units` from tick 140 |
| `units.KillAllUnits` | inside units' `Apply` of `UNITS_KILL_ALL` | `console-units` from tick 170 |
| `map.AllocateBuckets` | setup, inside `los_radar.LoadTntMap` (step 6) | tick 1 of every scenario (the buckets), the import line of los_radar's load recording, and the core gate's `map_setup` group (the records, the allocations and the frees on made maps, `docs/core-gate.md`, "map_setup") |
| `map.FreeBuckets` | match end: frees the buckets when the map is unloaded | the slot alone, by the `map_setup` group. No run judges that the core calls it at the match end: the engine drops the state block next, and no trace row or log sees what it frees (`endgame-army`, `frontend-endgame` and `ui-dialogs` of the tier reach the match end) |
| `pathfinding.SetSearchScale` | a console command: the scale of PATHFINDING_SET_SEARCH | `console-units` from tick 100 (its scale is the default one), and the made scenarios `search_scale_*` (`docs/core-gate.md`, "Made scenarios"), whose scales change the searches that follow the refresh at tick 150 |

The header calls `pathfinding.SetSearchScale` optional, for a native implementation that has none. A module exports it,
since `console-units` reaches it and the scale changes the searches that follow.

**The imports they add.** An entry lists what its setup slots call, as it lists what its other slots call:

- ai: `files.LengthByName` and `files.ReadAt`, which read the AI script and the weight scripts into a `SimAlloc` buffer
  freed before the slot returns, and `units.UnitTypeSetAddTypeOrCategory`.
- players: `ai.RebuildFeatureCells`, `SimFree`, and `TdfRecord_GetFieldInt` and `TdfRecord_GetFieldString` for
  `RegisterConditions` alone (section 18.3).
- units: `mission.CountMissionUnits` and `mission.GetMissionUnit`.
- map: nothing new.
- mission: the files calls (`LengthByName`, `ReadAt`, and `FindFirst`, `FindNext` and `FindClose` for the map list), the
  the `TdfFile_*` calls (`TdfFile_Construct`, `TdfFile_Destruct`, `TdfFile_LoadFile`, `TdfFile_SelectRecord` and
  `TdfFile_SelectRecordAt`) and `TdfRecord_GetFieldString` for the three files of section 18.3, the three conditions slots of players,
  `wind_meteors.LoadMeteorDefaults`, `SimAlloc`, `SimFree`, `FatalError`, and `Emit` of the three wind kinds of section
  18.3. It makes no `LoadAlloc` (section 18.2).

**What stays in `engine`.** Three slots stay, though they are of the same kind:

- `ai.ResetAIPlayers` and `players.LoadDefaultAIScript` have no caller. `Apply` of `AI_RELOAD_PROFILES` and then
  `ai.LoadProfiles` do the first one's work, and the second one runs `ai.LoadProfiles` and nothing else.
- `mission.AdvanceMission` moves a campaign on after a won mission, and no scenario reaches it. `frontend-endmission`
  wins a campaign mission and opens the next briefing through `SelectMission`.
**The table.** Units' entry has 34 exports, two more than `table_slots`, so its last two exports have no table entry
(section 2.3). The host calls them by their export names, as it calls every slot.

**Which kit a module is judged at.** An entry that lists setup exports refuses a module that does not export them, so
the rule of section 18.8 applies. A module pinned at the last tag before #1966 stays there until its setup part lands. A units module pinned before `units.RefreshUnitInfo` became an export (units 7.3) stays at its tag, and moves its pin when it exports the slot.

## 19. The engine module

The engine module implements no subsystem and plays no part of the tick of its own. It answers, for the other modules, the
engine services whose state is in the block: the random words, the allocators (the load allocator included), the sim event
queue and its radar arena, and the `network` group, which a lockstep engine answers with a stub; the world views
`econworld` and `pathworld`, but for three calls (section 9.2, "A world view answered by a module"); and the text and frame
parsers, `BuildDataPath` and the TDF and GAF services (section 9.3, "The parsers in the engine module"). The host answers the
other services itself (section 9.3, "Who answers a service"): `FatalError`, the bank services (`HapiBank_*`),
`GetCobChecksum`, `GetSlotDpid`, `FindSlotByDpid`, `SchedPassDeliver` and `Emit`.

**The entry.** It is named `engine` and its `interface` is `engine` (`interfaces/engine.h`, `ENGINE_VERSION_MAJOR` 1). It is
the first entry of the manifest, `data_base` 0x28000 and `table_base` 16: the window and range just below wind_meteors', so no
other entry, the scratch area or `table_size` moved for it. Its `exports` are the 73 slots of `EngineEntries` in the header's
order (`ENGINE_VERSION_MINOR` 5). The first 32 fill its table range, and the 41 slots after them get no table entry (section 2.3):

- `GameRand`, `RandomInt`, `SimAlloc`, `SimFree`, `SimRealloc`, `LoadAlloc`, `RecordSimEvent` and `SimCaptureAlloc`, each with
  the kinds of the service it answers (section 9.3);
- the 22 calls of `NetworkSeam` (`interfaces/network.h`), in that header's order, each with the kinds of the `network` import
  it answers (`signatures.network` of the manifest);
- `LoadBegin` and `LoadEnd`, `[int] -> void`, which only the host calls (below);
- the world view calls it answers, each with the kinds of the import it answers: `econworld`'s 14 in `economy.h`'s order
  (every call of `EconomyWorldView` but `Emit`), then the 12 of `pathworld` that `econworld` does not have, in
  `pathfinding.h`'s order (every call of `PathWorldView` but `Tick`, `FirstUnit`, `LastUnit`, `NextUnit`, `BeginSearch`
  and `EndSearch`). `Tick`, `FirstUnit`, `LastUnit` and `NextUnit` are calls of both world views, with the same kinds and
  the same behaviour in both headers, so each is one slot, which answers both groups' import of its name, as `SimAlloc`
  answers `SimAllocTagged` too (section 9.3). A later major of either header that changes one of the four splits its slot
  into one for each group, so the sharing is never silent;
- the 13 parser slots, in `services.h`'s order: `BuildDataPath`, `TdfFile_Construct`, `TdfFile_Destruct`,
  `TdfFile_LoadFile`, `TdfFile_SelectRecord`, `TdfRecord_GetFieldInt`, `TdfRecord_GetFieldDouble`,
  `TdfRecord_GetFieldString`, `GetGafFrame`, `InitGafSequence`, `StepGafSequence`, `GetGafSequenceFrame` and `TdfFile_SelectRecordAt`, each with the
  kinds of the service it answers, but that the first argument of the three `TdfRecord_*` slots is `linear` where the
  import's is `handle`: the host turns the handle into the record's address (section 9.3, "The parsers in the engine
  module");
- `Setup`, `[linear, int, int] -> int`, and `Next`, `[linear, int] -> int`, the last two slots, which only the host calls ("Setup" and "Next", below).

Its `data` is `g_game`, `g_simGlobals` and `g_blockBase` (section 8.2): it builds no data path. Its `majors` name `engine` and
`engine_host`, a group of its imports, whose major is the header's, `files`, the other group of its imports, with that
header's major, and `econworld` and `pathworld`, the world views it answers, each with its header's major, so a host refuses an engine module built against another major of either
(section 10.2). It has no `publishes`, no `engine` key (section 4.2: that
key names the slots another entry leaves to the host's native engine) and, like every blocked entry, no judged budgets: it
carries none until a module of it is measured (section 11.3).

**What it imports.** The calls of `EngineHostCalls`, as the group `engine_host`, and `LengthByName` and `ReadAt` of the
`files` group (`interfaces/files.h`), with which `TdfFile_LoadFile` reads a file, and nothing else besides `env.memory` and
`env.__indirect_function_table`: no `services`, no other `files` call, no clock, no random source and no network. The two
`files` calls are those of section 9.1, under the same checks and with the same answers as for any module.

| Import | Signature (kinds) | What the host does |
| --- | --- | --- |
| `Fail` | `[linear, int] -> void` | ends the run with the message, the bytes at the address of the length given (no NUL), once the call has unwound; the call does not return to the module (below) |
| `Log` | `[linear, int] -> void` | writes the message, given the same way, as a diagnostic line; it changes nothing of the run |
| `TestMode` | `[] -> int` | returns 1 in a test-mode run and 0 in a live run; the answer is the same for the whole run, and the call changes nothing, so the module may make it whenever it needs the mode |

**How the others reach it.** A host that loads the engine module loads it first, since every other module imports from it, and
defines each import of section 9.3, "Who answers a service", that the module answers as a call of the slot named there, and
each world view import it answers (section 9.2) as a call of its slot of the same name. The importing modules do not change:
the names and kinds are those of sections 9.2 and 9.3, and `services`, `network`, `econworld` and `pathworld` keep their majors.
The host's own checks of an import's arguments (section 7.2) come before its call of the slot, as for any import. The call is a
slot call made while an import runs, under every rule of section 9.3: it nests, it burns from the engine module's own fuel
counter, and it counts towards the cap of module calls on the stack.

**What each slot does.** A service's slot does what section 9.3 states for the service, malformed arguments included. A
world view slot does what the world view's header states for the call it answers (`interfaces/economy.h`,
`interfaces/pathfinding.h`), from the block, and writes nothing but what its arguments point to. A
network slot does what the network call does outside a net game (`interfaces/network.h`): it sends nothing and writes nothing,
and `SendScriptCall` and `SendScriptCallByName` return 0. `RecordSimEvent` and `SimCaptureAlloc` take the mode from `TestMode`
and do what section 9.3 states in either: a full queue or arena ends a test-mode run (`docs/sim-events.md`, "Overflow"),
and in a live run `RecordSimEvent` drops the event and `SimCaptureAlloc` returns 0 and writes nothing, each counting it in the
dropped count of the queue or the arena. There is no other difference between the modes. In a test-mode run the module ends the
run with `Fail` and the message `The sim event queue is full.` for a full queue and `The sim radar arena is full.` for a full
arena (each with its full stop, and nothing after it), which the host ends as `FatalError` does (section 13), so a host
recognises either by its text. A block with no queue or no arena ("The queue and the arena", below) ends a test-mode run
the same way at the first `RecordSimEvent` or `SimCaptureAlloc` that needs it, with `The sim event queue does not exist.` or
`The sim radar arena does not exist.`, and in a live run the call returns at once, records and counts nothing, and
`SimCaptureAlloc` returns 0 and writes nothing. The size `SimCaptureAlloc` is given is in the contract from 0 to 2097152,
the arena's bytes: the slot rounds it up to a multiple of 8, and it fits when the arena's `used` plus that is at most
2097152. A larger size is outside the contract: no module and no vector passes one.

**Its refusals.** The module makes every refusal of its services through `Fail`, with the text section 13 gives for it, and the
host ends the run as section 13 says for that text: one that starts `import ` while the host answers an import is that import's
refusal, a trap of the calling module (`<module> trapped at tick <tick>: import <name>: ...`); one that starts `load_data: ` is
a load data error, and one that starts `sim block: ` the end of the sim block; any other, and any `Fail` in a call the host makes
itself, ends the run as `FatalError` does. So a run ends at the same call with the same text whichever answers the service, and
the core gate's `host` vectors judge either.

**The load bracket.** The host calls `LoadBegin(kind)` where section 18.4 opens a bracket of the load and `LoadEnd(kind)` where it
closes one, with the same kind, an `EngineLoadKind`: 0 the process-start load, 1 a match load, 2 a reload. The module counts the
brackets as the depth of section 18.4, refuses `LoadAlloc` at depth 0 with `load_data: LoadAlloc outside a load`, and keeps the
region's fill mark: when the outermost bracket of the process-start load closes, the fill mark becomes the mark, and when the
outermost bracket of a match load opens after that, the fill mark returns to the mark (section 18.4, "The reset between
matches"). A match load that opens with no process-start load closed before it leaves the fill mark as it is, as the in-repo
engine does: what the region holds stays, and the load allocates after it. The mark is 0 until the process-start load closes
and above 0 from then on, since the class word table lies below it, so a mark of 0 tells the module that no process-start
load has closed. The class word table and the host's copies take their bytes from the same fill mark: the host allocates
them by calling the module's `LoadAlloc` slot itself, inside a bracket (a reload bracket that it opens for a copy when none
is open), and it opens the process-start bracket before it writes the class word table, so the table is the first
allocation, at the region's base. The seal stays the host's (section 18.5), which sees every `LoadAlloc` it answers.

**Setup.** `Setup(scenario, len, seat)` reads a scenario text, checks it and keeps its match keys. The host calls it once for the scenario file of a run, and again for each match that the menus start later in the same run (on a text of that match's keys, which the host writes, with the local player of the menu's record of the match as `seat`), each time after the engine module is loaded and before any bracket of that match's load opens, and calls no other slot of it for the scenario. A call begins afresh: the match keys and the plan's progress of an earlier call are forgotten, and the next `Next` call hands out the plan of that text from its first batch. A call that writes neither seat field (see "The seat") leaves the two fields as an earlier call left them.

- **The text.** The host copies the `len` bytes of the scenario file, with no NUL, to the base of the scratch area (section 2.1) and passes that address as `scenario`. The module reads the text through that address alone, and it never keeps the address. A `len` above the scratch area's 327680 bytes is outside the contract of every scenario of the kit: the module ends the run with `Fail` and the message `Setup: the scenario is larger than the scratch area.` (with its full stop and nothing after it) and does not return.
- **What it checks.** The whole file, as `docs/scenario-format.md`, section 1 and the sections it points to state: every line of the match keys and of the script keys (`order`, `spawn`, `console`, `input`, `record`, `roundtrip`, `save` and `load`), and the checks across lines. It refuses the file as the reference's test-mode run does before its first tick, and not for an error that only the match shows (an unknown map, a selector that names no live unit at its tick). A scenario with `frontend 1` is accepted when its lines pass: its match comes from the menus, and the module sets up nothing from it.
- **What it keeps.** Only the match keys (`docs/scenario-format.md`, sections 3.1 to 3.4 and 3.7), in the block, where the module keeps them for the later slots. The script lines are checked and dropped: the host's scenario code reads them itself until the module runs the script.
- **The result.** `Setup` returns 0 for an accepted file and 2 for a refused one, as a test-mode run's exit status does. For a refusal it also writes a 32-bit little-endian word at the first word of the scratch area: the number of the line the refusal names, counted from 1 with blank and comment lines included, or 0 for an error the whole file decides. The word overwrites the first bytes of the text, so the module has read the text by then, and it writes nothing else to the scratch area. It writes the word for a refusal alone. The wording of the refusal is the module's own and nothing judges it.
- **The seat.** `seat` is -1 or a slot from 0 to 7. -1 is the scenario's `local_player` key, and without that key the lowest-numbered slot that a `player<N>.*` key names, whose controller is human and that is not remote, or 0 when there is none. A slot from 0 to 7 overrides it. Any other value is outside the contract. For an accepted file that sets up the match itself (`frontend 0` or no `frontend` line, and no `load` line) `Setup` writes the seat to the `localPlayer` and `playerIndex` fields of `Game` (the data word `g_game`), and the host's own writes of them stop. For any other accepted file, and for a refusal, it writes neither field.
- **What else it does.** Nothing: it draws no random number, allocates nothing, and calls no import other than `Fail` and `Log`. It changes the block only as above and in the match keys it keeps.

No recording holds a call of `Setup`, and the game's own engine runs the same checks natively. The core gate's `engine_setup` group judges the result and the line (`docs/core-gate.md`, "engine_setup").

**Next.** `Next(out, cap)` hands the host the plan of the setup and the load of a match that `Setup` accepted: the slot calls of the other modules (and of the engine module's own world view) that the host makes, in order, with the arguments the module gives. The module decides the order and the arguments from the match keys `Setup` kept; the host only makes the calls.

- **When.** The host calls `Next` after `Setup` returned 0, until it returns 0, and never otherwise. For an accepted file that does not set up the match itself (`frontend 1`, or a `load` line) the first call returns 0: the match comes from the core's menus or the saved game, as today. `Next` draws no random number, calls no import other than `Fail` and `Log`, and changes the block only to keep how far the plan has gone.
- **The buffer.** `out` is `cap` bytes at the base of the scratch area (section 2.1), which the module has finished reading the scenario from. `cap` is at least 44 and at most 327680. Every word is 32-bit little-endian. Word 0 of `out` is the **result word**: the host writes into it, before each call but the first of a load, the result of the last record of the batch before (the slot's integer result, or 0 for a slot that returns nothing), and the module reads it before it writes anything. The word is 0 before the first call.
- **The batch.** The module writes records from byte 4 on, each 10 words (40 bytes), and returns how many. It ends a batch at a call whose result a later call takes (`units.GetMovementLimits`, the `MoveClass` calls, the `RegionSize` calls, `mission.LoadMissionByName`); the result word carries the result of the batch's last record only. A batch holds at most (`cap` - 4) / 40 records. It returns 0 when the load is done, with nothing written.
- **A record.** Word 0 is the entry (its position in the manifest's `modules`, the engine's being 0) and word 1 the slot (its position in that entry's `exports`). Word 2 holds the flags: bit 0 asks the host to call `LoadBegin` before the call, bit 1 to call `LoadEnd` after it, and bits 4 to 5 are the `EngineLoadKind` of the bracket (section 18.4), 1 for the match load, which opens before `features.LoadFeatureFileList` and closes after `players.UpdatePlayersOnStream`. `LoadBegin`, `LoadEnd` and the host's own `LoadAlloc` for the class word table are host calls and never records. Word 3 holds the argument count in bits 0 to 3 (at most 6) and, from bit 4, two bits of kind for each argument in order: 0 `int`, a plain word; 1 `block offset`, an offset from the block's base that the host turns into the address (section 7.1); 2 `load offset`, an offset from the load region's base likewise; 3 is refused. Words 4 to 9 are the arguments, each unused word 0. A slot's own arguments that no kind covers are not in the record, and the host supplies them: the world view of `economy.Init`.
- **What a record may call.** Only the slots of the table below, with the kinds it gives, which are the setup slots of section 18.9 and the 27 steps of `docs/schedule.md`, "The load", and the calls that sit between them. A block offset names a record or a text the module wrote in the block (a region it took with its own `SimAlloc`, a record of one call, the text of a name that `Setup` kept); the slot reads it, or writes it for an output argument (`units.GetMovementLimits`).

| Slot | Arguments (kind) | Result |
| --- | --- | --- |
| `units.RefreshUnitInfo`, `features.LoadFeatureFileList`, `units.InitUnitCategories`, `features.NopAfterFeatureEnum`, `weapons.AllocWeaponArray`, `weapons.LoadWeaponTypes`, `los_radar.LoadTntMap`, `units.LoadUnitTypes`, `units.LoadDownloadMenus`, `units.AllocateUnitMemory`, `features.ResolveFeatureLinks`, `features.FreeFeatureFileList`, `wind_meteors.InitMeteors`, `los_radar.InitRadar`, `players.InitPlayers`, `weapons.InitExplosions`, `players.InitPlayerResources`, `players.RebuildAIFeatureCells` | none | none |
| `mission.SetMissionType` | the game type (`int`) | none |
| `mission.LoadCampaign` | the campaign name, NUL-terminated (`block offset`) | none |
| `mission.LoadMissionByName` | the map or mission name, NUL-terminated (`block offset`) | 1 loaded, 0 not |
| `units.GetMovementLimits` | the output records, room for 32 (`block offset`), 32 (`int`) | the class count |
| `map.BuildAllPassMaps` | the records of the call before (`block offset`), the class count (`int`) | none |
| `wind_meteors.Apply` | the event, a `WIND_METEORS_RESET` header (`block offset`), its size 4 (`int`) | none |
| `wind_meteors.UpdateWind` | the random stream, 1 (`int`) | none |
| `players.UpdatePlayersOnStream` | the random stream, 1 (`int`) | none |
| `engine.MoveClass` | the class number (`int`) | 0 when the class has no movement class, else not 0 |
| `pathfinding.RegionSize`, `economy.RegionSize`, `players.RegionSize`, `los_radar.RegionSize` | the map info record of the slot (`block offset`) | the region's size in bytes |
| `economy.Init` | the map info (`block offset`), the region (`block offset`), its size (`int`) | none |
| `los_radar.Init`, `players.Init`, `pathfinding.Init` | the map info (`block offset`), the region (`block offset`), its size (`int`) | none |

- **Its refusals.** The host ends the run as `FatalError` does (section 13) with these texts, each with its full stop: `Next: called before Setup returned 0.`; `Next: called after the load is done.`; `Next: the batch is past cap.` (a count above (`cap` - 4) / 40, or below 0); `Next: unknown entry <E>.` and `Next: unknown slot <S> of entry <E>.` (numbers in decimal); `Next: <entry>.<slot> is not a slot of the plan.` for a slot outside the table, which is any slot of another lifetime (section 18.2: a tick slot, a match end slot, a reload slot); `Next: argument <K> of <entry>.<slot> is not a <kind>.` for a kind the table does not give (`<kind>` is `int`, `block offset` or `load offset`), a kind of 3, or an argument count other than the slot's; `Next: a block offset is past the block.` and `Next: a load offset is past the load region.` for an offset the block or the region does not hold; and `Next: the bracket of the record is not the match load's.` for a bracket kind other than 1 or a `LoadEnd` with no `LoadBegin` before it.
- **What judges it.** The core gate's `engine_setup` group judges the plan: the sequence of the records, by the slot calls the reference makes and the arguments it gives each, normalised as `docs/core-gate.md`, "engine_setup", says. No recording holds a call of `Next`.

**What no vector judges.** The core gate's `host` vectors judge every world view answer that a module of the reference reads
(`docs/core-gate.md`, "host", the table of what judges each answer). No vector judges one slot and one field, and a
module of this entry answers them as the header states. `MoveClass` has one reader, the
HPA* pathfinder demo (the scenario key `pathfinder` set to `hpa`, `docs/scenario-format.md`, #930), which the
`tests/pathfinding/hpa-*` scenarios run and no vector judges; 3.1c's pathfinder never calls it. `LineOfSight` and `TerrainPass` have the same one
reader, and the `path_los` and `path_terrain` vectors judge them (`docs/core-gate.md`, "host"). The engine itself calls
`MoveClass` for each class number from 0 to 31 at every match load, to count the classes for `PathMapInfo.moveClassCount`,
and only the HPA* demo reads that count. `UnitState` fills `PathUnitState.player`, and 3.1c's pathfinder never reads it.
The call cap of a world view call (above, "How the others reach it") is judged by the `nest` vectors, and this entry's counter at load (section 11.1) by `engine_fuel_at_load` (`docs/core-gate.md`, "host"). Three things stay outside every vector, for reasons that page gives: `SharingEnabled` in a live game, the unset world view of `pathworld`, and the debug byte beside the sea level.

**What it keeps.** Section 12 holds for it without an exception: everything it keeps from one call to the next is in the block,
which a capture carries. That is the random words, the allocator's free list, the sim event queue and its radar arena, and the
depth of the load brackets, the fill mark and the mark, the **load words**. The block's head and the queue and the arena,
below, say where each sits; where in the block the module keeps the rest (its allocator's records) is its own.

**The block's head.** The first 64 bytes of the block come before its first allocation, and no trace row walks them. Each
entry is a 32-bit little-endian unsigned word at a block offset, counted from the block's base (the data word `g_blockBase`):

| Offset | Word | Written by | Unit and rule |
| --- | --- | --- | --- |
| 0x00 to 0x0c | the allocator's | the module | its own: no host and no other module reads them (the in-repo engine keeps its allocator's bookkeeping there) |
| 0x10 | main stream | the host seeds it, `GameRand` steps it | the state word of the main random stream (`RAND_STREAM_MAIN`): the word a trace hashes as `rng.crtHoldrand` and the `main` word of the core gate's `rand` group (`docs/core-gate.md`); seeding a stream makes its word the seed |
| 0x14 | load stream | the host seeds it, `GameRand` steps it | the state word of the load stream (`RAND_STREAM_LOAD`), the `load` word of the `rand` group |
| 0x18 | block size | the host | the block's size in bytes ("The block size", below); the module reads it and never writes it |
| 0x1c | search steps | the host | the search steps per tick of the block header, the scenario key `search_steps` of `docs/scenario-format.md`; the module reads it only to answer `pathworld.SearchStepLimit`, which returns the word, and never writes it |
| 0x20 | depth | the module | the count of open brackets of the load (above) |
| 0x24 | fill mark | the module | the bytes of the load region in use, as an offset from the region's base |
| 0x28 | mark | the module | the fill mark a match load returns to, as an offset from the region's base; 0 until the process-start load closes (above) |
| 0x2c | queue | the host | the block offset of the sim event queue, 0 while the block has none; the module reads it and never writes it ("The queue and the arena", below) |
| 0x30 | arena | the host | the block offset of the radar arena, 0 while the block has none; the module reads it and never writes it |
| 0x34 to 0x3c | none | nobody | 0 |

The module never seeds or resets a stream word: `GameRand` is the only slot that writes one. A host that loads the engine
module writes each stream word into a new block before the first call that draws from that stream (in a new block of the
in-repo engine each holds 1 until it is seeded). The in-repo engine leaves the five words at 0x20 to 0x30 0: it keeps the
load words and where the queue and the arena are outside the block. The load words outlive a match, as the load region's
bytes do: when the match ends and the engine drops the block (section 18.2), a host that loads the engine module keeps the
three words as they are, and the next match's block starts with them. The host writes the other words it owns into each new
block, and the module's own words start at 0 there, as the rest of a new block does. No other module reads the head. Every
pathfinding recording answers `pathworld.SearchStepLimit` with 0, since no scenario sets `search_steps`; the core gate's
`path_search_steps` (`docs/core-gate.md`, "host") judges a word above 0, which a replay's fifth argument sets.

**The block size.** The host writes the word at 0x18 once in each block, before its first call of a slot of the module in
that block: the match's block size in bytes, a multiple of 65536 from `block_size` to `block_max` of the manifest (the
scenario key `block_bytes` of `docs/scenario-format.md`, or what the loaded modules need when it is 0). The block never grows
after that: the module reads the word, never writes it, and allocates only below it, and a size it cannot hold there is the
end of the sim block of section 13, whose message gives this word as its size. (The in-repo engine starts each block at
`block_size` and grows it once during the match load, before the subsystems' regions are allocated, to the match's size; a
host that loads the engine module writes the match's size at once instead, so the module never sees the block grow.)

**The queue and the arena.** The host allocates both in each block through the module's `SimAlloc` slot, as it allocates any
record of the block, and writes their block offsets into the head's words at 0x2c and 0x30 before the first call that can
record an event or take a snapshot; the module reads the two words and never writes them. (The in-repo engine allocates the simulation globals
record, the queue and the arena in that order, one after the other, the first time it needs any of them.) While a word is 0,
the block has none, and the slot that needs it does what "What each slot does" above says.

- **The queue** is 131088 bytes, laid out as `docs/sim-events.md`, "The queue", gives: `head`, `tail`, `dropped` and
  `reserved` at offsets 0, 4, 8 and 12, then the ring of 4096 records of 32 bytes from offset 16 (`docs/sim-events.md`, "The
  record"). `head` and `tail` count records (record number n is at ring index n modulo 4096) and `dropped` counts events.
  The module writes records, `tail` and `dropped`, never `head` or `reserved`. The host drains it by handing over the records
  from `head` on and adding 1 to `head` for each, until `head` equals `tail` (`docs/sim-events.md`, "Draining"); it does not
  change `tail` or `dropped` there. At the start of each match it sets `head`, `tail` and `dropped` to 0
  (`docs/sim-events.md`, "Empty at the start and end").
- **The arena** is 2097168 bytes: a header of four words, then the 2097152 bytes the snapshots take. The word at offset 0 is
  `used`, the bytes handed out since the arena was last emptied, a multiple of 8; the word at offset 4 is `dropped`, the
  snapshots refused in a live run since then; the words at 8 and 12 are the module's own, which no host reads (the in-repo
  engine keeps there the largest `used` so far, and 0). An offset `SimCaptureAlloc` writes counts from the first byte after
  the header. The module writes the header and the snapshot bytes. The host empties the arena by setting `used` and
  `dropped` to 0, and nothing else, at every drain once it has handed over the last pending record, and at the start of each
  match (`docs/sim-events.md`, "Radar events").

**The in-repo game.** The repository builds no engine module, and the game never loads one, even from an `engine.wasm` beside
the exe (`cmake -DBT_CLEANROOM_MODULES` copies none, section 5.1): its own engine answers every service and every world view
import, so no trace or gate of the game changes with the entry. A module of it is judged by a core that embeds it (`docs/core-gate.md`), and
`uv run tools/wasm_modules.py check-module FILE.wasm --name engine` judges its window, table range, imports, exports, kinds, canonical
NaNs (section 3.3) and metering surface against the entry, as for any entry, and not its size.
