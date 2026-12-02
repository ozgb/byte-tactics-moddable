#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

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
    STARTUPINFOA startup;
    memset(&startup, 0, sizeof startup);
    startup.cb = sizeof startup;
    PROCESS_INFORMATION process;
    if (!CreateProcessA(NULL, command, NULL, NULL, TRUE, CREATE_SUSPENDED, NULL, NULL, &startup, &process)) {
        fprintf(stderr, "reserve_launcher: cannot start %s (error %lu)\n", command, GetLastError());
        return 65;
    }
    if (VirtualAllocEx(process.hProcess, address, size, MEM_RESERVE, PAGE_NOACCESS) != address) {
        fprintf(stderr, "reserve_launcher: cannot reserve %p (error %lu)\n", address, GetLastError());
        TerminateProcess(process.hProcess, 66);
        return 66;
    }
    ResumeThread(process.hThread);
    WaitForSingleObject(process.hProcess, INFINITE);
    DWORD code = 0;
    GetExitCodeProcess(process.hProcess, &code);
    CloseHandle(process.hThread);
    CloseHandle(process.hProcess);
    return (int)code;
}
