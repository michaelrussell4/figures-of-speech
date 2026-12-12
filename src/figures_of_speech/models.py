from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
CORPUS_DIR = REPO_ROOT / "corpus"
SITE_DIR = REPO_ROOT / "site"
SEARCH_DB_PATH = CORPUS_DIR / "search.db"
MANIFEST_PATH = CORPUS_DIR / "manifest.json"
SITE_MANIFEST_PATH = SITE_DIR / "src" / "data" / "corpus-manifest.json"
SITE_SEARCH_MANIFEST_PATH = SITE_DIR / "public" / "data" / "search-manifest.json"
SITE_SEARCH_SHARDS_DIR = SITE_DIR / "public" / "data" / "search"

USER_AGENT = "figures-of-speech/0.1 (+https://github.com/michaelrussell4/figures-of-speech; research)"


@dataclass(slots=True)
class FigureRegistry:
    figure: str
    name: str
    lifespan: str
    era: str
    sources: list[dict[str, Any]]
    directory: Path


def load_registries(figure_filter: str | None = None) -> list[FigureRegistry]:
    """Load all per-figure sources.json registries from corpus/."""
    registries: list[FigureRegistry] = []
    if not CORPUS_DIR.exists():
        return registries
    for sources_file in sorted(CORPUS_DIR.glob("*/sources.json")):
        data = json.loads(sources_file.read_text(encoding="utf-8"))
        slug = data["figure"]
        if figure_filter and slug != figure_filter:
            continue
        registries.append(
            FigureRegistry(
                figure=slug,
                name=data["name"],
                lifespan=data.get("lifespan", ""),
                era=data.get("era", ""),
                sources=data.get("sources", []),
                directory=sources_file.parent,
            )
        )
    return registries


def parse_frontmatter(markdown_text: str) -> tuple[dict[str, Any], str]:
    """Split YAML frontmatter from a Markdown document."""
    if not markdown_text.startswith("---"):
        return {}, markdown_text
    match = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n?(.*)$", markdown_text, flags=re.DOTALL)
    if not match:
        return {}, markdown_text
    meta = yaml.safe_load(match.group(1)) or {}
    body = match.group(2)
    return meta, body


def render_frontmatter(meta: dict[str, Any], body: str) -> str:
    """Serialize metadata dict + Markdown body into a UTF-8 Markdown document."""
    dumped = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True, width=1000).strip()
    return f"---\n{dumped}\n---\n\n{body.strip()}\n"
