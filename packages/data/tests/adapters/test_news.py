"""News adapter tests. Recorded responses only; httpx.MockTransport, no network."""

from __future__ import annotations

import dataclasses
import os
import random
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest
from platform_data.adapters import news
from platform_data.adapters.news import GdeltNewsSource, RssNewsSource
from platform_data.provider import ErrorKind, RateLimit
from platform_data.result import Err, Ok
from platform_data.retry import RetryPolicy

FIXTURES = Path(__file__).parent / "fixtures" / "news"
NOW = datetime(2026, 12, 6, 20, 0, tzinfo=UTC)


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def client_for(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def responder(*responses: httpx.Response):
    """Return a handler that replays ``responses`` in order and records requests."""
    seen: list[httpx.Request] = []
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return queue.pop(0) if len(queue) > 1 else queue[0]

    handler.seen = seen  # type: ignore[attr-defined]
    return handler


def no_sleep(_: float) -> None:
    return None


def gdelt(
    client: httpx.Client, sleeps: list[float] | None = None, attempts: int = 3
) -> GdeltNewsSource:
    rec = sleeps if sleeps is not None else []
    return GdeltNewsSource(
        client,
        retry=RetryPolicy(attempts=attempts, base_delay=1.0, max_delay=30.0),
        clock=lambda: 1000.0,  # frozen clock: the limiter spaces requests by sleeping
        sleep=lambda s: rec.append(s),
        rng=random.Random(0),
        now=lambda: NOW,
    )


def test_gdelt_success_parses_headlines_and_skips_bad_row():
    handler = responder(httpx.Response(200, content=fixture("gdelt_artlist.json")))
    result = gdelt(client_for(handler)).fetch({"query": "federal reserve"})
    assert isinstance(result, Ok)
    items = result.value
    assert len(items) == 2  # the row with a bad seendate and empty title is skipped
    first = items[0]
    assert first.title == "Fed holds rates steady as officials weigh inflation data"
    assert first.link == "https://www.example-news.com/markets/fed-holds-rates-steady"
    assert first.source == "example-news.com"
    assert first.published == datetime(2026, 12, 6, 10, 15, tzinfo=UTC)
    assert first.provider == "gdelt"
    assert first.retrieved_at == NOW


def test_gdelt_request_params_and_since_filter():
    handler = responder(httpx.Response(200, content=fixture("gdelt_artlist.json")))
    result = gdelt(client_for(handler)).fetch(
        {"query": "bitcoin", "since": "2026-12-06"}
    )
    params = handler.seen[0].url.params
    assert params["query"] == "bitcoin"
    assert params["mode"] == "ArtList"
    assert params["format"] == "json"
    assert params["startdatetime"] == "20261206000000"
    assert isinstance(result, Ok)
    assert len(result.value) == 2


def test_gdelt_since_filter_drops_older_rows():
    handler = responder(httpx.Response(200, content=fixture("gdelt_artlist.json")))
    result = gdelt(client_for(handler)).fetch({"query": "x", "since": "2026-12-07"})
    assert isinstance(result, Ok)
    assert result.value == ()


def test_gdelt_not_found_when_no_articles():
    handler = responder(httpx.Response(200, content=fixture("gdelt_empty.json")))
    result = gdelt(client_for(handler)).fetch({"query": "nothing here"})
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.NOT_FOUND
    assert len(handler.seen) == 1  # not retried


def test_gdelt_rate_limited_is_retried_then_reported():
    sleeps: list[float] = []
    handler = responder(httpx.Response(429, content=fixture("gdelt_rate_limited.txt")))
    result = gdelt(client_for(handler), sleeps, attempts=3).fetch({"query": "x"})
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.RATE_LIMITED
    assert len(handler.seen) == 3
    # Backoff after attempts 1 and 2, plus a 5 s limiter wait before attempts 2 and 3.
    assert len(sleeps) == 4


def test_gdelt_bad_data_not_json_is_not_retried():
    handler = responder(httpx.Response(200, content=fixture("gdelt_not_json.html")))
    result = gdelt(client_for(handler)).fetch({"query": "x"})
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.BAD_DATA
    assert len(handler.seen) == 1


def test_gdelt_server_error_is_unavailable_and_retried():
    handler = responder(httpx.Response(503, content=b"down"))
    result = gdelt(client_for(handler), attempts=2).fetch({"query": "x"})
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.UNAVAILABLE
    assert len(handler.seen) == 2


def test_gdelt_transport_error_is_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    result = gdelt(client_for(handler), attempts=1).fetch({"query": "x"})
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.UNAVAILABLE


def test_gdelt_forbidden_maps_to_terms():
    handler = responder(httpx.Response(403, content=b"no"))
    result = gdelt(client_for(handler)).fetch({"query": "x"})
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.TERMS
    assert len(handler.seen) == 1


def test_gdelt_limiter_spaces_requests_one_every_five_seconds():
    sleeps: list[float] = []
    handler = responder(httpx.Response(200, content=fixture("gdelt_empty.json")))
    source = gdelt(client_for(handler), sleeps)
    source.fetch({"query": "a"})
    source.fetch({"query": "b"})
    # The frozen clock never advances, so the second request waits the full interval.
    assert sleeps == [pytest.approx(5.0)]


def test_gdelt_user_agent_is_generic():
    handler = responder(httpx.Response(200, content=fixture("gdelt_empty.json")))
    gdelt(client_for(handler)).fetch({"query": "x"})
    assert handler.seen[0].headers["user-agent"] == news.USER_AGENT


def rss(
    client: httpx.Client, sleeps: list[float] | None = None, feeds=None
) -> RssNewsSource:
    rec = sleeps if sleeps is not None else []
    kwargs = {} if feeds is None else {"feeds": feeds}
    return RssNewsSource(
        client,
        retry=RetryPolicy(attempts=1),
        clock=lambda: 1000.0,
        sleep=lambda s: rec.append(s),
        rng=random.Random(0),
        now=lambda: NOW,
        **kwargs,
    )


def test_rss_success_parses_items_with_provenance():
    handler = responder(httpx.Response(200, content=fixture("yahoo_headlines.xml")))
    result = rss(client_for(handler)).fetch({})
    assert isinstance(result, Ok)
    items = result.value
    assert len(items) == 3
    first = items[0]
    assert first.title.startswith("A higher-stakes Fed meeting")
    assert first.link.startswith("https://finance.yahoo.com/markets/article/")
    assert first.source == "Yahoo Finance"
    assert first.provider == "rss"
    assert first.published == datetime(2026, 12, 6, 11, 8, tzinfo=UTC)
    assert first.retrieved_at == NOW


def test_rss_stores_no_article_body():
    handler = responder(httpx.Response(200, content=fixture("yahoo_headlines.xml")))
    result = rss(client_for(handler)).fetch({})
    assert isinstance(result, Ok)
    for h in result.value:
        names = {f.name for f in dataclasses.fields(h)}
        assert names == {
            "provider",
            "source",
            "title",
            "link",
            "published",
            "retrieved_at",
        }


def test_rss_since_filter():
    handler = responder(httpx.Response(200, content=fixture("yahoo_headlines.xml")))
    result = rss(client_for(handler)).fetch({"since": "2026-12-06"})
    assert isinstance(result, Ok)
    assert len(result.value) == 3
    later = rss(client_for(handler)).fetch({"since": "2026-12-07"})
    assert isinstance(later, Ok) and later.value == ()


def test_rss_not_found_feed_is_reported():
    handler = responder(httpx.Response(404, content=b"<html>gone</html>"))
    result = rss(client_for(handler)).fetch({})
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.NOT_FOUND


def test_rss_bad_xml_is_bad_data():
    handler = responder(httpx.Response(200, content=b"<html><body>not rss"))
    result = rss(client_for(handler)).fetch({})
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.BAD_DATA


def test_rss_items_all_unusable_is_bad_data():
    body = b"<rss><channel><item><title>No date</title><link>https://x.example/a</link></item></channel></rss>"
    handler = responder(httpx.Response(200, content=body))
    result = rss(client_for(handler)).fetch({})
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.BAD_DATA


def test_rss_one_failing_feed_does_not_hide_the_others():
    feeds = (
        ("Bad", "https://feeds.example/bad"),
        ("Good", "https://feeds.example/good"),
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if "bad" in str(request.url):
            return httpx.Response(503, content=b"down")
        return httpx.Response(200, content=fixture("yahoo_headlines.xml"))

    result = rss(client_for(handler), feeds=feeds).fetch({})
    assert isinstance(result, Ok)
    assert len(result.value) == 3


def test_rss_source_element_overrides_feed_name():
    body = (
        b"<rss><channel><item><title>T</title><link>https://x.example/a</link>"
        b"<pubDate>Sun, 06 Dec 2026 11:08:00 GMT</pubDate>"
        b"<source>Reuters</source></item></channel></rss>"
    )
    handler = responder(httpx.Response(200, content=body))
    result = rss(client_for(handler)).fetch({})
    assert isinstance(result, Ok)
    assert result.value[0].source == "Reuters"


def test_gdelt_headlines_returns_ok_with_query_and_since():
    handler = responder(httpx.Response(200, content=fixture("gdelt_artlist.json")))
    result = gdelt(client_for(handler)).headlines("federal reserve", date(2026, 12, 6))
    assert isinstance(result, Ok)
    assert len(result.value) == 2
    assert all(isinstance(h, news.Headline) for h in result.value)
    params = handler.seen[0].url.params
    assert params["query"] == "federal reserve"
    assert params["startdatetime"] == "20261206000000"


def test_gdelt_headlines_since_filter_drops_older_rows():
    handler = responder(httpx.Response(200, content=fixture("gdelt_artlist.json")))
    result = gdelt(client_for(handler)).headlines("x", date(2026, 12, 7))
    assert isinstance(result, Ok)
    assert result.value == ()


def test_gdelt_headlines_empty_is_err_not_found():
    handler = responder(httpx.Response(200, content=fixture("gdelt_empty.json")))
    result = gdelt(client_for(handler)).headlines("nothing", date(2026, 12, 6))
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.NOT_FOUND


def test_gdelt_headlines_never_raises_on_unexpected_exception():
    source = gdelt(client_for(responder(httpx.Response(200, content=b"{}"))))

    def boom(request):
        raise RuntimeError("bug in a helper")

    source.fetch = boom  # type: ignore[method-assign]
    result = source.headlines("x", date(2026, 12, 6))
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.BAD_DATA
    assert "RuntimeError" in result.error.message


def test_rss_headlines_returns_ok_and_ignores_query():
    handler = responder(httpx.Response(200, content=fixture("yahoo_headlines.xml")))
    result = rss(client_for(handler)).headlines("anything", date(2026, 12, 6))
    assert isinstance(result, Ok)
    assert len(result.value) == 3
    assert all(h.provider == "rss" for h in result.value)
    assert handler.seen[0].url.params.get("query") is None


def test_rss_headlines_since_filter():
    handler = responder(httpx.Response(200, content=fixture("yahoo_headlines.xml")))
    later = rss(client_for(handler)).headlines("x", date(2026, 12, 7))
    assert isinstance(later, Ok) and later.value == ()


def test_rss_headlines_failure_is_err_not_raised():
    handler = responder(httpx.Response(404, content=b"<html>gone</html>"))
    result = rss(client_for(handler)).headlines("x", date(2026, 12, 6))
    assert isinstance(result, Err)
    assert result.error.kind is ErrorKind.NOT_FOUND


def test_terms_metadata_recorded():
    assert news.TERMS_CHECKED == date(2026, 12, 6)
    assert len(news.TERMS_URLS) >= 2
    assert GdeltNewsSource.rate_limit == RateLimit(per_second=0.2)


@pytest.mark.live
@pytest.mark.skipif(
    os.environ.get("PLATFORM_LIVE_TESTS") != "1",
    reason="live network test; set PLATFORM_LIVE_TESTS=1 to run",
)
def test_live_gdelt_round_trip():
    with httpx.Client() as client:
        result = GdeltNewsSource(client).fetch(
            {"query": "federal reserve", "since": "2026-01-01"}
        )
    assert isinstance(result, (Ok, Err))
