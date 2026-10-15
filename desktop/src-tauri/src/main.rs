//! Filings Analyst desktop (docs/desktop/PHASE-6-SPEC.md).
//!
//! * D6.1: starts `fa-desktop-proxy` in-process on `127.0.0.1:<ephemeral>`, serving
//!   the `web/dist` embedded at compile time and forwarding `/api` upstream, and
//!   opens `http://127.0.0.1:<port>/terminal`.
//! * D6.2: the loopback origin gets no capabilities (`app.security.capabilities` is
//!   empty), so page script cannot call native commands. Notifications, updates and
//!   the cache are driven from Rust.
//! * D6.5: polls the alert inbox and shows OS notifications while the app runs
//!   (on macOS also with the window closed).
//! * D6.6: when release config supplies an updater key and feed, checks at start and
//!   every 6 hours; the plugin verifies the signature and the user confirms.
//! * D6.9: one instance at a time; a second launch focuses the first window.
//!
//! Self-tests (`FA_DESKTOP_SELFTEST`), used by the install and update checks:
//! `load` (page and an API call through the proxy), `update` (install an update
//! without a prompt), `notify` (one inbox poll through the notification plugin),
//! `version` (print the version). Results go to stderr and, when set, are appended
//! to `FA_DESKTOP_SELFTEST_LOG` (Windows GUI builds have no console).

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::io::Write;
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use fa_desktop_proxy::notifier::{Alert, Notifier, PollOutcome, POLL_INTERVAL};
use fa_desktop_proxy::{
    Cache, CacheLimits, MemoryFiles, ProxyConfig, ProxyStats, RunningProxy, SessionCookies,
    DEFAULT_UPSTREAM,
};
use include_dir::{include_dir, Dir};
use tauri::webview::PageLoadEvent;
use tauri::{AppHandle, Manager, RunEvent, WebviewUrl, WebviewWindowBuilder};
use tauri_plugin_dialog::{DialogExt, MessageDialogButtons, MessageDialogKind};
use tauri_plugin_notification::NotificationExt;
use tauri_plugin_updater::UpdaterExt;

/// The built web app, embedded at compile time (build `web/` first).
static WEB_DIST: Dir<'static> = include_dir!("$CARGO_MANIFEST_DIR/../../web/dist");

const UPDATE_INTERVAL: Duration = Duration::from_secs(6 * 60 * 60);
const MAIN_WINDOW: &str = "main";
const START_PATH: &str = "/terminal";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum SelfTest {
    Load,
    Update,
    Notify,
    Version,
}

impl SelfTest {
    fn from_env() -> Option<SelfTest> {
        match std::env::var("FA_DESKTOP_SELFTEST").ok()?.as_str() {
            "load" => Some(SelfTest::Load),
            "update" => Some(SelfTest::Update),
            "notify" => Some(SelfTest::Notify),
            "version" => Some(SelfTest::Version),
            _ => None,
        }
    }
}

/// Keeps the proxy alive for the life of the app (dropping it stops the server).
struct ProxyHolder {
    origin: String,
    stats: Arc<ProxyStats>,
    _proxy: Mutex<RunningProxy>,
}

/// A self-test line: stderr, plus `FA_DESKTOP_SELFTEST_LOG` when set.
fn report(line: &str) {
    eprintln!("[fa-desktop] {line}");
    if let Ok(path) = std::env::var("FA_DESKTOP_SELFTEST_LOG") {
        if let Ok(mut file) = std::fs::OpenOptions::new().create(true).append(true).open(path) {
            let _ = writeln!(file, "{line}");
        }
    }
}

fn embedded_files() -> MemoryFiles {
    fn walk(dir: &'static Dir<'static>, files: &mut MemoryFiles) {
        for file in dir.files() {
            files.insert(file.path().to_string_lossy().replace('\\', "/"), file.contents());
        }
        for sub in dir.dirs() {
            walk(sub, files);
        }
    }
    let mut files = MemoryFiles::new();
    walk(&WEB_DIST, &mut files);
    files
}

/// `FA_DESKTOP_UPSTREAM`, else `upstream` in `<app_config>/settings.json`, else production.
fn resolve_upstream(app: &AppHandle) -> String {
    if let Ok(value) = std::env::var("FA_DESKTOP_UPSTREAM") {
        if !value.trim().is_empty() {
            return value.trim().to_owned();
        }
    }
    let from_settings = app
        .path()
        .app_config_dir()
        .ok()
        .and_then(|dir| std::fs::read_to_string(dir.join("settings.json")).ok())
        .and_then(|text| serde_json::from_str::<serde_json::Value>(&text).ok())
        .and_then(|json| json.get("upstream").and_then(|v| v.as_str()).map(str::to_owned));
    from_settings.unwrap_or_else(|| DEFAULT_UPSTREAM.to_owned())
}

/// `FA_DESKTOP_DATA_DIR` (tests), else the platform app-data directory.
fn data_dir(app: &AppHandle) -> Result<PathBuf, Box<dyn std::error::Error>> {
    if let Ok(value) = std::env::var("FA_DESKTOP_DATA_DIR") {
        return Ok(PathBuf::from(value));
    }
    Ok(app.path().app_data_dir()?)
}

fn open_cache(app: &AppHandle) -> Result<Cache, Box<dyn std::error::Error>> {
    let dir = data_dir(app)?.join("cache");
    Ok(Cache::open(&dir, CacheLimits::default())?)
}

fn show_main_window(app: &AppHandle) {
    if let Some(window) = app.get_webview_window(MAIN_WINDOW) {
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_focus();
    }
}

fn open_main_window(
    app: &AppHandle,
    origin: &str,
    path: &str,
    visible: bool,
    loaded: Option<Arc<AtomicBool>>,
) -> Result<(), Box<dyn std::error::Error>> {
    if app.get_webview_window(MAIN_WINDOW).is_some() {
        show_main_window(app);
        return Ok(());
    }
    let url = format!("{origin}{path}").parse()?;
    WebviewWindowBuilder::new(app, MAIN_WINDOW, WebviewUrl::External(url))
        .title("Filings Analyst")
        .inner_size(1440.0, 900.0)
        .min_inner_size(960.0, 600.0)
        .visible(visible)
        .on_page_load(move |_window, payload| {
            if payload.event() == PageLoadEvent::Finished {
                if let Some(flag) = &loaded {
                    flag.store(true, Ordering::SeqCst);
                }
            }
        })
        .build()?;
    Ok(())
}

/// Show one alert as an OS notification.
fn notify(app: &AppHandle, alert: &Alert) -> Result<(), String> {
    app.notification()
        .builder()
        .title(&alert.title)
        .body(&alert.body)
        .show()
        .map_err(|error| error.to_string())
}

fn updater_configured(app: &tauri::App) -> bool {
    app.config()
        .plugins
        .0
        .get("updater")
        .and_then(|value| value.get("pubkey"))
        .and_then(|value| value.as_str())
        .is_some_and(|key| !key.trim().is_empty())
}

/// Check for an update; with `confirm`, ask before installing. Returns the outcome
/// as a self-test exit code: 0 installed, 2 none available, 1 failed or declined.
async fn check_and_install(app: &AppHandle, confirm: bool) -> i32 {
    let updater = match app.updater() {
        Ok(updater) => updater,
        Err(error) => {
            report(&format!("updater unavailable: {error}"));
            return 1;
        }
    };
    let update = match updater.check().await {
        Ok(Some(update)) => update,
        Ok(None) => {
            report("no update available");
            return 2;
        }
        Err(error) => {
            report(&format!("update check failed: {error}"));
            return 1;
        }
    };
    report(&format!("update available: {} -> {}", update.current_version, update.version));
    if confirm {
        let dialog = app
            .dialog()
            .message(format!(
                "Filings Analyst {} is available (you have {}). Install it and restart?",
                update.version, update.current_version
            ))
            .title("Update available")
            .kind(MessageDialogKind::Info)
            .buttons(MessageDialogButtons::OkCancelCustom("Install and restart".into(), "Later".into()));
        let accepted = tauri::async_runtime::spawn_blocking(move || dialog.blocking_show())
            .await
            .unwrap_or(false);
        if !accepted {
            report("update declined");
            return 1;
        }
    }
    // download_and_install verifies the minisign signature before installing.
    match update.download_and_install(|_, _| {}, || {}).await {
        Ok(()) => {
            report(&format!("update installed: {}", update.version));
            0
        }
        Err(error) => {
            report(&format!("update install failed: {error}"));
            1
        }
    }
}

fn start_proxy(app: &AppHandle, cache: Cache) -> Result<ProxyHolder, Box<dyn std::error::Error>> {
    let upstream = resolve_upstream(app);
    let mut config = ProxyConfig::new(&upstream, Arc::new(embedded_files()));
    config.cache = Some(cache);
    let proxy = tauri::async_runtime::block_on(fa_desktop_proxy::start(config))?;
    let origin = proxy.origin();
    report(&format!("proxy {origin} -> {upstream}"));
    Ok(ProxyHolder { origin, stats: proxy.stats.clone(), _proxy: Mutex::new(proxy) })
}

fn selftest_load(app: &AppHandle, holder: &ProxyHolder) -> Result<(), Box<dyn std::error::Error>> {
    let loaded = Arc::new(AtomicBool::new(false));
    let path = std::env::var("FA_DESKTOP_SELFTEST_PATH").unwrap_or_else(|_| START_PATH.to_owned());
    let visible = std::env::var("FA_DESKTOP_SELFTEST_VISIBLE").is_ok_and(|v| v == "1");
    open_main_window(app, &holder.origin, &path, visible, Some(loaded.clone()))?;
    let stats = holder.stats.clone();
    let linger = std::env::var("FA_DESKTOP_SELFTEST_WAIT_MS")
        .ok()
        .and_then(|v| v.parse().ok())
        .map(Duration::from_millis)
        .unwrap_or(Duration::ZERO);
    let handle = app.clone();
    tauri::async_runtime::spawn(async move {
        let deadline = Instant::now() + Duration::from_secs(60);
        loop {
            let log = stats.recent();
            let api_ok = log.iter().any(|line| line.starts_with("GET /api/") && line.contains(" 200 "));
            if loaded.load(Ordering::SeqCst) && stats.static_served.load(Ordering::SeqCst) > 0 && api_ok {
                tokio::time::sleep(linger).await;
                let log = stats.recent();
                let offline = log.iter().filter(|line| line.contains("cache=offline")).count();
                for line in &log {
                    report(&format!("proxy: {line}"));
                }
                report(&format!(
                    "SELFTEST load ok: page loaded, static={} api={} offline={offline}",
                    stats.static_served.load(Ordering::SeqCst),
                    stats.api_forwarded.load(Ordering::SeqCst),
                ));
                handle.exit(0);
                return;
            }
            if Instant::now() > deadline {
                for line in &log {
                    report(&format!("proxy: {line}"));
                }
                report(&format!(
                    "SELFTEST load FAILED: page_loaded={} static={} api_ok={api_ok}",
                    loaded.load(Ordering::SeqCst),
                    stats.static_served.load(Ordering::SeqCst)
                ));
                handle.exit(1);
                return;
            }
            tokio::time::sleep(Duration::from_millis(250)).await;
        }
    });
    Ok(())
}

fn selftest_notify(app: &AppHandle, cache: Cache) {
    let cookies = SessionCookies::new();
    if let Ok(cookie) = std::env::var("FA_DESKTOP_SELFTEST_COOKIE") {
        cookies.observe_request(&cookie);
    }
    let upstream = resolve_upstream(app);
    let handle = app.clone();
    tauri::async_runtime::spawn(async move {
        let reached = Arc::new(AtomicBool::new(false));
        let plugin_handle = handle.clone();
        let flag = reached.clone();
        let show = move |alert: &Alert| {
            flag.store(true, Ordering::SeqCst);
            let result = notify(&plugin_handle, alert);
            report(&format!("notification plugin show(event {}) -> {result:?}", alert.id));
            result
        };
        let mut notifier = Notifier::new(&upstream, cookies, Some(cache));
        let outcome = notifier.poll_once(&show).await;
        report(&format!("SELFTEST notify outcome: {outcome:?}"));
        let code = match (&outcome, reached.load(Ordering::SeqCst)) {
            (PollOutcome::Notified(ids), true) if !ids.is_empty() => 0,
            (_, true) => 4,
            _ => 3,
        };
        // Give the OS a moment to present the banner before the process exits.
        tokio::time::sleep(Duration::from_secs(2)).await;
        handle.exit(code);
    });
}

fn setup(app: &mut tauri::App, selftest: Option<SelfTest>) -> Result<(), Box<dyn std::error::Error>> {
    let handle = app.handle().clone();
    let version = app.package_info().version.to_string();
    report(&format!("filings-analyst-desktop {version} (selftest: {selftest:?})"));
    if updater_configured(app) {
        handle.plugin(tauri_plugin_updater::Builder::new().build())?;
    }
    match selftest {
        Some(SelfTest::Version) => {
            report(&format!("SELFTEST version {version}"));
            let exit = handle.clone();
            tauri::async_runtime::spawn(async move { exit.exit(0) });
            return Ok(());
        }
        Some(SelfTest::Update) => {
            let exit = handle.clone();
            tauri::async_runtime::spawn(async move {
                let code = check_and_install(&exit, false).await;
                report(&format!("SELFTEST update exit {code}"));
                exit.exit(code);
            });
            return Ok(());
        }
        Some(SelfTest::Notify) => {
            selftest_notify(&handle, open_cache(&handle)?);
            return Ok(());
        }
        Some(SelfTest::Load) | None => {}
    }

    let cache = open_cache(&handle)?;
    let holder = start_proxy(&handle, cache.clone())?;
    if selftest == Some(SelfTest::Load) {
        selftest_load(&handle, &holder)?;
        app.manage(holder);
        return Ok(());
    }

    open_main_window(&handle, &holder.origin, START_PATH, true, None)?;

    // D6.5: the notifier polls as the visitor whose cookies the proxy has seen.
    let cookies = holder._proxy.lock().map(|proxy| proxy.cookies.clone()).unwrap_or_default();
    let notifier = Notifier::new(&resolve_upstream(&handle), cookies, Some(cache));
    let notify_handle = handle.clone();
    tauri::async_runtime::spawn(notifier.run(
        POLL_INTERVAL,
        Arc::new(move |alert: &Alert| notify(&notify_handle, alert)),
    ));

    if updater_configured(app) {
        let update_handle = handle.clone();
        tauri::async_runtime::spawn(async move {
            loop {
                if check_and_install(&update_handle, true).await == 0 {
                    update_handle.restart();
                }
                tokio::time::sleep(UPDATE_INTERVAL).await;
            }
        });
    }
    app.manage(holder);
    Ok(())
}

fn main() {
    tracing_subscriber::fmt()
        .with_env_filter(
            tracing_subscriber::EnvFilter::try_from_default_env()
                .unwrap_or_else(|_| "fa_desktop_proxy=info,filings_analyst_desktop=info".into()),
        )
        .with_writer(std::io::stderr)
        .init();
    let selftest = SelfTest::from_env();

    let mut builder = tauri::Builder::default();
    if selftest.is_none() {
        builder = builder.plugin(tauri_plugin_single_instance::init(|app, _argv, _cwd| show_main_window(app)));
    }
    let app = builder
        .plugin(tauri_plugin_notification::init())
        .plugin(tauri_plugin_dialog::init())
        .setup(move |app| setup(app, selftest))
        .build(tauri::generate_context!())
        .expect("the Tauri application builds");

    app.run(move |handle, event| match event {
        // macOS keeps running with the window closed so alerts still arrive (D6.5).
        RunEvent::ExitRequested { api, code: None, .. } if cfg!(target_os = "macos") && selftest.is_none() => {
            api.prevent_exit();
        }
        #[cfg(target_os = "macos")]
        RunEvent::Reopen { .. } if selftest.is_none() => {
            if let Some(holder) = handle.try_state::<ProxyHolder>() {
                let _ = open_main_window(handle, &holder.origin, START_PATH, true, None);
            }
        }
        _ => {
            let _ = handle;
        }
    });
}
