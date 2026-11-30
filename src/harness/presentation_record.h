#ifndef PRESENTATION_RECORD_H
#define PRESENTATION_RECORD_H

#include "display_log.h"

struct ViewMessage;

void PrFailed(const char* text);
int PrRecording();
int PrParseSwitch(char* cmdLine);
void PrOpen(unsigned viewSeed, unsigned crtSeed);
void PrMatchLoaded(const char* map, int fromSave, int cameraX, int cameraZ);
void PrClose();
void PrInput(unsigned hostEventType, int a, int b);
void PrTick(unsigned tick, const unsigned char* view, unsigned size, const ViewMessage* messages, unsigned messageCount);
void PrLoadBegins();
int PrHasView();
void PrSound(const char* line);
int PrFrame(unsigned number, unsigned tick, unsigned steps);
void PrScopes(unsigned number, unsigned tick);

#endif
