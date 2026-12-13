import json
import os
import platform
import subprocess
import tarfile
import urllib.request
import zipfile

RAW_DIR = "raw_transcripts"
REPORTS_DIR = "تقارير"
AUDIT_DIR = "reports"
BIN_PATH = os.path.abspath("faqieh_bin")
SEARCH_QUERIES = ["شرح", "الفقه", "التفسير", "الحديث", "السيرة"]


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
        print("No matching linux asset in:", [a.get("name") for a in rel.get("assets", [])])
        return None

    tmp_file = os.path.abspath(chosen["name"])
    print("Downloading:", chosen["browser_download_url"])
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


def main():
    os.makedirs(RAW_DIR, exist_ok=True)
    os.makedirs(REPORTS_DIR, exist_ok=True)
    os.makedirs(AUDIT_DIR, exist_ok=True)

    cli = ensure_faqieh_bin()
    print("BIN_PATH:", cli, "| exists:", bool(cli and os.path.exists(cli)))
    if not cli:
        return

    c_v, v_out, v_err = run([cli, "--version"])
    print(f"--version: code={c_v} | out={v_out} | err={v_err[:120]}")

    for q in SEARCH_QUERIES:
        c_s, out, err = run([cli, "search", q, "--types", "transcripts"])
        print(f"Query '{q}': code={c_s} | out_len={len(out)} | err={err[:120]}")
        if c_s == 0 and out:
            try:
                parsed = json.loads(out)
                data = parsed.get("data") if isinstance(parsed, dict) else None
                print(f"  data_type={type(data).__name__} | data_len={len(data) if isinstance(data, list) else 'N/A'}")
                if isinstance(data, list) and data:
                    first = data[0]
                    mid = first.get("medium_id") if isinstance(first, dict) else None
                    title = first.get("medium_title") if isinstance(first, dict) else None
                    print(f"  sample_first: mid={mid} | title={str(title)[:60]}")
                    if mid:
                        c_t, t_out, t_err = run([cli, "get-transcript", str(mid), "ar", "--full"])
                        print(f"  get-transcript({mid}): code={c_t} | len={len(t_out)} | err={t_err[:120]}")
                    break
            except Exception as e:
                print("  json error:", e)


if __name__ == "__main__":
    main()
