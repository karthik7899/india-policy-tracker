import pytest
from unittest.mock import patch
import datetime
from providers.rss import clean_news_item


class DotDict(dict):
    def __getattr__(self, attr):
        return self.get(attr)

    def __setattr__(self, key, value):
        self.__setitem__(key, value)


class MockDate(datetime.date):
    @classmethod
    def today(cls):
        return cls(2024, 1, 10)


class MockDateTime(datetime.datetime):
    @classmethod
    def now(cls):
        return cls(2024, 1, 10, 10, 0, 0)


@pytest.fixture(autouse=True)
def mock_datetime():
    with patch("scraper.datetime.date", MockDate), patch(
        "scraper.datetime.datetime", MockDateTime
    ):
        yield


def test_clean_news_item_basic():
    entry = DotDict(
        {
            "title": "Reliance announces new project - Financial Times",
            "link": "http://example.com",
            "published": "Tue, 09 Jan 2024 10:00:00 GMT",
            "published_parsed": (2024, 1, 9, 10, 0, 0, 1, 9, 0),
            "summary": "This is a great positive news.",
            "source": DotDict({"title": "Financial Times"}),
        }
    )

    result = clean_news_item(entry, "Reliance")

    assert result is not None
    assert result["title"] == "Reliance announces new project"
    assert result["source"] == "Financial Times"
    assert result["link"] == "http://example.com"
    assert result["date"] == "09 Jan 2024"
    assert result["impact"] == "Positive"
    assert result["relevance"] == "Reliance"


def test_clean_news_item_no_dash_in_title():
    entry = DotDict(
        {
            "title": "Tata Motors launches new EV",
            "link": "http://example.com/tata",
            "published": "Tue, 09 Jan 2024 10:00:00 GMT",
            "published_parsed": (2024, 1, 9, 10, 0, 0, 1, 9, 0),
            "summary": "Delay in production reported.",
            "source": DotDict({"title": "Auto News"}),
        }
    )

    result = clean_news_item(entry, "Tata Motors")

    assert result is not None
    assert result["title"] == "Tata Motors launches new EV"
    assert result["source"] == "Auto News"
    assert result["impact"] == "Negative"


def test_clean_news_item_no_source_provided():
    entry = DotDict(
        {
            "title": "Infosys secures new deal",
            "link": "http://example.com/infy",
            "published": "Tue, 09 Jan 2024 10:00:00 GMT",
            "published_parsed": (2024, 1, 9, 10, 0, 0, 1, 9, 0),
            "summary": "This is neutral text.",
        }
    )

    result = clean_news_item(entry, "Infosys")

    assert result is not None
    assert result["title"] == "Infosys secures new deal"
    assert result["source"] == "Finance Media"


def test_clean_news_item_older_than_7_days():
    entry = DotDict(
        {
            "title": "Old News - Some Source",
            "published": "Mon, 01 Jan 2024 10:00:00 GMT",
            "published_parsed": (2024, 1, 1, 10, 0, 0, 0, 1, 0),
            "summary": "Summary",
        }
    )

    result = clean_news_item(entry, "Any")

    assert result is None


def test_clean_news_item_exactly_7_days():
    entry = DotDict(
        {
            "title": "7 Days Ago News - Some Source",
            "published": "Wed, 03 Jan 2024 10:00:00 GMT",
            "published_parsed": (2024, 1, 3, 10, 0, 0, 2, 3, 0),
            "summary": "Summary",
        }
    )

    result = clean_news_item(entry, "Any")

    assert result is not None
    assert result["date"] == "03 Jan 2024"


def test_clean_news_item_missing_published_date():
    entry = DotDict(
        {
            "title": "No Date News - Source",
            "summary": "Summary",
        }
    )

    result = clean_news_item(entry, "Any")

    assert result is not None
    assert result["date"] == "10 Jan 2024"


def test_clean_news_item_invalid_published_parsed():
    entry = DotDict(
        {
            "title": "Invalid Parsed Date News - Source",
            "published": "Some string",
            "published_parsed": None,
            "summary": "Summary",
        }
    )

    result = clean_news_item(entry, "Any")

    assert result is not None
    assert result["date"] == "10 Jan 2024"


def test_clean_news_item_exception_in_date_parsing():
    entry = DotDict(
        {
            "title": "Exception in Date News - Source",
            "published": "Some string",
            "published_parsed": (2024, 1),
            "summary": "Summary",
        }
    )

    result = clean_news_item(entry, "Any")

    assert result is not None
    assert result["date"] == "10 Jan 2024"


# --- corporate filings: exchange primary, news fallback ------------------
#
# The merge is the contract worth pinning. NSE refuses cloud IPs often
# enough that the fallback is not hypothetical, and the failure that would
# hurt is a silent one: an empty filings section on a day the exchange
# happened to block us.


def _news_filing(name="Reported filing"):
    return {
        "company": "Some Co",
        "filing": name,
        "industry": "Corporate",
        "date": "10 Jan 2024",
        "source": "Economic Times",
        "link": "http://example.com/news",
    }


def _nse_filing(name="Awarding of Order / Receipt of Order"):
    return {
        "company": "Tata Motors",
        "filing": name,
        "industry": "Automotive",
        "date": "10 Jan 2024",
        "source": "NSE",
        "link": "https://nsearchives.nseindia.com/corporate/x.pdf",
    }


def _run_filings(nse_result, news_result, bse_result=None):
    """Every source must be stubbed. Leaving one unpatched sends the suite to
    the real exchange: that mistake took this file from 1.7s to 116s, and in
    CI it would read as a flaky test rather than a live network call."""
    import asyncio
    import scraper

    async def fake_news(session, watchlist):
        return news_result

    # BSE is switched off in production (providers/bse_announcements.py);
    # these tests cover how its filings merge if it is ever switched back on.
    with patch.object(
        scraper, "nse_fetch_filings", return_value=nse_result
    ), patch.object(
        scraper, "bse_fetch_filings", return_value=bse_result or []
    ), patch.object(
        scraper, "_fetch_filing_news_async", fake_news
    ), patch.object(
        scraper.bse_announcements, "BSE_ENABLED", True
    ):
        return asyncio.run(scraper.fetch_exchange_filings_async(None, {}))


def test_bse_is_not_called_while_switched_off():
    """Every call met BSE's bot filter; it is off, and must stay unasked."""
    import asyncio
    import scraper

    async def fake_news(session, watchlist):
        return []

    with patch.object(scraper, "nse_fetch_filings", return_value=[]), patch.object(
        scraper, "bse_fetch_filings", side_effect=AssertionError("BSE was called")
    ), patch.object(scraper, "_fetch_filing_news_async", fake_news):
        assert asyncio.run(scraper.fetch_exchange_filings_async(None, {})) == []


def test_filings_merge_both_sources():
    out = _run_filings([_nse_filing()], [_news_filing()])
    assert len(out) == 2
    assert {f["source"] for f in out} == {"NSE", "Economic Times"}


def test_filings_survive_a_blocked_exchange():
    """A blocked NSE degrades the section; it must not empty it."""
    out = _run_filings([], [_news_filing()])
    assert len(out) == 1
    assert out[0]["source"] == "Economic Times"


def test_filings_work_with_no_news_coverage():
    out = _run_filings([_nse_filing()], [])
    assert len(out) == 1
    assert out[0]["source"] == "NSE"


def test_exchange_record_wins_a_duplicate():
    """Same company AND subject from both sides keeps the primary version —
    the one with the exact symbol match and the filed PDF.

    Both halves of the key are needed. Subject alone collapses a trading day
    (see below); it also means cross-source dedupe only fires when the news
    path's fuzzy title match produced the same company string NSE uses, which
    is a real limit rather than an oversight. main.py already dedupes the
    merged history on ["company", "filing"], and disagreeing with it here
    would only move the duplicate one stage downstream."""
    duplicate = "Awarding of Order / Receipt of Order"
    news = dict(_news_filing(duplicate), company="Tata Motors")
    out = _run_filings([_nse_filing(duplicate)], [news])
    assert len(out) == 1
    assert out[0]["source"] == "NSE"
    assert out[0]["industry"] == "Automotive"


def test_filings_are_capped():
    many_nse = [_nse_filing(f"NSE filing {i}") for i in range(8)]
    many_news = [_news_filing(f"News filing {i}") for i in range(8)]
    out = _run_filings(many_nse, many_news)
    assert len(out) == 10
    # The cap must not spend itself on the weaker source.
    assert sum(1 for f in out if f["source"] == "NSE") == 8


def test_same_subject_from_two_companies_is_not_collapsed():
    """NSE stamps a coarse category on many records, so a text-only dedupe
    key silently reduces a whole trading day to one row."""
    shared = "Board Meeting Intimation"
    a = dict(_nse_filing(shared), company="Tata Motors")
    b = dict(_nse_filing(shared), company="Infosys")
    out = _run_filings([a, b], [])
    assert len(out) == 2
    assert {f["company"] for f in out} == {"Tata Motors", "Infosys"}


def _bse_filing(name="BSE-only filing"):
    return {
        "company": "Some BSE Co",
        "filing": name,
        "industry": "Corporate",
        "date": "10 Jan 2024",
        "source": "BSE",
        "link": "https://www.bseindia.com/x.pdf",
    }


def test_all_three_sources_merge():
    out = _run_filings([_nse_filing()], [_news_filing()], [_bse_filing()])
    assert {f["source"] for f in out} == {"NSE", "BSE", "Economic Times"}


def test_bse_carries_the_section_when_nse_is_blocked():
    """Either exchange can refuse a cloud IP on any given day."""
    out = _run_filings([], [], [_bse_filing()])
    assert len(out) == 1
    assert out[0]["source"] == "BSE"


def test_exchanges_outrank_news_for_the_cap():
    many_nse = [_nse_filing(f"NSE {i}") for i in range(6)]
    many_bse = [_bse_filing(f"BSE {i}") for i in range(6)]
    many_news = [_news_filing(f"News {i}") for i in range(6)]
    out = _run_filings(many_nse, many_news, many_bse)
    assert len(out) == 10
    assert all(f["source"] in ("NSE", "BSE") for f in out)


# --- source starvation and holdings ranking -------------------------------
#
# Measured in production on 2026-09-09: dashboard_data.json carried 40
# corporate filings, every single one from NSE, on a pipeline where the BSE
# provider was working. Concatenating `nse + bse` and taking the first ten
# meant NSE's hundreds of records consumed every slot. The section looked
# healthy the whole time.


def test_nse_cannot_starve_bse():
    """The production bug. NSE returns hundreds of records a day; BSE must
    still reach a ten-row section."""
    many_nse = [_nse_filing(f"NSE {i}") for i in range(200)]
    out = _run_filings(many_nse, [], [_bse_filing("BSE only")])
    assert any(f["source"] == "BSE" for f in out), "BSE starved by NSE volume"


def test_sources_alternate_within_a_tier():
    out = _run_filings(
        [_nse_filing(f"NSE {i}") for i in range(5)],
        [],
        [_bse_filing(f"BSE {i}") for i in range(5)],
    )
    assert [f["source"] for f in out[:4]] == ["NSE", "BSE", "NSE", "BSE"]


def test_holdings_outrank_everything_else():
    """A filing about a stock we own beats one about a company we have never
    heard of, whichever exchange published it."""
    import scraper

    watchlist = {"Auto": [{"ticker": "TATAMOTORS", "name": "Tata Motors"}]}
    ours = dict(_bse_filing("Order received"), company="Tata Motors")
    theirs = [_nse_filing(f"NSE {i}") for i in range(20)]

    async def fake_news(session, wl):
        return []

    import asyncio
    from unittest.mock import patch as _patch

    with _patch.object(
        scraper, "nse_fetch_filings", return_value=theirs
    ), _patch.object(scraper, "bse_fetch_filings", return_value=[ours]), _patch.object(
        scraper, "_fetch_filing_news_async", fake_news
    ), _patch.object(
        scraper.bse_announcements, "BSE_ENABLED", True
    ):
        out = asyncio.run(scraper.fetch_exchange_filings_async(None, watchlist))

    assert out[0]["company"] == "Tata Motors"


def test_holding_names_reads_the_watchlist():
    import scraper

    assert scraper.holding_names(
        {"A": [{"name": "Tata Motors"}, {"ticker": "X"}], "B": [None, {"name": "Infy"}]}
    ) == {"Tata Motors", "Infy"}
    assert scraper.holding_names(None) == set()


def test_clean_news_item_strips_markup_and_unescapes_entities():
    """Google News titles arrive with markup and HTML entities in them. Left
    alone they reach the email as literal <b> tags and &amp;, so the stripping
    is display correctness rather than tidiness."""
    entry = DotDict(
        {
            "title": "<b>Tech Update</b> &amp; More - NewsSource",
            "link": "http://example.com",
            "published": "Tue, 09 Jan 2024 10:00:00 GMT",
            "published_parsed": (2024, 1, 9, 10, 0, 0, 1, 9, 0),
            "summary": "<p>A summary with <i>HTML</i> &amp; stuff.</p>",
        }
    )

    result = clean_news_item(entry, "Tech")

    assert result["title"] == "Tech Update & More"
    # The trailing " - NewsSource" is still read as the source, markup or not.
    assert result["source"] == "NewsSource"


def test_clean_news_item_drops_the_read_more_tail_before_sentiment():
    """Feed summaries end in a truncation marker ("... Read more"). It carries
    no sentiment but does reach analyze_sentiment, so it is stripped first."""
    from unittest.mock import patch as _patch

    entry = DotDict(
        {
            "title": "Article Title",
            "link": "http://example.com",
            "published": "Tue, 09 Jan 2024 10:00:00 GMT",
            "published_parsed": (2024, 1, 9, 10, 0, 0, 1, 9, 0),
            "summary": "This is a summary that gets cut off... Read more",
        }
    )

    with _patch("providers.rss.analyze_sentiment", return_value="Neutral") as sentiment:
        clean_news_item(entry, "Article")

    sentiment.assert_called_once_with(
        "Article Title", "This is a summary that gets cut off"
    )


def test_every_company_tied_to_a_holding_is_searched():
    """One search used to cover the first 12 anchors alphabetically; Nvidia,
    TSMC and Samsung were never searched, and no holding's partner was."""
    from scraper import company_queries, watched_company_names

    graph = {
        "edges": [
            {"src": "Corning", "dst": "OPTIEMUS", "type": "partner"},
            {"src": "copper", "dst": "clean_energy", "type": "input_cost"},
        ]
        + [
            {
                "src": f"Anchor {i:02d}",
                "dst": "semiconductors_equipment",
                "type": "anchor_demand",
            }
            for i in range(20)
        ]
    }
    names = watched_company_names(
        graph, holdings=["OPTIEMUS"], extra=["Amber Enterprises"]
    )
    assert "Corning" in names and "Amber Enterprises" in names
    assert "OPTIEMUS" not in names and "copper" not in names
    queries = company_queries(names)
    assert all(any(f'"{n}"' in q for q in queries) for n in names)
    assert all(q.count('" OR "') < 8 for q in queries)  # eight names at most
    # Results and demand, not only deals: "Corning sales fall" is the news.
    assert all("sales OR revenue" in q for q in queries)


def test_fetch_query_feed_async_calls_utils_fetch_text_async(monkeypatch):
    import asyncio
    from providers.rss import fetch_query_feed_async

    seen = []
    xml = (
        "<rss><channel><item>"
        "<title>HAL - Tejas order boost - Livemint</title>"
        "<link>https://example.com/1</link>"
        "<pubDate>Tue, 22 Dec 2026 00:00:00 GMT</pubDate>"
        "<description>Order details</description>"
        "</item></channel></rss>"
    )

    async def fake_fetch(session, url, timeout=15):
        seen.append(url)
        return 200, xml

    monkeypatch.setattr("utils.fetch_text_async", fake_fetch)
    sector, items = asyncio.run(fetch_query_feed_async(None, "defence", "HAL"))
    assert sector == "defence"
    assert len(seen) == 1 and "news.google.com" in seen[0]
    assert items[0]["title"] == "HAL - Tejas order boost"
    assert items[0]["source"] == "Livemint"


def test_scraper_rss_parsers_preserve_internal_dashes(monkeypatch):
    import asyncio
    import scraper

    rss_xml = (
        "<rss><channel><item>"
        "<title>HAL - Tejas block deal buys stake - Economic Times</title>"
        "<link>https://example.com/2</link>"
        "<pubDate>Mon, 21 Dec 2026 10:00:00 GMT</pubDate>"
        '<source url="https://et.example">Economic Times</source>'
        "</item></channel></rss>"
    )
    sebi_xml = (
        "<rss><channel><item>"
        "<title>SEBI | ABC - Defence Fund SID - SEBI</title>"
        "<link>https://www.sebi.gov.in/sid</link>"
        "<pubDate>Mon, 21 Dec 2026 10:00:00 GMT</pubDate>"
        "</item></channel></rss>"
    )

    async def fake_fetch(session, url, timeout=15):
        return 200, (sebi_xml if "sebi.gov.in" in url else rss_xml)

    monkeypatch.setattr("utils.fetch_text_async", fake_fetch)
    wl = {"aerospace_defence": [{"ticker": "HAL", "name": "Hindustan Aeronautics"}]}

    g_items = asyncio.run(scraper.fetch_global_event_feeds_async(None))
    assert any(i["title"] == "HAL - Tejas block deal buys stake" for i in g_items)

    s_items = asyncio.run(
        scraper.fetch_state_policy_async(None, today=datetime.date(2026, 12, 22))
    )
    assert any(i["title"] == "HAL - Tejas block deal buys stake" for i in s_items)

    agrees, launches = asyncio.run(scraper.fetch_advanced_rss_feeds_async(None, wl))
    assert any(a["title"] == "HAL - Tejas block deal buys stake" for a in agrees)
    assert any(l["product"] == "HAL - Tejas block deal buys stake" for l in launches)

    f_items = asyncio.run(scraper._fetch_filing_news_async(None, wl))
    assert any(f["filing"] == "HAL - Tejas block deal buys stake" for f in f_items)

    inst = asyncio.run(scraper.fetch_institutional_activity_async(None, wl))
    assert any(i["headline"] == "HAL - Tejas block deal buys stake" for i in inst)

    with patch("analysis.feed_filters.is_sebi_fund_filing", return_value=True):
        sebi = asyncio.run(scraper.check_sebi_sid_filings_async(None))
    assert sebi and sebi[0]["fund_name"] == "ABC - Defence Fund SID"


def test_fetch_exchange_filings_uses_nse_override_without_calling_nse():
    import asyncio
    import scraper

    wl = {"aerospace_defence": [{"ticker": "HAL", "name": "Hindustan Aeronautics"}]}
    override = [
        {
            "company": "Hindustan Aeronautics",
            "filing": "Override filing",
            "industry": "aerospace_defence",
            "date": "22 Dec 2026",
            "source": "NSE",
            "link": "https://nsearchives.nseindia.com/hal.pdf",
        }
    ]
    held_out = []

    async def no_news(session, watchlist):
        return []

    with patch.object(
        scraper, "nse_fetch_filings", side_effect=AssertionError("NSE called")
    ), patch.object(scraper, "_fetch_filing_news_async", no_news), patch.object(
        scraper.bse_announcements, "BSE_ENABLED", False
    ):
        out = asyncio.run(
            scraper.fetch_exchange_filings_async(
                None, wl, held_out=held_out, nse_filings_override=override
            )
        )
    assert len(out) == 1 and out[0]["filing"] == "Override filing"
    assert len(held_out) == 1 and held_out[0]["ticker"] == "HAL"
