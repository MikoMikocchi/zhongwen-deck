"""Irasutoya illustrations for the back of each card.

Ported from the neighbouring Korean deck (``hangugeo-korean-deck/fetch_images.py``):
the same unofficial API, the same title-overlap scoring, the same 0.55 match
threshold and the same "keep the old image on a weak match" rule.

Two-step API (https://irasutoya.euiyun.com):

  1. ``GET /api/semantic?q=<query>`` -> ``{"hits": [[id, score], ...]}``
  2. ``GET /api/items?n=<id,...>``   -> ``{"items": [{img, en, ja, ...}, ...]}``

``/api/semantic`` is limited to 30 requests per minute; this module waits
2.5 s between calls.  ``/api/items`` is not rate limited.

Images are stored as ``data/images/zhongwen_NNNN.png`` for HSK 1 and
``data/images/zhongwen_hsk2_NNNN.png`` for HSK 2 (and ``zhongwen_hsk3_NNNN.png``
for HSK 3; NNNN = card rank) and recorded in ``data/images.json`` /
``data/hsk2_images.json`` / ``data/hsk3_images.json`` together with the
query that found them and the matched illustration title, so every picture can
be audited.
"""

from __future__ import annotations

import json
import re
import threading
import time
from difflib import SequenceMatcher
from pathlib import Path

import requests

from .core import ROOT

BASE = "https://irasutoya.euiyun.com"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Accept": "application/json",
    "Referer": "https://irasutoya.euiyun.com/en/",
}

QUERIES_TSV = ROOT / "data" / "image_queries.tsv"
IMAGES_JSON = ROOT / "data" / "images.json"
HSK2_QUERIES_TSV = ROOT / "data" / "hsk2_image_queries.tsv"
HSK2_IMAGES_JSON = ROOT / "data" / "hsk2_images.json"
HSK3_QUERIES_TSV = ROOT / "data" / "hsk3_image_queries.tsv"
HSK3_IMAGES_JSON = ROOT / "data" / "hsk3_images.json"
IMAGES_DIR = ROOT / "data" / "images"

IMAGE_PREFIX = "zhongwen_"
HSK2_IMAGE_PREFIX = "zhongwen_hsk2_"
HSK3_IMAGE_PREFIX = "zhongwen_hsk3_"

INTERVAL = 2.5  # seconds between /api/semantic calls
THRESHOLD = 0.55  # minimum title score, same as the Korean deck
IMAGE_SIZE = 400  # requested width of the downloaded PNG

_lock = threading.Lock()
_last_t = 0.0


def _throttled_get(session: requests.Session, url: str, params: dict) -> requests.Response | None:
    global _last_t
    for _attempt in range(4):
        with _lock:
            gap = INTERVAL - (time.time() - _last_t)
            if gap > 0:
                time.sleep(gap)
            _last_t = time.time()
        try:
            r = session.get(url, params=params, timeout=15)
            if r.status_code == 429:
                wait = r.json().get("retryAfter", 60) + 2
                print(f"    rate limited, waiting {wait}s")
                time.sleep(wait)
                continue
            r.raise_for_status()
            return r
        except Exception:
            time.sleep(3)
    return None


def semantic_search(query: str, session: requests.Session) -> list[int]:
    r = _throttled_get(session, f"{BASE}/api/semantic", {"q": query})
    if not r:
        return []
    hits = r.json().get("hits", [])
    return [h[0] for h in sorted(hits, key=lambda x: x[1], reverse=True)]


def get_items(ids: list[int], session: requests.Session) -> list[dict]:
    if not ids:
        return []
    for _attempt in range(4):
        try:
            r = session.get(
                f"{BASE}/api/items",
                params={"n": ",".join(str(i) for i in ids[:20])},
                timeout=20,
            )
            r.raise_for_status()
            data = r.json()
            return data.get("items", data) if isinstance(data, dict) else data
        except Exception:
            time.sleep(3)
    return []


def img_url(item: dict, size: int = IMAGE_SIZE) -> str:
    img = item.get("img", "")
    if not img:
        return ""
    if img.startswith("http"):
        return re.sub(r"/s\d+/", f"/s{size}/", img)
    return (
        "https://blogger.googleusercontent.com/img/" + img.replace("{size}", f"s{size}")
    )


def title(item: dict) -> str:
    return item.get("en") or item.get("ja") or ""


def best(items: list[dict], query: str) -> dict | None:
    """Pick the illustration whose title is closest to the query.

    Same scoring as the Korean deck: word overlap plus sequence similarity.
    Returns None when nothing reaches THRESHOLD.
    """
    if not items:
        return None
    q, qw = query.lower(), set(query.lower().split())

    def score(item: dict) -> float:
        t = title(item).lower()
        overlap = len(qw & set(t.split())) / max(len(qw), 1)
        seq = SequenceMatcher(None, q, t).ratio()
        return overlap * 0.65 + seq * 0.35

    match = max(items, key=score)
    return match if score(match) >= THRESHOLD else None


def download(url: str, dest: Path, session: requests.Session) -> bool:
    try:
        r = session.get(url, timeout=20)
        r.raise_for_status()
        if len(r.content) < 500:
            return False
        dest.write_bytes(r.content)
        return True
    except Exception:
        return False


def image_filename(rank: int, prefix: str = IMAGE_PREFIX) -> str:
    return f"{prefix}{rank:04d}.png"


def load_queries(path: Path = QUERIES_TSV) -> dict[int, list[str]]:
    """Read rank -> [primary query, *fallbacks] from the TSV."""
    queries: dict[int, list[str]] = {}
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    for line in lines[1:]:
        if not line.strip():
            continue
        parts = (line.split("\t") + ["", "", "", ""])[:4]
        rank_s, _word, primary, fallbacks = parts
        candidates = [primary.strip()] + [f.strip() for f in fallbacks.split(";")]
        queries[int(rank_s)] = [c for c in candidates if c]
    return queries


def load_manifest(path: Path = IMAGES_JSON) -> dict[int, dict]:
    """Read rank -> {word, query, file, title, title_ja}."""
    path = Path(path)
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {int(k): v for k, v in raw.items()}


def find_image(query: str, session: requests.Session) -> dict | None:
    """Search irasutoya and return the best matching item, or None."""
    ids = semantic_search(query, session)
    items = get_items(ids, session) if ids else []
    return best(items, query)


def fetch_images(
    queries: dict[int, list[str]],
    words: dict[int, str],
    only: set[int] | None = None,
    force: bool = False,
    manifest_path: Path = IMAGES_JSON,
    images_dir: Path = IMAGES_DIR,
    filename_prefix: str = IMAGE_PREFIX,
) -> dict[int, dict]:
    """Download illustrations for the requested ranks and update the manifest."""
    images_dir = Path(images_dir)
    images_dir.mkdir(parents=True, exist_ok=True)
    manifest = load_manifest(manifest_path)

    session = requests.Session()
    session.headers.update(HEADERS)

    ok = skip = fail = 0
    for rank in sorted(queries):
        if only is not None and rank not in only:
            continue
        fname = image_filename(rank, filename_prefix)
        entry = manifest.get(rank)
        if not force and entry and (images_dir / fname).exists():
            skip += 1
            continue

        word = words.get(rank, "")
        matched = None
        used_query = ""
        for query in queries[rank]:
            item = find_image(query, session)
            if item:
                matched, used_query = item, query
                break

        if not matched:
            print(f"  [{rank:03d}] {word}  no match for {queries[rank]}")
            fail += 1
            continue

        url = img_url(matched)
        if not url or not download(url, images_dir / fname, session):
            print(f"  [{rank:03d}] {word}  download failed: {url[-50:]}")
            fail += 1
            continue

        manifest[rank] = {
            "word": word,
            "query": used_query,
            "file": fname,
            "title": matched.get("en", ""),
            "title_ja": matched.get("ja", ""),
        }
        print(f"  [{rank:03d}] {word}  '{used_query}' -> {matched.get('en', '')}")
        ok += 1

    ordered = {str(k): manifest[k] for k in sorted(manifest)}
    Path(manifest_path).write_text(
        json.dumps(ordered, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"\n{ok} downloaded | {skip} skipped | {fail} failed | {len(manifest)} in manifest")
    return manifest
