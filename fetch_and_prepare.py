import json
import os
import platform
import subprocess
import tarfile
import time
import urllib.request
import zipfile

RAW_DIR = "raw_transcripts"
REPORTS_DIR = "تقارير"
AUDIT_DIR = "reports"
BIN_PATH = os.path.abspath("faqieh_bin")
CHECKED_CACHE_PATH = os.path.join(REPORTS_DIR, "سجل_المفحوصات.json")

SEARCH_QUERIES = [
    "شرح",
    "الفقه",
    "التفسير",
    "العقيدة",
    "الحديث",
    "السيرة",
    "الأصول",
    "الآداب",
]

MIN_CHARS = 3000          # استبعاد المقاطع القصيرة والتركيز على الدروس الطويلة
MAX_SAVED_PER_RUN = 80    # سقف آمن لكل تشغيل
MAX_RUNTIME_SEC = 210     # خروج آمن قبل انتهاء وقت الجوب
SLEEP_SEC = 0.2


def run(cmd: list[str]) -> tuple[int, str, str]:
    p = subprocess.run(cmd, capture_output=True, text=True)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def ensure_faqieh_bin() -> str | None:
    if os.path.exists(BIN_PATH) and os.access(BIN_PATH, os.X_OK):
        return BIN_PATH

    arch = platform.machine().lower()
    want_arm = arch in ("aarch64", "arm64")

    api_url = "https://api.github.com/repos/ieasybooks/faqieh-cli/releases/latest"
    req = urllib.request.Request(api_url, headers={"User-Agent": "book-maker"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            rel = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        print("Release API error:", e)
        return None

    chosen = None
    for a in rel.get("assets", []):
        name = (a.get("name") or "").lower()
        if "linux" not in name:
            continue
        if want_arm and ("arm64" in name or "aarch64" in name):
            chosen = a
            break
        if not want_arm and ("amd64" in name or "x86_64" in name or "x64" in name):
            chosen = a
            break

    if not chosen:
        print("No matching Linux asset found.")
        return None

    tmp_file = os.path.abspath(chosen["name"])
    urllib.request.urlretrieve(chosen["browser_download_url"], tmp_file)

    if tmp_file.endswith((".tar.gz", ".tgz")):
        with tarfile.open(tmp_file, "r:gz") as tf:
            for member in tf.getmembers():
                if member.isfile() and "faqieh" in os.path.basename(member.name).lower():
                    f_obj = tf.extractfile(member)
                    if f_obj:
                        with open(BIN_PATH, "wb") as out_f:
                            out_f.write(f_obj.read())
                        break
    elif tmp_file.endswith(".zip"):
        with zipfile.ZipFile(tmp_file, "r") as zf:
            for name in zf.namelist():
                if "faqieh" in os.path.basename(name).lower() and not name.endswith("/"):
                    with open(BIN_PATH, "wb") as out_f:
                        out_f.write(zf.read(name))
                    break
    else:
        os.replace(tmp_file, BIN_PATH)

    if os.path.exists(BIN_PATH):
        os.chmod(BIN_PATH, 0o755)
        return BIN_PATH
    return None


def clean_title(raw_title: str | None, mid: str) -> str:
    if not raw_title:
        return f"درس_{mid}"
    cleaned = raw_title.strip().lstrip("|").strip()
    return cleaned or f"درس_{mid}"


def fetch_search_hits(cli: str, query: str) -> list[dict]:
    for cmd in (
        [cli, "search", query, "--types", "transcripts", "--all"],
        [cli, "search", query, "--types", "transcripts"],
    ):
        code, out, _ = run(cmd)
        if code == 0 and out:
            try:
                parsed = json.loads(out)
                if isinstance(parsed, dict) and isinstance(parsed.get("data"), list):
                    return [x for x in parsed["data"] if isinstance(x, dict)]
            except Exception as e:
                print(f"JSON parse warning ({query}): {str(e)[:120]}")
    return []


def load_checked_cache() -> dict:
    if os.path.exists(CHECKED_CACHE_PATH):
        try:
            with open(CHECKED_CACHE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    data.setdefault("no_transcript", [])
                    data.setdefault("short_transcript", [])
                    return data
        except Exception:
            pass
    return {"no_transcript": [], "short_transcript": []}


def save_checked_cache(cache: dict) -> None:
    with open(CHECKED_CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)


def main():
    start_ts = time.monotonic()
    os.makedirs(RAW_DIR, exist_ok=True)
    os.makedirs(REPORTS_DIR, exist_ok=True)
    os.makedirs(AUDIT_DIR, exist_ok=True)

    cli = ensure_faqieh_bin()
    if not cli:
        print("STOP: faqieh binary unavailable.")
        return

    code_v, ver_out, _ = run([cli, "--version"])
    print(f"CLI ready: code={code_v} | version={ver_out}")

    existing_ids = {
        os.path.splitext(f)[0]
        for f in os.listdir(RAW_DIR)
        if f.lower().endswith((".txt", ".md"))
    }
    cache = load_checked_cache()
    skip_ids = existing_ids | set(cache.get("no_transcript", [])) | set(cache.get("short_transcript", []))

    candidates: list[tuple[str, str, str]] = []
    seen_candidates: set[str] = set()

    for q in SEARCH_QUERIES:
        if time.monotonic() - start_ts > MAX_RUNTIME_SEC:
            break
        hits = fetch_search_hits(cli, q)
        for h in hits:
            mid = str(h.get("medium_id") or "").strip()
            if not mid or mid in skip_ids or mid in seen_candidates:
                continue
            seen_candidates.add(mid)
            candidates.append((mid, clean_title(h.get("medium_title"), mid), q))

    print(f"Already saved: {len(existing_ids)} | Previously skipped: {len(skip_ids)} | New candidates: {len(candidates)}")

    saved_now = 0
    newly_short = 0
    newly_empty = 0

    for mid, title, q in candidates:
        if saved_now >= MAX_SAVED_PER_RUN or (time.monotonic() - start_ts > MAX_RUNTIME_SEC):
            break

        code_t, text, _ = run([cli, "get-transcript", mid, "ar", "--full"])
        time.sleep(SLEEP_SEC)

        clean_body = (text or "").strip()
        if code_t != 0 or not clean_body:
            cache["no_transcript"].append(mid)
            newly_empty += 1
            continue

        if len(clean_body) < MIN_CHARS:
            cache["short_transcript"].append(mid)
            newly_short += 1
            continue

        out_path = os.path.join(RAW_DIR, f"{mid}.txt")
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(f"# {title}\n\n{clean_body}\n")

        existing_ids.add(mid)
        saved_now += 1
        print(f"[{saved_now}/{MAX_SAVED_PER_RUN}] ({q}) Saved {mid} ({len(clean_body)} chars) - {title[:65]}")

    save_checked_cache(cache)

    sync_audit = {
        "raw_transcripts_count": len(existing_ids),
        "saved_this_run": saved_now,
        "newly_short_skipped": newly_short,
        "newly_empty_skipped": newly_empty,
        "cached_no_transcript": len(cache.get("no_transcript", [])),
        "cached_short_transcript": len(cache.get("short_transcript", [])),
    }
    with open(os.path.join(AUDIT_DIR, "sync_audit.json"), "w", encoding="utf-8") as f:
        json.dump(sync_audit, f, ensure_ascii=False, indent=2)

    with open(os.path.join(REPORTS_DIR, "تقرير_السحب.json"), "w", encoding="utf-8") as f:
        json.dump(sync_audit, f, ensure_ascii=False, indent=2)

    print(
        f"Done. saved_this_run={saved_now} | total_in_raw={len(existing_ids)} | "
        f"newly_short={newly_short} | newly_empty={newly_empty}"
    )


if __name__ == "__main__":
    main()
