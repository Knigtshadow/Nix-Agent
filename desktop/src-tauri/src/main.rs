//! Orion desktop shell. It attaches to the one shared Orion server, or starts
//! `tools/server.py` hidden when none is running, and shows it in a WebView2 window.
//! The server keeps running after the window closes: other Orion windows share it.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::Duration;

use tauri::webview::NewWindowResponse;
use tauri::{Manager, Url, WebviewUrl, WebviewWindowBuilder};

/// The shared server's port: ORION_PORT when set, otherwise 8082.
fn server_port() -> u16 {
    std::env::var("ORION_PORT").ok().and_then(|p| p.parse().ok()).unwrap_or(8082)
}

/// True only when the server on this port answers with the Orion page.
fn is_orion(port: u16) -> bool {
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    let Ok(mut s) = TcpStream::connect_timeout(&addr, Duration::from_millis(500)) else {
        return false;
    };
    let _ = s.set_read_timeout(Some(Duration::from_millis(1500)));
    let request = format!("GET / HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n");
    if s.write_all(request.as_bytes()).is_err() {
        return false;
    }
    let mut page = Vec::new();
    let _ = s.take(16 * 1024).read_to_end(&mut page);
    String::from_utf8_lossy(&page).contains("<title>Orion</title>")
}

/// The project folder: ORION_ROOT, else the nearest parent of the exe holding
/// tools/server.py, else the checkout this binary was built from.
fn project_root() -> Option<PathBuf> {
    let has_server = |p: &Path| p.join("tools").join("server.py").is_file();
    if let Some(root) = std::env::var_os("ORION_ROOT").map(PathBuf::from).filter(|p| has_server(p)) {
        return Some(root);
    }
    if let Ok(exe) = std::env::current_exe() {
        if let Some(root) = exe.ancestors().find(|p| has_server(p)) {
            return Some(root.to_path_buf());
        }
    }
    let built_from = Path::new(env!("CARGO_MANIFEST_DIR")).parent()?.parent()?;
    has_server(built_from).then(|| built_from.to_path_buf())
}

fn start_server(root: &Path, port: u16) -> std::io::Result<()> {
    let python = if cfg!(windows) { "pythonw" } else { "python3" };
    let mut cmd = Command::new(python);
    cmd.arg(root.join("tools").join("server.py"))
        .current_dir(root)
        .env("ORION_HOST", "127.0.0.1")
        .env("ORION_PORT", port.to_string())
        .env("ORION_WORKSPACE", root)
        .env("PYTHONUTF8", "1")
        .env("PYTHONIOENCODING", "utf-8")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    if std::env::var_os("ORION_ENGINE_PROXY").is_none() {
        cmd.env("ORION_ENGINE_PROXY", "http://127.0.0.1:8645");
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    // Not tied to this process: the server outlives the window.
    cmd.spawn()?;
    Ok(())
}

/// Attach to the shared server or start it. Returns its port. When two apps start
/// it at once, the server's exclusive port lets one win and both attach to that one.
fn ensure_server() -> Result<u16, String> {
    let port = server_port();
    if is_orion(port) {
        return Ok(port);
    }
    let root = project_root().ok_or("Cannot find tools/server.py. Set ORION_ROOT to the project folder.")?;
    start_server(&root, port).map_err(|e| format!("Could not start Python: {e}"))?;
    for _ in 0..50 {
        std::thread::sleep(Duration::from_millis(400));
        if is_orion(port) {
            return Ok(port);
        }
    }
    Err(format!("The server did not answer on port {port}."))
}

/// Hand a web link to the default browser without going through a command shell.
fn open_external(url: &Url) {
    if !matches!(url.scheme(), "http" | "https") {
        return;
    }
    #[cfg(windows)]
    unsafe {
        use windows_sys::Win32::UI::{Shell::ShellExecuteW, WindowsAndMessaging::SW_SHOWNORMAL};
        let wide = |s: &str| s.encode_utf16().chain(Some(0)).collect::<Vec<u16>>();
        let (verb, target) = (wide("open"), wide(url.as_str()));
        ShellExecuteW(std::ptr::null_mut(), verb.as_ptr(), target.as_ptr(), std::ptr::null(), std::ptr::null(), SW_SHOWNORMAL);
    }
}

/// The splash page and the local server may navigate in the window; nothing else.
fn is_local(url: &Url) -> bool {
    match url.host_str() {
        Some("tauri.localhost") => true,
        Some("127.0.0.1") => url.port() == Some(server_port()),
        _ => url.scheme() == "tauri" || url.scheme() == "about",
    }
}

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            if let Some(w) = app.get_webview_window("main") {
                let _ = w.unminimize();
                let _ = w.set_focus();
            }
        }))
        .setup(|app| {
            let window = WebviewWindowBuilder::new(app, "main", WebviewUrl::App("index.html".into()))
                .title("Orion")
                .inner_size(1380.0, 880.0)
                .min_inner_size(960.0, 640.0)
                .center()
                .theme(Some(tauri::Theme::Dark))
                .background_color(tauri::window::Color(0x11, 0x11, 0x14, 0xff))
                // Tells Frontend/bootstrap.js this shell keeps the standard Windows title bar.
                .initialization_script("window.__ORION_SHELL__ = 'tauri';")
                // Let the page receive dropped files (attachments) itself.
                .disable_drag_drop_handler()
                .on_navigation(|url| {
                    let local = is_local(url);
                    if !local {
                        open_external(url);
                    }
                    local
                })
                .on_new_window(|url, _| {
                    open_external(&url);
                    NewWindowResponse::Deny
                })
                .build()?;
            std::thread::spawn(move || match ensure_server() {
                Ok(port) => {
                    if let Ok(url) = Url::parse(&format!("http://127.0.0.1:{port}/")) {
                        let _ = window.navigate(url);
                    }
                }
                Err(message) => {
                    let text = format!("document.getElementById('status').textContent = {message:?};");
                    let _ = window.eval(&text);
                }
            });
            Ok(())
        })
        .run(tauri::generate_context!())
        .expect("failed to start Orion");
}
