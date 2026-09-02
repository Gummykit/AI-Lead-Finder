"""Mock DiscoverySource implementations.

Each stands in for a real integration (Google Places, Yelp, Tavily) and
implements the same `DiscoverySource` protocol shape, so a real adapter
can be swapped in later without touching the pipeline that calls it.
"""
from app.discovery.base import RawHit, SearchStrategy
from app.mock_data.generators import generate_raw_hits


class MockDiscoverySource:
    def __init__(self, name: str, lead_type: str, center: tuple[float, float], radius_miles: float):
        self.name = name
        self._lead_type = lead_type
        self._center = center
        self._radius_miles = radius_miles

    def search(self, strategy: SearchStrategy, *, rng) -> list[RawHit]:
        return generate_raw_hits(strategy, self._lead_type, self._center, self._radius_miles, rng)


def build_source(name: str, lead_type: str, center: tuple[float, float], radius_miles: float) -> MockDiscoverySource:
    return MockDiscoverySource(name, lead_type, center, radius_miles)
