"""Real Tavily Search API integration.

Implements the same DiscoverySource protocol as the mock sources
(app/discovery/mock_sources.py) so it can be swapped in per lead_type
without touching the pipeline that calls it. Used for event discovery,
where a general web search is a reasonable stand-in for a dedicated
events API and gives genuinely real, current results.
"""
import re

import httpx

from app.discovery.base import RawHit, SearchStrategy

TAVILY_SEARCH_URL = "https://api.tavily.com/search"

# A plain web search for "events near X" reliably surfaces event
# *directories/hubs* (a city's events calendar, an org's "upcoming events"
# page, an Eventbrite category-browse page) alongside genuine individual
# events. Directories describe "many possible events, dates unknown" --
# not a single opportunity with a place/time to act on -- so they're
# filtered out here rather than turned into leads. Signals below were
# derived empirically by running real queries and comparing directory vs.
# single-event titles/URLs (see PR discussion / chat history), not
# guessed.
_DIRECTORY_URL_PATTERNS = [
    re.compile(r"eventbrite\.com/d/"),  # Eventbrite's category-browse path; /e/ is a real event page
    re.compile(r"facebook\.com/groups/"),  # a community group, not an event
    re.compile(r"/city/[^/]+/?$"),  # e.g. thesmallbusinessexpo.com/city/charlotte -- a city hub page
    re.compile(r"/cities/[^/]+/?$"),
]

# General-entertainment ticket-aggregator domains (concerts, sports, comedy,
# theater, nightclubs). A plain "events near X" search pulls these in
# heavily even for a business/vendor-focused objective, since they dominate
# the "events" search space generally -- almost nothing they list is
# relevant to a vendor-acquisition or B2B networking mission, so the whole
# domain is excluded rather than pattern-matched title by title. Eventbrite
# is deliberately NOT included here -- it hosts genuine business/trade
# events too (see _should_exclude_hit's narrower Eventbrite /d/ rule).
_TICKET_AGGREGATOR_DOMAINS = [
    "ticketmaster.com", "stubhub.com", "seatgeek.com", "vividseats.com",
    "jambase.com", "bandsintown.com", "fever.com", "findtick.com",
    "axs.com", "livenation.com",
]

_DIRECTORY_TITLE_PATTERNS = [
    re.compile(r"\bevents?\s+(calendar|and\s+networking)", re.IGNORECASE),
    re.compile(r"\bevents?\s*(&|and)\s*activities\b", re.IGNORECASE),
    re.compile(r"\bdiscover\b.*\bevents\b", re.IGNORECASE),
    re.compile(r"\bcalendar\s*-", re.IGNORECASE),
    re.compile(r"\bcalendar\b", re.IGNORECASE),  # "... Trade Shows and Conferences Calendar"
    re.compile(r"\bevents?\s+in\s+[\w\s,]+$", re.IGNORECASE),  # "Vendor Events in Charlotte, NC"
    re.compile(r"^(top|find)\b.*\bvendors?\b", re.IGNORECASE),  # vendor-directory listicles
    # A short "<0-2 generic words> Events" segment, set off by a separator
    # on at least one side, is a page's generic events SECTION label (e.g.
    # "[Org] - Events", "Events | Meetup", "Signature Events | [Venue]") --
    # not the name of one specific event. A real event's own title is
    # normally longer/more specific than this on both sides.
    re.compile(r"(^|[-|]\s*)(\w+\s+){0,2}events?(\s*[-|]|$)", re.IGNORECASE),
    re.compile(r"^events?\s+in\s+.+[-|]", re.IGNORECASE),  # "Events in <place> | <site>"
    re.compile(r"\bevents?\s+now\b", re.IGNORECASE),  # "Discover Retail Events Now"
    # Venue-rental listing pages ("book our space for your event") describe
    # a bookable location, not an event happening at a known time -- same
    # "many possible occurrences, no single date" problem as a directory.
    re.compile(r"\bevent\s+venues?\b", re.IGNORECASE),
    re.compile(r"\bmeeting\s+spaces?\b", re.IGNORECASE),
    re.compile(r"\brent\b.*\bspaces?\b", re.IGNORECASE),
    # General-entertainment listings (concerts, sports, comedy, theater,
    # nightlife) that show up on a plain "events near X" search but have
    # nothing to do with a business/vendor-acquisition mission. "Tickets"
    # in the title is a strong, near-universal signal for this category --
    # a real B2B/trade event page rarely uses that word.
    re.compile(r"\btickets?\b", re.IGNORECASE),
    re.compile(r"\b(concert|comedy\s+show|nightclub|stadium)\b", re.IGNORECASE),
]


def _should_exclude_hit(title: str | None, url: str | None) -> bool:
    """True for results that aren't a single, actionable lead: directory/
    hub/calendar pages, venue-rental listings, and general-entertainment
    ticket listings unrelated to a business/vendor-acquisition mission."""
    title = title or ""
    url = url or ""
    if any(domain in url for domain in _TICKET_AGGREGATOR_DOMAINS):
        return True
    if any(p.search(url) for p in _DIRECTORY_URL_PATTERNS):
        return True
    if any(p.search(title) for p in _DIRECTORY_TITLE_PATTERNS):
        return True
    return False


class TavilyDiscoverySource:
    name = "tavily_live"

    def __init__(self, api_key: str, location_text: str, radius_miles: float):
        self._api_key = api_key
        self._location_text = location_text
        self._radius_miles = radius_miles

    def search(self, strategy: SearchStrategy, *, rng) -> list[RawHit]:
        query = f"{strategy.query} near {self._location_text}"
        response = httpx.post(
            TAVILY_SEARCH_URL,
            headers={"Authorization": f"Bearer {self._api_key}"},
            json={
                "query": query,
                "search_depth": "basic",
                # Request more than we need since the directory filter below
                # drops a meaningful fraction of raw results.
                "max_results": 12,
            },
            timeout=15.0,
        )
        response.raise_for_status()
        data = response.json()

        hits = []
        for result in data.get("results", []):
            if _should_exclude_hit(result.get("title"), result.get("url")):
                continue
            hits.append(
                RawHit(
                    source_name=self.name,
                    external_id=result.get("id"),
                    source_url=result.get("url"),
                    raw_payload={
                        "title": result.get("title"),
                        "content": result.get("content"),
                        "url": result.get("url"),
                        "relevance_score": result.get("score"),
                        "query": query,
                    },
                )
            )
        return hits
