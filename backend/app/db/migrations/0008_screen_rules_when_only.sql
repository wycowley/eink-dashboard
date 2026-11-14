-- Screen rules lose `days_of_week`; only `when` remains.

UPDATE screens SET rules = json_remove(rules, '$.days_of_week');

UPDATE agent_changes SET before = json_remove(before, '$.rules.days_of_week')
WHERE entity = 'screen' AND before IS NOT NULL;

UPDATE agent_changes SET after = json_remove(after, '$.rules.days_of_week')
WHERE entity = 'screen' AND after IS NOT NULL;
