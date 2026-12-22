#ifndef INTERFACES_PRESENTATION_H
#define INTERFACES_PRESENTATION_H

#include "ai.h"
#include "los_radar.h"
#include "orders.h"
#include "players.h"
#include "units.h"
#include "view.h"

// Major version of the presentation interface, changed when a slot or a call is removed or its signature changes.
#define PRESENTATION_VERSION_MAJOR 1
// Minor version of the presentation interface, changed when a slot, a call, a kind or a field of a record is added, or a field that held the wrong value is corrected.
#define PRESENTATION_VERSION_MINOR 20

// The kinds of raw input a frame carries, the events of the UI log's scripted input (docs/ui-log.md).
enum PresentationInputKind {
    // A key goes down; a is the virtual-key code.
    PRESENTATION_INPUT_KEY_DOWN = 1,
    // A key goes up; a is the virtual-key code.
    PRESENTATION_INPUT_KEY_UP = 2,
    // A typed character; a is its code, 1 to 255.
    PRESENTATION_INPUT_CHAR = 3,
    // The mouse moves to the window position a, b.
    PRESENTATION_INPUT_MOUSE_MOVE = 4,
    // The left button goes down at the window position a, b.
    PRESENTATION_INPUT_MOUSE_LEFT_DOWN = 5,
    // The left button goes up at the window position a, b.
    PRESENTATION_INPUT_MOUSE_LEFT_UP = 6,
    // The right button goes down at the window position a, b.
    PRESENTATION_INPUT_MOUSE_RIGHT_DOWN = 7,
    // The right button goes up at the window position a, b.
    PRESENTATION_INPUT_MOUSE_RIGHT_UP = 8,
    // A host event, not raw input: a scenario's +iface console line set the interface type to a (0 left click, 1 right click).
    PRESENTATION_INPUT_INTERFACE_TYPE = 9,
    // A host event, not raw input: something other than the module (a scenario's console line with the cheat code of docs/commands.md section 3) set bit 0x2 of uiOptionFlags, which allows debug keys, to a (1 set, 0 clear).
    PRESENTATION_INPUT_DEBUG_KEYS = 10,
    // A host event, not raw input: the window's close request, delivered while a battle is on; a and b are 0. At any other time the host ends the session.
    PRESENTATION_INPUT_CLOSE = 11,
    // A host event, not raw input: the track the module asked MusicCalls.PlayTrack to play has ended, or the fade the module asked for with MusicCalls.SetCategory has ended, with the gap that follows a fade to category 0 (one input for the two); a is the number of the track that ended (0 when none was playing), b is 0. The module answers with PlayTrack when it wants another.
    PRESENTATION_INPUT_TRACK_END = 12,
    // A host event, not raw input (since 1.20): the console's MusicMode command set the music's category to a, the console line's value unchecked; b is 0. The module asks MusicCalls.SetCategory for a value from 0 to 4 as 3.1c does and drops any other.
    PRESENTATION_INPUT_MUSIC_MODE = 13,
    // A host event, not raw input (since 1.20): the console's CDPlay command asked for track a, the console line's value unchecked (0 picks the next track); b is 0. The module asks as 3.1c does and drops a track outside 1 to MusicCalls.TrackCount.
    PRESENTATION_INPUT_MUSIC_PLAY = 14,
    // A host event, not raw input (since 1.20): the console's CDStop command stopped the music; a and b are 0. The module asks MusicCalls.StopMusic.
    PRESENTATION_INPUT_MUSIC_STOP = 15
};

// The commands the presentation module may send, the interface's events of docs/commands.md section 8; each is the event kind of the owning interface.
enum PresentationCommandKind {
    // A control group key (Ctrl and a digit) puts the selected units in a squad (AiSetSquad).
    PRESENTATION_COMMAND_AI_SET_SQUAD = AI_SET_SQUAD,
    // The share dialog shares the map with a player.
    PRESENTATION_COMMAND_LOS_RADAR_SHARE_MAP = LOS_RADAR_SHARE_MAP,
    // The self-destruct key cancels the count of a unit that is counting down.
    PRESENTATION_COMMAND_ORDERS_CANCEL = ORDERS_CANCEL,
    // A build site placed from the build menu (OrdersGroupCommand).
    PRESENTATION_COMMAND_ORDERS_GROUP_BUILD = ORDERS_GROUP_BUILD,
    // A click order, a command key, a minimap order or the self-destruct key: one group command for the whole selection (OrdersGroupCommand).
    PRESENTATION_COMMAND_ORDERS_GROUP_COMMAND = ORDERS_GROUP_COMMAND,
    // A click on a unit type of the build menu of a factory.
    PRESENTATION_COMMAND_ORDERS_QUEUE_BUILD = ORDERS_QUEUE_BUILD,
    // The score panel closes a gap in the players' ranks.
    PRESENTATION_COMMAND_PLAYERS_COMPACT_RANKS = PLAYERS_COMPACT_RANKS,
    // The share dialog gives a unit to a player.
    PRESENTATION_COMMAND_PLAYERS_GIVE_UNIT = PLAYERS_GIVE_UNIT,
    // The quit dialog, or the dialog a defeated player gets, leaves the game.
    PRESENTATION_COMMAND_PLAYERS_LEAVE_GAME = PLAYERS_LEAVE_GAME,
    // The debug hotkey that fills every player's stores.
    PRESENTATION_COMMAND_PLAYERS_SET_STORE = PLAYERS_SET_STORE,
    // The in-game Control dialog's Watching button sets or clears the local player's Watching flag, and the core tells the other machines.
    PRESENTATION_COMMAND_PLAYERS_SET_WATCHING = PLAYERS_SET_WATCHING,
    // The share dialog transfers metal or energy to a player.
    PRESENTATION_COMMAND_PLAYERS_TRANSFER = PLAYERS_TRANSFER,
    // The debug hotkey that makes the unit under the cursor forget its attacker.
    PRESENTATION_COMMAND_UNITS_FORGET_ATTACKER = UNITS_FORGET_ATTACKER
};

// The most player slots a match has, the skirmish menu's ten.
#define PRESENTATION_MAX_PLAYERS 10
// The bytes of PresentationLoad.map, the null padding included.
#define PRESENTATION_MAP_NAME 256

// The game type of a match (the game_type key of docs/scenario-format.md, section 3.1).
enum PresentationGameType {
    // One mission of a campaign.
    PRESENTATION_GAME_TYPE_CAMPAIGN = 1,
    // A skirmish.
    PRESENTATION_GAME_TYPE_SKIRMISH = 2,
    // The multiplayer rules.
    PRESENTATION_GAME_TYPE_MULTIPLAYER = 3
};

// Who plays a slot of a match (the player<N>.controller key of docs/scenario-format.md, section 3.2).
enum PresentationController {
    // The slot is open: no player is set up in it, and its other fields are not read.
    PRESENTATION_CONTROLLER_OPEN = 0,
    // A computer player.
    PRESENTATION_CONTROLLER_AI = 1,
    // A human player.
    PRESENTATION_CONTROLLER_HUMAN = 2
};

// How the players are placed on the map (the start_positions key of docs/scenario-format.md, section 3.1).
enum PresentationStartPositions {
    // Player N starts at start position N.
    PRESENTATION_START_POSITIONS_FIXED = 0,
    // The start positions are shuffled.
    PRESENTATION_START_POSITIONS_RANDOM = 1
};

// What the frame says of the match, whoever started it (the matchEvent field of the frame input).
enum PresentationMatchEvent {
    // Nothing changed: the menus go on, or the match goes on.
    PRESENTATION_MATCH_NONE = 0,
    // A match has loaded: this is its first frame and the view is its own; the module started it with StartMatch, or the run began in it (a test-mode scenario that does not start at the menus), and the event is the same.
    PRESENTATION_MATCH_LOADED = 1,
    // The match ended during the ticks of this frame, however it began; the module stays loaded, in its menus when the run goes on; a test-mode run ends after this frame unless its scenario has `after_end`; the events of the removal of the match's units that follows come in the first frame drawn after it, the next in game types 1 and 2.
    PRESENTATION_MATCH_ENDED = 2
};

// One slot of a match: the player<N>.* keys of the setup log (docs/scenario-format.md, sections 3.2 and 3.6).
struct PresentationPlayer {
    // A PresentationController; the fields below are read only when the slot is not open.
    int controller;
    // The side's name in the game's side data, any case.
    const char* side;
    // The ally group, 0 to 4 for a team and 5 for none.
    int team;
    // The colour index, 0 to 9.
    int color;
    // The starting metal.
    int metal;
    // The starting energy.
    int energy;
};

// A match the frontend starts: every key of the setup log (docs/scenario-format.md, section 3.6) as a field, with the value the key takes and never left out; the host writes the log from it.
struct PresentationMatch {
    // A PresentationGameType.
    int gameType;
    // The campaign file's name without its extension; read under the campaign game type only.
    const char* campaign;
    // The map's name, or under the campaign game type the mission's name in the campaign.
    const char* map;
    // The computer players' difficulty, 0 to 2.
    int difficulty;
    // 1 when the match ends with a commander's death.
    int commanderDeath;
    // 1 when the terrain is blacked out until explored.
    int mapping;
    // 1 when line of sight is on.
    int lineOfSight;
    // The line of sight type, 0 or 1.
    int losType;
    // A PresentationStartPositions.
    int startPositions;
    // The number of slots, 2 to 10; not read under the campaign game type, where the mission decides.
    int playerSlots;
    // The slot whose view the game shows.
    int localPlayer;
    // The slots, from slot 0; only the first playerSlots are read.
    PresentationPlayer players[PRESENTATION_MAX_PLAYERS];
};

// The build menu page bits of a unit that a loaded saved game restores.
struct PresentationPageBits {
    // The unit's index, ViewUnit.id.
    int unit;
    // The unit's build menu page bits, bits 22 to 25 of its flags shifted down to bit 0.
    int bits;
};

// What the module is loaded with, for a session of the menus and the matches it starts.
struct PresentationLoad {
    // The seed of the presentation random stream, the scenario's view_seed; the module draws the view stream from it, and nothing else in its state is random.
    int viewSeed;
    // The width of the display in pixels.
    int width;
    // The height of the display in pixels.
    int height;
    // The seed of the C runtime's load stream, the scenario's crt_seed, from which the explosions' shadow pictures are drawn.
    int crtSeed;
    // 1 when the session starts in a match loaded from a saved game, which gives cameraX and cameraZ; otherwise 0.
    int fromSave;
    // The camera scroll x in pixels of the map that the saved game holds; 0 when fromSave is 0.
    int cameraX;
    // The camera scroll z in pixels of the map that the saved game holds; 0 when fromSave is 0.
    int cameraZ;
    // The map's name, as the scenario's map key spells it (for a session that starts in a saved game, the map the saved game names) and the terrain item names it, the bytes after it zero; empty for a session that starts at the menus.
    char map[PRESENTATION_MAP_NAME];
    // The interface type the session starts with, the game's setting: 0 left click, 1 right click.
    int interfaceType;
    // The number of entries of pageBits: the live units of the saved game when fromSave is 1, otherwise 0.
    int pageBitCount;
    // The build menu page bits of each live unit of the saved game, in unit order; read-only, and null when pageBitCount is 0.
    const PresentationPageBits* pageBits;
    // The match's difficulty: 0, 1 or 2, the setting of the scenario's setup or of the saved game; 0 for a session that starts at the menus. A mission's features are placed from the schema its file offers for it.
    int difficulty;
    // The viewed player's side, as its position in the game's side data (0 to 4, the order PresentationPlayer.side names are looked up in); 0 for a session that starts at the menus, where the module knows it from its own StartMatch record. It decides the layout layer of the in-game interface and the light bars.
    int side;
    // 1 when debug keys are allowed at load (bit 0x2 of uiOptionFlags): set by a scenario's debug_keys 1, otherwise the registry's value; later changes from outside the module come as PRESENTATION_INPUT_DEBUG_KEYS.
    int debugKeys;
};

// One raw input event, delivered to the frame that follows the tick it is queued at.
struct PresentationInputEvent {
    // A PresentationInputKind.
    int kind;
    // The first detail of the kind: a virtual-key code, a character or a window x.
    int a;
    // The second detail of the kind: a window y, otherwise 0.
    int b;
};

// One sim event of a tick since the last frame, in the order the ticks ran.
struct PresentationEvent {
    // The tick counter when the event was raised: one of the frame's ticks; tick - steps of the frame input for an event raised between two frames, before the frame's ticks ran; 0 for the match load's; the tick that ended the match for the match-end removal's.
    int tick;
    // The event, as the view's messages hold it.
    ViewMessage message;
};

// One radar snapshot of a tick since the last frame: the record docs/sim-events.md gives for its kind, which the arena offset of the sim event names.
struct PresentationRadar {
    // The tick that raised it, 0 for the match load.
    int tick;
    // SIM_EVENT_RADAR_UNITS or SIM_EVENT_RADAR_MAPPED.
    int kind;
    // The number of bytes of the snapshot.
    int size;
    // The snapshot's bytes; read-only.
    const unsigned char* bytes;
};

// The pose a tick left a unit's model in: the turn it was posed at inside the tick (the sweet-spot query, a piece blown off, a script's effect), which the next draw compares with the unit's turn.
struct PresentationPose {
    // The tick that posed it.
    int tick;
    // The unit's index in the unit table, as the view gives it.
    int unit;
    // The turn the model was posed at: the unit's bank, heading and pitch at that moment, 16-bit angles.
    short bank;
    // The heading the model was posed at.
    short heading;
    // The pitch the model was posed at.
    short pitch;
    // 1 when the tick also dropped the model's kept picture, so the next draw makes it anew; otherwise 0.
    short dropped;
};

// Everything a frame is a function of: the view at the end of the frame's last tick, the sim events and the raw input since the last frame, and the frame time.
struct PresentationFrameInput {
    // The frame's number, from 1 for the first frame the run draws.
    int frame;
    // The tick counter when the frame is drawn, 0 before the first tick.
    int tick;
    // The game ticks run since the frame before; the stepped animations and the particles advance by this many steps.
    int steps;
    // The number of input events.
    int inputCount;
    // The input events, in the order they were queued; read-only.
    const PresentationInputEvent* inputs;
    // The number of sim events.
    int eventCount;
    // The sim events raised since the last frame, in order, every kind that reaches the viewer (the match load's, with tick 0, in the first frame after the load, before any view; the match-end removal's, with the tick that ended the match, in the first frame drawn after the removal); a radar event's first argument is the index of its snapshot in radar; read-only.
    const PresentationEvent* events;
    // The view at the end of the frame's last tick, or null while no match is loaded; read-only, and valid only while Frame runs.
    const PlayerView* view;
    // A PresentationMatchEvent: LOADED on the first frame of any match, ENDED on the frame whose ticks end it, otherwise NONE.
    int matchEvent;
    // The number of radar snapshots.
    int radarCount;
    // The radar snapshots of the radar events, in the order of those events; read-only.
    const PresentationRadar* radar;
    // The number of poses.
    int poseCount;
    // The poses the ticks since the last frame left, at most one for each unit and tick, in tick order and then unit order; read-only.
    const PresentationPose* poses;
    // The clock units (1/30 s) since the frame before: 0 in every test-mode frame; a live host passes 0 at the session's first Frame call and then the change in its clock's reading, counted in whole units, since its last Frame call, so parts of a unit carry into a later frame's count and are never dropped (1 a frame at 30 Hz, 0 and 1 by turns at 60 Hz); the camera scrolls by min(scrollSpeed * frameTime, 128) pixels a pass on arrow and edge input, except by 0 at a match's first battle frame and at the frame after a screenshot, whose frame time the music clock still counts, since from the session's first frame with time it adds every frame's frameTime (docs/presentation-interface.md, section 4, "The battle's mood"; no stored run judges it, test-mode frameTime being 0).
    int frameTime;
};

// How a model is drawn from its kept picture (the cache field of the display log's model item).
enum DisplayModelCache {
    // There is no kept picture.
    DISPLAY_MODEL_CACHE_NONE = 0,
    // The picture is drawn anew this frame.
    DISPLAY_MODEL_CACHE_FRESH = 1,
    // The kept picture is drawn.
    DISPLAY_MODEL_CACHE_KEPT = 2
};

// Bits of DisplayModelItem.draw, how a model is drawn; no bit is the display log's "-".
enum DisplayModelDraw {
    // A structure: drawn from its kept picture, with its own shadow.
    DISPLAY_MODEL_DRAW_STRUCTURE = 1,
    // Moving, or a structure that is active.
    DISPLAY_MODEL_DRAW_MOVING = 2,
    // Drawn as the viewing player's own.
    DISPLAY_MODEL_DRAW_OWN = 4,
    // Drawn against the ground's depth.
    DISPLAY_MODEL_DRAW_DEPTH = 8,
    // Its shadow is drawn below the sea's level too.
    DISPLAY_MODEL_DRAW_SEA_SHADOW = 16,
    // No shadow.
    DISPLAY_MODEL_DRAW_NO_SHADOW = 32,
    // Its shadow is the model's silhouette less the pixels of depth byte 125 or less, whatever the sea's level; a finished model without DISPLAY_MODEL_DRAW_DEPTH has the whole silhouette.
    DISPLAY_MODEL_DRAW_WATER_SHADOW = 64,
    // No outline shadow.
    DISPLAY_MODEL_DRAW_NO_OUTLINE = 128,
    // A kept picture with no shadow picture: the shadow is made from this item's pose.
    DISPLAY_MODEL_DRAW_NEW_SHADOW = 256,
    // With NEW_SHADOW: making the shadow took the kept picture's room, so the kept picture is made again from this item's pose.
    DISPLAY_MODEL_DRAW_NEW_PICTURE = 512,
    // A structure while the shading option is off: its pictures made since the option changed have no shading.
    DISPLAY_MODEL_DRAW_NO_SHADING = 1024,
    // A structure while the anti-alias option is off: its pictures made since the option changed are not anti-aliased.
    DISPLAY_MODEL_DRAW_NO_ANTI_ALIAS = 2048
};

// What a model is drawn for (the kind of DisplayModelItem.key).
enum DisplayModelKey {
    // A unit; the key number is the unit's number.
    DISPLAY_MODEL_KEY_UNIT = 0,
    // A feature; the key number is the feature's spot on the map.
    DISPLAY_MODEL_KEY_FEATURE = 1
};

// One piece of a model drawn by the Model and Cargo calls, in the order of the model's script.
struct DisplayModelPiece {
    // The piece's name, a string of at most 31 characters ended by a 0, in the 32 bytes.
    char name[32];
    // The piece's state: 1 shown, 2 drawn in the player's colour, 4 lit.
    int flags;
    // The turn about x in units of 65536 to the full turn.
    int turnX;
    // The turn about y.
    int turnY;
    // The turn about z.
    int turnZ;
    // The move along x from the piece's place in the model, 16.16 fixed point.
    int moveX;
    // The move along y.
    int moveY;
    // The move along z.
    int moveZ;
};

// A unit or a feature drawn from its 3D model, the fields of the display log's model item.
struct DisplayModelItem {
    // The unit or feature type, lower case, ended by a 0.
    const char* type;
    // The model's 3DO file name without directory or extension, lower case.
    const char* model;
    // Where the model's origin is on the target: x.
    int x;
    // Where the model's origin is on the target: y.
    int y;
    // The position in the world, 16.16 fixed point: x.
    int wx;
    // The position in the world: y, the height.
    int wy;
    // The position in the world: z.
    int wz;
    // The turn about x in units of 65536 to the full turn.
    int ax;
    // The turn about y.
    int ay;
    // The turn about z.
    int az;
    // The colour index of the owning player.
    int colour;
    // How much of the unit is still to build, 0 for a finished one.
    float build;
    // 1 when the model is drawn see-through.
    int cloak;
    // The direction of the light: x, y and z.
    float light[3];
    // What the model is drawn for, which keeps its picture from frame to frame: a DisplayModelKey.
    int keyKind;
    // The unit's number, or the feature's spot, by keyKind.
    int keyNumber;
    // How the model is drawn from its kept picture: a DisplayModelCache.
    int cache;
    // How the model is drawn: DisplayModelDraw bits, 0 for none.
    int draw;
    // The number of pieces.
    int pieceCount;
    // The pieces, the last first; read-only.
    const DisplayModelPiece* pieces;
};

// What the host draws and plays for a frame: the display calls, one for each kind of item of the display list (docs/display-log.md), in the order the module makes them. A name is a NUL-terminated string spelled as the display log spells it. Hooks: none.
struct DisplayCalls {
    // Starts a frame with its number, tick and steps; the module makes it before its first item.
    void (__stdcall* FrameBegin)(int frame, int tick, int steps);
    // Ends the frame; no call after it belongs to the frame.
    void (__stdcall* FrameEnd)(void);
    // Sets the palette the frame's items name colours of: 256 entries of four bytes (red, green, blue, 0), 1024 bytes.
    void (__stdcall* Palette)(const unsigned char* entries);
    // Makes the surface called name, of width by height pixels; the target of items until TargetFree.
    void (__stdcall* TargetCreate)(const char* name, int width, int height);
    // Frees the surface called name.
    void (__stdcall* TargetFree)(const char* name);
    // Makes the target the following items draw on; "screen" is the surface of the frame.
    void (__stdcall* Target)(const char* name);
    // Sets the clip rectangle of the target, x0 y0 included and x1 y1 not.
    void (__stdcall* Clip)(int x0, int y0, int x1, int y1);
    // Gives a picture the module made: its name, size, origin offsets, transparent index and pixels row by row, one byte each.
    void (__stdcall* Picture)(const char* name, int width, int height, int xoffset, int yoffset, int transparent, const unsigned char* pixels);
    // Names the picture shown as the mouse cursor and where its origin is; a null picture shows none.
    void (__stdcall* Cursor)(const char* picture, int x, int y);
    // The sprite item: the picture with its transparent index left out, its origin at x y.
    void (__stdcall* Sprite)(const char* picture, int x, int y);
    // The sprite_opaque item: the picture with every pixel copied.
    void (__stdcall* SpriteOpaque)(const char* picture, int x, int y);
    // The sprite_blend item: the picture mixed with what is under it through the palette's blend table.
    void (__stdcall* SpriteBlend)(const char* picture, int x, int y);
    // The sprite_gray item: what is under the picture's opaque pixels turned gray.
    void (__stdcall* SpriteGray)(const char* picture, int x, int y);
    // The sprite_shadow item: what is under the picture darkened by the light table row each of its pixels selects.
    void (__stdcall* SpriteShadow)(const char* picture, int x, int y);
    // The sprite_lit item: the picture through a row of the palette's light table.
    void (__stdcall* SpriteLit)(const char* picture, int x, int y, int row);
    // The sprite_erase item: colour 0 on every other opaque pixel of the picture, those whose x plus y has the parity.
    void (__stdcall* SpriteErase)(const char* picture, int x, int y, int parity);
    // The lens item: what is under the picture, moved by the displacement map the picture holds.
    void (__stdcall* Lens)(const char* picture, int x, int y);
    // The quad item: the picture mapped onto the quadrilateral of four corners (eight integers, x then y of each); source is the quadrilateral of the picture mapped (eight integers) or null for the whole picture.
    void (__stdcall* Quad)(const char* picture, const int* corners, const int* source);
    // The blit item: all of the target source copied with its top left corner at x y.
    void (__stdcall* Blit)(const char* source, int x, int y);
    // The copy item: the rectangle sx0 sy0 to sx1 sy1 (both included) of the target source copied to x y.
    void (__stdcall* Copy)(const char* source, int sx0, int sy0, int sx1, int sy1, int x, int y);
    // The clear item: every pixel of the target set to the colour.
    void (__stdcall* Clear)(int colour);
    // The fill item: every pixel of the rectangle x0 y0 to x1 y1 (x1 and y1 not included) set to the colour.
    void (__stdcall* Fill)(int x0, int y0, int x1, int y1, int colour);
    // The fade item: every pixel of the rectangle through the shade table (level below 0) or the light table (level 0 or more).
    void (__stdcall* Fade)(int x0, int y0, int x1, int y1, int level);
    // The gray item: every pixel of the rectangle through the palette's gray table.
    void (__stdcall* Gray)(int x0, int y0, int x1, int y1);
    // The dither item: colour 0 on every other pixel of the rectangle, those whose x plus y has the phase's parity.
    void (__stdcall* Dither)(int x0, int y0, int x1, int y1, int phase);
    // The outline item: the edges of the rectangle rx0 ry0 to rx1 ry1 (both included) in the colour.
    void (__stdcall* Outline)(int rx0, int ry0, int rx1, int ry1, int colour);
    // The outline_lit item: the same edges through a row of the light table.
    void (__stdcall* OutlineLit)(int rx0, int ry0, int rx1, int ry1, int row);
    // The line item: a line from a to b, both ends included.
    void (__stdcall* Line)(int ax, int ay, int bx, int by, int colour);
    // The pixel item: one pixel.
    void (__stdcall* Pixel)(int x, int y, int colour);
    // The circle item: a circle about x y.
    void (__stdcall* Circle)(int x, int y, int radius, int colour);
    // The circle_dashed item: a circle of dashes dashes, the first at step start.
    void (__stdcall* CircleDashed)(int x, int y, int radius, int colour, int dashes, int start);
    // The polygon item: a filled polygon of count corners, each two integers x then y.
    void (__stdcall* Polygon)(int colour, const int* corners, int count);
    // The text item: a string in the font with its top left corner at x y, glyph pixels in fore, their outline in back, and the colour key left out.
    void (__stdcall* Text)(const char* font, int fore, int back, int key, int x, int y, const char* text);
    // The pixels item: the pixels of the rectangle with its top left corner at x0 y0 set to those of the picture, written without a drawing item.
    void (__stdcall* Pixels)(int x0, int y0, const char* picture);
    // The terrain item: the map's tiles in the rectangle x0 y0 to x1 y1, with the map position sx sy at its top left corner; map is the map's name.
    void (__stdcall* Terrain)(const char* map, int sx, int sy, int x0, int y0, int x1, int y1);
    // The model item: a unit or a feature drawn from its 3D model.
    void (__stdcall* Model)(const DisplayModelItem* item);
    // The cargo item: a unit a transport carries, drawn right after the transport's model.
    void (__stdcall* Cargo)(const DisplayModelItem* item);
    // The projectile item: a piece of a 3D model, its offset from the camera's view of the world (16.16 fixed point) and its turn; hasTurn 0 for a turn left unset.
    void (__stdcall* Projectile)(const char* piece, int ox, int oy, int oz, int hasTurn, int ax, int ay, int az);
    // The debris item: a piece of a unit's model thrown whole, in the colour of the unit's player.
    void (__stdcall* Debris)(const char* piece, int colour, int ox, int oy, int oz, int ax, int ay, int az);
    // The shard item: a box made from one face of a piece, its eight corners (24 integers, x y z of each, 16.16 fixed point) about its centre; the faces are drawn with the picture, or, when picture is null, in the palette colour.
    void (__stdcall* Shard)(const char* picture, int colour, int ox, int oy, int oz, int ax, int ay, int az, const int* corners);
    // Makes the picture called name from the rectangle sx0 sy0 to sx1 sy1 (both included) of the target source as drawn so far, with origin offsets 0 and transparent index 0.
    void (__stdcall* PictureFromTarget)(const char* name, const char* source, int sx0, int sy0, int sx1, int sy1);
};

// What the host plays for a frame: the sound requests of the sound log (docs/sound-log.md), in the order the module makes them. A name is the logical name of a sound or a file name. Hooks: none.
struct SoundCalls {
    // The play request: a one-shot sound of the table, at volume (hundredths of a decibel of attenuation) and, when hasPos is 1, at the position x y z.
    void (__stdcall* Play)(const char* name, int volume, int hasPos, int x, int y, int z);
    // The loop request: a looping sound of the table, with the fields of Play.
    void (__stdcall* Loop)(const char* name, int volume, int hasPos, int x, int y, int z);
    // The play_file request: a sound file played from disk at volume.
    void (__stdcall* PlayFile)(const char* name, int volume);
    // The wav request: a one-shot sound on the plain system sound path.
    void (__stdcall* Wav)(const char* name);
    // The wav_loop request: a looping sound on the plain system sound path.
    void (__stdcall* WavLoop)(const char* name);
    // The wav_file request: a sound file played from disk on the plain system sound path.
    void (__stdcall* WavFile)(const char* name);
    // The stop_all request: stops every sound that is playing.
    void (__stdcall* StopAll)(void);
    // The stop_stream request: stops the music stream.
    void (__stdcall* StopStream)(void);
};

// What the host records of the interface's own state: the UI log's records (docs/ui-log.md) as plain values, which the host formats, and the requests that are not commands. Hooks: none.
struct InterfaceCalls {
    // The scroll record of a tick: the camera scroll in pixels of the map at the end of that tick; a frame that spans several steps steps its camera once for each, and makes the call for the match's first tick (1, or the saved tick plus 1 for a loaded game) and for each tick where the scroll differs from the last call.
    void (__stdcall* Scroll)(int tick, int x, int z);
    // The view record of a tick: the number of draws made so far from the view random stream, counted from the start of the run, at the end of that tick; made for each tick of the frame where it differs from the last call, the first compared with 0.
    void (__stdcall* View)(int tick, int draws);
    // The select record: the local player's selected units, count indices; the host writes them in ascending order, so the module may pass them in any order. The host stamps it with the tick of the frame.
    void (__stdcall* Select)(int count, const int* units);
    // The group record: control group n was made, with the count units now in it, passed as Select passes them.
    void (__stdcall* Group)(int n, int count, const int* units);
    // The groupsel record: control group n was recalled, with the count units that were in it before the selection changed, passed as Select passes them.
    void (__stdcall* Groupsel)(int n, int count, const int* units);
    // Asks the driver to pause the game (paused 1) or to run it again (paused 0); the driver, not the module, decides whether ticks run (docs/commands.md, section 8).
    void (__stdcall* Pause)(int paused);
    // Runs a chat line that starts with + as a console line: the core parses it and publishes the events it makes as the interface's (docs/commands.md, section 3); any other chat line is not sent.
    void (__stdcall* Console)(const char* line);
    // Asks the core to start a match from the setup; returns 0 when it is accepted, and 1 when the host refuses it and changes nothing: while a match is loaded (the menus are the only place a match starts), or for a map or side it has no data for, or fewer start positions than slots; the match loads before a later frame, which says so in its matchEvent.
    int (__stdcall* StartMatch)(const PresentationMatch* match);
    // Asks the driver to set the game speed (1 to 20, 10 the normal speed); the driver clamps it to that range, sets the view's gameSpeed and effectiveGameSpeed from the next frame that runs a tick and tells the other machines, and writes no chat line: the module prints its own (docs/commands.md, section 8). The host writes the UI log's speed record with the speed after that clamp.
    void (__stdcall* Speed)(int speed);
    // Sets the game speed back to speed (1 to 20) as the options menu's Cancel does: as Speed, but with no speed record, no chat line and nothing told to the other machines.
    void (__stdcall* RestoreSpeed)(int speed);
    // Asks the core to end the loaded match before the game's own rules do, as 3.1c's exit question does on Yes with the main-menu intent: every unit of the match is removed, and the session goes on in the menus. A leave is not an end by play: no frame says PRESENTATION_MATCH_ENDED for it. The host ignores it while no match is loaded.
    void (__stdcall* LeaveMatch)(void);
    // Asks whether the platform's graphics runtime is too old for the game: returns 1 when it is, which the main menu's first opening answers with a warning box, and 0 when it is not; the answer does not change during a run.
    int (__stdcall* GraphicsRuntimeTooOld)(void);
};

// What the host delivers to the simulation for the module. Hooks: none.
struct CommandCalls {
    // Publishes an event of a PresentationCommandKind, a payload of size bytes that starts with its interface's event header, as the interface's event; the host refuses any other kind and a size other than the sizeof of the kind's payload struct (docs/module-abi.md, section 17), and delivers the event at once, since the module runs while no tick does.
    void (__stdcall* Send)(const void* event, unsigned int size);
};

// What the host plays of the music and the briefing narration: 3.1c's music category and track picks, its stops, pauses and volume, and its narration requests, as the sound log records them (docs/sound-log.md); the fades and the gaps between tracks are the host's, on the wall clock. Hooks: none.
struct MusicCalls {
    // Returns the number of tracks the module may pick from, 0 to 99 (a disc holds at most 99), numbered 1 to that count from the host's first audio track; 0 when the host plays no music, and 0 for the whole of a session that starts in a match. The answer does not change during a run, a device change included (the device is the host's); the gate's host answers 16, and 0 in a session that starts in a match.
    int (__stdcall* TrackCount)(void);
    // Returns 1 when a track the module asked for is still playing, 0 when none is; the gate's host plays nothing, as a test-mode run's does, and answers 0.
    int (__stdcall* Playing)(void);
    // The music_category request: the music's category is now category (0 a battle's calm mood, 1 its busy mood, 2 and 3 the console's MusicMode values, 4 the menus and the end of a match); when fade is 1 the host fades out the track that plays, waits out the gap that follows a fade to category 0, and then sends one PRESENTATION_INPUT_TRACK_END for the fade and its gap (every host does, the gate's host on its frame clock), and when it is 0 it changes nothing it plays; a fade asked for while the host's earlier fade or gap still runs replaces it, and only the new fade's end is sent. Where 3.1c would fade but the old category is 4 or the module's earlier fade is in progress, fade is 0 and the module picks the next track at once. The module's fade is in progress from the call with fade 1 until its PRESENTATION_INPUT_TRACK_END, or until 3.1c ends its own with no input: at a change that gives fade 0 and picks at once, and at a stop (StopMusic, or a pick in which 3.1c stops its track).
    void (__stdcall* SetCategory)(int category, int fade);
    // The music_track request: plays track (1 to TrackCount, track 1 being the host's first audio track) from its start and sends PRESENTATION_INPUT_TRACK_END when it ends; the host refuses any other track.
    void (__stdcall* PlayTrack)(int track);
    // The narration request: streams the briefing narration file name (a path of the game's data, at most 255 bytes) after the host's own short delay; the stop_stream request of SoundCalls ends it.
    void (__stdcall* StartNarration)(const char* name);
    // The music_stop request (since 1.19): stops the track that plays, if any, and ends a fade or gap in progress; no PRESENTATION_INPUT_TRACK_END follows, and the next track plays only when the module asks for one.
    void (__stdcall* StopMusic)(void);
    // The music_pause request (since 1.19): pauses the track that plays where it is; no PRESENTATION_INPUT_TRACK_END comes while it is paused.
    void (__stdcall* PauseMusic)(void);
    // The music_resume request (since 1.19): plays the paused track on from where PauseMusic left it, and sends PRESENTATION_INPUT_TRACK_END when it ends.
    void (__stdcall* ResumeMusic)(void);
    // The music_volume request (since 1.19): sets the music's volume to volume, the options' music volume (0 silent to 64 full), at once; a later fade starts from it, and the host refuses a volume outside 0 to 64.
    void (__stdcall* SetMusicVolume)(int volume);
};

// The entries of a presentation module: the one module of the battle view, the in-game interface, the frontend and the sound, which the core loads and calls once for each frame it draws. It reads the simulation only through the view and keeps its state in its own memory, outside the state block.
struct PresentationEntries {
    // Starts the module for a session with its load record, and returns 0 when it is ready; outside the tick. Hooks: none.
    int (__stdcall* Load)(const PresentationLoad* load);
    // Draws one frame: reads the input record, calls DisplayCalls, SoundCalls, MusicCalls and CommandCalls, and returns 0 when the session goes on or 1 when the module is done; the display list, the sounds, the commands and the interface calls it made are the frame's whole result. Hooks: none.
    int (__stdcall* Frame)(const PresentationFrameInput* input);
    // Ends the session and frees what the module holds, outside the tick. Hooks: none.
    void (__stdcall* Shutdown)(void);
};

#endif
