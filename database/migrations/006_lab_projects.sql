-- 006: projects created inside the lab.
--   System role 'pi' (principal investigator) may create projects, like 'admin'.
--   A lab project gets a lab accession (LAB-<year>-<nnn>) instead of an ENA one,
--   records who created it, and its creator becomes its first owner (done by the API
--   in the same transaction).
-- Existing rows stay valid: ENA projects keep record_origin 'public_ena' and no creator.

ALTER TABLE app_user DROP CONSTRAINT app_user_system_role_check;
ALTER TABLE app_user ADD CONSTRAINT app_user_system_role_check
    CHECK (system_role IN ('admin', 'pi', 'member'));

ALTER TABLE project DROP CONSTRAINT IF EXISTS project_accession_check;
ALTER TABLE project DROP CONSTRAINT IF EXISTS project_record_origin_check;
ALTER TABLE project
    ADD COLUMN created_by BIGINT REFERENCES app_user(user_id) ON DELETE RESTRICT,
    ADD CONSTRAINT project_record_origin_check
        CHECK (record_origin IN ('public_ena', 'teaching_simulation', 'lab_project')),
    ADD CONSTRAINT project_accession_check CHECK (
        (record_origin = 'lab_project' AND accession ~ '^LAB-[0-9]{4}-[0-9]{3}$')
        OR (record_origin <> 'lab_project' AND accession ~ '^PRJ[A-Z]{2}[0-9]+$')
    ),
    ADD CONSTRAINT project_creator_matches_origin CHECK (
        (record_origin = 'lab_project') = (created_by IS NOT NULL)
    );

CREATE INDEX idx_project_created_by ON project(created_by) WHERE created_by IS NOT NULL;
