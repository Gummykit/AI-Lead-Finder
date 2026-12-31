"""Reads an organization's public website: a few pages of text and the
email addresses published on them.

Everything here handles untrusted input (the URL came from a search result,
the HTML from a stranger's server), so fetching is deliberately narrow:
http/https on default ports, public IP addresses only, redirects re-checked
hop by hop, size and time capped, robots.txt respected.
"""
from __future__ import annotations

import ipaddress
import re
import socket
from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import unquote, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

# Generic on purpose: identifies the crawler, never the user or their project.
USER_AGENT = "LeadFinderBot/0.1"
MAX_BYTES = 1_500_000
MAX_REDIRECTS = 5
MAX_PAGES = 5
PAGE_TEXT_LIMIT = 6000
TIMEOUT = httpx.Timeout(10.0, connect=5.0)

# Hosts where a "website" is really a profile on someone else's platform:
# nothing there is the organization's own published contact page.
PLATFORM_HOSTS = {
    "facebook.com", "m.facebook.com", "instagram.com", "twitter.com", "x.com", "linkedin.com",
    "tiktok.com", "youtube.com", "yelp.com", "google.com", "maps.google.com", "g.page",
    "linktr.ee", "pinterest.com", "tripadvisor.com", "eventbrite.com", "meetup.com",
}
FREEMAIL_DOMAINS = {
    "gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "icloud.com", "aol.com",
    "proton.me", "protonmail.com", "live.com", "msn.com", "me.com", "comcast.net",
}
JUNK_LOCAL_PARTS = {
    "noreply", "no-reply", "donotreply", "do-not-reply", "abuse", "postmaster", "mailer-daemon",
    "privacy", "dmca", "legal", "unsubscribe", "careers", "jobs", "hr", "recruiting", "webmaster",
}
JUNK_DOMAINS = {
    "example.com", "example.org", "example.net", "domain.com", "email.com", "yourdomain.com",
    "mysite.com", "sentry.io", "wixpress.com", "sentry-next.wixpress.com", "wix.com",
    "squarespace.com", "godaddy.com", "shopify.com", "wordpress.com", "wordpress.org",
}
FILE_TLDS = {"png", "jpg", "jpeg", "gif", "svg", "webp", "css", "js", "ico", "pdf", "woff", "woff2"}
# Best-first: who to write to about a partnership or wholesale relationship.
ROLE_PREFERENCE = [
    "wholesale", "partnerships", "partnership", "partners", "partner", "vendors", "vendor", "trade",
    "sales", "business", "info", "hello", "hi", "contact", "enquiries", "inquiries", "office",
    "admin", "team", "mail", "general", "events", "community", "support", "help",
]
ROLE_WORDS = ("info", "sales", "contact", "hello", "office", "admin", "support", "team", "order", "booking", "event", "wholesale", "partner", "enquir", "inquir", "market")
LINK_KEYWORDS = {
    "contact": 10, "wholesale": 8, "partner": 8, "vendor": 8, "stockist": 7, "trade": 6,
    "about": 6, "get-involved": 5, "sponsor": 5, "team": 4, "staff": 4, "our-story": 4, "people": 3,
}

EMAIL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._%+-]{0,63}@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*\.[A-Za-z]{2,24}")
CFEMAIL_HREF_RE = re.compile(r"/cdn-cgi/l/email-protection#([0-9a-fA-F]+)")


@dataclass
class Page:
    url: str
    text: str
    html: str = field(repr=False, default="")


@dataclass
class FoundEmail:
    email: str
    source_url: str
    kind: str  # "shared" (a role address like info@) or "personal"
    on_domain: bool


@dataclass
class SiteReadResult:
    pages: list[Page]
    emails: list[FoundEmail]  # best first
    problem: str | None = None  # why nothing could be read, in plain words


def bare_host(url_or_host: str) -> str:
    host = urlsplit(url_or_host).hostname if "//" in url_or_host else url_or_host
    host = (host or "").lower().rstrip(".")
    return host[4:] if host.startswith("www.") else host


def normalize_url(website: str | None) -> str | None:
    if not website or not website.strip():
        return None
    url = website.strip()
    if "://" not in url:
        url = f"https://{url}"
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or "." not in parts.hostname:
        return None
    return url


def is_platform_host(host: str) -> bool:
    host = bare_host(host)
    return any(host == p or host.endswith(f".{p}") for p in PLATFORM_HOSTS)


def same_site(host_a: str, host_b: str) -> bool:
    a, b = bare_host(host_a), bare_host(host_b)
    return bool(a) and bool(b) and (a == b or a.endswith(f".{b}") or b.endswith(f".{a}"))


def _resolve(host: str) -> list[str]:
    return [info[4][0] for info in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)]


def is_public_url(url: str, resolve: Callable[[str], list[str]] = _resolve) -> bool:
    """True only for http(s) URLs on default ports whose host resolves
    exclusively to public addresses. Blocks requests to localhost, private
    networks and cloud metadata endpoints (server-side request forgery).

    Residual gap: the address is checked here and resolved again by the HTTP
    client, so a hostile DNS server could answer differently the second time.
    Acceptable while the response is only ever parsed for text."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    try:
        port = parts.port
    except ValueError:
        return False
    if port not in (None, 80, 443) or parts.username or parts.password:
        return False
    try:
        addresses = resolve(parts.hostname)
    except (OSError, UnicodeError):
        return False
    if not addresses:
        return False
    for address in addresses:
        try:
            if not ipaddress.ip_address(address.split("%", 1)[0]).is_global:
                return False
        except ValueError:
            return False
    return True


class SiteReader:
    def __init__(self, http: httpx.Client | None = None, resolve: Callable[[str], list[str]] = _resolve):
        self._http = http or httpx.Client(timeout=TIMEOUT, follow_redirects=False, headers={"User-Agent": USER_AGENT})
        self._resolve = resolve

    def _get(self, url: str, want_html: bool = True) -> tuple[str, str, int] | None:
        """Returns (final_url, body, status) or None when the fetch is not
        allowed or fails."""
        for _ in range(MAX_REDIRECTS + 1):
            if not is_public_url(url, self._resolve):
                return None
            try:
                with self._http.stream("GET", url) as res:
                    if res.status_code in (301, 302, 303, 307, 308):
                        location = res.headers.get("location")
                        if not location:
                            return None
                        url = urljoin(url, location)
                        continue
                    if res.status_code != 200:
                        return url, "", res.status_code
                    content_type = res.headers.get("content-type", "").lower()
                    if want_html and "html" not in content_type:
                        return None
                    chunks, size = [], 0
                    for chunk in res.iter_bytes():
                        size += len(chunk)
                        if size > MAX_BYTES:
                            break
                        chunks.append(chunk)
                    encoding = res.encoding or "utf-8"
                    try:
                        body = b"".join(chunks).decode(encoding, errors="replace")
                    except LookupError:
                        body = b"".join(chunks).decode("utf-8", errors="replace")
                    return url, body, 200
            except (httpx.HTTPError, httpx.InvalidURL):
                return None
        return None

    def _robots(self, home_url: str) -> RobotFileParser:
        parser = RobotFileParser()
        fetched = self._get(urljoin(home_url, "/robots.txt"), want_html=False)
        if fetched and fetched[2] == 200:
            parser.parse(fetched[1].splitlines())
        elif fetched and fetched[2] in (401, 403):
            parser.parse(["User-agent: *", "Disallow: /"])
        else:
            parser.parse([])
        return parser

    def read(self, website: str | None) -> SiteReadResult:
        home = normalize_url(website)
        if home is None:
            return SiteReadResult([], [], "No website is listed for this organization.")
        if is_platform_host(home):
            return SiteReadResult([], [], "The listed website is a social or listing page, not the organization's own site.")

        robots = self._robots(home)
        if not robots.can_fetch(USER_AGENT, home):
            return SiteReadResult([], [], "The website asks automated readers to stay out.")

        first = self._get(home)
        if first is None or first[2] != 200:
            return SiteReadResult([], [], "The website could not be opened.")
        home_url, home_html, _ = first
        site_host = bare_host(home_url)
        if is_platform_host(site_host):
            return SiteReadResult([], [], "The listed website redirects to a social or listing page.")

        pages = [_to_page(home_url, home_html)]
        seen = {_page_key(home_url), _page_key(home)}
        for link in rank_links(home_url, home_html):
            if len(pages) >= MAX_PAGES:
                break
            if _page_key(link) in seen or not robots.can_fetch(USER_AGENT, link):
                continue
            seen.add(_page_key(link))
            fetched = self._get(link)
            if fetched is None or fetched[2] != 200 or not same_site(fetched[0], site_host):
                continue
            if _page_key(fetched[0]) in {_page_key(p.url) for p in pages}:
                continue
            pages.append(_to_page(fetched[0], fetched[1]))

        return SiteReadResult(pages, collect_emails(pages, site_host))


def _page_key(url: str) -> str:
    parts = urlsplit(url)
    return f"{bare_host(url)}{parts.path.rstrip('/')}".lower()


def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "html.parser")


def page_text(html: str) -> str:
    soup = _soup(html)
    for tag in soup(["script", "style", "noscript", "svg", "template", "iframe"]):
        tag.decompose()
    return re.sub(r"\s+", " ", soup.get_text(" ")).strip()


def _to_page(url: str, html: str) -> Page:
    return Page(url=url, text=page_text(html), html=html)


def rank_links(page_url: str, html: str) -> list[str]:
    """Same-site links most likely to hold contact details or a description
    of the organization, best first. Falls back to guessing /contact and
    /about when the homepage links to neither."""
    host = bare_host(page_url)
    scored: dict[str, int] = {}
    for a in _soup(html).find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        url = urljoin(page_url, href).split("#", 1)[0]
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not same_site(url, host):
            continue
        if re.search(r"\.(pdf|jpe?g|png|gif|zip|docx?|xlsx?|mp4)$", parts.path, re.I):
            continue
        haystack = f"{parts.path} {a.get_text(' ')}".lower().replace("_", "-").replace(" ", "-")
        score = max((points for word, points in LINK_KEYWORDS.items() if word in haystack), default=0)
        if score and score > scored.get(url, 0):
            scored[url] = score
    ranked = sorted(scored, key=lambda u: (-scored[u], len(u)))
    if not any("contact" in u.lower() for u in ranked):
        ranked.append(urljoin(page_url, "/contact"))
    if not any("about" in u.lower() for u in ranked):
        ranked.append(urljoin(page_url, "/about"))
    return ranked


def _decode_cfemail(hex_string: str) -> str | None:
    """Cloudflare's email obfuscation: first byte is an XOR key."""
    try:
        data = bytes.fromhex(hex_string)
    except ValueError:
        return None
    if len(data) < 2:
        return None
    return bytes(b ^ data[0] for b in data[1:]).decode("utf-8", errors="ignore")


def emails_in_html(html: str) -> list[str]:
    """Every address the page publishes, in page order, lower-cased."""
    soup = _soup(html)
    found: list[str] = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.lower().startswith("mailto:"):
            for address in unquote(href[7:].split("?", 1)[0]).split(","):
                found.append(address.strip())
        match = CFEMAIL_HREF_RE.search(href)
        if match and (decoded := _decode_cfemail(match.group(1))):
            found.append(decoded)
    for tag in soup.find_all(attrs={"data-cfemail": True}):
        if decoded := _decode_cfemail(tag["data-cfemail"]):
            found.append(decoded)
    found.extend(EMAIL_RE.findall(page_text(html)))

    cleaned: list[str] = []
    for address in found:
        match = EMAIL_RE.fullmatch(address.strip().strip(".,;:<>()[]\"'"))
        if match and match.group(0).lower() not in cleaned:
            cleaned.append(match.group(0).lower())
    return cleaned


def classify_email(email: str, site_host: str) -> FoundEmail | None:
    """None for addresses that must never be used: placeholders, no-reply
    boxes, and addresses on some unrelated company's domain (a web
    designer's footer credit, say)."""
    local, _, domain = email.partition("@")
    if domain.rsplit(".", 1)[-1] in FILE_TLDS:
        return None
    if local in JUNK_LOCAL_PARTS or domain in JUNK_DOMAINS or any(domain.endswith(f".{d}") for d in JUNK_DOMAINS):
        return None
    on_domain = same_site(domain, site_host)
    if not on_domain and domain not in FREEMAIL_DOMAINS:
        return None
    # Only a first.last style address is confidently one person's inbox;
    # everything else (info@, donations@, thebakery@gmail.com) is treated as
    # shared, which only affects the greeting ("Hi ... team," vs "Hello,").
    is_role = local in ROLE_PREFERENCE or any(word in local for word in ROLE_WORDS)
    kind = "personal" if not is_role and re.fullmatch(r"[a-z]+[._][a-z]+\d*", local) else "shared"
    return FoundEmail(email=email, source_url="", kind=kind, on_domain=on_domain)


def _rank(found: FoundEmail) -> tuple[int, int]:
    local = found.email.partition("@")[0]
    role = ROLE_PREFERENCE.index(local) if local in ROLE_PREFERENCE else len(ROLE_PREFERENCE)
    group = (0 if found.on_domain else 2) + (0 if found.kind == "shared" else 1)
    return group, role


def rank_emails(found: list[FoundEmail]) -> list[FoundEmail]:
    return sorted(found, key=_rank)


def collect_emails(pages: list[Page], site_host: str) -> list[FoundEmail]:
    by_email: dict[str, FoundEmail] = {}
    for page in pages:
        for email in emails_in_html(page.html):
            if email in by_email:
                continue
            found = classify_email(email, site_host)
            if found is not None:
                found.source_url = page.url
                by_email[email] = found
    return rank_emails(list(by_email.values()))
