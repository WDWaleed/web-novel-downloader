-- M8.5 targeted retry jobs.
--
-- SQLite cannot alter a CHECK constraint in place, so rebuild the jobs table
-- with 'retry' allowed. The migration runner disables foreign_keys around
-- migrations so recreating the parent table does not cascade-delete job_events.

CREATE TABLE jobs_new (
    id TEXT PRIMARY KEY,
    novel_id TEXT REFERENCES novels(id) ON DELETE SET NULL,
    type TEXT NOT NULL
        CHECK (type IN ('check', 'download', 'update', 'retry', 'rebuild', 'metadata')),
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

INSERT INTO jobs_new(
    id, novel_id, type, status, priority, progress, total, completed, message,
    payload_json, result_json, error_json, cancel_requested, created_at,
    started_at, finished_at
)
SELECT
    id, novel_id, type, status, priority, progress, total, completed, message,
    payload_json, result_json, error_json, cancel_requested, created_at,
    started_at, finished_at
FROM jobs;

DROP TABLE jobs;
ALTER TABLE jobs_new RENAME TO jobs;

CREATE INDEX idx_jobs_status_created ON jobs(status, created_at);
CREATE INDEX idx_jobs_novel_created ON jobs(novel_id, created_at);
