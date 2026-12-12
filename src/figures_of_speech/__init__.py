from __future__ import annotations

import argparse
import json
import sys
from typing import Sequence

from .cleaner import run_clean
from .epub_exporter import run_export_epub
from .fetcher import run_fetch
from .indexer import run_index
from .models import MANIFEST_PATH, load_registries
from .search import search_corpus


def _cmd_status(figure: str | None) -> int:
    registries = load_registries(figure)
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8")) if MANIFEST_PATH.exists() else None
    by_id = {s["id"]: s for s in manifest.get("sources", [])} if manifest else {}

    for reg in registries:
        print(f"\n=== {reg.name} ({reg.figure}) | {reg.lifespan} ===")
        for s in reg.sources:
            m = by_id.get(s["id"], {})
            words = m.get("word_count", 0)
            trans = " +EN_TRANS" if m.get("has_translation") else ""
            clean_ok = "CLEAN" if m.get("clean_exists") else "PENDING"
            print(f"  - {s['id']:<38} [{s['original_language']:<2}] [{s['access_status']:<18}] {clean_ok:<7} {words:>7,} words{trans}")
    if manifest:
        print(f"\nTotal: {manifest['total_figures']} figures, {manifest['total_sources']} sources, {manifest['total_words']:,} words.")
    return 0


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="figures-of-speech",
        description="Primary-source corpus scraper, cleaner, and FTS5 search CLI for Figures of Speech.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_fetch = sub.add_parser("fetch", help="Download raw source documents and API metadata.")
    p_fetch.add_argument("--figure", help="Limit to a single figure slug.")
    p_fetch.add_argument("--force", action="store_true", help="Re-fetch cached raw files.")

    p_clean = sub.add_parser("clean", help="Normalize raw files into clean Markdown with YAML frontmatter.")
    p_clean.add_argument("--figure", help="Limit to a single figure slug.")

    sub.add_parser("index", help="Build SQLite FTS5 index and export static site JSON files.")

    p_search = sub.add_parser("search", help="Search the indexed primary-source corpus.")
    p_search.add_argument("query", help="FTS5 search query (supports phrases in quotes, AND/OR).")
    p_search.add_argument("--figure", help="Filter by figure slug.")
    p_search.add_argument("--language", help="Filter by language code (en, es, fr, it).")
    p_search.add_argument("--limit", type=int, default=8, help="Max results to return.")

    p_status = sub.add_parser("status", help="Show corpus inventory and word counts.")
    p_status.add_argument("--figure", help="Limit to a single figure slug.")

    p_epub = sub.add_parser("export-epub", help="Generate EPUB 3 editions across dossiers and primary sources.")
    p_epub.add_argument("--output-dir", help="Custom output directory (defaults to site/public/downloads).")
    p_epub.add_argument("--figure", help="Limit to a single figure slug.")

    args = parser.parse_args(argv)

    if args.command == "fetch":
        run_fetch(figure_filter=args.figure, force=args.force)
    elif args.command == "clean":
        run_clean(figure_filter=args.figure)
    elif args.command == "index":
        run_index()
    elif args.command == "search":
        results = search_corpus(args.query, figure=args.figure, language=args.language, limit=args.limit)
        if not results:
            print("No matching passages found.")
            return
        for i, r in enumerate(results, 1):
            trans_tag = " [EN Translation]" if r["is_translation"] else ""
            snippet = r["text"].replace("\n", " ")[:420]
            print(f"\n[{i}] {r['source_id']} ({r['figure']}, {r['language']}){trans_tag}")
            print(f"    Section: {r['heading']} | Date: {r['date']}")
            print(f"    {snippet}...")
    elif args.command == "status":
        sys.exit(_cmd_status(args.figure))
    elif args.command == "export-epub":
        from pathlib import Path

        out = Path(args.output_dir) if args.output_dir else None
        run_export_epub(output_dir=out, figure_filter=args.figure)
