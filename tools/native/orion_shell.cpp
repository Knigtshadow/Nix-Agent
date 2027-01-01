// ============================================================================
//  Orion — native Windows shell (C++17 / Win32 / WebView2)
//
//  Fast, smart desktop host for the agentic Orion app:
//    * borderless dark window with rounded corners (Win11) + resize borders
//    * WebView2 renders the app UI; a TS bridge drives the native titlebar
//    * launches orion-supervisor.exe (Go) inside a Job Object -> the Python
//      agent backend (and any children) die with the app, guaranteed
//    * single instance, tray residency (scheduler keeps running), taskbar
//      flash on finished turns, window-bounds persistence, F5/F12 accel keys
//
//  Build (LLVM-MinGW): see build_windows.ps1
// ============================================================================
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <windowsx.h>
#include <objbase.h>
#include <dwmapi.h>
#include <shellapi.h>
#include <shlobj.h>
#include <shlwapi.h>
#include <string>
#include <functional>
#include <atomic>
#include <thread>
#include <cstdio>
#include <cstdarg>
#include "WebView2.h"

// MinGW emulates __uuidof through __CRT_UUID_DECL template specializations.
// Register the IIDs of every WebView2 interface we QueryInterface against
// (values taken from the MIDL_INTERFACE declarations in WebView2.h).
__CRT_UUID_DECL(ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler,
    0x4e8a3389, 0xc9d8, 0x4bd2, 0xb6, 0xb5, 0x12, 0x4f, 0xee, 0x6c, 0xc1, 0x4d)
__CRT_UUID_DECL(ICoreWebView2CreateCoreWebView2ControllerCompletedHandler,
    0x6c4819f3, 0xc9b7, 0x4260, 0x81, 0x27, 0xc9, 0xf5, 0xbd, 0xe7, 0xf6, 0x8c)
__CRT_UUID_DECL(ICoreWebView2WebMessageReceivedEventHandler,
    0x57213f19, 0x00e6, 0x49fa, 0x8e, 0x07, 0x89, 0x8e, 0xa0, 0x1e, 0xcb, 0xd2)
__CRT_UUID_DECL(ICoreWebView2NewWindowRequestedEventHandler,
    0xd4c185fe, 0xc81c, 0x4989, 0x97, 0xaf, 0x2d, 0x3f, 0xa7, 0xab, 0x56, 0x51)
__CRT_UUID_DECL(ICoreWebView2NavigationStartingEventHandler,
    0x9adbe429, 0xf36d, 0x432b, 0x9d, 0xdc, 0xf8, 0x88, 0x1f, 0xbd, 0x76, 0xe3)
__CRT_UUID_DECL(ICoreWebView2NavigationCompletedEventHandler,
    0xd33a35bf, 0x1c49, 0x4f98, 0x93, 0xab, 0x00, 0x6e, 0x05, 0x33, 0xfe, 0x1c)
__CRT_UUID_DECL(ICoreWebView2AcceleratorKeyPressedEventHandler,
    0xb29c7e28, 0xfa79, 0x41a8, 0x8e, 0x44, 0x65, 0x81, 0x1c, 0x76, 0xdc, 0xb2)
__CRT_UUID_DECL(ICoreWebView2Settings3,
    0xfdb5ab74, 0xaf33, 0x4854, 0x84, 0xf0, 0x0a, 0x63, 0x1d, 0xeb, 0x5e, 0xba)

// ---------------------------------------------------------------------------
// Minimal COM helpers (no WRL/ATL dependency)
// ---------------------------------------------------------------------------
template <class T>
class CPtr {
  T* p_ = nullptr;
 public:
  CPtr() = default;
  ~CPtr() { reset(); }
  CPtr(const CPtr&) = delete;
  CPtr& operator=(const CPtr&) = delete;
  T** operator&() { reset(); return &p_; }
  T* get() const { return p_; }
  T* operator->() const { return p_; }
  explicit operator bool() const { return p_ != nullptr; }
  void attach(T* p) { reset(); p_ = p; }
  void reset() { if (p_) { p_->Release(); p_ = nullptr; } }
};

// One generic callback handler for every WebView2 event interface.
template <class IFACE, class... Args>
class Handler final : public IFACE {
  std::atomic<ULONG> refs_{1};
  std::function<HRESULT(Args...)> fn_;
 public:
  explicit Handler(std::function<HRESULT(Args...)> fn) : fn_(std::move(fn)) {}
  HRESULT STDMETHODCALLTYPE QueryInterface(REFIID riid, void** ppv) override {
    if (!ppv) return E_POINTER;
    if (riid == __uuidof(IFACE) || riid == __uuidof(IUnknown)) {
      *ppv = static_cast<IFACE*>(this);
      AddRef();
      return S_OK;
    }
    *ppv = nullptr;
    return E_NOINTERFACE;
  }
  ULONG STDMETHODCALLTYPE AddRef() override { return ++refs_; }
  ULONG STDMETHODCALLTYPE Release() override {
    ULONG r = --refs_;
    if (r == 0) delete this;
    return r;
  }
  HRESULT STDMETHODCALLTYPE Invoke(Args... args) override { return fn_(args...); }
};

// ---------------------------------------------------------------------------
// Globals
// ---------------------------------------------------------------------------
static const wchar_t* kClass = L"OrionAgentShell";
static const wchar_t* kMutexName = L"Local\\OrionAgent.SingleInstance";

#define WM_APP_READY   (WM_APP + 1)   // supervisor: backend healthy (wParam=port)
#define WM_APP_SUPDEAD (WM_APP + 2)   // supervisor pipe closed unexpectedly
#define WM_APP_TRAY    (WM_APP + 3)   // tray icon callback

static HWND g_hwnd = nullptr;
static HINSTANCE g_inst = nullptr;
static HICON g_icon = nullptr;
static HBRUSH g_darkBrush = nullptr;
static CPtr<ICoreWebView2Controller> g_controller;
static CPtr<ICoreWebView2> g_webview;
static HANDLE g_job = nullptr;
static HANDLE g_supProc = nullptr;
static HANDLE g_stdinWr = nullptr;
static std::wstring g_exeDir, g_dataDir, g_appDir;
static std::wstring g_pendingUrl;   // app URL waiting for the splash navigation to finish
static std::atomic<bool> g_quitting{false};
static bool g_trayAdded = false, g_hidden = false, g_maximized = false, g_ready = false;
static NOTIFYICONDATAW g_nid{};
static int g_port = 0;

typedef HRESULT(STDAPICALLTYPE* PFN_CreateEnv)(
    PCWSTR, PCWSTR, ICoreWebView2EnvironmentOptions*,
    ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler*);

// ---------------------------------------------------------------------------
// Splash shown while the Go supervisor boots the Python agent backend
// ---------------------------------------------------------------------------
static const wchar_t* kSplash = L"<!doctype html><html><head><meta charset='utf-8'><style>"
L"html,body{height:100%;margin:0;background:#0D0D11;overflow:hidden}"
L"body{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:22px;font-family:'Segoe UI',system-ui,sans-serif}"
L".mark{width:96px;height:96px;filter:drop-shadow(0 0 26px rgba(139,92,246,.45))}"
L".mark path{stroke-dasharray:1600;stroke-dashoffset:1600;animation:draw 2.2s cubic-bezier(.22,1,.36,1) infinite alternate}"
L"@keyframes draw{to{stroke-dashoffset:0}}"
L".t{color:#E8E8EC;font-size:15px;font-weight:600;letter-spacing:.02em}"
L".s{color:#8A8A93;font-size:12px;display:flex;align-items:center;gap:8px}"
L".d{display:inline-flex;gap:4px}.d i{width:5px;height:5px;border-radius:50%;background:#8B5CF6;animation:b 1.2s ease infinite}"
L".d i:nth-child(2){animation-delay:.15s;background:#22D3EE}.d i:nth-child(3){animation-delay:.3s;background:#FF4E8C}"
L"@keyframes b{0%,100%{transform:translateY(0);opacity:.4}50%{transform:translateY(-5px);opacity:1}}"
L"</style></head><body>"
L"<svg class='mark' viewBox='0 0 1000 1000'><defs>"
L"<linearGradient id='g' x1='25%' y1='82%' x2='78%' y2='18%'>"
L"<stop offset='0%' stop-color='#FF9A3C'/><stop offset='32%' stop-color='#FF4E8C'/>"
L"<stop offset='66%' stop-color='#8B5CF6'/><stop offset='100%' stop-color='#22D3EE'/>"
L"</linearGradient></defs>"
L"<path d='M 310 740 L 310 320 C 310 252 347.5 250 378 300 L 622 700 C 652.5 750 690 748 690 680 L 690 260' "
L"fill='none' stroke='url(#g)' stroke-width='62' stroke-linecap='round' stroke-linejoin='round'/></svg>"
L"<div class='t'>Orion</div>"
L"<div class='s'><span class='d'><i></i><i></i><i></i></span>Starting the agent backend&hellip;</div>"
L"</body></html>";

static const wchar_t* kDeadPage = L"<!doctype html><html><head><meta charset='utf-8'><style>"
L"html,body{height:100%;margin:0;background:#0D0D11}body{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;font-family:'Segoe UI',system-ui,sans-serif;color:#E8E8EC}"
L".s{color:#8A8A93;font-size:13px}button{background:#8B5CF6;color:#fff;border:0;border-radius:8px;padding:8px 18px;font-size:13px;cursor:pointer}button:hover{filter:brightness(1.1)}"
L"</style></head><body><div style='font-size:15px;font-weight:600'>The agent backend stopped</div>"
L"<div class='s'>The supervisor exited unexpectedly.</div>"
L"<button onclick=\"chrome.webview.postMessage({type:'restart'})\">Restart backend</button></body></html>";

// ---------------------------------------------------------------------------
// Small utilities
// ---------------------------------------------------------------------------
static std::wstring ExeDir() {
  wchar_t buf[MAX_PATH];
  GetModuleFileNameW(nullptr, buf, MAX_PATH);
  PathRemoveFileSpecW(buf);
  return buf;
}

static std::wstring JsonStr(const std::wstring& json, const wchar_t* key) {
  std::wstring pat = L"\"";
  pat += key;
  pat += L"\"";
  size_t p = json.find(pat);
  if (p == std::wstring::npos) return L"";
  p = json.find(L':', p + pat.size());
  if (p == std::wstring::npos) return L"";
  p = json.find(L'"', p);
  if (p == std::wstring::npos) return L"";
  std::wstring out;
  for (size_t i = p + 1; i < json.size(); i++) {
    wchar_t c = json[i];
    if (c == L'\\' && i + 1 < json.size()) {
      wchar_t n = json[++i];
      if (n == L'u' && i + 4 < json.size()) {
        wchar_t hex[5] = {json[i+1], json[i+2], json[i+3], json[i+4], 0};
        out += static_cast<wchar_t>(wcstoul(hex, nullptr, 16));
        i += 4;
      } else if (n == L'n') out += L'\n';
      else if (n == L't') out += L'\t';
      else if (n != L'r') out += n;
    } else if (c == L'"') break;
    else out += c;
  }
  return out;
}

static void PostWeb(const std::wstring& json) {
  if (g_webview) g_webview->PostWebMessageAsJson(json.c_str());
}

static void Fatal(const wchar_t* msg) {
  MessageBoxW(g_hwnd, msg, L"Orion", MB_OK | MB_ICONERROR);
  PostQuitMessage(1);
}

// Startup diagnostics: %LOCALAPPDATA%\OrionAgent\shell.log
static void Log(const wchar_t* fmt, ...) {
  if (g_dataDir.empty()) return;
  FILE* f = _wfopen((g_dataDir + L"\\shell.log").c_str(), L"a");
  if (!f) return;
  SYSTEMTIME st;
  GetLocalTime(&st);
  fwprintf(f, L"%02d:%02d:%02d.%03d ", st.wHour, st.wMinute, st.wSecond, st.wMilliseconds);
  va_list ap;
  va_start(ap, fmt);
  vfwprintf(f, fmt, ap);
  va_end(ap);
  fputws(L"\n", f);
  fclose(f);
}

static void ResizeController() {
  if (!g_controller) return;
  RECT rc;
  GetClientRect(g_hwnd, &rc);
  g_controller->put_Bounds(rc);
}

// ---------------------------------------------------------------------------
// Window bounds persistence (%LOCALAPPDATA%\OrionAgent\window.txt)
// ---------------------------------------------------------------------------
static void SaveBounds() {
  if (g_maximized || g_hidden || IsIconic(g_hwnd)) return;
  RECT rc;
  GetWindowRect(g_hwnd, &rc);
  std::wstring path = g_dataDir + L"\\window.txt";
  FILE* f = _wfopen(path.c_str(), L"w");
  if (f) {
    fwprintf(f, L"%ld %ld %ld %ld\n", rc.left, rc.top, rc.right - rc.left, rc.bottom - rc.top);
    fclose(f);
  }
}

static bool LoadBounds(RECT* rc) {
  std::wstring path = g_dataDir + L"\\window.txt";
  FILE* f = _wfopen(path.c_str(), L"r");
  if (!f) return false;
  long x = 0, y = 0, w = 0, h = 0;
  int n = fwscanf(f, L"%ld %ld %ld %ld", &x, &y, &w, &h);
  fclose(f);
  if (n != 4 || w < 480 || h < 360) return false;
  rc->left = x; rc->top = y; rc->right = x + w; rc->bottom = y + h;
  // Clamp onto a visible monitor work area.
  HMONITOR mon = MonitorFromRect(rc, MONITOR_DEFAULTTONEAREST);
  MONITORINFO mi{sizeof(mi)};
  GetMonitorInfoW(mon, &mi);
  if (rc->right <= mi.rcWork.left || rc->left >= mi.rcWork.right ||
      rc->bottom <= mi.rcWork.top || rc->top >= mi.rcWork.bottom) return false;
  return true;
}

// ---------------------------------------------------------------------------
// Tray
// ---------------------------------------------------------------------------
static void TrayAdd() {
  if (g_trayAdded) return;
  g_nid.cbSize = sizeof(g_nid);
  g_nid.hWnd = g_hwnd;
  g_nid.uID = 1;
  g_nid.uFlags = NIF_ICON | NIF_MESSAGE | NIF_TIP;
  g_nid.uCallbackMessage = WM_APP_TRAY;
  g_nid.hIcon = g_icon;
  lstrcpynW(g_nid.szTip, L"Orion — agent running", 128);
  Shell_NotifyIconW(NIM_ADD, &g_nid);
  g_trayAdded = true;
}

static void TrayRemove() {
  if (!g_trayAdded) return;
  Shell_NotifyIconW(NIM_DELETE, &g_nid);
  g_trayAdded = false;
}

static void TrayBalloon(const wchar_t* title, const wchar_t* text) {
  if (!g_trayAdded) return;
  g_nid.uFlags = NIF_INFO;
  lstrcpynW(g_nid.szInfoTitle, title, 64);
  lstrcpynW(g_nid.szInfo, text, 256);
  g_nid.dwInfoFlags = NIIF_INFO;
  Shell_NotifyIconW(NIM_MODIFY, &g_nid);
  g_nid.uFlags = NIF_ICON | NIF_MESSAGE | NIF_TIP;
}

static void ShowFromTray() {
  g_hidden = false;
  ShowWindow(g_hwnd, IsIconic(g_hwnd) ? SW_RESTORE : SW_SHOW);
  SetForegroundWindow(g_hwnd);
}

static void FlashTaskbar() {
  FLASHWINFO fi{sizeof(fi)};
  fi.hwnd = g_hwnd;
  fi.dwFlags = FLASHW_TRAY | FLASHW_TIMERNOFG;
  fi.uCount = 3;
  FlashWindowEx(&fi);
}

// ---------------------------------------------------------------------------
// Supervisor lifecycle
// ---------------------------------------------------------------------------
static void WriteQuit() {
  if (g_stdinWr) {
    DWORD wr = 0;
    WriteFile(g_stdinWr, "QUIT\n", 5, &wr, nullptr);
  }
}

static void DoQuit() {
  if (g_quitting.exchange(true)) return;
  SaveBounds();
  TrayRemove();
  WriteQuit();
  if (g_supProc) WaitForSingleObject(g_supProc, 2500);
  if (g_job) CloseHandle(g_job);   // KILL_ON_JOB_CLOSE: backend + children die
  g_job = nullptr;
  DestroyWindow(g_hwnd);
}

static void ReaderLoop(HANDLE rd) {
  std::string acc;
  char buf[4096];
  DWORD n = 0;
  for (;;) {
    if (!ReadFile(rd, buf, sizeof(buf), &n, nullptr) || n == 0) break;
    acc.append(buf, n);
    size_t pos;
    while ((pos = acc.find('\n')) != std::string::npos) {
      std::string line = acc.substr(0, pos);
      acc.erase(0, pos + 1);
      if (!line.empty() && line.back() == '\r') line.pop_back();
      if (line.rfind("READY ", 0) == 0) {
        int port = atoi(line.c_str() + 6);
        g_port = port;
        Log(L"READER: READY line port=%d", port);
        PostMessageW(g_hwnd, WM_APP_READY, static_cast<WPARAM>(port), 0);
      } else {
        Log(L"READER: line=%s", line.c_str());
        std::wstring w(line.begin(), line.end());
        OutputDebugStringW((L"[orion-supervisor] " + w + L"\n").c_str());
      }
    }
  }
  CloseHandle(rd);
  if (!g_quitting) PostMessageW(g_hwnd, WM_APP_SUPDEAD, 0, 0);
}

static std::wstring ReadFirstLine(const std::wstring& path) {
  FILE* f = _wfopen(path.c_str(), L"r");
  if (!f) return L"";
  wchar_t buf[1024] = L"";
  fgetws(buf, 1024, f);
  fclose(f);
  std::wstring s = buf;
  if (!s.empty() && s[0] == 0xFEFF) s.erase(0, 1);  // strip UTF-8 BOM if present
  while (!s.empty() && (s.back() == L'\n' || s.back() == L'\r' || s.back() == L' ')) s.pop_back();
  return s;
}

static bool StartSupervisor() {
  SECURITY_ATTRIBUTES sa{sizeof(sa), nullptr, TRUE};
  HANDLE outRd = nullptr, outWr = nullptr, inRd = nullptr, inWr = nullptr;
  if (!CreatePipe(&outRd, &outWr, &sa, 0) || !CreatePipe(&inRd, &inWr, &sa, 0)) {
    Fatal(L"Failed to create supervisor pipes.");
    return false;
  }
  SetHandleInformation(outRd, HANDLE_FLAG_INHERIT, 0);
  SetHandleInformation(inWr, HANDLE_FLAG_INHERIT, 0);

  std::wstring cmd = L"\"" + g_exeDir + L"\\orion-supervisor.exe\" -app \"" + g_appDir + L"\"";
  std::wstring ws = ReadFirstLine(g_exeDir + L"\\workspace.txt");
  if (!ws.empty()) cmd += L" -workspace \"" + ws + L"\"";

  STARTUPINFOW si{};
  si.cb = sizeof(si);
  si.dwFlags = STARTF_USESTDHANDLES;
  si.hStdOutput = outWr;
  si.hStdError = outWr;
  si.hStdInput = inRd;
  PROCESS_INFORMATION pi{};
  BOOL ok = CreateProcessW(nullptr, cmd.data(), nullptr, nullptr, TRUE,
                           CREATE_NO_WINDOW, nullptr, g_exeDir.c_str(), &si, &pi);
  CloseHandle(outWr);
  CloseHandle(inRd);
  if (!ok) {
    CloseHandle(outRd);
    CloseHandle(inWr);
    Fatal(L"Failed to launch orion-supervisor.exe (is it next to OrionAgent.exe?).");
    return false;
  }
  g_supProc = pi.hProcess;
  g_stdinWr = inWr;
  AssignProcessToJobObject(g_job, pi.hProcess);
  CloseHandle(pi.hThread);
  std::thread(ReaderLoop, outRd).detach();
  return true;
}

static void RestartSupervisor() {
  WriteQuit();
  if (g_supProc) {
    WaitForSingleObject(g_supProc, 2500);
    CloseHandle(g_supProc);
    g_supProc = nullptr;
  }
  if (g_stdinWr) { CloseHandle(g_stdinWr); g_stdinWr = nullptr; }
  g_ready = false;
  if (g_webview) g_webview->NavigateToString(kSplash);
  StartSupervisor();
}

// ---------------------------------------------------------------------------
// WebView2 events
// ---------------------------------------------------------------------------
static HRESULT OnWebMessage(ICoreWebView2*, ICoreWebView2WebMessageReceivedEventArgs* args) {
  LPWSTR json = nullptr;
  args->get_WebMessageAsJson(&json);
  if (!json) return S_OK;
  std::wstring msg(json);
  CoTaskMemFree(json);
  std::wstring type = JsonStr(msg, L"type");
  if (type == L"window") {
    std::wstring act = JsonStr(msg, L"action");
    if (act == L"minimize") ShowWindow(g_hwnd, SW_MINIMIZE);
    else if (act == L"maximize") ShowWindow(g_hwnd, g_maximized ? SW_RESTORE : SW_MAXIMIZE);
    else if (act == L"close") PostMessageW(g_hwnd, WM_CLOSE, 0, 0);
  } else if (type == L"set-title") {
    std::wstring title = JsonStr(msg, L"title");
    if (!title.empty()) SetWindowTextW(g_hwnd, title.c_str());
  } else if (type == L"turn-done") {
    FlashTaskbar();
    if (g_hidden || IsIconic(g_hwnd)) TrayBalloon(L"Orion", L"Turn complete — the agent finished its work.");
  } else if (type == L"flash") {
    FlashTaskbar();
  } else if (type == L"open-external") {
    std::wstring url = JsonStr(msg, L"url");
    if (!url.empty()) ShellExecuteW(g_hwnd, L"open", url.c_str(), nullptr, nullptr, SW_SHOWNORMAL);
  } else if (type == L"restart") {
    RestartSupervisor();
  }
  return S_OK;
}

static HRESULT OnNewWindow(ICoreWebView2*, ICoreWebView2NewWindowRequestedEventArgs* args) {
  LPWSTR uri = nullptr;
  args->get_Uri(&uri);
  args->put_Handled(TRUE);
  if (uri) {
    ShellExecuteW(g_hwnd, L"open", uri, nullptr, nullptr, SW_SHOWNORMAL);
    CoTaskMemFree(uri);
  }
  return S_OK;
}

static HRESULT OnNavStarting(ICoreWebView2*, ICoreWebView2NavigationStartingEventArgs* args) {
  LPWSTR uri = nullptr;
  args->get_Uri(&uri);
  if (uri) {
    std::wstring u(uri);
    CoTaskMemFree(uri);
    bool local = u.rfind(L"http://127.0.0.1:", 0) == 0 || u.rfind(L"about:", 0) == 0 ||
                 u.rfind(L"data:", 0) == 0 || u.rfind(L"edge:", 0) == 0;
    if (!local) {
      args->put_Cancel(TRUE);
      ShellExecuteW(g_hwnd, L"open", u.c_str(), nullptr, nullptr, SW_SHOWNORMAL);
    }
  }
  return S_OK;
}

static HRESULT OnNavCompleted(ICoreWebView2*, ICoreWebView2NavigationCompletedEventArgs* args) {
  BOOL ok = FALSE;
  args->get_IsSuccess(&ok);
  Log(L"nav completed success=%d pending=%d", (int)ok, (int)!g_pendingUrl.empty());
  if (!g_pendingUrl.empty() && g_webview) {
    std::wstring url = g_pendingUrl;
    HRESULT hr = g_webview->Navigate(url.c_str());
    Log(L"pending navigate hr=0x%08X", (unsigned)hr);
    if (SUCCEEDED(hr)) g_pendingUrl.clear();
  }
  return S_OK;
}

static HRESULT OnAccelKey(ICoreWebView2Controller*, ICoreWebView2AcceleratorKeyPressedEventArgs* args) {
  COREWEBVIEW2_KEY_EVENT_KIND kind;
  UINT key = 0;
  args->get_KeyEventKind(&kind);
  args->get_VirtualKey(&key);
  if (kind != COREWEBVIEW2_KEY_EVENT_KIND_KEY_DOWN &&
      kind != COREWEBVIEW2_KEY_EVENT_KIND_SYSTEM_KEY_DOWN) return S_OK;
  bool ctrl = (GetKeyState(VK_CONTROL) & 0x8000) != 0;
  if (key == VK_F5 || (ctrl && key == 'R')) {
    if (g_webview) g_webview->Reload();
    args->put_Handled(TRUE);
  } else if (key == VK_F12) {
    if (g_webview) g_webview->OpenDevToolsWindow();
    args->put_Handled(TRUE);
  }
  return S_OK;
}

static void InitWebView() {
  HMODULE loader = LoadLibraryW((g_exeDir + L"\\WebView2Loader.dll").c_str());
  Log(L"InitWebView loader=%p", (void*)loader);
  if (!loader) {
    Fatal(L"WebView2Loader.dll is missing next to OrionAgent.exe.");
    return;
  }
  auto createEnv = reinterpret_cast<PFN_CreateEnv>(
      GetProcAddress(loader, "CreateCoreWebView2EnvironmentWithOptions"));
  Log(L"createEnv=%p", (void*)createEnv);
  if (!createEnv) {
    Fatal(L"WebView2Loader.dll is invalid (CreateCoreWebView2EnvironmentWithOptions not found).");
    return;
  }
  std::wstring udf = g_dataDir + L"\\WebView2";
  HRESULT hrEnv = createEnv(nullptr, udf.c_str(), nullptr,
      new Handler<ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler, HRESULT, ICoreWebView2Environment*>(
          [](HRESULT hr, ICoreWebView2Environment* env) -> HRESULT {
            Log(L"env callback hr=0x%08X env=%p", (unsigned)hr, (void*)env);
            if (FAILED(hr) || !env) {
              Fatal(L"Could not create the WebView2 environment.\nInstall the Microsoft Edge WebView2 Runtime (evergreen).");
              return S_OK;
            }
            env->CreateCoreWebView2Controller(g_hwnd,
                new Handler<ICoreWebView2CreateCoreWebView2ControllerCompletedHandler, HRESULT, ICoreWebView2Controller*>(
                    [](HRESULT hr2, ICoreWebView2Controller* ctl) -> HRESULT {
                      Log(L"controller callback hr=0x%08X ctl=%p", (unsigned)hr2, (void*)ctl);
                      if (FAILED(hr2) || !ctl) {
                        Fatal(L"Could not create the WebView2 controller.");
                        return S_OK;
                      }
                      // WebView2 hands out BORROWED references in callbacks and
                      // get_ accessors: AddRef before keeping them alive.
                      ctl->AddRef();
                      g_controller.attach(ctl);
                      ICoreWebView2* wv = nullptr;
                      ctl->get_CoreWebView2(&wv);
                      if (wv) wv->AddRef();
                      g_webview.attach(wv);
                      ResizeController();
                      ctl->put_IsVisible(TRUE);

                      CPtr<ICoreWebView2Settings> settings;
                      g_webview->get_Settings(&settings);
                      if (settings) {
                        settings->put_IsStatusBarEnabled(FALSE);
                        settings->put_AreDefaultContextMenusEnabled(FALSE);
                        settings->put_AreDevToolsEnabled(TRUE);
                        settings->put_IsZoomControlEnabled(FALSE);
                      }
                      CPtr<ICoreWebView2Settings3> settings3;
                      if (settings &&
                          SUCCEEDED(settings->QueryInterface(__uuidof(ICoreWebView2Settings3),
                                                             reinterpret_cast<void**>(&settings3)))) {
                        settings3->put_AreBrowserAcceleratorKeysEnabled(FALSE);
                      }
                      EventRegistrationToken tok{};
                      g_webview->add_WebMessageReceived(
                          new Handler<ICoreWebView2WebMessageReceivedEventHandler, ICoreWebView2*, ICoreWebView2WebMessageReceivedEventArgs*>(OnWebMessage), &tok);
                      g_webview->add_NewWindowRequested(
                          new Handler<ICoreWebView2NewWindowRequestedEventHandler, ICoreWebView2*, ICoreWebView2NewWindowRequestedEventArgs*>(OnNewWindow), &tok);
                      g_webview->add_NavigationStarting(
                          new Handler<ICoreWebView2NavigationStartingEventHandler, ICoreWebView2*, ICoreWebView2NavigationStartingEventArgs*>(OnNavStarting), &tok);
                      g_webview->add_NavigationCompleted(
                          new Handler<ICoreWebView2NavigationCompletedEventHandler, ICoreWebView2*, ICoreWebView2NavigationCompletedEventArgs*>(OnNavCompleted), &tok);
                      ctl->add_AcceleratorKeyPressed(
                          new Handler<ICoreWebView2AcceleratorKeyPressedEventHandler, ICoreWebView2Controller*, ICoreWebView2AcceleratorKeyPressedEventArgs*>(OnAccelKey), &tok);

                      HRESULT hrNav = g_webview->NavigateToString(kSplash);
                      Log(L"splash navigate hr=0x%08X", (unsigned)hrNav);
                      return S_OK;
                    }));
            return S_OK;
          }));
  Log(L"createEnv returned hr=0x%08X", (unsigned)hrEnv);
}

// ---------------------------------------------------------------------------
// Window procedure (borderless frame with resize borders)
// ---------------------------------------------------------------------------
static LRESULT CALLBACK WndProc(HWND hwnd, UINT msg, WPARAM wParam, LPARAM lParam) {
  switch (msg) {
    case WM_NCCALCSIZE:
      if (wParam) return 0;   // client area = whole window (no native caption)
      break;

    case WM_GETMINMAXINFO: {
      MINMAXINFO* mmi = reinterpret_cast<MINMAXINFO*>(lParam);
      HMONITOR mon = MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST);
      MONITORINFO mi{sizeof(mi)};
      GetMonitorInfoW(mon, &mi);
      mmi->ptMaxPosition.x = mi.rcWork.left - mi.rcMonitor.left;
      mmi->ptMaxPosition.y = mi.rcWork.top - mi.rcMonitor.top;
      mmi->ptMaxSize.x = mi.rcWork.right - mi.rcWork.left;
      mmi->ptMaxSize.y = mi.rcWork.bottom - mi.rcWork.top;
      mmi->ptMaxTrackSize.x = mi.rcWork.right - mi.rcWork.left + GetSystemMetrics(SM_CXSIZEFRAME) * 2;
      mmi->ptMaxTrackSize.y = mi.rcWork.bottom - mi.rcWork.top + GetSystemMetrics(SM_CYSIZEFRAME) * 2;
      return 0;
    }

    case WM_NCHITTEST: {
      POINT pt{GET_X_LPARAM(lParam), GET_Y_LPARAM(lParam)};
      ScreenToClient(hwnd, &pt);
      RECT rc;
      GetClientRect(hwnd, &rc);
      if (!g_maximized) {
        const int b = 8;
        bool top = pt.y < b, bot = pt.y >= rc.bottom - b;
        bool left = pt.x < b, right = pt.x >= rc.right - b;
        if (top && left) return HTTOPLEFT;
        if (top && right) return HTTOPRIGHT;
        if (bot && left) return HTBOTTOMLEFT;
        if (bot && right) return HTBOTTOMRIGHT;
        if (top) return HTTOP;
        if (bot) return HTBOTTOM;
        if (left) return HTLEFT;
        if (right) return HTRIGHT;
      }
      return HTCLIENT;
    }

    case WM_ERASEBKGND: {
      RECT rc;
      GetClientRect(hwnd, &rc);
      FillRect(reinterpret_cast<HDC>(wParam), &rc, g_darkBrush);
      return 1;
    }

    case WM_SIZE: {
      ResizeController();
      bool maxed = (wParam == SIZE_MAXIMIZED);
      if (maxed != g_maximized) {
        g_maximized = maxed;
        PostWeb(std::wstring(L"{\"type\":\"window-state\",\"maximized\":") + (maxed ? L"true" : L"false") + L"}");
      }
      if (wParam == SIZE_RESTORED) SaveBounds();
      return 0;
    }

    case WM_EXITSIZEMOVE:
      SaveBounds();
      return 0;

    case WM_DPICHANGED: {
      RECT* suggested = reinterpret_cast<RECT*>(lParam);
      SetWindowPos(hwnd, nullptr, suggested->left, suggested->top,
                   suggested->right - suggested->left, suggested->bottom - suggested->top,
                   SWP_NOZORDER | SWP_NOACTIVATE);
      return 0;
    }

    case WM_APP_READY: {
      g_ready = true;
      wchar_t url[128];
      swprintf(url, 128, L"http://127.0.0.1:%d/?desktop=1", static_cast<int>(wParam));
      Log(L"READY port=%d webview=%p", (int)wParam, (void*)g_webview.get());
      // A navigation may still be in flight (splash); retry on NavigationCompleted.
      g_pendingUrl = url;
      if (g_webview) {
        HRESULT hrN = g_webview->Navigate(url);
        Log(L"app navigate hr=0x%08X", (unsigned)hrN);
        if (SUCCEEDED(hrN)) g_pendingUrl.clear();
      }
      if (g_hidden) TrayBalloon(L"Orion", L"Agent backend is ready.");
      return 0;
    }

    case WM_APP_SUPDEAD:
      if (!g_quitting && g_webview) g_webview->NavigateToString(kDeadPage);
      return 0;

    case WM_APP_TRAY:
      if (lParam == WM_LBUTTONUP || lParam == WM_LBUTTONDBLCLK) {
        ShowFromTray();
      } else if (lParam == WM_RBUTTONUP) {
        POINT pt;
        GetCursorPos(&pt);
        HMENU menu = CreatePopupMenu();
        AppendMenuW(menu, MF_STRING, 1, L"Open Orion");
        AppendMenuW(menu, MF_SEPARATOR, 0, nullptr);
        AppendMenuW(menu, MF_STRING, 2, L"Quit");
        SetForegroundWindow(hwnd);
        TrackPopupMenu(menu, TPM_RIGHTBUTTON, pt.x, pt.y, 0, hwnd, nullptr);
        DestroyMenu(menu);
      }
      return 0;

    case WM_COMMAND:
      if (LOWORD(wParam) == 1) ShowFromTray();
      else if (LOWORD(wParam) == 2) DoQuit();
      return 0;

    case WM_CLOSE:
      if (g_quitting) { DestroyWindow(hwnd); return 0; }
      // Close = residency: hide to tray so scheduled tasks keep running.
      SaveBounds();
      g_hidden = true;
      ShowWindow(hwnd, SW_HIDE);
      TrayAdd();
      TrayBalloon(L"Orion", L"Still running in the tray — scheduled tasks stay active. Right-click the tray icon to quit.");
      return 0;

    case WM_QUERYENDSESSION:
      return TRUE;

    case WM_ENDSESSION:
      if (wParam) {
        g_quitting = true;
        WriteQuit();
        if (g_job) CloseHandle(g_job);
        g_job = nullptr;
      }
      return 0;

    case WM_DESTROY:
      TrayRemove();
      PostQuitMessage(0);
      return 0;
  }
  return DefWindowProcW(hwnd, msg, wParam, lParam);
}

// ---------------------------------------------------------------------------
// Entry point
// ---------------------------------------------------------------------------
int WINAPI wWinMain(HINSTANCE hInst, HINSTANCE, PWSTR, int nCmdShow) {
  // Single instance: focus the existing window instead of starting twice.
  HANDLE mutex = CreateMutexW(nullptr, TRUE, kMutexName);
  if (GetLastError() == ERROR_ALREADY_EXISTS) {
    HWND existing = FindWindowW(kClass, nullptr);
    if (existing) {
      ShowWindow(existing, SW_SHOW);
      if (IsIconic(existing)) ShowWindow(existing, SW_RESTORE);
      SetForegroundWindow(existing);
    }
    return 0;
  }

  CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
  g_inst = hInst;
  g_exeDir = ExeDir();
  g_appDir = g_exeDir + L"\\app";

  wchar_t local[MAX_PATH];
  if (SUCCEEDED(SHGetFolderPathW(nullptr, CSIDL_LOCAL_APPDATA, nullptr, 0, local))) {
    g_dataDir = std::wstring(local) + L"\\OrionAgent";
  } else {
    g_dataDir = g_exeDir + L"\\data";
  }
  CreateDirectoryW(g_dataDir.c_str(), nullptr);

  g_icon = LoadIconW(hInst, MAKEINTRESOURCEW(1));
  g_darkBrush = CreateSolidBrush(RGB(13, 13, 17));

  WNDCLASSEXW wc{};
  wc.cbSize = sizeof(wc);
  wc.lpfnWndProc = WndProc;
  wc.hInstance = hInst;
  wc.hIcon = g_icon;
  wc.hIconSm = g_icon;
  wc.hCursor = LoadCursorW(nullptr, IDC_ARROW);
  wc.hbrBackground = g_darkBrush;
  wc.lpszClassName = kClass;
  RegisterClassExW(&wc);

  RECT rc{0, 0, 1280, 820};
  if (!LoadBounds(&rc)) {
    RECT wa;
    SystemParametersInfoW(SPI_GETWORKAREA, 0, &wa, 0);
    LONG w = 1280, h = 820;
    rc.left = wa.left + ((wa.right - wa.left) - w) / 2;
    rc.top = wa.top + ((wa.bottom - wa.top) - h) / 2;
    rc.right = rc.left + w;
    rc.bottom = rc.top + h;
  }

  g_hwnd = CreateWindowExW(0, kClass, L"Orion",
                           WS_POPUP | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX,
                           rc.left, rc.top, rc.right - rc.left, rc.bottom - rc.top,
                           nullptr, nullptr, hInst, nullptr);
  Log(L"startup hwnd=%p exe=%s", (void*)g_hwnd, g_exeDir.c_str());
  if (!g_hwnd) {
    Fatal(L"Failed to create the main window.");
    return 1;
  }

  // Dark frame + rounded corners (no-ops on older Windows builds).
  BOOL dark = TRUE;
  DwmSetWindowAttribute(g_hwnd, 20, &dark, sizeof(dark));
  DWORD corner = 2;  // DWMWCP_ROUND
  DwmSetWindowAttribute(g_hwnd, 33, &corner, sizeof(corner));

  // Job Object: everything the supervisor spawns dies when the app exits.
  g_job = CreateJobObjectW(nullptr, nullptr);
  JOBOBJECT_EXTENDED_LIMIT_INFORMATION jeli{};
  jeli.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
  SetInformationJobObject(g_job, JobObjectExtendedLimitInformation, &jeli, sizeof(jeli));

  ShowWindow(g_hwnd, nCmdShow == SW_SHOWMINIMIZED ? SW_SHOWMINIMIZED : SW_SHOW);
  UpdateWindow(g_hwnd);

  // Loopback DevTools protocol channel is opt-in only (ORION_DEBUG_CDP=1) and
  // restricted to loopback origin so external web pages cannot hijack WebView2.
  wchar_t cdpOpt[8] = {};
  if (GetEnvironmentVariableW(L"ORION_DEBUG_CDP", cdpOpt, 8) > 0 && cdpOpt[0] == L'1') {
    SetEnvironmentVariableW(L"WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS",
                            L"--remote-debugging-port=9222 --remote-allow-origins=http://127.0.0.1:9222");
  }
  InitWebView();
  StartSupervisor();
  Log(L"entering message loop");

  MSG m;
  while (GetMessageW(&m, nullptr, 0, 0)) {
    TranslateMessage(&m);
    DispatchMessageW(&m);
  }

  if (g_job) CloseHandle(g_job);
  if (g_supProc) CloseHandle(g_supProc);
  if (g_stdinWr) CloseHandle(g_stdinWr);
  if (mutex) CloseHandle(mutex);
  CoUninitialize();
  return static_cast<int>(m.wParam);
}
