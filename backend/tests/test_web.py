import httpx
import pytest

from app.outreach.web import (
    SiteReader,
    classify_email,
    collect_emails,
    emails_in_html,
    is_platform_host,
    is_public_url,
    normalize_url,
    rank_links,
    _to_page,
)

PUBLIC = lambda host: ["93.184.216.34"]  # noqa: E731


@pytest.mark.parametrize(
    "url, addresses",
    [
        ("http://localhost/", ["127.0.0.1"]),
        ("http://intranet.example/", ["10.0.0.5"]),
        ("http://metadata.example/latest/meta-data", ["169.254.169.254"]),
        ("http://v6.example/", ["::1"]),
        ("http://mixed.example/", ["93.184.216.34", "192.168.1.1"]),
        ("http://nothing.example/", []),
    ],
)
def test_private_addresses_are_refused(url, addresses):
    assert is_public_url(url, lambda host: addresses) is False


@pytest.mark.parametrize(
    "url",
    ["ftp://example.com/", "file:///etc/passwd", "http://example.com:8080/", "http://user:pw@example.com/", "http://"],
)
def test_unusual_urls_are_refused(url):
    assert is_public_url(url, PUBLIC) is False


def test_public_url_is_allowed():
    assert is_public_url("https://example.com/contact", PUBLIC) is True


def test_dns_failure_is_refused():
    def fail(host):
        raise OSError("no such host")

    assert is_public_url("https://example.com/", fail) is False


def test_normalize_url():
    assert normalize_url("bakery.com") == "https://bakery.com"
    assert normalize_url("http://bakery.com/x") == "http://bakery.com/x"
    assert normalize_url("") is None
    assert normalize_url("javascript:alert(1)") is None


def test_platform_hosts():
    assert is_platform_host("https://www.facebook.com/somebakery")
    assert is_platform_host("https://somebakery.linktr.ee")
    assert not is_platform_host("https://somebakery.com")


def test_emails_from_mailto_text_and_cloudflare():
    # "hello@bakery.com" XOR-encoded with key 0x2a, the way Cloudflare does it
    encoded = "2a" + "".join(f"{ord(c) ^ 0x2a:02x}" for c in "hello@bakery.com")
    html = f"""
      <a href="mailto:Sales@Bakery.com?subject=Hi">Email us</a>
      <p>Or write to orders@bakery.com.</p>
      <a href="/cdn-cgi/l/email-protection#{encoded}">[email protected]</a>
      <img src="logo@2x.png"> <script>var x = "hidden@script.com"</script>
    """
    assert emails_in_html(html) == ["sales@bakery.com", "hello@bakery.com", "orders@bakery.com"]


def test_classify_rejects_junk_and_unrelated_domains():
    assert classify_email("noreply@bakery.com", "bakery.com") is None
    assert classify_email("you@example.com", "bakery.com") is None
    assert classify_email("design@webagency.io", "bakery.com") is None  # footer credit, not the org
    assert classify_email("logo@2x.png", "bakery.com") is None
    assert classify_email("abc123@sentry.wixpress.com", "bakery.com") is None


def test_classify_kinds():
    assert classify_email("info@bakery.com", "bakery.com").kind == "shared"
    assert classify_email("bookings@bakery.com", "www.bakery.com").kind == "shared"
    jane = classify_email("jane.doe@bakery.com", "bakery.com")
    assert jane.kind == "personal" and jane.on_domain
    gmail = classify_email("thebakery@gmail.com", "bakery.com")
    assert gmail is not None and not gmail.on_domain


def test_best_contact_is_an_on_domain_role_address():
    pages = [
        _to_page(
            "https://bakery.com/",
            '<a href="mailto:jane.doe@bakery.com">Jane</a> <a href="mailto:thebakery@gmail.com">g</a>'
            '<a href="mailto:info@bakery.com">i</a> <a href="mailto:wholesale@bakery.com">w</a>',
        )
    ]
    ranked = [e.email for e in collect_emails(pages, "bakery.com")]
    assert ranked == ["wholesale@bakery.com", "info@bakery.com", "jane.doe@bakery.com", "thebakery@gmail.com"]
    assert collect_emails(pages, "bakery.com")[0].source_url == "https://bakery.com/"


def test_rank_links_prefers_contact_and_stays_on_site():
    html = """
      <a href="/about-us">About</a> <a href="/contact">Contact</a> <a href="/menu.pdf">Menu</a>
      <a href="https://facebook.com/bakery">FB</a> <a href="/wholesale">Wholesale</a> <a href="#top">Top</a>
    """
    links = rank_links("https://bakery.com/", html)
    assert links[:3] == ["https://bakery.com/contact", "https://bakery.com/wholesale", "https://bakery.com/about-us"]
    assert all("facebook" not in link and not link.endswith(".pdf") for link in links)


def test_rank_links_guesses_contact_when_not_linked():
    assert rank_links("https://bakery.com/", "<p>hi</p>") == ["https://bakery.com/contact", "https://bakery.com/about"]


def _reader(routes: dict[str, httpx.Response], resolve=PUBLIC) -> tuple[SiteReader, list[str]]:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return routes.get(str(request.url), httpx.Response(404))

    http = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False)
    return SiteReader(http=http, resolve=resolve), requested


def _html(body: str) -> httpx.Response:
    return httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"}, text=body)


def test_read_collects_pages_and_emails():
    reader, requested = _reader(
        {
            "https://bakery.com": _html('<h1>Corner Bakery</h1><a href="/contact">Contact</a>'),
            "https://bakery.com/contact": _html('<a href="mailto:hello@bakery.com">hello</a>'),
        }
    )
    result = reader.read("bakery.com")
    assert result.problem is None
    assert [p.url for p in result.pages] == ["https://bakery.com", "https://bakery.com/contact"]
    assert result.emails[0].email == "hello@bakery.com"
    assert result.emails[0].source_url == "https://bakery.com/contact"
    assert "https://bakery.com/robots.txt" in requested


def test_read_respects_robots_txt():
    reader, requested = _reader(
        {
            "https://bakery.com/robots.txt": httpx.Response(200, text="User-agent: *\nDisallow: /"),
            "https://bakery.com": _html("<p>secret</p>"),
        }
    )
    result = reader.read("https://bakery.com")
    assert result.pages == [] and "stay out" in result.problem
    assert "https://bakery.com" not in requested


def test_read_refuses_redirect_to_private_address():
    def resolve(host):
        return ["10.0.0.1"] if host == "internal.corp" else ["93.184.216.34"]

    reader, requested = _reader(
        {"https://bakery.com": httpx.Response(302, headers={"location": "http://internal.corp/admin"})}, resolve
    )
    result = reader.read("https://bakery.com")
    assert result.pages == [] and result.problem == "The website could not be opened."
    assert not any("internal.corp" in url for url in requested)


def test_read_skips_platform_pages_and_missing_sites():
    reader, requested = _reader({})
    assert "social or listing page" in reader.read("https://www.facebook.com/bakery").problem
    assert requested == []
    assert reader.read(None).problem == "No website is listed for this organization."
    assert reader.read("https://gone.example").problem == "The website could not be opened."


def test_read_ignores_non_html():
    reader, _ = _reader({"https://bakery.com": httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF")})
    assert reader.read("https://bakery.com").problem == "The website could not be opened."
