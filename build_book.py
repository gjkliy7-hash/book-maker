import glob
import json
import os
import re
from datetime import datetime, timezone

RAW_DIR = "raw_transcripts"
BOOKS_DIR = "كتب_جاهزة"
REPORTS_DIR = "تقارير"
AUDIT_DIR = "reports"

LESSONS_PER_BOOK = 20       # عدد الدروس الطويلة في كل كتاب
EXCLUDE_LIVE = True         # استبعاد البث المباشر إن وُجد


def safe_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|#]+', "_", name).strip()
    cleaned = re.sub(r"\s+", "_", cleaned)
    return cleaned[:80] or "كتاب"


def is_live_title(title: str) -> bool:
    t = title.lower()
    return ("بث مباشر" in title) or ("live" in t)


def parse_transcript_file(path: str) -> dict:
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        raw = f.read().strip()

    lines = raw.splitlines()
    title = os.path.splitext(os.path.basename(path))[0]
    body = raw

    if lines and lines[0].startswith("#"):
        title = lines[0].lstrip("#").strip() or title
        body = "\n".join(lines[1:]).strip()

    return {
        "file": os.path.basename(path),
        "title": title,
        "body": body,
        "chars": len(body),
    }


def main():
    os.makedirs(RAW_DIR, exist_ok=True)
    os.makedirs(BOOKS_DIR, exist_ok=True)
    os.makedirs(REPORTS_DIR, exist_ok=True)
    os.makedirs(AUDIT_DIR, exist_ok=True)

    files = sorted(
        glob.glob(os.path.join(RAW_DIR, "*.txt")) + glob.glob(os.path.join(RAW_DIR, "*.md"))
    )

    lessons = []
    skipped_live = 0
    skipped_empty = 0

    for fp in files:
        item = parse_transcript_file(fp)
        if not item["body"]:
            skipped_empty += 1
            continue
        if EXCLUDE_LIVE and is_live_title(item["title"]):
            skipped_live += 1
            continue
        lessons.append(item)

    books_created = []
    for idx in range(0, len(lessons), LESSONS_PER_BOOK):
        chunk = lessons[idx : idx + LESSONS_PER_BOOK]
        book_num = (idx // LESSONS_PER_BOOK) + 1
        book_title = f"الكتاب_{book_num:02d}_من_تفريغات_فقيه"
        book_path = os.path.join(BOOKS_DIR, f"{safe_filename(book_title)}.md")

        parts = [f"# {book_title.replace('_', ' ')}\n"]
        parts.append(f"عدد الدروس في هذا الكتاب: {len(chunk)}\n")
        parts.append("---\n")

        for i, les in enumerate(chunk, start=1):
            parts.append(f"## الدرس {i}: {les['title']}\n")
            parts.append(f"*الملف المصدر: `{les['file']}` — عدد الأحرف: {les['chars']:,}*\n\n")
            parts.append(f"{les['body']}\n\n---\n")

        with open(book_path, "w", encoding="utf-8") as bf:
            bf.write("\n".join(parts))

        books_created.append({
            "book_number": book_num,
            "file": book_path,
            "lessons_count": len(chunk),
            "total_chars": sum(x["chars"] for x in chunk),
        })

    audit = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "raw_files_found": len(files),
        "lessons_included": len(lessons),
        "skipped_live": skipped_live,
        "skipped_empty": skipped_empty,
        "books_created_count": len(books_created),
        "books": books_created,
    }

    with open(os.path.join(AUDIT_DIR, "sync_audit.json"), "w", encoding="utf-8") as f:
        json.dump(audit, f, ensure_ascii=False, indent=2)

    with open(os.path.join(REPORTS_DIR, "تقرير_البناء.json"), "w", encoding="utf-8") as f:
        json.dump(audit, f, ensure_ascii=False, indent=2)

    print(
        f"Built {len(books_created)} book(s) from {len(lessons)} lesson(s) "
        f"(raw_files={len(files)}, skipped_live={skipped_live}, skipped_empty={skipped_empty})"
    )


if __name__ == "__main__":
    main()
