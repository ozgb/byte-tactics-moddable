#ifndef STATE_BLOCK_H
#define STATE_BLOCK_H

#include <stddef.h>

#include "alloc_hooks.h"
#include "../../interfaces/services.h"
#include "../harness/replay.h"

// The size of the block every sim allocation comes from when the match setup asks for no more, in bytes.
const unsigned int kSimBlockBytes = 32u << 20;
// The most the block can grow to, in bytes: the address space reserved for it.
const unsigned int kSimBlockCeilingBytes = 256u << 20;
// The unit a block's size is a multiple of, in bytes (a WASM page).
const unsigned int kSimBlockPage = 65536;
enum : unsigned int { SIM_TICKS_PER_SECOND = 30 };

// Allocates like SimAlloc; the tag names the site for the analysis tools and the block ignores it.
#if defined(__wasm32__)
void* __cdecl SimAllocTagged(const char* tag, unsigned int size);
#else
__declspec(noinline) inline void* __cdecl SimAllocTagged(const char* tag, unsigned int size)
{
    ReplayImport call(RI_SIM_ALLOC_TAGGED);
    call.Ptr(tag);
    call.Int((int)size);
    if (call.Answered())
        return call.AnsweredPointer();
    AllocSite site(_ReturnAddress(), tag);
    return call.Result(SimAlloc(size));
}
#endif

// Allocates the region of a module's private state, whose size the module asked for; the tag names the site for the analysis tools.
void* __cdecl SimAllocRegion(const char* tag, unsigned int size);

// The smallest chunk of the block, its header included, in bytes.
const unsigned int kMinChunk = 16;

// Allocates size zeroed bytes whose first byte is offset bytes from the block base, or returns null when those bytes, or the chunk header before them, are not free or not 8-byte aligned, or when the free range they lie in would leave a leading remainder under kMinChunk.
void* __cdecl SimAllocAt(unsigned int offset, unsigned int size);

// True when p lies inside the sim block.
int __cdecl SimOwns(const void* p);

// The size in bytes that was asked of SimAlloc for the live chunk that p is the payload of, from the chunk's own header; 0 when p is not the payload of a live chunk of the block.
unsigned int __cdecl SimPayloadSize(const void* p);

// The peak bytes of the block in use since start-up, headers included.
unsigned int __cdecl SimHighWater();

// Reserves the sim block if it is not reserved yet.
void __cdecl SimBlockInit();

// Writes into text (bytes long) what the last sim block allocation that ran out of room asked for and found, clears it and returns 1; returns 0 when there is none.
int __cdecl SimBlockTakeFailure(char* text, unsigned int bytes);

// The first byte of the sim block, or null before it is reserved.
void* __cdecl SimBlockBase();

// The holdrand of a rand stream of the block (0 is the main thread's, 1 the load thread's), reserving the block first if need be.
unsigned int* __cdecl SimRandStream(int stream);

// Makes a copy of the block (SimBlockSize bytes) the live sim block; growable says whether the range after it is reserved address space that SimBlockGrow may commit.
void __cdecl SimBlockAttach(void* base, bool growable = false);

// Reserves kSimBlockCeilingBytes of address space, commits the first size bytes and returns its start, or null.
void* __cdecl SimBlockNew(unsigned int size);

// The size of the block now, in bytes.
unsigned int __cdecl SimBlockSize();

// Grows the block to bytes (rounded up to kSimBlockPage), adding the difference to the free list; a smaller size is ignored.
void __cdecl SimBlockGrow(unsigned int bytes);

// The search steps per tick of the match setup, 0 for none.
unsigned int __cdecl SimSearchSteps();

// Sets the search steps per tick of the match setup.
void __cdecl SimSetSearchSteps(unsigned int steps);

// Releases the block so that the next use reserves a fresh zeroed one; a tracked pointer becomes null.
void __cdecl SimBlockReset();

// Tracks a pointer into the block: SimBlockReset nulls *slot and SimBlockAttach moves it into the new block.
void __cdecl SimBlockTrack(void** slot);

// Calls fn for each live allocation of the block with its payload and requested size, holding the allocator lock.
void __cdecl SimBlockForEach(void(__cdecl* fn)(void* payload, unsigned int size, void* ctx), void* ctx);

// The tag that selects the sim block in a placement new.
struct SimHeap {};
extern const SimHeap kSim;

// Allocates a zeroed object from the sim block: new (kSim) T(...).
void* __cdecl operator new(size_t size, const SimHeap&);

// Allocates a zeroed array from the sim block: new (kSim) T[n].
void* __cdecl operator new[](size_t size, const SimHeap&);

// Frees a sim object whose constructor threw.
void __cdecl operator delete(void* p, const SimHeap&);

// Frees a sim array whose constructor threw.
void __cdecl operator delete[](void* p, const SimHeap&);

#endif
