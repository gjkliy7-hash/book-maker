import json
import os
import platform
import subprocess
import tarfile
import urllib.request
import zipfile

RAW_DIR = "raw_transcripts"
REPORTS_DIR = "تقارير"
BIN_PATH = os.path.abspath("faqieh_bin")
SEARCH_QUERY = "شرح"
MIN_CHARS = 2500
MAX_PER_RUN = 30


def download_release_binary() -> str | None:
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

    assets = rel.get("assets", [])
    print("Available release assets:", [a.get("name") for a in assets])

    chosen = None
    for a in assets:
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

    dl_url = chosen["browser_download_url"]
    tmp_file = os.path.abspath(chosen["name"])
    print("Downloading:", dl_url)
    urllib.request.urlretrieve(dl_url, tmp_file)

    if tmp_file.endswith(".tar.gz") or tmp_file.endswith(".tgz"):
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


def run(cmd: list[str]) -> tuple[int, str, str]:
    p = subprocess.run(cmd, capture_output=True, text=True)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def extract_items(payload) -> list[dict]:
    if not isinstance(payload, dict):
        return []
    body = payload.get("body", payload)
    if isinstance(body, list):
        return [x for x in body if isinstance(x, dict)]
    if isinstance(body, dict):
        data = body.get("data", body)
        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict)]
        if isinstance(data, dict):
            for k in ("transcripts", "media", "results", "items"):
                v = data.get(k)
                if isinstance(v, list):
                    return [x for x in v if isinstance(x, dict)]
    return []


def main():
    os.makedirs(RAW_DIR, exist_ok=True)
    os.makedirs(REPORTS_DIR, exist_ok=True)

    cli = download_release_binary()
    if not cli:
        print("STOP: Could not download faqieh binary.")
        return

    c_v, v_out, v_err = run([cli, "--version"])
    print(f"CLI version check: code={c_v} | out={v_out} | err={v_err}")

    c_s, out, err = run([cli, "search", SEARCH_QUERY, "--types", "transcripts"])
    print(f"Search status: code={c_s} | out_len={len(out)} | err={err[:150]}")
    if c_s != 0 or not out:
        return

    items = extract_items(json.loads(out))
    print(f"Found {len(items)} search items.")

    existing_ids = {os.path.splitext(f)[0] for f in os.listdir(RAW_DIR)}
    saved = 0

    for it in items:
        mid = str(it.get("medium_id") or it.get("id") or "").strip()
        title = str(it.get("title") or f"درس_{mid}").strip()
        if not mid or mid in existing_ids:
            continue

        c_t, text, _ = run([cli, "get-transcript", mid, "ar", "--full"])
        if c_t != 0 or len(text) < MIN_CHARS:
            continue

        with open(os.path.join(RAW_DIR, f"{mid}.txt"), "w", encoding="utf-8") as f:
            f.write(f"# {title}\n\n{text}\n")
        existing_ids.add(mid)
        saved += 1
        print(f"Saved [{saved}]: {mid} ({len(text)} chars) - {title}")
        if saved >= MAX_PER_RUN:
            break

    print(f"Done. Saved new long transcripts: {saved}")


if __name__ == "__main__":
    main()
