from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from .models import CORPUS_DIR, MANIFEST_PATH, FigureRegistry, load_registries, render_frontmatter


def _normalize_whitespace(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\x0c", "\n\n").replace("\u00a0", " ").replace("\u00ad", "")
    text = re.sub(r"[\x00-\x08\x0b\x0e-\x1f\x7f]", "", text)
    # Rejoin soft-hyphenated words across line breaks in OCR texts
    text = re.sub(r"([A-Za-zÀ-ÿ])-\n([a-zà-ÿ])", r"\1\2", text)
    lines = [line.rstrip() for line in text.split("\n")]
    cleaned = "\n".join(lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _clean_gutenberg_text(text: str) -> str:
    text = _normalize_whitespace(text)
    start_match = re.search(r"\*\*\* START OF (?:THE|THIS) PROJECT GUTENBERG EBOOK .*? \*\*\*", text, flags=re.IGNORECASE)
    if start_match:
        text = text[start_match.end() :]
    end_match = re.search(r"\*\*\* END OF (?:THE|THIS) PROJECT GUTENBERG EBOOK .*? \*\*\*", text, flags=re.IGNORECASE)
    if end_match:
        text = text[: end_match.start()]
    return _normalize_whitespace(text)


def _html_node_to_markdown(root: Tag) -> str:
    for bad in root.select("script, style, noscript, nav, footer, header, aside, form, button, svg, iframe"):
        bad.decompose()

    blocks: list[str] = []
    for el in root.find_all(["h1", "h2", "h3", "h4", "p", "blockquote", "li", "pre"]):
        if el.find_parent(["blockquote", "li"]) and el.name == "p":
            continue
        txt = re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip()
        if not txt:
            continue
        if el.name == "h1":
            blocks.append(f"# {txt}")
        elif el.name == "h2":
            blocks.append(f"## {txt}")
        elif el.name == "h3":
            blocks.append(f"### {txt}")
        elif el.name == "h4":
            blocks.append(f"#### {txt}")
        elif el.name == "blockquote":
            blocks.append(f"> {txt}")
        elif el.name == "li":
            blocks.append(f"- {txt}")
        elif el.name == "pre":
            blocks.append(el.get_text())
        else:
            blocks.append(txt)

    if not blocks:
        return _normalize_whitespace(root.get_text("\n"))
    # Deduplicate consecutive identical lines sometimes emitted by nested tags
    deduped: list[str] = []
    for b in blocks:
        if not deduped or deduped[-1] != b:
            deduped.append(b)
    return _normalize_whitespace("\n\n".join(deduped))


def _decode_html_bytes(raw_bytes: bytes) -> str:
    """Decode HTML bytes cleanly, fixing stray Windows-1252 C1 control chars."""
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        text = raw_bytes.decode("cp1252", errors="replace")
    cp1252_map = {
        "\x91": "‘", "\x92": "’", "\x93": "“", "\x94": "”",
        "\x96": "–", "\x97": "—", "\x85": "…",
    }
    for bad, good in cp1252_map.items():
        text = text.replace(bad, good)
    return text


def _jsp_html(val: Any) -> str:
    """Unwrap JSP JSON field which may be a plain HTML string or {'text': ..., 'footnotes': ...}."""
    if isinstance(val, dict):
        return str(val.get("text") or val.get("html") or "")
    return str(val or "")


def _clean_jsp_next_data(soup: BeautifulSoup, source: dict[str, Any]) -> str | None:
    """Extract clean historical intro, source notes, and manuscript transcript from JSP __NEXT_DATA__."""
    nd = soup.find("script", id="__NEXT_DATA__")
    if not nd or not nd.string:
        return None
    try:
        data = json.loads(nd.string)
    except Exception:
        return None
    summary = data.get("props", {}).get("pageProps", {}).get("summary")
    if not isinstance(summary, dict):
        return None

    sections: list[str] = [f"# {summary.get('cleanEditorialTitle') or source['title']}"]
    if summary.get("date"):
        sections.append(f"**Document Date:** {summary['date']}")

    for key, heading in [
        ("historicalIntro", "Historical Introduction (The Joseph Smith Papers)"),
        ("sourceNotes", "Source Note"),
    ]:
        val = _jsp_html(summary.get(key))
        if val.strip():
            sub = BeautifulSoup(val, "html.parser")
            for bad in sub.select("aside.popup-wrapper, .popup-wrapper"):
                bad.decompose()
            md = _html_node_to_markdown(sub)
            if md:
                sections.extend([f"## {heading}", md])

    clear_html = _jsp_html(summary.get("clearText") or summary.get("expandedText"))
    if clear_html.strip():
        sub = BeautifulSoup(clear_html, "html.parser")
        for bad in sub.select("aside.popup-wrapper, .popup-wrapper, .footnote, .editorial-note"):
            bad.decompose()
        md = _html_node_to_markdown(sub)
        if md:
            sections.extend(["## Manuscript Transcript", md])

    return _normalize_whitespace("\n\n".join(sections))


def _clean_html(raw_bytes: bytes, source: dict[str, Any]) -> str:
    html = _decode_html_bytes(raw_bytes)
    soup = BeautifulSoup(html, "html.parser")
    sid = source["id"]

    if "josephsmithpapers.org" in source.get("origin_url", ""):
        jsp_md = _clean_jsp_next_data(soup, source)
        if jsp_md:
            return jsp_md

    # Targeted selectors for known high-value domains
    container: Tag | None = None
    if "nobel" in sid:
        container = soup.select_one("article") or soup.select_one(".page-content") or soup.select_one("main")
    elif "vatican" in sid:
        container = soup.select_one(".documento") or soup.select_one("#corpo") or soup.select_one(".text") or soup.select_one("main")
    elif "avalon" in sid:
        container = soup.select_one(".text-properties") or soup.select_one("body")
    elif "newtonproject.ox.ac.uk" in source.get("origin_url", ""):
        container = (
            soup.select_one("#tei")
            or soup.select_one("#text_container")
            or soup.select_one("#main_body")
            or soup.select_one("#content")
            or soup.select_one("main")
        )
    elif "famous-trials.com" in source.get("origin_url", ""):
        container = (
            soup.select_one("div.com-content-article__body")
            or soup.select_one("div.item-page")
            or soup.select_one("article")
            or soup.select_one("main")
        )
    elif "epistolae.ctl.columbia.edu/letter/" in source.get("origin_url", ""):
        container = soup.select_one("main") or soup.select_one("body")
        if container is not None:
            for bad in container.select("script, style, nav, footer, aside, form, button, svg"):
                bad.decompose()
            parts: list[str] = []
            for h in container.select("h1, h2"):
                htxt = re.sub(r"\s+", " ", h.get_text(" ", strip=True)).strip()
                if htxt:
                    parts.append(f"{'#' if h.name == 'h1' else '##'} {htxt}")
                sib_texts: list[str] = []
                for sib in h.next_siblings:
                    if isinstance(sib, Tag) and sib.name in {"h1", "h2"}:
                        break
                    txt = re.sub(r"\s+", " ", sib.get_text(" ", strip=True) if isinstance(sib, Tag) else str(sib)).strip()
                    if txt:
                        sib_texts.append(txt)
                if sib_texts:
                    parts.append(" ".join(sib_texts))
            if parts:
                return _normalize_whitespace("\n\n".join(parts))
    elif "fordham.edu" in source.get("origin_url", ""):
        container = soup.select_one("body")
        if container is not None:
            raw_md = _html_node_to_markdown(container)
            # Strip IHSP header banner lines at top of Fordham Sourcebook HTML pages
            raw_md = re.sub(
                r"^Home \| Ancient History Sourcebook.*?(?:Full Texts|Multimedia|Women's)\s*",
                "",
                raw_md,
                flags=re.DOTALL,
            )
            return _normalize_whitespace(raw_md)
    elif "newadvent.org" in source.get("origin_url", ""):
        container = soup.select_one("#springfield2") or soup.select_one("body")
        if container is not None:
            for p in list(container.select("p")):
                if "support the mission of new advent" in p.get_text(" ", strip=True).lower():
                    p.decompose()
    elif "wikisource.org" in source.get("origin_url", ""):
        container = soup.select_one("#mw-content-text .mw-parser-output") or soup.select_one("#mw-content-text") or soup.select_one("main")
        if container is not None:
            for bad in container.select(".ws-noexport, .headertemplate, .footertemplate, #toc, .toc, .mw-editsection, .reference, sup.reference"):
                bad.decompose()
    elif "cervantes" in sid or "upenn" in sid:
        container = soup.select_one("main") or soup.select_one("#contenido") or soup.select_one("body")
    else:
        container = soup.select_one("main") or soup.select_one("article") or soup.select_one("body")

    if container is None:
        container = soup.body or soup

    body = _html_node_to_markdown(container)

    # For archival catalog pages, preserve useful structured links
    if source.get("source_type") == "archival_catalog":
        links = []
        seen: set[str] = set()
        for a in container.find_all("a", href=True):
            label = re.sub(r"\s+", " ", a.get_text(" ", strip=True)).strip()
            raw_href = a["href"].strip()
            if label and raw_href and not raw_href.startswith("#"):
                href = urljoin(source.get("origin_url", ""), raw_href)
                if href not in seen:
                    seen.add(href)
                    links.append(f"- [{label}]({href})")
        if links:
            body += "\n\n## Catalogued Links & Resources\n\n" + "\n".join(links[:60])

    return body


def _reconstruct_openalex_abstract(inv_idx: dict[str, list[int]] | None) -> str:
    if not inv_idx:
        return ""
    max_pos = max((pos for positions in inv_idx.values() for pos in positions), default=-1)
    if max_pos < 0:
        return ""
    words = [""] * (max_pos + 1)
    for token, positions in inv_idx.items():
        for pos in positions:
            words[pos] = token
    return " ".join(w for w in words if w).strip()


def _parse_pubmed_articles(xml_text: str) -> list[dict[str, str]]:
    articles: list[dict[str, str]] = []
    root = ET.fromstring(xml_text)
    for art in root.findall(".//PubmedArticle"):
        pmid = art.findtext(".//MedlineCitation/PMID", default="").strip()
        title = "".join(art.find(".//ArticleTitle").itertext()).strip() if art.find(".//ArticleTitle") is not None else ""
        journal = art.findtext(".//Journal/Title", default="").strip()
        year = art.findtext(".//JournalIssue/PubDate/Year", default="").strip()
        month = art.findtext(".//JournalIssue/PubDate/Month", default="").strip()
        day = art.findtext(".//JournalIssue/PubDate/Day", default="").strip()
        vol = art.findtext(".//JournalIssue/Volume", default="").strip()
        issue = art.findtext(".//JournalIssue/Issue", default="").strip()
        pages = art.findtext(".//Pagination/MedlinePgn", default="").strip()
        pub_type = ", ".join(pt.text.strip() for pt in art.findall(".//PublicationType") if pt.text)
        authors = []
        for au in art.findall(".//AuthorList/Author"):
            last = au.findtext("LastName", default="").strip()
            fore = au.findtext("ForeName", default="").strip()
            if last:
                authors.append(f"{fore} {last}".strip())
        abstract_parts = ["".join(ab.itertext()).strip() for ab in art.findall(".//Abstract/AbstractText")]
        doi = ""
        for aid in art.findall(".//ArticleIdList/ArticleId"):
            if aid.attrib.get("IdType") == "doi" and aid.text:
                doi = aid.text.strip()
        articles.append(
            {
                "pmid": pmid,
                "title": title,
                "authors": ", ".join(authors),
                "journal": journal,
                "pub_date": " ".join(p for p in [year, month, day] if p),
                "volume": vol,
                "issue": issue,
                "pages": pages,
                "pub_type": pub_type,
                "doi": doi,
                "abstract": "\n\n".join(p for p in abstract_parts if p),
            }
        )
    return articles


def _clean_pmc_xml(raw_bytes: bytes) -> str:
    root = ET.fromstring(raw_bytes.decode("utf-8", errors="replace"))
    title_el = root.find(".//article-meta/title-group/article-title")
    title = "".join(title_el.itertext()).strip() if title_el is not None else "PMC Open-Access Article"
    lines = [f"# {title}", ""]

    abstract_el = root.find(".//article-meta/abstract")
    if abstract_el is not None:
        lines.append("## Abstract")
        lines.append("")
        for p in abstract_el.findall(".//p"):
            txt = re.sub(r"\s+", " ", "".join(p.itertext())).strip()
            if txt:
                lines.extend([txt, ""])

    body_el = root.find(".//body")
    if body_el is not None:
        for sec in body_el.findall("./sec"):
            sec_title_el = sec.find("./title")
            if sec_title_el is not None:
                stxt = re.sub(r"\s+", " ", "".join(sec_title_el.itertext())).strip()
                if stxt:
                    lines.extend([f"## {stxt}", ""])
            for elem in sec.iter():
                if elem.tag == "title" and elem is not sec_title_el:
                    stxt = re.sub(r"\s+", " ", "".join(elem.itertext())).strip()
                    if stxt:
                        lines.extend([f"### {stxt}", ""])
                elif elem.tag == "p":
                    ptxt = re.sub(r"\s+", " ", "".join(elem.itertext())).strip()
                    if ptxt:
                        lines.extend([ptxt, ""])

    return _normalize_whitespace("\n".join(lines))


def _clean_json_dossier(raw_bytes: bytes, source: dict[str, Any]) -> str:
    data = json.loads(raw_bytes.decode("utf-8", errors="replace"))
    strategy = source.get("fetch_strategy")
    lines: list[str] = [f"# {source['title']}", ""]

    if strategy == "jsp_multipage":
        data = json.loads(raw_bytes.decode("utf-8", errors="replace"))
        pages = data.get("pages", [])
        if not pages:
            return source["title"]
        first_sm = pages[0].get("summary", {})
        sections: list[str] = [f"# {first_sm.get('cleanEditorialTitle') or source['title']}"]
        if first_sm.get("date"):
            sections.append(f"**Document Date:** {first_sm['date']}")
        for key, heading in [
            ("historicalIntro", "Historical Introduction (The Joseph Smith Papers)"),
            ("sourceNotes", "Source Note"),
        ]:
            val = _jsp_html(first_sm.get(key))
            if val.strip():
                sub = BeautifulSoup(val, "html.parser")
                for bad in sub.select("aside.popup-wrapper, .popup-wrapper"):
                    bad.decompose()
                md = _html_node_to_markdown(sub)
                if md:
                    sections.extend([f"## {heading}", md])
        sections.append("## Full Manuscript Transcript")
        for pg in pages:
            sm = pg.get("summary", {})
            clear_html = _jsp_html(sm.get("clearText") or sm.get("expandedText"))
            if clear_html.strip():
                sub = BeautifulSoup(clear_html, "html.parser")
                for bad in sub.select("aside.popup-wrapper, .popup-wrapper, .footnote, .editorial-note"):
                    bad.decompose()
                md = _html_node_to_markdown(sub)
                if md:
                    sections.append(f"### Manuscript Page {pg.get('page')}\n\n{md}")
        return _normalize_whitespace("\n\n".join(sections))

    if strategy == "ia_meta":
        md = data.get("metadata", {})
        lines.append("## Bibliographic Record (Internet Archive Metadata API)")
        lines.append("")
        for key, label in [
            ("title", "Title"),
            ("creator", "Creator / Author"),
            ("date", "Publication Year"),
            ("publisher", "Publisher"),
            ("language", "Language"),
            ("isbn", "ISBN"),
            ("identifier", "Internet Archive ID"),
        ]:
            val = md.get(key)
            if val:
                if isinstance(val, list):
                    val = "; ".join(str(v) for v in val)
                lines.append(f"- **{label}:** {val}")
        subjects = md.get("subject")
        if subjects:
            if isinstance(subjects, list):
                subjects = ", ".join(str(s) for s in subjects)
            lines.append(f"- **Subjects:** {subjects}")
        desc = md.get("description")
        if desc:
            if isinstance(desc, list):
                desc = "\n\n".join(str(d) for d in desc)
            desc_text = BeautifulSoup(str(desc), "html.parser").get_text(" ", strip=True)
            lines.extend(["", "## Publisher / Archival Description", "", desc_text])
        lines.extend(["", "## Access Note", "", source.get("notes", "")])
        return _normalize_whitespace("\n".join(lines))

    if strategy in {"pubmed_crossref", "pubmed_multi"}:
        articles = _parse_pubmed_articles(data.get("pubmed_xml", ""))
        for art in articles:
            lines.append(f"## PMID {art['pmid']}: {art['title']}")
            lines.append("")
            if art["authors"]:
                lines.append(f"- **Authors:** {art['authors']}")
            lines.append(f"- **Journal:** {art['journal']} ({art['pub_date']}), Vol. {art['volume']}({art['issue']}), pp. {art['pages']}")
            if art["pub_type"]:
                lines.append(f"- **Publication Type:** {art['pub_type']}")
            if art["doi"]:
                lines.append(f"- **DOI:** `{art['doi']}`")
            if art["abstract"]:
                lines.extend(["", "### Abstract", "", art["abstract"]])
            else:
                lines.extend(["", "*(No PubMed abstract indexed for this historical correspondence/commentary item; full text is publisher-paywalled.)*"])
            lines.append("")

        cr = data.get("crossref", {}).get("message", {})
        if cr:
            lines.append("## Crossref Bibliographic Verification")
            lines.append("")
            if cr.get("URL"):
                lines.append(f"- **Publisher URL:** {cr['URL']}")
            if cr.get("is-referenced-by-count") is not None:
                lines.append(f"- **Crossref Citation Count:** {cr['is-referenced-by-count']}")
            if cr.get("ISSN"):
                lines.append(f"- **ISSN:** {', '.join(cr['ISSN'])}")
        lines.extend(["", "## Research Context", "", source.get("notes", "")])
        return _normalize_whitespace("\n".join(lines))

    if strategy == "crossref_openalex":
        cr = data.get("crossref", {}).get("message", {})
        oa = data.get("openalex", {})
        lines.append("## Peer-Reviewed Study Metadata (Crossref & OpenAlex)")
        lines.append("")
        if cr.get("title"):
            lines.append(f"- **Title:** {' / '.join(cr['title'])}")
        authors = []
        for au in cr.get("author", []):
            authors.append(f"{au.get('given', '')} {au.get('family', '')}".strip())
        if authors:
            lines.append(f"- **Authors:** {', '.join(authors)}")
        if cr.get("container-title"):
            lines.append(f"- **Journal:** {', '.join(cr['container-title'])}")
        lines.append(f"- **DOI:** `{cr.get('DOI', '10.1177/0008429812469894')}`")
        if cr.get("is-referenced-by-count") is not None:
            lines.append(f"- **Citation Count (Crossref):** {cr['is-referenced-by-count']}")
        if oa.get("cited_by_count") is not None:
            lines.append(f"- **Citation Count (OpenAlex):** {oa['cited_by_count']}")
        oa_abstract = _reconstruct_openalex_abstract(oa.get("abstract_inverted_index"))
        cr_abstract = cr.get("abstract", "")
        if cr_abstract:
            cr_abstract = BeautifulSoup(cr_abstract, "html.parser").get_text(" ", strip=True)
        abstract = oa_abstract or cr_abstract
        if abstract:
            lines.extend(["", "## Abstract (Original Language)", "", abstract])
        lines.extend(["", "## Research Context", "", source.get("notes", "")])
        return _normalize_whitespace("\n".join(lines))

    if strategy == "archival_reference":
        lines.extend(
            [
                "## Archival Repository Reference",
                "",
                f"- **Custodian:** {source.get('author', '')}",
                f"- **Date Range:** {source.get('date', '')}",
                f"- **Original Language:** {source.get('original_language', '')}",
                f"- **Direct Repository URL:** {source.get('origin_url', '')}",
                "",
                "## Scope & Access Notes",
                "",
                source.get("notes", ""),
                "",
                f"**Citation:** {source.get('citation', '')}",
            ]
        )
        return _normalize_whitespace("\n".join(lines))

    return _normalize_whitespace(json.dumps(data, indent=2, ensure_ascii=False))


def _expected_raw_ext(strategy: str) -> str:
    if strategy == "html":
        return ".html"
    if strategy in {"text", "ia_text"}:
        return ".txt"
    if strategy == "pmc_xml":
        return ".xml"
    return ".json"


def _clean_source(reg: FigureRegistry, source: dict[str, Any]) -> dict[str, Any] | None:
    sid = source["id"]
    strategy = source.get("fetch_strategy", "text")
    raw_dir = reg.directory / "raw"
    clean_dir = reg.directory / "clean"
    clean_dir.mkdir(parents=True, exist_ok=True)

    raw_file = raw_dir / f"{sid}{_expected_raw_ext(strategy)}"
    if not raw_file.exists():
        candidates = list(raw_dir.glob(f"{sid}.*"))
        raw_file = next((p for p in candidates if not p.name.endswith(".meta.json")), None)
    if raw_file is None or not raw_file.exists():
        print(f"[WARN] Missing raw file for {reg.figure}/{sid}; skipping clean")
        return None

    raw_bytes = raw_file.read_bytes()
    if strategy in {"text", "ia_text"}:
        text = raw_bytes.decode("utf-8", errors="replace")
        if "gutenberg.org" in source.get("origin_url", ""):
            body = _clean_gutenberg_text(text)
        else:
            body = _normalize_whitespace(text)
    elif strategy == "html":
        body = _clean_html(raw_bytes, source)
    elif strategy == "pmc_xml":
        body = _clean_pmc_xml(raw_bytes)
    else:
        body = _clean_json_dossier(raw_bytes, source)

    sha256 = hashlib.sha256(body.encode("utf-8")).hexdigest()
    word_count = len(body.split())

    frontmatter: dict[str, Any] = {
        "id": sid,
        "figure": reg.figure,
        "title": source["title"],
        "author": source.get("author", ""),
        "date": source.get("date", ""),
        "original_language": source.get("original_language", "en"),
        "source_type": source.get("source_type", "primary_text"),
        "access_status": source.get("access_status", "full_text"),
        "origin_url": source.get("origin_url", ""),
        "citation": source.get("citation", ""),
        "notes": source.get("notes", ""),
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "sha256": sha256,
        "word_count": word_count,
    }

    clean_path = clean_dir / f"{sid}.md"
    clean_path.write_text(render_frontmatter(frontmatter, body), encoding="utf-8")
    print(f"[{reg.figure}] cleaned {sid}.md ({word_count:,} words)")
    return {**frontmatter, "clean_path": str(clean_path.relative_to(CORPUS_DIR)).replace("\\", "/")}


def build_manifest(registries: list[FigureRegistry]) -> dict[str, Any]:
    figures_summary: list[dict[str, Any]] = []
    all_sources: list[dict[str, Any]] = []

    for reg in registries:
        clean_dir = reg.directory / "clean"
        trans_dir = reg.directory / "translations"
        fig_sources: list[dict[str, Any]] = []
        for source in reg.sources:
            sid = source["id"]
            clean_file = clean_dir / f"{sid}.md"
            trans_file = trans_dir / f"{sid}.en.md"
            entry: dict[str, Any] = {
                "id": sid,
                "figure": reg.figure,
                "figure_name": reg.name,
                "title": source["title"],
                "author": source.get("author", ""),
                "date": source.get("date", ""),
                "original_language": source.get("original_language", "en"),
                "source_type": source.get("source_type", "primary_text"),
                "access_status": source.get("access_status", "full_text"),
                "origin_url": source.get("origin_url", ""),
                "citation": source.get("citation", ""),
                "notes": source.get("notes", ""),
                "clean_exists": clean_file.exists(),
                "has_translation": trans_file.exists(),
                "word_count": 0,
                "translation_word_count": 0,
            }
            if clean_file.exists():
                text = clean_file.read_text(encoding="utf-8")
                # Quick word count of body after second ---
                parts = text.split("---", 2)
                body = parts[2] if len(parts) == 3 else text
                entry["word_count"] = len(body.split())
                entry["clean_path"] = str(clean_file.relative_to(CORPUS_DIR)).replace("\\", "/")
            if trans_file.exists():
                ttext = trans_file.read_text(encoding="utf-8")
                tparts = ttext.split("---", 2)
                tbody = tparts[2] if len(tparts) == 3 else ttext
                entry["translation_word_count"] = len(tbody.split())
                entry["translation_path"] = str(trans_file.relative_to(CORPUS_DIR)).replace("\\", "/")
            fig_sources.append(entry)
            all_sources.append(entry)

        figures_summary.append(
            {
                "figure": reg.figure,
                "name": reg.name,
                "lifespan": reg.lifespan,
                "era": reg.era,
                "source_count": len(fig_sources),
                "total_words": sum(s["word_count"] for s in fig_sources),
                "translation_count": sum(1 for s in fig_sources if s["has_translation"]),
            }
        )

    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_figures": len(figures_summary),
        "total_sources": len(all_sources),
        "total_words": sum(s["word_count"] for s in all_sources),
        "figures": figures_summary,
        "sources": all_sources,
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest


def run_clean(figure_filter: str | None = None) -> dict[str, Any]:
    """Clean all raw sources into standardized Markdown with YAML frontmatter."""
    registries = load_registries(figure_filter)
    for reg in registries:
        for source in reg.sources:
            _clean_source(reg, source)
    return build_manifest(load_registries(None))
