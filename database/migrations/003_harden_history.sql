ALTER TABLE analysis_run DROP CONSTRAINT IF EXISTS analysis_run_check1;
ALTER TABLE analysis_run DROP CONSTRAINT IF EXISTS analysis_run_state_valid;
ALTER TABLE analysis_run
    ADD CONSTRAINT analysis_run_state_valid CHECK (
        (status = 'created' AND started_at IS NULL AND finished_at IS NULL AND failure_reason IS NULL)
        OR (status = 'running' AND started_at IS NOT NULL AND finished_at IS NULL AND failure_reason IS NULL)
        OR (status = 'succeeded' AND started_at IS NOT NULL AND finished_at IS NOT NULL AND failure_reason IS NULL)
        OR (status = 'failed' AND started_at IS NOT NULL AND finished_at IS NOT NULL
            AND failure_reason IS NOT NULL AND length(trim(failure_reason)) > 0)
    );

ALTER TABLE data_file DROP CONSTRAINT IF EXISTS data_file_check;
ALTER TABLE data_file DROP CONSTRAINT IF EXISTS data_file_checksum_valid;
ALTER TABLE data_file
    ADD CONSTRAINT data_file_checksum_valid CHECK (
        (checksum_algorithm IS NULL AND checksum_value IS NULL)
        OR (
            checksum_algorithm IS NOT NULL
            AND checksum_value IS NOT NULL
            AND (
                (checksum_algorithm = 'MD5' AND checksum_value ~ '^[0-9A-Fa-f]{32}$')
                OR (checksum_algorithm = 'SHA256' AND checksum_value ~ '^[0-9A-Fa-f]{64}$')
            )
        )
    );

CREATE OR REPLACE FUNCTION protect_output_history()
RETURNS TRIGGER AS $$
DECLARE
    old_status TEXT;
    new_status TEXT;
BEGIN
    IF TG_OP IN ('UPDATE', 'DELETE') THEN
        SELECT status INTO old_status FROM analysis_run WHERE analysis_run_id = OLD.analysis_run_id;
        IF old_status IN ('succeeded', 'failed') THEN
            RAISE EXCEPTION 'outputs of a terminal analysis run are immutable';
        END IF;
    END IF;
    IF TG_OP IN ('INSERT', 'UPDATE') THEN
        SELECT status INTO new_status FROM analysis_run WHERE analysis_run_id = NEW.analysis_run_id;
        IF new_status IN ('succeeded', 'failed') THEN
            RAISE EXCEPTION 'outputs of a terminal analysis run are immutable';
        END IF;
        RETURN NEW;
    END IF;
    RETURN OLD;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS run_output_history_immutable ON run_output;
CREATE TRIGGER run_output_history_immutable
BEFORE INSERT OR UPDATE OR DELETE ON run_output
FOR EACH ROW EXECUTE FUNCTION protect_output_history();
