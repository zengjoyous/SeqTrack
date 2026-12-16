-- 007: tighter provenance rules.
--   1. Remote ENA FASTQ files point at the sequencing run that produced them.
--   2. A failed run has at most one retry, so a retry chain never branches.
--   3. Output roles come from the workflow definition: a run may only register declared
--      roles, "required" follows the definition, and success needs every required role.
--   4. A sample's current QC verdict must agree with its latest sample-level measurement.
--   5. Two indexes replaced after measuring them at scale (scripts/benchmark_scale.py).

-- 1. data_file -> sequencing_run -------------------------------------------------------
ALTER TABLE data_file
    ADD COLUMN sequencing_run_id BIGINT REFERENCES sequencing_run(sequencing_run_id) ON DELETE RESTRICT;

-- ENA FASTQ URIs contain the run accession as a path segment: …/DRR031036/DRR031036.fastq.gz
UPDATE data_file df
SET sequencing_run_id = sr.sequencing_run_id
FROM sequencing_run sr
WHERE df.record_origin = 'public_ena'
  AND df.is_remote
  AND df.storage_uri LIKE '%/' || sr.run_accession || '/%';

ALTER TABLE data_file
    ADD CONSTRAINT data_file_ena_has_sequencing_run
        CHECK (NOT (record_origin = 'public_ena' AND is_remote) OR sequencing_run_id IS NOT NULL);

CREATE INDEX idx_data_file_sequencing_run ON data_file(sequencing_run_id) WHERE sequencing_run_id IS NOT NULL;

-- A file tied to a sequencing run may only be linked to that run's sample.
CREATE FUNCTION check_file_run_sample(target BIGINT) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM data_file df
        JOIN sequencing_run sr ON sr.sequencing_run_id = df.sequencing_run_id
        JOIN library_prep lp ON lp.library_id = sr.library_id
        JOIN file_sample fs ON fs.file_id = df.file_id
        WHERE df.file_id = target AND fs.sample_id <> lp.sample_id
    ) THEN
        RAISE EXCEPTION 'file % is linked to a sample other than that of its sequencing run', target
            USING ERRCODE = 'check_violation';
    END IF;
END;
$$;

CREATE FUNCTION validate_file_run_sample() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM check_file_run_sample(NEW.file_id);
    RETURN NEW;
END;
$$;

CREATE TRIGGER data_file_run_sample_valid
    AFTER INSERT OR UPDATE OF sequencing_run_id ON data_file
    FOR EACH ROW EXECUTE FUNCTION validate_file_run_sample();

CREATE TRIGGER file_sample_run_sample_valid
    AFTER INSERT OR UPDATE ON file_sample
    FOR EACH ROW EXECUTE FUNCTION validate_file_run_sample();

-- 2. One retry per failed run ----------------------------------------------------------
CREATE UNIQUE INDEX analysis_run_single_retry ON analysis_run(retry_of_run_id)
    WHERE retry_of_run_id IS NOT NULL;

-- 3. Output roles follow the workflow definition ----------------------------------------
CREATE FUNCTION validate_output_role() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    declared JSONB;
    entry JSONB;
BEGIN
    SELECT wv.definition_json -> 'outputs' INTO declared
    FROM analysis_run ar JOIN workflow_version wv ON wv.workflow_version_id = ar.workflow_version_id
    WHERE ar.analysis_run_id = NEW.analysis_run_id;
    IF declared IS NULL THEN
        RETURN NEW;  -- definitions without an output list keep the original rule
    END IF;
    SELECT item INTO entry FROM jsonb_array_elements(declared) AS item
    WHERE item ->> 'role' = NEW.output_role;
    IF entry IS NULL THEN
        RAISE EXCEPTION 'output role % is not declared by the workflow', NEW.output_role
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.is_required IS DISTINCT FROM COALESCE((entry ->> 'required')::boolean, false) THEN
        RAISE EXCEPTION 'output role % must have is_required = %', NEW.output_role, entry ->> 'required'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER run_output_role_declared
    BEFORE INSERT OR UPDATE ON run_output
    FOR EACH ROW EXECUTE FUNCTION validate_output_role();

CREATE OR REPLACE FUNCTION validate_analysis_transition()
RETURNS TRIGGER AS $$
DECLARE
    missing TEXT;
BEGIN
    IF NOT (
        (OLD.status = 'created' AND NEW.status = 'running')
        OR (OLD.status = 'running' AND NEW.status IN ('succeeded', 'failed'))
    ) THEN
        RAISE EXCEPTION 'invalid analysis state transition: % -> %', OLD.status, NEW.status;
    END IF;
    IF NEW.status = 'succeeded' THEN
        IF NOT EXISTS (
            SELECT 1 FROM run_output WHERE analysis_run_id = NEW.analysis_run_id AND is_required
        ) THEN
            RAISE EXCEPTION 'successful analysis requires at least one required output';
        END IF;
        SELECT string_agg(item ->> 'role', ', ') INTO missing
        FROM workflow_version wv, jsonb_array_elements(COALESCE(wv.definition_json -> 'outputs', '[]'::jsonb)) AS item
        WHERE wv.workflow_version_id = NEW.workflow_version_id
          AND COALESCE((item ->> 'required')::boolean, false)
          AND NOT EXISTS (
              SELECT 1 FROM run_output ro
              WHERE ro.analysis_run_id = NEW.analysis_run_id AND ro.output_role = item ->> 'role'
          );
        IF missing IS NOT NULL THEN
            RAISE EXCEPTION 'successful analysis is missing required outputs: %', missing;
        END IF;
    END IF;
    NEW.row_version = OLD.row_version + 1;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- 4. Current QC verdict agrees with the latest sample-level measurement ------------------
CREATE FUNCTION validate_sample_qc_verdict() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    latest TEXT;
BEGIN
    IF NEW.qc_status IS NOT DISTINCT FROM OLD.qc_status OR NEW.qc_status = 'not_assessed' THEN
        RETURN NEW;
    END IF;
    SELECT qc_status INTO latest FROM qc_measurement
    WHERE sample_id = NEW.sample_id
    ORDER BY measured_at DESC, qc_measurement_id DESC
    LIMIT 1;
    IF latest IS DISTINCT FROM NEW.qc_status THEN
        RAISE EXCEPTION 'sample % QC verdict % must match its latest measurement (%)',
            NEW.sample_id, NEW.qc_status, COALESCE(latest, 'none') USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER sample_qc_verdict_matches_measurement
    BEFORE UPDATE OF qc_status ON sample
    FOR EACH ROW EXECUTE FUNCTION validate_sample_qc_verdict();

-- 5. Index clean-up ------------------------------------------------------------------
-- The unique partial index above serves every lookup by retry parent, so the older
-- non-unique index on the same column is redundant.
DROP INDEX IF EXISTS idx_analysis_retry;

-- The run list always sorts by (created_at DESC, analysis_run_id DESC) and filters by
-- status only sometimes. An index in exactly that order lets both forms stop after the
-- first page; the old (project_id, status, created_at) index could not serve the
-- unfiltered list, which then sorted every run of the project.
DROP INDEX IF EXISTS idx_analysis_project_status;
CREATE INDEX idx_analysis_project_recent ON analysis_run(project_id, created_at DESC, analysis_run_id DESC);
