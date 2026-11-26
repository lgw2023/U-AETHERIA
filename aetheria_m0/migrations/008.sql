-- Admission and the finite trial budget survive both Core and Host restarts.
CREATE TABLE live_admissions (
    operation TEXT PRIMARY KEY REFERENCES operations(id),
    grant_id TEXT NOT NULL,
    route TEXT NOT NULL
);
CREATE INDEX live_budget ON live_admissions(grant_id);
