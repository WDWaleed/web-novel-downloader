//! App updater glue: launch and manual checks, a persisted 24-hour throttle,
//! download progress, install/restart, and signature verification helpers.
//!
//! The Tauri updater plugin performs the signed `latest.json` check and
//! verifies the minisign signature of every downloaded installer. This module
//! owns the policy around it: the app checks once on launch and at most once
//! per 24 hours, manual checks always run, progress is emitted to the UI, and
//! the Python sidecar is stopped before the Windows installer exits the app.

// Release-only paths are compiled out in debug builds; the tests still cover
// the throttle, persistence, and signature helpers in both profiles.
#![cfg_attr(debug_assertions, allow(dead_code))]

use std::fs;
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::{SystemTime, UNIX_EPOCH};

#[cfg(test)]
use base64::Engine as _;
#[cfg(test)]
use minisign_verify::{PublicKey, Signature};
use serde::{Deserialize, Serialize};
use tauri::{AppHandle, State};

#[cfg(not(debug_assertions))]
use std::sync::Arc;
#[cfg(not(debug_assertions))]
use std::sync::atomic::{AtomicU64, Ordering};
#[cfg(not(debug_assertions))]
use tauri::{Emitter, Manager};

#[cfg(not(debug_assertions))]
use crate::service::ServiceManager;

pub const UPDATE_PROGRESS_EVENT: &str = "update-progress";
pub const UPDATE_CHECK_INTERVAL_SECS: i64 = 24 * 60 * 60;
const UPDATE_CHECK_FILE: &str = "update-check.json";

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq, Default)]
#[serde(rename_all = "camelCase")]
struct UpdateCheckFile {
    last_check_at: Option<i64>,
}

/// Persisted 24-hour launch-check throttle stored next to the library.
pub struct UpdateManager {
    state_path: PathBuf,
    last_check_at: Mutex<Option<i64>>,
}

impl UpdateManager {
    pub fn new(data_dir: &Path) -> Self {
        let state_path = data_dir.join(UPDATE_CHECK_FILE);
        let last_check_at = load_last_check(&state_path);
        Self {
            state_path,
            last_check_at: Mutex::new(last_check_at),
        }
    }

    pub fn last_check_at(&self) -> Option<i64> {
        *self
            .last_check_at
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    pub fn record_check(&self, timestamp: i64) {
        {
            let mut guard = self
                .last_check_at
                .lock()
                .unwrap_or_else(|poisoned| poisoned.into_inner());
            *guard = Some(timestamp);
        }
        let payload = UpdateCheckFile {
            last_check_at: Some(timestamp),
        };
        match serde_json::to_string_pretty(&payload) {
            Ok(json) => {
                if let Some(parent) = self.state_path.parent() {
                    let _ = fs::create_dir_all(parent);
                }
                if let Err(error) = fs::write(&self.state_path, json) {
                    log::warn!(
                        target: "updater",
                        "Could not persist the update check time: {error}"
                    );
                }
            }
            Err(error) => log::warn!(
                target: "updater",
                "Could not serialize the update check time: {error}"
            ),
        }
    }
}

#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
#[serde(tag = "status", rename_all = "camelCase", rename_all_fields = "camelCase")]
pub enum UpdateCheckResult {
    Available {
        current_version: String,
        version: String,
        date: Option<String>,
        notes: Option<String>,
        checked_at: String,
    },
    UpToDate {
        current_version: String,
        checked_at: String,
    },
    Throttled {
        current_version: String,
        next_check_at: String,
    },
    #[allow(dead_code)]
    Unavailable {
        current_version: String,
        message: String,
    },
}

#[derive(Debug, Clone, Serialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct UpdateProgress {
    pub phase: String,
    pub downloaded: u64,
    pub total: Option<u64>,
}

pub fn now_unix() -> i64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|duration| duration.as_secs() as i64)
        .unwrap_or(0)
}

pub fn format_unix_rfc3339(timestamp: i64) -> String {
    time::OffsetDateTime::from_unix_timestamp(timestamp)
        .ok()
        .and_then(|value| {
            value
                .format(&time::format_description::well_known::Rfc3339)
                .ok()
        })
        .unwrap_or_else(|| "1970-01-01T00:00:00Z".to_string())
}

/// Whether a launch check is due under the 24-hour throttle.
pub fn launch_check_due(last_check_at: Option<i64>, now: i64) -> bool {
    match last_check_at {
        None => true,
        Some(last) => now.saturating_sub(last) >= UPDATE_CHECK_INTERVAL_SECS,
    }
}

/// When the next throttled launch check becomes due.
pub fn next_check_unix(last_check_at: Option<i64>, now: i64) -> i64 {
    match last_check_at {
        Some(last) => last.saturating_add(UPDATE_CHECK_INTERVAL_SECS),
        None => now,
    }
}

fn load_last_check(path: &Path) -> Option<i64> {
    let text = fs::read_to_string(path).ok()?;
    serde_json::from_str::<UpdateCheckFile>(&text)
        .ok()?
        .last_check_at
}

#[cfg(test)]
fn decode_base64_text(value: &str) -> Result<String, String> {
    let bytes = base64::engine::general_purpose::STANDARD
        .decode(value.trim())
        .map_err(|error| format!("invalid base64: {error}"))?;
    String::from_utf8(bytes).map_err(|error| format!("not UTF-8: {error}"))
}

/// Verify a base64-encoded Tauri updater signature against artifact bytes.
///
/// The updater plugin performs this check before installing; this helper is
/// the test harness that proves tampered artifacts and signatures are refused.
#[cfg(test)]
pub fn verify_update_signature(
    data: &[u8],
    signature_b64: &str,
    pubkey_b64: &str,
) -> Result<(), String> {
    let public_key_text = decode_base64_text(pubkey_b64)
        .map_err(|error| format!("invalid public key encoding: {error}"))?;
    let public_key = PublicKey::decode(&public_key_text)
        .map_err(|error| format!("invalid public key: {error}"))?;
    let signature_text = decode_base64_text(signature_b64)
        .map_err(|error| format!("invalid signature encoding: {error}"))?;
    let signature = Signature::decode(&signature_text)
        .map_err(|error| format!("invalid signature: {error}"))?;
    public_key
        .verify(data, &signature, true)
        .map_err(|error| format!("signature verification failed: {error}"))
}

/// Read the `version` field from a signature's trusted comment, when present.
#[cfg(test)]
pub fn signed_version_from_signature(signature_b64: &str) -> Option<String> {
    let text = decode_base64_text(signature_b64).ok()?;
    let signature = Signature::decode(&text).ok()?;
    signature
        .trusted_comment()
        .split('\t')
        .find_map(|field| field.strip_prefix("version:"))
        .map(str::to_string)
}

#[cfg(not(debug_assertions))]
fn download_error_message(error: &tauri_plugin_updater::Error) -> String {
    use tauri_plugin_updater::Error;
    match error {
        Error::Minisign(_)
        | Error::Base64(_)
        | Error::SignatureUtf8(_)
        | Error::SignedVersionMismatch { .. }
        | Error::MissingSignedVersion => format!(
            "The update package failed signature verification and was not installed: {error}"
        ),
        _ => format!("The update could not be downloaded: {error}"),
    }
}

#[tauri::command]
pub async fn check_for_update(
    app: AppHandle,
    manager: State<'_, UpdateManager>,
    manual: bool,
) -> Result<UpdateCheckResult, String> {
    #[cfg(debug_assertions)]
    {
        let _ = (&app, manager, manual);
        Ok(UpdateCheckResult::Unavailable {
            current_version: env!("CARGO_PKG_VERSION").to_string(),
            message: "Updates are disabled in development builds.".to_string(),
        })
    }
    #[cfg(not(debug_assertions))]
    {
        check_for_update_release(&app, manager.inner(), manual, now_unix()).await
    }
}

#[tauri::command]
pub async fn install_update(app: AppHandle, version: String) -> Result<(), String> {
    #[cfg(debug_assertions)]
    {
        let _ = (&app, &version);
        Err("Updates are disabled in development builds.".to_string())
    }
    #[cfg(not(debug_assertions))]
    {
        install_update_release(app, version).await
    }
}

#[cfg(not(debug_assertions))]
async fn check_for_update_release(
    app: &AppHandle,
    manager: &UpdateManager,
    manual: bool,
    now: i64,
) -> Result<UpdateCheckResult, String> {
    use tauri_plugin_updater::UpdaterExt;

    let current_version = app.package_info().version.to_string();
    let last_check = manager.last_check_at();
    if !manual && !launch_check_due(last_check, now) {
        return Ok(UpdateCheckResult::Throttled {
            current_version,
            next_check_at: format_unix_rfc3339(next_check_unix(last_check, now)),
        });
    }

    let checked_at = format_unix_rfc3339(now);
    let updater = app
        .updater()
        .map_err(|error| format!("Could not initialize the updater: {error}"))?;
    let outcome = updater.check().await;
    manager.record_check(now);
    match outcome {
        Ok(Some(update)) => {
            log::info!(
                target: "updater",
                "Update {} is available (current {})",
                update.version,
                current_version
            );
            Ok(UpdateCheckResult::Available {
                current_version,
                version: update.version.clone(),
                date: update.date.and_then(|value| {
                    value
                        .format(&time::format_description::well_known::Rfc3339)
                        .ok()
                }),
                notes: update.body.clone(),
                checked_at,
            })
        }
        Ok(None) => Ok(UpdateCheckResult::UpToDate {
            current_version,
            checked_at,
        }),
        Err(error) => {
            log::warn!(target: "updater", "Update check failed: {error}");
            Err(format!("Could not check for updates: {error}"))
        }
    }
}

#[cfg(not(debug_assertions))]
async fn install_update_release(app: AppHandle, expected_version: String) -> Result<(), String> {
    use tauri_plugin_updater::UpdaterExt;

    let updater = app
        .updater()
        .map_err(|error| format!("Could not initialize the updater: {error}"))?;
    let update = updater
        .check()
        .await
        .map_err(|error| format!("Could not check for updates: {error}"))?
        .ok_or_else(|| "No update is available.".to_string())?;
    if update.version != expected_version {
        return Err(format!(
            "The available update changed from {expected_version} to {}. Check for updates again.",
            update.version
        ));
    }

    let _ = app.emit(
        UPDATE_PROGRESS_EVENT,
        UpdateProgress {
            phase: "downloading".to_string(),
            downloaded: 0,
            total: None,
        },
    );

    let downloaded = Arc::new(AtomicU64::new(0));
    let chunk_counter = Arc::clone(&downloaded);
    let chunk_app = app.clone();
    let finish_counter = Arc::clone(&downloaded);
    let finish_app = app.clone();
    let bytes = update
        .download(
            move |chunk_length, total| {
                let total_downloaded = chunk_counter
                    .fetch_add(chunk_length as u64, Ordering::Relaxed)
                    .saturating_add(chunk_length as u64);
                let _ = chunk_app.emit(
                    UPDATE_PROGRESS_EVENT,
                    UpdateProgress {
                        phase: "downloading".to_string(),
                        downloaded: total_downloaded,
                        total,
                    },
                );
            },
            move || {
                let total_downloaded = finish_counter.load(Ordering::Relaxed);
                let _ = finish_app.emit(
                    UPDATE_PROGRESS_EVENT,
                    UpdateProgress {
                        phase: "verifying".to_string(),
                        downloaded: total_downloaded,
                        total: Some(total_downloaded),
                    },
                );
            },
        )
        .await
        .map_err(|error| download_error_message(&error))?;

    let total_downloaded = downloaded.load(Ordering::Relaxed);

    // The Windows installer path exits this process after launching the
    // installer, so stop the Python sidecar (and its child tree) first.
    if let Some(manager) = app.try_state::<Arc<ServiceManager>>() {
        let manager = Arc::clone(manager.inner());
        let _ = tauri::async_runtime::spawn_blocking(move || manager.shutdown()).await;
    }

    let _ = app.emit(
        UPDATE_PROGRESS_EVENT,
        UpdateProgress {
            phase: "installing".to_string(),
            downloaded: total_downloaded,
            total: Some(total_downloaded),
        },
    );
    update
        .install(&bytes)
        .map_err(|error| format!("The update could not be installed: {error}"))?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    const TEST_PUBKEY: &str = "dW50cnVzdGVkIGNvbW1lbnQ6IG1pbmlzaWduIHB1YmxpYyBrZXk6IDFCNUUxMTNGNUYxNjQxNkQKUldSdFFSWmZQeEZlRzZUZUgzbmdBN2pwc29OY2RUYXF6eXdhY2FRRlZXSXFPcmdNY0RqNGg5cUwK";
    const OTHER_PUBKEY: &str = "dW50cnVzdGVkIGNvbW1lbnQ6IG1pbmlzaWduIHB1YmxpYyBrZXk6IEJBNzc1OTQ0NjA5RUVFNUYKUldSZjdwNWdSRmwzdXJ4TmtpUXFuU3owNTdyQjNzM3p5MGNzNUh1ZFhHaEtiVkozVmNCOWZMeUgK";
    const FIXTURE: &[u8] = include_bytes!("../tests/fixtures/updater/artifact.txt");
    const FIXTURE_SIG: &str = include_str!("../tests/fixtures/updater/artifact.txt.sig");

    #[test]
    fn fixture_signature_verifies_and_carries_the_signed_version() {
        verify_update_signature(FIXTURE, FIXTURE_SIG, TEST_PUBKEY)
            .expect("fixture signature must verify");
        assert_eq!(
            signed_version_from_signature(FIXTURE_SIG).as_deref(),
            Some("2.0.0-beta.1")
        );
    }

    #[test]
    fn tampered_artifact_is_rejected() {
        let mut tampered = FIXTURE.to_vec();
        tampered[0] ^= 0x01;

        let error = verify_update_signature(&tampered, FIXTURE_SIG, TEST_PUBKEY)
            .expect_err("tampered artifact must be rejected");

        assert!(error.contains("signature verification failed"), "{error}");
    }

    #[test]
    fn tampered_signature_is_rejected() {
        let decoded =
            decode_base64_text(FIXTURE_SIG).expect("fixture signature decodes as base64 text");
        let mut lines: Vec<String> = decoded.lines().map(str::to_string).collect();
        let signature_line = lines.get_mut(1).expect("signature line");
        let mut chars: Vec<char> = signature_line.chars().collect();
        let last = chars.len() - 1;
        chars[last] = if chars[last] == 'A' { 'B' } else { 'A' };
        *signature_line = chars.into_iter().collect();
        let mutated = format!("{}\n", lines.join("\n"));
        let tampered = base64::engine::general_purpose::STANDARD.encode(mutated.as_bytes());

        let error = verify_update_signature(FIXTURE, &tampered, TEST_PUBKEY)
            .expect_err("tampered signature must be rejected");

        assert!(
            error.contains("signature") || error.contains("verification"),
            "{error}"
        );
    }

    #[test]
    fn wrong_public_key_is_rejected() {
        let error = verify_update_signature(FIXTURE, FIXTURE_SIG, OTHER_PUBKEY)
            .expect_err("a different public key must not verify the fixture");

        assert!(error.contains("signature verification failed"), "{error}");
    }

    #[test]
    fn invalid_public_key_encoding_is_reported() {
        let error = verify_update_signature(FIXTURE, FIXTURE_SIG, "not base64!")
            .expect_err("invalid public key");

        assert!(error.contains("invalid public key"), "{error}");
    }

    #[test]
    fn launch_checks_are_throttled_to_once_per_24_hours() {
        let now = 1_800_000_000;
        assert!(launch_check_due(None, now));
        assert!(!launch_check_due(Some(now - 23 * 3600), now));
        assert!(launch_check_due(Some(now - 24 * 3600), now));
        // A clock moved backwards must not trigger repeated checks.
        assert!(!launch_check_due(Some(now + 3600), now));

        assert_eq!(next_check_unix(Some(now - 23 * 3600), now), now + 3600);
        assert_eq!(next_check_unix(None, now), now);
    }

    #[test]
    fn check_time_persists_across_manager_instances() {
        let temp = tempfile::tempdir().expect("temp dir");
        let manager = UpdateManager::new(temp.path());
        assert_eq!(manager.last_check_at(), None);

        manager.record_check(1_800_000_000);
        assert_eq!(manager.last_check_at(), Some(1_800_000_000));

        let reloaded = UpdateManager::new(temp.path());
        assert_eq!(reloaded.last_check_at(), Some(1_800_000_000));
        let saved =
            fs::read_to_string(temp.path().join(UPDATE_CHECK_FILE)).expect("state file exists");
        let parsed: serde_json::Value = serde_json::from_str(&saved).expect("state is JSON");
        assert_eq!(parsed["lastCheckAt"], 1_800_000_000);
    }

    #[test]
    fn missing_or_corrupt_check_state_is_ignored() {
        let temp = tempfile::tempdir().expect("temp dir");
        assert_eq!(UpdateManager::new(temp.path()).last_check_at(), None);

        fs::write(temp.path().join(UPDATE_CHECK_FILE), "not json").expect("write corrupt state");
        assert_eq!(UpdateManager::new(temp.path()).last_check_at(), None);
    }

    #[test]
    fn formats_unix_timestamps_as_rfc3339() {
        assert_eq!(format_unix_rfc3339(0), "1970-01-01T00:00:00Z");
        assert_eq!(format_unix_rfc3339(1_800_000_000), "2027-01-15T08:00:00Z");
    }

    #[test]
    fn check_results_serialize_with_camel_case_fields() {
        let available = serde_json::to_value(UpdateCheckResult::Available {
            current_version: "2.0.0-beta.1".to_string(),
            version: "2.0.0-rc.1".to_string(),
            date: Some("2027-03-04T00:00:00Z".to_string()),
            notes: Some("Release notes".to_string()),
            checked_at: "2027-03-03T12:00:00Z".to_string(),
        })
        .expect("available JSON");
        assert_eq!(available["status"], "available");
        assert_eq!(available["currentVersion"], "2.0.0-beta.1");
        assert_eq!(available["version"], "2.0.0-rc.1");
        assert_eq!(available["checkedAt"], "2027-03-03T12:00:00Z");
        assert_eq!(available["notes"], "Release notes");

        let up_to_date = serde_json::to_value(UpdateCheckResult::UpToDate {
            current_version: "2.0.0-beta.1".to_string(),
            checked_at: "2027-03-03T12:00:00Z".to_string(),
        })
        .expect("up-to-date JSON");
        assert_eq!(up_to_date["status"], "upToDate");

        let throttled = serde_json::to_value(UpdateCheckResult::Throttled {
            current_version: "2.0.0-beta.1".to_string(),
            next_check_at: "2027-03-04T12:00:00Z".to_string(),
        })
        .expect("throttled JSON");
        assert_eq!(throttled["status"], "throttled");
        assert_eq!(throttled["nextCheckAt"], "2027-03-04T12:00:00Z");

        let unavailable = serde_json::to_value(UpdateCheckResult::Unavailable {
            current_version: "2.0.0-beta.1".to_string(),
            message: "Updates are disabled in development builds.".to_string(),
        })
        .expect("unavailable JSON");
        assert_eq!(unavailable["status"], "unavailable");
        assert_eq!(unavailable["currentVersion"], "2.0.0-beta.1");
    }

    #[test]
    fn progress_payload_serializes_with_camel_case_fields() {
        let value = serde_json::to_value(UpdateProgress {
            phase: "downloading".to_string(),
            downloaded: 2048,
            total: Some(4096),
        })
        .expect("progress JSON");

        assert_eq!(value["phase"], "downloading");
        assert_eq!(value["downloaded"], 2048);
        assert_eq!(value["total"], 4096);
    }
}
