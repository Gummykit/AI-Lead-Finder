"""Real Google Places API (New) integration.

Implements the same DiscoverySource protocol as the mock sources
(app/discovery/mock_sources.py) so it can be swapped in per lead_type
without touching the pipeline that calls it. Used for vendor and
organization discovery, where Places' structured business data (real
coordinates, phone, website, rating) is a better fit than a general web
search.
"""
import httpx

from app.discovery.base import RawHit, SearchStrategy

PLACES_SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
FIELD_MASK = ",".join([
    "places.id",
    "places.displayName",
    "places.formattedAddress",
    "places.location",
    "places.websiteUri",
    "places.internationalPhoneNumber",
    "places.rating",
    "places.userRatingCount",
    "places.primaryTypeDisplayName",
    "places.types",
])

MILES_TO_METERS = 1609.34
# Places API caps locationBias circle radius at 50km.
MAX_BIAS_RADIUS_METERS = 50_000.0


class GooglePlacesDiscoverySource:
    name = "google_places_live"

    def __init__(self, api_key: str, center: tuple[float, float], radius_miles: float):
        self._api_key = api_key
        self._center = center
        self._radius_miles = radius_miles

    def search(self, strategy: SearchStrategy, *, rng) -> list[RawHit]:
        radius_meters = min(self._radius_miles * MILES_TO_METERS, MAX_BIAS_RADIUS_METERS)

        response = httpx.post(
            PLACES_SEARCH_URL,
            headers={
                "Content-Type": "application/json",
                "X-Goog-Api-Key": self._api_key,
                "X-Goog-FieldMask": FIELD_MASK,
            },
            json={
                "textQuery": strategy.query,
                "locationBias": {
                    "circle": {
                        "center": {"latitude": self._center[0], "longitude": self._center[1]},
                        "radius": radius_meters,
                    }
                },
                "maxResultCount": 10,
            },
            timeout=15.0,
        )
        response.raise_for_status()
        data = response.json()

        hits = []
        for place in data.get("places", []):
            location = place.get("location") or {}
            hits.append(
                RawHit(
                    source_name=self.name,
                    external_id=place.get("id"),
                    source_url=place.get("websiteUri"),
                    raw_payload={
                        "name": (place.get("displayName") or {}).get("text"),
                        "address": place.get("formattedAddress"),
                        "lat": location.get("latitude"),
                        "lng": location.get("longitude"),
                        "website": place.get("websiteUri"),
                        "phone": place.get("internationalPhoneNumber"),
                        "rating": place.get("rating"),
                        "rating_count": place.get("userRatingCount"),
                        "category": (place.get("primaryTypeDisplayName") or {}).get("text"),
                        "types": place.get("types"),
                    },
                )
            )
        return hits
