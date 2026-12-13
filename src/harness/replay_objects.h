#ifndef HARNESS_REPLAY_OBJECTS_H
#define HARNESS_REPLAY_OBJECTS_H

#include <vector>

#include "../state/block.h"
#include "replay_text.h"
#include "replay_types.h"

inline void* ReplayRefPtr(unsigned offset)
{
    return offset == 0 ? nullptr : (char*)SimBlockBase() + offset;
}

inline unsigned ReplayRefOffset(const void* p)
{
    return p == nullptr ? 0u : (unsigned)((const char*)p - (const char*)SimBlockBase());
}

#ifdef BT_REPLAY_FIXTURES
enum { REPLAY_OBJECT_KINDS = 384 };
#else
enum { REPLAY_OBJECT_KINDS = 320 };
#endif

enum { REPLAY_MAX_OBJECTS = 8192, REPLAY_MAX_ROOTS = 16, REPLAY_REACH_HASH = 16384, REPLAY_HANDLE_CALLBACK = 3, REPLAY_KEY_BYTES = 512 };

ReplayOrdinals& ReplayHandles();

struct PieceFrame;

struct ReplayLoadBind {
    unsigned offset;
    unsigned flags;
    char src[40];
    unsigned fillColor;
    char tex[40];
    unsigned texKind;
};

struct ReplayCacheBlock {
    unsigned offset;
    unsigned size;
    int owner;
    bool live;
};

struct ReplayCacheStart {
    ReplayCacheStart() : taken(false), cap(0), cur(0) {}
    bool taken;
    unsigned cap;
    unsigned cur;
    std::vector<ReplayCacheBlock> blocks;
};

struct ReplayLoadUse {
    unsigned short load;
    unsigned short kind;
    unsigned index;
    char name[260];
    std::vector<unsigned char> bytes;
    std::vector<ReplayLoadBind> binds;
};

class ReplayObjectTable {
public:
    ReplayObjectTable() { Reset(); }
    ~ReplayObjectTable() { ClearLoadUses(); }
    void Reset();
    void ClearLoadUses();
    std::vector<ReplayLoadUse*>& LoadUses() { return loadUses; }
    const std::vector<ReplayLoadUse*>& LoadUses() const { return loadUses; }
    unsigned Find(unsigned kind, const void* p) const;
    bool NameOf(const void* p, unsigned* kind, unsigned* ordinal) const;
    void ForgetRange(const void* p, unsigned size);
    void DropUnprinted(const unsigned* before, const char* text);
    void Counts(unsigned* out) const;
    unsigned Name(unsigned kind, const void* p);
    void* Pointer(unsigned kind, unsigned ordinal) const;
    void Bind(unsigned kind, unsigned ordinal, void* p);
    void Forget(const void* p);
    void Unbind(unsigned kind, const void* p);
    void Rename(unsigned oldKind, unsigned oldOrdinal, unsigned newKind, unsigned newOrdinal);
    void NoteClassChange(unsigned oldKind, unsigned oldOrdinal, unsigned newKind, unsigned newOrdinal);
    bool tracksClassChanges = false;
    bool newObject = false;
    std::vector<unsigned> classChanges;
    unsigned Count(unsigned kind) const { return count[kind]; }

private:
    ReplayObjectTable(const ReplayObjectTable&);
    ReplayObjectTable& operator=(const ReplayObjectTable&);
    enum { KINDS = REPLAY_OBJECT_KINDS, HASH = 16384 };
    void Rebuild(unsigned kind);
    std::vector<ReplayLoadUse*> loadUses;
    unsigned count[KINDS];
    unsigned empty[KINDS];
    void* objects[KINDS][REPLAY_MAX_OBJECTS];
    short slots[KINDS][HASH];
};

struct ReplayReach {
    unsigned count;
    unsigned deltaCount;
    unsigned short deltaKind[8];
    unsigned short kind[REPLAY_MAX_OBJECTS];
    void* object[REPLAY_MAX_OBJECTS];
    const unsigned short* limit[REPLAY_MAX_OBJECTS];
    unsigned short limitCount[REPLAY_MAX_OBJECTS];
    short slots[REPLAY_REACH_HASH];
};

typedef void* (*ReplayAllocFn)(unsigned size);
typedef bool (*ReplayWalkSkipFn)(const void* object);
typedef void* (*ReplayBindCallbackFn)(unsigned callback, unsigned ordinal, ReplayAllocFn alloc);

ReplayBindCallbackFn& ReplayBindCallbackHook();

unsigned ReplayLengthOf(const ReplayLength& length, const void* object);
ReplayObjectField ReplayFieldView(const ReplayField& f);
void ReplayEmitField(ReplayText& out, ReplayKnown& known, ReplayObjectTable& table, char tag, const char* key, const ReplayObjectField& f, const void* object, ReplayText& scratch);
typedef bool (*ReplayFreshBlockFn)(const void* object);
ReplayFreshBlockFn& ReplayFreshBlockHook();
bool ReplayFieldBytesZero(const ReplayObjectField& f, const void* object);
bool ReplayApplyArray(const ReplayObjectField& f, void* object, const char* key, const char* value, ReplayKnown& known, bool memory, ReplayAllocFn alloc);
bool ReplayBlobKey(const ReplayObjectField& f, const void* object, const ReplayObjectTable& table, ReplayText& out);
bool ReplayApplyBlob(const ReplayObjectField& f, void* object, const char* key, const char* value, ReplayKnown& known, bool memory, ReplayObjectTable& table, ReplayAllocFn alloc);
typedef void (*ReplayReportFn)(const char* key, const char* recorded, const char* replayed);
typedef void (*ReplayHashFn)(const char* text);
bool ReplayApplyVector(const ReplayObjectField& f, void* object, const char* key, const char* value, ReplayKnown& known, bool memory, ReplayObjectTable& table, ReplayAllocFn alloc);
bool ReplayApplyVectorElement(const ReplayObjectField& f, void* object, unsigned index, const char* sub, const char* fullKey, const char* value, ReplayKnown& known, bool memory, ReplayObjectTable& table, ReplayAllocFn alloc);
void ReplayCompareVector(const ReplayObjectField& f, const void* object, const char* key, const ReplayKnown& known, ReplayObjectTable& table, ReplayReportFn report, ReplayHashFn hash);
bool ReplayApplyVectorString(const ReplayObjectField& f, void* object, unsigned index, const char* fullKey, const char* value, ReplayKnown& known, bool memory, ReplayAllocFn alloc);
bool ReplayApplyCStrings(const ReplayObjectField& f, void* object, const char* key, const char* value, ReplayKnown& known, bool memory, ReplayAllocFn alloc);
bool ReplayApplyCStringsElement(const ReplayObjectField& f, void* object, const char* key, unsigned index, const char* fullKey, const char* value, ReplayKnown& known, bool memory, ReplayAllocFn alloc);
void ReplayCompareCStrings(const ReplayObjectField& f, const void* object, const char* key, const ReplayKnown& known, ReplayReportFn report, ReplayHashFn hash);
bool ReplayParseElementKey(const char* key, char* prefix, unsigned size, unsigned* index, const char** sub);
bool ReplayParseRefsKey(const char* key, char* prefix, unsigned size, unsigned* index);
bool ReplayRestoreRefsElement(const ReplayObjectField& f, void* object, unsigned index, const char* value, ReplayObjectTable& table, ReplayAllocFn alloc);
void ReplayCompareRefs(const ReplayObjectField& f, const void* object, const char* key, const ReplayKnown& known, ReplayObjectTable& table, ReplayReportFn report, ReplayHashFn hash);
void ReplayArrayDiff(const char* recorded, const char* replayed, ReplayText& out);
bool ReplayIsArrayText(const char* text);
void ReplayAddStruct(ReplayText& t, const char* tag, const char* name, unsigned kind, const void* p, ReplayObjectTable& table);
unsigned ReplayEventObject(unsigned table, int kind);
unsigned ReplayEffectObject(unsigned table, int kind);
void ReplayAddEvent(ReplayText& t, const char* name, unsigned table, const void* p, unsigned size, ReplayObjectTable& objects);
void ReplayAddStructs(ReplayText& t, const char* tag, const char* name, unsigned kind, const void* p, int count, ReplayObjectTable& table);
void ReplayAddValue(ReplayText& t, unsigned kind, const void* p, ReplayObjectTable& table);
void ReplayAddValueOrNull(ReplayText& t, unsigned kind, const void* p, ReplayObjectTable& table);
void ReplayAddValueSized(ReplayText& t, unsigned kind, const void* p, unsigned size, ReplayObjectTable& table);
bool ReplayParseValue(unsigned kind, const char* text, void* p, ReplayObjectTable& table, ReplayAllocFn alloc);
void ReplayAddEffect(ReplayText& t, unsigned table, const void* p, unsigned size, ReplayObjectTable& objects);
unsigned ReplaySubsystemEvents(const char* subsystem);
void ReplayAddValueList(ReplayText& t, unsigned kind, const void* p, unsigned count, ReplayObjectTable& table);
bool ReplayNextListValue(const char** cursor, char* piece, unsigned size);
void ReplayAddInOut(ReplayText& t, unsigned kind, const void* p, ReplayObjectTable& table);

class ReplayCallbackScope {
public:
    ReplayCallbackScope();
    ~ReplayCallbackScope();
    void Start(unsigned callback, void* object, unsigned ordinal, ReplayObjectTable& table, const void* thunkVtable, unsigned indent = 4);
    void Stop();
    const ReplayText& Lines() const { return lines; }
    const void* Object() const { return object; }

private:
    ReplayCallbackScope(const ReplayCallbackScope&);
    ReplayCallbackScope& operator=(const ReplayCallbackScope&);
    friend class ReplayCallbackCall;
    bool active;
    unsigned callback;
    void* object;
    const void* original;
    unsigned ordinal;
    unsigned indent;
    ReplayObjectTable* table;
    ReplayText lines;
};

class ReplayCallbackCall {
public:
    ReplayCallbackCall(const void* object, unsigned method);
    ~ReplayCallbackCall();
    bool Active() const { return scope != nullptr; }
    void Space() { text.AddChar(' '); }
    ReplayText& Text() { return text; }
    ReplayObjectTable& Table() { return *scope->table; }
    const void* Original(unsigned slot) const;

private:
    ReplayCallbackCall(const ReplayCallbackCall&);
    ReplayCallbackCall& operator=(const ReplayCallbackCall&);
    ReplayCallbackScope* scope;
    ReplayText text;
};

enum { REPLAY_MAX_SNAPSHOTS = 64, REPLAY_SNAPSHOT_LINE_BYTES = 512 };

class ReplaySnapshots {
public:
    constexpr ReplaySnapshots() : count(0), data(), bytes() {}
    void Reset() { count = 0; }
    unsigned Add(const void* data, unsigned bytes);
    unsigned Count() const { return count; }
    const void* Data(unsigned i) const { return data[i]; }
    unsigned Bytes(unsigned i) const { return bytes[i]; }
    void Emit(ReplayText& out) const;

private:
    unsigned count;
    const void* data[REPLAY_MAX_SNAPSHOTS];
    unsigned bytes[REPLAY_MAX_SNAPSHOTS];
};

unsigned ReplayFirstSnapshotDifference(const char* hex, const void* data, unsigned bytes);
unsigned ReplayCallbackDepth();
const void* ReplayVptrOf(const void* object);
const void* ReplayVtable(unsigned kind);
struct ReplayExtraVtable {
    unsigned offset;
    const void* vtable;
};
unsigned ReplayExtraVtables(unsigned kind, ReplayExtraVtable* out);
unsigned ReplayClassWords(unsigned* out, unsigned capacity);
void ReplayStoreVtables(unsigned kind, void* object);
const char* ReplayVtableName(unsigned kind);
void ReplayFail(const char* message);
const char* ReplayFailure();
void ReplayClearFailure();
unsigned ReplayConcreteKind(unsigned kind, const void* p);
bool ReplayKindFits(unsigned declared, unsigned actual);
bool ReplayIsEmbedded(unsigned kind, const void* p, const ReplayObjectTable& table);
bool ReplayFieldLive(const ReplayObjectField& f, const void* object);
bool ReplayFieldIsCondition(const ReplayObjectField& f);
void ReplayAddWeapon(ReplayText& t, const void* p);
void* ReplayParseWeapon(const char* value);
void* ReplayWeaponAt(int index);
bool ReplayLoadSideKind(unsigned kind);
bool ReplayLoadSideText(unsigned kind);
void ReplayForgetLoadTexts();
void ReplayAddObjectName(ReplayText& t, ReplayObjectTable& table, unsigned kind, const void* p, bool assign);
void ReplayLoadNote(unsigned load, const char* name, const void* data, unsigned size);
void ReplayLoadAdopt(unsigned load, unsigned kind, unsigned index, const void* base, unsigned size);
void ReplayLoadsReset();
void ReplayCodeNumbers(bool on);
void ReplayLoadOwn(unsigned load, unsigned kind, unsigned index, unsigned root, const unsigned* ranges, unsigned count);
bool ReplayLoadOwned(unsigned load, const void* p);
void ReplayEachFace(const void* base, unsigned size, void (*visit)(PieceFrame* face, unsigned offset, void* context), void* context);
PieceFrame* ReplayFaceAt(const void* base, unsigned size, unsigned offset);
bool ReplayAddLoadName(ReplayText& t, ReplayObjectTable& table, unsigned load, const void* p, bool assign = true);
const void* ReplayParseLoad(unsigned load, const char* text, bool* found);
void ReplayAddLoadLines(const ReplayObjectTable& table, ReplayText& out);
const char* ReplayReadDebrisCache(ReplayCacheStart& start);
void ReplayCaptureDebrisCache(ReplayCacheStart& start);
void ReplayAddCacheChanges(const ReplayCacheStart& before, const ReplayCacheStart& after, ReplayText& out);
void ReplayAddCacheLines(const ReplayCacheStart& start, ReplayText& out);
bool ReplayFormatObjectField(const ReplayObjectField& f, const void* object, ReplayObjectTable& table, bool assign, ReplayText& out);
bool ReplayRestoreObjectField(const ReplayObjectField& f, void* object, const char* value, ReplayObjectTable& table, ReplayAllocFn alloc);
const ReplayObjectField* ReplayFindObjectField(unsigned kind, const char* name);
int ReplayFindObjectKind(const char* name, unsigned length);
void* ReplayResolveObject(const char* text, unsigned* kind, ReplayObjectTable& table, ReplayAllocFn alloc);
void ReplayEnsureAllOfTables(const unsigned short* kinds, unsigned count, ReplayAllocFn alloc);
void ReplayEnsureTablesOf(const unsigned short* kinds, unsigned count, ReplayAllocFn alloc);
void ReplayWalk(ReplayReach& reach, ReplayObjectTable& table, bool assign, const ReplaySlotSets& sets, const unsigned short* rootKinds, void* const* roots, unsigned rootCount,
                const unsigned short* rootLimit = nullptr, unsigned rootLimitCount = 0);
void ReplaySetWalkSkip(ReplayWalkSkipFn skip);
void* ReplayTableElement(unsigned kind, unsigned index);
void* ReplayTableSlot(unsigned kind, unsigned index);
unsigned ReplayEventGroup(unsigned object, const void* event, void** units, unsigned max, unsigned* past);
bool ReplayInReach(const ReplayReach& reach, unsigned at, unsigned fieldIndex);
unsigned ReplayDeltaCount(const ReplayReach& reach);
bool ReplayDeltaTable(const ReplayReach& reach, unsigned index, unsigned* kind, unsigned char** base, unsigned* count, unsigned* stride);
bool ReplayInDeltaTable(const ReplayReach& reach, unsigned kind, const void* object);
void ReplayCaptureObjects(ReplayText& out, ReplayKnown& known, ReplayObjectTable& table, const ReplayReach& reach, const unsigned short* set, unsigned count, char tag);
void ReplayObjectFieldKey(ReplayText& key, ReplayObjectTable& table, bool assign, unsigned kind, const void* object, const ReplayObjectField& f);
bool ReplayParseKey(const char* key, unsigned* kind, unsigned* ordinal, const char** field);

#endif
