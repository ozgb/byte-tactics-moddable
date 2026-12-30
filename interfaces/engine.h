#ifndef INTERFACES_ENGINE_H
#define INTERFACES_ENGINE_H

#include "economy.h"
#include "pathfinding.h"
#include "rand_stream.h"
#include "services.h"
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
#define ENGINE_VERSION_MINOR 5

// The bracket of the load that LoadBegin opens and LoadEnd closes (docs/module-abi.md, section 18.4).
enum EngineLoadKind {
    // The process-start load: the host's class word table and orders.RegisterAllOrderTypes; its end takes the mark.
    ENGINE_LOAD_PROCESS = 0,
    // The load of a match: its start returns the fill mark to the mark.
    ENGINE_LOAD_MATCH = 1,
    // A reload during play (section 18.6), which allocates after what the match holds.
    ENGINE_LOAD_RELOAD = 2
};

// The slots of the engine module (docs/module-abi.md, section 19): the services and network calls it answers for the other modules, each as services.h or network.h states it, the load bracket the host calls, the world view calls it answers, each as economy.h or pathfinding.h states it, and the text and frame parsers, each as services.h states it, and the scenario setup and the plan of the load that the host calls.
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
    // Answers econworld.Tick and pathworld.Tick: the tick being played. Hooks: none.
    unsigned int (__stdcall* Tick)(void);
    // Answers econworld.Difficulty: the difficulty the computer players are set to, 0 easiest. Hooks: none.
    int (__stdcall* Difficulty)(void);
    // Answers econworld.SharingEnabled: whether the match is a network game that shares resources between allies. Hooks: none.
    int (__stdcall* SharingEnabled)(void);
    // Answers econworld.Wind: the wind's strength. Hooks: none.
    float (__stdcall* Wind)(void);
    // Answers econworld.Tide: the tide's strength. Hooks: none.
    float (__stdcall* Tide)(void);
    // Answers econworld.PlayerInfo: fills a player's info. Hooks: none.
    void (__stdcall* PlayerInfo)(int player, EconPlayerInfo* out);
    // Answers econworld.Allied: whether two players are allied, as from sees it. Hooks: none.
    int (__stdcall* Allied)(int from, int to);
    // Answers econworld.FirstUnit and pathworld.FirstUnit: the first unit slot of a player. Hooks: none.
    unsigned int (__stdcall* FirstUnit)(int player);
    // Answers econworld.LastUnit and pathworld.LastUnit: the last unit slot of a player. Hooks: none.
    unsigned int (__stdcall* LastUnit)(int player);
    // Answers econworld.NextUnit and pathworld.NextUnit: the unit slot after a slot. Hooks: none.
    unsigned int (__stdcall* NextUnit)(unsigned int unit);
    // Answers econworld.UnitSlot: the index of a unit's slot. Hooks: none.
    int (__stdcall* UnitSlot)(EconUnit unit);
    // Answers econworld.UnitInfo: fills a unit's info and returns 0 when the unit is not in play. Hooks: none.
    int (__stdcall* UnitInfo)(EconUnit unit, EconUnitInfo* out);
    // Answers econworld.TypeInfo: fills a unit type's info. Hooks: none.
    void (__stdcall* TypeInfo)(EconType type, EconTypeInfo* out);
    // Answers econworld.CellMetal: the metal of a map cell, or -1 when the cell is off the map. Hooks: none.
    int (__stdcall* CellMetal)(int x, int y);
    // Answers pathworld.SearchStepLimit: the most search work per tick the match setup allows, or 0 for none. Hooks: none.
    unsigned int (__stdcall* SearchStepLimit)(void);
    // Answers pathworld.PlayerCount: the number of players in the match. Hooks: none.
    int (__stdcall* PlayerCount)(void);
    // Answers pathworld.IsPlaying: whether a player is in the match and plays. Hooks: none.
    int (__stdcall* IsPlaying)(int player);
    // Answers pathworld.UnitsPerPlayer: the number of unit slots each player has. Hooks: none.
    int (__stdcall* UnitsPerPlayer)(void);
    // Answers pathworld.UnitState: fills a unit's state and returns 0 when the slot is empty or the unit has no movement class. Hooks: none.
    int (__stdcall* UnitState)(PathUnit unit, PathUnitState* out);
    // Answers pathworld.MoveClass: movement class number 0 to 31, or 0 when that number is unused. Hooks: none.
    PathClass (__stdcall* MoveClass)(int index);
    // Answers pathworld.InBounds: whether a cell is on the map for a movement class. Hooks: none.
    int (__stdcall* InBounds)(PathClass moveClass, int x, int y);
    // Answers pathworld.Pass: a cell's pass state for a movement class. Hooks: none.
    int (__stdcall* Pass)(PathClass moveClass, int x, int y);
    // Answers pathworld.SeenSize: the size of the visibility grid. Hooks: none.
    void (__stdcall* SeenSize)(int* width, int* height);
    // Answers pathworld.Seen: whether a player has seen a cell of the visibility grid. Hooks: none.
    int (__stdcall* Seen)(int player, int x, int y);
    // Answers pathworld.LineOfSight: whether a unit of a movement class can go straight between two cells. Hooks: none.
    int (__stdcall* LineOfSight)(PathClass moveClass, int x0, int y0, int x1, int y1);
    // Answers pathworld.TerrainPass: a cell's pass state for a movement class from terrain and features alone. Hooks: none.
    int (__stdcall* TerrainPass)(PathClass moveClass, int x, int y);
    // Answers services.BuildDataPath: builds the path of name and ext below dir into buf, with no language directory, and returns buf. Hooks: none.
    char* (__stdcall* BuildDataPath)(char* buf, const char* dir, const char* name, const char* ext);
    // Answers services.TdfFile_Construct: builds an empty file in place. Hooks: none.
    void (__stdcall* TdfFile_Construct)(TdfFileLayout* file);
    // Answers services.TdfFile_Destruct: frees the file's records and buffers, block allocations of the module, and empties the file. Hooks: none.
    void (__stdcall* TdfFile_Destruct)(TdfFileLayout* file);
    // Answers services.TdfFile_LoadFile: reads the file through the files group and parses it into block allocations; the file's record words hold block addresses here, which the host turns into handles. Hooks: none.
    int (__stdcall* TdfFile_LoadFile)(TdfFileLayout* file, const char* path);
    // Answers services.TdfFile_SelectRecord: selects the named child of the current record, or of the root when none is current. Hooks: none.
    int (__stdcall* TdfFile_SelectRecord)(TdfFileLayout* file, const char* name);
    // Answers services.TdfRecord_GetFieldInt for the record at its block address, which the host takes from the handle. Hooks: none.
    int (__stdcall* TdfRecord_GetFieldInt)(const void* record, const char* name, int def);
    // Answers services.TdfRecord_GetFieldDouble for the record at its block address, which the host takes from the handle. Hooks: none.
    double (__stdcall* TdfRecord_GetFieldDouble)(const void* record, const char* name, double def);
    // Answers services.TdfRecord_GetFieldString for the record at its block address, which the host takes from the handle. Hooks: none.
    int (__stdcall* TdfRecord_GetFieldString)(const void* record, char* dst, const char* key, int size, const char* def);
    // Answers services.GetGafFrame: the frame of an index of a frame table of the load region. Hooks: none.
    GafFrame* (__stdcall* GetGafFrame)(FrameTable* table, int index);
    // Answers services.InitGafSequence: starts a sequence cursor on an animation of the load region at a frame. Hooks: none.
    void (__stdcall* InitGafSequence)(Handle* player, GafEntry* entry, int index);
    // Answers services.StepGafSequence: advances a sequence cursor by a tick. Hooks: none.
    int (__stdcall* StepGafSequence)(Handle* player);
    // Answers services.GetGafSequenceFrame: the frame a sequence cursor shows. Hooks: none.
    GafFrame* (__stdcall* GetGafSequenceFrame)(Handle* player);
    // Answers services.TdfFile_SelectRecordAt: selects the child at an index of the current record, or of the root when none is current. Hooks: none.
    int (__stdcall* TdfFile_SelectRecordAt)(TdfFileLayout* file, int index);
    // Reads and checks a scenario text of len bytes at scenario (a copy at the base of the scratch area), keeps its match keys and writes the seat; returns 0 accepted or 2 refused with the line number in the first word of the scratch area; called by the host only. Hooks: none.
    int (__stdcall* Setup)(const char* scenario, unsigned int len, int seat);
    // Writes the next batch of slot calls of the setup and the load into out (cap bytes, after the result word of the batch before it) and returns the number of records; 0 when the load is done; called by the host only. Hooks: none.
    int (__stdcall* Next)(unsigned char* out, unsigned int cap);
};

// The calls of the engine_host import group; besides them the engine module imports only LengthByName and ReadAt of the files group (files.h), its memory and its table.
struct EngineHostCalls {
    // Ends the run with the message, length bytes of the module's memory with no NUL, once the call has unwound; it does not return (docs/module-abi.md, section 19).
    void (__stdcall* Fail)(const char* message, unsigned int length);
    // Writes the message, length bytes of the module's memory with no NUL, as a diagnostic line, which changes nothing of the run.
    void (__stdcall* Log)(const char* message, unsigned int length);
    // Returns 1 in a test-mode run and 0 in a live run, the same answer for the whole run, so RecordSimEvent and SimCaptureAlloc can end or drop on a full queue or arena.
    int (__stdcall* TestMode)(void);
};

#endif
