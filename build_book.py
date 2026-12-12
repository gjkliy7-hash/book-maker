import json
import os
import time
import urllib.error
import urllib.request

BASE_URL = "https://faqieh.com/api/v1"
TEST_LIMIT = 10  # فحص سريع لأول 10 مواد فقط لمعرفة شكل التفريغ


def fetch_json(url: str):
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "book-maker-debug/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        return e.code, {"error": body[:300]}
    except Exception as e:
        return 0, {"error": str(e)}


def extract_items(payload):
    if isinstance(payload, dict):
        data = payload.get("data", payload)
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            for k in ("items", "results", "media", "data"):
                if isinstance(data.get(k), list):
                    return data[k]
                if isinstance(data.get(k), dict) and isinstance(data[k].get("results"), list):
                    return data[k]["results"]
    return []


def main():
    os.makedirs("raw_transcripts", exist_ok=True)
    os.makedirs("تقارير", exist_ok=True)

    status, payload = fetch_json(f"{BASE_URL}/media?per_page={TEST_LIMIT}&page=1")
    items = extract_items(payload)[:TEST_LIMIT]
    print(f"Media list status={status}, got {len(items)} items")

    debug_rows = []
    ready = 0

    for idx, item in enumerate(items, start=1):
        mid = item.get("id") or item.get("medium_id")
        title = item.get("title") or f"medium_{mid}"
        t_status, t_data = fetch_json(f"{BASE_URL}/media/{mid}/transcripts?per_page=100")

        # محاولة استخراج أي نص ظاهر أو معرفة شكل الرد
        sample = json.dumps(t_data, ensure_ascii=False)[:400] if t_data else ""
        has_text = bool(sample and any(k in sample for k in ['"text"', '"transcript"', '"content"', '"body"']))

        if has_text:
            ready += 1
            with open(f"raw_transcripts/{mid}.txt", "w", encoding="utf-8") as f:
                f.write(sample)

        print(f"[{idx}] id={mid} | title={title[:30]} | t_status={t_status} | sample={sample[:140]}")
        debug_rows.append({
            "id": mid,
            "title": title,
            "t_status": t_status,
            "sample": sample,
        })
        time.sleep(0.2)

    with open("تقارير/فحص_سريع.json", "w", encoding="utf-8") as f:
        json.dump({"ready": ready, "rows": debug_rows}, f, ensure_ascii=False, indent=2)

    print(f"Quick test done: ready={ready}/{len(items)}")


if __name__ == "__main__":
    main()
