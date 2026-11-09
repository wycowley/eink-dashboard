-- Seed the `llm_transform` builtin tool row (code: app/tools/builtin/llm_transform.py).

INSERT INTO namespaces (id, name, description, created_at, updated_at)
VALUES (
    'llm', 'llm', 'Language model transformations: summarize, rewrite, classify or extract from data.',
    strftime('%Y-%m-%dT%H:%M:%fZ', 'now'), strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
);

INSERT INTO tools (id, name, description, kind, namespace_id, input_schema,
                    output_schema, secrets, connection_id, config, created_at, updated_at)
VALUES (
    'llm_transform', 'llm_transform',
    'Run an LLM over any data with a prompt and return plain text, optionally limited to max_chars. No tools or web access. Put it in an on_change automation that reads the raw data with {"$state": key} so it only runs when the data changes.',
    'builtin', 'llm',
    '{"additionalProperties":false,"properties":{"prompt":{"description":"What to do with `data`, e.g. ''Summarize each email in one short sentence.''","minLength":1,"title":"Prompt","type":"string"},"data":{"default":null,"description":"Any JSON value to transform, usually a state reference like {\"$state\": \"email.latest\"}.","title":"Data"},"max_chars":{"anyOf":[{"minimum":1,"type":"integer"},{"type":"null"}],"default":null,"description":"Maximum length of the output in characters (enforced).","title":"Max Chars"}},"required":["prompt"],"title":"LLMTransformInput","type":"object"}',
    '{"additionalProperties":false,"properties":{"text":{"title":"Text","type":"string"}},"required":["text"],"title":"LLMTransformOutput","type":"object"}',
    '["openai_api_key"]', NULL, '{}',
    strftime('%Y-%m-%dT%H:%M:%fZ', 'now'), strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
);
