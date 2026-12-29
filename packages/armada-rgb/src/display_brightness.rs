//! Helpers for deriving RGB settings from display brightness.

use anyhow::{bail, Context, Result};
use std::env;
use std::fs;
use std::path::{Path, PathBuf};

const BACKLIGHT_ROOT: &str = "/sys/class/backlight";

/// The raw-range mapping steam-backlight-value applies to Steam's brightness
/// requests (`ARMADA_BACKLIGHT_GAMMA`, `_INPUT_MIN`, `_MIN`, `_MAX`).
#[derive(Clone, Copy, Debug, PartialEq)]
pub(crate) struct BacklightCurve {
    pub gamma: f64,
    pub input_min: f64,
    pub output_min: f64,
    pub output_max: f64,
}

impl BacklightCurve {
    pub const LINEAR: Self = Self {
        gamma: 1.0,
        input_min: 0.0,
        output_min: 0.0,
        output_max: 1.0,
    };

    fn from_env() -> Self {
        let read = |name: &str, default: f64| -> f64 {
            env::var(name)
                .ok()
                .and_then(|value| value.trim().parse::<f64>().ok())
                .unwrap_or(default)
        };
        let curve: Self = Self {
            gamma: read("ARMADA_BACKLIGHT_GAMMA", 1.0),
            input_min: read("ARMADA_BACKLIGHT_INPUT_MIN", 0.0),
            output_min: read("ARMADA_BACKLIGHT_MIN", 0.0),
            output_max: read("ARMADA_BACKLIGHT_MAX", 1.0),
        };
        // steam-backlight-value refuses the same values and leaves the panel unmapped.
        let valid: bool = curve.gamma.is_finite()
            && curve.gamma > 0.0
            && (0.0..1.0).contains(&curve.input_min)
            && curve.output_min >= 0.0
            && curve.output_max > 0.0
            && curve.output_max <= 1.0
            && curve.output_min <= curve.output_max;
        if valid {
            curve
        } else {
            Self::LINEAR
        }
    }
}

/// The brightness slider position, in percent, that produced `raw`.
///
/// Inverts steam-backlight-value, so a full slider reads 100 even when the
/// panel's top is below its raw maximum.
pub(crate) fn slider_percent(raw: u32, maximum: u32, curve: BacklightCurve) -> u8 {
    let max: f64 = f64::from(maximum);
    let minimum: f64 = (curve.output_min * max).ceil();
    let top: f64 = (curve.output_max * max).floor().max(minimum);
    let raw: f64 = f64::from(raw);
    let fraction: f64 = if raw >= top {
        1.0
    } else if curve.gamma == 1.0 && curve.input_min == 0.0 {
        raw / top
    } else if raw <= minimum {
        curve.input_min
    } else {
        let lower: f64 = curve.input_min.powf(1.0 / curve.gamma);
        let position: f64 = (raw - minimum) / (top - minimum);
        (lower + position * (1.0 - lower)).powf(curve.gamma)
    };
    (fraction * 100.0).round().clamp(0.0, 100.0) as u8
}

/// Read the selected display backlight as Steam's brightness slider position.
///
/// `ARMADA_PRIMARY_BACKLIGHT` selects the device on systems with multiple
/// backlights. `ARMADA_BACKLIGHT_ROOT` allows the sysfs root to be overridden
/// for development with a fixture; production defaults to `/sys/class/backlight`.
pub(crate) fn screen_brightness_percent() -> Result<u8> {
    let root: PathBuf = env::var_os("ARMADA_BACKLIGHT_ROOT")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(BACKLIGHT_ROOT));
    let backlight: PathBuf = select_backlight(&root)?;
    let brightness: u32 = read_value(&backlight.join("brightness"))?;
    let maximum: u32 = read_value(&backlight.join("max_brightness"))?;

    if maximum == 0 {
        bail!("backlight maximum brightness is zero");
    }

    Ok(slider_percent(
        brightness,
        maximum,
        BacklightCurve::from_env(),
    ))
}

/// Scale the configured RGB brightness ceiling by screen brightness.
pub(crate) fn linked_brightness(screen_percent: u8, max_brightness: u8) -> u8 {
    let screen_percent: u16 = u16::from(screen_percent.min(100));
    let max_brightness: u16 = u16::from(max_brightness.min(100));
    let scaled: u16 = (screen_percent * max_brightness + 50) / 100;
    scaled.clamp(1, 100) as u8
}

fn select_backlight(root: &Path) -> Result<PathBuf> {
    if let Ok(name) = env::var("ARMADA_PRIMARY_BACKLIGHT") {
        if !name.is_empty() {
            let path: PathBuf = root.join(&name);
            if path.is_dir() {
                return Ok(path);
            }
            bail!(
                "configured primary backlight '{}' was not found",
                path.display()
            );
        }
    }

    let mut devices: Vec<PathBuf> = fs::read_dir(root)
        .with_context(|| format!("list backlights in {}", root.display()))?
        .filter_map(|entry| entry.ok().map(|entry| entry.path()))
        .filter(|path| path.is_dir())
        .collect();
    devices.sort();

    match devices.len() {
        0 => bail!("no backlight devices found in {}", root.display()),
        1 => Ok(devices.remove(0)),
        _ => bail!(
            "multiple backlight devices found in {}; set ARMADA_PRIMARY_BACKLIGHT",
            root.display()
        ),
    }
}

fn read_value(path: &Path) -> Result<u32> {
    let value: String = fs::read_to_string(path)
        .with_context(|| format!("read backlight value from {}", path.display()))?;
    value
        .trim()
        .parse::<u32>()
        .with_context(|| format!("parse backlight value from {}", path.display()))
}

#[cfg(test)]
mod tests {
    use super::*;

    const PORTAL: BacklightCurve = BacklightCurve {
        gamma: 2.4,
        input_min: 0.01,
        output_min: 0.01,
        output_max: 0.84,
    };

    #[test]
    fn linear_panels_read_their_raw_fraction() {
        assert_eq!(slider_percent(50, 100, BacklightCurve::LINEAR), 50);
        assert_eq!(slider_percent(100, 100, BacklightCurve::LINEAR), 100);
        assert_eq!(slider_percent(0, 100, BacklightCurve::LINEAR), 0);
        assert_eq!(slider_percent(150, 100, BacklightCurve::LINEAR), 100);
    }

    #[test]
    fn mapped_panels_read_the_slider_steam_set() {
        // steam-backlight-value output for an Odin 3 Portal (max 4095) at each slider position.
        assert_eq!(slider_percent(3439, 4095, PORTAL), 100);
        assert_eq!(slider_percent(41, 4095, PORTAL), 1);
        assert_eq!(slider_percent(47, 4095, PORTAL), 1);
        for (slider, raw) in [(25u8, 1695u32), (50, 2442), (75, 2990)] {
            let read: i16 = i16::from(slider_percent(raw, 4095, PORTAL));
            assert!(
                (read - i16::from(slider)).abs() <= 1,
                "raw {raw}: read {read}, expected {slider}"
            );
        }
    }
}
