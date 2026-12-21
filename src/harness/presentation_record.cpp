#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../../interfaces/view.h"
#include "display_log.h"
#include "harness.h"
#include "music_fade.h"
#include "presentation_record.h"
#include "view_fill.h"

enum {
    PR_MODE_NONE = 0,
    PR_MODE_WHOLE = 1,
    PR_MODE_DELTA = 2,
    PR_MODE_SAME = 3,
    PR_MATCH_LOADED = 1,
    PR_MATCH_ENDED = 2,
    PR_VERSION = 4,
    PR_MAP_BYTES = 256,
    PR_DIFFICULTY_AT = 6,
    PR_FROM_SAVE_AT = 20,
    PR_INTERFACE_AT = 288,
    PR_PAGE_COUNT_AT = 292,
    PR_PAGE_BITS_AT = 296,
    PR_PAGE_BITS_MAX = 5001,
    PR_DEBUG_KEYS_AT = 289,
    PR_INTERFACE_KIND = 9,
    PR_DEBUG_KEYS_KIND = 10,
    PR_MAX_INPUTS = 256,
    PR_MAX_EVENTS = 16 * VIEW_MAX_MESSAGES,
    PR_RUN_GAP = 8
};

struct PrEventRecord {
    int tick;
    ViewMessage message;
};

static FILE* s_bin = NULL;
static FILE* s_scopes = NULL;
static char s_binBuffer[1 << 16];
static char s_scopesBuffer[1 << 16];

static int s_inputKind[PR_MAX_INPUTS];
static int s_inputA[PR_MAX_INPUTS];
static int s_inputB[PR_MAX_INPUTS];
static int s_inputCount = 0;
static PrEventRecord s_events[PR_MAX_EVENTS];
static int s_eventCount = 0;

struct PrRadarRecord {
    int tick;
    unsigned kind;
    unsigned at;
    unsigned size;
};

static PrRadarRecord* s_radar = NULL;
static unsigned s_radarCount = 0;
static unsigned s_radarCapacity = 0;
static unsigned char* s_radarBytes = NULL;
static unsigned s_radarUsed = 0;
static unsigned s_radarBytesCapacity = 0;

struct PrPoseRecord {
    int tick;
    unsigned unit;
    short bank;
    short heading;
    short pitch;
    unsigned short dropped;
};

static PrPoseRecord* s_poses = NULL;
static unsigned s_poseCount = 0;
static unsigned s_poseCapacity = 0;

static const unsigned char* s_cur = NULL;
static unsigned s_curSize = 0;
static int s_hasView = 0;
static int s_prevHadView = 0;
static int s_endPending = 0;
static unsigned char s_prev[sizeof(PlayerView)];
static unsigned s_prevSize = 0;

static const unsigned __int64 kHashOffset = 0xcbf29ce484222325ui64;
static const unsigned __int64 kHashPrime = 0x100000001b3ui64;
static unsigned __int64 s_soundHash = kHashOffset;
static unsigned s_soundCount = 0;
static MusicFade s_musicFade = { 0 };
static unsigned s_lastFrame = 0;

static void Fail(const char* text)
{
    PrFailed(text);
}

int PrRecording()
{
    return s_bin != NULL;
}

int PrParseSwitch(char* cmdLine)
{
    for (char* p = cmdLine; *p != '\0'; p++) {
        if ((p[0] == '-' || p[0] == '/') && _strnicmp(p + 1, "testrecord", 10) == 0
            && (p[11] == '\0' || isspace((unsigned char)p[11])) && (p == cmdLine || isspace((unsigned char)p[-1]))) {
            memset(p, ' ', 11);
            return 1;
        }
    }
    return 0;
}

static void Put16(unsigned v)
{
    unsigned char b[2] = { (unsigned char)v, (unsigned char)(v >> 8) };
    fwrite(b, 1, 2, s_bin);
}

static void Put32(unsigned v)
{
    unsigned char b[4] = { (unsigned char)v, (unsigned char)(v >> 8), (unsigned char)(v >> 16), (unsigned char)(v >> 24) };
    fwrite(b, 1, 4, s_bin);
}

void PrOpen(unsigned viewSeed, unsigned crtSeed)
{
    s_bin = fopen("presentation.bin", "wb");
    s_scopes = fopen("scopes.txt", "wb");
    if (s_bin == NULL || s_scopes == NULL) {
        Fail("testmode: cannot write presentation.bin or scopes.txt\n");
        return;
    }
    setvbuf(s_bin, s_binBuffer, _IOFBF, sizeof s_binBuffer);
    setvbuf(s_scopes, s_scopesBuffer, _IOFBF, sizeof s_scopesBuffer);
    fwrite("BTPR", 1, 4, s_bin);
    Put16(PR_VERSION);
    Put16(0);
    Put32(viewSeed);
    Put16(HarnessScreenWidth());
    Put16(HarnessScreenHeight());
    Put32(crtSeed);
    Put32(0);
    Put32(0);
    Put32(0);
    for (int i = 0; i < PR_MAP_BYTES; i++)
        fputc(0, s_bin);
    Put32(0);
    Put32(0);
    for (int i = 0; i < PR_PAGE_BITS_MAX; i++)
        Put32(0);
    fputs("bt-presentation-scopes 1\n", s_scopes);
    DlScopesOn();
}

void PrMatchLoaded(const char* map, int fromSave, int cameraX, int cameraZ, int difficulty, int side)
{
    if (s_bin == NULL)
        return;
    char name[PR_MAP_BYTES];
    memset(name, 0, sizeof name);
    strncpy(name, map, sizeof name - 1);
    if (fseek(s_bin, PR_DIFFICULTY_AT, SEEK_SET) != 0) {
        Fail("testmode: cannot update the header of presentation.bin\n");
        return;
    }
    Put16((unsigned)difficulty | ((unsigned)side << 8));
    if (fseek(s_bin, PR_FROM_SAVE_AT, SEEK_SET) != 0) {
        Fail("testmode: cannot update the header of presentation.bin\n");
        return;
    }
    Put32((unsigned)fromSave);
    Put32((unsigned)cameraX);
    Put32((unsigned)cameraZ);
    fwrite(name, 1, sizeof name, s_bin);
    if (fseek(s_bin, 0, SEEK_END) != 0)
        Fail("testmode: cannot update the header of presentation.bin\n");
}

void PrSetInterfaceType(int type)
{
    if (s_bin == NULL)
        return;
    if (fseek(s_bin, PR_INTERFACE_AT, SEEK_SET) != 0) {
        Fail("testmode: cannot update the header of presentation.bin\n");
        return;
    }
    fputc((unsigned char)type, s_bin);
    if (fseek(s_bin, 0, SEEK_END) != 0)
        Fail("testmode: cannot update the header of presentation.bin\n");
}

void PrSetDebugKeys(int on)
{
    if (s_bin == NULL)
        return;
    if (fseek(s_bin, PR_DEBUG_KEYS_AT, SEEK_SET) != 0) {
        Fail("testmode: cannot update the header of presentation.bin\n");
        return;
    }
    fputc(on != 0, s_bin);
    if (fseek(s_bin, 0, SEEK_END) != 0)
        Fail("testmode: cannot update the header of presentation.bin\n");
}

void PrSetPageBits(const ViewPageBit* bits, unsigned count)
{
    if (s_bin == NULL)
        return;
    if (count > PR_PAGE_BITS_MAX) {
        Fail("testmode: more live units in the save than the presentation recording's header holds page bits for\n");
        return;
    }
    if (fseek(s_bin, PR_PAGE_COUNT_AT, SEEK_SET) != 0) {
        Fail("testmode: cannot update the header of presentation.bin\n");
        return;
    }
    Put32(count);
    for (unsigned i = 0; i < count; i++) {
        Put16(bits[i].unit);
        Put16(bits[i].bits);
    }
    if (fseek(s_bin, 0, SEEK_END) != 0)
        Fail("testmode: cannot update the header of presentation.bin\n");
}

static void PrHostEvent(int kind, int a)
{
    if (s_bin == NULL)
        return;
    if (s_inputCount >= PR_MAX_INPUTS) {
        Fail("testmode: more input events in a frame than the presentation recording holds\n");
        return;
    }
    s_inputKind[s_inputCount] = kind;
    s_inputA[s_inputCount] = a;
    s_inputB[s_inputCount] = 0;
    s_inputCount++;
}

void PrInterfaceEvent(int type)
{
    PrHostEvent(PR_INTERFACE_KIND, type);
}

void PrDebugKeysEvent(int on)
{
    PrHostEvent(PR_DEBUG_KEYS_KIND, on != 0);
}

void PrMusicEvent(int kind, int a)
{
    PrHostEvent(kind, a);
}

static void PutHash(unsigned __int64 h)
{
    fprintf(s_scopes, "%08x%08x", (unsigned)(h >> 32), (unsigned)h);
}

void PrClose()
{
    if (s_bin == NULL)
        return;
    fprintf(s_scopes, "tail %u ", s_soundCount);
    PutHash(s_soundHash);
    fputc('\n', s_scopes);
    int bad = fclose(s_bin) != 0;
    bad |= fclose(s_scopes) != 0;
    s_bin = NULL;
    s_scopes = NULL;
    if (bad)
        Fail("testmode: cannot write presentation.bin or scopes.txt\n");
}

void PrInput(unsigned hostEventType, int a, int b)
{
    if (s_bin == NULL)
        return;
    int kind;
    switch (hostEventType) {
    case 0x100: kind = 1; break;
    case 0x101: kind = 2; break;
    case 0x102: kind = 3; break;
    case 0x200: kind = 4; break;
    case 0x201: kind = 5; break;
    case 0x202: kind = 6; break;
    case 0x204: kind = 7; break;
    case 0x205: kind = 8; break;
    default:
        Fail("testmode: a scripted input of a kind the presentation recording does not hold\n");
        return;
    }
    if (s_inputCount >= PR_MAX_INPUTS) {
        Fail("testmode: more input events in a frame than the presentation recording holds\n");
        return;
    }
    s_inputKind[s_inputCount] = kind;
    s_inputA[s_inputCount] = a;
    s_inputB[s_inputCount] = b;
    s_inputCount++;
}

void PrView(const unsigned char* view, unsigned size)
{
    if (s_bin == NULL)
        return;
    s_cur = view;
    s_curSize = size;
    s_hasView = 1;
}

void PrEvent(int tick, const ViewMessage* message)
{
    if (s_bin == NULL)
        return;
    if (s_eventCount >= PR_MAX_EVENTS) {
        Fail("testmode: more sim events since the last frame than the presentation recording holds\n");
        return;
    }
    s_events[s_eventCount].tick = tick;
    s_events[s_eventCount].message = *message;
    s_eventCount++;
}

static int PrGrow(void** buffer, unsigned* capacity, unsigned need, unsigned unit)
{
    if (need <= *capacity)
        return 1;
    unsigned next = *capacity != 0 ? *capacity : 64;
    while (next < need)
        next *= 2;
    void* grown = realloc(*buffer, (size_t)next * unit);
    if (grown == NULL) {
        Fail("testmode: out of memory for the radar snapshots of the presentation recording\n");
        return 0;
    }
    *buffer = grown;
    *capacity = next;
    return 1;
}

unsigned PrRadar(int tick, unsigned kind, const unsigned char* bytes, unsigned size)
{
    if (s_bin == NULL)
        return 0;
    if (!PrGrow((void**)&s_radar, &s_radarCapacity, s_radarCount + 1, sizeof(PrRadarRecord))
        || !PrGrow((void**)&s_radarBytes, &s_radarBytesCapacity, s_radarUsed + size, 1))
        return 0;
    PrRadarRecord* r = &s_radar[s_radarCount];
    r->tick = tick;
    r->kind = kind;
    r->at = s_radarUsed;
    r->size = size;
    memcpy(s_radarBytes + s_radarUsed, bytes, size);
    s_radarUsed += size;
    return s_radarCount++;
}

void PrPose(int tick, unsigned unit, int bank, int heading, int pitch, int dropped)
{
    if (s_bin == NULL)
        return;
    if (!PrGrow((void**)&s_poses, &s_poseCapacity, s_poseCount + 1, sizeof(PrPoseRecord)))
        return;
    PrPoseRecord* r = &s_poses[s_poseCount++];
    r->tick = tick;
    r->unit = unit;
    r->bank = (short)bank;
    r->heading = (short)heading;
    r->pitch = (short)pitch;
    r->dropped = (unsigned short)(dropped != 0);
}

void PrMatchEnds()
{
    s_endPending = 1;
}

void PrLoadBegins()
{
    s_endPending = 0;
    s_hasView = 0;
    s_prevHadView = 0;
    s_cur = NULL;
    s_curSize = 0;
}

int PrHasView()
{
    return s_hasView;
}

void PrSound(const char* line)
{
    if (s_bin == NULL)
        return;
    for (const unsigned char* p = (const unsigned char*)line; *p != '\0'; p++)
        s_soundHash = (s_soundHash ^ *p) * kHashPrime;
    s_soundCount++;
    char kind[32];
    char name[32];
    char volume[32];
    if (sscanf(line, "%*u %31s %31s %31s", kind, name, volume) != 3)
        return;
    if (strcmp(kind, "music_category") == 0 && strcmp(volume, "1") == 0)
        MusicFadeAsked(&s_musicFade, s_lastFrame + 1, atoi(name));
    else if (strcmp(kind, "music_stop") == 0)
        MusicFadeReset(&s_musicFade);
}

static unsigned char Prev(unsigned i)
{
    return i < s_prevSize ? s_prev[i] : 0;
}

static unsigned CountRuns()
{
    unsigned runs = 0;
    unsigned i = 0;
    while (i < s_curSize) {
        if (s_cur[i] == Prev(i)) {
            i++;
            continue;
        }
        unsigned end = i + 1;
        unsigned gap = 0;
        for (unsigned j = end; j < s_curSize && gap <= PR_RUN_GAP; j++) {
            if (s_cur[j] != Prev(j)) {
                end = j + 1;
                gap = 0;
            } else {
                gap++;
            }
        }
        runs++;
        i = end;
    }
    return runs;
}

static void PutRuns()
{
    unsigned i = 0;
    while (i < s_curSize) {
        if (s_cur[i] == Prev(i)) {
            i++;
            continue;
        }
        unsigned end = i + 1;
        unsigned gap = 0;
        for (unsigned j = end; j < s_curSize && gap <= PR_RUN_GAP; j++) {
            if (s_cur[j] != Prev(j)) {
                end = j + 1;
                gap = 0;
            } else {
                gap++;
            }
        }
        Put32(i);
        Put32(end - i);
        fwrite(s_cur + i, 1, end - i, s_bin);
        i = end;
    }
}

int PrFrame(unsigned number, unsigned tick, unsigned steps)
{
    if (s_bin == NULL)
        return 0;
    int mode = PR_MODE_NONE;
    unsigned runs = 0;
    if (s_hasView) {
        if (!s_prevHadView) {
            mode = PR_MODE_WHOLE;
        } else {
            runs = CountRuns();
            mode = (runs == 0 && s_curSize == s_prevSize) ? PR_MODE_SAME : PR_MODE_DELTA;
        }
    }
    if (MusicFadeEnds(&s_musicFade, number))
        PrHostEvent(MUSIC_TRACK_END_KIND, 0);
    int matchEvent = s_endPending ? PR_MATCH_ENDED : (s_hasView && !s_prevHadView) ? PR_MATCH_LOADED : 0;
    int i;
    fputc('F', s_bin);
    fputc(matchEvent, s_bin);
    fputc(mode, s_bin);
    fputc(0, s_bin);
    Put32(number);
    Put32(tick);
    Put32(steps);
    Put32((unsigned)s_inputCount);
    Put32((unsigned)s_eventCount);
    Put32(s_radarCount);
    Put32(s_poseCount);
    for (i = 0; i < s_inputCount; i++) {
        Put32((unsigned)s_inputKind[i]);
        Put32((unsigned)s_inputA[i]);
        Put32((unsigned)s_inputB[i]);
    }
    for (i = 0; i < s_eventCount; i++) {
        Put32((unsigned)s_events[i].tick);
        fwrite(&s_events[i].message, 1, sizeof(ViewMessage), s_bin);
    }
    unsigned r;
    for (r = 0; r < s_radarCount; r++) {
        Put32((unsigned)s_radar[r].tick);
        Put16(s_radar[r].kind);
        Put16(0);
        Put32(s_radar[r].size);
        fwrite(s_radarBytes + s_radar[r].at, 1, s_radar[r].size, s_bin);
    }
    for (r = 0; r < s_poseCount; r++) {
        Put32((unsigned)s_poses[r].tick);
        Put32(s_poses[r].unit);
        Put16((unsigned short)s_poses[r].bank);
        Put16((unsigned short)s_poses[r].heading);
        Put16((unsigned short)s_poses[r].pitch);
        Put16(s_poses[r].dropped);
    }
    if (mode == PR_MODE_WHOLE) {
        Put32(s_curSize);
        fwrite(s_cur, 1, s_curSize, s_bin);
    } else if (mode == PR_MODE_DELTA) {
        Put32(s_curSize);
        Put32(runs);
        PutRuns();
    }
    s_inputCount = 0;
    s_eventCount = 0;
    s_radarCount = 0;
    s_radarUsed = 0;
    s_poseCount = 0;
    s_prevHadView = s_hasView;
    s_lastFrame = number;
    if (s_hasView && mode != PR_MODE_SAME) {
        memcpy(s_prev, s_cur, s_curSize);
        s_prevSize = s_curSize;
    }
    if (s_endPending) {
        s_endPending = 0;
        s_hasView = 0;
        s_prevHadView = 0;
    }
    return 0;
}

void PrScopes(unsigned number, unsigned tick)
{
    if (s_bin == NULL)
        return;
    DlScopeDigest scopes[DL_SCOPE_COUNT];
    DlLastScopes(scopes);
    fprintf(s_scopes, "%u %u", number, tick);
    int k;
    for (k = 0; k < DL_SCOPE_COUNT; k++) {
        fprintf(s_scopes, " %u ", scopes[k].count);
        PutHash(scopes[k].ordered);
        fputc(' ', s_scopes);
        PutHash(scopes[k].set);
    }
    fprintf(s_scopes, " %u ", s_soundCount);
    PutHash(s_soundHash);
    fputc('\n', s_scopes);
    s_soundHash = kHashOffset;
    s_soundCount = 0;
}
