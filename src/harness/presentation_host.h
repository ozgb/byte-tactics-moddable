#ifndef PRESENTATION_HOST_H
#define PRESENTATION_HOST_H

#include <stdio.h>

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

#define PH_HEADER_BYTES 20300
#define PH_PAGE_BITS_MAX 5001
#define PH_MAP_NAME 256

struct PhHeader {
    unsigned difficulty;
    unsigned side;
    unsigned viewSeed;
    unsigned width;
    unsigned height;
    unsigned crtSeed;
    unsigned fromSave;
    int cameraX;
    int cameraZ;
    char map[PH_MAP_NAME];
    unsigned interfaceType;
    unsigned debugKeys;
    unsigned pageBitCount;
    PresentationPageBits pageBits[PH_PAGE_BITS_MAX];
};

void PhReadHeader(const unsigned char* data, PhHeader* header);

struct PhFrameRecord {
    int frame;
    int tick;
    int steps;
    int matchEvent;
    int mode;
    unsigned inputCount;
    unsigned eventCount;
    unsigned radarCount;
    unsigned poseCount;
    PresentationInputEvent inputs[PH_MAX_INPUTS];
    PresentationEvent* events;
    PresentationRadar* radar;
    PresentationPose* poses;
    const unsigned char* view;
    unsigned viewSize;
};

struct PhReader {
    FILE* file;
    unsigned size;
    unsigned at;
    int expect;
    PhHeader header;
    unsigned char* view;
    unsigned viewSize;
    int hasView;
    PresentationEvent* events;
    PresentationRadar* radar;
    unsigned radarCapacity;
    unsigned* radarAt;
    unsigned char* radarBytes;
    unsigned radarBytesCapacity;
    PresentationPose* poses;
    unsigned poseCapacity;
};

int PhReaderOpen(PhReader* reader, FILE* file, unsigned size, const char** error);
int PhReaderNext(PhReader* reader, PhFrameRecord* out, const char** error);
void PhReaderClose(PhReader* reader);

int PhViewDeserialize(const unsigned char* serialised, unsigned size, PlayerView* out, const char** error);

struct PhSinks {
    void (*Fail)(const char* text);
    void (*Sound)(unsigned tick, const char* kind, const char* name, const int* volume, const int* position);
    void (*UiInput)(unsigned tick, int kind, int a, int b);
    void (*UiScroll)(unsigned tick, int x, int z);
    void (*UiView)(unsigned tick, unsigned draws);
    void (*UiUnits)(unsigned tick, const char* kind, int group, unsigned count, const int* units);
    void (*Command)(unsigned tick, const void* event, unsigned size);
    void (*Log)(const char* text);
    void (*FrameBegin)(const PhFrameRecord* record);
    void (*FrameEnd)(const PhFrameRecord* record);
    const char* (*SideName)(int side);
    void (*UiSpeed)(unsigned tick, int speed);
};

void PhSetSinks(const PhSinks* sinks);
void PhSetFrameTick(unsigned tick);

void PhSetSoundTick(int tick);

void PhSoundPlay(const char* name, int volume, int hasPos, int x, int y, int z);
void PhSoundLoop(const char* name, int volume, int hasPos, int x, int y, int z);
void PhSoundPlayFile(const char* name, int volume);
void PhSoundWav(const char* name);
void PhSoundWavLoop(const char* name);
void PhSoundWavFile(const char* name);
void PhSoundStopAll(void);
void PhSoundStopStream(void);

int PhMusicTrackCount(void);
int PhMusicPlaying(void);
int PhMusicSetCategory(int category, int fade);
int PhMusicPlayTrack(int track);
void PhMusicStartNarration(const char* name);
void PhMusicStop(void);
void PhMusicPause(void);
void PhMusicResume(void);
int PhMusicSetVolume(int volume);

void PhInterfaceScroll(int tick, int x, int z);
void PhInterfaceView(int tick, int draws);
void PhInterfaceSelect(int count, const int* units);
void PhInterfaceGroup(int n, int count, const int* units);
void PhInterfaceGroupsel(int n, int count, const int* units);
void PhInterfacePause(int paused);
void PhInterfaceConsole(const char* line);
int PhInterfaceStartMatch(const PresentationMatch* match);
void PhInterfaceSpeed(int speed);
void PhInterfaceRestoreSpeed(int speed);
void PhInterfaceLeaveMatch(void);
int PhInterfaceGraphicsRuntimeTooOld(void);
void PhSetExpectedSetup(const char* digest);
const char* PhSetupWritten(void);
unsigned PhSetupDigest(const char* text);

const char* PhCommandSend(const void* event, unsigned size);

const char* PhFeedDone(void);

struct PhFeed {
    void* state;
    const char* (*begin)(void* state, const PresentationFrameInput* input);
    const char* (*end)(void* state);
    const char* (*finish)(void* state);
    void (*close)(void* state);
};

void PhSetDisplayLine(int (*line)(const char* line));
int PhHasDisplayLine(void);

void PhSetDisplayScan(void (*scan)(const char* line));

void PhSetDisplayInterface(void (*items)(const char* ordinals));

PhFeed* PhNativeFeedOpen(const char* directory, const char** error);

const char* PhRun(FILE* file, unsigned size, PhFeed* feed, unsigned* frames);

#endif
