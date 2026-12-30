# Reference build and scenarios

The reference is the matching build: the source compiled with Visual C++ 5.0,
plus the harness in `src/harness/harness.cpp`. It is built on the `reference`
branch, cut from `moddable` at 875d19d5c03eb254d636077d0f0d3cd86e08ced2, with
that branch's own `tools/reference.py HEAD` (the original compiler under Wine,
and `reference/changed.txt` and checkall as the allowlist). `moddable` has no
MSVC 5 compiler, linker or Wine wrapper. It builds with clang and LLVM 22.1.8
against MSVC 5's `INCLUDE` and `LIB` directories, and
`build/modern/TotalA.exe` is what the gate checks.

A harness or engine change lands on both branches: cherry-pick the same commit
to `reference`, run `uv run tools/reference.py HEAD --traces` there, and tag a
new `reference-traces-v<n>` when a digest changes. `uv run tools/reference.py --traces`
on `moddable` does the second step in a worktree of the commit it records from
(`build/reference/branch`) and copies the traces into `reference/traces/`.

A `moddable` pull request records from the reference commit `moddable`'s data
came from (the `commit` line of its stored traces) plus its own reference
change, never from `origin/reference`'s head: a reference pull request merges
into `reference` once it is approved, without waiting for its `moddable` side,
so the head may hold changes `moddable` doesn't have. To make the commit, branch
`record/<issue>` from the stored `commit`, cherry-pick the issue's reference
commits onto it and push it. That branch is kept after the pull request merges,
since the traces name its commit: on a difference `--check` builds that commit,
fetching it from `origin` when the clone lacks it. Then run `--traces
--reference <rev>` (a pull request with no reference change of its own passes the
stored `commit`). When another re-record lands on `moddable` first, merge
`moddable`, make the commit again from the new `commit` plus your own change, on
a new branch such as `record/<issue>-2` (a pushed one is not rewritten), and
record again. Without `--reference`, `--traces` records from
`origin/reference`'s head, and refuses unless that head is the stored `commit`.

`--traces` also copies the frames the branch wrote (`reference/frames/<scenario>/<tick>.bin`, for the scenarios with a `frames` line) into this tree's `reference/frames/`, replacing the old set.
`--check` compares each such scenario's run frames byte for byte with them (docs/frame-dump.md); a missing stored frame fails.

`--traces` copies the views of those frames the same way (`reference/views/<scenario>/<tick>.bin`, docs/view.md "The recorded view"), and `--check` compares each run's `views/<tick>.bin` with them, naming the first field that differs in serialisation order (tools/viewblock.py); a missing stored view fails. The report line is `views: K of M scenarios equal, ...`.

`--traces` plays `moddable`'s scenarios: it copies this tree's
`reference/scenarios/` into the branch worktree, replacing the branch's set, so
a new scenario needs no cherry-pick to `reference`. It refuses to replace
`reference/traces/` unless the trace names equal the scenario names, and the
error lists the missing and the extra ones.

## Running a scenario

The exe takes a scenario file with `-testmode`. It starts a skirmish from the
file without menus or input, plays `ticks` game ticks, and exits with status 0.
A bad scenario or a failed check exits with status 2 and a message on stderr
that names the line.

```sh
build/modern/TotalA.exe -testmode reference/scenarios/skirmish2.txt -memset=0
WINEARCH=win64 uv run tools/playtest.py --exe build/modern/TotalA.exe \
  --testmode reference/scenarios/skirmish2.txt     # under Wine, headless
```

A `-testmode` run uses the game's headless host: it opens no window and no
DirectDraw or DirectSound device, so it needs no X display and no sound device
(`playtest.py --testmode` starts no Xvfb or audio sink and needs only `wine`).
An exe built from the `reference` branch has no headless host and exits at tick 0 without a display, so
`tracediff.py --reference a|b` starts that side with `playtest.py --xserver`, an invisible Xvfb display.

The FPU check ignores the infinity-control bit, which no x87 since the 80387
uses, so both `0x9001F` and Wine's `0xD001F` pass.

## Scenario format

The format of a scenario file (every key, the scripted `order`, `spawn`, `console` and `input` lines, the game
types, loading and saving a game, the quirk flags, and the end of a run) is specified in
[docs/scenario-format.md](../docs/scenario-format.md), which the data kit ships. It is the one source: this page
keeps the commands of the tools that play scenarios.

## Saving and loading a game

The saving run's `harness.sav` is stored by `--traces` in `reference/saves/<scenario>.sav` (`harness.opt` is never
stored), and `--check` compares the modern build's with it by decoded contents (`tools/savefile.py`, which leaves
out the bytes the format takes from the clock or from uninitialised memory) and reports `saves: N of N equal`.
`tools/reference.py` (`--check`, `--traces`, and the tools that play the suite) plays every scenario with no `load`
line first, then the loading ones; it copies the saving run's `savegame/harness.sav` and `savegame/harness.opt` out
of its game copy and places them in the loading run's own game copy before that exe starts (both files are removed
from a game copy first, so a file of the install never stands in). The two runs are separate processes. Once the
loading run has loaded the game, its map name, which the presentation recording's load record and the display
log's `terrain` items carry, is the saved game's. A loading
scenario whose saving scenario is not played, fails, or writes no save or no options file fails, with a message that
names both. `tools/tracediff.py` does both steps for a scenario with a `load` line.

By hand, play the saving scenario with `--collect savegame/harness.sav --collect savegame/harness.opt` (the files land
in the run's directory), then the loading one with `--put savegame/harness.sav <that file> --put savegame/harness.opt <that file>`:

```sh
WINEARCH=win64 uv run tools/playtest.py --exe build/modern/TotalA.exe --testmode reference/scenarios/save-midgame.txt --collect savegame/harness.sav --collect savegame/harness.opt
WINEARCH=win64 uv run tools/playtest.py --exe build/modern/TotalA.exe --testmode reference/scenarios/load-midgame.txt --put savegame/harness.sav <run directory>/savegame/harness.sav --put savegame/harness.opt <run directory>/savegame/harness.opt
```

## Quirk flags

The flags are listed in `src/quirks/quirks.def`. A normal run takes a spec with the `-quirks=<spec>` switch, in the
same syntax as the `quirks` key (the spec's section 6); with no spec every flag is off, which is 3.1c. In test mode
the scenario's `quirks` key sets the flags and they are frozen.

`reference/tests/quirks-tamper.txt` (a `quirks_tamper` line) trips the freeze check on purpose, and is expected to
exit with `testmode: quirk flags changed at tick <n>`:

```sh
uv run tools/playtest.py --exe build/modern/TotalA.exe --testmode reference/tests/quirks-tamper.txt --game-dir ~/.ta
```

`reference/tests/quirks-<flag name>.txt` reaches the guard of each flag a `quirks_reach` line names, with
`quirks 3.1c +<flag name>`:

```sh
uv run tools/playtest.py --exe build/modern/TotalA.exe --testmode reference/tests/quirks-units.ignore-null-death-record.txt --game-dir ~/.ta
uv run tools/playtest.py --exe build/modern/TotalA.exe --testmode reference/tests/quirks-ai.patrol-null-enemy-skip.txt --game-dir ~/.ta
uv run tools/playtest.py --exe build/modern/TotalA.exe --testmode reference/tests/quirks-units.skip-empty-yardmap.txt --game-dir ~/.ta
uv run tools/playtest.py --exe build/modern/TotalA.exe --testmode reference/tests/quirks-units.initial-order-missing-field-zero.txt --game-dir ~/.ta
```

Each runs to the last tick. With the `quirks` line removed, the exe faults at the guard's tick, as 3.1c does, and
the run stops before the last tick.

## UI logs

`--check` compares each run's `ui.txt` line by line with `reference/ui/<scenario>.txt` and reports the first line
that differs (format and meaning in [docs/ui-log.md](../docs/ui-log.md)). It fails when a stored log has no
scenario, when a `ui-*` scenario has no stored log, and when a `ui-*` scenario's run makes no control group, selects
no unit and sends no command of the interface (input that does nothing is a broken scenario). A scenario with no
stored log is only counted. `--traces` copies the logs the reference branch wrote into `reference/ui/`. A scenario
with `input` lines runs at one step per frame even under `--steps-per-frame`.

## Interface commands

`--check` decodes the interface's records of each run's `commands.txt` (`tools/interfacelog.py`) and compares them
line by line with `reference/commands/<scenario>.txt`, naming the first record that differs (format in
[docs/commands.md](../docs/commands.md), section 2.1). Every scenario with `input` lines has a stored file; one
without them must have none, and its run must send no command of the interface. A stored file with no scenario
fails. The reference branch writes `interface.txt` in the decoded form, and `--traces` copies the files it stored
into `reference/commands/`.

A scenario with `input` lines and no `frontend 1` is played a second time from the `commands.txt` of its own run, in the
same mode (`-testcommands`, [docs/commands.md](../docs/commands.md), section 2.2): the run `<scenario>+commands` starts when the
scenario's run has finished, must give the scenario's stored traces, and its interface records must decode to the
stored file. Its lines follow the scenario lines, with `<K> of <N> runs from commands.txt equal` after the total. A
scenario of `REPLAY_LEFT_OUT` (in `tools/reference.py`, each with its reason) has its run reported as `left`: its
records are judged, its traces are not, and it neither stops the other runs nor keeps its trace; an entry whose run
is equal fails until it is removed, except under `--end-of-tick`: the listed fields are in the `view` row, which the
end-of-tick state leaves out, so an equal run is reported as `left out (equal at end of tick)` and fails nothing. The lines of the event kind that `COMMANDS_LEFT_OUT` names for a scenario are left out of its interface records, in both of its runs, and reported as `left`; an entry whose run has none fails until it is removed. A run from `commands.txt` that differs gets no tracediff, since the reference
build has no such run: compare its kept trace with the scenario's own (`tools/tracediff.py --traces`). Only a plain
`--check` (with or without `--tier`, `--both-modes`, `--poison` or `--end-of-tick`) plays them.

## Interface paths

Every way the interface sends a command, changes the selection or a control group, or scrolls the view, with the
scenarios whose `input` lines drive it (the events are in [docs/commands.md](../docs/commands.md), section 8).

| Path | Scenarios |
| --- | --- |
| Click selection, Shift-click to add, a click on the ground to clear | ui-click-select |
| Box selection, Shift-box to add | ui-drag-select |
| Right-click order on the ground or a unit (interface type 1) | ui-click-select, ui-right-click, ui-scroll-groups |
| Left-click order in an order mode (interface type 0) | ui-left-click-orders |
| Command characters `a`, `p`, `m`, `s`, `d`, and Escape | ui-keys, ui-left-click-orders |
| An order with Shift held (queued) | ui-keys (a command character), ui-scroll-groups (right-click) |
| Self-destruct toggle (Ctrl+D), set and cancelled | ui-keys |
| Control groups: Ctrl+digit makes, Alt+digit recalls | ui-groups, ui-scroll-groups |
| Control groups after `+switchalt`: a plain digit recalls, Alt+digit opens a build page | ui-groups-switchalt |
| A right click with the chat line, the pause or the options menu open closes none of them | ui-chat-right-click |
| The chat line, the tab menu and the share dialog at 1024 by 768: each drawn at the bottom of the screen, closed by Escape, Escape and Cancel | screen-chat-1024 |
| A factory in a control group: the unit it builds joins | ui-scroll-groups |
| Build menu of a factory: +1, +5 with Shift, -1, -5 | ui-build-menu, ui-scroll-groups |
| Build menu of a builder: sites placed, with Shift | ui-build-place |
| Build menu of a builder: a site refused (notoktobuild), the right button ending the order mode | ui-build-place |
| Build placement after the console's `view` command, with line of sight on: sites hidden from the viewer refused, a site the viewer sees and the controller has no eye on accepted on top of a unit | ui-view-place |
| Minimap: a click scrolls, a drag scrolls, a click in an order mode orders | ui-left-click-orders, ui-right-click, ui-scroll-groups |
| Scrolling by the screen edge and by the arrow keys | ui-scroll-groups |
| Camera save (Ctrl+F5) and restore (F5), follow (`n`, `t`) | ui-scroll-groups |
| Ctrl selection keys: C (commander), Z (same types), A (idle), S (visible), V (a category) | ui-scroll-groups |
| Pause and resume (the Pause key) | ui-dialogs |
| The options menu (F2): the interface type (the option the tick reads) and the text lines, saved with OK | ui-dialogs |
| The options menu's game speed slider at its end (21): the speed 20 and `Game Speed  +10` | ui-message-keys |
| The message log's keys: F3 aims the camera at the next message's unit, F12 empties the log | ui-message-keys |
| The exit menu: Cancel, Exit Game with No and with Yes (PLAYERS_LEAVE_GAME) | ui-dialogs |
| The score option (F4, code 229): the score panel slides up and down; a defeated player's place closed with the panel up (PLAYERS_COMPACT_RANKS) | ui-score-panel |
| The interface's timers in thirtieths of a second: the score panel's kill and loss flashes, the share dialog's player list held below and above its edge, and the metal slider's end button held past its 15 steps, then the chosen metal given to a player | ui-held-timers |
| Build menu pages: the `.` and `,` characters and the NEXT and PREV buttons (`nextbuildmenu`) | ui-score-panel |
| The options menu's Cancel after a slider move: the speed back with no `speed` record | ui-score-panel |
| The debug hotkeys `=` and `]` (F11, with `debug_keys 1`) | ui-debug-keys |
| The share dialog of game type 3 (`h`): metal, energy, the selected units and the map | ui-share-chat |
| The chat line (Enter): a message | ui-share-chat |
| The chat line: a `+` console command | none: the console scenarios cover the commands as `console` lines, and the reference hook in `CmdATM` changes the code of other functions of its file |
| The chat line: a unit-name word with a wildcard typed near the map's right edge, whose later units start past the edge | ui-console-wildcard-edge |
| The defeated player's dialog: the watch prompt (a hosted match, the host watching, no computer player alive) and its second choice (PLAYERS_LEAVE_GAME) | ui-watch-prompt |
| The watch-mode notice: the host's commander lost while a computer player lives | ui-watch-notice |
| The menus before the battle: the main menu to a skirmish, the map from the list, an option changed | frontend-skirmish |
| The new campaign screen's side pictures: Side1 pressed (Core), then Side0 pressed with Core selected (Arm again) | frontend-side0-after-core |
| A match started from the menus and played with a still mouse: the pointer is where the cursor was | frontend-still-mouse |
| The console's music commands (`musicmode`, `cdplay`, `cdstop`) in a match the menus start, and the end of a fade to category 4 | frontend-console-music |
| Input in the first frames after a load | load-input |
| Two key events of one frame window while the game is paused: Ctrl is read as the frame leaves it, so a group is made or not | ui-ctrl-window |
| Selections of more than 64 units: a box select, Ctrl+Z over their types, groups of 161 and 101 units, a recall with Alt that leaves more than 64 units outside the group | ui-big-selection |
| A unit that dies in the frame of a box select, of Ctrl+A, of a category key and of a group recall | ui-big-selection-b |
| F1 (code 226): the unit info dialog over a build button and over a unit, with Shift and over the ground | ui-unit-info |
| Build menu page 2 of a lab, whose buttons are `download/*.TDF` units | ui-download-pages |
| The options menu's interface page: Left Click and Unit Chat changed, then Undo | ui-options-speed-undo |
| The options menu's visual page after console lines (`+dither`, `+tshadow`, `+fshadow`, `+shadow`): Shadows, Undo, Restore and Cancel | ui-options-visual-restore |
| The options menu's sound page (mode, effects volume, speech, Test, Undo, Restore, Cancel) | ui-options-sound-pages |
| The options menu's music page with no disc | ui-options-music-page |
| The share dialog and the tab menu's Watching option of the local slot (game type 3) | ui-share-flag |
| The exit menu's Restart button: the restart dialog, its Cancel and Resume | ui-restart-dialog |
| The end of a match: the fade, the end-of-game statistics, and Main Menu back to the main menu | frontend-endgame |
| The options menu's music page reached from the menus: the track type and mode buttons, Undo Changes, Restore Defaults and Cancel | frontend-menu-settings |
| The options menu's music page with no tracks: track 0's type, Undo Changes and Cancel, which put nothing back, and the disc buttons | ui-options-music-no-tracks |
| The music page's Undo Changes and the options' Cancel with 16 tracks, in the menus and in a match the menus start, with the track display above 1; the in-match options pause and resume the music | frontend-music-undo |
| The music page's playback order before a pick: Random for a match's load, then Repeat, Play All and Random with the console's `cdplay 0`, and Stop with the order Repeat | frontend-music-orders |
| A campaign briefing's Shut Up button pressed twice, and the glamour screen of a mission that names a glamour sound (Krogoth Encounter) | frontend-krogoth-glamour |
| The new game screen's side and difficulty: kept through Previous Menu, and put back by the skirmish screen | frontend-menu-settings |
| The options panel's speed page in watch mode: the Game slider, Undo Changes and Restore Defaults ask for no speed | ui-watch-speed |
| Two key codes pending together while the game is paused: the page that the first opens drops the second, and two control groups come in the order of their keys | ui-pending-keys |
| The digit keys 3 and 9 on a lab with three build pages | ui-pending-keys |

## Event logs

`--check` makes the digest of each run's `events.txt` and compares it line by line with `reference/events/<scenario>.txt` when that file exists, and `--traces` writes the digests of the logs the reference branch wrote into `reference/events/` (the stored files are digests, as the traces are: a tick, a phase, a record count and a hash for each run of records, and after the last run of each tick a `<tick> tick <count> <ordered> <set>` line that leaves the phase out and keeps the order only for the kinds whose order counts (`bt-event-digest 2`); format in [docs/events-log.md](../docs/events-log.md)). When a digest differs, the check plays the reference build of the stored traces and the exe, and names the first differing record (`tools/tracediff.py --events`). With `--end-of-tick` the digests are compared on their `tick` lines alone, and the record named is the first one that differs under the same rule (`tools/tracediff.py --events --end-of-tick`).

## Display logs

`--check` compares each run's `display.txt`, the digest of every frame it drew, line by line with
`reference/display/<scenario>.txt` and names the first frame that differs, and for a scenario with a `frames` line it
compares the run's `displaylist.txt` with `reference/displaylists/<scenario>.txt.xz` (every frame up to the last
`frames` tick, xz compressed) and names the first frame and item that differ (format and meaning in
[docs/display-log.md](../docs/display-log.md)). With a game directory, `--check` also replays the stored lists
(`tools/displayreplay.py --check`): the exe draws each list from blank targets and every frame it draws at a `frames`
tick must equal the stored frame, byte for byte. `--tier` compares the tier's digests and
the full `--check` all of them. When a digest differs at a frame no stored list holds, the check plays the reference
build of the stored traces and the exe with `-testdisplay <tick>` and names the first differing item
(`tools/tracediff.py --display`). A stored file with no scenario fails, and a scenario with no stored digest is only
counted. `--traces` copies the files the reference branch wrote into `reference/display/` and, compressed with xz,
`reference/displaylists/`.

## Presentation recordings

`--check` plays each scenario that has a stored recording with `-testrecord` and compares the run's `presentation.bin` and
`scopes.txt` byte for byte with the unpacked `reference/presentation/<scenario>/presentation.bin.xz` and `scopes.txt.xz`,
naming the frame (or the line) that differs; the report line is `presentation recordings: K of M equal, ...`. A stored
recording with no scenario fails, and a scenario with none stored is only counted. `--traces` plays every scenario with
`-testrecord` on the reference branch, and copies the two files into `reference/presentation/`, xz compressed
(preset 9 extreme). The recordings are not in git: `reference/recordings.txt` lists each one's sha256, size, path and
release tag, and the files are GitHub release assets named by their sha256. `uv run tools/recordings.py fetch` places them
(through a cache shared by all worktrees, `~/.cache/bt-recordings`) and `check` verifies them.

`push` uploads what a regeneration changed and rewrites those lines of the manifest: run it after `--traces` and commit the
manifest. One push makes one release, which holds only the recordings whose hash the manifest does not name (more than 1000
make a second one); its tag, `recordings-<hash of the assets' hashes>`, comes from its content, and with nothing changed a
push makes none. A line it leaves alone keeps its release, among them the `recordings-<first two hex digits of the sha256>`
releases made before #1535. A release is never overwritten or deleted: older commits and other branches download from it.
How `push` uploads depends on the host. With the [bwai sandbox](https://github.com/ozgb/bubblewrap-ai)'s append-only
`gh-release` on `PATH`, it uploads through that and nothing else: a refusal from it is an error. On a host without
`gh-release` it uploads with `gh`, signed in with rights to the repository: it makes the release when the tag has none
(titled with the tag, with no notes, not marked latest), uploads only the assets the release lacks, without `--clobber`,
and stops at a draft release, at an asset of one of those names with another size, or at one that never finished
uploading. Nothing on that path edits or deletes a release or an asset, but only the tool sees to it: the broker's
append-only guarantee does not apply there. On both paths every new tag points at one fixed commit that no branch contains
(`ANCHOR` in `tools/recordings.py`), so an ordinary fetch does not bring the tags along.

A branch that regenerates recordings and meets a moddable that changed the manifest merges `origin/moddable`, takes
moddable's manifest (`git checkout origin/moddable -- reference/recordings.txt`), regenerates with `--traces` if moddable
changed any recording, and runs `push` again. `push` writes the manifest from the files on disk, so a recording that is not
there loses its line. The gate cache key covers the manifest, not the files. Format and meaning in
[docs/presentation-recordings.md](../docs/presentation-recordings.md); `tools/presentationrec.py` reads a recording.

## Traces

In test mode the exe writes `trace.txt` in its working directory: a hash of the
game state after each phase of each tick, then a hash of the world tables, flushed
every tick. LF line endings. The header lines, the phases and their order, what each
row covers, the hash and the pointer IDs are defined in
[docs/trace-format.md](../docs/trace-format.md); the hashed fields are
`data/trace_schema.json`. Two builds conform when their traces are identical.

When any quirk flag is on, a `quirks <8 hex digits hash> <spec>` line follows
`fpu_control_word`. With every flag off the line is absent, so the traces of 3.1c do
not change.

`tools/playtest.py --testmode` copies `trace.txt` (and `dump.txt`) into the
run's directory under `build/playtest/`, and copies `commit.txt` from the exe's
directory into the game directory for the header.

## Dumps

`-testdump <tick>` (`--testdump <tick>` for playtest.py, with `-testmode`) also
writes `dump.txt`: every hashed field after each phase of that tick, the `world`
tables included, and the state that only one module reads, which the rows do not hash since
trace format 8 (the records of weapons, orders, movement, units and scripts; the reference
build writes the same records as the modules do). It is ignored without `-testmode`; a value that does not parse
exits with status 2. A dump of a large map is large: the cells, the explored
grids and the pass maps are one line per record. The line format, the paths and
the pointer IDs (`unit:12`, `heap`, `null`, and so on) are in
[docs/trace-format.md](../docs/trace-format.md), "dump.txt" and "Pointer IDs".

A field that differs between two builds is the same `<tick> <phase> <path>`
with another `<value>`.

## Timing

A `timing.on` file in the game directory (`tools/playtest.py --put timing.on FILE`) turns on the timing mode of a `-testmode` run. It writes no trace, hashes, logs or presentation files (`-testdump`, `-testrecord`, `-testcommands`, `-testreplay` and `-testpresent` are refused with it), so the run measures the game and not the harness, and writes `timing.txt` when it ends:

```
bt-timing 1
load <counter units from the harness start to the start of tick 1>
wall_counter <counter units of the whole run>
wall_ms <milliseconds of the whole run>
tick <tick> <counter units from the start of the tick to its end>
frame <tick> <counter units from the end of the last tick or frame to the frame being drawn into the screen surface>
```

A `counter_hz <rate>` line, when the exe writes it (the reference build does), is the counter's rate; without it the rate is `wall_counter` over `wall_ms`, which `tools/perfcompare.py` snaps to a round rate. The tick figure is the game's step with its phases; the frame figure is the game's drawing into its surface, apart from the present. A timing run changes nothing the game computes: a run with the hashes on plays the same match, and the gate's traces are those of that run.

`uv run tools/perfcompare.py` runs two or more builds (and the clean-room core) on the same scenarios, refuses to time them unless their end-of-tick hashes are equal, and alternates the timed runs; the scenarios it is made for are in `tools/perfscenarios/` (btm's `duel`, `battle`, `air-battle` and `brawl150`, and `growth`, whose unit count grows in steps). A scenario takes at most 256 `spawn` lines, so `growth` reaches large counts with two computer players that build. It is a report, not a gate. Wine is a confounder: a headline number comes from Windows.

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
| ai-antinuke-intercept | The Pass | 2 | 5960 | A computer player's anti-nuke silo with a stockpiled missile intercepts a nuke a human silo launches into its coverage (`ai 1` hands slot 1 to the computer after its `qbuild MAKEANTI`), so the squad manager's retargeting of an interceptor finds a projectile and aims at it |
| ai-antinuke-pair | The Pass | 2 | 5960 | Three computer-player anti-nuke silos side by side, each with a stockpiled missile, intercept three nukes that three human silos launch together: one missile's detonation sweeps another interceptor missile, whose own detonation sweeps a third in turn, so the interceptor sweep nests two levels deep |
| ai-react | The Pass | 2 | 600 | Spawned light infantry attack the Core commander beside a Core factory, a fusion plant and four metal makers, so its computer player reacts to the attack and its build timer queues a build (`SIM_EVENT_BUILD_QUEUE_SOUND`); the console dumps the weights (`printweights`) and runs `plan`, `weight` and `limit` |
| ai-squads | The Pass | 3 | 2400 | With the map shown and line of sight off, control groups 2, 3, 6, 7, 8 and 9 of the human slot 0 become the squads of a computer player when `ai 0` hands the slot over (the assault, escort, squad scout and spatial timers, and the rebalance of the assault squads, then a gun tower and a factory in its squads), and a block of 80 idle Core units of the human slot 2 appears where the spatial timer's next probe lands, so that the probe sees more than 64 units |
| allied-victory | Metal Heck | 4 | 2400 | Game type 3: players 0 and 1 allied against players 2 and 3, whose commanders self-destruct, so allied victory ends the run early |
| commander-death | The Pass | 2 | 1800 | The human Arm commander self-destructs, so commander death ends the run about 150 ticks later |
| commander-respawn | Lava Highground | 2 | 600 | Game type 3 with `commander_death 2`: the first human Arm commander self-destructs and a new one is placed on a lava map, so the respawn runs its height check |
| console-burnall-big-map | Icy Bergs | 2 | 40 | Console: `burnall` on the largest map the suite plays (774,400 cells), the features module's worst tick: its fuel is about one for each cell of the map |
| console-economy | The Pass | 2 | 200 | Console: resources (`atm`, `nometal`, `noenergy`, `give`), the share commands, the AI toggle (`ai`) and the player switches (`control`, `view`) |
| console-edge | The Pass | 2 | 1500 | Console: `edge` cuts the playable width and height in at tick 2, so the computer players' build range is smaller from tick 990, and puts them back with its defaults at tick 1200 |
| console-features | The Pass | 2 | 300 | Console: `feature`, `burnone`, `burnall`, `treedeath`, `meteor` (a shower, meteors on and off) and `sealevel` |
| console-ilose | The Pass | 2 | 100 | Console: `ilose`, so the local side loses its units and the run ends at tick 30 |
| console-iwin | The Pass | 2 | 100 | Console: `iwin`, so the other side loses its units and the run ends at tick 30 |
| console-sealevel-cursor | The Pass | 2 | 60 | Console lines of one tick that change what the next line's cursor reads: `armpw` before and after `sealevel 40` (the second unit made at the new sea level), `sealevel 0` then `corak` (back on the ground), and `feature Tree1` then `burnone`, which finds the tree |
| console-sight | The Pass | 2 | 200 | Console: `los`, `lostype`, `mapping`, `radar`, `nowisee`, then `ai` and `reloadaiprofiles` |
| console-units | The Pass | 2 | 300 | Console: unit names typed alone, `move`, `reload`, `kill`, the damage toggles, `search`, `edge`, `assign` and `selectable` |
| display-chat-dither | The Pass | 2 | 120 | The chat line types and sends `+dither`, so the fog is dithered (`sprite_lit`, `sprite_erase`, `dither`) |
| display-debug-overlay | The Pass | 2 | 60 | Debug mode (F11 after the cheat code) and its occupancy overlay (`polygon`) |
| display-tab-menu | The Pass | 2 | 60 | Game type 3: Tab opens the in-game tab menu, whose current button has a lit box (`outline_lit`) |
| duel-coast-to-coast | Coast To Coast | 2 | 5400 | Two Core players on Coast To Coast, three minutes, difficulty 2 |
| duel-great-divide | Great Divide | 2 | 3600 | Two Arm players on Great Divide, random start positions, two minutes |
| duel-pass-dark | The Pass | 2 | 2700 | Two players on The Pass with the map unmapped and line of sight off, ninety seconds |
| duel-shore-to-shore | Shore to Shore | 2 | 2700 | Arm against Core on Shore to Shore with 5000 metal and energy, no commander death, difficulty 0 |
| edges-economy-targeting | The Pass | 3 | 260 | Economy and targeting edge cases: an extractor over the map edge, a slot 2 unit, a cloak payment, a veteran commander against a building, a swarm of more than 50 targets for an AI unit, stacked units, a paralyzer, a kamikaze unit, a fire order of 0, and an attack on ground under the sea (`sealevel`) |
| edges-targeting-lead | The Pass | 3 | 1300 | Targeting edge cases: an aim at ground whose height equals the sea level (`sealevel 1`), a human unit that picks an enemy building because of `shootall`, and a laser tower that kills fourteen patrolling constructors in turn, so that the lead of a veteran is checked at 4, 5 and 6 kills |
| eight-full-moon | Full Moon | 8 | 9000 | Eight players on Full Moon, alternating sides, five minutes |
| eight-greenhaven | Greenhaven | 8 | 5400 | Eight Arm players on Greenhaven, random start positions, three minutes |
| eight-pincushion-teams | Pincushion | 8 | 12600 | Eight players on Pincushion in four allied pairs, seven minutes |
| endgame-army | The Pass | 2 | 100 | Console: `iwin` at tick 30 while the human Arm side has four Peewees besides its commander, so the match ends; with `after_end` the run goes on for 4 frames, and the removal of every unit after the ended frame, in which the commander's death (`commander_death` 1) kills the Peewees and each explodes as it is removed, raises its events in the next frame of the presentation recording |
| features-forest-fire | Cavedog Links CC | 2 | 7100 | Eight silos spawned on Cavedog Links CC launch nukes at its forests, timed to land in one tick, so 1,411 trees burn together (the pool of 2,048 spots is two thirds full), up to 31 of them spread their fire in one tick and all 1,411 burn out in one tick: the features module's worst tick for fire, whose fuel `tools/reference.py` reports as "fuel max" |
| load-camera | The Pass | 2 | 160 | The game `save-camera` saved at tick 100, loaded: the camera starts where the save holds it, in frames |
| long-great-divide-2p | Great Divide | 2 | 54000 | Two players on Great Divide for 54000 ticks (thirty minutes), a long run that no commander death ends |
| long-greenhaven-8p | Greenhaven | 8 | 54000 | Eight players on Greenhaven in two allied teams of four for 54000 ticks (thirty minutes), a long run |
| los-radar-cloak | The Pass | 2 | 700 | A cloaked Arm commander with a Core unit inside its decloak distance (the cloak pass), then the Arm player puts two units in control group 9 and takes the computer's place (the spatial timer's `GetSeenUnitsInRadius`), line of sight off and the map shown |
| mission-build-unit | Ice Base Baryn | 2 | 400 | Game type 1 on Easy: a finished advanced kbot lab is spawned beside the human lab, so the victory condition `BuildUnitType` ends the run early |
| mission-capture | Kaki Island Assault | 2 | 1000 | Game type 1 on Easy: the human commander captures a spawned enemy geothermal plant (`capture`), so the victory condition `CaptureUnitType` ends the run early |
| mission-cc-skeeters | Core Contingency mission 1 | 2 | 200 | Game type 1 on Easy, the campaign named in quotes because its name ends in a space: two Arm patrol boats made for the player (Skeeters) are ordered through three moves with turns, so a Skeeter's model turns with its heading |
| mission-cheats-locked | Sub Hunting | 2 | 300 | Game type 1 on Easy: the chat line types `+los` and `+mapping` with no cheat code first, which a campaign mission does not allow, so the match is the same as without the lines |
| mission-core-tanks | Core mission 1 | 2 | 150 | Game type 1 on Easy: four of the player's Core tanks (CORAK) are ordered to move, so the model of a tank turns with its heading |
| mission-defeat | Sub Hunting | 2 | 2400 | Game type 1, the Arm Very Short campaign on Easy: the human sonar buoy self-destructs, so a defeat condition ends the run early |
| mission-defeat-all-units | Between Two Lakes | 2 | 600 | Game type 1 on Easy: every human unit self-destructs, so the defeat condition `AllUnitsKilled` ends the run early |
| mission-defeat-of-type | Sub Hunting | 2 | 600 | Game type 1 on Easy: both human advanced subs self-destruct, so the defeat condition `AllUnitsKilledOfType` ends the run early |
| mission-defeat-passes-x | Lightning Recon | 2 | 500 | Game type 1 on Easy: a spawned enemy light kbot is ordered across the line, so the defeat condition `AnyUnitPassesX` ends the run early |
| mission-kill-mobile | Com Pattern Five | 2 | 600 | Game type 1 on Easy: the second player's units self-destruct, so the victory condition `KillAllMobileUnits` ends the run early |
| mission-kill-of-type | Raid on Vetes | 2 | 600 | Game type 1 on Easy: the second player's units self-destruct, so the victory conditions `KillAllOfType` and `KillUnitType` end the run early |
| mission-passes-x | Force the Strait | 2 | 800 | Game type 1 on Easy: a spawned human transport ship is ordered across the line, so the victory condition `UnitTypePassesX` ends the run early |
| mission-passes-z | Cutoff in Sector 6895 | 2 | 500 | Game type 1 on Easy: a spawned human commander is ordered across the line, so the victory condition `UnitTypePassesZ` ends the run early |
| mission-radius | Battle of Ansapp Sea | 2 | 12000 | Game type 1 on Easy: the human carrier is ordered into the target radius, so the victory condition `MoveUnitToRadius` ends the run early |
| mission-timer | Brawler Buildup | 2 | 37000 | Game type 1 on Easy: the second player's gunships self-destruct, so `KillAllOfType` holds and the victory condition `VictoryTimerRunsOut` ends the run at tick 36210 |
| mission-victory | Sub Hunting | 2 | 2400 | Game type 1 on Hard: the second player's subs self-destruct, so a victory condition ends the run early |
| orders-build-patrol | The Pass | 2 | 600 | Human Arm commander builds a solar collector, then patrols (`build`, `patrol`) |
| orders-guard-reclaim | The Pass | 2 | 600 | Human Arm commander builds a solar collector, guards it, then reclaims it (`build`, `guard`, `reclaim`) |
| orders-move-attack | The Pass | 2 | 600 | Human Arm commander moves, attacks the Core commander, then the whole slot moves (`move`, `attack`, `<slot>:all`) |
| orders-reclaim-feature | The Pass | 2 | 300 | Human Arm commander reclaims a tree the console places (`feature`, `reclaim` at a position), so features' `ReclaimFeature` answers a RECLAIM event at tick 245 |
| quad-fox-holes | Fox Holes | 4 | 7200 | Four players on Fox Holes, alternating sides, four minutes |
| quad-king-of-the-hill | King of the Hill | 4 | 9000 | Four players on King of the Hill in two allied teams of two, five minutes |
| quad-lava-highground | Lava Highground | 4 | 5400 | Four Arm players on Lava Highground, random start positions, three minutes |
| quad-two-continents | Two Continents | 4 | 6000 | Four players on Two Continents in teams of players 0 and 3 against 1 and 2, random start positions, 100 metal and energy |
| save-camera | The Pass | 2 | 120 | A minimap drag of the camera, then a save at tick 100 |
| screen-chat-1024 | The Pass | 3 | 60 | At 1024 by 768, game type 3 with a remote ally: Enter opens the chat line, Tab the tab menu and `h` the share dialog, each drawn from the bottom of the larger screen (a layer whose file gives a negative `ypos` is placed by the screen's height when it opens), and Escape, Escape and Cancel close them, in frames |
| screen-hover-1600 | The Pass | 2 | 100 | At 1600 by 1200 (`screen 1600 1200`), the mouse rests on an Arm unit of the player, a Core unit of the other player and an Arm plant half built, each standing still, so the status bar's name, bars and team colour square are drawn at the bottom of the larger screen |
| screen-options-1024 | The Pass | 2 | 12 | At 1024 by 768, the in-game options panel opened and paged through (first, sound, music and visual pages) and cancelled, in one tick, since the game stops while the panel is open |
| screen-options-1600 | The Pass | 2 | 12 | At 1600 by 1200, the in-game options panel opened and paged through (first, sound, music and visual pages) and cancelled, in one tick: the light bar's flip covers the panel's rows, which stay 128 to 480 at every screen size |
| screen-panels-1024 | The Pass | 2 | 50 | At 1024 by 768, a finished Arm lab is selected, so its build menu is drawn, and F1 over a build button opens the unit information dialog, which its OK button closes |
| sensors-floating-teeth | Hundred Isles | 2 | 400 | Human Arm commander with dragon's teeth owned by the AI player in its camera view (`spawn` for two slots, the feature draw through `IsFootprintVisible` and `IsExplored`) |
| sensors-floating-teeth-los-off | Hundred Isles | 2 | 400 | The same with `line_of_sight 0`, so the feature draw goes through `IsSeen` |
| share-all | The Pass | 2 | 960 | Game type 3: a human slot shares metal, energy and its map with an allied remote slot (`player<N>.remote`), so metal and energy shares and the share map are sent on tick 900 |
| share-energy | The Pass | 2 | 300 | Game type 3: a human slot shares energy with an allied remote slot every 60 ticks |
| share-metal | The Pass | 2 | 300 | Game type 3: a human slot shares metal with an allied remote slot every 60 ticks, each share capped by the remote's storage |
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
| ui-antinuke-range | The Pass | 2 | 3620 | A human Core anti-nuke builds one missile and is selected: the minimap draws its coverage as a dashed circle (`circle_dashed`) |
| ui-big-selection | The Pass | 2 | 96 | A box select of 101 units of three types (more than 64), Ctrl+Z (every unit of their types), Ctrl+2 and Ctrl+1 making groups of 161 and 101 units with the group digits drawn, Ctrl+A, and Alt+2 without Shift replacing a selection of 101 by group 2 (more than 64 units outside the group), then a right-click order, in frames |
| ui-big-selection-b | The Pass | 2 | 184 | Five units self-destruct, each timed to die in the frame of a box select, Ctrl+A, a group recall, Ctrl+S and a category key (Ctrl+W) over them, so the selection must leave out a unit that has just died, in frames |
| ui-build-menu | The Pass | 2 | 200 | Scripted build menu clicks, the build menu and its queue counts in frames |
| ui-build-place | The Pass | 2 | 200 | Scripted build placement (`IssueMobileBuildOrders`), a refused site and the right-button cancel, in frames |
| ui-chat-right-click | The Pass | 2 | 200 | A right click leaves the chat line, the options menu and the pause open: Enter opens the chat line (SmallButton), a right click and two typed characters leave it open; F2's options menu stays open after a right click until Escape |
| ui-click-select | The Pass | 2 | 120 | Scripted click selection (`input`, interface type 1), the commander and unit panels in frames |
| ui-console-unit-at-cursor | The Pass | 2 | 40 | After the cheat code, the mouse moves away from the console point and `+armcom` typed through the chat line creates the unit under the cursor, which a click then selects |
| ui-console-wildcard-edge | The Pass | 2 | 40 | After the cheat code, a minimap drag scrolls the view to the map's right edge, and `+armfa*` typed through the chat line with the pointer near that edge makes its three matching unit types: the shift after the first puts the next position past the edge, so the second and third units start again at the left of the map, 160 units further down; a click then selects the first |
| ui-ctrl-window | The Pass | 2 | 70 | While the game is paused two key events of one frame window reach the game together: Ctrl is read as the frame leaves it, so 1 with Ctrl released in the same window makes no group, and 2 with Ctrl pressed in the same window makes group 2 |
| ui-debug-keys | The Pass | 2 | 80 | Scripted debug mode (F11, `debug_keys 1`) and its hotkeys: `=` fills every player's stores, `]` makes the unit under the cursor forget its attacker, the frame rate in frames |
| ui-dialogs | The Pass | 2 | 300 | Scripted pause and resume, the options menu (interface type, text lines) and the exit menu to Exit Game, which ends the run at tick 61; input while no tick runs (`input <tick>.<frame>`), the dialogs in frames |
| ui-download-pages | The Pass | 2 | 60 | A selected Arm lab steps to page 2 of its build menu (`.`), whose buttons are the units named by `download/*.TDF` entries of the game's archives (ARMWAR, ARMFLEA), and queues one of each, in frames |
| ui-drag-select | The Pass | 2 | 200 | Scripted box selection with and without Shift |
| ui-exit-to-menu | The Pass | 2 | 300 | The exit menu's Exit to Menu asks to surrender: No keeps the battle, Yes ends it, the main menu's message box takes OK and its Exit button leaves the game |
| ui-groups | The Pass | 2 | 300 | Scripted control groups |
| ui-groups-switchalt | The Pass | 2 | 130 | Ctrl+1 makes a group and a plain 1 does not recall it; the chat line types `+switchalt`, after which a plain 1 recalls the group (the SELECTSQUAD sound) and Alt+1 does not |
| ui-held-timers | Lava Run | 10 | 270 | Game type 3: with the score option on, six Peewees kill a Weasel and the kill and loss flashes decay; in the share dialog the player list, held below and above its edge, scrolls, and the metal slider's more end, held past 15 steps, repeats, and a click on a player and on OK gives the metal it chose, in frames |
| ui-keys | The Pass | 2 | 300 | Scripted keyboard shortcuts: attack, patrol, special attack, stop, queueing, self-destruct |
| ui-left-click-orders | The Pass | 2 | 260 | Scripted left-click orders and command characters (interface type 0) |
| ui-message-keys | The Pass | 2 | 160 | Two of the commander's lines in the message log (self-destruct started and ended), F3 three times (the camera aims at the commander), F12 empties the log, and the options menu's game speed slider dragged to its end (speed 20, "Game Speed +10"), in frames |
| ui-options-music-page | The Pass | 2 | 20 | The options menu's music page opened four times with no disc: the track mode, the track type, the disc buttons, the volume, Undo, Restore and Cancel, in frames |
| ui-options-music-no-tracks | The Pass | 2 | 12 | The options menu's music page in a session with no tracks: track 0's track type changed, then Undo Changes keeps it, the disc buttons with the display at `NO DISC`, Play leaving the player playing (the options' close resumes it and their next opening pauses it), the track type changed again and Cancel, which keeps it too, in frames, then a box selects the commander |
| ui-options-sound-pages | The Pass | 2 | 55 | The options menu's sound page: the sound mode, the effects volume, speech and Test, Undo, Restore and Cancel (the sound log's `play_file`, `stop_all` and the speech that is left out), in frames |
| ui-options-speed-undo | The Pass | 2 | 40 | The options menu's interface page: Left Click and Unit Chat changed, then Undo puts back every value (interface type, unit chat), so a right click does not give an order and a left click does, in frames |
| ui-options-visual-restore | The Pass | 2 | 102 | Console lines typed in the chat line (`+dither`, `+tshadow`, `+fshadow`, `+shadow`), then the visual page's Shadows button, Undo, Restore and Cancel put back the values that the console set, in frames |
| ui-pending-keys | The Pass | 2 | 60 | A finished Arm lab selected, then the game paused twice: a page key (`.`) whose page opens and drops the code that `,` made behind it, two control groups (Ctrl+1, Ctrl+2) made in the order of their keys, and the digits 9 (no third page of a lab, nothing) and 3 (page 2), in frames |
| ui-restart-dialog | Battle Tactics - Arm Long | 2 | 40 | Game type 1: the in-game menu's Exit and Restart buttons open the restart dialog (`RESTART.GUI`, not the exit question), Cancel closes it with no command, and Resume goes on, in frames |
| ui-right-click | The Pass | 2 | 260 | Scripted right-click move and attack, the minimap scroll |
| ui-score-panel | The Pass | 3 | 300 | Three players: after a kill (tick 117), F4 turns the score option on and the panel slides up, `+kill 1` defeats player 1 and the panel closes its place (PLAYERS_COMPACT_RANKS, tick 151), F4 slides the panel down, then the commander's build menu steps its pages with `.` and `,` and the NEXT and PREV buttons, and the options menu's game speed slider is dragged to 1 and Cancel puts the speed back to 10 with no `speed` record, in frames 117 to 290 |
| ui-scroll-groups | The Pass | 2 | 700 | Scripted factory in a control group (the Peewee it builds joins), Shift right-click moves, edge, arrow-key and minimap-drag scrolling, camera save and restore, follow, the Ctrl selection keys |
| ui-unit-info-picture | The Pass | 2 | 140 | F1 over an Arm unit, an Arm constructor and a Core unit, each standing still, opens the unit information dialog with the unit's picture, and Esc closes it |
| ui-view-place | The Pass | 2 | 150 | The console's `view` command makes the computer player the viewer, then the commander's build menu places a solar collector with line of sight on: the placement box and the refused clicks, in frames, then a site on a Core solar collector that the viewer sees and the controller has no eye on, which is accepted |
| ui-share-chat | The Pass | 3 | 120 | Scripted share dialog of game type 3 (metal, energy, a unit and the map to the remote ally) and a chat line, the dialogs in frames |
| ui-share-flag | The Pass | 3 | 70 | Game type 3: the local slot's Watching option is on (tab menu, Control dialog), and the share dialog still lists the players and its OK still gives metal, energy, a Peewee and the map, in frames |
| ui-unit-info | The Pass | 2 | 110 | F1 (code 226) over a build button and over a unit opens the unit info dialog, with Shift or over bare ground it opens none, and the chat line still opens while it is up, in frames |
| ui-watch-notice | The Pass | 3 | 360 | Game type 3: the host's commander is lost while a computer player and a remote player live, so the watch-mode notice opens (sim event `watch_mode_notice`), in frames |
| ui-watch-prompt | The Pass | 2 | 400 | Game type 3: the host turns Watching on, then its commander is lost with no computer player alive, so the watch prompt opens (sim event `watch_prompt`) and its No button sends PLAYERS_LEAVE_GAME, which ends the run at tick 383, in frames |
| ui-watch-speed | The Pass | 3 | 400 | Game type 3 after the watch-mode notice: the options panel's speed page in watch mode, the Game slider moved, Undo Changes and Restore Defaults pressed, and no `speed` record in the UI log, frames of ticks 335 and 345 stored |
| view-acid-plants | Gasplant Plain | 2 | 580 | An acid map: gas plants a laser sets alight, a reclaimed plant, animating acid plants, model wrecks and the smudge a reclaimed wreck leaves, in frames |
| view-anti-alias-off | The Pass | 2 | 30 | The in-game options turn the anti-alias off and the menu closes: every structure item reads `a`, in frames |
| view-bars-builds | The Pass | 2 | 300 | Hit point bars in all three colours, at width 0 and on a dying unit, the build sites of a construction kbot not selected and of a construction aircraft, and a drag box dragged up and to the left, in frames |
| view-defeat | The Pass | 2 | 100 | `+ilose` ends the match at tick 30 and the run goes on for 12 frames: the commander's explosion and the defeat banner, in frames |
| view-fleet | Hundred Isles | 2 | 340 | Ships, submarines, hovercraft, aircraft, transports and a carrier with their cargo, a teleport, a cloaked and a sonar-seen unit, every kind of shot but the D-gun's and more than 400 nano beams, in frames |
| view-fog-edges | Slated Fate | 2 | 515 | A lava map: scrolling several steps, a thermal vent's plume, the fog copies at the map's left and top edges and, after `+edge 0 0`, at its right and bottom edges, camera slots never saved, a unit entering the view moving, in frames |
| view-follow-held-shot | The Pass | 2 | 150 | The camera follows a selected Big Bertha's shell and stays where it lands for the shell's hold time, in frames |
| view-follow-structure | The Pass | 2 | 200 | The camera follows a selected laser tower that shoots, in frames |
| view-los-off-shots | The Pass | 2 | 200 | With line of sight off: smoke and nano beams in view, lightning, and shells of colour 1, in frames |
| view-mars-burn | Mounds of Mars | 2 | 150 | Flamethrowers set a Mars plant alight: its flames, shadow entry and crisp; then the commander's D-gun, in frames |
| view-overlays | The Pass | 2 | 480 | Damage bars, group digits, the clock, range rings, chat expiry, the placement box, build footprints, the drag box, the area ring, a banked selection box, the paused banner, debug overlay modes 1 to 4 and the status panel, in frames |
| view-pause-pieces | The Pass | 2 | 260 | Four self-destructed units' exploded pieces, with trail bits, in frames the Pause key stops, in frames |
| view-picture-again | The Pass | 2 | 30 | A plant first in the drawing order with 154 more units on screen: the shadows go off and Undo Changes turns them on with the picture memory near full, so the plant's new shadow takes its kept picture's room and 3.1c makes the picture again (the display list's `p`), in frames |
| view-shading-off | The Pass | 2 | 30 | The in-game options turn the shading off and the menu closes: every structure item reads `l`, in frames |
| view-shadow-again | The Pass | 2 | 40 | The in-game options turn the shadows off and Undo Changes turns them back on: kept pictures whose shadow is made again from the frame's pose (the display list's `r`), in frames |
| view-shadows-off | The Pass | 2 | 30 | The in-game options turn the shadows off and the menu closes: every model item reads `n`, in frames |
| view-speed | The Pass | 2 | 80 | The speed keys raise and lower the game speed with the status panel up: the panel's speed, the chat lines and the UI log's `speed` records, in frames |
| view-steps | Mounds of Mars | 2 | 120 | The Mars flamethrowers with `steps_per_frame 3`: the particles and the burning feature step several ticks a drawn frame, in frames |
| view-steps-pieces | The Pass | 2 | 261 | Four self-destructed units' exploded pieces with `steps_per_frame 3`, in frames |
| view-victory | The Pass | 2 | 100 | `+iwin` ends the match at tick 30 and the run goes on for 12 frames: the victory banner, in frames |

## The scenarios of the core's verdict

A core is judged on the scenarios marked `judged`; the others are `left out` for the reason given.
`docs/commands.md`, section 7, holds the same table, and `tools/commands.py --check` keeps the two equal.

| Scenario | Verdict | Reason |
| --- | --- | --- |
| ai-antinuke-intercept | judged | - |
| ai-antinuke-pair | judged | - |
| ai-react | left out | types `printweights`, which writes a file, and `plan`, `weight` and `limit`, which the core spec does not take |
| ai-squads | left out | has `input` lines: it needs the presentation |
| allied-victory | judged | - |
| combat-deaths | judged | - |
| commander-death | judged | - |
| commander-respawn | judged | - |
| conditions-dark-side | judged | - |
| conditions-shore-to-shore | judged | - |
| console-burnall-big-map | judged | - |
| console-economy | judged | - |
| console-edge | judged | - |
| console-features | judged | - |
| console-ilose | judged | - |
| console-iwin | judged | - |
| console-sealevel-cursor | judged | - |
| console-sight | judged | - |
| console-units | judged | - |
| display-chat-dither | left out | has `input` lines: it needs the presentation |
| display-debug-overlay | left out | has `input` lines: it needs the presentation |
| display-tab-menu | left out | has `input` lines: it needs the presentation |
| duel-coast-to-coast | judged | - |
| duel-great-divide | judged | - |
| duel-pass-dark | judged | - |
| duel-shore-to-shore | judged | - |
| edges-economy-targeting | judged | - |
| edges-targeting-lead | judged | - |
| eight-full-moon | judged | - |
| eight-greenhaven | judged | - |
| eight-pincushion-teams | judged | - |
| endgame-army | judged | - |
| features-forest-fire | judged | - |
| frontend-cc-mission | left out | has `input` lines: it needs the presentation, and the menus set up its match |
| frontend-console-music | left out | has `input` lines: it needs the presentation, and the menus set up its match |
| frontend-endgame | left out | has `input` lines: it needs the presentation, and the menus set up its match |
| frontend-endmission | left out | has `input` lines: it needs the presentation, and the menus set up its match |
| frontend-krogoth-glamour | left out | has `input` lines: it needs the presentation, and the menus set up its match |
| frontend-menu-settings | left out | has `input` lines: it needs the presentation, and the menus set up its match |
| frontend-music-orders | left out | has `input` lines: it needs the presentation, and the menus set up its match |
| frontend-music-undo | left out | has `input` lines: it needs the presentation, and the menus set up its match |
| frontend-side0-after-core | left out | has `input` lines: it needs the presentation, and the menus set up its match |
| frontend-skirmish | left out | has `input` lines: it needs the presentation, and the menus set up its match |
| frontend-still-mouse | left out | has `input` lines: it needs the presentation, and the menus set up its match |
| hailstorm-los-off | judged | - |
| load-camera | left out | saves or loads a game: save and load are not in the core spec |
| load-input | left out | has `input` lines: it needs the presentation, and it loads a game: save and load are not in the core spec |
| load-midgame | left out | saves or loads a game: save and load are not in the core spec |
| load-targets | left out | saves or loads a game: save and load are not in the core spec |
| long-great-divide-2p | judged | - |
| long-greenhaven-8p | judged | - |
| los-off-mapped-ai | judged | - |
| los-radar-cloak | left out | has `input` lines: it needs the presentation |
| meteors-earthquake | judged | - |
| meteors-hailstorm | judged | - |
| mission-build-unit | judged | - |
| mission-capture | judged | - |
| mission-cc-skeeters | judged | - |
| mission-cheats-locked | judged | - |
| mission-core-tanks | judged | - |
| mission-defeat | judged | - |
| mission-defeat-all-units | judged | - |
| mission-defeat-of-type | judged | - |
| mission-defeat-passes-x | judged | - |
| mission-kill-mobile | judged | - |
| mission-kill-of-type | judged | - |
| mission-passes-x | judged | - |
| mission-passes-z | judged | - |
| mission-radius | judged | - |
| mission-timer | judged | - |
| mission-victory | judged | - |
| orders-air | judged | - |
| orders-air-fights | judged | - |
| orders-air-repair | judged | - |
| orders-attack-nomove | judged | - |
| orders-attack-nomove-range | judged | - |
| orders-build-patrol | judged | - |
| orders-factory | judged | - |
| orders-guard-attacked | judged | - |
| orders-guard-reclaim | judged | - |
| orders-immediate | judged | - |
| orders-move-attack | judged | - |
| orders-reclaim-feature | judged | - |
| orders-tier2-core | judged | - |
| orders-tier2-spider | judged | - |
| orders-tier2-vader | judged | - |
| orders-weapon-build | judged | - |
| quad-fox-holes | judged | - |
| quad-king-of-the-hill | judged | - |
| quad-lava-highground | judged | - |
| quad-two-continents | judged | - |
| save-camera | left out | saves or loads a game: save and load are not in the core spec |
| save-midgame | left out | saves or loads a game: save and load are not in the core spec |
| save-targets | left out | saves or loads a game: save and load are not in the core spec |
| screen-chat-1024 | left out | has `input` lines: it needs the presentation |
| screen-hover-1600 | left out | has `input` lines: it needs the presentation |
| screen-options-1024 | left out | has `input` lines: it needs the presentation |
| screen-options-1600 | left out | has `input` lines: it needs the presentation |
| screen-panels-1024 | left out | has `input` lines: it needs the presentation |
| sensors-floating-teeth | judged | - |
| sensors-floating-teeth-los-off | judged | - |
| sensors-los-off | judged | - |
| sensors-sonar-jam | judged | - |
| share-all | judged | - |
| share-energy | judged | - |
| share-metal | judged | - |
| six-hundred-isles | judged | - |
| six-painted-desert | judged | - |
| six-yerrot-mountains | judged | - |
| skirmish2 | judged | - |
| skirmish4 | judged | - |
| skirmish4-long | judged | - |
| ten-lava-run | judged | - |
| ten-ring-atoll | judged | - |
| trio-anteer-strait | judged | - |
| trio-dark-side | judged | - |
| trio-etorrep-glacier | judged | - |
| ui-antinuke-range | left out | has `input` lines: it needs the presentation |
| ui-big-selection | left out | has `input` lines: it needs the presentation |
| ui-big-selection-b | left out | has `input` lines: it needs the presentation |
| ui-build-menu | left out | has `input` lines: it needs the presentation |
| ui-build-place | left out | has `input` lines: it needs the presentation |
| ui-chat-right-click | left out | has `input` lines: it needs the presentation |
| ui-click-select | left out | has `input` lines: it needs the presentation |
| ui-console-unit-at-cursor | left out | has `input` lines: it needs the presentation |
| ui-console-wildcard-edge | left out | has `input` lines: it needs the presentation |
| ui-ctrl-window | left out | has `input` lines: it needs the presentation |
| ui-debug-keys | left out | has `input` lines: it needs the presentation |
| ui-dialogs | left out | has `input` lines: it needs the presentation |
| ui-download-pages | left out | has `input` lines: it needs the presentation |
| ui-drag-select | left out | has `input` lines: it needs the presentation |
| ui-exit-to-menu | left out | has `input` lines: it needs the presentation |
| ui-groups | left out | has `input` lines: it needs the presentation |
| ui-groups-switchalt | left out | has `input` lines: it needs the presentation |
| ui-held-timers | left out | has `input` lines: it needs the presentation |
| ui-keys | left out | has `input` lines: it needs the presentation |
| ui-left-click-orders | left out | has `input` lines: it needs the presentation |
| ui-message-keys | left out | has `input` lines: it needs the presentation |
| ui-options-music-no-tracks | left out | has `input` lines: it needs the presentation |
| ui-options-music-page | left out | has `input` lines: it needs the presentation |
| ui-options-sound-pages | left out | has `input` lines: it needs the presentation |
| ui-options-speed-undo | left out | has `input` lines: it needs the presentation |
| ui-options-visual-restore | left out | has `input` lines: it needs the presentation |
| ui-pending-keys | left out | has `input` lines: it needs the presentation |
| ui-restart-dialog | left out | has `input` lines: it needs the presentation |
| ui-right-click | left out | has `input` lines: it needs the presentation |
| ui-score-panel | left out | has `input` lines: it needs the presentation |
| ui-scroll-groups | left out | has `input` lines: it needs the presentation |
| ui-share-chat | left out | has `input` lines: it needs the presentation |
| ui-share-flag | left out | has `input` lines: it needs the presentation |
| ui-unit-info | left out | has `input` lines: it needs the presentation |
| ui-unit-info-picture | left out | has `input` lines: it needs the presentation |
| ui-view-place | left out | has `input` lines: it needs the presentation |
| ui-watch-notice | left out | has `input` lines: it needs the presentation |
| ui-watch-prompt | left out | has `input` lines: it needs the presentation |
| ui-watch-speed | left out | has `input` lines: it needs the presentation |
| units-transport | judged | - |
| units-transport-ship | judged | - |
| view-acid-plants | judged | - |
| view-anti-alias-off | left out | has `input` lines: it needs the presentation |
| view-bars-builds | left out | has `input` lines: it needs the presentation |
| view-defeat | judged | - |
| view-fleet | judged | - |
| view-fog-edges | left out | has `input` lines: it needs the presentation |
| view-follow-held-shot | left out | has `input` lines: it needs the presentation |
| view-follow-structure | left out | has `input` lines: it needs the presentation |
| view-los-off-shots | judged | - |
| view-mars-burn | judged | - |
| view-overlays | left out | has `input` lines: it needs the presentation |
| view-pause-pieces | left out | has `input` lines: it needs the presentation |
| view-picture-again | left out | has `input` lines: it needs the presentation |
| view-shading-off | left out | has `input` lines: it needs the presentation |
| view-shadow-again | left out | has `input` lines: it needs the presentation |
| view-shadows-off | left out | has `input` lines: it needs the presentation |
| view-speed | left out | has `input` lines: it needs the presentation |
| view-steps | judged | - |
| view-steps-pieces | judged | - |
| view-victory | judged | - |

## Stored traces and digests

`reference/traces/<scenario>.txt` holds one digest per tick, not the phase
hashes: the digest of a tick is computed from the tick's rows as
[docs/trace-format.md](../docs/trace-format.md), "The per-tick digest", says. In
test mode (`bt-trace 10`) there are 10 rows per tick (the 7 phases `units` to `meteors`, since `net`
does not run, then `world`, `tick` and `view`). Each line also carries the tick's `tick` row,
the end-of-tick state, which `tools/reference.py --check --end-of-tick` compares alone, and its `view` row, the hash of the player view of the end
of the tick (docs/view.md, "The recorded view"), which `--end-of-tick` reports beside the digest without failing on it.

`tools/tracedigest.py trace.txt` converts a `trace.txt` to this form.

## Gate

```sh
export WINEARCH=win64
cmake -S . -B build/modern -G Ninja -DCMAKE_TOOLCHAIN_FILE=cmake/clang-cl-i686.cmake   # once
cmake --build build/modern
cmake --build build/modern --target wasm_runtime   # once, and again after a change to wasm/ or a module's sources
rm -r build/playtest/prefix     # a fresh prefix; tools/playtest.py makes it again
uv run tools/reference.py --check --tier --exe build/modern/TotalA.exe --game-dir ~/.ta   # the pull request gate
uv run tools/reference.py --check --both-modes --exe build/modern/TotalA.exe --game-dir ~/.ta   # every scenario, in both module modes: the full gate
```

A change that can alter a seam call (the harness's view fill, a seam's callers, a scenario) also runs `uv run tools/replay.py --check --exe build/modern/TotalA.exe --game-dir ~/.ta` on the recordings it can reach, or on all of them, and the pull request reports the result (`replay.py --check ... <scenario>` plays only the stored recordings of that scenario, `--subsystem` narrows it, and a name with none is an error): no pull request gate plays the recordings, and the nightly run finds a stale one only afterwards (#1644). CI itself fails a pull request that edits a scenario with a stored recording and leaves that recording unchanged (`tools/replaystale.py`), naming the recording and the command that records it again; a change in what the code calls through a seam is not visible in the diff, so only the replay check finds it.

A pull request that adds a seam slot also runs `uv run tools/coverage.py --exe build/coverage/TotalA.exe --game-dir ~/.ta --check`, because the tier doesn't run it (that is how #860 missed a fall in the seams row).

The gate is the modern build's `--check`: every scenario it plays must report equal. There are two tiers:
`--tier` plays the scenarios of `GATE_TIER` (see "Gate tier" below) and is the gate of a pull request; the
full `--check` plays all of them and is the gate of the changes in "When the full suite is the gate".
The build runs its modules in WASM (`wind_meteors` so far): the `wasm_runtime` target builds
`wasmtime_host.dll` and `wind_meteors.wasm` (it needs cargo, the game build does not) and copies them and
`wasm/modules.json` next to `TotalA.exe`, and `tools/playtest.py` copies the three into each game
directory, failing with a message naming the target when they are missing. `--check --native-modules`
plays every scenario with `-modules=native` instead, the modules as native code, which needs no runtime
files. Both modes must report every scenario equal, and `--check --both-modes` is that in one command: one
pool plays every scenario once in WASM and once native (each line ends its name with `[wasm]` or `[native]`,
the sound logs, frames, saves, block pointer scans and fuel are judged per mode and their lines start with the mode),
and it exits 0 only when both modes do. The first difference in either mode stops every run of the pool, and its `DIFF`
line names the mode. `--tier` is still one mode, unless it is given `--both-modes` too.
`--check --modules NAME[,NAME...]` (also `tools/playtest.py --modules`) passes `-modules=NAME[,NAME...]` to every game, so only the named modules run in WASM and the rest as native code: the isolated tier is `--tier --modules NAME`. It is never a gate pass: the gate cache neither stores nor answers it, and the result line names the modules (`gate tier passed: 53 scenarios equal at <sha> (modules: features)`). With `--both-modes` the native half still runs every module native; it cannot be combined with `--native-modules`.
Every game run of a `--check` holds one of the machine's run slots for its whole run: `bt-gate-slot-<i>` files in `$XDG_RUNTIME_DIR`
(`/tmp` without it), each taken with `flock`, so that a slot is free again when its holder dies. There are half the CPUs of them, at most
`GATE_SLOTS` (10, beside `MAX_PARALLEL`; `BT_GATE_SLOTS` overrides), and all the gates on the machine together play at most that
many games. `--parallel` still caps one gate's runs. A tier gate keeps its pool busy only at the start (`eight-pincushion-teams` runs 37 to 119
seconds, the others 15 or less), and one exclusive lock left the other slots idle while the next gate waited: with slots, three tier gates
started together finish in about 100 seconds against about 160 one after the other (measured on #760 with 20 CPUs: 6 slots 170 seconds, 10 slots 100, 14 slots 88 with each run slower under the load, so
the default stays at half the CPUs). A run that has to wait prints once, `waiting for a run slot, held by the gates of <pid> (<worktree>), ...`.
A run times out, and counts as a hang, after `RUN_SECONDS_BASE` (120) seconds plus its ticks at 25 ticks a second, or 6 with the
block pointer scan on every tick. A slower machine (about 12 ticks a second for a reference game on an i7-13700H under Xvfb, #1240)
gives `--ticks-per-second N` to `--check` or `--traces`, which sets the 25 and scales the 6 with it; `--traces` passes it on to the
reference branch's `--traces`, which also tries a timed-out run once more. A timeout changes no output, only whether a slow run fails,
so the option is not part of the gate's cache key.
A scenario with a `load` line starts as soon as the scenario it loads has finished (ahead of the scenarios not yet started), so
`load-midgame` no longer waits for `eight-pincushion-teams`.
A second `--check` with the same cache key waits for the first on a key lock (`bt-gate-key-<key>.lock`) and then reports its cached pass (below),
rather than playing the same exe twice. `--no-lock` takes no slot and no key lock, for a run that is not a gate.
A passing `--check` is cached: its output, date and commit go to `~/.cache/bt-gate/<key>.txt` (shared by every worktree on the machine),
where the key is a SHA-256 of the exe, `wasmtime_host.dll`, the `.wasm` modules and `modules.json` beside it, `reference/scenarios`, `traces`,
`sounds`, `ui`, `frames`, `views` and `saves`, `tools/playtest/`, `tools/reference.py`, `playtest.py`, `tracediff.py`, `tracedigest.py`, `savefile.py` and `blockpointers.py` with every `tools/` module they import (found from the source), `data/block_pointers.csv`, `docs/sim-events.md` (the order classes the event digest reads), the `TotalA.map` beside the exe (or its absence), and the options that change what is played
(tier, mode, `--steps-per-frame`, `--quirks`, `--roundtrip`, `--poison`); the `commit.txt` beside the exe is not part of it. A failing run writes nothing.
The key is looked up before the key lock and again after it, so a run that waited behind a gate of the same inputs reports that gate's pass. On a hit
`--check` prints `cached pass from <date> at <commit>` and the stored lines and exits 0; this counts as a gate run, and the pull request body says "cached".
`--no-cache` plays anyway. (A `--both-modes` run exits 1 until #654, so it caches nothing yet.)
`uv run tools/wasm_modules.py glue-fatal --game-dir ~/.ta` (Wine only, not in CI) runs the exe on a bogus `meteor.tdf` and checks that the module's `FatalError` ends the game with exit code 2 after `wl_call` returned.

`uv run tools/wasm_modules.py write-check --game-dir ~/.ta` (Wine only, not in CI) runs the exe with a wind_meteors variant (`BT_WRITE_CHECK`) that writes a byte of a load data frame every tick, and checks that `LoadDataCheck` ends the game with exit code 2 and `load_data: the load data changed at tick`.
`uv run tools/wasm_modules.py statics-bracket --game-dir ~/.ta` (Wine only, not in CI) runs the exe with an ai variant (`BT_STATICS_RELOAD`) that changes a static in `LoadProfiles`, which `console-sight` calls in a reload bracket at tick 110, and checks that the game ends at its stored tick; then with a variant (`BT_STATICS_TICK`) that changes a static in every `UpdatePlayerAI`, and checks that the game exits 2 with `kept state between ticks`.
`uv run tools/wasm_modules.py kept-file --game-dir ~/.ta` (Wine only, not in CI) runs the exe with a wind_meteors variant (`BT_KEPT_FILE`) that loads a `TdfFile` kept in the sim block in tick 2 and selects a record of it in tick 3 (tick 4 finds a select looks inside the current record, and tick 6 writes 0 into the current word before the first import of its call and selects again), and checks that the game ends at its stored tick: it only does when the host leaves the file's records alive between outermost slot calls (`docs/module-abi.md`, "Handles").
`--check` without `--exe` is an error, since `moddable` does not build the
reference. Add `--game-dir <dir>` when the game is not in a Steam directory.

The gate applies when a pull request changes `src/`, `include/`,
`interfaces/`, `lib/` (the bit-exact maths and the WASM loader), `wasm/`,
`reference/`, the build (`CMakeLists.txt`, `cmake/`), the layout and
trace format data (`data/layout_refs.csv`, `data/trace_schema.json`,
`tools/traceschema.py`), or the tools that run the exe
(`tools/reference.py`, `tools/playtest.py`). Other changes do not need
it. The merges that did are the ones the nightly full suite runs for
(below).

`--traces` writes every trace with the sha of the commit it records from as `commit`. `--check` plays
every scenario (`--parallel N` at a time, default half the CPUs and at most 6, or 10 with `--both-modes`), prints one line per scenario with its run time
and a total, and exits 0 when every digest equals the stored one. It exits 1
when a trace has no scenario or a scenario has no trace, and on a difference:
it builds the reference from the commit the trace records (a commit of the
`reference` branch, of a `record/<issue>` branch, or of `moddable` before the
cut, fetched from `origin` when the clone lacks it, built with its own tools and
cached in `build/reference/<sha>`), prints the `tools/tracediff.py` report for the first
differing scenario and exits 1. `--check --exe <path>` checks the given exe, and its report is `tracediff.py` run on the reference exe and
that exe: the first differing tick, phase, field and the function the phase runs.
A differing scenario's run is kept: its `trace.txt` (and `dump.txt`, if any) is copied to
`build/scratch/check-<scenario>-<time>/`, and the `DIFF` line ends with that path, so a one-off
divergence can be diagnosed later with the file mode of `tools/tracediff.py` against a good run.

A run that ends before its trace should (the stored trace's last tick; a scenario's `ticks` line may be longer, since some
scenarios end by victory or defeat) is not a divergence: the check prints an `EARLY` line instead of `DIFF`, for example
`EARLY long-greenhaven-8p [wasm]: ended at tick 21396 of 54000 (exit code 2), host said wine.log: <line> [kept: build/scratch/...]`.
It names the last tick whose lines are all in `trace.txt` (a cut last line is not a tick), the stored last tick, how the game ended
(`exit code N`, `signal SIGKILL`, `timeout` or `exit status unknown`, from the run's `result.json`) and, when the run left one, the
host's fatal line (a trap, out of fuel or crash message from `crash.txt` or Wine's stderr, `wine.log`; `docs/module-abi.md` section 13).
An early exit fails the check and halts the pool like a `DIFF`, but tracediff is not run, because there is no complete trace to compare.
The kept directory then also holds `result.json`, `crash.txt` and `wine.log`.

`tools/playtest.py` polls every 5 seconds for an error dialog and fails the run at once, with the
kind in the reason, `result.json` and `failed.png`: `dialog-directx` (a dialog-sized window before
tick 1: "Environment Initialization Failed"), `dialog-crt` (the "Microsoft Visual C++ Runtime
Library" box, as for R6025) or `dialog-cavedog` (the fatal error box). `reference.py` tries a run
once more after a nonzero exit or `dialog-directx`; any other dialog, a hang and a failure after
tick 1 are reported as they are.

A run that dies leaves three records:

- `crash.txt`, beside `trace.txt` in the game copy (test mode only): a pure virtual call writes `purecall from 0x<address>`,
  the address of the instruction after the call, before the runtime error R6025 and exit code 255. `playtest.py` copies it into
  the run's directory and quotes it in the `summary.md` notes. Look the address up in the exe's link map
  (`build/modern/TotalA.map`).
- The dialog text: the failure message, and with it the `summary.md` row and a line in `steps.log`, ends with `text "..."`, the
  text of the message box (Wine's `msgbox` channel, which `playtest.py` always turns on, in `wine.log`). A test-mode run is headless and
  shows no box, so only a play-test with a display has this record; a test-mode run has `crash.txt` and `wine.log`.
- The failed attempt: when `reference.py` tries a run again, it copies the failed attempt's `playtest.py` session
  (`wine.log`, `steps.log`, `summary.md`, `trace.txt`, `crash.txt`) to `build/scratch/check-<scenario>-failed-<time>/`, whether the
  retry passes or not, and the console line `run failed, trying again` ends with `[failed attempt kept: <path>]`. Its `wine.log`
  is taken with `WINEDEBUG=-all,+seh,+msgbox` (a play-test with a display uses `-all,err+seh,+msgbox`; `--debug` sets it), so
  it names the exception chain of the faulting thread, and a startup page fault such as the one in `FlipScreen` has a backtrace.

`--check --steps-per-frame <n>` (1 to 8) plays every scenario with that `steps_per_frame` and compares with
the stored traces; it is a check on presentation code, not the gate.

`--check --exe <exe> --quirks <spec>` plays every scenario with a `quirks <spec>` line added to a
temporary copy (before the first `order` line), and prints one line per scenario: `equal` (the digests
equal the stored ones; the header's `quirks` line is not compared), `differs` with the first differing
tick and phase with the function the phase runs, or `FAIL` for a crash, a hang, a dialog or a nonzero
exit. The stored digests have no phases, so each differing scenario is played again with every flag off
(the gate proves that equals the reference) and the two `trace.txt` files are compared; both run
directories are kept (`build/scratch/check-<scenario>-<time>/` and `check-<scenario>-alloff-<time>/`) and the line ends with their paths. If that rerun fails, or
differs from the stored trace (the exe does not pass the gate, which is not the flag's effect), the scenario is `FAIL`.
The total counts equal, differ and failed. A difference is not a failure: the exit status is 1 only when a
scenario failed (or a trace has no scenario). It builds no reference, and it is not the gate. It
works with `--tier`, `--steps-per-frame` and `--parallel`, and not with `--poison`.

### When the full suite is the gate

The gate of a pull request is the tier (`--tier`), for every change the gate applies to, the state block
layout, the host interface and platform code included. The full `--check` stays the gate only of a pull
request that regenerates the stored reference data: `reference/` traces, sounds, UI logs, frames, views,
saves, display logs, presentation recordings or setup logs, or the trace format (`data/trace_schema.json`, `tools/traceschema.py`), since that data is
produced for every scenario anyway. The body says which tier it ran.

No pull request's CI and neither `--check` plays `tools/presentationgate.py --check --native`: only the nightly run below
does. A pull request that adds a scenario with a presentation recording, or changes a recording, the harness's screen size
or the presentation host, therefore also runs `uv run tools/presentationgate.py --check --native --exe build/modern/TotalA.exe
--game-dir ~/.ta <scenario>...` on those scenarios and reports it (#1861: the four `screen-*` scenarios and
`ui-console-unit-at-cursor` merged without it and failed the next nightly run).

The play-tests (`tools/playtest.py` smoke, full, mp and music) are not part of a pull request's gate.
They run with the full `--check` on `moddable`, below.

#286 passed the gate and broke `mp`: it is the example of what the periodic play-tests are for. The
trade is speed for a later catch: a change of that kind can merge first and be caught at the next
periodic run.

### The full suite on moddable

The full `--check` runs nightly on the tip of `moddable`, when a pull request that needed the gate
has merged since the last run. `uv run tools/fullgate.py` lists those merged since the newest `Full
gate on <sha>` comment on the tracking issue (#632), and `uv run tools/fullgate.py due` exits 1 when
there is one or more. When it is due, the maintainer runs `uv run tools/fullgate.py run --replay` on the tip
(`tools/worktree.sh --tip`). A night with no run is not a failure: the next one covers its merges. It plays the full `--check
--both-modes --no-cache` (no `--tier`) and then, straight after it on a fresh prefix, `--check --no-cache
--roundtrip auto`, which saves the block at an early, a middle and the second to last tick of every scenario,
restores it and carries on, so that state outside the block shows as a divergence from the stored traces. The
round trip run scans and checks block pointers as the full run does. Last it builds the coverage exe
(`build/coverage`) and plays `tools/coverage.py --check` on it, so a coverage link that breaks or a stale
`data/coverage.csv` shows at the next periodic run. Then, each on a fresh prefix, it plays `tools/test_matchsetup.py`
(whose checks need Wine), then `tools/test_wasm_modules.py LoaderRefusalTests` (the exe refusing a `modules.json`
from another tree, which CI skips for want of the game's DLLs; a skip fails the run), then `tools/presentationgate.py --check
--native` (every stored presentation recording in every scope against the stored sound, UI, command and display logs, which no
pull request's CI plays), then `tools/test_presentationhost.py` (the fixtures of `tests/presentation` hosted on a small scenario, which need Wine and the game's DLLs and so run in no pull request's CI; a skip fails the run) and, with `--replay`, `tools/replay.py --check`, which records every stored seam call
recording again and compares it, so that recordings a change made stale show too (pull request CI replays only the
stored files). The replay check takes about 37 minutes, so it is a flag; the nightly run passes it, and without it the
comment has no replay field. `run` prints the comment text and posts nothing:

```
Full gate on <sha>: <n> of <n> equal (both modes), block pointers: <result>, round trip: <n> of <n> equal, coverage: <result>, match setup: <n> of 15 ok, loader refusal: <result>, presentation: <n> of <n> equal, presentation host: <result>, replay: <n> of <n> equal
```

The maintainer posts it on #632 and adds the play-tests (`tools/playtest.py` smoke, full, mp and music) and their results.
A run that fails appends `, both modes exit <n>`, `, round trip exit <n>`, `, coverage exit <n>`, `, match setup exit <n>`,
`, loader refusal exit <n>`, `, presentation exit <n>`, `, presentation host exit <n>` or `, replay exit <n>`, and names round trip block pointer
problems in parentheses after the round trip count.

**A periodic failure is fixed afterwards, not by freezing merges.** The maintainer files it at once
as an issue, never `parked`, first in #2's "Priority now", with the failing scenario or play-test and the merges since the last pass
(`tools/tracediff.py` gives the first tick of a divergence). Merges continue; the next periodic run
must pass.

## Block pointers

`-blockscan` (`--blockscan` for playtest.py, with `-testmode`) makes the game list the pointers out of the shared
state block. At the end of a scanned tick, after the last phase, it walks every live allocation of the block and
the `SimGlobals` struct, reads a 4-byte word at every byte offset (the packed structs keep pointers at odd
offsets, such as `Unit.state` at 0x9e), and keeps the ones that point into a live heap allocation outside the
block. `-blockscan` scans every tick; `-blockscan=N` (playtest.py `--blockscan-every N`) scans the ticks
divisible by N and every tick of the last 64. When the run ends it writes `blockptrs.txt` beside `trace.txt`:
tab-separated, a header (`bt-blockptrs 2`, `commit`, `every`, `ticks`, the ticks scanned) and one row per distinct (holder site, holder tag, offset,
target site, target tag) with the holder (`SimGlobals` or the allocation site, a return address in the exe),
the offset in the holder, the target site, the ticks it was seen in and the smallest and largest offset it
pointed at in the target. The scan does not change the traces.
`-blockscanverify` (playtest.py `--blockscan-verify`) also scans every allocation byte by byte against spans rebuilt from the
allocation registry, and ends the run with exit 2 unless both scans find the same rows; `tools/test_blockscan.py` plays
scenarios with it.

`reference.py --check` always runs with the scan on, every 8th tick and every tick of the last 64 (`-blockscan=8`),
resolves the sites with the linker map beside the exe
(`build/modern/TotalA.map`) and compares every row with `data/block_pointers.csv`, after printing the trace
results. A word whose holder the file has no wildcard row for (see below), or a scenario with no `blockptrs.txt`,
is printed (scenario, holder, offset, target) and `--check` exits 1. `--tier` checks the pointers of its scenarios the same way: a site is named by its rank among its function's
allocator calls in the exe, not by the scans, so a tier run names its rows as the full suite does.
`--save-blockptrs <dir>` writes each scenario's file to `<dir>/<scenario>.txt`, and
`uv run tools/blockpointers.py --from <dir>` regenerates the data file from them, keeping the hand-set `class` and
`note` columns; without `--from` it plays the suite itself with the scan on every tick, which is how the list
should be made (a `--from` of sampled files warns). The every-tick run is slow (its timeout allows 6 ticks a
second), retries a scenario once on any failure, and with `--save-scans DIR` saves the scans that finished even when
another scenario failed; it then lists the failures, exits 1 and leaves the data file alone. `--scenario NAME...`
(with `--save-scans`) plays only those, so a failed one can be re-run and the saved scans merged with `--from DIR`.
`tools/blockpointers.py --check` (CI) checks the file.

Addresses outside the block differ from run to run, so the (holder, offsets, target) rows can never be complete: they
are the record that later issues use, and an every-tick regeneration produces them. The gate matches by holder. Each
holder has a wildcard row with `*` as its `offsets` and as its `target` for every class among its pair rows, and one
for `not-a-pointer` (its words that only look like addresses). A word in a holder with a wildcard row is covered,
whatever its offset and target; a heap address in any other holder fails the gate. Wildcard rows have `0` scenarios,
`0` ticks and `-` target_offsets, a class and a note; regeneration keeps them as written. They are keyed by
(holder, class), the pair rows by (holder, target), and they sort by holder, then wildcard rows first, by class.
`blockpointers.py --check` fails on a holder with pair rows that lacks one of them. A holder the scans have not met
yet is added by hand as a `*`/`*` row, with its class and a note.

Every allocating member function of a `BlockVector<T>` in the linker map has a wildcard row too: `blockpointers.py --check`
with a map fails on one without it, and on one whose T has no layout to judge it by. Plain data can read as a heap address
on one run and not on the next, because where the heap lies differs from run to run. Where T has a pointer, `Ref` or vtable
field, its wildcard row covers only the misaligned words: a word whose offset in the allocation, modulo sizeof(T), is the
offset of one of those fields is judged, and the gate fails on it unless a pair row of the holder has its target and an
offsets entry that holds its offset. The wildcard row of such a holder is `not-a-pointer`, and its pair rows of another class
need no wildcard row. In a WASM run the slots of the `OrderTableEntry` and `DamageTableEntry` vectors hold module addresses, which the scan cannot tell from native
ones (where they land depends on the host's heap), so `check_scans` does not judge those slots there; a native run still does.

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
uv run tools/reference.py --check --exe build/modern/TotalA.exe --poison      # lists the bytes whose starting value reaches hashed state
uv run tools/playtest.py --exe build/modern/TotalA.exe --testmode reference/scenarios/skirmish2.txt --poison
```

It passes `-memset=0xcdcdcdcd` instead, so each block is filled with 0xCD. `GameCalloc` still
zeroes. What neither fill reaches: `realloc` growth, memory from `malloc`, `HeapAlloc` or
`VirtualAlloc` called directly, and stack and static data. The run lists the bytes whose
initial contents reach hashed state. They are either harness skips (never read by the game,
listed in `data/trace_coverage.csv`) or real uninitialised reads, which stay traced and go on the
list of #7 tasks. A difference from the stored digests is expected for the latter, so it is not a
failure of the run. On a difference the report reruns tracediff with B poisoned (`--poison-b`), so
it compares the runs that differed.

## Gate tier

```sh
uv run tools/reference.py --check --tier --exe build/modern/TotalA.exe --game-dir ~/.ta
```

`--tier` is the same `--check` restricted to the 58 scenarios of the `GATE_TIER` constant of
`tools/reference.py`, 43,116 ticks of the 407,211 that the suite's 170 scenarios play (10.6%), none longer than 9000.
A scenario's ticks here are those its stored trace holds, as `tools/coverage.py` counts them, so a mission that a
victory condition ends early counts the ticks it played, not its `ticks` line. It is the
gate of a pull request, except for the changes in "When the full suite is the gate". A pass says how
many scenarios were equal and at which commit; a failure prints the same `tools/tracediff.py` report
as the full run. `--tier` goes with `--check` and `--exe`, and `--traces` rejects it. It checks the
block pointers of its scenarios against data/block_pointers.csv, since the names do not depend on the scenarios played.

The tier was chosen greedily from a coverage run of the suite (tools/coverage.py): the scenario
adding the most lines per tick (a floor of 600 ticks each), until one adds fewer than 20, starting
from the forced 8-player game `eight-full-moon` and leaving out every scenario longer than 9000 ticks
(`--choose-tier --eight eight-full-moon --max-ticks 9000`). The rule's pick differs from the earlier 26:
the `ui-*` scenarios (`ui-keys`, `ui-groups`, `ui-build-menu`, `ui-build-place`,
`ui-left-click-orders`) come in, and `eight-pincushion-teams` (12,600 ticks) and `orders-factory` go out. `uv run tools/coverage.py --exe build/coverage/TotalA.exe --game-dir
~/.ta --tier` plays the tier on the coverage build, prints its lines and functions as a share of the
full suite's in `data/coverage.csv`, and exits 1 below 96% of the lines. Run it when a scenario is
added or removed and when the tier changes.

With the ten `mission-` scenarios of #764 in the suite, the rule takes `mission-build-unit`, `mission-capture`,
`mission-defeat-passes-x`, `mission-kill-mobile`, `mission-kill-of-type`, `mission-passes-x` and `mission-passes-z`, and no longer needs
`conditions-dark-side`, `mission-victory` and `orders-guard-attacked`, which stay in the tier. All seven are in it:
the five that draw extra numbers from the view random stream before tick 1 joined `mission-kill-mobile` and
`mission-kill-of-type` once #829 made their UI logs stable under load.

`share-all` (#953) is in the tier by hand: it is the only scenario of the tier that shares resources with an ally, so
without it the tier would never enter the resource sharing of a network game.

`los-radar-cloak` (#1275) is in it by hand, 700 ticks: on the coverage build it adds to the tier's other scenarios 3 functions and 3.2 points of lines of ai (the spatial timer, reached through a control group handed to the computer player), and `GetSeenUnitsInRadius` of los_radar, which no other tier scenario enters. Its cloak pass writes `workTime` twice, where the rest of the tier writes it once.

`save-targets` and `load-targets` (#1029) are in it by hand too: theirs is the only save of the suite in which a weapon
holds a target (one a unit, one a ground point), so they are what catches a target saved or loaded wrongly.

`ui-dialogs`, `ui-scroll-groups` and `ui-share-chat` (#1055) are in it by hand, 881 ticks together: each is the only
scenario of a path of "Interface paths" (input while no tick runs and the dialogs; the factory in a
control group and the scrolling; the share dialog), and so of the interface events of the share dialog and the exit
menu. `ui-debug-keys` (#1130) is in it by hand for the same reason, 80 ticks: it is the only scenario of the debug
hotkeys, and so of PLAYERS_SET_STORE and UNITS_FORGET_ATTACKER from the interface.

`frontend-endgame` (#1498) is in it by hand, 30 ticks and the 127 frames after them: it is the only scenario that runs
past the end of a match through the fade and the statistics screen to the main menu (`RunEndGameState`, which
`data/coverage.csv` shows no scenario entering before it), and one of the two with the harness's `after_end`.

`endgame-army` (#1549) is in it by hand, 30 ticks and the 4 frames after them: it is the only scenario with `after_end` whose
winner holds units besides its commander when the match ends, so the only one where the removal of every unit after the end
runs on an army: it kills units by commander death and explodes them, and its presentation recording holds those events.

`view-acid-plants`, `view-fleet`, `view-fog-edges`, `view-follow-structure` and `view-overlays` (#1400) are in it by hand,
2115 ticks together. On the coverage build they add 1143 lines to the other 48, the functions marked `unstable:` in
`data/coverage.csv` left out: measured one at a time against those 48,
`view-overlays` 452 (hit point bars, range rings, a debug overlay), `view-fleet` 418 (units under sonar, cloaked, aircraft
and carriers, with shots of many kinds), `view-acid-plants` 130 (animating features), `view-fog-edges` 105 (the fog's edge
copies) and `view-follow-structure` 38 (the camera following a structure). The other six scenarios of #1400 stay out: with
the five in, `view-defeat` adds 4 lines, `view-mars-burn` and `view-steps` 3 each and `load-camera`, `save-camera` and
`view-victory` none, 7 together.

`view-los-off-shots`, `view-bars-builds` and `view-speed` (#1567) are in it by hand, 580 ticks together. On the coverage
build they add 371 lines to the other 53: measured one at a time against those 53, `view-los-off-shots` 228 (particles and
shots with line of sight off, a shell in colour 1), `view-bars-builds` 113 (drag boxes to the left and up, build footprints,
hit point bars in other colours and of width 0) and `view-speed` 30 (the speed keys and the status panel at another speed).
`view-steps-pieces` and `view-pause-pieces` add none and stay out.

`ui-message-keys` and `ui-score-panel` (#1604) are in it by hand, 460 ticks together. On the coverage build
`ui-message-keys` adds 61 lines to the other 56 (the slider at its end, the message log's keys and the camera aimed at a
message's unit) and `ui-score-panel` 145 to those 57 (the score panel, the ranks closed after a defeat and the build menu's
page steps). `ui-view-place` adds 5 and stays out.

`uv run tools/coverage.py --exe build/coverage/TotalA.exe --choose-tier` (`--runs DIR`, `--max-ticks N`, `--eight NAME`) plays
nothing: it reproduces this rule from the per-scenario profiles a coverage run left in `build/coverage-run/` and prints the
scenarios it takes, with their players, ticks and new lines, and their lines and functions as a share of the union of every
scenario's. `--max-ticks` leaves out the scenarios longer than N ticks; `--eight` takes the named 8-player game first, as the only one.

`uv run tools/coverage.py --slots ai` (repeatable, or `all`; `--runs DIR`, `--json FILE`) plays nothing: it reads the per-scenario
profiles a coverage run left in `build/coverage-run/` and prints, for each slot of `interfaces/ai.h`, the scenarios that enter
it with their entry counts and ticks, or `never`, and a smallest set of scenarios that enters every slot some scenario enters.
A `<Slot>Native` binding is a wrapper (its count is the number of seam calls); any other binding is direct, and its count is an
upper bound. Replay parts pick their recordings from it.

| Name | Players | Ticks |
| --- | ---: | ---: |
| allied-victory | 4 | 360 |
| commander-death | 2 | 360 |
| conditions-dark-side | 2 | 3200 |
| console-burnall-big-map | 2 | 40 |
| console-economy | 2 | 200 |
| console-features | 2 | 300 |
| console-sight | 2 | 200 |
| console-units | 2 | 300 |
| eight-full-moon | 8 | 9000 |
| endgame-army | 2 | 30 |
| frontend-endgame | 2 | 30 |
| hailstorm-los-off | 2 | 150 |
| load-midgame | 0 | 900 |
| load-targets | 0 | 300 |
| mission-build-unit | 0 | 180 |
| mission-capture | 0 | 660 |
| mission-defeat-passes-x | 0 | 270 |
| mission-kill-mobile | 0 | 360 |
| mission-kill-of-type | 0 | 360 |
| mission-passes-x | 0 | 510 |
| mission-passes-z | 0 | 240 |
| mission-radius | 0 | 2700 |
| mission-victory | 0 | 360 |
| orders-air | 2 | 4600 |
| orders-air-fights | 2 | 1500 |
| orders-air-repair | 2 | 900 |
| orders-build-patrol | 2 | 600 |
| orders-guard-attacked | 2 | 600 |
| orders-guard-reclaim | 2 | 600 |
| orders-immediate | 2 | 1000 |
| orders-tier2-core | 2 | 1300 |
| orders-tier2-spider | 2 | 700 |
| orders-tier2-vader | 2 | 420 |
| save-midgame | 2 | 1800 |
| save-targets | 2 | 450 |
| sensors-floating-teeth-los-off | 2 | 400 |
| share-all | 2 | 960 |
| ui-build-menu | 2 | 200 |
| ui-build-place | 2 | 200 |
| ui-debug-keys | 2 | 80 |
| ui-dialogs | 2 | 61 |
| ui-groups | 2 | 300 |
| ui-keys | 2 | 300 |
| ui-left-click-orders | 2 | 260 |
| ui-scroll-groups | 2 | 700 |
| ui-share-chat | 3 | 120 |
| units-transport-ship | 2 | 200 |
| view-acid-plants | 2 | 580 |
| view-bars-builds | 2 | 300 |
| view-fleet | 2 | 340 |
| view-fog-edges | 2 | 515 |
| view-follow-structure | 2 | 200 |
| view-los-off-shots | 2 | 200 |
| view-overlays | 2 | 480 |
| view-speed | 2 | 80 |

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
