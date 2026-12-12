#ifndef HARNESS_REPLAY_TYPES_H
#define HARNESS_REPLAY_TYPES_H

enum ReplayBase { RB_GAME, RB_SIM, RB_RNG, RB_REGION };
enum ReplayKind { RK_I32, RK_U32, RK_U16, RK_F32, RK_POINT16, RK_STRING, RK_WEAPON, RK_I16, RK_REF, RK_FLAGS, RK_U8, RK_F64, RK_BYTES, RK_EMBED, RK_UNITID, RK_ARRAY, RK_CODE, RK_VECTOR, RK_PTR, RK_REFS, RK_EMBEDS, RK_SELF, RK_SELFINDEX, RK_CBREF, RK_CBPTR, RK_CSTRING, RK_CSTRINGREF, RK_CSTRINGS, RK_BLOB, RK_LOAD };
enum ReplayVectorMode { RV_OBJECT, RV_SCALAR, RV_VALUE, RV_CSTRING, RV_CSTRINGREF };
enum { RT_ORDER = 0 };
#define REPLAY_MAX_SIZE(a, b) ((a) > (b) ? (a) : (b))

enum ReplayScope { RS_STATE, RS_INDEX, RS_VALUE };

struct ReplayFactor {
    unsigned offset;
    unsigned char size;
    unsigned char shift;
    unsigned add;
    unsigned char through;
    unsigned hop;
};

struct ReplayLength {
    ReplayFactor first;
    ReplayFactor second;
};

struct ReplayArraySpec {
    unsigned char elem;
    unsigned char ref;
    unsigned capacity;
    ReplayLength length;
    unsigned char raw;
    unsigned char strings;
};

struct ReplayVectorSpec {
    unsigned char mode;
    unsigned short kind;
    unsigned size;
};

struct ReplayTableSpec {
    unsigned char sim;
    unsigned char ref;
    unsigned offset;
    ReplayLength count;
    unsigned alloc;
    ReplayLength capacity;
    unsigned char capped;
    unsigned char module;
};

struct ReplaySelfSpec {
    unsigned offset;
    unsigned stride;
};

struct ReplayRegionView {
    unsigned size;
    unsigned data;
};

struct ReplayField {
    const char* name;
    unsigned offset;
    unsigned size;
    unsigned char base;
    unsigned char kind;
    unsigned short array;
    unsigned short target;
};

enum ReplayLoadHow { RLH_MEMBER, RLH_GAME };

struct ReplayLoadHolder {
    unsigned short load;
    unsigned short kind;
    unsigned char how;
    unsigned offset;
};

struct ReplayLoadKind {
    const char* name;
    unsigned firstHolder;
    unsigned holderCount;
};

struct ReplayElemSpec {
    unsigned count;
    unsigned stride;
    unsigned char live;
    ReplayLength used;
};

struct ReplayInsideSite {
    unsigned short kind;
    unsigned short container;
    unsigned offset;
    const char* member;
    unsigned stride;
    unsigned count;
    unsigned char ref;
    unsigned char module;
    ReplayLength room;
    unsigned char capped;
};

struct ReplayObjectKind {
    const char* name;
    unsigned size;
    unsigned char scope;
    unsigned char table;
    unsigned char insideFirst;
    unsigned char insideCount;
    unsigned char polyFirst;
    unsigned char polyCount;
    unsigned char delta;
    unsigned char vptrUnset;
};

#define REPLAY_EVENT_MAX 256
#define REPLAY_GROUP_MAX 1024

struct ReplayEventKind {
    int kind;
    unsigned short object;
};

struct ReplayEventTable {
    unsigned short header;
    unsigned first;
    unsigned count;
};

struct ReplayCallbackType {
    const char* name;
    const char* handle;
    unsigned methodCount;
    const char* const* methods;
};

struct ReplayAllocTag {
    const char* tag;
    unsigned short kind;
    unsigned size;
};

struct ReplayCodeTable {
    const char* name;
    const void* const* entries;
    unsigned count;
};

struct ReplayCondition {
    unsigned short field;
    unsigned short via;
    unsigned short kind;
    unsigned mask;
    int value;
};

struct ReplayObjectField {
    const char* name;
    unsigned offset;
    unsigned size;
    unsigned short object;
    unsigned char kind;
    unsigned short target;
    unsigned short rangeEnd;
    unsigned short rangeBegin;
    ReplayCondition when;
    unsigned short reachFirst;
    unsigned short reachCount;
    unsigned short array;
    unsigned groupFirst;
    unsigned short groupWord;
};

struct ReplayIdReach {
    unsigned short field;
    const unsigned short* reach;
    unsigned short reachCount;
};

struct ReplaySlotSets {
    const char* name;
    unsigned char subsystem;
    const unsigned char* reads;
    unsigned readCount;
    const unsigned char* writes;
    unsigned writeCount;
    const unsigned short* objReads;
    unsigned objReadCount;
    const unsigned short* objWrites;
    unsigned objWriteCount;
    const unsigned short* allOf;
    unsigned allOfCount;
    const ReplayIdReach* idReach;
    unsigned idReachCount;
    unsigned char load;
};

struct ReplayKindSets {
    unsigned slot;
    int kind;
    const ReplaySlotSets* sets;
};

struct ReplaySubsystem {
    const char* name;
    unsigned major;
    unsigned minor;
    unsigned char complete;
    unsigned firstSlot;
    unsigned slotCount;
    unsigned events;
    unsigned char recordsImportChanges;
    unsigned char forgetsAllocations;
    const char* importFields;
};

#endif
