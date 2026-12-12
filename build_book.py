import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

BASE_URL = "https://faqieh.com/api/v1"

# أرقام مواد إضافية اختيارية
MEDIUM_IDS: list[int] = [
    71870,
]

# قائمة تشغيل أو كلمة بحث اختيارية
PLAYLIST_ID: int | None = None
SEARCH_QUERY: str | None = None

# سحب كل مواد المنصة عبر الصفحات
FETCH_ALL_PLATFORM_MEDIA: bool = True
MAX_PAGES: int = 200
PER_PAGE: int = 100


def fetch_json(url: str, retries: int = 2):
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "book-maker-v2/1.0",
        },
    )
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return resp.status, json.loads(raw)
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < retries:
                retry_after = int(e.headers.get("Retry-After", "30"))
                print(f"Rate limit hit. Waiting {retry_after}s...")
                time.sleep(min(retry_after, 60))
                continue
            body = e.read().decode("utf-8", errors="replace")
            return e.code, {"error": body}
        except Exception as e:
            return 0, {"error": str(e)}


def extract_items_list(payload) -> list[dict]:
    if not isinstance(payload, dict):
        return []
    data = payload.get("data", payload)
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        for key in ("items", "results", "media", "data"):
            val = data.get(key)
            if isinstance(val, list):
                return [x for x in val if isinstance(x, dict)]
            if isinstance(val, dict) and isinstance(val.get("results"), list):
                return [x for x in val["results"] if isinstance(x, dict)]
    return []


def collect_medium_ids() -> list[int]:
    ids: list[int] = list(dict.fromkeys(int(x) for x in MEDIUM_IDS if x))

    if PLAYLIST_ID:
        status, payload = fetch_json(f"{BASE_URL}/playlists/{PLAYLIST_ID}")
        if status == 200:
            for item in extract_items_list(payload):
                mid = item.get("id") or item.get("medium_id")
                if mid and int(mid) not in ids:
                    ids.append(int(mid))

    if SEARCH_QUERY and len(SEARCH_QUERY.strip()) >= 3:
        q = urllib.parse.quote(SEARCH_QUERY.strip())
        for page in range(1, MAX_PAGES + 1):
            status, payload = fetch_json(f"{BASE_URL}/search?q={q}&types=media&per_page={PER_PAGE}&page={page}")
            if status != 200:
                break
            items = extract_items_list(payload)
            if not items:
                break
            added = 0
            for item in items:
                mid = item.get("id") or item.get("medium_id")
                if mid and int(mid) not in ids:
                    ids.append(int(mid))
                    added += 1
            if added == 0 or len(items) < PER_PAGE:
                break
            time.sleep(0.4)

    if FETCH_ALL_PLATFORM_MEDIA:
        for page in range(1, MAX_PAGES + 1):
            status, payload = fetch_json(f"{BASE_URL}/media?per_page={PER_PAGE}&page={page}")
            if status != 200:
                break
            items = extract_items_list(payload)
            if not items:
                break
            added = 0
            for item in items:
                mid = item.get("id") or item.get("medium_id")
                if mid and int(mid) not in ids:
                    ids.append(int(mid))
                    added += 1
            print(f"Page {page}: fetched {len(items)} items (total unique IDs: {len(ids)})")
            if len(items) < PER_PAGE:
                break
            time.sleep(0.5)

    return ids


def extract_transcript_text(payload) -> str:
    if isinstance(payload, str):
        return payload.strip()
    if isinstance(payload, dict):
        for key in ("transcript", "text", "content", "body"):
            val = payload.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
        if "data" in payload:
            return extract_transcript_text(payload["data"])
    if isinstance(payload, list):
        parts = []
        for item in payload:
            if isinstance(item, dict):
                start = item.get("start") or item.get("start_time")
                txt = item.get("text") or extract_transcript_text(item)
                if txt:
                    parts.append(f"[{start}] {txt}" if start is not None else txt)
            else:
                t = extract_transcript_text(item)
                if t:
                    parts.append(t)
        return "\n".join(parts).strip()
    return ""


def main():
    os.makedirs("raw_transcripts", exist_ok=True)
    os.makedirs("reports", exist_ok=True)
    os.makedirs("تقارير", exist_ok=True)

    ids = collect_medium_ids()
    audit_report = []

    ready_count = 0
    missing_count = 0

    for idx, mid in enumerate(ids, start=1):
        m_status, m_data = fetch_json(f"{
