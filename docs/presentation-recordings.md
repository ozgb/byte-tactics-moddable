# Presentation recordings

A presentation recording holds, for every frame a test-mode run draws, everything the frame is a function of: the inputs of a
presentation module (`docs/presentation-interface.md`, `PresentationFrameInput`) and nothing of its outputs. A module can be
driven from a recording frame by frame in place of the simulation, and what it draws, plays and sends is judged against the
stored logs of the same run. No display digest, display list, sound log, UI log or command of the run is in a recording.

Next to each recording the run writes the **scope digests**: for each frame, one digest of the display items of each scope
(battle, interface and frontend) and one of the sounds, so that a spec for one scope is judged on its own part of the frame.

A test-mode run writes `presentation.bin` and `scopes.txt` beside `trace.txt` when it is given the switch `-testrecord`
(`--testrecord` of this repository's play-test, which is not part of the kit). With `-testdisplay all` the modern build also writes `itemscopes.txt`, which only the
native proof reads and nothing stores (`docs/presentation-gate.md`, "How it works"). `-testrecord` changes nothing a trace holds: a run with it and a run without it have the
same traces, display digests and logs. A run that plays commands back (`-testcommands`) or draws a stored display list
(`-testreplay`) writes neither file.

The reference stores both xz compressed (preset 9 extreme) in `reference/presentation/<scenario>/`, as
`presentation.bin.xz` and `scopes.txt.xz`, for every scenario with a stored display digest. The 170 scenarios take 134 MiB packed (1,993 MiB unpacked). `--check` compares each run's two
files byte for byte with the unpacked stored ones. The files are not in git: `reference/recordings.txt` names each by sha256 and by the release that holds it (one release for the files each regeneration changed), and `tools/recordings.py fetch` places them (`reference/README.md`, "Presentation recordings"). `tools/recordings.py push` uploads a new release through the bwai sandbox's `gh-release` on a host that has it, and with `gh`, only ever adding, on a host that does not.

## presentation.bin

All numbers are little-endian. A file is a header and the frame records up to the end of the file.

| Offset | Size | Content |
| --- | --- | --- |
| 0 | 4 | The bytes `BTPR` |
| 4 | 2 | Version, 4 |
| 6 | 1 | `difficulty`: the match's difficulty, 0, 1 or 2 (`PresentationLoad.difficulty`): the setup's `difficulty` value, or the saved game's for a `load` scenario; 0 for a run that starts at the menus |
| 7 | 1 | `side`: the viewed player's side, 0 to 4, its position in the game's side data (`PresentationLoad.side`): the viewed player's side for a run that starts in a match, a `load` scenario included; 0 for a run that starts at the menus |
| 8 | 4 | The seed of the view random stream: the scenario's `view_seed` (the `PresentationLoad` field `viewSeed`) |
| 12 | 2 | The display's width in pixels: 640, or the width of the scenario's `screen` line (`docs/scenario-format.md`, section 3.7) |
| 14 | 2 | The display's height in pixels: 480, or the height of the scenario's `screen` line |
| 16 | 4 | The seed of the C runtime's load stream: the scenario's `crt_seed` (`PresentationLoad.crtSeed`) |
| 20 | 4 | `fromSave`: 1 when the match was loaded from a saved game, else 0 |
| 24 | 4 | `cameraX`, a 32-bit signed integer: the saved game's camera scroll x in pixels, 0 unless `fromSave` is 1 |
| 28 | 4 | `cameraZ`, a 32-bit signed integer: the saved game's camera scroll z in pixels, 0 unless `fromSave` is 1 |
| 32 | 256 | The map's name, null padded (`PresentationLoad.map`) |
| 288 | 1 | `interfaceType`: the interface type the session starts with (`PresentationLoad.interfaceType`), written when the first frame record is written |
| 289 | 1 | `debugKeys`: 1 when debug keys are allowed at load (`PresentationLoad.debugKeys`): the scenario's `debug_keys 1`, otherwise bit 0x2 of `uiOptionFlags` as the registry set it; written when the first frame record is written. |
| 290 | 2 | Reserved, 0 |
| 292 | 4 | `pageBitCount`: the entries of the page bits list in use (`PresentationLoad.pageBitCount`), 0 unless `fromSave` is 1 |
| 296 | 20004 | 5001 entries of a 16-bit unit index (`ViewUnit.id`) and a 16-bit page bits value (`PresentationPageBits`), the first `pageBitCount` used and the rest zero |

The header is 20300 bytes, and the frame records follow it. The seeds and the display size are written when the file is opened.
`difficulty`, `side`, `fromSave`, the camera, the map and the page bits are written when the match has loaded, and a run that starts at the menus leaves them 0 and
empty. For a `load` scenario the map is the saved game's, and the camera is the saved game's scroll.

A **frame record** follows for each frame the run draws, in order, the first with frame number 1:

| Offset | Size | Content |
| --- | --- | --- |
| 0 | 1 | The byte `F` |
| 1 | 1 | `matchEvent`: a `PresentationMatchEvent` (0 none, 1 loaded, 2 ended; see below) |
| 2 | 1 | View mode: 0 no view, 1 whole, 2 delta, 3 same |
| 3 | 1 | Reserved, 0 |
| 4 | 4 | `frame`, the frame's number, the one of the display log |
| 8 | 4 | `tick`, the tick counter when the frame is drawn |
| 12 | 4 | `steps`, the game ticks run since the frame before |
| 16 | 4 | The number of input events, `n` |
| 20 | 4 | The number of sim events, `m` |
| 24 | 4 | The number of radar snapshots, `k` |
| 28 | 4 | The number of poses, `p` |
| 32 | 12 n | The input events, in the order they were queued: `kind`, `a`, `b`, each a 32-bit signed integer (`PresentationInputEvent`) |
| 32 + 12 n | 32 m | The sim events, in the order the ticks raised them: the tick as a 32-bit signed integer, then the 28 bytes of the event as a `ViewMessage` record (`docs/view.md`, "The recorded view") |
| 32 + 12 n + 32 m | | The `k` radar snapshots, in the order of their events (below) |
| then | 16 p | The `p` poses, in tick order and then unit order (below) |
| then | | The view, by the mode (below) |

A frame record holds no frame time (`PresentationFrameInput.frameTime`, presentation 1.15): a test-mode run's is 0 in every frame, so a reader that hosts a recording passes 0, the field is absent from the format and every stored recording stays at version 4, with no re-recording.

A **radar snapshot** is a 12-byte head and the snapshot's bytes, with no padding between snapshots:

| Offset | Size | Content |
| --- | --- | --- |
| 0 | 4 | The tick of its event, a 32-bit signed integer |
| 4 | 2 | The kind of its event: 34 (`SIM_EVENT_RADAR_UNITS`) or 35 (`SIM_EVENT_RADAR_MAPPED`) |
| 6 | 2 | Reserved, 0 |
| 8 | 4 | The number of bytes of the snapshot, `s` |
| 12 | s | The snapshot: the record `docs/sim-events.md` gives for the kind (a units snapshot is its 8-byte head, its 48-byte unit records and its 12-byte projectile records; a mapped snapshot is its 12-byte head and one byte for each cell) |

A **pose** is 16 bytes, a `PresentationPose`:

| Offset | Size | Content |
| --- | --- | --- |
| 0 | 4 | The tick, a 32-bit signed integer |
| 4 | 4 | The unit's index in the unit table |
| 8 | 2 | The bank the unit's model was left posed at, a 16-bit angle |
| 10 | 2 | The heading it was left posed at |
| 12 | 2 | The pitch it was left posed at |
| 14 | 2 | 1 when the tick dropped the model's kept picture, otherwise 0 |

**The poses** are what the ticks did to the models' kept pose. The simulation poses a unit's model inside a tick: the
sweet-spot query that aims a shot at it (`GetSweetSpot`), a piece blown off it, and a script that emits an effect
from the unit. The draw of a `model` or `cargo` item compares the turn the model was last posed at with the unit's turn,
and poses the model at the unit's turn when they differ by 8 or more about an axis (the difference of the two 16-bit
angles taken as signed). It then drops the model's kept picture too, so that the picture is made anew, only when the
model's root piece has the cached bit (`VIEW_PIECE_CACHED`, `docs/view.md`, "Pieces"): without that bit on the root piece
the turn alone neither drops the picture nor has it made anew. So on a model with it, a pose in the tick decides whether
the next frame draws the model anew (`n`) or from its kept picture (`k`). For each tick and each
unit whose model the tick left posed at another turn than the frame before left it, or whose kept picture the tick
dropped, the frame has one pose: the turn at the end of the tick and whether the picture was dropped. A model the tick
made has no turn before it, so a pose of it is one at another turn than 0. In `ui-dialogs` frames 73 to 92 the
commander's letters alternate between `n` and `k` with `dropped`, and its turn equals the pose's, while the view's
turns alone would give `n` in every frame.

A reader refuses a file whose version is not 4. Version 1 had the 16-byte header and no frame sections after the events;
version 2 had this header and the frame of version 1; version 3 had the frame above, whose radar snapshots and poses
neither older version has, and this header with `interfaceType` as 4 bytes at 288 and no `debugKeys`; version 4 has this
header and the frame above. `tools/presentationrec.py` and `tools/presentationgate.py` stop with `version <n>, not 4`,
and the host's reader with `the version is not 4`.

**The view.** The view of a frame is the serialisation S of the `PlayerView` at the end of the frame's last tick
(`docs/view.md`, "The recorded view"). Its mode says how the record holds it:

- 0, no view: no tick has run yet, so the frame is a loading screen or a menu of the frontend. Nothing follows.
- 1, whole: a 32-bit size, then that many bytes of S.
- 2, delta: a 32-bit size `s` (the length of this frame's S), a 32-bit run count `r`, then `r` runs. The frame's S is the
  previous frame's S cut or extended with zero bytes to `s` bytes, with each run written over it. A run is a 32-bit offset, a
  32-bit length and that many bytes; the runs are in ascending order, do not overlap and lie inside `s` bytes.
- 3, same: nothing follows, and the view is the previous frame's.

The first frame with a view holds it whole, and every later frame holds a delta or the same. Once a view exists, every later
frame has one until the match ends, because a run draws one match: the frames after the one with `matchEvent` 2 (below) have
none. A frame drawn between two ticks (`steps` 0) holds the view of the frame before it, in mode 3.

**matchEvent.** A frame has `matchEvent` 1 (`PRESENTATION_MATCH_LOADED`) when it is the first with a view: the first frame
after the match's first tick, not the last frame of tick 0, since the view of tick 0 is not written (the frames before it draw
the loading screen). A frame has `matchEvent` 2 (`PRESENTATION_MATCH_ENDED`) when its tick ended the match: the frame the tick
that ends the match draws, which still holds that tick's view. Only a run with `after_end` (`docs/scenario-format.md`,
section 2) draws it; the others end at that tick and draw no frame after it. The frames after it are the fade, the end-of-game
statistics and the menus: no view (mode 0, so `frontend` scope), no tick (`steps` 0) and the tick that ended the match. The
first of them in game types 1 and 2 holds the events of the removal of the match's units ("The removal's events",
below).
`frontend-endgame`, `frontend-endmission`, `endgame-army`, `view-victory` and `view-defeat` are the stored recordings that have one.

**The sim events** of a frame are the sim events of every tick run since the frame before that reach the viewer, each with
its tick, in the order the ticks raised them. They are every kind of `docs/sim-events.md`: the particles, smoke, shake and
radar kinds, the interface kinds and the kinds of the view's messages. A kind that carries a player or a unit is kept only
when it reaches the viewer, by the rule of `docs/view.md`, "Messages"; the others are all kept. So the events of a kind of
that table are the view's `messages`, and the last tick's are also in the frame's view. An event of more than six
arguments takes two records, as in `messages`: the second has flag bit 15 set and carries arguments 6 to 11. A frame with no
tick has none, except the load's frame and the first frame after the end of the match (below).

**Events raised between two frames.** An event raised outside a tick once the tick counter is above 0 (the event log's phase
`outside`, `docs/events-log.md`: the interface handling input, and in a loaded game what runs after the saved count is
restored and before the first tick) comes with the first frame drawn after the next tick, ahead of that tick's events, kept by
the same rule, and with the tick counter when it was raised: the frame's `tick` minus its `steps`, the tick before the frame's
first. That tick marks it: an event of the frame's ticks has one of them. In `ui-keys` frame 96 (tick 93) holds a speech event
of tick 92, in `ui-build-menu` frame 66 (tick 63) three events of tick 62, and in `load-midgame` and `load-targets` the first
frame with a view (tick 901 and 151) holds those of tick 900 and 150, a radar snapshot among them, whose head has the same
tick. A speech line raised so is queued before the frame's speech step, which draws from the view stream, so a module that
took it for an event of the frame's tick would draw in another order (`docs/presentation-interface.md`, "Events raised
between two frames").

**The load's events.** The events raised while the tick counter is 0 (the match load's, and any raised after the load and
before the first tick) are each in the first frame the run draws after the event is raised, with the tick 0, kept by the
same rule as the others but judged when they are raised. That is the frame whose display list holds what the load drew of
them: the radar pictures of the load's snapshots are `pixels` items of it. In every stored scenario that begins in a match it
is frame 2, the first frame after the load, which has no view (mode 0, `matchEvent` 0); frame 1 is drawn before the load,
and the first frame with a view (`matchEvent` 1) comes later. Those of a kind of the view's messages are also in the view
of tick 1, the first view written. A load of a saved game raises its radar snapshots while the tick counter is still 0,
before the saved count is restored, so they too have tick 0 and come with frame 2 (`load-midgame`, `load-targets`); the
view they precede is that of the saved tick plus 1.

A radar event (`SIM_EVENT_RADAR_UNITS`, `SIM_EVENT_RADAR_MAPPED`) has in argument 0, in place of the arena offset, the index
from 0 of its snapshot among the frame's radar snapshots; its other arguments are 0. Every radar event is kept,
since the logic takes its snapshot for the viewed player.

**The removal's events.** The events of the tick that ends the match are in the frame that tick draws, the one with
`matchEvent` 2: `frontend-endgame` frame 305 holds 7. A run without `after_end` draws no frame after that tick, so there
they are in no frame. After the frame with `matchEvent` 2, the game removes every unit of the match,
and the events that removal raises are in the first frame drawn after it (`steps` 0, no view), with the tick that ended the
match, kept by the same rule as the others but judged when they are raised, as the load's are. In game types 1 and 2 that
is the frame after the one with `matchEvent` 2; in game type 3 the game first waits until it has sent its pending view
state and runs one more pass of its main loop, so it can be a later one (no scenario with `after_end` is of game type 3).
An event raised after the tick that ends the match and before its frame is drawn is in that frame, after the tick's
events, with the same tick; no stored recording has one. `frontend-endgame` frame 306 holds 3 (the
removal of a speech line, the viewer's forces destroyed and the return to the game's layout). In `endgame-army` the winner
has four Peewees besides its commander, and with commander death on (`commander_death` 1) the removal of the commander
kills them, so each explodes as it is removed: frame 34 holds 87 events, their sounds, shake and smoke among them, ahead
of the announcements.

**The input events** of a frame are the scripted input the run queued since the frame before (`docs/ui-log.md`, "Scripted
input"), in the order it was queued, which the frame handles: the events of `input <tick>` lines come with the first frame
drawn after that tick's simulation, and the events of `input <tick>.<frame>` lines with the frame after that frame. `kind` is
a `PresentationInputKind`; `a` is the key code, the character or the window x, and `b` the window y (0 for a key or a
character). A key event of the Alt key is a key event like the others. Kind 9 (`PRESENTATION_INPUT_INTERFACE_TYPE`) is a host event, not raw input: a scenario's `+iface` console line set the interface type to `a` (0 left click, 1 right click), and it is delivered in the frame that follows the tick; `b` is 0. Every stored scenario's `+iface` line runs at tick 1, so its event comes after the loading frame that carries the load's events, with the first frame drawn after tick 1. Kind 10 (`PRESENTATION_INPUT_DEBUG_KEYS`) is a host event too: a scenario's `console` line changed bit 0x2 of `uiOptionFlags`, which allows debug keys, to `a` (1 set, 0 clear; the `now` cheat of `docs/commands.md`, section 3), delivered as kind 9 is; `b` is 0. Kind 12 (`PRESENTATION_INPUT_TRACK_END`) is a host event too: the host's music track ended (`a` is its number) or the host has faded the music out (`a` 0). A recording holds the fades' ends only, since the host plays no track in a test-mode run: the gate's host's end of each `music_category` line with `fade` 1, on its frame clock, the last input of its frame (`docs/presentation-gate.md`, "The music's fades"); `b` is 0. Kinds 13, 14 and 15 (`PRESENTATION_INPUT_MUSIC_MODE`, `_MUSIC_PLAY` and `_MUSIC_STOP`, since 1.20) are host events of a scenario's `musicmode`, `cdplay` and `cdstop` console lines, delivered as kind 9 is, `a` the line's value (0 for `cdstop`) and `b` 0. The 35 stored scenarios that type the cheat code do it at tick 1.

## scopes.txt

The first line is `bt-presentation-scopes 1`. One line follows for each frame, in order, with the frame's number and tick as
in `display.txt`, then the digest of each scope, then the sounds:

    <number> <tick> <bc> <bo> <bs> <ic> <io> <is> <fc> <fo> <fs> <sc> <sh>

| Fields | Meaning |
| --- | --- |
| `bc bo bs` | The `battle` scope: the number of its items, and the `ordered` and `set` digests of them. |
| `ic io is` | The same for `interface`. |
| `fc fo fs` | The same for `frontend`. |
| `sc sh` | The number of sound requests asked since the frame before, and `sh`: the 64-bit FNV-1a hash, taken one byte at a time (offset `cbf29ce484222325`, prime `100000001b3`), of their lines of the sound log (`docs/sound-log.md`), each with its line feed, in the order they were asked. It is not `HB`, which takes eight bytes at a time: the recorder keeps a hash of its own for the sounds. A frame with no request has the offset, `cbf29ce484222325`, which is also `HB` of no bytes. A stored `sh` and the `tail`'s are reproduced by that rule from the stored sound log of `reference/sounds/` and the frame's `sc`. |

The digests are those of the display log (`docs/display-log.md`, "The digest"), taken over the lines of the scope's items,
and for the scope that owns the frame's chrome its frame and cursor lines too (below): `ordered` is `HB` of them in the
order the presentation drew them, and `set` is `HB` of their `<layer> <item>` lines sorted bytewise. The count is of the
items alone. The layer of an item is the one it has in the whole frame, so a scope's digest depends on the items of the
other scopes that it overlaps. A scope with no item in a frame has the count 0. Its digests are those of no bytes,
`cbf29ce484222325`, only when it does not own the chrome: the scope that does, `interface` in a frame with a view and
`frontend` in a frame with none, has with no item the digests of its frame and cursor lines (`view-overlays` frames 214 to
218 for `interface`, `view-victory` frames 34 to 36 for `frontend`).

**The rule.** Every item of a frame is in exactly one scope; the writer stops the run when one is in none.

- A frame with no view (view mode 0) is a frame of the frontend: all its items are `frontend`.
- A frame with a view splits its items by the clip rectangle of the item's target when the item is drawn. An item on the
  target `screen` whose clip rectangle lies inside the battle view, `128 32 640 448` at 640x480 and `128 32 <width> <height - 32>` at a display of another size
  (the left and top edges included, the right and bottom edges not), is `battle`. Every other item is `interface`: the panels, the minimap, the menus and dialogs
  drawn over the battle, and every item on another target.

The frame line (the palette) and the cursor line belong to the scope that owns the frame's chrome: `interface` in a frame with
a view and `frontend` in a frame with none. They are hashed into that scope's `ordered` and `set` digests (the frame line
first, the cursor line last), so `battle` has only items.

The last line is `tail <sc> <sh>`: the sounds asked after the last frame was drawn, in the form of `sc` and `sh`.
A run that ends by quitting (`ui-dialogs`, through the exit menu's `Yes` in its last frame) has no `tail` line: the game
leaves before the recorder closes. The sound requests it makes after its last frame (`ui-dialogs`: `music_stop`,
`MessageArrived`, `xplomed2`, `MessageArrived`) fall under the tail's rule: the presentation gate leaves them out (`docs/presentation-gate.md`,
"The tail's sound requests"), the whole-game `--check` compares them in the stored sound log, and a module whose `Frame`
returns 1 there is not judged on them.

The sounds of a scenario are the sum of the `sc` counts and the tail's; `sh` digests only the lines of one frame, so the
whole log is judged by `reference/sounds` and the frames' own digests by this file.

## A load

A load of a match resets the recorder and the scope rule's match flag: the frames after it have no view (mode 0, frontend
scope) until the first tick, and the first view after it is whole and has `matchEvent` 1. The end of a match clears the scope
rule's match flag after its frame. A run holds one match, so no stored recording has a second.

## What a run with a recording does

A host given a recording reads the frames in order and ends when the records end. The view of a frame is rebuilt by
`tools/presentationrec.py`, which also reads the header and the frames and checks a recording's views against the stored views
of a scenario's `frames` ticks (`reference/views/`).

The judging of a module against these recordings is in `docs/presentation-gate.md`.
