import requests
from dataclasses import dataclass

SEARCH_URL = "https://geocoding-api.open-meteo.com/v1/search"
TIMEOUT_SECONDS = 10


@dataclass(frozen=True)
class Place:
    name: str
    region: str
    country: str
    latitude: float
    longitude: float

    @property
    def label(self) -> str:
        return ", ".join(
            part for part in (self.name, self.region, self.country) if part
        )


def search_places(query: str, limit: int = 5) -> list[Place]:
    response = requests.get(
        SEARCH_URL,
        params={"name": query, "count": limit, "language": "en", "format": "json"},
        timeout=TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return [
        Place(
            name=result.get("name", ""),
            region=result.get("admin1", ""),
            country=result.get("country", ""),
            latitude=result["latitude"],
            longitude=result["longitude"],
        )
        for result in response.json().get("results", [])
    ]
