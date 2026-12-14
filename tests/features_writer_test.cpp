#include <stdio.h>
#include <string.h>

#include "../src/state/block.h"
#include "../src/state/load_data.h"
#include "../src/graphics/object3do.h"
#include "../interfaces/host.h"
#include "../interfaces/seams.h"
#include "../src/util/engine_services.h"
#include "../interfaces/features.h"
#include "../src/state/sim_globals.h"
#include "../src/map/cell.h"
#include "../src/map/feature.h"
#include "../src/map/spot.h"
#include "../src/map/features.h"
#include "../src/map/string_ref_view.h"
#pragma pack(push, 1)
#include "../src/game/unit_resources.h"
#include "../src/network/player.h"
#include "../src/game/game.h"
#pragma pack(pop)

void* GetAllocLock()
{
    static void* lock;
    if (lock == 0)
        lock = host_mutex_create();
    return lock;
}

void (*g_outOfMemoryHandler)() = 0;
SimGlobals* g_simGlobals = 0;

int __stdcall HarnessTestMode()
{
    return 0;
}

static int g_failures;

extern "C" void HOST_CALL host_fatal(void*, const char* title, const char* text)
{
    printf("FAIL: host_fatal: %s: %s\n", title, text);
    g_failures++;
}

struct ConstructedElement {
    ConstructedElement();
    ~ConstructedElement();
    int value;
};
ConstructedElement::ConstructedElement() {}
ConstructedElement::~ConstructedElement() {}

Game* g_game;
Seams g_seams;

static void Check(bool ok, const char* what)
{
    if (!ok) {
        printf("FAIL: %s\n", what);
        g_failures++;
    }
}

static int s_effects;

SimGlobals& __stdcall SimCreate()
{
    static char storage[sizeof(SimGlobals)];
    return *(SimGlobals*)storage;
}
void __stdcall HarnessFeaturesEvent(const FeaturesEventHeader*, unsigned int, int) {}
void __stdcall EmitFrom(int, const void*, unsigned int)
{
    s_effects++;
}
void __stdcall RecordSimEvent(SimEventKind, unsigned int, const unsigned int*, unsigned int) {}
void __stdcall FatalError(const char* text)
{
    printf("FAIL: FatalError: %s\n", text);
    g_failures++;
}
int __cdecl GameRand(RandStream)
{
    return 0;
}
int __stdcall RandomInt(int)
{
    return 0;
}
static void* s_freed[16];
static int s_freedCount;
void __cdecl GameFreeThunk(void* p)
{
    if (s_freedCount < 16)
        s_freed[s_freedCount++] = p;
}
char* __stdcall BuildDataPath(char* out, const char*, const char*, const char*)
{
    return out;
}
void* __stdcall LoadObject3d(const char*)
{
    return 0;
}
Gaf* __stdcall LoadGaf(char*)
{
    return 0;
}
AnimSrc* __stdcall FindGafEntry(void*, const char*)
{
    return 0;
}
void __stdcall InitGafSequence(Handle*, GafEntry*, int) {}
int __stdcall StepGafSequence(Handle*)
{
    return 0;
}
GafFrame* __stdcall GetGafSequenceFrame(Handle*)
{
    return 0;
}
GafFrame* __stdcall GetGafFrame(FrameTable*, int)
{
    return 0;
}
void StringRefView::ReleaseRef() {}
TdfFile::TdfFile() {}
TdfFile::~TdfFile() {}
int TdfFile::LoadFile(const char*)
{
    return 0;
}
int TdfFile::SelectRecord(const char*)
{
    return 0;
}
void TdfFile::ResetCurrentRecord() {}
int TdfRecord::GetFieldInt(const char*, int def)
{
    return def;
}
double TdfRecord::GetFieldDouble(const char*, double def)
{
    return def;
}
int TdfRecord::GetFieldString(char*, char*, int, char*)
{
    return 0;
}

enum {
    kWidth = 16,
    kHeight = 16,
    kTicks = 90,
    kTamperTick = 40,
    kPlaced = 16,
    kTypes = 2,
    kFirstRemoveTick = 30,
    kRemoveStride = 2,
    kRemoved = 12,
    kNoFeature = 0xffff
};

static Cell* s_cells;

static unsigned long long Fnv(unsigned long long h, const void* p, unsigned int n)
{
    const unsigned char* b = (const unsigned char*)p;
    for (unsigned int i = 0; i < n; i++)
        h = (h ^ b[i]) * 0x100000001b3ull;
    return h;
}

static unsigned long long HashCells()
{
    return Fnv(0xcbf29ce484222325ull, s_cells, kWidth * kHeight * sizeof(Cell));
}

static void Restart()
{
    memset(s_cells, 0, kWidth * kHeight * sizeof(Cell));
    for (int i = 0; i < kWidth * kHeight; i++) {
        s_cells[i].feature = kNoFeature;
        s_cells[i].height = 100;
    }
    s_effects = 0;
}

static void Setup()
{
    SimBlockInit();
    g_game = (Game*)SimAlloc(sizeof(Game));
    g_game->width = kWidth;
    g_game->height = kHeight;
    s_cells = (Cell*)SimAlloc(kWidth * kHeight * sizeof(Cell));
    g_game->cells = s_cells;
    Feature* types = (Feature*)SimAlloc(kTypes * sizeof(Feature));
    memset(types, 0, kTypes * sizeof(Feature));
    for (int t = 0; t < kTypes; t++) {
        types[t].footprint.x = (short)(t + 1);
        types[t].footprint.y = (short)(t + 1);
        types[t].noobject = 1;
    }
    g_game->features = types;
    g_game->featureCount = kTypes;
    Restart();
}

static int PlacedX(int i)
{
    return (i % 8) * 2;
}

static int PlacedZ(int i)
{
    return (i / 8) * 2;
}

struct ScriptedEvent {
    union {
        FeaturesEventHeader h;
        FeaturesPlace place;
        FeaturesRemove remove;
    };
    unsigned int size;
};

static ScriptedEvent Event(int kind, int i)
{
    ScriptedEvent e;
    memset(&e, 0, sizeof e);
    if (kind == FEATURES_PLACE) {
        e.place.h.kind = kind;
        e.place.x = PlacedX(i);
        e.place.z = PlacedZ(i);
        e.place.feature = i % kTypes;
        e.place.owner = 10;
        e.size = sizeof(FeaturesPlace);
    } else {
        e.remove.h.kind = kind;
        e.remove.x = PlacedX(i);
        e.remove.z = PlacedZ(i);
        e.size = sizeof(FeaturesRemove);
    }
    return e;
}

static int Scripted(ScriptedEvent* out, int index, int tick)
{
    if (index != 0)
        return 0;
    if (tick < kPlaced) {
        *out = Event(FEATURES_PLACE, tick);
        return 1;
    }
    int removal = tick - kFirstRemoveTick;
    if (removal >= 0 && removal % kRemoveStride == 0 && removal / kRemoveStride < kRemoved) {
        *out = Event(FEATURES_REMOVE, removal / kRemoveStride);
        return 1;
    }
    return 0;
}

struct Run {
    unsigned long long cells[kTicks];
    int tampered;
    int placed;
    int removed;
};

static void Play(Run* run, bool tamper)
{
    Restart();
    run->tampered = -1;
    run->placed = 0;
    run->removed = 0;
    for (int t = 0; t < kTicks; t++) {
        ScriptedEvent e;
        for (int i = 0; Scripted(&e, i, t); i++) {
            if (tamper && t == kTamperTick && e.h.kind == FEATURES_REMOVE && run->tampered < 0) {
                run->tampered = t;
                continue;
            }
            int outcome = g_seams.features->Apply(&e.h, e.size);
            if (e.h.kind == FEATURES_PLACE)
                run->placed += outcome;
            else
                run->removed += outcome;
        }
        run->cells[t] = HashCells();
    }
}

static const Object3do* s_stateModel;
static int s_stateChildVertices;

static unsigned int __stdcall ObjectStateSizeOf(Object3do* model)
{
    s_stateModel = model;
    s_stateChildVertices = model->child != nullptr ? model->child->vertexCount : -1;
    return 0x40;
}

static bool Freed(const void* p)
{
    for (int i = 0; i < s_freedCount; i++)
        if (s_freed[i] == p)
            return true;
    return false;
}

static void OwnLoadData()
{
    static unsigned char region[0x10000];
    const unsigned base = 0x30100000;
    Check(host_mem_reserve_at((void*)base, 0x100000) != 0, "the load data range is free in the process");
    Check(host_mem_commit((void*)base, 0x100000) != nullptr, "the load data range commits");
    LoadDataAttach(region, base, sizeof region, FatalError);
    LoadDataMirror(nullptr);
    LoadDataBegin();
    unsigned model = LoadDataAlloc(2 * sizeof(Object3do));
    unsigned table = LoadDataAlloc(64);
    Object3do* nodes = (Object3do*)(region + (model - base));
    nodes[0].child = (Object3do*)(model + sizeof(Object3do));
    nodes[1].vertexCount = 7;
    LoadDataEnd();

    Check(LoadNative(model) == (void*)model, "a module's own model converts to an address the engine reads");
    Check(((Object3do*)LoadNative(model))->child->vertexCount == 7, "a pointer inside the module's model reads as the engine reads a native one");
    Check(LoadNativeOrOwn(table) == (void*)table, "a module's own frame table converts too");
    Check(LoadAddress(LoadNative(model + sizeof(Object3do))) == model + sizeof(Object3do), "a native view of an own node gives its load address back");
    Check(LoadDataIsOwn(model) && LoadDataIsOwn(table) && !LoadDataIsOwn(base + 0x8000), "own allocations are told from the rest of the region");

    Game* saved = g_game;
    Feature* types = (Feature*)SimAlloc(2 * sizeof(Feature));
    memset(types, 0, 2 * sizeof(Feature));
    types[0].footprint.x = 1;
    types[0].footprint.y = 1;
    types[0].object = (void*)model;
    types[1].flags = 1;
    types[1].anims = (Gaf*)table;
    g_game->features = types;
    g_game->featureCount = 2;
    Spot* entries = (Spot*)SimAlloc(0x800 * sizeof(Spot));
    memset(entries, 0, 0x800 * sizeof(Spot));
    for (int i = 0; i < 0x800; i++) {
        entries[i].prev = (short)(i - 1);
        entries[i].next = (short)(i + 1);
    }
    entries[0x7ff].next = -1;
    g_game->pool.entries = entries;
    g_game->pool.freeHead = 0;
    g_game->pool.usedHead = -1;
    g_game->pool.restHead = -1;

    ScriptsSeam scripts;
    memset(&scripts, 0, sizeof scripts);
    scripts.ObjectStateSize = ObjectStateSizeOf;
    g_seams.scripts = &scripts;
    Restart();
    ScriptedEvent e = Event(FEATURES_PLACE, 0);
    e.place.feature = 0;
    e.place.flags = FEATURES_HAS_POS | FEATURES_HAS_ROT;
    int placed = g_seams.features->Apply(&e.h, e.size);
    Check(placed == 1, "a feature with a model of the module's own is placed");
    Check(s_stateModel == (const Object3do*)model, "scripts.ObjectStateSize is handed the module's own model");
    Check(s_stateChildVertices == 7, "and reads the model's nodes through the pointers the module wrote");

    s_freedCount = 0;
    FreeFeaturePool();
    Check(!Freed((void*)model) && !Freed(LoadNative(model)), "the engine never frees a module's own model");
    Check(!Freed((void*)table), "the engine never frees a module's own frame table");
    Check(types[0].object == nullptr && types[1].anims == nullptr, "the fields are cleared as for any other type");
    g_game = saved;
    LoadDataAttach(nullptr, 0, 0, nullptr);
}

int main()
{
    Setup();
    FeaturesSeam seam;
    memset(&seam, 0, sizeof seam);
    seam.Apply = ApplyEvent;
    seam.GetCellFeature = GetCellFeature;
    g_seams.features = &seam;

    static Run plain, again, tampered;
    Play(&plain, false);
    Play(&again, false);
    Play(&tampered, true);
    Check(plain.placed == 0, "features with no object take no spot of the pool");
    Check(plain.removed == kRemoved, "every scripted REMOVE removes a feature");
    Check(plain.cells[0] != plain.cells[kPlaced], "PLACE events change the map's cells");
    Check(plain.cells[kTicks - 1] != plain.cells[kPlaced], "REMOVE events change the map's cells");
    Check(memcmp(&plain, &again, sizeof plain) == 0, "two runs of the default give the same cells at every tick");
    Check(tampered.tampered == kTamperTick, "the tampered pilot drops a REMOVE at the tampered tick");
    Check(tampered.removed == kRemoved - 1, "the tampered pilot removes one feature fewer");
    int first = -1;
    int differing = 0;
    for (int t = 0; t < kTicks; t++) {
        if (plain.cells[t] != tampered.cells[t]) {
            if (first < 0)
                first = t;
            differing++;
        }
    }
    Check(first == kTamperTick, "the map's cells differ first at the tampered tick");
    Check(differing == kTicks - kTamperTick, "the map's cells differ at every tick from the tampered tick on");
    printf("tampered tick %d, first differing tick %d, %d differing ticks\n", tampered.tampered, first, differing);
    OwnLoadData();

    printf(g_failures ? "FAILED\n" : "features_writer_test: all passed\n");
    return g_failures != 0;
}
