"""Current weather from OpenWeatherMap. Needs secret `weather_api_key`."""

from typing import Literal

import httpx2
from pydantic import Field

from app.models.common import Model
from app.tools.base import register

_API_URL = "https://api.openweathermap.org/data/2.5/weather"


class WeatherInput(Model):
    location: str = Field(description="City name, optionally 'City,CountryCode', e.g. London,GB")
    units: Literal["metric", "imperial"] = Field(
        default="metric", description="Temperature units: metric (Celsius) or imperial (Fahrenheit)"
    )


class WeatherOutput(Model):
    location_name: str
    temperature: float = Field(description="In the unit given by `units`.")
    feels_like: float = Field(description="In the unit given by `units`.")
    humidity: int = Field(description="Percent.")
    condition: str = Field(description="Short category, e.g. 'Clear', 'Rain'.")
    description: str = Field(description="Human-readable detail, e.g. 'light rain'.")
    wind_speed: float = Field(description="Meters/sec for metric, miles/hour for imperial.")
    units: Literal["metric", "imperial"]


class WeatherTool:
    name = "weather"

    async def run(self, inputs: dict, secrets: dict[str, str]) -> dict:
        data = WeatherInput.model_validate(inputs)
        async with httpx2.AsyncClient(timeout=10) as client:
            resp = await client.get(
                _API_URL,
                params={"q": data.location, "appid": secrets["weather_api_key"], "units": data.units},
            )
            resp.raise_for_status()
            body = resp.json()

        return WeatherOutput(
            location_name=body["name"],
            temperature=body["main"]["temp"],
            feels_like=body["main"]["feels_like"],
            humidity=body["main"]["humidity"],
            condition=body["weather"][0]["main"],
            description=body["weather"][0]["description"],
            wind_speed=body["wind"]["speed"],
            units=data.units,
        ).model_dump()


register(WeatherTool())
