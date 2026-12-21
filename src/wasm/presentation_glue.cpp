#include <io.h>
#include <setjmp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wasmtime.h>
#include "wasmloader.h"

#include "../../interfaces/seams.h"
#include "../../interfaces/files.h"
#include "../../interfaces/presentation.h"
#include "../../interfaces/view.h"
#include "../harness/display_replay.h"
#include "../harness/presentation_host.h"
#include "modules.h"
#include "module_glue.h"
#include "presentation_glue.h"

namespace {

const long long kLargestBudget = 2147483647;
const unsigned kMaxText = 65536;
const size_t kMaxSoundName = 255;
const int kMaxUnits = 8192;
const int kMaxPieces = 512;
const unsigned kHandleLimit = 32;
const unsigned kSearchLimit = 16;
const char* const kName = "presentation";

struct Feed {
    wl_loader* loader;
    wl_module* module;
    wasmtime_func_t load;
    wasmtime_func_t frame;
    wasmtime_func_t shutdown;
    wasmtime_func_t fuelSet;
    wasmtime_func_t fuelGet;
    long long budget;
    unsigned viewBase;
    PresentationLoad loadRecord;
    PresentationPageBits pageBits[PH_PAGE_BITS_MAX];
    int loaded;
    int done;
    int began;
    int ended;
    int inCall;
    unsigned begun;
    int readingFuel;
};

Feed s_feed;
char s_target[160];
struct TargetAlias {
    char name[160];
    char log[170];
};
TargetAlias s_aliases[64];
int s_aliasCount;
void* s_handles[kHandleLimit];
int s_searches[kSearchLimit];
char s_text[512];

unsigned char* Memory()
{
    return ModulesMemory()->base;
}

const char* PointerError(const char* import, int slot)
{
    char what[80];
    sprintf(what, "pointer argument %d is outside the module memory", slot);
    return GlueImportError(import, what);
}

const char* Range(const char* import, wasmtime_val_raw_t* a, int slot, unsigned long long size, const char* what)
{
    unsigned address = (unsigned)a[slot].i32;
    if (address == 0 || !GlueInMemory(address))
        return PointerError(import, slot);
    if (size > ModulesMemory()->size - address)
        return GlueImportError(import, what);
    return nullptr;
}

const char* Text(const char* import, wasmtime_val_raw_t* a, int slot, const char** out)
{
    unsigned address = (unsigned)a[slot].i32;
    if (!GlueInMemory(address))
        return PointerError(import, slot);
    unsigned available = ModulesMemory()->size - address;
    unsigned scan = available < kMaxText ? available : kMaxText;
    const char* p = (const char*)Memory() + address;
    if (memchr(p, 0, scan) == nullptr)
        return GlueImportError(import, available < kMaxText ? "a string runs past the module memory" : "a string is longer than 65536 bytes");
    *out = p;
    return nullptr;
}

const char* Optional(const char* import, wasmtime_val_raw_t* a, int slot, const char** out)
{
    if (a[slot].i32 == 0) {
        *out = nullptr;
        return nullptr;
    }
    return Text(import, a, slot, out);
}

const char* Spelled(const char* import, const char* name)
{
    for (const char* p = name; *p != '\0'; p++)
        if ((unsigned char)*p < 0x21 || (unsigned char)*p > 0x7e)
            return GlueImportError(import, "a name has a byte the display log spells with %: below 0x21 or above 0x7e");
    return nullptr;
}

#define TEXT(import, slot, var) \
    const char* var = nullptr; \
    do { \
        const char* textError = Text(import, a, slot, &var); \
        if (textError != nullptr) \
            return textError; \
    } while (0)

const char* SoundText(const char* import, wasmtime_val_raw_t* a, int slot, const char** out)
{
    const char* error = Text(import, a, slot, out);
    if (error != nullptr || *out == nullptr)
        return error;
    const char* p = *out;
    for (; *p != '\0'; p++)
        if ((unsigned char)*p < 0x20 || (unsigned char)*p > 0x7e)
            return GlueImportError(import, "a sound name has a byte outside 0x20 to 0x7e");
    if ((size_t)(p - *out) > kMaxSoundName)
        return GlueImportError(import, "a sound name is longer than 255 bytes");
    return nullptr;
}

#define SOUNDNAME(import, slot, var) \
    const char* var = nullptr; \
    do { \
        const char* nameError = SoundText(import, a, slot, &var); \
        if (nameError != nullptr) \
            return nameError; \
    } while (0)

#define OPTIONAL(import, slot, var) \
    const char* var = nullptr; \
    do { \
        const char* textError = Optional(import, a, slot, &var); \
        if (textError != nullptr) \
            return textError; \
    } while (0)

#define RANGE(import, slot, size, what) \
    do { \
        const char* rangeError = Range(import, a, slot, (unsigned long long)(size), what); \
        if (rangeError != nullptr) \
            return rangeError; \
    } while (0)

#define IMPORT(name) const char* __cdecl name(wasmtime_val_raw_t* a)

#define FLUSH() DdModelFlush()

void Unescape(const char* in, char* out, int cap)
{
    int n = 0;
    while (*in != '\0' && n < cap - 1) {
        if (in[0] == '%' && in[1] != '\0' && in[2] != '\0') {
            char pair[3] = { in[1], in[2], '\0' };
            out[n++] = (char)strtoul(pair, nullptr, 16);
            in += 3;
        } else {
            out[n++] = *in++;
        }
    }
    out[n] = '\0';
}

const char* LogTarget(const char* name)
{
    for (int i = s_aliasCount - 1; i >= 0; i--)
        if (strcmp(s_aliases[i].name, name) == 0)
            return s_aliases[i].log;
    return name;
}

const char* PictureName(const char* name)
{
    static char spelled[8][180];
    static int next;
    if (strncmp(name, "target:", 7) != 0)
        return name;
    const char* log = LogTarget(name + 7);
    if (log == name + 7 || strlen(log) > 160)
        return name;
    char* out = spelled[next++ & 7];
    sprintf(out, "target:%s", log);
    return out;
}

IMPORT(DisplayFrameBegin)
{
    FLUSH();
    DdFrameBegin(a[0].i32, a[1].i32, a[2].i32);
    if (!DdTargetExists("screen"))
        DdTargetCreate("screen", (int)s_feed.loadRecord.width, (int)s_feed.loadRecord.height);
    DdTarget("screen");
    strcpy(s_target, "screen");
    s_feed.began++;
    return nullptr;
}

IMPORT(DisplayFrameEnd)
{
    FLUSH();
    DdFrameEnd();
    s_feed.ended++;
    return nullptr;
}

IMPORT(DisplayPalette)
{
    FLUSH();
    RANGE("Palette", 0, 1024, "the palette runs past the module memory");
    DdPalette(Memory() + (unsigned)a[0].i32);
    return nullptr;
}

IMPORT(DisplayTargetCreate)
{
    FLUSH();
    TEXT("TargetCreate", 0, name);
    if (a[1].i32 < 1 || a[2].i32 < 1 || a[1].i32 > 16384 || a[2].i32 > 16384)
        return GlueImportError("TargetCreate", "the size is outside 1 to 16384");
    if (strlen(name) > 127)
        return GlueImportError("TargetCreate", "the name is longer than 127 bytes");
    char log[170];
    strcpy(log, name);
    for (int n = 2; strcmp(name, "screen") != 0 && DdTargetExists(log); n++)
        sprintf(log, "%s#%d", name, n);
    if (strcmp(log, name) != 0 && s_aliasCount >= (int)(sizeof s_aliases / sizeof s_aliases[0]))
        return GlueImportError("TargetCreate", "too many targets");
    DdTargetCreate(log, a[1].i32, a[2].i32);
    bool known = false;
    for (int i = 0; i < s_aliasCount; i++)
        known = known || (strcmp(s_aliases[i].name, name) == 0 && strcmp(s_aliases[i].log, log) == 0);
    if (!known && s_aliasCount < (int)(sizeof s_aliases / sizeof s_aliases[0])) {
        strcpy(s_aliases[s_aliasCount].name, name);
        strcpy(s_aliases[s_aliasCount].log, log);
        s_aliasCount++;
    }
    return nullptr;
}

IMPORT(DisplayTargetFree)
{
    FLUSH();
    TEXT("TargetFree", 0, name);
    char log[170];
    strncpy(log, LogTarget(name), sizeof log - 1);
    log[sizeof log - 1] = '\0';
    DdTargetFree(log);
    for (int i = s_aliasCount - 1; i >= 0; i--) {
        if (strcmp(s_aliases[i].name, name) == 0 && strcmp(s_aliases[i].log, log) == 0) {
            memmove(&s_aliases[i], &s_aliases[i + 1], (size_t)(s_aliasCount - i - 1) * sizeof s_aliases[0]);
            s_aliasCount--;
            break;
        }
    }
    if (strcmp(log, s_target) == 0)
        s_target[0] = '\0';
    return nullptr;
}

IMPORT(DisplayTarget)
{
    FLUSH();
    TEXT("Target", 0, name);
    const char* error = Spelled("Target", name);
    if (error != nullptr)
        return error;
    if (strlen(name) >= sizeof s_target)
        return GlueImportError("Target", "the name is longer than 159 bytes");
    name = LogTarget(name);
    if (!DdTargetExists(name))
        return GlueImportError("Target", "no surface of that name has been made");
    DdTarget(name);
    strcpy(s_target, name);
    return nullptr;
}

IMPORT(DisplayClip)
{
    FLUSH();
    DdClip(a[0].i32, a[1].i32, a[2].i32, a[3].i32);
    return nullptr;
}

IMPORT(DisplayPicture)
{
    FLUSH();
    TEXT("Picture", 0, name);
    int width = a[1].i32;
    int height = a[2].i32;
    if (width < 1 || height < 1 || width > 16384 || height > 16384)
        return GlueImportError("Picture", "the size is outside 1 to 16384");
    RANGE("Picture", 6, (unsigned long long)width * height, "the pixels run past the module memory");
    DdPicture(name, width, height, a[3].i32, a[4].i32, a[5].i32, Memory() + (unsigned)a[6].i32);
    return nullptr;
}

IMPORT(DisplayPictureFromTarget)
{
    FLUSH();
    TEXT("PictureFromTarget", 0, name);
    TEXT("PictureFromTarget", 1, source);
    const char* from = LogTarget(source);
    if (!DdTargetExists(from))
        return GlueImportError("PictureFromTarget", "no surface of that name has been made");
    DdPictureFromTarget(name, from, a[2].i32, a[3].i32, a[4].i32, a[5].i32);
    return nullptr;
}

IMPORT(DisplayCursor)
{
    FLUSH();
    OPTIONAL("Cursor", 0, name);
    DdCursor(name, a[1].i32, a[2].i32);
    return nullptr;
}

IMPORT(DisplaySprite)
{
    FLUSH();
    TEXT("Sprite", 0, name);
    name = PictureName(name);
    DdSprite(name, a[1].i32, a[2].i32);
    return nullptr;
}

IMPORT(DisplaySpriteOpaque)
{
    FLUSH();
    TEXT("SpriteOpaque", 0, name);
    name = PictureName(name);
    DdSpriteOpaque(name, a[1].i32, a[2].i32);
    return nullptr;
}

IMPORT(DisplaySpriteBlend)
{
    FLUSH();
    TEXT("SpriteBlend", 0, name);
    name = PictureName(name);
    DdSpriteBlend(name, a[1].i32, a[2].i32);
    return nullptr;
}

IMPORT(DisplaySpriteGray)
{
    FLUSH();
    TEXT("SpriteGray", 0, name);
    name = PictureName(name);
    DdSpriteGray(name, a[1].i32, a[2].i32);
    return nullptr;
}

IMPORT(DisplaySpriteShadow)
{
    FLUSH();
    TEXT("SpriteShadow", 0, name);
    name = PictureName(name);
    DdSpriteShadow(name, a[1].i32, a[2].i32);
    return nullptr;
}

IMPORT(DisplaySpriteLit)
{
    FLUSH();
    TEXT("SpriteLit", 0, name);
    name = PictureName(name);
    DdSpriteLit(name, a[1].i32, a[2].i32, a[3].i32);
    return nullptr;
}

IMPORT(DisplaySpriteErase)
{
    FLUSH();
    TEXT("SpriteErase", 0, name);
    name = PictureName(name);
    DdSpriteErase(name, a[1].i32, a[2].i32, a[3].i32);
    return nullptr;
}

IMPORT(DisplayLens)
{
    FLUSH();
    TEXT("Lens", 0, name);
    name = PictureName(name);
    DdLens(name, a[1].i32, a[2].i32);
    return nullptr;
}

IMPORT(DisplayQuad)
{
    FLUSH();
    TEXT("Quad", 0, name);
    name = PictureName(name);
    RANGE("Quad", 1, 32, "the corners run past the module memory");
    if (a[2].i32 != 0)
        RANGE("Quad", 2, 32, "the source corners run past the module memory");
    DdQuad(name, (const int*)(Memory() + (unsigned)a[1].i32), a[2].i32 != 0 ? (const int*)(Memory() + (unsigned)a[2].i32) : nullptr);
    return nullptr;
}

IMPORT(DisplayBlit)
{
    FLUSH();
    TEXT("Blit", 0, name);
    DdBlit(LogTarget(name), a[1].i32, a[2].i32);
    return nullptr;
}

IMPORT(DisplayCopy)
{
    FLUSH();
    TEXT("Copy", 0, name);
    DdCopy(LogTarget(name), a[1].i32, a[2].i32, a[3].i32, a[4].i32, a[5].i32, a[6].i32);
    return nullptr;
}

IMPORT(DisplayClear)
{
    FLUSH();
    DdClear(a[0].i32);
    return nullptr;
}

IMPORT(DisplayFill)
{
    FLUSH();
    DdFill(a[0].i32, a[1].i32, a[2].i32, a[3].i32, a[4].i32);
    return nullptr;
}

IMPORT(DisplayFade)
{
    FLUSH();
    DdFade(a[0].i32, a[1].i32, a[2].i32, a[3].i32, a[4].i32);
    return nullptr;
}

IMPORT(DisplayGray)
{
    FLUSH();
    DdGray(a[0].i32, a[1].i32, a[2].i32, a[3].i32);
    return nullptr;
}

IMPORT(DisplayDither)
{
    FLUSH();
    DdDither(a[0].i32, a[1].i32, a[2].i32, a[3].i32, a[4].i32);
    return nullptr;
}

IMPORT(DisplayOutline)
{
    FLUSH();
    DdOutline(a[0].i32, a[1].i32, a[2].i32, a[3].i32, a[4].i32);
    return nullptr;
}

IMPORT(DisplayOutlineLit)
{
    FLUSH();
    DdOutlineLit(a[0].i32, a[1].i32, a[2].i32, a[3].i32, a[4].i32);
    return nullptr;
}

IMPORT(DisplayLine)
{
    FLUSH();
    DdLine(a[0].i32, a[1].i32, a[2].i32, a[3].i32, a[4].i32);
    return nullptr;
}

IMPORT(DisplayPixel)
{
    FLUSH();
    DdPixel(a[0].i32, a[1].i32, a[2].i32);
    return nullptr;
}

IMPORT(DisplayCircle)
{
    FLUSH();
    DdCircle(a[0].i32, a[1].i32, a[2].i32, a[3].i32);
    return nullptr;
}

IMPORT(DisplayCircleDashed)
{
    FLUSH();
    DdCircleDashed(a[0].i32, a[1].i32, a[2].i32, a[3].i32, a[4].i32, a[5].i32);
    return nullptr;
}

IMPORT(DisplayPolygon)
{
    FLUSH();
    int count = a[2].i32;
    if (count < 0)
        return GlueImportError("Polygon", "the count is below 0");
    if (count > 0)
        RANGE("Polygon", 1, (unsigned long long)count * 8, "the corners run past the module memory");
    DdPolygon(a[0].i32, count > 0 ? (const int*)(Memory() + (unsigned)a[1].i32) : nullptr, count);
    return nullptr;
}

IMPORT(DisplayText)
{
    FLUSH();
    TEXT("Text", 0, font);
    TEXT("Text", 6, text);
    static char plain[kMaxText];
    Unescape(text, plain, sizeof plain);
    DdText(font, a[1].i32, a[2].i32, a[3].i32, a[4].i32, a[5].i32, plain);
    return nullptr;
}

IMPORT(DisplayPixels)
{
    FLUSH();
    TEXT("Pixels", 2, name);
    name = PictureName(name);
    DdPixels(a[0].i32, a[1].i32, name);
    return nullptr;
}

IMPORT(DisplayTerrain)
{
    FLUSH();
    TEXT("Terrain", 0, map);
    DdTerrain(map, a[1].i32, a[2].i32, a[3].i32, a[4].i32, a[5].i32, a[6].i32);
    return nullptr;
}

const char* ModelLine(const char* import, const char* kind, wasmtime_val_raw_t* a, char* line, unsigned cap)
{
    RANGE(import, 0, sizeof(DisplayModelItem), "the item runs past the module memory");
    DisplayModelItem item;
    memcpy(&item, Memory() + (unsigned)a[0].i32, sizeof item);
    unsigned typeAddress = (unsigned)(size_t)item.type;
    unsigned modelAddress = (unsigned)(size_t)item.model;
    unsigned piecesAddress = (unsigned)(size_t)item.pieces;
    wasmtime_val_raw_t b[3];
    b[0].i32 = (int)typeAddress;
    b[1].i32 = (int)modelAddress;
    b[2].i32 = (int)piecesAddress;
    const char* type = nullptr;
    const char* model = nullptr;
    const char* error = Text(import, b, 0, &type);
    if (error == nullptr)
        error = Text(import, b, 1, &model);
    if (error == nullptr)
        error = Spelled(import, type);
    if (error == nullptr)
        error = Spelled(import, model);
    if (error != nullptr)
        return error;
    if (type == nullptr || model == nullptr)
        return GlueImportError(import, "a name is missing");
    if (strlen(type) + strlen(model) + 640 > cap)
        return GlueImportError(import, "the type and model names are longer than the host's line allows");
    if (item.pieceCount < 0 || item.pieceCount > kMaxPieces)
        return GlueImportError(import, "the piece count is outside 0 to 512");
    if (item.pieceCount > 0) {
        error = Range(import, b, 2, (unsigned long long)item.pieceCount * sizeof(DisplayModelPiece), "the pieces run past the module memory");
        if (error != nullptr)
            return error;
    }
    if (s_target[0] == '\0' || !DdTargetExists(s_target))
        return GlueImportError(import, "no target is set");
    char draw[16];
    int drawAt = 0;
    static const char letters[12] = { 's', 'm', 't', 'z', 'u', 'n', 'h', 'v', 'r', 'p', 'l', 'a' };
    if ((item.draw & ~4095) != 0)
        return GlueImportError(import, "draw has a bit that is not a DisplayModelDraw");
    for (int bit = 0; bit < 12; bit++)
        if ((item.draw & (1 << bit)) != 0)
            draw[drawAt++] = letters[bit];
    if (drawAt == 0)
        draw[drawAt++] = '-';
    draw[drawAt] = '\0';
    char cache;
    if (item.cache == DISPLAY_MODEL_CACHE_NONE)
        cache = '-';
    else if (item.cache == DISPLAY_MODEL_CACHE_FRESH)
        cache = 'n';
    else if (item.cache == DISPLAY_MODEL_CACHE_KEPT)
        cache = 'k';
    else
        return GlueImportError(import, "the cache is not a DisplayModelCache");
    char key[24];
    if (item.keyKind == DISPLAY_MODEL_KEY_UNIT)
        sprintf(key, "%d", item.keyNumber);
    else if (item.keyKind == DISPLAY_MODEL_KEY_FEATURE)
        sprintf(key, "f%d", item.keyNumber);
    else
        return GlueImportError(import, "the key is not a DisplayModelKey");
    int clip[4];
    DdGetClip(clip);
    unsigned bits[7];
    memcpy(&bits[0], &item.build, 4);
    memcpy(&bits[1], &item.light[0], 4);
    memcpy(&bits[2], &item.light[1], 4);
    memcpy(&bits[3], &item.light[2], 4);
    unsigned n = (unsigned)sprintf(line, "%s %s %d %d %d %d %s %s %d %d %d %d %d %d %d %d %d %08x %d %08x,%08x,%08x %s %c %s", kind, s_target, clip[0],
                                   clip[1], clip[2], clip[3], type[0] != '\0' ? type : "-", model[0] != '\0' ? model : "-", item.x, item.y,
                                   item.wx, item.wy, item.wz, item.ax, item.ay, item.az, item.colour, bits[0], item.cloak, bits[1], bits[2], bits[3], key,
                                   cache, draw);
    const DisplayModelPiece* pieces = (const DisplayModelPiece*)(Memory() + piecesAddress);
    for (int i = 0; i < item.pieceCount; i++) {
        const DisplayModelPiece& p = pieces[i];
        if (memchr(p.name, 0, sizeof p.name) == nullptr)
            return GlueImportError(import, "a piece name is not ended by a 0 in its 32 bytes");
        error = Spelled(import, p.name);
        if (error != nullptr)
            return error;
        if (n + 160 > cap)
            return GlueImportError(import, "the item is longer than the host's line");
        n += (unsigned)sprintf(line + n, " %s,%d,%d,%d,%d,%d,%d,%d", p.name[0] != '\0' ? p.name : "-", p.flags, p.turnX, p.turnY, p.turnZ, p.moveX,
                               p.moveY, p.moveZ);
    }
    return nullptr;
}

IMPORT(DisplayModel)
{
    static char line[1 << 16];
    const char* error = ModelLine("Model", "model", a, line, sizeof line);
    if (error != nullptr)
        return error;
    DdModelLine(line);
    return nullptr;
}

IMPORT(DisplayCargo)
{
    static char line[1 << 16];
    const char* error = ModelLine("Cargo", "cargo", a, line, sizeof line);
    if (error != nullptr)
        return error;
    DdCargoLine(line);
    return nullptr;
}

IMPORT(DisplayProjectile)
{
    FLUSH();
    TEXT("Projectile", 0, piece);
    DdProjectile(piece, a[1].i32, a[2].i32, a[3].i32, a[4].i32, a[5].i32, a[6].i32, a[7].i32);
    return nullptr;
}

IMPORT(DisplayDebris)
{
    FLUSH();
    TEXT("Debris", 0, piece);
    DdDebris(piece, a[1].i32, a[2].i32, a[3].i32, a[4].i32, a[5].i32, a[6].i32, a[7].i32);
    return nullptr;
}

IMPORT(DisplayShard)
{
    FLUSH();
    OPTIONAL("Shard", 0, picture);
    RANGE("Shard", 8, 96, "the corners run past the module memory");
    DdShard(picture, a[1].i32, a[2].i32, a[3].i32, a[4].i32, a[5].i32, a[6].i32, a[7].i32, (const int*)(Memory() + (unsigned)a[8].i32));
    return nullptr;
}

IMPORT(SoundPlay)
{
    SOUNDNAME("Play", 0, name);
    PhSoundPlay(name, a[1].i32, a[2].i32, a[3].i32, a[4].i32, a[5].i32);
    return nullptr;
}

IMPORT(SoundLoop)
{
    SOUNDNAME("Loop", 0, name);
    PhSoundLoop(name, a[1].i32, a[2].i32, a[3].i32, a[4].i32, a[5].i32);
    return nullptr;
}

IMPORT(SoundPlayFile)
{
    SOUNDNAME("PlayFile", 0, name);
    PhSoundPlayFile(name, a[1].i32);
    return nullptr;
}

IMPORT(SoundWav)
{
    SOUNDNAME("Wav", 0, name);
    PhSoundWav(name);
    return nullptr;
}

IMPORT(SoundWavLoop)
{
    SOUNDNAME("WavLoop", 0, name);
    PhSoundWavLoop(name);
    return nullptr;
}

IMPORT(SoundWavFile)
{
    SOUNDNAME("WavFile", 0, name);
    PhSoundWavFile(name);
    return nullptr;
}

IMPORT(SoundStopAll)
{
    (void)a;
    PhSoundStopAll();
    return nullptr;
}

IMPORT(SoundStopStream)
{
    (void)a;
    PhSoundStopStream();
    return nullptr;
}

IMPORT(MusicTrackCount)
{
    a[0].i32 = PhMusicTrackCount();
    return nullptr;
}

IMPORT(MusicPlaying)
{
    a[0].i32 = PhMusicPlaying();
    return nullptr;
}

IMPORT(MusicSetCategory)
{
    if (!PhMusicSetCategory(a[0].i32, a[1].i32))
        return GlueImportError("SetCategory", "a music category is outside 0 to 4");
    return nullptr;
}

IMPORT(MusicPlayTrack)
{
    if (!PhMusicPlayTrack(a[0].i32))
        return GlueImportError("PlayTrack", "a music track is outside 1 to the track count");
    return nullptr;
}

IMPORT(MusicStartNarration)
{
    SOUNDNAME("StartNarration", 0, name);
    PhMusicStartNarration(name);
    return nullptr;
}

IMPORT(MusicStopMusic)
{
    (void)a;
    PhMusicStop();
    return nullptr;
}

IMPORT(MusicPauseMusic)
{
    (void)a;
    PhMusicPause();
    return nullptr;
}

IMPORT(MusicResumeMusic)
{
    (void)a;
    PhMusicResume();
    return nullptr;
}

IMPORT(MusicSetMusicVolume)
{
    if (!PhMusicSetVolume(a[0].i32))
        return GlueImportError("SetMusicVolume", "a music volume is outside 0 to 64");
    return nullptr;
}

IMPORT(InterfaceScroll)
{
    PhInterfaceScroll(a[0].i32, a[1].i32, a[2].i32);
    return nullptr;
}

IMPORT(InterfaceView)
{
    PhInterfaceView(a[0].i32, a[1].i32);
    return nullptr;
}

const char* Units(const char* import, wasmtime_val_raw_t* a, int countSlot, int unitsSlot, const int** units)
{
    int count = a[countSlot].i32;
    if (count < 0 || count > kMaxUnits)
        return GlueImportError(import, "the count is outside 0 to 8192");
    *units = nullptr;
    if (count == 0)
        return nullptr;
    const char* error = Range(import, a, unitsSlot, (unsigned long long)count * 4, "the units run past the module memory");
    if (error == nullptr)
        *units = (const int*)(Memory() + (unsigned)a[unitsSlot].i32);
    return error;
}

IMPORT(InterfaceSelect)
{
    const int* units = nullptr;
    const char* error = Units("Select", a, 0, 1, &units);
    if (error != nullptr)
        return error;
    PhInterfaceSelect(a[0].i32, units);
    return nullptr;
}

IMPORT(InterfaceGroup)
{
    const int* units = nullptr;
    const char* error = Units("Group", a, 1, 2, &units);
    if (error != nullptr)
        return error;
    PhInterfaceGroup(a[0].i32, a[1].i32, units);
    return nullptr;
}

IMPORT(InterfaceGroupsel)
{
    const int* units = nullptr;
    const char* error = Units("Groupsel", a, 1, 2, &units);
    if (error != nullptr)
        return error;
    PhInterfaceGroupsel(a[0].i32, a[1].i32, units);
    return nullptr;
}

IMPORT(InterfacePause)
{
    PhInterfacePause(a[0].i32);
    return nullptr;
}

IMPORT(InterfaceSpeed)
{
    PhInterfaceSpeed(a[0].i32);
    return nullptr;
}

IMPORT(InterfaceRestoreSpeed)
{
    PhInterfaceRestoreSpeed(a[0].i32);
    return nullptr;
}

IMPORT(InterfaceLeaveMatch)
{
    PhInterfaceLeaveMatch();
    return nullptr;
}

IMPORT(InterfaceGraphicsRuntimeTooOld)
{
    a[0].i32 = PhInterfaceGraphicsRuntimeTooOld();
    return nullptr;
}

IMPORT(InterfaceConsole)
{
    TEXT("Console", 0, line);
    PhInterfaceConsole(line);
    return nullptr;
}

const char* MatchText(unsigned address, int optional, const char** out)
{
    *out = nullptr;
    if (address == 0 && optional)
        return nullptr;
    if (!GlueInMemory(address))
        return GlueImportError("StartMatch", "a string of the match is outside the module memory");
    unsigned available = ModulesMemory()->size - address;
    unsigned scan = available < kMaxText ? available : kMaxText;
    const char* p = (const char*)Memory() + address;
    if (memchr(p, 0, scan) == nullptr)
        return GlueImportError("StartMatch", available < kMaxText ? "a string runs past the module memory" : "a string is longer than 65536 bytes");
    *out = p;
    return nullptr;
}

IMPORT(InterfaceStartMatch)
{
    RANGE("StartMatch", 0, sizeof(PresentationMatch), "the match runs past the module memory");
    PresentationMatch match;
    memcpy(&match, Memory() + (unsigned)a[0].i32, sizeof match);
    const char* error = MatchText((unsigned)(size_t)match.campaign, 1, &match.campaign);
    if (error == nullptr)
        error = MatchText((unsigned)(size_t)match.map, 1, &match.map);
    for (int i = 0; error == nullptr && i < PRESENTATION_MAX_PLAYERS; i++) {
        if (match.players[i].controller == PRESENTATION_CONTROLLER_OPEN)
            match.players[i].side = nullptr;
        else
            error = MatchText((unsigned)(size_t)match.players[i].side, 1, &match.players[i].side);
    }
    if (error != nullptr)
        return error;
    a[0].i32 = PhInterfaceStartMatch(&match);
    return nullptr;
}

IMPORT(CommandsSend)
{
    GLUE_NEED("Send", 0);
    unsigned address = (unsigned)a[0].i32;
    unsigned size = (unsigned)a[1].i32;
    if (size > ModulesMemory()->size - address)
        return GlueImportError("Send", "the event runs past the module memory");
    return PhCommandSend(Memory() + address, size);
}

const char* ReleaseAll()
{
    for (unsigned i = 0; i < kHandleLimit; i++) {
        if (s_handles[i] != nullptr)
            g_seams.files->Close((FileHandle*)s_handles[i]);
        s_handles[i] = nullptr;
    }
    for (unsigned i = 0; i < kSearchLimit; i++) {
        if (s_searches[i] != 0)
            g_seams.files->FindClose(s_searches[i]);
        s_searches[i] = 0;
    }
    return nullptr;
}

const char* HandleError(const char* import, unsigned handle, FileHandle** file)
{
    if (handle == 0) {
        sprintf(s_text, "import %s: null handle", import);
        return s_text;
    }
    if (handle > kHandleLimit || s_handles[handle - 1] == nullptr) {
        sprintf(s_text, "import %s: unknown handle %u", import, handle);
        return s_text;
    }
    *file = (FileHandle*)s_handles[handle - 1];
    return nullptr;
}

IMPORT(FilesOpenRead)
{
    TEXT("OpenRead", 0, path);
    FileHandle* file = g_seams.files->OpenRead(path);
    if (file == nullptr) {
        a[0].i32 = 0;
        return nullptr;
    }
    for (unsigned i = 0; i < kHandleLimit; i++) {
        if (s_handles[i] == nullptr) {
            s_handles[i] = file;
            a[0].i32 = (int)(i + 1);
            return nullptr;
        }
    }
    g_seams.files->Close(file);
    return GlueImportError("OpenRead", "the handle table is full");
}

IMPORT(FilesClose)
{
    FileHandle* file;
    unsigned handle = (unsigned)a[0].i32;
    const char* error = HandleError("Close", handle, &file);
    if (error != nullptr)
        return error;
    s_handles[handle - 1] = nullptr;
    a[0].i32 = g_seams.files->Close(file);
    return nullptr;
}

IMPORT(FilesSeek)
{
    FileHandle* file;
    const char* error = HandleError("Seek", (unsigned)a[0].i32, &file);
    if (error != nullptr)
        return error;
    a[0].i32 = g_seams.files->Seek(file, a[1].i32);
    return nullptr;
}

IMPORT(FilesTell)
{
    FileHandle* file;
    const char* error = HandleError("Tell", (unsigned)a[0].i32, &file);
    if (error != nullptr)
        return error;
    a[0].i32 = g_seams.files->Tell(file);
    return nullptr;
}

const char* Buffer(const char* import, wasmtime_val_raw_t* a, int slot, int sizeSlot)
{
    if (!GlueInMemory((unsigned)a[slot].i32))
        return PointerError(import, slot);
    if (a[sizeSlot].i32 < 1)
        return GlueImportError(import, "the buffer size is below 1");
    if ((unsigned)a[sizeSlot].i32 > ModulesMemory()->size - (unsigned)a[slot].i32)
        return GlueImportError(import, "the buffer runs past the module memory");
    return nullptr;
}

IMPORT(FilesRead)
{
    FileHandle* file;
    const char* error = HandleError("Read", (unsigned)a[0].i32, &file);
    if (error == nullptr)
        error = Buffer("Read", a, 1, 2);
    if (error != nullptr)
        return error;
    a[0].i32 = g_seams.files->Read(file, Memory() + (unsigned)a[1].i32, a[2].i32);
    return nullptr;
}

IMPORT(FilesLength)
{
    FileHandle* file;
    const char* error = HandleError("Length", (unsigned)a[0].i32, &file);
    if (error != nullptr)
        return error;
    a[0].i32 = g_seams.files->Length(file);
    return nullptr;
}

IMPORT(FilesLengthByName)
{
    TEXT("LengthByName", 0, name);
    a[0].i32 = g_seams.files->LengthByName(name);
    return nullptr;
}

IMPORT(FilesReadAt)
{
    TEXT("ReadAt", 0, name);
    const char* error = Buffer("ReadAt", a, 1, 3);
    if (error != nullptr)
        return error;
    unsigned char* buffer = Memory() + (unsigned)a[1].i32;
    void* result = g_seams.files->ReadAt(name, buffer, a[2].i32, (unsigned)a[3].i32);
    if (result != nullptr && result != buffer)
        return GlueImportError("ReadAt", "returned a buffer other than the one it was given");
    a[0].i32 = result == nullptr ? 0 : a[1].i32;
    return nullptr;
}

IMPORT(FilesMatchWildcard)
{
    TEXT("MatchWildcard", 0, text);
    TEXT("MatchWildcard", 1, pattern);
    a[0].i32 = g_seams.files->MatchWildcard(text, pattern);
    return nullptr;
}

IMPORT(FilesFindFirst)
{
    TEXT("FindFirst", 0, path);
    RANGE("FindFirst", 1, sizeof(_finddata_t), "the find data runs past the module memory");
    if (strlen(path) > 255)
        return GlueImportError("FindFirst", "the path is longer than 255 bytes");
    if (a[2].i32 < -1)
        return GlueImportError("FindFirst", "the state is below -1");
    int search = g_seams.files->FindFirst(path, Memory() + (unsigned)a[1].i32, a[2].i32, (char)a[3].i32);
    if (search == -1) {
        a[0].i32 = -1;
        return nullptr;
    }
    for (unsigned i = 0; i < kSearchLimit; i++) {
        if (s_searches[i] == 0) {
            s_searches[i] = search;
            a[0].i32 = (int)(i + 1);
            return nullptr;
        }
    }
    g_seams.files->FindClose(search);
    return GlueImportError("FindFirst", "the search table is full");
}

const char* SearchError(const char* import, int handle, int* native)
{
    if (handle < 1 || handle > (int)kSearchLimit || s_searches[handle - 1] == 0) {
        sprintf(s_text, "import %s: unknown handle %d", import, handle);
        return s_text;
    }
    *native = s_searches[handle - 1];
    return nullptr;
}

IMPORT(FilesFindNext)
{
    int native;
    const char* error = SearchError("FindNext", a[0].i32, &native);
    if (error == nullptr)
        error = Range("FindNext", a, 1, sizeof(_finddata_t), "the find data runs past the module memory");
    if (error != nullptr)
        return error;
    a[0].i32 = g_seams.files->FindNext(native, Memory() + (unsigned)a[1].i32);
    return nullptr;
}

IMPORT(FilesFindClose)
{
    int native;
    int handle = a[0].i32;
    const char* error = SearchError("FindClose", handle, &native);
    if (error != nullptr)
        return error;
    s_searches[handle - 1] = 0;
    a[0].i32 = g_seams.files->FindClose(native);
    return nullptr;
}

IMPORT(FilesCountDirectoryEntries)
{
    TEXT("CountDirectoryEntries", 0, path);
    if (strlen(path) > 255)
        return GlueImportError("CountDirectoryEntries", "the path is longer than 255 bytes");
    a[0].i32 = g_seams.files->CountDirectoryEntries(path, a[1].i32);
    return nullptr;
}

const GlueImport kImports[] = {
    {"display", "FrameBegin", "iii>", DisplayFrameBegin},
    {"display", "FrameEnd", ">", DisplayFrameEnd},
    {"display", "Palette", "i>", DisplayPalette},
    {"display", "TargetCreate", "iii>", DisplayTargetCreate},
    {"display", "TargetFree", "i>", DisplayTargetFree},
    {"display", "Target", "i>", DisplayTarget},
    {"display", "Clip", "iiii>", DisplayClip},
    {"display", "Picture", "iiiiiii>", DisplayPicture},
    {"display", "Cursor", "iii>", DisplayCursor},
    {"display", "Sprite", "iii>", DisplaySprite},
    {"display", "SpriteOpaque", "iii>", DisplaySpriteOpaque},
    {"display", "SpriteBlend", "iii>", DisplaySpriteBlend},
    {"display", "SpriteGray", "iii>", DisplaySpriteGray},
    {"display", "SpriteShadow", "iii>", DisplaySpriteShadow},
    {"display", "SpriteLit", "iiii>", DisplaySpriteLit},
    {"display", "SpriteErase", "iiii>", DisplaySpriteErase},
    {"display", "Lens", "iii>", DisplayLens},
    {"display", "Quad", "iii>", DisplayQuad},
    {"display", "Blit", "iii>", DisplayBlit},
    {"display", "Copy", "iiiiiii>", DisplayCopy},
    {"display", "Clear", "i>", DisplayClear},
    {"display", "Fill", "iiiii>", DisplayFill},
    {"display", "Fade", "iiiii>", DisplayFade},
    {"display", "Gray", "iiii>", DisplayGray},
    {"display", "Dither", "iiiii>", DisplayDither},
    {"display", "Outline", "iiiii>", DisplayOutline},
    {"display", "OutlineLit", "iiiii>", DisplayOutlineLit},
    {"display", "Line", "iiiii>", DisplayLine},
    {"display", "Pixel", "iii>", DisplayPixel},
    {"display", "Circle", "iiii>", DisplayCircle},
    {"display", "CircleDashed", "iiiiii>", DisplayCircleDashed},
    {"display", "Polygon", "iii>", DisplayPolygon},
    {"display", "Text", "iiiiiii>", DisplayText},
    {"display", "Pixels", "iii>", DisplayPixels},
    {"display", "Terrain", "iiiiiii>", DisplayTerrain},
    {"display", "Model", "i>", DisplayModel},
    {"display", "Cargo", "i>", DisplayCargo},
    {"display", "Projectile", "iiiiiiii>", DisplayProjectile},
    {"display", "Debris", "iiiiiiii>", DisplayDebris},
    {"display", "Shard", "iiiiiiiii>", DisplayShard},
    {"display", "PictureFromTarget", "iiiiii>", DisplayPictureFromTarget},
    {"sound", "Play", "iiiiii>", SoundPlay},
    {"sound", "Loop", "iiiiii>", SoundLoop},
    {"sound", "PlayFile", "ii>", SoundPlayFile},
    {"sound", "Wav", "i>", SoundWav},
    {"sound", "WavLoop", "i>", SoundWavLoop},
    {"sound", "WavFile", "i>", SoundWavFile},
    {"sound", "StopAll", ">", SoundStopAll},
    {"sound", "StopStream", ">", SoundStopStream},
    {"interface", "Scroll", "iii>", InterfaceScroll},
    {"interface", "View", "ii>", InterfaceView},
    {"interface", "Select", "ii>", InterfaceSelect},
    {"interface", "Group", "iii>", InterfaceGroup},
    {"interface", "Groupsel", "iii>", InterfaceGroupsel},
    {"interface", "Pause", "i>", InterfacePause},
    {"interface", "Console", "i>", InterfaceConsole},
    {"interface", "StartMatch", "i>i", InterfaceStartMatch},
    {"interface", "Speed", "i>", InterfaceSpeed},
    {"interface", "RestoreSpeed", "i>", InterfaceRestoreSpeed},
    {"interface", "LeaveMatch", ">", InterfaceLeaveMatch},
    {"interface", "GraphicsRuntimeTooOld", ">i", InterfaceGraphicsRuntimeTooOld},
    {"commands", "Send", "ii>", CommandsSend},
    {"music", "TrackCount", ">i", MusicTrackCount},
    {"music", "Playing", ">i", MusicPlaying},
    {"music", "SetCategory", "ii>", MusicSetCategory},
    {"music", "PlayTrack", "i>", MusicPlayTrack},
    {"music", "StartNarration", "i>", MusicStartNarration},
    {"music", "StopMusic", ">", MusicStopMusic},
    {"music", "PauseMusic", ">", MusicPauseMusic},
    {"music", "ResumeMusic", ">", MusicResumeMusic},
    {"music", "SetMusicVolume", "i>", MusicSetMusicVolume},
    {"files", "OpenRead", "i>i", FilesOpenRead},
    {"files", "Close", "i>i", FilesClose},
    {"files", "Seek", "ii>i", FilesSeek},
    {"files", "Tell", "i>i", FilesTell},
    {"files", "Read", "iii>i", FilesRead},
    {"files", "Length", "i>i", FilesLength},
    {"files", "LengthByName", "i>i", FilesLengthByName},
    {"files", "ReadAt", "iiii>i", FilesReadAt},
    {"files", "MatchWildcard", "ii>i", FilesMatchWildcard},
    {"files", "FindFirst", "iiii>i", FilesFindFirst},
    {"files", "FindNext", "ii>i", FilesFindNext},
    {"files", "FindClose", "i>i", FilesFindClose},
    {"files", "CountDirectoryEntries", "ii>i", FilesCountDirectoryEntries},
};

const unsigned kImportCount = sizeof kImports / sizeof kImports[0];

bool SameName(const char* want, const char* have, size_t size)
{
    return strlen(want) == size && memcmp(want, have, size) == 0;
}

int __cdecl Listed(void*, const char* group, size_t groupSize, const char* name, size_t nameSize)
{
    for (unsigned i = 0; i < kImportCount; i++)
        if (SameName(kImports[i].module, group, groupSize) && SameName(kImports[i].name, name, nameSize))
            return 1;
    return 0;
}

const char* s_refused;

const char* Refused(const char* error)
{
    s_refused = error;
    return error;
}

void WriteHostFile(const char* name, const char* text)
{
    FILE* file = fopen(name, "wb");
    if (file == nullptr)
        return;
    fputs(text, file);
    fclose(file);
}

void OneLine(char* text)
{
    for (; *text != '\0'; text++)
        if ((unsigned char)*text < 0x20)
            *text = ' ';
}

const char* RunImportAt(size_t index, wasmtime_val_raw_t* a)
{
    if (s_feed.readingFuel)
        return "presentation: no import runs while the fuel is read";
    const GlueImport& import = kImports[index];
    jmp_buf refuse;
    DdRefuseSet(&refuse);
    if (setjmp(refuse) != 0) {
        DdRefuseSet(nullptr);
        return Refused(GlueImportError(import.name, DdRefusal()));
    }
    const char* error = import.function(a);
    DdRefuseSet(nullptr);
    return Refused(error);
}

const char* __cdecl RunImport(void* user, wasmtime_val_raw_t* a)
{
    return RunImportAt((size_t)user, a);
}

char s_error[400];

const char* Fail(const char* what)
{
    sprintf(s_error, "%s: %s", kName, what);
    return s_error;
}

int FuelSet()
{
    wasmtime_val_raw_t a[1];
    a[0].i64 = s_feed.budget;
    return wl_call(s_feed.loader, s_feed.module, &s_feed.fuelSet, a, 1);
}

int Enter(const wasmtime_func_t* func, wasmtime_val_raw_t* a, size_t count)
{
    s_refused = nullptr;
    s_feed.inCall = 1;
    int ok = FuelSet() && wl_call(s_feed.loader, s_feed.module, func, a, count);
    s_feed.inCall = 0;
    ReleaseAll();
    return ok;
}

bool SameBytes(const unsigned char* a, const unsigned char* b, size_t n)
{
    for (size_t i = 0; i < n; i++) {
        if (a[i] != b[i])
            return false;
    }
    return true;
}

const char* Begin(void*, const PresentationFrameInput* input)
{
    const ModuleMemory* memory = ModulesMemory();
    wasmtime_val_raw_t a[1];
    s_feed.begun++;
    if (!s_feed.loaded) {
        s_feed.loaded = 1;
        unsigned at = memory->scratch;
        unsigned long long bitsBytes = (unsigned long long)s_feed.loadRecord.pageBitCount * sizeof(PresentationPageBits);
        if (sizeof s_feed.loadRecord + bitsBytes > memory->scratchSize) {
            sprintf(s_error, "%s: the load record and its page bits take more than the scratch area's %u bytes", kName, memory->scratchSize);
            return s_error;
        }
        unsigned bitsAt = at + (unsigned)sizeof s_feed.loadRecord;
        memcpy(memory->base + bitsAt, s_feed.pageBits, (size_t)bitsBytes);
        s_feed.loadRecord.pageBits = s_feed.loadRecord.pageBitCount != 0 ? (const PresentationPageBits*)(size_t)bitsAt : nullptr;
        memcpy(memory->base + at, &s_feed.loadRecord, sizeof s_feed.loadRecord);
        a[0].i32 = (int)at;
        if (!Enter(&s_feed.load, a, 1))
            return Fail("Load did not return");
        if (a[0].i32 != 0) {
            sprintf(s_error, "%s: Load returned %d", kName, a[0].i32);
            return s_error;
        }
    }
    unsigned long long radarBytes = 0;
    for (int i = 0; i < input->radarCount; i++)
        radarBytes += (unsigned)input->radar[i].size;
    unsigned long long need = sizeof(PresentationFrameInput) + (unsigned long long)input->inputCount * sizeof(PresentationInputEvent)
        + (unsigned long long)input->eventCount * sizeof(PresentationEvent)
        + (unsigned long long)input->radarCount * sizeof(PresentationRadar) + radarBytes
        + (unsigned long long)input->poseCount * sizeof(PresentationPose);
    if (need > memory->scratchSize) {
        sprintf(s_error, "%s: frame %d: the input arrays take %I64u bytes and the scratch area holds %u", kName, input->frame, need, memory->scratchSize);
        char line[480];
        sprintf(line, "testpresent: frame %u: %s", s_feed.begun, s_error);
        WriteHostFile("failure.txt", line);
        return s_error;
    }
    unsigned at = memory->scratch;
    unsigned inputsAt = at + (unsigned)sizeof(PresentationFrameInput);
    unsigned eventsAt = inputsAt + (unsigned)input->inputCount * (unsigned)sizeof(PresentationInputEvent);
    unsigned radarAt = eventsAt + (unsigned)input->eventCount * (unsigned)sizeof(PresentationEvent);
    unsigned posesAt = radarAt + (unsigned)input->radarCount * (unsigned)sizeof(PresentationRadar);
    unsigned bytesAt = posesAt + (unsigned)input->poseCount * (unsigned)sizeof(PresentationPose);
    memcpy(memory->base + posesAt, input->poses, (size_t)input->poseCount * sizeof(PresentationPose));
    memcpy(memory->base + inputsAt, input->inputs, (size_t)input->inputCount * sizeof(PresentationInputEvent));
    memcpy(memory->base + eventsAt, input->events, (size_t)input->eventCount * sizeof(PresentationEvent));
    for (int i = 0; i < input->radarCount; i++) {
        const PresentationRadar* r = &input->radar[i];
        int entry[4] = { r->tick, r->kind, r->size, (int)bytesAt };
        memcpy(memory->base + radarAt + (unsigned)i * sizeof entry, entry, sizeof entry);
        memcpy(memory->base + bytesAt, r->bytes, (size_t)r->size);
        bytesAt += (unsigned)r->size;
    }
    int record[14] = { input->frame, input->tick, input->steps, input->inputCount, (int)inputsAt, input->eventCount, (int)eventsAt, 0,
                       input->matchEvent, input->radarCount, (int)radarAt, input->poseCount, (int)posesAt, input->frameTime };
    static_assert(sizeof record == sizeof(PresentationFrameInput) && sizeof(PresentationRadar) == 16 && sizeof(PresentationPose) == 16,
                  "the module's frame input layout");
    if (input->view != nullptr) {
        unsigned char* region = memory->base + s_feed.viewBase;
        if (!SameBytes(region, reinterpret_cast<const unsigned char*>(input->view), sizeof(PlayerView)))
            memcpy(region, input->view, sizeof(PlayerView));
        record[7] = (int)s_feed.viewBase;
    }
    memcpy(memory->base + at, record, sizeof record);
    s_feed.began = 0;
    s_feed.ended = 0;
    a[0].i32 = (int)at;
    if (!Enter(&s_feed.frame, a, 1))
        return Fail("Frame did not return");
    s_feed.done = a[0].i32 != 0;
    return nullptr;
}

const char* End(void*)
{
    if (s_feed.began != 1 || s_feed.ended != 1) {
        sprintf(s_error, "%s: Frame made %d display FrameBegin and %d FrameEnd calls, and a frame makes one of each", kName, s_feed.began, s_feed.ended);
        return s_error;
    }
    return s_feed.done ? PhFeedDone() : nullptr;
}

const char* Finish(void*)
{
    if (s_feed.loaded) {
        wasmtime_val_raw_t a[1];
        a[0].i32 = 0;
        if (!Enter(&s_feed.shutdown, a, 0))
            return Fail("Shutdown did not return");
    }
    return nullptr;
}

void Close(void*)
{
}

}

int __stdcall PresentationGlueOutOfFuel(unsigned* budget)
{
    if (!s_feed.inCall)
        return 0;
    WriteHostFile("refusal.txt", s_refused != nullptr ? s_refused : "trap: the module trapped");
    wasmtime_val_raw_t a[1];
    a[0].i64 = 0;
    s_feed.readingFuel = 1;
    int read = wl_call(s_feed.loader, s_feed.module, &s_feed.fuelGet, a, 1);
    s_feed.readingFuel = 0;
    if (!read || a[0].i64 >= 0)
        return 0;
    WriteHostFile("refusal.txt", "fuel: the module ran out of fuel");
    *budget = (unsigned)s_feed.budget;
    return 1;
}

int __stdcall PresentationGlueReadingFuel(void)
{
    return s_feed.readingFuel;
}

void __stdcall PresentationGlueOneLine(char* text)
{
    OneLine(text);
}

int __stdcall PresentationGlueTakeImport(const char* module, const char* name, wasmtime_val_raw_t* a, const char** error)
{
    if (!s_feed.inCall)
        return 0;
    for (unsigned i = 0; i < kImportCount; i++) {
        if (strcmp(kImports[i].module, module) == 0 && strcmp(kImports[i].name, name) == 0) {
            *error = RunImportAt(i, a);
            return 1;
        }
    }
    return 0;
}

PhFeed* PresentationModuleFeedOpen(const char* file, const PhHeader* header, const char** error)
{
    wl_loader* loader = ModulesLoader();
    char text[700];
    if (loader == nullptr) {
        *error = "-testmodule needs the WASM modules: run without -modules=native";
        return nullptr;
    }
    FILE* in = fopen(file, "rb");
    if (in == nullptr) {
        sprintf(s_error, "cannot open the module %s", file);
        *error = s_error;
        return nullptr;
    }
    fseek(in, 0, SEEK_END);
    long length = ftell(in);
    fseek(in, 0, SEEK_SET);
    unsigned char* bytes = length > 0 ? (unsigned char*)malloc((size_t)length) : nullptr;
    if (bytes == nullptr || fread(bytes, 1, (size_t)length, in) != (size_t)length) {
        fclose(in);
        free(bytes);
        sprintf(s_error, "cannot read the module %s", file);
        *error = s_error;
        return nullptr;
    }
    fclose(in);
    GlueSetImportTake(PresentationGlueTakeImport);
    for (unsigned i = 0; i < kImportCount; i++) {
        const char* shared = wl_import_signature(loader, kImports[i].module, kImports[i].name);
        if (shared != nullptr) {
            if (strcmp(shared, kImports[i].signature) != 0) {
                sprintf(text, "%s: import %s.%s is defined with another signature", kName, kImports[i].module, kImports[i].name);
                ModulesFatal(text);
            }
            continue;
        }
        if (!wl_define_import(loader, kImports[i].module, kImports[i].name, kImports[i].signature, RunImport, (void*)(size_t)i)) {
            sprintf(text, "%s: %s", kName, wl_error(loader));
            ModulesFatal(text);
        }
    }
    int unlisted = 0;
    wl_module* module = wl_load_module_listed(loader, kName, bytes, (size_t)length, Listed, nullptr, &unlisted);
    free(bytes);
    if (module == nullptr) {
        if (unlisted)
            WriteHostFile("refusal.txt", "load: the module has an import the interface does not list");
        else if (s_refused != nullptr)
            WriteHostFile("refusal.txt", s_refused);
        sprintf(text, "%s: %s", kName, wl_error(loader));
        OneLine(text);
        ModulesFatal(text);
    }
    memset(&s_feed, 0, sizeof s_feed);
    s_aliasCount = 0;
    s_feed.loader = loader;
    s_feed.module = module;
    const wl_layout* layout = wl_get_layout(loader);
    if (!layout->has_view || layout->view_size < sizeof(PlayerView)) {
        *error = "the manifest has no view region that holds a PlayerView";
        return nullptr;
    }
    s_feed.viewBase = layout->view_base;
    long budget = 0;
    s_feed.budget = wl_module_int(loader, kName, "fuel_budget", &budget) && budget > 0 ? budget : kLargestBudget;
    if (!wl_export_func(loader, module, "Load", &s_feed.load) || !wl_export_func(loader, module, "Frame", &s_feed.frame)
        || !wl_export_func(loader, module, "Shutdown", &s_feed.shutdown) || !wl_export_func(loader, module, "__fuel_set", &s_feed.fuelSet)
        || !wl_export_func(loader, module, "__fuel_get", &s_feed.fuelGet)) {
        sprintf(text, "%s: %s", kName, wl_error(loader));
        ModulesFatal(text);
    }
    s_feed.loadRecord.viewSeed = (int)header->viewSeed;
    s_feed.loadRecord.width = (int)header->width;
    s_feed.loadRecord.height = (int)header->height;
    s_feed.loadRecord.crtSeed = (int)header->crtSeed;
    s_feed.loadRecord.fromSave = (int)header->fromSave;
    s_feed.loadRecord.cameraX = header->cameraX;
    s_feed.loadRecord.cameraZ = header->cameraZ;
    memcpy(s_feed.loadRecord.map, header->map, sizeof s_feed.loadRecord.map);
    s_feed.loadRecord.interfaceType = (int)header->interfaceType;
    s_feed.loadRecord.debugKeys = (int)header->debugKeys;
    s_feed.loadRecord.pageBitCount = (int)header->pageBitCount;
    s_feed.loadRecord.difficulty = (int)header->difficulty;
    s_feed.loadRecord.side = (int)header->side;
    memcpy(s_feed.pageBits, header->pageBits, header->pageBitCount * sizeof(PresentationPageBits));
    PhFeed* feed = (PhFeed*)calloc(1, sizeof(PhFeed));
    if (feed == nullptr) {
        *error = "no memory for the module feed";
        return nullptr;
    }
    feed->begin = Begin;
    feed->end = End;
    feed->finish = Finish;
    feed->close = Close;
    return feed;
}
