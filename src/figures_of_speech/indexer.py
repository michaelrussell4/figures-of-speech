from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .cleaner import build_manifest
from .models import (
    CORPUS_DIR,
    SEARCH_DB_PATH,
    SITE_MANIFEST_PATH,
    SITE_SEARCH_INDEX_PATH,
    load_registries,
    parse_frontmatter,
)


def _chunk_markdown(body: str, target_words: int = 240, max_words: int = 340) -> list[dict[str, str]]:
    """Split Markdown body into coherent, heading-aware passages."""
    chunks: list[dict[str, str]] = []
    current_heading = "Document Text"
    buf_words: list[str] = []
    buf_paras: list[str] = []

    def flush() -> None:
        if not buf_paras:
            return
        text = "\n\n".join(buf_paras).strip()
        if text:
            chunks.append({"heading": current_heading, "text": text})
        buf_words.clear()
        buf_paras.clear()

    paragraphs = re.split(r"\n{2,}", body.strip())
    for para in paragraphs:
        p = para.strip()
        if not p:
            continue
        heading_match = re.match(r"^(#{1,4})\s+(.+)$", p)
        if heading_match:
            if len(buf_words) >= 80:
                flush()
            current_heading = heading_match.group(2).strip()
            continue

        p_words = p.split()
        if len(buf_words) + len(p_words) > max_words and buf_paras:
            flush()

        # Split single gigantic OCR paragraphs if needed
        if len(p_words) > max_words:
            for start in range(0, len(p_words), target_words):
                part = " ".join(p_words[start : start + target_words])
                buf_paras.append(part)
                buf_words.extend(part.split())
                flush()
            continue

        buf_paras.append(p)
        buf_words.extend(p_words)
        if len(buf_words) >= target_words:
            flush()

    flush()
    return chunks


def run_index() -> dict[str, Any]:
    """Rebuild SQLite FTS5 index and export static site manifest & search index."""
    registries = load_registries(None)
    manifest = build_manifest(registries)

    SITE_MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    SITE_MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    if SEARCH_DB_PATH.exists():
        SEARCH_DB_PATH.unlink()

    conn = sqlite3.connect(SEARCH_DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute(
        """
        CREATE TABLE chunks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_id TEXT NOT NULL,
            figure TEXT NOT NULL,
            figure_name TEXT NOT NULL,
            title TEXT NOT NULL,
            language TEXT NOT NULL,
            is_translation INTEGER NOT NULL,
            source_type TEXT NOT NULL,
            access_status TEXT NOT NULL,
            date TEXT NOT NULL,
            chunk_index INTEGER NOT NULL,
            heading TEXT NOT NULL,
            text TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE VIRTUAL TABLE chunks_fts USING fts5(
            source_id,
            figure,
            title,
            heading,
            text,
            content='chunks',
            content_rowid='id',
            tokenize='porter unicode61'
        );
        """
    )

    web_entries: list[dict[str, Any]] = []
    total_chunks = 0

    # Per-source cap for browser JSON so redundant huge OCR editions don't bloat static download
    REDUNDANT_LARGE_OCR_CAP = {
        "columbus-relaciones-cartas-1892": 80,
        "columbus-loc-personal-narrative-1827": 80,
        "columbus-loc-four-voyages-1892": 80,
    }

    for src in manifest["sources"]:
        docs_to_index: list[tuple[Path, str, bool]] = []
        if src.get("clean_path"):
            docs_to_index.append((CORPUS_DIR / src["clean_path"], src["original_language"], False))
        if src.get("translation_path"):
            docs_to_index.append((CORPUS_DIR / src["translation_path"], "en", True))

        for path, lang, is_trans in docs_to_index:
            if not path.exists():
                continue
            _, body = parse_frontmatter(path.read_text(encoding="utf-8"))
            chunks = _chunk_markdown(body)
            web_cap = None if is_trans else REDUNDANT_LARGE_OCR_CAP.get(src["id"])

            for idx, ch in enumerate(chunks):
                cur = conn.execute(
                    """
                    INSERT INTO chunks (
                        source_id, figure, figure_name, title, language,
                        is_translation, source_type, access_status, date,
                        chunk_index, heading, text
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        src["id"],
                        src["figure"],
                        src["figure_name"],
                        src["title"],
                        lang,
                        1 if is_trans else 0,
                        src["source_type"],
                        src["access_status"],
                        src["date"],
                        idx,
                        ch["heading"],
                        ch["text"],
                    ),
                )
                rowid = cur.lastrowid
                conn.execute(
                    "INSERT INTO chunks_fts(rowid, source_id, figure, title, heading, text) VALUES (?, ?, ?, ?, ?, ?)",
                    (rowid, src["id"], src["figure"], src["title"], ch["heading"], ch["text"]),
                )
                total_chunks += 1

                if web_cap is None or idx < web_cap:
                    compact_text = re.sub(r"\s+", " ", ch["text"]).strip()
                    web_entries.append(
                        {
                            "s": src["id"],
                            "f": src["figure"],
                            "fn": src["figure_name"],
                            "t": src["title"],
                            "l": lang,
                            "tr": is_trans,
                            "st": src["source_type"],
                            "as": src["access_status"],
                            "d": src["date"],
                            "h": ch["heading"],
                            "c": compact_text[:1400],
                        }
                    )

    conn.commit()
    conn.close()

    SITE_SEARCH_INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
    web_payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_passages": len(web_entries),
        "passages": web_entries,
    }
    SITE_SEARCH_INDEX_PATH.write_text(json.dumps(web_payload, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    size_kb = SITE_SEARCH_INDEX_PATH.stat().st_size / 1024
    print(f"Indexed {total_chunks:,} passages into SQLite FTS5 ({SEARCH_DB_PATH.name})")
    print(f"Exported {len(web_entries):,} passages to {SITE_SEARCH_INDEX_PATH.relative_to(CORPUS_DIR.parent)} ({size_kb:,.1f} KB)")
    return {"total_chunks": total_chunks, "web_passages": len(web_entries), "web_size_kb": round(size_kb, 1)}
