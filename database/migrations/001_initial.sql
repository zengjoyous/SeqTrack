CREATE TABLE app_user (
    user_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username TEXT NOT NULL UNIQUE CHECK (username ~ '^[a-z][a-z0-9_]{2,31}$'),
    display_name TEXT NOT NULL CHECK (length(trim(display_name)) > 0),
    password_hash TEXT NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE project (
    project_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    accession TEXT NOT NULL UNIQUE CHECK (accession ~ '^PRJ[A-Z]{2}[0-9]+$'),
    title TEXT NOT NULL CHECK (length(trim(title)) > 0),
    description TEXT,
    record_origin TEXT NOT NULL DEFAULT 'public_ena'
        CHECK (record_origin IN ('public_ena', 'teaching_simulation')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE project_membership (
    project_id BIGINT NOT NULL REFERENCES project(project_id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES app_user(user_id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('viewer', 'maintainer')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, user_id)
);

CREATE TABLE sample (
    sample_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    external_namespace TEXT NOT NULL DEFAULT 'ENA'
        CHECK (external_namespace IN ('ENA', 'LOCAL')),
    external_accession TEXT NOT NULL CHECK (length(trim(external_accession)) > 0),
    sample_alias TEXT,
    sample_title TEXT,
    scientific_name TEXT NOT NULL,
    tax_id INTEGER NOT NULL CHECK (tax_id > 0),
    collection_date TEXT,
    country TEXT,
    qc_status TEXT NOT NULL DEFAULT 'not_assessed'
        CHECK (qc_status IN ('not_assessed', 'passed', 'failed')),
    qc_record_origin TEXT NOT NULL DEFAULT 'not_assessed'
        CHECK (qc_record_origin IN ('not_assessed', 'teaching_simulation')),
    record_origin TEXT NOT NULL
        CHECK (record_origin IN ('public_ena', 'teaching_simulation')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (external_namespace, external_accession),
    CHECK (
        (qc_status = 'not_assessed' AND qc_record_origin = 'not_assessed')
        OR (qc_status <> 'not_assessed' AND qc_record_origin = 'teaching_simulation')
    )
);

CREATE TABLE project_sample (
    project_id BIGINT NOT NULL REFERENCES project(project_id) ON DELETE CASCADE,
    sample_id BIGINT NOT NULL REFERENCES sample(sample_id) ON DELETE RESTRICT,
    added_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, sample_id)
);

CREATE TABLE library_prep (
    library_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sample_id BIGINT NOT NULL REFERENCES sample(sample_id) ON DELETE RESTRICT,
    experiment_accession TEXT NOT NULL UNIQUE,
    library_strategy TEXT NOT NULL,
    library_layout TEXT NOT NULL CHECK (library_layout IN ('SINGLE', 'PAIRED')),
    record_origin TEXT NOT NULL
        CHECK (record_origin IN ('public_ena', 'teaching_simulation')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE sequencing_run (
    sequencing_run_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    library_id BIGINT NOT NULL REFERENCES library_prep(library_id) ON DELETE RESTRICT,
    run_accession TEXT NOT NULL UNIQUE,
    instrument_platform TEXT,
    instrument_model TEXT,
    first_public DATE,
    status TEXT NOT NULL DEFAULT 'completed'
        CHECK (status IN ('planned', 'running', 'completed', 'failed')),
    record_origin TEXT NOT NULL
        CHECK (record_origin IN ('public_ena', 'teaching_simulation')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE data_file (
    file_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    file_name TEXT NOT NULL CHECK (length(trim(file_name)) > 0),
    storage_uri TEXT NOT NULL UNIQUE CHECK (length(trim(storage_uri)) > 0),
    file_format TEXT NOT NULL
        CHECK (file_format IN ('FASTQ', 'BAM', 'CRAM', 'VCF', 'TSV', 'HTML', 'TXT', 'JSON', 'OTHER')),
    size_bytes BIGINT CHECK (size_bytes IS NULL OR size_bytes >= 0),
    checksum_algorithm TEXT CHECK (checksum_algorithm IN ('MD5', 'SHA256')),
    checksum_value TEXT,
    is_remote BOOLEAN NOT NULL,
    record_origin TEXT NOT NULL
        CHECK (record_origin IN ('public_ena', 'teaching_simulation')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (
        (checksum_algorithm IS NULL AND checksum_value IS NULL)
        OR (checksum_algorithm = 'MD5' AND checksum_value ~ '^[0-9A-Fa-f]{32}$')
        OR (checksum_algorithm = 'SHA256' AND checksum_value ~ '^[0-9A-Fa-f]{64}$')
    ),
    CHECK ((is_remote AND record_origin = 'public_ena') OR (NOT is_remote))
);

CREATE TABLE file_sample (
    file_id BIGINT NOT NULL REFERENCES data_file(file_id) ON DELETE RESTRICT,
    sample_id BIGINT NOT NULL REFERENCES sample(sample_id) ON DELETE RESTRICT,
    PRIMARY KEY (file_id, sample_id)
);

CREATE TABLE workflow_version (
    workflow_version_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    workflow_name TEXT NOT NULL CHECK (length(trim(workflow_name)) > 0),
    version TEXT NOT NULL CHECK (version ~ '^[0-9]+\.[0-9]+\.[0-9]+$'),
    container_image TEXT NOT NULL CHECK (length(trim(container_image)) > 0),
    container_digest TEXT CHECK (container_digest IS NULL OR container_digest ~ '^sha256:[0-9a-f]{64}$'),
    definition_json JSONB NOT NULL CHECK (jsonb_typeof(definition_json) = 'object'),
    definition_checksum TEXT NOT NULL CHECK (definition_checksum ~ '^[0-9a-f]{64}$'),
    record_origin TEXT NOT NULL DEFAULT 'teaching_simulation'
        CHECK (record_origin = 'teaching_simulation'),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (workflow_name, version),
    UNIQUE (definition_checksum)
);

CREATE TABLE analysis_run (
    analysis_run_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id BIGINT NOT NULL,
    sample_id BIGINT NOT NULL,
    run_label TEXT NOT NULL CHECK (length(trim(run_label)) > 0),
    workflow_version_id BIGINT NOT NULL REFERENCES workflow_version(workflow_version_id) ON DELETE RESTRICT,
    record_origin TEXT NOT NULL DEFAULT 'teaching_simulation'
        CHECK (record_origin = 'teaching_simulation'),
    parameters JSONB NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(parameters) = 'object'),
    status TEXT NOT NULL DEFAULT 'created'
        CHECK (status IN ('created', 'running', 'succeeded', 'failed')),
    created_by BIGINT NOT NULL REFERENCES app_user(user_id) ON DELETE RESTRICT,
    retry_of_run_id BIGINT REFERENCES analysis_run(analysis_run_id) ON DELETE RESTRICT,
    failure_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    row_version INTEGER NOT NULL DEFAULT 1 CHECK (row_version > 0),
    FOREIGN KEY (project_id, sample_id) REFERENCES project_sample(project_id, sample_id) ON DELETE RESTRICT,
    UNIQUE (project_id, run_label),
    CHECK (retry_of_run_id IS NULL OR retry_of_run_id <> analysis_run_id),
    CHECK (
        (status = 'created' AND started_at IS NULL AND finished_at IS NULL AND failure_reason IS NULL)
        OR (status = 'running' AND started_at IS NOT NULL AND finished_at IS NULL AND failure_reason IS NULL)
        OR (status = 'succeeded' AND started_at IS NOT NULL AND finished_at IS NOT NULL AND failure_reason IS NULL)
        OR (status = 'failed' AND started_at IS NOT NULL AND finished_at IS NOT NULL AND length(trim(failure_reason)) > 0)
    )
);

CREATE TABLE run_input (
    analysis_run_id BIGINT NOT NULL REFERENCES analysis_run(analysis_run_id) ON DELETE RESTRICT,
    file_id BIGINT NOT NULL REFERENCES data_file(file_id) ON DELETE RESTRICT,
    input_role TEXT NOT NULL CHECK (length(trim(input_role)) > 0),
    PRIMARY KEY (analysis_run_id, file_id)
);

CREATE TABLE run_output (
    analysis_run_id BIGINT NOT NULL REFERENCES analysis_run(analysis_run_id) ON DELETE RESTRICT,
    file_id BIGINT NOT NULL REFERENCES data_file(file_id) ON DELETE RESTRICT,
    output_role TEXT NOT NULL CHECK (length(trim(output_role)) > 0),
    is_required BOOLEAN NOT NULL DEFAULT TRUE,
    PRIMARY KEY (analysis_run_id, file_id)
);

CREATE TABLE status_event (
    status_event_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    analysis_run_id BIGINT NOT NULL REFERENCES analysis_run(analysis_run_id) ON DELETE RESTRICT,
    from_status TEXT CHECK (from_status IN ('created', 'running', 'succeeded', 'failed')),
    to_status TEXT NOT NULL CHECK (to_status IN ('created', 'running', 'succeeded', 'failed')),
    actor_id BIGINT NOT NULL REFERENCES app_user(user_id) ON DELETE RESTRICT,
    event_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    note TEXT,
    CHECK (
        (from_status IS NULL AND to_status = 'created')
        OR (from_status IS NOT NULL AND from_status <> to_status)
    )
);

CREATE TABLE qc_measurement (
    qc_measurement_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sample_id BIGINT REFERENCES sample(sample_id) ON DELETE RESTRICT,
    sequencing_run_id BIGINT REFERENCES sequencing_run(sequencing_run_id) ON DELETE RESTRICT,
    analysis_run_id BIGINT REFERENCES analysis_run(analysis_run_id) ON DELETE RESTRICT,
    metric_name TEXT NOT NULL CHECK (length(trim(metric_name)) > 0),
    metric_value NUMERIC NOT NULL,
    unit TEXT NOT NULL CHECK (length(trim(unit)) > 0),
    qc_status TEXT NOT NULL CHECK (qc_status IN ('passed', 'failed', 'warning')),
    measured_by BIGINT NOT NULL REFERENCES app_user(user_id) ON DELETE RESTRICT,
    measured_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    record_origin TEXT NOT NULL DEFAULT 'teaching_simulation'
        CHECK (record_origin IN ('public_ena', 'teaching_simulation')),
    CHECK (num_nonnulls(sample_id, sequencing_run_id, analysis_run_id) = 1)
);

CREATE TABLE import_batch (
    import_batch_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_name TEXT NOT NULL,
    request_urls JSONB NOT NULL CHECK (jsonb_typeof(request_urls) = 'object'),
    accessed_at TIMESTAMPTZ NOT NULL,
    release_version TEXT,
    raw_sha256 TEXT NOT NULL CHECK (raw_sha256 ~ '^[0-9a-f]{64}$'),
    subset_sha256 TEXT NOT NULL CHECK (subset_sha256 ~ '^[0-9a-f]{64}$'),
    input_count INTEGER NOT NULL CHECK (input_count >= 0),
    inserted_count INTEGER NOT NULL DEFAULT 0 CHECK (inserted_count >= 0),
    duplicate_count INTEGER NOT NULL DEFAULT 0 CHECK (duplicate_count >= 0),
    updated_count INTEGER NOT NULL DEFAULT 0 CHECK (updated_count >= 0),
    rejected_count INTEGER NOT NULL DEFAULT 0 CHECK (rejected_count >= 0),
    status TEXT NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE import_rejection (
    import_rejection_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    import_batch_id BIGINT NOT NULL REFERENCES import_batch(import_batch_id) ON DELETE CASCADE,
    record_identifier TEXT,
    reason TEXT NOT NULL,
    raw_record JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_membership_user ON project_membership(user_id, project_id);
CREATE INDEX idx_project_sample_sample ON project_sample(sample_id, project_id);
CREATE INDEX idx_sample_qc ON sample(qc_status, scientific_name);
CREATE INDEX idx_library_sample ON library_prep(sample_id);
CREATE INDEX idx_sequencing_library ON sequencing_run(library_id);
CREATE INDEX idx_file_sample_sample ON file_sample(sample_id, file_id);
CREATE INDEX idx_analysis_project_status ON analysis_run(project_id, status, created_at DESC);
CREATE INDEX idx_analysis_sample_status ON analysis_run(sample_id, status, created_at DESC);
CREATE INDEX idx_analysis_workflow ON analysis_run(workflow_version_id, project_id);
CREATE INDEX idx_analysis_retry ON analysis_run(retry_of_run_id);
CREATE INDEX idx_run_input_file ON run_input(file_id, analysis_run_id);
CREATE INDEX idx_run_output_file ON run_output(file_id, analysis_run_id);
CREATE INDEX idx_status_event_run ON status_event(analysis_run_id, event_at, status_event_id);
CREATE INDEX idx_qc_sample ON qc_measurement(sample_id, measured_at DESC);
CREATE INDEX idx_qc_analysis ON qc_measurement(analysis_run_id, measured_at DESC);
CREATE INDEX idx_import_batch_created ON import_batch(created_at DESC);

CREATE OR REPLACE FUNCTION protect_used_workflow_version()
RETURNS TRIGGER AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM analysis_run WHERE workflow_version_id = OLD.workflow_version_id) THEN
        RAISE EXCEPTION 'workflow version is already used and immutable';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER workflow_version_immutable
BEFORE UPDATE OR DELETE ON workflow_version
FOR EACH ROW EXECUTE FUNCTION protect_used_workflow_version();

CREATE OR REPLACE FUNCTION validate_analysis_transition()
RETURNS TRIGGER AS $$
BEGIN
    IF NOT (
        (OLD.status = 'created' AND NEW.status = 'running')
        OR (OLD.status = 'running' AND NEW.status IN ('succeeded', 'failed'))
    ) THEN
        RAISE EXCEPTION 'invalid analysis state transition: % -> %', OLD.status, NEW.status;
    END IF;
    IF NEW.status = 'succeeded' AND NOT EXISTS (
        SELECT 1 FROM run_output WHERE analysis_run_id = NEW.analysis_run_id AND is_required
    ) THEN
        RAISE EXCEPTION 'successful analysis requires at least one required output';
    END IF;
    NEW.row_version = OLD.row_version + 1;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER analysis_run_valid_transition
BEFORE UPDATE OF status ON analysis_run
FOR EACH ROW EXECUTE FUNCTION validate_analysis_transition();

CREATE OR REPLACE FUNCTION protect_output_history()
RETURNS TRIGGER AS $$
DECLARE
    current_status TEXT;
BEGIN
    SELECT status INTO current_status FROM analysis_run WHERE analysis_run_id = OLD.analysis_run_id;
    IF current_status IN ('succeeded', 'failed') THEN
        RAISE EXCEPTION 'outputs of a terminal analysis run are immutable';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER run_output_history_immutable
BEFORE UPDATE OR DELETE ON run_output
FOR EACH ROW EXECUTE FUNCTION protect_output_history();

CREATE OR REPLACE FUNCTION reject_history_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION '% history is append-only', TG_TABLE_NAME;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER status_event_append_only
BEFORE UPDATE OR DELETE ON status_event
FOR EACH ROW EXECUTE FUNCTION reject_history_mutation();

CREATE OR REPLACE FUNCTION validate_run_file_sample()
RETURNS TRIGGER AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM analysis_run ar
        JOIN file_sample fs ON fs.sample_id = ar.sample_id
        WHERE ar.analysis_run_id = NEW.analysis_run_id AND fs.file_id = NEW.file_id
    ) THEN
        RAISE EXCEPTION 'run file must be linked to the analysis sample';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER run_input_sample_valid
BEFORE INSERT ON run_input
FOR EACH ROW EXECUTE FUNCTION validate_run_file_sample();

CREATE TRIGGER run_output_sample_valid
BEFORE INSERT ON run_output
FOR EACH ROW EXECUTE FUNCTION validate_run_file_sample();

CREATE OR REPLACE FUNCTION validate_retry_parent()
RETURNS TRIGGER AS $$
DECLARE
    parent_status TEXT;
BEGIN
    IF NEW.retry_of_run_id IS NOT NULL THEN
        SELECT status INTO parent_status FROM analysis_run WHERE analysis_run_id = NEW.retry_of_run_id;
        IF parent_status IS DISTINCT FROM 'failed' THEN
            RAISE EXCEPTION 'retry parent must be a failed analysis run';
        END IF;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER analysis_retry_parent_valid
BEFORE INSERT OR UPDATE OF retry_of_run_id ON analysis_run
FOR EACH ROW EXECUTE FUNCTION validate_retry_parent();

CREATE VIEW project_sample_summary AS
SELECT
    p.project_id,
    p.accession,
    p.title,
    COUNT(DISTINCT ps.sample_id) AS sample_count,
    COUNT(DISTINCT ps.sample_id) FILTER (WHERE s.qc_status = 'passed') AS qc_passed_count,
    COUNT(DISTINCT ps.sample_id) FILTER (WHERE s.qc_status = 'failed') AS qc_failed_count,
    COUNT(DISTINCT fs.file_id) AS file_count,
    COUNT(DISTINCT ar.analysis_run_id) AS analysis_run_count
FROM project p
JOIN project_sample ps ON ps.project_id = p.project_id
JOIN sample s ON s.sample_id = ps.sample_id
LEFT JOIN file_sample fs ON fs.sample_id = ps.sample_id
LEFT JOIN analysis_run ar ON ar.project_id = p.project_id AND ar.sample_id = ps.sample_id
GROUP BY p.project_id, p.accession, p.title;

CREATE VIEW workflow_run_summary AS
SELECT
    p.project_id,
    p.accession AS project_accession,
    w.workflow_version_id,
    w.workflow_name,
    w.version,
    COUNT(ar.analysis_run_id) AS run_count,
    COUNT(ar.analysis_run_id) FILTER (WHERE ar.status = 'succeeded') AS succeeded_count,
    COUNT(ar.analysis_run_id) FILTER (WHERE ar.status = 'failed') AS failed_count,
    ROUND(
        100.0 * COUNT(ar.analysis_run_id) FILTER (WHERE ar.status = 'succeeded')
        / NULLIF(COUNT(ar.analysis_run_id), 0),
        1
    ) AS success_rate_percent
FROM workflow_version w
CROSS JOIN project p
LEFT JOIN analysis_run ar
    ON ar.workflow_version_id = w.workflow_version_id AND ar.project_id = p.project_id
GROUP BY p.project_id, p.accession, w.workflow_version_id, w.workflow_name, w.version;
