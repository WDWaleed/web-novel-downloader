mod logging;
mod os;
mod paths;
mod service;
mod updater;

use std::sync::Arc;

use tauri::{Manager, RunEvent};

use service::{ServiceManager, app_diagnostics, restart_service, service_endpoint, service_status};

#[tauri::command]
fn app_version() -> &'static str {
    env!("CARGO_PKG_VERSION")
}

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    // The single-instance plugin must be registered before every other plugin
    // so a second launch focuses the existing window instead of starting a
    // second sidecar.
    let builder = tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _argv, _cwd| {
            log::info!(
                target: "app",
                "Second launch detected; focusing the main window"
            );
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.unminimize();
                let _ = window.show();
                let _ = window.set_focus();
            }
        }))
        .plugin(tauri_plugin_window_state::Builder::default().build());

    // The updater plugin is only registered in release builds; the commands in
    // `updater.rs` report `unavailable` in development builds.
    #[cfg(not(debug_assertions))]
    let builder = builder.plugin(tauri_plugin_updater::Builder::new().build());

    let app = builder
        .invoke_handler(tauri::generate_handler![
            app_version,
            app_diagnostics,
            service_endpoint,
            service_status,
            restart_service,
            os::open_path,
            os::reveal_path,
            os::save_epub_copy,
            updater::check_for_update,
            updater::install_update
        ])
        .setup(|app| {
            let paths = paths::AppPaths::resolve().map_err(std::io::Error::other)?;
            let log = Arc::new(
                logging::ServiceLog::new(&paths.log_dir)
                    .map_err(|error| format!("could not create the desktop log: {error}"))?,
            );
            logging::init(Arc::clone(&log));
            log::info!(
                target: "app",
                "Shell {} paths: data={} logs={}",
                env!("CARGO_PKG_VERSION"),
                paths.data_dir.display(),
                paths.log_dir.display()
            );

            let update_manager = updater::UpdateManager::new(&paths.data_dir);
            let manager = Arc::new(
                ServiceManager::new(app.handle().clone(), paths, log)
                    .map_err(std::io::Error::other)?,
            );
            app.manage(Arc::clone(&manager));
            app.manage(update_manager);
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
