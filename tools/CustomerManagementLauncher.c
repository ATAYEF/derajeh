#define UNICODE
#define _UNICODE
#include <windows.h>
#include <shellapi.h>
#include <wchar.h>
#include <stdlib.h>

static void append_char(wchar_t *dst, size_t cap, size_t *pos, wchar_t ch) {
    if (*pos + 1 < cap) {
        dst[(*pos)++] = ch;
        dst[*pos] = L'\0';
    }
}

static void append_quoted_arg(wchar_t *dst, size_t cap, size_t *pos, const wchar_t *arg) {
    append_char(dst, cap, pos, L'"');
    size_t slashes = 0;
    for (const wchar_t *p = arg; ; ++p) {
        if (*p == L'\\') {
            ++slashes;
            continue;
        }
        if (*p == L'"') {
            for (size_t i = 0; i < slashes * 2 + 1; ++i) append_char(dst, cap, pos, L'\\');
            append_char(dst, cap, pos, L'"');
            slashes = 0;
            continue;
        }
        if (*p == L'\0') {
            for (size_t i = 0; i < slashes * 2; ++i) append_char(dst, cap, pos, L'\\');
            break;
        }
        for (size_t i = 0; i < slashes; ++i) append_char(dst, cap, pos, L'\\');
        slashes = 0;
        append_char(dst, cap, pos, *p);
    }
    append_char(dst, cap, pos, L'"');
}

int wmain(void) {
    wchar_t exe[MAX_PATH];
    DWORD n = GetModuleFileNameW(NULL, exe, MAX_PATH);
    if (!n || n >= MAX_PATH) {
        MessageBoxW(NULL, L"پوشهٔ برنامه پیدا نشد.", L"مدیریت مشتریان", MB_ICONERROR);
        return 2;
    }
    wchar_t *slash = wcsrchr(exe, L'\\');
    if (!slash) return 2;
    *slash = L'\0';

    wchar_t python[MAX_PATH];
    wchar_t script[MAX_PATH];
    if (swprintf(python, MAX_PATH, L"%ls\\runtime\\python.exe", exe) < 0 ||
        swprintf(script, MAX_PATH, L"%ls\\run.py", exe) < 0) {
        MessageBoxW(NULL, L"مسیر برنامه بیش از حد طولانی است.", L"مدیریت مشتریان", MB_ICONERROR);
        return 2;
    }
    if (GetFileAttributesW(python) == INVALID_FILE_ATTRIBUTES ||
        GetFileAttributesW(script) == INVALID_FILE_ATTRIBUTES) {
        MessageBoxW(NULL, L"فایل‌های لازم برنامه پیدا نشد. بسته را کامل استخراج کنید.", L"مدیریت مشتریان", MB_ICONERROR);
        return 2;
    }

    wchar_t command[32768] = L"";
    size_t pos = 0;
    append_quoted_arg(command, 32768, &pos, python);
    append_char(command, 32768, &pos, L' ');
    append_quoted_arg(command, 32768, &pos, script);

    int argc = 0;
    wchar_t **argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (argv) {
        for (int i = 1; i < argc; ++i) {
            append_char(command, 32768, &pos, L' ');
            append_quoted_arg(command, 32768, &pos, argv[i]);
        }
        LocalFree(argv);
    }

    STARTUPINFOW si = {0};
    si.cb = sizeof(si);
    PROCESS_INFORMATION pi = {0};
    if (!CreateProcessW(python, command, NULL, NULL, FALSE, 0, NULL, exe, &si, &pi)) {
        MessageBoxW(NULL, L"اجرای Python همراه برنامه ممکن نشد.", L"مدیریت مشتریان", MB_ICONERROR);
        return 3;
    }
    WaitForSingleObject(pi.hProcess, INFINITE);
    DWORD exit_code = 1;
    GetExitCodeProcess(pi.hProcess, &exit_code);
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return (int)exit_code;
}
