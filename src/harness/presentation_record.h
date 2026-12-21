#ifndef PRESENTATION_RECORD_H
#define PRESENTATION_RECORD_H

#include "display_log.h"
#include "view_fill.h"

struct ViewMessage;

enum PrMusicKind {
    PR_MUSIC_MODE_KIND = 13,
    PR_MUSIC_PLAY_KIND = 14,
    PR_MUSIC_STOP_KIND = 15
};

void PrFailed(const char* text);
int PrRecording();
int PrParseSwitch(char* cmdLine);
void PrOpen(unsigned viewSeed, unsigned crtSeed);
void PrMatchLoaded(const char* map, int fromSave, int cameraX, int cameraZ, int difficulty, int side);
void PrSetInterfaceType(int type);
void PrSetPageBits(const ViewPageBit* bits, unsigned count);
void PrInterfaceEvent(int type);
void PrSetDebugKeys(int on);
void PrDebugKeysEvent(int on);
void PrMusicEvent(int kind, int a);
void PrClose();
void PrInput(unsigned hostEventType, int a, int b);
void PrView(const unsigned char* view, unsigned size);
void PrEvent(int tick, const ViewMessage* message);
unsigned PrRadar(int tick, unsigned kind, const unsigned char* bytes, unsigned size);
void PrPose(int tick, unsigned unit, int bank, int heading, int pitch, int dropped);
void PrLoadBegins();
void PrMatchEnds();
int PrHasView();
void PrSound(const char* line);
int PrFrame(unsigned number, unsigned tick, unsigned steps);
void PrScopes(unsigned number, unsigned tick);

#endif
