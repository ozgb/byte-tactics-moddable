#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <vector>

#include "../src/state/sim_globals.h"
#include "../src/state/sim_events.h"
#include "../src/state/game_rand.h"
#include "../src/state/sim_radar.h"
#include "../src/state/load_data.h"
#include "../interfaces/host.h"
#include "../src/state/block.h"
#include "../src/state/alloc_hooks.h"
#include "../src/util/vec3.h"
#include "../src/harness/replay.h"
#include "../src/game/game.h"
#include "../src/util/math.h"
#include "../link/globals.h"

SimGlobals* g_simGlobals = 0;
Game* g_game = 0;

const AllocHooks* g_allocHooks = 0;
const char g_errorCaption[20] = "Error";

static unsigned int s_streams[2];
static FILE* s_out;
static const char* s_fault = "";
static int s_testMode = 1;
static const char* s_call = "record";

static bool Fault(const char* name)
{
    return strcmp(s_fault, name) == 0;
}

ReplayGate& ReplayGateRef()
{
    static ReplayGate gate;
    return gate;
}

SimGlobals& __stdcall SimCreate()
{
    static char storage[sizeof(SimGlobals)];
    return *(SimGlobals*)storage;
}

unsigned int* __cdecl SimRandStream(int stream)
{
    return &s_streams[stream];
}

void* __cdecl SimAlloc(unsigned int size)
{
    return calloc(size ? size : 1, 1);
}

void __cdecl SimBlockTrack(void**) {}

void HOST_CALL host_message(void*, const char*, const char*, unsigned int) {}

void __cdecl RotatePoint2D(short, int*) {}

void __cdecl RotatePoint2D(int, int*) {}

int HarnessTestMode()
{
    return s_testMode;
}

void __stdcall HarnessSimEventSlot(unsigned) {}

static void __stdcall Fatal(const char* msg)
{
    fprintf(s_out, "%s\t", s_call);
    if (strcmp(msg, "The sim event queue is full.") == 0) {
        fprintf(s_out, "\"full\"\n");
    } else {
        fprintf(s_out, "{\"error\": \"fatal\", \"message\": \"");
        for (const char* c = msg; *c; c++) {
            if (*c == '"' || *c == '\\')
                fprintf(s_out, "\\%c", *c);
            else if ((unsigned char)*c < 0x20)
                fprintf(s_out, "\\u%04x", (unsigned)*c);
            else
                fputc(*c, s_out);
        }
        fprintf(s_out, "\"}\n");
    }
    fclose(s_out);
    exit(0);
}

void __stdcall FatalError(const char* msg)
{
    Fatal(msg);
}

static unsigned long Num(const char* s)
{
    return strtoul(s, 0, 10);
}

static RandStream StreamOf(const char* s)
{
    return strcmp(s, "load") == 0 ? RAND_STREAM_LOAD : RAND_STREAM_MAIN;
}

static unsigned int Word()
{
    return g_randomSeed;
}

static int s_randCalls = 0;

static bool RunRand(const char* op, char** a, int n)
{
    if (strcmp(op, "srand") == 0 && n >= 2) {
        RandStream s = StreamOf(a[0]);
        GameSrand(s, (unsigned int)Num(a[1]));
        fprintf(s_out, "%s\t%u\n", op, GameHoldrand(s));
    } else if (strcmp(op, "rand") == 0 && n >= 1) {
        if (strcmp(a[0], "main") != 0 && strcmp(a[0], "load") != 0 && Num(a[0]) > 1) {
            int v = GameRand((RandStream)Num(a[0]));
            fprintf(s_out, "%s\t[%d,null]\n", op, v);
            return true;
        }
        RandStream s = strcmp(a[0], "main") == 0 || strcmp(a[0], "load") == 0 ? StreamOf(a[0]) : (RandStream)Num(a[0]);
        if (++s_randCalls == 3 && Fault("rand_skip"))
            GameRand(s);
        int v = GameRand(s);
        fprintf(s_out, "%s\t[%d,%u]\n", op, v, GameHoldrand(s));
    } else if (strcmp(op, "shuffle") == 0 && n >= 2) {
        RandStream s = StreamOf(a[0]);
        int v = GameShuffleDraw(s)((int)Num(a[1]));
        fprintf(s_out, "%s\t[%d,%u]\n", op, v, GameHoldrand(s));
    } else if (strcmp(op, "seed") == 0 && n >= 1) {
        SeedRandom((unsigned int)Num(a[0]));
        fprintf(s_out, "%s\t%u\n", op, Word());
    } else if (strcmp(op, "int") == 0 && n >= 1) {
        int v = RandomInt((int)strtol(a[0], 0, 10));
        fprintf(s_out, "%s\t[%d,%u]\n", op, v, Word());
    } else if (strcmp(op, "state") == 0) {
        fprintf(s_out, "%s\t[%u,%u,%u]\n", op, GameHoldrand(RAND_STREAM_MAIN), GameHoldrand(RAND_STREAM_LOAD), Word());
    } else {
        return false;
    }
    return true;
}

static void PutRecord(const SimEvent& e)
{
    fprintf(s_out, "[%u,%u,%u,[%u,%u,%u,%u,%u,%u]]", (unsigned)e.kind, (unsigned)e.flags, e.tick, e.args[0], e.args[1], e.args[2], e.args[3], e.args[4], e.args[5]);
}

static void PutCounters(const SimEventQueue& q, bool reserved)
{
    fprintf(s_out, "[%u,%u,%u", q.head, q.tail, q.dropped);
    if (reserved)
        fprintf(s_out, ",%u", q.reserved);
    fprintf(s_out, "]");
}

static bool s_queueAbsent;
static bool s_arenaAbsent;
static bool s_queueMade;
static bool s_arenaMade;

static SimEventQueue* Queue()
{
    if (!s_queueAbsent && !s_queueMade) {
        SimEventsCreate();
        SimEventsClear();
        s_queueMade = true;
    }
    return s_queueMade ? &SimEvents() : 0;
}

static bool RunEvents(const char* op, char** a, int n)
{
    static SimEventQueue dummy;
    SimEventQueue* queue = 0;
    bool needs = strcmp(op, "record") == 0 || strcmp(op, "repeat") == 0 || strcmp(op, "counters") == 0 || strcmp(op, "ring") == 0 || strcmp(op, "pending") == 0 || strcmp(op, "drain") == 0;
    if (needs)
        queue = Queue();
    SimEventQueue& q = queue ? *queue : dummy;
    if (needs && !queue && !(strcmp(op, "record") == 0 || strcmp(op, "repeat") == 0)) {
        fprintf(s_out, "%s\tnull\n", op);
        return true;
    }
    if (strcmp(op, "mode") == 0 && n >= 1) {
        s_testMode = strcmp(a[0], "test") == 0;
        fprintf(s_out, "%s\tnull\n", op);
    } else if (strcmp(op, "tick") == 0 && n >= 1) {
        g_game->ticks = (int)Num(a[0]);
        fprintf(s_out, "%s\tnull\n", op);
    } else if ((strcmp(op, "record") == 0 && n >= 2 && n <= 14) || (strcmp(op, "repeat") == 0 && n >= 3 && n <= 15)) {
        s_call = op;
        bool rep = op[1] == 'e' && op[2] == 'p';
        const char** b = (const char**)a + (rep ? 1 : 0);
        unsigned int times = rep ? (unsigned int)Num(a[0]) : 1;
        unsigned int args[12] = {};
        unsigned int count = (unsigned int)(n - 2 - (rep ? 1 : 0));
        for (unsigned int i = 0; i < count; i++)
            args[i] = (unsigned int)Num(b[2 + i]);
        for (unsigned int t = 0; t < times; t++) {
            unsigned int before = q.tail;
            RecordSimEvent((SimEventKind)Num(b[0]), (unsigned int)Num(b[1]), args, count);
            if (count > 6 && q.tail == before + 2 && Fault("events_continuation"))
                q.records[(before + 1) % SIM_EVENT_CAPACITY].flags &= (unsigned short)~SIM_EVENT_CONTINUED;
        }
        if (!queue) {
            fprintf(s_out, "%s\tnull\n", op);
            return true;
        }
        fprintf(s_out, "%s\t", op);
        PutCounters(q, false);
        fprintf(s_out, "\n");
    } else if (strcmp(op, "absent") == 0 && n >= 1) {
        if (strcmp(a[0], "queue") == 0)
            s_queueAbsent = true;
        else
            s_arenaAbsent = true;
        fprintf(s_out, "%s\tnull\n", op);
    } else if (strcmp(op, "capture") == 0 && n >= 1) {
        s_call = "capture";
        if (!s_arenaAbsent && !s_arenaMade) {
            SimCaptureCreate();
            s_arenaMade = true;
        }
        unsigned int offset = 0;
        void* got = SimCaptureAlloc((unsigned int)Num(a[0]), &offset);
        if (!s_arenaMade) {
            fprintf(s_out, "%s\tnull\n", op);
        } else {
            SimRadarArena& arena = SimCapture();
            if (got)
                fprintf(s_out, "%s\t[%u,%u,%u]\n", op, offset, arena.used, arena.dropped);
            else
                fprintf(s_out, "%s\t[null,%u,%u]\n", op, arena.used, arena.dropped);
        }
    } else if (strcmp(op, "load_begin") == 0 && n >= 1) {
        s_call = "load_begin";
        if (Num(a[0]) == 1)
            LoadDataBeginMatch();
        else
            LoadDataBegin();
        fprintf(s_out, "%s\tnull\n", op);
    } else if (strcmp(op, "load_end") == 0 && n >= 1) {
        s_call = "load_end";
        LoadDataEnd();
        if (Num(a[0]) == 0)
            LoadDataMark();
        fprintf(s_out, "%s\tnull\n", op);
    } else if (strcmp(op, "load_alloc") == 0 && n >= 1) {
        s_call = "load_alloc";
        unsigned int at = LoadDataAlloc((unsigned int)Num(a[0]));
        fprintf(s_out, "%s\t%u\n", op, at - 269484032u);
    } else if (strcmp(op, "counters") == 0) {
        fprintf(s_out, "%s\t", op);
        PutCounters(q, true);
        fprintf(s_out, "\n");
    } else if (strcmp(op, "ring") == 0 && n >= 1) {
        fprintf(s_out, "%s\t", op);
        PutRecord(q.records[Num(a[0]) % SIM_EVENT_CAPACITY]);
        fprintf(s_out, "\n");
    } else if (strcmp(op, "pending") == 0 || strcmp(op, "drain") == 0) {
        fprintf(s_out, "%s\t[", op);
        for (unsigned int i = q.head; i != q.tail; i++) {
            if (i != q.head)
                fprintf(s_out, ",");
            PutRecord(q.records[i % SIM_EVENT_CAPACITY]);
        }
        fprintf(s_out, "]\n");
        if (op[0] == 'd')
            q.head = q.tail;
    } else {
        return false;
    }
    return true;
}

int main(int argc, char** argv)
{
    if (argc < 4)
        return 2;
    bool rand = strcmp(argv[1], "rand") == 0;
    if (!rand && strcmp(argv[1], "events") != 0)
        return 2;
    if (getenv("BT_CORE_FAULT"))
        s_fault = getenv("BT_CORE_FAULT");
    FILE* calls = fopen(argv[2], "rb");
    if (!calls)
        return 2;
    s_out = fopen(argv[3], "wb");
    if (!s_out)
        return 2;
    static char simStorage[sizeof(SimGlobals)];
    g_simGlobals = (SimGlobals*)simStorage;
    static char gameStorage[sizeof(Game)];
    g_game = (Game*)gameStorage;
    LoadDataAttach((unsigned char*)calloc(67108864, 1), 269484032, 67108864, Fatal);
    char line[0x1000];
    while (fgets(line, sizeof(line), calls)) {
        char* args[16];
        int n = 0;
        line[strcspn(line, "\r\n")] = 0;
        if (!line[0])
            continue;
        char* op = line;
        char* p = strchr(line, '\t');
        while (p && n < 16) {
            *p++ = 0;
            args[n++] = p;
            p = strchr(p, '\t');
        }
        if (!(rand ? RunRand(op, args, n) : RunEvents(op, args, n))) {
            fclose(s_out);
            return 2;
        }
        fflush(s_out);
    }
    fclose(calls);
    fclose(s_out);
    return 0;
}
