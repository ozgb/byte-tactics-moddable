#include <ctype.h>
#include <stdio.h>
#include <string.h>

#include "../../interfaces/view.h"
#include "display_log.h"
#include "presentation_record.h"
#include "view_fill.h"

enum {
    PR_MODE_NONE = 0,
    PR_MODE_WHOLE = 1,
    PR_MODE_DELTA = 2,
    PR_MODE_SAME = 3,
    PR_MATCH_LOADED = 1,
    PR_VERSION = 2,
    PR_MAP_BYTES = 256,
    PR_FROM_SAVE_AT = 20,
    PR_INTERFACE_AT = 288,
    PR_PAGE_COUNT_AT = 292,
    PR_PAGE_BITS_AT = 296,
    PR_PAGE_BITS_MAX = 5001,
    PR_INTERFACE_KIND = 9,
    PR_MAX_INPUTS = 256,
    PR_MAX_EVENTS = 16 * VIEW_MAX_MESSAGES,
    PR_RUN_GAP = 8
};

struct PrEvent {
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
static PrEvent s_events[PR_MAX_EVENTS];
static int s_eventCount = 0;

static const unsigned char* s_cur = NULL;
static unsigned s_curSize = 0;
static int s_hasView = 0;
static int s_prevHadView = 0;
static unsigned char s_prev[sizeof(PlayerView)];
static unsigned s_prevSize = 0;

static const unsigned __int64 kHashOffset = 0xcbf29ce484222325ui64;
static const unsigned __int64 kHashPrime = 0x100000001b3ui64;
static unsigned __int64 s_soundHash = kHashOffset;
static unsigned s_soundCount = 0;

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
    Put16(640);
    Put16(480);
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

void PrMatchLoaded(const char* map, int fromSave, int cameraX, int cameraZ)
{
    if (s_bin == NULL)
        return;
    char name[PR_MAP_BYTES];
    memset(name, 0, sizeof name);
    strncpy(name, map, sizeof name - 1);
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
    Put32((unsigned)type);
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

void PrInterfaceEvent(int type)
{
    if (s_bin == NULL)
        return;
    if (s_inputCount >= PR_MAX_INPUTS) {
        Fail("testmode: more input events in a frame than the presentation recording holds\n");
        return;
    }
    s_inputKind[s_inputCount] = PR_INTERFACE_KIND;
    s_inputA[s_inputCount] = type;
    s_inputB[s_inputCount] = 0;
    s_inputCount++;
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

void PrTick(unsigned tick, const unsigned char* view, unsigned size, const ViewMessage* messages, unsigned messageCount)
{
    if (s_bin == NULL)
        return;
    s_cur = view;
    s_curSize = size;
    s_hasView = 1;
    if (s_eventCount + (int)messageCount > PR_MAX_EVENTS) {
        Fail("testmode: more sim events since the last frame than the presentation recording holds\n");
        return;
    }
    unsigned i;
    for (i = 0; i < messageCount; i++) {
        s_events[s_eventCount].tick = (int)tick;
        s_events[s_eventCount].message = messages[i];
        s_eventCount++;
    }
}

void PrLoadBegins()
{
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
    int matchEvent = (s_hasView && !s_prevHadView) ? PR_MATCH_LOADED : 0;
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
    for (i = 0; i < s_inputCount; i++) {
        Put32((unsigned)s_inputKind[i]);
        Put32((unsigned)s_inputA[i]);
        Put32((unsigned)s_inputB[i]);
    }
    for (i = 0; i < s_eventCount; i++) {
        Put32((unsigned)s_events[i].tick);
        fwrite(&s_events[i].message, 1, sizeof(ViewMessage), s_bin);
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
    s_prevHadView = s_hasView;
    if (s_hasView && mode != PR_MODE_SAME) {
        memcpy(s_prev, s_cur, s_curSize);
        s_prevSize = s_curSize;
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
