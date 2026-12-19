-- An archive observation is independent of export approval and job scheduling.
CREATE TABLE publication_evidence (
    video_pk bigint NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    checked_at timestamptz NOT NULL,
    source text NOT NULL CHECK (source IN ('youtube_studio','tiktok_studio')),
    original_filename text,
    note text NOT NULL CHECK (char_length(note) BETWEEN 1 AND 700),
    time_source text,
    published_at timestamptz,
    previous_published_at timestamptz,
    previous_time_source text,
    PRIMARY KEY (video_pk, checked_at),
    CHECK ((time_source IS NULL AND published_at IS NULL)
        OR (source='youtube_studio' AND time_source IS NOT NULL AND time_source='youtube_feed'
            AND published_at IS NOT NULL AND published_at<=checked_at))
);
