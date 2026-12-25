-- M8 Study Workspace DDL: isolated qihuang_study schema shared by PostgreSQL and Vastbase G100.
-- Safe to re-run: never drops existing study_note or study_note_audit data.
-- Keeps core release schemas untouched and uses portable SQL compatible with Vastbase G100.

CREATE SCHEMA IF NOT EXISTS qihuang_study;

CREATE TABLE IF NOT EXISTS qihuang_study.study_note (
    id VARCHAR(36) PRIMARY KEY,
    entity_id VARCHAR(200) NOT NULL,
    entity_label TEXT NOT NULL CHECK (length(trim(entity_label)) > 0),
    entity_type VARCHAR(40) NOT NULL CHECK (entity_type IN
        ('herb', 'formula', 'pattern', 'text', 'tcm_term', 'patent_medicine',
         'herbal_piece', 'icd11_code', 'medicinal_property')),
    related_entity_id VARCHAR(200),
    title VARCHAR(120) NOT NULL CHECK (length(trim(title)) BETWEEN 1 AND 120),
    tag VARCHAR(40) NOT NULL CHECK (tag IN
        ('配伍心得', '功效记忆', '易混鉴别', '疑难勘误', '其他')),
    content TEXT NOT NULL CHECK (length(trim(content)) BETWEEN 1 AND 10000),
    version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (related_entity_id IS NULL OR related_entity_id <> entity_id)
);

CREATE INDEX IF NOT EXISTS study_note_entity_updated_idx
    ON qihuang_study.study_note (entity_id, updated_at);

CREATE INDEX IF NOT EXISTS study_note_tag_updated_idx
    ON qihuang_study.study_note (tag, updated_at);

CREATE TABLE IF NOT EXISTS qihuang_study.study_note_audit (
    audit_id BIGSERIAL PRIMARY KEY,
    note_id VARCHAR(36) NOT NULL,
    entity_id VARCHAR(200) NOT NULL,
    action VARCHAR(16) NOT NULL CHECK (action IN ('INSERT', 'UPDATE', 'DELETE')),
    old_title VARCHAR(120),
    new_title VARCHAR(120),
    changed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK ((action = 'INSERT' AND old_title IS NULL AND new_title IS NOT NULL) OR
           (action = 'UPDATE' AND old_title IS NOT NULL AND new_title IS NOT NULL) OR
           (action = 'DELETE' AND old_title IS NOT NULL AND new_title IS NULL))
);

CREATE INDEX IF NOT EXISTS study_note_audit_changed_idx
    ON qihuang_study.study_note_audit (changed_at DESC, audit_id DESC);

CREATE INDEX IF NOT EXISTS study_note_audit_note_idx
    ON qihuang_study.study_note_audit (note_id, changed_at DESC, audit_id DESC);

CREATE OR REPLACE VIEW qihuang_study.v_study_tag_summary AS
SELECT tag,
       count(*) AS note_count,
       max(updated_at) AS last_updated_at
FROM qihuang_study.study_note
GROUP BY tag;

CREATE OR REPLACE FUNCTION qihuang_study.fn_study_note_touch()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = qihuang_study, pg_catalog
AS $$
BEGIN
    NEW.updated_at := CURRENT_TIMESTAMP;
    NEW.version := OLD.version + 1;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_study_note_touch ON qihuang_study.study_note;
CREATE TRIGGER trg_study_note_touch
BEFORE UPDATE ON qihuang_study.study_note
FOR EACH ROW
EXECUTE PROCEDURE qihuang_study.fn_study_note_touch();

CREATE OR REPLACE FUNCTION qihuang_study.fn_study_note_audit()
RETURNS TRIGGER
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = qihuang_study, pg_catalog
AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        INSERT INTO qihuang_study.study_note_audit (note_id, entity_id, action, old_title, new_title, changed_at)
        VALUES (NEW.id, NEW.entity_id, 'INSERT', NULL, NEW.title, CURRENT_TIMESTAMP);
        RETURN NEW;
    ELSIF TG_OP = 'UPDATE' THEN
        INSERT INTO qihuang_study.study_note_audit (note_id, entity_id, action, old_title, new_title, changed_at)
        VALUES (NEW.id, NEW.entity_id, 'UPDATE', OLD.title, NEW.title, CURRENT_TIMESTAMP);
        RETURN NEW;
    ELSIF TG_OP = 'DELETE' THEN
        INSERT INTO qihuang_study.study_note_audit (note_id, entity_id, action, old_title, new_title, changed_at)
        VALUES (OLD.id, OLD.entity_id, 'DELETE', OLD.title, NULL, CURRENT_TIMESTAMP);
        RETURN OLD;
    END IF;
    RETURN NULL;
END;
$$;

DROP TRIGGER IF EXISTS trg_study_note_audit ON qihuang_study.study_note;
CREATE TRIGGER trg_study_note_audit
AFTER INSERT OR UPDATE OR DELETE ON qihuang_study.study_note
FOR EACH ROW
EXECUTE PROCEDURE qihuang_study.fn_study_note_audit();

CREATE OR REPLACE PROCEDURE qihuang_study.sp_save_study_note(
    p_op VARCHAR(10),
    p_id VARCHAR(36),
    p_expected_version INTEGER,
    p_entity_id VARCHAR(200),
    p_entity_label TEXT,
    p_entity_type VARCHAR(40),
    p_related_entity_id VARCHAR(200),
    p_title VARCHAR(120),
    p_tag VARCHAR(40),
    p_content TEXT
)
LANGUAGE plpgsql
SET search_path = qihuang_study, pg_catalog
AS $$
DECLARE
    v_current_version INTEGER;
BEGIN
    IF p_op = 'INSERT' THEN
        INSERT INTO qihuang_study.study_note (
            id, entity_id, entity_label, entity_type, related_entity_id,
            title, tag, content, version, created_at, updated_at
        ) VALUES (
            p_id, p_entity_id, p_entity_label, p_entity_type, p_related_entity_id,
            p_title, p_tag, p_content, 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
        );
    ELSIF p_op = 'UPDATE' THEN
        SELECT version INTO v_current_version
        FROM qihuang_study.study_note
        WHERE id = p_id
        FOR UPDATE;

        IF NOT FOUND THEN
            RAISE EXCEPTION 'study note not found: %', p_id USING ERRCODE = 'P0002';
        END IF;

        IF v_current_version <> p_expected_version THEN
            RAISE EXCEPTION 'study note version conflict: expected %, got %', p_expected_version, v_current_version
                USING ERRCODE = 'P0001';
        END IF;

        UPDATE qihuang_study.study_note
        SET entity_id = p_entity_id,
            entity_label = p_entity_label,
            entity_type = p_entity_type,
            related_entity_id = p_related_entity_id,
            title = p_title,
            tag = p_tag,
            content = p_content
        WHERE id = p_id;
    ELSE
        RAISE EXCEPTION 'unsupported study operation: %', p_op USING ERRCODE = '22023';
    END IF;
END;
$$;
