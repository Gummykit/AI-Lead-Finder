"""Real geocoding via the Google Places API (Text Search), reusing the
same GOOGLE_PLACES_API_KEY already used for vendor/organization discovery
-- no separate Geocoding API/billing needed. Falls back to the mock
lookup table (app/mock_data/geocode.py) on failure or an empty result.
"""
import httpx

PLACES_SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"


def geocode_live(location_text: str, api_key: str) -> tuple[float, float] | None:
    try:
        response = httpx.post(
            PLACES_SEARCH_URL,
            headers={
                "Content-Type": "application/json",
                "X-Goog-Api-Key": api_key,
                "X-Goog-FieldMask": "places.location",
            },
            json={"textQuery": location_text, "maxResultCount": 1},
            timeout=10.0,
        )
        response.raise_for_status()
        data = response.json()
    except Exception:
        return None

    places = data.get("places") or []
    if not places:
        return None

    location = places[0].get("location") or {}
    lat, lng = location.get("latitude"), location.get("longitude")
    if lat is None or lng is None:
        return None
    return (lat, lng)
