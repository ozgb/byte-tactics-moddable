#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#pragma pack(push, 1)
#include "../game/game.h"
#pragma pack(pop)

#include "../../interfaces/host.h"
#include "../state/block.h"
#include "../state/load_data.h"
#include "../game/data_files.h"
#include "../harness/replay_objects.h"
#include "../game/los_helpers.h"
#include "wasmloader.h"
#include "modules.h"
#include "module_glue.h"
#include "presentation_glue.h"

#pragma init_seg(lib)

namespace {

ModuleMemory s_memory;

struct Loaded {
    GlueModule* glue;
    unsigned staticsLow;
    unsigned staticsHigh;
    int haveBaseline;
    unsigned baselineLow;
    unsigned baselineHigh;
    unsigned fuelMax;
    int fuelMaxTick;
    int haveFuel;
    unsigned loadFuel;
    int loadFuelTick;
    int haveLoadFuel;
};

const unsigned kLoadedCapacity = 16;
const int kModulesValueBytes = 512;
Loaded s_loaded[kLoadedCapacity];
unsigned s_loadedCount;

int s_wasm;
int s_nestingWritten;
int s_nestingWrapped;
int s_testRun;
wl_loader* s_loader;
int s_timing;
int s_timingStarted;
unsigned s_timingMs;
unsigned s_timingFirstTick;
unsigned long long s_timingCounter;

void WhereText(char* text)
{
    if (g_game != nullptr)
        sprintf(text + strlen(text), " at tick %d", g_game->ticks);
    else
        strcat(text, " before the match");
}

void NoteRefusal(const char* kind, const char* module, const char* text)
{
    if (!s_testRun)
        return;
    FILE* file = fopen("modulestop.txt", "wb");
    if (file == nullptr)
        return;
    if (g_game != nullptr)
        fprintf(file, "%s %s tick %d\n%s\n", kind, module, g_game->ticks, text);
    else
        fprintf(file, "%s %s before-match\n%s\n", kind, module, text);
    fclose(file);
}

void __cdecl OnTrap(void* user, const char* module, const char* message)
{
    char text[700];
    unsigned budget;
    const char* starved;
    (void)user;
    if (GlueFatalPending() || PresentationGlueReadingFuel())
        return;
    if (PresentationGlueOutOfFuel(&budget)) {
        strcpy(text, "presentation ran out of fuel");
        WhereText(text);
        sprintf(text + strlen(text), ": it burned more than its fuel_budget of %u in one call", budget);
        NoteRefusal("fuel", "presentation", text);
        ModulesFatal(text);
    }
    if (GlueOutOfFuel(&budget, &starved)) {
        sprintf(text, "%s ran out of fuel", starved);
        WhereText(text);
        sprintf(text + strlen(text), ": it burned more than its fuel_budget of %u in one tick", budget);
        NoteRefusal("fuel", starved, text);
        ModulesFatal(text);
    }
    sprintf(text, "%s trapped", module);
    WhereText(text);
    strcat(text, ": ");
    strncat(text, message, sizeof text - strlen(text) - 1);
    if (strcmp(module, "presentation") == 0)
        PresentationGlueOneLine(text);
    NoteRefusal("trap", module, text);
    ModulesFatal(text);
}

void LoaderFatal(const char* module, const char* what)
{
    char text[700];
    sprintf(text, "%s", module);
    WhereText(text);
    strcat(text, ": ");
    strncat(text, what, sizeof text - strlen(text) - 1);
    NoteRefusal("load", module, text);
    ModulesFatal(text);
}

int HasSwitch(char* cmdLine, const char* name, char* value, int size)
{
    size_t length = strlen(name);
    for (char* p = cmdLine; *p != '\0'; p++) {
        if ((p[0] == '-' || p[0] == '/') && _strnicmp(p + 1, name, length) == 0 && p[1 + length] == '='
            && (p == cmdLine || isspace((unsigned char)p[-1]))) {
            char* q = p + 2 + length;
            char* start = q;
            while (*q != '\0' && !isspace((unsigned char)*q))
                q++;
            int n = (int)(q - start);
            int fits = n < size;
            if (!fits)
                n = size - 1;
            memcpy(value, start, n);
            value[n] = '\0';
            memset(p, ' ', q - p);
            return fits ? 1 : -1;
        }
    }
    return 0;
}

long ReadSigned(const unsigned char* data, size_t size, size_t* at, int* ok)
{
    long result = 0;
    int shift = 0;
    unsigned char byte = 0;
    while (*at < size) {
        byte = data[(*at)++];
        result |= (long)(byte & 0x7f) << shift;
        shift += 7;
        if ((byte & 0x80) == 0) {
            if (shift < 32 && (byte & 0x40) != 0)
                result |= -(1L << shift);
            return result;
        }
    }
    *ok = 0;
    return 0;
}

unsigned long ReadUnsigned(const unsigned char* data, size_t size, size_t* at, int* ok)
{
    unsigned long result = 0;
    int shift = 0;
    while (*at < size) {
        unsigned char byte = data[(*at)++];
        result |= (unsigned long)(byte & 0x7f) << shift;
        shift += 7;
        if ((byte & 0x80) == 0)
            return result;
    }
    *ok = 0;
    return 0;
}

int StackTop(const unsigned char* data, size_t size, unsigned* top)
{
    size_t at = 8;
    int ok = 1;
    if (size < 8 || memcmp(data, "\0asm\1\0\0\0", 8) != 0)
        return 0;
    while (at < size && ok) {
        unsigned char section = data[at++];
        unsigned long length = ReadUnsigned(data, size, &at, &ok);
        size_t body = at;
        if (section == 6) {
            unsigned long count = ReadUnsigned(data, size, &at, &ok);
            if (!ok || count == 0 || at + 3 > size || data[at + 2] != 0x41)
                return 0;
            at += 3;
            *top = (unsigned)ReadSigned(data, size, &at, &ok);
            return ok;
        }
        at = body + length;
    }
    return 0;
}

unsigned char* ReadFile(const char* path, size_t* size)
{
    FILE* file = fopen(path, "rb");
    if (file == nullptr)
        return nullptr;
    fseek(file, 0, SEEK_END);
    long length = ftell(file);
    fseek(file, 0, SEEK_SET);
    if (length <= 0) {
        fclose(file);
        return nullptr;
    }
    unsigned char* data = (unsigned char*)malloc((size_t)length);
    if (fread(data, 1, (size_t)length, file) != (size_t)length) {
        fclose(file);
        free(data);
        return nullptr;
    }
    fclose(file);
    *size = (size_t)length;
    return data;
}

void ManifestDigest(const unsigned char* data, size_t size, char* hex)
{
    unsigned lo = 0x84222325;
    unsigned hi = 0xcbf29ce4;
    for (size_t at = 0; at < size; at++) {
        if (data[at] == '\r')
            continue;
        lo ^= data[at];
        unsigned long long product = (unsigned long long)lo * 0x1b3u;
        hi = hi * 0x1b3u + (lo << 8) + (unsigned)(product >> 32);
        lo = (unsigned)product;
    }
    sprintf(hex, "%08x%08x", hi, lo);
}

void CheckManifest(const char* manifest)
{
    char text[900];
    char found[17];
    char exe[300];
    size_t size = 0;
    unsigned char* data = ReadFile(manifest, &size);
    if (data == nullptr) {
        FILE* file = fopen(manifest, "rb");
        if (file != nullptr) {
            fclose(file);
            sprintf(text, "%s is empty: rebuild the runtime (cmake --build build/modern --target wasm_runtime), or run with -modules=native", manifest);
        } else {
            sprintf(text, "%s is missing: build the wasm_runtime target (cmake --build build/modern --target wasm_runtime), or run with -modules=native", manifest);
        }
        ModulesFatal(text);
    }
    ManifestDigest(data, size, found);
    free(data);
    if (strcmp(found, GlueManifestDigest()) == 0)
        return;
    unsigned length = host_file_exe_path(exe, sizeof exe - 1);
    exe[length] = '\0';
    sprintf(text, "%s (digest %s) is not the manifest %s was built from (digest %s): the runtime and the exe come from different trees; rebuild the runtime (cmake --build build/modern --target wasm_runtime)",
            manifest, found, exe, GlueManifestDigest());
    ModulesFatal(text);
}

int HasModuleFile(const char* exe, const GlueModule* glue)
{
    char wasm[320];
    sprintf(wasm, "%s%s.wasm", exe, glue->def->name);
    FILE* file = fopen(wasm, "rb");
    if (file == nullptr)
        return 0;
    fclose(file);
    return 1;
}

int IsLoadable(const char* exe, const GlueModule* glue)
{
    if (!glue->def->blocked)
        return 1;
    return strcmp(glue->def->name, "presentation") != 0 && HasModuleFile(exe, glue);
}

void LoadModule(const char* exe, GlueModule* glue)
{
    char wasm[320];
    char text[700];
    const char* name = glue->def->name;
    sprintf(wasm, "%s%s.wasm", exe, name);
    size_t size = 0;
    unsigned char* bytes = ReadFile(wasm, &size);
    if (bytes == nullptr) {
        sprintf(text, "%s is missing: build the wasm_runtime target (cmake --build <dir> --target wasm_runtime), or run with -modules=native", wasm);
        ModulesFatal(text);
    }
    if (s_loadedCount == kLoadedCapacity)
        LoaderFatal(name, "too many modules");
    wl_module* module = wl_load_module_bytes(s_loader, name, bytes, size);
    unsigned top = 0;
    long dataBase = 0;
    if (module == nullptr)
        LoaderFatal(name, wl_error(s_loader));
    if (!StackTop(bytes, size, &top) || !wl_module_int(s_loader, name, "data_base", &dataBase))
        LoaderFatal(name, "cannot find the module's data base or stack top");
    free(bytes);
    Loaded& loaded = s_loaded[s_loadedCount++];
    memset(&loaded, 0, sizeof loaded);
    loaded.glue = glue;
    loaded.staticsLow = (unsigned)dataBase;
    loaded.staticsHigh = top - wl_get_layout(s_loader)->stack_size;
    long fuelBudget = 0;
    if (!wl_module_int(s_loader, name, "fuel_budget", &fuelBudget) || fuelBudget <= 0)
        LoaderFatal(name, "the manifest has no fuel_budget");
    if (!GlueBind(glue, s_loader, module, (unsigned)fuelBudget))
        LoaderFatal(name, wl_error(s_loader));
}

void Start(const char* only)
{
    char exe[300];
    char dll[320];
    char manifest[320];
    char error[400];
    char text[700];
    unsigned length = host_file_exe_path(exe, sizeof exe - 1);
    while (length > 0 && exe[length - 1] != '\\' && exe[length - 1] != '/')
        length--;
    exe[length] = '\0';
    sprintf(dll, "%swasmtime_host.dll", exe);
    sprintf(manifest, "%smodules.json", exe);
    CheckManifest(manifest);
    if (SimBlockBase() != nullptr)
        ModulesFatal("the sim block was reserved before the module loader started");

    wl_config config;
    memset(&config, 0, sizeof config);
    config.dll_path = dll;
    config.open = host_lib_open;
    config.symbol = host_lib_symbol;
    config.close = host_lib_close;
    config.on_trap = OnTrap;
    s_loader = wl_create(&config, error, sizeof error);
    if (s_loader == nullptr) {
        sprintf(text, "modules: %s", error);
        ModulesFatal(text);
    }
    if (!wl_load_manifest_file(s_loader, manifest))
        LoaderFatal("modules", wl_error(s_loader));
    const wl_layout* layout = wl_get_layout(s_loader);
    if (!layout->has_block || layout->block_size != kSimBlockBytes || layout->block_max != kSimBlockCeilingBytes)
        LoaderFatal("modules", "the manifest's block does not match the game's sim block");
    if (!layout->has_load_data)
        LoaderFatal("modules", "the manifest has no load_data region");
    if (!host_mem_reserve_at((void*)layout->load_data_base, layout->load_data_size)) {
        sprintf(text, "the load data range %#x to %#x is taken in the process, so a native pointer could equal a load address",
                layout->load_data_base, layout->load_data_base + layout->load_data_size);
        LoaderFatal("modules", text);
    }
    if (host_mem_commit((void*)layout->load_data_base, layout->load_data_size) == nullptr)
        LoaderFatal("modules", "the load data range cannot be committed for the engine's reads of a module's own data");
    if (!wl_create_memory(s_loader))
        LoaderFatal("modules", wl_error(s_loader));
    s_memory.base = wl_memory_base(s_loader);
    s_memory.size = (unsigned)wl_memory_size(s_loader);
    s_memory.scratch = layout->scratch_base;
    s_memory.scratchSize = layout->scratch_size;
    SimBlockAttach(s_memory.base + layout->block_base);
    LoadDataAttach(s_memory.base + layout->load_data_base, layout->load_data_base, layout->load_data_size, ModulesFatal);
    LoadDataMirror(BindOwnModelTextures);
    unsigned classWords[256];
    unsigned classWordCount = ReplayClassWords(classWords, sizeof classWords / sizeof classWords[0]);
    if (classWordCount > sizeof classWords / sizeof classWords[0])
        LoaderFatal("modules", "the class word table is too long");
    LoadDataWriteClassWords(classWords, classWordCount);

    if (!GlueInstall(s_loader, s_timing))
        LoaderFatal("modules", wl_error(s_loader));
    unsigned moduleCount;
    GlueModule* const* modules = GlueModules(&moduleCount);
    for (unsigned i = 0; i < moduleCount; i++) {
        GlueModule* glue = modules[i];
        int blocked = wl_module_blocked(s_loader, glue->def->name);
        if (blocked != glue->def->blocked)
            LoaderFatal(glue->def->name, "the manifest and the glue tables disagree on whether the module builds");
    }
    int selected[kLoadedCapacity] = {};
    if (only != nullptr) {
        if (moduleCount > kLoadedCapacity)
            LoaderFatal("modules", "too many modules");
        char list[512];
        strcpy(list, only);
        for (char* name = list;;) {
            char* comma = strchr(name, ',');
            if (comma != nullptr)
                *comma = '\0';
            if (*name == '\0')
                LoaderFatal("modules", "-modules: empty name in the list");
            if (_stricmp(name, "native") == 0 || _stricmp(name, "wasm") == 0) {
                sprintf(text, "-modules: %s cannot be mixed with module names", name);
                LoaderFatal("modules", text);
            }
            unsigned at = 0;
            while (at < moduleCount && _stricmp(modules[at]->def->name, name) != 0)
                at++;
            if (at == moduleCount) {
                sprintf(text, "-modules: no module %s in the manifest", name);
                LoaderFatal("modules", text);
            }
            if (!IsLoadable(exe, modules[at])) {
                sprintf(text, "-modules names it, but its entry is blocked and no clean-room %s.wasm is beside the exe", modules[at]->def->name);
                LoaderFatal(modules[at]->def->name, text);
            }
            if (selected[at]) {
                sprintf(text, "-modules: %s is named twice", name);
                LoaderFatal("modules", text);
            }
            selected[at] = 1;
            if (comma == nullptr)
                break;
            name = comma + 1;
        }
    }
    for (unsigned i = 0; i < moduleCount; i++)
        if (IsLoadable(exe, modules[i]) && (only == nullptr || selected[i]))
            LoadModule(exe, modules[i]);
}

}

const ModuleMemory* __stdcall ModulesMemory()
{
    return &s_memory;
}

wl_loader* __stdcall ModulesLoader()
{
    return s_loader;
}

void __stdcall ModulesFatalOf(const char* kind, const char* module, const char* text)
{
    NoteRefusal(kind, module, text);
    ModulesFatal(text);
}

void __stdcall ModulesFatal(const char* text)
{
    host_log(text);
    host_log("\n");
    if (s_testRun)
        host_exit(2);
    host_fatal(nullptr, "Byte Tactics", text);
}

void __stdcall ModulesHideSwitch(char* cmdLine)
{
    char mode[kModulesValueBytes];
    HasSwitch(cmdLine, "modules", mode, sizeof mode);
    if (s_wasm)
        for (unsigned i = 0; i < s_loadedCount; i++)
            GlueUseSeam(s_loaded[i].glue);
}

namespace {

struct Starter {
    Starter()
    {
        char line[1024];
        char mode[kModulesValueBytes];
        strncpy(line, host_command_line(), sizeof line - 1);
        line[sizeof line - 1] = '\0';
        s_testRun = strstr(line, "testmode") != nullptr;
        if (s_testRun) {
            FILE* on = fopen("moduletime.on", "rb");
            s_timing = on != nullptr;
            if (on != nullptr)
                fclose(on);
        }
        s_wasm = 1;
        const char* only = nullptr;
        int found = HasSwitch(line, "modules", mode, sizeof mode);
        if (found < 0)
            ModulesFatal("-modules: the list of module names is too long");
        if (found > 0) {
            if (_stricmp(mode, "native") == 0)
                s_wasm = 0;
            else if (_stricmp(mode, "wasm") != 0)
                only = mode;
        }
        if (s_wasm)
            Start(only);
    }
};

Starter s_starter;

}

namespace {

void WriteTiming(unsigned tick)
{
    static char body[8192];
    unsigned long long overheadStart = host_time_counter();
    for (int i = 0; i < 20000; i++)
        host_time_counter();
    unsigned long long overhead = (host_time_counter() - overheadStart) / 20000;
    unsigned long long counter = host_time_counter() - s_timingCounter;
    unsigned ms = host_time_ms() - s_timingMs;
    GlueTimingReport(body);
    FILE* file = fopen("moduletime.txt", "wb");
    if (file != nullptr) {
        fprintf(file, "bt-moduletime 1\nmode\t%s\nticks\t%u\nwall_counter\t%I64u\nwall_ms\t%u\ntimer_cost\t%I64u\n%s",
                s_wasm ? "wasm" : "native", tick - s_timingFirstTick + 1, counter, ms, overhead, body);
        fclose(file);
    } else {
        ModulesFatal("testmode: cannot write moduletime.txt");
    }
}

void WrapNativeForNesting()
{
    s_nestingWrapped = 1;
    unsigned count;
    GlueModule* const* modules = GlueModules(&count);
    for (unsigned i = 0; i < count; i++) {
        int isLoaded = 0;
        for (unsigned j = 0; j < s_loadedCount; j++)
            isLoaded |= s_loaded[j].glue == modules[i];
        int timed = s_timing && !modules[i]->def->blocked;
        if (!isLoaded && !timed)
            GlueTimeNative(modules[i]);
    }
}

void TimingTick(unsigned tick)
{
    if (!s_timingStarted) {
        s_timingStarted = 1;
        s_timingFirstTick = tick;
        s_timingMs = host_time_ms();
        s_timingCounter = host_time_counter();
        unsigned count;
        GlueModule* const* modules = GlueModules(&count);
        for (unsigned i = 0; i < count; i++) {
            int isLoaded = 0;
            for (unsigned j = 0; j < s_loadedCount; j++)
                isLoaded |= s_loaded[j].glue == modules[i];
            if (!modules[i]->def->blocked && !isLoaded)
                GlueTimeNative(modules[i]);
        }
    }
    if (tick % 600 == 0)
        WriteTiming(tick);
}

}

namespace {

void CheckStatics(Loaded& loaded, unsigned tick, int retake)
{
    if (retake)
        loaded.haveBaseline = 0;
    unsigned skip[GLUE_WORD_COUNT];
    unsigned skipCount;
    GlueDataRanges(loaded.glue, skip, &skipCount);
    unsigned lo = 0x84222325;
    unsigned hi = 0xcbf29ce4;
    for (unsigned at = loaded.staticsLow; at < loaded.staticsHigh; at++) {
        int skipped = 0;
        for (unsigned i = 0; i < skipCount; i++)
            skipped |= at >= skip[i] && at < skip[i] + 4;
        if (skipped)
            continue;
        lo ^= s_memory.base[at];
        unsigned long long product = (unsigned long long)lo * 0x1b3u;
        lo = (unsigned)product;
        hi = hi * 0x1b3u + (unsigned)(product >> 32);
    }
    if (!loaded.haveBaseline) {
        loaded.haveBaseline = 1;
        loaded.baselineLow = lo;
        loaded.baselineHigh = hi;
        return;
    }
    if (lo != loaded.baselineLow || hi != loaded.baselineHigh) {
        char text[200];
        sprintf(text, "%s kept state between ticks: its statics changed at tick %u", loaded.glue->def->name, tick);
        ModulesFatal(text);
    }
}

}

void __stdcall ModulesCheckStatics(unsigned tick)
{
    if (s_timing)
        TimingTick(tick);
    LoadDataCheck(tick);
    if (!s_wasm)
        return;
    if (s_testRun && !s_nestingWrapped)
        WrapNativeForNesting();
    int fuelChanged = 0;
    int depth;
    int depthTick;
    if (GlueNestingMax(&depth, &depthTick) && depth > s_nestingWritten) {
        s_nestingWritten = depth;
        fuelChanged = 1;
    }
    for (unsigned i = 0; i < s_loadedCount; i++) {
        Loaded& loaded = s_loaded[i];
        unsigned used;
        int loadTick;
        if (GlueFuelTakeLoad(loaded.glue, &used, &loadTick) && (!loaded.haveLoadFuel || used > loaded.loadFuel)) {
            loaded.haveLoadFuel = 1;
            loaded.loadFuel = used;
            loaded.loadFuelTick = loadTick;
            fuelChanged = 1;
        }
        if (GlueFuelClose(loaded.glue, &used) && (!loaded.haveFuel || used > loaded.fuelMax)) {
            loaded.haveFuel = 1;
            loaded.fuelMax = used;
            loaded.fuelMaxTick = (int)tick;
            fuelChanged = 1;
        }
    }
    if (fuelChanged) {
        FILE* file = fopen("fuel.txt", "wb");
        if (file != nullptr) {
            fprintf(file, "bt-fuel 3\n");
            if (s_nestingWritten > 0) {
                GlueNestingMax(&depth, &depthTick);
                fprintf(file, "-\tnesting\t%d\t%d\n", depth, depthTick);
            }
            for (unsigned i = 0; i < s_loadedCount; i++) {
                if (s_loaded[i].haveLoadFuel)
                    fprintf(file, "%s\tload\t%u\t%d\n", s_loaded[i].glue->def->name, s_loaded[i].loadFuel, s_loaded[i].loadFuelTick);
                if (s_loaded[i].haveFuel)
                    fprintf(file, "%s\ttick\t%u\t%d\n", s_loaded[i].glue->def->name, s_loaded[i].fuelMax, s_loaded[i].fuelMaxTick);
            }
            fclose(file);
        } else {
            ModulesFatal("testmode: cannot write fuel.txt");
        }
    }
    int retake = LoadDataTakeBracketClosed();
    for (unsigned i = 0; i < s_loadedCount; i++)
        CheckStatics(s_loaded[i], tick, retake);
}
