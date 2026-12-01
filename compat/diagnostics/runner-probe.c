/* SPDX-License-Identifier: LGPL-2.1-or-later */
#include "../native-common.h"
#include <stdio.h>

typedef int (__cdecl *hostfxr_main_startupinfo_fn)(
    int, const wchar_t **, const wchar_t *, const wchar_t *, const wchar_t *);

static int self(const wchar_t *receipt)
{
    USHORT process_machine, native_machine;
    if (!IsWow64Process2(GetCurrentProcess(), &process_machine, &native_machine))
        return 65;
    FILE *file = _wfopen(receipt, L"wx");
    if (!file)
        return 66;
    fprintf(file, "native-main bits=%u processMachine=%04x nativeMachine=%04x\n",
            (unsigned)(8 * sizeof(void *)), process_machine, native_machine);
    return fclose(file) == 0 ? 37 : 67;
}

static int console_probe(const wchar_t *receipt)
{
    FILE *file = _wfopen(receipt, L"wx");
    if (!file)
        return 66;
    HANDLE console = CreateFileW(L"CONOUT$", GENERIC_WRITE | GENERIC_READ,
        FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, NULL);
    DWORD open_error = console == INVALID_HANDLE_VALUE ? GetLastError() : 0;
    fprintf(file, "stdoutType=%lu\nconsoleCodePage=%u\nconsoleOutputCodePage=%u\n",
            GetFileType(GetStdHandle(STD_OUTPUT_HANDLE)), GetConsoleCP(), GetConsoleOutputCP());
    if (console == INVALID_HANDLE_VALUE) {
        fprintf(file, "openConsole=false\nopenConsoleError=%lu\n", open_error);
    } else {
        CONSOLE_SCREEN_BUFFER_INFO info;
        BOOL status = GetConsoleScreenBufferInfo(console, &info);
        fprintf(file, "openConsole=true\nscreenBuffer=%d\nscreenBufferError=%lu\n",
                status, status ? 0 : GetLastError());
        CloseHandle(console);
    }
    return fclose(file) == 0 ? 37 : 67;
}

static int run_child(const wchar_t *report, const wchar_t *output, const wchar_t **argv, DWORD flags)
{
    SECURITY_ATTRIBUTES inheritable = {sizeof(inheritable), NULL, TRUE};
    STARTUPINFOW start = {.cb = sizeof(start)};
    PROCESS_INFORMATION child = {0};
    wchar_t command[32768];
    FILE *file = _wfopen(report, L"wx");
    if (!file)
        return 66;
    if (!build_command(command, sizeof(command) / sizeof(command[0]), argv)) {
        fclose(file);
        return 65;
    }

    BOOL redirect = wcscmp(output, L"-") != 0;
    if (redirect) {
        start.dwFlags = STARTF_USESTDHANDLES;
        start.hStdInput = CreateFileW(L"NUL", GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE,
                                     &inheritable, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
        start.hStdOutput = CreateFileW(output, GENERIC_WRITE, FILE_SHARE_READ, &inheritable,
                                      CREATE_NEW, FILE_ATTRIBUTE_NORMAL, NULL);
        start.hStdError = start.hStdOutput;
        if (start.hStdInput == INVALID_HANDLE_VALUE || start.hStdOutput == INVALID_HANDLE_VALUE) {
            fprintf(file, "standardHandlesError=%lu\n", GetLastError());
            fclose(file);
            return 67;
        }
    }

    fprintf(file, "redirected=%d\nparentStdInType=%lu\nparentStdOutType=%lu\nparentStdErrType=%lu\n",
            redirect, GetFileType(GetStdHandle(STD_INPUT_HANDLE)),
            GetFileType(GetStdHandle(STD_OUTPUT_HANDLE)), GetFileType(GetStdHandle(STD_ERROR_HANDLE)));
    if (!CreateProcessW(argv[0], command, NULL, NULL, TRUE, flags, NULL, NULL, &start, &child)) {
        fprintf(file, "createProcessError=%lu\n", GetLastError());
        fclose(file);
        return 68;
    }
    fprintf(file, "childPid=%lu\n", child.dwProcessId);
    if (redirect) {
        CloseHandle(start.hStdInput);
        CloseHandle(start.hStdOutput);
    }
    DWORD status = WaitForSingleObject(child.hProcess, 60000), code = 0;
    fprintf(file, "wait=0x%08lx\n", status);
    BOOL observed = status == WAIT_OBJECT_0 && GetExitCodeProcess(child.hProcess, &code);
    if (observed)
        fprintf(file, "childExit=0x%08lx\n", code);
    else
        TerminateProcess(child.hProcess, 124);
    CloseHandle(child.hThread);
    CloseHandle(child.hProcess);
    return fclose(file) == 0 && observed ? 0 : 69;
}

static int run_managed(const wchar_t *report, const wchar_t *directory,
                       const wchar_t *assembly, const wchar_t *receipt)
{
    wchar_t library[PATH_BUFFER], host[PATH_BUFFER];
    if (!join_path(library, PATH_BUFFER, directory, L"hostfxr.dll")
            || !GetModuleFileNameW(NULL, host, PATH_BUFFER))
        return 65;
    FILE *file = _wfopen(report, L"wx");
    if (!file)
        return 66;
    HMODULE module = LoadLibraryExW(library, NULL, LOAD_WITH_ALTERED_SEARCH_PATH);
    if (!module) {
        fprintf(file, "loadHostfxrError=%lu\n", GetLastError());
        fclose(file);
        return 67;
    }
    hostfxr_main_startupinfo_fn entry =
        (hostfxr_main_startupinfo_fn)(void *)GetProcAddress(module, "hostfxr_main_startupinfo");
    if (!entry) {
        fprintf(file, "hostfxrExportError=%lu\n", GetLastError());
        fclose(file);
        return 68;
    }
    fprintf(file, "hostfxr=%ls\n", library);
    fflush(file);
    const wchar_t *arguments[] = {host, receipt};
    int code = entry(2, arguments, host, directory, assembly);
    fprintf(file, "hostfxrReturn=0x%08x\n", (unsigned int)code);
    return fclose(file) == 0 ? code : 69;
}

int wmain(int argc, const wchar_t **argv)
{
    if (argc == 3 && wcscmp(argv[1], L"native") == 0)
        return self(argv[2]);
    if (argc == 3 && wcscmp(argv[1], L"console") == 0)
        return console_probe(argv[2]);
    if (argc >= 5 && wcscmp(argv[1], L"child") == 0)
        return run_child(argv[2], argv[3], argv + 4, 0);
    if (argc >= 5 && wcscmp(argv[1], L"new-console") == 0)
        return run_child(argv[2], argv[3], argv + 4, CREATE_NEW_CONSOLE);
    if (argc == 6 && wcscmp(argv[1], L"managed") == 0)
        return run_managed(argv[2], argv[3], argv[4], argv[5]);
    return 64;
}
