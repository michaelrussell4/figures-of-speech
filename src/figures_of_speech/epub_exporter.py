from __future__ import annotations

import html
import json
import re
import uuid
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .models import CORPUS_DIR, MANIFEST_PATH, REPO_ROOT as ROOT_DIR

FIGURES_CONTENT_DIR = ROOT_DIR / "site" / "src" / "content" / "figures"
PORTRAITS_DIR = ROOT_DIR / "site" / "public" / "images" / "portraits"
DEFAULT_DOWNLOADS_DIR = ROOT_DIR / "site" / "public" / "downloads"

_ILLEGAL_XML_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_MAX_CHAPTER_CHARS = 60_000


BOOK_CSS = """body {
  font-family: Georgia, "Times New Roman", serif;
  line-height: 1.62;
  margin: 1.2em auto;
  max-width: 40em;
  padding: 0 0.8em;
}
h1, h2, h3, h4 {
  font-family: Georgia, "Times New Roman", serif;
  line-height: 1.25;
  margin-top: 1.4em;
  margin-bottom: 0.5em;
  page-break-after: avoid;
}
h1 { font-size: 1.75em; border-bottom: 1px solid #999; padding-bottom: 0.3em; }
h2 { font-size: 1.32em; margin-top: 1.6em; }
h3 { font-size: 1.1em; }
p { margin: 0 0 0.85em 0; text-align: left; }
blockquote {
  margin: 0.9em 0 0.9em 1.2em;
  padding-left: 0.9em;
  border-left: 3px solid #8b2635;
  font-style: italic;
}
ul, ol { margin: 0.5em 0 0.9em 1.4em; }
li { margin-bottom: 0.35em; }
.eyebrow {
  font-family: sans-serif;
  font-size: 0.78em;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: #666;
  margin-bottom: 0.3em;
}
.meta-box {
  border: 1px solid #ccc;
  padding: 0.75em 0.9em;
  margin: 0.9em 0 1.2em 0;
  font-size: 0.92em;
}
.portrait-wrap {
  text-align: center;
  margin: 1.2em 0;
}
.portrait-wrap img {
  max-width: 75%;
  max-height: 460px;
  height: auto;
}
.caption {
  font-size: 0.82em;
  color: #555;
  margin-top: 0.4em;
}
.claim-block {
  border: 1px solid #bbb;
  padding: 0.75em 0.9em;
  margin-bottom: 1em;
}
.verdict {
  font-family: sans-serif;
  font-size: 0.8em;
  font-weight: bold;
  text-transform: uppercase;
}
.note { font-size: 0.9em; color: #444; }
.nav-list { list-style-type: none; padding-left: 0; }
.nav-sub { list-style-type: none; padding-left: 1.2em; }
"""


@dataclass
class EpubChapter:
    id: str
    href: str
    title: str
    body_xhtml: str


@dataclass
class EpubAsset:
    id: str
    href: str
    media_type: str
    data: bytes
    properties: str = ""


def _xml_safe(text: str) -> str:
    if not text:
        return ""
    cleaned = _ILLEGAL_XML_RE.sub("", text)
    # Remove lone UTF-16 surrogates if any ever appear
    cleaned = cleaned.encode("utf-8", errors="replace").decode("utf-8", errors="replace")
    return html.escape(cleaned, quote=True)


def _strip_frontmatter(md_text: str) -> str:
    if md_text.startswith("---"):
        parts = md_text.split("---", 2)
        if len(parts) == 3:
            return parts[2].strip()
    return md_text.strip()


def _format_bytes(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def _markdown_chunk_to_xhtml(md_chunk: str) -> str:
    """Convert cleaned Markdown into strict XHTML5 elements safely."""
    out: list[str] = []
    para_lines: list[str] = []
    list_kind: str | None = None
    list_items: list[str] = []

    def flush_para() -> None:
        if para_lines:
            joined = " ".join(line.strip() for line in para_lines)
            out.append(f"<p>{_xml_safe(joined)}</p>")
            para_lines.clear()

    def flush_list() -> None:
        nonlocal list_kind
        if list_items and list_kind:
            tag = list_kind
            items_xml = "".join(f"<li>{_xml_safe(it)}</li>" for it in list_items)
            out.append(f"<{tag}>{items_xml}</{tag}>")
            list_items.clear()
            list_kind = None

    for raw_line in md_chunk.splitlines():
        line = raw_line.rstrip()
        stripped = line.strip()
        if not stripped:
            flush_para()
            flush_list()
            continue

        heading_m = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if heading_m:
            flush_para()
            flush_list()
            level = len(heading_m.group(1))
            out.append(f"<h{level}>{_xml_safe(heading_m.group(2).strip())}</h{level}>")
            continue

        if stripped.startswith(">"):
            flush_para()
            flush_list()
            qtxt = stripped.lstrip(">").strip()
            if qtxt:
                out.append(f"<blockquote><p>{_xml_safe(qtxt)}</p></blockquote>")
            continue

        ul_m = re.match(r"^[-*]\s+(.+)$", stripped)
        if ul_m:
            flush_para()
            if list_kind and list_kind != "ul":
                flush_list()
            list_kind = "ul"
            list_items.append(ul_m.group(1).strip())
            continue

        ol_m = re.match(r"^\d+\.\s+(.+)$", stripped)
        if ol_m:
            flush_para()
            if list_kind and list_kind != "ol":
                flush_list()
            list_kind = "ol"
            list_items.append(ol_m.group(1).strip())
            continue

        if list_kind:
            flush_list()
        para_lines.append(stripped)

    flush_para()
    flush_list()
    return "\n".join(out) if out else "<p>(Empty section)</p>"


def _chunk_markdown_text(md_text: str, max_chars: int = _MAX_CHAPTER_CHARS) -> list[str]:
    """Split large Markdown documents into e-reader friendly segments on paragraph boundaries."""
    body = _strip_frontmatter(md_text)
    if not body:
        return ["(No full body text archived locally for this record.)"]
    if len(body) <= max_chars:
        return [body]

    blocks = re.split(r"\n{2,}", body)
    chunks: list[str] = []
    cur: list[str] = []
    cur_len = 0

    for blk in blocks:
        blk_len = len(blk)
        # Hard split gigantic single paragraph OCR blobs gracefully
        if blk_len > max_chars:
            if cur:
                chunks.append("\n\n".join(cur))
                cur = []
                cur_len = 0
            words = blk.split(" ")
            sub: list[str] = []
            sub_len = 0
            for w in words:
                if sub and sub_len + len(w) + 1 > max_chars:
                    chunks.append(" ".join(sub))
                    sub = [w]
                    sub_len = len(w)
                else:
                    sub.append(w)
                    sub_len += len(w) + 1
            if sub:
                chunks.append(" ".join(sub))
            continue

        if cur and cur_len + blk_len + 2 > max_chars:
            chunks.append("\n\n".join(cur))
            cur = [blk]
            cur_len = blk_len
        else:
            cur.append(blk)
            cur_len += blk_len + 2

    if cur:
        chunks.append("\n\n".join(cur))
    return chunks or [body]


def _wrap_xhtml_doc(title: str, body_xhtml: str, css_rel: str = "styles/book.css") -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<!DOCTYPE html>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="en" lang="en">\n'
        "<head>\n"
        f"  <title>{_xml_safe(title)}</title>\n"
        '  <meta charset="utf-8" />\n'
        f'  <link rel="stylesheet" type="text/css" href="{_xml_safe(css_rel)}" />\n'
        "</head>\n"
        "<body>\n"
        f"{body_xhtml}\n"
        "</body>\n"
        "</html>\n"
    )


def _write_epub_file(
    out_path: Path,
    book_id: str,
    title: str,
    creator: str,
    description: str,
    chapters: list[EpubChapter],
    assets: list[EpubAsset] | None = None,
) -> int:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    modified = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    book_uuid = f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, book_id)}"
    assets = assets or []

    # 1. nav.xhtml
    nav_items = "\n".join(
        f'      <li><a href="{_xml_safe(ch.href)}">{_xml_safe(ch.title)}</a></li>'
        for ch in chapters
    )
    nav_body = (
        f"<h1>{_xml_safe(title)}</h1>\n"
        '<nav epub:type="toc" id="toc">\n'
        "  <h2>Table of Contents</h2>\n"
        '  <ol class="nav-list">\n'
        f"{nav_items}\n"
        "  </ol>\n"
        "</nav>\n"
    )
    nav_xhtml = _wrap_xhtml_doc(f"{title} — Table of Contents", nav_body, css_rel="styles/book.css")

    # 2. toc.ncx (EPUB 2 compatibility for older Kindles/readers)
    ncx_points = "\n".join(
        f'    <navPoint id="np-{i}" playOrder="{i}">\n'
        f"      <navLabel><text>{_xml_safe(ch.title)}</text></navLabel>\n"
        f'      <content src="{_xml_safe(ch.href)}" />\n'
        "    </navPoint>"
        for i, ch in enumerate(chapters, start=1)
    )
    ncx_xml = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
        "  <head>\n"
        f'    <meta name="dtb:uid" content="{_xml_safe(book_uuid)}" />\n'
        '    <meta name="dtb:depth" content="1" />\n'
        '    <meta name="dtb:totalPageCount" content="0" />\n'
        '    <meta name="dtb:maxPageNumber" content="0" />\n'
        "  </head>\n"
        f"  <docTitle><text>{_xml_safe(title)}</text></docTitle>\n"
        "  <navMap>\n"
        f"{ncx_points}\n"
        "  </navMap>\n"
        "</ncx>\n"
    )

    # 3. content.opf
    manifest_lines = [
        '    <item id="css" href="styles/book.css" media-type="text/css" />',
        '    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav" />',
        '    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml" />',
    ]
    for asset in assets:
        props_attr = f' properties="{_xml_safe(asset.properties)}"' if asset.properties else ""
        manifest_lines.append(
            f'    <item id="{_xml_safe(asset.id)}" href="{_xml_safe(asset.href)}" media-type="{_xml_safe(asset.media_type)}"{props_attr} />'
        )
    for ch in chapters:
        manifest_lines.append(
            f'    <item id="{_xml_safe(ch.id)}" href="{_xml_safe(ch.href)}" media-type="application/xhtml+xml" />'
        )

    spine_lines = ['    <itemref idref="nav" linear="no" />'] + [
        f'    <itemref idref="{_xml_safe(ch.id)}" />' for ch in chapters
    ]

    opf_xml = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="BookId" xml:lang="en">\n'
        '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
        f'    <dc:identifier id="BookId">{_xml_safe(book_uuid)}</dc:identifier>\n'
        f"    <dc:title>{_xml_safe(title)}</dc:title>\n"
        f"    <dc:creator>{_xml_safe(creator)}</dc:creator>\n"
        "    <dc:language>en</dc:language>\n"
        "    <dc:publisher>Figures of Speech Archive</dc:publisher>\n"
        f"    <dc:description>{_xml_safe(description)}</dc:description>\n"
        f'    <meta property="dcterms:modified">{modified}</meta>\n'
        "  </metadata>\n"
        "  <manifest>\n"
        + "\n".join(manifest_lines)
        + "\n  </manifest>\n"
        '  <spine toc="ncx">\n'
        + "\n".join(spine_lines)
        + "\n  </spine>\n"
        "</package>\n"
    )

    container_xml = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
        "  <rootfiles>\n"
        '    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml" />\n'
        "  </rootfiles>\n"
        "</container>\n"
    )

    with zipfile.ZipFile(out_path, "w") as zf:
        # Must be uncompressed and the very first entry per OCF spec
        zi_mime = zipfile.ZipInfo("mimetype")
        zi_mime.compress_type = zipfile.ZIP_STORED
        zf.writestr(zi_mime, b"application/epub+zip")

        zf.writestr("META-INF/container.xml", container_xml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/content.opf", opf_xml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/nav.xhtml", nav_xhtml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/toc.ncx", ncx_xml.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/styles/book.css", BOOK_CSS.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)

        for asset in assets:
            zf.writestr(f"OEBPS/{asset.href}", asset.data, compress_type=zipfile.ZIP_DEFLATED)

        for ch in chapters:
            doc = _wrap_xhtml_doc(ch.title, ch.body_xhtml, css_rel="styles/book.css")
            zf.writestr(f"OEBPS/{ch.href}", doc.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)

    return out_path.stat().st_size


def _load_portrait_asset(fig_data: dict[str, Any]) -> EpubAsset | None:
    pinfo = fig_data.get("portrait")
    if not pinfo:
        return None
    rel = pinfo.get("image", "").lstrip("/")
    name = Path(rel).name
    fpath = PORTRAITS_DIR / name
    if not fpath.exists():
        return None
    ext = fpath.suffix.lower()
    mtype = "image/jpeg" if ext in {".jpg", ".jpeg"} else "image/png" if ext == ".png" else "image/webp"
    return EpubAsset(
        id=f"cover-{fig_data['slug']}",
        href=f"images/{name}",
        media_type=mtype,
        data=fpath.read_bytes(),
        properties="cover-image",
    )


def _render_figure_dossier_xhtml(
    fig: dict[str, Any],
    sources_for_fig: list[dict[str, Any]],
    portrait_rel: str | None = None,
) -> str:
    parts: list[str] = []
    parts.append(f'<div class="eyebrow">{_xml_safe(fig["lifespan"])} · {_xml_safe(fig["era"])} · {_xml_safe(fig["region"])}</div>')
    parts.append(f"<h1>{_xml_safe(fig['name'])}</h1>")
    parts.append(f"<p><em>{_xml_safe(fig['epithet'])}</em></p>")

    if portrait_rel and fig.get("portrait"):
        po = fig["portrait"]
        parts.append(
            '<div class="portrait-wrap">'
            f'<img src="{_xml_safe(portrait_rel)}" alt="{_xml_safe(po["alt"])}" />'
            f'<div class="caption">{_xml_safe(po["caption"])} ({_xml_safe(po["license"])})</div>'
            "</div>"
        )

    parts.append(
        '<div class="meta-box">'
        f'<strong>Editorial Stance:</strong> {_xml_safe(fig["editorialStance"])}<br />'
        f'<strong>Roles:</strong> {_xml_safe(", ".join(fig["roles"]))}<br />'
        f'<strong>Archived Sources:</strong> {len(sources_for_fig)} '
        f'({sum(s.get("word_count", 0) for s in sources_for_fig):,} cleaned words)'
        "</div>"
    )
    parts.append(f"<p>{_xml_safe(fig['leadThesis'])}</p>")

    # 1. Historical Context
    parts.append("<h2>1. Historical Context</h2>")
    for ctx in fig.get("historicalContext", []):
        parts.append(f"<h3>{_xml_safe(ctx['title'])}</h3>")
        parts.append(f"<p>{_xml_safe(ctx['body'])}</p>")

    # 2. Inner Life & Spiritual World
    sp = fig.get("spiritualDimension")
    if sp:
        parts.append(f"<h2>2. {_xml_safe(sp['heading'])}</h2>")
        parts.append(f"<p>{_xml_safe(sp['summary'])}</p>")
        for exp in sp.get("experiences", []):
            parts.append(f"<h3>{_xml_safe(exp['title'])} ({_xml_safe(exp['date'])})</h3>")
            parts.append(f"<p>{_xml_safe(exp['detail'])}</p>")
            if exp.get("quote"):
                parts.append(f"<blockquote><p>{_xml_safe(exp['quote'])}</p></blockquote>")
        parts.append(f"<p><strong>Why this matters:</strong> {_xml_safe(sp['whyItMatters'])}</p>")

    # 3. Claims vs Primary Record
    parts.append("<h2>3. Modern Claims vs. Primary Record</h2>")
    for cl in fig.get("claimsAudit", []):
        parts.append('<div class="claim-block">')
        parts.append(f'<div class="verdict">{_xml_safe(cl["verdict"])}</div>')
        parts.append(f"<h3>\"{_xml_safe(cl['claim'])}\"</h3>")
        parts.append(f"<p><strong>{_xml_safe(cl['shortAnswer'])}</strong></p>")
        parts.append(f"<p>{_xml_safe(cl['analysis'])}</p>")
        for ev in cl.get("primaryEvidence", []):
            parts.append(
                f"<blockquote><p>\"{_xml_safe(ev['quote'])}\"</p>"
                f'<p class="note">— {_xml_safe(ev["sourceLabel"])} ({_xml_safe(ev["date"])}) · {_xml_safe(ev["contextNote"])}</p>'
                "</blockquote>"
            )
        parts.append("</div>")

    # 4. Chronology
    parts.append("<h2>4. Primary-Source Chronology</h2>")
    parts.append("<ol>")
    for step in fig.get("timeline", []):
        parts.append(
            f"<li><strong>{_xml_safe(step['date'])} — {_xml_safe(step['title'])}:</strong> "
            f"{_xml_safe(step['detail'])}</li>"
        )
    parts.append("</ol>")

    # 5. Own Words
    parts.append("<h2>5. In Their Own Words</h2>")
    for ow in fig.get("ownWords", []):
        parts.append(f"<h3>{_xml_safe(ow['title'])} ({_xml_safe(ow['date'])})</h3>")
        parts.append(f"<blockquote><p>\"{_xml_safe(ow['quote'])}\"</p></blockquote>")
        parts.append(f'<p class="note">{_xml_safe(ow["sourceLabel"])} — {_xml_safe(ow["commentary"])}</p>')

    # 6. Personality, Intimate Writings & Further Reading
    ip = fig.get("intimatePortrait")
    if ip:
        parts.append(f"<h2>6. Up Close: {_xml_safe(ip['heading'])}</h2>")
        parts.append(f"<p>{_xml_safe(ip['intro'])}</p>")
        for gl in ip.get("glimpses", []):
            parts.append(f"<h3>{_xml_safe(gl['title'])} ({_xml_safe(gl['date'])})</h3>")
            parts.append(f'<p class="note"><em>Setting:</em> {_xml_safe(gl["setting"])}</p>')
            ex_paras = [p.strip() for p in re.split(r"\n{2,}", gl["excerpt"]) if p.strip()]
            ex_html = "".join(f"<p>{_xml_safe(ep)}</p>" for ep in ex_paras)
            parts.append(f"<blockquote>{ex_html}</blockquote>")
            parts.append(f"<p>{_xml_safe(gl['sourceLabel'])}: {_xml_safe(gl['whyItRevealsThem'])}</p>")
        if ip.get("furtherReading"):
            parts.append("<h3>Recommended Further Reading</h3><ul>")
            for fr in ip["furtherReading"]:
                parts.append(f"<li><strong>{_xml_safe(fr['title'])}</strong> — {_xml_safe(fr['note'])}</li>")
            parts.append("</ul>")

    # 7. Honest Reckoning
    hr = fig.get("honestReckoning")
    if hr:
        parts.append("<h2>7. Honest Reckoning</h2>")
        parts.append("<h3>What Modern Caricatures Get Wrong</h3><ul>")
        for pt in hr.get("whatCaricatureGetsWrong", []):
            parts.append(f"<li>{_xml_safe(pt)}</li>")
        parts.append("</ul><h3>What Survives Primary-Source Scrutiny</h3><ul>")
        for pt in hr.get("whatSurvivesScrutiny", []):
            parts.append(f"<li>{_xml_safe(pt)}</li>")
        parts.append("</ul>")
        parts.append(f"<p><strong>Closing Synthesis:</strong> {_xml_safe(hr['closingSynthesis'])}</p>")

    # 8. Source Inventory
    parts.append(f"<h2>8. Archived Sources ({len(sources_for_fig)})</h2><ul>")
    for s in sources_for_fig:
        parts.append(
            f"<li><strong>{_xml_safe(s['title'])}</strong> ({_xml_safe(s['author'])}, {_xml_safe(s['date'])}) "
            f"— {s.get('word_count', 0):,} words · {_xml_safe(s['citation'])}</li>"
        )
    parts.append("</ul>")

    return "\n".join(parts)


def _render_source_chapters(
    src_meta: dict[str, Any],
    id_prefix: str,
) -> list[EpubChapter]:
    """Build chapter list (pre-chunked XHTML) for a single source document + translation if present."""
    chapters: list[EpubChapter] = []

    meta_header = (
        f'<div class="eyebrow">{_xml_safe(src_meta["figure_name"])} · {_xml_safe(src_meta["original_language"].upper())} · {_xml_safe(src_meta["access_status"])}</div>'
        f"<h1>{_xml_safe(src_meta['title'])}</h1>"
        '<div class="meta-box">'
        f"<strong>Author / Custodian:</strong> {_xml_safe(src_meta['author'])}<br />"
        f"<strong>Date:</strong> {_xml_safe(src_meta['date'])}<br />"
        f"<strong>Citation:</strong> {_xml_safe(src_meta['citation'])}<br />"
        f"<strong>Origin URL:</strong> {_xml_safe(src_meta['origin_url'])}<br />"
        f"<strong>Word Count:</strong> {src_meta.get('word_count', 0):,}"
        "</div>"
        f"<p>{_xml_safe(src_meta.get('notes', ''))}</p>"
    )

    clean_rel = src_meta.get("clean_path")
    clean_text = ""
    if clean_rel and (CORPUS_DIR / clean_rel).exists():
        clean_text = (CORPUS_DIR / clean_rel).read_text(encoding="utf-8")

    # English companion first if present so e-readers read cleanly in English before original language
    trans_rel = src_meta.get("translation_path")
    if trans_rel and (CORPUS_DIR / trans_rel).exists():
        trans_text = (CORPUS_DIR / trans_rel).read_text(encoding="utf-8")
        t_chunks = _chunk_markdown_text(trans_text)
        for idx, chunk in enumerate(t_chunks, start=1):
            suffix = f" (Part {idx}/{len(t_chunks)})" if len(t_chunks) > 1 else ""
            body = (meta_header if idx == 1 else "") + _markdown_chunk_to_xhtml(chunk)
            chapters.append(
                EpubChapter(
                    id=f"{id_prefix}-tr-{idx}",
                    href=f"{id_prefix}_tr_{idx:03d}.xhtml",
                    title=f"{src_meta['title']} [English Translation]{suffix}",
                    body_xhtml=body,
                )
            )
        meta_header = ""

    chunks = _chunk_markdown_text(clean_text)
    lang_tag = src_meta["original_language"].upper()
    orig_suffix_label = f" [{lang_tag} Original]" if (trans_rel and (CORPUS_DIR / trans_rel).exists()) else ""
    for idx, chunk in enumerate(chunks, start=1):
        part_tag = f" (Part {idx}/{len(chunks)})" if len(chunks) > 1 else ""
        body = (meta_header if idx == 1 else "") + _markdown_chunk_to_xhtml(chunk)
        chapters.append(
            EpubChapter(
                id=f"{id_prefix}-{idx}",
                href=f"{id_prefix}_{idx:03d}.xhtml",
                title=f"{src_meta['title']}{orig_suffix_label}{part_tag}",
                body_xhtml=body,
            )
        )

    return chapters


def run_export_epub(output_dir: Path | None = None, figure_filter: str | None = None) -> dict[str, Any]:
    out_root = output_dir or DEFAULT_DOWNLOADS_DIR
    out_root.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    # Load all figure dossiers chronologically (birthYear ascending)
    fig_dicts: list[dict[str, Any]] = []
    for p in sorted(FIGURES_CONTENT_DIR.glob("*.json")):
        fig_dicts.append(json.loads(p.read_text(encoding="utf-8")))
    fig_dicts.sort(key=lambda d: (d.get("birthYear", 0), d.get("name", "")))

    sources_by_figure: dict[str, list[dict[str, Any]]] = {}
    for s in manifest["sources"]:
        sources_by_figure.setdefault(s["figure"], []).append(s)

    generated_entries: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "anthology": None,
        "omnibus": None,
        "figures": {},
        "sources": {},
    }

    # Pre-build & cache per-source chapters once so omnibus/per-figure/per-source share parsed XHTML
    cached_source_chapters: dict[str, list[EpubChapter]] = {}
    target_sources = [
        s for s in manifest["sources"] if not figure_filter or s["figure"] == figure_filter
    ]

    for s in target_sources:
        sid = s["id"]
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "_", sid)
        src_chapters = _render_source_chapters(s, f"src_{safe_id}")
        cached_source_chapters[sid] = src_chapters

        src_out = out_root / "sources" / f"{sid}.epub"
        src_size = _write_epub_file(
            out_path=src_out,
            book_id=f"https://michaelrussell4.github.io/figures-of-speech/corpus/{sid}/",
            title=s["title"],
            creator=f"{s['author']} (Figures of Speech Archive)",
            description=s.get("notes", ""),
            chapters=src_chapters,
        )
        generated_entries["sources"][sid] = {
            "href": f"/downloads/sources/{sid}.epub",
            "bytes": src_size,
            "sizeLabel": _format_bytes(src_size),
        }

    # Per-figure Dossier EPUBs & Per-figure Complete Bundles
    target_figs = [f for f in fig_dicts if not figure_filter or f["slug"] == figure_filter]
    anthology_chapters: list[EpubChapter] = []
    omnibus_chapters: list[EpubChapter] = []

    if not figure_filter:
        intro_html = (
            '<div class="eyebrow">Primary-Source Archive &amp; Historical Audit</div>'
            "<h1>Figures of Speech — Complete Archive</h1>"
            f"<p>This edition compiles {len(fig_dicts)} primary-source historical dossiers "
            f"grounded in {manifest['total_sources']} archived texts ({manifest['total_words']:,} cleaned words) "
            "spanning Socrates (470 BCE) through Mother Teresa (1997).</p>"
            "<h2>Editorial Methodology</h2>"
            "<p>Anti-presentism is not apologetics. Each figure is examined through surviving letters, trial transcripts, "
            "notebooks, and contemporaneous eyewitnesses—preserving their spiritual interiority alongside candid reckoning.</p>"
        )
        anthology_chapters.append(
            EpubChapter(id="anthology-intro", href="intro.xhtml", title="About Figures of Speech", body_xhtml=intro_html)
        )
        omnibus_chapters.append(
            EpubChapter(
                id="omnibus-intro",
                href="intro.xhtml",
                title="About Figures of Speech (Complete Primary Corpus)",
                body_xhtml=intro_html + "<p><strong>Omnibus Edition:</strong> Includes every primary text, transcript, and English companion translation archived on the site.</p>",
            )
        )

    for fig in target_figs:
        slug = fig["slug"]
        f_sources = sources_by_figure.get(slug, [])
        portrait_asset = _load_portrait_asset(fig)
        assets = [portrait_asset] if portrait_asset else []

        dossier_body_with_img = _render_figure_dossier_xhtml(
            fig,
            f_sources,
            portrait_rel=portrait_asset.href if portrait_asset else None,
        )
        dossier_body_no_img = _render_figure_dossier_xhtml(fig, f_sources, portrait_rel=None)

        fig_chapter = EpubChapter(
            id=f"fig-{slug}",
            href=f"fig_{slug}.xhtml",
            title=f"{fig['name']} ({fig['lifespan']})",
            body_xhtml=dossier_body_with_img,
        )

        # 1) Lightweight Per-Figure Dossier EPUB
        fig_epub_path = out_root / "figures" / f"{slug}.epub"
        fig_size = _write_epub_file(
            out_path=fig_epub_path,
            book_id=f"https://michaelrussell4.github.io/figures-of-speech/figures/{slug}/",
            title=f"{fig['name']} — Primary-Source Dossier",
            creator="Figures of Speech Archive",
            description=fig["summary"],
            chapters=[fig_chapter],
            assets=assets,
        )

        # 2) Per-Figure Complete Bundle (Dossier + Full Primary Sources)
        bundle_chapters = [fig_chapter]
        for s in f_sources:
            bundle_chapters.extend(cached_source_chapters[s["id"]])

        bundle_epub_path = out_root / "figures" / f"{slug}-complete.epub"
        bundle_size = _write_epub_file(
            out_path=bundle_epub_path,
            book_id=f"https://michaelrussell4.github.io/figures-of-speech/figures/{slug}/complete",
            title=f"{fig['name']} — Dossier & Complete Primary Corpus",
            creator=f"{fig['name']} / Figures of Speech Archive",
            description=f"{fig['summary']} Includes all {len(f_sources)} archived primary sources.",
            chapters=bundle_chapters,
            assets=assets,
        )

        generated_entries["figures"][slug] = {
            "dossier": {
                "href": f"/downloads/figures/{slug}.epub",
                "bytes": fig_size,
                "sizeLabel": _format_bytes(fig_size),
            },
            "complete": {
                "href": f"/downloads/figures/{slug}-complete.epub",
                "bytes": bundle_size,
                "sizeLabel": _format_bytes(bundle_size),
            },
        }

        if not figure_filter:
            anthology_ch = EpubChapter(
                id=f"anth-{slug}",
                href=f"anth_{slug}.xhtml",
                title=f"{fig['name']} ({fig['lifespan']})",
                body_xhtml=dossier_body_no_img,
            )
            anthology_chapters.append(anthology_ch)
            omnibus_chapters.append(anthology_ch)
            for s in f_sources:
                omnibus_chapters.extend(cached_source_chapters[s["id"]])

    if not figure_filter:
        anth_path = out_root / "figures-of-speech-anthology.epub"
        anth_size = _write_epub_file(
            out_path=anth_path,
            book_id="https://michaelrussell4.github.io/figures-of-speech/anthology",
            title=f"Figures of Speech — Complete {len(fig_dicts)}-Figure Anthology",
            creator="Figures of Speech Archive",
            description=f"All {len(fig_dicts)} historical reappraisals spanning 470 BCE to 1997 CE.",
            chapters=anthology_chapters,
        )
        generated_entries["anthology"] = {
            "href": "/downloads/figures-of-speech-anthology.epub",
            "bytes": anth_size,
            "sizeLabel": _format_bytes(anth_size),
        }

        omni_path = out_root / "figures-of-speech-complete-corpus.epub"
        omni_size = _write_epub_file(
            out_path=omni_path,
            book_id="https://michaelrussell4.github.io/figures-of-speech/complete-corpus",
            title="Figures of Speech — Complete Anthology & Primary Source Corpus",
            creator="Figures of Speech Archive",
            description=f"Complete archive: {len(fig_dicts)} dossiers plus {manifest['total_sources']} cleaned primary texts ({manifest['total_words']:,} words).",
            chapters=omnibus_chapters,
        )
        generated_entries["omnibus"] = {
            "href": "/downloads/figures-of-speech-complete-corpus.epub",
            "bytes": omni_size,
            "sizeLabel": _format_bytes(omni_size),
        }

    manifest_out = out_root / "epub-manifest.json"
    manifest_out.write_text(json.dumps(generated_entries, indent=2, ensure_ascii=False), encoding="utf-8")

    total_epubs = (
        len(generated_entries["sources"])
        + len(generated_entries["figures"]) * 2
        + (2 if not figure_filter else 0)
    )
    total_bytes = sum(
        v["bytes"] for v in generated_entries["sources"].values()
    ) + sum(
        v["dossier"]["bytes"] + v["complete"]["bytes"] for v in generated_entries["figures"].values()
    ) + (
        (generated_entries["anthology"]["bytes"] if generated_entries["anthology"] else 0)
        + (generated_entries["omnibus"]["bytes"] if generated_entries["omnibus"] else 0)
    )
    print(f"Exported {total_epubs} EPUB 3 files ({_format_bytes(total_bytes)} total) into {out_root}")
    return generated_entries
