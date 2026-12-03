-- SPDX-License-Identifier: Apache-2.0
-- Install in the target database as a dedicated administrator.
-- Explicit grants shown in the runbook are required after installation.
BEGIN;
CREATE SCHEMA authority_reconcile;
REVOKE ALL ON SCHEMA authority_reconcile FROM PUBLIC;

CREATE TABLE authority_reconcile.intent (
  scope text, grant_name text, generation text, operation text, epoch text NOT NULL,
  target_role name NOT NULL, target_db name NOT NULL, backend_pid integer NOT NULL,
  backend_start timestamptz NOT NULL, enabled boolean NOT NULL DEFAULT false,
  PRIMARY KEY (scope, grant_name, generation, operation)
);
CREATE TABLE authority_reconcile.requests (
  request_id uuid PRIMARY KEY, accepted_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE FUNCTION authority_reconcile.terminate(
  p_scope text, p_grant text, p_generation text, p_operation text, p_epoch text,
  p_instance text, p_pid integer, p_start timestamptz, p_role name, p_db name,
  p_request uuid
) RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog
AS $function$
BEGIN
  PERFORM pg_advisory_xact_lock(1788905194, 1);
  PERFORM pg_stat_clear_snapshot();
  IF p_instance IS DISTINCT FROM (
    SELECT system_identifier::text || '/' || extract(epoch FROM pg_postmaster_start_time())::text
    FROM pg_control_system()
  ) OR NOT EXISTS (
    SELECT 1 FROM authority_reconcile.intent AS i
    WHERE (i.scope, i.grant_name, i.generation, i.operation, i.epoch, i.target_role, i.target_db)
        = (p_scope, p_grant, p_generation, p_operation, p_epoch, p_role, p_db)
        AND i.backend_pid = p_pid AND i.backend_start = p_start AND i.enabled
    FOR SHARE
  ) THEN
    RETURN 'rejected';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_stat_activity
    WHERE pid = p_pid AND backend_start = p_start AND usename = p_role AND datname = p_db
      AND backend_type = 'client backend' AND pid <> pg_backend_pid()
  ) THEN
    RETURN 'rejected';
  END IF;
  INSERT INTO authority_reconcile.requests(request_id) VALUES (p_request) ON CONFLICT DO NOTHING;
  IF NOT FOUND THEN
    RETURN 'rejected';
  END IF;
  IF pg_terminate_backend(p_pid, 0) THEN
    RETURN 'accepted';
  END IF;
  RETURN 'rejected';
END
$function$;
REVOKE ALL ON FUNCTION authority_reconcile.terminate(text,text,text,text,text,text,integer,timestamptz,name,name,uuid) FROM PUBLIC;
COMMIT;
