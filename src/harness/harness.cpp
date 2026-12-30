#include "win_types.h"
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#include <float.h>
#include <stdarg.h>
#include "../../interfaces/host.h"
#include "../util/engine_services.h"
#include "../util/ftol.h"
#include "../game/cd_check.h"
#include "../../interfaces/economy.h"
#include "../../interfaces/orders.h"
#include "../../interfaces/presentation.h"
#include "../../interfaces/weapons.h"

#include "../game/game.h"
#include "../mission/mission.h"
#include "../orders/order_type_entry.h"
#include "../orders/unit_orders.h"
#include "../state/load_data.h"
#include "../graphics/model_types.h"
#include "../map/feature.h"
#include "../units/unit.h"
#include "../units/unit_def.h"
#include "../network/player_info.h"
#include "../game/game_load.h"
#include "condition_class.h"
#include "../../interfaces/seams.h"
#include "../../interfaces/state_writer.h"
#include "../../interfaces/view.h"
#include "../quirks/quirks.h"
#include "../wasm/modules.h"
#include "../state/sim_events.h"
#include "../state/sim_radar.h"
#include "../../interfaces/sim_events.h"
#include "../units/movement_class.h"
#include "../map/pass_map.h"
#include "../state/sim_globals.h"
#include "block_scan.h"
#include "path_results.h"
#include "presentation_record.h"
#include "event_results.h"
#include "../game/ai_events.h"
#include "../state/block.h"
#if BT_ACCESS_LOG
#include "../../lib/accesslog/access_log.h"
#endif
#if BT_COVERAGE
extern "C" int __cdecl __llvm_profile_write_file(void);
extern "C" void __cdecl __llvm_profile_initialize_file(void);
#endif

#include "../../link/globals.h"

#include "../game/players.h"
#include "../frontend/skirmish_menu.h"
#include "../frontend/endgame.h"
#include "../game/settings.h"
#include "../game/settings_campaign.h"
#include "../files/files_api.h"
#include "../debug/debug_lib.h"
#include "harness.h"
#include "display_game.h"
#include "display_log.h"
#include "display_replay.h"
#include "presentation_host.h"
#include "../wasm/presentation_glue.h"
#include "replay.h"
#include "../ai/pathfind_hpa.h"
#include "../ai/ai_idle.h"
#include "../state/block_vector.h"
#include "../game/match_setup.h"
#include "../game/scheduler.h"
#include "../sound/sound.h"
#include "../game/units_events.h"
#include "../game/orders_events.h"
#include "share_packets.h"
#include "view_block.h"
#include "view_fill.h"
#include "../orders/order.h"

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
static int s_recordLine = 0;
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
static bool s_sharePacketsLost;
static unsigned s_ticks = 0;
static unsigned s_stepsPerFrame = 1;
static int s_screenWidth = 640;
static int s_screenHeight = 480;
static int s_screenLine = 0;
static int s_started = 0;
static int s_dumpEnabled = 0;
static int s_blockScan = 0;
static char s_commit[64] = "-";
static char s_scenarioPath[512];
static FILE* s_trace = NULL;
static int s_timing = 0;
static void TimingStepBegin();
static void TimingStepEnd(unsigned tick);
static void TimingFrame(unsigned tick);
static void TimingWrite();
static unsigned long long s_timingInit = 0;
static unsigned s_timingStartMs = 0;
static unsigned long long s_timingMark = 0;
static unsigned long long s_timingLoad = 0;
static unsigned long long* s_timingRows = nullptr;
static unsigned s_timingCount = 0;
static unsigned s_timingCapacity = 0;
static FILE* s_commands = nullptr;
static unsigned s_lastTick = 0;
static bool s_interfaceOpen = false;
static FILE* s_dump = NULL;
static FILE* s_sound = nullptr;
static char s_soundBuffer[4096];
static FILE* s_events = nullptr;
static char s_eventsBuffer[4096];
static const char* const s_recordPhaseNames[9] = { "net", "units", "projectiles", "explosions", "players", "features",
                                                   "wind", "meteors", "sharing" };
static int s_recordPhase = -1;
static const char* s_eventPhases[SIM_EVENT_CAPACITY];
static unsigned char s_eventOtherThread[SIM_EVENT_CAPACITY];
static FILE* s_ui = nullptr;
static char s_uiBuffer[4096];
static int s_uiMute = 0;
static const unsigned s_frameLimit = 64;
static unsigned s_frameTicks[s_frameLimit];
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
static char s_scenarioQuirks[512];
static Quirks s_scenarioQuirkSet;
static char s_switchQuirks[512];
static char s_quirkSpec[512] = "3.1c";
static unsigned s_quirkHash = 0;
static int s_pathfinderHpa = 0;
static int s_aiIdle = 0;
static int s_aiLine = 0;
static MatchSetup s_matchSetup;
static int s_pathfinderLine = 0;
static unsigned s_quirkTamperTick = 0;
static int s_quirkTamper = 0;
static unsigned s_quirkReachTick = 0;
static int s_quirkReach = 0;
static unsigned s_saveTick = 0;
static int s_saveLine = 0;
static unsigned s_roundTrips[16];
static int s_roundTripCount = 0;
static char s_loadName[64];
static int s_loadLine = 0;
static int s_frontend = 0;
static int s_frontendLine = 0;
static unsigned s_afterEnd = 0;
static int s_afterEndLine = 0;
static bool s_matchOver = false;
static unsigned s_framesAfterEnd = 0;
static char s_menuDecidedKey[32];
static int s_menuDecidedLine = 0;
static int s_playerSlots = 0;
static int s_playerSlotsLine = 0;
static char s_decidedKey[32];
static int s_decidedLine = 0;
static int s_loadAhead = 0;
static const char s_savePath[] = "savegame\\harness.sav";
using OptionsTable = SkirmishOptionsTable;
static const char s_optionsPath[] = "savegame\\harness.opt";
static OptionsTable s_savedOptions;

static void Fail(const char* text)
{
    host_log(text);
    host_exit(2);
}

void PrFailed(const char* text)
{
    Fail(text);
}

static void CloseCommands()
{
    if (s_commands == nullptr)
        return;
    fprintf(s_commands, "end %u\n", s_lastTick);
    fclose(s_commands);
    s_commands = nullptr;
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
    if (zText == nullptr || NextToken(&cursor) != nullptr)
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
static FILE* s_replay = nullptr;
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
    char* kind = tickText != nullptr ? NextToken(&cursor) : nullptr;
    if (kind == nullptr) {
        FailLine(lineNo, "needs <tick> key|char|mouse and its details", "input", "");
        return;
    }
    if (s_inputCount >= MAX_INPUTS)
        FailLine(lineNo, "is past the limit of 1024 input lines", "input", "");
    ScriptedInput* in = &s_inputs[s_inputCount++];
    memset(in, 0, sizeof *in);
    in->lineNo = lineNo;
    char* frameText = strchr(tickText, '.');
    if (frameText != nullptr) {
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
        char* keyText = direction != nullptr ? NextToken(&cursor) : nullptr;
        if (keyText == nullptr || (strcmp(direction, "down") != 0 && strcmp(direction, "up") != 0)) {
            FailLine(lineNo, "needs key down|up <key>", "input", "");
            return;
        }
        in->type = strcmp(direction, "down") == 0 ? HOST_EVENT_KEY_DOWN : HOST_EVENT_KEY_UP;
        in->a = ParseKeyName(lineNo, keyText);
    } else if (strcmp(kind, "char") == 0) {
        char* charText = NextToken(&cursor);
        if (charText == nullptr) {
            FailLine(lineNo, "needs a character", "input", "");
            return;
        }
        if (charText[1] == '\0') {
            in->a = (unsigned char)charText[0];
        } else {
            in->a = ParseNumber(lineNo, "input", charText);
            if (in->a < 1 || in->a > 255)
                FailLine(lineNo, "needs a character code from 1 to 255", "input", "");
        }
        in->type = HOST_EVENT_CHAR;
    } else if (strcmp(kind, "mouse") == 0) {
        in->mouse = 1;
        char* what = NextToken(&cursor);
        if (what == nullptr) {
            FailLine(lineNo, "needs mouse move or mouse left|right down|up", "input", "");
            return;
        }
        int left = strcmp(what, "left") == 0;
        if (strcmp(what, "move") == 0) {
            in->type = HOST_EVENT_MOUSE_MOVE;
        } else if (left || strcmp(what, "right") == 0) {
            char* direction = NextToken(&cursor);
            if (direction == nullptr || (strcmp(direction, "down") != 0 && strcmp(direction, "up") != 0)) {
                FailLine(lineNo, "needs mouse left|right down|up", "input", "");
                return;
            }
            int down = strcmp(direction, "down") == 0;
            in->type = left ? (down ? HOST_EVENT_LBUTTON_DOWN : HOST_EVENT_LBUTTON_UP)
                            : (down ? HOST_EVENT_RBUTTON_DOWN : HOST_EVENT_RBUTTON_UP);
        } else {
            FailLine(lineNo, "needs mouse move or mouse left|right down|up", "input", "");
        }
        char* xText = NextToken(&cursor);
        char* yText = xText != nullptr ? NextToken(&cursor) : nullptr;
        if (yText == nullptr)
            FailLine(lineNo, "needs a window position x y", "input", "");
        in->x = ParseScreenCoordinate(lineNo, xText);
        in->y = ParseScreenCoordinate(lineNo, yText);
    } else {
        FailLine(lineNo, "needs key, char or mouse after the tick", "input", "");
    }
    if (NextToken(&cursor) != nullptr)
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
    for (int i = 0; i < s_inputCount; i++) {
        const ScriptedInput* in = &s_inputs[i];
        if (in->tick > s_ticks)
            FailLine(in->lineNo, "has a tick after the last tick", "input", "");
        if (in->frame != 0 && in->tick == s_ticks && s_afterEndLine == 0)
            FailLine(in->lineNo, "names a frame after the last tick", "input", ", the run ends when that tick has run");
        if (in->tick == 0 && !s_frontend)
            FailLine(in->lineNo, "names a frame before tick 1", "input", ", which needs frontend 1");
        for (int k = 0; k < i; k++) {
            if (s_inputs[k].tick == in->tick && s_inputs[k].frame == in->frame && s_inputs[k].mouse == in->mouse)
                FailLine(in->lineNo, in->mouse ? "is a second mouse event on its frame" : "is a second key event on its frame",
                         "input", ", the game takes one of each per frame");
        }
    }
    for (int i = 0; i < s_inputCount; i++) {
        const ScriptedInput* up = &s_inputs[i];
        if (up->type != HOST_EVENT_LBUTTON_UP && up->type != HOST_EVENT_RBUTTON_UP)
            continue;
        unsigned downType = up->type == HOST_EVENT_LBUTTON_UP ? HOST_EVENT_LBUTTON_DOWN : HOST_EVENT_RBUTTON_DOWN;
        const ScriptedInput* down = nullptr;
        for (int k = 0; k < s_inputCount; k++) {
            const ScriptedInput* c = &s_inputs[k];
            if (c->type == downType && c->tick <= up->tick && (down == nullptr || c->tick > down->tick))
                down = c;
        }
        if (down == nullptr || up->tick - down->tick <= 1)
            continue;
        int dragged = 0;
        for (int k = 0; k < s_inputCount; k++) {
            const ScriptedInput* m = &s_inputs[k];
            if (m->type == HOST_EVENT_MOUSE_MOVE && m->tick > down->tick && m->tick < up->tick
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

static void UiLogInput(const ScriptedInput* in);

static void DeliverScriptedInput(const ScriptedInput* in)
{
    host_event ev;
    memset(&ev, 0, sizeof ev);
    ev.type = in->type;
    ev.a = in->a;
    ev.x = in->x;
    ev.y = in->y;
    ev.time_ms = (in->tick * 1000 + 29) / 30;
    if (ev.type == HOST_EVENT_KEY_DOWN || ev.type == HOST_EVENT_KEY_UP) {
        if (s_altHeld || in->a == 0x12)
            ev.type = ev.type == HOST_EVENT_KEY_DOWN ? HOST_EVENT_SYS_KEY_DOWN : HOST_EVENT_SYS_KEY_UP;
        if (in->a == 0x12)
            s_altHeld = in->type == HOST_EVENT_KEY_DOWN;
    }
    PrInput(in->type, in->mouse ? in->x : (int)in->a, in->mouse ? in->y : 0);
    host_inject_event(&ev);
    UiLogInput(in);
}

static void CheckFrameInputsBeforeTick(unsigned tick)
{
    if (s_replay != nullptr)
        return;
    for (int i = 0; i < s_inputCount; i++) {
        const ScriptedInput* in = &s_inputs[i];
        if (in->frame == 0 || in->delivered || in->tick >= tick)
            continue;
        char detail[100];
        sprintf(detail, ", the game ran tick %u first", tick);
        FailLine(in->lineNo, "names a frame after a tick that the game did not reach", "input", detail);
    }
}

static void CheckFrameInputsDelivered()
{
    if (s_replay != nullptr)
        return;
    for (int i = 0; i < s_inputCount; i++) {
        const ScriptedInput* in = &s_inputs[i];
        if (in->frame != 0 && !in->delivered)
            FailLine(in->lineNo, "names a frame that the game did not draw", "input", ", the run ended first");
    }
}

static void HarnessFrameEnd(unsigned tick)
{
    if ((tick == 0 && !s_frontend) || tick > s_ticks)
        return;
    if (tick != s_frameTick) {
        s_frameTick = tick;
        s_framesAtTick = 0;
    }
    s_framesAtTick++;
    unsigned last = 0;
    int scripted = s_replay != nullptr ? 0 : s_inputCount;
    for (int i = 0; i < scripted; i++) {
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
        if (s_ui != nullptr)
            fflush(s_ui);
        Fail(msg);
    }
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

static void ReadFrames(int lineNo, char* value)
{
    char* cursor = value;
    if (s_frameLine != 0)
        FailLine(lineNo, "is a second frames line", "frames", "");
    s_frameLine = lineNo;
    for (char* word = NextToken(&cursor); word != nullptr; word = NextToken(&cursor)) {
        unsigned tick = ParseNumber(lineNo, "frames", word);
        if (tick == 0)
            FailLine(lineNo, "needs ticks of at least 1", "frames", "");
        if (s_frameCount != 0 && tick <= s_frameTicks[s_frameCount - 1])
            FailLine(lineNo, "needs ticks in ascending order", "frames", "");
        if (s_frameCount >= s_frameLimit)
            FailLine(lineNo, "is past the limit of 64 frames", "frames", "");
        s_frameTicks[s_frameCount++] = tick;
    }
}

static int KeyIsDecidedByLoad(const char* key)
{
    static const char* const keys[] = { "game_type", "campaign", "map", "difficulty", "commander_death", "mapping",
        "line_of_sight", "los_type", "start_positions", "local_player", "spawn", "order", "console", "save", "block_bytes",
        "search_steps", "player_slots" };
    for (unsigned i = 0; i < sizeof keys / sizeof keys[0]; i++) {
        if (strcmp(key, keys[i]) == 0)
            return 1;
    }
    return strncmp(key, "player", 6) == 0 && isdigit((unsigned char)key[6]) && key[7] == '.';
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
    else if (strcmp(key, "screen") == 0) {
        static const int sizes[][2] = { { 640, 480 }, { 800, 600 }, { 1024, 768 }, { 1280, 1024 }, { 1600, 1200 } };
        char* cursor = value;
        char* widthText = NextToken(&cursor);
        char* heightText = widthText != nullptr ? NextToken(&cursor) : nullptr;
        if (s_screenLine != 0)
            FailLine(lineNo, "is a second screen line", key, "");
        if (heightText == nullptr || NextToken(&cursor) != nullptr)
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
    } else if (strcmp(key, "block_bytes") == 0) {
        const char* why = "";
        s_matchSetup.blockBytes = ParseNumber(lineNo, key, value);
        if (!MatchSetupBlockBytesValid(s_matchSetup.blockBytes, &why))
            FailLine(lineNo, why, key, "");
    } else if (strcmp(key, "search_steps") == 0) {
        const char* why = "";
        s_matchSetup.searchSteps = ParseNumber(lineNo, key, value);
        if (!MatchSetupSearchStepsValid(s_matchSetup.searchSteps, &why))
            FailLine(lineNo, why, key, "");
    } else if (strcmp(key, "frames") == 0)
        ReadFrames(lineNo, value);
    else if (strcmp(key, "debug_keys") == 0)
        s_debugKeys = ParseRange(lineNo, key, value, 1);
    else if (strcmp(key, "ticks") == 0) {
        s_ticks = ParseNumber(lineNo, key, value);
        if (s_ticks == 0)
            FailLine(lineNo, "must be at least 1", key, "");
    } else if (strcmp(key, "quirks") == 0) {
        char err[200] = "spec too long";
        if (!QuirksParse(value, &s_scenarioQuirkSet, err, sizeof err) || !QuirksNormalise(value, s_scenarioQuirks, sizeof s_scenarioQuirks)) {
            char detail[240];
            sprintf(detail, ": %s", err);
            FailLine(lineNo, "is not a quirk spec", key, detail);
        }
    } else if (strcmp(key, "pathfinder") == 0) {
        if (s_pathfinderLine != 0)
            FailLine(lineNo, "is a second pathfinder line", key, "");
        if (strcmp(value, "hpa") == 0)
            s_pathfinderHpa = 1;
        else if (strcmp(value, "default") != 0)
            FailLine(lineNo, "must be default or hpa", key, "");
        s_pathfinderLine = lineNo;
    } else if (strcmp(key, "ai") == 0) {
        if (s_aiLine != 0)
            FailLine(lineNo, "is a second ai line", key, "");
        if (strcmp(value, "idle") == 0)
            s_aiIdle = 1;
        else if (strcmp(value, "default") != 0)
            FailLine(lineNo, "must be default or idle", key, "");
        s_aiLine = lineNo;
    } else if (strcmp(key, "quirks_tamper") == 0) {
        s_quirkTamperTick = ParseNumber(lineNo, key, value);
        s_quirkTamper = 1;
    } else if (strcmp(key, "quirks_reach") == 0) {
        static const char* const reachFlags[] = { "units.ignore-null-death-record", "ai.patrol-null-enemy-skip", "units.skip-empty-yardmap" };
        char flag[64];
        unsigned tick;
        if (sscanf(value, "%u %63s", &tick, flag) != 2)
            FailLine(lineNo, "needs <tick> <flag name>", key, "");
        if (tick == 0)
            FailLine(lineNo, "needs a tick of at least 1", key, "");
        for (int f = 0; f < 3; f++) {
            if (strcmp(flag, reachFlags[f]) == 0) {
                s_quirkReachTick = tick;
                s_quirkReach = f + 1;
            }
        }
        if (s_quirkReach == 0)
            FailLine(lineNo, "names a flag with no guard to reach", key, "");
    } else if (strcmp(key, "save") == 0) {
        if (s_saveLine != 0)
            FailLine(lineNo, "is a second save line", key, "");
        s_saveTick = ParseNumber(lineNo, key, value);
        if (s_saveTick == 0)
            FailLine(lineNo, "needs a tick of at least 1", key, "");
        s_saveLine = lineNo;
    } else if (strcmp(key, "roundtrip") == 0) {
        if (s_roundTripCount == (int)(sizeof s_roundTrips / sizeof s_roundTrips[0]))
            FailLine(lineNo, "is one roundtrip line too many", key, "");
        unsigned tick = ParseNumber(lineNo, key, value);
        if (tick == 0)
            FailLine(lineNo, "needs a tick of at least 1", key, "");
        s_roundTrips[s_roundTripCount++] = tick;
    } else if (strcmp(key, "record") == 0) {
        char detail[200];
        if (!ReplayConfigure(value, detail, sizeof detail))
            FailLine(lineNo, "is not a record spec", key, detail);
        s_recordLine = 1;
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
    for (int i = 0; s_remoteSlots == 0 && i < MAX_PLAYERS; i++) {
        RejectLine(s_players[i].shareMetalLine, i, "share_metal", "needs a remote slot");
        RejectLine(s_players[i].shareEnergyLine, i, "share_energy", "needs a remote slot");
        RejectLine(s_players[i].shareMappingLine, i, "share_mapping", "needs a remote slot");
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
    for (int i = 0; i < s_roundTripCount; i++) {
        if (s_roundTrips[i] > s_ticks)
            Fail("testmode: a roundtrip line has a tick after the last tick\n");
    }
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
    for (int i = s_playerSlots; s_playerSlots != 0 && i < MAX_PLAYERS; i++) {
        if (s_players[i].named) {
            char detail[100];
            sprintf(detail, ", player%d is named", i);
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
    for (int i = 0; i < s_roundTripCount; i++) {
        if (s_roundTrips[i] > s_ticks)
            Fail("testmode: a roundtrip line has a tick after the last tick\n");
    }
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
    if (f == nullptr)
        return found;
    while (!found && fgets(line, sizeof line, f) != nullptr) {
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
    if (f == nullptr)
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
        if (_stricmp(g_game->sideDefs[i].name, name) == 0)
            return i;
    }
    return -1;
}

void HideSoftwareCursor();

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
        PlayerInfo* info = g_game->players[i].info;
        if (info == nullptr) {
            Fail("testmode: game_type 3 found a player without a PlayerInfo\n");
            continue;
        }
        memset(info->map, 0, sizeof info->map);
        strcpy(info->map, s_map);
        info->host = i == host;
        info->f9d_1 = 1;
        info->mapping = s_mapping;
        info->los = s_lineOfSight;
        info->losType = s_losType;
        info->commander = s_commanderDeath;
        info->cheating = 0;
        info->fixedloc = s_fixedLocations;
        info->maxUnits = g_game->maxUnits_37eec;
        info->metal = (unsigned short)s_players[i].metal;
        info->energy = (unsigned short)s_players[i].energy;
        if (i == host)
            MatchSetupToInfo(info);
    }
    for (int i = 0; i < MAX_PLAYERS; i++) {
        for (int k = 0; k < MAX_PLAYERS; k++) {
            if (g_game->players[i].allied[k] != 0)
                g_game->players[k].alliedBy[i] = 1;
        }
    }
    g_game->loadingFlags.value |= 8;
}

static OptionsTable* ScenarioTable() { return g_game->options; }

static void BeginMission(int type)
{
    g_seams.mission->SetMissionType(type);
}

static void EnterLoadingFrontend()
{
    g_game->frontendState = 9;
    g_game->frontendSubState = 2;
    g_game->frontendNextSubState = 2;
}

static void SetUpSkirmish()
{
    auto* t = ScenarioTable();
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
        SkirmishPlayer* slot = &t->players[i];
        slot->controller = p->named ? (p->human ? 1 : 2) : 0;
        slot->side = i % 2;
        if (p->side[0] != '\0') {
            int side = FindSide(p->side);
            if (side < 0) {
                char key[32];
                char detail[200];
                sprintf(key, "player%d.side", i);
                sprintf(detail, ", the game has no side \"%s\"", p->side);
                FailLine(p->sideLine, "names an unknown side", key, detail);
            }
            slot->side = side;
        } else if (slot->side >= sideCount) {
            slot->side = 0;
        }
        slot->allyGroup = p->team;
        slot->metal = p->metal;
        slot->energy = p->energy;
        slot->color = p->color;
        if (slot->controller != 0)
            active++;
    }

    BeginMission(s_gameType);
    HarnessPlan("mission.SetMissionType(%d)", s_gameType);
    strcpy(t->mapName, s_map);
    t->difficulty = s_difficulty;
    t->commanderDeath = s_commanderDeath;
    t->mapping = s_mapping;
    t->lineOfSight = s_lineOfSight;
    t->losType = s_losType;
    t->fixedLocations = s_fixedLocations;
    g_game->difficulty = t->difficulty;

    if (s_gameType == 3)
        SeedNetworkTable();
    if (s_gameType == 1) {
        RegisterDataArchives();
        g_seams.mission->LoadCampaign(s_campaign);
        HarnessPlan("mission.LoadCampaign(block text \"%s\")", s_campaign);
        if (g_seams.mission->GetCampaignName() == nullptr) {
            char msg[600];
            sprintf(msg, "testmode: scenario line %d: no campaign named \"%s\"\n", s_campaignLine, s_campaign);
            Fail(msg);
        }
    }
    int missionLoaded = g_seams.mission->LoadMissionByName(t->mapName);
    HarnessPlan("mission.LoadMissionByName(block text \"%s\") = %d", t->mapName, missionLoaded != 0);
    if (missionLoaded == 0) {
        char msg[600];
        sprintf(msg, "testmode: scenario line %d: no %s named \"%s\"\n", s_mapLine,
                s_gameType == 1 ? "mission" : "map", t->mapName);
        Fail(msg);
    }
    if (s_gameType != 1 && g_seams.mission->CountStartPositions() < active) {
        char msg[200];
        sprintf(msg, "testmode: map \"%s\" has fewer start positions than the scenario's %d players\n",
                t->mapName, active);
        Fail(msg);
    }

    g_game->playerCount = count;
    g_game->numPlayers = (unsigned short)active;
    ResetPlayerSlots();
    ApplySlotsToGamePlayers();
    for (int i = 0; i < MAX_PLAYERS; i++) {
        if (s_players[i].remote)
            g_game->players[i].type = 3;
    }
    InitMissionStatus();

    int local = s_localPlayer;
    if (local < 0) {
        local = 0;
        for (int i = MAX_PLAYERS - 1; i >= 0; i--) {
            if (t->players[i].controller == 1 && !s_players[i].remote)
                local = i;
        }
    }
    g_game->localPlayer = (unsigned char)local;
    g_game->playerIndex = (unsigned char)local;
    HarnessPlan("seat %d", local);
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
    if (summary == nullptr) {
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

    if (s_quirkTamper && s_quirkTamperTick <= (unsigned)savedTick) {
        char detail[100];
        sprintf(detail, "quirks_tamper must be after the saved tick %d", savedTick);
        FailLoad("", detail);
    }
    if (s_quirkReach && s_quirkReachTick <= (unsigned)savedTick) {
        char detail[100];
        sprintf(detail, "quirks_reach must be after the saved tick %d", savedTick);
        FailLoad("", detail);
    }

    auto* t = ScenarioTable();
    FILE* options = fopen(s_optionsPath, "rb");
    if (options == nullptr) {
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
    strcpy(g_game->saveName_38c6b, s_savePath);
    g_game->pendingSaveStore = OpenHapiBank(g_game->saveName_38c6b);
    if (g_game->pendingSaveStore == nullptr) {
        FailLoad("cannot read the save ", s_savePath);
        return;
    }
    HapiBank* bank = g_game->pendingSaveStore;
    bank->OpenAccount("summary");
    BeginMission(bank->GetIntegerItem("Gametype", 0));
    const char* campaign = bank->GetStringItem("Campaign", nullptr);
    if (campaign != nullptr)
        g_seams.mission->LoadCampaign(campaign);
    g_game->flag_37ef2 = bank->GetIntegerItem("Side", 0);
    g_game->difficulty = bank->GetIntegerItem("Difficulty", 0);
    const char* name = bank->GetStringItem("Mission", nullptr);
    if (name == nullptr || strlen(name) == 0 || g_seams.mission->LoadMissionByName(name) == 0) {
        FailLoad("the save names a map the game cannot load: ", s_savePath);
        return;
    }
    strcpy(t->mapName, name);
    const char* thumbs = bank->GetStringItem("Thumbs", nullptr);
    if (thumbs != nullptr)
        strncpy(g_game->campaignMissionStatus, thumbs, 0x19);
    if (strlen(g_game->campaignMissionStatus) != 0x19)
        InitMissionStatus();
    bank->OpenAccount("summary");
    g_game->numPlayers = (unsigned short)((short)bank->GetIntegerItem("Players", 0));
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

static int s_parseOnly = 0;
static int s_planOnly = 0;
static int s_planSeat = -1;
static char s_planText[65536];
static unsigned s_planUsed = 0;

void HarnessPlan(const char* format, ...)
{
    if (!s_planOnly)
        return;
    char line[512];
    va_list args;
    va_start(args, format);
    int n = _vsnprintf(line, sizeof line - 2, format, args);
    va_end(args);
    if (n < 0)
        n = sizeof line - 2;
    line[n++] = '\n';
    if (s_planUsed + n < sizeof s_planText) {
        memcpy(s_planText + s_planUsed, line, n);
        s_planUsed += n;
    }
}

static void ParseTestPlan(char* cmdLine)
{
    for (char* p = cmdLine; *p != '\0'; p++) {
        if ((p[0] == '-' || p[0] == '/') && _strnicmp(p + 1, "testplan", 8) == 0
            && (p[9] == '\0' || isspace((unsigned char)p[9])) && (p == cmdLine || isspace((unsigned char)p[-1]))) {
            s_planOnly = 1;
            memset(p, ' ', 9);
            break;
        }
    }
    for (char* p = cmdLine; *p != '\0'; p++) {
        if ((p[0] == '-' || p[0] == '/') && _strnicmp(p + 1, "testseat", 8) == 0
            && (p[9] == '\0' || isspace((unsigned char)p[9])) && (p == cmdLine || isspace((unsigned char)p[-1]))) {
            char* q = p + 9;
            while (*q == ' ' || *q == '\t')
                q++;
            char* end;
            long seat = strtol(q, &end, 0);
            if (end == q || seat < 0 || seat > 7)
                Fail("testmode: -testseat needs a slot from 0 to 7\n");
            s_planSeat = (int)seat;
            memset(p, ' ', end - p);
            return;
        }
    }
}

static void ParseTestParse(char* cmdLine)
{
    for (char* p = cmdLine; *p != '\0'; p++) {
        if ((p[0] == '-' || p[0] == '/') && _strnicmp(p + 1, "testparse", 9) == 0
            && (p[10] == '\0' || isspace((unsigned char)p[10])) && (p == cmdLine || isspace((unsigned char)p[-1]))) {
            s_parseOnly = 1;
            memset(p, ' ', 10);
            return;
        }
    }
}

static int s_numbersOnly = 0;

extern "C" int __cdecl ScanText(const char* buf, const char* fmt, ...) asm("_bx_sscanf");

static void ParseTestNumbers(char* cmdLine)
{
    for (char* p = cmdLine; *p != '\0'; p++) {
        if ((p[0] == '-' || p[0] == '/') && _strnicmp(p + 1, "testnumbers", 11) == 0
            && (p[12] == '\0' || isspace((unsigned char)p[12])) && (p == cmdLine || isspace((unsigned char)p[-1]))) {
            s_numbersOnly = 1;
            memset(p, ' ', 12);
            return;
        }
    }
}

static int HexDigit(int c)
{
    if (c >= '0' && c <= '9')
        return c - '0';
    if (c >= 'a' && c <= 'f')
        return c - 'a' + 10;
    return -1;
}

static int DecodeHex(const char* hex, unsigned char* out, size_t cap)
{
    size_t n = strlen(hex);
    if (n % 2 != 0 || n / 2 > cap)
        return -1;
    for (size_t i = 0; i < n / 2; i++) {
        int hi = HexDigit(hex[2 * i]);
        int lo = HexDigit(hex[2 * i + 1]);
        if (hi < 0 || lo < 0)
            return -1;
        out[i] = (unsigned char)(hi * 16 + lo);
    }
    return (int)(n / 2);
}

static void RunNumbers(const char* path)
{
    FILE* f = fopen(path, "rb");
    if (f == nullptr) {
        char msg[700];
        sprintf(msg, "testmode: cannot read numbers file %s\n", path);
        Fail(msg);
        return;
    }
    char line[8192];
    int lineNo = 0;
    while (fgets(line, sizeof line, f) != nullptr) {
        lineNo++;
        size_t length = strlen(line);
        while (length > 0 && (line[length - 1] == '\n' || line[length - 1] == '\r'))
            line[--length] = '\0';
        char* space = strchr(line, ' ');
        unsigned char bytes[4100];
        int count = space == nullptr ? -1 : DecodeHex(space + 1, bytes, 4096);
        if (count < 0) {
            char msg[100];
            sprintf(msg, "testmode: numbers line %d: not a call and its hex bytes\n", lineNo);
            fclose(f);
            Fail(msg);
            return;
        }
        bytes[count] = 0;
        char said[64];
        *space = '\0';
        if (strcmp(line, "fscan") == 0) {
            float value = 0.0f;
            unsigned bits = 0x5a5a5a5au;
            memcpy(&value, &bits, sizeof bits);
            int stored = ScanText((const char*)bytes, "%f", &value);
            memcpy(&bits, &value, sizeof bits);
            sprintf(said, "fscan %d %08x\n", stored, bits);
        } else if (strcmp(line, "ftol") == 0 && count == 8) {
            double value;
            memcpy(&value, bytes, sizeof value);
            sprintf(said, "ftol %d\n", (int)bx_ftol(value));
        } else {
            char msg[100];
            sprintf(msg, "testmode: numbers line %d: not fscan or ftol with 8 bytes\n", lineNo);
            fclose(f);
            Fail(msg);
            return;
        }
        host_log(said);
    }
    fclose(f);
    host_exit(0);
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

static char s_replayPath[260];
static char s_presentPath[260];
static char s_feedPath[260];
static char s_modulePath[260];
static int s_record = 0;

static void ParsePathSwitch(char* cmdLine, const char* name, char* out, size_t cap, const char* needs)
{
    size_t length = strlen(name);
    for (char* p = cmdLine; *p != '\0'; p++) {
        if ((p[0] == '-' || p[0] == '/') && _strnicmp(p + 1, name, length) == 0
            && (p[length + 1] == '\0' || isspace((unsigned char)p[length + 1])) && (p == cmdLine || isspace((unsigned char)p[-1]))) {
            char* q = p + length + 1;
            while (*q == ' ' || *q == '\t')
                q++;
            char* start = q;
            while (*q != '\0' && !isspace((unsigned char)*q))
                q++;
            if (q == start || q - start >= (int)cap) {
                char msg[100];
                sprintf(msg, "testmode: -%s needs %s\n", name, needs);
                Fail(msg);
            }
            memcpy(out, start, (size_t)(q - start));
            out[q - start] = '\0';
            memset(p, ' ', (size_t)(q - p));
            return;
        }
    }
}

static void ParseTestReplay(char* cmdLine)
{
    ParsePathSwitch(cmdLine, "testreplay", s_replayPath, sizeof s_replayPath, "a display list");
    ParsePathSwitch(cmdLine, "testpresent", s_presentPath, sizeof s_presentPath, "a presentation recording");
    ParsePathSwitch(cmdLine, "testfeed", s_feedPath, sizeof s_feedPath, "a directory");
    ParsePathSwitch(cmdLine, "testmodule", s_modulePath, sizeof s_modulePath, "a module file");
}

enum { REPLAY_LINE_BYTES = 1 << 22 };
static char s_replayLine[REPLAY_LINE_BYTES];
static int s_replayLineNo = 0;
static bool s_replayPending = false;
static bool s_replayUnitsChecked = false;
static unsigned s_replayUnitsOffset = 0;
static unsigned s_replayUnitsStride = 0;
static unsigned s_replayEvent[1024];
static unsigned s_replayEnd = 0;

static void FailReplay(const char* what)
{
    char msg[160];
    sprintf(msg, "testmode: -testcommands line %d: %s\n", s_replayLineNo, what);
    Fail(msg);
}

static bool ReadReplayLine()
{
    if (fgets(s_replayLine, sizeof s_replayLine, s_replay) == nullptr)
        return false;
    s_replayLineNo++;
    size_t n = strlen(s_replayLine);
    if (n + 1 == sizeof s_replayLine && s_replayLine[n - 1] != '\n')
        FailReplay("is too long");
    while (n > 0 && (s_replayLine[n - 1] == '\n' || s_replayLine[n - 1] == '\r'))
        s_replayLine[--n] = '\0';
    return true;
}

static void OpenTestCommands(const char* path)
{
    s_replay = fopen(path, "rb");
    if (s_replay == nullptr) {
        char msg[600];
        sprintf(msg, "testmode: cannot read -testcommands file %s\n", path);
        Fail(msg);
        return;
    }
    if (!ReadReplayLine() || strcmp(s_replayLine, "bt-commands 3") != 0)
        FailReplay("must be bt-commands 3");
    int used = 0;
    if (!ReadReplayLine() || sscanf(s_replayLine, "units %u %u%n", &s_replayUnitsOffset, &s_replayUnitsStride, &used) != 2
        || s_replayLine[used] != '\0')
        FailReplay("must be units <offset> <stride>");
    long start = ftell(s_replay);
    int startLineNo = s_replayLineNo;
    bool ended = false;
    unsigned lastTick = 0;
    int lastTickLineNo = 0;
    while (ReadReplayLine()) {
        if (ended)
            FailReplay("follows the end line");
        if (strncmp(s_replayLine, "end ", 4) == 0) {
            used = 0;
            if (!isdigit((unsigned char)s_replayLine[4]) || sscanf(s_replayLine, "end %u%n", &s_replayEnd, &used) != 1
                || s_replayLine[used] != '\0')
                FailReplay("must be end <tick>");
            ended = true;
        } else if (isdigit((unsigned char)s_replayLine[0])) {
            lastTick = strtoul(s_replayLine, nullptr, 10);
            lastTickLineNo = s_replayLineNo;
        }
    }
    if (!ended)
        FailReplay("is the last line, which must be end <tick>");
    if (lastTickLineNo != 0 && lastTick > s_replayEnd + 1) {
        s_replayLineNo = lastTickLineNo;
        FailReplay("has a tick after the tick that follows the end line's");
    }
    if (start < 0 || fseek(s_replay, start, SEEK_SET) != 0)
        FailReplay("cannot be read again");
    s_replayLineNo = startLineNo;
}

static void ParseTestCommands(char* cmdLine)
{
    for (char* p = cmdLine; *p != '\0'; p++) {
        if ((p[0] == '-' || p[0] == '/') && _strnicmp(p + 1, "testcommands", 12) == 0
            && (p[13] == '\0' || isspace((unsigned char)p[13])) && (p == cmdLine || isspace((unsigned char)p[-1]))) {
            char* q = p + 13;
            while (*q == ' ' || *q == '\t')
                q++;
            char* start = q;
            while (*q != '\0' && !isspace((unsigned char)*q))
                q++;
            char path[512];
            if (q == start || q - start >= (int)sizeof path) {
                Fail("testmode: -testcommands needs a file\n");
                return;
            }
            memcpy(path, start, q - start);
            path[q - start] = '\0';
            memset(p, ' ', q - p);
            OpenTestCommands(path);
            return;
        }
    }
}

static void ParseBlockScan(char* cmdLine)
{
    for (char* p = cmdLine; *p != '\0'; p++) {
        if ((p[0] == '-' || p[0] == '/') && _strnicmp(p + 1, "blockscan", 9) == 0 && (p == cmdLine || isspace((unsigned char)p[-1]))) {
            char* q = p + 10;
            unsigned every = 1;
            if (*q == '=') {
                char* digits = ++q;
                every = 0;
                while (isdigit((unsigned char)*q) && every < 100000000)
                    every = every * 10 + (unsigned)(*q++ - '0');
                if (q == digits || every == 0)
                    continue;
            }
            if (*q != '\0' && !isspace((unsigned char)*q))
                continue;
            s_blockScan = (int)every;
            memset(p, ' ', (size_t)(q - p));
            return;
        }
    }
}

static bool ParseBlockScanVerify(char* cmdLine)
{
    for (char* p = cmdLine; *p != '\0'; p++) {
        if ((p[0] == '-' || p[0] == '/') && _strnicmp(p + 1, "blockscanverify", 15) == 0 && (p == cmdLine || isspace((unsigned char)p[-1]))
            && (p[16] == '\0' || isspace((unsigned char)p[16]))) {
            memset(p, ' ', 16);
            return true;
        }
    }
    return false;
}

static void ParseQuirksSwitch(char* cmdLine)
{
    for (char* p = cmdLine; *p != '\0'; p++) {
        if ((p[0] == '-' || p[0] == '/') && _strnicmp(p + 1, "quirks=", 7) == 0 && (p == cmdLine || isspace((unsigned char)p[-1]))) {
            char* q = p + 8;
            char* start = q;
            if (*q == '"') {
                start = ++q;
                while (*q != '\0' && *q != '"')
                    q++;
            } else {
                while (*q != '\0' && !isspace((unsigned char)*q))
                    q++;
            }
            int n = (int)(q - start);
            if (n >= (int)sizeof s_switchQuirks)
                Fail("-quirks: spec is too long\n");
            memcpy(s_switchQuirks, start, n);
            s_switchQuirks[n] = '\0';
            if (*q == '"')
                q++;
            memset(p, ' ', q - p);
            return;
        }
    }
}

static int s_recordSwitch = 0;

static void ParseRecordSwitch(char* cmdLine)
{
    for (char* p = cmdLine; *p != '\0'; p++) {
        if ((p[0] == '-' || p[0] == '/') && _strnicmp(p + 1, "record", 6) == 0 && isspace((unsigned char)p[7])
            && (p == cmdLine || isspace((unsigned char)p[-1]))) {
            char* q = p + 7;
            while (*q == ' ' || *q == '\t')
                q++;
            char* start = q;
            while (*q != '\0' && !isspace((unsigned char)*q))
                q++;
            char spec[100];
            int n = (int)(q - start);
            if (n == 0 || n >= (int)sizeof spec)
                Fail("-record: needs <subsystem>[:first:last][:phase][:load]\n");
            memcpy(spec, start, n);
            spec[n] = '\0';
            for (char* c = spec; *c != '\0'; c++) {
                if (*c == ':')
                    *c = ' ';
            }
            char detail[200];
            if (!ReplayConfigure(spec, detail, sizeof detail)) {
                char msg[300];
                sprintf(msg, "-record%s\n", detail);
                Fail(msg);
            }
            s_recordSwitch = 1;
            memset(p, ' ', q - p);
            p = q - 1;
        }
    }
}

static void ResolveQuirks()
{
    Quirks set;
    char err[200];
    char msg[300];
    if (s_scenarioQuirks[0] != '\0') {
        set = s_scenarioQuirkSet;
        strcpy(s_quirkSpec, s_scenarioQuirks);
    } else if (s_switchQuirks[0] != '\0') {
        if (!QuirksParse(s_switchQuirks, &set, err, sizeof err)) {
            sprintf(msg, "-quirks: %s\n", err);
            Fail(msg);
        }
        QuirksNormalise(s_switchQuirks, s_quirkSpec, sizeof s_quirkSpec);
    } else {
        QuirksParse("3.1c", &set, err, sizeof err);
    }
    g_quirks = set;
    s_quirkHash = QuirksHash(g_quirks);
}

void HarnessExit()
{
    if (HarnessTestMode())
        CheckFrameInputsDelivered();
    CloseCommands();
    if (HarnessTestMode() && s_blockScan)
        BlockScanWrite(strcmp(s_commit, "unknown") == 0 ? "-" : s_commit);
#if BT_ACCESS_LOG
    AccessLogFinish();
#endif
    if (!s_recordSwitch && !s_recordLine)
        return;
    char error[300];
    error[0] = '\0';
    if (!ReplayWrite(error, sizeof error)) {
        char text[360];
        sprintf(text, "%s: cannot write a replay file%s%s\n", s_recordSwitch ? "-record" : "testmode", error[0] == '\0' ? "" : ": ", error);
        Fail(text);
    }
}

#if BT_COVERAGE
static void __cdecl WriteCoverageProfile(void)
{
    __llvm_profile_initialize_file();
    __llvm_profile_write_file();
}
#endif

void HarnessInit(char* cmdLine)
{
#if BT_COVERAGE
    atexit(WriteCoverageProfile);
#endif
#if BT_ACCESS_LOG
    AccessLogInit();
#endif
    bool scanVerify = ParseBlockScanVerify(cmdLine);
    ParseBlockScan(cmdLine);
    if (s_blockScan)
        BlockScanEnable((unsigned)s_blockScan, scanVerify);
    InstallNativeSeams();
    ModulesHideSwitch(cmdLine);
    ParseQuirksSwitch(cmdLine);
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
        s_viewState = host_wall_seconds();
        ParseRecordSwitch(cmdLine);
        ResolveQuirks();
        ReplayInstall();
        return;
    }
    ParseTestDump(cmdLine);
    ParseTestParse(cmdLine);
    ParseTestPlan(cmdLine);
    ParseTestNumbers(cmdLine);
    ParseTestDisplay(cmdLine);
    ParseTestReplay(cmdLine);
    s_record = PrParseSwitch(cmdLine);
    ParseTestCommands(cmdLine);
    if (s_presentPath[0] != '\0' && (s_replayPath[0] != '\0' || s_record != 0 || s_replay != nullptr))
        Fail("testmode: -testpresent cannot be given with -testreplay, -testrecord or -testcommands\n");
    if ((s_feedPath[0] != '\0' || s_modulePath[0] != '\0') && s_presentPath[0] == '\0')
        Fail("testmode: -testfeed and -testmodule need -testpresent\n");
    if (s_feedPath[0] != '\0' && s_modulePath[0] != '\0')
        Fail("testmode: -testfeed and -testmodule cannot be given together\n");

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

    EnterHarnessTestMode();
    if (s_numbersOnly)
        RunNumbers(path);
    s_timingInit = host_time_counter();
    s_timingStartMs = host_time_ms();
    FILE* timingOn = fopen("timing.on", "rb");
    if (timingOn != nullptr) {
        fclose(timingOn);
        s_timing = 1;
    }
    ReadScenario(path);
    if (s_planSeat >= 0)
        s_localPlayer = s_planSeat;
    if (s_parseOnly) {
        char said[96];
        if (s_frontend || s_loadLine != 0)
            strcpy(said, "testmode: scenario accepted\n");
        else
            sprintf(said, "testmode: scenario accepted, local_player %d\n", s_localPlayer >= 0 ? s_localPlayer : DefaultLocalPlayer());
        host_log(said);
        host_exit(0);
    }
    MatchSetupRequest(s_matchSetup);
    ResolveQuirks();
    if (s_pathfinderHpa)
        g_seams.pathfinding = PathfindingHpaSeam();
    if (s_aiIdle)
        g_seams.ai = AiIdleSeam(g_seams.ai);
    ReplayInstall();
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
        sprintf(note, "testmode: allocations are filled with 0x%08x\n", (unsigned)GetMemSetValue());
        host_log(note);
    }
}

unsigned HarnessStepsPerFrame()
{
    return s_stepsPerFrame;
}

unsigned HarnessGameSeed(unsigned live)
{
    return HarnessTestMode() ? s_gameSeed : live;
}

unsigned HarnessCrtSeed(unsigned live)
{
    return HarnessTestMode() ? s_crtSeed : live;
}

int HarnessViewRand()
{
    s_viewDraws++;
    s_viewState = s_viewState * 214013 + 2531011;
    return (s_viewState >> 16) & 0x7fff;
}

static void SetupKey(FILE* f, const char* key, int value, int fallback)
{
    if (value != fallback)
        fprintf(f, "%s %d\n", key, value);
}

static void WriteSetupLog()
{
    const OptionsTable* t = ScenarioTable();
    int type = g_seams.mission->GetGameType();
    FILE* f = fopen("setup.txt", "wb");
    if (f == nullptr) {
        Fail("testmode: cannot write setup.txt\n");
        return;
    }
    fputs("# bt-setup 1\n", f);
    SetupKey(f, "game_type", type, 2);
    if (type == 1 && g_seams.mission->GetCampaignName() != nullptr)
        fprintf(f, "campaign %s\n", g_seams.mission->GetCampaignName());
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
    int firstHuman = -1;
    int highest = 0;
    for (int i = 0; i < MAX_PLAYERS; i++) {
        if (t->players[i].controller == 1 && firstHuman < 0)
            firstHuman = i;
        if (t->players[i].controller != 0)
            highest = i;
    }
    if (type != 1)
        SetupKey(f, "player_slots", g_game->playerCount, highest + 1);
    SetupKey(f, "local_player", g_game->localPlayer, firstHuman < 0 ? 0 : firstHuman);
    for (int i = 0; i < MAX_PLAYERS; i++) {
        const SkirmishPlayer* slot = &t->players[i];
        if (slot->controller == 0)
            continue;
        char key[32];
        fprintf(f, "player%d.controller %s\n", i, slot->controller == 1 ? "human" : "ai");
        int side = i % 2 < g_game->sides ? i % 2 : 0;
        if (slot->side != side && slot->side >= 0 && slot->side < g_game->sides)
            fprintf(f, "player%d.side %s\n", i, g_game->sideDefs[slot->side].name);
        sprintf(key, "player%d.team", i);
        SetupKey(f, key, slot->allyGroup, 5);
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

static void* s_loadEnded = nullptr;

void HarnessLoadBegins()
{
    if (!HarnessTestMode())
        return;
    s_loadEnded = host_event_create(1, 0);
    PrLoadBegins();
    DlSetMatch(0);
    if (s_loadLine != 0)
        return;
    if (s_frontend)
        strcpy(s_map, ScenarioTable()->mapName);
    WriteSetupLog();
}

static struct {
    unsigned tail;
    unsigned used;
    unsigned dropped;
    unsigned highWater;
    SimEvent slot;
} s_loadRadar;

int __stdcall HarnessLoadRadarBegin()
{
    if (!HarnessTestMode() || s_frontend || s_loadLine == 0 || !PrRecording())
        return 0;
    SimEventQueue& q = SimEvents();
    SimRadarArena& arena = SimCapture();
    s_loadRadar.tail = q.tail;
    s_loadRadar.used = arena.used;
    s_loadRadar.dropped = arena.dropped;
    s_loadRadar.highWater = arena.highWater;
    s_loadRadar.slot = q.records[q.tail % SIM_EVENT_CAPACITY];
    return 1;
}

void __stdcall HarnessLoadRadarEnd()
{
    SimEventQueue& q = SimEvents();
    SimRadarArena& arena = SimCapture();
    const unsigned tail = s_loadRadar.tail;
    if (q.tail == tail + 1 && arena.used > s_loadRadar.used) {
        const unsigned char* at = arena.bytes + q.records[tail % SIM_EVENT_CAPACITY].args[0];
        const RadarDrawCapture* head = (const RadarDrawCapture*)at;
        unsigned size = (unsigned)sizeof(RadarDrawCapture) + head->unitCount * (unsigned)sizeof(RadarUnitCapture) +
                        head->projectileCount * (unsigned)sizeof(RadarProjectileCapture);
        HarnessViewRadar(SIM_EVENT_RADAR_UNITS, 0, at, size);
    }
    memset(arena.bytes + s_loadRadar.used, 0, arena.used - s_loadRadar.used);
    arena.used = s_loadRadar.used;
    arena.dropped = s_loadRadar.dropped;
    arena.highWater = s_loadRadar.highWater;
    q.records[tail % SIM_EVENT_CAPACITY] = s_loadRadar.slot;
    q.tail = tail;
}

void HarnessLoadEnded()
{
    if (s_planOnly) {
        char* line = s_planText;
        while (line < s_planText + s_planUsed) {
            char* end = strchr(line, '\n');
            *end = '\0';
            char said[600];
            sprintf(said, "plan: %s\n", line);
            host_log(said);
            line = end + 1;
        }
        host_log("plan: done\n");
        host_exit(0);
    }
    if (HarnessTestMode())
        DisplayLogOwnData();
    if (HarnessTestMode() && s_loadLine != 0)
        strcpy(s_map, ScenarioTable()->mapName);
    if (HarnessTestMode() && !s_frontend)
        PrMatchLoaded(s_map, s_loadLine != 0, s_loadLine != 0 ? g_game->scrollX : 0, s_loadLine != 0 ? g_game->scrollY : 0,
                      (int)g_game->difficulty, (int)g_game->players_1b63[g_game->playerIndex].info.get()->side);
    if (HarnessTestMode() && !s_frontend && s_loadLine != 0 && PrRecording()) {
        static ViewPageBit bits[5002];
        unsigned count = ViewPageBits(bits, 5001);
        PrSetPageBits(bits, count > 5001 ? 5002 : count);
    }
    if (s_loadEnded != nullptr)
        host_event_set(s_loadEnded);
}

int HarnessAwaitLoadAndEndFrame()
{
    if (s_loadEnded == nullptr)
        return 0;
    host_event_wait(s_loadEnded, HOST_WAIT_FOREVER);
    return 1;
}

void HarnessStartSkirmish()
{
    if (!HarnessTestMode() || s_started)
        return;
    s_started = 1;
    if (s_screenLine != 0) {
        g_game->width_37f1b = s_screenWidth;
        g_game->height_37f1f = s_screenHeight;
    }
    if (s_frontend) {
        g_game->cmdlineSkipIntroMovie = 1;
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
    if (g_seams.mission->GetGameType() != 3)
        g_game->netGameFlags_2a44.bits.b3 = 1;
    g_game->gui.hotGadgetIndex = -1;
    Sound* sound = (Sound*)g_game->sound;
    sound->trackCount = 0;
    sound->currentTrack = 0;
    sound->dataTrack = 1;
}

static void UiEndOfTick();

static void RoundTripBlock()
{
    unsigned char* old = (unsigned char*)SimBlockBase();
    unsigned int size = SimBlockSize();
    unsigned char* copy = (unsigned char*)host_mem_alloc(size);
    if (copy == nullptr || old == nullptr) {
        Fail("testmode: no block or no memory for the roundtrip copy of it\n");
        return;
    }
    memcpy(copy, old, size);
    if (ModulesMemory()->base != nullptr) {
        memset(old, 0xcd, size);
        memcpy(old, copy, size);
    } else {
        void* fresh = SimBlockNew(size);
        if (fresh == nullptr) {
            Fail("testmode: no memory for the roundtrip block\n");
            return;
        }
        memcpy(fresh, copy, size);
        memset(old, 0xcd, size);
        SimBlockAttach(fresh, true);
        host_mem_release(old);
    }
    host_mem_free(copy);
}

static void VisitSharePackets();
static void WriteTickRow();
static void WriteViewRow();

static void FinishRun(bool early, const char* last)
{
    char msg[100];
    CheckFrameInputsDelivered();
    if (s_trace != NULL)
        fclose(s_trace);
    CloseCommands();
    if (s_dump != NULL)
        fclose(s_dump);
    if (s_sound != nullptr)
        fclose(s_sound);
    if (s_events != nullptr)
        fclose(s_events);
    s_events = nullptr;
    if (s_ui != nullptr)
        fclose(s_ui);
    s_ui = nullptr;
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
    s_sound = nullptr;
    if (s_blockScan)
        BlockScanWrite(strcmp(s_commit, "unknown") == 0 ? "-" : s_commit);
    host_log(last);
    MatchSetup setup = MatchSetupCurrent();
    if (setup.blockBytes != kSimBlockBytes || setup.searchSteps != 0) {
        sprintf(msg, "testmode: match setup block_bytes %u search_steps %u\n", setup.blockBytes, setup.searchSteps);
        host_log(msg);
    }
    char replayError[300];
    replayError[0] = '\0';
    if (!ReplayWrite(replayError, sizeof replayError)) {
        char text[360];
        sprintf(text, "testmode: cannot write a replay file%s%s\n", replayError[0] == '\0' ? "" : ": ", replayError);
        Fail(text);
    }
#if BT_ACCESS_LOG
    AccessLogFinish();
#endif
    host_exit(0);
}

extern const OrderTableEntry g_readyOrder[1];

static void FailLoadData(const char* what, unsigned index)
{
    char msg[120];
    sprintf(msg, "testmode: load data: %s %u does not resolve to its native copy\n", what, index);
    Fail(msg);
}

static char s_modelStems[4096][40];
static const void* s_modelPointers[4096];
static unsigned s_modelCount;

void HarnessNoteModel(const char* path, const void* model)
{
    if (!LoadDataAttached() || s_modelCount >= 4096)
        return;
    const char* base = path;
    for (const char* p = path; *p != '\0'; p++)
        if (*p == '\\' || *p == '/')
            base = p + 1;
    unsigned n = 0;
    while (base[n] != '\0' && base[n] != '.' && n < sizeof s_modelStems[0] - 1) {
        s_modelStems[s_modelCount][n] = base[n];
        n++;
    }
    s_modelStems[s_modelCount][n] = '\0';
    s_modelPointers[s_modelCount++] = model;
}

static bool IsLoadedModelNamed(const char* stem, const void* model)
{
    for (unsigned i = 0; i < s_modelCount; i++)
        if (s_modelPointers[i] == model && (stem == nullptr || _stricmp(s_modelStems[i], stem) == 0))
            return true;
    return false;
}

static void CheckModelAddress(const char* what, unsigned index, unsigned address, const char* stem)
{
    if (LoadDataIsOwn(address))
        return;
    void* native = LoadNative(address);
    if (native == nullptr || LoadAddress(native) != address || !IsLoadedModelNamed(stem, native))
        FailLoadData(what, index);
}

static const OrderTableEntry* NativeOrderNamed(const char* name)
{
    const OrderTableEntry* tables[4] = { g_readyOrder, g_unitOrders, g_groundOrders, g_vtolOrders };
    const unsigned counts[4] = { 1, 23, 22, 22 };
    for (int t = 0; t < 4; t++)
        for (unsigned i = 0; i < counts[t]; i++)
            if (_strcmpi(tables[t][i].name, name) == 0)
                return &tables[t][i];
    return nullptr;
}

static void CheckLoadData()
{
    static bool modelsChecked;
    static bool pieceChecked;
    if (!LoadDataAttached())
        return;
    if (!modelsChecked) {
        modelsChecked = true;
        for (unsigned u = 1; u < g_game->unitDefCount; u++)
            CheckModelAddress("unit model", u, (unsigned)((void**)g_game->types.get())[u], g_game->defs[u].objectname);
        for (int f = 0; f < g_game->featureCount; f++)
            if (!g_game->features[f].noobject)
                CheckModelAddress("feature model", (unsigned)f, (unsigned)g_game->features[f].object, nullptr);
        for (unsigned w = 0; w < 256; w++)
            if (g_game->weapons[w].modelName[0] != 0)
                CheckModelAddress("weapon model", w, (unsigned)g_game->weapons[w].model, g_game->weapons[w].modelName);
        unsigned count = (unsigned)g_missionOrderTableVec.Size();
        if (count != 68)
            FailLoadData("order type count", count);
        for (unsigned i = 0; i < count; i++) {
            const OrderTableEntry& entry = g_missionOrderTableVec[i];
            const OrderTableEntry* native = NativeOrderNamed(OrderTypeName(entry));
            if (native == nullptr || strcmp(native->name, OrderTypeName(entry)) != 0 || strcmp(native->value, OrderTypeValue(entry)) != 0)
                FailLoadData("order type", i);
        }
    }
    if (!pieceChecked) {
        Unit* units = g_game->units.get();
        for (unsigned i = 0; units != nullptr && i < g_game->poolCount && !pieceChecked; i++) {
            ModelState* state = units[i].unitDefIndex != 0 ? (ModelState*)units[i].state.get() : nullptr;
            if (state == nullptr || state->count <= 0)
                continue;
            for (int p = 0; p < state->count; p++)
                {
                void* node = LoadNative((unsigned)state->pieces[p].object);
                if (node == nullptr || LoadAddress(node) != (unsigned)state->pieces[p].object)
                    FailLoadData("piece object", (unsigned)p);
            }
            pieceChecked = true;
        }
    }
}

void HarnessAfterStep()
{
    s_recordPhase = -1;
    s_displaySteps++;
#if BT_ACCESS_LOG
    AccessLogScope accessWindow(ACCESS_WINDOW_OFF, ACCESS_WINDOW_PRESENTATION);
#endif
    if (HarnessTestMode())
        s_lastTick = (unsigned)g_game->ticks;
    if (HarnessTestMode() && s_timing)
        TimingStepEnd((unsigned)g_game->ticks);
    if (HarnessTestMode() && s_trace != nullptr) {
        VisitSharePackets();
        WriteTickRow();
        WriteViewRow();
    }
    if (HarnessTestMode()) {
        for (int i = 0; i < s_roundTripCount; i++) {
            if ((unsigned)g_game->ticks == s_roundTrips[i])
                RoundTripBlock();
        }
    }
    if (HarnessTestMode() && s_blockScan)
        BlockScanTick((unsigned)g_game->ticks, s_ticks);
    if (HarnessTestMode() && s_saveLine != 0 && (unsigned)g_game->ticks == s_saveTick) {
        char directory[] = "savegame";
        char path[] = "savegame\\harness.sav";
        char description[] = "Harness save";
        MakeDirectoryPath(directory);
        SaveGameFile(path, description, 0x29a);
        FILE* options = fopen(s_optionsPath, "wb");
        int written = options != nullptr && fwrite(&s_savedOptions, sizeof s_savedOptions, 1, options) == 1;
        if (options != nullptr && fclose(options) != 0)
            written = 0;
        if (!written) {
            char msg[100];
            sprintf(msg, "testmode: cannot write %s\n", s_optionsPath);
            Fail(msg);
        }
    }
    if (!HarnessTestMode())
        return;
    ModulesCheckStatics((unsigned)g_game->ticks);
    CheckLoadData();
    UiEndOfTick();
    int gameOver = (g_game->endGameFlags & 4) != 0 || g_game->endGameVictory != 0;
    if (!gameOver && (unsigned)g_game->ticks < s_ticks) {
        s_interfaceOpen = true;
        return;
    }
    if (gameOver && s_afterEndLine != 0) {
        s_interfaceOpen = true;
        s_matchOver = true;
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

#include "trace_schema.h"

#include "../state/game_rand.h"

enum {
    GAME_PLAYERS = 0x1b63,
    GAME_WEAPONS = 0x2cf3,
    GAME_PROJECTILE_COUNT = 0x141f3,
    GAME_PROJECTILES = 0x141f7,
    GAME_SPOT_ENTRIES = 0x1420b,
    GAME_SPOT_USED_HEAD = 0x14213,
    GAME_SPOT_REST_HEAD = 0x14217,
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
    MOVECLASS_STRIDE = sizeof(MovementClass),
    MOVECLASS_RECORD = 0x20,
    MOVECLASS_DEFINITION = 0x10,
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
    PLAYER_ALLIED = 0x108,
    AI_CENTRE = 0x35,
    AI_CENTRE_SIZE = 12,
    PLAYER_SQUADS = 0x78,
    PLAYER_ECON = 0xec,
    SQUAD_TIMERS = 10,
    MANAGER_TIMERS = 0x11,
    MANAGER_SCOUT_TIMER = 8,
    SQUAD_SCOUT = 8,
    SCRIPT_SET_UNIT_VALUE_SLOT = 16,
    SCRIPT_VALUE_YARD_OPEN = 18,
    PACKET_UNIT_DEATH = 12,
    PACKET_UNIT_DEATH_SIZE = 11,
    SQUAD_COUNT = 10,
    SQUAD_STRIDE = 0x20,
    SQUAD_ITEMS = 0x10,
    GAME_CONDITIONS = 0x391ed,
    GAME_MISSION = 0x391e9,
    CONDITIONS_VICTORY = 0x0,
    CONDITIONS_VICTORY_COUNT = 0x40,
    CONDITIONS_DEFEAT = 0x44,
    CONDITIONS_DEFEAT_COUNT = 0x84,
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


static unsigned char* MoveClasses()
{
    return (unsigned char*)g_movementClasses.entries;
}

typedef Ref<unsigned char> SimView_g_explodedPieces[EXPLODED_SLOTS];
#undef g_explodedPieces
#define g_explodedPieces (*reinterpret_cast<SimView_g_explodedPieces*>(&Sim().g_explodedPieces))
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
typedef Ref<unsigned char> SimView_g_playerAI[MAX_PLAYERS];
#undef g_playerAI
#define g_playerAI (*reinterpret_cast<SimView_g_playerAI*>(&Sim().g_playerAI))

static const char* const s_phaseNames[9] = { "net", "units", "projectiles", "explosions", "players", "features",
                                             "wind", "meteors", "world" };
static const char* const s_targetNames[] = { "", "heap", "unit", "player", "unitdef", "weapondef", "projectile",
                                             "feature", "piece", "rec", "node", "moveclass", "order", "orderfx", "link" };

static int s_dumpNow = 0;

static void FormatPath(char* out, const char* format, ...)
{
    va_list args;
    out[0] = '\0';
    if (!s_dumpNow)
        return;
    va_start(args, format);
    vsprintf(out, format, args);
    va_end(args);
}
static unsigned s_traceTick = 0;
static const char* s_tracePhase = "";
static unsigned long long s_hash = 0;

static unsigned char* GameAt(unsigned offset)
{
    return (unsigned char*)g_game + offset;
}

static unsigned GameU32(unsigned offset)
{
    return *(unsigned*)GameAt(offset);
}

static unsigned RefAbs(unsigned stored)
{
    return stored == 0 ? 0 : (unsigned)SimBlockBase() + stored;
}

static unsigned GameRef(unsigned offset)
{
    return RefAbs(GameU32(offset));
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

static const unsigned long long kHashOffset = 0xcbf29ce484222325ull;
static const unsigned long long kHashPrime = 0x100000001b3ull;

static unsigned long long HashWords(unsigned long long h, const unsigned char* p, unsigned words)
{
    while (words > 0) {
        unsigned long long word;
        memcpy(&word, p, 8);
        h = (h ^ word) * kHashPrime;
        p += 8;
        words--;
    }
    return h;
}

static void HashBuf(const unsigned char* p, unsigned n)
{
    unsigned long long h = HashWords(s_hash, p, n / 8);
    p += n & ~7u;
    n &= 7;
    while (n > 0) {
        h = (h ^ *p++) * kHashPrime;
        n--;
    }
    s_hash = h;
}

static void HashU32(unsigned v)
{
    unsigned long long h = s_hash;
    h = (h ^ (v & 0xff)) * kHashPrime;
    h = (h ^ ((v >> 8) & 0xff)) * kHashPrime;
    h = (h ^ ((v >> 16) & 0xff)) * kHashPrime;
    s_hash = (h ^ (v >> 24)) * kHashPrime;
}

static void HashByte(unsigned char v)
{
    s_hash = (s_hash ^ v) * kHashPrime;
}

static void Resolve(unsigned blockBase, unsigned p, bool isRef, int target, unsigned* tag, unsigned* index)
{
    unsigned base = 0;
    unsigned stride = 1;
    unsigned count = 0;
    *tag = 0;
    *index = 0;
    if (p == 0)
        return;
    if (isRef)
        p += blockBase;
    *tag = TT_HEAP;
    switch (target) {
    case TT_UNIT:
        base = GameRef(GAME_UNITS);
        stride = UNIT_STRIDE;
        count = *(unsigned short*)GameAt(GAME_POOL_COUNT);
        break;
    case TT_PLAYER:
        base = (unsigned)GameAt(GAME_PLAYERS);
        stride = PLAYER_STRIDE;
        count = PLAYER_SLOTS;
        break;
    case TT_UNITDEF:
        base = GameRef(GAME_DEFS);
        stride = UNITDEF_STRIDE;
        count = GameU32(GAME_DEF_COUNT);
        break;
    case TT_WEAPONDEF:
        base = (unsigned)GameAt(GAME_WEAPONS);
        stride = WEAPONDEF_STRIDE;
        count = 256;
        break;
    case TT_PROJECTILE:
        base = GameRef(GAME_PROJECTILES);
        stride = PROJECTILE_STRIDE;
        count = GameU32(GAME_PROJECTILE_COUNT);
        break;
    case TT_FEATURE:
        base = GameRef(GAME_FEATURES);
        stride = FEATURE_STRIDE;
        count = GameU32(GAME_FEATURE_COUNT);
        break;
    case TT_PIECE:
        base = (unsigned)GameAt(GAME_PIECES);
        stride = PIECE_STRIDE;
        count = PIECE_COUNT;
        break;
    case TT_REC:
        if (p == GameRef(GAME_SPATIAL_OVERFLOW)) {
            *tag = TT_REC;
            *index = 0xffffffff;
            return;
        }
        base = GameRef(GAME_SPATIAL_CELLS);
        stride = REC_STRIDE;
        count = GameU32(GAME_SPATIAL_COUNT);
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

static void HashPointer(unsigned p, int target, bool isRef = false)
{
    unsigned tag;
    unsigned index;
    Resolve((unsigned)SimBlockBase(), p, isRef, target, &tag, &index);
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
    if (f->kind == TF_POINTER || f->kind == TF_REF)
        HashPointer(*(const unsigned*)(base + f->offset), f->target, f->kind == TF_REF);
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
    if (f->kind == TF_POINTER || f->kind == TF_REF) {
        unsigned tag;
        unsigned index;
        Resolve((unsigned)SimBlockBase(), *(const unsigned*)p, f->kind == TF_REF, f->target, &tag, &index);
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
    unsigned char* units = (unsigned char*)GameRef(GAME_UNITS);
    unsigned count = *(unsigned short*)GameAt(GAME_POOL_COUNT);
    char path[64];
    HashByte(1);
    for (unsigned i = 0; units != NULL && i < count; i++) {
        unsigned char* u = units + i * UNIT_STRIDE;
        if (*(unsigned short*)(u + 0xa6) == 0)
            continue;
        HashU32(i);
        FormatPath(path, "units[%u]", i);
        VisitElement(path, u, &kUnitTable);
    }
    EndSection();
}

static void VisitProjectiles()
{
    unsigned char* projectiles = (unsigned char*)GameRef(GAME_PROJECTILES);
    unsigned count = GameU32(GAME_PROJECTILE_COUNT);
    char path[64];
    HashByte(2);
    for (unsigned i = 0; projectiles != NULL && i < count; i++) {
        unsigned char* p = projectiles + i * PROJECTILE_STRIDE;
        if (*(unsigned short*)(p + 0x69) & 2)
            continue;
        HashU32(i);
        FormatPath(path, "projectiles[%u]", i);
        VisitElement(path, p, &kProjectileTable);
    }
    EndSection();
}

static unsigned ReadRefAt(unsigned p, unsigned offset);

static void VisitPlayers()
{
    char path[64];
    HashByte(6);
    for (unsigned i = 0; i < PLAYER_SLOTS; i++) {
        HashU32(i);
        FormatPath(path, "players[%u]", i);
        VisitElement(path, GameAt(GAME_PLAYERS) + i * PLAYER_STRIDE, &kPlayerTable);
    }
    EndSection();
}

static void VisitFeatures()
{
    unsigned char* entries = (unsigned char*)GameRef(GAME_SPOT_ENTRIES);
    unsigned char list[SPOT_CAPACITY];
    unsigned featureCount = GameU32(GAME_FEATURE_COUNT);
    unsigned char* defs = (unsigned char*)GameRef(GAME_FEATURES);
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
            FormatPath(path, "features[%u]", i);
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
        const unsigned char* address = (const unsigned char*)g->address;
#ifdef TRACE_SIM_BASE
        if (g->relative)
            address = TRACE_SIM_BASE + (size_t)g->address;
#endif
        if (g->kind == TF_POINTER || g->kind == TF_REF)
            HashPointer(*(const unsigned*)address, g->target, g->kind == TF_REF);
        else
            HashBuf(address, g->size);
        if (s_dumpNow) {
            sprintf(path, "%s.%s", prefix, g->name);
            DumpPrefix(path);
            DumpValue(address, &f);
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

static void VisitPointer(const char* path, unsigned value, int target, bool isRef = false)
{
    TraceField f;
    HashPointer(value, target, isRef);
    if (s_dumpNow) {
        f.name = "";
        f.offset = 0;
        f.size = 4;
        f.kind = isRef ? TF_REF : TF_POINTER;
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

static void VisitGameScalarFields()
{
    for (unsigned k = 0; k < kGameScalarFieldCount; k++) {
        const TraceField* f = &kGameScalarFields[k];
        if (f->offset != offsetof(Game, endGameFlags)) {
            VisitFieldList("game", GameAt(0), f, 1);
            continue;
        }
        unsigned short merged = (unsigned short)(g_game->endGameFlags | (g_game->endGameVictory != 0 ? 0x10 : 0));
        TraceField local = *f;
        local.offset = 0;
        char path[96];
        HashField((const unsigned char*)&merged, &local);
        if (s_dumpNow) {
            sprintf(path, "game.%s", f->name);
            DumpPrefix(path);
            DumpValue((const unsigned char*)&merged, &local);
        }
    }
}

static void VisitGameScalars()
{
    HashByte(10);
    VisitGameScalarFields();
    VisitGlobalList("game", kScalarGlobals, kScalarGlobalsCount);
    EndSection();
}

enum { CELL_CHUNK = 8 };

static void NormaliseCell(unsigned char* c)
{
    unsigned feature = c[CELL_FEATURE] | (c[CELL_FEATURE + 1] << 8);
    c[CELL_FLAGS] &= (unsigned char)~(CELL_FLAGS_DRAW_MARK | CELL_FLAGS_UNUSED);
    if (feature >= 0xfffb && feature != 0xfffe)
        c[CELL_SPOT] = c[CELL_SPOT + 1] = 0;
}

static void VisitMapCells()
{
    unsigned char* cells = (unsigned char*)GameRef(GAME_CELLS);
    unsigned n = MapCellCount();
    HashByte(11);
    VisitValue("cells.count", n, 4);
    if (cells != NULL && !s_dumpNow) {
        unsigned char chunk[CELL_CHUNK * CELL_STRIDE];
        unsigned i = 0;
        for (; i + CELL_CHUNK <= n; i += CELL_CHUNK) {
            memcpy(chunk, cells + (size_t)i * CELL_STRIDE, sizeof chunk);
            for (unsigned k = 0; k < CELL_CHUNK; k++)
                NormaliseCell(chunk + k * CELL_STRIDE);
            s_hash = HashWords(s_hash, chunk, sizeof chunk / 8);
        }
        memcpy(chunk, cells + (size_t)i * CELL_STRIDE, (size_t)(n - i) * CELL_STRIDE);
        for (unsigned k = 0; i + k < n; k++)
            NormaliseCell(chunk + k * CELL_STRIDE);
        HashBuf(chunk, (n - i) * CELL_STRIDE);
    } else if (cells != NULL) {
        unsigned char* copy = (unsigned char*)malloc((size_t)CELL_STRIDE * n);
        if (copy == NULL)
            Fail("testmode: out of memory hashing the map cells\n");
        memcpy(copy, cells, (size_t)CELL_STRIDE * n);
        for (unsigned i = 0; i < n; i++)
            NormaliseCell(copy + i * CELL_STRIDE);
        VisitBlob("cells", 0, copy, CELL_STRIDE, n);
        free(copy);
    }
    EndSection();
}

static void VisitVisibility()
{
    unsigned char* mask = (unsigned char*)GameRef(GAME_VISIBILITY);
    unsigned entries = MapCellCount() / 4;
    HashByte(12);
    VisitValue("visibility.count", entries, 4);
    if (mask != NULL)
        VisitBlob("visibility", 0, mask, 2, entries);
    EndSection();
}

static unsigned ReadRefAt(unsigned p, unsigned offset);

static void VisitExplored()
{
    char path[64];
    HashByte(13);
    for (unsigned who = 0; who < MAX_PLAYERS; who++) {
        unsigned char* player = GameAt(GAME_PLAYERS) + who * PLAYER_STRIDE;
        unsigned char* cells = (unsigned char*)ReadRefAt((unsigned)player, PLAYER_EXPLORED);
        unsigned size = *(unsigned*)(player + PLAYER_EXPLORED_SIZE);
        if (cells == NULL || size > EXPLORED_LIMIT)
            size = 0;
        FormatPath(path, "players[%u].explored", who);
        VisitValue(path, size, 4);
        if (size != 0)
            VisitBlob(path, 0, cells, 1, size);
    }
    EndSection();
}

static void VisitSpatial()
{
    unsigned char* recs = (unsigned char*)GameRef(GAME_SPATIAL_CELLS);
    unsigned count = GameU32(GAME_SPATIAL_COUNT);
    unsigned char* overflow = (unsigned char*)GameRef(GAME_SPATIAL_OVERFLOW);
    char path[64];
    HashByte(14);
    VisitValue("spatial.width", GameU32(GAME_SPATIAL_WIDTH), 4);
    VisitValue("spatial.height", GameU32(GAME_SPATIAL_HEIGHT), 4);
    if (recs == NULL || count > REC_LIMIT)
        count = 0;
    VisitValue("spatial.count", count, 4);
    for (unsigned r = 0; r < count; r++) {
        FormatPath(path, "spatial[%u]", r);
        VisitElement(path, recs + r * REC_STRIDE, &kRecTable);
    }
    HashByte(overflow != NULL);
    if (overflow != NULL)
        VisitElement("spatial.overflow", overflow, &kRecTable);
    EndSection();
}

static int s_writerOpen = 0;
static char s_writerRecord[64];
static unsigned char s_writerRun[256];
static unsigned s_writerRunLength = 0;
static int s_writerRunLeft = 0;

static unsigned long long s_writerKept = 0;
static int s_writerDumpOnly = 0;
static int s_writerSection = 0;

static void WriterEndRecord()
{
    if (s_writerOpen) {
        EndSection();
        if (s_writerDumpOnly)
            s_hash = s_writerKept;
        s_writerOpen = 0;
    }
}

static void WriterAdd(const unsigned char* p, unsigned n)
{
    if (s_writerRunLeft > 0 && s_writerRunLength + n <= sizeof s_writerRun) {
        memcpy(s_writerRun + s_writerRunLength, p, n);
        s_writerRunLength += n;
        if (--s_writerRunLeft == 0) {
            HashBuf(s_writerRun, s_writerRunLength);
            s_writerRunLength = 0;
        }
        return;
    }
    HashBuf(p, n);
}

static void WriterPath(char* out, const char* field, int index)
{
    char leaf[96];
    sprintf(leaf, field, (unsigned)index);
    sprintf(out, "%s.%s", s_writerRecord, leaf);
}

static void __stdcall WriterBegin(int section, const char* name)
{
    WriterEndRecord();
    s_writerDumpOnly = section != 24 && section != 25;
    s_writerSection = section;
    s_writerKept = s_hash;
    HashByte((unsigned char)section);
    strncpy(s_writerRecord, name, sizeof s_writerRecord - 1);
    s_writerRecord[sizeof s_writerRecord - 1] = '\0';
    s_writerRunLeft = 0;
    s_writerRunLength = 0;
    s_writerOpen = 1;
}

static void __stdcall WriterInt(const char* field, int index, int size, unsigned int value)
{
    if (s_writerDumpOnly && !s_dumpNow)
        return;
    WriterAdd((const unsigned char*)&value, (unsigned)size);
    if (s_dumpNow && field != nullptr) {
        char path[160];
        WriterPath(path, field, index);
        DumpPrefix(path);
        fprintf(s_dump, "0x%0*x\n", size * 2, size == 4 ? value : value & ((1u << (size * 8)) - 1));
    }
    if (s_dumpNow && s_writerSection == 46 && field != nullptr && strcmp(field, "class") == 0 && value == COND_UNKNOWN) {
        char msg[128];
        sprintf(msg, "testmode: unknown mission condition at %s\n", s_writerRecord);
        Fail(msg);
    }
}

static void __stdcall WriterBytes(const char* field, int index, const void* data, int size)
{
    if (s_writerDumpOnly && !s_dumpNow)
        return;
    WriterAdd((const unsigned char*)data, (unsigned)size);
    if (s_dumpNow && field != nullptr) {
        char path[160];
        WriterPath(path, field, index);
        DumpPrefix(path);
        fputs("hex:", s_dump);
        for (int b = 0; b < size; b++)
            fprintf(s_dump, "%02x", ((const unsigned char*)data)[b]);
        fputc('\n', s_dump);
    }
}

static void __stdcall WriterHandle(const char* field, int index, int kind, unsigned int value)
{
    unsigned tag = 0;
    unsigned id = 0;
    if (kind == STATE_HANDLE_OWN) {
        if (value != STATE_NO_INDEX) {
            tag = TT_NODE;
            id = value;
        }
    } else {
        Resolve((unsigned)SimBlockBase(), value, true, kind, &tag, &id);
    }
    HashByte((unsigned char)tag);
    HashU32(id);
    if (s_dumpNow && field != nullptr) {
        char path[160];
        WriterPath(path, field, index);
        DumpPrefix(path);
        if (tag == 0)
            fputs("null", s_dump);
        else if (tag == TT_HEAP)
            fputs("heap", s_dump);
        else
            fprintf(s_dump, "%s:%u", s_targetNames[tag], id);
        fputc('\n', s_dump);
    }
}

static void __stdcall WriterRun(int count)
{
    s_writerRunLeft = count;
    s_writerRunLength = 0;
}

static const StateWriter s_stateWriter = { WriterBegin, WriterInt, WriterBytes, WriterHandle, WriterRun };

static void VisitModuleState()
{
    if (!s_dumpNow)
        return;
    unsigned long long kept = s_hash;
    s_writerOpen = 0;
    g_seams.pathfinding->WriteState(&s_stateWriter);
    g_seams.economy->WriteState(&s_stateWriter);
    g_seams.ai->WriteState(&s_stateWriter);
    g_seams.weapons->WriteState(&s_stateWriter);
    g_seams.orders->WriteState(&s_stateWriter);
    g_seams.movement->WriteState(&s_stateWriter);
    g_seams.map->WriteState(&s_stateWriter);
    g_seams.players->WriteState(&s_stateWriter);
    g_seams.scripts->WriteState(&s_stateWriter);
    WriterEndRecord();
    s_hash = kept;
}

static PathResults s_pathResults;
static bool s_pathResultsLost;

void __stdcall HarnessPathEvent(const PathfindingEventHeader* event, unsigned int size, const PathPoint* points, int capacity)
{
    if (!HarnessTestMode() || s_trace == nullptr)
        return;
    if (!PathResultsAdd(&s_pathResults, event, size, points, capacity))
        s_pathResultsLost = true;
}

static void VisitPathResults()
{
    if (s_pathResultsLost)
        Fail("testmode: no memory for the path results\n");
    for (unsigned k = 0; k < s_pathResults.count; k++) {
        PathResult* r = &s_pathResults.items[k];
        Resolve((unsigned)SimBlockBase(), r->unitRef, true, TT_UNIT, &r->unitTag, &r->unitId);
    }
    if (!s_dumpNow)
        return;
    char path[64];
    DumpPrefix("results.count");
    fprintf(s_dump, "0x%08x\n", s_pathResults.count);
    for (unsigned k = 0; k < s_pathResults.count; k++) {
        const PathResult* r = &s_pathResults.items[k];
        static const char* const kNames[] = { "kind", "status", "tick", "count" };
        const unsigned values[] = { (unsigned)r->kind, (unsigned)r->status, r->tick, (unsigned)r->count };
        for (int f = 0; f < 4; f++) {
            sprintf(path, "results[%u].%s", k, kNames[f]);
            DumpPrefix(path);
            fprintf(s_dump, "0x%08x\n", values[f]);
            if (f != 1)
                continue;
            sprintf(path, "results[%u].unit", k);
            DumpPrefix(path);
            if (r->unitTag == 0)
                fputs("null", s_dump);
            else if (r->unitTag == TT_HEAP)
                fputs("heap", s_dump);
            else
                fprintf(s_dump, "%s:%u", s_targetNames[r->unitTag], r->unitId);
            fputc('\n', s_dump);
        }
        sprintf(path, "results[%u].points", k);
        DumpPrefix(path);
        fputs("hex:", s_dump);
        const unsigned char* bytes = (const unsigned char*)r->points;
        for (unsigned b = 0; b < r->delivered * sizeof(PathPoint); b++)
            fprintf(s_dump, "%02x", bytes[b]);
        fputc('\n', s_dump);
    }
}

static_assert(TRACE_EVENT_MAX_BYTES == EVENT_RESULT_BYTES, "the largest event payload is the size of a recorded event");
static_assert(TRACE_EVENT_MAX_REFS <= EVENT_RESULT_REFS, "a recorded event holds the unit refs of its kind");

struct EventSection {
    const TraceEventModule* module;
    EventResults results;
    bool lost;
};

enum { ES_ECONOMY, ES_WIND_METEORS, ES_FEATURES, ES_TARGETING, ES_LOS_RADAR, ES_MAP, ES_PLAYERS, ES_AI, ES_WEAPONS, ES_ORDERS, ES_MOVEMENT, ES_UNITS, ES_SCRIPTS, ES_COUNT };

static EventSection s_eventSections[ES_COUNT] = {
    { &kEconomyEvents },  { &kWindMeteorsEvents }, { &kFeaturesEvents }, { &kTargetingEvents }, { &kLosRadarEvents },
    { &kMapEvents },      { &kPlayersEvents },     { &kAiEvents },       { &kWeaponsEvents },
    { &kOrdersEvents },   { &kMovementEvents },   { &kUnitsEvents },    { &kScriptsEvents },
};

static const TraceEventKind* FindEventKind(const TraceEventModule* module, int kind)
{
    for (unsigned k = 0; k < module->kindCount; k++)
        if (module->kinds[k].kind == kind)
            return &module->kinds[k];
    return nullptr;
}

static void RecordEvent(int index, const void* event, unsigned int size, int outcome)
{
    if (!HarnessTestMode() || s_trace == nullptr)
        return;
    EventSection* section = &s_eventSections[index];
    char message[120];
    if (size < sizeof(int) || size > EVENT_RESULT_BYTES) {
        sprintf(message, "testmode: a %s event is not between 4 and %d bytes\n", section->module->prefix, EVENT_RESULT_BYTES);
        Fail(message);
    }
    int kind = *(const int*)event;
    if (FindEventKind(section->module, kind) == nullptr) {
        sprintf(message, "testmode: a %s event has the unknown kind %d\n", section->module->prefix, kind);
        Fail(message);
    }
    if (EventResultsAdd(&section->results, event, size, outcome) == EVENT_RESULT_NO_MEMORY)
        section->lost = true;
}

void __stdcall HarnessEconomyEvent(const EconomyEventHeader* event, unsigned int size, int outcome)
{
    RecordEvent(ES_ECONOMY, event, size, outcome);
}

void __stdcall HarnessFeaturesEvent(const FeaturesEventHeader* event, unsigned int size, int outcome)
{
    RecordEvent(ES_FEATURES, event, size, outcome);
}

void __stdcall HarnessTargetingEvent(const TargetingEventHeader* event, unsigned int size, int outcome)
{
    RecordEvent(ES_TARGETING, event, size, outcome);
}

void __stdcall HarnessLosRadarEvent(const LosRadarEventHeader* event, unsigned int size, int outcome)
{
    RecordEvent(ES_LOS_RADAR, event, size, outcome);
}

void __stdcall HarnessMapEvent(const MapEventHeader* event, unsigned int size, int outcome)
{
    RecordEvent(ES_MAP, event, size, outcome);
}

void __stdcall HarnessPlayersEvent(const PlayersEventHeader* event, unsigned int size, int outcome)
{
    RecordEvent(ES_PLAYERS, event, size, outcome);
}

void __stdcall HarnessAiEvent(const AiEventHeader* event, unsigned int size, int outcome)
{
    RecordEvent(ES_AI, event, size, outcome);
}

static unsigned short s_explodedDef[EXPLODED_SLOTS];

static void NoteExplodedPieceDef(const WeaponsEventHeader* event)
{
    const Unit* unit = (const Unit*)RefAbs(event->unit);
    if (unit == nullptr)
        return;
    for (int i = 0; i < EXPLODED_SLOTS; i++) {
        if (g_explodedPieces[i].offset == 0) {
            s_explodedDef[i] = unit->unitDefIndex;
            return;
        }
    }
}

void __stdcall HarnessWeaponsEvent(const WeaponsEventHeader* event, unsigned int size, int outcome)
{
    if (event->kind == WEAPONS_EFFECT_DETACH_PIECE && HarnessTestMode())
        NoteExplodedPieceDef(event);
    RecordEvent(ES_WEAPONS, event, size, outcome);
}

void __stdcall HarnessOrdersEvent(const OrdersEventHeader* event, unsigned int size, int outcome)
{
    RecordEvent(ES_ORDERS, event, size, outcome);
}

void __stdcall HarnessMovementEvent(const MovementEventHeader* event, unsigned int size, int outcome)
{
    RecordEvent(ES_MOVEMENT, event, size, outcome);
}

void __stdcall HarnessUnitsEvent(const UnitsEventHeader* event, unsigned int size, int outcome)
{
    RecordEvent(ES_UNITS, event, size, outcome);
}

void __stdcall HarnessScriptsEvent(const ScriptsEventHeader* event, unsigned int size, int outcome)
{
    RecordEvent(ES_SCRIPTS, event, size, outcome);
}

void __stdcall HarnessWindMeteorsEvent(const void* record, unsigned int size)
{
    RecordEvent(ES_WIND_METEORS, record, size, 0);
}

static void DumpHexBytes(const void* bytes, unsigned size)
{
    fputs("hex:", s_dump);
    for (unsigned b = 0; b < size; b++)
        fprintf(s_dump, "%02x", ((const unsigned char*)bytes)[b]);
    fputc('\n', s_dump);
}

static void DumpUnitName(unsigned tag, unsigned id)
{
    if (tag == 0)
        fputs("null", s_dump);
    else if (tag == TT_HEAP)
        fputs("heap", s_dump);
    else
        fprintf(s_dump, "%s:%u", s_targetNames[tag], id);
    fputc('\n', s_dump);
}

static void VisitEventSection(EventSection* section)
{
    const TraceEventModule* module = section->module;
    if (section->lost) {
        char message[120];
        sprintf(message, "testmode: no memory for the %s events\n", module->prefix);
        Fail(message);
    }
    for (unsigned k = 0; k < section->results.count; k++) {
        EventResult* r = &section->results.items[k];
        const TraceEventKind* kind = FindEventKind(module, *(const int*)r->data);
        unsigned refs = 0;
        for (unsigned f = 0; f < kind->fieldCount; f++) {
            if (kind->fields[f].kind != TF_REF)
                continue;
            Resolve((unsigned)SimBlockBase(), *(const unsigned*)(r->data + kind->fields[f].offset), true, TT_UNIT,
                    &r->tag[refs], &r->id[refs]);
            refs++;
        }
    }
    if (!s_dumpNow)
        return;
    char path[96];
    sprintf(path, "%s.count", module->prefix);
    DumpPrefix(path);
    fprintf(s_dump, "0x%08x\n", section->results.count);
    for (unsigned k = 0; k < section->results.count; k++) {
        const EventResult* r = &section->results.items[k];
        const TraceEventKind* kind = FindEventKind(module, *(const int*)r->data);
        unsigned refs = 0;
        for (unsigned f = 0; f < kind->fieldCount; f++) {
            const TraceField* field = &kind->fields[f];
            sprintf(path, "%s[%u].%s", module->prefix, k, field->name);
            DumpPrefix(path);
            if (field->offset == TRACE_EVENT_OUTCOME) {
                fprintf(s_dump, "0x%08x\n", (unsigned)r->outcome);
            } else if (field->kind == TF_REF) {
                DumpUnitName(r->tag[refs], r->id[refs]);
                refs++;
            } else if (field->kind == TF_HANDLE) {
                fputs(*(const unsigned*)(r->data + field->offset) == 0 ? "null\n" : "heap\n", s_dump);
            } else if (field->kind == TF_BYTES) {
                DumpHexBytes(r->data + field->offset, field->size);
            } else {
                fprintf(s_dump, "0x%08x\n", *(const unsigned*)(r->data + field->offset));
            }
        }
    }
}

static void VisitEventResults()
{
    for (int i = 0; i < ES_COUNT; i++)
        VisitEventSection(&s_eventSections[i]);
}

int __stdcall HarnessSharing()
{
    return HarnessTestMode() && s_remoteSlots != 0;
}

void __stdcall HarnessSharePacket(const void* packet, int size)
{
    if (!HarnessSharing() || s_trace == nullptr)
        return;
    if (size != SHARE_PACKET_BYTES || s_sharePackets.count == SHARE_PACKET_CAPACITY) {
        s_sharePacketsLost = true;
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
    if (s_dumpNow && s_dump != nullptr) {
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

static void ApplyShareSettings()
{
    for (int i = 0; i < MAX_PLAYERS; i++) {
        const PlayerSpec* spec = &s_players[i];
        Player* p = &g_game->players[i];
        if (spec->metalStorageLine != 0)
            p->metalCapacity = (float)spec->metalStorage;
        if (spec->energyStorageLine != 0)
            p->energyCapacity = (float)spec->energyStorage;
        if (spec->shareMetalLine != 0) {
            p->info->shareMetal = 1;
            p->shareMetal = (float)spec->shareMetal;
        }
        if (spec->shareEnergyLine != 0) {
            p->info->shareEnergy = 1;
            p->shareEnergy = (float)spec->shareEnergy;
        }
        if (spec->shareMappingLine != 0)
            p->info->shareMapping = spec->shareMapping;
    }
}

static void VisitMoveClasses()
{
    unsigned char* classes = MoveClasses();
    char path[64];
    HashByte(18);
    unsigned char record[MOVECLASS_RECORD];
    for (unsigned c = 0; c < MOVECLASS_COUNT; c++) {
        const PassMap* map = &g_passMaps.entries[c];
        memcpy(record, classes + c * MOVECLASS_STRIDE, MOVECLASS_DEFINITION);
        memcpy(record + 0x10, &map->width, 4);
        memcpy(record + 0x14, &map->height, 4);
        memcpy(record + 0x18, &map->cells.offset, 4);
        memcpy(record + 0x1c, &map->lastTick, 4);
        FormatPath(path, "moveClasses[%u]", c);
        VisitElement(path, record, &kMoveClassTable);
    }
    EndSection();
}

static unsigned s_passRow[PASSMAP_ROW_LIMIT];

static unsigned ReadRefAt(unsigned p, unsigned offset);

static void VisitPassMaps()
{
    char path[64];
    HashByte(19);
    for (unsigned c = 0; c < MOVECLASS_COUNT; c++) {
        const PassMap* map = &g_passMaps.entries[c];
        const unsigned* cells = map->cells.get();
        unsigned width = map->width;
        unsigned height = map->height;
        unsigned full = height >> 4;
        unsigned tail = height & 15;
        if (cells == NULL || width == 0 || height == 0 || width > PASSMAP_ROW_LIMIT
            || width * ((height + 15) >> 4) > PASSMAP_LIMIT)
            continue;
        HashU32(c);
        FormatPath(path, "moveClasses[%u].passMap", c);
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

static unsigned ReadU32At(unsigned p, unsigned offset)
{
    return *(const unsigned*)(p + offset);
}

static unsigned ReadRefAt(unsigned p, unsigned offset)
{
    unsigned value = ReadU32At(p, offset);
    return value == 0 ? 0 : (unsigned)SimBlockBase() + value;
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
            unsigned order = ReadRefAt((unsigned)u, which == 0 ? UNIT_LIST : UNIT_LIST2);
            for (unsigned guard = 0; order != 0 && guard < ORDER_CHAIN_LIMIT; guard++) {
                RegisterOrder(order);
                RegisterFx(ReadRefAt(order, ORDER_ATTACHED));
                order = ReadRefAt(order, ORDER_NEXT);
            }
        }
        unsigned motion = ReadRefAt((unsigned)u, UNIT_MOTION);
        if (motion != 0 && ReadRefAt(motion, 0) != 0)
            RegisterFx(ReadRefAt(ReadRefAt(motion, 0), GOAL_TARGET));
    }
}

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
            unsigned order = ReadRefAt((unsigned)u, which == 0 ? UNIT_LIST : UNIT_LIST2);
            HashByte((unsigned char)(which + 1));
            for (unsigned n = 0; order != 0 && n < ORDER_CHAIN_LIMIT; n++) {
                if (s_dumpNow)
                    sprintf(path, "units[%u].%s[%u]", i, which == 0 ? "list" : "list2", n);
                VisitElement(path, (const unsigned char*)order, &kOrderTable);
                VisitElement(path, (const unsigned char*)order, &kOrderPosYTable);
                order = ReadRefAt(order, ORDER_NEXT);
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
        motion = ReadRefAt((unsigned)u, UNIT_MOTION);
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

static void DumpU32(const char* path, unsigned value)
{
    if (s_dumpNow) {
        DumpPrefix(path);
        fprintf(s_dump, "0x%08x\n", value);
    }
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
        if (s_dumpNow)
            sprintf(path, "orderFx[%u]", id);
        if (s_dumpNow)
            sprintf(field, "%s.class", path);
        if (cls == FX_UNKNOWN) {
            VisitU32(field, (unsigned)cls);
            if (s_dumpNow)
                sprintf(field, "%s.vtableDelta", path);
            VisitU32(field, ReadU32At(fx, 0) - (unsigned)g_pathOrderVtable);
            continue;
        }
        DumpU32(field, (unsigned)cls);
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
    unsigned table = (unsigned)LoadNativeIfLoadData(ReadU32At((unsigned)script, SCRIPT_TABLE));
    unsigned pieces = ReadRefAt((unsigned)script, SCRIPT_PIECES);
    unsigned objectState = ReadRefAt((unsigned)script, SCRIPT_OBJECT_STATE);
    unsigned pieceCount = 0;
    if (table != 0)
        pieceCount = ReadU32At(table, TABLE_PIECE_COUNT);
    if (pieceCount > SCRIPT_PIECE_LIMIT || pieces == 0 || objectState == 0)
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
        script = ReadRefAt((unsigned)u, UNIT_SCRIPT);
        HashU32(i);
        HashByte(script != 0);
        if (script != 0)
            VisitScript(i, (const unsigned char*)script);
    }
    EndSection();
}

static void VisitUnitHeap()
{
    unsigned char* units = (unsigned char*)GameRef(GAME_UNITS);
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

static void VisitUnitResources()
{
    char path[96];
    HashByte(27);
    for (unsigned i = 0; i < PLAYER_SLOTS; i++) {
        unsigned econ = ReadRefAt((unsigned)PlayerAt(i), PLAYER_ECON);
        HashU32(i);
        HashByte(econ != 0);
        if (econ == 0)
            continue;
        FormatPath(path, "players[%u].econ", i);
        VisitElement(path, (const unsigned char*)econ, &kUnitResourcesTable);
    }
    EndSection();
}

static const char* WeaponEntryName(unsigned address)
{
    const char* text = (const char*)LoadNativeIfLoadData(address);
    if ((unsigned)(size_t)text == address) {
        const void* own = LoadNativeIfRegion(address);
        if (own != nullptr)
            return (const char*)own;
    }
    return text;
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
    first = ReadRefAt(table, WEAPON_TABLE_FIRST);
    last = ReadRefAt(table, WEAPON_TABLE_LAST);
    n = first != 0 && last >= first && (last - first) % WEAPON_ENTRY_SIZE == 0
        ? (last - first) / WEAPON_ENTRY_SIZE : 0;
    if (n > VECTOR_LIMIT)
        n = 0;
    FormatPath(field, "%s.entries", path);
    VisitU32(field, n);
    for (unsigned k = 0; k < n; k++) {
        unsigned entry = first + k * WEAPON_ENTRY_SIZE;
        FormatPath(field, "%s[%u].name", path, k);
        VisitString(field, WeaponEntryName(ReadU32At(entry, 0)));
        FormatPath(field, "%s[%u].value", path, k);
        VisitU32(field, ReadU32At(entry, 4));
    }
}

static void VisitWeaponDefs()
{
    char path[96];
    HashByte(30);
    for (unsigned i = 0; i < WEAPON_COUNT; i++) {
        const unsigned char* w = GameAt(GAME_WEAPONS) + i * WEAPONDEF_STRIDE;
        FormatPath(path, "weapons[%u]", i);
        VisitElement(path, w, &kWeaponDefDataTable);
        if (s_dumpNow)
            strcat(path, ".damage");
        VisitWeaponTable(path, ReadRefAt((unsigned)w, WEAPON_TABLE));
    }
    EndSection();
}

static void VisitUnitDefs()
{
    unsigned char* defs = (unsigned char*)GameRef(GAME_DEFS);
    unsigned count = GameU32(GAME_DEF_COUNT);
    char path[96];
    HashByte(29);
    if (defs == NULL || count > DEF_LIMIT)
        count = 0;
    VisitU32("defs.count", count);
    for (unsigned i = 0; i < count; i++) {
        const unsigned char* d = defs + i * UNITDEF_STRIDE;
        unsigned yardmap = ReadRefAt((unsigned)d, DEF_YARDMAP);
        unsigned ids = ReadRefAt((unsigned)d, DEF_IDS);
        unsigned idCount = ReadU32At((unsigned)d, DEF_ID_COUNT);
        unsigned yardSize = (unsigned)*(const short*)(d + DEF_FOOTPRINT_X) * (unsigned)*(const short*)(d + DEF_FOOTPRINT_Z);
        FormatPath(path, "defs[%u]", i);
        VisitElement(path, d, &kUnitDefDataTable);
        if (yardmap == 0 || yardSize > DEF_YARD_LIMIT)
            yardSize = 0;
        if (s_dumpNow)
            strcat(path, ".yardmap");
        VisitU32(path, yardSize);
        VisitRaw(path, (const unsigned char*)yardmap, yardSize);
        if (ids == 0 || idCount > DEF_ID_LIMIT)
            idCount = 0;
        FormatPath(path, "defs[%u].ids", i);
        VisitU32(path, idCount);
        VisitRaw(path, (const unsigned char*)ids, idCount * 2);
        for (unsigned m = 0; m < 4; m++) {
            unsigned mask = ReadRefAt((unsigned)d, m < 3 ? DEF_WEAPON_CATEGORIES + m * 4 : DEF_CATEGORIES);
            FormatPath(path, "defs[%u].categories[%u]", i, m);
            HashByte(mask != 0);
            if (mask != 0)
                VisitRaw(path, (const unsigned char*)mask, DEF_MASK_SIZE);
        }
    }
    EndSection();
}

static void VisitMission()
{
    unsigned mission = GameRef(GAME_MISSION);
    char path[96];
    HashByte(31);
    HashByte(mission != 0);
    if (mission != 0) {
        unsigned units = ReadRefAt(mission, MISSION_UNITS);
        unsigned unitCount = ReadU32At(mission, MISSION_UNIT_COUNT);
        unsigned rules = ReadRefAt(mission, MISSION_RULES);
        unsigned ruleCount = ReadU32At(mission, MISSION_RULE_COUNT);
        unsigned features = ReadRefAt(mission, MISSION_FEATURES);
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
            FormatPath(path, "mission.units[%u].name", ku);
            VisitString(path, (const char*)RefAbs(ReadU32At(unit, 0)));
            FormatPath(path, "mission.units[%u].ident", ku);
            VisitString(path, (const char*)RefAbs(ReadU32At(unit, 4)));
            FormatPath(path, "mission.units[%u].initialMission", ku);
            VisitString(path, (const char*)RefAbs(ReadU32At(unit, 8)));
            FormatPath(path, "mission.units[%u]", ku);
            VisitRaw(path, (const unsigned char*)unit + 0xc, MISSION_UNIT_SIZE - 0xc);
        }
        VisitU32("mission.rules.count", ruleCount);
        VisitRaw("mission.rules", (const unsigned char*)rules, ruleCount * MISSION_RULE_SIZE);
        VisitU32("mission.features.count", featureCount);
        for (unsigned kf = 0; kf < featureCount; kf++) {
            unsigned feature = features + kf * MISSION_FEATURE_SIZE;
            FormatPath(path, "mission.features[%u].name", kf);
            VisitString(path, (const char*)feature);
            FormatPath(path, "mission.features[%u].pos", kf);
            VisitRaw(path, (const unsigned char*)feature + MISSION_FEATURE_POS, 8);
        }
    }
    EndSection();
}

static void VisitPlayerHeap()
{
    s_writerOpen = 0;
    g_seams.los_radar->WriteState(&s_stateWriter);
    g_seams.units->WriteState(&s_stateWriter);
    WriterEndRecord();
    VisitUnitResources();
}

static void VisitConstants()
{
    VisitUnitDefs();
    VisitWeaponDefs();
    VisitMission();
}

static void VisitWorld()
{
    VisitGameScalars();
    VisitMapCells();
    VisitVisibility();
    VisitExplored();
    VisitSpatial();
    VisitModuleState();
    VisitMoveClasses();
    VisitPassMaps();
    VisitUnitHeap();
    VisitPlayerHeap();
    if (s_traceTick == 1)
        VisitConstants();
    VisitPathResults();
    VisitEventResults();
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

#include "../ingame/selection.h"
void __stdcall IssueMobileBuildOrders(void* mouse);
Order* __stdcall FindOrderByType(Unit* obj, unsigned char kind);
#include "../ingame/control_panel.h"
#include "../orders/mission_type.h"
int __stdcall GetGroundHeight(int* pos);

static unsigned char* PoolUnit(unsigned index)
{
    return (unsigned char*)GameRef(GAME_UNITS) + index * UNIT_STRIDE;
}

static int FindDefIndexAt(int lineNo, const char* key, const char* name)
{
    unsigned char* defs = (unsigned char*)GameRef(GAME_DEFS);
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
    return ReadRefAt((unsigned)u, UNIT_PLAYER) == (unsigned)(GameAt(GAME_PLAYERS) + slot * PLAYER_STRIDE);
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
                QueueBuildOrderWithSound((char*)o->buildType, (Unit*)u, o->argument);
        }
    } else if (o->kind == ORDER_SELFDESTRUCT) {
        MissionType order(s_orderModes[o->kind].mission);
        int found = 0;
        for (i = 0; i < count; i++) {
            unsigned char* u = PoolUnit(i);
            if (selected[i] == 0 || !(u[UNIT_FLAGS] & UNIT_SELECTED))
                continue;
            Order* existing = FindOrderByType((Unit*)u, order.index);
            if (existing) {
                found = 1;
                OrdersPublishCancel(SCHED_ENGINE, (Unit*)u, order.index);
            }
        }
        if (found == 0)
            IssueOrderToSelection((MouseEvent*)GameAt(0x2c76), 0, order, s_noPosition, 0, 0);
    } else if (OrderTakesNoTarget(o->kind)) {
        const char* mission = s_orderModes[o->kind].mission;
        if (o->kind == ORDER_CLOAK && !o->argument)
            mission = "CLOAK_OFF";
        if (o->kind == ORDER_ACTIVATE || o->kind == ORDER_DEACTIVATE || o->kind == ORDER_STOP || o->kind == ORDER_CLOAK)
            IssueOrderToSelection((MouseEvent*)GameAt(0x2c76), 0, MissionType(mission), s_noPosition, 0, 0);
        else
            IssueOrderToSelection((MouseEvent*)GameAt(0x2c76), 0, MissionType(mission), s_noPosition, o->argument, 0);
    } else if (o->kind == ORDER_BUILD) {
        *(unsigned short*)GameAt(GAME_BUILD_TYPE) = (unsigned short)buildType;
        if (!UpdatePlacementGhostValidity()) {
            char detail[100];
            sprintf(detail, ", %.40s cannot be built at %d %d", o->buildType, x, z);
            FailLine(o->lineNo, "gives a bad build site", "order", detail);
        }
        IssueMobileBuildOrders(mouse);
    } else {
        IssueOrderToSelection((MouseEvent*)GameAt(0x2c76), s_orderModes[o->kind].mode, MissionType(), (int*)GameAt(GAME_POS), 0, 0);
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
    Vec3 pos;
    WorldPosition(sp->x, sp->z, (int*)&pos);
    UnitDef* def = (UnitDef*)((unsigned char*)GameRef(GAME_DEFS) + defIndex * UNITDEF_STRIDE);
    g_seams.map->SnapWorldPosToFootprint(def, &pos);
    UnitsPublishCreate(SCHED_ENGINE, (unsigned char)sp->slot, defIndex, (const int*)&pos);
}

void __stdcall ExecuteCommandLine(char* commandLine, int mask);

static int ConsoleWordIsUnitType(const char* word)
{
    unsigned char* defs = (unsigned char*)GameRef(GAME_DEFS);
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
    if (mask & (unsigned char)(g_game->uiOptionFlags >> 1))
        mask = 7;
    if (g_nonCampaignGame)
        mask |= 2;
    if (_stricmp(c->word, "plan") == 0 || _stricmp(c->word, "weight") == 0 || _stricmp(c->word, "limit") == 0)
        mask |= 8;
    unsigned char savedPoint[12];
    short savedCellX = *(short*)GameAt(0x2c8e);
    short savedCellZ = *(short*)GameAt(0x2c90);
    unsigned short savedFeature = *(unsigned short*)GameAt(0x2cbc);
    unsigned short debugKeysBefore = (unsigned short)(g_game->uiOptionFlags & 2);
    memcpy(savedPoint, GameAt(0x2caa), sizeof savedPoint);
    {
        int cursor[3];
        WorldPosition(640, 260, cursor);
        memcpy(GameAt(0x2caa), cursor, sizeof cursor);
        *(short*)GameAt(0x2c8e) = (short)(cursor[0] >> 20);
        *(short*)GameAt(0x2c90) = (short)(cursor[2] >> 20);
        *(unsigned short*)GameAt(0x2cbc) = (unsigned short)g_seams.features->GetCellFeature(g_seams.los_radar->GetMapCell(*(short*)GameAt(0x2c8e), *(short*)GameAt(0x2c90)));
    }
    ExecuteCommandLine(text, mask);
    memcpy(GameAt(0x2caa), savedPoint, sizeof savedPoint);
    *(short*)GameAt(0x2c8e) = savedCellX;
    *(short*)GameAt(0x2c90) = savedCellZ;
    *(unsigned short*)GameAt(0x2cbc) = savedFeature;
    if ((g_game->uiOptionFlags & 2) != debugKeysBefore)
        PrDebugKeysEvent(debugKeysBefore == 0);
}

#include "../units/units.h"

static void ReachQuirkGuard()
{
    if (s_quirkReach == 1) {
        unsigned char cmd[PACKET_UNIT_DEATH_SIZE];
        memset(cmd, 0, sizeof cmd);
        cmd[0] = PACKET_UNIT_DEATH;
        ApplyUnitDeath((UnitKilledPacket *)cmd, 0);
        return;
    }
    if (s_quirkReach == 2) {
        for (int slot = 0; slot < MAX_PLAYERS; slot++) {
            if (!s_players[slot].named || s_players[slot].human)
                continue;
            unsigned manager = ReadRefAt((unsigned)PlayerAt(slot), PLAYER_MANAGER);
            unsigned char* ai = g_playerAI[slot];
            unsigned count = *(unsigned short*)GameAt(GAME_POOL_COUNT);
            if (manager == 0 || ai == 0)
                Fail("quirks_reach: the AI player has no manager\n");
            for (unsigned i = 0; i < count; i++) {
                unsigned char* u = PoolUnit(i);
                if (*(unsigned short*)(u + UNIT_TYPE) == 0 || !UnitIsSlot(u, slot))
                    continue;
                AiPublishSetSquad(SCHED_ENGINE, (Unit*)u, SQUAD_SCOUT);
                memset(ai + AI_CENTRE, 0, AI_CENTRE_SIZE);
                void* timer = (void*)ReadRefAt(manager, MANAGER_TIMERS + MANAGER_SCOUT_TIMER * 4);
                void (__thiscall* onTimer)(void*) = (void (__thiscall*)(void*))(*(void***)timer)[0];
                unsigned char* allied = PlayerAt(slot) + PLAYER_ALLIED;
                unsigned char saved[PLAYER_SLOTS];
                memcpy(saved, allied, sizeof saved);
                memset(allied, 1, sizeof saved);
                onTimer(timer);
                memcpy(allied, saved, sizeof saved);
                return;
            }
            Fail("quirks_reach: no AI player with a unit at the reach tick\n");
        }
        Fail("quirks_reach: no AI player at the reach tick\n");
        return;
    }
    for (unsigned i = 0, count = *(unsigned short*)GameAt(GAME_POOL_COUNT); i < count; i++) {
        unsigned char* u = PoolUnit(i);
        if (*(unsigned short*)(u + UNIT_TYPE) == 0 || !UnitIsSlot(u, 0))
            continue;
        void* script = (void*)ReadRefAt((unsigned)u, UNIT_SCRIPT);
        if (script == NULL)
            Fail("quirks_reach: the unit has no script\n");
        void (__thiscall* setUnitValue)(void*, int, int) = (void (__thiscall*)(void*, int, int))(*(void***)script)[SCRIPT_SET_UNIT_VALUE_SLOT];
        setUnitValue(script, SCRIPT_VALUE_YARD_OPEN, 1);
        return;
    }
    Fail("quirks_reach: no unit of player 0 at the reach tick\n");
}

enum { COMMAND_TEXT_BYTES = 1 << 22 };
static char s_commandText[COMMAND_TEXT_BYTES];
static unsigned s_commandLength = 0;
static unsigned s_commandEvents = 0;
static bool s_commandOpen = false;
static bool s_commandUnitsWritten = false;

static const int kCommandSubscribers[ES_COUNT] = {
    SCHED_ECONOMY, SCHED_WIND_METEORS, SCHED_FEATURES, SCHED_TARGETING, SCHED_LOS_RADAR, SCHED_MAP, SCHED_PLAYERS,
    SCHED_AI, SCHED_WEAPONS, SCHED_ORDERS, SCHED_MOVEMENT, SCHED_UNITS, SCHED_SCRIPTS,
};

static const TraceEventModule* CommandEventModule(int kind)
{
    int count;
    const SchedRoute* routes = SchedRoutes(&count);
    for (int i = 0; i < count; i++) {
        if (routes[i].outbox != SCHED_ENGINE || routes[i].kind != kind)
            continue;
        for (int s = 0; s < ES_COUNT; s++)
            if (FindEventKind(s_eventSections[s].module, kind) != nullptr && kCommandSubscribers[s] == routes[i].subscriber)
                return s_eventSections[s].module;
    }
    return nullptr;
}

static unsigned CommandEventText(char* out, unsigned room, const void* event, unsigned int size)
{
    int kind = *(const int*)event;
    const TraceEventModule* module = CommandEventModule(kind);
    const TraceEventKind* found = module ? FindEventKind(module, kind) : nullptr;
    char name[64];
    if (found != nullptr)
        sprintf(name, "%s", found->name);
    else
        sprintf(name, "KIND_%d", kind);
    unsigned need = (unsigned)strlen(name) + 2 + size * 2;
    if (need >= room)
        Fail("testmode: a command published more events than commands.txt can hold\n");
    unsigned length = (unsigned)sprintf(out, " %s ", name);
    for (unsigned i = 0; i < size; i++)
        length += (unsigned)sprintf(out + length, "%02x", ((const unsigned char*)event)[i]);
    return length;
}

static void CommandInterfaceLine(unsigned stamp, const void* event, unsigned size)
{
    static char text[4096];
    CommandEventText(text, sizeof text, event, size);
    fprintf(s_commands, "%u interface - 1%s\n", stamp, text);
}

void __stdcall HarnessCommandEvent(const void* event, unsigned int size)
{
    if (s_commandOpen) {
        s_commandLength += CommandEventText(s_commandText + s_commandLength, COMMAND_TEXT_BYTES - s_commandLength, event, size);
        s_commandEvents++;
        return;
    }
    if (!s_interfaceOpen || s_matchOver || s_commands == nullptr)
        return;
    CommandInterfaceLine(GameU32(GAME_TICK) + 1, event, size);
}

static void CommandBegin()
{
    s_commandLength = 0;
    s_commandEvents = 0;
    s_commandText[0] = 0;
    s_commandOpen = true;
}

static void CommandEndAs(unsigned tick, const char* key, const char* line)
{
    s_commandOpen = false;
    if (s_commands == nullptr)
        return;
    fprintf(s_commands, "%u %s %s %u%s\n", tick, key, line, s_commandEvents, s_commandText);
}

static void CommandEnd(unsigned tick, const char* key, int lineNo)
{
    char line[16];
    sprintf(line, "%d", lineNo);
    CommandEndAs(tick, key, line);
}

static char* ReplayWord(char** cursor)
{
    char* p = *cursor;
    if (*p != ' ')
        return nullptr;
    p++;
    char* word = p;
    while (*p != '\0' && *p != ' ')
        p++;
    if (p == word)
        return nullptr;
    *cursor = p;
    return word;
}

static unsigned ReplayHex(char c)
{
    return (unsigned)(c <= '9' ? c - '0' : c - 'a' + 10);
}

static void ReplayCommands(unsigned tick)
{
    for (;;) {
        if (!s_replayPending) {
            if (!ReadReplayLine())
                return;
            s_replayPending = true;
        }
        if (strncmp(s_replayLine, "end ", 4) == 0)
            return;
        char* p = s_replayLine;
        char* end;
        unsigned lineTick = strtoul(p, &end, 10);
        if (end == p || !isdigit((unsigned char)*p))
            FailReplay("needs <tick> <key> <line> <count>");
        if (lineTick > tick)
            return;
        if (lineTick < tick)
            FailReplay("has a tick before the tick it is read at: the lines are not in delivery order");
        s_replayPending = false;
        p = end;
        char* key = ReplayWord(&p);
        char* line = key ? ReplayWord(&p) : nullptr;
        char* countText = line ? ReplayWord(&p) : nullptr;
        if (countText == nullptr) {
            FailReplay("needs <tick> <key> <line> <count>");
            return;
        }
        char keyText[16];
        char lineText[16];
        if (line - key - 1 >= (int)sizeof keyText || countText - line - 1 >= (int)sizeof lineText) {
            FailReplay("has a key or line field that is too long");
            return;
        }
        memcpy(keyText, key, line - key - 1);
        keyText[line - key - 1] = '\0';
        memcpy(lineText, line, countText - line - 1);
        lineText[countText - line - 1] = '\0';
        if (strcmp(keyText, "spawn") != 0 && strcmp(keyText, "order") != 0 && strcmp(keyText, "console") != 0
            && strcmp(keyText, "interface") != 0)
            FailReplay("has a key that is not spawn, order, console or interface");
        unsigned count = strtoul(countText, &end, 10);
        if (end != p || !isdigit((unsigned char)*countText))
            FailReplay("has a count that is not a number");
        bool fromInterface = strcmp(keyText, "interface") == 0;
        if (fromInterface)
            g_game->ticks = (int)tick - 1;
        CommandBegin();
        for (unsigned i = 0; i < count; i++) {
            char* kind = ReplayWord(&p);
            char* hex = kind ? ReplayWord(&p) : nullptr;
            if (hex == nullptr) {
                FailReplay("has fewer <KIND> <hex> pairs than its count");
                return;
            }
            unsigned digits = (unsigned)(p - hex);
            if (digits % 2 != 0 || digits < 2 * sizeof(int) || digits / 2 > sizeof s_replayEvent) {
                FailReplay("has a payload that is not a whole event");
                return;
            }
            unsigned char* bytes = (unsigned char*)s_replayEvent;
            for (unsigned b = 0; b < digits / 2; b++) {
                char hi = hex[2 * b];
                char lo = hex[2 * b + 1];
                if (!isxdigit((unsigned char)hi) || !isxdigit((unsigned char)lo) || isupper((unsigned char)hi) || isupper((unsigned char)lo))
                    FailReplay("has a payload that is not lowercase hexadecimal");
                bytes[b] = (unsigned char)(ReplayHex(hi) << 4 | ReplayHex(lo));
            }
            SchedPublish(SCHED_ENGINE, s_replayEvent, digits / 2);
        }
        if (*p != '\0')
            FailReplay("has more <KIND> <hex> pairs than its count");
        if (fromInterface)
            g_game->ticks = (int)tick;
        CommandEndAs(tick, keyText, lineText);
    }
}

void HarnessBeforeStep()
{
    if (!HarnessTestMode())
        return;
    if (s_timing)
        TimingStepBegin();
    s_recordPhase = 0;
    s_interfaceOpen = false;
    if (s_matchOver) {
        char msg[100];
        sprintf(msg, "testmode: a tick ran after the match ended at tick %u\n", s_lastTick);
        Fail(msg);
    }
#if BT_ACCESS_LOG
    AccessLogScope accessWindow(ACCESS_WINDOW_OFF, ACCESS_WINDOW_PENDING);
#endif
    unsigned tick = GameU32(GAME_TICK);
    if (!s_commandUnitsWritten && s_commands != nullptr) {
        s_commandUnitsWritten = true;
        fprintf(s_commands, "units %u %u\n", Ref<Unit>((Unit*)GameRef(GAME_UNITS)).offset, (unsigned)UNIT_STRIDE);
    }
    if (s_replay != nullptr && !s_replayUnitsChecked) {
        s_replayUnitsChecked = true;
        unsigned offset = Ref<Unit>((Unit*)GameRef(GAME_UNITS)).offset;
        if (offset != s_replayUnitsOffset || s_replayUnitsStride != (unsigned)UNIT_STRIDE) {
            char msg[200];
            sprintf(msg, "testmode: -testcommands: the file's units line is %u %u, this build's is %u %u: "
                         "play the file on the build that wrote it\n", s_replayUnitsOffset, s_replayUnitsStride, offset,
                    (unsigned)UNIT_STRIDE);
            Fail(msg);
        }
    }
    if (s_gameType == 3) {
        for (int i = 0; i < MAX_PLAYERS; i++)
            g_game->players[i].progress = 100;
    }
    if (tick == 1)
        ApplyShareSettings();
    if (tick == 1 && s_debugKeys)
        g_game->uiOptionFlags_37f2f.bit1 = 1;
    CheckFrameInputsBeforeTick(tick);
    if (s_quirkTamper && tick == s_quirkTamperTick)
        QuirksFlipFirstSim(&g_quirks);
    if (s_quirkReach && tick == s_quirkReachTick)
        ReachQuirkGuard();
    if (QuirksHash(g_quirks) != s_quirkHash) {
        char msg[96];
        sprintf(msg, "testmode: quirk flags changed at tick %u\n", tick);
        Fail(msg);
    }
    if (s_replay != nullptr) {
        ReplayCommands(tick);
        if (tick > s_replayEnd) {
            char msg[80];
            sprintf(msg, "testmode: -testcommands ended the run after tick %u\n", s_replayEnd);
            FinishRun(true, msg);
        }
        return;
    }
    for (int i = 0; i < s_spawnCount; i++) {
        if (s_spawns[i].tick != tick)
            continue;
        CommandBegin();
        IssueScriptedSpawn(&s_spawns[i]);
        CommandEnd(tick, "spawn", s_spawns[i].lineNo);
    }
    s_uiMute = 1;
    for (int i = 0; i < s_orderCount; i++) {
        if (s_orders[i].tick != tick)
            continue;
        CommandBegin();
        IssueScriptedOrder(&s_orders[i]);
        CommandEnd(tick, "order", s_orders[i].lineNo);
    }
    s_uiMute = 0;
    for (int i = 0; i < s_consoleCount; i++) {
        if (s_consoles[i].tick != tick)
            continue;
        CommandBegin();
        RunScriptedConsole(&s_consoles[i]);
        if (_stricmp(s_consoles[i].word, "iface") == 0)
            PrInterfaceEvent(g_game->interfaceType);
        ConsoleMusicEvent(&s_consoles[i]);
        CommandEnd(tick, "console", s_consoles[i].lineNo);
    }
    for (int i = 0; i < s_inputCount; i++) {
        if (s_inputs[i].tick == tick && s_inputs[i].frame == 0)
            DeliverScriptedInput(&s_inputs[i]);
    }
}

enum { UI_SELECTION_TEXT = 32768 };
static char s_uiSelection[UI_SELECTION_TEXT];
static int s_uiScrollX = -1;
static int s_uiScrollZ = -1;
static int s_uiScrollSeen = 0;
static unsigned s_uiViewDraws = 0;

static unsigned UiUnitIndex(const Unit* u)
{
    return (unsigned)(((const unsigned char*)u - (const unsigned char*)GameRef(GAME_UNITS)) / UNIT_STRIDE);
}

static int UiLive()
{
    return HarnessTestMode() && s_ui != nullptr && !s_uiMute;
}

static void UiLineStartAt(unsigned tick, const char* what)
{
    fprintf(s_ui, "%u %s", tick, what);
}

static void UiLineStart(const char* what)
{
    UiLineStartAt(GameU32(GAME_TICK), what);
}

static void UiListUnits(int group, int selectedOnly)
{
    Player* player = &g_game->players[g_game->localPlayer];
    int any = 0;
    for (Unit* u = player->unitsBegin; u != nullptr && u <= player->unitsEnd; u++) {
        if (u->unitDefIndex == 0 || (selectedOnly ? !u->selected : u->group != group))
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
#if BT_ACCESS_LOG
    AccessLogEmit(1, __builtin_return_address(0));
#endif
    UiLineStart(what);
    fprintf(s_ui, " %d", group);
    UiListUnits(group, 0);
}

void __stdcall HarnessUiSpeed(int speed)
{
    if (!UiLive())
        return;
#if BT_ACCESS_LOG
    AccessLogEmit(1, __builtin_return_address(0));
#endif
    UiLineStart("speed");
    fprintf(s_ui, " %d\n", speed);
}

static void UiLogInputAt(unsigned tick, const ScriptedInput* in)
{
    if (s_ui == nullptr)
        return;
    UiLineStartAt(tick, "input");
    switch (in->type) {
    case HOST_EVENT_KEY_DOWN:
    case HOST_EVENT_KEY_UP:
        fprintf(s_ui, " key %s %u\n", in->type == HOST_EVENT_KEY_DOWN ? "down" : "up", in->a);
        break;
    case HOST_EVENT_CHAR:
        fprintf(s_ui, " char %u\n", in->a);
        break;
    case HOST_EVENT_MOUSE_MOVE:
        fprintf(s_ui, " mouse move %d %d\n", in->x, in->y);
        break;
    default: {
        int left = in->type == HOST_EVENT_LBUTTON_DOWN || in->type == HOST_EVENT_LBUTTON_UP;
        int down = in->type == HOST_EVENT_LBUTTON_DOWN || in->type == HOST_EVENT_RBUTTON_DOWN;
        fprintf(s_ui, " mouse %s %s %d %d\n", left ? "left" : "right", down ? "down" : "up", in->x, in->y);
        break;
    }
    }
}

static void UiLogInput(const ScriptedInput* in)
{
    UiLogInputAt(GameU32(GAME_TICK), in);
}

static void UiEndOfTick()
{
    if (s_ui == nullptr)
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
    static char selection[UI_SELECTION_TEXT];
    size_t length = 0;
    selection[0] = '\0';
    Player* player = &g_game->players[g_game->localPlayer];
    for (Unit* u = player->unitsBegin; u != nullptr && u <= player->unitsEnd; u++) {
        if (u->unitDefIndex == 0 || !u->selected)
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

bool HarnessEventLogOpen()
{
    return HarnessTestMode() && s_events != nullptr;
}

void __stdcall HarnessRecordPhase(int phase)
{
    if (HarnessTestMode())
        s_recordPhase = phase;
}

void __stdcall HarnessSimEventSlot(unsigned slot)
{
    if (!HarnessTestMode())
        return;
    if (s_recordPhase >= 0)
        s_eventPhases[slot % SIM_EVENT_CAPACITY] = s_recordPhaseNames[s_recordPhase];
    else
        s_eventPhases[slot % SIM_EVENT_CAPACITY] = g_game->ticks == 0 ? "load" : "outside";
    s_eventOtherThread[slot % SIM_EVENT_CAPACITY] = (unsigned char)DlOnOtherThread();
}

int HarnessSimEventOtherThread(unsigned slot)
{
    return s_eventOtherThread[slot % SIM_EVENT_CAPACITY];
}

const char* HarnessSimEventPhase(unsigned slot)
{
    const char* label = s_eventPhases[slot % SIM_EVENT_CAPACITY];
    return label != nullptr ? label : "outside";
}

void HarnessEventText(const char* text)
{
    if (HarnessEventLogOpen())
        fputs(text, s_events);
}

static void SoundLine(unsigned tick, const char* kind, const char* name, const int* volume, const int* position)
{
    char line[512];
    int n = sprintf(line, "%u %s %s ", tick, kind, name);
    if (volume != nullptr)
        n += sprintf(line + n, "%d ", *volume);
    else
        n += sprintf(line + n, "- ");
    if (position != nullptr)
        sprintf(line + n, "%d %d %d\n", position[0], position[1], position[2]);
    else
        sprintf(line + n, "- - -\n");
    fputs(line, s_sound);
    PrSound(line);
}

void __stdcall HarnessSoundEvent(const char* kind, int index, const char* file, const int* volume, const int* position)
{
    if (!HarnessTestMode() || s_sound == nullptr)
        return;
#if BT_ACCESS_LOG
    AccessLogEmit(0, __builtin_return_address(0));
#endif
    char text[33];
    const char* name = file;
    if (name == nullptr && index >= 0 && index < g_game->soundCount && index < 256) {
        const char* source = g_game->soundNames_33e13[index][0] != '\0' ? g_game->soundNames_33e13[index] : g_game->soundFiles[index];
        memcpy(text, source, 32);
        text[32] = '\0';
        name = text;
    }
    if (name != nullptr) {
        const char* base = name;
        for (const char* p = name; *p != '\0'; p++) {
            if (*p == '\\' || *p == '/')
                base = p + 1;
        }
        name = base;
    }
    if (name == nullptr || name[0] == '\0')
        name = "-";
    SoundLine(GameU32(GAME_TICK), kind, name, volume, position);
}

void __stdcall HarnessFrameDrawn(const unsigned char* pixels, int pitch, int width, int height, const tagPALETTEENTRY* entries)
{
    if (HarnessTestMode() && s_timing)
        TimingFrame(GameU32(GAME_TICK));
    if (!HarnessTestMode() || s_frameNext >= s_frameCount)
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
    if (f == nullptr) {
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
        ok = fwrite(pixels + (size_t)y * pitch, 1, width, f) == (size_t)width;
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

#include "../graphics/display.h"

unsigned int __stdcall HarnessMenuTicks(unsigned int live)
{
    if (!HarnessTestMode())
        return live;
    return s_frameClockMs * GetTickRate() / 1000;
}

unsigned int __stdcall HarnessPanelMilliseconds(unsigned int live)
{
    if (!HarnessTestMode())
        return live;
    return s_frameClockMs;
}

unsigned int __stdcall HarnessEndGameTicks(unsigned int live)
{
    if (!HarnessTestMode() || !s_matchOver)
        return live;
    return HarnessMenuTicks(live);
}

unsigned int HarnessFrameClockElapsedMs()
{
    unsigned elapsed = s_frameClockMs - s_frameClockRead;
    s_frameClockRead = s_frameClockMs;
    return elapsed;
}

static const unsigned char s_presentBlankPalette[1024] = { 0 };
static unsigned s_presentLastTick = 0;

static void PresentFail(const char* text)
{
    Fail(text);
}

static void PresentSound(unsigned tick, const char* kind, const char* name, const int* volume, const int* position)
{
    SoundLine(tick, kind, name, volume, position);
}

static void PresentUiInput(unsigned tick, int kind, int a, int b)
{
    static const unsigned types[9] = { 0, HOST_EVENT_KEY_DOWN, HOST_EVENT_KEY_UP, HOST_EVENT_CHAR, HOST_EVENT_MOUSE_MOVE,
                                       HOST_EVENT_LBUTTON_DOWN, HOST_EVENT_LBUTTON_UP, HOST_EVENT_RBUTTON_DOWN,
                                       HOST_EVENT_RBUTTON_UP };
    if (kind == 9) {
        g_game->interfaceType = a;
        return;
    }
    if (kind == 10) {
        g_game->uiOptionFlags_37f2f.bit1 = a != 0;
        return;
    }
    if (kind >= 11 && kind <= PR_MUSIC_STOP_KIND)
        return;
    if (kind < 1 || kind > 8) {
        Fail("testpresent: an input event of a kind the recording does not define\n");
        return;
    }
    ScriptedInput in;
    memset(&in, 0, sizeof in);
    in.type = types[kind];
    in.mouse = kind >= 4;
    in.a = (unsigned)a;
    in.x = a;
    in.y = b;
    UiLogInputAt(tick, &in);
}

static void PresentUiScroll(unsigned tick, int x, int z)
{
    UiLineStartAt(tick, "scroll");
    fprintf(s_ui, " %d %d\n", x, z);
}

static void PresentUiSpeed(unsigned tick, int speed)
{
    UiLineStartAt(tick, "speed");
    fprintf(s_ui, " %d\n", speed);
}

static void PresentUiView(unsigned tick, unsigned draws)
{
    UiLineStartAt(tick, "view");
    fprintf(s_ui, " %u\n", draws);
}

static void PresentUiUnits(unsigned tick, const char* kind, int group, unsigned count, const int* units)
{
    UiLineStartAt(tick, kind);
    if (group >= 0)
        fprintf(s_ui, " %d", group);
    if (count == 0)
        fprintf(s_ui, " -");
    for (unsigned i = 0; i < count; i++)
        fprintf(s_ui, "%s%d", i != 0 ? "," : " ", units[i]);
    fprintf(s_ui, "\n");
}

static void PresentCommand(unsigned stamp, const void* event, unsigned size)
{
    CommandInterfaceLine(stamp, event, size);
}

static void PresentLog(const char* text)
{
    host_log(text);
}

static void PresentFrameBegin(const PhFrameRecord* record)
{
    DlSetMatch(record->view != nullptr);
    for (unsigned i = 0; i < record->inputCount; i++) {
        static const unsigned types[9] = { 0, 0x100, 0x101, 0x102, 0x200, 0x201, 0x202, 0x204, 0x205 };
        int kind = record->inputs[i].kind;
        if (kind >= 1 && kind <= 8)
            PrInput(types[kind], record->inputs[i].a, kind >= 4 ? record->inputs[i].b : 0);
        else if (kind == 9)
            PrInterfaceEvent(record->inputs[i].a);
        else if (kind == 10)
            PrDebugKeysEvent(record->inputs[i].a);
        else if (kind >= PR_MUSIC_MODE_KIND && kind <= PR_MUSIC_STOP_KIND)
            PrMusicEvent(kind, record->inputs[i].a);
    }
    if (record->view == nullptr)
        return;
    PrView(record->view, record->viewSize);
    for (unsigned i = 0; i < record->eventCount; i++)
        PrEvent(record->events[i].tick, &record->events[i].message);
    for (unsigned i = 0; i < record->radarCount; i++)
        PrRadar(record->radar[i].tick, (unsigned)record->radar[i].kind, record->radar[i].bytes, (unsigned)record->radar[i].size);
    for (unsigned i = 0; i < record->poseCount; i++) {
        const PresentationPose* p = &record->poses[i];
        PrPose(p->tick, (unsigned)p->unit, p->bank, p->heading, p->pitch, p->dropped);
    }
}

static void PresentFrameEnd(const PhFrameRecord* record)
{
    PrFrame((unsigned)record->frame, (unsigned)record->tick, (unsigned)record->steps);
    if (!PhHasDisplayLine())
        DlFrameEnd((unsigned)record->frame, (unsigned)record->tick, (unsigned)record->steps, s_presentBlankPalette, s_displayAll,
                   nullptr, 0, 0);
    PrScopes((unsigned)record->frame, (unsigned)record->tick);
    s_presentLastTick = (unsigned)record->tick;
}

static void PresentReopen(FILE** file, char* buffer, size_t bufferSize, const char* name, const char* header)
{
    if (*file != nullptr)
        fclose(*file);
    *file = fopen(name, "wb");
    if (*file == nullptr) {
        char msg[100];
        sprintf(msg, "testmode: cannot write %s\n", name);
        Fail(msg);
        return;
    }
    setvbuf(*file, buffer, _IOFBF, bufferSize);
    fputs(header, *file);
}

static const char* PresentSideName(int side)
{
    return side >= 0 && side < g_game->sides ? g_game->sideDefs[side].name : nullptr;
}

static void PresentExpectedSetup()
{
    char path[sizeof s_presentPath + 8];
    char digest[32];
    sprintf(path, "%s.setup", s_presentPath);
    FILE* f = fopen(path, "rb");
    if (f == nullptr)
        return;
    size_t got = fread(digest, 1, sizeof digest - 1, f);
    fclose(f);
    digest[got] = '\0';
    PhSetExpectedSetup(digest);
}

static void PresentWriteSetup()
{
    const char* text = PhSetupWritten();
    if (text == nullptr)
        return;
    FILE* f = fopen("startmatch.txt", "wb");
    if (f == nullptr || fputs(text, f) < 0 || fclose(f) != 0)
        Fail("testpresent: cannot write startmatch.txt\n");
}

static const unsigned kPresentUnitsOffset = 3315584;

static bool PresentFeedUnits(unsigned* offset, unsigned* stride)
{
    char path[sizeof s_feedPath + 16];
    sprintf(path, "%s/commands.txt", s_feedPath);
    FILE* f = fopen(path, "rb");
    if (f == nullptr)
        return false;
    char line[128];
    bool found = fgets(line, sizeof line, f) != nullptr && fgets(line, sizeof line, f) != nullptr
                 && sscanf(line, "units %u %u", offset, stride) == 2;
    fclose(f);
    return found;
}

static void PresentHandOver()
{
    FILE* in = fopen(s_presentPath, "rb");
    if (in == nullptr) {
        Fail("testpresent: cannot open the recording\n");
        return;
    }
    long length = fseek(in, 0, SEEK_END) == 0 ? ftell(in) : -1;
    fclose(in);
    if (length < 0) {
        Fail("testpresent: the recording is 2 GiB or larger, which the host cannot read\n");
        return;
    }
    static unsigned char data[PH_HEADER_BYTES];
    in = fopen(s_presentPath, "rb");
    if (in == nullptr || length < PH_HEADER_BYTES || fread(data, 1, PH_HEADER_BYTES, in) != PH_HEADER_BYTES) {
        if (in != nullptr)
            fclose(in);
        Fail("testpresent: cannot read the recording\n");
        return;
    }
    fclose(in);
    in = fopen(s_presentPath, "rb");
    if (in == nullptr) {
        Fail("testpresent: cannot open the recording\n");
        return;
    }
    static const PhSinks sinks = { PresentFail, PresentSound, PresentUiInput, PresentUiScroll, PresentUiView, PresentUiUnits,
                                   PresentCommand, PresentLog, PresentFrameBegin, PresentFrameEnd, PresentSideName,
                                   PresentUiSpeed };
    PhFeed* feed = nullptr;
    static PhHeader header;
    PhReadHeader(data, &header);
    PhSetDisplayScan(DdScanLine);
    PhSetDisplayInterface(DdInterfaceItems);
    if (s_feedPath[0] != '\0') {
        const char* error = nullptr;
        feed = PhNativeFeedOpen(s_feedPath, &error);
        if (feed == nullptr) {
            char msg[400];
            sprintf(msg, "testpresent: -testfeed: %s\n", error);
            Fail(msg);
            fclose(in);
            return;
        }
    } else if (s_modulePath[0] != '\0') {
        const char* error = nullptr;
        feed = PresentationModuleFeedOpen(s_modulePath, &header, &error);
        if (feed == nullptr) {
            char msg[400];
            sprintf(msg, "testpresent: -testmodule: %s\n", error);
            Fail(msg);
            fclose(in);
            return;
        }
    } else {
        Fail("testpresent: no feed: give -testfeed or -testmodule\n");
        fclose(in);
        return;
    }
    DlFrameEnd(0, 0, 0, s_presentBlankPalette, 0, nullptr, 0, 0);
    DlClose();
    DlOpen(s_displayAll);
    DlRestart();
    DdHostOpen(s_displayAll);
    PhSetDisplayLine(DdFeedLine);
    PresentReopen(&s_sound, s_soundBuffer, sizeof s_soundBuffer, "sound.txt", "bt-sound 1\n");
    PresentReopen(&s_ui, s_uiBuffer, sizeof s_uiBuffer, "ui.txt", "bt-ui 2\n");
    if (s_commands != nullptr)
        fclose(s_commands);
    s_commands = fopen("commands.txt", "wb");
    if (s_commands == nullptr) {
        Fail("testmode: cannot write commands.txt\n");
        feed->close(feed->state);
        free(feed);
        fclose(in);
        return;
    }
    fputs("bt-commands 3\n", s_commands);
    unsigned unitsOffset = kPresentUnitsOffset;
    unsigned unitsStride = (unsigned)UNIT_STRIDE;
    if (s_feedPath[0] != '\0' && !PresentFeedUnits(&unitsOffset, &unitsStride)) {
        Fail("testpresent: -testfeed: commands.txt has no units line\n");
        feed->close(feed->state);
        free(feed);
        fclose(in);
        return;
    }
    fprintf(s_commands, "units %u %u\n", unitsOffset, unitsStride);
    s_commandUnitsWritten = true;
    PhHeader recorded;
    PhReadHeader(data, &recorded);
    PrOpen(recorded.viewSeed, recorded.crtSeed);
    PrSetInterfaceType((int)recorded.interfaceType);
    PrSetDebugKeys((int)recorded.debugKeys);
    {
        static ViewPageBit bits[5001];
        for (unsigned i = 0; i < recorded.pageBitCount; i++) {
            bits[i].unit = (unsigned short)recorded.pageBits[i].unit;
            bits[i].bits = (unsigned short)recorded.pageBits[i].bits;
        }
        PrSetPageBits(bits, recorded.pageBitCount);
    }
    PrLoadBegins();
    DlSetMatch(0);
    PhSetSinks(&sinks);
    PresentExpectedSetup();
    unsigned frames = 0;
    const char* error = PhRun(in, (unsigned)length, feed, &frames);
    PresentWriteSetup();
    feed->close(feed->state);
    free(feed);
    fclose(in);
    if (error != nullptr) {
        char msg[400];
        sprintf(msg, "testpresent: frame %u: %s\n", frames + 1, error);
        Fail(msg);
    }
    s_lastTick = s_presentLastTick;
    CloseCommands();
    fclose(s_sound);
    s_sound = nullptr;
    fclose(s_ui);
    s_ui = nullptr;
    DlClose();
    PrClose();
    char msg[80];
    sprintf(msg, "testpresent: %u frames run\n", frames);
    host_log(msg);
    host_exit(0);
}

static void DisplayFrame(const unsigned char* palette, const DlPicture* cursor, int cursorX, int cursorY);

void HarnessDisplayFrame(const unsigned char* palette, const DlPicture* cursor, int cursorX, int cursorY)
{
    if (!HarnessTestMode())
        return;
    DisplayFrame(palette, cursor, cursorX, cursorY);
    if (!s_matchOver)
        return;
    s_framesAfterEnd++;
    if (s_framesAfterEnd == 1)
        DlSetMatch(0);
    if (s_framesAfterEnd < s_afterEnd)
        return;
    char msg[100];
    sprintf(msg, "testmode: game over at tick %u, %u frames after it\n", s_lastTick, s_framesAfterEnd);
    FinishRun(true, msg);
}

static void DisplayFrame(const unsigned char* palette, const DlPicture* cursor, int cursorX, int cursorY)
{
    s_frameClockMs += kFrameClockStepMs;
    unsigned tick = GameU32(GAME_TICK);
    if (DlIsOn() != 0 && s_presentPath[0] != '\0' && tick >= 1)
        PresentHandOver();
    if (DlIsOn() != 0 && s_replayPath[0] != '\0' && tick >= 1)
        DisplayReplayRun(s_replayPath, s_frameTicks, s_frameCount);
    if (DlIsOn() != 0) {
        static bool interfaceStamped = false;
        if (!interfaceStamped) {
            interfaceStamped = true;
            PrSetInterfaceType(g_game->interfaceType);
            PrSetDebugKeys(s_debugKeys || (g_game->uiOptionFlags & 2) != 0);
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
    if (!HarnessTestMode() || s_trace == NULL)
        return;
    s_recordPhase = phase + 1;
    unsigned tick = GameU32(GAME_TICK);
#if BT_ACCESS_LOG
    AccessLogMarker(phase, tick);
    AccessLogScope accessWindow(ACCESS_WINDOW_OFF, phase < 7 ? phase + 1 : ACCESS_WINDOW_TAIL);
#endif
    unsigned holdrand = GameHoldrand(RAND_STREAM_MAIN);
    unsigned parkMiller = g_randomSeed;

    s_traceTick = tick;
    s_tracePhase = s_phaseNames[phase];
    s_dumpNow = s_dumpEnabled && tick == s_dumpTick;
    s_hash = kHashOffset;

    VisitU32("gameTick", tick);
    VisitU32("rng.parkMiller", parkMiller);
    VisitU32("rng.crtHoldrand", holdrand);
    VisitUnits();
    VisitProjectiles();
    VisitPlayers();
    VisitFeatures();
    VisitWind();
    VisitMeteors();

    fprintf(s_trace, "%u %s %08x%08x\n", tick, s_phaseNames[phase], (unsigned)(s_hash >> 32), (unsigned)s_hash);
    if (phase == 7 || s_dumpNow) {
        s_hash = kHashOffset;
        VisitWorld();
        if (phase == 7)
            fprintf(s_trace, "%u %s %08x%08x\n", tick, s_phaseNames[8], (unsigned)(s_hash >> 32), (unsigned)s_hash);
    }
    if (phase == 7) {
        PathResultsClear(&s_pathResults);
        for (int i = 0; i < ES_COUNT; i++)
            EventResultsClear(&s_eventSections[i].results);
        fflush(s_trace);
        if (s_sound != nullptr)
            fflush(s_sound);
        if (s_events != nullptr)
            fflush(s_events);
        if (s_ui != nullptr)
            fflush(s_ui);
        DlFlush();
        if (s_dumpNow)
            fflush(s_dump);
    }
}

static void WriteTickRow()
{
    unsigned tick = GameU32(GAME_TICK);
    unsigned holdrand = GameHoldrand(RAND_STREAM_MAIN);
    unsigned parkMiller = g_randomSeed;

    s_traceTick = tick;
    s_tracePhase = "tick";
    s_dumpNow = s_dumpEnabled && tick == s_dumpTick;
    s_hash = kHashOffset;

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

    fprintf(s_trace, "%u tick %08x%08x\n", tick, (unsigned)(s_hash >> 32), (unsigned)s_hash);
    fflush(s_trace);
    if (s_dumpNow)
        fflush(s_dump);
}

static_assert(offsetof(Unit, playerIndex) == 0xff && offsetof(Unit, killCount) == 0xb8 && offsetof(Unit, group) == 0xac, "view: Unit");
static_assert(offsetof(Unit, carrier) == 0x86 && offsetof(Unit, script) == 0x9a && offsetof(Unit, list2) == 0x60, "view: Unit refs");
static_assert(offsetof(Unit, recentlyDamagedTimer) == 0xfa && offsetof(Unit, postTransferHoldoff) == 0xfb, "view: Unit timers");
static_assert(offsetof(Order, target) == 0x16 && offsetof(Order, pos) == 0x22 && offsetof(Order, id) == 0x36, "view: Order");
static_assert(offsetof(Order, progress) == 0x3e && offsetof(Order, flags_42) == 0x42 && offsetof(Order, created) == 0x46, "view: Order tail");
static_assert(offsetof(PlayerInfo, side) == 0x95 && offsetof(PlayerInfo, color) == 0x96 && offsetof(PlayerInfo, flags) == 0x9b, "view: PlayerInfo");

static ViewWeaponsReport s_viewReport;
static int s_viewCaptureKind;
static unsigned s_viewCaptureSlot;
static ViewRawEvent s_viewEvents[16384];
static unsigned char s_viewEventLoad[16384];
static unsigned s_viewEventTick[16384];
static unsigned s_viewEventCount;
static unsigned char* s_viewRadar;
static unsigned s_viewRadarUsed;
static unsigned s_viewRadarCapacity;
static PlayerView s_view;
static unsigned char s_viewBytes[sizeof(PlayerView)];

static void __stdcall ViewCaptureBegin(int, const char* name)
{
    unsigned slot;
    s_viewCaptureKind = 0;
    if (sscanf(name, "weaponsState.projectiles[%u]", &slot) == 1 && slot < VIEW_REPORT_PROJECTILES) {
        s_viewCaptureKind = 1;
        s_viewReport.projectileUsed[slot] = 1;
    } else if (sscanf(name, "weaponsState.explodedPieces[%u]", &slot) == 1 && slot < VIEW_REPORT_EXPLODED) {
        s_viewCaptureKind = 2;
        s_viewReport.exploded[slot].used = 1;
    } else if (sscanf(name, "weaponsState.debris[%u]", &slot) == 1 && slot < VIEW_REPORT_DEBRIS) {
        s_viewCaptureKind = 4;
        s_viewReport.debris[slot].used = 1;
    } else if (sscanf(name, "weaponsState.pieces[%u]", &slot) == 1 && slot < VIEW_REPORT_PIECES) {
        s_viewCaptureKind = 3;
        s_viewReport.pieces[slot].used = 1;
    }
    s_viewCaptureSlot = slot;
}

static void __stdcall ViewCaptureInt(const char* field, int index, int, unsigned int value)
{
    if (s_viewCaptureKind == 1) {
        ViewReportProjectile* p = &s_viewReport.projectiles[s_viewCaptureSlot];
        if (strcmp(field, "start.x") == 0) p->startX = (int)value;
        else if (strcmp(field, "start.y") == 0) p->startY = (int)value;
        else if (strcmp(field, "start.z") == 0) p->startZ = (int)value;
        else if (strcmp(field, "angles.bank") == 0) p->bank = (short)value;
        else if (strcmp(field, "angles.heading") == 0) p->heading = (short)value;
        else if (strcmp(field, "angles.pitch") == 0) p->pitch = (short)value;
        else if (strcmp(field, "propellerSpin") == 0) p->propellerSpin = (short)value;
        else if (strcmp(field, "radius") == 0) p->radius = (short)value;
        else if (strcmp(field, "active") == 0) p->active = (short)value;
        else if (strcmp(field, "spawnTick") == 0) p->spawnTick = value;
        else if (strcmp(field, "time") == 0) p->time = value;
    } else if (s_viewCaptureKind == 2) {
        ViewReportExploded* e = &s_viewReport.exploded[s_viewCaptureSlot];
        if (strcmp(field, "index") == 0) e->index = (int)value;
        else if (strcmp(field, "flags") == 0) e->flags = value;
        else if (strcmp(field, "rec.angle_10") == 0) e->angle10 = (short)value;
        else if (strcmp(field, "rec.angle_12") == 0) e->angle12 = (short)value;
        else if (strcmp(field, "rec.angle_14") == 0) e->angle14 = (short)value;
        else if (strcmp(field, "rec.pos.x") == 0) e->x = (int)value;
        else if (strcmp(field, "rec.pos.y") == 0) e->y = (int)value;
        else if (strcmp(field, "rec.pos.z") == 0) e->z = (int)value;
    } else if (s_viewCaptureKind == 4) {
        ViewReportDebris* e = &s_viewReport.debris[s_viewCaptureSlot];
        if (strcmp(field, "ref1.index") == 0) e->frame = (unsigned short)value;
        else if (strcmp(field, "ref2.index") == 0) e->shadowFrame = (unsigned short)value;
        else if (strcmp(field, "pos.x") == 0) e->x = (int)value;
        else if (strcmp(field, "pos.y") == 0) e->y = (int)value;
        else if (strcmp(field, "pos.z") == 0) e->z = (int)value;
        else if (strcmp(field, "angle_x") == 0) e->angleX = (short)value;
        else if (strcmp(field, "angle_y") == 0) e->angleY = (short)value;
        else if (strcmp(field, "angle_z") == 0) e->angleZ = (short)value;
    } else if (s_viewCaptureKind == 3) {
        ViewReportPiece* p = &s_viewReport.pieces[s_viewCaptureSlot];
        ViewReportFace* f = index >= 0 && index < VIEW_REPORT_PIECE_FACES ? &p->faces[index] : nullptr;
        if (strcmp(field, "firstFace") == 0) p->firstFace = (int)value;
        else if (strcmp(field, "faceCount") == 0) p->faceCount = (int)value;
        else if (strcmp(field, "vertexCount") == 0) p->vertexCount = (int)value;
        else if (f != nullptr && strcmp(field, "faces[%u].color") == 0) f->color = (int)value;
        else if (f != nullptr && strcmp(field, "faces[%u].nverts") == 0) f->count = (int)value;
        else if (f != nullptr && strcmp(field, "faces[%u].flags") == 0) f->flags = value;
    }
}

static void __stdcall ViewCaptureBytes(const char* field, int, const void* data, int size)
{
    if (s_viewCaptureKind == 3 && strcmp(field, "vertices") == 0 && size == (int)sizeof s_viewReport.pieces[0].vertices)
        memcpy(s_viewReport.pieces[s_viewCaptureSlot].vertices, data, (size_t)size);
}

static void __stdcall ViewCaptureHandle(const char* field, int index, int, unsigned int value)
{
    if (s_viewCaptureKind == 2 && strcmp(field, "unit") == 0)
        s_viewReport.exploded[s_viewCaptureSlot].unit = value;
    else if (s_viewCaptureKind == 2 && strcmp(field, "rec.desc") == 0)
        s_viewReport.exploded[s_viewCaptureSlot].desc = value;
    else if (s_viewCaptureKind == 3 && index >= 0 && index < VIEW_REPORT_PIECE_FACES) {
        ViewReportFace* f = &s_viewReport.pieces[s_viewCaptureSlot].faces[index];
        if (strcmp(field, "faces[%u].vindex") == 0) f->indices = value;
        else if (strcmp(field, "faces[%u].texFrame") == 0) f->pic = value;
        else if (strcmp(field, "faces[%u].texSrc") == 0) f->src = value;
    } else if (s_viewCaptureKind == 4) {
        ViewReportDebris* e = &s_viewReport.debris[s_viewCaptureSlot];
        if (strcmp(field, "obj") == 0) e->obj = value;
        else if (strcmp(field, "ref1.src") == 0) e->spriteSource = value;
        else if (strcmp(field, "ref2.src") == 0) e->shadowSource = value;
    }
}

static void __stdcall ViewCaptureRun(int)
{
}

static const StateWriter s_viewCapture = { ViewCaptureBegin, ViewCaptureInt, ViewCaptureBytes, ViewCaptureHandle, ViewCaptureRun };

const unsigned char* ViewHostGame(void)
{
    return (const unsigned char*)g_game;
}

const unsigned char* ViewHostRef(unsigned stored)
{
    return (const unsigned char*)RefAbs(stored);
}

void ViewHostUnitAccount(const unsigned char* unit, float out[4])
{
    EconAccount account;
    g_seams.economy->UnitAccount(Ref<Unit>((Unit*)unit).offset, &account);
    out[0] = account.metal.makePrev;
    out[1] = account.metal.usePrev;
    out[2] = account.energy.makePrev;
    out[3] = account.energy.usePrev;
}

int ViewHostOrderDrawMask(unsigned kind)
{
    return *(const int*)((const unsigned char*)g_missionOrderTableVec.Begin() + kind * ORDER_TABLE_STRIDE + 0xc);
}

const ViewWeaponsReport* ViewHostWeaponsReport(void)
{
    memset(&s_viewReport, 0, sizeof s_viewReport);
    s_viewCaptureKind = 0;
    g_seams.weapons->WriteState(&s_viewCapture);
    for (unsigned s = 0; s < VIEW_REPORT_EXPLODED; s++)
        s_viewReport.exploded[s].unitDef = s_explodedDef[s];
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

static ViewRawEvent* AddViewEvent(unsigned kind, unsigned flags, unsigned tick)
{
    if (!HarnessTestMode() || s_trace == nullptr)
        return nullptr;
    if (s_viewEventCount >= sizeof s_viewEvents / sizeof s_viewEvents[0]) {
        Fail("testmode: more sim events than the view's event buffer holds\n");
        return nullptr;
    }
    s_viewEventLoad[s_viewEventCount] = (unsigned char)(tick == 0);
    s_viewEventTick[s_viewEventCount] = tick;
    ViewRawEvent* e = &s_viewEvents[s_viewEventCount++];
    memset(e, 0, sizeof *e);
    e->kind = (unsigned short)kind;
    e->flags = (unsigned short)flags;
    return e;
}

static void RecordFrameEvent(const ViewRawEvent* e, int tick, const unsigned char* radar)
{
    ViewMessage m;
    memset(&m, 0, sizeof m);
    m.kind = e->kind;
    m.flags = e->flags;
    if (ViewIsRadarKind(e->kind)) {
        m.args[0] = PrRadar(tick, e->kind, radar, e->args[1]);
        PrEvent(tick, &m);
        return;
    }
    for (unsigned a = 0; a < 6; a++)
        m.args[a] = e->args[a];
    PrEvent(tick, &m);
    if (e->count > 6) {
        m.flags = 0x8000;
        for (unsigned a = 0; a < 6; a++)
            m.args[a] = e->args[6 + a];
        PrEvent(tick, &m);
    }
}

static void RecordAfterEndEvent(unsigned kind, unsigned flags, unsigned tick, const unsigned* args, unsigned count)
{
    if (!PrRecording())
        return;
    ViewRawEvent e;
    memset(&e, 0, sizeof e);
    e.kind = (unsigned short)kind;
    e.flags = (unsigned short)flags;
    e.count = count;
    for (unsigned i = 0; i < count && i < VIEW_REPORT_EVENT_ARGS; i++)
        e.args[i] = args[i];
    if (ViewRemovalEventReaches(&e))
        RecordFrameEvent(&e, (int)tick, nullptr);
}

void HarnessViewEvent(unsigned kind, unsigned flags, unsigned tick, const unsigned* args, unsigned count)
{
    if (!PrRecording() && !ViewIsMessageKind(kind))
        return;
    if (s_matchOver) {
        RecordAfterEndEvent(kind, flags, tick, args, count);
        return;
    }
    ViewRawEvent* e = AddViewEvent(kind, flags, tick);
    if (e == nullptr)
        return;
    e->count = count;
    for (unsigned i = 0; i < count && i < VIEW_REPORT_EVENT_ARGS; i++)
        e->args[i] = args[i];
    if (tick == 0 && PrRecording() && ViewLoadEventReaches(e))
        RecordFrameEvent(e, 0, nullptr);
}

void HarnessViewRadar(unsigned kind, unsigned tick, const unsigned char* bytes, unsigned size)
{
    if (!PrRecording() || !HarnessTestMode() || s_trace == nullptr)
        return;
    if (tick == 0 || s_matchOver) {
        ViewRawEvent load;
        memset(&load, 0, sizeof load);
        load.kind = (unsigned short)kind;
        load.count = 1;
        load.args[1] = size;
        RecordFrameEvent(&load, (int)tick, bytes);
        return;
    }
    ViewRawEvent* e = AddViewEvent(kind, 0, tick);
    if (e == nullptr)
        return;
    if (s_viewRadarUsed + size > s_viewRadarCapacity) {
        unsigned next = s_viewRadarCapacity != 0 ? s_viewRadarCapacity : 1u << 16;
        while (next < s_viewRadarUsed + size)
            next *= 2;
        unsigned char* grown = (unsigned char*)realloc(s_viewRadar, next);
        if (grown == nullptr) {
            Fail("testmode: out of memory for the radar snapshots of the view\n");
            return;
        }
        s_viewRadar = grown;
        s_viewRadarCapacity = next;
    }
    memcpy(s_viewRadar + s_viewRadarUsed, bytes, size);
    e->count = 1;
    e->args[0] = s_viewRadarUsed;
    e->args[1] = size;
    s_viewRadarUsed += size;
}

static void RecordFrameEvents(unsigned count)
{
    for (unsigned i = 0; i < count; i++) {
        const ViewRawEvent* e = &s_viewEvents[i];
        if (s_viewEventLoad[i] || !ViewFrameEventReaches(e))
            continue;
        bool radar = ViewIsRadarKind(e->kind) != 0;
        RecordFrameEvent(e, (int)s_viewEventTick[i], radar ? s_viewRadar + e->args[0] : nullptr);
    }
    s_viewRadarUsed = 0;
}

static void WriteViewRow()
{
    unsigned raw = s_viewEventCount;
    ViewFill(&s_view);
    unsigned size = ViewSerialize(&s_view, s_viewBytes);
    PrView(s_viewBytes, size);
    if (PrRecording()) {
        RecordFrameEvents(raw);
        ViewScanPoses((int)s_view.tick, 1);
    }
    DlSetMatch(1);
    s_hash = kHashOffset;
    HashBuf(s_viewBytes, size);
    unsigned tick = s_view.tick;
    fprintf(s_trace, "%u view %08x%08x\n", tick, (unsigned)(s_hash >> 32), (unsigned)s_hash);
    fflush(s_trace);
    bool wanted = s_dumpEnabled && tick == s_dumpTick;
    for (unsigned i = 0; i < s_frameCount; i++) {
        if (s_frameTicks[i] == tick)
            wanted = true;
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

static void TimingRow(unsigned long long kind, unsigned long long tick, unsigned long long ticks)
{
    if (s_timingCount + 3 > s_timingCapacity) {
        unsigned capacity = s_timingCapacity == 0 ? (s_ticks + 16) * 6 : s_timingCapacity * 2;
        unsigned long long* rows = (unsigned long long*)realloc(s_timingRows, capacity * sizeof *rows);
        if (rows == nullptr) {
            Fail("testmode: no memory for the timing rows\n");
            return;
        }
        s_timingRows = rows;
        s_timingCapacity = capacity;
    }
    s_timingRows[s_timingCount++] = kind;
    s_timingRows[s_timingCount++] = tick;
    s_timingRows[s_timingCount++] = ticks;
}

static void TimingStepBegin()
{
    if (s_timingLoad == 0) {
        s_timingLoad = host_time_counter() - s_timingInit;
        if (s_timingLoad == 0)
            s_timingLoad = 1;
    }
    s_timingMark = host_time_counter();
}

static void TimingStepEnd(unsigned tick)
{
    unsigned long long now = host_time_counter();
    TimingRow(0, tick, now - s_timingMark);
    s_timingMark = host_time_counter();
}

static void TimingFrame(unsigned tick)
{
    unsigned long long now = host_time_counter();
    if (s_timingLoad != 0)
        TimingRow(1, tick, now - s_timingMark);
    s_timingMark = host_time_counter();
}

static void TimingWrite()
{
    FILE* f = fopen("timing.txt", "wb");
    if (f == nullptr) {
        Fail("testmode: cannot write timing.txt\n");
        return;
    }
    unsigned long long total = host_time_counter() - s_timingInit;
    fprintf(f, "bt-timing 1\nload %I64u\nwall_counter %I64u\nwall_ms %u\n", s_timingLoad, total, host_time_ms() - s_timingStartMs);
    for (unsigned i = 0; i + 2 < s_timingCount; i += 3)
        fprintf(f, "%s %I64u %I64u\n", s_timingRows[i] == 0 ? "tick" : "frame", s_timingRows[i + 1], s_timingRows[i + 2]);
    fclose(f);
}

static void OpenTrace(unsigned controlWord)
{
    char commit[64];
    char exePath[MAX_PATH + 16];
    strcpy(commit, "unknown");
    DWORD len = host_file_exe_path(exePath, MAX_PATH);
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

    strcpy(s_commit, commit);
    if (s_timing) {
        if (s_dumpEnabled || s_record != 0 || s_replay != nullptr || s_presentPath[0] != '\0' || s_replayPath[0] != '\0')
            Fail("testmode: timing.on cannot be used with -testdump, -testrecord, -testcommands, -testreplay or -testpresent\n");
        return;
    }
    s_trace = fopen("trace.txt", "wb");
    if (s_trace == NULL)
        Fail("testmode: cannot write trace.txt\n");
    s_commands = fopen("commands.txt", "wb");
    if (s_commands == nullptr)
        Fail("testmode: cannot write commands.txt\n");
    fputs("bt-commands 3\n", s_commands);
    s_sound = fopen("sound.txt", "wb");
    if (s_sound == nullptr)
        Fail("testmode: cannot write sound.txt\n");
    setvbuf(s_sound, s_soundBuffer, _IOFBF, sizeof s_soundBuffer);
    fprintf(s_sound, "bt-sound 1\n");
    s_events = fopen("events.txt", "wb");
    if (s_events == nullptr)
        Fail("testmode: cannot write events.txt\n");
    setvbuf(s_events, s_eventsBuffer, _IOFBF, sizeof s_eventsBuffer);
    fprintf(s_events, "bt-events 1\n");
    s_ui = fopen("ui.txt", "wb");
    if (s_ui == nullptr)
        Fail("testmode: cannot write ui.txt\n");
    setvbuf(s_ui, s_uiBuffer, _IOFBF, sizeof s_uiBuffer);
    fprintf(s_ui, "bt-ui 2\n");
    DlOpen(s_displayAll);
    if (s_record != 0 && s_replay == nullptr && s_replayPath[0] == '\0')
        PrOpen(s_viewSeed, s_crtSeed);
    fprintf(s_trace, "bt-trace %d\ncommit %s\nscenario %s\ngame_seed %u\ncrt_seed %u\nview_seed %u\n"
                     "fpu_control_word 0x%05X\n",
            TRACE_FORMAT, commit, s_scenarioPath, s_gameSeed, s_crtSeed, s_viewSeed, controlWord);
    if (!QuirksAllOff(g_quirks))
        fprintf(s_trace, "quirks %08x %s\n", s_quirkHash, s_quirkSpec);
    if (s_pathfinderHpa)
        fprintf(s_trace, "pathfinder hpa\n");
    if (s_aiIdle)
        fprintf(s_trace, "ai idle\n");
    if (s_matchSetup.blockBytes != 0)
        fprintf(s_trace, "block_bytes %u\n", s_matchSetup.blockBytes);
    if (s_matchSetup.searchSteps != 0)
        fprintf(s_trace, "search_steps %u\n", s_matchSetup.searchSteps);
    if (s_dumpEnabled) {
        s_dump = fopen("dump.txt", "wb");
        if (s_dump == NULL)
            Fail("testmode: cannot write dump.txt\n");
        fprintf(s_dump, "bt-dump %d\n", TRACE_FORMAT);
    }
}
