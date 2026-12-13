import json
import urllib.error
import urllib.request

BASE_URL = "https://faqieh.com/api/v1"
TEST_ID = "914241"  # غيّره لأي رقم مادة تريد فحصه

CANDIDATE_PATHS = [
    f"/media/{TEST_ID}",
    f"/media/{TEST_ID}/transcripts",
    f"/media/{TEST_ID}/transcript",
    f"/media/{TEST_ID}/text",
    f"/media/{TEST_ID}/captions",
    f"/media/{TEST_ID}/subtitles",
    f"/media/{TEST_ID}/chapters",
    f"/media/{TEST_ID}/sections",
]


def check_url(url: str):
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "Mozilla/5.0 book-maker/1.3",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read().decode("utf-8", errors="replace").strip()
            return resp.status, body[:400]
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception as e:
        return 0, str(e)[:150]


def main():
    print(f"Testing media ID={TEST_ID}")
    for path in CANDIDATE_PATHS:
        url = BASE_URL + path
        status, preview = check_url(url)
        print(f"{path} -> status={status} | preview={preview}")


if __name__ == "__main__":
    main()
