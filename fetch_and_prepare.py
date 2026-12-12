import os
import json
import time
import urllib.request
import urllib.error
import urllib.parse

BASE_URL = "https://faqieh.com/api/v1"

# ضع هنا أرقام المواد (medium_id) التي تريد سحبها، مثال: 71870
MEDIUM_IDS = [
    71870,
]

# أو ضع رقم قائمة التشغيل (playlist_id) إذا أردت سحب موادها تلقائياً
PLAYLIST_ID = None

# أو اكتب كلمة بحث (3 أحرف فأكثر) إذا أردت البحث تلقائياً
SEARCH_QUERY = None


def fetch_json(url: str, retries: int = 2):
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "book-maker-v1/1.0",
        },
    )
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return resp.status, json.loads(raw)
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < retries:
                retry_after = int(e.headers.get("Retry-After", "60"))
                print(f"Rate limit hit. Waiting {retry_after} seconds...")
                time.sleep(retry_after)
                continue
            body = e.read().decode("utf-8", errors="replace")
            return e.code, {"error": body}
        except Exception as e:
            return 0, {"error": str(e)}


def collect_medium_ids() -> list[int]:
    ids = list(dict.fromkeys(MEDIUM_IDS))

    if PLAYLIST_ID:
        status, payload = fetch_json(f"{BASE_URL}/playlists/{PLAYLIST_ID}")
        if status == 200 and isinstance(payload, dict):
            data = payload.get("data", payload)
            for item in (data.get("media") or data.get("items") or []):
                if isinstance(item, dict) and item.get("id"):
                    mid = int(item["id"])
                    if mid not in ids:
                        ids.append(mid)

    if SEARCH_QUERY and len(SEARCH_QUERY.strip()) >= 3:
        q = urllib.parse.quote(SEARCH_QUERY.strip())
        status, payload = fetch_json(f"{BASE_URL}/search?q={q}&types=media&per_page=100")
        if status == 200 and isinstance(payload, dict):
            media_section = (payload.get("data") or {}).get("media") or {}
            for item in (media_section.get("results") or []):
                if isinstance(item, dict) and item.get("id"):
                    mid = int(item["id"])
                    if mid not in ids:
                        ids.append(mid)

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

    ids = collect_medium_ids()
    audit_report = []

    for mid in ids:
        m_status, m_data = fetch_json(f"{BASE_URL}/media/{mid}")
        media_obj = m_data.get("data", m_data) if isinstance(m_data, dict) else {}

        title = media_obj.get("title") or f"medium_{mid}"
        source_url = media_obj.get("source_url") or media_obj.get("url")
        has_source = bool(source_url)

        t_status, t_data = fetch_json(f"{BASE_URL}/media/{mid}/transcripts?per_page=100")
        transcript_text = extract_transcript_text(t_data) if t_status == 200 else ""

        status_label = "ready" if transcript_text else "missing_transcript"
        if transcript_text:
            with open(os.path.join("raw_transcripts", f"{mid}.txt"), "w", encoding="utf-8") as f:
                f.write(transcript_text)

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

        time.sleep(1.1)

    with open("reports/sync_audit.json", "w", encoding="utf-8") as f:
        json.dump(audit_report, f, ensure_ascii=False, indent=2)

    print(f"Done. Checked {len(ids)} items -> reports/sync_audit.json")


if __name__ == "__main__":
    main()
