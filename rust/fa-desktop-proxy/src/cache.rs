//! The local HTTP response cache (D6.4): SQLite at `<cache_dir>/http-cache-v1.sqlite`.
//!
//! * Keyed by upstream base URL plus `GET <path>?<query>`. Cookies are never part of
//!   the key and no cookie or `Set-Cookie` value is ever stored.
//! * Stores status, `content-type`, `etag`, `last-modified`, `cache-control`, the
//!   body, `fetched_at` (RFC 3339 UTC), the upstream and an access sequence for LRU.
//! * Bounds: a total byte budget with least-recently-used eviction, and a per-entry
//!   limit above which a response is not stored.
//! * A `notified` table remembers alert event ids the notifier already showed.
//!
//! The connection sits behind a mutex; callers on the async runtime use
//! `spawn_blocking` for writes (see `forward`).

use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicI64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use rusqlite::{params, Connection, OptionalExtension};

use crate::timefmt::now_rfc3339;

pub const FILE_NAME: &str = "http-cache-v1.sqlite";

/// Size bounds for the cache.
#[derive(Clone, Copy, Debug)]
pub struct CacheLimits {
    /// Total body bytes kept before the least recently used entries are evicted.
    pub total_bytes: u64,
    /// A response body larger than this is not stored.
    pub entry_bytes: u64,
}

impl Default for CacheLimits {
    fn default() -> Self {
        CacheLimits {
            total_bytes: 512 * 1024 * 1024,
            entry_bytes: 20 * 1024 * 1024,
        }
    }
}

/// One stored response.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Entry {
    pub status: u16,
    pub content_type: Option<String>,
    pub etag: Option<String>,
    pub last_modified: Option<String>,
    pub cache_control: Option<String>,
    pub body: Vec<u8>,
    pub fetched_at: String,
}

#[derive(Clone)]
pub struct Cache {
    conn: Arc<Mutex<Connection>>,
    limits: CacheLimits,
    sequence: Arc<AtomicI64>,
    path: PathBuf,
}

/// The cache key for a request: method, path and query; never cookies.
pub fn cache_key(path_and_query: &str) -> String {
    format!("GET {path_and_query}")
}

/// `no-store` or `private` in a `Cache-Control` value forbids storing.
pub fn forbids_storing(cache_control: Option<&str>) -> bool {
    cache_control
        .map(|value| {
            value.split(',').any(|directive| {
                let name = directive
                    .trim()
                    .split('=')
                    .next()
                    .unwrap_or("")
                    .trim()
                    .to_ascii_lowercase();
                name == "no-store" || name == "private"
            })
        })
        .unwrap_or(false)
}

impl Cache {
    /// Open (or create) the cache database in `dir`.
    pub fn open(dir: &Path, limits: CacheLimits) -> rusqlite::Result<Self> {
        std::fs::create_dir_all(dir).map_err(|error| {
            rusqlite::Error::SqliteFailure(
                rusqlite::ffi::Error::new(rusqlite::ffi::SQLITE_CANTOPEN),
                Some(error.to_string()),
            )
        })?;
        let path = dir.join(FILE_NAME);
        let conn = Connection::open(&path)?;
        conn.busy_timeout(Duration::from_secs(5))?;
        conn.pragma_update(None, "journal_mode", "WAL")?;
        conn.pragma_update(None, "synchronous", "NORMAL")?;
        conn.execute_batch(
            "CREATE TABLE IF NOT EXISTS entries (
                upstream TEXT NOT NULL,
                key TEXT NOT NULL,
                status INTEGER NOT NULL,
                content_type TEXT,
                etag TEXT,
                last_modified TEXT,
                cache_control TEXT,
                body BLOB NOT NULL,
                size INTEGER NOT NULL,
                fetched_at TEXT NOT NULL,
                last_access INTEGER NOT NULL,
                PRIMARY KEY (upstream, key)
             );
             CREATE INDEX IF NOT EXISTS entries_lru ON entries (last_access);
             CREATE TABLE IF NOT EXISTS notified (
                event_id TEXT PRIMARY KEY,
                notified_at TEXT NOT NULL
             );",
        )?;
        let start: i64 = conn.query_row(
            "SELECT COALESCE(MAX(last_access), 0) FROM entries",
            [],
            |row| row.get(0),
        )?;
        Ok(Cache {
            conn: Arc::new(Mutex::new(conn)),
            limits,
            sequence: Arc::new(AtomicI64::new(start)),
            path,
        })
    }

    pub fn limits(&self) -> CacheLimits {
        self.limits
    }

    pub fn path(&self) -> &Path {
        &self.path
    }

    fn next_access(&self) -> i64 {
        self.sequence.fetch_add(1, Ordering::SeqCst) + 1
    }

    /// The stored entry, marking it recently used.
    pub fn get(&self, upstream: &str, key: &str) -> Option<Entry> {
        let conn = self.conn.lock().expect("cache lock");
        let entry = conn
            .query_row(
                "SELECT status, content_type, etag, last_modified, cache_control, body, fetched_at
                 FROM entries WHERE upstream = ?1 AND key = ?2",
                params![upstream, key],
                |row| {
                    Ok(Entry {
                        status: row.get::<_, i64>(0)? as u16,
                        content_type: row.get(1)?,
                        etag: row.get(2)?,
                        last_modified: row.get(3)?,
                        cache_control: row.get(4)?,
                        body: row.get(5)?,
                        fetched_at: row.get(6)?,
                    })
                },
            )
            .optional()
            .ok()
            .flatten()?;
        let access = self.next_access();
        let _ = conn.execute(
            "UPDATE entries SET last_access = ?3 WHERE upstream = ?1 AND key = ?2",
            params![upstream, key, access],
        );
        Some(entry)
    }

    /// Store or replace an entry. Returns `false` (and stores nothing) when the body
    /// is over the per-entry limit. Evicts least recently used entries afterwards.
    pub fn put(&self, upstream: &str, key: &str, entry: &Entry) -> bool {
        if entry.body.len() as u64 > self.limits.entry_bytes {
            return false;
        }
        let access = self.next_access();
        let conn = self.conn.lock().expect("cache lock");
        let stored = conn
            .execute(
                "INSERT OR REPLACE INTO entries
                 (upstream, key, status, content_type, etag, last_modified, cache_control, body, size, fetched_at, last_access)
                 VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11)",
                params![
                    upstream,
                    key,
                    entry.status as i64,
                    entry.content_type,
                    entry.etag,
                    entry.last_modified,
                    entry.cache_control,
                    entry.body,
                    entry.body.len() as i64,
                    entry.fetched_at,
                    access
                ],
            )
            .is_ok();
        if stored {
            Self::evict(&conn, self.limits.total_bytes);
        }
        stored
    }

    fn evict(conn: &Connection, budget: u64) {
        loop {
            let total: i64 = conn
                .query_row("SELECT COALESCE(SUM(size), 0) FROM entries", [], |row| {
                    row.get(0)
                })
                .unwrap_or(0);
            if total as u64 <= budget {
                return;
            }
            let removed = conn
                .execute(
                    "DELETE FROM entries WHERE rowid = (SELECT rowid FROM entries ORDER BY last_access ASC LIMIT 1)",
                    [],
                )
                .unwrap_or(0);
            if removed == 0 {
                return;
            }
        }
    }

    /// A `304` confirmed the stored body: refresh `fetched_at` and the access order.
    pub fn refresh(&self, upstream: &str, key: &str) {
        let access = self.next_access();
        let conn = self.conn.lock().expect("cache lock");
        let _ = conn.execute(
            "UPDATE entries SET fetched_at = ?3, last_access = ?4 WHERE upstream = ?1 AND key = ?2",
            params![upstream, key, now_rfc3339(), access],
        );
    }

    /// Every stored key for an upstream, oldest access first (tests and diagnostics).
    pub fn keys(&self, upstream: &str) -> Vec<String> {
        let conn = self.conn.lock().expect("cache lock");
        let mut statement = conn
            .prepare("SELECT key FROM entries WHERE upstream = ?1 ORDER BY last_access ASC")
            .expect("static SQL");
        statement
            .query_map(params![upstream], |row| row.get(0))
            .map(|rows| rows.filter_map(Result::ok).collect())
            .unwrap_or_default()
    }

    /// Total stored body bytes.
    pub fn total_bytes(&self) -> u64 {
        let conn = self.conn.lock().expect("cache lock");
        conn.query_row("SELECT COALESCE(SUM(size), 0) FROM entries", [], |row| {
            row.get::<_, i64>(0)
        })
        .unwrap_or(0) as u64
    }

    /// Has this alert event already produced a notification (in any earlier run)?
    pub fn was_notified(&self, event_id: &str) -> bool {
        let conn = self.conn.lock().expect("cache lock");
        conn.query_row(
            "SELECT 1 FROM notified WHERE event_id = ?1",
            params![event_id],
            |_| Ok(()),
        )
        .optional()
        .ok()
        .flatten()
        .is_some()
    }

    /// Record a shown notification; `true` when it was not recorded before.
    pub fn mark_notified(&self, event_id: &str) -> bool {
        let conn = self.conn.lock().expect("cache lock");
        conn.execute(
            "INSERT OR IGNORE INTO notified (event_id, notified_at) VALUES (?1, ?2)",
            params![event_id, now_rfc3339()],
        )
        .map(|changed| changed == 1)
        .unwrap_or(false)
    }
}
