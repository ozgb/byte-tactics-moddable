# The presentation gate

`tools/presentationgate.py` judges a presentation by what it draws, plays and sends for a stored recording, and by nothing
else. It is the gate of a presentation module (`docs/presentation-interface.md`), as `tools/coregate.py` is the gate of a core.
The inputs are the recordings of `reference/presentation/` (`docs/presentation-recordings.md`), and the outputs are compared
with the stored logs of the same runs.

    uv run tools/presentationgate.py --check --tier --native --game-dir ~/.ta              # the native proof, the gate tier
    uv run tools/presentationgate.py --check SCENARIO ... --scope interface --native       # some scenarios, one scope
    uv run tools/presentationgate.py --check --module MODULE.wasm --game-dir ~/.ta         # a presentation module
    uv run tools/presentationgate.py --list                                                 # the frames each scope is non-empty in

Each scenario and scope prints one line, `equal` or `differs: <first difference>`. A scenario the host cannot run to its end
prints one line instead, `<scenario>: error (<the host's message>)`, or `<scenario>: refused (<the refusal>)` when a module
ended it (below), and the other scenarios still run. The exit status is 0 when every compared scope is equal, 1 when one
differs and 2 on an error, a scenario's included. `--jobs N` hosts N scenarios at once, each holding one of the machine's
run slots. Each run has a time limit ("The time limit of a run").

## How it works

The **host** is the exe in test mode. Given `-testpresent recording.bin` it does not run the simulation: it streams the
recording (named `recording.bin`, since the host's own recorder writes `presentation.bin`) frame by frame and, for each frame, gives the presentation the frame's input (`PresentationFrameInput`: the input
events, the sim events, the steps and the view in the module's `view` region). What the presentation draws, plays, and sends
through `display`, `sound`, `interface` and `commands` goes to the engine's own recorders, which write, in the run directory,
`display.txt`, `scopes.txt`, `sound.txt`, `ui.txt` and `commands.txt` in the formats of a native test-mode run. Areas and log
text come from the code that wrote the stored data, so no second copy of those rules exists.

What a presentation is **given** is the recording and the game's data files, and nothing of what it is judged on. The stored
outputs (`reference/sounds`, `ui`, `commands`, `display`, `displaylists` and the `scopes.txt` of a recording) are never put in
the host's game copy. The gate checks it in code: `host_inputs` lists what is put there (the recording unpacked into a
scratch directory, and a module), and `forbidden_inputs` refuses a file under `reference/` or one whose bytes are those of a
stored output, whatever its name.

What a presentation is **judged on** is the comparison below, per scope, with the stored data of the same scenario.

**The presentations behind the host.**

- `--module` loads a WASM presentation module (the one the clean-room engine builds) through its `wasm/modules.json` row.
  The host's module switch is `testmodule`; a gate run against a host without it stops with exit status 2.
- `--native` is the proof of the host and the comparison, not of a presentation. The scenario is first played natively with
  `-testrecord` and `-testdisplay all`; that run's own `displaylist.txt`, `sound.txt`, `ui.txt`, `commands.txt`,
  `scopes.txt` and `itemscopes.txt` are the feeder's files (`-testfeed`), and the host replays them through the same
  recorders. A display list line does not carry the clip rectangle that decides an item's scope, so `itemscopes.txt` gives
  it: after the line `bt-item-scopes 1`, one line for each listed frame, the frame's number and then the indices from 0,
  among the frame's item lines, of its `interface` items. An item inside the battle view that is one of them is replayed
  as `interface`. A `clear` item clears and records its own area, which is the whole of the target that the native run drew it on:
  a native run at another size than 640 by 480 draws its two loading frames (frames 1 and 2 of the stored lists) on a `screen` of 640 by 480 and takes the scenario's size
  from frame 3, while the host of a module makes its `screen` of 640 by 480 for those two frames and with the scenario's size from frame 3, unless the module made one in `Load`
  (`TargetCreate` of `screen`, below). An interface record of the feeder's `commands.txt` whose kind is no
  `PresentationCommandKind` (an event the core published for a chat line the presentation ran through `Console`) goes to the
  host's `commands.txt` as it is; every other one goes through `Send` and its refusals. The host's outputs, not the feeder's, are compared with the stored data. Fed its own output the gate must
  say `equal` in every scope, and it must say `differs` for the three faults below.
  The host writes an `input` record of the UI log from the frame of the recording that carries the event, and feeds every other
  record of `ui.txt` only once the `input` records before it in the feeder's file are written, so a window of one tick that the
  recording splits into two frames keeps its order (`ui-ctrl-window`: the `group` that the second key makes follows that key's `input` line).

## The time limit of a run

A run of the host has a limit of wall-clock time: **900 s, or one second for every 20 frames of the scenario's recording
when that is longer**. Four recordings are long enough for more than 900 s:

| Recording | Frames | Limit of a run |
| --- | --- | --- |
| `long-great-divide-2p`, `long-greenhaven-8p` | 54002 | 2700 s |
| `mission-timer` | 36212 | 1810 s |
| `skirmish4-long` | 27002 | 1350 s |

Every other recording, each one of the gate tier included, has 900 s. `--list` prints the frames.

The limit is on one run, from the start of the game's process to its end: the game's start, the match load, every frame (the
module's `Load`, `Frame` and `Shutdown` and the host's recording of what they send) and the copying back of the run's files.
It is wall-clock time, so what else the machine is doing counts: a request hosts two scenarios at once, beside whatever
other gates play. The comparison with the stored data comes after the run and is in no limit.

- A module request runs each scenario once, and the limit is that run's.
- A scenario that loads a save first plays the scenario that makes the save. That saver run is a run of its own with a limit
  of its own, 900 s: its time does not count against the scenario's, no module is loaded in it, and a saver run that fails,
  by reaching its limit too, is answered `the host could not run the scenario`.
- A native proof (`--native`) runs a scenario twice, the native play that makes the feed and then the host, each with the
  scenario's limit.

A run that reaches its limit is stopped, and no scope of that scenario is judged: the gate log says `<scenario>: error (the
run reached the time limit of N s)`, the verdict of a request lists the scenario in `failed` with the error `the run reached
the time limit of N s`, and the other scenarios are judged as usual. A refusal, or a frame too big for the scratch area,
that the host reported before the run was stopped is answered in its place. A whole request has a limit of its own
(`host-timeout`, "Submitting a module").

**How fast a module has to be.** Every limit comes to about 50 ms or more for each frame of its recording, on average over
the run and with the host's own work in that time. Measured on 2026-12-04 on a machine of 20 threads: a request over all
127 recordings with a first `battle` module, and the native proof over the same recordings, each hosting two scenarios at
once, at low scheduling priority, beside other gates (one-minute load 2 to 10 during the module request, 3 to 20 during the
native proof). The longest runs, in seconds of the run:

| Recording | Limit | The module's run | Native: the feed run | Native: the host run |
| --- | --- | --- | --- | --- |
| `long-greenhaven-8p` | 2700 | 847 | 662 | 183 |
| `long-great-divide-2p` | 2700 | 674 | 332 | 162 |
| `features-forest-fire` | 900 | 274 | 79 | 23 |
| `eight-pincushion-teams` | 900 | 273 | 117 | 30 |
| `mission-timer` | 1810 | 239 | 275 | 142 |
| `skirmish4-long` | 1350 | 198 | 195 | 65 |

Every other run took 137 s or less with the module and 172 s or less natively. The whole request took 41 minutes and the
native proof 53. So that module used less than a third of the limit on every recording. A limit of 900 s for every recording
would have left it 53 s to spare on `long-greenhaven-8p`, too little for a busy machine, which is why the long recordings
have more.

## The four scopes

A frame's items are in exactly one of `battle`, `interface` and `frontend` (`docs/presentation-recordings.md`, "The rule"):
a frame with no view is all `frontend`; in a frame with a view an item on `screen` inside the battle view `128 32 640 448`
(`128 32 <width> <height - 32>` for a recording whose header gives another display size) is `battle` and every other item is `interface`. The sounds are the fourth scope. The comparison is this partition and no
other, so the four together are the whole of it:

| Scope | Holds | Compared with |
| --- | --- | --- |
| `battle` | The items of the battle view: terrain, units, features, projectiles, explosions, fog, selection boxes, drawn on `screen` inside `128 32 640 448` (at another display size, `128 32 <width> <height - 32>`). | The `bc bo bs` columns of `scopes.txt`, against the stored `scopes.txt`. |
| `interface` | The panels, minimap, menus and dialogs drawn over a battle, the items on other targets, the frame line and the cursor line of a frame with a view; the UI log; the commands the interface sends. | The `ic io is` columns; `ui.txt` against `reference/ui`; `commands.txt`, decoded by `tools/interfacelog.py`, against `reference/commands`. |
| `frontend` | The items of the frames with no view: the loading screens before every match and the frontend's menus; the frame and cursor lines of those frames. | The `fc fo fs` columns. |
| `sound` | The sound requests of each frame and of the tail. | The `sc` column (and `tail`); `sound.txt` against `reference/sounds`, a line's stamp allowed to be its frame's tick, the tick before it, or the tick of the first frame at or after the stored stamp, as in "Known gaps of the recording". |

**The view stream of `frontend-skirmish`.** The UI log of `frontend-skirmish` has `1 view 943` and `2 view 945`
(`docs/ui-log.md`, "The view stream"), as has that of `frontend-still-mouse`, that of `frontend-endgame` `1 view 863` and `2 view 865`, that of `frontend-cc-mission` `1 view 978` and `2 view 980`, that of `frontend-endmission` `1 view 909` and `2 view 911` that of `frontend-menu-settings` `1 view 887` and `2 view 889` and that of `frontend-side0-after-core` `1 view 961` and `2 view 963`, where of the 167 recordings that start in a match 135 have `1 view 1` and no more until something draws. 28 have another count at tick 1 (2 to 337): the match load's records are drained before tick 1, and each geothermal vent's plume
(`SIM_EVENT_TIMED_SUB_PARTICLES`, recorded at tick 0) draws as it is made, and in some scenarios the events of tick 1 itself draw too. `load-camera`, `load-input`,
`load-midgame` and `load-targets` have no record at tick 1: a saved game's first records are one tick after the tick it was saved at (100, 100, 900 and 150), `101 view 1`, `101 view 1`, `901 view 1` and `151 view 1`. The 943 draws of
tick 1 are the menus' (942, the menu's animated sparks among them, in the frames before tick 1) and the draw that picks a unit's speech line
(one). **The two draws of tick 2 are the music's**, made when the match the menus started finishes loading: the
music changes from the menus' category to the battle's, which makes the music pick its next track with one draw, and the load then
finds no track playing and asks for the next one, which draws again. They are counted in the frame after tick 1, so the log credits them to tick 2.
They belong to the **frontend**: only a match the menus start makes them (a scenario that starts in a match never was in the menus'
music category), and the part of a module that starts the match is the one whose `View` call must count them. The picks are
`MusicCalls` since 1.18: the module counts the two draws of the view stream between tick 1 and tick 2, and the
`music_category` and `music_track` records of the sound log say what it asked the host to play (`docs/sound-log.md`).

A scenario with no stored commands (every scenario without an `input` line) must have no interface record from the host. A
stored UI or sound log that is missing is a difference. A scenario of `COMMANDS_LEFT_OUT` in `tools/reference.py` has the
host's commands of the kind it names left out before the comparison, as `reference.py --check` leaves them out of the run's
(`docs/commands.md`), and its `interface` line is `equal (<n> <kind> command(s) left out: <reason>)` when it left any out.

`display` is not a scope but a cross-check that is always run: the host's `display.txt` as a whole against
`reference/display`, one digest for each frame whatever its scope. It catches an item that is in no scope's column but
changes the frame, and names the same frame as the scope that differs.

**The first difference** is named as `frame F, tick T, item I`, as `tools/displaylog.py` names it. For the digest columns the
item is the column that differs: `count`, `ordered` or `set` (and `digest` for the sound pair, `tail` for the tail line),
`frame` when the files do not hold the same frames, and `digest line N` for `display`. For `ui`, `sound` and `commands` the
item is the line (`line N`), the tick is the one the line starts with, and the frame is the first frame drawn at or after
that tick. A digest says that a frame differs, not which item: when the host also writes `displaylist.txt`, run
`tools/displaylog.py compare` on it and the stored list of `reference/displaylists/` for the item.

### Which scenarios exercise each scope

`--list` prints, for each of the 178 stored recordings, its frames and the number of them in which each scope is non-empty:

- `frontend`: every scenario has 3 frames of loading screen before its match, so the loading screens are compared in all
  178. `frontend-skirmish`, `frontend-endgame`, `frontend-still-mouse` and `frontend-console-music` (`frontend 1`) play the menus: 275 frames of each have no view, from the
  main menu through Single, Skirmish and Select Map to Start, and `frontend-endgame` has 126 more after the end of its match
  (`after_end`), from the fade through the statistics screen and Main Menu to the main menu. `frontend-endmission` (`frontend 1`, game type 1) has 162 before its match, from the main menu through New Campaign and the briefing to Start, and 270 after it, from the glamour screen's fade in from black through the end mission screen and the next mission's briefing to the main menu. `frontend-menu-settings` (`frontend 1`) has 833: it plays the options panel's music page and the new game screen
  before its skirmish. `frontend-music-undo` and `frontend-music-orders` (`frontend 1`) have 675 and 387 before theirs, from the main menu through the options panel's music page to Start. `frontend-krogoth-glamour` (`frontend 1`, game type 1) has 290 before its match, from the main menu through New Campaign, the campaign list and the briefing to Start, and 52 after it, of the glamour screen. `frontend-cc-mission` (`frontend 1`, game type 1) has 260 before its match, from the main menu through New Campaign, the Core side and the campaign list to the first mission's briefing and Start, and none after it. `frontend-side0-after-core` (`frontend 1`, game type 1) has 238 before its match, from the main menu through New Campaign, the Side1 picture and then the Side0 picture, and the briefing to Start, and none after it. `endgame-army`, which starts
  in its match, has 3 after the end of it, the first with the removal's events. `view-victory` and `view-defeat` have 11
  after the end of theirs, 4 of them with `frontend` items.
- `battle` and `interface`: every other scenario draws the battle view and its panels from the first tick; the two are
  non-empty in the same frames, as many as the scenario has frames with a view, except in `ui-dialogs`, which has one frame
  more with `interface` items, `view-overlays`, whose frames 214 to 218, paused at tick 210, have none, and `ui-exit-to-menu`, whose frames 38 to 86, after its leave, have a view and no `battle` items (frames 15 to 86 have no steps). The scenarios
  that open the interface's own screens are `ui-dialogs` (pause, options, exit menu), `ui-exit-to-menu` (the exit menu's Exit to Menu), `ui-unit-info-picture` (the unit information dialog), `screen-options-1600`, `screen-options-1024` and `screen-panels-1024` (the options panel and the unit information dialog at larger screen sizes), `screen-chat-1024` (the chat line, the tab menu and the share dialog at 1024 by 768), `ui-build-menu`, `ui-build-place`,
  `ui-share-chat`, `ui-held-timers`, `ui-groups`, `ui-groups-switchalt`, `ui-chat-right-click`, `ui-keys`, `ui-click-select`, `ui-drag-select`, `ui-left-click-orders`, `ui-right-click`,
  `ui-scroll-groups`, `ui-antinuke-range`, `ui-message-keys`, `ui-view-place`, `ui-score-panel`, `display-tab-menu`, `display-chat-dither`, `display-debug-overlay` and
  `view-overlays`. These, `ai-squads`, `frontend-skirmish`, `frontend-endgame`, `frontend-cc-mission`, `frontend-endmission`, `frontend-menu-settings`, `frontend-still-mouse`, `frontend-console-music`, `frontend-music-undo`, `frontend-music-orders`, `frontend-krogoth-glamour`, `frontend-side0-after-core`, `los-radar-cloak`, `save-camera`,
  `ui-console-unit-at-cursor`, `ui-console-wildcard-edge`, `ui-debug-keys`, `ui-options-music-no-tracks`, `ui-pending-keys`, `view-fog-edges` and `view-follow-structure` have a stored interface command log.
- `sound`: every scenario asks for sounds (at least the stop at load). The ones that ask for many are the long and
  combat scenarios: `long-great-divide-2p` and `long-greenhaven-8p` (over 2,400 frames with sounds each), `skirmish4-long`,
  `orders-guard-attacked`, `edges-targeting-lead`, `mission-radius`, `edges-economy-targeting`, `save-targets`, `load-targets`,
  `conditions-dark-side` and `mission-build-unit`; `frontend-skirmish`, `frontend-menu-settings`, `frontend-still-mouse`, `frontend-console-music`, `frontend-music-undo` and `frontend-music-orders` carry the menus' sounds, `frontend-endgame` the statistics screen's, `frontend-endmission` the glamour screen's and the end mission screen's, and `frontend-krogoth-glamour` the briefing's and the glamour screen's.

## The known gaps of the view

22 rows of `docs/view.md` ("The reads") are `Left out:`, 11 read only by the menus and setup screens, 3 only by the debug
overlays, 5 network state for the music's mood, and 3 others. A row is left out of the view because no display, sound or
command of the play depends on it, so a module that never sees it can still be equal. This section says, for each scope,
which rows a function that scope runs reads, by `data/access_presentation/<scenario>.csv` (the reads of the reference
scenarios) and, where the access data is silent, by judgement, which it says. A function belongs to the scope of what it
draws.

The access data covers the ticks of a match. It shows no read of a menu function, in `frontend-skirmish` or any other
scenario, so "the menus read these rows" below is the view's own classification, not a read this repository logged.

### `battle`

No left-out row is read by a function that draws only the battle view. One is read by the battle frame's drawing, which draws the
battle and the interface of a frame:

| Row | Function and scenarios | Handled |
| --- | --- | --- |
| `bits_2a44` | the battle frame's drawing in `display-debug-overlay` and `ui-debug-keys` | Read to decide whether debug mode is on, which the recording carries as input events (F11 and the keys); the overlay's items are in these two recordings, and nothing of the row is needed to draw them. |
| `AiSearchGoal::active`, `AiSearchGoal::count` | None: the access data has no reader. Judgement: the debug overlay masks 0x1 and 0x2 of `endGameFlags` draw them over the battle view. | No stored scenario turns those masks on (the `m` keys of `display-debug-overlay` and `view-overlays` pick other overlays), so the battle comparison never reaches them. A module that draws them is not judged on them. |
| `Player::messages` | The access data names no presentation reader. Judgement: the debug overlays above draw it. | As the row above: the overlays that read them are not turned on, so the battle comparison never reaches them. |

Debug overlay mode 1 (F11, then the `m` key, which steps through modes 1 to 4 and back to none) draws two things the view
does not carry, and neither is judged: the pass-map diagonals of the selected unit's movement class, and the mark of a cell the
pathfinder holds in its search, the `G` (its colour drawn from the view's random stream) and the lines of its arrow.
`view-overlays` shows mode 1 while neither is there to draw, and no other stored display list holds them.

### `interface`

| Row | Function and scenarios | Handled |
| --- | --- | --- |
| `bits_2a44` | the options panel's opening, layout and click handling in `ui-dialogs`; the battle frame's drawing in `display-debug-overlay` and `ui-debug-keys` | Network state that picks the options panel's lines; the panel is in the `ui-dialogs` recording, where it draws the same items whatever the row holds (the human game is not a network game). |
| `block` | the options panel's opening in `ui-dialogs`; the status panel in `view-overlays` | The options the panel may restore. The recording carries the clicks that change them; the panel's items are in `ui-dialogs`. The status panel reads the unit limit, which the view carries (`PlayerView.maxUnits`). |
| `g_emptyText` | The `StringRef` constructor, in scenarios with menus and dialogs (`ui-dialogs`, `ui-build-menu`, `ui-share-chat`, `display-tab-menu`, `display-chat-dither`, `ui-scroll-groups`) | A constant, the empty string. No handling needed. |
| `BroadcastToggleFlags::b0` | No reader in the access data | A key's toggle bit, presentation state of the input: it comes from the input events of the recording. |
| `AiSearchGoal::*`, `Player::messages` | The access data names no presentation reader | Debug overlays, not turned on by any scenario, as for `battle`. |

### `frontend`

The 11 menu rows are the ones that matter here: `Player::alliedBy`, `Player::id`, `Player::joinTime`, `Player::ping`,
`Player::rejectReason`, `PlayerInfoEntry::info`, `UnitDef::fbiChecksum`, `UnitDef::norestrict`, `difficulty`, `g_quirks` and
`sides`. The view says that they are read only by the menus and setup screens, and that the match setup supplies them. The
`frontend` scope compares the frames with no view: the 3 loading frames of each scenario, which draw no menu, the 275 menu
frames of each of `frontend-skirmish`, `frontend-endgame`, `frontend-still-mouse` and `frontend-console-music`, the 162 of `frontend-endmission`, the 833 of `frontend-menu-settings`, the 675 of `frontend-music-undo`, the 387 of `frontend-music-orders`, the 290 before and 52 after the match of `frontend-krogoth-glamour`, the 238 of `frontend-side0-after-core`, the 126 end-of-game frames of `frontend-endgame`, the 270 end-of-mission frames of `frontend-endmission`, the 3 of `endgame-army` and the 11 each of `view-victory` and `view-defeat`.

| Rows | Reached by `frontend`? | Handled |
| --- | --- | --- |
| `difficulty`, `sides`, `g_quirks` | Judgement: the skirmish setup screens `frontend-skirmish` passes through (Single, Skirmish, Select Map, the player slots) draw the side and the difficulty. The access data cannot confirm it. | The items are in the stored recording `frontend-skirmish`, which holds those frames: what the module draws for them is compared there. The values the screens read are the match setup's, which the host gives the module with the setup, not in a frame's view. |
| `Player::alliedBy`, `Player::id`, `Player::joinTime`, `Player::ping`, `Player::rejectReason`, `PlayerInfoEntry::info` | No. They are the multiplayer lobby's (the player list, the join messages, the ping column, the reject message). No scenario enters the multiplayer menus. | The comparison never reaches them: no recording holds a lobby frame. A module's lobby is not judged. |
| `UnitDef::fbiChecksum`, `UnitDef::norestrict` | No. The checksum is read when a game is set up for a network, and the restriction by the setup's unit list. `frontend-skirmish` sets neither. | Never reached, as above. |

The loading frames draw from the data files only, with the 3 frames' items in every scenario's `frontend` columns.

### `sound`

| Rows | Function and scenarios | Handled |
| --- | --- | --- |
| `bits_2a44`, `flags_38d75` | the music's activity update, in all 178 scenarios (reader `presentation`) | They decide which frames sample the music's mood (a match has started and is not loading), which the module asks the host for as a `music_category` request (`MusicCalls.SetCategory`), so the sound scope compares the moods' changes. In their place the module samples from the frame after a match's start to the last frame before its units are removed (`docs/presentation-interface.md`, section 4, "`music`", "The battle's mood"). |
| `flags_2a44`, `loaded`, `netGameFlags` | None in the access data of the presentation (judgement: the same music mood and the network lines, as the view says) | Never reached, as above. |

A module that asks for another music category, track, narration file or volume, or stops, pauses or resumes the music where 3.1c does not, or at another time, is caught by `sound`, as one that
asks for a sound, stops a stream or stops all sounds at another time is. What the host then plays is not judged: the track's
sound, the fades and the gaps between tracks are the host's, on the wall clock, and are judged by ear, by this repository's
music play-test, which is not part of the kit. A test-mode run never plays a track and never starts a narration stream, so the stored
sound logs hold only the requests.

**The music's fades.** 3.1c's fade ends by itself in a test-mode run, on its own timer, about 1.3 seconds after it starts
(`docs/presentation-interface.md`, section 4, "When a fade ends"), so at every stored change whose old category is not 4 the earlier
fade has ended (a change from 4 gives `fade` 0 whether it has or not). The gate's host sends the end of each fade it is asked for as `PRESENTATION_INPUT_TRACK_END` (`a` 0, `b` 0), on its frame clock,
as the music's mood is sampled on the frame clock (`docs/scenario-format.md`, "The music's mood"): **38 frames** after the frame of the
`SetCategory` that asks for the fade, and **159 frames** (38 and 121 for the gap) when the new category is 0. The input comes last among
the frame's inputs. A later `SetCategory` with `fade` 1 replaces the end with its own, a `StopMusic` drops it, and a change with `fade` 0
leaves it running. 38 frames of 33 ms are the fade's 38 timer units (19 steps of 2, a timer unit being a thirtieth of a second), and 121
frames are the gap's 120 units, each count rounded to the frame clock as 3.1c's timers would count those units on it. 3.1c's own fade
runs on the wall clock in a test-mode run, and lasted 300 to 435 ticks on `long-great-divide-2p` (#1906), so no frame count copies it;
the counts were chosen so that a module that follows the kit asks for what the reference logged in every stored run. The check,
over the 178 stored runs: each `music_category` line's `fade` is the one the kit's rule gives with the host's ends at these frames
(1 at each change of the battle's mood and at each change to 4 from 0, 0 at each change from 4 to 0), each stored
`PRESENTATION_INPUT_TRACK_END` is at the frame the host's rule gives, and no end reaches a module whose fade has already ended
outside category 4 in a session with tracks, where the module would pick a track that 3.1c does not. In the sessions with tracks
every fade is to category 4 (frame 3 of each `frontend 1` run, the end of the match in `frontend-endgame`, `frontend-endmission` and `frontend-krogoth-glamour`,
and the console's `musicmode 4` at frame 575 of `frontend-console-music`) but one, the fade to 2 at frame 825 of `frontend-console-music`,
which the `cdstop` of the same frame ends; the fades to 0 and 1 are in the sessions with a map, which have no tracks. The counts are
bounded only where a change ends the module's fade before the host's end: the console's change to 0 at frame 725 of
`frontend-console-music`, 150 frames after its fade to 4, and the battle's load at frame 164 of `frontend-endmission`, 161 frames after
its first fade. Any fade count from 1 to 149 frames passes, with any gap (the check run at 1, 38, 100 and 159 to 200 frames, and with
gaps of 0, 121 and 1000 frames); 38 and 121 are the counts of 3.1c's timers. The stored recordings hold
the ends of the reference's own fades, which the gate's host writes from the sound log's lines as the module's host writes them from its
calls; a host that hosts a module sends the ends of the module's fades, never the recording's.

**What no stored run judges of the music.** Each behaviour below is the module's (`docs/presentation-interface.md`, section 4,
"`music`"), and a module that gets it wrong still passes, since no stored output can differ. The first eight cannot be judged by
any stored run as the logs, the recording, the game's data and the interface stand. The last three are judged by no stored run
yet: they need a host input, a host answer or saved settings that no scenario can set.

- **The reads of `TrackCount` and `Playing`.** A read is no request: neither the host nor 3.1c's test-mode run logs one, so what
  the module decides from them is judged only through what it decides, the picks (the `music_track` lines and the draws of the
  view stream that the `View` counts hold) and the requests that follow. A module that skips a read, or reads more often than
  3.1c, is not caught.
- **The directory of a narration file.** The sound log's `narration` line holds the file's name without its directory
  (`narration arm01.WAV`, and the glamour screen's `narration Exp1kevs.WAV` in `frontend-krogoth-glamour`, `docs/sound-log.md`),
  so no stored output shows the directory a module built, in any run, and the mission's stored load records name no narration
  or glamour sound file. The rule is stated in `docs/presentation-interface.md`, section 4, "Where a narration file is".
- **A narration path that the host refuses, or that names no file.** Every mission of the game's data that names a narration or
  a glamour sound names a plain file name, so no run asks for a path with a byte outside 0x20 to 0x7e, an empty name or one that
  ends in a slash or backslash; an empty entry names no file and asks for nothing. Only a mission file made for the purpose
  reaches them, and the gate plays the game's data only.
- **What a refused call leaves.** No stored run ends with a refusal, and the gate answers a run that one ends with the refusal's
  line alone (`refused`, "Submitting a module"), so nothing judges the logs a host has written when a refused call ends the run,
  that the refused call has no line of its own, or which fault of a call with several is the one refused (a `StartNarration`
  path with a byte outside 0x20 to 0x7e and over 255 bytes, or one that runs past the module memory). The order and the texts of
  the gate's host are in `docs/presentation-interface.md`, section 4, "What a refusal leaves". The core gate has no vector of a
  refused music call, and a `CORE play` run that a refusal ends exits with status 2 and is not read (`docs/core-gate.md`, "The
  scenario mode"), so a core's order, texts and logs there are its own.
- **A `frameTime` other than 0.** The host passes 0 in every frame and a recording holds no frame time ("Running a module", "The
  frame time"), so the music clock's reading from the frame time (`docs/presentation-interface.md`, section 4, "The battle's
  mood") is never reached, nor is a frame whose `frameTime` is negative, which neither makes the clock live nor moves it.
- **A console music command with a value outside its range** (`musicmode` outside 0 to 4, `cdplay` below 0 or above the track
  count). The module drops it (`docs/presentation-interface.md`, section 4, "The console's music commands"), where 3.1c's own run
  asks for the category or the track it was given, a request the host refuses. A stored run of it would hold a request no module
  may make, so none is recorded; `frontend-console-music` and `frontend-music-orders` give values in range only. So no stored
  run holds a request that the host refuses (`a music track is outside 1 to the track count` and the category and volume
  sentences): no other request of 3.1c is outside its range, and the one past the last track that Play All makes is not asked
  for (`docs/presentation-interface.md`, section 4, "Play all's track after the last").
- **A console music line that the game refuses.** 3.1c runs `musicmode`, `cdplay` and `cdstop` from the console whatever the
  line's permissions, so no line of the three is refused and every one gives its music input in the tick of the line.
- **The track display's redraw after Next, Previous and Stop with no tracks.** In a session with no tracks the three leave the
  display at `NO DISC` and the track type at track 0's category, so the redraw draws the picture already drawn, and a module that
  skips it draws the same frames. `ui-options-music-no-tracks` presses the four disc buttons with the display visible and judges
  Stop's `music_stop` and Play's player state (the `music_resume` as the options close, the `music_pause` as they open again).
- **An end that finds no fade in progress.** Every `PRESENTATION_INPUT_TRACK_END` of the stored recordings is the end of a fade
  ("The music's fades"): a test-mode run never plays a track, so no recording holds a track's end, and no stored run has a host
  fade that runs on after the module's fade ended early (`docs/presentation-interface.md`, section 4, "When a fade ends"). A run
  that reaches it needs the end of a track, which no scenario can give.
- **A `Playing` answer of 1, and a `TrackCount` other than 16 or 0.** The gate's host answers `Playing` 0 in every run, as a
  test-mode run's music device does, which never plays a track, and `TrackCount` 16 in a session that starts at the menus and 0
  in one that starts in a match; no scenario line sets another answer. So no run reaches a session of 99 tracks, the most a
  disc holds, and with it the tracks above 16 in the music page's table, Next and Previous round at 99, or a random pick
  that draws from 99. A run that judges another answer needs a scenario line that sets the host's answers, read by the gate's
  host and by the reference's own music host (the harness answers 3.1c's music device as the gate's host does), so that 3.1c's
  run is given the same answers.
- **Orders 0 and 5 or more.** They come only from saved settings, which the interface does not carry; every run starts at order
  4, and the music page's button sets 1 to 4.

The music behaviours that the scenarios of the game's inputs reach are each judged by a stored run: a pick with the playback
order Play All, Random or Repeat, and Stop with the order Repeat (`frontend-music-orders`), the briefing's `SHUTUP` button and the
glamour screen's narration (`frontend-krogoth-glamour`), `music_pause` and `music_resume` (the three runs that open the
in-match options with the player playing or paused), and the music page's Undo Changes and the options' Cancel with 16 tracks,
in the menus and in a match, with the track display above 1 (`frontend-music-undo`), and with no tracks
(`ui-options-music-no-tracks`). A session with no tracks starts in a match, so no run has the music page's restore with no
tracks in the menus.

### The three others

`BroadcastToggleFlags::b0`, `g_emptyText` and `block` are in the `interface` table: an input toggle, a constant and the
options panel's copy.

## The faults the gate must catch

`tools/test_presentationgate.py` holds three cases, at the comparison level on synthetic and stored data, and, when the
engine hosts a recording, on the native proof with the fault made in the feeder's files before the host runs:

- **An echo.** A feed built from the stored outputs (the stored sound, UI and command logs and the stored display lists,
  which exist only for the ticks of a scenario's `frames` line) cannot hold the frames after the list, so the scopes differ
  at the first frame the list lacks, and `forbidden_inputs` refuses to put the stored files in the host's copy at all.
- **A dropped draw.** One item line removed from a frame's display list changes the `count` of the scope that holds it, at
  that frame.
- **A reordered draw.** Two dependent items (one target, overlapping areas) swapped change the `ordered` and, because their
  layers swap, the `set` digest of their scope, at that frame.

## What the native proof does not show

- The scope of an item is that of the recorders that saw its clip rectangle. The Python function that builds a scopes.txt from
  a display list (the one the unit tests use) takes the item's area for its clip, which is exact for `display-tab-menu` and
  `ui-click-select` and not for every frame of `ui-dialogs`, where an interface item has an area inside the battle view.
  Judging a module never uses it: the module is compared with the stored `scopes.txt`.
- A native run has the engine's own presentation behind the recorders, not a module behind the interface, so a gap of the
  view (a read the module cannot make) shows only when a clean-room module cannot reach `equal`.

## Running a module

`-testpresent recording.bin -testmodule NAME` (which this repository's play-test and trace tools, not part of the kit, pass as
`--testpresent` with `--testmodule` and as `testmodule=`) hosts a presentation module in place of the native feeder: `NAME` is a `.wasm` in the game copy, placed with `put`
(`presentationgate.host_inputs` does it, always as `submitted.wasm`, which no runtime module is named, so that a submitted file named
like one, `wind_meteors.wasm` say, cannot take that module's place), and exactly one of `-testfeed` and `-testmodule` goes with `-testpresent`. The run needs the
WASM modules (not `-modules=native`): the host loads the file through the manifest's `presentation` row, as the entry `presentation`,
on the loader and the one shared memory the other modules use, and defines the six import groups (`display`, `sound`, `interface`,
`commands`, `music`, `files`: 84 calls, by the names and kinds of the manifest) for it in the host's glue. The same loader holds the
imports of the other modules, so before it instantiates the file the host refuses one that imports anything but these calls,
the memory and the table (`docs/presentation-interface.md`, section 4). It shares the memory with the other modules but not the
table: the module gets a table of its own, of the same size and with its range at the same indices, so no entry of another
module (nor an import another module's element segments put there) is in reach of its `call_indirect`. Without the switch
nothing of this runs.

What the host puts in the module's memory:

- **The view.** The frame's `PlayerView`, whole, at the `view` region's base (the base the manifest's layout gives it), when it differs
  from what the region holds; the frame input's `view` is that address, or 0 while no match is loaded. The region keeps the last view
  across a frame with no view.
- **The presentation memory.** Nothing. The `presentation_memory` region of the manifest (`docs/module-abi.md`, section 2.1: 64 MiB above the view) is the module's alone: the host never writes or reads it, it holds zeros at the start, and the module allocates in it itself.
- **The frame time.** `PresentationFrameInput.frameTime` (presentation 1.15) is 0 in every frame the host hosts: a recording holds no frame time, because a test-mode run's is 0 (3.1c's own frame time is 0 there, so no stored frame shows an arrow or edge scroll), and the host passes the 0 of the run the recording came from. Every recording stays as it is, and every frame of the gate is unchanged.
- **The frame input.** `PresentationFrameInput`, then the `inputs`, `events`, `radar` and `poses` arrays, with each radar
  snapshot's bytes after the `radar` array, one after the other from the base of the scratch area (327680 bytes, `scratch` of the
  manifest). The scratch area is where the ABI already puts the copy of a slot's argument for the length of one call
  (`docs/module-abi.md`, section 7.2), no module keeps an address in it, and it is larger than the spare bytes of the view region
  (38776, the 266 pages less `sizeof(PlayerView)`), which stay the view region's. The largest frame input of the stored recordings is 194016 bytes (frame 2 of
  `console-burnall-big-map`, the load's events and radar snapshots on the largest map), and the next are 162120 (frame 6813 of
  `six-yerrot-mountains`) and 152980 (frame 2 of `mission-defeat-passes-x`). A frame whose input and arrays do not fit ends the run
  with `frame N: the input arrays take X bytes and the scratch area holds Y`.
- **The load record.** `PresentationLoad` at the same place: the recording header's `viewSeed`, `width`, `height`, `crtSeed`, `fromSave`, `cameraX`, `cameraZ`, `map`, `interfaceType`, the page bits (`pageBitCount` and `pageBits`), `difficulty`, `side` and `debugKeys`, passed to `Load`
  once, before the first frame is hosted.

`Frame` runs once for each recorded frame, `Shutdown` after the last, and a `Frame` that returns 1 ends the run after that frame. The
fuel counter is set before each call to the row's `fuel_budget`, or 2147483647 when the row has none (it has none). A frame must make
one display `FrameBegin` and one `FrameEnd`, and starts on `screen` with its whole surface as the clip; `Target` refuses a name no
`TargetCreate` made. A trap, an import refusal or running out of fuel ends the run with exit status 2 and the loader's message
(`presentation trapped at tick N: ...`, `presentation ran out of fuel at tick N: ...`). The host also writes `refusal.txt` in its
run directory: `import NAME: text`, `trap: the module trapped` or `fuel: the module ran out of fuel`. A trap in `__fuel_set` is
the module's, like one in `Load`, `Frame` or `Shutdown`, and no import runs while the host calls `__fuel_get` after a trap. A frame
too big for the scratch area is written to `failure.txt`. The gate reads a module run's refusal and failure from those two files
and its exit code from the run's result, never from the log, which cuts a long backtrace and holds the module's own strings
(the line of `Console`, the names in the backtrace). A control character of a `Console` line or of a trap's message is logged as
a space.

**The match the menus start.** A recording of a scenario with `frontend 1` (`frontend-skirmish`, `frontend-endgame`, `frontend-cc-mission`, `frontend-endmission`, `frontend-menu-settings`, `frontend-still-mouse`, `frontend-console-music`, `frontend-music-undo`, `frontend-music-orders`, `frontend-krogoth-glamour` and `frontend-side0-after-core`) holds the match the menus
set up, and the module sets it up again with `StartMatch`. The host answers 0 to the one call of such a recording that is the first one
whose setup log equals the scenario's, and 1 to every other call, with the setup it refused unchanged: a call in a recording whose
match no menu starts (a refusal, as 3.1c starts a match only from its menus), a call after the host accepted one, a call while a match is
loaded (from the frame whose `matchEvent` is `PRESENTATION_MATCH_LOADED` to the one that ends it), a setup whose log differs from the
scenario's, and a record whose side is not in the game's side data. The host writes the log from the record by the rule of
`docs/scenario-format.md`, section 3.6 (the same rule as the harness's own writer, with the side names of the game's side data) in `startmatch.txt` of
its run directory (not `setup.txt`, which a run writes for its own match, `docs/scenario-format.md`, section 3.6), whether it accepted the setup or not. To know the scenario's log the host is given, beside the recording
(`recording.bin.setup`), the FNV-1a of the stored `reference/setup/<scenario>.txt` as eight hexadecimal digits, the digest and not
the log, so the file gives a module nothing to echo. The gate compares `startmatch.txt` with the stored log in the `frontend` scope: a first
differing line is reported as `setup line N` (`differs: item setup line 3: stored ..., got ...`). A module that never calls `StartMatch`
is not judged on it: the recorded match plays all the same, and `matchEvent` is `PRESENTATION_MATCH_LOADED` on its first frame.

**The names of surfaces.** A module names a surface as the game does (`docs/display-log.md`, "Names"), and never spells a log suffix. The
host gives each surface the log name the game's rule gives (`docs/display-log.md`, "A target"): a name is taken while a live surface has it,
and until the end of the frame when a surface of the name was freed earlier in that frame after an item of the frame drew on it or read it,
and a surface made of a taken name is `<name>#<n>` with the smallest `n` from 2 that is not taken. So `TargetCreate` of `SAVE%20UNDER` while
one is up gives the new one the log name `SAVE%20UNDER#2`, and so does `TargetCreate` of it after a `TargetFree` of the first in the same
frame, if an item of the frame drew on the first or read it before it was freed (in frame 23 of `frontend-skirmish` the main menu's
`SAVE%20UNDER` is freed and then `SINGLE.GUI`'s is made, and the list names the second `SAVE%20UNDER#2`). A surface freed with no item of the
frame on it leaves its name free, and no name stays taken into the next frame: a surface made after `FrameEnd` has the plain name again.
`Target`, `TargetFree`, `Copy`, the source of `Blit` and the `target:` pictures of a name mean the newest live surface of that name, as the
dialogs of the game nest, so a module frees the second before the first, and a name freed this frame means no surface (`Target` of it is
refused). `screen` is the frame's own surface: `TargetCreate` of it never shrinks it. A request that is bigger on neither axis does nothing; a request bigger
on at least one axis takes the larger of each axis and clears the surface. It is legal in `Load`, outside a frame, where no `screen` exists yet; the host makes
one of 640 by 480 for the first two frames and one with the scenario's size from frame 3 when the module made none. The `clear` item takes the size `screen` has at that moment, whatever the clip. A live host sets the size exactly instead. A name that already ends in `#n` is taken as given, and
makes the lower ones if the host has none.

`Send` refuses in this order, and the first fault is the one reported: a pointer outside the module's memory
(`pointer argument 0 is outside the module memory`), an event that runs past it (`the event runs past the module memory`), a kind that
is not a `PresentationCommandKind` (`the kind is not a PresentationCommandKind`), then a size other than the kind's payload's
(`the size is not the payload's size of its kind`), each prefixed `import Send: `.

`FindFirst` refuses a path longer than 255 bytes (`import FindFirst: the path is longer than 255 bytes`) and a state below -1 (`import FindFirst: the state is below -1`).

`CountDirectoryEntries` refuses a path longer than 255 bytes (`import CountDirectoryEntries: the path is longer than 255 bytes`). A picture
name that names a picture file (`file:entry:index`) refuses a file part of 260 bytes or more, at the import that uses the name
(`import Sprite: a picture file name is longer than 259 bytes`; the cursor's name is refused at `FrameEnd`). A `target:` picture
whose surface name is longer than 159 bytes is refused at the import that uses it (`import Sprite: the name is longer than
159 bytes`).

The fixtures are in `tests/presentation` (hand-written `.wat`, built with the canonical-NaN pass and the fuel pass by `uv run tools/corefixtures.py build`),
and `uv run tools/test_presentationhost.py` hosts each on the recording of `display-tab-menu`: `calls` makes a fixed list of calls
and the test asserts the sound, UI and command lines it writes and the frames it counts; `speed_out_of_range` asks `Speed` for 21, 0, -7 and 100000, and the test asserts that the UI log's `speed` records hold the speeds after the clamp to 1 to 20; each `send_*` fixture commits one fault
of `Send` (a pointer, an event past the memory, a kind, and a larger and a smaller size for a struct kind and for each of the three
header-only kinds) or two adjacent ones (`send_pair_*`), and the test asserts the earlier refusal; `trap_unreachable`, `fuel_loop`
and `refuse_target_pointer` cover a trap, running out of fuel and a refused pointer of a display call; the three
`refuse_picturefromtarget_*` fixtures are refused by `PictureFromTarget` for a source no `TargetCreate` made, a rectangle outside its
source and a name outside the module memory, and `picture_from_target` copies a rectangle of a surface it filled and draws it with
`Pixels`, whose `picture` and `pixels` lines the test asserts; `refuse_deep` is refused
under a backtrace too long for the log, and `forged_refusal` puts refusals of its own into the log, which are not read. The
fixtures of `tests/presentation/raw` are built without the fuel pass and write their own `__fuel_set` and `__fuel_get`:
`fuel_set_forged` traps in `__fuel_set` under a name that imitates a host line, `fuel_get_calls` makes a refused call from
`__fuel_get`, and `fuel_get_traps` traps there. Each `refuse_import_*` fixture imports something section 4 of
`docs/presentation-interface.md` does not list, and is refused before any of its code runs. A fixture is not equal to a real
presentation.

## Submitting a module

A session that has no copy of the gate submits a presentation module through its mailbox: it makes the directory `/srv/outbox/ID/`
(`ID` is letters, digits, `_`, `.` and `-`, at most 64, starting with a letter or digit), writes in it `module.wasm` (at most 64 MiB, the
WebAssembly magic) and `presentation`, and last the empty file `ready`. `presentation` holds `tier` (the scenarios of the gate tier, the
default when the file is empty) or `all` (every stored recording of `reference/presentation/`). A request that also holds `core` or
`subsystem`, a `presentation` of any other text, or a file that is not a regular file is answered with an `error`.

The answer is `/srv/inbox/ID.json`, with `"gate": "presentationgate"` and the request's `id`:

- `verdict`: `equal` when every compared scope of every scenario is equal, `differs` when one is not, `refused` when the host
  ended the run because of the module (an import it may not have, a refused call, a trap or running out of fuel).
- `scopes`: for each of `battle`, `interface`, `frontend`, `sound` and `display`, the string `equal` or the first difference over the
  scenarios in name order: `scenario`, `frame` and `tick` (a number, or `null` when the log has none), `scope` and `item` (the item as
  "The first difference" above names it). `frame` and `tick` come from the stored data alone, so a line only the module's run
  has gives `null`. It holds no stored value: to see what differs, run the scenario's recording against the
  module's own output.
- `differences` (only when a scope differs): for each scope that is not `equal` in `scopes`, and no other, a list of the
  first difference of every scenario that differs in that scope, in name order, each in the form of `scopes` (`scenario`,
  `frame`, `tick`, `scope` and `item`). The first of a list is the one `scopes` gives. A scenario of the request that is
  neither in a scope's list nor in `failed` is `equal` in that scope. A difference known to stay therefore hides none
  that comes after it in name order. Over every stored recording the lists can hold several hundred entries, and the
  answer is one line of JSON.
- `failed` (only when there is one): each scenario the host could not run to its end (a scenario whose saver run failed
  included), in name order, as `scenario` and `error`,
  one of three forms, matched whole (`testpresent: frame F: presentation: frame F: the input arrays
  take X bytes and the scratch area holds Y`, a frame too big for the scratch area, as the host writes it to `failure.txt`;
  `the run reached the time limit of N s`, the module's run of that scenario was stopped at its limit, "The time limit of a
  run"; or `the game exited with code N`), and
  `the host could not run the scenario` for any other failure, so no other text crosses. It makes the verdict
  `differs`, and the other scenarios are judged as usual, so one scenario the host can't run hides none of the others. It is
  present only when the host ran at least one other scenario to its end.
- `refusal` (`refused` only): the one line of the refusal, `import NAME: text` for a refused call (the texts of `docs/presentation-interface.md`), `trap: the module trapped`, `fuel: the module ran out of fuel` or `load: the module has an import the interface does not list` (`docs/presentation-interface.md`, section 4: the host refused the module before any of its code ran).
  Only a text of the host's own list crosses (`tools/presentationrefusal.py`): where the host's message goes on with a name or a
  number the module chose (`a picture name without its frame: ...`, `unknown handle ...` and the like), the answer ends before it,
  and a text not on the list is `import NAME: refused`.
- `scenario` (`refused` only, and absent when the run stopped outside a scenario): the first refused scenario in name order.

A `refused` verdict and an `error` have neither `scopes` nor `differences`.

A fault of the host that stops the whole run, not of the module, and the gate's timeout (on the whole request, 4 hours
unless the host sets another; the limit of each run is above) are answered with an `error` and a
`reason` (`host-runtime`, `host-replayer`, `host-timeout`, or `unknown`) and no other text, never with a verdict. When no scenario
ran to its end (each failed in the host, in a saver run or in the module without a refusal), the answer is an `error` with the
reason `no-run`, `no scenario ran to its end`, which says nothing of whose fault it is. A refusal in any scenario makes the verdict `refused`, with the first refusal in
name order.

## Reporting progress

The progress page shows each presentation part's review stage and gate score from one line in a comment on the part's issue
in this repository: #1290 `sound`, #1287 `battle`, #1288 `interface`, #1289 `frontend`. The line is an HTML comment on its own line, so it doesn't show on GitHub:

    <!-- progress {"part":"battle","stage":"completeness","round":2,"head":"0901ae5"} -->
    <!-- progress {"part":"sound","stage":"gate","head":"048c57ed","equal":101,"of":109} -->

- `part`: `sound`, `battle`, `interface` or `frontend`.
- `stage`: `source-review` (a phase 2 verdict of the `spec-reviewer` skill), `completeness` (a phase 1 verdict) or `gate` (a
  `presentationgate.py --check --module` run of the part's module over every stored recording).
- `round`: the number the verdict gives itself (`phase 1 round 2` is 2), and for a verdict that reports several reviewer
  rounds, the last one's number. Each stage numbers its own rounds, over the part's whole life. Left out for `gate`.
- `head`: the ozgb/btm commit that was reviewed or run, as 7 or more hexadecimal digits.
- `equal` and `of`: only for `gate`, the scenarios whose line for the part's own scope is `equal`, and the scenarios compared. A
  run of a chosen list of scenarios (`--tier`, or names) posts no line.

Whoever posts the result writes the line in the same comment: the lead or the maintainer, never a sandboxed session. It holds
counts and a commit only, nothing from either repository's source. The page reads the newest line of each stage for each part,
from comments whose author is the repository's owner or a collaborator, and a part with no line shows only its spec and module state.

## Known gaps of the recording

The recording holds a frame's inputs and nothing else, so a frame-driven module cannot reproduce some details of the stored logs. The gate leaves each out of the comparison, and no stored data changes. A verdict says what the `sound` scope left out of a scenario, as in `console-iwin sound: equal (1 tail request left out)`: the counts of tail, scripted qbuild and harness-made requests, so the gap is visible. The core gate judges a core's `sound.txt` with the same code and the tail, stamp and scripted qbuild rules below, not the harness's StopAll (`docs/core-gate.md`, "The scenario mode", "The sound log").

- **The stamp of an `input` record** of the UI log. The host stamps an input with the tick of the frame that handles it. The native run stamps an `input T.F` event with the tick it was queued at, the frame before. The gate accepts an `input` record whose two stamps are the frame's tick or the tick before it, and compares the stamp as any other field otherwise: an input delivered later than that differs.
- **The stamp of a unit list.** The host's `select`, `group`, `groupsel` and `speed` records are stamped with the tick of the frame that carries them, since the calls take no tick. The native run stamps a `select` with the tick whose end changed the selection, which with `steps_per_frame` above 1 can be a tick with no frame (`view-steps`: `1 select -`, carried by the frame of tick 3). The gate stamps each stored unit list and `speed` record with the tick of the first frame at or after its own (`frame_driven_ui`).
- **Sounds asked after the last frame of a run that quits.** A run that ends by quitting has no `tail` row (`ui-dialogs`, through the exit menu's `Yes`: `docs/presentation-recordings.md`), so the requests it makes after its last frame (four at tick 61: the `music_stop` of the match's shutdown, then `MessageArrived`, `xplomed2` and `MessageArrived`) are counted nowhere in `scopes.txt`. They fall under the tail's rule below: the gate compares the stored sound log cut to the requests `scopes.txt` counts (`accounted_sounds`), the whole-game `--check` compares them, and a module whose `Frame` returns 1 at that `Yes` is not judged on them.
- **The tail's sound requests.** A run stops at its last tick, or with `after_end` at its last frame after the end, or quits, and draws no frame after it, so the requests made after its last frame (the `tail` row of `scopes.txt`) have no frame to come in: in a game the next frame plays them. The `sound` scope leaves out the tail's requests of both sides and does not compare the tail row, for every scenario by rule.
- **Scripted qbuild sounds.** The scenario script gives an `order ... qbuild`, and the recording holds no input for it, where a player's order comes through an input a module sees. Of such an order a module sees only a unit of the viewer's (`local_player`, 0 when unset), and a stockpile weapon's build (`MAKENUKE`, `MAKEANTI`) is no queue of units. The `sound` scope leaves out, by `reference/scenarios/<name>.txt` alone, as many `play ADDBUILD` lines stamped at the tick of such an order as there are such orders at that tick from the stored log, so a host line there is a difference. The qbuild of a viewer's unit is compared: `orders-factory`, `orders-air` and `units-transport` leave out nothing. A native proof (`--native`) leaves out no scripted qbuild request: the native run plays the scenario's script, so its host plays them all.
- **The harness's StopAll.** The stored `stop_all` at frame 2 is the harness's scenario start. In a run that starts in the menus (`frontend 1`: `frontend-skirmish`, `frontend-endgame`, `frontend-cc-mission`, `frontend-endmission`, `frontend-menu-settings`, `frontend-still-mouse`, `frontend-console-music`, `frontend-music-undo`, `frontend-music-orders`, `frontend-krogoth-glamour` and `frontend-side0-after-core`) frames 1 to 3 have no view, input or match event, as in a scenario run, but frame 2 carries no load events, and the game's own StopAll is at the match load. The `sound` scope leaves out the `stop_all` of tick 0 in frame 2 of such a run, and compares it in every other. A module tells the two kinds of run apart by `PresentationLoad.map` (`docs/presentation-interface.md`, section 2), empty only for a session that starts at the menus: `frontend-skirmish`, `frontend-endgame`, `frontend-cc-mission`, `frontend-endmission`, `frontend-menu-settings`, `frontend-still-mouse`, `frontend-console-music`, `frontend-music-undo`, `frontend-music-orders`, `frontend-krogoth-glamour` and `frontend-side0-after-core` are the stored recordings whose header map is empty, the other 167 of the 178 hold the map their match loads.
- **UI records after the last frame.** A run without `after_end` ends at the tick that ends the match and draws no frame after it, so the `view` record of that tick has no frame to carry it. The gate cuts the stored UI log to the records stamped at or before the last frame's tick (`frame_driven_ui`).
- **The `end` line of `commands.txt`**, which is not derivable from the recording: the gate decodes interface events only and never reads it.
- **A native `scopes.txt` with no `tail` line** (a run that ends at the quit dialog) is read as a tail of no sounds.
- **Sound stamps.** A native sound asked by a mouse selection is stamped one tick before the frame's tick, and a module's `Play` carries no tick, so the host stamps with the frame's tick. With `steps_per_frame` above 1 a frame covers several ticks, and the native run stamps a sound at the tick that asked it, which can be any tick of the frame (`view-steps`, frame 8: stored tick 13, frame tick 15). In the `sound` scope the gate accepts a sound line whose two stamps are the frame's tick or the tick before it, or whose host stamp is the tick of the first frame at or after its stored stamp (the rule `frame_driven_ui` applies to unit lists), or the tick of the first frame strictly after it (a line stored with the tick of a frame, `tick - steps` for a line that the next frame plays: `view-steps-pieces`, frame 16, stored 36, frame tick 39), and compares the stamp otherwise. With one tick a frame the strictly-after tick is the frame tick the first two clauses already accept, so no scenario of one step a frame changes. Because the `sh` digest of `scopes.txt` covers the stamps, the `sound` scope compares the `sc` count and the sound log lines and not `sh`, so a stamp one tick off does not fail a correct module.
- **A recording with no frames** is a difference in every scope: with no frame there is no tick to relate a log line to.
- **A missing stored UI or sound log** is a difference in its scope. A run in which no scenario is compared fails.
