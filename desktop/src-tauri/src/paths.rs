//! Paths and child-process construction for the Python service.
//!
//! Development launches `.venv/Scripts/python.exe -m
//! service.wndownloader_service` from the repository root. Packaged builds run
//! the PyInstaller sidecar from Tauri's resource directory. The bearer token is
//! only ever placed in the child environment, never in argv.

use std::env;
use std::path::{Path, PathBuf};

pub const DATA_DIR_ENV: &str = "WNDOWNLOADER_DATA_DIR";
pub const LOG_DIR_ENV: &str = "WNDOWNLOADER_LOG_DIR";
pub const SERVICE_EXE_ENV: &str = "WNDOWNLOADER_SERVICE_EXE";
const APP_DIR_NAME: &str = "WNDownloader";

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct AppPaths {
    pub repository_root: PathBuf,
    pub data_dir: PathBuf,
    pub log_dir: PathBuf,
    pub development: bool,
}

impl AppPaths {
    pub fn resolve() -> Result<Self, String> {
        let repository_root = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .parent()
            .and_then(Path::parent)
            .ok_or_else(|| "could not resolve the repository root".to_string())?
            .to_path_buf();
        Self::resolve_with(&repository_root, &|key| env::var(key).ok())
    }

    fn resolve_with(
        repository_root: &Path,
        get: &dyn Fn(&str) -> Option<String>,
    ) -> Result<Self, String> {
        let local_app_data = get("LOCALAPPDATA")
            .filter(|value| !value.trim().is_empty())
            .map(PathBuf::from)
            .or_else(|| {
                env::var_os("USERPROFILE")
                    .map(|home| PathBuf::from(home).join("AppData").join("Local"))
            })
            .ok_or_else(|| "LOCALAPPDATA is not set".to_string())?;

        let data_dir = resolve_dir(
            get(DATA_DIR_ENV),
            local_app_data.join(APP_DIR_NAME),
            "data directory",
        )?;
        let log_dir = resolve_dir(get(LOG_DIR_ENV), data_dir.join("logs"), "log directory")?;
        Ok(Self {
            repository_root: repository_root.to_path_buf(),
            data_dir,
            log_dir,
            development: cfg!(debug_assertions),
        })
    }

    #[cfg(test)]
    pub fn test_paths(root: PathBuf) -> Self {
        Self {
            repository_root: root.clone(),
            data_dir: root.join("data"),
            log_dir: root.join("logs"),
            development: true,
        }
    }
}

fn resolve_dir(value: Option<String>, default: PathBuf, label: &str) -> Result<PathBuf, String> {
    let path = value
        .filter(|value| !value.trim().is_empty())
        .map(PathBuf::from)
        .unwrap_or(default);
    if path.is_absolute() {
        Ok(path)
    } else {
        Err(format!("{label} must be absolute: {}", path.display()))
    }
}

/// The sidecar location used by M10 packaging.
pub fn bundled_service_executable(resource_dir: &Path) -> PathBuf {
    let name = if cfg!(windows) {
        "wndownloader-service.exe"
    } else {
        "wndownloader-service"
    };
    resource_dir.join("service").join(name)
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ServiceLaunch {
    pub program: PathBuf,
    pub arguments: Vec<String>,
    pub working_directory: PathBuf,
    pub data_dir: PathBuf,
    pub log_dir: PathBuf,
    pub development: bool,
    pub virtualenv: bool,
}

impl ServiceLaunch {
    pub fn resolve(paths: &AppPaths, bundled: Option<&Path>) -> Result<Self, String> {
        Self::resolve_with(paths, bundled, &|key| env::var(key).ok())
    }

    fn resolve_with(
        paths: &AppPaths,
        bundled: Option<&Path>,
        get: &dyn Fn(&str) -> Option<String>,
    ) -> Result<Self, String> {
        if let Some(explicit) = get(SERVICE_EXE_ENV).filter(|value| !value.trim().is_empty()) {
            let executable = PathBuf::from(explicit);
            if !executable.is_file() {
                return Err(format!(
                    "{SERVICE_EXE_ENV} does not point at a file: {}",
                    executable.display()
                ));
            }
            return Ok(Self::packaged(executable, paths));
        }

        if let Some(executable) = bundled.filter(|path| path.is_file()) {
            return Ok(Self::packaged(executable.to_path_buf(), paths));
        }

        if paths.development {
            let python = paths.repository_root.join(if cfg!(windows) {
                ".venv/Scripts/python.exe"
            } else {
                ".venv/bin/python"
            });
            if !python.is_file() {
                return Err(format!(
                    "Python service environment not found at {}. Run `uv sync --extra dev` first.",
                    python.display()
                ));
            }
            return Ok(Self {
                program: python,
                arguments: vec!["-m".into(), "service.wndownloader_service".into()],
                working_directory: paths.repository_root.clone(),
                data_dir: paths.data_dir.clone(),
                log_dir: paths.log_dir.clone(),
                development: true,
                virtualenv: true,
            });
        }

        Err(format!(
            "The bundled Python service is missing. Build the sidecar or set {SERVICE_EXE_ENV}."
        ))
    }

    fn packaged(executable: PathBuf, paths: &AppPaths) -> Self {
        Self {
            program: executable,
            arguments: Vec::new(),
            working_directory: paths.data_dir.clone(),
            data_dir: paths.data_dir.clone(),
            log_dir: paths.log_dir.clone(),
            development: false,
            virtualenv: false,
        }
    }

    /// Environment for the child. The token appears here and nowhere else.
    pub fn environment(&self, token: &str) -> Vec<(String, String)> {
        let mut environment = vec![
            ("WNDOWNLOADER_API_TOKEN".into(), token.into()),
            (
                "WNDOWNLOADER_DATA_DIR".into(),
                self.data_dir.to_string_lossy().into_owned(),
            ),
            (
                "WNDOWNLOADER_LOG_DIR".into(),
                self.log_dir.to_string_lossy().into_owned(),
            ),
            ("WNDOWNLOADER_SERVICE_HOST".into(), "127.0.0.1".into()),
            ("WNDOWNLOADER_SERVICE_PORT".into(), "0".into()),
            ("PYTHONUNBUFFERED".into(), "1".into()),
        ];
        if self.development {
            // The Vite origin is only allowed in development; production uses
            // the tauri://localhost and http://tauri.localhost origins.
            environment.push(("WNDOWNLOADER_DEV".into(), "true".into()));
        }
        if self.virtualenv {
            let root = self.working_directory.to_string_lossy().into_owned();
            let python_path = match env::var("PYTHONPATH") {
                Ok(existing) if !existing.is_empty() => {
                    format!("{root}{}{existing}", std::path::MAIN_SEPARATOR)
                }
                _ => root,
            };
            environment.push(("PYTHONPATH".into(), python_path));
        }
        environment
    }

    /// Log-safe command line. It contains no token and no environment values.
    pub fn display_command(&self) -> String {
        if self.arguments.is_empty() {
            self.program.display().to_string()
        } else {
            format!("{} {}", self.program.display(), self.arguments.join(" "))
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use std::path::PathBuf;

    fn fake_dev_root() -> (tempfile::TempDir, PathBuf) {
        let temp = tempfile::tempdir().expect("temp dir");
        let root = temp.path().to_path_buf();
        let python = root.join(".venv").join("Scripts").join("python.exe");
        fs::create_dir_all(python.parent().expect("python parent")).expect("mkdir");
        fs::write(&python, b"fake").expect("write python");
        (temp, root)
    }

    #[test]
    fn development_launch_uses_the_virtualenv() {
        let (_temp, root) = fake_dev_root();
        let paths = AppPaths::test_paths(root.clone());

        let launch =
            ServiceLaunch::resolve_with(&paths, None, &|_| None).expect("development launch");

        assert_eq!(launch.program, root.join(".venv/Scripts/python.exe"));
        assert_eq!(
            launch.arguments,
            vec!["-m".to_string(), "service.wndownloader_service".to_string()]
        );
        assert_eq!(launch.working_directory, root);
        assert!(launch.development);
        assert!(launch.virtualenv);
    }

    #[test]
    fn packaged_launch_prefers_an_existing_bundled_executable() {
        let (_temp, root) = fake_dev_root();
        let paths = AppPaths::test_paths(root.clone());
        let bundled = root.join("resources").join("service").join("service.exe");
        fs::create_dir_all(bundled.parent().expect("bundled parent")).expect("mkdir");
        fs::write(&bundled, b"fake").expect("write service");

        let launch = ServiceLaunch::resolve_with(&paths, Some(&bundled), &|_| None)
            .expect("packaged launch");

        assert_eq!(launch.program, bundled);
        assert!(launch.arguments.is_empty());
        assert!(!launch.development);
        assert!(!launch.virtualenv);
    }

    #[test]
    fn explicit_service_executable_wins_over_development_python() {
        let (_temp, root) = fake_dev_root();
        let paths = AppPaths::test_paths(root.clone());
        let explicit = root.join("custom-service.exe");
        fs::write(&explicit, b"fake").expect("write explicit service");
        let explicit_value = explicit.to_string_lossy().into_owned();

        let launch = ServiceLaunch::resolve_with(&paths, None, &|key| {
            (key == SERVICE_EXE_ENV).then(|| explicit_value.clone())
        })
        .expect("explicit launch");

        assert_eq!(launch.program, explicit);
    }

    #[test]
    fn missing_development_python_is_a_clear_error() {
        let temp = tempfile::tempdir().expect("temp dir");
        let paths = AppPaths::test_paths(temp.path().to_path_buf());

        let error =
            ServiceLaunch::resolve_with(&paths, None, &|_| None).expect_err("missing python");

        assert!(error.contains("uv sync --extra dev"));
    }

    #[test]
    fn token_is_only_in_the_environment_and_dev_is_explicit() {
        let (_temp, root) = fake_dev_root();
        let paths = AppPaths::test_paths(root);
        let launch = ServiceLaunch::resolve_with(&paths, None, &|_| None).expect("launch");
        let token = "a".repeat(64);

        let environment: std::collections::HashMap<_, _> =
            launch.environment(&token).into_iter().collect();

        assert_eq!(environment.get("WNDOWNLOADER_API_TOKEN"), Some(&token));
        assert_eq!(
            environment.get("WNDOWNLOADER_DEV").map(String::as_str),
            Some("true")
        );
        assert!(!launch.display_command().contains(&token));
    }
}
