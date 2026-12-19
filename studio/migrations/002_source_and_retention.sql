ALTER TABLE observations ADD COLUMN IF NOT EXISTS position_seconds double precision CHECK(position_seconds IS NULL OR position_seconds>=0);
CREATE TABLE IF NOT EXISTS source_ingests (
 platform text NOT NULL,
 channel_id text NOT NULL,
 source text NOT NULL,
 last_fetched_at timestamptz NOT NULL,
 total_batches bigint NOT NULL DEFAULT 1,
 PRIMARY KEY(platform,channel_id,source)
);
