from dataclasses import dataclass
from typing import Any, Protocol


@dataclass
class SearchStrategy:
    source: str
    query: str
    category: str


@dataclass
class RawHit:
    source_name: str
    external_id: str | None
    source_url: str | None
    raw_payload: dict[str, Any]


class DiscoverySource(Protocol):
    name: str

    def search(self, strategy: SearchStrategy, *, rng) -> list[RawHit]: ...
