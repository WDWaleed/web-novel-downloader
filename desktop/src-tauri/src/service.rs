//! Owns the Python sidecar lifecycle: token generation, spawn, handshake,
//! crash detection, restart, and graceful shutdown.
//!
//! The frontend receives the endpoint and bearer token through the
//! `service_endpoint` command. Status events never include the token.

use std::io::{BufRead, BufReader, Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::mpsc;
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

use rand::RngCore;
use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Emitter, Manager, State};

use crate::logging::ServiceLog;
use crate::paths::{AppPaths, ServiceLaunch, bundled_service_executable};

pub const SERVICE_STATUS_EVENT: &str = "service-status";
pub const SERVICE_ERROR_EVENT: &str = "service-error";
const HANDSHAKE_TIMEOUT: Duration = Duration::from_secs(20);
const SHUTDOWN_TIMEOUT: Duration = Duration::from_secs(5);
const MONITOR_INTERVAL: Duration = Duration::from_millis(500);
const RESTART_BACKOFF: Duration = Duration::from_secs(1);
#[cfg(windows)]
use std::os::windows::process::CommandExt;
#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct ServiceHandshake {
    pub event: String,
    pub host: String,
    pub port: u16,
    pub version: String,
}

impl ServiceHandshake {
    pub fn parse(line: &str) -> Result<Self, String> {
        let handshake: Self = serde_json::from_str(line)
            .map_err(|error| format!("invalid handshake JSON: {error}"))?;
        if handshake.event != "ready" {
            return Err(format!("unexpected handshake event: {}", handshake.event));
        }
        let address = handshake
            .host
            .parse::<std::net::IpAddr>()
            .map_err(|_| format!("handshake host is not an IP address: {}", handshake.host))?;
        if !address.is_loopback() {
            return Err(format!(
                "handshake host is not loopback: {}",
                handshake.host
            ));
        }
        if handshake.port == 0 {
            return Err("handshake port must not be zero".to_string());
        }
        Ok(handshake)
    }

    pub fn base_url(&self) -> String {
        format!("http://{}:{}", self.host, self.port)
    }
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct ServiceError {
    pub code: String,
    pub message: String,
    pub retryable: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub details: Option<serde_json::Value>,
}

impl ServiceError {
    fn new(code: &str, message: impl Into<String>, retryable: bool) -> Self {
        Self {
            code: code.to_string(),
            message: message.into(),
            retryable,
            details: None,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum ServiceStatus {
    Starting,
    Ready,
    Restarting,
    Stopping,
    Stopped,
    Failed,
}

impl ServiceStatus {
    fn label(self) -> &'static str {
        match self {
            Self::Starting => "starting",
            Self::Ready => "ready",
            Self::Restarting => "restarting",
            Self::Stopping => "stopping",
            Self::Stopped => "stopped",
            Self::Failed => "failed",
        }
    }
}

#[derive(Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ServiceEndpoint {
    pub base_url: String,
    pub token: String,
    pub version: String,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ServiceEndpointInfo {
    pub base_url: String,
    pub version: String,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ServiceStatusInfo {
    pub status: ServiceStatus,
    pub endpoint: Option<ServiceEndpointInfo>,
    pub error: Option<ServiceError>,
    pub restart_count: u32,
    pub log_path: String,
}

/// Snapshot used by the crash screen's "Copy diagnostics" action.
#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ServiceDiagnostics {
    pub app_version: String,
    pub service_version: Option<String>,
    pub service_status: ServiceStatus,
    pub service_error: Option<ServiceError>,
    pub data_dir: String,
    pub log_dir: String,
    pub desktop_log_path: String,
    pub operating_system: String,
    pub restarts: u32,
}

struct ServiceState {
    child: Option<Child>,
    endpoint: Option<ServiceEndpoint>,
    status: ServiceStatus,
    error: Option<ServiceError>,
    restarts: u32,
    shutting_down: bool,
    generation: u64,
}

impl Default for ServiceState {
    fn default() -> Self {
        Self {
            child: None,
            endpoint: None,
            status: ServiceStatus::Stopped,
            error: None,
            restarts: 0,
            shutting_down: false,
            generation: 0,
        }
    }
}

pub struct ServiceManager {
    app: AppHandle,
    paths: AppPaths,
    log: Arc<ServiceLog>,
    state: Mutex<ServiceState>,
}

impl ServiceManager {
    pub fn new(app: AppHandle, paths: AppPaths, log: Arc<ServiceLog>) -> Result<Self, String> {
        log.write_line(
            "app",
            &format!(
                "WNDownloader {} starting ({} mode, data {})",
                env!("CARGO_PKG_VERSION"),
                if paths.development {
                    "development"
                } else {
                    "packaged"
                },
                paths.data_dir.display()
            ),
        );
        Ok(Self {
            app,
            paths,
            log,
            state: Mutex::new(ServiceState::default()),
        })
    }

    /// Begin the first start in a background thread so the window can paint.
    pub fn start(self: &Arc<Self>) {
        {
            let mut state = self.lock();
            if state.child.is_some() || state.status == ServiceStatus::Starting {
                return;
            }
            state.generation = state.generation.wrapping_add(1);
            state.shutting_down = false;
            state.status = ServiceStatus::Starting;
            state.error = None;
            state.endpoint = None;
        }
        self.log.write_line("app", "Starting the Python service");
        self.emit_status();

        let manager = Arc::clone(self);
        thread::spawn(move || manager.spawn_until_ready());
    }

    /// Graceful HTTP shutdown, 5 second wait, then a hard kill.
    pub fn shutdown(&self) {
        let (endpoint, had_process) = {
            let mut state = self.lock();
            let had_process = state.child.is_some() || state.endpoint.is_some();
            state.shutting_down = true;
            state.generation = state.generation.wrapping_add(1);
            state.status = ServiceStatus::Stopping;
            state.error = None;
            let endpoint = state.endpoint.take();
            (endpoint, had_process)
        };
        self.emit_status();
        if !had_process {
            self.mark_stopped();
            return;
        }

        self.log.write_line("app", "Stopping the Python service");
        if let Some(endpoint) = endpoint {
            match request_shutdown(&endpoint.base_url, &endpoint.token) {
                Ok(()) => self
                    .log
                    .write_line("app", "Service accepted the shutdown request"),
                Err(error) => self
                    .log
                    .write_line("app", &format!("Service shutdown request failed: {error}")),
            }
        }

        let mut child = {
            let mut state = self.lock();
            state.child.take()
        };
        if let Some(child) = child.as_mut() {
            let deadline = Instant::now() + SHUTDOWN_TIMEOUT;
            let mut exited = false;
            while Instant::now() < deadline {
                match child.try_wait() {
                    Ok(Some(status)) => {
                        self.log
                            .write_line("app", &format!("Service exited with {status}"));
                        exited = true;
                        break;
                    }
                    Ok(None) => thread::sleep(Duration::from_millis(50)),
                    Err(error) => {
                        self.log
                            .write_line("app", &format!("Could not wait for service: {error}"));
                        break;
                    }
                }
            }
            if !exited {
                self.log
                    .write_line("app", "Service did not stop in time; killing it");
                kill_child_tree(child);
            }
        }
        self.mark_stopped();
    }

    /// Manual restart: stop the current process, reset the crash budget, and
    /// re-resolve the development/bundled executable from scratch.
    pub fn restart(self: &Arc<Self>) -> Result<ServiceStatusInfo, ServiceError> {
        self.shutdown();
        {
            let mut state = self.lock();
            state.shutting_down = false;
            state.restarts = 0;
            state.status = ServiceStatus::Starting;
            state.error = None;
            state.generation = state.generation.wrapping_add(1);
        }
        self.log.write_line("app", "Restarting the Python service");
        self.emit_status();
        self.spawn_until_ready();

        let snapshot = self.snapshot();
        if snapshot.status == ServiceStatus::Ready {
            Ok(snapshot)
        } else {
            Err(snapshot.error.unwrap_or_else(|| {
                ServiceError::new("service_unavailable", "Service is not ready", true)
            }))
        }
    }

    pub fn endpoint(&self) -> Result<ServiceEndpoint, ServiceError> {
        let state = self.lock();
        if state.status == ServiceStatus::Ready {
            if let Some(endpoint) = &state.endpoint {
                return Ok(endpoint.clone());
            }
        }
        Err(ServiceError::new(
            "service_unavailable",
            format!("The local service is {}.", state.status.label()),
            true,
        ))
    }

    pub fn snapshot(&self) -> ServiceStatusInfo {
        let state = self.lock();
        ServiceStatusInfo {
            status: state.status,
            endpoint: state.endpoint.as_ref().map(|endpoint| ServiceEndpointInfo {
                base_url: endpoint.base_url.clone(),
                version: endpoint.version.clone(),
            }),
            error: state.error.clone(),
            restart_count: state.restarts,
            log_path: self.log.path().display().to_string(),
        }
    }

    pub fn diagnostics(&self) -> ServiceDiagnostics {
        let snapshot = self.snapshot();
        ServiceDiagnostics {
            app_version: env!("CARGO_PKG_VERSION").to_string(),
            service_version: snapshot
                .endpoint
                .as_ref()
                .map(|endpoint| endpoint.version.clone()),
            service_status: snapshot.status,
            service_error: snapshot.error,
            data_dir: self.paths.data_dir.display().to_string(),
            log_dir: self.paths.log_dir.display().to_string(),
            desktop_log_path: snapshot.log_path,
            operating_system: format!("{} {}", std::env::consts::OS, std::env::consts::ARCH),
            restarts: snapshot.restart_count,
        }
    }

    fn spawn_until_ready(self: &Arc<Self>) {
        let generation = self.lock().generation;
        let bundled = self.bundled_executable();
        let launch = match ServiceLaunch::resolve(&self.paths, bundled.as_deref()) {
            Ok(launch) => launch,
            Err(error) => {
                self.fail(generation, "service_start_failed", error, true);
                return;
            }
        };
        if !self.is_current(generation) {
            return;
        }

        let token = generate_token();
        let mut command = Command::new(&launch.program);
        command
            .args(&launch.arguments)
            .current_dir(&launch.working_directory)
            .envs(launch.environment(&token))
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        #[cfg(windows)]
        command.creation_flags(CREATE_NO_WINDOW);

        self.log.write_line(
            "app",
            &format!("Launching service: {}", launch.display_command()),
        );
        let mut child = match command.spawn() {
            Ok(child) => child,
            Err(error) => {
                self.fail(
                    generation,
                    "service_start_failed",
                    format!("Could not start the Python service: {error}"),
                    true,
                );
                return;
            }
        };
        self.log.write_line(
            "app",
            &format!("Service process started with pid {}", child.id()),
        );

        let stdout = match child.stdout.take() {
            Some(stdout) => stdout,
            None => {
                kill_child_tree(&mut child);
                self.fail(
                    generation,
                    "service_start_failed",
                    "Service stdout was not captured",
                    false,
                );
                return;
            }
        };
        let stderr = match child.stderr.take() {
            Some(stderr) => stderr,
            None => {
                kill_child_tree(&mut child);
                self.fail(
                    generation,
                    "service_start_failed",
                    "Service stderr was not captured",
                    false,
                );
                return;
            }
        };

        let (sender, receiver) = mpsc::channel();
        self.spawn_stdout_reader(stdout, sender);
        self.spawn_stderr_reader(stderr);

        let handshake = match receiver.recv_timeout(HANDSHAKE_TIMEOUT) {
            Ok(Ok(handshake)) => handshake,
            Ok(Err(error)) => {
                kill_child_tree(&mut child);
                self.fail(generation, "handshake_failed", error, true);
                return;
            }
            Err(mpsc::RecvTimeoutError::Timeout) => {
                kill_child_tree(&mut child);
                self.fail(
                    generation,
                    "handshake_timeout",
                    format!(
                        "The Python service did not report ready within {} seconds",
                        HANDSHAKE_TIMEOUT.as_secs()
                    ),
                    true,
                );
                return;
            }
            Err(mpsc::RecvTimeoutError::Disconnected) => {
                kill_child_tree(&mut child);
                self.fail(
                    generation,
                    "handshake_failed",
                    "The Python service stdout closed before the handshake",
                    true,
                );
                return;
            }
        };

        if !self.is_current(generation) {
            kill_child_tree(&mut child);
            return;
        }

        self.log.write_line(
            "app",
            &format!(
                "Service ready at {} (version {})",
                handshake.base_url(),
                handshake.version
            ),
        );
        let endpoint = ServiceEndpoint {
            base_url: handshake.base_url(),
            token,
            version: handshake.version,
        };
        {
            let mut state = self.lock();
            if state.generation != generation || state.shutting_down {
                drop(state);
                kill_child_tree(&mut child);
                return;
            }
            state.child = Some(child);
            state.endpoint = Some(endpoint);
            state.status = ServiceStatus::Ready;
            state.error = None;
        }
        self.emit_status();
        self.start_monitor(generation);
    }

    fn spawn_stdout_reader(
        self: &Arc<Self>,
        stdout: impl Read + Send + 'static,
        sender: mpsc::Sender<Result<ServiceHandshake, String>>,
    ) {
        let log = Arc::clone(&self.log);
        thread::spawn(move || {
            let mut handshake_sent = false;
            for line in BufReader::new(stdout).lines() {
                let line = match line {
                    Ok(line) => line,
                    Err(error) => {
                        log.write_line("service", &format!("stdout read error: {error}"));
                        break;
                    }
                };
                if !handshake_sent {
                    match ServiceHandshake::parse(&line) {
                        Ok(handshake) => {
                            handshake_sent = true;
                            let _ = sender.send(Ok(handshake));
                            continue;
                        }
                        Err(_) => log.write_line("service", &line),
                    }
                } else {
                    log.write_line("service", &line);
                }
            }
            if !handshake_sent {
                let _ = sender.send(Err(
                    "The Python service exited before reporting its handshake".to_string(),
                ));
            }
        });
    }

    fn spawn_stderr_reader(self: &Arc<Self>, stderr: impl Read + Send + 'static) {
        let log = Arc::clone(&self.log);
        thread::spawn(move || {
            for line in BufReader::new(stderr).lines() {
                match line {
                    Ok(line) => log.write_line("service:err", &line),
                    Err(error) => {
                        log.write_line("service:err", &format!("stderr read error: {error}"));
                        break;
                    }
                }
            }
        });
    }

    fn start_monitor(self: &Arc<Self>, generation: u64) {
        let manager = Arc::clone(self);
        thread::spawn(move || manager.monitor(generation));
    }

    fn monitor(self: &Arc<Self>, generation: u64) {
        loop {
            thread::sleep(MONITOR_INTERVAL);
            let outcome = {
                let mut state = self.lock();
                if state.generation != generation || state.shutting_down {
                    return;
                }
                let child = match state.child.as_mut() {
                    Some(child) => child,
                    None => return,
                };
                match child.try_wait() {
                    Ok(Some(status)) => {
                        state.child = None;
                        state.endpoint = None;
                        Some(Ok(status))
                    }
                    Ok(None) => None,
                    Err(error) => {
                        state.child = None;
                        state.endpoint = None;
                        Some(Err(error))
                    }
                }
            };
            if let Some(outcome) = outcome {
                match outcome {
                    Ok(status) => {
                        self.handle_crash(generation, format!("Service exited with {status}"))
                    }
                    Err(error) => self.handle_crash(
                        generation,
                        format!("Could not monitor the service process: {error}"),
                    ),
                }
                return;
            }
        }
    }

    fn handle_crash(self: &Arc<Self>, generation: u64, detail: String) {
        let restart = {
            let mut state = self.lock();
            if state.generation != generation || state.shutting_down {
                return;
            }
            if state.restarts == 0 {
                state.restarts = 1;
                state.status = ServiceStatus::Restarting;
                state.endpoint = None;
                state.error = Some(ServiceError::new(
                    "service_restarting",
                    format!("{detail}. Restarting once."),
                    true,
                ));
                true
            } else {
                false
            }
        };
        if restart {
            self.log
                .write_line("app", &format!("{detail}; restarting once"));
            self.emit_status();
            thread::sleep(RESTART_BACKOFF);
            self.spawn_until_ready();
        } else {
            self.fail(
                generation,
                "service_crashed",
                format!("{detail}. The service was restarted once already."),
                true,
            );
        }
    }

    fn fail(&self, generation: u64, code: &str, message: impl Into<String>, retryable: bool) {
        let error = ServiceError::new(code, message, retryable);
        {
            let mut state = self.lock();
            if state.generation != generation || state.shutting_down {
                return;
            }
            state.status = ServiceStatus::Failed;
            state.error = Some(error.clone());
            state.endpoint = None;
            state.child = None;
        }
        self.log
            .write_line("app", &format!("Service failure: {}", error.message));
        self.emit_status();
    }

    fn mark_stopped(&self) {
        {
            let mut state = self.lock();
            state.status = ServiceStatus::Stopped;
            state.error = None;
            state.endpoint = None;
            state.child = None;
        }
        self.log.write_line("app", "Python service stopped");
        self.emit_status();
    }

    fn is_current(&self, generation: u64) -> bool {
        let state = self.lock();
        state.generation == generation && !state.shutting_down
    }

    fn emit_status(&self) {
        let status = self.snapshot();
        let _ = self.app.emit(SERVICE_STATUS_EVENT, &status);
        if status.status == ServiceStatus::Failed {
            if let Some(error) = &status.error {
                let _ = self.app.emit(SERVICE_ERROR_EVENT, error);
            }
        }
    }

    fn bundled_executable(&self) -> Option<PathBuf> {
        self.app
            .path()
            .resource_dir()
            .ok()
            .map(|directory| bundled_service_executable(&directory))
    }

    fn lock(&self) -> std::sync::MutexGuard<'_, ServiceState> {
        match self.state.lock() {
            Ok(guard) => guard,
            Err(poisoned) => poisoned.into_inner(),
        }
    }
}

pub fn generate_token() -> String {
    let mut bytes = [0_u8; 32];
    rand::rng().fill_bytes(&mut bytes);
    bytes.iter().map(|byte| format!("{byte:02x}")).collect()
}

/// Kill the service and any interpreter it launched.
///
/// Windows venv `python.exe` is a launcher that starts the real interpreter as a
/// child. A plain `Child::kill` would orphan that child when the graceful
/// shutdown path times out.
#[cfg(windows)]
fn kill_child_tree(child: &mut Child) {
    let pid = child.id().to_string();
    let killed = Command::new("taskkill")
        .args(["/PID", pid.as_str(), "/T", "/F"])
        .creation_flags(CREATE_NO_WINDOW)
        .status()
        .map(|status| status.success())
        .unwrap_or(false);
    if !killed {
        let _ = child.kill();
    }
    let _ = child.wait();
}

#[cfg(not(windows))]
fn kill_child_tree(child: &mut Child) {
    let _ = child.kill();
    let _ = child.wait();
}

/// Send the authenticated shutdown request over a small loopback HTTP write.
pub fn request_shutdown(base_url: &str, token: &str) -> Result<(), String> {
    if token.contains(['\r', '\n']) {
        return Err("refusing a token with a newline".to_string());
    }
    let authority = base_url
        .strip_prefix("http://")
        .ok_or_else(|| format!("unsupported service URL: {base_url}"))?;
    let address = authority
        .parse::<SocketAddr>()
        .map_err(|error| format!("invalid service address {authority}: {error}"))?;
    let mut stream = TcpStream::connect_timeout(&address, Duration::from_secs(2))
        .map_err(|error| format!("could not connect to the service: {error}"))?;
    stream
        .set_read_timeout(Some(Duration::from_secs(3)))
        .map_err(|error| format!("could not set the read timeout: {error}"))?;
    let request = format!(
        "POST /api/system/shutdown HTTP/1.1\r\nHost: {authority}\r\nAuthorization: Bearer {token}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
    );
    stream
        .write_all(request.as_bytes())
        .map_err(|error| format!("could not send the shutdown request: {error}"))?;
    let mut response = String::new();
    stream
        .read_to_string(&mut response)
        .map_err(|error| format!("could not read the shutdown response: {error}"))?;
    let status = response
        .lines()
        .next()
        .and_then(|line| line.split_whitespace().nth(1))
        .and_then(|code| code.parse::<u16>().ok());
    match status {
        Some(code) if (200..300).contains(&code) => Ok(()),
        Some(code) => Err(format!("service shutdown returned HTTP {code}")),
        None => Err("service shutdown returned an invalid response".to_string()),
    }
}

#[tauri::command]
pub fn service_endpoint(
    manager: State<'_, Arc<ServiceManager>>,
) -> Result<ServiceEndpoint, ServiceError> {
    manager.endpoint()
}

#[tauri::command]
pub fn service_status(manager: State<'_, Arc<ServiceManager>>) -> ServiceStatusInfo {
    manager.snapshot()
}

#[tauri::command]
pub fn restart_service(
    manager: State<'_, Arc<ServiceManager>>,
) -> Result<ServiceStatusInfo, ServiceError> {
    manager.restart()
}

#[tauri::command]
pub fn app_diagnostics(manager: State<'_, Arc<ServiceManager>>) -> ServiceDiagnostics {
    manager.diagnostics()
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use std::net::TcpListener;
    use std::process::{Child, ExitStatus};

    #[test]
    fn parses_a_loopback_handshake() {
        let handshake = ServiceHandshake::parse(
            r#"{"event":"ready","host":"127.0.0.1","port":54321,"version":"2.0.0-alpha.2"}"#,
        )
        .expect("handshake");

        assert_eq!(handshake.base_url(), "http://127.0.0.1:54321");
        assert_eq!(handshake.version, "2.0.0-alpha.2");
    }

    #[test]
    fn rejects_non_ready_or_public_handshakes() {
        assert!(
            ServiceHandshake::parse(r#"{"event":"log","host":"127.0.0.1","port":1,"version":"x"}"#)
                .is_err()
        );
        assert!(
            ServiceHandshake::parse(r#"{"event":"ready","host":"0.0.0.0","port":1,"version":"x"}"#)
                .is_err()
        );
        assert!(
            ServiceHandshake::parse(
                r#"{"event":"ready","host":"127.0.0.1","port":0,"version":"x"}"#
            )
            .is_err()
        );
        assert!(ServiceHandshake::parse("not json").is_err());
    }

    #[test]
    fn generates_a_32_byte_hex_token() {
        let first = generate_token();
        let second = generate_token();

        assert_eq!(first.len(), 64);
        assert!(first.bytes().all(|byte| byte.is_ascii_hexdigit()));
        assert_ne!(first, second);
    }

    #[test]
    fn shutdown_request_carries_the_bearer_token() {
        let listener = TcpListener::bind("127.0.0.1:0").expect("listener");
        let port = listener.local_addr().expect("addr").port();
        let (sender, receiver) = mpsc::channel();
        let handle = thread::spawn(move || {
            let (mut socket, _) = listener.accept().expect("accept");
            let mut request = [0_u8; 2048];
            let read = socket.read(&mut request).expect("read request");
            let request = String::from_utf8_lossy(&request[..read]).into_owned();
            socket
                .write_all(
                    b"HTTP/1.1 202 Accepted\r\nContent-Length: 0\r\nConnection: close\r\n\r\n",
                )
                .expect("write response");
            sender.send(request).expect("send request");
        });

        request_shutdown(&format!("http://127.0.0.1:{port}"), "token-value").expect("shutdown");
        let request = receiver
            .recv_timeout(Duration::from_secs(2))
            .expect("request");
        handle.join().expect("server thread");

        assert!(request.starts_with("POST /api/system/shutdown HTTP/1.1\r\n"));
        assert!(request.contains("Authorization: Bearer token-value\r\n"));
    }

    #[test]
    fn shutdown_request_reports_a_connection_failure() {
        let listener = TcpListener::bind("127.0.0.1:0").expect("listener");
        let port = listener.local_addr().expect("addr").port();
        drop(listener);

        let error = request_shutdown(&format!("http://127.0.0.1:{port}"), "token")
            .expect_err("closed port");

        assert!(error.contains("could not connect"));
    }

    struct KillOnDrop(Option<Child>);

    impl Drop for KillOnDrop {
        fn drop(&mut self) {
            if let Some(mut child) = self.0.take() {
                kill_child_tree(&mut child);
            }
        }
    }

    fn wait_for_exit(child: &mut Child, timeout: Duration) -> Option<ExitStatus> {
        let deadline = Instant::now() + timeout;
        while Instant::now() < deadline {
            match child.try_wait() {
                Ok(Some(status)) => return Some(status),
                Ok(None) => thread::sleep(Duration::from_millis(50)),
                Err(_) => return None,
            }
        }
        None
    }

    fn http_status(base_url: &str, method: &str, path: &str, token: Option<&str>) -> String {
        let authority = base_url.strip_prefix("http://").expect("http base");
        let address: SocketAddr = authority.parse().expect("address");
        let mut stream =
            TcpStream::connect_timeout(&address, Duration::from_secs(2)).expect("connect");
        let authorization = token
            .map(|token| format!("Authorization: Bearer {token}\r\n"))
            .unwrap_or_default();
        let request = format!(
            "{method} {path} HTTP/1.1\r\nHost: {authority}\r\n{authorization}Content-Length: 0\r\nConnection: close\r\n\r\n"
        );
        stream.write_all(request.as_bytes()).expect("write request");
        let mut response = String::new();
        stream.read_to_string(&mut response).expect("read response");
        response.lines().next().unwrap_or_default().to_string()
    }

    #[test]
    #[ignore = "starts the real Python service from the repository .venv"]
    fn dev_service_handshake_health_and_shutdown() {
        let repository = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .parent()
            .and_then(std::path::Path::parent)
            .expect("repository root")
            .to_path_buf();
        let temp = tempfile::tempdir().expect("temp dir");
        let paths = AppPaths {
            repository_root: repository,
            data_dir: temp.path().join("data"),
            log_dir: temp.path().join("logs"),
            development: true,
        };
        fs::create_dir_all(&paths.log_dir).expect("log dir");
        let launch = ServiceLaunch::resolve(&paths, None).expect("launch");
        let token = generate_token();
        let mut command = Command::new(&launch.program);
        command
            .args(&launch.arguments)
            .current_dir(&launch.working_directory)
            .envs(launch.environment(&token))
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        #[cfg(windows)]
        command.creation_flags(CREATE_NO_WINDOW);
        let child = command.spawn().expect("spawn service");
        let mut child = KillOnDrop(Some(child));

        let stdout = child
            .0
            .as_mut()
            .expect("child")
            .stdout
            .take()
            .expect("stdout");
        let stderr = child
            .0
            .as_mut()
            .expect("child")
            .stderr
            .take()
            .expect("stderr");
        thread::spawn(move || for _ in BufReader::new(stderr).lines() {});
        let (sender, receiver) = mpsc::channel();
        thread::spawn(move || {
            for line in BufReader::new(stdout).lines() {
                let Ok(line) = line else { break };
                if sender.send(line).is_err() {
                    break;
                }
            }
        });
        let handshake = (0..400)
            .find_map(|_| {
                let line = receiver.recv_timeout(Duration::from_millis(50)).ok()?;
                ServiceHandshake::parse(&line).ok()
            })
            .expect("handshake");

        assert_eq!(handshake.host, "127.0.0.1");
        assert!(handshake.port > 0);
        assert_eq!(handshake.version, env!("CARGO_PKG_VERSION"));
        assert!(http_status(&handshake.base_url(), "GET", "/api/health", None).contains(" 200 "));
        assert!(http_status(&handshake.base_url(), "GET", "/api/library", None).contains(" 401 "));
        assert!(
            http_status(&handshake.base_url(), "GET", "/api/library", Some(&token))
                .contains(" 200 ")
        );

        request_shutdown(&handshake.base_url(), &token).expect("shutdown");
        let status = wait_for_exit(child.0.as_mut().expect("child"), Duration::from_secs(5))
            .expect("service exit");
        assert!(status.success());
        child.0 = None;
    }
}
