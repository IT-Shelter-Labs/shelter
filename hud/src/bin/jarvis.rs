//! jarvis.exe — запуск Джарвиса одним кликом.
//!
//! Значок в трее с меню: пауза, перезапуск, настройки, журнал, автозапуск
//! вместе с Windows, ярлыки. Ассистент (main.py) работает без окна консоли,
//! его вывод пишется в logs/jarvis.log. Упал — поднимается снова (до трёх раз
//! за две минуты). Закрыли лаунчер любым способом — ассистент тоже завершится.
//!
//!     jarvis.exe                 обычный запуск, значок в трее
//!     jarvis.exe --console       то же, но с окном консоли: видно всё, что происходит
//!     jarvis.exe --autostart on  включить/выключить автозапуск и выйти (on|off)

#![windows_subsystem = "windows"]

#[cfg(not(windows))]
fn main() {
    eprintln!("Лаунчер нужен только для Windows: запускайте python main.py");
}

#[cfg(windows)]
fn main() {
    app::main();
}

#[cfg(windows)]
mod app {
    use std::cell::RefCell;
    use std::fs;
    use std::os::windows::io::AsRawHandle;
    use std::os::windows::process::CommandExt;
    use std::path::{Path, PathBuf};
    use std::process::{Child, Command, Stdio};
    use std::time::{Duration, Instant};

    use windows_sys::Win32::Foundation::{
        GetLastError, ERROR_ALREADY_EXISTS, HANDLE, HWND, LPARAM, LRESULT, POINT, WPARAM,
    };
    use windows_sys::Win32::System::Console::{AllocConsole, SetConsoleCtrlHandler, SetConsoleTitleW};
    use windows_sys::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
        SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
        JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK,
    };
    use windows_sys::Win32::System::LibraryLoader::GetModuleHandleW;
    use windows_sys::Win32::System::Registry::{
        RegDeleteKeyValueW, RegGetValueW, RegSetKeyValueW, HKEY_CURRENT_USER, REG_SZ, RRF_RT_REG_SZ,
    };
    use windows_sys::Win32::System::Threading::CreateMutexW;
    use windows_sys::Win32::UI::Shell::{
        Shell_NotifyIconW, NIF_ICON, NIF_INFO, NIF_MESSAGE, NIF_TIP, NIIF_INFO, NIIF_WARNING, NIM_ADD,
        NIM_DELETE, NIM_MODIFY, NOTIFYICONDATAW,
    };
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        AppendMenuW, CreatePopupMenu, CreateWindowExW, DefWindowProcW, DestroyMenu, DispatchMessageW,
        FindWindowW, GetCursorPos, GetMessageW, LoadIconW, MessageBoxW, PostMessageW, PostQuitMessage,
        RegisterClassW, RegisterWindowMessageW, SetForegroundWindow, SetTimer, TrackPopupMenu,
        TranslateMessage, IDI_APPLICATION, MB_ICONERROR, MB_ICONINFORMATION, MB_OK, MF_CHECKED, MF_GRAYED,
        MF_SEPARATOR, MF_STRING, MSG, TPM_BOTTOMALIGN, TPM_RETURNCMD, TPM_RIGHTBUTTON, WM_APP, WM_CLOSE,
        WM_CONTEXTMENU, WM_ENDSESSION, WM_LBUTTONUP, WM_NULL, WM_QUERYENDSESSION, WM_RBUTTONUP, WM_TIMER,
        WNDCLASSW,
    };

    const WM_TRAY: u32 = WM_APP + 1;
    const TICK: usize = 1;
    const NO_WINDOW: u32 = 0x0800_0000;
    const RUN_KEY: &str = r"Software\Microsoft\Windows\CurrentVersion\Run";
    const RUN_VALUE: &str = "Jarvis";
    const STOP_GRACE: Duration = Duration::from_secs(8);

    const ID_RESTART: usize = 10;
    const ID_PAUSE: usize = 11;
    const ID_SETTINGS: usize = 12;
    const ID_LOG: usize = 13;
    const ID_FOLDER: usize = 14;
    const ID_AUTOSTART: usize = 15;
    const ID_SHORTCUTS: usize = 16;
    const ID_EXIT: usize = 17;

    fn wide(s: &str) -> Vec<u16> {
        s.encode_utf16().chain(Some(0)).collect()
    }

    fn copy_into(dst: &mut [u16], text: &str) {
        let src: Vec<u16> = text.encode_utf16().take(dst.len() - 1).collect();
        dst[..src.len()].copy_from_slice(&src);
        dst[src.len()] = 0;
    }

    fn message(text: &str, error: bool) {
        let flags = MB_OK | if error { MB_ICONERROR } else { MB_ICONINFORMATION };
        unsafe { MessageBoxW(std::ptr::null_mut(), wide(text).as_ptr(), wide("Джарвис").as_ptr(), flags) };
    }

    /// Папка проекта: там, где лежит main.py — выше по дереву от exe.
    fn find_root() -> Option<PathBuf> {
        let exe = std::env::current_exe().ok()?;
        exe.ancestors().skip(1).find(|dir| dir.join("main.py").exists()).map(Path::to_path_buf)
    }

    // ------------------------------------------------------------ автозапуск

    fn autostart_value() -> Option<String> {
        let mut buf = [0u16; 1024];
        let mut size = (buf.len() * 2) as u32;
        let status = unsafe {
            RegGetValueW(HKEY_CURRENT_USER, wide(RUN_KEY).as_ptr(), wide(RUN_VALUE).as_ptr(), RRF_RT_REG_SZ,
                         std::ptr::null_mut(), buf.as_mut_ptr().cast(), &mut size)
        };
        if status != 0 {
            return None;
        }
        let len = buf.iter().position(|&c| c == 0).unwrap_or(0);
        Some(String::from_utf16_lossy(&buf[..len]))
    }

    fn autostart_command() -> String {
        let exe = std::env::current_exe().unwrap_or_default();
        format!("\"{}\"", exe.display())
    }

    fn set_autostart(on: bool) -> bool {
        unsafe {
            if on {
                let value = wide(&autostart_command());
                RegSetKeyValueW(HKEY_CURRENT_USER, wide(RUN_KEY).as_ptr(), wide(RUN_VALUE).as_ptr(), REG_SZ,
                                value.as_ptr().cast(), (value.len() * 2) as u32) == 0
            } else {
                RegDeleteKeyValueW(HKEY_CURRENT_USER, wide(RUN_KEY).as_ptr(), wide(RUN_VALUE).as_ptr()) == 0
                    || autostart_value().is_none()
            }
        }
    }

    // ---------------------------------------------------------------- ярлыки

    fn make_shortcuts(root: &Path) -> bool {
        let exe = std::env::current_exe().unwrap_or_default();
        let icon = root.join("hud").join("assets").join("jarvis.ico");
        let icon = if icon.exists() { icon } else { exe.clone() };
        let q = |p: &Path| p.display().to_string().replace('\'', "''");
        let script = format!(
            "$w = New-Object -ComObject WScript.Shell; \
             foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {{ \
               $s = $w.CreateShortcut((Join-Path $dir 'Джарвис.lnk')); \
               $s.TargetPath = '{exe}'; $s.WorkingDirectory = '{root}'; \
               $s.IconLocation = '{icon}'; $s.Description = 'Голосовой ассистент Джарвис'; $s.Save() }}",
            exe = q(&exe), root = q(root), icon = q(&icon));
        Command::new("powershell").args(["-NoProfile", "-NonInteractive", "-Command", &script])
            .creation_flags(NO_WINDOW).status().map(|s| s.success()).unwrap_or(false)
    }

    // -------------------------------------------------------------- состояние

    #[derive(Clone, Copy, PartialEq)]
    enum After {
        Nothing,
        Restart,
        Quit,
    }

    struct App {
        root: PathBuf,
        hwnd: HWND,
        console: bool,
        job: HANDLE,
        child: Option<Child>,
        paused: bool,
        crashes: Vec<Instant>,
        stopping: Option<(Instant, After)>,
        taskbar_created: u32,
    }

    thread_local! {
        static APP: RefCell<Option<App>> = const { RefCell::new(None) };
    }

    fn with_app<R>(f: impl FnOnce(&mut App) -> R) -> Option<R> {
        APP.with(|cell| cell.borrow_mut().as_mut().map(f))
    }

    impl App {
        fn python(&self, windowless: bool) -> PathBuf {
            let name = if windowless { "pythonw.exe" } else { "python.exe" };
            self.root.join(".venv").join("Scripts").join(name)
        }

        fn status(&self) -> &'static str {
            if self.stopping.is_some() {
                "останавливается…"
            } else if self.paused {
                "на паузе"
            } else if self.child.is_some() {
                "работает"
            } else {
                "остановлен"
            }
        }

        fn start(&mut self) {
            let python = self.python(false);
            if !python.exists() {
                self.notify("Не найдено окружение .venv — см. README, раздел «Установка».", true);
                self.paused = true;
                return;
            }
            let mut command = Command::new(&python);
            command.args(["-u", "main.py"]).current_dir(&self.root)
                .env("PYTHONIOENCODING", "utf-8").env("PYTHONUTF8", "1");
            if !self.console {
                let logs = self.root.join("logs");
                let _ = fs::create_dir_all(&logs);
                let log = logs.join("jarvis.log");
                let _ = fs::rename(&log, logs.join("jarvis.prev.log"));
                match fs::File::create(&log) {
                    Ok(file) => {
                        let err = file.try_clone().map(Stdio::from).unwrap_or_else(|_| Stdio::null());
                        command.stdout(file).stderr(err);
                    }
                    Err(_) => {
                        command.stdout(Stdio::null()).stderr(Stdio::null());
                    }
                }
                command.stdin(Stdio::null()).creation_flags(NO_WINDOW);
            }
            match command.spawn() {
                Ok(child) => {
                    unsafe { AssignProcessToJobObject(self.job, child.as_raw_handle() as HANDLE) };
                    self.child = Some(child);
                    self.paused = false;
                }
                Err(error) => {
                    self.notify(&format!("Не удалось запустить ассистента: {error}"), true);
                    self.paused = true;
                }
            }
            self.update_tip();
        }

        /// Попросить main.py завершиться самому; через STOP_GRACE — силой.
        fn stop(&mut self, after: After) {
            if self.child.is_none() {
                self.stopping = None;
                self.finish(after);
                return;
            }
            let _ = fs::write(self.root.join("logs").join("stop.request"), b"stop");
            self.stopping = Some((Instant::now(), after));
            self.update_tip();
        }

        fn finish(&mut self, after: After) {
            match after {
                After::Restart => self.start(),
                After::Quit => unsafe { PostQuitMessage(0) },
                After::Nothing => {}
            }
            self.update_tip();
        }

        fn tick(&mut self) {
            let Some(child) = self.child.as_mut() else { return };
            match child.try_wait() {
                Ok(None) => {
                    if let Some((since, _)) = self.stopping {
                        if since.elapsed() > STOP_GRACE {
                            let _ = child.kill();
                        }
                    }
                }
                Ok(Some(status)) => {
                    self.child = None;
                    close_hud();
                    if let Some((_, after)) = self.stopping.take() {
                        self.finish(after);
                    } else if status.success() {
                        // Ассистент завершился сам (Ctrl+C в консоли) — уходим и мы.
                        self.finish(After::Quit);
                    } else {
                        self.crashed(status.code().unwrap_or(-1));
                    }
                }
                Err(_) => {}
            }
        }

        fn crashed(&mut self, code: i32) {
            let now = Instant::now();
            self.crashes.retain(|t| now.duration_since(*t) < Duration::from_secs(120));
            self.crashes.push(now);
            if self.crashes.len() <= 3 {
                self.notify(&format!("Ассистент упал (код {code}) — перезапускаю."), true);
                self.start();
            } else {
                self.paused = true;
                self.notify("Ассистент падает снова и снова — остановлен. Подробности в журнале.", true);
                self.update_tip();
            }
        }

        fn tray(&self) -> NOTIFYICONDATAW {
            let mut nid: NOTIFYICONDATAW = unsafe { std::mem::zeroed() };
            nid.cbSize = std::mem::size_of::<NOTIFYICONDATAW>() as u32;
            nid.hWnd = self.hwnd;
            nid.uID = 1;
            nid
        }

        fn add_icon(&self) {
            let mut nid = self.tray();
            nid.uFlags = NIF_ICON | NIF_MESSAGE | NIF_TIP;
            nid.uCallbackMessage = WM_TRAY;
            unsafe {
                // Иконка №1 вшита в exe (build.rs); нет её — стандартная.
                nid.hIcon = LoadIconW(GetModuleHandleW(std::ptr::null()), 1 as *const u16);
                if nid.hIcon.is_null() {
                    nid.hIcon = LoadIconW(std::ptr::null_mut(), IDI_APPLICATION);
                }
            }
            copy_into(&mut nid.szTip, &format!("Джарвис — {}", self.status()));
            unsafe { Shell_NotifyIconW(NIM_ADD, &nid) };
        }

        fn update_tip(&self) {
            let mut nid = self.tray();
            nid.uFlags = NIF_TIP;
            copy_into(&mut nid.szTip, &format!("Джарвис — {}", self.status()));
            unsafe { Shell_NotifyIconW(NIM_MODIFY, &nid) };
        }

        fn notify(&self, text: &str, warning: bool) {
            let mut nid = self.tray();
            nid.uFlags = NIF_INFO;
            copy_into(&mut nid.szInfo, text);
            copy_into(&mut nid.szInfoTitle, "Джарвис");
            nid.dwInfoFlags = if warning { NIIF_WARNING } else { NIIF_INFO };
            unsafe { Shell_NotifyIconW(NIM_MODIFY, &nid) };
        }

        fn open(&self, program: &str, arg: &Path) {
            let _ = Command::new(program).arg(arg).spawn();
        }

        fn command(&mut self, id: usize) {
            match id {
                ID_RESTART => {
                    self.crashes.clear();
                    self.stop(After::Restart)
                }
                ID_PAUSE => {
                    if self.paused || self.child.is_none() {
                        self.crashes.clear();
                        self.start();
                    } else {
                        self.paused = true;
                        self.stop(After::Nothing);
                    }
                }
                ID_SETTINGS => {
                    let _ = Command::new(self.python(true)).arg("settings.py").current_dir(&self.root).spawn();
                }
                ID_LOG => self.open("notepad.exe", &self.root.join("logs").join("jarvis.log")),
                ID_FOLDER => self.open("explorer.exe", &self.root),
                ID_AUTOSTART => {
                    let on = autostart_value().is_none();
                    if set_autostart(on) {
                        self.notify(if on { "Джарвис будет запускаться вместе с Windows." }
                                    else { "Автозапуск выключен." }, false);
                    }
                }
                ID_SHORTCUTS => {
                    if make_shortcuts(&self.root) {
                        self.notify("Ярлык «Джарвис» — на рабочем столе и в меню «Пуск».", false);
                    } else {
                        self.notify("Не получилось создать ярлыки.", true);
                    }
                }
                ID_EXIT => self.stop(After::Quit),
                _ => {}
            }
        }
    }

    /// Окно HUD живёт своим процессом — после падения ассистента его закрываем сами.
    fn close_hud() {
        unsafe {
            let hud = FindWindowW(wide("Window Class").as_ptr(), wide("JARVIS").as_ptr());
            if !hud.is_null() {
                PostMessageW(hud, WM_CLOSE, 0, 0);
            }
        }
    }

    fn show_menu(hwnd: HWND) {
        // Меню крутит свой цикл сообщений — состояние не держим занятым во время показа.
        let Some((status, paused, autostart)) =
            with_app(|a| (a.status(), a.paused || a.child.is_none(), autostart_value().is_some()))
        else {
            return;
        };
        unsafe {
            let menu = CreatePopupMenu();
            let item = |flags: u32, id: usize, text: &str| {
                AppendMenuW(menu, flags, id, wide(text).as_ptr());
            };
            item(MF_STRING | MF_GRAYED, 0, &format!("Джарвис: {status}"));
            AppendMenuW(menu, MF_SEPARATOR, 0, std::ptr::null());
            item(MF_STRING, ID_PAUSE, if paused { "Запустить" } else { "Пауза" });
            item(MF_STRING, ID_RESTART, "Перезапустить");
            item(MF_STRING, ID_SETTINGS, "Настройки…");
            item(MF_STRING, ID_LOG, "Журнал");
            item(MF_STRING, ID_FOLDER, "Папка проекта");
            AppendMenuW(menu, MF_SEPARATOR, 0, std::ptr::null());
            item(MF_STRING | if autostart { MF_CHECKED } else { 0 }, ID_AUTOSTART, "Запускать вместе с Windows");
            item(MF_STRING, ID_SHORTCUTS, "Создать ярлыки (рабочий стол, «Пуск»)");
            AppendMenuW(menu, MF_SEPARATOR, 0, std::ptr::null());
            item(MF_STRING, ID_EXIT, "Выход");

            let mut pt = POINT { x: 0, y: 0 };
            GetCursorPos(&mut pt);
            SetForegroundWindow(hwnd);
            let id = TrackPopupMenu(menu, TPM_RETURNCMD | TPM_RIGHTBUTTON | TPM_BOTTOMALIGN, pt.x, pt.y, 0,
                                    hwnd, std::ptr::null());
            PostMessageW(hwnd, WM_NULL, 0, 0);
            DestroyMenu(menu);
            if id > 0 {
                with_app(|a| a.command(id as usize));
            }
        }
    }

    unsafe extern "system" fn wndproc(hwnd: HWND, msg: u32, wparam: WPARAM, lparam: LPARAM) -> LRESULT {
        match msg {
            WM_TRAY => {
                let event = (lparam & 0xFFFF) as u32;
                if event == WM_RBUTTONUP || event == WM_LBUTTONUP || event == WM_CONTEXTMENU {
                    show_menu(hwnd);
                }
                0
            }
            WM_TIMER => {
                with_app(|a| a.tick());
                0
            }
            WM_QUERYENDSESSION => 1,
            WM_ENDSESSION => {
                // Windows выключается — коротко даём ассистенту закрыться самому.
                if wparam != 0 {
                    with_app(|a| {
                        a.stop(After::Nothing);
                        let until = Instant::now() + Duration::from_secs(3);
                        while Instant::now() < until
                            && a.child.as_mut().is_some_and(|c: &mut Child| matches!(c.try_wait(), Ok(None)))
                        {
                            std::thread::sleep(Duration::from_millis(100));
                        }
                    });
                }
                0
            }
            _ => {
                let taskbar = with_app(|a| a.taskbar_created).unwrap_or(0);
                if taskbar != 0 && msg == taskbar {
                    // Проводник перезапустился — значок в трее надо добавить заново.
                    with_app(|a| a.add_icon());
                    return 0;
                }
                DefWindowProcW(hwnd, msg, wparam, lparam)
            }
        }
    }

    fn job_object() -> HANDLE {
        unsafe {
            let job = CreateJobObjectW(std::ptr::null(), std::ptr::null());
            let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
            // Закрылся лаунчер (даже аварийно) — ассистент тоже. Программы, которые
            // ассистент запускает по просьбе пользователя, в задание не попадают.
            info.BasicLimitInformation.LimitFlags =
                JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK;
            let ptr: *const JOBOBJECT_EXTENDED_LIMIT_INFORMATION = &info;
            SetInformationJobObject(job, JobObjectExtendedLimitInformation, ptr.cast(),
                                    std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32);
            job
        }
    }

    pub fn main() {
        let args: Vec<String> = std::env::args().skip(1).collect();
        if let Some(pos) = args.iter().position(|a| a == "--autostart") {
            let on = args.get(pos + 1).map(|v| v != "off").unwrap_or(true);
            std::process::exit(if set_autostart(on) { 0 } else { 1 });
        }
        let console = args.iter().any(|a| a == "--console");

        let Some(root) = find_root() else {
            message("Не найден main.py: jarvis.exe должен лежать в папке bin проекта.", true);
            return;
        };

        unsafe {
            CreateMutexW(std::ptr::null(), 0, wide("Local\\JarvisFemboiLauncher").as_ptr());
            if GetLastError() == ERROR_ALREADY_EXISTS {
                message("Джарвис уже запущен — его значок в трее, рядом с часами.", false);
                return;
            }
            if console {
                AllocConsole();
                SetConsoleTitleW(wide("Джарвис — консоль (Ctrl+C — выход)").as_ptr());
                // Ctrl+C достаётся ассистенту, он завершится аккуратно; лаунчер его переживёт.
                SetConsoleCtrlHandler(None, 1);
            }
        }

        // Exe перенесли — автозапуск указывает на старое место; поправить.
        if autostart_value().is_some_and(|v| v != autostart_command()) {
            set_autostart(true);
        }

        unsafe {
            let instance = GetModuleHandleW(std::ptr::null());
            let class = wide("JarvisLauncher");
            let mut wc: WNDCLASSW = std::mem::zeroed();
            wc.lpfnWndProc = Some(wndproc);
            wc.hInstance = instance;
            wc.lpszClassName = class.as_ptr();
            RegisterClassW(&wc);
            let hwnd = CreateWindowExW(0, class.as_ptr(), wide("Джарвис").as_ptr(), 0, 0, 0, 0, 0,
                                       std::ptr::null_mut(), std::ptr::null_mut(), instance, std::ptr::null());
            let app = App {
                root,
                hwnd,
                console,
                job: job_object(),
                child: None,
                paused: false,
                crashes: Vec::new(),
                stopping: None,
                taskbar_created: RegisterWindowMessageW(wide("TaskbarCreated").as_ptr()),
            };
            APP.with(|cell| *cell.borrow_mut() = Some(app));
            with_app(|a| {
                a.add_icon();
                a.start();
            });
            SetTimer(hwnd, TICK, 500, None);

            let mut msg: MSG = std::mem::zeroed();
            while GetMessageW(&mut msg, std::ptr::null_mut(), 0, 0) > 0 {
                TranslateMessage(&msg);
                DispatchMessageW(&msg);
            }
            with_app(|a| {
                let nid = a.tray();
                Shell_NotifyIconW(NIM_DELETE, &nid);
                if let Some(child) = a.child.as_mut() {
                    let _ = child.kill();
                }
            });
        }
    }
}
