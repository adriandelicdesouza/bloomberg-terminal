"""Section extraction, paragraph diffs and filing document fetch (#748). No network."""

from __future__ import annotations

import httpx
import pytest
from platform_data.adapters.sec import SecProvider
from platform_data.archive import RawArchive
from platform_data.provider import ErrorKind, ProviderError, RateLimit
from platform_data.ratelimit import RateLimiter
from platform_data.sec_sections import (
    diff_paragraphs,
    extract_sections,
    form_family,
    html_blocks,
)

TOC = (
    "<table><tr><td>Item 1A.</td><td>Risk Factors</td></tr>"
    "<tr><td>Item 1B.</td><td>Unresolved Staff Comments</td></tr>"
    "<tr><td>Item 7.</td><td>Management's Discussion</td></tr>"
    "<tr><td>Item 7A.</td><td>Market Risk</td></tr></table>"
)


def tenk(risks: list[str], mdna: list[str]) -> str:
    def ps(items: list[str]) -> str:
        return "".join(f"<p>{p}</p>" for p in items)

    return (
        "<html><head><style>p{}</style><title>x</title></head><body>"
        f"{TOC}<div>Item 1A. Risk Factors</div>{ps(risks)}"
        "<div>Item 1B. Unresolved Staff Comments</div><p>None.</p>"
        f"<div>Item 7. Management's Discussion</div>{ps(mdna)}"
        "<div>Item 7A. Market Risk</div><p>Rates.</p>"
        "<div>Item 8. Financial Statements</div><p>See F-pages.</p>"
        "</body></html>"
    )


R1 = ["We depend on suppliers in Asia.", "Rates may rise.", "Litigation is possible."]
M1 = ["Revenue grew 5%.", "Margins held."]


def test_extracts_both_sections_and_skips_toc():
    out = extract_sections(tenk(R1, M1), "10-K")
    assert out == {"risk_factors": R1, "mdna": M1}


def test_amendment_uses_the_same_rules_and_unknown_forms_are_ignored():
    assert extract_sections(tenk(R1, M1), "10-K/A")["mdna"] == M1
    assert extract_sections(tenk(R1, M1), "8-K") == {}
    assert form_family("10-Q/A") == "10-Q"
    assert form_family("20-F") is None


def test_10q_mdna_is_item_2():
    html = (
        "<p>Item 2. Management's Discussion</p><p>Item 3. Controls</p>"
        "<div>Item 2. Management's Discussion and Analysis</div>"
        "<p>Sales rose.</p><p>Costs fell.</p>"
        "<div>Item 3. Quantitative Disclosures</div><p>n/a</p>"
        "<div>Item 4. Controls</div><p>ok</p>"
    )
    assert extract_sections(html, "10-Q") == {"mdna": ["Sales rose.", "Costs fell."]}


def test_toc_without_following_items_does_not_swallow_the_body():
    html = (
        "<p>Item 7. MD&amp;A</p>"
        "<div>Item 7. MD&amp;A</div><p>Real text.</p><div>Item 8. Statements</div>"
    )
    assert extract_sections(html, "10-K") == {"mdna": ["Real text."]}


def test_missing_section_is_absent_not_guessed():
    assert extract_sections("<p>Nothing relevant here.</p>", "10-K") == {}


def test_blocks_drop_scripts_page_numbers_and_normalise_space():
    html = "<script>var x=1</script><p>Hello&nbsp;  world</p><p>42</p><p>Next</p>"
    assert html_blocks(html) == ["Hello world", "Next"]
    assert html_blocks(b"<p>caf\xc3\xa9</p>") == ["café"]


def test_extraction_is_deterministic():
    doc = tenk(R1, M1)
    assert extract_sections(doc, "10-K") == extract_sections(doc, "10-K")


def test_diff_counts_and_hunks():
    old = ["a", "b", "c", "d"]
    new = ["a", "b2", "c", "e", "f"]
    d = diff_paragraphs(old, new)
    assert d["added"] == ["b2", "e", "f"]
    assert d["removed"] == ["b", "d"]
    assert (d["added_count"], d["removed_count"], d["unchanged_count"]) == (3, 2, 2)
    assert [h["op"] for h in d["hunks"]] == ["replace", "replace"]
    assert d["hunks"][0] == {
        "op": "replace",
        "old_start": 1,
        "old_end": 2,
        "new_start": 1,
        "new_end": 2,
    }
    assert diff_paragraphs(old, new) == d


def test_diff_identical_and_empty():
    same = diff_paragraphs(["x"], ["x"])
    assert same["hunks"] == [] and same["unchanged_count"] == 1
    empty = diff_paragraphs([], ["x"])
    assert empty["added"] == ["x"] and empty["removed"] == []


# --------------------------------------------------------------- adapter fetch

UA = "bbt-tests contact@mailbox.net"
ACC = "0000320193-26-000001"


def provider(handler, archive=None) -> SecProvider:
    return SecProvider(
        user_agent=UA,
        transport=httpx.MockTransport(handler),
        archive=archive,
        limiter=RateLimiter(RateLimit(per_second=1000.0)),
    )


def test_fetch_filing_document_archives_and_hashes(tmp_path):
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        assert request.headers["user-agent"] == UA
        return httpx.Response(200, content=b"<p>doc</p>")

    archive = RawArchive(tmp_path)
    doc = provider(handler, archive).fetch_filing_document("320193", ACC, "a10k.htm")
    assert seen == [
        "https://www.sec.gov/Archives/edgar/data/320193/000032019326000001/a10k.htm"
    ]
    assert doc.content == b"<p>doc</p>"
    assert doc.raw_ref and doc.raw_ref.endswith(".zst")
    assert archive.load(doc.raw_ref, doc.sha256) == b"<p>doc</p>"


def test_fetch_filing_document_without_archive_has_no_raw_ref():
    doc = provider(lambda r: httpx.Response(200, content=b"x")).fetch_filing_document(
        "320193", ACC, "a.htm"
    )
    assert doc.raw_ref is None


@pytest.mark.parametrize(
    ("cik", "acc", "name"),
    [
        ("abc", ACC, "a.htm"),
        ("320193", "bad", "a.htm"),
        ("320193", ACC, "../x.htm"),
        ("320193", ACC, "a/b.htm"),
    ],
)
def test_fetch_filing_document_rejects_bad_inputs_before_any_request(cik, acc, name):
    def handler(request):
        raise AssertionError("no request expected")

    with pytest.raises(ProviderError):
        provider(handler).fetch_filing_document(cik, acc, name)


def test_fetch_filing_document_needs_a_valid_user_agent():
    p = SecProvider(
        user_agent="placeholder",
        transport=httpx.MockTransport(lambda r: httpx.Response(200)),
    )
    with pytest.raises(ProviderError) as err:
        p.fetch_filing_document("320193", ACC, "a.htm")
    assert err.value.kind is ErrorKind.TERMS


def test_submissions_detail_keeps_primary_document():
    body = (
        b'{"cik":"320193","name":"ACME","filings":{"recent":{'
        b'"accessionNumber":["0000320193-26-000001"],"form":["10-K"],'
        b'"filingDate":["2026-02-01"],"reportDate":["2025-12-31"],'
        b'"primaryDocument":["a10k.htm"]}}}'
    )
    res = provider(lambda r: httpx.Response(200, content=body)).submissions_detail(
        "320193"
    )
    assert res.value.filings[0].primary_document == "a10k.htm"
