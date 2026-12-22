# The presentation interface

Presentation sits behind `interfaces/presentation.h` (version 1.20). It is the module that draws the battle view, runs the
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
  nothing else (the explosions' shadow pictures are drawn from `PresentationLoad.crtSeed`), and the module reads no clock (the frame time is `frameTime`, the ticks run are `steps`).
- **A frame is a function** of the view at the end of the frame's last tick, the sim events and the raw input since the last
  frame, and the frame time, `frameTime` (section 2), with the steps (`docs/display-log.md`, "Frames"). Its result is the display list, the sounds it asks
  for, the commands it sends and the interface calls it makes (the UI log's records, a pause request, a console line), and
  nothing else.

## 2. What the core calls

`PresentationEntries` has three entries.

| Slot | Called | What it takes and gives |
| --- | --- | --- |
| `Load` | once, before the first frame of a session, outside the tick | a `PresentationLoad` (the view seed, the size of the display, the load stream's seed, whether a saved game starts the match with its camera, and the map's name); returns 0 when ready |
| `Frame` | once for each frame the run draws | a `PresentationFrameInput`; returns 0 to go on, 1 when the module is done |
| `Shutdown` | once, after the last frame, outside the tick | nothing |

`PresentationLoad` holds `viewSeed`, `width`, `height` and, since 1.2 (`difficulty` since 1.4, `side` since 1.6, `debugKeys` since 1.12):

| Field | Meaning |
| --- | --- |
| `crtSeed` | The seed of the C runtime's load stream, the scenario's `crt_seed`, from which the explosions' shadow pictures are drawn. |
| `fromSave` | 1 when the session starts in a match loaded from a saved game, which gives `cameraX` and `cameraZ`; otherwise 0. |
| `cameraX`, `cameraZ` | The camera scroll in pixels of the map that the saved game holds; 0 when `fromSave` is 0. |
| `map` | The map's name (`PRESENTATION_MAP_NAME`, 256 bytes), as the scenario's `map` key spells it (in a session that starts from a saved game, as the save holds it) and the terrain item names it, the bytes after it zero; empty for a session that starts at the menus. It is how a module tells the menus from a scenario from `Load` on: none of frames 1 to 3 has a view, input, steps or a match event in either kind of session, and only a session that starts in a match gets the load's events, in frame 2 ("The load's frame", below). What 3.1c knows is whether the session starts in a match the host set up (a test-mode scenario without `frontend 1`, or a saved game) or at the main menu (a player's game, or a scenario with `frontend 1`). A match the menus start later leaves it empty. |
| `interfaceType` | The interface type the session starts with, the game's setting: 0 left click, 1 right click. The options dialog's own writes are the module's state, and the view does not hold the type. |
| `pageBitCount`, `pageBits` | The build menu's page bits of a loaded saved game: `pageBitCount` entries of `PresentationPageBits` (`unit` is `ViewUnit.id`, `bits` the unit's page bits, bits 22 to 25 of its flags, shifted down to bit 0), every live unit of the saved game in unit order, filled once at load; 0 entries when the session does not start from a save. The view clears these bits from `ViewUnit.flags`, and the module derives page 1 for a unit whose type has more than one page from loaded data. |
| `difficulty` | The match's difficulty, since 1.4: 0, 1 or 2, the setting of the scenario's setup or of the saved game; 0 for a session that starts at the menus. A mission's features are placed from the schema its file offers for it (game type 1: Easy, Medium and Hard order different lists of types), and the view does not hold the difficulty. |
| `side` | The viewed player's side, since 1.6: its position in the game's side data (0 to 4, the order that `PresentationPlayer.side` names are looked up in), for a match that starts the session, whether from a scenario's setup or from a saved game. It decides the side's layout layer of the in-game interface (frame 2) and the side's light bars (frame 3), which no input of frames 1 to 3 otherwise carries (the view is null until frame 4). 0 for a session that starts at the menus: there the module knows the side from its own `StartMatch` record, and the field is not read. |
| `debugKeys` | Since 1.12: 1 when debug keys are allowed at load, bit 0x2 of `uiOptionFlags` (`docs/view.md`, "What is not sim"): 1 for a scenario with `debug_keys 1`, otherwise the registry's value, which is 0 in every stored run. It decides whether F11 turns on debug mode, what the `\` key does, and how the `~` key is taken (`docs/commands.md`, section 8). A change from outside the module later comes as `PRESENTATION_INPUT_DEBUG_KEYS`. |

The input of a frame:

| Field | Meaning | Stated in |
| --- | --- | --- |
| `frame`, `tick`, `steps` | the frame's number, the tick counter when it is drawn, and the ticks run since the frame before | `docs/display-log.md`, "Frames" |
| `view` | the `PlayerView` at the end of the frame's last tick, read-only, valid while `Frame` runs; null while no match is loaded | `docs/view.md` |
| `events` | the sim events raised since the last frame that reach the viewer, every kind, each with the tick counter when it was raised: one of the frame's ticks, or `tick - steps` for one raised between two frames; the match load's have tick 0 and come with the first frame after the load | `docs/sim-events.md`, `docs/presentation-recordings.md` |
| `radar` | the snapshots of the radar events among `events`, in their order; a radar event's argument 0 is its snapshot's index here | `docs/sim-events.md`, `SIM_EVENT_RADAR_UNITS` and `SIM_EVENT_RADAR_MAPPED` |
| `poses` | the turn each tick left a unit's model posed at, and whether it dropped the kept picture | `docs/presentation-recordings.md`, "The poses" |
| `inputs` | the raw input queued since the last frame, in order | `docs/ui-log.md`, "Scripted input" |
| `matchEvent` | what became of the match, whoever started it: `PRESENTATION_MATCH_NONE`, `_LOADED` or `_ENDED` | section 4, "The match" |
| `frameTime` | since 1.15: the frame time, the clock units (1/30 s) since the frame before. It is 0 in every test-mode frame, the stored recordings' included (3.1c's frame time is 0 there), and a live host passes the clock units since its last `Frame` call: 1 at 30 Hz. At the session's first `Frame` call, which has no call before it, a live host passes 0. At each later call it passes the change in its clock's reading since its last `Frame` call, the reading counted in whole thirtieths of a second, so the part of a unit that a short frame leaves is carried into a later frame's count and never dropped: at 60 Hz the frames pass 0 and 1 by turns, 30 units a second. 3.1c's own frame time is the same change in its clock's reading, so it carries the parts too. The module scrolls the camera on arrow and edge input by `min(scrollSpeed * frameTime, 128)` pixels a pass, so a test-mode run shows no scroll and a live pass at 30 Hz scrolls `scrollSpeed` pixels. The host's rule has no exception, and the module applies two to its scroll (section 4, "`interface`"): it scrolls by 0 at the first frame of each match's battle, so the frame time that ran up before it, the load's included, moves no camera, and by 0 at the frame after each screenshot it takes, so the screenshot's time moves none either. Its music clock, which from the session's first frame with time adds each frame's `frameTime` to its reading (section 4, "`music`", "The battle's mood"), still counts the frame time of both frames. It is not `steps`, the game ticks run. | `docs/ui-log.md`, "The scroll snapshot" |

**The events.** `events` holds every kind of sim event that reaches the picture or the sound: the particles, smoke and
shake, the radar kinds, the interface kinds and the kinds of the view's messages (`docs/view.md`, "Messages"), with the
kinds that carry a player or a unit kept only when they reach the viewer. The view's `messages` are the events of the
frame's last tick of the kinds that table lists; in a frame of one tick, also those raised between the two frames.

**Events raised between two frames.** The interface raises sim events outside a tick, while it handles input (the event
log's phase `outside`, `docs/events-log.md`). Such an event comes in the input of the first frame drawn after the next
tick, ahead of that tick's events, and its `tick` is the tick counter when it was raised, which is `tick - steps` of that
frame input: the tick before the frame's first. A module tells it from the events of the frame's ticks by that alone, and
it matters for a speech line: its line is queued before the frame's speech step, which draws from the view stream. In
`ui-keys` the speech event of frame 96 has tick 92 (the frame's tick is 93), and the `view` record of tick 93 is 7, where a
module that queues the line with the events of tick 93 makes it 6; `ui-build-menu` frame 66 (tick 63) is the same, 4
against 3. A loaded game's first frame follows the same rule: the events raised
after the saved tick counter is restored and before the first tick have that count (900 in `load-midgame`).

**The size of a frame's input.** A frame's input with its arrays (`inputs`, `events`, `radar` and each snapshot's bytes, `poses`) takes
at most 327680 bytes, the scratch area it is put in (`docs/module-abi.md`, sections 2.1 and 17). The largest in the stored
recordings is 194016 bytes: the load's frame of `console-burnall-big-map`, whose events carry the load's radar snapshots of the
largest map. A host that cannot fit a frame's input in that bound ends the run.

**The load's frame.** The events raised while the tick counter is 0 (the match load's, and any raised between the load and
the first tick) each come with tick 0 in the input of the first frame drawn after they are raised: the frame that draws what
they make. A match load runs between two frames, so its events all come with the frame after it. That frame has no view
yet (`view` null, `matchEvent` `PRESENTATION_MATCH_NONE`), and its display list holds the radar pictures the load's
snapshots draw. In a test-mode scenario that begins in a match it is frame 2; the frame with `PRESENTATION_MATCH_LOADED`, the
first with a view, comes later. A load of a saved game raises its radar snapshots before the saved tick counter is restored, so they have tick 0 and come with that frame too. They are taken before the saved units exist, so the snapshot of the units holds none; the game draws the saved minimap from the saved picture instead, which no input carries. So the frame ends with one more `SIM_EVENT_RADAR_UNITS` snapshot (tick 0), taken after the saved game is loaded and holding its units as a snapshot of that tick would: a module that draws each snapshot of the frame in order, the last over the mapped picture, gets the minimap the saved game shows (the units' blips, the box they cover). Only a session that starts in a match loaded from a saved game has it: one that starts at the menus and loads a saved game has none. The load's events are not in `PresentationLoad`: `Load` is once a session, before the menus,
and a match started with `StartMatch` loads after it. The load's events matter: the geothermal vents' plumes (`SIM_EVENT_TIMED_SUB_PARTICLES`) are made by them, and each draws a
number from the view stream.

**The match's end.** The events of the tick that ends the match come with the frame that tick draws, the one with
`PRESENTATION_MATCH_ENDED`, as the events of any tick do. After that frame is drawn, 3.1c removes every unit of the match
(as it does when a match is quit from the exit menu, restarted or replaced by a loaded game),
and the removal raises sim events. Every event raised after the tick that ends the match comes, with that tick, in the input
of the first frame drawn after it is raised, kept by the same rule as the others but judged when it is raised, as the load's
are: one raised before the `PRESENTATION_MATCH_ENDED` frame is drawn in that frame, after the tick's events (no stored
recording has one), and the removal's in a later frame, whose `steps` is 0 and whose `view` is null. In game types 1 and 2
that is the first frame after the `PRESENTATION_MATCH_ENDED` frame. In game type 3 the game first waits until it has sent
its pending view state and runs one more pass of its main loop, so the removal's events can come in a later frame (no
scenario with `after_end` is of game type 3). They are all the module learns of the removal. The
announcements depend on the game type: in game type 2 the removal raises a `SIM_EVENT_FORCES_DESTROYED` for each player whose
last unit it removes (the viewer's own only when the viewer still has units at the removal), in game type 3 a
`SIM_EVENT_PLAYER_LEFT` for each such player instead, and in game type 1 neither. Besides them come, with a commander-death setting other than 0, what the removal of a commander does to
its player's other units, which it damages to death at once: each finished unit removed with no health left (those, and in
every game type a unit already dying at the tick that ended the match) explodes, with its sound requests, screen shake and
particles, ahead of the announcements. The module makes these from the events and makes no announcement of its own from
the view. `frontend-endgame` frame 306 holds 3 events (`SIM_EVENT_REMOVE_UNIT_SPEECH`, `SIM_EVENT_FORCES_DESTROYED` of the viewer and
`SIM_EVENT_POP_TO_GAME_LAYOUT`), and `endgame-army`, where the winner has four Peewees besides its commander, frame 34 holds 87, among
them the Peewees' explosions. A run without `after_end` ends at the tick that ends the match and draws neither frame.

**The map's tile data.** `los_radar.LoadTntMap` also builds the map's tile map, tile set, radar picture and draw lists, which presentation draws from and no recording judges. They are not part of los_radar's contract: a presentation that needs them reads them from the map file itself.

**The minimap** draws from the radar snapshots, not from the view's `blips`, `sight` or `projectiles`. A tick can compose the
minimap more than once, and a snapshot is taken mid-tick, so it differs from the view at the end of the tick: it shows a
new unit a tick before the view's blips do, the viewer's own shots out of sight, shots with `active` not 0 and nuclear
shots by the attacker's player. Each `SIM_EVENT_RADAR_UNITS` draws the picture of its snapshot and each
`SIM_EVENT_RADAR_MAPPED` marks the cells of its own, in the order of `events`.

**The poses.** The simulation poses a unit's model inside the tick (the sweet-spot query that aims at it, a piece blown
off, a script's effect), and the draw decides from the turn the model was last posed at whether it makes the picture
anew. That turn is not a fact of the view, which gives the unit's turn at the end of the tick, so `poses` gives it: for
each tick and unit whose model the tick left at another turn, or whose kept picture it dropped, the turn and the drop. The
module keeps each model's posed turn, sets it from `poses`, and compares it with the unit's turn when it draws.

The raw input is the eight events of the UI log (and, besides, seven host events, which reach the module in the frame that follows the tick: `PRESENTATION_INPUT_INTERFACE_TYPE`, a scenario's `+iface` console line sets the interface type to `a`, 0 left click or 1 right click; and `PRESENTATION_INPUT_DEBUG_KEYS` since 1.12, a scenario's console line changed bit 0x2 of `uiOptionFlags` to `a`, 1 set or 0 clear, as the `now` cheat does; and `PRESENTATION_INPUT_CLOSE` since 1.16, the window's close request while a battle is on, with `a` and `b` 0: the module opens the exit question with the desktop intent, as 3.1c's Exit Game does without the menu first, and at any other time the host ends the session itself, so the module never sees it; no test-mode run can deliver one, so no stored scenario shows it; and `PRESENTATION_INPUT_TRACK_END` since 1.18, the music's track ended or was faded out, `a` the track's number or 0, see `music` in section 4: the host sends it, and the stored recordings hold the ends the gate's host sends on its frame clock; and, since 1.20, the console's three music commands, which a console line gives the core and the host passes on: `PRESENTATION_INPUT_MUSIC_MODE`, `MusicMode` set the music's category to `a`, `PRESENTATION_INPUT_MUSIC_PLAY`, `CDPlay` asked for track `a` (0 for the next pick), and `PRESENTATION_INPUT_MUSIC_STOP`, `CDStop` stopped the music, `a` 0; `a` is the console line's value as it gives it, unchecked, and `b` is 0; what the module asks for at each is in `music`, section 4): `PRESENTATION_INPUT_KEY_DOWN`, `_KEY_UP`, `_CHAR`, `_MOUSE_MOVE`,
`_MOUSE_LEFT_DOWN`, `_MOUSE_LEFT_UP`, `_MOUSE_RIGHT_DOWN` and `_MOUSE_RIGHT_UP`. A window position is in the window of the display, `PresentationLoad.width` by `PresentationLoad.height`
(640 by 480 unless the scenario has a `screen` line, `docs/scenario-format.md`, section 3.7). The host's own pointer and key events never reach the module: the host turns what it gets into these.

The module saves nothing in a saved game and takes nothing back from one: the interface has no save or load slot. If a spec
finds a fact of presentation that a saved game holds and the view does not, that adds slots at a minor version.

## 3. Areas

Every item of the display list has an **area** (`docs/display-log.md`, "The area"): the rectangle it can change, cut to the
clip rectangle of its target. The module never states an area as a field. The host computes it from the call, and drops a draw
whose area is empty, so a module may make such a draw or leave it out.

- **A rectangle in the call.** `Fill`, `Fade`, `Gray` and `Dither` take `x0 y0 x1 y1`, the rectangle itself: `x0` and `y0`
  are included, `x1` and `y1` are not, and the area is that rectangle cut to the clip. `Outline` and `OutlineLit` take the
  rectangle `rx0 ry0 rx1 ry1` whose edges they draw, both ends included, so their area is the edges' box.
- **From the fields.** The sprite calls, `Lens`, `Quad`, `Polygon`, `Line`, `Pixel`, the circles, `Blit`, `Copy` and `Text`
  have the area the display log gives from their fields (the picture's rectangle, the bounding box of the corners, the
  string's box, the copied rectangle), cut to the clip. A `Text` whose box is not inside the clip is not drawn: the host
  leaves it out. Inside is stricter than for a rectangle: the box's right edge (`x` plus the string's width) must be below
  the clip's `x1` and its bottom edge (`y` plus the font's height) below `y1`, so a string flush with either is not
  drawn.
- **The clip.** `Model`, `Cargo`, `Projectile`, `Debris` and `Shard` have the clip rectangle of the target as their area, so
  the module sets it with `Clip` before them. `Terrain` takes its rectangle (the view of the map) in the call, and `Clear`
  has the whole target. `Pixels` has the rectangle of its picture at `x0 y0`.
- **The clip itself.** `Clip` sets the rectangle for the calls after it on the current target. It stays until the next `Clip`
  or `Target`, and a new target starts with its whole surface.

The area orders the items (`docs/display-log.md`, "Which orders count"), so a module that gets a rectangle wrong changes the
layers and not only the pixels.

## 4. What the module may call

The module imports, by group and name, the calls below and nothing else (no clock, no random source, no file or network
function, as `docs/module-abi.md`, section 9.1).

**The host refuses any other import.** Besides these calls, each imported as a function, a module imports only
`env.memory` as a memory and `env.__indirect_function_table` as a table, and no global. Before any code of the module runs, a
start function included, the host refuses a module that imports anything else: another group or name (the `services` group and
the interface groups of the other modules included), or a name of these imported as a global, a table or a memory. The gate answers `refused` with
`load: the module has an import the interface does not list`, which names nothing of the module's. A call of these imported with
another signature is refused too, when the module is instantiated, as an import whose type differs from the host's, and has no
line of the gate's: the place of each check, what each refusal ends with and the classes of the core gate are in
`docs/module-abi.md`, section 17, "How the host loads it". A module need not import every call: it imports those it makes, and
the host defines them all.

**What the module shares.** Its `env.memory` is the one memory the game's other modules use (`docs/module-abi.md`, section 2.1);
its own data are in its window and the presentation memory, and it reads the view and its frame input where the host puts them. Its
`env.__indirect_function_table` is its own, not the table the other modules share: of the same size, with every entry empty
when it loads but those of its own range, `[528, 560)`, which its element segments and the loader fill at the same indices as
in a shared table (`docs/module-abi.md`, section 2.3). A `call_indirect` on any other entry traps, so the calls above are the
only calls the module can make into the engine.

**What a refused call does.** The host checks each call as the module makes it, and every refusal of a call, in every group below
(`files` included), ends the run: the call does not return to the module, and the host's refusal is one line, `import <name>: <text>`,
where `<text>` names the fault (the texts of the groups below, of `docs/presentation-gate.md` and of `docs/module-abi.md`, section 17).
The gate answers `refused` with that line (`docs/presentation-gate.md`, "Submitting a module"). This holds whatever the fault: an
address, a string, an array or a record that is not inside the module's memory, or a value outside the range a group's paragraph
gives. `<name>` is the call the host was running when it found the fault, which is the call that made it, but for two cases: the
host draws a `Model`, with the `Cargo` items after it, at the next display call other than `Cargo` (`FrameEnd` included), so a fault
found in drawing it bears that call's name, and it checks the frame's cursor at `FrameEnd`. The one exception is `StartMatch`'s
refusal of a setup (below, "The match"): the call returns 1, changes nothing, and the run goes on. A `StartMatch` whose record, or a
name in it, is not inside the module's memory is refused as any other call is. Some calls are never refused, and are no exception:
`Clip` is cut to its surface, `Speed` is clamped to 1 to 20, `Scroll`, `View`, `Pause`, `RestoreSpeed`, `LeaveMatch`,
`GraphicsRuntimeTooOld`, `StopAll`, `StopStream`, `TrackCount`, `Playing`, `StopMusic`, `PauseMusic` and `ResumeMusic` take nothing
the host checks, and a `files` call that finds no file or entry answers as the engine's call does, which is not a refusal.

**What a refusal leaves.** A refused call makes no line of its own in any log: the host checks a call before it writes the call's
line, and the lines of the calls before it stay as they were written. The faults of one call are checked in a fixed order, and the
first found is the refusal. A name of `sound`, or the path of `StartNarration`, is refused for an address outside the module's
memory (`pointer argument 0 is outside the module memory`; address 0 is an address of the memory like any other), then for a
string with no 0 byte before the memory's end, when fewer than 65536 bytes are left from its address (`a string runs past the
module memory`), or none in its first 65536 bytes (`a string is longer than 65536 bytes`), then for a byte outside 0x20 to 0x7e,
then for more than 255 bytes: a path of 300 bytes with a byte 0x7f is refused for the byte. No stored run and no vector of the
core gate holds a refused music or sound call, and the gate answers a refused run with its refusal line alone and no scope, so this order, the logs
a run has when a refusal ends it, and whether a host keeps them, are judged by nothing (`docs/presentation-gate.md`, "What no
stored run judges of the music").

**`display`** (`DisplayCalls`): one call for each kind of item of the display list, named from the kind (`sprite_blend` is
`SpriteBlend`), in the order the module makes them, and the calls that frame them.

| Calls | What they give |
| --- | --- |
| `FrameBegin`, `FrameEnd` | the frame line of the list and the end of the frame |
| `Palette` | the 1024 bytes the frame line's palette hash is made of |
| `TargetCreate`, `TargetFree`, `Target`, `Clip` | the surfaces, the one items draw on, and its clip rectangle, which cuts the area of each item |
| `Picture` | a picture the module made, which no file holds (the `picture` lines of the list) |
| `PictureFromTarget` | a picture the host makes from a rectangle of a surface, as drawn so far (version 1.10; the `picture` lines of the list) |
| `Cursor` | the cursor line that closes the frame |
| one for each kind of the table of kinds of `docs/display-log.md`, `pixels` and `cargo` included | the item |

The item calls carry the fields of the kind's row in that table, in its order. Section 3 says which kinds carry their
area and which have it from their fields. A draw whose area would be empty may be made or left out. A model is a
`DisplayModelItem` with its pieces.

`PictureFromTarget(name, source, sx0, sy0, sx1, sy1)` (version 1.10) makes the picture `name` from the pixels of the
surface `source` in the rectangle `sx0 sy0` to `sx1 sy1`, both corners included, as the items drawn on it so far have left
them, with origin offsets 0 and transparent index 0. It is a picture as `Picture` makes one, under the same name rules, and
the list holds it the same way: a `pixels` item that draws it names it from the surface it draws on, its size and the hash of
its bytes, and the `picture` line with the copied bytes comes before the first item that uses it. A copy that the game makes of a surface, such as
the options panel's `FLIPSURFACE` (`ui-dialogs`, frame 33), is made with it, so the module never draws its own items to find
their pixels. `source` names a surface as `Copy`'s does (the newest live surface of the name).

**What the host refuses.** The host refuses a display call that cannot be drawn (above, "What a refused call does"), never with
a crash: `TargetCreate` with a width or height outside 1 to 16384
(`the size is outside 1 to 16384`) or a name longer than 127 bytes (`the name is longer than 127 bytes`); `Model` or `Cargo` with a
type and model name too long for the host's line (`the type and model names are longer than the host's line allows`);
`Pixels` whose picture is not defined or does not fit its target; `PictureFromTarget` whose source no `TargetCreate` made
(`no surface of that name has been made`) or whose rectangle is not inside its source (`a picture whose rectangle is outside
its target`), or whose name is refused as `Picture`'s is (a pointer outside the module memory, a string that runs past it or is
longer than 65536 bytes); `Copy` whose source rectangle is not inside its source
surface or whose destination is not inside the clip; `Terrain` of another map than the one the session plays, or whose scroll and size are not inside the map; a picture, model, font or
surface that was never made or that exceeds the host's tables (64 surfaces); `Cargo` with no model before it. The refusal text
after the import's name names the fault. A `Clip` is not refused: the host cuts it to the target's surface, so a clip larger than the
target draws as the whole target, for every item including `Blit` and `Text`, and a clip with nothing left inside the target draws nothing.

The calls pass plain data, never a line of a log: the host writes the log text from the values. A model's `cache` is a
`DisplayModelCache`, its `draw` is `DisplayModelDraw` bits (0 is the log's `-`; `NEW_SHADOW`, the log's `r`, since 1.9; `NEW_PICTURE`, the log's `p`, since 1.11; `NO_SHADING`, the log's `l`, and `NO_ANTI_ALIAS`, the log's `a`, since 1.13), and its `key` is a `DisplayModelKey` and a
number. A `Shard`'s face is a picture name, or a colour when the picture is null. A float (`build`, `light`) is the IEEE 754
single whose 8 hexadecimal digits the log holds, so a module gives the same bits as 3.1c and the digests do not change. What
stays a string is a name the log itself spells as a name (`docs/display-log.md`, "Names"): a picture, a target, a font, a
model and its pieces, a unit type, a map, and the text of a `Text` item; a sound's name; and the line of `Console`. Every kind of the table has a call, and every call of the group has a kind.

**`sound`** (`SoundCalls`): one call for each kind of `docs/sound-log.md`: `Play`, `Loop`, `PlayFile`, `Wav`, `WavLoop`,
`WavFile`, `StopAll` and `StopStream`. A call is a request, as the log records it: what the host's mixer makes of it is not
judged. A sound's name is at most 255 bytes, each from 0x20 to 0x7e, and the host refuses any other
(`a sound name is longer than 255 bytes`, `a sound name has a byte outside 0x20 to 0x7e`).

**`interface`** (`InterfaceCalls`): what the interface records of its own state, and the requests that are not commands. The UI
log's records (`docs/ui-log.md`, "Format") each have a call: `Scroll`, `View` (the draws from the view stream), `Select`, `Group` and `Groupsel`. The values are
plain: `Select`, `Group` and `Groupsel` take the units as an array of indices and a count, and the host writes the list in
ascending order, so a module may pass them in any order. A frame can span several ticks (`steps`), and the module steps
its camera and its view stream once for each: `Scroll` and `View` take the tick. The module makes `Scroll` for the match's
first tick (tick 1, or the saved tick plus 1 in a loaded game: 901 in `load-midgame`, 151 in `load-targets`) and for each
tick of the frame where the scroll differs from its last call, and `View` for each tick of the frame where the count of
draws differs from its last call, the first compared with 0; the other records are stamped by the host with the
tick of the frame. The `input` record is the host's, from the input it delivered. `StartMatch` is the match start and `LeaveMatch` its end, below.
The camera's arrow and edge scroll steps by `frameTime` (section 2), with two exceptions where 3.1c measures its scroll's frame time afresh. 3.1c measures it from late in each match's load, after the game data of the units and weapons has loaded, and from the end of each screenshot it takes: the screenshot key (Ctrl+F9), the `MakePoster` console command (its `BIGSHOT` picture) and each frame a movie capture saves. After a saved game's load it measures from the clock reading the saved game holds, a reading taken by the session that saved it, so its first scroll there follows no rule. So the module scrolls by 0 at the first frame of each match's battle, a loaded saved game's included, and at the frame after each screenshot it takes, whatever `frameTime` holds. The host passes `frameTime` as section 2 says at those frames too, and the module's music clock counts it (section 4, "`music`", "The battle's mood"): 3.1c samples the music's activity on its clock's raw reading, which counts the load and the screenshots. No stored run judges either exception, since every test-mode frame has `frameTime` 0.
`Pause` asks the driver to pause or to resume: the driver decides whether ticks run, and the tick reads the request only in the
network's timeout check (`docs/commands.md`, section 8), so it is a request and not an event. `Console` takes a chat line that
starts with `+`; the core parses it as a console line (`docs/commands.md`, section 3) and publishes what that command
publishes as the interface's events, so the module never parses it. A chat line that does not start with `+` publishes nothing,
and the module does not send it.
`Speed` (version 1.8) asks the driver for a game speed, the speed keys' and the options menu's slider's request: the game speed
paces the driver and no tick reads it, so, like `Pause`, it is a request and not an event. The driver clamps it to 1 to 20, sets
the view's `gameSpeed` and `effectiveGameSpeed` (`docs/view.md`), which the view shows from the next frame that runs a tick (a
frame that runs no tick, as while the game is paused, holds the view of the frame before: in `ui-message-keys` `Speed(20)` is
asked in frame 137, the views of frames 137 to 147 hold 10 and the view of frame 148 holds 20), tells the other machines, and writes no
chat line. The module prints the "Game Speed" line itself: when the keys' request changes the speed, and when the view's
`gameSpeed` changes to a speed that neither its `Speed` nor its `RestoreSpeed` asked for (another machine's change). The options menu's game speed slider (`GAME`, on the menu's Interface screen) asks for its value, 1 at the least, when the screen opens, when its knob moves and at each step of its arrows. It sets the speed to its value before it asks, so its request prints no line, except at its right end (21): there it sets 21 and the module calls `Speed(20)`, which differs, so the `Game Speed  +10` line is printed and the record is `speed 20` (`ui-message-keys`, tick 121). The menu's Cancel puts back the speed the menu opened with by `RestoreSpeed` (version 1.10), which prints no line, writes no `speed` record and tells no other machine (`ui-score-panel`, tick 271).
`ui-dialogs` opens the Interface screen (frame 36), so its one `speed` record asks for the speed it has, 10. The host writes the UI log's `speed` record from `Speed` with the speed after the clamp to 1 to 20 (a request of 21 is logged as 20, one of 0 as 1), stamped with the tick of the frame, and nothing for `RestoreSpeed`.

**`music`** (`MusicCalls`, since 1.18): what the host plays of the music and of a campaign briefing's narration. 3.1c decides
four things, and the module decides them the same way: the music's **category**, the **next track** and which one, and the
**narration** to stream. The **category** is 4 in the menus and after a match, 0 when a match has loaded, and 1 or 0 as the
battle's activity rises and falls, which the module samples about once a second on its music clock (below, "The battle's mood": the clock, the frames that sample and the rule), so in a test-mode
run the mood changes on the same frame on every run; 2 and 3 come from a console line only. `SetCategory` tells the host a change of category, and the module makes
the call only when the category differs from its last. `fade` is 1 when 3.1c fades the playing track out: when the playback order is by category or the
new category is 2 or 3, except in two cases, where 3.1c starts no fade, `fade` is 0 and the module picks the next track at once: when the old
category is 4, and while an earlier fade is in progress (below, "When a fade ends"). In every
other case `fade` is 0 and the host changes nothing it plays. The **next track** is asked for when none plays: when a match has loaded, and
when the host sends `PRESENTATION_INPUT_TRACK_END`, since the host's fade after a category change, the gap that follows a
track in the menus' category and a track's end are the host's on the wall clock, never on the game clock. The pick depends on the
playback order the options menu holds (off, in sequence, random, one locked track, or by category): an order that is random,
or by category, draws once from the view stream, as the draws of tick 2 of the frontend scenarios are (`docs/presentation-gate.md`), so the module's
`View` count includes them. The playback order by category picks from the music page's table of track categories, which every run starts the
same way (`docs/scenario-format.md`, section 3.5): track 0, which is never played, at Battle (category 1, the busy mood) and every other track at
Building (category 0, the calm mood). A live host offers no way to give another table, so a module starts it so in every session.
`TrackCount` is the number of tracks the module may pick from, 0 to 99, since a disc holds at most 99 tracks (a host that answers more is outside the contract, and no run judges it), and `PlayTrack` numbers them from 1, starting at the host's first
audio track: a disc whose first track holds data, as the game's does, has one track fewer to pick from than it holds. A live host knows
its own disc or files, so the interface has no call for what they hold. The gate's host answers 16, the tracks the stored `music_track`
lines number. A session that starts in a match has no tracks: `TrackCount` answers 0 for the whole of it, its matches started later from
the menus included, since the reference's player has none there (`ui-options-music-page` shows `NO DISC`), and the gate's host answers 0
there. The answer does not change during a run. `Playing` is 1 while a track
plays (3.1c asks it where the pick would otherwise start another; the gate's host answers 0, as a test-mode run does, so
a match's load asks twice, as the stored `View` counts and sound logs have it); `PlayTrack` starts the track from its start.
Wherever 3.1c would ask for its current track while `Playing` answers 1, whatever asks (a pick, the music page's controls or a
console line), it asks for nothing and its player is playing, as after a request, so the module makes no `PlayTrack` call there;
the gate's host answers 0, so in a stored run every such request is a `PlayTrack` call. A
**narration** is a briefing's spoken text, or the glamour screen's: `StartNarration` names its file, a path of the game's data (at most
255 bytes, each from 0x20 to 0x7e, the refusals of `sound`), and the host streams it after its own short delay; `MusicCalls` has no call to stop it: `StopStream` of `sound`
also stops the narration stream, since the narration is that stream, and the sound log records it once, as `stop_stream`. The host refuses a category outside 0 to 4 and a track outside 1 to `TrackCount`
(`a music category is outside 0 to 4`, `a music track is outside 1 to the track count`). The host's side is the wall clock: it fades
out the track that plays when `SetCategory` says `fade` (3.1c's fade lowers the volume by a step of an eighteenth of the volume it starts from, rounded down, every 2 timer units, a timer unit being a thirtieth of a second, until it reaches 0: 19 steps, about 1.3 seconds, but 18 at a volume above 0 that is a multiple of 9 and one at volume 0; when the new category is 0 a gap of 120 timer units follows before the next track), sends the
track's end as `PRESENTATION_INPUT_TRACK_END` (`a` the track's number; `a` 0 after a fade that left none), and times the gap between tracks; none of this
reads or moves the game clock. The sound log records each request (`music_category`, `music_track`, `narration`, `music_stop`, `music_pause`,
`music_resume` and `music_volume`, `docs/sound-log.md`), and the gate's host writes
them from the calls, one line for each call, a repeat of the call before it included: `frontend-menu-settings` asks for
`music_volume 32` three times running and stores three lines, so a core that writes a repeat once differs in its `sound.txt`
(`docs/core-gate.md`, "The scenario mode"). A `PlayTrack` of the track the module last asked for is a second `music_track` line
by the same rule, and the host starts the track again from its start: `frontend-music-orders` asks for track 1 at tick 41 (the music page closing
stopped after Stop) and again at tick 50 (a pick of the locked track), and stores both lines. A test-mode run makes them at the ticks the stored logs say, and the stored recordings hold the `PRESENTATION_INPUT_TRACK_END` the gate's host sends for each fade (`docs/presentation-gate.md`, "The music's fades"), and none for a track, which a test-mode run never plays.

**Where a narration file is.** The mission's file (its `.OTA`, the `GlobalHeader` record) names both files: a briefing's narration
by its entry `<language>narration` when it has one and by `narration` otherwise, and the glamour screen's sound by `glamoursound`,
which has no language form. An empty or missing entry names no file, and then the briefing or the glamour screen asks for no
narration. From the name 3.1c builds the path in two steps, and the module builds the same path:

1. `camps\briefs-<language>\<name>`, with the part of the path from its last `.` dropped (when it has one) and `.WAV` added. When
   the game's data (its archives or its directory) holds a file of that path, it is the path.
2. Otherwise `camps\briefs\<name>`, made the same way: `arm01` and `arm01.wav` both give `camps\briefs\arm01.WAV`, and the name
   keeps the case of the entry. This is the path whether the data holds a file of it or not: a name with no file is still asked
   for with `StartNarration`, the sound log still records its `narration` line, and the host's stream finds no file and plays
   nothing.

`<language>` is the player's language: 3.1c takes the first word of its command line that does not start with `-` or `/`, else the
language its installation records, else `english`, so it always tries step 1, with `english` too. The game's data has
`camps\briefs-french`, `camps\briefs-german`, `camps\briefs-italian` and `camps\briefs-spanish`, which hold briefing texts and no
`.WAV`, and no `camps\briefs-english`, so with that data every narration and glamour sound path is the one of step 2, whatever the
language. No import gives a module the player's language, as for the data language directory (`docs/module-abi.md`, section 18.3),
so step 1 is outside the contract: a module asks for the path of step 2. The briefing's text follows the same rule, from
`<language>brief` or `brief`, with `.TXT` in place of `.WAV`. The sound log's `narration` line holds the file's name only, so no
stored output shows the directory (`docs/presentation-gate.md`, "What no stored run judges of the music").

**The battle's mood.** The module turns the category to 1 (the busy mood) or 0 (the calm mood) from samples of the battle's
activity, as 3.1c does, with five values that last the whole session: the music clock's reading at the last sample, the
sample count, the last mood, the activity meter's 30 amounts and which of them is the current one. Only the meter (its
amounts and its current one) is reset, at each match's load; the other three keep their values across matches.

- **The music clock** counts thirtieths of a second, in unsigned 32 bits. At frame `f` (the frame's number, from 1), while
  every frame of the session up to `f` has had `frameTime` 0, it reads 33 × (`f` − 1) × 30 ÷ 1000, rounded down: the frame
  clock of the interface's three timers (`docs/display-log.md`, "Frames"), 0 at frame 1, 31 at frame 33
  and 990 at frame 1001. That is its reading in every frame of a test-mode run, whose `frameTime` is always 0 (section 2). From
  the session's first frame with `frameTime` above 0, each frame reads the clock's reading at the frame before (0 for the
  session's first frame) plus its own `frameTime`, so a live session's clock moves with the host's clock as section 2's
  `frameTime` row gives it, at any frame rate, the frame time of each match's first battle frame and of the frame after a
  screenshot included (section 4, "`interface`"). A frame of 0 units is the same in both, so the frame clock gives way at the
  first frame with time. 3.1c reads its raw clock in thirtieths of a second, which counts the loads and the screenshots; only
  how far a clock has moved since the last sample matters (below), and in a live session both have passed 30 before its first
  match can sample, so the two clocks sample at the same moments; a test-mode run's 3.1c reads the frame clock.
- **The frames that sample.** A frame can sample from the frame after the one in which a match is started to the last frame
  before the match's units are removed (section 2, "The match's end"), and no other frame can. A match the module starts is
  started in the frame of its accepted `StartMatch` call, so the first frame that can sample is the next one, the first frame
  drawn after the load, whose view is null; the frames between it and the match's first view can sample too. A session that
  begins in a match can sample from its first frame. The last frame that can sample is the frame before the one that holds
  the removal's events: in game types 1 and 2 the one with `PRESENTATION_MATCH_ENDED`, and in game type 3 it can be a later
  one. After a leave no frame can sample, the frame of the `LeaveMatch` call included. 3.1c samples while a match has been
  started (from its menus, or by its restart or its load of a saved game, which start the next match in the pass that ends
  the last, so the sampling goes on through them) and is not loading: it reads two flags that the view does not carry
  (`docs/presentation-gate.md`, "The known gaps of the view", the rows `bits_2a44` and `flags_38d75`), and a match's load
  runs between two of the module's frames, so no frame falls inside it.
- **When it samples.** A frame that can sample takes a sample when the music clock reads more than the last sample's reading
  plus 30, both in unsigned 32 bits, and the sample makes the clock's reading the last sample's. The last sample's reading is 0
  at the session's start, and only a sample changes it, not a match's load or end. So a test-mode run that begins in a match
  takes its first sample at frame 33 and the next ones 31 or 32 frames apart, and the first match a session's menus start
  samples at its first frame that can, since the clock has passed 30 in the menus.
- **The meter.** Each `SIM_EVENT_CD_ACTIVITY` of a frame's events adds its amount (1 for a hit, 5 for a kill) to the meter's
  current amount, in every frame, whether it samples or not; a frame's events reach the module only when either of the event's
  players is the controller (`docs/view.md`, "Messages"). A frame's events count after the frame's sample, toward the next
  one. Each match's load sets the 30 amounts to 0 and makes the first the current one, so the load's own events, which come
  with the first frame drawn after it, count from 0.
- **A sample.** The sample count goes up by 1; it is 0 at the session's start. When it is then above 10, the module takes
  `total`, the sum of all 30 amounts, the current one included, and `recent`, the sum of the five amounts that were current
  before it (the activity between the sixth-last sample and the last one, an amount for each interval between two samples).
  The new mood is 1 when the category is 0, `total` is above 50 or `recent` above 30, and the controller's unit count (`ViewPlayer.unitCount` of the controller in the view of the frame
  before, or 0 when that frame has no view) is above 30. Otherwise it is 0 when the category is 1, `total` is below 10,
  `recent` is 0 and the sample count is above 60. Otherwise it is the last mood. The category these read is the module's
  current one, whatever set it (a match's load, a console line or an earlier sample), so at 2, 3 or 4 no sample changes it.
  When the new mood differs from the last mood, the module sets the category to it with `SetCategory` (its `fade` as above),
  sets the sample count to 0 and makes the new mood the last one. Then, in every sample whatever the count, the next of the
  30 amounts in order (the first again after the 30th) becomes the current one and is set to 0. The last mood is neither 0
  nor 1 at the session's start, and a match's load sets the category to 0 but leaves the last mood as it was: after a match whose last
  mood was 1, no later match of the session turns busy, since the new mood 1 is then the last mood, unless a console line
  sets category 1 and a sample turns it calm.

The 178 stored recordings hold 11 mood changes, all in matches that begin in their scenario, and this rule gives exactly
those (`long-great-divide-2p` frames 29874, 35104, 37609, 41867, 44560 and 50384, `long-greenhaven-8p` frames 33538, 40489,
50040 and 52921, and `skirmish4-long` frame 21514, the first to 1 and each later one to the other mood) and none in the other
172. No stored run judges the live clock, the frames between a menu start and the match's first view, game type 3's last
frames or a second match in one session.

**When a fade ends.** For the module a fade is in progress from the `SetCategory` that asks for it (`fade` 1) until the first of
three things. The first is the `PRESENTATION_INPUT_TRACK_END` that ends it: the host's end of the fade and of the gap after a fade to category 0, which the module
treats as one span, so a category change anywhere in that span counts as one made during the fade. The second is a change of category that gives `fade`
0 and picks at once (either of the two cases above). The third is a stop: a `StopMusic`, or, in a session with tracks, a pick in which 3.1c stops
its track (a pick in category 4, and, while the player is not paused, a pick by category or in category 2 or 3 that finds no track of its category, and a
pick with the playback order off while the player plays and `Playing` answers 1). The last two end
it with no input, where 3.1c ends its own fade and its gap too. Every host sends the end of each fade it is asked for, the gate's
host included: a live host when its fade and gap have run out on the wall clock, and the gate's host on its frame clock
(`docs/presentation-gate.md`, "The music's fades"). 3.1c's fade ends by itself in a test-mode run too, on its own timer, so a change
that comes after the earlier fade's end gives `fade` 1 again. When `SetCategory` asks for a fade while the host's earlier fade or its gap still runs
(the module's fade having ended early, as above), the new fade replaces it: the host drops the earlier one and sends only the new fade's
`PRESENTATION_INPUT_TRACK_END`. This is 3.1c's result, since at each point where the module's fade ends early 3.1c ends its fade
and gap, so its next fade starts with none running and has one end. A host fade that runs on after a change of category ended the
module's fade still sends its end. The module takes that end as a track's end, where 3.1c, having ended its fade, makes no pick for it.
3.1c also ends the fade and its gap at two different moments, and a change in its gap starts a new fade, where the module's one span
gives `fade` 0. No stored run changes the category during a fade's gap, or has an early end while the host's fade runs on, so neither
difference is judged, and the interface has one input for the fade and its gap.

**Play all's track after the last.** With the playback order in sequence, each pick asks for the track after the current one, and after
the last track 3.1c asks for the one past `TrackCount`, which its own device does not hold, so its request plays nothing. The module
makes no `PlayTrack` call there and otherwise changes its player as 3.1c does: the player is playing, its current track is the one past
the last for that pick, and the pick then sets it back to 1, so the next pick asks for track 2. No `PRESENTATION_INPUT_TRACK_END`
follows, so the music is silent until the module's next pick, as 3.1c's is (with this order only a category change that fades, to 2
or 3, which only a console line gives, makes one; a match's load and the music page's controls are the usual sources). The host
still refuses any track outside 1 to `TrackCount`. `frontend-music-orders` picks twice in this order (tracks 2 and 3), and no stored run
reaches the track after the last.

**The music page's table, track display and locked track.** The options save the table of track categories, the playback
order and the locked track as they open, and the music page's Undo Changes and the options' Cancel put the three back. They put
the table back shifted by one track, as 3.1c does: for each track k from 1 to `TrackCount`, k's category becomes the saved
category of track k − 1, so track 1 takes track 0's (Battle in every run) and the last track's saved category is lost; track 0
and the tracks above `TrackCount` keep theirs, and in a session with no tracks nothing is put back. The page's track display
follows the current track, and shows `NO DISC` for track 0, the only track of a session with no tracks. Next and Previous move it
by one, from `TrackCount` round to 1 and from 1 round to `TrackCount`: while the player plays they ask for the new track
(`PlayTrack`), and otherwise (stopped, or paused while the in-match options are open) they only make it the current track. Stop
stops the music (`StopMusic`) and sets the display and the current track to 1, or `NO DISC` with no tracks. The track type
button shows and sets the category of the displayed track, track 0 with no tracks. Play asks for the displayed track, and with
no tracks asks for nothing but still leaves the player playing, so the in-match options' close resumes it (`music_resume`) and
their next opening pauses it (`music_pause`). With the playback order Repeat the display starts at the locked track as the order
is chosen, and every track it shows from then on becomes the locked track, Stop's track 1 included, so the next pick in that
order asks for track 1. The music page closing in a match makes a pick (outside a match it stops the music, as below), and a pick
while the player is paused asks for nothing: in `frontend-music-orders` the page closes paused after Next and asks for
nothing, and closes stopped after Stop and asks for the locked track 1. `frontend-music-undo` (16 tracks, in the menus and in a match the menus start), `ui-options-music-no-tracks`
(no tracks) and `frontend-music-orders` (picks with the orders Play All, Random and Repeat, and Stop with the order Repeat) judge
these through their frames, their sound logs and the view stream's draws.

**Stops, pauses and the volume** (since 1.19). The module calls `StopMusic` where 3.1c stops its music: when a match ends, whatever
ends it (its end by the game's rules, a leave, a restart, a saved game's load, a quit), when the options' music page closes outside a
match, at the music page's stop button, and when the page's CD music option is turned off. It calls `PauseMusic` as the in-match
options menu opens and `ResumeMusic` as it closes, each only while its player's switch is on ("The player's switch", below) and its player is not stopped. The player
is stopped at the session's start and after each `StopMusic`, and each pick leaves it as 3.1c's pick leaves its player, in this
order: in a session with no tracks a pick changes nothing; a pick in category 4 stops it, whatever it was; any other pick while it
is paused leaves it paused; with the playback order off, a pick in category 0 or 1 asks for nothing and leaves it stopped (when it
was playing and `Playing` answers 1, 3.1c also stops its track there); and every other pick leaves it playing, a pick that asks for
nothing included. Those are a pick in sequence, at random or of the locked track, a pick by category or in category 2 or 3, whether
it finds a track, keeps a track of its category that `Playing` says still plays, or finds no track of its category (where 3.1c
stops its track and still leaves its player playing), and a pick in category 0 or 1 with a playback order of 5 or more, which asks
for nothing. Any `PlayTrack` makes it play too; `PauseMusic` makes it paused and `ResumeMusic` makes it play, whatever it was. The
state decides what a track's end does: a `PRESENTATION_INPUT_TRACK_END` that ends no fade makes a pick only while the player plays
and `Playing` then answers 0, as 3.1c's end of a track does, where the end of a fade makes one whatever the state. The music page's
playback order button sets orders 1 to 4 (Play All, Random, Repeat, Custom), its Restore Defaults sets 4, and a session with no
saved settings starts at 4, by category; 3.1c reaches the order off (0) or one of 5 or more only from its saved settings, which
the interface does not carry, so a module meets neither unless it keeps saved settings of its own. A host has no part in either: no
call tells it the playback order, and a pick that asks for nothing changes nothing it plays, so a pick with an order of 5 or more
starts no track and brings no `PRESENTATION_INPUT_TRACK_END`, and the music stays silent until the module's next `PlayTrack`. The stops 3.1c's player makes
inside a pick (in category 4, at a pick that finds no track of its category, and with the order off) are not requests, and the
module makes no call for them, since the sound log records none: the one in category 4 follows the host's fade. `SetMusicVolume` sends the
options' music volume (0 to 64, 32 in a run with no saved settings) at the session's start, before any other request, and each time
3.1c applies the options' volumes: when the brightness, effects or music volume slider moves, at the music page's Undo Changes and
Restore Defaults, at the sound and visual pages' Undo Changes and Restore Defaults, and at the options' Cancel, which applies them
three times and so makes three calls; a call that repeats the volume is still made. The host stops the track that plays at
`StopMusic` and pauses it at `PauseMusic`, and at `ResumeMusic` plays the paused track on from where it paused (a resume with
nothing paused changes nothing it plays); none of the three sends `PRESENTATION_INPUT_TRACK_END`, and after `StopMusic` the host plays
nothing, a fade or gap in progress included, until the module's next `PlayTrack`. The volume applies at once, and the fade of a later
category change starts from it. The host refuses a volume outside 0 to 64 (`a music volume is outside 0 to 64`).

**The player's switch.** 3.1c's player has its own on/off switch for CD music, apart from the options' CD music setting, and the
module keeps one: the in-match options menu's pause and resume, the music page's play button and the console's `CDPlay` read the
switch, not the setting. The switch takes the setting's value at the session's start and each time the music page's CD music option
is turned on or off. 3.1c also sets it from the setting each time it reopens its music device: as the window regains the focus,
and when a disc arrives in the drive. Both are the host's, and no input tells the module of either ("The window's focus and the music
device are the host's", below). The
music page's Undo Changes and Restore Defaults and the options' Cancel change the setting (Undo Changes and Cancel put back its saved
value, Restore Defaults turns it on) and leave the switch as it was, so after them the two can differ until the option is next
turned: a session that turns the option off on the music page and then presses Undo Changes has the setting on and the switch off.

**The console's music commands** (since 1.20). A console line reaches the core, and the host passes the three music commands on
as host events (section 2), each with the line's value in `a` as the line gives it, unchecked. At `PRESENTATION_INPUT_MUSIC_MODE` the
module changes the category to `a` as at any other change: when `a` differs from its category it calls `SetCategory(a, fade)` with
`fade` by the rules above, and in the two cases where 3.1c starts no fade it picks at once. A value outside 0 to 4 is dropped: the
module makes no request and changes nothing (3.1c indexes past its table there, and the host refuses such a category). At
`PRESENTATION_INPUT_MUSIC_PLAY`, while its player's switch is on, the module sets its player playing (not paused) and then
`a` 0 picks the next track as at a track's end; `a` from 1 to `TrackCount` calls `PlayTrack(a)` and makes it the current track,
except when `Playing` answers 1 and `a` is already the current track, which asks for nothing. Any other value is dropped as above,
so a session with no tracks asks for no track. With the switch off the module does nothing, for every value, 0 included: no request,
no change to its player's state and no pick (so no draw). The condition is the switch, not the options' CD music setting, which
differs from it after the cases "The player's switch" names; no stored run gives the command with the switch off. At
`PRESENTATION_INPUT_MUSIC_STOP` the module calls `StopMusic`, whatever the switch and the setting are, and its player is stopped as at any other stop. The sound log
records the three as the other requests are (`music_category`, `music_track`, `music_stop`), and `frontend-console-music` judges
them in a session with tracks: track 5, a stop, a fade to category 4 that runs to its end, a change from 4 that picks at once, a fade
to category 2 that a stop in the same tick ends, and a pick in category 2 that finds no track. It gives values in range only.

**The window's focus and the music device are the host's.** The host pauses its music while the window lacks the focus and resumes it
after; the module makes no request for it and never picks a track on its account. A device change (a disc that arrives or leaves) is the
host's in the same way: the module makes no request for it, and `TrackCount` keeps its answer for the run. What the host's player does at
either (3.1c closes its music device while it lacks the focus, stops its music at a device change, and as it reopens the device, when
the window regains the focus or a disc arrives, sets its player's switch from the options' CD music setting) is not judged: no test-mode run
changes the focus or the device, so nothing could judge a module's part in them, and no input tells the module of either.

**`commands`** (`CommandCalls`): `Send` publishes one event of a `PresentationCommandKind`, the interface's
events of `docs/commands.md`, section 8, and the host refuses any other kind, and a size other than the `sizeof` of the kind's
payload struct (`docs/module-abi.md`, section 17). A click on the ground with a selection sends
one `ORDERS_GROUP_COMMAND` for the whole group (#1048), never one event for each unit. The module runs while no tick does, so
the event is delivered at once, as that section's rule of delivery says.
The in-game Control dialog's Watching button (game type 3, the host's tab menu) sends `PRESENTATION_COMMAND_PLAYERS_SET_WATCHING` (version 1.14), a `PlayersSetWatching` (`interfaces/players.h`, 5.5): `player` is the view's `controller`, and `watching` is 1 when that player's `PlayerView.watching` is 0 and 0 when it is 1, so the event sets the flag to the value the button then shows. It is a command and not a request like `Speed`, because the flag is state that the players phase reads (the watch check) and that the stored traces hash: the core stores it at the point of the click, before the next tick, sends the player's record to the other machines (none in a test-mode run), and `commands.txt` holds the event as `PLAYERS_SET_WATCHING` (`docs/commands.md`, section 8), so a run from the file sets it too. The view the module was given for the frame of the click does not hold the new flag, and the next frame's view does, so the module draws the button as it sent it in the frame of the click, as 3.1c's dialog does; the button's sound and redraw are the module's.

**Leaving a match** (`LeaveMatch`, in the `interface` group, since 1.16): the module's request to end the loaded match before the game's own rules do, which it makes when the exit question is answered Yes with the main-menu intent (3.1c plays `EXIT` and ends the battle at once). It takes nothing and returns nothing. The core removes every unit of the match, which raises the removal's events as "The match's end" below describes; the session goes on in the menus, with no `Shutdown` and no `Load`. A leave is not an end by play: the interface's rule that the frame of the tick that ends a match has `matchEvent` `PRESENTATION_MATCH_ENDED` is for a match that ends by play, no tick runs inside the call, and no frame of the stored recording carries a leave. It does nothing while no match is loaded. The gate's host does not end the match: the stored recording of `ui-exit-to-menu` is ended by the reference's own leave at tick 11, with the removal's events raised outside a tick, and a module is judged on the frames of that recording whether it makes the call or not; the host writes a `testpresent: LeaveMatch` line in the run's log. The recordings hold no such call and no close request, so every stored recording and every frame of the gate stays as it is.

**The graphics runtime** (`GraphicsRuntimeTooOld`, in the `interface` group, since 1.17): the module asks whether the platform's graphics runtime is too old for the game. It takes nothing and returns 1 when the runtime is too old and 0 when it is not; the answer is the same for the whole run, and the module may ask again. 3.1c asks once per run, the first time the main menu opens in it, and remembers that it has asked. A test-mode run with `frontend 1` counts as already asked before its menus (as it skips the intro movie and the other dialogs that depend on the machine), so it never asks. A run that starts in its match opens no menu until it leaves the match, and asks when that leave first opens the main menu. When the answer is 1 it opens a message box with the warning that the installed version of the runtime may not work properly with the game (200 wide, one button). The question is the module's, so the module keeps the once-per-run rule and draws the box. The gate's host answers 1 in every recording, as a test-mode run does (its platform fails the check); the stored frames show the box where the reference drew it, so the answer changes no stored recording. Frame 41 of `ui-exit-to-menu` is the one stored frame that shows the box: that direct run asks once its leave reaches the main menu, and the host answers 1 whenever it is asked.

**The match** (`StartMatch`, in the `interface` group): the frontend starts a match with one call that takes a `PresentationMatch`,
the match the module set up in its menus. The record has a field for each key of the setup log (`docs/scenario-format.md`,
section 3.6): `gameType`, `campaign`, `map`, `difficulty`, `commanderDeath`, `mapping`, `lineOfSight`, `losType`,
`startPositions`, `playerSlots` and `localPlayer`, and for each of the ten slots a `PresentationPlayer` with `controller`,
`side`, `team`, `color`, `metal` and `energy`. The fields are plain values: the game type, the controller (an open slot is a
controller) and the start positions are enums, and the map, the campaign and the side are names. The record gives every value,
and the host writes the setup log from it: it leaves out a value that is its default and the keys a mission decides (game
type 1 reads `campaign` and `map` and the slots' `controller`, `side`, `team` and `color`), as section 3.6 says. The seeds are
the scenario's and not in the record. The call returns 0 when the host accepts the setup and 1 when it refuses it; a refused call changes nothing and the session
stays as it was, the one refusal of a call that does not end the run. The gate's host answers 0 to the one `StartMatch` of a recording whose match the menus start (`frontend 1`: `frontend-skirmish`, `frontend-endgame`, `frontend-cc-mission`, `frontend-endmission`, `frontend-menu-settings`, `frontend-still-mouse`, `frontend-console-music`, `frontend-music-undo`, `frontend-music-orders`, `frontend-krogoth-glamour` and `frontend-side0-after-core`) when the setup log it writes from the record equals the scenario's (`docs/presentation-gate.md`, "The match the menus start"), and 1 to every other call: the first call of any other recording, a call after one it accepted, a setup that differs, and a side the data does not hold. The host refuses it while a match is loaded: 3.1c starts a match only from its menus, so a start between a
`PRESENTATION_MATCH_LOADED` and the `PRESENTATION_MATCH_ENDED` that follows it is always refused. It also refuses a map or side
the data does not hold, and fewer start positions than slots. The module is told what became of a match by `matchEvent`, whoever started it. `PRESENTATION_MATCH_LOADED` is on the first
frame of every match (tick 0, with its view): of a match the module started with `StartMatch`, and equally of the match a
test-mode scenario that does not start at the menus begins in, where the module's first frame is that match's first frame.
`PRESENTATION_MATCH_ENDED` is on the frame whose ticks ended the match, for either kind. After it the module is in its menus
again with `view` null, in the same session (no `Shutdown`, no `Load`); a test-mode run ends at the tick that ends the match
unless its scenario has `after_end` (`docs/scenario-format.md`, section 2), and then it goes on for that many frames, the
`PRESENTATION_MATCH_ENDED` frame and the menus' frames after it, one of which has the events of the removal of the
match's units, the first in game types 1 and 2 (section 2, "The match's end"). Every other frame has `PRESENTATION_MATCH_NONE`. The module's state outlives the match.

**The view and the files.** The view is not an import: it is the `view` of the frame input. The module reads game data (the
pictures, the models, the fonts, the sounds, the menu layouts) through the 13 read calls of the files service (`interfaces/files.h`,
`docs/module-abi.md`, section 17), and the
loaded definitions of units, weapons and features by the indices the view gives (`docs/view.md`, "Loaded data").

## 5. What the interface does not say

- **Leaving a match early.** The match ends by the game's own rules and the frame says so (`PRESENTATION_MATCH_ENDED`). A request to leave one before that is `LeaveMatch` since 1.16, and the window's close request while a battle is on is the input `PRESENTATION_INPUT_CLOSE`. The platform's graphics runtime check is `GraphicsRuntimeTooOld` since 1.17. A request to load a saved game from the menus is not a call of the interface; it adds a call at a minor version.
- **Mod-defined events and handlers** (ozgb/btm#22) and **video**, which no scenario plays.
- **The rasteriser.** What a display list becomes in pixels (`docs/frame-dump.md`) is the host's, and is judged on the frames.
- **The pictures of the game's data files.** The host's pixels of a target named for a picture file of the game's data (a
  name ending in `.PCX`) start as that file's picture, as the game's do.

## 6. What the gate decides

A presentation module is judged on its display lists, its sound log, its UI log and its commands (the gate of #1286): the
view and the input in, and those four out. The stored data is `reference/display`, `reference/displaylists`,
`reference/views`, `reference/frames`, `reference/sounds`, `reference/ui` and `reference/commands` (`display`, `sounds` and `ui` cover 178 scenarios, `displaylists`, `views` and `frames` 65 and `commands` 74).

A module is judged on the stored recordings by `tools/presentationgate.py` (`docs/presentation-gate.md`).
