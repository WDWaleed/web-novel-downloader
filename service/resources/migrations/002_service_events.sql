-- Durable service-level event stream for the desktop UI.
--
-- job_events keeps the detailed per-job log; service_events is the bounded,
-- monotonic stream consumed by GET /api/events (SSE) and its polling fallback.

CREATE TABLE service_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    type TEXT NOT NULL,
    novel_id TEXT,
    job_id TEXT,
    data_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX idx_service_events_ts ON service_events(ts);
CREATE INDEX idx_service_events_novel ON service_events(novel_id);
CREATE INDEX idx_service_events_job ON service_events(job_id);
