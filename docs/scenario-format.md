# The scenario format

A scenario is a text file that tells a test-mode run of the game what match to play, what to feed it and
when to stop. The traces, sound logs, UI logs, frames and saves of the kit are the outputs of such runs, one
scenario each, so an engine that reads the same scenarios and plays the same match writes the same outputs.
The scenarios of the kit are in `reference/scenarios/`. This page says what each line of a scenario does and
what a test-mode run does with it. It describes behaviour only.

A run needs the game's data files (the archives of the install the stored outputs were made with, listed with
their hashes in `docs/reference-traces.md`). Map names, unit type names, side names, campaign names and
mission names in a scenario are the names the game data gives.

## 1. The file

One `key value` per line. A key is the first word of a line, the value is the rest of it with its leading and
trailing blanks removed, and it may contain spaces (a map name does). Blank lines and lines whose first
non-blank character is `#` are ignored. A line with a key and no value is an error. A key that is not in this
page is an error. A later line for the same key replaces an earlier one, except for the keys that this page
says take one line only (a second line is an error) and the keys that accumulate (`order`, `spawn`,
`console`, `input`, `record`, `roundtrip`).

A number is decimal, `0x` hexadecimal or `0` octal. A value that does not parse, or lies outside the range
given here, is an error. An error ends the run with status 2 and a message on the error stream that names the
line and the key. The exit status, 2, is part of the contract: the texts of the error
messages are not, no gate judges them, and this page does not list them. What is judged is that the file is accepted or refused and, for a refusal, the number of the line the message names (counted from 1, blank and comment lines included), 0 for an error the whole file decides (`docs/core-gate.md`, "engine_setup"). The file is read and checked before the first tick, apart from the errors that only the
match shows (an unknown map, a selector that names no live unit at its tick, a build site the game rejects).
Errors that the whole file decides (a missing `ticks` line, fewer
than two players) name no line.

A tick in any key is a game tick counted from 1, the number the trace calls `tick` (`docs/trace-format.md`,
section 2). The game runs 30 ticks per second of game time.

## 2. What a test-mode run does

A test-mode run starts from the scenario alone: it opens no menu, reads no keyboard or mouse (the only input is
what the scenario scripts), and uses no window, display or sound device. It starts the match the scenario
describes, plays it tick by tick, writes the outputs of section 7 and exits. A scenario with `frontend 1`
starts at the main menu instead, and its `input` lines set up the match through the menus (section 3.5).

- **Seeds.** The game-logic random generator, the C runtime's `rand` and the presentation random generator
  (screen shake, particles and menu effects, which game logic never reads) start from `game_seed`,
  `crt_seed` and `view_seed`. The main stream of `rand` (`RAND_STREAM_MAIN`) is seeded from `crt_seed` once, when the
  program starts, and is not seeded again at the start of the match: the match starts from whatever the main stream
  holds then. The start of the match (the match load) seeds the game-logic generator (the generator of `RandomInt`)
  from `game_seed` and the load stream of `rand` (`RAND_STREAM_LOAD`) from `crt_seed`. Game logic reads no clock: its
  time is the tick.
- **Memory.** Every new allocation is zero before the game uses it, and memory grown by a reallocation is zero
  from the old size up to the new size (`docs/trace-format.md`, section 11, "Zero fill"). The reference run
  passes the game's `-memset=0` switch for the first rule. A run with `-memset=0xcdcdcdcd` fills each new
  allocation with 0xCD instead (the poison run of the same section); it is not a conformity run.
- **Steps per frame.** The game runs a number of ticks between two drawn frames. The key `steps_per_frame`
  sets it, 1 by default. The outputs other than the frames must not depend on it: a run with another value
  writes the same traces. A scenario with `input` lines needs it to be 1.
- **The status panel.** The slide of the panel that the space bar brings up steps by the frame clock, 33
  milliseconds a frame, so it moves once a drawn frame whatever the machine's speed.
- **The music's mood.** The music samples the battle's activity about once a second and from it
  picks its mood (the sound log's `music_category` 1 or 0). In a test-mode run it samples by the frame clock, 33
  milliseconds a frame, so the mood changes on the same frame on every run. 3.1c samples by the wall clock. The clock,
  the frames that sample and the rule are in `docs/presentation-interface.md`, section 4, "`music`", "The battle's mood".
- **Arithmetic mode.** The floating-point control word the run starts with must be the one `fpu_control_word`
  names, ignoring the infinity-control bit (no processor since the 80387 uses it): both `0x9001F` and `0xD001F`
  pass. Otherwise the run exits with status 2.
- **Frozen quirk flags.** The quirk flags (section 6) are set when the run starts and checked before every tick.
  If they differ, the run exits with status 2 and the message `testmode: quirk flags changed at tick <n>`.
- **The end.** A run ends after the tick `ticks`, or at the end of the tick in which the game declares the match
  over (a victory or defeat, after the game's own countdown, a commander's death or the last enemy gone),
  whichever comes first. The tick that ends the match is played and traced in full. The run closes its outputs
  and exits with status 0, and the game's end-of-game screen is never reached, unless the scenario has an
  `after_end` line (below). The trace has no marker for the
  early end: it has fewer rows than `ticks` implies, and a build that ends the match on another tick differs
  from it by the length of its trace. A run that ends early because of the end-of-game state does not fail
  for a `frames` tick it did not reach.
- **After the end.** With `after_end <frames>`, a run whose match ends (at a tick up to `ticks`) goes on after
  that tick for `<frames>` drawn frames, the first of them the frame that the tick that ended the match draws, and
  then ends as above. The game runs as for a player: it fades the battle out, shows the end-of-game statistics and
  takes the menus' input (`input <tick>.<frame>` lines, with the tick that ended the match; section 4.4). No
  tick runs after the end and no match is loaded; a tick that does run exits with status 2 and
  `testmode: a tick ran after the match ended at tick <n>`. The trace ends at the tick that ended the match; the
  other outputs (the sound, UI and display logs and the presentation recording) go on to the last frame. From the
  tick that ends the match on, the game's clock that times the fade and the statistics bars is the
  frame clock, 33 milliseconds a frame, as the menus' cursor is in every test-mode run, so the screens step by
  frames and not by the machine's speed. A run that reaches `ticks` with the match not over ends there, as without
  the key.
- **Exit status.** 0 for a run that reached its end, 2 for a bad scenario or a failed check. The last message
  of a run is `testmode: reached tick <ticks>`, `testmode: game over at tick <n>` or, with `after_end`,
  `testmode: game over at tick <n>, <frames> frames after it` on the error stream.
- **Dump.** `-testdump <tick>`, a switch of the run and not a scenario key, also writes `dump.txt`
  (`docs/trace-format.md`, section 10). A tick that does not parse exits with status 2.

## 3. The match

### 3.1 Keys that set the match

| Key | Value | Default | What the run does with it |
| --- | --- | --- | --- |
| `game_seed` | number | 1 | Seed of the game-logic random generator. |
| `crt_seed` | number | 1 | Seed of the C runtime `rand`. |
| `view_seed` | number | 1 | Seed of the presentation random generator. |
| `fpu_control_word` | number | `0x9001F` | The control word the run must start with (section 2). |
| `ticks` | number from 1 | required | The last tick to play. |
| `steps_per_frame` | 1 to 8 | 1 | Ticks run between two drawn frames. |
| `game_type` | 1, 2 or 3 | 2 | 1 plays a mission of a campaign, 2 a skirmish, 3 the multiplayer rules without a network. One line only. See section 3.2. |
| `campaign` | the rest of the line | none | Game type 1 only, and required there: the campaign file (`camps/<name>.tdf`, without the extension; names have spaces). A value between double quotes is read exactly, the spaces before the closing quote included; any other value loses the spaces at its end. |
| `map` | the rest of the line | required | The map's name. Under game type 1, the mission's name in the campaign. A name the game data does not hold exits with status 2. |
| `difficulty` | 0 to 2 | 1 | The computer players' difficulty, one value for all of them. |
| `commander_death` | 0, 1 or 2 | 1 | 1: the match ends when a commander dies. 2: the local player's commander is replaced where it dies and the match goes on; only game type 3 has a host whose start resources the replacement takes, so a scenario of game type 2 must not set it. |
| `mapping` | 0 or 1 | 1 | 1: the terrain is blacked out until explored (the skirmish menu's "Terrain is blacked out until explored"). 0: the whole map is shown. |
| `line_of_sight` | 0 or 1 | 1 | 1: line of sight is on. |
| `los_type` | 0 or 1 | 1 | The line of sight type. |
| `start_positions` | `fixed` or `random` | `fixed` | `fixed`: player N starts at start position N. `random`: the start positions are shuffled. |
| `player_slots` | 2 to 10 | the highest named slot plus one | The game's player count: the slots of the skirmish menu, named or open (section 3.2). It must be above every named slot. Not under game type 1. One line only. |
| `local_player` | slot 0 to 9 | the first human slot, else 0 | The slot whose view the game shows and whose state the victory and defeat conditions of a mission are checked for. It must be a slot some `player<N>.*` key names. |
| `frontend` | 0 or 1 | 0 | 1: the run starts at the main menu, and the menus set up the match (section 3.5). One line only. |
| `after_end` | 1 to 1000 | none | The frames the run goes on for after the tick that ends the match (section 2, "After the end"). It needs `steps_per_frame` 1. One line only. |
| `save` | tick | none | Saves the game after the step of this tick (section 5). One line only. |
| `load` | a scenario's file name | none | Starts from a saved game instead of from a map and players (section 5). One line only. |
| `screen` | `<width> <height>` | `640 480` | The display size of the match (section 3.7). One line only. |
| `frames` | ticks | none | Ticks at which the run dumps the frame drawn at the end of that tick's loop pass (`docs/frame-dump.md`). One line only. |
| `quirks` | a quirk spec | `3.1c` | The quirk flags of the run (section 6). |
| `debug_keys` | 0 or 1 | 0 | 1: sets bit 1 of `uiOptionFlags` at tick 1, which 3.1c sets from the registry at start and by the `now` cheat, so that F11 turns on debug mode and its hotkeys (`docs/commands.md`, section 8). A presentation module is told it at load (`PresentationLoad.debugKeys`). |
| `pathfinder` | `default` or `hpa` | `default` | Test only: `hpa` installs the demo pathfinder (a hierarchical search) in place of 3.1c's search before the match starts. A run with it does not conform to the reference traces. One line only. |
| `ai` | `default` or `idle` | `default` | Test only: `idle` installs the demo ai that gives no orders (its `UpdatePlayerAI` and `UpdateSquads` do nothing, so the computer players' squads, targets and builds do nothing, and its `Apply` rejects REACT_TO_ATTACK for a unit of a computer player, so they do not react to attacks; it passes SET_SQUAD, PLAN, WEIGHT and LIMIT to 3.1c's; every player's visible-enemy and factory lists are still refreshed every 30 ticks by los_radar and units, and a human player's guard, weapon search, pad search and return fire are not ai's, so all work as with the standard ai; set-up, save and load are 3.1c's) in place of 3.1c's before the match starts. It makes no `RandomInt(0x1e)` draws, so the game logic stream differs from the standard ai's after the first 30 ticks. A run with it does not conform to the reference traces. One line only. |
| `block_bytes` | 0, or a multiple of 65536 from 33554432 to 268435456 | 0 | The size of the state block, in bytes. 0 sizes it from what the loaded modules need, which is 32 MiB with 3.1c's pathfinding. The traces equal at any size. A save keeps it. One line only. |
| `search_steps` | 0 to 2147483647 | 0 | The search steps per tick pathfinding is limited to. 0 leaves each implementation its own default budget: 3.1c's 1333 for the default. A save keeps it. The `search` console command sets it. One line only. |
| `quirks_tamper` | tick | none | Test only: flips a quirk flag at this tick, so the frozen-flags check of section 2 exits with status 2. |
| `quirks_reach` | `<tick> <flag name>` | none | Test only: at that tick makes the game reach the guard of the named quirk flag (section 6). |
| `roundtrip` | tick | none | Test only, up to 16 lines: after the step of this tick, the run copies the shared state block, overwrites the block with a fill pattern and restores the copy, then plays on. A build that holds game state outside the block diverges from the stored traces. A tick of 0 or after `ticks` is an error. |
| `record` | `<subsystem>` or `<subsystem> <first tick> <last tick>` | none | Test only: makes the run write the replay recording of a subsystem when it ends (`docs/replay-format.md`). A subsystem is named once, a window is from tick 1 and its last tick is not before its first. The scenarios of the kit have none. |

`frames` takes ticks in ascending order, each from 1 to before `ticks`, at most 64 of them. A tick that the run
never draws as the last tick of a loop pass (with `steps_per_frame` above 1, a tick inside a pass) exits with
status 2.

`save` takes a tick from 1 to `ticks`.

### 3.2 Players

The keys `player<N>.*` describe the players of a skirmish or a multiplayer game. N is a slot from 0 to 9. A
slot exists when any key names it; the slots no key names are open. At least two slots must exist. The game's
player count is `player_slots`, or the highest named slot plus one without it. An open slot below the player count
is an open slot of the skirmish menu: the game sets it up as an empty player (no controller), and every other field of
its entry holds the default of its key, as for a named slot with no other key: side N mod 2, team 5, colour N, and
1000 metal and 1000 energy. These are values, not zeros: the starting metal and energy of every slot below the
count follow the game type (section 3.3). Under game type 2 a slot starts with its own entry's metal and energy: the
`player<N>.metal` and `player<N>.energy` of a named slot, 1000 each for an open one. Under
game type 3 every slot starts with the host slot's `player<N>.metal` and `player<N>.energy` times 100 (100000 each by
default), open slots included. Under game type 1 every slot starts with the mission's values. An open slot at or above the count is not
set up at all, so the two differ in the trace. A map with fewer start
positions than there are named slots exits with status 2.

| Key | Value | Default | What the run does with it |
| --- | --- | --- | --- |
| `player<N>.controller` | `ai` or `human` | `ai` | `ai`: a computer player. `human`: the slot is played by the scenario, so it does nothing unless an `order`, `input` or `console` line acts for it. |
| `player<N>.side` | a side name | N mod 2 (0 is Arm, 1 is Core) | The side, by its name in the game's side data, any case. A name the game does not have exits with status 2. |
| `player<N>.team` | 0 to 5 | 5 | The ally group. 0 to 4 are teams, whose members are allied; 5 is no team. |
| `player<N>.color` | 0 to 9 | N | The colour index. |
| `player<N>.metal` | number | 1000 | The starting metal. |
| `player<N>.energy` | number | 1000 | The starting energy. |
| `player<N>.remote` | 0 or 1 | 0 | Test only: 1 makes the slot a remote player (section 3.4). |
| `player<N>.metal_storage` | number | none | Test only, a remote slot only: the slot's metal storage capacity, set before the step of tick 1. |
| `player<N>.energy_storage` | number | none | Test only, a remote slot only: the slot's energy storage capacity, set before the step of tick 1. |
| `player<N>.share_metal` | number | none | Test only, a slot that is not remote: turns metal sharing on before the step of tick 1, giving the metal above this level to the poorest ally. |
| `player<N>.share_energy` | number | none | Test only, a slot that is not remote: the same for energy. |
| `player<N>.share_mapping` | 0 or 1 | none | Test only, a slot that is not remote: 1 shares the slot's map with its allies. |

### 3.3 Game types

**Game type 2** is a skirmish. Every key above applies. The run sets up the match as the skirmish menu does
after its last click, and the match starts from the loading screen.

**Game type 1** loads one mission of a campaign, as the campaign menu does. `campaign` names the campaign file
(`Battle Tactics - Arm Very Short`, `Arm Campaign`; a name that ends in a space, as the Core Contingency campaign's does, is written in double quotes, `campaign "Core Campaign - Core Contingency "`, and read exactly) and `map` the mission's name in that file (`Sub Hunting`,
`1: A Hero Returns`), as the mission list shows it. The mission's own file gives the units, their owners
(`Player=1` is slot 0) and the victory and defeat conditions, so a scenario names a slot for every owner the
mission uses, or the run stops with `Player number N invalid`. `difficulty` picks the mission's schema as the
campaign difficulty does: 0 prefers `Easy`, 1 `Medium`, 2 `Hard`, and each falls back to the others. The
mission decides `commander_death`, `mapping`, `line_of_sight`, `los_type`, `start_positions`,
`player<N>.metal` and `player<N>.energy`, so a scenario that sets one is an error. `game_type 1` without
`campaign`, and `campaign` without `game_type 1`, are errors. The mission's conditions are checked for the
human slot `local_player` names. Any mission map of the install can be used. The run registers the data archives before
it loads the campaign, as the menus do at their first click, so the missions of `Arm Campaign` and the other campaigns
of `ccmiss.ccx` load too. A mission that cannot be loaded is reported as `no mission named`, whatever the cause.

**Game type 3** runs the multiplayer rules without a network. The run fills in the lobby state the game
expects: every named slot is a connected player, the local slot is the host, `player<N>.team` makes the
alliances and both sides of each alliance agree to them. It then skips the lobby and starts the loading screen
itself, and before every step it sets every player's load progress to 100. `commander_death`, `mapping`,
`line_of_sight`, `los_type`, `start_positions` and the `metal` and `energy` of the local slot (which sets
every player's start) come from the scenario as in a skirmish. The packet phase of a tick never runs, so the
trace has no `net` rows.

### 3.4 Remote slots

A remote slot stands in for a player on another machine, so that the game's resource sharing, which only runs
in a network game, can be judged. It needs `game_type 3`, `controller human`, and a local player that is
not remote (`local_player`, or the first human slot by default). A scenario with a remote slot runs the share
pass of every tick as a network game does; without one, nothing differs from a scenario without these keys.
A remote slot is an error in an `order` or `spawn` line, and the `share_*` keys are errors on a remote slot and
in a scenario without one.

No packet arrives from a remote slot, so nothing of its own runs: it has no units (no commander is created for
it), no computer player, and its economy is never updated. Its metal and energy stay what the start and the
`console` lines (`nometal`, `noenergy`) make them, its storage what `metal_storage` and `energy_storage` set (0
without them), and a share it receives is booked as income but never reaches its stores. So an ally keeps
finding it the poorest and gives to it every share pass. The packets the local slots would send it are written to
the dump (`docs/trace-format.md`, section 8.23).

### 3.5 Starting at the main menu

With `frontend 1` the run builds no match from the scenario. The game starts as it does for a player, at the
main menu, and the scenario's `input` lines drive the menus until a battle starts: `input 0.<frame>` addresses
the frames drawn before tick 1 (section 4.4). The match is what the menus set up, and the run writes it to
`setup.txt` (section 3.6) when the battle loads.

- **Keys.** The keys that set the match are errors in such a scenario, since the menus set it up: `game_type`,
  `campaign`, `map`, `difficulty`, `commander_death`, `mapping`, `line_of_sight`, `los_type`, `start_positions`,
  `player_slots`, `local_player`, `block_bytes`, `search_steps`, every `player<N>.*` key, `save`, `spawn`,
  `order` and `load`. The others keep their meaning, and `ticks` is still required. `console` lines run in the
  match the menus started, as in any scenario.
- **Seeds.** The seeds are the scenario's: the main stream of `rand` is seeded when the program starts, and
  the game-logic generator and the load stream when the battle loads, as in every run.
- **What the run skips.** A run with `frontend 1` skips the intro movie and the dialogs that depend on the
  machine (the DirectX version warning, the missing sound driver, the CD player); the menus otherwise run as the
  game's. A run that sets its match up directly has no menus until it leaves the match (`ui-exit-to-menu`), so it shows none of these before then, and the DirectX version warning only when the leave first opens the main menu.
- **What the menus read.** The skirmish menu starts from the settings in the registry, and the map list and the
  sides from the game data. The kit's runs start with no saved settings, so the menu shows its defaults: four
  player slots, the first a human and the second a computer player, and the others open. A run that saves
  settings changes no other run. The music page's table of track categories starts the same in every run, since a run starts with no saved
  table: track 0 at Battle and every other track at Building (`docs/presentation-interface.md`, section 4, "`music`").
- **What the menus leave in `Game.netGameFlags`.** A match the menus start (a skirmish, or a campaign mission from its briefing) has
  `Game.netGameFlags` at 0x000C when its first tick runs: bit 2, which the menu's start sets, and bit 3, which marks a game that is not
  a network game. A run that builds its match from the scenario enters the front end's loading state
  before its first tick, and that state sets bit 2 too, so the first tick has `Game.netGameFlags` at 0x000C under game types 1 and 2 and
  at 0x0004 under game type 3, the same as a menu start: the two starts agree in this word of the trace's `game` rows.
- The 300-frame guard of `docs/ui-log.md`, "While no tick runs", holds before tick 1 too: a run that draws 300
  frames after its last `0.<frame>` line without starting the battle exits with status 2.

The scenarios of the kit that start at the main menu cover the skirmish menu: from the main menu to a battle of
two players, a map chosen from the list and an option changed (`frontend-skirmish`), and the end of that battle by
`iwin`, the end-of-game statistics and the way back to the main menu (`frontend-endgame`, with `after_end`), and a
battle played with a still mouse after the menus (`frontend-still-mouse`), and the options panel's music page and the new game
screen's side and difficulty (`frontend-menu-settings`), and the end of a campaign mission from the menus (`frontend-endmission`: New Campaign and
Start, `iwin`, the glamour screen's key press, a click on Start while the end-of-mission bars grow, the next briefing and Previous, Difficulty and
Main Menu), and the menus to the first mission of Core Contingency, a campaign whose name ends in a space (`frontend-cc-mission`: New Campaign, the Core side,
the campaign list scrolled to its end, the campaign's row and Start in the briefing), and the console's music commands in the skirmish the menus start (`frontend-console-music`), the music page's Undo Changes and the options' Cancel in the menus and in the skirmish they start (`frontend-music-undo`), the music page's playback orders with the picks they make (`frontend-music-orders`), and the briefing's Shut Up button and a glamour screen that names its sound (`frontend-krogoth-glamour`: New Campaign, the campaign list scrolled to its end, the Krogoth Encounter row, Start, `iwin` and the glamour screen), and the new campaign screen's side pictures (`frontend-side0-after-core`: New Campaign, the Side1 picture, then the Side0 picture with Core selected, Start and Start in the briefing). The multiplayer lobby is not covered. The campaign briefing's panorama and planet read the frame clock in test mode, so a run
through it repeats.

### 3.6 The setup log

Every run that does not load a saved game writes `setup.txt` when the match loads. It is the match the battle
starts with, as the match keys of a scenario (sections 3.1 to 3.3), without the slot keys only a test sets
(`player<N>.remote`, the storage keys and the `share_*` keys). The setup log of a `frontend 1` run, read back as a
scenario with the seeds and `ticks` added, sets up the same battle, and the first tick of its trace equals the
first tick of the run's.

    # bt-setup 1
    map Coast To Coast
    los_type 0
    player_slots 4
    player0.controller human
    player1.controller ai

- The first line is `# bt-setup 1`, the format's version, which the loader reads as a comment.
- Then the keys in the order of sections 3.1 and 3.2: `game_type`, `campaign`, `map`, `difficulty`,
  `commander_death`, `mapping`, `line_of_sight`, `los_type`, `start_positions`, `player_slots`,
  `local_player`, then for each slot that is not open, from slot 0 up, `player<N>.controller`,
  `player<N>.side`, `player<N>.team`, `player<N>.color`, `player<N>.metal` and `player<N>.energy`.
- **The rule:** a key whose value is its default is left out, except `map` and `player<N>.controller`, which
  are always written (`map` is required, and the controller line is what makes a slot exist). `start_positions`
  is written only as `random`. Under game type 1, `campaign` is written, and the keys the mission decides
  (section 3.3) and `player_slots` are not.
- A value is written as its key takes it: numbers in decimal, a side by its name in the game's side data, a map
  and a campaign by their names.
- A slot's start position is not in the log: with `start_positions fixed` it is the slot's number, and with
  `random` the shuffle comes from the game-logic generator, so the seeds decide it.

The stored setup logs of the kit are those of the scenarios with `frontend 1`, in `reference/setup/<scenario>.txt`.
The log of a campaign mission started from the menus (`game_type 1`) has no readback: the mission's own file decides
its slots, so the log names none, and its `map` is the name the menus leave in the match table (`Canal Crossing`), not
the mission's name in the campaign (`1: A Hero Returns`), which is what a `game_type 1` scenario's `map` takes. The
readback check skips such a log.

### 3.7 The screen size

`screen <width> <height>` sets the size the match is drawn at. The values are one of the display modes 3.1c offers in
its options: 640 480, 800 600, 1024 768, 1280 1024 and 1600 1200. Any other pair, a number that is missing or extra, or a
second `screen` line exits with status 2. With no `screen` line the size is 640 by 480, the only size the run had before
the key, and every output of such a run is the same as it was.

The run sets the size once, before the match is set up, as the game has it when a player picked a mode in its options: the
match is loaded at that size, and the loading screen before it stays at 640 by 480. A scenario with `frontend 1` has no
`screen` line: the game draws its menus at 640 by 480 and only the match at the chosen size, so the pair exits with status 2. A scenario with a `load` line has no `screen` line either: a loaded match is 640 by 480, as every match was before the key, and the pair exits with status 2. What follows the size, everywhere a scenario or a log names a screen:

- **The window.** A window position of an `input` line (section 4.4) is in a window of the scenario's size: `x` from 0 to
  `<width> - 1` and `y` from 0 to `<height> - 1`.
- **The battle view.** It is the screen less the sidebar and the bars, `128 32 <width> <height - 32>` (right and bottom
  edges excluded): `128 32 640 448` at 640x480 (`docs/presentation-gate.md`, "The four scopes").
- **The frame dump.** A frame file is `<width>` by `<height>` pixels (`docs/frame-dump.md`).
- **The recordings and the presentation module.** `presentation.bin` holds the width and the height in its header
  (`docs/presentation-recordings.md`), and the module's `PresentationLoad` carries them as `width` and `height`.
- **The core gate's frames.** The `draw` and `frame-dump` calls of a scenario at another size name it after the tick
  (`docs/core-gate.md`, "The raster group").

## 4. Scripted lines

Four keys script what the game would otherwise get from a person. Each takes at most 256 lines (`input`:
1024). A line's tick is from 1 to `ticks` (an `input` line of a `frontend 1` scenario may also name tick 0,
section 4.4); a tick after the last tick is an error. Within one tick the run
does these in this order: the `spawn` lines, the `order` lines, the `console` lines and the `input` lines,
each in file order.

### 4.1 `order`

    order <tick> <unit selector> <kind> <target>
    order 5 0:ARMCOM:1 move 700 300
    order 5 0:ARMCOM:1 build ARMSOLAR 640 260
    order 150 0:ARMCOM:1 reclaim 0:ARMSOLAR:1

An `order` line orders the units of a `controller human` slot. A slot that is not human, a slot no key names
and a selector that names no live unit at its tick are errors.

- The order is issued at the start of `<tick>`, before the first phase, so the trace sees its effect in the
  same tick.
- A unit selector is `<slot>:<unit type>:<n>`: the n-th live unit of that type owned by that slot, in the order
  of the game's unit pool (the unit type is the unit's name in the game data, any case; n is from 1 to 4000).
  `<slot>:all` is all of that slot's live units.
- A target is `x z`, two world coordinates from 0 to 65535, or a unit selector that names one unit
  (`<slot>:all` is not allowed there). With a unit selector the order is issued as if the cursor were over that
  unit.
- `move`, `attack`, `patrol`, `guard` and `reclaim` take a target. `build <unit type> x z` takes the unit type
  before the position. `dgun` (special attack) and `teleport` take a position, `unload` a position, and `load`,
  `repair` and `capture` a unit.
- `stop`, `activate`, `deactivate` and `selfdestruct` take no target. `selfdestruct` is a toggle: it cancels
  the order if a selected unit already has one. `cloak on` and `cloak off` set the cloak. `movestate <n>` and
  `firestate <n>` set the standing order, n being 0, 1 or 2 (the value the order panel's button gives).
- `qbuild <unit type> [n]` adds n (default 1, at most 99) of a unit type to the build queue of each unit the
  selector names, as a click in a factory's build menu does. `qbuild MAKENUKE` and `qbuild MAKEANTI` queue a
  missile, as the weapon-build button does; the name goes to the game as written.
- A `+` before the kind (`+move 700 300`) is the shift key: the order joins the queue instead of replacing the
  orders, and repeating an identical queued order cancels it.

Each order is given as a mouse click gives it: the selection is set to the named units, the order mode and
cursor position are set, the order is issued, and the previous selection is put back. A `build` order is
issued as a click on a build site is, so a site the game rejects exits with status 2.

### 4.2 `spawn`

    spawn <tick> <slot> <unit type> <x> <z>
    spawn 10 1 ARMLAB 640 260

Creates one unit at the start of `<tick>`, before that tick's `order` lines. The slot must be a player the
scenario names (it need not be `human`), the unit type one exact unit type name with no wildcard, and `x z` a
world position. The unit stands at that position at the height of the ground there, snapped to its footprint as
the console cheat does, and it is created finished. An unknown unit type exits with status 2.

### 4.3 `console`

    console <tick> +<command> [arguments]
    console 1 +now Film Chris Include Reload Assert
    console 10 +nometal 0 50
    console 12 +armpw 0

Types a console command as the chat line does, at the start of `<tick>`. The text after the tick starts with
the `+` and is at most 79 characters. The run drops the `+` and gives the rest to the game's command handler.

- A command that the game allows only after the cheat code does nothing until the line
  `+now Film Chris Include Reload Assert` has run, so a scenario types the cheat code first. A skirmish or
  multiplayer game also enables the commands that are only for those.
- The chat line takes the cursor from the mouse: `burnone` and `feature` act on the cell under it, and a unit name creates its unit at the world point under it. The harness, not the game, puts the cursor at the world position 640 260 before each `console` line, so that the effect of a `console` line lands in a known place. A scenario that needs another point types the line through the chat line, as `input` lines (section 4.4: `char 13`, the characters, `char 13`), after a `mouse move` there; `ui-console-unit-at-cursor` and `ui-console-wildcard-edge` do so. `move <dx> <dz>` shifts the cursor, but the next console line sets it again, so it changes nothing a scenario can see. `give`, `nometal` and `noenergy` take the local player when no slot is given.
- A unit type name typed alone creates that unit for the slot in its first argument (`armpw 1`). The name must
  be a unit type of the game, any case, with no wildcard.

The commands a line may type, by their names in the game's command table (any case):

| Group | Commands |
| --- | --- |
| Cheat code | `now` |
| Resources and players | `atm`, `give`, `nometal`, `noenergy`, `ai`, `control`, `view` |
| Sharing (they do nothing without a network game) | `sharemetal`, `shareenergy`, `shareall`, `setsharemetal`, `setshareenergy` |
| Units | `reload`, `kill`, `assign`, `selectable`, `shootall`, `doubleshot`, `halfshot`, a unit type name |
| Features and the map | `feature`, `burnone`, `burnall`, `treedeath`, `meteor`, `sealevel`, `edge`, `search`, `move`, `drop` |
| Sight | `los`, `lostype`, `mapping`, `radar`, `nowisee` |
| Interface | `iface <0 or 1>`: the interface type, 0 for left-click orders and 1 for right-click orders |
| Music | `musicmode <category>`, `cdplay <track>`, `cdstop`: the music's category, a track (0 for the next pick) and a stop (since presentation 1.20) |
| AI | `reloadaiprofiles`, `plan`, `weight`, `limit`, `printweights <slot> <file>` |
| Game end | `iwin`, `ilose` |
| No effect | `assert`, `dprint`, `mem`, `zbuffer` |

The sharing commands, `assert`, `dprint`, `mem`, `zbuffer`, `assign` (nothing is selected), `selectable`, `drop`
and `edge` change no field the trace hashes. A command that is not in the table, and a first word that is
neither a listed command nor a unit type, exits with status 2. The commands that are left out are the display,
sound (but for the three music commands), debugger and host commands, `compression`, `netstats`, `sharemapping`, `shareradar` and `include`. The three music commands reach the presentation as host events in the frame of the line (`PRESENTATION_INPUT_MUSIC_MODE`, `_MUSIC_PLAY` and `_MUSIC_STOP`, `docs/presentation-interface.md`, section 2), with the line's value, as `atoi` reads the word after the command (0 when there is none), unchecked; the sound log records what the game asks for at each (`music_category`, `music_track`, and `music_stop` for every `cdstop` line, `docs/sound-log.md`). A scenario gives values the module takes (a category from 0 to 4, a track from 0 to 16 in a session that starts at the main menu), since the module drops the others where 3.1c does not. `plan`, `weight` and `limit` are run in the class `ai` of `docs/commands.md`, and `printweights` writes the file its second argument names in the run's directory, which no output of section 7 holds.

### 4.4 `input`

    input <tick> <event>
    input <tick>.<frame> <event>
    input 20 mouse left down 384 240
    input 30 key down ctrl
    input 40 char a
    input 11.5 key down 0x13

Sends the game raw input, below the interface, so that the game's own code turns it into selections and
orders. The event is queued at the start of `<tick>`, and the interface handles it in the next frame, before the
phases of tick + 1. `<tick>.<frame>` is for the frames the game draws while it runs no tick (paused, or a dialog
open): the event is queued at the end of the `<frame>`-th frame after tick `<tick>`; the rules are in
`docs/ui-log.md`, "While no tick runs". In a `frontend 1` scenario, `0.<frame>` is the `<frame>`-th frame the game
draws from the start of the run, before tick 1, while the menus are up; elsewhere tick 0 is an error. The events, the keys, the characters and the rules the lines must keep (one mouse event and
one key or `char` event per tick, a button released at most 1 tick after its press unless the mouse moved at
least 32 units in between, a position inside the window of the scenario's screen size (640 by 480 unless a `screen` line says another, section 3.7), `steps_per_frame` 1) are in
`docs/ui-log.md`, "Scripted input". A breach is an error. A right-click gives an order only with interface type
1 and a left-click in an order mode only with type 0; a scenario that uses either types `console 1 +iface 1`
or `console 1 +iface 0` first (the default is type 0).

## 5. Saving and loading a game

`save <tick>` makes the run save the game after the step of that tick, to `savegame\harness.sav` in the run's
game directory, and write the options of the skirmish it started from beside it as `savegame\harness.opt`. The
save is the game's own saved-game file. The kit holds the stored save of its saving scenario in
`reference/saves/`; the format of the file is not specified by the kit.

`load <name>` names a scenario of the suite by its file name without the extension, one whose `save` line writes
the save (`load-midgame` loads `save-midgame`). The run starts the match as the game's load screen does,
from the files `savegame\harness.sav` and `savegame\harness.opt` of its game directory. The test harness that
plays the suite plays every saving scenario first and puts the two files it wrote in the loading run's game
directory before that run starts. A file that is missing or unreadable, a save that is not a skirmish, or a map
the game cannot load, exits with status 2 and a message that names the file.

- The options file is read as the skirmish menu's table is and the save then overwrites the fields it decides.
  A missing options file, or one of the wrong size, exits with status 2.
- **Keys it may still set:** `game_seed`, `crt_seed`, `view_seed`, `fpu_control_word`, `ticks`,
  `steps_per_frame`, `frames`, `quirks`, `pathfinder`, `quirks_tamper`, `quirks_reach`, `roundtrip` and `record`. The seeds
  take effect when the match loads.
- **Keys it may not set:** the save decides them, so a scenario with a `load` line that sets one exits with
  status 2 and names it: `game_type`, `campaign`, `map`, `difficulty`, `commander_death`, `mapping`,
  `line_of_sight`, `los_type`, `start_positions`, `player_slots`, `local_player`, `block_bytes`, `search_steps`, every
  `player<N>.*` key, `save`, `spawn`, `order` and `console`. `frontend 1` is an error too. `map` and the `player<N>.*` keys are not required.
- **The tick.** The save holds the game's tick counter, so the loaded game continues from the saved tick. The
  save is made after the step of its tick, so the first row of the loaded run's trace is tick saved tick + 1
  (901 for `save-midgame`), and the trace has no rows before it. `ticks` is the last tick traced, counted from
  the start of the game and not from the save (`load-midgame` has `ticks 1800`, like `save-midgame`). The run
  exits with status 2 if `ticks` is not greater than the saved tick, and the same holds for the ticks of
  `quirks_tamper` and `quirks_reach`.
- **What differs from an uninterrupted game.** The save does not hold the random streams. The run seeds them as
  every run does (the main stream when the program starts, the game-logic generator and the load stream when the
  match loads), so the loaded game does not match the uninterrupted one. Compare it with the stored traces of the
  loading scenario (`docs/reference-traces.md`, "A loaded game's trace").

## 6. Quirk flags

A quirk flag is a switch that changes one behaviour of the game that 3.1c has by accident or by a defect. With
every flag off the game is 3.1c, and the traces match the stored ones.

`quirks` takes a spec: a preset, then `+flag` or `-flag` words (`recommended -flag`). The preset `3.1c` is every
flag off and `recommended` is every flag on. A run with no `quirks` line is 3.1c. When any flag is on, the trace
header carries a `quirks` line (`docs/trace-format.md`, section 2).

`quirks_reach <tick> <flag name>` is for the flags whose guard no stock game data reaches. At that tick the run
makes the game reach the guard of one of three flags:

- `units.ignore-null-death-record` applies a unit-killed record whose unit id is 0;
- `units.skip-empty-yardmap` runs the commander's script step `set YARD_OPEN` on a unit with an empty yard map;
- `ai.patrol-null-enemy-skip` puts a unit in the first computer player's scout squad, sets its rally point to
  the origin and runs its scout timer with every player allied to it, so that no enemy is found.

Any other flag name is an error. With the flag off, the run faults at the guard's tick, as 3.1c does, and stops
before the last tick. The scenarios of the kit set no `quirks` line, so each plays as 3.1c.

## 7. The outputs

A test-mode run writes these files in its working directory. Two builds conform when their outputs are equal.

| File | Written | Specified by | Stored in the kit |
| --- | --- | --- | --- |
| `trace.txt` | every run: a hash per phase of each tick and a hash of the world tables | `docs/trace-format.md` | `reference/traces/<scenario>.txt`, as one digest per tick (`docs/trace-format.md`, section 9) |
| `dump.txt` | a run with `-testdump <tick>`: every hashed field after each phase of that tick | `docs/trace-format.md`, section 10 | not stored |
| `sound.txt` | every run: the sounds the game asks to start or stop | `docs/sound-log.md` | `reference/sounds/<scenario>.txt` |
| `ui.txt` | every run: the input delivered, the orders it turned into, the selection and the camera after each tick | `docs/ui-log.md` | `reference/ui/<scenario>.txt` |
| `events.txt` | every run: the sim events the presentation drains, with the tick and the drain that delivered each | `docs/events-log.md` | `reference/events/<scenario>.txt` (the digest of the log) |
| `setup.txt` | every run that does not load a saved game, when the match loads: the match it starts | section 3.6 | `reference/setup/<scenario>.txt`, for the scenarios with `frontend 1` |
| `frames/<tick>.bin` | a run whose scenario has a `frames` line: one file per listed tick | `docs/frame-dump.md` | `reference/frames/<scenario>/<tick>.bin` |
| `views/<tick>.bin` | a run whose scenario has a `frames` line (one file per listed tick), and a run with `-testdump <tick>` (that tick): the player view of the end of the tick | `docs/view.md`, "The recorded view" | `reference/views/<scenario>/<tick>.bin` (the frame ticks only) |
| `savegame\harness.sav`, `savegame\harness.opt` | a run whose scenario has a `save` line | section 5 | `reference/saves/<scenario>.sav` (the `.opt` file is not stored) |
| `replay-<subsystem>.txt` | a run with `record` lines | `docs/replay-format.md` | `tests/replay/<subsystem>/<scenario>.txt` |

The run's own `order` lines are not logged in `ui.txt`; only the orders the interface made from `input` lines
are. 