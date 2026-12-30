#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <map>
#include <vector>

#include "../src/state/block.h"
#include "../interfaces/seams.h"
#include "../src/util/engine_services.h"
#include "../interfaces/los_radar.h"
#include "../interfaces/map.h"
#include "../src/state/sim_globals.h"
#include "../src/units/unit_def.h"
#include "../src/util/vec3.h"
#include "../src/util/tdf.h"
#pragma pack(push, 1)
#include "../src/map/cell.h"
#include "../src/map/spatial_bucket.h"
#include "../src/game/unit_resources.h"
#include "../src/network/player.h"
#include "../src/units/unit.h"
#include "../src/game/game.h"
#pragma pack(pop)
#include "../src/game/map_events.h"
#include "../src/map/terrain.h"
#include "../src/map/line_of_sight.h"

Game* g_game;
Seams g_seams;
SimGlobals* g_simGlobals = 0;
void (*g_outOfMemoryHandler)() = 0;

static int g_failures;

static void Check(bool ok, const char* what)
{
    if (!ok) {
        printf("FAIL: %s\n", what);
        g_failures++;
    }
}

void* GetAllocLock()
{
    static void* lock;
    if (lock == 0)
        lock = host_mutex_create();
    return lock;
}

int __stdcall HarnessTestMode()
{
    return 0;
}

extern "C" void HOST_CALL host_fatal(void*, const char* title, const char* text)
{
    printf("FAIL: host_fatal: %s: %s\n", title, text);
    g_failures++;
}

void __stdcall FatalError(const char* text)
{
    printf("FAIL: FatalError: %s\n", text);
    g_failures++;
}

SimGlobals& __stdcall SimCreate()
{
    static char storage[sizeof(SimGlobals)];
    return *(SimGlobals*)storage;
}
int __stdcall RandomInt(int n)
{
    return n > 0 ? n - 1 : 0;
}
void __cdecl GameFreeThunk(void*) {}
int TdfRecord::GetFieldInt(const char*, int fallback)
{
    return fallback;
}
void __stdcall SchedPublish(int, const void*, unsigned int) {}

void __stdcall EmitFrom(int outbox, const void* data, unsigned int size)
{
    SchedPublish(outbox, data, size);
}
void __stdcall RecordSimEvent(SimEventKind, unsigned int, const unsigned int*, unsigned int) {}
void __stdcall HarnessMapEvent(const MapEventHeader*, unsigned int, int) {}
void __stdcall HarnessPlayersEvent(const PlayersEventHeader*, unsigned int, int) {}

void* __cdecl GameAllocThunk(size_t size) { return malloc(size); }
void __cdecl GameFreeIndirectThunk(int* p) { free(p); }

static FILE* s_out;
static std::vector<std::pair<int, unsigned int> > s_log;

static void __cdecl HookEnter(void*, const char*) {}
static void __cdecl HookLeave() {}
static std::map<void*, unsigned int> s_sizes;

static void __cdecl HookAdded(void* p, unsigned int size)
{
    s_sizes[p] = size;
    s_log.push_back(std::make_pair(0, size));
}
static void __cdecl HookRemoved(void* p)
{
    s_log.push_back(std::make_pair(1, s_sizes[p]));
    s_sizes.erase(p);
}
static const AllocHooks s_hooks = { HookEnter, HookLeave, HookAdded, HookRemoved };

static std::vector<char*> Fields(char* line)
{
    std::vector<char*> out;
    char* p = line;
    for (;;) {
        out.push_back(p);
        char* t = strchr(p, '\t');
        if (!t)
            break;
        *t = 0;
        p = t + 1;
    }
    return out;
}

static int HexDigit(char c)
{
    return c >= 'a' ? c - 'a' + 10 : c >= 'A' ? c - 'A' + 10 : c - '0';
}

static void PrintHex(const void* p, unsigned int n)
{
    const unsigned char* b = (const unsigned char*)p;
    fputc('"', s_out);
    for (unsigned int i = 0; i < n; i++)
        fprintf(s_out, "%02x", b[i]);
    fputc('"', s_out);
}

static void PrintLog()
{
    fprintf(s_out, "\"allocs\": [");
    for (size_t i = 0; i < s_log.size(); i++)
        fprintf(s_out, "%s[\"%s\", %u]", i ? ", " : "", s_log[i].first ? "free" : "alloc", s_log[i].second);
    fprintf(s_out, "], ");
    s_log.clear();
}

static void PrintState(bool hash)
{
    Grid2* g = &g_game->spatialGrid_1429f;
    unsigned int count = g->count > 0 ? (unsigned int)g->count : 0;
    fprintf(s_out, "\"width\": %u, \"height\": %u, \"count\": %d, \"widthFixed\": %d, \"heightFixed\": %d, ", g->width, g->height, g->count, g->widthFixed, g->heightFixed);
    fprintf(s_out, "\"overflow\": ");
    if (g_game->overflowBucket.get())
        PrintHex(g_game->overflowBucket.get(), 10);
    else
        fprintf(s_out, "null");
    fprintf(s_out, ", \"buckets\": ");
    if (g->cells.get() && hash) {
        unsigned long long h = 0xcbf29ce484222325ull;
        const unsigned char* b = (const unsigned char*)g->cells.get();
        for (unsigned int i = 0; i < count * 10; i++)
            h = (h ^ b[i]) * 0x100000001b3ull;
        fprintf(s_out, "\"fnv1a64:%08x%08x\"", (unsigned int)(h >> 32), (unsigned int)h);
    } else if (g->cells.get())
        PrintHex(g->cells.get(), count * 10);
    else
        fprintf(s_out, "null");
}

int main(int argc, char** argv)
{
    if (argc != 4 || strcmp(argv[1], "map_setup") != 0) {
        fprintf(stderr, "usage: core_map_adapter map_setup CALLS OUT\n");
        return 2;
    }
    FILE* in = fopen(argv[2], "rb");
    s_out = fopen(argv[3], "wb");
    if (!in || !s_out)
        return 2;
    SimBlockInit();
    g_allocHooks = &s_hooks;
    bool made = false;
    static char buf[1 << 20];
    while (fgets(buf, sizeof buf, in)) {
        size_t n = strlen(buf);
        while (n > 0 && (buf[n - 1] == '\n' || buf[n - 1] == '\r'))
            buf[--n] = 0;
        if (n == 0)
            continue;
        std::vector<char*> f = Fields(buf);
        const char* name = f[0];
        if (strcmp(name, "grid") == 0 && f.size() == 7) {
            int w = atoi(f[1]), h = atoi(f[2]);
            if (w < 1 || h < 1 || w > 4096 || h > 4096)
                return 2;
            g_game = (Game*)SimAlloc(sizeof(Game));
            memset(g_game, 0, sizeof(Game));
            g_game->width = w;
            g_game->height = h;
            g_game->baseX = atoi(f[3]);
            g_game->baseY = atoi(f[4]);
            g_game->seaLevel = (unsigned char)atoi(f[5]);
            g_game->cells = (Cell*)SimAlloc((unsigned int)w * h * sizeof(Cell));
            if (strcmp(f[6], "-") != 0) {
                if (strlen(f[6]) != (size_t)w * h * 2)
                    return 2;
                for (int i = 0; i < w * h; i++)
                    g_game->cells[i].high = (unsigned char)(HexDigit(f[6][2 * i]) * 16 + HexDigit(f[6][2 * i + 1]));
            }
            made = true;
            fprintf(s_out, "grid\tnull\n");
        } else if (made && strcmp(name, "allocate") == 0 && (f.size() == 1 || (f.size() == 2 && strcmp(f[1], "hash") == 0))) {
            s_log.clear();
            MapAllocateBuckets();
            fprintf(s_out, "allocate\t{");
            PrintLog();
            if (getenv("BT_CORE_FAULT") && strcmp(getenv("BT_CORE_FAULT"), "map_bucket") == 0 && g_game->spatialGrid_1429f.cells.get())
                ((unsigned char*)g_game->spatialGrid_1429f.cells.get())[2] ^= 1;
            PrintState(f.size() == 2);
            fprintf(s_out, "}\n");
        } else if (made && strcmp(name, "free") == 0 && f.size() == 1) {
            s_log.clear();
            MapFreeBuckets();
            fprintf(s_out, "free\t{");
            PrintLog();
            PrintState(false);
            fprintf(s_out, "}\n");
        } else {
            return 2;
        }
    }
    fclose(s_out);
    return g_failures ? 1 : 0;
}
