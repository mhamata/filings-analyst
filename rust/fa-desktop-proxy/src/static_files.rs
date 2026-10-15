//! The bundled web app (`web/dist`) with an SPA fallback (D6.1).

use std::borrow::Cow;
use std::collections::HashMap;
use std::path::{Component, Path, PathBuf};

/// A read-only set of files addressed by their path under `dist/` (no leading slash).
pub trait StaticFiles: Send + Sync {
    fn get(&self, path: &str) -> Option<Cow<'static, [u8]>>;
}

/// Files read from a directory on disk (the standalone binary's `--dist`).
pub struct DirFiles {
    root: PathBuf,
}

impl DirFiles {
    pub fn new(root: impl Into<PathBuf>) -> Self {
        DirFiles { root: root.into() }
    }
}

impl StaticFiles for DirFiles {
    fn get(&self, path: &str) -> Option<Cow<'static, [u8]>> {
        let relative = Path::new(path);
        // Only plain names: no `..`, no absolute paths, no drive prefixes.
        if !relative
            .components()
            .all(|c| matches!(c, Component::Normal(_)))
        {
            return None;
        }
        let full = self.root.join(relative);
        if !full.is_file() {
            return None;
        }
        std::fs::read(full).ok().map(Cow::Owned)
    }
}

/// Files compiled into the binary (the Tauri app embeds `web/dist`).
#[derive(Default)]
pub struct MemoryFiles {
    files: HashMap<String, &'static [u8]>,
}

impl MemoryFiles {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn insert(&mut self, path: impl Into<String>, bytes: &'static [u8]) {
        self.files.insert(path.into(), bytes);
    }

    pub fn len(&self) -> usize {
        self.files.len()
    }

    pub fn is_empty(&self) -> bool {
        self.files.is_empty()
    }
}

impl StaticFiles for MemoryFiles {
    fn get(&self, path: &str) -> Option<Cow<'static, [u8]>> {
        self.files.get(path).map(|bytes| Cow::Borrowed(*bytes))
    }
}

/// The content type for a file name, by extension.
pub fn content_type(path: &str) -> &'static str {
    let extension = path.rsplit('.').next().unwrap_or("").to_ascii_lowercase();
    match extension.as_str() {
        "html" => "text/html; charset=utf-8",
        "js" | "mjs" => "text/javascript; charset=utf-8",
        "css" => "text/css; charset=utf-8",
        "json" | "map" => "application/json",
        "webmanifest" => "application/manifest+json",
        "svg" => "image/svg+xml",
        "png" => "image/png",
        "jpg" | "jpeg" => "image/jpeg",
        "webp" => "image/webp",
        "ico" => "image/x-icon",
        "woff2" => "font/woff2",
        "woff" => "font/woff",
        "txt" => "text/plain; charset=utf-8",
        "wasm" => "application/wasm",
        _ => "application/octet-stream",
    }
}

/// What to serve for a request path: the file itself, or `index.html` for an app
/// route (a last segment without a dot, such as `/terminal`). A missing file with
/// an extension is a 404, so a broken asset link is not hidden behind the app shell.
pub fn resolve(
    files: &dyn StaticFiles,
    request_path: &str,
) -> Option<(String, Cow<'static, [u8]>)> {
    let trimmed = request_path.trim_start_matches('/');
    let wanted = if trimmed.is_empty() {
        "index.html"
    } else {
        trimmed
    };
    if let Some(bytes) = files.get(wanted) {
        return Some((wanted.to_owned(), bytes));
    }
    let last = wanted.rsplit('/').next().unwrap_or("");
    if last.contains('.') || wanted.starts_with("assets/") {
        return None;
    }
    files
        .get("index.html")
        .map(|bytes| ("index.html".to_owned(), bytes))
}
