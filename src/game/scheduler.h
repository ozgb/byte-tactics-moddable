#ifndef GAME_SCHEDULER_H
#define GAME_SCHEDULER_H

#include "../../interfaces/rand_stream.h"

typedef void (*SchedHandler)(const void* event, unsigned int size);

struct SchedRoute {
    int outbox;
    int kind;
    int subscriber;
    SchedHandler handler;
    int synchronous;
};

const SchedRoute* SchedRoutes(int* count);

void __stdcall SchedDeliver(int module);
void __stdcall SchedPassDeliver(int module);
int __stdcall SchedInboxHolds(int module, int kind, unsigned int word, unsigned int value);
void SchedBeginTick();
void SchedPhaseBoundary();
void SchedEndTick();
void SchedUnitsPhase();
void SchedProjectilesPhase();
void SchedExplosionsPhase();
void SchedFeaturesPhase();
void SchedPlayersPhase(RandStream stream);
void SchedExpireEyeballs();
void SchedWindPhase(RandStream stream);
void SchedMeteorsPhase();

#endif
