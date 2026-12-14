#include <stdio.h>
#include "../state/load_data.h"
#include <stdlib.h>
#include <stddef.h>
#include <string.h>
#include <ctype.h>
#include <vector>
#include <map>

#include "../../interfaces/ref.h"
#include "replay_schema.h"
#pragma pack(push, 1)
#include "../game/game.h"
#pragma pack(pop)
#include "../game/los_helpers.h"
#include "../network/player.h"
#include "../state/sim_globals.h"
#include "../units/unit.h"
#include "replay_text.h"
#include "replay_types.h"
#include "replay_objects.h"
#include "replay_services.h"
#include "../graphics/object3do.h"
#include "../graphics/piece_frame.h"
#include "../graphics/memory_cache.h"

void* __cdecl operator new(unsigned int size);

namespace {

unsigned PointerHash(const void* p)
{
    unsigned v = (unsigned)(size_t)p;
    return (v ^ (v >> 7) ^ (v >> 15)) % 16384u;
}

unsigned ParseHex8(const char* p)
{
    unsigned v = 0;
    for (int i = 0; i < 8; i++) {
        char c = p[i];
        v = v << 4 | (unsigned)(c <= '9' ? c - '0' : c - 'a' + 10);
    }
    return v;
}

const void* LoadNativeAny(unsigned address)
{
    const void* mapped = LoadNativeIfLoadData(address);
    if (mapped != (const void*)(size_t)address)
        return mapped;
    const void* region = LoadNativeIfRegion(address);
    return region != nullptr ? region : mapped;
}

unsigned char* BlockAt(unsigned offset)
{
    return offset == 0 ? nullptr : (unsigned char*)SimBlockBase() + offset;
}

unsigned FactorValue(const ReplayFactor& f, const void* object)
{
    if (f.size == 0)
        return f.offset;
    const unsigned char* at = (const unsigned char*)object + f.offset;
    if (f.through) {
        const unsigned char* data = (const unsigned char*)LoadNativeAny(*(const unsigned*)((const unsigned char*)object + f.hop));
        if (data == nullptr)
            return 0;
        at = data + f.offset;
    }
    unsigned v = f.size == 1 ? *at : f.size == 2 ? *(const unsigned short*)at : *(const unsigned*)at;
    return (v + f.add) >> f.shift;
}

unsigned HexDigit(char c)
{
    return (unsigned)(c <= '9' ? c - '0' : (c | 0x20) - 'a' + 10);
}

unsigned DecodeQuoted(const char* value, unsigned char* out, unsigned size)
{
    unsigned n = 0;
    const char* p = value;
    if (*p == '"')
        p++;
    for (; *p != '\0' && *p != '"'; p++) {
        char c = *p;
        if (c == '\\') {
            p++;
            if (*p == 'n')
                c = '\n';
            else if (*p == 'r')
                c = '\r';
            else if (*p == 't')
                c = '\t';
            else if (*p == 'x') {
                unsigned v = 0;
                for (int i = 1; i <= 2; i++) {
                    char d = p[i];
                    v = v << 4 | (unsigned)(d <= '9' ? d - '0' : d - 'a' + 10);
                }
                c = (char)v;
                p += 2;
            } else
                c = *p;
        }
        if (n < size)
            out[n++] = (unsigned char)c;
    }
    return n;
}

unsigned char** g_loadTexts;
unsigned g_loadTextCount;
unsigned g_loadTextCapacity;

void NoteLoadText(unsigned char* text, unsigned size)
{
    if (g_loadTextCount == g_loadTextCapacity) {
        unsigned wanted = g_loadTextCapacity == 0 ? 256 : g_loadTextCapacity * 2;
        unsigned char** grown = (unsigned char**)realloc(g_loadTexts, wanted * sizeof(unsigned char*));
        if (grown == nullptr) {
            abort();
            return;
        }
        g_loadTexts = grown;
        g_loadTextCapacity = wanted;
    }
    LoadDataRegisterBytes(text, size);
    g_loadTexts[g_loadTextCount++] = text;
}

void AddCString(ReplayText& out, bool ref, const unsigned char* slot, bool load = false)
{
    if (load)
        out.AddString((const char*)LoadNativeAny(*(const unsigned*)slot));
    else
        out.AddString(ref ? (const char*)BlockAt(*(const unsigned*)slot) : *(const char* const*)slot);
}

bool StoreCString(bool ref, unsigned char* slot, const char* value, ReplayAllocFn alloc, bool load = false)
{
    unsigned char* text = nullptr;
    unsigned length = 0;
    if (strcmp(value, "null") != 0) {
        if (value[0] != '"' || alloc == nullptr)
            return false;
        unsigned size = (unsigned)strlen(value);
        text = (unsigned char*)alloc(size + 1);
        if (text == nullptr)
            return false;
        length = DecodeQuoted(value, text, size);
        text[length] = '\0';
    }
    if (ref) {
        *(unsigned*)slot = text == nullptr ? 0u : (unsigned)(text - (unsigned char*)SimBlockBase());
    } else if (load && text != nullptr) {
        NoteLoadText(text, length + 1);
        *(unsigned*)slot = LoadAddressIfLoadData(text);
    } else {
        *(unsigned char**)slot = text;
    }
    return true;
}

bool TableSpan(unsigned kind, unsigned char** base, unsigned* count, unsigned* stride)
{
    unsigned table = kReplayObjectKinds[kind].table;
    if (table == RT_ORDER)
        return false;
    const ReplayTableSpec& spec = kReplayTables[table - 1];
    unsigned char* root = spec.sim ? (unsigned char*)g_simGlobals : (unsigned char*)g_game;
    if (root == nullptr)
        return false;
    *base = spec.ref ? BlockAt(*(const unsigned*)(root + spec.offset)) : root + spec.offset;
    *count = ReplayLengthOf(spec.count, root);
    *stride = kReplayObjectKinds[kind].size;
    return *base != nullptr;
}

void StoreFactor(const ReplayFactor& f, void* object, unsigned value)
{
    unsigned char* at = (unsigned char*)object + f.offset;
    if (f.size == 1)
        *at = (unsigned char)value;
    else if (f.size == 2)
        *(unsigned short*)at = (unsigned short)value;
    else if (f.size == 4)
        *(unsigned*)at = value;
}

void* AllocateTable(const ReplayTableSpec& spec, unsigned size, ReplayAllocFn alloc)
{
    void* pool = spec.module ? operator new(size) : alloc(size);
    memset(pool, 0, size);
    return pool;
}

void EnsureTable(unsigned kind, ReplayAllocFn alloc)
{
    const ReplayTableSpec& spec = kReplayTables[kReplayObjectKinds[kind].table - 1];
    unsigned char* root = spec.sim ? (unsigned char*)g_simGlobals : (unsigned char*)g_game;
    bool product = spec.count.first.size != 0 && spec.count.second.size != 0;
    if (root == nullptr || !spec.ref || (spec.alloc == 0 && !product && !spec.capped) || alloc == nullptr || *(const unsigned*)(root + spec.offset) != 0)
        return;
    unsigned elements = spec.capped ? ReplayLengthOf(spec.capacity, root) : product ? ReplayLengthOf(spec.count, root) : spec.alloc;
    if (elements == 0)
        return;
    unsigned char* pool = (unsigned char*)AllocateTable(spec, elements * kReplayObjectKinds[kind].size, alloc);
    *(unsigned*)(root + spec.offset) = (unsigned)(pool - (unsigned char*)SimBlockBase());
    if (!product && !spec.capped && ReplayLengthOf(spec.count, root) == 0)
        StoreFactor(spec.count.first, root, spec.alloc);
}

unsigned TableRoom(unsigned kind, unsigned count)
{
    const ReplayTableSpec& spec = kReplayTables[kReplayObjectKinds[kind].table - 1];
    if (spec.capped) {
        unsigned char* root = spec.sim ? (unsigned char*)g_simGlobals : (unsigned char*)g_game;
        unsigned room = root == nullptr ? 0 : ReplayLengthOf(spec.capacity, root);
        return room > count ? room : count;
    }
    return count < spec.alloc ? count + 1 : count;
}

int TableIndex(unsigned kind, const void* p)
{
    unsigned char* base;
    unsigned count;
    unsigned stride;
    if (p == nullptr || !TableSpan(kind, &base, &count, &stride))
        return -1;
    count = TableRoom(kind, count);
    const unsigned char* q = (const unsigned char*)p;
    if (q < base || (unsigned)(q - base) % stride != 0 || (unsigned)(q - base) / stride >= count)
        return -1;
    return (int)((unsigned)(q - base) / stride);
}

unsigned ContainerCount(const ReplayObjectTable& table, unsigned container)
{
    if (kReplayObjectKinds[container].table == RT_ORDER)
        return table.Count(container);
    unsigned char* base;
    unsigned count;
    unsigned stride;
    return TableSpan(container, &base, &count, &stride) ? count : 0;
}

unsigned SiteRoom(const ReplayInsideSite& s, const unsigned char* owner)
{
    return s.capped ? ReplayLengthOf(s.room, owner) : s.count;
}

bool InsideSite(const ReplayObjectTable& table, unsigned kind, const void* p, unsigned* site, unsigned* ordinal, unsigned* index)
{
    const ReplayObjectKind& k = kReplayObjectKinds[kind];
    if (p == nullptr)
        return false;
    const unsigned char* q = (const unsigned char*)p;
    for (unsigned i = 0; i < k.insideCount; i++) {
        const ReplayInsideSite& s = kReplayInsideSites[k.insideFirst + i];
        if (s.ref) {
            unsigned owners = ContainerCount(table, s.container);
            for (unsigned o = 0; o < owners; o++) {
                const unsigned char* owner = (const unsigned char*)table.Pointer(s.container, o + 1);
                const unsigned char* first = owner == nullptr ? nullptr : BlockAt(*(const unsigned*)(owner + s.offset));
                if (first != nullptr && q >= first && (unsigned)(q - first) % s.stride == 0 && (unsigned)(q - first) / s.stride < SiteRoom(s, owner)) {
                    *site = k.insideFirst + i;
                    *ordinal = o + 1;
                    *index = (unsigned)(q - first) / s.stride;
                    return true;
                }
            }
            continue;
        }
        for (unsigned e = 0; e < s.count; e++) {
            unsigned found = table.Find(s.container, q - s.offset - e * s.stride);
            if (found != 0) {
                *site = k.insideFirst + i;
                *ordinal = found;
                *index = e;
                return true;
            }
        }
    }
    return false;
}

const ReplayInsideSite* SiteNamed(unsigned container, const char* member, unsigned length)
{
    for (unsigned i = 0; i < kReplayInsideSiteCount; i++) {
        const ReplayInsideSite& s = kReplayInsideSites[i];
        if (s.container == container && strlen(s.member) == length && strncmp(s.member, member, length) == 0)
            return &s;
    }
    return nullptr;
}

void AddSiteMember(ReplayText& t, const ReplayInsideSite& s, unsigned index)
{
    const char* open = strstr(s.member, "[]");
    if (open == nullptr) {
        t.Add(s.member);
        return;
    }
    for (const char* c = s.member; c < open + 1; c++)
        t.AddChar(*c);
    t.AddUnsigned(index);
    t.Add(open + 1);
}

}

static_assert(ROK_COUNT <= REPLAY_OBJECT_KINDS, "every kind of the schema has a row of the object table");

namespace {

unsigned OutsideKind(unsigned kind)
{
    for (unsigned i = 0; i < kReplayOutsideKindCount; i++) {
        if (kReplayOutsideKinds[i][0] == kind)
            return kReplayOutsideKinds[i][1];
    }
    return kReplayObjectKindCount;
}

bool OutsideTable(unsigned kind, const void* p)
{
    unsigned char* base;
    unsigned count;
    unsigned stride;
    if (!TableSpan(kind, &base, &count, &stride))
        return true;
    const unsigned char* at = (const unsigned char*)p;
    return at < base || at >= base + (unsigned long long)count * stride;
}

}

bool ReplayKindFits(unsigned declared, unsigned actual)
{
    if (declared == actual)
        return true;
    if (actual == OutsideKind(declared))
        return true;
    const ReplayObjectKind& base = kReplayObjectKinds[declared];
    for (unsigned i = 0; i < base.polyCount; i++) {
        if (kReplayPolyKinds[base.polyFirst + i] == actual)
            return true;
    }
    return false;
}

void ReplayStoreVtables(unsigned kind, void* object)
{
    if (ReplayVtable(kind) == nullptr)
        return;
    *(const void**)object = ReplayVtable(kind);
    ReplayExtraVtable extra[4];
    unsigned count = ReplayExtraVtables(kind, extra);
    for (unsigned i = 0; i < count; i++)
        *(const void**)((char*)object + extra[i].offset) = extra[i].vtable;
}

unsigned ReplayConcreteKind(unsigned kind, const void* p)
{
    const ReplayObjectKind& base = kReplayObjectKinds[kind];
    const void* word = p != nullptr ? *(const void* const*)p : nullptr;
    bool unsetAllowed = word == nullptr && base.vptrUnset;
    if (p != nullptr && base.polyCount == 0 && ReplayVtable(kind) != nullptr && word != ReplayVtable(kind) && !unsetAllowed) {
        char message[200];
        sprintf(message, "a %s has a vptr that is not %s", base.name, ReplayVtableName(kind));
        ReplayFail(message);
        return kReplayObjectKindCount;
    }
    if (p != nullptr && base.polyCount == 0 && OutsideKind(kind) != kReplayObjectKindCount && OutsideTable(kind, p))
        return OutsideKind(kind);
    if (base.polyCount == 0 || p == nullptr)
        return kind;
    const void* vptr = *(const void* const*)p;
    for (unsigned i = 0; i < base.polyCount; i++) {
        unsigned concrete = kReplayPolyKinds[base.polyFirst + i];
        if (ReplayVtable(concrete) == vptr)
            return concrete;
    }
    const char* symbol = nullptr;
    for (unsigned k = 0; k < kReplayObjectKindCount; k++) {
        if (ReplayVtable(k) != nullptr && ReplayVtable(k) == vptr)
            symbol = ReplayVtableName(k);
    }
    char message[200];
    if (symbol != nullptr)
        sprintf(message, "an %s has the vtable %s, which is none of its kinds", base.name, symbol);
    else
        sprintf(message, "an %s has a vtable that is none of its kinds and no vtable of the schema", base.name);
    ReplayFail(message);
    return kReplayObjectKindCount;
}

bool ReplayIsEmbedded(unsigned kind, const void* p, const ReplayObjectTable& table)
{
    unsigned site;
    unsigned ordinal;
    unsigned index;
    return InsideSite(table, kind, p, &site, &ordinal, &index);
}

void ReplayObjectTable::ClearLoadUses()
{
    for (size_t i = 0; i < loadUses.size(); i++)
        delete loadUses[i];
    loadUses.clear();
}

void ReplayObjectTable::Reset()
{
    ClearLoadUses();
    for (unsigned k = 0; k < KINDS; k++) {
        count[k] = 0;
        empty[k] = HASH;
        memset(slots[k], 0xff, sizeof slots[k]);
    }
}

unsigned ReplayObjectTable::Find(unsigned kind, const void* p) const
{
    if (p == nullptr)
        return 0;
    if (kind < kReplayObjectKindCount && kReplayObjectKinds[kind].table != RT_ORDER) {
        int at = TableIndex(kind, p);
        return at < 0 ? 0 : (unsigned)at + 1;
    }
    for (unsigned i = PointerHash(p);; i = (i + 1) % HASH) {
        int at = slots[kind][i];
        if (at == -1)
            return 0;
        if (at >= 0 && objects[kind][at] == p)
            return (unsigned)at + 1;
    }
}

unsigned ReplayObjectTable::Name(unsigned kind, const void* p)
{
    unsigned found = Find(kind, p);
    if (found != 0 || p == nullptr)
        return found;
    if (kReplayObjectKinds[kind].table != RT_ORDER)
        return 0;
    if (kind >= KINDS || count[kind] == REPLAY_MAX_OBJECTS) {
        char message[200];
        if (kind >= KINDS)
            sprintf(message, "the object table has no room for kind %u: it holds %u kinds", kind, (unsigned)KINDS);
        else
            sprintf(message, "more than %u objects of kind %s are named", (unsigned)REPLAY_MAX_OBJECTS, kReplayObjectKinds[kind].name);
        ReplayFail(message);
        return 0;
    }
    Bind(kind, count[kind] + 1, (void*)p);
    return count[kind];
}

void* ReplayObjectTable::Pointer(unsigned kind, unsigned ordinal) const
{
    if (kReplayObjectKinds[kind].table != RT_ORDER) {
        unsigned char* base;
        unsigned count;
        unsigned stride;
        if (ordinal == 0 || !TableSpan(kind, &base, &count, &stride) || ordinal > TableRoom(kind, count))
            return nullptr;
        return base + (ordinal - 1) * stride;
    }
    return ordinal >= 1 && ordinal <= count[kind] ? objects[kind][ordinal - 1] : nullptr;
}

void ReplayObjectTable::Bind(unsigned kind, unsigned ordinal, void* p)
{
    if (kind >= KINDS || ordinal == 0 || ordinal > REPLAY_MAX_OBJECTS)
        abort();
    while (count[kind] < ordinal)
        objects[kind][count[kind]++] = nullptr;
    void* old = objects[kind][ordinal - 1];
    if (old != nullptr && old == p)
        return;
    if (old != nullptr) {
        for (unsigned j = PointerHash(old); slots[kind][j] != -1; j = (j + 1) % HASH) {
            if (slots[kind][j] == (short)(ordinal - 1)) {
                slots[kind][j] = -2;
                break;
            }
        }
    }
    if (p != nullptr) {
        for (unsigned j = PointerHash(p); slots[kind][j] != -1; j = (j + 1) % HASH) {
            int other = slots[kind][j];
            if (other >= 0 && other != (int)(ordinal - 1) && objects[kind][other] == p) {
                slots[kind][j] = -2;
                objects[kind][other] = nullptr;
            }
        }
    }
    objects[kind][ordinal - 1] = p;
    unsigned i = PointerHash(p);
    while (slots[kind][i] >= 0)
        i = (i + 1) % HASH;
    if (slots[kind][i] == -1)
        empty[kind]--;
    slots[kind][i] = (short)(ordinal - 1);
    if (empty[kind] < HASH / 4)
        Rebuild(kind);
}

bool ReplayObjectTable::NameOf(const void* p, unsigned* kind, unsigned* ordinal) const
{
    for (unsigned k = 0; k < KINDS; k++) {
        if (count[k] == 0 || k >= kReplayObjectKindCount || kReplayObjectKinds[k].table != RT_ORDER)
            continue;
        unsigned found = Find(k, p);
        if (found != 0) {
            *kind = k;
            *ordinal = found;
            return true;
        }
    }
    return false;
}

void ReplayObjectTable::Counts(unsigned* out) const
{
    for (unsigned k = 0; k < KINDS; k++)
        out[k] = count[k];
}

void ReplayObjectTable::DropUnprinted(const unsigned* before, const char* text)
{
    for (unsigned k = 0; k < KINDS && k < kReplayObjectKindCount; k++) {
        if (kReplayObjectKinds[k].table != RT_ORDER)
            continue;
        while (count[k] > before[k]) {
            char name[96];
            sprintf(name, "%s#%u", kReplayObjectKinds[k].name, count[k]);
            size_t length = strlen(name);
            bool printed = false;
            for (const char* at = strstr(text, name); at != nullptr && !printed; at = strstr(at + 1, name))
                printed = (at[length] < '0' || at[length] > '9') && (at == text || !(isalnum((unsigned char)at[-1]) || at[-1] == '_'));
            if (printed)
                break;
            void* p = objects[k][count[k] - 1];
            if (p != nullptr)
                Unbind(k, p);
            count[k]--;
        }
    }
}

void ReplayObjectTable::ForgetRange(const void* p, unsigned size)
{
    const unsigned char* low = (const unsigned char*)p;
    for (unsigned k = 0; k < KINDS && k < kReplayObjectKindCount; k++) {
        if (count[k] == 0 || kReplayObjectKinds[k].table != RT_ORDER)
            continue;
        bool forgot = false;
        for (unsigned at = 0; at < count[k]; at++) {
            const unsigned char* q = (const unsigned char*)objects[k][at];
            if (q != nullptr && q >= low && q < low + (size == 0 ? 1 : size)) {
                objects[k][at] = nullptr;
                forgot = true;
            }
        }
        if (forgot)
            Rebuild(k);
    }
}

void ReplayObjectTable::Forget(const void* p)
{
    for (unsigned k = 0; k < KINDS; k++) {
        bool forgot = false;
        for (unsigned at = 0; at < count[k]; at++) {
            if (objects[k][at] == p) {
                objects[k][at] = nullptr;
                forgot = true;
            }
        }
        if (forgot)
            Rebuild(k);
    }
}

void ReplayObjectTable::Unbind(unsigned kind, const void* p)
{
    if (kind >= KINDS)
        return;
    bool found = false;
    for (unsigned at = 0; at < count[kind]; at++) {
        if (objects[kind][at] == p) {
            objects[kind][at] = nullptr;
            found = true;
        }
    }
    if (found)
        Rebuild(kind);
}

void ReplayObjectTable::Rename(unsigned oldKind, unsigned oldOrdinal, unsigned newKind, unsigned newOrdinal)
{
    void* p = Pointer(oldKind, oldOrdinal);
    if (p == nullptr)
        return;
    Unbind(oldKind, p);
    Bind(newKind, newOrdinal, p);
}

void ReplayObjectTable::NoteClassChange(unsigned oldKind, unsigned oldOrdinal, unsigned newKind, unsigned newOrdinal)
{
    classChanges.push_back(oldKind);
    classChanges.push_back(oldOrdinal);
    classChanges.push_back(newKind);
    classChanges.push_back(newOrdinal);
}

void ReplayObjectTable::Rebuild(unsigned kind)
{
    memset(slots[kind], 0xff, sizeof slots[kind]);
    empty[kind] = HASH;
    for (unsigned at = 0; at < count[kind]; at++) {
        if (objects[kind][at] == nullptr)
            continue;
        unsigned i = PointerHash(objects[kind][at]);
        while (slots[kind][i] >= 0)
            i = (i + 1) % HASH;
        slots[kind][i] = (short)at;
        empty[kind]--;
    }
}

void ReplayAddWeapon(ReplayText& t, const void* p)
{
    if (p == nullptr) {
        t.Add("null");
        return;
    }
    const unsigned char* base = g_game == nullptr ? nullptr : (const unsigned char*)g_game->weapons;
    const unsigned char* q = (const unsigned char*)p;
    unsigned span = sizeof(WeaponDef);
    if (base != nullptr && q >= base && q < base + 256 * span && (unsigned)(q - base) % span == 0) {
        t.Add("weapondef#");
        t.AddUnsigned((unsigned)(q - base) / span);
    } else {
        t.Add("weapondef#?");
    }
}

void ReplayEnsureAllOfTables(const unsigned short* kinds, unsigned count, ReplayAllocFn alloc)
{
    for (unsigned i = 0; i < count; i++) {
        if (kReplayObjectKinds[kinds[i]].table != 0 && kReplayTables[kReplayObjectKinds[kinds[i]].table - 1].capped)
            EnsureTable(kinds[i], alloc);
    }
}

void ReplayEnsureTablesOf(const unsigned short* kinds, unsigned count, ReplayAllocFn alloc)
{
    for (unsigned i = 0; i < count; i++) {
        if (kReplayObjectKinds[kinds[i]].table != 0)
            EnsureTable(kinds[i], alloc);
    }
}

void* ReplayWeaponAt(int index)
{
    return index >= 0 && index < 256 && g_game != nullptr ? &g_game->weapons[index] : nullptr;
}

void* ReplayParseWeapon(const char* value)
{
    if (strncmp(value, "weapondef#", 10) != 0)
        return nullptr;
    unsigned index = (unsigned)atoi(value + 10);
    return index < 256 && g_game != nullptr ? &g_game->weapons[index] : nullptr;
}

namespace {

enum { ARRAY_LINE_BYTES = 512, ARRAY_LINE_TEXT = 1200, MAX_ARRAY_ELEMENTS = 1 << 24 };

void AddHex(ReplayText& t, const unsigned char* p, unsigned bytes)
{
    for (unsigned i = 0; i < bytes; i++) {
        t.AddChar("0123456789abcdef"[p[i] >> 4]);
        t.AddChar("0123456789abcdef"[p[i] & 15]);
    }
}

bool ArrayData(const ReplayObjectField& f, const void* object, unsigned char** data, unsigned* count)
{
    const ReplayArraySpec& a = kReplayArrays[f.array - 1];
    unsigned char* at = (unsigned char*)object + f.offset;
    unsigned n = ReplayLengthOf(a.length, object);
    if (a.raw) {
        *data = *(unsigned char**)at;
        if (*data == nullptr)
            return false;
    } else if (a.ref) {
        *data = BlockAt(*(const unsigned*)at);
        if (*data == nullptr)
            return false;
    } else {
        *data = at;
        if (n > a.capacity / a.elem)
            n = a.capacity / a.elem;
    }
    *count = n;
    return true;
}

void FormatArray(const ReplayObjectField& f, const void* object, ReplayText& out)
{
    unsigned char* data;
    unsigned count;
    if (!ArrayData(f, object, &data, &count)) {
        out.Add("null");
        return;
    }
    out.AddChar('[');
    out.AddUnsigned(count);
    out.AddChar(']');
    AddHex(out, data, count * kReplayArrays[f.array - 1].elem);
}

const char* ArrayHex(const char* text)
{
    return strchr(text, ']') + 1;
}

unsigned ArrayCount(const char* text)
{
    return text[0] == '[' ? (unsigned)strtoul(text + 1, nullptr, 10) : 0;
}

void ArrayLine(ReplayText& out, char tag, const char* key, const char* head)
{
    out.Add("  ");
    out.AddChar(tag);
    out.AddChar(' ');
    out.Add(key);
    out.AddChar(' ');
    out.Add(head);
}

void EmitArray(ReplayText& out, ReplayKnown& known, const char* key, const char* knownKey, char tag, const char* now, unsigned elem, bool fresh = false)
{
    const char* old = known.Get(knownKey);
    if (old != nullptr && strcmp(old, now) == 0)
        return;
    if (strcmp(now, "null") == 0) {
        ArrayLine(out, tag, key, "null\n");
        known.Set(knownKey, now);
        return;
    }
    unsigned count = ArrayCount(now);
    const char* hex = ArrayHex(now);
    unsigned perLine = (ARRAY_LINE_BYTES + elem - 1) / elem;
    char head[40];
    unsigned headLength = (unsigned)(strchr(now, ']') - now) + 1;
    memcpy(head, now, headLength);
    head[headLength] = '\0';
    bool delta = old != nullptr && strncmp(old, head, headLength) == 0;
    if (!delta) {
        if (count == 0) {
            ArrayLine(out, tag, key, head);
            out.AddChar('\n');
        }
        bool sparse = fresh || strcmp(key, "region") == 0;
        for (unsigned start = 0; start < count; start += perLine) {
            unsigned n = count - start < perLine ? count - start : perLine;
            if (sparse && strspn(hex + start * elem * 2, "0") >= n * elem * 2) {
                if (start == 0) {
                    ArrayLine(out, tag, key, head);
                    out.AddChar('\n');
                }
                continue;
            }
            ArrayLine(out, tag, key, start == 0 ? head : "");
            if (start == 0)
                out.AddChar(' ');
            out.AddUnsigned(start);
            out.AddChar(':');
            for (unsigned i = 0; i < n * elem * 2; i++)
                out.AddChar(hex[start * elem * 2 + i]);
            out.AddChar('\n');
        }
        known.Set(knownKey, now);
        return;
    }
    const char* before = ArrayHex(old);
    unsigned width = elem * 2;
    unsigned lineStart = 0;
    bool open = false;
    for (unsigned i = 0; i < count;) {
        if (memcmp(hex + i * width, before + i * width, width) == 0) {
            i++;
            continue;
        }
        unsigned end = i + 1;
        while (end < count && end - i < perLine && memcmp(hex + end * width, before + end * width, width) != 0)
            end++;
        if (open && out.Size() - lineStart + 12 + (end - i) * width > ARRAY_LINE_TEXT) {
            out.AddChar('\n');
            open = false;
        }
        if (!open) {
            lineStart = out.Size();
            ArrayLine(out, tag, key, "");
            open = true;
        } else {
            out.AddChar(' ');
        }
        out.AddUnsigned(i);
        out.AddChar(':');
        for (unsigned k = 0; k < (end - i) * width; k++)
            out.AddChar(hex[i * width + k]);
        i = end;
    }
    if (open)
        out.AddChar('\n');
    known.Set(knownKey, now);
}

}

namespace {

struct VectorView {
    unsigned char* data;
    unsigned length;
    unsigned capacity;
    unsigned size;
};

VectorView ViewOf(const ReplayObjectField& f, const void* object)
{
    VectorView view = {};
    view.size = kReplayVectors[f.array - 1].size;
    const unsigned* words = (const unsigned*)((const unsigned char*)object + f.offset + 4);
    if (words[0] == 0 || words[1] < words[0] || words[2] < words[1])
        return view;
    view.data = BlockAt(words[0]);
    view.length = (words[1] - words[0]) / view.size;
    view.capacity = (words[2] - words[0]) / view.size;
    return view;
}

void AddBracket(ReplayText& out, unsigned length, unsigned capacity)
{
    out.AddChar('[');
    out.AddUnsigned(length);
    out.AddChar('/');
    out.AddUnsigned(capacity);
    out.AddChar(']');
}

unsigned char* StringsAt(const ReplayObjectField& f, const void* object)
{
    const ReplayArraySpec& a = kReplayArrays[f.array - 1];
    unsigned char* at = (unsigned char*)object + f.offset;
    if (a.raw)
        return *(unsigned char**)at;
    return a.ref ? BlockAt(*(const unsigned*)at) : at;
}

unsigned StringsLength(const ReplayObjectField& f, const void* object)
{
    const ReplayArraySpec& a = kReplayArrays[f.array - 1];
    unsigned n = ReplayLengthOf(a.length, object);
    unsigned room = a.ref || a.raw ? n : a.capacity / (unsigned)sizeof(unsigned);
    return n < room ? n : room;
}

void FormatCStrings(const ReplayObjectField& f, const void* object, ReplayText& out)
{
    const ReplayArraySpec& a = kReplayArrays[f.array - 1];
    if ((a.ref || a.raw) && StringsAt(f, object) == nullptr) {
        out.Add("null");
        return;
    }
    out.AddChar('[');
    out.AddUnsigned(StringsLength(f, object));
    out.AddChar(']');
}

void FormatVector(const ReplayObjectField& f, const void* object, ReplayObjectTable& table, bool assign, ReplayText& out)
{
    VectorView view = ViewOf(f, object);
    const ReplayVectorSpec& spec = kReplayVectors[f.array - 1];
    AddBracket(out, view.length, view.capacity);
    if (spec.mode == RV_OBJECT) {
        for (unsigned i = 0; i < view.length; i++) {
            out.AddChar(i == 0 ? ' ' : ',');
            ReplayAddObjectName(out, table, spec.kind, BlockAt(((const unsigned*)view.data)[i]), assign);
        }
    } else if (spec.mode == RV_SCALAR) {
        AddHex(out, view.data, view.length * view.size);
    }
}

bool s_codeNumbers;

void FormatCode(const ReplayObjectField& f, const void* function, ReplayText& out)
{
    if (function == nullptr) {
        out.Add("null");
        return;
    }
    const ReplayCodeTable& table = kReplayCodeTables[f.target];
    if (s_codeNumbers) {
        size_t word = (size_t)function;
        out.Add(table.name);
        if (word > table.count) {
            out.Add("[?]");
            char message[200];
            sprintf(message, "%s is a code word of a module that is past the entries of the code table %s", f.name, table.name);
            ReplayFail(message);
            return;
        }
        out.AddChar('[');
        out.AddUnsigned((unsigned)word - 1);
        out.AddChar(']');
        return;
    }
    unsigned i = 0;
    while (i < table.count && table.entries[i] != function)
        i++;
    out.Add(table.name);
    if (i == table.count) {
        out.Add("[?]");
        char message[200];
        sprintf(message, "%s is a code pointer that is none of the entries of the code table %s", f.name, table.name);
        ReplayFail(message);
        return;
    }
    out.AddChar('[');
    out.AddUnsigned(i);
    out.AddChar(']');
}

bool RestoreCode(const ReplayObjectField& f, const char* value, const void** into)
{
    if (strcmp(value, "null") == 0) {
        *into = nullptr;
        return true;
    }
    const ReplayCodeTable& table = kReplayCodeTables[f.target];
    size_t n = strlen(table.name);
    if (strncmp(value, table.name, n) != 0 || value[n] != '[')
        return false;
    char* end;
    unsigned long index = strtoul(value + n + 1, &end, 10);
    if (end == value + n + 1 || *end != ']' || end[1] != '\0' || index >= table.count)
        return false;
    *into = s_codeNumbers ? (const void*)(size_t)(index + 1) : table.entries[index];
    return true;
}

}

namespace {

unsigned SelfWord(const void* address)
{
    return (unsigned)((const unsigned char*)address - (const unsigned char*)SimBlockBase());
}

void FormatSelfIndex(const ReplayObjectField& f, const void* object, ReplayText& out)
{
    const ReplaySelfSpec& spec = kReplaySelfs[f.array - 1];
    const unsigned char* base = (const unsigned char*)object;
    const unsigned char* at = BlockAt(*(const unsigned*)(base + f.offset));
    const unsigned char* first = BlockAt(*(const unsigned*)(base + spec.offset));
    if (at == nullptr) {
        out.Add("null");
    } else if (first == nullptr || at < first || (unsigned)(at - first) % spec.stride != 0) {
        out.Add("?");
    } else {
        out.AddUnsigned((unsigned)(at - first) / spec.stride);
    }
}

bool RestoreSelfIndex(const ReplayObjectField& f, void* object, const char* value)
{
    const ReplaySelfSpec& spec = kReplaySelfs[f.array - 1];
    unsigned char* base = (unsigned char*)object;
    if (strcmp(value, "null") == 0) {
        *(unsigned*)(base + f.offset) = 0;
        return true;
    }
    char* end;
    unsigned long index = strtoul(value, &end, 10);
    unsigned char* first = BlockAt(*(const unsigned*)(base + spec.offset));
    if (end == value || *end != '\0' || first == nullptr || index >= MAX_ARRAY_ELEMENTS)
        return false;
    *(unsigned*)(base + f.offset) = SelfWord(first + index * spec.stride);
    return true;
}

void FixSelf(unsigned kind, void* object)
{
    enum { KINDS = REPLAY_OBJECT_KINDS, FIELDS = sizeof kReplayObjectFields / sizeof kReplayObjectFields[0] };
    static unsigned short list[FIELDS];
    static unsigned short first[KINDS];
    static unsigned short count[KINDS];
    static bool built = false;
    if (!built) {
        unsigned n = 0;
        for (unsigned k = 0; k < kReplayObjectKindCount && k < KINDS; k++) {
            first[k] = (unsigned short)n;
            for (unsigned i = 0; i < kReplayObjectFieldCount; i++) {
                if (kReplayObjectFields[i].object == k && kReplayObjectFields[i].kind == RK_SELF)
                    list[n++] = (unsigned short)i;
            }
            count[k] = (unsigned short)(n - first[k]);
        }
        built = true;
    }
    if (object == nullptr || kind >= KINDS)
        return;
    unsigned char* base = (unsigned char*)object;
    for (unsigned i = 0; i < count[kind]; i++) {
        const ReplayObjectField& f = kReplayObjectFields[list[first[kind] + i]];
        const ReplaySelfSpec& spec = kReplaySelfs[f.array - 1];
        *(unsigned*)(base + f.offset) = SelfWord(base + spec.offset);
    }
}

}

namespace {

const void* LoadSideNative(unsigned kind, const void* p)
{
    return ReplayLoadSideKind(kind) ? LoadNativeIfLoadData((unsigned)p) : p;
}

}

bool ReplayLoadSideKind(unsigned kind)
{
    return kind == ROK_GAF || kind == ROK_FRAMETABLE || kind == ROK_GAFFRAME || kind == ROK_OBJECT3DO;
}

bool ReplayLoadSideText(unsigned kind)
{
    return kind == ROK_ORDERENTRY || kind == ROK_DAMAGETABLEENTRY;
}

void ReplayForgetLoadTexts()
{
    for (unsigned i = 0; i < g_loadTextCount; i++)
        LoadDataUnregister(g_loadTexts[i]);
    g_loadTextCount = 0;
}

unsigned ReplayLengthOf(const ReplayLength& length, const void* object)
{
    unsigned long long n = (unsigned long long)FactorValue(length.first, object) * FactorValue(length.second, object);
    return n > MAX_ARRAY_ELEMENTS ? MAX_ARRAY_ELEMENTS : (unsigned)n;
}

namespace {

unsigned PolyFamilyOf(unsigned kind)
{
    static unsigned family[REPLAY_OBJECT_KINDS];
    static bool made = false;
    if (!made) {
        for (unsigned k = 0; k < REPLAY_OBJECT_KINDS; k++)
            family[k] = kReplayObjectKindCount;
        for (unsigned b = 0; b < kReplayObjectKindCount; b++) {
            for (unsigned i = 0; i < kReplayObjectKinds[b].polyCount; i++)
                family[kReplayPolyKinds[kReplayObjectKinds[b].polyFirst + i]] = b;
        }
        made = true;
    }
    return kind < REPLAY_OBJECT_KINDS ? family[kind] : kReplayObjectKindCount;
}

}

void ReplayAddObjectName(ReplayText& t, ReplayObjectTable& table, unsigned kind, const void* p, bool assign)
{
    p = LoadSideNative(kind, p);
    if (p == nullptr) {
        t.Add("null");
        return;
    }
    if (ReplayLoadSideKind(kind)) {
        unsigned own = LoadAddressIfOwn(p);
        if (own != 0)
            p = (const void*)(size_t)own;
    }
    if (kReplayObjectKinds[kind].scope == RS_INDEX) {
        ReplayAddWeapon(t, p);
        return;
    }
    if (ReplayLoadSideKind(kind) && LoadNativeIfRegion((unsigned)(size_t)p) != nullptr) {
        unsigned named = assign ? table.Name(kind, p) : table.Find(kind, p);
        t.Add(kReplayObjectKinds[kind].name);
        if (named == 0) {
            t.Add("#?");
            return;
        }
        t.AddChar('#');
        t.AddUnsigned(kReplayObjectKinds[kind].table == RT_ORDER ? named : named - 1);
        return;
    }
    unsigned actual = ReplayConcreteKind(kind, p);
    if (actual == kReplayObjectKindCount) {
        t.Add(kReplayObjectKinds[kind].name);
        t.Add("#?");
        return;
    }
    unsigned declared = kind;
    if (!table.tracksClassChanges && kReplayObjectKinds[declared].polyCount != 0) {
        const ReplayObjectKind& base = kReplayObjectKinds[declared];
        for (unsigned i = 0; i < base.polyCount; i++) {
            unsigned held = kReplayPolyKinds[base.polyFirst + i];
            if (held != actual && table.Find(held, p) != 0)
                actual = held;
        }
    }
    kind = actual;
    unsigned site;
    unsigned ordinal;
    unsigned index;
    if (InsideSite(table, kind, p, &site, &ordinal, &index)) {
        const ReplayInsideSite& s = kReplayInsideSites[site];
        t.Add(kReplayObjectKinds[s.container].name);
        t.AddChar('#');
        t.AddUnsigned(kReplayObjectKinds[s.container].table == RT_ORDER ? ordinal : ordinal - 1);
        t.AddChar('.');
        AddSiteMember(t, s, index);
        return;
    }
    unsigned heldKind = kReplayObjectKindCount;
    unsigned heldOrdinal = 0;
    if (table.tracksClassChanges) {
        unsigned family = PolyFamilyOf(kind);
        if (family != kReplayObjectKindCount) {
            const ReplayObjectKind& base = kReplayObjectKinds[family];
            for (unsigned i = 0; i < base.polyCount && heldOrdinal == 0; i++) {
                unsigned other = kReplayPolyKinds[base.polyFirst + i];
                if (other != kind && table.Find(other, p) != 0) {
                    heldKind = other;
                    heldOrdinal = table.Find(other, p);
                }
            }
        }
    }
    ordinal = assign ? table.Name(kind, p) : table.Find(kind, p);
    if (heldOrdinal != 0 && ordinal != 0) {
        if (!table.newObject)
            table.NoteClassChange(heldKind, heldOrdinal, kind, ordinal);
        table.Unbind(heldKind, p);
        const ReplayObjectKind& base = kReplayObjectKinds[PolyFamilyOf(kind)];
        for (unsigned i = 0; i < base.polyCount; i++) {
            if (kReplayPolyKinds[base.polyFirst + i] != kind)
                table.Unbind(kReplayPolyKinds[base.polyFirst + i], p);
        }
    }
    if (ordinal == 0 && kind == ROK_ALLOC && LoadNativeIfRegion((unsigned)(size_t)p) != nullptr) {
        t.Add("?load");
        return;
    }
    t.Add(kReplayObjectKinds[kind].name);
    if (ordinal == 0) {
        t.Add("#?");
        return;
    }
    t.AddChar('#');
    t.AddUnsigned(kReplayObjectKinds[kind].table == RT_ORDER ? ordinal : ordinal - 1);
}

namespace {

int ConditionWord(const ReplayObjectField& f, const unsigned char* at)
{
    switch (f.kind) {
    case RK_I16:
        return *(const short*)at;
    case RK_U16:
        return *(const unsigned short*)at;
    case RK_U8:
        return *at;
    default:
        return *(const int*)at;
    }
}

const unsigned char* ConditionSource(const ReplayCondition& c, const unsigned char* object)
{
    if (c.via == 0)
        return object;
    const ReplayObjectField& via = kReplayObjectFields[c.via - 1u];
    const unsigned char* at = object + via.offset;
    if (via.kind == RK_REF)
        return BlockAt(*(const unsigned*)at);
    if (via.kind == RK_PTR)
        return (const unsigned char*)LoadSideNative(via.target, *(const unsigned char* const*)at);
    unsigned index = via.size == 1 ? *at : via.size == 2 ? *(const unsigned short*)at : *(const unsigned*)at;
    unsigned char* base;
    unsigned count;
    unsigned stride;
    if (!TableSpan(c.kind, &base, &count, &stride) || index >= count)
        return nullptr;
    return base + index * stride;
}

}

bool ReplayFieldLive(const ReplayObjectField& f, const void* object)
{
    const ReplayCondition& c = f.when;
    if (c.field == 0)
        return true;
    const unsigned char* source = ConditionSource(c, (const unsigned char*)object);
    if (source == nullptr)
        return false;
    const ReplayObjectField& read = kReplayObjectFields[c.field - 1u];
    return ((unsigned)ConditionWord(read, source + read.offset) & c.mask) == (unsigned)c.value;
}

bool ReplayFieldIsCondition(const ReplayObjectField& f)
{
    static unsigned char reads[sizeof kReplayObjectFields / sizeof kReplayObjectFields[0]];
    static bool built = false;
    if (!built) {
        for (unsigned i = 0; i < kReplayObjectFieldCount; i++) {
            const ReplayCondition& c = kReplayObjectFields[i].when;
            if (c.field != 0)
                reads[c.field - 1u] = 1;
            if (c.via != 0)
                reads[c.via - 1u] = 1;
        }
        built = true;
    }
    return &f >= kReplayObjectFields && &f < kReplayObjectFields + kReplayObjectFieldCount && reads[&f - kReplayObjectFields] != 0;
}

namespace {

void AddCallbackName(ReplayText& t, unsigned callback, const void* p, bool assign)
{
    if (p == nullptr) {
        t.Add("null");
        return;
    }
    unsigned kind = REPLAY_HANDLE_CALLBACK + callback;
    unsigned ordinal = assign ? ReplayHandles().Of(kind, p) : ReplayHandles().Find(kind, p);
    t.Add(kReplayCallbacks[callback].handle);
    if (ordinal == 0) {
        t.Add("#?");
        return;
    }
    t.AddChar('#');
    t.AddUnsigned(ordinal);
}

void* BindCallbackName(unsigned callback, const char* value, ReplayAllocFn alloc)
{
    const char* handle = kReplayCallbacks[callback].handle;
    size_t length = strlen(handle);
    if (strncmp(value, handle, length) != 0 || value[length] != '#' || value[length + 1] < '1' || value[length + 1] > '9')
        return nullptr;
    const char* digits = value + length + 1;
    for (const char* p = digits; *p != '\0'; p++) {
        if (*p < '0' || *p > '9')
            return nullptr;
    }
    ReplayBindCallbackFn bind = ReplayBindCallbackHook();
    return bind == nullptr ? nullptr : bind(callback, (unsigned)atoi(digits), alloc);
}

}

bool ReplayFormatObjectField(const ReplayObjectField& f, const void* object, ReplayObjectTable& table, bool assign, ReplayText& out)
{
    out.Clear();
    const unsigned char* at = (const unsigned char*)object + f.offset;
    switch (f.kind) {
    case RK_I32:
        out.AddInt(*(const int*)at);
        break;
    case RK_I16:
        out.AddInt(*(const short*)at);
        break;
    case RK_U32:
        out.AddUnsigned(*(const unsigned*)at);
        break;
    case RK_U16:
        out.AddUnsigned(*(const unsigned short*)at);
        break;
    case RK_F32:
        out.AddF32(*(const unsigned*)at);
        break;
    case RK_U8:
        out.AddUnsigned(*at);
        break;
    case RK_F64:
        out.AddF64(((const unsigned*)at)[0], ((const unsigned*)at)[1]);
        break;
    case RK_BYTES: {
        char hex[4];
        out.Add("x:");
        for (unsigned i = 0; i < f.size; i++) {
            sprintf(hex, "%02x", at[i]);
            out.Add(hex);
        }
        break;
    }
    case RK_FLAGS:
        out.AddHex32(*(const unsigned*)at);
        break;
    case RK_POINT16:
        out.AddChar('(');
        out.AddInt(((const short*)at)[0]);
        out.AddChar(',');
        out.AddInt(((const short*)at)[1]);
        out.AddChar(')');
        break;
    case RK_STRING: {
        char text[64];
        unsigned size = f.size < sizeof text - 1 ? f.size : (unsigned)sizeof text - 1;
        memcpy(text, at, size);
        text[size] = '\0';
        out.AddString(text);
        break;
    }
    case RK_WEAPON:
        ReplayAddWeapon(out, BlockAt(*(const unsigned*)at));
        break;
    case RK_REF:
        ReplayAddObjectName(out, table, f.target, BlockAt(*(const unsigned*)at), assign);
        break;
    case RK_PTR:
        ReplayAddObjectName(out, table, f.target, *(void* const*)at, assign);
        break;
    case RK_CBREF:
        AddCallbackName(out, f.target, BlockAt(*(const unsigned*)at), assign);
        break;
    case RK_CBPTR:
        AddCallbackName(out, f.target, *(void* const*)at, assign);
        break;
    case RK_UNITID:
        out.AddUnsigned(*(const unsigned short*)at);
        break;
    case RK_ARRAY:
        FormatArray(f, object, out);
        break;
    case RK_CODE:
        FormatCode(f, *(const void* const*)at, out);
        break;
    case RK_VECTOR:
        FormatVector(f, object, table, assign, out);
        break;
    case RK_SELFINDEX:
        FormatSelfIndex(f, object, out);
        break;
    case RK_CSTRING:
    case RK_CSTRINGREF:
        AddCString(out, f.kind == RK_CSTRINGREF, at, f.kind == RK_CSTRING && ReplayLoadSideText(f.object));
        break;
    case RK_CSTRINGS:
        FormatCStrings(f, object, out);
        break;
    case RK_BLOB:
        FormatArray(f, object, out);
        break;
    case RK_LOAD:
        ReplayAddLoadName(out, table, f.target, f.target == RL_MODEL || f.target == RL_COB ? LoadNativeIfLoadData(*(const unsigned*)at) : *(void* const*)at, assign);
        break;
    default:
        return false;
    }
    return true;
}

int ReplayFindObjectKind(const char* name, unsigned length)
{
    for (unsigned k = 0; k < kReplayObjectKindCount; k++) {
        if (strlen(kReplayObjectKinds[k].name) == length && strncmp(kReplayObjectKinds[k].name, name, length) == 0)
            return (int)k;
    }
    return -1;
}

const ReplayObjectField* ReplayFindObjectField(unsigned kind, const char* name)
{
    for (unsigned i = 0; i < kReplayObjectFieldCount; i++) {
        if (kReplayObjectFields[i].object == kind && strcmp(kReplayObjectFields[i].name, name) == 0)
            return &kReplayObjectFields[i];
    }
    return nullptr;
}

namespace {

const ReplayInsideSite* ObjectTextSite(const char* text, unsigned length, unsigned* index)
{
    const char* hash = (const char*)memchr(text, '#', length);
    if (hash == nullptr)
        return nullptr;
    int kind = ReplayFindObjectKind(text, (unsigned)(hash - text));
    if (kind < 0)
        return nullptr;
    const char* end = hash + 1;
    while (end < text + length && *end >= '0' && *end <= '9')
        end++;
    if (end == text + length || *end != '.')
        return nullptr;
    const char* member = end + 1;
    unsigned n = (unsigned)(text + length - member);
    char normal[96];
    unsigned written = 0;
    unsigned at = 0;
    bool indexed = false;
    for (unsigned i = 0; i < n; i++) {
        unsigned j = i + 1;
        while (member[i] == '[' && j < n && member[j] >= '0' && member[j] <= '9')
            j++;
        if (!indexed && member[i] == '[' && j > i + 1 && j < n && member[j] == ']' && written + 2 < sizeof normal) {
            at = (unsigned)strtoul(member + i + 1, nullptr, 10);
            normal[written++] = '[';
            normal[written++] = ']';
            indexed = true;
            i = j;
            continue;
        }
        if (written + 1 >= sizeof normal)
            return nullptr;
        normal[written++] = member[i];
    }
    const ReplayInsideSite* site = SiteNamed((unsigned)kind, normal, written);
    if (site == nullptr || (!site->capped && at >= site->count))
        return nullptr;
    *index = at;
    return site;
}

int ObjectTextKind(const char* text, unsigned length)
{
    const char* hash = (const char*)memchr(text, '#', length);
    if (hash == nullptr)
        return -1;
    int kind = ReplayFindObjectKind(text, (unsigned)(hash - text));
    if (kind < 0)
        return -1;
    unsigned index;
    const ReplayInsideSite* site = ObjectTextSite(text, length, &index);
    if (site != nullptr)
        return site->kind;
    const char* end = hash + 1;
    while (end < text + length && *end >= '0' && *end <= '9')
        end++;
    return end == text + length ? kind : -1;
}

}

void* ReplayResolveObject(const char* text, unsigned* kindOut, ReplayObjectTable& table, ReplayAllocFn alloc)
{
    const char* hash = strchr(text, '#');
    if (hash == nullptr)
        return nullptr;
    int kind = ReplayFindObjectKind(text, (unsigned)(hash - text));
    if (kind < 0)
        return nullptr;
    unsigned element = 0;
    const ReplayInsideSite* site = ObjectTextSite(text, (unsigned)strlen(text), &element);
    int result = ObjectTextKind(text, (unsigned)strlen(text));
    if (result < 0)
        result = kind;
    if (kindOut != nullptr)
        *kindOut = (unsigned)result;
    if (hash[1] == '?')
        return nullptr;
    const char* digits = hash + 1;
    while (*digits >= '0' && *digits <= '9')
        digits++;
    if (*digits != '\0' && site == nullptr)
        return nullptr;
    unsigned ordinal = (unsigned)atoi(hash + 1);
    if (kReplayObjectKinds[kind].scope == RS_INDEX)
        return ordinal < 256 && g_game != nullptr ? &g_game->weapons[ordinal] : nullptr;
    void* p;
    if (kReplayObjectKinds[kind].polyCount != 0)
        return nullptr;
    if (kReplayObjectKinds[kind].table != RT_ORDER) {
        EnsureTable((unsigned)kind, alloc);
        p = table.Pointer((unsigned)kind, ordinal + 1);
    } else {
        p = table.Pointer((unsigned)kind, ordinal);
        if (p == nullptr && ordinal != 0 && alloc != nullptr) {
            p = alloc(kReplayObjectKinds[kind].size);
            memset(p, 0, kReplayObjectKinds[kind].size);
            ReplayStoreVtables(kind, p);
            table.Bind((unsigned)kind, ordinal, p);
        }
    }
    if (p == nullptr)
        return p;
    FixSelf((unsigned)kind, p);
    if (site == nullptr)
        return p;
    unsigned char* first = (unsigned char*)p + site->offset;
    if (site->ref) {
        unsigned* word = (unsigned*)first;
        unsigned room = SiteRoom(*site, (const unsigned char*)p);
        if (*word == 0 && alloc != nullptr && room != 0) {
            unsigned size = room * site->stride;
            unsigned char* array = (unsigned char*)(site->module ? operator new(size) : alloc(size));
            memset(array, 0, size);
            *word = (unsigned)(array - (unsigned char*)SimBlockBase());
        }
        first = BlockAt(*word);
        if (first == nullptr || element >= room)
            return nullptr;
    }
    p = first + element * site->stride;
    ReplayStoreVtables(site->kind, p);
    FixSelf(site->kind, p);
    return p;
}

bool ReplayRestoreObjectField(const ReplayObjectField& f, void* object, const char* value, ReplayObjectTable& table, ReplayAllocFn alloc)
{
    if (!ReplayFieldLive(f, object))
        return true;
    unsigned char* at = (unsigned char*)object + f.offset;
    switch (f.kind) {
    case RK_I32:
        *(int*)at = atoi(value);
        break;
    case RK_I16:
        *(short*)at = (short)atoi(value);
        break;
    case RK_U32:
        *(unsigned*)at = strtoul(value, nullptr, 10);
        break;
    case RK_U16:
        *(unsigned short*)at = (unsigned short)strtoul(value, nullptr, 10);
        break;
    case RK_F32:
        *(unsigned*)at = strncmp(value, "f32:0x", 6) == 0 ? ParseHex8(value + 6) : 0;
        break;
    case RK_U8:
        *at = (unsigned char)strtoul(value, nullptr, 10);
        break;
    case RK_F64:
        if (strncmp(value, "f64:0x", 6) == 0 && strlen(value) >= 22) {
            ((unsigned*)at)[1] = ParseHex8(value + 6);
            ((unsigned*)at)[0] = ParseHex8(value + 14);
        } else {
            ((unsigned*)at)[0] = 0;
            ((unsigned*)at)[1] = 0;
        }
        break;
    case RK_BYTES:
        memset(at, 0, f.size);
        if (strncmp(value, "x:", 2) == 0) {
            for (unsigned i = 0; i < f.size && strlen(value + 2 + i * 2) >= 2; i++) {
                const char* h = value + 2 + i * 2;
                at[i] = (unsigned char)((h[0] <= '9' ? h[0] - '0' : h[0] - 'a' + 10) << 4 | (h[1] <= '9' ? h[1] - '0' : h[1] - 'a' + 10));
            }
        }
        break;
    case RK_EMBED:
    case RK_EMBEDS:
    case RK_REFS:
    case RK_UNITID:
    case RK_ARRAY:
    case RK_CSTRINGS:
    case RK_BLOB:
    case RK_SELF:
        return false;
    case RK_CSTRING:
    case RK_CSTRINGREF:
        return StoreCString(f.kind == RK_CSTRINGREF, at, value, alloc, f.kind == RK_CSTRING && ReplayLoadSideText(f.object));
    case RK_SELFINDEX:
        return RestoreSelfIndex(f, object, value);
    case RK_CODE:
        return RestoreCode(f, value, (const void**)at);
    case RK_VECTOR:
        return false;
    case RK_FLAGS:
        *(unsigned*)at = strncmp(value, "0x", 2) == 0 ? ParseHex8(value + 2) : 0;
        break;
    case RK_POINT16: {
        int x = 0;
        int y = 0;
        sscanf(value, "(%d,%d)", &x, &y);
        ((short*)at)[0] = (short)x;
        ((short*)at)[1] = (short)y;
        break;
    }
    case RK_STRING:
        if (value[0] != '"')
            return false;
        memset(at, 0, f.size);
        DecodeQuoted(value, at, f.size);
        break;
    case RK_WEAPON: {
        void* weapon = ReplayParseWeapon(value);
        if (weapon == nullptr && strcmp(value, "null") != 0)
            return false;
        *(unsigned*)at = weapon == nullptr ? 0u : (unsigned)((const char*)weapon - (const char*)SimBlockBase());
        break;
    }
    case RK_REF: {
        void* target = nullptr;
        if (strcmp(value, "null") != 0) {
            unsigned kind = 0;
            target = ReplayResolveObject(value, &kind, table, alloc);
            if (target == nullptr || !ReplayKindFits(f.target, kind))
                return false;
        }
        *(unsigned*)at = target == nullptr ? 0u : (unsigned)((const char*)target - (const char*)SimBlockBase());
        break;
    }
    case RK_PTR: {
        void* target = nullptr;
        if (strcmp(value, "null") != 0) {
            unsigned kind = 0;
            target = ReplayResolveObject(value, &kind, table, alloc);
            if (target == nullptr || !ReplayKindFits(f.target, kind))
                return false;
        }
        *(void**)at = ReplayLoadSideKind(f.target) ? (void*)LoadAddressIfLoadData(target) : target;
        break;
    }
    case RK_LOAD: {
        bool found = false;
        const void* target = ReplayParseLoad(f.target, value, &found);
        if (!found)
            return false;
        *(const void**)at = (f.target == RL_MODEL || f.target == RL_COB) && !ReplayLoadOwned(f.target, target) ? (const void*)LoadAddressIfLoadData(target) : target;
        break;
    }
    case RK_CBREF:
    case RK_CBPTR: {
        void* target = nullptr;
        if (strcmp(value, "null") != 0) {
            target = BindCallbackName(f.target, value, alloc);
            if (target == nullptr)
                return false;
        }
        if (f.kind == RK_CBPTR)
            *(void**)at = target;
        else
            *(unsigned*)at = target == nullptr ? 0u : (unsigned)((const char*)target - (const char*)SimBlockBase());
        break;
    }
    default:
        return false;
    }
    return true;
}

bool ReplayParseKey(const char* key, unsigned* kind, unsigned* ordinal, const char** field)
{
    const char* hash = strchr(key, '#');
    const char* dot = strrchr(key, '.');
    if (hash == nullptr || dot == nullptr || dot < hash)
        return false;
    int k = ObjectTextKind(key, (unsigned)(dot - key));
    if (k < 0)
        return false;
    *kind = (unsigned)k;
    *ordinal = (unsigned)atoi(hash + 1);
    *field = dot + 1;
    return true;
}

void ReplayObjectFieldKey(ReplayText& key, ReplayObjectTable& table, bool assign, unsigned kind, const void* object, const ReplayObjectField& f)
{
    key.Clear();
    ReplayAddObjectName(key, table, kind, object, assign);
    key.AddChar('.');
    key.Add(f.name);
}

namespace {

ReplayWalkSkipFn s_walkSkip;

enum { MAX_WALK_FIELDS = kReplayWalkableFieldCount > 0 ? kReplayWalkableFieldCount : 1, MAX_DEFERRED = 512 };

bool Walkable(const ReplayObjectField& f)
{
    if (f.kind == RK_VECTOR)
        return kReplayVectors[f.array - 1].mode == RV_OBJECT;
    return f.kind == RK_REF || f.kind == RK_EMBED || f.kind == RK_UNITID || f.kind == RK_WEAPON || f.kind == RK_REFS || f.kind == RK_EMBEDS;
}

unsigned WalkFields(const ReplaySlotSets& sets, unsigned short* out)
{
    unsigned n = 0;
    for (unsigned pass = 0; pass < 2; pass++) {
        const unsigned short* set = pass == 0 ? sets.objReads : sets.objWrites;
        unsigned count = pass == 0 ? sets.objReadCount : sets.objWriteCount;
        for (unsigned i = 0; i < count; i++) {
            if (!Walkable(kReplayObjectFields[set[i]]))
                continue;
            unsigned at = 0;
            while (at < n && out[at] != set[i])
                at++;
            if (at < n)
                continue;
            if (n == MAX_WALK_FIELDS) {
                ReplayFail("a slot set names more walkable fields than the walker holds");
                return n;
            }
            out[n++] = set[i];
        }
    }
    for (unsigned a = 1; a < n; a++) {
        for (unsigned b = a; b > 0 && out[b - 1] > out[b]; b--) {
            unsigned short t = out[b];
            out[b] = out[b - 1];
            out[b - 1] = t;
        }
    }
    return n;
}

bool InWalkFields(const unsigned short* fields, unsigned count, unsigned field)
{
    for (unsigned i = 0; i < count; i++) {
        if (fields[i] == field)
            return true;
    }
    return false;
}

void Visit(ReplayReach& reach, ReplayObjectTable& table, bool assign, unsigned short kind, void* object, const unsigned short* limit, unsigned limitCount)
{
    object = (void*)LoadSideNative(kind, object);
    if (object == nullptr || kReplayObjectKinds[kind].scope == RS_VALUE)
        return;
    if (s_walkSkip != nullptr && s_walkSkip(object))
        return;
    unsigned actual = ReplayConcreteKind(kind, object);
    if (actual == kReplayObjectKindCount)
        return;
    kind = (unsigned short)actual;
    unsigned slot = PointerHash(object) % REPLAY_REACH_HASH;
    for (; reach.slots[slot] >= 0; slot = (slot + 1) % REPLAY_REACH_HASH) {
        if (reach.object[reach.slots[slot]] == object && reach.kind[reach.slots[slot]] == kind)
            return;
    }
    if (reach.count == REPLAY_MAX_OBJECTS) {
        char message[200];
        sprintf(message, "the walk reached more than %u objects, at a %s", (unsigned)REPLAY_MAX_OBJECTS, kReplayObjectKinds[kind].name);
        ReplayFail(message);
        return;
    }
    reach.slots[slot] = (short)reach.count;
    if (assign && kReplayObjectKinds[kind].scope == RS_STATE && kReplayObjectKinds[kind].insideCount == 0 && !ReplayIsEmbedded(kind, object, table))
        table.Name(kind, object);
    reach.kind[reach.count] = kind;
    reach.object[reach.count] = object;
    reach.limit[reach.count] = limit;
    reach.limitCount[reach.count] = (unsigned short)limitCount;
    reach.count++;
}

void VisitRange(ReplayReach& reach, ReplayObjectTable& table, bool assign, unsigned short kind, void* begin, void* end, const unsigned short* limit, unsigned limitCount)
{
    unsigned stride = kReplayObjectKinds[kind].size;
    unsigned char* b = (unsigned char*)begin;
    unsigned char* e = (unsigned char*)end;
    if (b == nullptr || e < b || (unsigned)(e - b) % stride != 0 || (unsigned)(e - b) / stride >= REPLAY_MAX_OBJECTS) {
        Visit(reach, table, assign, kind, begin, limit, limitCount);
        Visit(reach, table, assign, kind, end, limit, limitCount);
        return;
    }
    for (unsigned char* u = b; u <= e; u += stride)
        Visit(reach, table, assign, kind, u, limit, limitCount);
}

struct Deferred {
    const ReplaySlotSets* sets;
    unsigned count;
    unsigned done;
    void* object[MAX_DEFERRED];
    unsigned short field[MAX_DEFERRED];
};

unsigned ElementCount(const ReplayObjectField& field, const ReplayElemSpec& elems, const unsigned char* base)
{
    if (!elems.live)
        return elems.count;
    unsigned n = ReplayLengthOf(elems.used, base);
    if (n > elems.count) {
        char message[200];
        sprintf(message, "%s.%s has %u elements, past the capacity of %u that the schema gives", kReplayObjectKinds[field.object].name, field.name, n, elems.count);
        ReplayFail(message);
        return elems.count;
    }
    return n;
}

void ExpandObject(ReplayReach& reach, ReplayObjectTable& table, bool assign, unsigned kind, unsigned char* base, const unsigned short* limit, unsigned limitCount,
                  const unsigned short* fields, unsigned fieldCount, Deferred& deferred)
{
    const unsigned short* list = limit != nullptr ? limit : fields;
    unsigned count = limit != nullptr ? limitCount : fieldCount;
    for (unsigned i = 0; i < count; i++) {
        const ReplayObjectField& field = kReplayObjectFields[list[i]];
        if (field.object != kind || !Walkable(field) || !ReplayFieldLive(field, base))
            continue;
        if (field.kind == RK_EMBED) {
            Visit(reach, table, assign, field.target, base + field.offset, limit, limitCount);
            continue;
        }
        if (field.kind == RK_EMBEDS) {
            const ReplayElemSpec& elems = kReplayElems[field.array - 1];
            for (unsigned e = 0, n = ElementCount(field, elems, base); e < n; e++)
                Visit(reach, table, assign, field.target, base + field.offset + e * elems.stride, limit, limitCount);
            continue;
        }
        if (field.kind == RK_REFS) {
            const ReplayElemSpec& elems = kReplayElems[field.array - 1];
            for (unsigned e = 0; e < elems.count; e++)
                Visit(reach, table, assign, field.target, BlockAt(((const unsigned*)(base + field.offset))[e]), limit, limitCount);
            continue;
        }
        if (field.kind == RK_VECTOR) {
            VectorView view = ViewOf(field, base);
            for (unsigned e = 0; e < view.length; e++)
                Visit(reach, table, assign, field.target, BlockAt(((const unsigned*)view.data)[e]), limit, limitCount);
            continue;
        }
        if (field.kind == RK_UNITID) {
            unsigned id = *(const unsigned short*)(base + field.offset);
            unsigned char* units;
            unsigned poolCount;
            unsigned stride;
            if (id == 0 || !TableSpan(field.target, &units, &poolCount, &stride) || id >= poolCount)
                continue;
            if (deferred.count == MAX_DEFERRED) {
                char message[200];
                sprintf(message, "more than %u unit ids are deferred, at %s", (unsigned)MAX_DEFERRED, field.name);
                ReplayFail(message);
                continue;
            }
            deferred.object[deferred.count] = units + id * stride;
            deferred.field[deferred.count++] = list[i];
            continue;
        }
        void* target = BlockAt(*(const unsigned*)(base + field.offset));
        if (field.kind == RK_REF && field.rangeEnd != 0 && InWalkFields(list, count, field.rangeEnd - 1u)) {
            const ReplayObjectField& end = kReplayObjectFields[field.rangeEnd - 1u];
            VisitRange(reach, table, assign, field.target, target, BlockAt(*(const unsigned*)(base + end.offset)), limit, limitCount);
        } else if (field.kind == RK_REF && field.rangeBegin != 0 && InWalkFields(list, count, field.rangeBegin - 1u)) {
            continue;
        } else {
            Visit(reach, table, assign, field.target, target, limit, limitCount);
        }
    }
}

void Expand(ReplayReach& reach, ReplayObjectTable& table, bool assign, unsigned at, const unsigned short* fields, unsigned fieldCount, Deferred& deferred)
{
    ExpandObject(reach, table, assign, reach.kind[at], (unsigned char*)reach.object[at], reach.limit[at], reach.limitCount[at], fields, fieldCount, deferred);
}

void VisitDeferred(ReplayReach& reach, ReplayObjectTable& table, bool assign, Deferred& deferred)
{
    for (; deferred.done < deferred.count; deferred.done++) {
        unsigned index = deferred.field[deferred.done];
        const ReplayObjectField& field = kReplayObjectFields[index];
        const unsigned short* limit = kReplayReachFields + field.reachFirst;
        unsigned limitCount = field.reachCount;
        for (unsigned i = 0; deferred.sets != nullptr && i < deferred.sets->idReachCount; i++) {
            if (deferred.sets->idReach[i].field == index) {
                limit = deferred.sets->idReach[i].reach;
                limitCount = deferred.sets->idReach[i].reachCount;
                break;
            }
        }
        Visit(reach, table, assign, field.target, deferred.object[deferred.done], limit, limitCount);
    }
    deferred.count = 0;
    deferred.done = 0;
}

void ExpandDeltaTable(ReplayReach& reach, ReplayObjectTable& table, bool assign, unsigned kind, const unsigned short* fields, unsigned fieldCount, Deferred& deferred,
                      bool visitIds)
{
    unsigned char* base;
    unsigned count;
    unsigned stride;
    if (!TableSpan(kind, &base, &count, &stride))
        return;
    for (unsigned i = 0; i < count; i++) {
        ExpandObject(reach, table, assign, kind, base + i * stride, nullptr, 0, fields, fieldCount, deferred);
        if (visitIds) {
            VisitDeferred(reach, table, assign, deferred);
        } else {
            deferred.count = 0;
            deferred.done = 0;
        }
    }
}

}

unsigned ReplayDeltaCount(const ReplayReach& reach)
{
    return reach.deltaCount;
}

bool ReplayDeltaTable(const ReplayReach& reach, unsigned index, unsigned* kind, unsigned char** base, unsigned* count, unsigned* stride)
{
    if (index >= reach.deltaCount)
        return false;
    *kind = reach.deltaKind[index];
    return TableSpan(*kind, base, count, stride);
}

bool ReplayInDeltaTable(const ReplayReach& reach, unsigned kind, const void* object)
{
    for (unsigned d = 0; d < reach.deltaCount; d++) {
        unsigned char* base;
        unsigned count;
        unsigned stride;
        if (reach.deltaKind[d] != kind || !TableSpan(kind, &base, &count, &stride))
            continue;
        const unsigned char* q = (const unsigned char*)object;
        if (q >= base && (unsigned)(q - base) % stride == 0 && (unsigned)(q - base) / stride < count)
            return true;
    }
    return false;
}

bool ReplayInReach(const ReplayReach& reach, unsigned at, unsigned fieldIndex)
{
    if (reach.limit[at] == nullptr)
        return true;
    for (unsigned i = 0; i < reach.limitCount[at]; i++) {
        if (reach.limit[at][i] == fieldIndex)
            return true;
    }
    return false;
}

void* ReplayTableElement(unsigned kind, unsigned index)
{
    unsigned char* base;
    unsigned count;
    unsigned stride;
    if (index == 0 || !TableSpan(kind, &base, &count, &stride) || index >= count)
        return nullptr;
    return base + index * stride;
}

void* ReplayTableSlot(unsigned kind, unsigned index)
{
    unsigned char* base;
    unsigned count;
    unsigned stride;
    if (!TableSpan(kind, &base, &count, &stride) || index >= count)
        return nullptr;
    return base + index * stride;
}

unsigned ReplayEventGroup(unsigned object, const void* event, void** units, unsigned max, unsigned* past)
{
    unsigned n = 0;
    *past = 0;
    unsigned char* base;
    unsigned count;
    unsigned stride;
    if (!TableSpan(ROK_UNIT, &base, &count, &stride))
        return 0;
    for (unsigned i = 0; i < kReplayObjectFieldCount; i++) {
        const ReplayObjectField& f = kReplayObjectFields[i];
        if (f.object != object || f.groupFirst == 0)
            continue;
        unsigned word = *(const unsigned*)((const unsigned char*)event + f.offset);
        unsigned char* first = BlockAt(*(const unsigned*)((const unsigned char*)event + f.groupFirst));
        if (word == 0 || first == nullptr)
            continue;
        unsigned from = first >= base ? (unsigned)(first - base) / stride : count;
        for (unsigned bit = 0; bit < 32; bit++) {
            if (!((word >> bit) & 1))
                continue;
            unsigned index = from + f.groupWord * 32 + bit;
            if (index >= count)
                (*past)++;
            else if (n < max)
                units[n++] = base + index * stride;
        }
    }
    return n;
}

void ReplaySetWalkSkip(ReplayWalkSkipFn skip)
{
    s_walkSkip = skip;
}

void ReplayWalk(ReplayReach& reach, ReplayObjectTable& table, bool assign, const ReplaySlotSets& sets, const unsigned short* rootKinds, void* const* roots, unsigned rootCount,
                const unsigned short* rootLimit, unsigned rootLimitCount)
{
    reach.count = 0;
    reach.deltaCount = 0;
    memset(reach.slots, 0xff, sizeof reach.slots);
    unsigned short fields[MAX_WALK_FIELDS];
    unsigned fieldCount = WalkFields(sets, fields);
    static Deferred deferred;
    deferred.sets = &sets;
    deferred.count = 0;
    deferred.done = 0;
    for (unsigned i = 0; i < rootCount; i++)
        Visit(reach, table, assign, rootKinds[i], roots[i], rootLimit, rootLimitCount);
    for (unsigned pass = 0; pass < 2 && g_game != nullptr; pass++) {
        const unsigned char* set = pass == 0 ? sets.reads : sets.writes;
        unsigned count = pass == 0 ? sets.readCount : sets.writeCount;
        for (unsigned i = 0; i < count; i++) {
            const ReplayField& f = kReplayFields[set[i]];
            if (f.kind == RK_REF && (f.base == RB_GAME || f.base == RB_SIM)) {
                const unsigned char* base = f.base == RB_GAME ? (const unsigned char*)g_game : (const unsigned char*)g_simGlobals;
                if (base != nullptr)
                    Visit(reach, table, assign, f.target, BlockAt(*(const unsigned*)(base + f.offset)), nullptr, 0);
            }
            if (f.kind == RK_PTR && f.base == RB_GAME)
                Visit(reach, table, assign, f.target, *(void* const*)((const unsigned char*)g_game + f.offset), nullptr, 0);
            if (f.kind == RK_VECTOR && f.base != RB_RNG && kReplayVectors[f.array - 1].mode == RV_OBJECT) {
                const unsigned char* root = f.base == RB_GAME ? (const unsigned char*)g_game : (const unsigned char*)g_simGlobals;
                VectorView view = root == nullptr ? VectorView() : ViewOf(ReplayFieldView(f), root);
                for (unsigned e = 0; e < view.length; e++)
                    Visit(reach, table, assign, kReplayVectors[f.array - 1].kind, BlockAt(((const unsigned*)view.data)[e]), nullptr, 0);
            }
        }
    }
    for (unsigned a = 0; a < sets.allOfCount; a++) {
        unsigned kind = sets.allOf[a];
        if (kReplayObjectKinds[kind].delta != 0) {
            if (reach.deltaCount == sizeof reach.deltaKind / sizeof reach.deltaKind[0]) {
                ReplayFail("a slot is all-of over more delta kinds than the walk holds");
                continue;
            }
            reach.deltaKind[reach.deltaCount++] = (unsigned short)kind;
            ExpandDeltaTable(reach, table, assign, kind, fields, fieldCount, deferred, sets.idReachCount == 0);
            continue;
        }
        if (kReplayObjectKinds[kind].table == RT_ORDER) {
            const ReplayObjectKind& k = kReplayObjectKinds[kind];
            for (unsigned i = 0; i < k.insideCount; i++) {
                const ReplayInsideSite& site = kReplayInsideSites[k.insideFirst + i];
                if (!site.ref)
                    continue;
                unsigned owners = ContainerCount(table, site.container);
                for (unsigned o = 0; o < owners; o++) {
                    const unsigned char* owner = (const unsigned char*)table.Pointer(site.container, o + 1);
                    unsigned char* first = owner == nullptr ? nullptr : BlockAt(*(const unsigned*)(owner + site.offset));
                    unsigned room = owner == nullptr ? 0 : SiteRoom(site, owner);
                    for (unsigned e = 0; first != nullptr && e < room; e++)
                        Visit(reach, table, assign, (unsigned short)kind, first + e * site.stride, nullptr, 0);
                }
            }
            continue;
        }
        unsigned char* base;
        unsigned count;
        unsigned stride;
        if (TableSpan(kind, &base, &count, &stride)) {
            for (unsigned i = 0; i < count; i++)
                Visit(reach, table, assign, (unsigned short)kind, base + i * stride, nullptr, 0);
        }
    }
    unsigned at = 0;
    bool idsLeft = sets.idReachCount != 0 && reach.deltaCount != 0;
    for (;;) {
        for (; at < reach.count; at++)
            Expand(reach, table, assign, at, fields, fieldCount, deferred);
        if (deferred.done != deferred.count) {
            VisitDeferred(reach, table, assign, deferred);
            continue;
        }
        if (!idsLeft)
            break;
        idsLeft = false;
        for (unsigned d = 0; d < reach.deltaCount; d++)
            ExpandDeltaTable(reach, table, assign, reach.deltaKind[d], fields, fieldCount, deferred, true);
    }
}

namespace {

enum { MAX_DELTA_FIELDS = 128 };

void ForgetEmbedded(ReplayKnown& known, const char* prefix, unsigned kind)
{
    for (unsigned i = 0; i < kReplayObjectFieldCount; i++) {
        const ReplayObjectField& f = kReplayObjectFields[i];
        if (f.object != kind)
            continue;
        ReplayText key;
        key.Add(prefix);
        key.AddChar('.');
        key.Add(f.name);
        if (known.Get(key.Data()) != nullptr)
            known.Set(key.Data(), "");
        if (f.kind == RK_EMBED)
            ForgetEmbedded(known, key.Data(), f.target);
        key.Free();
    }
}

void CaptureObject(ReplayText& out, ReplayKnown& known, ReplayObjectTable& table, const ReplayReach* reach, unsigned at, unsigned kind, void* object,
                   const unsigned short* set, unsigned count, char tag, ReplayText& key, ReplayText& value)
{
    for (unsigned i = 0; i < count; i++) {
        const ReplayObjectField& f = kReplayObjectFields[set[i]];
        if (f.object == kind && f.kind == RK_EMBED && !ReplayFieldLive(f, object) && (reach == nullptr || ReplayInReach(*reach, at, set[i]))) {
            ReplayObjectFieldKey(key, table, true, kind, object, f);
            ForgetEmbedded(known, key.Data(), f.target);
            continue;
        }
        if (f.object != kind || f.kind == RK_EMBED || f.kind == RK_EMBEDS || f.kind == RK_UNITID || f.kind == RK_SELF || (reach != nullptr && !ReplayInReach(*reach, at, set[i])))
            continue;
        ReplayObjectFieldKey(key, table, true, kind, object, f);
        if (!ReplayFieldLive(f, object)) {
            if (known.Get(key.Data()) != nullptr)
                known.Set(key.Data(), "");
            continue;
        }
        ReplayEmitField(out, known, table, tag, key.Data(), f, object, value);
    }
}

enum { MAX_RUN_LINE = 1000 };

bool InRuns(const ReplayObjectField& f)
{
    return f.kind == RK_I32 || f.kind == RK_U32 || f.kind == RK_U16 || f.kind == RK_I16 || f.kind == RK_U8 || f.kind == RK_FLAGS || f.kind == RK_F32;
}

class ElementRun {
public:
    ElementRun(ReplayText& out, char tag, const ReplayObjectField& f) : out(out), tag(tag), f(f), count(0), repeat(0) {}
    ~ElementRun()
    {
        first.Free();
        values.Free();
        last.Free();
    }

    void Add(const char* key, const char* value)
    {
        if (count == 0) {
            first.Clear();
            first.Add(key);
            values.Clear();
            last.Clear();
            last.Add(value);
            repeat = 1;
        } else if (strcmp(last.Data(), value) == 0) {
            repeat++;
        } else {
            AddToken();
            last.Clear();
            last.Add(value);
            repeat = 1;
        }
        count++;
        if (values.Size() > MAX_RUN_LINE)
            End();
    }

    void End()
    {
        if (count == 0)
            return;
        out.Add("  ");
        out.AddChar(tag);
        out.AddChar(' ');
        if (count == 1) {
            out.Add(first.Data());
            out.AddChar(' ');
            out.Add(last.Data());
            out.AddChar('\n');
            count = 0;
            return;
        }
        AddToken();
        const char* name = first.Data();
        unsigned object = first.Size() - (unsigned)strlen(f.name) - 1;
        for (unsigned i = 0; i < object; i++)
            out.AddChar(name[i]);
        out.AddChar('+');
        out.AddUnsigned(count);
        out.AddChar('.');
        out.Add(f.name);
        out.Add(values.Data());
        out.AddChar('\n');
        count = 0;
    }

private:
    ElementRun(const ElementRun&);
    ElementRun& operator=(const ElementRun&);

    void AddToken()
    {
        values.AddChar(' ');
        values.Add(last.Data());
        if (repeat > 1) {
            values.AddChar('*');
            values.AddUnsigned(repeat);
        }
    }

    ReplayText& out;
    char tag;
    const ReplayObjectField& f;
    ReplayText first;
    ReplayText values;
    ReplayText last;
    unsigned count;
    unsigned repeat;
};

unsigned RawWord(const ReplayObjectField& f, const void* object)
{
    const unsigned char* at = (const unsigned char*)object + f.offset;
    switch (f.kind) {
    case RK_I16:
        return (unsigned)(int)*(const short*)at;
    case RK_U16:
        return *(const unsigned short*)at;
    case RK_U8:
        return *at;
    default:
        return *(const unsigned*)at;
    }
}

bool PlainKey(unsigned kind)
{
    const ReplayObjectKind& k = kReplayObjectKinds[kind];
    return k.table != RT_ORDER && k.scope != RS_INDEX && k.polyCount == 0 && k.insideCount == 0 && ReplayVtable(kind) == nullptr
        && !ReplayLoadSideKind(kind) && OutsideKind(kind) == kReplayObjectKindCount && PolyFamilyOf(kind) == kReplayObjectKindCount;
}

void CaptureColumn(ReplayText& out, ReplayKnown& known, ReplayObjectTable& table, unsigned kind, unsigned char* base, unsigned elements, unsigned stride, const ReplayObjectField& f,
                   char tag, ReplayText& key, ReplayText& value)
{
    ElementRun run(out, tag, f);
    int* cached = PlainKey(kind) ? known.Column((unsigned)(&f - kReplayObjectFields), elements) : nullptr;
    for (unsigned e = 0; e < elements; e++) {
        void* object = base + e * stride;
        bool live = ReplayFieldLive(f, object);
        if (cached != nullptr && live && cached[e] != 0 && known.Stamped(cached[e] - 1, RawWord(f, object))) {
            run.End();
            continue;
        }
        ReplayObjectFieldKey(key, table, true, kind, object, f);
        if (!live) {
            run.End();
            if (known.Get(key.Data()) != nullptr)
                known.Set(key.Data(), "");
            continue;
        }
        ReplayFormatObjectField(f, object, table, true, value);
        if (known.Changed(key.Data(), value.Data()))
            run.Add(key.Data(), value.Data());
        else
            run.End();
        if (cached != nullptr) {
            int at = known.Index(key.Data());
            known.Stamp(at, RawWord(f, object));
            cached[e] = at + 1;
        }
    }
    run.End();
}

}

void ReplayCaptureObjects(ReplayText& out, ReplayKnown& known, ReplayObjectTable& table, const ReplayReach& reach, const unsigned short* set, unsigned count, char tag)
{
    ReplayText key;
    ReplayText value;
    for (unsigned at = 0; at < reach.count; at++) {
        if (!ReplayInDeltaTable(reach, reach.kind[at], reach.object[at]))
            CaptureObject(out, known, table, &reach, at, reach.kind[at], reach.object[at], set, count, tag, key, value);
    }
    for (unsigned d = 0; d < reach.deltaCount; d++) {
        unsigned kind;
        unsigned char* base;
        unsigned elements;
        unsigned stride;
        unsigned short mine[MAX_DELTA_FIELDS];
        unsigned n = 0;
        for (unsigned i = 0; i < count && n < MAX_DELTA_FIELDS; i++) {
            const ReplayObjectField& f = kReplayObjectFields[set[i]];
            if (f.object == reach.deltaKind[d] && !(tag == 'r' && InRuns(f)))
                mine[n++] = set[i];
        }
        if (!ReplayDeltaTable(reach, d, &kind, &base, &elements, &stride))
            continue;
        for (unsigned e = 0; n != 0 && e < elements; e++)
            CaptureObject(out, known, table, nullptr, 0, kind, base + e * stride, mine, n, tag, key, value);
        for (unsigned i = 0; i < count; i++) {
            const ReplayObjectField& f = kReplayObjectFields[set[i]];
            if (f.object == reach.deltaKind[d] && tag == 'r' && InRuns(f))
                CaptureColumn(out, known, table, kind, base, elements, stride, f, tag, key, value);
        }
    }
    key.Free();
    value.Free();
}

ReplayObjectField ReplayFieldView(const ReplayField& f)
{
    ReplayObjectField view = {};
    view.name = f.name;
    view.offset = f.offset;
    view.size = f.size;
    view.kind = f.kind;
    view.array = f.array;
    view.target = f.target;
    return view;
}

namespace {

void EmitLine(ReplayText& out, char tag, const char* key, const char* value)
{
    out.Add("  ");
    out.AddChar(tag);
    out.AddChar(' ');
    out.Add(key);
    out.AddChar(' ');
    out.Add(value);
    out.AddChar('\n');
}

unsigned BracketLength(const char* text)
{
    return text != nullptr && text[0] == '[' ? (unsigned)strtoul(text + 1, nullptr, 10) : 0;
}

void ElementKey(ReplayText& name, const char* key, unsigned index)
{
    name.Clear();
    name.Add(key);
    name.AddChar('[');
    name.AddUnsigned(index);
    name.AddChar(']');
}

void FormatRefElement(const ReplayObjectField& f, const void* object, unsigned index, ReplayObjectTable& table, bool assign, ReplayText& out)
{
    out.Clear();
    ReplayAddObjectName(out, table, f.target, BlockAt(((const unsigned*)((const unsigned char*)object + f.offset))[index]), assign);
}

void EmitRefs(ReplayText& out, ReplayKnown& known, ReplayObjectTable& table, char tag, const char* key, const ReplayObjectField& f, const void* object, ReplayText& scratch)
{
    ReplayText name;
    for (unsigned i = 0; i < kReplayElems[f.array - 1].count; i++) {
        FormatRefElement(f, object, i, table, true, scratch);
        ElementKey(name, key, i);
        if (known.Changed(name.Data(), scratch.Data()))
            EmitLine(out, tag, name.Data(), scratch.Data());
    }
    name.Free();
}

void EmitVector(ReplayText& out, ReplayKnown& known, ReplayObjectTable& table, char tag, const char* key, const ReplayObjectField& f, const void* object, const char* now)
{
    const ReplayVectorSpec& spec = kReplayVectors[f.array - 1];
    if (spec.mode == RV_SCALAR) {
        EmitArray(out, known, key, key, tag, now, spec.size);
        return;
    }
    unsigned before = BracketLength(known.Get(key));
    if (known.Changed(key, now))
        EmitLine(out, tag, key, now);
    if (spec.mode == RV_OBJECT)
        return;
    VectorView view = ViewOf(f, object);
    if (spec.mode == RV_CSTRING || spec.mode == RV_CSTRINGREF) {
        ReplayText text;
        ReplayText name;
        for (unsigned i = 0; i < view.length; i++) {
            text.Clear();
            AddCString(text, spec.mode == RV_CSTRINGREF, view.data + i * view.size);
            ElementKey(name, key, i);
            if (i >= before)
                known.Set(name.Data(), text.Data());
            if (i >= before || known.Changed(name.Data(), text.Data()))
                EmitLine(out, tag, name.Data(), text.Data());
        }
        text.Free();
        name.Free();
        return;
    }
    ReplayText value;
    for (unsigned i = 0; i < view.length; i++) {
        for (unsigned k = 0; k < kReplayObjectFieldCount; k++) {
            const ReplayObjectField& ef = kReplayObjectFields[k];
            if (ef.object != spec.kind)
                continue;
            char sub[REPLAY_KEY_BYTES];
            _snprintf(sub, sizeof sub, "%s[%u].%s", key, i, ef.name);
            sub[sizeof sub - 1] = '\0';
            bool fresh = i >= before;
            ReplayFormatObjectField(ef, view.data + i * view.size, table, true, value);
            if (ef.kind == RK_VECTOR) {
                if (fresh)
                    known.Set(sub, "");
                EmitVector(out, known, table, tag, sub, ef, view.data + i * view.size, value.Data());
                continue;
            }
            if (fresh)
                known.Set(sub, value.Data());
            if (fresh || known.Changed(sub, value.Data()))
                EmitLine(out, tag, sub, value.Data());
        }
    }
    value.Free();
}

void EmitCStrings(ReplayText& out, ReplayKnown& known, char tag, const char* key, const ReplayObjectField& f, const void* object, const char* now)
{
    bool whole = known.Changed(key, now);
    if (whole)
        EmitLine(out, tag, key, now);
    if (now[0] != '[')
        return;
    const unsigned char* data = StringsAt(f, object);
    bool ref = kReplayArrays[f.array - 1].strings == 2;
    unsigned length = StringsLength(f, object);
    ReplayText text;
    ReplayText name;
    for (unsigned i = 0; i < length; i++) {
        text.Clear();
        AddCString(text, ref, data + i * sizeof(unsigned));
        ElementKey(name, key, i);
        if (whole)
            known.Set(name.Data(), text.Data());
        if (whole || known.Changed(name.Data(), text.Data()))
            EmitLine(out, tag, name.Data(), text.Data());
    }
    text.Free();
    name.Free();
}

}

ReplayFreshBlockFn& ReplayFreshBlockHook()
{
    static ReplayFreshBlockFn hook;
    return hook;
}

bool ReplayFieldBytesZero(const ReplayObjectField& f, const void* object)
{
    const unsigned char* at = (const unsigned char*)object + f.offset;
    for (unsigned i = 0; i < f.size; i++) {
        if (at[i] != 0)
            return false;
    }
    return f.size != 0;
}

static bool FreshAndZero(const ReplayObjectField& f, const void* object)
{
    return ReplayFreshBlockHook() != nullptr && ReplayFreshBlockHook()(object) && ReplayFieldBytesZero(f, object);
}

void ReplayEmitField(ReplayText& out, ReplayKnown& known, ReplayObjectTable& table, char tag, const char* key, const ReplayObjectField& f, const void* object, ReplayText& scratch)
{
    if (f.kind == RK_REFS) {
        EmitRefs(out, known, table, tag, key, f, object, scratch);
        return;
    }
    ReplayFormatObjectField(f, object, table, true, scratch);
    if (f.kind == RK_CSTRINGS) {
        EmitCStrings(out, known, tag, key, f, object, scratch.Data());
        return;
    }
    if (f.kind == RK_BLOB) {
        ReplayText bytes;
        bool named = ReplayBlobKey(f, object, table, bytes);
        EmitArray(out, known, key, named ? bytes.Data() : key, tag, scratch.Data(), 1);
        bytes.Free();
        return;
    }
    if (f.kind == RK_ARRAY) {
        unsigned char* data;
        unsigned count;
        bool fresh = tag == 'w' && ReplayFreshBlockHook() != nullptr && ArrayData(f, object, &data, &count) && ReplayFreshBlockHook()(data);
        EmitArray(out, known, key, key, tag, scratch.Data(), kReplayArrays[f.array - 1].elem, fresh);
        return;
    }
    if (f.kind == RK_VECTOR) {
        EmitVector(out, known, table, tag, key, f, object, scratch.Data());
        return;
    }
    if (tag == 'w' && known.Get(key) == nullptr && FreshAndZero(f, object)) {
        known.Set(key, scratch.Data());
        return;
    }
    if (known.Changed(key, scratch.Data())) {
        out.Add("  ");
        out.AddChar(tag);
        out.AddChar(' ');
        out.Add(key);
        out.AddChar(' ');
        out.Add(scratch.Data());
        out.AddChar('\n');
    }
}

bool ReplayApplyArray(const ReplayObjectField& f, void* object, const char* key, const char* value, ReplayKnown& known, bool memory, ReplayAllocFn alloc)
{
    const ReplayArraySpec& a = kReplayArrays[f.array - 1];
    unsigned char* at = memory ? (unsigned char*)object + f.offset : nullptr;
    if (strcmp(value, "null") == 0) {
        if (!a.ref && !a.raw)
            return false;
        if (memory)
            *(unsigned*)at = 0;
        known.Set(key, "null");
        return true;
    }
    const char* p = value;
    unsigned count;
    if (*p == '[') {
        char* end;
        count = (unsigned)strtoul(p + 1, &end, 10);
        if (*end != ']' || count > MAX_ARRAY_ELEMENTS || (!a.ref && !a.raw && count * a.elem > a.capacity))
            return false;
        p = end + 1;
        if (*p == ' ')
            p++;
        ReplayText zero;
        zero.AddChar('[');
        zero.AddUnsigned(count);
        zero.AddChar(']');
        for (unsigned i = 0; i < count * a.elem * 2; i++)
            zero.AddChar('0');
        known.Set(key, zero.Data());
        zero.Free();
        if (memory) {
            if (a.ref || a.raw) {
                if (alloc == nullptr)
                    return false;
                unsigned char* mem = (unsigned char*)alloc(count == 0 ? 1 : count * a.elem);
                if (mem != nullptr)
                    memset(mem, 0, count * a.elem);
                if (a.raw)
                    *(unsigned char**)at = mem;
                else
                    *(unsigned*)at = mem == nullptr ? 0u : (unsigned)(mem - (unsigned char*)SimBlockBase());
            } else {
                memset(at, 0, count * a.elem);
            }
        }
    } else {
        const char* old = known.Get(key);
        if (old == nullptr || old[0] != '[')
            return false;
        count = ArrayCount(old);
    }
    char* text = known.Edit(key);
    char* hex = text + (ArrayHex(text) - text);
    unsigned char* data = nullptr;
    if (memory) {
        data = a.raw ? *(unsigned char**)at : a.ref ? BlockAt(*(const unsigned*)at) : at;
        if (data == nullptr && count != 0)
            return false;
    }
    unsigned width = a.elem * 2;
    while (*p != '\0') {
        if (*p == ' ') {
            p++;
            continue;
        }
        char* end;
        unsigned long index = strtoul(p, &end, 10);
        if (*end != ':')
            return false;
        p = end + 1;
        unsigned length = 0;
        while ((p[length] >= '0' && p[length] <= '9') || (p[length] >= 'a' && p[length] <= 'f'))
            length++;
        if (length % width != 0 || (unsigned long long)index * width + length > (unsigned long long)count * width)
            return false;
        memcpy(hex + index * width, p, length);
        if (memory) {
            for (unsigned i = 0; i < length / 2; i++)
                data[index * a.elem + i] = (unsigned char)(HexDigit(p[i * 2]) << 4 | HexDigit(p[i * 2 + 1]));
        }
        p += length;
    }
    return true;
}

bool ReplayBlobKey(const ReplayObjectField& f, const void* object, const ReplayObjectTable& table, ReplayText& out)
{
    out.Clear();
    const void* target = *(const void* const*)((const unsigned char*)object + f.offset);
    if (target == nullptr || kReplayObjectKinds[f.target].table != RT_ORDER)
        return false;
    unsigned ordinal = table.Find(f.target, target);
    if (ordinal == 0)
        return false;
    out.Add(kReplayObjectKinds[f.target].name);
    out.AddChar('#');
    out.AddUnsigned(ordinal);
    out.Add("[]");
    return true;
}

bool ReplayApplyBlob(const ReplayObjectField& f, void* object, const char* key, const char* value, ReplayKnown& known, bool memory, ReplayObjectTable& table, ReplayAllocFn alloc)
{
    size_t length = strlen(key);
    char target[REPLAY_KEY_BYTES];
    const char* storeKey = key;
    int kind = -1;
    unsigned ordinal = 0;
    if (length >= 3 && strcmp(key + length - 2, "[]") == 0) {
        char pointer[REPLAY_KEY_BYTES];
        if (length - 2 >= sizeof pointer)
            return false;
        memcpy(pointer, key, length - 2);
        pointer[length - 2] = '\0';
        const char* named = known.Get(pointer);
        const char* hash = named == nullptr ? nullptr : strchr(named, '#');
        kind = hash == nullptr ? -1 : ReplayFindObjectKind(named, (unsigned)(hash - named));
        ordinal = hash == nullptr ? 0u : (unsigned)atoi(hash + 1);
        if (kind >= 0 && ordinal != 0 && kReplayObjectKinds[kind].table == RT_ORDER) {
            _snprintf(target, sizeof target, "%.*s#%u[]", (int)(hash - named), named, ordinal);
            target[sizeof target - 1] = '\0';
            storeKey = target;
        }
    }
    if (!ReplayApplyArray(f, object, storeKey, value, known, memory, alloc))
        return false;
    if (storeKey == key || !memory || value[0] != '[')
        return true;
    table.Bind((unsigned)kind, ordinal, *(void**)((unsigned char*)object + f.offset));
    return true;
}

bool ReplayParseElementKey(const char* key, char* prefix, unsigned size, unsigned* index, const char** sub)
{
    const char* open = strchr(key, '[');
    if (open == nullptr || open[1] < '0' || open[1] > '9')
        return false;
    char* end;
    unsigned long at = strtoul(open + 1, &end, 10);
    if (end[0] != ']' || end[1] != '.' || (unsigned)(open - key) >= size)
        return false;
    memcpy(prefix, key, (unsigned)(open - key));
    prefix[open - key] = '\0';
    *index = (unsigned)at;
    *sub = end + 2;
    return true;
}

namespace {

bool ParseBracket(const char** p, unsigned* length, unsigned* capacity)
{
    char* end;
    *length = (unsigned)strtoul(*p + 1, &end, 10);
    if (*end != '/')
        return false;
    *capacity = (unsigned)strtoul(end + 1, &end, 10);
    if (*end != ']' || *capacity < *length || *capacity > MAX_ARRAY_ELEMENTS)
        return false;
    *p = end + 1;
    return true;
}

bool IsElementwise(unsigned mode)
{
    return mode == RV_VALUE || mode == RV_CSTRING || mode == RV_CSTRINGREF;
}

void StoreWords(unsigned char* at, const unsigned char* data, unsigned length, unsigned capacity, unsigned size)
{
    unsigned* words = (unsigned*)(at + 4);
    if (data == nullptr) {
        words[0] = words[1] = words[2] = 0;
        return;
    }
    unsigned first = (unsigned)(data - (const unsigned char*)SimBlockBase());
    words[0] = first;
    words[1] = first + length * size;
    words[2] = first + capacity * size;
}

}

bool ReplayApplyVector(const ReplayObjectField& f, void* object, const char* key, const char* value, ReplayKnown& known, bool memory, ReplayObjectTable& table, ReplayAllocFn alloc)
{
    const ReplayVectorSpec& spec = kReplayVectors[f.array - 1];
    unsigned char* at = (unsigned char*)object + f.offset;
    const char* p = value;
    unsigned length;
    unsigned capacity;
    if (*p == '[') {
        if (!ParseBracket(&p, &length, &capacity))
            return false;
        if (*p == ' ')
            p++;
        ReplayText canonical;
        AddBracket(canonical, length, capacity);
        if (spec.mode == RV_OBJECT) {
            canonical.Add(*p == '\0' ? "" : " ");
            canonical.Add(p);
        } else if (spec.mode == RV_SCALAR) {
            for (unsigned i = 0; i < length * spec.size * 2; i++)
                canonical.AddChar('0');
        }
        known.Set(key, canonical.Data());
        canonical.Free();
        VectorView old = {};
        if (memory) {
            old = ViewOf(f, object);
            unsigned char* data = old.data;
            if (data == nullptr || old.capacity != capacity) {
                if (capacity != 0 && alloc == nullptr)
                    return false;
                data = capacity == 0 ? nullptr : (unsigned char*)alloc(capacity * spec.size);
                if (data != nullptr)
                    memset(data, 0, capacity * spec.size);
                if (data != nullptr && old.data != nullptr && IsElementwise(spec.mode))
                    memcpy(data, old.data, (old.length < length ? old.length : length) * spec.size);
            } else if (spec.mode == RV_SCALAR) {
                memset(data, 0, capacity * spec.size);
            }
            StoreWords(at, data, length, capacity, spec.size);
        }
        if (spec.mode == RV_OBJECT) {
            VectorView view = memory ? ViewOf(f, object) : VectorView();
            for (unsigned i = 0; i < length; i++) {
                char token[96];
                unsigned n = 0;
                while (*p != '\0' && *p != ',' && n + 1 < sizeof token)
                    token[n++] = *p++;
                token[n] = '\0';
                if (*p == ',')
                    p++;
                if (!memory)
                    continue;
                void* target = nullptr;
                if (strcmp(token, "null") != 0) {
                    unsigned found = 0;
                    target = ReplayResolveObject(token, &found, table, alloc);
                    if (target == nullptr || !ReplayKindFits(spec.kind, found))
                        return false;
                }
                if (view.data == nullptr)
                    return false;
                ((unsigned*)view.data)[i] = target == nullptr ? 0u : (unsigned)((const char*)target - (const char*)SimBlockBase());
            }
            return true;
        }
        if (IsElementwise(spec.mode))
            return true;
    } else {
        const char* old = known.Get(key);
        if (spec.mode != RV_SCALAR || old == nullptr || old[0] != '[')
            return false;
        p = old;
        if (!ParseBracket(&p, &length, &capacity))
            return false;
        p = value;
    }
    char* text = known.Edit(key);
    char* hex = strchr(text, ']') + 1;
    unsigned char* data = memory ? ViewOf(f, object).data : nullptr;
    if (memory && data == nullptr && length != 0)
        return false;
    unsigned width = spec.size * 2;
    while (*p != '\0') {
        if (*p == ' ') {
            p++;
            continue;
        }
        char* end;
        unsigned long index = strtoul(p, &end, 10);
        if (*end != ':')
            return false;
        p = end + 1;
        unsigned run = 0;
        while ((p[run] >= '0' && p[run] <= '9') || (p[run] >= 'a' && p[run] <= 'f'))
            run++;
        if (run % width != 0 || (unsigned long long)index * width + run > (unsigned long long)length * width)
            return false;
        memcpy(hex + index * width, p, run);
        if (memory) {
            if (data == nullptr)
                return false;
            for (unsigned i = 0; i < run / 2; i++)
                data[index * spec.size + i] = (unsigned char)(HexDigit(p[i * 2]) << 4 | HexDigit(p[i * 2 + 1]));
        }
        p += run;
    }
    return true;
}

bool ReplayApplyVectorElement(const ReplayObjectField& f, void* object, unsigned index, const char* sub, const char* fullKey, const char* value, ReplayKnown& known, bool memory, ReplayObjectTable& table, ReplayAllocFn alloc)
{
    const ReplayVectorSpec& spec = kReplayVectors[f.array - 1];
    if (spec.mode != RV_VALUE)
        return false;
    const char* open = strchr(sub, '[');
    char name[64];
    size_t length = open == nullptr ? strlen(sub) : (size_t)(open - sub);
    if (length >= sizeof name)
        return false;
    memcpy(name, sub, length);
    name[length] = '\0';
    const ReplayObjectField* ef = ReplayFindObjectField(spec.kind, name);
    if (ef == nullptr)
        return false;
    unsigned char* element = nullptr;
    if (memory) {
        VectorView view = ViewOf(f, object);
        if (index >= view.length)
            return false;
        element = view.data + index * view.size;
    }
    if (open == nullptr) {
        if (ef->kind == RK_VECTOR)
            return ReplayApplyVector(*ef, element, fullKey, value, known, memory, table, alloc);
        known.Set(fullKey, value);
        return !memory || ReplayRestoreObjectField(*ef, element, value, table, alloc);
    }
    char* end;
    unsigned long at = strtoul(open + 1, &end, 10);
    if (ef->kind != RK_VECTOR || end == open + 1 || *end != ']')
        return false;
    if (end[1] == '\0')
        return ReplayApplyVectorString(*ef, element, (unsigned)at, fullKey, value, known, memory, alloc);
    if (end[1] != '.')
        return false;
    return ReplayApplyVectorElement(*ef, element, (unsigned)at, end + 2, fullKey, value, known, memory, table, alloc);
}

bool ReplayApplyVectorString(const ReplayObjectField& f, void* object, unsigned index, const char* fullKey, const char* value, ReplayKnown& known, bool memory, ReplayAllocFn alloc)
{
    const ReplayVectorSpec& spec = kReplayVectors[f.array - 1];
    if (spec.mode != RV_CSTRING && spec.mode != RV_CSTRINGREF)
        return false;
    known.Set(fullKey, value);
    if (!memory)
        return true;
    VectorView view = ViewOf(f, object);
    return index < view.length && StoreCString(spec.mode == RV_CSTRINGREF, view.data + index * view.size, value, alloc);
}

bool ReplayApplyCStrings(const ReplayObjectField& f, void* object, const char* key, const char* value, ReplayKnown& known, bool memory, ReplayAllocFn alloc)
{
    const ReplayArraySpec& a = kReplayArrays[f.array - 1];
    unsigned char* at = (unsigned char*)object + f.offset;
    bool stored = a.ref || a.raw;
    if (strcmp(value, "null") == 0) {
        if (!stored)
            return false;
        if (memory)
            *(unsigned*)at = 0;
        known.Set(key, value);
        return true;
    }
    char* end = nullptr;
    unsigned long count = value[0] == '[' ? strtoul(value + 1, &end, 10) : 0;
    if (value[0] != '[' || *end != ']' || end[1] != '\0' || count > MAX_ARRAY_ELEMENTS || (!stored && count * sizeof(unsigned) > a.capacity))
        return false;
    known.Set(key, value);
    if (!memory)
        return true;
    if (!stored) {
        memset(at, 0, count * sizeof(unsigned));
        return true;
    }
    if (alloc == nullptr)
        return false;
    unsigned char* mem = (unsigned char*)alloc(count == 0 ? 1u : (unsigned)count * sizeof(unsigned));
    if (mem != nullptr)
        memset(mem, 0, count * sizeof(unsigned));
    if (a.raw)
        *(unsigned char**)at = mem;
    else
        *(unsigned*)at = mem == nullptr ? 0u : (unsigned)(mem - (unsigned char*)SimBlockBase());
    return true;
}

bool ReplayApplyCStringsElement(const ReplayObjectField& f, void* object, const char* key, unsigned index, const char* fullKey, const char* value, ReplayKnown& known, bool memory, ReplayAllocFn alloc)
{
    const char* bracket = known.Get(key);
    if (bracket == nullptr || bracket[0] != '[' || index >= (unsigned)strtoul(bracket + 1, nullptr, 10))
        return false;
    known.Set(fullKey, value);
    if (!memory)
        return true;
    unsigned char* data = StringsAt(f, object);
    return data != nullptr && StoreCString(kReplayArrays[f.array - 1].strings == 2, data + index * sizeof(unsigned), value, alloc);
}

void ReplayCompareCStrings(const ReplayObjectField& f, const void* object, const char* key, const ReplayKnown& known, ReplayReportFn report, ReplayHashFn hash)
{
    ReplayText now;
    FormatCStrings(f, object, now);
    hash(now.Data());
    const char* recorded = known.Get(key);
    if (recorded == nullptr || strcmp(recorded, now.Data()) != 0) {
        report(key, recorded == nullptr ? "no value" : recorded, now.Data());
        now.Free();
        return;
    }
    now.Free();
    if (recorded[0] != '[')
        return;
    const unsigned char* data = StringsAt(f, object);
    bool ref = kReplayArrays[f.array - 1].strings == 2;
    unsigned length = StringsLength(f, object);
    ReplayText text;
    char name[REPLAY_KEY_BYTES];
    for (unsigned i = 0; i < length; i++) {
        text.Clear();
        AddCString(text, ref, data + i * sizeof(unsigned));
        hash(text.Data());
        _snprintf(name, sizeof name, "%s[%u]", key, i);
        name[sizeof name - 1] = '\0';
        const char* want = known.Get(name);
        if (want == nullptr)
            report(name, "no value", text.Data());
        else if (strcmp(want, text.Data()) != 0)
            report(name, want, text.Data());
    }
    text.Free();
}

void ReplayCompareVector(const ReplayObjectField& f, const void* object, const char* key, const ReplayKnown& known, ReplayObjectTable& table, ReplayReportFn report, ReplayHashFn hash)
{
    const ReplayVectorSpec& spec = kReplayVectors[f.array - 1];
    VectorView view = ViewOf(f, object);
    ReplayText now;
    FormatVector(f, object, table, false, now);
    hash(now.Data());
    const char* recorded = known.Get(key);
    if (recorded == nullptr) {
        report(key, "no value", now.Data());
        now.Free();
        return;
    }
    const char* p = recorded;
    unsigned length = 0;
    unsigned capacity = 0;
    if (!ParseBracket(&p, &length, &capacity)) {
        report(key, recorded, now.Data());
        now.Free();
        return;
    }
    char name[REPLAY_KEY_BYTES];
    char a[48];
    char b[48];
    if (length != view.length) {
        _snprintf(name, sizeof name, "%s.length", key);
        name[sizeof name - 1] = '\0';
        sprintf(a, "%u", length);
        sprintf(b, "%u", view.length);
        report(name, a, b);
    }
    if (capacity != view.capacity) {
        _snprintf(name, sizeof name, "%s.capacity", key);
        name[sizeof name - 1] = '\0';
        sprintf(a, "%u", capacity);
        sprintf(b, "%u", view.capacity);
        report(name, a, b);
    }
    unsigned common = length < view.length ? length : view.length;
    if (spec.mode == RV_VALUE) {
        ReplayText value;
        for (unsigned i = 0; i < common; i++) {
            for (unsigned k = 0; k < kReplayObjectFieldCount; k++) {
                const ReplayObjectField& ef = kReplayObjectFields[k];
                if (ef.object != spec.kind)
                    continue;
                _snprintf(name, sizeof name, "%s[%u].%s", key, i, ef.name);
                name[sizeof name - 1] = '\0';
                if (ef.kind == RK_VECTOR) {
                    ReplayCompareVector(ef, view.data + i * view.size, name, known, table, report, hash);
                    continue;
                }
                ReplayFormatObjectField(ef, view.data + i * view.size, table, false, value);
                hash(value.Data());
                const char* want = known.Get(name);
                if (want == nullptr)
                    report(name, "no value", value.Data());
                else if (strcmp(want, value.Data()) != 0)
                    report(name, want, value.Data());
            }
        }
        value.Free();
    } else if (spec.mode == RV_CSTRING || spec.mode == RV_CSTRINGREF) {
        ReplayText text;
        for (unsigned i = 0; i < common; i++) {
            text.Clear();
            AddCString(text, spec.mode == RV_CSTRINGREF, view.data + i * view.size);
            hash(text.Data());
            _snprintf(name, sizeof name, "%s[%u]", key, i);
            name[sizeof name - 1] = '\0';
            const char* want = known.Get(name);
            if (want == nullptr)
                report(name, "no value", text.Data());
            else if (strcmp(want, text.Data()) != 0)
                report(name, want, text.Data());
        }
        text.Free();
    } else if (spec.mode == RV_SCALAR) {
        const char* want = p;
        const char* have = strchr(now.Data(), ']') + 1;
        unsigned width = spec.size * 2;
        for (unsigned i = 0; i < common; i++) {
            if (strncmp(want + i * width, have + i * width, width) != 0) {
                _snprintf(name, sizeof name, "%s[%u]", key, i);
                name[sizeof name - 1] = '\0';
                char x[24];
                char y[24];
                memcpy(x, want + i * width, width);
                x[width] = '\0';
                memcpy(y, have + i * width, width);
                y[width] = '\0';
                report(name, x, y);
            }
        }
    } else {
        if (*p == ' ')
            p++;
        const char* have = strchr(now.Data(), ']') + 1;
        if (*have == ' ')
            have++;
        for (unsigned i = 0; i < common; i++) {
            char x[96];
            char y[96];
            unsigned n = 0;
            while (*p != '\0' && *p != ',' && n + 1 < sizeof x)
                x[n++] = *p++;
            x[n] = '\0';
            if (*p == ',')
                p++;
            n = 0;
            while (*have != '\0' && *have != ',' && n + 1 < sizeof y)
                y[n++] = *have++;
            y[n] = '\0';
            if (*have == ',')
                have++;
            if (strcmp(x, y) != 0) {
                _snprintf(name, sizeof name, "%s[%u]", key, i);
                name[sizeof name - 1] = '\0';
                report(name, x, y);
            }
        }
    }
    now.Free();
}

bool ReplayParseRefsKey(const char* key, char* prefix, unsigned size, unsigned* index)
{
    size_t length = strlen(key);
    if (length < 4 || key[length - 1] != ']')
        return false;
    const char* open = key + length - 1;
    while (open > key && open[-1] >= '0' && open[-1] <= '9')
        open--;
    if (open == key + length - 1 || open == key || open[-1] != '[' || (unsigned)(open - 1 - key) >= size)
        return false;
    memcpy(prefix, key, (unsigned)(open - 1 - key));
    prefix[open - 1 - key] = '\0';
    *index = (unsigned)strtoul(open, nullptr, 10);
    return true;
}

bool ReplayRestoreRefsElement(const ReplayObjectField& f, void* object, unsigned index, const char* value, ReplayObjectTable& table, ReplayAllocFn alloc)
{
    if (f.kind != RK_REFS || index >= kReplayElems[f.array - 1].count)
        return false;
    void* target = nullptr;
    if (strcmp(value, "null") != 0) {
        unsigned kind = 0;
        target = ReplayResolveObject(value, &kind, table, alloc);
        if (target == nullptr || !ReplayKindFits(f.target, kind))
            return false;
    }
    ((unsigned*)((unsigned char*)object + f.offset))[index] = target == nullptr ? 0u : (unsigned)((const char*)target - (const char*)SimBlockBase());
    return true;
}

void ReplayCompareRefs(const ReplayObjectField& f, const void* object, const char* key, const ReplayKnown& known, ReplayObjectTable& table, ReplayReportFn report, ReplayHashFn hash)
{
    ReplayText now;
    char name[REPLAY_KEY_BYTES];
    for (unsigned i = 0; i < kReplayElems[f.array - 1].count; i++) {
        FormatRefElement(f, object, i, table, false, now);
        hash(now.Data());
        _snprintf(name, sizeof name, "%s[%u]", key, i);
        name[sizeof name - 1] = '\0';
        const char* want = known.Get(name);
        if (want == nullptr)
            report(name, "no value", now.Data());
        else if (strcmp(want, now.Data()) != 0)
            report(name, want, now.Data());
    }
    now.Free();
}

void ReplayArrayDiff(const char* recorded, const char* replayed, ReplayText& out)
{
    bool a = recorded[0] == '[';
    bool b = replayed[0] == '[';
    if (!a || !b) {
        out.Add(a ? "recorded an array, replayed " : "recorded ");
        out.Add(a ? replayed : recorded);
        out.Add(a ? "" : ", replayed an array");
        return;
    }
    unsigned countA = ArrayCount(recorded);
    unsigned countB = ArrayCount(replayed);
    const char* hexA = ArrayHex(recorded);
    const char* hexB = ArrayHex(replayed);
    if (countA != countB) {
        char text[96];
        sprintf(text, "recorded %u elements, replayed %u", countA, countB);
        out.Add(text);
        return;
    }
    unsigned length = (unsigned)strlen(hexA);
    unsigned first = length;
    unsigned differing = 0;
    for (unsigned i = 0; i + 1 < length; i += 2) {
        if (hexA[i] != hexB[i] || hexA[i + 1] != hexB[i + 1]) {
            if (first == length)
                first = i / 2;
            differing++;
        }
    }
    char text[160];
    sprintf(text, "byte %u of %u: recorded %.2s, replayed %.2s, %u bytes differ", first, length / 2, hexA + first * 2, hexB + first * 2, differing);
    out.Add(text);
}

bool ReplayIsArrayText(const char* text)
{
    return text[0] == '[' && text[1] >= '0' && text[1] <= '9';
}

void ReplayAddStruct(ReplayText& t, const char* tag, const char* name, unsigned kind, const void* p, ReplayObjectTable& table)
{
    if (p == nullptr) {
        t.Add("  ");
        t.Add(tag);
        t.AddChar(' ');
        t.Add(name);
        t.Add(" null\n");
        return;
    }
    ReplayText value;
    for (unsigned i = 0; i < kReplayObjectFieldCount; i++) {
        const ReplayObjectField& f = kReplayObjectFields[i];
        if (f.object != kind)
            continue;
        ReplayFormatObjectField(f, p, table, true, value);
        t.Add("  ");
        t.Add(tag);
        t.AddChar(' ');
        t.Add(name);
        t.AddChar('.');
        t.Add(f.name);
        t.AddChar(' ');
        t.Add(value.Data());
        t.AddChar('\n');
    }
    value.Free();
}

unsigned ReplayEventObject(unsigned table, int kind)
{
    const ReplayEventTable& t = kReplayEventTables[table];
    for (unsigned i = 0; i < t.count; i++) {
        if (kReplayEventKinds[t.first + i].kind == kind)
            return kReplayEventKinds[t.first + i].object;
    }
    return t.header;
}

unsigned ReplayEffectObject(unsigned table, int kind)
{
    for (unsigned id = 0; id < RET_COUNT; id++) {
        const ReplayEventTable& other = kReplayEventTables[id];
        for (unsigned i = 0; i < other.count; i++) {
            if (kReplayEventKinds[other.first + i].kind == kind)
                return kReplayEventKinds[other.first + i].object;
        }
    }
    return kReplayEventTables[table].header;
}

void ReplayAddEvent(ReplayText& t, const char* name, unsigned table, const void* p, unsigned size, ReplayObjectTable& objects)
{
    unsigned char copy[REPLAY_EVENT_MAX];
    memset(copy, 0, sizeof copy);
    if (p == nullptr) {
        ReplayAddStruct(t, "a", name, kReplayEventTables[table].header, nullptr, objects);
        return;
    }
    memcpy(copy, p, size < sizeof copy ? size : sizeof copy);
    ReplayAddStruct(t, "a", name, ReplayEventObject(table, *(int*)copy), copy, objects);
}

void ReplayAddStructs(ReplayText& t, const char* tag, const char* name, unsigned kind, const void* p, int count, ReplayObjectTable& table)
{
    if (p == nullptr || count <= 0) {
        t.Add("  ");
        t.Add(tag);
        t.AddChar(' ');
        t.Add(name);
        t.Add(p == nullptr ? " null\n" : " []\n");
        return;
    }
    for (int i = 0; i < count; i++) {
        char element[96];
        sprintf(element, "%.80s[%d]", name, i);
        ReplayAddStruct(t, tag, element, kind, (const unsigned char*)p + (unsigned)i * kReplayObjectKinds[kind].size, table);
    }
}

void ReplayAddValue(ReplayText& t, unsigned kind, const void* p, ReplayObjectTable& table)
{
    ReplayText value;
    t.AddChar('(');
    bool first = true;
    for (unsigned i = 0; i < kReplayObjectFieldCount; i++) {
        const ReplayObjectField& f = kReplayObjectFields[i];
        if (f.object != kind)
            continue;
        if (!first)
            t.AddChar(',');
        first = false;
        ReplayFormatObjectField(f, p, table, true, value);
        t.Add(value.Data());
    }
    t.AddChar(')');
    value.Free();
}

void ReplayAddValueOrNull(ReplayText& t, unsigned kind, const void* p, ReplayObjectTable& table)
{
    if (p == nullptr)
        t.Add("null");
    else
        ReplayAddValue(t, kind, p, table);
}

void ReplayAddValueSized(ReplayText& t, unsigned kind, const void* p, unsigned size, ReplayObjectTable& table)
{
    if (p == nullptr) {
        t.Add("null");
        return;
    }
    unsigned char copy[REPLAY_EVENT_MAX];
    memset(copy, 0, sizeof copy);
    unsigned limit = kReplayObjectKinds[kind].size < sizeof copy ? kReplayObjectKinds[kind].size : (unsigned)sizeof copy;
    memcpy(copy, p, size < limit ? size : limit);
    ReplayAddValue(t, kind, copy, table);
}

void ReplayAddEffect(ReplayText& t, unsigned table, const void* p, unsigned size, ReplayObjectTable& objects)
{
    if (p == nullptr) {
        t.Add("null");
        return;
    }
    if (table >= RET_COUNT) {
        ReplayFail("an effect is published by a subsystem that has no events table");
        return;
    }
    unsigned char copy[REPLAY_EVENT_MAX];
    memset(copy, 0, sizeof copy);
    memcpy(copy, p, size < sizeof copy ? size : sizeof copy);
    ReplayAddValue(t, ReplayEffectObject(table, *(int*)copy), copy, objects);
}

unsigned ReplaySubsystemEvents(const char* subsystem)
{
    for (unsigned i = 0; i < kReplaySubsystemCount; i++) {
        if (strcmp(kReplaySubsystems[i].name, subsystem) == 0)
            return kReplaySubsystems[i].events;
    }
    return RET_COUNT;
}

void ReplayAddValueList(ReplayText& t, unsigned kind, const void* p, unsigned count, ReplayObjectTable& table)
{
    t.AddChar('[');
    for (unsigned i = 0; i < count; i++) {
        if (i != 0)
            t.AddChar(',');
        ReplayAddValue(t, kind, (const unsigned char*)p + i * kReplayObjectKinds[kind].size, table);
    }
    t.AddChar(']');
}

bool ReplayNextListValue(const char** cursor, char* piece, unsigned size)
{
    const char* q = *cursor;
    if (*q == '[' || *q == ',')
        q++;
    if (*q == ']' || *q == '\0')
        return false;
    unsigned n = 0;
    int depth = 0;
    bool quoted = false;
    for (; *q != '\0'; q++) {
        if (quoted) {
            if (*q == '\\' && q[1] != '\0') {
                if (n + 2 < size) {
                    piece[n++] = *q;
                    piece[n++] = q[1];
                }
                q++;
                continue;
            }
            quoted = *q != '"';
        } else if (*q == '"') {
            quoted = true;
        } else if (*q == '(') {
            depth++;
        } else if (*q == ')') {
            depth--;
        } else if ((*q == ',' || *q == ']') && depth == 0) {
            break;
        }
        if (n + 1 < size)
            piece[n++] = *q;
    }
    piece[n] = '\0';
    *cursor = q;
    return true;
}

void ReplayAddInOut(ReplayText& t, unsigned kind, const void* p, ReplayObjectTable& table)
{
    if (p == nullptr)
        t.Add("null");
    else
        ReplayAddValue(t, kind, p, table);
}

bool ReplayParseValue(unsigned kind, const char* text, void* p, ReplayObjectTable& table, ReplayAllocFn alloc)
{
    if (text[0] != '(')
        return false;
    const char* q = text + 1;
    for (unsigned i = 0; i < kReplayObjectFieldCount; i++) {
        const ReplayObjectField& f = kReplayObjectFields[i];
        if (f.object != kind)
            continue;
        char piece[256];
        unsigned n = 0;
        int depth = 0;
        bool quoted = false;
        for (; *q != '\0'; q++) {
            if (quoted) {
                if (*q == '\\' && q[1] != '\0') {
                    if (n + 2 < sizeof piece) {
                        piece[n++] = *q;
                        piece[n++] = q[1];
                    }
                    q++;
                    continue;
                }
                quoted = *q != '"';
            } else if (*q == '"') {
                quoted = true;
            } else if (*q == '(') {
                depth++;
            } else if (*q == ')' && depth == 0) {
                break;
            } else if (*q == ')') {
                depth--;
            } else if (*q == ',' && depth == 0) {
                break;
            }
            if (n + 1 < sizeof piece)
                piece[n++] = *q;
        }
        piece[n] = '\0';
        if (!ReplayRestoreObjectField(f, p, piece, table, alloc))
            return false;
        bool last = true;
        for (unsigned j = i + 1; j < kReplayObjectFieldCount; j++)
            last = last && kReplayObjectFields[j].object != kind;
        if (last)
            break;
        if (*q != ',')
            return false;
        q++;
    }
    return *q == ')' && q[1] == '\0';
}

ReplayOrdinals& ReplayHandles()
{
    static ReplayOrdinals handles;
    return handles;
}

ReplayBindCallbackFn& ReplayBindCallbackHook()
{
    static ReplayBindCallbackFn hook;
    return hook;
}

namespace {

enum { MAX_ACTIVE_CALLBACKS = 8 };

ReplayCallbackScope* s_scopes[MAX_ACTIVE_CALLBACKS];
unsigned s_callbackDepth;

ReplayCallbackScope* FindScope(const void* object)
{
    for (unsigned i = 0; i < MAX_ACTIVE_CALLBACKS; i++) {
        if (s_scopes[i] != nullptr && s_scopes[i]->Object() == object)
            return s_scopes[i];
    }
    return nullptr;
}

}

ReplayCallbackScope::ReplayCallbackScope() : active(false), callback(0), object(nullptr), original(nullptr), ordinal(0), indent(4), table(nullptr)
{
}

ReplayCallbackScope::~ReplayCallbackScope()
{
    Stop();
    lines.Free();
}

void ReplayCallbackScope::Start(unsigned id, void* target, unsigned number, ReplayObjectTable& names, const void* thunkVtable, unsigned width)
{
    if (active || target == nullptr)
        return;
    unsigned slot = 0;
    while (slot < MAX_ACTIVE_CALLBACKS && s_scopes[slot] != nullptr)
        slot++;
    if (slot == MAX_ACTIVE_CALLBACKS || FindScope(target) != nullptr)
        abort();
    active = true;
    callback = id;
    object = target;
    ordinal = number;
    indent = width;
    table = &names;
    original = *(const void* const*)target;
    *(const void**)target = thunkVtable;
    s_scopes[slot] = this;
}

void ReplayCallbackScope::Stop()
{
    if (!active)
        return;
    active = false;
    for (unsigned i = 0; i < MAX_ACTIVE_CALLBACKS; i++) {
        if (s_scopes[i] == this)
            s_scopes[i] = nullptr;
    }
    *(const void**)object = original;
}

ReplayCallbackCall::ReplayCallbackCall(const void* target, unsigned method) : scope(nullptr)
{
    ReplayCallbackScope* found = FindScope(target);
    if (found == nullptr) {
        abort();
        return;
    }
    scope = found;
    if (s_callbackDepth != 0)
        ReplayFail("a callback made inside a callback of an import is not recorded");
    s_callbackDepth++;
    const ReplayCallbackType& type = kReplayCallbacks[found->callback];
    text.Add(found->indent == 2 ? "\n  c " : "\n    c ");
    text.Add(type.handle);
    text.AddChar('#');
    text.AddUnsigned(found->ordinal);
    text.AddChar('.');
    text.Add(type.methods[method]);
}

ReplayCallbackCall::~ReplayCallbackCall()
{
    scope->lines.AddText(text);
    s_callbackDepth--;
    text.Free();
}

const void* ReplayCallbackCall::Original(unsigned slot) const
{
    return ((const void* const*)scope->original)[slot];
}

const void* ReplayVptrOf(const void* object)
{
    return *(const void* const*)object;
}

unsigned ReplayCallbackDepth()
{
    return s_callbackDepth;
}

unsigned ReplaySnapshots::Add(const void* buffer, unsigned size)
{
    if (count == REPLAY_MAX_SNAPSHOTS)
        abort();
    data[count] = buffer;
    bytes[count] = size;
    return ++count;
}

void ReplaySnapshots::Emit(ReplayText& out) const
{
    for (unsigned n = 0; n < count; n++) {
        const unsigned char* p = (const unsigned char*)data[n];
        unsigned at = 0;
        do {
            unsigned run = bytes[n] - at < REPLAY_SNAPSHOT_LINE_BYTES ? bytes[n] - at : REPLAY_SNAPSHOT_LINE_BYTES;
            out.Add("  o snapshot#");
            out.AddUnsigned(n + 1);
            out.Add(" x:");
            AddHex(out, p + at, run);
            out.AddChar('\n');
            at += run;
        } while (at < bytes[n]);
    }
}

unsigned ReplayFirstSnapshotDifference(const char* hex, const void* data, unsigned bytes)
{
    const unsigned char* p = (const unsigned char*)data;
    unsigned length = (unsigned)strlen(hex) / 2;
    unsigned common = length < bytes ? length : bytes;
    for (unsigned i = 0; i < common; i++) {
        if ((unsigned char)(HexDigit(hex[i * 2]) << 4 | HexDigit(hex[i * 2 + 1])) != p[i])
            return i;
    }
    return length == bytes ? ~0u : common;
}

namespace {

struct LoadEntry {
    unsigned base;
    unsigned size;
    unsigned short load;
    unsigned short kind;
    unsigned index;
    bool held;
    char name[260];
    std::vector<unsigned char> bytes;
};

typedef std::map<unsigned long long, LoadEntry*> LoadKeyMap;

struct OwnRange {
    unsigned base;
    unsigned size;
    unsigned short load;
    unsigned short kind;
    unsigned index;
};

std::vector<OwnRange>* s_ownRangesAt;
std::map<unsigned long long, unsigned>* s_ownRootsAt;

std::vector<OwnRange>& OwnRanges()
{
    if (s_ownRangesAt == nullptr)
        s_ownRangesAt = new std::vector<OwnRange>;
    return *s_ownRangesAt;
}

std::map<unsigned long long, unsigned>& OwnRoots()
{
    if (s_ownRootsAt == nullptr)
        s_ownRootsAt = new std::map<unsigned long long, unsigned>;
    return *s_ownRootsAt;
}

const OwnRange* OwnContaining(unsigned load, unsigned address)
{
    const std::vector<OwnRange>& ranges = OwnRanges();
    for (size_t i = 0; i < ranges.size(); i++) {
        if (ranges[i].load == load && address - ranges[i].base < ranges[i].size)
            return &ranges[i];
    }
    return nullptr;
}

std::vector<LoadEntry*>* s_loadEntriesAt;
LoadKeyMap* s_loadKeysAt;

std::vector<LoadEntry*>& LoadEntries()
{
    if (s_loadEntriesAt == nullptr)
        s_loadEntriesAt = new std::vector<LoadEntry*>;
    return *s_loadEntriesAt;
}

LoadKeyMap& LoadKeys()
{
    if (s_loadKeysAt == nullptr)
        s_loadKeysAt = new LoadKeyMap;
    return *s_loadKeysAt;
}

unsigned long long LoadKey(unsigned load, unsigned kind, unsigned index)
{
    return ((unsigned long long)load << 48) | ((unsigned long long)kind << 32) | index;
}

size_t LoadAfter(unsigned base)
{
    size_t low = 0;
    size_t high = LoadEntries().size();
    while (low < high) {
        size_t mid = (low + high) / 2;
        if (LoadEntries()[mid]->base <= base)
            low = mid + 1;
        else
            high = mid;
    }
    return low;
}

void LoadForget(size_t at)
{
    LoadEntry* e = LoadEntries()[at];
    if (e->held && LoadKeys()[LoadKey(e->load, e->kind, e->index)] == e)
        LoadKeys().erase(LoadKey(e->load, e->kind, e->index));
    delete e;
    LoadEntries().erase(LoadEntries().begin() + at);
}

void LoadInsert(LoadEntry* e)
{
    size_t after = LoadAfter(e->base);
    while (after > 0 && LoadEntries()[after - 1]->base + LoadEntries()[after - 1]->size > e->base) {
        LoadForget(after - 1);
        after--;
    }
    while (after < LoadEntries().size() && LoadEntries()[after]->base < e->base + e->size)
        LoadForget(after);
    LoadEntries().insert(LoadEntries().begin() + after, e);
}

LoadEntry* LoadContaining(const void* p)
{
    unsigned at = (unsigned)(size_t)p;
    size_t after = LoadAfter(at);
    if (after == 0)
        return nullptr;
    LoadEntry* e = LoadEntries()[after - 1];
    return at - e->base < e->size ? e : nullptr;
}

const unsigned char* LoadHolderElement(const ReplayLoadHolder& h, unsigned index, unsigned char* base, unsigned stride)
{
    if (h.how == RLH_MEMBER)
        return base + (size_t)index * stride + h.offset;
    if (g_game == nullptr)
        return nullptr;
    unsigned char* array = BlockAt(*(const unsigned*)((const unsigned char*)g_game + h.offset));
    return array == nullptr ? nullptr : array + (size_t)index * sizeof(void*);
}

bool LoadResolve(LoadEntry* e)
{
    if (e->held)
        return true;
    const ReplayLoadKind& load = kReplayLoads[e->load];
    for (unsigned n = 0; n < load.holderCount; n++) {
        const ReplayLoadHolder& h = kReplayLoadHolders[load.firstHolder + n];
        unsigned char* base;
        unsigned count;
        unsigned stride;
        if (!TableSpan(h.kind, &base, &count, &stride))
            continue;
        for (unsigned i = 0; i < count; i++) {
            const unsigned char* slot = LoadHolderElement(h, i, base, stride);
            if (slot != nullptr && (unsigned)(size_t)LoadNativeIfLoadData(*(const unsigned*)slot) == e->base) {
                e->kind = h.kind;
                e->index = i;
                e->held = true;
                LoadKeys()[LoadKey(e->load, e->kind, e->index)] = e;
                return true;
            }
        }
    }
    return false;
}

void LoadFail(const char* format, const char* load, const char* detail)
{
    char message[400];
    _snprintf(message, sizeof message, format, load, detail);
    message[sizeof message - 1] = '\0';
    ReplayFail(message);
}

bool LoadSame(const ReplayLoadUse& use, const LoadEntry& e)
{
    return strcmp(use.name, e.name) == 0 && use.bytes.size() == e.bytes.size() && (e.bytes.empty() || memcmp(&use.bytes[0], &e.bytes[0], e.bytes.size()) == 0);
}

}


namespace {

bool InImage(const void* p, unsigned base, unsigned size, unsigned bytes)
{
    unsigned at = (unsigned)(size_t)p;
    return at >= base && at - base <= size && size - (at - base) >= bytes;
}

void WalkFaces(unsigned base, unsigned size, const Object3do* node, unsigned depth, void (*visit)(PieceFrame*, unsigned, void*), void* context)
{
    for (; node != nullptr && depth < 64; node = node->sibling) {
        if (!InImage(node, base, size, sizeof(Object3do)))
            return;
        if (node->faceCount > 0 && InImage(node->faces, base, size, (unsigned)node->faceCount * sizeof(PieceFrame))) {
            for (int i = 0; i < node->faceCount; i++)
                visit(node->faces + i, (unsigned)(size_t)(node->faces + i) - base, context);
        }
        if (node->child != nullptr)
            WalkFaces(base, size, node->child, depth + 1, visit, context);
    }
}

struct FaceFind {
    unsigned offset;
    PieceFrame* face;
};

void FindFace(PieceFrame* face, unsigned offset, void* context)
{
    FaceFind* f = (FaceFind*)context;
    if (offset == f->offset)
        f->face = face;
}

struct BindCapture {
    ReplayObjectTable* table;
    ReplayLoadUse* use;
    const void* base;
    unsigned size;
};

void CaptureFace(PieceFrame* face, unsigned offset, void* context)
{
    BindCapture* c = (BindCapture*)context;
    unsigned flags = *(unsigned*)&face->flags;
    if ((flags & 7) == 0 && face->ptr_10 == 0)
        return;
    ReplayLoadBind bind;
    memset(&bind, 0, sizeof bind);
    bind.offset = offset;
    bind.flags = flags;
    bind.fillColor = (unsigned)face->fillColor;
    bind.texKind = (unsigned)face->texKind;
    const void* src = face->color;
    if ((flags & 2) != 0 && src != nullptr && !InImage(src, (unsigned)(size_t)c->base, c->size, 1)) {
        ReplayText name;
        ReplayAddObjectName(name, *c->table, ROK_FRAMETABLE, src, true);
        _snprintf(bind.src, sizeof bind.src, "%s", name.Data());
        bind.src[sizeof bind.src - 1] = '\0';
    } else {
        strcpy(bind.src, "null");
    }
    if ((flags & 2) != 0) {
        _snprintf(bind.tex, sizeof bind.tex, "=%u", (unsigned)face->ptr_10);
    } else if (face->ptr_10 == 0) {
        strcpy(bind.tex, "null");
    } else if (InImage((const void*)(size_t)face->ptr_10, (unsigned)(size_t)c->base, c->size, 1)) {
        _snprintf(bind.tex, sizeof bind.tex, "+%u", (unsigned)((const char*)(size_t)face->ptr_10 - (const char*)c->base));
    } else {
        ReplayText name;
        ReplayAddObjectName(name, *c->table, ROK_GAFFRAME, (const void*)(size_t)face->ptr_10, true);
        _snprintf(bind.tex, sizeof bind.tex, "%s", name.Data());
    }
    bind.tex[sizeof bind.tex - 1] = '\0';
    c->use->binds.push_back(bind);
}

}

void ReplayEachFace(const void* base, unsigned size, void (*visit)(PieceFrame*, unsigned, void*), void* context)
{
    WalkFaces((unsigned)(size_t)base, size, (const Object3do*)base, 0, visit, context);
}

PieceFrame* ReplayFaceAt(const void* base, unsigned size, unsigned offset)
{
    FaceFind f = { offset, nullptr };
    ReplayEachFace(base, size, FindFace, &f);
    return f.face;
}

void ReplayLoadsReset()
{
    for (size_t i = 0; i < LoadEntries().size(); i++)
        delete LoadEntries()[i];
    LoadEntries().clear();
    LoadKeys().clear();
    OwnRanges().clear();
    OwnRoots().clear();
}

void ReplayLoadOwn(unsigned load, unsigned kind, unsigned index, unsigned root, const unsigned* ranges, unsigned count)
{
    OwnRoots()[LoadKey(load, kind, index)] = root;
    for (unsigned i = 0; i < count; i++) {
        OwnRange r = { ranges[i * 2], ranges[i * 2 + 1], (unsigned short)load, (unsigned short)kind, index };
        OwnRanges().push_back(r);
    }
}

bool ReplayLoadOwned(unsigned load, const void* p)
{
    return p != nullptr && OwnContaining(load, (unsigned)(size_t)p) != nullptr;
}

void ReplayLoadNote(unsigned load, const char* name, const void* data, unsigned size)
{
    if (data == nullptr || size == 0 || load >= kReplayLoadCount)
        return;
    LoadEntry* e = new LoadEntry;
    e->base = (unsigned)(size_t)data;
    e->size = size;
    e->load = (unsigned short)load;
    e->kind = 0;
    e->index = 0;
    e->held = false;
    _snprintf(e->name, sizeof e->name, "%s", name);
    e->name[sizeof e->name - 1] = '\0';
    e->bytes.assign((const unsigned char*)data, (const unsigned char*)data + size);
    LoadInsert(e);
}

void ReplayLoadAdopt(unsigned load, unsigned kind, unsigned index, const void* base, unsigned size)
{
    LoadEntry* e = new LoadEntry;
    e->base = (unsigned)(size_t)base;
    e->size = size;
    e->load = (unsigned short)load;
    e->kind = (unsigned short)kind;
    e->index = index;
    e->held = true;
    e->name[0] = '\0';
    LoadInsert(e);
    LoadKeys()[LoadKey(load, kind, index)] = e;
}

bool ReplayAddLoadName(ReplayText& t, ReplayObjectTable& table, unsigned load, const void* p, bool assign)
{
    if (p == nullptr) {
        t.Add("null");
        return true;
    }
    const OwnRange* own = OwnContaining(load, (unsigned)(size_t)p);
    if (own != nullptr) {
        t.Add(kReplayObjectKinds[own->kind].name);
        t.AddChar('#');
        t.AddUnsigned(own->index);
        return true;
    }
    if (LoadNativeIfRegion((unsigned)(size_t)p) != nullptr) {
        t.Add("?load");
        return true;
    }
    LoadEntry* e = LoadContaining(p);
    if (e == nullptr || e->load != load) {
        if (assign && e == nullptr)
            LoadFail("a pointer into no %s load: %s", kReplayLoads[load].name, "no file that a loader read holds it");
        else if (assign)
            LoadFail("a pointer into no %s load: it is in the load of %s", kReplayLoads[load].name, e->name);
        t.Add("?");
        return false;
    }
    if (!LoadResolve(e)) {
        if (assign)
            LoadFail("no holder holds the %s load of %s", kReplayLoads[load].name, e->name);
        t.Add("?");
        return false;
    }
    if (assign) {
        std::vector<ReplayLoadUse*>& uses = table.LoadUses();
        ReplayLoadUse* use = nullptr;
        for (size_t i = 0; i < uses.size() && use == nullptr; i++) {
            if (uses[i]->load == e->load && uses[i]->kind == e->kind && uses[i]->index == e->index)
                use = uses[i];
        }
        if (use == nullptr) {
            use = new ReplayLoadUse;
            use->load = e->load;
            use->kind = e->kind;
            use->index = e->index;
            _snprintf(use->name, sizeof use->name, "%s", e->name);
            use->name[sizeof use->name - 1] = '\0';
            use->bytes = e->bytes;
            uses.push_back(use);
            if (strcmp(kReplayLoads[load].name, "model") == 0) {
                BindCapture capture = { &table, use, (const void*)(size_t)e->base, e->size };
                ReplayEachFace(capture.base, e->size, CaptureFace, &capture);
            }
        } else if (!LoadSame(*use, *e)) {
            LoadFail("the same holder has two different files in the %s load of %s", kReplayLoads[load].name, e->name);
        }
    }
    t.Add(kReplayObjectKinds[e->kind].name);
    t.AddChar('#');
    t.AddUnsigned(e->index);
    unsigned offset = (unsigned)(size_t)p - e->base;
    if (offset != 0) {
        t.AddChar('+');
        t.AddUnsigned(offset);
    }
    return true;
}

const void* ReplayParseLoad(unsigned load, const char* text, bool* found)
{
    *found = false;
    if (strcmp(text, "null") == 0) {
        *found = true;
        return nullptr;
    }
    const char* hash = strchr(text, '#');
    if (hash == nullptr)
        return nullptr;
    int kind = ReplayFindObjectKind(text, (unsigned)(hash - text));
    if (kind < 0)
        return nullptr;
    char* end;
    unsigned long index = strtoul(hash + 1, &end, 10);
    if (end == hash + 1)
        return nullptr;
    unsigned long offset = 0;
    if (*end == '+' && end[1] >= '0' && end[1] <= '9')
        offset = strtoul(end + 1, &end, 10);
    if (*end != '\0')
        return nullptr;
    std::map<unsigned long long, unsigned>::const_iterator own = OwnRoots().find(LoadKey(load, (unsigned)kind, (unsigned)index));
    if (own != OwnRoots().end()) {
        *found = true;
        return (const void*)(size_t)(own->second + offset);
    }
    LoadKeyMap::const_iterator at = LoadKeys().find(LoadKey(load, (unsigned)kind, (unsigned)index));
    if (at == LoadKeys().end() || offset >= at->second->size)
        return nullptr;
    *found = true;
    return (const void*)(size_t)(at->second->base + offset);
}

void ReplayAddLoadLines(const ReplayObjectTable& table, ReplayText& out)
{
    const std::vector<ReplayLoadUse*>& uses = table.LoadUses();
    for (size_t i = 0; i < uses.size(); i++) {
        const ReplayLoadUse& use = *uses[i];
        out.Add("load ");
        out.Add(kReplayLoads[use.load].name);
        out.AddChar(' ');
        out.Add(kReplayObjectKinds[use.kind].name);
        out.AddChar('#');
        out.AddUnsigned(use.index);
        out.AddChar(' ');
        out.AddString(use.name);
        out.Add(" [");
        out.AddUnsigned((unsigned)use.bytes.size());
        out.Add("]\n");
        for (size_t at = 0; at < use.bytes.size(); at += REPLAY_SNAPSHOT_LINE_BYTES) {
            size_t run = use.bytes.size() - at < REPLAY_SNAPSHOT_LINE_BYTES ? use.bytes.size() - at : REPLAY_SNAPSHOT_LINE_BYTES;
            const unsigned char* p = &use.bytes[at];
            size_t k = 0;
            while (k < run && p[k] == 0)
                k++;
            if (k == run)
                continue;
            out.Add("  x ");
            out.AddUnsigned((unsigned)at);
            out.AddChar(':');
            AddHex(out, p, (unsigned)run);
            out.AddChar('\n');
        }
        for (size_t b = 0; b < use.binds.size(); b++) {
            const ReplayLoadBind& bind = use.binds[b];
            char hex[96];
            out.Add("  bind ");
            out.AddUnsigned(bind.offset);
            _snprintf(hex, sizeof hex, " %u %s %u %s %u\n", bind.flags, bind.src, bind.fillColor, bind.tex, bind.texKind);
            out.Add(hex);
        }
    }
}

const char* ReplayReadDebrisCache(ReplayCacheStart& start)
{
    start = ReplayCacheStart();
    DebrisCache& cache = g_debrisMemCache;
    const unsigned char* base = (const unsigned char*)cache.base.get();
    if (base == nullptr)
        return nullptr;
    start.taken = true;
    start.cap = (unsigned)cache.cap;
    start.cur = (unsigned)((const unsigned char*)cache.cur.get() - base);
    const unsigned char* slots = (const unsigned char*)&g_explodedPieces[0];
    bool curAtBlock = false;
    for (unsigned at = 0; at < start.cap;) {
        const DebrisCacheChunk* chunk = (const DebrisCacheChunk*)(base + at);
        ReplayCacheBlock block;
        block.offset = at;
        block.size = (unsigned)chunk->size;
        block.owner = -1;
        block.live = false;
        if (chunk->size < 8 || block.size > start.cap - at)
            return "the blocks of the debris cache do not tile its arena";
        const unsigned char* owner = (const unsigned char*)chunk->owner.get();
        if (owner != nullptr) {
            unsigned index = (unsigned)(owner - slots) / (unsigned)sizeof(g_explodedPieces[0]);
            if (owner < slots || (owner - slots) % sizeof(g_explodedPieces[0]) != 0 || index >= sizeof(g_explodedPieces) / sizeof(g_explodedPieces[0]))
                return "a block of the debris cache is owned by something other than a slot of g_explodedPieces";
            block.owner = (int)index;
            block.live = (const unsigned char*)g_explodedPieces[index].get() == base + at + 8;
        }
        curAtBlock = curAtBlock || at == start.cur;
        start.blocks.push_back(block);
        at += block.size;
    }
    return curAtBlock ? nullptr : "the cursor of the debris cache is not at the start of a block";
}

void ReplayCaptureDebrisCache(ReplayCacheStart& start)
{
    const char* failure = ReplayReadDebrisCache(start);
    if (failure != nullptr)
        ReplayFail(failure);
}

namespace {

void AddCacheBlock(ReplayText& out, const char* prefix, const ReplayCacheBlock& b, bool live)
{
    out.Add(prefix);
    out.AddUnsigned(b.offset);
    out.AddChar(' ');
    out.AddUnsigned(b.size);
    out.AddChar(' ');
    if (b.owner < 0) {
        out.Add("null");
    } else {
        out.Add("ExplodedSlot#");
        out.AddUnsigned((unsigned)b.owner);
        if (live && b.live)
            out.Add(" live");
    }
    out.AddChar('\n');
}

}

void ReplayAddCacheChanges(const ReplayCacheStart& before, const ReplayCacheStart& after, ReplayText& out)
{
    ReplayText blocks;
    size_t j = 0;
    for (size_t i = 0; i < after.blocks.size(); i++) {
        const ReplayCacheBlock& b = after.blocks[i];
        while (j < before.blocks.size() && before.blocks[j].offset < b.offset)
            j++;
        const ReplayCacheBlock* was = j < before.blocks.size() ? &before.blocks[j] : nullptr;
        if (was == nullptr || was->offset != b.offset || was->size != b.size || was->owner != b.owner)
            AddCacheBlock(blocks, "  d block ", b, false);
    }
    if (!after.taken && before.taken) {
        out.Add("  d cache none\n");
    } else if (after.taken && (!before.taken || before.cap != after.cap || before.cur != after.cur || blocks.Size() != 0)) {
        out.Add("  d cache ");
        out.AddUnsigned(after.cap);
        out.AddChar(' ');
        out.AddUnsigned(after.cur);
        out.AddChar('\n');
        out.AddText(blocks);
    }
    blocks.Free();
}

void ReplayAddCacheLines(const ReplayCacheStart& start, ReplayText& out)
{
    if (start.blocks.empty())
        return;
    out.Add("cache debris ");
    out.AddUnsigned(start.cap);
    out.AddChar(' ');
    out.AddUnsigned(start.cur);
    out.AddChar('\n');
    for (size_t i = 0; i < start.blocks.size(); i++)
        AddCacheBlock(out, "  block ", start.blocks[i], true);
}

void ReplayCodeNumbers(bool on)
{
    s_codeNumbers = on;
}
