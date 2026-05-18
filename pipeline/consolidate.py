"""
Reads articles from SQLite and groups articles that cover the same issue
using Jaccard similarity over extracted keywords (no LLM calls).

Writes topic clusters to the clusters and cluster_articles tables in agentboard.db,
then touches .consolidate_ts so the server knows to push an SSE update.
"""

import sqlite3
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(__file__).parent.parent / "agentboard.db"
SENTINEL = Path(__file__).parent.parent / ".consolidate_ts"

STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "in", "on", "at", "to", "for",
    "of", "with", "by", "from", "up", "about", "into", "through", "during",
    "is", "are", "was", "were", "be", "been", "being", "have", "has", "had",
    "do", "does", "did", "will", "would", "could", "should", "may", "might",
    "shall", "can", "it", "its", "that", "this", "these", "those",
    "i", "me", "my", "we", "our", "you", "your", "he", "him", "his",
    "she", "her", "they", "them", "their", "what", "which", "who", "whom",
    "when", "where", "why", "how", "all", "each", "every", "both", "few",
    "more", "most", "other", "some", "such", "no", "not", "only", "same",
    "so", "than", "too", "very", "just", "because", "as", "until", "while",
    "after", "before", "since", "said", "say", "says", "also", "if", "then",
    "now", "one", "two", "three", "first", "last", "over", "under", "again",
    "once", "here", "there", "new", "s", "t",
}

DEFAULT_THRESHOLD = 0.12


def open_db(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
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
    conn.execute("""
        CREATE TABLE IF NOT EXISTS clusters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            topic TEXT NOT NULL UNIQUE
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS cluster_articles (
            cluster_id INTEGER NOT NULL REFERENCES clusters(id) ON DELETE CASCADE,
            article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
            PRIMARY KEY (cluster_id, article_id)
        )
    """)
    conn.commit()
    return conn


def extract_keywords(text: str) -> set[str]:
    words = re.findall(r"[a-zA-Z]+", text.lower())
    return {w for w in words if w not in STOPWORDS and len(w) > 2}


def jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _find(parent: list, x: int) -> int:
    while parent[x] != x:
        parent[x] = parent[parent[x]]
        x = parent[x]
    return x


def cluster_articles(articles: list, threshold: float) -> tuple[list[list[int]], list[set]]:
    keyword_sets = []
    for article in articles:
        text = article["headline"] + " " + (article["article_body"] or "")
        keyword_sets.append(extract_keywords(text))

    parent = list(range(len(articles)))

    for i in range(len(articles)):
        for j in range(i + 1, len(articles)):
            if jaccard(keyword_sets[i], keyword_sets[j]) >= threshold:
                ri, rj = _find(parent, i), _find(parent, j)
                if ri != rj:
                    parent[ri] = rj

    groups: dict[int, list[int]] = {}
    for i in range(len(articles)):
        root = _find(parent, i)
        groups.setdefault(root, []).append(i)

    return list(groups.values()), keyword_sets


def make_topic_label(keyword_sets: list[set]) -> str:
    all_kw: list[str] = []
    for ks in keyword_sets:
        all_kw.extend(ks)
    top = [word for word, _ in Counter(all_kw).most_common(4)]
    return ", ".join(top)


def consolidate(db_path=DB_PATH, threshold: float = DEFAULT_THRESHOLD) -> list:
    conn = open_db(str(db_path))

    rows = conn.execute(
        "SELECT id, headline, article_body FROM articles ORDER BY date_published ASC"
    ).fetchall()
    articles = [dict(r) for r in rows]

    if not articles:
        print("No articles to consolidate.")
        conn.close()
        return []

    groups, keyword_sets = cluster_articles(articles, threshold)

    conn.execute("DELETE FROM clusters")

    result = []
    for indices in sorted(groups, key=min):
        cluster_kw = [keyword_sets[i] for i in indices]
        topic = make_topic_label(cluster_kw)

        cursor = conn.execute("INSERT INTO clusters (topic) VALUES (?)", (topic,))
        cluster_id = cursor.lastrowid

        for i in indices:
            conn.execute(
                "INSERT INTO cluster_articles (cluster_id, article_id) VALUES (?, ?)",
                (cluster_id, articles[i]["id"])
            )

        result.append({"topic": topic, "article_count": len(indices)})

    conn.commit()
    conn.close()

    SENTINEL.write_text(datetime.now(timezone.utc).isoformat())

    print(f"Consolidated {len(articles)} articles → {len(result)} clusters (threshold={threshold})")
    for c in result:
        print(f"  [{c['article_count']}] {c['topic']}")

    return result


if __name__ == "__main__":
    consolidate()
