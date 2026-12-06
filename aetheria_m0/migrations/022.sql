CREATE TABLE local_discovery_spans (
 evidence_id TEXT PRIMARY KEY REFERENCES continuous_results(evidence_id),
 start INTEGER NOT NULL CHECK(start >= 0), end INTEGER NOT NULL CHECK(end > start)
);

CREATE TABLE local_discovery_metrics (
 attempt_id TEXT PRIMARY KEY REFERENCES continuous_attempts(attempt_id),
 model_kind TEXT NOT NULL CHECK(model_kind IN ('fact','no_candidate','invalid')),
 core_validated INTEGER NOT NULL DEFAULT 0 CHECK(core_validated IN (0,1))
);
