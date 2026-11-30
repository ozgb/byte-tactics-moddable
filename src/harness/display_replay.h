#ifndef DISPLAY_REPLAY_H
#define DISPLAY_REPLAY_H

void DisplayReplayRun(const char* path, const unsigned* frameTicks, unsigned frameCount);

// Starts drawing for the presentation host: the game's recorder stays on, so what is drawn is logged as the game logs it; list 1 writes every frame to displaylist.txt.
void DdHostOpen(int list);
// Takes one line of a display list (docs/display-log.md), from `frame` to `cursor`, as the calls below; returns 0 when taken.
int DdFeedLine(const char* line);

// Learns the size of a surface from a line of a whole display list: a `clear` item that starts at 0 0 spans its target, so its area is the target's size.
void DdScanLine(const char* line);

// Tells the layer how many items of the frame the native run counted in the battle scope, so that it can tell the interface's items that lie inside the battle view from the battle's own.
void DdBattleItems(int count);

// DisplayCalls::FrameBegin: starts a frame.
void DdFrameBegin(int frame, int tick, int steps);
// DisplayCalls::FrameEnd: ends the frame and writes it to the recorder, with the palette and cursor set.
void DdFrameEnd(void);
// DisplayCalls::Palette: sets the palette of the frame, 1024 bytes.
void DdPalette(const unsigned char* entries);
// DisplayCalls::TargetCreate: makes the surface called name.
void DdTargetCreate(const char* name, int width, int height);
// DisplayCalls::TargetFree: frees the surface called name.
void DdTargetFree(const char* name);
// DisplayCalls::Target: makes the target the following items draw on, with its whole surface as the clip.
void DdTarget(const char* name);
// Writes the clip rectangle of the current target: x0 y0 x1 y1.
void DdGetClip(int* rect);
// Returns 1 when a surface called name has been made and not freed.
int DdTargetExists(const char* name);
// Draws the model a Model or Cargo call left waiting; every call but Cargo makes it first.
void DdModelFlush(void);
// DisplayCalls::Clip: sets the clip rectangle of the following items.
void DdClip(int x0, int y0, int x1, int y1);
// DisplayCalls::Picture: gives a picture the module made.
void DdPicture(const char* name, int width, int height, int xoffset, int yoffset, int transparent, const unsigned char* pixels);
// DisplayCalls::Cursor: names the cursor picture and where it is.
void DdCursor(const char* picture, int x, int y);
// DisplayCalls::Sprite.
void DdSprite(const char* picture, int x, int y);
// DisplayCalls::SpriteOpaque.
void DdSpriteOpaque(const char* picture, int x, int y);
// DisplayCalls::SpriteBlend.
void DdSpriteBlend(const char* picture, int x, int y);
// DisplayCalls::SpriteGray.
void DdSpriteGray(const char* picture, int x, int y);
// DisplayCalls::SpriteShadow.
void DdSpriteShadow(const char* picture, int x, int y);
// DisplayCalls::SpriteLit.
void DdSpriteLit(const char* picture, int x, int y, int row);
// DisplayCalls::SpriteErase.
void DdSpriteErase(const char* picture, int x, int y, int parity);
// DisplayCalls::Lens.
void DdLens(const char* picture, int x, int y);
// DisplayCalls::Quad: corners and source are eight integers each, source null for the whole picture.
void DdQuad(const char* picture, const int* corners, const int* source);
// DisplayCalls::Blit.
void DdBlit(const char* source, int x, int y);
// DisplayCalls::Copy.
void DdCopy(const char* source, int sx0, int sy0, int sx1, int sy1, int x, int y);
// DisplayCalls::Clear.
void DdClear(int colour);
// DisplayCalls::Fill.
void DdFill(int x0, int y0, int x1, int y1, int colour);
// DisplayCalls::Fade.
void DdFade(int x0, int y0, int x1, int y1, int level);
// DisplayCalls::Gray.
void DdGray(int x0, int y0, int x1, int y1);
// DisplayCalls::Dither.
void DdDither(int x0, int y0, int x1, int y1, int phase);
// DisplayCalls::Outline.
void DdOutline(int rx0, int ry0, int rx1, int ry1, int colour);
// DisplayCalls::OutlineLit.
void DdOutlineLit(int rx0, int ry0, int rx1, int ry1, int row);
// DisplayCalls::Line.
void DdLine(int ax, int ay, int bx, int by, int colour);
// DisplayCalls::Pixel.
void DdPixel(int x, int y, int colour);
// DisplayCalls::Circle.
void DdCircle(int x, int y, int radius, int colour);
// DisplayCalls::CircleDashed.
void DdCircleDashed(int x, int y, int radius, int colour, int dashes, int start);
// DisplayCalls::Polygon: corners are count pairs of x and y.
void DdPolygon(int colour, const int* corners, int count);
// DisplayCalls::Text.
void DdText(const char* font, int fore, int back, int key, int x, int y, const char* text);
// DisplayCalls::Pixels.
void DdPixels(int x0, int y0, const char* picture);
// DisplayCalls::Terrain.
void DdTerrain(const char* map, int sx, int sy, int x0, int y0, int x1, int y1);
// DisplayCalls::Model, from the display log's own model line.
void DdModelLine(const char* line);
// DisplayCalls::Cargo, from the display log's own cargo line.
void DdCargoLine(const char* line);
// DisplayCalls::Projectile.
void DdProjectile(const char* piece, int ox, int oy, int oz, int hasTurn, int ax, int ay, int az);
// DisplayCalls::Debris.
void DdDebris(const char* piece, int colour, int ox, int oy, int oz, int ax, int ay, int az);
// DisplayCalls::Shard: picture null draws the faces in the palette colour.
void DdShard(const char* picture, int colour, int ox, int oy, int oz, int ax, int ay, int az, const int* corners);

#endif
