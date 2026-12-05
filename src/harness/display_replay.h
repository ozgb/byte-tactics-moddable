#ifndef DISPLAY_REPLAY_H
#define DISPLAY_REPLAY_H

#include <setjmp.h>

void DdRefuseSet(jmp_buf* target);
const char* DdRefusal(void);

void DisplayReplayRun(const char* path, const unsigned* frameTicks, unsigned frameCount);

void DdHostOpen(int list);
int DdFeedLine(const char* line);

void DdScanLine(const char* line);

void DdInterfaceItems(const char* ordinals);

void DdFrameBegin(int frame, int tick, int steps);
void DdFrameEnd(void);
void DdPalette(const unsigned char* entries);
void DdTargetCreate(const char* name, int width, int height);
void DdTargetFree(const char* name);
void DdTarget(const char* name);
void DdGetClip(int* rect);
int DdTargetExists(const char* name);
void DdModelFlush(void);
void DdClip(int x0, int y0, int x1, int y1);
void DdPicture(const char* name, int width, int height, int xoffset, int yoffset, int transparent, const unsigned char* pixels);
void DdPictureFromTarget(const char* name, const char* source, int sx0, int sy0, int sx1, int sy1);
void DdCursor(const char* picture, int x, int y);
void DdSprite(const char* picture, int x, int y);
void DdSpriteOpaque(const char* picture, int x, int y);
void DdSpriteBlend(const char* picture, int x, int y);
void DdSpriteGray(const char* picture, int x, int y);
void DdSpriteShadow(const char* picture, int x, int y);
void DdSpriteLit(const char* picture, int x, int y, int row);
void DdSpriteErase(const char* picture, int x, int y, int parity);
void DdLens(const char* picture, int x, int y);
void DdQuad(const char* picture, const int* corners, const int* source);
void DdBlit(const char* source, int x, int y);
void DdCopy(const char* source, int sx0, int sy0, int sx1, int sy1, int x, int y);
void DdClear(int colour);
void DdFill(int x0, int y0, int x1, int y1, int colour);
void DdFade(int x0, int y0, int x1, int y1, int level);
void DdGray(int x0, int y0, int x1, int y1);
void DdDither(int x0, int y0, int x1, int y1, int phase);
void DdOutline(int rx0, int ry0, int rx1, int ry1, int colour);
void DdOutlineLit(int rx0, int ry0, int rx1, int ry1, int row);
void DdLine(int ax, int ay, int bx, int by, int colour);
void DdPixel(int x, int y, int colour);
void DdCircle(int x, int y, int radius, int colour);
void DdCircleDashed(int x, int y, int radius, int colour, int dashes, int start);
void DdPolygon(int colour, const int* corners, int count);
void DdText(const char* font, int fore, int back, int key, int x, int y, const char* text);
void DdPixels(int x0, int y0, const char* picture);
void DdTerrain(const char* map, int sx, int sy, int x0, int y0, int x1, int y1);
void DdModelLine(const char* line);
void DdCargoLine(const char* line);
void DdProjectile(const char* piece, int ox, int oy, int oz, int hasTurn, int ax, int ay, int az);
void DdDebris(const char* piece, int colour, int ox, int oy, int oz, int ax, int ay, int az);
void DdShard(const char* picture, int colour, int ox, int oy, int oz, int ax, int ay, int az, const int* corners);

#endif
