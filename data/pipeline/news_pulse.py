import feedparser
import json
import os
import requests
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime

NYT_RSS_URL = "https://rss.nytimes.com/services/xml/rss/nyt/HomePage.xml"
OUTPUT_FILE = os.path.join(os.path.dirname(__file__), "..", "news_pulse_output.json")
LOOKBACK_MINUTES = 30
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; NewsPulse/1.0)"}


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

        articles.append(
            {
                "headline": entry.get("title", "").strip(),
                "date_published": published.isoformat(),
                "article_body": entry.get("summary", "").strip(),
                "article_url": entry.get("link", "").strip(),
                "date_ingested": ingested_at,
            }
        )

    return articles


def save(articles: list[dict], output_path: str) -> None:
    existing = []
    if os.path.exists(output_path):
        with open(output_path) as f:
            existing = json.load(f)

    seen = {(a["headline"], a["date_published"]) for a in existing}
    new_articles = [
        a for a in articles if (a["headline"], a["date_published"]) not in seen
    ]

    with open(output_path, "w") as f:
        json.dump(existing + new_articles, f, indent=2)

    return new_articles


def main():
    print(f"Fetching NYT headlines from the last {LOOKBACK_MINUTES} minutes...")
    articles = fetch_recent_headlines(NYT_RSS_URL, LOOKBACK_MINUTES)

    if not articles:
        print("No new articles found in the last 30 minutes.")
        return

    new_articles = save(articles, OUTPUT_FILE)
    print(f"Found {len(articles)} recent article(s), {len(new_articles)} new.")

    for a in articles:
        print(f"\n  [{a['date_published']}] {a['headline']}")
        if a["article_body"]:
            print(f"  {a['article_body'][:120]}...")

    print(f"\nSaved to {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
