
from pathlib import Path
from urllib.parse import urlsplit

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


def clean_http_url(value):
    """Return a normalized absolute HTTP(S) URL, or None."""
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


@app.get("/", include_in_schema=False)
def homepage():
    if not INDEX_FILE.exists():
        raise HTTPException(
            status_code=404,
            detail="index.html was not found."
        )

    return FileResponse(INDEX_FILE)


@app.get("/api/search")
def search(
    q: str = Query(..., min_length=1, max_length=300),
    type: str = Query("web", pattern="^(web|images|videos)$"),
):
    query = q.strip()

    if not query:
        raise HTTPException(
            status_code=400,
            detail="Enter something to search."
        )

    try:

        with DDGS() as ddgs:

            if type == "images":

                raw_results = list(
                    ddgs.images(
                        query,
                        max_results=24,
                        safesearch="moderate"
                    )
                )

            elif type == "videos":

                raw_results = list(
                    ddgs.videos(
                        query,
                        max_results=18,
                        safesearch="moderate"
                    )
                )

            else:

                raw_results = list(
                    ddgs.text(
                        query,
                        max_results=10,
                        safesearch="moderate"
                    )
                )

        results = []

        for item in raw_results:

            if type == "images":

                # DDGS image providers can use slightly different field names.
                image_url = clean_http_url(
                    item.get("image")
                    or item.get("thumbnail")
                    or item.get("image_url")
                )

                page_url = clean_http_url(
                    item.get("url") or item.get("source_url")
                )

                # Keep usable images even when the provider omits the source page.
                if not image_url:
                    continue

                if not page_url:
                    page_url = image_url

                results.append({
                    "title": item.get("title") or "Image result",
                    "url": page_url,
                    "image": image_url,
                    "thumbnail": clean_http_url(item.get("thumbnail")),
                    "source": item.get("source") or item.get("source_title") or "",
                    "description": item.get("description") or "",
                })

            elif type == "videos":

                page_url = clean_http_url(
                    item.get("content") or item.get("url")
                )

                if not page_url:
                    continue

                images = item.get("images")

                thumbnail = (
                    images.get("large")
                    if isinstance(images, dict)
                    else item.get("thumbnail")
                )

                results.append({
                    "title": item.get("title") or page_url,
                    "url": page_url,
                    "image": clean_http_url(thumbnail),
                    "description": (
                        item.get("description")
                        or item.get("publisher")
                        or ""
                    ),
                    "duration": item.get("duration") or "",
                })

            else:

                page_url = clean_http_url(
                    item.get("href") or item.get("url")
                )

                if not page_url:
                    continue

                results.append({
                    "title": item.get("title") or page_url,
                    "url": page_url,
                    "description": (
                        item.get("body")
                        or item.get("description")
                        or ""
                    ),
                })

        return {
            "query": query,
            "type": type,
            "count": len(results),
            "results": results
        }

    except Exception as exc:

        raise HTTPException(
            status_code=502,
            detail=(
                f"The {type} search provider is temporarily "
                "unavailable. Please try again."
            )
        ) from exc


@app.get("/health")
def health():
    return {
        "status": "ok",
        "engine": "Gummadi Web",
        "version": "1.0.0"
    }
