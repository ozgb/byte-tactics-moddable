#include "radar_picture.h"
#include "../util/engine_services.h"

#include "../graphics/gaf_frame.h"

#pragma pack(push, 1)

#include "../map/radar_types.h"

#include "../game/game.h"
#pragma pack(pop)

#include "../../link/globals.h"

#include "../graphics/gaf.h"
#include "../graphics/surface.h"
#include "../graphics/draw.h"
void __stdcall DrawFrame(void* surface, void* frame, int x, int y);

void __stdcall FrameFromSurface(GafFrame* dst, void* src);
void* __stdcall AllocSurface(char* name, int width, int height);


// FUNCTION: 0x466780
void __stdcall BuildRadarPicture()
{
    int mapWidth = g_game->mapWidth;
    int mapHeight = g_game->mapHeight;
    int width;
    int height;
    if (mapWidth >= mapHeight) {
        width = 126;
        height = mapHeight * 126 / mapWidth;
        g_game->posX = 0;
        g_game->posY = (126 - height) / 2;
    } else {
        width = mapWidth * 126 / mapHeight;
        height = 126;
        g_game->posX = (126 - width) / 2;
        g_game->posY = 0;
    }
    g_game->width_142eb = width;
    g_game->screen_h = height;
    g_game->pictureSurface = AllocSurface(g_radarPictureName, width, height);
    GafFrame frame;
    FrameFromSurface(&frame, g_game->pictureSurface);
    if ((GafFrame *)g_game->radarFrame) {
        DownsampleFrame((GafFrame *)g_game->radarFrame, &frame);
        return;
    }
    int h2 = height * 2;
    int w2 = width * 2;
    void* temp = AllocSurface(g_radarPicTempName, w2, h2);
    for (int j = 0; j < h2; j++) {
        for (int i = 0; i < w2; i++) {
            int x = g_game->mapWidth * i / w2;
            int y = g_game->mapHeight * j / h2;
            int index = (y / 32) * (g_game->width / 2) + x / 32;
            unsigned short value = g_game->mapValues[index];
            if (value >= g_game->iconSet->count) {
                value = 0;
            }
            int pixel = g_game->iconSet->cell[value][y % 32][x % 32];
            DrawPixel((Surface *)temp, i, j, pixel);
        }
    }
    GafFrame tempFrame;
    FrameFromSurface(&tempFrame, temp);
    DownsampleFrame(&tempFrame, &frame);
    FreeSurface((Surface *)temp);
}

static void MakeRadarPicture()
{
    BuildRadarPicture();
    g_game->finalSurface = AllocSurface(g_radarFinalName, g_game->dim.v[2], g_game->dim.v[3]);
    g_game->mappedSurface = AllocSurface(g_radarMappedName, g_game->dim.v[2], g_game->dim.v[3]);
    g_game->viewLeft = g_game->dim.v[0];
    g_game->viewTop = g_game->dim.v[1];
    g_game->viewRight = g_game->dim.v[2] + g_game->dim.v[0] - 1;
    {
        char* c = (char*)g_game;
        g_game->viewBottom = *(short*)(c + 0x142ed) + *(short*)(c + 0x142e9) - 1;
    }
}

// FUNCTION: 0x4669b0
void InitRadar()
{
    MakeRadarPicture();
    g_game->timer.word.flags.mapChanged = 1;
    g_game->timer.word.blinkTimer = 7;
    g_game->timer.word.flags.blinkOn = 0;
}

void __stdcall EnsureMapTileData()
{
    LoadMapTileData();
}

void __stdcall ReleaseMapTileData()
{
    FreeMapTileData();
}

void __stdcall ReleaseWeaponModels()
{
    FreeWeaponModels();
}

void __stdcall ReleaseRadarPicture()
{
    if (g_game->pictureSurface != nullptr) {
        FreeSurface((Surface*)g_game->pictureSurface);
        g_game->pictureSurface = nullptr;
    }
    if (g_game->mappedSurface != nullptr) {
        FreeSurface((Surface*)g_game->mappedSurface);
        g_game->mappedSurface = nullptr;
    }
    if (g_game->finalSurface != nullptr) {
        FreeSurface((Surface*)g_game->finalSurface);
        g_game->finalSurface = nullptr;
    }
}

void __stdcall EnsureRadarPicture()
{
    if (g_game->pictureSurface == nullptr)
        MakeRadarPicture();
}

void __stdcall BuildTedRadarFrame(unsigned short* data)
{
    char text[64];
    GafFrame pic;
    pic.width = *data;
    pic.height = data[2];
    pic.xOffset = 0;
    pic.yOffset = 0;
    pic.transparency = 0;
    pic.compressed = 0;
    pic.layers = 0;
    pic.blend = 0;
    pic.reserved = 0;
    pic.pixelsOrLayers = (unsigned char*)(data + 4);
    pic.scratch = 0;
    g_game->radarFrame = AllocFrame("TED GENERATED PIC", *(int*)data, *(int*)(data + 2));
    SurfaceFromFrame((Surface*)text, (GafFrame*)g_game->radarFrame);
    DrawFrame(text, &pic, 0, 0);
}
