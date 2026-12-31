"""Finds an organization's contact email, separately from finding the
organization itself: first on its own website, then, if the site publishes
none, through a web search.

Addresses are only ever ones that were literally published somewhere, and
a web search result is only believed when the address is on the
organization's own domain. A search for "Corner Bakery email" also turns up
other bakeries, directories and people who merely share the name; the
domain is the one thing that ties an address to this organization.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.outreach.web import (
    EMAIL_RE,
    FoundEmail,
    SiteReadResult,
    bare_host,
    classify_email,
    is_platform_host,
    normalize_url,
    rank_emails,
)

TAVILY_SEARCH_URL = "https://api.tavily.com/search"
RESULT_TEXT_LIMIT = 20_000


@dataclass
class SearchResult:
    url: str
    text: str


class WebSearcher(Protocol):
    # None means "not searched" (see LimitedSearcher); [] means nothing found.
    def search(self, query: str) -> list[SearchResult] | None: ...


class Reader(Protocol):
    def read(self, website: str | None) -> SiteReadResult: ...


@dataclass
class ContactSearchResult:
    emails: list[FoundEmail]  # best first
    searched_web: bool = False


class TavilySearcher:
    def __init__(self, api_key: str, http: httpx.Client | None = None):
        self._api_key = api_key
        self._http = http or httpx.Client(timeout=20.0)

    def search(self, query: str) -> list[SearchResult]:
        response = self._http.post(
            TAVILY_SEARCH_URL,
            headers={"Authorization": f"Bearer {self._api_key}"},
            json={"query": query, "search_depth": "basic", "max_results": 8, "include_raw_content": True},
        )
        response.raise_for_status()
        results = []
        for item in response.json().get("results", []):
            text = f"{item.get('content') or ''}\n{item.get('raw_content') or ''}"
            if item.get("url"):
                results.append(SearchResult(url=item["url"], text=text[:RESULT_TEXT_LIMIT]))
        return results


class LimitedSearcher:
    """Caps how many web searches one job may make, so a large batch of
    leads cannot use up a search plan's monthly allowance. Safe to share
    between threads."""

    def __init__(self, inner: WebSearcher, limit: int):
        self._inner = inner
        self._left = limit
        self._lock = threading.Lock()

    def search(self, query: str) -> list[SearchResult] | None:
        with self._lock:
            if self._left <= 0:
                return None
            self._left -= 1
        return self._inner.search(query)


def own_host(website: str | None) -> str | None:
    """The organization's own domain, or None when it has no website or the
    "website" is a profile on a social or listing platform."""
    url = normalize_url(website)
    if url is None or is_platform_host(url):
        return None
    return bare_host(url) or None


def search_query(org_name: str, host: str, locality: str | None) -> str:
    place = f" {locality}" if locality else ""
    return f'"{org_name}"{place} contact email "@{host}"'


def emails_from_search(results: list[SearchResult], host: str) -> list[FoundEmail]:
    by_email: dict[str, FoundEmail] = {}
    for result in results:
        for match in EMAIL_RE.findall(result.text):
            email = match.lower()
            if email in by_email:
                continue
            found = classify_email(email, host)
            if found is not None and found.on_domain:
                found.source_url = result.url
                by_email[email] = found
    return rank_emails(list(by_email.values()))


def find_contacts(
    org_name: str,
    website: str | None,
    locality: str | None,
    reader: Reader,
    searcher: WebSearcher | None,
) -> ContactSearchResult:
    site = reader.read(website)
    if site.emails:
        return ContactSearchResult(site.emails)
    host = own_host(website)
    if searcher is None or host is None:
        return ContactSearchResult([])
    results = searcher.search(search_query(org_name, host, locality))
    if results is None:  # the job's search allowance is used up
        return ContactSearchResult([])
    return ContactSearchResult(emails_from_search(results, host), searched_web=True)
