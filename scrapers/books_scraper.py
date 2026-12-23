#!/usr/bin/env python
"""Demo web scraper: books.toscrape.com -> raw CSV -> clean CSV via dataclean.

Shows the full sellable pipeline behind the "scrape any website into a clean
Excel or CSV file" service:

  1. SCRAPE   - fetch catalog pages, then each product page for the stock count
                (catalog cards don't publish it) - requests + BeautifulSoup,
                the standard client-side stack.
  2. RAW      - write the data exactly as found on the page (currency strings,
                word ratings, availability prose) - what a naive scrape gives you.
  3. EXTRACT  - scraped fields aren't analysis-ready: ratings are words, prices
                carry currency symbols, availability is prose. Pull the
                numbers out and keep the originals alongside.
  4. CLEAN    - run the same DataCleaner engine used for the cleaning gig;
                every change audited.
  5. DELIVER  - clean.csv, data-dictionary.csv, summary.md (change log), audit.json.

books.toscrape.com is a sandbox site built for scraping demos - safe to run,
safe to show clients.

Usage:
    uv run scrapers/books_scraper.py            # scrape 2 pages -> scrapers/output/
    uv run scrapers/books_scraper.py --pages 5  # more pages
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

import pandas as pd
import requests
from bs4 import BeautifulSoup

from dataclean import ColumnRule, DataCleaner

BASE_URL = "https://books.toscrape.com/catalogue/page-{n}.html"

# What the page actually holds: prices as currency strings ("£51.77"),
# ratings as words ("Three"), availability as prose ("In stock").
RAW_COLUMNS = ["title", "price", "rating", "availability", "stock_count",
               "product_page"]

RATING_WORDS = {"One": 1, "Two": 2, "Three": 3, "Four": 4, "Five": 5}


def scrape_catalog(html: str) -> list[dict]:
    """One catalog page -> book cards (no stock counts - cards don't show them)."""
    soup = BeautifulSoup(html, "html.parser")
    rows = []
    for article in soup.select("article.product_pod"):
        title_tag = article.select_one("h3 a")
        price_tag = article.select_one("p.price_color")
        rating_tag = article.select_one("p.star-rating")
        avail_tag = article.select_one("p.instock.availability")
        if not (title_tag and price_tag and rating_tag and avail_tag):
            continue  # skip malformed cards rather than crash - same rule as real jobs
        rows.append({
            "title": title_tag.get("title", "").strip(),
            "price": price_tag.get_text(strip=True),
            "rating": rating_tag.get("class", ["", "None"])[-1],
            "availability": avail_tag.get_text(strip=True),
            "product_page": "https://books.toscrape.com/catalogue/"
                            + title_tag.get("href", "").replace("../../", ""),
            "stock_count": None,  # fetched from the product page below
        })
    return rows


def fill_stock_counts(rows: list[dict], session: requests.Session,
                      delay: float = 0.15) -> None:
    """Product pages publish 'In stock (19 available)'; catalog cards don't."""
    for row in rows:
        try:
            resp = session.get(row["product_page"], timeout=30)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.content, "html.parser")
            table = soup.select_one("table.table-striped")
            for tr in table.select("tr"):
                if tr.th.get_text(strip=True) == "Availability":
                    row["availability"] = tr.td.get_text(strip=True)
                    break
            row["stock_count"] = row["availability"].split("(")[1].split()[0] \
                if "(" in row["availability"] else ""
        except requests.RequestException:
            row["stock_count"] = ""  # keep the row, flag the miss - never crash mid-job
        time.sleep(delay)  # be polite: throttle per-request


def scrape(pages: int) -> list[dict]:
    rows: list[dict] = []
    session = requests.Session()
    session.headers["User-Agent"] = "data-cleaning-portfolio demo scraper"
    for n in range(1, pages + 1):
        resp = session.get(BASE_URL.format(n=n), timeout=30)
        resp.raise_for_status()
        page_rows = scrape_catalog(resp.content)  # bytes: let BS4 detect encoding
        if not page_rows:
            break  # ran off the end of the catalog
        rows.extend(page_rows)
        print(f"page {n}: {len(page_rows)} books")
    print("fetching stock counts from product pages...")
    fill_stock_counts(rows, session)
    return rows


def extract_for_analysis(raw: pd.DataFrame) -> pd.DataFrame:
    """Scraped fields -> analysis-ready columns. Originals stay in the raw export.

    - price "£51.77" -> "51.77" (the engine's currency coercion covers $ and
      commas; the GBP symbol is stripped here, where the data came from).
    - rating "Three" -> "3".
    - availability "In stock (19 available)" -> stock "19".
    """
    df = raw.copy()
    df["price"] = df["price"].astype(str).str.replace(
        "^[^0-9.]+", "", regex=True)
    df["rating"] = df["rating"].map(lambda w: str(RATING_WORDS.get(w, "")))
    df["stock"] = df["availability"].map(
        lambda v: v.split("(")[1].split()[0] if "(" in str(v) else "")
    return df[["title", "price", "rating", "stock", "product_page"]]


# Cleaning rules: extracted fields -> validated, analysis-ready output.
def build_cleaner() -> DataCleaner:
    return DataCleaner([
        ColumnRule("title", dtype="text", required=True),
        ColumnRule("price", dtype="number", currency=True),
        ColumnRule("rating", dtype="number"),
        ColumnRule("stock", dtype="number"),
        ColumnRule("product_page", dtype="text"),
    ])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pages", type=int, default=2, help="catalog pages to scrape")
    ap.add_argument("--out", default="scrapers/output", help="output directory")
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    rows = scrape(args.pages)
    if not rows:
        raise SystemExit("no rows scraped - site unreachable?")

    # -- raw: exactly what the pages gave us, no edits ------------------------
    raw = pd.DataFrame(rows, columns=RAW_COLUMNS)
    raw_path = out / "scraped_books_raw.csv"
    raw.to_csv(raw_path, index=False)
    print(f"raw -> {raw_path} ({len(raw)} rows)")

    # -- extract + clean: same audited engine as the cleaning gig -------------
    prepared_path = out / "scraped_books_prepared.csv"
    extract_for_analysis(raw).to_csv(prepared_path, index=False)
    cleaner = build_cleaner().from_csv(prepared_path)
    cleaner.clean()
    cleaner.export(out)
    changes = sum(e.count for e in cleaner.audit if e.step != "profile")
    print(f"clean -> {out}/clean.csv, {changes} documented changes "
          f"(see {out}/summary.md)")


if __name__ == "__main__":
    main()
