#include <setjmp.h>
#include <algorithm>
#include <stdlib.h>
#include <string.h>

#define TdfFile CoreTdfFile
#define TdfRecord CoreTdfRecord
#define TdfField CoreTdfField
#define TdfRecordList CoreTdfRecordList
#define TdfFieldList CoreTdfFieldList
#define TdfFieldVector CoreTdfFieldVector
#define TranslationTable CoreTranslationTable
#define ReleasePair CoreReleasePair
#define LoadTranslations CoreLoadTranslations
#define Translate CoreTranslate
#define FindTranslation CoreFindTranslation
#define GetLocalizedString CoreGetLocalizedString
#define AssignPairRange CoreAssignPairRange
#define AssignPairRangeBack CoreAssignPairRangeBack
#define ConstructPair CoreConstructPair
#define EmitTdfFieldDestructor CoreEmitTdfFieldDestructor
#define FatalError CoreTdfFatal
#define ComputeChecksum CoreTdfChecksum
#include "../src/util/tdf.cpp"
#undef FatalError
#undef ComputeChecksum

#include "../src/wasm/module_glue.h"
#include "replay_core_tdf.h"

CoreTranslationTable* g_translations;

StringRef::StringRef()
{
    int* block = (int*)malloc(sizeof(int) + 1);
    *block = 1;
    data = (char*)(block + 1);
    *data = 0;
}

StringRef::StringRef(const StringRef& other)
{
    data = other.data;
    ((int*)data)[-1]++;
}

StringRef::StringRef(const char* text)
{
    if (text == 0)
        text = "";
    int* block = (int*)malloc(strlen(text) + 1 + sizeof(int));
    *block = 1;
    data = (char*)(block + 1);
    strcpy(data, text);
}

void StringRef::ReleaseRef()
{
    if (--((int*)data)[-1] == 0)
        free((int*)data - 1);
}

StringRef* StringRef::AssignText(const char* text)
{
    StringRef copy(text);
    Assign(&copy);
    return this;
}

int __stdcall CoreTdfChecksum(unsigned char* data, int len)
{
    unsigned char a = 0, b = 0, c = 0, d = 0;
    for (int i = 0; i < len; i++, data++) {
        a += *data;
        b ^= *data;
        c += i ^ *data;
        d ^= i + *data;
    }
    return (d << 24) | (c << 16) | (b << 8) | a;
}

char* __cdecl GameStrdup(const char* s)
{
    char* p = (char*)SimAlloc(strlen(s) + 1);
    strcpy(p, s);
    return p;
}

void __cdecl AllocNotifyNop(int) {}

namespace {

jmp_buf s_parseFailed;
bool s_parsing;
struct Named {
    const void* record;
    unsigned ordinal;
};

std::vector<Named> s_records;
unsigned s_named;

struct Is {
    const void* record;
    bool operator()(const Named& n) const { return n.record == record; }
};

void Own(CoreTdfRecord* record)
{
    if (record == nullptr)
        return;
    Named named = { record, ++s_named };
    s_records.push_back(named);
    for (CoreTdfRecord** child = record->children.first; child != nullptr && child < record->children.last; child++)
        Own(*child);
}

void Collect(CoreTdfRecord* record, std::vector<const void*>& tree)
{
    if (record == nullptr)
        return;
    tree.push_back(record);
    for (CoreTdfRecord** child = record->children.first; child != nullptr && child < record->children.last; child++)
        Collect(*child, tree);
}

void Forget(const std::vector<const void*>& tree)
{
    for (size_t i = 0; i < tree.size(); i++) {
        Is is = { tree[i] };
        s_records.erase(std::remove_if(s_records.begin(), s_records.end(), is), s_records.end());
    }
}

void Disown(CoreTdfRecord* record)
{
    std::vector<const void*> tree;
    Collect(record, tree);
    Forget(tree);
}

char s_unchanged;

bool Owned(const void* record)
{
    return record == nullptr || CoreTdfRecordOrdinal(record) != 0;
}

struct Quiet {
    bool busy;
    Quiet() : busy(ReplayAnswerBusy())
    {
        ReplayAnswerBusy() = true;
    }
    ~Quiet()
    {
        ReplayAnswerBusy() = busy;
    }
};

}

unsigned CoreTdfRecordOrdinal(const void* record)
{
    Is is = { record };
    std::vector<Named>::iterator it = std::find_if(s_records.begin(), s_records.end(), is);
    return it == s_records.end() ? 0 : it->ordinal;
}

void __stdcall CoreTdfFatal(const char* message)
{
    GlueDeferFatal(message);
    if (s_parsing)
        longjmp(s_parseFailed, 1);
}

int CoreTdfLoadFile(void* file, const char* path)
{
    Quiet quiet;
    CoreTdfFile* f = (CoreTdfFile*)file;
    if (!Owned(f->root) || !Owned(f->current))
        return 0;
    std::vector<const void*> before;
    Collect(f->root, before);
    CoreTdfRecord* current = f->current;
    f->current = (CoreTdfRecord*)&s_unchanged;
    int result = 0;
    s_parsing = true;
    if (setjmp(s_parseFailed) == 0)
        result = f->LoadFile(path);
    s_parsing = false;
    if (f->current == (CoreTdfRecord*)&s_unchanged) {
        f->current = current;
    } else {
        Forget(before);
        Own(f->root);
    }
    f->flags = 0;
    return result;
}

int CoreTdfSelectRecord(void* file, const char* name)
{
    Quiet quiet;
    CoreTdfFile* f = (CoreTdfFile*)file;
    if (f->root == nullptr || !Owned(f->root) || !Owned(f->current))
        return 0;
    return f->SelectRecord(name);
}

int CoreTdfSelectRecordAt(void* file, int index)
{
    Quiet quiet;
    CoreTdfFile* f = (CoreTdfFile*)file;
    if (f->root == nullptr || !Owned(f->root) || !Owned(f->current))
        return 0;
    return f->SelectRecordAt(index);
}

void CoreTdfDestruct(void* file)
{
    Quiet quiet;
    CoreTdfFile* f = (CoreTdfFile*)file;
    if (Owned(f->root)) {
        Disown(f->root);
        delete f->root;
    }
    f->root = nullptr;
    f->current = nullptr;
    f->flags = 0;
}

int CoreTdfGetFieldInt(void* record, const char* name, int def)
{
    Quiet quiet;
    if (!Owned(record))
        return def;
    return ((CoreTdfRecord*)record)->GetFieldInt(name, def);
}

double CoreTdfGetFieldDouble(void* record, const char* name, double def)
{
    Quiet quiet;
    if (!Owned(record))
        return def;
    return ((CoreTdfRecord*)record)->GetFieldDouble(name, def);
}

int CoreTdfGetFieldString(void* record, char* dst, char* key, int size, char* def)
{
    Quiet quiet;
    if (!Owned(record))
        return 0;
    return ((CoreTdfRecord*)record)->GetFieldString(dst, key, size, def);
}
