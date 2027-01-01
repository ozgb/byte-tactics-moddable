# Checking a new engine against the reference traces

The git tag `reference-traces-v139` is the fixed target for anyone writing a new
engine. Check your engine's game state against it, or take the deterministic
code as a base. This page names the current tag: **`reference-traces-v139`**.

## What the tag holds

- The source: 3.1c's game logic, and the conformity harness that writes traces
  (compiled into the test-mode build).
- The trace format: `bt-trace 10` (the digest files are `bt-digest 10`; the tags up to v46 are `bt-trace 9` or older, see the list below). The
  format is in `docs/trace-format.md`, the scenario format in `docs/scenario-format.md`, the hashed fields in
  `data/trace_schema.json`, and the coverage decisions in
  `data/trace_coverage.csv`.
- The scenario list: `reference/scenarios/`, 178 scenarios, each with its own
  seeds and tick count.
- The digests: `reference/traces/<scenario>.txt`, one 64-bit digest and one 64-bit end-of-tick state per tick
  for each scenario, and with the next free reference-traces tag after the merge also the hash of that tick's `view` row.
- The views: `reference/views/<scenario>/<tick>.bin`, with the next free reference-traces tag after the merge, the player view
  of each tick of a scenario's `frames` line (`docs/view.md`, "The recorded view").

Check the tag out to get all four:

```sh
git checkout reference-traces-v139
```

A tag is never moved. Read this page at the tag you target.

## What a check needs besides the source

The game data is not in the repo. The digests were made with one install (a
GOG copy of Total Annihilation with the Byte Tactics archives), and a different
install can give different traces. Check yours with `sha256sum`. The hashes of
the game data files are below; the game also reads the other small files of the
install (`TotalA.exe` is replaced by the exe under test).

| File | sha256 |
| --- | --- |
| totala1.hpi | c3890a78e627e6e334f671f65ec418cd40d15ad2ad4110e931bb3dfced0814c3 |
| totala2.hpi | 043e321169f73157812ec8e65b5fae29898ae3f41e527bc419801d18cf0cbe63 |
| totala3.hpi | 98de3dd9307c9324b9afdcbadc90ed3247f31a1bf9e0e63a0366f1f2b2e31128 |
| totala4.hpi | 8c0ffa68ca8a0ff0a6e0eda98d232a9876cb0551f151a7c43415df0153e27810 |
| worlds.hpi | 71e7afc84239fb6753e02d3c79c6e9a8d4ad0071ae995756e84870934026962e |
| tactics1.hpi | 89db2522cfc50c34e1ceecd61e44dfd4e29655d38daca5c59f71168893427229 |
| tactics2.hpi | 9559aa40ee823b927fa8cba217426e10159d2f200e39558aa1a69824f5eb80dd |
| tactics3.hpi | 076fa8de92e5cabe4cb5905ed736591a703d2f2cda157c44abdbfcb6eec120b5 |
| tactics4.hpi | d850baeb2eb29dc2a3f736c780fe8726bf93fc1dd901c654dd769940199708f9 |
| tactics5.hpi | 0ca2653775308bc23058f09b7dccd6f057b630b1398c6f3ad6f96a78173c2bd0 |
| tactics6.hpi | 3328e6c13bd5e45005db7f418c9efa42fb95d566935f1ed72152f017a41b91a2 |
| tactics7.hpi | ed343078a7a294710f9dc4ccb6914c48ae40d430c48201270e809fe14e04287e |
| tactics8.hpi | 7420f0adf9a0f67c3851e0ba4a35a3334b313048f063ec67a2832779af75a35e |
| btdata.ccx | bc72cf10922f78965e9d95a01acbe4393ab3c7f22ebdbf119f356225ee05ef59 |
| btmaps.ccx | 896b2db7be849a9fdab9f87aac6bd89f67adce6083c0a13c8e0233a92faaecc9 |
| ccdata.ccx | 981cf35f05979e800468e9e7b480e474ee626e7b5d1c721103bc69a66ee0aed8 |
| ccmaps.ccx | 43b0029b3943edb290487d055e2b3c6df12f7d02ebf33ab5f2dda6fb33ccc70e |
| ccmiss.ccx | b51a881f9e333ea1a65a091d8a55eca7711755929e040e26a1c70a567c5407ec |
| rev31.gp3 | fa0da77b8fb4400ce606995703dec42eeab5b05d04ca8c0e43be324f04ce0441 |
| AFark.ufo | 8a713a677e02ec2850507e91d556b69d0159732281ba4afa381362e20845c3ee |
| AFlea.ufo | 3504018b73524c381b00fc46f0e3162130597f3baf07b2e7d584534f08021fec |
| AScarab.ufo | cd7a362f1a8705fbebb6ae609c377b1768b6fb09a22192f453348515c8931068 |
| Cometctr.ufo | b7055488519dc028acafa09d71cdf767c0bc1ba8faf21e0aa637408403619123 |
| Cormabm.ufo | 44dd8d03089fccbf1b5ca4004e3d4160e1f10c2dadc247ed01aeef1d2909b61a |
| CorNecro.ufo | 8492c9372f89243b48956bde26b69018edb47d00923bbf74f2c0c33d430229ed |
| corplas.ufo | fd470a472796c0f8f807d0bc5fb1b312c94751337f0af02d6880a0a1bffe7ba8 |
| Evadrivd.ufo | 4c825aff22668f7f7e55438be27b8fdff1d09ab6f53619974d82493bda5a274a |
| Example.ufo | 013d1309d9983da40480baccaa76574e423a9fa3d1b3c609dcf7369b9f71e0f3 |
| floggen.ufo | 0e88714622e3bd45f1d1747c81f84ba72f7e3a0c5d476a150f15535f9a3bc978 |
| Mndsmars.ufo | 69be3671a251f0b2c9940e502226c220c389cf49f7ae8bef788f31eae9e10704 |

## Test-mode rules a matching engine must follow

The digests were made in test mode, with these rules. An engine that breaks
one can diverge without a logic bug.

- New heap allocations are zero (the game's `-memset=0` switch). The reference
  never plays a scenario with uninitialised heap memory.
- Memory grown by `realloc` is zero from the old size up to the new size
  (the whole block when the old block is null). Shrinking fills nothing.
- Some fields that 3.1c leaves unset are skipped from the hash, because their
  value is whatever the memory held. Do not trace them,
  and do not rely on them. The list at this tag is:
  - `PathOrder.followOffset` when the order's flags have bit 0x80 set (the
    constructor for these orders never writes it, and nothing reads it then).
  - `AiSearchGoal` flags bit 2 (the constructor never sets it; only the net
    state serialiser writes it, and the reader runs after that, in net games
    only).
  - `Mission.startMetal` and `startEnergy` for players 3 to 10 (slots 2 to 9),
    unless the mission is a campaign mission (`Mission.type` is 1). Only
    the mission loader writes them, and only slots 0 and 1; the only reader is
    the player resource set-up, which reads them only for game type 1.

  The evidence that nothing reads them is on the Order, PathOrder, AiSearchGoal
  and Mission rows of `data/trace_coverage.csv`.
- `pos` in the scout timer's handler is a stack local that 3.1c reads
  before it writes it, and the digests keep the result. Test mode zeroed it;
  the source now zeroes it itself, so the digests are the same in every mode.
- The two angle halves that the piece-angle read takes at piece index -1 lie
  before the piece block, where 3.1c reads the allocator's chunk header, and
  the digests keep the result. Test mode left them as they were; the source
  now counts them as 0 for any `index < 0`, so a unit carried at piece -1 has
  its carrier's pitch and heading, and the digests are the same in every mode.
  Bank still adds the first record's `a` word, which is inside the block.
- `PlayerAI.hasSpecial` is zero until the first unit list refresh, because the
  constructor never sets it. The search for a cell near features can read it in the tick that
  first assigns the squads, before that tick's refresh, so it is hashed from
  tick 1.

## Comparing an engine against the digests

Your engine writes a `trace.txt` in the same format as the reference (see
`docs/trace-format.md`: header, then one hash row per phase, a `world` row and a `tick` row
each tick) for a scenario in `reference/scenarios/`. Reduce it to digests and
compare it with the stored file:

```sh
uv run tools/tracedigest.py trace.txt --commit <sha> --scenario reference/scenarios/skirmish2.txt > mine.txt
diff mine.txt reference/traces/skirmish2.txt
```

The digest file starts with a header (`bt-digest 10`, trace format, commit,
scenario, seeds, `fpu_control_word`), then one `<tick> <digest> <state> <view>` line per
tick. Your header must agree with the stored one except for `commit` and `fpu_control_word`, which names the recording machine's x87 control word. The
first differing tick is where your engine first diverges.

`digest` folds every row of the tick, so it also judges the order of the phases inside it. `state` is the `tick` row alone,
the state at the end of the tick (`docs/trace-format.md`, section 6), and `view` is the `view` row alone, the hash of the
player view of that tick (`docs/view.md`, "The recorded view"), which the digest also covers. An engine that keeps the end-of-tick state but
does its work inside a tick in another order is equal on `state` and differs on `digest`; `tools/reference.py --check
--end-of-tick` judges `state` only.

A digest names only the tick. To find the phase and field, build the
reference from the tag (or the `reference` branch) and diff full traces and
dumps with `tools/tracediff.py`:

```sh
export WINEARCH=win64
git checkout reference-traces-v82
uv run tools/reference.py HEAD                                # build build/reference/HEAD/TotalA.exe
uv run tools/tracediff.py --traces ref/trace.txt mine/trace.txt   # first tick and phase that differ
uv run tools/tracediff.py --dumps ref/dump.txt mine/dump.txt --at <tick> <phase>
```

`ref/trace.txt` and `ref/dump.txt` come from a test-mode run of the reference exe on the scenario with
`-testdump <tick>` (this repository's play-test, which is not part of the kit, makes it; see
`docs/scenario-format.md`, section 2, and `docs/trace-format.md`, section 10). The report names the
tick, the phase and the first differing field.

If your engine is a build of this source that runs under Wine, one command does
all of it:

```sh
uv run tools/reference.py --check --exe path/to/TotalA.exe --game-dir <install>
```

It plays every scenario, compares the digests with `reference/traces/`, and on
the first difference prints the `tracediff` report. Add `--tier` to play only the
gate tier (`reference/README.md`, "Gate tier"). `--game-dir` names the install; the
default is Steam's.

## A loaded game's trace

`load-midgame` starts from the save that `save-midgame` makes in the same run of the suite (the save is
made each run and never committed), and from the options table the saver writes beside it
(`savegame\harness.opt`, see docs/scenario-format.md, section 5). Its trace starts at tick 901 and
ends at 1800.

It does not match the uninterrupted game (`save-midgame`, the same as `skirmish2`) from the saved tick on:
every row from tick 901 differs, all 8100 of them (900 ticks, 9 rows each in format 9, 10 now). Do not compare the two. Compare a
loaded game with the digests of `load-midgame`.

- At tick 901, phase `units` (the first row), the first differing field is the Park-Miller state of the
  `rng` record, then `rng.crtHoldrand`: the save does not hold the random streams, and the load reseeds them. 854 fields differ in
  that dump.
- The players table still differs at tick 901, in these fields:
  - `name` and `fullName` of slots 0 and 1: both hold the same string in the two games (`Arm` and `Core`); the
    bytes after its terminating zero differ (the saving game's slot holds the rest of the default name, `Player N
    First`, and the loaded game's holds zeros).
  - `energyIncome`, `energyUsage`, `metalIncome`, `energyCapacity` and `metalCapacity` of slots 0 and 1, zero in
    the loaded game.
  - Slots 2 and 3: `active` is 1 in the loaded game and 0 in the saving game, and `id`, `index`, `startPos`,
    `rank`, `name`, `fullName`, `energy` and `metal` differ with it.
  - Slots 4 to 9: `id`, `name`, `fullName`, `energy` and `metal` differ, and `alliance` and `alliedBy` of
    slots 4 to 9 do too (the saving game's slots hold the default names, 1000 metal and energy, alliance 5 and `id` -1, the loaded game's hold zeros).
  - The AI state of slots 0 and 1 (`squadManager` cursor and timers, `squads`, `ai.vec_65`, `ai.vec_8d`).
- Outside the players table, the same dump differs in the pathfinder's cells, pool and heap, the wind
  fields, `game.scanIndex`, `hoverBobPhase` of three units, and the `created`, `subFlags` and goal fields of a
  few units.

`active` of slots 0 and 1 and the slots' sides, colours and teams no longer differ: with the options table filled,
the skirmish set-up that applies the options table to the players sets the two players as it does in a skirmish.

What the code shows about the players fields (the player loader and saver):

- The player loader reads energy, metal, the totals, the storage bonuses, kills, losses, the timers, `Logo` and
  `Side`. It does not read `name`, `fullName`, the incomes, the usage or the capacities.
- The per-tick economy update sets the capacities to zero and recomputes them every tick, so
  they differ only until the first economy update.
- The match loader takes the game's `playerCount` as the larger of its current
  value and the highest slot of the options table with kind 1 or 2 plus one. The loaded run's `playerCount` is not set by
  the save or the harness; the settings loader sets it to the setting
  `NumSkirmishPlayers`, or to 4 when there is none. The skirmish set-up then runs the player slot set-up for every slot below that count, kind 0 included, and that sets `active` to 1. This
  is what the trace shows for slots 2 and 3 (the options table's kind is 0 for them).
- This page does not say which phase of a later tick those fields first agree with the uninterrupted game:
  the dumps read here are those of tick 901.

## Later versions

A tag is never moved. A later change to the trace format, the scenario list or
the digests that should become a target gets a new tag (`reference-traces-v54`
and so on), and this page is updated to name it. The current tag is
`reference-traces-v139`. The oracle kit (`tools/oraclekit.py export`) takes the `interfaces-v*` tag on the commit it is
exported from and pairs it with the highest `reference-traces-v*` tag merged into that commit, so the two need not be on
the same commit: the kits at `interfaces-v55` and `interfaces-v56` pair with `reference-traces-v51`, and the kit at
`interfaces-v57`, on the commit of `reference-traces-v52`, pairs with it, the kits at `interfaces-v58` to
`interfaces-v63` pair with `reference-traces-v53`, the kits at `interfaces-v64` and `interfaces-v65` pair with
`reference-traces-v54`, and the kit at `interfaces-v66`, on the commit of `reference-traces-v55`, pairs with it, as do the kits at `interfaces-v67` and
`interfaces-v68`, the kit at `interfaces-v69`, on the commit of `reference-traces-v56`, pairs with it, as does the kit at `interfaces-v70`,
and the kit at `interfaces-v71`, on the commit of `reference-traces-v57`, pairs with it, as do the kits at `interfaces-v72` and
`interfaces-v73`, and the kits from `interfaces-v74` to `interfaces-v87`, on the commit of `reference-traces-v58`, pair with it. The kits from `interfaces-v88` to `interfaces-v89`, on the commit of `reference-traces-v59`, pair with it, the kits from `interfaces-v90` to `interfaces-v92`, on the commit of `reference-traces-v60`, pair with it, the kits from `interfaces-v93` to `interfaces-v96`, on the commit of `reference-traces-v61`, pair with it, the kits from `interfaces-v97` to `interfaces-v98`, on the commit of `reference-traces-v62`, pair with it, the kits from `interfaces-v99` to `interfaces-v101`, on the commit of `reference-traces-v63`, pair with it, and the kit `interfaces-v102`, on the commit of `reference-traces-v64`, pairs with it, the kits from `interfaces-v103` to `interfaces-v113`, on the commit of `reference-traces-v65`, pair with it, the kits from `interfaces-v114` to `interfaces-v116`, on the commit of `reference-traces-v66`, pair with it, the kits from `interfaces-v117` to `interfaces-v118`, on the commit of `reference-traces-v67`, pair with it, the kits from `interfaces-v119` to `interfaces-v127` pair with `reference-traces-v68`, the kits from `interfaces-v128` to `interfaces-v129` with `reference-traces-v69`, the kits from `interfaces-v130` to `interfaces-v135` with `reference-traces-v70`, the kits from `interfaces-v136` to `interfaces-v138` with `reference-traces-v71`, the kit `interfaces-v139` with `reference-traces-v72`, the kit `interfaces-v140` with `reference-traces-v73`, the kits from the next `interfaces` tag after v140 to `interfaces-v143` with `reference-traces-v74`, the kits from `interfaces-v144` to `interfaces-v145` with `reference-traces-v75`, the kits from `interfaces-v146` to `interfaces-v149` with `reference-traces-v76`, the kits from `interfaces-v150` to `interfaces-v151` with `reference-traces-v77`, the kits from `interfaces-v152` to `interfaces-v153` with `reference-traces-v78`, the kit `interfaces-v154`, on the commit of `reference-traces-v79`, pairs with it, the kit `interfaces-v155`, on the commit of `reference-traces-v80`, pairs with it, the kits from the next `interfaces` tag after v155 to `interfaces-v157`, on the commit of `reference-traces-v81`, pair with it, the kits `interfaces-v158`, on the commit of `reference-traces-v82`, and `interfaces-v159` pair with `reference-traces-v82`,
the kits from `interfaces-v160` (on the commit of `reference-traces-v83`) to `interfaces-v165` pair with it,
the kits `interfaces-v166` (on the commit of `reference-traces-v84`) and `interfaces-v167` pair with it,
the kits `interfaces-v168` and `interfaces-v169` pair with `reference-traces-v85`,
the kits `interfaces-v170` and `interfaces-v171` pair with `reference-traces-v86`,
the kits `interfaces-v172`, on the commit of `reference-traces-v87`, and `interfaces-v173` pair with it,
the kit `interfaces-v174`, on the commit of `reference-traces-v88`, pairs with it,
the kits from the next `interfaces` tag after v174 to `interfaces-v176` pair with `reference-traces-v89`,
the kit `interfaces-v177`, on the commit of `reference-traces-v90`, pairs with it,
the kit `interfaces-v178` pairs with `reference-traces-v90`,
the kit `interfaces-v179` pairs with `reference-traces-v90`,
the kit `interfaces-v180`, on the commit of `reference-traces-v91`, pairs with it,
the kit `interfaces-v181`, on the commit of `reference-traces-v92`, pairs with it,
the kit `interfaces-v182`, on the commit of `reference-traces-v93`, pairs with it,
the kit `interfaces-v183`, on the commit of `reference-traces-v94`, pairs with it,
the kits `interfaces-v184` and `interfaces-v185`, on the commits of `reference-traces-v95` and after it, pair with it,
the kit `interfaces-v186`, on the commit of `reference-traces-v96`, pairs with it,
the kit `interfaces-v187`, after the commit of `reference-traces-v97`, pairs with it,
the kit `interfaces-v188`, on the commit of `reference-traces-v98`, pairs with it,
the kits `interfaces-v189` to `interfaces-v191`, after the commit of `reference-traces-v98`, pair with it,
the kit `interfaces-v192`, on the commit of `reference-traces-v99`, pairs with it,
the kit `interfaces-v193`, on the commit of `reference-traces-v100`, pairs with it,
the kits `interfaces-v194` and `interfaces-v195`, after the commit of `reference-traces-v100`, pair with it,
the kits from the next `interfaces` tag after v195 to `interfaces-v198` pair with `reference-traces-v101`,
the kits from the next `interfaces` tag after v198 to `interfaces-v201` pair with `reference-traces-v102`,
the kits from the next `interfaces` tag after v201 to `interfaces-v202` pair with `reference-traces-v103`,
the kits from the next `interfaces` tag after v202 to `interfaces-v203` pair with `reference-traces-v104`,
the kits from the next `interfaces` tag after v203 to `interfaces-v204` pair with `reference-traces-v105`,
the kits from the next `interfaces` tag after v204 to `interfaces-v209` pair with `reference-traces-v106`,
the kits from the next `interfaces` tag after v209 to `interfaces-v211` pair with `reference-traces-v107`,
the kits from the next `interfaces` tag after v211 to `interfaces-v212` pair with `reference-traces-v108`,
the kits from the next `interfaces` tag after v212 to `interfaces-v224` pair with `reference-traces-v109`,
the kits from the next `interfaces` tag after v224 to `interfaces-v226` pair with `reference-traces-v110`,
the kits from the next `interfaces` tag after v226 to `interfaces-v229` pair with `reference-traces-v111`,
the kits from the next `interfaces` tag after v229 to `interfaces-v231` pair with `reference-traces-v112`,
the kits from the next `interfaces` tag after v231 to `interfaces-v233` pair with `reference-traces-v113`,
the kits from the next `interfaces` tag after v233 to `interfaces-v235` pair with `reference-traces-v114`,
the kits from the next `interfaces` tag after v235 to `interfaces-v236` (v236 on the commit of v115) pair with `reference-traces-v115`,
the kits from the next `interfaces` tag after v236 to `interfaces-v239` pair with `reference-traces-v116`,
the kits from the next `interfaces` tag after v239 to `interfaces-v242` pair with `reference-traces-v117`,
the kits from the next `interfaces` tag after v242 to `interfaces-v245` pair with `reference-traces-v118`,
the kits from the next `interfaces` tag after v245 to `interfaces-v251` pair with `reference-traces-v119`,
the kits from `interfaces-v252` (on the commit of `reference-traces-v120`) to `interfaces-v254` pair with `reference-traces-v120`,
the kits from `interfaces-v255` (on the commit of `reference-traces-v121`) to `interfaces-v258` pair with `reference-traces-v121`,
the kit at `interfaces-v259` (on the commit of `reference-traces-v122`) pairs with `reference-traces-v122`,
the kits from the next `interfaces` tag after v259 (on the commit of `reference-traces-v123`) to `interfaces-v261` pair with `reference-traces-v123`,
the kits from the next `interfaces` tag after v261 (on the commit of `reference-traces-v124`) to `interfaces-v262` pair with `reference-traces-v124`,
the kit at `interfaces-v263` (on the commit of `reference-traces-v125`) pairs with `reference-traces-v125`,
the kits from `interfaces-v264` (on the commit of `reference-traces-v126`) to `interfaces-v265` pair with `reference-traces-v126`,
the kit at `interfaces-v266` (on the commit of `reference-traces-v127`) pairs with `reference-traces-v127`,
the kits from `interfaces-v267` (on the commit of `reference-traces-v128`) to `interfaces-v269` pair with `reference-traces-v128`,
the kits from `interfaces-v270` (on the commit of `reference-traces-v129`) to `interfaces-v271` pair with `reference-traces-v129`,
the kits from `interfaces-v272` (on the commit of `reference-traces-v130`) to `interfaces-v273` pair with `reference-traces-v130`,
the kit at `interfaces-v274` (on the commit of `reference-traces-v131`) pairs with `reference-traces-v131`,
the kit at `interfaces-v275` (on the commit of `reference-traces-v132`) pairs with `reference-traces-v132`,
the kit at `interfaces-v276` (on the commit of `reference-traces-v133`) pairs with `reference-traces-v133`,
the kits from `interfaces-v277` (on the commit of `reference-traces-v134`) to the next `interfaces` tag after v277 pair with `reference-traces-v134`,
the kits from the next `interfaces` tag after v277 (on the commit of `reference-traces-v135`) to `interfaces-v279` pair with `reference-traces-v135`,
the kits from `interfaces-v280` (on the commit of `reference-traces-v136`) to the next `interfaces` tag after v280 pair with `reference-traces-v136`,
the kits from `interfaces-v281` (on the commit of `reference-traces-v137`) to the next `interfaces` tag after v281 pair with `reference-traces-v137`,
the kit at `interfaces-v282` (on the commit of `reference-traces-v138`) pairs with `reference-traces-v138`,
the kits from `interfaces-v283` (on the commit of `reference-traces-v139`) to the next `interfaces` tag after v283 pair with `reference-traces-v139`,
and those from the next `interfaces` tag after that pair with `reference-traces-v139` too, until the next `reference-traces` tag.

- `reference-traces-v1`: the map, line of sight and pathfinder, and the
  per-unit heap objects.
- `reference-traces-v2`: the full sim trace (#127): the map, line of sight
  and pathfinder, the per-unit heap objects, the per-player AI, and the
  constants loaded at match start. Every sim field is traced or argued out in
  `data/trace_coverage.csv`. The format is still `bt-trace 3`.
- `reference-traces-v3`: the goal fields of every goal class (#157). v2 hashed
  only the class of Packed, Lite and PackedPos goals, because the harness
  classed goals by their distance from the patrol vtable, which the carve link
  does not keep; v3 classes them by vtable symbol.
- `reference-traces-v4`: three more scenarios, `orders-immediate`,
  `orders-factory` and `orders-air`, for the orders the earlier 27 never gave
  (#418). The 27 earlier digests and the hashed fields are those of v3.
- `reference-traces-v5`: three more scenarios, `combat-deaths`,
  `meteors-earthquake` and `meteors-hailstorm`, for unit deaths (eyes, debris
  and exploded pieces) and meteors (#419). The 30 earlier digests and the hashed fields are those of v4.
- `reference-traces-v6`: two more scenarios, `conditions-dark-side` and
  `conditions-shore-to-shore`, for a capture, the cloak energy spend and the map
  victory and defeat conditions (#420). The 33 earlier digests and the hashed
  fields are those of v5.
- `reference-traces-v7`: three more scenarios, `sensors-los-off`,
  `los-off-mapped-ai` and `hailstorm-los-off`, with line of sight off for the
  radar jammer, the radar draw of shots, the AI's visibility scan and the build
  checks (#421). The 35 earlier digests and the hashed fields are those of v6.
- `reference-traces-v8`: ten more scenarios, `orders-attack-nomove`,
  `orders-attack-nomove-range`, `orders-tier2-vader`, `orders-tier2-spider`,
  `orders-tier2-core`, `orders-air-fights`, `orders-air-repair`,
  `orders-guard-attacked`, `orders-weapon-build` and `sensors-sonar-jam`, for
  orders and sight code that no stored scenario entered (#426). The 38 earlier
  digests and the hashed fields are those of v7.
- `reference-traces-v9`: one more scenario, `save-midgame`, which saves the
  game halfway through with the new `save` key, for the save code (#422). Its
  digests equal those of `skirmish2`, the same game without the save. The 48
  earlier digests and the hashed fields are those of v8.
- `reference-traces-v10`: two more scenarios, `commander-death` and
  `allied-victory`, with the new `game_type` key and the run ending at game
  over, for a commander's death and an allied victory in game type 3 (#432).
  The 49 earlier digests and the hashed fields are those of v9.
- `reference-traces-v11`: two more scenarios, `sensors-floating-teeth` and
  `sensors-floating-teeth-los-off`, with the AI's dragon's teeth in the local
  view, line of sight on and off, for the feature draw's visibility checks
  (#437). The 51 earlier digests and the hashed fields are those of v10.
- `reference-traces-v12`: one more scenario, `load-midgame`, with the new `load`
  key, that starts from the save `save-midgame` makes in the same run plus the
  options table it writes beside it (`savegame\harness.opt`), for loading a
  saved game (#442). The 53 earlier digests and the hashed fields are those of
  v11.
- `reference-traces-v13`: two more scenarios, `units-transport` and
  `units-transport-ship`, in which a hover transport and a transport ship load and
  unload the Arm commander, for the transport code (#428). The 54 earlier
  digests are those of v12, and the hashed fields are unchanged.
- `reference-traces-v14`: three more scenarios, `mission-defeat`, `mission-victory`
  and `mission-radius`, with the new `campaign` key and `game_type 1`, that load a
  campaign mission so that its victory and defeat conditions fire and the run ends at
  game over (#444). The 56 earlier digests and the hashed fields are those of v13.
- `reference-traces-v15`: six more scenarios, `console-economy`, `console-features`,
  `console-ilose`, `console-iwin`, `console-sight` and `console-units`, with the new
  `console` key, that type console commands as the chat line does (#445). The 59
  earlier digests and the hashed fields are those of v14.
- `reference-traces-v16`: the same 65 scenarios, with the Projectile field at +0x56
  (`interceptedProjectile`) hashed as a pointer to a projectile instead of as bytes
  (#359). Every digest differs from v15.
- `reference-traces-v17`: the same 65 scenarios and the same digests as v16, with
  the stored sound logs in `reference/sounds/<scenario>.txt` (#335), which
  `tools/reference.py --check` compares as well ([`docs/sound-log.md`](sound-log.md)).
- `reference-traces-v18`: the same 65 scenarios and the same digests as v17, with the
  view stream no longer tied to the host's CD, and the stored frames in
  `reference/frames/` for the scenarios with a `frames` line (#339).
- `reference-traces-v19`: eight more scenarios, `ui-build-menu`, `ui-build-place`,
  `ui-click-select`, `ui-drag-select`, `ui-groups`, `ui-keys`, `ui-left-click-orders`
  and `ui-right-click`, with the new `input` key, that send the game raw input so the
  UI's own code turns it into selections and orders, and the stored UI logs of all 73
  scenarios in `reference/ui/<scenario>.txt`, which `tools/reference.py --check` compares as well
  ([`docs/ui-log.md`](ui-log.md)), and frames of the build menu and a unit's panel
  (#398). The 65 earlier digests and the hashed fields are those of v18.
- `reference-traces-v20`: the same 73 scenarios and the same digests as v19, with the
  stored UI logs extended (#652): a `view` record, the number of draws from the view
  random stream so far, written at the end of each tick where it changed, and the
  `scroll` record in every scenario, not only those with `input` lines
  ([`docs/ui-log.md`](ui-log.md)). Sound logs, frames and the save are those of v19.
- `reference-traces-v21`: ten more scenarios, `mission-build-unit`, `mission-capture`,
  `mission-defeat-all-units`, `mission-defeat-of-type`, `mission-defeat-passes-x`,
  `mission-kill-mobile`, `mission-kill-of-type`, `mission-passes-x`, `mission-passes-z` and
  `mission-timer` (#764), that play shipped Battle Tactics missions (game type 1) to the campaign
  victory and defeat conditions the earlier `mission-` scenarios do not reach. The 73 earlier
  digests, the sound logs, the UI logs, the frames and the save are those of v20.
- `reference-traces-v22`: the same 83 scenarios as v21, with the two always-zero scalars `cdPathMismatch`
  and `cdMismatchDefeatTick` dropped from the trace (#806), which removes the CD check's leftover flags
  from the state block. Every digest differs from v21, the format number stays 3, and the sound logs, the
  UI logs, the frames and the save are those of v21.
- `reference-traces-v23`: one more scenario, `edges-economy-targeting` (#856), 84 in all, that plays
  the economy and targeting cases the other scenarios do not reach (an extractor over the map edge, a
  slot 2 unit, a swarm of more than 50 targets, a kamikaze unit, a fire order of 0, an attack on ground
  under the sea). The 83 earlier digests, the sound logs, the UI logs, the frames and the save are those of v22.
- `reference-traces-v24`: the same 84 scenarios as v23, with the sim event log in the gate (#874). The
  traces are regenerated from the reference build that writes the event log, so their headers name
  that commit; every digest, the sound logs, the UI logs, the frames and the save are those of v23.
  New: `reference/events/<scenario>.txt`, the digest of each scenario's event log per tick and phase
  (`docs/events-log.md`).
- `reference-traces-v25`: one more scenario, `edges-targeting-lead` (#907), 85 in all, that plays the
  targeting cases the other scenarios do not reach: an aim at ground whose height equals the sea level, a
  unit that picks an enemy building because of `shootall`, and the lead of a veteran's aim at a moving
  target at 4, 5 and 6 kills. The 84 earlier digests, event digests, sound logs and UI logs, the frames
  and the save are those of v24.
- `reference-traces-v26`: the same 85 scenarios as v25 in trace format `bt-trace 4` (#936). The world row
  no longer hashes the pathfinder's state (sections 16 and 17, now only dumped) and ends with the path
  results (section 32): every event the pathfinder delivers, with its waypoints, in delivery order. Every
  digest changes; the event digests, sound logs, UI logs, frames and the save are those of v25.
- `reference-traces-v27`: the same 85 scenarios as v26 in trace format `bt-trace 5` (#937). The rows
  hash state, and events are only dumped. The Unit table no longer hashes a unit's resource account
  (bytes 0xbc to 0xeb), which is economy's private state since economy runs behind the scheduler. The
  world row no longer hashes the path results (section 32), which a dump still holds as a diagnostic, and
  a moddable dump adds the economy events (section 33): every event economy consumes from its inbox or
  answers in its synchronous `Spend`, and every effect it publishes, in that order, with its outcome. Section 33 is in no row,
  and the reference does not record it, so a reference dump has no `economy.*` lines. Every digest
  changes; the event digests, sound logs, UI logs, frames and the save are those of v26.
- `reference-traces-v28`: three more scenarios, `share-metal`, `share-energy` and `share-all` (#953), 88 in
  all, in which a human slot shares metal, energy and its map with an allied remote slot
  (`player<N>.remote`, `docs/scenario-format.md`), so the resource sharing of a network game is judged. A
  dump adds the share packets the step sends (section 35 of `docs/trace-format.md`), in no row; the format
  stays `bt-trace 5`. The 85 earlier digests, event digests, sound logs, UI logs, frames and the save are
  those of v27.
- `reference-traces-v29`: one more scenario, `ai-antinuke-intercept` (#975), 89 in all, in which a computer
  player's anti-nuke silo intercepts a nuke in flight, so the retargeting of an interceptor at a projectile is
  judged. The format stays `bt-trace 5`. The 88 earlier digests, event digests, sound logs, UI logs, frames and
  the save are those of v28.
- `reference-traces-v30`: the same 89 scenarios as v29 in trace format `bt-trace 6` (#979). The rows
  no longer hash state that only its owner reads: the sight cache of a unit (bytes 0x7a to 0x7d and
  0xf8 of a `Unit`), the eyeballs (section 15), the buckets' `a`, `flags` and unit lists (section 14
  keeps `b`, which orders reads), the players' update and win/lose clocks, the end-game countdown, the
  mission conditions (section 28) and ai's own state (the PlayerAI fields, the squad managers and the
  squads, sections 24 to 26). Sections 24 and 25 now hash the unit lists los_radar keeps and the
  factory lists units keeps, as the modules write them through the state writer. What left the rows is
  dumped as los_radar's, map's, players' and ai's records (44, 45, 46 and 43). Every digest changes; the
  event digests, sound logs, UI logs and frames are those of v29, and the save decodes equal to v29's.
- `reference-traces-v31`: the same 89 scenarios as v30 in trace format `bt-trace 7` (#1009). Each event
  kind has its own payload, so the event sections (`docs/trace-format.md`, sections 8.22 to 8.31) dump each
  kind with its own fields. Every digest, event digest, sound log, UI log, frame and the save are those of
  v30: only the format number and the commit line of each trace changed.
- `reference-traces-v32`: the same 89 scenarios as v31 in trace format `bt-trace 8` (#1024). The rows no
  longer hash state that only its owner reads, for weapons, orders, movement, units and scripts: the exploded
  pieces, the debris and the pieces of debris (sections 3 to 5), the slot words and projectile fields only weapons
  reads, the order fields only orders reads, a motion's `p2` and `turn`, the goals and the targets' fields (section 22
  hashes only a move target's link), the unit fields only units reads (`head`, `hoverBobPhase`, `healthPercent`,
  `prevHealthPercent`, `unfinishedInitZero`, the 4 bytes at 0x10a and `zBufferFlag`) and the scripts' own state
  (section 23 hashes only the piece transforms). A motion's `lastMoveTick` is hashed again. What left the rows is
  dumped as records 48 (grown), 52, 53, 54 and 55 (`ordersState`, `movementState`, `unitsState`, `scriptsState`).
  Every digest changes; the event digests, sound logs, UI logs and frames are those of v31, with two new frames of
  `combat-deaths` at ticks 870 and 900 that show the debris, and the save decodes equal to v31's.

- `reference-traces-v33`: the 89 scenarios of v32 and two new ones, `save-targets` and `load-targets` (#1029):
  a game saved while one weapon holds a unit target and one a ground target, and that save loaded and played on.
  The trace format is still `bt-trace 8`; the digests of the 89 are those of v32 (only each trace's commit line
  changed), and the two new scenarios add their own traces, events, sound and UI logs and the save
  `reference/saves/save-targets.sav`.

- `reference-traces-v34`: the 91 scenarios of v33 in trace format `bt-trace 9` (#1037). Each tick has a ninth row,
  `tick`, the state at the end of the tick after every step that follows the last phase, and each digest line carries it
  as `state` beside the digest of the nine rows. Every digest changes; no other row does. The event digests are
  `bt-event-digest 2` (#1039): the lines of v33 and a `tick` line for each tick that has events. The sound logs, UI
  logs and frames are those of v33, and the saves decode equal to v33's.

- `reference-traces-v35`: the 91 scenarios and digests of v34, with the files gate's stored readings in
  `reference/files/` (#1046): what a clean-room data loader must read from the game's files.
- `reference-traces-v36`: the same as v35, with COB, GAF and 3DO readings added to `reference/files/` (#1071).
- `reference-traces-v37`: the same 91 scenarios and digests as v36, with the engine core gate's vectors in
  `reference/core/` (#1041, #1076: commands, console, fuel, hash, host, loader and runtime), the commands of a tick
  stated as events (#1040), and the files gate's readings with floats converted as 3.1c's `_ftol` (#1066). The
  traces, events, sound and UI logs are those of v36.
- `reference-traces-v38`: the same 91 scenarios and digests as v37 (#1048). A click is sent as one group command,
  so the UI logs of six scenarios gain `command` lines; the traces and event digests are those of v37.
- `reference-traces-v39`: the same 91 scenarios and digests as v38, with more `reference/core/` vectors closing the
  engine core kit's gaps (#1090).
- `reference-traces-v40`: the 91 scenarios of v39 and a new one, `console-edge` (#1087), 92 in all, in which the
  console cuts in the map's playable edges and later puts them back. The trace format is still `bt-trace 9`; the digests of the 91 are those of
  v39 (only each trace's commit line changed), and the new scenario adds its own trace, events, sound and UI logs.
  The saves decode equal to v39's.
- `reference-traces-v41`: the 92 scenarios of v40 and a new one, `orders-reclaim-feature` (#897), 93 in all, in
  which the human Arm commander reclaims a tree that the console places. The trace format is still `bt-trace 9`; the
  92 traces are those of v40, and the new scenario adds its own trace, events, sound and UI logs. The saves are those
  of v40.
- `reference-traces-v42`: the 93 scenarios of v41 with their display logs (#1052, `docs/display-log.md`): a
  display digest for every frame of each scenario in `reference/display/`, and the full display lists of the six
  scenarios with `frames` in `reference/displaylists/`. The trace format is still `bt-trace 9`; the traces are those
  of v41 but for their commit line, which now names 0da95c095, the reference commit that writes the display log. The
  sounds, UI logs, events and saves are those of v41.
- `reference-traces-v43`: the 93 scenarios of v42, with the presentation's state masked out of the rows (#1050): the
  selection (bit 0x10 of a unit's `flags`, judged by the UI log's `select` record) and the debug bits (bits 0 and 1 of
  `endGameFlags`). The trace format is still `bt-trace 9`. A masked field is hashed as four bytes, so the `world` and
  `tick` rows of every tick change, and so does every digest. The event digests, sound logs, UI logs, display logs and
  frames are those of v42, and the saves decode equal to v42's.
- `reference-traces-v44`: the 93 scenarios of v43, with the interface's commands in their own log (#1051): the eight
  scenarios with `input` lines have the decoded interface records of their `commands.txt` in `reference/commands/`
  (`bt-interface 1`, `docs/commands.md`), and their UI logs (`bt-ui 2`) lose the `command`, `order`, `qbuild` and
  `cancel` records. The trace format is still `bt-trace 9`; the traces are those of v43 but for their commit line,
  which names 7276e0a4b, the reference commit that writes the interface log. The sounds, events, display logs,
  frames and saves are those of v43.
- `reference-traces-v45`: the 93 scenarios of v44, whose display logs leave out the draws that change no pixel
  (#1110, `docs/display-log.md`, "Draws that change no pixel"): every display digest and the six display lists
  change, and no stored item has an empty area. The traces are those of v44 but for their commit line, which names
  cc2b4f772, the reference commit that holds the interface log and the rule. The sounds, UI logs, interface
  commands, events and frames are those of v44, and the saves decode equal to v44's.
- `reference-traces-v46`: the 93 scenarios of v45 and three new `ui-*` scenarios (#1055): `ui-dialogs`, `ui-share-chat`
  and `ui-scroll-groups`, each with its trace, sound, UI, interface command and event logs and frames, and display logs
  and lists but for `ui-dialogs`. `ui-dialogs` ends at tick 61, when its exit menu leaves the game. The trace format is still `bt-trace 9`; the
  other traces are those of v45 but for their commit line, which names 0974c9c89, the reference commit that takes
  `input <tick>.<frame>` and writes the interface records of the dialogs. The display logs and lists of
  `ui-share-chat` and `ui-scroll-groups` are from 4d1f84819, the same change on cc2b4f772, since the reference tip writes
  the display log 1.1 of #1053 that `moddable` does not yet store. `ui-dialogs` has none yet: 4d1f84819 names one of its
  exit menu's surfaces by a freed surface that had the same address, and 0974c9c89 names it as `moddable` does but in
  the display log 1.1. The sounds, UI logs, interface logs, events, display logs, frames and saves of the
  other scenarios are those of v45.
- `reference-traces-v47` (#1063): the 96 scenarios of v46 in trace format `bt-trace 10`. Each tick has a
  tenth row, `view`, after `tick`: the hash of the player view of the end of the tick (`docs/view.md`, "The recorded view"), and the digest
  files' lines are `<tick> <digest> <state> <view>`. The scenarios with a `frames` line have the view of each frame tick in
  `reference/views/<scenario>/<tick>.bin` (version 1 of the file, `BTVW`). Every digest changes, and the commit line names 9a72a58db, the reference merge that records the view; no other row changes, but the dumps say `bank` for #1106's `field_64`. The event digests,
  sound logs, UI logs, interface commands, display logs, frames and saves are those of v46.
- `reference-traces-v48` (#1122): the 96 scenarios of v47 and `frontend-skirmish`, the first scenario that starts at the
  main menu (`docs/scenario-format.md`, section 3.5), with its trace, sound, interface command and event logs and its
  setup log, `reference/setup/frontend-skirmish.txt` (section 3.6). It has no display log yet, since the reference tip
  writes a display log version that `moddable` does not yet store (#1053), and no UI log, whose view draws the headless
  host does not yet give (#1145). The trace format is still `bt-trace 10`. Every
  other trace changes from tick 1 in `game.netGameFlags` (bit 3, which the menus set on the way to a single-player game
  and the harness now sets too) and in the starting metal and energy of the slots at or above the player count (now
  unset, as the menus leave them); the commit line names 86c792ca9, the reference merge that adds the frontend mode.
  The saves of `save-midgame` and `save-targets` change with them. The other
  event digests, sound logs, UI logs, interface commands, display logs, frames and views are those of v47.
- `reference-traces-v49` (#1123): the 97 scenarios of v48, with the player view at version 2.0 (`interfaces/view.h`,
  `docs/view.md`): each debris and exploded piece carries its vertices, faces and textures in the new geometry tables,
  `ViewUnit` gains `stockpile`, and `unitDefIndex` and `pieceIndex` are gone from the debris rows. The view files are
  still version 1 of the file (`BTVW`). The trace format is still `bt-trace 10`. Every `view` row and so every digest
  changes, and no `tick` row does; the commit line names a30a983b5, the reference tip with the view 2.0 fill (#1148).
  The event digests, sound logs, UI logs, interface commands, display logs, frames and saves are those of v48.
- `reference-traces-v50` (#1145): `frontend-skirmish`'s UI log,
  `reference/ui/frontend-skirmish.txt`, the one the reference writes at a30a983b5 (and at 86c792ca9). The headless
  host answers the CD audio as GOG's no-CD music does (17 tracks, the first not audio), so the battle music the menus
  leave on draws from the view stream at tick 2 as on the reference. The traces and every other stored log are those
  of v49.
- `reference-traces-v51` (#1130): the 97 scenarios of v50 and `ui-debug-keys`, which turns on debug mode (F11, with
  `debug_keys 1`) and presses its hotkeys `=` (PLAYERS_SET_STORE) and `]` (UNITS_FORGET_ATTACKER), with its trace, sound,
  UI, interface command and event logs, its frames at ticks 44 and 70 and their views. Debug mode draws the frame rate,
  which a test-mode run now counts on the frames it draws (`docs/display-log.md`), so the frames are the same on every
  run. It has no display log yet, since the reference tip writes a display log version that `moddable` does not yet
  store (#1053). Its commit line names 0758dafdb, the reference tip with the frame clock (#1147). The trace format is
  still `bt-trace 10`. No other trace's tick rows change, so the other traces, event digests, sound logs, UI logs,
  interface commands, display logs, frames, views and saves are those of v50.
- `reference-traces-v52` (#1053): the 98 scenarios of v51 and four new ones, `ui-antinuke-range`,
  `display-chat-dither`, `display-debug-overlay` and `display-tab-menu`, whose frames draw the display kinds no other
  scenario does. The display log is version 1.2 (`docs/display-log.md`): `picture` lines for the pictures the game
  made, `pixels` items for what the game writes into a target without a drawing item, the fields of a `model` that
  choose how it is drawn, a surface that shares its name with another live surface named `<name>#<n>`, and a surface
  made in pixels freed earlier in the frame a new target (`ui-dialogs` and `ui-share-chat` need the last two). The
  display lists hold every frame up to the last `frames` tick, stored xz compressed in
  `reference/displaylists/<scenario>.txt.xz` (fourteen lists, `ui-dialogs` and `ui-debug-keys` now among them), and
  drawn from blank targets they give the stored frames byte for byte (`tools/displayreplay.py --check`). Every display
  digest changes, and `ui-debug-keys` stores its display digest for the first time. `frontend-skirmish` stores no
  display digest: its menu cursor follows the wall clock, not the frames (#1166). The trace format is still
  `bt-trace 10`. The traces of the 97 of v50 are those of v51 but for their commit line, which names 0758dafdb, the
  reference with the display log's target fix (#1154), as `ui-debug-keys`'s already did; the four new scenarios store
  their traces, sounds, UI logs, events, frames and the views of their frame ticks. `display-debug-overlay`'s debug
  panel reads `FRATE: 0`, as #1147 draws it. A `--traces` run at the reference tip 5e2e36a08, which changes only
  `tools/playtest.py`, gives every one of these files again but for the commit line. The sounds, UI logs, interface
  commands, events, frames and views of the 98 are those of v51, and the saves decode equal to v51's.
- `reference-traces-v53` (#1132): the 102 scenarios of v52 with the selection's visit mark, bits 6 and 7 of
  `Unit.flags` (`selectState`), out of the judged state and the view. The trace masks them out of the `Unit` table (mask
  0xffffff2f), and the view clears them from `ViewUnit.flags`, at view version 2.1
  (`docs/view.md`), so a `ui-` scenario played from its command log gives its own `tick` rows (eight differed in the view's `orders[i].created` until #1187 gave the interface's records the live tick counter). The `tick` rows change only
  in the thirteen `ui-` scenarios, the only ones whose units get the mark. The view header carries the minor version, so every view file and every `view` row changes, and with
  them every digest. The commit line names 2d6f1c7c1, the reference tip with the view 2.1 fill (#1183). The trace
  format is still `bt-trace 10`. The event digests, sound logs, UI logs, interface commands, display logs, frames and
  saves are those of v52.
- `reference-traces-v54` (#1224): the 102 scenarios and digests of v53, with the engine core gate's refusal vectors in
  `reference/core/` (`docs/core-gate.md`). The host group gains fifteen recordings replayed against fixture modules
  beside them, `wind_meteors_<vector>.wasm` made from their `.wat`: the import refusals of `docs/module-abi.md` section
  13 (a pointer outside the module memory, a buffer size below 1 or past the memory, a null, unknown or stale handle, the
  refusals of `Emit`), a cut string copy, and the handle table of section 8.1 (32 handles fit, a 33rd is the `glue`
  error). The loader group gains 29 vectors: the refusals of a manifest's numbers and their largest values (`stack_size`, `fuel_budget`,
  `size_budget`, a major that is not a number), the adapters of section 10.2, the host's `fixture.mix` import and the
  canonical NaNs; the fuel group gains `budget_max`. The traces, event digests, sound logs, UI logs, interface
  commands, display logs, frames, views and saves are those of v53.
- `reference-traces-v55` (#1229): the digests, sounds, UI logs, events, frames, views and saves of v54, and the core
  gate's vectors of v54 with new ones added and none changed (`docs/core-gate.md`): in `hash`, dumps whose blocks are
  out of order or repeated, a dump with an order effect of class 6 and one with a mission condition of class 0 (each
  `{"error": "dump"}`), and one with no section 17; in `loader`, `nan_bitwise` and `fuel_set_trap`; in `host`,
  `fatal_error`. Its kit is `interfaces-v66`.
- `reference-traces-v56` (#1208): the digests, sounds, UI logs, events, frames, views and saves of v55, and the core
  gate's vectors of v55 with new ones added and three moved: in `loader`, the `load_data` region's refusals and
  order (`manifest_load_data_*`, `manifest_layout_load_data_*`, `manifest_reaches_load_data`,
  `manifest_order_scratch_load_data`) and the forms of `blocked` (`manifest_blocked_*`); in `host`, a fault of each
  service of ABI minors 1 to 3 (`slot_dpid_above`, `capture_null_offset`, `record_event_kind`,
  `record_event_null_array`, `free_twice`, `alloc_zero`, `alloc_tagged_null`, `gaf_frame_null_table`,
  `gaf_init_null_animation`, `gaf_step_null_cursor`, `gaf_sequence_frame_null_cursor`). The memory grows to 5136 pages
  for the load data, so `import_pointer_last`, `import_buffer_past` and `emit_past` take addresses at its new end, with
  their results unchanged (`data/frozen_interfaces.csv`). Its kit is `interfaces-v69`.
- `reference-traces-v57` (#1231): the 102 scenarios of v56 with `frontend-skirmish`'s display digest stored for the
  first time, in `reference/display/frontend-skirmish.txt`: the loading frame (frame 274) starts with the minimap's
  `pixels` items, since the sim events the load records are acted on when the load ends (`docs/sim-events.md`,
  "Draining"), and a pressed button's fade in the menus steps by the frame clock. The commit line names 6d7e2ba2e,
  the reference tip with that fade. The trace format is still `bt-trace 10`; the traces are those of v56 but for
  their commit line, and the sounds, UI logs, interface commands, events, setup log, frames and views are those of
  v56. The saves decode equal to v56's. Its kit is `interfaces-v71`.
- `reference-traces-v58` (#1246): the digests, sounds, UI logs, events, frames, views and saves of v57, and the core
  gate's vectors of v57 with new ones added and none changed (`docs/core-gate.md`): in `host`, the class word vectors
  (`class_word_condition`, `class_word_condition_base` and `class_word_goal`: a module finds the entry of the class
  word table, `docs/module-abi.md` section 7.1, that equals an object's word) and `find_slot_none` (`FindSlotByDpid(-1)`
  answers 10 and leaves an import line). Its kit is `interfaces-v74`.
- `reference-traces-v59` (#1291): the digests, sounds, UI logs, events, frames, views and saves of v58, and the core
  gate's vectors of v58 with new ones added and none changed (`docs/core-gate.md`): the raster group's 14 vectors,
  `reference/core/raster.json`, #1291 (the frames the host draws from the stored display lists, judged by hash). Its kit
  is `interfaces-v88`, the next free tag in merge order when this was written.
- `reference-traces-v60` (#1275): the 103 scenarios, the 102 of v59 and `los-radar-cloak` (a cloaked commander with an enemy inside its decloak distance, and the computer player's spatial timer on a control group), with its digests, display digest, UI log, interface commands and events, and a place in the gate tier; it has no stored sound log (the reference build writes an empty one under Wine on the machine that made it, so the sounds stay the 102 of v59); the other scenarios' files are those of v59. Its kit is `interfaces-v90`.
- `reference-traces-v61` (#1335, for #1318): the 103 scenarios of v60 with their digests, sounds, UI logs, events, frames, views and saves unchanged, and the core gate's vectors of v60 with new ones added and none changed (`docs/core-gate.md`): the raster-made group's 15 vectors, `reference/core/raster-made.json` and `reference/core/raster-made/`, and the data they are judged against, `reference/rastermade/` (the fixture and the frames the reference draws over the made game directory). Its kit is `interfaces-v93`.
- `reference-traces-v62` (#1344, for #1342): the 103 scenarios of v61 with their digests, sounds, UI logs, events, frames, views and saves unchanged, and the core gate's vectors of v61 with new ones added and none changed (`docs/core-gate.md`): the raster-made group's 5 new vectors (20 in all), `reference/core/raster-made.json` and `reference/core/raster-made/`, and the data they are judged against, `reference/rastermade/` (the fixture, with `made2.ufo` and `madeorder.3do` added, and the new frames). Its kit is `interfaces-v97`.
- `reference-traces-v63` (#1329): the 103 scenarios and the files of v62 unchanged, and for every scenario the presentation recording and its scope digests in `reference/presentation/<scenario>/` (`docs/presentation-recordings.md`); the trace format is unchanged. Its kit is `interfaces-v99`.
- `reference-traces-v64` (#1338): the 104 scenarios, the 103 of v63 and `ai-antinuke-pair` (three computer-player anti-nuke missiles meet three nukes, so one interceptor's detonation sweeps a second interceptor, whose own detonation sweeps a third: the interceptor sweep nests two levels), with its digests, display digest, UI log, sound log, events and presentation recording; the other scenarios' files and the core gate's vectors are those of v63. Its kit is `interfaces-v102`.
- `reference-traces-v65` (#1330): the digests, sounds, UI logs, events, frames, views, saves and recordings of v64, and the core
  gate's vectors of v64 with new ones added and three moved (`docs/core-gate.md`): in `loader`, the `view` region's refusals and
  order (`manifest_view_*`, `manifest_layout_view_*`, `manifest_reaches_view`, `manifest_order_scratch_view` and
  `manifest_order_load_data_view`, 12 vectors); in `host`, the memory grows to 5267 pages for the view region, so
  `import_pointer_last`, `import_buffer_past` and `emit_past` take addresses at its new end, with their results unchanged
  (`data/frozen_interfaces.csv`). Its kit is `interfaces-v103`.
- `reference-traces-v66` (#1325): the 106 scenarios, the 104 of v64 and two for the computer player, `ai-squads` (control groups of a human slot become a computer player's squads, so the assault, escort, squad scout and spatial timers and the rebalance run, and the spatial timer's probe sees 80 units) and `ai-react` (an attacked computer commander, a factory that queues a build, and the `printweights`, `plan`, `weight` and `limit` console commands), each with its digests, display digest and UI log, `ai-squads` also with its interface commands, and no stored sound log; the other scenarios' files are those of v65. Its kits are `interfaces-v114` to `interfaces-v116`.
- `reference-traces-v67` (#1393): the 106 scenarios of v66 with their digests, sounds, UI logs, events, frames, views, saves and recordings unchanged, and the core gate's vectors of v66 with new ones added and none changed (`docs/core-gate.md`): the host group's 14 `presentation` vectors of the order of `Send`'s refusals, in `reference/core/host.json`, and their fixtures, `reference/core/host/presentation_send_*`. Its kits are `interfaces-v117` and `interfaces-v118`.
- `reference-traces-v68` (#1382): the 107 scenarios, the 106 of v67 and `commander-respawn` (game type 3 with `commander_death 2` on a lava map: the first human commander self-destructs and a new one is placed at tick 360), with its digests, display digest, UI log, sound log, events and presentation recording; the other scenarios' files are those of v67 except the `commit` line of each stored trace, and the core gate's vectors are those of v67. Its kit is the next `interfaces` tag after v118 (v119 or later).
- `reference-traces-v69` (#1447): the 107 scenarios of v68 with their digests, sounds, UI logs, events, frames, views, saves and recordings unchanged, and the core gate's vectors of v68; the one new file is `reference/tests/quirks-units.initial-order-missing-field-zero.txt`, a test of the sim flag `units.initial-order-missing-field-zero` (Raid on Vetes, flag on), not a scenario. Its kit is `interfaces-v128`.
- `reference-traces-v70` (#1436): the 109 scenarios, the 107 of v69 and two for the features module's fuel, `features-forest-fire` (eight nukes land on the forests of Cavedog Links CC in one tick, so 1,411 trees burn together, 31 of them spread their fire in one tick and all 1,411 burn out in one tick) and `console-burnall-big-map` (`burnall` on Icy Bergs, 774,400 cells, a place in the gate tier), each with its digests, display digest, UI log, sound log, events and presentation recording; the other scenarios' files and the core gate's vectors are those of v69. Its kit is the next `interfaces` tag after v69's.
- `reference-traces-v71` (#1474): the 109 scenarios of v70 with their digests, UI logs, interface commands, events, display digests, frames, views, saves and recordings unchanged, and the sound logs of `ai-react` and `ai-squads`, which had none since v66 (played by the reference branch at c4f0f39e3, whose traces of the two equal the stored ones), so 108 of the 109 scenarios have a stored sound log (`los-radar-cloak` still has none); the other sound logs and the core gate's vectors are those of v70. Its kit is the next `interfaces` tag after v70's.
- `reference-traces-v72` (#1397, with #1402): the 109 scenarios of v71, with their sounds, UI logs, events, frames, display digests, saves and scope digests unchanged; every stored trace has new digest and `view` columns and the same `state` column, and every stored view and presentation recording is new: they hold view 2.2 (`docs/view.md`: the reserved fields put to use, the fields given for every unit and player, and the tables after the sight grid) and the recording header's version 2 with the load record of `PresentationLoad` 1.2. The core gate's vectors are those of v71. Its kit is `interfaces-v139`.
- `reference-traces-v73` (#1491): the 109 scenarios of v72 unchanged, with the presentation recordings moved out of git to release assets: `reference/recordings.txt` names each by sha256, and `tools/recordings.py fetch` places them. Its kit is `interfaces-v140`.
- `reference-traces-v74` (#1401): the 109 scenarios of v73 with their digests, sounds, UI logs, events, frames, display digests, views, saves and scope digests unchanged (each stored trace's `commit` line names the reference build that made it), and every presentation recording new: version 3 of `docs/presentation-recordings.md`, v73's header with each frame's sim events of every kind that reaches the viewer (the match load's in the first frame after the load), its radar snapshots and its in-tick poses, for `PresentationFrameInput` 1.3. The core gate's vectors are those of v73. Its kit is the next `interfaces` tag after v140.
- `reference-traces-v75` (#1497, #1504): the 109 scenarios of v74 unchanged; the core gate's host vectors in `reference/core` are new. Its kits are `interfaces-v144` and `interfaces-v145`.
- `reference-traces-v76` (#1507, #1508): the 109 scenarios of v75 with their UI logs, events, frames, display digests and scope digests unchanged; every stored trace has new digest and `view` columns and the same `state` column; the two saves are rewritten; every stored view and presentation recording is new: view 2.3 (`ViewExplodedPiece.unitDefIndex` is the unit type at the piece's break-off, kept for its life) and the recording header's `difficulty` field (`PresentationLoad` 1.4, `docs/presentation-recordings.md`). The sound log `reference/sounds/los-radar-cloak.txt` is stored now: the reference build writes it with this run (an earlier run's was empty, and this page's earlier scope check exempted the scenario for that); its counts and hashes equal the unchanged `sc` column, and the gate no longer exempts the scenario. Its kits are `interfaces-v146` to `interfaces-v149`.
- `reference-traces-v77` (#1498): the 109 scenarios of v76 and `frontend-endgame` (the menus of `frontend-skirmish` to a skirmish, `iwin` at tick 30, then with `after_end` the fade, the statistics screen and Main Menu back to the main menu: 30 ticks and 431 frames, the first stored recording with `PRESENTATION_MATCH_ENDED` and frames after the end of its match), with its digests, setup log, display digest, UI log, sound log, interface commands, events and presentation recording, and a place in the gate tier. The display recorder leaves out the put-back of the pixels under the software cursor (`docs/display-log.md`, "The cursor's restore"), so `frontend-skirmish`'s display digest and scope digests are new; its presentation recording is unchanged. The other scenarios' files are those of v76 except the `commit` line of each stored trace (and its `fpu_control_word` line, which names the recording machine's x87 control word), and the core gate's vectors are those of v76. Its kits are `interfaces-v150` to `interfaces-v151`.
- `reference-traces-v78` (#1535): the 110 scenarios of v77 and all their stored files unchanged, the presentation recordings included; each line of `reference/recordings.txt` gains the tag of the release that holds its file. The lines carried over name the releases `recordings-<first two hex digits of the sha256>` that already hold them; a later regeneration makes one release for the files it changes (`reference/README.md`, "Presentation recordings"). The core gate's vectors are those of v77. Its kit is the next `interfaces` tag after v151.
- `reference-traces-v79` (#1513): the 110 scenarios of v78 with their UI logs, events, frames, display digests, scope digests and sound logs unchanged; every stored trace has new digest and `view` columns and the same `state` column, every stored view and the two saves are rewritten, and every `presentation.bin` is new: view 2.4 (`PlayerView.chatNames`, each player's `fullName`, the trailer of S, `sizeof(PlayerView)` 17393792) and an event raised between two frames recorded with the tick counter it was raised at, the frame's `tick - steps` (`ui-keys` frame 96, `ui-build-menu` frame 66, the first frame with a view of `load-midgame` and `load-targets`; `PresentationEvent.tick`, presentation 1.5). Its kit is `interfaces-v154`.
- `reference-traces-v80` (#1521, #1523): the 110 scenarios of v79 with their UI logs, events, frames, display digests, scope digests, sound logs and views unchanged, and the digests unchanged but for the `commit` and `fpu_control_word` lines of each stored trace; the two saves are rewritten; twelve presentation recordings are new: the header's `side` (byte 7, `PresentationLoad.side`, presentation 1.6) of the ten scenarios whose viewed player's side is not 0, and the in-game interface's load snapshot of the radar units in frame 2 of `load-midgame` and `load-targets`. The other recordings are those of v79. Its kit is `interfaces-v155`.
- `reference-traces-v81` (#1549): the 110 scenarios of v80 and `endgame-army` (`iwin` at tick 30 while the human side has four Peewees besides its commander, then with `after_end` 4 frames: 30 ticks and 36 frames, in the gate tier), with its digests, UI log, sound log, events, display digest and presentation recording. The other scenarios' digests, UI logs, sound logs, events, frames, views, display digests and scope digests are those of v80 but for the `commit` and `fpu_control_word` lines of each stored trace; the two saves are rewritten with equal decoded contents. One stored recording is new: `frontend-endgame` frame 306, the first after its `PRESENTATION_MATCH_ENDED` frame, holds the 3 events of the removal of every unit after the end of the match (`docs/presentation-recordings.md`, "The removal's events"; presentation 1.7), which no frame held before; `endgame-army` frame 34 holds 87. The core gate's vectors are those of v80. Its kits are the next `interfaces` tag after v155 to `interfaces-v157`.
- `reference-traces-v82` (#1559, #1560, #1561): the scenarios of v81 unchanged, with new core gate vectors in `reference/core`: the loader's refusal of an export of another type than its entry's, a `v128` or reference-typed export included, and the host group's refusals of a string with no 0 before the memory's end, a string over 65536 bytes, a `BuildDataPath` buffer that cannot hold its path and a `TdfRecord_GetFieldString` default that runs past the memory. Its kits are the kits from the next `interfaces` tag after v157.
- `reference-traces-v83` (#1400): the 111 scenarios of v82 and eleven that show battle view rules no stored list reached: `save-camera` and `load-camera` (the camera a loaded save brings back), `view-acid-plants`, `view-defeat`, `view-fleet`, `view-fog-edges`, `view-follow-structure`, `view-mars-burn`, `view-overlays`, `view-steps` (3 ticks a drawn frame) and `view-victory`, with their digests, UI logs, sound logs, events, display digests and presentation recordings, the frames, views and display lists of the ten with a `frames` line, the interface command logs of `save-camera`, `view-fog-edges`, `view-follow-structure` and `view-overlays`, and the save of `save-camera`. Of the 111, every stored trace has new digest and `view` columns and the same `state` column, every stored view and every `presentation.bin` is new: view 2.5 (`PlayerView.playWidth` and `playHeight`, the playable size, after `chatNames` and in the trailer of S, `sizeof(PlayerView)` 17393800), and the two saves are rewritten with equal decoded contents. The display digests and scope digests of `edges-economy-targeting`, `edges-targeting-lead`, `eight-full-moon`, `long-greenhaven-8p`, `los-radar-cloak`, `skirmish4-long` and `ui-keys` are new: test mode sets the turn of the D-gun's projectile, which the game never sets, to zero, so its item reads `0 0 0`. Their UI logs, sound logs, events, interface commands, display lists, frames, setup logs and other display and scope digests are unchanged. A run that loads a save now names the saved game's map in its `terrain` items, which named none: the display digests and scope digests of `load-midgame` and `load-targets` are new for that. Each stored trace also has new `commit` and `fpu_control_word` lines. In test mode the status panel's slide now steps by the frame clock (`docs/scenario-format.md`, "The status panel"). The core gate's raster vectors gain the ten new scenarios with frames, five of them held out (`data/raster_heldout.csv`); its other vectors are those of v82. Its kits are `interfaces-v160` to `interfaces-v164`.
- `reference-traces-v84` (#1567): the 122 scenarios of v83 and five that show the game speed and battle view rules no stored list reached: `view-speed` (the speed keys `=`, `+` and `-` with the status panel up: "Game Speed +1", "+2" and "+1" on the panel and in the chat), `view-bars-builds` (a drag box dragged left and up, the build footprints of kinds 25 and 54, hit point bars in `UiColour[14]` and `UiColour[12]`, of width 0, and a dying unit), `view-los-off-shots` (smoke and nano beams with line of sight off, a shell in colour 1), `view-steps-pieces` (3 ticks a drawn frame with exploded pieces) and `view-pause-pieces` (paused frames that hold pieces), with their digests, UI logs, sound logs, events, display digests, presentation recordings, frames, views and display lists, and the interface command logs of `view-bars-builds`, `view-pause-pieces` and `view-speed`. Of the 122, every stored trace has new digest and `view` columns and the same `state` column, and every stored view and every `presentation.bin` is new: view 2.6 (`PlayerView.gameSpeed` and `effectiveGameSpeed`, in the four bytes of padding that ended the struct, `sizeof(PlayerView)` 17393800). The UI log of `ui-dialogs` gains `21 speed 10`, the options menu's slider (the `speed` record, `docs/ui-log.md`). Their other UI logs, sound logs, events, interface commands, display digests, display lists, frames, setup logs and saves are unchanged, and each stored trace has new `commit` and `fpu_control_word` lines. The core gate's raster vectors gain the five new scenarios, two of them held out (`data/raster_heldout.csv`); its other vectors are those of v83. Its kit is `interfaces-v166`.
- `reference-traces-v85` (#1590): the 127 scenarios of v84 and `view-shadow-again` (the in-game options turn the shadows off, which empties the picture memory, and Undo Changes turns them back on without emptying it, so the next kept pictures of a radar tower and a solar collector carry the display list's new draw letter `r`: 3.1c makes their shadow again from that frame's pose), with its digests, UI log, sound log, events, display digest, presentation recording, frames, views, display list and interface command log. Of the 127, each stored trace has a new `commit` line and nothing else changed: no other display list holds an `r`. The display list gains the letter `r` (`docs/display-log.md`), and the presentation interface 1.9 its bit `DISPLAY_MODEL_DRAW_NEW_SHADOW`. The core gate's raster vectors gain `view-shadow-again`, not held out; its other vectors are those of v84. Its kit is the next `interfaces` tag after v167.
- `reference-traces-v86` (#1604): the 128 scenarios of v85 and three that show interface rules no stored list held: `ui-message-keys` (the message log's keys 228 and 237 with lines in the log, and the options menu's game speed slider at its end, 21, which asks for 20 and prints `Game Speed  +10`), `ui-view-place` (a build placement after the console's `view` command with line of sight on) and `ui-score-panel` (the score option, the ranks closed after a defeat with the panel up, the build menu's page steps, and the options menu's Cancel after a slider move); `ui-build-place` gains a display list, a refused site and the right button's end of order mode 14. The view 2.8 gives every unit's mode bits (2.7) and the height of a `MobileBuild` or `VTOL_MobileBuild` order (2.8), and the presentation interface 1.10 gains `PictureFromTarget` and `RestoreSpeed`. Of the 128, every stored trace has new digest and `view` columns and the same `state` column, and every stored view and every `presentation.bin` is new (every line of `reference/recordings.txt` for a `presentation.bin` changes). Their scope digests, UI logs, sound logs, events, interface commands, display digests, display lists, frames, setup logs and saves are unchanged, except that `ui-build-place`'s UI log, sound log, display digest and `scopes.txt` gain its new steps. Each stored trace has a new `commit` line and the same `fpu_control_word` line. The core gate's raster vectors gain the four scenarios with new frames, `ui-build-place`, `ui-message-keys`, `ui-score-panel` and `ui-view-place`, two of them held out (`data/raster_heldout.csv`); its other vectors are those of v85. Its kit is the next `interfaces` tag after v169.
- `reference-traces-v87` (#1606): the 131 scenarios of v86 and `ui-held-timers` (game type 3: with the score option on, a kill whose kill and loss flashes decay; in the share dialog the player list held below and above its edge, and the metal slider's more end held past its 15 steps, after which a click on a player and on OK gives the metal it chose), with its digests, UI log, sound log, events, display digest, presentation recording, frames, views, display list and interface command log. In a test-mode run the decay of the score panel's flashes, the scroll of a list box past its edge and the repeat of a held slider end button now read the frame clock (`docs/display-log.md`). Of the 131, each stored trace has new `commit` and `fpu_control_word` lines and nothing else changed; their other stored data, saves included, is that of v86. The core gate's raster vectors gain `ui-held-timers`, not held out; its other vectors are those of v86. Its kit is the next `interfaces` tag after v171.
- `reference-traces-v88` (#1628): the 132 scenarios of v87. The view 3.0 gives presentation the controller's units while the controller is not the viewer: every live unit of the controller's in `units` (`VIEW_RELATION_UNSEEN` marks those the viewer may not draw), the controller's stored metal and energy and its alliances, and its eye on each cell of `sight` (`VIEW_SIGHT_CONTROLLER_EYE`, `docs/view.md`). `ui-view-place` runs 150 ticks in place of 130: a Core solar collector comes at tick 116, and a click on it in build mode at tick 130 is accepted, on top of it: the controller has no eye on the site, so the build site test passes over what occupies it. Of the 132, every stored trace has new digest and `view` columns and, but for `ui-view-place`, the same `state` column; every stored view and every `presentation.bin` is new, and the views of the other scenarios differ only in the version. `ui-view-place`'s views, scope digests, UI log, sound log, events, display digest and interface command log gain the controller's units and the new steps. The other scenarios' scope digests, UI logs, sound logs, events, display digests and interface commands, and all display lists, frames, setup logs, saves and core gate vectors, are those of v87. Each stored trace has a new `commit` line and the same `fpu_control_word` line. The commit line names bbcee341a (`record/1628-2`: cc83ebf8c, the commit v87 names, with the view 3.0 fill alone). Its kit is the next `interfaces` tag after v173.
- `reference-traces-v89` (#1603), recorded from `record/1603-2` (f111dead8: `record/1628-2`, the commit v88 names, with #1616 merged on top): the 132 scenarios of v88 and two that show display list rules no stored list reached: `view-picture-again` (a plant first in the drawing order with 154 more units and structures on screen: the shadows go off, the next frame fills the picture memory to 584 bytes short of its end, and Undo Changes turns the shadows on, so the plant's new shadow takes its kept picture's room and 3.1c makes the picture again, the display list's new draw letter `p`) and `view-shadows-off` (the in-game options turn the shadows off and the menu closes, so every model item carries `n`), with their digests, UI logs, sound logs, events, interface commands, display digests, presentation recordings, frames, views and display lists. The display list names a surface made in a frame that freed one of the same name after drawing on it `#n` (`docs/display-log.md`, "Names"), and writes `n` on every model item drawn with no shadow, the shadow options included. Of the 132, the display digests, scope digests and `scopes.txt` of `ai-squads`, `frontend-endgame`, `frontend-skirmish`, `ui-click-select`, `ui-dialogs`, `ui-drag-select`, `ui-groups`, `ui-score-panel`, `ui-scroll-groups`, `view-bars-builds`, `view-overlays` and `view-shadow-again` are new, and so are the display lists of the seven of them with one (`ui-click-select`, `ui-dialogs`, `ui-score-panel`, `ui-scroll-groups`, `view-bars-builds`, `view-overlays` and `view-shadow-again`): a `#n` name, and in `view-shadow-again` also the `n` of the frames drawn while the shadows are off. Their digests, UI logs, sound logs, events, interface commands, frames, views, setup logs, saves and `presentation.bin` files are unchanged. Each stored trace has a new `commit` line, and those of the 132 have `fpu_control_word 0x9001F` for `0xD001F` (the recording machine's x87 control word). The presentation interface 1.11 gains `DISPLAY_MODEL_DRAW_NEW_PICTURE`. The core gate's raster vectors gain the two new scenarios, `view-shadows-off` held out (`data/raster_heldout.csv`); its other vectors are those of v88. Its kit is the next `interfaces` tag after v174.
- `reference-traces-v90` (#1622): the 134 scenarios of v89 with their digests, sounds, UI logs, events, frames, views, saves and presentation recordings unchanged (the traces are still those recorded from f111dead8), and the core gate's vectors of v89 with new ones added and none changed (`docs/core-gate.md`): the raster-made group's 6 new vectors (26 in all), `reference/core/raster-made.json` and `reference/core/raster-made/`, and the frames they are judged against in `reference/rastermade/frames/`: `model-structure-shadow-again`, `model-structure-picture-again`, `polygon-side-turns-back`, `quad-side-turns-back`, `model-noz-cache-build` and `shard-flat`. Its kit is `interfaces-v177`.
- `reference-traces-v91` (#1613): the 134 scenarios of v90. A repair patrol's `Reclaim` and `VTOL_Reclaim` orders now have their height zeroed, so `Order.pos.y` and `PathOrder.pos.y` are hashed for every kind, and the view gives every order's `y` (view 3.1). Recorded from `record/1613-3` (8fe9318c3: f111dead8, the commit v89 and v90 name, with #1629's two commits and the view 3.1 line of #1643). Each stored trace has new digest and `view` columns and a new `commit` line, and the `state` column is new in 83 of them. All 167 views and the 134 presentation recordings are new. Their other stored data (saves, which decode equal, and UI, sound, event, command, display and setup logs, display lists, frames) is that of v90, as are the core gate's raster and raster-made vectors. Its kit is the next `interfaces` tag after v178.
- `reference-traces-v92` (#1614): the 134 scenarios of v91. A `console` line no longer moves the cursor: the harness puts back the cursor's world point, cell and hover feature once the line has run. The reference harness logs `PLAYERS_COMPACT_RANKS` when a player's rank went down between steps, and a recording's header and inputs carry the debug-keys bit (presentation 1.12, recording version 4). Recorded from `record/1614-3` (9401a0f0a: 8fe9318c3, the commit v91 names, with #1631's two commits). Each stored trace has a new `commit` line and nothing else changed. All 134 presentation recordings are new (version 4). The display digests of the 54 scenarios with a `console` line or `debug_keys 1` change, as do 26 of their display lists, and `ui-score-panel`'s interface commands gain `151 PLAYERS_COMPACT_RANKS unit -`. Their other stored data (saves, which decode equal, and UI, sound, event and setup logs, frames, views) is that of v91, as are the core gate's raster and raster-made vectors. Its kit is the next `interfaces` tag after v180.
- `reference-traces-v93` (#1623), recorded from `record/1623` (d0e0c46fd: `record/1614-3`, the commit v92 names, with #1650's reference commit): the 134 scenarios of v92 and two that show the draw options of a structure's picture: `view-shading-off` and `view-anti-alias-off` (the options menu's Shading and Anti-Alias buttons, with a frame stored before and after the click), with their digests, UI logs, sound logs, events, interface command logs, display digests, display lists, presentation recordings, frames and views. The display list marks a `model` item with `s` by `l` while the shading option is off and by `a` while the anti-alias option is off, on every such item and not only on those that make a picture (`docs/display-log.md`); with both options on, every stored list is that of v92. The presentation interface 1.13 gains `DISPLAY_MODEL_DRAW_NO_SHADING` and `DISPLAY_MODEL_DRAW_NO_ANTI_ALIAS`. Each stored trace has a new `commit` line, and `fpu_control_word 0xD001F` for `0x9001F` (the recording machine's x87 control word, both of which pass). Every other stored line of the 134 scenarios, and their saves (kept as stored), UI logs, sound logs, events, interface commands, display digests, display lists, frames, views, setup logs and recordings, are those of v92. The core gate's raster vectors gain the two new scenarios, `view-shading-off` held out (`data/raster_heldout.csv`); its other vectors are those of v92. Its kit is the next `interfaces` tag after v181.
- `reference-traces-v94` (#1662), recorded from `record/1662` (d5251977f: `record/1623`'s d0e0c46fd, the commit v93 names, with the reference commit that masks the build menu's page bits): the 136 scenarios of v93. The build menu's bit and its page, bits 22 to 25 of a unit's `flags` (the bit that says the unit shows its build menu rather than its orders, and the page number), are view state like the selection and its visit mark: only the presentation reads them, the tick never does, and no command carries a page step, so a run played from its command log stays on the page it started on. The `Unit` table's mask on `flags` is now 0xfc3fff2f (`data/trace_schema.json`), so no row hashes them, and `ui-score-panel` played from its command log gives its own traces. The view already left them out, so the `view` column of every stored trace, the views and the presentation recordings are those of v93. The digest and `state` columns change at every tick in 130 of the 136 scenarios (the units that start with a build menu of more than one page have the bits set), and stay as they were in the six mission scenarios `mission-defeat`, `mission-defeat-all-units`, `mission-defeat-of-type`, `mission-defeat-passes-x`, `mission-radius` and `mission-victory`; each stored trace has a new `commit` line. Every other stored line, and the saves (kept as stored: the re-made ones decode equal), UI logs, sound logs, events, interface commands, display digests, display lists, frames, views, setup logs and recordings, are those of v93, as are the core gate's vectors but for the `hash` group: its `rows` results change in seven vectors (`edges-economy-targeting-200`, `orders-attack-nomove-1`, `orders-air-fights-700`, `orders-guard-attacked-300`, `meteors-earthquake-102`, `blocks-reordered` and `pathfinder-no-section-17`), since a row hashes the dump with the schema's mask, and the other vectors and groups are those of v93. The trace format is still `bt-trace 10`. Its kit is the next `interfaces` tag after v182.
- `reference-traces-v95` (#1597), recorded from `record/1662` (d5251977f: the commit v94 names, with no reference change of its own): the 137 scenarios, the 136 of v94 and `view-follow-held-shot` (a selected Big Bertha followed by the camera fires one shell: the camera follows the shell, then stays where it lands for the shell's hold time, 150 ticks and 4 frames), with its digests, UI log, sound log, events, display digest, presentation recording, frames, views, display list and interface command log. The other scenarios' stored files are those of v94, and the three saves are kept as stored (the re-made ones decode equal). The core gate's raster vectors gain `view-follow-held-shot`, not held out; its other vectors are those of v94. Its kit is the next `interfaces` tag after v183.
- `reference-traces-v96` (#1669, #1671): the 137 scenarios of v95. View 3.2 fills `ViewOrder.buildDefIndex` for every order with flag 0x100 (a factory's queued build, a stockpile order) and adds `followShot`, `followHold`, `followX`, `followY` and `followZ` to `PlayerView`, the point the camera follows while it follows a shot (`docs/view.md`), so `sizeof(PlayerView)` is 17393816. Recorded from `record/1669` (317bcf2f7: d5251977f, the commit v95 names, with the view 3.2 fill alone). Each stored trace has new digest and `view` columns and a new `commit` line, with the same `state` column; every stored view and presentation recording is new and the three saves are re-made. Their other stored data (UI, sound, event, command, display and setup logs, display lists, frames) is that of v95, as are the core gate's vectors. Its kit is the next `interfaces` tag after v185.
- `reference-traces-v97` (#1676), recorded from `record/1669` (317bcf2f7, the commit v96 names, with no reference change of its own): the 151 scenarios, the 137 of v96 and fourteen that reach the interface's rules no earlier one did: selections of more than 64 units (`ui-big-selection`, `ui-big-selection-b`), the unit info dialog (`ui-unit-info`), the build pages of the download entries (`ui-download-pages`), the options pages (`ui-options-speed-undo`, `ui-options-visual-restore`, `ui-options-sound-pages`, `ui-options-music-page`), the share dialog with the Watching option on (`ui-share-flag`), the watch notice and prompt (`ui-watch-notice`, `ui-watch-prompt`), the restart dialog (`ui-restart-dialog`), a still mouse after the menus (`frontend-still-mouse`) and input after a load (`load-input`), with their digests, UI logs, sound logs, event logs, command logs, display digests, display lists, frames, views and presentation recordings. Every stored trace, view, frame and recording of the 137 is that of v96. Its kit is the next `interfaces` tag after v186.
- `reference-traces-v98` (#1680, #1681), recorded from `record/1680` (9729f0d9a: `record/1669`'s 317bcf2f7, the commit v97 names, with the reference commit that logs `PLAYERS_SET_WATCHING`): the 152 scenarios, the 151 of v97 and `ui-ctrl-window` again (two key events of one frame window reach the game while it is paused: Ctrl is read as the frame leaves the window, so a group is made or not), with its digests, UI log, sound log, event log, command log, display digest, presentation recording and scopes. The Control dialog's Watching button now publishes `PLAYERS_SET_WATCHING` (players 5.5, presentation 1.14) in place of writing the flag itself, and the reference logs the same event through its harness: `ui-share-flag` and `ui-watch-prompt` gain the line `18 PLAYERS_SET_WATCHING unit - player 0 watching 1` in their command logs. Every stored trace has a new `commit` line with the same digests, and every other stored file of the 151 is that of v97 (the three saves are re-made and decode equal). Two vectors of the core gate's `host` group, `class_word_condition` and `class_word_condition_base` (`reference/core/host/`), replay a players recording and take its `subsystem players 5.5` line; their calls and values are unchanged. Its kit is the next `interfaces` tag after v187.
- `reference-traces-v99` (#1690), recorded from `record/1680` (9729f0d9a, the commit v98 names, with no reference change of its own): the 154 scenarios, the 152 of v98 and two that reach the frontend's and the interface's rules no earlier one did: the options panel's music page opened from the menus and the new game screen's side and difficulty kept through Previous Menu and put back by the skirmish screen (`frontend-menu-settings`, a menus-started skirmish), and the options panel's speed page in watch mode, where the Game slider, Undo Changes and Restore Defaults ask for no speed (`ui-watch-speed`), with their digests, UI logs, sound logs, event logs, command logs, display digests, setup log, display list, frames, views and presentation recordings. Every stored trace, view, frame and recording of the 152 is that of v98. The core gate's raster vectors gain `ui-watch-speed`, not held out. Its kit is the next `interfaces` tag after v191.
- `reference-traces-v100` (#1695), recorded from `record/1695` (aa5cc34f8: `record/1680`'s 9729f0d9a, the commit v99 names, with the reference commits of the issue): the 155 scenarios, the 154 of v99 and `frontend-endmission` (New Campaign and Start from the main menu, `iwin` at tick 30, a key press on the glamour screen, Start while the bars grow, Previous, Difficulty and Main Menu: 30 ticks), with its digests, setup log, UI log, sound log, event log, command log, display digest and presentation recording. In test mode the campaign briefing's panorama and planet read the frame clock, so a run drawn from the menus repeats, and the font of a GUI list gadget is named in the display list (it was `?`, which a replay could not load). The modern build no longer records the events a mission load publishes after the match is over (`docs/commands.md`, section 1), so neither build has a record of the three `WIND_METEORS_DISABLE` and `WIND_METEORS_PARAMS` pairs that the loads of the next missions publish after tick 30. A `game_type 1` scenario registers the data archives before it loads its campaign, so the missions of `Arm Campaign` load. Every stored trace has a new `commit` line with the same digests, and every other stored file of the 154 is that of v99 (the three saves are re-made and decode equal). Its kit is the next `interfaces` tag after v192.
- `reference-traces-v101` (#1709), recorded from `record/1695` (aa5cc34f8, the commit v100 names, with no reference change of its own): the 156 scenarios, the 155 of v100 and `ui-pending-keys` (a finished Arm lab selected, then the game paused twice: the page key `.` made by the frame that runs the last tick opens the lab's second page and the full draw of that page drops `,`, the code the first stopped frame made; `Ctrl+1` and `Ctrl+2` in the same window make groups 1 and 2 in the order of their keys; and the digits `9`, which a lab with three pages does not take, and `3`, which opens its page 2: 60 ticks), with its digests, UI log, sound log, event log, command log, display digest and presentation recording. Every stored trace has the same digests and `commit` line as in v100, and every other stored file is that of v100. Its kit is the next `interfaces` tag after v195.
- `reference-traces-v102` (#1715): the 156 scenarios of v101 with their digests, sounds, UI logs, events, frames, views, saves and presentation recordings unchanged, and the core gate's vectors of v101 with new ones added and none changed (`docs/core-gate.md`): the raster-made group's 16 new vectors (42 in all), `reference/core/raster-made.json` and `reference/core/raster-made/`, and the frames they are judged against in `reference/rastermade/frames/`: `model-letters-l`, `model-letters-lz`, `model-letters-a`, `model-letters-az`, `model-letters-la`, `model-letters-laz`, `model-again-r-noz-1`, `model-again-r-z-1`, `model-again-p-noz-1` to `-3`, `model-again-p-z-1` and `-2`, `model-k-other-path`, `model-k-over-cargo` and `model-letters-build`. Its kit is the next `interfaces` tag after v198.
- `reference-traces-v103` (#1735): the 156 scenarios of v102 with their digests, sounds, UI logs, events, frames, views, saves and presentation recordings unchanged, and the core gate's vectors of v102 with new ones added and none changed (`docs/core-gate.md`): the raster-made group's 4 new vectors (46 in all), `reference/core/raster-made.json` and `reference/core/raster-made/`, and the frames they are judged against in `reference/rastermade/frames/`: `model-k-path-live`, `model-k-path-sea`, `model-k-cargo-path` and `model-cargo-drops-shadow`. Its kit is the next `interfaces` tag after v201.
- `reference-traces-v104` (#1719): the 156 scenarios of v103 with their digests, sounds, UI logs, events, frames, views, saves and presentation recordings unchanged, and the core gate's vectors of v103 with eight new ones in the host group (`docs/core-gate.md`): `load_alloc_in_load`, `load_alloc_in_load_tick_0`, `load_alloc_outside_load`, `load_alloc_full`, `load_alloc_full_unsigned`, `load_alloc_full_after`, `load_data_written` and `load_data_load_write`, with their fixture modules in `reference/core/host/`. The seam call recordings of `tests/replay/` are made again: each starts with the calls of the load slots of its subsystem, in the order of the load, with the files they read as name, size and sha256 (`docs/replay-format.md`, "Load slots"), so a module is judged on its load by the recordings route as `docs/core-gate.md`, "What judges a load", says: on the block it writes, its imports in order, the payloads of its `Emit`, its draws from the load stream and its results, and not on the bytes of the load region or on what `LoadAlloc` returns. Its kit is the next `interfaces` tag after v202.
- `reference-traces-v105` (#1746): the 156 scenarios of v104 with their digests, sounds, UI logs, events, frames, views, saves and presentation recordings unchanged, and the core gate's vectors of v104 unchanged. Four inputs of the load that had no contract now have one (`docs/schedule.md`, "The load", "What the steps promise"), and the seam call recordings of `tests/replay/` that a change of them reaches are made again: the map's feature types are loaded by `features.LoadFeatureType` (features 5.2), which `los_radar.LoadTntMap` calls once for each name of the map file (features' load recordings hold the calls, los_radar's `ui-share-chat` the 7 imports of its load, and `InitFeatureAnimPool` reads nothing of its argument); `units.LoadUnitTypes` reads the record names of `gamedata\sound.tdf` itself (units' load recording `orders-guard-reclaim` gains the file line of that file); and `weapons.LoadWeaponTypes` numbers `sound`, `soundHit` and `soundWater` from a list of sounds that it builds itself from `gamedata\allsound.tdf` and the weapons' sound files (weapons' load recording `console-features` gains the file line of `allsound.tdf`). `Game.pendingSaveStore` stays outside the contract: a module's load takes the branch of no saved game. Its kit is the next `interfaces` tag after v203.
- `reference-traces-v106` (#1755): the 156 scenarios of v105 with their digests, sounds, UI logs, events, frames, views, saves and presentation recordings unchanged, the core gate's vectors of v105 unchanged, and the seam call recordings of `tests/replay/` unchanged. What changes is how a recording is judged: the replayer runs a module's own load slots before the first call of a recording that has `load cob` lines and no `LoadScript` call, and judges a pointer into a table a module built with `LoadAlloc` by which fields share it (`docs/replay-format.md`, "A module's own load"). The manifest, `wasm/modules.json`, lists `LoadAlloc` for each module with load slots and the `files` calls of the modules that read a file themselves. Its kit is the next `interfaces` tag after the kit of v105.
- `reference-traces-v107` (#1752): the 156 scenarios of v106 with their digests, sounds, UI logs, events, frames, views, saves and presentation recordings unchanged, and the core gate's vectors of v106 unchanged. `features.InitFeatureAnimPool`, `features.PlaceMissionFeatures` and `features.StampFeatureMetal`, which `los_radar.LoadTntMap` calls and which were engine-load slots with no recording, are load slots of features (`interfaces/features.h` 5.2, `wasm/modules.json`), and features' load recording `mission-build-unit` is made again with their calls: the 2048 spots and the pseudo-unit of the pool with its two allocations and the heads of the three lists, the placing of the mission's features with the type it loads (type 17, `IceMetal03`) and its cells, and the metal written under 10 features of 3 × 3 cells (`docs/replay-format.md`, "Load slots"). The pointer a module reads in the record `mission.GetMissionFeature` fills is an address in the block (`docs/module-abi.md`, 7.2). Its kit is the next `interfaces` tag after v209.
- `reference-traces-v108` (#1753): the 156 scenarios of v107 with their digests, sounds, UI logs, events, frames, views, saves and presentation recordings unchanged, and the core gate's vectors of v107 unchanged. The seam call recordings of `tests/replay/` are unchanged except one: units' load recording `orders-guard-reclaim` (`tests/replay/units/orders-guard-reclaim.txt`) is made again with the calls `units.LoadUnitTypes` makes to `orders.MissionTypeFromName` (278 `i orders.MissionTypeFromName` lines) and with `r` lines for the fields `UnitDef.side`, `UnitDef.aiWeight` and `UnitDef.maxThisUnit` in the record of the load (`docs/replay-format.md`, "Load slots"). Its kit is the next `interfaces` tag after v211.
- `reference-traces-v109` (#1747): the 156 scenarios of v108 with their digests, sounds, UI logs, events, frames, views, saves and presentation recordings unchanged, the seam call recordings of `tests/replay/` unchanged, and the core gate's vectors of v108 with four new ones in the host group (`docs/core-gate.md`, "host") and none changed: `load_alloc_exact`, `load_alloc_full_by_one`, `load_alloc_again` and `load_data_written_again`, with their fixture modules and recordings in `reference/core/host/`. The host resets the load region when a match's load begins (`docs/module-abi.md`, section 18.4): a recording's call at tick `-` or 0 after a call at a tick of 1 or more is the load of the next match (`docs/replay-format.md`, "Lines"), and the two `_again` vectors replay two. Its kit is the next `interfaces` tag after v212.
- `reference-traces-v110` (#1818): the 158 scenarios, the 156 of v109 and two new ones, `mission-cheats-locked` (a Battle Tactics mission whose chat line types `+los` and `+mapping` with no cheat code first, so the match is the same as without them) and `frontend-cc-mission` (the menus to Core Contingency mission 1, a campaign whose name ends in a space), each with its digests, sounds, UI log, events, display digests, setup log and presentation recording; the 156 scenarios of v109 with their stored data unchanged, the seam call recordings of `tests/replay/` unchanged, and the core gate's vectors of v109 unchanged. Its kit is the next `interfaces` tag after v224.
- `reference-traces-v111` (#1818): the 161 scenarios, the 158 of v110 and three new ones, `ui-exit-to-menu` (the exit menu's Exit to Menu asks to surrender), `ui-unit-info-picture` (F1 over units opens the unit info dialog with its picture) and `ui-console-unit-at-cursor` (a `+armcom` line typed through the chat line creates the unit under the cursor, which a click selects), each with its digests, sounds, UI log, events, display digests and presentation recording; the 158 scenarios of v110 with their stored data unchanged, the seam call recordings of `tests/replay/` unchanged, and the core gate's vectors of v110 with two new raster vectors (54 to 56). The commands of `ui-console-unit-at-cursor` are left out of the commands judgement (#1840, `UNITS_CREATE`), and the display frames the replay cannot draw of `ui-exit-to-menu` are left out of the display replay (#1841). Its kit is the next `interfaces` tag after v226.
- `reference-traces-v112` (#1827): the 163 scenarios, the 161 of v111 and two new ones, `mission-core-tanks` (Core Campaign mission 1, four of the player's Core tanks ordered to move, so a tank's model turns with its heading) and `mission-cc-skeeters` (Core Contingency mission 1, whose campaign name ends in a space and is written in double quotes in the scenario, two Skeeters made for the player and moved with turns), each with its digests, sounds, UI log, events, display digests and presentation recording. The traces of all 163 scenarios name one reference commit, `record/1827-3` (433a2b76f), so their headers differ from v111's in the commit line only; the saves, the presentation recordings, the seam call recordings of `tests/replay/` and the core gate's vectors of v111 are unchanged. A scenario's `campaign` value between double quotes is read exactly (`docs/scenario-format.md`, 3.3). Its kit is the next `interfaces` tag after v229.
- `reference-traces-v113` (#1826): the 167 scenarios, the 163 of v112 and four new ones that play at larger screen sizes, `screen-hover-1600`, `screen-options-1600`, `screen-options-1024` and `screen-panels-1024`, each with its digests, sounds, UI log, events, display digests, frames, views, display lists and presentation recording (60 scenarios have frames, views and display lists). The traces of all 167 scenarios name the reference commit `433a2b76f`, the commit of v112, so their headers are those of v112; the other scenarios' stored data, the seam call recordings of `tests/replay/` and the core gate's vectors but for the new raster vectors of the four frame lists are unchanged. Its kit is the next `interfaces` tag after v231, `interfaces-v232`.
- `reference-traces-v114` (#1854): the 169 scenarios, the 167 of v113 and two new ones, `ui-chat-right-click` and `ui-groups-switchalt`, each with its digests, sounds, UI log, events, display digests and presentation recording. The traces of all 169 scenarios still name the reference commit `433a2b76f`, so their headers are those of v113; the other scenarios' stored data and the seam call recordings of `tests/replay/` are unchanged, and the core gate's vectors are those of v113 with one batch of raster vectors added for `ui-chat-right-click`. Its kit is `interfaces-v234`.
- `reference-traces-v115` (#1870): the 170 scenarios, the 169 of v114 and one new one, `screen-chat-1024` (1024 by 768, game type 3 with a remote ally: the chat line, the tab menu and the share dialog opened from the keyboard and shown open in the frames of ticks 15, 30 and 45, each layer at a negative `ypos`), with its digests, sounds, UI log, events, display digest, frames, views, display list and presentation recording. The traces of all 170 scenarios still name the reference commit `433a2b76f` (`record/1827-3`), so their headers are those of v114; the other scenarios' stored data and the seam call recordings of `tests/replay/` are unchanged, and the core gate's vectors are those of v114 with one batch of raster vectors added for `screen-chat-1024`. Its kit is `interfaces-v236`.
- `reference-traces-v116` (#1874): the 170 scenarios of v115 and their stored data unchanged, and the core gate's vectors of v115 with new ones added and none changed (`docs/core-gate.md`, "loader and fuel"): in `loader`, the canonical-NaN rule of `docs/module-abi.md` section 3.3, a module that wraps every float operation of its list (`nan_wrapped`), one with nothing to wrap (`nan_needs_no_wrap`), nine refused as `nan_unwrapped` (`nan_refused_*`) and the check's place in the loader's order (`nan_order_*`). `loader/nan.wasm`, the module of `nan_canonical`, is rebuilt with the canonical-NaN pass, with its results unchanged (`data/frozen_interfaces.csv`). Its kit is the next `interfaces` tag after v236.
- `reference-traces-v117` (#1770): the 170 scenarios of v116, recorded again from the reference commit `record/1770-3` (e6b818765), so every trace's header names that commit and differs from v116's in the commit line only, and the digests are unchanged. The sound logs log the game's music and narration requests (presentation 1.18, `docs/sound-log.md`, "Kinds"): 14 of them gain `music_category`, `music_track` and `narration` lines, and the `scopes.txt` of those 14 presentation recordings count and digest them. In a test-mode run the music samples the battle's activity by the frame clock (`docs/scenario-format.md`, "The music's mood"), so the mood requests of a long match repeat from run to run. The saves decode equal to v116's, and the other stored data, the seam call recordings of `tests/replay/` and the core gate's vectors are unchanged. Its kit is the next `interfaces` tag after v239.
- `reference-traces-v118` (#1885): the 170 scenarios of v117, recorded again from the reference commit `774d090e9` (#1901), so every trace's header names that commit and differs from v117's in the commit line only, and the digests are unchanged. The sound logs log the game's music stop, pause, resume and volume requests (presentation 1.19, `docs/sound-log.md`, "Kinds"): all 170 gain `music_volume` lines (214 in all, the first at tick 0), 9 of them gain `music_stop` lines (14 in all), no stored run pauses or resumes the music (every run has no disc in the drive), and no other line changes; the `scopes.txt` of all 170 presentation recordings count and digest them. The saves decode equal to v117's, and the other stored data, the seam call recordings of `tests/replay/` and the core gate's vectors are unchanged. Its kit is the next `interfaces` tag after v242.
- `reference-traces-v119` (#1889): the 171 scenarios, the 170 of v118 and one new one, `frontend-console-music` (the skirmish the menus start, as in `frontend-skirmish`, then the console's `cdplay 5`, `cdstop`, `musicmode 4`, `musicmode 0`, `musicmode 2` with `cdstop` in the same tick, and `cdplay 0`), with its digests, sounds, UI log, interface command log, events, display digest, setup log and presentation recording. All 171 are recorded from the reference commit `626e0a63a` (#1911), so every trace's header names that commit and differs from v118's in the commit line only, and the digests are unchanged. The sound logs' `music_category` lines give the request's `fade` in the volume field (presentation 1.20, `docs/sound-log.md`, "Kinds"): the 30 lines of the 14 sound logs that hold them change in that field, and no other line changes. The presentation recordings hold the reference's `PRESENTATION_INPUT_TRACK_END` inputs (`docs/presentation-gate.md`, "The music's fades"): 19 in 9 recordings of v118's scenarios and 2 in `frontend-console-music`, and the console's music commands as the host events `PRESENTATION_INPUT_MUSIC_MODE`, `_MUSIC_PLAY` and `_MUSIC_STOP` (only in `frontend-console-music`); the `scopes.txt` of the 14 count and digest the changed lines. The saves decode equal to v118's, and the other stored data, the seam call recordings of `tests/replay/` and the core gate's vectors are unchanged. Its kit is the next `interfaces` tag after v245.
- `reference-traces-v120` (#1925): the 175 scenarios, the 171 of v119 and four new ones of the music: `frontend-music-undo` (the music page's Undo Changes and the options' Cancel with 16 tracks, in the menus and in the skirmish they start, whose options pause and resume the music), `frontend-music-orders` (the playback orders Random, Repeat, Play All and Random again before a match's load and the console's `cdplay 0`, and Stop with the order Repeat), `ui-options-music-no-tracks` (the music page in a session with no tracks: track 0's type, Undo Changes, the disc buttons and Cancel) and `frontend-krogoth-glamour` (the briefing's Shut Up pressed twice and the glamour screen of Krogoth Encounter), each with its digests, sounds, UI log, interface command log, events, display digest and presentation recording, the three menu sessions with their setup logs, and the three with a `frames` line with their display lists, frames and views. They are recorded from the reference commit `626e0a63a`, as v119's are, and the 171 of v119 are unchanged. The core gate's `raster` group gains the vectors of the three with frames (`frontend-music-undo` held out), and the access data of the four are stored (`data/access*/`), with the tables over 175 scenarios and the seven defer groups played on the four (trace equal, `defer_held` 0, `defer_third_stores` 0). Its kit is `interfaces-v252`, on its commit.
- `reference-traces-v121` (#1880): the 175 scenarios of v120 and their stored data unchanged, and the core gate's vectors of v120 with one added and none changed (`docs/core-gate.md`, "loader and fuel"): in `loader`, `nan_vector_integer`, a wrapped module whose only vector code is integer (an `i32x4.add`) and which has no vector float operation, loads, and a call into it returns the in-repo engine's value. Its kit is `interfaces-v255`, on its commit.
- `reference-traces-v122` (#1949): the 175 scenarios of v121 and their stored data unchanged, and the core gate's vectors of v121 with twenty added and none changed (`docs/core-gate.md`, "loader and fuel"): in `loader`, one `nan_refused_<shape>_relaxed_<op>` for each relaxed SIMD operation, which `docs/module-abi.md` section 3.3 now refuses (the twelve integer ones as relaxed SIMD operations, the eight float ones as vector float operations, as before), each a `load` refused as `nan_unwrapped`. Its kit is the next `interfaces` tag after v258, on its commit.
- `reference-traces-v123` (#1948): the 178 scenarios, the 175 of v122 and three new ones for the clean room's leftovers: `ui-console-wildcard-edge` (`+armfa*` typed through the chat line with the pointer near the right edge of The Pass, so that its second and third units start again at the left of the map), `console-sealevel-cursor` (console lines of one tick that change the sea level and the cell's feature that the next line's cursor reads) and `frontend-side0-after-core` (the new campaign screen's Side0 picture pressed while Core is selected), each with its digests, sounds, UI log, events, display digest and presentation recording, the two with `input` lines with their interface command logs, and `frontend-side0-after-core` with its setup log. They are recorded from the reference commit `626e0a63a`, as v122's are, and the 175 of v122 are unchanged. `console-sealevel-cursor` is judged in the core's verdict, and the other two join the core gate's play group for a core with the presentation module. The access data of the three are stored (`data/access*/`), with the tables over 178 scenarios and the seven defer groups played on the three (trace equal, `defer_held` 0, `defer_third_stores` 0). The core gate's vectors of v122 are unchanged. Its kit is the next `interfaces` tag after v259.
- `reference-traces-v124` (#1955, #1957): the 178 scenarios of v123 and their stored data unchanged, and the core gate's vectors of v123 with 53 added and one changed, for the engine module's kit gaps (`docs/core-gate.md`, "rand", "events" and "host"). In `rand`, three added: `stream-invalid` (a stream other than 0 and 1 returns 0 and steps no word, which the reference now does: before, stream 2 stepped the block head's size word), `long-load` and `load-reseed-keeps-main`. In `events`, nineteen added (an absent queue or arena in either mode, the arena's sizes, rounding and fill, the load brackets' nesting, kind 2 and `LoadEnd` at depth 0) and `mode-switch` changed: it no longer sets the mode a second time, since a run's mode is set once at its start and never changes. In `host`, thirty-one added: the `SimFree` and `SimRealloc` refusals outside the block and the `SimRealloc` rows, `RecordSimEvent` of kinds 0 and 24 and the order of its checks, the block size word and the out-of-memory text with a block size given to `replay` (a new third argument), the pointer arguments of `SimAllocTagged` and the network calls, `Emit` of kind 80 from a module that does not publish it, and the allocator vectors on players fixtures. Its kit is the next `interfaces` tag after v261.
- `reference-traces-v125` (#1959): the 178 scenarios of v124 and their stored data unchanged, and the core gate's vectors of v124 with four added and none changed, for the world views answered by the engine module (`docs/core-gate.md`, "loader and fuel" and "host"). In `loader`, `table_slots_past_range`: a module's slots past `table_slots` get no table entry, in its range or in another's (`docs/module-abi.md`, section 2.3), which the reference's loader now does (before, it put them in the table entries after its range when those were still empty). In `host`, `walk_empty`, `walk_end` and `walk_removed`: the unit walk of `econworld` on an economy fixture, which the core answers once a recording's import lines run out, from `r` lines that may set fields outside the slot's object sets. Its kit is the next `interfaces` tag after v262.
- `reference-traces-v126` (#1961, #1963): the 178 scenarios of v125 and their stored data unchanged, and the core gate's vectors of v125 with 13 added and none changed, for the text and frame parsers answered by the engine module (`docs/core-gate.md`, "host"; `docs/module-abi.md`, "The parsers in the engine module"). The `host` group has 111 vectors. Added: nine TDF vectors (`tdf_walk`, `tdf_values`, `tdf_string`, `tdf_select`, `tdf_not_read`, `tdf_flags`, `tdf_parse_error`, `tdf_destruct` and `tdf_reload`), `tdf_handles_full`, `build_data_path`, and two GAF vectors (`gaf_own` and `gaf_not_load_address`). The `replay` call takes a fourth argument, a files directory the replay's files service serves as loose files, and the repository stores the TDF files of that directory as `<name>.tdf.txt`. Its kits are `interfaces-v264` and `interfaces-v265`.
- `reference-traces-v127` (#1966, #1969): the 178 scenarios of v126 and their stored data unchanged, and the core gate's vectors of v126 unchanged, none added, with eight `host` fixtures changed for the setup slots that move into their modules (`docs/module-abi.md`, "The setup slots"). The `host` group has 111 vectors. Changed: the players modules beside eight `host` vectors (`players_alloc_dirty_again`, `players_alloc_tagged_size`, `players_class_word_condition`, `players_class_word_condition_base`, `players_free_chunk_reused`, `players_free_not_returned`, `players_realloc_grow` and `players_realloc_shrink_grow`, as `.wat` and `.wasm`) export the seven slots that players now exports (`InitPlayerResources`, `RebuildAIFeatureCells`, `SetupPlayerSlot`, `NewConditions`, `RegisterConditions`, `FreeConditions` and `DeleteConditions`) as empty functions, since the loader refuses a module without every export of its entry; no vector's calls or answers change. Its kit is `interfaces-v266`.
- `reference-traces-v128` (#1971): the 178 scenarios of v127 and their stored data unchanged, and the core gate's vectors of v127 with 12 added and none changed, for the world view answers of the engine module that a module of the reference reads (`docs/core-gate.md`, "host", "The world view vectors"; `docs/module-abi.md`, section 19, "What no vector judges"). The `host` group has 123 vectors. Added: five on the fixture `economy_world.wasm` (`world_scalars`, `world_players`, `world_unit_info`, `world_type_info` and `world_cell_metal`) and seven on `pathfinding_world.wasm` (`path_scalars`, `path_search_steps`, `path_is_playing`, `path_seen`, `path_unit_state`, `path_pass` and `path_walk`), each a hand-written world in `r` lines and a query for each answer. Once a recording's lines have run out the core answers every world view call but six: the three the host keeps (`Emit`, `BeginSearch` and `EndSearch`) and the three `pathworld` calls no vector judges (`MoveClass`, `LineOfSight` and `TerrainPass`, for which it gives 0 and is no oracle), a core-answered `pathworld` import names its unit and movement class arguments by slot and number (`Unit#3`, `MovementClass#2`), an import with no argument is its name alone, `r` lines may set block fields outside the slot's read set, and the `replay` call takes a fifth argument, the search steps word (`-` for no files directory before it). Its kits are the `interfaces` tags from v267.
- `reference-traces-v129` (#1999): the 178 scenarios of v128 and their stored data unchanged, and the core gate's vectors of v128 with one added and none changed, for the record selection by index that the engine module answers (`docs/core-gate.md`, "host"; `docs/module-abi.md`, section 8.1 and "The parsers in the engine module"). The `host` group has 124 vectors. Added: `tdf_select_at` (`TdfFile_SelectRecordAt`: the child of the current record at an index, of the root when none is current, and none for an index past the last child or below 0). Its kits are the `interfaces` tags from v270.
- `reference-traces-v130` (#2007): the 178 scenarios of v129 and their stored data unchanged, and the core gate's vectors of v129 with one group added and none changed, for the scenario text that the engine module's `Setup` slot reads and checks (`docs/core-gate.md`, "engine_setup"; `docs/module-abi.md`, section 19, "Setup"; `docs/scenario-format.md`, section 1). The `engine_setup` group has 25 vectors and 350 `parse` calls: the 178 stored scenarios (twelve vectors) and 172 files that the group stores, in vectors by kind of file (`parse_accepted`, `parse_keys`, `parse_duplicates`, `parse_whole`, `parse_checks` and `parse_script`, the kinds with many files in numbered vectors), each call judged by whether the file is accepted, the line the refusal names (0 for an error the whole file decides) and, for a file that sets up the match, the local player. Its kits are the `interfaces` tags from v272.
- `reference-traces-v131` (#2009): the 178 scenarios of v130 and their stored data unchanged, and the core gate's vectors of v130 with two added and none changed, for the initial missions' `%f` scanner and `_ftol` that the engine module runs (`docs/core-gate.md`, "engine_setup"). The `engine_setup` group has 27 vectors: the 25 of v130 and `fscan` (226 calls, the float that the C runtime's `sscanf` conversion `%f` stores for a text) and `ftol` (154 calls, the int `_ftol` returns for a double). Its kits are the `interfaces` tags from v274.
- `reference-traces-v132` (#1988): the 178 scenarios of v131 and their stored data unchanged, and the core gate's vectors of v131 with one group added and none changed, for the map module's bucket slots on made maps (`docs/core-gate.md`, "map_setup"; `docs/module-abi.md`, section 18.9). The `map_setup` group has 24 vectors: grids of one to many buckets, the padding records, the sea level floor, the flags of the edges, the highest neighbour value and its zero in a grid one bucket wide or high, the allocations in order, a second allocation, and `FreeBuckets` once, twice and without buckets.
- `reference-traces-v133` (#2008): the 178 scenarios of v132 and their stored data unchanged, and the core gate's vectors of v132 unchanged, with 46 vectors added to the `engine_setup` group for the plan of the setup and the load that the engine module's `Next` slot hands the host (`docs/core-gate.md`, "engine_setup", "The plan"; `docs/module-abi.md`, section 19, "Next"). The `engine_setup` group has 73 vectors, 46 of them the plan's: `plan_stored_1` to `plan_stored_30` (a `plan` call of each of the 178 stored scenarios, the digest of its lines), `plan_lists_1` to `plan_lists_15` (a `plan-list` call of 43 scenarios, one for each map and game type that sets up a match itself, the lines) and `plan_seat` (the seat 1 on `duel-great-divide`), recorded twice with the in-repo engine, whose harness logs the slot calls of the setup and the load (`-testplan`, `-testseat`). Its kit is the `interfaces` tags from v276 (`engine.h` minor 5: the `Next` slot).
- `reference-traces-v134` (#1979): the 178 scenarios of v133 and their stored data unchanged, and the core gate's vectors of v133 with 19 added to the `host` group and none changed, for the world view behaviour no vector judged (`docs/core-gate.md`, "host"; `docs/module-abi.md`, section 19, "What no vector judges"). The `host` group has 143 vectors. Added: `world_unset` (a world view call before the module holds its world view is refused), twelve hostile pointer vectors for the out pointers of `econworld.PlayerInfo`, `econworld.UnitInfo`, `econworld.TypeInfo`, `pathworld.UnitState` and the two of `pathworld.SeenSize` (an address at the memory's end and one whose answer runs past it), and `path_los` and `path_terrain`, which judge `pathworld.LineOfSight` and `pathworld.TerrainPass` on hand-written maps, with the sea level byte read next to the map flags. The trusted core answers `LineOfSight` and `TerrainPass` itself, and the glue checks the room of every world view out pointer, not only its first byte. And four for two new calls of the `host` group: `nest` (`nest_world_view_ok`, `nest_world_view_cap` and `nest_slot_cap`, on the fixture `economy_nest.wasm`: a world view call at a stack of 15 module calls runs and at 16 is refused with the cap's text, as is a slot call past it) and `fuel engine` (`engine_fuel_at_load`: the engine module's counter at load is 9223372036854775807). `SharingEnabled` in a live game, the unset world view of `pathworld` and the debug byte beside the sea level are named in `docs/core-gate.md` as outside every vector. Its kits are the `interfaces` tags from v277.
- `reference-traces-v135` (#1981): the 178 scenarios of v134 and their stored data unchanged, and the core gate's vectors of v134 with eight added and none changed, for four review findings (`docs/core-gate.md`, "loader and fuel" and "host"). In `loader`, `manifest_table_size_32m`, `manifest_table_size_max` and `manifest_table_size_over`: a `table_size` above 2^24 loads, 2147483647 is accepted and 2147483648 refused. In `host`, `fatal_two_lines` and `fatal_long` (the text of `FatalError` stops at the first line break and at 699 bytes), `record_event_negative_count` (a negative count changes nothing, which the reference's glue now does: before, it ended the run as a buffer past the memory) and `scratch_fits` and `scratch_past` (an argument copy of 311296 bytes fits the replay's scratch area, one of 311297 is a glue error). Its kit is the next `interfaces` tag after v277.
- `reference-traces-v136` (#2039): the 178 scenarios of v135 and their stored data unchanged, and the core gate's vectors of v135 with one added and none changed, for the scenario reader (`docs/core-gate.md`, "engine_setup" and "Made scenarios"): the `engine_setup` group's `parse_reader` vector and its six files, `reference/core/engine_setup/reader_*.txt`, and the same six as made scenarios of the `play` group, `reference/playmade/`, with the traces and events the in-repo engine wrote for them. Its kit is `interfaces-v280`.
- `reference-traces-v137` (#1982): the 178 scenarios of v136 and their stored data unchanged, and the core gate's vectors of v136 with 28 added to the `loader` group and none changed, for the post-MVP WebAssembly features (`docs/core-gate.md`, "Post-MVP features before the NaN check"; `docs/module-abi.md`, section 5.2): `feature_<name>` and `feature_<name>_float` for fourteen features, where atomics and threads are refused as `compile` with or without a float operation and the other twelve load, the float variant being `nan_unwrapped`. The `loader` group has 217 vectors. Its kit is `interfaces-v281`.
- `reference-traces-v138` (#1980): the 178 scenarios of v137 and their stored data unchanged, and the core gate's vectors of v137 unchanged, with six made scenarios added to the `play` group for the pathfinding module's `SetSearchScale` slot (`docs/core-gate.md`, "Made scenarios"; `docs/module-abi.md`, section 18.9): `search_scale_default` (scale 1.5, the control) and `search_scale_up`, `_down`, `_zero`, `_negative` and `_wrap` (3.0, 0.5, 0, -1.5 and 20000.0, which wraps the weights), each with the stored trace and events the in-repo engine wrote, and each differing from the control from the first search after the weight refresh at tick 150. Its kit is `interfaces-v282`.
- `reference-traces-v139` (#1986): the 178 scenarios of v138 and their stored data unchanged, and the core gate's vectors of v138 with four added to the `host` group and none changed, for the parser findings no vector judged (`docs/core-gate.md`, "host", "The parser vectors"). `tdf_root_unknown`, `tdf_current_unknown` and `tdf_load_root_unknown` judge a `TdfFile` word that names no handle (-3, read as 4294967293): each is `unknown handle 4294967293` of the import it is given to. `tdf_second_match` replays a match after a file was opened and closed in the one before: the records of the second load continue the numbering (`rec#2`, then `rec#7`). A record's layout and a cyclic tree are named in `docs/core-gate.md` as outside every vector, with the reason. Its kit is the next `interfaces` tag after v282.

The reference's save of `save-midgame` is stored in `reference/saves/save-midgame.sav` (#623), beside the
traces and the sound logs, and `tools/reference.py --check` compares each scenario's `harness.sav` with it
by decoded contents: `tools/savefile.py` lists the masked bytes, each with its offset and reason.

`bt-trace N` does not name which fields are hashed. v1 to v25 are
all `bt-trace 3`, v26 is `bt-trace 4` and v27, v28 and v29 are `bt-trace 5` and v30 is `bt-trace 6` and v31 is `bt-trace 7` and v32 and v33 are `bt-trace 8` and v34 to v46 are `bt-trace 9` and v47 to v68 are `bt-trace 10`, but v1, v2 and v3 hash different fields, so their digests are not
comparable. The hashed fields are those of `data/trace_schema.json` at the tag. What makes a new format number is in
`docs/trace-format.md`, "Format numbers".
