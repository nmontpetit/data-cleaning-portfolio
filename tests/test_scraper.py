"""Offline tests for the scraper demo (no network: fixtures + pure functions)."""

import pandas as pd
import pytest

from scrapers.books_scraper import (
    RATING_WORDS, extract_for_analysis, scrape_catalog,
)

CATALOG_HTML = """
<html><body>
<article class="product_pod">
  <h3><a href="../../a-light-in-the-attic_1000/index.html" title="A Light in the Attic">A Light in the Attic</a></h3>
  <p class="price_color">£51.77</p>
  <p class="star-rating Three"></p>
  <p class="instock availability">In stock</p>
</article>
<article class="product_pod">
  <h3><a href="../../broken/index.html" title="Broken Card">Broken Card</a></h3>
  <p class="price_color">£1.00</p>
</article>
</body></html>
"""


def test_scrape_catalog_extracts_and_skips_malformed():
    rows = scrape_catalog(CATALOG_HTML)
    assert len(rows) == 1  # malformed card skipped, not crashed
    row = rows[0]
    assert row["title"] == "A Light in the Attic"
    assert row["price"] == "£51.77"
    assert row["rating"] == "Three"
    assert row["product_page"] == (
        "https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html")
    assert row["stock_count"] is None


def test_rating_words_cover_one_to_five():
    assert [RATING_WORDS[w] for w in ["One", "Two", "Three", "Four", "Five"]] \
        == [1, 2, 3, 4, 5]


def test_extract_for_analysis():
    raw = pd.DataFrame([
        {"title": "Book A", "price": "£51.77", "rating": "Three",
         "availability": "In stock (22 available)",
         "stock_count": "22", "product_page": "http://x/a"},
        {"title": "Book B", "price": "$12.99", "rating": "One",
         "availability": "In stock", "stock_count": "",
         "product_page": "http://x/b"},
    ])
    out = extract_for_analysis(raw)
    assert list(out.columns) == ["title", "price", "rating", "stock", "product_page"]
    # currency symbols stripped so the engine can coerce to numeric
    assert out.loc[0, "price"] == "51.77"
    assert out.loc[1, "price"] == "12.99"
    # word ratings -> numbers
    assert out.loc[0, "rating"] == "3"
    assert out.loc[1, "rating"] == "1"
    # availability prose -> stock count; missing count -> blank
    assert out.loc[0, "stock"] == "22"
    assert out.loc[1, "stock"] == ""
    # raw untouched
    assert raw.loc[0, "price"] == "£51.77"


@pytest.mark.parametrize("price,expected", [
    ("£51.77", "51.77"), ("$12.99", "12.99"),
    ("1,234.50", "1,234.50"), ("19", "19"), ("", ""),
])
def test_price_symbol_stripping(price, expected):
    raw = pd.DataFrame([{
        "title": "T", "price": price, "rating": "One",
        "availability": "In stock", "stock_count": "",
        "product_page": "http://x",
    }])
    assert extract_for_analysis(raw).loc[0, "price"] == expected
