-- Preserve exact timestamps/identities from all prior releases. A clock time
-- is nullable only with a real Berlin calendar date; never synthesize one.
ALTER TABLE videos ADD COLUMN published_on date;
UPDATE videos SET published_on=(published_at AT TIME ZONE 'Europe/Berlin')::date;
ALTER TABLE videos ALTER COLUMN published_on SET NOT NULL;
ALTER TABLE videos ALTER COLUMN published_at DROP NOT NULL;
ALTER TABLE videos ADD COLUMN published_at_precision text
    GENERATED ALWAYS AS (CASE WHEN published_at IS NULL THEN 'date' ELSE 'exact' END) STORED;
ALTER TABLE videos ADD CONSTRAINT video_berlin_publication_date
    CHECK (published_at IS NULL OR (published_at AT TIME ZONE 'Europe/Berlin')::date=published_on);
CREATE INDEX vid_platform_calendar ON videos(platform,published_on DESC,published_at DESC NULLS LAST,id DESC);

-- An exact-only writer from an earlier release may still omit this field.
-- This does not make an older binary safe to read new calendar-only rows;
-- use paired rollback of application and database after such rows exist.
CREATE FUNCTION sync_video_publication_day() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.published_on IS NULL AND NEW.published_at IS NOT NULL THEN
        NEW.published_on := (NEW.published_at AT TIME ZONE 'Europe/Berlin')::date;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER video_exact_legacy_insert
    BEFORE INSERT ON videos FOR EACH ROW EXECUTE FUNCTION sync_video_publication_day();
