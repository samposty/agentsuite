import sqlite3
import feedparser
import os
import requests
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime

NYT_RSS_URL = "https://rss.nytimes.com/services/xml/rss/nyt/HomePage.xml"
DB_PATH = os.path.join(os.path.dirname(__file__), "..", "agentboard.db")
LOOKBACK_MINUTES = 360
RETENTION_DAYS = 10
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; NewsPulse/1.0)"}


def open_db(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS articles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            headline TEXT NOT NULL,
            date_published TEXT NOT NULL,
            article_body TEXT,
            article_url TEXT UNIQUE NOT NULL,
            date_ingested TEXT NOT NULL
        )
    """)
    conn.commit()
    return conn


def fetch_recent_headlines(feed_url: str, lookback_minutes: int) -> list[dict]:
    response = requests.get(feed_url, headers=HEADERS, timeout=15)
    response.raise_for_status()
    feed = feedparser.parse(response.content)
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=lookback_minutes)
    ingested_at = datetime.now(timezone.utc).isoformat()

    articles = []
    for entry in feed.entries:
        try:
            published = parsedate_to_datetime(entry.get("published", ""))
        except Exception:
            continue

        if published < cutoff:
            continue

        articles.append({
            "headline": entry.get("title", "").strip(),
            "date_published": published.isoformat(),
            "article_body": entry.get("summary", "").strip(),
            "article_url": entry.get("link", "").strip(),
            "date_ingested": ingested_at,
        })

    return articles


def save(articles: list[dict], db_path: str) -> list[dict]:
    conn = open_db(db_path)
    cutoff = (datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)).isoformat()

    conn.execute("DELETE FROM articles WHERE date_published < ?", (cutoff,))

    new_articles = []
    for a in articles:
        try:
            conn.execute(
                "INSERT INTO articles (headline, date_published, article_body, article_url, date_ingested) "
                "VALUES (?, ?, ?, ?, ?)",
                (a["headline"], a["date_published"], a["article_body"], a["article_url"], a["date_ingested"])
            )
            new_articles.append(a)
        except sqlite3.IntegrityError:
            pass  # duplicate article_url

    conn.commit()
    conn.close()
    return new_articles


def main():
    print(f"Fetching NYT headlines from the last {LOOKBACK_MINUTES} minutes...")
    articles = fetch_recent_headlines(NYT_RSS_URL, LOOKBACK_MINUTES)

    if not articles:
        print(f"No new articles found in the last {LOOKBACK_MINUTES} minutes.")
        return

    new_articles = save(articles, DB_PATH)
    print(f"Found {len(articles)} recent article(s), {len(new_articles)} new.")

    for a in articles:
        print(f"\n  [{a['date_published']}] {a['headline']}")
        if a["article_body"]:
            print(f"  {a['article_body'][:120]}...")

    print(f"\nSaved to {DB_PATH}")


if __name__ == "__main__":
    main()
