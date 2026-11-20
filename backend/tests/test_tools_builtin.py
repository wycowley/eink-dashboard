import httpx2
import pytest
from pydantic import ValidationError

from app.tools import base
from app.tools.builtin.weather import WeatherTool

FAKE_RESPONSE = {
    "name": "London",
    "main": {"temp": 15.2, "feels_like": 14.8, "humidity": 70},
    "weather": [{"main": "Clouds", "description": "overcast clouds"}],
    "wind": {"speed": 3.1},
}


def test_weather_is_registered():
    tool = base.get("weather")
    assert tool is not None
    assert tool.name == "weather"


async def test_weather_run_calls_openweathermap_and_maps_output(monkeypatch):
    captured = {}

    async def fake_get(self, url, params=None, **kwargs):
        captured["url"] = url
        captured["params"] = params
        return httpx2.Response(200, json=FAKE_RESPONSE, request=httpx2.Request("GET", url))

    monkeypatch.setattr(httpx2.AsyncClient, "get", fake_get)

    output = await WeatherTool().run({"location": "London,GB"}, {"weather_api_key": "secret"})

    assert captured["url"] == "https://api.openweathermap.org/data/2.5/weather"
    assert captured["params"] == {"q": "London,GB", "appid": "secret", "units": "metric"}
    assert output == {
        "location_name": "London",
        "temperature": 15.2,
        "feels_like": 14.8,
        "humidity": 70,
        "condition": "Clouds",
        "description": "overcast clouds",
        "wind_speed": 3.1,
        "units": "metric",
    }


async def test_weather_rejects_bad_units():
    with pytest.raises(ValidationError):
        await WeatherTool().run({"location": "London", "units": "kelvin"}, {"weather_api_key": "x"})


async def test_weather_raises_on_http_error(monkeypatch):
    async def fake_get(self, url, params=None, **kwargs):
        return httpx2.Response(401, json={"message": "Invalid API key"}, request=httpx2.Request("GET", url))

    monkeypatch.setattr(httpx2.AsyncClient, "get", fake_get)

    with pytest.raises(httpx2.HTTPStatusError):
        await WeatherTool().run({"location": "London"}, {"weather_api_key": "bad"})
