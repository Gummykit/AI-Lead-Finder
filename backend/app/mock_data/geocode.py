"""Placeholder geocoding. Swap for a real Geocoding API call later
(see ARCHITECTURE.md §7 open questions) -- kept behind the same
function signature so the caller doesn't need to change.
"""
import random

KNOWN_CITIES = {
    "charlotte": (35.2271, -80.8431),
    "charlotte, nc": (35.2271, -80.8431),
    "raleigh": (35.7796, -78.6382),
    "raleigh, nc": (35.7796, -78.6382),
    "atlanta": (33.7490, -84.3880),
    "atlanta, ga": (33.7490, -84.3880),
    "nashville": (36.1627, -86.7816),
    "nashville, tn": (36.1627, -86.7816),
    "austin": (30.2672, -97.7431),
    "austin, tx": (30.2672, -97.7431),
}


def geocode(location_text: str, rng: random.Random) -> tuple[float, float]:
    key = location_text.strip().lower()
    if key in KNOWN_CITIES:
        return KNOWN_CITIES[key]
    # Unknown input: fall back to a plausible fake coordinate in the
    # continental US, jittered deterministically from the run's rng.
    return (
        round(rng.uniform(30.0, 44.0), 4),
        round(rng.uniform(-110.0, -78.0), 4),
    )
