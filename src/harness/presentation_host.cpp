#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "presentation_host.h"
#include "../../interfaces/ai.h"
#include "../../interfaces/los_radar.h"
#include "../../interfaces/orders.h"
#include "../../interfaces/players.h"
#include "../../interfaces/presentation.h"
#include "../../interfaces/units.h"
#include "../../interfaces/view.h"
#include "music_fade.h"
#include "view_block.h"

static const size_t kViewBytes = sizeof(PlayerView);
static const PhSinks* s_sinks = NULL;
static unsigned s_frameTick = 0;
static unsigned s_inputsWritten = 0;
static char s_error[200];
static int s_soundTick = -1;

static const char s_feedDone[] = "done";

static int (*s_displayLine)(const char* line);
static void (*s_displayScan)(const char* line);
static void (*s_displayInterface)(const char*);

const char* PhFeedDone(void)
{
    return s_feedDone;
}

void PhSetDisplayLine(int (*line)(const char* line))
{
    s_displayLine = line;
}

int PhHasDisplayLine(void)
{
    return s_displayLine != NULL;
}

void PhSetDisplayScan(void (*scan)(const char* line))
{
    s_displayScan = scan;
}

void PhSetDisplayInterface(void (*items)(const char* ordinals))
{
    s_displayInterface = items;
}

static const char* ErrorText(const char* format, unsigned a, unsigned b)
{
    sprintf(s_error, format, a, b);
    return s_error;
}

static unsigned Read32(const unsigned char* p)
{
    return (unsigned)p[0] | ((unsigned)p[1] << 8) | ((unsigned)p[2] << 16) | ((unsigned)p[3] << 24);
}

void PhReadHeader(const unsigned char* data, PhHeader* header)
{
    header->difficulty = data[6];
    header->side = data[7];
    header->viewSeed = Read32(data + 8);
    header->width = (unsigned)data[12] | ((unsigned)data[13] << 8);
    header->height = (unsigned)data[14] | ((unsigned)data[15] << 8);
    header->crtSeed = Read32(data + 16);
    header->fromSave = Read32(data + 20);
    header->cameraX = (int)Read32(data + 24);
    header->cameraZ = (int)Read32(data + 28);
    memcpy(header->map, data + 32, PH_MAP_NAME);
    header->map[PH_MAP_NAME - 1] = '\0';
    header->interfaceType = data[288];
    header->debugKeys = data[289];
    header->pageBitCount = Read32(data + 292);
    if (header->pageBitCount > PH_PAGE_BITS_MAX)
        header->pageBitCount = PH_PAGE_BITS_MAX;
    for (unsigned i = 0; i < PH_PAGE_BITS_MAX; i++) {
        const unsigned char* e = data + 296 + i * 4;
        header->pageBits[i].unit = (int)((unsigned)e[0] | ((unsigned)e[1] << 8));
        header->pageBits[i].bits = (int)((unsigned)e[2] | ((unsigned)e[3] << 8));
    }
}

static int ReadBytes(PhReader* reader, void* to, unsigned bytes)
{
    if (bytes != 0 && fread(to, 1, bytes, reader->file) != bytes)
        return 0;
    reader->at += bytes;
    return 1;
}

int PhReaderOpen(PhReader* reader, FILE* file, unsigned size, const char** error)
{
    unsigned char head[PH_HEADER_BYTES];
    memset(reader, 0, sizeof *reader);
    reader->size = size;
    if (reader->size < PH_HEADER_BYTES) {
        *error = "the file is shorter than its header";
        return 0;
    }
    if (fread(head, 1, PH_HEADER_BYTES, file) != PH_HEADER_BYTES) {
        *error = "cannot read the recording";
        return 0;
    }
    if (memcmp(head, "BTPR", 4) != 0) {
        *error = "the file does not start with BTPR";
        return 0;
    }
    if (head[4] != 4 || head[5] != 0) {
        *error = "the version is not 4";
        return 0;
    }
    if (head[6] > 2) {
        *error = "the header's difficulty is not 0, 1 or 2";
        return 0;
    }
    if (head[7] > 4) {
        *error = "the header's side is not 0 to 4";
        return 0;
    }
    reader->file = file;
    reader->at = PH_HEADER_BYTES;
    reader->expect = 1;
    PhReadHeader(head, &reader->header);
    reader->view = (unsigned char*)malloc(kViewBytes);
    reader->events = (PresentationEvent*)malloc(PH_MAX_EVENTS * sizeof(PresentationEvent));
    if (reader->view == NULL || reader->events == NULL) {
        PhReaderClose(reader);
        *error = "no memory for the recording";
        return 0;
    }
    return 1;
}

void PhReaderClose(PhReader* reader)
{
    free(reader->view);
    free(reader->events);
    free(reader->radar);
    free(reader->radarAt);
    free(reader->radarBytes);
    reader->radarAt = NULL;
    reader->radarBytes = NULL;
    reader->radarBytesCapacity = 0;
    free(reader->poses);
    reader->poses = NULL;
    reader->poseCapacity = 0;
    reader->view = NULL;
    reader->events = NULL;
    reader->radar = NULL;
    reader->radarCapacity = 0;
}

int PhReaderNext(PhReader* reader, PhFrameRecord* out, const char** error)
{
    unsigned char d[PH_MAX_INPUTS * 12];
    if (reader->at >= reader->size)
        return 0;
    if (reader->size - reader->at < 32) {
        *error = ErrorText("offset %u: a frame record is cut (frame %u)", reader->at, (unsigned)reader->expect);
        return -1;
    }
    unsigned start = reader->at;
    if (!ReadBytes(reader, d, 32)) {
        *error = "cannot read the recording";
        return -1;
    }
    int mode = d[2];
    if (d[0] != 'F' || d[3] != 0 || (int)Read32(d + 4) != reader->expect) {
        *error = ErrorText("offset %u: not the record of frame %u", start, (unsigned)reader->expect);
        return -1;
    }
    out->frame = reader->expect++;
    out->matchEvent = d[1];
    out->mode = mode;
    out->tick = (int)Read32(d + 8);
    out->steps = (int)Read32(d + 12);
    unsigned n = Read32(d + 16);
    unsigned m = Read32(d + 20);
    unsigned k = Read32(d + 24);
    unsigned p = Read32(d + 28);
    if (n > PH_MAX_INPUTS || m > PH_MAX_EVENTS || (reader->size - reader->at) / 12 < n || (reader->size - reader->at - n * 12) / 32 < m) {
        *error = ErrorText("frame %u: the inputs and events run past the end of the file or past the host's buffers", (unsigned)out->frame, 0);
        return -1;
    }
    out->inputCount = n;
    out->eventCount = m;
    if (!ReadBytes(reader, d, n * 12)) {
        *error = "cannot read the recording";
        return -1;
    }
    for (unsigned i = 0; i < n; i++) {
        out->inputs[i].kind = (int)Read32(d + i * 12);
        out->inputs[i].a = (int)Read32(d + i * 12 + 4);
        out->inputs[i].b = (int)Read32(d + i * 12 + 8);
    }
    for (unsigned i = 0; i < m; i++) {
        if (!ReadBytes(reader, d, 32)) {
            *error = "cannot read the recording";
            return -1;
        }
        reader->events[i].tick = (int)Read32(d);
        memcpy(&reader->events[i].message, d + 4, sizeof(ViewMessage));
    }
    out->events = reader->events;
    if (k > PH_MAX_EVENTS || p > PH_MAX_EVENTS) {
        *error = ErrorText("frame %u: the radar snapshots or the poses are more than the host's buffers hold", (unsigned)out->frame, 0);
        return -1;
    }
    if (k > reader->radarCapacity) {
        PresentationRadar* grown = (PresentationRadar*)realloc(reader->radar, k * sizeof(PresentationRadar));
        unsigned* at = (unsigned*)realloc(reader->radarAt, k * sizeof(unsigned));
        if (grown != NULL)
            reader->radar = grown;
        if (at != NULL)
            reader->radarAt = at;
        if (grown == NULL || at == NULL) {
            *error = ErrorText("frame %u: no memory for the radar snapshots", (unsigned)out->frame, 0);
            return -1;
        }
        reader->radarCapacity = k;
    }
    unsigned used = 0;
    for (unsigned i = 0; i < k; i++) {
        if (reader->size - reader->at < 12 || !ReadBytes(reader, d, 12)) {
            *error = ErrorText("frame %u: a radar snapshot is cut", (unsigned)out->frame, 0);
            return -1;
        }
        unsigned size = Read32(d + 8);
        if (reader->size - reader->at < size) {
            *error = ErrorText("frame %u: a radar snapshot runs past the end of the file", (unsigned)out->frame, 0);
            return -1;
        }
        if (used + size > reader->radarBytesCapacity) {
            unsigned next = reader->radarBytesCapacity != 0 ? reader->radarBytesCapacity : 1u << 16;
            while (next < used + size)
                next *= 2;
            unsigned char* grown = (unsigned char*)realloc(reader->radarBytes, next);
            if (grown == NULL) {
                *error = ErrorText("frame %u: no memory for the radar snapshots", (unsigned)out->frame, 0);
                return -1;
            }
            reader->radarBytes = grown;
            reader->radarBytesCapacity = next;
        }
        if (!ReadBytes(reader, reader->radarBytes + used, size)) {
            *error = "cannot read the recording";
            return -1;
        }
        reader->radar[i].tick = (int)Read32(d);
        reader->radar[i].kind = (int)((unsigned)d[4] | ((unsigned)d[5] << 8));
        reader->radar[i].size = (int)size;
        reader->radarAt[i] = used;
        used += size;
    }
    for (unsigned i = 0; i < k; i++)
        reader->radar[i].bytes = reader->radarBytes + reader->radarAt[i];
    out->radarCount = k;
    out->radar = reader->radar;
    if ((reader->size - reader->at) / 16 < p) {
        *error = ErrorText("frame %u: the poses run past the end of the file", (unsigned)out->frame, 0);
        return -1;
    }
    if (p > reader->poseCapacity) {
        PresentationPose* grown = (PresentationPose*)realloc(reader->poses, p * sizeof(PresentationPose));
        if (grown == NULL) {
            *error = ErrorText("frame %u: no memory for the poses", (unsigned)out->frame, 0);
            return -1;
        }
        reader->poses = grown;
        reader->poseCapacity = p;
    }
    for (unsigned i = 0; i < p; i++) {
        if (!ReadBytes(reader, d, 16)) {
            *error = "cannot read the recording";
            return -1;
        }
        reader->poses[i].tick = (int)Read32(d);
        reader->poses[i].unit = (int)Read32(d + 4);
        reader->poses[i].bank = (short)((unsigned)d[8] | ((unsigned)d[9] << 8));
        reader->poses[i].heading = (short)((unsigned)d[10] | ((unsigned)d[11] << 8));
        reader->poses[i].pitch = (short)((unsigned)d[12] | ((unsigned)d[13] << 8));
        reader->poses[i].dropped = (short)((unsigned)d[14] | ((unsigned)d[15] << 8));
    }
    out->poseCount = p;
    out->poses = reader->poses;
    if (mode == PH_VIEW_NONE) {
        reader->hasView = 0;
    } else if (mode == PH_VIEW_WHOLE) {
        if (reader->size - reader->at < 4) {
            *error = ErrorText("frame %u: the whole view is cut", (unsigned)out->frame, 0);
            return -1;
        }
        if (!ReadBytes(reader, d, 4)) {
            *error = "cannot read the recording";
            return -1;
        }
        unsigned size = Read32(d);
        if (size > sizeof(PlayerView) || reader->size - reader->at < size) {
            *error = ErrorText("frame %u: the whole view runs past the end of the file", (unsigned)out->frame, 0);
            return -1;
        }
        if (!ReadBytes(reader, reader->view, size)) {
            *error = "cannot read the recording";
            return -1;
        }
        reader->viewSize = size;
        reader->hasView = 1;
    } else if (mode == PH_VIEW_DELTA) {
        if (!reader->hasView || reader->size - reader->at < 8) {
            *error = ErrorText("frame %u: a delta view with no view before it, or cut", (unsigned)out->frame, 0);
            return -1;
        }
        if (!ReadBytes(reader, d, 8)) {
            *error = "cannot read the recording";
            return -1;
        }
        unsigned size = Read32(d);
        unsigned runs = Read32(d + 4);
        if (size > sizeof(PlayerView)) {
            *error = ErrorText("frame %u: the delta view is larger than a view", (unsigned)out->frame, 0);
            return -1;
        }
        if (size > reader->viewSize)
            memset(reader->view + reader->viewSize, 0, size - reader->viewSize);
        reader->viewSize = size;
        unsigned last = 0;
        for (unsigned r = 0; r < runs; r++) {
            if (reader->size - reader->at < 8) {
                *error = ErrorText("frame %u: a run is cut", (unsigned)out->frame, 0);
                return -1;
            }
            if (!ReadBytes(reader, d, 8)) {
                *error = "cannot read the recording";
                return -1;
            }
            unsigned offset = Read32(d);
            unsigned length = Read32(d + 4);
            if (offset < last || offset > size || length > size - offset || reader->size - reader->at < length) {
                *error = ErrorText("frame %u: a run is out of order, outside the view or past the end of the file", (unsigned)out->frame, 0);
                return -1;
            }
            if (!ReadBytes(reader, reader->view + offset, length)) {
                *error = "cannot read the recording";
                return -1;
            }
            last = offset + length;
        }
    } else if (mode == PH_VIEW_SAME) {
        if (!reader->hasView) {
            *error = ErrorText("frame %u: a same view with no view before it", (unsigned)out->frame, 0);
            return -1;
        }
    } else {
        *error = ErrorText("frame %u: view mode %u", (unsigned)out->frame, (unsigned)mode);
        return -1;
    }
    out->view = reader->hasView ? reader->view : NULL;
    out->viewSize = reader->hasView ? reader->viewSize : 0;
    return 1;
}

static const unsigned char* Take(const unsigned char* from, void* to, unsigned bytes)
{
    memcpy(to, from, bytes);
    return from + bytes;
}

int PhViewDeserialize(const unsigned char* s, unsigned size, PlayerView* out, const char** error)
{
    unsigned head = (unsigned)offsetof(PlayerView, players);
    unsigned fixed = head + (unsigned)sizeof out->players;
    if (size < fixed) {
        *error = "the view is shorter than its header and players";
        return 0;
    }
    memset(out, 0, sizeof *out);
    memcpy(out, s, head);
    if (out->unitCount > VIEW_MAX_UNITS || out->pieceCount > VIEW_MAX_PIECES || out->orderCount > VIEW_MAX_ORDERS
        || out->blipCount > VIEW_MAX_BLIPS || out->featureCount > VIEW_MAX_FEATURES
        || out->projectileCount > VIEW_MAX_PROJECTILES || out->debrisCount > VIEW_MAX_DEBRIS
        || out->explodedPieceCount > VIEW_MAX_EXPLODED_PIECES || out->debrisVertexCount > VIEW_MAX_DEBRIS_VERTICES
        || out->debrisFaceCount > VIEW_MAX_DEBRIS_FACES || out->debrisIndexCount > VIEW_MAX_DEBRIS_INDICES
        || out->textureCount > VIEW_MAX_TEXTURES || out->messageCount > VIEW_MAX_MESSAGES) {
        *error = "a count of the view is above its table's capacity";
        return 0;
    }
    unsigned tail = ViewTailHeaderBytes();
    unsigned more = out->unitCount * (unsigned)sizeof(ViewUnitMore) + out->orderCount * (unsigned)sizeof(unsigned int);
    unsigned trailer = ViewTrailerBytes();
    unsigned without = ViewSerializedSize(out);
    if (size < without) {
        *error = "the view's length is not the one its counts give";
        return 0;
    }
    memcpy(&out->baseWidth, s + (without - trailer - tail - more), tail);
    if (out->cellCount > VIEW_MAX_CELLS) {
        *error = "a count of the view is above its table's capacity";
        return 0;
    }
    if (ViewSerializedSize(out) != size) {
        *error = "the view's length is not the one its counts give";
        return 0;
    }
    const unsigned char* at = s + head;
    at = Take(at, out->players, (unsigned)sizeof out->players);
    at = Take(at, out->units, out->unitCount * (unsigned)sizeof(ViewUnit));
    at = Take(at, out->pieces, out->pieceCount * (unsigned)sizeof(ViewPiece));
    at = Take(at, out->orders, out->orderCount * (unsigned)sizeof(ViewOrder));
    at = Take(at, out->blips, out->blipCount * (unsigned)sizeof(ViewBlip));
    at = Take(at, out->features, out->featureCount * (unsigned)sizeof(ViewFeature));
    at = Take(at, out->projectiles, out->projectileCount * (unsigned)sizeof(ViewProjectile));
    at = Take(at, out->debris, out->debrisCount * (unsigned)sizeof(ViewDebris));
    at = Take(at, out->explodedPieces, out->explodedPieceCount * (unsigned)sizeof(ViewExplodedPiece));
    at = Take(at, out->debrisVertices, out->debrisVertexCount * (unsigned)sizeof(ViewDebrisVertex));
    at = Take(at, out->debrisFaces, out->debrisFaceCount * (unsigned)sizeof(ViewDebrisFace));
    at = Take(at, out->debrisIndices, out->debrisIndexCount * (unsigned)sizeof(unsigned short));
    at = Take(at, out->textures, out->textureCount * (unsigned)sizeof(ViewTexture));
    at = Take(at, out->messages, out->messageCount * (unsigned)sizeof(ViewMessage));
    at = Take(at, out->sight, ViewSightCells(out));
    at += tail;
    at = Take(at, out->unitsMore, out->unitCount * (unsigned)sizeof(ViewUnitMore));
    at = Take(at, out->orderFlags, out->orderCount * (unsigned)sizeof(unsigned int));
    at = Take(at, out->cells, out->cellCount * (unsigned)sizeof(unsigned short));
    Take(at, &out->chatNames, trailer);
    return 1;
}

static unsigned s_expectedSetup;
static int s_hasExpectedSetup;
static int s_setupAccepted;
static int s_matchLoaded;
static char s_setupText[4096];
static int s_setupLength;
static int s_setupFits;

void PhSetSinks(const PhSinks* sinks)
{
    s_sinks = sinks;
    s_hasExpectedSetup = 0;
    s_setupAccepted = 0;
    s_matchLoaded = 0;
    s_setupLength = 0;
}

void PhSetFrameTick(unsigned tick)
{
    s_frameTick = tick;
}

void PhSetSoundTick(int tick)
{
    s_soundTick = tick;
}

static void SoundName(const char* kind, const char* name, const int* volume, const int* position)
{
    const char* base = name;
    if (name != NULL) {
        for (const char* p = name; *p != '\0'; p++) {
            if (*p == '\\' || *p == '/')
                base = p + 1;
        }
    }
    if (base == NULL || base[0] == '\0')
        base = "-";
    s_sinks->Sound(s_soundTick >= 0 ? (unsigned)s_soundTick : s_frameTick, kind, base, volume, position);
}

static void SoundPositioned(const char* kind, const char* name, int volume, int hasPos, int x, int y, int z)
{
    int position[3] = { x, y, z };
    SoundName(kind, name, &volume, hasPos ? position : NULL);
}

void PhSoundPlay(const char* name, int volume, int hasPos, int x, int y, int z)
{
    SoundPositioned("play", name, volume, hasPos, x, y, z);
}

void PhSoundLoop(const char* name, int volume, int hasPos, int x, int y, int z)
{
    SoundPositioned("loop", name, volume, hasPos, x, y, z);
}

void PhSoundPlayFile(const char* name, int volume)
{
    SoundName("play_file", name, &volume, NULL);
}

void PhSoundWav(const char* name)
{
    SoundName("wav", name, NULL, NULL);
}

void PhSoundWavLoop(const char* name)
{
    SoundName("wav_loop", name, NULL, NULL);
}

void PhSoundWavFile(const char* name)
{
    SoundName("wav_file", name, NULL, NULL);
}

void PhSoundStopAll(void)
{
    SoundName("stop_all", NULL, NULL, NULL);
}

void PhSoundStopStream(void)
{
    SoundName("stop_stream", NULL, NULL, NULL);
}

enum { PH_MUSIC_TRACKS = 16, PH_MUSIC_VOLUME_MAX = 64 };

static int s_musicTracks;
static MusicFade s_musicFade;
static unsigned s_frameNumber;

int PhMusicTrackCount(void)
{
    return s_musicTracks;
}

int PhMusicPlaying(void)
{
    return 0;
}

int PhMusicSetCategory(int category, int fade)
{
    if (category < 0 || category > 4)
        return 0;
    char name[16];
    sprintf(name, "%d", category);
    SoundName("music_category", name, &fade, NULL);
    if (fade == 1)
        MusicFadeAsked(&s_musicFade, s_frameNumber, category);
    return 1;
}

int PhMusicPlayTrack(int track)
{
    if (track < 1 || track > s_musicTracks)
        return 0;
    char name[16];
    sprintf(name, "%d", track);
    SoundName("music_track", name, NULL, NULL);
    return 1;
}

void PhMusicStartNarration(const char* name)
{
    SoundName("narration", name, NULL, NULL);
}

void PhMusicStop(void)
{
    SoundName("music_stop", NULL, NULL, NULL);
    MusicFadeReset(&s_musicFade);
}

void PhMusicPause(void)
{
    SoundName("music_pause", NULL, NULL, NULL);
}

void PhMusicResume(void)
{
    SoundName("music_resume", NULL, NULL, NULL);
}

int PhMusicSetVolume(int volume)
{
    if (volume < 0 || volume > PH_MUSIC_VOLUME_MAX)
        return 0;
    char name[16];
    sprintf(name, "%d", volume);
    SoundName("music_volume", name, NULL, NULL);
    return 1;
}

void PhInterfaceScroll(int tick, int x, int z)
{
    s_sinks->UiScroll((unsigned)tick, x, z);
}

void PhInterfaceView(int tick, int draws)
{
    s_sinks->UiView((unsigned)tick, (unsigned)draws);
}

static int __cdecl CompareInt(const void* a, const void* b)
{
    int x = *(const int*)a;
    int y = *(const int*)b;
    return x < y ? -1 : x > y;
}

static void UnitsRecord(const char* kind, int group, int count, const int* units)
{
    static int sorted[8192];
    if (count < 0 || count > (int)(sizeof sorted / sizeof sorted[0])) {
        s_sinks->Fail("testpresent: a unit list longer than the host's buffer\n");
        return;
    }
    if (count > 0)
        memcpy(sorted, units, (size_t)count * sizeof(int));
    qsort(sorted, (size_t)count, sizeof(int), CompareInt);
    s_sinks->UiUnits(s_frameTick, kind, group, (unsigned)count, sorted);
}

void PhInterfaceSelect(int count, const int* units)
{
    UnitsRecord("select", -1, count, units);
}

void PhInterfaceGroup(int n, int count, const int* units)
{
    UnitsRecord("group", n, count, units);
}

void PhInterfaceGroupsel(int n, int count, const int* units)
{
    UnitsRecord("groupsel", n, count, units);
}

void PhInterfacePause(int paused)
{
    char text[80];
    sprintf(text, "testpresent: Pause(%d) ignored\n", paused);
    s_sinks->Log(text);
}

void PhInterfaceSpeed(int speed)
{
    if (speed > 20)
        speed = 20;
    if (speed < 1)
        speed = 1;
    s_sinks->UiSpeed(s_frameTick, speed);
}

void PhInterfaceRestoreSpeed(int speed)
{
    char text[80];
    sprintf(text, "testpresent: RestoreSpeed(%d)\n", speed);
    s_sinks->Log(text);
}

void PhInterfaceLeaveMatch(void)
{
    s_sinks->Log("testpresent: LeaveMatch\n");
}

int PhInterfaceGraphicsRuntimeTooOld(void)
{
    return 1;
}

void PhInterfaceConsole(const char* line)
{
    char shown[512];
    unsigned length = 0;
    for (; length < sizeof shown - 1 && line[length] != '\0'; length++)
        shown[length] = (unsigned char)line[length] < 0x20 ? ' ' : line[length];
    shown[length] = '\0';
    char text[600];
    _snprintf(text, sizeof text - 1, "testpresent: Console(%s) ignored\n", shown);
    text[sizeof text - 1] = '\0';
    s_sinks->Log(text);
}

unsigned PhSetupDigest(const char* text)
{
    unsigned hash = 2166136261u;
    for (; *text != '\0'; text++)
        hash = (hash ^ (unsigned char)*text) * 16777619u;
    return hash;
}

void PhSetExpectedSetup(const char* digest)
{
    s_expectedSetup = (unsigned)strtoul(digest, NULL, 16);
    s_hasExpectedSetup = 1;
}

const char* PhSetupWritten(void)
{
    return s_setupLength > 0 ? s_setupText : NULL;
}

static void SetupPut(const char* line)
{
    int length = (int)strlen(line);
    if (s_setupLength + length >= (int)sizeof s_setupText) {
        s_setupFits = 0;
        return;
    }
    memcpy(s_setupText + s_setupLength, line, (size_t)length + 1);
    s_setupLength += length;
}

static void SetupKey(const char* key, int value, int fallback)
{
    char line[120];
    if (value == fallback)
        return;
    sprintf(line, "%s %d\n", key, value);
    SetupPut(line);
}

static int SideCount(void)
{
    int count = 0;
    while (s_sinks->SideName(count) != NULL)
        count++;
    return count;
}

static int SideIndex(const char* name)
{
    for (int i = 0; s_sinks->SideName(i) != NULL; i++)
        if (_stricmp(s_sinks->SideName(i), name) == 0)
            return i;
    return -1;
}

static int Clean(const char* text)
{
    for (; text != NULL && *text != '\0'; text++)
        if ((unsigned char)*text < 0x20 || *text == 0x7f)
            return 0;
    return 1;
}

static int BuildSetup(const PresentationMatch* match)
{
    char line[400];
    int type = match->gameType;
    int sides = SideCount();
    int limit = type == 1 ? PRESENTATION_MAX_PLAYERS : match->playerSlots;
    int firstHuman = -1;
    int highest = 0;
    s_setupLength = 0;
    s_setupFits = 1;
    s_setupText[0] = '\0';
    if (match->map == NULL || limit < 0 || limit > PRESENTATION_MAX_PLAYERS || !Clean(match->map) || !Clean(match->campaign))
        return 0;
    SetupPut("# bt-setup 1\n");
    SetupKey("game_type", type, 2);
    if (type == 1 && match->campaign != NULL) {
        _snprintf(line, sizeof line - 1, "campaign %s\n", match->campaign);
        line[sizeof line - 1] = '\0';
        SetupPut(line);
    }
    _snprintf(line, sizeof line - 1, "map %s\n", match->map);
    line[sizeof line - 1] = '\0';
    SetupPut(line);
    SetupKey("difficulty", match->difficulty, 1);
    if (type != 1) {
        SetupKey("commander_death", match->commanderDeath, 1);
        SetupKey("mapping", match->mapping, 1);
        SetupKey("line_of_sight", match->lineOfSight, 1);
        SetupKey("los_type", match->losType, 1);
        if (match->startPositions == PRESENTATION_START_POSITIONS_RANDOM)
            SetupPut("start_positions random\n");
    }
    for (int i = 0; i < limit; i++) {
        if (match->players[i].controller == PRESENTATION_CONTROLLER_HUMAN && firstHuman < 0)
            firstHuman = i;
        if (match->players[i].controller != PRESENTATION_CONTROLLER_OPEN)
            highest = i;
    }
    if (type != 1)
        SetupKey("player_slots", match->playerSlots, highest + 1);
    SetupKey("local_player", match->localPlayer, firstHuman < 0 ? 0 : firstHuman);
    for (int i = 0; i < limit; i++) {
        const PresentationPlayer* slot = &match->players[i];
        char key[32];
        if (slot->controller == PRESENTATION_CONTROLLER_OPEN)
            continue;
        sprintf(line, "player%d.controller %s\n", i, slot->controller == PRESENTATION_CONTROLLER_HUMAN ? "human" : "ai");
        SetupPut(line);
        int side = i % 2 < sides ? i % 2 : 0;
        if (slot->side != NULL && !Clean(slot->side))
            return 0;
        if (slot->side != NULL) {
            int chosen = SideIndex(slot->side);
            if (chosen < 0)
                return 0;
            if (chosen != side) {
                sprintf(line, "player%d.side %s\n", i, s_sinks->SideName(chosen));
                SetupPut(line);
            }
        }
        sprintf(key, "player%d.team", i);
        SetupKey(key, slot->team, 5);
        sprintf(key, "player%d.color", i);
        SetupKey(key, slot->color, i);
        if (type != 1) {
            sprintf(key, "player%d.metal", i);
            SetupKey(key, slot->metal, 1000);
            sprintf(key, "player%d.energy", i);
            SetupKey(key, slot->energy, 1000);
        }
    }
    return s_setupFits;
}

int PhInterfaceStartMatch(const PresentationMatch* match)
{
    if (!s_hasExpectedSetup) {
        s_sinks->Log("testpresent: StartMatch refused, a recording holds one match\n");
        return 1;
    }
    if (s_setupAccepted || s_matchLoaded) {
        s_sinks->Log("testpresent: StartMatch refused, a match is loaded or was started\n");
        return 1;
    }
    if (!BuildSetup(match)) {
        s_setupLength = 0;
        s_sinks->Log("testpresent: StartMatch refused, the setup is not one the host can write\n");
        return 1;
    }
    if (PhSetupDigest(s_setupText) != s_expectedSetup) {
        s_sinks->Log("testpresent: StartMatch refused, the setup differs from the scenario's\n");
        return 1;
    }
    s_setupAccepted = 1;
    return 0;
}

static int PayloadSize(int kind)
{
    switch (kind) {
    case PRESENTATION_COMMAND_AI_SET_SQUAD: return (int)sizeof(AiSetSquad);
    case PRESENTATION_COMMAND_LOS_RADAR_SHARE_MAP: return (int)sizeof(LosRadarShareMap);
    case PRESENTATION_COMMAND_ORDERS_CANCEL: return (int)sizeof(OrdersCancel);
    case PRESENTATION_COMMAND_ORDERS_GROUP_BUILD: return (int)sizeof(OrdersGroupCommand);
    case PRESENTATION_COMMAND_ORDERS_GROUP_COMMAND: return (int)sizeof(OrdersGroupCommand);
    case PRESENTATION_COMMAND_ORDERS_QUEUE_BUILD: return (int)sizeof(OrdersQueueBuild);
    case PRESENTATION_COMMAND_PLAYERS_COMPACT_RANKS: return (int)sizeof(PlayersEventHeader);
    case PRESENTATION_COMMAND_PLAYERS_GIVE_UNIT: return (int)sizeof(PlayersGiveUnit);
    case PRESENTATION_COMMAND_PLAYERS_LEAVE_GAME: return (int)sizeof(PlayersEventHeader);
    case PRESENTATION_COMMAND_PLAYERS_SET_STORE: return (int)sizeof(PlayersSetStore);
    case PRESENTATION_COMMAND_PLAYERS_SET_WATCHING: return (int)sizeof(PlayersSetWatching);
    case PRESENTATION_COMMAND_PLAYERS_TRANSFER: return (int)sizeof(PlayersTransfer);
    case PRESENTATION_COMMAND_UNITS_FORGET_ATTACKER: return (int)sizeof(UnitsEventHeader);
    }
    return -1;
}

const char* PhCommandSend(const void* event, unsigned size)
{
    if (size < sizeof(int))
        return "import Send: the kind is not a PresentationCommandKind";
    int kind = *(const int*)event;
    int expected = PayloadSize(kind);
    if (expected < 0)
        return "import Send: the kind is not a PresentationCommandKind";
    if ((int)size != expected)
        return "import Send: the size is not the payload's size of its kind";
    s_sinks->Command(s_frameTick + 1, event, size);
    return NULL;
}

static const char* FeedCommand(const void* event, unsigned size)
{
    if (size >= sizeof(int) && PayloadSize(*(const int*)event) < 0) {
        s_sinks->Command(s_frameTick + 1, event, size);
        return NULL;
    }
    return PhCommandSend(event, size);
}

struct FeedLines {
    FILE* display;
    FILE* sound;
    FILE* ui;
    FILE* commands;
    FILE* scopes;
    FILE* itemScopes;
    char* scopeLine;
    char* line;
    char* pending;
    int pendingValid;
    char* uiLine;
    int uiValid;
    unsigned uiInputs;
    char* commandLine;
    int commandValid;
    unsigned lastSounds;
    char error[300];
};

enum { FEED_LINE = 1 << 22, FEED_SMALL = 1 << 16 };

static int ReadLine(FILE* f, char* buffer, unsigned size)
{
    if (fgets(buffer, (int)size, f) == NULL)
        return 0;
    size_t n = strlen(buffer);
    while (n > 0 && (buffer[n - 1] == '\n' || buffer[n - 1] == '\r'))
        buffer[--n] = '\0';
    return 1;
}

static int ParseUnits(const char* text, int* out, int cap)
{
    int count = 0;
    if (strcmp(text, "-") == 0)
        return 0;
    while (*text != '\0') {
        char* end;
        if (count >= cap)
            return -1;
        out[count++] = (int)strtol(text, &end, 10);
        if (end == text)
            return -1;
        text = *end == ',' ? end + 1 : end;
    }
    return count;
}

static const char* FeedSounds(FeedLines* f, unsigned count, const int*)
{
    char line[1024];
    for (unsigned i = 0; i < count; i++) {
        if (!ReadLine(f->sound, line, sizeof line)) {
            sprintf(f->error, "sound.txt ends before the %u sounds scopes.txt counts", count);
            return f->error;
        }
        char* words[64];
        int n = 0;
        for (char* p = strtok(line, " "); p != NULL && n < 64; p = strtok(NULL, " "))
            words[n++] = p;
        if (n < 7) {
            sprintf(f->error, "a sound line with %d fields", n);
            return f->error;
        }
        const char* kind = words[1];
        if (getenv("BT_PRESENT_FRAME_STAMPS") == NULL)
            PhSetSoundTick(atoi(words[0]));
        char name[256];
        name[0] = '\0';
        for (int k = 2; k < n - 4; k++) {
            if (k > 2)
                strcat(name, " ");
            strncat(name, words[k], sizeof name - strlen(name) - 2);
        }
        const char* volumeText = words[n - 4];
        int hasVolume = strcmp(volumeText, "-") != 0;
        int volume = hasVolume ? atoi(volumeText) : 0;
        int hasPos = strcmp(words[n - 3], "-") != 0;
        int x = hasPos ? atoi(words[n - 3]) : 0;
        int y = hasPos ? atoi(words[n - 2]) : 0;
        int z = hasPos ? atoi(words[n - 1]) : 0;
        if (strcmp(kind, "play") == 0)
            PhSoundPlay(name, volume, hasPos, x, y, z);
        else if (strcmp(kind, "loop") == 0)
            PhSoundLoop(name, volume, hasPos, x, y, z);
        else if (strcmp(kind, "play_file") == 0)
            PhSoundPlayFile(name, volume);
        else if (strcmp(kind, "wav") == 0)
            PhSoundWav(name);
        else if (strcmp(kind, "wav_loop") == 0)
            PhSoundWavLoop(name);
        else if (strcmp(kind, "wav_file") == 0)
            PhSoundWavFile(name);
        else if (strcmp(kind, "stop_all") == 0)
            PhSoundStopAll();
        else if (strcmp(kind, "stop_stream") == 0)
            PhSoundStopStream();
        else if (strcmp(kind, "music_category") == 0)
            PhMusicSetCategory(atoi(name), volume);
        else if (strcmp(kind, "music_track") == 0)
            PhMusicPlayTrack(atoi(name));
        else if (strcmp(kind, "narration") == 0)
            PhMusicStartNarration(name);
        else if (strcmp(kind, "music_stop") == 0)
            PhMusicStop();
        else if (strcmp(kind, "music_pause") == 0)
            PhMusicPause();
        else if (strcmp(kind, "music_resume") == 0)
            PhMusicResume();
        else if (strcmp(kind, "music_volume") == 0)
            PhMusicSetVolume(atoi(name));
        else {
            sprintf(f->error, "a sound line of kind %s", kind);
            return f->error;
        }
        PhSetSoundTick(-1);
    }
    return NULL;
}

static const char* FeedUi(FeedLines* f, unsigned tick)
{
    static int units[8192];
    while (f->uiValid || ReadLine(f->ui, f->uiLine, FEED_SMALL)) {
        f->uiValid = 1;
        char* end;
        unsigned recordTick = strtoul(f->uiLine, &end, 10);
        if (recordTick > tick)
            return NULL;
        while (*end == ' ')
            end++;
        if (strncmp(end, "input ", 6) != 0 && f->uiInputs > s_inputsWritten)
            return NULL;
        f->uiValid = 0;
        char* rest = strchr(end, ' ');
        if (rest != NULL)
            *rest++ = '\0';
        else
            rest = end + strlen(end);
        if (strcmp(end, "input") == 0) {
            f->uiInputs++;
            continue;
        }
        if (strcmp(end, "scroll") == 0) {
            int x, z;
            if (sscanf(rest, "%d %d", &x, &z) != 2)
                return "a scroll record that is not two numbers";
            PhInterfaceScroll((int)recordTick, x, z);
        } else if (strcmp(end, "view") == 0) {
            PhInterfaceView((int)recordTick, atoi(rest));
        } else if (strcmp(end, "select") == 0) {
            int count = ParseUnits(rest, units, 8192);
            if (count < 0)
                return "a select record that is not a unit list";
            PhInterfaceSelect(count, units);
        } else if (strcmp(end, "group") == 0 || strcmp(end, "groupsel") == 0) {
            int isGroup = strcmp(end, "group") == 0;
            char* list = strchr(rest, ' ');
            if (list == NULL)
                return "a group record with no unit list";
            *list++ = '\0';
            int count = ParseUnits(list, units, 8192);
            if (count < 0)
                return "a group record that is not a unit list";
            if (isGroup)
                PhInterfaceGroup(atoi(rest), count, units);
            else
                PhInterfaceGroupsel(atoi(rest), count, units);
        } else if (strcmp(end, "speed") == 0) {
            PhInterfaceSpeed(atoi(rest));
        } else {
            sprintf(f->error, "a ui.txt record of kind %s", end);
            return f->error;
        }
    }
    return NULL;
}

static const char* FeedCommands(FeedLines* f, unsigned tick)
{
    unsigned char event[2048];
    while (f->commandValid || ReadLine(f->commands, f->commandLine, FEED_SMALL)) {
        f->commandValid = 1;
        char* end;
        unsigned stamp = strtoul(f->commandLine, &end, 10);
        if (end == f->commandLine) {
            f->commandValid = 0;
            continue;
        }
        if (stamp > tick + 1)
            return NULL;
        f->commandValid = 0;
        if (strncmp(end, " interface ", 11) != 0)
            continue;
        char* p = end + 11;
        for (int token = 0; token < 3; token++) {
            p = strchr(p, ' ');
            if (p == NULL)
                return "an interface line with no payload";
            p++;
        }
        unsigned length = (unsigned)strlen(p);
        if (length % 2 != 0 || length / 2 > sizeof event)
            return "an interface line with a bad payload";
        for (unsigned i = 0; i < length / 2; i++) {
            char pair[3] = { p[i * 2], p[i * 2 + 1], '\0' };
            event[i] = (unsigned char)strtoul(pair, NULL, 16);
        }
        const char* error = FeedCommand(event, length / 2);
        if (error != NULL)
            return error;
    }
    return NULL;
}

static const char* FeedDisplay(FeedLines* f, int frame)
{
    if (s_displayLine == NULL) {
        if (getenv("BT_PRESENT_NO_DISPLAY") == NULL)
            return "the display layer is not implemented (set BT_PRESENT_NO_DISPLAY=1 to run without it)";
        for (;;) {
            if (!ReadLine(f->display, f->line, FEED_LINE))
                return "displaylist.txt ends inside a frame";
            if (strncmp(f->line, "cursor ", 7) == 0)
                return NULL;
        }
    }
    for (;;) {
        if (!f->pendingValid && !ReadLine(f->display, f->line, FEED_LINE))
            return "displaylist.txt ends inside a frame";
        f->pendingValid = 0;
        if (strncmp(f->line, "bt-display", 10) == 0)
            continue;
        if (strncmp(f->line, "frame ", 6) == 0 && atoi(f->line + 6) != frame) {
            sprintf(f->error, "displaylist.txt holds frame %d where frame %d is next", atoi(f->line + 6), frame);
            return f->error;
        }
        if (s_displayLine(f->line) != 0)
            return "the display layer stopped the run";
        if (strncmp(f->line, "cursor ", 7) == 0)
            return NULL;
    }
}

static const char* FeedItemScopes(FeedLines* f, int frame)
{
    if (s_displayInterface == NULL)
        return NULL;
    if (!ReadLine(f->itemScopes, f->scopeLine, FEED_LINE))
        return "itemscopes.txt ends before the frames do";
    char* items;
    if ((int)strtoul(f->scopeLine, &items, 10) != frame) {
        sprintf(f->error, "itemscopes.txt holds another frame where frame %d is next", frame);
        return f->error;
    }
    s_displayInterface(items);
    return NULL;
}

static const char* FeedBegin(void* state, const PresentationFrameInput* input)
{
    FeedLines* f = (FeedLines*)state;
    char row[512];
    if (!ReadLine(f->scopes, row, sizeof row))
        return "scopes.txt ends before the frames do";
    unsigned number, tick, c[9];
    char h[9][20];
    unsigned sounds;
    char soundHash[20];
    if (sscanf(row, "%u %u %u %19s %19s %u %19s %19s %u %19s %19s %u %19s", &number, &tick, &c[0], h[0], h[1], &c[1], h[2], h[3],
               &c[2], h[4], h[5], &sounds, soundHash) != 13 || (int)number != input->frame) {
        sprintf(f->error, "scopes.txt row %d is not the row of the frame", input->frame);
        return f->error;
    }
    const char* error = FeedItemScopes(f, input->frame);
    if (error != NULL)
        return error;
    error = FeedDisplay(f, input->frame);
    if (error != NULL)
        return error;
    error = FeedSounds(f, sounds, NULL);
    if (error != NULL)
        return error;
    error = FeedUi(f, (unsigned)input->tick);
    if (error != NULL)
        return error;
    return FeedCommands(f, (unsigned)input->tick);
}

static const char* FeedEnd(void*)
{
    return NULL;
}

static const char* FeedFinish(void* state)
{
    FeedLines* f = (FeedLines*)state;
    char row[512];
    unsigned sounds;
    while (ReadLine(f->scopes, row, sizeof row)) {
        if (sscanf(row, "tail %u", &sounds) == 1)
            return FeedSounds(f, sounds, NULL);
    }
    return NULL;
}

static void FeedClose(void* state)
{
    FeedLines* f = (FeedLines*)state;
    FILE* files[6] = { f->display, f->sound, f->ui, f->commands, f->scopes, f->itemScopes };
    for (int i = 0; i < 6; i++) {
        if (files[i] != NULL)
            fclose(files[i]);
    }
    free(f->line);
    free(f->scopeLine);
    free(f->uiLine);
    free(f->commandLine);
    free(f);
}

static FILE* OpenIn(const char* directory, const char* name, const char** error, char* text)
{
    char path[600];
    sprintf(path, "%s\\%s", directory, name);
    FILE* f = fopen(path, "rb");
    if (f == NULL) {
        sprintf(text, "cannot open %s", path);
        *error = text;
    }
    return f;
}

PhFeed* PhNativeFeedOpen(const char* directory, const char** error)
{
    static char openError[700];
    FeedLines* f = (FeedLines*)calloc(1, sizeof(FeedLines));
    PhFeed* feed = (PhFeed*)calloc(1, sizeof(PhFeed));
    if (f != NULL && feed != NULL) {
        f->line = (char*)malloc(FEED_LINE);
        f->scopeLine = (char*)malloc(FEED_LINE);
        f->uiLine = (char*)malloc(FEED_SMALL);
        f->commandLine = (char*)malloc(FEED_SMALL);
    }
    if (f == NULL || feed == NULL || f->line == NULL || f->scopeLine == NULL || f->uiLine == NULL || f->commandLine == NULL) {
        if (f != NULL)
            FeedClose(f);
        free(feed);
        *error = "no memory for the native feed";
        return NULL;
    }
    feed->state = f;
    feed->begin = FeedBegin;
    feed->end = FeedEnd;
    feed->finish = FeedFinish;
    feed->close = FeedClose;
    f->display = OpenIn(directory, "displaylist.txt", error, openError);
    f->sound = f->display != NULL ? OpenIn(directory, "sound.txt", error, openError) : NULL;
    f->ui = f->sound != NULL ? OpenIn(directory, "ui.txt", error, openError) : NULL;
    f->commands = f->ui != NULL ? OpenIn(directory, "commands.txt", error, openError) : NULL;
    f->scopes = f->commands != NULL ? OpenIn(directory, "scopes.txt", error, openError) : NULL;
    if (f->scopes == NULL) {
        FeedClose(f);
        free(feed);
        return NULL;
    }
    f->itemScopes = OpenIn(directory, "itemscopes.txt", error, openError);
    if (f->itemScopes == NULL || !ReadLine(f->itemScopes, f->scopeLine, FEED_LINE)) {
        *error = "cannot read itemscopes.txt";
        FeedClose(f);
        free(feed);
        return NULL;
    }
    if (s_displayScan != NULL) {
        while (ReadLine(f->display, f->line, FEED_LINE))
            s_displayScan(f->line);
        fseek(f->display, 0, SEEK_SET);
    }
    char header[256];
    if (!ReadLine(f->sound, header, sizeof header) || !ReadLine(f->ui, header, sizeof header)
        || !ReadLine(f->commands, header, sizeof header) || !ReadLine(f->scopes, header, sizeof header)) {
        *error = "a feed file is empty";
        FeedClose(f);
        free(feed);
        return NULL;
    }
    return feed;
}

static const char* SendTrackEnd(PhFrameRecord* record)
{
    unsigned kept = 0;
    for (unsigned i = 0; i < record->inputCount; i++) {
        if (record->inputs[i].kind != PRESENTATION_INPUT_TRACK_END)
            record->inputs[kept++] = record->inputs[i];
    }
    record->inputCount = kept;
    if (!MusicFadeEnds(&s_musicFade, (unsigned)record->frame))
        return NULL;
    if (record->inputCount >= PH_MAX_INPUTS)
        return ErrorText("frame %u: no room in the host's buffer for the fade's PRESENTATION_INPUT_TRACK_END", (unsigned)record->frame, 0);
    PresentationInputEvent* end = &record->inputs[record->inputCount++];
    memset(end, 0, sizeof *end);
    end->kind = PRESENTATION_INPUT_TRACK_END;
    return NULL;
}

const char* PhRun(FILE* file, unsigned size, PhFeed* feed, unsigned* frames)
{
    PhReader reader;
    const char* error = NULL;
    static PhFrameRecord record;
    static PlayerView view;
    *frames = 0;
    s_inputsWritten = 0;
    if (!PhReaderOpen(&reader, file, size, &error))
        return error;
    s_musicTracks = reader.header.map[0] == '\0' ? PH_MUSIC_TRACKS : 0;
    MusicFadeReset(&s_musicFade);
    const unsigned char* shown = NULL;
    int shownValid = 0;
    for (;;) {
        int got = PhReaderNext(&reader, &record, &error);
        if (got < 0)
            break;
        if (got == 0) {
            error = NULL;
            break;
        }
        PhSetFrameTick((unsigned)record.tick);
        s_frameNumber = (unsigned)record.frame;
        error = SendTrackEnd(&record);
        if (error != NULL)
            break;
        if (record.matchEvent == PRESENTATION_MATCH_LOADED)
            s_matchLoaded = 1;
        else if (record.matchEvent == PRESENTATION_MATCH_ENDED)
            s_matchLoaded = 0;
        s_sinks->FrameBegin(&record);
        for (unsigned i = 0; i < record.inputCount; i++) {
            s_sinks->UiInput((unsigned)record.tick, record.inputs[i].kind, record.inputs[i].a, record.inputs[i].b);
            if (record.inputs[i].kind >= 1 && record.inputs[i].kind <= 8)
                s_inputsWritten++;
        }
        if (record.mode != PH_VIEW_NONE && record.mode != PH_VIEW_SAME) {
            if (!PhViewDeserialize(record.view, record.viewSize, &view, &error))
                break;
            shownValid = 1;
        }
        (void)shown;
        PresentationFrameInput input;
        input.frame = record.frame;
        input.tick = record.tick;
        input.steps = record.steps;
        input.inputCount = (int)record.inputCount;
        input.inputs = record.inputs;
        input.eventCount = (int)record.eventCount;
        input.events = record.events;
        input.view = record.mode != PH_VIEW_NONE && shownValid ? &view : NULL;
        input.matchEvent = record.matchEvent;
        input.radarCount = (int)record.radarCount;
        input.radar = record.radar;
        input.poseCount = (int)record.poseCount;
        input.poses = record.poses;
        input.frameTime = 0;
        error = feed->begin(feed->state, &input);
        if (error != NULL)
            break;
        error = feed->end(feed->state);
        if (error != NULL && error != PhFeedDone())
            break;
        s_sinks->FrameEnd(&record);
        (*frames)++;
        if (error == PhFeedDone()) {
            error = NULL;
            break;
        }
    }
    PhReaderClose(&reader);
    if (error == NULL && feed->finish != NULL)
        error = feed->finish(feed->state);
    return error;
}
