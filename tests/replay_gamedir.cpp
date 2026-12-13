#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <direct.h>
#include <vector>

#include "../interfaces/seams.h"
#include "../interfaces/files.h"
#include "../src/util/engine_services.h"
#include "../src/util/sha256.h"
#include "../src/files/files_impl.h"
#include "../src/files/file_handle.h"
#include "../src/files/hpi.h"
#include "../src/graphics/display.h"
#include "../src/game/cd_check.h"
#include "../src/state/block.h"
#include "../interfaces/services.h"
#include "../src/harness/replay.h"
#include "replay_gamedir.h"

namespace {

FilesSeam s_files;
bool s_ready;
bool s_active;
bool s_wasActive;
char s_display[sizeof(Display)];
char s_directory[0x200];
char s_original[0x200];

void __stdcall ListDirectoryThunk(const char* path, int dirsOnly, FileNameList* list)
{
    ListDirectory(path, dirsOnly, (std::vector<StringRef>*)list);
}

void __stdcall FindFilesRecursiveThunk(const char* path, const char* pat, FileNameList* tree, int state, int recursive)
{
    FindFilesRecursive(path, pat, (std::vector<StringRef>*)tree, state, recursive);
}

struct HostScope {
    bool busy;
    HostScope() : busy(ReplayAnswerBusy())
    {
        ReplayAnswerBusy() = true;
    }
    ~HostScope()
    {
        ReplayAnswerBusy() = busy;
    }
};

int __stdcall HostFileLengthByName(const char* name)
{
    HostScope host;
    return HAPI_FileLengthByName(name);
}

void* __stdcall HostReadFileAt(const char* name, void* buffer, int pos, unsigned int size)
{
    HostScope host;
    return HAPI_ReadFileAt(name, buffer, pos, size);
}

int __stdcall HostFindFirst(const char* path, void* fd, int state, char recursive)
{
    HostScope host;
    return HAPI_FindFirst(path, fd, state, recursive);
}

int __stdcall HostFindNext(int handle, void* fd)
{
    HostScope host;
    return HAPI_FindNext(handle, fd);
}

int __stdcall HostFindClose(int handle)
{
    HostScope host;
    return HAPI_FindClose(handle);
}

void InitSeam()
{
    s_files.OpenRead = HAPI_OpenFileRead;
    s_files.Close = HAPI_CloseFile;
    s_files.IsInArchive = HAPI_IsInArchive;
    s_files.Seek = HAPI_SeekFile;
    s_files.Tell = HAPI_TellFile;
    s_files.Read = HAPI_readfromfile;
    s_files.Length = HAPI_FileLength;
    s_files.LengthByName = HostFileLengthByName;
    s_files.ReadAt = HostReadFileAt;
    s_files.Load = HAPI_LoadFile;
    s_files.LoadOpenFile = HAPI_LoadOpenFile;
    s_files.MatchWildcard = MatchWildcard;
    s_files.FindFirst = HostFindFirst;
    s_files.FindNext = HostFindNext;
    s_files.FindClose = HostFindClose;
    s_files.CountDirectoryEntries = CountDirectoryEntries;
    s_files.ListDirectory = ListDirectoryThunk;
    s_files.FindFilesRecursive = FindFilesRecursiveThunk;
    s_files.AddArchive = HAPI_AddArchive;
    s_files.CloseArchive = HAPI_CloseArchive;
    s_files.DropMissingArchives = HAPI_DropMissingArchives;
    s_files.ResolveShadowedFiles = HAPI_ResolveShadowedFiles;
    s_ready = true;
}

}

Display* GetDisplay(void)
{
    return (Display*)s_display;
}

void* __cdecl GameAllocIgnoreTag(const char*, unsigned int size)
{
    return SimAlloc(size ? size : 1);
}

void* __cdecl GameReallocTagged(void* p, const char*, unsigned int size)
{
    return SimRealloc(p, size ? size : 1);
}

char* g_squashWindow;

void __stdcall ChdirToExeDirectory()
{
    _chdir(s_directory);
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

bool ReplayGameDirUse(const char* directory)
{
    if (!s_ready)
        InitSeam();
    char previous[sizeof s_original];
    if (_getcwd(previous, sizeof previous) == nullptr)
        return false;
    if (!_fullpath(s_directory, directory, sizeof s_directory) || _chdir(s_directory) != 0)
        return false;
    memcpy(s_original, previous, sizeof s_original);
    s_wasActive = s_active;
    s_active = true;
    ReplayGameDirRegister();
    return true;
}

void ReplayGameDirRegister()
{
    memset(s_display, 0, sizeof s_display);
    FilesSeam* held = g_seams.files;
    g_seams.files = &s_files;
    RegisterDataArchives();
    g_seams.files = held;
}

void ReplayGameDirLeave()
{
    if (s_active)
        _chdir(s_original);
    s_active = s_wasActive;
    s_wasActive = false;
}

bool ReplayGameDirActive()
{
    return s_active;
}

const FilesSeam* ReplayGameDirFiles()
{
    return &s_files;
}

void ReplayGameDirFile(const char* name, unsigned* size, char* hash)
{
    int length = -1;
    void* data = s_files.Load(name, &length);
    if (data == nullptr || length <= 0) {
        *size = 0;
        strcpy(hash, "-");
    } else {
        *size = (unsigned)length;
        Sha256Hex((const unsigned char*)data, (unsigned)length, hash);
    }
    if (data != nullptr)
        GameFreeThunk(data);
}
