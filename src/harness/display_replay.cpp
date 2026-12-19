#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <setjmp.h>

#include "display_replay.h"
#include "display_log.h"
#include "display_game.h"
#include "harness.h"
#include "../../interfaces/host.h"
#include "../game/game.h"
#include "../graphics/display.h"
#include "../graphics/gaf_frame.h"
#include "../graphics/handle.h"
#include "../graphics/surface.h"
#include "../graphics/font.h"
#include "../graphics/draw.h"
#include "../graphics/gaf.h"
#include "../graphics/rect.h"
#include "../files/files_api.h"
#include "../map/line_of_sight.h"
#include "../util/point.h"
#include "../graphics/model_types.h"
#include "../graphics/memory_cache.h"
#include "../scripts/object_state.h"
#include "../units/unit_def.h"
#include "../network/player.h"
#include "../network/player_info.h"
#include "../state/block.h"
#include "../util/engine_services.h"
#include "../../link/globals.h"
#include "../weapons/explosion_types.h"
#include "../weapons/debris.h"
#include "../ingame/info_panel.h"

void* __stdcall LoadGaf(char* name);
class ProjectedModel;
void __stdcall DrawModel3doProjected(void* surface, Vec3* offset, ProjectedModel* obj, short* angles);
void* __stdcall GetGafSequenceFrame(GafRef* ref);
void* __stdcall GetGafFrame(GafSequence* table, int index);
void __stdcall InitGafSequence(void* ref, void* src, int index);
#include "../network/net_stats.h"
void __stdcall DrawFrame(Surface* dst, GafFrame* bmp, int x, int y);
void __stdcall DrawFrameBlended(Surface* surface, GafFrame* frame, int x, int y);
void __stdcall DrawSurface(Surface* dst, Surface* bmp, int x, int y);
int __stdcall DrawLine(Surface* surface, int x0, int y0, int x1, int y1, int color);
int __stdcall DrawRectangle(Surface* surface, Rect* r, int color);
Surface* __stdcall DrawLitRectangle(Surface* surface, int* rect, int color);
void __stdcall FillPolygon(Surface* surface, Point* points, int n, unsigned char color);
void __stdcall DrawString(Surface* dst, unsigned char* text, int x, int y, int maxWidth);
#include "../game/data_files.h"

void __stdcall DrawFrameQuad(void* surf, GafFrame* bmp, FrameQuad* dst, FrameQuad* src);

static const int kMaxTargets = 64;
static const int kMaxWords = 4096;
static const int kMaxGafs = 256;
static const int kMaxFonts = 32;
static const int kMaxKinds = 64;
static const int kTargetName = 160;

struct Target {
    int live;
    char name[kTargetName];
    int width;
    int height;
    unsigned char* pixels;
    unsigned bytes;
};

static int s_record = 0;
static int s_sourceWidth, s_sourceHeight;
static Target* s_cur = nullptr;
static int s_clipX0, s_clipY0, s_clipX1, s_clipY1;
static const int kHostTargetSide = 1024;

static Target* TargetFor(const char* name, int x1, int y1);

struct LoadedGaf {
    char path[260];
    int* base;
};

struct LoadedFont {
    char name[64];
    Font* font;
};

struct Skipped {
    char kind[32];
    int count;
};

static Target s_targets[kMaxTargets];
static LoadedGaf s_gafs[kMaxGafs];
static int s_gafCount;
static LoadedFont s_fonts[kMaxFonts];
static int s_fontCount;
static Skipped s_skipped[kMaxKinds];
static int s_skippedCount;
static unsigned char s_palette[1024];
static char s_paletteHash[20];

static jmp_buf* s_refuse;
static char s_refusal[600];

void DdRefuseSet(jmp_buf* target)
{
    s_refuse = target;
}

const char* DdRefusal(void)
{
    return s_refusal;
}

[[noreturn]] static void ReplayFail(const char* what, const char* detail)
{
    if (s_refuse != nullptr) {
        _snprintf(s_refusal, sizeof s_refusal - 1, "%s%s", what, detail != nullptr ? detail : "");
        s_refusal[sizeof s_refusal - 1] = '\0';
        longjmp(*s_refuse, 1);
    }
    char msg[600];
    sprintf(msg, "testreplay: %s%s\n", what, detail != nullptr ? detail : "");
    host_log(msg);
    host_exit(2);
    __builtin_unreachable();
}

static int Hex(char c)
{
    if (c >= '0' && c <= '9')
        return c - '0';
    if (c >= 'A' && c <= 'F')
        return c - 'A' + 10;
    if (c >= 'a' && c <= 'f')
        return c - 'a' + 10;
    return -1;
}

static void Unescape(const char* in, char* out, int cap)
{
    int n = 0;
    if (strcmp(in, "-") == 0) {
        out[0] = '\0';
        return;
    }
    for (const char* p = in; *p != '\0' && n < cap - 1; p++) {
        if (p[0] == '%' && Hex(p[1]) >= 0 && Hex(p[2]) >= 0) {
            out[n++] = (char)(Hex(p[1]) * 16 + Hex(p[2]));
            p += 2;
        } else {
            out[n++] = *p;
        }
    }
    out[n] = '\0';
}

static unsigned long long HashBytes(const unsigned char* p, unsigned n)
{
    unsigned long long h = 0xcbf29ce484222325ull;
    unsigned i = 0;
    for (; i + 8 <= n; i += 8) {
        unsigned long long w;
        memcpy(&w, p + i, 8);
        h = (h ^ w) * 0x100000001b3ull;
    }
    for (; i < n; i++)
        h = (h ^ p[i]) * 0x100000001b3ull;
    return h;
}

static void Skip(const char* kind)
{
    for (int i = 0; i < s_skippedCount; i++) {
        if (strcmp(s_skipped[i].kind, kind) == 0) {
            s_skipped[i].count++;
            return;
        }
    }
    if (s_skippedCount < kMaxKinds) {
        strncpy(s_skipped[s_skippedCount].kind, kind, sizeof s_skipped[0].kind - 1);
        s_skipped[s_skippedCount].count = 1;
        s_skippedCount++;
    }
}

static Target* FindTarget(const char* name)
{
    for (int i = 0; i < kMaxTargets; i++) {
        if (s_targets[i].live != 0 && strcmp(s_targets[i].name, name) == 0)
            return &s_targets[i];
    }
    return nullptr;
}

static Target* NewTarget(const char* name)
{
    if (strlen(name) >= sizeof s_targets[0].name)
        ReplayFail("the name is longer than 159 bytes", nullptr);
    for (int i = 0; i < kMaxTargets; i++) {
        Target* t = &s_targets[i];
        if (t->live != 0)
            continue;
        memset(t, 0, sizeof *t);
        t->live = 1;
        strcpy(t->name, name);
        return t;
    }
    ReplayFail("too many targets", nullptr);
}

static Target* Grow(const char* name, int width, int height)
{
    Target* t = FindTarget(name);
    if (t == nullptr)
        t = NewTarget(name);
    if (width > t->width)
        t->width = width;
    if (height > t->height)
        t->height = height;
    return t;
}

static void BaseName(const char* spelled, char* base, int cap, int* number)
{
    char escaped[kTargetName];
    strncpy(escaped, spelled, sizeof escaped - 1);
    escaped[sizeof escaped - 1] = '\0';
    *number = 1;
    int length = (int)strlen(escaped);
    int digits = length;
    while (digits > 0 && escaped[digits - 1] >= '0' && escaped[digits - 1] <= '9')
        digits--;
    if (digits > 0 && digits < length && escaped[digits - 1] == '#' && atoi(escaped + digits) >= 2) {
        *number = atoi(escaped + digits);
        escaped[digits - 1] = '\0';
    }
    Unescape(escaped, base, cap);
}

static const int kMaxPcx = 64;
static char s_pcxNames[kMaxPcx][128];
static int s_pcxCount;

static void NotePcx(const char* spelled)
{
    int n = (int)strlen(spelled);
    if (n < 5 || _stricmp(spelled + n - 4, ".PCX") != 0 || s_pcxCount >= kMaxPcx)
        return;
    char name[128];
    Unescape(spelled, name, sizeof name);
    for (int i = 0; i < s_pcxCount; i++) {
        if (strcmp(s_pcxNames[i], name) == 0)
            return;
    }
    strcpy(s_pcxNames[s_pcxCount++], name);
}

static int FillPcx(Target* t)
{
    int n = (int)strlen(t->name);
    if (n < 5 || _stricmp(t->name + n - 4, ".PCX") != 0)
        return 0;
    char name[128];
    Unescape(t->name, name, sizeof name);
    int size = 0;
    const unsigned char* file = HAPI_FileLengthByName(name) >= 0x80 ? (const unsigned char*)HAPI_LoadFile(name, &size) : nullptr;
    if (file == nullptr || size < 0x80 || file[0] != 0x0a || file[1] != 5)
        return 0;
    int width = *(const unsigned short*)(file + 8) - *(const unsigned short*)(file + 4) + 1;
    int height = *(const unsigned short*)(file + 10) - *(const unsigned short*)(file + 6) + 1;
    if (width <= 0 || height <= 0 || width > 4096)
        return 0;
    unsigned char row[4096];
    const unsigned char* in = file + 0x80;
    const unsigned char* end = file + size;
    for (int y = 0; y < height; y++) {
        unsigned char* p = row;
        int x = width;
        while (x > 0 && in < end) {
            unsigned char b = *in++;
            if ((b & 0xc0) == 0xc0) {
                int run = b & 0x3f;
                x -= run;
                if (x < 0)
                    run += x;
                unsigned char value = in < end ? *in++ : 0;
                memset(p, value, (size_t)run);
                p += run;
            } else {
                *p++ = b;
                x--;
            }
        }
        if (y < t->height)
            memcpy(t->pixels + (size_t)y * t->width, row, (size_t)(width < t->width ? width : t->width));
    }
    return 1;
}

static void FreeTargetPixels(Target* t)
{
    if (s_record != 0 && t->pixels != nullptr)
        DlForget(t->pixels, t->bytes);
    free(t->pixels);
    t->pixels = nullptr;
    t->bytes = 0;
}

static void AllocTarget(Target* t)
{
    FreeTargetPixels(t);
    unsigned bytes = (unsigned)t->width * (unsigned)t->height + 64;
    t->pixels = (unsigned char*)calloc(bytes, 1);
    if (t->pixels == nullptr)
        ReplayFail("no memory for the target ", t->name);
    t->bytes = bytes;
    if (s_record != 0)
        NotePcx(t->name);
    int filled = s_record != 0 && FillPcx(t);
    if (s_record != 0 && t->name[0] != '?') {
        char base[kTargetName];
        int number;
        BaseName(t->name, base, sizeof base, &number);
        DlRegisterSurface(t, t->pixels, t->width, t->height, t->width, base);
        if (filled)
            DlSettle(t);
    }
}

static int Split(char* line, char** words)
{
    int n = 0;
    char* p = line;
    while (*p != '\0' && n < kMaxWords) {
        words[n++] = p;
        while (*p != '\0' && *p != ' ')
            p++;
        if (*p == ' ')
            *p++ = '\0';
    }
    return n;
}

struct NamedObject {
    char name[64];
    Object3do* object;
};

static const int kMaxObjects = 1024;
static NamedObject s_objects[kMaxObjects];
static int s_objectCount;

static Object3do* ObjectNamed(const char* escaped)
{
    for (int i = 0; i < s_objectCount; i++) {
        if (strcmp(s_objects[i].name, escaped) == 0)
            return s_objects[i].object;
    }
    if (s_objectCount >= kMaxObjects)
        ReplayFail("too many models", nullptr);
    char name[64];
    Unescape(escaped, name, sizeof name);
    Object3do* object = (Object3do*)LoadObject3d(name);
    if (object == nullptr)
        ReplayFail("cannot load the model ", name);
    NamedObject* o = &s_objects[s_objectCount++];
    strncpy(o->name, escaped, sizeof o->name - 1);
    o->object = object;
    return object;
}

static Object3do* FindPiece(Object3do* p, const char* name, int depth)
{
    for (; p != nullptr && depth < 64; p = p->sibling) {
        if (p->name != nullptr && _stricmp(p->name, name) == 0)
            return p;
        Object3do* found = FindPiece(p->child, name, depth + 1);
        if (found != nullptr)
            return found;
    }
    return nullptr;
}

static Object3do* PieceNamed(const char* escaped)
{
    char model[100];
    strncpy(model, escaped, sizeof model - 1);
    model[sizeof model - 1] = '\0';
    char* colon = strchr(model, ':');
    if (colon == nullptr)
        ReplayFail("a piece name without its model: ", escaped);
    *colon = '\0';
    char piece[100];
    Unescape(colon + 1, piece, sizeof piece);
    Object3do* found = FindPiece(ObjectNamed(model), piece, 0);
    if (found == nullptr)
        ReplayFail("no such piece: ", escaped);
    return found;
}

static void Measure(char* text)
{
    Grow("screen", HarnessScreenWidth(), HarnessScreenHeight());
    char* words[kMaxWords];
    for (char* line = text; line != nullptr && *line != '\0';) {
        char* next = strchr(line, '\n');
        if (next != nullptr)
            *next = '\0';
        char copy[256];
        strncpy(copy, line, sizeof copy - 1);
        copy[sizeof copy - 1] = '\0';
        int n = Split(copy, words);
        if (n >= 8 && (strcmp(words[0], "model") == 0 || strcmp(words[0], "cargo") == 0))
            ObjectNamed(words[7]);
        if (n >= 7 && (strcmp(words[0], "projectile") == 0 || strcmp(words[0], "debris") == 0))
            PieceNamed(words[6]);
        if (n >= 6 && strcmp(words[0], "frame") != 0 && strcmp(words[0], "cursor") != 0 && strcmp(words[0], "bt-display") != 0
            && strcmp(words[0], "picture") != 0) {
            int x0 = atoi(words[2]), y0 = atoi(words[3]), x1 = atoi(words[4]), y1 = atoi(words[5]);
            if (x0 < x1 && y0 < y1) {
                Grow(words[1], x1, y1);
                if (strcmp(words[0], "blit") == 0 && n >= 9)
                    Grow(words[6], x1 - atoi(words[7]), y1 - atoi(words[8]));
                else if (strcmp(words[0], "copy") == 0 && n >= 13)
                    Grow(words[6], atoi(words[9]) + 1, atoi(words[10]) + 1);
            }
        }
        if (next != nullptr)
            *next = '\n';
        line = next != nullptr ? next + 1 : nullptr;
    }
    for (int i = 0; i < kMaxTargets; i++) {
        if (s_targets[i].live != 0)
            AllocTarget(&s_targets[i]);
    }
}

static void SurfaceFor(Target* t, Surface* s, int x0, int y0, int x1, int y1)
{
    memset(s, 0, sizeof *s);
    s->width = t->width;
    s->height = t->height;
    s->pitch = t->width;
    s->pixels = t->pixels;
    s->clip.left = x0 > 0 ? x0 : 0;
    s->clip.top = y0 > 0 ? y0 : 0;
    s->clip.right = (x1 < t->width ? x1 : t->width) - 1;
    s->clip.bottom = (y1 < t->height ? y1 : t->height) - 1;
    s->flag0 = 1;
}

static int* GafFile(const char* path)
{
    if (strlen(path) >= sizeof s_gafs[0].path)
        ReplayFail("a picture file name is longer than 259 bytes", nullptr);
    for (int i = 0; i < s_gafCount; i++) {
        if (strcmp(s_gafs[i].path, path) == 0)
            return s_gafs[i].base;
    }
    if (s_gafCount >= kMaxGafs)
        ReplayFail("too many picture files", nullptr);
    char game[260];
    strncpy(game, path, sizeof game - 1);
    game[sizeof game - 1] = '\0';
    for (char* p = game; *p != '\0'; p++) {
        if (*p == '/')
            *p = '\\';
    }
    LoadedGaf* g = &s_gafs[s_gafCount++];
    strcpy(g->path, path);
    g->base = (int*)LoadGaf(game);
    if (g->base == nullptr)
        ReplayFail("cannot load the picture file ", path);
    return g->base;
}

struct NamedPicture {
    char* name;
    GafFrame* frame;
    int owned;
};

static const int kMaxPictures = 1 << 16;
static NamedPicture s_pictures[kMaxPictures];
static int s_pictureCount;

static NamedPicture* FindPicture(const char* name)
{
    for (int i = s_pictureCount - 1; i >= 0; i--) {
        if (strcmp(s_pictures[i].name, name) == 0)
            return &s_pictures[i];
    }
    return nullptr;
}

static GafFrame* KeepPicture(const char* name, GafFrame* frame, int owned)
{
    NamedPicture* known = FindPicture(name);
    if (known == nullptr) {
        if (s_pictureCount >= kMaxPictures)
            ReplayFail("too many pictures", nullptr);
        known = &s_pictures[s_pictureCount++];
        known->name = (char*)malloc(strlen(name) + 1);
        strcpy(known->name, name);
    }
    known->frame = frame;
    known->owned = owned;
    return frame;
}

static void ForgetTargetPictures(const char* target)
{
    char name[kTargetName + 8];
    _snprintf(name, sizeof name - 1, "target:%s", target);
    name[sizeof name - 1] = '\0';
    NamedPicture* known = FindPicture(name);
    if (known != nullptr) {
        free(known->frame);
        known->frame = nullptr;
    }
}

void DdPicture(const char* name, int width, int height, int xoffset, int yoffset, int transparent, const unsigned char* pixels)
{
    GafFrame* f = (GafFrame*)calloc(sizeof(GafFrame) + (size_t)width * height, 1);
    if (f == nullptr)
        ReplayFail("no memory for a picture", nullptr);
    f->width = (unsigned short)width;
    f->height = (unsigned short)height;
    f->xOffset = (short)xoffset;
    f->yOffset = (short)yoffset;
    f->transparency = (unsigned char)transparent;
    f->pixelsOrLayers = (unsigned char*)(f + 1);
    if (pixels != nullptr)
        memcpy(f->pixelsOrLayers, pixels, (size_t)width * height);
    NamedPicture* old = FindPicture(name);
    if (old != nullptr && old->owned != 0 && old->frame != nullptr) {
        if (s_record != 0)
            DlFree(old->frame);
        free(old->frame);
    }
    if (s_record != 0 && name[0] == '@') {
        char text[300];
        strncpy(text, name + 1, sizeof text - 1);
        text[sizeof text - 1] = '\0';
        char* hash = strrchr(text, ':');
        if (hash != nullptr) {
            *hash = '\0';
            char* size = strrchr(text, ':');
            if (size != nullptr)
                *size = '\0';
        }
        char base[300];
        Unescape(text, base, sizeof base);
        DlRegisterFrame(f, f->pixelsOrLayers, width, height, base);
    }
    KeepPicture(name, f, 1);
}

void DdPictureFromTarget(const char* name, const char* source, int sx0, int sy0, int sx1, int sy1)
{
    Target* from = FindTarget(source);
    if (from == nullptr)
        return;
    if (sx0 < 0 || sy0 < 0 || sx1 < sx0 || sy1 < sy0 || sx1 >= from->width || sy1 >= from->height)
        ReplayFail("a picture whose rectangle is outside its target: ", source);
    int width = sx1 - sx0 + 1;
    int height = sy1 - sy0 + 1;
    unsigned char* bytes = (unsigned char*)malloc((size_t)width * height);
    if (bytes == nullptr)
        ReplayFail("no memory for a picture", nullptr);
    for (int y = 0; y < height; y++)
        memcpy(bytes + (size_t)y * width, from->pixels + (size_t)(sy0 + y) * from->width + sx0, (size_t)width);
    DdPicture(name, width, height, 0, 0, 0, bytes);
    free(bytes);
}

static void DefinePicture(char** w, int n, const char* line)
{
    if (n < 6)
        ReplayFail("a picture line without its fields", nullptr);
    char text[400];
    strncpy(text, w[1], sizeof text - 1);
    text[sizeof text - 1] = '\0';
    char* hashAt = strrchr(text, ':');
    if (hashAt != nullptr)
        *hashAt = '\0';
    const char* size = text[0] == '?' ? text : strrchr(text, ':');
    int width = size != nullptr ? atoi(size + 1) : 0;
    const char* by = size != nullptr ? strchr(size, 'x') : nullptr;
    int height = by != nullptr ? atoi(by + 1) : 0;
    const char* hex = w[5];
    if (width <= 0 || height <= 0 || (int)strlen(hex) != width * height * 2)
        ReplayFail("a picture line whose pixels do not fit its size: ", w[1]);
    static unsigned char* bytes = nullptr;
    static int capacity = 0;
    if (width * height > capacity) {
        capacity = width * height;
        free(bytes);
        bytes = (unsigned char*)malloc((size_t)capacity);
    }
    for (int i = 0; i < width * height; i++)
        bytes[i] = (unsigned char)(Hex(hex[i * 2]) * 16 + Hex(hex[i * 2 + 1]));
    DdPicture(w[1], width, height, atoi(w[2]), atoi(w[3]), atoi(w[4]), bytes);
    (void)line;
}

static GafFrame* Picture(const char* name)
{
    NamedPicture* known = FindPicture(name);
    if (known != nullptr && known->frame != nullptr)
        return known->frame;
    if (name[0] == '@' || name[0] == '?')
        ReplayFail("a picture with no picture line: ", name);
    if (strncmp(name, "target:", 7) == 0) {
        Target* from = s_record != 0 ? TargetFor(name + 7, 0, 0) : FindTarget(name + 7);
        if (from == nullptr)
            return nullptr;
        GafFrame* f = (GafFrame*)calloc(1, sizeof(GafFrame));
        if (f == nullptr)
            ReplayFail("no memory for a picture", nullptr);
        f->width = (unsigned short)from->width;
        f->height = (unsigned short)from->height;
        f->pixelsOrLayers = from->pixels;
        f->transparency = 0xff;
        return KeepPicture(name, f, 1);
    }
    char text[400];
    strncpy(text, name, sizeof text - 1);
    text[sizeof text - 1] = '\0';
    int moved = 0;
    int xOffset = 0, yOffset = 0;
    char* last = strrchr(text, ':');
    if (last != nullptr && strchr(last, ',') != nullptr) {
        moved = 1;
        xOffset = atoi(last + 1);
        yOffset = atoi(strchr(last, ',') + 1);
        *last = '\0';
        last = strrchr(text, ':');
    }
    if (last == nullptr)
        ReplayFail("a picture name without its frame: ", name);
    *last = '\0';
    char* entry = strrchr(text, ':');
    if (entry == nullptr)
        ReplayFail("a picture name without its entry: ", name);
    *entry++ = '\0';
    int index = atoi(last + 1);
    char file[300];
    char entryName[100];
    Unescape(text, file, sizeof file);
    Unescape(entry, entryName, sizeof entryName);
    int* base = GafFile(file);
    for (int i = 0; i < (short)base[1]; i++) {
        unsigned char* record = (unsigned char*)base[3 + i];
        unsigned short count = *(unsigned short*)record;
        if (strcmp((const char*)(record + 8), entryName) == 0) {
            if (index < 0 || index >= (int)count)
                ReplayFail("no such frame in the picture ", name);
            GafFrame* frame = (GafFrame*)*(int*)(record + 0x28 + index * 8);
            if (moved) {
                GafFrame* copy = (GafFrame*)malloc(sizeof(GafFrame));
                *copy = *frame;
                copy->xOffset = (short)xOffset;
                copy->yOffset = (short)yOffset;
                if (s_record != 0) {
                    DlLockRegistries();
                    DlGafBegin(file, copy);
                    DlGafFrame(entryName, index, copy, frame->xOffset, frame->yOffset);
                    DlUnlockRegistries();
                }
                frame = copy;
            }
            return KeepPicture(name, frame, moved);
        }
    }
    ReplayFail("no such picture ", name);
    return nullptr;
}

static Font* FontNamed(const char* escaped)
{
    char name[64];
    Unescape(escaped, name, sizeof name);
    for (int i = 0; i < s_fontCount; i++) {
        if (strcmp(s_fonts[i].name, name) == 0)
            return s_fonts[i].font;
    }
    if (s_fontCount >= kMaxFonts)
        ReplayFail("too many fonts", nullptr);
    LoadedFont* f = &s_fonts[s_fontCount++];
    strcpy(f->name, name);
    f->font = LoadFontByName(name);
    return f->font;
}

struct ModelSlot {
    char key[24];
    char model[64];
    UnitDrawView* unit;
    ModelState* state;
    unsigned char* picture;
    int pictureSize;
    unsigned char* shadow;
    int shadowSize;
};

static const int kMaxModels = 4096;
static const int kMaxCargo = 16;
static ModelSlot s_models[kMaxModels];
static int s_modelCount;
static char s_pending[1 + kMaxCargo][8192];
static int s_pendingCount;
static unsigned s_tick;

static unsigned HexWord(const char* text)
{
    return (unsigned)strtoul(text, nullptr, 16);
}

static float HexFloat(const char* text)
{
    unsigned bits = HexWord(text);
    float f;
    memcpy(&f, &bits, 4);
    return f;
}

static int HasAttr(const char* attrs, char c)
{
    return strchr(attrs, c) != nullptr;
}

static void PieceName(const char* field, char* out, int size)
{
    char escaped[100];
    int n = 0;
    while (field[n] != '\0' && field[n] != ',' && n < (int)sizeof escaped - 1) {
        escaped[n] = field[n];
        n++;
    }
    escaped[n] = '\0';
    Unescape(escaped, out, size);
}

static ModelState* StateInOrder(Object3do* object, char** pieces, int count, UnitDrawView* unit)
{
    static char names[512][64];
    static const char* order[512];
    if (count > 512)
        ReplayFail("a model with too many pieces", nullptr);
    for (int i = 0; i < count; i++) {
        PieceName(pieces[i], names[i], sizeof names[i]);
        order[i] = names[i];
    }
    ModelBuildList list;
    memset(&list, 0, sizeof list);
    list.count = count;
    list.names = order;
    return CreatePlayerObjectState(object, &list, (Unit*)unit);
}

static ModelSlot* SlotFor(const char* key, const char* model, char** pieces, int pieceCount)
{
    ModelSlot* slot = nullptr;
    for (int i = 0; i < s_modelCount; i++) {
        if (strcmp(s_models[i].key, key) == 0) {
            slot = &s_models[i];
            break;
        }
    }
    if (slot != nullptr && strcmp(slot->model, model) == 0)
        return slot;
    if (slot == nullptr) {
        if (s_modelCount >= kMaxModels)
            ReplayFail("too many models", nullptr);
        slot = &s_models[s_modelCount++];
        memset(slot, 0, sizeof *slot);
        strncpy(slot->key, key, sizeof slot->key - 1);
    }
    Object3do* object = ObjectNamed(model);
    strncpy(slot->model, model, sizeof slot->model - 1);
    if (slot->unit == nullptr) {
        slot->unit = (UnitDrawView*)SimAllocTagged("Replay Unit", 0x118);
        memset(slot->unit, 0, 0x118);
        char* motion = (char*)SimAllocTagged("Replay Motion", 0x40);
        memset(motion, 0, 0x40);
        slot->unit->motion = motion;
        UnitDef* def = (UnitDef*)SimAllocTagged("Replay Def", sizeof(UnitDef));
        memset(static_cast<void*>(def), 0, sizeof(UnitDef));
        slot->unit->def = def;
    }
    slot->state = StateInOrder(object, pieces, pieceCount, slot->unit);
    slot->unit->state = slot->state;
    slot->picture = nullptr;
    slot->shadow = nullptr;
    return slot;
}

static int s_otherPlayer = -1;

static int OtherPlayer()
{
    if (s_otherPlayer >= 0)
        return s_otherPlayer;
    for (int i = 0; i < 10; i++) {
        if (i != g_game->playerIndex && g_game->players_1b63[i].info.get() != nullptr) {
            s_otherPlayer = i;
            return i;
        }
    }
    ReplayFail("no player to lend its colour", nullptr);
    return 0;
}

static void SavePicture(GafFrame* frame, unsigned char** saved, int* size)
{
    free(*saved);
    *saved = nullptr;
    *size = 0;
    if (frame == nullptr)
        return;
    int bytes = *(int*)((char*)frame - 4) - 8;
    *saved = (unsigned char*)malloc((size_t)bytes);
    if (*saved == nullptr)
        ReplayFail("no memory for a model picture", nullptr);
    memcpy(*saved, frame, (size_t)bytes);
    GafFrame* copy = (GafFrame*)*saved;
    copy->pixelsOrLayers = (unsigned char*)(copy->pixelsOrLayers - (unsigned char*)frame);
    if (copy->scratch != nullptr)
        copy->scratch = (unsigned char*)(copy->scratch - (unsigned char*)frame);
    *size = bytes;
}

static GafFrame* RestorePicture(const unsigned char* saved, int size, GafFrame** handle)
{
    *handle = nullptr;
    if (saved == nullptr)
        return nullptr;
    CMemoryCache* cache = (CMemoryCache*)g_game->unitTable;
    if (!cache->AllocHandle((void**)handle, size) || *handle == nullptr)
        ReplayFail("no room in the picture cache", nullptr);
    GafFrame* frame = *handle;
    memcpy(frame, saved, (size_t)size);
    frame->pixelsOrLayers = (unsigned char*)frame + (int)frame->pixelsOrLayers;
    if (frame->scratch != nullptr)
        frame->scratch = (unsigned char*)frame + (int)frame->scratch;
    return frame;
}

struct ModelFields {
    char* kind;
    char* type;
    char* model;
    char* light;
    char* key;
    char* attrs;
    char** pieces;
    int x;
    int y;
    int wx;
    int wy;
    int wz;
    int colour;
    float build;
    int cloak;
    int pieceCount;
    short ax;
    short ay;
    short az;
    char cache;
};

static int ParseModel(char** w, int n, ModelFields* m)
{
    if (n < 23)
        return 0;
    m->kind = w[0];
    m->type = w[6];
    m->model = w[7];
    m->x = atoi(w[8]);
    m->y = atoi(w[9]);
    m->wx = atoi(w[10]);
    m->wy = atoi(w[11]);
    m->wz = atoi(w[12]);
    m->ax = (short)atoi(w[13]);
    m->ay = (short)atoi(w[14]);
    m->az = (short)atoi(w[15]);
    m->colour = atoi(w[16]);
    m->build = HexFloat(w[17]);
    m->cloak = atoi(w[18]);
    m->light = w[19];
    m->key = w[20];
    m->cache = w[21][0];
    m->attrs = w[22];
    m->pieces = w + 23;
    m->pieceCount = n - 23;
    return 1;
}

static void SetUpModel(ModelSlot* slot, const ModelFields* m, int player)
{
    UnitDrawView* u = slot->unit;
    int structure = HasAttr(m->attrs, 's');
    int moving = HasAttr(m->attrs, 'm');
    u->pos_x = m->wx;
    u->pos_y = m->wy;
    u->pos_z = m->wz;
    u->carrier = 0;
    u->cargo = nullptr;
    u->cargoNext = nullptr;
    u->unitDefIndex = HasAttr(m->attrs, 'u') ? 1 : 0;
    u->id = m->key[0] >= '9' + 1 || m->key[0] < '0' ? 0 : (unsigned short)atoi(m->key);
    UnitDef* def = u->def.get();
    if (def == nullptr)
        ReplayFail("a model has no unit definition", nullptr);
    char* unitname = def->unitname;
    if (strcmp(m->type, "-") == 0)
        unitname[0] = '\0';
    else
        Unescape(m->type, unitname, 0x20);
    u->playerIndex = (unsigned char)player;
    u->buildLeft = m->build;
    u->activateFlags = (unsigned char)((structure && moving ? 1 : 0) | (m->cloak ? 4 : 0));
    u->flags = (structure ? 0x20000000u : 0) | (HasAttr(m->attrs, 't') ? 0x200u : 0);
    u->zBufferFlag = HasAttr(m->attrs, 'z') ? 1 : 0;
    *(int*)(u->motion.get() + 0x20) = !structure && moving ? 1 : 0;
    def->flags1 = (HasAttr(m->attrs, 'n') ? 0x2000000u : 0) | (HasAttr(m->attrs, 'h') ? 0x40000000u : 0)
        | (HasAttr(m->attrs, 'v') ? 0x1000u : 0);
    ModelState* state = slot->state;
    if (m->pieceCount != state->count)
        ReplayFail("the model has another number of pieces: ", m->model);
    for (int i = 0; i < m->pieceCount; i++) {
        const char* field = m->pieces[i];
        const char* comma = strchr(field, ',');
        if (comma == nullptr)
            ReplayFail("a piece without its fields in ", m->model);
        int v[7];
        const char* p = comma + 1;
        for (int k = 0; k < 7; k++) {
            v[k] = atoi(p);
            p = strchr(p, ',');
            p = p != nullptr ? p + 1 : "0";
        }
        ModelPiece* piece = &state->pieces[i];
        char name[64];
        PieceName(field, name, sizeof name);
        if (_stricmp(name, PIECE_OBJECT(piece)->name) != 0)
            ReplayFail("a piece in another order in ", m->model);
        piece->flags.word = (unsigned short)((piece->flags.word & ~7) | (v[0] & 7));
        piece->short_10 = (short)v[1];
        piece->short_12 = (short)v[2];
        piece->short_14 = (short)v[3];
        piece->rot_x = v[4];
        piece->rot_y = v[5];
        piece->rot_z = v[6];
    }
    state->pos.x = m->ax;
    state->pos.y = m->ay;
    state->pos.z = m->az;
    RestorePieceVertices(state->root.get(), 1);
    PoseModel(state, state->root.get(), 0);
    state->animDirty = 0;
}

static void DrawPendingModel()
{
    if (s_pendingCount <= 0)
        return;
    int count = s_pendingCount;
    s_pendingCount = 0;
    static char* words[1 + kMaxCargo][kMaxWords];
    int n[1 + kMaxCargo];
    ModelFields fields[1 + kMaxCargo];
    for (int i = 0; i < count; i++) {
        n[i] = Split(s_pending[i], words[i]);
        if (!ParseModel(words[i], n[i], &fields[i]))
            ReplayFail("a model item without its fields", nullptr);
    }
    char** w = words[0];
    int x0 = atoi(w[2]), y0 = atoi(w[3]), x1 = atoi(w[4]), y1 = atoi(w[5]);
    if (x0 >= x1 || y0 >= y1)
        return;
    Target* t = TargetFor(w[1], x1, y1);
    if (t == nullptr)
        return;
    int player = HasAttr(fields[0].attrs, 't') ? g_game->playerIndex : OtherPlayer();
    PlayerInfo* info = g_game->players_1b63[player].info.get();
    unsigned char oldColour = info->color;
    unsigned oldTicks = (unsigned)g_game->ticks;
    int oldScrollX = g_game->scrollX, oldScrollY = g_game->scrollY;
    float lx = g_lightX, ly = g_lightY, lz = g_lightZ;
    ModelSlot* slots[1 + kMaxCargo];
    for (int i = 0; i < count; i++) {
        slots[i] = SlotFor(fields[i].key, fields[i].model, fields[i].pieces, fields[i].pieceCount);
        SetUpModel(slots[i], &fields[i], player);
    }
    for (int i = 1; i < count; i++) {
        if (i == 1)
            slots[0]->unit->cargo = slots[i]->unit;
        else
            slots[i - 1]->unit->cargoNext = slots[i]->unit;
    }
    ModelSlot* slot = slots[0];
    const ModelFields* m = &fields[0];
    ModelState* state = slot->state;
    for (int i = 0; i < count; i++) {
        ModelSlot* each = slots[i];
        const ModelFields* f = &fields[i];
        ModelState* st = each->state;
        if (f->cache == 'n') {
            st->bitmap = nullptr;
            st->shadow = nullptr;
            st->cacheDrawCount = 0;
        } else if (f->cache == 'k') {
            if (each->picture == nullptr)
                ReplayFail("a kept picture that was never made: ", f->key);
            RestorePicture(each->picture, each->pictureSize, &st->bitmap);
            if (HasAttr(f->attrs, 'r'))
                st->shadow = nullptr;
            else
                RestorePicture(each->shadow, each->shadowSize, &st->shadow);
            st->cacheDrawCount = 1;
        } else {
            st->bitmap = nullptr;
            st->shadow = nullptr;
            st->cacheDrawCount = 1;
        }
    }
    if (m->cache == 'k' && HasAttr(m->attrs, 'r') && HasAttr(m->attrs, 'p')) {
        RestorePicture(slot->picture, slot->pictureSize, &state->bitmap);
        ((CMemoryCache*)g_game->unitTable)->cur = (CacheChunk*)((char*)state->bitmap - 8);
    }
    unsigned short oldVisual = g_game->visualFlags;
    g_game->visualFlags = (unsigned short)((oldVisual & ~0x22) | (HasAttr(m->attrs, 'l') ? 0 : 0x20) | (HasAttr(m->attrs, 'a') ? 0 : 2));
    info->color = (unsigned char)m->colour;
    g_game->ticks = (int)s_tick;
    g_game->scrollX = (m->wx >> 16) - (m->x - 0x80);
    g_game->scrollY = (m->wz >> 16) - (m->y - 0x20 + ((short)(m->wy >> 16) >> 1));
    char light[64];
    strncpy(light, m->light, sizeof light - 1);
    light[sizeof light - 1] = '\0';
    char* second = strchr(light, ',');
    char* third = second != nullptr ? strchr(second + 1, ',') : nullptr;
    if (third == nullptr)
        ReplayFail("a model item without its light", nullptr);
    g_lightX = HexFloat(light);
    g_lightY = HexFloat(second + 1);
    g_lightZ = HexFloat(third + 1);
    Surface s;
    SurfaceFor(t, &s, x0, y0, x1, y1);
    int feature = m->key[0] == 'f';
    if (feature)
        DisplayLogFeatureType(slot->unit->def.get()->unitname, atoi(m->key + 1));
    ((CMemoryCache*)g_game->unitTable)->DrawObjectState(state, &s);
    if (feature)
        DisplayLogFeatureType(nullptr, -1);
    for (int i = 0; i < count; i++) {
        ModelState* st = slots[i]->state;
        SavePicture(st->bitmap, &slots[i]->picture, &slots[i]->pictureSize);
        SavePicture(st->shadow, &slots[i]->shadow, &slots[i]->shadowSize);
        st->bitmap = nullptr;
        st->shadow = nullptr;
    }
    g_game->visualFlags = oldVisual;
    info->color = oldColour;
    g_game->ticks = (int)oldTicks;
    g_game->scrollX = oldScrollX;
    g_game->scrollY = oldScrollY;
    g_lightX = lx;
    g_lightY = ly;
    g_lightZ = lz;
}

static void DrawDebrisFaces(Surface* s, Object3D* piece, int colour, int ox, int oy, int oz, short ax, short ay, short az)
{
    static Vec3 turned[2000];
    static Point projected[2000];
    if (piece->vertexCount > 2000)
        ReplayFail("a debris piece with too many corners", piece->name);
    short angles[3] = {ax, ay, az};
    for (int i = piece->vertexCount - 1; i >= 0; i--)
        RotateByAngles(&piece->verts[i], &turned[i], angles);
    for (int i = 0; i < piece->vertexCount; i++) {
        projected[i].x = (short)((short)((turned[i].x + ox) >> 16) + 0x80);
        projected[i].y = (short)((short)((oz - turned[i].z) >> 16) - ((short)((turned[i].y + oy) >> 16) >> 1) + 0x20);
    }
    int i = piece->firstFace != -1 ? 1 : 0;
    for (Face* face = piece->faces + i; i < piece->faceCount; i++, face++) {
        Point poly[25];
        for (int j = 0; j < face->nverts && j < 25; j++)
            poly[j] = projected[face->vindex[j]];
        if (face->flags.bits.a) {
            FillPolygon(s, poly, face->nverts, (unsigned char)face->color);
        } else if (face->nverts == 4) {
            void* pic;
            if (face->flags.bits.b)
                pic = face->flags.bits.c ? GetGafFrame(face->tex.src, colour) : GetGafSequenceFrame(&face->tex);
            else
                pic = face->tex.pic;
            DrawFrameQuad(s, (GafFrame*)pic, (FrameQuad*)poly, nullptr);
        }
    }
}

static void Corner(const char* text, Point* p)
{
    p->x = atoi(text);
    const char* comma = strchr(text, ',');
    p->y = comma != nullptr ? atoi(comma + 1) : 0;
}

static void Corners(const char* text, FrameQuad* q)
{
    const char* p = text;
    for (int i = 0; i < 4; i++) {
        q->p[i].x = atoi(p);
        p = strchr(p, ',');
        p = p != nullptr ? p + 1 : "0";
        q->p[i].y = atoi(p);
        p = strchr(p, ',');
        p = p != nullptr ? p + 1 : "0";
    }
}

struct KnownSize {
    char name[128];
    int width;
    int height;
};

static KnownSize s_known[kMaxTargets];
static int s_knownCount;

static void Known(const char* name, int width, int height)
{
    for (int i = 0; i < s_knownCount; i++) {
        if (strcmp(s_known[i].name, name) == 0) {
            if (width > s_known[i].width)
                s_known[i].width = width;
            if (height > s_known[i].height)
                s_known[i].height = height;
            return;
        }
    }
    if (s_knownCount < kMaxTargets) {
        strncpy(s_known[s_knownCount].name, name, sizeof s_known[0].name - 1);
        s_known[s_knownCount].width = width;
        s_known[s_knownCount].height = height;
        s_knownCount++;
    }
}

void DdScanLine(const char* line)
{
    if (strncmp(line, "frame ", 6) == 0 || strncmp(line, "picture ", 8) == 0 || strncmp(line, "cursor ", 7) == 0
        || strncmp(line, "bt-display", 10) == 0)
        return;
    char kind[32];
    char name[128];
    int x0, y0, x1, y1;
    if (sscanf(line, "%31s %127s %d %d %d %d", kind, name, &x0, &y0, &x1, &y1) != 6 || x0 >= x1 || y0 >= y1)
        return;
    Known(name, x1, y1);
    if (strcmp(kind, "blit") == 0) {
        char source[128];
        int bx, by;
        if (sscanf(line, "%*s %*s %*d %*d %*d %*d %127s %d %d", source, &bx, &by) == 3 && x1 > bx && y1 > by)
            Known(source, x1 - bx, y1 - by);
    }
}

static Target* TargetFor(const char* name, int x1, int y1)
{
    Target* t = FindTarget(name);
    if (s_record == 0)
        return t;
    int width = x1 > kHostTargetSide ? x1 : kHostTargetSide;
    int height = y1 > kHostTargetSide ? y1 : kHostTargetSide;
    if (strcmp(name, "screen") == 0) {
        width = x1 > HarnessScreenWidth() ? x1 : HarnessScreenWidth();
        height = y1 > HarnessScreenHeight() ? y1 : HarnessScreenHeight();
    } else if (name[0] == '?' && strchr(name, 'x') != nullptr) {
        width = atoi(name + 1);
        height = atoi(strchr(name, 'x') + 1);
    } else {
        for (int i = 0; i < s_knownCount; i++) {
            if (strcmp(s_known[i].name, name) == 0) {
                width = s_known[i].width > x1 ? s_known[i].width : x1;
                height = s_known[i].height > y1 ? s_known[i].height : y1;
            }
        }
    }
    if (t == nullptr || (name[0] != '?' && (t->width < x1 || t->height < y1))) {
        DdTargetCreate(name, width, height);
        t = FindTarget(name);
    }
    return t;
}

void DdTargetCreate(const char* name, int width, int height)
{
    Target* known = FindTarget(name);
    if (known != nullptr) {
        if (width <= known->width && height <= known->height)
            return;
        if (width < known->width)
            width = known->width;
        if (height < known->height)
            height = known->height;
        known->width = width;
        known->height = height;
        ForgetTargetPictures(known->name);
        AllocTarget(known);
        return;
    }
    char base[128];
    int number;
    BaseName(name, base, sizeof base, &number);
    if (number >= 2) {
        char escaped[kTargetName];
        strncpy(escaped, name, sizeof escaped - 1);
        escaped[sizeof escaped - 1] = '\0';
        char* hash = strrchr(escaped, '#');
        *hash = '\0';
        for (int m = 1; m < number; m++) {
            char spelled[kTargetName + 12];
            if (m == 1)
                strcpy(spelled, escaped);
            else
                sprintf(spelled, "%s#%d", escaped, m);
            if (FindTarget(spelled) == nullptr)
                DdTargetCreate(spelled, width, height);
        }
    }
    AllocTarget(Grow(name, width, height));
}

void DdTargetFree(const char* name)
{
    Target* t = FindTarget(name);
    if (t == nullptr)
        return;
    if (s_record != 0 && name[0] != '?')
        DlFree(t);
    ForgetTargetPictures(t->name);
    if (s_cur == t)
        s_cur = nullptr;
    FreeTargetPixels(t);
    memset(t, 0, sizeof *t);
}

void DdTarget(const char* name)
{
    s_cur = FindTarget(name);
    if (s_cur != nullptr) {
        s_clipX0 = 0;
        s_clipY0 = 0;
        s_clipX1 = s_cur->width;
        s_clipY1 = s_cur->height;
    }
}

void DdGetClip(int* rect)
{
    rect[0] = s_clipX0;
    rect[1] = s_clipY0;
    rect[2] = s_clipX1;
    rect[3] = s_clipY1;
}

int DdTargetExists(const char* name)
{
    return FindTarget(name) != nullptr;
}

void DdModelFlush(void)
{
    DrawPendingModel();
}

void DdClip(int x0, int y0, int x1, int y1)
{
    s_clipX0 = x0;
    s_clipY0 = y0;
    s_clipX1 = x1;
    s_clipY1 = y1;
}

static int s_useX0, s_useY0, s_useX1, s_useY1;

static int CurrentSurface(Surface* s)
{
    if (s_cur == nullptr)
        return 0;
    s_useX0 = s_clipX0 > 0 ? s_clipX0 : 0;
    s_useY0 = s_clipY0 > 0 ? s_clipY0 : 0;
    s_useX1 = s_clipX1 < s_cur->width ? s_clipX1 : s_cur->width;
    s_useY1 = s_clipY1 < s_cur->height ? s_clipY1 : s_cur->height;
    if (s_useX0 >= s_useX1 || s_useY0 >= s_useY1)
        return 0;
    SurfaceFor(s_cur, s, s_useX0, s_useY0, s_useX1, s_useY1);
    return 1;
}

static void Sprite(const char* kind, const char* picture, int x, int y, int extra)
{
    Surface s;
    if (!CurrentSurface(&s))
        return;
    GafFrame* f = Picture(picture);
    if (f == nullptr) {
        Skip(kind);
        return;
    }
    if (strcmp(kind, "sprite") == 0)
        DrawFrame(&s, f, x, y);
    else if (strcmp(kind, "sprite_opaque") == 0)
        DrawFrameOpaque(&s, f, x, y);
    else if (strcmp(kind, "sprite_blend") == 0)
        DrawFrameBlended(&s, f, x, y);
    else if (strcmp(kind, "sprite_gray") == 0)
        DrawFrameGray(&s, f, x, y);
    else if (strcmp(kind, "sprite_shadow") == 0)
        DrawFrameShadow(&s, f, x, y);
    else if (strcmp(kind, "sprite_lit") == 0)
        DrawFrameLit(&s, f, x, y, extra);
    else if (strcmp(kind, "sprite_erase") == 0)
        EraseFrameDithered(&s, f, x, y, extra);
    else if (strcmp(kind, "lens") == 0)
        DrawLens(&s, f, x, y);
    else
        Skip(kind);
}

void DdSprite(const char* picture, int x, int y)
{
    Sprite("sprite", picture, x, y, 0);
}

void DdSpriteOpaque(const char* picture, int x, int y)
{
    Sprite("sprite_opaque", picture, x, y, 0);
}

void DdSpriteBlend(const char* picture, int x, int y)
{
    Sprite("sprite_blend", picture, x, y, 0);
}

void DdSpriteGray(const char* picture, int x, int y)
{
    Sprite("sprite_gray", picture, x, y, 0);
}

void DdSpriteShadow(const char* picture, int x, int y)
{
    Sprite("sprite_shadow", picture, x, y, 0);
}

void DdSpriteLit(const char* picture, int x, int y, int row)
{
    Sprite("sprite_lit", picture, x, y, row);
}

void DdSpriteErase(const char* picture, int x, int y, int parity)
{
    Sprite("sprite_erase", picture, x, y, parity);
}

void DdLens(const char* picture, int x, int y)
{
    Sprite("lens", picture, x, y, 0);
}

void DdQuad(const char* picture, const int* corners, const int* source)
{
    Surface s;
    if (!CurrentSurface(&s))
        return;
    GafFrame* f = Picture(picture);
    if (f == nullptr) {
        Skip("quad");
        return;
    }
    FrameQuad quad;
    for (int i = 0; i < 4; i++) {
        quad.p[i].x = corners[i * 2];
        quad.p[i].y = corners[i * 2 + 1];
    }
    FrameQuad from;
    if (source != nullptr) {
        for (int i = 0; i < 4; i++) {
            from.p[i].x = source[i * 2];
            from.p[i].y = source[i * 2 + 1];
        }
    }
    DrawFrameQuad(&s, f, &quad, source != nullptr ? &from : nullptr);
}

void DdBlit(const char* source, int x, int y)
{
    Surface s;
    Target* from = FindTarget(source);
    if (!CurrentSurface(&s))
        return;
    if (from == nullptr) {
        Skip("blit");
        return;
    }
    Surface src;
    SurfaceFor(from, &src, 0, 0, from->width, from->height);
    if (s_record != 0 && s_sourceWidth > 0 && s_sourceWidth <= from->width && s_sourceHeight > 0 && s_sourceHeight <= from->height) {
        src.width = s_sourceWidth;
        src.height = s_sourceHeight;
    }
    Surface inside = s;
    inside.pixels = s.pixels + (size_t)s_useY0 * s.pitch + s_useX0;
    inside.width = s_useX1 - s_useX0;
    inside.height = s_useY1 - s_useY0;
    if (s_record != 0) {
        inside.clip.left = 0;
        inside.clip.top = 0;
        inside.clip.right = inside.width - 1;
        inside.clip.bottom = inside.height - 1;
    }
    DrawSurface(&inside, &src, x - s_useX0, y - s_useY0);
}

void DdCopy(const char* source, int sx0, int sy0, int sx1, int sy1, int x, int y)
{
    Surface s;
    Target* from = FindTarget(source);
    if (!CurrentSurface(&s))
        return;
    if (from == nullptr) {
        Skip("copy");
        return;
    }
    if (sx0 < 0 || sy0 < 0 || sx1 < sx0 || sy1 < sy0 || sx1 >= from->width || sy1 >= from->height)
        ReplayFail("a copy whose source rectangle is outside its source: ", source);
    if (x < s.clip.left || y < s.clip.top || (long long)x + (sx1 - sx0) > s.clip.right || (long long)y + (sy1 - sy0) > s.clip.bottom)
        ReplayFail("a copy whose destination is outside the clip: ", source);
    Surface src;
    SurfaceFor(from, &src, 0, 0, from->width, from->height);
    Rect r;
    r.left = sx0;
    r.top = sy0;
    r.right = sx1;
    r.bottom = sy1;
    Point pos;
    pos.x = x;
    pos.y = y;
    CopySurfaceRect(&s, &src, &r, &pos);
}

void DdClear(int colour)
{
    Surface s;
    if (CurrentSurface(&s))
        FillSurface(&s, colour);
}

static void ClearArea(int x1, int y1, int colour)
{
    Surface s;
    if (!CurrentSurface(&s))
        return;
    if (x1 < s.width)
        s.width = x1;
    if (y1 < s.height)
        s.height = y1;
    FillSurface(&s, colour);
}

static void AreaRect(Rect* area, int x0, int y0, int x1, int y1)
{
    area->left = x0;
    area->top = y0;
    area->right = x1 - 1;
    area->bottom = y1 - 1;
}

void DdFill(int x0, int y0, int x1, int y1, int colour)
{
    Surface s;
    Rect area;
    AreaRect(&area, x0, y0, x1, y1);
    if (CurrentSurface(&s))
        FillRectangle(&s, &area, colour);
}

void DdFade(int x0, int y0, int x1, int y1, int level)
{
    Surface s;
    Rect area;
    AreaRect(&area, x0, y0, x1, y1);
    if (CurrentSurface(&s))
        FadeRectangle(&s, &area, level);
}

void DdGray(int x0, int y0, int x1, int y1)
{
    Surface s;
    Rect area;
    AreaRect(&area, x0, y0, x1, y1);
    if (CurrentSurface(&s))
        GrayRectangle(&s, &area);
}

void DdDither(int x0, int y0, int x1, int y1, int phase)
{
    Surface s;
    Rect area;
    AreaRect(&area, x0, y0, x1, y1);
    if (CurrentSurface(&s))
        DitherRectangle(&s, &area, phase);
}

void DdOutline(int rx0, int ry0, int rx1, int ry1, int colour)
{
    Surface s;
    Rect r;
    r.left = rx0;
    r.top = ry0;
    r.right = rx1;
    r.bottom = ry1;
    if (CurrentSurface(&s))
        DrawRectangle(&s, &r, colour);
}

void DdOutlineLit(int rx0, int ry0, int rx1, int ry1, int row)
{
    Surface s;
    int r[4] = { rx0, ry0, rx1, ry1 };
    if (CurrentSurface(&s))
        DrawLitRectangle(&s, r, row);
}

void DdLine(int ax, int ay, int bx, int by, int colour)
{
    Surface s;
    if (CurrentSurface(&s))
        DrawLine(&s, ax, ay, bx, by, colour);
}

void DdPixel(int x, int y, int colour)
{
    Surface s;
    if (CurrentSurface(&s))
        DrawPixel(&s, x, y, colour);
}

void DdCircle(int x, int y, int radius, int colour)
{
    Surface s;
    if (CurrentSurface(&s))
        DrawCircle(&s, x, y, radius, colour);
}

void DdCircleDashed(int x, int y, int radius, int colour, int dashes, int start)
{
    Surface s;
    if (CurrentSurface(&s))
        DrawDashedCircle(&s, x, y, radius, colour, dashes, start);
}

void DdPolygon(int colour, const int* corners, int count)
{
    Surface s;
    Point points[256];
    if (count > 256)
        count = 256;
    for (int i = 0; i < count; i++) {
        points[i].x = corners[i * 2];
        points[i].y = corners[i * 2 + 1];
    }
    if (CurrentSurface(&s))
        FillPolygon(&s, points, count, (unsigned char)colour);
}

static void TextOn(Surface* s, const char* font, int fore, int back, int key, int x, int y, const char* text)
{
    Display* d = GetDisplay();
    Font* oldFont = d->font;
    int oldFore = d->foreColor, oldBack = d->backColor, oldKey = d->keyColor;
    d->font = FontNamed(font);
    d->foreColor = fore;
    d->backColor = back;
    d->keyColor = key;
    DrawString(s, (unsigned char*)text, x, y, -1);
    d->font = oldFont;
    d->foreColor = oldFore;
    d->backColor = oldBack;
    d->keyColor = oldKey;
}

void DdText(const char* font, int fore, int back, int key, int x, int y, const char* text)
{
    Surface s;
    if (CurrentSurface(&s))
        TextOn(&s, font, fore, back, key, x, y, text);
}

static void TextFillingItsArea(const char* font, int fore, int back, int key, int x, int y, const char* text)
{
    Surface s;
    if (!CurrentSurface(&s))
        return;
    s.clip.right = s_useX1;
    s.clip.bottom = s_useY1;
    TextOn(&s, font, fore, back, key, x, y, text);
}

void DdPixels(int x0, int y0, const char* picture)
{
    GafFrame* f = Picture(picture);
    if (s_cur == nullptr || f == nullptr)
        return;
    if (x0 < 0 || y0 < 0 || f->width > s_cur->width || f->height > s_cur->height || x0 > s_cur->width - f->width
        || y0 > s_cur->height - f->height)
        ReplayFail("a pixels item whose picture does not fit its target: ", picture);
    if (s_record != 0) {
        DlPixelsItem(s_cur, x0, y0, f->width, f->height, f->pixelsOrLayers);
        return;
    }
    for (int y = 0; y < f->height; y++)
        memcpy(s_cur->pixels + (size_t)(y0 + y) * s_cur->width + x0, f->pixelsOrLayers + (size_t)y * f->width, f->width);
}

void DdTerrain(const char* map, int sx, int sy, int x0, int y0, int x1, int y1)
{
    Surface s;
    if (!CurrentSurface(&s))
        return;
    char name[200];
    Unescape(map, name, sizeof name);
    if (strcmp(name, HarnessMapName()) != 0)
        ReplayFail("the list draws another map: ", name);
    long long mapWidth = (long long)(g_game->width / 2) * 32;
    long long mapHeight = (long long)(g_game->height / 2) * 32;
    if (sx < 0 || sy < 0 || x1 <= x0 || y1 <= y0 || (long long)sx + (x1 - x0) > mapWidth || (long long)sy + (y1 - y0) > mapHeight)
        ReplayFail("a terrain item whose scroll and size are outside the map: ", name);
    int left = g_game->rect.left, top = g_game->rect.top;
    int vw = g_game->viewWidth, vh = g_game->viewHeight;
    int oldX = g_game->scrollX, oldY = g_game->scrollY;
    g_game->rect.left = x0;
    g_game->rect.top = y0;
    g_game->viewWidth = x1 - x0;
    g_game->viewHeight = y1 - y0;
    g_game->scrollX = sx;
    g_game->scrollY = sy;
    DrawMapTiles(&s);
    g_game->rect.left = left;
    g_game->rect.top = top;
    g_game->viewWidth = vw;
    g_game->viewHeight = vh;
    g_game->scrollX = oldX;
    g_game->scrollY = oldY;
}

void DdProjectile(const char* piece, int ox, int oy, int oz, int hasTurn, int ax, int ay, int az)
{
    Surface s;
    if (!CurrentSurface(&s))
        return;
    if (!hasTurn && s_record == 0) {
        Skip("projectile with no turn");
        return;
    }
    if (!hasTurn)
        DisplayLogNoAngles();
    Vec3 offset;
    offset.x = ox;
    offset.y = oy;
    offset.z = oz;
    short angles[3] = {(short)ax, (short)ay, (short)az};
    DrawModel3doProjected(&s, &offset, (ProjectedModel*)PieceNamed(piece), angles);
}

void DdDebris(const char* piece, int colour, int ox, int oy, int oz, int ax, int ay, int az)
{
    Surface s;
    if (!CurrentSurface(&s))
        return;
    Object3D* object = (Object3D*)PieceNamed(piece);
    short angles[3] = {(short)ax, (short)ay, (short)az};
    if (DisplayLogWants())
        DisplayLogDebris(&s, object, colour, ox, oy, oz, angles);
    DisplayLogScope scope;
    DrawDebrisFaces(&s, object, colour, ox, oy, oz, angles[0], angles[1], angles[2]);
}

void DdShard(const char* picture, int colour, int ox, int oy, int oz, int ax, int ay, int az, const int* corners)
{
    Surface s;
    if (!CurrentSurface(&s))
        return;
    DebrisPiece* box = &g_game->slots[299];
    Face* faces = box->faces.get();
    Vec3* verts = box->verts.get();
    FaceFlags flags;
    flags.raw = 0;
    void* pic = nullptr;
    if (picture == nullptr) {
        flags.bits.a = 1;
    } else {
        pic = Picture(picture);
        if (pic == nullptr) {
            Skip("shard");
            return;
        }
    }
    for (int i = 0; i < box->faceCount; i++) {
        faces[i].flags = flags;
        faces[i].color = colour;
        faces[i].tex.pic = pic;
    }
    for (int i = 0; i < 8; i++) {
        verts[i].x = corners[i * 3];
        verts[i].y = corners[i * 3 + 1];
        verts[i].z = corners[i * 3 + 2];
    }
    Vec3 offset;
    offset.x = ox;
    offset.y = oy;
    offset.z = oz;
    short angles[3] = {(short)ax, (short)ay, (short)az};
    if (DisplayLogWants())
        DisplayLogShard(&s, &offset, box, angles);
    DisplayLogScope scope;
    DrawDebrisProjectedNative(&s, &offset, box, angles);
}

static void DrawItem(char** w, int n)
{
    const char* kind = w[0];
    int x0 = atoi(w[2]), y0 = atoi(w[3]), x1 = atoi(w[4]), y1 = atoi(w[5]);
    if (x0 >= x1 || y0 >= y1)
        return;
    if (TargetFor(w[1], x1, y1) == nullptr)
        return;
    DdTarget(w[1]);
    DdClip(x0, y0, x1, y1);
    if (strncmp(kind, "sprite", 6) == 0 || strcmp(kind, "lens") == 0) {
        if (n < 9) {
            Skip(kind);
            return;
        }
        int x = atoi(w[7]), y = atoi(w[8]);
        int extra = n >= 10 ? atoi(w[9]) : 0;
        if ((strcmp(kind, "sprite_lit") == 0 || strcmp(kind, "sprite_erase") == 0) && n < 10) {
            Skip(kind);
            return;
        }
        Sprite(kind, w[6], x, y, extra);
    } else if (strcmp(kind, "quad") == 0 && n >= 12) {
        int corners[8];
        int source[8];
        for (int i = 0; i < 4; i++) {
            Point p;
            Corner(w[7 + i], &p);
            corners[i * 2] = p.x;
            corners[i * 2 + 1] = p.y;
        }
        int whole = strcmp(w[11], "-") == 0;
        if (!whole) {
            FrameQuad q;
            Corners(w[11], &q);
            for (int i = 0; i < 4; i++) {
                source[i * 2] = q.p[i].x;
                source[i * 2 + 1] = q.p[i].y;
            }
        }
        DdQuad(w[6], corners, whole ? nullptr : source);
    } else if (strcmp(kind, "blit") == 0 && n >= 9) {
        if (s_record != 0 && FindTarget(w[6]) == nullptr)
            TargetFor(w[6], x1 - atoi(w[7]), y1 - atoi(w[8]));
        s_sourceWidth = x1 - atoi(w[7]);
        s_sourceHeight = y1 - atoi(w[8]);
        DdBlit(w[6], atoi(w[7]), atoi(w[8]));
        s_sourceWidth = 0;
        s_sourceHeight = 0;
    } else if (strcmp(kind, "copy") == 0 && n >= 13) {
        if (s_record != 0 && FindTarget(w[6]) == nullptr)
            TargetFor(w[6], atoi(w[9]) + 1, atoi(w[10]) + 1);
        DdCopy(w[6], atoi(w[7]), atoi(w[8]), atoi(w[9]), atoi(w[10]), atoi(w[11]), atoi(w[12]));
    } else if (strcmp(kind, "pixels") == 0 && n >= 7) {
        GafFrame* f = Picture(w[6]);
        if (f->width != x1 - x0 || f->height != y1 - y0)
            ReplayFail("a pixels item whose picture does not fit its area: ", w[6]);
        DdPixels(x0, y0, w[6]);
    } else if (strcmp(kind, "clear") == 0 && n >= 7) {
        ClearArea(x1, y1, atoi(w[6]));
    } else if (strcmp(kind, "fill") == 0 && n >= 7) {
        DdFill(x0, y0, x1, y1, atoi(w[6]));
    } else if (strcmp(kind, "fade") == 0 && n >= 7) {
        DdFade(x0, y0, x1, y1, atoi(w[6]));
    } else if (strcmp(kind, "gray") == 0) {
        DdGray(x0, y0, x1, y1);
    } else if (strcmp(kind, "dither") == 0 && n >= 7) {
        DdDither(x0, y0, x1, y1, atoi(w[6]));
    } else if (strcmp(kind, "outline") == 0 && n >= 11) {
        DdOutline(atoi(w[6]), atoi(w[7]), atoi(w[8]), atoi(w[9]), atoi(w[10]));
    } else if (strcmp(kind, "outline_lit") == 0 && n >= 11) {
        DdOutlineLit(atoi(w[6]), atoi(w[7]), atoi(w[8]), atoi(w[9]), atoi(w[10]));
    } else if (strcmp(kind, "line") == 0 && n >= 11) {
        DdLine(atoi(w[6]), atoi(w[7]), atoi(w[8]), atoi(w[9]), atoi(w[10]));
    } else if (strcmp(kind, "pixel") == 0 && n >= 9) {
        DdPixel(atoi(w[6]), atoi(w[7]), atoi(w[8]));
    } else if (strcmp(kind, "circle") == 0 && n >= 10) {
        DdCircle(atoi(w[6]), atoi(w[7]), atoi(w[8]), atoi(w[9]));
    } else if (strcmp(kind, "circle_dashed") == 0 && n >= 12) {
        DdCircleDashed(atoi(w[6]), atoi(w[7]), atoi(w[8]), atoi(w[9]), atoi(w[10]), atoi(w[11]));
    } else if (strcmp(kind, "polygon") == 0 && n >= 7) {
        int corners[512];
        int count = 0;
        for (int i = 7; i < n && count < 256; i++) {
            Point p;
            Corner(w[i], &p);
            corners[count * 2] = p.x;
            corners[count * 2 + 1] = p.y;
            count++;
        }
        DdPolygon(atoi(w[6]), corners, count);
    } else if (strcmp(kind, "text") == 0 && n >= 13) {
        char text[400];
        Unescape(w[12], text, sizeof text);
        TextFillingItsArea(w[6], atoi(w[7]), atoi(w[8]), atoi(w[9]), atoi(w[10]), atoi(w[11]), text);
    } else if (strcmp(kind, "model") == 0 || strcmp(kind, "cargo") == 0) {
        Skip(kind);
    } else if (strcmp(kind, "projectile") == 0 && n >= 13) {
        int turned = strcmp(w[10], "-") != 0;
        DdProjectile(w[6], atoi(w[7]), atoi(w[8]), atoi(w[9]), turned, turned ? atoi(w[10]) : 0, turned ? atoi(w[11]) : 0,
                     turned ? atoi(w[12]) : 0);
    } else if (strcmp(kind, "debris") == 0 && n >= 14) {
        DdDebris(w[6], atoi(w[7]), atoi(w[8]), atoi(w[9]), atoi(w[10]), atoi(w[11]), atoi(w[12]), atoi(w[13]));
    } else if (strcmp(kind, "shard") == 0 && n >= 21) {
        char** f = w + 6;
        int corners[24];
        for (int i = 0; i < 8; i++) {
            const char* v = f[7 + i];
            corners[i * 3] = atoi(v);
            v = strchr(v, ',');
            corners[i * 3 + 1] = v != nullptr ? atoi(v + 1) : 0;
            v = v != nullptr ? strchr(v + 1, ',') : nullptr;
            corners[i * 3 + 2] = v != nullptr ? atoi(v + 1) : 0;
        }
        if (f[0][0] == '#')
            DdShard(nullptr, atoi(f[0] + 1), atoi(f[1]), atoi(f[2]), atoi(f[3]), atoi(f[4]), atoi(f[5]), atoi(f[6]), corners);
        else if (strcmp(f[0], "-") == 0)
            Skip("shard with no face");
        else
            DdShard(f[0], 0, atoi(f[1]), atoi(f[2]), atoi(f[3]), atoi(f[4]), atoi(f[5]), atoi(f[6]), corners);
    } else if (strcmp(kind, "terrain") == 0 && n >= 9) {
        DdTerrain(w[6], atoi(w[7]), atoi(w[8]), x0, y0, x1, y1);
    } else {
        Skip(kind);
    }
}

static void LoadPalette(const char* hash)
{
    if (strcmp(hash, s_paletteHash) == 0)
        return;
    unsigned char* pal = (unsigned char*)HAPI_LoadFile("palettes\\PALETTE.PAL", nullptr);
    if (pal == nullptr)
        ReplayFail("cannot load palettes\\PALETTE.PAL", nullptr);
    for (int i = 0; i < 256; i++) {
        s_palette[i * 4] = pal[i * 4];
        s_palette[i * 4 + 1] = pal[i * 4 + 1];
        s_palette[i * 4 + 2] = pal[i * 4 + 2];
        s_palette[i * 4 + 3] = 0;
    }
    unsigned long long h = HashBytes(s_palette, 1024);
    char text[20];
    sprintf(text, "%08x%08x", (unsigned)(h >> 32), (unsigned)h);
    if (strcmp(text, hash) != 0)
        ReplayFail("no palette file has the hash ", hash);
    strcpy(s_paletteHash, hash);
}

static void WriteFrame(unsigned tick)
{
    Target* screen = FindTarget("screen");
    char directory[] = "frames";
    char path[40];
    MakeDirectoryPath(directory);
    sprintf(path, "frames\\%u.bin", tick);
    FILE* f = fopen(path, "wb");
    if (f == nullptr)
        ReplayFail("cannot write ", path);
    const int width = HarnessScreenWidth();
    const int height = HarnessScreenHeight();
    unsigned char header[16] = { 'B', 'T', 'F', 'R', 1, 0, (unsigned char)width, (unsigned char)(width >> 8),
        (unsigned char)height, (unsigned char)(height >> 8), 0, 0, (unsigned char)tick, (unsigned char)(tick >> 8),
        (unsigned char)(tick >> 16), (unsigned char)(tick >> 24) };
    fwrite(header, sizeof header, 1, f);
    fwrite(s_palette, sizeof s_palette, 1, f);
    for (int y = 0; y < height; y++)
        fwrite(screen->pixels + (size_t)y * screen->width, 1, width, f);
    fclose(f);
}

static char* ReadAll(const char* path)
{
    FILE* f = fopen(path, "rb");
    if (f == nullptr)
        ReplayFail("cannot read ", path);
    fseek(f, 0, SEEK_END);
    long size = ftell(f);
    if (size < 0)
        ReplayFail("cannot read ", path);
    fseek(f, 0, SEEK_SET);
    char* text = (char*)malloc((size_t)size + 1);
    if (text == nullptr || fread(text, 1, (size_t)size, f) != (size_t)size)
        ReplayFail("cannot read ", path);
    text[size] = '\0';
    fclose(f);
    return text;
}

static void RestartSequences()
{
    for (int i = 0; i < g_game->count_148e7; i++) {
        Handle* v = (Handle*)((void**)g_game->data_148eb)[i];
        if (v->src == nullptr)
            ReplayFail("a picture sequence that has already ended", nullptr);
        InitGafSequence(v, v->src, 0);
    }
}

static char s_wantedPalette[20];
static int s_frameNumber;
static int s_frameTick;
static int s_frameSteps;
static int s_frameList;
static char s_cursorName[300];
static int s_cursorX, s_cursorY;
static unsigned s_replayFrames;
static unsigned long long s_replayWritten;
static const unsigned* s_replayTicks;
static unsigned s_replayTickCount;

void DdFrameBegin(int frame, int tick, int steps)
{
    s_frameNumber = frame;
    s_frameTick = tick;
    s_frameSteps = steps;
    s_tick = (unsigned)tick;
    s_cursorName[0] = '\0';
}

void DdPalette(const unsigned char* entries)
{
    memcpy(s_palette, entries, sizeof s_palette);
    s_paletteHash[0] = '\0';
}

void DdCursor(const char* picture, int x, int y)
{
    strncpy(s_cursorName, picture != nullptr ? picture : "-", sizeof s_cursorName - 1);
    s_cursorName[sizeof s_cursorName - 1] = '\0';
    s_cursorX = x;
    s_cursorY = y;
}

static int CursorPicture(DlPicture* out)
{
    if (s_cursorName[0] == '\0' || strcmp(s_cursorName, "-") == 0)
        return 0;
    GafFrame* f = nullptr;
    if (s_cursorName[0] == '@' || s_cursorName[0] == '?') {
        f = Picture(s_cursorName);
    } else {
        char text[300];
        strncpy(text, s_cursorName, sizeof text - 1);
        text[sizeof text - 1] = '\0';
        char* entry = strrchr(text, ':');
        if (entry == nullptr)
            ReplayFail("a cursor name without its entry: ", s_cursorName);
        *entry++ = '\0';
        char file[300];
        char entryName[100];
        Unescape(text, file, sizeof file);
        Unescape(entry, entryName, sizeof entryName);
        int* base = GafFile(file);
        for (int i = 0; i < (short)base[1] && f == nullptr; i++) {
            unsigned char* record = (unsigned char*)base[3 + i];
            if (strcmp((const char*)(record + 8), entryName) == 0)
                f = (GafFrame*)*(int*)(record + 0x28);
        }
        if (f == nullptr)
            ReplayFail("no such cursor ", s_cursorName);
    }
    if (f == nullptr)
        return 0;
    out->key = f;
    out->pixels = f->pixelsOrLayers;
    out->width = f->width;
    out->height = f->height;
    out->compressed = f->compressed;
    out->layered = f->layers;
    out->xOffset = f->xOffset;
    out->yOffset = f->yOffset;
    out->transparency = f->transparency;
    return 1;
}

static int PaletteHashIs(const unsigned char* palette, const char* hash)
{
    unsigned long long h = HashBytes(palette, 1024);
    char text[20];
    sprintf(text, "%08x%08x", (unsigned)(h >> 32), (unsigned)h);
    return strcmp(text, hash) == 0;
}

static void ResolvePalette(const char* hash)
{
    if (hash[0] == '\0' || strcmp(hash, s_paletteHash) == 0)
        return;
    unsigned char candidate[1024];
    memset(candidate, 0, sizeof candidate);
    if (!PaletteHashIs(candidate, hash)) {
        unsigned char* pal = (unsigned char*)HAPI_LoadFile("palettes\\PALETTE.PAL", nullptr);
        int found = 0;
        if (pal != nullptr) {
            for (int i = 0; i < 256; i++) {
                candidate[i * 4] = pal[i * 4];
                candidate[i * 4 + 1] = pal[i * 4 + 1];
                candidate[i * 4 + 2] = pal[i * 4 + 2];
                candidate[i * 4 + 3] = 0;
            }
            found = PaletteHashIs(candidate, hash);
        }
        for (int k = 0; !found && k < s_pcxCount; k++) {
            int length = HAPI_FileLengthByName(s_pcxNames[k]);
            unsigned char* file = length >= 769 ? (unsigned char*)HAPI_LoadFile(s_pcxNames[k], nullptr) : nullptr;
            if (file == nullptr)
                continue;
            const unsigned char* rgb = file + length - 768;
            for (int i = 0; i < 256; i++) {
                candidate[i * 4] = rgb[i * 3];
                candidate[i * 4 + 1] = rgb[i * 3 + 1];
                candidate[i * 4 + 2] = rgb[i * 3 + 2];
                candidate[i * 4 + 3] = 0;
            }
            found = PaletteHashIs(candidate, hash);
        }
        for (int k = 0; !found && k < s_pcxCount; k++) {
            int length = HAPI_FileLengthByName(s_pcxNames[k]);
            unsigned char* file = length >= 769 ? (unsigned char*)HAPI_LoadFile(s_pcxNames[k], nullptr) : nullptr;
            if (file == nullptr)
                continue;
            const unsigned char* rgb = file + length - 768;
            unsigned char target[1024];
            int delta[1024];
            memset(target, 0, sizeof target);
            memset(candidate, 0, sizeof candidate);
            for (int i = 0; i < 256; i++) {
                for (int c = 0; c < 3; c++) {
                    target[i * 4 + c] = rgb[i * 3 + c];
                    delta[i * 4 + c] = target[i * 4 + c] == 0 ? 0 : (target[i * 4 + c] / 5 > 1 ? target[i * 4 + c] / 5 : 1);
                }
                delta[i * 4 + 3] = 0;
            }
            for (int step = 0; !found && step < 256; step++) {
                int same = 1;
                for (int j = 0; j < 1024; j++) {
                    int v = candidate[j] + delta[j];
                    candidate[j] = (unsigned char)(v > target[j] ? target[j] : v);
                    same = same && candidate[j] == target[j];
                }
                found = PaletteHashIs(candidate, hash);
                if (same)
                    break;
            }
        }
        if (!found)
            ReplayFail("no palette is known with the hash ", hash);
    }
    memcpy(s_palette, candidate, sizeof s_palette);
    strcpy(s_paletteHash, hash);
}

void DdFrameEnd(void)
{
    DrawPendingModel();
    ResolvePalette(s_wantedPalette);
    DlPicture cursor;
    int shown = CursorPicture(&cursor);
    DlFrameEnd((unsigned)s_frameNumber, (unsigned)s_frameTick, (unsigned)s_frameSteps, s_palette, s_frameList,
               shown ? &cursor : nullptr, s_cursorX, s_cursorY);
}

void DdModelLine(const char* line)
{
    DrawPendingModel();
    if (strlen(line) >= sizeof s_pending[0])
        ReplayFail("a model item too long", nullptr);
    strcpy(s_pending[s_pendingCount++], line);
}

void DdCargoLine(const char* line)
{
    if (s_pendingCount <= 0 || s_pendingCount > kMaxCargo || strlen(line) >= sizeof s_pending[0])
        ReplayFail("a cargo item without its model", nullptr);
    strcpy(s_pending[s_pendingCount++], line);
}

static void RunLine(char* line, int host)
{
    static char* words[kMaxWords];
    int queued = 0;
    if (strncmp(line, "model ", 6) == 0) {
        DrawPendingModel();
        queued = 1;
    } else if (strncmp(line, "cargo ", 6) == 0) {
        queued = s_pendingCount > 0 && s_pendingCount <= kMaxCargo;
    } else {
        DrawPendingModel();
    }
    if (queued) {
        if (strlen(line) >= sizeof s_pending[0])
            ReplayFail("a model item too long", nullptr);
        strcpy(s_pending[s_pendingCount++], line);
        return;
    }
    int n = Split(line, words);
    if (n == 0) {
    } else if (strcmp(words[0], "bt-display") == 0) {
    } else if (strcmp(words[0], "picture") == 0) {
        DefinePicture(words, n, line);
    } else if (strcmp(words[0], "frame") == 0 && n >= 5) {
        DdFrameBegin(atoi(words[1]), atoi(words[2]), atoi(words[3]));
        if (host == 0) {
            for (int step = atoi(words[3]); step > 0; step--)
                StepAllGafSequences();
            s_replayFrames++;
        }
        if (host != 0)
            strncpy(s_wantedPalette, words[4], sizeof s_wantedPalette - 1);
        else
            LoadPalette(words[4]);
    } else if (strcmp(words[0], "cursor") == 0) {
        if (host != 0) {
            DdCursor(n >= 2 ? words[1] : "-", n >= 4 ? atoi(words[2]) : 0, n >= 4 ? atoi(words[3]) : 0);
            DdFrameEnd();
        } else {
            for (unsigned i = 0; i < s_replayTickCount; i++) {
                if (s_replayTicks[i] == (unsigned)s_frameTick && (s_replayWritten & (1ull << i)) == 0) {
                    WriteFrame((unsigned)s_frameTick);
                    s_replayWritten |= 1ull << i;
                }
            }
        }
    } else if (n >= 6) {
        DrawItem(words, n);
    }
}

static const char* s_interfaceItems = "";
static char* s_frameLines = nullptr;
static size_t s_frameUsed = 0;
static size_t s_frameCapacity = 0;

void DdInterfaceItems(const char* ordinals)
{
    s_interfaceItems = ordinals;
}

static int InBattleBox(const char* line)
{
    char kind[32], target[128];
    int x0, y0, x1, y1;
    if (sscanf(line, "%31s %127s %d %d %d %d", kind, target, &x0, &y0, &x1, &y1) != 6)
        return 0;
    if (strcmp(target, "screen") != 0 || strcmp(kind, "pixels") == 0 || strcmp(kind, "picture") == 0 || strcmp(kind, "frame") == 0
        || strcmp(kind, "cursor") == 0)
        return 0;
    return x0 < x1 && y0 < y1 && x0 >= DL_BATTLE_X0 && y0 >= DL_BATTLE_Y0 && x1 <= DL_BATTLE_X1 && y1 <= DL_BATTLE_Y1;
}

static int IsItemLine(const char* line)
{
    return strncmp(line, "frame ", 6) != 0 && strncmp(line, "picture ", 8) != 0 && strncmp(line, "cursor ", 7) != 0
        && strncmp(line, "bt-display", 10) != 0;
}

static void RunFrame(char* lines, size_t used)
{
    const char* next = s_interfaceItems;
    long ordinal = 0;
    for (size_t at = 0; at < used;) {
        char* line = lines + at;
        at += strlen(line) + 1;
        int forced = 0;
        if (IsItemLine(line)) {
            char* end;
            long wanted = strtol(next, &end, 10);
            if (end != next && wanted == ordinal) {
                forced = InBattleBox(line);
                next = end;
            }
            ordinal++;
        }
        if (forced) {
            DrawPendingModel();
            DlForceInterface(1);
        }
        RunLine(line, 1);
        DlForceInterface(0);
    }
}

int DdFeedLine(const char* line)
{
    size_t length = strlen(line) + 1;
    if (strncmp(line, "frame ", 6) == 0)
        s_frameUsed = 0;
    if (s_frameUsed + length > s_frameCapacity) {
        s_frameCapacity = (s_frameUsed + length) * 2;
        char* grown = (char*)realloc(s_frameLines, s_frameCapacity);
        if (grown == nullptr)
            ReplayFail("no memory for a display frame", nullptr);
        s_frameLines = grown;
    }
    memcpy(s_frameLines + s_frameUsed, line, length);
    s_frameUsed += length;
    if (strncmp(line, "cursor ", 7) == 0)
        RunFrame(s_frameLines, s_frameUsed);
    return 0;
}

void DdHostOpen(int list)
{
    s_record = 1;
    s_frameList = list;
}

void DisplayReplayRun(const char* path, const unsigned* frameTicks, unsigned frameCount)
{
    DlEnter();
    char* text = ReadAll(path);
    Measure(text);
    RestartSequences();
    s_replayWritten = 0;
    if (frameCount > 8 * sizeof s_replayWritten)
        ReplayFail("more frames ticks than the replay marks", nullptr);
    s_replayTicks = frameTicks;
    s_replayTickCount = frameCount;
    s_replayFrames = 0;
    for (char* line = text; line != nullptr && *line != '\0';) {
        char* next = strchr(line, '\n');
        if (next != nullptr)
            *next = '\0';
        RunLine(line, 0);
        line = next != nullptr ? next + 1 : nullptr;
    }
    char msg[200];
    sprintf(msg, "testreplay: %u frames replayed\n", s_replayFrames);
    host_log(msg);
    for (int i = 0; i < s_skippedCount; i++) {
        sprintf(msg, "testreplay: %d %s items not drawn\n", s_skipped[i].count, s_skipped[i].kind);
        host_log(msg);
    }
    free(text);
    host_exit(0);
}
