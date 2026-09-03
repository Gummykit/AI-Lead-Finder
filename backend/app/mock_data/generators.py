"""Seeded, mocked stand-ins for the real agent pipeline.

Not literal static JSON: every function here takes the run's seeded
`random.Random` so the same mission inputs reproduce a similarly-shaped
result set while different missions genuinely vary. These implement the
`Agent`/`DiscoverySource` protocol shapes from app/agents/base.py and
app/discovery/base.py -- swapping in real Claude/Places/Yelp/Tavily
calls later means writing new classes against the same interfaces, not
touching the mission-run background task or routers.
"""
import math
import random
import re
from dataclasses import dataclass

from rapidfuzz import fuzz

from app.discovery.base import RawHit, SearchStrategy
from app.mock_data.business_name_bank import (
    DESCRIPTION_TEMPLATES,
    REGION_ADJECTIVES,
    TRAITS,
    category_bank,
    suffix_bank,
)
from app.mock_data.geocode import geocode

SOURCES_BY_LEAD_TYPE = {
    "vendor": ["google_places", "yelp", "tavily_mock"],
    "organization": ["tavily_mock", "google_places"],
    "event": ["tavily_mock", "eventbrite"],
}

SCORE_FACTORS = [
    ("product_category_fit", "Product / category fit", 0.25),
    ("geographic_proximity", "Geographic proximity", 0.15),
    ("business_size_relevance", "Business size / relevance", 0.10),
    ("online_business_presence", "Online / business presence", 0.10),
    ("wholesale_commercial_capability", "Wholesale / commercial capability", 0.15),
    ("marketplace_partnership_fit", "Marketplace / partnership fit", 0.15),
    ("contactability", "Contactability", 0.10),
]


# When a real search API is in play, each strategy should be a genuinely
# different query angle -- reusing the same literal query N times just
# repeats an API call for near-identical results.
QUERY_VARIANTS_BY_LEAD_TYPE = {
    "vendor": [
        "{objective}",
        "wholesale supplier {objective}",
        "local specialty producer {objective}",
    ],
    "organization": [
        "{objective}",
        "nonprofit organization {objective}",
        "trade association {objective}",
    ],
    "event": [
        "{objective} specific date and location 2026",
        "{objective} tickets date venue",
        "\"save the date\" {objective} 2026",
    ],
}


def generate_search_strategies(lead_type: str, objective_text: str, rng: random.Random) -> list[SearchStrategy]:
    sources = SOURCES_BY_LEAD_TYPE.get(lead_type, ["tavily_mock"])
    min_strategies = min(2, len(sources))
    max_strategies = min(4, len(sources))
    n = rng.randint(min_strategies, max_strategies)
    chosen = rng.sample(sources, k=n)

    variants = QUERY_VARIANTS_BY_LEAD_TYPE.get(lead_type, ["{objective}"])
    objective = objective_text[:100]

    strategies = []
    for i, src in enumerate(chosen):
        template = variants[i % len(variants)]
        query = template.format(objective=objective)[:150]
        strategies.append(SearchStrategy(source=src, query=query, category=lead_type))
    return strategies


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "", name.lower())
    return slug or "business"


def _pick_category(lead_type: str, rng: random.Random) -> tuple[str, list[str]]:
    bank = category_bank(lead_type)
    return rng.choice(bank)


def _build_name(lead_type: str, rng: random.Random) -> str:
    adjective = rng.choice(REGION_ADJECTIVES)
    suffix = rng.choice(suffix_bank(lead_type))
    return f"{adjective} {suffix}"


def generate_raw_hits(strategy: SearchStrategy, lead_type: str, center: tuple[float, float],
                       radius_miles: float, rng: random.Random) -> list[RawHit]:
    hits: list[RawHit] = []
    count = rng.randint(3, 8)
    for _ in range(count):
        category, keywords = _pick_category(lead_type, rng)
        name = _build_name(lead_type, rng)
        distance = rng.uniform(1, max(radius_miles, 1))
        bearing = rng.uniform(0, 2 * math.pi)
        # Rough miles-per-degree offset, fine at this precision for mock data.
        dlat = (distance / 69.0) * math.cos(bearing)
        dlng = (distance / (69.0 * math.cos(math.radians(center[0])))) * math.sin(bearing)
        lat, lng = center[0] + dlat, center[1] + dlng
        raw_payload = {
            "name": name,
            "category": category,
            "keywords": keywords,
            "lat": lat,
            "lng": lng,
            "source": strategy.source,
        }
        hits.append(
            RawHit(
                source_name=strategy.source,
                external_id=f"{strategy.source}:{_slugify(name)}:{rng.randint(1000, 9999)}",
                source_url=f"https://{strategy.source.replace('_', '')}.example/{_slugify(name)}",
                raw_payload=raw_payload,
            )
        )
    return hits


@dataclass
class ExtractedLead:
    org_name: str
    org_type: str
    description: str
    industry_category: str | None
    address: str | None
    lat: float | None
    lng: float | None
    distance_miles: float | None
    website: str | None
    business_email: str | None
    business_phone: str | None
    rating: float | None = None
    rating_count: int | None = None


def extract_lead(hit: RawHit, lead_type: str, location_text: str, center: tuple[float, float],
                  rng: random.Random) -> ExtractedLead:
    """Mock extraction: expects a mock-shaped raw_payload (name/category/lat/lng)
    and fabricates plausible-looking contact info, since the underlying
    business is itself synthetic."""
    payload = hit.raw_payload
    name = payload["name"]
    category = payload["category"]
    slug = _slugify(name)
    lat, lng = payload["lat"], payload["lng"]

    dlat = lat - center[0]
    dlng = lng - center[1]
    distance = math.sqrt((dlat * 69.0) ** 2 + (dlng * 69.0 * math.cos(math.radians(center[0]))) ** 2)

    trait = rng.choice(TRAITS)
    template = rng.choice(DESCRIPTION_TEMPLATES.get(lead_type, DESCRIPTION_TEMPLATES["vendor"]))
    description = template.format(
        category=category, category_lower=category.lower(), location=location_text, trait=trait
    )

    return ExtractedLead(
        org_name=name,
        org_type=lead_type,
        description=description,
        industry_category=category,
        address=f"{rng.randint(100, 9999)} {rng.choice(['Main St', 'Commerce Dr', 'Mill Rd', 'Market Ave'])}, {location_text}",
        lat=lat,
        lng=lng,
        distance_miles=round(distance, 1),
        website=f"{slug}.com",
        business_email=f"{rng.choice(['info', 'wholesale', 'hello', 'sales'])}@{slug}.com",
        business_phone=f"({rng.randint(200, 999)}) 555-{rng.randint(1000, 9999)}",
    )


def extract_lead_from_tavily(hit: RawHit, lead_type: str) -> ExtractedLead:
    """Real extraction from a Tavily search result. No coordinates, phone,
    or email are available from a web search snippet -- those fields are
    left null rather than fabricated, since this describes a real
    organization."""
    payload = hit.raw_payload
    title = (payload.get("title") or "Untitled result").strip()
    content = (payload.get("content") or "").strip()
    # Tavily content is often markdown-ish with heading markers; keep it
    # readable as a plain description without over-processing.
    description = content[:400] + ("…" if len(content) > 400 else "") if content else None

    return ExtractedLead(
        org_name=title,
        org_type=lead_type,
        description=description,
        industry_category=None,
        address=None,
        lat=None,
        lng=None,
        distance_miles=None,
        website=payload.get("url") or hit.source_url,
        business_email=None,
        business_phone=None,
    )


def extract_lead_from_google_places(hit: RawHit, lead_type: str, center: tuple[float, float]) -> ExtractedLead:
    """Real extraction from a Google Places API result. Places gives real
    coordinates, address, phone, and website -- distance is computed from
    the actual returned lat/lng. No email is available from Places, so it
    stays null rather than fabricated."""
    payload = hit.raw_payload
    name = (payload.get("name") or "Unnamed business").strip()
    lat, lng = payload.get("lat"), payload.get("lng")

    distance = None
    if lat is not None and lng is not None:
        dlat = lat - center[0]
        dlng = lng - center[1]
        distance = round(math.sqrt((dlat * 69.0) ** 2 + (dlng * 69.0 * math.cos(math.radians(center[0]))) ** 2), 1)

    category = payload.get("category")
    description = category.capitalize() if category else None

    return ExtractedLead(
        org_name=name,
        org_type=lead_type,
        description=description,
        industry_category=category,
        address=payload.get("address"),
        lat=lat,
        lng=lng,
        distance_miles=distance,
        website=payload.get("website"),
        business_email=None,
        business_phone=payload.get("phone"),
        rating=payload.get("rating"),
        rating_count=payload.get("rating_count"),
    )


def deduplicate(names: list[str], threshold: float = 90.0) -> dict[int, int]:
    """Fuzzy-match near-duplicate org names within a run.

    Returns a mapping of {duplicate_index: canonical_index}.
    """
    merges: dict[int, int] = {}
    for i in range(len(names)):
        if i in merges:
            continue
        for j in range(i + 1, len(names)):
            if j in merges:
                continue
            if fuzz.token_sort_ratio(names[i], names[j]) >= threshold:
                merges[j] = i
    return merges


def qualify(distance_miles: float | None, radius_miles: float, rng: random.Random) -> tuple[str, str | None]:
    if distance_miles is None:
        # Distance unknown (e.g. a real web-search result with no
        # coordinates) -- neither reward nor penalize on proximity.
        pass_rate = 0.6
    else:
        within_radius = distance_miles <= radius_miles
        pass_rate = 0.8 if within_radius else 0.3
    if rng.random() < pass_rate:
        return "qualified", None
    reasons = [
        "Outside effective service radius for wholesale delivery.",
        "No clear wholesale or B2B sales channel identified.",
        "Business size appears too small for reliable supply volume.",
        "Insufficient online presence to verify current operations.",
    ]
    return "rejected", rng.choice(reasons)


def score_lead(lead: ExtractedLead, radius_miles: float, rng: random.Random, *, is_real: bool = False) -> dict:
    factor_breakdown = {}
    total = 0.0
    source_note = "live search data" if is_real else "mock discovery data"
    for key, label, weight in SCORE_FACTORS:
        # Distance-aware factor gets a real signal when distance is known;
        # otherwise (e.g. a real web-search result with no coordinates)
        # fall back to a neutral random draw like the other factors.
        distance_unknown = key == "geographic_proximity" and lead.distance_miles is None
        if key == "geographic_proximity" and not distance_unknown:
            raw = max(0.0, 1 - (lead.distance_miles / max(radius_miles, 1)))
        else:
            raw = rng.uniform(0.55, 1.0)
        points = round(raw * weight * 100, 1)
        total += points
        if distance_unknown:
            reason = f"{label}: distance not available from this source, estimated neutrally."
        else:
            reason = f"{label}: {'strong' if raw > 0.75 else 'moderate'} signal from {source_note}."
        factor_breakdown[key] = {
            "weight": weight * 100,
            "raw": round(raw, 2),
            "points": points,
            "reason": reason,
        }
    total_score = round(min(total, 100.0), 1)
    distance_note = f"{lead.distance_miles} mi" if lead.distance_miles is not None else "distance unknown"
    reasoning = (
        f"{lead.org_name} scored {total_score} based on category fit, proximity "
        f"({distance_note}), and estimated commercial capability."
    )
    return {
        "total_score": total_score,
        "factor_breakdown": factor_breakdown,
        "ai_reasoning": reasoning,
        "scoring_model": "tavily-v1" if is_real else "mock-v1",
    }


def recommended_action_for(score: float) -> str:
    if score >= 80:
        return "contact"
    if score >= 65:
        return "research_further"
    return "monitor"
