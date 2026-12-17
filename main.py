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

QUERY_ALIASES = {
    "cr7": "Cristiano Ronaldo football",
    "ronaldo": "Cristiano Ronaldo football",
}
STOP_WORDS = {"a", "an", "the", "of", "for", "in", "on", "with", "to", "and", "or", "wallpaper", "images", "image", "photo", "photos"}


def expand_query(query: str) -> str:
    return QUERY_ALIASES.get(query.strip().casefold(), query.strip())


def clean_http_url(value):
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not value:
        return None
    try:
        parsed = urlsplit(value)
        if parsed.scheme.lower() in ("http", "https") and parsed.netloc:
            return value
    except ValueError:
        pass
    return None


def unique_by_url(items, key="url"):
    seen, output = set(), []
    for item in items:
        value = item.get(key)
        if value and value not in seen:
            seen.add(value)
            output.append(item)
    return output


def query_terms(query):
    return [word for word in re.findall(r"[a-z0-9]+", query.casefold()) if len(word) > 1 and word not in STOP_WORDS]


def image_relevance(item, query):
    terms = query_terms(query)
    if not terms:
        return 1.0
    # Image titles are the strongest signal; source/page URL are secondary.
    title = str(item.get("title") or "").casefold()
    source = str(item.get("source") or "").casefold()
    page = str(item.get("url") or "").casefold()
    title_hits = sum(1 for term in terms if term in title)
    other_hits = sum(1 for term in terms if term in source or term in page)
    return (title_hits * 3 + other_hits) / (len(terms) * 3)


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
        with DDGS(timeout=15) as ddgs:
            if type == "images":
                # Bing's image index is used directly rather than mixing in web results.
                raw_results = list(ddgs.images(
                    provider_query,
                    region="in-en",
                    safesearch="moderate",
                    max_results=60,
                    backend="bing",
                ))
            elif type == "videos":
                raw_results = list(ddgs.videos(
                    provider_query,
                    region="in-en",
                    safesearch="moderate",
                    max_results=30,
                    backend="duckduckgo",
                ))
            else:
                raw_results = list(ddgs.text(
                    provider_query,
                    region="in-en",
                    safesearch="moderate",
                    max_results=30,
                ))

        results = []
        for item in raw_results:
            if type == "images":
                image_url = clean_http_url(item.get("image"))
                page_url = clean_http_url(item.get("url")) or image_url
                if not image_url:
                    continue
                results.append({
                    "title": str(item.get("title") or "Image result"),
                    "url": page_url,
                    "image": image_url,
                    "source": str(item.get("source") or ""),
                    "width": item.get("width"),
                    "height": item.get("height"),
                })

            elif type == "videos":
                # DDGS videos use `content` for the watch-page URL and
                # `images.large` / `images.medium` for the thumbnail.
                page_url = clean_http_url(item.get("content") or item.get("url"))
                if not page_url:
                    continue
                images = item.get("images")
                thumbnail = None
                if isinstance(images, dict):
                    thumbnail = images.get("large") or images.get("medium") or images.get("small")
                thumbnail = clean_http_url(thumbnail or item.get("thumbnail"))
                results.append({
                    "title": str(item.get("title") or page_url),
                    "url": page_url,
                    "image": thumbnail,
                    "embed_url": clean_http_url(item.get("embed_url")),
                    "description": str(item.get("description") or ""),
                    "duration": str(item.get("duration") or ""),
                    "publisher": str(item.get("publisher") or item.get("provider") or ""),
                    "published": str(item.get("published") or ""),
                })

            else:
                page_url = clean_http_url(item.get("href") or item.get("url"))
                if not page_url:
                    continue
                results.append({
                    "title": str(item.get("title") or page_url),
                    "url": page_url,
                    "description": str(item.get("body") or item.get("description") or ""),
                })

        if type == "images":
            # Filter weak matches instead of filling the grid with unrelated pictures.
            results = [item for item in results if image_relevance(item, provider_query) >= 0.34]
            results.sort(key=lambda item: image_relevance(item, provider_query), reverse=True)
            results = unique_by_url(results, "image")
        else:
            results = unique_by_url(results, "url")

        return {"query": query, "type": type, "count": len(results), "results": results}

    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"The {type} search provider is temporarily unavailable. Please try again.",
        ) from exc


@app.get("/health")
def health():
    return {"status": "ok", "engine": "Gummadi Web", "version": "1.0.0"}
