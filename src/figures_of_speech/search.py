from __future__ import annotations

import sqlite3
from typing import Any

from .models import SEARCH_DB_PATH


def search_corpus(
    query: str,
    figure: str | None = None,
    language: str | None = None,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """Query the local SQLite FTS5 corpus index using BM25 ranking."""
    if not SEARCH_DB_PATH.exists():
        raise FileNotFoundError(f"Search database not found at {SEARCH_DB_PATH}. Run 'figures-of-speech index' first.")

    conn = sqlite3.connect(SEARCH_DB_PATH)
    conn.row_factory = sqlite3.Row

    where_clauses = ["chunks_fts MATCH ?"]
    params: list[Any] = [query]
    if figure:
        where_clauses.append("c.figure = ?")
        params.append(figure)
    if language:
        where_clauses.append("c.language = ?")
        params.append(language)
    params.append(limit)

    sql = f"""
        SELECT
            c.source_id,
            c.figure,
            c.figure_name,
            c.title,
            c.language,
            c.is_translation,
            c.source_type,
            c.access_status,
            c.date,
            c.chunk_index,
            c.heading,
            c.text,
            bm25(chunks_fts, 0.5, 0.5, 1.5, 1.2, 1.0) AS rank
        FROM chunks_fts
        JOIN chunks c ON c.id = chunks_fts.rowid
        WHERE {' AND '.join(where_clauses)}
        ORDER BY rank
        LIMIT ?
    """
    rows = conn.execute(sql, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]
