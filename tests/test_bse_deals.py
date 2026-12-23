"""Unit tests for providers/bse_deals.py."""

import asyncio

from providers import bse_deals

SAMPLE_HTML = """
<html><body>
  <table id="layout">
    <tr><td>
      <table id="ContentPlaceHolder1_gvbulk_deals">
        <tr>
          <th>Deal Date</th><th>Security Code</th><th>Security Name</th>
          <th>Client Name</th><th>Deal Type *</th><th>Quantity</th><th>Price **</th>
        </tr>
        <tr>
          <td>23/12/2026</td><td>526433</td><td>ASMTEC</td>
          <td>ALPHA  FUNDS  LLP</td><td>B</td><td>3,00,000</td><td>6,889.05</td>
        </tr>
        <tr>
          <td>23/12/2026</td><td>500001</td><td>OTHER</td>
          <td>BETA CAPITAL</td><td>S</td><td>50,000</td><td>100.00</td>
        </tr>
        <tr>
          <td>23/12/2026</td><td>539946</td><td>UNTRACKED</td>
          <td>GAMMA INVEST</td><td>B</td><td>10,000</td><td>30.76</td>
        </tr>
        <tr>
          <td>23/12/2026</td><td>526433</td><td>ASMTEC</td>
          <td>BAD ROW</td><td>X</td><td>10,000</td><td>100.00</td>
        </tr>
        <tr>
          <td>23/12/2026</td><td>526433</td><td>ASMTEC</td>
          <td>ZERO QTY</td><td>S</td><td>0</td><td>100.00</td>
        </tr>
      </table>
    </td></tr>
  </table>
</body></html>
"""


class _FakeResponse:
    def __init__(self, body, status=200):
        self._body = body
        self.status = status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def text(self):
        return self._body


class _FakeSession:
    def __init__(self, response):
        self._response = response
        self.urls = []

    def get(self, url, headers=None, timeout=None):
        self.urls.append(url)
        return self._response


def test_parse_bse_bulk_deals_matches_ticker_and_code_and_skips_invalid():
    rows = bse_deals.parse_bse_bulk_deals_html(
        SAMPLE_HTML,
        tracked={"ASMTEC": "ASM Technologies", "BEL": "Bharat Electronics"},
        by_code={"500001": ("BEL", "Bharat Electronics")},
    )
    assert len(rows) == 2
    assert rows[0] == {
        "ticker": "ASMTEC",
        "company": "ASM Technologies",
        "headline": "ALPHA FUNDS LLP buy 300,000 shares in ASM Technologies (bulk)",
        "participant": "ALPHA FUNDS LLP",
        "buyer": "ALPHA FUNDS LLP",
        "seller": None,
        "action": "Buy",
        "quantity": 300000,
        "price": 6889.05,
        "value_cr": 206.672,
        "deal_type": "Bulk",
        "source": "BSE",
        "source_url": bse_deals.BULK_DEALS_URL,
        "confidence": "exchange_disclosed",
        "date": "23/12/2026",
    }
    assert rows[1]["ticker"] == "BEL"
    assert rows[1]["action"] == "Sell"
    assert rows[1]["buyer"] is None
    assert rows[1]["seller"] == "BETA CAPITAL"
    assert rows[1]["quantity"] == 50000


def test_parse_bse_bulk_deals_handles_fallback_table_and_empty():
    fallback_html = SAMPLE_HTML.replace('id="ContentPlaceHolder1_gvbulk_deals"', "")
    rows = bse_deals.parse_bse_bulk_deals_html(
        fallback_html, tracked={"ASMTEC": "ASM Technologies"}
    )
    assert len(rows) == 1
    assert rows[0]["ticker"] == "ASMTEC"
    assert bse_deals.parse_bse_bulk_deals_html("", {"ASMTEC": "ASM"}) == []
    assert bse_deals.parse_bse_bulk_deals_html("<html></html>", {"ASMTEC": "ASM"}) == []


def test_fetch_bse_deals_async_returns_rows_and_fails_closed():
    wl = {"tech": [{"ticker": "ASMTEC", "name": "ASM Technologies"}]}
    ok_session = _FakeSession(_FakeResponse(SAMPLE_HTML, status=200))
    rows = asyncio.run(bse_deals.fetch_bse_deals_async(ok_session, wl))
    assert ok_session.urls == [bse_deals.BULK_DEALS_URL]
    assert len(rows) == 1

    bad_session = _FakeSession(_FakeResponse("blocked", status=403))
    assert asyncio.run(bse_deals.fetch_bse_deals_async(bad_session, wl)) == []
