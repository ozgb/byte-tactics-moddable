#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../interfaces/host.h"
#include "../interfaces/presentation.h"
#include "../src/harness/display_replay.h"
#include "../src/harness/presentation_host.h"
#include "../src/wasm/modules.h"
#include "../src/wasm/presentation_glue.h"
#include "wasmloader.h"

namespace {

ModuleMemory s_memory;
wl_loader* s_loader;
FILE* s_out;

void Fail(const char* what)
{
    fprintf(stderr, "core_presentation_adapter: %s\n", what);
    exit(2);
}

const char* Refusal(const char* text)
{
    for (const char* line = text; line != nullptr; line = strchr(line, '\n'), line = line ? line + 1 : nullptr) {
        const char* p = line + strspn(line, " \t");
        if (strncmp(p, "import ", 7) != 0)
            continue;
        const char* name = p + 7;
        size_t length = strspn(name, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_");
        if (length > 0 && name[length] == ':' && name[length + 1] == ' ')
            return p;
    }
    return nullptr;
}

const char* TrapClass(const char* text)
{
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

void EndRun(const char* errorClass, const char* text)
{
    fprintf(s_out, "presentation\t{\"error\": \"%s\", \"modules\": [\"presentation\"]", errorClass);
    if (text != nullptr) {
        fputs(", \"message\": \"", s_out);
        for (const char* p = text; *p != '\0' && *p != '\r' && *p != '\n'; p++) {
            unsigned char c = (unsigned char)*p;
            if (c == '"' || c == '\\')
                fprintf(s_out, "\\%c", c);
            else if (c < 0x20 || c >= 0x7f)
                fprintf(s_out, "\\u%04x", c);
            else
                fputc(c, s_out);
        }
        fputc('"', s_out);
    }
    fputs("}\n", s_out);
    fclose(s_out);
    exit(0);
}

void WL_CALL OnTrap(void*, const char*, const char* message)
{
    unsigned budget;
    if (PresentationGlueOutOfFuel(&budget))
        EndRun("out_of_fuel", nullptr);
    const char* refusal = Refusal(message);
    if (refusal != nullptr)
        EndRun("import", refusal);
    EndRun(TrapClass(message), nullptr);
}

void Quiet(const char*)
{
}

void QuietSound(unsigned, const char*, const char*, const int*, const int*)
{
}

void QuietInput(unsigned, int, int, int)
{
}

void QuietScroll(unsigned, int, int)
{
}

void QuietView(unsigned, unsigned)
{
}

void QuietUnits(unsigned, const char*, int, unsigned, const int*)
{
}

void QuietCommand(unsigned, const void*, unsigned)
{
}

void QuietFrame(const PhFrameRecord*)
{
}

void QuietSpeed(unsigned, int)
{
}

const PhSinks kSinks = { Quiet, QuietSound, QuietInput, QuietScroll, QuietView, QuietUnits, QuietCommand, Quiet, QuietFrame, QuietFrame,
                         nullptr, QuietSpeed };

void Directory(const char* file, char* out, size_t size)
{
    size_t length = strlen(file);
    while (length > 0 && file[length - 1] != '\\' && file[length - 1] != '/')
        length--;
    if (length + 32 >= size)
        Fail("the module path is too long");
    memcpy(out, file, length);
    out[length] = '\0';
}

void Present(const char* module)
{
    char directory[320];
    char dll[360];
    char manifest[360];
    char error[400];
    Directory(module, directory, sizeof directory);
    sprintf(dll, "%swasmtime_host.dll", directory);
    sprintf(manifest, "%smodules.json", directory);
    wl_config config;
    memset(&config, 0, sizeof config);
    config.dll_path = dll;
    config.open = host_lib_open;
    config.symbol = host_lib_symbol;
    config.close = host_lib_close;
    config.on_trap = OnTrap;
    s_loader = wl_create(&config, error, sizeof error);
    if (s_loader == nullptr)
        Fail(error);
    if (!wl_load_manifest_file(s_loader, manifest) || !wl_create_memory(s_loader))
        Fail(wl_error(s_loader));
    const wl_layout* layout = wl_get_layout(s_loader);
    s_memory.base = wl_memory_base(s_loader);
    s_memory.size = (unsigned)wl_memory_size(s_loader);
    s_memory.scratch = layout->scratch_base;
    s_memory.scratchSize = layout->scratch_size;
    PhSetSinks(&kSinks);
    PhHeader header = { 0, 640, 480 };
    const char* failure = nullptr;
    PhFeed* feed = PresentationModuleFeedOpen(module, &header, &failure);
    if (feed == nullptr)
        Fail(failure);
    PresentationFrameInput input;
    memset(&input, 0, sizeof input);
    failure = feed->begin(feed->state, &input);
    if (failure != nullptr)
        Fail(failure);
    failure = feed->finish(feed->state);
    if (failure != nullptr)
        Fail(failure);
    feed->close(feed->state);
    wl_destroy(s_loader);
    s_loader = nullptr;
    fputs("presentation\tnull\n", s_out);
    fflush(s_out);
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

void __stdcall ModulesFatal(const char* text)
{
    Fail(text);
}

void __stdcall ModulesFatalOf(const char*, const char*, const char* text)
{
    ModulesFatal(text);
}

void DdRefuseSet(jmp_buf*)
{
}

const char* DdRefusal(void)
{
    return "the adapter draws nothing";
}

extern "C" void HOST_CALL host_log(const char* text)
{
    fputs(text, stderr);
}

int main(int argc, char** argv)
{
    if (argc != 4 || strcmp(argv[1], "host") != 0)
        Fail("usage: core_presentation_adapter host CALLS OUT");
    FILE* calls = fopen(argv[2], "rb");
    if (calls == nullptr)
        Fail("cannot read the calls");
    s_out = fopen(argv[3], "wb");
    if (s_out == nullptr)
        Fail("cannot write the results");
    char line[1024];
    while (fgets(line, sizeof line, calls) != nullptr) {
        size_t length = strlen(line);
        while (length > 0 && (line[length - 1] == '\n' || line[length - 1] == '\r'))
            line[--length] = '\0';
        if (length == 0)
            continue;
        if (strncmp(line, "presentation\t", 13) != 0 || strchr(line + 13, '\t') != nullptr)
            Fail("not a presentation call");
        Present(line + 13);
    }
    fclose(calls);
    fclose(s_out);
    return 0;
}
