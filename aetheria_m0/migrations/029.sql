-- One extension per version. Keep v4 version payload and immutable typed triggers intact.
CREATE TABLE memory_version_policy (
    memory_id TEXT NOT NULL, version INTEGER NOT NULL,
    category TEXT NOT NULL CHECK(category IN ('preference','plan','people','other')),
    stance TEXT NOT NULL CHECK(stance IN ('like','dislike','habit','event','relation','unknown')),
    policy_id TEXT, automatic INTEGER NOT NULL DEFAULT 0 CHECK(automatic IN (0,1)),
    chat_receipt TEXT, denied INTEGER NOT NULL DEFAULT 0 CHECK(denied IN (0,1)),
    PRIMARY KEY(memory_id,version),
    FOREIGN KEY(memory_id,version) REFERENCES memory_versions(memory_id,version)
) STRICT;

-- Recover the last known stance along each version chain, including corrections.
-- No policy, automatic publication or new chat grant is inferred from history.
WITH historic AS (
 SELECT v.memory_id,v.version,
    (SELECT b.stance FROM memory_versions prior JOIN memory_reviews r ON r.id=prior.review_id
      JOIN memory_batch_items b ON b.candidate_id=r.candidate_id AND b.decision<>'duplicate'
      WHERE prior.memory_id=v.memory_id AND prior.version<=v.version
      ORDER BY prior.version DESC LIMIT 1) AS stance,
    i.topic, json_type(e.qualifiers,'$.payload.actor') AS actor, e.phase, ar.enabled
 FROM memory_versions v JOIN memory_items i ON i.id=v.memory_id
 LEFT JOIN memory_events e USING(memory_id,version)
 LEFT JOIN assisted_recall ar USING(memory_id,version)
)
INSERT INTO memory_version_policy(memory_id,version,category,stance,denied)
SELECT memory_id,version,CASE
 WHEN actor='object' OR topic GLOB 'm2.relation.*' THEN 'people'
 WHEN stance IN ('like','dislike','habit') OR topic GLOB 'preference.*' THEN 'preference'
 WHEN phase IN ('planned','cancelled','intended','changed') THEN 'plan'
 ELSE 'other' END, coalesce(stance,'unknown'), coalesce(enabled=0,0)
FROM historic;

CREATE INDEX policy_receipt ON memory_version_policy(chat_receipt) WHERE chat_receipt IS NOT NULL;
CREATE INDEX policy_batch_usage ON continuous_grants(scope_id,id);
