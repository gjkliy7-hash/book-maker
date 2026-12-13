import json
import os
import subprocess

BIN_PATH = os.path.abspath("faqieh_bin")


def run(cmd: list[str]) -> tuple[int, str, str]:
    p = subprocess.run(cmd, capture_output=True, text=True)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def main():
    code, out, err = run([BIN_PATH, "search", "شرح", "--types", "transcripts"])
    print(f"code={code} | len={len(out)} | err={err[:120]}")
    parsed = json.loads(out)
    data = parsed.get("data")
    print("data keys:", list(data.keys()) if isinstance(data, dict) else type(data))
    if isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, list):
                print(f"  key '{k}': list of {len(v)} items")
                if v:
                    print("   first item keys:", list(v[0].keys()) if isinstance(v[0], dict) else type(v[0]))
                    print("   first item sample:", str(v[0])[:400])
            else:
                print(f"  key '{k}': {type(v).__name__} -> {str(v)[:150]}")


if __name__ == "__main__":
    main()
