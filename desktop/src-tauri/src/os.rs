//! Native open/reveal commands for local files and folders.
//!
//! Every path crosses the Tauri boundary as a string from the local UI, so it
//! is validated as an absolute, existing path before Explorer sees it. The
//! path is passed as a single process argument, never through a shell.

use std::path::{Path, PathBuf};
use std::process::Command;

fn existing_path(raw: &str) -> Result<PathBuf, String> {
    if raw.trim().is_empty() {
        return Err("path must not be empty".to_string());
    }
    let path = PathBuf::from(raw);
    if !path.is_absolute() {
        return Err(format!("path must be absolute: {}", path.display()));
    }
    // Keep the original spelling instead of `canonicalize`: Windows returns a
    // verbatim `\\?\` path, which Explorer does not accept as a CLI argument.
    path.metadata()
        .map_err(|error| format!("path does not exist or is not accessible: {error}"))?;
    Ok(path)
}

#[tauri::command]
pub fn open_path(path: String) -> Result<(), String> {
    let path = existing_path(&path)?;
    open(&path).map_err(|error| format!("could not open {}: {error}", path.display()))
}

#[tauri::command]
pub fn reveal_path(path: String) -> Result<(), String> {
    let path = existing_path(&path)?;
    reveal(&path).map_err(|error| format!("could not reveal {}: {error}", path.display()))
}

#[cfg(windows)]
fn open(path: &Path) -> std::io::Result<()> {
    Command::new("explorer.exe").arg(path).spawn().map(|_| ())
}

#[cfg(windows)]
fn reveal(path: &Path) -> std::io::Result<()> {
    if path.is_dir() {
        return open(path);
    }
    Command::new("explorer.exe")
        .arg(format!("/select,{}", path.display()))
        .spawn()
        .map(|_| ())
}

#[cfg(not(windows))]
fn open(path: &Path) -> std::io::Result<()> {
    Command::new("xdg-open").arg(path).spawn().map(|_| ())
}

#[cfg(not(windows))]
fn reveal(path: &Path) -> std::io::Result<()> {
    let target = if path.is_dir() {
        path
    } else {
        path.parent().unwrap_or(path)
    };
    open(target)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    #[test]
    fn rejects_relative_paths() {
        let error = existing_path("relative/file.epub").expect_err("relative path");
        assert!(error.contains("absolute"));
    }

    #[test]
    fn rejects_missing_paths() {
        let temp = tempfile::tempdir().expect("temp dir");
        let missing = temp.path().join("missing.epub");
        let error = existing_path(&missing.to_string_lossy()).expect_err("missing path");
        assert!(error.contains("does not exist"));
    }

    #[test]
    fn accepts_existing_files() {
        let temp = tempfile::tempdir().expect("temp dir");
        let file = temp.path().join("novel.epub");
        fs::write(&file, b"epub").expect("write file");

        let resolved = existing_path(&file.to_string_lossy()).expect("existing file");

        assert_eq!(resolved, file);
        assert!(resolved.is_absolute());
    }

    #[test]
    fn default_capability_stays_minimal() {
        let capability: serde_json::Value =
            serde_json::from_str(include_str!("../capabilities/default.json"))
                .expect("capability JSON");

        assert_eq!(capability["windows"], serde_json::json!(["main"]));
        assert_eq!(
            capability["permissions"],
            serde_json::json!(["core:default"])
        );
    }
}
