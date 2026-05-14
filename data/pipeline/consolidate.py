"""
Reads news_pulse_output.json and groups articles that cover the same issue
using Jaccard similarity over extracted keywords (no LLM calls).

Output: news_consolidated_output.json — a list of topic clusters, each with
a generated topic label and the articles that belong to it.
"""

import json
import re
from collections import Counter
from pathlib import Path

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

# Similarity threshold: two articles are considered related if their keyword
# Jaccard similarity meets or exceeds this value.
DEFAULT_THRESHOLD = 0.12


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


def cluster_articles(articles: list, threshold: float) -> list[list[int]]:
    keyword_sets = []
    for article in articles:
        text = article.get("headline", "") + " " + article.get("article_body", "")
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

    return list(groups.values())


def make_topic_label(keyword_sets: list[set]) -> str:
    all_kw: list[str] = []
    for ks in keyword_sets:
        all_kw.extend(ks)
    top = [word for word, _ in Counter(all_kw).most_common(4)]
    return ", ".join(top)


def consolidate(
    input_path: str,
    output_path: str,
    threshold: float = DEFAULT_THRESHOLD,
) -> list:
    with open(input_path) as f:
        articles = json.load(f)

    clusters = cluster_articles(articles, threshold)

    keyword_sets = []
    for article in articles:
        text = article.get("headline", "") + " " + article.get("article_body", "")
        keyword_sets.append(extract_keywords(text))

    result = []
    for indices in sorted(clusters, key=min):
        cluster_kw = [keyword_sets[i] for i in indices]
        result.append(
            {
                "topic": make_topic_label(cluster_kw),
                "article_count": len(indices),
                "articles": [articles[i] for i in indices],
            }
        )

    with open(output_path, "w") as f:
        json.dump(result, f, indent=2)

    print(
        f"Consolidated {len(articles)} articles → {len(result)} clusters "
        f"(threshold={threshold})"
    )
    for c in result:
        print(f"  [{c['article_count']}] {c['topic']}")

    return result


if __name__ == "__main__":
    base = Path(__file__).parent.parent
    consolidate(
        input_path=str(base / "news_pulse_output.json"),
        output_path=str(base / "news_consolidated_output.json"),
    )
