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

# أو ضع رقم قائمة التشغيل (playlist_id) إذا أردت سحب موادها تلقائياً
PLAYLIST_ID: int | None = None

# أو اكتب كلمة بحث (3 أحرف فأكثر) إذا أردت البحث تلقائياً
SEARCH_QUERY: str | None = None

# تفعيل سحب كل مواد المنصة عبر الصفحات
FETCH_ALL_PLATFORM_MEDIA: bool = True
MAX_PAGES: int = 300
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
            status, payload = fetch_json(
                f"{BASE_URL}/search?q={q}&types=media&per_page={PER_PAGE}&page={page}"
            )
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
            time.sleep(0.3)

    if FETCH_ALL_PLATFORM_MEDIA:
        for page in range(1, MAX_PAGES + 1):
            status, payload = fetch_json(
                f"{BASE_URL}/media?per_page={PER_PAGE}&page={page}"
            )
            if status != 200:
                print(f"Page {page}: HTTP {status}, stopping pagination.")
                break
            items = extract_items_list(payload)
            if not items:
                print(f"Page {page}: no more items.")
                break
            added = 0
            for item in items:
                mid = item.get("id") or item.get("medium_id")
                if mid and int(mid) not in ids:
                    ids.append(int(mid))
                    added += 1
            print(f"Page {page}: fetched {len(items)} items (total unique IDs: {len(ids)})")
            if added == 0 or len(items) < PER_PAGE:
                break
            time.sleep(0.3)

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
        m_status, m_data = fetch_json(f"{BASE_URL}/media/{mid}")
        media_obj = m_data.get("data", m_data) if isinstance(m_data, dict) else {}
        if not isinstance(media_obj, dict):
            media_obj = {}

        title = media_obj.get("title") or f"medium_{mid}"
        source_url = media_obj.get("source_url") or media_obj.get("url")
        has_source = bool(source_url)

        t_status, t_data = fetch_json(f"{BASE_URL}/media/{mid}/transcripts?per_page=100")
        transcript_text = extract_transcript_text(t_data) if t_status == 200 else ""

        if transcript_text:
            status_label = "ready"
            ready_count += 1
            with open(os.path.join("raw_transcripts", f"{mid}.txt"), "w", encoding="utf-8") as f:
                f.write(transcript_text)
        else:
            status_label = "missing_transcript"
            missing_count += 1

        audit_report.append(
            {
                "medium_id": mid,
                "title": title,
                "faqieh_url": media_obj.get("url"),
                "source_url": source_url,
                "has_source_or_audio": has_source,
                "media_http_status": m_status,
                "transcript_http_status": t_status,
                "transcript_status": status_label,
                "char_count": len(transcript_text),
            }
        )

        if idx % 25 == 0 or idx == len(ids):
            print(f"Progress: {idx}/{len(ids)} | ready={ready_count} | missing={missing_count}")

        time.sleep(0.25)

    with open("reports/sync_audit.json", "w", encoding="utf-8") as f:
        json.dump(audit_report, f, ensure_ascii=False, indent=2)

    with open("تقارير/سجل_السحب.json", "w", encoding="utf-8") as f:
        json.dump(
            {
                "total_checked": len(ids),
                "ready_transcripts": ready_count,
                "missing_transcripts": missing_count,
                "items": audit_report,
            },
            f,
            ensure_ascii=False,
            indent=2,
        )

    print(f"Done. Checked {len(ids)} items | ready={ready_count} | missing={missing_count}")


if __name__ == "__main__":
    main()
