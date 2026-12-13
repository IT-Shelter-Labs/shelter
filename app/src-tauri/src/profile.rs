use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

pub const RESET_REQUEST: &str = ".reset-shelter-profile";
const POLICY: &str = "update-policy";

pub fn automatic(root: &Path) -> bool {
    fs::read_to_string(root.join(POLICY)).is_ok_and(|value| value.trim() == "on")
}

pub fn set_automatic(root: &Path, enabled: bool) -> std::io::Result<()> {
    fs::write(root.join(POLICY), if enabled { "on\n" } else { "off\n" })
}

pub fn apply_requested_reset(root: &Path) -> std::io::Result<Option<PathBuf>> {
    if !root.join(RESET_REQUEST).is_file() {
        return Ok(None);
    }
    let result = archive(root)?;
    fs::remove_file(root.join(RESET_REQUEST))?;
    Ok(result)
}

fn archive(root: &Path) -> std::io::Result<Option<PathBuf>> {
    let existing: Vec<&str> = ["data", "config.yaml"]
        .into_iter()
        .filter(|name| fs::symlink_metadata(root.join(name)).is_ok())
        .collect();
    if existing.is_empty() {
        return Ok(None);
    }
    let timestamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_millis();
    let backup = root.join(format!("profile-backup-{timestamp}"));
    let directory = &mut fs::DirBuilder::new();
    #[cfg(unix)]
    {
        use std::os::unix::fs::DirBuilderExt;
        directory.mode(0o700);
    }
    directory.create(&backup)?;
    let mut moved = Vec::new();
    for name in existing {
        if let Err(error) = fs::rename(root.join(name), backup.join(name)) {
            for item in moved.into_iter().rev() {
                fs::rename(backup.join(item), root.join(item))?;
            }
            fs::remove_dir(backup)?;
            return Err(error);
        }
        moved.push(name);
    }
    Ok(Some(backup))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reset_archives_the_entire_profile_without_touching_components_or_policy() {
        let directory = tempfile::tempdir().unwrap();
        let root = directory.path();
        for folder in ["data/personas", "models", "runtime"] {
            fs::create_dir_all(root.join(folder)).unwrap();
        }
        for name in [
            "data/settings.json",
            "data/settings.json.bak",
            "data/jarvis.db",
            "data/personas/custom.json",
            "config.yaml",
            "models/voice",
            "runtime/python",
        ] {
            fs::write(root.join(name), name).unwrap();
        }
        fs::write(root.join("config.public.yaml"), "new defaults").unwrap();
        set_automatic(root, true).unwrap();
        assert!(apply_requested_reset(root).unwrap().is_none());
        fs::write(root.join(RESET_REQUEST), "").unwrap();
        let backup = apply_requested_reset(root).unwrap().unwrap();
        assert!(backup.join("config.yaml").is_file());
        assert!(backup.join("data/personas/custom.json").is_file());
        assert!(backup.join("data/jarvis.db").is_file());
        assert!(backup.join("data/settings.json.bak").is_file());
        assert!(!root.join("config.yaml").exists());
        assert!(!root.join("data").exists());
        assert!(root.join("models/voice").is_file());
        assert!(root.join("runtime/python").is_file());
        assert!(root.join("config.public.yaml").is_file());
        assert!(automatic(root));
        assert!(apply_requested_reset(root).unwrap().is_none());
    }
}
