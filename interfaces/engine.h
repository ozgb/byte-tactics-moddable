#ifndef INTERFACES_ENGINE_H
#define INTERFACES_ENGINE_H

#include "rand_stream.h"
#include "sim_events.h"

struct Unit;
struct Player;
struct Vec3;
struct UnitWeaponSlot;
struct WeaponDef;
struct Projectile;

// Major version of the engine interface and of its engine_host calls, changed when a slot or a call is removed or its signature changes.
#define ENGINE_VERSION_MAJOR 1
// Minor version of the engine interface and of its engine_host calls, changed when a slot or a call is added.
#define ENGINE_VERSION_MINOR 0

// The bracket of the load that LoadBegin opens and LoadEnd closes (docs/module-abi.md, section 18.4).
enum EngineLoadKind {
    // The process-start load: the host's class word table and orders.RegisterAllOrderTypes; its end takes the mark.
    ENGINE_LOAD_PROCESS = 0,
    // The load of a match: its start returns the fill mark to the mark.
    ENGINE_LOAD_MATCH = 1,
    // A reload during play (section 18.6), which allocates after what the match holds.
    ENGINE_LOAD_RELOAD = 2
};

// The slots of the engine module (docs/module-abi.md, section 19): the services and network calls it answers for the other modules, each as services.h or network.h states it, and the load bracket the host calls.
struct EngineEntries {
    // Answers services.GameRand: advances the named random stream, whose word is in the block, and returns the next value, 0 to 0x7fff. Hooks: none.
    int (__cdecl* GameRand)(RandStream stream);
    // Answers services.RandomInt: a number in [0, range) from the generator of its own, whose word is in the block; a range below 2 gives 0 and leaves it alone. Hooks: none.
    int (__stdcall* RandomInt)(int range);
    // Answers services.SimAlloc, and services.SimAllocTagged with its size: allocates size zeroed bytes of the block, 8-byte aligned. Hooks: none.
    void* (__cdecl* SimAlloc)(unsigned int size);
    // Answers services.SimFree: returns an allocation to the block; null, or an address that is not a live allocation, changes nothing. Hooks: none.
    void (__cdecl* SimFree)(void* p);
    // Answers services.SimRealloc: resizes an allocation of the block as services.h states. Hooks: none.
    void* (__cdecl* SimRealloc)(void* p, unsigned int size);
    // Answers services.LoadAlloc: allocates size zeroed bytes of the load region, 8-byte aligned, while a bracket of the load is open. Hooks: none.
    void* (__cdecl* LoadAlloc)(unsigned int size);
    // Answers services.RecordSimEvent: appends a sim event to the sim event queue of the block, or on a full queue ends a test-mode run and counts a live run's drop. Hooks: none.
    void (__stdcall* RecordSimEvent)(SimEventKind kind, unsigned int flags, const unsigned int* args, unsigned int count);
    // Answers services.SimCaptureAlloc: reserves zeroed bytes of the radar arena of the block and writes their offset, or on a full arena ends a test-mode run and counts a live run's drop. Hooks: none.
    void* (__cdecl* SimCaptureAlloc)(unsigned int bytes, unsigned int* offset);
    // Answers network.BroadcastPlayerInfo as outside a net game: sends nothing. Hooks: none.
    void (__stdcall* BroadcastPlayerInfo)(void);
    // Answers network.SendNewUnit as outside a net game: sends nothing. Hooks: none.
    void (__stdcall* SendNewUnit)(Unit* unit);
    // Answers network.SendBuilderLink as outside a net game: sends nothing. Hooks: none.
    void (__stdcall* SendBuilderLink)(Unit* builder, Unit* constructed);
    // Answers network.SendUnitKilled as outside a net game: sends nothing. Hooks: none.
    void (__stdcall* SendUnitKilled)(Unit* unit, int severity, int wreckageLevel, int killType);
    // Answers network.SendUnitDamage as outside a net game: sends nothing. Hooks: none.
    void (__stdcall* SendUnitDamage)(Unit* source, Unit* target, int amount, int kind, unsigned short extra);
    // Answers network.SendAttach as outside a net game: sends nothing. Hooks: none.
    void (__stdcall* SendAttach)(Unit* unit, Unit* carrier, char piece, char mode);
    // Answers network.SendOwnershipTransfer as outside a net game: sends nothing. Hooks: none.
    void (__stdcall* SendOwnershipTransfer)(Unit* unit, Player* newOwner);
    // Answers network.SendActivateFlags as outside a net game: sends nothing. Hooks: none.
    void (__stdcall* SendActivateFlags)(Unit* unit);
    // Answers network.SendWeaponFire as outside a net game: sends nothing. Hooks: none.
    void (__stdcall* SendWeaponFire)(Unit* shooter, UnitWeaponSlot* slot, Unit* target, Vec3* origin, Vec3* aimOrVel);
    // Answers network.SendWeaponFireAt as outside a net game: sends nothing. Hooks: none.
    void (__stdcall* SendWeaponFireAt)(unsigned char weaponIndex, Vec3* origin, Vec3* aimOrVel);
    // Answers network.SendProjectileDetonated as outside a net game: sends nothing. Hooks: none.
    void (__stdcall* SendProjectileDetonated)(Unit* attacker, Projectile* projectile);
    // Answers network.SendFeatureHit as outside a net game: sends nothing. Hooks: none.
    void (__stdcall* SendFeatureHit)(WeaponDef* weapon, int x, int z);
    // Answers network.SendFeatureKilled as outside a net game: sends nothing. Hooks: none.
    void (__stdcall* SendFeatureKilled)(int x, int z);
    // Answers network.SendFeatureBurning as outside a net game: sends nothing. Hooks: none.
    void (__stdcall* SendFeatureBurning)(int x, int z);
    // Answers network.SendFeatureReclaimed as outside a net game: sends nothing. Hooks: none.
    void (__stdcall* SendFeatureReclaimed)(Unit* reclaimer, int x, int z);
    // Answers network.SendScriptCall as outside a net game: sends nothing and returns 0. Hooks: none.
    int (__stdcall* SendScriptCall)(Unit* unit, short index, char argCount, int arg0, int arg1, int arg2, int arg3);
    // Answers network.SendScriptCallByName as outside a net game: sends nothing and returns 0. Hooks: none.
    int (__stdcall* SendScriptCallByName)(Unit* unit, const char* name, char argCount, int arg0, int arg1, int arg2, int arg3);
    // Answers network.SendShareMetal as outside a net game: sends nothing. Hooks: none.
    void (__stdcall* SendShareMetal)(unsigned char from, unsigned char to, float amount);
    // Answers network.SendShareEnergy as outside a net game: sends nothing. Hooks: none.
    void (__stdcall* SendShareEnergy)(unsigned char from, unsigned char to, float amount);
    // Answers network.SendShareMapInfo as outside a net game: sends nothing. Hooks: none.
    void (__stdcall* SendShareMapInfo)(unsigned char from, unsigned char to);
    // Answers network.BroadcastPlayerEconomy as outside a net game: sends nothing. Hooks: none.
    void (__stdcall* BroadcastPlayerEconomy)(Player* player);
    // Answers network.SendUnitStates as outside a net game: sends nothing and writes nothing. Hooks: none.
    void (__stdcall* SendUnitStates)(Player* owner);
    // Opens a bracket of the load, an EngineLoadKind; called by the host only. Hooks: none.
    void (__stdcall* LoadBegin)(int kind);
    // Closes the innermost bracket of the load, with the kind its LoadBegin was given; called by the host only. Hooks: none.
    void (__stdcall* LoadEnd)(int kind);
};

// The calls of the engine_host import group, the only imports of the engine module besides its memory and table.
struct EngineHostCalls {
    // Ends the run with the message, length bytes of the module's memory with no NUL, once the call has unwound; it does not return (docs/module-abi.md, section 19).
    void (__stdcall* Fail)(const char* message, unsigned int length);
    // Writes the message, length bytes of the module's memory with no NUL, as a diagnostic line, which changes nothing of the run.
    void (__stdcall* Log)(const char* message, unsigned int length);
    // Returns 1 in a test-mode run and 0 in a live run, the same answer for the whole run, so RecordSimEvent and SimCaptureAlloc can end or drop on a full queue or arena.
    int (__stdcall* TestMode)(void);
};

#endif
