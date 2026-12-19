CREATE TABLE IF NOT EXISTS videos (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 platform text NOT NULL CHECK(platform IN ('tiktok','youtube')),
 channel_id text NOT NULL,
 video_id text NOT NULL,
 url text NOT NULL,
 published_at timestamptz NOT NULL,
 title text NOT NULL,
 kind text NOT NULL CHECK(kind IN ('VIDEO','PHOTO')),
 format text NOT NULL CHECK(format IN ('short','long','video','photo')),
 duration_seconds double precision CHECK(duration_seconds IS NULL OR duration_seconds > 0),
 topic text,
 source_url text,
 source_id text,
 source_segments jsonb NOT NULL DEFAULT '[]',
 group_key text,
 attributes jsonb NOT NULL DEFAULT '{}',
 UNIQUE(platform,channel_id,video_id)
);
CREATE INDEX IF NOT EXISTS vid_platform_date ON videos(platform,published_at DESC);
CREATE TABLE IF NOT EXISTS observations (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 platform text NOT NULL CHECK(platform IN ('tiktok','youtube')),
 channel_id text NOT NULL,
 video_pk bigint REFERENCES videos(id) ON DELETE CASCADE,
 metric text NOT NULL,
 value double precision NOT NULL,
 definition text NOT NULL,
 unit text NOT NULL,
 scope text NOT NULL CHECK (scope IN ('video','channel')),
 kind text NOT NULL CHECK (kind IN ('cumulative','interval','estimate')),
 source text NOT NULL,
 as_of timestamptz,
 fetched_at timestamptz NOT NULL,
 period_start timestamptz,
 period_end timestamptz,
 age_hours double precision,
 method text,
 original_label text,
 signature text NOT NULL UNIQUE,
 CHECK ((video_pk IS NOT NULL AND scope='video') OR (video_pk IS NULL AND scope='channel'))
);
CREATE INDEX IF NOT EXISTS observations_video ON observations(video_pk,metric,fetched_at DESC);
CREATE TABLE IF NOT EXISTS briefs (
 id uuid PRIMARY KEY,
 created_at timestamptz NOT NULL DEFAULT now(),
 content jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS productions (
 id uuid PRIMARY KEY,
 briefing_id uuid NOT NULL REFERENCES briefs(id),
 briefing jsonb NOT NULL,
 variant text NOT NULL,
 source_url text,
 decisions jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS export_checks (
 production_id uuid NOT NULL REFERENCES productions(id),
 file_sha256 text NOT NULL,
 status text NOT NULL CHECK(status IN ('passed','failed','open')),
 duration_seconds double precision,
 checks jsonb NOT NULL,
 checked_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(production_id,file_sha256)
);
CREATE TABLE IF NOT EXISTS publications (
 video_pk bigint PRIMARY KEY REFERENCES videos(id) ON DELETE CASCADE,
 production_id uuid NOT NULL REFERENCES productions(id),
 file_sha256 text NOT NULL,
 linked_at timestamptz NOT NULL DEFAULT now(),
 FOREIGN KEY(production_id,file_sha256) REFERENCES export_checks(production_id,file_sha256)
);
CREATE TABLE IF NOT EXISTS measurement_jobs (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 video_pk bigint NOT NULL REFERENCES publications(video_pk) ON DELETE CASCADE,
 age_hours smallint NOT NULL CHECK(age_hours IN (1,6,24,72,168,672)),
 due_at timestamptz NOT NULL,
 available_at timestamptz NOT NULL,
 state text NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','leased','done')),
 attempts integer NOT NULL DEFAULT 0,
 leased_until timestamptz,
 lease_id uuid,
 last_error text,
 completed_at timestamptz,
 UNIQUE(video_pk,age_hours)
);
CREATE INDEX IF NOT EXISTS jobs_due ON measurement_jobs(state,available_at);
CREATE TABLE IF NOT EXISTS ideas (
 id uuid PRIMARY KEY,
 created_at timestamptz NOT NULL DEFAULT now(),
 content jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS experiments (
 id uuid PRIMARY KEY,
 created_at timestamptz NOT NULL DEFAULT now(),
 content jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS series (
 id text PRIMARY KEY,
 content jsonb NOT NULL
);
