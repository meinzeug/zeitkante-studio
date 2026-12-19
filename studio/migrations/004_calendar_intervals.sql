-- Leave earlier observations and their import signatures untouched. A report
-- labelled only by calendar days has no implied midnight, timezone or age.
ALTER TABLE observations
    ADD COLUMN period_from_on date,
    ADD COLUMN period_through_on date,
    ADD CONSTRAINT observation_period_precision CHECK (
        (period_from_on IS NULL AND period_through_on IS NULL AND
            (kind <> 'interval' OR (period_start IS NOT NULL AND period_end IS NOT NULL
                                    AND period_start < period_end)))
        OR
        (kind = 'interval' AND period_from_on IS NOT NULL AND period_through_on IS NOT NULL
            AND period_from_on <= period_through_on AND period_start IS NULL
            AND period_end IS NULL AND age_hours IS NULL)
    );
