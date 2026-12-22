"""Knowledge-base retrieval, scoped to one tenant.

A small TF-IDF-style keyword score keeps the project dependency-free. In production you would swap this
for embeddings (pgvector or Qdrant) behind the same function signature.
"""
import math
import re
from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import Article

STOP = set("the a an and or to of in on for is are was were be it this that my your our we you i me with at by "
           "from as have has had not no do does did can could would will please hi hello thanks".split())
MIN_SCORE = 0.15
SYNONYMS = {"internet": "network", "down": "outage", "offline": "outage", "wifi": "network", "broadband": "network",
            "money": "refund", "charged": "charge", "crash": "error", "crashes": "error"}


def tokens(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP and len(w) > 2]


def search_articles(session: Session, tenant_id: str, query: str, limit: int = 2) -> list[Article]:
    articles = session.scalars(select(Article).where(Article.tenant_id == tenant_id)).all()
    if not articles:
        return []
    docs = [Counter(tokens(a.title + " " + a.title + " " + a.body)) for a in articles]   # title counts double
    df = Counter(word for doc in docs for word in doc)
    query_words = set(tokens(query))
    query_words |= {SYNONYMS[w] for w in query_words if w in SYNONYMS}
    scored = []
    for article, doc in zip(articles, docs):
        length = sum(doc.values()) or 1
        score = sum((doc[w] / length) * math.log(1 + len(docs) / df[w]) for w in query_words if w in doc)
        scored.append((score * 10, article))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [article for score, article in scored[:limit] if score >= MIN_SCORE]
