# Figures of Speech

**Primary-source historical dossiers challenging modern presentism and internet caricature.**

Live site: **https://michaelrussell4.github.io/figures-of-speech/**

## What This Project Does

1. **Primary-Source Corpus (`corpus/`)**: Collects, preserves, and standardizes primary manuscripts, voyage logs, speeches, legal charters, peer-reviewed medical/regulatory records, and archival finding-aid pointers into UTF-8 Markdown with YAML frontmatter and SHA-256 verification.
2. **Python CLI Pipeline (`src/figures_of_speech/`)**:
   - `fetch`: Polite HTTP/API downloader (`httpx`) supporting HTML, plain text, Project Gutenberg, Library of Congress, Internet Archive, PubMed/PMC XML, Crossref, OpenAlex, and archival references.
   - `clean`: Strips boilerplate, normalizes OCR and character encodings, emits standardized Markdown under `corpus/<figure>/clean/`, and updates `corpus/manifest.json`.
   - `index`: Chunks cleaned texts and English companion translations (`corpus/<figure>/translations/*.en.md`) into a local SQLite FTS5 + BM25 search database (`corpus/search.db`) and exports compact static search JSON (`site/public/data/search-index.json`) for browser search.
   - `search` & `status`: Instant command-line querying and corpus inventory reporting.
3. **Static Editorial Site (`site/`)**: Built with **Astro 5**, featuring light/dark archival themes, primary-source claim audits with verdict filters, bilingual/side-by-side translation toggles, client-side full-text corpus search, and a scalable Content Collection architecture.

## Quick Start

### Python Corpus CLI (via `uv`)

```powershell
uv sync
uv run figures-of-speech status
uv run figures-of-speech fetch
uv run figures-of-speech clean
uv run figures-of-speech index
uv run figures-of-speech search '"good servants"' --figure christopher-columbus
```

### Static Site (`site/`)

```powershell
cd site
npm install
npm run dev      # http://localhost:4321/figures-of-speech/
npm run build    # outputs to site/dist/
```

## Adding a New Historical Figure

1. Create `corpus/<slug>/sources.json` defining primary-source URLs and metadata.
2. Run `uv run figures-of-speech fetch --figure <slug>`, `clean --figure <slug>`, add any `translations/*.en.md` files, and run `index`.
3. Add `site/src/content/figures/<slug>.json` matching the Zod schema in `site/src/content.config.ts`.
4. Commit and push to `main`; GitHub Actions automatically builds and deploys to GitHub Pages.
