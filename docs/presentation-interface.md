# The presentation interface

Presentation sits behind `interfaces/presentation.h` (version 1.0). It is the module that draws the battle view, runs the
in-game interface, the frontend and its dialogs, and plays the sound and the music. This page is the inventory the interface
was cut from: what the core calls, what the module may call, and which doc states each field. It does not describe how
3.1c draws; `docs/display-log.md`, `docs/sound-log.md`, `docs/ui-log.md`, `docs/commands.md` (section 8) and `docs/view.md`
do, and they are what a presentation is judged on.

## 1. The model

The architecture is the human's of 2026-11-26 (#1047): the engine core is native, and presentation is a WebAssembly module
that the core loads and calls. The host owns the rasteriser, the audio and the raw input.

- **One module.** `presentation` is one module, which the specs of the battle view, the in-game interface, the frontend and
  the sound fill in by section. If the work shows it must be several, the interface gets a second header by a decision of
  the human, not before.
- **No sim seam, no state writer.** The module reads the simulation only through the view (`PlayerView`, `docs/view.md`) and
  changes it only through the interface's commands. It calls no slot of another subsystem, and it has none of the loader's
  data words that give a sim module the state block (`docs/module-abi.md`, section 8.2).
- **Its state is its own.** What the module keeps between frames (the camera, the selection, the particles, the menus, the
  view random stream) lives in its own memory, outside the state block, and no trace row hashes it. A module that is loaded
  again with the same input produces the same frames: the view stream is drawn from `PresentationLoad.viewSeed` and from
  nothing else, and the module reads no clock (the frame time is `steps`).
- **A frame is a function** of the view at the end of the frame's last tick, the sim events and the raw input since the last
  frame, and the frame time in steps (`docs/display-log.md`, "Frames"). Its result is the display list, the sounds it asks
  for and the commands it sends, and nothing else.

## 2. What the core calls

`PresentationSeam` has three entries.

| Slot | Called | What it takes and gives |
| --- | --- | --- |
| `Load` | once, before the first frame of a session, outside the tick | a `PresentationLoad` (the view seed and the size of the display); returns 0 when ready |
| `Frame` | once for each frame the run draws | a `PresentationFrameInput`; returns 0 to go on, 1 when the module is done |
| `Shutdown` | once, after the last frame, outside the tick | nothing |

The input of a frame:

| Field | Meaning | Stated in |
| --- | --- | --- |
| `frame`, `tick`, `steps` | the frame's number, the tick counter when it is drawn, and the ticks run since the frame before | `docs/display-log.md`, "Frames" |
| `view` | the `PlayerView` at the end of the frame's last tick, read-only, valid while `Frame` runs | `docs/view.md` |
| `events` | the sim events of the ticks since the last frame, each with its tick; the last tick's are the view's messages | `docs/sim-events.md` |
| `inputs` | the raw input queued since the last frame, in order | `docs/ui-log.md`, "Scripted input" |

The raw input is the eight events of the UI log: `PRESENTATION_INPUT_KEY_DOWN`, `_KEY_UP`, `_CHAR`, `_MOUSE_MOVE`,
`_MOUSE_LEFT_DOWN`, `_MOUSE_LEFT_UP`, `_MOUSE_RIGHT_DOWN` and `_MOUSE_RIGHT_UP`. A window position is in the 640 by 480
window. The host's own pointer and key events never reach the module: the host turns what it gets into these.

The module saves nothing in a saved game and takes nothing back from one: the interface has no save or load slot. If a spec
finds a fact of presentation that a saved game holds and the view does not, that adds slots at a minor version.

## 3. What the module may call

The module imports, by group and name, the calls below and nothing else (no clock, no random source, no file or network
function, as `docs/module-abi.md`, section 9.1).

**`display`** (`DisplaySeam`): one call for each kind of item of the display list, named from the kind (`sprite_blend` is
`SpriteBlend`), in the order the module makes them, and the calls that frame them.

| Calls | What they give |
| --- | --- |
| `FrameBegin`, `FrameEnd` | the frame line of the list and the end of the frame |
| `Palette` | the 1024 bytes the frame line's palette hash is made of |
| `TargetCreate`, `TargetFree`, `Target`, `Clip` | the surfaces, the one items draw on, and its clip rectangle, which cuts the area of each item |
| `Picture` | a picture the module made, which no file holds (the `picture` lines of the list) |
| `Cursor` | the cursor line that closes the frame |
| one for each kind of the table of kinds of `docs/display-log.md`, `pixels` and `cargo` included | the item |

The item calls carry the fields of the kind's row in that table, in its order; an area follows from them and the clip, so
the module does not state one. A draw whose area would be empty may be made or left out. A model is a `DisplayModelItem`
with its pieces. Every kind of the table has a call, and every call of the group has a kind.

**`sound`** (`SoundSeam`): one call for each kind of `docs/sound-log.md`: `Play`, `Loop`, `PlayFile`, `Wav`, `WavLoop`,
`WavFile`, `StopAll` and `StopStream`. A call is a request, as the log records it: what the host's mixer makes of it is not
judged.

**`commands`** (`PresentationCommandSeam`): `Send` publishes one event of a `PresentationCommandKind`, the interface's
events of `docs/commands.md`, section 8, and the host refuses any other kind. A click on the ground with a selection sends
one `ORDERS_GROUP_COMMAND` for the whole group (#1048), never one event for each unit. The module runs while no tick does, so
the event is delivered at once, as that section's rule of delivery says.

**The view and the files.** The view is not an import: it is the `view` of the frame input. The module reads game data (the
pictures, the models, the fonts, the sounds, the menu layouts) through the files service (`interfaces/files.h`), and the
loaded definitions of units, weapons and features by the indices the view gives (`docs/view.md`, "Loaded data").

## 4. What the interface does not say

- **The match setup.** The commands of section 8 of `docs/commands.md` are the ones the interface sends during a battle.
  How the frontend starts a match (the setup of its players, its map and its options) is not a command of that table, and
  `reference/setup` holds only its result. The frontend's spec has to say how a match starts; this page leaves it open.
- **Mod-defined events and handlers** (ozgb/btm#22) and **video**, which no scenario plays.
- **The rasteriser.** What a display list becomes in pixels (`docs/frame-dump.md`) is the host's, and is judged on the frames.

## 5. What the gate decides

A presentation module is judged on its display lists, its sound log, its UI log and its commands (the gate of #1286): the
view and the input in, and those four out. The stored data is `reference/display`, `reference/displaylists`,
`reference/views`, `reference/frames`, `reference/sounds`, `reference/ui` and `reference/commands`, in the 14 scenarios each
has.
