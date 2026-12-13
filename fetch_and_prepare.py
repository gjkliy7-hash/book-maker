import json
import os
import re
import time
import urllib.error
import urllib.request

BASE_URL = "https://faqieh.com/api/v1"
MAX_ITEMS = 50
PER_PAGE = 50
TIMEOUT_SEC = 15
INCLUDE_META_FALLBACK = True

RAW_DIR = "raw_transcripts"
META_DIR = "meta_notes"
REPORTS_DIR = "تقارير"


def fetch_json(url: str, retries: int = 2):
    headers = {
        "Accept": "application/json",
        "User-Agent": "Mozilla/5.0 book-maker/1.1",
    }
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as resp:
                raw = resp.read().decode("utf-8", errors="replace").strip()
                if not raw:
                    return resp.status, {}
                try:
                    return resp.status, json.loads(raw)
                except json.JSONDecodeError:
                    return resp.status, {"raw_text": raw[:500]}
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(0.5 * (attempt + 1))
                continue
            return e.code, {"http_error": body[:200]}
        except Exception as e:
            if attempt < retries:
                time.sleep(0.4 * (attempt + 1))
                continue
            return 0, {"error": str(e)}
    return 0, {"error": "unknown_error"}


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
                if isinstance(val, dict):
                    res = val.get("results")
                    if isinstance(res, list):
                        return [x for x in res if isinstance(x, dict)]
    return []


def clean_text(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_transcript_only(t_data) -> str:
    if not isinstance(t_data, dict):
        return ""
    data = t_data.get("data")
    if data in (None, [], {}, ""):
        return ""

    chunks = []
    preferred = {"text", "transcript", "content", "body", "subtitle", "caption", "line"}
    blocked = {"id", "media_id", "medium_id", "language", "lang", "start", "end", "duration", "url", "link"}

    def walk(node):
        if isinstance(node, str):
            s = clean_text(node)
            if len(s) > 15:
                chunks.append(s)
        elif isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            for k, v in node.items():
                kl = str(k).lower()
                if kl in blocked:
                    continue
                if kl in preferred or isinstance(v, (dict, list)):
                    walk(v)

    walk(data)
    seen = set()
    uniq = []
    for c in chunks:
        if c not in seen:
            seen.add(c)
            uniq.append(c)
    return "\n\n".join(uniq).strip()


def collect_media_items(limit: int) -> list[dict]:
    collected = []
    seen_ids = set()
    page = 1
    per_page = min(PER_PAGE, max(1, limit))

    while len(collected) < limit:
        url = f"{BASE_URL}/media?per_page={per_page}&page={page}"
        status, payload = fetch_json(url)
        if status != 200:
            print(f"Warning: media list page={page} status={status}")
            break
        items = extract_items(payload)
        if not items:
            break

        added = 0
        for it in items:
            mid = str(it.get("id") or it.get("medium_id") or "").strip()
            if not mid or mid in seen_ids:
                continue
            seen_ids.add(mid)
            collected.append({
                "id": mid,
                "title": clean_text(str(it.get("title") or f"مادة_{mid}")),
                "description": clean_text(str(it.get("description") or "")),
            })
            added += 1
            if len(collected) >= limit:
                break

        if added == 0:
            break
        page += 1
        time.sleep(0.1)

    return collected


def main():
    os.makedirs(RAW_DIR, exist_ok=True)
    os.makedirs(META_DIR, exist_ok=True)
    os.makedirs(REPORTS_DIR, exist_ok=True)

    items = collect_media_items(MAX_ITEMS)
    print(f"Collected {len(items)} items (MAX_ITEMS={MAX_ITEMS})")

    transcripts_count = 0
    meta_count = 0
    missing_count = 0
    summary_rows = []

    for idx, item in enumerate(items, start=1):
        mid = item["id"]
        title = item["title"]
        desc = item["description"]

        t_url = f"{BASE_URL}/media/{mid}/transcripts?per_page=100"
        t_status, t_data = fetch_json(t_url)
        transcript_text = extract_transcript_only(t_data) if t_status == 200 else ""

        if not title or not desc:
            m_status, m_data = fetch_json(f"{BASE_URL}/media/{mid}")
            if m_status == 200 and isinstance(m_data, dict):
                m_obj = m_data.get("data", m_data)
                if isinstance(m_obj, dict):
                    title = clean_text(str(m_obj.get("title") or title))
                    desc = clean_text(str(m_obj.get("description") or desc))

        t_path = os.path.join(RAW_DIR, f"{mid}.txt")
        m_path = os.path.join(META_DIR, f"{mid}.txt")

        if transcript_text:
            transcripts_count += 1
            with open(t_path, "w", encoding="utf-8") as f:
                f.write(f"# {title}\n\n{transcript_text}\n")
            if os.path.exists(m_path):
                os.remove(m_path)
            status_label = "transcript"
        elif INCLUDE_META_FALLBACK and (title or desc):
            meta_count += 1
            body = f"# {title}\n\n{desc}".strip()
            with open(m_path, "w", encoding="utf-8") as f:
                f.write(body + "\n")
            if os.path.exists(t_path):
                os.remove(t_path)
            status_label = "meta_only"
        else:
            missing_count += 1
            status_label = "missing"

        summary_rows.append({
            "id": mid,
            "title": title,
            "status": status_label,
            "t_http_status": t_status,
        })

        if idx % 10 == 0 or idx == len(items):
            print(
                f"Progress: {idx}/{len(items)} | "
                f"transcripts={transcripts_count} | "
                f"meta_only={meta_count} | "
                f"missing={missing_count}"
            )
        time.sleep(0.1)

    report = {
        "total_checked": len(items),
        "transcripts": transcripts_count,
        "meta_only": meta_count,
        "missing": missing_count,
        "items": summary_rows,
    }
    report_path = os.path.join(REPORTS_DIR, "ملخص_السحب.json")
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print(
        f"Done. total={len(items)} | "
        f"transcripts={transcripts_count} | "
        f"meta_only={meta_count} | "
        f"missing={missing_count}"
    )


if __name__ == "__main__":
    main()
