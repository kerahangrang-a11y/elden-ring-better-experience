use std::{
    fmt,
    fs::OpenOptions,
    io::Write,
    path::{Path, PathBuf},
    sync::OnceLock,
};

pub const LOG_NAME: &str = "BetterExperience.BossReinforcements.log";

static DLL_DIR: OnceLock<PathBuf> = OnceLock::new();

pub fn init(dir: &Path) {
    let _ = DLL_DIR.set(dir.to_path_buf());
    let _ = std::fs::write(dir.join(LOG_NAME), "");
}

pub fn line(enabled: bool, args: fmt::Arguments<'_>) {
    if !enabled {
        return;
    }
    let Some(dir) = DLL_DIR.get() else {
        return;
    };
    if let Ok(mut file) = OpenOptions::new()
        .create(true)
        .append(true)
        .open(dir.join(LOG_NAME))
    {
        let _ = writeln!(file, "{args}");
    }
}

pub fn dir() -> Option<&'static Path> {
    DLL_DIR.get().map(PathBuf::as_path)
}
