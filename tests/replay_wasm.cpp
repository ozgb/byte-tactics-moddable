#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../interfaces/host.h"
#include "../src/state/block.h"
#include "../src/state/load_data.h"
#include "../src/harness/replay_objects.h"
#include "../src/wasm/modules.h"
#include "../src/wasm/module_glue.h"
#include "replay_wasm.h"

namespace {

ModuleMemory s_memory;
unsigned s_loadDataBase;
GlueModule* s_glue;
char s_wasmPath[320];
char s_directory[320];
wl_loader* s_loader;
int s_active;
bool s_noBudgets;
const long kLargestFuelBudget = 2147483647;
void (*s_trapHook)(const char* errorClass, const char* text);
unsigned s_classWordsBytes;
unsigned s_classWordsHash;
const unsigned kTextBytes = 16384;
unsigned s_textBase;
unsigned s_textUsed;

void* s_library;
char s_libraryPath[360];

void* HOST_CALL KeepLibraryOpen(const char* path)
{
    if (s_library == nullptr || strcmp(s_libraryPath, path) != 0) {
        s_library = host_lib_open(path);
        strncpy(s_libraryPath, path, sizeof s_libraryPath - 1);
    }
    return s_library;
}

void HOST_CALL KeepLibraryClose(void*)
{
}

}

const char* ReplayWasmRefusal(const char* text)
{
    for (const char* line = text; line != nullptr; line = strchr(line, '\n'), line = line ? line + 1 : nullptr) {
        const char* p = line + strspn(line, " \t");
        if (strncmp(p, "import ", 7) != 0)
            continue;
        const char* name = p + 7;
        size_t length = strspn(name, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.");
        if (length > 0 && name[length] == ':' && name[length + 1] == ' ')
            return p;
    }
    return nullptr;
}

namespace {

const char* TrapClass(const char* text, bool outOfFuel)
{
    if (outOfFuel || strstr(text, "ran out of fuel") != nullptr)
        return "out_of_fuel";
    if (ReplayWasmRefusal(text) != nullptr)
        return "import";
    if (strstr(text, ": the handle table is full") != nullptr)
        return "glue";
    if (strstr(text, "unreachable") != nullptr)
        return "unreachable";
    if (strstr(text, "out of bounds memory") != nullptr)
        return "memory_access";
    if (strstr(text, "divide by zero") != nullptr || strstr(text, "integer overflow") != nullptr)
        return "divide";
    if (strstr(text, "indirect call") != nullptr || strstr(text, "uninitialized element") != nullptr)
        return "table";
    if (strstr(text, "stack") != nullptr)
        return "stack";
    return "trap";
}

void Stop(const char* what)
{
    printf("FAIL: %s: %s\n", s_wasmPath, what);
    exit(2);
}

void __cdecl OnTrap(void* user, const char* module, const char* message)
{
    char text[700];
    unsigned budget;
    const char* starved;
    (void)user;
    if (GlueFatalPending())
        return;
    int outOfFuel = GlueOutOfFuel(&budget, &starved);
    if (s_trapHook != nullptr)
        s_trapHook(TrapClass(message, outOfFuel != 0), message);
    if (outOfFuel) {
        sprintf(text, "%s ran out of fuel: it burned more than its fuel_budget of %u in one tick", starved, budget);
        Stop(text);
    }
    sprintf(text, "%s trapped: %s", module, message);
    Stop(text);
}

unsigned char* ReadModule(const char* path, size_t* size)
{
    FILE* file = fopen(path, "rb");
    if (file == nullptr)
        Stop("cannot read the module; build the wasm_runtime target (and wasm_runtime_inject for the injected one)");
    fseek(file, 0, SEEK_END);
    long length = ftell(file);
    fseek(file, 0, SEEK_SET);
    unsigned char* bytes = (unsigned char*)malloc((size_t)length);
    if (length <= 0 || fread(bytes, 1, (size_t)length, file) != (size_t)length)
        Stop("cannot read the module");
    fclose(file);
    *size = (size_t)length;
    return bytes;
}

void Release()
{
    if (s_loader != nullptr) {
        LoadDataPassOwn(0);
        LoadDataAttach(nullptr, 0, 0, nullptr);
        SimBlockAttach(nullptr);
        SimBlockReset();
        wl_destroy(s_loader);
        s_loader = nullptr;
    }
}

unsigned ClassWordsHash()
{
    const unsigned char* bytes = s_memory.base + wl_get_layout(s_loader)->load_data_base;
    unsigned hash = 2166136261u;
    for (unsigned i = 0; i < s_classWordsBytes; i++)
        hash = (hash ^ bytes[i]) * 16777619u;
    return hash;
}

void Check(int ok)
{
    if (!ok)
        Stop(s_loader == nullptr ? "the loader failed" : wl_error(s_loader));
}

}

const ModuleMemory* __stdcall ModulesMemory()
{
    return &s_memory;
}

void __stdcall ModulesFatal(const char* text)
{
    if (s_trapHook != nullptr) {
        const char* errorClass = TrapClass(text, false);
        if (strcmp(errorClass, "glue") != 0)
            errorClass = strncmp(text, "slot ", 5) == 0 ? "glue" : "fatal";
        s_trapHook(errorClass, text);
    }
    printf("FAIL: %s: %s\n", s_wasmPath, text);
    exit(2);
}

void __stdcall ModulesFatalOf(const char*, const char*, const char* text)
{
    ModulesFatal(text);
}

extern "C" void HOST_CALL host_log(const char* text)
{
    fputs(text, stdout);
}

void ReplayWasmSetTrapHook(void (*hook)(const char* errorClass, const char* text))
{
    s_trapHook = hook;
}

void ReplayWasmSelect(const char* wasmPath, const char* subsystem)
{
    if (strlen(wasmPath) >= sizeof s_wasmPath)
        Stop("the module path is too long");
    strcpy(s_wasmPath, wasmPath);
    strcpy(s_directory, wasmPath);
    size_t length = strlen(s_directory);
    while (length > 0 && s_directory[length - 1] != '\\' && s_directory[length - 1] != '/')
        length--;
    s_directory[length] = '\0';
    const char* stem = s_wasmPath + length;
    s_glue = nullptr;
    unsigned count;
    GlueModule* const* modules = GlueModules(&count);
    for (unsigned i = 0; i < count; i++) {
        const char* name = modules[i]->def->name;
        size_t n = strlen(name);
        if (subsystem != nullptr ? strcmp(subsystem, name) == 0 : strncmp(stem, name, n) == 0 && (stem[n] == '.' || stem[n] == '_'))
            s_glue = modules[i];
    }
    if (s_glue == nullptr)
        Stop("no WASM glue entry for the subsystem this module file is named after");
    s_active = 1;
}

bool ReplayWasmExports(const char* subsystem, const char* slot)
{
    if (s_glue == nullptr || strcmp(s_glue->def->name, subsystem) != 0)
        return false;
    for (unsigned i = 0; i < s_glue->def->slotCount; i++) {
        if (strcmp(s_glue->def->slots[i], slot) == 0)
            return true;
    }
    return false;
}

const char* ReplayWasmSubsystem()
{
    return s_glue == nullptr ? nullptr : s_glue->def->name;
}

bool ReplayWasmActive()
{
    return s_active != 0;
}

namespace {

void LoadModules(GlueModule* const* glues, const char* const* paths, unsigned count)
{
    char dll[360];
    char manifest[360];
    char error[400];
    unsigned used;
    if (s_loader == nullptr && SimBlockBase() != nullptr)
        SimBlockReset();
    Release();
    sprintf(dll, "%swasmtime_host.dll", s_directory);
    sprintf(manifest, "%smodules.json", s_directory);

    wl_config config;
    memset(&config, 0, sizeof config);
    config.dll_path = dll;
    config.open = KeepLibraryOpen;
    config.symbol = host_lib_symbol;
    config.close = KeepLibraryClose;
    config.on_trap = OnTrap;
    s_loader = wl_create(&config, error, sizeof error);
    if (s_loader == nullptr)
        Stop(error);
    Check(wl_load_manifest_file(s_loader, manifest));
    const wl_layout* layout = wl_get_layout(s_loader);
    if (!layout->has_block || layout->block_size != kSimBlockBytes || layout->block_max != kSimBlockCeilingBytes)
        Stop("the manifest's block does not match the sim block");
    Check(wl_create_memory(s_loader));
    s_memory.base = wl_memory_base(s_loader);
    s_memory.size = (unsigned)wl_memory_size(s_loader);
    if (layout->scratch_size <= 2 * kTextBytes)
        Stop("the scratch area is too small to hold the text results");
    s_memory.scratch = layout->scratch_base;
    s_memory.scratchSize = layout->scratch_size - kTextBytes;
    s_textBase = layout->scratch_base + layout->scratch_size - kTextBytes;
    s_textUsed = 0;
    SimBlockAttach(s_memory.base + layout->block_base);
    if (!layout->has_load_data)
        Stop("the manifest has no load_data region");
    s_loadDataBase = layout->load_data_base;
    LoadDataAttach(s_memory.base + layout->load_data_base, layout->load_data_base, layout->load_data_size, ModulesFatal);
    LoadDataPassOwn(1);
    unsigned classWords[256];
    unsigned classWordCount = ReplayClassWords(classWords, sizeof classWords / sizeof classWords[0]);
    if (classWordCount > sizeof classWords / sizeof classWords[0])
        Stop("the class word table is too long");
    LoadDataWriteClassWords(classWords, classWordCount);
    LoadDataMark();
    s_classWordsBytes = classWordCount * 4;
    s_classWordsHash = ClassWordsHash();

    Check(GlueInstall(s_loader, 0));
    for (unsigned i = 0; i < count; i++) {
        size_t size = 0;
        unsigned char* bytes = ReadModule(paths[i], &size);
        wl_module* module = wl_load_module_bytes(s_loader, glues[i]->def->name, bytes, size);
        Check(module != nullptr);
        free(bytes);
        long fuelBudget = 0;
        if (!wl_module_int(s_loader, glues[i]->def->name, "fuel_budget", &fuelBudget) || fuelBudget <= 0) {
            if (!s_noBudgets)
                Stop("the manifest has no fuel_budget");
            fuelBudget = kLargestFuelBudget;
        }
        Check(GlueBind(glues[i], s_loader, module, (unsigned)fuelBudget));
        GlueFuelClose(glues[i], &used);
    }
}

}

void ReplayWasmReload()
{
    const char* path = s_wasmPath;
    LoadModules(&s_glue, &path, 1);
}

void ReplayWasmReloadPair(const char* directory, const char* first, const char* second)
{
    char a[360];
    char b[360];
    sprintf(s_directory, "%s/", directory);
    sprintf(a, "%s%s_nesting.wasm", s_directory, first);
    sprintf(b, "%s%s_nesting.wasm", s_directory, second);
    strcpy(s_wasmPath, a);
    s_noBudgets = true;
    GlueModule* glues[2] = {GlueFind(first), GlueFind(second)};
    const char* paths[2] = {a, b};
    if (glues[0] == nullptr || glues[1] == nullptr)
        Stop("no WASM glue entry for a module of the nesting test");
    LoadModules(glues, paths, 2);
}

bool ReplayWasmClassWordsIntact()
{
    return s_loader == nullptr || ClassWordsHash() == s_classWordsHash;
}

void ReplayWasmNoBudgets()
{
    s_noBudgets = true;
}

const char* ReplayWasmText(const char* text)
{
    unsigned size = (unsigned)strlen(text) + 1;
    unsigned at = (s_textUsed + 7) & ~7u;
    if (s_loader == nullptr || size > kTextBytes || at > kTextBytes - size)
        Stop("the text results of one slot do not fit the replayer's text area");
    s_textUsed = at + size;
    char* out = (char*)s_memory.base + s_textBase + at;
    memcpy(out, text, size);
    return out;
}

void ReplayWasmTextRelease()
{
    s_textUsed = 0;
}

unsigned char* ReplayWasmLinear(unsigned address)
{
    return s_memory.base + address;
}

unsigned ReplayWasmLoadDataBase()
{
    return s_loadDataBase;
}

void ReplayWasmUseSeam()
{
    GlueUseSeam(s_glue);
}
