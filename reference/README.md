# Reference build and scenarios

`uv run tools/reference.py HEAD` builds `build/reference/HEAD/TotalA.exe`: the
current commit, with the harness in `src/harness/harness.cpp`. The game functions
the harness changes are listed in `changed.txt`. A new function called from one
of them must be defined by an object: the carve link refuses to bind an
undefined name only changed functions use to whatever the original calls at its
place (`docs/linking.md`, "The ordinary link").

## Running a scenario

The exe takes a scenario file with `-testmode`. It starts a skirmish from the
file without menus or input, plays `ticks` game ticks, and exits with status 0.
A bad scenario or a failed check exits with status 2 and a message on stderr
that names the line.

```sh
build/reference/HEAD/TotalA.exe -testmode reference/scenarios/skirmish2.txt -memset=0
WINEARCH=win64 uv run tools/playtest.py --exe build/reference/HEAD/TotalA.exe \
  --testmode reference/scenarios/skirmish2.txt     # under Wine, headless
```

The FPU check ignores the infinity-control bit, which no x87 since the 80387
uses, so both `0x9001F` and Wine's `0xD001F` pass.

## Scenario format

One `key value` per line. Blank lines and lines starting with `#` are ignored.
Numbers are decimal, `0x` hex or `0` octal. Unknown keys and values that do not
parse are errors. A later line for the same key replaces an earlier one.
Defaults are the ones in `LoadSettings`, never the registry.

| Key | Default | Meaning |
| --- | --- | --- |
| `game_seed` | 1 | Seed of the game-logic random generator |
| `crt_seed` | 1 | Seed of the C runtime `rand` |
| `view_seed` | 1 | Seed of the presentation random generator (screen shake, particles, menu effects) |
| `fpu_control_word` | `0x9001F` | Expected `_control87` value, ignoring the infinity-control bit; the run exits 2 if it differs |
| `ticks` | required | Game ticks to play (30 per second of game time) |
| `steps_per_frame` | 1 | Game ticks run between two drawn frames, 1 to 8; the traces must not depend on it, and `input` and `after_end` lines need 1 |
| `frames` | none | Ticks at which a run dumps the 8-bit frame (before the cursor) and its palette to `frames/<tick>.bin`, ascending, each from 1 to before `ticks`, at most 64; `--traces` stores them in `reference/frames/<scenario>/`; one line only |
| `save` | none | Saves the game with `SaveGameFile` to `savegame\harness.sav` in the run's game directory after the step of this tick, 1 to `ticks`; one line only |
| `load` | none | Starts from the game another scenario of the suite saved, by file stem (`load save-midgame`), instead of from the scenario's own map and players; one line only (see Loading a saved game) |
| `game_type` | 2 | 1: a mission of a campaign, 2: skirmish, 3: multiplayer without a network; one line only (see Game types) |
| `campaign` | none | Game type 1 only, and required there: the campaign file `camps/<name>.tdf`, the rest of the line (names have spaces); a value between double quotes is read exactly, the spaces before the closing quote included, and any other value loses the spaces at its end |
| `map` | required | Map name, the rest of the line (names have spaces); under game type 1 the mission's name in the campaign |
| `difficulty` | 1 | AI difficulty 0 to 2, one value for all computer players |
| `commander_death` | 1 | 1: the game ends when a commander dies |
| `mapping` | 1 | 1: terrain is blacked out until explored (the skirmish menu's "Terrain is blacked out until explored"); 0: the whole map is shown |
| `line_of_sight` | 1 | 1: line of sight is on |
| `los_type` | 1 | Line of sight type, 0 or 1 |
| `start_positions` | `fixed` | `fixed`: player N starts at position N; `random`: shuffled |
| `local_player` | the first human player, else 0 | Slot whose view the game shows; must be a slot some `player<N>.*` key names |
| `player<N>.controller` | `ai` | `ai` or `human` (a human does nothing) |
| `player<N>.side` | N mod 2 (0 is Arm, 1 is Core) | Side name from `sidedata.tdf`, any case |
| `player<N>.team` | 5 | Ally group 0 to 4; 5 is no team |
| `player<N>.color` | N | Colour index 0 to 9 |
| `player<N>.metal` | 1000 | Starting metal |
| `player<N>.energy` | 1000 | Starting energy |
| `player<N>.remote` | 0 | 1: the slot is a remote player, with no units and no computer player; needs `game_type 3`, `controller human` and a local player that is not remote |
| `player<N>.metal_storage` | none | Remote slot only: metal storage capacity, set before the step of tick 1 |
| `player<N>.energy_storage` | none | Remote slot only: energy storage capacity, set before the step of tick 1 |
| `player<N>.share_metal` | none | Slot that is not remote, and only with a remote slot in the scenario: turns metal sharing on at this level before the step of tick 1 |
| `player<N>.share_energy` | none | The same for energy |
| `player<N>.share_mapping` | none | 0 or 1: whether the slot shares its map with its allies |
| `player_slots` | the highest named slot plus one | 2 to 10: the game's player count, the slots of the skirmish menu, named or open; above every named slot, not under game type 1; one line only |
| `frontend` | 0 | 1: the run starts at the main menu and the `input` lines set up the match through the menus (see Starting at the main menu); one line only |
| `after_end` | none | 1 to 1000: the frames the run goes on for after the tick that ends the match (see Game over); one line only |

`player<N>.*` keys take N from 0 to 9. A slot exists when any key names it,
slots no key names are open, and at least 2 slots must exist. The game's player
count is `player_slots`, or the highest named slot plus one; the slots at or above it are left unset, as the
skirmish menu leaves them.

## Starting at the main menu

With `frontend 1` the harness builds no match: the game starts at the main menu, and `input 0.<frame>` lines
(the `<frame>`-th frame of the run, before tick 1) drive the menus into a battle. The keys that set the match,
and `load`, `save`, `spawn` and `order`, are errors there; `console` lines run in the battle the menus start. The intro movie and the DirectX, sound
driver and CD player dialogs are skipped.

Every run that does not load a saved game writes `setup.txt` when the match loads: the match as a scenario's
match keys, the keys at their default left out (docs/scenario-format.md on `moddable`, "The setup log").
`--traces` stores it in `reference/setup/<scenario>.txt` for each scenario with `frontend 1`.

## Loading a saved game

`load <scenario>` names a scenario of the suite by its file stem, one whose `save` line writes the save
(`reference/scenarios/load-midgame.txt` loads `save-midgame`). The exe reads `savegame\harness.sav` from its
own game directory and starts the match as the game's load screen does: it sets `pendingSaveStore` and the
summary items (`Gametype`, `Campaign`, `Side`, `Difficulty`, `Mission`, `Thumbs`, `Players`, `CommanderDeath`,
`Location`, `Mapping`, `LineOfSight`, `LineOfSightType`) as `SavedGameSelectHandler` does, then the game's own
`LoadMatch` loads the rest (`LoadPlayerControllers`, `LoadPlayers`, `LoadSavedGameState` and the load side of
each subsystem). A save that is missing or unreadable, that is not a skirmish (game type 2 only), or whose map
the game cannot load, exits 2 with a message that names `savegame\harness.sav`. No message box opens. Once the game is
loaded, the run's map name, which the presentation recording's load record and the display log's `terrain` items
carry, is the saved game's.

The saving run also writes `savegame\harness.opt`, the scenario's options table (`g_game->options`) as
`SetUpSkirmish` filled it for the saver's players. The loading run starts from that table, as a player starts from the
menu's table, and never clears it; the summary items above then overwrite the fields the save decides. A missing
`harness.opt`, or one of the wrong size, exits 2 with a message that names `savegame\harness.opt`.

- **Keys it may still set:** `game_seed`, `crt_seed`, `view_seed`, `fpu_control_word`, `ticks`,
  `steps_per_frame`, `quirks`, `quirks_tamper` and `quirks_reach`. The seeds take effect at load, as in any
  run (`LoadMatch` reseeds the generators).
- **Keys it may not set:** the save decides them, so a scenario with a `load` line that sets one exits 2 and
  names it: `game_type`, `campaign`, `map`, `difficulty`, `commander_death`, `mapping`, `line_of_sight`, `los_type`,
  `start_positions`, every `player<N>.*` key (the controllers, sides, colours, resources and alliances),
  `local_player` (the save keeps the human player). `spawn`, `order` and `console` are not accepted either (the
  scenario has no players of its own to name), and neither is `save`. `map` and the `player<N>.*` keys are
  not required.
- **The tick:** the save holds the game's tick counter (`ticks`, in the `GameTime` box that `SavePlayers`
  writes), so the loaded game continues from the saved tick. The save is made after the step of its tick, so
  the first row of the trace is tick `saved tick + 1` (901 for `save-midgame`), and the trace has no rows for the ticks before it.
  `ticks` is the last tick traced, as in every scenario, counted from the start of the game and not from the
  save: `load-midgame` has `ticks 1800`, like `save-midgame`. The run exits 2 if `ticks` is not greater
  than the saved tick. The same holds for the tick of `quirks_tamper` and of `quirks_reach`: a tick at or before the
  saved tick never fires, so the run exits 2.
- **The save:** it is made by every run of the saving scenario and never committed. `tools/reference.py`
  (`--check`, `--traces`, and the tools that play the suite) plays every scenario with no `load` line first, then
  the loading ones; it copies the saving run's `savegame/harness.sav` and `savegame/harness.opt` out of its game copy and places it in the
  loading run's own game copy before that exe starts (both files are removed from a game copy first, so a file of the install never stands in). The two runs are separate processes. A loading scenario
  whose saving scenario is not played, fails, or writes no save or no options file fails, with a message that names both.

By hand, play the saving scenario with `--collect savegame/harness.sav --collect savegame/harness.opt` (the files land
in the run's directory), then the loading one with `--put savegame/harness.sav <that file> --put savegame/harness.opt <that file>`:

```sh
WINEARCH=win64 uv run tools/playtest.py --exe build/modern/TotalA.exe --testmode reference/scenarios/save-midgame.txt --collect savegame/harness.sav --collect savegame/harness.opt
WINEARCH=win64 uv run tools/playtest.py --exe build/modern/TotalA.exe --testmode reference/scenarios/load-midgame.txt --put savegame/harness.sav <run directory>/savegame/harness.sav --put savegame/harness.opt <run directory>/savegame/harness.opt
```

`tools/tracediff.py` does both steps for a scenario with a `load` line.

## Game types

`game_type` is the number the game keeps as `Mission::type`. With 2, the default,
a scenario is a skirmish and nothing below applies.

**Game type 1** loads one mission of a campaign, as the campaign menu does.
`campaign` names the campaign file in `camps/` without `.tdf` (`Battle Tactics -
Arm Very Short`, `Arm Campaign`) and `map` the mission's `missionname` in that
file (`Sub Hunting`, `1: A Hero Returns`), as the mission list shows it. The
mission's own file gives the units, their owners (`Player=1` is slot 0) and the
victory and defeat conditions, so a scenario names a slot for every owner the
mission uses, or the exe stops with `Player number N invalid`. The schema is the
one 3.1c picks for the campaign difficulty: `difficulty` 0 prefers `Easy`, 1
`Medium`, 2 `Hard`, and each falls back to the others. The keys the mission
decides (`commander_death`, `mapping`, `line_of_sight`, `los_type`,
`start_positions`, `player<N>.metal` and `player<N>.energy`) are errors under
game type 1, and so is `game_type 1` without `campaign`, or `campaign` without
`game_type 1`. A campaign or mission name the game does not find exits with
status 2. Any mission map of `totala4.hpi`, `ccmiss.ccx` and `tactics1.hpi` to
`tactics8.hpi` can be used, each with the conditions its map file names. The
conditions are checked for the human slot named by `local_player`.

**Game type 3** runs the multiplayer rules without a network: the harness fills in
the lobby state the exe expects (every named slot is a connected player, the
local slot is the host, `player<N>.team` makes the alliances and both sides of
each alliance agree to it), sets `loadingFlags |= 8` and starts the loading screen
itself, so the lobby is skipped. Before every step (`HarnessBeforeStep`) it also sets
every player's load progress to 100. `commander_death`, `mapping`, `line_of_sight`, `los_type`, `start_positions`
and the `metal` and `energy` of the local slot (which sets every player's start) come
from the scenario as in a skirmish.

## Game over

A run ends at its last tick, or earlier at game over. When 3.1c sets
`endGameFlags` to 4 or 0x10 (a victory or defeat after its countdown, a
commander's death, the last enemy gone) the harness ends the run at the end of
that tick's step, as at the last tick: it closes `trace.txt`, logs `testmode: game over at tick <n>` and exits 0. `ticks` stays the
upper bound. The trace holds no marker: it is shorter than `ticks`, and a build
that ends the game on another tick differs from the reference in length, which
the comparison reports as a divergence at the first missing row.

The run ends before 3.1c's own frame code sees the flag, which would shut the
game's systems down and switch to the end-of-game screen. That way every tick that
ran is traced, and the run never reaches the statistics screen (the
presentation, not game logic).

With `after_end <frames>` the run goes on instead: 3.1c draws the frame of the tick that
ended the match, shuts its systems down and shows the fade and the statistics screen, and
`input <tick>.<frame>` lines (with the tick that ended the match) drive it. The run ends
after `<frames>` frames with `testmode: game over at tick <n>, <frames> frames after it`.
No tick may run after the end (`testmode: a tick ran after the match ended at tick <n>`).
The presentation recording marks the first of those frames `PRESENTATION_MATCH_ENDED`,
and the later frames have no view. From the end on, `GetTicks` answers the frame clock
(`HarnessEndGameTicks`), as the menu cursor does, so the fade and the statistics bars
step by frames, not by the machine's speed.

In every test-mode frame the status panel's slide (the space bar's panel) steps by the same
frame clock, so it moves once a frame. The D-gun's projectile is drawn with angles 3.1c
never sets; test mode sets them to zero, so its frames are the same on every build.

## Scripted orders

A scenario can order the units of a `controller human` slot (a human otherwise
does nothing). One `order` line per order; lines may repeat and accumulate.

```
order <tick> <unit selector> <kind> <target>
order 5 0:ARMCOM:1 move 700 300
order 5 0:ARMCOM:1 build ARMSOLAR 640 260
order 150 0:ARMCOM:1 reclaim 0:ARMSOLAR:1
```

- `<tick>` is a game tick from 1 to `ticks`. The order is issued at the start of
  that tick, before the first phase, so the trace sees its effect in the same
  tick. Orders on one tick are issued in file order.
- A unit selector is `<slot>:<unit type>:<n>`, the n-th live unit of that type
  owned by that slot in pool-index order (the unit type name is the unit's name
  in the game data, any case), or `<slot>:all`, all of that slot's live units.
- A target is `x z` in world units, or a unit selector that names one unit
  (`<slot>:all` is not allowed there). With a unit selector the order is
  issued as if the cursor were over that unit.
- Kinds: `move`, `attack`, `patrol`, `guard` and `reclaim` take a target.
  `build <unit type> x z` takes the unit type before the position.
- More kinds that take a target, as the order buttons and the cursor modes do:
  `dgun` (special attack), `unload` (position), `load` (unit), `repair` (unit),
  `teleport` (position) and `capture` (unit).
- Kinds that take no target, as the order panel buttons and the self-destruct
  key do: `stop`, `activate`, `deactivate`, `selfdestruct` (a toggle: it cancels
  the order if a selected unit already has one), `cloak on` and `cloak off`, and
  `movestate <n>` and `firestate <n>`, where n is 0, 1 or 2, the value the
  button passes to the standing order.
- `qbuild <unit type> [n]` adds n (default 1, at most 99) of a unit type to the
  build queue of each unit the selector names, as a click in a factory's build
  menu does. The selector names the factory; the order has no target.
  `qbuild MAKENUKE` and `qbuild MAKEANTI` queue a missile, as the weapon-build
  button does; the name goes to the game as written, with no unit type lookup.
- A `+` before the kind (`+move 700 300`) is the shift key: the order joins the
  queue instead of replacing the orders, and repeating an identical queued
  order cancels it.

Each order is issued as a mouse click does: the harness selects the named
units, sets the order mode and cursor position, and calls the game's
`IssueOrderToSelection` (`build` calls `IssueMobileBuildOrders`, as a click on a
build site does, and `qbuild` calls `QueueBuildOrder`). The kinds without a
target call it with the order's mission type, as the buttons do. The selection is put back afterwards.

A scenario can also create units. One `spawn` line per unit:

```
spawn <tick> <slot> <unit type> <x> <z>
spawn 10 1 ARMLAB 640 260
```

- The unit is created at the start of `<tick>`, before that tick's orders, so an
  `order` on the same tick can select it. `<slot>` is a player the scenario
  names (it need not be `human`), `<unit type>` is one exact unit type name (no
  wildcard) and `x z` is a world position, with the height of the ground there.
- It is what the console cheat does for one unit: the position is snapped to
  the unit's footprint, then the unit is created for the slot. A spawned unit is
  created finished, as the console cheat makes it, so a scenario that spawns
  tests what the unit does, not how it was built. The tech chain is tested by
  the scenarios that build.

A bad selector, kind or position, a slot that is not `human` (a `spawn` needs only a named slot), a tick after the
last tick, an unknown unit type, a build site the game rejects, or a selector
that names no live unit at its tick exits with status 2 and a message that
names the line.

## Scripted input

A scenario can send the game raw input, below the UI, so the game's own code turns it into selections and orders.
One `input` line per event; lines may repeat and accumulate.

```
input <tick> <event>
input 18 mouse move 384 240
input 20 mouse left down 384 240
input 21 mouse left up 384 240
input 30 key down ctrl
input 31 key down 1
input 32 key up 1
input 33 key up ctrl
input 40 char a
```

- `<tick>` is a game tick from 1 to `ticks`. The event is queued at the start of that tick, after the tick's `order`,
  `spawn` and `console` lines, and the UI handles it in the next frame, before the phases of tick + 1.
- Events: `key down <key>` and `key up <key>`; `char <c>`; `mouse move <x> <y>`; `mouse left down <x> <y>`,
  `mouse left up <x> <y>`, `mouse right down <x> <y>` and `mouse right up <x> <y>`. A mouse position is a window
  coordinate, `x` from 0 to 639 and `y` from 0 to 479.
- A `<key>` is a virtual-key code (decimal or `0x` hex, 1 to 255), `shift`, `ctrl`, `alt`, `esc`, `f1` to `f12`, a letter
  `a` to `z` or a digit `0` to `9`. While Alt is held the key events reach the game as system key events, as Windows
  sends them.
- The game reads a letter command from a `char` event, not from a `key` event: the hotkeys `a`, `p`, `s` and `d` need
  `char a` and so on. The `key` events are for Shift, Ctrl, Alt, Escape and the digits that make and recall groups
  (Ctrl+1 makes a group, Alt+1 recalls it).
- The key state and the cursor position the game reads follow the events: a key is held from its `key down` to its
  `key up`, as a mouse button is held from its `down` to its `up`, and the cursor is where the last mouse event put it.
  The event time is the tick, not the clock.
- The game takes one mouse event and one key or `char` event per frame, so a scenario has at most one of each on a
  tick. A breach of that, a button released more than 1 tick after its press with no mouse move of at least 32 units from the press position
  between (the game takes a slow press and release for a click or a box by the wall clock), a bad event, a position outside the window or a tick after the last tick exits with status 2 and a message
  that names the line.
- A right-click gives an order only with interface type 1, and a left-click in an order mode only with type 0. A
  scenario says which it uses with `console 1 +iface 1` or `console 1 +iface 0`; a scenario that does not say plays
  with type 0.
- A click on a unit needs the unit's position on the screen. The main view is the rectangle at (128, 32) of the 640 by
  480 window, so a unit at world `x z` and height `y` is at screen `x - scrollX + 128`, `z - scrollY - y / 2 + 32`.
  The scroll of slot 0 on The Pass is (304, 32) until the camera moves.

In test mode the exe also writes `ui.txt` beside `trace.txt`: the input it delivered, the orders the UI turned it into, and the
selection, the camera scroll and the count of view-stream draws after each tick (format in docs/ui-log.md on `moddable`). The harness's own `order` lines are not logged.
`--traces` stores each run's `ui.txt` in `reference/ui/<scenario>.txt`.

It also writes `display.txt`, the digest of every frame's display list, and `displaylist.txt`, the full display lists of the
frames of the `frames` ticks (or of the tick of `-testdisplay <tick>`, or of every frame with `-testdisplay all`); the format is in
docs/display-log.md on `moddable`. `--traces` stores each run's `display.txt` in `reference/display/<scenario>.txt`, and for a
scenario with a `frames` line its `displaylist.txt` in `reference/displaylists/<scenario>.txt`.

## Console commands

A scenario can type a console command, as the chat line does. One `console` line per command:

```
console <tick> +<command> [arguments]
console 1 +now Film Chris Include Reload Assert
console 10 +nometal 0 50
console 12 +armpw 0
```

- `<tick>` is a game tick from 1 to `ticks`. The line runs at the start of that tick, after the tick's `spawn` and
  `order` lines, in file order. A tick of 0 or after the last tick exits with status 2.
- The text after the tick is what a player types in the chat line, with its leading `+` (the line must have one). The
  harness drops the `+` and calls the game's `ExecuteCommandLine`, as the chat line does, with the mask the chat line
  computes: 1, or 7 when the cheat code has been typed (bit 1 of `uiOptionFlags`), and with 2 added in a skirmish or
  multiplayer game (`g_nonCampaignGame`). The harness sets nothing before the call. A command whose mask the line's mask
  lacks does nothing, as in the game, so a scenario types the cheat code first: `console 1 +now Film Chris Include Reload
  Assert` sets `uiOptionFlags` bit 1, which enables the debug commands and the unit names below.
- The text is at most 79 characters, the size of the game's command buffer. The chat path takes the cursor from the
  mouse; the harness puts it at the fixed world position 640 260 before each console line (`pos`, the cell
  `point` and `cellFeature`), so `burnone` and `feature` act on the cell there and a unit name creates its unit
  there. `move <dx> <dz>` shifts the cursor, but the next console line sets it again, so
  it changes nothing a scenario can see. `give`, `nometal` and `noenergy` take the local player when no slot is given.
- A unit type name typed alone creates that unit for the slot in its first argument (`armpw 1`), the way the console
  does through `DefaultCommandHandler` and `MatchWildcard`. The name must be a unit type of the game (any case, no
  wildcard), so the handler never falls back to its `debugdat` file lookup.

The commands a line may type, by their names in the game's command table (any case):

| Group | Commands |
| --- | --- |
| Cheat code | `now` (typed as `now Film Chris Include Reload Assert`) |
| Resources and players | `atm`, `give`, `nometal`, `noenergy`, `ai`, `control`, `view` |
| Sharing (they do nothing without a network game) | `sharemetal`, `shareenergy`, `shareall`, `setsharemetal`, `setshareenergy` |
| Units | `reload`, `kill`, `assign`, `selectable`, `shootall`, `doubleshot`, `halfshot`, a unit type name |
| Features and the map | `feature`, `burnone`, `burnall`, `treedeath`, `meteor`, `sealevel`, `edge`, `search`, `move`, `drop` |
| Sight | `los`, `lostype`, `mapping`, `radar`, `nowisee` |
| Interface | `iface <0 or 1>`: the interface type, 0 for left-click orders and 1 for right-click orders (see Scripted input) |
| AI | `reloadaiprofiles` |
| Game end | `iwin`, `ilose` |
| No effect | `assert`, `dprint`, `mem`, `zbuffer` |

The sharing commands, `assert`, `dprint`, `mem`, `zbuffer`, `assign` (nothing is selected), `selectable`, `drop` and
`edge` change no field the trace hashes: a scenario types them to enter their functions.

A command that is not in the table, or a first word that is neither a listed command nor a unit type, exits with
status 2 and a message that names the line. Left out are the display, sound, debugger and host commands,
`compression` and `netstats` (network statistics), `sharemapping` and `shareradar` (network games only), and two
commands that touch the file system: `include` (reads `debugdat\include.txt`) and `printweights` (writes the file
named in its second argument, so the AI weights dump `DumpPlayerAI` is not reachable). `los`, `mapping` and `iface` save the
game's settings through the host, which writes the run's own registry, and no scenario reads settings from it.

## Traces

In test mode the exe writes `trace.txt` in its working directory: a hash of the
game state after each phase of each tick, then a hash of the world tables, then one hash of the whole
state at the end of the tick, then one hash of the player view of the end of the tick (the `view` row, docs/view.md on `moddable`, "The recorded view"), flushed every tick. LF line endings.

```
bt-trace 10
commit <40-hex sha from commit.txt beside the exe, or unknown>
scenario <path as given to -testmode>
game_seed <n>
crt_seed <n>
view_seed <n>
fpu_control_word 0x<hex>
<tick> <phase> <16 hex digits>
```

The phases run in this order each tick: `net` (only on ticks that handle
network packets), `units`, `projectiles`, `explosions`, `players`, `features`,
`wind`, `meteors`. Each covers the state its subsystem owns. After the last
phase comes one more row, `world`: the tables that are hashed once per tick, not
per phase, because they are large and no phase owns them:

- the game scalars (`numPlayers`, `localPlayer`, `playerIndex`, `netGameFlags`, the spot pool
  header and free list heads, `scanIndex`, `mapFlags` without its camera bit,
  `endGameFlags`, and the CD and economy packet counters);
- the map: `Game.cells` (13 bytes a cell), the visibility mask, each player's explored
  grid, the spatial grid (`Rec`, 10 bytes) with its overflow record (the `b` byte of each record only);
- the pathfinder's state (the object, its node pool, the dirty `PathCell` groups and the budget
  globals) only in a dump (`pathfinder.*` lines): since format 4 it is not hashed;
- the movement classes and their pass maps;
- the heap objects of the units (format 3), walked in unit index order and numbered as the
  walk meets them:
  - each unit's order chains (`Unit.list`, then `list2`), the fields of every order that
    other subsystems read (format 8: see below);
  - each unit's `UnitMotion` without `p2` and `turn`, with `lastMoveTick` (no goal object);
  - the order effects that orders and goals point at, once each (`ApproachRadius`,
    `RingApproach`, `PointMarker`, `PathOrder` and `AirManeuverOrder`): format 8 hashes only the
    class tag of an unknown one and, of a `PathOrder`, its link (`refOwner`, `refNext`, `refValue`);
  - each unit's `UnitScript`: the piece transforms of `Unit.state` (translation, rotation,
    visible, cached, shaded).

  They are in the world row, not the per-phase tables, because a script alone is over a
  kilobyte, and a divergence there names the tick and the section, not the phase.
- the path results: every search start and search end the pathfinder delivered this tick,
  in delivery order, with its status, unit, tick, point count and points, only in a dump
  (`results.*` lines): since format 5 they are not hashed.

A unit's resource account (bytes `0xbc` to `0xeb` of a unit, economy's private state) is not
hashed since format 5.

Since format 6 the world row hashes only state that a re-implementation shares. Left out: the sight cache of
each unit (bytes `0x7a` to `0x7d` and `0xf8`), the eyeball pool, `Rec` bytes other than `b`, each player's
`updateTime` and `winLoseTime`, `endGameCountdown`, the squad managers with their timers, the squads and the
mission conditions. Section 24 is one record per computer player (`losRadarIndex[i]`: the player, `hasSpecial`,
and the visible and known unit lists) and section 25 one record per computer player (`unitsFactories[i]`: the
player and the factory list), in slot order. A dump also holds `losRadarState.*` (record 44), `aiState.*` (43), `mapState.*` (45)
and `playersState.*` (46), which no row hashes.

Format 7 changes no row and no digest of the reference: it is the number of moddable's dump, whose event sections
describe one field list per kind of event (#1009). The reference writes no event sections, so only its number moves.

Since format 8 the rows hash only the state that more than one subsystem reads (#1024). Left out of the unit
rows: the weapon slot words (unit bytes `0x8` to `0xf`, `0x14` to `0x1d`, `0x24` to `0x2b`, `0x30` to `0x39`,
`0x40` to `0x47`, `0x4c` to `0x55`), `head`, `hoverBobPhase`, `healthPercent`, `prevHealthPercent`,
`unfinishedInitZero`, the four bytes at `0x10a` and `zBufferFlag`. Left out of the projectile rows: everything but
`type`, `position`, `target`, `attacker` and `owner`. The `explosions` row hashes nothing, and the world row no longer
hashes the exploded pieces, the debris or the pieces (sections 3 to 5 are gone). Of an order, the world row keeps
`unit`, the link, `pos.x`, `pos.z` and `flags`. Each of the left-out fields is dumped, never hashed, in the record of the subsystem that owns it:
`weaponsState.*` (record 48: `explodedPieces[s]`, `debris[d]`, `pieces[i]` with `.vertices` and `.faces[k]`,
`units[i]` with `weapons[k].*`, and `projectiles[p]`), `ordersState.units[i]` (52: `list[n].*`, `list2[n].*`),
`movementState.units[i]` (53: `motion.p2.*`, `motion.turn` and `goal.*`, the goal objects), `unitsState.units[i]` (54)
and `scriptsState.units[i]` (55: the script header, `channels[c].*`, `statics` and `pieces[p].*`). Their lines read
`<tick> <phase> <record>.<field> <value>`, an integer as `0x` and two digits a byte, bytes as `hex:`, a unit handle as
`unit:<slot>` and any other pointer as `heap` or `null`. The reference writes no `weaponsState` count record: only
moddable does.

The hash is 64-bit FNV-1a over a canonical serialisation of that state: 8-byte
little-endian words first, then the remaining bytes one at a time (so the result does not
depend on alignment). Two builds conform when their traces are identical.

`world` is a row of its own, so the first differing row names the tick, and a divergence in
it says "the world tables", not a phase function.

Since format 9 each tick ends with one more row, `tick` (#1037): the state at the end of the tick, after the
whole step, the work after `UpdateMeteors` included (the eyeballs that expire, the resource sharing). It is one
hash from the offset basis over what a phase row hashes (`gameTick`, the two random states, sections 1 to 9) and
then, with no reset, what the `world` row hashes. The reference writes it after `ExpireEyeballs`, at the end of
`RunGameSteps`. The display timer of the shown player (`Player` +0xf8) is hashed as the frame drawn after the
step leaves it (advanced by 30 when it is below the tick), the value the next tick starts from: the reference advances it in
that frame and moddable in the step (#170). The harness puts the timer back after the row. With
`steps_per_frame` above 1 a tick inside a pass keeps the advance instead, as no frame follows it, and after the
pass's last row the harness takes the latest such advance back if the same player is still shown and the timer
has reached the tick, so that the drawn frame makes it again and draws the new incomes. A re-implementation that keeps the order of its own phases is judged on this row alone
(`tools/reference.py --check --end-of-tick` on moddable). A dump tick gets one more block, `tick`, with the
same lines as the `meteors` block, read at the end of the step.

The stored form of a trace keeps one digest per tick (see The suite).

`tools/playtest.py --testmode` copies `trace.txt` (and `dump.txt`) into the
run's directory under `build/playtest/`, and copies `commit.txt` from the exe's
directory into the game directory for the header.

## Dumps

`-testdump <tick>` (`--testdump <tick>` for playtest.py, with `-testmode`) also
writes `dump.txt`: every hashed field after each phase of that tick, the `world`
tables included (a dump holds them after every phase, since a hash row exists
only once a tick; the fields of a `world` row are those after `meteors`), and a `tick`
block of the same lines at the end of the step, for the `tick` row. It is
ignored without `-testmode`; a value that does not parse exits with status 2.
A dump of a large map is large: the cells, the explored grids and the pass maps
are one line per record.

```
bt-dump 10
<tick> <phase> <path> <value>
```

Paths are `gameTick`, `rng.parkMiller`, `rng.crtHoldrand`, `units[i].<field>`,
`projectiles[i].<field>`, `explodedPieces[slot].<field>` (and `.rec`),
`debris[i].<field>`, `pieces[i].<field>` (with `.vertices` and `.faces[k]`),
`players[i].<field>`, `features[i].<field>` (with `.list`), `wind.<field>` and
`meteors.<field>`, and for the world tables `game.<field>`, `cells[i]`, `visibility[i]`,
`players[i].explored[k]`, `spatial[i].<field>`,
`pathfinder.<field>` (with `.pool[k]`, `.heap[k]`, `.dirty[w]`, `.cells[k].flags`),
`pathfinder.playerTickLoad` and the other budget globals, `results.count` and
`results[k].<field>` (the path results), `moveClasses[i].<field>` and
`moveClasses[i].passMap[k]`, and for the unit heap objects `units[i].list[k].<field>` and
`units[i].list2[k].<field>`, `units[i].motion.<field>`, `orderFx[id].<field>` with
`orderFx[id].class` (1 approach radius, 2 ring approach, 3 point marker, 4 path order, 5 air
maneuver) and `units[i].script.transforms[p].<field>`; `weaponsState.*`, `ordersState.*`,
`movementState.*` (with `goal.class`: 0 none, 1 patrol, 2 AI search, 3 packed, 4 lite, 5 packed
position; any other vtable fails the run, and `goal.<field>` and `goal.points`), `unitsState.*` and
`scriptsState.*` for the fields no row hashes since format 8. Every phase dumps all of them, not only its own
subsystem's.

A scenario with a remote slot also runs the share pass of every tick. The resource share packets a step
would send are not sent; they are recorded and dumped as `packets.count` and
`packets[k].type`, `.subtype`, `.from`, `.to` and `.amount` (section 35), in sending order, at the end of
the `meteors` block of the dump tick. No row hashes them, and a step may send at most 64.

A field that differs between two builds is the same `<tick> <phase> <path>`
with another `<value>`. Scalars are `0x` and the field's bytes as one hex
number; byte arrays and unnamed gaps (`+0x<offset>`) are `hex:` and the bytes.

## Pointer IDs

A pointer is dumped as an ID, never an address: `null`, `<array>:<index>`
(`unit:12`, `player:3`, `unitdef:41`, `weapondef:7`, `projectile:5`,
`feature:9`, `piece:20`, `rec:17` for a cell of the spatial grid (`rec:overflow` for the
overflow record), `node:3` for a pathfinder node's pool index, `moveclass:2` for an
entry of the movement class table, `order:5`, `orderfx:2` and `link:5` for the order, order
effect and link IDs of the unit heap objects, numbered as the walk of the units meets them
(a `link` ID above `2147483648` is the link inside order effect `ID - 2147483648`)), or `heap`
for a non-null pointer into no array that has stable indexes. Indexes are the stable ones: unit pool index, projectile
array index, and so on.

## Comparing two builds

```sh
WINEARCH=win64 uv run tools/tracediff.py A/TotalA.exe B/TotalA.exe \
  --scenario reference/scenarios/skirmish2.txt
```

It runs both exes, reports the first tick and phase whose hashes differ, then
reruns both with `--testdump` at that tick and lists the fields that differ:

```
first divergence: tick 900, phase units
  phase function: UpdateAllUnits (FUNCTION: 0x48ad30)
  first differing field: units[12].health: a=0x0064 b=0x0063
  all 1 differing fields:
    units[12].health: a=0x0064 b=0x0063
```

The phase function is the one `RunGameSteps` calls just before the phase's hash
(`PHASE_FUNCTIONS` in `tools/tracediff.py`): `net` `HandleNetPackets`, `units`
`UpdateAllUnits`, `projectiles` `UpdateProjectiles`, `explosions`
`UpdateExplosions`, `players` `UpdatePlayers`, `features` `UpdateFeatures`,
`wind` `UpdateWind` and `meteors` `UpdateMeteors`. The `world` row follows `UpdateMeteors`
and has no function of its own, and nor has the `tick` row, at the end of the step.

Traces with different scenario or seeds are refused (exit 2).
Exit status is 0 for identical traces, 1 for a divergence and 2 for an error.
`--traces A B` compares existing `trace.txt` files without running, and
`--dumps A B --at <tick> <phase>` diffs two `dump.txt` files.

## The suite

`reference/scenarios/` holds the scenario suite: AI-versus-AI games (and the three `orders-` scenarios, which script a human slot) that vary the
map, the player count (2, 3, 4, 6, 8 and 10), the sides, ally teams, fixed and
random start positions, the options (difficulty, line of sight, mapping,
starting resources) and the length, up to 54000 ticks (30 minutes). Each has its
own game, C runtime and view seeds (the first three predate the suite and share
seeds) and runs deterministically: two runs give identical traces.

| Name | Map | Players | Ticks | Covers |
| --- | --- | ---: | ---: | --- |
| allied-victory | Metal Heck | 4 | 2400 | Game type 3: players 0 and 1 allied against players 2 and 3, whose commanders self-destruct, so allied victory ends the run early |
| commander-death | The Pass | 2 | 1800 | The human Arm commander self-destructs, so commander death ends the run about 150 ticks later |
| console-economy | The Pass | 2 | 200 | Console: resources (`atm`, `nometal`, `noenergy`, `give`), the share commands, the AI toggle (`ai`) and the player switches (`control`, `view`) |
| console-features | The Pass | 2 | 300 | Console: `feature`, `burnone`, `burnall`, `treedeath`, `meteor` (a shower, meteors on and off) and `sealevel` |
| console-ilose | The Pass | 2 | 100 | Console: `ilose`, so the local side loses its units and the run ends at tick 30 |
| console-iwin | The Pass | 2 | 100 | Console: `iwin`, so the other side loses its units and the run ends at tick 30 |
| console-sight | The Pass | 2 | 200 | Console: `los`, `lostype`, `mapping`, `radar`, `nowisee`, then `ai` and `reloadaiprofiles` |
| console-units | The Pass | 2 | 300 | Console: unit names typed alone, `move`, `reload`, `kill`, the damage toggles, `search`, `edge`, `assign` and `selectable` |
| duel-coast-to-coast | Coast To Coast | 2 | 5400 | Two Core players on Coast To Coast, three minutes, difficulty 2 |
| duel-great-divide | Great Divide | 2 | 3600 | Two Arm players on Great Divide, random start positions, two minutes |
| duel-pass-dark | The Pass | 2 | 2700 | Two players on The Pass with the map unmapped and line of sight off, ninety seconds |
| duel-shore-to-shore | Shore to Shore | 2 | 2700 | Arm against Core on Shore to Shore with 5000 metal and energy, no commander death, difficulty 0 |
| eight-full-moon | Full Moon | 8 | 9000 | Eight players on Full Moon, alternating sides, five minutes |
| eight-greenhaven | Greenhaven | 8 | 5400 | Eight Arm players on Greenhaven, random start positions, three minutes |
| eight-pincushion-teams | Pincushion | 8 | 12600 | Eight players on Pincushion in four allied pairs, seven minutes |
| long-great-divide-2p | Great Divide | 2 | 54000 | Two players on Great Divide for 54000 ticks (thirty minutes), a long run that no commander death ends |
| long-greenhaven-8p | Greenhaven | 8 | 54000 | Eight players on Greenhaven in two allied teams of four for 54000 ticks (thirty minutes), a long run |
| mission-defeat | Sub Hunting | 2 | 2400 | Game type 1, the Arm Very Short campaign on Easy: the human sonar buoy self-destructs, so a defeat condition ends the run early |
| mission-radius | Battle of Ansapp Sea | 2 | 12000 | Game type 1 on Easy: the human carrier is ordered into the target radius, so the victory condition `MoveUnitToRadius` ends the run early |
| mission-victory | Sub Hunting | 2 | 2400 | Game type 1 on Hard: the second player's subs self-destruct, so a victory condition ends the run early |
| orders-build-patrol | The Pass | 2 | 600 | Human Arm commander builds a solar collector, then patrols (`build`, `patrol`) |
| orders-guard-reclaim | The Pass | 2 | 600 | Human Arm commander builds a solar collector, guards it, then reclaims it (`build`, `guard`, `reclaim`) |
| orders-move-attack | The Pass | 2 | 600 | Human Arm commander moves, attacks the Core commander, then the whole slot moves (`move`, `attack`, `<slot>:all`) |
| quad-fox-holes | Fox Holes | 4 | 7200 | Four players on Fox Holes, alternating sides, four minutes |
| quad-king-of-the-hill | King of the Hill | 4 | 9000 | Four players on King of the Hill in two allied teams of two, five minutes |
| quad-lava-highground | Lava Highground | 4 | 5400 | Four Arm players on Lava Highground, random start positions, three minutes |
| quad-two-continents | Two Continents | 4 | 6000 | Four players on Two Continents in teams of players 0 and 3 against 1 and 2, random start positions, 100 metal and energy |
| sensors-floating-teeth | Hundred Isles | 2 | 400 | Human Arm commander with dragon's teeth owned by the AI player in its camera view (`spawn` for two slots, the feature draw through `IsFootprintVisible` and `IsExplored`) |
| sensors-floating-teeth-los-off | Hundred Isles | 2 | 400 | The same with `line_of_sight 0`, so the feature draw goes through `IsSeen` |
| six-hundred-isles | Hundred Isles | 6 | 9000 | Six players on Hundred Isles, alternating sides, five minutes |
| six-painted-desert | Painted Desert | 6 | 12600 | Six Core players on Painted Desert, random start positions, seven minutes |
| six-yerrot-mountains | Yerrot Mountains | 6 | 7200 | Six players on Yerrot Mountains in two allied teams of three, four minutes |
| skirmish2 | The Pass | 2 | 1800 | Two computer players on a small map, one minute of game time |
| skirmish4-long | Metal Heck | 4 | 27000 | Same as skirmish4 for 27000 ticks: reaches past tick 25786, where a hover unit's ground bob once read the wall clock |
| skirmish4 | Metal Heck | 4 | 9000 | Four computer players, one team each, five minutes of game time |
| ten-lava-run | Lava Run | 10 | 5400 | Ten players on Lava Run, alternating sides, three minutes |
| ten-ring-atoll | Ring Atoll | 10 | 9000 | Ten players on Ring Atoll, random start positions, five minutes, difficulty 2 |
| trio-anteer-strait | Anteer Strait | 3 | 5400 | Three players on Anteer Strait, players 0 and 1 allied, three minutes, line of sight type 0 |
| trio-dark-side | Dark Side | 3 | 9000 | Three players on Dark Side, fixed start positions, five minutes |
| trio-etorrep-glacier | Etorrep Glacier | 3 | 3600 | Three Core players on Etorrep Glacier, random start positions, two minutes |

## Stored traces and digests

`reference/traces/<scenario>.txt` holds one digest per tick, not the phase
hashes. The digest of a tick is the 64-bit FNV-1a hash of that tick's phase
hashes in trace order, each as 8 little-endian bytes. In test mode there are 10 rows
per tick (the 7 phases `units` to `meteors`, since `net` does not run, then `world`, `tick` and `view`).
Each line also carries the tick's `tick` row as it is, the end-of-tick state (format 9), and its `view` row (format 10).
The file:

```
bt-digest 10
trace_format bt-trace 10
commit <sha of the build that produced it>
scenario reference/scenarios/<name>.txt
game_seed <n>
crt_seed <n>
view_seed <n>
fpu_control_word 0x<hex>
<tick> <digest, 16 lowercase hex digits> <the tick row, 16 lowercase hex digits> <the view row, 16 lowercase hex digits>
```

`tools/tracedigest.py trace.txt` converts a `trace.txt` to this form.

## Gate

```sh
export WINEARCH=win64
uv run tools/reference.py <ref> --traces     # build <ref>, play the suite, write reference/traces/
uv run tools/reference.py HEAD --check       # the gate: build HEAD, play the suite, compare
cmake -S . -B build/modern -G Ninja -DCMAKE_TOOLCHAIN_FILE=cmake/clang-cl-i686.cmake   # once
cmake --build build/modern
uv run tools/reference.py HEAD --check --exe build/modern/TotalA.exe   # the modern build's gate
```

`uv run tools/reference.py HEAD --check` is the gate command later issues name.
A change to game code also passes
`uv run tools/reference.py HEAD --check --exe build/modern/TotalA.exe --game-dir ~/.ta`,
after `cmake --build build/modern` and on a fresh prefix (remove
`build/playtest/prefix` first; `tools/playtest.py` makes it again). Both must
report every scenario equal.
Add `--game-dir <dir>` when the game is not in a Steam directory.

The gate applies when a pull request changes `src/`, `include/`,
`lib/bitexact/`, `reference/`, or the tools that build or run the exe
(`tools/link.py`, `tools/reference.py`, `tools/playtest.py` and the like). Other
changes do not need it.

`--traces` writes every trace with the built sha as `commit`. `--check` plays
every scenario (`--parallel N` at a time, default half the CPUs and at most 6), prints one line per scenario with its run time
and a total, and exits 0 when every digest equals the stored one. It exits 1
when a trace has no scenario or a scenario has no trace, and on a difference:
it builds the reference from the commit the trace records (cached in
`build/reference/<sha>`), prints the `tools/tracediff.py` report for the first
differing scenario and exits 1. `--check --exe <path>` checks a given exe instead
of building HEAD, and its report is `tracediff.py` run on the reference exe and
that exe: the first differing tick, phase, field and the function the phase runs.
A differing scenario's run is kept: its `trace.txt` (and `dump.txt`, if any) is copied to
`build/scratch/check-<scenario>-<time>/`, and the `DIFF` line ends with that path, so a one-off
divergence can be diagnosed later with the file mode of `tools/tracediff.py` against a good run.

`tools/playtest.py` polls every 5 seconds for an error dialog and fails the run at once, with the
kind in the reason, `result.json` and `failed.png`: `dialog-directx` (a dialog-sized window before
tick 1: "Environment Initialization Failed"), `dialog-crt` (the "Microsoft Visual C++ Runtime
Library" box, as for R6025) or `dialog-cavedog` (the fatal error box). `reference.py` tries a run
once more after a nonzero exit, `dialog-directx` or a timeout; any other dialog and a failure after
tick 1 are reported as they are. A run times out after 120 seconds plus its ticks at 25 ticks a second.
A slower machine gives `--ticks-per-second N` (a reference game runs at about 12 ticks a second on an
i7-13700H under Xvfb, #1240). A timeout changes no output, only whether a slow run fails.

The full `--check` is what a pull request's gate needs.

## Zero fill and poison mode

Game memory comes from `GameAlloc` (and `operator new`, which calls it), which is plain
`malloc`: a new block holds whatever the heap had, and the game reads some of those bytes
(the spatial grid's `a` and `b` come from the edge cells' `high`, which nothing writes). The
reference defines them: every test-mode run passes the game's own `-memset=0` switch (a debug
option of the game's library: `IsMemSet`, `GetMemSetValue`, `FillPattern` in `GameAlloc`), so
every `GameAlloc` and `operator new` block is zero before the game uses it. `tools/playtest.py
--testmode` adds it; run the exe by hand with it, or the traces will not match the stored ones.
`IsNearFillPattern` returns false for a zero fill, as with the switch off. The exe says so on
stderr at the start (`testmode: allocations are filled with 0x00000000`).

`--poison` finds the bytes whose starting value reaches the hashed state:

```sh
uv run tools/reference.py HEAD --check --poison      # lists the bytes whose starting value reaches hashed state
uv run tools/playtest.py --exe build/reference/HEAD/TotalA.exe --testmode reference/scenarios/skirmish2.txt --poison
```

It passes `-memset=0xcdcdcdcd` instead, so each block is filled with 0xCD. `GameCalloc` still
zeroes. What neither fill reaches: `realloc` growth, memory from `malloc`, `HeapAlloc` or
`VirtualAlloc` called directly, and stack and static data. The run lists the bytes whose
initial contents reach hashed state. They are either harness skips (never read by the game,
listed in `data/trace_coverage.csv`) or real uninitialised reads, which stay traced and go on the
list of #7 tasks. A difference from the stored digests is expected for the latter, so it is not a
failure of the run. On a difference the report reruns tracediff with B poisoned (`--poison-b`), so
it compares the runs that differed.

## Quick check

```sh
uv run tools/reference.py HEAD --check --quick     # a fixed subset, for a fast look
```

`--quick` is the same `--check` restricted to the five scenarios in the
`QUICK` constant of `tools/reference.py`. Its scenarios take about 1 to 2
minutes at the default `--parallel`, after the build and checkall. A pass says so and reminds you that it is not the gate; a failure
prints the same `tools/tracediff.py` report as the full run. `--quick` goes with
`--check` and `--exe`, and `--traces` rejects it. It is no substitute for the
full `--check`, which is what a pull request's gate needs.

| Name | Players | Sides | Start positions |
| --- | ---: | --- | --- |
| duel-coast-to-coast | 2 | Core | fixed |
| duel-great-divide | 2 | Arm | random |
| eight-full-moon | 8 | Arm and Core | fixed |
| eight-greenhaven | 8 | Arm | random |
| orders-move-attack | 2 | Arm and Core, scripted orders | fixed |

`tools/tracediff.py --ignore-view-seed` accepts traces whose headers differ only
in `view_seed`; with `--scenario` given twice, run mode runs A on the first file
and B on the second.

Run time of the suite (27 scenarios), measured on a 20-core machine with Wine and
other jobs running, not counting the build. Each run hardlinks its Wine prefix from
the template and copies only the registry files, so runs share nothing else, and the
longest scenarios start first. `--check` with the default 6 scenarios at a time took
5:39 and 6:16 (load average 30 and 50), and 7:57 with `--parallel 2`. The code before
this change took 9:59 and 9:19 on the same machine. `long-greenhaven-8p` alone takes
about 4:30 and sets the floor. Digests are identical between `--parallel 1` and the
default.
