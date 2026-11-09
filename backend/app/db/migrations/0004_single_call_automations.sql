-- steps list → single tool/inputs/output_key (keeps the first step).

ALTER TABLE automations ADD COLUMN tool TEXT NOT NULL DEFAULT '';
ALTER TABLE automations ADD COLUMN inputs TEXT NOT NULL DEFAULT '{}';
ALTER TABLE automations ADD COLUMN output_key TEXT NOT NULL DEFAULT '';

UPDATE automations SET
    tool = COALESCE(json_extract(steps, '$[0].tool'), ''),
    inputs = COALESCE(json_extract(steps, '$[0].inputs'), '{}'),
    output_key = COALESCE(json_extract(steps, '$[0].output_key'), 'automation.' || id);

ALTER TABLE automations DROP COLUMN steps;
