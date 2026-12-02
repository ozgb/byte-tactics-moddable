# Presentation recordings

A presentation recording holds, for every frame a test-mode run draws, everything the frame is a function of: the inputs of a
presentation module (`docs/presentation-interface.md`, `PresentationFrameInput`) and nothing of its outputs. A module can be
driven from a recording frame by frame in place of the simulation, and what it draws, plays and sends is judged against the
stored logs of the same run. No display digest, display list, sound log, UI log or command of the run is in a recording.

Next to each recording the run writes the **scope digests**: for each frame, one digest of the display items of each scope
(battle, interface and frontend) and one of the sounds, so that a spec for one scope is judged on its own part of the frame.

A test-mode run writes `presentation.bin` and `scopes.txt` beside `trace.txt` when it is given the switch `-testrecord`
(`tools/playtest.py --testrecord`). `-testrecord` changes nothing a trace holds: a run with it and a run without it have the
same traces, display digests and logs. A run that plays commands back (`-testcommands`) or draws a stored display list
(`-testreplay`) writes neither file.

The reference stores both xz compressed (preset 9 extreme) in `reference/presentation/<scenario>/`, as
`presentation.bin.xz` and `scopes.txt.xz`, for every scenario with a stored display digest. The 104 scenarios take 69 MB packed (715 MB unpacked). `--check` compares each run's two
files byte for byte with the unpacked stored ones. The files are not in git: `reference/recordings.txt` names each by sha256, and `tools/recordings.py fetch` places them (`reference/README.md`, "Presentation recordings").

## presentation.bin

All numbers are little-endian. A file is a header and the frame records up to the end of the file.

| Offset | Size | Content |
| --- | --- | --- |
| 0 | 4 | The bytes `BTPR` |
| 4 | 2 | Version, 2 |
| 6 | 2 | Reserved, 0 |
| 8 | 4 | The seed of the view random stream: the scenario's `view_seed` (the `PresentationLoad` field `viewSeed`) |
| 12 | 2 | The display's width in pixels, 640 |
| 14 | 2 | The display's height in pixels, 480 |
| 16 | 4 | The seed of the C runtime's load stream: the scenario's `crt_seed` (`PresentationLoad.crtSeed`) |
| 20 | 4 | `fromSave`: 1 when the match was loaded from a saved game, else 0 |
| 24 | 4 | `cameraX`, a 32-bit signed integer: the saved game's camera scroll x in pixels, 0 unless `fromSave` is 1 |
| 28 | 4 | `cameraZ`, a 32-bit signed integer: the saved game's camera scroll z in pixels, 0 unless `fromSave` is 1 |
| 32 | 256 | The map's name, null padded (`PresentationLoad.map`) |
| 288 | 4 | `interfaceType`: the interface type the session starts with (`PresentationLoad.interfaceType`), written when the first frame record is written |
| 292 | 4 | `pageBitCount`: the entries of the page bits list in use (`PresentationLoad.pageBitCount`), 0 unless `fromSave` is 1 |
| 296 | 20004 | 5001 entries of a 16-bit unit index (`ViewUnit.id`) and a 16-bit page bits value (`PresentationPageBits`), the first `pageBitCount` used and the rest zero |

The header is 20300 bytes, and the frame records follow it. The seeds and the display size are written when the file is opened.
`fromSave`, the camera, the map and the page bits are written when the match has loaded, and a run that starts at the menus leaves them 0 and
empty. For a `load` scenario the map is the saved game's, and the camera is the saved game's scroll.

A **frame record** follows for each frame the run draws, in order, the first with frame number 1:

| Offset | Size | Content |
| --- | --- | --- |
| 0 | 1 | The byte `F` |
| 1 | 1 | `matchEvent`: a `PresentationMatchEvent` (0 none, 1 loaded; 2 ended is never written, see below) |
| 2 | 1 | View mode: 0 no view, 1 whole, 2 delta, 3 same |
| 3 | 1 | Reserved, 0 |
| 4 | 4 | `frame`, the frame's number, the one of the display log |
| 8 | 4 | `tick`, the tick counter when the frame is drawn |
| 12 | 4 | `steps`, the game ticks run since the frame before |
| 16 | 4 | The number of input events, `n` |
| 20 | 4 | The number of sim events, `m` |
| 24 | 12 n | The input events, in the order they were queued: `kind`, `a`, `b`, each a 32-bit signed integer (`PresentationInputEvent`) |
| 24 + 12 n | 32 m | The sim events, in the order the ticks ran: the tick as a 32-bit signed integer, then the 28 bytes of the event as a `ViewMessage` record (`docs/view.md`, "The recorded view") |
| then | | The view, by the mode (below) |

**The view.** The view of a frame is the serialisation S of the `PlayerView` at the end of the frame's last tick
(`docs/view.md`, "The recorded view"). Its mode says how the record holds it:

- 0, no view: no tick has run yet, so the frame is a loading screen or a menu of the frontend. Nothing follows.
- 1, whole: a 32-bit size, then that many bytes of S.
- 2, delta: a 32-bit size `s` (the length of this frame's S), a 32-bit run count `r`, then `r` runs. The frame's S is the
  previous frame's S cut or extended with zero bytes to `s` bytes, with each run written over it. A run is a 32-bit offset, a
  32-bit length and that many bytes; the runs are in ascending order, do not overlap and lie inside `s` bytes.
- 3, same: nothing follows, and the view is the previous frame's.

The first frame with a view holds it whole, and every later frame holds a delta or the same. Once a view exists, every later
frame has one, because a run draws one match. A frame drawn between two ticks (`steps` 0) holds the view of the frame before
it, in mode 3.

**matchEvent.** A frame has `matchEvent` 1 (`PRESENTATION_MATCH_LOADED`) when it is the first with a view: the first frame
after the match's first tick, not the last frame of tick 0, since the view of tick 0 is not written (the frames before it draw
the loading screen). A run ends at the tick that ends the match and draws no frame after it, so no frame has
`PRESENTATION_MATCH_ENDED`.

**The sim events** of a frame are the messages of the view (`messages`) of every tick run since the frame before, each with
the tick that raised it. A frame with no tick has none. The last tick's messages are also in the frame's view.

**The input events** of a frame are the scripted input the run queued since the frame before (`docs/ui-log.md`, "Scripted
input"), in the order it was queued, which the frame handles: the events of `input <tick>` lines come with the first frame
drawn after that tick's simulation, and the events of `input <tick>.<frame>` lines with the frame after that frame. `kind` is
a `PresentationInputKind`; `a` is the key code, the character or the window x, and `b` the window y (0 for a key or a
character). A key event of the Alt key is a key event like the others. Kind 9 (`PRESENTATION_INPUT_INTERFACE_TYPE`) is a host event, not raw input: a scenario's `+iface` console line set the interface type to `a` (0 left click, 1 right click), and it is delivered in the frame that follows the tick; `b` is 0.

## scopes.txt

The first line is `bt-presentation-scopes 1`. One line follows for each frame, in order, with the frame's number and tick as
in `display.txt`, then the digest of each scope, then the sounds:

    <number> <tick> <bc> <bo> <bs> <ic> <io> <is> <fc> <fo> <fs> <sc> <sh>

| Fields | Meaning |
| --- | --- |
| `bc bo bs` | The `battle` scope: the number of its items, and the `ordered` and `set` digests of them. |
| `ic io is` | The same for `interface`. |
| `fc fo fs` | The same for `frontend`. |
| `sc sh` | The number of sound requests asked since the frame before, and `HB` of their lines of the sound log (`docs/sound-log.md`), each with its line feed, in the order they were asked. |

The digests are those of the display log (`docs/display-log.md`, "The digest"), taken over the lines of the scope's items
alone: `ordered` is `HB` of them in the order the presentation drew them, and `set` is `HB` of their `<layer> <item>` lines
sorted bytewise. The layer of an item is the one it has in the whole frame, so a scope's digest depends on the items of the
other scopes that it overlaps. A scope with no item in a frame has the count 0 and the digest of no bytes,
`cbf29ce484222325`, for both.

**The rule.** Every item of a frame is in exactly one scope; the writer stops the run when one is in none.

- A frame with no view (view mode 0) is a frame of the frontend: all its items are `frontend`.
- A frame with a view splits its items by the clip rectangle of the item's target when the item is drawn. An item on the
  target `screen` whose clip rectangle lies inside the battle view, `128 32 640 448` (the left and top edges included, the
  right and bottom edges not), is `battle`. Every other item is `interface`: the panels, the minimap, the menus and dialogs
  drawn over the battle, and every item on another target.

The frame line (the palette) and the cursor line belong to the scope that owns the frame's chrome: `interface` in a frame with
a view and `frontend` in a frame with none. They are hashed into that scope's `ordered` and `set` digests (the frame line
first, the cursor line last), so `battle` has only items.

The last line is `tail <sc> <sh>`: the sounds asked after the last frame was drawn, in the form of `sc` and `sh`.

The sounds of a scenario are the sum of the `sc` counts and the tail's; `sh` digests only the lines of one frame, so the
whole log is judged by `reference/sounds` and the frames' own digests by this file.

## A load

A load of a match resets the recorder and the scope rule's match flag: the frames after it have no view (mode 0, frontend
scope) until the first tick, and the first view after it is whole and has `matchEvent` 1. A run holds one match, so no
stored recording has a second.

## What a run with a recording does

A host given a recording reads the frames in order and ends when the records end. The view of a frame is rebuilt by
`tools/presentationrec.py`, which also reads the header and the frames and checks a recording's views against the stored views
of a scenario's `frames` ticks (`reference/views/`).

The judging of a module against these recordings is in `docs/presentation-gate.md`.
