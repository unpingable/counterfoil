-- SPDX-License-Identifier: Apache-2.0
-- Install as a dedicated owner in the database that enforces this operation.
BEGIN;
CREATE SCHEMA counterfoil_joint;
REVOKE ALL ON SCHEMA counterfoil_joint FROM PUBLIC;

CREATE TABLE counterfoil_joint.policy (
  binding jsonb PRIMARY KEY,
  executor name NOT NULL,
  observer name NOT NULL,
  states jsonb NOT NULL CHECK (jsonb_typeof(states) = 'object'),
  protected_value text NOT NULL
);
CREATE SEQUENCE counterfoil_joint.capture_sequence AS bigint NO CYCLE;

-- Returns the protected value only through a permitted path. Callers have no
-- direct access to either the value or the policy table.
CREATE FUNCTION counterfoil_joint.exercise(p_binding jsonb, p_path integer)
RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog
AS $function$
  SELECT p.protected_value
  FROM counterfoil_joint.policy AS p
  WHERE p.binding = p_binding AND p.executor = session_user
    AND p_path >= 0
    AND jsonb_array_length(p.binding->'paths'->p_path) > 0
    AND NOT EXISTS (
      SELECT 1 FROM jsonb_array_elements_text(p.binding->'paths'->p_path) AS g(name)
      WHERE p.states->g.name IS DISTINCT FROM 'true'::jsonb
    )
$function$;

CREATE FUNCTION counterfoil_joint.capture(p_binding jsonb)
RETURNS TABLE(sequence bigint, captured_at double precision, states jsonb)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog
AS $function$
DECLARE
  captured_states jsonb;
BEGIN
  -- A policy UPDATE or deletion must wait for this lock. All gate values
  -- come from the same row, and the row is still locked when time is read.
  SELECT p.states INTO captured_states
  FROM counterfoil_joint.policy AS p WHERE p.binding = p_binding AND p.observer = session_user FOR NO KEY UPDATE;
  IF NOT FOUND THEN
    RETURN;
  END IF;
  RETURN QUERY SELECT nextval('counterfoil_joint.capture_sequence'),
                      extract(epoch FROM clock_timestamp())::double precision,
                      captured_states;
END
$function$;

REVOKE ALL ON FUNCTION counterfoil_joint.exercise(jsonb,integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION counterfoil_joint.capture(jsonb) FROM PUBLIC;
COMMIT;
