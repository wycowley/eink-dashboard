-- Seed the `weather` builtin tool row (code: app/tools/builtin/weather.py).

INSERT INTO namespaces (id, name, description, created_at, updated_at)
VALUES (
    'weather', 'weather', 'Current weather conditions.',
    strftime('%Y-%m-%dT%H:%M:%fZ', 'now'), strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
);

INSERT INTO tools (id, name, description, kind, namespace_id, input_schema,
                    output_schema, secrets, connection_id, config, created_at, updated_at)
VALUES (
    'weather', 'weather', 'Get current weather conditions for a location.', 'builtin', 'weather',
    '{"type":"object","title":"WeatherInput","properties":{"location":{"type":"string","title":"Location","description":"City name, optionally ''City,CountryCode'', e.g. London,GB"},"units":{"type":"string","enum":["metric","imperial"],"title":"Units","default":"metric","description":"Temperature units: metric (Celsius) or imperial (Fahrenheit)"}},"required":["location"],"additionalProperties":false}',
    '{"type":"object","title":"WeatherOutput","properties":{"location_name":{"type":"string","title":"Location Name"},"temperature":{"type":"number","title":"Temperature","description":"In the unit given by `units`."},"feels_like":{"type":"number","title":"Feels Like","description":"In the unit given by `units`."},"humidity":{"type":"integer","title":"Humidity","description":"Percent."},"condition":{"type":"string","title":"Condition","description":"Short category, e.g. ''Clear'', ''Rain''."},"description":{"type":"string","title":"Description","description":"Human-readable detail, e.g. ''light rain''."},"wind_speed":{"type":"number","title":"Wind Speed","description":"Meters/sec for metric, miles/hour for imperial."},"units":{"type":"string","enum":["metric","imperial"],"title":"Units"}},"required":["location_name","temperature","feels_like","humidity","condition","description","wind_speed","units"],"additionalProperties":false}',
    '["weather_api_key"]', NULL, '{}',
    strftime('%Y-%m-%dT%H:%M:%fZ', 'now'), strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
);
