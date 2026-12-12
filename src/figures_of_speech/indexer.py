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
    SITE_SEARCH_MANIFEST_PATH,
    SITE_SEARCH_SHARDS_DIR,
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


def _select_evenly(items: list[dict[str, str]], cap: int) -> list[dict[str, str]]:
    """Evenly sample up to `cap` items across the full span of a large volume."""
    if len(items) <= cap:
        return items
    step = len(items) / cap
    return [items[int(i * step)] for i in range(cap)]


def run_index() -> dict[str, Any]:
    """Rebuild SQLite FTS5 index and export sharded per-figure static search JSON."""
    registries = load_registries(None)
    manifest = build_manifest(registries)

    SITE_MANIFEST_PATH.parent.mkdir(parents=True, exist_ok=True)
    SITE_MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    # Remove legacy monolithic search-index.json if present
    legacy_index = SITE_SEARCH_MANIFEST_PATH.parent / "search-index.json"
    if legacy_index.exists():
        legacy_index.unlink()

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

    shards_by_figure: dict[str, list[dict[str, Any]]] = {f["figure"]: [] for f in manifest["figures"]}
    total_chunks = 0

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

            # For browser JSON shards, keep 100% of translations and focused texts;
            # evenly sample huge >45k-word volumes across the whole book (~45 passages).
            word_count = len(body.split())
            web_chunks = chunks if (is_trans or word_count <= 45000) else _select_evenly(chunks, 45)
            for ch in web_chunks:
                compact_text = re.sub(r"\s+", " ", ch["text"]).strip()
                shards_by_figure[src["figure"]].append(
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
                        "c": compact_text[:1100],
                    }
                )

    conn.commit()
    conn.close()

    SITE_SEARCH_SHARDS_DIR.mkdir(parents=True, exist_ok=True)
    for old_shard in SITE_SEARCH_SHARDS_DIR.glob("*.json"):
        old_shard.unlink()

    shard_meta: list[dict[str, Any]] = []
    total_web_passages = 0
    total_web_kb = 0.0

    for fig in manifest["figures"]:
        slug = fig["figure"]
        passages = shards_by_figure.get(slug, [])
        shard_path = SITE_SEARCH_SHARDS_DIR / f"{slug}.json"
        shard_payload = {"figure": slug, "passages": passages}
        shard_path.write_text(json.dumps(shard_payload, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
        kb = round(shard_path.stat().st_size / 1024, 1)
        total_web_passages += len(passages)
        total_web_kb += kb
        shard_meta.append(
            {
                "figure": slug,
                "figure_name": fig["name"],
                "file": f"search/{slug}.json",
                "passages": len(passages),
                "size_kb": kb,
            }
        )

    manifest_payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_passages": total_web_passages,
        "total_size_kb": round(total_web_kb, 1),
        "shards": shard_meta,
    }
    SITE_SEARCH_MANIFEST_PATH.write_text(
        json.dumps(manifest_payload, separators=(",", ":"), ensure_ascii=False), encoding="utf-8"
    )
    print(f"Indexed {total_chunks:,} passages into SQLite FTS5 ({SEARCH_DB_PATH.name})")
    print(f"Exported {total_web_passages:,} browser passages across {len(shard_meta)} shards ({total_web_kb:,.1f} KB total)")
    return {"total_chunks": total_chunks, "web_passages": total_web_passages, "web_size_kb": round(total_web_kb, 1)}
