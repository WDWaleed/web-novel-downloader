mod logging;
mod paths;
mod service;

use std::sync::Arc;

use tauri::{Manager, RunEvent};

use service::{ServiceManager, restart_service, service_endpoint, service_status};

#[tauri::command]
fn app_version() -> &'static str {
    env!("CARGO_PKG_VERSION")
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    let builder = tauri::Builder::default();

    // The updater stays inert in development; M10.3 supplies the endpoint and
    // public key, and the updater capability is added with the release flow.
    #[cfg(not(debug_assertions))]
    let builder = builder.plugin(tauri_plugin_updater::Builder::new().build());

    let app = builder
        .invoke_handler(tauri::generate_handler![
            app_version,
            service_endpoint,
            service_status,
            restart_service
        ])
        .setup(|app| {
            let paths = paths::AppPaths::resolve().map_err(std::io::Error::other)?;
            let manager = Arc::new(
                ServiceManager::new(app.handle().clone(), paths).map_err(std::io::Error::other)?,
            );
            app.manage(Arc::clone(&manager));
            manager.start();
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building the WNDownloader desktop shell");

    app.run(|app_handle, event| {
        if matches!(event, RunEvent::Exit) {
            if let Some(manager) = app_handle.try_state::<Arc<ServiceManager>>() {
                manager.shutdown();
            }
        }
    });
}
