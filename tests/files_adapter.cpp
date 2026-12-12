#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <io.h>
#include <direct.h>
#include <vector>

#include "../interfaces/seams.h"
#include "../interfaces/files.h"
#include "../interfaces/host.h"
#include "../link/globals.h"
#include "../src/util/engine_services.h"
#include "../src/files/files_impl.h"
#include "../src/files/file_handle.h"
#include "../src/files/hpi.h"
#include "../src/graphics/display.h"
#include "../src/graphics/surface.h"
#include "../src/graphics/gaf_frame.h"
#include "../src/graphics/object3do.h"
#include "../src/graphics/piece_frame.h"
#include "../src/graphics/pcx.h"
#include "../src/util/vec3.h"
#include "../src/harness/display_game.h"
#include "../src/harness/replay.h"
#include "../src/state/sim_globals.h"
#include "../src/game/cd_check.h"
#include "../src/util/sha256.h"
#include "../src/game/main.h"

Seams g_seams;
SimGlobals* g_simGlobals = 0;
char* g_squashWindow;

static FilesSeam s_files;
static char s_display[sizeof(Display)];
static char s_gameDir[0x200];
static FILE* s_out;
static const char* s_fault = "";

static bool Fault(const char* name)
{
    return strcmp(s_fault, name) == 0;
}

Display* GetDisplay(void)
{
    return (Display*)s_display;
}

ReplayGate& ReplayGateRef()
{
    static ReplayGate gate;
    return gate;
}

SimGlobals& __stdcall SimCreate()
{
    static char storage[sizeof(SimGlobals)];
    return *(SimGlobals*)storage;
}

void* __cdecl GameAllocIgnoreTag(const char*, unsigned int size)
{
    return malloc(size ? size : 1);
}

void* __cdecl GameReallocTagged(void* p, const char*, unsigned int size)
{
    return realloc(p, size ? size : 1);
}

void __cdecl GameFreeThunk(void* p)
{
    free(p);
}

void* __cdecl SimAlloc(unsigned int size)
{
    return malloc(size ? size : 1);
}

char* __cdecl GameStrdup(const char* s)
{
    char* p = (char*)malloc(strlen(s) + 1);
    strcpy(p, s);
    return p;
}

int __stdcall ComputeChecksum(unsigned char* data, int len)
{
    int sum = 0;
    for (int i = 0; i < len; i++)
        sum += data[i];
    return sum;
}

void __cdecl AllocNotifyNop(int) {}

void __cdecl LoadDataRegister(const void*, unsigned) {}
void __cdecl LoadDataRegisterModel(const void*, unsigned) {}
void __cdecl LoadDataRegisterCob(const void*, unsigned) {}

void __stdcall ChdirToExeDirectory()
{
    _chdir(s_gameDir);
}

StringRef::StringRef()
{
    int* block = (int*)malloc(sizeof(int) + 1);
    *block = 1;
    data = (char*)(block + 1);
    *data = 0;
}

StringRef::StringRef(const StringRef& other)
{
    data = other.data;
    ((int*)data)[-1]++;
}

StringRef::StringRef(const char* text)
{
    if (text == 0)
        text = "";
    int* block = (int*)malloc(strlen(text) + 1 + sizeof(int));
    *block = 1;
    data = (char*)(block + 1);
    strcpy(data, text);
}

void StringRef::ReleaseRef()
{
    if (--((int*)data)[-1] == 0)
        free((int*)data - 1);
}

StringRef* StringRef::Assign(const StringRef* other)
{
    ((int*)other->data)[-1]++;
    ReleaseRef();
    data = other->data;
    return this;
}

StringRef* StringRef::AssignText(const char* text)
{
    StringRef copy(text);
    Assign(&copy);
    return this;
}

void* __stdcall LoadGaf(char* name);
void __stdcall FreeCobScript(int key);
extern "C" void __cdecl BlitCompressedLit(unsigned char* pixels, int pitch, void* drect, void* runs, void* srect,
                                          unsigned char* table);

struct BlitSourceView;

int __stdcall LockScreen(Surface*) { abort(); }
int __stdcall UnlockScreen(Surface*) { abort(); }
Rect* Surface::GetClipRect(Rect*) { abort(); }
void __stdcall ResetClipRect(int*) { abort(); }
void __stdcall UnlockAllScreens(void) { abort(); }
void __stdcall FreeSurface(Surface*) { abort(); }
void __stdcall CopySurfaceRect(Surface*, Surface*, Rect*, Point*) { abort(); }
PcxBitmap* __stdcall AllocSurface(char*, int, int) { abort(); }
void __stdcall ReleaseDirectDraw(Display*) { abort(); }
void HOST_CALL host_window_set_topmost(int) { abort(); }
void __cdecl BlitRect(Surface*, Surface*, Rect*, Rect*) { abort(); }
void __cdecl BlitRectKeyed(Surface*, Surface*, Rect*, Rect*, int) { abort(); }
void __cdecl BlitRectShadow(Surface*, Surface*, Rect*, Rect*, int, unsigned char*) { abort(); }
void __cdecl BlitRectRemapDest(Surface*, Surface*, Rect*, Rect*, int, unsigned char*) { abort(); }
void __cdecl BlitRectBlended(Surface*, BlitSourceView*, Rect*, Rect*, int, unsigned char*) { abort(); }
void __cdecl BlitCompressed(unsigned char*, int, Rect*, void*, Rect*) { abort(); }
void __cdecl BlitCompressedShadow(unsigned char*, int, Rect*, void*, Rect*, unsigned char*) { abort(); }
void __cdecl BlitCompressedBlended(unsigned char*, int, Rect*, GafFrame**, Rect*, unsigned char*) { abort(); }
void __cdecl BlitCompressedLit(unsigned char*, int, Rect*, GafFrame**, Rect*, unsigned char*) { abort(); }

int DlWants() { return 0; }
void DlEnter() {}
void DlLeave() {}
void DisplayLogSprite(int, Surface*, GafFrame*, int, int, int) {}
void DisplayLogClearFrame(GafFrame*, int) {}
void DisplayLogAllocFrame(GafFrame*, const char*) {}
void DisplayLogGaf(const char*, void*) {}
void DisplayLog3do(const char*, Object3do*) {}
void HarnessNoteModel(const char*, const void*) {}

static void Emit(const char* text)
{
    fputs(text, s_out);
}

void __stdcall FatalError(const char*)
{
    Emit("fatal\tnull\n");
    fclose(s_out);
    exit(0);
}

extern "C" int __stdcall uncompress(unsigned char* dest, unsigned long* destLen, const unsigned char* source, unsigned long sourceLen);
extern "C" int __stdcall compress(unsigned char* dest, unsigned long* destLen, const unsigned char* source, unsigned long sourceLen);

int __stdcall _uncompress(unsigned char* dest, unsigned long* destLen, unsigned char* source, unsigned long sourceLen)
{
    return uncompress(dest, destLen, source, sourceLen);
}

void __stdcall _compress(char* out, int* outSize, char* in, int size)
{
    unsigned long n = (unsigned long)*outSize;
    compress((unsigned char*)out, &n, (const unsigned char*)in, (unsigned long)size);
    *outSize = (int)n;
}

struct ArchiveDirectory;
void __stdcall HAPI_RelocateDirectory(ArchiveDirectory* h, int delta);

void __stdcall HAPI_RelocateDirectory(int name, int base)
{
    HAPI_RelocateDirectory((ArchiveDirectory*)name, base);
}

static void __stdcall ListDirectoryThunk(const char* path, int dirsOnly, FileNameList* list)
{
    ListDirectory(path, dirsOnly, (std::vector<StringRef>*)list);
}

static void __stdcall FindFilesRecursiveThunk(const char* path, const char* pat, FileNameList* tree, int state, int recursive)
{
    FindFilesRecursive(path, pat, (std::vector<StringRef>*)tree, state, recursive);
}

static void InitSeam()
{
    s_files.OpenRead = HAPI_OpenFileRead;
    s_files.Close = HAPI_CloseFile;
    s_files.IsInArchive = HAPI_IsInArchive;
    s_files.Seek = HAPI_SeekFile;
    s_files.Tell = HAPI_TellFile;
    s_files.Read = HAPI_readfromfile;
    s_files.Length = HAPI_FileLength;
    s_files.LengthByName = HAPI_FileLengthByName;
    s_files.ReadAt = HAPI_ReadFileAt;
    s_files.Load = HAPI_LoadFile;
    s_files.MatchWildcard = MatchWildcard;
    s_files.FindFirst = HAPI_FindFirst;
    s_files.FindNext = HAPI_FindNext;
    s_files.FindClose = HAPI_FindClose;
    s_files.CountDirectoryEntries = CountDirectoryEntries;
    s_files.ListDirectory = ListDirectoryThunk;
    s_files.FindFilesRecursive = FindFilesRecursiveThunk;
    s_files.AddArchive = HAPI_AddArchive;
    s_files.CloseArchive = HAPI_CloseArchive;
    s_files.DropMissingArchives = HAPI_DropMissingArchives;
    s_files.ResolveShadowedFiles = HAPI_ResolveShadowedFiles;
    g_seams.files = &s_files;
}

struct Text {
    std::vector<char> buf;
    void Add(const char* s) { buf.insert(buf.end(), s, s + strlen(s)); }
    void Char(char c) { buf.push_back(c); }
    void Int(long long v)
    {
        char tmp[32];
        sprintf(tmp, "%I64d", v);
        Add(tmp);
    }
    void Str(const char* s)
    {
        Char('"');
        for (const unsigned char* p = (const unsigned char*)s; *p; p++) {
            if (*p == '"' || *p == '\\') {
                Char('\\');
                Char((char)*p);
            } else if (*p < 0x20 || *p >= 0x7f) {
                char tmp[8];
                sprintf(tmp, "\\u%04x", *p);
                Add(tmp);
            } else {
                Char((char)*p);
            }
        }
        Char('"');
    }
    void Null() { Add("null"); }
};

static void EmitResult(const char* op, Text& value)
{
    value.Char(0);
    fprintf(s_out, "%s\t%s\n", op, &value.buf[0]);
    fflush(s_out);
}

static void Digest(Text& t, const void* data, int len)
{
    char hex[65];
    Sha256Hex((const unsigned char*)data, len > 0 ? (unsigned int)len : 0, hex);
    t.Str(hex);
}

static std::vector<FileHandle*> s_handles;

static FileHandle* HandleOf(const char* id)
{
    int i = atoi(id);
    if (i < 1 || i > (int)s_handles.size())
        return 0;
    return s_handles[i - 1];
}

static bool Missing(const char* name)
{
    if (!Fault("case"))
        return false;
    for (const char* p = name; *p; p++) {
        if (*p >= 'A' && *p <= 'Z')
            return true;
    }
    return false;
}

static void SwapFirst(std::vector<std::vector<char> >& items)
{
    if (Fault("swap") && items.size() >= 2) {
        std::vector<char> t = items[0];
        items[0] = items[1];
        items[1] = t;
    }
}

static void Array(Text& t, std::vector<std::vector<char> >& items)
{
    t.Char('[');
    for (unsigned int i = 0; i < items.size(); i++) {
        if (i)
            t.Char(',');
        t.buf.insert(t.buf.end(), items[i].begin(), items[i].end());
    }
    t.Char(']');
}

static std::vector<char> StrItem(const char* s)
{
    Text t;
    t.Str(s);
    return t.buf;
}

static const char* BaseName(const char* path)
{
    const char* slash = strrchr(path, '\\');
    return slash ? slash + 1 : path;
}

static const char* ArchiveName(OPENHAPIFILE* archive)
{
    return BaseName((const char*)archive + OPENHAPIFILE_NAME_OFFSET);
}

static void OpMount(Text& t)
{
    RegisterDataArchives();
    Display* d = GetDisplay();
    if (Fault("budget") && d->count > 0)
        d->count--;
    std::vector<std::vector<char> > items;
    for (int i = 0; i < d->count; i++)
        items.push_back(StrItem(ArchiveName(d->files[i])));
    if (Fault("mountall")) {
        struct _finddata_t fd;
        long h = _findfirst("*.hpi", &fd);
        if (h != -1) {
            do {
                bool seen = false;
                for (int i = 0; i < d->count; i++)
                    seen = seen || _strcmpi(ArchiveName(d->files[i]), fd.name) == 0;
                if (!seen)
                    items.push_back(StrItem(fd.name));
            } while (_findnext(h, &fd) == 0);
            _findclose(h);
        }
    }
    Array(t, items);
    if (Fault("winner")) {
        for (int i = 0, j = d->count - 1; i < j; i++, j--) {
            OPENHAPIFILE* x = d->files[i];
            d->files[i] = d->files[j];
            d->files[j] = x;
        }
    }
}

static void OpFind(Text& t, const char* path, int state, int recursive)
{
    struct _finddata_t fd;
    std::vector<std::vector<char> > items;
    int h = g_seams.files->FindFirst(path, &fd, state, (char)recursive);
    if (h != -1) {
        do {
            Text e;
            e.Char('[');
            e.Str(fd.name);
            e.Char(',');
            e.Int(fd.attrib & 0x11);
            e.Char(',');
            e.Int((long long)(unsigned long)fd.size);
            e.Char(']');
            items.push_back(e.buf);
        } while (g_seams.files->FindNext(h, &fd) == 0);
        g_seams.files->FindClose(h);
    }
    SwapFirst(items);
    Array(t, items);
}

static void Names(Text& t, std::vector<StringRef>& names)
{
    std::vector<std::vector<char> > items;
    for (unsigned int i = 0; i < names.size(); i++)
        items.push_back(StrItem(names[i].ptr));
    SwapFirst(items);
    Array(t, items);
}

static void Double(Text& t, double v)
{
    unsigned int w[2];
    memcpy(w, &v, 8);
    char tmp[32];
    sprintf(tmp, "%08x%08x", w[1], w[0]);
    t.Str(tmp);
}

static void Record(Text& t, TdfRecord* r)
{
    t.Add("{\"name\":");
    t.Str(r->name);
    t.Add(",\"fields\":[");
    int n = r->GetFieldCount();
    for (int i = 0; i < n; i++) {
        int k = Fault("tdforder") ? n - 1 - i : i;
        char* key = r->entries.v.first[k].key.ptr;
        if (i)
            t.Char(',');
        t.Char('[');
        t.Str(key);
        t.Char(',');
        t.Str(r->entries.v.first[k].value.ptr);
        t.Char(',');
        t.Str((char*)r->FindFieldValue(key));
        t.Char(',');
        t.Int(r->GetFieldInt(key, 0));
        t.Char(',');
        int fixed = 0;
        r->GetFieldFixed(&fixed, key, 0);
        t.Int(fixed);
        t.Char(',');
        Double(t, r->GetFieldDouble(key, 0.0));
        t.Char(']');
    }
    t.Add("],\"records\":[");
    int m = r->GetSubRecordCount();
    for (int i = 0; i < m; i++) {
        if (i)
            t.Char(',');
        Record(t, r->GetSubRecord(i));
    }
    t.Add("]}");
}

static void NameOrNull(Text& t, const char* s)
{
    if (s)
        t.Str(s);
    else
        t.Null();
}

static void OpCob(Text& t, const char* name)
{
    int* w = (int*)LoadCobScript((char*)name);
    if (!w) {
        t.Null();
        return;
    }
    t.Add("{\"version\":");
    t.Int(w[0]);
    t.Add(",\"scripts\":[");
    for (int i = 0; i < w[1]; i++) {
        int k = Fault("cobswap") && w[1] >= 2 && i < 2 ? 1 - i : i;
        if (i)
            t.Char(',');
        t.Char('[');
        t.Str(((char**)w[7])[k]);
        t.Char(',');
        t.Int(((int*)w[6])[i]);
        t.Char(']');
    }
    t.Add("],\"pieces\":[");
    for (int i = 0; i < w[2]; i++) {
        if (i)
            t.Char(',');
        t.Str(((char**)w[8])[i]);
    }
    t.Add("],\"statics\":");
    t.Int(w[4]);
    t.Add(",\"pairs\":[");
    for (int i = 0; i < w[5]; i++) {
        if (i)
            t.Char(',');
        t.Char('[');
        t.Int(((int*)w[10])[2 * i]);
        t.Char(',');
        t.Int(((int*)w[10])[2 * i + 1] - (int)w);
        t.Char(']');
    }
    t.Add("],\"code\":[");
    for (int i = 0; i < w[3]; i++) {
        if (i)
            t.Char(',');
        t.Int(((int*)w[9])[i]);
    }
    t.Add("]}");
    FreeCobScript((int)w);
}

static bool s_shortened;

static void Pixels(Text& t, GafFrame* f)
{
    int w = f->width, h = f->height;
    std::vector<int> px(w * h);
    if (f->compressed) {
        static unsigned char identity[256];
        for (int i = 0; i < 256; i++)
            identity[i] = (unsigned char)i;
        std::vector<unsigned char> low(w * h + 1, 0x00), high(w * h + 1, 0xff);
        Rect r = {0, 0, w - 1, h - 1};
        BlitCompressedLit(&low[0], w, &r, f->pixelsOrLayers, &r, identity);
        BlitCompressedLit(&high[0], w, &r, f->pixelsOrLayers, &r, identity);
        for (int i = 0; i < w * h; i++)
            px[i] = low[i] == high[i] ? low[i] : -1;
        if (Fault("gafshort") && !s_shortened) {
            int i = 0;
            while (i < w * h && px[i] < 0)
                i++;
            while (i + 1 < w * h && px[i + 1] >= 0 && (i + 1) % w)
                i++;
            if (i < w * h) {
                px[i] = -1;
                s_shortened = true;
            }
        }
    } else {
        for (int i = 0; i < w * h; i++)
            px[i] = f->pixelsOrLayers[i];
    }
    t.Char('[');
    for (int y = 0; y < h; y++) {
        if (y)
            t.Char(',');
        t.Char('[');
        for (int x = 0; x < w; x++) {
            if (x)
                t.Char(',');
            if (px[y * w + x] < 0)
                t.Null();
            else
                t.Int(px[y * w + x]);
        }
        t.Char(']');
    }
    t.Char(']');
}

static bool Frame(Text& t, GafFrame* f, int duration, bool top)
{
    t.Add("{\"width\":");
    t.Int(f->width);
    t.Add(",\"height\":");
    t.Int(f->height);
    t.Add(",\"x\":");
    t.Int(f->xOffset);
    t.Add(",\"y\":");
    t.Int(f->yOffset);
    t.Add(",\"transparent\":");
    t.Int(f->transparency);
    t.Add(",\"compressed\":");
    t.Int(f->compressed);
    t.Add(",\"blend\":");
    t.Int(f->blend);
    if (top) {
        t.Add(",\"duration\":");
        t.Int(duration);
    }
    if (f->layers > 0) {
        if (!top)
            return false;
        t.Add(",\"frames\":[");
        for (int i = 0; i < f->layers; i++) {
            if (i)
                t.Char(',');
            if (!Frame(t, ((GafFrame**)f->pixelsOrLayers)[i], 0, false))
                return false;
        }
        t.Char(']');
    } else {
        t.Add(",\"pixels\":");
        Pixels(t, f);
    }
    t.Char('}');
    return true;
}

static bool OpGaf(Text& t, const char* name)
{
    int* base = (int*)LoadGaf((char*)name);
    if (!base) {
        t.Null();
        return true;
    }
    bool ok = true;
    t.Char('[');
    for (int i = 0; i < (short)base[1] && ok; i++) {
        unsigned char* e = (unsigned char*)base[3 + i];
        if (i)
            t.Char(',');
        t.Add("{\"name\":");
        t.Str((const char*)e + 8);
        t.Add(",\"loop\":");
        t.Int(e[2]);
        t.Add(",\"frames\":[");
        for (int j = 0; j < *(unsigned short*)e && ok; j++) {
            if (j)
                t.Char(',');
            ok = Frame(t, *(GafFrame**)(e + 0x28 + 8 * j), *(unsigned short*)(e + 0x2c + 8 * j), true);
        }
        t.Add("]}");
    }
    t.Char(']');
    free(base);
    return ok;
}

static void Pieces(Text& t, Object3do* p);

static void Piece(Text& t, Object3do* p)
{
    t.Add("{\"name\":");
    NameOrNull(t, p->name);
    t.Add(",\"offset\":[");
    t.Int(p->box_x);
    t.Char(',');
    t.Int(p->box_y);
    t.Char(',');
    t.Int(p->box_z);
    t.Add("],\"vertices\":[");
    for (int i = 0; i < p->vertexCount; i++) {
        if (i)
            t.Char(',');
        t.Char('[');
        t.Int(p->vertices[i].x);
        t.Char(',');
        t.Int(p->vertices[i].y);
        t.Char(',');
        t.Int(p->vertices[i].z);
        t.Char(']');
    }
    t.Add("],\"selection\":");
    t.Int(p->firstFace);
    t.Add(",\"primitives\":[");
    for (int i = 0; i < p->faceCount; i++) {
        PieceFrame* f = &p->faces[i];
        if (i)
            t.Char(',');
        t.Add("{\"colour\":");
        t.Int(*(int*)f);
        t.Add(",\"vertices\":[");
        for (int k = 0; k < f->count; k++) {
            if (k)
                t.Char(',');
            t.Int(f->indices[k]);
        }
        t.Add("],\"texture\":");
        NameOrNull(t, (const char*)f->ptr_10);
        t.Char('}');
    }
    t.Add("],\"children\":");
    Pieces(t, p->child);
    t.Char('}');
}

static void Pieces(Text& t, Object3do* p)
{
    t.Char('[');
    for (bool first = true; p; p = p->sibling, first = false) {
        if (!first)
            t.Char(',');
        Piece(t, p);
    }
    t.Char(']');
}

static void Op3do(Text& t, const char* name)
{
    Object3do* root = (Object3do*)Load3do((char*)name);
    if (!root) {
        t.Null();
        return;
    }
    Object3do* a = root->child;
    if (Fault("3doparent") && a && a->child) {
        Object3do* b = a->child;
        a->child = b->sibling;
        b->sibling = a->sibling;
        a->sibling = b;
    }
    Pieces(t, root);
    free(root);
}

static int Run(const char* op, char** a, int n)
{
    Text t;
    if (strcmp(op, "mount") == 0) {
        OpMount(t);
    } else if (strcmp(op, "open") == 0 && n >= 1) {
        FileHandle* f = Missing(a[0]) ? 0 : g_seams.files->OpenRead(a[0]);
        if (f) {
            s_handles.push_back(f);
            t.Int((int)s_handles.size());
        } else {
            t.Null();
        }
    } else if (strcmp(op, "close") == 0 && n >= 1) {
        FileHandle* f = HandleOf(a[0]);
        if (!f)
            return 0;
        s_handles[atoi(a[0]) - 1] = 0;
        t.Int(g_seams.files->Close(f));
    } else if (strcmp(op, "inarchive") == 0 && n >= 1) {
        FileHandle* f = HandleOf(a[0]);
        if (!f)
            return 0;
        t.Int(g_seams.files->IsInArchive(f));
    } else if (strcmp(op, "seek") == 0 && n >= 2) {
        FileHandle* f = HandleOf(a[0]);
        if (!f)
            return 0;
        t.Int(g_seams.files->Seek(f, atoi(a[1])));
    } else if (strcmp(op, "tell") == 0 && n >= 1) {
        FileHandle* f = HandleOf(a[0]);
        if (!f)
            return 0;
        t.Int(g_seams.files->Tell(f));
    } else if (strcmp(op, "length") == 0 && n >= 1) {
        FileHandle* f = HandleOf(a[0]);
        if (!f)
            return 0;
        t.Int(g_seams.files->Length(f));
    } else if (strcmp(op, "read") == 0 && n >= 2) {
        FileHandle* f = HandleOf(a[0]);
        int size = atoi(a[1]);
        if (!f || size < 0)
            return 0;
        unsigned char* buf = (unsigned char*)calloc(size + 16, 1);
        int got = g_seams.files->Read(f, buf, size);
        if (Fault("read") && got > 1)
            got--;
        t.Char('[');
        t.Int(got);
        t.Char(',');
        Digest(t, buf, got);
        t.Char(']');
        free(buf);
    } else if (strcmp(op, "lengthbyname") == 0 && n >= 1) {
        t.Int(Missing(a[0]) ? 0 : g_seams.files->LengthByName(a[0]));
    } else if (strcmp(op, "readat") == 0 && n >= 3) {
        int size = atoi(a[2]);
        if (size < 0)
            return 0;
        unsigned char* buf = (unsigned char*)calloc(size + 16, 1);
        void* r = Missing(a[0]) ? 0 : g_seams.files->ReadAt(a[0], buf, atoi(a[1]), (unsigned int)size);
        if (r)
            Digest(t, buf, size);
        else
            t.Null();
        free(buf);
    } else if (strcmp(op, "load") == 0 && n >= 1) {
        int size = 0;
        void* data = Missing(a[0]) ? 0 : g_seams.files->Load(a[0], &size);
        if (Missing(a[0]))
            size = -1;
        t.Char('[');
        t.Int(size);
        t.Char(',');
        if (data) {
            Digest(t, data, size);
            free(data);
        } else {
            t.Null();
        }
        t.Char(']');
    } else if (strcmp(op, "find") == 0 && n >= 3) {
        OpFind(t, a[0], atoi(a[1]), atoi(a[2]));
    } else if (strcmp(op, "count") == 0 && n >= 2) {
        t.Int(g_seams.files->CountDirectoryEntries(a[0], atoi(a[1])));
    } else if (strcmp(op, "list") == 0 && n >= 2) {
        std::vector<StringRef> names;
        g_seams.files->ListDirectory(a[0], atoi(a[1]), (FileNameList*)&names);
        Names(t, names);
    } else if (strcmp(op, "tree") == 0 && n >= 4) {
        std::vector<StringRef> names;
        g_seams.files->FindFilesRecursive(a[0], a[1], (FileNameList*)&names, atoi(a[2]), atoi(a[3]));
        Names(t, names);
    } else if (strcmp(op, "match") == 0 && n >= 2) {
        t.Int(g_seams.files->MatchWildcard(a[0], a[1]));
    } else if (strcmp(op, "tdf") == 0 && n >= 1) {
        TdfFile file;
        if (!Missing(a[0]) && file.LoadFile(a[0]))
            Record(t, file.root);
        else
            t.Null();
        file.Unload();
    } else if (strcmp(op, "cob") == 0 && n >= 1) {
        OpCob(t, a[0]);
    } else if (strcmp(op, "gaf") == 0 && n >= 1) {
        if (!OpGaf(t, a[0]))
            return 0;
    } else if (strcmp(op, "3do") == 0 && n >= 1) {
        Op3do(t, a[0]);
    } else {
        return 0;
    }
    EmitResult(op, t);
    return 1;
}

static int Usage()
{
    fprintf(stderr, "usage: files_adapter files --game DIR CALLS OUT\n");
    return 2;
}

int main(int argc, char** argv)
{
    if (argc < 6 || strcmp(argv[1], "files") != 0 || strcmp(argv[2], "--game") != 0)
        return Usage();
    if (getenv("BT_FILES_FAULT"))
        s_fault = getenv("BT_FILES_FAULT");
    if (!_fullpath(s_gameDir, argv[3], sizeof(s_gameDir)))
        return Usage();
    FILE* calls = fopen(argv[4], "rb");
    if (!calls)
        return Usage();
    s_out = fopen(argv[5], "wb");
    if (!s_out)
        return Usage();
    InitSeam();
    if (_chdir(s_gameDir) != 0)
        return Usage();
    char line[0x1000];
    while (fgets(line, sizeof(line), calls)) {
        char* args[8];
        int n = 0;
        line[strcspn(line, "\r\n")] = 0;
        char* op = line;
        char* p = strchr(line, '\t');
        while (p && n < 8) {
            *p++ = 0;
            args[n++] = p;
            p = strchr(p, '\t');
        }
        if (!Run(op, args, n)) {
            fprintf(s_out, "%s\terror\n", op);
            fflush(s_out);
        }
    }
    fclose(calls);
    fclose(s_out);
    return 0;
}
