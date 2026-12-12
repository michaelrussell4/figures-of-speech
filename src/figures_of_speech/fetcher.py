from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from .models import USER_AGENT, FigureRegistry, load_registries


def _raw_ext(strategy: str) -> str:
    if strategy in {"html"}:
        return ".html"
    if strategy in {"text", "ia_text"}:
        return ".txt"
    if strategy in {"pmc_xml"}:
        return ".xml"
    return ".json"


def _fetch_url(client: httpx.Client, url: str) -> tuple[int, str, bytes]:
    resp = client.get(url)
    resp.raise_for_status()
    return resp.status_code, resp.headers.get("content-type", ""), resp.content


def _fetch_source(client: httpx.Client, reg: FigureRegistry, source: dict[str, Any], force: bool) -> dict[str, Any]:
    raw_dir = reg.directory / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    sid = source["id"]
    strategy = source.get("fetch_strategy", "text")
    now = datetime.now(timezone.utc).isoformat()

    if strategy == "archival_reference":
        out_path = raw_dir / f"{sid}.json"
        payload = {
            "id": sid,
            "strategy": strategy,
            "fetched_at": now,
            "status": "archival_reference",
            "origin_url": source["origin_url"],
            "notes": source.get("notes", ""),
        }
        out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return {"id": sid, "status": "archival_reference", "raw_file": out_path.name}

    out_path = raw_dir / f"{sid}{_raw_ext(strategy)}"
    if out_path.exists() and out_path.stat().st_size > 0 and not force:
        return {"id": sid, "status": "cached", "raw_file": out_path.name, "bytes": out_path.stat().st_size}

    try:
        if strategy == "jsp_multipage":
            from bs4 import BeautifulSoup

            base = source["fetch_url"].rstrip("/")
            start_page = int(source.get("start_page", 1))
            max_pages = int(source.get("max_pages", 10))
            pages: list[dict[str, Any]] = []
            for pno in range(start_page, max_pages + 1):
                try:
                    _, _, pbytes = _fetch_url(client, f"{base}/{pno}")
                    psoup = BeautifulSoup(pbytes.decode("utf-8", errors="replace"), "html.parser")
                    nd = psoup.find("script", id="__NEXT_DATA__")
                    if nd and nd.string:
                        ndata = json.loads(nd.string)
                        summary = ndata.get("props", {}).get("pageProps", {}).get("summary", {})
                        pages.append({"page": pno, "summary": summary})
                except Exception:
                    if pno == start_page:
                        raise
                    break
            out_path.write_text(json.dumps({"fetched_at": now, "pages": pages}, ensure_ascii=False), encoding="utf-8")
            return {"id": sid, "status": "fetched", "raw_file": out_path.name, "bytes": out_path.stat().st_size}

        if strategy in {"text", "html"}:
            status_code, ct, content = _fetch_url(client, source["fetch_url"])
            out_path.write_bytes(content)
            if source.get("metadata_url"):
                try:
                    _, _, mcontent = _fetch_url(client, source["metadata_url"])
                    (raw_dir / f"{sid}.meta.json").write_bytes(mcontent)
                except Exception:
                    pass
            return {"id": sid, "status": "fetched", "http_status": status_code, "content_type": ct, "raw_file": out_path.name, "bytes": len(content)}

        if strategy == "ia_text":
            ia_meta_json: dict[str, Any] = {}
            meta_url = source.get("metadata_url")
            if not meta_url and "archive.org/details/" in source.get("origin_url", ""):
                ia_id = source["origin_url"].rstrip("/").split("/")[-1]
                meta_url = f"https://archive.org/metadata/{ia_id}"
            if meta_url:
                _, _, mcontent = _fetch_url(client, meta_url)
                (raw_dir / f"{sid}.meta.json").write_bytes(mcontent)
                ia_meta_json = json.loads(mcontent.decode("utf-8", errors="replace"))

            target_url = source.get("fetch_url")
            content: bytes | None = None
            status_code = 200
            ct = "text/plain"
            if target_url:
                try:
                    status_code, ct, content = _fetch_url(client, target_url)
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code != 404:
                        raise
            if content is None:
                ia_id = ia_meta_json.get("metadata", {}).get("identifier") or source.get("origin_url", "").rstrip("/").split("/")[-1]
                files = ia_meta_json.get("files", [])
                txt_candidates = [f["name"] for f in files if f.get("name", "").endswith("_djvu.txt")] or [
                    f["name"] for f in files if f.get("name", "").endswith(".txt")
                ]
                if not txt_candidates:
                    raise RuntimeError(f"No .txt file found in IA metadata for {ia_id}")
                fallback_url = f"https://archive.org/download/{ia_id}/{quote(txt_candidates[0])}"
                status_code, ct, content = _fetch_url(client, fallback_url)
            out_path.write_bytes(content)
            return {"id": sid, "status": "fetched", "http_status": status_code, "content_type": ct, "raw_file": out_path.name, "bytes": len(content)}

        if strategy == "ia_meta":
            status_code, ct, content = _fetch_url(client, source["fetch_url"])
            out_path.write_bytes(content)
            return {"id": sid, "status": "fetched", "http_status": status_code, "content_type": ct, "raw_file": out_path.name, "bytes": len(content)}

        if strategy == "pmc_xml":
            status_code, ct, content = _fetch_url(client, source["fetch_url"])
            out_path.write_bytes(content)
            return {"id": sid, "status": "fetched", "http_status": status_code, "content_type": ct, "raw_file": out_path.name, "bytes": len(content)}

        if strategy == "pubmed_crossref":
            bundle: dict[str, Any] = {"fetched_at": now}
            _, _, xml_bytes = _fetch_url(client, source["fetch_url"])
            bundle["pubmed_xml"] = xml_bytes.decode("utf-8", errors="replace")
            if source.get("metadata_url"):
                _, _, cr_bytes = _fetch_url(client, source["metadata_url"])
                bundle["crossref"] = json.loads(cr_bytes.decode("utf-8", errors="replace"))
            out_path.write_text(json.dumps(bundle, indent=2, ensure_ascii=False), encoding="utf-8")
            return {"id": sid, "status": "fetched", "raw_file": out_path.name, "bytes": out_path.stat().st_size}

        if strategy == "pubmed_multi":
            _, _, xml_bytes = _fetch_url(client, source["fetch_url"])
            bundle = {"fetched_at": now, "pubmed_xml": xml_bytes.decode("utf-8", errors="replace")}
            out_path.write_text(json.dumps(bundle, indent=2, ensure_ascii=False), encoding="utf-8")
            return {"id": sid, "status": "fetched", "raw_file": out_path.name, "bytes": out_path.stat().st_size}

        if strategy == "crossref_openalex":
            bundle = {"fetched_at": now}
            _, _, cr_bytes = _fetch_url(client, source["fetch_url"])
            bundle["crossref"] = json.loads(cr_bytes.decode("utf-8", errors="replace"))
            if source.get("metadata_url"):
                try:
                    _, _, oa_bytes = _fetch_url(client, source["metadata_url"])
                    bundle["openalex"] = json.loads(oa_bytes.decode("utf-8", errors="replace"))
                except Exception as exc:
                    bundle["openalex_error"] = str(exc)
            out_path.write_text(json.dumps(bundle, indent=2, ensure_ascii=False), encoding="utf-8")
            return {"id": sid, "status": "fetched", "raw_file": out_path.name, "bytes": out_path.stat().st_size}

        return {"id": sid, "status": "error", "error": f"Unknown strategy: {strategy}"}

    except Exception as exc:
        return {"id": sid, "status": "error", "error": str(exc)}


def run_fetch(figure_filter: str | None = None, force: bool = False) -> list[dict[str, Any]]:
    """Fetch all configured primary sources into corpus/<figure>/raw/."""
    registries = load_registries(figure_filter)
    summary: list[dict[str, Any]] = []
    with httpx.Client(
        headers={"User-Agent": USER_AGENT},
        timeout=httpx.Timeout(45.0, connect=15.0),
        follow_redirects=True,
    ) as client:
        for reg in registries:
            results = []
            for source in reg.sources:
                res = _fetch_source(client, reg, source, force=force)
                results.append(res)
                print(f"[{reg.figure}] {source['id']}: {res['status']}" + (f" ({res.get('bytes', 0):,} B)" if "bytes" in res else ""))
            log = {
                "figure": reg.figure,
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "results": results,
            }
            (reg.directory / "fetch_log.json").write_text(json.dumps(log, indent=2, ensure_ascii=False), encoding="utf-8")
            summary.append(log)
    return summary
