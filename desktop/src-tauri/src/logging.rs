//! A small size-rotated log shared by the desktop shell and captured service
//! output. The service keeps its own structured `service.log`; the shell uses
//! `desktop.log` so the two writers never rotate the same file.

use std::fs::{self, File, OpenOptions};
use std::io::{self, Seek, Write};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};

use log::{Level, LevelFilter, Log, Metadata, Record};
use time::OffsetDateTime;
use time::format_description::well_known::Rfc3339;

const DEFAULT_MAX_BYTES: u64 = 5 * 1024 * 1024;
const DEFAULT_BACKUPS: usize = 3;

/// Route `log` crate records from Tauri and its plugins into `desktop.log`.
///
/// The service writes `service.log`; this bridge keeps shell, window, and
/// updater messages in the same rotating directory without a second writer on
/// the service file.
struct DesktopLogger {
    sink: Arc<ServiceLog>,
}

impl Log for DesktopLogger {
    fn enabled(&self, metadata: &Metadata<'_>) -> bool {
        metadata.level() <= Level::Info
    }

    fn log(&self, record: &Record<'_>) {
        if !self.enabled(record.metadata()) {
            return;
        }
        self.sink.write_line(
            record.level().as_str(),
            &format!("{}: {}", record.target(), record.args()),
        );
    }

    fn flush(&self) {}
}

/// Install the process-wide logger once. Later calls are ignored.
pub fn init(sink: Arc<ServiceLog>) {
    let logger = DesktopLogger { sink };
    if log::set_boxed_logger(Box::new(logger)).is_ok() {
        log::set_max_level(LevelFilter::Info);
    }
}

struct LogState {
    file: File,
    size: u64,
}

pub struct ServiceLog {
    path: PathBuf,
    max_bytes: u64,
    backups: usize,
    state: Mutex<LogState>,
}

impl ServiceLog {
    pub fn new(log_dir: &Path) -> io::Result<Self> {
        Self::with_limit(log_dir, DEFAULT_MAX_BYTES, DEFAULT_BACKUPS)
    }

    fn with_limit(log_dir: &Path, max_bytes: u64, backups: usize) -> io::Result<Self> {
        fs::create_dir_all(log_dir)?;
        let path = log_dir.join("desktop.log");
        let file = OpenOptions::new().create(true).append(true).open(&path)?;
        let size = file.metadata()?.len();
        Ok(Self {
            path,
            max_bytes: max_bytes.max(1),
            backups,
            state: Mutex::new(LogState { file, size }),
        })
    }

    pub fn path(&self) -> &Path {
        &self.path
    }

    pub fn write_line(&self, scope: &str, message: &str) {
        let timestamp = OffsetDateTime::now_utc()
            .format(&Rfc3339)
            .unwrap_or_else(|_| "1970-01-01T00:00:00Z".to_string());
        let message = message.replace(['\r', '\n'], " ");
        let line = format!("{timestamp} {scope:<12} {message}\n");

        let mut state = match self.state.lock() {
            Ok(state) => state,
            Err(poisoned) => poisoned.into_inner(),
        };
        if state.size > 0 && state.size.saturating_add(line.len() as u64) > self.max_bytes {
            if let Err(error) = self.rotate(&mut state) {
                eprintln!("desktop log rotation failed: {error}");
            }
        }
        match state.file.write_all(line.as_bytes()) {
            Ok(()) => state.size = state.size.saturating_add(line.len() as u64),
            Err(error) => eprintln!("desktop log write failed: {error}"),
        }
    }

    fn rotate(&self, state: &mut LogState) -> io::Result<()> {
        if self.backups == 0 {
            state.file.set_len(0)?;
            state.file.seek(io::SeekFrom::Start(0))?;
            state.size = 0;
            return Ok(());
        }
        for index in (1..self.backups).rev() {
            let from = backup_path(&self.path, index);
            let to = backup_path(&self.path, index + 1);
            if from.is_file() {
                let _ = fs::remove_file(&to);
                fs::rename(from, to)?;
            }
        }
        let first = backup_path(&self.path, 1);
        let _ = fs::remove_file(&first);
        fs::rename(&self.path, &first)?;
        let file = OpenOptions::new()
            .create(true)
            .append(true)
            .open(&self.path)?;
        state.file = file;
        state.size = 0;
        Ok(())
    }
}

fn backup_path(path: &Path, index: usize) -> PathBuf {
    PathBuf::from(format!("{}.{}", path.display(), index))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn writes_rotates_and_keeps_the_newest_line() {
        let temp = tempfile::tempdir().expect("temp dir");
        let log = ServiceLog::with_limit(temp.path(), 180, 2).expect("log");
        for index in 0..12 {
            log.write_line("app", &format!("event-{index:02}"));
        }

        let current = fs::read_to_string(temp.path().join("desktop.log")).expect("current log");
        assert!(current.contains("event-11"));
        assert!(temp.path().join("desktop.log.1").is_file());
        assert!(!temp.path().join("desktop.log.3").exists());
        assert!(
            fs::metadata(temp.path().join("desktop.log"))
                .expect("metadata")
                .len()
                < 180
        );
    }

    #[test]
    fn multiline_messages_stay_on_one_log_line() {
        let temp = tempfile::tempdir().expect("temp dir");
        let log = ServiceLog::with_limit(temp.path(), 4096, 1).expect("log");

        log.write_line("service", "first\nsecond\r\nthird");

        let current = fs::read_to_string(temp.path().join("desktop.log")).expect("current log");
        assert_eq!(current.lines().count(), 1);
        assert!(current.contains("first second  third"));
    }

    #[test]
    fn log_crate_records_reach_the_desktop_log() {
        let temp = tempfile::tempdir().expect("temp dir");
        let sink = Arc::new(ServiceLog::with_limit(temp.path(), 4096, 1).expect("log"));
        let logger = DesktopLogger {
            sink: Arc::clone(&sink),
        };

        let metadata = Metadata::builder()
            .level(Level::Info)
            .target("wndownloader")
            .build();
        logger.log(
            &Record::builder()
                .metadata(metadata)
                .args(format_args!("shell ready"))
                .build(),
        );

        let debug = Metadata::builder()
            .level(Level::Debug)
            .target("wndownloader")
            .build();
        logger.log(
            &Record::builder()
                .metadata(debug)
                .args(format_args!("noisy detail"))
                .build(),
        );

        let current = fs::read_to_string(temp.path().join("desktop.log")).expect("current log");
        assert!(current.contains("INFO"));
        assert!(current.contains("wndownloader: shell ready"));
        assert!(!current.contains("noisy detail"));
    }
}
