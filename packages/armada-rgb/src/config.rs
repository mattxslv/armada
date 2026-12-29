use crate::LightingConfig;
use anyhow::{Context, Result};
use std::fs::{self, File};
use std::io::Write;
use std::path::{Path, PathBuf};

pub(crate) fn load(path: &Path) -> Result<LightingConfig> {
    let input: String = match fs::read_to_string(path) {
        Ok(input) => input,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
            return Ok(LightingConfig::default())
        }
        Err(error) => return Err(error).context("read RGB config"),
    };

    // An unreadable file (truncated, or written by a newer build before a rollback) must not
    // wedge every command; the next save replaces it.
    match parse(&input) {
        Ok(config) => Ok(config),
        Err(error) => {
            eprintln!(
                "armada-rgb: ignoring unreadable config {}: {error:#}",
                path.display()
            );
            Ok(LightingConfig::default())
        }
    }
}

fn parse(input: &str) -> Result<LightingConfig> {
    let config: LightingConfig = serde_json::from_str(input).context("parse RGB config")?;
    config.validate()
}

pub(crate) fn save(path: &Path, config: &LightingConfig) -> Result<()> {
    let directory: &Path = path.parent().context("config path has no parent")?;
    let temporary: PathBuf = path.with_extension("tmp");
    let mut contents: Vec<u8> = serde_json::to_vec_pretty(config)?;
    contents.push(b'\n');

    fs::create_dir_all(directory).context("create config directory")?;
    let mut file: File = File::create(&temporary).context("create temporary RGB config")?;
    file.write_all(&contents)
        .context("write temporary RGB config")?;
    file.sync_all().context("flush temporary RGB config")?;
    fs::rename(&temporary, path).context("replace RGB config")?;
    File::open(directory)
        .and_then(|dir| dir.sync_all())
        .context("flush RGB config directory")
}

#[cfg(test)]
mod tests {
    use super::*;

    fn scratch(name: &str) -> PathBuf {
        let dir: PathBuf =
            std::env::temp_dir().join(format!("armada-rgb-config-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir.join("rgb.json")
    }

    #[test]
    fn unreadable_config_falls_back_to_defaults() {
        for (name, contents) in [
            ("empty", ""),
            ("truncated", "{\"version\":1,\"enab"),
            ("future", "{\"version\":1,\"enabled\":true,\"brightness\":10,\"color\":\"FFFFFF\",\"futureField\":1}"),
        ] {
            let path: PathBuf = scratch(name);
            fs::write(&path, contents).unwrap();
            assert_eq!(load(&path).unwrap(), LightingConfig::default(), "{name}");
        }
    }

    #[test]
    fn save_replaces_an_unreadable_config() {
        let path: PathBuf = scratch("replace");
        fs::write(&path, "garbage").unwrap();
        let config: LightingConfig = LightingConfig {
            enabled: true,
            ..LightingConfig::default()
        };
        save(&path, &config).unwrap();
        assert_eq!(load(&path).unwrap(), config);
        assert!(!path.with_extension("tmp").exists());
    }
}
