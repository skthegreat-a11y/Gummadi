
from pathlib import Path
from urllib.parse import urlparse
import logging

from ddgs import DDGS
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("gummadi")

BASE_DIR = Path(__file__).resolve().parent
INDEX_FILE = BASE_DIR / "index.html"

app = FastAPI(
    title="Gummadi Web",
    description="A colourful independent search engine by IC Productions.",
    version="1.0.0",
)


def clean_http_url(value):
    if not isinstance(value, str):
        return None

    try:
        parsed = urlparse(value.strip())
        if parsed.scheme in ("http", "https") and parsed.netloc:
            return value.strip()
    except Exception:
        pass

    return None


def get_video_thumbnail(item):
    images = item.get("images")

    if isinstance(images, dict):
        return (
            clean_http_url(images.get("large"))
            or clean_http_url(images.get("medium"))
            or clean_http_url(images.get("small"))
        )

    return (
        clean_http_url(item.get("thumbnail"))
        or clean_http_url(item.get("image"))
    )


VIDEO_DOMAINS = (
    "youtube.com",
    "youtu.be",
    "vimeo.com",
    "dailymotion.com",
    "twitch.tv",
    "tiktok.com",
)


def is_video_page(url):
    try:
        host = urlparse(url).hostname or ""
        host = host.lower()

        return any(
            host == domain or host.endswith("." + domain)
            for domain in VIDEO_DOMAINS
        )
    except Exception:
        return False


def search_images(query):
    errors = []

    # First choice: Bing Images
    try:
        with DDGS(timeout=15) as ddgs:
            raw = list(ddgs.images(
                query,
                backend="bing",
                max_results=40,
                safesearch="moderate",
            ))

        if raw:
            logger.info("Bing Images returned %s results", len(raw))
            return raw

    except Exception as exc:
        logger.warning("Bing Images failed: %s", exc)
        errors.append(exc)

    # Backup: DuckDuckGo Images
    try:
        with DDGS(timeout=15) as ddgs:
            raw = list(ddgs.images(
                query,
                backend="duckduckgo",
                max_results=40,
                safesearch="moderate",
            ))

        logger.info("DuckDuckGo Images returned %s results", len(raw))
        return raw

    except Exception as exc:
        logger.exception("DuckDuckGo Images fallback failed")
        errors.append(exc)

    raise RuntimeError("All image providers failed") from errors[-1]


def search_videos(query):
    # First choice: DDGS video search
    try:
        with DDGS(timeout=15) as ddgs:
            raw = list(ddgs.videos(
                query,
                max_results=25,
                safesearch="moderate",
            ))

        if raw:
            logger.info("Video search returned %s results", len(raw))
            return raw

    except Exception:
        logger.exception("DuckDuckGo video search failed")

    # Fallback: Bing web search, filtered to video platforms
    try:
        with DDGS(timeout=15) as ddgs:
            raw = list(ddgs.text(
                query + " video",
                backend="bing",
                max_results=40,
                safesearch="moderate",
            ))

        videos = []

        for item in raw:
            url = clean_http_url(
                item.get("href") or item.get("url")
            )

            if not url or not is_video_page(url):
                continue

            videos.append({
                "title": item.get("title") or "Video result",
                "url": url,
                "description": (
                    item.get("body")
                    or item.get("description")
                    or ""
                ),
            })

        logger.info("Bing video fallback returned %s results", len(videos))
        return videos

    except Exception:
        logger.exception("Bing video fallback failed")
        raise RuntimeError("All video providers failed")


@app.get("/", include_in_schema=False)
def homepage():
    if not INDEX_FILE.is_file():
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
        if type == "images":
            raw_results = search_images(query)

        elif type == "videos":
            raw_results = search_videos(query)

        else:
            with DDGS(timeout=15) as ddgs:
                raw_results = list(ddgs.text(
                    query,
                    max_results=30,
                    safesearch="moderate",
                ))

        results = []

        for item in raw_results:
            if type == "images":
                page_url = clean_http_url(
                    item.get("url") or item.get("source")
                )

                image_url = (
                    clean_http_url(item.get("image"))
                    or clean_http_url(item.get("thumbnail"))
                )

                if not image_url:
                    continue

                if not page_url:
                    page_url = image_url

                results.append({
                    "title": item.get("title") or "Image result",
                    "url": page_url,
                    "image": image_url,
                    "description": item.get("source") or "",
                })

            elif type == "videos":
                page_url = clean_http_url(
                    item.get("content")
                    or item.get("url")
                    or item.get("href")
                )

                if not page_url:
                    continue

                results.append({
                    "title": item.get("title") or "Video result",
                    "url": page_url,
                    "image": get_video_thumbnail(item),
                    "description": (
                        item.get("description")
                        or item.get("publisher")
                        or item.get("body")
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
            "results": results,
        }

    except Exception as exc:
        logger.exception("%s search failed for query: %s", type, query)

        raise HTTPException(
            status_code=502,
            detail=(
                f"The {type} search providers are temporarily "
                "unavailable. Check the server logs for details."
            ),
        ) from exc


@app.get("/health")
def health():
    return {
        "status": "ok",
        "engine": "Gummadi Web",
        "version": "1.0.0",
    }
