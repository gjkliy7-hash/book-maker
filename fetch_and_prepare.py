import json
import os
import time
import urllib.error
import urllib.request

BASE_URL = "https://faqieh.com/api/v1"
TEST_LIMIT = 5


def fetch_json(url: str):
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "book-maker-inspector/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        return e.code, {"http_error": body[:300]}
    except Exception as e:
        return 0, {"error": str(e)}


def extract_items(payload):
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    if isinstance(payload, dict):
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


def main():
    os.makedirs("تقارير", exist_ok=True)
    os.makedirs("raw_transcripts", exist_ok=True)

    list_status, list_payload = fetch_json(f"{BASE_URL}/media?per_page={TEST_LIMIT}&page=1")
    items = extract_items(list_payload)[:TEST_LIMIT]
    print(f"LIST status={list_status}, items={len(items)}")

    rows = []
    for idx, item in enumerate(items, start=1):
        mid = item.get("id") or item.get("medium_id")
        m_status, m_data = fetch_json(f"{BASE_URL}/media/{mid}")
        t_status, t_data = fetch_json(f"{BASE_URL}/media/{mid}/transcripts?per_page=100")

        m_preview = json.dumps(m_data, ensure_ascii=False)[:500]
        t_preview = json.dumps(t_data, ensure_ascii=False)[:500]

        print(f"[{idx}] id={mid} | m_status={m_status} | m={m_preview[:180]}")
        print(f"    t_status={t_status} | t={t_preview[:180]}")

        rows.append({
            "id": mid,
            "m_status": m_status,
            "media_preview": m_preview,
            "t_status": t_status,
            "transcript_preview": t_preview,
        })
        time.sleep(0.2)

    with open("تقارير/فحص_سريع.json", "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)

    print("Fast inspection finished.")


if __name__ == "__main__":
    main()
