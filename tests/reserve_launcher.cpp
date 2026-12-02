#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct LauncherStartup {
    unsigned long cb;
    char* reserved;
    char* desktop;
    char* title;
    unsigned long x, y, width, height, columns, rows, fill, flags;
    unsigned short show, reserved2;
    unsigned char* reserved3;
    void* input;
    void* output;
    void* error;
};

struct LauncherProcess {
    void* process;
    void* thread;
    unsigned long processId;
    unsigned long threadId;
};

extern "C" __declspec(dllimport) int __stdcall CreateProcessA(const char* application, char* command, void* processAttributes, void* threadAttributes,
                                                              int inherit, unsigned long flags, void* environment, const char* directory,
                                                              LauncherStartup* startup, LauncherProcess* process);
extern "C" __declspec(dllimport) void* __stdcall VirtualAllocEx(void* process, void* address, unsigned long size, unsigned long type, unsigned long protect);
extern "C" __declspec(dllimport) unsigned long __stdcall ResumeThread(void* thread);
extern "C" __declspec(dllimport) unsigned long __stdcall WaitForSingleObject(void* handle, unsigned long milliseconds);
extern "C" __declspec(dllimport) int __stdcall GetExitCodeProcess(void* process, unsigned long* code);
extern "C" __declspec(dllimport) int __stdcall TerminateProcess(void* process, unsigned int code);
extern "C" __declspec(dllimport) int __stdcall CloseHandle(void* handle);
extern "C" __declspec(dllimport) unsigned long __stdcall GetLastError(void);

const unsigned long kCreateSuspended = 0x4;
const unsigned long kMemReserve = 0x2000;
const unsigned long kPageNoAccess = 0x1;
const unsigned long kInfinite = 0xffffffff;

int main(int argc, char** argv)
{
    if (argc < 4) {
        fprintf(stderr, "usage: reserve_launcher <address> <size> <command line>\n");
        return 64;
    }
    void* address = (void*)strtoul(argv[1], NULL, 0);
    unsigned long size = strtoul(argv[2], NULL, 0);
    char command[1024];
    command[0] = '\0';
    for (int i = 3; i < argc; i++) {
        if (strlen(command) + strlen(argv[i]) + 2 > sizeof command) {
            fprintf(stderr, "reserve_launcher: the command line is too long\n");
            return 64;
        }
        if (i > 3)
            strcat(command, " ");
        strcat(command, argv[i]);
    }
    LauncherStartup startup;
    memset(&startup, 0, sizeof startup);
    startup.cb = sizeof startup;
    LauncherProcess process;
    if (!CreateProcessA(NULL, command, NULL, NULL, 1, kCreateSuspended, NULL, NULL, &startup, &process)) {
        fprintf(stderr, "reserve_launcher: cannot start %s (error %lu)\n", command, GetLastError());
        return 65;
    }
    if (VirtualAllocEx(process.process, address, size, kMemReserve, kPageNoAccess) != address) {
        fprintf(stderr, "reserve_launcher: cannot reserve %p (error %lu)\n", address, GetLastError());
        TerminateProcess(process.process, 66);
        return 66;
    }
    ResumeThread(process.thread);
    WaitForSingleObject(process.process, kInfinite);
    unsigned long code = 0;
    GetExitCodeProcess(process.process, &code);
    CloseHandle(process.thread);
    CloseHandle(process.process);
    return (int)code;
}
