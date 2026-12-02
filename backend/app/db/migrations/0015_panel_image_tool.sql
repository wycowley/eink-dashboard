-- Seed the `panel_image` builtin tool row (code: app/tools/builtin/panel_image.py).

INSERT INTO namespaces (id, name, description, created_at, updated_at)
VALUES ('images', 'images', 'Pictures prepared for the e-ink display.', strftime('%Y-%m-%dT%H:%M:%fZ', 'now'), strftime('%Y-%m-%dT%H:%M:%fZ', 'now'));

INSERT INTO tools (id, name, description, kind, namespace_id, input_schema,
                    output_schema, secrets, connection_id, config, created_at, updated_at)
VALUES (
    'panel_image', 'panel_image',
    'Fits a picture to a box on the e-ink panel and makes it black and white: a diagram, chart, screenshot or photo from another tool''s output (images as data: URLs) or an http(s) URL. Returns a PNG data: URL a widget shows with <img src>. No key needed.',
    'builtin', 'images',
    '{"additionalProperties":false,"properties":{"image":{"anyOf":[{"type":"string"},{"additionalProperties":true,"type":"object"}],"description":"The picture: a data: URL, an http(s) URL, or a tool''s whole output holding `image` or `images` (the first is used), usually from state: {\"$state\": \"lucid.board\"}.","title":"Image"},"width":{"default":800,"description":"Box width in pixels.","maximum":800,"minimum":8,"title":"Width","type":"integer"},"height":{"default":480,"description":"Box height in pixels.","maximum":480,"minimum":8,"title":"Height","type":"integer"},"fit":{"default":"contain","description":"contain: show all of it, with white space around. cover: fill the box, cutting off edges.","enum":["contain","cover"],"title":"Fit","type":"string"},"style":{"default":"drawing","description":"drawing: sharp black and white, for diagrams, charts, text and screenshots. photo: dithered dots, for photos and shading.","enum":["drawing","photo"],"title":"Style","type":"string"},"trim":{"default":true,"description":"Cut off empty white margins first.","title":"Trim","type":"boolean"}},"required":["image"],"title":"PanelImageInput","type":"object"}',
    '{"additionalProperties":false,"properties":{"image":{"description":"PNG data: URL, exactly width × height. Use as <img src=\"...\">.","title":"Image","type":"string"},"width":{"title":"Width","type":"integer"},"height":{"title":"Height","type":"integer"}},"required":["image","width","height"],"title":"PanelImageOutput","type":"object"}',
    '[]', NULL, '{}',
    strftime('%Y-%m-%dT%H:%M:%fZ', 'now'), strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
);
