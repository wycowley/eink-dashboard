-- The http tool kind is gone. Code tools replace them, and their automations report the missing tool.
DELETE FROM tools WHERE kind = 'http'
