#ifndef PRESENTATION_HOST_H
#define PRESENTATION_HOST_H

#include "../../interfaces/presentation.h"

enum {
    PH_MAX_INPUTS = 256,
    PH_MAX_EVENTS = 16 * VIEW_MAX_MESSAGES
};

enum PhViewMode {
    PH_VIEW_NONE = 0,
    PH_VIEW_WHOLE = 1,
    PH_VIEW_DELTA = 2,
    PH_VIEW_SAME = 3
};

struct PhHeader {
    unsigned viewSeed;
    unsigned width;
    unsigned height;
};

struct PhFrameRecord {
    int frame;
    int tick;
    int steps;
    int matchEvent;
    int mode;
    unsigned inputCount;
    unsigned eventCount;
    PresentationInputEvent inputs[PH_MAX_INPUTS];
    PresentationEvent* events;
    const unsigned char* view;
    unsigned viewSize;
};

struct PhReader {
    const unsigned char* data;
    unsigned size;
    unsigned at;
    int expect;
    PhHeader header;
    unsigned char* view;
    unsigned viewSize;
    int hasView;
    PresentationEvent* events;
};

// Opens a recording held in memory (docs/presentation-recordings.md) and reads its header; returns 1, or 0 with the reason in *error.
int PhReaderOpen(PhReader* reader, const unsigned char* data, unsigned size, const char** error);
// Reads the next frame record with its view rebuilt from the whole, delta or same record; returns 1, 0 at the end of the file, or -1 with the reason in *error.
int PhReaderNext(PhReader* reader, PhFrameRecord* out, const char** error);
// Frees what the reader holds.
void PhReaderClose(PhReader* reader);

// Rebuilds a PlayerView from its serialisation S (docs/view.md, "The recorded view"), the inverse of ViewSerialize; returns 1, or 0 with the reason in *error.
int PhViewDeserialize(const unsigned char* serialised, unsigned size, PlayerView* out, const char** error);

// Where the host's calls land; the harness fills it and the host calls it with the tick of the frame unless a call carries its own.
struct PhSinks {
    // Stops the run with the text, which ends in a line feed; does not return.
    void (*Fail)(const char* text);
    // Writes one line of sound.txt: kind, a name or null, a volume or null, a position of three integers or null.
    void (*Sound)(unsigned tick, const char* kind, const char* name, const int* volume, const int* position);
    // Writes one `input` record of ui.txt from an input event of the recording.
    void (*UiInput)(unsigned tick, int kind, int a, int b);
    // Writes one `scroll` record of ui.txt.
    void (*UiScroll)(unsigned tick, int x, int z);
    // Writes one `view` record of ui.txt.
    void (*UiView)(unsigned tick, unsigned draws);
    // Writes one `select`, `group` or `groupsel` record of ui.txt; group is the control group's number, or -1 for select; units are ascending.
    void (*UiUnits)(unsigned tick, const char* kind, int group, unsigned count, const int* units);
    // Writes one `interface` line of commands.txt, stamped as the harness stamps an interface event published after the tick.
    void (*Command)(unsigned tick, const void* event, unsigned size);
    // Writes a line to the run's log.
    void (*Log)(const char* text);
    // Starts a frame of the host: the harness restarts its recorders on the first.
    void (*FrameBegin)(const PhFrameRecord* record);
    // Ends a frame of the host: the harness writes its recording echo and scope digests.
    void (*FrameEnd)(const PhFrameRecord* record);
};

// Sets the sinks every call below writes through.
void PhSetSinks(const PhSinks* sinks);
// Sets the tick the following calls stamp their records with: the tick of the frame being run.
void PhSetFrameTick(unsigned tick);

// Makes the following sound calls stamp their lines with this tick instead of the frame's; -1 goes back to the frame's tick. Only a feed that replays a native run uses it.
void PhSetSoundTick(int tick);

// The sound log's play request (docs/sound-log.md): hasPos 1 gives the position x y z.
void PhSoundPlay(const char* name, int volume, int hasPos, int x, int y, int z);
// The sound log's loop request.
void PhSoundLoop(const char* name, int volume, int hasPos, int x, int y, int z);
// The sound log's play_file request.
void PhSoundPlayFile(const char* name, int volume);
// The sound log's wav request.
void PhSoundWav(const char* name);
// The sound log's wav_loop request.
void PhSoundWavLoop(const char* name);
// The sound log's wav_file request.
void PhSoundWavFile(const char* name);
// The sound log's stop_all request.
void PhSoundStopAll(void);
// The sound log's stop_stream request.
void PhSoundStopStream(void);

// The UI log's scroll record of a tick.
void PhInterfaceScroll(int tick, int x, int z);
// The UI log's view record of a tick.
void PhInterfaceView(int tick, int draws);
// The UI log's select record, stamped with the tick of the frame; the units are written in ascending order.
void PhInterfaceSelect(int count, const int* units);
// The UI log's group record, stamped with the tick of the frame.
void PhInterfaceGroup(int n, int count, const int* units);
// The UI log's groupsel record, stamped with the tick of the frame.
void PhInterfaceGroupsel(int n, int count, const int* units);
// A pause request: written to the run's log and otherwise ignored, since a recording is never paused.
void PhInterfacePause(int paused);
// A console line: written to the run's log and otherwise ignored, since the recording holds the commands it made.
void PhInterfaceConsole(const char* line);
// A start of a match: written to the run's log and refused (returns 1), since a recording holds one match.
int PhInterfaceStartMatch(void);

// Sends an event of a PresentationCommandKind and writes it to commands.txt; returns null, or the import error text when the kind is not one or the size is not its payload's size.
const char* PhCommandSend(const void* event, unsigned size);

// What a feed's end returns when its module is done: the run stops cleanly after this frame, with no error.
extern const char PhFeedDone[];

// What a feed does with the recording, one frame at a time: begin makes the module's calls for the frame and end finishes it; each returns null, or the reason to stop.
struct PhFeed {
    // The feed's own state, passed to both.
    void* state;
    // Starts the feed's frame: makes the calls of the frame input's frame.
    const char* (*begin)(void* state, const PresentationFrameInput* input);
    // Ends the feed's frame.
    const char* (*end)(void* state);
    // Called once after the last frame: a feed that replays a native run makes the sound calls the run made after its last frame; may be null.
    const char* (*finish)(void* state);
    // Frees the feed.
    void (*close)(void* state);
};

// The display layer's hook: one line of a display list (docs/display-log.md) at a time, from `frame` to `cursor`; return 0 when taken, anything else to stop the run. It writes the host's display.txt by DlFrameEnd when it takes the `cursor` line; null until the display layer is there.
extern int (*g_phDisplayLine)(const char* line);

// The display layer's second hook: a feed that replays a native run calls it with every line of displaylist.txt before the first frame, so the layer can learn what the lines alone leave out, the sizes of surfaces; null when the layer has none.
extern void (*g_phDisplayScan)(const char* line);

// The display layer's third hook: a feed that replays a native run calls it before each frame's lines with the number of items the native run counted in the battle scope for the frame (scopes.txt), which the lines alone do not give; null when the layer has none.
extern void (*g_phDisplayBattle)(int count);

// Opens the native feeder: plays the output of a native run, the files displaylist.txt, sound.txt, ui.txt, commands.txt and scopes.txt of directory, as the calls of a stand-in module; returns null with the reason in *error on failure.
PhFeed* PhNativeFeedOpen(const char* directory, const char** error);

// Runs every frame of the recording through the feed with the sinks set; returns null when it ends, or the reason it stopped; *frames is the number of frames run.
const char* PhRun(const unsigned char* data, unsigned size, PhFeed* feed, unsigned* frames);

#endif
