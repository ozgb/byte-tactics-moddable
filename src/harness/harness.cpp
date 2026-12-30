#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#include <float.h>
#include <time.h>
#include <stdarg.h>

#define Mission MissionView
#define TdfRecord TdfRecordView
#define TdfFile TdfFileView
#include "../../include/ta_types.h"
#undef Mission
#undef TdfRecord
#undef TdfFile
#include "../map/mission.h"
#include "condition_class.h"
#include "../../interfaces/seams.h"
#include "harness_events.h"
#include "share_packets.h"
#include "display_log.h"
#include "presentation_record.h"
#include "view_fill.h"

extern Game* g_game;

void __stdcall SetMissionType(int owner);
void __stdcall ResetPlayerSlots(void);
void ApplySlotsToGamePlayers();
void InitMissionStatus();
char IsMemSet();
int GetMemSetValue();
void __stdcall MakeDirectoryPath(char* path);
int __stdcall SaveGameFile(char* path, char* description, int gameId);
HapiBank* __stdcall OpenSummaryBank(char* name);
void __stdcall FreeSummaryBank(void* handle);
HapiBank* __stdcall OpenHapiBank(char* path);
char* HarnessBankString(HapiBank* bank, char* item, char* def);

enum { MAX_PLAYERS = 10 };

struct PlayerSpec {
    int named;
    int human;
    char side[64];
    int sideLine;
    int team;
    int color;
    int metal;
    int energy;
    int metalLine;
    int energyLine;
    int remote;
    int remoteLine;
    int metalStorage;
    int metalStorageLine;
    int energyStorage;
    int energyStorageLine;
    int shareMetal;
    int shareMetalLine;
    int shareEnergy;
    int shareEnergyLine;
    int shareMapping;
    int shareMappingLine;
};

static int s_testMode = 0;
static unsigned s_gameSeed = 1;
static unsigned s_crtSeed = 1;
static unsigned s_viewSeed = 1;
static unsigned s_viewState = 1;
static unsigned s_viewDraws = 0;
static unsigned s_fpuControlWord = 0x9001F;
static PlayerSpec s_players[MAX_PLAYERS];
static char s_map[0x104];
static int s_mapLine = 0;
static unsigned s_gameType = 2;
static int s_gameTypeLine = 0;
static char s_campaign[0x104];
static int s_campaignLine = 0;
static int s_commanderDeathLine = 0;
static int s_mappingLine = 0;
static int s_lineOfSightLine = 0;
static int s_losTypeLine = 0;
static int s_startPositionsLine = 0;
static unsigned s_difficulty = 1;
static unsigned s_commanderDeath = 1;
static unsigned s_mapping = 1;
static unsigned s_lineOfSight = 1;
static unsigned s_losType = 1;
static unsigned s_fixedLocations = 1;
static int s_localPlayer = -1;
static int s_localPlayerLine = 0;
static int s_remoteSlots = 0;
static SharePackets s_sharePackets;
static int s_sharePacketsLost = 0;
static unsigned s_ticks = 0;
static unsigned s_saveTick = 0;
static int s_saveLine = 0;
static int s_started = 0;
static int s_dumpEnabled = 0;
static char s_scenarioPath[512];
static FILE* s_trace = NULL;
static int s_timing = 0;
static LARGE_INTEGER s_timingInit;
static LARGE_INTEGER s_timingMark;
static unsigned s_timingStartMs = 0;
static unsigned __int64 s_timingLoad = 0;
static unsigned __int64* s_timingRows = NULL;
static unsigned s_timingCount = 0;
static unsigned s_timingCapacity = 0;
static void TimingStepBegin();
static void TimingStepEnd(unsigned tick);
static void TimingFrame(unsigned tick);
static void TimingWrite();
static FILE* s_dump = NULL;
static FILE* s_sound = NULL;
static char s_soundBuffer[4096];
static FILE* s_ui = NULL;
static FILE* s_events = NULL;
static char s_eventsBuffer[4096];
static int s_eventPhase = -1;
static int s_eventSuppress = 0;
static char s_uiBuffer[4096];
static int s_uiMute = 0;
static FILE* s_iface = NULL;
static int s_ifaceOpen = 0;
enum { FRAME_LIMIT = 64 };
static unsigned s_frameTicks[FRAME_LIMIT];
static unsigned s_frameCount = 0;
static unsigned s_frameNext = 0;
static int s_frameLine = 0;
static unsigned s_dumpTick = 0;
static int s_displayAll = 0;
static int s_displayTickLine = 0;
static unsigned s_displayTick = 0;
static int s_displayTickDone = 0;
static unsigned s_displayFrames = 0;
static const unsigned kFrameClockStepMs = 33;
static unsigned s_frameClockMs = 0;
static unsigned s_frameClockRead = 0;
static unsigned s_displaySteps = 0;
static unsigned s_stepsPerFrame = 1;
static int s_screenWidth = 640;
static int s_screenHeight = 480;
static int s_screenLine = 0;
static char s_loadName[64];
static int s_loadLine = 0;
static int s_frontend = 0;
static int s_frontendLine = 0;
static unsigned s_afterEnd = 0;
static int s_afterEndLine = 0;
static int s_matchOver = 0;
static unsigned s_framesAfterEnd = 0;
static unsigned s_endTick = 0;
static char s_menuDecidedKey[32];
static int s_menuDecidedLine = 0;
static int s_playerSlots = 0;
static int s_playerSlotsLine = 0;
extern int g_directXCheckDone;
extern int g_noSoundDriverShown;
extern int g_cdPlayerDialogShown;
static char s_decidedKey[32];
static int s_decidedLine = 0;
static int s_loadAhead = 0;
static const char s_savePath[] = "savegame\\harness.sav";
typedef Table_0047ae60 OptionsTable;
static const char s_optionsPath[] = "savegame\\harness.opt";
static OptionsTable s_savedOptions;

static int s_record = 0;

static void Fail(const char* text)
{
    DWORD written;
    OutputDebugStringA(text);
    WriteFile(GetStdHandle(STD_ERROR_HANDLE), text, (DWORD)strlen(text), &written, NULL);
    ExitProcess(2);
}

void PrFailed(const char* text)
{
    Fail(text);
}

static void FailLine(int lineNo, const char* what, const char* key, const char* detail)
{
    char msg[900];
    sprintf(msg, "testmode: scenario line %d: %s %s%s\n", lineNo, key, what, detail);
    Fail(msg);
}

static unsigned ParseNumber(int lineNo, const char* key, const char* value)
{
    char* end;
    unsigned number = strtoul(value, &end, 0);
    if (end == value || *end != '\0') {
        char detail[600];
        sprintf(detail, ", got \"%s\"", value);
        FailLine(lineNo, "needs a number", key, detail);
    }
    return number;
}

static unsigned ParseRange(int lineNo, const char* key, const char* value, unsigned max)
{
    unsigned number = ParseNumber(lineNo, key, value);
    if (number > max) {
        char what[64];
        sprintf(what, "must be at most %u", max);
        FailLine(lineNo, what, key, "");
    }
    return number;
}

static void InitPlayerSpecs()
{
    for (int i = 0; i < MAX_PLAYERS; i++) {
        PlayerSpec* p = &s_players[i];
        memset(p, 0, sizeof *p);
        p->team = 5;
        p->color = i;
        p->metal = 1000;
        p->energy = 1000;
    }
}

static void ReadPlayerKey(int lineNo, const char* key, const char* value)
{
    int slot = key[6] - '0';
    const char* field = key + 8;
    PlayerSpec* p = &s_players[slot];
    p->named = 1;
    if (strcmp(field, "controller") == 0) {
        if (strcmp(value, "ai") == 0)
            p->human = 0;
        else if (strcmp(value, "human") == 0)
            p->human = 1;
        else
            FailLine(lineNo, "must be ai or human", key, "");
    } else if (strcmp(field, "side") == 0) {
        if (strlen(value) >= sizeof p->side)
            FailLine(lineNo, "is too long", key, "");
        strcpy(p->side, value);
        p->sideLine = lineNo;
    } else if (strcmp(field, "team") == 0) {
        p->team = ParseRange(lineNo, key, value, 5);
    } else if (strcmp(field, "color") == 0) {
        p->color = ParseRange(lineNo, key, value, 9);
    } else if (strcmp(field, "metal") == 0) {
        p->metal = ParseNumber(lineNo, key, value);
        p->metalLine = lineNo;
    } else if (strcmp(field, "energy") == 0) {
        p->energy = ParseNumber(lineNo, key, value);
        p->energyLine = lineNo;
    } else if (strcmp(field, "remote") == 0) {
        p->remote = ParseRange(lineNo, key, value, 1);
        p->remoteLine = lineNo;
    } else if (strcmp(field, "metal_storage") == 0) {
        p->metalStorage = ParseNumber(lineNo, key, value);
        p->metalStorageLine = lineNo;
    } else if (strcmp(field, "energy_storage") == 0) {
        p->energyStorage = ParseNumber(lineNo, key, value);
        p->energyStorageLine = lineNo;
    } else if (strcmp(field, "share_metal") == 0) {
        p->shareMetal = ParseNumber(lineNo, key, value);
        p->shareMetalLine = lineNo;
    } else if (strcmp(field, "share_energy") == 0) {
        p->shareEnergy = ParseNumber(lineNo, key, value);
        p->shareEnergyLine = lineNo;
    } else if (strcmp(field, "share_mapping") == 0) {
        p->shareMapping = ParseRange(lineNo, key, value, 1);
        p->shareMappingLine = lineNo;
    } else {
        FailLine(lineNo, "is not a known key", key, "");
    }
}


enum { MAX_ORDERS = 256, ORDER_LINE_TEXT = 128 };

enum OrderKind {
    ORDER_MOVE, ORDER_ATTACK, ORDER_BUILD, ORDER_PATROL, ORDER_GUARD, ORDER_RECLAIM,
    ORDER_DGUN, ORDER_UNLOAD, ORDER_LOAD, ORDER_REPAIR, ORDER_TELEPORT, ORDER_CAPTURE,
    ORDER_STOP, ORDER_CLOAK, ORDER_ACTIVATE, ORDER_DEACTIVATE, ORDER_MOVESTATE, ORDER_FIRESTATE,
    ORDER_SELFDESTRUCT, ORDER_QBUILD, ORDER_KINDS
};

struct OrderMode {
    const char* name;
    unsigned char mode;
    const char* mission;
};

static const OrderMode s_orderModes[ORDER_KINDS] = {
    { "move", 2, "" }, { "attack", 3, "" }, { "build", 0xe, "" }, { "patrol", 9, "" },
    { "guard", 7, "" }, { "reclaim", 0xc, "" }, { "dgun", 4, "" }, { "unload", 5, "" },
    { "load", 6, "" }, { "repair", 8, "" }, { "teleport", 0xb, "" }, { "capture", 0xd, "" },
    { "stop", 0, "STOP" }, { "cloak", 0, "CLOAK_ON" }, { "activate", 0, "ACTIVATE" },
    { "deactivate", 0, "DEACTIVATE" }, { "movestate", 0, "STANDING_MOVEORDER" },
    { "firestate", 0, "STANDING_FIREORDER" }, { "selfdestruct", 0, "SELFDESTRUCT" }, { "qbuild", 0, "" }
};

static int* s_noPosition;

static int OrderTakesNoTarget(int kind)
{
    return kind >= ORDER_STOP && kind != ORDER_QBUILD ? 1 : 0;
}

struct UnitSelector {
    int slot;
    int all;
    int count;
    char type[40];
};

struct ScriptedOrder {
    int lineNo;
    unsigned tick;
    UnitSelector who;
    int kind;
    int queue;
    int argument;
    int hasUnitTarget;
    UnitSelector targetUnit;
    int x;
    int z;
    char buildType[40];
};

static ScriptedOrder s_orders[MAX_ORDERS];
static int s_orderCount = 0;

struct ScriptedSpawn {
    int lineNo;
    unsigned tick;
    int slot;
    int x;
    int z;
    char unit[40];
};

static ScriptedSpawn s_spawns[MAX_ORDERS];
static int s_spawnCount = 0;

enum { CONSOLE_TEXT = 0x4f };

struct ScriptedConsole {
    int lineNo;
    unsigned tick;
    char text[CONSOLE_TEXT + 1];
    char word[40];
};

static ScriptedConsole s_consoles[MAX_ORDERS];
static int s_consoleCount = 0;

static const char* const s_consoleAllowed[] = {
    "give", "nometal", "noenergy", "shareenergy", "sharemetal", "shareall", "setsharemetal", "setshareenergy",
    "meteor", "burnall", "burnone", "feature", "kill", "reload", "reloadaiprofiles", "los", "lostype", "radar",
    "mapping", "nowisee", "ai", "atm", "assign", "control", "doubleshot", "halfshot", "drop", "edge", "ilose",
    "iwin", "move", "search", "sealevel", "selectable", "shootall", "treedeath", "view", "assert", "dprint",
    "mem", "zbuffer", "now", "iface", "plan", "weight", "limit", "printweights", "musicmode", "cdplay", "cdstop"
};

static char* NextToken(char** cursor)
{
    char* s = *cursor;
    while (*s == ' ' || *s == '\t')
        s++;
    if (*s == '\0')
        return NULL;
    char* start = s;
    while (*s != '\0' && *s != ' ' && *s != '\t')
        s++;
    if (*s != '\0')
        *s++ = '\0';
    *cursor = s;
    return start;
}

static void ParseSelector(int lineNo, const char* text, UnitSelector* out)
{
    char detail[200];
    const char* colon = strchr(text, ':');
    memset(out, 0, sizeof *out);
    if (colon == NULL || colon != text + 1 || !isdigit((unsigned char)text[0])) {
        sprintf(detail, ", \"%.60s\" is not <slot>:all or <slot>:<unit type>:<n>", text);
        FailLine(lineNo, "has a bad unit selector", "order", detail);
    }
    out->slot = text[0] - '0';
    const char* rest = colon + 1;
    if (strcmp(rest, "all") == 0) {
        out->all = 1;
        return;
    }
    const char* second = strchr(rest, ':');
    if (second == NULL || second == rest || (size_t)(second - rest) >= sizeof out->type) {
        sprintf(detail, ", \"%.60s\" is not <slot>:all or <slot>:<unit type>:<n>", text);
        FailLine(lineNo, "has a bad unit selector", "order", detail);
    }
    memcpy(out->type, rest, second - rest);
    out->type[second - rest] = '\0';
    char* end;
    long n = strtol(second + 1, &end, 10);
    if (second[1] == '\0' || *end != '\0' || n < 1 || n > 4000) {
        sprintf(detail, ", \"%.60s\" needs a count of 1 or more after the unit type", text);
        FailLine(lineNo, "has a bad unit selector", "order", detail);
    }
    out->count = (int)n;
}

static int ParseCoordinate(int lineNo, const char* text)
{
    char* end;
    long v = strtol(text, &end, 10);
    if (*text == '\0' || *end != '\0' || v < 0 || v > 65535) {
        char detail[100];
        sprintf(detail, ", \"%.40s\" is not a world coordinate", text);
        FailLine(lineNo, "has a bad position", "order", detail);
    }
    return (int)v;
}

static void ReadOrder(int lineNo, char* value)
{
    char* cursor = value;
    char* tickText = NextToken(&cursor);
    char* whoText = NextToken(&cursor);
    char* kindText = NextToken(&cursor);
    if (kindText == NULL)
        FailLine(lineNo, "needs <tick> <unit selector> <kind> <target>", "order", "");
    if (s_orderCount >= MAX_ORDERS)
        FailLine(lineNo, "is past the limit of 256 order lines", "order", "");
    ScriptedOrder* o = &s_orders[s_orderCount++];
    memset(o, 0, sizeof *o);
    o->lineNo = lineNo;
    o->tick = ParseNumber(lineNo, "order", tickText);
    if (o->tick == 0)
        FailLine(lineNo, "needs a tick of at least 1", "order", "");
    ParseSelector(lineNo, whoText, &o->who);
    o->kind = -1;
    if (kindText && kindText[0] == '+') {
        o->queue = 1;
        kindText++;
    }
    for (int i = 0; i < ORDER_KINDS; i++) {
        if (strcmp(kindText, s_orderModes[i].name) == 0)
            o->kind = i;
    }
    if (o->kind < 0) {
        char detail[100];
        sprintf(detail, ", \"%.40s\" is not a known order kind", kindText);
        FailLine(lineNo, "has an unknown kind", "order", detail);
    }
    if (OrderTakesNoTarget(o->kind)) {
        if (o->kind == ORDER_CLOAK) {
            char* state = NextToken(&cursor);
            if (!state || (strcmp(state, "on") != 0 && strcmp(state, "off") != 0))
                FailLine(lineNo, "needs on or off after cloak", "order", "");
            o->argument = strcmp(state, "on") == 0;
        } else if (o->kind == ORDER_MOVESTATE || o->kind == ORDER_FIRESTATE) {
            char* state = NextToken(&cursor);
            if (!state || state[0] < '0' || state[0] > '2' || state[1] != '\0')
                FailLine(lineNo, "needs a state of 0, 1 or 2", "order", "");
            o->argument = state[0] - '0';
        }
        if (NextToken(&cursor))
            FailLine(lineNo, "has extra words after the target", "order", "");
        return;
    }
    if (o->kind == ORDER_QBUILD) {
        char* type = NextToken(&cursor);
        if (!type || strlen(type) >= sizeof o->buildType)
            FailLine(lineNo, "needs a unit type to queue", "order", "");
        strcpy(o->buildType, type);
        char* countText = NextToken(&cursor);
        o->argument = !countText ? 1 : (int)ParseNumber(lineNo, "order", countText);
        if (o->argument < 1 || o->argument > 99)
            FailLine(lineNo, "needs a queue count of 1 to 99", "order", "");
        if (NextToken(&cursor))
            FailLine(lineNo, "has extra words after the target", "order", "");
        return;
    }
    if (o->kind == ORDER_BUILD) {
        char* type = NextToken(&cursor);
        if (type == NULL || strlen(type) >= sizeof o->buildType)
            FailLine(lineNo, "needs a unit type to build", "order", "");
        strcpy(o->buildType, type);
    }
    char* first = NextToken(&cursor);
    if (first == NULL)
        FailLine(lineNo, "needs a target", "order", "");
    if (strchr(first, ':') != NULL && o->kind != ORDER_BUILD) {
        o->hasUnitTarget = 1;
        ParseSelector(lineNo, first, &o->targetUnit);
        if (o->targetUnit.all)
            FailLine(lineNo, "needs a target selector of the form <slot>:<unit type>:<n>", "order", "");
    } else {
        char* second = NextToken(&cursor);
        if (second == NULL)
            FailLine(lineNo, "needs a target of x z or a unit selector", "order", "");
        o->x = ParseCoordinate(lineNo, first);
        o->z = ParseCoordinate(lineNo, second);
    }
    if (NextToken(&cursor) != NULL)
        FailLine(lineNo, "has extra words after the target", "order", "");
}

static void ReadSpawn(int lineNo, char* value)
{
    char* cursor = value;
    char* tickText = NextToken(&cursor);
    char* slotText = NextToken(&cursor);
    char* unitText = NextToken(&cursor);
    char* xText = NextToken(&cursor);
    char* zText = NextToken(&cursor);
    if (zText == NULL || NextToken(&cursor) != NULL)
        FailLine(lineNo, "needs <tick> <slot> <unit> <x> <z>", "spawn", "");
    if (s_spawnCount >= MAX_ORDERS)
        FailLine(lineNo, "is past the limit of 256 spawn lines", "spawn", "");
    ScriptedSpawn* sp = &s_spawns[s_spawnCount++];
    memset(sp, 0, sizeof *sp);
    sp->lineNo = lineNo;
    sp->tick = ParseNumber(lineNo, "spawn", tickText);
    if (sp->tick == 0)
        FailLine(lineNo, "needs a tick of at least 1", "spawn", "");
    if (slotText[0] < '0' || slotText[0] > '9' || slotText[1] != '\0') {
        char detail[100];
        sprintf(detail, ", \"%.40s\" is not a slot from 0 to 9", slotText);
        FailLine(lineNo, "has a bad slot", "spawn", detail);
    }
    sp->slot = slotText[0] - '0';
    if (strlen(unitText) >= sizeof sp->unit)
        FailLine(lineNo, "has a unit type name that is too long", "spawn", "");
    strcpy(sp->unit, unitText);
    sp->x = ParseCoordinate(lineNo, xText);
    sp->z = ParseCoordinate(lineNo, zText);
}

static void ReadConsole(int lineNo, char* value)
{
    char* cursor = value;
    char* tickText = NextToken(&cursor);
    while (*cursor == ' ' || *cursor == '\t')
        cursor++;
    if (*cursor != '+')
        FailLine(lineNo, "needs <tick> +<command>", "console", "");
    if (s_consoleCount >= MAX_ORDERS)
        FailLine(lineNo, "is past the limit of 256 console lines", "console", "");
    if (strlen(cursor) > CONSOLE_TEXT)
        FailLine(lineNo, "is longer than 79 characters", "console", "");
    ScriptedConsole* c = &s_consoles[s_consoleCount++];
    memset(c, 0, sizeof *c);
    c->lineNo = lineNo;
    c->tick = ParseNumber(lineNo, "console", tickText);
    if (c->tick == 0)
        FailLine(lineNo, "needs a tick of at least 1", "console", "");
    strcpy(c->text, cursor + 1);
    const char* word = c->text;
    while (*word == ' ' || *word == '\t')
        word++;
    int length = 0;
    while (word[length] != '\0' && word[length] != ' ' && word[length] != '\t')
        length++;
    if (length == 0)
        FailLine(lineNo, "needs a command after the +", "console", "");
    if (length >= (int)sizeof c->word)
        FailLine(lineNo, "has a command word that is too long", "console", "");
    memcpy(c->word, word, length);
    c->word[length] = '\0';
}

void __stdcall HarnessSoundEvent(const char* kind, int index, const char* file, const int* volume, const int* position);

static void ConsoleMusicEvent(const ScriptedConsole* c)
{
    static const struct {
        const char* word;
        int kind;
    } events[] = { { "musicmode", PR_MUSIC_MODE_KIND }, { "cdplay", PR_MUSIC_PLAY_KIND }, { "cdstop", PR_MUSIC_STOP_KIND } };
    for (unsigned i = 0; i < sizeof events / sizeof events[0]; i++) {
        if (_stricmp(c->word, events[i].word) != 0)
            continue;
        const char* rest = c->text;
        while (*rest == ' ' || *rest == '\t')
            rest++;
        rest += strlen(c->word);
        if (events[i].kind == PR_MUSIC_STOP_KIND)
            HarnessSoundEvent("music_stop", -1, NULL, NULL, NULL);
        PrMusicEvent(events[i].kind, events[i].kind == PR_MUSIC_STOP_KIND ? 0 : atoi(rest));
    }
}

static int ConsoleWordAllowed(const char* word)
{
    for (unsigned i = 0; i < sizeof s_consoleAllowed / sizeof s_consoleAllowed[0]; i++) {
        if (_stricmp(word, s_consoleAllowed[i]) == 0)
            return 1;
    }
    return 0;
}

enum { MAX_INPUTS = 1024 };

struct ScriptedInput {
    int lineNo;
    unsigned tick;
    unsigned frame;
    int delivered;
    unsigned type;
    unsigned a;
    int x;
    int y;
    int mouse;
};

static ScriptedInput s_inputs[MAX_INPUTS];
static int s_inputCount = 0;
static int s_altHeld = 0;
static unsigned s_frameTick = 0;
static unsigned s_framesAtTick = 0;
static int s_debugKeys = 0;
enum { STOPPED_FRAME_LIMIT = 300 };

static unsigned ParseKeyName(int lineNo, const char* text)
{
    static const struct {
        const char* name;
        unsigned vk;
    } names[] = { { "shift", 0x10 }, { "ctrl", 0x11 }, { "alt", 0x12 }, { "esc", 0x1b } };
    for (unsigned i = 0; i < sizeof names / sizeof names[0]; i++) {
        if (strcmp(text, names[i].name) == 0)
            return names[i].vk;
    }
    if (text[0] == 'f' && isdigit((unsigned char)text[1])) {
        unsigned n = (unsigned)atoi(text + 1);
        if (n >= 1 && n <= 12 && (text[2] == '\0' || (isdigit((unsigned char)text[2]) && text[3] == '\0')))
            return 0x70 + n - 1;
    }
    if (text[1] == '\0' && isalpha((unsigned char)text[0]))
        return (unsigned)toupper((unsigned char)text[0]);
    if (text[1] == '\0' && isdigit((unsigned char)text[0]))
        return (unsigned char)text[0];
    unsigned vk = ParseNumber(lineNo, "input", text);
    if (vk < 1 || vk > 255)
        FailLine(lineNo, "needs a key code from 1 to 255", "input", "");
    return vk;
}

static int ParseScreenCoordinate(int lineNo, const char* text)
{
    unsigned v = ParseNumber(lineNo, "input", text);
    if (v > 0x7fffffffu)
        FailLine(lineNo, "has a position outside the window", "input", "");
    return (int)v;
}

static void ReadInput(int lineNo, char* value)
{
    char* cursor = value;
    char* tickText = NextToken(&cursor);
    char* kind = tickText != NULL ? NextToken(&cursor) : NULL;
    if (kind == NULL)
        FailLine(lineNo, "needs <tick> key|char|mouse and its details", "input", "");
    if (s_inputCount >= MAX_INPUTS)
        FailLine(lineNo, "is past the limit of 1024 input lines", "input", "");
    ScriptedInput* in = &s_inputs[s_inputCount++];
    memset(in, 0, sizeof *in);
    in->lineNo = lineNo;
    char* frameText = strchr(tickText, '.');
    if (frameText != NULL) {
        *frameText++ = '\0';
        in->frame = ParseNumber(lineNo, "input", frameText);
        if (in->frame == 0)
            FailLine(lineNo, "needs a frame of at least 1 after the dot", "input", "");
    }
    in->tick = ParseNumber(lineNo, "input", tickText);
    if (in->tick == 0 && in->frame == 0)
        FailLine(lineNo, "needs a tick of at least 1, or 0.<frame>", "input", "");
    if (strcmp(kind, "key") == 0) {
        char* direction = NextToken(&cursor);
        char* keyText = direction != NULL ? NextToken(&cursor) : NULL;
        if (keyText == NULL || (strcmp(direction, "down") != 0 && strcmp(direction, "up") != 0))
            FailLine(lineNo, "needs key down|up <key>", "input", "");
        in->type = strcmp(direction, "down") == 0 ? WM_KEYDOWN : WM_KEYUP;
        in->a = ParseKeyName(lineNo, keyText);
    } else if (strcmp(kind, "char") == 0) {
        char* charText = NextToken(&cursor);
        if (charText == NULL)
            FailLine(lineNo, "needs a character", "input", "");
        if (charText[1] == '\0') {
            in->a = (unsigned char)charText[0];
        } else {
            in->a = ParseNumber(lineNo, "input", charText);
            if (in->a < 1 || in->a > 255)
                FailLine(lineNo, "needs a character code from 1 to 255", "input", "");
        }
        in->type = WM_CHAR;
    } else if (strcmp(kind, "mouse") == 0) {
        in->mouse = 1;
        char* what = NextToken(&cursor);
        if (what == NULL)
            FailLine(lineNo, "needs mouse move or mouse left|right down|up", "input", "");
        int left = strcmp(what, "left") == 0;
        if (strcmp(what, "move") == 0) {
            in->type = WM_MOUSEMOVE;
        } else if (left || strcmp(what, "right") == 0) {
            char* direction = NextToken(&cursor);
            if (direction == NULL || (strcmp(direction, "down") != 0 && strcmp(direction, "up") != 0))
                FailLine(lineNo, "needs mouse left|right down|up", "input", "");
            int down = strcmp(direction, "down") == 0;
            in->type = left ? (down ? WM_LBUTTONDOWN : WM_LBUTTONUP)
                            : (down ? WM_RBUTTONDOWN : WM_RBUTTONUP);
        } else {
            FailLine(lineNo, "needs mouse move or mouse left|right down|up", "input", "");
        }
        char* xText = NextToken(&cursor);
        char* yText = xText != NULL ? NextToken(&cursor) : NULL;
        if (yText == NULL)
            FailLine(lineNo, "needs a window position x y", "input", "");
        in->x = ParseScreenCoordinate(lineNo, xText);
        in->y = ParseScreenCoordinate(lineNo, yText);
    } else {
        FailLine(lineNo, "needs key, char or mouse after the tick", "input", "");
    }
    if (NextToken(&cursor) != NULL)
        FailLine(lineNo, "has extra words after the event", "input", "");
}

static void CheckInputWindows()
{
    int i;
    for (i = 0; i < s_inputCount; i++) {
        const ScriptedInput* in = &s_inputs[i];
        if (in->mouse && (in->x >= s_screenWidth || in->y >= s_screenHeight)) {
            char detail[100];
            sprintf(detail, ", %d %d is outside the %d by %d window", in->x, in->y, s_screenWidth, s_screenHeight);
            FailLine(in->lineNo, "has a position outside the window", "input", detail);
        }
    }
}

static void CheckInputs()
{
    int i;
    int k;
    for (i = 0; i < s_inputCount; i++) {
        const ScriptedInput* in = &s_inputs[i];
        if (in->tick > s_ticks)
            FailLine(in->lineNo, "has a tick after the last tick", "input", "");
        if (in->tick == 0 && !s_frontend)
            FailLine(in->lineNo, "names a frame before tick 1", "input", ", which needs frontend 1");
        for (k = 0; k < i; k++) {
            if (s_inputs[k].tick == in->tick && s_inputs[k].frame == in->frame && s_inputs[k].mouse == in->mouse)
                FailLine(in->lineNo, in->mouse ? "is a second mouse event on its frame" : "is a second key event on its frame",
                         "input", ", the game takes one of each per frame");
        }
    }
    for (i = 0; i < s_inputCount; i++) {
        const ScriptedInput* up = &s_inputs[i];
        if (up->type != WM_LBUTTONUP && up->type != WM_RBUTTONUP)
            continue;
        unsigned downType = up->type == WM_LBUTTONUP ? WM_LBUTTONDOWN : WM_RBUTTONDOWN;
        const ScriptedInput* down = NULL;
        for (k = 0; k < s_inputCount; k++) {
            const ScriptedInput* c = &s_inputs[k];
            if (c->type == downType && c->tick <= up->tick && (down == NULL || c->tick > down->tick))
                down = c;
        }
        if (down == NULL || up->tick - down->tick <= 1)
            continue;
        int dragged = 0;
        for (k = 0; k < s_inputCount; k++) {
            const ScriptedInput* m = &s_inputs[k];
            if (m->type == WM_MOUSEMOVE && m->tick > down->tick && m->tick < up->tick
                && (abs(m->x - down->x) >= 32 || abs(m->y - down->y) >= 32))
                dragged = 1;
        }
        if (!dragged)
            FailLine(up->lineNo, "releases a button more than 1 tick after its press without a move of 32 units between",
                     "input", ", the game would take it for a click or a box by the clock");
    }
    if (s_inputCount != 0 && s_stepsPerFrame != 1)
        FailLine(s_inputs[0].lineNo, "needs steps_per_frame 1", "input", ", the UI takes its events once per frame");
}

static unsigned char s_keyDown[256];
static unsigned char s_keyPressed[256];
static int s_cursorX = 320;
static int s_cursorY = 240;
static int s_injecting = 0;
static unsigned s_injectMs = 0;

struct PendingMessage {
    unsigned msg;
    unsigned wparam;
    unsigned lparam;
    unsigned ms;
};

enum { MAX_PENDING = 64 };
static PendingMessage s_pending[MAX_PENDING];
static int s_pendingCount = 0;

static int InputScenario()
{
    return s_testMode && s_inputCount != 0;
}

static void SetKey(unsigned vk, int down)
{
    if (vk >= 256)
        return;
    if (down && !s_keyDown[vk])
        s_keyPressed[vk] = 1;
    s_keyDown[vk] = (unsigned char)down;
    if (vk == VK_LSHIFT || vk == VK_RSHIFT)
        s_keyDown[VK_SHIFT] = s_keyDown[VK_LSHIFT] || s_keyDown[VK_RSHIFT];
    else if (vk == VK_LCONTROL || vk == VK_RCONTROL)
        s_keyDown[VK_CONTROL] = s_keyDown[VK_LCONTROL] || s_keyDown[VK_RCONTROL];
    else if (vk == VK_LMENU || vk == VK_RMENU)
        s_keyDown[VK_MENU] = s_keyDown[VK_LMENU] || s_keyDown[VK_RMENU];
}

static void PushMessage(unsigned msg, unsigned wparam, unsigned lparam, unsigned ms)
{
    if (s_pendingCount >= MAX_PENDING)
        Fail("testmode: too many input messages waiting\n");
    s_pending[s_pendingCount].msg = msg;
    s_pending[s_pendingCount].wparam = wparam;
    s_pending[s_pendingCount].lparam = lparam;
    s_pending[s_pendingCount].ms = ms;
    s_pendingCount++;
}

static void UiLogInput(const ScriptedInput* in);

static void DeliverScriptedInput(const ScriptedInput* in)
{
    PrInput(in->type, in->type >= 0x200 ? in->x : (int)in->a, in->type >= 0x200 ? in->y : 0);
    unsigned ms = in->tick * 1000 / 30;
    unsigned type = in->type;
    unsigned buttons = 0;
    switch (type) {
    case WM_KEYDOWN:
    case WM_KEYUP:
        if (s_altHeld || in->a == 0x12)
            type = type == WM_KEYDOWN ? WM_SYSKEYDOWN : WM_SYSKEYUP;
        if (in->a == 0x12)
            s_altHeld = in->type == WM_KEYDOWN;
        SetKey(in->a, in->type == WM_KEYDOWN);
        if (in->type == WM_KEYDOWN)
            PushMessage(type, in->a, 0, ms);
        break;
    case WM_CHAR:
        PushMessage(type, in->a, 0, ms);
        break;
    default:
        if (type == WM_LBUTTONDOWN)
            SetKey(VK_LBUTTON, 1);
        else if (type == WM_LBUTTONUP)
            SetKey(VK_LBUTTON, 0);
        else if (type == WM_RBUTTONDOWN)
            SetKey(VK_RBUTTON, 1);
        else if (type == WM_RBUTTONUP)
            SetKey(VK_RBUTTON, 0);
        if (s_keyDown[VK_LBUTTON])
            buttons |= MK_LBUTTON;
        if (s_keyDown[VK_RBUTTON])
            buttons |= MK_RBUTTON;
        if (s_keyDown[VK_SHIFT])
            buttons |= MK_SHIFT;
        if (s_keyDown[VK_CONTROL])
            buttons |= MK_CONTROL;
        s_cursorX = in->x;
        s_cursorY = in->y;
        PushMessage(type, buttons, (unsigned)in->x | ((unsigned)in->y << 16), ms);
        break;
    }
    UiLogInput(in);
}

static void CheckFrameInputsBeforeTick(unsigned tick)
{
    int i;
    for (i = 0; i < s_inputCount; i++) {
        const ScriptedInput* in = &s_inputs[i];
        if (in->frame == 0 || in->delivered || in->tick >= tick)
            continue;
        char detail[100];
        sprintf(detail, ", the game ran tick %u first", tick);
        FailLine(in->lineNo, "names a frame after a tick that the game did not reach", "input", detail);
    }
}

static void HarnessFrameEnd(unsigned tick)
{
    int i;
    unsigned last = 0;
    if ((tick == 0 && !s_frontend) || tick > s_ticks)
        return;
    if (tick != s_frameTick) {
        s_frameTick = tick;
        s_framesAtTick = 0;
    }
    s_framesAtTick++;
    for (i = 0; i < s_inputCount; i++) {
        ScriptedInput* in = &s_inputs[i];
        if (in->frame == 0 || in->tick != tick)
            continue;
        if (in->frame > last)
            last = in->frame;
        if (in->frame == s_framesAtTick) {
            in->delivered = 1;
            DeliverScriptedInput(in);
        }
    }
    if (!s_matchOver && s_framesAtTick > last + STOPPED_FRAME_LIMIT) {
        char msg[100];
        sprintf(msg, "testmode: no tick ran for %u frames after tick %u\n", (unsigned)STOPPED_FRAME_LIMIT, tick);
        DlFlush();
        if (s_ui != NULL)
            fflush(s_ui);
        Fail(msg);
    }
}

extern void* g_display;
long __stdcall WindowProc(HWND hwnd, unsigned int msg, unsigned int wparam, unsigned int lparam);

void __stdcall HarnessDispatchInput()
{
    int i;
    if (!InputScenario())
        return;
    for (i = 0; i < s_pendingCount; i++) {
        s_injecting = 1;
        s_injectMs = s_pending[i].ms;
        WindowProc(*(HWND*)((char*)g_display + 0x40), s_pending[i].msg, s_pending[i].wparam, s_pending[i].lparam);
        s_injecting = 0;
    }
    s_pendingCount = 0;
}

unsigned __stdcall HarnessInputTime(unsigned live)
{
    return s_injecting ? s_injectMs : live;
}

int __stdcall HarnessDropsHostInput(unsigned msg)
{
    if (!s_testMode || s_injecting)
        return 0;
    return (msg >= WM_KEYFIRST && msg <= WM_KEYLAST) || (msg >= WM_MOUSEFIRST && msg <= WM_MOUSELAST);
}

int __stdcall HarnessKeyState(int vk)
{
    int state;
    if (!s_testMode)
        return GetAsyncKeyState(vk);
    if (vk < 0 || vk >= 256)
        return 0;
    state = (s_keyDown[vk] ? 0x8000 : 0) | (s_keyPressed[vk] ? 1 : 0);
    s_keyPressed[vk] = 0;
    return state;
}

BOOL __stdcall HarnessGetCursorPos(POINT* pt)
{
    if (!s_testMode)
        return GetCursorPos(pt);
    pt->x = s_cursorX;
    pt->y = s_cursorY;
    return TRUE;
}

BOOL __stdcall HarnessSetCursorPos(int x, int y)
{
    if (!s_testMode)
        return SetCursorPos(x, y);
    s_cursorX = x;
    s_cursorY = y;
    return TRUE;
}

static void CheckConsoles()
{
    for (int i = 0; i < s_consoleCount; i++) {
        if (s_consoles[i].tick > s_ticks)
            FailLine(s_consoles[i].lineNo, "has a tick after the last tick", "console", "");
    }
}

static void CheckSpawns()
{
    for (int i = 0; i < s_spawnCount; i++) {
        ScriptedSpawn* sp = &s_spawns[i];
        if (!s_players[sp->slot].named) {
            char detail[100];
            sprintf(detail, ", slot %d is not a player the scenario names", sp->slot);
            FailLine(sp->lineNo, "names a bad slot", "spawn", detail);
        }
        if (s_players[sp->slot].remote) {
            char detail[100];
            sprintf(detail, ", slot %d is remote", sp->slot);
            FailLine(sp->lineNo, "names a remote slot", "spawn", detail);
        }
        if (sp->tick > s_ticks)
            FailLine(sp->lineNo, "has a tick after the last tick", "spawn", "");
    }
}

static void CheckOrders()
{
    for (int i = 0; i < s_orderCount; i++) {
        ScriptedOrder* o = &s_orders[i];
        char detail[160];
        const UnitSelector* sels[2] = { &o->who, o->hasUnitTarget ? &o->targetUnit : NULL };
        for (int k = 0; k < 2; k++) {
            if (sels[k] != NULL && !s_players[sels[k]->slot].named) {
                sprintf(detail, ", slot %d is not a player the scenario names", sels[k]->slot);
                FailLine(o->lineNo, "names a bad slot", "order", detail);
            }
        }
        if (!s_players[o->who.slot].human) {
            sprintf(detail, ", slot %d is not controller human", o->who.slot);
            FailLine(o->lineNo, "orders a slot that is not human", "order", detail);
        }
        if (s_players[o->who.slot].remote) {
            sprintf(detail, ", slot %d is remote", o->who.slot);
            FailLine(o->lineNo, "orders a remote slot", "order", detail);
        }
        if (o->tick > s_ticks)
            FailLine(o->lineNo, "has a tick after the last tick", "order", "");
    }
}

static int KeyIsDecidedByLoad(const char* key)
{
    static const char* const keys[] = { "game_type", "campaign", "map", "difficulty", "commander_death", "mapping",
        "line_of_sight", "los_type", "start_positions", "local_player", "spawn", "order", "console", "save", "player_slots" };
    for (unsigned i = 0; i < sizeof keys / sizeof keys[0]; i++) {
        if (strcmp(key, keys[i]) == 0)
            return 1;
    }
    return strncmp(key, "player", 6) == 0 && isdigit((unsigned char)key[6]) && key[7] == '.';
}

static void ReadFrames(int lineNo, char* value)
{
    char* cursor = value;
    if (s_frameLine != 0)
        FailLine(lineNo, "is a second frames line", "frames", "");
    s_frameLine = lineNo;
    for (char* word = NextToken(&cursor); word != NULL; word = NextToken(&cursor)) {
        unsigned tick = ParseNumber(lineNo, "frames", word);
        if (tick == 0)
            FailLine(lineNo, "needs ticks of at least 1", "frames", "");
        if (s_frameCount != 0 && tick <= s_frameTicks[s_frameCount - 1])
            FailLine(lineNo, "needs ticks in ascending order", "frames", "");
        if (s_frameCount >= FRAME_LIMIT)
            FailLine(lineNo, "is past the limit of 64 frames", "frames", "");
        s_frameTicks[s_frameCount++] = tick;
    }
}

static void ReadKey(int lineNo, const char* key, char* value)
{
    if (s_decidedLine == 0 && KeyIsDecidedByLoad(key) && strlen(key) < sizeof s_decidedKey) {
        strcpy(s_decidedKey, key);
        s_decidedLine = lineNo;
    }
    if (s_menuDecidedLine == 0 && KeyIsDecidedByLoad(key) && strcmp(key, "console") != 0 && strlen(key) < sizeof s_menuDecidedKey) {
        strcpy(s_menuDecidedKey, key);
        s_menuDecidedLine = lineNo;
    }
    if (s_loadAhead && KeyIsDecidedByLoad(key))
        return;
    if (strcmp(key, "game_seed") == 0)
        s_gameSeed = ParseNumber(lineNo, key, value);
    else if (strcmp(key, "crt_seed") == 0)
        s_crtSeed = ParseNumber(lineNo, key, value);
    else if (strcmp(key, "view_seed") == 0)
        s_viewSeed = ParseNumber(lineNo, key, value);
    else if (strcmp(key, "fpu_control_word") == 0)
        s_fpuControlWord = ParseNumber(lineNo, key, value);
    else if (strcmp(key, "map") == 0) {
        if (strlen(value) >= 0x100)
            FailLine(lineNo, "is too long", key, "");
        strcpy(s_map, value);
        s_mapLine = lineNo;
    } else if (strcmp(key, "game_type") == 0) {
        if (s_gameTypeLine != 0)
            FailLine(lineNo, "is a second game_type line", key, "");
        s_gameType = ParseNumber(lineNo, key, value);
        if (s_gameType < 1 || s_gameType > 3)
            FailLine(lineNo, "must be from 1 to 3", key, "");
        s_gameTypeLine = lineNo;
    } else if (strcmp(key, "campaign") == 0) {
        if (strlen(value) >= 0x100)
            FailLine(lineNo, "is too long", key, "");
        size_t length = strlen(value);
        if (length >= 2 && value[0] == '"' && value[length - 1] == '"') {
            if (length == 2)
                FailLine(lineNo, "is an empty name", key, "");
            memcpy(s_campaign, value + 1, length - 2);
            s_campaign[length - 2] = '\0';
        } else
            strcpy(s_campaign, value);
        s_campaignLine = lineNo;
    } else if (strcmp(key, "difficulty") == 0)
        s_difficulty = ParseRange(lineNo, key, value, 2);
    else if (strcmp(key, "commander_death") == 0) {
        s_commanderDeath = ParseRange(lineNo, key, value, 2);
        s_commanderDeathLine = lineNo;
    } else if (strcmp(key, "mapping") == 0) {
        s_mapping = ParseRange(lineNo, key, value, 1);
        s_mappingLine = lineNo;
    } else if (strcmp(key, "line_of_sight") == 0) {
        s_lineOfSight = ParseRange(lineNo, key, value, 1);
        s_lineOfSightLine = lineNo;
    } else if (strcmp(key, "los_type") == 0) {
        s_losType = ParseRange(lineNo, key, value, 1);
        s_losTypeLine = lineNo;
    } else if (strcmp(key, "start_positions") == 0) {
        s_startPositionsLine = lineNo;
        if (strcmp(value, "fixed") == 0)
            s_fixedLocations = 1;
        else if (strcmp(value, "random") == 0)
            s_fixedLocations = 0;
        else
            FailLine(lineNo, "must be fixed or random", key, "");
    } else if (strcmp(key, "local_player") == 0)
    {
        s_localPlayer = ParseRange(lineNo, key, value, MAX_PLAYERS - 1);
        s_localPlayerLine = lineNo;
    }
    else if (strcmp(key, "frames") == 0)
        ReadFrames(lineNo, value);
    else if (strcmp(key, "debug_keys") == 0)
        s_debugKeys = ParseRange(lineNo, key, value, 1);
    else if (strcmp(key, "screen") == 0) {
        static const int sizes[][2] = { { 640, 480 }, { 800, 600 }, { 1024, 768 }, { 1280, 1024 }, { 1600, 1200 } };
        char* cursor = value;
        char* widthText = NextToken(&cursor);
        char* heightText = widthText != NULL ? NextToken(&cursor) : NULL;
        if (s_screenLine != 0)
            FailLine(lineNo, "is a second screen line", key, "");
        if (heightText == NULL || NextToken(&cursor) != NULL)
            FailLine(lineNo, "needs <width> <height>", key, "");
        unsigned width = ParseNumber(lineNo, key, widthText);
        unsigned height = ParseNumber(lineNo, key, heightText);
        int offered = 0;
        for (unsigned i = 0; i < sizeof sizes / sizeof sizes[0]; i++) {
            if (width == (unsigned)sizes[i][0] && height == (unsigned)sizes[i][1])
                offered = 1;
        }
        if (!offered)
            FailLine(lineNo, "is not a display mode 3.1c offers", key, ", the sizes are 640 480, 800 600, 1024 768, 1280 1024 and 1600 1200");
        s_screenWidth = (int)width;
        s_screenHeight = (int)height;
        s_screenLine = lineNo;
    }
    else if (strcmp(key, "steps_per_frame") == 0) {
        s_stepsPerFrame = ParseNumber(lineNo, key, value);
        if (s_stepsPerFrame < 1 || s_stepsPerFrame > 8)
            FailLine(lineNo, "must be from 1 to 8", key, "");
    } else if (strcmp(key, "ticks") == 0) {
        s_ticks = ParseNumber(lineNo, key, value);
        if (s_ticks == 0)
            FailLine(lineNo, "must be at least 1", key, "");
    } else if (strcmp(key, "save") == 0) {
        if (s_saveLine != 0)
            FailLine(lineNo, "is a second save line", key, "");
        s_saveTick = ParseNumber(lineNo, key, value);
        if (s_saveTick == 0)
            FailLine(lineNo, "needs a tick of at least 1", key, "");
        s_saveLine = lineNo;
    } else if (strcmp(key, "load") == 0) {
        if (s_loadLine != 0)
            FailLine(lineNo, "is a second load line", key, "");
        if (strlen(value) >= sizeof s_loadName)
            FailLine(lineNo, "is too long", key, "");
        for (const char* c = value; *c != '\0'; c++) {
            if (!isalnum((unsigned char)*c) && *c != '-' && *c != '_')
                FailLine(lineNo, "needs a scenario file name without its extension", key, "");
        }
        strcpy(s_loadName, value);
        s_loadLine = lineNo;
    } else if (strcmp(key, "player_slots") == 0) {
        if (s_playerSlotsLine != 0)
            FailLine(lineNo, "is a second player_slots line", key, "");
        s_playerSlots = ParseRange(lineNo, key, value, MAX_PLAYERS);
        if (s_playerSlots < 2)
            FailLine(lineNo, "must be from 2 to 10", key, "");
        s_playerSlotsLine = lineNo;
    } else if (strcmp(key, "frontend") == 0) {
        if (s_frontendLine != 0)
            FailLine(lineNo, "is a second frontend line", key, "");
        s_frontend = ParseRange(lineNo, key, value, 1);
        s_frontendLine = lineNo;
    } else if (strcmp(key, "after_end") == 0) {
        if (s_afterEndLine != 0)
            FailLine(lineNo, "is a second after_end line", key, "");
        s_afterEnd = ParseRange(lineNo, key, value, 1000);
        if (s_afterEnd < 1)
            FailLine(lineNo, "must be from 1 to 1000", key, "");
        s_afterEndLine = lineNo;
    } else if (strcmp(key, "order") == 0)
        ReadOrder(lineNo, value);
    else if (strcmp(key, "spawn") == 0)
        ReadSpawn(lineNo, value);
    else if (strcmp(key, "console") == 0)
        ReadConsole(lineNo, value);
    else if (strcmp(key, "input") == 0)
        ReadInput(lineNo, value);
    else if (strncmp(key, "player", 6) == 0 && isdigit((unsigned char)key[6]) && key[7] == '.')
        ReadPlayerKey(lineNo, key, value);
    else
        FailLine(lineNo, "is not a known key", key, "");
}

static void CheckFrames()
{
    if (s_frameCount != 0 && s_frameTicks[s_frameCount - 1] >= s_ticks) {
        char detail[100];
        sprintf(detail, ", tick %u is not before the last tick", s_frameTicks[s_frameCount - 1]);
        FailLine(s_frameLine, "needs ticks before the last tick", "frames", detail);
    }
}

static void CheckLoadScenario()
{
    if (s_decidedLine != 0) {
        char detail[100];
        sprintf(detail, ", the save of \"%.40s\" decides it", s_loadName);
        FailLine(s_decidedLine, "cannot be set by a scenario with a load line", s_decidedKey, detail);
    }
    if (s_ticks == 0)
        Fail("testmode: scenario needs a ticks line\n");
}

static void RejectUnderMission(int lineNo, const char* key)
{
    if (lineNo != 0)
        FailLine(lineNo, "is decided by the mission under game_type 1", key, "");
}

static void CheckGameType()
{
    if (s_gameType == 1) {
        if (s_campaignLine == 0)
            Fail("testmode: game_type 1 needs a campaign line\n");
        RejectUnderMission(s_commanderDeathLine, "commander_death");
        RejectUnderMission(s_mappingLine, "mapping");
        RejectUnderMission(s_lineOfSightLine, "line_of_sight");
        RejectUnderMission(s_losTypeLine, "los_type");
        RejectUnderMission(s_startPositionsLine, "start_positions");
        RejectUnderMission(s_playerSlotsLine, "player_slots");
        for (int i = 0; i < MAX_PLAYERS; i++) {
            char key[32];
            sprintf(key, "player%d.metal", i);
            RejectUnderMission(s_players[i].metalLine, key);
            sprintf(key, "player%d.energy", i);
            RejectUnderMission(s_players[i].energyLine, key);
        }
    } else if (s_campaignLine != 0) {
        FailLine(s_campaignLine, "needs game_type 1", "campaign", "");
    }
}

static int DefaultLocalPlayer()
{
    for (int i = 0; i < MAX_PLAYERS; i++) {
        if (s_players[i].named && s_players[i].human && !s_players[i].remote)
            return i;
    }
    return 0;
}

static void RejectLine(int lineNo, int slot, const char* field, const char* what)
{
    char key[32];
    if (lineNo == 0)
        return;
    sprintf(key, "player%d.%s", slot, field);
    FailLine(lineNo, what, key, "");
}

static void CheckRemoteSlots()
{
    s_remoteSlots = 0;
    for (int i = 0; i < MAX_PLAYERS; i++) {
        PlayerSpec* p = &s_players[i];
        if (!p->remote) {
            RejectLine(p->metalStorageLine, i, "metal_storage", "needs player<N>.remote 1");
            RejectLine(p->energyStorageLine, i, "energy_storage", "needs player<N>.remote 1");
            continue;
        }
        s_remoteSlots++;
        if (!p->human)
            RejectLine(p->remoteLine, i, "remote", "needs controller human");
        if (s_gameType != 3)
            RejectLine(p->remoteLine, i, "remote", "needs game_type 3");
        if (s_localPlayer == i)
            RejectLine(p->remoteLine, i, "remote", "cannot be the local player");
        RejectLine(p->shareMetalLine, i, "share_metal", "is not for a remote slot");
        RejectLine(p->shareEnergyLine, i, "share_energy", "is not for a remote slot");
        RejectLine(p->shareMappingLine, i, "share_mapping", "is not for a remote slot");
    }
    for (int k = 0; s_remoteSlots == 0 && k < MAX_PLAYERS; k++) {
        RejectLine(s_players[k].shareMetalLine, k, "share_metal", "needs a remote slot");
        RejectLine(s_players[k].shareEnergyLine, k, "share_energy", "needs a remote slot");
        RejectLine(s_players[k].shareMappingLine, k, "share_mapping", "needs a remote slot");
    }
    if (s_remoteSlots != 0 && s_localPlayer < 0 && s_players[DefaultLocalPlayer()].remote)
        Fail("testmode: a scenario with a remote slot needs a human slot that is not remote\n");
}

static void CheckFrontendScenario()
{
    if (s_loadLine != 0)
        FailLine(s_loadLine, "cannot be set by a scenario with frontend 1", "load", ", the menus set up the match");
    if (s_menuDecidedLine != 0)
        FailLine(s_menuDecidedLine, "cannot be set by a scenario with frontend 1", s_menuDecidedKey, ", the menus set up the match");
    if (s_ticks == 0)
        Fail("testmode: scenario needs a ticks line\n");
    CheckFrames();
    CheckInputs();
    CheckConsoles();
}

static void CheckScenario()
{
    if (s_afterEndLine != 0 && s_stepsPerFrame != 1)
        FailLine(s_afterEndLine, "needs steps_per_frame 1", "after_end", ", the match ends at the end of a frame's one tick");
    if (s_screenLine != 0 && s_frontend)
        FailLine(s_screenLine, "needs frontend 0", "screen", ", the menus are 640 by 480");
    if (s_screenLine != 0 && s_loadLine != 0)
        FailLine(s_screenLine, "needs no load line", "screen", ", a loaded match is 640 by 480");
    CheckInputWindows();
    if (s_frontend) {
        CheckFrontendScenario();
        return;
    }
    if (s_loadLine != 0) {
        CheckLoadScenario();
        CheckFrames();
        return;
    }
    int named = 0;
    for (int i = 0; i < MAX_PLAYERS; i++)
        named += s_players[i].named;
    if (named < 2)
        Fail("testmode: scenario needs at least 2 players (player<N>.* keys, N 0 to 9)\n");
    for (int ps = s_playerSlots; s_playerSlots != 0 && ps < MAX_PLAYERS; ps++) {
        if (s_players[ps].named) {
            char detail[100];
            sprintf(detail, ", player%d is named", ps);
            FailLine(s_playerSlotsLine, "must be above every named slot", "player_slots", detail);
        }
    }
    if (s_ticks == 0)
        Fail("testmode: scenario needs a ticks line\n");
    if (s_map[0] == '\0')
        Fail("testmode: scenario needs a map line\n");
    CheckFrames();
    CheckGameType();
    CheckRemoteSlots();
    CheckOrders();
    CheckSpawns();
    CheckConsoles();
    CheckInputs();
    if (s_saveLine != 0 && s_saveTick > s_ticks)
        FailLine(s_saveLine, "has a tick after the last tick", "save", "");
    if (s_localPlayer >= 0 && !s_players[s_localPlayer].named) {
        char msg[128];
        sprintf(msg, "testmode: scenario line %d: local_player %d is not a player the scenario names\n",
                s_localPlayerLine, s_localPlayer);
        Fail(msg);
    }
}

static void FailReadScenario(const char* path)
{
    char msg[700];
    sprintf(msg, "testmode: cannot read scenario file %s\n", path);
    Fail(msg);
}

static int FileHasLoadLine(FILE* f)
{
    char line[512];
    int found = 0;
    if (f == NULL)
        return found;
    while (!found && fgets(line, sizeof line, f) != NULL) {
        const char* key = line;
        while (*key == ' ' || *key == '\t')
            key++;
        found = strncmp(key, "load", 4) == 0 && (key[4] == ' ' || key[4] == '\t' || key[4] == '\r' || key[4] == '\n' || key[4] == '\0');
    }
    if (fseek(f, 0, SEEK_SET) != 0)
        return -1;
    return found;
}

static void ReadScenario(const char* path)
{
    char line[512];
    InitPlayerSpecs();
    FILE* f = fopen(path, "r");
    if (f == NULL)
        FailReadScenario(path);
    s_loadAhead = FileHasLoadLine(f);
    if (s_loadAhead < 0)
        FailReadScenario(path);
    int lineNo = 0;
    while (fgets(line, sizeof line, f) != NULL) {
        lineNo++;
        char* key = line;
        while (*key == ' ' || *key == '\t')
            key++;
        if (*key == '#' || *key == '\n' || *key == '\r' || *key == '\0')
            continue;
        char* end = key;
        while (*end != '\0' && !isspace((unsigned char)*end))
            end++;
        if (*end != '\0')
            *end++ = '\0';
        while (*end == ' ' || *end == '\t')
            end++;
        char* value = end;
        char* last = value + strlen(value);
        while (last > value && isspace((unsigned char)last[-1]))
            *--last = '\0';
        if (*value == '\0')
            FailLine(lineNo, "needs a value", key, "");
        ReadKey(lineNo, key, value);
    }
    fclose(f);
    CheckScenario();
}

static int FindSide(const char* name)
{
    int count = g_game->sides;
    for (int i = 0; i < count; i++) {
        if (_stricmp(g_game->names[i], name) == 0)
            return i;
    }
    return -1;
}

void HideSoftwareCursor();
void LoadingScreenFrame(void);

enum {
    PLAYER_INFO_PTR = 0x27,
    PLAYER_ALLIED = 0x108,
    PLAYER_ALLIED_BY = 0x113,
    INFO_FLAGS_97 = 0x97,
    INFO_FLAGS_9B = 0x9b,
    INFO_FLAGS_9D = 0x9d,
    INFO_ENERGY = 0xa1,
    INFO_METAL = 0xa3,
    INFO_MAX_UNITS = 0xa5
};

static void SeedNetworkTable()
{
    for (int i = 0; i < MAX_PLAYERS; i++)
        g_game->table_2c28[i] = s_players[i].named ? i + 1 : -1;
}

static void SeedNetworkHost(int host)
{
    for (int i = 0; i < MAX_PLAYERS; i++) {
        if (!s_players[i].named)
            continue;
        unsigned char* info = *(unsigned char**)((unsigned char*)&g_game->players[i] + PLAYER_INFO_PTR);
        memset(info, 0, 0x80);
        strcpy((char*)info, s_map);
        if (i == host)
            info[INFO_FLAGS_97] |= 1;
        else
            info[INFO_FLAGS_97] &= ~1;
        info[INFO_FLAGS_9D] |= 2;
        unsigned short* flags = (unsigned short*)(info + INFO_FLAGS_9B);
        *flags = (unsigned short)((*flags & ~0x7f00) | (s_mapping << 8) | (s_lineOfSight << 9)
                                  | (s_losType << 10) | ((s_commanderDeath & 3) << 11)
                                  | (s_fixedLocations << 14));
        *(unsigned short*)(info + INFO_MAX_UNITS) = g_game->maxUnits_37eec;
        *(unsigned short*)(info + INFO_METAL) = (unsigned short)s_players[i].metal;
        *(unsigned short*)(info + INFO_ENERGY) = (unsigned short)s_players[i].energy;
    }
    for (int from = 0; from < MAX_PLAYERS; from++) {
        for (int to = 0; to < MAX_PLAYERS; to++) {
            if (*((unsigned char*)&g_game->players[from] + PLAYER_ALLIED + to) != 0)
                *((unsigned char*)&g_game->players[to] + PLAYER_ALLIED_BY + from) = 1;
        }
    }
    g_game->net_flags |= 8;
}

static OptionsTable* ScenarioTable() { return (OptionsTable*)g_game->options; }

static Mission* BeginMission(int type)
{
    SetMissionType(type);
    return (Mission*)g_game->net;
}

static void EnterLoadingFrontend()
{
    g_game->field_2bbe = 9;
    g_game->field_2bbf = 2;
    g_game->field_2bc0 = 2;
}

void RegisterDataArchives();

static void SetUpSkirmish()
{
    Table_0047ae60* t = ScenarioTable();
    int sideCount = g_game->sides;
    int highest = 0;
    int active = 0;

    memset(t, 0, sizeof *t);
    for (int n = 0; n < MAX_PLAYERS; n++) {
        if (s_players[n].named)
            highest = n;
    }
    int count = s_playerSlots != 0 ? s_playerSlots : highest + 1;
    for (int i = 0; i < count; i++) {
        PlayerSpec* p = &s_players[i];
        Player_0047ae60* slot = &t->players[i];
        slot->active = p->named ? (p->human ? 1 : 2) : 0;
        slot->shade = i % 2;
        if (p->side[0] != '\0') {
            int side = FindSide(p->side);
            if (side < 0) {
                char key[32];
                char detail[200];
                sprintf(key, "player%d.side", i);
                sprintf(detail, ", the game has no side \"%s\"", p->side);
                FailLine(p->sideLine, "names an unknown side", key, detail);
            }
            slot->shade = side;
        } else if (slot->shade >= sideCount) {
            slot->shade = 0;
        }
        slot->type = p->team;
        slot->metal = p->metal;
        slot->energy = p->energy;
        slot->color = p->color;
        if (slot->active != 0)
            active++;
    }

    Mission* mission = BeginMission(s_gameType);
    if (s_gameType == 3)
        SeedNetworkTable();
    strcpy(t->mapName, s_map);
    t->difficulty = s_difficulty;
    t->commanderDeath = s_commanderDeath;
    t->mapping = s_mapping;
    t->lineOfSight = s_lineOfSight;
    t->losType = s_losType;
    t->fixedLocations = s_fixedLocations;
    g_game->difficulty = t->difficulty;

    if (s_gameType == 1) {
        RegisterDataArchives();
        mission->LoadCampaign(s_campaign);
        if (mission->GetCampaignName() == NULL) {
            char msg[600];
            sprintf(msg, "testmode: scenario line %d: no campaign named \"%s\"\n", s_campaignLine, s_campaign);
            Fail(msg);
        }
    }
    if (mission->LoadMissionByName(t->mapName) == 0) {
        char msg[600];
        sprintf(msg, "testmode: scenario line %d: no %s named \"%s\"\n", s_mapLine,
                s_gameType == 1 ? "mission" : "map", t->mapName);
        Fail(msg);
    }
    if (s_gameType != 1 && mission->CountStartPositions() < active) {
        char msg[200];
        sprintf(msg, "testmode: map \"%s\" has fewer start positions than the scenario's %d players\n",
                t->mapName, active);
        Fail(msg);
    }

    g_game->playerCount = count;
    g_game->field_2a3c = (unsigned short)active;
    ResetPlayerSlots();
    ApplySlotsToGamePlayers();
    for (int r = 0; r < MAX_PLAYERS; r++) {
        if (s_players[r].remote)
            g_game->players[r].type = 3;
    }
    InitMissionStatus();

    int local = s_localPlayer;
    if (local < 0) {
        local = 0;
        for (int i = MAX_PLAYERS - 1; i >= 0; i--) {
            if (t->players[i].active == 1 && !s_players[i].remote)
                local = i;
        }
    }
    g_game->localPlayer = (unsigned char)local;
    g_game->playerIndex = (unsigned char)local;
    if (s_gameType == 3)
        SeedNetworkHost(local);

    EnterLoadingFrontend();
    if (s_gameType == 3) {
        HideSoftwareCursor();
        g_game->mode_391f1 = 5;
        g_game->handler = LoadingScreenFrame;
    }
    s_savedOptions = *t;
}

static void FailLoad(const char* what, const char* detail)
{
    char msg[600];
    sprintf(msg, "testmode: scenario line %d: load %s: %s%s\n", s_loadLine, s_loadName, what, detail);
    Fail(msg);
}

static void SetUpLoadedGame()
{
    char path[sizeof s_savePath];
    strcpy(path, s_savePath);
    HapiBank* summary = OpenSummaryBank(path);
    if (summary == NULL) {
        FailLoad("cannot read the save ", s_savePath);
        return;
    }
    int type = summary->GetIntegerItem("Gametype", 0);
    int savedTick = summary->GetIntegerItem("Game Time", 0);
    FreeSummaryBank(summary);
    if (type != 2)
        FailLoad("the save is not a skirmish, the load key takes game type 2 only: ", s_savePath);
    if (s_ticks <= (unsigned)savedTick) {
        char detail[100];
        sprintf(detail, "ticks must be after the saved tick %d", savedTick);
        FailLoad("", detail);
    }

    OptionsTable* t = ScenarioTable();
    FILE* options = fopen(s_optionsPath, "rb");
    if (options == NULL) {
        FailLoad("cannot read the options ", s_optionsPath);
        return;
    }
    long optionsSize = fseek(options, 0, SEEK_END) == 0 ? ftell(options) : -1;
    if (optionsSize != (long)sizeof *t || fseek(options, 0, SEEK_SET) != 0 || fread(t, sizeof *t, 1, options) != 1) {
        fclose(options);
        FailLoad("cannot read the options ", s_optionsPath);
        return;
    }
    fclose(options);
    char* saveName = (char*)g_game + 0x38c6b;
    strcpy(saveName, s_savePath);
    g_game->pendingSaveStore = (int)OpenHapiBank(saveName);
    if (g_game->pendingSaveStore == 0) {
        FailLoad("cannot read the save ", s_savePath);
        return;
    }
    HapiBank* bank = (HapiBank*)g_game->pendingSaveStore;
    bank->OpenAccount("summary");
    Mission* mission = BeginMission(bank->GetIntegerItem("Gametype", 0));
    char* campaign = HarnessBankString(bank, "Campaign", 0);
    if (campaign != NULL)
        mission->LoadCampaign(campaign);
    g_game->flag_37ef2 = bank->GetIntegerItem("Side", 0);
    g_game->difficulty = bank->GetIntegerItem("Difficulty", 0);
    char* name = HarnessBankString(bank, "Mission", 0);
    if (name == NULL || strlen(name) == 0 || mission->LoadMissionByName(name) == 0) {
        FailLoad("the save names a map the game cannot load: ", s_savePath);
        return;
    }
    strcpy(t->mapName, name);
    char* thumbs = HarnessBankString(bank, "Thumbs", 0);
    if (thumbs != NULL)
        strncpy((char*)g_game->field_391cf, thumbs, 0x19);
    if (strlen((char*)g_game->field_391cf) != 0x19)
        InitMissionStatus();
    bank->OpenAccount("summary");
    g_game->field_2a3c = (unsigned short)((short)bank->GetIntegerItem("Players", 0));
    t->commanderDeath = bank->GetIntegerItem("CommanderDeath", 1);
    t->fixedLocations = bank->GetIntegerItem("Location", 1);
    t->mapping = bank->GetIntegerItem("Mapping", 1);
    t->lineOfSight = bank->GetIntegerItem("LineOfSight", 1);
    t->losType = bank->GetIntegerItem("LineOfSightType", 1);
    EnterLoadingFrontend();
}

static void OpenTrace(unsigned controlWord);

static void ParseTestDump(char* cmdLine)
{
    for (char* p = cmdLine; *p != '\0'; p++) {
        if ((p[0] == '-' || p[0] == '/') && _strnicmp(p + 1, "testdump", 8) == 0
            && (p[9] == '\0' || isspace((unsigned char)p[9])) && (p == cmdLine || isspace((unsigned char)p[-1]))) {
            char* q = p + 9;
            while (*q == ' ' || *q == '\t')
                q++;
            char* end;
            unsigned tick = strtoul(q, &end, 0);
            if (end == q || (*end != '\0' && !isspace((unsigned char)*end)))
                Fail("testmode: -testdump needs a tick number\n");
            s_dumpEnabled = 1;
            s_dumpTick = tick;
            memset(p, ' ', end - p);
            return;
        }
    }
}

static void ParseTestDisplay(char* cmdLine)
{
    for (char* p = cmdLine; *p != '\0'; p++) {
        if ((p[0] == '-' || p[0] == '/') && _strnicmp(p + 1, "testdisplay", 11) == 0
            && (p[12] == '\0' || isspace((unsigned char)p[12])) && (p == cmdLine || isspace((unsigned char)p[-1]))) {
            char* q = p + 12;
            while (*q == ' ' || *q == '\t')
                q++;
            char* end;
            if (_strnicmp(q, "all", 3) == 0 && (q[3] == '\0' || isspace((unsigned char)q[3]))) {
                s_displayAll = 1;
                end = q + 3;
            } else {
                unsigned tick = strtoul(q, &end, 0);
                if (end == q || (*end != '\0' && !isspace((unsigned char)*end)) || tick == 0)
                    Fail("testmode: -testdisplay needs a tick number or all\n");
                s_displayTickLine = 1;
                s_displayTick = tick;
            }
            memset(p, ' ', end - p);
            return;
        }
    }
}

void HarnessInit(char* cmdLine)
{
    InstallNativeSeams();
    char* p = cmdLine;
    char* flag = NULL;
    while (*p != '\0') {
        if ((p[0] == '-' || p[0] == '/') && _strnicmp(p + 1, "testmode", 8) == 0
            && (p[9] == '\0' || isspace((unsigned char)p[9])) && (p == cmdLine || isspace((unsigned char)p[-1]))) {
            flag = p;
            break;
        }
        p++;
    }
    if (flag == NULL) {
        s_viewState = (unsigned)time(0);
        return;
    }
    ParseTestDump(cmdLine);
    ParseTestDisplay(cmdLine);
    s_record = PrParseSwitch(cmdLine);

    char* q = flag + 9;
    while (*q == ' ' || *q == '\t')
        q++;
    char path[512];
    char* pathStart = q;
    int n = 0;
    if (*q == '"') {
        q++;
        pathStart = q;
        while (*q != '\0' && *q != '"')
            q++;
        n = (int)(q - pathStart);
        if (*q == '"')
            q++;
    } else {
        while (*q != '\0' && !isspace((unsigned char)*q))
            q++;
        n = (int)(q - pathStart);
    }
    if (n <= 0 || n >= (int)sizeof path)
        Fail("testmode: missing or too long scenario path\n");
    memcpy(path, pathStart, n);
    path[n] = '\0';
    strcpy(s_scenarioPath, path);
    memset(flag, ' ', q - flag);

    s_testMode = 1;
    QueryPerformanceCounter(&s_timingInit);
    s_timingStartMs = GetTickCount();
    FILE* timingOn = fopen("timing.on", "rb");
    if (timingOn != NULL) {
        fclose(timingOn);
        s_timing = 1;
    }
    ReadScenario(path);
    s_viewState = s_viewSeed;

    unsigned cw = _control87(0, 0);
    if ((cw & ~_MCW_IC) != (s_fpuControlWord & ~_MCW_IC)) {
        char msg[256];
        sprintf(msg,
                "testmode: FPU control word (_control87) is 0x%05X (0x%05X without the infinity bit), "
                "scenario expects 0x%05X (0x%05X)\n",
                cw, cw & ~_MCW_IC, s_fpuControlWord, s_fpuControlWord & ~_MCW_IC);
        Fail(msg);
    }
    OpenTrace(cw);
    if (IsMemSet()) {
        char note[96];
        DWORD noted;
        sprintf(note, "testmode: allocations are filled with 0x%08x\n", (unsigned)GetMemSetValue());
        WriteFile(GetStdHandle(STD_ERROR_HANDLE), note, (DWORD)strlen(note), &noted, NULL);
    }
}

unsigned HarnessStepsPerFrame()
{
    return s_stepsPerFrame;
}

int HarnessTestMode()
{
    return s_testMode;
}

void HarnessZeroVec3(void* v)
{
    if (s_testMode)
        memset(v, 0, 12);
}

unsigned HarnessGameSeed(unsigned live)
{
    return s_testMode ? s_gameSeed : live;
}

unsigned HarnessCrtSeed(unsigned live)
{
    return s_testMode ? s_crtSeed : live;
}

int HarnessViewRand()
{
    s_viewDraws++;
    s_viewState = s_viewState * 214013 + 2531011;
    return (s_viewState >> 16) & 0x7fff;
}

static HANDLE s_loadEnded = NULL;

static void SetupKey(FILE* f, const char* key, int value, int fallback)
{
    if (value != fallback)
        fprintf(f, "%s %d\n", key, value);
}

static void WriteSetupLog()
{
    const Table_0047ae60* t = (const Table_0047ae60*)ScenarioTable();
    Mission* mission = (Mission*)g_game->net;
    int type = mission->GetGameType();
    int firstHuman = -1;
    int highest = 0;
    int i;
    FILE* f = fopen("setup.txt", "wb");
    if (f == NULL)
        Fail("testmode: cannot write setup.txt\n");
    fputs("# bt-setup 1\n", f);
    SetupKey(f, "game_type", type, 2);
    if (type == 1 && mission->GetCampaignName() != NULL)
        fprintf(f, "campaign %s\n", mission->GetCampaignName());
    fprintf(f, "map %s\n", t->mapName);
    SetupKey(f, "difficulty", t->difficulty, 1);
    if (type != 1) {
        SetupKey(f, "commander_death", t->commanderDeath, 1);
        SetupKey(f, "mapping", t->mapping, 1);
        SetupKey(f, "line_of_sight", t->lineOfSight, 1);
        SetupKey(f, "los_type", t->losType, 1);
        if (t->fixedLocations == 0)
            fputs("start_positions random\n", f);
    }
    for (i = 0; i < MAX_PLAYERS; i++) {
        if (t->players[i].active == 1 && firstHuman < 0)
            firstHuman = i;
        if (t->players[i].active != 0)
            highest = i;
    }
    if (type != 1)
        SetupKey(f, "player_slots", g_game->playerCount, highest + 1);
    SetupKey(f, "local_player", g_game->localPlayer, firstHuman < 0 ? 0 : firstHuman);
    for (i = 0; i < MAX_PLAYERS; i++) {
        const Player_0047ae60* slot = &t->players[i];
        char key[32];
        int side;
        if (slot->active == 0)
            continue;
        fprintf(f, "player%d.controller %s\n", i, slot->active == 1 ? "human" : "ai");
        side = i % 2 < g_game->sides ? i % 2 : 0;
        if (slot->shade != side && slot->shade >= 0 && slot->shade < g_game->sides)
            fprintf(f, "player%d.side %s\n", i, g_game->names[slot->shade]);
        sprintf(key, "player%d.team", i);
        SetupKey(f, key, slot->type, 5);
        sprintf(key, "player%d.color", i);
        SetupKey(f, key, slot->color, i);
        if (type != 1) {
            sprintf(key, "player%d.metal", i);
            SetupKey(f, key, slot->metal, 1000);
            sprintf(key, "player%d.energy", i);
            SetupKey(f, key, slot->energy, 1000);
        }
    }
    if (fclose(f) != 0)
        Fail("testmode: cannot write setup.txt\n");
}

void HarnessLoadBegins()
{
    if (!s_testMode)
        return;
    s_loadEnded = CreateEventA(NULL, TRUE, FALSE, NULL);
    PrLoadBegins();
    DlSetMatch(0);
    if (s_loadLine != 0)
        return;
    if (s_frontend)
        strcpy(s_map, ((Table_0047ae60*)ScenarioTable())->mapName);
    WriteSetupLog();
}

static int s_loadRadarOnly;

void HarnessLoadEnded()
{
    if (HarnessTestMode() && s_loadLine != 0)
        strcpy(s_map, ((Table_0047ae60*)ScenarioTable())->mapName);
    if (HarnessTestMode() && !s_frontend)
        PrMatchLoaded(s_map, s_loadLine != 0, s_loadLine != 0 ? g_game->scrollX : 0, s_loadLine != 0 ? g_game->scrollY : 0,
                      g_game->difficulty, g_game->players[g_game->playerIndex].info->side);
    if (HarnessTestMode() && !s_frontend && s_loadLine != 0 && PrRecording()) {
        static ViewPageBit bits[5002];
        unsigned count = ViewPageBits(bits, 5001);
        PrSetPageBits(bits, count > 5001 ? 5002 : count);
        s_loadRadarOnly = 1;
        HarnessLoadRadarUnits();
        s_loadRadarOnly = 0;
    }
    if (s_loadEnded != NULL)
        SetEvent(s_loadEnded);
}

int HarnessAwaitLoadAndEndFrame()
{
    if (s_loadEnded == NULL)
        return 0;
    for (;;) {
        DWORD r = MsgWaitForMultipleObjects(1, &s_loadEnded, FALSE, INFINITE, QS_SENDMESSAGE);
        if (r != WAIT_OBJECT_0 + 1)
            break;
        MSG msg;
        PeekMessageA(&msg, NULL, 0, 0, PM_NOREMOVE);
    }
    return 1;
}

void HarnessStartSkirmish()
{
    if (!s_testMode || s_started)
        return;
    s_started = 1;
    if (s_screenLine != 0) {
        int* mode = (int*)((char*)g_game + 0x37f1b);
        mode[0] = s_screenWidth;
        mode[1] = s_screenHeight;
    }
    if (s_frontend) {
        *(int*)((char*)g_game + 0x39245) = 1;
        g_game->playMovie = 0;
        g_directXCheckDone = 1;
        g_noSoundDriverShown = 1;
        g_cdPlayerDialogShown = 1;
        return;
    }
    if (s_loadLine != 0)
        SetUpLoadedGame();
    else
        SetUpSkirmish();
    if (((Mission*)g_game->net)->GetGameType() != 3)
        g_game->flags_2a44 |= 8;
    *(int*)((char*)g_game + 0x579) = -1;
    char* sound = (char*)g_game->field_10;
    *(int*)(sound + 0x200) = 0;
    *(int*)(sound + 0x208) = 0;
    *(int*)(sound + 0x280) = 1;
}

static void UiEndOfTick();
static void VisitSharePackets();

static void WriteTickRow();
static void WriteViewRow();
static int s_stepEnded = 0;
static void TakeRanks();
static void LogCompactedRanks();

void HarnessAfterStep()
{
    s_eventPhase = -1;
    s_displaySteps++;
    if (s_testMode && s_timing)
        TimingStepEnd((unsigned)g_game->ticks);
    if (s_testMode && s_trace != NULL)
        VisitSharePackets();
    if (s_testMode && s_saveLine != 0 && (unsigned)g_game->ticks == s_saveTick) {
        char directory[] = "savegame";
        char path[] = "savegame\\harness.sav";
        char description[] = "Harness save";
        MakeDirectoryPath(directory);
        SaveGameFile(path, description, 0x29a);
        FILE* options = fopen(s_optionsPath, "wb");
        int written = options != NULL && fwrite(&s_savedOptions, sizeof s_savedOptions, 1, options) == 1;
        if (options != NULL && fclose(options) != 0)
            written = 0;
        if (!written) {
            char msg[100];
            sprintf(msg, "testmode: cannot write %s\n", s_optionsPath);
            Fail(msg);
        }
    }
    if (!s_testMode)
        return;
    UiEndOfTick();
    s_ifaceOpen = 1;
    s_stepEnded = 1;
    TakeRanks();
}

static void FinishRun(int early, const char* last);

void HarnessEndOfTick()
{
    if (!s_testMode || !s_stepEnded)
        return;
    s_stepEnded = 0;
    if (s_trace != NULL) {
        WriteTickRow();
        WriteViewRow();
    }
    int gameOver = (g_game->endGameFlags & (4 | 0x10)) != 0;
    if (!gameOver && (unsigned)g_game->ticks < s_ticks)
        return;
    if (gameOver && s_afterEndLine != 0) {
        s_matchOver = 1;
        s_endTick = (unsigned)g_game->ticks;
        PrMatchEnds();
        return;
    }
    char msg[64];
    if (gameOver && (unsigned)g_game->ticks < s_ticks)
        sprintf(msg, "testmode: game over at tick %u\n", (unsigned)g_game->ticks);
    else
        sprintf(msg, "testmode: reached tick %u\n", s_ticks);
    FinishRun(gameOver, msg);
}

static void FinishRun(int early, const char* last)
{
    char msg[100];
    DWORD written;
    if (s_trace != NULL)
        fclose(s_trace);
    if (s_dump != NULL)
        fclose(s_dump);
    if (s_sound != NULL)
        fclose(s_sound);
    if (s_events != NULL)
        fclose(s_events);
    s_events = NULL;
    if (s_ui != NULL)
        fclose(s_ui);
    s_ui = NULL;
    if (s_iface != NULL)
        fclose(s_iface);
    s_iface = NULL;
    DlClose();
    PrClose();
    if (s_timing)
        TimingWrite();
    if (!early && s_displayTickLine != 0 && !s_displayTickDone) {
        sprintf(msg, "testmode: no frame was drawn at tick %u\n", s_displayTick);
        Fail(msg);
    }
    if (!early && s_frameNext < s_frameCount) {
        sprintf(msg, "testmode: no frame was drawn at tick %u\n", s_frameTicks[s_frameNext]);
        Fail(msg);
    }
    s_trace = NULL;
    s_dump = NULL;
    s_sound = NULL;
    WriteFile(GetStdHandle(STD_ERROR_HANDLE), last, (DWORD)strlen(last), &written, NULL);
    TerminateProcess(GetCurrentProcess(), 0);
}

#include "trace_schema.h"

#ifdef BX_ROUTE
extern "C" unsigned __cdecl bx_game_holdrand(void);
#else
extern "C" void* __cdecl _getptd(void);
#endif
extern unsigned int g_randomSeed;

enum {
    GAME_PLAYERS = 0x1b63,
    GAME_WEAPONS = 0x2cf3,
    GAME_PROJECTILE_COUNT = 0x141f3,
    GAME_PROJECTILES = 0x141f7,
    GAME_SPOT_ENTRIES = 0x1420b,
    GAME_SPOT_USED_HEAD = 0x14213,
    GAME_SPOT_REST_HEAD = 0x14217,
    GAME_PATHFINDER = 0x14207,
    GAME_FEATURE_COUNT = 0x14253,
    GAME_FEATURES = 0x1426f,
    GAME_POOL_COUNT = 0x14351,
    GAME_MAP_WIDTH = 0x14233,
    GAME_MAP_HEIGHT = 0x14237,
    GAME_VISIBILITY = 0x14273,
    GAME_EYE_COUNT = 0x14277,
    GAME_EYES = 0x1427b,
    GAME_CELLS = 0x14287,
    GAME_SPATIAL_CELLS = 0x1429f,
    GAME_SPATIAL_WIDTH = 0x142a3,
    GAME_SPATIAL_HEIGHT = 0x142a7,
    GAME_SPATIAL_COUNT = 0x142ab,
    GAME_SPATIAL_OVERFLOW = 0x142b7,
    GAME_UNITS = 0x14357,
    GAME_DEF_COUNT = 0x1438f,
    GAME_DEFS = 0x1439b,
    GAME_DEBRIS_COUNT = 0x1491b,
    GAME_DEBRIS = 0x1491f,
    GAME_PIECES = 0x1ab9f,
    GAME_VERTICES = 0x1e88f,
    GAME_FACES = 0x2590f,
    GAME_INTERFACE_TYPE = 0x37efa,
    GAME_TICK = 0x38a47
};

enum {
    UNIT_STRIDE = 0x118,
    UNITDEF_STRIDE = 0x249,
    WEAPONDEF_STRIDE = 0x115,
    PROJECTILE_STRIDE = 0x6b,
    FEATURE_STRIDE = 0x100,
    PIECE_STRIDE = 0x34,
    PLAYER_STRIDE = 0x14b,
    PLAYER_RANK = 0x148,
    SPOT_STRIDE = 0x30,
    DEBRIS_STRIDE = 0x54,
    SPOT_CAPACITY = 0x800,
    PIECE_COUNT = 300,
    EXPLODED_SLOTS = 100,
    CELL_STRIDE = 13,
    CELL_FEATURE = 8,
    CELL_SPOT = 10,
    CELL_FLAGS = 12,
    CELL_FLAGS_DRAW_MARK = 4,
    CELL_FLAGS_UNUSED = 0x80,
    CELL_LIMIT = 1 << 22,
    REC_STRIDE = 10,
    REC_LIMIT = 1 << 20,
    EYE_STRIDE = 0x24,
    EYE_CAPACITY = 20,
    NODE_STRIDE = 0x14,
    NODE_LIMIT = 1 << 19,
    NODE_PENALTY = 0x10,
    NODE_G = 8,
    MOVECLASS_STRIDE = 0x20,
    MOVECLASS_COUNT = 32,
    PASSMAP_LIMIT = 1 << 22,
    PASSMAP_ROW_LIMIT = 4096,
    PLAYER_EXPLORED = 0x7c,
    PLAYER_EXPLORED_SIZE = 0x88,
    EXPLORED_LIMIT = 1 << 22,
    PF_POOL = 0x0,
    PF_ITEMS = 0x4,
    PF_FREE_HEAD = 0x8,
    PF_USED = 0xc,
    PF_COUNT = 0x14,
    PF_CELLS = 0x1c,
    PF_CELL_COUNT = 0x28,
    PF_DIRTY = 0x2c,
    PF_OBJECT = 0x58,
    UNIT_LIVE = 0xa6,
    UNIT_MOTION = 0x0,
    UNIT_LIST = 0x5c,
    UNIT_LIST2 = 0x60,
    UNIT_SCRIPT = 0x9a,
    UNIT_STATE = 0x9e,
    UNIT_HEAD = 0xa2,
    ORDER_KIND = 0x4,
    ORDER_TABLE_STRIDE = 0x19,
    ORDER_LINK = 0x12,
    ORDER_NEXT = 0x4a,
    ORDER_ATTACHED = 0x52,
    PATHORDER_FLAGS = 0x8,
    PATHORDER_REF = 0x16,
    AIRMANEUVER_FLAGS = 0x8,
    GOAL_TARGET = 0x4,
    PATROL_COUNT = 0x18,
    PATROL_POINTS = 0xc,
    PATROL_POINT_LIMIT = 3,
    AISEARCH_COUNT = 0x5c,
    AISEARCH_POINTS = 0xc,
    AISEARCH_POINT_LIMIT = 20,
    SCRIPT_TABLE = 0x8,
    SCRIPT_STATICS = 0x10,
    SCRIPT_PIECES = 0x14,
    SCRIPT_CHANNELS = 0x1c,
    SCRIPT_OBJECT_STATE = 0x540,
    SCRIPT_CHANNEL_STRIDE = 0xa4,
    SCRIPT_CHANNEL_COUNT = 8,
    SCRIPT_STACK = 0x24,
    SCRIPT_STACK_LIMIT = 32,
    SCRIPT_PIECE_STRIDE = 0x4c,
    SCRIPT_PIECE_LIMIT = 512,
    SCRIPT_STATIC_LIMIT = 4096,
    TABLE_PIECE_COUNT = 0x8,
    TABLE_STATIC_COUNT = 0x10,
    OBJECT_STATE_PIECES = 0x22,
    OBJECT_STATE_STRIDE = 0x36,
    ORDER_CHAIN_LIMIT = 4096,
    TRACE_OBJECT_LIMIT = 1 << 16,
    TRACE_MAP_SIZE = 1 << 18
};

enum {
    MISSION_TYPE = 0x0,
    MISSION_TYPE_CAMPAIGN = 1,
    VECTOR_FIRST = 0x4,
    VECTOR_LAST = 0x8,
    VECTOR_LIMIT = 1 << 20,
    STRING_LIMIT = 255,
    PLAYER_SLOTS = 11,
    PLAYER_MANAGER = 0x74,
    PLAYER_SQUADS = 0x78,
    PLAYER_ECON = 0xec,
    SQUAD_TIMERS = 10,
    MANAGER_TIMERS = 0x11,
    SQUAD_COUNT = 10,
    SQUAD_STRIDE = 0x20,
    SQUAD_ITEMS = 0x10,
    GAME_CONDITIONS = 0x391ed,
    GAME_MISSION = 0x391e9,
    CONDITIONS_VICTORY = 0x0,
    CONDITIONS_VICTORY_COUNT = 0x40,
    CONDITIONS_DEFEAT = 0x44,
    CONDITIONS_DEFEAT_COUNT = 0x84,
    CONDITIONS_LIMIT = 16,
    WEAPON_TABLE = 0x64,
    WEAPON_TABLE_FIRST = 0x5,
    WEAPON_TABLE_LAST = 0x9,
    WEAPON_ENTRY_SIZE = 8,
    WEAPON_COUNT = 256,
    DEF_LIMIT = 1 << 14,
    DEF_FOOTPRINT_X = 0x14a,
    DEF_FOOTPRINT_Z = 0x14c,
    DEF_YARDMAP = 0x14e,
    DEF_ID_COUNT = 0x152,
    DEF_IDS = 0x156,
    DEF_YARD_LIMIT = 1 << 16,
    DEF_ID_LIMIT = 30,
    DEF_WEAPON_CATEGORIES = 0x231,
    DEF_CATEGORIES = 0x23d,
    DEF_MASK_SIZE = 0x40,
    MISSION_UNITS = 0xdac,
    MISSION_UNIT_COUNT = 0xdb0,
    MISSION_RULES = 0xdb4,
    MISSION_RULE_COUNT = 0xdb8,
    MISSION_FEATURES = 0xdbc,
    MISSION_FEATURE_COUNT = 0xdc0,
    MISSION_LIMIT = 1 << 16,
    MISSION_UNIT_SIZE = 0x24,
    MISSION_RULE_SIZE = 0xc,
    MISSION_FEATURE_SIZE = 0x88,
    MISSION_FEATURE_POS = 0x80
};

#define LINK_IN_FX 0x80000000u

extern char DAT_00512370[];

static unsigned char* MoveClasses()
{
    return (unsigned char*)DAT_00512370 - 0x18;
}

extern unsigned char* g_explodedPieces[EXPLODED_SLOTS];
extern void* g_approachRadiusVtable[];
extern void* g_ringApproachVtable[];
extern void* g_pointMarkerVtable[];
extern void* g_pathOrderVtable[];
extern void* g_airManeuverOrderVtable[];
extern void* g_patrolGoalVtable[];
extern void* g_aiSearchGoalVtable[];
extern void* g_packedGoalVtable[];
extern void* g_liteGoalVtable[];
extern void* g_packedPosGoalVtable[];
extern unsigned char* g_playerAI[MAX_PLAYERS];

static const char* const s_phaseNames[9] = { "net", "units", "projectiles", "explosions", "players", "features",
                                             "wind", "meteors", "world" };
static const char* const s_targetNames[] = { "", "heap", "unit", "player", "unitdef", "weapondef", "projectile",
                                             "feature", "piece", "rec", "node", "moveclass", "order", "orderfx", "link" };

static int s_dumpNow = 0;
static unsigned s_traceTick = 0;
static const char* s_tracePhase = "";
static unsigned s_hashLo = 0;
static unsigned s_hashHi = 0;

static unsigned char* GameAt(unsigned offset)
{
    return (unsigned char*)g_game + offset;
}

static unsigned GameU32(unsigned offset)
{
    return *(unsigned*)GameAt(offset);
}


static unsigned s_orderKeys[TRACE_MAP_SIZE];
static unsigned s_orderIds[TRACE_MAP_SIZE];
static unsigned s_fxKeys[TRACE_MAP_SIZE];
static unsigned s_fxIds[TRACE_MAP_SIZE];
static unsigned s_linkKeys[TRACE_MAP_SIZE];
static unsigned s_linkIds[TRACE_MAP_SIZE];
static unsigned s_orderList[TRACE_OBJECT_LIMIT];
static unsigned s_fxList[TRACE_OBJECT_LIMIT];
static unsigned s_orderUsed[TRACE_OBJECT_LIMIT];
static unsigned s_fxUsed[TRACE_OBJECT_LIMIT];
static unsigned s_linkUsed[2 * TRACE_OBJECT_LIMIT];
static unsigned s_orderUsedCount = 0;
static unsigned s_fxUsedCount = 0;
static unsigned s_linkUsedCount = 0;
static unsigned s_orderCountSeen = 0;
static unsigned s_fxCountSeen = 0;

static unsigned MapSlot(const unsigned* keys, unsigned p)
{
    unsigned slot = (p >> 2) * 2654435761u >> 14;
    while (keys[slot] != 0 && keys[slot] != p)
        slot = (slot + 1) & (TRACE_MAP_SIZE - 1);
    return slot;
}

static int MapFind(const unsigned* keys, const unsigned* ids, unsigned p, unsigned* id)
{
    unsigned slot;
    if (p == 0)
        return 0;
    slot = MapSlot(keys, p);
    if (keys[slot] != p)
        return 0;
    *id = ids[slot];
    return 1;
}

static void MapAdd(unsigned* keys, unsigned* ids, unsigned* used, unsigned* usedCount, unsigned p, unsigned id)
{
    unsigned slot = MapSlot(keys, p);
    if (keys[slot] == 0)
        used[(*usedCount)++] = slot;
    keys[slot] = p;
    ids[slot] = id;
}

#define HASH_MULTIPLY \
    { \
        unsigned pc = (lo & 0xffff) * 435; \
        unsigned pa = (lo >> 16) * 435; \
        unsigned plo = pc + (pa << 16); \
        unsigned carry = plo < pc; \
        hi = hi * 435 + (pa >> 16) + carry + (lo << 8); \
        lo = plo; \
    }

static void HashBuf(const unsigned char* p, unsigned n)
{
    unsigned lo = s_hashLo;
    unsigned hi = s_hashHi;
    while (n >= 8) {
        lo ^= *(const unsigned*)p;
        hi ^= *(const unsigned*)(p + 4);
        HASH_MULTIPLY
        p += 8;
        n -= 8;
    }
    while (n > 0) {
        lo ^= *p++;
        HASH_MULTIPLY
        n--;
    }
    s_hashLo = lo;
    s_hashHi = hi;
}

static void HashU32(unsigned v)
{
    HashBuf((const unsigned char*)&v, 4);
}

static void HashByte(unsigned char v)
{
    HashBuf(&v, 1);
}

static void Resolve(unsigned p, int target, unsigned* tag, unsigned* index)
{
    unsigned base = 0;
    unsigned stride = 1;
    unsigned count = 0;
    *tag = 0;
    *index = 0;
    if (p == 0)
        return;
    *tag = TT_HEAP;
    switch (target) {
    case TT_UNIT:
        base = GameU32(GAME_UNITS);
        stride = UNIT_STRIDE;
        count = *(unsigned short*)GameAt(GAME_POOL_COUNT);
        break;
    case TT_PLAYER:
        base = (unsigned)GameAt(GAME_PLAYERS);
        stride = PLAYER_STRIDE;
        count = PLAYER_SLOTS;
        break;
    case TT_UNITDEF:
        base = GameU32(GAME_DEFS);
        stride = UNITDEF_STRIDE;
        count = GameU32(GAME_DEF_COUNT);
        break;
    case TT_WEAPONDEF:
        base = (unsigned)GameAt(GAME_WEAPONS);
        stride = WEAPONDEF_STRIDE;
        count = 256;
        break;
    case TT_PROJECTILE:
        base = GameU32(GAME_PROJECTILES);
        stride = PROJECTILE_STRIDE;
        count = GameU32(GAME_PROJECTILE_COUNT);
        break;
    case TT_FEATURE:
        base = GameU32(GAME_FEATURES);
        stride = FEATURE_STRIDE;
        count = GameU32(GAME_FEATURE_COUNT);
        break;
    case TT_PIECE:
        base = (unsigned)GameAt(GAME_PIECES);
        stride = PIECE_STRIDE;
        count = PIECE_COUNT;
        break;
    case TT_REC:
        if (p == GameU32(GAME_SPATIAL_OVERFLOW)) {
            *tag = TT_REC;
            *index = 0xffffffff;
            return;
        }
        base = GameU32(GAME_SPATIAL_CELLS);
        stride = REC_STRIDE;
        count = GameU32(GAME_SPATIAL_COUNT);
        break;
    case TT_NODE:
        if (GameU32(GAME_PATHFINDER) == 0)
            return;
        base = *(unsigned*)(GameU32(GAME_PATHFINDER) + PF_POOL);
        stride = NODE_STRIDE;
        count = *(unsigned*)(GameU32(GAME_PATHFINDER) + PF_USED);
        break;
    case TT_MOVECLASS:
        base = (unsigned)MoveClasses();
        stride = MOVECLASS_STRIDE;
        count = MOVECLASS_COUNT;
        break;
    case TT_ORDER:
        if (MapFind(s_orderKeys, s_orderIds, p, index))
            *tag = TT_ORDER;
        return;
    case TT_ORDERFX:
        if (MapFind(s_fxKeys, s_fxIds, p, index))
            *tag = TT_ORDERFX;
        return;
    case TT_LINK:
        if (MapFind(s_linkKeys, s_linkIds, p, index))
            *tag = TT_LINK;
        return;
    default:
        return;
    }
    if (base != 0 && p >= base && p - base < stride * count && (p - base) % stride == 0) {
        *tag = target;
        *index = (p - base) / stride;
    }
}

static void HashPointer(unsigned p, int target)
{
    unsigned tag;
    unsigned index;
    Resolve(p, target, &tag, &index);
    HashByte((unsigned char)tag);
    HashU32(index);
}

static unsigned ReadMasked(const unsigned char* p, const TraceField* f)
{
    unsigned v = 0;
    for (unsigned b = f->size; b > 0; b--)
        v = (v << 8) | p[b - 1];
    return v & f->mask;
}

static void HashField(const unsigned char* base, const TraceField* f)
{
    if (f->kind == TF_POINTER)
        HashPointer(*(const unsigned*)(base + f->offset), f->target);
    else if (f->mask != 0)
        HashU32(ReadMasked(base + f->offset, f));
    else
        HashBuf(base + f->offset, f->size);
}

static void HashPlan(const unsigned char* base, const TraceField* plan, unsigned n)
{
    for (unsigned k = 0; k < n; k++)
        HashField(base, &plan[k]);
}

static void DumpPrefix(const char* path)
{
    fprintf(s_dump, "%u %s %s ", s_traceTick, s_tracePhase, path);
}

static void DumpValue(const unsigned char* p, const TraceField* f)
{
    if (f->kind == TF_POINTER) {
        unsigned tag;
        unsigned index;
        Resolve(*(const unsigned*)p, f->target, &tag, &index);
        if (tag == 0)
            fputs("null", s_dump);
        else if (tag == TT_HEAP)
            fputs("heap", s_dump);
        else if (tag == TT_REC && index == 0xffffffff)
            fputs("rec:overflow", s_dump);
        else
            fprintf(s_dump, "%s:%u", s_targetNames[tag], index);
    } else if (f->kind == TF_SCALAR && f->mask != 0) {
        fprintf(s_dump, "0x%0*x", f->size * 2, ReadMasked(p, f));
    } else if (f->kind == TF_SCALAR) {
        fputs("0x", s_dump);
        for (unsigned b = f->size; b > 0; b--)
            fprintf(s_dump, "%02x", p[b - 1]);
    } else {
        fputs("hex:", s_dump);
        for (unsigned b = 0; b < f->size; b++)
            fprintf(s_dump, "%02x", p[b]);
    }
    fputc('\n', s_dump);
}

static void DumpFields(const char* path, const unsigned char* base, const TraceField* fields, unsigned n)
{
    char full[160];
    for (unsigned k = 0; k < n; k++) {
        const TraceField* f = &fields[k];
        if (f->name[0] != '\0')
            sprintf(full, "%s.%s", path, f->name);
        else
            sprintf(full, "%s.+0x%x", path, f->offset);
        DumpPrefix(full);
        DumpValue(base + f->offset, f);
    }
}

static void VisitElement(const char* path, const unsigned char* base, const TraceTable* t)
{
    HashPlan(base, t->plan, t->planCount);
    if (s_dumpNow)
        DumpFields(path, base, t->fields, t->fieldCount);
}

static void VisitU32(const char* path, unsigned value)
{
    HashU32(value);
    if (s_dumpNow) {
        DumpPrefix(path);
        fprintf(s_dump, "0x%08x\n", value);
    }
}

static void VisitRaw(const char* path, const unsigned char* p, unsigned n)
{
    HashBuf(p, n);
    if (s_dumpNow) {
        DumpPrefix(path);
        fputs("hex:", s_dump);
        for (unsigned b = 0; b < n; b++)
            fprintf(s_dump, "%02x", p[b]);
        fputc('\n', s_dump);
    }
}

static void EndSection()
{
    HashU32(0xffffffff);
}

static void VisitUnits()
{
    unsigned char* units = (unsigned char*)GameU32(GAME_UNITS);
    unsigned count = *(unsigned short*)GameAt(GAME_POOL_COUNT);
    char path[64];
    HashByte(1);
    for (unsigned i = 0; units != NULL && i < count; i++) {
        unsigned char* u = units + i * UNIT_STRIDE;
        if (*(unsigned short*)(u + 0xa6) == 0)
            continue;
        HashU32(i);
        sprintf(path, "units[%u]", i);
        VisitElement(path, u, &kUnitTable);
    }
    EndSection();
}

static void VisitProjectiles()
{
    unsigned char* projectiles = (unsigned char*)GameU32(GAME_PROJECTILES);
    unsigned count = GameU32(GAME_PROJECTILE_COUNT);
    char path[64];
    HashByte(2);
    for (unsigned i = 0; projectiles != NULL && i < count; i++) {
        unsigned char* p = projectiles + i * PROJECTILE_STRIDE;
        if (*(unsigned short*)(p + 0x69) & 2)
            continue;
        HashU32(i);
        sprintf(path, "projectiles[%u]", i);
        VisitElement(path, p, &kProjectileTable);
    }
    EndSection();
}

static void VisitPlayers()
{
    char path[64];
    HashByte(6);
    for (unsigned i = 0; i < PLAYER_SLOTS; i++) {
        HashU32(i);
        sprintf(path, "players[%u]", i);
        VisitElement(path, GameAt(GAME_PLAYERS) + i * PLAYER_STRIDE, &kPlayerTable);
    }
    EndSection();
}

static void VisitFeatures()
{
    unsigned char* entries = (unsigned char*)GameU32(GAME_SPOT_ENTRIES);
    unsigned char list[SPOT_CAPACITY];
    unsigned featureCount = GameU32(GAME_FEATURE_COUNT);
    unsigned char* defs = (unsigned char*)GameU32(GAME_FEATURES);
    char path[64];
    memset(list, 0, sizeof list);
    HashByte(7);
    if (entries != NULL) {
        for (int which = 1; which <= 2; which++) {
            int idx = *(int*)GameAt(which == 1 ? GAME_SPOT_USED_HEAD : GAME_SPOT_REST_HEAD);
            for (int guard = 0; idx >= 0 && idx < SPOT_CAPACITY && guard < SPOT_CAPACITY; guard++) {
                list[idx] = (unsigned char)which;
                idx = *(short*)(entries + idx * SPOT_STRIDE);
            }
        }
        for (unsigned i = 0; i < SPOT_CAPACITY; i++) {
            if (list[i] == 0)
                continue;
            unsigned char* spot = entries + i * SPOT_STRIDE;
            unsigned feature = *(unsigned short*)(spot + 0x2c);
            const TraceTable* t = &kSpotObjectTable;
            if (feature < featureCount && defs != NULL && (*(unsigned short*)(defs + feature * FEATURE_STRIDE + 0xfe) & 1))
                t = &kSpotAnimTable;
            HashU32(i);
            HashByte(list[i]);
            sprintf(path, "features[%u]", i);
            if (s_dumpNow) {
                char name[80];
                sprintf(name, "%s.list", path);
                DumpPrefix(name);
                fprintf(s_dump, "0x%02x\n", list[i]);
            }
            VisitElement(path, spot, t);
        }
    }
    EndSection();
}

static void VisitFieldList(const char* prefix, const unsigned char* base, const TraceField* fields, unsigned n)
{
    for (unsigned k = 0; k < n; k++) {
        const TraceField* f = &fields[k];
        char path[96];
        HashField(base, f);
        if (s_dumpNow) {
            sprintf(path, "%s.%s", prefix, f->name);
            DumpPrefix(path);
            DumpValue(base + f->offset, f);
        }
    }
}

static void VisitGlobalList(const char* prefix, const TraceGlobal* list, unsigned n)
{
    for (unsigned k = 0; k < n; k++) {
        const TraceGlobal* g = &list[k];
        TraceField f;
        char path[96];
        f.name = g->name;
        f.offset = 0;
        f.size = g->size;
        f.kind = g->kind;
        f.target = g->target;
        f.mask = 0;
        if (g->kind == TF_POINTER)
            HashPointer(*(const unsigned*)g->address, g->target);
        else
            HashBuf((const unsigned char*)g->address, g->size);
        if (s_dumpNow) {
            sprintf(path, "%s.%s", prefix, g->name);
            DumpPrefix(path);
            DumpValue((const unsigned char*)g->address, &f);
        }
    }
}

static void VisitWind()
{
    HashByte(8);
    VisitFieldList("wind", GameAt(0), kWindFields, kWindFieldCount);
    EndSection();
}

static void VisitMeteors()
{
    HashByte(9);
    VisitGlobalList("meteors", kMeteorGlobals, kMeteorGlobalsCount);
    EndSection();
}

static void VisitValue(const char* path, unsigned value, unsigned size)
{
    HashBuf((const unsigned char*)&value, size);
    if (s_dumpNow) {
        DumpPrefix(path);
        fprintf(s_dump, "0x%0*x\n", size * 2, value);
    }
}

static void VisitPointer(const char* path, unsigned value, int target)
{
    TraceField f;
    HashPointer(value, target);
    if (s_dumpNow) {
        f.name = "";
        f.offset = 0;
        f.size = 4;
        f.kind = TF_POINTER;
        f.target = (unsigned char)target;
        f.mask = 0;
        DumpPrefix(path);
        DumpValue((const unsigned char*)&value, &f);
    }
}

static void VisitBlob(const char* name, unsigned first, const unsigned char* p, unsigned stride, unsigned count)
{
    static const char digits[] = "0123456789abcdef";
    char path[96];
    char line[64];
    HashBuf(p, stride * count);
    if (!s_dumpNow)
        return;
    for (unsigned i = 0; i < count; i++) {
        const unsigned char* e = p + i * stride;
        unsigned b;
        unsigned len = 4;
        memcpy(line, "hex:", 4);
        for (b = 0; b < stride; b++) {
            line[len++] = digits[e[b] >> 4];
            line[len++] = digits[e[b] & 15];
        }
        line[len++] = '\n';
        line[len] = '\0';
        sprintf(path, "%s[%u]", name, first + i);
        DumpPrefix(path);
        fputs(line, s_dump);
    }
}

static unsigned MapCellCount()
{
    unsigned n = GameU32(GAME_MAP_WIDTH) * GameU32(GAME_MAP_HEIGHT);
    return n <= CELL_LIMIT ? n : 0;
}

static void VisitGameScalars()
{
    HashByte(10);
    VisitFieldList("game", GameAt(0), kGameScalarFields, kGameScalarFieldCount);
    VisitGlobalList("game", kScalarGlobals, kScalarGlobalsCount);
    EndSection();
}

static void VisitMapCells()
{
    unsigned char* cells = (unsigned char*)GameU32(GAME_CELLS);
    unsigned n = MapCellCount();
    HashByte(11);
    VisitValue("cells.count", n, 4);
    if (cells != NULL) {
        unsigned char* copy = (unsigned char*)malloc((size_t)CELL_STRIDE * n);
        if (copy == NULL)
            Fail("testmode: out of memory hashing the map cells\n");
        memcpy(copy, cells, (size_t)CELL_STRIDE * n);
        for (unsigned i = 0; i < n; i++) {
            unsigned char* c = copy + i * CELL_STRIDE;
            unsigned feature = c[CELL_FEATURE] | (c[CELL_FEATURE + 1] << 8);
            c[CELL_FLAGS] &= (unsigned char)~(CELL_FLAGS_DRAW_MARK | CELL_FLAGS_UNUSED);
            if (feature >= 0xfffb && feature != 0xfffe)
                c[CELL_SPOT] = c[CELL_SPOT + 1] = 0;
        }
        VisitBlob("cells", 0, copy, CELL_STRIDE, n);
        free(copy);
    }
    EndSection();
}

static void VisitVisibility()
{
    unsigned char* mask = (unsigned char*)GameU32(GAME_VISIBILITY);
    unsigned entries = MapCellCount() / 4;
    HashByte(12);
    VisitValue("visibility.count", entries, 4);
    if (mask != NULL)
        VisitBlob("visibility", 0, mask, 2, entries);
    EndSection();
}

static void VisitExplored()
{
    char path[64];
    HashByte(13);
    for (unsigned who = 0; who < MAX_PLAYERS; who++) {
        unsigned char* player = GameAt(GAME_PLAYERS) + who * PLAYER_STRIDE;
        unsigned char* cells = *(unsigned char**)(player + PLAYER_EXPLORED);
        unsigned size = *(unsigned*)(player + PLAYER_EXPLORED_SIZE);
        if (cells == NULL || size > EXPLORED_LIMIT)
            size = 0;
        sprintf(path, "players[%u].explored", who);
        VisitValue(path, size, 4);
        if (size != 0)
            VisitBlob(path, 0, cells, 1, size);
    }
    EndSection();
}

static void VisitSpatial()
{
    unsigned char* recs = (unsigned char*)GameU32(GAME_SPATIAL_CELLS);
    unsigned count = GameU32(GAME_SPATIAL_COUNT);
    unsigned char* overflow = (unsigned char*)GameU32(GAME_SPATIAL_OVERFLOW);
    char path[64];
    HashByte(14);
    VisitValue("spatial.width", GameU32(GAME_SPATIAL_WIDTH), 4);
    VisitValue("spatial.height", GameU32(GAME_SPATIAL_HEIGHT), 4);
    if (recs == NULL || count > REC_LIMIT)
        count = 0;
    VisitValue("spatial.count", count, 4);
    for (unsigned r = 0; r < count; r++) {
        sprintf(path, "spatial[%u]", r);
        VisitElement(path, recs + r * REC_STRIDE, &kRecTable);
    }
    HashByte(overflow != NULL);
    if (overflow != NULL)
        VisitElement("spatial.overflow", overflow, &kRecTable);
    EndSection();
}

static unsigned char s_nodeFree[NODE_LIMIT];

static void VisitPathNodes(const unsigned char* pf)
{
    unsigned char* pool = *(unsigned char**)(pf + PF_POOL);
    unsigned char** items = *(unsigned char***)(pf + PF_ITEMS);
    int freeHead = *(int*)(pf + PF_FREE_HEAD);
    unsigned used = *(unsigned*)(pf + PF_USED);
    unsigned count = *(unsigned*)(pf + PF_COUNT);
    char path[96];
    if (pool == NULL || items == NULL || used > NODE_LIMIT || count > used) {
        used = 0;
        count = 0;
    }
    memset(s_nodeFree, 0, used);
    for (unsigned guard = 0; guard < used && freeHead >= 0 && (unsigned)freeHead < used; guard++) {
        if (s_nodeFree[freeHead])
            break;
        s_nodeFree[freeHead] = 1;
        freeHead = *(int*)(pool + freeHead * NODE_STRIDE);
    }
    for (unsigned node = 0; node < used; node++) {
        unsigned char* n = pool + node * NODE_STRIDE;
        if (s_nodeFree[node])
            continue;
        HashU32(node);
        sprintf(path, "pathfinder.pool[%u]", node);
        VisitElement(path, n, &kNodeTable);
        if (*(int*)(n + NODE_G) != 0) {
            strcat(path, ".penalty");
            VisitValue(path, *(unsigned short*)(n + NODE_PENALTY), 2);
        }
    }
    VisitValue("pathfinder.heap.count", count, 4);
    for (unsigned slot = 0; slot < count; slot++) {
        sprintf(path, "pathfinder.heap[%u]", slot);
        VisitPointer(path, (unsigned)items[slot], TT_NODE);
    }
}

static void VisitPathCells(const unsigned char* pf)
{
    unsigned char* cells = *(unsigned char**)(pf + PF_CELLS);
    unsigned* dirty = *(unsigned**)(pf + PF_DIRTY);
    unsigned count = *(unsigned*)(pf + PF_CELL_COUNT);
    char path[96];
    unsigned words;
    if (cells == NULL || dirty == NULL || count > CELL_LIMIT)
        count = 0;
    words = (count + 255) >> 8;
    for (unsigned w = 0; w < words; w++) {
        unsigned bits = dirty[w];
        if (bits == 0)
            continue;
        sprintf(path, "pathfinder.dirty[%u]", w);
        VisitU32(path, bits);
        for (unsigned bit = 0; bit < 32; bit++) {
            if (!((bits >> bit) & 1))
                continue;
            for (unsigned k = 0; k < 8; k++) {
                unsigned index = (w << 8) + (bit << 3) + k;
                const unsigned char* c = cells + index * 4;
                unsigned flags = c[0];
                unsigned state = flags & 3;
                if (index >= count)
                    break;
                sprintf(path, "pathfinder.cells[%u].flags", index);
                VisitValue(path, flags, 1);
                if ((flags & 8) || state == 1 || state == 2) {
                    sprintf(path, "pathfinder.cells[%u].dir", index);
                    VisitValue(path, c[1], 1);
                }
                if (state == 1 || state == 2) {
                    sprintf(path, "pathfinder.cells[%u].node", index);
                    VisitValue(path, *(const unsigned short*)(c + 2), 2);
                }
            }
        }
    }
}

static void VisitPathfinder()
{
    unsigned char* pf = (unsigned char*)GameU32(GAME_PATHFINDER);
    HashByte(16);
    HashByte(pf != NULL);
    if (pf != NULL) {
        VisitElement("pathfinder", pf, &kPathfinderTable);
        if (*(unsigned*)(pf + PF_OBJECT) != 0)
            VisitElement("pathfinder", pf, &kPathfinderSearchTable);
        VisitPathNodes(pf);
        VisitPathCells(pf);
    }
    EndSection();
    HashByte(17);
    VisitGlobalList("pathfinder", kPathGlobals, kPathGlobalsCount);
    EndSection();
}

static void VisitMoveClasses()
{
    unsigned char* classes = MoveClasses();
    char path[64];
    HashByte(18);
    for (unsigned c = 0; c < MOVECLASS_COUNT; c++) {
        sprintf(path, "moveClasses[%u]", c);
        VisitElement(path, classes + c * MOVECLASS_STRIDE, &kMoveClassTable);
    }
    EndSection();
}

static unsigned s_passRow[PASSMAP_ROW_LIMIT];

static void VisitPassMaps()
{
    unsigned char* classes = MoveClasses();
    char path[64];
    HashByte(19);
    for (unsigned c = 0; c < MOVECLASS_COUNT; c++) {
        unsigned char* e = classes + c * MOVECLASS_STRIDE;
        const unsigned* cells = *(const unsigned**)(e + 0x18);
        unsigned width = *(unsigned*)(e + 0x10);
        unsigned height = *(unsigned*)(e + 0x14);
        unsigned full = height >> 4;
        unsigned tail = height & 15;
        if (cells == NULL || width == 0 || height == 0 || width > PASSMAP_ROW_LIMIT
            || width * ((height + 15) >> 4) > PASSMAP_LIMIT)
            continue;
        HashU32(c);
        sprintf(path, "moveClasses[%u].passMap", c);
        VisitBlob(path, 0, (const unsigned char*)cells, 4, full * width);
        if (tail != 0) {
            unsigned mask = (1u << (tail * 2)) - 1;
            for (unsigned x = 0; x < width; x++)
                s_passRow[x] = cells[full * width + x] & mask;
            VisitBlob(path, full * width, (const unsigned char*)s_passRow, 4, width);
        }
    }
    EndSection();
}

enum FxClass { FX_UNKNOWN, FX_APPROACH, FX_RING, FX_MARKER, FX_PATH, FX_AIR };
enum GoalClass { GOAL_UNKNOWN, GOAL_PATROL, GOAL_AISEARCH, GOAL_PACKED, GOAL_LITE, GOAL_PACKEDPOS };

static unsigned ReadU32At(unsigned p, unsigned offset)
{
    return *(const unsigned*)(p + offset);
}

static int FxClassOf(unsigned fx)
{
    unsigned vptr = ReadU32At(fx, 0);
    if (vptr == (unsigned)g_approachRadiusVtable)
        return FX_APPROACH;
    if (vptr == (unsigned)g_ringApproachVtable)
        return FX_RING;
    if (vptr == (unsigned)g_pointMarkerVtable)
        return FX_MARKER;
    if (vptr == (unsigned)g_pathOrderVtable)
        return FX_PATH;
    if (vptr == (unsigned)g_airManeuverOrderVtable)
        return FX_AIR;
    return FX_UNKNOWN;
}

static int GoalClassOf(unsigned goal)
{
    unsigned vptr = ReadU32At(goal, 0);
    if (vptr == (unsigned)g_patrolGoalVtable)
        return GOAL_PATROL;
    if (vptr == (unsigned)g_aiSearchGoalVtable)
        return GOAL_AISEARCH;
    if (vptr == (unsigned)g_packedGoalVtable)
        return GOAL_PACKED;
    if (vptr == (unsigned)g_liteGoalVtable)
        return GOAL_LITE;
    if (vptr == (unsigned)g_packedPosGoalVtable)
        return GOAL_PACKEDPOS;
    return GOAL_UNKNOWN;
}

static void RegisterFx(unsigned fx)
{
    unsigned id;
    if (fx == 0 || MapFind(s_fxKeys, s_fxIds, fx, &id))
        return;
    if (s_fxCountSeen >= TRACE_OBJECT_LIMIT)
        Fail("testmode: more order objects than the trace can number\n");
    s_fxList[s_fxCountSeen] = fx;
    MapAdd(s_fxKeys, s_fxIds, s_fxUsed, &s_fxUsedCount, fx, s_fxCountSeen);
    if (FxClassOf(fx) == FX_PATH)
        MapAdd(s_linkKeys, s_linkIds, s_linkUsed, &s_linkUsedCount, fx + PATHORDER_REF, s_fxCountSeen | LINK_IN_FX);
    s_fxCountSeen++;
}

static void RegisterOrder(unsigned order)
{
    if (s_orderCountSeen >= TRACE_OBJECT_LIMIT)
        Fail("testmode: more orders than the trace can number\n");
    s_orderList[s_orderCountSeen] = order;
    MapAdd(s_orderKeys, s_orderIds, s_orderUsed, &s_orderUsedCount, order, s_orderCountSeen);
    MapAdd(s_linkKeys, s_linkIds, s_linkUsed, &s_linkUsedCount, order + ORDER_LINK, s_orderCountSeen);
    s_orderCountSeen++;
}

static int UnitIsLive(const unsigned char* u)
{
    return *(const unsigned short*)(u + UNIT_LIVE) != 0;
}

static void NumberUnitHeap(unsigned char* units, unsigned count)
{
    while (s_orderUsedCount > 0)
        s_orderKeys[s_orderUsed[--s_orderUsedCount]] = 0;
    while (s_fxUsedCount > 0)
        s_fxKeys[s_fxUsed[--s_fxUsedCount]] = 0;
    while (s_linkUsedCount > 0)
        s_linkKeys[s_linkUsed[--s_linkUsedCount]] = 0;
    s_orderCountSeen = 0;
    s_fxCountSeen = 0;
    for (unsigned i = 0; units != NULL && i < count; i++) {
        unsigned char* u = units + i * UNIT_STRIDE;
        if (!UnitIsLive(u))
            continue;
        for (unsigned which = 0; which < 2; which++) {
            unsigned order = ReadU32At((unsigned)u, which == 0 ? UNIT_LIST : UNIT_LIST2);
            for (unsigned guard = 0; order != 0 && guard < ORDER_CHAIN_LIMIT; guard++) {
                RegisterOrder(order);
                RegisterFx(ReadU32At(order, ORDER_ATTACHED));
                order = ReadU32At(order, ORDER_NEXT);
            }
        }
        unsigned motion = ReadU32At((unsigned)u, UNIT_MOTION);
        if (motion != 0 && ReadU32At(motion, 0) != 0)
            RegisterFx(ReadU32At(ReadU32At(motion, 0), GOAL_TARGET));
    }
}

extern Elem_0043c390* g_missionOrderTableBegin;

static void VisitOrders(unsigned char* units, unsigned count)
{
    char path[96];
    HashByte(20);
    for (unsigned i = 0; units != NULL && i < count; i++) {
        unsigned char* u = units + i * UNIT_STRIDE;
        if (!UnitIsLive(u))
            continue;
        HashU32(i);
        for (unsigned which = 0; which < 2; which++) {
            unsigned order = ReadU32At((unsigned)u, which == 0 ? UNIT_LIST : UNIT_LIST2);
            HashByte((unsigned char)(which + 1));
            for (unsigned n = 0; order != 0 && n < ORDER_CHAIN_LIMIT; n++) {
                if (s_dumpNow)
                    sprintf(path, "units[%u].%s[%u]", i, which == 0 ? "list" : "list2", n);
                VisitElement(path, (const unsigned char*)order, &kOrderTable);
                VisitElement(path, (const unsigned char*)order, &kOrderPosYTable);
                order = ReadU32At(order, ORDER_NEXT);
            }
            HashByte(0);
        }
    }
    EndSection();
}

static void VisitMotions(unsigned char* units, unsigned count)
{
    char path[96];
    HashByte(21);
    for (unsigned i = 0; units != NULL && i < count; i++) {
        unsigned char* u = units + i * UNIT_STRIDE;
        unsigned motion;
        if (!UnitIsLive(u))
            continue;
        motion = ReadU32At((unsigned)u, UNIT_MOTION);
        HashU32(i);
        HashByte(motion != 0);
        if (motion == 0)
            continue;
        if (s_dumpNow)
            sprintf(path, "units[%u].motion", i);
        VisitElement(path, (const unsigned char*)motion, &kUnitMotionTable);
    }
    EndSection();
}

static void DumpElement(const char* path, const unsigned char* base, const TraceTable* t)
{
    if (s_dumpNow)
        DumpFields(path, base, t->fields, t->fieldCount);
}

static void VisitFx()
{
    char path[64];
    char field[80];
    HashByte(22);
    for (unsigned id = 0; id < s_fxCountSeen; id++) {
        unsigned fx = s_fxList[id];
        int cls = FxClassOf(fx);
        unsigned flags;
        if (cls == FX_UNKNOWN)
            HashU32(id);
        if (s_dumpNow) {
            sprintf(path, "orderFx[%u]", id);
            sprintf(field, "%s.class", path);
        }
        if (cls == FX_UNKNOWN) {
            VisitU32(field, (unsigned)cls);
            if (s_dumpNow)
                sprintf(field, "%s.vtableDelta", path);
            VisitU32(field, ReadU32At(fx, 0) - (unsigned)g_pathOrderVtable);
            continue;
        }
        if (s_dumpNow) {
            DumpPrefix(field);
            fprintf(s_dump, "0x%08x\n", (unsigned)cls);
        }
        switch (cls) {
        case FX_APPROACH:
            DumpElement(path, (const unsigned char*)fx, &kApproachRadiusTable);
            break;
        case FX_RING:
            DumpElement(path, (const unsigned char*)fx, &kRingApproachTable);
            break;
        case FX_MARKER:
            DumpElement(path, (const unsigned char*)fx, &kPointMarkerTable);
            break;
        case FX_PATH:
            flags = *(const unsigned short*)(fx + PATHORDER_FLAGS);
            DumpElement(path, (const unsigned char*)fx, &kPathOrderTable);
            VisitElement(path, (const unsigned char*)fx, &kPathOrderRefTable);
            DumpElement(path, (const unsigned char*)fx, &kPathOrderPosYTable);
            if (flags & 0x40)
                DumpElement(path, (const unsigned char*)fx, &kPathOrderHeadingTable);
            if (flags & 1)
                DumpElement(path, (const unsigned char*)fx, &kPathOrderPieceTable);
            if ((flags & 0x82) == 2)
                DumpElement(path, (const unsigned char*)fx, &kPathOrderFollowTable);
            break;
        case FX_AIR:
            flags = *(const unsigned short*)(fx + AIRMANEUVER_FLAGS);
            DumpElement(path, (const unsigned char*)fx, &kAirManeuverOrderTable);
            if (flags & 1)
                DumpElement(path, (const unsigned char*)fx, &kAirManeuverOrderHeadingTable);
            break;
        }
    }
    EndSection();
}

static void VisitScript(unsigned i, const unsigned char* script)
{
    char path[112];
    unsigned table = ReadU32At((unsigned)script, SCRIPT_TABLE);
    unsigned pieces = ReadU32At((unsigned)script, SCRIPT_PIECES);
    unsigned objectState = ReadU32At((unsigned)script, SCRIPT_OBJECT_STATE);
    unsigned pieceCount = 0;
    if (table != 0)
        pieceCount = ReadU32At(table, TABLE_PIECE_COUNT);
    if (pieceCount > SCRIPT_PIECE_LIMIT)
        pieceCount = 0;
    if (pieces == 0 || objectState == 0)
        pieceCount = 0;
    for (unsigned q = 0; q < pieceCount; q++) {
        if (s_dumpNow)
            sprintf(path, "units[%u].script.transforms[%u]", i, q);
        VisitElement(path, (const unsigned char*)objectState + OBJECT_STATE_PIECES + q * OBJECT_STATE_STRIDE,
                     &kPieceTransformTable);
    }
}

static void VisitScripts(unsigned char* units, unsigned count)
{
    HashByte(23);
    for (unsigned i = 0; units != NULL && i < count; i++) {
        unsigned char* u = units + i * UNIT_STRIDE;
        unsigned script;
        if (!UnitIsLive(u))
            continue;
        script = ReadU32At((unsigned)u, UNIT_SCRIPT);
        HashU32(i);
        HashByte(script != 0);
        if (script != 0)
            VisitScript(i, (const unsigned char*)script);
    }
    EndSection();
}

static void VisitUnitHeap()
{
    unsigned char* units = (unsigned char*)GameU32(GAME_UNITS);
    unsigned count = *(unsigned short*)GameAt(GAME_POOL_COUNT);
    NumberUnitHeap(units, count);
    VisitOrders(units, count);
    VisitMotions(units, count);
    VisitFx();
    VisitScripts(units, count);
}

enum TimerClass {
    TIMER_UNKNOWN,
    TIMER_SQUAD,
    TIMER_ASSAULT,
    TIMER_ESCORT,
    TIMER_SQUADSCOUT,
    TIMER_SPATIAL,
    TIMER_SCOUT,
    TIMER_BUILD
};


static int TimerClassOf(unsigned slot)
{
    static const unsigned char classes[SQUAD_TIMERS] = {
        TIMER_UNKNOWN, TIMER_BUILD, TIMER_ASSAULT, TIMER_ESCORT, TIMER_SCOUT,
        TIMER_SQUAD, TIMER_ASSAULT, TIMER_ESCORT, TIMER_SQUADSCOUT, TIMER_SPATIAL
    };
    return classes[slot];
}

int HarnessConditionClass(void* condition);

static int ConditionClassOf(unsigned condition)
{
    return HarnessConditionClass((void*)condition);
}

static unsigned VectorCount(unsigned vec, unsigned elem, const unsigned char** first)
{
    unsigned begin = ReadU32At(vec, VECTOR_FIRST);
    unsigned end = ReadU32At(vec, VECTOR_LAST);
    *first = (const unsigned char*)begin;
    if (begin == 0 || end < begin || (end - begin) % elem != 0 || (end - begin) / elem > VECTOR_LIMIT)
        return 0;
    return (end - begin) / elem;
}

static void VisitUnitVector(const char* path, unsigned vec)
{
    const unsigned char* first;
    char name[128];
    unsigned n = VectorCount(vec, 4, &first);
    sprintf(name, "%s.size", path);
    VisitU32(name, n);
    for (unsigned k = 0; k < n; k++) {
        sprintf(name, "%s[%u]", path, k);
        VisitPointer(name, *(const unsigned*)(first + k * 4), TT_UNIT);
    }
}

static void VisitString(const char* path, const char* text)
{
    unsigned len = 0;
    HashByte(text != NULL);
    if (text != NULL) {
        while (len < STRING_LIMIT && text[len] != '\0')
            len++;
        HashU32(len);
        HashBuf((const unsigned char*)text, len);
    }
    if (s_dumpNow) {
        DumpPrefix(path);
        if (text == NULL)
            fputs("null\n", s_dump);
        else
            fprintf(s_dump, "str:%.*s\n", (int)len, text);
    }
}

static unsigned char* PlayerAt(unsigned slot)
{
    return GameAt(GAME_PLAYERS) + slot * PLAYER_STRIDE;
}

static unsigned char s_stepEndRanks[MAX_PLAYERS];
static int s_stepEndRanksTaken = 0;

static void TakeRanks()
{
    for (int i = 0; i < MAX_PLAYERS; i++)
        s_stepEndRanks[i] = PlayerAt(i)[PLAYER_RANK];
    s_stepEndRanksTaken = 1;
}

static void LogCompactedRanks()
{
    if (!s_stepEndRanksTaken || s_iface == NULL || !s_ifaceOpen)
        return;
    for (int i = 0; i < MAX_PLAYERS; i++) {
        if (PlayerAt(i)[PLAYER_RANK] < s_stepEndRanks[i]) {
            fprintf(s_iface, "%u PLAYERS_COMPACT_RANKS unit -\n", GameU32(GAME_TICK));
            return;
        }
    }
}

struct VectorSpec {
    const char* name;
    unsigned offset;
    unsigned elem;
};

static void VisitUnitResources()
{
    char path[96];
    HashByte(27);
    for (unsigned i = 0; i < PLAYER_SLOTS; i++) {
        unsigned econ = ReadU32At((unsigned)PlayerAt(i), PLAYER_ECON);
        HashU32(i);
        HashByte(econ != 0);
        if (econ == 0)
            continue;
        sprintf(path, "players[%u].econ", i);
        VisitElement(path, (const unsigned char*)econ, &kUnitResourcesTable);
    }
    EndSection();
}

static unsigned PlayerSlotOf(unsigned p)
{
    unsigned base = (unsigned)GameAt(GAME_PLAYERS);
    if (p < base || (p - base) % PLAYER_STRIDE != 0 || (p - base) / PLAYER_STRIDE >= MAX_PLAYERS)
        return 0xff;
    return (p - base) / PLAYER_STRIDE;
}

static void VisitInts(const char* prefix, const unsigned char* base, const TraceField* fields, unsigned n,
                      const char* skip)
{
    char path[160];
    for (unsigned k = 0; k < n; k++) {
        const TraceField* f = &fields[k];
        unsigned v = 0;
        if (skip != NULL && strcmp(f->name, skip) == 0)
            continue;
        sprintf(path, "%s.%s", prefix, f->name);
        if (f->kind == TF_POINTER && f->target == TT_PLAYER) {
            VisitValue(path, PlayerSlotOf(*(const unsigned*)(base + f->offset)), 1);
        } else if (f->kind == TF_POINTER) {
            VisitPointer(path, *(const unsigned*)(base + f->offset), f->target);
        } else {
            for (unsigned b = f->size; b > 0; b--)
                v = (v << 8) | base[f->offset + b - 1];
            if (f->mask != 0)
                v &= f->mask;
            VisitValue(path, v, f->size);
        }
    }
}

static void VisitLosIndex()
{
    char path[96];
    char name[128];
    for (unsigned i = 0; i < MAX_PLAYERS; i++) {
        unsigned ai = (unsigned)g_playerAI[i];
        if (ai == 0)
            continue;
        HashByte(24);
        sprintf(path, "losRadarIndex[%u]", i);
        sprintf(name, "%s.player", path);
        VisitValue(name, i, 4);
        sprintf(name, "%s.hasSpecial", path);
        VisitValue(name, ReadU32At(ai, 0x79), 4);
        sprintf(name, "%s.visible", path);
        VisitUnitVector(name, ai + 0x5);
        sprintf(name, "%s.known", path);
        VisitUnitVector(name, ai + 0x15);
        EndSection();
    }
}

static void VisitFactoryIndex()
{
    char path[96];
    char name[128];
    for (unsigned i = 0; i < MAX_PLAYERS; i++) {
        unsigned ai = (unsigned)g_playerAI[i];
        if (ai == 0)
            continue;
        HashByte(25);
        sprintf(path, "unitsFactories[%u]", i);
        sprintf(name, "%s.player", path);
        VisitValue(name, i, 4);
        sprintf(name, "%s.factories", path);
        VisitUnitVector(name, ai + 0x25);
        EndSection();
    }
}

static void VisitLosRadarState()
{
    unsigned char* units = (unsigned char*)GameU32(GAME_UNITS);
    unsigned slots = *(unsigned short*)GameAt(GAME_POOL_COUNT);
    unsigned char* eyes = (unsigned char*)GameU32(GAME_EYES);
    unsigned count = GameU32(GAME_EYE_COUNT);
    unsigned lo = s_hashLo;
    unsigned hi = s_hashHi;
    char path[96];
    if (!s_dumpNow)
        return;
    HashByte(44);
    VisitValue("losRadarState.unitSlots", slots, 4);
    for (unsigned k = 0; k < slots; k++) {
        const unsigned char* u = units + k * UNIT_STRIDE;
        sprintf(path, "losRadarState.sight[%u].cell", k);
        VisitValue(path, *(const unsigned*)(u + 0x7a), 4);
        sprintf(path, "losRadarState.sight[%u].frameIdx", k);
        VisitValue(path, u[0xf8], 1);
    }
    if (eyes == NULL || count > EYE_CAPACITY)
        count = 0;
    VisitValue("losRadarState.eyes.count", count, 4);
    for (unsigned e = 0; e < count; e++) {
        sprintf(path, "losRadarState.eyes[%u]", e);
        VisitInts(path, eyes + e * EYE_STRIDE, kEyeTable.fields, kEyeTable.fieldCount, NULL);
    }
    EndSection();
    s_hashLo = lo;
    s_hashHi = hi;
}

static void VisitLosRadarAndUnitsIndex()
{
    VisitLosRadarState();
    VisitLosIndex();
    VisitFactoryIndex();
}

static void VisitAiState()
{
    static const VectorSpec vectors[] = {
        { "cells", 0x4d, 8 }, { "vec_65", 0x65, 3 }, { "counts", 0x7d, 2 }, { "vec_8d", 0x8d, 1 },
        { "weights", 0x9d, 1 }, { "vec_ad", 0xad, 1 }, { "vec_bd", 0xbd, 4 }, { "values", 0xcd, 4 },
        { "locked", 0xdd, 4 }
    };
    char record[96];
    char path[160];
    unsigned i;
    for (i = 0; i < MAX_PLAYERS; i++) {
        unsigned ai = (unsigned)g_playerAI[i];
        if (ai == 0)
            continue;
        HashByte(43);
        sprintf(record, "aiState.players[%u]", i);
        sprintf(path, "%s.ai", record);
        VisitInts(path, (const unsigned char*)ai, kPlayerAITable.fields, kPlayerAITable.fieldCount, "hasSpecial");
        for (unsigned v = 0; v < sizeof vectors / sizeof vectors[0]; v++) {
            const unsigned char* first;
            unsigned n = VectorCount(ai + vectors[v].offset, vectors[v].elem, &first);
            sprintf(path, "%s.ai.%s.size", record, vectors[v].name);
            VisitU32(path, n);
            sprintf(path, "%s.ai.%s", record, vectors[v].name);
            VisitRaw(path, first, n * vectors[v].elem);
        }
        EndSection();
    }
    for (i = 0; i < MAX_PLAYERS; i++) {
        unsigned manager = ReadU32At((unsigned)PlayerAt(i), PLAYER_MANAGER);
        if (manager == 0)
            continue;
        HashByte(43);
        sprintf(record, "aiState.players[%u].squadManager", i);
        VisitInts(record, (const unsigned char*)manager, kSquadManagerTable.fields, kSquadManagerTable.fieldCount,
                  NULL);
        for (unsigned t = 0; t < SQUAD_TIMERS; t++) {
            unsigned timer = ReadU32At(manager, MANAGER_TIMERS + t * 4);
            const TraceTable* table;
            int cls = TimerClassOf(t);
            if (timer == 0)
                continue;
            sprintf(path, "%s.timers[%u].class", record, t);
            VisitValue(path, (unsigned)cls, 4);
            if (cls == TIMER_ASSAULT)
                table = &kAssaultTimerTable;
            else if (cls == TIMER_ESCORT)
                table = &kEscortTimerTable;
            else if (cls == TIMER_SPATIAL)
                table = &kSpatialTimerTable;
            else
                table = &kSquadTimerTable;
            sprintf(path, "%s.timers[%u]", record, t);
            VisitInts(path, (const unsigned char*)timer, table->fields, table->fieldCount, NULL);
        }
        EndSection();
    }
    for (i = 0; i < MAX_PLAYERS; i++) {
        unsigned squads = ReadU32At((unsigned)PlayerAt(i), PLAYER_SQUADS);
        if (squads == 0)
            continue;
        for (unsigned s = 0; s < SQUAD_COUNT; s++) {
            unsigned squad = squads + s * SQUAD_STRIDE;
            HashByte(43);
            sprintf(record, "aiState.players[%u].squads[%u]", i, s);
            VisitInts(record, (const unsigned char*)squad, kSquadTable.fields, kSquadTable.fieldCount, NULL);
            sprintf(path, "%s.items", record);
            VisitUnitVector(path, squad + SQUAD_ITEMS);
            EndSection();
        }
    }
}

static void VisitRecState(const char* prefix, const unsigned char* rec)
{
    char path[96];
    sprintf(path, "%s.a", prefix);
    VisitValue(path, rec[0], 1);
    sprintf(path, "%s.flags", prefix);
    VisitValue(path, *(const unsigned*)(rec + 2), 4);
    sprintf(path, "%s.first", prefix);
    VisitPointer(path, *(const unsigned*)(rec + 6), TT_UNIT);
}

static void VisitMapState()
{
    unsigned char* recs = (unsigned char*)GameU32(GAME_SPATIAL_CELLS);
    unsigned count = GameU32(GAME_SPATIAL_COUNT);
    unsigned char* overflow = (unsigned char*)GameU32(GAME_SPATIAL_OVERFLOW);
    char path[64];
    HashByte(45);
    if (recs == NULL || count > REC_LIMIT)
        count = 0;
    VisitValue("mapState.spatial.count", count, 4);
    for (unsigned r = 0; r < count; r++) {
        sprintf(path, "mapState.spatial[%u]", r);
        VisitRecState(path, recs + r * REC_STRIDE);
    }
    VisitValue("mapState.overflow.present", overflow != NULL, 1);
    if (overflow != NULL)
        VisitRecState("mapState.overflow", overflow);
    EndSection();
}

static void VisitPlayersState()
{
    unsigned conditions = GameU32(GAME_CONDITIONS);
    char path[96];
    HashByte(46);
    VisitValue("playersState.endGameCountdown", *(const unsigned short*)GameAt(0x39239), 2);
    for (unsigned i = 0; i < MAX_PLAYERS; i++) {
        sprintf(path, "playersState.players[%u].updateTime", i);
        VisitValue(path, ReadU32At((unsigned)PlayerAt(i), 0xf0), 4);
        sprintf(path, "playersState.players[%u].winLoseTime", i);
        VisitValue(path, ReadU32At((unsigned)PlayerAt(i), 0xf4), 4);
    }
    VisitValue("playersState.conditions.present", conditions != 0, 1);
    if (conditions != 0) {
        VisitInts("playersState.conditions", (const unsigned char*)conditions, kMissionConditionsTable.fields,
                  kMissionConditionsTable.fieldCount, NULL);
        for (unsigned list = 0; list < 2; list++) {
            unsigned count = ReadU32At(conditions, list == 0 ? CONDITIONS_VICTORY_COUNT : CONDITIONS_DEFEAT_COUNT);
            unsigned base = list == 0 ? CONDITIONS_VICTORY : CONDITIONS_DEFEAT;
            if (count > CONDITIONS_LIMIT)
                count = 0;
            for (unsigned k = 0; k < count; k++) {
                unsigned condition = ReadU32At(conditions, base + k * 4);
                int cls;
                if (condition == 0)
                    continue;
                EndSection();
                HashByte(46);
                sprintf(path, "playersState.conditions.%s[%u]", list == 0 ? "victory" : "defeat", k);
                cls = ConditionClassOf(condition);
                if (cls == COND_UNKNOWN) {
                    char msg[160];
                    sprintf(msg, "testmode: unknown mission condition at %08x (vtable %08x) at %s\n", condition,
                            ReadU32At(condition, 0), path);
                    Fail(msg);
                }
                {
                    char field[128];
                    sprintf(field, "%s.class", path);
                    VisitValue(field, (unsigned)cls, 4);
                }
                VisitInts(path, (const unsigned char*)condition, kMissionConditionTable.fields,
                          kMissionConditionTable.fieldCount, NULL);
                if (cls == COND_VICTORY_KILL_MOBILE)
                    VisitInts(path, (const unsigned char*)condition, kConditionNumUnitsTable.fields,
                              kConditionNumUnitsTable.fieldCount, NULL);
                else if (cls == COND_VICTORY_KILL_TYPE || cls == COND_DEFEAT_TYPE_KILLED)
                    VisitInts(path, (const unsigned char*)condition, kConditionNumLeftTable.fields,
                              kConditionNumLeftTable.fieldCount, NULL);
            }
        }
    }
    EndSection();
}

struct DumpSpec {
    const char* name;
    unsigned offset;
    unsigned size;
};

static const DumpSpec s_weaponSlotDump[] = {
    { "aimCob.vtable", 4, 0 },
    { "aimCob.done", 8, 4 },
    { "muzzleAimFromDeltaZ", 0x10, 4 },
    { "reloadTimer", 0x14, 2 },
    { "fireHeading", 0x16, 2 },
    { "firePitch", 0x18, 2 },
};

static const DumpSpec s_projectileDump[] = {
    { "start.x", 0x10, 4 }, { "start.y", 0x14, 4 }, { "start.z", 0x18, 4 },
    { "direction.x", 0x1c, 4 }, { "direction.y", 0x20, 4 }, { "direction.z", 0x24, 4 },
    { "angles.bank", 0x34, 2 }, { "angles.heading", 0x36, 2 }, { "angles.pitch", 0x38, 2 },
    { "speed", 0x3a, 4 }, { "range", 0x3e, 4 }, { "spawnTick", 0x42, 4 }, { "time", 0x46, 4 },
    { "nextSmokeTick", 0x4a, 4 }, { "+0x4e", 0x4e, 0 }, { "+0x56", 0x56, 0 },
    { "cellX", 0x5a, 2 }, { "cellZ", 0x5c, 2 }, { "radius", 0x5e, 2 }, { "active", 0x60, 2 },
    { "piece", 0x62, 2 }, { "propellerSpin", 0x64, 2 }, { "compactIndex", 0x67, 2 }, { "flags", 0x69, 2 },
};

static const DumpSpec s_orderDump[] = {
    { "kind", 4, 1 }, { "state", 5, 1 }, { "flags6", 6, 4 }, { "wakeFrame", 0xa, 4 },
    { "start.x", 0x2e, 2 }, { "start.y", 0x30, 2 }, { "arg0", 0x36, 4 }, { "arg1", 0x3a, 4 },
    { "arg2", 0x3e, 4 }, { "created", 0x46, 4 }, { "subFlags", 0x4e, 4 }, { "attached", 0x52, 0 },
};

static const DumpSpec s_motionDump[] = {
    { "motion.p2.x", 0x14, 4 }, { "motion.p2.y", 0x18, 4 }, { "motion.p2.z", 0x1c, 4 },
    { "motion.turn", 0x24, 2 },
};

static const DumpSpec s_unitsDump[] = {
    { "head", 0xa2, 0 }, { "hoverBobPhase", 0xaa, 2 }, { "healthPercent", 0xf6, 1 },
    { "prevHealthPercent", 0xf7, 1 }, { "unfinishedInitZero", 0x100, 4 },
};

static void DumpPlainValue(const unsigned char* p, const TraceField* f)
{
    TraceField g = *f;
    if (g.kind == TF_POINTER && g.target != TT_UNIT)
        g.target = TT_HEAP;
    DumpValue(p, &g);
}

static void DumpTable(const char* record, const char* prefix, const unsigned char* base, const TraceTable* t)
{
    char path[240];
    for (unsigned k = 0; k < t->fieldCount; k++) {
        const TraceField* f = &t->fields[k];
        if (f->name[0] != '\0')
            sprintf(path, "%s.%s%s", record, prefix, f->name);
        else
            sprintf(path, "%s.%s+0x%x", record, prefix, f->offset);
        DumpPrefix(path);
        DumpPlainValue(base + f->offset, f);
    }
}

static void DumpInt(const char* record, const char* field, const unsigned char* p, unsigned size)
{
    char path[240];
    sprintf(path, "%s.%s", record, field);
    DumpPrefix(path);
    fputs("0x", s_dump);
    for (unsigned b = size; b > 0; b--)
        fprintf(s_dump, "%02x", p[b - 1]);
    fputc('\n', s_dump);
}

static void DumpBytes(const char* record, const char* field, const unsigned char* p, unsigned n)
{
    char path[240];
    sprintf(path, "%s.%s", record, field);
    DumpPrefix(path);
    fputs("hex:", s_dump);
    for (unsigned b = 0; b < n; b++)
        fprintf(s_dump, "%02x", p[b]);
    fputc('\n', s_dump);
}

static void DumpHeap(const char* record, const char* field, unsigned value)
{
    char path[240];
    sprintf(path, "%s.%s", record, field);
    DumpPrefix(path);
    fputs(value != 0 ? "heap\n" : "null\n", s_dump);
}

static void DumpSpecs(const char* record, const char* prefix, const unsigned char* base, const DumpSpec* specs,
                      unsigned n)
{
    char field[120];
    for (unsigned k = 0; k < n; k++) {
        sprintf(field, "%s%s", prefix, specs[k].name);
        if (specs[k].size == 0)
            DumpHeap(record, field, *(const unsigned*)(base + specs[k].offset));
        else
            DumpInt(record, field, base + specs[k].offset, specs[k].size);
    }
}

static void DumpWeaponsState()
{
    char record[96];
    char prefix[32];
    unsigned i;
    unsigned char pieceUsed[PIECE_COUNT];
    unsigned char* units = (unsigned char*)GameU32(GAME_UNITS);
    unsigned slots = *(unsigned short*)GameAt(GAME_POOL_COUNT);
    unsigned debrisCount = GameU32(GAME_DEBRIS_COUNT);
    unsigned char* pieces = GameAt(GAME_PIECES);
    unsigned char* projectiles = (unsigned char*)GameU32(GAME_PROJECTILES);
    unsigned projectileCount = GameU32(GAME_PROJECTILE_COUNT);
    memset(pieceUsed, 0, sizeof pieceUsed);
    if (debrisCount > PIECE_COUNT)
        debrisCount = PIECE_COUNT;

    for (unsigned slot = 0; slot < EXPLODED_SLOTS; slot++) {
        unsigned char* block = g_explodedPieces[slot];
        if (block == NULL)
            continue;
        sprintf(record, "weaponsState.explodedPieces[%u]", slot);
        DumpTable(record, "", block, &kExplodedPieceTable);
        DumpTable(record, "rec.", block + 0x30, &kPieceRecTable);
    }
    for (unsigned d = 0; d < debrisCount; d++) {
        unsigned char* e = GameAt(GAME_DEBRIS) + d * DEBRIS_STRIDE;
        unsigned obj = *(unsigned*)e;
        sprintf(record, "weaponsState.debris[%u]", d);
        DumpTable(record, "", e, &kDebrisTable);
        if (obj >= (unsigned)pieces && (obj - (unsigned)pieces) % PIECE_STRIDE == 0
            && (obj - (unsigned)pieces) / PIECE_STRIDE < PIECE_COUNT)
            pieceUsed[(obj - (unsigned)pieces) / PIECE_STRIDE] = 1;
    }
    for (i = 0; i < PIECE_COUNT; i++) {
        if (!pieceUsed[i])
            continue;
        sprintf(record, "weaponsState.pieces[%u]", i);
        DumpTable(record, "", pieces + i * PIECE_STRIDE, &kPieceTable);
        DumpBytes(record, "vertices", GameAt(GAME_VERTICES) + i * 96, 96);
        for (unsigned k = 0; k < 6; k++) {
            sprintf(prefix, "faces[%u].", k);
            DumpTable(record, prefix, GameAt(GAME_FACES) + (i * 6 + k) * 0x20, &kFaceTable);
        }
    }
    for (i = 0; units != NULL && i < slots; i++) {
        unsigned char* u = units + i * UNIT_STRIDE;
        if (!UnitIsLive(u))
            continue;
        sprintf(record, "weaponsState.units[%u]", i);
        for (unsigned k = 0; k < 3; k++) {
            sprintf(prefix, "weapons[%u].", k);
            DumpSpecs(record, prefix, u + 4 + 0x1c * k, s_weaponSlotDump,
                      sizeof s_weaponSlotDump / sizeof s_weaponSlotDump[0]);
        }
    }
    for (i = 0; projectiles != NULL && i < projectileCount; i++) {
        unsigned char* pr = projectiles + i * PROJECTILE_STRIDE;
        if (*(unsigned short*)(pr + 0x69) & 2)
            continue;
        sprintf(record, "weaponsState.projectiles[%u]", i);
        DumpSpecs(record, "", pr, s_projectileDump, sizeof s_projectileDump / sizeof s_projectileDump[0]);
    }
}

static void DumpOrdersState()
{
    char record[96];
    char prefix[32];
    unsigned char* units = (unsigned char*)GameU32(GAME_UNITS);
    unsigned slots = *(unsigned short*)GameAt(GAME_POOL_COUNT);
    for (unsigned i = 0; units != NULL && i < slots; i++) {
        unsigned char* u = units + i * UNIT_STRIDE;
        if (!UnitIsLive(u))
            continue;
        if (ReadU32At((unsigned)u, UNIT_LIST) == 0 && ReadU32At((unsigned)u, UNIT_LIST2) == 0)
            continue;
        sprintf(record, "ordersState.units[%u]", i);
        for (unsigned which = 0; which < 2; which++) {
            unsigned order = ReadU32At((unsigned)u, which == 0 ? UNIT_LIST : UNIT_LIST2);
            for (unsigned n = 0; order != 0 && n < ORDER_CHAIN_LIMIT; n++) {
                sprintf(prefix, "%s[%u].", which == 0 ? "list" : "list2", n);
                DumpSpecs(record, prefix, (const unsigned char*)order, s_orderDump,
                          sizeof s_orderDump / sizeof s_orderDump[0]);
                order = ReadU32At(order, ORDER_NEXT);
            }
        }
    }
}

static void DumpGoal(const char* record, unsigned goal)
{
    unsigned cls = 0;
    unsigned n;
    if (goal != 0) {
        cls = (unsigned)GoalClassOf(goal);
        if (cls == GOAL_UNKNOWN) {
            char msg[160];
            sprintf(msg, "testmode: unknown motion goal at %08x (vtable %08x)\n", goal, ReadU32At(goal, 0));
            Fail(msg);
        }
    }
    DumpInt(record, "goal.class", (const unsigned char*)&cls, 4);
    switch (cls) {
    case GOAL_PATROL:
        DumpTable(record, "goal.", (const unsigned char*)goal, &kPatrolGoalTable);
        n = ReadU32At(goal, PATROL_COUNT);
        if (n > PATROL_POINT_LIMIT)
            n = PATROL_POINT_LIMIT;
        DumpBytes(record, "goal.points", (const unsigned char*)goal + PATROL_POINTS, n * 4);
        break;
    case GOAL_AISEARCH:
        DumpTable(record, "goal.", (const unsigned char*)goal, &kAiSearchGoalTable);
        n = ReadU32At(goal, AISEARCH_COUNT);
        if (n > AISEARCH_POINT_LIMIT)
            n = AISEARCH_POINT_LIMIT;
        DumpBytes(record, "goal.points", (const unsigned char*)goal + AISEARCH_POINTS, n * 4);
        break;
    case GOAL_PACKED:
    case GOAL_PACKEDPOS:
        DumpTable(record, "goal.", (const unsigned char*)goal, &kPackedGoalTable);
        break;
    case GOAL_LITE:
        DumpTable(record, "goal.", (const unsigned char*)goal, &kPackedGoalTable);
        DumpTable(record, "goal.", (const unsigned char*)goal, &kLiteGoalStateTable);
        break;
    }
}

static void DumpMovementState()
{
    char record[96];
    unsigned char* units = (unsigned char*)GameU32(GAME_UNITS);
    unsigned slots = *(unsigned short*)GameAt(GAME_POOL_COUNT);
    for (unsigned i = 0; units != NULL && i < slots; i++) {
        unsigned char* u = units + i * UNIT_STRIDE;
        unsigned motion;
        if (!UnitIsLive(u))
            continue;
        motion = ReadU32At((unsigned)u, UNIT_MOTION);
        if (motion == 0)
            continue;
        sprintf(record, "movementState.units[%u]", i);
        DumpSpecs(record, "", (const unsigned char*)motion, s_motionDump, sizeof s_motionDump / sizeof s_motionDump[0]);
        DumpGoal(record, ReadU32At(motion, 0));
    }
}

static void DumpChannel(const char* record, unsigned c, const unsigned char* channel)
{
    char prefix[32];
    char field[48];
    unsigned state = *(const unsigned*)channel;
    int sp;
    unsigned live;
    sprintf(prefix, "channels[%u].", c);
    if (state == 0) {
        sprintf(field, "%sstate", prefix);
        DumpInt(record, field, channel, 4);
        return;
    }
    DumpTable(record, prefix, channel, &kScriptChannelTable);
    sp = *(const int*)(channel + 8);
    live = sp < -1 ? 0 : (unsigned)(sp + 1);
    if (live > SCRIPT_STACK_LIMIT)
        live = SCRIPT_STACK_LIMIT;
    sprintf(field, "%sstack", prefix);
    DumpBytes(record, field, channel + SCRIPT_STACK, live * 4);
    if ((state & 0xff000000) == 0x2000000) {
        switch (state & 0xf00000) {
        case 0x100000:
        case 0x200000:
            DumpTable(record, prefix, channel, &kScriptChannelPieceTable);
            break;
        case 0x400000:
            DumpTable(record, prefix, channel, &kScriptChannelDelayTable);
            break;
        case 0x800000:
            DumpTable(record, prefix, channel, &kScriptChannelWaitTable);
            break;
        }
    }
}

static void DumpScriptsState()
{
    char record[96];
    char prefix[32];
    unsigned char* units = (unsigned char*)GameU32(GAME_UNITS);
    unsigned slots = *(unsigned short*)GameAt(GAME_POOL_COUNT);
    for (unsigned i = 0; units != NULL && i < slots; i++) {
        unsigned char* u = units + i * UNIT_STRIDE;
        unsigned script;
        unsigned table;
        unsigned statics;
        unsigned pieces;
        unsigned staticCount = 0;
        unsigned pieceCount = 0;
        if (!UnitIsLive(u))
            continue;
        script = ReadU32At((unsigned)u, UNIT_SCRIPT);
        if (script == 0)
            continue;
        sprintf(record, "scriptsState.units[%u]", i);
        table = ReadU32At(script, SCRIPT_TABLE);
        statics = ReadU32At(script, SCRIPT_STATICS);
        pieces = ReadU32At(script, SCRIPT_PIECES);
        if (table != 0) {
            staticCount = ReadU32At(table, TABLE_STATIC_COUNT);
            pieceCount = ReadU32At(table, TABLE_PIECE_COUNT);
        }
        if (staticCount > SCRIPT_STATIC_LIMIT || statics == 0)
            staticCount = 0;
        if (pieceCount > SCRIPT_PIECE_LIMIT || pieces == 0)
            pieceCount = 0;
        DumpTable(record, "", (const unsigned char*)script, &kScriptStateTable);
        for (unsigned c = 0; c < SCRIPT_CHANNEL_COUNT; c++)
            DumpChannel(record, c, (const unsigned char*)script + SCRIPT_CHANNELS + c * SCRIPT_CHANNEL_STRIDE);
        DumpInt(record, "statics.count", (const unsigned char*)&staticCount, 4);
        DumpBytes(record, "statics", (const unsigned char*)statics, staticCount * 4);
        for (unsigned q = 0; q < pieceCount; q++) {
            sprintf(prefix, "pieces[%u].", q);
            DumpTable(record, prefix, (const unsigned char*)pieces + q * SCRIPT_PIECE_STRIDE, &kScriptPieceTable);
        }
    }
}

static void DumpUnitsState()
{
    char record[96];
    unsigned char* units = (unsigned char*)GameU32(GAME_UNITS);
    unsigned slots = *(unsigned short*)GameAt(GAME_POOL_COUNT);
    if (!s_dumpNow)
        return;
    for (unsigned i = 0; units != NULL && i < slots; i++) {
        unsigned char* u = units + i * UNIT_STRIDE;
        if (!UnitIsLive(u))
            continue;
        sprintf(record, "unitsState.units[%u]", i);
        DumpSpecs(record, "", u, s_unitsDump, sizeof s_unitsDump / sizeof s_unitsDump[0]);
        DumpBytes(record, "unknown_10a", u + 0x10a, 4);
        DumpInt(record, "zBufferFlag", u + 0x114, 4);
    }
}

static void VisitPrivateState()
{
    unsigned lo = s_hashLo;
    unsigned hi = s_hashHi;
    if (!s_dumpNow)
        return;
    VisitAiState();
    DumpWeaponsState();
    DumpOrdersState();
    DumpMovementState();
    VisitMapState();
    VisitPlayersState();
    DumpScriptsState();
    s_hashLo = lo;
    s_hashHi = hi;
}

static void VisitWeaponTable(const char* path, unsigned table)
{
    char field[128];
    unsigned first;
    unsigned last;
    unsigned n;
    HashByte(table != 0);
    if (table == 0)
        return;
    first = ReadU32At(table, WEAPON_TABLE_FIRST);
    last = ReadU32At(table, WEAPON_TABLE_LAST);
    n = first != 0 && last >= first && (last - first) % WEAPON_ENTRY_SIZE == 0
        ? (last - first) / WEAPON_ENTRY_SIZE : 0;
    if (n > VECTOR_LIMIT)
        n = 0;
    sprintf(field, "%s.entries", path);
    VisitU32(field, n);
    for (unsigned k = 0; k < n; k++) {
        unsigned entry = first + k * WEAPON_ENTRY_SIZE;
        sprintf(field, "%s[%u].name", path, k);
        VisitString(field, (const char*)ReadU32At(entry, 0));
        sprintf(field, "%s[%u].value", path, k);
        VisitU32(field, ReadU32At(entry, 4));
    }
}

static void VisitWeaponDefs()
{
    char path[96];
    HashByte(30);
    for (unsigned i = 0; i < WEAPON_COUNT; i++) {
        const unsigned char* w = GameAt(GAME_WEAPONS) + i * WEAPONDEF_STRIDE;
        sprintf(path, "weapons[%u]", i);
        VisitElement(path, w, &kWeaponDefDataTable);
        strcat(path, ".damage");
        VisitWeaponTable(path, ReadU32At((unsigned)w, WEAPON_TABLE));
    }
    EndSection();
}

static void VisitUnitDefs()
{
    unsigned char* defs = (unsigned char*)GameU32(GAME_DEFS);
    unsigned count = GameU32(GAME_DEF_COUNT);
    char path[96];
    HashByte(29);
    if (defs == NULL || count > DEF_LIMIT)
        count = 0;
    VisitU32("defs.count", count);
    for (unsigned i = 0; i < count; i++) {
        const unsigned char* d = defs + i * UNITDEF_STRIDE;
        unsigned yardmap = ReadU32At((unsigned)d, DEF_YARDMAP);
        unsigned ids = ReadU32At((unsigned)d, DEF_IDS);
        unsigned idCount = ReadU32At((unsigned)d, DEF_ID_COUNT);
        unsigned yardSize = (unsigned)*(const short*)(d + DEF_FOOTPRINT_X) * (unsigned)*(const short*)(d + DEF_FOOTPRINT_Z);
        sprintf(path, "defs[%u]", i);
        VisitElement(path, d, &kUnitDefDataTable);
        if (yardmap == 0 || yardSize > DEF_YARD_LIMIT)
            yardSize = 0;
        strcat(path, ".yardmap");
        VisitU32(path, yardSize);
        VisitRaw(path, (const unsigned char*)yardmap, yardSize);
        if (ids == 0 || idCount > DEF_ID_LIMIT)
            idCount = 0;
        sprintf(path, "defs[%u].ids", i);
        VisitU32(path, idCount);
        VisitRaw(path, (const unsigned char*)ids, idCount * 2);
        for (unsigned m = 0; m < 4; m++) {
            unsigned mask = ReadU32At((unsigned)d, m < 3 ? DEF_WEAPON_CATEGORIES + m * 4 : DEF_CATEGORIES);
            sprintf(path, "defs[%u].categories[%u]", i, m);
            HashByte(mask != 0);
            if (mask != 0)
                VisitRaw(path, (const unsigned char*)mask, DEF_MASK_SIZE);
        }
    }
    EndSection();
}

static void VisitMission()
{
    unsigned mission = GameU32(GAME_MISSION);
    char path[96];
    HashByte(31);
    HashByte(mission != 0);
    if (mission != 0) {
        unsigned units = ReadU32At(mission, MISSION_UNITS);
        unsigned unitCount = ReadU32At(mission, MISSION_UNIT_COUNT);
        unsigned rules = ReadU32At(mission, MISSION_RULES);
        unsigned ruleCount = ReadU32At(mission, MISSION_RULE_COUNT);
        unsigned features = ReadU32At(mission, MISSION_FEATURES);
        unsigned featureCount = ReadU32At(mission, MISSION_FEATURE_COUNT);
        VisitElement("mission", (const unsigned char*)mission, &kMissionDataTable);
        if (ReadU32At(mission, MISSION_TYPE) == MISSION_TYPE_CAMPAIGN)
            VisitElement("mission", (const unsigned char*)mission, &kMissionStartRestTable);
        if (units == 0 || unitCount > MISSION_LIMIT)
            unitCount = 0;
        if (rules == 0 || ruleCount > MISSION_LIMIT)
            ruleCount = 0;
        if (features == 0 || featureCount > MISSION_LIMIT)
            featureCount = 0;
        VisitU32("mission.units.count", unitCount);
        for (unsigned ku = 0; ku < unitCount; ku++) {
            unsigned unit = units + ku * MISSION_UNIT_SIZE;
            sprintf(path, "mission.units[%u].name", ku);
            VisitString(path, (const char*)ReadU32At(unit, 0));
            sprintf(path, "mission.units[%u].ident", ku);
            VisitString(path, (const char*)ReadU32At(unit, 4));
            sprintf(path, "mission.units[%u].initialMission", ku);
            VisitString(path, (const char*)ReadU32At(unit, 8));
            sprintf(path, "mission.units[%u]", ku);
            VisitRaw(path, (const unsigned char*)unit + 0xc, MISSION_UNIT_SIZE - 0xc);
        }
        VisitU32("mission.rules.count", ruleCount);
        VisitRaw("mission.rules", (const unsigned char*)rules, ruleCount * MISSION_RULE_SIZE);
        VisitU32("mission.features.count", featureCount);
        for (unsigned kf = 0; kf < featureCount; kf++) {
            unsigned feature = features + kf * MISSION_FEATURE_SIZE;
            sprintf(path, "mission.features[%u].name", kf);
            VisitString(path, (const char*)feature);
            sprintf(path, "mission.features[%u].pos", kf);
            VisitRaw(path, (const unsigned char*)feature + MISSION_FEATURE_POS, 8);
        }
    }
    EndSection();
}

static void VisitPlayerHeap()
{
    VisitLosRadarAndUnitsIndex();
    DumpUnitsState();
    VisitUnitResources();
}

static void VisitConstants()
{
    VisitUnitDefs();
    VisitWeaponDefs();
    VisitMission();
}

enum { PATH_RESULT_POINTS = 64 };

struct PathResult {
    int kind;
    int status;
    unsigned unitTag;
    unsigned unitId;
    unsigned tick;
    int count;
    int delivered;
    short points[PATH_RESULT_POINTS * 2];
};

static PathResult* s_pathResults = NULL;
static unsigned s_pathResultCount = 0;
static unsigned s_pathResultCapacity = 0;

static void AddPathResult(const void* unit, int kind, int status, const void* points, int count)
{
    if (!s_testMode || s_trace == NULL)
        return;
    if (s_pathResultCount == s_pathResultCapacity) {
        unsigned grown = s_pathResultCapacity == 0 ? 64 : s_pathResultCapacity * 2;
        PathResult* items = (PathResult*)realloc(s_pathResults, grown * sizeof(PathResult));
        if (items == NULL) {
            Fail("testmode: no memory for the path results\n");
            return;
        }
        s_pathResults = items;
        s_pathResultCapacity = grown;
    }
    PathResult* r = &s_pathResults[s_pathResultCount++];
    memset(r, 0, sizeof *r);
    r->kind = kind;
    r->status = status;
    Resolve((unsigned)unit, TT_UNIT, &r->unitTag, &r->unitId);
    r->tick = GameU32(GAME_TICK);
    r->count = count;
    r->delivered = count < 0 ? 0 : (count > PATH_RESULT_POINTS ? PATH_RESULT_POINTS : count);
    if (r->delivered > 0)
        memcpy(r->points, points, r->delivered * 4);
}

void __stdcall HarnessPathStarted(const void* unit, int status)
{
    AddPathResult(unit, 0, status, NULL, 0);
}

void __stdcall HarnessPathFinished(const void* unit, int status, const void* points, int count)
{
    AddPathResult(unit, 2, status, points, count);
}

static void VisitPathResults()
{
    char path[64];
    unsigned k;
    if (!s_dumpNow)
        return;
    DumpPrefix("results.count");
    fprintf(s_dump, "0x%08x\n", s_pathResultCount);
    for (k = 0; k < s_pathResultCount; k++) {
        const PathResult* r = &s_pathResults[k];
        sprintf(path, "results[%u].kind", k);
        DumpPrefix(path);
        fprintf(s_dump, "0x%08x\n", (unsigned)r->kind);
        sprintf(path, "results[%u].status", k);
        DumpPrefix(path);
        fprintf(s_dump, "0x%08x\n", (unsigned)r->status);
        sprintf(path, "results[%u].unit", k);
        DumpPrefix(path);
        if (r->unitTag == 0)
            fputs("null", s_dump);
        else if (r->unitTag == TT_HEAP)
            fputs("heap", s_dump);
        else
            fprintf(s_dump, "%s:%u", s_targetNames[r->unitTag], r->unitId);
        fputc('\n', s_dump);
        sprintf(path, "results[%u].tick", k);
        DumpPrefix(path);
        fprintf(s_dump, "0x%08x\n", r->tick);
        sprintf(path, "results[%u].count", k);
        DumpPrefix(path);
        fprintf(s_dump, "0x%08x\n", (unsigned)r->count);
        sprintf(path, "results[%u].points", k);
        DumpPrefix(path);
        fputs("hex:", s_dump);
        for (int b = 0; b < r->delivered * 4; b++)
            fprintf(s_dump, "%02x", ((const unsigned char*)r->points)[b]);
        fputc('\n', s_dump);
    }
}

static void VisitPrivatePathfinder()
{
    if (!s_dumpNow)
        return;
    unsigned lo = s_hashLo;
    unsigned hi = s_hashHi;
    VisitPathfinder();
    s_hashLo = lo;
    s_hashHi = hi;
}

static void VisitWorld()
{
    VisitGameScalars();
    VisitMapCells();
    VisitVisibility();
    VisitExplored();
    VisitSpatial();
    VisitPrivatePathfinder();
    VisitPrivateState();
    VisitMoveClasses();
    VisitPassMaps();
    VisitUnitHeap();
    VisitPlayerHeap();
    if (s_traceTick == 1)
        VisitConstants();
    VisitPathResults();
}

enum {
    GAME_LOCAL_PLAYER = 0x2a42,
    GAME_PLAYER_INDEX = 0x2a43,
    GAME_ORDER_MODE = 0x2cc3,
    GAME_BUILD_TYPE = 0x2cc4,
    GAME_HOVER_UNIT = 0x2cba,
    GAME_POS = 0x2caa,
    UNIT_PLAYER = 0x96,
    UNIT_TYPE = 0xa6,
    UNIT_FLAGS = 0x110,
    UNITDEF_NAME = 0x20,
    UNIT_SELECTED = 0x10
};

void __stdcall IssueOrderToSelection(void* mouse, int mode, int kind, int* pos, int typeId, int amount);
void __stdcall IssueMobileBuildOrders(void* mouse);
struct Unit;
void __stdcall QueueBuildOrder(char* name, Unit* unit, int count);
int __stdcall FindOrderByType(int unit, MissionType kind);
void __stdcall DeleteOrder(int unit, int arg);
int UpdatePlacementGhostValidity(void);
int __stdcall GetGroundHeight(int* pos);
struct Pos_00485a40 {
    int x, y, z;
};
Unit* __stdcall CreateUnit(unsigned char player, unsigned short typeId, Pos_00485a40 pos, int param_5, int mode,
                           unsigned short id);
void __stdcall SnapWorldPosToFootprint(UnitDef* unit, Vec3* pos);
void __stdcall UpdateObjectState(void* unit);

static unsigned short s_explodedDef[EXPLODED_SLOTS];

static void NoteExplodedPieceDef(const unsigned char* unit)
{
    for (int i = 0; i < EXPLODED_SLOTS; i++) {
        if (g_explodedPieces[i] == NULL) {
            s_explodedDef[i] = *(const unsigned short*)(unit + 0xa6);
            return;
        }
    }
}

void HarnessPoseObject(void* unit)
{
    unsigned char* u = (unsigned char*)unit;
    NoteExplodedPieceDef(u);
    unsigned char* state = *(unsigned char**)(u + 0x9e);
    if (state == NULL)
        return;
    memcpy(state + 0x18, u + 0x64, 6);
    *(int*)(state + 8) = 1;
    *(short*)(*(unsigned char**)(state + 0x1e) + 0x26) = 0;
    UpdateObjectState(unit);
}

static unsigned char* PoolUnit(unsigned index)
{
    return (unsigned char*)GameU32(GAME_UNITS) + index * UNIT_STRIDE;
}

static int FindDefIndexAt(int lineNo, const char* key, const char* name)
{
    unsigned char* defs = (unsigned char*)GameU32(GAME_DEFS);
    unsigned count = GameU32(GAME_DEF_COUNT);
    for (unsigned i = 1; i < count; i++) {
        if (_stricmp((const char*)defs + i * UNITDEF_STRIDE + UNITDEF_NAME, name) == 0)
            return (int)i;
    }
    char detail[100];
    sprintf(detail, ", the game has no unit type \"%.40s\"", name);
    FailLine(lineNo, "names an unknown unit type", key, detail);
    return 0;
}

static int FindDefIndex(const ScriptedOrder* o, const char* name)
{
    return FindDefIndexAt(o->lineNo, "order", name);
}

static int IsWeaponBuildName(const char* name)
{
    return strcmp(name, "MAKENUKE") == 0 || strcmp(name, "MAKEANTI") == 0;
}

static void WorldPosition(int x, int z, int* pos)
{
    pos[0] = x << 16;
    pos[2] = z << 16;
    pos[1] = GetGroundHeight(pos);
    if (pos[1] < *GameAt(0x1427f))
        pos[1] = *GameAt(0x1427f);
    pos[1] <<= 16;
}

static int UnitIsSlot(const unsigned char* u, int slot)
{
    return *(unsigned*)(u + UNIT_PLAYER) == (unsigned)(GameAt(GAME_PLAYERS) + slot * PLAYER_STRIDE);
}

static int SelectorMatches(const unsigned char* u, const UnitSelector* sel, int defIndex)
{
    if (*(unsigned short*)(u + UNIT_TYPE) == 0 || !UnitIsSlot(u, sel->slot))
        return 0;
    return sel->all || *(unsigned short*)(u + UNIT_TYPE) == defIndex;
}

static int FindNth(const ScriptedOrder* o, const UnitSelector* sel)
{
    int defIndex = sel->all ? 0 : FindDefIndex(o, sel->type);
    unsigned count = *(unsigned short*)GameAt(GAME_POOL_COUNT);
    int seen = 0;
    for (unsigned i = 0; i < count; i++) {
        if (SelectorMatches(PoolUnit(i), sel, defIndex) && ++seen == sel->count)
            return (int)i;
    }
    char detail[160];
    sprintf(detail, ", only %d live of that selector at tick %u", seen, GameU32(GAME_TICK));
    FailLine(o->lineNo, "names a unit that does not exist", "order", detail);
    return 0;
}

static void IssueScriptedOrder(const ScriptedOrder* o)
{
    unsigned count = *(unsigned short*)GameAt(GAME_POOL_COUNT);
    unsigned i;
    int defIndex = o->who.all ? 0 : FindDefIndex(o, o->who.type);
    int buildType = 0;
    if (o->kind == ORDER_BUILD || (o->kind == ORDER_QBUILD && !IsWeaponBuildName(o->buildType)))
        buildType = FindDefIndex(o, o->buildType);
    int target = 0;
    int pos[3];

    unsigned char* selected = (unsigned char*)malloc(count + 1);
    int chosen = 0;
    int seen = 0;
    for (i = 0; i < count; i++) {
        unsigned char* u = PoolUnit(i);
        selected[i] = 0;
        if (*(unsigned short*)(u + UNIT_TYPE) == 0 || !UnitIsSlot(u, o->who.slot))
            continue;
        selected[i] = (u[UNIT_FLAGS] & UNIT_SELECTED) ? 1 : 2;
        u[UNIT_FLAGS] &= ~UNIT_SELECTED;
        if (SelectorMatches(u, &o->who, defIndex) && (o->who.all || ++seen == o->who.count)) {
            u[UNIT_FLAGS] |= UNIT_SELECTED;
            chosen++;
        }
    }
    if (chosen == 0) {
        char detail[160];
        sprintf(detail, ", only %d live of that selector at tick %u", seen, GameU32(GAME_TICK));
        FailLine(o->lineNo, "names a unit that does not exist", "order", detail);
    }

    int x = o->x;
    int z = o->z;
    if (o->hasUnitTarget) {
        target = FindNth(o, &o->targetUnit);
        unsigned char* t = PoolUnit(target);
        x = *(int*)(t + 0x6a) >> 16;
        z = *(int*)(t + 0x72) >> 16;
    }
    if (x >= (int)GameU32(0x1422b) || z >= (int)GameU32(0x1422f)) {
        FailLine(o->lineNo, "has a position outside the map", "order", "");
    }
    WorldPosition(x, z, pos);

    unsigned char savedLocal = *GameAt(GAME_LOCAL_PLAYER);
    unsigned char savedIndex = *GameAt(GAME_PLAYER_INDEX);
    unsigned short savedHover = *(unsigned short*)GameAt(GAME_HOVER_UNIT);
    unsigned char mouse[32];
    memset(mouse, 0, sizeof mouse);
    *GameAt(GAME_LOCAL_PLAYER) = (unsigned char)o->who.slot;
    *GameAt(GAME_PLAYER_INDEX) = (unsigned char)o->who.slot;
    *(unsigned short*)GameAt(GAME_HOVER_UNIT) = (unsigned short)target;
    memcpy(GameAt(GAME_POS), pos, sizeof pos);
    *GameAt(GAME_ORDER_MODE) = s_orderModes[o->kind].mode;
    unsigned* entryFlags = (unsigned*)(GameAt(0x2c76) + 8);
    unsigned savedEntryFlags = *entryFlags;
    if (o->queue)
        *entryFlags |= 4;
    if (o->kind == ORDER_QBUILD) {
        for (i = 0; i < count; i++) {
            unsigned char* u = PoolUnit(i);
            if (selected[i] != 0 && (u[UNIT_FLAGS] & UNIT_SELECTED))
                QueueBuildOrder((char*)o->buildType, (Unit*)u, o->argument);
        }
    } else if (o->kind == ORDER_SELFDESTRUCT) {
        MissionType order((char*)s_orderModes[o->kind].mission);
        int found = 0;
        for (i = 0; i < count; i++) {
            unsigned char* u = PoolUnit(i);
            if (selected[i] == 0 || !(u[UNIT_FLAGS] & UNIT_SELECTED))
                continue;
            int existing = FindOrderByType((int)u, order);
            if (existing) {
                found = 1;
                DeleteOrder((int)u, existing);
            }
        }
        if (found == 0)
            IssueOrderToSelection(GameAt(0x2c76), 0, order.index, s_noPosition, 0, 0);
    } else if (OrderTakesNoTarget(o->kind)) {
        const char* mission = s_orderModes[o->kind].mission;
        if (o->kind == ORDER_CLOAK && !o->argument)
            mission = "CLOAK_OFF";
        if (o->kind == ORDER_ACTIVATE || o->kind == ORDER_DEACTIVATE || o->kind == ORDER_STOP || o->kind == ORDER_CLOAK)
            IssueOrderToSelection(GameAt(0x2c76), 0, MissionType((char*)mission).index, s_noPosition, 0, 0);
        else
            IssueOrderToSelection(GameAt(0x2c76), 0, MissionType((char*)mission).index, s_noPosition, o->argument, 0);
    } else if (o->kind == ORDER_BUILD) {
        *(unsigned short*)GameAt(GAME_BUILD_TYPE) = (unsigned short)buildType;
        if (!UpdatePlacementGhostValidity()) {
            char detail[100];
            sprintf(detail, ", %.40s cannot be built at %d %d", o->buildType, x, z);
            FailLine(o->lineNo, "gives a bad build site", "order", detail);
        }
        IssueMobileBuildOrders(mouse);
    } else {
        IssueOrderToSelection(GameAt(0x2c76), s_orderModes[o->kind].mode, 0, (int*)GameAt(GAME_POS), 0, 0);
    }
    *entryFlags = savedEntryFlags;
    *GameAt(GAME_ORDER_MODE) = 1;
    *(unsigned short*)GameAt(GAME_HOVER_UNIT) = savedHover;
    *GameAt(GAME_LOCAL_PLAYER) = savedLocal;
    *GameAt(GAME_PLAYER_INDEX) = savedIndex;

    for (i = 0; i < count; i++) {
        unsigned char* u = PoolUnit(i);
        if (selected[i] == 0)
            continue;
        u[UNIT_FLAGS] &= ~UNIT_SELECTED;
        if (selected[i] == 1)
            u[UNIT_FLAGS] |= UNIT_SELECTED;
    }
    free(selected);
}

static void IssueScriptedSpawn(const ScriptedSpawn* sp)
{
    int defIndex = FindDefIndexAt(sp->lineNo, "spawn", sp->unit);
    if (sp->x >= (int)GameU32(0x1422b) || sp->z >= (int)GameU32(0x1422f))
        FailLine(sp->lineNo, "has a position outside the map", "spawn", "");
    Pos_00485a40 pos;
    WorldPosition(sp->x, sp->z, (int*)&pos);
    UnitDef* def = (UnitDef*)((unsigned char*)GameU32(GAME_DEFS) + defIndex * UNITDEF_STRIDE);
    SnapWorldPosToFootprint(def, (Vec3*)&pos);
    CreateUnit((unsigned char)sp->slot, (unsigned short)defIndex, pos, 1, 1, 0);
}

void __stdcall ExecuteCommandLine(char* commandLine, int mask);
Cell* __stdcall GetMapCell(int x, int y);
unsigned short __stdcall GetCellFeature(Cell* cell);
extern int g_nonCampaignGame;

static int ConsoleWordIsUnitType(const char* word)
{
    unsigned char* defs = (unsigned char*)GameU32(GAME_DEFS);
    unsigned count = GameU32(GAME_DEF_COUNT);
    for (unsigned i = 1; i < count; i++) {
        if (_stricmp((const char*)defs + i * UNITDEF_STRIDE + UNITDEF_NAME, word) == 0)
            return 1;
    }
    return 0;
}

static void RunScriptedConsole(const ScriptedConsole* c)
{
    if (!ConsoleWordAllowed(c->word) && !ConsoleWordIsUnitType(c->word)) {
        char detail[100];
        sprintf(detail, ", \"%.40s\" is not an allowed command or a unit type", c->word);
        FailLine(c->lineNo, "names a command that is not allowed", "console", detail);
    }
    char text[CONSOLE_TEXT + 1];
    strcpy(text, c->text);
    int mask = 1;
    if (mask & (unsigned char)(*(unsigned short*)GameAt(0x37f2f) >> 1))
        mask = 7;
    if (g_nonCampaignGame)
        mask |= 2;
    if (_stricmp(c->word, "plan") == 0 || _stricmp(c->word, "weight") == 0 || _stricmp(c->word, "limit") == 0)
        mask |= 8;
    unsigned char savedPoint[12];
    short savedCellX = *(short*)GameAt(0x2c8e);
    short savedCellZ = *(short*)GameAt(0x2c90);
    unsigned short savedFeature = *(unsigned short*)GameAt(0x2cbc);
    unsigned short debugKeysBefore = (unsigned short)(*(unsigned short*)GameAt(0x37f2f) & 2);
    memcpy(savedPoint, GameAt(0x2caa), sizeof savedPoint);
    {
        int cursor[3];
        WorldPosition(640, 260, cursor);
        memcpy(GameAt(0x2caa), cursor, sizeof cursor);
        *(short*)GameAt(0x2c8e) = (short)(cursor[0] >> 20);
        *(short*)GameAt(0x2c90) = (short)(cursor[2] >> 20);
        *(unsigned short*)GameAt(0x2cbc) = (unsigned short)GetCellFeature(GetMapCell(*(short*)GameAt(0x2c8e), *(short*)GameAt(0x2c90)));
    }
    ExecuteCommandLine(text, mask);
    memcpy(GameAt(0x2caa), savedPoint, sizeof savedPoint);
    *(short*)GameAt(0x2c8e) = savedCellX;
    *(short*)GameAt(0x2c90) = savedCellZ;
    *(unsigned short*)GameAt(0x2cbc) = savedFeature;
    if ((*(unsigned short*)GameAt(0x37f2f) & 2) != debugKeysBefore)
        PrDebugKeysEvent(debugKeysBefore == 0);
}

int __stdcall HarnessSharing()
{
    return s_testMode && s_remoteSlots != 0;
}

void __stdcall HarnessSharePacket(const void* packet, int size)
{
    if (!HarnessSharing() || s_trace == NULL)
        return;
    if (size != SHARE_PACKET_BYTES || s_sharePackets.count == SHARE_PACKET_CAPACITY) {
        s_sharePacketsLost = 1;
        return;
    }
    const unsigned char* bytes = (const unsigned char*)packet;
    SharePacket* p = &s_sharePackets.items[s_sharePackets.count++];
    p->type = bytes[0];
    memcpy(&p->subtype, bytes + 1, 4);
    memcpy(&p->from, bytes + 5, 4);
    memcpy(&p->to, bytes + 9, 4);
    memcpy(&p->amount, bytes + 13, 4);
}

static void VisitSharePackets()
{
    if (s_sharePacketsLost)
        Fail("testmode: more share packets in a tick than the record holds\n");
    if (s_dumpNow && s_dump != NULL) {
        char path[64];
        DumpPrefix("packets.count");
        fprintf(s_dump, "0x%08x\n", s_sharePackets.count);
        static const char* const kNames[] = { "type", "subtype", "from", "to", "amount" };
        for (unsigned k = 0; k < s_sharePackets.count; k++) {
            const SharePacket* r = &s_sharePackets.items[k];
            const unsigned values[] = { r->type, r->subtype, r->from, r->to, r->amount };
            for (int f = 0; f < 5; f++) {
                sprintf(path, "packets[%u].%s", k, kNames[f]);
                DumpPrefix(path);
                fprintf(s_dump, "0x%08x\n", values[f]);
            }
        }
    }
    s_sharePackets.count = 0;
}

static void SetInfoBit(unsigned char* player, unsigned bit, int on)
{
    unsigned short* flags = (unsigned short*)(*(unsigned char**)(player + 0x27) + 0x97);
    if (on)
        *flags = (unsigned short)(*flags | (1 << bit));
    else
        *flags = (unsigned short)(*flags & ~(1 << bit));
}

static void ApplyShareSettings()
{
    for (int i = 0; i < MAX_PLAYERS; i++) {
        const PlayerSpec* spec = &s_players[i];
        unsigned char* p = (unsigned char*)&g_game->players[i];
        if (spec->metalStorageLine != 0)
            *(float*)(p + 0xa8) = (float)spec->metalStorage;
        if (spec->energyStorageLine != 0)
            *(float*)(p + 0xa4) = (float)spec->energyStorage;
        if (spec->shareMetalLine != 0) {
            SetInfoBit(p, 1, 1);
            *(float*)(p + 0xe4) = (float)spec->shareMetal;
        }
        if (spec->shareEnergyLine != 0) {
            SetInfoBit(p, 2, 1);
            *(float*)(p + 0xe8) = (float)spec->shareEnergy;
        }
        if (spec->shareMappingLine != 0)
            SetInfoBit(p, 5, spec->shareMapping);
    }
}

void HarnessBeforeStep()
{
    if (!s_testMode)
        return;
    if (s_timing)
        TimingStepBegin();
    LogCompactedRanks();
    s_eventPhase = 0;
    s_ifaceOpen = 0;
    if (s_matchOver) {
        char over[100];
        sprintf(over, "testmode: a tick ran after the match ended at tick %u\n", s_endTick);
        Fail(over);
    }
    unsigned tick = GameU32(GAME_TICK);
    int i;
    if (s_gameType == 3) {
        for (i = 0; i < MAX_PLAYERS; i++)
            g_game->players[i].progress = 100;
    }
    if (tick == 1)
        ApplyShareSettings();
    if (tick == 1 && s_debugKeys)
        g_game->uiOptionFlags |= 2;
    CheckFrameInputsBeforeTick(tick);
    for (i = 0; i < s_spawnCount; i++) {
        if (s_spawns[i].tick == tick)
            IssueScriptedSpawn(&s_spawns[i]);
    }
    s_uiMute = 1;
    for (i = 0; i < s_orderCount; i++) {
        if (s_orders[i].tick == tick)
            IssueScriptedOrder(&s_orders[i]);
    }
    s_uiMute = 0;
    for (i = 0; i < s_consoleCount; i++) {
        if (s_consoles[i].tick == tick) {
            RunScriptedConsole(&s_consoles[i]);
            if (_stricmp(s_consoles[i].word, "iface") == 0)
                PrInterfaceEvent((int)GameU32(GAME_INTERFACE_TYPE));
            ConsoleMusicEvent(&s_consoles[i]);
        }
    }
    for (i = 0; i < s_inputCount; i++) {
        if (s_inputs[i].tick == tick && s_inputs[i].frame == 0)
            DeliverScriptedInput(&s_inputs[i]);
    }
}

enum { UI_SELECTION_TEXT = 32768, GAME_SCROLL_X = 0x1431f, GAME_SCROLL_Y = 0x14323, UNIT_DEF_INDEX = 0xa6, UNIT_GROUP = 0xac };
static char s_uiSelection[UI_SELECTION_TEXT];
static int s_uiScrollX = -1;
static int s_uiScrollZ = -1;
static int s_uiScrollSeen = 0;
static unsigned s_uiViewDraws = 0;

static unsigned UiUnitIndex(const void* u)
{
    return (unsigned)(((const unsigned char*)u - (const unsigned char*)GameU32(GAME_UNITS)) / UNIT_STRIDE);
}

static int UiLive()
{
    return s_testMode && s_ui != NULL && !s_uiMute;
}

static void UiLineStart(const char* what)
{
    fprintf(s_ui, "%u %s", GameU32(GAME_TICK), what);
}

static int IfaceLive()
{
    return s_testMode && s_iface != NULL && s_ifaceOpen;
}

static void IfaceStart(const char* kind, const void* unit)
{
    fprintf(s_iface, "%u %s unit ", GameU32(GAME_TICK) + 1, kind);
    if (unit != NULL)
        fprintf(s_iface, "%u", UiUnitIndex(unit));
    else
        fprintf(s_iface, "-");
}

static void IfaceBytes(const char* name, const void* bytes, int size)
{
    int i;
    fprintf(s_iface, " %s ", name);
    for (i = 0; i < size; i++)
        fprintf(s_iface, "%02x", ((const unsigned char*)bytes)[i]);
}

void __stdcall HarnessUiOrder(unsigned char kind, int remove, const void* unit, const void* target, const int* pos, int typeId, int amount)
{
}

void __stdcall HarnessUiQueue(const char* name, const void* unit, int count)
{
    char bytes[32];
    if (!IfaceLive())
        return;
    memset(bytes, 0, sizeof bytes);
    strncpy(bytes, name, sizeof bytes - 1);
    IfaceStart("ORDERS_QUEUE_BUILD", unit);
    fprintf(s_iface, " count %d", count);
    IfaceBytes("name", bytes, sizeof bytes);
    fprintf(s_iface, "\n");
}

void __stdcall HarnessUiCancel(unsigned char kind, const void* unit)
{
    if (!IfaceLive())
        return;
    IfaceStart("ORDERS_CANCEL", unit);
    fprintf(s_iface, " type %d\n", kind);
}

void __stdcall HarnessUiCommand(int build, int mode, unsigned char kind, int remove, const void* target, const int* pos, int typeId, int amount)
{
    unsigned char* first;
    unsigned char* u;
    unsigned char* end;
    int zero[3] = {0, 0, 0};
    int params[2];
    unsigned units[16];
    if (!IfaceLive())
        return;
    first = (unsigned char*)g_game->players[g_game->localPlayer].unitsBegin;
    end = (unsigned char*)g_game->players[g_game->localPlayer].unitsEnd;
    memset(units, 0, sizeof units);
    for (u = first; u != NULL && u <= end; u += UNIT_STRIDE) {
        int i = (int)((u - first) / UNIT_STRIDE);
        if (!(u[UNIT_FLAGS] & UNIT_SELECTED))
            continue;
        if (i >= 512)
            Fail("testmode: a selection has more units than a group command holds\n");
        units[i >> 5] |= 1u << (i & 31);
    }
    if (build) {
        mode = 0;
        kind = 0;
        target = NULL;
        amount = 0;
    }
    params[0] = typeId;
    params[1] = amount;
    IfaceStart(build ? "ORDERS_GROUP_BUILD" : "ORDERS_GROUP_COMMAND", first);
    fprintf(s_iface, " mode %d type %d queue %d target ", mode, mode ? 0 : kind, remove != 0);
    if (target != NULL)
        fprintf(s_iface, "%u", UiUnitIndex(target));
    else
        fprintf(s_iface, "-");
    fprintf(s_iface, " hasPos %d", pos != NULL);
    IfaceBytes("pos", pos != NULL ? pos : zero, sizeof zero);
    IfaceBytes("params", params, sizeof params);
    IfaceBytes("units", units, sizeof units);
    fprintf(s_iface, "\n");
}

void __stdcall HarnessUiSquads(int group)
{
    unsigned char* u;
    unsigned char* end;
    if (!IfaceLive())
        return;
    u = (unsigned char*)g_game->players[g_game->localPlayer].unitsBegin;
    end = (unsigned char*)g_game->players[g_game->localPlayer].unitsEnd;
    for (; u != NULL && u <= end; u += UNIT_STRIDE) {
        int squad;
        if (*(unsigned short*)(u + UNIT_DEF_INDEX) == 0)
            continue;
        if (u[UNIT_FLAGS] & UNIT_SELECTED)
            squad = group;
        else if (*(int*)(u + UNIT_GROUP) == group)
            squad = 0;
        else
            continue;
        IfaceStart("AI_SET_SQUAD", u);
        fprintf(s_iface, " squad %d\n", squad);
    }
}

void __stdcall HarnessUiSetStore(int player, int resource, int add, float amount)
{
    if (!IfaceLive())
        return;
    IfaceStart("PLAYERS_SET_STORE", NULL);
    fprintf(s_iface, " player %d resource %d add %d amount %d\n", player, resource, add, *(int*)&amount);
}

void __stdcall HarnessUiTransfer(int from, int to, int resource, float amount, int announce)
{
    if (!IfaceLive())
        return;
    IfaceStart("PLAYERS_TRANSFER", NULL);
    fprintf(s_iface, " from %d to %d resource %d amount %d announce %d\n", from, to, resource, *(int*)&amount, announce);
}

void __stdcall HarnessUiGiveUnit(const void* unit, int player)
{
    unsigned char zero[12];
    if (!IfaceLive())
        return;
    memset(zero, 0, sizeof zero);
    IfaceStart("PLAYERS_GIVE_UNIT", unit);
    fprintf(s_iface, " player %d record.present 0 record.hitPoints 0 record.buildPercent 0", player);
    IfaceBytes("record.angles", zero, sizeof zero);
    IfaceBytes("record.stockpiles", zero, sizeof zero);
    fprintf(s_iface, "\n");
}

void __stdcall HarnessUiShareMap(int from, int to)
{
    if (!IfaceLive())
        return;
    fprintf(s_iface, "%u LOS_RADAR_SHARE_MAP from %d to %d\n", GameU32(GAME_TICK) + 1, from, to);
}

void __stdcall HarnessUiForgetAttacker(const void* unit)
{
    if (!IfaceLive())
        return;
    IfaceStart("UNITS_FORGET_ATTACKER", unit);
    fprintf(s_iface, "\n");
}

void __stdcall HarnessUiLeaveGame()
{
    if (!IfaceLive())
        return;
    IfaceStart("PLAYERS_LEAVE_GAME", NULL);
    fprintf(s_iface, "\n");
}

void __stdcall HarnessUiSetWatching(int player, int watching)
{
    if (!IfaceLive())
        return;
    IfaceStart("PLAYERS_SET_WATCHING", NULL);
    fprintf(s_iface, " player %d watching %d\n", player, watching);
}

static void UiListUnits(int group, int selectedOnly)
{
    unsigned char* u = (unsigned char*)g_game->players[g_game->localPlayer].unitsBegin;
    unsigned char* end = (unsigned char*)g_game->players[g_game->localPlayer].unitsEnd;
    int any = 0;
    for (; u != NULL && u <= end; u += UNIT_STRIDE) {
        if (*(unsigned short*)(u + UNIT_DEF_INDEX) == 0)
            continue;
        if (selectedOnly ? !(u[UNIT_FLAGS] & UNIT_SELECTED) : *(int*)(u + UNIT_GROUP) != group)
            continue;
        fprintf(s_ui, "%s%u", any ? "," : " ", UiUnitIndex(u));
        any = 1;
    }
    if (!any)
        fprintf(s_ui, " -");
    fprintf(s_ui, "\n");
}

void __stdcall HarnessUiGroup(const char* what, int group)
{
    if (!UiLive())
        return;
    UiLineStart(what);
    fprintf(s_ui, " %d", group);
    UiListUnits(group, 0);
}

void __stdcall HarnessUiSpeed(int speed)
{
    if (!UiLive())
        return;
    UiLineStart("speed");
    fprintf(s_ui, " %d\n", speed);
}

static void UiLogInput(const ScriptedInput* in)
{
    if (s_ui == NULL)
        return;
    UiLineStart("input");
    switch (in->type) {
    case WM_KEYDOWN:
    case WM_KEYUP:
        fprintf(s_ui, " key %s %u\n", in->type == WM_KEYDOWN ? "down" : "up", in->a);
        break;
    case WM_CHAR:
        fprintf(s_ui, " char %u\n", in->a);
        break;
    case WM_MOUSEMOVE:
        fprintf(s_ui, " mouse move %d %d\n", in->x, in->y);
        break;
    default: {
        int left = in->type == WM_LBUTTONDOWN || in->type == WM_LBUTTONUP;
        int down = in->type == WM_LBUTTONDOWN || in->type == WM_RBUTTONDOWN;
        fprintf(s_ui, " mouse %s %s %d %d\n", left ? "left" : "right", down ? "down" : "up", in->x, in->y);
        break;
    }
    }
}

static void UiEndOfTick()
{
    static char selection[UI_SELECTION_TEXT];
    size_t length = 0;
    unsigned char* u;
    unsigned char* end;
    if (s_ui == NULL)
        return;
    if ((!s_uiScrollSeen || g_game->scrollX != s_uiScrollX || g_game->scrollY != s_uiScrollZ)) {
        s_uiScrollSeen = 1;
        s_uiScrollX = g_game->scrollX;
        s_uiScrollZ = g_game->scrollY;
        UiLineStart("scroll");
        fprintf(s_ui, " %d %d\n", s_uiScrollX, s_uiScrollZ);
    }
    if (s_viewDraws != s_uiViewDraws) {
        s_uiViewDraws = s_viewDraws;
        UiLineStart("view");
        fprintf(s_ui, " %u\n", s_uiViewDraws);
    }
    selection[0] = '\0';
    u = (unsigned char*)g_game->players[g_game->localPlayer].unitsBegin;
    end = (unsigned char*)g_game->players[g_game->localPlayer].unitsEnd;
    for (; u != NULL && u <= end; u += UNIT_STRIDE) {
        if (*(unsigned short*)(u + UNIT_DEF_INDEX) == 0 || !(u[UNIT_FLAGS] & UNIT_SELECTED))
            continue;
        if (length + 16 >= UI_SELECTION_TEXT)
            Fail("testmode: the selection is too long for ui.txt\n");
        length += sprintf(selection + length, "%s%u", length != 0 ? "," : "", UiUnitIndex(u));
    }
    if (length == 0)
        strcpy(selection, "-");
    if (strcmp(selection, s_uiSelection) != 0) {
        strcpy(s_uiSelection, selection);
        UiLineStart("select");
        fprintf(s_ui, " %s\n", selection);
    }
}

struct EventLogKind {
    const char* name;
    unsigned int args;
};

static const EventLogKind g_eventLogKinds[36] = {
    { NULL, 0 },
    { "unit_speech", 3 },
    { "sound", 2 },
    { "nano_particles", 10 },
    { "reverse_nano_particles", 10 },
    { "teleport_particles", 8 },
    { "thrust_particles", 9 },
    { "wake_particles", 8 },
    { "bubbles", 8 },
    { "weapon_smoke", 4 },
    { "timed_sub_particles", 4 },
    { "screen_shake", 3 },
    { "cd_activity", 3 },
    { "forces_destroyed", 1 },
    { "score_flash", 2 },
    { "selection_orders_dirty", 1 },
    { "build_menu_update", 1 },
    { "deselect_if_ineligible", 1 },
    { "gui_changed_if_screen", 1 },
    { "focus_commander", 1 },
    { "pop_to_game_layout", 1 },
    { "player_took_lead", 2 },
    { "player_left", 1 },
    { "build_queue_sound", 2 },
    { NULL, 0 },
    { "watch_prompt", 1 },
    { "watch_mode_notice", 1 },
    { "smoke", 6 },
    { "white_smoke", 4 },
    { "black_smoke", 4 },
    { "sound_at", 5 },
    { "sound_at_name", 5 },
    { "remove_unit_speech", 1 },
    { "message", 2 },
    { "radar_units", 0 },
    { "radar_mapped", 0 },
};

static const char* const s_speechTexts[44] = {
    NULL,
    "Attacking",
    "Building",
    "Building complete",
    "Capture failed",
    "Capturing",
    "Construction stopped",
    "Construction terminated",
    "Construction terminated by hostile action",
    "Guarding",
    "I can't get there",
    "I can't reach the construction site",
    "Landing",
    "Landing aborted",
    "Landing aborted: all pads are occupied",
    "Landing aborted: no pads available",
    "Landing failed",
    "Loading",
    "Loading unit",
    "Patrolling",
    "Preparing for transport",
    "Reclaiming",
    "Reclamation failed",
    "Repair aborted.",
    "Repairing",
    "Repair mission failed",
    "Repairs unsuccessful.",
    "Ressurection failed",
    "Resurrection complete",
    "Resurrection failed",
    "Starting construction",
    "Target area was blocked",
    "That unit cannot be captured",
    "That unit cannot be reclaimed",
    "That unit is a cloud of vapor and cannot be captured",
    "Transport mission failed",
    "Unable to create any more units",
    "Unable to unload unit",
    "Unit is too heavy to transport",
    "Unit is too large to transport",
    "Unit repaired",
    "Unloading",
    "Unloading process is proceeding non-optimally",
    "Waiting for target area to clear",
};

static const char* const s_eventPhaseNames[9] = { "net", "units", "projectiles", "explosions", "players", "features",
                                                  "wind", "meteors", "sharing" };
static unsigned char s_eventBuffer[0x200000];

void __stdcall HarnessRecordPhase(int phase)
{
    if (s_testMode)
        s_eventPhase = phase;
}

void __stdcall HarnessEventSuppress(int on)
{
    if (s_testMode)
        s_eventSuppress += on != 0 ? 1 : -1;
}

static int EventOpen()
{
    return s_testMode && s_events != NULL && s_eventSuppress == 0;
}

static void ViewCaptureEvent(unsigned kind, unsigned flags, const unsigned* args, unsigned count);
static void ViewCaptureRadar(int kind, const unsigned char* bytes, int size);
static void ViewRecordLoadRadar(int kind, const unsigned char* bytes, int size);

static void EventHead(int kind, unsigned flags)
{
    const char* phase = s_eventPhase >= 0 ? s_eventPhaseNames[s_eventPhase] : (g_game->ticks == 0 ? "load" : "outside");
    if (kind < 1 || kind > 35 || g_eventLogKinds[kind].name == NULL)
        Fail("testmode: an event of an unknown kind\n");
    fprintf(s_events, "%u %s %s 0x%x", (unsigned int)g_game->ticks, phase, g_eventLogKinds[kind].name, flags & 0x7fff);
}

static void EventCount(int kind, int count)
{
    if ((unsigned int)count != g_eventLogKinds[kind].args)
        Fail("testmode: an event with the wrong number of arguments\n");
}

void __cdecl HarnessEventWords(int kind, unsigned flags, int count, ...)
{
    if (!EventOpen())
        return;
    va_list list;
    int i;
    EventHead(kind, flags);
    EventCount(kind, count);
    unsigned args[VIEW_REPORT_EVENT_ARGS];
    va_start(list, count);
    for (i = 0; i < count; i++) {
        unsigned value = va_arg(list, unsigned int);
        if (i < VIEW_REPORT_EVENT_ARGS)
            args[i] = value;
        fprintf(s_events, " %u", value);
    }
    va_end(list);
    fprintf(s_events, "\n");
    ViewCaptureEvent(kind, flags, args, count);
}

void __cdecl HarnessEventPtrs(int kind, const int* a, int na, const int* b, int nb, int ntail, ...)
{
    if (!EventOpen())
        return;
    va_list list;
    int i;
    EventHead(kind, 0);
    EventCount(kind, na + nb + ntail);
    unsigned args[VIEW_REPORT_EVENT_ARGS];
    unsigned n = 0;
    for (i = 0; i < na; i++) {
        if (n < VIEW_REPORT_EVENT_ARGS)
            args[n] = (unsigned int)a[i];
        n++;
        fprintf(s_events, " %u", (unsigned int)a[i]);
    }
    for (i = 0; i < nb; i++) {
        if (n < VIEW_REPORT_EVENT_ARGS)
            args[n] = (unsigned int)b[i];
        n++;
        fprintf(s_events, " %u", (unsigned int)b[i]);
    }
    va_start(list, ntail);
    for (i = 0; i < ntail; i++) {
        unsigned value = va_arg(list, unsigned int);
        if (n < VIEW_REPORT_EVENT_ARGS)
            args[n] = value;
        n++;
        fprintf(s_events, " %u", value);
    }
    va_end(list);
    fprintf(s_events, "\n");
    ViewCaptureEvent(kind, 0, args, n);
}

void __stdcall HarnessEventUnit(int kind, const void* unit)
{
    if (!EventOpen())
        return;
    EventHead(kind, 0);
    unsigned id = (unsigned int)*(const unsigned short*)((const char*)unit + 0xa8);
    fprintf(s_events, " %u\n", id);
    ViewCaptureEvent(kind, 0, &id, 1);
}

void __stdcall HarnessEventSpeech(const void* unit, int slot, const char* text, unsigned flags)
{
    if (!EventOpen())
        return;
    unsigned int unitFlags = *(const unsigned int*)((const char*)unit + 0x110);
    if (!(unitFlags & 0x10000000) || (unitFlags & 0x4000))
        return;
    unsigned int number = 0;
    if (text != NULL) {
        number = 0xffffffff;
        for (int i = 1; i < 44; i++) {
            if (strcmp(text, s_speechTexts[i]) == 0) {
                number = i;
                break;
            }
        }
    }
    EventHead(HEV_UNIT_SPEECH, flags);
    unsigned args[3];
    args[0] = (unsigned int)*(const unsigned short*)((const char*)unit + 0xa8);
    args[1] = (unsigned int)slot;
    args[2] = number;
    fprintf(s_events, " %u %u %u\n", args[0], args[1], args[2]);
    ViewCaptureEvent(HEV_UNIT_SPEECH, flags, args, 3);
}

Cell* __stdcall GetMapCell(int x, int y);

static unsigned int HeardMask(const int* at)
{
    if (GetMapCell(at[0] / (1 << 20), at[2] / (1 << 20)) == NULL)
        return 0;
    int tx = (short)(at[0] >> 16) >> 5;
    int ty = ((short)(at[2] >> 16) - ((short)(at[1] >> 16) >> 1)) >> 5;
    unsigned int mask = 0;
    for (int p = 0; p < 10; p++) {
        Player* player = &g_game->players[p];
        if (tx >= (unsigned int)player->explored.size.width || ty >= (unsigned int)player->explored.size.height)
            continue;
        int cell = (int)player->explored.size.width * ty + tx;
        int heard = (g_game->mapFlags & 2) == 2 ? player->explored.data[cell] != 0 : (g_game->visibilityMask[cell] & (1 << p)) != 0;
        if (heard)
            mask |= 1u << p;
    }
    return mask;
}

void __stdcall HarnessEventSoundAt(int kind, int sound, const int* pos)
{
    if (!EventOpen())
        return;
    EventHead(kind, 0);
    unsigned args[5];
    args[0] = (unsigned int)sound;
    args[1] = (unsigned int)pos[0];
    args[2] = (unsigned int)pos[1];
    args[3] = (unsigned int)pos[2];
    args[4] = HeardMask(pos);
    fprintf(s_events, " %u %u %u %u %u\n", args[0], args[1], args[2], args[3], args[4]);
    ViewCaptureEvent(kind, 0, args, 5);
}

unsigned char* __stdcall HarnessEventBuffer(void)
{
    return EventOpen() ? s_eventBuffer : NULL;
}

void __stdcall HarnessEventRadar(int kind, const unsigned char* bytes, int size)
{
    static const char digits[] = "0123456789abcdef";
    int i;
    if (s_loadRadarOnly) {
        ViewRecordLoadRadar(kind, bytes, size);
        return;
    }
    if (!EventOpen())
        return;
    ViewCaptureRadar(kind, bytes, size);
    EventHead(kind, 0);
    fputc(' ', s_events);
    for (i = 0; i < size; i++) {
        fputc(digits[bytes[i] >> 4], s_events);
        fputc(digits[bytes[i] & 15], s_events);
    }
    fputc('\n', s_events);
}


extern Sound* g_cdPlayer;
extern int g_cdFadeTimer;
static int s_musicCategory = 0;
enum { SOUND_PLAYBACK_ORDER = 0x1fc };

static int MusicCategoryFade(const char* category)
{
    int mode = atoi(category);
    int old = s_musicCategory;
    s_musicCategory = mode;
    int order = *(int*)((char*)g_cdPlayer + SOUND_PLAYBACK_ORDER);
    return (order == 4 || mode == 2 || mode == 3) && old != 4 && g_cdFadeTimer < 0;
}

void __stdcall HarnessSoundEvent(const char* kind, int index, const char* file, const int* volume, const int* position)
{
    if (!s_testMode || s_sound == NULL)
        return;
    int fade;
    if (volume == NULL && file != NULL && strcmp(kind, "music_category") == 0) {
        fade = MusicCategoryFade(file);
        volume = &fade;
    }
    char text[33];
    const char* name = NULL;
    if (file != NULL) {
        name = file;
    } else if (index >= 0 && index < g_game->soundCount && index < 256) {
        const char(*names)[32] = (const char(*)[32])&g_game->soundNames[0][0];
        const char(*files)[32] = (const char(*)[32])&g_game->soundFiles[0][0];
        const char* source = names[index][0] != '\0' ? names[index] : files[index];
        memcpy(text, source, 32);
        text[32] = '\0';
        name = text;
    }
    if (name != NULL) {
        const char* base = name;
        const char* p;
        for (p = name; *p != '\0'; p++) {
            if (*p == '\\' || *p == '/')
                base = p + 1;
        }
        name = base;
    }
    if (name == NULL || name[0] == '\0')
        name = "-";
    char line[512];
    int n = sprintf(line, "%u %s %s ", GameU32(GAME_TICK), kind, name);
    if (volume != NULL)
        n += sprintf(line + n, "%d ", *volume);
    else
        n += sprintf(line + n, "- ");
    if (position != NULL)
        sprintf(line + n, "%d %d %d\n", position[0], position[1], position[2]);
    else
        sprintf(line + n, "- - -\n");
    fputs(line, s_sound);
    PrSound(line);
}

static const char* const s_musicKinds[] = {"music_stop", "music_pause", "music_resume", "music_volume"};

void __stdcall HarnessMusicRequest(int kind, int value)
{
    char name[16];
    if (kind == 3) {
        sprintf(name, "%d", value);
        HarnessSoundEvent(s_musicKinds[kind], -1, name, NULL, NULL);
    } else {
        HarnessSoundEvent(s_musicKinds[kind], -1, NULL, NULL, NULL);
    }
}

void __stdcall HarnessFrameDrawn(const unsigned char* pixels, int pitch, int width, int height, const PALETTEENTRY* entries)
{
    if (s_testMode && s_timing)
        TimingFrame(GameU32(GAME_TICK));
    if (!s_testMode || s_frameNext >= s_frameCount)
        return;
    unsigned tick = GameU32(GAME_TICK);
    unsigned wanted = s_frameTicks[s_frameNext];
    if (tick < wanted)
        return;
    char msg[100];
    if (tick > wanted) {
        sprintf(msg, "testmode: tick %u is not the last tick of a frame\n", wanted);
        Fail(msg);
        return;
    }
    s_frameNext++;
    char directory[] = "frames";
    char path[32];
    MakeDirectoryPath(directory);
    sprintf(path, "frames\\%u.bin", tick);
    FILE* f = fopen(path, "wb");
    if (f == NULL) {
        sprintf(msg, "testmode: cannot write %s\n", path);
        Fail(msg);
        return;
    }
    unsigned char header[16] = { 'B', 'T', 'F', 'R', 1, 0, (unsigned char)width, (unsigned char)(width >> 8),
        (unsigned char)height, (unsigned char)(height >> 8), 0, 0, (unsigned char)tick, (unsigned char)(tick >> 8),
        (unsigned char)(tick >> 16), (unsigned char)(tick >> 24) };
    unsigned char palette[256 * 4];
    for (int i = 0; i < 256; i++) {
        palette[i * 4] = entries[i].peRed;
        palette[i * 4 + 1] = entries[i].peGreen;
        palette[i * 4 + 2] = entries[i].peBlue;
        palette[i * 4 + 3] = 0;
    }
    int ok = fwrite(header, sizeof header, 1, f) == 1 && fwrite(palette, sizeof palette, 1, f) == 1;
    for (int y = 0; ok && y < height; y++)
        ok = fwrite(pixels + y * pitch, 1, width, f) == (size_t)width;
    if (fclose(f) != 0 || !ok) {
        sprintf(msg, "testmode: cannot write %s\n", path);
        Fail(msg);
    }
}

const char* HarnessMapName()
{
    return s_map;
}

int HarnessScreenWidth()
{
    return s_screenWidth;
}

int HarnessScreenHeight()
{
    return s_screenHeight;
}

void HarnessCursorPosition(int* x, int* y)
{
    POINT pt;
    pt.x = 0;
    pt.y = 0;
    HarnessGetCursorPos(&pt);
    *x = pt.x;
    *y = pt.y;
}

int GetTickRate();

unsigned int __stdcall HarnessMenuTicks(unsigned int live)
{
    if (!s_testMode)
        return live;
    return s_frameClockMs * GetTickRate() / 1000;
}

unsigned int __stdcall HarnessPanelMilliseconds(unsigned int live)
{
    if (!s_testMode)
        return live;
    return s_frameClockMs;
}

unsigned int __stdcall HarnessEndGameTicks(unsigned int live)
{
    if (!s_testMode || !s_matchOver)
        return live;
    return HarnessMenuTicks(live);
}

unsigned int HarnessFrameClockElapsedMs()
{
    unsigned elapsed = s_frameClockMs - s_frameClockRead;
    s_frameClockRead = s_frameClockMs;
    return elapsed;
}

static void DisplayFrame(const unsigned char* palette, const DlPicture* cursor, int cursorX, int cursorY);

void HarnessDisplayFrame(const unsigned char* palette, const DlPicture* cursor, int cursorX, int cursorY)
{
    char msg[100];
    if (!s_testMode)
        return;
    DisplayFrame(palette, cursor, cursorX, cursorY);
    if (!s_matchOver)
        return;
    s_framesAfterEnd++;
    if (s_framesAfterEnd == 1)
        DlSetMatch(0);
    if (s_framesAfterEnd < s_afterEnd)
        return;
    sprintf(msg, "testmode: game over at tick %u, %u frames after it\n", s_endTick, s_framesAfterEnd);
    FinishRun(1, msg);
}

static void DisplayFrame(const unsigned char* palette, const DlPicture* cursor, int cursorX, int cursorY)
{
    s_frameClockMs += kFrameClockStepMs;
    unsigned tick = GameU32(GAME_TICK);
    if (DlIsOn() != 0) {
        static int interfaceStamped = 0;
        if (!interfaceStamped) {
            interfaceStamped = 1;
            PrSetInterfaceType((int)GameU32(GAME_INTERFACE_TYPE));
            PrSetDebugKeys(s_debugKeys || (*(unsigned short*)GameAt(0x37f2f) & 2) != 0);
        }
        PrFrame(s_displayFrames + 1, tick, s_displaySteps);
        if (PrRecording() && PrHasView())
            ViewScanPoses((int)tick, 0);
    }
    HarnessFrameEnd(tick);
    if (DlIsOn() == 0)
        return;
    int list = s_displayAll;
    for (unsigned i = 0; i < s_frameCount; i++) {
        if (s_frameTicks[i] >= tick)
            list = 1;
    }
    if (s_displayTickLine != 0) {
        if (tick == s_displayTick) {
            list = 1;
            s_displayTickDone = 1;
        } else if (tick > s_displayTick && !s_displayTickDone) {
            char msg[100];
            sprintf(msg, "testmode: tick %u is not the last tick of a frame\n", s_displayTick);
            Fail(msg);
            return;
        }
    }
    s_displayFrames++;
    DlFrameEnd(s_displayFrames, tick, s_displaySteps, palette, list, cursor, cursorX, cursorY);
    PrScopes(s_displayFrames, tick);
    s_displaySteps = 0;
}

void HarnessPhase(int phase)
{
    if (!s_testMode || s_trace == NULL)
        return;
    s_eventPhase = phase + 1;
    unsigned tick = GameU32(GAME_TICK);
#ifdef BX_ROUTE
    unsigned holdrand = bx_game_holdrand();
#else
    unsigned holdrand = *(unsigned*)((char*)_getptd() + 0x14);
#endif
    unsigned parkMiller = g_randomSeed;

    s_traceTick = tick;
    s_tracePhase = s_phaseNames[phase];
    s_dumpNow = s_dumpEnabled && tick == s_dumpTick;
    s_hashLo = 0x84222325;
    s_hashHi = 0xcbf29ce4;

    VisitU32("gameTick", tick);
    VisitU32("rng.parkMiller", parkMiller);
    VisitU32("rng.crtHoldrand", holdrand);
    VisitUnits();
    VisitProjectiles();
    VisitPlayers();
    VisitFeatures();
    VisitWind();
    VisitMeteors();

    fprintf(s_trace, "%u %s %08x%08x\n", tick, s_phaseNames[phase], s_hashHi, s_hashLo);
    if (phase == 7 || s_dumpNow) {
        s_hashLo = 0x84222325;
        s_hashHi = 0xcbf29ce4;
        VisitWorld();
        if (phase == 7)
            fprintf(s_trace, "%u %s %08x%08x\n", tick, s_phaseNames[8], s_hashHi, s_hashLo);
    }
    if (phase == 7) {
        s_pathResultCount = 0;
        fflush(s_trace);
        if (s_sound != NULL)
            fflush(s_sound);
        if (s_events != NULL)
            fflush(s_events);
        if (s_ui != NULL)
            fflush(s_ui);
        DlFlush();
        if (s_dumpNow)
            fflush(s_dump);
    }
}

static int s_passAdvanced = -1;

void HarnessTickInsidePass()
{
    if (!s_testMode)
        return;
    HarnessEndOfTick();
    unsigned slot = *GameAt(GAME_PLAYER_INDEX);
    unsigned* displayTimer = (unsigned*)(PlayerAt(slot) + 0xf8);
    if (*displayTimer < GameU32(GAME_TICK)) {
        *displayTimer += 0x1e;
        s_passAdvanced = (int)slot;
    }
}

void HarnessEndOfPass()
{
    if (s_passAdvanced < 0)
        return;
    unsigned slot = *GameAt(GAME_PLAYER_INDEX);
    if (s_passAdvanced == (int)slot) {
        unsigned* displayTimer = (unsigned*)(PlayerAt(slot) + 0xf8);
        if (*displayTimer >= GameU32(GAME_TICK))
            *displayTimer -= 0x1e;
    }
    s_passAdvanced = -1;
}

static void WriteTickRow()
{
    unsigned tick = GameU32(GAME_TICK);
#ifdef BX_ROUTE
    unsigned holdrand = bx_game_holdrand();
#else
    unsigned holdrand = *(unsigned*)((char*)_getptd() + 0x14);
#endif
    unsigned parkMiller = g_randomSeed;
    unsigned* displayTimer = (unsigned*)(PlayerAt(*GameAt(GAME_PLAYER_INDEX)) + 0xf8);
    unsigned heldDisplayTimer = *displayTimer;
    if (*displayTimer < tick)
        *displayTimer += 0x1e;

    s_traceTick = tick;
    s_tracePhase = "tick";
    s_dumpNow = s_dumpEnabled && tick == s_dumpTick;
    s_hashLo = 0x84222325;
    s_hashHi = 0xcbf29ce4;

    VisitU32("gameTick", tick);
    VisitU32("rng.parkMiller", parkMiller);
    VisitU32("rng.crtHoldrand", holdrand);
    VisitUnits();
    VisitProjectiles();
    VisitPlayers();
    VisitFeatures();
    VisitWind();
    VisitMeteors();
    VisitWorld();

    *displayTimer = heldDisplayTimer;
    fprintf(s_trace, "%u tick %08x%08x\n", tick, s_hashHi, s_hashLo);
    fflush(s_trace);
    if (s_dumpNow)
        fflush(s_dump);
}

static ViewWeaponsReport s_viewReport;
static ViewRawEvent s_viewEvents[16384];
static unsigned char s_viewEventLoad[16384];
static unsigned s_viewEventTick[16384];
static unsigned s_viewEventCount;
static unsigned char* s_viewRadar;
static unsigned s_viewRadarUsed;
static unsigned s_viewRadarCapacity;
static PlayerView s_view;
static unsigned char s_viewBytes[sizeof(PlayerView)];

const unsigned char* ViewHostGame(void)
{
    return (const unsigned char*)g_game;
}

const unsigned char* ViewHostRef(unsigned stored)
{
    return (const unsigned char*)stored;
}

void ViewHostUnitAccount(const unsigned char* unit, float out[4])
{
    const float* account = (const float*)(unit + 0xbc);
    out[0] = account[10];
    out[1] = account[11];
    out[2] = account[4];
    out[3] = account[5];
}

int ViewHostOrderDrawMask(unsigned kind)
{
    return (int)ReadU32At((unsigned)g_missionOrderTableBegin + kind * ORDER_TABLE_STRIDE, 0xc);
}

const ViewWeaponsReport* ViewHostWeaponsReport(void)
{
    unsigned char* projectiles = (unsigned char*)GameU32(GAME_PROJECTILES);
    unsigned projectileCount = GameU32(GAME_PROJECTILE_COUNT);
    unsigned debrisCount = GameU32(GAME_DEBRIS_COUNT);
    unsigned char* pieces = GameAt(GAME_PIECES);
    unsigned i;
    memset(&s_viewReport, 0, sizeof s_viewReport);
    for (i = 0; i < EXPLODED_SLOTS; i++) {
        unsigned char* block = g_explodedPieces[i];
        ViewReportExploded* e = &s_viewReport.exploded[i];
        if (block == NULL)
            continue;
        e->used = 1;
        e->unit = *(unsigned*)block;
        e->index = *(int*)(block + 4);
        e->desc = *(unsigned*)(block + 0x30);
        e->flags = *(unsigned*)(block + 40) & 0x3f;
        e->angle10 = *(short*)(block + 0x30 + 16);
        e->angle12 = *(short*)(block + 0x30 + 18);
        e->angle14 = *(short*)(block + 0x30 + 20);
        e->x = *(int*)(block + 0x30 + 22);
        e->y = *(int*)(block + 0x30 + 26);
        e->z = *(int*)(block + 0x30 + 30);
        e->unitDef = s_explodedDef[i];
    }
    if (debrisCount > PIECE_COUNT)
        debrisCount = PIECE_COUNT;
    for (i = 0; i < debrisCount; i++) {
        const unsigned char* e = GameAt(GAME_DEBRIS) + i * DEBRIS_STRIDE;
        ViewReportDebris* d = &s_viewReport.debris[i];
        unsigned obj = *(const unsigned*)e;
        d->used = 1;
        d->obj = obj;
        d->frame = *(const unsigned short*)(e + 4);
        d->spriteSource = *(const unsigned*)(e + 12);
        d->shadowFrame = *(const unsigned short*)(e + 16);
        d->shadowSource = *(const unsigned*)(e + 24);
        d->x = *(const int*)(e + 28);
        d->y = *(const int*)(e + 32);
        d->z = *(const int*)(e + 36);
        d->angleX = *(const short*)(e + 76);
        d->angleY = *(const short*)(e + 78);
        d->angleZ = *(const short*)(e + 80);
        if (obj >= (unsigned)pieces && (obj - (unsigned)pieces) % PIECE_STRIDE == 0
            && (obj - (unsigned)pieces) / PIECE_STRIDE < PIECE_COUNT) {
            unsigned index = (obj - (unsigned)pieces) / PIECE_STRIDE;
            ViewReportPiece* r = &s_viewReport.pieces[index];
            const unsigned char* faces = GameAt(GAME_FACES) + index * VIEW_REPORT_PIECE_FACES * 0x20;
            unsigned k;
            r->used = 1;
            r->vertexCount = *(const int*)(obj + 4);
            r->faceCount = *(const int*)(obj + 8);
            r->firstFace = *(const int*)(obj + 12);
            memcpy(r->vertices, GameAt(GAME_VERTICES) + index * sizeof r->vertices, sizeof r->vertices);
            for (k = 0; k < VIEW_REPORT_PIECE_FACES; k++) {
                const unsigned char* f = faces + k * 0x20;
                r->faces[k].color = *(const int*)f;
                r->faces[k].count = *(const int*)(f + 4);
                r->faces[k].indices = *(const unsigned*)(f + 0xc);
                r->faces[k].pic = *(const unsigned*)(f + 0x10);
                r->faces[k].src = *(const unsigned*)(f + 0x18);
                r->faces[k].flags = *(const unsigned*)(f + 0x1c);
            }
        }
    }
    for (i = 0; projectiles != NULL && i < projectileCount && i < VIEW_REPORT_PROJECTILES; i++) {
        const unsigned char* p = projectiles + i * PROJECTILE_STRIDE;
        ViewReportProjectile* r = &s_viewReport.projectiles[i];
        if (*(const unsigned short*)(p + 0x69) & 2)
            continue;
        s_viewReport.projectileUsed[i] = 1;
        r->startX = *(const int*)(p + 0x10);
        r->startY = *(const int*)(p + 0x14);
        r->startZ = *(const int*)(p + 0x18);
        r->bank = *(const short*)(p + 0x34);
        r->heading = *(const short*)(p + 0x36);
        r->pitch = *(const short*)(p + 0x38);
        r->spawnTick = *(const unsigned*)(p + 0x42);
        r->time = *(const unsigned*)(p + 0x46);
        r->radius = *(const short*)(p + 0x5e);
        r->active = *(const short*)(p + 0x60);
        r->propellerSpin = *(const short*)(p + 0x64);
    }
    return &s_viewReport;
}

unsigned ViewHostTakeEvents(const ViewRawEvent** events)
{
    unsigned n = s_viewEventCount;
    s_viewEventCount = 0;
    *events = s_viewEvents;
    return n;
}

void ViewHostFail(const char* message)
{
    Fail(message);
}

void ViewHostPose(int tick, unsigned unit, int bank, int heading, int pitch, int dropped)
{
    PrPose(tick, unit, bank, heading, pitch, dropped);
}

static void RecordFrameEvent(const ViewRawEvent* e, int tick, const unsigned char* radar)
{
    unsigned a;
    ViewMessage m;
    memset(&m, 0, sizeof m);
    m.kind = e->kind;
    m.flags = e->flags;
    if (e->kind == HEV_RADAR_UNITS || e->kind == HEV_RADAR_MAPPED) {
        m.args[0] = PrRadar(tick, e->kind, radar, e->args[1]);
        PrEvent(tick, &m);
        return;
    }
    for (a = 0; a < 6; a++)
        m.args[a] = e->args[a];
    PrEvent(tick, &m);
    if (e->count > 6) {
        m.flags = 0x8000;
        for (a = 0; a < 6; a++)
            m.args[a] = e->args[6 + a];
        PrEvent(tick, &m);
    }
}

static void ViewCaptureEvent(unsigned kind, unsigned flags, const unsigned* args, unsigned count)
{
    if (!PrRecording() && !ViewIsMessageKind(kind))
        return;
    if (s_viewEventCount >= sizeof s_viewEvents / sizeof s_viewEvents[0] || count > VIEW_REPORT_EVENT_ARGS) {
        Fail("testmode: more sim events than the view's event buffer holds\n");
        return;
    }
    if (s_matchOver) {
        ViewRawEvent after;
        memset(&after, 0, sizeof after);
        after.kind = (unsigned short)kind;
        after.flags = (unsigned short)(flags & 0x7fff);
        after.count = count;
        for (unsigned a = 0; a < count; a++)
            after.args[a] = args[a];
        if (PrRecording() && ViewLoadEventReaches(&after))
            RecordFrameEvent(&after, g_game->ticks, NULL);
        return;
    }
    s_viewEventLoad[s_viewEventCount] = (unsigned char)(g_game->ticks == 0);
    s_viewEventTick[s_viewEventCount] = (unsigned)g_game->ticks;
    ViewRawEvent* e = &s_viewEvents[s_viewEventCount++];
    memset(e, 0, sizeof *e);
    e->kind = (unsigned short)kind;
    e->flags = (unsigned short)(flags & 0x7fff);
    e->count = count;
    for (unsigned i = 0; i < count; i++)
        e->args[i] = args[i];
    if (g_game->ticks == 0 && PrRecording() && ViewLoadEventReaches(e))
        RecordFrameEvent(e, 0, NULL);
}

static void ViewRecordLoadRadar(int kind, const unsigned char* bytes, int size)
{
    if (!PrRecording() || size < 0)
        return;
    ViewRawEvent load;
    memset(&load, 0, sizeof load);
    load.kind = (unsigned short)kind;
    load.count = 1;
    load.args[1] = (unsigned)size;
    RecordFrameEvent(&load, 0, bytes);
}

static void ViewCaptureRadar(int kind, const unsigned char* bytes, int size)
{
    if (!PrRecording() || size < 0)
        return;
    if (g_game->ticks == 0 || s_matchOver) {
        ViewRawEvent load;
        memset(&load, 0, sizeof load);
        load.kind = (unsigned short)kind;
        load.count = 1;
        load.args[1] = (unsigned)size;
        RecordFrameEvent(&load, g_game->ticks, bytes);
        return;
    }
    if (s_viewEventCount >= sizeof s_viewEvents / sizeof s_viewEvents[0]) {
        Fail("testmode: more sim events than the view's event buffer holds\n");
        return;
    }
    if (s_viewRadarUsed + (unsigned)size > s_viewRadarCapacity) {
        unsigned next = s_viewRadarCapacity != 0 ? s_viewRadarCapacity : 1u << 16;
        while (next < s_viewRadarUsed + (unsigned)size)
            next *= 2;
        unsigned char* grown = (unsigned char*)realloc(s_viewRadar, next);
        if (grown == NULL) {
            Fail("testmode: out of memory for the radar snapshots of the view\n");
            return;
        }
        s_viewRadar = grown;
        s_viewRadarCapacity = next;
    }
    memcpy(s_viewRadar + s_viewRadarUsed, bytes, (unsigned)size);
    s_viewEventLoad[s_viewEventCount] = 0;
    s_viewEventTick[s_viewEventCount] = (unsigned)g_game->ticks;
    ViewRawEvent* e = &s_viewEvents[s_viewEventCount++];
    memset(e, 0, sizeof *e);
    e->kind = (unsigned short)kind;
    e->count = 1;
    e->args[0] = s_viewRadarUsed;
    e->args[1] = (unsigned)size;
    s_viewRadarUsed += (unsigned)size;
}

static void RecordFrameEvents(unsigned count)
{
    unsigned i;
    for (i = 0; i < count; i++) {
        const ViewRawEvent* e = &s_viewEvents[i];
        if (s_viewEventLoad[i] || !ViewFrameEventReaches(e))
            continue;
        if (e->kind == HEV_RADAR_UNITS || e->kind == HEV_RADAR_MAPPED)
            RecordFrameEvent(e, (int)s_viewEventTick[i], s_viewRadar + e->args[0]);
        else
            RecordFrameEvent(e, (int)s_viewEventTick[i], NULL);
    }
    s_viewRadarUsed = 0;
}




static void WriteViewRow()
{
    unsigned* displayTimer = (unsigned*)(PlayerAt(*GameAt(GAME_PLAYER_INDEX)) + 0xf8);
    unsigned heldDisplayTimer = *displayTimer;
    if (*displayTimer < GameU32(GAME_TICK))
        *displayTimer += 0x1e;
    unsigned raw = s_viewEventCount;
    ViewFill(&s_view);
    *displayTimer = heldDisplayTimer;
    unsigned size = ViewSerialize(&s_view, s_viewBytes);
    PrView(s_viewBytes, size);
    if (PrRecording()) {
        RecordFrameEvents(raw);
        ViewScanPoses((int)s_view.tick, 1);
    }
    DlSetMatch(1);
    unsigned tick = s_view.tick;
    s_hashLo = 0x84222325;
    s_hashHi = 0xcbf29ce4;
    HashBuf(s_viewBytes, size);
    fprintf(s_trace, "%u view %08x%08x\n", tick, s_hashHi, s_hashLo);
    fflush(s_trace);
    int wanted = s_dumpEnabled && tick == s_dumpTick;
    for (unsigned i = 0; i < s_frameCount; i++) {
        if (s_frameTicks[i] == tick)
            wanted = 1;
    }
    if (!wanted)
        return;
    char directory[] = "views";
    char path[32];
    MakeDirectoryPath(directory);
    sprintf(path, "views\\%u.bin", tick);
    if (!ViewWriteFile(path, s_viewBytes, size)) {
        char msg[100];
        sprintf(msg, "testmode: cannot write %s\n", path);
        Fail(msg);
    }
}

static unsigned __int64 TimingNow()
{
    LARGE_INTEGER now;
    QueryPerformanceCounter(&now);
    return (unsigned __int64)now.QuadPart;
}

static void TimingRow(unsigned __int64 kind, unsigned __int64 tick, unsigned __int64 counts)
{
    if (s_timingCount + 3 > s_timingCapacity) {
        unsigned capacity = s_timingCapacity == 0 ? (s_ticks + 16) * 6 : s_timingCapacity * 2;
        unsigned __int64* rows = (unsigned __int64*)realloc(s_timingRows, capacity * sizeof *rows);
        if (rows == NULL) {
            Fail("testmode: no memory for the timing rows\n");
            return;
        }
        s_timingRows = rows;
        s_timingCapacity = capacity;
    }
    s_timingRows[s_timingCount++] = kind;
    s_timingRows[s_timingCount++] = tick;
    s_timingRows[s_timingCount++] = counts;
}

static void TimingStepBegin()
{
    if (s_timingLoad == 0) {
        s_timingLoad = TimingNow() - (unsigned __int64)s_timingInit.QuadPart;
        if (s_timingLoad == 0)
            s_timingLoad = 1;
    }
    s_timingMark.QuadPart = (LONGLONG)TimingNow();
}

static void TimingStepEnd(unsigned tick)
{
    unsigned __int64 now = TimingNow();
    TimingRow(0, tick, now - (unsigned __int64)s_timingMark.QuadPart);
    s_timingMark.QuadPart = (LONGLONG)TimingNow();
}

static void TimingFrame(unsigned tick)
{
    unsigned __int64 now = TimingNow();
    if (s_timingLoad != 0)
        TimingRow(1, tick, now - (unsigned __int64)s_timingMark.QuadPart);
    s_timingMark.QuadPart = (LONGLONG)TimingNow();
}

static void TimingWrite()
{
    LARGE_INTEGER hz;
    unsigned i;
    FILE* f = fopen("timing.txt", "wb");
    if (f == NULL) {
        Fail("testmode: cannot write timing.txt\n");
        return;
    }
    QueryPerformanceFrequency(&hz);
    fprintf(f, "bt-timing 1\ncounter_hz %I64u\nload %I64u\nwall_counter %I64u\nwall_ms %u\n", (unsigned __int64)hz.QuadPart, s_timingLoad,
            TimingNow() - (unsigned __int64)s_timingInit.QuadPart, GetTickCount() - s_timingStartMs);
    for (i = 0; i + 2 < s_timingCount; i += 3)
        fprintf(f, "%s %I64u %I64u\n", s_timingRows[i] == 0 ? "tick" : "frame", s_timingRows[i + 1], s_timingRows[i + 2]);
    fclose(f);
}

static void OpenTrace(unsigned controlWord)
{
    char commit[64];
    char exePath[MAX_PATH + 16];
    strcpy(commit, "unknown");
    DWORD len = GetModuleFileNameA(NULL, exePath, MAX_PATH);
    while (len > 0 && exePath[len - 1] != '\\' && exePath[len - 1] != '/')
        len--;
    strcpy(exePath + len, "commit.txt");
    FILE* c = fopen(exePath, "rb");
    if (c != NULL) {
        char line[64];
        if (fgets(line, sizeof line, c) != NULL) {
            int ok = 1;
            for (int k = 0; k < 40; k++) {
                if (!((line[k] >= '0' && line[k] <= '9') || (line[k] >= 'a' && line[k] <= 'f')))
                    ok = 0;
            }
            if (ok && (line[40] == '\0' || isspace((unsigned char)line[40]))) {
                memcpy(commit, line, 40);
                commit[40] = '\0';
            }
        }
        fclose(c);
    }

    if (s_timing) {
        if (s_dumpEnabled || s_record != 0)
            Fail("testmode: timing.on cannot be used with -testdump or -testrecord\n");
        return;
    }
    s_trace = fopen("trace.txt", "wb");
    if (s_trace == NULL)
        Fail("testmode: cannot write trace.txt\n");
    s_sound = fopen("sound.txt", "wb");
    if (s_sound == NULL)
        Fail("testmode: cannot write sound.txt\n");
    setvbuf(s_sound, s_soundBuffer, _IOFBF, sizeof s_soundBuffer);
    fprintf(s_sound, "bt-sound 1\n");
    s_ui = fopen("ui.txt", "wb");
    if (s_ui == NULL)
        Fail("testmode: cannot write ui.txt\n");
    setvbuf(s_ui, s_uiBuffer, _IOFBF, sizeof s_uiBuffer);
    fprintf(s_ui, "bt-ui 2\n");
    s_iface = fopen("interface.txt", "wb");
    if (s_iface == NULL)
        Fail("testmode: cannot write interface.txt\n");
    fprintf(s_iface, "bt-interface 1\n");
    DlOpen(s_displayAll);
    if (s_record != 0)
        PrOpen(s_viewSeed, s_crtSeed);
    s_events = fopen("events.txt", "wb");
    if (s_events == NULL)
        Fail("testmode: cannot write events.txt\n");
    setvbuf(s_events, s_eventsBuffer, _IOFBF, sizeof s_eventsBuffer);
    fprintf(s_events, "bt-events 1\n");
    fprintf(s_trace, "bt-trace %d\ncommit %s\nscenario %s\ngame_seed %u\ncrt_seed %u\nview_seed %u\n"
                     "fpu_control_word 0x%05X\n",
            TRACE_FORMAT, commit, s_scenarioPath, s_gameSeed, s_crtSeed, s_viewSeed, controlWord);
    if (s_dumpEnabled) {
        s_dump = fopen("dump.txt", "wb");
        if (s_dump == NULL)
            Fail("testmode: cannot write dump.txt\n");
        fprintf(s_dump, "bt-dump %d\n", TRACE_FORMAT);
    }
}
