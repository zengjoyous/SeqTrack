-- 005: two-level roles.
--   System level (app_user.system_role): admin creates/deactivates accounts and may manage
--   any project's members; member has no system privileges.
--   Project level (project_membership.role): owner > maintainer > viewer.
--   owner reviews results and manages the project's members; maintainer writes data;
--   viewer reads.
-- All changes add columns or widen checks, so existing rows stay valid.

ALTER TABLE app_user
    ADD COLUMN system_role TEXT NOT NULL DEFAULT 'member'
        CONSTRAINT app_user_system_role_check CHECK (system_role IN ('admin', 'member')),
    ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT now();

ALTER TABLE project_membership DROP CONSTRAINT project_membership_role_check;
ALTER TABLE project_membership
    ADD CONSTRAINT project_membership_role_check CHECK (role IN ('viewer', 'maintainer', 'owner')),
    ADD COLUMN granted_by BIGINT REFERENCES app_user(user_id) ON DELETE SET NULL,
    ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT now();

-- A project that has an owner must keep at least one. Cascading deletes of the project
-- itself are allowed (the project row is already gone when they run).
CREATE FUNCTION protect_last_owner() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.role = 'owner'
       AND (TG_OP = 'DELETE' OR NEW.role <> 'owner')
       AND EXISTS (SELECT 1 FROM project WHERE project_id = OLD.project_id)
       AND NOT EXISTS (
           SELECT 1 FROM project_membership
           WHERE project_id = OLD.project_id AND user_id <> OLD.user_id AND role = 'owner'
       ) THEN
        RAISE EXCEPTION 'project % must keep at least one owner', OLD.project_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN COALESCE(NEW, OLD);
END;
$$;

CREATE TRIGGER project_membership_keep_owner
    BEFORE UPDATE OF role OR DELETE ON project_membership
    FOR EACH ROW EXECUTE FUNCTION protect_last_owner();

CREATE INDEX idx_membership_project_role ON project_membership(project_id, role);
