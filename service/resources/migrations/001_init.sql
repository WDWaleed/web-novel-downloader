-- WNDownloader desktop library schema, version 1.
-- Keep this file in sync with docs/tauri_implementation.md section 7.4.

CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS novels (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL CHECK (source IN ('novelight', 'fenrirealm', 'royalroad')),
    source_novel_id TEXT NOT NULL,
    source_url TEXT NOT NULL,
    slug TEXT NOT NULL,
    title TEXT NOT NULL,
    author TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT 'en',
    cover_url TEXT,
    cover_path TEXT,
    status TEXT NOT NULL DEFAULT 'unknown'
        CHECK (status IN ('unknown', 'up_to_date', 'updates_available', 'check_failed')),
    auto_update INTEGER NOT NULL DEFAULT 1 CHECK (auto_update IN (0, 1)),
    auto_apply_updates INTEGER NOT NULL DEFAULT 0 CHECK (auto_apply_updates IN (0, 1)),
    check_interval_minutes INTEGER NOT NULL DEFAULT 1440
        CHECK (check_interval_minutes >= 1),
    last_checked_at TEXT,
    next_check_at TEXT,
    last_update_result_json TEXT,
    epub_path TEXT,
    epub_updated_at TEXT,
    export_mode TEXT NOT NULL DEFAULT 'omnibus'
        CHECK (export_mode IN ('omnibus', 'per_volume')),
    export_formats TEXT NOT NULL DEFAULT 'epub',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (source, source_novel_id)
);

CREATE TABLE IF NOT EXISTS chapters (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    novel_id TEXT NOT NULL REFERENCES novels(id) ON DELETE CASCADE,
    source_chapter_id TEXT NOT NULL,
    ordinal INTEGER NOT NULL,
    volume INTEGER NOT NULL DEFAULT 0,
    chapter_number TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT 'pending'
        CHECK (state IN ('pending', 'queued', 'downloading', 'complete', 'failed', 'missing', 'removed')),
    file_path TEXT,
    content_hash TEXT,
    byte_size INTEGER,
    is_locked INTEGER NOT NULL DEFAULT 0 CHECK (is_locked IN (0, 1)),
    raw_cache_path TEXT,
    remote_seen_at TEXT,
    downloaded_at TEXT,
    error TEXT,
    UNIQUE (novel_id, source_chapter_id)
);

CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    novel_id TEXT REFERENCES novels(id) ON DELETE SET NULL,
    type TEXT NOT NULL
        CHECK (type IN ('check', 'download', 'update', 'rebuild', 'metadata')),
    status TEXT NOT NULL
        CHECK (status IN ('queued', 'running', 'succeeded', 'partial', 'failed', 'cancelled')),
    priority INTEGER NOT NULL DEFAULT 100,
    progress REAL NOT NULL DEFAULT 0,
    total INTEGER NOT NULL DEFAULT 0,
    completed INTEGER NOT NULL DEFAULT 0,
    message TEXT,
    payload_json TEXT NOT NULL DEFAULT '{}',
    result_json TEXT,
    error_json TEXT,
    cancel_requested INTEGER NOT NULL DEFAULT 0 CHECK (cancel_requested IN (0, 1)),
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS job_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    ts TEXT NOT NULL,
    level TEXT NOT NULL,
    message TEXT NOT NULL,
    data_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_chapters_novel_ordinal
    ON chapters(novel_id, ordinal);
CREATE INDEX IF NOT EXISTS idx_chapters_novel_state
    ON chapters(novel_id, state);
CREATE INDEX IF NOT EXISTS idx_jobs_status_created
    ON jobs(status, created_at);
CREATE INDEX IF NOT EXISTS idx_jobs_novel_created
    ON jobs(novel_id, created_at);
CREATE INDEX IF NOT EXISTS idx_novels_next_check
    ON novels(next_check_at);
CREATE INDEX IF NOT EXISTS idx_job_events_job_id
    ON job_events(job_id, id);
