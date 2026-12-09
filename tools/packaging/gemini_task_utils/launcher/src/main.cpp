// Native C++20 Win32 Launcher & Backend Supervisor for Local Gemini Task Agent
// Compiles cleanly with LLVM-MinGW g++ / clang++:
//   g++ -std=c++20 -O2 -mwindows launcher/src/main.cpp -o GeminiTaskAgent.exe -lwinhttp -lshell32 -luser32
#define UNICODE
#define _UNICODE
#include <windows.h>
#include <winhttp.h>
#include <shellapi.h>
#include <string>
#include <vector>
#include <filesystem>
#include <fstream>
#include <chrono>
#include <thread>

namespace fs = std::filesystem;

static std::wstring get_exe_dir() {
    wchar_t buf[MAX_PATH] = {0};
    GetModuleFileNameW(nullptr, buf, MAX_PATH);
    return fs::path(buf).parent_path().wstring();
}

static void log_line(const std::wstring& root, const std::string& msg) {
    try {
        fs::path log_dir = fs::path(root) / L"logs";
        fs::create_directories(log_dir);
        std::ofstream ofs(log_dir / L"launcher_cpp.log", std::ios::app);
        ofs << msg << "\n";
    } catch (...) {}
}

static bool probe_health(int port) {
    HINTERNET hSession = WinHttpOpen(L"GeminiTaskAgentLauncher/2.0",
                                     WINHTTP_ACCESS_TYPE_NO_PROXY,
                                     WINHTTP_NO_PROXY_NAME,
                                     WINHTTP_NO_PROXY_BYPASS, 0);
    if (!hSession) return false;
    WinHttpSetTimeouts(hSession, 800, 800, 800, 800);
    HINTERNET hConnect = WinHttpConnect(hSession, L"127.0.0.1", static_cast<INTERNET_PORT>(port), 0);
    bool ok = false;
    if (hConnect) {
        HINTERNET hRequest = WinHttpOpenRequest(hConnect, L"GET", L"/api/health",
                                                nullptr, WINHTTP_NO_REFERER,
                                                WINHTTP_DEFAULT_ACCEPT_TYPES, 0);
        if (hRequest) {
            if (WinHttpSendRequest(hRequest, WINHTTP_NO_ADDITIONAL_HEADERS, 0,
                                   WINHTTP_NO_REQUEST_DATA, 0, 0, 0) &&
                WinHttpReceiveResponse(hRequest, nullptr)) {
                DWORD status = 0;
                DWORD sz = sizeof(status);
                if (WinHttpQueryHeaders(hRequest, WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER,
                                        WINHTTP_HEADER_NAME_BY_INDEX, &status, &sz, WINHTTP_NO_HEADER_INDEX)) {
                    ok = (status == 200);
                }
            }
            WinHttpCloseHandle(hRequest);
        }
        WinHttpCloseHandle(hConnect);
    }
    WinHttpCloseHandle(hSession);
    return ok;
}

static bool spawn_python_backend(const std::wstring& root, int port, PROCESS_INFORMATION& pi) {
    ZeroMemory(&pi, sizeof(pi));
    STARTUPINFOW si;
    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESHOWWINDOW;
    si.wShowWindow = SW_HIDE;

    std::wstring cmd = L"python.exe -u \"" + root + L"\\server.py\" " + std::to_wstring(port);
    std::vector<wchar_t> cmd_buf(cmd.begin(), cmd.end());
    cmd_buf.push_back(L'\0');

    DWORD flags = CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP;
    BOOL ok = CreateProcessW(
        nullptr,
        cmd_buf.data(),
        nullptr,
        nullptr,
        FALSE,
        flags,
        nullptr,
        root.c_str(),
        &si,
        &pi
    );
    return ok == TRUE;
}

static void write_pid_file(const std::wstring& root, DWORD pid) {
    try {
        fs::path data_dir = fs::path(root) / L"data";
        fs::create_directories(data_dir);
        std::ofstream ofs(data_dir / L"launcher.pid", std::ios::trunc);
        ofs << pid;
    } catch (...) {}
}

int WINAPI wWinMain(HINSTANCE, HINSTANCE, PWSTR, int) {
    int argc = 0;
    LPWSTR* argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    bool headless = false;
    bool status_only = false;
    bool supervise = false;
    int port = 8090;

    for (int i = 1; i < argc; ++i) {
        std::wstring a = argv[i];
        if (a == L"--headless") headless = true;
        else if (a == L"--status") status_only = true;
        else if (a == L"--supervise") supervise = true;
        else if (a == L"--port" && i + 1 < argc) {
            try { port = std::stoi(argv[++i]); } catch (...) {}
        }
    }
    if (argv) LocalFree(argv);

    std::wstring root = get_exe_dir();

    if (status_only) {
        return probe_health(port) ? 0 : 1;
    }

    // Single-instance mutex so double-clicking never spawns duplicate supervisors
    HANDLE hMutex = CreateMutexW(nullptr, FALSE, L"Global\\LocalGeminiTaskAgent_CppLauncher_v2");
    bool already_running = (hMutex && GetLastError() == ERROR_ALREADY_EXISTS);

    if (probe_health(port)) {
        log_line(root, "[launcher] Backend already healthy on port " + std::to_string(port));
        if (!headless) {
            std::wstring url = L"http://127.0.0.1:" + std::to_wstring(port);
            ShellExecuteW(nullptr, L"open", url.c_str(), nullptr, nullptr, SW_SHOWNORMAL);
        }
        if (hMutex) CloseHandle(hMutex);
        return 0;
    }

    if (already_running && !supervise) {
        if (hMutex) CloseHandle(hMutex);
        return 0;
    }

    PROCESS_INFORMATION pi{};
    if (!spawn_python_backend(root, port, pi)) {
        log_line(root, "[launcher] ERROR: Failed to spawn python.exe server.py");
        if (hMutex) CloseHandle(hMutex);
        return 2;
    }
    write_pid_file(root, pi.dwProcessId);
    log_line(root, "[launcher] Spawned Python backend PID=" + std::to_string(pi.dwProcessId));

    // Wait up to 8 seconds for /api/health
    bool ready = false;
    for (int i = 0; i < 32; ++i) {
        std::this_thread::sleep_for(std::chrono::milliseconds(250));
        if (probe_health(port)) {
            ready = true;
            break;
        }
    }

    if (ready && !headless) {
        std::wstring url = L"http://127.0.0.1:" + std::to_wstring(port);
        ShellExecuteW(nullptr, L"open", url.c_str(), nullptr, nullptr, SW_SHOWNORMAL);
    }

    if (supervise) {
        // Auto-restart supervisor loop
        while (true) {
            WaitForSingleObject(pi.hProcess, INFINITE);
            CloseHandle(pi.hProcess);
            CloseHandle(pi.hThread);
            log_line(root, "[launcher] Backend exited; restarting in 2s...");
            std::this_thread::sleep_for(std::chrono::seconds(2));
            if (!spawn_python_backend(root, port, pi)) break;
            write_pid_file(root, pi.dwProcessId);
        }
    } else {
        CloseHandle(pi.hProcess);
        CloseHandle(pi.hThread);
    }

    if (hMutex) CloseHandle(hMutex);
    return ready ? 0 : 3;
}
