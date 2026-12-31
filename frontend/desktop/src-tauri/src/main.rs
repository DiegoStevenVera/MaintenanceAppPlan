#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
use serde::Serialize;
use std::{net::TcpListener, sync::Mutex};
use tauri::{Manager, RunEvent, State};
use tauri_plugin_shell::{process::CommandChild, ShellExt};

#[derive(Clone, Serialize)]
struct Connection { url: String, token: String }
struct Service { connection: Connection, child: Mutex<Option<CommandChild>> }

#[derive(Serialize)]
struct LocalReply { status: u16, content_type: String, body: Vec<u8> }

#[tauri::command]
async fn local_request(path: String, method: String, body: Option<String>, service: State<'_, Service>) -> Result<LocalReply, String> {
    let is_pdf = path.strip_prefix("/api/drafts/").and_then(|s| s.strip_suffix("/pdf")).map(|s| uuid::Uuid::parse_str(s).is_ok()).unwrap_or(false);
    let allowed = (method == "GET" && (path == "/api/status" || is_pdf)) || (method == "POST" && path == "/api/drafts");
    if !allowed { return Err("Ruta local no permitida".into()); }
    let client = reqwest::Client::builder().no_proxy().timeout(std::time::Duration::from_secs(45)).build().map_err(|e| e.to_string())?;
    let url = format!("{}{}", service.connection.url, path);
    let mut request = if method == "POST" { client.post(url) } else { client.get(url) };
    request = request.bearer_auth(&service.connection.token);
    if let Some(body) = body { request = request.header("Content-Type", "application/json").body(body); }
    let response = request.send().await.map_err(|e| e.to_string())?;
    let status = response.status().as_u16();
    let content_type = response.headers().get("content-type").and_then(|v| v.to_str().ok()).unwrap_or("application/octet-stream").to_owned();
    let body = response.bytes().await.map_err(|e| e.to_string())?.to_vec();
    Ok(LocalReply { status, content_type, body })
}

fn main() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_shell::init())
        .invoke_handler(tauri::generate_handler![local_request])
        .setup(|app| {
            let custom_root = std::env::var_os("MAINTENANCE_POC_ROOT");
            let writable = custom_root.is_none() || std::env::var("MAINTENANCE_POC_WRITER").as_deref() == Ok("1");
            let root = custom_root.map(std::path::PathBuf::from).unwrap_or(app.path().app_data_dir()?.join("synthetic"));
            let socket = TcpListener::bind("127.0.0.1:0")?;
            let port = socket.local_addr()?.port();
            drop(socket);
            let token = uuid::Uuid::new_v4().to_string();
            let mut args = vec!["--root".to_string(), root.to_string_lossy().into_owned(), "--port".into(), port.to_string(), "--parent-pid".into(), std::process::id().to_string()];
            if writable { args.push("--writer".into()); }
            let command = app.shell().sidecar("desktop-service")?.args(args).env("POC_TOKEN", token.clone());
            #[cfg(target_os = "macos")]
            let command = command.env("DYLD_FALLBACK_LIBRARY_PATH", "/opt/homebrew/lib:/usr/local/lib");
            let (mut events, child) = command.spawn()?;
            tauri::async_runtime::spawn(async move { while events.recv().await.is_some() {} });
            app.manage(Service { connection: Connection { url: format!("http://127.0.0.1:{port}"), token }, child: Mutex::new(Some(child)) });
            Ok(())
        })
        .build(tauri::generate_context!()).expect("Unable to initialize desktop application");
    app.run(|handle, event| {
        if let RunEvent::Exit = event {
            if let Some(service) = handle.try_state::<Service>() {
                if let Some(child) = service.child.lock().unwrap().take() { let _ = child.kill(); }
            }
        }
    });
}
