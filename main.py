from pathlib import Path
from urllib.parse import urlsplit
import re

from ddgs import DDGS
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse

BASE_DIR = Path(__file__).resolve().parent
INDEX_FILE = BASE_DIR / "index.html"

app = FastAPI(
    title="Gummadi Web",
    description="A colourful independent search engine by IC Productions.",
    version="1.0.0",
)

# A few common nicknames are expanded so the search provider understands them.
QUERY_ALIASES = {
    "cr7": "Cristiano Ronaldo CR7",
    "ronaldo": "Cristiano Ronaldo football",
}


def expand_query(query: str) -> str:
    return QUERY_ALIASES.get(query.strip().casefold(), query)


def clean_http_url(value):
    """Return an absolute HTTP(S) URL, or None."""
    if not isinstance(value, str):
        return None

    value = value.strip()
    if not value:
        return None

    try:
        parsed = urlsplit(value)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            return None
        return value
    except ValueError:
        return None


def unique_by_url(items, key="url"):
    seen = set()
    unique = []
    for item in items:
        value = item.get(key)
        if not value or value in seen:
            continue
        seen.add(value)
        unique.append(item)
    return unique


def image_relevance(item, query):
    """Prefer image results whose title/source mention the searched subject."""
    query_terms = [term for term in re.findall(r"[a-z0-9]+", query.casefold()) if len(term) > 1]
    if not query_terms:
        return 0

    searchable = " ".join([
        str(item.get("title") or ""),
        str(item.get("source") or ""),
        str(item.get("url") or ""),
    ]).casefold()

    score = 0
    for term in query_terms:
        if term in searchable:
            score += 3
    return score


@app.get("/", include_in_schema=False)
def homepage():
    if not INDEX_FILE.exists():
        raise HTTPException(status_code=404, detail="index.html was not found.")
    return FileResponse(INDEX_FILE)


@app.get("/api/search")
def search(
    q: str = Query(..., min_length=1, max_length=300),
    type: str = Query("web", pattern="^(web|images|videos)$"),
):
    query = q.strip()
    if not query:
        raise HTTPException(status_code=400, detail="Enter something to search.")

    provider_query = expand_query(query)

    try:
        with DDGS() as ddgs:
            if type == "images":
                raw_results = list(ddgs.images(
                    provider_query,
                    max_results=40,
                    safesearch="moderate",
                ))
            elif type == "videos":
                raw_results = list(ddgs.videos(
                    provider_query,
                    max_results=25,
                    safesearch="moderate",
                ))
            else:
                # Ask for a larger result set; the old limit of 10 was restrictive.
                raw_results = list(ddgs.text(
                    provider_query,
                    max_results=30,
                    safesearch="moderate",
                ))

        results = []

        for item in raw_results:
            if type == "images":
                # Keep the direct image asset separate from the page that hosts it.
                # DDGS image records can omit optional metadata, so normalize safely.
                image_url = clean_http_url(item.get("image") or item.get("thumbnail"))
                if not image_url:
                    continue

                page_url = clean_http_url(item.get("url")) or image_url
                results.append({
                    "title": str(item.get("title") or "Image result"),
                    "url": page_url,
                    "image": image_url,
                    "source": str(item.get("source") or ""),
                    "width": item.get("width") if isinstance(item.get("width"), (int, float)) else None,
                    "height": item.get("height") if isinstance(item.get("height"), (int, float)) else None,
                })

            elif type == "videos":
                page_url = clean_http_url(item.get("content") or item.get("url"))
                if not page_url:
                    continue

                images = item.get("images")
                thumbnail = (
                    images.get("large") or images.get("medium")
                    if isinstance(images, dict)
                    else item.get("thumbnail")
                )

                results.append({
                    "title": item.get("title") or page_url,
                    "url": page_url,
                    "image": clean_http_url(thumbnail),
                    "description": item.get("description") or item.get("publisher") or "",
                    "duration": item.get("duration") or "",
                })

            else:
                page_url = clean_http_url(item.get("href") or item.get("url"))
                if not page_url:
                    continue

                results.append({
                    "title": item.get("title") or page_url,
                    "url": page_url,
                    "description": item.get("body") or item.get("description") or "",
                })

        if type == "images":
            # Sort likely subject matches first, then remove duplicate image URLs.
            results.sort(key=lambda item: image_relevance(item, provider_query), reverse=True)
            results = unique_by_url(results, "image")
        else:
            results = unique_by_url(results, "url")

        return {
            "query": query,
            "type": type,
            "count": len(results),
            "results": results,
        }

    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"The {type} search provider is temporarily unavailable. Please try again.",
        ) from exc


@app.get("/health")
def health():
    return {"status": "ok", "engine": "Gummadi Web", "version": "1.0.0"}
