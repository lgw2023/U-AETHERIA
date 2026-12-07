-- Opt in to local feedback pacing. Existing settings keep their exact schedule.
ALTER TABLE proactive_settings ADD COLUMN adaptive_pacing INTEGER NOT NULL DEFAULT 0
    CHECK(adaptive_pacing IN (0,1));
