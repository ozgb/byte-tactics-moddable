#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "load_data.h"
#include "../graphics/gaf_frame.h"
#include "../graphics/object3do.h"
#include "../graphics/piece_frame.h"
#include "../../interfaces/host.h"

namespace {

enum Kind { KIND_GAF, KIND_TABLE, KIND_FRAME, KIND_MODEL, KIND_COB, KIND_BYTES };

struct Registered {
    const unsigned char* native;
    unsigned size;
    int kind;
    int mapIndex;
};

struct Mapped {
    const unsigned char* native;
    unsigned size;
    unsigned linear;
    unsigned hash;
    int live;
};

struct FaceSlot {
    int mapIndex;
    unsigned offset;
};

struct Allocation {
    unsigned offset;
    unsigned size;
    unsigned hash;
};

FaceSlot* s_faces;
unsigned s_faceCount;
unsigned s_faceCapacity;

Allocation* s_allocations;
unsigned s_allocationCount;
unsigned s_allocationCapacity;
unsigned s_allocationsSealed;
int s_loadDepth;
int s_bracketClosed;

unsigned char* s_region;
unsigned s_base;
int s_passOwn;
int s_mirror;
unsigned s_mirrored;
void (__cdecl* s_bindModel)(void* model);
unsigned* s_bound;
unsigned s_boundCount;
unsigned s_boundCapacity;
unsigned s_size;
unsigned s_bump;
unsigned s_classWordsSize;
unsigned s_classWordsHash;
unsigned s_mark;
int s_marked;
void (__stdcall* s_fatal)(const char* text);

Registered* s_registered;
unsigned s_registeredCount;
unsigned s_registeredCapacity;
Mapped* s_mapped;
unsigned s_mappedCount;
unsigned s_mappedCapacity;
void* s_lock;

struct Locked {
    Locked()
    {
        if (s_lock == nullptr)
            s_lock = host_mutex_create();
        host_mutex_lock(s_lock);
    }
    ~Locked()
    {
        host_mutex_unlock(s_lock);
    }
};

void Fatal(const char* text)
{
    if (s_fatal != nullptr)
        s_fatal(text);
    fputs(text, stderr);
    exit(2);
}

void FatalAddress(const char* what, unsigned address)
{
    char text[100];
    sprintf(text, "load_data: %x %s", address, what);
    Fatal(text);
}

unsigned FindRegistered(const void* p)
{
    unsigned lo = 0;
    unsigned hi = s_registeredCount;
    const unsigned char* at = (const unsigned char*)p;
    while (lo < hi) {
        unsigned mid = (lo + hi) / 2;
        if (s_registered[mid].native <= at)
            lo = mid + 1;
        else
            hi = mid;
    }
    if (lo == 0)
        return (unsigned)-1;
    Registered& r = s_registered[lo - 1];
    return at < r.native + r.size ? lo - 1 : (unsigned)-1;
}

unsigned HashBytes(const unsigned char* bytes, unsigned size)
{
    unsigned hash = 0x811c9dc5;
    const unsigned* words = (const unsigned*)bytes;
    for (unsigned i = 0; i < size / 4; i++)
        hash = (hash ^ words[i]) * 0x1000193;
    return hash;
}

void Grow(void** array, unsigned* capacity, unsigned count, unsigned element)
{
    if (count < *capacity)
        return;
    unsigned grown = *capacity == 0 ? 256 : *capacity * 2;
    void* bigger = realloc(*array, (size_t)grown * element);
    if (bigger == nullptr)
        Fatal("load_data: out of memory");
    *array = bigger;
    *capacity = grown;
}

void Register(const void* buffer, unsigned size, int kind)
{
    if (buffer == nullptr || size == 0)
        return;
    Locked locked;
    unsigned lo = 0;
    unsigned hi = s_registeredCount;
    while (lo < hi) {
        unsigned mid = (lo + hi) / 2;
        if (s_registered[mid].native < (const unsigned char*)buffer)
            lo = mid + 1;
        else
            hi = mid;
    }
    Grow((void**)&s_registered, &s_registeredCapacity, s_registeredCount, sizeof(Registered));
    memmove(s_registered + lo + 1, s_registered + lo, (s_registeredCount - lo) * sizeof(Registered));
    Registered& r = s_registered[lo];
    r.native = (const unsigned char*)buffer;
    r.size = size;
    r.kind = kind;
    r.mapIndex = -1;
    s_registeredCount++;
}

unsigned MapRegistered(unsigned at);

unsigned Rebase(const Registered& r, unsigned linear, unsigned value)
{
    unsigned offset = value - (unsigned)r.native;
    if (value < (unsigned)r.native || offset > r.size)
        FatalAddress("points outside its load data buffer", value);
    return linear + offset;
}

int* Slot(unsigned char* copy, const Registered& r, unsigned nativeValue)
{
    unsigned offset = nativeValue - (unsigned)r.native;
    if (nativeValue < (unsigned)r.native || offset + 4 > r.size)
        FatalAddress("points outside its load data buffer", nativeValue);
    return (int*)(copy + offset);
}

void RelocateGaf(unsigned char* copy, const Registered& r, unsigned linear)
{
    const int* base = (const int*)r.native;
    int blocks = (short)base[1];
    for (int i = 0; i < blocks; i++) {
        unsigned blockAddress = (unsigned)base[3 + i];
        ((int*)copy)[3 + i] = (int)Rebase(r, linear, blockAddress);
        const unsigned char* block = r.native + (blockAddress - (unsigned)r.native);
        unsigned count = *(const unsigned short*)block;
        for (unsigned j = 0; j < count; j++) {
            unsigned entryAddress = *(const unsigned*)(block + 40 + j * 8);
            *Slot(copy, r, blockAddress + 40 + j * 8) = (int)Rebase(r, linear, entryAddress);
            const unsigned char* frame = r.native + (entryAddress - (unsigned)r.native);
            unsigned pixels = *(const unsigned*)(frame + 16);
            *Slot(copy, r, entryAddress + 16) = (int)Rebase(r, linear, pixels);
            unsigned layers = frame[0xa];
            for (unsigned k = 0; k < layers; k++) {
                unsigned subAddress = ((const unsigned*)(r.native + (pixels - (unsigned)r.native)))[k];
                *Slot(copy, r, pixels + k * 4) = (int)Rebase(r, linear, subAddress);
                const unsigned char* sub = r.native + (subAddress - (unsigned)r.native);
                *Slot(copy, r, subAddress + 16) = (int)Rebase(r, linear, *(const unsigned*)(sub + 16));
            }
        }
    }
}

unsigned MapPointer(unsigned value)
{
    unsigned at = FindRegistered((const void*)value);
    if (at == (unsigned)-1)
        FatalAddress("is not load data", value);
    return MapRegistered(at) + (value - (unsigned)s_registered[at].native);
}

void NoteFace(const Registered& r, unsigned offset)
{
    Grow((void**)&s_faces, &s_faceCapacity, s_faceCount, sizeof(FaceSlot));
    s_faces[s_faceCount].mapIndex = r.mapIndex;
    s_faces[s_faceCount].offset = offset;
    s_faceCount++;
}

void RelocateModelNode(unsigned char* copy, const Registered& r, unsigned linear, const Object3do* node)
{
    for (; node != nullptr; node = node->sibling) {
        unsigned at = (unsigned)((const unsigned char*)node - r.native);
        if (at > r.size || r.size - at < sizeof(Object3do))
            FatalAddress("is a model node outside its buffer", at);
        const unsigned offsets[6] = { offsetof(Object3do, name), offsetof(Object3do, active), offsetof(Object3do, vertices),
                                      offsetof(Object3do, faces), offsetof(Object3do, sibling), offsetof(Object3do, child) };
        for (int k = 0; k < 6; k++) {
            unsigned value = *(const unsigned*)(r.native + at + offsets[k]);
            if (value != 0)
                *(unsigned*)(copy + at + offsets[k]) = Rebase(r, linear, value);
        }
        unsigned faces = (unsigned)((const unsigned char*)node->faces - r.native);
        if (node->faceCount < 0 || faces > r.size || (unsigned)node->faceCount > (r.size - faces) / sizeof(PieceFrame))
            FatalAddress("is a model whose faces overrun its buffer", at);
        for (int i = 0; i < node->faceCount; i++) {
            const unsigned char* face = r.native + faces + i * sizeof(PieceFrame);
            unsigned char* moved = copy + faces + i * sizeof(PieceFrame);
            unsigned flags = *(const unsigned*)(face + offsetof(PieceFrame, flags));
            unsigned always0 = *(const unsigned*)(face + offsetof(PieceFrame, always0));
            unsigned picture = *(const unsigned*)(face + offsetof(PieceFrame, ptr_10));
            unsigned sequence = *(const unsigned*)(face + offsetof(PieceFrame, color));
            if (always0 != 0)
                *(unsigned*)(moved + offsetof(PieceFrame, always0)) = Rebase(r, linear, always0);
            *(unsigned*)(moved + offsetof(PieceFrame, indices)) = Rebase(r, linear, *(const unsigned*)(face + offsetof(PieceFrame, indices)));
            if ((flags & 2) == 0 && picture != 0)
                *(unsigned*)(moved + offsetof(PieceFrame, ptr_10)) = MapPointer(picture);
            else if ((flags & 2) != 0 && sequence != 0)
                *(unsigned*)(moved + offsetof(PieceFrame, color)) = MapPointer(sequence);
            if ((flags & 2) != 0)
                NoteFace(r, faces + i * sizeof(PieceFrame));
        }
        if (node->child != nullptr)
            RelocateModelNode(copy, r, linear, node->child);
    }
}

void RelocateCobPointers(unsigned char* copy, const Registered& r, unsigned linear, unsigned array, unsigned count, unsigned stride, unsigned at)
{
    for (unsigned i = 0; i < count; i++) {
        unsigned slot = array + i * stride + at;
        *Slot(copy, r, slot) = (int)Rebase(r, linear, *(const unsigned*)(r.native + (slot - (unsigned)r.native)));
    }
}

void RelocateCob(unsigned char* copy, const Registered& r, unsigned linear)
{
    if (r.size < 0x2c)
        FatalAddress("is a script smaller than its header", (unsigned)r.native);
    const unsigned* header = (const unsigned*)r.native;
    for (int word = 6; word <= 10; word++)
        *(unsigned*)(copy + word * 4) = Rebase(r, linear, header[word]);
    RelocateCobPointers(copy, r, linear, header[7], header[1], 4, 0);
    RelocateCobPointers(copy, r, linear, header[8], header[2], 4, 0);
    RelocateCobPointers(copy, r, linear, header[10], header[5], 8, 4);
}

void RelocateTable(unsigned char* copy, const Registered& r)
{
    unsigned count = *(const unsigned short*)r.native;
    if (0x28 + count * 8 > r.size)
        FatalAddress("is a frame table that overruns its buffer", (unsigned)r.native);
    for (unsigned j = 0; j < count; j++) {
        unsigned image = *(const unsigned*)(r.native + 0x28 + j * 8);
        unsigned at = FindRegistered((const void*)image);
        if (at == (unsigned)-1)
            FatalAddress("is not load data", image);
        *(unsigned*)(copy + 0x28 + j * 8) = MapRegistered(at);
    }
}

unsigned MapRegistered(unsigned at)
{
    Registered& r = s_registered[at];
    if (r.mapIndex >= 0)
        return s_mapped[r.mapIndex].linear;
    unsigned size = (r.size + 7) & ~7u;
    if (size > s_size || s_bump > s_size - size)
        Fatal("load_data: the region is full");
    unsigned linear = s_base + s_bump;
    unsigned char* copy = s_region + s_bump;
    s_bump += size;
    memcpy(copy, r.native, r.size);
    memset(copy + r.size, 0, size - r.size);
    Grow((void**)&s_mapped, &s_mappedCapacity, s_mappedCount, sizeof(Mapped));
    Mapped& m = s_mapped[s_mappedCount];
    m.native = r.native;
    m.size = r.size;
    m.linear = linear;
    m.live = 1;
    unsigned index = s_mappedCount++;
    r.mapIndex = (int)index;
    Registered copyOfRegistered = r;
    if (r.kind == KIND_GAF)
        RelocateGaf(copy, copyOfRegistered, linear);
    else if (r.kind == KIND_TABLE)
        RelocateTable(copy, copyOfRegistered);
    else if (r.kind == KIND_MODEL)
        RelocateModelNode(copy, copyOfRegistered, linear, (const Object3do*)r.native);
    else if (r.kind == KIND_COB)
        RelocateCob(copy, copyOfRegistered, linear);
    else if (r.kind == KIND_FRAME && r.size >= sizeof(GafFrame)) {
        unsigned pixels = *(const unsigned*)(r.native + 16);
        if (pixels >= (unsigned)r.native && pixels - (unsigned)r.native < r.size)
            *(unsigned*)(copy + 16) = linear + (pixels - (unsigned)r.native);
    }
    s_mapped[index].hash = HashBytes(copy, size);
    return linear;
}

}

void __cdecl LoadDataAttach(unsigned char* native, unsigned base, unsigned size, void (__stdcall* fatal)(const char* text))
{
    s_region = native;
    s_base = base;
    s_size = size;
    s_fatal = fatal;
    s_passOwn = native != nullptr;
    s_mirror = 0;
    s_mirrored = 0;
    s_bindModel = nullptr;
    s_boundCount = 0;
    s_bump = 0;
    s_mark = 0;
    s_marked = 0;
    s_classWordsSize = 0;
    s_allocationCount = 0;
    s_allocationsSealed = 0;
    s_loadDepth = 0;
    s_bracketClosed = 0;
}

void __cdecl LoadDataWriteClassWords(const unsigned* words, unsigned count)
{
    Locked locked;
    unsigned size = (count * 4 + 7) & ~7u;
    if (s_region == nullptr || s_mappedCount > 0 || s_allocationCount > 0 || s_classWordsSize > 0)
        Fatal("load_data: the class words come first in the region");
    if (count > s_size / 4 || size > s_size)
        Fatal("load_data: the region is full");
    memcpy(s_region, words, count * 4);
    memset(s_region + count * 4, 0, size - count * 4);
    s_classWordsSize = size;
    s_classWordsHash = HashBytes(s_region, size);
    s_bump = size;
}

void __cdecl LoadDataRegister(const void* buffer, unsigned size)
{
    Register(buffer, size, KIND_GAF);
}

void __cdecl LoadDataRegisterTable(const void* table, unsigned size)
{
    Register(table, size, KIND_TABLE);
}

void __cdecl LoadDataRegisterFrame(const void* frame, unsigned size)
{
    Register(frame, size, KIND_FRAME);
}

void __cdecl LoadDataRegisterModel(const void* model, unsigned size)
{
    Register(model, size, KIND_MODEL);
}

void __cdecl LoadDataRegisterCob(const void* script, unsigned size)
{
    Register(script, size, KIND_COB);
}

void __cdecl LoadDataRegisterBytes(const void* bytes, unsigned size)
{
    Register(bytes, size, KIND_BYTES);
}

void __cdecl LoadDataUnregister(const void* buffer)
{
    Locked locked;
    unsigned at = FindRegistered(buffer);
    if (at == (unsigned)-1 || s_registered[at].native != (const unsigned char*)buffer)
        return;
    int mapIndex = s_registered[at].mapIndex;
    if (mapIndex >= 0) {
        unsigned kept = 0;
        for (unsigned i = 0; i < s_faceCount; i++)
            if (s_faces[i].mapIndex != mapIndex)
                s_faces[kept++] = s_faces[i];
        s_faceCount = kept;
        s_mapped[mapIndex].live = 0;
        while (s_mappedCount > 0 && !s_mapped[s_mappedCount - 1].live) {
            s_mappedCount--;
            const Mapped& gone = s_mapped[s_mappedCount];
            unsigned start = gone.linear - s_base;
            if (start + ((gone.size + 7) & ~7u) == s_bump)
                s_bump = s_marked && start < s_mark ? s_mark : start;
        }
    }
    memmove(s_registered + at, s_registered + at + 1, (s_registeredCount - at - 1) * sizeof(Registered));
    s_registeredCount--;
    if (s_mirrored > s_bump)
        s_mirrored = s_bump;
}

unsigned __cdecl LoadDataCopyText(const char* text)
{
    if (text == nullptr)
        return 0;
    unsigned size = (unsigned)strlen(text) + 1;
    char* copy = (char*)malloc(size);
    if (copy == nullptr)
        abort();
    memcpy(copy, text, size);
    LoadDataRegisterBytes(copy, size);
    return LoadAddress(copy);
}

void __cdecl LoadDataFreeText(unsigned address)
{
    if (address == 0)
        return;
    void* copy = LoadNative(address);
    LoadDataUnregister(copy);
    free(copy);
}

void __cdecl LoadDataStepFaces(void)
{
    if (s_region == nullptr || s_faceCount == 0)
        return;
    Locked locked;
    bool changed = false;
    for (unsigned i = 0; i < s_faceCount; i++) {
        Mapped& m = s_mapped[s_faces[i].mapIndex];
        const unsigned char* face = m.native + s_faces[i].offset;
        unsigned char* moved = s_region + (m.linear - s_base) + s_faces[i].offset;
        unsigned picture = *(const unsigned*)(face + offsetof(PieceFrame, ptr_10));
        if (*(unsigned*)(moved + offsetof(PieceFrame, ptr_10)) != picture) {
            *(unsigned*)(moved + offsetof(PieceFrame, ptr_10)) = picture;
            changed = true;
        }
        if (*(const unsigned*)(face + offsetof(PieceFrame, color)) == 0 && *(unsigned*)(moved + offsetof(PieceFrame, color)) != 0) {
            *(unsigned*)(moved + offsetof(PieceFrame, color)) = 0;
            changed = true;
        }
        bool last = i + 1 == s_faceCount || s_faces[i + 1].mapIndex != s_faces[i].mapIndex;
        if (changed && last) {
            m.hash = HashBytes(s_region + (m.linear - s_base), (m.size + 7) & ~7u);
            changed = false;
        }
    }
}

void __cdecl LoadDataStoreByte(unsigned char* native, unsigned char value)
{
    *native = value;
    if (s_region == nullptr)
        return;
    Locked locked;
    unsigned at = FindRegistered(native);
    if (at == (unsigned)-1 || s_registered[at].mapIndex < 0)
        return;
    Mapped& m = s_mapped[s_registered[at].mapIndex];
    unsigned char* copy = s_region + (m.linear - s_base);
    copy[native - m.native] = value;
    m.hash = HashBytes(copy, (m.size + 7) & ~7u);
}

int __cdecl LoadDataAttached(void)
{
    return s_region != nullptr;
}

unsigned __cdecl LoadAddress(const void* native)
{
    if (s_region == nullptr)
        return (unsigned)native;
    if (native == nullptr)
        return 0;
    Locked locked;
    unsigned at = FindRegistered(native);
    if (at == (unsigned)-1) {
        unsigned own = LoadAddressIfOwn(native);
        if (own != 0)
            return own;
        FatalAddress("is not load data", (unsigned)native);
    }
    unsigned linear = MapRegistered(at);
    return linear + (unsigned)((const unsigned char*)native - s_registered[at].native);
}

unsigned __cdecl LoadAddressIfLoadData(const void* native)
{
    if (s_region == nullptr || native == nullptr)
        return (unsigned)native;
    Locked locked;
    if (FindRegistered(native) == (unsigned)-1)
        return (unsigned)native;
    return LoadAddress(native);
}

namespace {

const Mapped* FindMapped(unsigned address)
{
    if (address < s_base || address - s_base >= s_size)
        return nullptr;
    unsigned lo = 0;
    unsigned hi = s_mappedCount;
    while (lo < hi) {
        unsigned mid = (lo + hi) / 2;
        if (s_mapped[mid].linear <= address)
            lo = mid + 1;
        else
            hi = mid;
    }
    if (lo > 0) {
        const Mapped& m = s_mapped[lo - 1];
        if (m.live && address - m.linear < m.size)
            return &m;
    }
    return nullptr;
}

}

namespace {

const Allocation* FindAllocation(unsigned address)
{
    if (s_region == nullptr || address < s_base || address - s_base >= s_size)
        return nullptr;
    unsigned offset = address - s_base;
    for (unsigned i = s_allocationCount; i > 0; i--) {
        const Allocation& a = s_allocations[i - 1];
        if (offset >= a.offset)
            return offset - a.offset < a.size ? &a : nullptr;
    }
    return nullptr;
}

void SyncMirror()
{
    if (!s_mirror || s_mirrored >= s_bump)
        return;
    memcpy((void*)(size_t)(s_base + s_mirrored), s_region + s_mirrored, s_bump - s_mirrored);
    s_mirrored = s_bump;
}

}

void* __cdecl LoadNative(unsigned address)
{
    if (s_region == nullptr || address == 0)
        return (void*)address;
    Locked locked;
    const Mapped* m = FindMapped(address);
    if (m == nullptr && s_mirror && FindAllocation(address) != nullptr) {
        SyncMirror();
        return (void*)(size_t)address;
    }
    if (m == nullptr)
        FatalAddress("is not a load address", address);
    return (void*)(m->native + (address - m->linear));
}

void* __cdecl LoadNativeOrOwn(unsigned address)
{
    if (s_passOwn) {
        void* own = LoadNativeIfRegion(address);
        if (own != nullptr) {
            Locked locked;
            SyncMirror();
            return s_mirror ? (void*)(size_t)address : own;
        }
    }
    return LoadNative(address);
}

int __cdecl LoadDataIsOwn(unsigned address)
{
    return LoadNativeIfRegion(address) != nullptr;
}

unsigned __cdecl LoadAddressIfOwn(const void* native)
{
    if (s_mirror && (unsigned)(size_t)native >= s_base && (unsigned)(size_t)native - s_base < s_size)
        return LoadNativeIfRegion((unsigned)(size_t)native) != nullptr ? (unsigned)(size_t)native : 0;
    if (s_region == nullptr || (const unsigned char*)native < s_region || (const unsigned char*)native - s_region >= (int)s_size)
        return 0;
    unsigned address = s_base + (unsigned)((const unsigned char*)native - s_region);
    return LoadNativeIfRegion(address) != nullptr ? address : 0;
}

unsigned __cdecl LoadOwnBytes(const void* native)
{
    unsigned address = LoadAddressIfOwn(native);
    if (address == 0)
        return 0;
    Locked locked;
    unsigned offset = address - s_base;
    for (unsigned i = s_allocationCount; i > 0; i--) {
        const Allocation& a = s_allocations[i - 1];
        if (offset >= a.offset)
            return a.size - (offset - a.offset);
    }
    return 0;
}

void* __cdecl LoadNativeIfLoadData(unsigned address)
{
    if (s_region == nullptr || address == 0)
        return (void*)address;
    Locked locked;
    const Mapped* m = FindMapped(address);
    return m == nullptr ? (void*)address : (void*)(m->native + (address - m->linear));
}

void* __cdecl LoadNativeIfRegion(unsigned address)
{
    if (s_region == nullptr || address < s_base || address - s_base >= s_size)
        return nullptr;
    Locked locked;
    unsigned offset = address - s_base;
    for (unsigned i = s_allocationCount; i > 0; i--) {
        const Allocation& a = s_allocations[i - 1];
        if (offset >= a.offset)
            return offset - a.offset < a.size ? s_region + offset : nullptr;
    }
    return nullptr;
}

void __cdecl LoadDataMirror(void (__cdecl* bind)(void* model))
{
    Locked locked;
    s_mirror = s_region != nullptr;
    s_mirrored = 0;
    s_bindModel = bind;
    s_boundCount = 0;
}

void* __cdecl LoadNativeModel(unsigned address)
{
    if (!s_mirror)
        return LoadNativeOrOwn(address);
    Locked locked;
    const Allocation* a = FindAllocation(address);
    if (a == nullptr)
        return LoadNative(address);
    SyncMirror();
    unsigned bound = 0;
    while (bound < s_boundCount && s_bound[bound] != a->offset)
        bound++;
    if (bound == s_boundCount) {
        Grow((void**)&s_bound, &s_boundCapacity, s_boundCount, sizeof(unsigned));
        s_bound[s_boundCount++] = a->offset;
        if (s_bindModel != nullptr)
            s_bindModel((void*)(size_t)(s_base + a->offset));
    }
    return (void*)(size_t)address;
}

unsigned __cdecl LoadDataAllocationCount(void)
{
    Locked locked;
    return s_allocationCount;
}

int __cdecl LoadDataAllocationAt(unsigned index, unsigned* address, unsigned* size)
{
    Locked locked;
    if (index >= s_allocationCount)
        return 0;
    *address = s_base + s_allocations[index].offset;
    *size = s_allocations[index].size;
    return 1;
}

void __cdecl LoadDataCheck(unsigned tick)
{
    if (s_region == nullptr)
        return;
    Locked locked;
    bool changed = s_classWordsSize > 0 && HashBytes(s_region, s_classWordsSize) != s_classWordsHash;
    for (unsigned i = 0; i < s_mappedCount && !changed; i++) {
        const Mapped& m = s_mapped[i];
        if (m.live && HashBytes(s_region + (m.linear - s_base), (m.size + 7) & ~7u) != m.hash)
            changed = true;
    }
    for (unsigned i = 0; i < s_allocationsSealed && !changed; i++) {
        const Allocation& a = s_allocations[i];
        if (HashBytes(s_region + a.offset, a.size) != a.hash)
            changed = true;
    }
    if (changed) {
        char text[100];
        sprintf(text, "load_data: the load data changed at tick %u", tick);
        Fatal(text);
    }
}

int __cdecl LoadDataTakeBracketClosed(void)
{
    Locked locked;
    int closed = s_bracketClosed;
    s_bracketClosed = 0;
    return closed;
}

void __cdecl LoadDataBegin(void)
{
    Locked locked;
    s_loadDepth++;
}

void __cdecl LoadDataMark(void)
{
    Locked locked;
    if (s_region == nullptr || s_loadDepth != 0)
        return;
    s_mark = s_bump;
    s_marked = 1;
}

namespace {

void ResetToMark()
{
    if (s_mirrored > s_mark)
        s_mirrored = s_mark;
    unsigned bound = 0;
    for (unsigned i = 0; i < s_boundCount; i++)
        if (s_bound[i] < s_mark)
            s_bound[bound++] = s_bound[i];
    s_boundCount = bound;
    unsigned allocations = 0;
    while (allocations < s_allocationCount && s_allocations[allocations].offset < s_mark)
        allocations++;
    s_allocationCount = allocations;
    if (s_allocationsSealed > allocations)
        s_allocationsSealed = allocations;
    unsigned mapped = 0;
    while (mapped < s_mappedCount && s_mapped[mapped].linear - s_base < s_mark)
        mapped++;
    for (unsigned i = 0; i < s_registeredCount; i++)
        if (s_registered[i].mapIndex >= (int)mapped)
            s_registered[i].mapIndex = -1;
    s_mappedCount = mapped;
    unsigned faces = 0;
    for (unsigned i = 0; i < s_faceCount; i++)
        if (s_faces[i].mapIndex < (int)mapped)
            s_faces[faces++] = s_faces[i];
    s_faceCount = faces;
    s_bump = s_mark;
}

}

void __cdecl LoadDataBeginMatch(void)
{
    Locked locked;
    if (s_region != nullptr && s_marked && s_loadDepth == 0)
        ResetToMark();
    s_loadDepth++;
}

void __cdecl LoadDataEnd(void)
{
    Locked locked;
    if (s_loadDepth == 0)
        return;
    s_loadDepth--;
    if (s_loadDepth == 0)
        s_bracketClosed = 1;
    if (s_loadDepth > 0 || s_region == nullptr)
        return;
    for (unsigned i = 0; i < s_allocationCount; i++)
        s_allocations[i].hash = HashBytes(s_region + s_allocations[i].offset, s_allocations[i].size);
    s_allocationsSealed = s_allocationCount;
}

unsigned __cdecl LoadDataAlloc(unsigned size)
{
    Locked locked;
    if (s_region == nullptr || s_loadDepth == 0)
        Fatal("load_data: LoadAlloc outside a load");
    unsigned long long rounded = ((unsigned long long)size + 7) & ~7ull;
    if (rounded == 0)
        rounded = 8;
    if (rounded > s_size || s_bump > s_size - rounded)
        Fatal("load_data: the region is full");
    Grow((void**)&s_allocations, &s_allocationCapacity, s_allocationCount, sizeof(Allocation));
    Allocation& a = s_allocations[s_allocationCount++];
    a.offset = s_bump;
    a.size = (unsigned)rounded;
    a.hash = 0;
    memset(s_region + s_bump, 0, (size_t)rounded);
    s_bump += (unsigned)rounded;
    return s_base + a.offset;
}
