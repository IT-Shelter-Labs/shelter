use std::fs::{self, File};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::{Duration, Instant};

use anyhow::{bail, Context, Result};
use parking_lot::Mutex;
use reqwest::{blocking::Client, redirect::Policy, Url};
use semver::Version;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use tauri::{AppHandle, Emitter};

use crate::{core::Core, profile};

const REPO: &str = "IT-Shelter-Labs/shelter";
const CACHE: &str = ".shelter-updates";
const MAX_ASSET: u64 = 512 * 1024 * 1024;
const MAX_RELEASES: u64 = 4 * 1024 * 1024;
const FILE: &str = if cfg!(windows) {
    "update.exe"
} else {
    "update.tar.gz"
};

#[derive(Clone, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
struct Candidate {
    version: String,
    url: String,
    digest: String,
    size: u64,
}

#[derive(Deserialize)]
struct Release {
    tag_name: String,
    draft: bool,
    prerelease: bool,
    assets: Vec<Asset>,
}

#[derive(Deserialize)]
struct Asset {
    name: String,
    state: String,
    size: u64,
    digest: Option<String>,
    browser_download_url: String,
}

fn suffix() -> Option<&'static str> {
    match (std::env::consts::OS, std::env::consts::ARCH) {
        ("windows", "x86_64") => Some("windows-x64-setup.exe"),
        ("linux", "x86_64") => Some("linux-x86_64.tar.gz"),
        _ => None,
    }
}

fn candidate(releases: Vec<Release>, current: &Version, suffix: &str) -> Option<Candidate> {
    releases
        .into_iter()
        .filter_map(|release| {
            let next = Version::parse(release.tag_name.strip_prefix('v')?).ok()?;
            if release.draft
                || next.cmp_precedence(current).is_le()
                || !next.build.is_empty()
                || (current.pre.is_empty() && (release.prerelease || !next.pre.is_empty()))
            {
                return None;
            }
            let name = format!("Shelter-{next}-{suffix}");
            let url = format!("https://github.com/{REPO}/releases/download/v{next}/{name}");
            let asset = release.assets.into_iter().find(|asset| {
                asset.name == name
                    && asset.state == "uploaded"
                    && asset.browser_download_url == url
                    && (1..=MAX_ASSET).contains(&asset.size)
            })?;
            let digest = asset.digest?.strip_prefix("sha256:")?.to_owned();
            if digest.len() != 64 || !digest.bytes().all(|value| value.is_ascii_hexdigit()) {
                return None;
            }
            Some((
                next.clone(),
                Candidate {
                    version: next.to_string(),
                    url,
                    digest,
                    size: asset.size,
                },
            ))
        })
        .max_by(|(a, _), (b, _)| a.cmp_precedence(b))
        .map(|(_, asset)| asset)
}

fn client() -> Result<Client> {
    Ok(Client::builder()
        .timeout(Duration::from_secs(600))
        .connect_timeout(Duration::from_secs(12))
        .user_agent(concat!("Shelter/", env!("CARGO_PKG_VERSION")))
        .redirect(Policy::custom(|attempt| {
            let url = attempt.url();
            if attempt.previous().len() < 4
                && url.scheme() == "https"
                && url.port().is_none()
                && url.username().is_empty()
                && url.password().is_none()
                && matches!(
                    url.host_str(),
                    Some(
                        "github.com"
                            | "release-assets.githubusercontent.com"
                            | "objects.githubusercontent.com"
                    )
                )
            {
                attempt.follow()
            } else {
                attempt.error("unexpected GitHub download redirect")
            }
        }))
        .build()?)
}

fn find() -> Result<Option<Candidate>> {
    let current = Version::parse(env!("CARGO_PKG_VERSION"))?;
    let Some(suffix) = suffix() else {
        return Ok(None);
    };
    let endpoint = Url::parse(&format!(
        "https://api.github.com/repos/{REPO}/releases?per_page=30"
    ))?;
    let mut bytes = Vec::new();
    client()?
        .get(endpoint)
        .timeout(Duration::from_secs(20))
        .header("Accept", "application/vnd.github+json")
        .send()?
        .error_for_status()?
        .take(MAX_RELEASES + 1)
        .read_to_end(&mut bytes)?;
    if bytes.len() as u64 > MAX_RELEASES {
        bail!("Ответ GitHub слишком большой");
    }
    Ok(candidate(serde_json::from_slice(&bytes)?, &current, suffix))
}

fn verify(
    mut reader: impl Read,
    mut writer: impl Write,
    asset: &Candidate,
    mut progress: impl FnMut(u64),
) -> Result<()> {
    let mut actual = 0;
    let mut digest = Sha256::new();
    let mut buffer = [0; 65536];
    loop {
        let count = reader.read(&mut buffer)?;
        if count == 0 {
            break;
        }
        actual += count as u64;
        if actual > asset.size {
            bail!("Размер обновления отличается от указанного на GitHub");
        }
        digest.update(&buffer[..count]);
        writer.write_all(&buffer[..count])?;
        progress(actual);
    }
    if actual != asset.size
        || !format!("{:x}", digest.finalize()).eq_ignore_ascii_case(&asset.digest)
    {
        bail!("Контрольная сумма обновления не совпала");
    }
    Ok(())
}

#[derive(Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct Status {
    supported: bool,
    automatic: bool,
    phase: &'static str,
    version: Option<String>,
    downloaded: u64,
    total: u64,
    error: String,
}

impl Status {
    pub fn supported(&self) -> bool {
        self.supported
    }
}

struct Pending {
    asset: Candidate,
    directory: tempfile::TempDir,
}

pub struct Updates {
    root: PathBuf,
    status: Mutex<Status>,
    operation: Mutex<()>,
    pending: Mutex<Option<Pending>>,
    available: Mutex<Option<Candidate>>,
}

impl Updates {
    pub fn new(root: &Path) -> Self {
        let executable = std::env::current_exe().unwrap_or_default();
        let supported = suffix().is_some()
            && executable.parent().is_some_and(|directory| {
                if cfg!(windows) {
                    directory.join("core") == root && directory.join("uninstall.exe").is_file()
                } else {
                    directory == root
                        && directory.join("shelter").is_file()
                        && directory.join("tools/apply_linux_update.py").is_file()
                        && executable
                            .file_name()
                            .is_some_and(|name| name == "shelter-desktop")
                }
            });
        let last = fs::read_to_string(root.join(CACHE).join("last-result")).unwrap_or_default();
        let error = last.strip_prefix("error\n").unwrap_or_default().to_string();
        Self {
            root: root.into(),
            status: Mutex::new(Status {
                supported,
                automatic: profile::automatic(root) && supported,
                phase: if error.is_empty() { "idle" } else { "error" },
                version: None,
                downloaded: 0,
                total: 0,
                error,
            }),
            operation: Mutex::new(()),
            pending: Mutex::new(None),
            available: Mutex::new(None),
        }
    }

    pub fn status(&self) -> Status {
        self.status.lock().clone()
    }

    fn change(&self, app: &AppHandle, update: impl FnOnce(&mut Status)) {
        let state = {
            let mut status = self.status.lock();
            update(&mut status);
            status.clone()
        };
        let _ = app.emit("updates:status", state);
    }

    pub fn set_automatic(&self, app: &AppHandle, enabled: bool) -> Result<Status> {
        if !self.status().supported {
            bail!("Для этой сборки автообновления недоступны");
        }
        profile::set_automatic(&self.root, enabled)?;
        self.change(app, |status| status.automatic = enabled);
        Ok(self.status())
    }

    pub fn check(&self, app: &AppHandle, automatic: bool) -> Result<Status> {
        let Some(_guard) = self.operation.try_lock() else {
            return Ok(self.status());
        };
        let status = self.status();
        if !status.supported
            || status.phase == "installing"
            || (automatic
                && (!status.automatic
                    || fs::read_to_string(self.root.join(CACHE).join("last-result"))
                        .is_ok_and(|s| s.starts_with("error\n"))))
        {
            return Ok(status);
        }
        if !automatic {
            let _ = fs::remove_file(self.root.join(CACHE).join("last-result"));
        }
        if self.pending.lock().is_some() {
            return Ok(status);
        }
        *self.available.lock() = None;
        self.change(app, |status| {
            status.phase = "checking";
            status.error.clear();
        });
        match find() {
            Ok(asset) => {
                self.change(app, |status| {
                    status.phase = if asset.is_some() {
                        "available"
                    } else {
                        "current"
                    };
                    status.version = asset.as_ref().map(|asset| asset.version.clone());
                    status.downloaded = 0;
                    status.total = asset.as_ref().map_or(0, |asset| asset.size);
                });
                *self.available.lock() = asset;
            }
            Err(error) => self.failure(app, error),
        }
        if automatic && self.status().automatic && self.status().phase == "available" {
            self.download_locked(app);
        }
        Ok(self.status())
    }

    fn failure(&self, app: &AppHandle, error: anyhow::Error) {
        eprintln!("[updates] {error:#}");
        self.change(app, |status| {
            status.phase = "error";
            status.error = if error.is::<reqwest::Error>() {
                "Не удалось подключиться к GitHub. Проверьте сеть и повторите.".into()
            } else {
                error.to_string()
            };
        });
    }

    pub fn download(&self, app: &AppHandle) -> Status {
        if let Some(_guard) = self.operation.try_lock() {
            if self.pending.lock().is_none() && self.status().phase != "installing" {
                self.download_locked(app);
            }
        }
        self.status()
    }

    fn download_locked(&self, app: &AppHandle) {
        let Some(asset) = self.available.lock().clone() else {
            return;
        };
        self.change(app, |status| {
            status.phase = "downloading";
            status.downloaded = 0;
            status.error.clear();
        });
        let stage = || -> Result<Pending> {
            let cache = self.root.join(CACHE);
            fs::create_dir_all(&cache).context("Не удалось создать папку обновлений")?;
            let directory = tempfile::Builder::new()
                .prefix("stage-")
                .tempdir_in(cache)?;
            let mut file = File::create(directory.path().join(FILE))?;
            let response = client()?.get(&asset.url).send()?.error_for_status()?;
            if response
                .content_length()
                .is_some_and(|length| length != asset.size)
            {
                bail!("Размер обновления отличается от указанного на GitHub");
            }
            let mut last = Instant::now();
            verify(response, &mut file, &asset, |downloaded| {
                if last.elapsed() >= Duration::from_millis(200) {
                    last = Instant::now();
                    self.change(app, |status| status.downloaded = downloaded);
                }
            })?;
            file.sync_all()?;
            Ok(Pending {
                asset: asset.clone(),
                directory,
            })
        };
        match stage() {
            Ok(pending) => {
                *self.pending.lock() = Some(pending);
                self.change(app, |status| {
                    status.downloaded = asset.size;
                    status.phase = "ready";
                });
            }
            Err(error) => self.failure(app, error),
        }
    }

    pub fn install(&self, app: &AppHandle, core: &Core, automatic: bool) -> Result<bool> {
        let Some(_guard) = self.operation.try_lock() else {
            if automatic {
                return Ok(false);
            }
            bail!("Обновление ещё готовится");
        };
        if self.status().phase == "installing" {
            return Ok(true);
        }
        if automatic && !self.status().automatic {
            return Ok(false);
        }
        let mut pending = self.pending.lock();
        let Some(update) = pending.as_ref() else {
            return Ok(false);
        };
        let Some(_components) = crate::setup::reserve() else {
            if automatic {
                return Ok(false);
            }
            bail!("Дождитесь установки компонентов Shelter");
        };
        let path = update.directory.path();
        let python = if cfg!(target_os = "linux") {
            Some(
                core.python()
                    .context("Для обновления Linux нужна среда Python Shelter")?,
            )
        } else {
            None
        };
        let executable = std::env::current_exe()?;
        let runner = if cfg!(windows) {
            let runner = path.join("shelter-update-helper.exe");
            fs::copy(&executable, &runner).context("Не удалось подготовить запуск обновления")?;
            runner
        } else {
            executable.clone()
        };
        fs::write(path.join("plan.json"), serde_json::to_vec(&update.asset)?)?;
        let mut command = Command::new(runner);
        command
            .arg("--shelter-update-helper")
            .arg(std::process::id().to_string())
            .arg(path)
            .arg(&executable)
            .arg(if automatic { "leave-closed" } else { "restart" });
        if let Some(python) = python {
            command.arg(python);
        }
        command.spawn().context("Не удалось запустить обновление")?;
        let _ = pending.take().expect("update locked").directory.keep();
        self.change(app, |status| status.phase = "installing");
        drop(pending);
        core.shutdown();
        app.exit(0);
        Ok(true)
    }
}

pub fn helper() -> bool {
    let mut args = std::env::args_os().skip(1);
    if args.next().as_deref() != Some(std::ffi::OsStr::new("--shelter-update-helper")) {
        return false;
    }
    let result = (|| -> Result<()> {
        let pid: u32 = args
            .next()
            .context("missing parent")?
            .to_string_lossy()
            .parse()?;
        let stage = PathBuf::from(args.next().context("missing stage")?).canonicalize()?;
        let executable = PathBuf::from(args.next().context("missing executable")?);
        let restart = args.next().as_deref() == Some(std::ffi::OsStr::new("restart"));
        let install = executable.parent().context("missing install directory")?;
        let root = if cfg!(windows) {
            install.join("core")
        } else {
            install.to_path_buf()
        };
        let cache = root.join(CACHE).canonicalize()?;
        if stage.parent() != Some(cache.as_path())
            || !stage
                .file_name()
                .is_some_and(|name| name.to_string_lossy().starts_with("stage-"))
        {
            bail!("invalid update stage");
        }
        let payload = stage.join(FILE);
        wait_for_exit(pid)?;
        let update = (|| -> Result<String> {
            let asset: Candidate = serde_json::from_reader(File::open(stage.join("plan.json"))?)?;
            if !(1..=MAX_ASSET).contains(&asset.size) {
                bail!("Некорректный размер обновления");
            }
            verify(File::open(&payload)?, std::io::sink(), &asset, |_| {})?;
            run_installer(&payload, &root, install, &asset.version, args.next().map(PathBuf::from), restart)?;
            Ok(asset.version)
        })();
        let _ = fs::write(
            cache.join("last-result"),
            match &update {
                Ok(version) => format!("installed\n{version}"),
                Err(error) => format!("error\n{error:#}"),
            },
        );
        let _ = fs::remove_file(&payload);
        let _ = fs::remove_file(stage.join("plan.json"));
        if cfg!(windows) {
            let _ = fs::write(cache.join("last-stage"), stage.file_name().unwrap().to_string_lossy().as_bytes());
        } else {
            let _ = fs::remove_dir(&stage);
        }
        if restart {
            Command::new(&executable).current_dir(install).spawn().context("Не удалось снова открыть Shelter")?;
        }
        update.map(drop)
    })();
    if let Err(error) = result {
        eprintln!("[updates] {error:#}");
    }
    true
}

fn wait_for_exit(pid: u32) -> Result<()> {
    use sysinfo::{Pid, ProcessesToUpdate, System};
    let pid = Pid::from_u32(pid);
    let mut system = System::new();
    let deadline = Instant::now() + Duration::from_secs(45);
    loop {
        system.refresh_processes(ProcessesToUpdate::Some(&[pid]), true);
        if system.process(pid).is_none() {
            return Ok(());
        }
        if Instant::now() >= deadline {
            bail!("Shelter did not exit");
        }
        std::thread::sleep(Duration::from_millis(200));
    }
}

fn run_installer(
    payload: &Path,
    root: &Path,
    install: &Path,
    version: &str,
    python: Option<PathBuf>,
    restart: bool,
) -> Result<()> {
    #[cfg(windows)]
    let status = {
        use std::os::windows::process::CommandExt;
        let _ = (root, version, python);
        // NSIS requires an unquoted final /D argument and /UPDATE preserves the installed profile.
        Command::new(payload)
            .args(["/UPDATE", if restart { "/P" } else { "/S" }, "/NS"])
            .raw_arg(format!("/D={}", install.display()))
            .status()?
    };
    #[cfg(not(windows))]
    let status = {
        let _ = (install, restart);
        Command::new(python.context("missing Python environment")?)
            .arg(root.join("tools/apply_linux_update.py"))
            .arg(root)
            .arg(payload)
            .arg(version)
            .status()?
    };
    if !status.success() {
        bail!("Установщик завершился с ошибкой {status}");
    }
    Ok(())
}

pub fn clean_finished_stage(root: &Path) {
    let cache = root.join(CACHE);
    let marker = cache.join("last-stage");
    let Ok(name) = fs::read_to_string(&marker) else { return };
    if !name.starts_with("stage-") || !name.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'-' || c == b'_') {
        return;
    }
    let stage = cache.join(name);
    if fs::remove_file(stage.join("shelter-update-helper.exe")).is_ok() || !stage.exists() {
        let _ = fs::remove_dir(&stage);
        let _ = fs::remove_file(marker);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn release(version: &str, suffix: &str) -> Release {
        let name = format!("Shelter-{version}-{suffix}");
        Release {
            tag_name: format!("v{version}"),
            draft: false,
            prerelease: version.contains('-'),
            assets: vec![Asset {
                state: "uploaded".into(),
                size: 3,
                digest: Some(format!("sha256:{}", "a".repeat(64))),
                browser_download_url: format!(
                    "https://github.com/{REPO}/releases/download/v{version}/{name}"
                ),
                name,
            }],
        }
    }

    #[test]
    fn picks_newest_release_with_a_verified_platform_asset() {
        let windows = "windows-x64-setup.exe";
        let current = Version::parse("0.1.0-alpha.8").unwrap();
        assert_eq!(
            candidate(
                vec![
                    release("0.1.0-alpha.9", windows),
                    release("0.1.0-alpha.10", windows),
                    release("0.1.0-alpha.11", "android-test.apk")
                ],
                &current,
                windows
            )
            .unwrap()
            .version,
            "0.1.0-alpha.10"
        );
        let stable = Version::parse("0.1.0").unwrap();
        assert!(candidate(
            vec![release("0.2.0-alpha.1", windows), release("0.0.9", windows)],
            &stable,
            windows
        )
        .is_none());
        let mut invalid = release("0.1.1", windows);
        invalid.assets[0].browser_download_url = "https://example.org/update.exe".into();
        assert!(candidate(vec![invalid], &stable, windows).is_none());
        let mut draft = release("0.1.1", windows);
        draft.draft = true;
        assert!(candidate(vec![draft], &stable, windows).is_none());
    }

    #[test]
    fn verifies_length_and_hash_before_use() {
        let asset = Candidate {
            version: "0.1.1".into(),
            url: String::new(),
            digest: format!("{:x}", Sha256::digest(b"abc")),
            size: 3,
        };
        let mut result = Vec::new();
        verify(&b"abc"[..], &mut result, &asset, |_| {}).unwrap();
        assert_eq!(result, b"abc");
        for input in [b"ab".as_slice(), b"bad", b"abcd"] {
            assert!(verify(input, std::io::sink(), &asset, |_| {}).is_err());
        }
    }
}
