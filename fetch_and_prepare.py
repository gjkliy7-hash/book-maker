import json
import os
import subprocess
import time

BIN_PATH = os.path.abspath("faqieh_bin")
RAW_DIR = "raw_transcripts"
REPORTS_DIR = "تقارير"
AUDIT_DIR = "reports"
CACHE_PATH = os.path.join(REPORTS_DIR, "سجل_المفحوصات.json")

SEARCH_QUERIES = [
    "شرح",
    "الفقه",
    "التفسير",
    "العقيدة",
    "الحديث",
    "السيرة",
    "الأصول",
    "القرآن",
    "التوحيد",
    "درس",
    "كتاب",
    "متن",
    "مجلس",
    "محاضرة",
    "فتاوى",
    "النحو",
    "التجويد",
    "في",
    "من",
]

MIN_CHARS = 3000            # الدروس الطويلة فقط (اجعلها 0 إذا أردت سحب الدروس القصيرة أيضاً)
MAX_PAGES_PER_QUERY = 1000  # سحب كل الصفحات المتاحة لكل كلمة بحث
MAX_SAVED_PER_RUN = 100000  # بدون سقف فعلي (سحب الكل دفعة واحدة)
MAX_RUNTIME_SEC = 18000     # 5 ساعات كحد أقصى للتشغيل الواحد
SLEEP_SEC = 0.02


def run(cmd: list[str]) -> tuple[int, str, str]:
    p = subprocess.run(cmd, capture_output=True, text=True)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def clean_title(raw_title: str | None, mid: str) -> str:
    if not raw_title:
        return f"درس_{mid}"
    cleaned = str(raw_title).strip().lstrip("|").strip()
    return cleaned or f"درس_{mid}"


def fetch_transcript_page(query: str, page: int) -> tuple[list[dict], int | None]:
    cmds = [
        [BIN_PATH, "search", query, "--types", "transcripts", "--page", str(page)],
        [BIN_PATH, "search", query, "--types", "transcripts"],
    ]
    for idx, cmd in enumerate(cmds):
        if page > 1 and idx == 1:
            break
        code, out, _ = run(cmd)
        if code != 0 or not out:
            continue
        try:
            parsed = json.loads(out)
        except Exception:
            continue
        if not isinstance(parsed, dict):
            continue
        data = parsed.get("data")
        if not isinstance(data, dict):
            continue
        t_obj = data.get("transcripts")
        if not isinstance(t_obj, dict):
            continue
        results = t_obj.get("results")
        rows = [x for x in results if isinstance(x, dict)] if isinstance(results, list) else []
        next_page = t_obj.get("next_page")
        if not isinstance(next_page, int):
            next_page = None
        return rows, next_page
    return [], None


def load_cache() -> dict:
    if os.path.exists(CACHE_PATH):
        try:
            with open(CACHE_PATH, "r", encoding="utf-8") as f:
                d = json.load(f)
                if isinstance(d, dict):
                    d.setdefault("no_transcript", [])
                    d.setdefault("short_transcript", [])
                    return d
        except Exception:
            pass
    return {"no_transcript": [], "short_transcript": []}


def save_cache(cache: dict) -> None:
    cache["no_transcript"] = sorted(set(str(x) for x in cache.get("no_transcript", [])))
    cache["short_transcript"] = sorted(set(str(x) for x in cache.get("short_transcript", [])))
    with open(CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)


def main():
    start_ts = time.monotonic()
    os.makedirs(RAW_DIR, exist_ok=True)
    os.makedirs(REPORTS_DIR, exist_ok=True)
    os.makedirs(AUDIT_DIR, exist_ok=True)

    if not os.path.exists(BIN_PATH):
        print("STOP: faqieh_bin not found.")
        return

    code_v, ver_out, _ = run([BIN_PATH, "--version"])
    print(f"CLI ready: code={code_v} | version={ver_out}")

    existing_ids = {
        os.path.splitext(f)[0]
        for f in os.listdir(RAW_DIR)
        if f.lower().endswith((".txt", ".md"))
    }
    cache = load_cache()
    skip_ids = existing_ids | set(cache["no_transcript"]) | set(cache["short_transcript"])

    candidates: list[tuple[str, str, str]] = []
    seen_ids: set[str] = set()

    for q in SEARCH_QUERIES:
        if time.monotonic() - start_ts > MAX_RUNTIME_SEC:
            break
        page = 1
        pages_done = 0
        while pages_done < MAX_PAGES_PER_QUERY:
            if time.monotonic() - start_ts > MAX_RUNTIME_SEC:
                break
            rows, next_page = fetch_transcript_page(q, page)
            pages_done += 1
            if not rows:
                break

            for r in rows:
                mid = str(r.get("medium_id") or "").strip()
                if not mid or mid in skip_ids or mid in seen_ids:
                    continue
                seen_ids.add(mid)
                title = clean_title(r.get("medium_title"), mid)
                candidates.append((mid, title, q))

            if next_page and next_page > page:
                page = next_page
            else:
                break

    print(
        f"Already saved: {len(existing_ids)} | Skipped (cache/existing): {len(skip_ids)} | "
        f"New candidates: {len(candidates)}"
    )

    saved_now = 0
    newly_short = 0
    newly_empty = 0

    for idx, (mid, title, q) in enumerate(candidates, start=1):
        if saved_now >= MAX_SAVED_PER_RUN or (time.monotonic() - start_ts > MAX_RUNTIME_SEC):
            break

        code_t, text, _ = run([BIN_PATH, "get-transcript", mid, "ar", "--full"])
        time.sleep(SLEEP_SEC)

        clean_body = (text or "").strip()
        if code_t != 0 or not clean_body:
            cache["no_transcript"].append(mid)
            newly_empty += 1
        elif len(clean_body) < MIN_CHARS:
            cache["short_transcript"].append(mid)
            newly_short += 1
        else:
            out_path = os.path.join(RAW_DIR, f"{mid}.txt")
            with open(out_path, "w", encoding="utf-8") as f:
                f.write(f"# {title}\n\n{clean_body}\n")

            existing_ids.add(mid)
            saved_now += 1
            print(f"[{saved_now}/{MAX_SAVED_PER_RUN}] ({q}) Saved {mid} ({len(clean_body)} chars) - {title[:65]}")

        if idx % 25 == 0:
            save_cache(cache)

    save_cache(cache)

    summary = {
        "raw_transcripts_count": len(existing_ids),
        "saved_this_run": saved_now,
        "newly_short_skipped": newly_short,
        "newly_empty_skipped": newly_empty,
        "cached_no_transcript": len(cache["no_transcript"]),
        "cached_short_transcript": len(cache["short_transcript"]),
    }
    with open(os.path.join(AUDIT_DIR, "sync_audit.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    with open(os.path.join(REPORTS_DIR, "تقرير_السحب.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    print(
        f"Done. saved_this_run={saved_now} | total_in_raw={len(existing_ids)} | "
        f"newly_short={newly_short} | newly_empty={newly_empty}"
    )


if __name__ == "__main__":
    main()
