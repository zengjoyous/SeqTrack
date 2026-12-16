-- 004: real file uploads, executable built-in pipelines and concrete lab members.
--
-- Schema-evolution case: existing rows keep their meaning; new provenance
-- categories are added next to the old ones instead of re-labelling them.
--   local_upload     a file a lab member uploaded; its *format* has been
--                    validated by the server, its content may be synthetic
--   local_pipeline   a run executed by a built-in pipeline in this system,
--                    and the files / QC metrics it produced
--   builtin_pipeline a workflow version backed by code shipped with SeqTrack

-- Lab member profile -----------------------------------------------------
ALTER TABLE app_user
    ADD COLUMN lab_title TEXT,
    ADD COLUMN research_focus TEXT,
    ADD CONSTRAINT app_user_lab_title_nonblank
        CHECK (lab_title IS NULL OR length(trim(lab_title)) > 0);

-- File formats and provenance ----------------------------------------------
ALTER TABLE data_file DROP CONSTRAINT IF EXISTS data_file_file_format_check;
ALTER TABLE data_file ADD CONSTRAINT data_file_file_format_check CHECK (
    file_format IN ('FASTQ', 'FASTA', 'SAM', 'BAM', 'CRAM', 'VCF', 'BED', 'GTF',
                    'TSV', 'CSV', 'HTML', 'TXT', 'JSON', 'OTHER')
);
ALTER TABLE data_file DROP CONSTRAINT IF EXISTS data_file_record_origin_check;
ALTER TABLE data_file ADD CONSTRAINT data_file_record_origin_check CHECK (
    record_origin IN ('public_ena', 'teaching_simulation', 'local_upload', 'local_pipeline')
);
ALTER TABLE data_file
    ADD COLUMN uploaded_by BIGINT REFERENCES app_user(user_id) ON DELETE RESTRICT,
    ADD COLUMN format_check JSONB,
    ADD CONSTRAINT data_file_upload_metadata CHECK (
        (record_origin = 'local_upload'
            AND uploaded_by IS NOT NULL
            AND format_check IS NOT NULL AND jsonb_typeof(format_check) = 'object'
            AND checksum_algorithm = 'SHA256')
        OR (record_origin <> 'local_upload' AND uploaded_by IS NULL)
    );

ALTER TABLE workflow_version DROP CONSTRAINT IF EXISTS workflow_version_record_origin_check;
ALTER TABLE workflow_version ADD CONSTRAINT workflow_version_record_origin_check CHECK (
    record_origin IN ('teaching_simulation', 'builtin_pipeline')
);

ALTER TABLE analysis_run DROP CONSTRAINT IF EXISTS analysis_run_record_origin_check;
ALTER TABLE analysis_run ADD CONSTRAINT analysis_run_record_origin_check CHECK (
    record_origin IN ('teaching_simulation', 'local_pipeline')
);

ALTER TABLE qc_measurement DROP CONSTRAINT IF EXISTS qc_measurement_record_origin_check;
ALTER TABLE qc_measurement ADD CONSTRAINT qc_measurement_record_origin_check CHECK (
    record_origin IN ('public_ena', 'teaching_simulation', 'local_pipeline')
);

-- A run executed by a built-in pipeline must use a built-in workflow version,
-- and a simulated run must use a simulated one.
CREATE OR REPLACE FUNCTION validate_run_origin()
RETURNS TRIGGER AS $$
DECLARE
    workflow_origin TEXT;
BEGIN
    SELECT record_origin INTO workflow_origin
    FROM workflow_version WHERE workflow_version_id = NEW.workflow_version_id;
    IF (NEW.record_origin = 'local_pipeline') <> (workflow_origin = 'builtin_pipeline') THEN
        RAISE EXCEPTION 'run origin % does not match workflow origin %', NEW.record_origin, workflow_origin;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS analysis_run_origin_valid ON analysis_run;
CREATE TRIGGER analysis_run_origin_valid
BEFORE INSERT OR UPDATE OF record_origin, workflow_version_id ON analysis_run
FOR EACH ROW EXECUTE FUNCTION validate_run_origin();

CREATE INDEX IF NOT EXISTS idx_data_file_uploaded_by ON data_file(uploaded_by, created_at DESC)
    WHERE uploaded_by IS NOT NULL;
