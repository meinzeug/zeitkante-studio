-- Only de-identified questions and the archive posts on which they appeared.
-- No comment IDs, viewer identifiers, account links or raw comment exports.
CREATE TABLE audience_questions (
    id uuid PRIMARY KEY,
    question text NOT NULL CHECK (char_length(question) BETWEEN 1 AND 250),
    normalized text NOT NULL UNIQUE CHECK (char_length(normalized)>0),
    idea_id uuid UNIQUE REFERENCES ideas(id) ON DELETE SET NULL
);
CREATE TABLE audience_question_posts (
    question_id uuid NOT NULL REFERENCES audience_questions(id) ON DELETE CASCADE,
    video_pk bigint NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    first_seen_at timestamptz NOT NULL,
    last_seen_at timestamptz NOT NULL,
    PRIMARY KEY (question_id,video_pk),
    CHECK (first_seen_at<=last_seen_at)
);
CREATE INDEX question_post_lookup ON audience_question_posts(video_pk);
CREATE INDEX production_idea_lookup ON productions ((briefing->>'idea_id'));
