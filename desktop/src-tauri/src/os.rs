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

fn is_epub_file(path: &Path) -> bool {
    path.extension()
        .and_then(|extension| extension.to_str())
        .is_some_and(|extension| extension.eq_ignore_ascii_case("epub"))
}

fn validate_save_source(raw: &str) -> Result<PathBuf, String> {
    let path = existing_path(raw)?;
    if !path.is_file() {
        return Err(format!("source is not a file: {}", path.display()));
    }
    if !is_epub_file(&path) {
        return Err(format!(
            "source must use the .epub extension: {}",
            path.display()
        ));
    }
    Ok(path)
}

fn same_path(left: &Path, right: &Path) -> bool {
    if let (Ok(left), Ok(right)) = (left.canonicalize(), right.canonicalize()) {
        return left == right;
    }
    fn normalized(path: &Path) -> String {
        let text = path.to_string_lossy().replace('\\', "/");
        let trimmed = text.trim_end_matches('/').to_string();
        if cfg!(windows) {
            trimmed.to_lowercase()
        } else {
            trimmed
        }
    }
    normalized(left) == normalized(right)
}

fn validate_save_destination(destination: &Path, source: &Path) -> Result<PathBuf, String> {
    if destination.as_os_str().is_empty() {
        return Err("destination path must not be empty".to_string());
    }
    if !destination.is_absolute() {
        return Err(format!(
            "destination path must be absolute: {}",
            destination.display()
        ));
    }
    if destination.file_name().is_none() {
        return Err("destination must name a file".to_string());
    }
    if destination.is_dir() {
        return Err(format!(
            "destination is a folder: {}",
            destination.display()
        ));
    }
    if !is_epub_file(destination) {
        return Err(format!(
            "destination must use the .epub extension: {}",
            destination.display()
        ));
    }
    let parent = destination
        .parent()
        .ok_or_else(|| "destination has no parent folder".to_string())?;
    if !parent.is_dir() {
        return Err(format!(
            "destination folder does not exist: {}",
            parent.display()
        ));
    }
    if same_path(source, destination) {
        return Err("destination must differ from the current EPUB".to_string());
    }
    Ok(destination.to_path_buf())
}

fn suggested_file_name(suggested: Option<&str>, source: &Path) -> String {
    let fallback = source
        .file_name()
        .and_then(|name| name.to_str())
        .filter(|name| !name.trim().is_empty())
        .unwrap_or("novel.epub");
    let raw = suggested
        .map(str::trim)
        .filter(|name| !name.is_empty())
        .unwrap_or(fallback);
    let base = raw.rsplit(['\\', '/']).next().unwrap_or(raw);
    let cleaned: String = base
        .chars()
        .map(|character| match character {
            '<' | '>' | ':' | '"' | '/' | '\\' | '|' | '?' | '*' => '_',
            character if character.is_control() => '_',
            character => character,
        })
        .collect();
    let mut name = cleaned.trim().trim_end_matches(['.', ' ']).to_string();
    if name.is_empty() {
        name = fallback.to_string();
    }
    if !name.to_ascii_lowercase().ends_with(".epub") {
        name.push_str(".epub");
    }
    name
}

#[cfg(windows)]
fn replace_file(source: &Path, destination: &Path) -> std::io::Result<()> {
    use std::os::windows::ffi::OsStrExt;

    use windows_sys::Win32::Storage::FileSystem::{
        MOVEFILE_REPLACE_EXISTING, MOVEFILE_WRITE_THROUGH, MoveFileExW,
    };

    let source_wide: Vec<u16> = source
        .as_os_str()
        .encode_wide()
        .chain(std::iter::once(0))
        .collect();
    let destination_wide: Vec<u16> = destination
        .as_os_str()
        .encode_wide()
        .chain(std::iter::once(0))
        .collect();
    // MoveFileExW replaces an existing destination in one step, so a failed
    // copy never truncates or removes the file the user already had.
    let result = unsafe {
        MoveFileExW(
            source_wide.as_ptr(),
            destination_wide.as_ptr(),
            MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH,
        )
    };
    if result == 0 {
        Err(std::io::Error::last_os_error())
    } else {
        Ok(())
    }
}

#[cfg(not(windows))]
fn replace_file(source: &Path, destination: &Path) -> std::io::Result<()> {
    std::fs::rename(source, destination)
}

fn atomic_copy(source: &Path, destination: &Path) -> Result<(), String> {
    let parent = destination
        .parent()
        .ok_or_else(|| "destination has no parent folder".to_string())?;
    let name = destination
        .file_name()
        .and_then(|name| name.to_str())
        .ok_or_else(|| "destination file name is not valid Unicode".to_string())?;
    let nonce = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|duration| duration.as_nanos())
        .unwrap_or(0);
    let temporary = parent.join(format!(
        ".{name}.{}.{nonce}.tmp",
        std::process::id()
    ));
    if let Err(error) = std::fs::copy(source, &temporary) {
        let _ = std::fs::remove_file(&temporary);
        return Err(format!("could not copy the EPUB: {error}"));
    }
    if let Err(error) = replace_file(&temporary, destination) {
        let _ = std::fs::remove_file(&temporary);
        return Err(format!(
            "could not replace {}: {error}",
            destination.display()
        ));
    }
    Ok(())
}

#[cfg(windows)]
fn choose_save_destination(suggested: &str) -> Result<Option<PathBuf>, String> {
    use windows_sys::Win32::Foundation::{RPC_E_CHANGED_MODE, S_FALSE, S_OK};
    use windows_sys::Win32::System::Com::{
        COINIT_APARTMENTTHREADED, COINIT_DISABLE_OLE1DDE, CoInitializeEx, CoUninitialize,
    };
    use windows_sys::Win32::UI::Controls::Dialogs::{
        CommDlgExtendedError, GetSaveFileNameW, OFN_EXPLORER, OFN_NOCHANGEDIR, OFN_OVERWRITEPROMPT,
        OFN_PATHMUSTEXIST, OPENFILENAMEW,
    };
    use windows_sys::Win32::UI::WindowsAndMessaging::GetForegroundWindow;

    let mut buffer: Vec<u16> = vec![0; 4096];
    let default_name: Vec<u16> = suggested
        .encode_utf16()
        .chain(std::iter::once(0))
        .collect();
    if default_name.len() > buffer.len() {
        return Err("the suggested EPUB filename is too long".to_string());
    }
    buffer[..default_name.len()].copy_from_slice(&default_name);

    let filter: Vec<u16> = "EPUB files\0*.epub\0All files\0*.*\0\0"
        .encode_utf16()
        .collect();
    let title: Vec<u16> = "Save EPUB copy\0".encode_utf16().collect();
    let extension: Vec<u16> = "epub\0".encode_utf16().collect();

    let com_result = unsafe {
        CoInitializeEx(
            std::ptr::null(),
            (COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE) as u32,
        )
    };
    if com_result < 0 && com_result != RPC_E_CHANGED_MODE {
        return Err(format!(
            "could not initialize the save dialog: 0x{:08X}",
            com_result as u32
        ));
    }
    let uninitialize = com_result == S_OK || com_result == S_FALSE;

    let mut dialog: OPENFILENAMEW = unsafe { std::mem::zeroed() };
    dialog.lStructSize = std::mem::size_of::<OPENFILENAMEW>() as u32;
    dialog.hwndOwner = unsafe { GetForegroundWindow() };
    dialog.lpstrFilter = filter.as_ptr();
    dialog.nFilterIndex = 1;
    dialog.lpstrFile = buffer.as_mut_ptr();
    dialog.nMaxFile = buffer.len() as u32;
    dialog.lpstrTitle = title.as_ptr();
    dialog.Flags = OFN_EXPLORER | OFN_OVERWRITEPROMPT | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR;
    dialog.lpstrDefExt = extension.as_ptr();

    let accepted = unsafe { GetSaveFileNameW(&mut dialog) };
    let extended_error = if accepted == 0 {
        unsafe { CommDlgExtendedError() }
    } else {
        0
    };
    if uninitialize {
        unsafe { CoUninitialize() };
    }

    if accepted == 0 {
        if extended_error == 0 {
            return Ok(None);
        }
        return Err(format!(
            "the save dialog failed (error 0x{extended_error:X})"
        ));
    }
    let end = buffer
        .iter()
        .position(|unit| *unit == 0)
        .unwrap_or(buffer.len());
    Ok(Some(PathBuf::from(String::from_utf16_lossy(&buffer[..end]))))
}

#[cfg(not(windows))]
fn choose_save_destination(_suggested: &str) -> Result<Option<PathBuf>, String> {
    Err("the native save dialog is only available on Windows".to_string())
}

/// Copy the current EPUB to a location picked in the native Save dialog.
///
/// Returns the chosen absolute path, or `None` when the user cancels. The
/// source and destination are both validated as absolute `.epub` file paths,
/// and the copy is staged beside the destination before replacing it.
#[tauri::command]
pub fn save_epub_copy(
    source: String,
    suggested: Option<String>,
) -> Result<Option<String>, String> {
    let source_path = validate_save_source(&source)?;
    let suggested_name = suggested_file_name(suggested.as_deref(), &source_path);
    let Some(chosen) = choose_save_destination(&suggested_name)? else {
        return Ok(None);
    };
    let destination = validate_save_destination(&chosen, &source_path)?;
    atomic_copy(&source_path, &destination)?;
    Ok(Some(destination.to_string_lossy().into_owned()))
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
    fn rejects_non_epub_and_missing_save_sources() {
        let temp = tempfile::tempdir().expect("temp dir");
        let text = temp.path().join("novel.txt");
        fs::write(&text, b"not an epub").expect("write text");
        let wrong_extension =
            validate_save_source(&text.to_string_lossy()).expect_err("non-epub source");
        assert!(wrong_extension.contains(".epub"));

        let folder = temp.path().join("folder.epub");
        fs::create_dir(&folder).expect("create folder");
        let directory_source =
            validate_save_source(&folder.to_string_lossy()).expect_err("directory source");
        assert!(directory_source.contains("not a file"));

        let missing = temp.path().join("missing.epub");
        assert!(validate_save_source(&missing.to_string_lossy()).is_err());
    }

    #[test]
    fn validates_save_destination_rules() {
        let temp = tempfile::tempdir().expect("temp dir");
        let source = temp.path().join("current.epub");
        fs::write(&source, b"epub").expect("write source");

        let relative = Path::new("copy.epub");
        assert!(
            validate_save_destination(relative, &source)
                .expect_err("relative destination")
                .contains("absolute")
        );

        let wrong_extension = temp.path().join("copy.txt");
        assert!(
            validate_save_destination(&wrong_extension, &source)
                .expect_err("wrong extension")
                .contains(".epub")
        );

        let missing_parent = temp.path().join("missing").join("copy.epub");
        assert!(
            validate_save_destination(&missing_parent, &source)
                .expect_err("missing parent")
                .contains("does not exist")
        );

        let same = temp.path().join("CURRENT.EPUB");
        if same.exists() || cfg!(windows) {
            assert!(
                validate_save_destination(&same, &source)
                    .expect_err("same file")
                    .contains("must differ")
            );
        }

        let folder = temp.path().join("folder.epub");
        fs::create_dir(&folder).expect("create folder");
        assert!(
            validate_save_destination(&folder, &source)
                .expect_err("folder destination")
                .contains("folder")
        );

        let valid = temp.path().join("copy.epub");
        assert_eq!(
            validate_save_destination(&valid, &source).expect("valid destination"),
            valid
        );
    }

    #[test]
    fn sanitizes_suggested_save_names() {
        let source = Path::new(r"C:\Library\novels\1\Book.epub");
        assert_eq!(
            suggested_file_name(Some(r"..\folder\Bad:Name?.epub"), source),
            "Bad_Name_.epub"
        );
        assert_eq!(
            suggested_file_name(Some("My Book"), source),
            "My Book.epub"
        );
        assert_eq!(suggested_file_name(Some("   "), source), "Book.epub");
        assert_eq!(suggested_file_name(None, source), "Book.epub");
    }

    #[test]
    fn atomic_copy_replaces_without_leaving_temporary_files() {
        let temp = tempfile::tempdir().expect("temp dir");
        let source = temp.path().join("current.epub");
        let destination = temp.path().join("copy.epub");
        fs::write(&source, b"new-epub-body").expect("write source");
        fs::write(&destination, b"old-copy").expect("write destination");

        atomic_copy(&source, &destination).expect("replace existing copy");

        assert_eq!(fs::read(&destination).expect("read copy"), b"new-epub-body");
        assert_eq!(fs::read(&source).expect("read source"), b"new-epub-body");
        let leftovers: Vec<_> = fs::read_dir(temp.path())
            .expect("list temp dir")
            .filter_map(Result::ok)
            .map(|entry| entry.file_name().to_string_lossy().into_owned())
            .filter(|name| name.ends_with(".tmp"))
            .collect();
        assert!(leftovers.is_empty(), "leftover files: {leftovers:?}");

        let second = temp.path().join("second.epub");
        atomic_copy(&source, &second).expect("copy new file");
        assert_eq!(fs::read(&second).expect("read second copy"), b"new-epub-body");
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
