//! Окно Story Studio. Само запускает сервер (backend) на свободном порту со случайным токеном
//! и завершает его при выходе. Сервер дополнительно следит за PID окна и выходит сам,
//! если окно упало, — висящих процессов не остаётся.

use std::net::TcpListener;
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;

use serde::Serialize;
use tauri::{Manager, RunEvent};

#[derive(Clone, Serialize)]
struct BackendInfo {
    url: String,
    token: String,
}

struct Backend {
    info: BackendInfo,
    child: Mutex<Option<Child>>,
}

#[tauri::command]
fn backend_info(state: tauri::State<'_, Backend>) -> BackendInfo {
    state.info.clone()
}

fn free_port() -> u16 {
    TcpListener::bind("127.0.0.1:0")
        .and_then(|l| l.local_addr())
        .map(|a| a.port())
        .unwrap_or(8765)
}

fn random_token() -> String {
    let mut buf = [0u8; 24];
    getrandom::fill(&mut buf).expect("нет источника случайности");
    buf.iter().map(|b| format!("{b:02x}")).collect()
}

/// Как запускать сервер: собранный exe рядом с программой (установщик) или uv из исходников (разработка).
fn backend_command(exe_dir: Option<PathBuf>) -> Command {
    if let Some(dir) = exe_dir {
        let packaged = dir.join("backend").join("storystudio-backend.exe");
        if packaged.exists() {
            return Command::new(packaged);
        }
    }
    let src = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("..").join("backend");
    let mut c = Command::new("uv");
    c.args(["run", "--project"]).arg(src).args(["python", "-m", "storystudio"]);
    c
}

fn spawn_backend(port: u16, token: &str) -> Option<Child> {
    let exe_dir = std::env::current_exe().ok().and_then(|p| p.parent().map(|d| d.to_path_buf()));
    let mut cmd = backend_command(exe_dir);
    cmd.args(["--port", &port.to_string(), "--parent-pid", &std::process::id().to_string()])
        .env("STORYSTUDIO_TOKEN", token)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW: без чёрного окна консоли
    }
    match cmd.spawn() {
        Ok(child) => Some(child),
        Err(e) => {
            eprintln!("не удалось запустить сервер: {e}");
            None
        }
    }
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let port = free_port();
    let token = random_token();
    let child = spawn_backend(port, &token);

    let app = tauri::Builder::default()
        .plugin(tauri_plugin_opener::init())
        .manage(Backend {
            info: BackendInfo { url: format!("http://127.0.0.1:{port}"), token },
            child: Mutex::new(child),
        })
        .invoke_handler(tauri::generate_handler![backend_info])
        .build(tauri::generate_context!())
        .expect("не удалось запустить Story Studio");

    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            if let Some(mut c) = handle.state::<Backend>().child.lock().unwrap().take() {
                let _ = c.kill();
                let _ = c.wait();
            }
        }
    });
}
