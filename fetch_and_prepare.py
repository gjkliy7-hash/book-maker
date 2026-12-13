import json
import os
import subprocess

BIN_PATH = os.path.abspath("faqieh_bin")
SEARCH_QUERY = "شرح"


def run(cmd: list[str]) -> tuple[int, str, str]:
    p = subprocess.run(cmd, capture_output=True, text=True)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def main():
    if not os.path.exists(BIN_PATH):
        print("faqieh_bin not found; run previous step first.")
        return

    code, out, err = run([BIN_PATH, "search", SEARCH_QUERY, "--types", "transcripts"])
    print(f"code={code} | len={len(out)} | err={err[:150]}")
    print("=== SAMPLE JSON ===")
    print(out[:1500])

    try:
        parsed = json.loads(out)
        if isinstance(parsed, dict):
            print("Top keys:", list(parsed.keys()))
            body = parsed.get("body")
            if isinstance(body, dict):
                print("Body keys:", list(body.keys()))
                data = body.get("data")
                print("Data type:", type(data))
                if isinstance(data, dict):
                    print("Data keys:", list(data.keys()))
                elif isinstance(data, list) and data:
                    print("First item keys:", list(data[0].keys()) if isinstance(data[0], dict) else type(data[0]))
    except Exception as e:
        print("Parse error:", e)


if __name__ == "__main__":
    main()
